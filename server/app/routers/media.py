"""Basename downloads for the Go. No passphrase. No subpaths."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from app.services.publish import note_fetch

router = APIRouter()


@router.get("/media/{name}")
def media(name: str, request: Request):
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        raise HTTPException(status_code=404, detail="Not found")
    path = Path(request.app.state.settings.publish_dir) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    note_fetch(name)
    return FileResponse(path)
