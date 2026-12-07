#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

docker build -t lkgs-local .
exec docker run --rm --name lkgs-local --network host \
  --user "$(id -u):$(id -g)" \
  -v "$PWD/data:/data" \
  lkgs-local
