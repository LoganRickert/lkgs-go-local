"""Key-value settings stored in SQLite."""

import hashlib
import hmac
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Setting

DEFAULTS: dict[str, Any] = {
    "output_preset": "4k",
    "image_format": "jpg",
    "jpeg_quality": 70,
    "discovery_interval_seconds": 300,
    "advertise_host": "",
    "passphrase_hash": "",
    "upload_max_bytes": 512 * 1024 * 1024,
    "depth_model": "small",
    "video_depth_model": "small",
    "default_depth": 75.0,
    "default_video_depth": 40.0,
    "default_depth_ease": 0.0,
    "default_video_depth_ease": 0.0,
    "default_unique_on_device": False,
    "video_preset": "2k",
    "video_crf": 23,
    "video_fps": 24,
    "video_storage_bytes": 10 * 1024 * 1024 * 1024,
    "renders_paused": False,
}

MODEL_IDS = {
    "small": "depth-anything/Depth-Anything-V2-Small-hf",
    "base": "depth-anything/Depth-Anything-V2-Base-hf",
    "large": "depth-anything/Depth-Anything-V2-Large-hf",
}

DEPTH_MODELS = frozenset({*MODEL_IDS, "godepth_v2", "godepth_v2m"})


def get_all(session: Session) -> dict[str, Any]:
    rows = {row.key: row.value for row in session.scalars(select(Setting))}
    merged = dict(DEFAULTS)
    for key, raw in rows.items():
        if key in DEFAULTS:
            merged[key] = _coerce(key, raw)
        else:
            merged[key] = raw
    # A library that only had one depth model keeps that choice for videos until it is set.
    if "video_depth_model" not in rows:
        merged["video_depth_model"] = merged["depth_model"]
    return merged


def get_value(session: Session, key: str) -> Any:
    return get_all(session)[key]


def set_values(session: Session, updates: dict[str, Any]) -> dict[str, Any]:
    current = get_all(session)
    had_video_model = session.get(Setting, "video_depth_model") is not None
    for key, value in updates.items():
        if key not in DEFAULTS or key == "passphrase_hash":
            continue
        stored = _validate(key, value, current)
        current[key] = stored
        row = session.get(Setting, key)
        if row is None:
            session.add(Setting(key=key, value=_dump(stored)))
        else:
            row.value = _dump(stored)
    if not had_video_model and "video_depth_model" not in updates:
        current["video_depth_model"] = current["depth_model"]
    session.flush()
    return public_settings(current)


def public_settings(values: dict[str, Any] | None = None) -> dict[str, Any]:
    source = values if values is not None else DEFAULTS
    return {
        "output_preset": source["output_preset"],
        "image_format": source["image_format"],
        "jpeg_quality": int(source["jpeg_quality"]),
        "discovery_interval_seconds": int(source["discovery_interval_seconds"]),
        "advertise_host": source["advertise_host"],
        "upload_max_bytes": int(source["upload_max_bytes"]),
        "depth_model": source["depth_model"],
        "video_depth_model": source["video_depth_model"],
        "default_depth": float(source["default_depth"]),
        "default_video_depth": float(source["default_video_depth"]),
        "default_depth_ease": float(source["default_depth_ease"]),
        "default_video_depth_ease": float(source["default_video_depth_ease"]),
        "default_unique_on_device": bool(source.get("default_unique_on_device")),
        "video_preset": source["video_preset"],
        "video_crf": int(source["video_crf"]),
        "video_fps": int(source["video_fps"]),
        "video_storage_bytes": int(source["video_storage_bytes"]),
        "renders_paused": bool(source.get("renders_paused")),
        "passphrase_enabled": bool(source.get("passphrase_hash")),
    }


def set_passphrase(session: Session, passphrase: str) -> None:
    digest = hashlib.sha256(passphrase.encode("utf-8")).hexdigest() if passphrase else ""
    row = session.get(Setting, "passphrase_hash")
    if row is None:
        session.add(Setting(key="passphrase_hash", value=digest))
    else:
        row.value = digest
    session.flush()


