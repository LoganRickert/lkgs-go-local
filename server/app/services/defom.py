"""DEFOM-Stereo on a side by side pair. The checkout stays outside this repo."""

import sys
import types
from argparse import Namespace
from pathlib import Path

import numpy as np

_MODEL = None
_ROOT: Path | None = None


def defom_depth(left: np.ndarray, right: np.ndarray, view: dict | None = None) -> np.ndarray:
    """0 far and 1 near, the size of the left eye. Larger shift is closer.

    A square VR180 eye is matched on the flat view the frame shows, the same
    camera RAFT uses. The result is stored back on the equirectangular eye.
    """

    from app.services.stereo import (
        _fill_matte,
        _normalize_picture,
        _place_view_depth,
        picture_mask,
        project_frame,
        vr180_eye,
    )

    if right.shape[:2] != left.shape[:2]:
        import cv2

        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    if vr180_eye(left) and vr180_eye(right):
        seen_left, seen_right, picture, yaw, pitch, wide, roll = project_frame(left, right, view or {})
        scaled = _normalize_picture(_disparity(seen_left, seen_right), picture)
        return _place_view_depth(scaled, left.shape[:2], yaw, pitch, wide, roll)
    picture = picture_mask(left) & picture_mask(right)
    if float(picture.mean()) < 0.2:
        picture = np.ones(left.shape[:2], dtype=bool)
    disparity = _disparity(_fill_matte(left, picture), _fill_matte(right, picture))
    return _normalize_picture(disparity, picture)


def _disparity(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    import torch

    model = _load()
    from core.utils.utils import InputPadder

    def batch(image: np.ndarray) -> torch.Tensor:
        return torch.from_numpy(np.ascontiguousarray(image)).permute(2, 0, 1).float()[None].cuda()

    left_t = batch(left)
    right_t = batch(right)
    padder = InputPadder(left_t.shape, divis_by=32)
    left_t, right_t = padder.pad(left_t, right_t)
    with torch.no_grad():
        disp = model(left_t, right_t, iters=32, scale_iters=8, test_mode=True)
    return padder.unpad(disp).float().cpu().squeeze().numpy().astype(np.float32)


def _use_bfloat16(torch) -> None:
    """Point DEFOM's autocast at bfloat16 before that module is imported."""

    import sys
    from contextlib import contextmanager

    @contextmanager
    def autocast(enabled: bool = True, **_kwargs):
        if not enabled:
            yield
            return
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            yield

    torch.cuda.amp.autocast = autocast
    module = sys.modules.get("core.defom_stereo")
    if module is not None:
        module.autocast = autocast


def _load():
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("DEFOM needs a CUDA GPU")
    root = _root()
    checkpoint = root / "checkpoints" / "defomstereo_vitl_sceneflow.pth"
    # FP16 autocast overflows this network to NaN. Bfloat16 is the half precision that stays finite.
    _use_bfloat16(torch)
    _prepare_import(root)
    from core.defom_stereo import DEFOMStereo

    args = Namespace(
        mixed_precision=True,
        dinov2_encoder="vitl",
        idepth_scale=0.5,
        hidden_dims=[128, 128, 128],
        corr_implementation="reg",
        shared_backbone=False,
        corr_levels=2,
        corr_radius=4,
        scale_list=[0.125, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0],
        scale_corr_radius=2,
        n_downsample=2,
        context_norm="batch",
        n_gru_layers=3,
    )
    model = DEFOMStereo(args)
    loaded = torch.load(checkpoint, map_location="cpu", weights_only=False)
    state = loaded["model"] if isinstance(loaded, dict) and "model" in loaded else loaded
    if any(str(key).startswith("module.") for key in state):
        state = {str(key).removeprefix("module."): value for key, value in state.items()}
    model.load_state_dict(state)
    model.cuda().eval()
    _MODEL = model
    return model


def _root() -> Path:
    global _ROOT
    if _ROOT is not None:
        return _ROOT
    from app.config import get_settings

    configured = get_settings().defom_dir
    if configured is None or not str(configured).strip():
        raise RuntimeError("DEFOM is not configured. Set LKGS_DEFOM_DIR to the DEFOM checkout.")
    root = Path(configured)
    code = root / "core" / "defom_stereo.py"
    checkpoint = root / "checkpoints" / "defomstereo_vitl_sceneflow.pth"
    if not code.is_file() or not checkpoint.is_file():
        raise RuntimeError("The DEFOM checkout is missing the stereo code or the SceneFlow checkpoint.")
    _ROOT = root
    return root


def _prepare_import(root: Path) -> None:
    entry = str(root)
    if entry not in sys.path:
        sys.path.insert(0, entry)
    import timm.layers
    from timm.layers import DropPath

    shim = types.ModuleType("timm.models.layers")
    shim.DropPath = DropPath
    sys.modules["timm.models.layers"] = shim
