"""Tests for :mod:`raman.imaging.cell_path_points` — Herb's A–G ruleset (spec 2026-10-02).

Synthetic cells are rendered ANALYTICALLY: each shape is a set in continuous base-pixel coordinates and a
scale ``k`` samples it at pixel centres ``(i + 0.5) / k``, so 0.5x, 1x and 2x are the same cell at three
resolutions, not three resamplings of one raster. The base sizes put r_n at ~8–11 px at 0.5x, so the smallest
scale is still a cell. The eight scenarios follow the prototype figure: ideal ellipse, tilted nucleus,
off-axis nucleus, curved cell, large nucleus in a short cell, thin process, branched cell, crescent
(horseshoe) nucleus. The required scale-invariance test, the edge cases, n_points 1..7, determinism and the
no-physical-units check are below.

Version 3 (Herb, 2026-10-02: "keep G in the cell body") adds the body rule; the eight scenarios are body
throughout and place exactly as version 2 did. Its own cells: a process wider than ``g_edge_frac * h_max``
but narrower than the body (version 2 put G at its tip), the same with the nucleus at the body's edge, a wide
lobe beyond a neck (not attached to the nucleus, so not body), and a cell whose widest part lies away from
its nucleus (no body: the version-2 fallback and its note) — each also at 0.5x / 1x / 2x. After review
(2026-10-02) R3 relaxes depth INSIDE the body before it leaves the body, and "G body rule relaxed" means G
lies outside the body: a process too thin to be deep no longer draws G to its tip while a wider one keeps
G home, a nucleus that covers its body is the only way out, and ``body_frac = 0`` raises version 2's notes.
"""
import csv
import math
import re

import numpy as np
import pytest
from scipy import ndimage as ndi

from raman.imaging import cell_path_points as cpp


# ------------------------------------------------------------------------------------------ analytic shapes
def _grid(hb, wb, k):
    H, W = int(math.ceil(hb * k)), int(math.ceil(wb * k))
    return np.meshgrid((np.arange(H) + 0.5) / k, (np.arange(W) + 0.5) / k, indexing="ij")


def _ellipse(Y, X, cy, cx, ay, ax, deg=0.0):
    t = math.radians(deg)
    u = (X - cx) * math.cos(t) + (Y - cy) * math.sin(t)
    v = -(X - cx) * math.sin(t) + (Y - cy) * math.cos(t)
    return (u / ax) ** 2 + (v / ay) ** 2 <= 1.0


def _disk(Y, X, cy, cx, r):
    return np.hypot(Y - cy, X - cx) <= r


def _capsule(Y, X, p, q, r):
    p, q = np.asarray(p, float), np.asarray(q, float)
    d = q - p
    t = np.clip(((Y - p[0]) * d[0] + (X - p[1]) * d[1]) / (d @ d), 0, 1)
    return np.hypot(Y - (p[0] + t * d[0]), X - (p[1] + t * d[1])) <= r


def _arc_band(Y, X, cy, cx, R, a0, a1, hw):
    ang = np.degrees(np.arctan2(Y - cy, X - cx)) % 360
    band = (ang >= a0) & (ang <= a1) & (np.abs(np.hypot(Y - cy, X - cx) - R) <= hw)
    for a in (a0, a1):
        band |= _disk(Y, X, cy + R * math.sin(math.radians(a)), cx + R * math.cos(math.radians(a)), hw)
    return band


def scenario(name, k=1.0):
    """``(cell, nucleus)`` bool masks of a named scenario at scale ``k``."""
    if name == "ideal":
        Y, X = _grid(200, 320, k)
        return _ellipse(Y, X, 100, 160, 40, 130), _ellipse(Y, X, 100, 85, 18, 26)
    if name == "tilted_nucleus":
        Y, X = _grid(200, 320, k)
        return _ellipse(Y, X, 100, 160, 42, 130), _ellipse(Y, X, 100, 88, 15, 28, 50)
    if name == "off_axis_nucleus":
        Y, X = _grid(200, 320, k)
        return _ellipse(Y, X, 100, 160, 50, 130), _disk(Y, X, 120, 95, 16)
    if name == "curved":
        Y, X = _grid(260, 380, k)
        a = math.radians(218)
        return (_arc_band(Y, X, 270, 190, 160, 205, 335, 30),
                _disk(Y, X, 270 + 160 * math.sin(a), 190 + 160 * math.cos(a), 19))
    if name == "large_nucleus_short_cell":
        Y, X = _grid(200, 240, k)
        return _ellipse(Y, X, 100, 120, 50, 80), _disk(Y, X, 100, 88, 32)
    if name == "thin_process":
        Y, X = _grid(200, 320, k)
        return (_ellipse(Y, X, 100, 100, 45, 70) | _capsule(Y, X, (100, 160), (100, 300), 7),
                _disk(Y, X, 100, 90, 20))
    if name == "branched":
        Y, X = _grid(300, 300, k)
        cell = (_capsule(Y, X, (150, 40), (150, 140), 30) | _capsule(Y, X, (150, 140), (30, 190), 20)
                | _capsule(Y, X, (150, 140), (215, 200), 20))
        return cell, _disk(Y, X, 150, 75, 20)
    if name == "crescent_nucleus":
        Y, X = _grid(200, 320, k)
        horseshoe = (_disk(Y, X, 100, 88, 26) & ~_disk(Y, X, 100, 93, 15)
                     & ~(np.abs(np.degrees(np.arctan2(Y - 100, X - 88))) < 50))
        return _ellipse(Y, X, 100, 160, 45, 130), horseshoe
    raise KeyError(name)


SCENARIOS = ("ideal", "tilted_nucleus", "off_axis_nucleus", "curved", "large_nucleus_short_cell",
             "thin_process", "branched", "crescent_nucleus")
#: The notes each scenario is expected to raise (informational — none of them is a failure).
EXPECTED_NOTES = {"curved": ["curved path"], "branched": ["curved path"],
                  "crescent_nucleus": ["A moved to deepest nuclear point"]}


# Cells that take the FLAG paths — every one renders analytically at scale ``k`` like the scenarios.
def _relaxed_g_cell(k=1.0):
    """A nucleus filling most of a round body (radius 37 of 40: the rim, 3 base px, is narrower than
    edge_margin_frac * h_max = 4, so not usable) plus a process thinner than g_edge_frac * h_max but wider
    than edge_margin_frac * h_max: nothing in the cell is deep enough. The process' mouth, inside the body's
    disk, is the body's only usable cytoplasm."""
    Y, X = _grid(200, 300, k)
    return _disk(Y, X, 100, 100, 40) | _capsule(Y, X, (100, 130), (100, 260), 7), _disk(Y, X, 100, 100, 37)


def _nucleus_fills_body_cell(k=1.0):
    """The relaxed-G cell with the nucleus covering ALL of its round body and running 20 base px into the
    process' root: the body has no usable pixel at all, nothing is deep — the one way G leaves the body."""
    Y, X = _grid(200, 300, k)
    cell = _disk(Y, X, 100, 100, 40) | _capsule(Y, X, (100, 130), (100, 260), 7)
    return cell, (_disk(Y, X, 100, 100, 40) | _capsule(Y, X, (100, 130), (100, 150), 7)) & cell


