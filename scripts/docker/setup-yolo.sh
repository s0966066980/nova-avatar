#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Opt-in installer for the isolated YOLO proximity environment (.venv-yolo).
# Ultralytics is licensed under AGPL-3.0 and is NOT bundled into the default
# Apache-2.0 Nova Avatar environment or Docker image.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
YOLO_VENV="${1:-$PROJECT_ROOT/.venv-yolo}"
ARCH="$(uname -m)"

if [[ "$ARCH" == "aarch64" && "${NOVA_YOLO_CPU_ONLY:-0}" != "1" ]]; then
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cu130"
    TORCH_PKGS=("torch==2.11.0" "torchvision==0.26.0")
else
    TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"
    TORCH_PKGS=("torch" "torchvision")
fi

uv venv --python 3.11 "$YOLO_VENV"
uv pip install --python "$YOLO_VENV/bin/python" \
    --index-url "$TORCH_INDEX_URL" \
    --extra-index-url https://pypi.org/simple \
    --index-strategy unsafe-best-match \
    "${TORCH_PKGS[@]}" \
    "ultralytics>=8.3" \
    "opencv-python-headless<4.12" \
    "numpy<2"
"$YOLO_VENV/bin/python" "$PROJECT_ROOT/scripts/docker/fix-jetson-wheel-tags.py" || true

echo "[nova-yolo] Isolated environment ready at $YOLO_VENV"
echo "[nova-yolo] Place yolo26n-seg.pt and yolo26n-depth.pt under models/yolo/ (or /srv/nova-avatar/models/yolo/)."
