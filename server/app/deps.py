"""Shared request dependencies."""

from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import Settings


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def require_auth(request: Request, session: Session = Depends(get_session)) -> Session:
    from app.services.settings_store import auth_required, passphrase_matches

    if not auth_required(session):
        return session
    cookie = request.cookies.get("lkgs_session", "")
    header = request.headers.get("x-lkgs-passphrase", "")
    if cookie and passphrase_matches(session, cookie):
        return session
    if header and passphrase_matches(session, header):
        return session
    raise HTTPException(status_code=401, detail="Passphrase required")
