"""Arranging wells into a figure: the grid, one shared brightness, the gate drawn where the cells
are, a scale bar that refuses to be invented, and an export that streams.

The design is ``docs/superpowers/specs/2026-07-27-cross-well-results-design.md`` Phase 3. Four of
these tests guard something a screenshot could not catch and an assertion on state could not either:
that the display range really is the same object for every panel, that the dots agree with the table
printed beside them, that a bar is refused rather than guessed, and that the export holds ONE full
resolution frame at a time rather than twenty four.
"""
import gc
import io
import json
import os
import weakref
import zipfile

import numpy as np
import pytest
import tifffile

from raman.session import figure_board as fb
from raman.session.well_gate import gate_wells


# --- fixtures ---------------------------------------------------------------------------------------

def _rec(well_id, fl, *, excluded=None, x=None, y=None, area=None, capture_id="",
         full_shape=(1000, 800), thumb=(100, 80), um_per_px=None, cell_id=None):
    """A view record as :func:`raman.session.well_view.read_view_record` hands one back.

    Every column takes a DISTINCT value per cell where it can, so a crossed binding (x read as y, one
    cell's reading attached to another's position) cannot pass by coincidence.
    """
    fl = np.asarray(fl, dtype=float)
    n = fl.size
    out = {
        "well_id": well_id,
        "capture_id": capture_id,
        "fl": fl,
        "fl_raw": fl * 2.0,
        "x": np.asarray(x if x is not None else np.arange(n) * 100.0 + 1.0, dtype=float),
        "y": np.asarray(y if y is not None else np.arange(n) * 10.0 + 7.0, dtype=float),
        "area_px": np.asarray(area if area is not None else np.full(n, 314.159), dtype=float),
        "cell_id": np.asarray(cell_id if cell_id is not None else np.arange(1, n + 1)),
        "excluded": np.asarray(excluded if excluded is not None else np.zeros(n), dtype=np.int8),
        "bf": np.zeros(thumb, dtype=np.float32),
        "full_shape": np.asarray(full_shape, dtype=np.int64),
    }
    if um_per_px is not None:
        out["um_per_px"] = np.array(float(um_per_px))
    return out


# --- the grid ---------------------------------------------------------------------------------------

def test_a_grid_that_is_not_exactly_filled_leaves_the_trailing_cells_empty():
    """Five wells in a two by three grid. The sixth cell has no panel, and the layout SAYS which one
    rather than leaving the caller to work it out. A caller that inferred it would get a full grid
    right and this case wrong, which is the only case where it matters."""
    lay = fb.layout_board(["A1", "A2", "A3", "A4", "A5"], rows=2, cols=3)
    assert [(p.well_id, p.row, p.col) for p in lay.panels] == [
        ("A1", 0, 0), ("A2", 0, 1), ("A3", 0, 2), ("A4", 1, 0), ("A5", 1, 1)]
    assert lay.empty == ((1, 2),)
    assert lay.panel_at(1, 2) is None
    assert lay.panel_at(1, 1).well_id == "A5"


def test_a_grid_too_small_for_the_wells_is_refused_rather_than_truncated():
    """Silently dropping the last panels makes a figure that is missing wells the operator chose, and
    nothing on the figure would say so."""
    with pytest.raises(ValueError) as exc:
        fb.layout_board(["A1", "A2", "A3", "A4", "A5"], rows=2, cols=2)
    assert "dropped" in str(exc.value)


def test_the_missing_dimension_is_derived_from_the_one_given():
    assert (fb.layout_board(list("abcdefg"), cols=3).rows, 3) == (3, 3)
    assert fb.layout_board(list("abcdefg"), rows=2).cols == 4


def test_the_same_well_twice_is_refused():
    """Two panels of one well would double that well's cells in anything the per cell export pools."""
    with pytest.raises(ValueError) as exc:
        fb.layout_board(["A1", "A2", "A1"])
    assert "A1" in str(exc.value)


def test_an_empty_board_is_not_a_crash():
    lay = fb.layout_board([])
    assert lay.panels == () and lay.empty == ()


def test_reordering_moves_a_panel_and_pushes_the_others_along():
    """A move, not a swap. Dragging the last panel to the front is what a figure author means by
    reordering; a swap would put A1 at the end and change two things when one was asked for."""
    order = ["A1", "A2", "A3", "A4"]
    assert fb.move_panel(order, 3, 0) == ["A4", "A1", "A2", "A3"]
    assert fb.move_panel(order, 0, 2) == ["A2", "A3", "A1", "A4"]
    assert order == ["A1", "A2", "A3", "A4"], "the caller's list was mutated under it"


def test_a_reorder_lands_in_the_grid_it_was_asked_for():
    """The reorder is a list operation and the layout is a function of the list, so the two have to be
    checked together or a panel could move in the order and not on the board."""
    lay = fb.layout_board(fb.move_panel(["A1", "A2", "A3", "A4"], 3, 0), rows=2, cols=2)
    assert [(p.well_id, p.row, p.col) for p in lay.panels] == [
        ("A4", 0, 0), ("A1", 0, 1), ("A2", 1, 0), ("A3", 1, 1)]


def test_reordering_out_of_range_is_refused():
    with pytest.raises(IndexError):
        fb.move_panel(["A1", "A2"], 5, 0)
    with pytest.raises(IndexError):
        fb.move_panel(["A1", "A2"], 0, 9)


# --- one display range ---------------------------------------------------------------------------------

def test_the_shared_range_is_the_same_for_every_panel():
    """THE point of the whole feature. Per panel auto scaling makes identical wells look different and
    different wells look identical, so every panel must map its pixels between the same two numbers.

    The three panels have deliberately different brightness, so a per panel range would give three
    different answers and this assertion would be the thing that noticed.
    """
    dim = np.full((40, 40), 100.0, np.float32)
    mid = np.full((40, 40), 1000.0, np.float32)
    bright = np.full((40, 40), 9000.0, np.float32)
    shared = fb.pooled_display_range([dim, mid, bright], percentiles=(0.0, 100.0))
    per_panel = fb.panel_display_ranges(["A1", "A2", "A3"], shared)
    assert {(r.low, r.high) for r in per_panel.values()} == {(100.0, 9000.0)}, (
        "the panels are not on one range")
    assert all(r.shared for r in per_panel.values())
    assert shared.n_panels == 3


def test_the_shared_range_is_pooled_over_the_panels_shown_not_over_one_of_them():
    """Dropping a panel from the board must move the range, or "computed from the panels shown" is
    not what is happening."""
    a = np.full((10, 10), 5.0, np.float32)
    b = np.full((10, 10), 500.0, np.float32)
    both = fb.pooled_display_range([a, b], percentiles=(0.0, 100.0))
    just_a = fb.pooled_display_range([a], percentiles=(0.0, 100.0))
    assert (both.low, both.high) == (5.0, 500.0)
    assert (just_a.low, just_a.high) == (5.0, 5.0)


