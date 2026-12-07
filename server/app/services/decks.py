"""Deck documents the stock playlist loader accepts."""

import json
import re
from typing import Any

TRANSITIONS = ("HardCut", "Fade", "LumaFade", "GradientFade", "PageCurl")
DECK_NAME = "server.deck"
TOOLKIT_NAME = "currentlyPlaying.json"
DECK_ON_DEVICE = "/LKG/server.deck"

GO_COLUMNS = 11
GO_ROWS = 6
GO_TILE_W = 372
GO_TILE_H = 682
GO_CANVAS = 4092
GO_ASPECT = 0.5625

PI_COLUMNS = 12
PI_ROWS = 3
PI_TILE_W = 320
PI_TILE_H = 569
PI_CANVAS_W = 3840
PI_CANVAS_H = 2160


class DeckError(ValueError):
    pass


def clean_transition(name: str | None, blend_ms: int | None) -> tuple[str, int]:
    """Return the transition name and blend time the player will accept.

    HardCut always has a blend of 0. The other four names need a blend longer
    than 0 milliseconds, or the player finishes them immediately.
    """

    chosen = name or "HardCut"
    if chosen not in TRANSITIONS:
        allowed = ", ".join(TRANSITIONS)
        raise DeckError(f"transition must be one of {allowed}")
    blend = 0 if blend_ms is None else int(blend_ms)
    if chosen == "HardCut":
        return "HardCut", 0
    if blend <= 0:
        raise DeckError(f"{chosen} needs a blend time greater than 0 ms")
    return chosen, blend


def card(
    path: str,
    duration_ms: int = 10000,
    transition: str = "HardCut",
    transition_duration_ms: int = 0,
    kind: str = "Graphic",
) -> dict[str, Any]:
    name, blend = clean_transition(transition, transition_duration_ms)
    return {
        "type": kind,
        "path": path,
        "duration_ms": int(duration_ms),
        "transition": name,
        "transition_duration_ms": blend,
    }


def deck_document(cards: list[dict[str, Any]]) -> dict[str, Any]:
    return {"model": "deck", "schema": "0.5", "cards": cards}


def toolkit_document(deck_path: str = DECK_ON_DEVICE, title: str = "Go Playlist") -> dict[str, Any]:
    return {
        "model": "toolkit",
        "schema": "0.1",
        "playlists": [{"title": title, "path": deck_path}],
    }


def quilt_marker(columns: int = GO_COLUMNS, rows: int = GO_ROWS, aspect: float = GO_ASPECT) -> str:
    """The player weaves a quilt only when this text is in the filename.

    viewX and viewY in the sidecar do not do that. qs11x6 is the 11 by 6
    layout, and a0.56 is the view aspect.
    """

    return f"_qs{int(columns)}x{int(rows)}a{float(aspect):.2f}"


def apply_quilt_marker(stem: str, marker: str) -> str:
    if not marker or marker in stem:
        return stem
    cut = stem.rfind("_qs")
    if cut != -1 and "x" in stem[cut:]:
        stem = stem[:cut]
    return f"{stem}{marker}"


_QUILT_MARKER = re.compile(r"_qs(\d+)x(\d+)a(\d+(?:\.\d+)?)")


def guess_quilt_layout(name: str, width: int, height: int) -> tuple[int, int, float]:
    """Pick a layout when an uploaded quilt has no sidecar.

    A `_qs11x6a0.56` marker in the filename wins. A 3840 by 2160 image is the
    12 by 3 sheet. Everything else uses the standard 11 by 6 sheet at 0.5625.
    """

    match = _QUILT_MARKER.search(name or "")
    if match:
        columns = int(match.group(1))
        rows = int(match.group(2))
        if columns > 0 and rows > 0:
            return columns, rows, float(match.group(3))
    if width > 0 and height > 0:
        wide = abs(width - PI_CANVAS_W) <= int(PI_CANVAS_W * 0.02)
        short = abs(height - PI_CANVAS_H) <= int(PI_CANVAS_H * 0.02)
        if wide and short:
            return PI_COLUMNS, PI_ROWS, GO_ASPECT
    return GO_COLUMNS, GO_ROWS, GO_ASPECT


