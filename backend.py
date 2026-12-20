import json
import logging
import os
import sqlite3

# Set these before importing the model and storage libraries.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ANONYMIZED_TELEMETRY"] = "FALSE"

from collections import Counter
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack, asynccontextmanager, closing
from functools import lru_cache
from hashlib import file_digest, sha256
from io import BytesIO
from itertools import groupby
from pathlib import Path
from runpy import run_path
from shutil import copyfileobj
from threading import Lock
from time import perf_counter, time_ns
from typing import Annotated, BinaryIO, Literal
from unicodedata import normalize
from uuid import uuid4

import chromadb
import regex
from chromadb.config import Settings
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, StringConstraints
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from extraction_policy import broken_font_run, needs_ocr
from pdf_ocr import OcrPageError, OcrUnavailable, ScannedPdf
from pdf_sections import evidence_text, page_sections, section_chunks
from retrieval_rank import BM25Index, reciprocal_rank_fusion
from offline_reranker import OfflineReranker
from local_query import translate_question

ROOT = Path(__file__).resolve().parent
COLLECTION = "bge_m3_pdf_passages_v1"
INDEX_EMBED_BATCH_SIZE = 32
SEARCH_POOL_LIMIT = 24
SEARCH_CANDIDATE_LIMIT = 18
SEARCH_RESULT_LIMIT = 3
SENTENCE_RETRY_CHUNKS = 3
UNTRANSLATED_MIN_COSINE = 0.50
UNTRANSLATED_MIN_PAGE_LEAD = 0.02
UNTRANSLATED_MIN_SENTENCE_LOGIT = -3.5
EXTRACTOR_VERSION = 5
RETRIEVAL_LOG = logging.getLogger("uvicorn.error")
MAX_PDF_BYTES = 40 * 1024 * 1024
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] #handles api input


def workspace_owner(token: Annotated[str | None, Header(alias="X-Document-Bridge-Workspace")] = None) -> str:
    if not token or not regex.fullmatch(r"[0-9a-f]{64}", token):
        raise HTTPException(401, "A valid Document Bridge workspace is required.")
    return sha256(token.encode("ascii")).hexdigest()


CurrentWorkspace = Annotated[str, Depends(workspace_owner)]

class Document(BaseModel):
    document_id: str
    filename: str


class SavedDocumentGroup(Document):
    aliases: list[str]


class UploadJob(BaseModel):
    job_id: str
    filename: str
    state: Literal["queued", "running", "cancelling", "cancelled", "complete", "failed"] = "queued"
    stage: str = "queued"
    current: int = 0
    total: int = 0
    document: Document | None = None
    error: str | None = None
    reused_index: bool = False


Progress = Callable[[str, int, int], None]


class UploadCancelled(Exception):
    """Stop an unfinished upload at a safe checkpoint."""


class SearchRequest(BaseModel):
    document_id: ShortText
    question: ShortText


class PageExcerpt(BaseModel):
    source_id: str
    text: str
    page_number: int
    text_origin: Literal["pdf", "ocr"] = "pdf"


class Passage(PageExcerpt):
    continuation: tuple[PageExcerpt, PageExcerpt] | None = None


class IndexedPassage(Passage):
    section_id: str
    section_title: str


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


def section_context(text: str, title: str) -> str:
    return f"{title}\n{text}" if title and not text.startswith(title) else text


def page_chunks(text, page_number, active):
    records, active = page_sections(text, page_number, active)
    chunks = []
    for (section_id, title), paragraphs in groupby(records, key=lambda row: row[:2]):
        chunks.extend((section_id, title, chunk) for chunk in section_chunks(row[2] for row in paragraphs))
    return chunks, active


def is_legacy_nudi(font):
    if not font:
        return False
    name = str(font.get("/BaseFont", "")).rsplit("+", 1)[-1].lstrip("/")
    return name.lower().startswith("nudi") and not font.get("/ToUnicode")


@lru_cache(maxsize=1)
def nudi_converter():
    # Optional local utility: aravindavk/ascii2unicode, GPL-3.0-or-later.
    default = ROOT / "runtime" / "ascii2unicode" / "knconverter"
    converter = Path(os.environ.get("NUDI_CONVERTER_PATH") or default)
    if not converter.is_file():
        return None
    return run_path(str(converter))["process_line"]


