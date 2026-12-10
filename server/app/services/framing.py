"""Crop a photo to the Go's tall frame, and turn a depth map into a scale."""

from dataclasses import dataclass

import cv2
import numpy as np

TARGET_ADJACENT_PX = 2.0


@dataclass(frozen=True)
class FramePlacement:
    """Source rectangle, and where it sits on the frame as fractions from 0 to 1."""

    src_x: float
    src_y: float
    src_w: float
    src_h: float
    dest_x: float
    dest_y: float
    dest_w: float
    dest_h: float


def width_zoom_factor(image_width: float, image_height: float, frame_width: float, frame_height: float) -> float:
    """How far Zoom 1 must grow before the photo fills the tile. Below 1, Zoom 1 already fills it."""

    frame_aspect = max(float(frame_width), 1.0) / max(float(frame_height), 1.0)
    image_aspect = max(float(image_width), 1.0) / max(float(image_height), 1.0)
    return image_aspect / frame_aspect


def frame_placement(
    image_width: int,
    image_height: int,
    fit_mode: str,
    pan_x: float,
    pan_y: float,
    zoom: float,
    frame_width: int,
    frame_height: int,
) -> FramePlacement:
    """Place the photo on the tile without stretching it.

    Zoom 1 fits the full width. A larger zoom enlarges that picture across the
    tile, and the bars shrink until the photo fills the frame. Cover is that
    same zoom multiplied by the amount Fit to Screen adds.
    """

    zoom = max(float(zoom), 0.05)
    pan_x = float(np.clip(pan_x, -1.0, 1.0))
    pan_y = float(np.clip(pan_y, -1.0, 1.0))
    image_w = max(float(image_width), 1.0)
    image_h = max(float(image_height), 1.0)
    frame_aspect = max(float(frame_width), 1.0) / max(float(frame_height), 1.0)
    if fit_mode == "cover":
        zoom *= width_zoom_factor(image_w, image_h, frame_width, frame_height)
        zoom = max(zoom, 0.05)
    window_w = image_w / zoom
    window_h = window_w / frame_aspect
    src_w = max(min(image_w, window_w), 1.0)
    src_h = max(min(image_h, window_h), 1.0)
    dest_w = 1.0 if src_w >= window_w - 1e-6 else src_w / window_w
    dest_h = 1.0 if src_h >= window_h - 1e-6 else src_h / window_h
    return FramePlacement(
        _along(pan_x, image_w - src_w),
        _along(pan_y, image_h - src_h),
        src_w,
        src_h,
        _along(pan_x, 1.0 - dest_w),
        _along(pan_y, 1.0 - dest_h),
        dest_w,
        dest_h,
    )


def _along(pan: float, slack: float) -> float:
    """Where a span sits in its free space. -1 is the start, 1 is the end, 0 is the middle."""

    return max(slack, 0.0) * (pan + 1.0) / 2.0


def canvas_depth(
    image: np.ndarray,
    fit_mode: str,
    pan_x: float,
    pan_y: float,
    zoom: float,
    roll: float,
    frame_width: int,
    frame_height: int,
) -> np.ndarray:
    """The height map as the editor canvas shows it.

    A square VR180 eye is the perspective view. Anything else is the same crop
    and pan the photo uses, so a fisheye circle is the framed picture.
    """

    from app.services.projection import clamped_roll, paint_perspective, vr180_square

    turned = clamped_roll(roll)
    height, width = image.shape[:2]
    if vr180_square(height, width):
        framed, _origin = paint_perspective(
            image,
            fit_mode,
            pan_x,
            pan_y,
            zoom,
            frame_width,
            frame_height,
            0,
            turned,
        )
        return framed
    placed = paint_frame(
        image,
        frame_placement(width, height, fit_mode, pan_x, pan_y, zoom, frame_width, frame_height),
        frame_width,
        frame_height,
    )
    if abs(turned) < 0.05:
        return placed
    center = (frame_width / 2.0, frame_height / 2.0)
    matrix = cv2.getRotationMatrix2D(center, -turned, 1.0)
    return cv2.warpAffine(placed, matrix, (frame_width, frame_height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def paint_frame(
    image: np.ndarray,
    placement: FramePlacement,
    out_width: int,
    out_height: int,
    fill: float = 0,
) -> np.ndarray:
    """Draw the placed photo on a black tile. The photo keeps its aspect ratio."""

    if image.ndim == 2:
        canvas = np.full((out_height, out_width), fill, dtype=image.dtype)
    else:
        canvas = np.zeros((out_height, out_width, image.shape[2]), dtype=image.dtype)
        if fill:
            canvas[:] = fill
    height, width = image.shape[:2]
    x0 = min(max(int(round(placement.src_x)), 0), width - 1)
    y0 = min(max(int(round(placement.src_y)), 0), height - 1)
    x1 = min(max(int(round(placement.src_x + placement.src_w)), x0 + 1), width)
    y1 = min(max(int(round(placement.src_y + placement.src_h)), y0 + 1), height)
    resized = resize_to(image[y0:y1, x0:x1], max(int(round(placement.dest_w * out_width)), 1), max(int(round(placement.dest_h * out_height)), 1))
    dx = min(max(int(round(placement.dest_x * out_width)), 0), out_width - 1)
    dy = min(max(int(round(placement.dest_y * out_height)), 0), out_height - 1)
    dw = min(resized.shape[1], out_width - dx)
    dh = min(resized.shape[0], out_height - dy)
    canvas[dy : dy + dh, dx : dx + dw] = resized[:dh, :dw]
    return canvas


def resize_to(image: np.ndarray, width: int, height: int) -> np.ndarray:
    shrinking = image.shape[1] >= width and image.shape[0] >= height
    interpolation = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
    return cv2.resize(image, (width, height), interpolation=interpolation)


def suggested_depth_scale(disparity: np.ndarray, view_count: int = 66) -> float:
    """Scale that puts about 2 px of shift between neighboring quilt views."""

    if disparity.size == 0 or view_count < 2:
        return 4.0
    low, high = np.percentile(disparity.astype(np.float32), [5, 95])
    spread = float(high - low)
    steps = view_count - 1
    if spread < 1e-4:
        return 4.0
    return float(TARGET_ADJACENT_PX * steps / (2.0 * spread))


def subject_focus(disparity: np.ndarray) -> float:
    """0 to 1 focus on the upper middle of a portrait, where a subject usually sits."""

    height, width = disparity.shape
    y0, y1 = int(height * 0.18), max(int(height * 0.50), 1)
    x0, x1 = int(width * 0.20), max(int(width * 0.80), 1)
    sample = disparity[y0:y1, x0:x1]
    if sample.size == 0:
        return 0.5
    return float(np.clip(np.median(sample), 0.0, 1.0))


def normalize_near(depth: np.ndarray) -> np.ndarray:
    """Map a nearer-is-larger depth map onto 0 (far) to 1 (near)."""

    low = float(np.percentile(depth, 1))
    high = float(np.percentile(depth, 99))
    if high - low < 1e-6:
        return np.zeros_like(depth, dtype=np.float32)
    scaled = np.clip((depth.astype(np.float32) - low) / (high - low), 0.0, 1.0)
    return scaled.astype(np.float32)
