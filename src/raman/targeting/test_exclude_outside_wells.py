"""On a slide with wells, a cell whose centre is outside every well is never a laser target.

Herb's 2026-09-20 culture array showed Cellpose outlines all over the PDMS between the wells: a
whole-slide segmentation finds debris there, and every one of those objects was a target, exported
untagged because it belonged to no well. The segmentation can be kept inside the wells (the per-well
path), but a segmentation that ALREADY exists, a hand-drawn cell, or a well moved after segmenting
still leaves cells outside every well. So the geometry itself excludes them, through the same
exclusion machinery as the debris rule and the gate polygons:

* ``excl_reason = "outside_wells"`` — its own reason, re-derived from the wells on every recompute, so
  a circle that is added, moved, resized or removed frees or excludes cells, audited both ways;
* a circle whose row has no name yet is still a WELL: geometry decides, not naming;
* blanks are not cells and are never touched;
* the planner never writes an untagged CELL on a slide with wells, and a cell inside a well that has
  no name blocks the export until the operator names it;
* each kept cell's dot is drawn in its well's colour, so membership can be checked by eye.
"""
from __future__ import annotations

import hashlib
import json
import os
import types
from unittest.mock import MagicMock

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.session.pointlist_results import parse_point_name
from raman.targeting.targeting_acquisition import AcquisitionMixin
from raman.targeting.test_debris_gating import _audited
from raman.targeting.test_export_unification import _Spin, _StubWindow

OUT = "outside_wells"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """A modal box under ``offscreen`` blocks forever with no event loop to close it, so a regression
    that reaches one must FAIL here, not hang the run."""
    from raman.app import dialogs

    def _refuse(*_a, **_k):
        raise AssertionError("a modal dialog was opened")
    monkeypatch.setattr(dialogs, "confirm", _refuse)
    monkeypatch.setattr(dialogs, "warn", _refuse)


# --------------------------------------------------------------------------- #
# a single image with NO wells: the export must be byte-for-byte what it was   #
# --------------------------------------------------------------------------- #
#
# Every input here is deliberately varied — an outline so Points/cell samples inside it, a manual and a
# debris exclusion, a cell outside the landmark hull, a blank — so a change to any of the paths this
# item touches (the planner's exclusion counts, the stamping, the blank naming) moves the bytes.

_LM_PIXEL = [(10.0, 10.0), (190.0, 15.0), (185.0, 192.0), (12.0, 188.0)]


def _square(cx, cy, h=15.0):
    return [[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]]


def _single_image_state():
    from raman.core.app_state import AppState
    st = AppState()
    st["bf_img"] = np.zeros((256, 256), dtype=np.uint8)
    st["landmarks"] = [{"label": f"L{i}", "pixel": [px, py],
                        "stage": [1.7 * px + 1234.5, 1.7 * py - 987.25], "z": None}
                       for i, (px, py) in enumerate(_LM_PIXEL)]
    st["mosaic_cells"] = [
        {"id": 1, "x": 50.0, "y": 60.0, "area_px": 144.0, "outline": _square(50.0, 60.0)},
        {"id": 2, "x": 120.0, "y": 80.0, "area_px": 144.0, "outline": _square(120.0, 80.0)},
        {"id": 3, "x": 90.0, "y": 150.0, "area_px": 144.0, "outline": _square(90.0, 150.0),
         "excluded": True, "excl_reason": "manual"},
        {"id": 4, "x": 140.0, "y": 140.0, "area_px": 30.0, "outline": _square(140.0, 140.0, 2.0),
         "excluded": True, "excl_reason": "debris", "debris_metrics": {"area_px": 30.0},
         "debris_policy": {"rule": "debris/1"}},
        {"id": 5, "x": 250.0, "y": 250.0, "area_px": 144.0, "outline": _square(250.0, 250.0)},
    ]
    st["blank_px"] = [[70.0, 100.0]]
    st["blank_ids"] = [1]
    st["blank_seq"] = 1
    st["fl"] = {"gates": {}}
    return st


