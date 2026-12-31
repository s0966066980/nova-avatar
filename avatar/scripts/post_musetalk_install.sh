#!/usr/bin/env bash
# Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.
#
# mmdet 3.1.0 refuses mmcv 2.2.0 although it works; raise the version it accepts.
# Only the project's own .venv is patched, never an active VIRTUAL_ENV or the system Python.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ACCEPTED="mmcv_maximum_version = '2.2.1'"

shopt -s nullglob
targets=("$PROJECT_ROOT"/.venv/lib/python3.*/site-packages/mmdet/__init__.py)
if [ "${#targets[@]}" -eq 0 ]; then
    echo "❌ $PROJECT_ROOT/.venv 中找不到 mmdet，請先執行 bash scripts/setup-env.sh" >&2
    exit 1
fi
sed -i "s/mmcv_maximum_version = '[^']*'/$ACCEPTED/" "${targets[@]}"
for target in "${targets[@]}"; do
    grep -qF "$ACCEPTED" "$target" || { echo "❌ 無法修補 $target" >&2; exit 1; }
    echo "✓ $target 接受 mmcv 2.2"
done
