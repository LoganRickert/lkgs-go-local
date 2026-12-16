import io
import zipfile

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.services.jobs import run_available


def _png() -> bytes:
    image = Image.new("RGB", (80, 120), (20, 40, 80))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_download_playlist_is_json_and_photos_are_a_zip():
    import json
    import zipfile

    app = create_app()
    client = TestClient(app)
    created = client.post("/api/playlists", json={"name": "Evening"})
    assert created.status_code == 200, created.text
    playlist_id = created.json()["id"]

    plain = client.get(f"/api/playlists/{playlist_id}/export")
    assert plain.status_code == 200, plain.text
    assert plain.headers["content-type"].startswith("application/json")
    assert plain.headers["content-disposition"] == 'attachment; filename="Evening.json"'
    document = json.loads(plain.content)
    assert document["name"] == "Evening"
    assert document["items"] == []

    packed = client.get(f"/api/playlists/{playlist_id}/export?include_photos=true")
    assert packed.status_code == 200, packed.text
    assert packed.headers["content-type"].startswith("application/zip")
    assert packed.headers["content-disposition"] == 'attachment; filename="Evening.zip"'
    with zipfile.ZipFile(io.BytesIO(packed.content)) as archive:
        stored = json.loads(archive.read("playlist.json"))
    assert stored["name"] == "Evening"


def test_playlist_size_sums_rendered_files_and_counts_the_rest():
    from app.models import Photo, PlaylistItem

    app = create_app()
    client = TestClient(app)
    created = client.post("/api/playlists", json={"name": "Evening"})
    assert created.status_code == 200, created.text
    playlist_id = created.json()["id"]
    session = app.state.session_factory()
    quilt = app.state.settings.library_dir / "size" / "quilt.jpg"
    quilt.parent.mkdir(parents=True, exist_ok=True)
    quilt.write_bytes(b"x" * 2500)
    ready = Photo(title="Ready", media_type="photo", quilt_path=str(quilt), depth_status="done")
    waiting = Photo(title="Waiting", media_type="photo", depth_status="queued")
    session.add_all([ready, waiting])
    session.flush()
    session.add_all([
        PlaylistItem(playlist_id=playlist_id, photo_id=ready.id, position=0),
        PlaylistItem(playlist_id=playlist_id, photo_id=ready.id, position=1),
        PlaylistItem(playlist_id=playlist_id, photo_id=waiting.id, position=2),
    ])
    session.commit()
    session.close()
    sized = client.get(f"/api/playlists/{playlist_id}/size")
    assert sized.status_code == 200, sized.text
    assert sized.json() == {"bytes": 5000, "photos": 2, "videos": 0, "missing": 1}


