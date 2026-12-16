"""Keyframe sampling for videos.

Times are seconds from the start of the source file. A lookup uses the latest
keyframe at or before that time. Number fields blend toward the next keyframe.
Every other field holds until a later keyframe sets it.

Layer fields come from one list. Box, text, and image are the first entries. A new
kind is another entry in LAYER_EXTRAS, and the sampler, save, and apply dialog
read that list. Keep the names in step with client/src/keyframes.ts.
"""

import json
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.models import DepthRegion, Keyframe, Layer, Photo

# (attribute, "number" or "hold")
FRAMING_FIELDS: tuple[tuple[str, str], ...] = (
    ("zoom", "number"),
    ("focus", "number"),
    ("pan_x", "number"),
    ("pan_y", "number"),
    ("view_roll", "number"),
    ("depth_scale", "number"),
    ("depth_ease", "number"),
    ("auto_focus", "hold"),
)

COMMON_FIELDS: tuple[tuple[str, str], ...] = (
    ("x", "number"),
    ("y", "number"),
    ("w", "number"),
    ("h", "number"),
    ("rotation", "number"),
    ("opacity", "number"),
    ("depth", "number"),
    ("color", "hold"),
)

# Extra fields for a kind, on top of COMMON_FIELDS. Unknown kinds keep the common set.
LAYER_EXTRAS: dict[str, tuple[tuple[str, str], ...]] = {
    "rect": (("radius", "number"), ("thickness", "number")),
    "text": (
        ("text", "hold"),
        ("font", "hold"),
        ("font_size", "number"),
        ("align", "hold"),
        ("valign", "hold"),
        ("bold", "hold"),
        ("italic", "hold"),
        ("thickness", "number"),
    ),
    "image": (
        ("radius", "number"),
        ("fit", "hold"),
    ),
}


def fields_for(kind: str) -> list[tuple[str, str]]:
    return [*COMMON_FIELDS, *LAYER_EXTRAS.get(kind, ())]


# Box and curve of an added depth layer. The full frame stays in FRAMING_FIELDS.
REGION_FIELDS: tuple[tuple[str, str], ...] = (
    ("x", "number"),
    ("y", "number"),
    ("w", "number"),
    ("h", "number"),
    ("focus", "number"),
    ("depth_scale", "number"),
    ("depth_ease", "number"),
)


