# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# 安裝與啟動腳本共用：訊息樣式、必要條件檢查、讀設定、前端依賴與建置。
# 先設定 PROJECT_ROOT 再 source；連同 process-control.sh 一起載入。

# shellcheck source=process-control.sh
. "$PROJECT_ROOT/scripts/process-control.sh"

NOVA_BACKEND_PORT=8010
NOVA_BACKEND_APP=core/nova_core/server/app.py
NOVA_WEB_DIR="$PROJECT_ROOT/web"

nova_heading() { printf '\n\033[0;34m── %s ──\033[0m\n' "$1"; }
nova_ok()      { printf '\033[0;32m✓\033[0m %s\n' "$1"; }
nova_note()    { printf '\033[1;33m%s\033[0m\n' "$1"; }
# 綠色標題後接網址，方便在終端機直接點開。
nova_link()    { printf '\033[0;32m%s: \033[0m%s\n' "$1" "$2"; }
nova_fail()    { printf '\033[0;31m❌ %s\033[0m\n' "$1" >&2; exit 1; }

# nova_require <指令> <缺少時的安裝提示>
nova_require() {
    command -v "$1" >/dev/null 2>&1 || nova_fail "找不到 $1。$2"
}

nova_require_python() {
    nova_require uv "請先執行 bash scripts/setup-env.sh"
    [ -d "$PROJECT_ROOT/.venv" ] || nova_fail "虛擬環境 .venv 不存在，請先執行 bash scripts/setup-env.sh"
}

nova_require_node() {
    nova_require node "請安裝 Node.js 22 或更高版本：https://nodejs.org/"
    nova_require npm "npm 通常隨 Node.js 一起安裝"
}

# 設定檔 $1 的絕對路徑，留空用預設檔；相對路徑以呼叫者目錄為準，
# 所以要在切換目錄之前呼叫。
nova_config_path() {
    local file
    file="$(realpath -m -- "${1:-$PROJECT_ROOT/config/config.yaml}")"
    [ -f "$file" ] || nova_fail "設定檔不存在: $file"
    printf '%s' "$file"
}

nova_protocol() {
    if grep -Eq '^[[:space:]]*ssl:[[:space:]]*true([[:space:]]|$)' "$1"; then echo https; else echo http; fi
}

# 只停止本專案殘留的後端；其他程式占用時報錯退出，不誤殺。
nova_clear_backend_port() {
    nova_clear_port "$NOVA_BACKEND_PORT" "*$NOVA_BACKEND_APP*" || exit 1
}

# npm 安裝時會寫 node_modules/.package-lock.json；package.json 或 lockfile 比它新，
# 代表換過版本或新增了套件，舊的 node_modules 會讓建置失敗。
nova_install_frontend() {
    local installed="$NOVA_WEB_DIR/node_modules/.package-lock.json" file
    for file in package.json package-lock.json; do
        if [ ! -f "$installed" ] || [ "$NOVA_WEB_DIR/$file" -nt "$installed" ]; then
            nova_note "安裝前端依賴..."
            (cd "$NOVA_WEB_DIR" && npm install)
            return
        fi
    done
}

# 前端原始檔與 dist 的內容雜湊。比對內容而非修改時間，才看得出保留舊時間的複製、
# 刪除的檔案和殘缺的 dist。
nova_hash_files() { LC_ALL=C sort -z | xargs -0r sha256sum | sha256sum; }
nova_frontend_sources() {
    (cd "$NOVA_WEB_DIR" && find . \( -name node_modules -o -name dist -o -name tests \) -prune \
        -o -type f -print0 | nova_hash_files)
}
nova_frontend_output() {
    (cd "$NOVA_WEB_DIR" && find . -name node_modules -prune -o -path './dist/*' -type f -print0 | nova_hash_files)
}

# 上次建置時記下的雜湊；放在 node_modules，不進 git 也不會被後端送出。
NOVA_FRONTEND_STAMP="$NOVA_WEB_DIR/node_modules/.nova-frontend-build"

nova_frontend_current() {
    [ -f "$NOVA_FRONTEND_STAMP" ] || return 1
    [ "$(cat "$NOVA_FRONTEND_STAMP")" = "$(nova_frontend_sources; nova_frontend_output)" ]
}

nova_build_frontend() {
    local sources
    # 建置前先算，建置途中的修改才會在下次觸發重建。
    sources="$(nova_frontend_sources)"
    (cd "$NOVA_WEB_DIR" && npm --silent run build -- --logLevel warn)
    printf '%s\n' "$sources" "$(nova_frontend_output)" > "$NOVA_FRONTEND_STAMP"
    nova_ok "前端已建置: $NOVA_WEB_DIR/dist"
}