@pytest.mark.parametrize("seed", [0, 1, 2, 3])
@pytest.mark.parametrize("percentiles", [(0.5, 99.5), (25.0, 75.0)])
def test_the_pooled_percentile_agrees_with_numpy_on_the_pooled_array(seed, percentiles):
    """The histogram exists so a plate of full resolution panels can be ranged without pooling their
    pixels. It has to give the same answer pooling them would, and the tolerance is a QUARTER of the
    reported resolution rather than a whole one, because a whole one is satisfied by simply naming the
    bin and would not notice the within bin interpolation being deleted.

    256 bins, not the 65536 the module defaults to. That is deliberate and it is the honest form of
    the claim: 160000 pooled values across 65536 bins is two per bin, and out in a 99.5th percentile
    tail a histogram genuinely cannot resolve where between two measured values ``np.percentile``
    would interpolate. Populate the bins and it can, to a fortieth of one. Several seeds, because a
    single one passing this tolerance can be luck.
    """
    rng = np.random.default_rng(seed)
    panels = [rng.normal(1000, 120, (200, 200)).astype(np.float32) for _ in range(4)]
    got = fb.pooled_display_range(panels, percentiles=percentiles, bins=256)
    pool = np.concatenate([p.ravel() for p in panels]).astype(np.float64)
    assert got.n_values == pool.size
    assert got.low == pytest.approx(np.percentile(pool, percentiles[0]), abs=0.25 * got.resolution)
    assert got.high == pytest.approx(np.percentile(pool, percentiles[1]), abs=0.25 * got.resolution)


def test_the_pooled_range_never_reaches_outside_the_pixels_it_ranged():
    """The property that holds at any bin count and any distribution, tails included: a display range
    is a cut through the data and must not sit beyond it."""
    rng = np.random.default_rng(11)
    panels = [rng.lognormal(6.0, 0.8, (150, 150)).astype(np.float32) for _ in range(3)]
    pool = np.concatenate([p.ravel() for p in panels]).astype(np.float64)
    got = fb.pooled_display_range(panels)
    assert pool.min() <= got.low < got.high <= pool.max()
    assert got.n_values == pool.size


def test_the_range_never_pools_the_pixels_it_ranges():
    """Peak residency, the same property the export has to have. Ranging four panels must never hold
    more than one of them plus the histogram, or a plate of full resolution frames cannot be ranged
    at all."""
    live = {"n": 0, "peak": 0}

    def _dropped():
        live["n"] -= 1

    def _panels():
        for _ in range(4):
            arr = np.linspace(0, 1000, 40 * 40, dtype=np.float32).reshape(40, 40)
            live["n"] += 1
            live["peak"] = max(live["peak"], live["n"])
            weakref.finalize(arr, _dropped)
            yield arr

    fb.pooled_display_range(_panels)
    gc.collect()
    assert live["peak"] == 1, f"{live['peak']} panels were resident at once"


def test_a_generator_would_be_silently_empty_on_the_second_pass_so_a_callable_is_required():
    """The percentile is two passes. Handing in a bare generator is the mistake this guards: the first
    pass would consume it and the second would see nothing, and the range would come back as a
    plausible number computed from no pixels at all."""
    panels = [np.full((8, 8), 3.0, np.float32), np.full((8, 8), 30.0, np.float32)]
    by_callable = fb.pooled_display_range(lambda: iter(panels), percentiles=(0.0, 100.0))
    by_sequence = fb.pooled_display_range(panels, percentiles=(0.0, 100.0))
    assert (by_callable.low, by_callable.high) == (by_sequence.low, by_sequence.high) == (3.0, 30.0)
    assert by_callable.n_values == 128


def test_the_board_takes_its_range_from_the_records_fluorescence_thumbnails():
    """One entry point for the board, so the "fl_image is (C, h, w), channels FIRST" contract is read
    in one place instead of in a widget. Two channels with deliberately different brightness, so
    reading the wrong axis or the wrong channel cannot pass."""
    rec = _rec("A1", [1.0])
    rec["fl_image"] = np.stack([np.full((10, 8), 100.0, np.float32),
                                np.full((10, 8), 900.0, np.float32)])
    assert fb.record_pixels(rec, 0).mean() == pytest.approx(100.0)
    assert fb.record_pixels(rec, 1).mean() == pytest.approx(900.0)
    assert fb.board_display_range([rec], percentiles=(0.0, 100.0)).low == pytest.approx(100.0)
    assert fb.board_display_range([rec], channel=1,
                                  percentiles=(0.0, 100.0)).low == pytest.approx(900.0)


def test_a_channel_a_record_does_not_carry_is_not_substituted_with_another():
    rec = _rec("A1", [1.0])
    rec["fl_image"] = np.full((1, 4, 4), 7.0, np.float32)
    assert fb.record_pixels(rec, 3) is None
    assert fb.record_pixels(_rec("A1", [1.0])) is None, "a well with no fluorescence returned pixels"


def test_a_well_with_no_fluorescence_is_still_a_panel_and_still_sets_no_brightness():
    """It is on the board so the operator can see it, which is why it counts as a panel. It has
    nothing to say about brightness, which is why it must not drag the range towards zero."""
    lit = _rec("A1", [1.0])
    lit["fl_image"] = np.full((1, 6, 6), 500.0, np.float32)
    got = fb.board_display_range([lit, _rec("A2", [1.0])], percentiles=(0.0, 100.0))
    assert (got.low, got.high) == (500.0, 500.0)
    assert got.n_panels == 2 and got.n_values == 36


def test_a_panel_that_deviates_from_the_shared_range_is_labelled():
    """Deviating is allowed. Deviating silently is not: a panel brighter than its neighbours for a
    reason the reader cannot see is exactly the error one shared range exists to prevent."""
    shared = fb.pooled_display_range([np.linspace(1.0, 100.0, 64, dtype=np.float32)],
                                     percentiles=(0.0, 100.0))
    ranges = fb.panel_display_ranges(["A1", "A2"], shared, overrides={"A2": (0.0, 5.0)})
    assert ranges["A1"].shared is True and ranges["A1"].note == ""
    assert ranges["A2"].shared is False
    assert (ranges["A2"].low, ranges["A2"].high) == (0.0, 5.0)
    assert ranges["A2"].note, "a deviating panel carries no sentence for the figure to print"


def test_an_override_for_a_well_that_is_not_on_the_board_is_refused():
    """A stale override left behind by a reorder would otherwise do nothing at all, quietly."""
    shared = fb.pooled_display_range([np.full((4, 4), 1.0, np.float32)])
    with pytest.raises(ValueError):
        fb.panel_display_ranges(["A1"], shared, overrides={"B4": (0.0, 1.0)})


def test_an_override_that_does_not_rise_is_refused():
    shared = fb.pooled_display_range([np.full((4, 4), 1.0, np.float32)])
    with pytest.raises(ValueError):
        fb.panel_display_ranges(["A1"], shared, overrides={"A1": (9.0, 9.0)})