def _process_cell(hw, k=1.0):
    """A nucleus of radius 33 in a round body of 40 (a rim 7 base px wide: usable, not deep) and a long
    process of half-width ``hw``: at 5 and 7 nothing in the cell is g_edge_frac * h_max (9.8) deep; at 12
    and 15 the process is. Version 2 put G at the process tip for every ``hw``."""
    Y, X = _grid(200, 300, k)
    cell = _disk(Y, X, 100, 100, 40) | _capsule(Y, X, (100, 130), (100, 280), hw)
    return cell, _disk(Y, X, 100, 100, 33) & cell


def _short_cytoplasm_cell(k=1.0):
    """A round cell almost filled by its nucleus: S < r_n, so B falls back to fraction mode."""
    Y, X = _grid(200, 200, k)
    cell = _ellipse(Y, X, 100, 100, 50, 62)
    return cell, _disk(Y, X, 100, 86, 36) & cell


def _two_branches_cell(k=1.0):
    """A body and two near-equal arms: the far ends lie on different branches."""
    Y, X = _grid(300, 300, k)
    cell = (_capsule(Y, X, (150, 40), (150, 140), 30) | _capsule(Y, X, (150, 140), (50, 230), 20)
            | _capsule(Y, X, (150, 140), (251, 231), 20))
    return cell, _disk(Y, X, 150, 75, 20)


def _thin_rim_cell(k=1.0):
    """A cytoplasm rim 2 base px wide — narrower than edge_margin_frac * h_max (~2.7 base px) at EVERY
    scale (1 px at 0.5x, 4 px at 2x), so an absolute-pixel R2 threshold flips the skip at some scale."""
    Y, X = _grid(120, 120, k)
    return _disk(Y, X, 60, 60, 27), _disk(Y, X, 60, 60, 25)


def _wide_process_cell(k=1.0, nucleus_at_edge=False):
    """A body (ellipse, half-width 45 = h_max) and a long process of half-width 15 = 0.33 h_max: wider than
    g_edge_frac * h_max (11.25), so version 2 put G at its tip, but narrower than the body (0.5 h_max = 22.5).
    ``nucleus_at_edge`` moves a small nucleus against the body's top edge, outside the body's core but within
    one disk radius of it — still attached."""
    Y, X = _grid(200, 360, k)
    cell = _ellipse(Y, X, 100, 100, 45, 70) | _capsule(Y, X, (100, 160), (100, 330), 15)
    return cell, (_disk(Y, X, 64, 92, 8) if nucleus_at_edge else _disk(Y, X, 100, 90, 20))


def _lobe_beyond_neck_cell(k=1.0):
    """The nucleus' round body (radius 40), a neck of half-width 12 (deep enough for G, narrower than the
    body) and a wide lobe (radius 34) beyond it: the lobe's own disks are not attached to the nucleus."""
    Y, X = _grid(200, 300, k)
    cell = _disk(Y, X, 100, 90, 40) | _capsule(Y, X, (100, 120), (100, 215), 12) | _disk(Y, X, 100, 240, 34)
    return cell, _disk(Y, X, 100, 80, 15)


def _detached_body_cell(k=1.0):
    """The nucleus in a band of half-width 16 (0.4 h_max), the cell's widest part (a disk of radius 40) at
    the band's far end: no disk of radius 0.5 h_max near the nucleus — no body — so R3 falls back to
    version 2 and notes it."""
    Y, X = _grid(200, 340, k)
    cell = _capsule(Y, X, (100, 40), (100, 230), 16) | _disk(Y, X, 100, 270, 40)
    return cell, _disk(Y, X, 100, 80, 12)


def _pix(rec):
    return int(math.floor(rec["row"] + 0.5)), int(math.floor(rec["col"] + 0.5))


def _edt(cell):
    return ndi.distance_transform_edt(np.pad(cell, 1))[1:-1, 1:-1]


def _local_half_width(cell, rc):
    """Radius of the widest disk inside ``cell`` that covers pixel ``rc`` — the body rule's own meaning,
    computed without the module: a G in the body has this at least body_frac * h_max."""
    edt = _edt(cell)
    rr, cc = np.nonzero(cell)
    e = edt[rr, cc]
    return float(e[e >= np.hypot(rr - rc[0], cc - rc[1])].max())


def _boundary_distance(nuc, rc):
    rim = nuc & ~ndi.binary_erosion(nuc, structure=np.ones((3, 3), bool))
    return float(np.hypot(*(np.argwhere(rim) - np.asarray(rc)).T).min())


def _assert_valid(cell, nuc, points, flags, params=cpp.PathParams()):
    """The spec's per-scenario assertions on one result."""
    assert flags["skip_reason"] is None
    assert flags["failures"] == []
    h_max, r_n = flags["h_max"], flags["r_n"]
    edt = ndi.distance_transform_edt(np.pad(cell, 1))[1:-1, 1:-1]
    assert h_max == pytest.approx(edt.max())
    assert r_n == pytest.approx(math.sqrt(nuc.sum() / math.pi))
    for letter in ("A", "D"):
        assert nuc[_pix(points[letter])], f"{letter} not in the nucleus"
    assert nuc[_pix(points["C"])]
    assert _boundary_distance(nuc, _pix(points["C"])) <= 1.0
    usable = cell & ~nuc & (edt >= params.edge_margin_frac * h_max)
    for letter in cpp.CYTOPLASM_LETTERS:
        assert usable[_pix(points[letter])], f"{letter} not in usable cytoplasm"
    arcs = [points[k]["arc_rn"] for k in ("C", "B", "E", "F", "G")]
    assert all(b > a for a, b in zip(arcs, arcs[1:])), arcs
    assert min(b - a for a, b in zip(arcs, arcs[1:])) >= params.min_spacing_rn - 1e-9
    if (usable & (edt >= params.g_edge_frac * h_max)).any():
        assert "G edge distance relaxed" not in flags["notes"]
        assert edt[_pix(points["G"])] >= params.g_edge_frac * h_max
    assert points["A"]["arc_rn"] < points["D"]["arc_rn"] < 0 == points["C"]["arc_rn"]
    assert points["G"]["pos"] == pytest.approx(1.0) and points["C"]["pos"] == 0.0
    assert points["A"]["pos"] is None and points["D"]["pos"] is None
    assert [points[k]["compartment"] for k in cpp.LETTERS] == ["nucleus", "cytoplasm", "nucleus", "nucleus",
                                                               "cytoplasm", "cytoplasm", "cytoplasm"]
    assert not any(points[k]["failed"] for k in cpp.LETTERS)


# ------------------------------------------------------------------------------------------ the library
def test_mcp_geometric_treats_negative_and_infinite_cost_as_impassable():
    """The ruleset relies on this skimage behaviour (R3/R4: "negative (impassable) outside")."""
    from skimage.graph import MCP_Geometric
    for wall in (-1.0, np.inf):
        cost = np.ones((5, 7))
        cost[0:4, 3] = wall
        m = MCP_Geometric(cost, fully_connected=True)
        cum, _ = m.find_costs([(0, 0)])
        assert np.isinf(cum[0:4, 3]).all()
        assert all(tuple(p) != (r, 3) for p in m.traceback((0, 6)) for r in range(4))
        cost[:, 3] = wall
        cum, _ = MCP_Geometric(cost, fully_connected=True).find_costs([(0, 0)])
        assert np.isinf(cum[:, 4:]).all() and cum[0, 0] == 0.0


