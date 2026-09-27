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


# ---------------------------------------------------------------------------
# "Ask for N, get N" — the count is the promise, the spacing is a preference.
#
# Both fixtures below are BRANCHED, because branchedness is what predicted the
# shortfall on the real data: on well A5 the pattern generated exactly 10 candidates
# for 715/715 cells and the drop-only spacing filter deleted 1288 of the 7150
# requested points, concentrated in the cells whose medial axis forks (61.6 % of
# the axial branch against 16.7 % of the radial one). Cell AREA did not predict it
# at all (r = -0.17). Each fixture loses points under the old drop-only filter
# (5 of 10 and 8 of 10 respectively) and must now come back full.
# ---------------------------------------------------------------------------
def _stroke(size, w, *segs):
    """Union of fixed-width line segments — a cell whose medial axis FORKS."""
    yy, xx = np.mgrid[:size, :size]
    m = np.zeros((size, size), bool)
    for p, q in segs:
        p = np.array(p, float)
        q = np.array(q, float)
        d = q - p
        L2 = float(d @ d)
        t = np.clip(((yy - p[0]) * d[0] + (xx - p[1]) * d[1]) / L2, 0.0, 1.0)
        m |= np.hypot(yy - (p[0] + t * d[0]), xx - (p[1] + t * d[1])) <= w
    return m


def _forked_compact():
    """A Y with stubby arms — classified ROUND (elongation 1.43 -> radial branch)."""
    return _stroke(120, 7, ((60, 15), (60, 60)), ((60, 60), (25, 105)), ((60, 60), (95, 105)))


def _forked_spindly():
    """A branched filament — classified ELONGATED (elongation 4.24 -> axial branch)."""
    return _stroke(200, 5, ((100, 20), (100, 180)), ((100, 110), (60, 175)), ((100, 70), (140, 25)))


def _cell_relative(m):
    """(edge_margin_px, preferred_spacing_px) exactly as points_for_outline derives
    them, so these tests exercise the spacing the app really asks for."""
    eq = float(np.sqrt(m.sum() / np.pi))
    return max(2.0, 0.07 * eq), max(4.0, 0.28 * eq)


def _pattern_survivors(m, n, edge, preferred):
    """Steps 1-2 of the sampler, reproduced: the pattern's candidates filtered by the
    PREFERRED spacing. This is exactly what the sampler used to return in full, so it
    is what the new result must still begin with."""
    from scipy import ndimage as ndi
    pad = int(np.ceil(edge)) + 1
    mp = np.pad(np.asarray(m, bool), pad, constant_values=False)
    dt = ndi.distance_transform_edt(mp)
    ctr = cs._center_point(dt)
    elong, axis = cs._elongation_and_axis(np.argwhere(mp).astype(float))
    safe = dt >= edge
    if not safe.any():
        safe = mp
    cand = (cs._axial_points(ctr, safe, mp, axis, n) if (not np.isfinite(elong) or elong > 2.0)
            else cs._radial_points(ctr, safe, axis, n))
    kept = cs._enforce_spacing(cand, preferred)
    return [np.asarray(p, float) - pad for p in kept], len(cand)


def _min_sep(pts):
    return min((np.hypot(pts[i][0] - pts[j][0], pts[i][1] - pts[j][1])
                for i in range(len(pts)) for j in range(i + 1, len(pts))), default=np.inf)


def test_forked_compact_cell_gets_all_n_points():
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    survivors, n_cand = _pattern_survivors(m, 10, edge, pref)
    assert n_cand == 10 and len(survivors) < 10      # the bug is present in the generator
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=3.0)
    assert info["placed"] == 10 and len(pts) == 10
    assert info["refusal"] is None
    _all_inside(pts, m)


def test_forked_spindly_cell_gets_all_n_points():
    m = _forked_spindly()
    edge, pref = _cell_relative(m)
    survivors, n_cand = _pattern_survivors(m, 10, edge, pref)
    assert n_cand == 10 and len(survivors) < 10
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=3.0)
    assert info["mode"] == "axial"
    assert info["placed"] == 10 and len(pts) == 10
    _all_inside(pts, m)


def test_refilled_points_are_appended_so_old_positions_never_move():
    """The refill only APPENDS. Every point the preferred-spacing filter kept stays at
    its own index, which is what lets a session exported before this fix still
    reproduce its own acquired positions instead of being handed a different pattern
    (measured on A5: 0.00 µm displacement over all 5862 previously-planned points; a
    denser generator instead of a refill would have moved them by up to 174.6 µm)."""
    for m in (_forked_compact(), _forked_spindly()):
        edge, pref = _cell_relative(m)
        survivors, _n = _pattern_survivors(m, 10, edge, pref)
        pts, _info = cs.sample_cell_points(m, n=10, edge_margin_px=edge,
                                           min_spacing_px=pref, min_spacing_floor_px=3.0)
        assert len(pts) >= len(survivors)
        for k, q in enumerate(survivors):
            assert np.allclose(pts[k], q), f"index {k} moved: {pts[k]} != {q}"


