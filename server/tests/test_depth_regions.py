"""Depth layers: overlap priority, an unchanged full frame, and keyframe sampling."""

import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
from types import SimpleNamespace

from app.main import create_app
from app.models import DepthRegion, Layer, Photo
from app.services.depth_regions import apply_local_depth, apply_own_depth, parameter_maps
from app.services.hashing import settings_hash, settings_payload
from app.services.keyframes import sample_regions
from app.services.layers import paint_layers_on_views
from app.services.quilt import shape_disparity


def _png() -> bytes:
    image = Image.new("RGB", (80, 120), (20, 40, 80))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_no_added_layer_keeps_the_hash_and_the_linear_curve():
    app = create_app()
    session = app.state.session_factory()
    photo = Photo(title="Plain", media_type="photo", focus=0.4, depth_scale=12, depth_ease=0)
    session.add(photo)
    session.commit()
    payload = settings_payload(photo, [])
    assert "depth_regions" not in payload
    first = settings_hash(photo, [])
    session.commit()
    assert settings_hash(photo, []) == first
    depth = np.array([0.0, 0.4, 1.0], np.float32)
    same = shape_disparity(depth, 0.4, 12, 0)
    assert abs(float(same[2]) - 7.2) < 1e-3
    session.close()


def test_a_later_layer_wins_where_the_boxes_overlap():
    first = SimpleNamespace(x=0, y=0, w=1, h=1, focus=0.0, depth_scale=10.0, depth_ease=0.0)
    second = SimpleNamespace(x=0.5, y=0, w=0.5, h=1, focus=0.0, depth_scale=20.0, depth_ease=0.0)
    depth = np.ones((4, 8), np.float32)
    focus, scale, ease = parameter_maps(4, 8, 0.0, 0.0, 0.0, [first, second], 0, 8)
    shaped = shape_disparity(depth, focus, scale, ease)
    assert abs(float(shaped[0, 0]) - 10) < 1e-3
    assert abs(float(shaped[0, 7]) - 20) < 1e-3
    assert float(scale[0, 3]) == 10
    assert float(scale[0, 4]) == 20


def test_a_drawing_shifts_with_the_depth_layer_under_each_pixel():
    color = np.full((4, 8, 3), 255, np.uint8)
    depth = np.ones((4, 8), np.float32)
    box = Layer(kind="rect", color="#ff0000", opacity=1, x=0.5, y=0, w=0.5, h=1, depth=1, enabled=True, thickness=0)
    focus = np.zeros((4, 8), np.float32)
    scale = np.zeros((4, 8), np.float32)
    scale[:, 4:] = 4
    ease = np.zeros((4, 8), np.float32)
    views = paint_layers_on_views([color, color.copy(), color.copy()], depth, [box], focus, scale, ease)
    assert int(views[1][0, 6, 0]) > 200
    assert int(views[1][0, 6, 1]) < 30
    assert int(views[2][0, 2, 0]) > 200
    assert int(views[2][0, 2, 1]) < 30
    assert int(views[2][0, 6, 1]) > 200


def test_a_depth_layer_number_blends_between_saved_steps():
    region = SimpleNamespace(id=3, x=0, y=0, w=1, h=0.5, focus=0.2, depth_scale=10, depth_ease=0)
    tracks = [
        {"time": 0, "regions": {"3": {"focus": 0.2}}},
        {"time": 2, "regions": {"3": {"focus": 0.8}}},
    ]
    values = sample_regions([region], tracks, 1)
    assert abs(values[3]["focus"] - 0.5) < 1e-6