def center_tile(width: int, height: int, columns: int, rows: int) -> tuple[int, int, int, int]:
    """The preview crop of a quilt, as left, top, width, and height.

    A sheet that divides evenly into the grid uses the middle tile. An odd
    count lands on the center tile. An even count uses the tile just above
    and to the left of the center. Rows are counted from the top of the image.
    A file that does not divide into that grid is shown whole.
    """

    columns = max(int(columns), 1)
    rows = max(int(rows), 1)
    width = max(int(width), 1)
    height = max(int(height), 1)
    if width % columns != 0 or height % rows != 0:
        return 0, 0, width, height
    tile_w = max(width // columns, 1)
    tile_h = max(height // rows, 1)
    col = min((columns - 1) // 2, max((width // tile_w) - 1, 0))
    row = min((rows - 1) // 2, max((height // tile_h) - 1, 0))
    left = min(col * tile_w, width - 1)
    top = min(row * tile_h, height - 1)
    return left, top, min(tile_w, width - left), min(tile_h, height - top)


def grid_from_sidecar(raw: str) -> tuple[int, int] | None:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    settings = data.get("quilt_settings") if isinstance(data, dict) else None
    if not isinstance(settings, dict):
        return None
    try:
        columns = int(settings.get("viewX") or 0)
        rows = int(settings.get("viewY") or 0)
    except (TypeError, ValueError):
        return None
    if columns < 1 or rows < 1:
        return None
    return columns, rows


def is_generic_sidecar(raw: str) -> bool:
    """True when the JSON is the standard description this app writes.

    Layout fields can differ. Extra keys, or a value this app does not write,
    means the file was supplied and should be kept with the image.
    """

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    settings = data.get("quilt_settings")
    if not isinstance(settings, dict):
        return False
    try:
        view_x = int(settings["viewX"])
        view_y = int(settings["viewY"])
        aspect = float(settings["aspect"])
        invert = settings["invertViews"]
    except (KeyError, TypeError, ValueError):
        return False
    if view_x < 1 or view_y < 1 or not isinstance(invert, bool):
        return False
    return data == quilt_sidecar(view_x, view_y, aspect, invert)


def quilt_sidecar(
    view_x: int,
    view_y: int,
    aspect: float = GO_ASPECT,
    invert_views: bool = False,
) -> dict[str, Any]:
    return {
        "movie": False,
        "mediaType": "quilt",
        "depthiness": 1.0,
        "depthInversion": False,
        "chromaDepth": False,
        "depthPosition": "right",
        "focus": 0.0,
        "viewOrderReversed": False,
        "zoom": 1.0,
        "position_x": 0.0,
        "position_y": 0.0,
        "quilt_settings": {
            "viewX": view_x,
            "viewY": view_y,
            "viewTotal": view_x * view_y,
            "aspect": aspect,
            "invertViews": invert_views,
        },
    }


# Same 11 by 6 quilt. The canvas is a multiple of 66 so every tile stays a whole number of pixels.
# 4k is the native 4092 square. The others are the nearest sizes to 3072, 2048, and 1024.
RESOLUTIONS = {"4k": 62, "3k": 47, "2k": 31, "1k": 16}


def preset_layout(name: str) -> dict[str, int | float | str]:
    chosen = name if name in RESOLUTIONS else "4k"
    unit = RESOLUTIONS[chosen]
    canvas = 66 * unit
    return {
        "name": chosen,
        "columns": GO_COLUMNS,
        "rows": GO_ROWS,
        "tile_width": 6 * unit,
        "tile_height": 11 * unit,
        "canvas_width": canvas,
        "canvas_height": canvas,
        "aspect": GO_ASPECT,
    }