class _BlankWin(_StubWindow):
    """The export stand-in with the REAL blank builder, so a blank's name is part of the bytes."""
    _build_blank_targets = AcquisitionMixin._build_blank_targets


def _single_image_export(tmp_path):
    """``(csv bytes, manifest counts)`` of the whole-population export of the single image."""
    out = os.path.join(str(tmp_path), "single.csv")
    win = _BlankWin(_single_image_state(), out, npts=2)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    with open(out, "rb") as f:
        data = f.read()
    with open(os.path.splitext(out)[0] + ".manifest.json", encoding="utf-8") as f:
        counts = json.load(f)["counts"]
    return data, counts


#: The single image's export, recorded on be42e39 — the commit before any of this — by running
#: :func:`_single_image_export` there. A slide with no wells must come out byte for byte the same.
_SINGLE_IMAGE_CSV_SHA256 = "3f04fd915660144e88490d93433aeb93300fd9d199cd65abce4443820144b704"
# Re-derived 2026-10-02: the landmark hull gave way to the targeting-accuracy region, and c5 — just beyond
# the landmarks, expected error under the 10 um limit — is now exported (its two points before the blank).
_SINGLE_IMAGE_ROWS = ["c1_p0,1319.5000,-885.2500", "c1_p1,1336.1600,-885.2500",
                      "c2_p0,1438.5000,-851.2500", "c2_p1,1455.1600,-851.2500",
                      "c5_p0,1659.5000,-562.2500", "c5_p1,1676.1600,-562.2500",
                      "blank_001,1353.5000,-817.2500"]
_SINGLE_IMAGE_COUNTS = {
    "input": 5, "excluded_manual": 1, "excluded_debris": 1, "matched": 3, "dropped_outside_hull": 0,
    "dropped_outside_hull_by_well": {}, "gate_excluded": 0, "over_per_well_cap": 0,
    "max_cells_per_well": 0, "cells_exported": 3, "cell_points": 6, "blanks": 1, "blanks_written": 1,
    "total_spectra": 7}


def test_a_single_image_with_no_wells_exports_byte_for_byte_what_it_did_before(tmp_path):
    data, counts = _single_image_export(tmp_path)
    assert data.decode("latin-1").splitlines() == _SINGLE_IMAGE_ROWS
    assert hashlib.sha256(data).hexdigest() == _SINGLE_IMAGE_CSV_SHA256
    assert counts == _SINGLE_IMAGE_COUNTS, (
        f"the manifest of an image with no wells changed — a key was added or a count moved: {counts}")


# --------------------------------------------------------------------------- #
# the membership test, vectorised                                               #
# --------------------------------------------------------------------------- #

def test_the_vectorised_membership_puts_every_point_where_region_of_point_does():
    """The recompute and the canvas run membership over every cell on every drag, so it is vectorised;
    it must still be the SAME rule, boundaries included, as the one the export files cells by."""
    from raman.session.capture_split import (normalize_well_shapes, outline_index_of_cells,
                                             region_of_point)
    regions = {"A1": (10.0, 10.0, 80.0, 80.0), "A2": (60.0, 10.0, 80.0, 80.0),
               "B1": (0.0, 100.0, 50.0, 40.0)}
    shapes = normalize_well_shapes({"A1": {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 40.0},
                                    "A2": {"kind": "circle", "cx": 100.0, "cy": 50.0, "r": 40.0}})
    rng = np.random.default_rng(20260921)
    pts = [(float(x), float(y)) for x, y in rng.uniform(-5.0, 150.0, size=(4000, 2))]
    # ...and the points where a rule decides on an edge: rims, box edges, the shared corner, the tie.
    pts += [(90.0, 50.0), (10.0, 50.0), (50.0, 10.0), (50.0, 90.0), (0.0, 100.0), (50.0, 140.0),
            (75.0, 50.0), (60.0, 50.0), (140.0, 50.0), (100.0, 90.0), (50.0, 140.0 + 1e-9)]
    cells = [{"x": x, "y": y} for x, y in pts] + [{"x": None, "y": 5.0}, {"y": 5.0},
                                                   {"x": float("nan"), "y": 50.0}]
    order = sorted(regions)
    idx = outline_index_of_cells(cells, [(regions[w], shapes.get(w)) for w in order])
    got = [order[i] if i >= 0 else None for i in idx]
    want = [region_of_point(regions, c.get("x"), c.get("y"), shapes) for c in cells]
    assert got == want
    assert got[-3:] == [None, None, None], "a cell with no usable centre is in no well"
    assert {w for w in got if w} == {"A1", "A2", "B1"}, "control: every well was actually reached"


