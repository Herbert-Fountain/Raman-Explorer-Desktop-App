"""Re-segmentation must invalidate everything keyed to the OLD cell numbering.

`segment_mosaic_iter` renumbers every cell `i + 1`, so cell id 7 after a re-segmentation is a
DIFFERENT physical cell from id 7 before it. Anything keyed on the old ids is not merely stale but
actively WRONG.

The label mask is the dangerous one. Consumers resolve a cell by indexing it — `labels[y, x] -> cid`
in the Results BF click handler, `labels == cid` in the BF overlays — so a leftover mask does not
fail, it silently returns the wrong cell. And it cannot be repaired lazily, because
`_ensure_blank_labels` rebuilds only when the key is None: a stale array is indistinguishable from a
correctly-cached one, so it would survive the rest of the session and be written into the saved zip.

Found during the shape-clustering verification pass (2026-07-19). At the time, the ONLY place in
src/ that assigned None to a labels key was `session_io` initializing the load *bundle* — nothing
ever cleared the STATE key.
"""
import types
from unittest.mock import MagicMock

import numpy as np
import pytest

from raman.targeting.targeting_segmentation import SegmentationMixin


def _ns(state=None):
    """A namespace with the REAL method bound, mirroring test_save_state's pattern.

    Everything the method calls other than the state writes is a MagicMock, so this exercises the
    invalidation set without a Qt window or a Cellpose run."""
    ns = MagicMock()
    ns._state = dict(state or {})
    ns._apply_segmentation_result = types.MethodType(
        SegmentationMixin._apply_segmentation_result, ns)
    return ns


def _old_labels(shape=(20, 20)):
    """A mask keyed to the PREVIOUS segmentation: 3 cells with ids 1, 2, 3."""
    lab = np.zeros(shape, dtype=np.int32)
    lab[2:6, 2:6] = 1
    lab[10:14, 2:6] = 2
    lab[2:6, 10:14] = 3
    return lab


def test_resegmentation_clears_the_stale_label_mask():
    """THE REGRESSION GUARD. Mutation-prove it by deleting the
    `self._state["labels"] = None` line in `_apply_segmentation_result` — this must go RED."""
    ns = _ns({"labels": _old_labels(), "mosaic_cells": [{"id": i} for i in (1, 2, 3)]})
    # the new segmentation found a DIFFERENT number of cells, renumbered from 1
    ns._apply_segmentation_result([{"id": 1}, {"id": 2}])
    assert ns._state["labels"] is None, (
        "a label mask keyed to the previous cell numbering survived re-segmentation; "
        "consumers doing labels[y, x] -> cid will now resolve the WRONG cell")


def test_the_new_cells_are_installed():
    """CONTROL: the method must still do its primary job, so a green result above cannot be an
    artifact of the method doing nothing at all."""
    ns = _ns({"labels": _old_labels(), "mosaic_cells": [{"id": 1}]})
    new = [{"id": 1, "x": 5.0}, {"id": 2, "x": 9.0}]
    ns._apply_segmentation_result(new)
    assert ns._state["mosaic_cells"] is new


def test_the_sample_point_cache_is_also_invalidated():
    """The sibling invalidation, pinned so a future edit cannot drop one and keep the other. This
    one was already correct — its comment ('ids re-numbered -> old points stale') is precisely the
    reasoning that should have applied to the mask too."""
    ns = _ns({"labels": _old_labels()})
    ns._apply_segmentation_result([{"id": 1}])
    ns._invalidate_sample_pts_cache.assert_called_once()


def test_spatial_gates_are_recomputed_and_the_display_refreshed():
    ns = _ns({"labels": _old_labels()})
    ns._apply_segmentation_result([{"id": 1}])
    ns._recompute_spatial_gates.assert_called_once()
    ns._show_mosaic_cells.assert_called_once()
    ns._refresh_readouts_indicator.assert_called_once()


