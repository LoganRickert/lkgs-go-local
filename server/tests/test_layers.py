import io

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from app.main import create_app
from app.models import Layer
from app.services.layers import apply_layers, paint_layers_on_views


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


def test_vertical_alignment_moves_the_text_inside_the_box():
    color = np.zeros((100, 40, 3), dtype=np.uint8)
    depth = np.zeros((100, 40), dtype=np.float32)
    common = dict(
        kind="text",
        text="Hi",
        color="#ffffff",
        opacity=1,
        x=0,
        y=0,
        w=1,
        h=1,
        font_size=0.12,
        depth=1,
        enabled=True,
    )

    def rows(valign: str) -> tuple[int, int]:
        painted, _ = apply_layers(color, depth, [Layer(**common, valign=valign)])
        ink = np.where(painted.max(axis=(1, 2)) > 0)[0]
        return int(ink[0]), int(ink[-1])

    top = rows("top")
    middle = rows("middle")
    bottom = rows("bottom")
    assert middle[0] > top[0]
    assert bottom[0] > middle[0]
    assert bottom[1] > middle[1]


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


def test_a_layer_drops_where_the_photo_is_closer():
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
        sliced=False,
        enabled=True,
    )
    painted, painted_depth = apply_layers(color, depth, [box])
    assert tuple(painted[1, 1]) == (0, 0, 255)
    assert np.isclose(painted_depth[1, 1], 0.9)
    assert tuple(painted[8, 1]) == (255, 0, 0)
    assert np.isclose(painted_depth[8, 1], 0.5)
    front = Layer(
        kind="rect",
        color="#00ff00",
        opacity=1,
        x=0,
        y=0,
        w=1,
        h=1,
        depth=1,
        enabled=True,
    )
    covered, _ = apply_layers(color, depth, [front])
    assert tuple(covered[1, 1]) == (0, 255, 0)
    views = paint_layers_on_views([color], depth, [box], 0.5, 1.0)
    assert tuple(views[0][1, 1]) == (0, 0, 255)
    assert tuple(views[0][8, 1]) == (255, 0, 0)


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


def test_an_image_keeps_its_shape_until_fill_crops_it(tmp_path):
    wide = Image.new("RGBA", (40, 10), (255, 0, 0, 255))
    wide.save(tmp_path / "aaaaaaaaaaaaaaaa.png")
    color = np.zeros((40, 40, 3), dtype=np.uint8)
    depth = np.zeros((40, 40), dtype=np.float32)
    common = dict(kind="image", asset="aaaaaaaaaaaaaaaa.png", opacity=1, x=0, y=0, w=1, h=1, depth=1, enabled=True)
    fitted, _ = apply_layers(color, depth, [Layer(**common, fit="contain")], tmp_path)
    assert tuple(fitted[20, 20]) == (255, 0, 0)
    assert tuple(fitted[2, 20]) == (0, 0, 0)
    filled, _ = apply_layers(color, depth, [Layer(**common, fit="cover")], tmp_path)
    assert tuple(filled[2, 20]) == (255, 0, 0)


def test_a_transparent_image_leaves_the_photo_showing(tmp_path):
    image = Image.new("RGBA", (20, 20), (0, 0, 0, 0))
    for x in range(10, 20):
        for y in range(20):
            image.putpixel((x, y), (255, 0, 0, 255))
    image.save(tmp_path / "cccccccccccccccc.png")
    color = np.full((20, 20, 3), (0, 0, 255), dtype=np.uint8)
    depth = np.zeros((20, 20), dtype=np.float32)
    layer = Layer(kind="image", asset="cccccccccccccccc.png", fit="contain", opacity=1, x=0, y=0, w=1, h=1, depth=1, enabled=True)
    painted, _ = apply_layers(color, depth, [layer], tmp_path)
    assert tuple(painted[10, 2]) == (0, 0, 255)
    assert tuple(painted[10, 16]) == (255, 0, 0)


def test_a_missing_image_is_not_drawn(tmp_path):
    color = np.zeros((8, 8, 3), dtype=np.uint8)
    depth = np.zeros((8, 8), dtype=np.float32)
    layer = Layer(kind="image", asset="bbbbbbbbbbbbbbbb.png", fit="contain", opacity=1, x=0, y=0, w=1, h=1, depth=1, enabled=True)
    painted, _ = apply_layers(color, depth, [layer], tmp_path)
    assert int(painted.max()) == 0


