# syntax=docker/dockerfile:1.7
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Multi-stage ARM64 Dockerfile for Nova Avatar on Jetson AGX Orin (L4T R39 / SM 8.7 / CUDA 13).
# Targets:
#   - runtime-core (default commercial baseline: prerecorded presentation, voice, LLM, knowledge)
#   - runtime-realtime (optional: adds MuseTalk realtime lip-sync dependencies; .engine cache stays external)

ARG NODE_IMAGE=node:22-bookworm-slim
ARG CUDA_DEVEL_IMAGE=nvcr.io/nvidia/cuda:13.0.0-cudnn-devel-ubuntu24.04
ARG CUDA_RUNTIME_IMAGE=nvcr.io/nvidia/cuda:13.0.0-cudnn-runtime-ubuntu24.04
ARG NATIVE_STAGE=native-builder
ARG NOVA_BUILD_JOBS=12

# ---------------------------------------------------------------------------
# Stage 1: Build single-origin web frontend (outputs web/dist/ only)
# ---------------------------------------------------------------------------
FROM ${NODE_IMAGE} AS web-builder

WORKDIR /src/web

COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2: Compile ARM64 SM 8.7 CTranslate2 (CUDA) and llama.cpp llama-server
# ---------------------------------------------------------------------------
FROM ${CUDA_DEVEL_IMAGE} AS native-builder

ARG NOVA_BUILD_JOBS=8
ARG CTRANSLATE2_VERSION=v4.8.2
ARG CTRANSLATE2_COMMIT=d44d2d069eb88c7b7804da864c10c201501cb4a9
ARG LLAMA_CPP_VERSION=v0.5.0
ARG LLAMA_CPP_COMMIT=7fe450e19305b828c199d602c23a8337aaa1f03b

ENV DEBIAN_FRONTEND=noninteractive \
    CUDA_HOME=/usr/local/cuda \
    PATH="/usr/local/cuda/bin:${PATH}"

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        cmake \
        curl \
        git \
        libopenblas-dev \
        ninja-build \
        pkg-config

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /usr/local/bin/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv venv --python 3.11 /opt/build-venv && \
    uv pip install --python /opt/build-venv/bin/python \
        pybind11==2.11.1 \
        wheel \
        setuptools==69.5.1 \
        'numpy<2' \
        pyyaml

