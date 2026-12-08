"""Playlist import and export. A playlist file is JSON. Photos are included only in a zip."""

import io
import json
import zipfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Layer, Photo, Playlist, PlaylistItem
from app.services.hashing import settings_hash, sha256_file
from app.services.library_store import copy_file, photo_dir, tags_text


def _grade_value(raw: dict, name: str, limit: float = 1) -> float:
    value = raw.get(name)
    if value is None:
        return 0.0
    return min(max(float(value), -limit), limit)


def _depth_stride(session: Session, raw: dict) -> int:
    """A saved skip stays. A file without one uses half the current frame rate."""

    value = raw.get("depth_stride")
    if value is None:
        from app.services.settings_store import get_value
        from app.services.video import default_depth_stride

        return default_depth_stride(int(get_value(session, "video_fps")))
    return min(max(int(value), 1), 240)


def _depth_edge(raw: dict) -> str:
    value = raw.get("depth_edge") or ""
    if value not in {"", "black", "background"}:
        return ""
    return value


def _stereo_field(raw: dict, name: str, allowed: set[str]) -> str:
    value = raw.get(name) or ""
    if value not in allowed:
        return ""
    return value


def _view_roll(raw: dict) -> float:
    from app.services.projection import clamped_roll

    try:
        return clamped_roll(float(raw.get("view_roll") or 0))
    except (TypeError, ValueError):
        return 0.0


def export_playlist(session: Session, playlist: Playlist, include_photos: bool) -> bytes:
    items = []
    packed: list[tuple[Photo, dict]] = []
    for item in playlist.items:
        photo = session.get(Photo, item.photo_id)
        if photo is None:
            continue
        entry = {
            "source_sha256": photo.source_sha256,
            "settings_hash": photo.settings_hash,
            "title": photo.title,
            "description": photo.description,
            "tags": photo.tags,
            "position": item.position,
            "duration_ms": item.duration_ms,
            "transition": item.transition,
            "transition_duration_ms": item.transition_duration_ms,
            "fit_mode": photo.fit_mode,
            "pan_x": photo.pan_x,
            "pan_y": photo.pan_y,
            "zoom": photo.zoom,
            "focus": photo.focus,
            "brightness": photo.brightness,
            "contrast": photo.contrast,
            "saturation": photo.saturation,
            "warmth": photo.warmth,
            "tint": photo.tint,
            "hue": photo.hue,
            "depth_scale": photo.depth_scale,
            "depth_edge": photo.depth_edge or "",
            "stereo_pack": photo.stereo_pack or "",
            "stereo_eye": photo.stereo_eye or "",
            "depth_source": photo.depth_source or "",
            "depth_interpolate": bool(photo.depth_interpolate) if photo.depth_interpolate is not None else True,
            "depth_stride": int(photo.depth_stride or 12),
            "unique_on_device": photo.unique_on_device,
            "output_format": photo.output_format,
            "media_type": photo.media_type,
            "audio_gain_db": photo.audio_gain_db,
            "view_roll": photo.view_roll,
            "layers": [_layer_dict(layer) for layer in photo.layers],
        }
        items.append(entry)
        if include_photos:
            packed.append((photo, entry))
    document = {
        "name": playlist.name,
        "duration_ms": playlist.duration_ms,
        "transition": playlist.transition,
        "transition_duration_ms": playlist.transition_duration_ms,
        "items": items,
    }
    encoded = json.dumps(document, indent=2).encode()
    if not include_photos:
        return encoded
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        _add(archive, "playlist.json", encoded)
        for photo, entry in packed:
            folder = photo.source_sha256 or f"photo-{photo.id}"
            _add(archive, f"photos/{folder}/meta.json", json.dumps(entry, indent=2).encode())
            _add_path(archive, f"photos/{folder}/source{Path(photo.source_path).suffix}", photo.source_path)
            _add_path(archive, f"photos/{folder}/depth.png", photo.depth_path)
            _add_path(archive, f"photos/{folder}/portrait.jpg", photo.portrait_path)
            if photo.quilt_path:
                suffix = Path(photo.quilt_path).suffix
                _add_path(archive, f"photos/{folder}/quilt{suffix}", photo.quilt_path)
                _add_path(archive, f"photos/{folder}/quilt{suffix}.json", photo.sidecar_path)
    return buffer.getvalue()


