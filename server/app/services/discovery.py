"""Find Gos with one broadcast, then remember them by serial."""

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, Device, DeviceFile, Job
from app.services.diagnostics import collect, store_diagnostics
from app.services.protocol import GoClient, ProtocolError, discover, discover_at, serial_from_discovery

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
    remembered = list(session.scalars(select(Device)))
    for device in remembered:
        if device.id in seen_ids:
            continue
        current = session.get(Device, device.id)
        if current is None:
            continue
        heard = discover_at(current.ip, timeout=timeout)
        if heard is not None:
            reply_ip, body = heard
            claimed = _upsert(session, reply_ip, body, now)
            seen_ids.add(claimed.id)
            _maybe_diagnose(session, claimed, now)
            continue
        if _tcp_alive(current.ip):
            _mark_online(current, now)
            seen_ids.add(current.id)
            _maybe_diagnose(session, current, now)
            continue
        if current.online:
            current.online = False
            current.last_offline_at = now
    _collapse_same_address(session)
    session.flush()
    return list(session.scalars(select(Device).order_by(Device.last_seen.desc())))


def add_manual(session: Session, ip: str, label: str | None) -> Device:
    ip = ip.strip()
    now = datetime.now(timezone.utc)
    heard = discover_at(ip)
    if heard is not None:
        reply_ip, body = heard
        device = _upsert(session, reply_ip, body, now)
        device.manual = True
        if label:
            device.label = label
        _maybe_diagnose(session, device, now, force=device.last_diagnostics_at is None)
        session.flush()
        return device
    existing = session.scalar(select(Device).where(Device.ip == ip, Device.serial.is_(None)))
    if existing is None:
        existing = session.scalar(select(Device).where(Device.ip == ip))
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
    _collapse_same_address(session)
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
    _collapse_same_address(session)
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


def _collapse_same_address(session: Session) -> None:
    """One address belongs to one Go. A named row keeps the address-only duplicate."""

    rows = list(session.scalars(select(Device).order_by(Device.id)))
    by_ip: dict[str, Device] = {}
    for device in rows:
        current = session.get(Device, device.id)
        if current is None:
            continue
        prior = by_ip.get(current.ip)
        if prior is None or session.get(Device, prior.id) is None:
            by_ip[current.ip] = current
            continue
        prior = session.get(Device, prior.id)
        if prior is None:
            by_ip[current.ip] = current
            continue
        if prior.serial and not current.serial:
            _merge_device(session, prior, current)
            continue
        if current.serial and not prior.serial:
            _merge_device(session, current, prior)
            by_ip[current.ip] = current
            continue
        if not prior.serial and not current.serial:
            _merge_device(session, prior, current)


def _merge_device(session: Session, keeper: Device, extra: Device) -> None:
    if extra.id == keeper.id:
        return
    for row in list(session.scalars(select(DeviceFile).where(DeviceFile.device_id == extra.id))):
        clash = session.scalar(
            select(DeviceFile).where(DeviceFile.device_id == keeper.id, DeviceFile.basename == row.basename)
        )
        if clash is None:
            row.device_id = keeper.id
        else:
            if row.uploaded_at and (clash.uploaded_at is None or row.uploaded_at > clash.uploaded_at):
                clash.photo_id = row.photo_id or clash.photo_id
                clash.settings_hash = row.settings_hash
                clash.uploaded_at = row.uploaded_at
            session.delete(row)
    session.flush()
    for job in session.scalars(select(Job).where(Job.device_id == extra.id)):
        job.device_id = keeper.id
    for activity in session.scalars(select(Activity).where(Activity.device_id == extra.id)):
        activity.device_id = keeper.id
    if not keeper.label and extra.label:
        keeper.label = extra.label
    if extra.manual:
        keeper.manual = True
    if keeper.last_playlist_id is None and extra.last_playlist_id is not None:
        keeper.last_playlist_id = extra.last_playlist_id
    if keeper.solo_photo_id is None and extra.solo_photo_id is not None:
        keeper.solo_photo_id = extra.solo_photo_id
    if not keeper.discovery_json and extra.discovery_json:
        keeper.discovery_json = extra.discovery_json
    if not keeper.calibration_json and extra.calibration_json:
        keeper.calibration_json = extra.calibration_json
    session.delete(extra)
    session.flush()


def _log(session: Session, device: Device, kind: str, payload: dict) -> None:
    session.add(Activity(device_id=device.id, kind=kind, payload=json.dumps(payload)[:8000]))


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value
