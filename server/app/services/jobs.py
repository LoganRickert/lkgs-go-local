"""Two workers. One renders depth, quilts, and video. The other sends files to a device."""

import threading
import time
import traceback
from contextlib import nullcontext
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
_depth_lock = threading.Lock()

RENDER_KINDS = ("depth", "quilt", "video")
DEVICE_KINDS = ("display", "sync", "publish", "pin", "capture")
SEND_KINDS = ("display", "sync", "publish", "pin", "capture", "video", "depth", "quilt")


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
    session = factory()
    try:
        recover_interrupted_jobs(session)
    finally:
        session.close()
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


def recover_interrupted_jobs(session: Session) -> None:
    """A restart kills the thread that owned a running job. Leave it failed, not Running."""

    running = list(session.scalars(select(Job).where(Job.status == "running")))
    if not running:
        return
    finished = datetime.now(timezone.utc)
    for job in running:
        job.status = "failed"
        job.error = "The server stopped while this was running"
        job.finished_at = finished
        if not job.photo_id:
            continue
        photo = session.get(Photo, job.photo_id)
        if photo is None:
            continue
        if job.kind == "depth" and photo.depth_status in {"queued", "running"}:
            photo.depth_status = "failed"
        if job.kind == "video" and photo.video_status == "rendering":
            photo.video_status = "failed"
    session.commit()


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
    if _renders_paused(session):
        waiting = waiting.where(Job.kind.notin_(RENDER_KINDS))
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
        elif job.kind == "pin":
            from app.services.publish import publish_pin

            publish_pin(session, settings, job)
        elif job.kind == "capture":
            from app.services.publish import publish_capture

            publish_capture(session, settings, job)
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


def _renders_paused(session: Session) -> bool:
    """Depth, quilt, and video jobs wait. Sends keep their own worker."""

    from app.services.settings_store import get_value

    return bool(get_value(session, "renders_paused"))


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
    from app.services.depth import load_upright_rgb
    from app.services.settings_store import get_value

    if photo.media_type == "video":
        _run_video_still(session, settings, job, photo, estimator)
        return
    keep_scale = float(photo.depth_scale)
    keep_focus = float(photo.focus)
    keep_framing = bool(photo.depth_path and Path(photo.depth_path).is_file())
    rgb, depth = _estimate_view(session, settings, photo, load_upright_rgb(photo.source_path), estimator)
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
    scale = float(get_value(session, "default_depth"))
    ease = float(get_value(session, "default_depth_ease"))
    if keep_framing:
        photo.depth_scale = keep_scale
        photo.focus = keep_focus
    else:
        photo.focus = subject_focus(depth)
        photo.depth_scale = scale
        photo.depth_ease = ease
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
    if photo.media_type in {"quilt", "weaved"}:
        job.message = "Quilt ready" if photo.media_type == "quilt" else "Weaved file ready"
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


def render_video_frame(session: Session, settings: Settings, photo: Photo) -> tuple[Path, Path]:
    """Quilt the pulled frame. The saved video file stays where it is."""

    from app.services.settings_store import get_value

    preset = str(get_value(session, "video_preset"))
    quality = int(get_value(session, "jpeg_quality"))
    folder = photo_dir(settings, photo.id)
    return render_photo(photo, list(photo.layers), preset, "jpg", quality, folder / "frame-quilt")


def _estimate_view(session: Session, settings: Settings, photo: Photo, rgb, estimator, measure: bool = True):
    """The eye we show, and its depth. A normal photo uses the whole frame.

    measure is false when a video is reusing a nearby height map. The picture is still prepared.
    The lock keeps a keyframe preview from running the model beside a render.
    """

    with _depth_lock if measure else nullcontext():
        return _estimate_locked(session, settings, photo, rgb, estimator, measure)