def test_a_panels_own_range_is_one_a_renderer_will_actually_use():
    """An override is a range the operator TYPED, so no pixel count went into it. Requiring one made
    every override unusable, and the only consumer gates on exactly that, so it silently fell through
    to its own automatic stretch while the panel went on printing the range that was typed."""
    shared = fb.pooled_display_range([np.linspace(0.0, 1000.0, 64, dtype=np.float32)])
    ranges = fb.panel_display_ranges(["A1", "A2"], shared, overrides={"A2": (100.0, 120.0)})
    assert ranges["A2"].usable is True, "the override is not a range anything will draw at"
    assert (ranges["A2"].low, ranges["A2"].high) == (100.0, 120.0)
    assert ranges["A1"].usable is True and ranges["A1"].shared is True


def test_panels_with_no_pixels_report_no_range_rather_than_zero_to_zero():
    empty = fb.pooled_display_range([np.full((4, 4), np.nan, np.float32)])
    assert empty.usable is False
    assert empty.note, "a board with nothing to show says nothing about why"


def test_a_flat_panel_says_so_instead_of_handing_back_a_zero_width_range():
    flat = fb.pooled_display_range([np.full((4, 4), 42.0, np.float32)])
    assert (flat.low, flat.high) == (42.0, 42.0)
    assert flat.usable is False, "a renderer would divide by a zero span"
    assert flat.note


def test_percentiles_that_do_not_rise_are_refused():
    with pytest.raises(ValueError):
        fb.pooled_display_range([np.zeros((4, 4), np.float32)], percentiles=(99.0, 1.0))


# --- the gate, drawn where the cells are ----------------------------------------------------------------

def test_the_overlay_calls_agree_with_well_gate_on_the_same_data():
    """The picture and the number must not come from two computations. Compared against
    ``gate_wells`` itself rather than against hand counted numbers, because the point is agreement
    with the ONE implementation, not agreement with this test's arithmetic."""
    rec = _rec("A1", [10.0, 20.0, np.nan, 90.0, 50.0, 200.0], excluded=[0, 0, 0, 0, 1, 0])
    ov = fb.gate_overlay(rec, threshold=25.0)
    want = gate_wells([rec], threshold=25.0)["wells"][0]
    assert int(ov.positive.sum()) == want["n_positive"]
    assert int((ov.measured & ~ov.positive).sum()) == want["n_negative"]
    assert int((~ov.measured).sum()) == want["n_unmeasured"]
    assert ov.cell_id.size == want["n_cells"] - want["n_excluded"]
    assert ov.counts == want, "the overlay carries its own copy of the counts"


@pytest.mark.parametrize("values, excluded, threshold", [
    ([10.0, 20.0, 30.0], None, 15.0),
    ([10.0, np.nan, 30.0, np.nan, 50.0], None, 20.0),
    ([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], [1, 0, 0, 0, 0, 0, 0], 6.5),
    ([1.0, 2.0], None, 0.0),
    ([1.0, 2.0], None, 99.0),
    ([1.0, np.nan, 3.0], [0, 0, 1], 2.0),
    # A cell sitting EXACTLY on the threshold. Without this row the whole table passes whether the
    # comparison is strict or not, and "above 5000" is the operator's own wording.
    ([4999.0, 5000.0, 5001.0], None, 5000.0),
    ([10.0, 50.0, 50.0, np.nan, 90.0], [0, 0, 1, 0, 0], 50.0),
])
def test_the_overlay_agrees_with_well_gate_over_several_shapes(values, excluded, threshold):
    """The shapes where the two are easiest to pull apart: a NaN in the middle, an omitted cell, an
    all positive well, an all negative one, and a cell exactly on the cut."""
    rec = _rec("A1", values, excluded=excluded)
    ov = fb.gate_overlay(rec, threshold=threshold)
    want = gate_wells([rec], threshold=threshold)["wells"][0]
    assert (int(ov.positive.sum()), int((ov.measured & ~ov.positive).sum())) == (
        want["n_positive"], want["n_negative"])


def test_a_cell_exactly_on_the_threshold_is_not_above_it():
    """The operator says "above 5000". A silent greater than or equal would move every borderline cell
    on the picture, and ``well_gate`` is strict, so the marks would stop matching the counts."""
    ov = fb.gate_overlay(_rec("A1", [4999.0, 5000.0, 5001.0]), threshold=5000.0)
    assert list(ov.positive) == [False, False, True]


def test_a_cell_with_no_reading_is_neither_positive_nor_negative_on_the_picture():
    """Drawing an unmeasured cell as negative would make the figure claim a reading that was never
    taken, and it is the one mistake nobody would spot by looking."""
    ov = fb.gate_overlay(_rec("A1", [10.0, np.nan, 90.0]), threshold=50.0)
    assert list(ov.measured) == [True, False, True]
    assert list(ov.positive) == [False, False, True]


def test_omitted_cells_are_not_drawn_at_all():
    """A cell the operator removed in Targeting Setup is out of every statistic in the application, so
    a dot for it on the figure would show a cell the numbers do not count."""
    ov = fb.gate_overlay(_rec("A1", [10.0, 90.0, 90.0], excluded=[0, 1, 0]), threshold=50.0)
    assert list(ov.cell_id) == [1, 3]
    assert list(ov.x) == [pytest.approx(0.1), pytest.approx(20.1)]


def test_the_marks_are_scaled_onto_the_thumbnail_the_board_draws():
    """A full frame coordinate drawn over a 768 px thumbnail piles every mark into the top left
    corner, and it looks like a segmentation failure rather than a units bug.

    x and y are given DIFFERENT values and the frame is deliberately not square, so an x scaled by the
    y factor cannot pass.
    """
    rec = _rec("A1", [10.0, 20.0], x=[500.0, 800.0], y=[100.0, 300.0],
               full_shape=(1000, 800), thumb=(100, 80))
    ov = fb.gate_overlay(rec, threshold=5.0)
    assert (ov.scale_y, ov.scale_x) == (0.1, 0.1)
    assert list(ov.x) == [pytest.approx(50.0), pytest.approx(80.0)]
    assert list(ov.y) == [pytest.approx(10.0), pytest.approx(30.0)]


def test_the_two_axis_scales_are_kept_apart():
    """A 3553 by 3526 frame decimated by 5 stores 711 by 706, so the two ratios differ in the fourth
    decimal. One scale for both axes would put a mark most of a cell out at the far edge."""
    rec = _rec("A1", [10.0], x=[3552.0], y=[3525.0], full_shape=(3553, 3526), thumb=(711, 706))
    ov = fb.gate_overlay(rec, threshold=1.0)
    assert ov.scale_y != ov.scale_x
    assert ov.x[0] == pytest.approx(3552.0 * 706 / 3526)
    assert ov.y[0] == pytest.approx(3525.0 * 711 / 3553)


def test_a_marks_radius_is_the_equal_area_disc_of_the_measured_cell():
    """The mark is not an arbitrary dot: it covers about the ground the cell covers, which is the one
    thing a centroid can keep of a shape it cannot draw."""
    rec = _rec("A1", [10.0, 10.0], area=[np.pi * 100.0, np.pi * 400.0],
               full_shape=(100, 100), thumb=(100, 100))
    ov = fb.gate_overlay(rec, threshold=1.0, space="full")
    assert list(ov.radius) == [pytest.approx(10.0), pytest.approx(20.0)]


