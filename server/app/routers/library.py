"""Photo library, uploads, quilts, and edits."""

import io
import json
import shutil
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import get_settings, require_auth
from app.models import Device, Job, Layer, Photo, PlaylistItem, stereo_values, utcnow
from app.serialize import photo_out
from app.services.fonts import known_font
from app.services.hashing import sha256_bytes
from app.services.jobs import enqueue
from app.services.library_store import (
    clear_derived,
    normalize_image,
    orient_upload,
    photo_dir,
    refresh_display,
    refresh_hash,
    tags_text,
    turn_layers,
    turn_source,
    write_preview,
)

router = APIRouter(prefix="/api/photos")


class LayerIn(BaseModel):
    kind: str = "rect"
    text: str = ""
    color: str = "#000000"
    opacity: float = 1
    x: float = 0
    y: float = 0
    w: float = 0.3
    h: float = 0.2
    font_size: float = 0.08
    font: str = "dejavu-sans"
    bold: bool = False
    italic: bool = False
    align: str = "left"
    radius: float = 0
    rotation: float = 0
    depth: float = 1
    blend: bool = False
    sliced: bool = False
    enabled: bool = True


class PhotoIn(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    unique_on_device: bool | None = None
    fit_mode: str | None = None
    pan_x: float | None = None
    pan_y: float | None = None
    zoom: float | None = None
    focus: float | None = None
    brightness: float | None = None
    contrast: float | None = None
    saturation: float | None = None
    warmth: float | None = None
    tint: float | None = None
    hue: float | None = None
    depth_scale: float | None = None
    depth_edge: str | None = None
    depth_source: str | None = None
    depth_interpolate: bool | None = None
    depth_stride: int | None = None
    output_format: str | None = None
    clip_start: float | None = None
    clip_end: float | None = None
    video_rotation: int | None = None
    view_roll: float | None = None
    audio_gain_db: float | None = None
    stereo_pack: str | None = None
    stereo_eye: str | None = None
    layers: list[LayerIn] | None = None
    playlist_ids: list[int] | None = None


class SyncBody(BaseModel):
    device_id: int
    sync_display: bool = False
    as_photo: bool = False


class RotateIn(BaseModel):
    direction: str = "cw"


@router.get("")
def list_photos(
    response: Response,
    session: Session = Depends(require_auth),
    sort: str = "newest",
    tag: str = "",
    q: str = "",
    unique: str = "",
    kind: str = "",
    limit: int = 0,
    offset: int = 0,
) -> list[dict]:
    stmt = select(Photo)
    if kind == "video":
        stmt = stmt.where(Photo.media_type == "video")
    elif kind == "photo":
        stmt = stmt.where(Photo.media_type != "video")
    if tag:
        stmt = stmt.where(Photo.tags.ilike(f"%{tag.strip()}%"))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Photo.title.ilike(like), Photo.description.ilike(like), Photo.tags.ilike(like)))
    if unique == "yes":
        stmt = stmt.where(Photo.unique_on_device.is_(True))
    elif unique == "no":
        stmt = stmt.where(Photo.unique_on_device.is_(False))
    if sort == "title":
        stmt = stmt.order_by(Photo.title.asc(), Photo.id.asc())
    elif sort == "oldest":
        stmt = stmt.order_by(Photo.created_at.asc(), Photo.id.asc())
    else:
        stmt = stmt.order_by(Photo.created_at.desc(), Photo.id.desc())
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    response.headers["X-Total-Count"] = str(int(total or 0))
    if limit > 0:
        stmt = stmt.offset(max(offset, 0)).limit(limit)
    photos = list(session.scalars(stmt).all())
    return [photo_out(session, photo) for photo in photos]


