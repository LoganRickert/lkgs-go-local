"""Byte progress for a file the Go downloads."""

import threading
import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.publish import (
    advance_transfer,
    begin_transfer,
    clear_fetch,
    download_message,
    transfer_state,
    wait_for_fetch,
)


def test_a_download_is_counted_when_the_body_finishes():
    app = create_app()
    client = TestClient(app)
    payload = b"x" * 200_000
    path = app.state.settings.publish_dir / "clip.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    clear_fetch("clip.mp4")
    response = client.get("/media/clip.mp4")
    assert response.status_code == 200
    assert response.content == payload
    state = transfer_state("clip.mp4")
    assert state is not None
    assert state.done
    assert state.sent == len(payload)
    assert state.total == len(payload)


def test_wait_for_fetch_stays_open_until_every_byte_is_sent():
    clear_fetch("big.mp4")
    result: dict[str, bool] = {}

    def run() -> None:
        result["ok"] = wait_for_fetch("big.mp4", timeout=2, stall_seconds=2)

    thread = threading.Thread(target=run)
    thread.start()
    time.sleep(0.2)
    assert thread.is_alive()
    begin_transfer("big.mp4", 1000)
    advance_transfer("big.mp4", 200, complete=False)
    time.sleep(0.3)
    assert thread.is_alive()
    state = transfer_state("big.mp4")
    assert state is not None
    assert state.sent == 200
    assert state.done is False
    advance_transfer("big.mp4", 1000, complete=True)
    thread.join(timeout=2)
    assert result["ok"] is True


def test_a_download_message_includes_time_left():
    assert download_message("Sending clip.mp4", 0, 1000, 0.0, 10.0) == "Sending clip.mp4, 0%"
    assert download_message("Sending clip.mp4", 250, 1000, 9.5, 10.0) == "Sending clip.mp4, 25%"
    assert download_message("Sending clip.mp4", 250, 1000, 1.0, 11.0) == "Sending clip.mp4, 25%, 30 sec left"
    assert download_message("Sending clip.mp4", 250, 1000, 1.0, 41.0) == "Sending clip.mp4, 25%, 2 min left"


def test_a_stalled_download_is_not_a_finished_send():
    clear_fetch("stalled.mp4")
    begin_transfer("stalled.mp4", 5000)
    advance_transfer("stalled.mp4", 100, complete=False)
    assert wait_for_fetch("stalled.mp4", timeout=1, stall_seconds=0.2) is False
    state = transfer_state("stalled.mp4")
    assert state is not None
    assert state.done is False
