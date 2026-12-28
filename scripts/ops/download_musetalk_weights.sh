#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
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

# Optional anime face detector (license status unconfirmed; see THIRD_PARTY_NOTICES.md).
ANIME_FACE_REPO="deepghs/anime_face_detection"
ANIME_FACE_REVISION="784dc4c0bb692351ddcdbe6131a050b17d3025d5"
ANIME_FACE_FILE="face_detect_v1.4_s/model.onnx"
ANIME_FACE_DIR="$MUSETALK_ROOT_DIR/anime-face"
ANIME_FACE_TARGET="$ANIME_FACE_DIR/$ANIME_FACE_FILE"
ANIME_FACE_SHA256="403b5bc93b6ff789b7d183418df4a1364049bac00c24acd927604a7ff6891483"

ANIME_FACE=0
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --anime-face) ANIME_FACE=1 ;;
    --check) CHECK_ONLY=1 ;;
    -h|--help)
      echo "Usage: bash scripts/ops/download_musetalk_weights.sh [--anime-face] [--check]"
      exit 0
      ;;
    *)
      echo "[MuseTalk] ERROR: unknown option: $arg" >&2
      echo "Usage: bash scripts/ops/download_musetalk_weights.sh [--anime-face] [--check]" >&2
      exit 2
      ;;
  esac
done

verify_sha256() {
  local path="$1"
  local expected="$2"
  if [[ ! -f "$path" ]]; then
    echo "[MuseTalk] ERROR: missing file: $path" >&2
    return 1
  fi
  local actual
  actual="$(sha256sum "$path" | awk '{print $1}')"
  if [[ "$actual" != "$expected" ]]; then
    echo "[MuseTalk] ERROR: sha256 mismatch for $path (expected $expected, got $actual)" >&2
    return 1
  fi
  return 0
}

if (( ANIME_FACE )); then
  if (( ! CHECK_ONLY )); then
    mkdir -p "$ANIME_FACE_DIR"
    echo "[MuseTalk] Downloading optional anime face detector into $ANIME_FACE_DIR via uv..."
    uv run python - "$ANIME_FACE_REPO" "$ANIME_FACE_REVISION" "$ANIME_FACE_DIR" "$ANIME_FACE_FILE" <<'PY'
import sys
from huggingface_hub import snapshot_download

repo_id, revision, local_dir, filename = sys.argv[1:5]
print(f"  -> {repo_id}@{revision} ({filename}) => {local_dir}")
snapshot_download(
    repo_id=repo_id,
    revision=revision,
    local_dir=local_dir,
    allow_patterns=[filename],
)
PY
  fi
  verify_sha256 "$ANIME_FACE_TARGET" "$ANIME_FACE_SHA256"
  echo "[MuseTalk] Anime face detector verified (pinned revision, sha256)."
  exit 0
fi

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

if (( ! CHECK_ONLY )); then
  mkdir -p \
    "$MUSETALK_ROOT_DIR/musetalkV15" \
    "$MUSETALK_ROOT_DIR/dwpose" \
    "$MUSETALK_ROOT_DIR/whisper" \
    "$S3FD_DIR" \
    "$MODEL_DIR/sd-vae" \
    "$MODEL_DIR/face-parse-bisent"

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