def test_a_cell_with_no_recorded_area_gets_no_radius_rather_than_an_invented_one():
    rec = _rec("A1", [10.0, 10.0], area=[np.nan, np.pi * 100.0], full_shape=(50, 50), thumb=(50, 50))
    ov = fb.gate_overlay(rec, threshold=1.0, space="full")
    assert np.isnan(ov.radius[0]) and ov.radius[1] == pytest.approx(10.0)


def test_drawing_over_a_record_with_no_thumbnail_is_refused_rather_than_placed_at_full_scale():
    rec = _rec("A1", [10.0])
    rec.pop("bf")
    with pytest.raises(ValueError):
        fb.gate_overlay(rec, threshold=1.0)


def test_the_overlay_refuses_a_quantity_the_gate_does_not_know():
    with pytest.raises(ValueError):
        fb.gate_overlay(_rec("A1", [1.0]), threshold=1.0, quantity="brightness")


def test_the_overlay_refuses_a_record_whose_positions_do_not_match_its_readings():
    rec = _rec("A1", [1.0, 2.0, 3.0])
    rec["x"] = np.array([1.0, 2.0])
    with pytest.raises(ValueError):
        fb.gate_overlay(rec, threshold=1.0)


def test_the_overlay_refuses_a_record_with_no_readings_column():
    rec = _rec("A1", [1.0, 2.0])
    rec.pop("fl")
    with pytest.raises(ValueError) as exc:
        fb.gate_overlay(rec, threshold=1.0)
    assert "fl" in str(exc.value)


def test_the_overlay_raises_when_its_masks_disagree_with_well_gate(monkeypatch):
    """The internal cross check, driven directly. It cannot fire on real data unless the two
    implementations have drifted, so the only way to see it work is to make ``gate_wells`` answer
    something else and confirm the overlay stops rather than drawing dots that contradict the caption
    beside them.

    Written this way for the reason the project learned the hard way about "no evidence recorded":
    a check that has never been made to fire is a fact about the test, not about the code.
    """
    rec = _rec("A1", [10.0, 90.0])
    truth = fb.gate_wells

    def _lying(records, *, threshold, quantity="fl"):
        out = truth(records, threshold=threshold, quantity=quantity)
        out["wells"][0]["n_positive"] += 1
        return out

    monkeypatch.setattr(fb, "gate_wells", _lying)
    with pytest.raises(ValueError) as exc:
        fb.gate_overlay(rec, threshold=50.0)
    assert "disagree" in str(exc.value)


def test_rescaling_an_overlay_moves_the_marks_and_leaves_the_counts_alone():
    """The export builds its overlay at full resolution and then reduces the picture. The counts must
    not be recomputed on the way, or a rounding difference could change a number on the figure."""
    rec = _rec("A1", [10.0, 90.0], x=[100.0, 200.0], y=[300.0, 400.0],
               area=[np.pi * 100.0, np.pi * 100.0], full_shape=(500, 500), thumb=(500, 500))
    full = fb.gate_overlay(rec, threshold=50.0, space="full")
    small = fb.rescale_overlay(full, 0.25, 0.5)
    assert list(small.x) == [pytest.approx(50.0), pytest.approx(100.0)]
    assert list(small.y) == [pytest.approx(75.0), pytest.approx(100.0)]
    assert small.radius[0] == pytest.approx(10.0 * np.sqrt(0.125))
    assert small.counts == full.counts
    assert list(small.positive) == list(full.positive)


# --- the table that outlives the figure -------------------------------------------------------------

def test_the_per_cell_table_carries_the_well_the_cell_the_value_and_the_call():
    rows = fb.per_cell_rows([_rec("A1", [10.0, 90.0])], threshold=50.0)
    assert [r["Well"] for r in rows] == ["A1", "A1"]
    assert [r["Cell"] for r in rows] == [1, 2]
    assert [r["Fluorescence"] for r in rows] == [10.0, 90.0]
    assert [r["Gate Call"] for r in rows] == [fb.CALL_NEGATIVE, fb.CALL_POSITIVE]


def test_the_table_labels_the_cells_the_gate_dropped_rather_than_leaving_them_out():
    """A cell removed by hand and a cell with no reading are neither positive nor negative. Holding
    only the measured cells would make the table impossible to reconcile with the counts on the
    picture."""
    rows = fb.per_cell_rows([_rec("A1", [10.0, np.nan, 90.0], excluded=[0, 0, 1])], threshold=50.0)
    assert [r["Gate Call"] for r in rows] == [fb.CALL_NEGATIVE, fb.CALL_NO_READING, fb.CALL_OMITTED]
    assert rows[1]["Fluorescence"] is None, "a cell with no reading was given a number"


def test_the_comparability_verdict_is_on_every_row():
    """A single header line is lost the moment somebody sorts the sheet or pastes a block of it
    somewhere else, and this is the caveat that decides whether a difference between two wells is a
    difference in the specimen."""
    rows = fb.per_cell_rows([_rec("A1", [1.0]), _rec("A2", [2.0])], threshold=0.5)
    assert {r["Comparability"] for r in rows} == {"Exploratory"}
    assert all("imaged separately" in r["Comparability Note"] for r in rows)

    shared = [_rec("A1", [1.0], capture_id="cap"), _rec("A2", [2.0], capture_id="cap")]
    rows = fb.per_cell_rows(shared, threshold=0.5)
    assert {r["Comparability"] for r in rows} == {"Comparable"}


def test_the_tier_b_caveat_about_flat_field_scope_reaches_the_table():
    """One capture is necessary and not sufficient. A correction fitted per crop leaves the between
    well difference exactly where it was, and the export has to say so."""
    shared = [_rec("A1", [1.0], capture_id="cap"), _rec("A2", [2.0], capture_id="cap")]
    for rec in shared:
        rec["flatfield_scope"] = "image"
    note = fb.per_cell_rows(shared, threshold=0.5)[0]["Comparability Note"]
    assert "illumination" in note


def test_the_threshold_and_the_quantity_travel_with_every_row():
    """A figure made in March has to be reproducible in June, and a row that gets filtered or pasted
    somewhere else must still say what produced it."""
    rows = fb.per_cell_rows([_rec("A1", [1.0, 9.0])], threshold=5.0, quantity="fl_raw")
    assert {r["Quantity"] for r in rows} == {"fl_raw"}
    assert {r["Threshold"] for r in rows} == {5.0}
    # fl_raw is twice fl in the fixture, so reading the wrong column cannot pass unnoticed.
    assert [r["Fluorescence"] for r in rows] == [2.0, 18.0]