def test_refill_never_reaches_the_boundary():
    """Purity is not tradeable for the count: refill candidates come from the ERODED
    interior, so an N-point promise can never put a point on the edge or outside."""
    from scipy import ndimage as ndi
    for m in (_forked_compact(), _forked_spindly()):
        edge, pref = _cell_relative(m)
        pts, info = cs.sample_cell_points(m, n=25, edge_margin_px=edge,
                                          min_spacing_px=pref, min_spacing_floor_px=2.0)
        assert info["placed"] == 25
        dt = ndi.distance_transform_edt(m)
        for p in pts:
            r, c = int(round(p[0])), int(round(p[1]))
            assert dt[r, c] >= edge - 1e-9, f"point {p} is {dt[r, c]:.2f} px from the edge"


def test_spacing_relaxes_only_as_far_as_the_floor():
    """The floor is the guarantee. Asking for more points than the preferred spacing
    can hold relaxes the separation — and reports that it did — but never below the
    optical floor."""
    m = _disk(45)
    pts, info = cs.sample_cell_points(m, n=20, edge_margin_px=2.0,
                                      min_spacing_px=25.0, min_spacing_floor_px=6.0)
    assert info["placed"] == 20
    assert info["relaxed"] is True
    assert info["spacing_used_px"] < 25.0
    assert _min_sep(pts) >= 6.0 - 1e-9
    assert info["achieved_min_px"] >= 6.0 - 1e-9


def test_a_floor_above_the_preferred_spacing_never_tightens_the_PATTERN():
    """The floor binds the REFILL, never the pattern's own survivors (docstring corrected
    2026-09-27: it used to say "never a second filter" without qualification, which is what
    the clamp in ``_separation_ladder`` was wrongly justified by).

    Step 1 of the sampler is where an already-exported session's points live, so applying the
    floor there would delete points the old planner kept and every session exported before
    this fix would stop reproducing. That is the only place the floor must not reach; the
    refill, which only ever appends, is bound by it (see the test below)."""
    m = _disk(45)
    loose, info_l = cs.sample_cell_points(m, n=5, edge_margin_px=2.0, min_spacing_px=10.0,
                                          min_spacing_floor_px=999.0)
    plain, info_p = cs.sample_cell_points(m, n=5, edge_margin_px=2.0, min_spacing_px=10.0)
    assert info_l["placed"] == info_p["placed"] == 5
    for a, b in zip(loose, plain):
        assert np.allclose(a, b)


def test_a_cell_that_cannot_hold_n_is_refused_by_name():
    """Never a silent truncation: a cell whose interior has collapsed to a sliver says
    so, and names the HALF-WIDTH that defeated it rather than its area (on A5 the two
    smallest objects that genuinely cannot take 10 are 138 and 118 µm² but 3.4 and
    4.3 µm half-width — area alone would name the wrong number)."""
    m = _stroke(60, 2, ((30, 10), (30, 50)))          # a 4-px-wide filament
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=2.0, min_spacing_px=12.0,
                                      min_spacing_floor_px=6.0)
    assert info["placed"] < 10
    assert len(pts) == info["placed"] >= 1
    ref = info["refusal"]
    assert ref is not None
    assert ref["placed"] == info["placed"] and ref["requested"] == 10
    assert ref["half_width_px"] > 0.0
    assert ref["floor_px"] == 6.0


def test_achieved_separation_is_reported_so_a_relaxation_is_visible():
    m = _forked_spindly()
    edge, pref = _cell_relative(m)
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=3.0)
    assert info["achieved_min_px"] == _min_sep(pts)
    assert info["spacing_preferred_px"] == pref


def test_the_hard_floor_is_twice_the_optical_spot_at_every_objective():
    """The floor's whole justification: two probe volumes provably do not overlap. The
    app's own sensor_placement.spot_ratio warns below 2x, and MIN_OBJECTIVE_NA is the
    LOWEST NA in use, so the spot computed here is the largest one."""
    assert cs.SPOT_DIAM_UM == 1.22 * cs.LASER_UM / cs.MIN_OBJECTIVE_NA
    assert cs.MIN_SPACING_FLOOR_UM / cs.SPOT_DIAM_UM >= 2.0


