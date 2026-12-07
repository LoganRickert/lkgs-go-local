"""Find Gos with one broadcast, then remember them by serial."""

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, Device
from app.services.diagnostics import collect, store_diagnostics
from app.services.protocol import GoClient, ProtocolError, discover, serial_from_discovery

DIAGNOSTIC_INTERVAL = timedelta(hours=24)
OFFLINE_GAP = timedelta(hours=1)


def scan(session: Session, timeout: float = 2.0) -> list[Device]:
    found = discover(timeout=timeout)
    seen_ids: set[int] = set()
    now = datetime.now(timezone.utc)
    for ip, body in found:
        device = _upsert(session, ip, body, now)
        seen_ids.add(device.id)
        _maybe_diagnose(session, device, now)
    for device in session.scalars(select(Device)):
        if device.id in seen_ids:
            continue
        if device.manual and _tcp_alive(device.ip):
            _mark_online(device, now)
            seen_ids.add(device.id)
            _maybe_diagnose(session, device, now)
            continue
        if device.online:
            device.online = False
            device.last_offline_at = now
    session.flush()
    return list(session.scalars(select(Device).order_by(Device.last_seen.desc())))


def add_manual(session: Session, ip: str, label: str | None) -> Device:
    existing = session.scalar(select(Device).where(Device.ip == ip, Device.serial.is_(None)))
    if existing is None:
        existing = session.scalar(select(Device).where(Device.ip == ip))
    now = datetime.now(timezone.utc)
    if existing is None:
        existing = Device(ip=ip, label=label or None, manual=True, first_seen=now)
        session.add(existing)
    else:
        existing.manual = True
        if label:
            existing.label = label
    if _tcp_alive(ip):
        _mark_online(existing, now)
        _maybe_diagnose(session, existing, now, force=existing.last_diagnostics_at is None)
    session.flush()
    return existing


def _upsert(session: Session, ip: str, body: dict, now: datetime) -> Device:
    serial = serial_from_discovery(body)
    device = None
    if serial:
        device = session.scalar(select(Device).where(Device.serial == serial))
    if device is None:
        device = session.scalar(select(Device).where(Device.ip == ip, Device.serial.is_(None)))
    if device is None:
        device = Device(ip=ip, serial=serial, first_seen=now)
        session.add(device)
        session.flush()
    else:
        device.ip = ip
        if serial:
            device.serial = serial
    _mark_online(device, now)
    device.discovery_json = json.dumps(body)
    _log(session, device, "discovery", {"ip": ip, "serial": serial})
    return device


def _mark_online(device: Device, now: datetime) -> None:
    device.online = True
    device.last_seen = now


def _maybe_diagnose(session: Session, device: Device, now: datetime, force: bool = False) -> None:
    if not force and not _due(device, now):
        return
    try:
        bundle = collect(GoClient(device.ip, timeout=3.0))
    except (OSError, ProtocolError) as exc:
        _log(session, device, "error", {"error": str(exc)})
        return
    store_diagnostics(device, bundle)
    device.last_diagnostics_at = now
    _log(session, device, "diagnostics", bundle)


def _due(device: Device, now: datetime) -> bool:
    if device.last_diagnostics_at is None:
        return True
    last = _aware(device.last_diagnostics_at)
    if now - last >= DIAGNOSTIC_INTERVAL:
        return True
    offline = device.last_offline_at
    if offline is not None and device.online:
        gap = now - _aware(offline)
        if gap >= OFFLINE_GAP and last < _aware(offline):
            return True
    return False


def _tcp_alive(ip: str) -> bool:
    try:
        GoClient(ip, timeout=2.0).call("PSHG")
    except (OSError, ProtocolError):
        return False
    return True


def _log(session: Session, device: Device, kind: str, payload: dict) -> None:
    session.add(Activity(device_id=device.id, kind=kind, payload=json.dumps(payload)[:8000]))


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
