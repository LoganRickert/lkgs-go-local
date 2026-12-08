"""Copy quilts into the publish folder and tell one Go to download them."""

import hashlib
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Activity, Device, DeviceFile, Job, Photo, Playlist, PlaylistItem
from app.services.decks import (
    DECK_NAME,
    DECK_ON_DEVICE,
    TOOLKIT_NAME,
    apply_quilt_marker,
    card,
    deck_document,
    quilt_marker,
    toolkit_document,
)
from app.services.library_store import ensure_basename
from app.services.protocol import GoClient, ProtocolError, local_address

PLAYER_RESTART_SECONDS = 15.0
FETCHES: dict[str, int] = {}


def note_fetch(name: str) -> None:
    FETCHES[name] = FETCHES.get(name, 0) + 1


def clear_fetch(name: str) -> None:
    FETCHES.pop(name, None)


def wait_for_fetch(name: str, timeout: float, session: Session | None = None, job: Job | None = None) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if session is not None and job is not None:
            _stop_if_cancelled(session, job)
        if FETCHES.get(name, 0) > 0:
            return True
        time.sleep(0.1)
    return False


def _stop_if_cancelled(session: Session, job: Job) -> None:
    from sqlalchemy import text

    from app.services.jobs import JobCancelled

    status = session.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job.id}).scalar()
    if status == "cancelled":
        raise JobCancelled()


def _pause(session: Session, job: Job, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        _stop_if_cancelled(session, job)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.25, remaining))


def queue_photo_updates(session: Session, photo: Photo) -> list[Job]:
    """Queue a send for each Go showing this photo, or playing a playlist that includes it."""

    from app.services.jobs import enqueue

    jobs: list[Job] = []
    seen: set[int] = set()
    for device in session.scalars(select(Device)):
        if device.id in seen:
            continue
        if device.last_playlist_id:
            member = session.scalar(
                select(PlaylistItem.id).where(
                    PlaylistItem.playlist_id == device.last_playlist_id,
                    PlaylistItem.photo_id == photo.id,
                )
            )
            if member is not None:
                jobs.append(
                    enqueue(
                        session,
                        "publish",
                        playlist_id=device.last_playlist_id,
                        device_id=device.id,
                        force=False,
                        skip_deck=True,
                        message="Queued",
                    )
                )
                seen.add(device.id)
                continue
        if device.solo_photo_id == photo.id:
            # force stays false so an unchanged filename skips the deck and the playlist pin.
            jobs.append(
                enqueue(
                    session,
                    "display",
                    photo_id=photo.id,
                    device_id=device.id,
                    force=False,
                    skip_deck=True,
                    message="Queued",
                )
            )
            seen.add(device.id)
    return jobs