# ------------------------------------------------------------------------------------------ the scenarios
@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_places_seven_valid_points(name):
    cell, nuc = scenario(name)
    points, path, flags = cpp.place_points(cell, nuc)
    assert list(points) == list(cpp.LETTERS)
    _assert_valid(cell, nuc, points, flags)
    assert flags["notes"] == EXPECTED_NOTES.get(name, [])
    # The path runs A -> C inside the nucleus, then C -> G, all inside the cell.
    assert path.shape[1] == 2 and len(path) >= 2
    assert np.allclose(path[0], [points["A"]["row"], points["A"]["col"]])
    assert np.allclose(path[-1], [points["G"]["row"], points["G"]["col"]])
    rr, cc = np.floor(path + 0.5).astype(int).T
    assert cell[rr, cc].all()
    # Deterministic: a second run gives the identical result.
    points2, path2, flags2 = cpp.place_points(cell, nuc)
    assert points2 == points and flags2 == flags and np.array_equal(path2, path)


def test_ideal_points_run_along_the_long_axis_and_d_is_the_straight_midpoint():
    cell, nuc = scenario("ideal")
    p, _path, f = cpp.place_points(cell, nuc)
    assert f["straightness"] > 0.99
    for k in ("C", "B", "E", "F", "G"):
        assert abs(p[k]["row"] - 99.5) <= 1.0                     # on the axis (y = 100)
    assert p["G"]["col"] > 250                                    # the far end, not the near one
    mid = ((p["A"]["row"] + p["C"]["row"]) / 2, (p["A"]["col"] + p["C"]["col"]) / 2)
    assert math.hypot(p["D"]["row"] - mid[0], p["D"]["col"] - mid[1]) < 0.5   # R6, convex nucleus
    # nuclear mode: E and F divide the span from b_offset_rn * r_n (0.5) to G evenly; B is halfway between C
    # and E (Herb, 2026-10-02) - not at 0.5 r_n, where the spec's R7 had it.
    e, f_, g = (p[k]["arc_rn"] for k in ("E", "F", "G"))
    assert e - 0.5 == pytest.approx(f_ - e) and g - f_ == pytest.approx(f_ - e)
    assert p["B"]["arc_rn"] == pytest.approx(e / 2.0) and p["B"]["arc_rn"] > 1.0
    assert f["b_mode_used"] == "nuclear" and f["runner_up_end"] is None


def test_thin_process_end_stays_in_the_body():
    """A process thinner than g_edge_frac * h_max holds no path-end candidate: G stays in the body."""
    cell, nuc = scenario("thin_process")
    p, _path, f = cpp.place_points(cell, nuc)
    assert p["G"]["col"] <= 165 and p["G"]["edge_hmax"] >= 0.25


def test_branched_cell_follows_the_longer_branch():
    cell, nuc = scenario("branched")
    p, path, f = cpp.place_points(cell, nuc)
    assert p["G"]["row"] < 80 and 150 < p["G"]["col"] < 210     # the end of the long (upper) branch
    assert "ambiguous branch" not in f["notes"]


def test_two_equal_branches_raise_ambiguous_branch_and_record_the_runner_up():
    p, _path, f = cpp.place_points(*_two_branches_cell())
    assert "ambiguous branch" in f["notes"]
    end, ru = f["end"], f["runner_up_end"]
    assert ru is not None and (end[0] - 150) * (ru[0] - 150) < 0  # one end in each branch
    assert f["failures"] == []


def test_curved_cell_path_follows_the_arc():
    cell, nuc = scenario("curved")
    p, path, f = cpp.place_points(cell, nuc)
    assert f["straightness"] < 0.95 and "curved path" in f["notes"]
    assert p["E"]["row"] < 125                                    # mid-path at the top of the arch
    assert p["G"]["col"] > 300


def test_crescent_nucleus_a_moves_to_the_deepest_point():
    cell, nuc = scenario("crescent_nucleus")
    p, _path, f = cpp.place_points(cell, nuc)
    rc = np.argwhere(nuc).mean(axis=0)
    assert not nuc[int(math.floor(rc[0] + 0.5)), int(math.floor(rc[1] + 0.5))]   # the centroid is outside
    d = ndi.distance_transform_edt(nuc)
    assert d[_pix(p["A"])] >= d.max() - cpp.DEEPEST_TOL_PX
    assert f["notes"] == ["A moved to deepest nuclear point"]


@pytest.mark.parametrize("deg", [10, 22.5, 30, 67.5])
def test_straight_tilted_cell_measures_straight(deg):
    """The 8-connected route of a straight cell at 22.5 degrees is a staircase 8 % longer than the line
    (straightness ~0.92, "curved path"); simplified, it measures what it is: straight, S = |C - G|."""
    t = math.radians(deg)
    Y, X = _grid(320, 320, 1.0)
    cell = _ellipse(Y, X, 160, 160, 38, 140, deg)
    nuc = _disk(Y, X, 160 - 85 * math.sin(t), 160 - 85 * math.cos(t), 20)
    p, _path, f = cpp.place_points(cell, nuc)
    assert f["notes"] == [] and f["failures"] == []
    assert f["straightness"] > 0.99
    chord = math.hypot(p["G"]["row"] - p["C"]["row"], p["G"]["col"] - p["C"]["col"])
    assert f["S"] == pytest.approx(chord, rel=0.01)


def test_flat_ridge_nucleus_keeps_a_in_place_across_scales():
    """A horseshoe of EVEN thickness has a flat distance ridge; its exact discrete maximum jumped 8 base px
    between 1x and 2x. Within DEEPEST_TOL_PX of the maximum, the point nearest the centroid does not."""
    res = {}
    for k in (1.0, 2.0):
        Y, X = _grid(200, 320, k)
        ring = (_disk(Y, X, 100, 88, 26) & ~_disk(Y, X, 100, 88, 14)
                & ~(np.abs(np.degrees(np.arctan2(Y - 100, X - 88))) < 50))
        p, _path, f = cpp.place_points(_ellipse(Y, X, 100, 160, 45, 130), ring, cpp.PathParams(n_points=1))
        assert f["notes"][0] == "A moved to deepest nuclear point"
        res[k] = ((p["A"]["row"] + 0.5) / k - 0.5, (p["A"]["col"] + 0.5) / k - 0.5)
    assert math.hypot(res[2.0][0] - res[1.0][0], res[2.0][1] - res[1.0][1]) <= 3.0


def test_g_edge_distance_relaxed_when_no_pixel_is_deep_enough():
    """Nothing in the cell is g_edge_frac * h_max deep, so R3 relaxes depth and says so — INSIDE the body
    first (review, 2026-10-02): G is the body's usable pixel farthest from the nucleus, at the process'
    mouth, not its tip, where version 2 (and version 3 before the review) took it. The body holds that
    little cytoplasm, so the cell falls back to fraction mode and fails R8 — no G is acquired out along the
    process, and the short cell is never silent."""
    cell, nuc = _relaxed_g_cell()
    p, _path, f = cpp.place_points(cell, nuc)
    assert f["skip_reason"] is None
    assert f["notes"] == ["G edge distance relaxed", "ambiguous branch", "fallback from nuclear to fraction B mode"]
    assert f["failures"] == ["insufficient cytoplasm length"]
    assert p["G"]["col"] < 145 and 0.1 <= p["G"]["edge_hmax"] < 0.25            # the mouth (body to ~col 140)
    edt = _edt(cell)
    assert cpp._body(cell, nuc, edt, edt.max(), cpp.PathParams().body_frac)[_pix(p["G"])]
    p2, _path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert p2["G"]["col"] > 240 and f2["notes"] == ["G edge distance relaxed"] and f2["failures"] == []


