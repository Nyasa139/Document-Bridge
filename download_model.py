import argparse
from pathlib import Path

from filelock import FileLock
from huggingface_hub import snapshot_download

MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "models" / "bge-m3"
RERANKER_ID = "BAAI/bge-reranker-v2-m3"
RERANKER_ONNX_ID = "onnx-community/bge-reranker-v2-m3-ONNX"
RERANKER_FILES = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json",
                  "special_tokens_map.json", "sentencepiece.bpe.model"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Download one local BGE model for subsequent offline use.")
    parser.add_argument("--reranker", action="store_true", help="Download the BGE reranker instead of the dense encoder.")
    parser.add_argument("--fp32", action="store_true", help="With --reranker, use the original weights instead of CPU INT8.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.fp32 and not args.reranker:
        parser.error("--fp32 requires --reranker")
    target = (args.output or (DEFAULT_MODEL_DIR.with_name("bge-reranker-v2-m3") if args.reranker else DEFAULT_MODEL_DIR)).resolve()
    target.mkdir(parents=True, exist_ok=True)
    with FileLock(target / ".download.lock"):
        path = snapshot_download(
            RERANKER_ID if args.reranker else MODEL_ID,
            revision=None if args.reranker else MODEL_REVISION,
            local_dir=target,
            allow_patterns=RERANKER_FILES if args.reranker and args.fp32 else (
                [filename for filename in RERANKER_FILES if filename != "model.safetensors"] if args.reranker
                else ["*.json", "sentencepiece.bpe.model", "pytorch_model.bin"]
            ),
            ignore_patterns=["onnx/*"],
            token=False,
        )
        if args.reranker and not args.fp32 and not (target / "model_int8.onnx").is_file():
            snapshot_download(RERANKER_ONNX_ID, local_dir=target, allow_patterns=["onnx/model_int8.onnx"], token=False)
            (target / "onnx" / "model_int8.onnx").replace(target / "model_int8.onnx")
    print(f"BGE-M3 files are available at {path}")


if __name__ == "__main__":
    main()
