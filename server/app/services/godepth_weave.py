"""GoDepth video frames: 176×256 window, unsorted 66-view splat, texture-array weave.

The quilt path still runs for photos, stereo, drawings, and depth boxes. A plain
GoDepth video skips the fitted frame and the large quilt. Disparity stays on the
LKGS curve. The gain scales that curve onto the 140-wide tile.
"""

from __future__ import annotations

import logging
import math
import os
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

from app.services.lenticular import PLAY_H, SCREEN_W, WeaveCalibration, _BUILTIN

INPUT_W = 176
INPUT_H = 256
TILE_W = 140
MARGIN = (INPUT_W - TILE_W) // 2
_GODEPTH = {"godepth_v2", "godepth_v2m"}
_LOG = logging.getLogger(__name__)
_FAST = None
_WEAVER = None
_WEAVER_KEY = None
_WEAVE_FAILED = False


def fast_model(model_name: str) -> bool:
    return model_name in _GODEPTH


def fast_eligible(photo, layers) -> bool:
    """True when this frame can skip the large quilt.

    Drawings, depth boxes, stereo, roll, and edge fill stay on the quilt path.
    """

    if layers:
        return False
    from app.services.depth_regions import regions_of

    if regions_of(photo):
        return False
    if (getattr(photo, "depth_source", "") or "") in {"raft", "defom"}:
        return False
    if getattr(photo, "stereo_pack", "") or "":
        return False
    if getattr(photo, "depth_edge", "") in {"black", "background"}:
        return False
    if abs(float(getattr(photo, "view_roll", 0) or 0)) >= 0.05:
        return False
    return True


def color_window(photo, rgb: np.ndarray) -> np.ndarray:
    """Frame one source into the 176×256 depth window, with 18 pixels of side context."""

    from app.services.framing import frame_placement
    from app.services.grade import grade_rgb
    from app.services.quilt import _oversample_sides

    placement = frame_placement(
        int(rgb.shape[1]),
        int(rgb.shape[0]),
        getattr(photo, "fit_mode", None) or "cover",
        float(getattr(photo, "pan_x", 0) or 0),
        float(getattr(photo, "pan_y", 0) or 0),
        float(getattr(photo, "zoom", 1) or 1),
        TILE_W,
        INPUT_H,
    )
    dummy = np.zeros(rgb.shape[:2], np.float32)
    wide, _ignored, origin = _oversample_sides(rgb, dummy, placement, TILE_W, INPUT_H, MARGIN)
    window = np.zeros((INPUT_H, INPUT_W, 3), np.uint8)
    visible = wide[:, int(origin) : int(origin) + TILE_W]
    if visible.shape[0] != INPUT_H or visible.shape[1] != TILE_W:
        visible = cv2.resize(visible, (TILE_W, INPUT_H), interpolation=cv2.INTER_AREA)
    window[:, MARGIN : MARGIN + TILE_W] = visible
    left_have = min(int(origin), MARGIN)
    if left_have > 0:
        window[:, MARGIN - left_have : MARGIN] = wide[:, int(origin) - left_have : int(origin)]
    right_from = int(origin) + TILE_W
    right_have = min(int(wide.shape[1]) - right_from, MARGIN)
    if right_have > 0:
        window[:, MARGIN + TILE_W : MARGIN + TILE_W + right_have] = wide[:, right_from : right_from + right_have]
    if left_have < MARGIN:
        window[:, : MARGIN - left_have] = window[:, MARGIN - left_have : MARGIN - left_have + 1]
    if right_have < MARGIN:
        edge = MARGIN + TILE_W + max(right_have, 0) - 1
        window[:, MARGIN + TILE_W + max(right_have, 0) :] = window[:, edge : edge + 1]
    return grade_rgb(
        window,
        getattr(photo, "brightness", 0) or 0,
        getattr(photo, "contrast", 0) or 0,
        getattr(photo, "saturation", 0) or 0,
        getattr(photo, "warmth", 0) or 0,
        getattr(photo, "tint", 0) or 0,
        getattr(photo, "hue", 0) or 0,
    )


def window_depth(window: np.ndarray, model_name: str) -> np.ndarray:
    """Height of one 176×256 window, 0 far and 1 near."""

    from app.services.godepth import estimate
    from app.services.jobs import _depth_lock

    with _depth_lock:
        depth = estimate(window, model_name)
    return np.asarray(depth, np.float32)


def shape_window(photo, depth: np.ndarray, tile_width: int) -> np.ndarray:
    """LKGS focus, depth, and ease, in pixels of the 176-wide window."""

    from app.services.framing import subject_focus
    from app.services.quilt import shape_disparity

    gain = np.float32(TILE_W / max(int(tile_width), 1))
    ease = float(getattr(photo, "depth_ease", 0) or 0)
    if bool(getattr(photo, "auto_focus", False)):
        focus = subject_focus(depth[:, MARGIN : MARGIN + TILE_W])
    else:
        focus = float(getattr(photo, "focus", 0) or 0)
    return np.asarray(
        shape_disparity(depth, focus, float(getattr(photo, "depth_scale", 0) or 0) * float(gain), ease),
        np.float32,
    )


