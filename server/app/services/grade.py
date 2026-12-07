"""Color adjustments for a still photo.

The same steps run in client/src/grade.ts for the editor preview.
Hue, then saturation, then warmth and tint, then contrast, then brightness.
"""

import numpy as np

_LUMA = np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)


def grade_rgb(
    rgb: np.ndarray,
    brightness: float = 0,
    contrast: float = 0,
    saturation: float = 0,
    warmth: float = 0,
    tint: float = 0,
    hue: float = 0,
) -> np.ndarray:
    if rgb.size == 0 or _flat(brightness, contrast, saturation, warmth, tint, hue):
        return rgb
    image = rgb.astype(np.float32) / np.float32(255)
    if abs(hue) >= 0.01:
        matrix = _hue_matrix(float(hue))
        flat = image.reshape(-1, 3)
        image = (flat @ matrix.T).reshape(image.shape)
    if abs(saturation) >= 0.0001:
        luma = image @ _LUMA
        amount = np.float32(1 + saturation)
        image = luma[..., None] + (image - luma[..., None]) * amount
    if abs(warmth) >= 0.0001 or abs(tint) >= 0.0001:
        image = image.copy()
        image[..., 0] += np.float32(warmth * 0.2 + tint * 0.1)
        image[..., 1] += np.float32(tint * -0.15)
        image[..., 2] += np.float32(warmth * -0.2 + tint * 0.05)
    if abs(contrast) >= 0.0001:
        image = (image - np.float32(0.5)) * np.float32(1 + contrast) + np.float32(0.5)
    if abs(brightness) >= 0.0001:
        image = image + np.float32(brightness)
    return np.clip(np.rint(image * np.float32(255)), 0, 255).astype(np.uint8)


def _flat(*values: float) -> bool:
    return all(abs(float(value)) < 0.0001 for value in values)


def _hue_matrix(degrees: float) -> np.ndarray:
    angle = np.deg2rad(degrees)
    cosine = float(np.cos(angle))
    sine = float(np.sin(angle))
    return np.array(
        [
            [
                0.213 + cosine * 0.787 - sine * 0.213,
                0.715 - cosine * 0.715 - sine * 0.715,
                0.072 - cosine * 0.072 + sine * 0.928,
            ],
            [
                0.213 - cosine * 0.213 + sine * 0.143,
                0.715 + cosine * 0.285 + sine * 0.140,
                0.072 - cosine * 0.072 - sine * 0.283,
            ],
            [
                0.213 - cosine * 0.213 - sine * 0.787,
                0.715 - cosine * 0.715 + sine * 0.715,
                0.072 + cosine * 0.928 + sine * 0.072,
            ],
        ],
        dtype=np.float32,
    )
