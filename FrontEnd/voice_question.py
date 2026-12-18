import json
import logging
import os
from io import BytesIO
from pathlib import Path

import streamlit as st

from ui_language import tr

from client import SAMPLES, ServiceError, document_vocabulary, search
from indic_asr import IndicConformer
from languages import LANGUAGES, detect_question_language
from speech import SpeechError, VOICE_CODES
from voice_vocabulary import suggest_number_phrase, suggest_spelling
from workspace import workspace_owner

MODEL_DIR = Path(__file__).resolve().parent / "models" / "indic-conformer"
RECORD_AGAIN = "Speak slowly and clearly, then make a new recording or edit the transcript."
logger = logging.getLogger(__name__)
CHECK_PROMPTS = {
    "Hindi": ("क्या चार्ज होने में बारह मिनट लगते हैं?", "12", 1),
    "Kannada": ("ಟ್ರೇನಲ್ಲಿ ಮುನ್ನೂರು ಲೇಬಲ್‌ಗಳನ್ನು ಇಡಬಹುದೇ?", "300", 2),
    "Tamil": ("ஊட்டியில் இருபத்தைந்து தாள்களை வைக்க முடியுமா?", "25", 3),
    "Telugu": ("లేబుల్ గరిష్ఠ వెడల్పు అరవై మిల్లీమీటర్లా?", "60", 4),
    "Malayalam": ("പൂർത്തിയാകാൻ നാല്പത്തിയഞ്ച് സെക്കൻഡ് വേണോ?", "45", 5),
}


@st.cache_data(ttl=600, show_spinner=False)
def load_document_words(document, code, owner):
    return document_vocabulary(document, code)


def review_suggestion(mode, document, language, raw):
    if not raw or detect_question_language(raw) != language:
        return raw
    code = VOICE_CODES[language]
    suggested = suggest_number_phrase(raw, code)
    if not document:
        return suggested
    try:
        words = load_document_words(document, code, workspace_owner()) if mode == "Indexed PDF" else SAMPLES[document].split()
        return suggest_spelling(suggested, words, code)
    except ServiceError:
        logger.info("PDF vocabulary unavailable for voice review")
        st.session_state.voice_vocabulary_unavailable = True
        return suggested


def record_microphone_check(path, document, language, raw, suggested):
    prompt, number, page = CHECK_PROMPTS[language]
    raw_rows = search(document, raw)
    review_rows = raw_rows if suggested == raw else search(document, suggested)
    entry = {
        "language": language, "reference": prompt, "number": number, "expected_page": page,
        "raw": raw, "suggested": suggested,
        "raw_pages": [row["page_number"] for row in raw_rows],
        "suggested_pages": [row["page_number"] for row in review_rows],
    }
    with Path(path).open("a", encoding="utf-8") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


@st.cache_resource
def load_voice_model(model_dir: Path):
    files = ("encoder.onnx", "ctc_decoder.onnx", "preprocessor.ts", "language_masks.json", "vocab.json")
    if not all((model_dir / "assets" / file).is_file() for file in files):
        raise SpeechError("The offline speech model is missing. See the voice setup in the README.")
    try:
        return IndicConformer(model_dir)
    except Exception as exc:
        logger.exception("Could not load the offline speech model")
        raise SpeechError("The offline speech model could not start. Check the voice setup in the README.") from exc


def transcribe_question(recording: bytes, language: str) -> str:
    from faster_whisper.audio import decode_audio

    model = load_voice_model(Path(os.getenv("INDIC_ASR_MODEL_DIR") or MODEL_DIR).resolve())
    try:
        samples = decode_audio(BytesIO(recording), sampling_rate=16000)
        return model.transcribe(samples, VOICE_CODES[language])
    except Exception as exc:
        logger.exception("Could not transcribe the recording")
        raise SpeechError("The recording could not be processed. Speak slowly and clearly and record again.") from exc


