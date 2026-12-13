import logging
import os
from io import BytesIO
from pathlib import Path

import streamlit as st

from languages import LANGUAGES, detect_question_language
from speech import SpeechError, VOICE_CODES

MODEL_DIR = Path(__file__).resolve().parent / "models" / "whisper-small"
RECORD_AGAIN = "Speak slowly and clearly, then make a new recording or edit the transcript."
logger = logging.getLogger(__name__)


@st.cache_resource
def load_voice_model(model_dir: Path):
    if not all((model_dir / file).is_file() for file in ("model.bin", "config.json", "tokenizer.json")):
        raise SpeechError("The offline speech model is missing. See the voice setup in the README.")
    try:
        from faster_whisper import WhisperModel

        return WhisperModel(str(model_dir), device="cpu", compute_type="int8", cpu_threads=4,
                            local_files_only=True)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.exception("Could not load the offline speech model")
        raise SpeechError("The offline speech model could not start. Check the voice setup in the README.") from exc


def transcribe_question(recording: bytes, language: str) -> tuple[str, bool]:
    model = load_voice_model(Path(os.getenv("WHISPER_MODEL_DIR") or MODEL_DIR).resolve())
    try:
        segments, _ = model.transcribe(
            BytesIO(recording), language=VOICE_CODES[language], task="transcribe",
            beam_size=5, vad_filter=True, condition_on_previous_text=False,
        )
        segments = [segment for segment in segments if segment.text.strip()]
    except (OSError, RuntimeError, ValueError, EOFError) as exc:
        logger.exception("Could not transcribe the recording")
        raise SpeechError("The recording could not be processed. Speak slowly and clearly and record again.") from exc

    text = " ".join(segment.text.strip() for segment in segments)
    uncertain = any(segment.avg_logprob < -0.8 for segment in segments)
    return text, uncertain


def clear_transcript() -> None:
    st.session_state.pop("voice_transcript", None)
    st.session_state.pop("voice_review_notice", None)


def use_transcript() -> None:
    st.session_state["question_text"] = st.session_state["voice_transcript"].strip()


@st.dialog("Ask by voice", on_dismiss="rerun")
def voice_panel() -> None:
    options = list(LANGUAGES)
    detected = detect_question_language(st.session_state["question_text"])
    previous = st.session_state.get("preferred_voice_language")
    initial = next((label for label, language in LANGUAGES.items() if language == detected), None)
    selected = st.selectbox("Spoken language", options, index=options.index(previous or initial or "தமிழ்"),
                            key="voice_language", on_change=clear_transcript)
    st.session_state["preferred_voice_language"] = selected
    language = LANGUAGES[selected]
    st.caption("Speak slowly and clearly. Review the transcript before sending your question.")
    recording = st.audio_input("Record your question", key="voice_recording", on_change=clear_transcript)
    if st.button("Transcribe", disabled=recording is None, type="primary"):
        clear_transcript()
        try:
            with st.spinner(f"Transcribing {language} speech locally…"):
                text, uncertain = transcribe_question(recording.getvalue(), language)
        except SpeechError as exc:
            st.error(str(exc))
        else:
            if not text:
                st.warning("No clear speech was detected. Speak slowly and clearly, then record again.")
            else:
                st.session_state["voice_transcript"] = text
                if detect_question_language(text) != language:
                    st.session_state["voice_review_notice"] = (
                        f"The transcript may be in the wrong language. Check your language selection. {RECORD_AGAIN}"
                    )
                elif uncertain:
                    st.session_state["voice_review_notice"] = f"Some words may have been missed. {RECORD_AGAIN}"

    if "voice_transcript" in st.session_state:
        notice = st.session_state.get("voice_review_notice")
        if notice:
            st.warning(notice)
        transcript = st.text_area("Review and edit transcript", key="voice_transcript")
        st.caption("If any words are wrong, correct them here or speak more slowly in a new recording.")
        if st.button("Use question", disabled=not transcript.strip(), on_click=use_transcript):
            st.rerun()
