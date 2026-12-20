"""Run separate retrieval and answer checks against a local Document Bridge service."""

import argparse
import json
import os
from pathlib import Path
from secrets import token_hex
import sys
from time import perf_counter

import requests


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON with documents and labeled cases.")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--token-file", type=Path, help="Reuse a test workspace and pre-indexed document IDs.")
    parser.add_argument("--answers", action="store_true", help="Also send the returned passages to local Sarvam.")
    parser.add_argument("--frontend-client", type=Path, help="Directory containing the existing client.py.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    token = args.token_file.read_text().strip() if args.token_file else token_hex(32)
    headers = {"X-Document-Bridge-Workspace": token}
    rows = []
    if args.answers:
        location = args.frontend_client or Path(__file__).resolve().parent / "FrontEnd"
        sys.path.insert(0, str(location.resolve()))
        os.environ["DOCUMENT_BRIDGE_WORKSPACE_TOKEN"] = token
        from client import generate

    base = args.api.rstrip("/")
    with requests.Session() as session:
        session.headers.update(headers)
        session.trust_env = False
        documents = data.get("document_ids", {}).copy()
        for name, filename in data.get("documents", {}).items():
            path = args.manifest.parent / filename
            with path.open("rb") as pdf:
                upload = session.post(base+"/documents", files={"file": (path.name, pdf, "application/pdf")}, timeout=600)
            upload.raise_for_status()
            documents[name] = upload.json()["document_id"]
        for case in data["cases"]:
            start = perf_counter()
            search = session.post(base+"/search", json={"document_id": documents[case["document"]], "question": case["question"]}, timeout=600)
            search.raise_for_status()
            passages = search.json()["passages"]
            pages = [item["page_number"] for item in passages]
            expected = case["expected_pages"]
            row = {**case, "retrieved_pages": pages,
                   "retrieval_pass": bool(set(pages) & set(expected)) if expected else not pages,
                   "retrieval_seconds": round(perf_counter() - start, 2)}
            if args.answers:
                try:
                    answer, cited, elapsed = generate(case["question"], case["language"], passages)
                    row.update(answer=answer, cited_pages=[item["page_number"] for item in cited],
                               answer_seconds=round(elapsed, 2), abstained=not cited)
                except Exception as exc:
                    row["answer_error"] = str(exc)
            rows.append(row)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(row["id"], row["retrieved_pages"], row["retrieval_pass"], row.get("answer", row.get("answer_error", "")), flush=True)
    print(f"Retrieval passed {sum(row['retrieval_pass'] for row in rows)}/{len(rows)} cases. "
          "Grade answer wording separately against the reference answers and cited text.")


if __name__ == "__main__":
    main()
