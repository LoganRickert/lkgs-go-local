#!/usr/bin/env bash
# Install depth estimation. CPU is the default. GPU uses the CUDA 12.8 wheels.
set -euo pipefail

cd "$(dirname "$0")/.."

mode="${1:-cpu}"
case "$mode" in
  cpu)
    index="https://download.pytorch.org/whl/cpu"
    ;;
  gpu)
    index="https://download.pytorch.org/whl/cu128"
    ;;
  *)
    echo "Use ./scripts/install-depth.sh or ./scripts/install-depth.sh gpu" >&2
    exit 1
    ;;
esac

if [[ ! -x .venv/bin/pip ]]; then
  echo "Missing .venv. From the repo root: python3 -m venv .venv && .venv/bin/pip install -e 'server[dev]'" >&2
  exit 1
fi

# Install torch from the chosen index first. The depth extra then leaves that wheel in place.
# Torch 2.15 has no CUDA build. The GPU pair is the newest CUDA 12.8 release, for driver 570.
if [[ "$mode" == "gpu" ]]; then
  .venv/bin/pip install --upgrade "torch==2.11.0" "torchvision==0.26.0" --index-url "$index" --extra-index-url https://pypi.org/simple
  constraint="$(mktemp)"
  printf 'torch==2.11.0\ntorchvision==0.26.0\n' > "$constraint"
  .venv/bin/pip install -e "server[dev,depth,fast]" -c "$constraint"
  rm -f "$constraint"
else
  .venv/bin/pip install --upgrade torch torchvision --index-url "$index" --extra-index-url https://pypi.org/simple
  .venv/bin/pip install -e "server[dev,depth,fast]"
fi
.venv/bin/python -c 'import torch, numba, moderngl, Cython; print(torch.__version__, "cuda", torch.version.cuda, "available", torch.cuda.is_available())'
