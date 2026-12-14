import csv
from html import escape
import json
from math import isfinite
import os
from pathlib import Path
from statistics import mean, median

import streamlit as st

from languages import LANGUAGES, detect_question_language


ROOT = Path(__file__).resolve().parent
NOT_MEASURED = "Not yet measured"
QUESTION_LANGUAGES = dict(zip(("hi", "kn", "ta", "te", "ml"), LANGUAGES.values()))


def load_retrieval():
    configured = os.getenv("RETRIEVAL_RESULTS_PATH")
    shared = [
        ROOT.parent / "data" / "evaluation" / "results.json",
        ROOT.parent / "Document-Bridge" / "data" / "evaluation" / "results.json",
    ]
    candidates = [(Path(configured).expanduser(), "Configured retrieval evaluation")] if configured else []
    candidates += [(path, "Shared retrieval evaluation") for path in shared]
    candidates.append((ROOT / "retrieval-smoke.json", "Local fixture"))
    for path, title in candidates:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            rows = payload.get("questions") if isinstance(payload, dict) else payload
            if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
                raise ValueError("Expected evaluation rows")
        except (OSError, ValueError) as exc:
            return [], title, {}, f"Could not read the retrieval evaluation ({path.name}): {exc}"
        if rows:
            return rows, title, payload if isinstance(payload, dict) else {}, None
    return [], "", {}, None


def load_answer_grades():
    path = ROOT / "evaluation.csv"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [
            (QUESTION_LANGUAGES.get(row.get("question_language"), row.get("question_language"))
             or detect_question_language(row.get("question", "")), row["correctness"].strip().lower() == "pass")
            for row in csv.DictReader(file)
            if (row.get("answerable") or "").strip().lower() == "yes"
            and (row.get("correctness") or "").strip().lower() in {"pass", "fail"}
        ]


def numeric(rows, field, minimum=0, maximum=float("inf")):
    return [value for row in rows if type(value := row.get(field)) in (int, float)
            and isfinite(value) and minimum <= value <= maximum]


def percent(values):
    return f"{mean(values):.1%}" if values else NOT_MEASURED


def hit_results(rows):
    return [row["hit_at_3"] for row in rows if type(row.get("hit_at_3")) is bool]


def show_metrics(metrics):
    items = "".join(
        f'<div class="metric-card"><dt>{escape(label)}</dt><dd>{escape(value)}</dd>'
        f'<div class="metric-note">{escape(note)}</div></div>'
        for label, value, note in metrics
    )
    st.html(f'<dl class="metric-grid">{items}</dl>')


def show_performance():
    st.title("Performance")
    rows, title, metadata, warning = load_retrieval()
    if warning:
        st.warning(warning)
    try:
        grades = load_answer_grades()
    except (OSError, csv.Error):
        grades = []
        st.warning("The answer grading file could not be read.")

    if title:
        st.caption(f"{title} · {len(rows)} questions")
    if title.startswith("Local fixture"):
        st.caption("These measurements cover the equipment test fixture. The shared benchmark is pending.")
    hits = hit_results(rows)
    times = numeric(rows, "retrieval_ms")
    metrics = [
        ("Answer accuracy", percent([grade for _, grade in grades]), "Fully correct graded answerable questions"),
        ("Hit@3", percent(hits), f"{sum(hits)} of {len(hits)} answerable questions hit" if hits else "At least one correct passage"),
        ("Median retrieval", f"{median(times):.1f} ms" if times else NOT_MEASURED, "All timed retrieval requests"),
        ("Precision@3", percent(numeric(rows, "precision_at_3", maximum=1)), "Relevant results divided by three"),
        ("Recall@3", percent(numeric(rows, "recall_at_3", maximum=1)), "Share of all labeled passages retrieved"),
    ]
    if metadata.get("confidence_calibrated") is True:
        metrics.append(("Calibrated confidence", percent(numeric(rows, "calibrated_confidence", maximum=1)),
                        "Mean across scored questions"))
    similarities = numeric(
        [p for row in rows for p in (row.get("passages") or []) if isinstance(p, dict)],
        "cosine_similarity", minimum=-1, maximum=1,
    )
    if similarities:
        metrics.append(("Retrieval similarity", f"{mean(similarities):.3f}", "Mean cosine similarity of returned passages"))
    show_metrics(metrics)

    st.subheader("By question language")
    breakdown = []
    for code, label in QUESTION_LANGUAGES.items():
        group = [row for row in rows if row.get("language") in (code, label)]
        group_hits = hit_results(group)
        group_times = numeric(group, "retrieval_ms")
        breakdown.append({
            "Question language": label,
            "Answerable": len(group_hits),
            "Unanswerable": sum("expected" in item and item["expected"] is None for item in group),
            "Hit@3": percent(group_hits),
            "Mean retrieval": f"{mean(group_times):.1f} ms" if group_times else NOT_MEASURED,
            "Median retrieval": f"{median(group_times):.1f} ms" if group_times else NOT_MEASURED,
            "Answer accuracy": percent([correct for lang, correct in grades if lang == label]),
            "Precision@3": percent(numeric(group, "precision_at_3", maximum=1)),
            "Recall@3": percent(numeric(group, "recall_at_3", maximum=1)),
        })
    st.dataframe(breakdown, hide_index=True, width="stretch")

    st.subheader("Question-level results")
    if not rows:
        st.info("No question-level retrieval results are available yet.")
        return
    filter_label = st.selectbox("Question language", ["All languages", *QUESTION_LANGUAGES.values()],
                                key="performance_language")
    questions = []
    for row in rows:
        language = QUESTION_LANGUAGES.get(row.get("language"), row.get("language", "—"))
        if filter_label != "All languages" and language != filter_label:
            continue
        expected = row.get("expected")
        pages = [str(p["page_number"]) for p in (row.get("passages") or [])
                 if isinstance(p, dict) and p.get("page_number") is not None]
        hit = row.get("hit_at_3")
        elapsed = numeric([row], "retrieval_ms")
        questions.append({
            "Language": language,
            "Question": row.get("question") or row.get("id", "—"),
            "Expected page": str(expected.get("page_number", "—")) if isinstance(expected, dict) else "—",
            "Retrieved pages": ", ".join(pages) or "—",
            "Hit@3": "Hit" if hit is True else "Miss" if hit is False else "—",
            "Retrieval (ms)": round(elapsed[0], 1) if elapsed else None,
        })
    st.dataframe(questions, hide_index=True, width="stretch",
                 column_config={"Question": st.column_config.TextColumn(width="large")})
