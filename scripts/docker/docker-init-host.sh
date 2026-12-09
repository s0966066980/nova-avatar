#!/usr/bin/env bash
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
#
# Initialize the single host root directory layout for Nova Avatar Docker
# Compose deployments on Jetson AGX Orin (default: /srv/nova-avatar).

set -euo pipefail

usage() {
    cat <<'EOF'
Usage: scripts/docker/docker-init-host.sh [HOST_ROOT]

Creates the Nova Avatar host directory layout under HOST_ROOT (defaults to
NOVA_HOST_ROOT or /srv/nova-avatar), locks down secrets/ permissions (700),
and prints the credential and model deployment checklist.
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    usage
    exit 0
fi

HOST_ROOT="${1:-${NOVA_HOST_ROOT:-/srv/nova-avatar}}"

SUBDIRS=(
    models
    llama
    cache
    data
    state
    secrets
    ssl_certs
)

mkdir -p "$HOST_ROOT"
for subdir in "${SUBDIRS[@]}"; do
    mkdir -p "$HOST_ROOT/$subdir"
done

chmod 700 "$HOST_ROOT/secrets"

cat <<EOF
Initialized Nova Avatar host root: $HOST_ROOT

Directory layout:
  $HOST_ROOT/models     -> /app/models (ro)        ASR / MuseTalk / embedding weights
  $HOST_ROOT/llama      -> /app/llama (ro)         GGUF dialogue models
  $HOST_ROOT/cache      -> /app/.cache/jetson (rw) Hardware-bound TensorRT / TAESD cache
  $HOST_ROOT/data       -> /app/data (rw)          Avatars, prerecorded clips, Qdrant index, logs
  $HOST_ROOT/state      -> /app/state (rw)         Runtime overrides & knowledge settings
  $HOST_ROOT/secrets    -> /app/secrets (ro, 700)  Server-side isolated credentials (no symlinks)
  $HOST_ROOT/ssl_certs  -> /app/ssl_certs (ro)     Device HTTPS certificates

Deployment checklist before starting the container:
  1. Models & GGUF weights:
     - Place ASR / embedding / avatar weights under: $HOST_ROOT/models/
     - Place GGUF dialogue models under:             $HOST_ROOT/llama/
     - Place avatar / prerecorded assets under:      $HOST_ROOT/data/
  2. Server-side credentials (regular files only — symlinks are rejected):
     - $HOST_ROOT/secrets/cwa.env
     - $HOST_ROOT/secrets/google_tts.env
     - $HOST_ROOT/secrets/google-tts-sa.json
     - $HOST_ROOT/secrets/llm.env
  3. HTTPS certificates (optional for single-device TLS):
     - Place device cert/key under:                  $HOST_ROOT/ssl_certs/
  4. Compose environment:
     - cp .env.docker.example .env.docker
     - Set NOVA_HOST_ROOT=$HOST_ROOT in .env.docker
     - docker compose --env-file .env.docker up -d
EOF
