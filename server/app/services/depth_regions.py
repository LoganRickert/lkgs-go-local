"""Rectangles that override focus, depth, and depth ease. Later rectangles win.

The full frame is the photo's own focus, depth scale, and depth ease. It is not a row.
A box is a fraction of the framed tile. Columns outside that tile copy the nearest edge,
so a side view uses the same curve as the edge it slides in from.

Own Depth replaces the height inside one box with a fresh map of only that crop.
Local Depth keeps the measured map and stretches that box to its own near and far.
"""

import numpy as np


def regions_of(photo) -> list:
    rows = getattr(photo, "depth_regions", None)
    if not rows:
        return []
    try:
        return list(rows)
    except Exception:
        return []


def largest_reach(focus: float, depth_scale: float, ease: float, regions: list) -> float:
    from app.services.quilt import disparity_reach

    reach = disparity_reach(float(focus), float(depth_scale), float(ease or 0))
    for region in regions:
        reach = max(
            reach,
            disparity_reach(
                float(region.focus),
                float(region.depth_scale),
                float(getattr(region, "depth_ease", 0) or 0),
            ),
        )
    return reach


def largest_jump(depth_scale: float, regions: list) -> float:
    jump = 0.18 * abs(float(depth_scale))
    for region in regions:
        jump = max(jump, 0.18 * abs(float(region.depth_scale)))
    return jump


def clamp_box(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float]:
    x = min(max(float(x), 0.0), 0.95)
    y = min(max(float(y), 0.0), 0.95)
    w = min(max(float(w), 0.05), 1.0 - x)
    h = min(max(float(h), 0.05), 1.0 - y)
    return x, y, w, h


def parameter_maps(
    height: int,
    width: int,
    focus: float,
    depth_scale: float,
    ease: float,
    regions: list,
    origin: int,
    tile_width: int,
):
    """Focus, depth scale, and depth ease for every sample, including the side margin."""

    focus_map = np.full((height, width), np.float32(focus), np.float32)
    scale_map = np.full((height, width), np.float32(depth_scale), np.float32)
    ease_map = np.full((height, width), np.float32(ease or 0), np.float32)
    tile_w = max(int(tile_width), 1)
    left = int(origin)
    right = min(width, left + tile_w)
    span = max(right - left, 1)
    for region in regions:
        x0 = left + int(np.floor(float(region.x) * span))
        x1 = left + int(np.ceil((float(region.x) + float(region.w)) * span))
        y0 = int(np.floor(float(region.y) * height))
        y1 = int(np.ceil((float(region.y) + float(region.h)) * height))
        x0 = max(left, min(right, x0))
        x1 = max(left, min(right, x1))
        y0 = max(0, min(height, y0))
        y1 = max(0, min(height, y1))
        if x1 <= x0 or y1 <= y0:
            continue
        focus_map[y0:y1, x0:x1] = np.float32(region.focus)
        scale_map[y0:y1, x0:x1] = np.float32(region.depth_scale)
        ease_map[y0:y1, x0:x1] = np.float32(getattr(region, "depth_ease", 0) or 0)
    if left > 0 and right > left:
        focus_map[:, :left] = focus_map[:, left : left + 1]
        scale_map[:, :left] = scale_map[:, left : left + 1]
        ease_map[:, :left] = ease_map[:, left : left + 1]
    if right < width and right > 0:
        focus_map[:, right:] = focus_map[:, right - 1 : right]
        scale_map[:, right:] = scale_map[:, right - 1 : right]
        ease_map[:, right:] = ease_map[:, right - 1 : right]
    return focus_map, scale_map, ease_map


# The editor tile. The quilt tile is the same 6:11 aspect, so this window matches a render.
_TILE_W = 372
_TILE_H = 682
_SESSION_FACTORY = None
_SESSION_DB = ""


def _own_regions(photo) -> list:
    source = getattr(photo, "depth_source", "") or ""
    if source in {"raft", "defom"}:
        return []
    return [region for region in regions_of(photo) if bool(getattr(region, "own_depth", False))]


def _unrolled_box(x: float, y: float, w: float, h: float, roll: float) -> tuple[float, float, float, float]:
    """The box in the framed tile, before the view roll. Roll 0 leaves it unchanged."""

    from app.services.projection import clamped_roll

    degrees = clamped_roll(roll)
    if abs(degrees) < 0.05:
        return float(x), float(y), float(w), float(h)
    import cv2

    center = (_TILE_W / 2.0, _TILE_H / 2.0)
    matrix = cv2.getRotationMatrix2D(center, -float(degrees), 1.0)
    corners = np.array(
        [
            [x * _TILE_W, y * _TILE_H],
            [(x + w) * _TILE_W, y * _TILE_H],
            [x * _TILE_W, (y + h) * _TILE_H],
            [(x + w) * _TILE_W, (y + h) * _TILE_H],
        ],
        np.float32,
    ).reshape(-1, 1, 2)
    mapped = cv2.transform(corners, matrix).reshape(-1, 2)
    min_x = float(mapped[:, 0].min()) / _TILE_W
    min_y = float(mapped[:, 1].min()) / _TILE_H
    max_x = float(mapped[:, 0].max()) / _TILE_W
    max_y = float(mapped[:, 1].max()) / _TILE_H
    return min_x, min_y, max_x - min_x, max_y - min_y


