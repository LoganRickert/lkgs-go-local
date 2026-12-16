"""Depth Anything V2. One model stays loaded for the render worker."""

from pathlib import Path

import numpy as np
from PIL import Image

from app.services.framing import normalize_near

_MODEL = None
_PROCESSOR = None
_DEVICE = None
_MODEL_NAME = None

MODEL_IDS = {
    "small": "depth-anything/Depth-Anything-V2-Small-hf",
    "base": "depth-anything/Depth-Anything-V2-Base-hf",
    "large": "depth-anything/Depth-Anything-V2-Large-hf",
}


def estimate(rgb: np.ndarray, model_name: str, cache_dir: Path) -> np.ndarray:
    """Return a float32 map, 0 far and 1 near, the same size as rgb."""

    if model_name in {"godepth_v2", "godepth_v2m"}:
        from app.services.godepth import estimate as estimate_godepth

        return estimate_godepth(rgb, model_name)
    predicted = _predict(rgb, model_name, cache_dir)
    return normalize_near(predicted)


def _predict(rgb: np.ndarray, model_name: str, cache_dir: Path) -> np.ndarray:
    import torch

    processor, model, device = _load(model_name, cache_dir)
    inputs = processor(images=Image.fromarray(rgb), return_tensors="pt")
    inputs = {key: value.to(device) for key, value in inputs.items()}
    with torch.no_grad():
        predicted = model(**inputs).predicted_depth
    predicted = torch.nn.functional.interpolate(
        predicted.unsqueeze(1),
        size=rgb.shape[:2],
        mode="bicubic",
        align_corners=False,
    )
    return predicted[0, 0].detach().float().cpu().numpy()


def _snapshot_ready(cache_dir: Path, model_id: str) -> bool:
    repo = cache_dir / f"models--{model_id.replace('/', '--')}" / "snapshots"
    if not repo.is_dir():
        return False
    needed = ("preprocessor_config.json", "config.json", "model.safetensors")
    return any(
        folder.is_dir() and all((folder / name).is_file() for name in needed) for folder in repo.iterdir()
    )


def _load(model_name: str, cache_dir: Path):
    global _MODEL, _PROCESSOR, _DEVICE, _MODEL_NAME
    if model_name not in MODEL_IDS:
        raise ValueError("depth model must be small, base, or large")
    if _MODEL is not None and _MODEL_NAME == model_name:
        return _PROCESSOR, _MODEL, _DEVICE
    import torch
    from transformers import AutoImageProcessor, AutoModelForDepthEstimation

    cache_dir.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model_id = MODEL_IDS[model_name]
    local_only = _snapshot_ready(cache_dir, model_id)
    processor = AutoImageProcessor.from_pretrained(model_id, cache_dir=str(cache_dir), local_files_only=local_only)
    model = (
        AutoModelForDepthEstimation.from_pretrained(model_id, cache_dir=str(cache_dir), local_files_only=local_only)
        .to(device)
        .eval()
    )
    _PROCESSOR = processor
    _MODEL = model
    _DEVICE = device
    _MODEL_NAME = model_name
    return processor, model, device


def load_upright_rgb(path: str) -> np.ndarray:
    from app.services.library_store import upright

    image = upright(Image.open(path)).convert("RGB")
    return np.asarray(image)


def prepare_rgb(path: str, max_side: int = 960) -> np.ndarray:
    return fit_rgb(load_upright_rgb(path), max_side)


def fit_rgb(rgb: np.ndarray, max_side: int = 960) -> np.ndarray:
    """Shrink an RGB array so its long side is at most max_side."""

    image = Image.fromarray(rgb, mode="RGB")
    width, height = image.size
    scale = max_side / max(width, height, 1)
    if scale < 1:
        image = image.resize((max(int(width * scale), 1), max(int(height * scale), 1)), Image.Resampling.LANCZOS)
    return np.asarray(image)