def test_playlist_json_import_links_a_photo_and_lists_covers():
    import json

    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (24, 24), (9, 8, 7)).save(raw, format="PNG")
    uploaded = client.post("/api/photos", files=[("files", ("window.png", raw.getvalue(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo = uploaded.json()[0]
    document = {
        "name": "Imported Evening",
        "duration_ms": 8000,
        "transition": "Fade",
        "transition_duration_ms": 700,
        "items": [{"source_sha256": photo["source_sha256"], "title": photo["title"], "position": 0}],
    }
    imported = client.post(
        "/api/playlists/import",
        files={"file": ("playlist.json", json.dumps(document).encode(), "application/json")},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["linked"] == 1
    listed = client.get("/api/playlists")
    match = next(row for row in listed.json() if row["id"] == imported.json()["playlist_id"])
    assert match["covers"][0]["thumb_url"] is None or "/thumb" in match["covers"][0]["thumb_url"]
    assert match["count"] == 1


def test_playlist_membership_save_leaves_the_rest_of_the_photo():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("window.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    focused = client.patch(f"/api/photos/{photo_id}", json={"focus": 0.33})
    assert focused.status_code == 200, focused.text
    assert focused.json()["focus"] == 0.33
    playlist = client.post("/api/playlists", json={"name": "Evening"})
    assert playlist.status_code == 200, playlist.text
    before = client.get("/api/jobs")
    assert before.status_code == 200, before.text
    assigned = client.patch(f"/api/photos/{photo_id}", json={"playlist_ids": [playlist.json()["id"]]})
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["playlist_ids"] == [playlist.json()["id"]]
    assert assigned.json()["focus"] == 0.33
    again = client.get(f"/api/photos/{photo_id}")
    assert again.status_code == 200, again.text
    assert again.json()["focus"] == 0.33
    assert again.json()["playlist_ids"] == [playlist.json()["id"]]
    after = client.get("/api/jobs")
    assert after.status_code == 200, after.text
    assert [job["id"] for job in after.json()] == [job["id"] for job in before.json()]


def test_pause_renders_leaves_queued_depth_waiting():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("hold.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    assert client.get("/api/jobs/pause").json()["paused"] is False
    paused = client.put("/api/jobs/pause", json={"paused": True})
    assert paused.status_code == 200, paused.text
    assert paused.json()["paused"] is True
    session = app.state.session_factory()
    try:
        assert run_available(session, app.state.settings) is False
    finally:
        session.close()
    waiting = client.get("/api/jobs", params={"active": "true"})
    assert waiting.status_code == 200, waiting.text
    assert any(job["status"] == "queued" and job["kind"] == "depth" for job in waiting.json())
    resumed = client.put("/api/jobs/pause", json={"paused": False})
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["paused"] is False
    assert client.get("/api/jobs/pause").json()["paused"] is False


def test_photo_list_pages_without_loading_the_rest():
    app = create_app()
    client = TestClient(app)
    for name in ("page-alpha-one.png", "page-alpha-two.png", "page-alpha-three.png"):
        uploaded = client.post("/api/photos", files=[("files", (name, _png(), "image/png"))])
        assert uploaded.status_code == 200, uploaded.text
    first = client.get("/api/photos", params={"limit": 2, "offset": 0, "sort": "oldest", "q": "page-alpha"})
    assert first.status_code == 200, first.text
    assert first.headers["x-total-count"] == "3"
    assert [photo["title"] for photo in first.json()] == ["page-alpha-one", "page-alpha-two"]
    second = client.get("/api/photos", params={"limit": 2, "offset": 2, "sort": "oldest", "q": "page-alpha"})
    assert second.status_code == 200, second.text
    assert [photo["title"] for photo in second.json()] == ["page-alpha-three"]


def test_saving_an_uploaded_quilt_does_not_rebuild_the_sheet():
    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (40, 30), (1, 2, 3)).save(raw, format="PNG")
    uploaded = client.post("/api/photos/quilt", files={"image": ("sheet.png", raw.getvalue(), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()["id"]
    folder = app.state.settings.library_dir / str(photo_id)
    source = (folder / "source.png").read_bytes()
    sidecar = (folder / "source.png.json").read_bytes()

    saved = client.patch(f"/api/photos/{photo_id}", json={"title": "Kept"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["title"] == "Kept"
    rendered = client.post(f"/api/photos/{photo_id}/render")
    assert rendered.status_code == 200, rendered.text
    session = app.state.session_factory()
    assert run_available(session, app.state.settings) is True
    session.close()

    assert (folder / "source.png").read_bytes() == source
    assert (folder / "source.png.json").read_bytes() == sidecar
    assert not (folder / "quilt.jpg").exists()
    assert not (folder / "quilt.png").exists()


def test_delete_removes_the_photo_and_the_playlist():
    from app.models import Device, PlaylistItem

    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("gone.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    created = client.post("/api/playlists", json={"name": "Temporary"})
    assert created.status_code == 200, created.text
    playlist_id = created.json()["id"]
    added = client.post(f"/api/playlists/{playlist_id}/photos", json={"photo_ids": [photo_id]})
    assert added.status_code == 200, added.text
    session = app.state.session_factory()
    session.add(Device(ip="10.9.9.9", label="Hold", last_playlist_id=playlist_id, solo_photo_id=photo_id))
    session.commit()
    session.close()

    removed_photo = client.delete(f"/api/photos/{photo_id}")
    assert removed_photo.status_code == 200, removed_photo.text
    assert client.get(f"/api/photos/{photo_id}").status_code == 404
    listed = client.get(f"/api/playlists/{playlist_id}")
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []

    removed_playlist = client.delete(f"/api/playlists/{playlist_id}")
    assert removed_playlist.status_code == 200, removed_playlist.text
    assert client.get(f"/api/playlists/{playlist_id}").status_code == 404
    session = app.state.session_factory()
    device = session.query(Device).filter(Device.ip == "10.9.9.9").one()
    assert device.last_playlist_id is None
    assert device.solo_photo_id is None
    assert session.query(PlaylistItem).filter(PlaylistItem.photo_id == photo_id).count() == 0
    session.close()


def test_quilt_preview_is_the_middle_tile():
    import json

    app = create_app()
    client = TestClient(app)
    sheet = Image.new("RGB", (40, 20), (0, 0, 0))
    sheet.paste(Image.new("RGB", (10, 10), (10, 20, 30)), (10, 0))
    raw = io.BytesIO()
    sheet.save(raw, format="PNG")
    side = json.dumps({"quilt_settings": {"viewX": 4, "viewY": 2, "viewTotal": 8}})
    uploaded = client.post(
        "/api/photos/quilt",
        files={
            "image": ("sheet.png", raw.getvalue(), "image/png"),
            "sidecar": ("sheet.json", side.encode(), "application/json"),
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    preview = client.get(f"/api/photos/{uploaded.json()['id']}/tile")
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("image/jpeg")
    tile = Image.open(io.BytesIO(preview.content))
    assert tile.size == (10, 10)
    assert tile.getpixel((0, 0)) == (10, 20, 30)
    thumb = client.get(f"/api/photos/{uploaded.json()['id']}/thumb")
    assert thumb.status_code == 200, thumb.text
    stored = Image.open(io.BytesIO(thumb.content))
    assert stored.size == (10, 10)
    assert stored.getpixel((0, 0)) == (10, 20, 30)


def test_whole_sheet_quilt_thumbnail_is_rewritten_to_one_tile():
    import json

    app = create_app()
    client = TestClient(app)
    sheet = Image.new("RGB", (40, 20), (0, 0, 0))
    sheet.paste(Image.new("RGB", (10, 10), (10, 20, 30)), (10, 0))
    raw = io.BytesIO()
    sheet.save(raw, format="PNG")
    side = json.dumps({"quilt_settings": {"viewX": 4, "viewY": 2, "viewTotal": 8}})
    uploaded = client.post(
        "/api/photos/quilt",
        files={
            "image": ("sheet.png", raw.getvalue(), "image/png"),
            "sidecar": ("sheet.json", side.encode(), "application/json"),
        },
    )
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()["id"]
    folder = app.state.settings.library_dir / str(photo_id)
    sheet.save(folder / "thumb.jpg", format="JPEG", quality=80)
    listed = client.get("/api/photos")
    assert listed.status_code == 200, listed.text
    match = next(photo for photo in listed.json() if photo["id"] == photo_id)
    thumb = client.get(match["thumb_url"])
    assert thumb.status_code == 200, thumb.text
    stored = Image.open(io.BytesIO(thumb.content))
    assert stored.size == (10, 10)
    assert stored.getpixel((0, 0)) == (10, 20, 30)


def test_generic_quilt_downloads_as_the_image():
    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (8, 8), (9, 8, 7)).save(raw, format="PNG")
    uploaded = client.post("/api/photos/quilt", files={"image": ("sheet.png", raw.getvalue(), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()["id"]
    downloaded = client.get(f"/api/photos/{photo_id}/quilt")
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.headers["content-type"].startswith("image/png")
    assert "attachment" in downloaded.headers["content-disposition"]
    assert downloaded.content == raw.getvalue()
    original = client.get(f"/api/photos/{photo_id}/original")
    assert original.status_code == 200, original.text
    assert "attachment" in original.headers["content-disposition"]
    assert original.content == raw.getvalue()

    custom = client.post(
        "/api/photos/quilt",
        files={
            "image": ("sheet.png", raw.getvalue(), "image/png"),
            "sidecar": ("sheet.json", b'{"note":"kept","quilt_settings":{"viewX":8,"viewY":5}}', "application/json"),
        },
    )
    assert custom.status_code == 200, custom.text
    packed = client.get(f"/api/photos/{custom.json()['id']}/quilt")
    assert packed.status_code == 200, packed.text
    assert packed.headers["content-type"].startswith("application/zip")
    with zipfile.ZipFile(io.BytesIO(packed.content)) as archive:
        names = archive.namelist()
    assert any(name.endswith(".png") for name in names)
    assert any(name.endswith(".json") for name in names)


def test_weaved_upload_keeps_its_pixels_and_is_named_by_size():
    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    picture = Image.new("RGB", (40, 80), (12, 34, 56))
    picture.paste((200, 10, 10), (0, 0, 40, 40))
    picture.save(raw, format="PNG")
    uploaded = client.post("/api/photos/weaved", files={"image": ("panel.png", raw.getvalue(), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["media_type"] == "weaved"
    assert body["has_quilt"] is True
    photo_id = body["id"]
    folder = app.state.settings.library_dir / str(photo_id)
    assert (folder / "source.png").is_file()
    assert not list(folder.glob("*.json"))
    assert (folder / "source.png").read_bytes() == raw.getvalue()
    stored = Image.open(folder / "source.png")
    assert stored.size == (40, 80)
    assert stored.getpixel((0, 0)) == (200, 10, 10)
    assert stored.getpixel((0, 79)) == (12, 34, 56)
    thumb = Image.open(folder / "thumb.jpg")
    assert thumb.size == (40, 80)
    refused = client.post(f"/api/photos/{photo_id}/retry")
    assert refused.status_code == 400, refused.text

    from app.models import Photo
    from app.services.publish import _display_basename, _item_basename, _solo_basename

    session = app.state.session_factory()
    photo = session.get(Photo, photo_id)
    assert photo is not None
    assert _display_basename(photo) == "display_40x80.png"
    playlist_name, _, _ = _item_basename(photo, 0, 0, session)
    assert playlist_name == "display_001_40x80.png"
    photo.unique_on_device = True
    unique = _solo_basename(session, photo, still=False)
    assert unique.endswith("_40x80.png")
    assert "_qs" not in unique
    session.close()


def test_weaved_jpeg_is_sent_as_the_uploaded_jpeg(monkeypatch):
    from app.models import Device, Photo
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import _display_basename, publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    picture = Image.new("RGB", (40, 80), (12, 34, 56))
    picture.paste((200, 10, 10), (0, 0, 40, 40))
    picture.save(raw, format="JPEG", quality=95)
    uploaded = client.post("/api/photos/weaved", files={"image": ("panel.jpg", raw.getvalue(), "image/jpeg")})
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()["id"]
    folder = app.state.settings.library_dir / str(photo_id)
    stored = Image.open(folder / "source.jpg")
    assert stored.format == "JPEG"
    assert stored.getpixel((2, 2))[0] > 150
    assert stored.getpixel((2, 77))[2] > 40

    session = app.state.session_factory()
    photo = session.get(Photo, photo_id)
    assert photo is not None
    assert _display_basename(photo) == "display_40x80.jpg"
    device = Device(ip="10.0.0.2", label="Solo")
    session.add(device)
    session.flush()
    sync = enqueue(
        session,
        "display",
        photo_id=photo_id,
        device_id=device.id,
        force=False,
        skip_deck=True,
        message="Queued",
    )
    publish_single(session, app.state.settings, sync)
    assert sent == ["display_40x80.jpg"]
    published = Image.open(app.state.settings.publish_dir / "display_40x80.jpg")
    assert published.format == "JPEG"
    assert published.getpixel((2, 2))[0] > 150
    assert published.getpixel((2, 77))[2] > 40
    kept = Image.open(folder / "source.jpg")
    assert kept.getpixel((2, 2))[0] > 150
    sync.status = "done"
    session.commit()
    session.close()


def test_weaved_display_does_not_upload_a_sidecar(monkeypatch):
    from app.models import Device
    from app.services.decks import DECK_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    picture = Image.new("RGB", (40, 80), (12, 34, 56))
    picture.paste((200, 10, 10), (0, 0, 40, 40))
    picture.save(raw, format="PNG")
    uploaded = client.post("/api/photos/weaved", files={"image": ("panel.png", raw.getvalue(), "image/png")})
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()["id"]
    session = app.state.session_factory()
    device = Device(ip="10.0.0.2", label="Solo")
    session.add(device)
    session.flush()
    sync = enqueue(
        session,
        "display",
        photo_id=photo_id,
        device_id=device.id,
        force=False,
        skip_deck=True,
        message="Queued",
    )
    publish_single(session, app.state.settings, sync)
    assert sent == ["display_40x80.png"]
    assert not (app.state.settings.publish_dir / "display_40x80.png.json").exists()
    sent_image = Image.open(app.state.settings.publish_dir / "display_40x80.png")
    assert sent_image.getpixel((0, 0)) == (200, 10, 10)
    assert sent_image.getpixel((0, 79)) == (12, 34, 56)
    kept = Image.open(app.state.settings.library_dir / str(photo_id) / "source.png")
    assert kept.getpixel((0, 0)) == (200, 10, 10)
    sync.status = "done"
    sent.clear()
    show = enqueue(
        session,
        "display",
        photo_id=photo_id,
        device_id=device.id,
        force=True,
        skip_deck=False,
        deck_only=True,
        message="Queued",
    )
    publish_single(session, app.state.settings, show)
    assert sent == [DECK_NAME]
    show.status = "done"
    session.commit()
    session.close()


def test_quilt_without_sidecar_gets_the_go_description():
    import json

    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (32, 32), (4, 5, 6)).save(raw, format="JPEG")
    response = client.post("/api/photos/quilt", files={"image": ("plain.jpg", raw.getvalue(), "image/jpeg")})
    assert response.status_code == 200, response.text
    side = app.state.settings.library_dir / str(response.json()["id"]) / "source.jpg.json"
    settings = json.loads(side.read_text(encoding="utf-8"))["quilt_settings"]
    assert settings["viewX"] == 11
    assert settings["viewY"] == 6
    assert settings["aspect"] == 0.5625


def test_other_formats_become_jpeg():
    import app.services.library_store  # noqa: F401  (registers HEIF and AVIF)

    app = create_app()
    client = TestClient(app)
    image = Image.new("RGB", (12, 18), (8, 16, 32))
    avif = io.BytesIO()
    image.save(avif, format="AVIF")
    heif = io.BytesIO()
    image.save(heif, format="HEIF")
    response = client.post(
        "/api/photos",
        files=[
            ("files", ("phone.avif", avif.getvalue(), "image/avif")),
            ("files", ("IMG_0001.HEIC", heif.getvalue(), "image/heic")),
        ],
    )
    assert response.status_code == 200, response.text
    for photo in response.json():
        stored = app.state.settings.library_dir / str(photo["id"]) / "source.jpg"
        assert stored.exists()
        opened = Image.open(stored)
        assert opened.format == "JPEG"
        assert opened.size == (12, 18)

    png = client.post("/api/photos", files=[("files", ("keep.png", _png(), "image/png"))])
    assert png.status_code == 200, png.text
    kept = app.state.settings.library_dir / str(png.json()[0]["id"]) / "source.png"
    assert kept.exists()
    assert Image.open(kept).format == "PNG"

    junk = client.post("/api/photos", files=[("files", ("notes.heic", b"not an image", "image/heic"))])
    assert junk.status_code == 400


def test_default_depth_is_applied_when_the_map_is_ready():
    app = create_app()
    client = TestClient(app)
    saved = client.put("/api/settings", json={"default_depth": 40, "default_depth_ease": 0.4})
    assert saved.status_code == 200, saved.text
    assert saved.json()["default_depth"] == 40
    assert saved.json()["default_depth_ease"] == 0.4
    rejected = client.put("/api/settings", json={"default_depth": 250})
    assert rejected.status_code == 400
    rejected_ease = client.put("/api/settings", json={"default_depth_ease": 1.5})
    assert rejected_ease.status_code == 400

    response = client.post("/api/photos", files=[("files", ("portrait.png", _png(), "image/png"))])
    assert response.status_code == 200, response.text
    photo = response.json()[0]

    def estimator(rgb):
        height, width = rgb.shape[:2]
        column = np.linspace(0, 1, width, dtype=np.float32)
        return np.broadcast_to(column, (height, width)).copy()

    session = app.state.session_factory()
    try:
        while run_available(session, app.state.settings, estimator=estimator):
            pass
        body = client.get(f"/api/photos/{photo['id']}").json()
        assert body["depth_scale"] == 40
        assert body["suggested_depth_scale"] == 40
        assert body["depth_ease"] == 0.4
    finally:
        session.close()
        client.put("/api/settings", json={"default_depth": 75, "default_depth_ease": 0})


def test_health_and_upload_queue():
    app = create_app()
    client = TestClient(app)
    assert client.get("/api/health").json()["ok"] is True
    response = client.post("/api/photos", files=[("files", ("portrait.png", _png(), "image/png"))])
    assert response.status_code == 200, response.text
    photo = response.json()[0]
    assert photo["depth_status"] == "queued"
    assert photo["queue_position"] >= 1

    def estimator(rgb):
        height, width = rgb.shape[:2]
        column = np.linspace(0, 1, width, dtype=np.float32)
        return np.broadcast_to(column, (height, width)).copy()

    session = app.state.session_factory()
    try:
        ran = False
        while run_available(session, app.state.settings, estimator=estimator):
            ran = True
        assert ran is True
    finally:
        session.close()

    ready = client.get(f"/api/photos/{photo['id']}")
    body = ready.json()
    assert body["depth_status"] == "done"
    assert body["depth_scale"] == 75
    assert body["has_quilt"] is True
    assert body["portrait_url"]
    assert client.get(body["depth_url"]).status_code == 200

    playlist = client.post("/api/playlists", json={"name": "Evening", "transition": "Fade", "transition_duration_ms": 700, "duration_ms": 8000})
    assert playlist.status_code == 200, playlist.text
    added = client.post(f"/api/playlists/{playlist.json()['id']}/photos", json={"photo_ids": [photo["id"]]})
    assert added.json()["count"] == 1

    blocked = client.post("/api/playlists", json={"transition": "Wipe", "transition_duration_ms": 100})
    assert blocked.status_code == 400


def test_a_restart_fails_a_display_left_running():
    from app.models import Job, Photo
    from app.services.jobs import recover_interrupted_jobs

    app = create_app()
    session = app.state.session_factory()
    photo = Photo(title="image", depth_status="running", video_status="rendering")
    session.add(photo)
    session.flush()
    display = Job(
        kind="display",
        status="running",
        photo_id=photo.id,
        message="Waiting for the player to restart after display_qs11x6a0.56.jpg",
    )
    depth = Job(kind="depth", status="running", photo_id=photo.id, message="Estimating depth")
    video = Job(kind="video", status="running", photo_id=photo.id, message="Frame 3 of 10")
    done = Job(kind="publish", status="done", message="Playlist is on the device")
    session.add_all([display, depth, video, done])
    session.commit()
    display_id, depth_id, video_id, done_id, photo_id = display.id, depth.id, video.id, done.id, photo.id
    session.close()

    session = app.state.session_factory()
    recover_interrupted_jobs(session)
    session.close()

    session = app.state.session_factory()
    try:
        stored = session.get(Job, display_id)
        assert stored is not None
        assert stored.status == "failed"
        assert stored.error == "The server stopped while this was running"
        assert stored.finished_at is not None
        assert stored.message.startswith("Waiting for the player")
        assert session.get(Job, depth_id).status == "failed"
        assert session.get(Job, video_id).status == "failed"
        assert session.get(Job, done_id).status == "done"
        saved = session.get(Photo, photo_id)
        assert saved.depth_status == "failed"
        assert saved.video_status == "failed"
    finally:
        session.close()


def test_library_show_separates_photos_and_videos():
    from app.models import Photo

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    still = Photo(title="Still", media_type="photo", depth_status="done")
    clip = Photo(title="Clip", media_type="video", depth_status="done")
    session.add_all([still, clip])
    session.commit()
    still_id, clip_id = still.id, clip.id
    session.close()
    photos = client.get("/api/photos?kind=photo")
    videos = client.get("/api/photos?kind=video")
    library = client.get("/api/photos")
    assert photos.status_code == 200
    photo_ids = {item["id"] for item in photos.json()}
    video_ids = {item["id"] for item in videos.json()}
    library_ids = {item["id"] for item in library.json()}
    assert still_id in photo_ids
    assert clip_id not in photo_ids
    assert clip_id in video_ids
    assert still_id not in video_ids
    assert {still_id, clip_id} <= library_ids


def test_upside_down_turns_a_sent_photo_and_leaves_a_video(monkeypatch):
    from app.models import Device, Photo, Playlist, PlaylistItem
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import _place, publish_playlist

    sent = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    client = TestClient(app)
    settings = app.state.settings
    image = Image.new("RGB", (4, 2), (0, 0, 0))
    image.putpixel((0, 0), (255, 0, 0))
    quilt = settings.library_dir / "turned.png"
    quilt.parent.mkdir(parents=True, exist_ok=True)
    image.save(quilt, format="PNG")
    video = settings.library_dir / "clip.mp4"
    video.write_bytes(b"video-bytes")
    session = app.state.session_factory()
    photo = Photo(title="Still", quilt_path=str(quilt), depth_status="done", settings_hash="still", media_type="photo")
    clip = Photo(title="Clip", quilt_path=str(video), depth_status="done", settings_hash="clip", media_type="video")
    playlist = Playlist(name="Turn", transition="HardCut", duration_ms=8000)
    device = Device(ip="10.0.0.9", label="Go", orientation="upside_down")
    session.add_all([photo, clip, playlist, device])
    session.flush()
    session.add(PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=0))
    session.add(PlaylistItem(playlist_id=playlist.id, photo_id=clip.id, position=1))
    session.commit()
    photo_id, playlist_id, device_id = photo.id, playlist.id, device.id
    session.close()

    saved = client.patch(f"/api/devices/{device_id}", json={"orientation": "sideways"})
    assert saved.status_code == 400
    kept = client.patch(f"/api/devices/{device_id}", json={"orientation": "upside_down"})
    assert kept.status_code == 200
    assert kept.json()["orientation"] == "upside_down"

    session = app.state.session_factory()
    job = enqueue(session, "publish", playlist_id=playlist_id, device_id=device_id, force=False, message="Queued")
    publish_playlist(session, settings, job)
    session.close()

    published = settings.publish_dir / "display_001_qs11x6a0.56.png"
    turned = Image.open(published)
    assert turned.getpixel((3, 1)) == (255, 0, 0)
    assert turned.getpixel((0, 0)) == (0, 0, 0)
    turned.close()
    copied = settings.publish_dir / "display_video_01_qs11x6a0.56.mp4"
    assert copied.read_bytes() == b"video-bytes"
    assert "display_001_qs11x6a0.56.png" in sent
    assert "display_video_01_qs11x6a0.56.mp4" in sent

    again = settings.publish_dir / "again.mp4"
    _place(settings, str(video), again.name, upside_down=True)
    assert again.read_bytes() == b"video-bytes"


def test_failed_display_is_saved_before_the_error_is_logged(monkeypatch):
    from sqlalchemy import update

    from app.models import Job
    from app.services.jobs import enqueue, run_available
    from app.services.protocol import ProtocolError

    def explode(session, settings, job):
        job.message = "Sending slot_001.jpg (1 of 4)"
        session.commit()
        raise ProtocolError("the Go accepted slot_001.jpg and never downloaded http://example/media/slot_001.jpg")

    monkeypatch.setattr("app.services.publish.publish_single", explode)
    app = create_app()
    session = app.state.session_factory()
    # Older queued jobs share this database. Finish them so this display is the one that runs.
    session.execute(update(Job).where(Job.status == "queued").values(status="done", message="Drained"))
    session.commit()
    job = enqueue(session, "display", message="Queued")
    job_id = job.id
    session.close()

    session = app.state.session_factory()
    assert run_available(session, app.state.settings) is True
    session.close()

    other = app.state.session_factory()
    try:
        stored = other.get(Job, job_id)
        assert stored is not None
        assert stored.status == "failed"
        assert "never downloaded" in stored.error
        assert stored.finished_at is not None
    finally:
        other.close()


def test_a_send_does_not_wait_behind_a_render():
    from sqlalchemy import func, select, update

    from app.models import Job
    from app.services.jobs import DEVICE_KINDS, RENDER_KINDS, enqueue, run_available

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    # Older device jobs share this database and would be picked ahead of this send.
    session.execute(
        update(Job).where(Job.status == "queued", Job.kind.in_(DEVICE_KINDS)).values(status="done", message="Drained")
    )
    session.commit()
    render = enqueue(session, "quilt", message="Queued")
    send = enqueue(session, "display", message="Queued")
    session.close()

    session = app.state.session_factory()
    try:
        assert run_available(session, app.state.settings, kinds=DEVICE_KINDS) is True
        stored_send = session.get(Job, send.id)
        stored_render = session.get(Job, render.id)
        assert stored_send is not None and stored_send.status != "queued"
        assert stored_render is not None and stored_render.status == "queued"
        waiting = enqueue(session, "display", message="Queued")
    finally:
        session.close()

    response = client.post("/api/photos", files=[("files", ("portrait.png", _png(), "image/png"))])
    assert response.status_code == 200, response.text
    photo = response.json()[0]
    session = app.state.session_factory()
    try:
        depth = session.scalar(
            select(Job).where(Job.photo_id == photo["id"], Job.kind == "depth", Job.status == "queued")
        )
        assert depth is not None
        everything = session.scalar(
            select(func.count()).select_from(Job).where(Job.status == "queued", Job.id <= depth.id)
        )
        renders = session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == "queued", Job.kind.in_(RENDER_KINDS), Job.id <= depth.id)
        )
        assert int(everything or 0) > int(renders or 0)
        assert photo["queue_position"] == int(renders or 0)
        session.execute(
            update(Job).where(Job.id.in_((render.id, waiting.id))).values(status="done", message="Drained")
        )
        session.commit()
    finally:
        session.close()


def test_enqueued_job_is_visible_to_the_next_request():
    from app.models import Job
    from app.services.jobs import enqueue

    app = create_app()
    session = app.state.session_factory()
    job = enqueue(session, "quilt", message="Queued")
    other = app.state.session_factory()
    try:
        stored = other.get(Job, job.id)
        assert stored is not None
        assert stored.status == "queued"
        stored.status = "done"
        other.commit()
    finally:
        other.close()
        session.close()


def test_save_pushes_only_devices_showing_the_photo():
    from app.models import Device, Job, Photo, Playlist, PlaylistItem

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    photo = Photo(title="Shown", quilt_path="/tmp/quilt.jpg", depth_status="done")
    other = Photo(title="Other", quilt_path="/tmp/other.jpg", depth_status="done")
    session.add_all([photo, other])
    session.flush()
    playlist = Playlist(name="Evening")
    idle = Playlist(name="Idle")
    session.add_all([playlist, idle])
    session.flush()
    session.add(PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=0))
    session.add(PlaylistItem(playlist_id=idle.id, photo_id=other.id, position=0))
    playing = Device(ip="10.0.0.1", label="Playing", last_playlist_id=playlist.id)
    solo = Device(ip="10.0.0.2", label="Solo", solo_photo_id=photo.id)
    quiet = Device(ip="10.0.0.3", label="Quiet", last_playlist_id=idle.id)
    session.add_all([playing, solo, quiet])
    session.commit()
    photo_id = photo.id
    playing_id = playing.id
    solo_id = solo.id
    session.close()

    missing = client.post("/api/photos/999999/push")
    assert missing.status_code == 404
    response = client.post(f"/api/photos/{photo_id}/push")
    assert response.status_code == 200, response.text
    job_ids = response.json()["job_ids"]
    assert len(job_ids) == 2

    session = app.state.session_factory()
    jobs = [session.get(Job, job_id) for job_id in job_ids]
    found = {(job.kind, job.device_id, job.playlist_id, job.photo_id) for job in jobs}
    assert ("publish", playing_id, playlist.id, None) in found
    assert ("display", solo_id, None, photo_id) in found
    solo_job = next(job for job in jobs if job.device_id == solo_id)
    publish_job = next(job for job in jobs if job.kind == "publish")
    assert solo_job.force is False
    assert solo_job.skip_deck is True
    assert publish_job.force is False
    assert publish_job.skip_deck is True
    assert all(job.device_id != quiet.id for job in jobs)
    for job in jobs:
        job.status = "done"
    session.commit()
    session.close()


def test_display_photo_uses_display_not_slot_001(monkeypatch):
    from app.models import Device, Photo
    from app.services.decks import DECK_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    quilt = settings.library_dir / "shown.jpg"
    sidecar = settings.library_dir / "shown.jpg.json"
    quilt.parent.mkdir(parents=True, exist_ok=True)
    quilt.write_bytes(b"quilt")
    sidecar.write_text("{}", encoding="utf-8")
    session = app.state.session_factory()
    photo = Photo(
        title="Shown",
        quilt_path=str(quilt),
        sidecar_path=str(sidecar),
        device_basename="slot_003_qs11x6a0.56.jpg",
        unique_on_device=False,
        depth_status="done",
    )
    session.add(photo)
    session.flush()
    device = Device(ip="10.0.0.2", label="Solo", solo_photo_id=photo.id)
    session.add(device)
    session.flush()
    quiet = enqueue(
        session,
        "display",
        photo_id=photo.id,
        device_id=device.id,
        force=False,
        skip_deck=True,
        message="Queued",
    )
    publish_single(session, settings, quiet)
    assert sent == ["display_qs11x6a0.56.jpg"]
    assert "slot_001_qs11x6a0.56.jpg" not in sent
    quiet.status = "done"
    sent.clear()
    shown = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, shown)
    assert sent == [
        "display_qs11x6a0.56.jpg",
        DECK_NAME,
    ]
    assert photo.device_basename == "slot_003_qs11x6a0.56.jpg"
    shown.status = "done"

    sent.clear()
    saved = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=False, message="Queued")
    publish_single(session, settings, saved)
    assert sent == ["display_qs11x6a0.56.jpg"]
    saved.status = "done"

    sent.clear()
    fresh = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, fresh)
    assert sent == ["display_qs11x6a0.56.jpg", DECK_NAME]
    for job in (quiet, shown, saved, fresh):
        job.status = "done"
    session.commit()
    session.close()


def test_sync_photo_and_sync_video_use_the_unique_name(monkeypatch):
    from app.models import Device, Photo
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import _solo_basename, publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    video = settings.library_dir / "clip.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"video")
    session = app.state.session_factory()
    photo = Photo(
        title="Clip",
        media_type="video",
        quilt_path=str(video),
        unique_on_device=True,
        depth_status="done",
    )
    device = Device(ip="10.0.0.9", label="Go")
    session.add_all([photo, device])
    session.flush()
    first_job = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, first_job)
    assert sent[0].endswith("_qs11x6a0.56.mp4")
    assert not sent[0].startswith("display")
    assert photo.device_basename == sent[0]
    first = sent[0]
    first_job.status = "done"
    sent.clear()
    again = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, again)
    assert sent[0] == first
    still = _solo_basename(session, photo, still=True)
    assert still.endswith("_qs11x6a0.56.jpg")
    assert still[:-4] == first[:-4]
    again.status = "done"
    session.commit()
    session.close()


def test_play_playlist_keeps_a_unique_video_already_on_the_device(monkeypatch):
    import json

    from app.models import Device, Photo, Playlist, PlaylistItem
    from app.services.decks import DECK_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_playlist, publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    video = settings.library_dir / "clip.mp4"
    still = settings.library_dir / "still.jpg"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"video")
    still.write_bytes(b"still")
    session = app.state.session_factory()
    clip = Photo(
        title="Clip",
        media_type="video",
        quilt_path=str(video),
        unique_on_device=True,
        depth_status="done",
        settings_hash="clip",
    )
    photo = Photo(
        title="Still",
        media_type="photo",
        quilt_path=str(still),
        unique_on_device=False,
        depth_status="done",
        settings_hash="still",
    )
    playlist = Playlist(name="Show", transition="HardCut", duration_ms=8000)
    device = Device(ip="10.0.0.9", label="Go")
    session.add_all([clip, photo, playlist, device])
    session.flush()
    display = enqueue(session, "display", photo_id=clip.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, display)
    unique = sent[0]
    assert unique.endswith("_qs11x6a0.56.mp4")
    assert not unique.startswith("display")
    display.status = "done"
    session.add_all(
        [
            PlaylistItem(playlist_id=playlist.id, photo_id=clip.id, position=0),
            PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=1),
        ]
    )
    session.flush()
    sent.clear()
    play = enqueue(
        session,
        "publish",
        playlist_id=playlist.id,
        device_id=device.id,
        force=False,
        message="Queued",
    )
    publish_playlist(session, settings, play)
    assert unique not in sent
    assert not any(name.startswith("display_video") for name in sent)
    assert any(name.startswith("display_001") for name in sent)
    deck = json.loads((settings.publish_dir / DECK_NAME).read_text())
    assert deck["cards"][0]["path"] == unique
    play.status = "done"
    sent.clear()
    sync = enqueue(
        session,
        "publish",
        playlist_id=playlist.id,
        device_id=device.id,
        force=True,
        message="Queued",
    )
    fresh_path = settings.library_dir / "fresh.jpg"
    fresh_path.write_bytes(b"fresh")
    fresh = Photo(
        title="Fresh",
        media_type="photo",
        quilt_path=str(fresh_path),
        unique_on_device=True,
        depth_status="done",
        settings_hash="fresh",
    )
    session.add(fresh)
    session.flush()
    session.add(PlaylistItem(playlist_id=playlist.id, photo_id=fresh.id, position=2))
    session.flush()
    publish_playlist(session, settings, sync)
    assert unique not in sent
    assert fresh.device_basename in sent
    assert any(name.startswith("display_001") for name in sent)
    sync.status = "done"
    session.commit()
    session.close()


def test_a_photo_does_not_replace_a_unique_video_with_black(monkeypatch):
    from datetime import datetime, timezone

    from app.models import Device, DeviceFile, Photo
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    def fake_black(settings, preset, fps, crf):
        path = settings.data_dir / "black" / "stub.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"black")
        return path

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.video.black_video", fake_black)

    app = create_app()
    settings = app.state.settings
    still = settings.library_dir / "still.jpg"
    still.parent.mkdir(parents=True, exist_ok=True)
    still.write_bytes(b"still")
    session = app.state.session_factory()
    photo = Photo(title="Still", media_type="photo", quilt_path=str(still), depth_status="done", settings_hash="still")
    clip = Photo(
        title="Clip",
        media_type="video",
        quilt_path=str(still),
        unique_on_device=True,
        device_basename="display_video_saved_qs11x6a0.56.mp4",
        depth_status="done",
        settings_hash="clip",
    )
    numbered = Photo(
        title="Numbered",
        media_type="video",
        quilt_path=str(still),
        unique_on_device=False,
        depth_status="done",
        settings_hash="numbered",
    )
    device = Device(ip="10.0.0.9", label="Go")
    session.add_all([photo, clip, numbered, device])
    session.flush()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            DeviceFile(
                device_id=device.id,
                photo_id=clip.id,
                basename="display_video_saved_qs11x6a0.56.mp4",
                settings_hash="clip",
                uploaded_at=now,
            ),
            DeviceFile(
                device_id=device.id,
                photo_id=clip.id,
                basename="aa11bb22cc33dd44ee55ff6677889900_qs11x6a0.56.mp4",
                settings_hash="clip",
                uploaded_at=now,
            ),
            DeviceFile(
                device_id=device.id,
                photo_id=numbered.id,
                basename="display_video_01_qs11x6a0.56.mp4",
                settings_hash="numbered",
                uploaded_at=now,
            ),
        ]
    )
    session.flush()
    job = enqueue(session, "display", photo_id=photo.id, device_id=device.id, force=True, message="Queued")
    publish_single(session, settings, job)
    assert "display_video_saved_qs11x6a0.56.mp4" not in sent
    assert "aa11bb22cc33dd44ee55ff6677889900_qs11x6a0.56.mp4" not in sent
    assert "display_video_01_qs11x6a0.56.mp4" in sent
    assert (settings.publish_dir / "display_video_01_qs11x6a0.56.mp4").read_bytes() == b"black"
    job.status = "done"
    session.commit()
    session.close()


def test_playlist_play_does_not_send_a_quilt_sidecar(monkeypatch):
    from app.models import Device, Photo, Playlist, PlaylistItem
    from app.services.decks import DECK_NAME, TOOLKIT_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_playlist

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    quilt = settings.library_dir / "evening.jpg"
    sidecar = settings.library_dir / "evening.jpg.json"
    quilt.parent.mkdir(parents=True, exist_ok=True)
    quilt.write_bytes(b"quilt")
    sidecar.write_text("{}", encoding="utf-8")
    session = app.state.session_factory()
    photo = Photo(
        title="Evening Photo",
        quilt_path=str(quilt),
        sidecar_path=str(sidecar),
        device_basename="slot_004_qs11x6a0.56.jpg",
        depth_status="done",
    )
    session.add(photo)
    playlist = Playlist(name="Evening", transition="Fade", transition_duration_ms=700, duration_ms=8000)
    session.add(playlist)
    session.flush()
    session.add(PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=0))
    device = Device(ip="10.0.0.2", label="Go")
    session.add(device)
    session.flush()
    job = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, job)
    assert sent == ["display_001_qs11x6a0.56.jpg", DECK_NAME]
    assert TOOLKIT_NAME not in sent
    assert photo.device_basename == "slot_004_qs11x6a0.56.jpg"
    assert all(not name.endswith(".jpg.json") for name in sent)
    job.status = "done"
    device.last_playlist_id = None
    device.solo_photo_id = photo.id
    sent.clear()
    returned = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, returned)
    assert sent == [DECK_NAME]
    assert TOOLKIT_NAME not in sent
    returned.status = "done"
    sent.clear()
    again = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, again)
    assert sent == []
    assert again.message == "Playlist is already on the device"
    again.status = "done"

    playlist.duration_ms = 12000
    sent.clear()
    timed = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, timed)
    assert sent == [DECK_NAME]
    timed.status = "done"

    quilt.touch()
    sent.clear()
    edited = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, edited)
    assert sent == ["display_001_qs11x6a0.56.jpg"]
    edited.status = "done"

    photo.settings_hash = "saved-in-place"
    sent.clear()
    held = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, held)
    assert sent == []
    assert held.message == "Playlist is already on the device"
    held.status = "done"

    playlist.name = "Night"
    sent.clear()
    renamed = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, renamed)
    assert sent == []
    assert renamed.message == "Playlist is already on the device"
    renamed.status = "done"

    playlist.duration_ms = 15000
    quilt.touch()
    sent.clear()
    saved = enqueue(
        session,
        "publish",
        playlist_id=playlist.id,
        device_id=device.id,
        force=False,
        skip_deck=True,
        message="Queued",
    )
    publish_playlist(session, settings, saved)
    assert sent == ["display_001_qs11x6a0.56.jpg"]
    saved.status = "done"

    sent.clear()
    forced = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=True, message="Queued")
    publish_playlist(session, settings, forced)
    assert sent == ["display_001_qs11x6a0.56.jpg", DECK_NAME]
    assert TOOLKIT_NAME not in sent
    for finished in (job, returned, again, timed, edited, held, renamed, saved, forced):
        finished.status = "done"
    session.commit()
    session.close()