def publish_playlist(session: Session, settings: Settings, job: Job) -> None:
    device = session.get(Device, job.device_id)
    playlist = session.get(Playlist, job.playlist_id)
    if device is None or playlist is None:
        raise RuntimeError("device or playlist is missing")
    items = list(
        session.scalars(
            select(PlaylistItem).where(PlaylistItem.playlist_id == playlist.id).order_by(PlaylistItem.position)
        )
    )
    cards = []
    shuffle_keys: list[str] = []
    uploads: list[tuple[str, DeviceFile, str, int | None]] = []
    keep: set[str] = set()
    photo_number = 0
    video_number = 0
    video_bytes = 0
    from app.services.settings_store import get_value

    limit = int(get_value(session, "video_storage_bytes"))
    for item in items:
        photo = session.get(Photo, item.photo_id)
        if photo is None or not photo.quilt_path:
            raise RuntimeError(f"photo {item.photo_id} has no quilt yet")
        if photo.media_type == "video":
            video_bytes += Path(photo.quilt_path).stat().st_size
        basename, photo_number, video_number = _item_basename(photo, photo_number, video_number)
        keep.add(basename)
        record = _lookup_file(session, device.id, basename)
        digest = _deploy_hash(photo, device.orientation == "upside_down")
        changed = (
            job.force
            or record.uploaded_at is None
            or record.photo_id != photo.id
            or record.settings_hash != digest
        )
        if changed:
            _place(settings, photo.quilt_path, basename, upside_down=device.orientation == "upside_down")
            uploads.append((basename, record, digest, photo.id))
        transition = item.transition or playlist.transition
        blend = item.transition_duration_ms if item.transition_duration_ms is not None else playlist.transition_duration_ms
        duration = _card_duration(photo, item.duration_ms, playlist.duration_ms)
        kind = "AudioVideo" if photo.media_type == "video" else "Graphic"
        cards.append(card(basename, duration, transition, blend, kind))
        shuffle_keys.append(_deck_group(photo))
    if job.shuffle and len(cards) > 1:
        from app.services.shuffle import spotify_order

        cards = spotify_order(cards, shuffle_keys)
    if video_bytes > limit:
        raise RuntimeError(f"Playlist video is {video_bytes} bytes, over the {limit} byte storage limit")
    stubs = [
        (name, _lookup_file(session, device.id, name), "black", None)
        for name in _queue_stubs(session, settings, device, keep)
    ]
    showing = device.last_playlist_id == playlist.id and device.solo_photo_id is None
    # A save of one photo uploads that image only. Play and Sync decide the deck and pin.
    if not job.skip_deck:
        deck = deck_document(cards)
        deck_hash = _digest(deck)
        deck_row = _lookup_file(session, device.id, DECK_NAME)
        if job.force or not showing or deck_row.uploaded_at is None or deck_row.settings_hash != deck_hash:
            _write_json(settings.publish_dir / DECK_NAME, deck)
            uploads.append((DECK_NAME, deck_row, deck_hash, None))
        toolkit = toolkit_document(DECK_ON_DEVICE, playlist.name)
        toolkit_hash = _digest(toolkit)
        toolkit_row = _lookup_file(session, device.id, TOOLKIT_NAME)
        # Leave the pin alone while this playlist is already showing. Sync sends it again.
        if job.force or not showing:
            _write_json(settings.publish_dir / TOOLKIT_NAME, toolkit)
            uploads.append((TOOLKIT_NAME, toolkit_row, toolkit_hash, None))
    # Blank leftover videos after the deck, so the player switches before that upload.
    uploads.extend(stubs)
    if not uploads:
        job.message = "Playlist is already on the device"
        session.commit()
        return
    advertise = _advertise(session, settings, device.ip)
    client = GoClient(device.ip, timeout=8.0)
    base = f"http://{advertise}:{settings.port}/media"
    for index, (name, record, digest, photo_id) in enumerate(uploads, start=1):
        _stop_if_cancelled(session, job)
        action = "Clearing leftover" if digest == "black" else "Sending"
        job.message = f"{action} {name} ({index} of {len(uploads)})"
        session.commit()
        url = f"{base}/{name}"
        clear_fetch(name)
        reply = client.getm(url)
        _log(session, device.id, "getm", {"name": name, "ack": reply.ack, "ok": reply.ok})
        if not reply.ok:
            raise ProtocolError(f"the Go rejected {name} (ack {reply.ack})")
        if not wait_for_fetch(name, timeout=90.0, session=session, job=job):
            raise ProtocolError(f"the Go accepted {name} and never downloaded {url}")
        record.settings_hash = digest
        record.photo_id = photo_id
        record.uploaded_at = datetime.now(timezone.utc)
        job.message = f"Waiting for the player to restart after {name}"
        session.commit()
        _pause(session, job, PLAYER_RESTART_SECONDS)
        _wait_ready(client)
        _stop_if_cancelled(session, job)
    device.last_playlist_id = playlist.id
    device.solo_photo_id = None
    job.message = "Playlist is on the device"
    session.commit()