def test_clearing_is_unconditional_not_only_when_the_count_changes():
    """A same-count re-segmentation is the WORST case, not a safe one: the mask has the right id
    range so nothing downstream can detect the mismatch, while the cells behind those ids have
    moved. Distinct pixel values in the old mask make a survival detectable."""
    ns = _ns({"labels": _old_labels(), "mosaic_cells": [{"id": i} for i in (1, 2, 3)]})
    ns._apply_segmentation_result([{"id": i} for i in (1, 2, 3)])     # SAME count
    assert ns._state["labels"] is None


def test_works_when_there_was_no_previous_mask():
    """The common first-segmentation path: the key may be absent entirely."""
    ns = _ns({})
    ns._apply_segmentation_result([{"id": 1}])
    assert ns._state["labels"] is None
    assert ns._state["mosaic_cells"] == [{"id": 1}]


def test_ensure_blank_labels_rebuilds_after_the_clear():
    """End-to-end of the repair path: once cleared, the lazy reconstruction rebuilds the mask
    against the NEW outlines, and the new ids are the ones that appear in it.

    This is what makes clearing (rather than eagerly rebuilding) correct: the repair already exists,
    it just could never fire while a stale array sat in the key."""
    bf = np.zeros((30, 30), dtype=np.uint16)
    new_cells = [
        {"id": 1, "outline": [[2, 2], [8, 2], [8, 8], [2, 8]]},
        {"id": 2, "outline": [[15, 15], [25, 15], [25, 25], [15, 25]]},
    ]
    ns = _ns({"labels": _old_labels((30, 30)), "bf_img": bf})
    ns._apply_segmentation_result(new_cells)
    assert ns._state["labels"] is None

    ns._ensure_blank_labels = types.MethodType(SegmentationMixin._ensure_blank_labels, ns)
    rebuilt = ns._ensure_blank_labels()
    assert rebuilt is not None
    assert set(np.unique(rebuilt)) == {0, 1, 2}
    # cell 2's territory is where the NEW outline is, not where the old id 2 was
    assert rebuilt[20, 20] == 2
    assert rebuilt[12, 4] == 0, "the old cell-2 block should no longer be labelled"


def test_ensure_blank_labels_would_not_have_repaired_a_stale_mask():
    """Documents WHY the clear is required rather than relying on the lazy rebuild: the guard is
    `labels is None`, so a stale array is simply returned as-is."""
    stale = _old_labels((30, 30))
    ns = _ns({"labels": stale, "bf_img": np.zeros((30, 30), dtype=np.uint16),
              "mosaic_cells": [{"id": 1, "outline": [[2, 2], [8, 2], [8, 8], [2, 8]]}]})
    ns._ensure_blank_labels = types.MethodType(SegmentationMixin._ensure_blank_labels, ns)
    assert ns._ensure_blank_labels() is stale, (
        "the lazy rebuild is not a repair path for a stale mask — it only fills an EMPTY key")


# --------------------------------------------------------------------------------------------
# The SHARED-KEY hazard: the same state["labels"] is populated by several paths, and they must
# agree on what belongs in it.
# --------------------------------------------------------------------------------------------
def test_the_reconstruction_includes_excluded_cells():
    """`state["labels"]` is shared between the Explore BF overlay and targeting's blank placement.

    `_auto_pick_blanks` reads label 0 as BACKGROUND when choosing pixels for blank reference
    spectra. Explore previously rasterized only NON-excluded cells into this same key, so whichever
    path populated it first decided whether an excluded cell's pixels counted as background — and if
    Explore won that race, a blank could be placed ON TOP OF A REAL CELL and contaminate the
    background reference. Excluding a cell is a gating decision about ANALYSIS; it does not stop the
    cell physically being there.

    Distinct id values (7 kept, 9 excluded) so a wrong binding cannot pass by coincidence."""
    from raman.imaging.fl_channels import outlines_to_labels

    cells = [
        {"id": 7, "outline": [[2, 2], [8, 2], [8, 8], [2, 8]]},
        {"id": 9, "outline": [[15, 15], [25, 15], [25, 25], [15, 25]], "excluded": True},
    ]
    full = outlines_to_labels(cells, (30, 30))
    assert full[20, 20] == 9, "the excluded cell must occupy its pixels in the mask"

    # what the excluded-filtered reconstruction would have produced
    filtered = outlines_to_labels([c for c in cells if not c.get("excluded")], (30, 30))
    assert filtered[20, 20] == 0, "control: filtering really does leave those pixels as background"

    # ...and background is exactly what the blank picker looks for
    from raman.targeting.targeting import pick_blank_pixels
    import numpy as _np
    roi = _np.ones((30, 30), dtype=bool)
    picked_filtered = pick_blank_pixels(filtered, roi, 40)
    on_excluded_cell = [(x, y) for x, y in picked_filtered if full[int(y), int(x)] == 9]
    assert on_excluded_cell, (
        "expected the filtered mask to let blanks land on the excluded cell — if this fails the "
        "hazard may have been closed elsewhere and this test needs revisiting")
    picked_full = pick_blank_pixels(full, roi, 40)
    assert not [(x, y) for x, y in picked_full if full[int(y), int(x)] != 0], \
        "with every cell rasterized, no blank may land on a cell"


