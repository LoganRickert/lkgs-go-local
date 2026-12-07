"""Two workers. One renders depth, quilts, and video. The other sends files to a device."""

import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models import Job, Photo
from app.services.framing import subject_focus
from app.services.hashing import settings_hash
from app.services.library_store import photo_dir, refresh_hash
from app.services.quilt import load_rgb, render_photo, write_thumbnail

_workers: list[threading.Thread] = []
_stop = threading.Event()

RENDER_KINDS = ("depth", "quilt", "video")
DEVICE_KINDS = ("display", "sync", "publish")
SEND_KINDS = ("display", "sync", "publish", "video", "depth", "quilt")


class JobCancelled(Exception):
    """The editor asked a send to stop. Files already accepted stay on the device."""


class JobPaused(Exception):
    """A long video stepped aside so a photo render can run."""


def enqueue(session: Session, kind: str, **fields) -> Job:
    job = Job(kind=kind, status="queued", **fields)
    session.add(job)
    # Commit before the response goes out. The editor polls immediately, and the
    # request session otherwise commits only after that response is already sent.
    session.commit()
    return job


def start_worker(factory: sessionmaker[Session], settings: Settings) -> None:
    global _workers
    if any(thread.is_alive() for thread in _workers):
        return
    _stop.clear()
    _workers = [
        threading.Thread(
            target=_loop, args=(factory, settings, RENDER_KINDS), name="lkgs-render", daemon=True
        ),
        threading.Thread(
            target=_loop, args=(factory, settings, DEVICE_KINDS), name="lkgs-device", daemon=True
        ),
    ]
    for thread in _workers:
        thread.start()


def stop_worker() -> None:
    _stop.set()


def run_available(
    session: Session,
    settings: Settings,
    estimator=None,
    kinds: tuple[str, ...] | None = None,
) -> bool:
    """Run the oldest queued job in this queue. Returns True when a job ran."""

    waiting = select(Job).where(Job.status == "queued")
    if kinds is not None:
        waiting = waiting.where(Job.kind.in_(kinds))
    job = session.scalar(waiting.order_by(Job.created_at, Job.id).limit(1))
    if job is None:
        return False
    started = datetime.now(timezone.utc)
    claimed = session.execute(
        update(Job).where(Job.id == job.id, Job.status == "queued").values(status="running", started_at=started)
    )
    session.commit()
    if claimed.rowcount != 1:
        return False
    session.refresh(job)
    try:
        if job.kind == "depth":
            _run_depth(session, settings, job, estimator)
        elif job.kind == "quilt":
            _run_quilt(session, settings, job)
        elif job.kind == "publish":
            from app.services.publish import publish_playlist

            publish_playlist(session, settings, job)
        elif job.kind == "sync":
            from app.services.publish import publish_photo

            publish_photo(session, settings, job)
        elif job.kind == "display":
            from app.services.publish import publish_single

            publish_single(session, settings, job)
        elif job.kind == "video":
            _run_video(session, settings, job, estimator)
        else:
            raise RuntimeError(f"unknown job {job.kind}")
        if _db_status(session, job.id) == "cancelled":
            _finish_cancelled(session, job.id)
            return True
        job.status = "done"
        job.error = ""
        job.finished_at = datetime.now(timezone.utc)
        if not job.message:
            job.message = "Done"
        session.commit()
    except JobCancelled:
        _finish_cancelled(session, job.id)
    except JobPaused:
        return False
    except Exception as exc:
        if _db_status(session, job.id) == "cancelled":
            _finish_cancelled(session, job.id)
        else:
            _mark_failed(session, job, exc)
            traceback.print_exc()
    return True