def extract_page_text(page, hints=None):
    resources = page.get("/Resources")
    fonts = resources.get_object().get("/Font") if resources else None
    font_objects = [font.get_object() for font in fonts.get_object().values()] if fonts else []
    if not any(is_legacy_nudi(font) for font in font_objects):
        def inspect(run, cm, tm, font, size):
            if hints is not None and (lang := broken_font_run(run, font)):
                hints.add(lang)
        return page.extract_text(visitor_text=inspect)

    convert = nudi_converter()
    if convert is None:
        return None

    def convert_lines(text):
        converted = []
        for line in text.splitlines(keepends=True):
            body = line.rstrip("\r\n")
            converted.append(convert(body) + line[len(body):])
        return "".join(converted)

    # Preserve ordinary text runs on pages that use both legacy and modern fonts.
    if all(is_legacy_nudi(font) or str(font.get("/BaseFont", "")).endswith("ZapfDingbats")
           for font in font_objects):
        return normalize("NFC", convert_lines(page.extract_text()))

    runs = []
    def visit(text, _cm, _tm, font, _size):
        if text and is_legacy_nudi(font):
            strips = text.strip()
            text = text.replace(strips, convert_lines(strips), 1) if strips else text
        runs.append(text)

    page.extract_text(visitor_text=visit)
    return normalize("NFC", "".join(runs))


def broken_pdf_text_language(text: str) -> str | None:
    # Mis-mapped Indic fonts can yield many valid letters with displaced vowel marks.
    # Require repeated broken marks and a dominant script before selecting its OCR model.
    if len(regex.findall(r"(?:^|\s)\p{M}", text)) < 2:
        return None
    language = passage_language(text)
    if language is None:
        return None
    count = len(regex.findall(LANGUAGE_RANGES[language], text))
    if count < max(10, sum(char.isalpha() for char in text) * 0.55):
        return None
    return {"hi": "hin", "kn": "kan", "ta": "tam", "te": "tel", "ml": "mal"}[language]


