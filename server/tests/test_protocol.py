import numpy as np

from app.services.decks import DeckError, apply_quilt_marker, card, clean_transition, quilt_marker, quilt_sidecar
from app.services.framing import frame_placement, paint_frame, suggested_depth_scale
from app.services.quilt import disparity_reach, shape_disparity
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


def test_a_short_photo_slides_before_it_fills_the_tile():
    high = frame_placement(800, 400, "width", 0, -1, 1, 372, 682)
    mid = frame_placement(800, 400, "width", 0, 0, 1, 372, 682)
    low = frame_placement(800, 400, "width", 0, 1, 1, 372, 682)
    assert abs(high.dest_y) < 1e-6
    assert abs(mid.dest_y - (1 - mid.dest_h) / 2) < 1e-6
    assert low.dest_y > mid.dest_y
    assert abs(low.dest_y + low.dest_h - 1) < 1e-6
    factor = (800 / 400) / (372 / 682)
    filled = frame_placement(800, 400, "width", 0, 1, factor * 1.2, 372, 682)
    assert filled.dest_h == 1
    assert abs(filled.dest_y) < 1e-6
    assert filled.src_y > 1


def test_zoom_grows_across_the_tile():
    wide = frame_placement(800, 400, "width", 0, 0, 1, 372, 682)
    factor = (800 / 400) / (372 / 682)
    mid = frame_placement(800, 400, "width", 0, 0, 2, 372, 682)
    assert mid.dest_w == 1
    assert wide.dest_h < mid.dest_h < 1
    screen = frame_placement(800, 400, "width", 0, 0, factor, 372, 682)
    cover = frame_placement(800, 400, "cover", 0, 0, 1, 372, 682)
    assert abs(screen.dest_h - 1) < 1e-6
    assert abs(screen.src_w - cover.src_w) < 1e-3
    assert abs(screen.src_h - cover.src_h) < 1e-3
    assert abs((screen.src_w / screen.src_h) - (372 / 682)) < 0.02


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


def test_a_vr180_eye_is_shown_as_a_flat_view():
    from app.services.projection import reproject, vr180_square

    assert vr180_square(180, 180)
    assert not vr180_square(180, 320)
    image = np.zeros((180, 180, 3), np.uint8)
    image[90, 90] = (255, 0, 0)
    image[0, 90] = (0, 0, 255)
    image[90, 120:150] = (0, 255, 0)
    flat = reproject(image, 0.0, 0.0, np.deg2rad(90), 100, 100)
    assert flat[50, 50, 0] > 200
    assert flat[0, 50, 2] < 20
    assert flat[50, -1, 1] > 200
    assert flat[50, 0, 1] < 20


def test_a_positive_roll_turns_the_horizon_clockwise():
    from app.services.projection import clamped_roll, reproject

    assert clamped_roll(90) == 45
    assert clamped_roll(-90) == -45
    image = np.zeros((180, 180, 3), np.uint8)
    image[90, :] = (255, 255, 255)
    level = reproject(image, 0.0, 0.0, np.deg2rad(90), 80, 80, 0)
    rolled = reproject(image, 0.0, 0.0, np.deg2rad(90), 80, 80, 20)
    assert abs(int(np.argmax(level[:, 15, 0])) - int(np.argmax(level[:, 64, 0]))) <= 1
    assert int(np.argmax(rolled[:, 64, 0])) > int(np.argmax(rolled[:, 15, 0]))


def test_a_flat_view_is_stored_on_the_equirect_and_the_pole_stays_far():
    from app.services.projection import reproject
    from app.services.stereo import _place_view_depth

    view = np.linspace(0, 1, 40, dtype=np.float32)
    view = np.broadcast_to(view, (50, 40)).copy()
    placed = _place_view_depth(view, (180, 180), 0.0, 0.0, np.deg2rad(90), 0.0)
    assert placed[0, 90] < 0.05
    flat = reproject(placed, 0.0, 0.0, np.deg2rad(90), 40, 50, 0.0)
    assert flat[25, 4] < flat[25, 35]