def _estimate_locked(session: Session, settings: Settings, photo: Photo, rgb, estimator, measure: bool = True):

    from app.services.depth import fit_rgb
    from app.services.stereo import crop_eye, raft_depth, split_eyes, vr180_eye

    pack = getattr(photo, "stereo_pack", "") or ""
    eye = getattr(photo, "stereo_eye", "") or ""
    source = getattr(photo, "depth_source", "") or ""
    if source in {"raft", "defom"}:
        if pack not in {"lr", "tb"}:
            raise RuntimeError(f"{'DEFOM' if source == 'defom' else 'RAFT'} needs a side by side photo")
        left, right = split_eyes(rgb, pack, eye)
        if estimator is not None:
            left = fit_rgb(left)
            right = fit_rgb(right)
            if not measure:
                return left, _blank_depth(left)
            return left, estimator(left, right)
        if source == "defom":
            from app.services.defom import defom_depth

            match = defom_depth
        else:
            match = raft_depth
        if vr180_eye(left) and vr180_eye(right):
            # The match reads detail the 960 preview would have thrown away.
            left = fit_rgb(left, 1600)
            right = fit_rgb(right, 1600)
            shown = fit_rgb(left, 960)
            if not measure:
                return shown, _blank_depth(shown)
            depth = match(left, right, _raft_view(session, photo))
            if depth.shape[:2] != shown.shape[:2]:
                import cv2

                depth = cv2.resize(depth, (shown.shape[1], shown.shape[0]), interpolation=cv2.INTER_AREA)
            return shown, depth.astype("float32")
        left = fit_rgb(left)
        right = fit_rgb(right)
        if not measure:
            return left, _blank_depth(left)
        return left, match(left, right)
    viewed = fit_rgb(crop_eye(rgb, pack, eye) if pack else rgb)
    if not measure:
        return viewed, _blank_depth(viewed)
    return viewed, _estimate(session, settings, photo, viewed, estimator)


def _blank_depth(rgb):
    import numpy as np

    return np.zeros(rgb.shape[:2], np.float32)


def _raft_view(session: Session, photo: Photo) -> dict:
    """The flat frame RAFT should match, including the quilt's side margin."""

    import math

    from app.services.decks import preset_layout
    from app.services.settings_store import get_value

    preset_key = "video_preset" if photo.media_type == "video" else "output_preset"
    layout = preset_layout(str(get_value(session, preset_key)))
    from app.services.depth_regions import largest_reach, regions_of

    reach = largest_reach(
        0.0 if bool(getattr(photo, "auto_focus", False)) else float(photo.focus),
        float(photo.depth_scale),
        float(getattr(photo, "depth_ease", 0) or 0),
        regions_of(photo),
    )
    return {
        "fit_mode": photo.fit_mode or "cover",
        "pan_x": float(photo.pan_x),
        "pan_y": float(photo.pan_y),
        "zoom": float(photo.zoom or 1),
        "roll": float(getattr(photo, "view_roll", 0) or 0),
        "tile_w": int(layout["tile_width"]),
        "tile_h": int(layout["tile_height"]),
        "margin": int(math.ceil(reach)),
    }


def _estimate(session: Session, settings: Settings, photo, rgb, estimator):
    from app.services.settings_store import depth_model_for

    if estimator is not None:
        return estimator(rgb)
    from app.services.depth import estimate

    model_name = depth_model_for(session, photo)
    try:
        return estimate(rgb, model_name, settings.model_dir)
    except ModuleNotFoundError as exc:
        raise RuntimeError("Depth Anything needs the depth extra. Install server[depth].") from exc


def _run_video_still(session: Session, settings: Settings, job: Job, photo: Photo, estimator) -> None:
    """Depth of the first clipped frame, so the editor can be framed before the long render."""

    from PIL import Image

    from app.services.depth import load_upright_rgb
    from app.services.settings_store import get_value
    from app.services.video import VideoError, extract_still

    folder = photo_dir(settings, photo.id)
    still = folder / "frame.jpg"
    try:
        extract_still(settings, Path(photo.source_path), still, float(photo.clip_start or 0), int(photo.video_rotation or 0))
    except VideoError as exc:
        raise RuntimeError(str(exc)) from exc
    rgb, depth = _estimate_view(session, settings, photo, load_upright_rgb(str(still)), estimator)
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
    ease = float(get_value(session, "default_video_depth_ease"))
    # The first frame picks a focus and depth. Later saves keep what the user set.
    if not already_framed:
        photo.focus = subject_focus(depth)
        photo.depth_scale = scale
        photo.depth_ease = ease
    photo.suggested_depth_scale = scale
    write_thumbnail(rgb, photo, thumb)
    photo.thumb_path = str(thumb)
    photo.depth_status = "done"
    photo.video_status = photo.video_status or "pending"
    refresh_hash(photo)
    job.message = "First frame ready"
    session.commit()


