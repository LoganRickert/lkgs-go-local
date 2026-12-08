"""Source and settings hashes used to skip duplicate imports and uploads."""

import hashlib
import json
from typing import Any

from app.models import Layer, Photo


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str, chunk: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def settings_payload(photo: Photo, layers: list[Layer]) -> dict[str, Any]:
    return {
        "source": photo.source_sha256,
        "media_type": photo.media_type,
        "fit_mode": photo.fit_mode,
        "pan_x": round(float(photo.pan_x), 4),
        "pan_y": round(float(photo.pan_y), 4),
        "zoom": round(float(photo.zoom), 4),
        "focus": round(float(photo.focus), 4),
        "brightness": round(float(getattr(photo, "brightness", 0) or 0), 4),
        "contrast": round(float(getattr(photo, "contrast", 0) or 0), 4),
        "saturation": round(float(getattr(photo, "saturation", 0) or 0), 4),
        "warmth": round(float(getattr(photo, "warmth", 0) or 0), 4),
        "tint": round(float(getattr(photo, "tint", 0) or 0), 4),
        "hue": round(float(getattr(photo, "hue", 0) or 0), 4),
        "depth_scale": round(float(photo.depth_scale), 4),
        "depth_edge": getattr(photo, "depth_edge", None) or "",
        "output_format": photo.output_format,
        "clip_start": round(float(getattr(photo, "clip_start", 0) or 0), 3),
        "clip_end": round(float(getattr(photo, "clip_end", 0) or 0), 3),
        "video_rotation": int(getattr(photo, "video_rotation", 0) or 0),
        **(
            {"view_roll": round(float(getattr(photo, "view_roll", 0) or 0), 2)}
            if abs(float(getattr(photo, "view_roll", 0) or 0)) > 0.001
            else {}
        ),
        "audio_gain_db": round(float(-25 if getattr(photo, "audio_gain_db", None) is None else photo.audio_gain_db), 1),
        **(
            {
                "depth_interpolate": bool(getattr(photo, "depth_interpolate", True)),
                "depth_stride": int(getattr(photo, "depth_stride", 12) or 12),
            }
            if photo.media_type == "video"
            else {}
        ),
        **(
            {
                "stereo_pack": photo.stereo_pack,
                "stereo_eye": photo.stereo_eye or "",
                "depth_source": getattr(photo, "depth_source", None) or "",
            }
            if getattr(photo, "stereo_pack", None)
            else {}
        ),
        "layers": [
            {
                "kind": layer.kind,
                "text": layer.text,
                "color": layer.color,
                "opacity": round(float(layer.opacity), 4),
                "x": round(float(layer.x), 4),
                "y": round(float(layer.y), 4),
                "w": round(float(layer.w), 4),
                "h": round(float(layer.h), 4),
                "font_size": round(float(layer.font_size), 4),
                "font": getattr(layer, "font", None) or "dejavu-sans",
                "bold": bool(getattr(layer, "bold", False)),
                "italic": bool(getattr(layer, "italic", False)),
                "align": getattr(layer, "align", None) or "left",
                "radius": round(float(getattr(layer, "radius", 0) or 0), 4),
                "rotation": round(float(getattr(layer, "rotation", 0) or 0), 4),
                "depth": round(float(layer.depth), 4),
                "blend": bool(layer.blend),
                "sliced": bool(getattr(layer, "sliced", False)),
                "enabled": bool(layer.enabled),
                "order": layer.sort_order,
            }
            for layer in layers
            if layer.enabled
        ],
    }


def settings_hash(photo: Photo, layers: list[Layer]) -> str:
    raw = json.dumps(settings_payload(photo, layers), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
