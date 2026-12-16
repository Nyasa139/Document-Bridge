from base64 import b64encode
from collections import Counter
from functools import lru_cache
from pathlib import Path
from html import escape
import sqlite3
from time import perf_counter

import streamlit as st

from ui_language import LOCALES, NAVIGATION, open_tab, tr, update_navigation, choice_translation

from client import SAMPLES, ServiceError, generate, list_documents, search, upload
from history import save_turn, show_history
from keyboard import show_keyboard
from languages import LANGUAGES, detect_question_language
from performance import show_performance
from source_view import show_sources
from speech import SpeechError, playback_at_speed, read_aloud
from voice_question import clear_transcript, voice_panel


ROOT = Path(__file__).resolve().parent
AUTO_LANGUAGE = "Match question"
LANGUAGE_LABELS = {name: script for script, name in LANGUAGES.items()}


def show_home():
    with st.container(key="project_home"):
        st.title(tr("Ask your documents in your own language."))
        st.markdown(tr(
            "Home intro",
            fallback="Document Bridge is an offline AI assistant for PDFs in Hindi, Kannada, Tamil, Telugu, "
                     "and Malayalam. Upload a document, ask a question in the same or a different supported "
                     "language, and get an answer with the original source passage and page number. "
                     "The app searches across languages without an intermediate English translation step.",
        ))
        with st.container(key="home_actions", horizontal=True, horizontal_alignment="center"):
            st.button(tr("Start asking"), type="primary", icon=":material/arrow_forward:",
                      on_click=open_tab, args=("Ask Documents",))
        steps = ("Upload a PDF", "Ask a question", "Verify the source")
        st.html('<ol class="home-workflow">' + "".join(f"<li>{escape(tr(step))}</li>" for step in steps) + "</ol>")
        languages, example = st.columns([1, 1.35], gap="medium")
        with languages:
            st.subheader(tr("Supported languages"))
            st.html('<ul class="home-languages">' + "".join(f"<li>{escape(script)}</li>" for script in LANGUAGES)
                    + "</ul>")
        with example:
            st.subheader(tr("Cross-language example"))
            st.markdown(tr(
                "Home example",
                fallback="Upload a Tamil equipment manual, ask a question in Telugu, and get a Telugu answer "
                         "with the original Tamil source.",
            ))


def document_controls():
    st.subheader(tr("Document"))
    mode = st.radio(tr("Passage source"), ["Indexed PDF", "Sample passage"], horizontal=True, key="passage_source", format_func=choice_translation())
    if mode == "Indexed PDF":
        try:
            docs = list_documents()
            st.session_state.documents = docs
        except ServiceError:
            docs = st.session_state.setdefault("documents", {})
            st.warning("Could not load the saved PDF library. Check that the local PDF backend is running.")
        library = st.container()
        with st.expander(tr("Add a PDF"), expanded=not docs):
            pdf = st.file_uploader(tr("PDF to index"), type="pdf")
            if st.button(tr("Upload and index"), disabled=pdf is None, icon=":material/upload:"):
                with st.status(tr("Indexing PDF…"), expanded=True) as status:
                    st.write("Extracting PDF text and creating BGE-M3 embeddings for the search index.")
                    try:
                        doc = upload(pdf)
                        docs[doc["document_id"]] = doc["filename"]
                        st.session_state.indexed_doc = doc["document_id"]
                        status.update(label=tr("PDF ready for questions"), state="complete", expanded=False)
                    except ServiceError as exc:
                        status.update(label=tr("PDF indexing failed"), state="error")
                        st.error(str(exc))
        counts = Counter(docs.values())
        labels = {key: name if counts[name] == 1 else f"{name} · {key[-8:]}" for key, name in docs.items()}
        with library:
            document = st.selectbox(tr("Saved PDF"), list(docs), format_func=labels.get, key="indexed_doc",
                                    disabled=not docs, placeholder="Upload and index a PDF")
        filename = docs.get(document)

    else:
        document = st.selectbox(tr("Sample document"), list(SAMPLES), key="sample_doc")
        st.caption("Uses a built-in passage with local Sarvam.")
        st.text(SAMPLES[document])
        filename = document

    st.selectbox(
        tr("Answer language"), [AUTO_LANGUAGE, *LANGUAGE_LABELS], key="answer_language_setting",
        format_func=choice_translation(LANGUAGE_LABELS),
        help="Match the question’s script or choose a language for the reply. Search uses your original question.",
    )
    return mode, document, filename


