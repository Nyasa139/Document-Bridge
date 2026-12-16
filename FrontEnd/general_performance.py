import csv
import json
import os
from pathlib import Path
from statistics import mean

import streamlit as st

from ui_language import tr


ROOT = Path(__file__).resolve().parent
SHARED_RETRIEVAL_REPORT = ROOT.parent / "Document-Bridge" / "data" / "evaluation" / "results.json"


def retrieval_scores(rows):
    precision = []
    recall = []
    for row in rows:
        relevant = set(row.get("relevant_source_ids") or [])
        if not relevant:
            continue
        retrieved = {passage["source_id"] for passage in row["passages"][:3]}
        hits = len(retrieved & relevant)
        precision.append(hits / 3)
        recall.append(hits / len(relevant))
    if not precision:
        return None
    p, r = mean(precision), mean(recall)
    return 2 * p * r / (p + r) if p + r else 0, p, r, len(precision)


def answer_accuracy():
    for filename, label in (
        ("evaluation.csv", "Shared answer evaluation"),
        ("model-smoke.csv", "Equipment PDF answer check"),
    ):
        path = ROOT / filename
        if not path.is_file():
            continue
        with path.open(encoding="utf-8-sig", newline="") as file:
            grades = [
                row.get("correctness", "").strip().lower()
                for row in csv.DictReader(file) if row.get("answerable", "").strip().lower() == "yes"
            ]
        graded = [grade for grade in grades if grade in ("pass", "fail")]
        if graded:
            return graded.count("pass"), len(graded), label
    return None


def show_general_performance():
    with st.container(key="general_performance"):
        st.subheader(tr("General performance"))
        report = Path(os.environ.get("RETRIEVAL_RESULTS_PATH", SHARED_RETRIEVAL_REPORT))
        if report.is_file():
            retrieval_label = "Shared retrieval evaluation"
        else:
            report = ROOT / "retrieval-smoke.json"
            retrieval_label = "Equipment PDF retrieval check"
        try:
            scores = retrieval_scores(json.loads(report.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            scores = None
            st.warning("Could not read the labeled retrieval results.")
        try:
            accuracy = answer_accuracy()
        except OSError:
            accuracy = None
            st.warning("Could not read the graded answer results.")

        f1, precision, recall, answer = st.columns(4)
        for column, label, index in (
            (f1, "Retrieval F1@3", 0),
            (precision, "Precision@3", 1),
            (recall, "Recall@3", 2),
        ):
            column.metric(tr(label), f"{scores[index]:.1%}" if scores else tr("Not yet measured"), border=True)
        answer.metric(tr("Sarvam answer accuracy"),
                      f"{accuracy[0] / accuracy[1]:.1%}" if accuracy else tr("Not yet measured"), border=True)

        if scores:
            st.caption(f"{retrieval_label} · {scores[3]} labeled questions. Precision and recall use the top "
                       "three passages. F1 combines their averages.")
        else:
            st.caption("Retrieval F1, precision, and recall require passage-level relevance labels.")
        if accuracy:
            correct, graded, label = accuracy
            st.caption(f"{label} · {correct} of {graded} graded answerable questions fully correct.")
        else:
            st.caption("Sarvam answer accuracy requires graded benchmark answers.")
