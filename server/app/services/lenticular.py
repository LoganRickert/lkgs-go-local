"""Bake a quilt into the Go panel image.

The stock player weaves a still when the filename contains the quilt marker.
An mp4 is drawn as its own pixels, so a quilt video shows the tile sheet.
This is the same lenticular sampling vr180-quilt runs on the panel, written
into the frame instead.
"""

import math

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


def weave_panel(quilt: np.ndarray, columns: int = 11, rows: int = 6) -> np.ndarray:
    """Return a 1440 by 2304 RGB frame the Go can decode and stretch to the panel."""

    columns = max(int(columns), 1)
    rows = max(int(rows), 1)
    source = np.ascontiguousarray(quilt)
    if source.ndim != 3 or source.shape[2] != 3:
        raise ValueError("quilt must be RGB")
    from app.services.gpu import gpu_fallback, use_gpu

    if use_gpu():
        try:
            from app.services.quilt_gpu import weave_panel_gpu

            return weave_panel_gpu(source, columns, rows)
        except Exception as exc:
            gpu_fallback(exc)
    quilt_h, quilt_w = source.shape[:2]
    sign = 1.0
    tilt = (SCREEN_H / (SCREEN_W * _SLOPE)) * sign
    subp = (1.0 / (SCREEN_W * 3.0)) * sign
    pitch = ((_PITCH * SCREEN_W) / _DPI) * math.cos(math.atan(1.0 / _SLOPE))
    views = float(columns * rows)
    cols = float(columns)
    row_count = float(rows)

    ys = (np.arange(PLAY_H, dtype=np.float32) + 0.5) / PLAY_H
    xs = (np.arange(SCREEN_W, dtype=np.float32) + 0.5) / SCREEN_W
    uv_x = xs[None, :]
    uv_y = (1.0 - ys)[:, None]
    panel = np.empty((PLAY_H, SCREEN_W, 3), np.uint8)
    for channel in range(3):
        view = (uv_x + channel * subp + uv_y * tilt) * pitch - _CENTER
        view = np.mod(view + np.ceil(np.abs(view)), 1.0)
        if _INV_VIEW:
            view = 1.0 - view
        index = np.clip(np.floor(view * views), 0.0, views - 1.0)
        tile_x = np.mod(index, cols)
        tile_y = np.floor(index / cols)
        quilt_u = (tile_x + uv_x) / cols
        quilt_v = (tile_y + uv_y) / row_count
        map_x = np.ascontiguousarray(quilt_u * quilt_w - 0.5, dtype=np.float32)
        map_y = np.ascontiguousarray((1.0 - quilt_v) * quilt_h - 0.5, dtype=np.float32)
        sampled = cv2.remap(source, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        panel[:, :, channel] = sampled[:, :, channel]
    return panel
