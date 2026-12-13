import base64
from contextlib import redirect_stdout
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import sys
import textwrap

SPEAKERS = {"Hindi": "Divya", "Kannada": "Anu", "Tamil": "Jaya",
            "Telugu": "Lalitha", "Malayalam": "Anjali"}


def speech_chunks(text: str, language: str) -> list[str]:
    if language != "Telugu":
        return textwrap.wrap(text, width=220, break_long_words=False, break_on_hyphens=False)

    # Keep sentences as spoken units. Split longer sentences at clause endings
    # before falling back to word boundaries.
    width = 112
    chunks = []
    for line in text.splitlines():
        line = " ".join(line.split())
        list_item = re.match(r"^\d+[.)] ", line)
        prefix_end = list_item.end() if list_item else 0
        sentences = re.split(r"(?<=[.!?।॥]) (?!\d)", line[prefix_end:])
        sentences[0] = line[:prefix_end] + sentences[0]
        for sentence in sentences:
            if not sentence:
                continue
            if len(sentence) <= width:
                chunks.append(sentence)
                continue

            pending = ""
            for phrase in re.split(r"(?<=[,;:–—]) (?!\d)", sentence):
                if pending and len(pending) + 1 + len(phrase) > width:
                    chunks.append(pending)
                    pending = ""
                pending = " ".join(filter(None, (pending, phrase)))
                if len(pending) > width:
                    # Keep a number and the next word together when wrapping.
                    protected = re.sub(r"(?<=\d) (?=\S)|(?<=రూ\.) (?=\d)", "\u00a0", pending)
                    parts = textwrap.wrap(protected, width=width, break_long_words=False, break_on_hyphens=False)
                    ordinary_spaces = [part.replace("\u00a0", " ") for part in parts]
                    chunks.extend(ordinary_spaces[:-1])
                    pending = ordinary_spaces[-1]
            if pending:
                chunks.append(pending)
    return chunks


class IndicParler:
    def __init__(self, folder: Path):
        import torch
        from parler_tts import ParlerTTSForConditionalGeneration
        from tokenizers import Tokenizer

        logging.disable(logging.WARNING)
        torch.set_num_threads(4)
        self.torch = torch
        self.device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
        gpu = self.device.type == "cuda"
        dtype = torch.float32
        if gpu:
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        self.words = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.description = Tokenizer.from_file(str(folder / "description-tokenizer" / "tokenizer.json"))
        self.model = ParlerTTSForConditionalGeneration.from_pretrained(
            folder, local_files_only=True, use_safetensors=True,
            torch_dtype=dtype, attn_implementation="eager",
        ).eval().to(self.device)

        if not gpu and os.getenv("PARLER_INT8", "1") != "0":
            engines = torch.backends.quantized.supported_engines
            engine = next((name for name in ("onednn", "x86", "fbgemm") if name in engines), None)
            if engine:
                torch.backends.quantized.engine = engine
                torch.ao.quantization.quantize_dynamic(
                    self.model.decoder, {torch.nn.Linear}, dtype=torch.qint8, inplace=True
                )
        device_name = torch.cuda.get_device_name(self.device) if gpu else "CPU"
        print(f"Indic Parler-TTS ready on {device_name}.", file=sys.stderr, flush=True)

    def tokenize(self, tokenizer, text):
        encoded = tokenizer.encode(text)
        ids = self.torch.tensor([encoded.ids], device=self.device)
        mask = self.torch.tensor([encoded.attention_mask], device=self.device)
        return ids, mask

    def synthesize(self, text, language):
        import numpy as np
        import soundfile as sf

        speaker = SPEAKERS[language]
        style = (
            f"{speaker} speaks {language} in a clear, natural conversational voice at a moderate pace. "
            "The recording is very clear audio with no background noise."
        )
        voice, voice_mask = self.tokenize(self.description, style)
        audio = []
        rate = self.model.config.sampling_rate
        silence = np.zeros(int(rate * 0.12), dtype=np.float32)
        self.torch.manual_seed(42)
        with self.torch.inference_mode():
            for chunk in speech_chunks(text, language):
                words, word_mask = self.tokenize(self.words, chunk)
                result = self.model.generate(
                    input_ids=voice, attention_mask=voice_mask,
                    prompt_input_ids=words, prompt_attention_mask=word_mask,
                )
                waveform = result.float().cpu().numpy().reshape(-1)
                if not waveform.size or not np.isfinite(waveform).all() or np.max(np.abs(waveform)) <= 0.001:
                    raise ValueError("The model produced empty or silent audio.")
                if audio:
                    audio.append(silence)
                audio.append(waveform)

        output = BytesIO()
        sf.write(output, np.concatenate(audio), rate, format="WAV", subtype="PCM_16")
        return output.getvalue()


def main():
    response_stream = sys.stdout
    model = None
    with redirect_stdout(sys.stderr):
        for line in sys.stdin:
            try:
                request = json.loads(line)
                if model is None:
                    model = IndicParler(Path(sys.argv[1]))
                wav = model.synthesize(request["text"], request["language"])
                reply = {"wav": base64.b64encode(wav).decode("ascii")}
            except Exception as error:
                print(f"Indic Parler-TTS: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
                reply = {"error": "Indic Parler-TTS could not generate this audio. Check the local setup or try again."}
            print(json.dumps(reply), file=response_stream, flush=True)


if __name__ == "__main__":
    main()