def test_explore_reconstruction_uses_the_unfiltered_cell_list():
    """Static guard on the Explore path itself: it must pass the FULL mosaic_cells to
    outlines_to_labels, not the excluded-filtered local list."""
    import ast
    import os
    src = open(os.path.join(os.path.dirname(__file__), "..", "app", "explore_window.py"),
               encoding="utf-8").read()
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)
             and n.func.attr == "outlines_to_labels"]
    assert calls, "no outlines_to_labels call found in explore_window"
    for c in calls:
        arg = ast.unparse(c.args[0])
        assert "mosaic_cells" in arg, (
            f"explore_window rasterizes {arg!r} into the SHARED labels key; it must pass the full "
            "mosaic_cells so excluded cells still occupy their pixels (blank placement reads "
            "label 0 as background)")


# --------------------------------------------------------------------------------------------
# Findings from the adversarial review of the first version of this fix.
# --------------------------------------------------------------------------------------------
def test_nucleus_cell_status_is_invalidated_too():
    """`nucleus_cell_status` is a {cell_id: "auto"|"relaxed"|"none"} map, so it is stale in exactly
    the same way as the mask — and it converts into something worse than a wrong highlight.

    `_on_exclude_no_nucleus` excludes every cell whose status is "none", and an excluded cell's
    Raman is dropped from EVERY downstream viewer and statistic at the ingest choke-point, with an
    audit row recording it as a legitimate no-nucleus exclusion. A stale map therefore removes the
    WRONG cells from the dataset permanently, plausibly, and auditably — with no error raised.

    Invisible at re-segmentation time: `_recompute_spatial_gates` reads the map, but fresh cells
    carry no `excl_reason`, so nothing looks wrong until the operator later clicks "Exclude cells
    with no nucleus"."""
    ns = _ns({"nucleus_cell_status": {1: "auto", 2: "none", 3: "relaxed"},
              "mosaic_cells": [{"id": i} for i in (1, 2, 3)]})
    ns._apply_segmentation_result([{"id": 1}, {"id": 2}])
    assert ns._state["nucleus_cell_status"] is None, (
        "a cell-id-keyed nucleus status map survived re-segmentation; the next "
        "'exclude cells with no nucleus' would drop the WRONG cells from all analysis")


def test_the_nucleus_pixel_mask_is_NOT_cleared():
    """CONTROL, and a real distinction: the nucleus MASK is a pixel mask and stays spatially valid
    across a re-segmentation — only the ID-KEYED status has to be re-derived. Clearing the mask
    would throw away an expensive aiSEGcell run for no reason."""
    mask = np.ones((8, 8), dtype=bool)
    ns = _ns({"nucleus_mask": mask, "nucleus_cell_status": {1: "auto"}})
    ns._apply_segmentation_result([{"id": 1}])
    assert ns._state["nucleus_mask"] is mask


