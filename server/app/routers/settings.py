from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.deps import require_auth
from app.services.settings_store import get_all, public_settings, set_passphrase, set_values

router = APIRouter(prefix="/api/settings")


class SettingsIn(BaseModel):
    output_preset: str | None = None
    image_format: str | None = None
    jpeg_quality: int | None = None
    discovery_interval_seconds: int | None = None
    advertise_host: str | None = None
    upload_max_bytes: int | None = None
    depth_model: str | None = None
    video_depth_model: str | None = None
    default_depth: float | None = None
    default_video_depth: float | None = None
    default_depth_ease: float | None = None
    default_video_depth_ease: float | None = None
    default_unique_on_device: bool | None = None
    video_preset: str | None = None
    video_crf: int | None = None
    video_fps: int | None = None
    video_storage_bytes: int | None = None
    renders_paused: bool | None = None
    passphrase: str | None = None
    clear_passphrase: bool = False


@router.get("")
def read_settings(session: Session = Depends(require_auth)) -> dict:
    return public_settings(get_all(session))


@router.put("")
def write_settings(body: SettingsIn, session: Session = Depends(require_auth)) -> dict:
    payload = body.model_dump(exclude_none=True, exclude={"passphrase", "clear_passphrase"})
    try:
        saved = set_values(session, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.clear_passphrase:
        set_passphrase(session, "")
    elif body.passphrase is not None:
        set_passphrase(session, body.passphrase)
    return public_settings(get_all(session)) if body.passphrase is not None or body.clear_passphrase else saved