def source_window(
    image_w: int,
    image_h: int,
    fit: str,
    pan_x: float,
    pan_y: float,
    zoom: float,
    roll: float,
    region,
) -> tuple[int, int, int, int] | None:
    """Source pixels that land inside the layer box after framing and roll."""

    from app.services.framing import frame_placement

    x, y, w, h = clamp_box(region.x, region.y, region.w, region.h)
    ux, uy, uw, uh = _unrolled_box(x, y, w, h, roll)
    placed = frame_placement(image_w, image_h, fit or "cover", pan_x, pan_y, zoom, _TILE_W, _TILE_H)
    left = max(ux, placed.dest_x)
    right = min(ux + uw, placed.dest_x + placed.dest_w)
    top = max(uy, placed.dest_y)
    bottom = min(uy + uh, placed.dest_y + placed.dest_h)
    if right - left < 1e-4 or bottom - top < 1e-4:
        return None
    u0 = (left - placed.dest_x) / placed.dest_w
    u1 = (right - placed.dest_x) / placed.dest_w
    v0 = (top - placed.dest_y) / placed.dest_h
    v1 = (bottom - placed.dest_y) / placed.dest_h
    x0 = int(np.floor(placed.src_x + u0 * placed.src_w))
    x1 = int(np.ceil(placed.src_x + u1 * placed.src_w))
    y0 = int(np.floor(placed.src_y + v0 * placed.src_h))
    y1 = int(np.ceil(placed.src_y + v1 * placed.src_h))
    width = max(int(image_w), 1)
    height = max(int(image_h), 1)
    x0 = min(max(x0, 0), width - 1)
    y0 = min(max(y0, 0), height - 1)
    x1 = min(max(x1, x0 + 1), width)
    y1 = min(max(y1, y0 + 1), height)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return x0, y0, x1, y1


def _model_settings(photo=None):
    global _SESSION_FACTORY, _SESSION_DB
    from app.config import get_settings
    from app.db import make_session_factory
    from app.services.settings_store import get_value

    settings = get_settings()
    path = str(settings.database_path)
    if _SESSION_FACTORY is None or _SESSION_DB != path:
        _SESSION_FACTORY = make_session_factory(settings)
        _SESSION_DB = path
    session = _SESSION_FACTORY()
    try:
        from app.services.settings_store import depth_model_for

        name = depth_model_for(session, photo) if photo is not None else str(get_value(session, "depth_model") or "small")
    finally:
        session.close()
    return name, settings


def apply_own_depth(color: np.ndarray, depth: np.ndarray, photo, estimate_fn=None) -> np.ndarray:
    """Write a separate height map into each Own Depth box. Other pixels stay put.

    estimate_fn receives the RGB crop and returns a float map, 0 far and 1 near.
    A later box overwrites an earlier one. No flagged box leaves the array unchanged.
    """

    regions = _own_regions(photo)
    if not regions:
        return depth
    fit = getattr(photo, "fit_mode", None) or "cover"
    pan_x = float(getattr(photo, "pan_x", 0) or 0)
    pan_y = float(getattr(photo, "pan_y", 0) or 0)
    zoom = float(getattr(photo, "zoom", 1) or 1)
    roll = float(getattr(photo, "view_roll", 0) or 0)
    color_h, color_w = color.shape[:2]
    out = np.asarray(depth, np.float32).copy()
    depth_h, depth_w = out.shape[:2]
    if estimate_fn is None:
        from app.services.depth import estimate

        model_name, settings = _model_settings(photo)

        def estimate_fn(crop, _name=model_name, _settings=settings):
            return estimate(np.ascontiguousarray(crop[:, :, :3]), _name, _settings.model_dir)

    import cv2

    from app.services.jobs import _depth_lock

    with _depth_lock:
        for region in regions:
            color_box = source_window(color_w, color_h, fit, pan_x, pan_y, zoom, roll, region)
            depth_box = source_window(depth_w, depth_h, fit, pan_x, pan_y, zoom, roll, region)
            if color_box is None or depth_box is None:
                continue
            x0, y0, x1, y1 = color_box
            crop = np.ascontiguousarray(color[y0:y1, x0:x1])
            if crop.ndim != 3 or crop.shape[2] < 3:
                continue
            measured = np.asarray(estimate_fn(crop[:, :, :3]), np.float32)
            dx0, dy0, dx1, dy1 = depth_box
            dw = dx1 - dx0
            dh = dy1 - dy0
            if measured.size == 0:
                continue
            if measured.shape[0] != dh or measured.shape[1] != dw:
                measured = cv2.resize(measured, (dw, dh), interpolation=cv2.INTER_LINEAR)
            out[dy0:dy1, dx0:dx1] = measured
    return out


def _local_regions(photo) -> list:
    return [region for region in regions_of(photo) if bool(getattr(region, "local_depth", False))]


def apply_local_depth(depth: np.ndarray, photo) -> np.ndarray:
    """Stretch each Local Depth box to its own near and far. Other pixels stay put.

    The whole frame is still normalized once. A deep area can then occupy most of
    that range, so another box sits in a thin band and shifts when the deep area
    changes. This pass uses only the values inside the box. A later box wins.
    A flat box is left as it is.
    """

    regions = _local_regions(photo)
    if not regions:
        return depth
    from app.services.framing import normalize_near

    fit = getattr(photo, "fit_mode", None) or "cover"
    pan_x = float(getattr(photo, "pan_x", 0) or 0)
    pan_y = float(getattr(photo, "pan_y", 0) or 0)
    zoom = float(getattr(photo, "zoom", 1) or 1)
    roll = float(getattr(photo, "view_roll", 0) or 0)
    out = np.asarray(depth, np.float32).copy()
    height, width = out.shape[:2]
    for region in regions:
        box = source_window(width, height, fit, pan_x, pan_y, zoom, roll, region)
        if box is None:
            continue
        x0, y0, x1, y1 = box
        sample = out[y0:y1, x0:x1]
        low = float(np.percentile(sample, 1))
        high = float(np.percentile(sample, 99))
        if high - low < 1e-6:
            continue
        out[y0:y1, x0:x1] = normalize_near(sample)
    return out