# Build CTranslate2 v4.8.2 with CUDA SM 8.7 installed to /opt/ctranslate2
RUN git clone --depth 1 --branch "${CTRANSLATE2_VERSION}" --recursive \
        https://github.com/OpenNMT/CTranslate2.git /tmp/CTranslate2 && \
    test "$(git -C /tmp/CTranslate2 rev-parse HEAD)" = "${CTRANSLATE2_COMMIT}" && \
    cmake -S /tmp/CTranslate2 -B /tmp/CTranslate2/build -G Ninja \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=/opt/ctranslate2 \
        -DWITH_MKL=OFF \
        -DWITH_OPENBLAS=ON \
        -DOPENMP_RUNTIME=COMP \
        -DWITH_CUDA=ON \
        -DWITH_CUDNN=ON \
        -DCUDA_ARCH_LIST=8.7 \
        -DCUDA_TOOLKIT_ROOT_DIR=/usr/local/cuda \
        -DBUILD_CLI=OFF && \
    cmake --build /tmp/CTranslate2/build -j "${NOVA_BUILD_JOBS}" && \
    cmake --install /tmp/CTranslate2/build && \
    mkdir -p /opt/ctranslate2/wheels && \
    ( \
        cd /tmp/CTranslate2/python && \
        export CTRANSLATE2_ROOT=/opt/ctranslate2 && \
        export LDFLAGS="-Wl,-rpath,/opt/ctranslate2/lib" && \
        export CMAKE_BUILD_PARALLEL_LEVEL="${NOVA_BUILD_JOBS}" && \
        /opt/build-venv/bin/python setup.py bdist_wheel \
    ) && \
    cp /tmp/CTranslate2/python/dist/*.whl /opt/ctranslate2/wheels/ && \
    test -f /opt/ctranslate2/wheels/ctranslate2-4.8.2-cp311-cp311-linux_aarch64.whl && \
    rm -rf /tmp/CTranslate2

# Build llama.cpp v0.5.0 llama-server with CUDA SM 8.7
RUN git clone --depth 1 --branch "${LLAMA_CPP_VERSION}" \
        https://github.com/ggml-org/llama.cpp.git /tmp/llama.cpp && \
    test "$(git -C /tmp/llama.cpp rev-parse HEAD)" = "${LLAMA_CPP_COMMIT}" && \
    cmake -S /tmp/llama.cpp -B /tmp/llama.cpp/build -G Ninja \
        -DGGML_CUDA=ON \
        -DCMAKE_CUDA_ARCHITECTURES=87 \
        -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc \
        -DLLAMA_BUILD_TESTS=OFF \
        -DLLAMA_BUILD_EXAMPLES=OFF \
        -DLLAMA_CURL=OFF \
        -DCMAKE_BUILD_TYPE=Release && \
    cmake --build /tmp/llama.cpp/build --target llama-server -j "${NOVA_BUILD_JOBS}" && \
    mkdir -p /opt/llama/bin /opt/llama/lib && \
    cp /tmp/llama.cpp/build/bin/llama-server /opt/llama/bin/llama-server && \
    { cp -a /tmp/llama.cpp/build/bin/*.so* /opt/llama/lib/ 2>/dev/null || true; } && \
    test -x /opt/llama/bin/llama-server && \
    rm -rf /tmp/llama.cpp

# Indirection stage allowing reuse of a prebuilt native image via --build-arg NATIVE_STAGE=<image>
FROM ${NATIVE_STAGE} AS native-artifacts

# ---------------------------------------------------------------------------
# Stage 3: Shared production runtime base (prerecorded baseline + voice + LLM + RAG)
# ---------------------------------------------------------------------------
FROM ${CUDA_RUNTIME_IMAGE} AS runtime-base

ENV DEBIAN_FRONTEND=noninteractive

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        ffmpeg \
        git \
        libgl1 \
        libglib2.0-0 \
        libgomp1 \
        libopenblas0 \
        libsndfile1 \
        tzdata

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /usr/local/bin/

# Install native CTranslate2 and llama-server runtime artifacts from native-artifacts
COPY --from=native-artifacts /opt/ctranslate2/lib /opt/ctranslate2/lib
COPY --from=native-artifacts /opt/llama/bin/llama-server /usr/local/bin/llama-server
COPY --from=native-artifacts /opt/llama/lib /usr/local/lib

RUN printf '/opt/ctranslate2/lib\n/usr/local/lib\n' > /etc/ld.so.conf.d/nova-avatar.conf && \
    ldconfig

WORKDIR /app

RUN --mount=type=cache,target=/root/.cache/uv uv python install 3.11

# Stage the SM 8.7 CTranslate2 wheel and install Python dependencies BEFORE copying src/
# so editing application code or frontend files never invalidates the uv sync layer.
COPY --from=native-artifacts /opt/ctranslate2/wheels /app/.local/jetson/wheels/
COPY pyproject.toml uv.lock README.md LICENSE NOTICE THIRD_PARTY_NOTICES.md ./
COPY src/avatars/musetalk/pyproject.toml ./src/avatars/musetalk/pyproject.toml
COPY scripts/docker/fix-jetson-wheel-tags.py scripts/docker/setup-melotts.sh ./scripts/docker/

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --python 3.11 --no-dev --no-install-project --extra vad --upgrade-package ctranslate2 && \
    /app/.venv/bin/python scripts/docker/fix-jetson-wheel-tags.py && \
    bash scripts/docker/setup-melotts.sh /app/.venv-melotts

# Copy application source, immutable factory configs, scripts, and web/dist last for fast rebuilds
COPY src/ ./src/
COPY config/config.yaml config/config_*.yaml config/prompt_en.txt config/*.env.example ./config/
COPY scripts/ops/check-cuda.py ./scripts/ops/check-cuda.py
COPY scripts/docker/docker-entrypoint.sh ./scripts/docker/docker-entrypoint.sh
COPY scripts/workers/melotts_worker.py ./scripts/workers/melotts_worker.py
COPY scripts/workers/yolo_proximity_worker.py ./scripts/workers/yolo_proximity_worker.py
COPY scripts/dev/lib/server-config.sh ./scripts/dev/lib/server-config.sh
COPY --from=web-builder /src/web/dist /app/web/dist

RUN chmod +x /app/scripts/docker/docker-entrypoint.sh && \
    mkdir -p /app/models /app/llama /app/data /app/state /app/secrets /app/ssl_certs /app/.cache/jetson /app/logs

ENV PYTHONPATH=/app \
    NOVA_AVATAR_STATE_DIR=/app/state \
    NOVA_AVATAR_SECRETS_DIR=/app/secrets \
    NOVA_AVATAR_CACHE_DIR=/app/.cache/jetson \
    NOVA_CONFIG_FILE=config/config_commercial.yaml \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    OPENCV_FOR_THREADS_NUM=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:/usr/local/bin:${PATH}"

EXPOSE 8010

ENTRYPOINT ["/app/scripts/docker/docker-entrypoint.sh"]

# ---------------------------------------------------------------------------
# Stage 4: Optional realtime runtime (adds MuseTalk lip-sync dependencies)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime-realtime

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --python 3.11 --no-dev --extra vad --extra musetalk && \
    /app/.venv/bin/python scripts/docker/fix-jetson-wheel-tags.py

# ---------------------------------------------------------------------------
# Stage 5: Default production runtime target (must remain final stage)
# ---------------------------------------------------------------------------
FROM runtime-base AS runtime-core