def test_a_square_vr180_eye_is_separate_from_a_fisheye():
    from app.services.stereo import vr180_eye

    square = np.full((80, 80, 3), 40, np.uint8)
    assert vr180_eye(square)
    wide = np.full((40, 90, 3), 40, np.uint8)
    assert not vr180_eye(wide)
    fisheye = np.zeros((80, 80, 3), np.uint8)
    fisheye[18:62, 18:62] = 40
    assert not vr180_eye(fisheye)


def test_a_fisheye_matte_stays_out_of_the_height_map():
    from app.services.stereo import _normalize_picture, picture_mask

    image = np.zeros((160, 160, 3), np.uint8)
    image[40:120, 40:120] = (40, 80, 120)
    mask = picture_mask(image)
    assert not mask[0, 0]
    assert mask[80, 80]
    plain = np.full((40, 40, 3), 30, np.uint8)
    assert picture_mask(plain).all()
    disparity = np.zeros((160, 160), np.float32)
    disparity[40:120, 40:120] = np.linspace(0, 10, 80, dtype=np.float32)[None, :]
    disparity[0, :] = 500
    scaled = _normalize_picture(disparity, mask)
    assert scaled[0, 0] == 0
    assert scaled[80, 90] > 0.5
    assert scaled[80, 55] < 0.3


def test_a_side_by_side_pair_frames_one_square_eye():
    from app.services.stereo import crop_eye, eye_box

    image = np.zeros((480, 960, 3), np.uint8)
    image[:, 480:] = 255
    left = crop_eye(image, "lr", "lr")
    right = crop_eye(image, "lr", "rl")
    assert left.shape == (480, 480, 3)
    assert int(left.max()) == 0
    assert int(right.min()) == 255
    assert eye_box(480, 480, "lr", "lr") is None
    placed = frame_placement(left.shape[1], left.shape[0], "width", 0, 0, 1, 372, 682)
    assert abs(placed.dest_w * 372 - placed.dest_h * 682) < 2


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


def test_a_depth_drop_can_stay_black_or_take_the_background():
    from app.services.quilt import render_forward

    color = np.zeros((4, 20, 3), np.uint8)
    color[:, :10] = (180, 20, 20)
    color[:, 10:] = (20, 160, 40)
    disparity = np.zeros((4, 20), np.float32)
    disparity[:, :10] = 6
    continuous = render_forward(color, disparity, 3)[-1]
    black = render_forward(color, disparity, 3, "black", 5)[-1]
    background = render_forward(color, disparity, 3, "background", 5)[-1]
    assert int(continuous[0, 6].sum()) != 0
    assert int(black[0, 6].sum()) == 0
    assert tuple(int(channel) for channel in background[0, 6]) == (20, 160, 40)
    assert tuple(int(channel) for channel in background[0, 2]) == (180, 20, 20)


def test_depth_scale_is_not_capped_at_one():
    disparity = np.linspace(0, 1, 100, dtype=np.float32).reshape(10, 10)
    scale = suggested_depth_scale(disparity, view_count=66)
    assert scale > 8


def test_depth_ease_keeps_the_slope_at_the_focus_and_caps_both_ends():
    depth = np.array([0.0, 0.48, 0.5, 0.52, 1.0], np.float32)
    linear = shape_disparity(depth, 0.5, 200, 0)
    assert abs(float(linear[2])) < 1e-4
    assert abs(float(linear[3]) - 4) < 1e-3
    assert abs(float(linear[4]) - 100) < 1e-3
    eased = shape_disparity(depth, 0.5, 200, 1)
    assert abs(float(eased[3]) - 4) < 0.2
    assert float(eased[4]) < 30
    assert float(eased[0]) > -30
    assert float(eased[4]) > float(eased[3])
    assert disparity_reach(0.5, 200, 0) == 100
    assert disparity_reach(0.5, 200, 1) < 30