# --------------------------------------------------------------------------- #
# a synthetic slide: two named wells, one circle nobody has named yet          #
# --------------------------------------------------------------------------- #

_EXTENT = (300.0, 130.0)
_FIT = {"rms_px": 1.0, "inlier_frac": 0.99, "radius_fixed": False}
_A1 = {"kind": "circle", "cx": 50.0, "cy": 50.0, "r": 40.0, "fit": dict(_FIT),
       "detector": "well_detection/1"}
_A2 = dict(_A1, cx=150.0)
_W3 = dict(_A1, cx=250.0)                       # a circle whose row says "Choose a well": Find Wells
                                                # left it unnamed, or the operator cleared its name
_COLOURS = [(230, 159, 0), (0, 114, 178), (0, 158, 115)]


def _roi(circle):
    r = float(circle["r"])
    x, y = float(circle["cx"]) - r, float(circle["cy"]) - r
    return types.SimpleNamespace(pos=lambda: (x, y), size=lambda: (2.0 * r, 2.0 * r))


def _combo(well_id):
    return types.SimpleNamespace(currentData=lambda: well_id)


def _row(circle, colour):
    return types.SimpleNamespace(_well_circle=dict(circle), _region_color=colour)


def _three_rows():
    """The three rows of the Slide Wells panel, as ``(roi, combo, row)`` like the live ones."""
    return [(_roi(c), _combo(w), _row(c, col))
            for c, w, col in zip((_A1, _A2, _W3), ("A1", "A2", ""), _COLOURS)]


def _slide_cells():
    return [
        {"id": 1, "x": 52.0, "y": 48.0},             # in A1
        {"id": 2, "x": 148.0, "y": 55.0},            # in A2
        {"id": 3, "x": 250.0, "y": 52.0},            # in the circle nobody has named yet
        {"id": 4, "x": 100.0, "y": 105.0},           # on the PDMS below and between A1 and A2
        {"id": 5, "x": 16.0, "y": 14.0},             # in A1's BOX corner, outside its disc
        {"id": 6, "x": 200.0, "y": 120.0, "excluded": True, "excl_reason": "manual"},   # clicked away
    ]


def _slide_ns(cells, rows, *, state=None, extent=_EXTENT):
    """The window, as far as a change to the wells reaches: the REAL sync every outline's drag, name
    and Remove ends in, the REAL gate recompute, and the REAL cell drawing onto REAL scatter items (what
    is on the canvas is read back off them). Everything else is a MagicMock."""
    import pyqtgraph as pg
    from raman.core.app_state import AppState
    from raman.targeting.targeting_gating import GatingMixin
    from raman.targeting.targeting_segmentation import SegmentationMixin
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin
    ns = MagicMock()
    ns._state = AppState()
    ns._state["mosaic_cells"] = cells
    ns._state["region_polys"] = []
    ns._state["include_polys"] = []
    ns._state["nucleus_cell_status"] = {}
    for k, v in (state or {}).items():
        ns._state[k] = v
    ns._slide_region_rows = list(rows)
    ns._bf_extent = lambda: extent
    ns._circle_state = SlideRegionsMixin._circle_state
    for name, owner in (("_sync_slide_regions_from_boxes", SlideRegionsMixin),
                        ("_report_membership_change", SlideRegionsMixin),
                        ("_regate_cells_for_wells", SlideRegionsMixin),
                        ("_recompute_spatial_gates", GatingMixin),
                        ("_show_mosaic_cells", SegmentationMixin)):
        setattr(ns, name, types.MethodType(getattr(owner, name), ns))
    ns._mosaic_cells_item = pg.ScatterPlotItem()
    ns._mosaic_region_dots_item = pg.ScatterPlotItem()
    return ns


