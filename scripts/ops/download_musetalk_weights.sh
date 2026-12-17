#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
cd "$REPO_ROOT"

MODEL_DIR="${NOVA_AVATAR_MODELS_DIR:-$REPO_ROOT/models}"
MUSETALK_ROOT_DIR="$MODEL_DIR/musetalk"
S3FD_DIR="$MUSETALK_ROOT_DIR/s3fd-619a316812"
S3FD_TARGET="$S3FD_DIR/s3fd-619a316812.pth"
TORCH_HUB_DIR="${TORCH_HOME:-$HOME/.cache/torch}/hub"
S3FD_CACHE="$TORCH_HUB_DIR/checkpoints/s3fd-619a316812.pth"

mkdir -p \
  "$MUSETALK_ROOT_DIR/musetalkV15" \
  "$MUSETALK_ROOT_DIR/dwpose" \
  "$MUSETALK_ROOT_DIR/whisper" \
  "$S3FD_DIR" \
  "$MODEL_DIR/sd-vae" \
  "$MODEL_DIR/face-parse-bisent"

is_valid_binary() {
  local path="$1"
  local min_bytes="${2:-1000000}"
  [[ -f "$path" ]] || return 1
  local size
  size="$(wc -c < "$path")"
  (( size >= min_bytes )) || return 1
  if head -c 40 "$path" | grep -q "git-lfs.github.com"; then
    return 1
  fi
  return 0
}

echo "[MuseTalk] Downloading HuggingFace weights into $MODEL_DIR via uv..."
uv run python - "$MODEL_DIR" "$MUSETALK_ROOT_DIR" <<'PY'
import sys
from pathlib import Path
from huggingface_hub import snapshot_download

model_dir = Path(sys.argv[1])
musetalk_dir = Path(sys.argv[2])

jobs = [
    ("TMElyralab/MuseTalk", musetalk_dir, ["musetalkV15/*"]),
    ("stabilityai/sd-vae-ft-mse", model_dir / "sd-vae", None),
    ("openai/whisper-tiny", musetalk_dir / "whisper", ["config.json", "pytorch_model.bin", "preprocessor_config.json"]),
    ("yzd-v/DWPose", musetalk_dir / "dwpose", ["dw-ll_ucoco_384.pth"]),
    ("ManyOtherFunctions/face-parse-bisent", model_dir / "face-parse-bisent", ["79999_iter.pth", "resnet18-5c106cde.pth"]),
]

for repo_id, local_dir, patterns in jobs:
    print(f"  -> {repo_id} => {local_dir}")
    snapshot_download(
        repo_id=repo_id,
        local_dir=str(local_dir),
        allow_patterns=patterns,
    )
PY

if ! is_valid_binary "$S3FD_TARGET" 10000000; then
  rm -rf "$S3FD_DIR"
  mkdir -p "$S3FD_DIR"
  if is_valid_binary "$S3FD_CACHE" 10000000; then
    echo "[MuseTalk] Copying cached s3fd-619a316812.pth from $S3FD_CACHE..."
    cp -f "$S3FD_CACHE" "$S3FD_TARGET"
  else
    echo "[MuseTalk] Downloading s3fd-619a316812.pth..."
    curl -fSL \
      "https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth" \
      -o "$S3FD_TARGET"
  fi
fi

required_binaries=(
  "$MUSETALK_ROOT_DIR/musetalkV15/unet.pth"
  "$MUSETALK_ROOT_DIR/whisper/pytorch_model.bin"
  "$MUSETALK_ROOT_DIR/dwpose/dw-ll_ucoco_384.pth"
  "$MODEL_DIR/face-parse-bisent/79999_iter.pth"
  "$MODEL_DIR/face-parse-bisent/resnet18-5c106cde.pth"
  "$S3FD_TARGET"
)

for weight_file in "${required_binaries[@]}"; do
  if ! is_valid_binary "$weight_file" 1000000; then
    echo "[MuseTalk] ERROR: missing or invalid binary weight: $weight_file" >&2
    exit 1
  fi
done

if [[ ! -f "$MUSETALK_ROOT_DIR/musetalkV15/musetalk.json" ]]; then
  echo "[MuseTalk] ERROR: missing config: $MUSETALK_ROOT_DIR/musetalkV15/musetalk.json" >&2
  exit 1
fi

if ! is_valid_binary "$MODEL_DIR/sd-vae/diffusion_pytorch_model.safetensors" 1000000 \
  && ! is_valid_binary "$MODEL_DIR/sd-vae/diffusion_pytorch_model.bin" 1000000; then
  echo "[MuseTalk] ERROR: missing SD-VAE weights under $MODEL_DIR/sd-vae/" >&2
  exit 1
fi

echo "[MuseTalk] All required MuseTalk weights verified."