def test_g_leaves_the_body_only_when_the_body_has_no_usable_pixel():
    """The nucleus covers its whole body and the process' root: no candidate in the body at any depth, so
    R3's last resort is version 2's (every usable pixel) — G at the process tip, with BOTH notes, "G body
    rule relaxed" first because G lies outside the body. body_frac = 0 puts G in the same place with
    version 2's single note: the body rule did not move it there, so it is not blamed."""
    cell, nuc = _nucleus_fills_body_cell()
    edt = _edt(cell)
    h_max = edt.max()
    body = cpp._body(cell, nuc, edt, h_max, cpp.PathParams().body_frac)
    assert not (body & cell & ~nuc & (edt >= cpp.PathParams().edge_margin_frac * h_max)).any()
    p, path, f = cpp.place_points(cell, nuc)
    assert f["notes"] == ["G body rule relaxed", "G edge distance relaxed"] and f["failures"] == []
    assert p["G"]["col"] > 240 and not body[_pix(p["G"])]
    assert p["G"]["cell_notes"] == f["notes"]
    p2, path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert f2["notes"] == ["G edge distance relaxed"]
    assert {k: (v["row"], v["col"]) for k, v in p.items()} == {k: (v["row"], v["col"]) for k, v in p2.items()}
    assert np.array_equal(path, path2)
    again = cpp.place_points(cell, nuc)                                          # deterministic
    assert again[0] == p and again[2] == f and np.array_equal(again[1], path)


@pytest.mark.parametrize("hw", [5, 7, 12, 15])
def test_process_width_never_decides_whether_g_leaves_the_body(hw):
    """Review, 2026-10-02: before the fix, at this fixed nucleus a process too thin to be deep (hw 5, 7)
    drew G out to its tip — the body rule was dropped together with the depth rule — while a wider, deep
    one (hw 12, 15) kept G in the body: the thinner, more process-like arm was the one G ran out along.
    Now G is in the body at every width (checked with the module's body and, independently, the widest
    disk covering G), and version 2 puts it at the tip at every width."""
    cell, nuc = _process_cell(hw)
    edt = _edt(cell)
    h_max = edt.max()
    assert (edt[100, 200] < 0.25 * h_max) == (hw < 10)                          # shallow vs deep process
    P = cpp.PathParams()
    p, path, f = cpp.place_points(cell, nuc)
    assert p["G"]["col"] < 150                                                   # body: to ~col 140
    assert cpp._body(cell, nuc, edt, h_max, P.body_frac)[_pix(p["G"])]
    assert _local_half_width(cell, _pix(p["G"])) >= P.body_frac * h_max - 1.0
    assert "G body rule relaxed" not in f["notes"]
    assert ("G edge distance relaxed" in f["notes"]) == (hw < 10)
    assert f["failures"] == ["insufficient cytoplasm length"]                    # so little cytoplasm in the body
    p2, _path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert p2["G"]["col"] > 270                                                  # version 2: the tip
    again = cpp.place_points(cell, nuc)
    assert again[0] == p and again[2] == f and np.array_equal(again[1], path)


# ------------------------------------------------------------------------------------------ the body rule (v3)
@pytest.mark.parametrize("name", SCENARIOS)
def test_a_cell_that_is_body_throughout_places_as_version_2(name):
    """Every scenario cell is at least half as wide as its widest part wherever G could go, so the body rule
    changes nothing: points, path and flags equal body_frac = 0 (the whole cell is body, version 2)."""
    cell, nuc = scenario(name)
    v3 = cpp.place_points(cell, nuc)
    v2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert v3[0] == v2[0] and v3[2] == v2[2] and np.array_equal(v3[1], v2[1])


@pytest.mark.parametrize("nucleus_at_edge", [False, True])
def test_a_process_wider_than_the_g_edge_but_thinner_than_the_body_holds_no_g(nucleus_at_edge):
    """Herb, 2026-10-02: "keep G in the cell body". The process is deep enough for version 2's G
    (half-width >= g_edge_frac * h_max), which put G at its tip; version 3 keeps G where a disk of
    0.5 h_max reaches — at the process' root at the most, never out along it."""
    cell, nuc = _wide_process_cell(1.0, nucleus_at_edge)
    edt = _edt(cell)
    h_max = edt.max()
    assert 0.25 * h_max < edt[100, 250] < 0.5 * h_max                # the process, half-way along
    P = cpp.PathParams()
    p, path, f = cpp.place_points(cell, nuc)
    p2, _path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert p2["G"]["col"] > 300                                      # version 2: the tip of the process
    assert p["G"]["col"] < 175                                       # version 3: the body (ends at col 170)
    assert _local_half_width(cell, _pix(p["G"])) >= P.body_frac * h_max - 1.0
    assert cpp._body(cell, nuc, edt, h_max, P.body_frac)[_pix(p["G"])]
    assert p["G"]["edge_hmax"] >= P.g_edge_frac
    assert f["failures"] == [] and f["skip_reason"] is None
    assert f["notes"] == (["curved path"] if nucleus_at_edge else [])  # no "ambiguous branch" from the process
    _assert_valid(cell, nuc, p, f)
    again = cpp.place_points(cell, nuc)                              # deterministic
    assert again[0] == p and again[2] == f and np.array_equal(again[1], path)


def test_a_wide_lobe_beyond_a_neck_is_not_the_body():
    """The body is the disks ATTACHED to the nucleus: a lobe as wide as the body but beyond a narrow neck
    is not body, so G stays in the nucleus' own part (version 2 went through the neck to the lobe)."""
    cell, nuc = _lobe_beyond_neck_cell()
    p, path, f = cpp.place_points(cell, nuc)
    p2, _path2, _f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert p2["G"]["col"] > 250                                      # version 2: the far side of the lobe
    assert p["G"]["col"] < 140                                       # version 3: the nucleus' body (to col 130)
    assert f["notes"] == [] and f["failures"] == []
    again = cpp.place_points(cell, nuc)
    assert again[0] == p and again[2] == f and np.array_equal(again[1], path)


def test_no_body_falls_back_to_version_2_with_a_note():
    """No disk of 0.5 h_max fits near the nucleus (it sits in a band 0.4 h_max wide; the cell's widest part
    is far off): no body candidate, so R3 takes version 2's candidates — the same G — and says so."""
    cell, nuc = _detached_body_cell()
    p, path, f = cpp.place_points(cell, nuc)
    p2, path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(body_frac=0.0))
    assert f["notes"] == ["G body rule relaxed"] and f2["notes"] == []
    assert f["failures"] == [] and f["skip_reason"] is None
    assert {k: (v["row"], v["col"]) for k, v in p.items()} == {k: (v["row"], v["col"]) for k, v in p2.items()}
    assert np.array_equal(path, path2) and f["end"] == f2["end"]
    assert p["G"]["edge_hmax"] >= cpp.PathParams().g_edge_frac      # version 2's DEEP candidates, not all usable
    assert p["G"]["cell_notes"] == ["G body rule relaxed"]
    again = cpp.place_points(cell, nuc)
    assert again[0] == p and again[2] == f


