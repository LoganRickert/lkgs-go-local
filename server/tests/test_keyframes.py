"""Keyframe sampling, save, and the lazy frame endpoint."""

import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
from types import SimpleNamespace

from app.main import create_app
from app.models import Keyframe, Photo
from app.services.hashing import settings_hash
from app.services.keyframes import (
    LAYER_EXTRAS,
    apply_checked,
    earlier_time,
    frame_stand_in,
    sample_tracks,
    without_time,
)


def _png() -> bytes:
    image = Image.new("RGB", (80, 120), (20, 40, 80))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _photo(**values) -> Photo:
    photo = Photo(focus=0.9, zoom=1, pan_x=0, pan_y=0, view_roll=0, depth_scale=40, depth_ease=0)
    for name, value in values.items():
        setattr(photo, name, value)
    return photo


def _tracks(times: range | list[int]) -> list[dict]:
    return [{"time": float(item), "framing": {"focus": float(item)}, "layers": {}} for item in times]


def test_a_step_with_no_keyframe_inherits_the_previous_one():
    photo = _photo()
    tracks = [{"time": 0, "framing": {"focus": 0.2}, "layers": {}}]
    framing, _layers = sample_tracks(photo, [], tracks, 5)
    assert framing["focus"] == 0.2
    assert earlier_time(tracks, 5) == 0


def test_reset_removes_the_step_and_the_sample_falls_back():
    tracks = [{"time": 0, "framing": {"focus": 0.2}, "layers": {}}, {"time": 2, "framing": {"focus": 0.6}, "layers": {}}]
    kept = without_time(tracks, 2)
    framing, _layers = sample_tracks(_photo(), [], kept, 2)
    assert [row["time"] for row in kept] == [0]
    assert framing["focus"] == 0.2


def test_number_fields_blend_and_held_fields_stay_until_the_next_keyframe():
    layer = SimpleNamespace(
        id=7,
        kind="text",
        text="Start",
        font="dejavu-sans",
        font_size=0.08,
        align="left",
        bold=False,
        italic=False,
        x=0,
        y=0,
        w=0.2,
        h=0.2,
        rotation=0,
        opacity=1,
        depth=1,
        color="#000000",
        radius=0,
    )
    tracks = [
        {"time": 0, "framing": {"focus": 0.2}, "layers": {"7": {"text": "A", "bold": False, "font_size": 0.1}}},
        {"time": 4, "framing": {"focus": 0.8}, "layers": {"7": {"text": "B", "bold": True, "font_size": 0.3}}},
    ]
    framing, layers = sample_tracks(_photo(), [layer], tracks, 2)
    assert framing["focus"] == 0.5
    assert layers[7]["text"] == "A"
    assert layers[7]["bold"] is False
    assert abs(layers[7]["font_size"] - 0.2) < 1e-6


def test_a_render_sample_between_keyframes_uses_the_blended_focus_and_floors():
    photo = _photo()
    tracks = _tracks(range(6))
    assert earlier_time(tracks, 3.5) == 3
    view, _layers = frame_stand_in(photo, [], tracks, 3.5)
    assert abs(view.focus - 3.5) < 1e-6
    assert photo.focus == 0.9


def test_a_number_field_blends_from_the_default_on_the_previous_step():
    layer = SimpleNamespace(
        id=7,
        kind="text",
        text="Start",
        font="dejavu-sans",
        font_size=0.06,
        align="left",
        valign="top",
        bold=False,
        italic=False,
        x=0,
        y=0,
        w=0.2,
        h=0.2,
        rotation=0,
        opacity=1,
        depth=1,
        color="#000000",
        radius=0,
    )
    tracks = [
        {"time": 0, "framing": {}, "layers": {"7": {"text": "A"}}},
        {"time": 1, "framing": {}, "layers": {"7": {"font_size": 0.08}}},
        {"time": 2, "framing": {}, "layers": {"7": {"font_size": 0.1}}},
    ]
    _framing, layers = sample_tracks(_photo(), [layer], tracks, 0.5)
    assert abs(layers[7]["font_size"] - 0.07) < 1e-6
    held = [
        {"time": 0, "framing": {}, "layers": {"7": {"text": "A"}}},
        {"time": 1, "framing": {}, "layers": {"7": {"text": "A"}}},
        {"time": 2, "framing": {}, "layers": {"7": {"font_size": 0.1}}},
    ]
    _framing, early = sample_tracks(_photo(), [layer], held, 0.5)
    assert early[7]["font_size"] == 0.06
    _framing, gap = sample_tracks(_photo(), [layer], held, 1.5)
    assert abs(gap[7]["font_size"] - 0.08) < 1e-6


