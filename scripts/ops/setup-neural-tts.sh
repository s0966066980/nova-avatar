#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Install Chatterbox and BlueMagpie-TTS into an isolated .venv-neural-tts
# environment (or split .venv-chatterbox / .venv-bluemagpie environments with
# --split) so their transformers/diffusers pins never conflict with the main .venv.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ARCH="${NOVA_NEURAL_TTS_ARCH:-$(uname -m)}"
CPU_ONLY="${NOVA_NEURAL_TTS_CPU_ONLY:-0}"
SPLIT_MODE=0
DRY_RUN=0
CUSTOM_VENV=""

usage() {
    cat <<'EOF'
Usage: setup-neural-tts.sh [OPTIONS] [VENV_PATH]

Options:
  --split       Install into separate .venv-chatterbox and .venv-bluemagpie envs
  --cpu-only    Install CPU-only PyTorch wheels (or set NOVA_NEURAL_TTS_CPU_ONLY=1)
  --venv PATH   Override default .venv-neural-tts path (single-env mode only)
  --dry-run     Print planned installation commands without modifying environments
  -h, --help    Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --split)
            SPLIT_MODE=1
            shift
            ;;
        --cpu-only)
            CPU_ONLY=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --venv)
            if [[ $# -lt 2 ]]; then
                echo "Error: --venv requires a path argument" >&2
                exit 2
            fi
            CUSTOM_VENV="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        -*)
            echo "Error: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
        *)
            if [[ -n "$CUSTOM_VENV" ]]; then
                echo "Error: unexpected positional argument: $1" >&2
                exit 2
            fi
            CUSTOM_VENV="$1"
            shift
            ;;
    esac
done

if [[ "$ARCH" == "aarch64" && "$CPU_ONLY" != "1" ]]; then
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cu130"
    TORCH_PKGS=("torch==2.11.0" "torchaudio==2.11.0")
else
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"
    TORCH_PKGS=("torch" "torchaudio")
fi

CHATTERBOX_DEPS=(
    "numpy<2"
    "transformers==5.2.0"
    "diffusers==0.29.0"
    "safetensors==0.5.3"
    "librosa==0.11.0"
    "s3tokenizer"
    "conformer==0.3.2"
    "spacy-pkuseg"
    "pykakasi==2.3.0"
    "pyloudnorm"
    "omegaconf"
    "huggingface_hub"
    "soundfile"
    "resemble-perth @ git+https://github.com/resemble-ai/Perth.git@master"
)

BLUEMAGPIE_DEPS=(
    "numpy<2"
    "transformers>=4.57"
    "einops"
    "pydantic>=2"
    "tqdm"
    "safetensors"
    "librosa"
    "huggingface_hub"
    "soundfile"
    "speechbrain"
    "barbet @ git+https://github.com/OpenFormosa/Barbet.git"
)

COMBINED_DEPS=(
    "numpy<2"
    "transformers==5.2.0"
    "diffusers==0.29.0"
    "safetensors==0.5.3"
    "librosa==0.11.0"
    "s3tokenizer"
    "conformer==0.3.2"
    "spacy-pkuseg"
    "pykakasi==2.3.0"
    "pyloudnorm"
    "omegaconf"
    "einops"
    "pydantic>=2"
    "tqdm"
    "huggingface_hub"
    "soundfile"
    "speechbrain"
    "resemble-perth @ git+https://github.com/resemble-ai/Perth.git@master"
    "barbet @ git+https://github.com/OpenFormosa/Barbet.git"
)

CHATTERBOX_PKG="chatterbox-tts==0.1.7"
BLUEMAGPIE_PKG="git+https://github.com/OpenFormosa/BlueMagpie-TTS.git"

run_cmd() {
    if [[ "$DRY_RUN" == "1" ]]; then
        printf '[dry-run]'
        for arg in "$@"; do
            printf ' %q' "$arg"
        done
        printf '\n'
    else
        "$@"
    fi
}

install_env() {
    local venv_path="$1"
    shift
    local mode="$1"
    shift
    local deps=("$@")

    run_cmd uv venv --python 3.11 "$venv_path"
    run_cmd uv pip install --python "$venv_path/bin/python" \
        --index-url "$TORCH_INDEX_URL" \
        --extra-index-url https://pypi.org/simple \
        --index-strategy unsafe-best-match \
        "${TORCH_PKGS[@]}" \
        "${deps[@]}"

    if [[ "$ARCH" == "aarch64" && "$CPU_ONLY" != "1" ]]; then
        if [[ "$DRY_RUN" == "1" ]]; then
            run_cmd "$venv_path/bin/python" "$PROJECT_ROOT/scripts/ops/fix-jetson-wheel-tags.py"
        else
            "$venv_path/bin/python" "$PROJECT_ROOT/scripts/ops/fix-jetson-wheel-tags.py" || true
        fi
    fi

    if [[ "$mode" == "combined" || "$mode" == "chatterbox" ]]; then
        run_cmd uv pip install --python "$venv_path/bin/python" --no-deps "$CHATTERBOX_PKG"
    fi
    if [[ "$mode" == "combined" || "$mode" == "bluemagpie" ]]; then
        run_cmd uv pip install --python "$venv_path/bin/python" --no-deps "$BLUEMAGPIE_PKG"
    fi
}

if [[ "$SPLIT_MODE" == "1" ]]; then
    install_env "$PROJECT_ROOT/.venv-chatterbox" "chatterbox" "${CHATTERBOX_DEPS[@]}"
    install_env "$PROJECT_ROOT/.venv-bluemagpie" "bluemagpie" "${BLUEMAGPIE_DEPS[@]}"
else
    TARGET_VENV="${CUSTOM_VENV:-$PROJECT_ROOT/.venv-neural-tts}"
    install_env "$TARGET_VENV" "combined" "${COMBINED_DEPS[@]}"
fi
