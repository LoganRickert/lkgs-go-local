"""Photo files, tags, and the device filename for a picture."""

import io
import shutil
import uuid
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Photo
from app.services.decks import apply_quilt_marker
from app.services.hashing import settings_hash

try:
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:
    pass


def photo_dir(settings: Settings, photo_id: int) -> Path:
    path = settings.library_dir / str(photo_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def parse_tags(text: str) -> list[str]:
    parts = []
    for raw in text.replace(";", ",").split(","):
        tag = raw.strip()
        if tag and tag not in parts:
            parts.append(tag)
    return parts


def tags_text(tags: list[str]) -> str:
    return ", ".join(tag.strip() for tag in tags if tag.strip())


def ensure_basename(session: Session, photo: Photo, suffix: str, marker: str = "") -> str:
    """Device filename. A quilt marker such as _qs11x6a0.56 makes the player weave it."""

    def named(stem: str) -> str:
        return f"{apply_quilt_marker(stem, marker)}{suffix}"

    if photo.unique_on_device:
        if not photo.device_basename or photo.device_basename.startswith("slot_"):
            photo.device_basename = named(uuid.uuid4().hex)
        else:
            photo.device_basename = named(Path(photo.device_basename).stem)
        return photo.device_basename
    if photo.device_basename and photo.device_basename.startswith("slot_"):
        photo.device_basename = named(Path(photo.device_basename).stem)
        return photo.device_basename
    used = set()
    for name in session.scalars(select(Photo.device_basename)):
        if name and name.startswith("slot_"):
            used.add(name)
    number = 1
    while True:
        candidate = named(f"slot_{number:03d}")
        if candidate not in used:
            photo.device_basename = candidate
            return candidate
        number += 1


def refresh_hash(photo: Photo) -> str:
    photo.settings_hash = settings_hash(photo, list(photo.layers))
    return photo.settings_hash


# EXIF Orientation, and the same values pillow_heif stores as original_orientation.
# iPhone HEIC opens with the tag already reset to 1 and the real value kept aside,
# so ImageOps.exif_transpose never sees it.
_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def pending_orientation(image: Image.Image) -> int:
    """Return 2-8 when the pixels still need a turn, otherwise 1."""

    raw = image.info.get("original_orientation")
    if raw is not None:
        try:
            number = int(raw)
        except (TypeError, ValueError):
            number = 1
        if number in _TRANSPOSE:
            return number
    try:
        number = int(image.getexif().get(0x0112, 1) or 1)
    except (TypeError, ValueError, OSError):
        return 1
    return number if number in _TRANSPOSE else 1


def upright(image: Image.Image) -> Image.Image:
    """Turn the pixels to match the camera orientation and drop that tag."""

    method = _TRANSPOSE.get(pending_orientation(image))
    if method is None:
        return image
    turned = image.transpose(method)
    turned.info.pop("exif", None)
    turned.info.pop("original_orientation", None)
    exif = turned.getexif()
    if 0x0112 in exif:
        del exif[0x0112]
    return turned


THUMB_BOX = (180, 320)


def write_preview(source: Path, destination: Path) -> tuple[int, int]:
    """Save a small JPEG preview and return the upright width and height."""

    image = _flatten(upright(open_image(source)))
    width, height = image.size
    preview = image.copy()
    preview.thumbnail(THUMB_BOX)
    preview.save(destination, format="JPEG", quality=80)
    return width, height


def thumbnail_size(width: int, height: int) -> tuple[int, int]:
    """The size write_preview and quilt thumbnails save for this picture."""

    preview = Image.new("RGB", (max(int(width), 1), max(int(height), 1)))
    preview.thumbnail(THUMB_BOX)
    return preview.size


def quilt_layout(photo: Photo, width: int, height: int, name: str) -> tuple[int, int]:
    """Columns and rows for an uploaded quilt."""

    from app.services.decks import grid_from_sidecar, guess_quilt_layout

    if photo.sidecar_path and Path(photo.sidecar_path).is_file():
        found = grid_from_sidecar(Path(photo.sidecar_path).read_text(encoding="utf-8"))
        if found is not None:
            return found
    columns, rows, _aspect = guess_quilt_layout(name, width, height)
    return columns, rows


def crop_quilt_preview(image: Image.Image, photo: Photo, name: str) -> Image.Image:
    """One middle tile of a quilt, or the whole sheet when it does not divide."""

    from app.services.decks import center_tile

    columns, rows = quilt_layout(photo, image.width, image.height, name)
    left, top, tile_w, tile_h = center_tile(image.width, image.height, columns, rows)
    return image.crop((left, top, left + tile_w, top + tile_h))


def write_quilt_thumbnail(photo: Photo, destination: Path) -> None:
    """Save a library thumbnail from one quilt tile."""

    path = Path(photo.quilt_path or photo.source_path or "")
    if not path.is_file():
        return
    preview = _flatten(crop_quilt_preview(open_image(path), photo, path.name))
    preview.thumbnail(THUMB_BOX)
    destination.parent.mkdir(parents=True, exist_ok=True)
    preview.save(destination, format="JPEG", quality=80)


def ensure_quilt_thumbnail(photo: Photo) -> None:
    """Rewrite a quilt thumbnail that still shows the whole sheet."""

    if photo.media_type != "quilt":
        return
    path = Path(photo.quilt_path or photo.source_path or "")
    if not path.is_file():
        return
    destination = Path(photo.thumb_path) if photo.thumb_path else path.with_name("thumb.jpg")
    width = int(photo.image_width or 0)
    height = int(photo.image_height or 0)
    if width < 1 or height < 1:
        with Image.open(path) as opened:
            width, height = opened.size
    from app.services.decks import center_tile

    columns, rows = quilt_layout(photo, width, height, path.name)
    _left, _top, tile_w, tile_h = center_tile(width, height, columns, rows)
    expected = thumbnail_size(tile_w, tile_h)
    if destination.is_file():
        try:
            with Image.open(destination) as thumb:
                if thumb.size == expected:
                    if photo.thumb_path != str(destination):
                        photo.thumb_path = str(destination)
                    return
        except OSError:
            pass
    write_quilt_thumbnail(photo, destination)
    photo.thumb_path = str(destination)
    if not photo.portrait_path or Path(photo.portrait_path).name == destination.name:
        photo.portrait_path = str(destination)


def open_image(path: Path) -> Image.Image:
    image = Image.open(path)
    image.load()
    return image


def normalize_image(raw: bytes) -> tuple[bytes, str]:
    """Keep a JPEG or PNG. Everything else becomes a 90% JPEG.

    Camera orientation is baked into the pixels. A later reader must not turn the file again.
    """

    image = Image.open(io.BytesIO(raw))
    image.load()
    kind = (image.format or "").upper()
    turned = upright(image)
    if turned is image and kind == "PNG":
        return raw, ".png"
    if turned is image and kind in {"JPEG", "MPO"}:
        return raw, ".jpg"
    if kind == "PNG":
        return _encoded(turned, "PNG")
    return _encoded(_flatten(turned), "JPEG")


def orient_upload(raw: bytes, suffix: str) -> tuple[bytes, str]:
    """Apply camera orientation to a quilt file, and keep JPEG or PNG."""

    image = Image.open(io.BytesIO(raw))
    image.load()
    turned = upright(image)
    normalized = ".jpg" if suffix == ".jpeg" else suffix
    if turned is image:
        return raw, normalized
    if normalized == ".png":
        return _encoded(turned, "PNG")
    return _encoded(_flatten(turned), "JPEG")


def turn_source(photo: Photo, direction: str) -> None:
    """Turn the stored photo 90 degrees. cw is clockwise."""

    path = Path(photo.source_path)
    image = upright(open_image(path))
    method = Image.Transpose.ROTATE_270 if direction == "cw" else Image.Transpose.ROTATE_90
    turned = image.transpose(method)
    _replace_image(path, turned if path.suffix.lower() == ".png" else _flatten(turned))


def turn_layers(photo: Photo, direction: str) -> None:
    """Keep each layer on the same part of the photo after a quarter turn."""

    clockwise = direction == "cw"
    for layer in list(photo.layers):
        x, y, w, h = float(layer.x), float(layer.y), float(layer.w), float(layer.h)
        if clockwise:
            layer.x, layer.y, layer.w, layer.h = 1.0 - (y + h), x, h, w
            layer.rotation = (float(layer.rotation) + 90.0) % 360.0
        else:
            layer.x, layer.y, layer.w, layer.h = y, 1.0 - (x + w), h, w
            layer.rotation = (float(layer.rotation) - 90.0) % 360.0
    for region in list(getattr(photo, "depth_regions", []) or []):
        x, y, w, h = float(region.x), float(region.y), float(region.w), float(region.h)
        if clockwise:
            region.x, region.y, region.w, region.h = 1.0 - (y + h), x, h, w
        else:
            region.x, region.y, region.w, region.h = y, 1.0 - (x + w), h, w


def refresh_display(photo: Photo) -> None:
    """Write the editor image and the library thumbnail from the stored file."""

    source = Path(photo.source_path)
    folder = source.parent
    image = _flatten(upright(open_image(source)))
    photo.image_width, photo.image_height = image.size
    portrait = folder / "portrait.jpg"
    thumb = folder / "thumb.jpg"
    image.save(portrait, format="JPEG", quality=90)
    preview = image.copy()
    preview.thumbnail(THUMB_BOX)
    preview.save(thumb, format="JPEG", quality=80)
    photo.portrait_path = str(portrait)
    photo.thumb_path = str(thumb)


def clear_derived(photo: Photo) -> None:
    """Drop the depth map and quilt. They were built from the previous pixels.

    A video keeps its last finished file so a queued render can still be downloaded.
    """

    source = Path(photo.source_path) if photo.source_path else None
    fields = ("depth_path",) if photo.media_type == "video" else ("depth_path", "quilt_path", "sidecar_path")
    for field in fields:
        raw = getattr(photo, field) or ""
        path = Path(raw) if raw else None
        if path is not None and path.is_file() and path != source:
            path.unlink()
        setattr(photo, field, "")
    photo.depth_status = "queued"


def _replace_image(path: Path, image: Image.Image) -> None:
    buffer = io.BytesIO()
    if path.suffix.lower() == ".png":
        image.save(buffer, format="PNG")
    else:
        _flatten(image).save(buffer, format="JPEG", quality=90)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(buffer.getvalue())
    temporary.replace(path)


def _encoded(image: Image.Image, fmt: str) -> tuple[bytes, str]:
    buffer = io.BytesIO()
    if fmt == "PNG":
        image.save(buffer, format="PNG")
        return buffer.getvalue(), ".png"
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue(), ".jpg"


def _flatten(image: Image.Image) -> Image.Image:
    if image.mode == "RGB":
        return image
    if image.mode in {"RGBA", "LA"} or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    return image.convert("RGB")


def copy_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