def test_the_csv_writes_an_empty_field_for_a_cell_with_no_reading(tmp_path):
    """Zero is a reading. Nothing is not, and a column of zeros standing in for unmeasured cells would
    average to a number nobody measured."""
    import csv
    path = str(tmp_path / "cells.csv")
    fb.write_per_cell_csv(path, [_rec("A1", [10.0, np.nan])], threshold=5.0)
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.reader(fh) if not r[0].startswith("#")]
    assert rows[0] == list(fb.PER_CELL_COLUMNS)
    value_col = fb.PER_CELL_COLUMNS.index("Fluorescence")
    assert rows[1][value_col] == "10.0"
    assert rows[2][value_col] == "", "an unmeasured cell was written as a number"


def test_the_csv_carries_the_comparability_note_into_the_file(tmp_path):
    path = str(tmp_path / "cells.csv")
    fb.write_per_cell_csv(path, [_rec("A1", [1.0]), _rec("A2", [2.0])], threshold=0.5)
    text = open(path, encoding="utf-8").read()
    assert "imaged separately" in text


def test_every_export_column_header_is_title_case():
    """House rule, applied where ``src/test_ui_titlecase.py`` cannot reach: it scans
    ``QPushButton``/``QGroupBox`` constructor literals, and a CSV header is neither."""
    from test_ui_titlecase import _is_title_case
    bad = [h for h in fb.PER_CELL_COLUMNS if not _is_title_case(h)]
    assert not bad, f"column headers that are not Title Case: {bad}"
    assert not _is_title_case("Gate call"), "the checker would pass the lower case spelling"


# --- the scale bar ----------------------------------------------------------------------------------

def test_a_scale_bar_is_a_length_in_pixels_from_the_recorded_pixel_size():
    bar = fb.scale_bar(0.5, 50.0)
    assert bar.drawable and bar.length_px == pytest.approx(100.0)
    assert bar.label == "50 µm"


def test_a_missing_pixel_size_refuses_the_bar_and_says_why():
    """A bar drawn from an assumed default is a fabricated measurement printed on a figure that goes
    into a paper, and nothing downstream could tell it from a measured one."""
    bar = fb.scale_bar(None, 50.0)
    assert bar.length_px is None and bar.drawable is False
    assert "fabricated" in bar.refused


def test_a_nan_pixel_size_refuses_the_bar_and_says_why():
    """NaN is the shape this arrives in from a record whose landmark fit was cleared, and it is the
    dangerous one: it is a number, so a length computed from it comes out as NaN and a renderer that
    did not check would draw nothing, or something, with no explanation either way."""
    bar = fb.scale_bar(float("nan"), 50.0)
    assert bar.length_px is None and bar.drawable is False
    assert "not a number" in bar.refused


def test_a_non_positive_pixel_size_refuses_the_bar():
    assert fb.scale_bar(0.0, 50.0).length_px is None
    assert fb.scale_bar(-0.5, 50.0).length_px is None


def test_a_bar_of_no_length_is_refused():
    assert fb.scale_bar(0.5, 0.0).length_px is None
    assert fb.scale_bar(0.5, -10.0).length_px is None


def test_a_records_bar_is_measured_in_the_space_it_is_drawn_in():
    """A thumbnail pixel spans several original ones. Getting this wrong draws the bar five times too
    short over the operator's plate, and it looks entirely reasonable."""
    rec = _rec("A1", [1.0], full_shape=(1000, 800), thumb=(100, 80), um_per_px=0.5)
    assert fb.scale_bar_for_record(rec, 50.0, space="full").length_px == pytest.approx(100.0)
    assert fb.scale_bar_for_record(rec, 50.0).length_px == pytest.approx(10.0)


def test_a_record_with_no_pixel_size_refuses_a_bar():
    assert fb.scale_bar_for_record(_rec("A1", [1.0]), 50.0).drawable is False
    nan_rec = _rec("A1", [1.0], um_per_px=float("nan"))
    assert fb.scale_bar_for_record(nan_rec, 50.0).drawable is False


def test_a_record_that_cannot_say_how_its_thumbnail_relates_to_the_frame_refuses_a_bar():
    """Falling back to the full frame number here would draw a bar five times too short with a
    perfectly plausible label on it. Refusing is the only honest answer."""
    rec = _rec("A1", [1.0], um_per_px=0.5)
    rec.pop("full_shape")
    bar = fb.scale_bar_for_record(rec, 50.0)
    assert bar.drawable is False and bar.refused


# --- full resolution export --------------------------------------------------------------------------

def _plan(well_ids, **kw):
    lay = fb.layout_board(well_ids, rows=1, cols=len(well_ids))
    kw.setdefault("dpi", 300)
    kw.setdefault("panel_width_in", 1.0)
    kw.setdefault("panel_height_in", 1.0)
    return fb.plan_export(lay, **kw)


def _full(panel, size=600, um_per_px=0.5, obs=None):
    """One well at full resolution, as a loader would hand it over.

    The ``copy`` is load-bearing, not tidiness. ``linspace(...).reshape(...)`` is a VIEW of the flat
    buffer, so a weak reference taken on it dies while the buffer it is a window onto lives on. Built
    that way, this fixture reported the streaming tests green with the export handing out strided
    views of the full frame, which is exactly the defect they exist to catch. The array a residency
    test weighs has to be the one that owns its memory, and ``ascontiguousarray`` does not do it:
    handed something already contiguous it returns the same view back.
    """
    fl = np.linspace(0.0, 1000.0, size * size, dtype=np.float32).reshape(1, size, size).copy()
    assert fl.base is None
    bf = np.zeros((size, size), np.float32)
    return fb.FullPanel(well_id=panel.well_id, fluorescence=fl, bright_field=bf,
                        um_per_px=um_per_px, obs=obs)


def test_a_plan_turns_inches_and_dpi_into_pixels():
    plan = _plan(["A1", "A2"], dpi=300, panel_width_in=2.0, panel_height_in=1.5)
    assert plan.panel_px == (450, 600)
    assert plan.figure_px == (450, 1200)


def test_a_plan_refuses_a_dpi_or_a_size_that_is_not_positive():
    lay = fb.layout_board(["A1"])
    with pytest.raises(ValueError):
        fb.plan_export(lay, dpi=0, panel_width_in=1.0, panel_height_in=1.0)
    with pytest.raises(ValueError):
        fb.plan_export(lay, dpi=300, panel_width_in=0.0, panel_height_in=1.0)


def test_the_reduction_never_falls_below_the_requested_size():
    assert fb.reduction_step((3553, 3526), (1200, 1200)) == 2
    assert fb.reduction_step((600, 600), (600, 600)) == 1
    assert fb.reduction_step((100, 100), (600, 600)) == 1, "a small frame is not enlarged by striding"
    reduced = fb.reduce_by(np.zeros((3553, 3526), np.float32), 2)
    assert reduced.shape[0] >= 1200 and reduced.shape[1] >= 1200


def test_a_reduced_panel_is_a_copy_and_not_a_view_of_the_full_frame():
    """A strided slice keeps the whole frame alive behind it. An export handing out views would let a
    consumer collecting its panels pin every full resolution array it had ever loaded, while
    everything about the arrays it held looked small."""
    big = np.zeros((400, 400), np.float32)
    small = fb.reduce_by(big, 4)
    assert small.base is None, "the reduced panel is a view of the full frame"
    assert small.shape == (100, 100)