def test_upload_serves_and_saves_an_image_layer():
    app = create_app()
    client = TestClient(app)
    portrait = Image.new("RGB", (80, 120), (20, 40, 80))
    portrait_bytes = io.BytesIO()
    portrait.save(portrait_bytes, format="PNG")
    created = client.post("/api/photos", files=[("files", ("portrait.png", portrait_bytes.getvalue(), "image/png"))])
    assert created.status_code == 200, created.text
    photo_id = created.json()[0]["id"]
    mark = io.BytesIO()
    Image.new("RGB", (30, 10), (0, 255, 0)).save(mark, format="JPEG")
    uploaded = client.post(
        f"/api/photos/{photo_id}/layer-images",
        files={"file": ("mark.jpg", mark.getvalue(), "image/jpeg")},
    )
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    assert body["width"] == 30
    assert body["height"] == 10
    saved = client.patch(
        f"/api/photos/{photo_id}",
        json={"layers": [{"kind": "image", "asset": body["asset"], "fit": "cover", "x": 0.1, "y": 0.2, "w": 0.5, "h": 0.4}]},
    )
    assert saved.status_code == 200, saved.text
    layer = saved.json()["layers"][0]
    assert layer["kind"] == "image"
    assert layer["fit"] == "cover"
    assert layer["image_url"].endswith(body["asset"])
    fetched = client.get(layer["image_url"])
    assert fetched.status_code == 200
    assert fetched.headers["content-type"].startswith("image/jpeg")
    rejected = client.post(
        f"/api/photos/{photo_id}/layer-images",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert rejected.status_code == 400


def test_a_text_layer_saves_its_thickness():
    app = create_app()
    client = TestClient(app)
    portrait = io.BytesIO()
    Image.new("RGB", (40, 60), (1, 2, 3)).save(portrait, format="PNG")
    created = client.post("/api/photos", files=[("files", ("portrait.png", portrait.getvalue(), "image/png"))])
    assert created.status_code == 200, created.text
    photo_id = created.json()[0]["id"]
    saved = client.patch(
        f"/api/photos/{photo_id}",
        json={"layers": [{"kind": "text", "text": "Hi", "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.2, "thickness": 0.1}]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["layers"][0]["thickness"] == 0.1
    kept = client.get(f"/api/photos/{photo_id}")
    assert kept.json()["layers"][0]["thickness"] == 0.1


def test_a_thick_label_stays_solid_and_shows_a_side():
    base = np.full((80, 100, 3), 20, dtype=np.uint8)
    depth = np.zeros((80, 100), dtype=np.float32)
    text = Layer(
        kind="text",
        text="H",
        color="#ffffff",
        opacity=1,
        x=0.2,
        y=0.15,
        w=0.6,
        h=0.5,
        font_size=0.35,
        align="center",
        depth=1,
        thickness=0.4,
        enabled=True,
    )
    flat, _ = apply_layers(base, depth, [text])
    views = paint_layers_on_views(
        [base.copy(), base.copy(), base.copy()],
        depth,
        [text],
        focus=0.5,
        depth_scale=40,
        ease=0,
    )
    assert np.array_equal(views[1], flat)
    assert _ink_width(views[1]) > 0
    assert _ink_width(views[2]) > _ink_width(views[1])
    assert _ink_width(views[0]) > _ink_width(views[1])


def test_an_image_stays_flat_when_a_box_shows_its_side(tmp_path):
    image = Image.new("RGBA", (20, 20), (0, 255, 0, 255))
    image.save(tmp_path / "dddddddddddddddd.png")
    base = np.full((40, 80, 3), 10, dtype=np.uint8)
    depth = np.zeros((40, 80), dtype=np.float32)
    box = Layer(
        kind="rect",
        color="#ffffff",
        opacity=1,
        x=0.3,
        y=0.05,
        w=0.25,
        h=0.35,
        depth=1,
        thickness=0.5,
        enabled=True,
    )
    picture = Layer(
        kind="image",
        asset="dddddddddddddddd.png",
        fit="contain",
        opacity=1,
        x=0.35,
        y=0.6,
        w=0.2,
        h=0.3,
        depth=0.2,
        thickness=0.8,
        enabled=True,
    )
    views = paint_layers_on_views(
        [base.copy(), base.copy(), base.copy()],
        depth,
        [picture, box],
        focus=0.5,
        depth_scale=30,
        ease=0,
        image_dir=tmp_path,
    )
    assert _ink_width(views[1], row=slice(0, 18)) > 0
    assert _ink_width(views[2], row=slice(0, 18)) > _ink_width(views[1], row=slice(0, 18))
    center_image = _ink_width(views[1], row=slice(22, 40))
    assert center_image > 0
    assert _ink_width(views[2], row=slice(22, 40)) == center_image


def _ink_width(image: np.ndarray, row: slice | None = None) -> int:
    sample = image if row is None else image[row]
    cols = np.where(sample.max(axis=2) > 80)[1]
    if cols.size == 0:
        return 0
    return int(cols.max() - cols.min())
