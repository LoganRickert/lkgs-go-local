"""Pack a framed photo into the Go quilt. The browser never sees this image."""

import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.models import Layer, Photo
from app.services.decks import preset_layout, quilt_sidecar
from app.services.framing import frame_placement, paint_frame, resize_to, subject_focus
from app.services.grade import grade_rgb
from app.services.layers import layer_dir, paint_layers_on_views


def load_rgb(path: str) -> np.ndarray:
    image = Image.open(path).convert("RGB")
    return np.asarray(image)


def load_depth(path: str) -> np.ndarray:
    image = Image.open(path)
    array = np.asarray(image).astype(np.float32)
    if array.ndim == 3:
        array = array[:, :, 0]
    peak = float(array.max()) if array.size else 0.0
    if peak > 1.0:
        array = array / 255.0
    return np.clip(array, 0.0, 1.0)


def save_image(path: Path, rgb: np.ndarray, fmt: str, quality: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.fromarray(rgb, mode="RGB")
    if fmt == "png":
        image.save(path, format="PNG")
    else:
        image.save(path, format="JPEG", quality=int(quality), optimize=True)


def render_arrays(
    photo: Photo,
    layers: list[Layer],
    preset: str,
    color: np.ndarray,
    depth: np.ndarray,
) -> np.ndarray:
    """Grade, frame, and quilt one RGB frame and its depth map."""

    layout = preset_layout(preset)
    color, depth = _crop_stereo(photo, color, depth)
    if _vr180(color, photo):
        return _render_vr180(photo, layers, layout, color, depth)
    if depth.shape[:2] != color.shape[:2]:
        depth = resize_to(depth, color.shape[1], color.shape[0])
    from app.services.depth_regions import apply_local_depth, apply_own_depth

    depth = apply_own_depth(color, depth, photo)
    depth = apply_local_depth(depth, photo)
    color = grade_rgb(
        color,
        getattr(photo, "brightness", 0) or 0,
        getattr(photo, "contrast", 0) or 0,
        getattr(photo, "saturation", 0) or 0,
        getattr(photo, "warmth", 0) or 0,
        getattr(photo, "tint", 0) or 0,
        getattr(photo, "hue", 0) or 0,
    )
    tile_width = int(layout["tile_width"])
    tile_height = int(layout["tile_height"])
    placement = frame_placement(
        color.shape[1],
        color.shape[0],
        photo.fit_mode,
        photo.pan_x,
        photo.pan_y,
        photo.zoom,
        tile_width,
        tile_height,
    )
    framed, framed_depth, origin = _oversample_sides(
        color,
        depth,
        placement,
        tile_width,
        tile_height,
        _photo_margin(photo),
    )
    framed, framed_depth = _roll_frame(framed, framed_depth, _photo_roll(photo), origin, tile_width)
    center = slice(origin, origin + tile_width)
    shaped, jump, focus, scale, ease = _depth_shift(photo, framed_depth, origin, tile_width)
    edge = photo.depth_edge if photo.depth_edge in {"black", "background"} else ""
    views = [
        view[:, center]
        for view in render_forward(
            framed,
            shaped,
            int(layout["columns"]) * int(layout["rows"]),
            edge,
            jump,
        )
    ]
    views = paint_layers_on_views(
        views,
        framed_depth[:, center],
        layers,
        focus,
        scale,
        ease,
        layer_dir(photo),
    )
    return pack_views(
        views,
        columns=int(layout["columns"]),
        rows=int(layout["rows"]),
        tile_width=int(layout["tile_width"]),
        tile_height=int(layout["tile_height"]),
        canvas_width=int(layout["canvas_width"]),
        canvas_height=int(layout["canvas_height"]),
    )


def render_photo(
    photo: Photo,
    layers: list[Layer],
    preset: str,
    fmt: str,
    quality: int,
    destination: Path,
) -> tuple[Path, Path]:
    layout = preset_layout(preset)
    if photo.depth_path and Path(photo.depth_path).is_file() and photo.media_type != "quilt":
        color = load_rgb(photo.portrait_path or photo.source_path)
        depth = load_depth(photo.depth_path)
        quilt = render_arrays(photo, layers, preset, color, depth)
    else:
        quilt = load_rgb(photo.quilt_path or photo.source_path)
        quilt = resize_to(quilt, int(layout["canvas_width"]), int(layout["canvas_height"]))
    suffix = "png" if fmt == "png" else "jpg"
    image_path = destination.with_suffix(f".{suffix}")
    save_image(image_path, quilt, suffix, quality)
    sidecar = quilt_sidecar(int(layout["columns"]), int(layout["rows"]), float(layout["aspect"]))
    sidecar_path = Path(str(image_path) + ".json")
    sidecar_path.write_text(json.dumps(sidecar, indent=2) + "\n", encoding="utf-8")
    return image_path, sidecar_path


def depth_ease_width(ease: float) -> float:
    """How wide the steep part of the depth curve is. 0 ease is linear."""

    amount = min(max(float(ease or 0), 0.0), 1.0)
    return 0.12 + (1.0 - amount) * 2.5


def shape_disparity(depth, focus, depth_scale, ease=0.0):
    """Pixel shift of one depth map. Ease 0 is (depth - focus) * scale.

    Above 0, a tanh keeps that same slope at the focus and flattens both
    ends, so a near surface cannot pull the eyes as hard as the subject.
    The client relief uses the same width. Focus, scale, and ease may be
    one number or a map, so each pixel can follow its own depth layer.
    """

    focus_arr = np.asarray(focus, np.float32)
    scale_arr = np.asarray(depth_scale, np.float32)
    ease_arr = np.asarray(0.0 if ease is None else ease, np.float32)
    delta = np.asarray(depth, np.float32) - focus_arr
    linear = delta * scale_arr
    if ease_arr.ndim == 0 and float(ease_arr) <= 0:
        return linear
    if ease_arr.ndim > 0 and not np.any(ease_arr > 0):
        return linear
    amount = np.clip(ease_arr, 0.0, 1.0)
    width = np.float32(0.12) + (np.float32(1.0) - amount) * np.float32(2.5)
    eased = scale_arr * width * np.tanh(delta / np.maximum(width, np.float32(1e-6)))
    if ease_arr.ndim == 0:
        return eased
    return np.where(ease_arr <= 0, linear, eased)


def disparity_reach(focus: float, depth_scale: float, ease: float = 0.0) -> float:
    """Largest shift an outer view can ask for, after easing."""

    far = max(float(focus), 1.0 - float(focus))
    scale = abs(float(depth_scale))
    if float(ease or 0) <= 0:
        return far * scale
    width = depth_ease_width(ease)
    return abs(scale * width * math.tanh(far / width))


def _side_margin(focus: float, depth_scale: float, ease: float = 0.0) -> int:
    """Pixels a side view can shift. That is as far as extra samples can help."""

    return int(math.ceil(disparity_reach(focus, depth_scale, ease)))


def _photo_margin(photo) -> int:
    """Side samples for the strongest depth layer, so a small region is not clipped."""

    from app.services.depth_regions import largest_reach, regions_of

    ease = float(getattr(photo, "depth_ease", 0) or 0)
    # Auto focus is chosen after the frame is cropped, so the margin has to cover either extreme.
    focus = 0.0 if bool(getattr(photo, "auto_focus", False)) else float(photo.focus)
    return int(math.ceil(largest_reach(focus, float(photo.depth_scale), ease, regions_of(photo))))


def _depth_shift(photo, framed_depth: np.ndarray, origin: int, tile_width: int):
    """Shaped disparity, the jump threshold, and the curve used to shift drawings.

    With no extra depth layers this is one focus, one scale, and one ease.
    """

    from app.services.depth_regions import largest_jump, parameter_maps, regions_of

    ease = float(getattr(photo, "depth_ease", 0) or 0)
    regions = regions_of(photo)
    focus = _resolved_focus(photo, framed_depth, origin, tile_width)
    if not regions:
        shaped = shape_disparity(framed_depth, focus, photo.depth_scale, ease)
        return shaped, 0.18 * abs(float(photo.depth_scale)), focus, float(photo.depth_scale), ease
    focus_map, scale_map, ease_map = parameter_maps(
        framed_depth.shape[0],
        framed_depth.shape[1],
        focus,
        float(photo.depth_scale),
        ease,
        regions,
        origin,
        tile_width,
    )
    shaped = shape_disparity(framed_depth, focus_map, scale_map, ease_map)
    center = slice(int(origin), int(origin) + int(tile_width))
    return shaped, largest_jump(float(photo.depth_scale), regions), focus_map[:, center], scale_map[:, center], ease_map[:, center]


def _resolved_focus(photo, framed_depth: np.ndarray, origin: int, tile_width: int) -> float:
    """The slider, or the subject in the visible tile when Auto Focus is on."""

    stored = float(photo.focus)
    if not bool(getattr(photo, "auto_focus", False)):
        return stored
    tile = framed_depth[:, int(origin) : int(origin) + int(tile_width)]
    if tile.size == 0:
        return stored
    return subject_focus(tile)


def _oversample_sides(
    color: np.ndarray,
    depth: np.ndarray,
    placement,
    tile_width: int,
    tile_height: int,
    margin: int,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Add real photo and depth beside the frame when the source still has pixels there.

    The straight-on tile stays put. A side view can slide the extra columns in
    instead of cutting off the edge.
    """

    framed = paint_frame(color, placement, tile_width, tile_height)
    framed_depth = paint_frame(depth, placement, tile_width, tile_height, fill=0)
    if margin <= 0:
        return framed, framed_depth, 0
    image_height, image_width = color.shape[:2]
    x0 = min(max(int(round(placement.src_x)), 0), image_width - 1)
    y0 = min(max(int(round(placement.src_y)), 0), image_height - 1)
    x1 = min(max(int(round(placement.src_x + placement.src_w)), x0 + 1), image_width)
    y1 = min(max(int(round(placement.src_y + placement.src_h)), y0 + 1), image_height)
    src_w = x1 - x0
    dest_w = max(int(round(placement.dest_w * tile_width)), 1)
    dest_h = max(int(round(placement.dest_h * tile_height)), 1)
    dest_y = min(max(int(round(placement.dest_y * tile_height)), 0), tile_height - 1)
    out_per_src = dest_w / src_w
    take_left = min(x0, margin / out_per_src)
    take_right = min(image_width - x1, margin / out_per_src)
    left_pad = int(round(take_left * out_per_src))
    right_pad = int(round(take_right * out_per_src))
    if left_pad <= 0 and right_pad <= 0:
        return framed, framed_depth, 0
    wide_w = tile_width + left_pad + right_pad
    wide = np.zeros((tile_height, wide_w, color.shape[2]), dtype=color.dtype)
    wide_depth = np.zeros((tile_height, wide_w), dtype=np.float32)
    wide[:, left_pad : left_pad + tile_width] = framed
    wide_depth[:, left_pad : left_pad + tile_width] = framed_depth
    _paint_margin(color, depth, x0 - take_left, y0, take_left, y1 - y0, wide, wide_depth, 0, dest_y, left_pad, dest_h)
    _paint_margin(
        color,
        depth,
        float(x1),
        y0,
        take_right,
        y1 - y0,
        wide,
        wide_depth,
        left_pad + tile_width,
        dest_y,
        right_pad,
        dest_h,
    )
    return wide, wide_depth, left_pad


def _paint_margin(
    color: np.ndarray,
    depth: np.ndarray,
    src_x: float,
    src_y: int,
    src_w: float,
    src_h: int,
    wide: np.ndarray,
    wide_depth: np.ndarray,
    dest_x: int,
    dest_y: int,
    dest_w: int,
    dest_h: int,
) -> None:
    if dest_w <= 0 or src_w <= 0 or src_h <= 0:
        return
    image_height, image_width = color.shape[:2]
    x0 = min(max(int(round(src_x)), 0), image_width - 1)
    x1 = min(max(int(round(src_x + src_w)), x0 + 1), image_width)
    y0 = min(max(src_y, 0), image_height - 1)
    y1 = min(max(src_y + src_h, y0 + 1), image_height)
    y_end = min(dest_y + dest_h, wide.shape[0])
    paint_h = y_end - dest_y
    if paint_h <= 0:
        return
    wide[dest_y:y_end, dest_x : dest_x + dest_w] = resize_to(color[y0:y1, x0:x1], dest_w, paint_h)
    wide_depth[dest_y:y_end, dest_x : dest_x + dest_w] = resize_to(depth[y0:y1, x0:x1], dest_w, paint_h)


def render_forward(
    color: np.ndarray,
    disparity: np.ndarray,
    view_count: int,
    edge: str = "",
    edge_jump: float = 0.0,
) -> list[np.ndarray]:
    """Splat far to near so a closer pixel covers what is behind it."""

    if view_count < 1:
        raise ValueError("view_count must be positive")
    if view_count == 66 and not edge:
        numba_views = _render_forward_numba(color, disparity)
        if numba_views is not None:
            return numba_views
    from app.services.gpu import gpu_fallback, use_gpu

    if use_gpu():
        try:
            from app.services.quilt_gpu import render_forward_gpu

            return render_forward_gpu(color, disparity, view_count, edge, edge_jump)
        except Exception as exc:
            gpu_fallback(exc)
    return _render_forward_cpu(color, disparity, view_count, edge, edge_jump)


def _render_forward_numba(color: np.ndarray, disparity: np.ndarray) -> list[np.ndarray] | None:
    """66 full-width views from the GoDepth Numba splat. None when Numba is absent."""

    from app.services.godepth import numba_kernels

    kernels = numba_kernels()
    if kernels is None:
        return None
    render_wide, workspace = kernels
    frame = np.ascontiguousarray(color, dtype=np.uint8)
    shift = np.ascontiguousarray(disparity, dtype=np.float32)
    order = np.argsort(shift, axis=1).astype(np.int32)
    betas = np.linspace(-1.0, 1.0, 66, dtype=np.float32)
    height, width = shift.shape
    canvases, holes, hole_flags, _tiles, depth_maps, known_maps = workspace(height, width)
    render_wide(frame, shift, order, betas, canvases, holes, hole_flags, depth_maps, known_maps)
    views = []
    for index in range(66):
        wide = np.array(canvases[index], copy=True)
        if hole_flags[index]:
            softened = cv2.GaussianBlur(wide, (5, 1), 0)
            wide[holes[index].astype(bool)] = softened[holes[index].astype(bool)]
        views.append(wide)
    return views


def _render_forward_cpu(
    color: np.ndarray,
    disparity: np.ndarray,
    view_count: int,
    edge: str = "",
    edge_jump: float = 0.0,
) -> list[np.ndarray]:
    order = np.argsort(disparity, axis=1)
    betas = np.linspace(-1.0, 1.0, view_count, dtype=np.float32)
    return [_splat_view(color, disparity, order, float(beta), edge, edge_jump) for beta in betas]


def _splat_view(
    color: np.ndarray,
    disparity: np.ndarray,
    order: np.ndarray,
    beta: float,
    edge: str = "",
    edge_jump: float = 0.0,
) -> np.ndarray:
    height, width = disparity.shape
    canvas = np.zeros_like(color)
    depth_at = np.full((height, width), np.float32(1e9), np.float32)
    known = np.zeros((height, width), dtype=bool)
    columns = np.arange(width, dtype=np.float32)
    for y in range(height):
        src = order[y]
        dest = np.rint(columns[src] - disparity[y, src] * beta).astype(np.int32)
        valid = (dest >= 0) & (dest < width)
        dest = dest[valid]
        src = src[valid]
        canvas[y, dest] = color[y, src]
        depth_at[y, dest] = disparity[y, src]
        known[y, dest] = True
    return _fill_holes(canvas, depth_at, known, edge, edge_jump)


def _fill_holes(
    canvas: np.ndarray,
    depth_at: np.ndarray,
    known: np.ndarray,
    edge: str = "",
    edge_jump: float = 0.0,
) -> np.ndarray:
    holes = ~known
    if not np.any(holes):
        return canvas
    if edge not in {"black", "background"}:
        return _fill_continuous(canvas, depth_at, known, holes)
    return _fill_dropoffs(canvas, depth_at, known, holes, edge, edge_jump)


def _fill_continuous(
    canvas: np.ndarray,
    depth_at: np.ndarray,
    known: np.ndarray,
    holes: np.ndarray,
) -> np.ndarray:
    height, _width = holes.shape
    for y in range(height):
        if not holes[y].any():
            continue
        present = np.flatnonzero(known[y])
        if present.size == 0:
            continue
        missing = np.flatnonzero(holes[y])
        left = np.clip(np.searchsorted(present, missing, side="left") - 1, 0, present.size - 1)
        right = np.clip(np.searchsorted(present, missing, side="right"), 0, present.size - 1)
        left_x = present[left]
        right_x = present[right]
        choose = np.where(depth_at[y, left_x] <= depth_at[y, right_x], left_x, right_x)
        canvas[y, missing] = canvas[y, choose]
    softened = cv2.GaussianBlur(canvas, (5, 1), 0)
    canvas[holes] = softened[holes]
    return canvas


def _fill_dropoffs(
    canvas: np.ndarray,
    depth_at: np.ndarray,
    known: np.ndarray,
    holes: np.ndarray,
    edge: str,
    edge_jump: float,
) -> np.ndarray:
    """Leave a depth cliff black, or paint it with the farther side and no blur."""

    height, _width = holes.shape
    soften = np.zeros_like(known)
    for y in range(height):
        if not holes[y].any():
            continue
        present = np.flatnonzero(known[y])
        if present.size == 0:
            continue
        missing = np.flatnonzero(holes[y])
        splits = np.flatnonzero(np.diff(missing) > 1) + 1
        for run in np.split(missing, splits):
            left_i = int(np.searchsorted(present, int(run[0]), side="left") - 1)
            right_i = int(np.searchsorted(present, int(run[-1]), side="right"))
            left_x = int(present[left_i]) if left_i >= 0 else None
            right_x = int(present[right_i]) if right_i < present.size else None
            if left_x is None:
                left_x = right_x
            if right_x is None:
                right_x = left_x
            if left_x is None or right_x is None:
                continue
            jump = abs(float(depth_at[y, left_x] - depth_at[y, right_x]))
            cliff = left_x != right_x and edge_jump > 0 and jump >= edge_jump
            if cliff and edge == "black":
                continue
            choose = left_x if depth_at[y, left_x] <= depth_at[y, right_x] else right_x
            canvas[y, run] = canvas[y, choose]
            if not cliff:
                soften[y, run] = True
    if np.any(soften):
        softened = cv2.GaussianBlur(canvas, (5, 1), 0)
        canvas[soften] = softened[soften]
    return canvas


def pack_views(
    views: list[np.ndarray],
    columns: int,
    rows: int,
    tile_width: int,
    tile_height: int,
    canvas_width: int,
    canvas_height: int,
) -> np.ndarray:
    """Store views in the order invertViews false reads.

    View 0 is the leftmost view and sits in the bottom-left tile. The sequence then
    runs left to right and bottom to top, so the last view is the top-right tile.
    """

    canvas = np.zeros((canvas_height, canvas_width, 3), dtype=np.uint8)
    count = columns * rows
    chosen = views[:count]
    for index, view in enumerate(chosen):
        column = index % columns
        row_from_bottom = index // columns
        tile = view
        if (view.shape[1], view.shape[0]) != (tile_width, tile_height):
            tile = resize_to(view, tile_width, tile_height)
        x = column * tile_width
        y = canvas_height - (row_from_bottom + 1) * tile_height
        if y < 0 or x + tile_width > canvas_width:
            continue
        canvas[y : y + tile_height, x : x + tile_width] = tile
    return canvas


def _photo_roll(photo: Photo) -> float:
    from app.services.projection import clamped_roll

    return clamped_roll(getattr(photo, "view_roll", 0) or 0)


def _roll_frame(
    color: np.ndarray,
    depth: np.ndarray,
    degrees: float,
    origin: int,
    tile_width: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Turn a framed picture clockwise by degrees. Zero leaves it alone."""

    if abs(degrees) < 0.05:
        return color, depth
    center = (origin + tile_width / 2.0, color.shape[0] / 2.0)
    matrix = cv2.getRotationMatrix2D(center, -degrees, 1.0)
    size = (color.shape[1], color.shape[0])
    rolled = cv2.warpAffine(color, matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    rolled_depth = cv2.warpAffine(depth, matrix, size, flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return rolled, rolled_depth


def _vr180(color: np.ndarray, photo: Photo) -> bool:
    from app.services.projection import vr180_square

    pack = getattr(photo, "stereo_pack", "") or ""
    if pack not in {"lr", "tb"}:
        return False
    return vr180_square(int(color.shape[0]), int(color.shape[1]))


def _render_vr180(photo: Photo, layers: list[Layer], layout: dict, color: np.ndarray, depth: np.ndarray) -> np.ndarray:
    """Quilt a perspective view. The equirectangular eye is not shown flat."""

    from app.services.projection import paint_perspective

    color = grade_rgb(
        color,
        getattr(photo, "brightness", 0) or 0,
        getattr(photo, "contrast", 0) or 0,
        getattr(photo, "saturation", 0) or 0,
        getattr(photo, "warmth", 0) or 0,
        getattr(photo, "tint", 0) or 0,
        getattr(photo, "hue", 0) or 0,
    )
    if depth.shape[:2] != color.shape[:2]:
        depth = resize_to(depth, color.shape[1], color.shape[0])
    tile_width = int(layout["tile_width"])
    tile_height = int(layout["tile_height"])
    margin = _photo_margin(photo)
    roll = _photo_roll(photo)
    framed, origin = paint_perspective(
        color, photo.fit_mode, photo.pan_x, photo.pan_y, photo.zoom, tile_width, tile_height, margin, roll
    )
    framed_depth, _origin = paint_perspective(
        depth, photo.fit_mode, photo.pan_x, photo.pan_y, photo.zoom, tile_width, tile_height, margin, roll
    )
    center = slice(origin, origin + tile_width)
    shaped, jump, focus, scale, ease = _depth_shift(photo, framed_depth, origin, tile_width)
    edge = photo.depth_edge if photo.depth_edge in {"black", "background"} else ""
    views = [
        view[:, center]
        for view in render_forward(
            framed,
            shaped,
            int(layout["columns"]) * int(layout["rows"]),
            edge,
            jump,
        )
    ]
    views = paint_layers_on_views(
        views,
        framed_depth[:, center],
        layers,
        focus,
        scale,
        ease,
        layer_dir(photo),
    )
    return pack_views(
        views,
        columns=int(layout["columns"]),
        rows=int(layout["rows"]),
        tile_width=tile_width,
        tile_height=tile_height,
        canvas_width=int(layout["canvas_width"]),
        canvas_height=int(layout["canvas_height"]),
    )


def _crop_stereo(photo: Photo, color: np.ndarray, depth: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    from app.services.stereo import crop_eye, eye_box

    pack = getattr(photo, "stereo_pack", "") or ""
    eye = getattr(photo, "stereo_eye", "") or ""
    if not pack:
        return color, depth
    color = crop_eye(color, pack, eye)
    if eye_box(int(depth.shape[1]), int(depth.shape[0]), pack, eye) is not None:
        depth = crop_eye(depth, pack, eye)
    return color, depth


def write_thumbnail(source_rgb: np.ndarray, photo: Photo, destination: Path) -> None:
    from app.services.stereo import crop_eye

    source_rgb = crop_eye(source_rgb, getattr(photo, "stereo_pack", "") or "", getattr(photo, "stereo_eye", "") or "")
    if _vr180(source_rgb, photo):
        from app.services.projection import paint_perspective

        framed, _origin = paint_perspective(
            source_rgb, photo.fit_mode, photo.pan_x, photo.pan_y, photo.zoom, 180, 330, 0, _photo_roll(photo)
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(framed, mode="RGB").save(destination, format="JPEG", quality=80)
        return
    placement = frame_placement(
        source_rgb.shape[1],
        source_rgb.shape[0],
        photo.fit_mode,
        photo.pan_x,
        photo.pan_y,
        photo.zoom,
        180,
        330,
    )
    framed = paint_frame(source_rgb, placement, 180, 330)
    blank = np.zeros(framed.shape[:2], np.float32)
    framed, _blank = _roll_frame(framed, blank, _photo_roll(photo), 0, 180)
    destination.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(framed, mode="RGB").save(destination, format="JPEG", quality=80)
