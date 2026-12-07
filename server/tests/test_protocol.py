import numpy as np

from app.services.decks import DeckError, apply_quilt_marker, card, clean_transition, quilt_marker, quilt_sidecar
from app.services.framing import frame_placement, paint_frame, suggested_depth_scale
from app.services.protocol import encode_frame, getm_command, parse_frame


def test_frame_round_trip():
    raw = encode_frame({"cmd": "PLAY", "rid": 3})
    assert raw.startswith(b"\x07")
    assert raw.endswith(b"\r")
    body = parse_frame(raw)
    assert body["cmd"] == "PLAY"
    assert body["rid"] == 3


def test_getm_rejects_a_query():
    try:
        getm_command("http://10.0.0.8/slot_001.png?x=1")
        raise AssertionError("query strings are kept in the device filename")
    except Exception as exc:
        assert "query" in str(exc)


def test_transitions():
    assert clean_transition("HardCut", 400) == ("HardCut", 0)
    assert clean_transition(None, None) == ("HardCut", 0)
    name, blend = clean_transition("Fade", 800)
    assert name == "Fade" and blend == 800
    try:
        clean_transition("Slide", 100)
        raise AssertionError("unknown transition")
    except DeckError:
        pass
    try:
        clean_transition("PageCurl", 0)
        raise AssertionError("page curl needs a blend")
    except DeckError:
        pass
    document = card("/LKG/slot_001.jpg", 5000, "LumaFade", 600)
    assert document["transition"] == "LumaFade"
    assert document["transition_duration_ms"] == 600


def test_resolution_presets_keep_an_11_by_6_quilt():
    from app.services.decks import preset_layout

    expected = {"4k": 4092, "3k": 3102, "2k": 2046, "1k": 1056}
    for name, canvas in expected.items():
        layout = preset_layout(name)
        assert layout["columns"] == 11
        assert layout["rows"] == 6
        assert layout["canvas_width"] == canvas
        assert layout["canvas_height"] == canvas
        assert layout["tile_width"] * 11 == canvas
        assert layout["tile_height"] * 6 == canvas
    assert preset_layout("go")["canvas_width"] == 4092


def test_device_filename_carries_the_weave_marker():
    marker = quilt_marker(11, 6, 0.5625)
    assert marker == "_qs11x6a0.56"
    assert apply_quilt_marker("slot_001", marker) == "slot_001_qs11x6a0.56"
    assert apply_quilt_marker("slot_001_qs11x6a0.56", marker) == "slot_001_qs11x6a0.56"
    assert apply_quilt_marker("slot_001_qs12x3a0.56", marker) == "slot_001_qs11x6a0.56"


def test_center_tile_is_the_middle_square():
    from app.services.decks import center_tile

    assert center_tile(4092, 4092, 11, 6) == (5 * 372, 2 * 682, 372, 682)
    assert center_tile(40, 20, 4, 2) == (10, 0, 10, 10)
    assert center_tile(1707, 2560, 11, 6) == (0, 0, 1707, 2560)


def test_missing_sidecar_guesses_the_standard_layout():
    from app.services.decks import guess_quilt_layout

    assert guess_quilt_layout("holiday.jpg", 800, 600) == (11, 6, 0.5625)
    assert guess_quilt_layout("slot_001_qs8x5a0.75.png", 100, 100) == (8, 5, 0.75)
    assert guess_quilt_layout("wide.png", 3840, 2160) == (12, 3, 0.5625)


def test_packed_quilt_starts_at_the_bottom_left():
    from app.services.quilt import pack_views

    red = np.full((1, 1, 3), (255, 0, 0), np.uint8)
    green = np.full((1, 1, 3), (0, 255, 0), np.uint8)
    blue = np.full((1, 1, 3), (0, 0, 255), np.uint8)
    white = np.full((1, 1, 3), (255, 255, 255), np.uint8)
    canvas = pack_views([red, green, blue, white], 2, 2, 1, 1, 2, 2)
    assert tuple(canvas[1, 0]) == (255, 0, 0)
    assert tuple(canvas[1, 1]) == (0, 255, 0)
    assert tuple(canvas[0, 0]) == (0, 0, 255)
    assert tuple(canvas[0, 1]) == (255, 255, 255)


def test_sidecar_view_count():
    side = quilt_sidecar(11, 6)
    assert side["quilt_settings"]["viewTotal"] == 66
    assert side["quilt_settings"]["aspect"] == 0.5625


def test_fit_keeps_the_photo_aspect():
    width = frame_placement(3000, 4000, "width", 0, 0, 1, 372, 682)
    assert width.dest_w == 1
    assert width.dest_h < 1
    assert abs(width.src_w - 3000) < 1
    assert abs(width.src_h - 4000) < 1
    assert abs((width.dest_w * 372) / (width.dest_h * 682) - (3000 / 4000)) < 0.02

    screen = frame_placement(3000, 4000, "cover", 0, 0, 1, 372, 682)
    assert screen.dest_w == 1 and screen.dest_h == 1
    assert abs(screen.src_h - 4000) < 1
    assert abs((screen.src_w / screen.src_h) - (372 / 682)) < 0.02

    narrow = frame_placement(1000, 4000, "cover", 0, 0, 1, 372, 682)
    assert narrow.dest_h == 1 and narrow.dest_w < 1
    assert abs(narrow.src_w - 1000) < 1 and abs(narrow.src_h - 4000) < 1

    wide = frame_placement(800, 400, "width", 0, 0, 1, 372, 682)
    tile = paint_frame(np.full((400, 800, 3), 255, np.uint8), wide, 372, 682)
    assert int(tile[0].max()) == 0
    assert int(tile[tile.shape[0] // 2].max()) == 255
    depth = paint_frame(np.ones((400, 800), np.float32), wide, 372, 682, fill=0)
    assert float(depth[0].max()) == 0
    assert float(depth[depth.shape[0] // 2].max()) == 1
    assert abs((wide.dest_w * 372) / (wide.dest_h * 682) - 2) < 0.02


def test_side_view_uses_pixels_outside_the_frame():
    from app.services.quilt import _oversample_sides, _side_margin, render_forward

    color = np.zeros((10, 40, 3), np.uint8)
    color[:] = (0, 128, 0)
    color[:, 2] = (255, 0, 0)
    depth = np.ones((10, 40), np.float32)
    placement = frame_placement(40, 10, "cover", 0, 0, 1, 20, 10)
    assert placement.dest_w == 1
    margin = _side_margin(0.0, 8.0)
    wide, wide_depth, origin = _oversample_sides(color, depth, placement, 20, 10, margin)
    assert origin > 0
    assert wide.shape[1] > 20
    center = wide[:, origin : origin + 20]
    assert int(center[:, 0, 0].max()) == 0
    shaped = wide_depth * 8.0
    left = render_forward(wide, shaped, 3)[0][:, origin : origin + 20]
    assert int(left[0, 0, 0]) == 255


def test_depth_scale_is_not_capped_at_one():
    disparity = np.linspace(0, 1, 100, dtype=np.float32).reshape(10, 10)
    scale = suggested_depth_scale(disparity, view_count=66)
    assert scale > 8
