#!/usr/bin/env bash
# Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.
#
# 在前景啟動後端；控制台與舞台（web/dist）由它同源提供。
# 用法: bash scripts/start-backend.sh [設定檔]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=launch-common.sh
. "$PROJECT_ROOT/scripts/launch-common.sh"

CONFIG_FILE="$(nova_config_path "${1:-}")"
nova_require_python
cd "$PROJECT_ROOT"
nova_clear_backend_port

nova_ok "設定檔: $CONFIG_FILE"
nova_link "控制台" "$(nova_protocol "$CONFIG_FILE")://localhost:$NOVA_BACKEND_PORT（舞台 /stage.html）"
nova_note "前端未建置時請先執行 bash scripts/start-frontend.sh；按 Ctrl+C 停止"
# exec：停止訊號直接送到後端。
exec uv run python "$NOVA_BACKEND_APP" --config "$CONFIG_FILE"