def _by_id(cells):
    return {c["id"]: c for c in cells}


def _audit_rows(ns):
    return sorted((c["id"], action) for c, action in _audited(ns))


def test_control_a_slide_with_no_wells_excludes_nothing(_app):
    cells = _slide_cells()
    ns = _slide_ns(cells, [])
    ns._recompute_spatial_gates()
    assert [c.get("excl_reason") for c in cells] == [None, None, None, None, None, "manual"]
    assert _audit_rows(ns) == []


def test_the_wells_exclude_every_cell_outside_them_with_a_reason_of_their_own(_app):
    """What Find Wells, a drag, choosing a well and Remove all end in: the sync. The cells a whole-slide
    segmentation left on the PDMS are excluded there, with no segmentation re-run."""
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    by = _by_id(cells)
    assert by[4]["excluded"] is True and by[4]["excl_reason"] == OUT
    assert by[5]["excluded"] is True and by[5]["excl_reason"] == OUT, \
        "a well's box corner is PDMS: its DISC decides"
    assert not by[1].get("excluded") and not by[2].get("excluded")
    assert by[6]["excl_reason"] == "manual", "the operator's own exclusion keeps its own reason"
    assert _audit_rows(ns) == [(4, "excluded_outside_wells"), (5, "excluded_outside_wells")]
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "2 cells lie outside every well" in said, said


def test_a_circle_whose_row_has_no_name_yet_is_a_well(_app):
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    assert not _by_id(cells)[3].get("excluded"), "geometry decides, not naming"
    # The control: take that circle off the image, and the same cell IS outside every well.
    ns._slide_region_rows = ns._slide_region_rows[:2]
    ns._sync_slide_regions_from_boxes()
    assert _by_id(cells)[3]["excl_reason"] == OUT


def test_the_wells_the_state_records_count_when_no_outline_is_drawn(_app):
    """A slide whose wells are in the state but not (yet) on the panel — the headless harness, or any
    reader before the rows are rebuilt — is still a slide with wells."""
    cells = _slide_cells()
    ns = _slide_ns(cells, [], state={"slide_regions": {"A1": (10.0, 10.0, 80.0, 80.0),
                                                       "A2": (110.0, 10.0, 80.0, 80.0)},
                                     "slide_region_wells": {"A1": _A1, "A2": _A2}})
    ns._recompute_spatial_gates()
    by = _by_id(cells)
    assert not by[1].get("excluded") and not by[2].get("excluded")
    assert [by[i]["excl_reason"] for i in (3, 4, 5)] == [OUT, OUT, OUT]


def test_a_well_opened_from_the_slide_excludes_what_lies_outside_its_own_circle(_app):
    """A well opened off a slide records its circle in its own frame and no slide regions. The crop's
    corners are PDMS all the same, and a re-segmentation of the well finds objects there."""
    circle = {"kind": "circle", "cx": 40.0, "cy": 40.0, "r": 40.0}
    cells = [{"id": 1, "x": 40.0, "y": 42.0}, {"id": 2, "x": 3.0, "y": 4.0}]
    ns = _slide_ns(cells, [], state={"slide_region_wells": {"A1": circle}}, extent=(80.0, 80.0))
    ns._recompute_spatial_gates()
    assert not cells[0].get("excluded")
    assert cells[1]["excl_reason"] == OUT, "the crop's corner is outside the well"
    # No circle is drawn for it, so there is no colour to give its cells: the one layer colour stays.
    ns._show_mosaic_cells()
    assert _dots(ns._mosaic_cells_item) == [(40.0, 42.0)]
    assert list(ns._mosaic_cells_item.data["brush"]) == [None]


