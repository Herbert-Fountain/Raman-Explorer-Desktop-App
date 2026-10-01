"""Tests for point_positions — where each acquired Raman point is, and how well that is known.

Three kinds of answer, kept apart and labelled: RECORDED (the export wrote the pixel down), RECOMPUTED
(the acquisition plan replayed on the same cell, which reproduces the exact pixels) and REFUSED (the
segmentation moved since the export, so a replay would relocate every point without saying so).
"""
import numpy as np

from raman.analysis import point_positions as pp
from raman.core.sample_pts_cache import seg_signature
from raman.targeting.targeting_common import _sample_points_for_cell


def _cell(cid, cx, cy, r=18.0):
    th = np.linspace(0.0, 2.0 * np.pi, 33, endpoint=False)
    return {"id": int(cid), "x": float(cx), "y": float(cy), "area_px": 900.0,
            "outline": [(cx + r * np.cos(t), cy + r * np.sin(t)) for t in th]}


def _psp(cids, n):
    return {int(c): {int(s): np.zeros(4) for s in range(n)} for c in cids}


def test_recorded_positions_are_used_verbatim_and_labelled_recorded():
    rec = {1: {0: (10.0, 20.0), 1: (11.0, 21.0)}}
    got = pp.resolve_point_positions(point_spectra=_psp([1], 2), recorded=rec,
                                     mosaic_cells=[_cell(1, 100.0, 100.0)])
    assert got.positions == {1: {0: (10.0, 20.0), 1: (11.0, 21.0)}}
    assert got.sources == {1: "recorded"}
    assert got.n_recorded == 1 and got.n_recomputed == 0 and got.refused == ""
    assert "recorded" in got.note()


def test_a_round_with_no_recorded_positions_replays_the_plan_exactly():
    """The replay must reproduce the planner, not approximate it: same function, same N, same cell."""
    cells = [_cell(1, 100.0, 100.0), _cell(2, 300.0, 240.0)]
    got = pp.resolve_point_positions(point_spectra=_psp([1, 2], 7), recorded={},
                                     mosaic_cells=cells, band_npts={4: 7},
                                     cell_band={1: 4, 2: 4},
                                     exported_seg_signature=seg_signature(cells))
    assert got.sources == {1: "recomputed", 2: "recomputed"}
    for c in cells:
        want = _sample_points_for_cell(c, 7)
        assert got.positions[c["id"]] == {k: (float(x), float(y)) for k, (x, y) in enumerate(want)}
    assert got.n_guessed_count == 0, "band_npts was recorded, so no count was guessed"
    assert got.refused == ""


def test_a_resegmentation_since_the_export_refuses_the_replay_rather_than_moving_the_points():
    cells = [_cell(1, 100.0, 100.0)]
    stale = seg_signature([_cell(1, 107.0, 100.0)])           # the segmentation the export saw
    got = pp.resolve_point_positions(point_spectra=_psp([1], 7), recorded={}, mosaic_cells=cells,
                                     band_npts={4: 7}, cell_band={1: 4},
                                     exported_seg_signature=stale)
    assert got.positions == {}, "points were replayed against a segmentation that has changed"
    assert "segmentation has changed" in got.refused
    # THE CONTROL: the identical call with the matching signature does place them.
    ok = pp.resolve_point_positions(point_spectra=_psp([1], 7), recorded={}, mosaic_cells=cells,
                                    band_npts={4: 7}, cell_band={1: 4},
                                    exported_seg_signature=seg_signature(cells))
    assert set(ok.positions) == {1} and ok.refused == ""


def test_a_session_with_no_stamped_segmentation_replays_but_says_it_cannot_rule_one_out():
    cells = [_cell(1, 100.0, 100.0)]
    got = pp.resolve_point_positions(point_spectra=_psp([1], 7), recorded={}, mosaic_cells=cells,
                                     band_npts={4: 7}, cell_band={1: 4})
    assert set(got.positions) == {1}
    assert "cannot be ruled out" in got.refused


def test_an_unrecorded_points_per_cell_is_counted_as_guessed():
    """With no band_npts the count comes from the surviving spectra, which is the one path that can be
    wrong WITHOUT a flag of its own — so it gets counted here and shown."""
    cells = [_cell(1, 100.0, 100.0)]
    got = pp.resolve_point_positions(point_spectra=_psp([1], 6), recorded={}, mosaic_cells=cells,
                                     exported_seg_signature=seg_signature(cells))
    assert got.n_guessed_count == 1
    assert "unrecorded points-per-cell" in got.note()


