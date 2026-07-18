"""Tests for grid_sampling — the dense, mask-clipped lattice generator used by the
Optimal Sensor Placement experiment. Contrast with cell_sampling.points_for_outline,
which is a *sparse* radial/medial sampler with min-spacing pruning; a grid must keep
EVERY lattice point inside the eroded mask (no thinning, no silent truncation).

Frame contract mirrors points_for_outline exactly: outline is a sequence of (x, y),
centroid is (x, y), and the returned points are (x, y) in the outline's own pixel
frame. Pure geometry: no Qt, no I/O.

Insideness is checked with explicit geometry (axis bounds for a square, radius for a
disk) rather than matplotlib Path.contains_point, which excludes the polygon boundary
and would spuriously reject the legitimate margin-0 points that sit on the mask edge.
"""
import os, sys
import math
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging import grid_sampling as gs


# ---- outline helpers (x, y polygons) ---------------------------------------

def _square(x0, y0, side):
    return [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side)]


def _disk_outline(cx, cy, R, k=96):
    t = np.linspace(0.0, 2.0 * np.pi, k, endpoint=False)
    return [(float(cx + R * np.cos(a)), float(cy + R * np.sin(a))) for a in t]


def _min_pairwise(pts):
    arr = np.asarray(pts, dtype=float)
    best = math.inf
    for i in range(len(arr)):
        d = np.hypot(arr[i + 1:, 0] - arr[i, 0], arr[i + 1:, 1] - arr[i, 1])
        if d.size:
            best = min(best, float(d.min()))
    return best


# ---- core behaviour --------------------------------------------------------

def test_module_has_algo_version():
    assert isinstance(gs.GRID_ALGO_VERSION, int) and gs.GRID_ALGO_VERSION >= 1


def test_square_grid_all_inside_and_independent():
    poly = _square(100, 100, 80)     # 80x80 px cell
    pts = gs.grid_points_for_cell(poly, (140, 140), spacing_px=10.0,
                                  edge_margin_px=0.0, hexagonal=True)
    assert len(pts) > 20             # a dense grid, not a handful of spokes
    for x, y in pts:
        assert 100.0 <= x <= 180.0 and 100.0 <= y <= 180.0, f"({x},{y}) outside square"
    # a grid's whole point is independence: no two points closer than ~pitch
    assert _min_pairwise(pts) >= 10.0 * 0.9


def test_count_scales_inverse_square_of_spacing():
    poly = _disk_outline(150, 150, 60)
    coarse = gs.grid_points_for_cell(poly, (150, 150), spacing_px=12.0, edge_margin_px=0.0)
    fine = gs.grid_points_for_cell(poly, (150, 150), spacing_px=6.0, edge_margin_px=0.0)
    # halving the pitch should ~quadruple the count (area / pitch^2). Allow slack.
    ratio = len(fine) / max(1, len(coarse))
    assert 3.0 <= ratio <= 5.2, f"count ratio {ratio} (coarse={len(coarse)}, fine={len(fine)})"


def test_edge_margin_erodes_the_interior():
    cx, cy, R = 150.0, 150.0, 60.0
    poly = _disk_outline(cx, cy, R)
    margin = 8.0
    pts = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=6.0, edge_margin_px=margin)
    assert pts
    for x, y in pts:
        r = math.hypot(x - cx, y - cy)
        # on a disk, distance-to-boundary ~= R - r; kept points must be >= margin inside
        assert r <= R - margin + 1.6, f"point at r={r:.1f} too close to edge (R={R}, margin={margin})"


def test_margin_reduces_count_versus_no_margin():
    poly = _disk_outline(150, 150, 60)
    none = gs.grid_points_for_cell(poly, (150, 150), spacing_px=6.0, edge_margin_px=0.0)
    eroded = gs.grid_points_for_cell(poly, (150, 150), spacing_px=6.0, edge_margin_px=10.0)
    assert len(eroded) < len(none)


def test_degenerate_returns_empty_never_raises():
    assert gs.grid_points_for_cell(None, (5, 7), spacing_px=5.0) == []
    assert gs.grid_points_for_cell([(1, 1), (2, 2)], (5, 7), spacing_px=5.0) == []   # < 3 vertices
    assert gs.grid_points_for_cell([(0, 0), (10, 0), (20, 0)], (10, 0), spacing_px=5.0) == []  # zero-area (collinear)


def test_deterministic_across_calls():
    poly = _disk_outline(150, 150, 55)
    a = gs.grid_points_for_cell(poly, (150, 150), spacing_px=7.0, edge_margin_px=3.0)
    b = gs.grid_points_for_cell(poly, (150, 150), spacing_px=7.0, edge_margin_px=3.0)
    assert a == b and len(a) > 0