def test_play_uploads_only_quilts_rendered_after_the_last_send(monkeypatch):
    from sqlalchemy import select

    from app.models import Device, Job, Photo, Playlist, PlaylistItem
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_playlist

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    still = settings.library_dir / "still.jpg"
    video = settings.library_dir / "clip.mp4"
    still.parent.mkdir(parents=True, exist_ok=True)
    still.write_bytes(b"still-v1")
    video.write_bytes(b"video-v1")
    session = app.state.session_factory()
    photo = Photo(title="Still", media_type="photo", quilt_path=str(still), depth_status="done", settings_hash="still")
    clip = Photo(title="Clip", media_type="video", quilt_path=str(video), depth_status="done", settings_hash="clip")
    playlist = Playlist(name="Show", transition="HardCut", duration_ms=8000)
    device = Device(ip="10.0.0.9", label="Go")
    session.add_all([photo, clip, playlist, device])
    session.flush()
    session.add_all(
        [
            PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=0),
            PlaylistItem(playlist_id=playlist.id, photo_id=clip.id, position=1),
        ]
    )
    session.flush()
    first = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, first)
    assert any(name.startswith("display_001") for name in sent)
    assert any(name.startswith("display_video_01") for name in sent)
    first.status = "done"
    sent.clear()

    clip.settings_hash = "saved-not-rendered"
    still.touch()
    played = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, played)
    assert any(name.startswith("display_001") for name in sent)
    assert not any(name.startswith("display_video") for name in sent)
    assert session.scalar(select(Job).where(Job.kind == "video", Job.photo_id == clip.id)) is None
    played.status = "done"
    sent.clear()

    video.write_bytes(b"video-v2")
    again = enqueue(session, "publish", playlist_id=playlist.id, device_id=device.id, force=False, message="Queued")
    publish_playlist(session, settings, again)
    assert any(name.startswith("display_video_01") for name in sent)
    assert not any(name.startswith("display_001") for name in sent)
    assert session.scalar(select(Job).where(Job.kind == "video", Job.photo_id == clip.id)) is None
    again.status = "done"
    session.commit()
    session.close()