def test_saving_a_depth_layer_round_trips_and_changes_the_hash():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("still.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    before = uploaded.json()[0]["settings_hash"]
    assert uploaded.json()[0]["depth_regions"] == []
    saved = client.patch(
        f"/api/photos/{photo_id}",
        json={
            "depth_regions": [
                {"x": 0, "y": 0, "w": 1, "h": 0.4, "focus": 0.2, "depth_scale": 30, "depth_ease": 0},
                {"x": 0, "y": 0.6, "w": 1, "h": 0.4, "focus": 0.8, "depth_scale": 80, "depth_ease": 0.5},
            ]
        },
    )
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["settings_hash"] != before
    assert [round(row["focus"], 2) for row in body["depth_regions"]] == [0.2, 0.8]
    assert body["depth_regions"][0]["own_depth"] is False
    assert body["depth_regions"][0]["local_depth"] is False
    top_id = body["depth_regions"][0]["id"]
    bound = client.patch(
        f"/api/photos/{photo_id}",
        json={
            "keyframes_enabled": True,
            "keyframes": [{"time": 1, "framing": {}, "layers": {}, "regions": {"index:1": {"focus": 0.15}}}],
            "depth_regions": body["depth_regions"],
        },
    )
    assert bound.status_code == 200, bound.text
    regions = bound.json()["depth_regions"]
    assert regions[0]["id"] == top_id
    bottom_id = regions[1]["id"]
    assert bound.json()["keyframes"][0]["regions"][str(bottom_id)]["focus"] == 0.15


def test_own_depth_off_keeps_the_hash_and_on_changes_it():
    app = create_app()
    session = app.state.session_factory()
    photo = Photo(title="Banner", media_type="photo", focus=0.4, depth_scale=12)
    session.add(photo)
    session.flush()
    region = DepthRegion(photo_id=photo.id, sort_order=0, x=0, y=0, w=1, h=0.4, focus=0.2, depth_scale=30, depth_ease=0, own_depth=False)
    session.add(region)
    session.commit()
    session.refresh(photo)
    plain = settings_hash(photo, [])
    assert "own_depth" not in str(settings_payload(photo, []))
    region.own_depth = True
    session.commit()
    session.refresh(photo)
    assert settings_hash(photo, []) != plain
    assert settings_payload(photo, [])["depth_regions"][0]["own_depth"] is True
    region.own_depth = False
    session.commit()
    session.refresh(photo)
    assert settings_hash(photo, []) == plain
    region.local_depth = True
    session.commit()
    session.refresh(photo)
    assert settings_hash(photo, []) != plain
    item = settings_payload(photo, [])["depth_regions"][0]
    assert item["local_depth"] is True
    assert "own_depth" not in item
    region.local_depth = False
    session.commit()
    session.refresh(photo)
    assert settings_hash(photo, []) == plain
    session.close()


def test_local_depth_stretches_only_the_box():
    depth = np.full((110, 60), 0.8, np.float32)
    depth[:55] = np.linspace(0.2, 0.4, 55, dtype=np.float32)[:, None]
    photo = SimpleNamespace(fit_mode="width", pan_x=0, pan_y=0, zoom=1, view_roll=0, depth_regions=[])
    assert apply_local_depth(depth, photo) is depth
    photo.depth_regions = [SimpleNamespace(x=0, y=0, w=1, h=0.5, local_depth=True)]
    painted = apply_local_depth(depth, photo)
    assert float(painted[0, 0]) < 0.05
    assert float(painted[54, 0]) > 0.95
    assert abs(float(painted[80, 0]) - 0.8) < 1e-6
    assert abs(float(depth[0, 0]) - 0.2) < 1e-6
    flat = np.full((110, 60), 0.5, np.float32)
    kept = apply_local_depth(flat, photo)
    assert abs(float(kept[10, 10]) - 0.5) < 1e-6


def test_own_depth_replaces_only_the_box_and_a_later_box_wins():
    color = np.zeros((110, 60, 3), np.uint8)
    depth = np.full((110, 60), 0.1, np.float32)
    photo = SimpleNamespace(fit_mode="width", pan_x=0, pan_y=0, zoom=1, view_roll=0, depth_source="", depth_regions=[])
    untouched = apply_own_depth(color, depth, photo, lambda _crop: np.ones((1, 1), np.float32))
    assert untouched is depth

    top = SimpleNamespace(x=0, y=0, w=1, h=0.5, own_depth=True)
    photo.depth_regions = [top]

    def flat(crop):
        return np.full(crop.shape[:2], 0.8, np.float32)

    painted = apply_own_depth(color, depth, photo, flat)
    assert abs(float(painted[0, 0]) - 0.8) < 1e-3
    assert abs(float(painted[54, 30]) - 0.8) < 1e-3
    assert abs(float(painted[55, 0]) - 0.1) < 1e-3
    assert abs(float(depth[0, 0]) - 0.1) < 1e-3

    right = SimpleNamespace(x=0.5, y=0, w=0.5, h=1, own_depth=True)
    photo.depth_regions = [top, right]

    def by_width(crop):
        return np.full(crop.shape[:2], 0.9 if crop.shape[1] < 50 else 0.2, np.float32)

    stacked = apply_own_depth(color, depth, photo, by_width)
    assert abs(float(stacked[10, 5]) - 0.2) < 1e-3
    assert abs(float(stacked[10, 40]) - 0.9) < 1e-3
    assert abs(float(stacked[80, 5]) - 0.1) < 1e-3

    photo.depth_source = "defom"
    skipped = apply_own_depth(color, depth, photo, flat)
    assert skipped is depth