def test_outside_every_well_is_the_reason_even_under_an_exclude_region(_app, monkeypatch):
    """A cell off every well is outside the SAMPLE, whatever else is drawn over it, so that is the reason
    it is counted under — and it moves to the polygon's reason once a well covers it (next test)."""
    from raman.imaging import fl_channels
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._state["region_polys"] = [[[90, 95], [110, 95], [110, 115], [90, 115]]]
    monkeypatch.setattr(fl_channels, "cells_in_polygon", lambda cs, p: {4})
    ns._sync_slide_regions_from_boxes()
    assert _by_id(cells)[4]["excl_reason"] == OUT


def test_moving_a_circle_frees_the_cells_it_now_covers_and_excludes_the_ones_it_left(_app):
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    ns._append_exclusion_logs.reset_mock()
    ns._append_exclusion_log.reset_mock()
    ns._log.reset_mock()
    ns._mark_dirty.reset_mock()
    ns._state["acquired_points_disp"] = ["a measured cell's dots, drawn for the old exclusions"]
    ns._state["nucleus_point_disp"] = ["the same, for the nucleus/cytoplasm labels"]
    # The operator drags the UNNAMED circle off cell 3 and onto the PDMS cell at (100, 105). Nothing
    # committed changes (that circle is in no well yet), so only the exclusions can mark the session.
    roi, combo, row = ns._slide_region_rows[2]
    ns._slide_region_rows[2] = (_roi(dict(_W3, cx=100.0, cy=95.0)), combo, row)
    ns._sync_slide_regions_from_boxes()
    by = _by_id(cells)
    assert by[4].get("excluded") is False and "excl_reason" not in by[4], "freed, reason and all"
    assert by[3]["excl_reason"] == OUT
    assert _audit_rows(ns) == [(3, "excluded_outside_wells"), (4, "restored_outside_wells")]
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "1 cell a well now covers is back" in said, said
    ns._mark_dirty.assert_called()                      # the saved cell set changed
    # ...and propagated like every other exclusion change: the point cache that draws measured cells'
    # dots, the status fills and the coverage tally.
    assert ns._state.get("acquired_points_disp") is None
    assert ns._state.get("nucleus_point_disp") is None
    ns._refresh_nucleus_points.assert_called()
    ns._rerender_coverage.assert_called()
    ns._refresh_cov_counts.assert_called()
    ns._apply_layer_display.assert_called()


def test_removing_every_well_returns_every_cell_it_had_excluded(_app):
    """Reversible: the exclusion stands only while the geometry says so, and nothing is deleted."""
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    ns._append_exclusion_logs.reset_mock()
    ns._slide_region_rows = []
    ns._sync_slide_regions_from_boxes()
    assert [c.get("excluded") for c in cells] == [False, False, False, False, False, True]
    assert _by_id(cells)[6]["excl_reason"] == "manual"
    assert _audit_rows(ns) == [(4, "restored_outside_wells"), (5, "restored_outside_wells")]


def test_a_cell_freed_by_a_circle_but_still_under_an_exclude_region_says_so(_app, monkeypatch):
    from raman.imaging import fl_channels
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    ns._append_exclusion_logs.reset_mock()
    ns._state["region_polys"] = [[[90, 95], [110, 95], [110, 115], [90, 115]]]
    monkeypatch.setattr(fl_channels, "cells_in_polygon", lambda cs, p: {4})
    roi, combo, row = ns._slide_region_rows[2]
    ns._slide_region_rows[2] = (_roi(dict(_W3, cx=100.0, cy=95.0)), combo, row)
    ns._sync_slide_regions_from_boxes()
    assert _by_id(cells)[4]["excl_reason"] == "region"
    assert (4, "restored_outside_wells_but_gated") in _audit_rows(ns)


