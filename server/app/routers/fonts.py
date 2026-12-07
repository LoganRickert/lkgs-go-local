"""Serve the font files the editor draws with."""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.services.fonts import catalog, font_file

router = APIRouter(prefix="/api/fonts")


@router.get("")
def list_fonts() -> list[dict[str, str]]:
    return [{"id": face.id, "label": face.label} for face in catalog()]


@router.get("/{font_id}/{slot}")
def read_font(font_id: str, slot: str) -> FileResponse:
    path = font_file(font_id, slot)
    if path is None:
        raise HTTPException(status_code=404, detail="Font not found")
    media = "font/otf" if path.suffix.lower() == ".otf" else "font/ttf"
    return FileResponse(path, media_type=media)
