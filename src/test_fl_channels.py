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