def test_a_plan_renders_each_panel_at_the_brightness_that_panel_was_given():
    """A plan with one ``display`` can only describe a board where every panel shares one range. The
    board allows a panel to deviate and LABELS it, so a plan that could not carry the deviation made
    the file disagree with the screen with nothing recording which the reader had."""
    shared = fb.pooled_display_range([np.linspace(0.0, 1000.0, 64, dtype=np.float32)])
    ranges = fb.panel_display_ranges(["A1", "A2"], shared, overrides={"A2": (100.0, 120.0)})
    plan = _plan(["A1", "A2"], display=shared, panel_display=ranges)
    seen = {}
    fb.stream_export(plan, lambda p: _full(p, size=600),
                     lambda r: seen.__setitem__(r.panel.well_id, r.display))
    assert (seen["A2"].low, seen["A2"].high) == (100.0, 120.0)
    assert seen["A2"].shared is False
    assert (seen["A1"].low, seen["A1"].high) == (shared.low, shared.high)


def test_a_plan_refuses_a_brightness_for_a_panel_that_is_not_on_the_figure():
    """The same refusal ``panel_display_ranges`` makes, for the same reason: an entry left behind by
    a reorder would quietly do nothing."""
    shared = fb.pooled_display_range([np.linspace(0.0, 1000.0, 64, dtype=np.float32)])
    with pytest.raises(ValueError):
        _plan(["A1"], display=shared, panel_display={"B4": shared})


def test_the_overlay_is_a_choice_about_the_picture_and_not_about_the_threshold():
    """The threshold has to stay on the plan when the rings are off, because the per cell table is
    written from it and whether rings are painted has nothing to do with whether the calls are
    recorded."""
    obs = {"well_id": "A1", "cell_id": np.arange(1, 4), "x": np.array([10.0, 20.0, 30.0]),
           "y": np.array([10.0, 20.0, 30.0]), "area_px": np.full(3, 100.0),
           "fl": np.array([10.0, 50.0, 90.0]), "fl_raw": np.array([20.0, 100.0, 180.0]),
           "excluded": np.zeros(3, np.int8), "capture_id": "", "flatfield_scope": ""}
    off = _plan(["A1"], threshold=50.0, show_overlay=False)
    on = _plan(["A1"], threshold=50.0)
    assert off.threshold == 50.0, "the threshold was thrown away with the rings"
    seen = []
    fb.stream_export(off, lambda p: _full(p, size=600, obs=obs), seen.append)
    fb.stream_export(on, lambda p: _full(p, size=600, obs=obs), seen.append)
    assert seen[0].overlay is None and seen[1].overlay is not None


def test_the_export_renders_from_full_resolution_and_not_from_the_thumbnail():
    """The whole reason export re-reads the bundle. A 768 px thumbnail upscaled to 1200 px carries no
    more information than it started with, and this is what would silently happen."""
    seen = []
    plan = _plan(["A1"], dpi=300, panel_width_in=1.0, panel_height_in=1.0)
    fb.stream_export(plan, lambda p: _full(p, size=3000), seen.append)
    assert seen[0].native_px == (3000, 3000)
    assert seen[0].step == 10
    assert seen[0].rendered_px == (300, 300)
    assert seen[0].enlarged is False


def test_a_panel_smaller_than_the_requested_size_is_reported_rather_than_upscaled():
    seen = []
    plan = _plan(["A1"], dpi=300, panel_width_in=4.0, panel_height_in=4.0)
    report = fb.stream_export(plan, lambda p: _full(p, size=200), seen.append)
    assert seen[0].rendered_px == (200, 200)
    assert seen[0].enlarged is True
    assert report.enlarged == ["A1"]


def test_the_export_holds_one_full_resolution_panel_at_a_time():
    """THE memory property. Twenty four panels of the operator's plate will not fit at full size, so
    the export must hold exactly one, even when the consumer keeps every panel it is given, which a
    consumer assembling a figure does.

    Peak residency is measured, not inferred: every loaded frame registers a finaliser, so a frame
    still alive when the next one is allocated is counted.
    """
    live = {"n": 0, "peak": 0}

    def _dropped():
        live["n"] -= 1

    def _load(panel):
        full = _full(panel, size=500)
        live["n"] += 1
        live["peak"] = max(live["peak"], live["n"])
        weakref.finalize(full.fluorescence, _dropped)
        return full

    kept = []

    def _sink(rendered):
        kept.append(rendered)              # a real consumer assembling a figure keeps every panel
        gc.collect()

    plan = _plan(["A1", "A2", "A3", "A4", "A5", "A6"], dpi=100, panel_width_in=1.0,
                 panel_height_in=1.0)
    report = fb.stream_export(plan, _load, _sink)
    gc.collect()
    assert report.rendered == ["A1", "A2", "A3", "A4", "A5", "A6"]
    assert len(kept) == 6
    assert live["peak"] == 1, (
        f"{live['peak']} full resolution frames were resident at once; the export is materialising "
        f"panels rather than streaming them")


def test_the_full_frame_is_already_released_by_the_time_the_consumer_sees_its_panel():
    """Stronger than the peak count and it catches a different mistake: a reduced panel that still
    referenced its source would keep the frame alive for as long as the consumer kept the panel."""
    live = {"n": 0}

    def _dropped():
        live["n"] -= 1

    def _load(panel):
        full = _full(panel, size=300)
        live["n"] += 1
        weakref.finalize(full.fluorescence, _dropped)
        return full

    at_sink = []

    def _sink(rendered):
        gc.collect()
        at_sink.append(live["n"])

    fb.stream_export(_plan(["A1", "A2"], dpi=100), _load, _sink)
    assert at_sink == [0, 0], "a rendered panel is still holding its full resolution frame"


def test_a_well_that_cannot_be_read_is_named_and_the_other_panels_are_still_made():
    """A figure quietly coming out with fewer panels than were asked for is the failure. The other
    wells are still worth having."""
    def _load(panel):
        if panel.well_id == "A2":
            raise OSError("no bundle for A2")
        return _full(panel, size=100)

    seen = []
    report = fb.stream_export(_plan(["A1", "A2", "A3"], dpi=100), _load, seen.append)
    assert [p.panel.well_id for p in seen] == ["A1", "A3"]
    assert [w for w, _reason in report.failed] == ["A2"]
    assert "A2" in report.failed[0][1]


def test_the_export_puts_the_gate_on_the_panel_in_the_panels_own_pixels():
    """The marks have to follow the reduction, or the dots sit at full frame coordinates on a picture
    ten times smaller and pile into the corner."""
    rec = _rec("A1", [10.0, 90.0], x=[100.0, 200.0], y=[300.0, 400.0],
               full_shape=(1000, 1000), thumb=(100, 100))
    seen = []
    plan = _plan(["A1"], dpi=100, panel_width_in=1.0, panel_height_in=1.0, threshold=50.0)
    fb.stream_export(plan, lambda p: _full(p, size=1000, obs=rec), seen.append)
    overlay = seen[0].overlay
    assert seen[0].step == 10
    assert list(overlay.x) == [pytest.approx(10.0), pytest.approx(20.0)]
    assert list(overlay.y) == [pytest.approx(30.0), pytest.approx(40.0)]
    assert list(overlay.positive) == [False, True]