def cancel_job(session: Session, job: Job) -> Job:
    """Stop a queued or running job. A depth or quilt that already started still finishes that step."""

    if job.kind not in SEND_KINDS:
        raise ValueError("This job cannot be cancelled")
    if job.kind == "depth" and job.photo_id and job.status == "queued":
        photo = session.get(Photo, job.photo_id)
        if photo is not None and photo.depth_status == "queued":
            photo.depth_status = "failed"
    if job.kind == "video" and job.photo_id:
        from app.services.video import release_decoder

        release_decoder(job.photo_id)
        photo = session.get(Photo, job.photo_id)
        if photo is not None and photo.video_status == "rendering":
            photo.video_status = ""
    if job.status in ("queued", "running"):
        finished = datetime.now(timezone.utc)
        session.execute(
            update(Job)
            .where(Job.id == job.id, Job.status.in_(("queued", "running")))
            .values(status="cancelled", error="", message="Cancelled", finished_at=finished)
        )
        session.commit()
        session.refresh(job)
    return job


def _db_status(session: Session, job_id: int) -> str:
    from sqlalchemy import text

    found = session.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}).scalar()
    return str(found or "")


def _finish_cancelled(session: Session, job_id: int) -> None:
    finished = datetime.now(timezone.utc)
    session.rollback()
    session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status="cancelled", error="", message="Cancelled", finished_at=finished)
    )
    session.commit()


def _mark_failed(session: Session, job: Job, exc: Exception) -> None:
    """Save the failure before logging it, so a poll cannot keep seeing Running."""

    job_id = job.id
    photo_id = job.photo_id
    kind = job.kind
    message = str(exc)
    finished = datetime.now(timezone.utc)
    session.rollback()
    session.execute(
        update(Job).where(Job.id == job_id).values(status="failed", error=message, finished_at=finished)
    )
    if photo_id and kind == "depth":
        photo = session.get(Photo, photo_id)
        if photo is not None and photo.depth_status != "done":
            photo.depth_status = "failed"
    if photo_id and kind == "video":
        photo = session.get(Photo, photo_id)
        if photo is not None:
            photo.video_status = "failed"
    session.commit()


def _loop(factory: sessionmaker[Session], settings: Settings, kinds: tuple[str, ...]) -> None:
    while not _stop.is_set():
        session = factory()
        try:
            ran = run_available(session, settings, kinds=kinds)
        except Exception:
            traceback.print_exc()
            ran = False
        finally:
            session.close()
        if not ran:
            _stop.wait(0.5)


def _run_depth(session: Session, settings: Settings, job: Job, estimator) -> None:
    photo = session.get(Photo, job.photo_id)
    if photo is None:
        raise RuntimeError("photo is missing")
    photo.depth_status = "running"
    session.commit()
    from app.services.depth import prepare_rgb
    from app.services.library_store import bake_source_orientation
    from app.services.settings_store import get_value

    if photo.media_type != "video" and bake_source_orientation(photo):
        session.commit()
    if photo.media_type == "video":
        _run_video_still(session, settings, job, photo, estimator)
        return
    rgb = prepare_rgb(photo.source_path)
    if estimator is None:
        from app.services.depth import estimate

        model_name = str(get_value(session, "depth_model"))
        try:
            depth = estimate(rgb, model_name, settings.model_dir)
        except ModuleNotFoundError as exc:
            raise RuntimeError("Depth Anything needs the depth extra. Install server[depth].") from exc
    else:
        depth = estimator(rgb)
    folder = photo_dir(settings, photo.id)
    portrait = folder / "portrait.jpg"
    depth_path = folder / "depth.png"
    thumb = folder / "thumb.jpg"
    from PIL import Image

    Image.fromarray(rgb, mode="RGB").save(portrait, format="JPEG", quality=90)
    Image.fromarray((depth * 255.0).clip(0, 255).astype("uint8"), mode="L").save(depth_path)
    photo.portrait_path = str(portrait)
    photo.depth_path = str(depth_path)
    photo.image_width = int(rgb.shape[1])
    photo.image_height = int(rgb.shape[0])
    photo.focus = subject_focus(depth)
    scale = float(get_value(session, "default_depth"))
    photo.depth_scale = scale
    photo.suggested_depth_scale = scale
    write_thumbnail(rgb, photo, thumb)
    photo.thumb_path = str(thumb)
    refresh_hash(photo)
    job.message = "Rendering quilt"
    session.commit()
    try:
        _write_quilt(session, settings, photo)
    except Exception:
        photo.depth_status = "done"
        job.message = "Depth map ready"
        session.commit()
        raise
    photo.depth_status = "done"
    job.message = "Quilt ready"
    session.commit()