def test_qc_failures_fire_on_bad_positions():
    """The QC checks never fire on the rules' own output, so they are exercised on hand-made positions."""
    c = np.zeros((40, 60), bool)
    c[5:35, 5:55] = True
    n = np.zeros_like(c)
    n[12:28, 10:26] = True
    good = {"A": np.array([20.0, 18.0]), "D": np.array([20.0, 22.0]), "C": np.array([20.0, 25.0]),
            "B": np.array([20.0, 30.0]), "E": np.array([20.0, 36.0]), "F": np.array([20.0, 42.0]),
            "G": np.array([20.0, 48.0])}
    s = {"B": 5.0, "E": 11.0, "F": 17.0, "G": 23.0}

    def run(pos, arcs=s, cpt=(20, 25)):
        reasons = {k: [] for k in cpp.LETTERS}
        cpp._qc(reasons, pos, arcs, c, n, cpt)
        return {k: v for k, v in reasons.items() if v}

    assert run(good) == {}
    assert run(dict(good, B=np.array([20.0, 15.0]))) == {"B": ["inside the nucleus"]}
    assert run(dict(good, G=np.array([2.0, 48.0]))) == {"G": ["outside the cell"]}
    assert run(dict(good, D=np.array([20.0, 30.0]))) == {"D": ["outside the nucleus"]}
    assert run(good, cpt=(20, 18)) == {"C": ["more than 1 px from the nuclear boundary"]}
    assert run(good, cpt=(20, 30)) == {"C": ["more than 1 px from the nuclear boundary"]}
    assert run(good, arcs=dict(s, F=11.0)) == {"F": ["not strictly increasing in arc length"]}


# ------------------------------------------------------------------------------------------ scale invariance
@pytest.mark.parametrize("name", SCENARIOS)
def test_scale_invariance(name):
    """REQUIRED (spec): the same cell at 0.5x, 1x and 2x raises the same flags; normalised positions and
    r_n-relative distances agree; points rescaled to the base scale land within a few px. The tolerance is
    rasterisation at the COARSER of the two scales compared: 3 of its px (6 base px at 0.5x, 3 at 2x)."""
    res = {k: cpp.place_points(*scenario(name, k)) for k in (0.5, 1.0, 2.0)}
    base_pts, _bp, base_flags = res[1.0]
    for k in (0.5, 2.0):
        pts, _path, flags = res[k]
        assert flags["skip_reason"] == base_flags["skip_reason"] is None
        assert flags["failures"] == base_flags["failures"] == []
        assert flags["notes"] == base_flags["notes"]
        assert flags["b_mode_used"] == base_flags["b_mode_used"]
        assert flags["r_n"] / base_flags["r_n"] == pytest.approx(k, rel=0.03)
        assert flags["h_max"] / base_flags["h_max"] == pytest.approx(k, rel=0.05)
        assert flags["straightness"] == pytest.approx(base_flags["straightness"], abs=0.02)
        coarse = min(k, 1.0)
        for letter in cpp.LETTERS:
            a, b = pts[letter], base_pts[letter]
            if b["pos"] is None:
                assert a["pos"] is None
            else:
                assert a["pos"] == pytest.approx(b["pos"], abs=0.01)
            assert a["arc_rn"] == pytest.approx(b["arc_rn"], abs=0.2 if k < 1 else 0.1), letter
            assert a["edge_hmax"] == pytest.approx(b["edge_hmax"], abs=0.15 if k < 1 else 0.08), letter
            r = (a["row"] + 0.5) / k - 0.5
            c = (a["col"] + 0.5) / k - 0.5
            assert math.hypot(r - b["row"], c - b["col"]) <= 3.0 / coarse, (letter, k)


#: Cells whose rules take the flag paths (R2 binding, relaxed G, fraction fallback + R8, ambiguous branch,
#: no usable cytoplasm) and the body rule's paths (G pulled out of a process, a lobe beyond a neck, no body,
#: depth relaxed inside the body, a nucleus covering its body) that the eight clean scenarios never reach — the required scale test cannot see a pixel-unit leak in
#: those paths without them. Expected outcome at 1x: (skip_reason, notes, failures).
FLAG_PATH_CELLS = {
    "relaxed_g": (_relaxed_g_cell, None,
                  ["G edge distance relaxed", "ambiguous branch", "fallback from nuclear to fraction B mode"],
                  ["insufficient cytoplasm length"]),
    "nucleus_fills_body": (_nucleus_fills_body_cell, None, ["G body rule relaxed", "G edge distance relaxed"], []),
    "wide_process": (_wide_process_cell, None, [], []),
    "wide_process_nucleus_at_edge": (lambda k=1.0: _wide_process_cell(k, True), None, ["curved path"], []),
    "lobe_beyond_neck": (_lobe_beyond_neck_cell, None, [], []),
    "no_body": (_detached_body_cell, None, ["G body rule relaxed"], []),
    "short_cytoplasm": (_short_cytoplasm_cell, None,
                        ["ambiguous branch", "fallback from nuclear to fraction B mode"],
                        ["insufficient cytoplasm length"]),
    "two_branches": (_two_branches_cell, None, ["ambiguous branch", "curved path"], []),
    "thin_rim": (_thin_rim_cell, "no usable cytoplasm", [], []),
}


@pytest.mark.parametrize("name", list(FLAG_PATH_CELLS))
def test_scale_invariance_of_the_flag_paths(name):
    """The required scale test, on the cells that raise flags: at 0.5x, 1x and 2x the same skip reason,
    notes, failures, failed letters and runner-up presence; normalised positions within 0.01; points
    rescaled to the base scale within 3 px of the coarser scale. Mutation-checked 2026-10-02 on a copy:
    an absolute R2 threshold (``edt >= K`` px) fails this test for every K from 1 to 8 px — the thin rim
    catches the small K, the relaxed-G process the large (re-checked after the R3 review fix, 2026-10-02:
    thin rim K 1–4, relaxed-G and nucleus-fills-body cells K 4–8)."""
    make, skip, notes, failures = FLAG_PATH_CELLS[name]
    res = {k: cpp.place_points(*make(k)) for k in (0.5, 1.0, 2.0)}
    base_pts, _bp, base_flags = res[1.0]
    assert (base_flags["skip_reason"], base_flags["notes"], base_flags["failures"]) == (skip, notes, failures)
    for k in (0.5, 2.0):
        pts, _path, flags = res[k]
        assert flags["skip_reason"] == base_flags["skip_reason"], k
        assert flags["notes"] == base_flags["notes"] and flags["failures"] == base_flags["failures"], k
        assert (flags["runner_up_end"] is None) == (base_flags["runner_up_end"] is None), k
        assert flags["b_mode_used"] == base_flags["b_mode_used"], k
        assert sorted(x for x in pts if pts[x]["failed"]) == sorted(x for x in base_pts if base_pts[x]["failed"])
        assert list(pts) == list(base_pts)
        coarse = min(k, 1.0)
        for letter, b in base_pts.items():
            a = pts[letter]
            if b["pos"] is None:
                assert a["pos"] is None
            else:
                assert a["pos"] == pytest.approx(b["pos"], abs=0.01), (letter, k)
            r = (a["row"] + 0.5) / k - 0.5
            c = (a["col"] + 0.5) / k - 0.5
            assert math.hypot(r - b["row"], c - b["col"]) <= 3.0 / coarse, (letter, k)