def queue_question(mode, document):
    question = st.session_state.question_text.strip()
    choice = st.session_state.answer_language_setting
    language = detect_question_language(question) if choice == AUTO_LANGUAGE else choice
    if document and question and language:
        st.session_state.pop("current_turn", None)
        st.session_state.pending_question = (mode, document, question, language)
        st.session_state.question_text = ""


def question_composer(mode, document):
    question = st.text_area(tr("Question"), key="question_text", height=100,
                            placeholder=tr("Ask about your document…")).strip()
    tools, send = st.columns([3, 1], vertical_alignment="center")
    with tools.container(horizontal=True, gap="small"):
        if st.button(tr("Keyboard"), icon=":material/keyboard:", help="Open the virtual keyboard"):
            show_keyboard()
        if st.button(tr("Ask by voice"), icon=":material/mic:", on_click=clear_transcript):
            voice_panel(mode, document)
    automatic = st.session_state.answer_language_setting == AUTO_LANGUAGE
    detected = detect_question_language(question)
    send.button(tr("Send"), type="primary", icon=":material/send:", width="stretch",
                disabled=not document or not question or (automatic and not detected),
                on_click=queue_question, args=(mode, document))
    if question and automatic:
        if detected:
            st.caption(f"Answer language · {LANGUAGE_LABELS[detected]}")
        else:
            st.info("Select an answer language or ask in one of the five supported scripts.")


def show_answer(turn, fresh=False):
    label = f"new_answer_{turn['id']}" if fresh else f"answer_{turn['id']}"
    with st.container(key=label), st.chat_message("assistant"):
        answer, sources, seconds = turn["result"]
        language = turn["language"]
        st.caption(LANGUAGE_LABELS[language])
        st.text(answer)

        player, speed_selector = st.columns([1, 2], vertical_alignment="bottom")
        play = player.button(tr("Read aloud"), key=f"play_{turn['id']}", icon=":material/volume_up:",
                             help=f"Play in {language} with local Indic Parler-TTS.")
        speed = speed_selector.radio(tr("Playback speed"), [1.0, 0.85], format_func=lambda rate: f"{rate:g}×",
                                     horizontal=True, key=f"speed_{turn['id']}")
        if play and "audio" not in turn:
            try:
                with st.spinner(f"Generating {language} audio locally…"):
                    turn["audio"] = read_aloud(answer, language)
            except SpeechError as exc:
                st.error(str(exc))
        if "audio" in turn:
            try:
                wav = playback_at_speed(turn["audio"], speed)
            except SpeechError as exc:
                st.error(str(exc))
            else:
                st.audio(wav, format="audio/wav", autoplay=play, alt=f"{language} answer at {speed:g}×")

        show_sources(sources)
        if seconds:
            st.caption(f"Generation time · {seconds:.2f} s")


def answer_question(mode, document, question, language):
    start = perf_counter()
    retrieval_s = None
    rows = []
    result = None
    with st.status(tr("1 of 3 · Finding source passages"), expanded=True) as status:
        try:
            if mode == "Indexed PDF":
                st.write("BGE-M3 embeds the original question. ChromaDB searches the selected PDF.")
                retrieval_start = perf_counter()
                try:
                    rows = search(document, question)
                finally:
                    retrieval_s = perf_counter() - retrieval_start
            else:
                st.write("Using the selected sample passage.")
                rows = [{"source_id": "sample", "text": SAMPLES[document], "page_number": 1}]
            status.update(label=tr("2 of 3 · Preparing the answer"))
            if rows:
                st.write(f"Local Sarvam is writing in {language} using {len(rows)} retrieved passage(s).")
            else:
                st.write("No passages found. Preparing a message in the selected language.")
            result = generate(question, language, rows)
            status.update(label=tr("3 of 3 · Preparing citations"))
            st.write("Matching citations to the original PDF pages." if result[1] else "No supporting citations.")
        except ServiceError as exc:
            status.update(label=tr("Could not complete the answer"), state="error")
            st.error(str(exc))
        else:
            status.update(label=tr("Answer ready"), state="complete", expanded=False)
    return result, {
        "retrieval_s": round(retrieval_s, 3) if retrieval_s is not None else None,
        "generation_s": round(result[2], 3) if result and result[2] else None,
        "total_s": round(perf_counter() - start, 3),
        "retrieved_pages": [row["page_number"] for row in rows],
    }