def _run_quilt(session: Session, settings: Settings, job: Job) -> None:
    photo = session.get(Photo, job.photo_id)
    if photo is None:
        raise RuntimeError("photo is missing")
    if photo.media_type == "quilt":
        job.message = "Quilt ready"
        session.commit()
        return
    if photo.depth_status != "done":
        raise RuntimeError("depth is not ready")
    _write_quilt(session, settings, photo)
    job.message = "Quilt ready"
    session.commit()


def _write_quilt(session: Session, settings: Settings, photo: Photo) -> None:
    """Render with the photo's current framing, focus, and depth."""

    from app.services.settings_store import get_value

    preset = str(get_value(session, "output_preset"))
    fmt = photo.output_format or str(get_value(session, "image_format"))
    quality = int(get_value(session, "jpeg_quality"))
    folder = photo_dir(settings, photo.id)
    image_path, sidecar_path = render_photo(photo, list(photo.layers), preset, fmt, quality, folder / "quilt")
    photo.quilt_path = str(image_path)
    photo.sidecar_path = str(sidecar_path)
    if photo.portrait_path and Path(photo.portrait_path).is_file():
        thumb = folder / "thumb.jpg"
        write_thumbnail(load_rgb(photo.portrait_path), photo, thumb)
        photo.thumb_path = str(thumb)
    photo.settings_hash = settings_hash(photo, list(photo.layers))


def _estimate(session: Session, settings: Settings, rgb, estimator):
    from app.services.settings_store import get_value

    if estimator is not None:
        return estimator(rgb)
    from app.services.depth import estimate

    model_name = str(get_value(session, "depth_model"))
    try:
        return estimate(rgb, model_name, settings.model_dir)
    except ModuleNotFoundError as exc:
        raise RuntimeError("Depth Anything needs the depth extra. Install server[depth].") from exc


def _run_video_still(session: Session, settings: Settings, job: Job, photo: Photo, estimator) -> None:
    """Depth of the first clipped frame, so the editor can be framed before the long render."""

    from PIL import Image

    from app.services.depth import prepare_rgb
    from app.services.settings_store import get_value
    from app.services.video import VideoError, extract_still

    folder = photo_dir(settings, photo.id)
    still = folder / "frame.jpg"
    try:
        extract_still(settings, Path(photo.source_path), still, float(photo.clip_start or 0), int(photo.video_rotation or 0))
    except VideoError as exc:
        raise RuntimeError(str(exc)) from exc
    rgb = prepare_rgb(str(still))
    depth = _estimate(session, settings, rgb, estimator)
    portrait = folder / "portrait.jpg"
    depth_path = folder / "depth.png"
    thumb = folder / "thumb.jpg"
    Image.fromarray(rgb, mode="RGB").save(portrait, format="JPEG", quality=90)
    Image.fromarray((depth * 255.0).clip(0, 255).astype("uint8"), mode="L").save(depth_path)
    already_framed = bool(photo.portrait_path and Path(photo.portrait_path).is_file())
    photo.portrait_path = str(portrait)
    photo.depth_path = str(depth_path)
    photo.image_width = int(rgb.shape[1])
    photo.image_height = int(rgb.shape[0])
    scale = float(get_value(session, "default_video_depth"))
    # The first frame picks a focus and depth. Later saves keep what the user set.
    if not already_framed:
        photo.focus = subject_focus(depth)
        photo.depth_scale = scale
    photo.suggested_depth_scale = scale
    write_thumbnail(rgb, photo, thumb)
    photo.thumb_path = str(thumb)
    photo.depth_status = "done"
    photo.video_status = photo.video_status or "pending"
    refresh_hash(photo)
    job.message = "First frame ready"
    session.commit()