#: The notes VERSION 2 (HEAD 1bfc352's module, run on these cells on 2026-10-02) raised on each flag-path
#: cell. With body_frac = 0 version 3 reproduced its points, path and flags on all of them at 0.5x / 1x / 2x;
#: before the review it added "G body rule relaxed" to the relaxed-G cell, where the body changed nothing.
V2_NOTES = {
    "relaxed_g": ["G edge distance relaxed"],
    "nucleus_fills_body": ["G edge distance relaxed"],
    "wide_process": [],
    "wide_process_nucleus_at_edge": [],
    "lobe_beyond_neck": [],
    "no_body": [],
    "short_cytoplasm": ["ambiguous branch", "fallback from nuclear to fraction B mode"],
    "two_branches": ["ambiguous branch", "curved path"],
    "thin_rim": [],
}


@pytest.mark.parametrize("name", list(FLAG_PATH_CELLS))
def test_body_frac_zero_raises_version_2s_notes(name):
    """body_frac = 0 makes the whole cell body, so it must be version 2 — notes included (they reach the
    cell table and the manifest), not only positions: "G body rule relaxed" is never raised."""
    assert set(V2_NOTES) == set(FLAG_PATH_CELLS)
    _p, _path, f = cpp.place_points(*FLAG_PATH_CELLS[name][0](), cpp.PathParams(body_frac=0.0))
    assert f["notes"] == V2_NOTES[name]


@pytest.mark.parametrize("name", list(SCENARIOS) + [n for n, v in FLAG_PATH_CELLS.items() if v[1] is None])
def test_the_body_note_means_g_lies_outside_the_body(name):
    """ "G body rule relaxed" is raised exactly when G lies outside the body — never when only depth was
    relaxed and G stayed in the body."""
    cell, nuc = scenario(name) if name in SCENARIOS else FLAG_PATH_CELLS[name][0]()
    _p, _path, f = cpp.place_points(cell, nuc)
    edt = _edt(cell)
    body = cpp._body(cell, nuc, edt, edt.max(), cpp.PathParams().body_frac)
    end = (int(f["end"][0]), int(f["end"][1]))
    assert ("G body rule relaxed" in f["notes"]) == (not body[end])


# ------------------------------------------------------------------------------------------ edge cases
def test_no_usable_cytoplasm_is_skipped():
    Y, X = _grid(120, 120, 1.0)
    nuc = _disk(Y, X, 60, 60, 25)
    cell = ndi.binary_dilation(nuc)                                # a one-pixel rim around the nucleus
    points, path, flags = cpp.place_points(cell, nuc)
    assert flags["skip_reason"] == "no usable cytoplasm"
    assert points == {} and path.shape == (0, 2)
    assert flags["r_n"] == pytest.approx(math.sqrt(nuc.sum() / math.pi))


def test_cell_equal_to_its_nucleus_is_skipped():
    Y, X = _grid(120, 120, 1.0)
    nuc = _disk(Y, X, 60, 60, 25)
    assert cpp.place_points(nuc, nuc)[2]["skip_reason"] == "no usable cytoplasm"


@pytest.mark.parametrize("n_nuclei", [0, 2])
def test_not_exactly_one_nucleus_is_skipped(n_nuclei):
    cell, nuc = scenario("ideal")
    if n_nuclei == 0:
        nuc = np.zeros_like(nuc)
    else:
        Y, X = _grid(200, 320, 1.0)
        nuc = nuc | _disk(Y, X, 100, 230, 12)
    points, _path, flags = cpp.place_points(cell, nuc)
    assert flags["skip_reason"] == f"does not contain exactly one nucleus (found {n_nuclei})"
    assert points == {}


def test_nucleus_outside_the_cell_is_clipped_away():
    """The nucleus is clipped to the cell: a neighbour's nucleus inside this cell's box but outside the
    cell is not counted."""
    cell, nuc = scenario("ideal")
    Y, X = _grid(200, 320, 1.0)
    other = _disk(Y, X, 66, 50, 5)
    rows, cols = np.nonzero(cell)
    assert not (other & cell).any() and rows.min() <= 61 and cols.min() <= 45
    p1, _a, f1 = cpp.place_points(cell, nuc)
    p2, _b, f2 = cpp.place_points(cell, nuc | other)
    assert p1 == p2 and f1 == f2


def test_cell_touching_the_image_border_is_skipped():
    cell, nuc = scenario("ideal")
    cut = cell[:, 60:]                                             # the cell's left end runs off the image
    points, _path, flags = cpp.place_points(cut, nuc[:, 60:])
    assert flags["skip_reason"] == "touches the image border" and points == {}


def test_cell_cut_by_the_well_wall_is_skipped():
    """Decision 4 (Herb, 2026-10-02): a cell cut by the well wall counts as touching the border."""
    cell, nuc = scenario("ideal")
    Y, X = _grid(200, 320, 1.0)
    outside_well = np.hypot(Y - 100, X - 40) > 230                 # the wall crosses the cell's far end
    assert (cell & outside_well).any()
    flags = cpp.place_points(cell & ~outside_well, nuc, border_mask=outside_well)[2]
    assert flags["skip_reason"] == "touches the image border or well wall"
    # a well wall that clears the cell by more than one pixel does not skip it
    clear = np.hypot(Y - 100, X - 160) > 140
    assert not ndi.binary_dilation(cell, structure=np.ones((3, 3), bool))[clear].any()
    assert cpp.place_points(cell, nuc, border_mask=clear)[2]["skip_reason"] is None


def test_border_mask_never_switches_off_the_image_edge_rule():
    """R0 has no exception: a well (or region) mask that runs past the image does not touch a cell the
    IMAGE cuts, and that cell must still be skipped — a border mask adds the wall, it never replaces the
    image edge."""
    cell, nuc = scenario("ideal")
    cut_c, cut_n = cell[:, 60:], nuc[:, 60:]                       # the cell's left end runs off the image
    Y, X = _grid(200, 320, 1.0)
    well_past_the_image = (np.hypot(Y - 100, X - 160) > 400)[:, 60:]
    assert not well_past_the_image.any()                           # the wall never touches the cell
    for border in (well_past_the_image, np.zeros_like(cut_c)):
        points, _path, flags = cpp.place_points(cut_c, cut_n, border_mask=border)
        assert flags["skip_reason"] == "touches the image border or well wall" and points == {}


def test_nucleus_touching_the_cell_edge():
    Y, X = _grid(200, 320, 1.0)
    cell = _ellipse(Y, X, 100, 160, 40, 130)
    nuc = _disk(Y, X, 78, 110, 22) & cell                          # pressed against the top edge
    rim = cell & ~ndi.binary_erosion(cell)
    assert (nuc & rim).any()
    points, path, flags = cpp.place_points(cell, nuc)
    _assert_valid(cell, nuc, points, flags)


def test_very_small_cell_never_crashes_and_never_acquires_a_bad_point():
    """A cell a few pixels across: whatever the rules decide, an acquired (non-failed) point obeys QC."""
    for k in (0.08, 0.1, 0.12, 0.15):
        cell, nuc = scenario("ideal", k)
        points, path, flags = cpp.place_points(cell, nuc)
        again = cpp.place_points(cell, nuc)
        assert again[0] == points and again[2] == flags
        if flags["skip_reason"]:
            assert points == {}
            continue
        for letter, rec in points.items():
            if rec["failed"]:
                continue
            if letter in ("A", "C", "D"):
                assert nuc[_pix(rec)]
            else:
                assert cell[_pix(rec)] and not nuc[_pix(rec)]
    tiny_cell = np.zeros((9, 9), bool)
    tiny_cell[2:7, 2:7] = True
    tiny_nuc = np.zeros_like(tiny_cell)
    tiny_nuc[4, 3] = True
    _p, _path, f = cpp.place_points(tiny_cell, tiny_nuc)
    assert f["skip_reason"] is None or f["skip_reason"] == "no usable cytoplasm"


