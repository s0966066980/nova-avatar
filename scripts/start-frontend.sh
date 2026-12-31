#!/usr/bin/env bash
# Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.
#
# 建置前端到 web/dist，由後端同源提供；--dev 改為啟動只綁本機的 Vite，僅供開發。
# 用法: bash scripts/start-frontend.sh [--dev] [設定檔]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=launch-common.sh
. "$PROJECT_ROOT/scripts/launch-common.sh"

DEV_PORT=3000
mode=build
if [ "${1:-}" = --dev ]; then
    mode=dev
    shift
fi
# Vite 從這個環境變數讀同一份設定的埠與 SSL。
CONFIG_FILE="$(nova_config_path "${1:-}")"
export CONFIG_FILE
nova_require_node
nova_install_frontend
protocol="$(nova_protocol "$CONFIG_FILE")"

if [ "$mode" = build ]; then
    nova_build_frontend
    nova_link "啟動後端後開啟控制台" "$protocol://localhost:$NOVA_BACKEND_PORT（舞台 /stage.html）"
    exit 0
fi

# 只停止本專案殘留的 Vite；其他程式占用時報錯退出，不誤殺。
nova_clear_port "$DEV_PORT" '*node_modules/*vite*' || exit 1
nova_link "開發頁面" "$protocol://127.0.0.1:$DEV_PORT"
nova_note "僅供開發；正式使用請建置後開啟後端 $NOVA_BACKEND_PORT。按 Ctrl+C 停止"
cd "$NOVA_WEB_DIR"
exec npm run dev
