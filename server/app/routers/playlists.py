"""Playlists, publishing, and transfer."""

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.deps import get_settings, require_auth
from app.models import Device, Photo, Playlist, PlaylistItem
from app.serialize import playlist_out
from app.services.decks import DeckError, clean_transition
from app.services.jobs import enqueue
from app.services.transfer import export_playlist, import_playlist

router = APIRouter(prefix="/api/playlists")


class PlaylistIn(BaseModel):
    name: str | None = None
    duration_ms: int | None = None
    transition: str | None = None
    transition_duration_ms: int | None = None


class ItemIn(BaseModel):
    photo_id: int
    duration_ms: int | None = None
    transition: str | None = None
    transition_duration_ms: int | None = None


class ItemsIn(BaseModel):
    items: list[ItemIn]


class AddPhotos(BaseModel):
    photo_ids: list[int]


class PublishIn(BaseModel):
    device_id: int
    sync: bool = False
    shuffle: bool = False


@router.get("")
def list_playlists(session: Session = Depends(require_auth)) -> list[dict]:
    rows = session.scalars(
        select(Playlist)
        .options(selectinload(Playlist.items).selectinload(PlaylistItem.photo))
        .order_by(Playlist.created_at.desc())
    ).all()
    return [playlist_out(session, row) for row in rows]


@router.post("")
def create_playlist(body: PlaylistIn, session: Session = Depends(require_auth)) -> dict:
    name, duration, transition, blend = _fields(body, "Playlist", 10000, "HardCut", 0)
    playlist = Playlist(name=name, duration_ms=duration, transition=transition, transition_duration_ms=blend)
    session.add(playlist)
    session.flush()
    return playlist_out(session, playlist, with_items=True)


@router.get("/{playlist_id}")
def get_playlist(playlist_id: int, session: Session = Depends(require_auth)) -> dict:
    return playlist_out(session, _playlist(session, playlist_id), with_items=True)


@router.get("/{playlist_id}/size")
def playlist_size(playlist_id: int, session: Session = Depends(require_auth)) -> dict:
    """Bytes the Go stores for this playlist. Each item is its own file, even when the photo repeats."""

    playlist = _playlist(session, playlist_id)
    ids = [item.photo_id for item in playlist.items]
    photos = {
        photo.id: photo
        for photo in session.scalars(select(Photo).where(Photo.id.in_(ids)))
    } if ids else {}
    total = 0
    missing = 0
    stills = 0
    videos = 0
    for item in playlist.items:
        photo = photos.get(item.photo_id)
        path = Path(photo.quilt_path) if photo is not None and photo.quilt_path else None
        if path is None or not path.is_file():
            missing += 1
            continue
        total += path.stat().st_size
        if photo is not None and photo.media_type == "video":
            videos += 1
        else:
            stills += 1
    return {"bytes": total, "photos": stills, "videos": videos, "missing": missing}


@router.patch("/{playlist_id}")
def update_playlist(playlist_id: int, body: PlaylistIn, session: Session = Depends(require_auth)) -> dict:
    playlist = _playlist(session, playlist_id)
    name, duration, transition, blend = _fields(
        body,
        playlist.name,
        playlist.duration_ms,
        playlist.transition,
        playlist.transition_duration_ms,
    )
    playlist.name = name
    playlist.duration_ms = duration
    playlist.transition = transition
    playlist.transition_duration_ms = blend
    return playlist_out(session, playlist, with_items=True)


@router.put("/{playlist_id}/items")
def replace_items(playlist_id: int, body: ItemsIn, session: Session = Depends(require_auth)) -> dict:
    playlist = _playlist(session, playlist_id)
    playlist.items.clear()
    session.flush()
    for index, item in enumerate(body.items):
        transition, blend = _optional_transition(item.transition, item.transition_duration_ms)
        session.add(
            PlaylistItem(
                playlist_id=playlist.id,
                photo_id=item.photo_id,
                position=index,
                duration_ms=item.duration_ms,
                transition=transition,
                transition_duration_ms=blend,
            )
        )
    session.flush()
    session.refresh(playlist)
    return playlist_out(session, playlist, with_items=True)


