import json
from threading import Lock

import numpy as np


class IndicConformer:
    def __init__(self, model_dir):
        import onnxruntime as ort
        import torch

        self.torch = torch
        self.lock = Lock()
        torch.set_num_threads(4)
        assets = model_dir / "assets"
        self.preprocessor = torch.jit.load(str(assets / "preprocessor.ts"), map_location="cpu").eval()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.encoder = ort.InferenceSession(str(assets / "encoder.onnx"), options,
                                               providers=["CPUExecutionProvider"])
        self.decoder = ort.InferenceSession(str(assets / "ctc_decoder.onnx"), options,
                                               providers=["CPUExecutionProvider"])
        self.masks = json.loads((assets / "language_masks.json").read_text(encoding="utf-8"))
        self.vocab = json.loads((assets / "vocab.json").read_text(encoding="utf-8"))

    def transcribe(self, samples, language):
        if samples.size == 0 or not np.any(samples):
            return ""
        with self.lock, self.torch.inference_mode():
            features, length = self.preprocessor(
                input_signal=self.torch.from_numpy(samples).unsqueeze(0),
                length=self.torch.tensor([samples.size], dtype=self.torch.int64),
            )
            encoded, lengths = self.encoder.run(
                ["outputs", "encoded_lengths"], {"audio_signal": features.numpy(), "length": length.numpy()}
            )
            logits = self.decoder.run(["logprobs"], {"encoder_output": encoded})[0][0, :int(lengths[0])]
        path = logits[:, self.masks[language]].argmax(axis=-1)
        tokens = path[np.r_[True, path[1:] != path[:-1]]] if path.size else path
        return "".join(self.vocab[language][token] for token in tokens if token != 256).replace("▁", " ").strip()
