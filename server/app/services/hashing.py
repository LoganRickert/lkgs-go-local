"""Source and settings hashes used to skip duplicate imports and uploads."""

import hashlib
import json
from typing import Any

from app.models import Layer, Photo
from app.services.depth_regions import regions_of
from app.services.keyframes import parsed_keyframes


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
        **({"auto_focus": True} if bool(getattr(photo, "auto_focus", False)) else {}),
        "brightness": round(float(getattr(photo, "brightness", 0) or 0), 4),
        "contrast": round(float(getattr(photo, "contrast", 0) or 0), 4),
        "saturation": round(float(getattr(photo, "saturation", 0) or 0), 4),
        "warmth": round(float(getattr(photo, "warmth", 0) or 0), 4),
        "tint": round(float(getattr(photo, "tint", 0) or 0), 4),
        "hue": round(float(getattr(photo, "hue", 0) or 0), 4),
        "depth_scale": round(float(photo.depth_scale), 4),
        **(
            {"depth_ease": round(float(getattr(photo, "depth_ease", 0) or 0), 4)}
            if abs(float(getattr(photo, "depth_ease", 0) or 0)) > 0.001
            else {}
        ),
        "depth_edge": getattr(photo, "depth_edge", None) or "",
        **(
            {"depth_model": photo.depth_model}
            if getattr(photo, "depth_model", None) in {"small", "base", "large", "godepth_v2", "godepth_v2m"}
            else {}
        ),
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
                "depth_interpolate": bool(getattr(photo, "depth_interpolate", False)),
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
        **_region_payload(photo),
        **_keyframe_payload(photo),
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
                **({} if (getattr(layer, "valign", None) or "top") == "top" else {"valign": layer.valign}),
                "radius": round(float(getattr(layer, "radius", 0) or 0), 4),
                "rotation": round(float(getattr(layer, "rotation", 0) or 0), 4),
                "depth": round(float(layer.depth), 4),
                **(
                    {"thickness": round(float(getattr(layer, "thickness", 0) or 0), 4)}
                    if abs(float(getattr(layer, "thickness", 0) or 0)) > 0.0001
                    else {}
                ),
                "blend": bool(layer.blend),
                "enabled": bool(layer.enabled),
                "order": layer.sort_order,
                **_image_payload(layer),
            }
            for layer in layers
            if layer.enabled
        ],
    }


def _image_payload(layer: Layer) -> dict[str, Any]:
    """Only an image layer carries a file. Other layers keep their old hash."""

    if layer.kind != "image":
        return {}
    fit = getattr(layer, "fit", None) or "contain"
    if fit not in {"contain", "cover"}:
        fit = "contain"
    return {"asset": getattr(layer, "asset", None) or "", "fit": fit}


def _region_payload(photo: Photo) -> dict[str, Any]:
    """Omitted when the full frame is the only depth layer, so old quilts keep their hash."""

    regions = regions_of(photo)
    if not regions:
        return {}
    items = []
    for index, region in enumerate(regions):
        item = {
            "x": round(float(region.x), 4),
            "y": round(float(region.y), 4),
            "w": round(float(region.w), 4),
            "h": round(float(region.h), 4),
            "focus": round(float(region.focus), 4),
            "depth_scale": round(float(region.depth_scale), 4),
            "depth_ease": round(float(getattr(region, "depth_ease", 0) or 0), 4),
            "order": index if getattr(region, "sort_order", None) is None else int(region.sort_order),
        }
        if bool(getattr(region, "own_depth", False)):
            item["own_depth"] = True
        if bool(getattr(region, "local_depth", False)):
            item["local_depth"] = True
        items.append(item)
    return {"depth_regions": items}


def _keyframe_payload(photo: Photo) -> dict[str, Any]:
    """Omitted while keyframes are off, so an existing video keeps its hash."""

    if not getattr(photo, "keyframes_enabled", False):
        return {}
    rows = []
    for row in parsed_keyframes(photo):
        item = {
            "time": round(float(row["time"]), 3),
            "framing": row["framing"],
            "layers": row["layers"],
        }
        if row.get("regions"):
            item["regions"] = row["regions"]
        rows.append(item)
    return {
        "keyframes_enabled": True,
        "keyframe_interval": round(float(getattr(photo, "keyframe_interval", 1) or 1), 4),
        "keyframes": rows,
    }


def settings_hash(photo: Photo, layers: list[Layer]) -> str:
    raw = json.dumps(settings_payload(photo, layers), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