def test_the_exports_scale_bar_shortens_with_the_reduction():
    """Each rendered pixel spans ``step`` original ones. A bar carried across unscaled would be ten
    times too long on the figure and would still carry its correct looking label."""
    seen = []
    plan = _plan(["A1"], dpi=100, panel_width_in=1.0, panel_height_in=1.0, scale_bar_um=50.0)
    fb.stream_export(plan, lambda p: _full(p, size=1000, um_per_px=0.5), seen.append)
    assert seen[0].step == 10
    assert seen[0].bar.length_px == pytest.approx(50.0 / (0.5 * 10))


def test_the_export_refuses_a_scale_bar_for_a_well_with_no_recorded_pixel_size():
    seen = []
    plan = _plan(["A1"], dpi=100, scale_bar_um=50.0)
    fb.stream_export(plan, lambda p: _full(p, size=200, um_per_px=None), seen.append)
    assert seen[0].bar.drawable is False and seen[0].bar.refused


def test_the_shared_range_travels_onto_every_exported_panel():
    """The export is a picture of the board, so it has to be on the board's range. A panel rendered
    without one would be scaled by whatever the painter did next, per panel."""
    shared = fb.pooled_display_range([np.full((8, 8), 7.0, np.float32)], percentiles=(0.0, 100.0))
    seen = []
    plan = _plan(["A1", "A2"], dpi=100, display=shared)
    fb.stream_export(plan, lambda p: _full(p, size=200), seen.append)
    assert [p.display for p in seen] == [shared, shared]


def test_a_channel_the_well_does_not_have_is_reported_rather_than_drawn_as_something_else():
    seen = []
    plan = _plan(["A1"], dpi=100, channel=3)
    fb.stream_export(plan, lambda p: _full(p, size=200), seen.append)
    assert seen[0].fluorescence is None
    assert "channel" in seen[0].note


# --- reading a real bundle ------------------------------------------------------------------------------

def _write_bundle(path, *, shape=(40, 40), n_cells=3):
    """A minimal well bundle carrying the members the reader looks at, built the way
    ``test_view_repair`` builds one."""
    header = ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
              "fl", "fl_raw", "provenance"]
    lines = [",".join(header)]
    for i in range(1, n_cells + 1):
        payload = json.dumps({"0": 100.0 * i}).replace('"', '""')
        lines.append(",".join([str(i), str(float(i)), "2.0", "300", '"[]"', "false", "",
                               f'"{payload}"', f'"{payload}"', "auto"]))
    manifest = {"bright_field": {"shape": list(shape)},
                "fluorescence": {"channel_names": [""], "rot": 0, "readout_flatfield": {}},
                "pixel_size_um": 0.25,
                # Paired landmarks, because a pixel size is only a MEASUREMENT when a fit produced
                # it. Without these the manifest's number is the hidden widget's shipped default and
                # view_repair._manifest_um_per_px correctly declines it (2026-07-29). THREE of them:
                # two pairs determine a similarity exactly, with no residual and no way to notice a
                # mistyped stage coordinate, so manifest_scale refuses a 2-point "fit" as a
                # measurement (2026-09-23). All three lie on 0.25 um/px, at RMS 0.
                "landmarks": [{"label": "L1", "pixel": [5, 5], "stage": [0.0, 0.0]},
                              {"label": "L2", "pixel": [95, 9], "stage": [22.5, 1.0]},
                              {"label": "L3", "pixel": [5, 45], "stage": [0.0, 10.0]}]}
    img = np.arange(shape[0] * shape[1], dtype=np.uint16).reshape(shape)
    buf = io.BytesIO()
    tifffile.imwrite(buf, img)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mosaic_cells.csv", "\n".join(lines))
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("bright_field.tif", buf.getvalue())
        zf.writestr("fluorescence.tif", buf.getvalue())
    return str(path)


def test_reading_a_panel_out_of_a_real_bundle_gives_full_resolution_pixels(tmp_path):
    """The board draws from a 768 px thumbnail and a figure must not. This is the read that makes the
    difference, so it is exercised against a bundle rather than a stand in."""
    bundle = _write_bundle(tmp_path / "A1.zip", shape=(40, 40))
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert panel.bright_field.shape == (40, 40)
    assert panel.fluorescence.shape == (1, 40, 40)
    assert panel.um_per_px == pytest.approx(0.25), "the bundle manifest's pixel size was not read"


def test_a_bundle_with_no_bright_field_is_refused_rather_than_rendered_empty(tmp_path):
    path = str(tmp_path / "A1.zip")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({}))
    with pytest.raises(ValueError):
        fb.read_full_panel(path, well_id="A1")