def test_volume_defaults_to_minus_twenty_five_decibels():
    app = create_app()
    client = TestClient(app)
    response = client.post("/api/photos", files=[("files", ("portrait.png", _png(), "image/png"))])
    assert response.status_code == 200, response.text
    photo = response.json()[0]
    assert photo["audio_gain_db"] == -25
    louder = client.patch(f"/api/photos/{photo['id']}", json={"audio_gain_db": 40})
    assert louder.status_code == 200, louder.text
    assert louder.json()["audio_gain_db"] == 10
    quieter = client.patch(f"/api/photos/{photo['id']}", json={"audio_gain_db": -90})
    assert quieter.json()["audio_gain_db"] == -60


def test_a_time_past_the_video_becomes_the_video_length():
    from app.models import Photo

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    photo = Photo(title="Clip", media_type="video", source_duration=12.5, clip_start=0, clip_end=12.5, depth_status="done")
    session.add(photo)
    session.commit()
    photo_id = photo.id
    session.close()

    too_long = client.patch(f"/api/photos/{photo_id}", json={"clip_start": 40, "clip_end": 80})
    assert too_long.status_code == 200, too_long.text
    assert too_long.json()["source_duration"] == 12.5
    assert too_long.json()["clip_start"] == 12.5
    assert too_long.json()["clip_end"] == 12.5
    shorter = client.patch(f"/api/photos/{photo_id}", json={"clip_start": 1, "clip_end": 4})
    assert shorter.status_code == 200, shorter.text
    assert shorter.json()["clip_start"] == 1
    assert shorter.json()["clip_end"] == 4