def test_flatfield_cell_mask_survives_the_labels_clear():
    """REGRESSION GUARD for a bug this fix ITSELF introduced.

    `_on_compute_readouts` was the one place in this module that read `state["labels"]` directly
    instead of through `_ensure_blank_labels()` (lines 509/618/871 all use the rebuild). `cell_mask`
    is the term that removes cell pixels from the background sample in `estimate_flatfield`; passing
    None silently skips cell exclusion, so the illumination model is fitted over a background that
    still contains every bright stained cell and the divisor is inflated where cells are dense —
    biasing the stored per-cell FL LOW exactly there.

    That mattered little while the key was only ever empty on a fresh segmentation. But clearing it
    deliberately made the degraded path reachable in the one case where a real mask HAD been
    present, and `_apply_segmentation_result` ends by telling the operator the readouts are stale —
    i.e. prompts exactly the recompute that was degraded.

    Static, because the compute path needs a Qt window, an FL stack and a real flat-field fit."""
    import ast
    import inspect
    import textwrap
    src = textwrap.dedent(inspect.getsource(SegmentationMixin._on_compute_readouts))
    tree = ast.parse(src)
    # BOTH access forms: a plain `self._state["labels"]` subscript would reintroduce the exact bug
    # and sail past a .get()-only walker.
    reads_raw_key = [
        n for n in ast.walk(tree)
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get" and n.args
            and isinstance(n.args[0], ast.Constant) and n.args[0].value == "labels")
        or (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)
            and n.slice.value == "labels")
    ]
    assert not reads_raw_key, (
        "_on_compute_readouts reads state['labels'] directly; it must go through "
        "_ensure_blank_labels() so the flat-field estimate still excludes cells after the mask "
        "has been cleared by a re-segmentation")
    assert any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "_ensure_blank_labels" for n in ast.walk(tree)), \
        "_on_compute_readouts must obtain the mask via _ensure_blank_labels()"


def test_status_from_mask_does_not_forge_manual_provenance_after_an_invalidation():
    """A cleared status map must not make the next nucleus edit relabel everything as operator-drawn.

    `status_from_mask` defaults an overlapping cell with no prior entry to "manual", which is right
    when the map EXISTS and this one cell just gained a nucleus by editing. But after a
    re-segmentation the whole map is invalidated, so EVERY cell has no prior entry, and the first
    hand-edit rewrote the entire map to "manual" — recording an aiSEGcell segmentation as
    operator-drawn, in the field that is precisely the provenance, and persisting it.

    Nothing surfaced it: gating only tests != "none", so the forged values changed no behaviour.

    Distinct sentinel statuses in the prior map so the preserve path is checked at the same time."""
    from raman.imaging import nucleus_seg

    labels = np.zeros((10, 30), dtype=np.int32)
    labels[2:8, 2:8] = 1
    labels[2:8, 12:18] = 2
    labels[2:8, 22:28] = 3
    mask = np.zeros((10, 30), dtype=bool)
    mask[3:7, 3:7] = True             # cell 1 has a nucleus
    mask[3:7, 13:17] = True           # cell 2 has a nucleus
    #                                   cell 3 has none

    # map ABSENT (post-invalidation): overlaps came from the retained segmenter mask, not an edit
    got = nucleus_seg.status_from_mask(mask, labels, [1, 2, 3], None)
    assert got == {1: "auto", 2: "auto", 3: "none"}, got

    # map PRESENT but this cell missing: it genuinely just gained a nucleus by editing
    got2 = nucleus_seg.status_from_mask(mask, labels, [1, 2, 3], {1: "relaxed"})
    assert got2 == {1: "relaxed", 2: "manual", 3: "none"}, got2


# ---- A focal-band plan names the OLD cells, so a re-segmentation must withdraw it -----------------