def import_playlist(session: Session, settings: Settings, payload: bytes) -> dict:
    if payload[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            if "playlist.json" not in archive.namelist():
                raise ValueError("playlist.json is missing")
            document = json.loads(archive.read("playlist.json"))
            return _import_document(session, settings, document, archive)
    try:
        document = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError("A playlist file is a zip or JSON") from exc
    if not isinstance(document, dict):
        raise ValueError("A playlist file is a zip or JSON")
    return _import_document(session, settings, document, None)


def _import_document(
    session: Session,
    settings: Settings,
    document: dict,
    archive: zipfile.ZipFile | None,
) -> dict:
    playlist = Playlist(
        name=str(document.get("name") or "Playlist"),
        duration_ms=int(document.get("duration_ms") or 10000),
        transition=str(document.get("transition") or "HardCut"),
        transition_duration_ms=int(document.get("transition_duration_ms") or 0),
    )
    session.add(playlist)
    session.flush()
    linked = 0
    created = 0
    missing = []
    for raw in document.get("items") or []:
        photo, made = _match_or_create(session, settings, archive, raw)
        if photo is None:
            missing.append(raw.get("title") or raw.get("source_sha256") or "photo")
            continue
        session.add(
            PlaylistItem(
                playlist_id=playlist.id,
                photo_id=photo.id,
                position=int(raw.get("position") or linked + created),
                duration_ms=raw.get("duration_ms"),
                transition=raw.get("transition"),
                transition_duration_ms=raw.get("transition_duration_ms"),
            )
        )
        if made:
            created += 1
        else:
            linked += 1
    session.flush()
    return {"playlist_id": playlist.id, "linked": linked, "created": created, "missing": missing}


def _match_or_create(
    session: Session,
    settings: Settings,
    archive: zipfile.ZipFile | None,
    raw: dict,
) -> tuple[Photo | None, bool]:
    source_hash = str(raw.get("source_sha256") or "")
    wanted = str(raw.get("settings_hash") or "")
    if source_hash:
        matches = list(session.scalars(select(Photo).where(Photo.source_sha256 == source_hash)))
        if archive is None:
            for photo in matches:
                if not wanted or photo.settings_hash == wanted:
                    return photo, False
            return (matches[0], False) if matches else (None, False)
        for photo in matches:
            if photo.settings_hash == wanted:
                return photo, False
        folder = f"photos/{source_hash}/"
        source_name = _first(archive, folder, "source")
        if source_name is None and matches:
            photo = _clone_photo(session, settings, matches[0], raw)
            return photo, True
        if source_name is not None:
            photo = _photo_from_zip(session, settings, archive, raw, source_name, source_hash)
            if wanted and photo.settings_hash != wanted:
                photo.settings_hash = settings_hash(photo, list(photo.layers))
            return photo, True
        if matches:
            return _clone_photo(session, settings, matches[0], raw), True
        return None, False
    return None, False


def _clone_photo(session: Session, settings: Settings, existing: Photo, raw: dict) -> Photo:
    photo = Photo(
        title=str(raw.get("title") or existing.title),
        description=str(raw.get("description") or ""),
        tags=str(raw.get("tags") or ""),
        media_type=existing.media_type,
        source_sha256=existing.source_sha256,
        fit_mode=str(raw.get("fit_mode") or existing.fit_mode),
        pan_x=float(raw.get("pan_x") or 0),
        pan_y=float(raw.get("pan_y") or 0),
        zoom=float(raw.get("zoom") or 1),
        focus=float(raw.get("focus") if raw.get("focus") is not None else existing.focus),
        brightness=_grade_value(raw, "brightness"),
        contrast=_grade_value(raw, "contrast"),
        saturation=_grade_value(raw, "saturation"),
        warmth=_grade_value(raw, "warmth"),
        tint=_grade_value(raw, "tint"),
        hue=_grade_value(raw, "hue", 180),
        depth_scale=float(raw.get("depth_scale") if raw.get("depth_scale") is not None else existing.depth_scale),
        depth_edge=_depth_edge(raw),
        stereo_pack=_stereo_field(raw, "stereo_pack", {"", "lr", "tb"}),
        stereo_eye=_stereo_field(raw, "stereo_eye", {"", "lr", "rl"}),
        depth_source=_stereo_field(raw, "depth_source", {"", "raft", "defom"}),
        depth_interpolate=bool(raw["depth_interpolate"]) if raw.get("depth_interpolate") is not None else True,
        depth_stride=_depth_stride(session, raw),
        view_roll=_view_roll(raw),
        unique_on_device=bool(raw.get("unique_on_device")),
        output_format=raw.get("output_format"),
        depth_status=existing.depth_status,
        image_width=existing.image_width,
        image_height=existing.image_height,
    )
    session.add(photo)
    session.flush()
    folder = photo_dir(settings, photo.id)
    for attr, name in (
        ("source_path", "source"),
        ("portrait_path", "portrait.jpg"),
        ("depth_path", "depth.png"),
        ("thumb_path", "thumb.jpg"),
    ):
        source = getattr(existing, attr)
        if source and Path(source).is_file():
            dest = folder / (Path(source).name if attr == "source_path" else name)
            copy_file(Path(source), dest)
            setattr(photo, attr, str(dest))
    _add_layers(session, photo, raw.get("layers") or [])
    photo.settings_hash = settings_hash(photo, list(photo.layers))
    return photo


def _photo_from_zip(
    session: Session,
    settings: Settings,
    archive: zipfile.ZipFile,
    raw: dict,
    source_name: str,
    source_hash: str,
) -> Photo:
    photo = Photo(
        title=str(raw.get("title") or "Photo"),
        description=str(raw.get("description") or ""),
        tags=tags_text(str(raw.get("tags") or "").split(",")),
        media_type=str(raw.get("media_type") or "photo"),
        source_sha256=source_hash,
        fit_mode=str(raw.get("fit_mode") or "cover"),
        pan_x=float(raw.get("pan_x") or 0),
        pan_y=float(raw.get("pan_y") or 0),
        zoom=float(raw.get("zoom") or 1),
        focus=float(raw.get("focus") if raw.get("focus") is not None else 0.5),
        brightness=_grade_value(raw, "brightness"),
        contrast=_grade_value(raw, "contrast"),
        saturation=_grade_value(raw, "saturation"),
        warmth=_grade_value(raw, "warmth"),
        tint=_grade_value(raw, "tint"),
        hue=_grade_value(raw, "hue", 180),
        depth_scale=float(raw.get("depth_scale") if raw.get("depth_scale") is not None else 4),
        depth_edge=_depth_edge(raw),
        stereo_pack=_stereo_field(raw, "stereo_pack", {"", "lr", "tb"}),
        stereo_eye=_stereo_field(raw, "stereo_eye", {"", "lr", "rl"}),
        depth_source=_stereo_field(raw, "depth_source", {"", "raft", "defom"}),
        depth_interpolate=bool(raw["depth_interpolate"]) if raw.get("depth_interpolate") is not None else True,
        depth_stride=_depth_stride(session, raw),
        view_roll=_view_roll(raw),
        unique_on_device=bool(raw.get("unique_on_device")),
        output_format=raw.get("output_format"),
        depth_status="done" if raw.get("media_type") == "quilt" else "queued",
        audio_gain_db=min(max(float(raw.get("audio_gain_db") if raw.get("audio_gain_db") is not None else -25), -60.0), 10.0),
    )
    session.add(photo)
    session.flush()
    folder = photo_dir(settings, photo.id)
    source_path = folder / Path(source_name).name
    source_path.write_bytes(archive.read(source_name))
    photo.source_path = str(source_path)
    photo.source_sha256 = sha256_file(str(source_path))
    depth_name = _first(archive, str(Path(source_name).parent) + "/", "depth")
    if depth_name:
        depth_path = folder / "depth.png"
        depth_path.write_bytes(archive.read(depth_name))
        photo.depth_path = str(depth_path)
        photo.depth_status = "done"
    portrait_name = _first(archive, str(Path(source_name).parent) + "/", "portrait")
    if portrait_name:
        portrait_path = folder / "portrait.jpg"
        portrait_path.write_bytes(archive.read(portrait_name))
        photo.portrait_path = str(portrait_path)
    quilt_name = _first(archive, str(Path(source_name).parent) + "/", "quilt.")
    if quilt_name and not quilt_name.endswith(".json"):
        quilt_path = folder / Path(quilt_name).name
        quilt_path.write_bytes(archive.read(quilt_name))
        photo.quilt_path = str(quilt_path)
        side = quilt_name + ".json"
        if side in archive.namelist():
            side_path = folder / Path(side).name
            side_path.write_bytes(archive.read(side))
            photo.sidecar_path = str(side_path)
    _add_layers(session, photo, raw.get("layers") or [])
    photo.settings_hash = settings_hash(photo, list(photo.layers))
    if photo.depth_status != "done" and photo.media_type != "quilt":
        from app.services.jobs import enqueue

        enqueue(session, "depth", photo_id=photo.id, message="Queued")
    return photo


def _add_layers(session: Session, photo: Photo, layers: list) -> None:
    for index, raw in enumerate(layers):
        session.add(
            Layer(
                photo_id=photo.id,
                sort_order=int(raw.get("order") if raw.get("order") is not None else index),
                kind=str(raw.get("kind") or "rect"),
                text=str(raw.get("text") or ""),
                color=str(raw.get("color") or "#000000"),
                opacity=float(raw.get("opacity") if raw.get("opacity") is not None else 1),
                x=float(raw.get("x") or 0),
                y=float(raw.get("y") or 0),
                w=float(raw.get("w") or 0.2),
                h=float(raw.get("h") or 0.2),
                font_size=float(raw.get("font_size") or 0.08),
                font=str(raw.get("font") or "dejavu-sans"),
                bold=bool(raw.get("bold")),
                italic=bool(raw.get("italic")),
                align=raw.get("align") if raw.get("align") in {"left", "center", "right"} else "left",
                radius=float(raw.get("radius") or 0),
                rotation=min(max(float(raw.get("rotation") or 0), 0.0), 360.0),
                depth=float(raw.get("depth") if raw.get("depth") is not None else 1),
                blend=bool(raw.get("blend")),
                sliced=bool(raw.get("sliced")),
                enabled=bool(raw.get("enabled", True)),
            )
        )
    session.flush()


def _layer_dict(layer: Layer) -> dict:
    return {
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
        "radius": layer.radius,
        "rotation": layer.rotation,
        "depth": layer.depth,
        "blend": layer.blend,
        "sliced": layer.sliced,
        "enabled": layer.enabled,
        "order": layer.sort_order,
    }


def _add(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    archive.writestr(name, data)


def _add_path(archive: zipfile.ZipFile, name: str, path: str) -> None:
    if path and Path(path).is_file():
        archive.write(path, name)


def _first(archive: zipfile.ZipFile, folder: str, prefix: str) -> str | None:
    for name in archive.namelist():
        if name.startswith(folder) and Path(name).name.startswith(prefix):
            return name
    return None
