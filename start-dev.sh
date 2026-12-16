#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ -f .env ]]; then
  set -a
  source .env
  set +a
fi

export LKGS_DATA_DIR="${PWD}/data-dev"
mkdir -p "$LKGS_DATA_DIR"

if [[ ! -x .venv/bin/uvicorn ]]; then
  echo "Missing .venv. From the repo root: python3 -m venv .venv && .venv/bin/pip install -e 'server[dev]'" >&2
  exit 1
fi

pnpm_bin="$(command -v pnpm || true)"
if [[ -z "$pnpm_bin" && -x "${HOME}/.local/share/pnpm/pnpm" ]]; then
  pnpm_bin="${HOME}/.local/share/pnpm/pnpm"
fi
if [[ -z "$pnpm_bin" ]]; then
  echo "pnpm is not on PATH." >&2
  exit 1
fi

vite_pid=""
cleanup() {
  if [[ -n "$vite_pid" ]]; then
    kill "$vite_pid" 2>/dev/null || true
    wait "$vite_pid" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "Library: ${LKGS_DATA_DIR}"
echo "API:     http://0.0.0.0:8000  (the Go downloads from this machine's LAN address)"
echo "Editor:  http://127.0.0.1:5173"
if .venv/bin/python -c 'import torch' >/dev/null 2>&1; then
  .venv/bin/python -c 'import torch; print("Depth:   GPU (" + torch.__version__ + ")") if torch.cuda.is_available() else print("Depth:   CPU (" + torch.__version__ + ")")'
else
  echo "Depth:   not installed. Run ./scripts/install-depth.sh or ./scripts/install-depth.sh gpu"
fi
if [[ -n "${LKGS_DEFOM_DIR:-}" ]]; then
  echo "DEFOM:   configured"
else
  echo "DEFOM:   not configured. Set LKGS_DEFOM_DIR."
fi
if [[ -n "${LKGS_GODEPTH_DIR:-}" ]]; then
  echo "GoDepth: configured"
else
  echo "GoDepth: not configured. Set LKGS_GODEPTH_DIR."
fi

(cd client && exec "$pnpm_bin" dev --host 127.0.0.1 --port 5173) &
vite_pid=$!

.venv/bin/uvicorn app.main:app \
  --app-dir server \
  --host 0.0.0.0 \
  --port 8000 \
  --reload \
  --reload-dir server
