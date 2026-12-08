"""Device list, scan, playback, the optional INFO command, and reboot."""

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import require_auth
from app.models import Activity, Device
from app.serialize import activity_feed, device_out
from app.services.diagnostics import show_info
from app.services.discovery import add_manual, scan
from app.services.protocol import GoClient, ProtocolError

router = APIRouter(prefix="/api/devices")


class ManualDevice(BaseModel):
    ip: str
    label: str | None = None


class Playback(BaseModel):
    command: str
    index: int = 0


class InfoConfirm(BaseModel):
    confirm: bool = False


class DevicePatch(BaseModel):
    orientation: str | None = None


@router.get("")
def list_devices(session: Session = Depends(require_auth)) -> list[dict]:
    devices = session.scalars(select(Device).order_by(Device.online.desc(), Device.last_seen.desc())).all()
    return [device_out(session, device) for device in devices]


@router.post("/scan")
def scan_now(session: Session = Depends(require_auth)) -> list[dict]:
    devices = scan(session)
    return [device_out(session, device) for device in devices]


@router.post("")
def create_device(body: ManualDevice, session: Session = Depends(require_auth)) -> dict:
    ip = body.ip.strip()
    if not ip:
        raise HTTPException(status_code=400, detail="IP Address is required")
    device = add_manual(session, ip, body.label)
    return device_out(session, device)


@router.patch("/{device_id}")
def update_device(device_id: int, body: DevicePatch, session: Session = Depends(require_auth)) -> dict:
    device = _device(session, device_id)
    if body.orientation is not None:
        if body.orientation not in {"normal", "upside_down"}:
            raise HTTPException(status_code=400, detail="Rotation must be Normal or Upside Down")
        device.orientation = body.orientation
    return device_out(session, device)


@router.get("/{device_id}")
def get_device(device_id: int, session: Session = Depends(require_auth)) -> dict:
    device = _device(session, device_id)
    body = device_out(session, device)
    rows = session.scalars(
        select(Activity).where(Activity.device_id == device.id).order_by(Activity.id.desc()).limit(300)
    ).all()
    body["activity"] = activity_feed(rows)
    return body


@router.post("/{device_id}/diagnostics")
def refresh_diagnostics(device_id: int, session: Session = Depends(require_auth)) -> dict:
    from app.services.diagnostics import collect, store_diagnostics

    device = _device(session, device_id)
    try:
        bundle = collect(GoClient(device.ip, timeout=4.0))
    except (OSError, ProtocolError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    store_diagnostics(device, bundle)
    device.last_diagnostics_at = datetime.now(timezone.utc)
    device.online = True
    device.last_seen = device.last_diagnostics_at
    session.add(Activity(device_id=device.id, kind="diagnostics", payload=json.dumps(bundle)[:8000]))
    return device_out(session, device)


@router.post("/{device_id}/info")
def device_info(device_id: int, body: InfoConfirm, session: Session = Depends(require_auth)) -> dict:
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Confirm Show Info on Device")
    device = _device(session, device_id)
    try:
        result = show_info(GoClient(device.ip, timeout=4.0))
    except (OSError, ProtocolError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session.add(Activity(device_id=device.id, kind="info", payload=json.dumps(result)))
    return {"ack": result.get("ack"), "ok": result.get("ok"), "on_device": True}


@router.post("/{device_id}/reboot")
def reboot_device(device_id: int, body: InfoConfirm, session: Session = Depends(require_auth)) -> dict:
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Confirm Reboot")
    device = _device(session, device_id)
    try:
        reply = GoClient(device.ip, timeout=4.0).reboot()
    except (OSError, ProtocolError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session.add(
        Activity(
            device_id=device.id,
            kind="reboot",
            payload=json.dumps({"ack": reply.ack, "ok": reply.ok}),
        )
    )
    return {"ok": reply.ok, "ack": reply.ack}


@router.post("/{device_id}/playback")
def playback(device_id: int, body: Playback, session: Session = Depends(require_auth)) -> dict:
    device = _device(session, device_id)
    client = GoClient(device.ip, timeout=4.0)
    command = body.command
    try:
        if command == "play":
            reply = client.play()
        elif command == "pause":
            reply = client.pause()
        elif command == "next":
            reply = client.next_card()
        elif command == "previous":
            reply = client.previous()
        elif command == "seek":
            reply = client.seek(body.index)
        else:
            raise HTTPException(status_code=400, detail="Unknown playback command")
    except (OSError, ProtocolError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    session.add(
        Activity(
            device_id=device.id,
            kind="playback",
            payload=json.dumps({"command": command, "ack": reply.ack, "ok": reply.ok}),
        )
    )
    return {"ok": reply.ok, "ack": reply.ack, "val": reply.val}


def _device(session: Session, device_id: int) -> Device:
    device = session.get(Device, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    return device