def extract_passages(file: BinaryIO, document_id: str, progress: Progress | None = None) -> list[IndexedPassage]:
    try:
        reader = PdfReader(file)
        passages = []
        with ExitStack() as stack:
            scanned = {}
            total_pages = len(reader.pages)
            active = ("", "")
            for page_number, page in enumerate(reader.pages, start=1):
                if progress:
                    progress("extracting", page_number, total_pages)
                hints = set()
                extracted = extract_page_text(page, hints)
                text = normalize("NFC", extracted or "")
                origin = "pdf"
                ocr_language = "kan" if extracted is None else broken_pdf_text_language(text)
                if not ocr_language and len(hints) == 1:
                    ocr_language = next(iter(hints))
                # Check image references only when the native layer has no words.
                image = False
                if not regex.search(r"\p{L}", regex.sub(r"(?i)^\s*page\s*\d+\s*$", "", text)):
                    image = bool(len(page.images))
                if needs_ocr(text, image, ocr_language or hints) and page.get_contents() is not None:
                    if progress:
                        progress("ocr", page_number, total_pages)
                    try:
                        if ocr_language not in scanned:
                            scanned[ocr_language] = stack.enter_context(closing(ScannedPdf(file, ocr_language)))
                        recognized = scanned[ocr_language].text(page_number - 1)
                    except OcrUnavailable as error:
                        raise HTTPException(503, str(error)) from error
                    except OcrPageError as error:
                        raise HTTPException(422, f"PDF page {page_number}: {error}") from error
                    if any(char.isalnum() for char in recognized):
                        text, origin = recognized, "ocr"
                    else:
                        text = ""
                chunks, active = page_chunks(text, page_number, active)
                passages.extend(
                    IndexedPassage(source_id=f"{document_id}:p{page_number}:c{index}", text=chunk,
                                   page_number=page_number, text_origin=origin,
                                   section_id=section_id, section_title=title)
                    for index, (section_id, title, chunk) in enumerate(chunks, start=1)
                )
        return passages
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
        self.index_lock = Lock()
        self.reranker = OfflineReranker()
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
            db.execute("""CREATE TABLE IF NOT EXISTS workspace_documents (
                owner TEXT NOT NULL, document_id TEXT NOT NULL, filename TEXT NOT NULL,
                uploaded_at_ns INTEGER NOT NULL, document_type TEXT,
                PRIMARY KEY (owner, document_id),
                FOREIGN KEY (document_id) REFERENCES documents(document_id)
            )""")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'documents' AND type = 'table'").fetchone():
                db.execute("""CREATE TABLE documents (
                    document_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    sha256 TEXT UNIQUE,
                    uploaded_at_ns INTEGER
                )""")
                # Existing indexes already carry the filename and ID on each passage.
                page_size = 1000
                for offset in range(0, self.collection.count(), page_size):
                    result = self.collection.get(limit=page_size, offset=offset, include=["metadatas"])
                    db.executemany(
                        "INSERT OR IGNORE INTO documents (document_id, filename) VALUES (?, ?)",
                        [(row["document_id"], row["filename"]) for row in result["metadatas"]],
                    )
            if not any(row[1] == "uploaded_at_ns" for row in db.execute("PRAGMA table_info(documents)")):
                db.execute("ALTER TABLE documents ADD COLUMN uploaded_at_ns INTEGER")
            old_documents = db.execute(
                "SELECT document_id FROM documents WHERE uploaded_at_ns IS NULL"
            ).fetchall()
            for (document_id,) in old_documents:
                original = self.archive / f"{document_id}.pdf"
                uploaded_at = original.stat().st_mtime_ns if original.is_file() else 0
                db.execute("UPDATE documents SET uploaded_at_ns = ? WHERE document_id = ?", (uploaded_at, document_id))

    def documents(self, owner: str | None = None, *, recent_first: bool = False) -> list[Document]:
        order = "uploaded_at_ns DESC, rowid DESC" if recent_first else "filename COLLATE NOCASE, document_id"
        table = "workspace_documents WHERE owner = ?" if owner is not None else "documents"
        with closing(self.connect_library()) as db:
            return [
                Document(document_id=document_id, filename=filename)
                for document_id, filename in db.execute(
                    f"SELECT document_id, filename FROM {table} ORDER BY {order}",
                    (owner,) if owner is not None else (),
                )
            ]

    def require_document(self, owner: str, document_id: str) -> None:
        with closing(self.connect_library()) as db:
            if not db.execute(
                "SELECT 1 FROM workspace_documents WHERE owner = ? AND document_id = ?", (owner, document_id),
            ).fetchone():
                raise HTTPException(404, "Unknown document_id. Select an indexed PDF.")

    @staticmethod
    def save_workspace_document(db, owner: str, document: Document) -> None:
        db.execute(
            "INSERT INTO workspace_documents (owner, document_id, filename, uploaded_at_ns) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(owner, document_id) DO UPDATE SET "
            "filename = excluded.filename, uploaded_at_ns = excluded.uploaded_at_ns",
            (owner, document.document_id, document.filename, time_ns()),
        )

    @lru_cache(maxsize=4096)
    def indexed_fingerprint(self, document_id: str) -> str:
        rows = self.collection.get(
            where={"document_id": document_id}, include=["documents", "metadatas"],
        )
        pages = sorted(
            (metadata["page_number"], " ".join(text.split()))
            for metadata, text in zip(rows["metadatas"], rows["documents"], strict=True)
        )
        if not pages:
            return document_id
        return sha256(json.dumps(pages, ensure_ascii=False).encode("utf-8")).hexdigest()

    def document_groups(self, owner: str) -> list[SavedDocumentGroup]:
        groups = {}
        for doc in self.documents(owner, recent_first=True):
            key = (doc.filename.casefold(), self.indexed_fingerprint(doc.document_id))
            groups.setdefault(key, []).append(doc)
        result = []
        for copies in groups.values():
            # Prefer an archived original when available. Older IDs stay usable.
            canonical = next(
                (doc for doc in copies if (self.archive / f"{doc.document_id}.pdf").is_file()),
                copies[0],
            )
            result.append(SavedDocumentGroup(
                **canonical.model_dump(),
                aliases=[doc.document_id for doc in copies if doc != canonical],
            ))
        return result

    def index_file(self, file: BinaryIO, filename: str, owner: str, progress: Progress | None = None) -> Document:
        size = file.seek(0, os.SEEK_END)
        file.seek(0)
        if size > MAX_PDF_BYTES:
            raise HTTPException(413, "PDFs must be 40 MB or smaller.")
        digest = file_digest(file, "sha256").hexdigest()
        file.seek(0)
        # Serialize writers in this backend, without holding a catalog transaction
        # during OCR, embedding, archive writes, or Chroma operations.
        with self.index_lock:
            if progress:
                progress("starting", 0, 0)
            with closing(self.connect_library()) as db:
                existing = db.execute(
                    "SELECT d.document_id, EXISTS (SELECT 1 FROM workspace_documents w "
                    "WHERE w.owner = ? AND w.document_id = d.document_id) "
                    "FROM documents d WHERE d.sha256 = ? OR d.document_id = ?", (owner, digest, digest),
                ).fetchone()
            document = Document(document_id=existing[0] if existing else digest, filename=filename)
            passages = self.read_passages(file, document, progress)
            if existing:
                if progress and existing[1]:
                    progress("checking", 0, 0)
                matches = self.index_matches(document, passages)
                if existing[1] and matches:
                    if progress:
                        progress("reusing", 0, 0)
                        progress("saving", 0, 0)
                else:
                    self.replace_passages(document, passages, progress, same_passages=matches)
                with closing(self.connect_library()) as db, db:
                    self.save_workspace_document(db, owner, document)
                return document

            file.seek(0)
            target = self.archive / f"{digest}.pdf"
            temporary = self.archive / f"{digest}.{uuid4().hex}.tmp"
            where = {"document_id": document.document_id}
            created_archive = False
            try:
                with temporary.open("wb") as destination:
                    copyfileobj(file, destination)
                if self.collection.get(where=where, limit=1, include=[])["ids"]:
                    self.collection.delete(where=where)
                self.add(document, passages, progress)

                # Cancellation is accepted until this short publication step.
                if progress:
                    progress("checking", 0, 0)
                self.require_matching_index(document, passages)
                if progress:
                    progress("saving", 0, 0)
                if not target.is_file():
                    temporary.replace(target)
                    created_archive = True
                with closing(self.connect_library()) as db, db:
                    db.execute(
                        "INSERT INTO documents (document_id, filename, sha256, uploaded_at_ns) VALUES (?, ?, ?, ?)",
                        (document.document_id, document.filename, digest, time_ns()),
                    )
                    self.save_workspace_document(db, owner, document)
            except Exception:
                if created_archive:
                    target.unlink(missing_ok=True)
                if self.collection.get(where=where, limit=1, include=[])["ids"]:
                    self.collection.delete(where=where)
                raise
            finally:
                temporary.unlink(missing_ok=True)
            self.lexical_index.cache_clear()
            return document

    @staticmethod
    def read_passages(file: BinaryIO, document: Document, progress: Progress | None) -> list[IndexedPassage]:
        file.seek(0)
        passages = extract_passages(file, document.document_id, progress)
        if not passages:
            raise HTTPException(422, "No readable text was found. Try a clearer scan or a PDF with selectable text.")
        return passages

    def index_matches(self, document: Document, passages: list[IndexedPassage]) -> bool:
        rows = self.collection.get(
            where={"document_id": document.document_id}, include=["documents", "metadatas", "embeddings"],
        )
        if len(rows["ids"]) != len(passages) or rows["embeddings"] is None:
            return False
        expected = {passage.source_id: passage for passage in passages}
        dimension = self.model.get_sentence_embedding_dimension()
        for key, text, meta, vector in zip(rows["ids"], rows["documents"], rows["metadatas"], rows["embeddings"], strict=True):
            passage = expected.get(key)
            if (passage is None or meta.get("source_id") != key or meta.get("page_number") != passage.page_number
                    or meta.get("text_origin", "pdf") != passage.text_origin or text != passage.text
                    or meta.get("section_id") != passage.section_id or meta.get("section_title") != passage.section_title
                    or meta.get("extractor_version") != EXTRACTOR_VERSION
                    or len(vector) != dimension or not 0.98 < sum(float(value)**2 for value in vector) < 1.02):
                return False
        return True

    def require_matching_index(self, document: Document, passages: list[Passage]) -> None:
        if not self.index_matches(document, passages):
            raise HTTPException(500, "The PDF index did not pass its text and page check. Try uploading it again.")

    def embed(self, texts: list[str], *, batch_size: int = 8) -> list[list[float]]:
        with self.model_lock:
            vectors = self.model.encode(texts, normalize_embeddings=True, batch_size=batch_size, show_progress_bar=False)
        return vectors.tolist()

    @staticmethod
    def chunk_metadata(document: Document, passage: IndexedPassage):
        return {**document.model_dump(), **passage.model_dump(exclude={"text", "continuation"}),
                "chunk_id": passage.source_id, "extractor_version": EXTRACTOR_VERSION}

    def add(self, document: Document, passages: list[IndexedPassage], progress: Progress | None = None) -> None:
        batch_size = min(64, self.client.get_max_batch_size())
        for start in range(0, len(passages), batch_size):
            if progress:
                progress("embedding", start, len(passages))
            batch = passages[start : start + batch_size]
            texts = [passage.text for passage in batch]
            embeddings = self.embed([section_context(p.text, p.section_title) for p in batch],
                                    batch_size=INDEX_EMBED_BATCH_SIZE)
            if progress:
                progress("embedding", min(start + batch_size, len(passages)), len(passages))
            self.collection.add(
                ids=[passage.source_id for passage in batch],
                embeddings=embeddings,
                documents=texts,
                metadatas=[self.chunk_metadata(document, passage) for passage in batch],
            )

    def refresh_archived_document(self, document_id: str) -> int:
        """Offline maintenance: rebuild one saved index entry from its archived PDF."""
        document = next((doc for doc in self.documents() if doc.document_id == document_id), None)
        if document is None:
            raise ValueError("Document was not found in the saved library.")
        path = self.archive / f"{document.document_id}.pdf"
        with self.index_lock, path.open("rb") as file:
            passages = self.read_passages(file, document, None)
            self.replace_passages(document, passages)
            return len(passages)

    def replace_passages(
        self, document: Document, passages: list[IndexedPassage], progress: Progress | None = None, *, same_passages: bool = False,
    ) -> None:
        batch_size = self.client.get_max_batch_size()
        if len(passages) > batch_size and not same_passages:
            raise HTTPException(422, "The repaired document cannot be replaced in one index update.")
        texts = [passage.text for passage in passages]
        if progress:
            progress("embedding", 0, len(passages))
        vectors = self.embed([section_context(p.text, p.section_title) for p in passages],
                             batch_size=INDEX_EMBED_BATCH_SIZE)
        ids = [passage.source_id for passage in passages]
        previous = self.collection.get(where={"document_id": document.document_id}, include=[])["ids"]
        if progress:
            progress("saving", 0, 0)
        for offset in range(0, len(passages), batch_size):
            batch = slice(offset, offset + batch_size)
            self.collection.upsert(
                ids=ids[batch], documents=texts[batch], embeddings=vectors[batch],
                metadatas=[self.chunk_metadata(document, passage) for passage in passages[batch]],
            )
        stale = sorted(set(previous) - set(ids))
        if stale:
            self.collection.delete(ids=stale)
        self.indexed_fingerprint.cache_clear()
        self.lexical_index.cache_clear()
        self.require_matching_index(document, passages)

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

    def set_document_type(self, owner: str, document_id: str, document_type: DocumentType) -> None:
        with closing(self.connect_library()) as db, db:
            changed = db.execute(
                "UPDATE workspace_documents SET document_type = ? WHERE owner = ? AND document_id = ?",
                (document_type, owner, document_id),
            ).rowcount
            if not changed:
                raise HTTPException(404, "Unknown document_id. Select an indexed PDF.")

    def library_search(self, owner: str, query: LibraryQuery) -> list[LibraryHit]:
        with closing(self.connect_library()) as db:
            catalog = {
                doc: (name, assigned or infer_document_type(name))
                for doc, name, assigned in db.execute(
                    "SELECT document_id, filename, document_type FROM workspace_documents WHERE owner = ?", (owner,),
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
            if doc not in catalog:
                continue  # A background upload may have written passages before publishing its catalog entry.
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
                text_origin=metadata.get("text_origin", "pdf"),
            ))
            if len(hits) == 8:
                break
        return hits

    @lru_cache(maxsize=8)
    def lexical_index(self, document_id: str):
        rows = self.collection.get(where={"document_id": document_id}, include=["documents", "metadatas"])
        language_counts = Counter()
        for text in rows["documents"]:
            code = passage_language(text)
            if code:
                language_counts[code] += len(text)
        dominant = language_counts.most_common(1)
        language = dominant[0][0] if dominant and dominant[0][1] >= 0.75 * sum(language_counts.values()) else None
        lexicon = BM25Index((key, section_context(text, meta.get("section_title", "")))
                            for key, text, meta in zip(rows["ids"], rows["documents"], rows["metadatas"], strict=True))
        return lexicon, language

    def search(self, owner: str, query: SearchRequest, *, review_uncertain: bool = False) -> list[Passage]:
        where = {"document_id": query.document_id}
        self.require_document(owner, query.document_id)
        lexicon, source_language = self.lexical_index(query.document_id)
        if not lexicon.lengths:
            return []
        queries = [query.question]
        limit = min(SEARCH_POOL_LIMIT, len(lexicon.lengths))
        original = self.collection.query(query_embeddings=self.embed(queries), where=where,
                                         n_results=limit, include=["documents", "distances"])
        dense_ids = [original["ids"][0]]
        dense_distances = [original["distances"][0]]
        question_language = passage_language(query.question)
        if not source_language:
            leading = Counter(passage_language(text) for text in original["documents"][0][:3]).most_common(1)
            if leading and leading[0][1] >= 2:
                source_language = leading[0][0]
        if question_language and source_language and source_language != question_language:
            try:
                translated = translate_question(query.question, source_language)
            except ValueError:
                translated = None
            if translated and passage_language(translated) == source_language:
                queries.append(translated)
                extra = self.collection.query(query_embeddings=self.embed([translated]), where=where,
                                              n_results=limit, include=["distances"])
                dense_ids.extend(extra["ids"])
                dense_distances.extend(extra["distances"])
        lexical_ranks = [lexicon.search(text, SEARCH_POOL_LIMIT) for text in queries]
        ranks = [*dense_ids, *lexical_ranks]
        fused_ids, fused = reciprocal_rank_fusion(ranks, SEARCH_CANDIDATE_LIMIT)
        # Preserve the best original-query matches even when a translation dominates fusion.
        ids = list(dict.fromkeys([*dense_ids[0][:2], *lexical_ranks[0][:2], *fused_ids]))[:SEARCH_CANDIDATE_LIMIT]
        if not ids:
            return []
        rows = self.collection.get(ids=ids, include=["documents", "metadatas"])
        context = dict(zip(rows["ids"], zip(rows["documents"], rows["metadatas"], strict=True), strict=True))
        # A worksheet containing only the question cannot establish the answer.
        evidence = {key: evidence_text(row[0]) for key, row in context.items()}
        ids = [key for key in ids if evidence.get(key)]
        if not ids:
            return []
        try:
            scores = self.reranker.score(queries, [section_context(evidence[key], context[key][1].get("section_title", ""))
                                                    for key in ids])
        except (RuntimeError, OSError) as error:
            RETRIEVAL_LOG.error("Local reranking failed: %s", error)
            raise HTTPException(503, "The local reranker is unavailable. Check its installed model files.") from error
        scored = sorted(zip(ids, scores, strict=True), key=lambda item: (item[1], fused[item[0]]), reverse=True)
        best, best_score = scored[0]
        best_metadata = context[best][1]
        anchor = best_metadata.get("section_id")
        minimum = self.reranker.minimum
        if len(queries) > 1 and best_score < minimum:
            # Compare against a genuinely different page, including when a legacy index lacks sections.
            competing_score = next((score for key, score in scored[1:]
                                    if context[key][1]["page_number"] != best_metadata["page_number"]), None)
            if competing_score is not None and best_score - competing_score >= self.reranker.cross_language_margin:
                minimum = self.reranker.cross_language_minimum
        selected = [key for key, score in scored
                    if score >= max(minimum, best_score - self.reranker.window)
                    and context[key][1].get("section_id") == anchor
                    and (minimum == self.reranker.minimum or context[key][1]["page_number"] == best_metadata["page_number"])
                    ][:SEARCH_RESULT_LIMIT]
        if not selected and len(queries) == 1 and question_language and source_language and question_language != source_language:
            # A failed translation can leave cross-script reranking below its calibrated cutoff.
            # Consider only the dense leader, and insist on a supporting sentence on that page.
            dense_leader = dense_ids[0][0]
            leader_distance = dense_distances[0][0]
            if dense_leader in ids and 1 - leader_distance >= UNTRANSLATED_MIN_COSINE:
                leader_text, leader_metadata = evidence[dense_leader], context[dense_leader][1]
                other_page_distance = next(
                    (distance for key, distance in zip(dense_ids[0], dense_distances[0], strict=True)
                     if key in context and context[key][1]["page_number"] != leader_metadata["page_number"]),
                    None,
                )
                if other_page_distance is not None and other_page_distance - leader_distance >= UNTRANSLATED_MIN_PAGE_LEAD:
                    sentences = [part for part in regex.split(r"(?<=[.!?।॥])\s+", leader_text)
                                 if any(character.isalpha() for character in part)]
                    if sentences:
                        sentence_scores = self.reranker.score(queries, sentences)
                        top = max(range(len(sentences)), key=sentence_scores.__getitem__)
                        if sentence_scores[top] >= UNTRANSLATED_MIN_SENTENCE_LOGIT:
                            selected = [dense_leader]
                            anchor = leader_metadata.get("section_id")
                            context[dense_leader] = sentences[top], leader_metadata
        sentence_match = None
        if not selected:
            # A relevant sentence can be diluted by unrelated text in the same chunk.
            # Recheck a bounded shortlist at the normal score floor.
            sentence_match = self.retry_sentence(queries, scored, evidence)
            if sentence_match:
                key, sentence = sentence_match
                metadata = context[key][1]
                context[key] = sentence, metadata
                anchor = metadata.get("section_id")
                selected = [key]
        needs_review = not selected and review_uncertain
        if needs_review:
            selected = self.review_candidates(scored, dense_ids[0], lexical_ranks[0], context)
            if selected:
                anchor = context[selected[0]][1].get("section_id")
        if os.getenv("RAG_DEBUG") == "1":
            similarities = [dict(zip(keys, (1 - value for value in values), strict=True))
                            for keys, values in zip(dense_ids, dense_distances, strict=True)]
            RETRIEVAL_LOG.info("RAG document=%s translated=%s candidates=%s", query.document_id, len(queries) > 1, [
                {"chunk_id": key, "page": context[key][1]["page_number"], "section": context[key][1].get("section_title"),
                 "cosine": [scores.get(key) for scores in similarities], "rrf": round(fused[key], 5), "reranker": round(score, 4)}
                for key, score in scored
            ])
            RETRIEVAL_LOG.info("RAG review=%s selected context=%s", needs_review, [(key, context[key][0]) for key in selected])
        passages = [
            Passage(source_id=meta["source_id"], text=text, page_number=meta["page_number"],
                    text_origin=meta.get("text_origin", "pdf"))
            for text, meta in (context[key] for key in selected)
        ]
        if passages and not sentence_match:
            passages[0].continuation = self.ocr_page_continuation(query.document_id, passages[0], anchor)
        return passages

    def review_candidates(self, scored, dense, lexical, context):
        # Give the answer verifier intact passages from distinct pages and different search signals.
        eligible = {key for key, _ in scored}
        order = dict.fromkeys([scored[0][0], *lexical[:1], *dense[:1], *(key for key, _ in scored)])
        selected, pages = [], set()
        for key in order:
            if key not in eligible:
                continue
            page = context[key][1]["page_number"]
            if page in pages:
                continue
            pages.add(page)
            selected.append(key)
            if len(selected) == SEARCH_RESULT_LIMIT:
                break
        return selected

    def retry_sentence(self, queries, scored, evidence):
        candidates = []
        for key, _ in scored[:SENTENCE_RETRY_CHUNKS]:
            # OCR sometimes renders list bullets as » and Hindi sentence endings as |.
            sentences = regex.split(r"(?<=[।॥!?！？|])\s*|(?<=\.)\s+|\s+[-–—]?[»➥]\s*", evidence[key])
            candidates.extend((key, sentence.strip()) for sentence in sentences
                              if sum(character.isalpha() for character in sentence) >= 5)
        if not candidates:
            return None
        scores = self.reranker.score(queries, [sentence for _, sentence in candidates])
        best = max(range(len(scores)), key=scores.__getitem__)
        return candidates[best] if scores[best] >= self.reranker.minimum else None

    def ocr_page_continuation(self, document_id: str, passage: Passage, section_id=None) -> tuple[PageExcerpt, PageExcerpt] | None:
        if passage.text_origin != "ocr" or passage.page_number < 2 or not passage.source_id.endswith(":c1"):
            return None
        # A short opening clause may complete a sentence cut off at the previous page boundary.
        opening = " ".join(passage.text.split()).lstrip("| ")
        match = regex.match(r"([^.!?।॥]+[.!?।॥])(?:\s|$)", opening)
        if not match or not 1 <= len(match[1].split()) <= 4 or not match[1][0].isalpha():
            return None
        previous_page = passage.page_number - 1
        rows = self.collection.get(
            where={"$and": [{"document_id": document_id}, {"page_number": previous_page}]},
            include=["documents", "metadatas"],
        )
        chunks = zip(rows["documents"], rows["metadatas"])
        last = max(chunks, key=lambda row: int(row[1]["source_id"].rsplit(":c", 1)[1]), default=None)
        if not last or last[1].get("text_origin") != "ocr" or (section_id and last[1].get("section_id") != section_id):
            return None
        # OCR can append a standalone printed page number after the final line.
        lines = last[0].strip().splitlines()
        if lines and lines[-1].strip().isdecimal():
            lines.pop()
        previous_text = " ".join(" ".join(lines).split())
        tail = regex.split(r"(?<=[.!?।॥])\s+", previous_text)[-1]
        if not 4 <= len(tail.split()) <= 30 or tail[-1] in ".!?।॥":
            return None
        return (
            PageExcerpt(source_id=last[1]["source_id"], text=tail, page_number=previous_page, text_origin="ocr"),
            PageExcerpt(source_id=passage.source_id, text=match[1], page_number=passage.page_number, text_origin="ocr"),
        )