# ---- what the operator sees --------------------------------------------------------------------

def _dots(item):
    xs, ys = item.getData()
    return list(zip((float(v) for v in xs), (float(v) for v in ys)))


def test_each_kept_cell_is_drawn_in_its_wells_colour_and_the_rest_grey(_app):
    """The colour the Slide Wells panel gives a well's circle and row, on each of its cells' dots — so
    an operator can check by eye which well a cell was counted into."""
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    item = ns._mosaic_cells_item
    colours = [b.color().getRgb()[:3] for b in item.data["brush"]]
    assert dict(zip(_dots(item), colours)) == {(52.0, 48.0): _COLOURS[0], (148.0, 55.0): _COLOURS[1],
                                               (250.0, 52.0): _COLOURS[2]}
    assert sorted(_dots(ns._mosaic_region_dots_item)) == [(16.0, 14.0), (100.0, 105.0)], \
        "the cells outside every well are drawn in the grey automatic-exclusion style, not dropped"


def test_a_cell_carried_into_another_well_takes_that_wells_colour(_app):
    """No exclusion changes here — every cell stays inside a well — yet two cells change wells, so the
    canvas must be redrawn all the same, or the colours would say the old membership."""
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    before = [(c.get("excluded"), c.get("excl_reason")) for c in cells]
    rows = ns._slide_region_rows
    rows[1] = (_roi(dict(_A2, cx=250.0)), rows[1][1], rows[1][2])      # A2's circle onto cell 3
    rows[2] = (_roi(dict(_W3, cx=150.0)), rows[2][1], rows[2][2])      # the unnamed one onto cell 2
    ns._sync_slide_regions_from_boxes()
    assert [(c.get("excluded"), c.get("excl_reason")) for c in cells] == before
    item = ns._mosaic_cells_item
    got = dict(zip(_dots(item), (b.color().getRgb()[:3] for b in item.data["brush"])))
    assert got[(148.0, 55.0)] == _COLOURS[2] and got[(250.0, 52.0)] == _COLOURS[1], got


def test_no_well_and_no_kept_cell_is_drawn_in_the_grey_of_the_excluded_cells(_app, monkeypatch):
    """Every automatic exclusion, a cell outside every well among them, is drawn grey. The Slide Wells
    palette once gave its 8th outline a dark grey: on the culture array well B3's circle was grey and its
    69 KEPT cells looked like the 749 excluded on the PDMS, so the one by-eye check of which cells are
    kept gave the wrong answer. Found by the real Find Wells on 18 wells (3 x 6), so the palette wraps
    twice, and read back off the ROI pens, the rows and the dot brushes."""
    from raman.targeting.targeting_slide_regions import well_dot_brushes
    from raman.targeting.test_slide_wells_panel import _find_wells
    wells = [{"cx": 400.0 + 700.0 * c, "cy": 400.0 + 700.0 * r, "r": 300.0, "fit": dict(_FIT),
              "row": r, "col": c} for r in range(3) for c in range(6)]
    f, _cov, _host = _find_wells(_app, monkeypatch, wells=wells, expected=18)
    rows = f._slide_region_rows
    assert len(rows) == 18, "control: every well is on the panel"
    pens = [tuple(roi.pen.color().getRgb()[:3]) for roi, _c, _r in rows]
    assert pens == [tuple(row._region_color) for _r, _c, row in rows], "control: a row's swatch is its pen"
    one_cell_per_well = [{"x": w["cx"], "y": w["cy"]} for w in wells]
    dots = [b.color().getRgb()[:3] for b in well_dot_brushes(f, one_cell_per_well)]
    assert dots == pens, "control: each well's kept cell takes its circle's colour"
    grey = [f"Well {i}" for i, (r, g, b) in enumerate(pens, start=1) if r == g == b]
    assert grey == [], f"drawn grey, like the excluded cells: {grey}"
    assert len(set(pens)) > 1 and all(pens[i] != pens[i + 1] for i in range(17)), \
        "neighbouring wells must still differ in colour"


