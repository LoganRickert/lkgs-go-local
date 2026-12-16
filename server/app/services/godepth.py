"""GoDepth V2 height maps. The checkout and checkpoints stay outside this repo."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

INPUT_W = 176
INPUT_H = 256
_MODELS = {
    "godepth_v2": ("v2", Path("weights") / "godepth-v2.pt"),
    "godepth_v2m": ("v2m", Path("weights") / "godepth-v2m.pt"),
}
_LOADED = None
_LOADED_NAME = None


def estimate(rgb: np.ndarray, model_name: str, predict=None) -> np.ndarray:
    """Return a float32 map, 0 far and 1 near, the same size as rgb.

    predict, when given, receives the 256 by 176 network window and returns that
    window's height map. The depth worker leaves it unset and runs the checkpoint.
    """

    if predict is None:
        loaded = _load(model_name)

        def predict(window, _loaded=loaded):
            return _predict(window, _loaded)

    return _place(rgb, predict)


def numba_kernels():
    """Return the compiled 66-view splat when Numba and the checkout import.

    The pair is (render_wide, workspace). None means the Python splat should run.
    """

    if not prepare_import():
        return None
    # Numba refuses to cache beside a checkout it cannot write. Keep the cache local.
    os.environ.setdefault("NUMBA_CACHE_DIR", str(Path(tempfile.gettempdir()) / "lkgs-numba-cache"))
    try:
        from godepthv2 import fast_views
    except (ImportError, RuntimeError):
        return None
    if not getattr(fast_views, "HAS_NUMBA", False):
        return None
    return fast_views._render_wide, fast_views._workspace


def prepare_import() -> bool:
    """Put the checkout's src directory on the path when the package is not installed."""

    try:
        import godepthv2  # noqa: F401
    except ImportError:
        try:
            root = _root()
        except RuntimeError:
            return False
        source = root / "src"
        if not (source / "godepthv2" / "__init__.py").is_file():
            return False
        entry = str(source)
        if entry not in sys.path:
            sys.path.insert(0, entry)
    return True


def _place(rgb: np.ndarray, predict) -> np.ndarray:
    """Lock the top and bottom to the sensor and keep the photo's aspect ratio.

    The width is scaled by the same amount as the height. It is not stretched
    to fill the sensor. A photo wider than the sensor is cropped to the middle,
    and the unseen sides keep the edge depth.
    """

    height, width = rgb.shape[:2]
    fitted = _fit_height(rgb)
    fit_h, fit_w = fitted.shape[:2]
    channels = rgb.shape[2]
    if fit_w <= INPUT_W:
        x = (INPUT_W - fit_w) // 2
        window = np.zeros((INPUT_H, INPUT_W, channels), np.uint8)
        window[:, x : x + fit_w] = fitted
        if x > 0:
            window[:, :x] = window[:, x : x + 1]
        if x + fit_w < INPUT_W:
            window[:, x + fit_w :] = window[:, x + fit_w - 1 : x + fit_w]
        local = _sensor_depth(predict(window))
        content = local[:, x : x + fit_w]
        if content.shape[0] != height or content.shape[1] != width:
            content = cv2.resize(content, (width, height), interpolation=cv2.INTER_LINEAR)
        return np.clip(content, 0.0, 1.0).astype(np.float32)

    x0 = (fit_w - INPUT_W) // 2
    window = np.ascontiguousarray(fitted[:, x0 : x0 + INPUT_W])
    local = _sensor_depth(predict(window))
    left = int(round(x0 * width / fit_w))
    right = int(round((x0 + INPUT_W) * width / fit_w))
    right = min(width, max(right, left + 1))
    left = min(max(left, 0), right - 1)
    seen = cv2.resize(local, (right - left, height), interpolation=cv2.INTER_LINEAR)
    placed = np.empty((height, width), np.float32)
    placed[:, left:right] = seen
    if left > 0:
        placed[:, :left] = seen[:, :1]
    if right < width:
        placed[:, right:] = seen[:, -1:]
    return np.clip(placed, 0.0, 1.0).astype(np.float32)


def _fit_height(rgb: np.ndarray) -> np.ndarray:
    """Scale so the top and bottom meet the sensor. Width keeps the same scale."""

    height, width = rgb.shape[:2]
    fit_w = INPUT_W if height < 1 else max(1, int(round(width * INPUT_H / height)))
    return cv2.resize(np.ascontiguousarray(rgb), (fit_w, INPUT_H), interpolation=cv2.INTER_AREA)


def _sensor_depth(predicted) -> np.ndarray:
    local = np.asarray(predicted, np.float32)
    if local.shape[:2] != (INPUT_H, INPUT_W):
        local = cv2.resize(local, (INPUT_W, INPUT_H), interpolation=cv2.INTER_LINEAR)
    return local


def _root() -> Path:
    from app.config import get_settings

    configured = get_settings().godepth_dir
    if configured is None or not str(configured).strip():
        raise RuntimeError("GoDepth needs LKGS_GODEPTH_DIR.")
    return Path(configured)


def _load(model_name: str):
    global _LOADED, _LOADED_NAME
    if model_name not in _MODELS:
        raise ValueError("depth model must be small, base, large, godepth_v2, or godepth_v2m")
    if _LOADED is not None and _LOADED_NAME == model_name:
        return _LOADED
    import torch

    kind, relative = _MODELS[model_name]
    root = _root()
    code = root / "src" / "godepthv2" / "variants.py"
    checkpoint = root / relative
    if not code.is_file() or not checkpoint.is_file():
        label = "GoDepthV2m" if model_name == "godepth_v2m" else "GoDepthV2"
        raise RuntimeError(f"The GoDepth checkout is missing the code or the {label} checkpoint.")
    prepare_import()
    from godepthv2.closer import FastDepth
    from godepthv2.variants import load_checkpoint

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model, _, _ = load_checkpoint(checkpoint, arch=kind, map_location=device)
    model.to(device)
    loaded = FastDepth(model, device)
    _LOADED = loaded
    _LOADED_NAME = model_name
    return loaded


def _predict(window: np.ndarray, loaded) -> np.ndarray:
    return np.array(loaded(window), dtype=np.float32, copy=True)
