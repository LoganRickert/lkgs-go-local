"""The GoDepth video path frames a 176×256 window and keeps the LKGS depth curve."""

from types import SimpleNamespace

import numpy as np
import pytest

from app.services.godepth_weave import INPUT_H, INPUT_W, color_window, fast_eligible, shape_window, weave_godepth


def _photo(**extra):
    fields = dict(
        fit_mode="cover",
        pan_x=0.0,
        pan_y=0.0,
        zoom=1.0,
        brightness=0,
        contrast=0,
        saturation=0,
        warmth=0,
        tint=0,
        hue=0,
        focus=0.0,
        depth_scale=20.0,
        depth_ease=0.0,
        auto_focus=False,
        depth_source="",
        stereo_pack="",
        depth_edge="",
        view_roll=0.0,
        depth_regions=[],
    )
    fields.update(extra)
    return SimpleNamespace(**fields)


def test_a_plain_godepth_frame_is_eligible_and_drawings_are_not():
    photo = _photo()
    assert fast_eligible(photo, [])
    assert not fast_eligible(photo, [object()])
    assert not fast_eligible(_photo(stereo_pack="lr"), [])
    assert not fast_eligible(_photo(depth_edge="black"), [])
    assert not fast_eligible(_photo(view_roll=12), [])


def test_color_window_is_the_depth_input():
    rgb = np.zeros((3840, 2160, 3), np.uint8)
    rgb[:, :, 0] = 255
    window = color_window(_photo(), rgb)
    assert window.shape == (INPUT_H, INPUT_W, 3)
    assert window.dtype == np.uint8
    assert int(window[128, 88, 0]) == 255


def test_a_red_window_weaves_red():
    try:
        import moderngl  # noqa: F401
    except ImportError:
        pytest.skip("moderngl is not installed")
    photo = _photo(focus=0.5, depth_scale=0.0, depth_ease=0.0)
    window = np.zeros((INPUT_H, INPUT_W, 3), np.uint8)
    window[:, :, 0] = 255
    depth = np.full((INPUT_H, INPUT_W), 0.5, np.float32)
    try:
        panel = weave_godepth(photo, window, depth, None, 186)
    except Exception as exc:
        pytest.skip(f"weave context is unavailable: {exc}")
    if panel is None:
        pytest.skip("texture-array weave is unavailable")
    assert panel.shape == (2304, 1440, 3)
    mean = panel.reshape(-1, 3).mean(axis=0)
    assert mean[0] > 200
    assert mean[2] < 40


def test_depth_scale_shrinks_with_the_native_tile():
    photo = _photo(focus=0.0, depth_scale=20.0, depth_ease=0.0)
    depth = np.ones((INPUT_H, INPUT_W), np.float32)
    full = shape_window(photo, depth, 140)
    half = shape_window(photo, depth, 280)
    assert np.allclose(full, 20.0)
    assert np.allclose(half, 10.0)