class UploadJobs:
    """A bounded queue for long uploads on this local, single-worker backend."""

    def __init__(self, index: DocumentIndex):
        self.index = index
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf-index")
        self.lock = Lock()
        self.jobs: dict[str, UploadJob] = {}
        self.active: dict[tuple[str, str], str] = {}
        self.owners: dict[str, str] = {}
        self.pending: dict[str, tuple[tuple[str, str], bytes, Future]] = {}

    def submit(self, owner: str, data: bytes, filename: str) -> UploadJob:
        key = (owner, sha256(data).hexdigest())
        with self.lock:
            if key in self.active:
                return self.jobs[self.active[key]]
            if len(self.active) >= 4:
                raise HTTPException(429, "The PDF indexing queue is full. Wait for an upload to finish.")
            completed = [job_id for job_id, job in self.jobs.items() if job.state in {"complete", "failed", "cancelled"}]
            for job_id in completed[:-31]:
                del self.jobs[job_id]
                del self.owners[job_id]
            job = UploadJob(job_id=uuid4().hex, filename=filename)
            self.jobs[job.job_id] = job
            self.active[key] = job.job_id
            self.owners[job.job_id] = owner
            # Only the ID is sent to the executor, so cancelling releases queued PDF bytes.
            future = self.executor.submit(self.run, job.job_id)
            self.pending[job.job_id] = (key, data, future)
            return job

    def find(self, owner: str, job_id: str) -> UploadJob:
        job = self.jobs.get(job_id)
        if job is None or self.owners.get(job_id) != owner:
            raise HTTPException(404, "This indexing job is no longer available. Check Saved PDF or submit it again.")
        return job

    def get(self, owner: str, job_id: str) -> UploadJob:
        with self.lock:
            return self.find(owner, job_id)

    def cancel(self, owner: str, job_id: str) -> UploadJob:
        with self.lock:
            job = self.find(owner, job_id)
            if job.state not in {"queued", "running"} or job.stage == "saving":
                return job

            queued = self.pending.pop(job_id, None)
            if queued:
                key, _, future = queued
                future.cancel()
                state = "cancelled"
            else:
                key = next(key for key, value in self.active.items() if value == job_id)
                state = "cancelling"
            self.active.pop(key, None)
            job = job.model_copy(update={"state": state, "stage": state})
            self.jobs[job_id] = job
            return job

    def run(self, job_id: str):
        with self.lock:
            queued = self.pending.pop(job_id, None)
            if queued is None:
                return
            key, data, _ = queued
            filename = self.jobs[job_id].filename

        def report(stage: str, current: int, total: int):
            with self.lock:
                job = self.jobs[job_id]
                if job.state == "cancelling":
                    raise UploadCancelled()
                self.jobs[job_id] = job.model_copy(update={
                    "state": "running", "stage": stage, "current": current, "total": total,
                    "reused_index": job.reused_index or stage == "reusing",
                })

        try:
            document = self.index.index_file(BytesIO(data), filename, key[0], report)
            changes = {"state": "complete", "stage": "complete", "document": document}
        except UploadCancelled:
            changes = {"state": "cancelled", "stage": "cancelled"}
        except HTTPException as exc:
            changes = {"state": "failed", "stage": "failed", "error": str(exc.detail)}
        except Exception:
            logging.getLogger(__name__).exception("PDF indexing job %s failed", job_id)
            changes = {"state": "failed", "stage": "failed", "error": "The local backend could not index this PDF. Check the backend log."}
        with self.lock:
            job = self.jobs[job_id]
            if job.state == "cancelling":
                changes = {"state": "cancelled", "stage": "cancelled"}
            self.jobs[job_id] = job.model_copy(update=changes)
            if self.active.get(key) == job_id:
                self.active.pop(key)


