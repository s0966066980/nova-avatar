#!/usr/bin/env bash
# Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.
#
# 建置前端、啟動後端，等到可以使用再列出網址；結束時整組停止。
# 用法: bash scripts/start-all.sh [設定檔]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=launch-common.sh
. "$PROJECT_ROOT/scripts/launch-common.sh"

READY_TIMEOUT_SECONDS=180
LOGS_KEPT=5
BACKEND_LOG="$PROJECT_ROOT/logs/start-all-backend.log"
# 後端以 setsid 啟動，自成程序群組（PID 即 PGID）；結束時整組終止，uv 子程序不會成孤兒。
backend=""

stop_backend() {
    local status=$?
    trap - EXIT
    # 收尾期間不再被 Ctrl+C 打斷，避免留下孤兒程序。
    trap '' INT TERM
    # 先 SIGTERM 讓後端關閉連線與 llama-server，寬限期後才 SIGKILL。
    if [ -n "$backend" ]; then
        nova_note "正在停止後端..."
        nova_stop_group "$backend" || nova_note "⚠ 後端程序群組 $backend 未能停止，請手動處理"
    fi
    exit "$status"
}

# 上次的日誌改名為 <log>.<時間> 保留，只留最新幾份。
rotate_log() {
    mkdir -p "$(dirname "$BACKEND_LOG")"
    [ -s "$BACKEND_LOG" ] || return 0
    mv -- "$BACKEND_LOG" "$BACKEND_LOG.$(date +%Y%m%d-%H%M%S)"
    local -a old
    mapfile -t old < <(ls -1t -- "$BACKEND_LOG".* | tail -n "+$((LOGS_KEPT + 1))")
    [ "${#old[@]}" -eq 0 ] || rm -f -- "${old[@]}"
}

start_backend() {
    rotate_log
    # 非互動腳本的背景子程序不是群組領頭，setsid 不會 fork。
    setsid uv run python "$NOVA_BACKEND_APP" --config "$CONFIG_FILE" >>"$BACKEND_LOG" 2>&1 &
    backend=$!
    nova_ok "後端 PID $backend，日誌: $BACKEND_LOG"
}

wait_until_ready() {
    local deadline=$((SECONDS + READY_TIMEOUT_SECONDS)) health
    while [ "$SECONDS" -lt "$deadline" ]; do
        kill -0 "$backend" 2>/dev/null || nova_fail "後端已結束，請檢視 $BACKEND_LOG"
        health="$(curl -sk --max-time 2 "$1/health" 2>/dev/null || true)"
        [[ "$health" != *'"ready": true'* ]] || return 0
        sleep 0.5
    done
    nova_fail "等待後端逾時，請檢視 $BACKEND_LOG"
}

show_links() {
    local url="$1" address
    nova_ok "後端已就緒: $url"
    nova_link "控制台 Local" "$url"
    # 只有設定檔開放 0.0.0.0 時，其他裝置才連得進來。
    if grep -Eq "^[[:space:]]*listenhost:[[:space:]]*[\"']?0\.0\.0\.0" "$CONFIG_FILE"; then
        read -r address _ <<<"$(hostname -I 2>/dev/null || true)" || true
        if [ -n "${address:-}" ]; then
            nova_link "控制台 Network" "${url/localhost/$address}"
            nova_note "控制台沒有登入密碼，同一區網的任何人都能操作"
        fi
    fi
    nova_link "數字人舞台 Local" "$url/stage.html"
    nova_note "場域全螢幕請執行 bash scripts/start-kiosk.sh；按 Ctrl+C 停止全部服務"
}

CONFIG_FILE="$(nova_config_path "${1:-}")"
export CONFIG_FILE
trap stop_backend EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

nova_require_python
nova_require_node
nova_require setsid "請安裝 util-linux"
nova_ok "設定檔: $CONFIG_FILE"
nova_clear_backend_port

nova_heading "前端"
nova_install_frontend
if nova_frontend_current; then
    nova_ok "前端沒有變更，使用現有建置"
else
    nova_build_frontend
fi

nova_heading "後端"
cd "$PROJECT_ROOT"
url="$(nova_protocol "$CONFIG_FILE")://localhost:$NOVA_BACKEND_PORT"
start_backend
nova_note "等待後端就緒（首次載入數字人可能需要一兩分鐘）..."
wait_until_ready "$url"
show_links "$url"

# 後端自行結束時，以它的結束碼離開。
status=0
wait "$backend" || status=$?
[ "$status" -eq 0 ] || nova_note "後端已結束（代碼 $status），請檢視 $BACKEND_LOG"
exit "$status"
