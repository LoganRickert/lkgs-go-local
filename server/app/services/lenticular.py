"""Bake a quilt into the Go panel image.

The stock player weaves a still when the filename contains the quilt marker.
An mp4 is drawn as its own pixels, so a quilt video shows the tile sheet.
This is the same lenticular sampling vr180-quilt runs on the panel, written
into the frame instead.
"""

import json
import math
from dataclasses import dataclass

import cv2
import numpy as np

# Sample Looking Glass Go portrait calibration from vr180-quilt.
SCREEN_W = 1440
SCREEN_H = 2560
# The Go's H618 decoder refuses a frame taller than 2304, and the player
# then stays on its loading screen. Width stays at the panel width so the
# subpixel columns still line up. The player stretches this height to 2560.
PLAY_H = 2304
_DPI = 491.0
_PITCH = 80.7270736694336
_SLOPE = -6.6361188888549805
_CENTER = 0.30764567852020264
_INV_VIEW = True


@dataclass(frozen=True)
class WeaveCalibration:
    """Stripe calibration from a device visual.json. Fringe and view cone are unused."""

    screen_w: float
    screen_h: float
    pitch: float
    slope: float
    center: float
    dpi: float
    inv_view: bool
    flip_x: bool
    flip_y: bool
    flip_subp: bool


_BUILTIN = WeaveCalibration(
    screen_w=float(SCREEN_W),
    screen_h=float(SCREEN_H),
    pitch=_PITCH,
    slope=_SLOPE,
    center=_CENTER,
    dpi=_DPI,
    inv_view=_INV_VIEW,
    flip_x=False,
    flip_y=False,
    flip_subp=False,
)


def _number(node) -> float | None:
    if isinstance(node, dict):
        node = node.get("value")
    try:
        value = float(node)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _flag(node) -> bool:
    value = _number(node)
    return bool(value) if value is not None else False


def parse_calibration(raw) -> WeaveCalibration | None:
    """A Go visual.json with a 1440 by 2560 screen. Anything else is ignored."""

    if raw is None or raw == "":
        return None
    if isinstance(raw, (bytes, str)):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, UnicodeError):
            return None
    if not isinstance(raw, dict):
        return None
    screen_w = _number(raw.get("screenW"))
    screen_h = _number(raw.get("screenH"))
    pitch = _number(raw.get("pitch"))
    slope = _number(raw.get("slope"))
    center = _number(raw.get("center"))
    dpi = _number(raw.get("DPI"))
    if None in {screen_w, screen_h, pitch, slope, center, dpi}:
        return None
    if round(screen_w) != SCREEN_W or round(screen_h) != SCREEN_H or slope == 0 or dpi <= 0:
        return None
    inv = _number(raw.get("invView"))
    return WeaveCalibration(
        screen_w=screen_w,
        screen_h=screen_h,
        pitch=pitch,
        slope=slope,
        center=center,
        dpi=dpi,
        inv_view=bool(inv) if inv is not None else False,
        flip_x=_flag(raw.get("flipImageX")),
        flip_y=_flag(raw.get("flipImageY")),
        flip_subp=_flag(raw.get("flipSubp")),
    )


def calibration_serial(raw) -> str | None:
    """Serial from a valid calibration file. An invalid file has none."""

    if parse_calibration(raw) is None:
        return None
    if isinstance(raw, (bytes, str)):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, UnicodeError):
            return None
    serial = raw.get("serial") if isinstance(raw, dict) else None
    if isinstance(serial, str) and serial.strip():
        return serial.strip()
    return None


def weave_panel(
    quilt: np.ndarray,
    columns: int = 11,
    rows: int = 6,
    calibration: WeaveCalibration | None = None,
) -> np.ndarray:
    """Return a 1440 by 2304 RGB frame the Go can decode and stretch to the panel."""

    columns = max(int(columns), 1)
    rows = max(int(rows), 1)
    source = np.ascontiguousarray(quilt)
    if source.ndim != 3 or source.shape[2] != 3:
        raise ValueError("quilt must be RGB")
    chosen = calibration or _BUILTIN
    from app.services.gpu import gpu_fallback, use_gpu

    if use_gpu():
        try:
            from app.services.quilt_gpu import weave_panel_gpu

            return weave_panel_gpu(source, columns, rows, chosen)
        except Exception as exc:
            gpu_fallback(exc)
    return _weave_panel_cpu(source, columns, rows, chosen)


def _weave_panel_cpu(
    source: np.ndarray,
    columns: int,
    rows: int,
    calibration: WeaveCalibration,
) -> np.ndarray:
    quilt_h, quilt_w = source.shape[:2]
    sign = -1.0 if calibration.flip_x else 1.0
    tilt = (calibration.screen_h / (calibration.screen_w * calibration.slope)) * sign
    subp = (1.0 / (calibration.screen_w * 3.0)) * sign
    pitch = ((calibration.pitch * calibration.screen_w) / calibration.dpi) * math.cos(
        math.atan(1.0 / calibration.slope)
    )
    views = float(columns * rows)
    cols = float(columns)
    row_count = float(rows)

    ys = (np.arange(PLAY_H, dtype=np.float32) + 0.5) / PLAY_H
    xs = (np.arange(SCREEN_W, dtype=np.float32) + 0.5) / SCREEN_W
    uv_x = xs[None, :]
    uv_y = (1.0 - ys)[:, None]
    if calibration.flip_x:
        uv_x = 1.0 - uv_x
    if calibration.flip_y:
        uv_y = 1.0 - uv_y
    panel = np.empty((PLAY_H, SCREEN_W, 3), np.uint8)
    samples = []
    for channel in range(3):
        view = (uv_x + channel * subp + uv_y * tilt) * pitch - calibration.center
        view = np.mod(view + np.ceil(np.abs(view)), 1.0)
        if calibration.inv_view:
            view = 1.0 - view
        index = np.clip(np.floor(view * views), 0.0, views - 1.0)
        tile_x = np.mod(index, cols)
        tile_y = np.floor(index / cols)
        quilt_u = (tile_x + uv_x) / cols
        quilt_v = (tile_y + uv_y) / row_count
        map_x = np.ascontiguousarray(quilt_u * quilt_w - 0.5, dtype=np.float32)
        map_y = np.ascontiguousarray((1.0 - quilt_v) * quilt_h - 0.5, dtype=np.float32)
        samples.append(cv2.remap(source, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE))
    red = 2 if calibration.flip_subp else 0
    blue = 0 if calibration.flip_subp else 2
    panel[:, :, 0] = samples[red][:, :, 0]
    panel[:, :, 1] = samples[1][:, :, 1]
    panel[:, :, 2] = samples[blue][:, :, 2]
    return panel
