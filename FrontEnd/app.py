from base64 import b64encode
from collections import Counter
from functools import lru_cache
from pathlib import Path
from html import escape
import sqlite3
from time import perf_counter

import streamlit as st

from ui_language import LOCALES, NAVIGATION, open_tab, tr, update_navigation, choice_translation

from client import MAX_PDF_MB, SAMPLES, ServiceError, generate, list_document_groups, search_for_answer, start_upload, upload_status
from history import save_turn, show_history
from keyboard import show_keyboard
from languages import LANGUAGES, detect_question_language
from performance import show_performance
from source_view import show_sources
from speech import AudioPreparation, SpeechError, playback_at_speed, queue_read_aloud
from voice_question import clear_transcript, voice_panel
from workspace import initialize_workspace


ROOT = Path(__file__).resolve().parent
AUTO_LANGUAGE = "Match question"
LANGUAGE_LABELS = {name: script for script, name in LANGUAGES.items()}


def show_home():
    with st.container(key="project_home"):
        with st.container(key="home_hero"):
            st.title(tr("Ask your documents in your own language."))
            st.markdown(tr("Home introduction", fallback=(
                "Ask questions about your PDFs offline in any of five languages. "
                "Every supported answer links to the original passage and page."
            )))
            with st.container(key="home_actions", horizontal=True, horizontal_alignment="center"):
                st.button(tr("Start asking"), type="primary", icon=":material/arrow_forward:",
                          on_click=open_tab, args=("Ask Documents",))

        steps = (
            ("Upload a PDF", "Add a PDF or choose one you have already saved."),
            ("Ask a question", "Type or speak in a supported language."),
            ("Verify the source", "Check the original passage and page number."),
        )
        workflow = "".join(
            f'<li><strong>{escape(tr(title))}</strong><p>{escape(tr(detail))}</p></li>'
            for title, detail in steps
        )
        languages = "".join(f"<li>{escape(script)}</li>" for script in LANGUAGES)
        example = tr("Home example", fallback=(
            "Upload a Tamil equipment manual, ask a question in Telugu, and get a Telugu answer "
            "with the original Tamil source."
        ))
        note = tr("Search works across languages without translating through English.")
        st.html(
            '<section class="home-guide" aria-labelledby="home-guide-title">'
            f'<h2 id="home-guide-title">{escape(tr("How it works"))}</h2>'
            f'<ol class="home-workflow">{workflow}</ol>'
            '</section>'
            '<div class="home-details">'
            '<section class="home-detail" aria-labelledby="home-languages-title">'
            f'<h2 id="home-languages-title">{escape(tr("Supported languages"))}</h2>'
            f'<ul class="home-languages">{languages}</ul>'
            '</section>'
            '<section class="home-detail" aria-labelledby="home-example-title">'
            f'<h2 id="home-example-title">{escape(tr("Cross-language example"))}</h2>'
            f'<p>{escape(example)}</p><p class="home-note">{escape(note)}</p>'
            '</section></div>'
        )


RECENT_PDF_LIMIT = 5


def close_history_pdf():
    st.session_state.pop("history_open_document", None)


def request_upload_cancel():
    if st.session_state.get("pdf_upload_job"):
        st.session_state.pdf_upload_cancel_requested = True


def uploaded_pdf_changed():
    pdf = st.session_state.get("pdf_to_index")
    if pdf is None or pdf.file_id != st.session_state.get("pdf_upload_file_id"):
        request_upload_cancel()


def clear_pending_upload():
    for key in ("pdf_upload_job", "pdf_upload_file_id", "pdf_upload_cancel_requested"):
        st.session_state.pop(key, None)


@st.fragment(run_every=2)
def show_upload_progress():
    job_id = st.session_state.get("pdf_upload_job")
    if not job_id:
        return
    cancel = st.session_state.get("pdf_upload_cancel_requested", False)
    try:
        job = upload_status(job_id, cancel=cancel)
    except ServiceError as exc:
        response = getattr(exc.__cause__, "response", None)
        if response is not None and response.status_code == 404:
            clear_pending_upload()
            st.session_state.pdf_upload_notice = ("error", str(exc))
            st.rerun()
        st.warning(tr("The indexing status is temporarily unavailable. Checking again…"))
        return

    if job["state"] == "complete":
        clear_pending_upload()
        if cancel:
            st.session_state.pdf_upload_notice = ("info", tr("The PDF finished indexing before it could be cancelled."))
        else:
            st.session_state.pdf_upload_result = {**job["document"], "reused_index": job.get("reused_index", False)}
        st.rerun()
    if job["state"] in {"failed", "cancelled"}:
        clear_pending_upload()
        st.session_state.pdf_upload_notice = (
            ("info", tr("PDF indexing cancelled.")) if job["state"] == "cancelled" else ("error", job["error"])
        )
        st.rerun()
    if job["state"] == "cancelling":
        st.info(tr("Stopping PDF indexing after the current page or batch…"))
        return

    current, total = job["current"], job["total"]
    labels = {
        "queued": "Waiting for the PDF indexing worker…",
        "starting": "Opening the PDF…",
        "extracting": "Reading PDF page {current} of {total}…",
        "ocr": "Running offline OCR on PDF page {current} of {total}…",
        "embedding": "Indexing passages: {current} of {total} finished…",
        "checking": "Checking the PDF text and page numbers against the index…",
        "reusing": "Reusing the verified index…",
        "saving": "Saving the indexed PDF…",
    }
    label = tr(labels[job["stage"]], current=current, total=total)
    if total:
        fraction = current / total if job["stage"] == "embedding" else (current - 1) / total
        st.progress(min(1.0, max(0.0, fraction)), text=label)
    else:
        st.info(label)
    st.button(tr("Cancel indexing"), key="cancel_indexing", on_click=request_upload_cancel, disabled=cancel)


