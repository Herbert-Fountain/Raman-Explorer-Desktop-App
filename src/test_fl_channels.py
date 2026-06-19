import os, sys
import numpy as np
import tifffile
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fl_channels as fl


def test_load_fl_stack_multichannel(tmp_path):
    arr = np.arange(3 * 8 * 8, dtype=np.uint16).reshape(3, 8, 8)
    p = tmp_path / "fl.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (3, 8, 8)
    assert np.array_equal(out, arr)


def test_load_fl_stack_single_plane(tmp_path):
    arr = np.ones((8, 8), dtype=np.uint16)
    p = tmp_path / "one.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (8, 8)


def test_as_channel_stack_channels_first():
    arr = np.zeros((3, 10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_channels_last():
    arr = np.zeros((10, 12, 3))          # channels-last
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_2d():
    arr = np.zeros((10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (1, 10, 12)


def test_validate_fl_dims_ok():
    fl.validate_fl_dims(np.zeros((3, 10, 12)), (10, 12))   # no raise


def test_validate_fl_dims_mismatch():
    with pytest.raises(ValueError) as e:
        fl.validate_fl_dims(np.zeros((3, 15, 15)), (20, 20))
    assert "same field of view" in str(e.value)


def test_rotate_stack_90_swaps_hw():
    arr = np.zeros((2, 10, 12))
    out = fl.rotate_stack(arr, 1)
    assert out.shape == (2, 12, 10)      # 90 deg swaps H/W, channels preserved


def test_rotate_stack_360_identity():
    arr = np.arange(2 * 4 * 5).reshape(2, 4, 5)
    assert np.array_equal(fl.rotate_stack(arr, 4), arr)


def test_rotate_stack_per_plane_correct():
    plane = np.array([[1, 2], [3, 4]])
    arr = np.stack([plane, plane * 10])           # (2, 2, 2)
    out = fl.rotate_stack(arr, 1)                  # CCW 90
    assert np.array_equal(out[0], np.rot90(plane, 1))


def test_cell_mean_intensity_uniform():
    img = np.full((20, 20), 50.0)
    outline = [[5, 5], [12, 5], [12, 12], [5, 12]]
    assert fl.cell_mean_intensity(outline, img) == 50.0


def test_cell_mean_intensity_picks_inside_pixels():
    img = np.zeros((20, 20), dtype=float)
    img[6:10, 6:10] = 100.0                      # a 4x4 block of 100
    outline = [[5.5, 5.5], [9.5, 5.5], [9.5, 9.5], [5.5, 9.5]]  # encloses 6..9
    m = fl.cell_mean_intensity(outline, img)
    assert m == 100.0


def test_compute_cell_readouts_maps_by_id():
    img = np.full((20, 20), 7.0)
    cells = [
        {"id": 1, "outline": [[2, 2], [6, 2], [6, 6], [2, 6]]},
        {"id": 2, "outline": [[10, 10], [14, 10], [14, 14], [10, 14]]},
        {"id": 3},                                # no outline -> skipped
    ]
    out = fl.compute_cell_readouts(cells, img)
    assert out == {1: 7.0, 2: 7.0}
