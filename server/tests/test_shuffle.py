import json
import random

from app.main import create_app
from app.models import Device, Photo, Playlist, PlaylistItem
from app.services.decks import DECK_NAME
from app.services.jobs import enqueue
from app.services.publish import publish_playlist
from app.services.protocol import DeviceReply
from app.services.shuffle import spotify_order


def test_shared_tags_are_spaced_and_every_item_is_kept():
    items = ["a1", "a2", "a3", "b1", "b2", "b3"]
    keys = ["trip", "trip", "trip", "city", "city", "city"]
    for seed in range(30):
        order = spotify_order(items, keys, random.Random(seed))
        assert sorted(order) == sorted(items)
        for left, right in zip(order, order[1:], strict=False):
            assert left[0] != right[0]


def test_a_playlist_without_repeated_tags_still_mixes_its_parts():
    items = ["a", "b", "c", "d", "e", "f"]
    keys = [f"item-{name}" for name in items]
    orders = {tuple(spotify_order(items, keys, random.Random(seed))) for seed in range(40)}
    assert len(orders) > 1
    for order in orders:
        assert sorted(order) == sorted(items)
        # Consecutive parts of the original list are the stand-in for an artist.
        groups = {"a": 0, "b": 0, "c": 0, "d": 1, "e": 1, "f": 1}
        for left, right in zip(order, order[1:], strict=False):
            assert groups[left] != groups[right]


def test_send_shuffle_keeps_display_numbers_and_reorders_the_deck(monkeypatch):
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
    monkeypatch.setattr(
        "app.services.shuffle.spotify_order",
        lambda items, keys, rng=None: list(reversed(items)),
    )

    app = create_app()
    settings = app.state.settings
    session = app.state.session_factory()
    playlist = Playlist(name="Evening", transition="HardCut", duration_ms=8000)
    session.add(playlist)
    device = Device(ip="10.0.0.8", label="Go")
    session.add(device)
    session.flush()
    for index, title in enumerate(("One", "Two", "Three")):
        photo = Photo(title=title, quilt_path=str(settings.library_dir / f"{title}.jpg"), depth_status="done", tags="show")
        path = settings.library_dir / f"{title}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"quilt")
        session.add(photo)
        session.flush()
        session.add(PlaylistItem(playlist_id=playlist.id, photo_id=photo.id, position=index))
    session.flush()
    job = enqueue(
        session,
        "publish",
        playlist_id=playlist.id,
        device_id=device.id,
        force=False,
        shuffle=True,
        message="Queued",
    )
    publish_playlist(session, settings, job)
    session.close()

    assert sent[:3] == [
        "display_001_qs11x6a0.56.jpg",
        "display_002_qs11x6a0.56.jpg",
        "display_003_qs11x6a0.56.jpg",
    ]
    deck = json.loads((settings.publish_dir / DECK_NAME).read_text(encoding="utf-8"))
    assert [card["path"] for card in deck["cards"]] == [
        "display_003_qs11x6a0.56.jpg",
        "display_002_qs11x6a0.56.jpg",
        "display_001_qs11x6a0.56.jpg",
    ]