def document_controls():
    st.subheader(tr("Document"))
    mode = st.radio(tr("Passage source"), ["Indexed PDF", "Sample passage"], horizontal=True, key="passage_source", format_func=choice_translation())
    if mode == "Indexed PDF":
        try:
            docs, aliases = list_document_groups()
            st.session_state.documents = docs
            st.session_state.document_aliases = aliases
        except ServiceError:
            docs = st.session_state.setdefault("documents", {})
            aliases = st.session_state.get("document_aliases", {})
            st.warning("Could not load the saved PDF library. Check that the local PDF backend is running.")
        result = st.session_state.pop("pdf_upload_result", None)
        if result:
            new_id = aliases.get(result["document_id"], result["document_id"])
            if new_id not in docs:
                docs = {new_id: result["filename"], **docs}
                st.session_state.documents = docs
            st.session_state.indexed_doc = new_id
            close_history_pdf()
            message = (
                "Saved index verified against the PDF. Ready for questions." if result.get("reused_index")
                else "PDF indexed and checked. Ready for questions."
            )
            st.session_state.pdf_upload_notice = ("success", tr(message))

        library = st.container()
        with st.expander(tr("Add a PDF"), expanded=not docs):
            pdf = st.file_uploader(
                tr("PDF to index"), type="pdf", max_upload_size=MAX_PDF_MB,
                key="pdf_to_index", on_change=uploaded_pdf_changed,
            )
            busy = bool(st.session_state.get("pdf_upload_job"))
            if st.button(tr("Upload and index"), disabled=pdf is None or busy, icon=":material/upload:"):
                st.session_state.pop("pdf_upload_notice", None)
                try:
                    st.session_state.pdf_upload_job = start_upload(pdf)
                    st.session_state.pdf_upload_file_id = pdf.file_id
                except ServiceError as exc:
                    st.session_state.pdf_upload_notice = ("error", str(exc))
                else:
                    st.rerun()
        if st.session_state.get("pdf_upload_job"):
            show_upload_progress()
        elif notice := st.session_state.get("pdf_upload_notice"):
            level, message = notice
            {"info": st.info, "success": st.success, "error": st.error}[level](message)
        selected = st.session_state.get("indexed_doc")
        if selected in aliases:
            st.session_state.indexed_doc = aliases[selected]
        counts = Counter(name.casefold() for name in docs.values())
        versions = Counter()
        labels = {}
        for key, name in docs.items():
            title = name.casefold()
            versions[title] += 1
            labels[key] = name if counts[title] == 1 else f"{name} · Version {versions[title]}"
        recent_ids = list(docs)[:RECENT_PDF_LIMIT]
        history_id = st.session_state.get("history_open_document")
        history_id = aliases.get(history_id, history_id)
        with library:
            if history_id in docs and history_id not in recent_ids:
                document = history_id
                st.caption(tr("Opened from History"))
                st.text(labels[document])
                st.button(tr("Back to recent PDFs"), on_click=close_history_pdf)
            else:
                if st.session_state.get("indexed_doc") not in recent_ids:
                    st.session_state.pop("indexed_doc", None)
                document = st.selectbox(
                    tr("Saved PDF"), recent_ids, format_func=labels.get, key="indexed_doc",
                    disabled=not recent_ids, placeholder=tr("Upload and index a PDF"),
                    on_change=close_history_pdf,
                )
                if len(docs) > RECENT_PDF_LIMIT:
                    st.caption(tr("Showing the 5 most recently uploaded PDFs."))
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
    language = detect_question_language(question) or (None if choice == AUTO_LANGUAGE else choice)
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


def remember_audio_preference():
    st.session_state.prepare_audio = st.session_state.prepare_audio_checkbox


