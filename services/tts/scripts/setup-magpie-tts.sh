#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Optional: build NVIDIA NeMo-Speech.cpp at a pinned commit and download the
# MagpieTTS weights it pins, for the local "magpietts" engine. Safe to run again.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
# The library reads its Japanese and Chinese dictionaries from this tree: keep it after building.
SRC_DIR="${ROOT_DIR}/.local/nemo-speech"
MODEL_DIR="${ROOT_DIR}/models/tts/magpie"
REPO="https://github.com/NVIDIA/NeMo-Speech.cpp.git"
COMMIT="0ebf18b708e45a699177cb90814f81217eb0e598"  # v0.4.0

fail() { echo "[magpie-tts] $*" >&2; exit 1; }

command -v nvcc >/dev/null || export PATH="/usr/local/cuda/bin:${PATH}"
for tool in git git-lfs cmake uv nvcc nvidia-smi; do
  command -v "${tool}" >/dev/null || fail "缺少 ${tool}；需要 NVIDIA GPU、CUDA Toolkit、CMake 3.26 以上、Git LFS 與 uv"
done
export CUDACXX="$(command -v nvcc)"
if ! command -v ninja >/dev/null; then
  TOOLS_DIR="${ROOT_DIR}/.local/nemo-speech-tools"
  [[ -x "${TOOLS_DIR}/bin/ninja" ]] || { uv venv -q "${TOOLS_DIR}"; uv pip install -q --python "${TOOLS_DIR}/bin/python" ninja==1.13.0; }
  export PATH="${TOOLS_DIR}/bin:${PATH}"
fi

mkdir -p "${SRC_DIR}" "${MODEL_DIR}"
if [[ ! -d "${SRC_DIR}/.git" ]]; then
  git -C "${SRC_DIR}" init -q
  git -C "${SRC_DIR}" remote add origin "${REPO}"
fi
git -C "${SRC_DIR}" lfs install --local >/dev/null
if [[ "$(git -C "${SRC_DIR}" rev-parse -q --verify HEAD || true)" != "${COMMIT}" ]]; then
  git -C "${SRC_DIR}" fetch --depth 1 origin "${COMMIT}"
  git -C "${SRC_DIR}" checkout -q --detach "${COMMIT}"
fi
git -C "${SRC_DIR}" lfs pull
git -C "${SRC_DIR}" submodule update --init --recursive --depth 1 \
  llama.cpp third_party/open_jtalk third_party/cppjieba
git -C "${SRC_DIR}/third_party/cppjieba" lfs pull

cd "${SRC_DIR}"
# The prebuilt releases leave out the Japanese and Chinese text front ends.
bash scripts/configure.sh cuda-tts \
  -DNEMO_SPEECH_TTS_WITH_JA=ON \
  -DNEMO_SPEECH_TTS_WITH_ZH=ON \
  -DCMAKE_CUDA_ARCHITECTURES="${NOVA_CUDA_ARCH:-native}"
nice cmake --build --preset cuda-tts -j "$(nproc)"

# "pull" checks each file against the size and SHA-256 pinned in this commit.
NEMO_SPEECH_MODEL_DIR="${MODEL_DIR}" "${SRC_DIR}/build/cuda-tts/bin/nemo-speech" pull magpie

echo "[magpie-tts] 完成。請在控制台「數位人設定檔」→「聲音」選擇 MagpieTTS。"