@router.post("/{playlist_id}/photos")
def add_photos(playlist_id: int, body: AddPhotos, session: Session = Depends(require_auth)) -> dict:
    playlist = _playlist(session, playlist_id)
    existing = {item.photo_id for item in playlist.items}
    position = len(playlist.items)
    for photo_id in body.photo_ids:
        if photo_id in existing:
            continue
        session.add(PlaylistItem(playlist_id=playlist.id, photo_id=photo_id, position=position))
        existing.add(photo_id)
        position += 1
    session.flush()
    session.refresh(playlist)
    return playlist_out(session, playlist, with_items=True)


@router.post("/{playlist_id}/publish")
def publish(playlist_id: int, body: PublishIn, session: Session = Depends(require_auth)) -> dict:
    playlist = _playlist(session, playlist_id)
    if not playlist.items:
        raise HTTPException(status_code=400, detail="Playlist has no photos")
    for item in playlist.items:
        photo = item.photo
        if photo is None or not photo.quilt_path:
            raise HTTPException(status_code=409, detail="Every photo needs a quilt before playback")
    job = enqueue(
        session,
        "publish",
        playlist_id=playlist.id,
        device_id=body.device_id,
        force=body.sync,
        shuffle=body.shuffle,
        message="Queued",
    )
    return {"job_id": job.id}


@router.get("/{playlist_id}/export")
def download(playlist_id: int, include_photos: bool = Query(False), session: Session = Depends(require_auth)):
    playlist = _playlist(session, playlist_id)
    payload = export_playlist(session, playlist, include_photos)
    stem = _download_stem(playlist.name)
    if include_photos:
        return Response(
            payload,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{stem}.zip"'},
        )
    return Response(
        payload,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{stem}.json"'},
    )


@router.post("/import")
async def upload_playlist(
    file: UploadFile = File(...),
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    raw = await file.read()
    if len(raw) > 512 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Playlist upload is too large")
    try:
        return import_playlist(session, settings, raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{playlist_id}")
def delete_playlist(playlist_id: int, session: Session = Depends(require_auth)) -> dict:
    playlist = _playlist(session, playlist_id)
    session.execute(update(Device).where(Device.last_playlist_id == playlist.id).values(last_playlist_id=None))
    session.delete(playlist)
    return {"ok": True}


def _download_stem(name: str) -> str:
    cleaned = "".join(ch for ch in name if ch not in '"\\/\r\n').strip()
    return cleaned or "playlist"


def _playlist(session: Session, playlist_id: int) -> Playlist:
    playlist = session.get(Playlist, playlist_id)
    if playlist is None:
        raise HTTPException(status_code=404, detail="Playlist not found")
    return playlist


def _fields(body: PlaylistIn, name: str, duration: int, transition: str, blend: int) -> tuple[str, int, str, int]:
    next_name = body.name.strip() if body.name is not None else name
    next_duration = body.duration_ms if body.duration_ms is not None else duration
    next_transition = body.transition if body.transition is not None else transition
    next_blend = body.transition_duration_ms if body.transition_duration_ms is not None else blend
    if next_duration < 0:
        raise HTTPException(status_code=400, detail="Hold Time cannot be negative")
    try:
        cleaned, cleaned_blend = clean_transition(next_transition, next_blend)
    except DeckError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return next_name or "Playlist", next_duration, cleaned, cleaned_blend


def _optional_transition(name: str | None, blend: int | None) -> tuple[str | None, int | None]:
    if name is None:
        return None, None
    try:
        cleaned, cleaned_blend = clean_transition(name, blend or 0)
    except DeckError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return cleaned, cleaned_blend
