import sqlite3
from statistics import mean

import streamlit as st

from ui_language import tr, choice_translation

from general_performance import show_general_performance
from history import OUTCOMES, load_history, local_time


def average_seconds(entries, key):
    times = [entry[key] for entry in entries if entry[key] is not None]
    return f"{mean(times):.2f} s" if times else "—"


def show_performance():
    st.title(tr("Performance"))
    show_general_performance()
    st.divider()
    st.subheader(tr("Your questions"))
    st.caption("Measurements from questions you submitted in Ask Documents.")
    try:
        entries = load_history()
    except (OSError, sqlite3.Error):
        st.error("Could not read the saved question measurements.")
        return
    if not entries:
        st.info("Send a question to record its timings and citation outcome.")
        return

    filters = {"All questions": None, "Saved PDFs": "Indexed PDF", "Sample passages": "Sample passage"}
    scope = st.radio(tr("Question source"), list(filters), horizontal=True, format_func=choice_translation())
    if filters[scope]:
        entries = [entry for entry in entries if entry["mode"] == filters[scope]]
    if not entries:
        st.info("No questions recorded for this source yet.")
        return

    with st.container(key="performance_summary"):
        count, retrieval, generation, total = st.columns(4)
        count.metric(tr("Questions"), len(entries), border=True)
        retrieval.metric(tr("Avg. retrieval"), average_seconds(entries, "retrieval_s"), border=True)
        generation.metric(tr("Avg. generation"), average_seconds(entries, "generation_s"), border=True)
        total.metric(tr("Avg. total"), average_seconds(entries, "total_s"), border=True)

        answered = sum(entry["outcome"] == "answered" for entry in entries)
        abstained = sum(entry["outcome"] == "abstained" for entry in entries)
        failed = len(entries) - answered - abstained
        st.caption(f"{answered} answered with sources · {abstained} without supporting evidence · {failed} failed")
        ratings = [entry["rating"] for entry in entries if entry.get("rating") in ("Correct", "Incorrect")]
        if ratings:
            correct = ratings.count("Correct")
            st.caption(f"User-rated correctness · {correct}/{len(ratings)} correct ({correct / len(ratings):.0%})")
        else:
            st.caption("Rate answers in History to measure correctness.")

    st.subheader(tr("Question timings"))
    st.dataframe([
        {
            tr("Asked at"): local_time(entry),
            tr("Question"): entry["question"],
            tr("Document"): entry["filename"],
            tr("Answer language"): entry["language"],
            tr("Outcome"): tr(OUTCOMES[entry["outcome"]]),
            tr("Retrieval (s)"): entry["retrieval_s"],
            tr("Generation (s)"): entry["generation_s"],
            tr("Total (s)"): entry["total_s"],
            tr("Retrieved pages"): ", ".join(map(str, dict.fromkeys(entry["retrieved_pages"]))),
            tr("Cited pages"): ", ".join(map(str, dict.fromkeys(
                source["page_number"] for source in entry["result"][1]
            ))) if entry["result"] else "",
            tr("Your rating"): tr(entry["rating"]) if entry.get("rating") else "—",
        }
        for entry in entries
    ], hide_index=True, width="stretch", column_config={
        tr("Retrieval (s)"): st.column_config.NumberColumn(format="%.2f"),
        tr("Generation (s)"): st.column_config.NumberColumn(format="%.2f"),
        tr("Total (s)"): st.column_config.NumberColumn(format="%.2f"),
        tr("Question"): st.column_config.TextColumn(width="large"),
    })
    st.caption("Retrieval covers PDF search. Generation covers completed Sarvam calls. "
               "Total includes search, generation, and citation preparation through completion or failure.")
