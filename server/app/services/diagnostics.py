"""Read-only device probes, plus the optional INFO command."""

import json
from typing import Any

from app.models import Device
from app.services.protocol import READ_COMMANDS, GoClient, ProtocolError


def collect(client: GoClient) -> dict[str, Any]:
    """Commands that do not stop playback or change Wi-Fi."""

    bundle: dict[str, Any] = {}
    for cmd in READ_COMMANDS:
        bundle[cmd] = _one(client, cmd)
    bundle["SYSG"] = _one(client, "SYSG", "env")
    return bundle


def show_info(client: GoClient) -> dict[str, Any]:
    """INFO quits the player and draws the info page on the panel.

    The reply is only an ack. Firmware, disk, and the MAC stay on the device.
    """

    return _one(client, "INFO")


def _one(client: GoClient, cmd: str, val: Any = None) -> dict[str, Any]:
    try:
        reply = client.call(cmd, val)
    except (OSError, ProtocolError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": reply.ok, "ack": reply.ack, "val": reply.val}


def store_diagnostics(device: Device, bundle: dict[str, Any]) -> None:
    device.diagnostics_json = json.dumps(bundle)
