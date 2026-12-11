import argparse
from pathlib import Path

from filelock import FileLock
from huggingface_hub import snapshot_download

MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "models" / "bge-m3"


def main() -> None:
    parser = argparse.ArgumentParser(description="Download the BGE-M3 dense encoder once.")
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    with FileLock(target / ".download.lock"):
        path = snapshot_download(
            MODEL_ID,
            revision=MODEL_REVISION,
            local_dir=target,
            allow_patterns=["*.json", "sentencepiece.bpe.model", "pytorch_model.bin"],
            ignore_patterns=["onnx/*"],
        )
    print(f"BGE-M3 files are available at {path}")


if __name__ == "__main__":
    main()
