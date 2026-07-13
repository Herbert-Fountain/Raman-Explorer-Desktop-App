import numpy as np

from raman.imaging.nucleus_edit import rasterize_polygon, component_at


def test_rasterize_polygon_square():
    m = rasterize_polygon([(2, 2), (8, 2), (8, 8), (2, 8)], (12, 12))
    assert m.dtype == bool and m.shape == (12, 12)
    assert m[5, 5]                       # inside
    assert not m[0, 0]                   # outside
    assert m.sum() > 20                  # a filled block


def test_rasterize_polygon_degenerate():
    assert rasterize_polygon([(1, 1), (2, 2)], (10, 10)).sum() == 0   # < 3 verts
    # polygon entirely off-image -> empty, no crash
    assert rasterize_polygon([(-5, -5), (-3, -5), (-4, -3)], (10, 10)).sum() == 0


def test_component_at_picks_one_blob():
    m = np.zeros((20, 20), dtype=bool)
    m[2:6, 2:6] = True        # blob A
    m[12:16, 12:16] = True    # blob B
    a = component_at(m, 3, 3)          # (x=3, y=3) in blob A
    assert a[3, 3] and a.sum() == 16
    assert not a[13, 13]               # blob B excluded
    assert component_at(m, 0, 0).sum() == 0        # background -> empty
    assert component_at(m, 99, 99).sum() == 0      # out of bounds -> empty