@pytest.mark.parametrize("n", range(1, 8))
def test_n_points_returns_the_priority_prefix_with_fixed_positions(n):
    cell, nuc = scenario("curved")
    full = cpp.place_points(cell, nuc)[0]
    points, _path, flags = cpp.place_points(cell, nuc, cpp.PathParams(n_points=n))
    assert list(points) == list(cpp.LETTERS[:n]) and flags["n_points"] == n
    for letter, rec in points.items():
        assert (rec["row"], rec["col"]) == (full[letter]["row"], full[letter]["col"])
        assert rec["point_index"] == cpp.LETTER_INDEX[letter] == "ABCDEFG".index(letter)
        assert rec["priority"] == cpp.LETTERS.index(letter) + 1


def test_fraction_mode_quarters_the_path():
    cell, nuc = scenario("ideal")
    p, _path, f = cpp.place_points(cell, nuc, cpp.PathParams(b_mode="fraction"))
    assert [p[k]["pos"] for k in ("B", "E", "F", "G")] == pytest.approx([0.25, 0.5, 0.75, 1.0])
    assert f["b_mode_used"] == "fraction" and f["notes"] == []


def test_short_cytoplasm_falls_back_to_fraction_mode_and_fails_spacing():
    """b_offset_rn * r_n past S / 2 falls back to fraction mode (note). With the defaults that means S <= r_n,
    so S / 4 < 0.25 r_n: the R8 drop fails G, F and E. B (S/4, halfway between C and E) is KEPT although C-B
    is short (Herb, 2026-10-02: "Keep B") and the cell carries the R8 failure instead."""
    cell, nuc = _short_cytoplasm_cell()
    p, _path, f = cpp.place_points(cell, nuc)
    assert f["skip_reason"] is None
    assert f["S"] < f["r_n"]
    assert "fallback from nuclear to fraction B mode" in f["notes"] and f["b_mode_used"] == "fraction"
    assert f["failures"] == ["insufficient cytoplasm length"]
    assert p["B"]["arc_rn"] < 0.25                                    # C-B shorter than min_spacing_rn
    assert p["B"]["arc_rn"] == pytest.approx(p["E"]["arc_rn"] / 2.0)  # halfway between C and E
    assert [p[k]["failed"] for k in cpp.LETTERS] == [False, False, False, False, True, True, True]
    assert p["G"]["reasons"] == ["insufficient cytoplasm length"] and p["B"]["reasons"] == []


@pytest.mark.parametrize("n", [2, 3, 4])
def test_short_c_to_b_reports_the_failure_at_few_points_per_cell(n):
    """With Points per Cell <= 4 the dropped E-G are not returned; B is (kept, Herb), so the cell must still
    carry the R8 failure: a short C-B is never silent, though B itself is acquired."""
    cell, nuc = _short_cytoplasm_cell()
    p, _path, f = cpp.place_points(cell, nuc, cpp.PathParams(n_points=n))
    assert list(p) == list(cpp.LETTERS[:n])
    assert f["failures"] == ["insufficient cytoplasm length"]
    assert not p["B"]["failed"] and p["B"]["cell_failures"] == ["insufficient cytoplasm length"]
    a_only = cpp.place_points(cell, nuc, cpp.PathParams(n_points=1))
    assert a_only[2]["failures"] == [] and not a_only[0]["A"]["failed"]   # A alone: nothing spacing-related


def test_spacing_drop_order_and_failures_of_returned_points_only():
    cell, nuc = scenario("ideal")
    # min_spacing 3.0 r_n is wider than E-F (~2.4 r_n) AND than C-B (~1.5 r_n): G, F, E fail; B is kept (Herb)
    # and the cell carries the failure.
    p, _path, f = cpp.place_points(cell, nuc, cpp.PathParams(min_spacing_rn=3.0))
    assert [k for k in cpp.LETTERS if p[k]["failed"]] == ["E", "F", "G"]
    assert f["failures"] == ["insufficient cytoplasm length"]
    p2, _path2, f2 = cpp.place_points(cell, nuc, cpp.PathParams(min_spacing_rn=3.0, n_points=4))
    assert list(p2) == ["A", "B", "C", "D"] and f2["failures"] == ["insufficient cytoplasm length"]
    # The positions never move because of a drop: the letter still means the same place.
    assert (p2["B"]["row"], p2["B"]["col"]) == (p["B"]["row"], p["B"]["col"])
    # C-B and B-E pass (~2.1 r_n >= 2.0, B halfway to E) but E-F (~1.8 r_n) does not: G then F fail, which
    # leaves C, B, E spaced - E stays. Asking for A-D reports no failure: failures are those of the RETURNED
    # points, and C-B is long enough.
    params = dict(min_spacing_rn=2.0, b_offset_rn=2.5)
    p3, _path3, f3 = cpp.place_points(cell, nuc, cpp.PathParams(**params))
    assert [k for k in cpp.LETTERS if p3[k]["failed"]] == ["F", "G"]
    assert f3["failures"] == ["insufficient cytoplasm length"] and f3["b_mode_used"] == "nuclear"
    p4, _path4, f4 = cpp.place_points(cell, nuc, cpp.PathParams(n_points=4, **params))
    assert list(p4) == ["A", "B", "C", "D"] and f4["failures"] == []


def test_coordinates_are_in_the_input_frame():
    cell, nuc = scenario("branched")
    big_c = np.zeros((cell.shape[0] + 37, cell.shape[1] + 91), bool)
    big_n = np.zeros_like(big_c)
    big_c[37:, 91:] = cell
    big_n[37:, 91:] = nuc
    p1, path1, f1 = cpp.place_points(cell, nuc)
    p2, path2, f2 = cpp.place_points(big_c, big_n)
    for k in cpp.LETTERS:
        assert (p2[k]["row"], p2[k]["col"]) == pytest.approx((p1[k]["row"] + 37, p1[k]["col"] + 91))
    assert np.allclose(path2, path1 + [37, 91])
    assert f2["end"] == pytest.approx((f1["end"][0] + 37, f1["end"][1] + 91))


def test_params_are_validated():
    with pytest.raises(ValueError):
        cpp.PathParams(b_mode="middle")
    for n in (0, 8):
        with pytest.raises(ValueError):
            cpp.PathParams(n_points=n)
    with pytest.raises(ValueError):
        cpp.PathParams(centerline_eps=0.0)
    for bad in (-0.1, 1.1):
        with pytest.raises(ValueError):
            cpp.PathParams(body_frac=bad)
    assert cpp.PathParams().body_frac == 0.5 and cpp.VERSION == 3
    with pytest.raises(ValueError):
        cpp.place_points(np.zeros((5, 5), bool), np.zeros((5, 6), bool))
    assert cpp.place_points(np.zeros((5, 5), bool), np.zeros((5, 5), bool))[2]["skip_reason"] == "empty cell mask"


