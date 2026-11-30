#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

# Local CPU BGE-M3 embedding server for Nova Avatar's Haystack + Qdrant
# knowledge engine (ADR 0029). Binds strictly to loopback 127.0.0.1:11437
# with CUDA_VISIBLE_DEVICES="" so it never competes with the GPU LLM/avatar.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
DEFAULT_MODEL="$ROOT/models/knowledge/bge-m3-f16.gguf"
LEGACY_MODEL="$ROOT/models/ragflow/bge-m3-f16.gguf"

MODEL="${NOVA_EMBEDDING_MODEL_PATH:-}"
if [ -z "$MODEL" ]; then
    if [ -f "$DEFAULT_MODEL" ]; then
        MODEL="$DEFAULT_MODEL"
    elif [ -f "$LEGACY_MODEL" ]; then
        MODEL="$LEGACY_MODEL"
    else
        MODEL="$DEFAULT_MODEL"
    fi
fi

HOST="${NOVA_EMBEDDING_HOST:-127.0.0.1}"
PORT="${NOVA_EMBEDDING_PORT:-11437}"
ALIAS="${NOVA_EMBEDDING_MODEL:-bge-m3}"
# BGE-M3 is not causal: llama.cpp embeds an input in a single micro-batch, so
# context, batch and micro-batch sizes share one limit. Peak RSS ~3.5 GB at 2048.
CONTEXT="${NOVA_EMBEDDING_CONTEXT:-2048}"
THREADS="${NOVA_EMBEDDING_THREADS:-4}"

SERVER="${NOVA_EMBEDDING_LLAMA_SERVER:-}"
if [ -z "$SERVER" ]; then
    SERVER="$(command -v llama-server || printf '%s' "$HOME/llama/llama.cpp/build/bin/llama-server")"
fi
if [ ! -x "$SERVER" ]; then
    printf '找不到 llama-server（%s）；可用 NOVA_EMBEDDING_LLAMA_SERVER 指定。\n' "$SERVER" >&2
    exit 1
fi
if [ ! -f "$MODEL" ]; then
    printf '找不到嵌入模型 %s；請放置 GGUF 權重或以 NOVA_EMBEDDING_MODEL_PATH 指定。\n' "$MODEL" >&2
    exit 1
fi

export CUDA_VISIBLE_DEVICES=""
exec "$SERVER" -m "$MODEL" --alias "$ALIAS" --embedding --pooling cls \
    --host "$HOST" --port "$PORT" -ngl 0 -t "$THREADS" -np 1 \
    -c "$CONTEXT" -b "$CONTEXT" -ub "$CONTEXT" --no-webui
