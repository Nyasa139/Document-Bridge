"""Local BGE cross-encoder inference. No Hub access during a request."""

from pathlib import Path
from threading import Lock
import json
import os


ROOT = Path(__file__).resolve().parent


class OfflineReranker:
    def __init__(self):
        self.path = Path(os.getenv("BGE_RERANKER_DIR", ROOT / "models" / "bge-reranker-v2-m3"))
        config = Path(os.getenv("RAG_CALIBRATION_PATH", ROOT / "rag_calibration.json"))
        with config.open(encoding="utf-8") as file:
            settings = json.load(file)
        self.minimum = float(settings["min_logit"])
        self.window = float(settings["relative_window"])
        self.cross_language_minimum = float(settings["cross_language_min_logit"])
        self.cross_language_margin = float(settings["cross_language_page_margin"])
        self.device = os.getenv("BGE_RERANKER_DEVICE", "cpu")
        self.lock = Lock()
        self.model = None
        self.tokenizer = None

    def score_onnx(self, pairs):
        import onnxruntime as ort
        from transformers import AutoTokenizer

        if self.model is None:
            options = ort.SessionOptions()
            options.intra_op_num_threads = min(4, os.cpu_count() or 1)
            self.model = ort.InferenceSession(str(self.path / "model_int8.onnx"), options,
                                              providers=["CPUExecutionProvider"])
            self.tokenizer = AutoTokenizer.from_pretrained(str(self.path), local_files_only=True, trust_remote_code=False)
        names = {item.name for item in self.model.get_inputs()}
        scores = []
        for start in range(0, len(pairs), 6):
            questions, passages = zip(*pairs[start:start + 6], strict=True)
            encoded = self.tokenizer(list(questions), list(passages), max_length=384,
                                     truncation=True, padding=True, return_tensors="np")
            logits = self.model.run(None, {key: encoded[key] for key in names})[0]
            scores.extend(logits.reshape(-1).tolist())
        return scores

    def score(self, queries, passages):
        pairs = [(query, passage) for query in queries for passage in passages]
        with self.lock:
            if (self.path / "model_int8.onnx").is_file() and self.device == "cpu":
                raw = self.score_onnx(pairs)
            else:
                from sentence_transformers import CrossEncoder
                from torch.nn import Identity

                if self.model is None:
                    if not (self.path / "model.safetensors").is_file():
                        raise RuntimeError("The offline reranker is missing. Run python download_model.py --reranker first.")
                    self.model = CrossEncoder(str(self.path.resolve()), max_length=384, device=self.device,
                                              local_files_only=True, trust_remote_code=False)
                raw = self.model.predict(pairs, batch_size=8, activation_fn=Identity(), show_progress_bar=False)
        grouped = [raw[i * len(passages):(i + 1) * len(passages)] for i in range(len(queries))]
        return [max(float(value) for value in values) for values in zip(*grouped, strict=True)]