def _run_video(session: Session, settings: Settings, job: Job, estimator) -> None:
    """Quilt each remaining frame into an H.264 file, pausing when a photo is waiting."""

    import json

    from app.services.depth import fit_rgb
    from app.services.decks import preset_layout, quilt_sidecar
    from app.services.lenticular import weave_panel
    from app.services.quilt import render_arrays
    from app.services.settings_store import get_value
    from app.services.video import (
        VideoError,
        as_rgb,
        attach_source_audio,
        clear_parts,
        close_process,
        concat_parts,
        frame_total,
        open_decoder,
        open_encoder,
        park_decoder,
        part_paths,
        probe_duration,
        read_frame,
        release_decoder,
        take_decoder,
    )

    photo = session.get(Photo, job.photo_id)
    if photo is None:
        raise RuntimeError("photo is missing")
    if photo.media_type != "video":
        raise RuntimeError("that item is not a video")
    if photo.depth_status == "failed":
        raise RuntimeError("depth failed")
    if photo.depth_status != "done":
        job.status = "queued"
        job.created_at = datetime.now(timezone.utc)
        job.started_at = None
        job.message = "Waiting for the first frame"
        session.commit()
        raise JobPaused
    if not photo.source_path or not Path(photo.source_path).is_file():
        raise RuntimeError("video file is missing")
    try:
        duration = probe_duration(settings, Path(photo.source_path))
    except VideoError as exc:
        raise RuntimeError(str(exc)) from exc
    start = max(float(photo.clip_start or 0), 0.0)
    end = float(photo.clip_end or 0)
    if end <= start or end > duration + 0.05:
        end = duration
    end = min(end, duration)
    fps = int(get_value(session, "video_fps"))
    preset = str(get_value(session, "video_preset"))
    layout = preset_layout(preset)
    crf = int(get_value(session, "video_crf"))
    total = frame_total(start, end, fps)
    index = max(int(photo.video_frame or 0), 0)
    if index >= total:
        index = 0
    folder = photo_dir(settings, photo.id)
    if index == 0:
        release_decoder(photo.id)
        clear_parts(folder)
    still = folder / "frame.jpg"
    if not still.is_file():
        from app.services.video import extract_still

        try:
            extract_still(settings, Path(photo.source_path), still, start, int(photo.video_rotation or 0))
        except VideoError as exc:
            raise RuntimeError(str(exc)) from exc
    from PIL import Image

    with Image.open(still) as image:
        width, height = image.size
    nbytes = width * height * 3
    photo.video_status = "rendering"
    session.commit()
    # Resume the open decoder when this job stepped aside. A fresh process skips
    # frames already written, because seeking to that timestamp drops the boundary frame.
    decoder = take_decoder(photo.id)
    if decoder is None:
        decoder = open_decoder(
            settings,
            Path(photo.source_path),
            start,
            end,
            int(photo.video_rotation or 0),
            fps,
            skip=index,
        )
    encoder = None
    part = folder / "parts" / f"{index:06d}.mp4"
    wrote = 0
    started = time.monotonic()
    paused = False
    try:
        while index < total:
            if _db_status(session, job.id) == "cancelled":
                raise JobCancelled
            if wrote and _others_waiting(session, job.id):
                paused = True
                break
            if decoder.stdout is None:
                raise RuntimeError("ffmpeg decoder closed")
            raw = read_frame(decoder.stdout, nbytes)
            if raw is None:
                break
            rgb = fit_rgb(as_rgb(raw, width, height))
            depth = _estimate(session, settings, rgb, estimator)
            quilt = weave_panel(
                render_arrays(photo, list(photo.layers), preset, rgb, depth),
                int(layout["columns"]),
                int(layout["rows"]),
            )
            if encoder is None:
                encoder = open_encoder(settings, part, int(quilt.shape[1]), int(quilt.shape[0]), fps, crf)
            if encoder.stdin is None:
                raise RuntimeError("ffmpeg encoder closed")
            encoder.stdin.write(np_bytes(quilt))
            index += 1
            wrote += 1
            if _db_status(session, job.id) == "cancelled":
                raise JobCancelled
            job.message = _frame_progress(index, total, started, wrote, time.monotonic())
            photo.video_frame = index
            session.commit()
        close_process(encoder)
        encoder = None
        if paused:
            park_decoder(photo.id, decoder)
            decoder = None
            # Photo renders queued while this was running go next. A send has its
            # own worker, so it does not pause the video. Other videos stay behind
            # this one, so a second render waits until this one finishes.
            now = datetime.now(timezone.utc)
            session.execute(
                update(Job)
                .where(Job.kind == "video", Job.status == "queued", Job.id != job.id)
                .values(created_at=now + timedelta(seconds=1))
            )
            job.status = "queued"
            job.created_at = now
            job.started_at = None
            job.message = _frame_progress(index, total, started, wrote, time.monotonic())
            session.commit()
            raise JobPaused
        close_process(decoder)
        decoder = None
        release_decoder(photo.id)
        # The fps filter can stop a frame early. That is the end of the clip, not a failed seek.
        parts = part_paths(folder)
        if not parts:
            raise RuntimeError("ffmpeg produced no frames")
        output = folder / "quilt.mp4"
        # Write beside the last finished file, then replace it. A queued render
        # can still be downloaded until this one is complete.
        staging = folder / "quilt.building.mp4"
        concat_parts(settings, parts, staging)
        mixed = folder / "quilt.audio.mp4"
        try:
            attach_source_audio(
                settings,
                staging,
                Path(photo.source_path),
                start,
                end,
                mixed,
                float(photo.audio_gain_db if photo.audio_gain_db is not None else -5),
            )
        except VideoError as exc:
            mixed.unlink(missing_ok=True)
            raise RuntimeError(str(exc)) from exc
        mixed.replace(output)
        side = quilt_sidecar(int(layout["columns"]), int(layout["rows"]), float(layout["aspect"]))
        side["movie"] = True
        sidecar = Path(str(output) + ".json")
        sidecar.write_text(json.dumps(side, indent=2) + "\n", encoding="utf-8")
        photo.quilt_path = str(output)
        photo.sidecar_path = str(sidecar)
        photo.clip_start = start
        photo.clip_end = end
        photo.video_frame = index
        photo.video_status = "done"
        refresh_hash(photo)
        job.message = "Video ready"
        session.commit()
    except JobPaused:
        raise
    except JobCancelled:
        close_process(encoder, kill=True)
        close_process(decoder, kill=True)
        release_decoder(photo.id)
        raise
    except Exception:
        close_process(encoder, kill=True)
        close_process(decoder, kill=True)
        release_decoder(photo.id)
        photo.video_status = "failed"
        session.commit()
        raise


