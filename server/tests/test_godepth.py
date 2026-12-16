from pathlib import Path

import numpy as np
import pytest

from app.services.godepth import INPUT_H, INPUT_W, estimate


def test_godepth_locks_the_top_and_bottom_and_keeps_the_aspect():
    seen = {}

    def predict(window):
        seen["window"] = window.copy()
        return window[:, :, 0].astype(np.float32) / 255.0

    tall = np.zeros((256, 100, 3), np.uint8)
    tall[:, :, 0] = np.linspace(0, 255, 256, dtype=np.uint8)[:, None]
    tall[:, :, 1] = np.linspace(0, 255, 100, dtype=np.uint8)[None, :]
    placed = estimate(tall, "godepth_v2", predict=predict)
    window = seen["window"]
    assert window.shape == (INPUT_H, INPUT_W, 3)
    assert placed.shape == (256, 100)
    assert placed.dtype == np.float32
    assert placed[0].mean() < 0.08
    assert placed[-1].mean() > 0.92
    assert not np.array_equal(placed[0], placed[30])
    # The 100-wide frame stays 100 wide inside the 176 sensor. It is not stretched across it.
    assert np.array_equal(window[:, 0, 1], window[:, 20, 1])
    assert window[0, 38, 1] < 5
    assert window[0, 137, 1] > 250

    wide = np.zeros((80, 240, 3), np.uint8)
    wide[:, :, 0] = np.linspace(0, 255, 80, dtype=np.uint8)[:, None]
    placed = estimate(wide, "godepth_v2", predict=predict)
    assert placed.shape == (80, 240)
    assert placed[0].mean() < 0.08
    assert placed[-1].mean() > 0.92
    assert not np.array_equal(placed[0], placed[20])


def test_depth_anything_stays_on_the_hugging_face_path(monkeypatch):
    from app.services import depth

    calls = []

    def fake(rgb, model_name, cache_dir):
        calls.append(model_name)
        return np.zeros(rgb.shape[:2], np.float32)

    def reject_godepth(*_args, **_kwargs):
        raise AssertionError("GoDepth should not run")

    monkeypatch.setattr(depth, "_predict", fake)
    monkeypatch.setattr("app.services.godepth.estimate", reject_godepth)
    rgb = np.zeros((8, 8, 3), np.uint8)
    depth.estimate(rgb, "small", Path("."))
    assert calls == ["small"]


def test_numba_splat_matches_the_python_splat():
    pytest.importorskip("numba")
    import sys

    src = Path.home() / "git" / "godepthv2" / "src"
    if not (src / "godepthv2" / "fast_views.py").is_file():
        pytest.skip("GoDepth checkout is not available")
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from app.services import quilt
    from app.services.godepth import numba_kernels

    if numba_kernels() is None:
        pytest.skip("GoDepth checkout with Numba is not importable")
    color = np.arange(12 * 20 * 3, dtype=np.uint8).reshape(12, 20, 3)
    disparity = np.linspace(0.0, 3.0, 12 * 20, dtype=np.float32).reshape(12, 20)
    python = quilt._render_forward_cpu(color, disparity, 66)
    compiled = quilt._render_forward_numba(color, disparity)
    assert compiled is not None
    assert len(compiled) == len(python)
    for left, right in zip(python, compiled):
        assert left.shape == right.shape
        assert np.array_equal(left, right)


def test_depth_estimate_sends_godepth_names_to_the_local_checkpoint(monkeypatch):
    from app.services import depth

    calls = []

    def fake(rgb, model_name, predict=None):
        calls.append(model_name)
        return np.zeros(rgb.shape[:2], np.float32)

    monkeypatch.setattr("app.services.godepth.estimate", fake)
    rgb = np.zeros((8, 8, 3), np.uint8)
    depth.estimate(rgb, "godepth_v2", Path("."))
    depth.estimate(rgb, "godepth_v2m", Path("."))
    assert calls == ["godepth_v2", "godepth_v2m"]


def test_godepth_loads_the_released_checkpoint(monkeypatch, tmp_path):
    pytest.importorskip("torch")
    import sys
    import types

    from app.services import godepth

    source = tmp_path / "src" / "godepthv2"
    source.mkdir(parents=True)
    (source / "variants.py").write_text("", encoding="utf-8")
    weights = tmp_path / "weights"
    weights.mkdir()
    checkpoint = weights / "godepth-v2.pt"
    checkpoint.write_bytes(b"pt")
    monkeypatch.setenv("LKGS_GODEPTH_DIR", str(tmp_path))
    seen = {}

    class Model:
        def to(self, device):
            seen["device"] = device
            return self

    def load_checkpoint(path, arch=None, map_location="cpu"):
        seen["path"] = Path(path)
        seen["arch"] = arch
        return Model(), arch, {}

    class FastDepth:
        def __init__(self, model, device):
            seen["model"] = model

        def __call__(self, window):
            return np.full(window.shape[:2], 0.4, np.float32)

    package = types.ModuleType("godepthv2")
    variants = types.ModuleType("godepthv2.variants")
    closer = types.ModuleType("godepthv2.closer")
    variants.load_checkpoint = load_checkpoint
    closer.FastDepth = FastDepth
    monkeypatch.setitem(sys.modules, "godepthv2", package)
    monkeypatch.setitem(sys.modules, "godepthv2.variants", variants)
    monkeypatch.setitem(sys.modules, "godepthv2.closer", closer)
    godepth._LOADED = None
    godepth._LOADED_NAME = None
    rgb = np.zeros((32, 48, 3), np.uint8)
    try:
        placed = estimate(rgb, "godepth_v2")
    finally:
        godepth._LOADED = None
        godepth._LOADED_NAME = None
    assert seen["path"] == checkpoint
    assert seen["arch"] == "v2"
    assert placed.shape == rgb.shape[:2]


def test_godepth_without_weights_names_the_checkpoint(monkeypatch, tmp_path):
    from app.services import godepth

    godepth._LOADED = None
    godepth._LOADED_NAME = None
    source = tmp_path / "src" / "godepthv2"
    source.mkdir(parents=True)
    (source / "variants.py").write_text("# placeholder\n", encoding="utf-8")
    monkeypatch.setenv("LKGS_GODEPTH_DIR", str(tmp_path))
    rgb = np.zeros((32, 32, 3), np.uint8)
    try:
        estimate(rgb, "godepth_v2")
    except RuntimeError as exc:
        assert str(exc) == "The GoDepth checkout is missing the code or the GoDepthV2 checkpoint."
    else:
        raise AssertionError("missing weights should fail")


def test_godepth_without_a_checkout_names_the_setting(monkeypatch):
    monkeypatch.delenv("LKGS_GODEPTH_DIR", raising=False)
    rgb = np.zeros((32, 32, 3), np.uint8)
    try:
        estimate(rgb, "godepth_v2m")
    except RuntimeError as exc:
        assert str(exc) == "GoDepth needs LKGS_GODEPTH_DIR."
    else:
        raise AssertionError("missing checkout should fail")
