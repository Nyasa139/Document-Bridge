import os
import sqlite3

# Set these before importing the model and storage libraries.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ANONYMIZED_TELEMETRY"] = "FALSE"

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterator
from contextlib import asynccontextmanager, closing
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from threading import Lock
from time import perf_counter
from typing import Annotated, BinaryIO, Literal
from unicodedata import normalize
from uuid import uuid4

import chromadb
import regex
from chromadb.config import Settings
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, StringConstraints
from pypdf import PdfReader
from pypdf.errors import PdfReadError

ROOT = Path(__file__).resolve().parent
COLLECTION = "bge_m3_pdf_passages_v1"
CHUNK_SIZE = 900
CHUNK_OVERLAP = 140
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

class Document(BaseModel):
    document_id: str
    filename: str


class SearchRequest(BaseModel):
    document_id: ShortText
    question: ShortText


class Passage(BaseModel):
    source_id: str
    text: str
    page_number: int


class SearchResult(BaseModel):
    passages: list[Passage]


LibraryLanguage = Literal["hi", "kn", "ta", "te", "ml"]
DocumentType = Literal["Manuscripts", "Legal", "Literature", "Archives", "Other"]
LANGUAGE_RANGES = {
    "hi": "[अ-ह]", "kn": "[ಅ-ಹ]", "ta": "[அ-ஹ]", "te": "[అ-హ]", "ml": "[അ-ഹ]",
}
TYPE_HINTS = (
    ("Manuscripts", r"\b(manuscripts?|palm[- ]?leaf|pandulipi)\b"),
    ("Legal", r"\b(legal|acts?|statutes?|regulations?|judgments?|contracts?|constitution)\b"),
    ("Literature", r"\b(literature|short stories|stories|poems?|novels?|folktales?|fiction)\b"),
    ("Archives", r"\b(archives?|archival|historical records|gazette|collections?)\b"),
)


class LibraryQuery(BaseModel):
    question: ShortText
    language: LibraryLanguage | None = None
    document_type: DocumentType | None = None


class LibraryHit(Passage):
    document_id: str
    filename: str
    language: LibraryLanguage | None
    document_type: DocumentType
    similarity: float


def infer_document_type(filename: str) -> DocumentType:
    title = filename.replace("_", " ").replace("-", " ")
    return next((label for label, pattern in TYPE_HINTS if regex.search(pattern, title, regex.I)), "Other")


def passage_language(text: str) -> LibraryLanguage | None:
    counts = {code: len(regex.findall(pattern, text)) for code, pattern in LANGUAGE_RANGES.items()}
    code = max(counts, key=counts.get)
    return code if counts[code] else None