@router.post("")
async def upload_photos(
    files: list[UploadFile] = File(...),
    stereo_pack: str = Form(""),
    stereo_eye: str = Form(""),
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> list[dict]:
    from app.services.settings_store import get_value

    try:
        layout, order = stereo_values(stereo_pack, stereo_eye)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    limit = int(get_value(session, "upload_max_bytes"))
    created = []
    for upload in files:
        raw = await _read_limited(upload, limit)
        try:
            stored, suffix = normalize_image(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="That file is not an image") from exc
        digest = sha256_bytes(raw)
        duplicate = session.scalar(select(Photo.id).where(Photo.source_sha256 == digest))
        photo = Photo(
            title=Path(upload.filename or "Photo").stem,
            source_sha256=digest,
            media_type="photo",
            depth_status="queued",
            stereo_pack=layout,
            stereo_eye=order,
        )
        session.add(photo)
        session.flush()
        folder = photo_dir(settings, photo.id)
        source = folder / f"source{suffix}"
        source.write_bytes(stored)
        photo.source_path = str(source)
        photo.image_width, photo.image_height = write_preview(source, folder / "thumb.jpg")
        photo.thumb_path = str(folder / "thumb.jpg")
        refresh_hash(photo)
        enqueue(session, "depth", photo_id=photo.id, message="Queued")
        created.append(photo_out(session, photo, duplicate_of=duplicate))
    return created


@router.post("/quilt")
async def upload_quilt(
    image: UploadFile = File(...),
    sidecar: UploadFile | None = File(None),
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    from app.services.settings_store import get_value

    limit = int(get_value(session, "upload_max_bytes"))
    raw = await _read_limited(image, limit)
    suffix = Path(image.filename or "quilt.png").suffix.lower()
    if suffix not in {".jpg", ".jpeg", ".png"}:
        raise HTTPException(status_code=400, detail="A quilt is a JPEG or PNG")
    try:
        raw, suffix = orient_upload(raw, suffix)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="That file is not an image") from exc
    photo = Photo(
        title=Path(image.filename or "Quilt").stem,
        source_sha256=sha256_bytes(raw),
        media_type="quilt",
        depth_status="done",
        focus=0.5,
        depth_scale=1,
    )
    session.add(photo)
    session.flush()
    folder = photo_dir(settings, photo.id)
    source = folder / f"source{suffix if suffix != '.jpeg' else '.jpg'}"
    source.write_bytes(raw)
    photo.source_path = str(source)
    photo.quilt_path = str(source)
    from PIL import Image

    opened = Image.open(io.BytesIO(raw))
    photo.image_width, photo.image_height = opened.size
    side_path = Path(str(source) + ".json")
    if sidecar is not None and sidecar.filename:
        side_path.write_bytes(await _read_limited(sidecar, 2_000_000))
    else:
        from app.services.decks import guess_quilt_layout, quilt_sidecar

        columns, rows, aspect = guess_quilt_layout(image.filename or "", photo.image_width, photo.image_height)
        side_path.write_text(json.dumps(quilt_sidecar(columns, rows, aspect), indent=2) + "\n", encoding="utf-8")
    photo.sidecar_path = str(side_path)

    preview = opened.convert("RGB")
    preview.thumbnail((180, 320))
    thumb = folder / "thumb.jpg"
    preview.save(thumb, format="JPEG", quality=80)
    photo.thumb_path = str(thumb)
    photo.portrait_path = str(thumb)
    refresh_hash(photo)
    return photo_out(session, photo)


@router.get("/{photo_id}")
def get_photo(photo_id: int, session: Session = Depends(require_auth), settings: Settings = Depends(get_settings)) -> dict:
    photo = _photo(session, photo_id)
    _remember_duration(settings, photo)
    return photo_out(session, photo)


@router.post("/{photo_id}/rotate")
def rotate_photo(
    photo_id: int,
    body: RotateIn,
    session: Session = Depends(require_auth),
) -> dict:
    photo = _photo(session, photo_id)
    if photo.media_type == "video":
        if body.direction not in {"cw", "ccw"}:
            raise HTTPException(status_code=400, detail="Direction must be cw or ccw")
        turn = 90 if body.direction == "cw" else -90
        photo.video_rotation = (int(photo.video_rotation or 0) + turn) % 360
        turn_layers(photo, body.direction)
        photo.pan_x = 0.0
        photo.pan_y = 0.0
        _reset_video(photo)
        clear_derived(photo)
        refresh_hash(photo)
        _queue_depth(session, photo)
        return photo_out(session, photo)
    if photo.media_type != "photo":
        raise HTTPException(status_code=400, detail="An uploaded quilt stays in the order it was built")
    if body.direction not in {"cw", "ccw"}:
        raise HTTPException(status_code=400, detail="Direction must be cw or ccw")
    if not photo.source_path or not Path(photo.source_path).is_file():
        raise HTTPException(status_code=404, detail="Photo file is missing")
    try:
        turn_source(photo, body.direction)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="That photo could not be rotated") from exc
    turn_layers(photo, body.direction)
    photo.pan_x = 0.0
    photo.pan_y = 0.0
    refresh_display(photo)
    clear_derived(photo)
    refresh_hash(photo)
    _queue_depth(session, photo)
    return photo_out(session, photo)


