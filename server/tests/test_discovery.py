from sqlalchemy import select

from app.main import create_app
from app.models import Activity, Device, DeviceFile, Job
from app.services.discovery import add_manual, scan


def _session():
    app = create_app()
    session = app.state.session_factory()
    session.query(DeviceFile).delete()
    session.query(Job).delete()
    session.query(Activity).delete()
    session.query(Device).delete()
    session.commit()
    return session


def _name(name: str) -> dict:
    return {"cmd": "DISC", "rid": 1, "ack": 0, "msg": {"val": name}}


def _quiet(monkeypatch, answers: dict[str, str] | None = None):
    answers = answers or {}

    def discover_at(ip: str, timeout: float = 2.0):
        serial = answers.get(ip)
        if serial is None:
            return None
        return ip, _name(serial)

    monkeypatch.setattr("app.services.discovery.discover", lambda timeout=2.0: [])
    monkeypatch.setattr("app.services.discovery.discover_at", discover_at)
    monkeypatch.setattr("app.services.discovery._tcp_alive", lambda ip: False)
    monkeypatch.setattr("app.services.discovery._maybe_diagnose", lambda *args, **kwargs: None)


def test_adding_a_known_name_moves_that_device(monkeypatch):
    _quiet(monkeypatch, {"10.0.0.60": "LKG-E10001"})
    session = _session()
    named = Device(ip="10.0.0.6", serial="LKG-E10001", manual=False, online=True)
    rough = Device(ip="10.0.0.60", manual=True, online=True)
    session.add_all([named, rough])
    session.flush()
    session.add(DeviceFile(device_id=rough.id, basename="slot.jpg", settings_hash="abc"))
    session.add(Job(kind="display", device_id=rough.id, message="Queued"))
    session.commit()
    named_id = named.id

    device = add_manual(session, "10.0.0.60", None)
    session.commit()

    rows = list(session.scalars(select(Device)))
    assert [row.id for row in rows] == [named_id]
    assert device.id == named_id
    assert device.serial == "LKG-E10001"
    assert device.ip == "10.0.0.60"
    assert device.manual is True
    kept = session.scalar(select(DeviceFile))
    assert kept.device_id == named_id
    moved = session.scalar(select(Job))
    assert moved.device_id == named_id
    session.close()


def test_scan_joins_a_renamed_address_to_the_existing_name(monkeypatch):
    _quiet(monkeypatch, {"10.0.0.60": "LKG-E10001"})
    session = _session()
    named = Device(ip="10.0.0.6", serial="LKG-E10001", online=False)
    rough = Device(ip="10.0.0.60", manual=True, online=False)
    other = Device(ip="10.0.0.8", serial="LKG-E99999", online=True)
    session.add_all([named, rough, other])
    session.commit()

    found = scan(session, timeout=0.1)
    session.commit()

    by_serial = {row.serial: row for row in found}
    assert set(by_serial) == {"LKG-E10001", "LKG-E99999"}
    assert by_serial["LKG-E10001"].ip == "10.0.0.60"
    assert by_serial["LKG-E10001"].online is True
    assert by_serial["LKG-E99999"].ip == "10.0.0.8"
    assert by_serial["LKG-E99999"].online is False
    session.close()


def test_the_same_address_is_not_added_twice(monkeypatch):
    _quiet(monkeypatch)
    monkeypatch.setattr("app.services.discovery._tcp_alive", lambda ip: True)
    session = _session()
    first = add_manual(session, "10.0.0.60", None)
    session.commit()
    second = add_manual(session, "10.0.0.60", None)
    session.commit()
    rows = list(session.scalars(select(Device)))
    assert [row.id for row in rows] == [first.id]
    assert second.id == first.id
    assert first.online is True
    session.close()


def test_a_deleted_device_comes_back_empty(monkeypatch):
    from fastapi.testclient import TestClient

    from app.models import Playlist

    _quiet(monkeypatch, {"10.0.0.60": "LKG-E10001"})
    app = create_app()
    session = app.state.session_factory()
    session.query(DeviceFile).delete()
    session.query(Job).delete()
    session.query(Activity).delete()
    session.query(Device).delete()
    session.commit()
    playlist = Playlist(name="Evening")
    session.add(playlist)
    session.commit()
    client = TestClient(app)
    kept = client.post("/api/devices", json={"ip": "10.0.0.8"})
    assert kept.status_code == 200, kept.text
    created = client.post("/api/devices", json={"ip": "10.0.0.60", "label": "Living Room"})
    assert created.status_code == 200, created.text
    old_id = created.json()["id"]
    stored = session.get(Device, old_id)
    assert stored is not None
    stored.orientation = "upside_down"
    stored.last_playlist_id = playlist.id
    session.add(DeviceFile(device_id=old_id, basename="shown.jpg", settings_hash="abc"))
    session.add(Activity(device_id=old_id, kind="discovery", payload="{}"))
    session.add(Job(kind="display", status="done", device_id=old_id, message="Done"))
    session.commit()

    removed = client.delete(f"/api/devices/{old_id}")
    assert removed.status_code == 200, removed.text
    session.expire_all()
    assert session.get(Device, old_id) is None
    assert session.scalar(select(DeviceFile).where(DeviceFile.device_id == old_id)) is None
    assert session.scalar(select(Activity).where(Activity.device_id == old_id)) is None
    finished = session.scalar(select(Job))
    assert finished is not None
    assert finished.device_id is None

    monkeypatch.setattr(
        "app.services.discovery.discover",
        lambda timeout=2.0: [("10.0.0.60", _name("LKG-E10001"))],
    )
    scanned = client.post("/api/devices/scan")
    assert scanned.status_code == 200, scanned.text
    found = [row for row in scanned.json() if row["serial"] == "LKG-E10001"]
    assert len(found) == 1
    assert found[0]["label"] == "LKG-E10001"
    assert found[0]["orientation"] == "normal"
    assert found[0]["last_playlist_id"] is None
    session.expire_all()
    assert session.scalar(select(DeviceFile).where(DeviceFile.device_id == found[0]["id"])) is None

    client.delete(f"/api/devices/{found[0]['id']}")
    added = client.post("/api/devices", json={"ip": "10.0.0.60"})
    assert added.status_code == 200, added.text
    assert added.json()["label"] == "LKG-E10001"
    assert added.json()["orientation"] == "normal"
    assert added.json()["last_playlist_id"] is None
    session.close()
