"""Draw rectangles, text, and images onto a framed photo and its depth map."""

import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.models import Layer
from app.services.fonts import DEFAULT_FONT, load_font

ASSET_NAME = re.compile(r"^[a-f0-9]{16}\.(jpg|png)$")


def layer_dir(photo) -> Path | None:
    source = getattr(photo, "source_path", None) or getattr(photo, "portrait_path", None)
    if not source:
        return None
    return Path(source).parent / "layers"


def apply_layers(
    color: np.ndarray,
    disparity: np.ndarray,
    layers: list[Layer],
    image_dir: Path | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Composite enabled layers. A higher depth paints in front of a lower one."""

    rgb = color.copy()
    photo = disparity.astype(np.float32)
    depth = photo.copy()
    height, width = depth.shape
    ordered = sorted(enumerate(layers), key=lambda item: (float(item[1].depth), item[0]))
    for _, layer in ordered:
        if not layer.enabled:
            continue
        target = float(np.clip(layer.depth, 0.0, 1.0))
        if getattr(layer, "kind", "") == "image":
            rgba = _image_rgba(width, height, layer, image_dir)
            if rgba is None:
                continue
            alpha = rgba[:, :, 3] * float(np.clip(layer.opacity, 0.0, 1.0))
            alpha = np.where(photo > np.float32(target), np.float32(0), alpha)
            if float(alpha.max()) <= 0:
                continue
            paint = rgba[:, :, :3] * 255.0
            alpha3 = alpha[:, :, None]
            rgb = (rgb.astype(np.float32) * (1.0 - alpha3) + paint * alpha3).astype(np.uint8)
            depth[alpha > 0.5] = target
            continue
        mask = _mask(width, height, layer)
        if mask is None:
            continue
        alpha = mask.astype(np.float32) * float(np.clip(layer.opacity, 0.0, 1.0))
        alpha = np.where(photo > np.float32(target), np.float32(0), alpha)
        if float(alpha.max()) <= 0:
            continue
        paint = _color(layer.color, rgb.shape)
        alpha3 = alpha[:, :, None]
        rgb = (rgb.astype(np.float32) * (1.0 - alpha3) + paint * alpha3).astype(np.uint8)
        depth[alpha > 0.5] = target
    return rgb, depth.astype(np.float32)


def paint_layers_on_views(
    views: list[np.ndarray],
    depth: np.ndarray,
    layers: list[Layer],
    focus: float,
    depth_scale: float,
    ease: float = 0.0,
    image_dir: Path | None = None,
) -> list[np.ndarray]:
    """Draw layers onto finished views. Text and boxes show a side. Images stay flat."""

    if not views or not layers:
        return views
    height, width = views[0].shape[:2]
    photo = np.asarray(depth, np.float32)
    if photo.shape[:2] != (height, width):
        photo = np.zeros((height, width), np.float32)
    prepared = []
    ordered = sorted(enumerate(layers), key=lambda item: (float(item[1].depth), item[0]))
    for _, layer in ordered:
        if not layer.enabled:
            continue
        paint = _prepare_paint(width, height, layer, photo, image_dir)
        if paint is not None:
            prepared.append(paint)
    if not prepared:
        return views
    betas = np.linspace(-1.0, 1.0, len(views), dtype=np.float32)
    painted = []
    for beta, view in zip(betas, views):
        canvas = view.astype(np.float32)
        for alpha, color, layer_depth, thickness in prepared:
            canvas = _extrude(canvas, alpha, color, layer_depth, thickness, float(beta), focus, depth_scale, ease)
        painted.append(np.clip(canvas, 0, 255).astype(np.uint8))
    return painted


def _prepare_paint(
    width: int,
    height: int,
    layer: Layer,
    photo: np.ndarray,
    image_dir: Path | None,
) -> tuple[np.ndarray, np.ndarray, float, float] | None:
    target = float(np.clip(layer.depth, 0.0, 1.0))
    opacity = float(np.clip(layer.opacity, 0.0, 1.0))
    kind = getattr(layer, "kind", "") or ""
    thickness = 0.0 if kind == "image" else float(np.clip(getattr(layer, "thickness", 0) or 0, 0.0, 1.0))
    if kind == "image":
        rgba = _image_rgba(width, height, layer, image_dir)
        if rgba is None:
            return None
        alpha = rgba[:, :, 3] * np.float32(opacity)
        color = rgba[:, :, :3] * np.float32(255.0)
    else:
        mask = _mask(width, height, layer)
        if mask is None:
            return None
        alpha = mask.astype(np.float32) * np.float32(opacity)
        color = _color(layer.color, (height, width, 3))
    alpha = np.where(photo > np.float32(target), np.float32(0), alpha)
    if float(alpha.max()) <= 0:
        return None
    return alpha.astype(np.float32), color.astype(np.float32), target, thickness


def _extrude(
    canvas: np.ndarray,
    alpha: np.ndarray,
    color: np.ndarray,
    layer_depth: float,
    thickness: float,
    beta: float,
    focus,
    depth_scale,
    ease,
) -> np.ndarray:
    if np.ndim(focus) == 0 and np.ndim(depth_scale) == 0 and np.ndim(ease) == 0:
        front = _layer_disparity(layer_depth, float(focus), float(depth_scale), float(ease or 0)) * beta
        back_depth = min(max(layer_depth - thickness, 0.0), 1.0)
        back = _layer_disparity(back_depth, float(focus), float(depth_scale), float(ease or 0)) * beta
        front_shift = int(np.rint(front))
        back_shift = int(np.rint(back))
        if thickness > 0 and front_shift != back_shift:
            side = _smear(alpha, back_shift, front_shift)
            canvas = _over(canvas, color * np.float32(0.55), side)
        face = _shift_plane(alpha, front_shift)
        paint = color if color.ndim == 1 else _shift_plane(color, front_shift)
        return _over(canvas, paint, face)
    front_map = np.rint(_layer_disparity(layer_depth, focus, depth_scale, ease) * np.float32(beta)).astype(np.int32)
    back_depth = min(max(layer_depth - thickness, 0.0), 1.0)
    back_map = np.rint(_layer_disparity(back_depth, focus, depth_scale, ease) * np.float32(beta)).astype(np.int32)
    if thickness > 0 and not np.array_equal(front_map, back_map):
        side = _smear_maps(alpha, back_map, front_map)
        canvas = _over(canvas, color * np.float32(0.55), side)
    face = _shift_by_map(alpha, front_map)
    paint = color if color.ndim == 1 else _shift_by_map(color, front_map)
    return _over(canvas, paint, face)


def _layer_disparity(depth: float, focus, depth_scale, ease):
    from app.services.quilt import shape_disparity

    if np.ndim(focus) == 0 and np.ndim(depth_scale) == 0 and np.ndim(ease) == 0:
        return float(shape_disparity(np.float32(depth), focus, depth_scale, ease))
    plane = np.full(np.shape(focus), np.float32(depth), np.float32)
    return shape_disparity(plane, focus, depth_scale, ease)


def _shift_by_map(plane: np.ndarray, deltas: np.ndarray) -> np.ndarray:
    """Move each source pixel left by its own delta. A positive delta matches the photo warp."""

    out = np.zeros_like(plane)
    shifts = np.asarray(deltas, np.int32)
    for delta in range(int(shifts.min()), int(shifts.max()) + 1):
        chosen = shifts == delta
        if not np.any(chosen):
            continue
        if plane.ndim == 2:
            masked = np.where(chosen, plane, np.zeros((), dtype=plane.dtype))
            out = np.maximum(out, _shift_plane(masked, delta))
            continue
        masked = np.where(chosen[:, :, None], plane, np.zeros((), dtype=plane.dtype))
        shifted = _shift_plane(masked, delta)
        cover = _shift_plane(chosen.astype(np.float32), delta) > 0.5
        out = np.where(cover[:, :, None], shifted, out)
    return out


def _smear_maps(alpha: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    low = np.minimum(start, end)
    high = np.maximum(start, end)
    side = np.zeros_like(alpha)
    for delta in range(int(low.min()), int(high.max()) + 1):
        mask = ((low <= delta) & (high >= delta)).astype(alpha.dtype)
        if float(mask.max()) <= 0:
            continue
        side = np.maximum(side, _shift_plane(alpha * mask, delta))
    return side


def _shift_plane(plane: np.ndarray, delta: int) -> np.ndarray:
    """Move columns left by delta. A positive delta matches the photo warp."""

    out = np.zeros_like(plane)
    width = plane.shape[1]
    if delta >= width or delta <= -width:
        return out
    if delta >= 0:
        out[:, : width - delta] = plane[:, delta:]
    else:
        out[:, -delta:] = plane[:, : width + delta]
    return out


def _smear(alpha: np.ndarray, start: int, end: int) -> np.ndarray:
    side = np.zeros_like(alpha)
    low, high = (start, end) if start <= end else (end, start)
    for delta in range(low, high + 1):
        side = np.maximum(side, _shift_plane(alpha, delta))
    return side


def _over(dst: np.ndarray, color: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    cover = np.clip(alpha, 0.0, 1.0)[:, :, None]
    paint = np.asarray(color, np.float32)
    if paint.ndim == 1:
        paint = paint.reshape(1, 1, 3)
    return dst * (1.0 - cover) + paint * cover


def _image_rgba(width: int, height: int, layer: Layer, image_dir: Path | None) -> np.ndarray | None:
    name = str(getattr(layer, "asset", "") or "")
    if image_dir is None or not ASSET_NAME.fullmatch(name):
        return None
    path = image_dir / name
    if not path.is_file():
        return None
    try:
        with Image.open(path) as source:
            image = source.convert("RGBA")
    except (OSError, ValueError):
        return None
    x0 = int(round(layer.x * width))
    y0 = int(round(layer.y * height))
    x1 = int(round((layer.x + layer.w) * width))
    y1 = int(round((layer.y + layer.h) * height))
    box_w = x1 - x0
    box_h = y1 - y0
    if box_w < 1 or box_h < 1 or image.width < 1 or image.height < 1:
        return None
    fitted = _fit_image(image, box_w, box_h, getattr(layer, "fit", None) or "contain")
    placed = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    left = x0 + (box_w - fitted.width) // 2
    top = y0 + (box_h - fitted.height) // 2
    placed.paste(fitted, (left, top), fitted)
    curve = float(getattr(layer, "radius", 0) or 0)
    curve = min(max(curve, 0.0), 0.5) * min(box_w, box_h)
    if curve > 0:
        mask = Image.new("L", (width, height), 0)
        ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=curve, fill=255)
        alpha = np.asarray(placed.getchannel("A"), dtype=np.float32)
        alpha *= np.asarray(mask, dtype=np.float32) / 255.0
        placed.putalpha(Image.fromarray(np.clip(alpha, 0, 255).astype(np.uint8), mode="L"))
    degrees = float(getattr(layer, "rotation", 0) or 0) % 360.0
    if degrees != 0:
        placed = placed.rotate(-degrees, resample=Image.Resampling.BILINEAR, center=((x0 + x1) / 2, (y0 + y1) / 2))
    return np.asarray(placed, dtype=np.float32) / 255.0


def _fit_image(image: Image.Image, box_w: int, box_h: int, fit: str) -> Image.Image:
    scale_w = box_w / image.width
    scale_h = box_h / image.height
    scale = max(scale_w, scale_h) if fit == "cover" else min(scale_w, scale_h)
    resized = image.resize((max(int(round(image.width * scale)), 1), max(int(round(image.height * scale)), 1)), Image.Resampling.LANCZOS)
    if fit != "cover" or (resized.width == box_w and resized.height == box_h):
        return resized
    left = max((resized.width - box_w) // 2, 0)
    top = max((resized.height - box_h) // 2, 0)
    return resized.crop((left, top, left + box_w, top + box_h))


def _mask(width: int, height: int, layer: Layer) -> np.ndarray | None:
    image = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(image)
    x0 = int(round(layer.x * width))
    y0 = int(round(layer.y * height))
    x1 = int(round((layer.x + layer.w) * width))
    y1 = int(round((layer.y + layer.h) * height))
    if x1 <= x0 or y1 <= y0:
        return None
    if layer.kind == "text":
        if not layer.text.strip():
            return None
        size = max(int(round(layer.font_size * height)), 8)
        font = load_font(
            getattr(layer, "font", None) or DEFAULT_FONT,
            size,
            bool(getattr(layer, "bold", False)),
            bool(getattr(layer, "italic", False)),
        )
        _draw_text(
            draw,
            layer.text,
            font,
            x0,
            y0,
            x1 - x0,
            y1 - y0,
            getattr(layer, "align", None) or "left",
            getattr(layer, "valign", None) or "top",
        )
    else:
        curve = float(getattr(layer, "radius", 0) or 0)
        curve = min(max(curve, 0.0), 0.5) * min(x1 - x0, y1 - y0)
        if curve > 0:
            draw.rounded_rectangle((x0, y0, x1, y1), radius=curve, fill=255)
        else:
            draw.rectangle((x0, y0, x1, y1), fill=255)
    mask = np.asarray(image, dtype=np.float32) / 255.0
    clipped = np.zeros_like(mask)
    left = max(x0, 0)
    top = max(y0, 0)
    right = min(x1, width)
    bottom = min(y1, height)
    if right > left and bottom > top:
        clipped[top:bottom, left:right] = mask[top:bottom, left:right]
    degrees = float(getattr(layer, "rotation", 0) or 0) % 360.0
    if degrees == 0:
        return clipped
    turned = Image.fromarray(np.clip(clipped * 255, 0, 255).astype(np.uint8), mode="L")
    turned = turned.rotate(-degrees, resample=Image.Resampling.BILINEAR, center=((x0 + x1) / 2, (y0 + y1) / 2))
    return np.asarray(turned, dtype=np.float32) / 255.0


def _draw_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    x: int,
    y: int,
    box_w: int,
    box_h: int,
    align: str,
    valign: str,
) -> None:
    lines = _wrap(text, font, box_w)
    line_h = max(int(round((font.size if hasattr(font, "size") else 12) * 1.25)), 1)
    block = len(lines) * line_h
    if valign == "middle":
        offset = (box_h - block) / 2
    elif valign == "bottom":
        offset = box_h - block
    else:
        offset = 0
    for index, line in enumerate(lines):
        top = y + offset + index * line_h
        if top >= y + box_h and index > 0:
            break
        width = float(font.getlength(line)) if hasattr(font, "getlength") else box_w
        if align == "center":
            left = x + (box_w - width) / 2
        elif align == "right":
            left = x + box_w - width
        else:
            left = x
        draw.text((left, top), line, fill=255, font=font)


def _wrap(text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for word in paragraph.split(" "):
            trial = word if not current else f"{current} {word}"
            width = float(font.getlength(trial)) if hasattr(font, "getlength") else len(trial) * 8
            if current and width > max_width:
                lines.append(current)
                current = word
            else:
                current = trial
        lines.append(current)
    return lines


def _color(value: str, shape: tuple[int, ...]) -> np.ndarray:
    text = value.strip().lstrip("#")
    if len(text) != 6:
        text = "000000"
    try:
        red = int(text[0:2], 16)
        green = int(text[2:4], 16)
        blue = int(text[4:6], 16)
    except ValueError:
        red = green = blue = 0
    paint = np.zeros(shape, dtype=np.float32)
    paint[:, :, 0] = red
    paint[:, :, 1] = green
    paint[:, :, 2] = blue
    return paint