@router.patch("/{photo_id}")
def update_photo(
    photo_id: int,
    body: PhotoIn,
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
) -> dict:
    photo = _photo(session, photo_id)
    if body.model_fields_set == {"playlist_ids"} and body.playlist_ids is not None:
        _assign_playlists(session, photo, body.playlist_ids)
        return photo_out(session, photo)
    limit = _remember_duration(settings, photo)
    aim_before = _frame_aim(photo)
    if body.title is not None:
        photo.title = body.title.strip()
    if body.description is not None:
        photo.description = body.description
    if body.tags is not None:
        photo.tags = tags_text(body.tags)
    if body.unique_on_device is not None:
        photo.unique_on_device = body.unique_on_device
    if body.fit_mode is not None:
        if body.fit_mode not in {"cover", "width"}:
            raise HTTPException(status_code=400, detail="Fit must be cover or width")
        photo.fit_mode = body.fit_mode
    if body.pan_x is not None:
        photo.pan_x = float(body.pan_x)
    if body.pan_y is not None:
        photo.pan_y = float(body.pan_y)
    if body.zoom is not None:
        photo.zoom = max(float(body.zoom), 1.0)
    if body.focus is not None:
        photo.focus = min(max(float(body.focus), 0.0), 1.0)
    if body.brightness is not None:
        photo.brightness = _span(body.brightness)
    if body.contrast is not None:
        photo.contrast = _span(body.contrast)
    if body.saturation is not None:
        photo.saturation = _span(body.saturation)
    if body.warmth is not None:
        photo.warmth = _span(body.warmth)
    if body.tint is not None:
        photo.tint = _span(body.tint)
    if body.hue is not None:
        photo.hue = min(max(float(body.hue), -180.0), 180.0)
    if body.depth_scale is not None:
        photo.depth_scale = max(float(body.depth_scale), 0.0)
    if body.depth_edge is not None:
        if body.depth_edge not in {"", "black", "background"}:
            raise HTTPException(status_code=400, detail="Depth edge must be continuous, black, or background")
        photo.depth_edge = body.depth_edge
    stereo_changed = False
    if body.stereo_pack is not None or body.stereo_eye is not None:
        try:
            layout, order = stereo_values(
                photo.stereo_pack if body.stereo_pack is None else body.stereo_pack,
                photo.stereo_eye if body.stereo_eye is None else body.stereo_eye,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        stereo_changed = layout != (photo.stereo_pack or "") or order != (photo.stereo_eye or "")
        photo.stereo_pack = layout
        photo.stereo_eye = order
        if layout not in {"lr", "tb"} and (photo.depth_source or "") in {"raft", "defom"}:
            photo.depth_source = ""
    depth_source_changed = False
    if body.depth_source is not None:
        source = body.depth_source
        if source not in {"", "raft", "defom"}:
            raise HTTPException(status_code=400, detail="Depth method must be Depth Anything, RAFT, or DEFOM")
        if source in {"raft", "defom"} and (photo.stereo_pack or "") not in {"lr", "tb"}:
            raise HTTPException(status_code=400, detail=f"{'DEFOM' if source == 'defom' else 'RAFT'} needs a side by side photo")
        depth_source_changed = source != (photo.depth_source or "")
        photo.depth_source = source
    if body.depth_interpolate is not None:
        photo.depth_interpolate = bool(body.depth_interpolate)
    if body.depth_stride is not None:
        photo.depth_stride = min(max(int(body.depth_stride), 1), 240)
    if body.output_format is not None:
        if body.output_format not in {"", "jpg", "png"}:
            raise HTTPException(status_code=400, detail="Format must be jpg or png")
        photo.output_format = body.output_format or None
    start_changed = False
    end_changed = False
    rotation_changed = False
    if body.clip_start is not None:
        start = max(float(body.clip_start), 0.0)
        if limit > 0:
            start = min(start, limit)
        start_changed = abs(start - float(photo.clip_start or 0)) > 0.001
        photo.clip_start = start
    if body.clip_end is not None:
        end = max(float(body.clip_end), 0.0)
        if limit > 0:
            end = min(end, limit)
        end_changed = abs(end - float(photo.clip_end or 0)) > 0.001
        photo.clip_end = end
    if body.video_rotation is not None:
        rotation = int(body.video_rotation) % 360
        if rotation not in {0, 90, 180, 270}:
            raise HTTPException(status_code=400, detail="Rotation must be 0, 90, 180, or 270")
        rotation_changed = rotation != int(photo.video_rotation or 0)
        photo.video_rotation = rotation
    if body.view_roll is not None:
        from app.services.projection import clamped_roll

        photo.view_roll = clamped_roll(body.view_roll)
    if body.audio_gain_db is not None:
        photo.audio_gain_db = min(max(float(body.audio_gain_db), -60.0), 10.0)
    if body.layers is not None:
        photo.layers.clear()
        session.flush()
        for index, layer in enumerate(body.layers):
            if layer.kind not in {"rect", "text"}:
                raise HTTPException(status_code=400, detail="Layer kind must be rect or text")
            photo.layers.append(
                Layer(
                    sort_order=index,
                    kind=layer.kind,
                    text=layer.text,
                    color=layer.color,
                    opacity=layer.opacity,
                    x=layer.x,
                    y=layer.y,
                    w=layer.w,
                    h=layer.h,
                    font_size=max(float(layer.font_size), 0.01),
                    font=layer.font if known_font(layer.font) else "dejavu-sans",
                    bold=bool(layer.bold),
                    italic=bool(layer.italic),
                    align=layer.align if layer.align in {"left", "center", "right"} else "left",
                    radius=min(max(float(layer.radius), 0.0), 0.5),
                    rotation=min(max(float(layer.rotation), 0.0), 360.0),
                    depth=min(max(layer.depth, 0.0), 1.0),
                    blend=layer.blend,
                    sliced=bool(layer.sliced),
                    enabled=layer.enabled,
                )
            )
    if body.playlist_ids is not None:
        _assign_playlists(session, photo, body.playlist_ids)
    refresh_hash(photo)
    from app.services.stereo import eye_box

    pair_still_wide = photo.depth_status == "done" and eye_box(
        int(photo.image_width or 0),
        int(photo.image_height or 0),
        photo.stereo_pack or "",
        photo.stereo_eye or "",
    ) is not None
    if stereo_changed and photo.media_type == "video":
        _stop_video_renders(session, photo)
        _reset_video(photo)
    if stereo_changed and photo.media_type != "quilt":
        clear_derived(photo)
    if photo.media_type != "quilt" and (
        depth_source_changed or stereo_changed or pair_still_wide or _raft_aim_changed(photo, aim_before)
    ):
        _queue_depth(session, photo)
    if photo.media_type != "quilt" and photo.portrait_path and Path(photo.portrait_path).is_file():
        from app.services.quilt import load_rgb, write_thumbnail

        destination = Path(photo.thumb_path) if photo.thumb_path else Path(photo.portrait_path).with_name("thumb.jpg")
        write_thumbnail(load_rgb(photo.portrait_path), photo, destination)
        photo.thumb_path = str(destination)
    photo.saved_at = utcnow()
    # A new start or rotation needs a new first frame. Focus, depth, and the
    # end time stay as saved. The video file is built by the render request.
    if photo.media_type == "video" and (start_changed or rotation_changed):
        _stop_video_renders(session, photo)
        _reset_video(photo)
        clear_derived(photo)
        _queue_depth(session, photo)
    elif photo.media_type == "video" and end_changed:
        session.commit()
    return photo_out(session, photo)


class AudioIn(BaseModel):
    audio_gain_db: float


@router.post("/{photo_id}/audio")
def apply_photo_audio(
    photo_id: int,
    body: AudioIn,
    session: Session = Depends(require_auth),
    settings: Settings = Depends(get_settings),
):
    """Write the volume onto the saved video without rendering the picture again."""

    from app.services.video import VideoError, apply_audio_gain

    photo = _photo(session, photo_id)
    if photo.media_type != "video":
        raise HTTPException(status_code=400, detail="Audio applies to a video")
    rendering = session.scalar(
        select(Job.id).where(
            Job.photo_id == photo.id,
            Job.kind == "video",
            Job.status.in_(("queued", "running")),
        )
    )
    if rendering is not None:
        raise HTTPException(status_code=409, detail="Wait until the video finishes rendering")
    quilt = Path(photo.quilt_path or "")
    source = Path(photo.source_path or "")
    if not quilt.is_file():
        raise HTTPException(status_code=409, detail="Save the video before changing its audio")
    photo.audio_gain_db = min(max(float(body.audio_gain_db), -60.0), 10.0)
    try:
        apply_audio_gain(
            settings,
            quilt,
            source,
            float(photo.clip_start or 0),
            float(photo.clip_end or 0),
            photo.audio_gain_db,
        )
    except VideoError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    refresh_hash(photo)
    return photo_out(session, photo)


@router.post("/{photo_id}/render")
def render_photo(photo_id: int, session: Session = Depends(require_auth)) -> dict:
    photo = _photo(session, photo_id)
    if photo.media_type == "video":
        if photo.depth_status == "failed":
            raise HTTPException(status_code=409, detail="Depth failed")
        _stop_video_renders(session, photo)
        _reset_video(photo)
        photo.video_status = "rendering"
        job = enqueue(session, "video", photo_id=photo.id, message="Queued")
        return {"job_id": job.id}
    if photo.media_type != "quilt" and photo.depth_status != "done":
        from app.models import Job

        active = session.scalar(
            select(Job.id).where(Job.photo_id == photo.id, Job.kind == "depth", Job.status.in_(("queued", "running")))
        )
        if active is not None:
            return {"job_id": int(active)}
        raise HTTPException(status_code=409, detail="Depth is still running")
    job = enqueue(session, "quilt", photo_id=photo.id, message="Queued")
    return {"job_id": job.id}


@router.post("/{photo_id}/retry")
def retry_depth(photo_id: int, session: Session = Depends(require_auth)) -> dict:
    photo = _photo(session, photo_id)
    if photo.media_type == "quilt":
        raise HTTPException(status_code=400, detail="A quilt upload has no depth job")
    active = session.scalar(
        select(Job).where(Job.photo_id == photo.id, Job.kind == "depth", Job.status.in_(("queued", "running")))
    )
    if active is not None:
        return {"job_id": active.id}
    photo.depth_status = "queued"
    job = enqueue(session, "depth", photo_id=photo.id, message="Queued")
    return {"job_id": job.id}


@router.post("/{photo_id}/sync")
def sync_photo(photo_id: int, body: SyncBody, session: Session = Depends(require_auth)) -> dict:
    photo = _photo(session, photo_id)
    if not photo.quilt_path:
        raise HTTPException(status_code=409, detail="Save the photo before sending it")
    job = enqueue(session, "sync", photo_id=photo.id, device_id=body.device_id, force=True, message="Queued")
    return {"job_id": job.id}


@router.post("/{photo_id}/push")
def push_photo(photo_id: int, session: Session = Depends(require_auth)) -> dict:
    from app.services.publish import queue_photo_updates

    photo = _photo(session, photo_id)
    if not photo.quilt_path:
        raise HTTPException(status_code=409, detail="Save the photo before sending it")
    jobs = queue_photo_updates(session, photo)
    return {"job_ids": [job.id for job in jobs]}


@router.post("/{photo_id}/display")
def display_photo(photo_id: int, body: SyncBody, session: Session = Depends(require_auth)) -> dict:
    photo = _photo(session, photo_id)
    frame = body.as_photo and photo.media_type == "video"
    if frame:
        portrait = Path(photo.portrait_path or "")
        depth = Path(photo.depth_path or "")
        if photo.depth_status != "done" or not portrait.is_file() or not depth.is_file():
            raise HTTPException(status_code=409, detail="Wait for the frame before sending it")
    elif not photo.quilt_path:
        raise HTTPException(status_code=409, detail="Save the photo before sending it")
    job = enqueue(
        session,
        "display",
        photo_id=photo.id,
        device_id=body.device_id,
        force=body.sync_display,
        skip_deck=not body.sync_display,
        as_photo=frame,
        message="Queued",
    )
    return {"job_id": job.id}


@router.get("/{photo_id}/tile")
def quilt_tile(photo_id: int, session: Session = Depends(require_auth)):
    """One middle tile of an uploaded quilt, for the editor preview."""

    from PIL import Image

    from app.services.decks import center_tile, grid_from_sidecar, guess_quilt_layout

    photo = _photo(session, photo_id)
    path = Path(photo.quilt_path or photo.source_path or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Quilt is not ready")
    image = Image.open(path)
    columns, rows = None, None
    if photo.sidecar_path and Path(photo.sidecar_path).is_file():
        found = grid_from_sidecar(Path(photo.sidecar_path).read_text(encoding="utf-8"))
        if found is not None:
            columns, rows = found
    if columns is None or rows is None:
        columns, rows, _aspect = guess_quilt_layout(path.name, image.width, image.height)
    left, top, tile_w, tile_h = center_tile(image.width, image.height, columns, rows)
    tile = image.crop((left, top, left + tile_w, top + tile_h)).convert("RGB")
    buffer = io.BytesIO()
    tile.save(buffer, format="JPEG", quality=85)
    return Response(buffer.getvalue(), media_type="image/jpeg")


@router.get("/{photo_id}/portrait")
def portrait(photo_id: int, session: Session = Depends(require_auth)):
    photo = _photo(session, photo_id)
    return _file(photo.portrait_path or photo.source_path)


@router.get("/{photo_id}/depth")
def depth(photo_id: int, session: Session = Depends(require_auth)):
    photo = _photo(session, photo_id)
    return _file(photo.depth_path)


@router.get("/{photo_id}/height")
def download_height(photo_id: int, session: Session = Depends(require_auth)):
    """The height map framed like the editor canvas. A video uses the first frame."""

    import numpy as np
    from PIL import Image

    from app.services.decks import preset_layout
    from app.services.framing import canvas_depth
    from app.services.stereo import crop_eye

    photo = _photo(session, photo_id)
    if photo.media_type != "video" and photo.stereo_pack not in {"lr", "tb"}:
        raise HTTPException(status_code=400, detail="A height map download is for a side by side photo")
    path = Path(photo.depth_path or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Height map is not ready")
    image = Image.open(path).convert("L")
    cropped = crop_eye(np.asarray(image), photo.stereo_pack or "", photo.stereo_eye or "")
    layout = preset_layout("4k")
    framed = canvas_depth(
        cropped,
        photo.fit_mode or "cover",
        float(photo.pan_x or 0),
        float(photo.pan_y or 0),
        float(photo.zoom or 1),
        float(photo.view_roll or 0),
        int(layout["tile_width"]),
        int(layout["tile_height"]),
    )
    buffer = io.BytesIO()
    Image.fromarray(framed, mode="L").save(buffer, format="PNG")
    name = (photo.title or f"photo-{photo.id}").replace(" ", "-").replace('"', "").replace("/", "-")
    return Response(
        buffer.getvalue(),
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{name}-height.png"'},
    )


@router.get("/{photo_id}/thumb")
def thumb(photo_id: int, session: Session = Depends(require_auth)):
    photo = _photo(session, photo_id)
    return _file(photo.thumb_path or photo.portrait_path)


@router.get("/{photo_id}/quilt")
def download_quilt(photo_id: int, session: Session = Depends(require_auth)):
    from app.services.decks import is_generic_sidecar

    photo = _photo(session, photo_id)
    path = Path(photo.quilt_path or "")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Quilt is not ready")
    name = (photo.title or f"photo-{photo.id}").replace(" ", "-").replace('"', "")
    if photo.media_type == "video" or path.suffix.lower() == ".mp4":
        return FileResponse(path, media_type="video/mp4", filename=f"{name}.mp4")
    side = Path(photo.sidecar_path) if photo.sidecar_path else None
    custom = side is not None and side.is_file() and not is_generic_sidecar(side.read_text(encoding="utf-8"))
    if not custom:
        return FileResponse(path, filename=f"{name}{path.suffix or '.jpg'}")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(path, path.name)
        archive.write(side, path.name + ".json")
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}-quilt.zip"'},
    )


@router.delete("/{photo_id}")
def delete_photo(photo_id: int, session: Session = Depends(require_auth), settings: Settings = Depends(get_settings)) -> dict:
    photo = _photo(session, photo_id)
    session.execute(delete(PlaylistItem).where(PlaylistItem.photo_id == photo.id))
    session.execute(update(Device).where(Device.solo_photo_id == photo.id).values(solo_photo_id=None))
    folder = settings.library_dir / str(photo.id)
    session.delete(photo)
    session.flush()
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    return {"ok": True}


def _assign_playlists(session: Session, photo: Photo, playlist_ids: list[int]) -> None:
    from app.models import Playlist, PlaylistItem

    wanted = set(playlist_ids)
    current = list(session.scalars(select(PlaylistItem).where(PlaylistItem.photo_id == photo.id)))
    for item in current:
        if item.playlist_id not in wanted:
            session.delete(item)
    session.flush()
    have = {item.playlist_id for item in current if item.playlist_id in wanted}
    for playlist_id in wanted:
        if playlist_id in have:
            continue
        playlist = session.get(Playlist, playlist_id)
        if playlist is None:
            continue
        positions = [item.position for item in playlist.items]
        session.add(PlaylistItem(playlist_id=playlist_id, photo_id=photo.id, position=(max(positions) + 1 if positions else 0)))
    session.flush()


def _remember_duration(settings: Settings, photo: Photo) -> float:
    """The source length. A video missing it is measured once and kept."""

    stored = float(photo.source_duration or 0)
    if stored > 0 or photo.media_type != "video":
        return stored
    path = Path(photo.source_path or "")
    if not path.is_file():
        return 0.0
    from app.services.video import VideoError, probe_duration

    try:
        found = probe_duration(settings, path)
    except VideoError:
        return 0.0
    photo.source_duration = found
    return found


def _frame_aim(photo: Photo) -> tuple:
    from app.services.projection import clamped_roll

    return (
        photo.fit_mode,
        round(float(photo.pan_x), 4),
        round(float(photo.pan_y), 4),
        round(float(photo.zoom), 4),
        round(clamped_roll(getattr(photo, "view_roll", 0) or 0), 2),
    )


def _raft_aim_changed(photo: Photo, before: tuple) -> bool:
    """A VR180 RAFT or DEFOM map only covers the frame, so a new aim needs a new match."""

    from app.services.projection import vr180_square

    if _frame_aim(photo) == before:
        return False
    if (photo.depth_source or "") not in {"raft", "defom"} or photo.stereo_pack not in {"lr", "tb"}:
        return False
    return vr180_square(int(photo.image_height or 0), int(photo.image_width or 0))


def _queue_depth(session: Session, photo: Photo) -> None:
    active = session.scalar(
        select(Job).where(Job.photo_id == photo.id, Job.kind == "depth", Job.status.in_(("queued", "running")))
    )
    photo.depth_status = "queued"
    if active is not None and active.status == "queued":
        return
    enqueue(session, "depth", photo_id=photo.id, message="Queued")


def _span(value: float) -> float:
    return min(max(float(value), -1.0), 1.0)


def _stop_video_renders(session: Session, photo: Photo) -> None:
    """Cancel a queued or running render and wait until it has stopped writing."""

    from app.services.jobs import cancel_job

    active = list(
        session.scalars(
            select(Job).where(
                Job.photo_id == photo.id,
                Job.kind == "video",
                Job.status.in_(("queued", "running")),
            )
        ).all()
    )
    for job in active:
        cancel_job(session, job)
    # Commit the caller's edits first. Rolling back here would drop the focus,
    # depth, and end time that were just written on this session.
    session.commit()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        session.expire_all()
        running = session.scalar(
            select(Job.id).where(Job.photo_id == photo.id, Job.kind == "video", Job.status == "running")
        )
        session.commit()
        if running is None:
            return
        time.sleep(0.2)


def _reset_video(photo: Photo) -> None:
    """Start a new render from the first frame. The last finished video stays until it is replaced."""

    from app.services.video import clear_parts, release_decoder

    release_decoder(photo.id)
    photo.video_frame = 0
    photo.video_status = "pending"
    source = Path(photo.source_path) if photo.source_path else None
    if source is not None:
        clear_parts(source.parent)


def _photo(session: Session, photo_id: int) -> Photo:
    photo = session.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    return photo


def _file(path: str):
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path)


async def _read_limited(upload: UploadFile, limit: int) -> bytes:
    chunks = []
    total = 0
    while True:
        block = await upload.read(1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > limit:
            raise HTTPException(status_code=413, detail=f"Upload is larger than {limit} bytes")
        chunks.append(block)
    return b"".join(chunks)
