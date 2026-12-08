"""One eye of a side by side photo, and RAFT depth from the two eyes."""

import numpy as np

from app.services.framing import normalize_near

_RAFT = None
_RAFT_TRANSFORMS = None
_RAFT_DEVICE = None


def eye_box(width: int, height: int, pack: str, eye: str) -> tuple[int, int, int, int] | None:
    """Left-eye rectangle. None when this bitmap is already one eye, or not a pair.

    Left Right puts the left eye on the left unless the eye order says otherwise.
    Top Down puts the left eye on top in that same default.
    """

    layout = pack or ""
    order = eye or ""
    if layout == "lr":
        if width < height * 1.5:
            return None
        half = width // 2
        x = width - half if order == "rl" else 0
        return x, 0, half, height
    if layout == "tb":
        if height < width * 1.5:
            return None
        half = height // 2
        y = height - half if order == "rl" else 0
        return 0, y, width, half
    return None


def crop_eye(image: np.ndarray, pack: str, eye: str) -> np.ndarray:
    box = eye_box(int(image.shape[1]), int(image.shape[0]), pack, eye)
    if box is None:
        return image
    x, y, width, height = box
    return image[y : y + height, x : x + width]


def split_eyes(image: np.ndarray, pack: str, eye: str) -> tuple[np.ndarray, np.ndarray]:
    """Left eye, then right eye. Both are the same size."""

    height, width = image.shape[:2]
    if pack == "tb":
        half = height // 2
        first = image[:half]
        second = image[height - half :]
    else:
        half = width // 2
        first = image[:, :half]
        second = image[:, width - half :]
    if (eye or "") == "rl":
        return second, first
    return first, second


def picture_mask(rgb: np.ndarray) -> np.ndarray:
    """True on the picture. False on a black fisheye matte that touches the border.

    A dark sky inside the circle stays. Only a black region connected to the
    edge of the frame is the unused corner of a dual-fisheye still.
    """

    if rgb.ndim == 2:
        dark = rgb < 2
    else:
        dark = rgb.max(axis=2) < 2
    if not dark.any():
        return np.ones(dark.shape, dtype=bool)
    import cv2

    count, labels = cv2.connectedComponents(dark.astype(np.uint8), connectivity=8)
    if count <= 1:
        return np.ones(dark.shape, dtype=bool)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    edge = edge[edge != 0]
    matte = np.isin(labels, edge)
    if float(matte.mean()) < 0.02:
        return np.ones(dark.shape, dtype=bool)
    grown = cv2.dilate(matte.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (41, 41)))
    return ~grown.astype(bool)


def vr180_eye(rgb: np.ndarray) -> bool:
    """A square eye with no fisheye matte is a VR180 equirectangular export."""

    height, width = rgb.shape[:2]
    if min(height, width) < 32:
        return False
    if abs(height - width) > 0.08 * max(height, width):
        return False
    return float(picture_mask(rgb).mean()) > 0.9


def raft_depth(left: np.ndarray, right: np.ndarray, view: dict | None = None) -> np.ndarray:
    """0 far and 1 near, the size of the left eye. Larger shift is closer.

    A square VR180 eye is matched on the flat view the frame shows. The
    equirectangular picture does not keep corresponding points on the same row.
    The black corners of an unconverted fisheye are filled before the match
    and then painted far, so the circle edge does not become the near surface.
    """

    if right.shape[:2] != left.shape[:2]:
        import cv2

        right = cv2.resize(right, (left.shape[1], left.shape[0]), interpolation=cv2.INTER_AREA)
    if vr180_eye(left) and vr180_eye(right):
        return _framed_raft(left, right, view or {})
    picture = picture_mask(left) & picture_mask(right)
    if float(picture.mean()) < 0.2:
        picture = np.ones(left.shape[:2], dtype=bool)
    disparity = _raft_disparity(_fill_matte(left, picture), _fill_matte(right, picture))
    return _normalize_picture(disparity, picture)


