#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Container entrypoint for Nova Avatar single-origin (:8010) Jetson deployment.
# Validates mounted directories and web/dist, optionally runs CUDA verification,
# and execs the backend directly in the foreground so SIGTERM reaches Python
# cleanly to shut down the Owned llama-server child process.

set -euo pipefail

PROJECT_ROOT="${NOVA_APP_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"

if [ -n "${NOVA_PYTHON_BIN:-}" ]; then
    PYTHON_BIN="$NOVA_PYTHON_BIN"
elif [ -x "$PROJECT_ROOT/.venv/bin/python" ]; then
    PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
else
    PYTHON_BIN="$(command -v python3)"
fi

if [ $# -gt 0 ] && [[ "$1" != -* ]]; then
    CONFIG_FILE="$1"
    shift
else
    CONFIG_FILE="${NOVA_CONFIG_FILE:-config/config_commercial.yaml}"
fi

STATE_DIR="${NOVA_AVATAR_STATE_DIR:-$PROJECT_ROOT/state}"
SECRETS_DIR="${NOVA_AVATAR_SECRETS_DIR:-$PROJECT_ROOT/secrets}"
CACHE_DIR="${NOVA_AVATAR_CACHE_DIR:-$PROJECT_ROOT/.cache/jetson}"

# Validate required mount points
for dir in "$PROJECT_ROOT/models" "$PROJECT_ROOT/llama" "$SECRETS_DIR"; do
    if [ ! -d "$dir" ]; then
        echo "[nova-entrypoint] ERROR: required mount directory is missing: $dir" >&2
        exit 1
    fi
done

for dir in "$PROJECT_ROOT/data" "$STATE_DIR" "$CACHE_DIR"; do
    if [ ! -d "$dir" ]; then
        echo "[nova-entrypoint] ERROR: required writable directory is missing: $dir" >&2
        exit 1
    fi
    if [ ! -w "$dir" ]; then
        echo "[nova-entrypoint] ERROR: directory is not writable: $dir" >&2
        exit 1
    fi
done

mkdir -p "$PROJECT_ROOT/logs"

# Validate prebuilt single-origin frontend bundle
if [ ! -f "$PROJECT_ROOT/web/dist/index.html" ] || [ ! -f "$PROJECT_ROOT/web/dist/stage.html" ]; then
    echo "[nova-entrypoint] ERROR: web/dist (index.html / stage.html) is missing under $PROJECT_ROOT/web/dist" >&2
    exit 1
fi

# Validate config file
if [[ "$CONFIG_FILE" = /* ]]; then
    RESOLVED_CONFIG="$CONFIG_FILE"
else
    RESOLVED_CONFIG="$PROJECT_ROOT/$CONFIG_FILE"
fi
if [ ! -f "$RESOLVED_CONFIG" ]; then
    echo "[nova-entrypoint] ERROR: config file not found: $CONFIG_FILE" >&2
    exit 1
fi

# Optional CUDA self-check before starting the backend
SKIP_CUDA="${NOVA_SKIP_CUDA_CHECK:-0}"
if [ "$SKIP_CUDA" != "1" ] && [ "$SKIP_CUDA" != "true" ]; then
    echo "[nova-entrypoint] Running CUDA verification (set NOVA_SKIP_CUDA_CHECK=1 to skip)..."
    "$PYTHON_BIN" "$PROJECT_ROOT/scripts/ops/check-cuda.py"
fi

cd "$PROJECT_ROOT"
echo "[nova-entrypoint] Starting Nova Avatar (:8010) with config: $CONFIG_FILE"
exec "$PYTHON_BIN" src/server/app.py --config "$CONFIG_FILE" "$@"
