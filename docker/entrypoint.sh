#!/bin/sh
set -eu
mkdir -p /data/library /data/publish /data/models
# Torch looks up a login name. The process uid can be a host id this image does not have.
if [ -z "${USER:-}" ]; then
  export USER=lkgs
fi
exec /opt/venv/bin/uvicorn app.main:app --app-dir /app/server --host 0.0.0.0 --port "${LKGS_PORT:-8000}"