def test_a_video_can_turn_depth_interpolation_off_and_limit_the_skip():
    from app.models import Photo

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    photo = Photo(title="Clip", media_type="video", depth_status="done")
    session.add(photo)
    session.commit()
    photo_id = photo.id
    session.close()

    created = client.get(f"/api/photos/{photo_id}")
    assert created.status_code == 200, created.text
    assert created.json()["depth_interpolate"] is False

    saved = client.patch(f"/api/photos/{photo_id}", json={"depth_interpolate": False, "depth_stride": 900})
    assert saved.status_code == 200, saved.text
    assert saved.json()["depth_interpolate"] is False
    assert saved.json()["depth_stride"] == 240
    again = client.patch(f"/api/photos/{photo_id}", json={"depth_interpolate": True, "depth_stride": 12})
    assert again.status_code == 200, again.text
    assert again.json()["depth_interpolate"] is True
    assert again.json()["depth_stride"] == 12


def test_cancel_stops_a_queued_depth_and_names_it():
    from sqlalchemy import select

    from app.models import Job

    app = create_app()
    client = TestClient(app)
    response = client.post("/api/photos", files=[("files", ("portrait.png", _png(), "image/png"))])
    assert response.status_code == 200, response.text
    photo = response.json()[0]
    session = app.state.session_factory()
    job = session.scalar(
        select(Job).where(Job.photo_id == photo["id"], Job.kind == "depth", Job.status == "queued")
    )
    assert job is not None
    job_id = job.id
    session.close()

    listed = client.get("/api/jobs?active=true")
    assert listed.status_code == 200, listed.text
    match = next(item for item in listed.json() if item["id"] == job_id)
    assert match["photo_title"] == photo["title"]
    assert match["kind"] == "depth"

    cancelled = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    body = client.get(f"/api/photos/{photo['id']}").json()
    assert body["depth_status"] == "failed"
    again = client.get("/api/jobs?active=true").json()
    assert all(item["id"] != job_id for item in again)