def video_calibration(session: Session, device_id: int | None):
    """The selected device's visual.json. Missing and invalid files use the built-in weave."""

    from app.models import Device
    from app.services.lenticular import parse_calibration

    if not device_id:
        return None
    device = session.get(Device, device_id)
    if device is None:
        return None
    return parse_calibration(device.calibration_json)


def _run_video(session: Session, settings: Settings, job: Job, estimator) -> None:
    """Quilt each remaining frame into an H.264 file, pausing when a photo is waiting."""

    import json

    from app.services.decks import preset_layout, quilt_sidecar
    from app.services.lenticular import weave_panel
    from app.services.quilt import render_arrays
    from app.services.settings_store import get_value
    from app.services.video import (
        VideoError,
        as_rgb,
        attach_source_audio,
        blend_depth,
        clear_parts,
        close_process,
        concat_parts,
        default_depth_stride,
        depth_span,
        frame_total,
        open_decoder,
        open_encoder,
        park_decoder,
        part_paths,
        probe_duration,
        read_frame,
        read_indexed_frame,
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
    calibration = video_calibration(session, job.device_id)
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
    stride = 1
    if bool(getattr(photo, "depth_interpolate", False)):
        stored = getattr(photo, "depth_stride", None)
        stride = min(max(int(stored if stored else default_depth_stride(fps)), 1), 240)
    depth_cache: dict[int, object] = {}
    source = Path(photo.source_path)
    rotation = int(photo.video_rotation or 0)
    from app.services.keyframes import frame_stand_in, parsed_keyframes

    tracks = parsed_keyframes(photo) if photo.keyframes_enabled else []
    from app.services.godepth_weave import color_window, fast_eligible, fast_model, weave_godepth, window_depth
    from app.services.settings_store import depth_model_for

    depth_model = depth_model_for(session, photo)
    godepth_video = fast_model(depth_model)

    def frame_view(frame_index: int):
        if not tracks:
            return photo, list(photo.layers)
        moment = start + frame_index / max(fps, 1)
        return frame_stand_in(photo, list(photo.layers), tracks, moment)

    measure_calls = 0
    measure_seconds = 0.0
    blend_frames = 0
    blend_seconds = 0.0

    def cached_depth(frame_index: int, full):
        nonlocal measure_calls, measure_seconds
        found = depth_cache.get(frame_index)
        if found is not None:
            return found
        if full is None:
            full = read_indexed_frame(settings, source, start, end, rotation, fps, frame_index, width, height)
            if full is None:
                return None
        began = time.monotonic()
        view, layers = frame_view(frame_index)
        if godepth_video and fast_eligible(view, layers):
            measured = window_depth(color_window(view, full), depth_model)
        else:
            _shown, measured = _estimate_view(session, settings, view, full, estimator)
        measure_calls += 1
        measure_seconds += time.monotonic() - began
        depth_cache[frame_index] = measured
        return measured

    def progress(now: float) -> str:
        remaining = None
        if stride > 1:
            remaining = _blend_remaining(
                measure_calls,
                measure_seconds,
                blend_frames,
                blend_seconds,
                _pending_depth_calls(index, total, stride, set(depth_cache)),
                total - index,
            )
        return _frame_progress(index, total, started, wrote, now, remaining)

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
            full = as_rgb(raw, width, height)
            frame_started = time.monotonic()
            blended = False
            view, view_layers = frame_view(index)
            use_fast = godepth_video and fast_eligible(view, view_layers)
            window = color_window(view, full) if use_fast else None
            quilt = None
            if window is not None and stride <= 1:
                began = time.monotonic()
                depth = window_depth(window, depth_model)
                measure_calls += 1
                measure_seconds += time.monotonic() - began
                quilt = weave_godepth(view, window, depth, calibration, int(layout["tile_width"]))
            elif window is not None:
                key, nxt = depth_span(index, total, stride)
                blended = index != key and index != nxt
                for stale in [item for item in depth_cache if item != key and item != nxt]:
                    del depth_cache[stale]
                near = cached_depth(key, full if index == key else None)
                far = near if nxt == key else cached_depth(nxt, full if index == nxt else None)
                if near is None:
                    raise RuntimeError("ffmpeg skipped a frame")
                if far is None:
                    far = near
                depth = blend_depth(near, far, index, key, nxt)
                if depth.shape[:2] == window.shape[:2]:
                    quilt = weave_godepth(view, window, depth, calibration, int(layout["tile_width"]))
            if quilt is None:
                if stride <= 1:
                    rgb, depth = _estimate_view(session, settings, view, full, estimator)
                else:
                    key, nxt = depth_span(index, total, stride)
                    blended = index != key and index != nxt
                    for stale in [item for item in depth_cache if item != key and item != nxt]:
                        del depth_cache[stale]
                    rgb, _skipped = _estimate_view(session, settings, view, full, estimator, measure=False)
                    near = cached_depth(key, full if index == key else None)
                    far = near if nxt == key else cached_depth(nxt, full if index == nxt else None)
                    if near is None:
                        raise RuntimeError("ffmpeg skipped a frame")
                    if far is None:
                        far = near
                    depth = blend_depth(near, far, index, key, nxt)
                    if depth.shape[:2] != rgb.shape[:2]:
                        import cv2

                        depth = cv2.resize(depth, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
                quilt = weave_panel(
                    render_arrays(view, view_layers, preset, rgb, depth),
                    int(layout["columns"]),
                    int(layout["rows"]),
                    calibration,
                )
            if encoder is None:
                encoder = open_encoder(settings, part, int(quilt.shape[1]), int(quilt.shape[0]), fps, crf)
            if encoder.stdin is None:
                raise RuntimeError("ffmpeg encoder closed")
            encoder.stdin.write(np_bytes(quilt))
            finished = time.monotonic()
            if blended:
                blend_frames += 1
                blend_seconds += finished - frame_started
            index += 1
            wrote += 1
            if _db_status(session, job.id) == "cancelled":
                raise JobCancelled
            job.message = progress(finished)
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
            job.message = progress(time.monotonic())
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
                float(photo.audio_gain_db if photo.audio_gain_db is not None else -25),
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
        photo.rendered_at = datetime.now(timezone.utc)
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


def _pending_depth_calls(index: int, total: int, stride: int, cached: set[int]) -> int:
    """Height maps still to compute. Maps already stored for this span are not counted."""

    if index >= total:
        return 0
    if stride <= 1:
        return total - index
    from app.services.video import depth_span

    pending = 0
    cursor = depth_span(index, total, stride)[0]
    seen = 0
    while seen <= total:
        seen += 1
        if cursor not in cached:
            pending += 1
        if cursor >= total - 1:
            break
        nxt = min(cursor + stride, total - 1)
        if nxt == cursor:
            break
        cursor = nxt
    return pending


def _blend_remaining(
    measure_calls: int,
    measure_seconds: float,
    blend_frames: int,
    blend_seconds: float,
    pending_calls: int,
    frames_left: int,
) -> float | None:
    """Time left once a skipped frame has proved the in-between frames are cheap.

    The height-map time is charged only to the maps still to build. Blended frames
    use the time those skips actually took.
    """

    if blend_frames <= 0 or measure_calls <= 0 or frames_left <= 0:
        return None
    return (measure_seconds / measure_calls) * pending_calls + (blend_seconds / blend_frames) * frames_left


def _frame_progress(index: int, total: int, started: float, wrote: int, now: float, remaining: float | None = None) -> str:
    """Frame count plus a remaining estimate from the average time per frame so far."""

    message = f"Frame {index} of {total}"
    if wrote <= 0 or index >= total:
        return message
    if remaining is None:
        elapsed = now - started
        if elapsed <= 0:
            return message
        remaining = (elapsed / wrote) * (total - index)
    if remaining <= 0:
        return message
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