# ------------------------------------------------------------------------------------------ many cells
def _field():
    """Three cells in one field: two scenarios side by side, and a small ideal cell (with its nucleus) that
    runs off the image's right edge."""
    a_c, a_n = scenario("ideal")
    b_c, b_n = scenario("curved")
    c_c, c_n = scenario("ideal", 0.5)
    H, W = 400, 760
    lab = np.zeros((H, W), np.int32)
    nucm = np.zeros((H, W), bool)
    lab[20:220, 10:330][a_c] = 1
    nucm[20:220, 10:330] |= a_n
    lab[30:290, 340:720][b_c] = 2
    nucm[30:290, 340:720] |= b_n
    lab[295:395, 640:760][c_c[:, :120]] = 3
    nucm[295:395, 640:760] |= c_n[:, :120]
    return lab, nucm


def test_batch_matches_place_points_and_writes_the_csv(tmp_path):
    lab, nucm = _field()
    items = cpp.items_from_labels(lab, nucm)
    placements = cpp.place_cells(items, image_shape=lab.shape)
    by_id = {pl.cell_id: pl for pl in placements}
    for cid in (1, 2):
        p, path, f = cpp.place_points(lab == cid, nucm & (lab == cid))
        assert {k: (v["row"], v["col"]) for k, v in by_id[cid].points.items()} == \
            {k: (v["row"], v["col"]) for k, v in p.items()}
        assert np.allclose(by_id[cid].path, path) and by_id[cid].flags == f
    assert by_id[3].flags["skip_reason"] == "touches the image border"
    rows = cpp.place_points_batch(items, image_shape=lab.shape)
    assert len(rows) == 14 and [r["label"] for r in rows[:7]] == list(cpp.LETTERS)
    assert all(r["cell_id"] in (1, 2) for r in rows)
    out = cpp.write_points_csv(rows, str(tmp_path / "points.csv"))
    with open(out, newline="", encoding="utf-8") as fh:
        back = list(csv.DictReader(fh))
    assert list(back[0]) == list(cpp.CSV_COLUMNS) and len(back) == 14
    assert back[0]["pos"] == "" and back[3]["pos"] == "" and float(back[6]["pos"]) == pytest.approx(1.0)
    assert float(back[1]["row"]) == pytest.approx(rows[1]["row"], abs=1e-4)
    assert back[0]["failed"] == "0"


def test_batch_keeps_every_cell_and_its_skip_reason_in_the_cell_table(tmp_path):
    """R0 "skip the cell and record the reason": the per-point rows cannot hold a skipped cell, so the
    batch also yields one row per CELL — skipped ones with their reason — from the same placement pass."""
    lab, nucm = _field()
    items = cpp.items_from_labels(lab, nucm)
    cells: list = []
    rows = cpp.place_points_batch(items, image_shape=lab.shape, cells=cells)
    assert len(rows) == 14                                         # the per-point contract is unchanged
    by_id = {r["cell_id"]: r for r in cells}
    assert sorted(by_id) == [1, 2, 3]
    assert by_id[3]["skip_reason"] == "touches the image border" and by_id[3]["n_points"] == 0
    for cid in (1, 2):
        assert by_id[cid]["skip_reason"] is None and by_id[cid]["n_points"] == 7
        assert by_id[cid]["S_px"] > 0 and by_id[cid]["end_row"] is not None
    placements = cpp.place_cells(items, image_shape=lab.shape)
    assert cpp.cell_rows(placements) == cells
    pl2 = {pl.cell_id: pl for pl in placements}[2]
    assert (by_id[2]["end_row"], by_id[2]["end_col"]) == pl2.flags["end"]
    assert by_id[2]["notes"] == pl2.flags["notes"] and by_id[2]["r_n_px"] == pl2.flags["r_n"]
    out = cpp.write_cells_csv(cells, str(tmp_path / "cells.csv"))
    with open(out, newline="", encoding="utf-8") as fh:
        back = list(csv.DictReader(fh))
    assert list(back[0]) == list(cpp.CELL_CSV_COLUMNS) and len(back) == 3
    skipped = [r for r in back if r["skip_reason"]]
    assert [(r["cell_id"], r["skip_reason"], r["n_points"]) for r in skipped] == [
        ("3", "touches the image border", "0")]


def test_batch_border_crop_and_crop_edge_rule():
    lab, nucm = _field()
    wall = np.zeros(lab.shape, bool)
    wall[:, 295:340] = True                                        # a "well wall" across cell 1's far end
    items = cpp.items_from_labels(lab, nucm, border_mask=wall)
    flags = {pl.cell_id: pl.flags["skip_reason"] for pl in cpp.place_cells(items)}
    assert flags[1] == "touches the image border or well wall"
    assert flags[2] is None
    # Cell 3 runs off the image's right edge, which the wall does not reach: the image edge still counts,
    # from the padded crop's own edge (no image shape) and from the image shape alike.
    assert flags[3] == "touches the image border or well wall"
    with_shape = {pl.cell_id: pl.flags["skip_reason"] for pl in cpp.place_cells(items, image_shape=lab.shape)}
    assert with_shape == flags
    # A border crop that is all False (a well bigger than the image) never lets the image-cut cell through.
    none_wall = cpp.items_from_labels(lab, nucm, border_mask=np.zeros(lab.shape, bool))
    flags = {pl.cell_id: pl.flags["skip_reason"] for pl in cpp.place_cells(none_wall)}
    assert flags == {1: None, 2: None, 3: "touches the image border or well wall"}
    # No border crop and no image shape: a padded crop's own edge is the field's edge.
    plain = cpp.items_from_labels(lab, nucm)
    flags = {pl.cell_id: pl.flags["skip_reason"] for pl in cpp.place_cells([it[:4] for it in plain])}
    assert flags == {1: None, 2: None, 3: "touches the image border"}


def test_qc_overlay_writes_a_png_of_the_field(tmp_path):
    pytest.importorskip("matplotlib")
    lab, nucm = _field()
    params = cpp.PathParams(min_spacing_rn=3.0)                    # failed points -> X markers
    placements = cpp.place_cells(cpp.items_from_labels(lab, nucm), params, image_shape=lab.shape)
    out = cpp.render_qc_overlay((lab > 0).astype(float) + nucm, placements, str(tmp_path / "qc.png"),
                                title="synthetic field")
    import matplotlib.image as mpimg
    img = mpimg.imread(out)
    assert img.shape[:2] == lab.shape
    texts = [cpp._flag_text(pl) for pl in placements]
    assert any("FAIL insufficient cytoplasm length" in t for t in texts)
    assert any("skipped: touches the image border" in t for t in texts)


# ------------------------------------------------------------------------------------------ no units
def test_module_references_no_physical_units_or_pixel_size():
    """Placement never depends on a physical scale: the module names none and takes none as an argument."""
    src = open(cpp.__file__, encoding="utf-8").read()
    forbidden = [r"(?i)\bum\b", r"(?i)\w_um\b", r"(?i)\bum_\w", r"(?i)micron", "µm", "μm", r"(?i)pixel_size",
                 r"(?i)px_um", r"(?i)um_per_px", r"(?i)measurement_scale", r"(?i)\bnm\b", r"(?i)\bmm\b",
                 r"(?i)objective", r"(?i)magnification"]
    hits = [(pat, m.group(0)) for pat in forbidden for m in re.finditer(pat, src)]
    assert hits == []
    import inspect
    for fn in (cpp.place_points, cpp.place_cells, cpp.place_points_batch, cpp.items_from_labels):
        names = " ".join(inspect.signature(fn).parameters)
        assert not re.search(r"(?i)scale|um|micron|pixel|spacing", names.replace("image_shape", "")), names
    assert "um" not in " ".join(f.name for f in cpp.PathParams.__dataclass_fields__.values()).split("_")
