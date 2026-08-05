#!/usr/bin/env bash
# Package the agent-html-drop daemon image into a portable .tar.gz.
#
# Builds the image, then `docker save | gzip` into a single tarball that any
# Docker host can `docker load` — for air-gapped / offline targets that can't
# (or shouldn't) reach a registry or build from source.
#
# DOCKER_BUILDKIT=0 forces the legacy builder: its docker-save output loads on
# the widest range of Docker / containerd / podman versions. The Dockerfile has
# no BuildKit-only syntax (no --mount / multi-stage / heredoc), so the legacy
# build is identical to the BuildKit one.
#
# Usage:
#   bash scripts/docker-save.sh                                 # → agent-html-drop.tar.gz
#   IMG=agent-html-drop:0.2.4 OUT=/tmp/x.tar.gz bash scripts/docker-save.sh
#
# Then on the target host:
#   docker load -i agent-html-drop.tar.gz                      # → agent-html-drop:latest
set -euo pipefail

cd "$(dirname "$0")/.."

IMG="${IMG:-agent-html-drop:latest}"
OUT="${OUT:-agent-html-drop.tar.gz}"
TMP="${OUT}.tmp"
trap 'rm -f "$TMP"' EXIT

echo ">> building image: $IMG  (DOCKER_BUILDKIT=0 for portable docker-save output)"
DOCKER_BUILDKIT=0 docker build -t "$IMG" .

echo ">> saving image → $OUT"
# Stream into a .tmp then atomic-rename, so a failed/Ctrl-C run never leaves a
# half-written tarball that looks loadable (matches the repo's atomic-write rule).
docker save "$IMG" | gzip > "$TMP"
mv "$TMP" "$OUT"

echo ">> done"
du -h "$OUT"
echo "   load on the target host with:  docker load -i $OUT"
