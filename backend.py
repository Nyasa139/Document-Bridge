import os

# Set these before importing the model and storage libraries.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ANONYMIZED_TELEMETRY"] = "FALSE"

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Annotated, BinaryIO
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


def chunk_page(text: str) -> Iterator[str]:
    text = text.strip()
    # A long run without spaces can still be split between complete Indic characters.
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

    def search(self, query: SearchRequest) -> list[Passage]:
        where = {"document_id": query.document_id}
        # Up to three matches may exist. This also avoids embedding queries for unknown PDFs.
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
    document = Document(document_id=uuid4().hex, filename=filename or "document.pdf")
    passages = extract_passages(file.file, document.document_id)
    if not passages:
        raise HTTPException(422, "No selectable text was found. This PDF may require OCR before upload.")
    request.app.state.index.add(document, passages)
    return document


@app.post("/search", response_model=SearchResult)
def search(request: Request, query: SearchRequest) -> SearchResult:
    return SearchResult(passages=request.app.state.index.search(query))
