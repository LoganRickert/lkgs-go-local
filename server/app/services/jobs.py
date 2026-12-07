"""One worker for depth and quilt renders, then publishes on that same thread."""

import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models import Job, Photo
from app.services.framing import subject_focus
from app.services.hashing import settings_hash
from app.services.library_store import photo_dir, refresh_hash
from app.services.quilt import load_rgb, render_photo, write_thumbnail

_worker: threading.Thread | None = None
_stop = threading.Event()

SEND_KINDS = ("display", "sync", "publish")


class JobCancelled(Exception):
    """The editor asked a send to stop. Files already accepted stay on the device."""


def enqueue(session: Session, kind: str, **fields) -> Job:
    job = Job(kind=kind, status="queued", **fields)
    session.add(job)
    # Commit before the response goes out. The editor polls immediately, and the
    # request session otherwise commits only after that response is already sent.
    session.commit()
    return job


def start_worker(factory: sessionmaker[Session], settings: Settings) -> None:
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    _stop.clear()
    _worker = threading.Thread(target=_loop, args=(factory, settings), name="lkgs-jobs", daemon=True)
    _worker.start()


def stop_worker() -> None:
    _stop.set()


def run_available(session: Session, settings: Settings, estimator=None) -> bool:
    """Run the oldest queued job. Returns True when a job ran."""

    job = session.scalar(select(Job).where(Job.status == "queued").order_by(Job.id).limit(1))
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
    except Exception as exc:
        if _db_status(session, job.id) == "cancelled":
            _finish_cancelled(session, job.id)
        else:
            _mark_failed(session, job, exc)
            traceback.print_exc()
    return True


def cancel_job(session: Session, job: Job) -> Job:
    """Stop a queued or running send. Depth and quilt renders are left alone."""

    if job.kind not in SEND_KINDS:
        raise ValueError("This job cannot be cancelled")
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
    session.commit()


def _loop(factory: sessionmaker[Session], settings: Settings) -> None:
    while not _stop.is_set():
        session = factory()
        try:
            ran = run_available(session, settings)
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

    if bake_source_orientation(photo):
        session.commit()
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
