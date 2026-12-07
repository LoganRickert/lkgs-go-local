import numpy as np

from app.services.grade import grade_rgb


def test_a_flat_grade_leaves_the_photo_alone():
    rgb = np.array([[[10, 20, 30], [255, 0, 0]]], dtype=np.uint8)
    assert np.array_equal(grade_rgb(rgb), rgb)


def test_saturation_zero_turns_red_into_gray():
    rgb = np.array([[[255, 0, 0]]], dtype=np.uint8)
    graded = grade_rgb(rgb, saturation=-1)
    assert graded[0, 0, 0] == graded[0, 0, 1] == graded[0, 0, 2]


def test_brightness_lifts_a_dark_pixel():
    rgb = np.array([[[0, 0, 0]]], dtype=np.uint8)
    graded = grade_rgb(rgb, brightness=0.5)
    assert graded[0, 0, 0] == 128
