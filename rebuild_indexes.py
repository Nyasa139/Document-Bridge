"""Rebuild archived PDFs in an offline copy of the Document Bridge data store."""

import argparse
import os
from pathlib import Path
from time import perf_counter

from backend import EXTRACTOR_VERSION, ROOT, DocumentIndex


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path, help="Copy of Chroma data, the catalog and PDF archives.")
    parser.add_argument("--document", action="append", default=[], help="Optional exact document ID to rebuild.")
    args = parser.parse_args()
    folder = args.data_dir.resolve()
    if not (folder / "document-library.sqlite3").is_file() or not (folder / "chroma.sqlite3").is_file():
        parser.error("Point --data-dir at a complete copy of an existing data store.")
    model = Path(os.getenv("BGE_MODEL_DIR", ROOT / "models" / "bge-m3"))
    index = DocumentIndex(model, folder)
    rebuilt, current, missing, failures = 0, 0, 0, 0
    for document in index.documents():
        if args.document and document.document_id not in args.document:
            continue
        archive = index.archive / f"{document.document_id}.pdf"
        if not archive.is_file():
            missing += 1
            continue
        metadata = index.collection.get(where={"document_id": document.document_id}, include=["metadatas"])["metadatas"]
        if metadata and all(row.get("extractor_version") == EXTRACTOR_VERSION for row in metadata):
            current += 1
            continue
        start = perf_counter()
        try:
            count = index.refresh_archived_document(document.document_id)
            rebuilt += 1
            print(f"Rebuilt {document.filename}: {count} chunks in {perf_counter() - start:.1f} s", flush=True)
        except Exception as exc:
            failures += 1
            print(f"Could not rebuild {document.filename}: {exc}", flush=True)
    print(f"Rebuilt {rebuilt}; current {current}; originals unavailable {missing}; errors {failures}.", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
