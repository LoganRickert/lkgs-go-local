"""Trim, frame, and encode quilt video with the ffmpeg on PATH."""

import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

from app.config import Settings

VIDEO_SUFFIXES = {".mp4", ".m4v", ".mkv", ".mov"}
CHUNK_BYTES = 8 * 1024 * 1024


class VideoError(RuntimeError):
    pass


def ffmpeg_ready(settings: Settings) -> bool:
    return _executable(settings.ffmpeg) and _executable(settings.ffprobe)


def _executable(name: str) -> bool:
    path = Path(name)
    if path.is_file() and path.stat().st_mode & 0o111:
        return True
    return shutil.which(name) is not None


def require_ffmpeg(settings: Settings) -> None:
    if not ffmpeg_ready(settings):
        raise VideoError("Video needs ffmpeg and ffprobe. Use the ffmpeg image, or install them on PATH.")


def probe_duration(settings: Settings, path: Path) -> float:
    require_ffmpeg(settings)
    completed = subprocess.run(
        [
            settings.ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise VideoError(completed.stderr.strip() or "ffprobe could not read that video")
    try:
        duration = float(completed.stdout.strip() or "0")
    except ValueError as exc:
        raise VideoError("ffprobe did not report a duration") from exc
    if duration <= 0:
        raise VideoError("That video has no duration")
    return duration


def rotation_filter(degrees: int) -> str:
    turns = (int(degrees) // 90) % 4
    if turns == 1:
        return "transpose=1"
    if turns == 2:
        return "transpose=1,transpose=1"
    if turns == 3:
        return "transpose=2"
    return ""


def frame_filter(rotation: int, fps: int | None, skip: int = 0) -> str:
    parts = []
    turned = rotation_filter(rotation)
    if turned:
        parts.append(turned)
    if fps:
        parts.append(f"fps={int(fps)}")
    if skip > 0:
        # The comma inside gte() has to be escaped so ffmpeg does not split the filter.
        parts.append(f"select=gte(n\\,{int(skip)})")
    parts.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
    return ",".join(parts)


def clip_bounds(start: float, end: float, duration: float) -> tuple[float, float]:
    start = max(float(start), 0.0)
    end = float(end) if end and end > start else duration
    end = min(end, duration)
    if end <= start:
        raise VideoError("The clip end must be after the start")
    return start, end


def frame_total(start: float, end: float, fps: int) -> int:
    return max(int(round((end - start) * int(fps))), 1)


def extract_still(settings: Settings, source: Path, dest: Path, start: float, rotation: int) -> tuple[int, int]:
    """Write one rotated frame. The editor uses this as the photo."""

    require_ffmpeg(settings)
    dest.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(start, 0):.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            frame_filter(rotation, None),
            str(dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not dest.is_file():
        raise VideoError(completed.stderr.strip() or "ffmpeg could not read a frame")
    with Image.open(dest) as image:
        return image.size


_decoders: dict[int, subprocess.Popen] = {}


def open_decoder(
    settings: Settings,
    source: Path,
    start: float,
    end: float,
    rotation: int,
    fps: int,
    skip: int = 0,
) -> subprocess.Popen:
    return subprocess.Popen(
        [
            settings.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{start:.3f}",
            "-to",
            f"{end:.3f}",
            "-i",
            str(source),
            "-vf",
            frame_filter(rotation, fps, skip),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def take_decoder(photo_id: int) -> subprocess.Popen | None:
    """Continue a decoder that was left open so a photo job could run."""

    process = _decoders.pop(photo_id, None)
    if process is None:
        return None
    if process.poll() is not None:
        close_process(process)
        return None
    return process


def park_decoder(photo_id: int, process: subprocess.Popen | None) -> None:
    if process is None:
        return
    previous = _decoders.pop(photo_id, None)
    if previous is not None and previous is not process:
        close_process(previous, kill=True)
    _decoders[photo_id] = process


def release_decoder(photo_id: int) -> None:
    close_process(_decoders.pop(photo_id, None), kill=True)


def read_frame(stream, size: int) -> bytes | None:
    buffer = bytearray()
    while len(buffer) < size:
        chunk = stream.read(size - len(buffer))
        if not chunk:
            return None
        buffer.extend(chunk)
    return bytes(buffer)


def open_encoder(settings: Settings, dest: Path, width: int, height: int, fps: int, crf: int) -> subprocess.Popen:
    dest.parent.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(
        [
            settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(int(fps)),
            "-i",
            "pipe:0",
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            str(int(crf)),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def close_process(process: subprocess.Popen | None, kill: bool = False) -> None:
    if process is None:
        return
    if kill and process.poll() is None:
        process.kill()
    if process.stdin:
        try:
            process.stdin.close()
        except OSError:
            pass
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def audio_stream(settings: Settings, path: Path) -> int | None:
    """First audio stream ffmpeg can name. Phone files often lead with a stream it cannot decode."""

    completed = subprocess.run(
        [
            settings.ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index,codec_name",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        return None
    for line in completed.stdout.splitlines():
        index, _, name = line.partition(",")
        if index.strip().isdigit() and name.strip():
            return int(index)
    return None


def clamp_gain(value: float) -> float:
    return min(max(float(value), -60.0), 10.0)


def attach_source_audio(
    settings: Settings,
    video: Path,
    source: Path,
    start: float,
    end: float,
    dest: Path,
    gain_db: float = -5.0,
) -> None:
    """Keep the clip's soundtrack on the quilt. A silent source stays picture only."""

    require_ffmpeg(settings)
    stream = audio_stream(settings, source)
    if stream is None:
        if video.resolve() != dest.resolve():
            video.replace(dest)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-ss",
            f"{max(start, 0):.3f}",
            "-to",
            f"{end:.3f}",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            f"1:{stream}",
            "-c:v",
            "copy",
            "-filter:a",
            f"volume={clamp_gain(gain_db):.1f}dB",
            "-c:a",
            "aac",
            "-ac",
            "2",
            "-b:a",
            "160k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not dest.is_file():
        raise VideoError(completed.stderr.strip() or "ffmpeg could not add the audio")
    if video.resolve() != dest.resolve():
        video.unlink(missing_ok=True)


def concat_parts(settings: Settings, parts: list[Path], dest: Path) -> None:
    if len(parts) == 1:
        parts[0].replace(dest)
        return
    listing = dest.with_suffix(".txt")
    listing.write_text("".join(f"file '{part.resolve()}'\n" for part in parts), encoding="utf-8")
    completed = subprocess.run(
        [
            settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            str(dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    listing.unlink(missing_ok=True)
    if completed.returncode != 0 or not dest.is_file():
        raise VideoError(completed.stderr.strip() or "ffmpeg could not join the video")
    for part in parts:
        part.unlink(missing_ok=True)


def black_video(settings: Settings, preset: str, fps: int, crf: int) -> Path:
    """A one second black quilt the device can download over a video it should forget."""

    from app.services.decks import preset_layout

    layout = preset_layout(preset)
    dest = settings.data_dir / "black" / f"{preset}-{int(fps)}-{int(crf)}.mp4"
    if dest.is_file():
        return dest
    require_ffmpeg(settings)
    dest.parent.mkdir(parents=True, exist_ok=True)
    width = int(layout["canvas_width"])
    height = int(layout["canvas_height"])
    completed = subprocess.run(
        [
            settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={width}x{height}:r={int(fps)}:d=1",
            "-an",
            "-c:v",
            "libx264",
            "-crf",
            str(int(crf)),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not dest.is_file():
        raise VideoError(completed.stderr.strip() or "ffmpeg could not make the placeholder video")
    return dest


def clear_parts(folder: Path) -> None:
    parts = folder / "parts"
    if parts.is_dir():
        shutil.rmtree(parts)


def part_paths(folder: Path) -> list[Path]:
    parts = folder / "parts"
    if not parts.is_dir():
        return []
    return sorted(path for path in parts.iterdir() if path.suffix == ".mp4")


def as_rgb(frame: bytes, width: int, height: int) -> np.ndarray:
    return np.frombuffer(frame, dtype=np.uint8).reshape((height, width, 3))