def clamp_interval(value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 1.0
    if number != number:
        number = 1.0
    return min(max(number, 0.1), 3600.0)


def earlier_time(tracks: list[dict], moment: float) -> float | None:
    """The keyframe a lookup rounds down to. None when nothing is at or before moment."""

    found = [float(row["time"]) for row in tracks if float(row["time"]) <= float(moment) + 1e-6]
    if not found:
        return None
    return max(found)


def sample_tracks(photo, layers: list, tracks: list[dict], moment: float) -> tuple[dict, dict[int, dict]]:
    """Resolved framing, and resolved layer fields keyed by layer id."""

    times = [float(row["time"]) for row in tracks]
    framing = {
        name: _resolve(mode, getattr(photo, name), _framing_events(tracks, name), moment, times)
        for name, mode in FRAMING_FIELDS
    }
    by_layer: dict[int, dict] = {}
    for layer in layers:
        values = {}
        for name, mode in fields_for(getattr(layer, "kind", "") or ""):
            values[name] = _resolve(
                mode,
                getattr(layer, name, None),
                _layer_events(tracks, getattr(layer, "id", None), name),
                moment,
                times,
            )
        if getattr(layer, "id", None) is not None:
            by_layer[int(layer.id)] = values
    return framing, by_layer


def sample_regions(regions: list, tracks: list[dict], moment: float) -> dict[int, dict]:
    """Resolved depth-layer fields keyed by region id."""

    times = [float(row["time"]) for row in tracks]
    by_region: dict[int, dict] = {}
    for region in regions:
        values = {}
        for name, mode in REGION_FIELDS:
            values[name] = _resolve(
                mode,
                getattr(region, name, None),
                _region_events(tracks, getattr(region, "id", None), name),
                moment,
                times,
            )
        if getattr(region, "id", None) is not None:
            by_region[int(region.id)] = values
    return by_region


def frame_stand_in(photo: Photo, layers: list[Layer], tracks: list[dict], moment: float):
    """A copy of the photo and layers with the sample applied. The saved rows stay put."""

    from app.services.depth_regions import regions_of

    framing, by_layer = sample_tracks(photo, layers, tracks, moment)
    view = SimpleNamespace()
    for column in Photo.__table__.columns:
        setattr(view, column.key, getattr(photo, column.key))
    for name, value in framing.items():
        setattr(view, name, value)
    copies = []
    for layer in layers:
        copy = SimpleNamespace()
        for column in Layer.__table__.columns:
            setattr(copy, column.key, getattr(layer, column.key))
        for name, value in by_layer.get(int(layer.id), {}).items():
            setattr(copy, name, value)
        copies.append(copy)
    regions = regions_of(photo)
    sampled = sample_regions(regions, tracks, moment)
    region_copies = []
    for region in regions:
        copy = SimpleNamespace()
        for column in DepthRegion.__table__.columns:
            setattr(copy, column.key, getattr(region, column.key))
        for name, value in sampled.get(int(region.id), {}).items():
            setattr(copy, name, value)
        region_copies.append(copy)
    view.depth_regions = region_copies
    return view, copies


def parsed_keyframes(photo: Photo) -> list[dict]:
    rows = []
    for row in getattr(photo, "keyframes", []) or []:
        rows.append(
            {
                "time": float(row.time),
                "framing": _load_object(row.framing_json),
                "layers": _load_layers(row.layers_json),
                "regions": _load_layers(getattr(row, "regions_json", None)),
            }
        )
    rows.sort(key=lambda item: item["time"])
    return rows


def apply_checked(tracks: list[dict], moment: float, checked: dict, direction: str) -> list[dict]:
    """Update checked fields on saved keyframes that already store them.

    A field that a step never had is left off, so this does not create a keyframe.
    This step is left as it is. direction is "left" (earlier), "right" (later), or "all".
    """

    current = _ms(moment)
    framing_checked = dict(checked.get("framing") or {})
    layer_checked = {str(key): dict(value) for key, value in (checked.get("layers") or {}).items()}
    region_checked = {str(key): dict(value) for key, value in (checked.get("regions") or {}).items()}
    updated = []
    for row in tracks:
        when = float(row["time"])
        if _ms(when) == current or not _in_direction(when, moment, direction):
            updated.append(row)
            continue
        framing = dict(row.get("framing") or {})
        for name, value in framing_checked.items():
            if name in framing:
                framing[name] = value
        layers = {str(key): dict(value) for key, value in (row.get("layers") or {}).items()}
        for key, fields in layer_checked.items():
            stored = layers.get(key)
            if stored is None:
                continue
            for name, value in fields.items():
                if name in stored:
                    stored[name] = value
        regions = {str(key): dict(value) for key, value in (row.get("regions") or {}).items()}
        for key, fields in region_checked.items():
            stored = regions.get(key)
            if stored is None:
                continue
            for name, value in fields.items():
                if name in stored:
                    stored[name] = value
        updated.append({"time": when, "framing": framing, "layers": layers, "regions": regions})
    return updated


def without_time(tracks: list[dict], moment: float) -> list[dict]:
    current = _ms(moment)
    return [row for row in tracks if _ms(float(row["time"])) != current]


def replace_keyframes(session: Session, photo: Photo, raw_list, ordered_layers: list[Layer], ordered_regions=None) -> None:
    """Replace saved steps. Layer keys of the form index:N bind to the layer in that position."""

    from app.services.depth_regions import regions_of

    if ordered_regions is None:
        ordered_regions = regions_of(photo)
    photo.keyframes.clear()
    session.flush()
    seen: set[int] = set()
    for raw in raw_list or []:
        if not isinstance(raw, dict):
            continue
        try:
            moment = float(raw.get("time"))
        except (TypeError, ValueError):
            continue
        if moment < 0 or moment != moment:
            continue
        stamp = _ms(moment)
        if stamp in seen:
            continue
        framing = _clean_framing(raw.get("framing") or {})
        layers = _clean_layers(raw.get("layers") or {}, ordered_layers)
        regions = _clean_regions(raw.get("regions") or {}, ordered_regions)
        if not framing and not layers and not regions:
            continue
        seen.add(stamp)
        photo.keyframes.append(
            Keyframe(
                time_ms=stamp,
                time=stamp / 1000.0,
                framing_json=json.dumps(framing, sort_keys=True, separators=(",", ":")),
                layers_json=json.dumps(layers, sort_keys=True, separators=(",", ":")),
                regions_json=json.dumps(regions, sort_keys=True, separators=(",", ":")),
            )
        )


def export_keyframes(photo: Photo) -> list[dict]:
    """Layer maps use index:N so an import can bind them after new layer ids are assigned."""

    from app.services.depth_regions import regions_of

    order = {int(layer.id): index for index, layer in enumerate(photo.layers)}
    region_order = {int(region.id): index for index, region in enumerate(regions_of(photo)) if getattr(region, "id", None)}
    exported = []
    for row in parsed_keyframes(photo):
        layers = {}
        for key, fields in row["layers"].items():
            if str(key).isdigit() and int(key) in order:
                layers[f"index:{order[int(key)]}"] = fields
            elif str(key).startswith("index:"):
                layers[str(key)] = fields
        regions = {}
        for key, fields in (row.get("regions") or {}).items():
            if str(key).isdigit() and int(key) in region_order:
                regions[f"index:{region_order[int(key)]}"] = fields
            elif str(key).startswith("index:"):
                regions[str(key)] = fields
        item = {"time": row["time"], "framing": row["framing"], "layers": layers}
        if regions:
            item["regions"] = regions
        exported.append(item)
    return exported


def _in_direction(when: float, moment: float, direction: str) -> bool:
    if direction == "left":
        return when < moment - 1e-6
    if direction == "right":
        return when > moment + 1e-6
    return True


def _resolve(mode: str, default, events: list[tuple[float, object]], moment: float, times: list[float] | None = None):
    earlier = [item for item in events if item[0] <= moment + 1e-6]
    if not earlier:
        if mode != "number":
            return default
        later = [item for item in events if item[0] > moment + 1e-6]
        if not later:
            return default
        right_time, right_value = later[0]
        priors = [float(item) for item in (times or []) if float(item) < right_time - 1e-6]
        if not priors:
            return default
        left_time = max(priors)
        if float(moment) + 1e-6 < left_time:
            return default
        return _mix(left_time, default, right_time, right_value, moment)
    left_time, left_value = earlier[-1]
    if mode != "number":
        return left_value
    later = [item for item in events if item[0] > moment + 1e-6]
    if not later:
        return left_value
    right_time, right_value = later[0]
    return _mix(left_time, left_value, right_time, right_value, moment)


def _mix(left_time: float, left_value, right_time: float, right_value, moment: float):
    span = right_time - left_time
    if span <= 1e-9:
        return left_value
    try:
        start = float(left_value)
        end = float(right_value)
    except (TypeError, ValueError):
        return left_value
    weight = min(max((float(moment) - left_time) / span, 0.0), 1.0)
    return start + (end - start) * weight


def _framing_events(tracks: list[dict], name: str) -> list[tuple[float, object]]:
    events = []
    for row in tracks:
        framing = row.get("framing") or {}
        if name in framing:
            events.append((float(row["time"]), framing[name]))
    events.sort(key=lambda item: item[0])
    return events


def _region_events(tracks: list[dict], region_id, name: str) -> list[tuple[float, object]]:
    if region_id is None:
        return []
    key = str(region_id)
    events = []
    for row in tracks:
        fields = (row.get("regions") or {}).get(key) or {}
        if name in fields:
            events.append((float(row["time"]), fields[name]))
    events.sort(key=lambda item: item[0])
    return events


def _layer_events(tracks: list[dict], layer_id, name: str) -> list[tuple[float, object]]:
    if layer_id is None:
        return []
    key = str(layer_id)
    events = []
    for row in tracks:
        fields = (row.get("layers") or {}).get(key) or {}
        if name in fields:
            events.append((float(row["time"]), fields[name]))
    events.sort(key=lambda item: item[0])
    return events


def _clean_framing(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for name, mode in FRAMING_FIELDS:
        if name not in raw:
            continue
        value = _clean_value(name, mode, raw[name])
        if value is not None:
            cleaned[name] = value
    return cleaned


def _clean_layers(raw, ordered_layers: list[Layer]) -> dict:
    if not isinstance(raw, dict):
        return {}
    by_id = {str(layer.id): layer for layer in ordered_layers if layer.id}
    cleaned = {}
    for key, fields in raw.items():
        layer = _layer_for_key(str(key), ordered_layers, by_id)
        if layer is None or not isinstance(fields, dict):
            continue
        allowed = {name: mode for name, mode in fields_for(layer.kind)}
        stored = {}
        for name, value in fields.items():
            mode = allowed.get(name)
            if mode is None:
                continue
            parsed = _clean_value(name, mode, value)
            if parsed is not None:
                stored[name] = parsed
        if stored and layer.id:
            cleaned[str(layer.id)] = stored
    return cleaned


def _clean_regions(raw, ordered_regions: list) -> dict:
    if not isinstance(raw, dict):
        return {}
    by_id = {str(region.id): region for region in ordered_regions if getattr(region, "id", None)}
    cleaned = {}
    for key, fields in raw.items():
        region = _region_for_key(str(key), ordered_regions, by_id)
        if region is None or not isinstance(fields, dict):
            continue
        stored = {}
        for name, mode in REGION_FIELDS:
            if name not in fields:
                continue
            parsed = _clean_value(name, mode, fields[name])
            if parsed is None:
                continue
            stored[name] = _clamp_region(name, float(parsed))
        if stored and getattr(region, "id", None):
            cleaned[str(region.id)] = stored
    return cleaned


def _region_for_key(key: str, ordered_regions: list, by_id: dict) :
    if key.startswith("index:"):
        try:
            index = int(key.split(":", 1)[1])
        except ValueError:
            return None
        if 0 <= index < len(ordered_regions):
            return ordered_regions[index]
        return None
    return by_id.get(key)


def _clamp_region(name: str, number: float) -> float:
    if name in {"x", "y"}:
        return min(max(number, 0.0), 0.95)
    if name in {"w", "h"}:
        return min(max(number, 0.05), 1.0)
    return number


def _layer_for_key(key: str, ordered_layers: list[Layer], by_id: dict[str, Layer]) -> Layer | None:
    if key.startswith("index:"):
        try:
            index = int(key.split(":", 1)[1])
        except ValueError:
            return None
        if 0 <= index < len(ordered_layers):
            return ordered_layers[index]
        return None
    return by_id.get(key)


def _clean_value(name: str, mode: str, raw):
    if mode == "number":
        try:
            number = float(raw)
        except (TypeError, ValueError):
            return None
        if number != number:
            return None
        return _clamp_number(name, number)
    if name in {"bold", "italic", "auto_focus"}:
        return bool(raw)
    if name == "align":
        text = str(raw or "left")
        return text if text in {"left", "center", "right"} else "left"
    if name == "valign":
        text = str(raw or "top")
        return text if text in {"top", "middle", "bottom"} else "top"
    if name == "font":
        from app.services.fonts import known_font

        text = str(raw or "dejavu-sans")
        return text if known_font(text) else "dejavu-sans"
    if name == "color":
        text = str(raw or "#000000")
        return text[:16]
    if name == "fit":
        text = str(raw or "contain")
        return text if text in {"contain", "cover"} else "contain"
    return str(raw if raw is not None else "")


def _clamp_number(name: str, number: float) -> float:
    if name == "zoom":
        return max(number, 0.05)
    if name in {"focus", "depth_ease", "opacity", "depth", "thickness"}:
        return min(max(number, 0.0), 1.0)
    if name == "depth_scale":
        return max(number, 0.0)
    if name == "view_roll":
        from app.services.projection import clamped_roll

        return clamped_roll(number)
    if name == "rotation":
        return min(max(number, 0.0), 360.0)
    if name == "radius":
        return min(max(number, 0.0), 0.5)
    if name == "font_size":
        return max(number, 0.01)
    return number


def _load_object(raw: str | None) -> dict:
    try:
        loaded = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_layers(raw: str | None) -> dict:
    loaded = _load_object(raw)
    return {str(key): value for key, value in loaded.items() if isinstance(value, dict)}


def _ms(moment: float) -> int:
    return int(round(float(moment) * 1000.0))
