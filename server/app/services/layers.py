"""Draw rectangles and text onto a framed photo and its depth map."""

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.models import Layer
from app.services.fonts import DEFAULT_FONT, load_font


def apply_layers(color: np.ndarray, disparity: np.ndarray, layers: list[Layer]) -> tuple[np.ndarray, np.ndarray]:
    """Composite enabled layers. A higher depth paints in front of a lower one."""

    rgb = color.copy()
    photo = disparity.astype(np.float32)
    depth = photo.copy()
    height, width = depth.shape
    ordered = sorted(enumerate(layers), key=lambda item: (float(item[1].depth), item[0]))
    for _, layer in ordered:
        if not layer.enabled:
            continue
        mask = _mask(width, height, layer)
        if mask is None:
            continue
        alpha = mask.astype(np.float32) * float(np.clip(layer.opacity, 0.0, 1.0))
        target = float(np.clip(layer.depth, 0.0, 1.0))
        if layer.sliced:
            alpha = np.where(photo > np.float32(target), np.float32(0), alpha)
        if float(alpha.max()) <= 0:
            continue
        paint = _color(layer.color, rgb.shape)
        alpha3 = alpha[:, :, None]
        rgb = (rgb.astype(np.float32) * (1.0 - alpha3) + paint * alpha3).astype(np.uint8)
        depth[alpha > 0.5] = target
    return rgb, depth.astype(np.float32)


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
        _draw_text(draw, layer.text, font, x0, y0, x1 - x0, y1 - y0, getattr(layer, "align", None) or "left")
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


def _draw_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, x: int, y: int, box_w: int, box_h: int, align: str) -> None:
    lines = _wrap(text, font, box_w)
    line_h = max(int(round((font.size if hasattr(font, "size") else 12) * 1.25)), 1)
    for index, line in enumerate(lines):
        top = y + index * line_h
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
