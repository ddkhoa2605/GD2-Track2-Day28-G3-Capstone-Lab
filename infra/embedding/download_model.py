#!/usr/bin/env python3
"""Tải mô hình embedding đa ngôn ngữ 384 chiều vào ./models (chạy một lần, `make models`).

vllm-embedding mount thư mục này chỉ đọc và chạy offline (docs/ARCHITECTURE.md).
Biến môi trường:
  EMBED_MODEL_REPO      repo Hugging Face (mặc định sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
  EMBED_MODEL_REVISION  commit/tag cần ghim (khuyến nghị ghim sau khi đã kiểm chứng)
  MODELS_DIR            thư mục đích (mặc định ./models ở gốc repo)
Idempotent: chạy lại khi đã đủ file thì không tải lại.
"""
import json, os, sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252
sys.stderr.reconfigure(encoding="utf-8")

REPO = os.environ.get("EMBED_MODEL_REPO", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
REVISION = os.environ.get("EMBED_MODEL_REVISION") or None
ROOT = Path(__file__).resolve().parents[2]
DEST = Path(os.environ.get("MODELS_DIR", ROOT / "models")) / REPO.split("/")[-1]
EXPECTED_DIM = 384
# Chỉ lấy bản PyTorch/safetensors + tokenizer; bỏ onnx/openvino/tf để nhẹ (~0.5 GiB).
PATTERNS = ["*.json", "*.txt", "*.model", "*.safetensors", "1_Pooling/*", "modules.json"]
IGNORE = ["onnx/*", "openvino/*", "*.onnx", "*.bin", "*.h5", "*.msgpack", "*.ot", "tf_model*", "flax_*"]


def complete():
    cfg = DEST / "config.json"
    if not cfg.is_file() or not any(DEST.glob("*.safetensors")):
        return False
    return True


def main():
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("Thiếu huggingface_hub: pip install 'huggingface_hub>=0.24'", file=sys.stderr)
        return 1
    if complete():
        print(f"Đã có mô hình tại {DEST}, bỏ qua tải.")
    else:
        DEST.mkdir(parents=True, exist_ok=True)
        print(f"Tải {REPO}" + (f"@{REVISION}" if REVISION else "") + f" -> {DEST}")
        snapshot_download(repo_id=REPO, revision=REVISION, local_dir=DEST,
                          allow_patterns=PATTERNS, ignore_patterns=IGNORE)
    if not complete():
        print("LỖI: thiếu config.json hoặc *.safetensors sau khi tải", file=sys.stderr)
        return 1
    dim = json.loads((DEST / "config.json").read_text(encoding="utf-8")).get("hidden_size")
    if dim != EXPECTED_DIM:
        print(f"LỖI: số chiều {dim} != {EXPECTED_DIM} (alias embed bắt buộc 384)", file=sys.stderr)
        return 1
    size = sum(f.stat().st_size for f in DEST.rglob("*") if f.is_file()) / 2**20
    print(f"OK: {DEST} ({size:.0f} MiB, {dim} chiều)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
