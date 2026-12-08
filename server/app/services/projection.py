"""A flat perspective view of a VR180 equirectangular eye.

The picture was made for a 180 degree lens. Laid flat, the top and bottom
stretch. This samples a normal camera instead, and both photos and videos
use it when the quilt is built.
"""

import math

import cv2
import numpy as np

# Fit to Screen starts here, vertically. Zoom narrows it.
_COVER_VERTICAL = 110.0
# Fit to Width is a square window of this field. Zoom narrows it.
_WIDTH_FIELD = 100.0


def clamped_roll(degrees: float) -> float:
    """Level correction in degrees, kept inside the slider range."""

    return max(-45.0, min(45.0, float(degrees)))


def vr180_square(height: int, width: int) -> bool:
    """True when one eye is square, which is a VR180 equirectangular export."""

    if min(height, width) < 8:
        return False
    return abs(height - width) <= 0.08 * max(height, width)


def perspective_aim(
    fit_mode: str,
    pan_x: float,
    pan_y: float,
    zoom: float,
    frame_width: int,
    frame_height: int,
) -> tuple[float, float, float, int, int, float, float]:
    """Yaw, pitch, horizontal field, view size, and where that view sits in the frame.

    The last two numbers are the top and the height of the view, as fractions
    of the frame. Yaw and pitch are radians. Positive yaw looks right.
    Positive pitch looks up. Positive pan y looks down.
    """

    zoom = max(float(zoom), 0.05)
    pan_x = float(np.clip(pan_x, -1.0, 1.0))
    pan_y = float(np.clip(pan_y, -1.0, 1.0))
    frame_w = max(int(frame_width), 1)
    frame_h = max(int(frame_height), 1)
    if fit_mode == "width":
        hfov = _zoomed(_WIDTH_FIELD, zoom)
        view_w = frame_w
        view_h = min(frame_w, frame_h)
        dest_y = (frame_h - view_h) / frame_h
        dest_y = dest_y / 2.0
        dest_h = view_h / frame_h
    else:
        vfov = _zoomed(_COVER_VERTICAL, zoom)
        aspect = frame_w / frame_h
        hfov = 2.0 * math.atan(math.tan(vfov / 2.0) * aspect)
        view_w = frame_w
        view_h = frame_h
        dest_y = 0.0
        dest_h = 1.0
    hfov = min(hfov, math.radians(160.0))
    vfov = 2.0 * math.atan(math.tan(hfov / 2.0) / max(view_w / view_h, 1e-6))
    yaw = pan_x * max(math.pi / 2.0 - hfov / 2.0, 0.0)
    pitch = -pan_y * max(math.pi / 2.0 - vfov / 2.0, 0.0)
    return yaw, pitch, hfov, view_w, view_h, dest_y, dest_h


def reproject(
    image: np.ndarray,
    yaw: float,
    pitch: float,
    hfov: float,
    out_width: int,
    out_height: int,
    roll: float = 0.0,
) -> np.ndarray:
    """Sample image as a perspective photo. image is one equirectangular eye.

    roll is degrees. Positive turns the picture clockwise.
    """

    map_x, map_y = _maps(image.shape[:2], out_width, out_height, yaw, pitch, hfov, roll)
    return cv2.remap(image, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def paint_perspective(
    image: np.ndarray,
    fit_mode: str,
    pan_x: float,
    pan_y: float,
    zoom: float,
    frame_width: int,
    frame_height: int,
    margin: int = 0,
    roll: float = 0.0,
) -> tuple[np.ndarray, int]:
    """Draw the perspective view on a black frame. The int is the left pad.

    margin adds real picture on the left and right so a side quilt view can
    slide those columns in.
    """

    yaw, pitch, hfov, view_w, view_h, dest_y, _dest_h = perspective_aim(
        fit_mode, pan_x, pan_y, zoom, frame_width, frame_height
    )
    margin = max(int(margin), 0)
    total_w = view_w + 2 * margin
    wide = hfov
    if margin > 0 and view_w > 0:
        half = min(math.tan(hfov / 2.0) * total_w / view_w, math.tan(math.radians(85.0)))
        wide = 2.0 * math.atan(half)
    projected = reproject(image, yaw, pitch, wide, total_w, view_h, roll)
    if image.ndim == 2:
        canvas = np.zeros((frame_height, frame_width + 2 * margin), dtype=image.dtype)
    else:
        canvas = np.zeros((frame_height, frame_width + 2 * margin, image.shape[2]), dtype=image.dtype)
    dy = min(max(int(round(dest_y * frame_height)), 0), frame_height - 1)
    copy_h = min(projected.shape[0], frame_height - dy)
    copy_w = min(projected.shape[1], canvas.shape[1])
    canvas[dy : dy + copy_h, :copy_w] = projected[:copy_h, :copy_w]
    return canvas, margin


def _zoomed(degrees: float, zoom: float) -> float:
    half = math.tan(math.radians(degrees) / 2.0) / zoom
    return 2.0 * math.atan(half)


def _maps(
    source_shape: tuple[int, int],
    out_width: int,
    out_height: int,
    yaw: float,
    pitch: float,
    hfov: float,
    roll: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    source_h, source_w = source_shape
    aspect = max(out_width, 1) / max(out_height, 1)
    vfov = 2.0 * math.atan(math.tan(hfov / 2.0) / aspect)
    xs = (np.arange(out_width, dtype=np.float64) + 0.5) / out_width * 2.0 - 1.0
    ys = 1.0 - (np.arange(out_height, dtype=np.float64) + 0.5) / out_height * 2.0
    grid_x, grid_y = np.meshgrid(xs, ys)
    camera_x = grid_x * math.tan(hfov / 2.0)
    camera_y = grid_y * math.tan(vfov / 2.0)
    # Positive roll turns what you see clockwise, so the sample turns the other way.
    radians = math.radians(roll)
    cos_roll, sin_roll = math.cos(radians), math.sin(radians)
    rolled_x = cos_roll * camera_x - sin_roll * camera_y
    rolled_y = sin_roll * camera_x + cos_roll * camera_y
    camera_x, camera_y = rolled_x, rolled_y
    forward = np.ones_like(camera_x)
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    turned_x = cos_yaw * camera_x + sin_yaw * forward
    turned_z = -sin_yaw * camera_x + cos_yaw * forward
    cos_pitch, sin_pitch = math.cos(pitch), math.sin(pitch)
    world_y = cos_pitch * camera_y + sin_pitch * turned_z
    world_z = -sin_pitch * camera_y + cos_pitch * turned_z
    hemisphere = math.pi
    longitude = np.arctan2(turned_x, world_z)
    latitude = np.arctan2(world_y, np.hypot(turned_x, world_z))
    inside = world_z > 0
    map_x = np.full(longitude.shape, -1, np.float32)
    map_y = np.full(longitude.shape, -1, np.float32)
    map_x[inside] = (longitude[inside] / hemisphere + 0.5) * source_w - 0.5
    map_y[inside] = (0.5 - latitude[inside] / hemisphere) * source_h - 0.5
    return map_x, map_y