def clear_transcript() -> None:
    st.session_state.pop("voice_transcript", None)
    st.session_state.pop("voice_review_notice", None)
    st.session_state.pop("voice_suggestion", None)
    st.session_state.pop("voice_vocabulary_unavailable", None)


def use_transcript(target_key) -> None:
    st.session_state[target_key] = st.session_state["voice_transcript"].strip()


def apply_suggestion() -> None:
    st.session_state.voice_transcript = st.session_state.voice_suggestion


def voice_panel(mode, document, target_key="question_text"):
    st.dialog(tr("Ask by voice"), on_dismiss="rerun")(voice_dialog)(mode, document, target_key)


def voice_dialog(mode, document, target_key) -> None:
    options = list(LANGUAGES)
    detected = detect_question_language(st.session_state.get(target_key, ""))
    previous = st.session_state.get("preferred_voice_language")
    initial = next((label for label, language in LANGUAGES.items() if language == detected), None)
    preferred = previous or initial
    selected = st.selectbox(tr("Spoken language"), options, index=options.index(preferred) if preferred else None,
                            placeholder=tr("Choose the language you’ll speak"), key="voice_language",
                            on_change=clear_transcript)
    if selected is None:
        return
    st.session_state["preferred_voice_language"] = selected
    language = LANGUAGES[selected]
    test_log = os.getenv("DOCUMENT_BRIDGE_MIC_TEST_LOG") if (
        mode == "Indexed PDF" and document == os.getenv("DOCUMENT_BRIDGE_MIC_TEST_DOCUMENT")
    ) else None
    if test_log:
        tried = st.session_state.setdefault("microphone_test_languages", set())
        st.caption("Microphone check · Read the question below. Only text and search results are saved locally.")
        st.text(CHECK_PROMPTS[language][0])
    st.caption(tr("Speak slowly and clearly. Review the transcript before sending your question."))
    recording = st.audio_input(tr("Record your question"), sample_rate=16000,
                               key="voice_recording", on_change=clear_transcript)
    if st.button(tr("Transcribe"), disabled=recording is None, type="primary"):
        clear_transcript()
        try:
            with st.spinner(f"Transcribing {language} speech with local IndicConformer…"):
                text = transcribe_question(recording.getvalue(), language)
        except SpeechError as exc:
            st.error(str(exc))
        else:
            if not text:
                st.warning("No clear speech was detected. Speak slowly and clearly, then record again.")
            else:
                st.session_state.voice_transcript = text
                suggested = review_suggestion(mode, document, language, text)
                if suggested != text:
                    st.session_state.voice_suggestion = suggested
                if test_log:
                    try:
                        record_microphone_check(test_log, document, language, text, suggested)
                        tried.add(language)
                    except (OSError, ServiceError):
                        logger.exception("Could not save the microphone check")
                        st.error("The transcript is available, but the microphone check could not be saved.")
                if detect_question_language(text) != language:
                    st.session_state["voice_review_notice"] = (
                        f"The transcript may be in the wrong language. Check your language selection. {RECORD_AGAIN}"
                    )

    if test_log:
        st.caption(f"{len(tried)}/5 languages tested")
    if "voice_transcript" in st.session_state:
        notice = st.session_state.get("voice_review_notice")
        if notice:
            st.warning(notice)
        transcript = st.text_area(tr("Review and edit transcript"), key="voice_transcript")
        suggestion = st.session_state.get("voice_suggestion")
        if suggestion and suggestion != transcript:
            st.caption(tr("Suggested correction"))
            st.text(suggestion)
            st.button(tr("Use suggestion"), on_click=apply_suggestion)
        if st.session_state.get("voice_vocabulary_unavailable"):
            st.caption("PDF suggestions are unavailable. You can still edit the transcript.")
        st.caption(tr("Review the wording and numbers before using the question."))
        if st.button(tr("Use question"), disabled=not transcript.strip(), on_click=use_transcript, args=(target_key,)):
            st.rerun()
