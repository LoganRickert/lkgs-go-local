"""Trim, frame, and encode quilt video with the ffmpeg on PATH."""

import os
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


_nvenc_bins: dict[str, bool] = {}


def _ffmpeg_has_nvenc(settings: Settings) -> bool:
    key = settings.ffmpeg
    cached = _nvenc_bins.get(key)
    if cached is not None:
        return cached
    completed = subprocess.run(
        [settings.ffmpeg, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=False,
    )
    found = completed.returncode == 0 and "h264_nvenc" in completed.stdout
    _nvenc_bins[key] = found
    return found


def use_gpu_video(settings: Settings) -> bool:
    """True when this process should decode video on the GPU.

    LKGS_GPU=0 forces the CPU. LKGS_GPU=1 uses CUDA when ffmpeg has NVENC.
    Otherwise a CUDA build of torch turns it on. The file sent to the Go is
    still encoded with x264.
    """

    flag = os.environ.get("LKGS_GPU", "").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    if flag in {"1", "true", "yes", "on"}:
        return _ffmpeg_has_nvenc(settings)
    try:
        import torch
    except ModuleNotFoundError:
        return False
    return bool(torch.cuda.is_available()) and _ffmpeg_has_nvenc(settings)


def video_codec_args(settings: Settings, crf: int, width: int, height: int, fps: int = 24) -> list[str]:
    """H.264 the Go can keep decoding.

    NVENC leaves about 250 frames between keyframes and uses B-frames. A PC
    plays that. When the Go loses a frame, the green blocks and the held
    picture last until the next keyframe, while the audio keeps going.
    x264 with no B-frames and a keyframe every second can start clean again
    on the next second. Width and height are accepted so callers can keep
    passing the frame size.
    """

    del settings, width, height
    interval = max(int(fps), 1)
    return [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(int(crf)),
        "-profile:v",
        "main",
        "-bf",
        "0",
        "-refs",
        "1",
        "-g",
        str(interval),
        "-keyint_min",
        str(interval),
        "-sc_threshold",
        "0",
    ]


def _decode_args(settings: Settings) -> list[str]:
    if not use_gpu_video(settings):
        return []
    return ["-hwaccel", "cuda"]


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


def default_depth_stride(fps: int) -> int:
    """A quarter of the frame rate, so a new video samples height about four times a second."""

    rate = min(max(int(fps), 1), 60)
    return min(240, max(1, (rate + 2) // 4))


def depth_span(index: int, total: int, stride: int) -> tuple[int, int]:
    """The two height-map frames that bracket this one. A stride of 1 uses the frame itself."""

    total = max(int(total), 1)
    index = min(max(int(index), 0), total - 1)
    step = max(int(stride), 1)
    if step <= 1:
        return index, index
    key = min(index - (index % step), total - 1)
    return key, min(key + step, total - 1)


def blend_depth(start: np.ndarray, end: np.ndarray, index: int, key: int, nxt: int) -> np.ndarray:
    """Mix two height maps. The ends stay put, and the frames between slide from one to the other."""

    if end.shape[:2] != start.shape[:2]:
        import cv2

        end = cv2.resize(end, (start.shape[1], start.shape[0]), interpolation=cv2.INTER_LINEAR)
    if nxt <= key or index <= key:
        return start.astype(np.float32, copy=False)
    if index >= nxt:
        return end.astype(np.float32, copy=False)
    weight = (index - key) / (nxt - key)
    return ((1.0 - weight) * start.astype(np.float32) + weight * end.astype(np.float32)).astype(np.float32)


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
            *_decode_args(settings),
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
            *_decode_args(settings),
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


def read_indexed_frame(
    settings: Settings,
    source: Path,
    start: float,
    end: float,
    rotation: int,
    fps: int,
    skip: int,
    width: int,
    height: int,
) -> np.ndarray | None:
    """One frame from the same filter the video render uses. The caller already has the stream."""

    process = open_decoder(settings, source, start, end, rotation, fps, skip)
    try:
        if process.stdout is None:
            return None
        raw = read_frame(process.stdout, width * height * 3)
    finally:
        close_process(process, kill=True)
    if raw is None:
        return None
    return as_rgb(raw, width, height)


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
            *video_codec_args(settings, crf, width, height, fps),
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


# Names ffprobe gives a stream this ffmpeg can turn into AAC. "unknown" is the
# Apple spatial track (apac). It has no decoder here, and mapping it fails the render.
_AUDIO_CODECS = {"aac", "mp3", "ac3", "eac3", "opus", "vorbis", "flac", "alac", "pcm_s16le", "pcm_s16be", "pcm_s24le"}


def audio_stream(settings: Settings, path: Path) -> int | None:
    """First audio stream ffmpeg can decode. Phone files often lead with one it cannot."""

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
        if index.strip().isdigit() and name.strip().lower() in _AUDIO_CODECS:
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
    gain_db: float = -25.0,
    *,
    discard_video: bool = True,
) -> None:
    """Keep the clip's soundtrack on the quilt. A silent source stays picture only.

    The Go clocks audio at 48 kHz. A 44.1 kHz track plays fast on it, so the
    sound buzzes and falls further behind the picture. A laptop resamples, so
    the same file sounds right there.
    """

    require_ffmpeg(settings)
    stream = audio_stream(settings, source)
    if stream is None:
        if discard_video and video.resolve() != dest.resolve():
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
            "-ar",
            "48000",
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
    if discard_video and video.resolve() != dest.resolve():
        video.unlink(missing_ok=True)


def apply_audio_gain(
    settings: Settings,
    video: Path,
    source: Path,
    start: float,
    end: float,
    gain_db: float,
) -> None:
    """Replace the soundtrack on a finished video. The picture is copied as it is."""

    require_ffmpeg(settings)
    if not video.is_file():
        raise VideoError("Save the video before changing its audio")
    if not source.is_file():
        raise VideoError("The original video is missing")
    if audio_stream(settings, source) is None:
        raise VideoError("This video has no audio")
    mixed = video.with_name("quilt.audio.mp4")
    try:
        attach_source_audio(
            settings,
            video,
            source,
            start,
            end,
            mixed,
            gain_db,
            discard_video=False,
        )
    except Exception:
        mixed.unlink(missing_ok=True)
        raise
    mixed.replace(video)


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
    width = int(layout["canvas_width"])
    height = int(layout["canvas_height"])
    codec = "x264"
    dest = settings.data_dir / "black" / f"{preset}-{int(fps)}-{int(crf)}-{codec}.mp4"
    if dest.is_file():
        return dest
    require_ffmpeg(settings)
    dest.parent.mkdir(parents=True, exist_ok=True)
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
            *video_codec_args(settings, crf, width, height, fps),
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
