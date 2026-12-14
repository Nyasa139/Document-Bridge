from pathlib import Path

import streamlit as st

from client import SAMPLES, ServiceError, generate, search, upload
from keyboard import show_keyboard
from languages import LANGUAGES, detect_question_language
from performance import show_performance
from speech import SpeechError, playback_at_speed, read_aloud
from voice_question import clear_transcript, voice_panel


ROOT = Path(__file__).resolve().parent
AUTO_LANGUAGE = "Match question"
LANGUAGE_LABELS = {name: script for script, name in LANGUAGES.items()}


def open_chat():
    st.session_state.navigation = "Ask Documents"


def show_home():
    with st.container(key="home_panel"):
        intro, workflow = st.columns([1.35, 1], gap="large", vertical_alignment="center")
        with intro:
            st.title("Ask your documents in your own language.")
            st.markdown(
                "Document Bridge is an offline AI assistant for PDFs in Hindi, Kannada, Tamil, Telugu, "
                "and Malayalam. Upload a document, ask a question in the same or a different supported "
                "language, and get an answer with the original source passage and page number. "
                "The app searches across languages without an intermediate English translation step."
            )
            st.button("Start asking", type="primary", icon=":material/arrow_forward:", on_click=open_chat)
        with workflow:
            st.html("""
                <ol class="workflow" aria-label="Document Bridge workflow">
                    <li><span class="step-symbol" aria-hidden="true">↑</span>Upload a PDF</li>
                    <li><span class="step-symbol" aria-hidden="true">?</span>Ask a question</li>
                    <li><span class="step-symbol" aria-hidden="true">✓</span>Verify the source</li>
                </ol>
            """)
    languages, example = st.columns([1, 1], gap="medium")
    with languages.container(key="language_panel"):
        st.subheader("Supported languages")
        st.html('<ul class="language-list">' + "".join(f"<li>{script}</li>" for script in LANGUAGES) + "</ul>")
    with example.container(key="example_panel"):
        st.subheader("Cross-language example")
        st.markdown(
            "Upload a Tamil equipment manual, ask a question in Telugu, and get a Telugu answer "
            "with the original Tamil source."
        )


def document_controls():
    st.subheader("Document settings")
    mode = st.radio("Passage source", ["Indexed PDF", "Sample passage"], horizontal=True)
    if mode == "Indexed PDF":
        docs = st.session_state.setdefault("documents", {})
        pdf = st.file_uploader("PDF to index", type="pdf")
        if st.button("Upload and index", disabled=pdf is None, icon=":material/upload:"):
            with st.status("Indexing PDF…", expanded=True) as status:
                st.write("Extracting PDF text and creating BGE-M3 embeddings for the search index.")
                try:
                    doc = upload(pdf)
                    docs[doc["document_id"]] = doc["filename"]
                    st.session_state.indexed_doc = doc["document_id"]
                    status.update(label="PDF ready for questions", state="complete", expanded=False)
                except ServiceError as exc:
                    status.update(label="PDF indexing failed", state="error")
                    st.error(str(exc))
        document = st.selectbox("Document", list(docs), format_func=docs.get, key="indexed_doc",
                                disabled=not docs, placeholder="Upload and index a PDF")
    else:
        document = st.selectbox("Sample document", list(SAMPLES), key="sample_doc")
        st.caption("Uses a built-in passage with local Sarvam.")
        st.text(SAMPLES[document])

    st.selectbox(
        "Answer language", [AUTO_LANGUAGE, *LANGUAGE_LABELS], key="answer_language_setting",
        format_func=lambda language: LANGUAGE_LABELS.get(language, language),
        help="Match the question’s script or choose a language for the reply. Search uses your original question.",
    )
    return mode, document


def queue_question(mode, document):
    question = st.session_state.question_text.strip()
    choice = st.session_state.answer_language_setting
    language = detect_question_language(question) if choice == AUTO_LANGUAGE else choice
    if document and question and language:
        st.session_state.pending_question = (mode, document, question, language)
        st.session_state.question_text = ""