def test_hex_and_square_differ_but_both_cover():
    cx, cy, R = 150.0, 150.0, 60.0
    poly = _disk_outline(cx, cy, R)
    hexp = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=9.0, hexagonal=True)
    sqp = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=9.0, hexagonal=False)
    assert hexp != sqp                       # genuinely different lattices
    # both roughly cover the same area at the same pitch (counts within ~25%)
    assert abs(len(hexp) - len(sqp)) <= 0.25 * max(len(hexp), len(sqp))
    for x, y in hexp + sqp:
        assert math.hypot(x - cx, y - cy) <= R + 1.0


def test_seeded_jitter_perturbs_but_stays_inside_and_is_deterministic():
    cx, cy, R = 150.0, 150.0, 60.0
    poly = _disk_outline(cx, cy, R)
    pure = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=8.0, edge_margin_px=4.0,
                                   jitter_frac=0.0)
    jit1 = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=8.0, edge_margin_px=4.0,
                                   jitter_frac=0.25, jitter_seed=7)
    jit2 = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=8.0, edge_margin_px=4.0,
                                   jitter_frac=0.25, jitter_seed=7)
    assert jit1 == jit2                      # deterministic given the seed
    assert jit1 != pure                      # jitter actually moved points
    for x, y in jit1:
        assert math.hypot(x - cx, y - cy) <= R + 1.0


def test_jitter_seed_changes_layout():
    poly = _disk_outline(150, 150, 60)
    a = gs.grid_points_for_cell(poly, (150, 150), spacing_px=8.0, jitter_frac=0.25, jitter_seed=1)
    b = gs.grid_points_for_cell(poly, (150, 150), spacing_px=8.0, jitter_frac=0.25, jitter_seed=2)
    assert a != b


def test_invalid_spacing_raises():
    import pytest
    poly = _square(0, 0, 40)
    with pytest.raises(ValueError):
        gs.grid_points_for_cell(poly, (20, 20), spacing_px=0.0)
    with pytest.raises(ValueError):
        gs.grid_points_for_cell(poly, (20, 20), spacing_px=-3.0)


def test_edge_margin_applied_on_all_four_sides_of_a_thin_rect():
    """Regression (adversarial review): the mask must be padded with a False border on
    ALL sides before the distance transform, or the min-x / min-y edges (which touch the
    array boundary) get an overestimated edge distance and points leak onto the cell
    boundary — breaking single-cell purity on flat left/top edges (e.g. spindly cells)."""
    x0, y0, w, h, margin = 100.0, 100.0, 30.0, 120.0, 8.0
    poly = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + h), (x0, y0 + h)]
    pts = gs.grid_points_for_cell(poly, (x0 + w / 2, y0 + h / 2),
                                  spacing_px=6.0, edge_margin_px=margin)
    assert pts
    for x, y in pts:
        assert x0 + margin - 1.5 <= x <= x0 + w - margin + 1.5, f"x={x} leaks past the left/right margin"
        assert y0 + margin - 1.5 <= y <= y0 + h - margin + 1.5, f"y={y} leaks past the top/bottom margin"


def test_absurdly_small_spacing_raises_not_ooms():
    """A tiny-but-positive spacing (a µm→px mis-scale) must fail loudly rather than
    generating tens of millions of points and hanging/OOMing the process."""
    import pytest
    poly = _disk_outline(200, 200, 120)
    with pytest.raises(ValueError):
        gs.grid_points_for_cell(poly, (200, 200), spacing_px=0.05)


def test_absurd_margin_raises_not_ooms():
    """Regression (dual-persona review): edge_margin_px drives the mask pad; a mis-scaled (huge)
    margin from a bad µm→px scale must fail loudly, not np.pad a giant array and OOM. The
    small-spacing cap does not cover this direction."""
    import pytest
    poly = _square(100, 100, 80)
    with pytest.raises(ValueError):
        gs.grid_points_for_cell(poly, (140, 140), spacing_px=6.0, edge_margin_px=5000.0)


def test_hand_checked_count_on_a_disk():
    # hex lattice point density = 2 / (sqrt(3) * pitch^2). On a disk of area pi*R^2
    # (margin 0), expect ~ area * density points. Assert within a generous band.
    cx, cy, R, pitch = 200.0, 200.0, 70.0, 10.0
    poly = _disk_outline(cx, cy, R, k=160)
    pts = gs.grid_points_for_cell(poly, (cx, cy), spacing_px=pitch, edge_margin_px=0.0, hexagonal=True)
    area = math.pi * R * R
    density = 2.0 / (math.sqrt(3.0) * pitch * pitch)
    expected = area * density
    assert 0.7 * expected <= len(pts) <= 1.3 * expected, f"got {len(pts)}, expected ~{expected:.0f}"