def publish_single(session: Session, settings: Settings, job: Job) -> None:
    """Replace whatever the Go is playing with this one photo."""

    device = session.get(Device, job.device_id)
    photo = session.get(Photo, job.photo_id)
    if device is None or photo is None:
        raise RuntimeError("device or photo is missing")
    frame = bool(getattr(job, "as_photo", False)) and photo.media_type == "video"
    if frame:
        portrait = Path(photo.portrait_path or "")
        depth = Path(photo.depth_path or "")
        if photo.depth_status != "done" or not portrait.is_file() or not depth.is_file():
            raise RuntimeError("wait for the frame before displaying it")
        from app.services.jobs import render_video_frame

        image_path, sidecar_path = render_video_frame(session, settings, photo)
        source = str(image_path)
        basename = _still_basename(sidecar_path)
    else:
        if not photo.quilt_path:
            raise RuntimeError("save the photo before displaying it")
        source = photo.quilt_path
        basename = _display_basename(photo)
    _place(settings, source, basename, upside_down=device.orientation == "upside_down")
    names = [basename]
    stubs = _queue_stubs(session, settings, device, {basename})
    already_showing = device.last_playlist_id is None and device.solo_photo_id == photo.id
    on_deck = session.scalar(
        select(DeviceFile.id).where(
            DeviceFile.device_id == device.id,
            DeviceFile.photo_id == photo.id,
            DeviceFile.basename == basename,
            DeviceFile.uploaded_at.is_not(None),
        )
    )
    # The Go weaves from the filename. The pixels are already in invertViews false order, so
    # this send never includes basename.json. The name is display_..., not slot_001, so an
    # older sidecar left beside slot_001 does not apply.
    # A video that is already on screen still needs the deck. Replacing the
    # mp4 without it leaves the player on the loading screen, which is what
    # happened when this video was sent a second time.
    # A pulled frame is a still. The player weaves display_....jpg, so it does
    # not need the video reload.
    reload_video = photo.media_type == "video" and not frame
    if not job.skip_deck and (job.force or not already_showing or on_deck is None or reload_video):
        hold = 60000 if frame else _card_duration(photo, None, 60000)
        kind = "Graphic" if frame or photo.media_type != "video" else "AudioVideo"
        _write_json(settings.publish_dir / DECK_NAME, deck_document([card(basename, hold, kind=kind)]))
        _write_json(settings.publish_dir / TOOLKIT_NAME, toolkit_document())
        names.extend([DECK_NAME, TOOLKIT_NAME])
    names.extend(stubs)
    advertise = _advertise(session, settings, device.ip)
    client = GoClient(device.ip, timeout=8.0)
    base = f"http://{advertise}:{settings.port}/media"
    for index, name in enumerate(names, start=1):
        _stop_if_cancelled(session, job)
        action = "Clearing leftover" if name in stubs else "Sending"
        job.message = f"{action} {name} ({index} of {len(names)})"
        session.commit()
        url = f"{base}/{name}"
        clear_fetch(name)
        reply = client.getm(url)
        _log(session, device.id, "getm", {"name": name, "ack": reply.ack, "ok": reply.ok})
        if not reply.ok:
            raise ProtocolError(f"the Go rejected {name} (ack {reply.ack})")
        if not wait_for_fetch(name, timeout=90.0, session=session, job=job):
            raise ProtocolError(f"the Go accepted {name} and never downloaded {url}")
        if name in stubs:
            record = _lookup_file(session, device.id, name)
            record.settings_hash = "black"
            record.photo_id = None
            record.uploaded_at = datetime.now(timezone.utc)
        job.message = f"Waiting for the player to restart after {name}"
        session.commit()
        _pause(session, job, PLAYER_RESTART_SECONDS)
        _wait_ready(client)
        _stop_if_cancelled(session, job)
    record = _file_row(session, device.id, photo, basename)
    record.settings_hash = _deploy_hash(photo, device.orientation == "upside_down", still=frame)
    record.uploaded_at = datetime.now(timezone.utc)
    device.last_playlist_id = None
    device.solo_photo_id = photo.id
    job.message = "Photo is on the device" if frame or photo.media_type != "video" else "Video is on the device"
    session.commit()


