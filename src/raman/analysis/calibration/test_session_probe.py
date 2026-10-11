import numpy as np

from raman.analysis.calibration import session_probe as sp


def _arms():
    """Two co-primary arms over 6 cells. Cell 30 is non-finite in the PREPROCESSED arm only,
    cell 50 in the RAW arm only — DISTINCT ids, so a report that confused the two arms cannot
    pass by symmetry."""
    ids = np.array([10, 20, 30, 40, 50, 60])
    pre = np.ones((6, 3))
    raw = np.ones((6, 3))
    pre[2, 1] = np.nan          # id 30
    raw[4, 0] = np.inf          # id 50
    return pre, raw, ids


def test_shared_row_intersection_names_the_cells_each_arm_loses():
    pre, raw, ids = _arms()
    cost = sp.shared_row_intersection(pre, raw, ids)
    assert cost["n_rows"] == 6
    assert cost["n_finite_preprocessed"] == 5 and cost["n_finite_raw"] == 5
    assert cost["n_intersect"] == 4
    # The COST of intersecting: rows an arm would have kept on its own and now loses.
    assert cost["dropped_from_preprocessed_ids"] == [50]
    assert cost["dropped_from_raw_ids"] == [30]
    assert cost["n_dropped_by_intersection"] == 2
    assert cost["non_finite_in_both_ids"] == []


def test_shared_row_intersection_is_free_when_both_arms_are_fully_finite():
    """The result that decides whether mutation M1 has a real-data fixture at all: with nothing
    non-finite, intersecting costs nothing and no id is named."""
    ids = np.array([1, 2, 3])
    cost = sp.shared_row_intersection(np.ones((3, 4)), np.ones((3, 4)), ids)
    assert cost["n_intersect"] == 3 and cost["n_dropped_by_intersection"] == 0
    assert cost["dropped_from_preprocessed_ids"] == []
    assert cost["dropped_from_raw_ids"] == []


def test_a_row_non_finite_in_both_arms_is_not_counted_as_an_intersection_cost():
    """It was already gone from each arm separately, so charging it to the intersection would
    overstate what the shared-row rule costs."""
    ids = np.array([7, 8])
    pre = np.array([[np.nan, 1.0], [1.0, 1.0]])
    raw = np.array([[np.nan, 1.0], [1.0, 1.0]])
    cost = sp.shared_row_intersection(pre, raw, ids)
    assert cost["n_dropped_by_intersection"] == 0
    assert cost["non_finite_in_both_ids"] == [7]


def test_raw_availability_reports_a_present_per_point_raw_layer():
    built = {"spectra_raw": np.ones((2, 5)), "wn_raw": np.arange(5.0),
             "point_spectra_raw": {1: {0: np.ones(5), 1: np.ones(5)}, 2: {0: np.ones(5)}}}
    got = sp.raw_availability(built)
    assert got["has_point_spectra_raw"] is True
    assert got["n_cells_with_raw_points"] == 2
    assert got["n_raw_points"] == 3
    assert got["has_spectra_raw"] is True and got["n_wn_raw"] == 5


def test_raw_availability_distinguishes_an_empty_layer_from_a_missing_one():
    """A legacy/rehydrated art carries the KEY with an empty dict. 'present but empty' and 'absent'
    both mean no raw co-primary arm is constructible, and both must be visible as such rather than
    one of them reading as available."""
    empty = sp.raw_availability({"spectra_raw": np.ones((2, 3)), "wn_raw": np.arange(3.0),
                                 "point_spectra_raw": {}})
    absent = sp.raw_availability({})
    assert empty["has_point_spectra_raw"] is False and empty["n_cells_with_raw_points"] == 0
    assert empty["has_spectra_raw"] is True
    assert absent["has_point_spectra_raw"] is False and absent["has_spectra_raw"] is False
    assert absent["n_wn_raw"] == 0


def _ellipse(cx, cy, ax, ay, n=72):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return [[float(cx + ax * np.cos(a)), float(cy + ay * np.sin(a))] for a in t]


def test_the_probe_uses_recorded_positions_and_never_replays_an_a_to_g_cell():
    """Review 2026-10-02: the probe replayed EVERY point with the old spread sampler and ignored the XY the
    export recorded, so on an A–G session it labelled points where the laser never went (real Well A1: every
    point moved, median 67 px; 41 % relabelled). Geometry here is plumbing, not a scientific value."""
    from raman.imaging import cell_sampling as cs
    cells = [{"id": 1, "x": 100.0, "y": 100.0, "outline": _ellipse(100, 100, 45, 18)},
             {"id": 2, "x": 200.0, "y": 100.0, "outline": _ellipse(200, 100, 30, 14)}]
    record = {"designs": {"k": {"design": "geodesic_A_to_G/2", "layout": "geodesic_A_to_G"}},
              "by_cell": {"1": "k"}}
    z = np.zeros(3)
    spectra = {1: {0: z, 6: z}, 2: {0: z, 1: z}}
    spread2 = [tuple(map(float, p)) for p in cs.points_for_outline(cells[1]["outline"], (200.0, 100.0), 2)]

    def run(sample_points, display):
        return sp.probe_point_positions([dict(c) for c in cells], spectra, sample_points, display, None)

    got = run({1: {0: (5.0, 6.0), 6: (7.0, 8.0)}}, {"exported_point_layout": record})
    assert got.positions[(1, 0)] == (5.0, 6.0) and got.positions[(1, 6)] == (7.0, 8.0)
    assert [got.positions[(2, s)] for s in (0, 1)] == spread2, "an unrecorded spread cell replays as before"
    got = run(None, {"exported_point_layout": record})
    assert (1, 0) not in got.positions and (1, 6) not in got.positions and got.refused_layout_ids == [1]
    assert [got.positions[(2, s)] for s in (0, 1)] == spread2
    # the control: a bundle with no layout record (every session before 2026-10-02) replays cell 1 too
    got = run(None, {})
    assert (1, 0) in got.positions and got.refused_layout_ids == []
