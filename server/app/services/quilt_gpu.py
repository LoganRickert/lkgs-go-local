"""GPU quilt views and the lenticular weave.

The view build scatters each source pixel onto the destination a closer pixel
should cover. The weave samples that quilt into the 1440 by 2304 panel.
Both match the CPU path. The weave math stays in CPU float32 because CUDA
float32 rounds a few view boundaries the other way.
"""

import math

import numpy as np
import torch
import torch.nn.functional as F

from app.services.lenticular import PLAY_H, SCREEN_W, WeaveCalibration, _BUILTIN

_SCREEN_UV: dict[tuple, tuple[torch.Tensor, torch.Tensor]] = {}


def render_forward_gpu(
    color: np.ndarray,
    disparity: np.ndarray,
    view_count: int,
    edge: str = "",
    edge_jump: float = 0.0,
) -> list[np.ndarray]:
    """The same frames as the CPU splat, built with CUDA scatters."""

    if color.ndim != 3 or color.shape[:2] != disparity.shape[:2]:
        raise RuntimeError("GPU views need an RGB frame the same size as the disparity")
    height, width = disparity.shape
    views = int(view_count)
    order = np.argsort(disparity, axis=1)
    rank = np.empty((height, width), np.int32)
    rank[np.arange(height)[:, None], order] = np.arange(width, dtype=np.int32)
    betas = np.linspace(-1.0, 1.0, views, dtype=np.float32)
    with torch.inference_mode():
        device = "cuda"
        rank_t = torch.from_numpy(rank).to(device)
        disp = torch.from_numpy(np.ascontiguousarray(disparity, dtype=np.float32)).to(device)
        beta_t = torch.from_numpy(np.ascontiguousarray(betas.astype(np.float64))).to(device)
        xs = torch.arange(width, device=device, dtype=torch.float64)
        # The CPU multiplies float32 disparity by a Python float, which is float64.
        dest = torch.round(xs.view(1, 1, width) - disp.double().unsqueeze(0) * beta_t.view(views, 1, 1))
        dest = dest.to(torch.int32)
        valid = (dest >= 0) & (dest < width)
        safe = dest.clamp(0, width - 1)
        spread = rank_t.unsqueeze(0).expand(views, -1, -1)
        keys = torch.where(valid, spread, torch.full_like(spread, -1))
        win = torch.full((views, height, width), -1, device=device, dtype=torch.int32)
        win.scatter_reduce_(2, safe, keys, reduce="amax", include_self=True)
        known = win >= 0
        is_winner = valid & (keys == torch.gather(win, 2, safe))
        src_index = torch.arange(width, device=device, dtype=torch.int32).view(1, 1, width).expand(views, height, width)
        src_index = torch.where(is_winner, src_index, torch.full_like(src_index, -1))
        win_src = torch.full((views, height, width), -1, device=device, dtype=torch.int32)
        win_src.scatter_reduce_(2, safe, src_index, reduce="amax", include_self=True)
        gather_src = win_src.clamp(min=0)
        color_t = torch.from_numpy(np.ascontiguousarray(color)).to(device)
        channels = color_t.shape[-1]
        canvas = torch.gather(
            color_t.unsqueeze(0).expand(views, -1, -1, -1),
            2,
            gather_src.unsqueeze(-1).expand(-1, -1, -1, channels),
        )
        canvas = torch.where(known.unsqueeze(-1), canvas, torch.zeros_like(canvas))
        depth_at = torch.gather(disp.unsqueeze(0).expand(views, -1, -1), 2, gather_src)
        depth_at = torch.where(known, depth_at, torch.full_like(depth_at, 1.0e9))
        filled = _fill(canvas, depth_at, known, edge, float(edge_jump))
    frames = filled.cpu().numpy()
    return [frames[index] for index in range(views)]


