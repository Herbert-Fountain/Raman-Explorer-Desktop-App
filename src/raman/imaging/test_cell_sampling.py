import os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging import cell_sampling as cs


def _disk(R, cx=None, cy=None, size=None):
    size = size or (2 * R + 20)
    cx = cx if cx is not None else size // 2
    cy = cy if cy is not None else size // 2
    yy, xx = np.ogrid[:size, :size]
    return ((yy - cy) ** 2 + (xx - cx) ** 2) <= R * R


def _ellipse(a, b, size=240, angle=0.0):
    """Filled ellipse, semi-axes a (major, along x) and b (minor), rotated."""
    yy, xx = np.mgrid[:size, :size]
    x = xx - size / 2
    y = yy - size / 2
    ca, sa = np.cos(angle), np.sin(angle)
    xr = ca * x + sa * y
    yr = -sa * x + ca * y
    return (xr / a) ** 2 + (yr / b) ** 2 <= 1.0


def _all_inside(pts, mask):
    for p in pts:
        r, c = int(round(p[0])), int(round(p[1]))
        assert 0 <= r < mask.shape[0] and 0 <= c < mask.shape[1]
        assert mask[r, c], f"point {p} outside mask"


def test_center_is_interior_most():
    m = _disk(40)
    pts, info = cs.sample_cell_points(m, n=5)
    # centre should be ~the disk centre (distance-transform peak)
    assert np.hypot(pts[0][0] - m.shape[0] / 2, pts[0][1] - m.shape[1] / 2) < 3
    _all_inside(pts, m)


def test_compact_uses_radial_and_returns_n():
    m = _disk(45)
    pts, info = cs.sample_cell_points(m, n=5)
    assert info["mode"] == "radial"
    assert info["placed"] == 5 and len(pts) == 5
    _all_inside(pts, m)
    # the 4 spokes should be spread out, not clustered on the centre
    d = [np.hypot(p[0] - pts[0][0], p[1] - pts[0][1]) for p in pts[1:]]
    assert min(d) > 10          # pushed toward the edge


def test_elongated_uses_axial_and_spans_long_axis():
    m = _ellipse(a=100, b=16)      # long, thin -> spindly
    pts, info = cs.sample_cell_points(m, n=5)
    assert info["mode"] == "axial"
    assert (info["elongation"] or 0) > 2
    _all_inside(pts, m)
    # points should span most of the long (x/col) axis, not the short one
    cols = [p[1] for p in pts]
    rows = [p[0] for p in pts]
    assert (max(cols) - min(cols)) > 100      # spread along the length
    assert (max(rows) - min(rows)) < 40       # not much across the width


def test_curved_axial_stays_inside():
    # an "L"/bent bar: a straight major-axis transect would leave the mask,
    # the medial-axis (skeleton) route must stay inside.
    m = np.zeros((240, 240), bool)
    m[40:60, 40:200] = True        # horizontal arm
    m[40:200, 180:200] = True      # vertical arm
    pts, info = cs.sample_cell_points(m, n=6)
    _all_inside(pts, m)
    assert info["placed"] >= 4


def test_small_cell_returns_fewer_and_flags():
    m = _disk(4)                   # tiny — can't fit 5 well-spaced points
    pts, info = cs.sample_cell_points(m, n=5, min_spacing_px=6)
    assert info["placed"] < 5
    assert info["placed"] >= 1     # at least the centre
    _all_inside(pts, m)


def test_n_one_returns_center_only():
    m = _disk(30)
    pts, info = cs.sample_cell_points(m, n=1)
    assert len(pts) == 1 and info["mode"] == "center"


def test_min_spacing_enforced():
    m = _disk(45)
    pts, info = cs.sample_cell_points(m, n=5, min_spacing_px=25)
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            assert np.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1]) >= 25 - 1e-6


def test_empty_mask():
    pts, info = cs.sample_cell_points(np.zeros((20, 20), bool), n=5)
    assert pts == [] and info["mode"] == "empty"


def _in_poly(pt, poly):
    from matplotlib.path import Path
    return Path([(x, y) for x, y in poly]).contains_point((pt[0], pt[1]))