def test_with_no_wells_every_dot_keeps_the_one_layer_colour(_app):
    cells = _slide_cells()
    ns = _slide_ns(cells, [])
    ns._recompute_spatial_gates()
    ns._show_mosaic_cells()
    item = ns._mosaic_cells_item
    assert len(_dots(item)) == 5, "control: the kept cells are drawn"
    assert all(b is None for b in item.data["brush"]), "no per-cell colour off a well slide"


def test_the_segmentation_count_says_how_many_cells_lie_outside_every_well(_app):
    cells = _slide_cells()
    ns = _slide_ns(cells, _three_rows())
    ns._sync_slide_regions_from_boxes()
    text = ns._lbl_seg_count.setText.call_args[0][0]
    assert text == "6 cells segmented (3 excluded, 2 of them outside every well)", text


# --------------------------------------------------------------------------- #
# the export                                                                   #
# --------------------------------------------------------------------------- #

_SLIDE_LM = [(2.0, 2.0), (298.0, 4.0), (296.0, 128.0), (3.0, 126.0)]


def _slide_export_state(cells):
    """The synthetic slide, named A1 and A2, as the export reads it. The gate recompute has NOT run on
    these cells — the planner has to hold the line on its own."""
    from raman.core.app_state import AppState
    st = AppState()
    st["bf_img"] = np.zeros((130, 300), dtype=np.uint8)
    st["landmarks"] = [{"label": f"L{i}", "pixel": [px, py],
                        "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0], "z": None}
                       for i, (px, py) in enumerate(_SLIDE_LM)]
    st["mosaic_cells"] = cells
    st["slide_regions"] = {"A1": (10.0, 10.0, 80.0, 80.0), "A2": (110.0, 10.0, 80.0, 80.0)}
    st["slide_region_wells"] = {"A1": dict(_A1), "A2": dict(_A2)}
    st["blank_px"] = [[100.0, 110.0], [60.0, 60.0]]      # one between the wells, one inside A1
    st["blank_ids"] = [1, 2]
    st["blank_seq"] = 2
    st["fl"] = {"gates": {}}
    return st


def _names(path):
    import csv
    with open(path, newline="", encoding="latin-1") as f:
        return [row[0] for row in csv.reader(f) if row]


def test_the_slide_export_writes_no_untagged_cell_and_counts_what_it_left_out(tmp_path):
    out = os.path.join(str(tmp_path), "slide.csv")
    win = _BlankWin(_slide_export_state(_slide_cells()), out)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    parsed = [parse_point_name(n) for n in _names(out)]
    cells = [p for p in parsed if p.kind == "cell"]
    assert sorted((p.cell_id, p.well) for p in cells) == [(1, "A1"), (2, "A2")], (
        "a cell in no committed well reached the point list")
    with open(os.path.splitext(out)[0] + ".manifest.json", encoding="utf-8") as f:
        counts = json.load(f)["counts"]
    assert counts["excluded_outside_wells"] == 3, counts        # cells 3, 4 and 5
    assert counts["excluded_manual"] == 1, counts               # cell 6: the operator's, not the wells'


def test_blanks_placed_between_the_wells_are_still_exported(tmp_path):
    """A blank between wells is a deliberate substrate measurement, not a cell: it is never excluded,
    and it stays untagged because it belongs to no well."""
    out = os.path.join(str(tmp_path), "slide.csv")
    win = _BlankWin(_slide_export_state(_slide_cells()), out)
    assert not str(win._export_gated_targets()).startswith("ERROR")
    blanks = sorted((p.well or "", p.kind) for p in map(parse_point_name, _names(out))
                    if p.kind == "blank")
    assert blanks == [("", "blank"), ("A1", "blank")], blanks


def _unnamed_win(tmp_path):
    out = os.path.join(str(tmp_path), "slide.csv")
    win = _BlankWin(_slide_export_state(_slide_cells()), out)
    win._slide_region_rows = _three_rows()
    win._bf_extent = lambda: _EXTENT
    return win, out


def test_a_cell_inside_a_well_with_no_name_blocks_the_export_and_says_what_to_do(tmp_path):
    """Filed under no well its spectra would be lost; excluded, a cell that IS in a well would be. So
    the export is refused until the operator names that circle — or removes it."""
    win, out = _unnamed_win(tmp_path)
    reason = win._export_block(win._preview_plan())
    assert reason is not None and "Well 3" in reason, reason
    assert "Slide Wells" in reason and "remove" in reason.lower(), "the refusal names the next action"
    msg = win._export_with_confirm()
    assert str(msg).startswith("ERROR") and "Well 3" in msg, msg
    assert not os.path.exists(out), "nothing was written"


def test_naming_that_well_lifts_the_block(tmp_path):
    win, _out = _unnamed_win(tmp_path)
    win._slide_region_rows[2] = (win._slide_region_rows[2][0], _combo("A3"), win._slide_region_rows[2][2])
    win._state["slide_regions"] = dict(win._state["slide_regions"], A3=(210.0, 10.0, 80.0, 80.0))
    win._state["slide_region_wells"] = dict(win._state["slide_region_wells"], A3=dict(_W3))
    msg = win._export_with_confirm()
    assert not str(msg).startswith("ERROR"), msg


def test_a_well_opened_from_the_slide_still_exports_as_its_own_well(tmp_path):
    """Its bundle records its circle and no slide regions: the session IS the well, so its points go out
    untagged exactly as before, and the unnamed-well refusal — a statement about a slide — stays out."""
    st = _single_image_state()
    st["slide_region_wells"] = {"A1": {"kind": "circle", "cx": 100.0, "cy": 100.0, "r": 95.0}}
    out = os.path.join(str(tmp_path), "well.csv")
    from raman.targeting.targeting_slide_regions import unnamed_well_reason
    win = _BlankWin(st, out, npts=2)
    assert unnamed_well_reason(win) is None
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    assert {parse_point_name(n).well for n in _names(out)} == {None}


def test_a_focal_band_export_of_a_well_slide_writes_no_untagged_cell(tmp_path):
    """The band route reads the LIVE exclusions, which the gate recompute keeps: a cell on the slide
    between the wells never reaches a band file."""
    from raman.targeting.targeting_gating import GatingMixin
    from raman.targeting.test_per_well_export import _band_slide_state

    class _GateWin(_BlankWin, GatingMixin):
        pass

    st = _band_slide_state()
    st["mosaic_cells"] = list(st["mosaic_cells"]) + [{"id": 99, "x": 80.0, "y": 20.0}]
    win = _GateWin(st, os.path.join(str(tmp_path), "slide.csv"))
    win._band_tol_spin = _Spin(1.0)
    win._max_per_well_spin = _Spin(0)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    win._bf_extent = lambda: (128.0, 128.0)
    win._append_exclusion_logs = lambda *_a, **_k: None
    win._recompute_spatial_gates()
    assert _by_id(st["mosaic_cells"])[99]["excl_reason"] == OUT
    ok, note = win._compute_band_plan()
    assert ok, note
    names = []
    for band in sorted(st["band_plan"]["band_cells"]):
        assert "wrote" in win._export_one_band(int(band))
        names += _names(st["point_list_path"])
    cells = [parse_point_name(n) for n in names if parse_point_name(n).kind == "cell"]
    assert len(cells) == 8 and all(p.well in ("A1", "B1") for p in cells), cells