@asynccontextmanager
async def lifespan(app: FastAPI):
    model_dir = Path(os.environ.get("BGE_MODEL_DIR", ROOT / "models" / "bge-m3"))
    data_dir = Path(os.environ.get("CHROMA_DATA_DIR", ROOT / "data" / "chroma"))
    app.state.index = DocumentIndex(model_dir, data_dir)
    app.state.upload_jobs = UploadJobs(app.state.index)
    try:
        yield
    finally:
        app.state.upload_jobs.executor.shutdown(wait=True)


app = FastAPI(title="Offline multilingual PDF search", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.middleware("http")
async def time_search(request: Request, call_next):
    start = perf_counter()
    response = await call_next(request)
    if request.method == "POST" and request.url.path == "/search":
        response.headers["Server-Timing"] = f"retrieval;dur={(perf_counter() - start) * 1000:.3f}"
    return response


@app.post("/documents", response_model=Document, status_code=201)
def upload(request: Request, file: Annotated[UploadFile, File()], owner: CurrentWorkspace) -> Document:
    filename = (file.filename or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1]
    return request.app.state.index.index_file(file.file, filename or "document.pdf", owner)


@app.post("/documents/jobs", response_model=UploadJob, status_code=202)
def start_upload(request: Request, file: Annotated[UploadFile, File()], owner: CurrentWorkspace) -> UploadJob:
    filename = (file.filename or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1] or "document.pdf"
    if file.size is not None and file.size > MAX_PDF_BYTES:
        raise HTTPException(413, "PDFs must be 40 MB or smaller.")
    data = file.file.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise HTTPException(413, "PDFs must be 40 MB or smaller.")
    return request.app.state.upload_jobs.submit(owner, data, filename)


@app.get("/documents/jobs/{job_id}", response_model=UploadJob)
def upload_status(request: Request, job_id: str, owner: CurrentWorkspace) -> UploadJob:
    return request.app.state.upload_jobs.get(owner, job_id)


@app.delete("/documents/jobs/{job_id}", response_model=UploadJob)
def cancel_upload(request: Request, job_id: str, owner: CurrentWorkspace) -> UploadJob:
    return request.app.state.upload_jobs.cancel(owner, job_id)


@app.get("/documents", response_model=list[Document])
def list_documents(request: Request, owner: CurrentWorkspace) -> list[Document]:
    return request.app.state.index.documents(owner)


@app.get("/documents/groups", response_model=list[SavedDocumentGroup])
def list_document_groups(request: Request, owner: CurrentWorkspace) -> list[SavedDocumentGroup]:
    return request.app.state.index.document_groups(owner)


@app.post("/search", response_model=SearchResult)
def search(request: Request, query: SearchRequest, owner: CurrentWorkspace) -> SearchResult:
    review_uncertain = request.headers.get("X-Document-Bridge-Evidence-Review") == "1"
    return SearchResult(passages=request.app.state.index.search(owner, query, review_uncertain=review_uncertain))


@app.get("/documents/{document_id}/vocabulary/{language}", response_model=list[str])
def vocabulary(request: Request, document_id: str, language: Literal["hi", "kn", "ta", "te", "ml"], owner: CurrentWorkspace) -> list[str]:
    request.app.state.index.require_document(owner, document_id)
    return request.app.state.index.vocabulary(document_id, language)


@app.post("/library/search", response_model=list[LibraryHit])
def search_library(request: Request, query: LibraryQuery, owner: CurrentWorkspace) -> list[LibraryHit]:
    return request.app.state.index.library_search(owner, query)


@app.put("/documents/{document_id}/type/{document_type}")
def set_document_type(request: Request, document_id: str, document_type: DocumentType, owner: CurrentWorkspace):
    request.app.state.index.set_document_type(owner, document_id, document_type)
    return {"document_type": document_type}
