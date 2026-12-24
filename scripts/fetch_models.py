"""Download the model files at pinned checksums. Nothing is loaded if a checksum differs.

Usage: python scripts/fetch_models.py [--llm]     (--llm adds the 397 MB language model)
"""

import hashlib
import os
import sys
import urllib.request
from pathlib import Path

HF = "https://huggingface.co"
MODELS = Path(os.environ.get("AEROTRACE_MODELS", Path(__file__).resolve().parents[1] / "models"))
FILES = {
    "minilm/model.onnx": (
        f"{HF}/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/onnx/model.onnx",
        "759c3cd2b7fe7e93933ad23c4c9181b7396442a2ed746ec7c1d46192c469c46e",
    ),
    "minilm/tokenizer.json": (
        f"{HF}/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/tokenizer.json",
        "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
    ),
    "reranker/model.onnx": (
        f"{HF}/Xenova/ms-marco-MiniLM-L-6-v2/resolve/main/onnx/model.onnx",
        "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870",
    ),
    "reranker/tokenizer.json": (
        f"{HF}/Xenova/ms-marco-MiniLM-L-6-v2/resolve/main/tokenizer.json",
        "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    ),
}
LLM = {
    "llm/Qwen3-0.6B-Q4_K_M.gguf": (
        f"{HF}/unsloth/Qwen3-0.6B-GGUF/resolve/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf",
        "ac2d97712095a558e31573f62f466a3f9d93990898b0ec79d7c974c1780d524a",
    )
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    wanted = FILES | (LLM if "--llm" in sys.argv else {})
    for name, (url, digest) in wanted.items():
        path = MODELS / name
        if path.exists() and sha256(path) == digest:
            print("ok      ", name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        print("download", name)
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        if sha256(tmp) != digest:
            tmp.unlink()
            print(f"Checksum mismatch for {name}: file rejected", file=sys.stderr)
            return 1
        tmp.replace(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
