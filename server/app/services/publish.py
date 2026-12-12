"""Copy quilts into the publish folder and tell one Go to download them."""

import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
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
STALL_SECONDS = 60.0
_lock = threading.Lock()


@dataclass
class Transfer:
    total: int
    sent: int = 0
    started: bool = False
    done: bool = False
    mark: float = 0.0


TRANSFERS: dict[str, Transfer] = {}
_JOBS: dict[int, str] = {}


def clear_fetch(name: str) -> None:
    with _lock:
        TRANSFERS.pop(name, None)


def begin_transfer(name: str, total: int) -> None:
    with _lock:
        current = TRANSFERS.get(name)
        if current is None or current.done or current.total != total:
            TRANSFERS[name] = Transfer(total=max(int(total), 0), started=True)
        else:
            current.started = True


def advance_transfer(name: str, sent: int, complete: bool) -> None:
    """Record bytes the server has handed to the socket. complete means this response reached the end of the file."""

    with _lock:
        current = TRANSFERS.get(name)
        if current is None:
            return
        current.started = True
        if current.total <= 0:
            current.sent = 0
            current.done = complete
            return
        current.sent = min(max(current.sent, int(sent)), current.total)
        if current.sent > 0 and current.mark <= 0:
            current.mark = time.monotonic()
        if complete or current.sent >= current.total:
            current.sent = current.total
            current.done = True


def transfer_state(name: str) -> Transfer | None:
    with _lock:
        current = TRANSFERS.get(name)
        if current is None:
            return None
        return Transfer(total=current.total, sent=current.sent, started=current.started, done=current.done, mark=current.mark)


def bind_transfer(job_id: int, name: str) -> None:
    with _lock:
        _JOBS[job_id] = name


def unbind_transfer(job_id: int) -> None:
    with _lock:
        _JOBS.pop(job_id, None)


def download_message(label: str, sent: int, total: int, started: float, now: float) -> str:
    """Percent sent, plus a remaining estimate once bytes have been moving for a second."""

    percent = min(100, int(sent * 100 / total)) if total > 0 else 0
    text = f"{label}, {percent}%"
    remaining = _transfer_remaining(sent, total, started, now)
    if remaining is None:
        return text
    from app.services.jobs import _remaining_label

    return f"{text}, {_remaining_label(remaining)} left"


def _transfer_remaining(sent: int, total: int, started: float, now: float) -> float | None:
    if sent <= 0 or total <= sent or started <= 0:
        return None
    elapsed = now - started
    if elapsed < 1:
        return None
    rate = sent / elapsed
    if rate <= 0:
        return None
    return (total - sent) / rate


def transfer_progress(job_id: int) -> tuple[int, int] | None:
    with _lock:
        name = _JOBS.get(job_id)
        if not name:
            return None
        current = TRANSFERS.get(name)
        if current is None or not current.started or current.total <= 0:
            return None
        return current.sent, current.total


def wait_for_fetch(
    name: str,
    timeout: float,
    session: Session | None = None,
    job: Job | None = None,
    stall_seconds: float = STALL_SECONDS,
) -> bool:
    """Wait until the device has taken every byte, not merely opened the URL."""

    label = job.message if job is not None else ""
    if job is not None:
        bind_transfer(job.id, name)
    start_deadline = time.monotonic() + timeout
    last_sent = -1
    last_change = time.monotonic()
    last_note = ""
    last_write = 0.0
    try:
        while True:
            if session is not None and job is not None:
                _stop_if_cancelled(session, job)
            current = transfer_state(name)
            now = time.monotonic()
            if current is None or not current.started:
                if now >= start_deadline:
                    return False
            else:
                if current.sent != last_sent:
                    last_sent = current.sent
                    last_change = now
                if job is not None and session is not None and current.total > 0:
                    note = download_message(label, current.sent, current.total, current.mark, now)
                    if note != last_note and (now - last_write >= 1 or current.sent >= current.total):
                        last_note = note
                        last_write = now
                        job.message = note
                        session.commit()
                if current.done:
                    return True
                if now - last_change >= stall_seconds:
                    return False
            time.sleep(0.25)
    finally:
        if job is not None:
            unbind_transfer(job.id)


def _fetch_or_fail(session: Session, job: Job, name: str, url: str) -> None:
    if wait_for_fetch(name, timeout=90.0, session=session, job=job):
        return
    state = transfer_state(name)
    if state is not None and state.started and state.sent > 0 and not state.done and state.total > 0:
        percent = min(99, int(state.sent * 100 / state.total))
        raise ProtocolError(f"the Go stopped downloading {name} at {percent}%")
    raise ProtocolError(f"the Go accepted {name} and never downloaded {url}")


