import atexit
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
from threading import Lock, Thread
from unicodedata import category, decimal, normalize
import wave

import streamlit as st
from indic_numtowords import num2words

VOICE_CODES = {"Hindi": "hi", "Kannada": "kn", "Tamil": "ta",
               "Telugu": "te", "Malayalam": "ml"}

from client import repeated_english_glosses
from languages import detect_question_language

ROOT = Path(__file__).resolve().parent


class SpeechError(Exception):
    pass


def receive_responses(stream, responses):
    with stream:
        for line in stream:
            responses.put(line)
    responses.put(None)


class ParlerWorker:
    def __init__(self):
        self.process = None
        self.lock = Lock()

    def start(self):
        cuda_python = ROOT / "runtime" / "parler-cuda" / "Scripts" / "python.exe"
        cpu_python = ROOT.parent / ".venv-parler" / "Scripts" / "python.exe"
        default_python = cuda_python if cuda_python.is_file() else cpu_python
        python = Path(os.getenv("PARLER_PYTHON") or default_python)
        model = Path(os.getenv("PARLER_MODEL_DIR") or ROOT.parent / "indic-parler-tts")
        if not python.is_file() or not (model / "model.safetensors").is_file():
            raise SpeechError("Indic Parler-TTS is missing its Python environment or model. See the README.")

        environment = {
            **os.environ,
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "PYTHONIOENCODING": "utf-8",
        }
        try:
            self.process = subprocess.Popen(
                [str(python), "-u", str(ROOT / "parler_worker.py"), str(model)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                env=environment, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise SpeechError("Could not start the local Indic Parler-TTS worker.") from exc
        self.responses = Queue()
        Thread(target=receive_responses, args=(self.process.stdout, self.responses), daemon=True).start()

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.stdin.close()
            self.process = None

    def warm_up(self):
        self.request({"warmup": True})

    def synthesize(self, answer, language):
        result = self.request({"text": answer, "language": language})
        return base64.b64decode(result["wav"], validate=True)

    def request(self, payload):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.close()
                self.start()

            try:
                self.process.stdin.write(json.dumps(payload) + "\n")
                self.process.stdin.flush()
                response = self.responses.get(timeout=300)
            except Empty as exc:
                self.close()
                raise SpeechError("Generating audio took over five minutes. Try a shorter answer.") from exc
            except OSError as exc:
                self.close()
                raise SpeechError("The local Indic Parler-TTS worker stopped. Try Read aloud again.") from exc

            if response is None:
                self.close()
                raise SpeechError("The local Indic Parler-TTS worker stopped. See the README for setup.")
            result = json.loads(response)
            if result.get("error"):
                raise SpeechError(result["error"])
            return result


@st.cache_resource
def audio_resources():
    # Streamlit can reload this module while the server process stays alive.
    worker = ParlerWorker()
    atexit.register(worker.close)
    tasks = ThreadPoolExecutor(max_workers=1, thread_name_prefix="read-aloud")
    return worker, tasks


_worker, _audio_tasks = audio_resources()


def english_gloss_candidates(answer, language):
    brackets = re.finditer(r"\(([^()\[\]\r\n]+)\)|\[([^()\[\]\r\n]+)\]", answer)
    matches = [(match, (match[1] or match[2]).strip()) for match in brackets]
    counts = Counter(gloss for _, gloss in matches)
    candidates = {}
    for match, gloss in matches:
        if counts[gloss] != 1 or not re.fullmatch(r"[A-Za-z]+(?:[ \t-]+[A-Za-z]+)*", gloss):
            continue
        words = re.findall(r"[A-Za-z]+", gloss)
        if any(word.isupper() for word in words) or (len(words) == 1 and len(gloss) < 3):
            continue
        prefix = answer[:match.start()].rstrip(" \t")
        previous_word = re.search(r"[^\s()\[\]]+\Z", prefix)
        if previous_word and detect_question_language(previous_word.group()) == language:
            candidates[gloss] = (len(prefix), match.end())
    return candidates


def answer_for_speech(answer, language):
    if language == "Tamil":
        # Keep the known duplicate working when the local gloss check is unavailable.
        answer = re.sub(
            r"(?<!\w)(ஸ்டேபிள்(?:கள்)?)[ \t]*(?:\([ \t]*staples?[ \t]*\)|\[[ \t]*staples?[ \t]*\])",
            r"\1",
            answer,
            flags=re.IGNORECASE,
        )

    candidates = english_gloss_candidates(answer, language)
    if candidates:
        repeated = repeated_english_glosses(answer, language, list(candidates))
        for gloss, (start, end) in reversed(candidates.items()):
            if gloss in repeated:
                answer = answer[:start] + answer[end:]
    return answer


DECIMAL_POINT = {
    "hi": "दशमलव",
    "kn": "ಬಿಂದು",
    "ta": "புள்ளி",
    "te": "చుక్క",
    "ml": "ദശാംശം",
}


def speak_numbers(answer: str, code: str) -> str:
    def words(digits):
        return normalize("NFC", num2words(int(digits), lang=code))

    def replace_number(match):
        value = match.group()
        left, right = answer[:match.start()], answer[match.end():]
        if any(char.isalnum() or category(char).startswith("M") or char == "_"
               for char in left[-1:] + right[:1]):
            return value

        # Leave dates, ranges, times, signed numbers and common identifiers intact.
        if left.endswith(("-", "–", "—", "−", "/", "+", "±", "#")) or right.startswith(
            ("-", "–", "—", "−", "/")
        ):
            return value
        if re.search(r"\d\s*[-–—−/:]\s*$", left) or re.match(r"\s*[-–—−/:]\s*\d", right):
            return value
        if re.search(r"\b(?:model|version|serial(?:\s+number)?|code|id|part\s+no\.?)[ \t]*[:#]?[ \t]*$", left, re.IGNORECASE):
            return value
        if not left.rsplit("\n", maxsplit=1)[-1].strip() and re.match(r"[.)][ \t]+\S", right):
            return value

        whole, point, fraction = value.partition(".")
        if point and not fraction.isdecimal():
            return value

        # Commas may be Indian or international thousands separators.
        if "," in whole and not re.fullmatch(
            r"(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})", whole
        ):
            return value
        digits = whole.replace(",", "") or "0"
        if len(digits) > 9 or (len(digits) > 1 and int(digits[0]) == 0):
            return value
        if not point:
            return words(digits)
        if len(fraction) > 9:
            return value

        ascii_fraction = "".join(str(decimal(digit)) for digit in fraction)
        remainder = ascii_fraction.lstrip("0")
        leading_zeros = len(ascii_fraction) - len(remainder)
        parts = [words(digits), DECIMAL_POINT[code]]
        if leading_zeros:
            parts.extend([words("0")] * leading_zeros)
        if remainder:
            parts.append(words(remainder))
        return " ".join(parts)

    return re.sub(r"(?:\d+|\.\d+)(?:[.,]\d+)*", replace_number, answer)


def read_aloud(answer: str, language: str) -> bytes:
    spoken = speak_numbers(answer_for_speech(answer, language), VOICE_CODES[language])
    return _worker.synthesize(spoken, language)


def _sentence_prefix(content, language):
    # The response starts with the citations. Decode complete JSON escapes only.
    match = re.match(r'^\s*\{\s*"citation_ids"\s*:\s*(\[[^\]]*\])\s*,\s*"answer"\s*:\s*"((?:[^"\\]|\\.)*)', content)
    if not match:
        return ""
    try:
        if not json.loads(match[1]):
            return ""
        partial = json.loads('"' + match[2] + '"').lstrip()
    except ValueError:
        return ""
    boundary = re.search(r"(?<=[.!?।॥])\s+(?=\S)", partial)
    if boundary:
        sentence = partial[:boundary.start()]
    elif content[match.end():].startswith('"'):
        sentence = partial.rstrip()
    else:
        return ""
    if any(mark in sentence for mark in "()[]") or detect_question_language(sentence) != language:
        return ""
    return sentence


def _join_audio(first, second):
    output = BytesIO()
    with wave.open(BytesIO(first), "rb") as a, wave.open(BytesIO(second), "rb") as b:
        shape = (a.getnchannels(), a.getsampwidth(), a.getframerate())
        if shape != (b.getnchannels(), b.getsampwidth(), b.getframerate()):
            raise SpeechError("Could not combine the audio segments.")
        with wave.open(output, "wb") as joined:
            joined.setnchannels(shape[0])
            joined.setsampwidth(shape[1])
            joined.setframerate(shape[2])
            joined.writeframesraw(a.readframes(a.getnframes()))
            joined.writeframesraw(bytes(int(shape[2] * .12) * shape[0] * shape[1]))
            joined.writeframes(b.readframes(b.getnframes()))
    return output.getvalue()


def queue_read_aloud(answer, language):
    return _audio_tasks.submit(read_aloud, answer, language)


class AudioPreparation:
    """Prepare speech speculatively. Playback uses only the validated final text."""

    def __init__(self, language):
        self.language = language
        self.prefix = ""
        self.first = None
        self.warmup = _audio_tasks.submit(_worker.warm_up)

    def observe(self, content):
        if self.first is None:
            self.prefix = _sentence_prefix(content, self.language)
            if self.prefix:
                self.first = queue_read_aloud(self.prefix, self.language)

    def cancel(self):
        self.warmup.cancel()
        if self.first:
            self.first.cancel()

    def finish(self, answer):
        text = answer.strip()
        # Keep gloss and number processing in context for punctuation-sensitive text.
        if self.first and text == self.prefix:
            return self.first
        if not self.first or not text.startswith(self.prefix + " ") or "[" in text or "(" in text:
            self.cancel()
            return queue_read_aloud(answer, self.language)
        return _audio_tasks.submit(self._remaining, text)

    def _remaining(self, text):
        try:
            first = self.first.result()
        except SpeechError:
            return read_aloud(text, self.language)
        rest = text[len(self.prefix):].strip()
        return _join_audio(first, read_aloud(rest, self.language))


def playback_at_speed(wav_bytes: bytes, speed: float) -> bytes:
    if speed == 1.0:
        return wav_bytes

    import av
    import numpy as np

    with wave.open(BytesIO(wav_bytes), "rb") as original:
        if original.getnchannels() != 1 or original.getsampwidth() != 2:
            raise SpeechError("Slow playback requires mono 16-bit WAV audio.")
        rate = original.getframerate()
        samples = np.frombuffer(original.readframes(original.getnframes()), dtype="<i2")

    try:
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = rate
        frame.time_base = Fraction(1, rate)
        frame.pts = 0

        graph = av.filter.Graph()
        source = graph.add_abuffer(sample_rate=rate, format="s16", layout="mono", time_base=frame.time_base)
        tempo = graph.add("atempo", str(speed))
        sink = graph.add("abuffersink")
        source.link_to(tempo)
        tempo.link_to(sink)
        graph.configure()
        graph.push(frame)
        graph.push(None)

        output = BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(rate)
            while True:
                try:
                    slowed = graph.pull()
                except av.error.EOFError:
                    break
                audio.writeframesraw(slowed.to_ndarray().astype("<i2", copy=False).tobytes())
        return output.getvalue()
    except (av.error.FFmpegError, ValueError) as exc:
        raise SpeechError("Could not change the playback speed for this clip.") from exc