def test_cancel_stops_a_queued_display():
    from app.models import Job
    from app.services.jobs import enqueue

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    job = enqueue(session, "display", message="Queued")
    job_id = job.id
    session.close()

    response = client.post(f"/api/jobs/{job_id}/cancel")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["error"] == ""
    assert body["message"] == "Cancelled"

    session = app.state.session_factory()
    try:
        stored = session.get(Job, job_id)
        assert stored is not None
        assert stored.status == "cancelled"
    finally:
        session.close()


def test_cancelled_send_is_not_stored_as_a_failure(monkeypatch):
    from sqlalchemy import update

    from app.models import Job
    from app.services.jobs import enqueue, run_available
    from app.services.publish import _stop_if_cancelled

    def send(session, settings, job):
        session.execute(update(Job).where(Job.id == job.id).values(status="cancelled"))
        session.commit()
        _stop_if_cancelled(session, job)

    monkeypatch.setattr("app.services.publish.publish_single", send)
    app = create_app()
    session = app.state.session_factory()
    session.execute(update(Job).where(Job.status == "queued").values(status="done", message="Drained"))
    session.commit()
    job = enqueue(session, "display", message="Queued")
    job_id = job.id
    assert run_available(session, app.state.settings) is True
    session.close()

    other = app.state.session_factory()
    try:
        stored = other.get(Job, job_id)
        assert stored is not None
        assert stored.status == "cancelled"
        assert stored.error == ""
        assert stored.finished_at is not None
    finally:
        other.close()


def test_file_sends_collapse_into_one_activity_line():
    import json
    from datetime import datetime, timedelta, timezone

    from app.models import Activity
    from app.serialize import activity_feed

    now = datetime(2026, 12, 7, 0, 7, tzinfo=timezone.utc)
    names = ["display_002_qs11x6a0.56.jpg", "display_001_qs11x6a0.56.jpg", "server.deck", "currentlyPlaying.json"]
    rows = [
        Activity(
            id=20 - index,
            kind="getm",
            created_at=now - timedelta(seconds=15 * index),
            payload=json.dumps({"name": name, "ack": 0, "ok": True}),
        )
        for index, name in enumerate(names)
    ]
    rows.append(
        Activity(
            id=1,
            kind="playback",
            created_at=now - timedelta(minutes=30),
            payload=json.dumps({"command": "play", "ack": 0, "ok": True}),
        )
    )
    events = activity_feed(rows)
    assert len(events) == 2
    assert events[0]["kind"] == "send"
    assert events[0]["payload"]["names"] == list(reversed(names))
    assert events[0]["payload"]["failed"] == []
    assert events[1]["kind"] == "playback"
    assert events[1]["payload"] == {"command": "play", "ok": True}


def test_reboot_sends_rebo_only_after_confirmation(monkeypatch):
    from app.models import Device
    from app.services.protocol import DeviceReply

    sent: list[str] = []

    class FakeClient:
        def __init__(self, host: str, timeout: float = 4.0) -> None:
            sent.append(host)

        def reboot(self) -> DeviceReply:
            sent.append("REBO")
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.routers.devices.GoClient", FakeClient)
    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    device = Device(ip="10.0.0.9", label="Go")
    session.add(device)
    session.commit()
    device_id = device.id
    session.close()

    refused = client.post(f"/api/devices/{device_id}/reboot", json={"confirm": False})
    assert refused.status_code == 400
    assert sent == []
    accepted = client.post(f"/api/devices/{device_id}/reboot", json={"confirm": True})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["ok"] is True
    assert sent == ["10.0.0.9", "REBO"]


def test_a_queued_depth_job_can_be_cancelled():
    from app.models import Job
    from app.services.jobs import enqueue

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    job = enqueue(session, "depth", message="Queued")
    job_id = job.id
    session.close()
    response = client.post(f"/api/jobs/{job_id}/cancel")
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    session = app.state.session_factory()
    stored = session.get(Job, job_id)
    assert stored is not None
    assert stored.status == "cancelled"
    session.close()


def _half_red() -> Image.Image:
    from PIL import ImageDraw

    image = Image.new("RGB", (40, 20), (0, 0, 255))
    ImageDraw.Draw(image).rectangle((0, 0, 19, 19), fill=(255, 0, 0))
    return image


def test_upload_applies_the_camera_orientation():
    app = create_app()
    client = TestClient(app)
    image = _half_red()
    exif = image.getexif()
    exif[0x0112] = 6
    raw = io.BytesIO()
    image.save(raw, format="JPEG", exif=exif, quality=95)
    response = client.post("/api/photos", files=[("files", ("IMG_0001.jpg", raw.getvalue(), "image/jpeg"))])
    assert response.status_code == 200, response.text
    body = response.json()[0]
    assert body["image_width"] == 20
    assert body["image_height"] == 40
    stored = Image.open(app.state.settings.library_dir / str(body["id"]) / "source.jpg")
    assert stored.size == (20, 40)
    assert stored.getexif().get(0x0112) in {None, 1}
    assert stored.getpixel((10, 5))[0] > 200
    assert stored.getpixel((10, 30))[2] > 200