def test_points_for_outline_expands_and_stays_inside():
    # a square cell, outline in (x, y); points must land inside it, centre first
    poly = [(100, 100), (180, 100), (180, 180), (100, 180)]
    centroid = (140, 140)
    pts = cs.points_for_outline(poly, centroid, n=5)
    assert len(pts) == 5
    assert np.hypot(pts[0][0] - 140, pts[0][1] - 140) < 12   # p0 near centre
    for p in pts:
        assert _in_poly(p, poly), f"{p} outside outline"


def test_points_for_outline_elongated_spans_length():
    # long, thin cell along x — points should spread along x, not y
    poly = [(50, 195), (350, 195), (350, 215), (50, 215)]
    pts = cs.points_for_outline(poly, (200, 205), n=6)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    assert (max(xs) - min(xs)) > 150
    assert (max(ys) - min(ys)) < 25
    for p in pts:
        assert _in_poly(p, poly)


def test_points_for_outline_n1_is_centroid():
    poly = [(0, 0), (40, 0), (40, 40), (0, 40)]
    assert cs.points_for_outline(poly, (20, 20), n=1) == [(20.0, 20.0)]


def test_points_for_outline_missing_or_degenerate_outline():
    assert cs.points_for_outline(None, (5, 7), n=5) == [(5.0, 7.0)]
    assert cs.points_for_outline([(1, 1), (2, 2)], (5, 7), n=5) == [(5.0, 7.0)]


def test_edge_margin_keeps_points_off_boundary():
    m = _disk(50)
    pts, info = cs.sample_cell_points(m, n=5, edge_margin_px=5)
    from scipy import ndimage as ndi
    dt = ndi.distance_transform_edt(m)
    for p in pts:
        r, c = int(round(p[0])), int(round(p[1]))
        assert dt[r, c] >= 4        # at least ~edge_margin from the boundary


# ---- D2a: the sampling-fallback broad-except blocks now LOG (and one is narrowed) --------------------
import logging as _logging   # noqa: E402
import pytest as _pytest     # noqa: E402


@_pytest.fixture
def raman_logs():
    """`app_logging` sets propagate=False on the `raman` logger, so pytest's caplog never sees these
    records — attach a collector to the real logger (mirrors test_results_snapshot.raman_logs)."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    h = _Collect(level=_logging.DEBUG)
    lg.addHandler(h)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(h)
        lg.setLevel(prev)


def test_bad_outline_falls_back_to_centroid_and_logs(raman_logs):
    """A non-parseable outline hits the NARROWED (ValueError, TypeError) block -> centroid + a warning.
    Also mutation-proves the narrowing: an odd-length list makes reshape(-1, 2) raise ValueError, and the
    call returning [centroid] (not propagating) proves the narrowed except catches it."""
    out = cs.points_for_outline(outline=[0.0, 1.0, 2.0], centroid=(5.0, 6.0), n=4)   # len 3 -> reshape ValueError
    assert out == [(5.0, 6.0)]
    assert any("not a parseable" in m for m in raman_logs)


def test_sampler_failure_falls_back_to_centroid_and_logs(raman_logs, monkeypatch):
    """If the sample_cell_points pipeline raises (broad block kept broad), fall back to the centroid + log."""
    def _boom(*a, **k):
        raise RuntimeError("sampler exploded")
    monkeypatch.setattr(cs, "sample_cell_points", _boom)
    tri = [[0, 0], [10, 0], [5, 10], [0, 0]]   # a valid triangle outline (>= 3 vertices)
    out = cs.points_for_outline(outline=tri, centroid=(5.0, 3.0), n=5)
    assert out == [(5.0, 3.0)]
    assert any("sampling from the outline failed" in m for m in raman_logs)


def test_axial_skeleton_failure_still_samples_and_logs(raman_logs, monkeypatch):
    """If skeletonize is unavailable/raises, axial sampling falls back to the straight transect + logs; the
    cell is still sampled (behaviour unchanged, only now logged)."""
    import skimage.morphology as _skm

    def _no_skel(*a, **k):
        raise RuntimeError("skeletonize unavailable")
    monkeypatch.setattr(_skm, "skeletonize", _no_skel)
    m = np.zeros((10, 40), bool)
    m[3:7, 2:38] = True             # a long thin bar -> elongated -> routes through _axial_points
    pts, info = cs.sample_cell_points(m, n=5)
    assert pts                      # still returns points via the straight principal-axis transect
    assert any("skeleton-based axial sampling unavailable" in msg for msg in raman_logs)
