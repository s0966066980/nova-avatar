#!/usr/bin/env bash
# Derived from Kedreamix/Linly-Talker-Stream; Apache-2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.
#
# 建立 Python 環境，安裝 MuseTalk／OpenMMLab 與前端依賴。可重跑：現有的 .venv 會保留。
# 用法: bash scripts/setup-env.sh [musetalk]
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=launch-common.sh
. "$PROJECT_ROOT/scripts/launch-common.sh"

PYTHON_VERSION="3.10.19"
NODE_MAJOR=22
MUSETALK_PACKAGE=avatar/nova_render/musetalk/
# uv 固定版本與官方 release 壓縮檔 SHA-256（與 CI 相同版本）
UV_VERSION_PIN="0.11.21"
declare -A UV_SHA256=(
    [x86_64-unknown-linux-gnu]=8c88519b0ef0af9801fcdee419bbb12116bd9e6b18e162ae093c932d8b264050
    [aarch64-unknown-linux-gnu]=88e800834007cc5efd4675f166eb2a51e7e3ad19876d85fa8805a6fb5c922397
)

# 下載固定版本的 uv，驗證 SHA-256 後才安裝到 ~/.local/bin；不執行遠端安裝腳本。
install_uv() (
    set -e
    case "$(uname -m)" in
        x86_64 | amd64) target=x86_64-unknown-linux-gnu ;;
        aarch64 | arm64) target=aarch64-unknown-linux-gnu ;;
        *) nova_fail "沒有此架構的固定 uv 版本: $(uname -m)" ;;
    esac
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    curl --proto '=https' --tlsv1.2 -fLsS -o "$work/uv.tar.gz" \
        "https://github.com/astral-sh/uv/releases/download/$UV_VERSION_PIN/uv-$target.tar.gz" \
        || nova_fail "下載 uv $UV_VERSION_PIN 失敗"
    echo "${UV_SHA256[$target]}  $work/uv.tar.gz" | sha256sum --check --status \
        || nova_fail "uv $UV_VERSION_PIN 的 sha256 不符，已中止"
    tar -xzf "$work/uv.tar.gz" -C "$work"
    install -D -m 0755 -t "$HOME/.local/bin" "$work/uv-$target/uv" "$work/uv-$target/uvx"
)

prepare_uv() {
    if ! command -v uv >/dev/null 2>&1; then
        nova_note "找不到 uv，安裝 $UV_VERSION_PIN..."
        install_uv
        export PATH="$HOME/.local/bin:$PATH"
    fi
    nova_ok "$(uv --version)"
}

# 有 nvcc 的 CUDA toolkit 目錄；使用者指定的 CUDA_HOME 優先。
find_cuda_home() {
    local dir nvcc
    nvcc="$(command -v nvcc || true)"
    for dir in "${CUDA_HOME:-}" "$PROJECT_ROOT/.cuda-toolkit" /usr/local/cuda /usr/local/cuda-12.4 \
        /usr/local/cuda-12.1 /opt/cuda "${nvcc:+$(dirname "$(dirname "$nvcc")")}"; do
        if [ -n "$dir" ] && [ -x "$dir/bin/nvcc" ]; then
            printf '%s' "$dir"
            return 0
        fi
    done
    return 1
}

# torch 2.5 + cu124 沒有官方 mmcv 預編譯包，mim 會從原始碼編譯，需要 CUDA toolkit。
setup_cuda_home() {
    if ! CUDA_HOME="$(find_cuda_home)"; then
        nova_note "mmcv 必須從原始碼編譯，請安裝 CUDA Toolkit 12.4，或放到專案的 .cuda-toolkit/，例如："
        nova_note "  conda create -p .cuda-toolkit -c nvidia cuda-nvcc=12.4 cuda-libraries-dev=12.4 --yes"
        nova_fail "未設定 CUDA_HOME，且找不到 nvcc"
    fi
    # 部分工具只認 lib64；conda/pip 安裝的 toolkit 通常只有 lib。
    if [ -d "$CUDA_HOME/lib" ] && [ ! -e "$CUDA_HOME/lib64" ]; then
        ln -s lib "$CUDA_HOME/lib64"
    fi
    export CUDA_HOME PATH="$CUDA_HOME/bin:$PATH"
    export LD_LIBRARY_PATH="$CUDA_HOME/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
    # gcc 13.3 超出 CUDA 12.4 官方支援上限（13.2），允許繼續編譯。
    export NVCC_PREPEND_FLAGS="${NVCC_PREPEND_FLAGS:-} -allow-unsupported-compiler"
    # 只編本機 GPU 架構，避免 mmcv 為所有 sm 編譯。
    if [ -z "${TORCH_CUDA_ARCH_LIST:-}" ] && command -v nvidia-smi >/dev/null 2>&1; then
        read -r TORCH_CUDA_ARCH_LIST < <(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null) || true
        if [ -n "$TORCH_CUDA_ARCH_LIST" ]; then export TORCH_CUDA_ARCH_LIST; else unset TORCH_CUDA_ARCH_LIST; fi
    fi
    nova_ok "CUDA_HOME=$CUDA_HOME（架構 ${TORCH_CUDA_ARCH_LIST:-自動}）"
}

install_python() {
    cd "$PROJECT_ROOT"
    if [ ! -d .venv ]; then
        uv python install "$PYTHON_VERSION"
        uv venv --python "$PYTHON_VERSION"
    fi
    # --inexact 保留環境裡另外安裝的套件（MuseTalk、TensorRT）。
    uv sync --inexact --extra vad --extra musetalk
    nova_ok "$(uv run python --version)"
}

install_musetalk() {
    cd "$PROJECT_ROOT"
    setup_cuda_home
    # setuptools 69.5.1 needs wheel for the builds without isolation (chumpy, mmcv).
    uv pip install wheel==0.48.0
    uv pip install chumpy==0.70 --no-build-isolation
    uv pip install ninja==1.13.0
    uv pip install -e "$MUSETALK_PACKAGE"
    uv run mim install mmengine==0.10.7
    FORCE_CUDA=1 MMCV_WITH_OPS=1 uv run mim install mmcv==2.2.0 --no-build-isolation
    uv run mim install mmdet==3.1.0
    uv run mim install mmpose==1.3.2
    bash avatar/scripts/post_musetalk_install.sh
}

install_frontend() {
    nova_require_node
    [ "$(node -p 'process.versions.node.split(".")[0]')" -ge "$NODE_MAJOR" ] \
        || nova_fail "需要 Node.js $NODE_MAJOR 或更高版本，目前為 $(node --version)"
    (cd "$NOVA_WEB_DIR" && npm ci)
}

show_next_steps() {
    nova_heading "安裝完成，接下來"
    cat <<'STEPS'
1. 準備 LLM：把 GGUF 模型放進 models/llm/，或用 ollama pull（見 README「接入 LLM」）
2. 下載 MuseTalk 權重：bash avatar/scripts/download_musetalk_weights.sh
3. 建立 HTTPS 憑證：  bash scripts/create_ssl_certs.sh
4. 啟動：            bash scripts/start-all.sh
STEPS
}

main() {
    [ "${1:-musetalk}" = musetalk ] || nova_fail "不支援的數字人 '$1'；目前只有 musetalk"
    nova_heading "uv"
    prepare_uv
    nova_heading "Python 環境"
    install_python
    nova_heading "MuseTalk"
    install_musetalk
    nova_heading "前端依賴"
    install_frontend
    show_next_steps
}

# 測試會 source 本檔後呼叫個別函式。
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