def _band_ns(with_plan=True):
    """The REAL AppState (``band_plan`` and ``selected_band`` are routed fields, and the band field /
    fill live on ``state.analysis`` — a dict stand-in routes none of that), carrying a plan computed over
    the PREVIOUS segmentation's cells 1-3, band 0 selected, and its overlay caches populated."""
    from raman.core.app_state import AppState
    ns = MagicMock()
    ns._state = AppState()
    ns._state["mosaic_cells"] = [{"id": i} for i in (1, 2, 3)]
    if with_plan:
        ns._state["band_plan"] = {"cells": [{"id": i} for i in (1, 2, 3)], "cell_ids": [1, 2, 3],
                                  "band_cells": {0: [1, 2], 1: [3]}, "max_per_well": 0}
        ns._state["selected_band"] = 0
        ns._state.analysis.band_field = np.zeros((4, 4))
        ns._state.analysis.band_fill_rgba = np.zeros((4, 4, 4))
    ns._apply_segmentation_result = types.MethodType(
        SegmentationMixin._apply_segmentation_result, ns)
    return ns


def _logged(ns):
    return " | ".join(str(c.args[0]) for c in ns._log.call_args_list if c.args)


def test_resegmentation_withdraws_the_focal_band_plan_that_names_the_old_cells():
    """THE REGRESSION GUARD. The plan holds the OLD cells and ids (``cells``, ``cell_ids``,
    ``band_cells``); after a whole-slide re-segmentation renumbers from 1, id 2 names a different
    physical cell, so an Export of the still-selected band would write the old cells under ids that now
    mean other cells — measured on the Add Tiff File route (A3's 21 cells written into
    slide_after_band_00_z+104.7.csv) and fixed there only. Mutation-prove by deleting the
    ``band_plan = None`` line in ``_apply_segmentation_result``: this must go RED."""
    ns = _band_ns()
    ns._apply_segmentation_result([{"id": 1}, {"id": 2}])        # renumbered, a different cell set
    assert ns._state["band_plan"] is None, "a band plan over the previous cells survived re-segmentation"
    assert ns._state["selected_band"] is None, "a band stayed selected, so Export would still write it"
    assert ns._state.analysis.band_field is None and ns._state.analysis.band_fill_rgba is None, \
        "the band overlay caches belonged to the withdrawn plan"
    said = _logged(ns)
    assert "Compute Bands" in said, f"the operator must be told to press Compute Bands again: {said!r}"
    status = " ".join(str(c.args[0]) for c in ns._lbl_fb_status.setText.call_args_list if c.args)
    assert "Compute Bands" in status, f"the band status line must say so too: {status!r}"
    assert ns._refresh_band_list.called, "the band list still shows the withdrawn plan's bands"


def test_resegmentation_with_no_band_plan_says_nothing_about_bands():
    """CONTROL: the withdrawal is for a plan that EXISTS. With none, nothing about bands is logged or
    refreshed — otherwise a green result above could come from an unconditional message."""
    ns = _band_ns(with_plan=False)
    ns._apply_segmentation_result([{"id": 1}, {"id": 2}])
    assert ns._state["band_plan"] is None
    assert "Compute Bands" not in _logged(ns), _logged(ns)
    assert not ns._lbl_fb_status.setText.called
    assert ns._state["mosaic_cells"] == [{"id": 1}, {"id": 2}], "control: the new cells were installed"


def test_a_RESEGMENTATION_clears_the_debris_reason_the_last_press_left(monkeypatch):
    """OP-1. The line beside Remove Debris is a statement about the LAST PRESS, and a re-segmentation
    renumbers every cell from 1 -- so whatever it said about "6 of 18 object(s) are already excluded as
    debris" names cells that no longer exist. Measured in the real window (scene T6): new cells put in
    state and the canvas redrawn, and the panel still read "well B2 holds no cells".

    Mutation-prove by deleting the ``_set_debris_reason(None)`` call in ``_apply_segmentation_result``."""
    ns = _ns({"mosaic_cells": [{"id": i} for i in (1, 2, 3)]})
    ns._apply_segmentation_result([{"id": 1}, {"id": 2}], for_well=None)

    said = [c.args[0] if c.args else None for c in ns._set_debris_reason.call_args_list]
    assert said, "a re-segmentation never touched the line, so it goes on naming cells that are gone"
    assert not said[-1], f"the stale debris reason survived a re-segmentation: {said!r}"