def test_the_floor_is_converted_with_the_scale_in_force_not_hard_coded():
    """3.0 µm is the same physical distance whatever the pixel size is. 1.5182 µm/px is
    the 20-landmark fit of the motivating well, and 1.976 px is the spacing that well's
    own sensor_placement block already persists — the conversion route is the one the
    bundle uses."""
    px, src = cs.spacing_floor_px(1.5181909217691885)
    assert src == "optical"
    assert abs(px - 1.9760360551385854) < 1e-9
    assert cs.spacing_floor_px(0.5)[0] == cs.MIN_SPACING_FLOOR_UM / 0.5


def test_with_no_scale_the_optical_guarantee_is_not_claimed():
    """No µm/px means the optical floor cannot be converted, so it is not asserted:
    the floor falls back to distinct pixels and says which it is."""
    for bad in (None, 0.0, -1.0, float("nan"), "", "abc"):
        px, src = cs.spacing_floor_px(bad)
        assert (px, src) == (cs.MIN_SPACING_FLOOR_PX_NO_SCALE, "pixels")


def test_plan_points_for_outline_reports_placed_against_requested():
    """The shortfall was always measured and never read. plan_points_for_outline is the
    entry point that hands it back, so a caller can show the operator."""
    R = 40
    circle = [(60 + R * np.cos(t), 60 + R * np.sin(t)) for t in np.linspace(0, 2 * np.pi, 64)]
    pts, info = cs.plan_points_for_outline(circle, (60.0, 60.0), 10, um_per_px=1.5181909217691885)
    assert len(pts) == 10 and info["placed"] == 10 and info["requested"] == 10
    assert info["refusal"] is None
    assert info["floor_source"] == "optical"
    assert info["achieved_min_um"] >= cs.MIN_SPACING_FLOOR_UM - 1e-9
    assert info["um_per_px"] == 1.5181909217691885


def test_plan_points_for_outline_refusal_carries_micrometres():
    """A refusal an operator reads has to be in µm, not px."""
    # 14 x 7 px at 0.5 um/px is a 7 x 3.5 um object: genuinely too narrow for 10 points
    # 3 um apart. The SAME outline at 2 um/px is 28 x 14 um and does hold 10, so the
    # refusal is a fact about micrometres rather than about pixels.
    scale = 0.5
    sliver = [(10.0, 10.0), (24.0, 10.0), (24.0, 17.0), (10.0, 17.0)]
    pts, info = cs.plan_points_for_outline(sliver, (17.0, 13.5), 10, um_per_px=scale)
    assert info["placed"] == len(pts) < 10
    ref = info["refusal"]
    assert ref is not None and ref["half_width_um"] == ref["half_width_px"] * scale
    assert ref["floor_um"] == ref["floor_px"] * scale == cs.MIN_SPACING_FLOOR_UM
    assert ref["area_um2"] == ref["area_px"] * scale ** 2
    assert len(cs.plan_points_for_outline(sliver, (17.0, 13.5), 10, um_per_px=2.0)[0]) == 10


def test_a_cell_with_no_usable_outline_is_a_named_shortfall_too():
    """A cell that never reached the sampler is exactly as short of N as a truncated
    one, and used to be just as silent."""
    for bad in (None, [(1.0, 2.0)], "not an outline"):
        pts, info = cs.plan_points_for_outline(bad, (7.0, 9.0), 10)
        assert pts == [(7.0, 9.0)] and info["placed"] == 1 and info["requested"] == 10
        assert info["refusal"] is not None and info["refusal"]["reason"]


def test_points_for_outline_delivers_n_on_a_forked_outline():
    """The outline-level promise, through the function every caller actually uses."""
    from skimage import measure
    m = _forked_spindly()
    contour = measure.find_contours(m.astype(float), 0.5)[0]
    outline = [(float(c), float(r)) for r, c in contour]      # (x, y)
    pts = cs.points_for_outline(outline, (100.0, 100.0), 10, um_per_px=1.5181909217691885)
    assert len(pts) == 10


def test_placement_is_deterministic():
    """Two runs byte-identical — np.argmax takes the first maximum, so refill ties
    resolve by pixel order."""
    m = _forked_spindly()
    edge, pref = _cell_relative(m)
    a, _ = cs.sample_cell_points(m, n=14, edge_margin_px=edge, min_spacing_px=pref,
                                 min_spacing_floor_px=3.0)
    b, _ = cs.sample_cell_points(m, n=14, edge_margin_px=edge, min_spacing_px=pref,
                                 min_spacing_floor_px=3.0)
    assert [tuple(p) for p in a] == [tuple(p) for p in b]