def show_audio_controls(turn):
    answer, _, _ = turn["result"]
    language = turn["language"]
    job = turn.get("audio_job")
    if job and job.done():
        turn.pop("audio_job")
        try:
            turn["audio"] = job.result()
        except SpeechError as exc:
            turn["audio_error"] = str(exc)
            turn.pop("play_when_ready", None)
        st.rerun()

    player, speed_selector = st.columns([1, 2], vertical_alignment="bottom")
    speed = speed_selector.radio(tr("Playback speed"), [1.0, 0.85], format_func=lambda rate: f"{rate:g}×",
                                 horizontal=True, key=f"speed_{turn['id']}")
    play = player.button(tr("Read aloud"), key=f"play_{turn['id']}", icon=":material/volume_up:",
                         disabled=job is not None,
                         help=f"Play in {language} with local Indic Parler-TTS.")
    if play and "audio" not in turn:
        turn.pop("audio_error", None)
        turn["play_when_ready"] = True
        turn["audio_job"] = queue_read_aloud(answer, language)
        st.rerun()

    if job:
        st.caption(tr("Read aloud is preparing in the background."))
    if "audio_error" in turn:
        st.error(turn["audio_error"])
    if "audio" in turn:
        try:
            wav = playback_at_speed(turn["audio"], speed)
        except SpeechError as exc:
            st.error(str(exc))
        else:
            autoplay = turn.pop("play_when_ready", False)
            st.audio(wav, format="audio/wav", autoplay=play or autoplay,
                     alt=f"{language} answer at {speed:g}×")


def show_answer(turn, fresh=False):
    label = f"new_answer_{turn['id']}" if fresh else f"answer_{turn['id']}"
    with st.container(key=label), st.chat_message("assistant"):
        answer, sources, seconds = turn["result"]
        st.caption(LANGUAGE_LABELS[turn["language"]])
        st.text(answer)
        # Poll only while a job is running, so the rest of the answer stays usable.
        interval = 1 if turn.get("audio_job") else None
        st.fragment(show_audio_controls, run_every=interval)(turn)
        show_sources(sources)
        if seconds:
            st.caption(f"Generation time · {seconds:.2f} s")


def answer_question(mode, document, question, language, audio=None):
    start = perf_counter()
    retrieval_s = None
    rows = []
    source_question = None
    result = None
    with st.status(tr("1 of 3 · Finding source passages"), expanded=True) as status:
        try:
            if mode == "Indexed PDF":
                st.write("BGE-M3 embeds the original question. ChromaDB searches the selected PDF.")
                retrieval_start = perf_counter()
                try:
                    rows, source_question = search_for_answer(document, question)
                    if source_question:
                        st.write("Also searched using the PDF’s language.")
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
            if audio and rows:
                st.write(tr("Read aloud is preparing in the background."))
            progress = st.empty()
            if rows:
                progress.caption(tr("Sarvam is reading the retrieved passages."))
            writing = False

            def on_progress(content):
                nonlocal writing
                if not writing and len(content.strip()) > 1:
                    status.update(label=tr("2 of 3 · Writing the answer"))
                    progress.caption(tr("Sarvam is writing the answer."))
                    writing = True
                if audio:
                    audio.observe(content)

            result = generate(question, language, rows, on_progress, source_question=source_question)
            progress.empty()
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
    turn = st.session_state.pop("current_turn", None)
    if turn and (job := turn.get("audio_job")):
        job.cancel()
    st.session_state.question_text = ""


def show_ask():
    st.title(tr("Ask Documents"))
    with st.container(key="ask_layout"):
        settings, chat = st.columns([1, 2.15], gap="large")
        with settings.container(key="document_controls"):
            mode, document, filename = document_controls()
        with chat.container(key="chat_panel"):
            st.session_state.setdefault("prepare_audio", True)
            if "prepare_audio_checkbox" not in st.session_state:
                st.session_state.prepare_audio_checkbox = st.session_state.prepare_audio
            st.checkbox(tr("Prepare Read aloud while answering"), key="prepare_audio_checkbox",
                        on_change=remember_audio_preference,
                        help=tr("Load the offline voice early and generate audio for complete sentences in the background."))
            pending = st.session_state.pop("pending_question", None)
            current = st.session_state.get("current_turn")
            fresh = False

            if pending and pending[:2] == (mode, document):
                _, _, question, language = pending
                with st.chat_message("user"):
                    st.text(question)
                audio = AudioPreparation(language) if st.session_state.get("prepare_audio") else None
                result, performance = answer_question(mode, document, question, language, audio)
                if audio and (result is None or not result[1]):
                    audio.cancel()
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
                if audio and result[1]:
                    current["audio_job"] = audio.finish(result[0])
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
initialize_workspace()
artwork_stamp = tuple((ROOT / "assets" / f"bg-{mode}.webp").stat().st_mtime_ns for mode in ("light", "dark"))
st.html(palace_artwork(artwork_stamp))
with st.container(key="site_header"):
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
