"""JSON shapes returned to the client."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Activity, DepthRegion, Device, Job, Layer, Photo, Playlist, PlaylistItem
from app.services.lenticular import calibration_serial
from app.services.library_store import ensure_quilt_thumbnail, parse_tags
from app.services.publish import transfer_progress


def stamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def device_out(session: Session, device: Device) -> dict:
    playlist_name = None
    if device.last_playlist_id:
        playlist = session.get(Playlist, device.last_playlist_id)
        playlist_name = playlist.name if playlist else None
    solo_title = None
    if device.solo_photo_id and not device.last_playlist_id:
        photo = session.get(Photo, device.solo_photo_id)
        solo_title = photo.title if photo else None
    diagnostics = json.loads(device.diagnostics_json) if device.diagnostics_json else None
    return {
        "id": device.id,
        "serial": device.serial,
        "ip": device.ip,
        "label": device.label or device.serial or device.ip,
        "manual": device.manual,
        "online": device.online,
        "first_seen": stamp(device.first_seen),
        "last_seen": stamp(device.last_seen),
        "last_offline_at": stamp(device.last_offline_at),
        "last_playlist_id": device.last_playlist_id,
        "orientation": device.orientation or "normal",
        "last_playlist_name": playlist_name,
        "solo_photo_title": solo_title,
        "last_diagnostics_at": stamp(device.last_diagnostics_at),
        "diagnostics": diagnostics,
        "calibration_serial": calibration_serial(device.calibration_json),
    }


def layer_out(layer: Layer) -> dict:
    return {
        "id": layer.id,
        "kind": layer.kind,
        "text": layer.text,
        "color": layer.color,
        "opacity": layer.opacity,
        "x": layer.x,
        "y": layer.y,
        "w": layer.w,
        "h": layer.h,
        "font_size": layer.font_size,
        "font": layer.font,
        "bold": layer.bold,
        "italic": layer.italic,
        "align": layer.align,
        "valign": getattr(layer, "valign", None) or "top",
        "radius": layer.radius,
        "rotation": layer.rotation,
        "asset": getattr(layer, "asset", None) or "",
        "fit": getattr(layer, "fit", None) or "",
        "image_url": (
            f"/api/photos/{layer.photo_id}/layer-images/{layer.asset}"
            if layer.kind == "image" and getattr(layer, "asset", None) and layer.photo_id
            else ""
        ),
        "depth": layer.depth,
        "thickness": float(getattr(layer, "thickness", 0) or 0),
        "blend": layer.blend,
        "sliced": layer.sliced,
        "enabled": layer.enabled,
        "sort_order": layer.sort_order,
    }


def photo_out(session: Session, photo: Photo, duplicate_of: int | None = None) -> dict:
    ensure_quilt_thumbnail(photo)
    position = None
    if photo.depth_status == "queued":
        job = session.scalar(
            select(Job)
            .where(Job.photo_id == photo.id, Job.kind == "depth", Job.status.in_(("queued", "running")))
            .order_by(Job.id.desc())
        )
        if job is not None and job.status == "queued":
            from app.services.jobs import RENDER_KINDS

            ahead = session.scalar(
                select(func.count())
                .select_from(Job)
                .where(Job.status == "queued", Job.kind.in_(RENDER_KINDS), Job.id <= job.id)
            )
            position = int(ahead or 1)
        elif job is not None:
            position = 0
    return {
        "id": photo.id,
        "title": photo.title,
        "description": photo.description,
        "tags": parse_tags(photo.tags),
        "media_type": photo.media_type,
        "source_sha256": photo.source_sha256,
        "settings_hash": photo.settings_hash,
        "unique_on_device": photo.unique_on_device,
        "device_basename": photo.device_basename,
        "fit_mode": photo.fit_mode,
        "pan_x": photo.pan_x,
        "pan_y": photo.pan_y,
        "zoom": photo.zoom,
        "focus": photo.focus,
        "auto_focus": bool(getattr(photo, "auto_focus", False)),
        "brightness": photo.brightness,
        "contrast": photo.contrast,
        "saturation": photo.saturation,
        "warmth": photo.warmth,
        "tint": photo.tint,
        "hue": photo.hue,
        "depth_scale": photo.depth_scale,
        "depth_ease": float(getattr(photo, "depth_ease", 0) or 0),
        "depth_edge": photo.depth_edge or "",
        "stereo_pack": photo.stereo_pack or "",
        "stereo_eye": photo.stereo_eye or "",
        "depth_source": photo.depth_source or "",
        "depth_model": getattr(photo, "depth_model", "") or "",
        "depth_interpolate": bool(photo.depth_interpolate) if photo.depth_interpolate is not None else False,
        "depth_stride": int(photo.depth_stride or 12),
        "suggested_depth_scale": photo.suggested_depth_scale,
        "output_format": photo.output_format,
        "image_width": photo.image_width,
        "image_height": photo.image_height,
        "depth_status": photo.depth_status,
        "clip_start": photo.clip_start,
        "clip_end": photo.clip_end,
        "source_duration": photo.source_duration,
        "video_rotation": photo.video_rotation,
        "view_roll": photo.view_roll,
        "keyframes_enabled": bool(getattr(photo, "keyframes_enabled", False)),
        "keyframe_interval": float(getattr(photo, "keyframe_interval", 1) or 1),
        "keyframes": [_keyframe_out(row) for row in getattr(photo, "keyframes", []) or []],
        "audio_gain_db": photo.audio_gain_db,
        "video_frame": photo.video_frame,
        "video_status": photo.video_status,
        "saved_at": stamp(photo.saved_at),
        "rendered_at": stamp(photo.rendered_at),
        "has_quilt": bool(photo.quilt_path),
        "queue_position": position,
        "created_at": stamp(photo.created_at),
        "updated_at": stamp(photo.updated_at),
        "layers": [layer_out(layer) for layer in photo.layers],
        "depth_regions": [depth_region_out(region) for region in getattr(photo, "depth_regions", []) or []],
        "playlist_ids": list(
            session.scalars(select(PlaylistItem.playlist_id).where(PlaylistItem.photo_id == photo.id))
        ),
        "duplicate_of": duplicate_of,
        "portrait_url": _media_url(photo.id, "portrait", photo.portrait_path),
        "depth_url": _media_url(photo.id, "depth", photo.depth_path),
        "thumb_url": _media_url(photo.id, "thumb", photo.thumb_path),
    }


def _keyframe_out(row) -> dict:
    try:
        framing = json.loads(row.framing_json or "{}")
    except json.JSONDecodeError:
        framing = {}
    try:
        layers = json.loads(row.layers_json or "{}")
    except json.JSONDecodeError:
        layers = {}
    if not isinstance(framing, dict):
        framing = {}
    if not isinstance(layers, dict):
        layers = {}
    return {"time": float(row.time), "framing": framing, "layers": layers, "regions": _load_regions(row)}


def depth_region_out(region: DepthRegion) -> dict:
    return {
        "id": region.id,
        "x": region.x,
        "y": region.y,
        "w": region.w,
        "h": region.h,
        "focus": region.focus,
        "depth_scale": region.depth_scale,
        "depth_ease": float(getattr(region, "depth_ease", 0) or 0),
        "own_depth": bool(getattr(region, "own_depth", False)),
        "local_depth": bool(getattr(region, "local_depth", False)),
        "sort_order": region.sort_order,
    }


def _load_regions(row) -> dict:
    try:
        loaded = json.loads(getattr(row, "regions_json", None) or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {str(key): value for key, value in loaded.items() if isinstance(value, dict)}


def playlist_out(session: Session, playlist: Playlist, with_items: bool = False) -> dict:
    body = {
        "id": playlist.id,
        "name": playlist.name,
        "duration_ms": playlist.duration_ms,
        "transition": playlist.transition,
        "transition_duration_ms": playlist.transition_duration_ms,
        "count": len(playlist.items),
        "created_at": stamp(playlist.created_at),
        "covers": [_cover(item) for item in playlist.items],
    }
    if with_items:
        body["items"] = [item_out(session, item) for item in playlist.items]
    return body


def _cover(item: PlaylistItem) -> dict:
    photo = item.photo
    if photo is not None:
        ensure_quilt_thumbnail(photo)
    thumb = _media_url(photo.id, "thumb", photo.thumb_path) if photo is not None else None
    return {"title": photo.title if photo is not None else "Photo", "thumb_url": thumb}


def _media_url(photo_id: int, kind: str, path: str | None) -> str | None:
    if not path:
        return None
    try:
        token = Path(path).stat().st_mtime_ns
    except OSError:
        token = 0
    return f"/api/photos/{photo_id}/{kind}?v={token}"


def item_out(session: Session, item: PlaylistItem) -> dict:
    photo = session.get(Photo, item.photo_id)
    return {
        "id": item.id,
        "photo_id": item.photo_id,
        "position": item.position,
        "duration_ms": item.duration_ms,
        "transition": item.transition,
        "transition_duration_ms": item.transition_duration_ms,
        "photo": photo_out(session, photo) if photo else None,
    }


def job_out(session: Session, job: Job) -> dict:
    photo = session.get(Photo, job.photo_id) if job.photo_id else None
    playlist = session.get(Playlist, job.playlist_id) if job.playlist_id else None
    device = session.get(Device, job.device_id) if job.device_id else None
    progress = transfer_progress(job.id)
    return {
        "id": job.id,
        "kind": job.kind,
        "status": job.status,
        "photo_id": job.photo_id,
        "playlist_id": job.playlist_id,
        "device_id": job.device_id,
        "photo_title": photo.title if photo is not None else "",
        "playlist_name": playlist.name if playlist is not None else "",
        "device_label": (device.label or "") if device is not None else "",
        "message": job.message,
        "error": job.error,
        "sent_bytes": progress[0] if progress else None,
        "total_bytes": progress[1] if progress else None,
        "created_at": stamp(job.created_at),
        "started_at": stamp(job.started_at),
        "finished_at": stamp(job.finished_at),
    }


def activity_out(row: Activity) -> dict:
    try:
        payload = json.loads(row.payload)
    except json.JSONDecodeError:
        payload = {"raw": row.payload}
    return {"id": row.id, "kind": row.kind, "created_at": stamp(row.created_at), "payload": payload}


_SEND_GAP = timedelta(seconds=90)
_FEED_LIMIT = 8


def activity_feed(rows: list[Activity]) -> list[dict]:
    """Collapse a burst of file downloads into one event, and keep the newest few."""

    events: list[dict] = []
    index = 0
    while index < len(rows) and len(events) < _FEED_LIMIT:
        row = rows[index]
        if row.kind != "getm":
            events.append(_brief(row))
            index += 1
            continue
        group = [row]
        index += 1
        while index < len(rows) and rows[index].kind == "getm":
            if _moment(group[-1]) - _moment(rows[index]) > _SEND_GAP:
                break
            group.append(rows[index])
            index += 1
        events.append(_send(group))
    return events


def _brief(row: Activity) -> dict:
    body = activity_out(row)
    payload = body["payload"] if isinstance(body["payload"], dict) else {}
    if row.kind == "playback":
        kept = {"command": payload.get("command"), "ok": payload.get("ok")}
    elif row.kind == "error":
        kept = {"error": payload.get("error")}
    elif row.kind == "discovery":
        kept = {"ip": payload.get("ip")}
    elif row.kind in {"reboot", "info"}:
        kept = {"ok": payload.get("ok", True)}
    else:
        kept = {}
    body["payload"] = kept
    return body


def _send(group: list[Activity]) -> dict:
    names: list[str] = []
    failed: list[str] = []
    for row in reversed(group):
        body = activity_out(row)["payload"]
        name = body.get("name") if isinstance(body, dict) else None
        label = name if isinstance(name, str) and name else "a file"
        names.append(label)
        if isinstance(body, dict) and body.get("ok") is False:
            failed.append(label)
    newest = group[0]
    return {
        "id": newest.id,
        "kind": "send",
        "created_at": stamp(newest.created_at),
        "payload": {"names": names, "failed": failed},
    }


def _moment(row: Activity) -> datetime:
    value = row.created_at or datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