def _stop_if_cancelled(session: Session, job: Job) -> None:
    from sqlalchemy import text

    from app.services.jobs import JobCancelled

    job_id = job.id
    # A flushed device file is not "dirty", and a rollback would drop it. Save that work,
    # then end the read so a long download does not hold a transaction open.
    if session.in_transaction():
        session.commit()
    status = session.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}).scalar()
    session.rollback()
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


def publish_pin(session: Session, settings: Settings, job: Job) -> None:
    """Upload currentlyPlaying.json and nothing else."""

    device = session.get(Device, job.device_id)
    if device is None:
        raise RuntimeError("device is missing")
    document = toolkit_document(DECK_ON_DEVICE, "Go Playlist")
    _write_json(settings.publish_dir / TOOLKIT_NAME, document)
    advertise = _advertise(session, settings, device.ip)
    client = GoClient(device.ip, timeout=8.0)
    _stop_if_cancelled(session, job)
    job.message = f"Sending {TOOLKIT_NAME}"
    session.commit()
    url = f"http://{advertise}:{settings.port}/media/{TOOLKIT_NAME}"
    clear_fetch(TOOLKIT_NAME)
    reply = client.getm(url)
    _log(session, device.id, "getm", {"name": TOOLKIT_NAME, "ack": reply.ack, "ok": reply.ok})
    if not reply.ok:
        raise ProtocolError(f"the Go rejected {TOOLKIT_NAME} (ack {reply.ack})")
    _fetch_or_fail(session, job, TOOLKIT_NAME, url)
    record = _lookup_file(session, device.id, TOOLKIT_NAME)
    record.settings_hash = _digest(document)
    record.photo_id = None
    record.uploaded_at = datetime.now(timezone.utc)
    job.message = "Waiting for the player to restart"
    session.commit()
    _pause(session, job, PLAYER_RESTART_SECONDS)
    _wait_ready(client)
    _stop_if_cancelled(session, job)
    job.message = "currentlyPlaying is on the device"
    session.commit()


