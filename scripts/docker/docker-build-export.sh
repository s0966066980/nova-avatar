#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Build ARM64 Nova Avatar Jetson Docker images (runtime-core or runtime-realtime)
# on a build Orin and optionally export an offline .tar.gz archive for `docker load`.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

TARGET="runtime-core"
TAG=""
EXPORT_PATH=""
BUILD_JOBS="$(nproc 2>/dev/null || echo 8)"
NATIVE_IMAGE=""

usage() {
    cat <<'EOF'
Usage: scripts/docker/docker-build-export.sh [OPTIONS]

Options:
  --target <runtime-core|runtime-realtime|native-builder>
                                            Build target (default: runtime-core)
  --tag <image:tag>                         Output image tag (default: nova-avatar:jetson-core,
                                            nova-avatar:jetson-realtime, or nova-avatar-native:sm87)
  --native-image <image:tag>                Reuse a prebuilt native-builder image (skips CUDA compilation)
  --export <path.tar.gz>                    Export offline archive for `docker load`
  --jobs <N>                                Override NOVA_BUILD_JOBS build arg (default: nproc)
  -h, --help                                Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --target)
            [[ $# -ge 2 ]] || { echo "ERROR: --target requires a value" >&2; exit 1; }
            TARGET="$2"
            shift 2
            ;;
        --tag)
            [[ $# -ge 2 ]] || { echo "ERROR: --tag requires a value" >&2; exit 1; }
            TAG="$2"
            shift 2
            ;;
        --export)
            [[ $# -ge 2 ]] || { echo "ERROR: --export requires a value" >&2; exit 1; }
            EXPORT_PATH="$2"
            shift 2
            ;;
        --jobs)
            [[ $# -ge 2 ]] || { echo "ERROR: --jobs requires a value" >&2; exit 1; }
            BUILD_JOBS="$2"
            shift 2
            ;;
        --native-image)
            [[ $# -ge 2 ]] || { echo "ERROR: --native-image requires a value" >&2; exit 1; }
            NATIVE_IMAGE="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

case "$TARGET" in
    runtime-core)
        TAG="${TAG:-nova-avatar:jetson-core}"
        ;;
    runtime-realtime)
        TAG="${TAG:-nova-avatar:jetson-realtime}"
        ;;
    native-builder)
        TAG="${TAG:-nova-avatar-native:sm87}"
        ;;
    *)
        echo "ERROR: unsupported target '$TARGET' (expected runtime-core, runtime-realtime, or native-builder)" >&2
        exit 1
        ;;
esac

BUILD_ARGS=(
    build
    --target "$TARGET"
    -t "$TAG"
)

if [[ -n "$BUILD_JOBS" ]]; then
    BUILD_ARGS+=(--build-arg "NOVA_BUILD_JOBS=$BUILD_JOBS")
fi

if [[ -n "$NATIVE_IMAGE" ]]; then
    BUILD_ARGS+=(--build-arg "NATIVE_STAGE=$NATIVE_IMAGE")
fi

BUILD_ARGS+=("$PROJECT_ROOT")

echo "[nova-docker-build] Building target '$TARGET' as '$TAG'..."
DOCKER_BUILDKIT=1 docker "${BUILD_ARGS[@]}"

if [[ -n "$EXPORT_PATH" ]]; then
    mkdir -p "$(dirname "$EXPORT_PATH")"
    echo "[nova-docker-build] Exporting '$TAG' to '$EXPORT_PATH'..."
    if [[ "$EXPORT_PATH" == *.gz ]]; then
        docker save "$TAG" | gzip -c > "$EXPORT_PATH"
        echo "[nova-docker-build] Offline archive ready. On target Orin run:"
        echo "  gunzip -c $(basename "$EXPORT_PATH") | docker load"
    else
        docker save -o "$EXPORT_PATH" "$TAG"
        echo "[nova-docker-build] Offline archive ready. On target Orin run:"
        echo "  docker load -i $(basename "$EXPORT_PATH")"
    fi
fi

echo "[nova-docker-build] Done: $TAG"
