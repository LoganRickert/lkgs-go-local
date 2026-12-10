"""TCP and UDP client for the Go's local command port.

Frames are one byte 0x07, then compact JSON, then CR. There is no login.
"""

import json
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

STX = 0x07
TCP_PORT = 9001
DISCOVERY_PORT = 8059

ACK_OK = 0
ACK_MISSING_COMMAND = 1
ACK_UNKNOWN_COMMAND = 2
ACK_ERROR = 3
ACK_TOO_FEW_ARGUMENTS = 4
ACK_ARGUMENT_ERROR = 5

READ_COMMANDS = ("PSHG", "IDXG", "PASG", "POKG", "IPWG", "RSWG", "WISG")


class ProtocolError(RuntimeError):
    pass


def dumps(obj: dict[str, Any]) -> str:
    return json.dumps(obj, separators=(",", ":"))


def encode_frame(obj: dict[str, Any]) -> bytes:
    return bytes((STX,)) + dumps(obj).encode("utf-8") + b"\r"


def command_message(cmd: str, rid: int, val: Any = None) -> dict[str, Any]:
    message: dict[str, Any] = {"cmd": cmd, "rid": rid}
    if val is not None:
        message["msg"] = {"val": val}
    return message


def parse_frame(raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8", errors="replace").strip("\x00")
    if text.startswith(chr(STX)):
        text = text[1:]
    text = text.strip("\r\n")
    if not text:
        raise ProtocolError("empty device reply")
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolError(f"device reply is not JSON: {text!r}") from exc
    if not isinstance(body, dict):
        raise ProtocolError("device reply is not a JSON object")
    return body


def getm_command(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ProtocolError(f"GETM URL must be http or https: {url}")
    if parsed.query or parsed.fragment:
        raise ProtocolError("GETM URL must not contain a query or fragment")
    name = parsed.path.rsplit("/", 1)[-1]
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        raise ProtocolError(f"GETM URL basename is not a single filename: {url}")
    return "GETM" + url


def reply_val(body: dict[str, Any]) -> Any:
    msg = body.get("msg")
    if isinstance(msg, dict):
        return msg.get("val")
    return None


def serial_from_discovery(body: dict[str, Any]) -> str | None:
    """Pull a stable id out of a DISC reply. The IP is not that id."""

    val = reply_val(body)
    if isinstance(val, dict):
        for key in ("serial", "sn", "hwid", "hostname", "name"):
            found = val.get(key)
            if isinstance(found, str) and found.strip():
                return found.strip()
    if isinstance(val, str) and val.strip():
        return val.strip()
    for key in ("serial", "sn", "hwid"):
        found = body.get(key)
        if isinstance(found, str) and found.strip():
            return found.strip()
    return None


@dataclass
class DeviceReply:
    raw: dict[str, Any]

    @property
    def ack(self) -> int | None:
        value = self.raw.get("ack")
        return value if isinstance(value, int) else None

    @property
    def ok(self) -> bool:
        return self.ack == ACK_OK

    @property
    def val(self) -> Any:
        return reply_val(self.raw)


class GoClient:
    def __init__(self, host: str, port: int = TCP_PORT, timeout: float = 5.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._rid = 0

    def call(self, cmd: str, val: Any = None) -> DeviceReply:
        self._rid += 1
        payload = encode_frame(command_message(cmd, self._rid, val))
        raw = _transact(self.host, self.port, payload, self.timeout)
        return DeviceReply(parse_frame(raw))

    def getm(self, url: str) -> DeviceReply:
        return self.call(getm_command(url))

    def play(self) -> DeviceReply:
        return self.call("PLAY")

    def pause(self) -> DeviceReply:
        return self.call("PAUS")

    def next_card(self) -> DeviceReply:
        return self.call("NEXT")

    def previous(self) -> DeviceReply:
        return self.call("PREV")

    def seek(self, index: int) -> DeviceReply:
        if index < 0:
            raise ProtocolError("seek index must be zero or greater")
        return self.call("IDXS", index)

    def show_info(self) -> DeviceReply:
        return self.call("INFO")

    def reboot(self) -> DeviceReply:
        """REBO restarts the device. The player stops, then the Go boots again."""

        return self.call("REBO")


def discover(timeout: float = 2.0, port: int = DISCOVERY_PORT) -> list[tuple[str, dict[str, Any]]]:
    """One UDP broadcast. This does not walk the subnet."""

    payload = encode_frame({"cmd": "DISC", "rid": 1})
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    found: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(timeout)
        sock.bind(("", 0))
        sock.sendto(payload, ("255.255.255.255", port))
        while True:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                break
            ip = addr[0]
            if ip in seen:
                continue
            seen.add(ip)
            try:
                body = parse_frame(data)
            except ProtocolError:
                continue
            found.append((ip, body))
    finally:
        sock.close()
    return found


def discover_at(ip: str, timeout: float = 2.0, port: int = DISCOVERY_PORT) -> tuple[str, dict[str, Any]] | None:
    """One DISC to a single address. This does not walk the subnet."""

    payload = encode_frame({"cmd": "DISC", "rid": 1})
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.settimeout(timeout)
        sock.sendto(payload, (ip, port))
        while True:
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                return None
            try:
                body = parse_frame(data)
            except ProtocolError:
                continue
            return addr[0], body
    except OSError:
        return None
    finally:
        sock.close()


def local_address(peer: str | None = None) -> str:
    """Address this computer uses to reach the Go. UDP connect sends nothing."""

    candidates = [peer] if peer else []
    candidates.extend(("10.255.255.255", "192.168.255.255", "172.31.255.255"))
    for target in candidates:
        if not target:
            continue
        source = _udp_source(target)
        if source and not source.startswith("127.") and not source.startswith("169.254."):
            return source
    return "127.0.0.1"


def _udp_source(target: str) -> str | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((target, 9))
        address = sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()
    return address if isinstance(address, str) else None


def _transact(host: str, port: int, payload: bytes, timeout: float) -> bytes:
    with socket.create_connection((host, port), timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(payload)
        chunks = bytearray()
        while b"\r" not in chunks:
            piece = sock.recv(4096)
            if not piece:
                break
            chunks.extend(piece)
            if len(chunks) > 1_000_000:
                raise ProtocolError("device reply exceeded 1 MB")
    if b"\r" not in chunks:
        raise ProtocolError("device closed the connection before a complete reply")
    return bytes(chunks.split(b"\r", 1)[0] + b"\r")
