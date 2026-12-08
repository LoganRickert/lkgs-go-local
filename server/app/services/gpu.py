"""CUDA switch shared by the quilt view build and the panel weave.

LKGS_GPU=0 stays on the CPU. LKGS_GPU=1 uses CUDA when this torch wheel has it.
An unset flag follows the installed torch, the same way depth does.
Video encode still checks for NVENC on its own.
"""

import os


def use_gpu() -> bool:
    flag = os.environ.get("LKGS_GPU", "").strip().lower()
    if flag in {"0", "false", "no", "off"}:
        return False
    try:
        import torch
    except ModuleNotFoundError:
        return False
    return bool(torch.cuda.is_available())


def gpu_fallback(exc: Exception) -> None:
    """Log the first GPU quilt failure, then let the caller use the CPU."""

    if getattr(gpu_fallback, "warned", False):
        return
    gpu_fallback.warned = True
    import logging

    logging.getLogger(__name__).warning("Quilt GPU failed (%s). Using the CPU.", exc)
