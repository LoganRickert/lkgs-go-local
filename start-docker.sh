#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

target="runtime"
tag="lkgs-local"
gpu=()
case "${1:-}" in
  "")
    ;;
  ffmpeg)
    target="ffmpeg"
    tag="lkgs-local-ffmpeg"
    ;;
  ffmpeg-gpu)
    target="ffmpeg-gpu"
    tag="lkgs-local-ffmpeg-gpu"
    gpu=(--gpus all --env NVIDIA_DRIVER_CAPABILITIES=compute,utility,video)
    ;;
  *)
    echo "Use ./start-docker.sh, ./start-docker.sh ffmpeg, or ./start-docker.sh ffmpeg-gpu" >&2
    exit 1
    ;;
esac

docker build --target "$target" -t "$tag" .
exec docker run --rm --name lkgs-local --network host \
  "${gpu[@]}" \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  "$tag"