def _write_v4_bundle(path, *, shape=(40, 60), levels=None):
    """A schema 4 bundle: one member per colour, each a per-colour RGB export whose own plane holds that
    colour's constant, so the colour a panel drew is identifiable from its pixels."""
    levels = {"1": 2222, "2": 131} if levels is None else levels
    keys = {"0": ("blue", 2), "1": ("green", 1), "2": ("red", 0)}
    base = _write_bundle(path, shape=shape)
    with zipfile.ZipFile(base) as zf:
        members = {n: zf.read(n) for n in zf.namelist() if n != "fluorescence.tif"}
    manifest = json.loads(members["manifest.json"])
    manifest.pop("fluorescence", None)
    manifest["schema_version"] = 4
    manifest["fluorescence_channels"] = []
    for cid, level in levels.items():
        key, idx = keys[cid]
        arr = np.zeros(tuple(shape) + (3,), np.uint16)
        arr[..., idx] = level
        buf = io.BytesIO()
        tifffile.imwrite(buf, arr, photometric="rgb")
        members[f"fluorescence_{key}.tif"] = buf.getvalue()
        manifest["fluorescence_channels"].append({
            "cid": cid, "slot": key, "filename": f"{key}.tif", "stored_as": f"fluorescence_{key}.tif",
            "sha256": None, "rot": 0, "offset": [0, 0], "name": "", "mode": "intensity",
            "collapse": "plane", "shape": list(shape), "readout_flatfield": None})
    members["manifest.json"] = json.dumps(manifest).encode("utf-8")
    with zipfile.ZipFile(base, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return base


def test_a_per_colour_panel_defaults_to_the_colour_the_board_draws_first(tmp_path):
    """The board's thumbnail for this well shows Red as its channel 0 (Green was not in the record),
    so the full resolution export must draw Red too, not the first colour the bundle happens to hold."""
    bundle = _write_v4_bundle(tmp_path / "A1.zip")
    view = tmp_path / "A1.npz"
    np.savez_compressed(view, well_id=np.array("A1"), bf=np.zeros((40, 60), np.float32),
                        full_shape=np.array([40, 60]), origin=np.array([0, 0]),
                        fl_image_cids=np.array(["2"]))
    panel = fb.read_full_panel(bundle, str(view), well_id="A1")
    assert panel.fluorescence.shape == (1, 40, 60)
    assert int(panel.fluorescence.max()) == 131, "the export drew another colour than the board"


def test_a_named_colour_is_the_one_drawn(tmp_path):
    bundle = _write_v4_bundle(tmp_path / "A1.zip")
    assert int(fb.read_full_panel(bundle, well_id="A1", cid="1").fluorescence.max()) == 2222
    assert fb.read_full_panel(bundle, well_id="A1", cid="0").fluorescence is None, "no Blue file"


def test_without_a_record_the_first_colour_in_slot_order_is_drawn(tmp_path):
    bundle = _write_v4_bundle(tmp_path / "A1.zip")
    assert int(fb.read_full_panel(bundle, well_id="A1").fluorescence.max()) == 2222


def test_only_the_drawn_colour_is_decoded(tmp_path, monkeypatch):
    """Memory guard: a panel draws one plane, so one colour member is decoded, not all of them."""
    from raman.session import view_repair
    decoded = []
    real = view_repair._bundle_channel_plane

    def _spy(zf, manifest, entry, *a, **k):
        decoded.append(entry.get("cid"))
        return real(zf, manifest, entry, *a, **k)

    monkeypatch.setattr(view_repair, "_bundle_channel_plane", _spy)
    bundle = _write_v4_bundle(tmp_path / "A1.zip", levels={"0": 500, "1": 2222, "2": 131})
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert decoded == ["0"], decoded
    assert int(panel.fluorescence.max()) == 500


def test_the_bundle_loader_drives_a_real_export_end_to_end(tmp_path):
    """Everything joined up: an experiment folder on disk, the loader, the streaming export."""
    from raman.session.experiment_store import VIEWS_DIR, WELLS_DIR
    os.makedirs(tmp_path / WELLS_DIR)
    os.makedirs(tmp_path / VIEWS_DIR)
    for well in ("A1", "A2"):
        _write_bundle(tmp_path / WELLS_DIR / f"{well}.zip", shape=(40, 40))
    seen = []
    plan = _plan(["A1", "A2"], dpi=20, panel_width_in=1.0, panel_height_in=1.0)
    report = fb.stream_export(plan, fb.bundle_panel_loader(str(tmp_path)), seen.append)
    assert report.rendered == ["A1", "A2"]
    assert report.failed == []
    assert [p.native_px for p in seen] == [(40, 40), (40, 40)]


def test_the_bundle_loader_reads_the_per_cell_table_when_a_view_record_is_there(tmp_path):
    """The overlay at full resolution comes from the record's table, not from the bundle's CSV, so the
    loader has to pick it up or an export can never draw a gate."""
    from raman.session.experiment_store import VIEWS_DIR, WELLS_DIR
    from raman.session.well_view import write_view_record
    os.makedirs(tmp_path / WELLS_DIR)
    os.makedirs(tmp_path / VIEWS_DIR)
    _write_bundle(tmp_path / WELLS_DIR / "A1.zip", shape=(40, 40))
    state = {"bf_img": np.zeros((40, 40), np.float32), "um_per_px": 0.25,
             "mosaic_cells": [{"id": 1, "x": 5.0, "y": 6.0, "area_px": 300, "fl": {"0": 900.0}},
                              {"id": 2, "x": 7.0, "y": 8.0, "area_px": 300, "fl": {"0": 10.0}}]}
    write_view_record(state, str(tmp_path / VIEWS_DIR / "A1.npz"), well_id="A1")

    seen = []
    plan = _plan(["A1"], dpi=40, panel_width_in=1.0, panel_height_in=1.0, threshold=100.0)
    fb.stream_export(plan, fb.bundle_panel_loader(str(tmp_path)), seen.append)
    assert list(seen[0].overlay.positive) == [True, False]
    assert seen[0].overlay.counts["n_positive"] == 1


# --- house writing style, guarded here as it is in gate_panel, well_compare_dialog and timeline -------
#
# This module authors sentences the operator reads: every scale bar refusal, the deviating brightness
# label, the export's notes and the CSV's header comments. The sibling modules each carry this scan,
# and a rule enforced in three files out of four drifts back in the fourth.

def _authored_strings():
    """Every string literal this module writes, minus its docstrings."""
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(fb.__file__).read_text(encoding="utf-8"))
    docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in docs]


def _has_dash(text):
    import re
    return bool(re.search(r"[—–]|(?<=\s)-(?=\s)", text))


def test_the_dash_checker_can_actually_fail():
    """Run FIRST. "No offenders" proves nothing until the checker is shown to reject real sentences,
    including ones written in this project's own voice."""
    assert _has_dash("This well has no recorded pixel size — the bar is left off.")
    assert _has_dash("one exposure, one gain – comparable by construction")
    assert _has_dash("Brightness set for this panel alone - it is not the shared range.")
    assert not _has_dash("Month-first dates"), "the checker rejects an ordinary hyphenated word"
    assert not _has_dash("full-resolution export"), "it rejects a hyphenated compound"


def test_no_string_this_module_authors_uses_a_dash():
    literals = _authored_strings()
    # The scan has to be seeing this module's copy, or finding nothing proves nothing.
    assert fb._NO_SCALE in literals, "the scan is not reading this module"
    bad = [s for s in literals if len(s) > 12 and _has_dash(s)]
    assert not bad, "strings using a dash instead of separate sentences:\n  " + "\n  ".join(
        map(repr, bad))



def test_a_bundle_with_no_landmark_fit_reports_no_pixel_size(tmp_path):
    """The operator's real plate, 2026-07-29: no WITec stage calibration, yet every manifest stores
    pixel_size_um = 0.363 because that widget is hidden and ships at 0.363. Reading it back drew a
    50 um bar on a figure with nothing behind it. Same code path as the test above, same number
    available, and the only difference is whether a fit ever ran."""
    import json
    import zipfile
    import numpy as np
    import tifffile
    from raman.session import figure_board as FB
    shape = (40, 50)
    manifest = {"bright_field": {"shape": list(shape)},
                "pixel_size_um": 0.25,
                "landmarks": [{"label": f"L{i}", "pixel": None, "stage": None, "z": None}
                              for i in range(1, 5)]}
    bundle = tmp_path / "A1.zip"
    with zipfile.ZipFile(bundle, "w") as zf:
        buf = __import__("io").BytesIO()
        tifffile.imwrite(buf, np.zeros(shape, dtype=np.uint16))
        zf.writestr("bright_field.tif", buf.getvalue())
        zf.writestr("manifest.json", json.dumps(manifest))
    view = tmp_path / "A1.npz"
    np.savez_compressed(view, well_id=np.array("A1"), bf=np.zeros((20, 25), np.float32),
                        um_per_px=np.array(float("nan")))
    panel = FB.read_full_panel(str(bundle), str(view), well_id="A1")
    assert panel.um_per_px is None, "an uncalibrated default was read back as a measurement"
    assert FB.scale_bar(panel.um_per_px, 50.0).length_px is None
