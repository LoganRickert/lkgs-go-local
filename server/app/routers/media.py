"""Basename downloads for the Go. No passphrase. No subpaths."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.types import Receive, Scope, Send

from app.services.publish import advance_transfer, begin_transfer

router = APIRouter()


def _range_start(message: dict) -> int:
    for key, value in message.get("headers") or []:
        name = key.decode() if isinstance(key, bytes) else str(key)
        if name.lower() != "content-range":
            continue
        text = value.decode() if isinstance(value, bytes) else str(value)
        piece = text.split(" ", 1)[-1].split("/", 1)[0]
        start = piece.split("-", 1)[0]
        if start.isdigit():
            return int(start)
    return 0


class MeasuredFileResponse(FileResponse):
    """Stream the file and count bytes after each chunk is accepted by the server."""

    chunk_size = 1024 * 1024 * 2

    def __init__(self, path: Path, name: str) -> None:
        super().__init__(path)
        self.transfer_name = name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") == "http" and str(scope.get("method", "")).upper() == "HEAD":
            await super().__call__(scope, receive, send)
            return
        extensions = dict(scope.get("extensions") or {})
        extensions.pop("http.response.pathsend", None)
        measured = dict(scope)
        measured["extensions"] = extensions
        total = Path(self.path).stat().st_size
        begin_transfer(self.transfer_name, total)
        range_start = 0
        body_sent = 0

        async def counting_send(message: dict) -> None:
            nonlocal range_start, body_sent
            await send(message)
            kind = message["type"]
            if kind == "http.response.start":
                range_start = _range_start(message)
                return
            if kind != "http.response.body":
                return
            body_sent += len(message.get("body") or b"")
            reached = range_start + body_sent
            advance_transfer(
                self.transfer_name,
                reached,
                complete=not message.get("more_body", False) and (total <= 0 or reached >= total),
            )

        await super().__call__(measured, receive, counting_send)


@router.get("/media/{name}")
def media(name: str, request: Request):
    if not name or "/" in name or "\\" in name or name in {".", ".."}:
        raise HTTPException(status_code=404, detail="Not found")
    path = Path(request.app.state.settings.publish_dir) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return MeasuredFileResponse(path, name)