def publish_capture(session: Session, settings: Settings, job: Job) -> None:
    """Upload a server.deck that plays capture.jpg. The image and currentlyPlaying.json stay off this send."""

    device = session.get(Device, job.device_id)
    if device is None:
        raise RuntimeError("device is missing")
    document = deck_document([card("capture.jpg", 60000)])
    _write_json(settings.publish_dir / DECK_NAME, document)
    advertise = _advertise(session, settings, device.ip)
    client = GoClient(device.ip, timeout=8.0)
    _stop_if_cancelled(session, job)
    job.message = f"Sending {DECK_NAME}"
    session.commit()
    url = f"http://{advertise}:{settings.port}/media/{DECK_NAME}"
    clear_fetch(DECK_NAME)
    reply = client.getm(url)
    _log(session, device.id, "getm", {"name": DECK_NAME, "ack": reply.ack, "ok": reply.ok})
    if not reply.ok:
        raise ProtocolError(f"the Go rejected {DECK_NAME} (ack {reply.ack})")
    _fetch_or_fail(session, job, DECK_NAME, url)
    record = _lookup_file(session, device.id, DECK_NAME)
    record.settings_hash = _digest(document)
    record.photo_id = None
    record.uploaded_at = datetime.now(timezone.utc)
    job.message = "Waiting for the player to restart"
    session.commit()
    _pause(session, job, PLAYER_RESTART_SECONDS)
    _wait_ready(client)
    _stop_if_cancelled(session, job)
    device.last_playlist_id = None
    device.solo_photo_id = None
    job.message = "Capture is on the device"
    session.commit()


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
        basename, photo_number, video_number = _item_basename(photo, photo_number, video_number, session)
        keep.add(basename)
        record = _lookup_file(session, device.id, basename)
        digest = _deploy_hash(photo, device.orientation == "upside_down")
        # The quilt file is what the Go plays. Saving a video does not replace
        # that file, so Play does not upload it again and does not render it.
        # Sync resends the display_ files. A unique name already on this device stays there.
        already_unique = (
            job.force
            and photo.unique_on_device
            and record.uploaded_at is not None
            and record.photo_id == photo.id
        )
        changed = not already_unique and (
            job.force
            or record.uploaded_at is None
            or record.photo_id != photo.id
            or _turn_changed(photo, record, device.orientation == "upside_down")
            or _rendered_since(photo, record.uploaded_at)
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
    # A save of one photo uploads that image only. Play and Sync decide the deck.
    # currentlyPlaying.json is a separate button on the device page.
    if not job.skip_deck:
        deck = deck_document(cards)
        deck_hash = _digest(deck)
        deck_row = _lookup_file(session, device.id, DECK_NAME)
        if job.force or not showing or deck_row.uploaded_at is None or deck_row.settings_hash != deck_hash:
            _write_json(settings.publish_dir / DECK_NAME, deck)
            uploads.append((DECK_NAME, deck_row, deck_hash, None))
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
        _fetch_or_fail(session, job, name, url)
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
    deck_only = bool(getattr(job, "deck_only", False))
    if deck_only:
        basename = _pointed_basename(session, photo, frame)
        names = []
        stubs: list[str] = []
    elif frame:
        portrait = Path(photo.portrait_path or "")
        depth = Path(photo.depth_path or "")
        if photo.depth_status != "done" or not portrait.is_file() or not depth.is_file():
            raise RuntimeError("wait for the frame before displaying it")
        from app.services.jobs import render_video_frame

        image_path, sidecar_path = render_video_frame(session, settings, photo)
        source = str(image_path)
        basename = _solo_basename(session, photo, still=True, sidecar=sidecar_path)
    else:
        if not photo.quilt_path:
            raise RuntimeError("save the photo before displaying it")
        source = photo.quilt_path
        basename = _solo_basename(session, photo, still=False)
    if not deck_only:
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
    # this send never includes basename.json. The name is display_... or the unique name,
    # not slot_001, so an older sidecar left beside slot_001 does not apply.
    # A video that is already on screen still needs the deck. Replacing the
    # mp4 without it leaves the player on the loading screen, which is what
    # happened when this video was sent a second time.
    # A pulled frame is a still. The player weaves display_....jpg, so it does
    # not need the video reload.
    reload_video = photo.media_type == "video" and not frame
    if deck_only or (not job.skip_deck and (job.force or not already_showing or on_deck is None or reload_video)):
        hold = 60000 if frame else _card_duration(photo, None, 60000)
        kind = "Graphic" if frame or photo.media_type != "video" else "AudioVideo"
        _write_json(settings.publish_dir / DECK_NAME, deck_document([card(basename, hold, kind=kind)]))
        names.append(DECK_NAME)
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
        _fetch_or_fail(session, job, name, url)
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
    if not deck_only:
        record = _file_row(session, device.id, photo, basename)
        record.settings_hash = _deploy_hash(photo, device.orientation == "upside_down", still=frame)
        record.uploaded_at = datetime.now(timezone.utc)
    device.last_playlist_id = None
    device.solo_photo_id = photo.id
    if deck_only:
        job.message = "Playlist is on the device"
    elif frame or photo.media_type != "video":
        job.message = "Photo is on the device"
    else:
        job.message = "Video is on the device"
    session.commit()


def publish_photo(session: Session, settings: Settings, job: Job) -> None:
    """Re-send one unique file so a settings change overwrites that basename."""

    device = session.get(Device, job.device_id)
    photo = session.get(Photo, job.photo_id)
    if device is None or photo is None:
        raise RuntimeError("device or photo is missing")
    if not photo.quilt_path:
        raise RuntimeError("render the quilt before syncing")
    suffix = _send_suffix(photo)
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
        _fetch_or_fail(session, job, name, url)
        _pause(session, job, PLAYER_RESTART_SECONDS)
        _wait_ready(client)
        _stop_if_cancelled(session, job)
    record = _file_row(session, device.id, photo, basename)
    record.settings_hash = _deploy_hash(photo, device.orientation == "upside_down")
    record.uploaded_at = datetime.now(timezone.utc)
    job.message = "Photo synced"
    session.commit()


def _pointed_basename(session: Session, photo: Photo, frame: bool) -> str:
    """The file a deck-only send names. The media itself is not uploaded."""

    if frame:
        if photo.unique_on_device:
            return ensure_basename(session, photo, ".jpg", _weave_marker(photo))
        return f"{apply_quilt_marker('display', _weave_marker(photo))}.jpg"
    if not photo.quilt_path:
        raise RuntimeError("save the photo before displaying it")
    return _solo_basename(session, photo, still=False)


def _solo_basename(session: Session, photo: Photo, *, still: bool, sidecar: Path | None = None) -> str:
    """Sync Photo and Sync Video. Unique Name keeps one file. Otherwise one display file is reused."""

    if photo.unique_on_device:
        marker = _weave_marker_path(sidecar) if still and sidecar is not None else _weave_marker(photo)
        if not marker and photo.media_type != "weaved":
            marker = quilt_marker()
        suffix = ".jpg" if still else _send_suffix(photo)
        return ensure_basename(session, photo, suffix, marker)
    if still and sidecar is not None:
        return _still_basename(sidecar)
    return _display_basename(photo)


def _send_suffix(photo: Photo) -> str:
    """The ending of the stored file. A weaved JPEG stays a JPEG."""

    fallback = ".mp4" if photo.media_type == "video" else ".jpg"
    suffix = Path(photo.quilt_path or "").suffix.lower() or fallback
    if suffix == ".jpeg":
        return ".jpg"
    return suffix


def _display_basename(photo: Photo) -> str:
    """Display Photo overwrites one file named display. Display Video uses display_video."""

    suffix = _send_suffix(photo)
    stem = "display_video" if photo.media_type == "video" else "display"
    return f"{apply_quilt_marker(stem, _weave_marker(photo))}{suffix}"


def _still_basename(sidecar: Path) -> str:
    """The pulled frame is a still, so the player weaves it from a display name."""

    return f"{apply_quilt_marker('display', _weave_marker_path(sidecar) or quilt_marker())}.jpg"


def _deck_group(photo: Photo) -> str:
    """Tag that Play Shuffle spaces apart. A photo with no tag stands alone."""

    from app.services.library_store import parse_tags

    tags = parse_tags(photo.tags or "")
    if tags:
        return tags[0].casefold()
    return f"item-{photo.id}"


def _item_basename(
    photo: Photo,
    photo_number: int,
    video_number: int,
    session: Session | None = None,
) -> tuple[str, int, int]:
    """Photos and videos each keep their own counter. A unique name stays on its own file."""

    suffix = _send_suffix(photo)
    marker = _weave_marker(photo)
    if photo.unique_on_device:
        if session is None:
            raise RuntimeError("A unique name needs the library session")
        from app.services.library_store import ensure_basename

        return ensure_basename(session, photo, suffix, marker), photo_number, video_number
    if photo.media_type == "video":
        video_number += 1
        stem = f"display_video_{video_number:02d}"
    else:
        photo_number += 1
        stem = f"display_{photo_number:03d}"
    return f"{apply_quilt_marker(stem, marker)}{suffix}", photo_number, video_number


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


def _unique_stems(session: Session) -> set[str]:
    """Stems owned by Unique Name on Device. A later photo must not overwrite those files with black."""

    names = session.scalars(select(Photo.device_basename).where(Photo.unique_on_device.is_(True)))
    return {Path(name).stem for name in names if name}


def _queue_stubs(session: Session, settings: Settings, device: Device, keep: set[str]) -> list[str]:
    """Replace leftover display videos with a one second black video. Unique names stay."""

    from app.services.settings_store import get_value
    from app.services.video import VideoError, black_video

    rows = list(
        session.scalars(
            select(DeviceFile).where(DeviceFile.device_id == device.id, DeviceFile.uploaded_at.is_not(None))
        )
    )
    protected = _unique_stems(session)
    stale = [
        row
        for row in rows
        if "display_video" in row.basename
        and row.basename.endswith(".mp4")
        and row.basename not in keep
        and row.settings_hash != "black"
        and Path(row.basename).stem not in protected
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
    """Read the layout from the sidecar. The filename, not those fields, makes the player weave.

    A weaved file keeps its own pixels. The name ends in the picture size,
    width by height, such as _1440x2560. There is no qs marker.
    """

    if photo.media_type == "weaved":
        width, height = _weaved_size(photo)
        return f"_{width}x{height}"
    path = Path(photo.sidecar_path) if photo.sidecar_path else None
    if path is not None and path.is_file():
        found = _weave_marker_path(path)
        if found:
            return found
    return quilt_marker()


def _weaved_size(photo: Photo) -> tuple[int, int]:
    """Pixel size of the weaved picture, width then height."""

    path = Path(photo.quilt_path or "")
    if path.is_file():
        try:
            from PIL import Image

            with Image.open(path) as image:
                width, height = image.size
            if width > 0 and height > 0:
                return int(width), int(height)
        except OSError:
            pass
    width = int(photo.image_width or 0)
    height = int(photo.image_height or 0)
    if width > 0 and height > 0:
        return width, height
    return 1, 1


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


def _turn_changed(photo: Photo, record: DeviceFile, upside_down: bool) -> bool:
    """A still is rotated at send time. A new render is not required for that."""

    if photo.media_type == "video":
        return False
    return str(record.settings_hash or "").endswith(":180") != bool(upside_down)


def _rendered_since(photo: Photo, uploaded_at: datetime | None) -> bool:
    """True when the quilt file was written after this copy was sent."""

    if uploaded_at is None:
        return True
    path = Path(photo.quilt_path or "")
    if not path.is_file():
        return True
    revised = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    sent = uploaded_at if uploaded_at.tzinfo is not None else uploaded_at.replace(tzinfo=timezone.utc)
    return revised > sent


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