def test_a_time_before_the_first_keyframe_uses_the_video_defaults():
    framing, _layers = sample_tracks(_photo(), [], [{"time": 4, "framing": {"focus": 0.2}, "layers": {}}], 1)
    assert framing["focus"] == 0.9
    assert earlier_time([{"time": 4, "framing": {}, "layers": {}}], 1) is None


def test_apply_updates_only_saved_steps_in_that_direction():
    tracks = [
        {"time": 0, "framing": {"focus": 0.1}, "layers": {}},
        {"time": 2, "framing": {"focus": 0.2}, "layers": {}},
        {"time": 5, "framing": {"focus": 0.3}, "layers": {}},
    ]
    checked = {"framing": {"focus": 0.8}, "layers": {}}
    left = apply_checked(tracks, 2, checked, "left")
    right = apply_checked(tracks, 2, checked, "right")
    entire = apply_checked(tracks, 2, checked, "all")
    assert [row["framing"]["focus"] for row in left] == [0.8, 0.2, 0.3]
    assert [row["framing"]["focus"] for row in right] == [0.1, 0.2, 0.8]
    assert [row["framing"]["focus"] for row in entire] == [0.8, 0.2, 0.8]
    untouched = apply_checked(tracks, 3, checked, "all")
    assert [row["time"] for row in untouched] == [0, 2, 5]
    assert [row["framing"]["focus"] for row in untouched] == [0.8, 0.8, 0.8]
    mixed = [
        {"time": 0, "framing": {"focus": 0.1}, "layers": {"7": {"font_size": 0.08}}, "regions": {"5": {"focus": 0.2}}},
        {"time": 1, "framing": {"zoom": 2}, "layers": {"7": {"text": "A"}}, "regions": {}},
        {"time": 2, "framing": {"focus": 0.4}, "layers": {}, "regions": {"5": {"x": 0.1}}},
    ]
    copied = apply_checked(
        mixed,
        9,
        {"framing": {"focus": 0.8}, "layers": {"7": {"font_size": 0.2, "text": "B"}}, "regions": {"5": {"focus": 0.9}}},
        "all",
    )
    assert [row["time"] for row in copied] == [0, 1, 2]
    assert copied[0]["framing"]["focus"] == 0.8
    assert copied[0]["layers"]["7"] == {"font_size": 0.2}
    assert copied[0]["regions"]["5"]["focus"] == 0.9
    assert copied[1]["framing"] == {"zoom": 2}
    assert copied[1]["layers"]["7"] == {"text": "B"}
    assert "font_size" not in copied[1]["layers"]["7"]
    assert copied[1]["regions"] == {}
    assert "focus" not in copied[2]["regions"]["5"]
    assert copied[2]["framing"]["focus"] == 0.8


def test_a_kind_only_in_the_field_list_blends_and_holds():
    LAYER_EXTRAS["badge"] = (("label", "hold"), ("scale", "number"))
    try:
        layer = SimpleNamespace(
            id=1,
            kind="badge",
            label="Old",
            scale=1.0,
            x=0,
            y=0,
            w=1,
            h=1,
            rotation=0,
            opacity=1,
            depth=1,
            color="#ffffff",
        )
        tracks = [
            {"time": 0, "framing": {}, "layers": {"1": {"label": "A", "scale": 1}}},
            {"time": 2, "framing": {}, "layers": {"1": {"label": "B", "scale": 3}}},
        ]
        _framing, layers = sample_tracks(_photo(), [layer], tracks, 1)
        assert layers[1]["label"] == "A"
        assert layers[1]["scale"] == 2
    finally:
        del LAYER_EXTRAS["badge"]


def test_disabled_keyframes_do_not_change_the_hash():
    app = create_app()
    session = app.state.session_factory()
    photo = Photo(title="Hash", media_type="photo")
    session.add(photo)
    session.commit()
    first = settings_hash(photo, [])
    photo.keyframes.append(Keyframe(time_ms=0, time=0, framing_json='{"focus": 0.2}', layers_json="{}"))
    session.commit()
    assert settings_hash(photo, []) == first
    photo.keyframes_enabled = True
    session.commit()
    assert settings_hash(photo, []) != first
    session.close()