def _fill(
    canvas: torch.Tensor,
    depth_at: torch.Tensor,
    known: torch.Tensor,
    edge: str,
    edge_jump: float,
) -> torch.Tensor:
    views, height, width = known.shape
    idx = torch.arange(width, device=known.device).view(1, 1, width)
    missing_left = torch.full(known.shape, -1, device=known.device, dtype=torch.long)
    missing_right = torch.full(known.shape, width, device=known.device, dtype=torch.long)
    left = torch.cummax(torch.where(known, idx, missing_left), dim=2).values
    right = torch.flip(torch.cummin(torch.flip(torch.where(known, idx, missing_right), (2,)), dim=2).values, (2,))
    has_left = left >= 0
    has_right = right < width
    any_known = known.any(dim=2, keepdim=True)
    left_use = torch.where(has_left, left, right).clamp(0, width - 1)
    right_use = torch.where(has_right, right, left).clamp(0, width - 1)
    left_depth = torch.gather(depth_at, 2, left_use)
    right_depth = torch.gather(depth_at, 2, right_use)
    choose = torch.where(left_depth <= right_depth, left_use, right_use)
    channels = canvas.shape[-1]
    filled = torch.gather(canvas, 2, choose.unsqueeze(-1).expand(-1, -1, -1, channels))
    holes = ~known
    can_fill = holes & any_known
    cliff = has_left & has_right & (left != right) & (edge_jump > 0) & ((left_depth - right_depth).abs() >= edge_jump)
    if edge == "black":
        paint = can_fill & ~cliff
        soften = paint
    elif edge == "background":
        paint = can_fill
        soften = can_fill & ~cliff
    else:
        paint = can_fill
        soften = can_fill
    canvas = torch.where(paint.unsqueeze(-1), filled, canvas)
    if not bool(soften.any()):
        return canvas
    if width < 3:
        raise RuntimeError("GPU blur needs a wider row")
    # OpenCV's 5 by 1 blur on bytes is this 1/16 kernel with reflect edges.
    blurred = canvas.permute(0, 1, 3, 2).to(torch.float32).reshape(views * height, channels, width)
    blurred = F.pad(blurred, (2, 2), mode="reflect")
    blurred = (
        blurred[..., :-4]
        + 4 * blurred[..., 1:-3]
        + 6 * blurred[..., 2:-2]
        + 4 * blurred[..., 3:-1]
        + blurred[..., 4:]
        + 8
    ) / 16
    blurred = blurred.to(canvas.dtype).reshape(views, height, channels, width).permute(0, 1, 3, 2)
    return torch.where(soften.unsqueeze(-1), blurred, canvas)


def weave_panel_gpu(
    quilt: np.ndarray,
    columns: int,
    rows: int,
    calibration: WeaveCalibration | None = None,
) -> np.ndarray:
    """Sample a quilt into the panel. Coordinates match the CPU weave."""

    quilt_h, quilt_w = quilt.shape[:2]
    if quilt_h < 1 or quilt_w < 1:
        raise RuntimeError("GPU weave needs a quilt with pixels")
    chosen = calibration or _BUILTIN
    with torch.inference_mode():
        horizontal, vertical = _screen_uv(columns, rows, chosen)
        rgb = torch.from_numpy(np.ascontiguousarray(quilt)).to("cuda").permute(2, 0, 1).unsqueeze(0).float()
        samples = []
        for channel in range(3):
            map_x = horizontal[channel] * quilt_w - 0.5
            map_y = (1.0 - vertical[channel]) * quilt_h - 0.5
            grid_x = ((map_x + 0.5) / quilt_w) * 2 - 1
            grid_y = ((map_y + 0.5) / quilt_h) * 2 - 1
            grid = torch.stack((grid_x, grid_y), dim=-1).unsqueeze(0)
            sampled = torch.nn.functional.grid_sample(
                rgb,
                grid,
                mode="bilinear",
                padding_mode="border",
                align_corners=False,
            )
            samples.append(sampled[0])
        red = 2 if chosen.flip_subp else 0
        blue = 0 if chosen.flip_subp else 2
        panel = torch.stack((samples[red][0], samples[1][1], samples[blue][2]), dim=-1)
        panel = panel.round().clamp(0, 255).to(torch.uint8)
    return panel.cpu().numpy()


def _screen_uv(columns: int, rows: int, calibration: WeaveCalibration) -> tuple[torch.Tensor, torch.Tensor]:
    """Quilt coordinates for each subpixel, cached on the GPU.

    Built with CPU float32 so the view boundaries match numpy. CUDA float32
    flips a few of those boundaries.
    """

    key = (int(columns), int(rows), calibration)
    found = _SCREEN_UV.get(key)
    if found is not None:
        return found
    sign = -1.0 if calibration.flip_x else 1.0
    tilt = (calibration.screen_h / (calibration.screen_w * calibration.slope)) * sign
    subp = (1.0 / (calibration.screen_w * 3.0)) * sign
    pitch = ((calibration.pitch * calibration.screen_w) / calibration.dpi) * math.cos(
        math.atan(1.0 / calibration.slope)
    )
    view_count = float(columns * rows)
    cols = float(columns)
    row_count = float(rows)
    ys = (torch.arange(PLAY_H, dtype=torch.float32) + 0.5) / PLAY_H
    xs = (torch.arange(SCREEN_W, dtype=torch.float32) + 0.5) / SCREEN_W
    channel = torch.arange(3, dtype=torch.float32)[:, None, None]
    uv_x = xs[None, :]
    uv_y = (1.0 - ys)[:, None]
    if calibration.flip_x:
        uv_x = 1.0 - uv_x
    if calibration.flip_y:
        uv_y = 1.0 - uv_y
    view = (uv_x + channel * subp + uv_y * tilt) * pitch - calibration.center
    view = torch.remainder(view + torch.ceil(torch.abs(view)), 1.0)
    if calibration.inv_view:
        view = 1.0 - view
    index = torch.clamp(torch.floor(view * view_count), 0.0, view_count - 1.0)
    tile_x = torch.remainder(index, cols)
    tile_y = torch.floor(index / cols)
    horizontal = ((tile_x + uv_x) / cols).contiguous().cuda()
    vertical = ((tile_y + uv_y) / row_count).contiguous().cuda()
    _SCREEN_UV[key] = (horizontal, vertical)
    return horizontal, vertical