def _frame_progress(index: int, total: int, started: float, wrote: int, now: float) -> str:
    """Frame count plus a remaining estimate from the average time per frame so far."""

    message = f"Frame {index} of {total}"
    if wrote <= 0 or index >= total:
        return message
    elapsed = now - started
    if elapsed <= 0:
        return message
    remaining = (elapsed / wrote) * (total - index)
    return f"{message}, {_remaining_label(remaining)} left"


def _remaining_label(seconds: float) -> str:
    whole = max(int(round(seconds)), 1)
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours} hr")
        if minutes:
            parts.append(f"{minutes} min")
    elif minutes:
        parts.append(f"{minutes} min")
        if secs:
            parts.append(f"{secs} sec")
    else:
        parts.append(f"{secs} sec")
    return " ".join(parts)


def _others_waiting(session: Session, job_id: int) -> bool:
    """A photo render can cut in. A send does not, because it has its own queue.
    A video queued earlier than this one goes first.
    A video queued later waits until this one finishes.
    """

    current = session.get(Job, job_id)
    waiting = select(Job.id).where(
        Job.status == "queued", Job.id != job_id, Job.kind.in_(RENDER_KINDS)
    )
    other = session.scalar(waiting.where(Job.kind != "video").limit(1))
    if other is not None or current is None:
        return other is not None
    earlier = session.scalar(
        waiting.where(
            Job.kind == "video",
            or_(
                Job.created_at < current.created_at,
                (Job.created_at == current.created_at) & (Job.id < current.id),
            ),
        ).limit(1)
    )
    return earlier is not None


def np_bytes(quilt):
    import numpy as np

    return np.ascontiguousarray(quilt).tobytes()