def test_saved_keyframes_survive_a_new_start_and_keep_layer_ids():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("clip.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    saved = client.patch(
        f"/api/photos/{photo_id}",
        json={
            "keyframes_enabled": True,
            "keyframe_interval": 1,
            "keyframes": [{"time": item, "framing": {"focus": item / 10}, "layers": {}} for item in range(6)],
            "layers": [{"kind": "text", "text": "Hello"}],
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert [row["time"] for row in body["keyframes"]] == list(range(6))
    layer_id = body["layers"][0]["id"]
    moved = client.patch(f"/api/photos/{photo_id}", json={"clip_start": 3.5})
    assert [row["time"] for row in moved.json()["keyframes"]] == list(range(6))
    again = client.patch(
        f"/api/photos/{photo_id}",
        json={
            "layers": [{"id": layer_id, "kind": "text", "text": "Hello"}],
            "keyframes": [{"time": 1, "framing": {}, "layers": {str(layer_id): {"text": "Later"}}}],
        },
    )
    assert again.status_code == 200, again.text
    assert again.json()["layers"][0]["id"] == layer_id
    assert again.json()["keyframes"][0]["layers"][str(layer_id)]["text"] == "Later"
    bound = client.patch(
        f"/api/photos/{photo_id}",
        json={
            "layers": [{"kind": "rect"}],
            "keyframes": [{"time": 2, "framing": {}, "layers": {"index:0": {"x": 0.4}}}],
        },
    )
    fresh_id = bound.json()["layers"][0]["id"]
    assert str(fresh_id) in bound.json()["keyframes"][0]["layers"]
    assert bound.json()["keyframes"][0]["layers"][str(fresh_id)]["x"] == 0.4


def test_a_lazy_frame_for_one_time_does_not_create_another(monkeypatch):
    calls: list[float] = []

    def fake_extract(_settings, _source, dest, start, _rotation):
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), (1, 2, 3)).save(dest, format="JPEG")
        calls.append(float(start))
        return (8, 8)

    def fake_estimate(_session, _settings, _photo, rgb, _estimator, measure=True):
        return rgb, np.zeros(rgb.shape[:2], np.float32)

    monkeypatch.setattr("app.services.video.extract_still", fake_extract)
    monkeypatch.setattr("app.services.jobs._estimate_view", fake_estimate)
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("clip.png", _png(), "image/png"))])
    photo_id = uploaded.json()[0]["id"]
    session = app.state.session_factory()
    photo = session.get(Photo, photo_id)
    assert photo is not None
    photo.media_type = "video"
    session.commit()
    session.close()
    image = client.get(f"/api/photos/{photo_id}/keyframe-still", params={"time": 1, "part": "image"})
    assert image.status_code == 200, image.text
    assert image.headers["content-type"].startswith("image/jpeg")
    depth = client.get(f"/api/photos/{photo_id}/keyframe-still", params={"time": 1, "part": "depth"})
    assert depth.status_code == 200, depth.text
    again = client.get(f"/api/photos/{photo_id}/keyframe-still", params={"time": 1, "part": "image"})
    assert again.status_code == 200
    assert calls == [1.0]
    from app.config import get_settings
    from app.services.library_store import photo_dir

    folder = photo_dir(get_settings(), photo_id) / "keyframes"
    names = sorted(path.name for path in folder.iterdir())
    assert names == ["1000.jpg", "1000.png"]


def test_auto_focus_holds_until_the_next_keyframe():
    photo = _photo(auto_focus=False)
    tracks = [
        {"time": 0, "framing": {"auto_focus": True, "focus": 0.2}, "layers": {}},
        {"time": 4, "framing": {"auto_focus": False, "focus": 0.8}, "layers": {}},
    ]
    midway, _layers = sample_tracks(photo, [], tracks, 2)
    assert midway["auto_focus"] is True
    assert midway["focus"] == 0.5
    later, _layers = sample_tracks(photo, [], tracks, 4)
    assert later["auto_focus"] is False
    view, _copies = frame_stand_in(photo, [], tracks, 2)
    assert view.auto_focus is True
    assert photo.auto_focus is False


def test_auto_focus_uses_the_subject_in_the_visible_tile():
    from app.services.quilt import _depth_shift

    depth = np.zeros((100, 80), np.float32)
    depth[18:50, 16:64] = 0.8
    photo = SimpleNamespace(focus=0.1, depth_scale=10.0, depth_ease=0.0, auto_focus=True)
    shaped, _jump, focus, _scale, _ease = _depth_shift(photo, depth, 0, 80)
    assert abs(focus - 0.8) < 1e-6
    assert abs(float(shaped[30, 30])) < 1e-5
    manual = SimpleNamespace(focus=0.1, depth_scale=10.0, depth_ease=0.0, auto_focus=False)
    _shaped, _jump, kept, _scale, _ease = _depth_shift(manual, depth, 0, 80)
    assert abs(kept - 0.1) < 1e-6
