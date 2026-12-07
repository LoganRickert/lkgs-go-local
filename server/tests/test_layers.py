import numpy as np

from app.models import Layer
from app.services.layers import apply_layers


def test_text_wraps_and_a_rounded_box_keeps_its_corners_clear():
    color = np.zeros((80, 60, 3), dtype=np.uint8)
    depth = np.zeros((80, 60), dtype=np.float32)
    text = Layer(
        kind="text",
        text="One\nTwo",
        color="#ffffff",
        opacity=1,
        x=0.05,
        y=0.05,
        w=0.9,
        h=0.7,
        font_size=0.2,
        bold=True,
        align="center",
        depth=1,
        enabled=True,
    )
    box = Layer(
        kind="rect",
        color="#ff0000",
        opacity=1,
        x=0.1,
        y=0.55,
        w=0.8,
        h=0.35,
        radius=0.5,
        depth=1,
        enabled=True,
    )
    painted, painted_depth = apply_layers(color, depth, [text, box])
    assert painted_depth.max() == 1
    assert painted[8:20, :, :].max() > 0
    assert painted[28:40, :, :].max() > 0
    assert tuple(painted[58, 30]) == (255, 0, 0)
    assert tuple(painted[45, 7]) == (0, 0, 0)


def test_a_higher_depth_stays_in_front_of_an_earlier_layer():
    color = np.zeros((20, 20, 3), dtype=np.uint8)
    depth = np.zeros((20, 20), dtype=np.float32)
    near = Layer(kind="rect", color="#00ff00", opacity=1, x=0.25, y=0.25, w=0.5, h=0.5, depth=0.7, enabled=True)
    far = Layer(kind="rect", color="#ff0000", opacity=1, x=0, y=0, w=1, h=1, depth=0.4, enabled=True)
    for order in ([near, far], [far, near]):
        painted, painted_depth = apply_layers(color, depth, order)
        assert tuple(painted[10, 10]) == (0, 255, 0)
        assert painted_depth[10, 10] == np.float32(0.7)
        assert tuple(painted[1, 1]) == (255, 0, 0)
        assert np.isclose(painted_depth[1, 1], 0.4)


def test_a_sliced_layer_drops_where_the_photo_is_closer():
    color = np.zeros((10, 10, 3), dtype=np.uint8)
    color[:, :] = (0, 0, 255)
    depth = np.full((10, 10), 0.2, np.float32)
    depth[:5, :] = 0.9
    box = Layer(
        kind="rect",
        color="#ff0000",
        opacity=1,
        x=0,
        y=0,
        w=1,
        h=1,
        depth=0.5,
        sliced=True,
        enabled=True,
    )
    painted, painted_depth = apply_layers(color, depth, [box])
    assert tuple(painted[1, 1]) == (0, 0, 255)
    assert np.isclose(painted_depth[1, 1], 0.9)
    assert tuple(painted[8, 1]) == (255, 0, 0)
    assert np.isclose(painted_depth[8, 1], 0.5)


def test_rotation_turns_the_box_around_its_center():
    color = np.zeros((40, 40, 3), dtype=np.uint8)
    depth = np.zeros((40, 40), dtype=np.float32)
    box = Layer(
        kind="rect",
        color="#ff0000",
        opacity=1,
        x=0.25,
        y=0.4,
        w=0.5,
        h=0.2,
        depth=1,
        rotation=90,
        enabled=True,
    )
    painted, _ = apply_layers(color, depth, [box])
    assert tuple(painted[20, 20]) == (255, 0, 0)
    assert tuple(painted[10, 20]) == (255, 0, 0)
    assert tuple(painted[29, 20]) == (255, 0, 0)
    assert tuple(painted[20, 29]) == (0, 0, 0)
