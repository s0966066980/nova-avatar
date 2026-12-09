#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Install MIT-licensed MeloTTS into an isolated .venv-melotts environment so its
# transformers==4.27.4 pin never conflicts with the main .venv (transformers==4.46.0).

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MELO_VENV="${1:-$PROJECT_ROOT/.venv-melotts}"
ARCH="$(uname -m)"

if [[ "$ARCH" == "aarch64" && "${NOVA_MELOTTS_CPU_ONLY:-0}" != "1" ]]; then
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cu130"
    TORCH_PKGS=("torch==2.11.0" "torchaudio==2.11.0")
else
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"
    TORCH_PKGS=("torch" "torchaudio")
fi

uv venv --python 3.11 "$MELO_VENV"
uv pip install --python "$MELO_VENV/bin/python" \
    --index-url "$TORCH_INDEX_URL" \
    --extra-index-url https://pypi.org/simple \
    --index-strategy unsafe-best-match \
    "${TORCH_PKGS[@]}" \
    "setuptools==69.5.1" \
    "transformers==4.27.4" \
    "numpy<2" \
    "opencc>=1.1.9" \
    txtsplit cached_path "num2words==0.5.12" \
    "unidic_lite==1.0.8" "mecab-python3==1.0.9" "pykakasi==2.2.1" "fugashi==1.3.0" \
    "g2p_en==2.1.0" "anyascii==0.3.2" "jamo==0.4.1" "g2pkk>=0.1.1" \
    "python-mecab-ko" \
    "gruut==2.2.3" \
    "librosa==0.9.1" "pydub==0.25.1" "eng_to_ipa==0.0.2" "inflect==7.0.0" \
    "unidecode==1.3.7" "pypinyin==0.50.0" "cn2an==0.5.22" "jieba==0.42.1" \
    "langid==1.1.6" "loguru==0.7.2" tqdm scipy
"$MELO_VENV/bin/python" "$PROJECT_ROOT/scripts/docker/fix-jetson-wheel-tags.py" || true
uv pip install --python "$MELO_VENV/bin/python" --no-deps \
    "git+https://github.com/myshell-ai/MeloTTS.git@209145371cff8fc3bd60d7be902ea69cbdb7965a"