# ---------------------------------------------------------------------------
# The floor has to BE a floor (2026-09-27, from the review of the fix above).
#
# `_separation_ladder` used to clamp the optical floor DOWN to the cell-relative
# preferred spacing, so whenever the floor was the LOOSER of the two -- a fine frame,
# where 3.0 um is more pixels than max(4 px, 0.28*eq) -- it was discarded entirely and
# the refill ran at the preferred spacing. The sampler then delivered a full N at
# separations below the spot-independence limit with `refusal` None, while both operator
# surfaces quoted a floor that had never been applied. Well A5 could not show it: A5 is
# coarse (1.5182 um/px) and its cells are large, so 0.28*eq is ~8.4 um there and the
# clamp never bit. Re-expressed at 0.363 um/px -- the project's documented full-resolution
# re-export -- three real A5 objects went from refused to silently taking 10 points at
# 1.5-2.3 um, i.e. 1.02-1.8x the laser spot.
# ---------------------------------------------------------------------------
def test_the_refill_is_bound_by_a_floor_LOOSER_than_the_preferred_spacing():
    """Every point the refill appends clears the floor, even when the floor is the looser
    of the two limits. This is the fine-frame regime: at 0.2 um/px the 3.0 um floor is 15 px
    while a 28 um cell's preferred spacing is 7.7 px."""
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    floor = 15.0
    assert floor > pref                        # the regime under test, stated rather than assumed
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=floor)
    assert info["placed"] == 10 and info["n_refilled"] > 0
    P = [np.asarray(p, float) for p in pts]
    for i in range(info["n_pattern"], len(P)):          # each refilled point against every other
        for j in range(len(P)):
            if i == j:
                continue
            d = float(np.hypot(P[i][0] - P[j][0], P[i][1] - P[j][1]))
            assert d >= floor - 1e-9, "refilled point %d is %.2f px from point %d" % (i, d, j)


def test_a_cell_that_cannot_reach_n_at_a_LOOSER_floor_is_refused_not_filled():
    """The consequence of the guard above, and the behaviour the count-is-the-promise fix
    asks for: when the floor cannot be met, the cell is refused BY NAME rather than handed
    N points below it. Under the clamp this returned a silent, full 10."""
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=25.0)
    assert info["placed"] < 10
    assert info["refusal"] is not None and info["refusal"]["floor_px"] == 25.0
    # ...and it is the FLOOR that refused it, not the cell: the same cell at a floor it can
    # meet takes all ten.
    assert cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                 min_spacing_floor_px=pref * 0.5)[1]["placed"] == 10


def test_the_floor_is_reported_as_the_separation_the_cell_had_to_keep():
    """``spacing_used_px`` is the separation actually REQUIRED, so a surface can quote it
    instead of a constant. With the floor above the preferred spacing and the pattern already
    complete, that number is the floor -- it used to be reported as the preferred spacing,
    which is the looser figure the placement did not use."""
    m = _disk(30)
    edge, pref = _cell_relative(m)
    _pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                       min_spacing_floor_px=15.0)
    assert info["n_refilled"] == 0 and info["placed"] == 10      # no refill ran
    assert info["spacing_used_px"] == 15.0
    assert info["spacing_preferred_px"] == pref < 15.0


def test_a_pattern_pair_closer_than_the_floor_is_flagged_not_hidden():
    """The pattern's own candidates are filtered at the PREFERRED spacing, so on a fine frame
    two pattern points can sit below the optical floor with no refill involved (a radial
    spoke chord is 0.479*r). The count promise does not allow tightening them, so the honest
    surface is to say so: ``below_floor`` is what stops a manifest asserting a guarantee the
    file does not keep."""
    m = _disk(30)
    edge, pref = _cell_relative(m)
    tight = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                  min_spacing_floor_px=15.0)[1]
    assert tight["below_floor"] is True and tight["achieved_min_px"] < 15.0
    loose = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                  min_spacing_floor_px=pref * 0.5)[1]
    assert loose["below_floor"] is False                      # the control