def _raft_disparity(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    flow_x, _flow_y = _raft_flow(left, right)
    # A nearer point moves left in the right eye, so that flow is negative.
    return (-flow_x).astype(np.float32)


def _raft_flow(left: np.ndarray, right: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    import torch

    model, transforms, device = _load_raft()
    left_pad, height, width = _pad_to_multiple(left)
    right_pad, _, _ = _pad_to_multiple(right)
    left_t = torch.from_numpy(np.ascontiguousarray(left_pad).copy()).permute(2, 0, 1)
    right_t = torch.from_numpy(np.ascontiguousarray(right_pad).copy()).permute(2, 0, 1)
    left_t, right_t = transforms(left_t, right_t)
    left_t = left_t.unsqueeze(0).to(device)
    right_t = right_t.unsqueeze(0).to(device)
    with torch.no_grad():
        flows = model(left_t, right_t)
    flow = flows[-1][0].detach().float().cpu().numpy()
    return flow[0, :height, :width].astype(np.float32), flow[1, :height, :width].astype(np.float32)


# The long side of the flat view RAFT sees. The saved map is still the whole eye.
_VIEW_LONG_SIDE = 960


def project_frame(left: np.ndarray, right: np.ndarray, view: dict):
    """Both eyes through the frame's camera, plus the mask and that camera.

    The long side of the view is 960. A wider field covers the quilt's side margin.
    """

    import math

    from app.services.projection import perspective_aim, reproject

    tile_w = max(int(view.get("tile_w", 372)), 8)
    tile_h = max(int(view.get("tile_h", 682)), 8)
    margin = max(int(view.get("margin", 0)), 0)
    roll = float(view.get("roll", 0) or 0)
    yaw, pitch, hfov, view_w, view_h, _dest_y, _dest_h = perspective_aim(
        str(view.get("fit_mode") or "cover"),
        float(view.get("pan_x", 0) or 0),
        float(view.get("pan_y", 0) or 0),
        float(view.get("zoom", 1) or 1),
        tile_w,
        tile_h,
    )
    total_w = view_w + 2 * margin
    wide = hfov
    if margin > 0 and view_w > 0:
        half = min(math.tan(hfov / 2.0) * total_w / view_w, math.tan(math.radians(85.0)))
        wide = 2.0 * math.atan(half)
    scale = _VIEW_LONG_SIDE / max(view_h, 1)
    out_w = max(32, int(round(total_w * scale)))
    out_h = max(32, int(round(view_h * scale)))
    seen_left = reproject(left, yaw, pitch, wide, out_w, out_h, roll)
    seen_right = reproject(right, yaw, pitch, wide, out_w, out_h, roll)
    white = np.full(left.shape[:2], 255, np.uint8)
    picture = reproject(white, yaw, pitch, wide, out_w, out_h, roll) > 0
    return seen_left, seen_right, picture, yaw, pitch, wide, roll


def _framed_raft(left: np.ndarray, right: np.ndarray, view: dict) -> np.ndarray:
    """Match the flat frame, then store that depth on the equirectangular eye."""

    seen_left, seen_right, picture, yaw, pitch, wide, roll = project_frame(left, right, view)
    disparity = _raft_disparity(seen_left, seen_right)
    scaled = _normalize_picture(disparity, picture)
    guide = seen_left.astype(np.float32).mean(axis=2) / 255.0
    radius = max(3, int(round(6 * max(seen_left.shape[:2]) / 960.0)))
    sharp = np.clip(_guided_filter(guide, scaled, radius, 2e-4), 0.0, 1.0).astype(np.float32)
    sharp[~picture] = 0
    return _place_view_depth(sharp, left.shape[:2], yaw, pitch, wide, roll)


def _place_view_depth(
    view: np.ndarray,
    source_shape: tuple[int, int],
    yaw: float,
    pitch: float,
    hfov: float,
    roll: float,
) -> np.ndarray:
    """Paint a flat depth view back onto the equirectangular eye. Outside stays far."""

    import math

    import cv2

    source_h, source_w = source_shape
    out_h, out_w = view.shape[:2]
    aspect = max(out_w, 1) / max(out_h, 1)
    vfov = 2.0 * math.atan(math.tan(hfov / 2.0) / aspect)
    columns = (np.arange(source_w) + 0.5) / source_w
    rows = (np.arange(source_h) + 0.5) / source_h
    longitude, latitude = np.meshgrid((columns - 0.5) * math.pi, (0.5 - rows) * math.pi)
    world_x = np.sin(longitude) * np.cos(latitude)
    world_y = np.sin(latitude)
    world_z = np.cos(longitude) * np.cos(latitude)
    cos_pitch, sin_pitch = math.cos(pitch), math.sin(pitch)
    camera_y = cos_pitch * world_y - sin_pitch * world_z
    turned_z = sin_pitch * world_y + cos_pitch * world_z
    cos_yaw, sin_yaw = math.cos(yaw), math.sin(yaw)
    rolled_x = cos_yaw * world_x - sin_yaw * turned_z
    forward = sin_yaw * world_x + cos_yaw * turned_z
    radians = math.radians(roll)
    cos_roll, sin_roll = math.cos(radians), math.sin(radians)
    grid_x = cos_roll * rolled_x + sin_roll * camera_y
    grid_y = -sin_roll * rolled_x + cos_roll * camera_y
    tan_h = math.tan(hfov / 2.0)
    tan_v = math.tan(vfov / 2.0)
    inside = forward > 0.05
    level_x = np.divide(grid_x, forward, out=np.zeros_like(grid_x), where=inside)
    level_y = np.divide(grid_y, forward, out=np.zeros_like(grid_y), where=inside)
    map_x = ((level_x / tan_h + 1.0) * 0.5 * out_w - 0.5).astype(np.float32)
    map_y = ((1.0 - level_y / tan_v) * 0.5 * out_h - 0.5).astype(np.float32)
    map_x = np.where(inside, map_x, np.float32(-1))
    map_y = np.where(inside, map_y, np.float32(-1))
    return cv2.remap(view.astype(np.float32), map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)


def _guided_filter(guide: np.ndarray, source: np.ndarray, radius: int, eps: float) -> np.ndarray:
    """Pull a soft depth map onto the edges of the photo."""

    import cv2

    window = radius * 2 + 1

    def box(image: np.ndarray) -> np.ndarray:
        return cv2.blur(image, (window, window))

    mean_guide = box(guide)
    mean_source = box(source)
    covariance = box(guide * source) - mean_guide * mean_source
    variance = box(guide * guide) - mean_guide * mean_guide
    slope = covariance / (variance + eps)
    offset = mean_source - slope * mean_guide
    return (box(slope) * guide + box(offset)).astype(np.float32)


def _fill_matte(rgb: np.ndarray, picture: np.ndarray) -> np.ndarray:
    """Spread the picture into the black corners so the circle is not an edge."""

    if bool(picture.all()):
        return rgb
    import cv2

    color = rgb.astype(np.float32)
    hole = ~picture
    for sigma in (8, 16, 32, 64, 128):
        known = (~hole).astype(np.float32)
        blurred = cv2.GaussianBlur(color * known[..., None], (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)
        weight = cv2.GaussianBlur(known, (0, 0), sigma, borderType=cv2.BORDER_REPLICATE)
        filled = blurred / np.maximum(weight[..., None], 1e-3)
        color[hole] = filled[hole]
        hole = hole & (weight < 0.2)
        if not bool(hole.any()):
            break
    return np.clip(color, 0, 255).astype(np.uint8)


def _normalize_picture(disparity: np.ndarray, picture: np.ndarray) -> np.ndarray:
    """Stretch the picture. The fisheye matte stays far."""

    sample = disparity[picture]
    sample = sample[np.isfinite(sample)]
    if sample.size < 32:
        scaled = normalize_near(disparity)
    else:
        low = float(np.percentile(sample, 1))
        high = float(np.percentile(sample, 99))
        if high - low < 1e-6:
            scaled = np.zeros_like(disparity, dtype=np.float32)
        else:
            scaled = np.clip((disparity.astype(np.float32) - low) / (high - low), 0.0, 1.0).astype(np.float32)
    scaled = np.array(scaled, dtype=np.float32, copy=True)
    scaled[~picture] = 0
    return scaled


def _pad_to_multiple(image: np.ndarray, multiple: int = 8) -> tuple[np.ndarray, int, int]:
    import cv2

    height, width = image.shape[:2]
    pad_h = (multiple - height % multiple) % multiple
    pad_w = (multiple - width % multiple) % multiple
    if pad_h == 0 and pad_w == 0:
        return image, height, width
    padded = cv2.copyMakeBorder(image, 0, pad_h, 0, pad_w, cv2.BORDER_REPLICATE)
    return padded, height, width


def _load_raft():
    global _RAFT, _RAFT_TRANSFORMS, _RAFT_DEVICE
    if _RAFT is not None:
        return _RAFT, _RAFT_TRANSFORMS, _RAFT_DEVICE
    try:
        import torch
        from torchvision.models.optical_flow import Raft_Small_Weights, raft_small
    except ModuleNotFoundError as exc:
        raise RuntimeError("RAFT needs torchvision. Install it beside torch.") from exc
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    weights = Raft_Small_Weights.DEFAULT
    model = raft_small(weights=weights, progress=True).eval().to(device)
    _RAFT = model
    _RAFT_TRANSFORMS = weights.transforms()
    _RAFT_DEVICE = device
    return model, _RAFT_TRANSFORMS, device