def passphrase_matches(session: Session, passphrase: str) -> bool:
    stored = str(get_value(session, "passphrase_hash") or "")
    if not stored:
        return True
    digest = hashlib.sha256(passphrase.encode("utf-8")).hexdigest()
    return hmac.compare_digest(stored, digest)


def auth_required(session: Session) -> bool:
    return bool(get_value(session, "passphrase_hash"))


def _coerce(key: str, raw: str) -> Any:
    default = DEFAULTS[key]
    if isinstance(default, bool):
        return raw.lower() in {"1", "true", "yes"}
    if isinstance(default, int) and not isinstance(default, bool):
        try:
            return int(raw)
        except ValueError:
            return default
    if isinstance(default, float):
        try:
            return float(raw)
        except ValueError:
            return default
    if key in {"output_preset", "video_preset"} and raw not in {"4k", "3k", "2k", "1k"}:
        return "4k" if key == "output_preset" else "2k"
    return raw


def _dump(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _validate(key: str, value: Any, current: dict[str, Any]) -> Any:
    if key in {"output_preset", "video_preset"}:
        if value not in {"4k", "3k", "2k", "1k"}:
            label = "Video resolution" if key == "video_preset" else "resolution"
            raise ValueError(f"{label} must be 4k, 3k, 2k, or 1k")
        return value
    if key == "image_format":
        if value not in {"jpg", "png"}:
            raise ValueError("image format must be jpg or png")
        return value
    if key == "jpeg_quality":
        number = int(value)
        if number < 1 or number > 100:
            raise ValueError("JPEG quality must be from 1 to 100")
        return number
    if key == "discovery_interval_seconds":
        number = int(value)
        if number < 30:
            raise ValueError("discovery interval must be at least 30 seconds")
        return number
    if key == "upload_max_bytes":
        number = int(value)
        if number < 1_000_000:
            raise ValueError("upload limit must be at least 1 MB")
        return number
    if key in {"depth_model", "video_depth_model"}:
        if value not in DEPTH_MODELS:
            label = "Depth Model Videos" if key == "video_depth_model" else "Depth Model Photos"
            raise ValueError(f"{label} must be small, base, large, godepth_v2, or godepth_v2m")
        return value
    if key in {"default_depth", "default_video_depth"}:
        number = float(value)
        if number < 0 or number > 200:
            label = "Default Video Depth" if key == "default_video_depth" else "Default Photo Depth"
            raise ValueError(f"{label} must be from 0 to 200")
        return number
    if key in {"default_depth_ease", "default_video_depth_ease"}:
        number = float(value)
        if number < 0 or number > 1:
            label = "Default Video Depth Ease" if key == "default_video_depth_ease" else "Default Photo Depth Ease"
            raise ValueError(f"{label} must be from 0 to 1")
        return number
    if key == "advertise_host":
        return str(value or "").strip()
    if key == "video_crf":
        number = int(value)
        if number < 0 or number > 51:
            raise ValueError("Video CRF must be from 0 to 51")
        return number
    if key == "video_fps":
        number = int(value)
        if number < 1 or number > 60:
            raise ValueError("Video frame rate must be from 1 to 60")
        return number
    if key in {"renders_paused", "default_unique_on_device"}:
        return bool(value)
    if key == "video_storage_bytes":
        number = int(value)
        if number < 1024 * 1024 * 1024:
            raise ValueError("Video storage must be at least 1 GB")
        return number
    return current[key]


def depth_model_for(session: Session, photo) -> str:
    """The model for this item: its own choice, or the photo or video default."""

    chosen = str(getattr(photo, "depth_model", "") or "")
    if chosen in DEPTH_MODELS:
        return chosen
    key = "video_depth_model" if getattr(photo, "media_type", "") == "video" else "depth_model"
    value = str(get_value(session, key) or "")
    if value in DEPTH_MODELS:
        return value
    fallback = str(get_value(session, "depth_model") or "small")
    return fallback if fallback in DEPTH_MODELS else "small"


def dumps_public(session: Session) -> str:
    return json.dumps(public_settings(get_all(session)))
