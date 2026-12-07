#!/bin/sh
set -eu
mkdir -p /data/library /data/publish /data/models
exec /opt/venv/bin/uvicorn app.main:app --app-dir /app/server --host 0.0.0.0 --port "${LKGS_PORT:-8000}"
