"""Photo files, tags, and the device filename for a picture."""

import io
import shutil
import uuid
from pathlib import Path

from PIL import Image, ImageOps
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


def write_preview(source: Path, destination: Path) -> tuple[int, int]:
    """Save a small JPEG preview and return the original width and height."""

    image = open_image(source)
    width, height = image.size
    image = _flatten(ImageOps.exif_transpose(image) or image)
    image.thumbnail((180, 320))
    image.save(destination, format="JPEG", quality=80)
    return width, height


def open_image(path: Path) -> Image.Image:
    image = Image.open(path)
    image.load()
    return image


def normalize_image(raw: bytes) -> tuple[bytes, str]:
    """Keep a JPEG or PNG. Everything else becomes a 90% JPEG."""

    image = Image.open(io.BytesIO(raw))
    image.load()
    kind = (image.format or "").upper()
    if kind == "PNG":
        return raw, ".png"
    if kind in {"JPEG", "MPO"}:
        return raw, ".jpg"
    rgb = _flatten(ImageOps.exif_transpose(image) or image)
    buffer = io.BytesIO()
    rgb.save(buffer, format="JPEG", quality=90)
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