def _inside_polygon(pt, poly):
    """Ray-crossing test, independent of the sampler's own rasterisation."""
    x, y = float(pt[0]), float(pt[1])
    n, inside = len(poly), False
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def test_a_single_point_is_the_interior_anchor_not_the_raw_centroid():
    """``n == 1`` used to short-circuit the rasterisation and return the stored centroid
    unchecked -- no inside-the-mask test, no edge margin -- in the one mode where a single
    misplaced point IS the whole measurement. On the 715 real exported outlines of well A5,
    three centroids fall OUTSIDE their own cell mask (cells 754, 1144, 1204), 20-84 um from
    the interior anchor, and four more sit one pixel from the boundary.

    The outline here is a C, the shape that produces that: its centroid lies in the gap."""
    C = ([(40.0 + 30 * np.cos(t), 60.0 + 30 * np.sin(t)) for t in np.linspace(0.6, 5.7, 40)]
         + [(40.0 + 18 * np.cos(t), 60.0 + 18 * np.sin(t)) for t in np.linspace(5.7, 0.6, 40)])
    cx = float(np.mean([p[0] for p in C]))
    cy = float(np.mean([p[1] for p in C]))
    assert not _inside_polygon((cx, cy), C)          # the premise: this centroid is outside
    one, info = cs.plan_points_for_outline(C, (cx, cy), 1, um_per_px=1.5181909217691885)
    assert len(one) == 1 and info["placed"] == 1
    assert info["mode"] == "center"                  # rasterised, not the centroid short-circuit
    # It is the same anchor n >= 2 puts its first point on, and it is NOT the centroid...
    two, _i2 = cs.plan_points_for_outline(C, (cx, cy), 2, um_per_px=1.5181909217691885)
    assert np.allclose(one[0], two[0])
    assert not np.allclose(one[0], (cx, cy))
    # ...and it is inside the ring, which the centroid is not.
    assert _inside_polygon(one[0], C)


def test_the_refill_draws_from_the_patterns_own_depth_band():
    """A free-depth maximin refill maximises clearance to the points already placed, and in a
    cell wide in the middle and thin at the ends the farthest-from-everything pixel is on the
    RIM: on well A5 essentially all 1288 refilled points landed at the edge-margin floor,
    depth 3.04 um median against 9.60 um for the pattern's points. A5's own measured spectra
    say those read a median 0.419 of their cell's CH-stretch mean against 0.911 elsewhere, so
    a rim refill CHANGES WHAT the per-cell mean measures -- a median -17 % on the 392 cells
    that gained points, and 0 % on the 323 that did not. The refill is therefore asked for a
    point comparable to a pattern point first."""
    from scipy import ndimage as ndi
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=12.0)
    assert info["placed"] == 10 and info["n_refilled"] > 0
    assert info["refill_pool"] == "pattern_depth"
    dt = ndi.distance_transform_edt(np.pad(m, 8, constant_values=False))
    depth = [float(dt[int(round(p[0])) + 8, int(round(p[1])) + 8]) for p in pts]
    k = info["n_pattern"]
    band = float(np.median(depth[:k]))
    for d in depth[k:]:
        assert d >= band - 1e-9, "a refilled point sits at depth %.2f px, shallower than %.2f" % (
            d, band)


def test_the_fallback_to_the_whole_interior_is_recorded_not_silent():
    """When the comparable-depth band cannot supply N the refill falls back to the whole
    eroded interior -- still inside the mask and still off the edge margin, so the fallback
    trades DEPTH and never purity. Which pool was used has to be readable, because a point
    from the fallback is not comparable to a pattern point and an analyst correcting for it
    needs to know which cells have one."""
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=15.0)
    assert info["placed"] == 10 and info["refill_pool"] == "interior"
    _all_inside(pts, m)


def test_the_info_says_how_many_points_came_from_the_refill_and_at_what_depth():
    """The count stopped being the marker of an affected cell the moment it became a promise:
    before the fix 4-9 points meant the spacing filter had truncated that cell and 10 meant it
    had not, and afterwards every cell reads 10. The per-cell minimum separation cannot stand
    in -- over A5's 715 cells it separates refilled from un-refilled cells at AUC 0.480 -- so
    the sampler reports the split itself, and the depth that makes the two comparable or not."""
    m = _forked_compact()
    edge, pref = _cell_relative(m)
    pts, info = cs.sample_cell_points(m, n=10, edge_margin_px=edge, min_spacing_px=pref,
                                      min_spacing_floor_px=3.0)
    assert info["n_pattern"] + info["n_refilled"] == info["placed"] == len(pts) == 10
    assert info["n_refilled"] > 0
    assert info["design"] == cs.SAMPLING_DESIGN >= 2
    assert 0.0 < info["depth_min_px"] <= info["depth_mean_px"]
    # A cell whose pattern already fits reports the other side of the same fact.
    whole = cs.sample_cell_points(_disk(45), n=5, edge_margin_px=2.0, min_spacing_px=10.0,
                                  min_spacing_floor_px=3.0)[1]
    assert whole["n_refilled"] == 0 and whole["refill_pool"] is None