def weave_godepth(
    photo,
    window: np.ndarray,
    depth: np.ndarray,
    calibration: WeaveCalibration | None,
    tile_width: int,
) -> np.ndarray | None:
    """Splat 66 views and weave a 1440×2304 panel. None means use the quilt path."""

    if window.shape[:2] != depth.shape[:2]:
        return None
    try:
        disparity = shape_window(photo, depth, tile_width)
        render_views, _weaver_cls, small_layers = _fast_api()
        views = render_views(np.ascontiguousarray(window), np.ascontiguousarray(disparity))
        panel = _weave_layers(small_layers(views), calibration)
        if panel is not None:
            return panel
        return _pack_and_weave(views, calibration)
    except Exception:
        _LOG.exception("GoDepth view weave failed. This frame uses the quilt path.")
        return None


def _pack_and_weave(views: np.ndarray, calibration: WeaveCalibration | None) -> np.ndarray:
    from app.services.lenticular import weave_panel
    from app.services.quilt import pack_views

    tiles = [np.ascontiguousarray(view) for view in views]
    quilt = pack_views(
        tiles,
        columns=11,
        rows=6,
        tile_width=TILE_W,
        tile_height=INPUT_H,
        canvas_width=11 * TILE_W,
        canvas_height=6 * INPUT_H,
    )
    return weave_panel(quilt, 11, 6, calibration)


def _weave_layers(layers: np.ndarray, calibration: WeaveCalibration | None) -> np.ndarray | None:
    global _WEAVE_FAILED
    if _WEAVE_FAILED:
        return None
    try:
        weaver = _array_weaver(calibration)
        woven = weaver.weave_layers(layers)
        if woven is None:
            return None
        # The Looking Glass shader stores the blue component in the first byte
        # and the red component in the third. The encoder wants RGB, which is
        # the same order as the quilt weave.
        owned = np.ascontiguousarray(woven[:, :, ::-1])
        weaver.release(woven)
        return owned
    except Exception:
        _WEAVE_FAILED = True
        _LOG.exception("Texture-array weave is unavailable. View tiles will use the quilt weave.")
        return None


def _array_weaver(calibration: WeaveCalibration | None):
    global _WEAVER, _WEAVER_KEY
    chosen = calibration or _BUILTIN
    key = (
        chosen.screen_w,
        chosen.screen_h,
        chosen.pitch,
        chosen.slope,
        chosen.center,
        chosen.dpi,
        chosen.inv_view,
        chosen.flip_x,
        chosen.flip_y,
        chosen.flip_subp,
    )
    if _WEAVER is not None and _WEAVER_KEY == key:
        return _WEAVER
    if _WEAVER is not None:
        _WEAVER.close()
        _WEAVER = None
    _weaver_cls = _fast_api()[1]
    _WEAVER = _weaver_cls(_uniforms(chosen), async_readback=False, output_size=(SCREEN_W, PLAY_H))
    _WEAVER_KEY = key
    return _WEAVER


def _uniforms(calibration: WeaveCalibration) -> dict:
    slope = float(calibration.slope)
    if slope == 0:
        slope = 1e-6
    sign = -1.0 if calibration.flip_x else 1.0
    screen_w = float(calibration.screen_w)
    screen_h = float(calibration.screen_h)
    tilt = (screen_h / (screen_w * slope)) * sign
    subp = (1.0 / (screen_w * 3.0)) * sign
    pitch = ((float(calibration.pitch) * screen_w) / float(calibration.dpi)) * math.cos(math.atan(1.0 / slope))
    return {
        "tile": (11.0, 6.0, 66.0),
        "pitch": float(pitch),
        "tilt": float(tilt),
        "center": float(calibration.center),
        "subp": float(subp),
        "invView": 1 if calibration.inv_view else 0,
        "ri": 2 if calibration.flip_subp else 0,
        "bi": 0 if calibration.flip_subp else 2,
        "flipImageX": 1 if calibration.flip_x else 0,
        "flipImageY": 1 if calibration.flip_y else 0,
        "cellCount": 0,
        "screenSize": (screen_w, screen_h),
        "subpixelCells": [0.0] * 96,
    }


def _fast_api():
    global _FAST
    if _FAST is not None:
        return _FAST
    os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
    os.environ.setdefault("KMP_BLOCKTIME", "0")
    os.environ.setdefault("NUMBA_NUM_THREADS", str(min(6, max(1, (os.cpu_count() or 2) // 2))))
    os.environ.setdefault("NUMBA_CACHE_DIR", str(Path(tempfile.gettempdir()) / "lkgs-numba-cache"))
    from app.services.godepth import _root, prepare_import

    prepare_import()
    server = _root() / "go-realtime-streaming" / "server"
    entry = str(server)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    import go_realtime_streaming  # noqa: F401
    from go_realtime_streaming.pipeline import render_views_from_disparity
    from go_realtime_streaming.weave import ArrayWeaver, small_layers

    _FAST = (render_views_from_disparity, ArrayWeaver, small_layers)
    return _FAST
