#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOCAL_JETSON_DIR="${ROOT_DIR}/.local/jetson"
SRC_DIR="${LOCAL_JETSON_DIR}/nemo-speech-src"
MODEL_DIR="${LOCAL_JETSON_DIR}/magpie-tts"
NEMO_TAG="${NOVA_NEMO_SPEECH_REF:-v0.3.1}"
CUDA_ARCH="${NOVA_CUDA_ARCH:-87}"

mkdir -p "${LOCAL_JETSON_DIR}" "${MODEL_DIR}"

if [[ ! -d "${SRC_DIR}/.git" ]]; then
  git clone --depth 1 --branch "${NEMO_TAG}" https://github.com/NVIDIA/NeMo-Speech.cpp.git "${SRC_DIR}"
fi

git -C "${SRC_DIR}" submodule update --init --recursive llama.cpp third_party/open_jtalk third_party/cppjieba
if [[ -d "${SRC_DIR}/third_party/cppjieba" ]]; then
  git -C "${SRC_DIR}/third_party/cppjieba" lfs pull || true
fi

(
  cd "${SRC_DIR}"
  bash scripts/configure.sh cuda-tts \
    -DNEMO_SPEECH_TTS_WITH_JA=ON \
    -DNEMO_SPEECH_TTS_WITH_ZH=ON \
    "-DCMAKE_CUDA_ARCHITECTURES=${CUDA_ARCH}"
  cmake --build --preset cuda-tts -j"$(nproc)"
)

CLI_BIN="${SRC_DIR}/build/cuda-tts/bin/nemo-speech"
if [[ ! -x "${CLI_BIN}" ]]; then
  echo "Failed to build ${CLI_BIN}" >&2
  exit 1
fi

export HF_HOME="${MODEL_DIR}"
export NEMO_SPEECH_CACHE_DIR="${MODEL_DIR}/nemo-cache"
"${CLI_BIN}" pull magpie
"${CLI_BIN}" doctor

echo "[setup-magpie-tts] Ready: ${CLI_BIN}"
echo "[setup-magpie-tts] Assets cached under: ${MODEL_DIR}"