def test_heif_original_orientation_is_applied():
    from app.services.library_store import upright

    image = _half_red()
    image.info["original_orientation"] = 6
    exif = image.getexif()
    exif[0x0112] = 1
    turned = upright(image)
    assert turned.size == (20, 40)
    assert turned.getpixel((10, 5)) == (255, 0, 0)
    assert turned.info.get("original_orientation") is None


def test_a_later_read_does_not_rewrite_orientation():
    from sqlalchemy import select, update

    from app.models import Job, Photo

    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("plain.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    source = app.state.settings.library_dir / str(photo_id) / "source.png"
    image = _half_red()
    exif = image.getexif()
    exif[0x0112] = 6
    image.save(source, format="PNG", exif=exif)
    width, height = Image.open(source).size

    session = app.state.session_factory()
    session.execute(update(Photo).where(Photo.id == photo_id).values(depth_status="done"))
    session.execute(update(Job).where(Job.photo_id == photo_id).values(status="done"))
    session.commit()
    session.close()

    listed = client.get("/api/photos")
    assert listed.status_code == 200, listed.text
    body = client.get(f"/api/photos/{photo_id}")
    assert body.status_code == 200, body.text
    photo = body.json()
    assert photo["depth_status"] == "done"
    stored = Image.open(source)
    assert stored.size == (width, height)
    assert stored.getexif().get(0x0112) == 6
    session = app.state.session_factory()
    queued = session.scalars(select(Job).where(Job.photo_id == photo_id, Job.kind == "depth", Job.status == "queued")).all()
    session.close()
    assert queued == []


def test_rotate_turns_the_photo_and_its_layers():
    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    _half_red().save(raw, format="PNG")
    uploaded = client.post("/api/photos", files=[("files", ("marked.png", raw.getvalue(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    saved = client.patch(
        f"/api/photos/{photo_id}",
        json={"layers": [{"kind": "rect", "x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4, "rotation": 0}]},
    )
    assert saved.status_code == 200, saved.text

    turned = client.post(f"/api/photos/{photo_id}/rotate", json={"direction": "cw"})
    assert turned.status_code == 200, turned.text
    body = turned.json()
    assert body["image_width"] == 20
    assert body["image_height"] == 40
    assert body["pan_x"] == 0
    assert body["depth_status"] == "queued"
    layer = body["layers"][0]
    assert round(layer["x"], 4) == 0.4
    assert round(layer["y"], 4) == 0.1
    assert round(layer["w"], 4) == 0.4
    assert round(layer["h"], 4) == 0.3
    assert layer["rotation"] == 90
    stored = Image.open(app.state.settings.library_dir / str(photo_id) / "source.png")
    assert stored.size == (20, 40)
    assert stored.getpixel((10, 5)) == (255, 0, 0)
    portrait = client.get(body["portrait_url"])
    assert portrait.status_code == 200
    assert Image.open(io.BytesIO(portrait.content)).size == (20, 40)

    restored = client.post(f"/api/photos/{photo_id}/rotate", json={"direction": "ccw"})
    assert restored.status_code == 200, restored.text
    back = Image.open(app.state.settings.library_dir / str(photo_id) / "source.png")
    assert back.size == (40, 20)
    assert back.getpixel((5, 10)) == (255, 0, 0)

    rejected = client.post(f"/api/photos/{photo_id}/rotate", json={"direction": "sideways"})
    assert rejected.status_code == 400

    sheet = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(sheet, format="PNG")
    quilt = client.post("/api/photos/quilt", files={"image": ("sheet.png", sheet.getvalue(), "image/png")})
    assert quilt.status_code == 200, quilt.text
    refused = client.post(f"/api/photos/{quilt.json()['id']}/rotate", json={"direction": "cw"})
    assert refused.status_code == 400


def test_side_by_side_depth_keeps_one_eye_and_the_slider():
    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (40, 20), (10, 20, 30)).save(raw, format="PNG")
    uploaded = client.post(
        "/api/photos",
        data={"stereo_pack": "lr", "stereo_eye": "lr"},
        files=[("files", ("pair.png", raw.getvalue(), "image/png"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]

    def estimator(rgb):
        assert rgb.shape[0] == rgb.shape[1]
        return np.full(rgb.shape[:2], 0.4, np.float32)

    session = app.state.session_factory()
    try:
        while run_available(session, app.state.settings, estimator=estimator):
            pass
    finally:
        session.close()
    ready = client.get(f"/api/photos/{photo_id}").json()
    assert ready["image_width"] == ready["image_height"]
    assert ready["depth_scale"] == 75
    scaled = client.patch(f"/api/photos/{photo_id}", json={"depth_scale": 67.2})
    assert scaled.status_code == 200, scaled.text
    assert scaled.json()["depth_scale"] == 67.2
    client.post(f"/api/photos/{photo_id}/retry")
    session = app.state.session_factory()
    try:
        while run_available(session, app.state.settings, estimator=estimator):
            pass
    finally:
        session.close()
    again = client.get(f"/api/photos/{photo_id}").json()
    assert again["depth_scale"] == 67.2
    assert again["image_width"] == again["image_height"]
    raft = client.patch(f"/api/photos/{photo_id}", json={"depth_source": "raft"})
    assert raft.status_code == 200, raft.text
    assert raft.json()["depth_source"] == "raft"
    assert raft.json()["depth_status"] == "queued"
    defom = client.patch(f"/api/photos/{photo_id}", json={"depth_source": "defom"})
    assert defom.status_code == 200, defom.text
    assert defom.json()["depth_source"] == "defom"
    plain = client.post("/api/photos", files=[("files", ("single.png", _png(), "image/png"))])
    rejected = client.patch(f"/api/photos/{plain.json()[0]['id']}", json={"depth_source": "raft"})
    assert rejected.status_code == 400
    rejected_defom = client.patch(f"/api/photos/{plain.json()[0]['id']}", json={"depth_source": "defom"})
    assert rejected_defom.status_code == 400


def test_an_upload_can_be_marked_side_by_side():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post(
        "/api/photos",
        data={"stereo_pack": "tb", "stereo_eye": "rl"},
        files=[("files", ("pair.png", _png(), "image/png"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    photo = uploaded.json()[0]
    assert photo["stereo_pack"] == "tb"
    assert photo["stereo_eye"] == "rl"
    plain = client.post("/api/photos", files=[("files", ("single.png", _png(), "image/png"))])
    assert plain.json()[0]["stereo_pack"] == ""
    assert plain.json()[0]["stereo_eye"] == ""
    rejected = client.post(
        "/api/photos",
        data={"stereo_pack": "diagonal", "stereo_eye": "lr"},
        files=[("files", ("bad.png", _png(), "image/png"))],
    )
    assert rejected.status_code == 400


def test_an_existing_item_can_be_marked_side_by_side():
    app = create_app()
    client = TestClient(app)
    uploaded = client.post("/api/photos", files=[("files", ("pair.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    marked = client.patch(f"/api/photos/{photo_id}", json={"stereo_pack": "lr", "stereo_eye": "lr"})
    assert marked.status_code == 200, marked.text
    assert marked.json()["stereo_pack"] == "lr"
    assert marked.json()["stereo_eye"] == "lr"
    assert marked.json()["depth_status"] == "queued"
    rejected = client.patch(f"/api/photos/{photo_id}", json={"stereo_pack": "lr", "stereo_eye": "middle"})
    assert rejected.status_code == 400
    chosen = client.patch(f"/api/photos/{photo_id}", json={"depth_source": "defom"})
    assert chosen.status_code == 200, chosen.text
    cleared = client.patch(f"/api/photos/{photo_id}", json={"stereo_pack": "", "stereo_eye": ""})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["stereo_pack"] == ""
    assert cleared.json()["stereo_eye"] == ""
    assert cleared.json()["depth_source"] == ""


def test_display_photo_on_a_video_sends_the_frame(monkeypatch):
    from app.models import Device, Job, Photo
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    client = TestClient(app)
    chosen = client.put("/api/settings", json={"video_preset": "1k"})
    assert chosen.status_code == 200, chosen.text
    settings = app.state.settings
    session = app.state.session_factory()
    photo = Photo(title="Clip", media_type="video", depth_status="queued")
    device = Device(ip="10.0.0.4", label="Go")
    session.add_all([photo, device])
    session.flush()
    folder = settings.library_dir / str(photo.id)
    folder.mkdir(parents=True, exist_ok=True)
    portrait = folder / "portrait.jpg"
    depth = folder / "depth.png"
    video = folder / "clip.mp4"
    Image.new("RGB", (40, 60), (30, 60, 90)).save(portrait, format="JPEG", quality=90)
    Image.new("L", (40, 60), 140).save(depth)
    video.write_bytes(b"video-bytes")
    photo.portrait_path = str(portrait)
    photo.depth_path = str(depth)
    photo.quilt_path = str(video)
    photo.image_width = 40
    photo.image_height = 60
    session.commit()
    photo_id, device_id = photo.id, device.id
    session.close()

    early = client.post(f"/api/photos/{photo_id}/display", json={"device_id": device_id, "as_photo": True})
    assert early.status_code == 409

    session = app.state.session_factory()
    ready = session.get(Photo, photo_id)
    assert ready is not None
    ready.depth_status = "done"
    session.commit()
    session.close()

    started = client.post(f"/api/photos/{photo_id}/display", json={"device_id": device_id, "as_photo": True})
    assert started.status_code == 200, started.text
    session = app.state.session_factory()
    job = session.get(Job, started.json()["job_id"])
    assert job is not None
    assert job.as_photo is True
    publish_single(session, settings, job)
    stored = session.get(Photo, photo_id)
    assert stored is not None
    assert stored.quilt_path == str(video)
    session.close()
    assert video.read_bytes() == b"video-bytes"
    assert sent
    assert sent[0].startswith("display_")
    assert sent[0].endswith(".jpg")
    assert "display_video" not in sent[0]
    assert (settings.publish_dir / sent[0]).is_file()


def test_a_vr_photo_downloads_the_left_eye_height_map():
    from sqlalchemy import update

    from app.models import Photo

    app = create_app()
    client = TestClient(app)
    raw = io.BytesIO()
    Image.new("RGB", (40, 20), (8, 8, 8)).save(raw, format="PNG")
    uploaded = client.post(
        "/api/photos",
        data={"stereo_pack": "lr", "stereo_eye": "lr"},
        files=[("files", ("pair.png", raw.getvalue(), "image/png"))],
    )
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    height = Image.new("L", (40, 20), 0)
    for x in range(20, 40):
        for y in range(20):
            height.putpixel((x, y), 255)
    depth = app.state.settings.library_dir / str(photo_id) / "depth.png"
    height.save(depth)
    session = app.state.session_factory()
    session.execute(update(Photo).where(Photo.id == photo_id).values(depth_path=str(depth), depth_status="done"))
    session.commit()
    session.close()

    downloaded = client.get(f"/api/photos/{photo_id}/height")
    assert downloaded.status_code == 200, downloaded.text
    assert "attachment" in downloaded.headers["content-disposition"]
    assert downloaded.headers["content-disposition"].endswith('-height.png"')
    opened = Image.open(io.BytesIO(downloaded.content))
    from app.services.decks import preset_layout

    tile = preset_layout("4k")
    assert opened.size == (tile["tile_width"], tile["tile_height"])
    assert opened.getpixel((opened.size[0] // 2, opened.size[1] // 2)) == 0
    plain = client.post("/api/photos", files=[("files", ("single.png", _png(), "image/png"))])
    refused = client.get(f"/api/photos/{plain.json()[0]['id']}/height")
    assert refused.status_code == 400


def test_replacing_a_published_file_leaves_an_open_download_intact():
    from app.services.publish import _place

    app = create_app()
    settings = app.state.settings
    old = settings.data_dir / "old-src.bin"
    new = settings.data_dir / "new-src.bin"
    old.write_bytes(b"a" * 1000)
    new.write_bytes(b"b" * 4)
    _place(settings, str(old), "shown.bin")
    opened = (settings.publish_dir / "shown.bin").open("rb")
    _place(settings, str(new), "shown.bin")
    assert opened.read() == b"a" * 1000
    opened.close()
    assert (settings.publish_dir / "shown.bin").read_bytes() == b"b" * 4
    assert list(settings.publish_dir.glob(".shown.bin.*.writing")) == []


def test_sync_playlist_uploads_the_deck_and_not_the_video(monkeypatch):
    import json

    from app.models import Device, Photo
    from app.services.decks import DECK_NAME, TOOLKIT_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_single

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    video = settings.library_dir / "clip.mp4"
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"video-bytes")
    session = app.state.session_factory()
    photo = Photo(title="Clip", media_type="video", quilt_path=str(video), depth_status="done")
    device = Device(ip="10.0.0.4", label="Go")
    session.add_all([photo, device])
    session.commit()
    job = enqueue(
        session,
        "display",
        photo_id=photo.id,
        device_id=device.id,
        deck_only=True,
        force=False,
        skip_deck=False,
        message="Queued",
    )
    publish_single(session, settings, job)
    session.commit()
    assert sent == [DECK_NAME]
    assert TOOLKIT_NAME not in sent
    deck = json.loads((settings.publish_dir / DECK_NAME).read_text(encoding="utf-8"))
    assert len(deck["cards"]) == 1
    assert deck["cards"][0]["type"] == "AudioVideo"
    assert deck["cards"][0]["path"].endswith(".mp4")
    assert video.read_bytes() == b"video-bytes"
    session.close()


def test_sync_currently_playing_uploads_only_that_file(monkeypatch):
    import json

    from app.models import Device
    from app.services.decks import DECK_ON_DEVICE, TOOLKIT_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_pin

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    session = app.state.session_factory()
    device = Device(ip="10.0.0.4", label="Go")
    session.add(device)
    session.commit()
    job = enqueue(session, "pin", device_id=device.id, message="Queued")
    publish_pin(session, settings, job)
    session.commit()
    assert sent == [TOOLKIT_NAME]
    pin = json.loads((settings.publish_dir / TOOLKIT_NAME).read_text(encoding="utf-8"))
    assert pin["playlists"] == [{"title": "Go Playlist", "path": DECK_ON_DEVICE}]
    assert job.message == "currentlyPlaying is on the device"
    session.close()


def test_sync_capture_uploads_only_a_deck_for_capture_jpg(monkeypatch):
    import json

    from app.models import Device
    from app.services.decks import DECK_NAME
    from app.services.jobs import enqueue
    from app.services.protocol import DeviceReply
    from app.services.publish import publish_capture

    sent: list[str] = []

    class FakeClient:
        def __init__(self, ip: str, timeout: float = 8.0) -> None:
            self.ip = ip

        def getm(self, url: str) -> DeviceReply:
            sent.append(url.rsplit("/", 1)[-1])
            return DeviceReply({"ack": 0})

        def call(self, cmd: str, val=None) -> DeviceReply:
            return DeviceReply({"ack": 0})

    monkeypatch.setattr("app.services.publish.GoClient", FakeClient)
    monkeypatch.setattr("app.services.publish.wait_for_fetch", lambda *args, **kwargs: True)
    monkeypatch.setattr("app.services.publish._pause", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.services.publish._wait_ready", lambda *args, **kwargs: None)

    app = create_app()
    settings = app.state.settings
    session = app.state.session_factory()
    device = Device(ip="10.0.0.4", label="Go", solo_photo_id=1, last_playlist_id=1)
    session.add(device)
    session.commit()
    job = enqueue(session, "capture", device_id=device.id, message="Queued")
    publish_capture(session, settings, job)
    session.commit()
    assert sent == [DECK_NAME]
    deck = json.loads((settings.publish_dir / DECK_NAME).read_text(encoding="utf-8"))
    assert deck["cards"] == [{
        "type": "Graphic",
        "path": "capture.jpg",
        "duration_ms": 60000,
        "transition": "HardCut",
        "transition_duration_ms": 0,
    }]
    assert device.solo_photo_id is None
    assert device.last_playlist_id is None
    assert job.message == "Capture is on the device"
    session.close()


def test_depth_model_accepts_godepth_and_rejects_an_unknown_name():
    app = create_app()
    client = TestClient(app)
    saved = client.put("/api/settings", json={"depth_model": "godepth_v2"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["depth_model"] == "godepth_v2"
    assert saved.json()["video_depth_model"] == "godepth_v2"
    other = client.put("/api/settings", json={"depth_model": "godepth_v2m"})
    assert other.status_code == 200, other.text
    assert other.json()["depth_model"] == "godepth_v2m"
    videos = client.put("/api/settings", json={"video_depth_model": "base"})
    assert videos.status_code == 200, videos.text
    assert videos.json()["video_depth_model"] == "base"
    assert videos.json()["depth_model"] == "godepth_v2m"
    rejected = client.put("/api/settings", json={"depth_model": "huge"})
    assert rejected.status_code == 400, rejected.text
    rejected_video = client.put("/api/settings", json={"video_depth_model": "huge"})
    assert rejected_video.status_code == 400, rejected_video.text


def test_an_item_uses_its_model_or_the_default_for_its_kind():
    from app.models import Photo
    from app.services.settings_store import depth_model_for, set_values

    app = create_app()
    client = TestClient(app)
    session = app.state.session_factory()
    set_values(session, {"depth_model": "large", "video_depth_model": "godepth_v2"})
    session.commit()
    photo = Photo(media_type="photo", depth_model="")
    video = Photo(media_type="video", depth_model="")
    pinned = Photo(media_type="video", depth_model="base")
    assert depth_model_for(session, photo) == "large"
    assert depth_model_for(session, video) == "godepth_v2"
    assert depth_model_for(session, pinned) == "base"
    session.close()
    uploaded = client.post("/api/photos", files=[("files", ("clip.png", _png(), "image/png"))])
    assert uploaded.status_code == 200, uploaded.text
    photo_id = uploaded.json()[0]["id"]
    assert uploaded.json()[0]["depth_model"] == ""
    chosen = client.patch(f"/api/photos/{photo_id}", json={"depth_model": "godepth_v2m"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["depth_model"] == "godepth_v2m"
    cleared = client.patch(f"/api/photos/{photo_id}", json={"depth_model": ""})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["depth_model"] == ""
    rejected = client.patch(f"/api/photos/{photo_id}", json={"depth_model": "raft"})
    assert rejected.status_code == 400, rejected.text
