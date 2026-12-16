"""Video settings, names, and a short ffmpeg render. No sample media from the repo."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.models import Job, Photo
from app.services.jobs import _blend_remaining, _frame_progress, _pending_depth_calls
from app.services.publish import _card_duration, _item_basename
from app.services.video import ffmpeg_ready, video_codec_args
from app.config import get_settings


def test_a_phone_spatial_track_is_not_the_soundtrack(monkeypatch):
    from app.services.video import audio_stream

    class Result:
        returncode = 0
        stdout = "1,unknown\n2,aac\n"

    monkeypatch.setattr("app.services.video.subprocess.run", lambda *args, **kwargs: Result())
    assert audio_stream(get_settings(), Path("clip.mov")) == 2

    Result.stdout = "1,unknown\n"
    assert audio_stream(get_settings(), Path("clip.mov")) is None


def test_default_frame_skip_is_a_quarter_of_the_frame_rate():
    from app.services.video import default_depth_stride

    assert default_depth_stride(24) == 6
    assert default_depth_stride(12) == 3
    assert default_depth_stride(1) == 1
    assert default_depth_stride(25) == 6
    assert default_depth_stride(4) == 1


def test_depth_samples_bracket_a_frame_and_blend():
    from app.services.video import blend_depth, depth_span

    assert depth_span(0, 100, 24) == (0, 24)
    assert depth_span(10, 100, 24) == (0, 24)
    assert depth_span(24, 100, 24) == (24, 48)
    assert depth_span(99, 100, 24) == (96, 99)
    assert depth_span(5, 20, 24) == (0, 19)
    assert depth_span(3, 10, 1) == (3, 3)
    start = np.zeros((2, 2), np.float32)
    end = np.ones((2, 2), np.float32)
    assert blend_depth(start, end, 0, 0, 4)[0, 0] == 0
    assert blend_depth(start, end, 4, 0, 4)[0, 0] == 1
    assert blend_depth(start, end, 2, 0, 4)[0, 0] == pytest.approx(0.5)


def test_a_quilt_frame_weaves_to_the_panel():
    from app.services.lenticular import PLAY_H, SCREEN_W, weave_panel

    sheet = np.zeros((12, 22, 3), np.uint8)
    sheet[:, :11] = (255, 0, 0)
    panel = weave_panel(sheet, 11, 6)
    assert panel.shape == (PLAY_H, SCREEN_W, 3)


def test_gpu_views_and_weave_match_the_cpu_path(monkeypatch):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("CUDA is not available")
    from app.services.lenticular import weave_panel
    from app.services.quilt import _render_forward_cpu
    from app.services.quilt_gpu import render_forward_gpu, weave_panel_gpu

    color = np.zeros((4, 20, 3), np.uint8)
    color[:, :10] = (180, 20, 20)
    color[:, 10:] = (20, 160, 40)
    disparity = np.zeros((4, 20), np.float32)
    disparity[:, :10] = 6
    for edge, jump in (("", 0.0), ("black", 5.0), ("background", 5.0)):
        cpu = _render_forward_cpu(color, disparity, 3, edge, jump)
        gpu = render_forward_gpu(color, disparity, 3, edge, jump)
        for left, right in zip(cpu, gpu, strict=True):
            assert np.array_equal(left, right)
    rng = np.random.default_rng(0)
    wide = rng.integers(0, 255, (24, 36, 3), dtype=np.uint8)
    depth = rng.random((24, 36), dtype=np.float32) * 12
    cpu = _render_forward_cpu(wide, depth, 5, "black", 4)
    gpu = render_forward_gpu(wide, depth, 5, "black", 4)
    for left, right in zip(cpu, gpu, strict=True):
        assert np.array_equal(left, right)
    sheet = rng.integers(0, 255, (36, 66, 3), dtype=np.uint8)
    monkeypatch.setenv("LKGS_GPU", "0")
    cpu_panel = weave_panel(sheet)
    monkeypatch.setenv("LKGS_GPU", "1")
    gpu_panel = weave_panel_gpu(sheet, 11, 6)
    assert int(np.abs(cpu_panel.astype(np.int16) - gpu_panel.astype(np.int16)).max()) <= 1


def test_turning_the_gpu_off_keeps_views_on_the_cpu(monkeypatch):
    monkeypatch.setenv("LKGS_GPU", "0")
    import app.services.quilt_gpu as quilt_gpu

    def refuse(*_args, **_kwargs):
        raise AssertionError("GPU view build ran")

    monkeypatch.setattr(quilt_gpu, "render_forward_gpu", refuse)
    from app.services.quilt import render_forward

    color = np.zeros((4, 8, 3), np.uint8)
    disparity = np.linspace(0, 3, 8, dtype=np.float32)[None, :].repeat(4, axis=0)
    assert render_forward(color, disparity, 3)[1].shape == color.shape


def test_device_video_is_x264_with_a_keyframe_every_second(monkeypatch):
    monkeypatch.setenv("LKGS_GPU", "1")
    args = video_codec_args(get_settings(), 23, 1440, 2304, 12)
    assert "h264_nvenc" not in args
    assert args[args.index("-c:v") + 1] == "libx264"
    assert args[args.index("-crf") + 1] == "23"
    assert args[args.index("-bf") + 1] == "0"
    assert args[args.index("-g") + 1] == "12"
    assert args[args.index("-keyint_min") + 1] == "12"


def test_a_tiny_frame_stays_on_x264(monkeypatch):
    monkeypatch.setenv("LKGS_GPU", "1")
    args = video_codec_args(get_settings(), 23, 64, 64, 24)
    assert args[1] == "libx264"
    assert args[args.index("-g") + 1] == "24"


def test_video_settings_default_to_2k_and_accept_4k():
    from app.models import Setting

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    # An earlier test can save these. Clearing them shows the defaults again.
    defaults = (
        "video_preset",
        "video_crf",
        "video_fps",
        "default_video_depth",
        "default_depth_ease",
        "default_video_depth_ease",
        "default_unique_on_device",
        "video_storage_bytes",
    )
    for key in defaults:
        row = session.get(Setting, key)
        if row is not None:
            session.delete(row)
    session.commit()
    session.close()
    settings = client.get("/api/settings")
    assert settings.status_code == 200, settings.text
    body = settings.json()
    assert body["video_preset"] == "2k"
    assert body["video_crf"] == 23
    assert body["video_fps"] == 24
    assert body["default_video_depth"] == 40
    assert body["default_depth_ease"] == 0
    assert body["default_video_depth_ease"] == 0
    assert body["default_unique_on_device"] is False
    assert body["video_storage_bytes"] == 10 * 1024 * 1024 * 1024
    import io

    from PIL import Image

    raw = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(raw, format="PNG")
    plain = client.post("/api/photos", files=[("files", ("dot.png", raw.getvalue(), "image/png"))])
    assert plain.status_code == 200, plain.text
    assert plain.json()[0]["unique_on_device"] is False
    turned = client.put("/api/settings", json={"default_unique_on_device": True})
    assert turned.status_code == 200, turned.text
    assert turned.json()["default_unique_on_device"] is True
    marked = client.post("/api/photos", files=[("files", ("dot.png", raw.getvalue(), "image/png"))])
    assert marked.status_code == 200, marked.text
    assert marked.json()[0]["unique_on_device"] is True
    saved = client.put("/api/settings", json={"video_preset": "4k", "video_crf": 18, "video_fps": 12})
    assert saved.status_code == 200, saved.text
    assert saved.json()["video_preset"] == "4k"
    assert saved.json()["video_crf"] == 18
    rejected = client.put("/api/settings", json={"video_preset": "8k"})
    assert rejected.status_code == 400


def test_playlist_names_count_photos_and_videos_apart():
    photos = [
        Photo(media_type="photo", quilt_path="a.jpg"),
        Photo(media_type="photo", quilt_path="b.jpg"),
        Photo(media_type="photo", quilt_path="c.jpg"),
        Photo(media_type="video", quilt_path="d.mp4"),
        Photo(media_type="video", quilt_path="e.mp4"),
        Photo(media_type="photo", quilt_path="f.jpg"),
        Photo(media_type="photo", quilt_path="g.jpg"),
    ]
    photo_number = 0
    video_number = 0
    names = []
    for photo in photos:
        name, photo_number, video_number = _item_basename(photo, photo_number, video_number)
        names.append(name)
    assert [name.split("_qs")[0] for name in names] == [
        "display_001",
        "display_002",
        "display_003",
        "display_video_01",
        "display_video_02",
        "display_004",
        "display_005",
    ]
    assert all(name.endswith("_qs11x6a0.56.jpg") or name.endswith("_qs11x6a0.56.mp4") for name in names)
    video = Photo(media_type="video", clip_start=1.5, clip_end=4)
    assert _card_duration(video, 10000, 8000) == 2500
    # 22 frames in 22 seconds, 231 still to go, is about 3 min 51 sec.
    assert _frame_progress(22, 253, 0.0, 22, 22.0) == "Frame 22 of 253, 3 min 51 sec left"
    assert _frame_progress(253, 253, 0.0, 253, 10.0) == "Frame 253 of 253"
    # Two height maps are done. The frames between them no longer count as height maps.
    assert _pending_depth_calls(4, 746, 140, {0, 140}) == 5
    assert _blend_remaining(0, 0.0, 3, 0.6, 5, 742) is None
    blended = _blend_remaining(2, 20.0, 3, 0.6, 5, 742)
    assert blended == pytest.approx(198.4)
    assert _frame_progress(4, 746, 0.0, 4, 21.0, blended) == "Frame 4 of 746, 3 min 18 sec left"


def test_a_video_over_the_storage_setting_is_refused():
    app = create_app()
    client = TestClient(app)
    client.put("/api/settings", json={"video_storage_bytes": 1024 * 1024 * 1024})
    refused = client.post("/api/uploads", json={"filename": "clip.mp4", "size": 2 * 1024 * 1024 * 1024})
    assert refused.status_code == 413, refused.text


@pytest.mark.skipif(not ffmpeg_ready(get_settings()), reason="ffmpeg is not installed")
def test_a_short_video_becomes_a_quilt_mp4(monkeypatch):
    # The fps filter can emit one frame fewer than duration * fps. Finish anyway.
    monkeypatch.setattr("app.services.video.frame_total", lambda start, end, fps: 9)
    app = create_app()
    client = TestClient(app)
    client.put("/api/settings", json={"video_preset": "1k", "video_fps": 4, "video_crf": 30})
    source = Path(app.state.settings.data_dir) / "tiny.mp4"
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=64x96:rate=4:duration=0.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100:duration=0.5",
            "-shortest",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(source),
        ],
        check=False,
    )
    assert completed.returncode == 0
    raw = source.read_bytes()
    started = client.post("/api/uploads", json={"filename": "tiny.mp4", "size": len(raw)})
    assert started.status_code == 200, started.text
    upload_id = started.json()["id"]
    chunk = client.put(f"/api/uploads/{upload_id}/chunks/0", content=raw)
    assert chunk.status_code == 200, chunk.text
    finished = client.post(f"/api/uploads/{upload_id}/complete", json={"start": 0, "end": 0.5, "rotation": 0})
    assert finished.status_code == 200, finished.text
    photo = finished.json()
    assert photo["media_type"] == "video"
    assert photo["audio_gain_db"] == -25
    assert photo["depth_stride"] == 1
    assert photo["depth_status"] == "queued"

    from app.models import Job
    from sqlalchemy import select

    def flat(rgb):
        return np.full(rgb.shape[:2], 0.4, dtype=np.float32)

    session = app.state.session_factory()
    try:
        depth_job = session.scalar(select(Job).where(Job.photo_id == photo["id"], Job.kind == "depth"))
        from app.services.jobs import JobPaused, _run_depth, _run_video

        _run_depth(session, app.state.settings, depth_job, flat)
        ready = client.get(f"/api/photos/{photo['id']}")
        assert ready.json()["depth_status"] == "done"
        assert ready.json()["portrait_url"]
        rendered = client.post(f"/api/photos/{photo['id']}/render")
        assert rendered.status_code == 200, rendered.text
        video_job = session.scalar(select(Job).where(Job.photo_id == photo["id"], Job.kind == "video", Job.status == "queued"))
        for _ in range(8):
            try:
                _run_video(session, app.state.settings, video_job, flat)
                break
            except JobPaused:
                session.refresh(video_job)
        else:
            raise AssertionError("video render did not finish")
        video_job.status = "done"
        session.commit()
    finally:
        session.close()
    done = client.get(f"/api/photos/{photo['id']}")
    assert done.json()["video_status"] == "done"
    assert done.json()["has_quilt"] is True
    quilt = client.get(f"/api/photos/{photo['id']}/quilt")
    assert quilt.status_code == 200, quilt.text
    assert quilt.content[:8] != b""
    assert len(quilt.content) > 1000
    assert quilt.headers["content-type"].startswith("video/mp4")
    assert quilt.headers["content-disposition"].endswith('.mp4"')
    quilt_path = Path(app.state.settings.library_dir) / str(photo["id"]) / "quilt.mp4"
    audio = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type,sample_rate",
            "-of",
            "csv=p=0",
            str(quilt_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert audio.returncode == 0
    assert "audio" in audio.stdout
    assert "48000" in audio.stdout
    before = quilt_path.stat().st_mtime
    louder = client.post(f"/api/photos/{photo['id']}/audio", json={"audio_gain_db": 6})
    assert louder.status_code == 200, louder.text
    assert louder.json()["audio_gain_db"] == 6
    assert quilt_path.is_file()
    assert quilt_path.stat().st_mtime >= before
    again = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type",
            "-of",
            "csv=p=0",
            str(quilt_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert again.returncode == 0
    assert "video" in again.stdout
    assert "audio" in again.stdout
    missing = client.post("/api/photos/999999/audio", json={"audio_gain_db": 0})
    assert missing.status_code == 404


def _visual(center: float = 0.2) -> dict:
    return {
        "serial": "LKG-E10001",
        "pitch": {"value": 80.7},
        "slope": {"value": -6.6},
        "center": {"value": center},
        "DPI": {"value": 491},
        "screenW": {"value": 1440},
        "screenH": {"value": 2560},
        "invView": {"value": 1},
        "flipImageX": {"value": 0},
        "flipImageY": {"value": 0},
        "flipSubp": {"value": 0},
    }


def test_a_device_calibration_changes_the_weave(monkeypatch):
    import json

    from app.services.lenticular import PLAY_H, SCREEN_W, parse_calibration, weave_panel

    monkeypatch.setenv("LKGS_GPU", "0")
    sheet = np.zeros((12, 22, 3), np.uint8)
    sheet[:, :11] = (255, 0, 0)
    sheet[:, 11:] = (0, 0, 255)
    plain = weave_panel(sheet, 11, 6)
    custom = parse_calibration(_visual(0.05))
    assert custom is not None
    baked = weave_panel(sheet, 11, 6, custom)
    assert baked.shape == (PLAY_H, SCREEN_W, 3)
    assert not np.array_equal(plain, baked)
    assert parse_calibration({"screenW": {"value": 100}, "screenH": {"value": 2560}}) is None
    assert parse_calibration("{") is None
    assert json.loads(json.dumps(_visual()))["serial"] == "LKG-E10001"


def test_calibration_upload_and_a_job_without_a_device():
    import json

    from app.models import Device, Job, Photo
    from app.services.jobs import video_calibration

    app = create_app()
    client = TestClient(app)
    created = client.post("/api/devices", json={"ip": "10.0.0.4"})
    assert created.status_code == 200, created.text
    device_id = created.json()["id"]
    assert created.json()["calibration_serial"] is None
    session = app.state.session_factory()
    assert video_calibration(session, None) is None
    assert video_calibration(session, device_id) is None
    refused = client.post(
        f"/api/devices/{device_id}/calibration",
        files={"file": ("visual.json", b"{}", "application/json")},
    )
    assert refused.status_code == 400, refused.text
    stored = client.post(
        f"/api/devices/{device_id}/calibration",
        files={"file": ("visual.json", json.dumps(_visual()).encode(), "application/json")},
    )
    assert stored.status_code == 200, stored.text
    assert stored.json()["calibration_serial"] == "LKG-E10001"
    session.expire_all()
    loaded = video_calibration(session, device_id)
    assert loaded is not None
    assert loaded.center == 0.2
    missing = video_calibration(session, None)
    assert missing is None
    device = session.get(Device, device_id)
    assert device is not None
    device.calibration_json = "{"
    session.commit()
    assert video_calibration(session, device_id) is None
    cleared = client.delete(f"/api/devices/{device_id}/calibration")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["calibration_serial"] is None
    clip = Photo(title="Clip", media_type="video", depth_status="done")
    session.add(clip)
    session.commit()
    bare = client.post(f"/api/photos/{clip.id}/render")
    assert bare.status_code == 200, bare.text
    session.expire_all()
    bare_job = session.get(Job, bare.json()["job_id"])
    assert bare_job is not None
    assert bare_job.device_id is None
    aimed = client.post(f"/api/photos/{clip.id}/render", json={"device_id": device_id})
    assert aimed.status_code == 200, aimed.text
    session.expire_all()
    aimed_job = session.get(Job, aimed.json()["job_id"])
    assert aimed_job is not None
    assert aimed_job.device_id == device_id
    session.close()
