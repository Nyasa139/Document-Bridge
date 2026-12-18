import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median
from typing import Annotated, Literal
from unicodedata import normalize

import httpx
from secrets import token_hex
from pydantic import BaseModel, Field, StringConstraints

LANGUAGES = {"hi": "Hindi", "kn": "Kannada", "ta": "Tamil", "te": "Telugu", "ml": "Malayalam"}
Language = Literal["hi", "kn", "ta", "te", "ml"]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ExpectedPassage(BaseModel):
    text: Text
    page_number: Annotated[int, Field(ge=1)]


class Question(BaseModel):
    id: Text
    language: Language
    pdf: Text
    question: Text
    expected: ExpectedPassage | None


class Dataset(BaseModel):
    questions: list[Question]


def normalized(text: str) -> str:
    return " ".join(normalize("NFC", text).split())


def run_questions(dataset: Dataset, manifest: Path, client: httpx.Client) -> list[dict]:
    document_ids = {}
    results = []
    for question in dataset.questions:
        pdf = (manifest.parent / question.pdf).resolve()
        if pdf not in document_ids:
            with pdf.open("rb") as file:
                upload = client.post("/documents", files={"file": (pdf.name, file, "application/pdf")})
            upload.raise_for_status()
            document_ids[pdf] = upload.json()["document_id"]

        response = client.post("/search", json={"document_id": document_ids[pdf], "question": question.question})
        response.raise_for_status()
        passages = response.json()["passages"]
        duration_ms = float(response.headers["Server-Timing"].removeprefix("retrieval;dur="))
        hit = None
        if question.expected is not None:
            hit = any(
                passage["page_number"] == question.expected.page_number
                and normalized(question.expected.text) in normalized(passage["text"])
                for passage in passages
            )
        results.append({**question.model_dump(), "hit_at_3": hit, "retrieval_ms": duration_ms, "passages": passages})
    return results


def report(results: list[dict]) -> str:
    lines = [
        "# Retrieval evaluation",
        "",
        "Hit@3 uses answerable questions only. Retrieval time includes all questions in each row.",
        "",
        "| Question language | Answerable | Unanswerable | Hits | Hit@3 | Mean (ms) | Median (ms) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    groups = [(label, [r for r in results if r["language"] == code]) for code, label in LANGUAGES.items()]
    for label, group in [*groups, ("Overall", results)]:
        answerable = [item for item in group if item["expected"] is not None]
        hits = sum(item["hit_at_3"] for item in answerable)
        hit_rate = f"{hits / len(answerable):.1%}" if answerable else "—"
        times = [item["retrieval_ms"] for item in group]
        mean_ms, median_ms = (f"{mean(times):.1f}", f"{median(times):.1f}") if times else ("—", "—")
        lines.append(f"| {label} | {len(answerable)} | {len(group) - len(answerable)} | {hits} | {hit_rate} | {mean_ms} | {median_ms} |")
    return "\n".join(lines) + "\n"


def write_json(path: Path, data: list[dict]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the 25 labeled questions against the local backend.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, default=Path("data/evaluation"))
    args = parser.parse_args()

    dataset = Dataset.model_validate_json(args.manifest.read_text(encoding="utf-8-sig"))
    counts = Counter(question.expected is not None for question in dataset.questions)
    if counts != {True: 20, False: 5} or {q.language for q in dataset.questions} != set(LANGUAGES):
        parser.error("Use 20 answerable and 5 unanswerable questions covering all five languages.")
    if len({question.id for question in dataset.questions}) != len(dataset.questions):
        parser.error("Each question ID must be unique.")

    headers = {"X-Document-Bridge-Workspace": token_hex(32)}
    with httpx.Client(base_url=args.api, timeout=600, trust_env=False, headers=headers) as client:
        results = run_questions(dataset, args.manifest, client)
    args.output.mkdir(parents=True, exist_ok=True)
    summary = report(results)
    (args.output / "report.md").write_text(summary, encoding="utf-8")
    write_json(args.output / "results.json", results)
    write_json(args.output / "unanswerable.json", [item for item in results if item["expected"] is None])
    print(summary)


if __name__ == "__main__":
    main()
