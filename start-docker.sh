#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

target="runtime"
tag="lkgs-local"
if [ "${1:-}" = "ffmpeg" ]; then
  target="ffmpeg"
  tag="lkgs-local-ffmpeg"
fi

docker build --target "$target" -t "$tag" .
exec docker run --rm --name lkgs-local --network host \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  "$tag"
