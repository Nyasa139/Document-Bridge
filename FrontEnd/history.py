from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

import streamlit as st

from ui_language import open_tab, tr, choice_translation

from source_view import show_sources


HISTORY_PATH = Path(os.getenv("DOCUMENT_BRIDGE_HISTORY_PATH", Path(__file__).resolve().parent / "data" / "history.sqlite3"))
OUTCOMES = {"answered": "Answered with sources", "abstained": "No supporting evidence", "failed": "Failed"}


def connect_history():
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(HISTORY_PATH, timeout=10)


def save_turn(mode, document, filename, question, language, result, performance):
    outcome = "failed" if result is None else ("answered" if result[1] else "abstained")
    entry = {
        "mode": mode, "document": document, "filename": filename, "question": question,
        "language": language, "outcome": outcome, "result": result, **performance,
    }
    with closing(connect_history()) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS history (
            id TEXT PRIMARY KEY, asked_at TEXT NOT NULL, details TEXT NOT NULL
        )""")
        db.execute(
            "INSERT INTO history VALUES (?, ?, ?)",
            (uuid4().hex, datetime.now(timezone.utc).isoformat(), json.dumps(entry, ensure_ascii=False)),
        )


def load_history():
    if not HISTORY_PATH.is_file():
        return []
    with closing(connect_history()) as db:
        return [
            {"id": key, "asked_at": asked_at, **json.loads(details)}
            for key, asked_at, details in db.execute(
                "SELECT id, asked_at, details FROM history ORDER BY asked_at DESC"
            )
        ]


def local_time(entry):
    return datetime.fromisoformat(entry["asked_at"]).astimezone().strftime("%d %b %Y, %H:%M:%S")


def rate_answer(entry_id, rating):
    try:
        with closing(connect_history()) as db, db:
            db.execute(
                "UPDATE history SET details = json_set(details, '$.rating', ?) WHERE id = ?",
                (rating, entry_id),
            )
    except (OSError, sqlite3.Error):
        st.session_state.history_rating_error = True


def save_rating(entry_id):
    selected = st.session_state[f"rate_{entry_id}"]
    rate_answer(entry_id, None if selected == "Unrated" else selected)


def reopen_pdf(document_id):
    open_tab("Ask Documents")
    st.session_state.passage_source = "Indexed PDF"
    st.session_state.indexed_doc = document_id


def show_history():
    st.title(tr("History"))
    if st.session_state.pop("history_rating_error", False):
        st.error("Could not save your answer rating.")
    try:
        entries = load_history()
    except (OSError, sqlite3.Error):
        st.error("Could not read your local question history.")
        return
    if not entries:
        st.info("Send a question from Ask Documents to start your history.")
        return

    documents = {(row["mode"], row["document"]): row["filename"] for row in entries}
    all_documents = tr("All documents")
    selected = st.selectbox(
        tr("Filter by document"), [None, *documents], key="history_document",
        format_func=lambda value: all_documents if value is None else
        (f"{documents[value]} · sample" if value[0] == "Sample passage" else
         f"{documents[value]} · {value[1][-8:]}"),
    )
    if selected is not None:
        entries = [row for row in entries if (row["mode"], row["document"]) == selected]
        if selected[0] == "Indexed PDF":
            st.button(tr("Ask this PDF"), icon=":material/arrow_forward:", on_click=reopen_pdf, args=(selected[1],))

    st.dataframe([
        {
            tr("Asked at"): local_time(row),
            tr("Document"): row["filename"],
            tr("Question"): row["question"],
            tr("Answer language"): row["language"],
            tr("Outcome"): tr(OUTCOMES[row["outcome"]]),
            tr("Your rating"): tr(row["rating"]) if row.get("rating") else "—",
        }
        for row in entries
    ], hide_index=True, width="stretch")
    by_id = {row["id"]: row for row in entries}
    entry_id = st.selectbox(
        tr("View answer and sources"), list(by_id), index=None,
        format_func=lambda key: f"{local_time(by_id[key])} · {by_id[key]['question']}",
        placeholder=tr("Choose a question"),
    )
    if entry_id is not None:
        row = by_id[entry_id]
        if row["result"]:
            answer, sources, _ = row["result"]
            st.text(answer)
            show_sources(sources)
            ratings = ("Unrated", "Correct", "Incorrect")
            st.radio(
                tr("Was this answer correct?"), ratings, index=ratings.index(row.get("rating") or "Unrated"),
                key=f"rate_{entry_id}", horizontal=True, format_func=choice_translation(), on_change=save_rating, args=(entry_id,),
            )
        else:
            st.info("This attempt did not complete. Send the question again from Ask Documents.")