def publish_photo(session: Session, settings: Settings, job: Job) -> None:
    """Re-send one unique file so a settings change overwrites that basename."""

    device = session.get(Device, job.device_id)
    photo = session.get(Photo, job.photo_id)
    if device is None or photo is None:
        raise RuntimeError("device or photo is missing")
    if not photo.quilt_path:
        raise RuntimeError("render the quilt before syncing")
    suffix = Path(photo.quilt_path).suffix.lower() or ".jpg"
    basename = ensure_basename(session, photo, suffix, _weave_marker(photo))
    _place(settings, photo.quilt_path, basename, upside_down=device.orientation == "upside_down")
    if photo.sidecar_path:
        _place(settings, photo.sidecar_path, basename + ".json")
    advertise = _advertise(session, settings, device.ip)
    client = GoClient(device.ip, timeout=8.0)
    for name in (basename, basename + ".json"):
        if not (settings.publish_dir / name).is_file():
            continue
        _stop_if_cancelled(session, job)
        job.message = f"Sending {name}"
        session.commit()
        clear_fetch(name)
        url = f"http://{advertise}:{settings.port}/media/{name}"
        reply = client.getm(url)
        if not reply.ok:
            raise ProtocolError(f"the Go rejected {name} (ack {reply.ack})")
        if not wait_for_fetch(name, timeout=90.0, session=session, job=job):
            raise ProtocolError(f"the Go never downloaded {url}")
        _pause(session, job, PLAYER_RESTART_SECONDS)
        _wait_ready(client)
        _stop_if_cancelled(session, job)
    record = _file_row(session, device.id, photo, basename)
    record.settings_hash = _deploy_hash(photo, device.orientation == "upside_down")
    record.uploaded_at = datetime.now(timezone.utc)
    job.message = "Photo synced"
    session.commit()


def _display_basename(photo: Photo) -> str:
    """Display Photo overwrites one file named display. Display Video uses display_video."""

    suffix = Path(photo.quilt_path).suffix.lower() or ".jpg"
    stem = "display_video" if photo.media_type == "video" else "display"
    return f"{apply_quilt_marker(stem, _weave_marker(photo))}{suffix}"


def _still_basename(sidecar: Path) -> str:
    """The pulled frame is a still, so the player weaves it from a display name."""

    return f"{apply_quilt_marker('display', _weave_marker_path(sidecar) or quilt_marker())}.jpg"


def _deck_group(photo: Photo) -> str:
    """Tag that Send Shuffle spaces apart. A photo with no tag stands alone."""

    from app.services.library_store import parse_tags

    tags = parse_tags(photo.tags or "")
    if tags:
        return tags[0].casefold()
    return f"item-{photo.id}"


def _item_basename(photo: Photo, photo_number: int, video_number: int) -> tuple[str, int, int]:
    """Photos and videos each keep their own counter. Photos stay display_001."""

    suffix = Path(photo.quilt_path).suffix.lower() or (".mp4" if photo.media_type == "video" else ".jpg")
    if photo.media_type == "video":
        video_number += 1
        stem = f"display_video_{video_number:02d}"
    else:
        photo_number += 1
        stem = f"display_{photo_number:03d}"
    return f"{apply_quilt_marker(stem, _weave_marker(photo))}{suffix}", photo_number, video_number


def _card_duration(photo: Photo, item_ms: int | None, playlist_ms: int) -> int:
    if photo.media_type == "video":
        # The trim can run past the last frame the encoder actually wrote.
        # Holding the card for that extra time is a black flash before the loop.
        encoded = _encoded_duration_ms(photo)
        if encoded is not None:
            return encoded
        seconds = max(float(photo.clip_end or 0) - float(photo.clip_start or 0), 0.1)
        return max(int(round(seconds * 1000)), 1)
    if item_ms is not None:
        return int(item_ms)
    return int(playlist_ms)


def _encoded_duration_ms(photo: Photo) -> int | None:
    path = Path(photo.quilt_path) if photo.quilt_path else None
    if path is None or not path.is_file():
        return None
    from app.config import get_settings
    from app.services.video import VideoError, probe_duration

    try:
        duration = probe_duration(get_settings(), path)
    except (OSError, VideoError):
        return None
    return max(int(round(duration * 1000)), 1)


def _queue_stubs(session: Session, settings: Settings, device: Device, keep: set[str]) -> list[str]:
    """Replace video files this server left on the Go with a one second black video."""

    from app.services.settings_store import get_value
    from app.services.video import VideoError, black_video

    rows = list(
        session.scalars(
            select(DeviceFile).where(DeviceFile.device_id == device.id, DeviceFile.uploaded_at.is_not(None))
        )
    )
    stale = [
        row
        for row in rows
        if "display_video" in row.basename and row.basename.endswith(".mp4") and row.basename not in keep and row.settings_hash != "black"
    ]
    if not stale:
        return []
    try:
        path = black_video(
            settings,
            str(get_value(session, "video_preset")),
            int(get_value(session, "video_fps")),
            int(get_value(session, "video_crf")),
        )
    except VideoError as exc:
        raise RuntimeError(str(exc)) from exc
    names = []
    for row in stale:
        _place(settings, str(path), row.basename)
        names.append(row.basename)
    return names


