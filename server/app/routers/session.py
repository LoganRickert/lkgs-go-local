from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.deps import get_session
from app.services.settings_store import passphrase_matches, public_settings, set_passphrase
from app.services.settings_store import get_all
from app.services.video import ffmpeg_ready
from app.config import get_settings

router = APIRouter(prefix="/api/session")


class PassphraseBody(BaseModel):
    passphrase: str = ""


@router.get("")
def session_state(session: Session = Depends(get_session)) -> dict:
    values = public_settings(get_all(session))
    return {"passphrase_enabled": values["passphrase_enabled"], "video_enabled": ffmpeg_ready(get_settings())}


@router.post("")
def login(body: PassphraseBody, response: Response, session: Session = Depends(get_session)) -> dict:
    if not passphrase_matches(session, body.passphrase):
        raise HTTPException(status_code=401, detail="Passphrase does not match")
    response.set_cookie("lkgs_session", body.passphrase, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return {"ok": True}


@router.delete("")
def logout(response: Response) -> dict:
    response.delete_cookie("lkgs_session")
    return {"ok": True}


def update_passphrase(session: Session, passphrase: str | None, clear: bool) -> None:
    if clear:
        set_passphrase(session, "")
    elif passphrase is not None:
        set_passphrase(session, passphrase)