def start_new_question():
    st.session_state.pop("current_turn", None)
    st.session_state.question_text = ""


def show_ask():
    st.title(tr("Ask Documents"))
    with st.container(key="ask_layout"):
        settings, chat = st.columns([1, 2.15], gap="large")
        with settings.container(key="document_controls"):
            mode, document, filename = document_controls()
        with chat.container(key="chat_panel"):
            pending = st.session_state.pop("pending_question", None)
            current = st.session_state.get("current_turn")
            fresh = False

            if pending and pending[:2] == (mode, document):
                _, _, question, language = pending
                with st.chat_message("user"):
                    st.text(question)
                result, performance = answer_question(mode, document, question, language)
                try:
                    save_turn(mode, document, filename, question, language, result, performance)
                except (OSError, sqlite3.Error):
                    st.warning("Could not save this question to local history.")
                if result is None:
                    st.session_state.question_text = question
                    question_composer(mode, document)
                    return
                current = {
                    "id": st.session_state.get("next_turn", 0), "question": question,
                    "language": language, "result": result, "document_key": (mode, document),
                }
                st.session_state.next_turn = current["id"] + 1
                st.session_state.current_turn = current
                fresh = True

            if current and current["document_key"] == (mode, document):
                if not fresh:
                    with st.chat_message("user"):
                        st.text(current["question"])
                show_answer(current, fresh=fresh)
                st.button(tr("New question"), type="primary", icon=":material/add:", on_click=start_new_question)
            else:
                if not document:
                    st.info(tr("Upload or select a PDF to begin."))
                question_composer(mode, document)


@lru_cache(maxsize=2)
def palace_artwork(asset_stamp):
    layers = {
        mode: b64encode((ROOT / "assets" / f"bg-{mode}.webp").read_bytes()).decode("ascii")
        for mode in ("light", "dark")
    }
    rules = "".join(f"--bridge-{mode}-art:url(data:image/webp;base64,{data});" for mode, data in layers.items())
    return f"<style>:root{{{rules}}}</style>"


st.set_page_config(page_title="Document Bridge", page_icon="📄", layout="wide")
st.html(ROOT / "app.css")
artwork_stamp = tuple((ROOT / "assets" / f"bg-{mode}.webp").stat().st_mtime_ns for mode in ("light", "dark"))
st.html(palace_artwork(artwork_stamp))
brand, language_selector, theme_toggle = st.columns([5.5, 2, .7], gap="small", vertical_alignment="center")
with language_selector:
    st.selectbox(tr("Website language"), list(LOCALES), format_func=LOCALES.get,
                 key="website_language", on_change=update_navigation)
with brand:
    st.html(
        '<header class="brand"><span class="brand-mark" aria-hidden="true"></span>'
        f'<div><strong>Document Bridge</strong><span>{escape(tr("Offline PDF assistant"))}</span></div></header>'
    )
with theme_toggle:
    markup = (ROOT / "brand.html").read_text(encoding="utf-8")
    for label in ("Switch to dark mode", "Switch to light mode"):
        markup = markup.replace("{{" + label + "}}", escape(tr(label)))
    st.html(markup, unsafe_allow_javascript=True)
home, ask, performance, history = st.tabs(
    [tr(tab) for tab in NAVIGATION], key="navigation", on_change="rerun"
)
with home:
    show_home()
with ask:
    show_ask()
with performance:
    show_performance()

with history:
    show_history()
