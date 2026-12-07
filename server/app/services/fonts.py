"""Font files shared by the editor preview and the quilt render."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFont

DEFAULT_FONT = "dejavu-sans"
SLOTS = ("regular", "bold", "italic", "bold-italic")
_SKIP = ("math", "fontawesome", "emoji", "initials", "awesome", "dingbat")
_ALIASES = {"dejavu-mono": "dejavu-sans-mono"}


@dataclass(frozen=True)
class FontFace:
    id: str
    label: str
    files: dict[str, Path]


_cached: list[FontFace] | None = None
_by_id: dict[str, FontFace] | None = None


def catalog() -> list[FontFace]:
    global _cached, _by_id
    if _cached is not None and _by_id is not None:
        return _cached
    faces = _scan()
    _cached = faces
    _by_id = {face.id: face for face in faces}
    for alias, target in _ALIASES.items():
        if alias not in _by_id and target in _by_id:
            _by_id[alias] = _by_id[target]
    return faces


def known_font(font_id: str) -> bool:
    catalog()
    assert _by_id is not None
    return font_id in _by_id


def font_file(font_id: str, slot: str) -> Path | None:
    if slot not in SLOTS:
        return None
    catalog()
    assert _by_id is not None
    face = _by_id.get(font_id)
    if face is None:
        return None
    return face.files.get(slot)


def load_font(font_id: str, size: int, bold: bool, italic: bool) -> ImageFont.ImageFont:
    if bold and italic:
        slot = "bold-italic"
    elif bold:
        slot = "bold"
    elif italic:
        slot = "italic"
    else:
        slot = "regular"
    path = font_file(font_id, slot) or font_file(DEFAULT_FONT, slot)
    if path is not None:
        return ImageFont.truetype(str(path), size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _scan() -> list[FontFace]:
    grouped: dict[str, list[tuple[str, Path]]] = {}
    for family, style, path in _faces():
        if any(word in family.lower() for word in _SKIP):
            continue
        grouped.setdefault(family, []).append((style, path))
    faces: list[FontFace] = []
    used: set[str] = set()
    for label in sorted(grouped, key=str.casefold):
        files = _choose(grouped[label])
        if files is None:
            continue
        face_id = _slug(label, used)
        faces.append(FontFace(face_id, label, files))
    return faces


def _faces() -> list[tuple[str, str, Path]]:
    try:
        raw = subprocess.check_output(["fc-list", "-f", "%{family}\t%{style}\t%{file}\n"], text=True)
    except (OSError, subprocess.CalledProcessError):
        raw = ""
    found: list[tuple[str, str, Path]] = []
    for line in raw.splitlines():
        family, style, file_name = line.split("\t")
        path = Path(file_name)
        if path.suffix.lower() not in {".ttf", ".otf"} or not path.is_file():
            continue
        found.append((family.split(",")[0].strip(), style.split(",")[0].strip().lower(), path))
    return found


def _choose(faces: list[tuple[str, Path]]) -> dict[str, Path] | None:
    regular = _best(faces, _regular_rank)
    if regular is None:
        return None
    bold = _best(faces, _bold_rank) or regular
    italic = _best(faces, _italic_rank) or regular
    both = _best(faces, _both_rank) or bold
    return {"regular": regular, "bold": bold, "italic": italic, "bold-italic": both}


def _best(faces: list[tuple[str, Path]], rank) -> Path | None:
    scored = [(rank(style.replace("oblique", "italic")), path) for style, path in faces]
    scored = [(score, path) for score, path in scored if score is not None]
    if not scored:
        return None
    scored.sort(key=lambda item: (item[0], len(item[1].name)))
    return scored[0][1]


def _regular_rank(name: str) -> int | None:
    if name in {"regular", "book", "roman"}:
        return 0
    if name in {"medium", "normal"} or name.endswith(" regular"):
        return 1
    return None


def _bold_rank(name: str) -> int | None:
    if "italic" in name or "semi" in name or "extra" in name:
        return None
    if name == "bold":
        return 0
    if name in {"black", "heavy"}:
        return 2
    if "bold" in name:
        return 1
    return None


def _italic_rank(name: str) -> int | None:
    if "bold" in name or "semi" in name or "extra" in name:
        return None
    if name in {"italic", "slanted"}:
        return 0
    if "italic" in name or "slanted" in name:
        return 1
    return None


def _both_rank(name: str) -> int | None:
    if "bold" not in name or ("italic" not in name and "slanted" not in name):
        return None
    if name in {"bold italic", "bold slanted"}:
        return 0
    return 1


def _slug(label: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", label.casefold()).strip("-") or "font"
    face_id = base
    number = 2
    while face_id in used:
        face_id = f"{base}-{number}"
        number += 1
    used.add(face_id)
    return face_id