def _weave_marker(photo: Photo) -> str:
    """Read the layout from the sidecar. The filename, not those fields, makes the player weave."""

    path = Path(photo.sidecar_path) if photo.sidecar_path else None
    if path is not None and path.is_file():
        found = _weave_marker_path(path)
        if found:
            return found
    return quilt_marker()


def _weave_marker_path(path: Path) -> str:
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))["quilt_settings"]
        return quilt_marker(int(settings["viewX"]), int(settings["viewY"]), float(settings["aspect"]))
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return ""


def _digest(document: dict) -> str:
    payload = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _lookup_file(session: Session, device_id: int, basename: str) -> DeviceFile:
    row = session.scalar(
        select(DeviceFile).where(DeviceFile.device_id == device_id, DeviceFile.basename == basename)
    )
    if row is None:
        row = DeviceFile(device_id=device_id, basename=basename, settings_hash="")
        session.add(row)
        session.flush()
    return row


def _file_row(session: Session, device_id: int, photo: Photo, basename: str) -> DeviceFile:
    row = session.scalar(
        select(DeviceFile).where(DeviceFile.device_id == device_id, DeviceFile.basename == basename)
    )
    if row is None:
        row = DeviceFile(device_id=device_id, photo_id=photo.id, basename=basename, settings_hash="")
        session.add(row)
        session.flush()
    else:
        row.photo_id = photo.id
    return row


def _deploy_hash(photo: Photo, upside_down: bool, *, still: bool = False) -> str:
    """Still files sent upside down are a different upload than the upright quilt."""

    digest = photo.settings_hash or ""
    if upside_down and (still or photo.media_type != "video"):
        return f"{digest}:180"
    return digest


def _place(settings: Settings, source: str, name: str, *, upside_down: bool = False) -> None:
    target = settings.publish_dir / name
    if upside_down and Path(name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
        _turn_half(Path(source), target)
        return
    _install(target, lambda temporary: shutil.copyfile(source, temporary))


def _turn_half(source: Path, target: Path) -> None:
    """Turn a still 180 degrees. A video is copied as it was framed."""

    from PIL import Image

    suffix = target.suffix.lower()

    def produce(temporary: Path) -> None:
        with Image.open(source) as image:
            turned = image.transpose(Image.Transpose.ROTATE_180)
            if suffix in {".jpg", ".jpeg"}:
                if turned.mode not in {"RGB", "L"}:
                    turned = turned.convert("RGB")
                turned.save(temporary, format="JPEG", quality=95)
                return
            turned.save(temporary, format="PNG" if suffix == ".png" else "WEBP")

    _install(target, produce)


def _write_json(path: Path, document: dict) -> None:
    text = json.dumps(document, indent=2) + "\n"
    _install(path, lambda temporary: temporary.write_text(text, encoding="utf-8"))


def _install(target: Path, produce) -> None:
    """Write a sibling, then replace the name. A download already open keeps the old file."""

    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.writing")
    try:
        produce(temporary)
        os.replace(temporary, target)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _advertise(session: Session, settings: Settings, peer: str) -> str:
    from app.services.settings_store import get_value

    host = str(get_value(session, "advertise_host") or "").strip()
    if host:
        return host
    return local_address(peer)


def _wait_ready(client: GoClient) -> None:
    deadline = time.monotonic() + 90.0
    last = "the Go did not answer"
    while time.monotonic() < deadline:
        try:
            client.call("PSHG")
            return
        except (OSError, ProtocolError) as exc:
            last = str(exc)
            time.sleep(2.0)
    raise ProtocolError(last)


def _log(session: Session, device_id: int, kind: str, payload: dict) -> None:
    session.add(Activity(device_id=device_id, kind=kind, payload=json.dumps(payload)[:8000]))
    session.commit()
