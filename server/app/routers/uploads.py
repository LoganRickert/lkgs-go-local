"""Chunked video uploads. Photos stay on the normal photo route."""

import json
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import get_settings, require_auth
from app.models import Photo, stereo_values
from app.serialize import photo_out
from app.services.hashing import sha256_file
from app.services.jobs import enqueue
from app.services.library_store import photo_dir, refresh_hash
from app.services.settings_store import get_value
from app.services.video import VIDEO_SUFFIXES, VideoError, clip_bounds, default_depth_stride, probe_duration, require_ffmpeg

router = APIRouter(prefix="/api/uploads")
MAX_CHUNK = 16 * 1024 * 1024


class UploadStart(BaseModel):
    filename: str
    size: int


class UploadFinish(BaseModel):
    start: float = 0
    end: float = 0
    rotation: int = 0
    stereo_pack: str = ""
    stereo_eye: str = ""


def _folder(settings: Settings, upload_id: str) -> Path:
    return settings.data_dir / "uploads" / upload_id


def _meta(folder: Path) -> dict:
    path = folder / "meta.json"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Upload not found")
    return json.loads(path.read_text(encoding="utf-8"))


@router.post("")
def start_upload(
    body: UploadStart,
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        require_ffmpeg(settings)
    except VideoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    suffix = Path(body.filename).suffix.lower()
    if suffix not in VIDEO_SUFFIXES:
        raise HTTPException(status_code=400, detail="Video must be MP4, MKV, or an iPhone movie")
    limit = int(get_value(session, "video_storage_bytes"))
    if body.size < 1 or body.size > limit:
        raise HTTPException(status_code=413, detail=f"Video is larger than {limit} bytes")
    upload_id = uuid.uuid4().hex
    folder = _folder(settings, upload_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(
        json.dumps({"filename": Path(body.filename).name, "size": int(body.size), "suffix": suffix}),
        encoding="utf-8",
    )
    return {"id": upload_id, "size": int(body.size)}


@router.get("/{upload_id}")
def upload_status(upload_id: str, session: Session = Depends(require_auth), settings: Settings = Depends(get_settings)) -> dict:
    folder = _folder(settings, upload_id)
    meta = _meta(folder)
    received = sorted(int(path.stem.split("-")[-1]) for path in folder.glob("chunk-*") if path.is_file())
    return {"id": upload_id, "size": meta["size"], "received": received}


@router.put("/{upload_id}/chunks/{index}")
async def upload_chunk(
    upload_id: str,
    index: int,
    request: Request,
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    if index < 0:
        raise HTTPException(status_code=400, detail="Chunk index must be 0 or more")
    folder = _folder(settings, upload_id)
    _meta(folder)
    body = await request.body()
    if len(body) > MAX_CHUNK:
        raise HTTPException(status_code=413, detail="Chunk is too large")
    if not body:
        raise HTTPException(status_code=400, detail="Chunk is empty")
    target = folder / f"chunk-{index:06d}"
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(body)
    temporary.replace(target)
    return {"ok": True, "index": index}


@router.post("/{upload_id}/complete")
def complete_upload(
    upload_id: str,
    body: UploadFinish,
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    folder = _folder(settings, upload_id)
    meta = _meta(folder)
    chunks = sorted(folder.glob("chunk-*"))
    if not chunks:
        raise HTTPException(status_code=400, detail="No video data was uploaded")
    assembled = folder / f"source{meta['suffix']}"
    with assembled.open("wb") as handle:
        for chunk in chunks:
            with chunk.open("rb") as incoming:
                shutil.copyfileobj(incoming, handle)
    if assembled.stat().st_size != int(meta["size"]):
        raise HTTPException(status_code=400, detail="The video upload is incomplete")
    limit = int(get_value(session, "video_storage_bytes"))
    if assembled.stat().st_size > limit:
        raise HTTPException(status_code=413, detail=f"Video is larger than {limit} bytes")
    rotation = int(body.rotation) % 360
    if rotation not in {0, 90, 180, 270}:
        raise HTTPException(status_code=400, detail="Rotation must be 0, 90, 180, or 270")
    try:
        layout, order = stereo_values(body.stereo_pack, body.stereo_eye)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        duration = probe_duration(settings, assembled)
        start, end = clip_bounds(float(body.start), float(body.end), duration)
    except VideoError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    photo = Photo(
        title=Path(meta["filename"]).stem,
        source_sha256=sha256_file(str(assembled)),
        media_type="video",
        depth_status="queued",
        video_status="pending",
        clip_start=start,
        clip_end=end,
        source_duration=duration,
        video_rotation=rotation,
        stereo_pack=layout,
        stereo_eye=order,
        depth_interpolate=False,
        depth_stride=default_depth_stride(int(get_value(session, "video_fps"))),
        depth_ease=float(get_value(session, "default_video_depth_ease")),
        unique_on_device=bool(get_value(session, "default_unique_on_device")),
    )
    session.add(photo)
    session.flush()
    library = photo_dir(settings, photo.id)
    source = library / assembled.name
    shutil.move(str(assembled), source)
    photo.source_path = str(source)
    refresh_hash(photo)
    enqueue(session, "depth", photo_id=photo.id, message="Queued")
    shutil.rmtree(folder, ignore_errors=True)
    return photo_out(session, photo)