def test_a_partly_recorded_cell_is_replayed_rather_than_half_placed():
    """A cell whose recorded map covers only some of its points cannot be mixed with a replay of the
    others (two different position sources in one cell), so the whole cell is replayed."""
    cells = [_cell(1, 100.0, 100.0)]
    got = pp.resolve_point_positions(point_spectra=_psp([1], 4), recorded={1: {0: (1.0, 2.0)}},
                                     mosaic_cells=cells, band_npts={4: 4}, cell_band={1: 4},
                                     exported_seg_signature=seg_signature(cells))
    assert got.sources == {1: "recomputed"}
    assert got.positions[1][0] != (1.0, 2.0)


def test_with_no_segmentation_at_all_nothing_is_placed_and_it_says_so():
    got = pp.resolve_point_positions(point_spectra=_psp([1], 4), recorded={}, mosaic_cells=[])
    assert got.positions == {} and "no segmentation" in got.refused
    assert "No point positions" not in got.note()          # the note still reports the refusal
    empty = pp.resolve_point_positions(point_spectra={}, recorded={})
    assert empty.note().startswith("No point positions")


def test_the_accuracy_note_names_the_planned_vs_actual_gap_and_the_fit_rms():
    txt = pp.position_accuracy_note(fit_rms_um=3.2, um_per_px=0.93)
    assert "PLANNED" in txt and "3.2 µm RMS" in txt and "3.4 px" in txt
    assert "measured" in txt
    # No measured fit → the accepted export maximum, named as a bound rather than a measurement.
    bound = pp.position_accuracy_note()
    assert "accepted up to" in bound and "5.0 µm RMS" in bound
    assert "1.3 µm laser spot" in bound


def test_a_resegmentation_is_reported_even_when_every_position_was_recorded():
    """The guard used to be unreachable on the recorded path: the early return fired first, so a
    session whose segmentation had moved since the export said "positions the export recorded" with no
    caveat at all. The recorded pixels ARE where the laser went, so they are still used — but the cell
    outlines they are drawn over are not the ones they were planned in, and the app holds the proof."""
    cells = [_cell(1, 100.0, 100.0)]
    stale = seg_signature([_cell(1, 160.0, 100.0)])           # the segmentation the export stamped
    rec = {1: {0: (10.0, 20.0), 1: (11.0, 21.0)}}
    got = pp.resolve_point_positions(point_spectra=_psp([1], 2), recorded=rec, mosaic_cells=cells,
                                     exported_seg_signature=stale)
    assert got.positions == {1: {0: (10.0, 20.0), 1: (11.0, 21.0)}}
    assert got.sources == {1: "recorded"}
    assert got.seg_changed is True
    assert "segmentation has changed" in got.refused
    assert "segmentation has changed" in got.note()
    # THE CONTROL: the identical call with the MATCHING signature says nothing of the kind.
    ok = pp.resolve_point_positions(point_spectra=_psp([1], 2), recorded=rec, mosaic_cells=cells,
                                    exported_seg_signature=seg_signature(cells))
    assert ok.positions == got.positions
    assert ok.seg_changed is False and ok.refused == ""


def test_the_note_counts_only_the_cells_the_view_actually_draws():
    """The standing note appends this note() beside counts that a chosen well scopes, so an unscoped
    count put two different populations in one sentence ("1 cell shown ... Positions: 3 cell(s)")."""
    cells = [_cell(1, 100.0, 100.0), _cell(2, 300.0, 100.0), _cell(3, 500.0, 100.0)]
    rec = {c: {0: (10.0 * c, 20.0), 1: (11.0 * c, 21.0)} for c in (1, 2, 3)}
    got = pp.resolve_point_positions(point_spectra=_psp([1, 2, 3], 2), recorded=rec,
                                     mosaic_cells=cells)
    assert "3 cell(s) at positions the export recorded" in got.note()
    one = got.scoped([2])
    assert set(one.positions) == {2} and set(one.sources) == {2}
    assert "1 cell(s) at positions the export recorded" in one.note()
    assert "3 cell(s)" not in one.note()


def test_a_scoped_refusal_counts_only_the_scoped_cells():
    """The refusal sentence carries a count too, so it has to be re-derived for the drawn scope rather
    than frozen at resolve time."""
    cells = [_cell(1, 100.0, 100.0), _cell(2, 300.0, 100.0)]
    stale = seg_signature([_cell(1, 160.0, 100.0)])
    got = pp.resolve_point_positions(point_spectra=_psp([1, 2], 7), recorded={},
                                     mosaic_cells=cells, band_npts={4: 7},
                                     cell_band={1: 4, 2: 4}, exported_seg_signature=stale)
    assert "2 cell(s)" in got.refused
    assert "1 cell(s)" in got.scoped([1]).refused
    assert got.scoped([]).refused == "", "a refusal was reported for a view with no cells in it"