def chunk_page(text: str) -> Iterator[str]:
    text = text.strip() #handles the pdf text
    grapheme_boundaries = [0, *(match.end() for match in regex.finditer(r"\X", text))]
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            # Prefer a word boundary without making an unusually short passage.
            for boundary in range(end, start + CHUNK_SIZE * 3 // 4, -1):
                if text[boundary].isspace():
                    end = boundary
                    break
            end_index = max(bisect_right(grapheme_boundaries, end) - 1, bisect_right(grapheme_boundaries, start))
            end = grapheme_boundaries[end_index]
        chunk = text[start:end].strip()
        if chunk:
            yield chunk
        if end == len(text):
            break
        overlap_start = max(start + 1, end - CHUNK_OVERLAP)
        word_start = overlap_start
        while word_start < end and not text[word_start - 1].isspace():
            word_start += 1
        start = grapheme_boundaries[bisect_left(grapheme_boundaries, word_start if word_start < end else overlap_start)]


def extract_passages(file: BinaryIO, document_id: str) -> list[Passage]:
    try:
        reader = PdfReader(file)
        return [
            Passage(source_id=f"{document_id}:p{page_number}:c{index}", text=text, page_number=page_number)
            for page_number, page in enumerate(reader.pages, start=1)
            for index, text in enumerate(chunk_page(page.extract_text()), start=1)
        ]
    except (PdfReadError, ValueError, TypeError, KeyError, IndexError, OSError) as error:
        raise HTTPException(400, "Could not read this PDF. Upload a valid, unlocked PDF.") from error


class DocumentIndex:
    def __init__(self, model_dir: Path, data_dir: Path) -> None:
        if not (model_dir / "modules.json").is_file() or not any(
            (model_dir / name).is_file() for name in ("pytorch_model.bin", "model.safetensors")
        ):
            raise RuntimeError(f"BGE-M3 files are missing at {model_dir}. Run python download_model.py first.")

        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(str(model_dir.resolve()), local_files_only=True, trust_remote_code=False)
        self.model_lock = Lock()
        self.client = chromadb.PersistentClient(path=str(data_dir), settings=Settings(anonymized_telemetry=False))
        self.collection = self.client.get_or_create_collection(
            COLLECTION,
            embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}},
        )
        self.catalog_path = data_dir / "document-library.sqlite3"
        self.archive = data_dir / "pdfs"
        self.archive.mkdir(exist_ok=True)
        self.initialize_library()

    def connect_library(self):
        return sqlite3.connect(self.catalog_path, timeout=300)

    def initialize_library(self) -> None:
        with closing(self.connect_library()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS document_types (
                document_id TEXT PRIMARY KEY, document_type TEXT NOT NULL
            )""")
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents' AND type = 'table'").fetchone():
                return
            db.execute(
                """CREATE TABLE documents (
                    document_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    sha256 TEXT UNIQUE
                )"""
            )
            # Existing indexes already carry the filename and ID on each passage.
            page_size = 1000
            for offset in range(0, self.collection.count(), page_size):
                result = self.collection.get(limit=page_size, offset=offset, include=["metadatas"])
                db.executemany(
                    "INSERT OR IGNORE INTO documents (document_id, filename) VALUES (?, ?)",
                    [(row["document_id"], row["filename"]) for row in result["metadatas"]],
                )

    def documents(self) -> list[Document]:
        with closing(self.connect_library()) as db:
            return [
                Document(document_id=document_id, filename=filename)
                for document_id, filename in db.execute(
                    "SELECT document_id, filename FROM documents ORDER BY filename COLLATE NOCASE, document_id"
                )
            ]

    def index_file(self, file: BinaryIO, filename: str) -> Document:
        digest = file_digest(file, "sha256").hexdigest()
        file.seek(0)
        with closing(self.connect_library()) as db, db:
            # Keep identical uploads from starting separate indexing jobs.
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT document_id, filename FROM documents WHERE sha256 = ?", (digest,)
            ).fetchone()
            if existing:
                return Document(document_id=existing[0], filename=existing[1])

            document = Document(document_id=digest, filename=filename)
            passages = extract_passages(file, document.document_id)
            if not passages:
                raise HTTPException(422, "No selectable text was found. This PDF may require OCR before upload.")

            file.seek(0)
            temporary = self.archive / f"{digest}.{uuid4().hex}.tmp"
            try:
                with temporary.open("wb") as destination:
                    copyfileobj(file, destination)
                temporary.replace(self.archive / f"{digest}.pdf")
            finally:
                temporary.unlink(missing_ok=True)

            # A retry can replace passages left by a process interrupted before commit.
            where = {"document_id": document.document_id}
            if self.collection.get(where=where, limit=1, include=[])["ids"]:
                self.collection.delete(where=where)
            self.add(document, passages)
            db.execute(
                "INSERT INTO documents (document_id, filename, sha256) VALUES (?, ?, ?)",
                (document.document_id, document.filename, digest),
            )
            return document

    def embed(self, texts: list[str]) -> list[list[float]]:
        with self.model_lock:
            vectors = self.model.encode(texts, normalize_embeddings=True, batch_size=8, show_progress_bar=False)
        return vectors.tolist()

    def add(self, document: Document, passages: list[Passage]) -> None:
        batch_size = min(64, self.client.get_max_batch_size())
        try:
            for start in range(0, len(passages), batch_size):
                batch = passages[start : start + batch_size]
                texts = [passage.text for passage in batch]
                self.collection.add(
                    ids=[passage.source_id for passage in batch],
                    embeddings=self.embed(texts),
                    documents=texts,
                    metadatas=[
                        {**document.model_dump(), "source_id": passage.source_id, "page_number": passage.page_number}
                        for passage in batch
                    ],
                )
        except Exception:
            self.collection.delete(where={"document_id": document.document_id})
            raise

    def vocabulary(self, document_id: str, language: str) -> list[str]:
        scripts = {"hi": "Devanagari", "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam"}
        words = regex.compile(rf"[\p{{Script={scripts[language]}}}\p{{M}}\u200c\u200d]+")
        counts = Counter()
        offset = 0
        while True:
            page = self.collection.get(
                where={"document_id": document_id}, limit=250, offset=offset, include=["documents"]
            )
            if not page["ids"]:
                break
            for text in page["documents"]:
                counts.update(words.findall(normalize("NFC", text)))
            offset += len(page["ids"])
            if len(page["ids"]) < 250:
                break
        if not offset:
            raise HTTPException(404, "Unknown document_id. Select an indexed PDF.")
        return [word for word, _ in counts.most_common(25000)]

    def set_document_type(self, document_id: str, document_type: DocumentType) -> None:
        with closing(self.connect_library()) as db, db:
            if not db.execute("SELECT 1 FROM documents WHERE document_id = ?", (document_id,)).fetchone():
                raise HTTPException(404, "Unknown document_id. Select an indexed PDF.")
            db.execute(
                "INSERT INTO document_types VALUES (?, ?) "
                "ON CONFLICT(document_id) DO UPDATE SET document_type=excluded.document_type",
                (document_id, document_type),
            )

    def library_search(self, query: LibraryQuery) -> list[LibraryHit]:
        with closing(self.connect_library()) as db:
            catalog = {
                doc: (name, assigned or infer_document_type(name))
                for doc, name, assigned in db.execute(
                    "SELECT d.document_id, d.filename, t.document_type FROM documents d "
                    "LEFT JOIN document_types t ON d.document_id=t.document_id"
                )
                if not query.document_type or (assigned or infer_document_type(name)) == query.document_type
            }
        if not catalog:
            return []

        filters = {"where": {"document_id": {"$in": list(catalog)}}}
        if query.language:
            filters["where_document"] = {"$regex": LANGUAGE_RANGES[query.language]}
        count = self.collection.count()
        if not count:
            return []
        results = self.collection.query(
            query_embeddings=self.embed([query.question]), n_results=min(count, 100),
            include=["documents", "metadatas", "distances"], **filters,
        )
        hits = []
        documents_seen = set()
        identical_passages = set()
        for text, metadata, distance in zip(
            results["documents"][0], results["metadatas"][0], results["distances"][0], strict=True
        ):
            doc = metadata["document_id"]
            filename, document_type = catalog[doc]
            signature = (filename.casefold(), metadata["page_number"], text)
            if doc in documents_seen or signature in identical_passages:
                continue
            documents_seen.add(doc)
            identical_passages.add(signature)
            hits.append(LibraryHit(
                document_id=doc, filename=filename, document_type=document_type,
                language=query.language or passage_language(text), similarity=1 - distance,
                source_id=metadata["source_id"], text=text, page_number=metadata["page_number"],
            ))
            if len(hits) == 8:
                break
        return hits

    def search(self, query: SearchRequest) -> list[Passage]:
        where = {"document_id": query.document_id}
        with closing(self.connect_library()) as db:
            if not db.execute("SELECT 1 FROM documents WHERE document_id = ?", (query.document_id,)).fetchone():
                raise HTTPException(404, "Unknown document_id. Select an indexed PDF.")
        # Up to three matches may exist.
        matches = self.collection.get(where=where, limit=3, include=[])
        if not matches["ids"]:
            raise HTTPException(404, "Unknown document_id. Upload the PDF first.")
        results = self.collection.query(
            query_embeddings=self.embed([query.question]),
            where=where,
            n_results=len(matches["ids"]),
            include=["documents", "metadatas"],
        )
        return [
            Passage(source_id=metadata["source_id"], text=text, page_number=metadata["page_number"])
            for text, metadata in zip(results["documents"][0], results["metadatas"][0], strict=True)
        ]


@asynccontextmanager
async def lifespan(app: FastAPI):
    model_dir = Path(os.environ.get("BGE_MODEL_DIR", ROOT / "models" / "bge-m3"))
    data_dir = Path(os.environ.get("CHROMA_DATA_DIR", ROOT / "data" / "chroma"))
    app.state.index = DocumentIndex(model_dir, data_dir)
    yield


app = FastAPI(title="Offline multilingual PDF search", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def time_search(request: Request, call_next):
    start = perf_counter()
    response = await call_next(request)
    if request.method == "POST" and request.url.path == "/search":
        response.headers["Server-Timing"] = f"retrieval;dur={(perf_counter() - start) * 1000:.3f}"
    return response


@app.post("/documents", response_model=Document, status_code=201)
def upload(request: Request, file: Annotated[UploadFile, File()]) -> Document:
    filename = (file.filename or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1]
    return request.app.state.index.index_file(file.file, filename or "document.pdf")


@app.get("/documents", response_model=list[Document])
def list_documents(request: Request) -> list[Document]:
    return request.app.state.index.documents()


@app.post("/search", response_model=SearchResult)
def search(request: Request, query: SearchRequest) -> SearchResult:
    return SearchResult(passages=request.app.state.index.search(query))


@app.get("/documents/{document_id}/vocabulary/{language}", response_model=list[str])
def vocabulary(request: Request, document_id: str, language: Literal["hi", "kn", "ta", "te", "ml"]) -> list[str]:
    return request.app.state.index.vocabulary(document_id, language)


@app.post("/library/search", response_model=list[LibraryHit])
def search_library(request: Request, query: LibraryQuery) -> list[LibraryHit]:
    return request.app.state.index.library_search(query)


@app.put("/documents/{document_id}/type/{document_type}")
def set_document_type(request: Request, document_id: str, document_type: DocumentType):
    request.app.state.index.set_document_type(document_id, document_type)
    return {"document_type": document_type}