def question_composer(mode, document):
    question = st.text_area("Question", key="question_text", height=100,
                            placeholder="Ask about your document…").strip()
    tools, send = st.columns([3, 1], vertical_alignment="center")
    with tools.container(horizontal=True, gap="small"):
        if st.button("Keyboard", icon=":material/keyboard:", help="Open the virtual keyboard"):
            show_keyboard()
        if st.button("Ask by voice", icon=":material/mic:", on_click=clear_transcript):
            voice_panel()
    automatic = st.session_state.answer_language_setting == AUTO_LANGUAGE
    detected = detect_question_language(question)
    send.button("Send", type="primary", icon=":material/send:", width="stretch",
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
        play = player.button("Read aloud", key=f"play_{turn['id']}", icon=":material/volume_up:",
                             help=f"Play in {language} with local Indic Parler-TTS.")
        speed = speed_selector.radio("Playback speed", [1.0, 0.85], format_func=lambda rate: f"{rate:g}×",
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

        if sources:
            with st.expander("View sources"):
                for row in sources:
                    st.caption(f"Page {row['page_number']} · {row['source_id']}")
                    st.text(row["text"])
        if seconds:
            st.caption(f"Generation time · {seconds:.2f} s")


def answer_question(mode, document, question, language):
    with st.status("1 of 3 · Finding source passages", expanded=True) as status:
        try:
            if mode == "Indexed PDF":
                st.write("BGE-M3 embeds the original question. ChromaDB searches the selected PDF.")
                rows = search(document, question)
            else:
                st.write("Using the selected sample passage.")
                rows = [{"source_id": "sample", "text": SAMPLES[document], "page_number": 1}]
            status.update(label="2 of 3 · Preparing the answer")
            if rows:
                st.write(f"Local Sarvam is writing in {language} using {len(rows)} retrieved passage(s).")
            else:
                st.write("No passages found. Preparing a message in the selected language.")
            result = generate(question, language, rows)
            status.update(label="3 of 3 · Preparing citations")
            st.write("Matching citations to the original PDF pages." if result[1] else "No supporting citations.")
        except ServiceError as exc:
            status.update(label="Could not complete the answer", state="error")
            st.error(str(exc))
            return None
        status.update(label="Answer ready", state="complete", expanded=False)
        return result


def show_ask():
    st.title("Ask Documents")
    with st.container(key="ask_layout"):
        settings, chat = st.columns([1, 2.15], gap="large")
        with settings.container(key="document_controls"):
            mode, document = document_controls()
        with chat.container(key="chat_panel"):
            st.subheader("Conversation")
            conversation = st.container(key="conversation")
            question_composer(mode, document)

    with conversation:
        history = st.session_state.setdefault("conversations", {}).setdefault((mode, document), [])
        pending = st.session_state.pop("pending_question", None)
        if not history and pending is None:
            st.info("Ask a question to begin." if document else "Upload and index a PDF to begin.")
        for turn in history:
            with st.chat_message("user"):
                st.text(turn["question"])
            show_answer(turn)
        if pending and pending[:2] == (mode, document):
            _, _, question, language = pending
            with st.chat_message("user"):
                st.text(question)
            result = answer_question(mode, document, question, language)
            if result is not None:
                turn = {"id": st.session_state.get("next_turn", 0), "question": question,
                        "language": language, "result": result}
                st.session_state.next_turn = turn["id"] + 1
                history.append(turn)
                show_answer(turn, fresh=True)


st.set_page_config(page_title="Document Bridge", page_icon="📄", layout="wide")
st.html(ROOT / "app.css")
st.html("""
    <header class="brand">
        <span class="brand-mark" aria-hidden="true"></span>
        <div><strong>Document Bridge</strong><span>Offline PDF assistant</span></div>
    </header>
""")
home, ask, performance = st.tabs(["Home", "Ask Documents", "Performance"], key="navigation", on_change="rerun")
with home:
    show_home()
with ask:
    show_ask()
with performance:
    show_performance()
