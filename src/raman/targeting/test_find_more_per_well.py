"""Find More Cells in ONE chosen well (notebook 2026-09-21, "Find More Cells, Segment Cells and Remove Debris
in one chosen well").

Herb, testing the 15-well culture array: "an easy way to find more cells on a per well basis." Find More Cells
stepped one slide-wide rung and re-segmented EVERY well, discarding the cells of the wells he was already happy
with. Now "Apply to", under Segment Cells, names one well, and Segment Cells, Find More Cells, Find Fewer Cells
and Remove Debris act on that well alone, with the cell diameter and sensitivity in the boxes.

Driven through a REAL ``TargetingWindow`` on ``gui_flows.make_well_slide``'s 2 x 3 slide (the harness of
test_segment_inside_the_wells, real detector, wells named A1 to B3 by position). Cellpose alone is stood in, by
an engine that returns DIFFERENT cells on every call — another count and other positions — so a well that was
re-run can always be told from one that was not.
"""
import copy
import csv
import json

import pytest
from qtpy.QtWidgets import QApplication

from raman.imaging.segment_mosaic import SENSITIVITY_STEPS

_ALL = ["A1", "A2", "A3", "B1", "B2", "B3"]


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _square(x, y, h=4.0):
    return [[x - h, y - h], [x + h, y - h], [x + h, y + h], [x - h, y + h]]


def _stub_engine(monkeypatch):
    """The per-well engine, recording each call's wells, knobs and diameter. Call ``k`` returns ``2 + k`` cells
    per well, shifted by ``k`` px, numbered from 1 in sorted well order as the real engine numbers them."""
    from raman.imaging import segment_mosaic
    calls = []

    def _by_regions(image, regions, *, shapes=None, diameter=None, knobs=None, **_kw):
        calls.append({"wells": sorted(regions), "knobs": dict(knobs or {}), "diameter": diameter})
        k = len(calls)
        out = []
        for well in sorted(regions):
            s = (shapes or {}).get(well)
            assert s is not None, f"{well} was segmented without its circle"
            for j in range(2 + k):
                x, y = float(s["cx"]) - 25.0 + 7.0 * j + k, float(s["cy"]) - 10.0 + k
                out.append({"id": len(out) + 1, "x": x, "y": y, "area_px": 100 + k,
                            "outline": _square(x, y)})
        return out

    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", _by_regions)
    monkeypatch.setattr(segment_mosaic, "run_segmentation_job",
                        lambda *a, **k: pytest.fail("the whole-slide engine ran"))
    return calls


def _window(tmp_path, monkeypatch):
    from raman.targeting import targeting_gating
    from raman.targeting.test_segment_inside_the_wells import _well_slide_window
    monkeypatch.setattr(targeting_gating, "_exclusions_log_path",
                        lambda _state: str(tmp_path / "exclusions_log.csv"))
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    assert sorted(tw._state.get("slide_regions") or {}) == _ALL, "control: Find Wells named A1 to B3"
    tw._debris_decide = lambda metrics, policy: True       # a verdict on record stays debris
    # Find More steps Cellpose's thresholds; the default model is nucleus-seeded since 2026-10-01.
    tw._seg_model_combo.blockSignals(True)
    tw._seg_model_combo.setCurrentIndex(tw._seg_model_combo.findData("cpsam"))
    tw._seg_model_combo.blockSignals(False)
    return tw, logged, _stub_engine(monkeypatch)


def _in_well(tw, well):
    from raman.session.capture_split import cells_in_well
    return cells_in_well(tw._state.get("mosaic_cells") or [], well, tw._state.get("slide_regions"),
                         tw._state.get("slide_region_wells"))


def _choose(tw, well):
    combo = tw._seg_scope_combo
    idx = combo.findData(well or "")
    assert idx >= 0, f"{well!r} is not offered under Apply to: {[combo.itemText(i) for i in range(combo.count())]}"
    combo.setCurrentIndex(idx)


def _audit(tmp_path):
    path = tmp_path / "exclusions_log.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _frozen(cells):
    return json.dumps(sorted(cells, key=lambda c: c["id"]), sort_keys=True, default=str)


def _segmented(tmp_path, monkeypatch):
    """Every well segmented once at Cellpose's defaults; then, in A2 AND in B1, one cell excluded by hand and
    one excluded as debris, and a nucleus status for one cell of each."""
    from raman.imaging import debris_exclusion as dbx
    tw, logged, calls = _window(tmp_path, monkeypatch)
    tw._on_segment_mosaic()
    assert calls[-1]["wells"] == _ALL, f"control: the first press segments every well: {calls}"
    for well in ("A2", "B1"):
        manual, debris = _in_well(tw, well)[:2]
        manual["excluded"], manual["excl_reason"] = True, "manual"
        dbx.mark([debris], {debris["id"]: {"area_px": 100.0}}, policy={"rule": "stand-in"})
    tw._state["nucleus_cell_status"] = {str(_in_well(tw, w)[2]["id"]): "none" for w in ("A2", "B1")}
    tw._recompute_spatial_gates()
    return tw, logged, calls


# ---- the chooser -----------------------------------------------------------------------------------------

def test_apply_to_offers_all_wells_then_each_named_well(_app, tmp_path, monkeypatch):
    tw, _logged, _calls = _window(tmp_path, monkeypatch)
    combo = tw._seg_scope_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["All wells"] + [f"Well {w}" for w in _ALL]
    assert combo.currentData() == "", "All wells is the default"
    # a well un-named on the Slide Wells panel leaves the list
    row_combo = tw._slide_region_rows[1][1]
    gone = row_combo.currentData()
    row_combo.setCurrentIndex(row_combo.findData(""))
    assert combo.findData(gone) < 0, f"{gone} is not a well any more but is still offered"


def test_a_chosen_well_that_stops_being_a_well_goes_back_to_all_wells_and_says_so(_app, tmp_path, monkeypatch):
    tw, logged, _calls = _window(tmp_path, monkeypatch)
    _choose(tw, "A2")
    logged.clear()
    for _roi, row_combo, _row in tw._slide_region_rows:
        if row_combo.currentData() == "A2":
            row_combo.setCurrentIndex(row_combo.findData(""))
    assert tw._seg_scope_combo.currentData() == "", "the chooser still names a well that is gone"
    said = [m for m in logged if "A2" in m and "All wells" in m]
    assert said, "the operator must be told the chooser went back to All wells: " + " | ".join(logged)


def test_clicking_a_wells_name_on_the_slide_wells_panel_chooses_it(_app, tmp_path, monkeypatch):
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    tw, logged, _calls = _window(tmp_path, monkeypatch)
    _roi, row_combo, row = tw._slide_region_rows[4]
    assert tw._seg_scope_combo.currentData() == "", "control: nothing chosen yet"
    QTest.mouseClick(row._region_label, Qt.MouseButton.LeftButton)
    assert tw._seg_scope_combo.currentData() == row_combo.currentData() == "B2"
    # a circle with no well chosen cannot be chosen, and the operator is told what to do
    _roi, other_combo, other = tw._slide_region_rows[0]
    other_combo.setCurrentIndex(other_combo.findData(""))
    logged.clear()
    QTest.mouseClick(other._region_label, Qt.MouseButton.LeftButton)
    assert tw._seg_scope_combo.currentData() == "B2"
    assert any("no well chosen" in m and "row" in m for m in logged), logged


def test_a_new_image_starts_at_all_wells_without_a_word_about_the_old_one(_app, tmp_path, monkeypatch):
    from raman.app import gui_flows
    tw, logged, _calls = _window(tmp_path, monkeypatch)
    _choose(tw, "A2")
    logged.clear()
    path = gui_flows.make_well_slide(tmp_path / "second.tif", rows=2, cols=3, r=60, seed=1)
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    assert tw._seg_scope_combo.currentData() == "", "the old slide's well is still chosen on a new image"
    assert not [m for m in logged if "no longer one of this slide's wells" in m], logged


def test_the_next_cell_id_is_past_every_id_ever_used():
    """Probed with DISTINCT values in each of the three places an id can live, so each is shown to count."""
    from raman.targeting.targeting_segmentation import _next_cell_id
    state = {"mosaic_cells": [{"id": 3}, {"id": None}], "measured_ids": {7}, "seg_params": {"last_cell_id": 5}}
    assert _next_cell_id(state) == 8
    assert _next_cell_id(dict(state, measured_ids=set())) == 6
    assert _next_cell_id(dict(state, measured_ids=set(), seg_params={})) == 4
    assert _next_cell_id({}) == 1


# ---- one well re-segmented, nothing else -----------------------------------------------------------------

def test_find_more_cells_in_one_well_reruns_only_that_well_one_rung_up(_app, tmp_path, monkeypatch):
    tw, logged, calls = _segmented(tmp_path, monkeypatch)
    others = [c for w in _ALL if w != "A2" for c in _in_well(tw, w)]
    frozen = _frozen(copy.deepcopy(others))
    old_ids = {c["id"] for c in tw._state["mosaic_cells"]}
    old_a2 = {c["id"] for c in _in_well(tw, "A2")}
    _choose(tw, "A2")
    logged.clear()
    tw._on_find_more_cells()
    assert any("well A2" in m and "was 3 cells" in m for m in logged), \
        "the count before is the well's own: " + " | ".join(logged)
    assert calls[-1]["wells"] == ["A2"], f"only A2 may be segmented: {calls[-1]}"
    rung1 = SENSITIVITY_STEPS[1]
    assert calls[-1]["knobs"] == {"flow_threshold": rung1["flow_threshold"],
                                  "cellprob_threshold": rung1["cellprob_threshold"]}, calls[-1]
    # every other well's cells: the same ids, outlines, verdicts and exclusions
    assert _frozen([c for w in _ALL if w != "A2" for c in _in_well(tw, w)]) == frozen
    new_a2 = _in_well(tw, "A2")
    assert len(new_a2) == 2 + len(calls), "A2 holds the new run's cells"
    assert not {c["id"] for c in new_a2} & old_ids, "a new cell was given an id already used"
    assert not old_a2 & {c["id"] for c in tw._state["mosaic_cells"]}, "a replaced cell is still on the slide"
    assert all(not c.get("excluded") for c in new_a2), "a new cell inherited an exclusion"


def test_ids_are_never_reused_even_when_a_well_came_back_empty(_app, tmp_path, monkeypatch):
    """The highest ids belong to the last well; a rerun that returns nothing, and then one that returns cells,
    must still not hand out an id a replaced cell once carried."""
    from raman.imaging import segment_mosaic
    tw, _logged, calls = _segmented(tmp_path, monkeypatch)
    ever = {c["id"] for c in tw._state["mosaic_cells"]}
    _choose(tw, "B3")
    real = segment_mosaic.run_segmentation_by_regions
    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", lambda *a, **k: [])
    tw._on_segment_mosaic()
    assert _in_well(tw, "B3") == [], "control: B3 came back empty"
    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", real)
    tw._on_segment_mosaic()
    got = {c["id"] for c in _in_well(tw, "B3")}
    assert got and not got & ever, f"ids {sorted(got & ever)} were used before"


def test_what_hung_off_the_replaced_cells_is_withdrawn_said_and_audited(_app, tmp_path, monkeypatch):
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    a2_manual, a2_debris, a2_nuc = _in_well(tw, "A2")[:3]
    b1_manual, b1_debris, b1_nuc = _in_well(tw, "B1")[:3]
    before = len(_audit(tmp_path))
    _choose(tw, "A2")
    logged.clear()
    tw._on_find_more_cells()
    said = " | ".join(logged)
    assert "Well A2 segmented again" in said and "replaced by" in said, said
    assert "1 manual exclusion" in said and "debris" in said and "Remove Debris" in said, said
    rows = _audit(tmp_path)[before:]
    withdrawn = {(r["cell_id"], r["excl_reason"]) for r in rows if "withdrawn" in r["action"]}
    assert withdrawn == {(str(a2_manual["id"]), "manual"), (str(a2_debris["id"]), "debris")}, rows
    assert any("A2" in r["action"] and "replaced" in r["action"] for r in rows), rows
    # B1's decisions stand, and so does its nucleus status; A2's status went with its cell
    assert b1_manual["excl_reason"] == "manual" and b1_debris["excl_reason"] == "debris"
    assert b1_manual in tw._state["mosaic_cells"] and b1_debris in tw._state["mosaic_cells"]
    status = tw._state.get("nucleus_cell_status") or {}
    assert str(b1_nuc["id"]) in status and str(a2_nuc["id"]) not in status, status


def test_a_focal_band_plan_is_withdrawn_when_a_well_is_segmented_again(_app, tmp_path, monkeypatch):
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    tw._state["band_plan"] = {"cell_ids": [c["id"] for c in tw._state["mosaic_cells"]]}
    tw._state["selected_band"] = 0
    _choose(tw, "A2")
    logged.clear()
    tw._on_find_more_cells()
    assert tw._state.get("band_plan") is None and tw._state.get("selected_band") is None
    assert any("Compute Bands" in m for m in logged), logged


def test_find_more_steps_from_the_chosen_wells_own_record(_app, tmp_path, monkeypatch):
    tw, _logged, calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A2")
    tw._on_find_more_cells()                  # A2 -> rung 1
    tw._on_find_more_cells()                  # A2 -> rung 2, from ITS record
    assert calls[-1]["knobs"]["cellprob_threshold"] == SENSITIVITY_STEPS[2]["cellprob_threshold"]
    # B1 never ran on its own: it inherits the slide-wide record (rung 0), whatever the boxes showed for A2
    _choose(tw, "B1")
    assert tw._seg_prob_thr.value() == SENSITIVITY_STEPS[0]["cellprob_threshold"], \
        "choosing a well puts the settings that made ITS cells into the boxes"
    tw._on_find_more_cells()
    assert calls[-1]["wells"] == ["B1"]
    assert calls[-1]["knobs"]["cellprob_threshold"] == SENSITIVITY_STEPS[1]["cellprob_threshold"], calls[-1]
    # back on A2 with the boxes set LESS sensitive by hand: the well's own record is what "more" is measured from
    _choose(tw, "A2")
    tw._seg_flow_thr.setValue(SENSITIVITY_STEPS[0]["flow_threshold"])
    tw._seg_prob_thr.setValue(SENSITIVITY_STEPS[0]["cellprob_threshold"])
    tw._on_find_more_cells()
    assert calls[-1]["knobs"]["cellprob_threshold"] == SENSITIVITY_STEPS[3]["cellprob_threshold"], calls[-1]


def test_segment_cells_in_one_well_uses_the_diameter_in_the_box(_app, tmp_path, monkeypatch):
    tw, _logged, calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "B2")
    tw._seg_mosaic_diam.setValue(90)
    tw._on_segment_mosaic()
    assert calls[-1]["wells"] == ["B2"] and calls[-1]["diameter"] == 90.0, calls[-1]
    rec = tw._state["seg_params"]
    assert rec["per_well"]["B2"]["diameter_px"] == 90.0, rec
    assert rec["diameter_px"] == 0.0, "the slide-wide record describes the other wells and must not move"
    _choose(tw, "A1")                          # inherits the slide-wide auto
    assert tw._seg_mosaic_diam.value() == 0 and tw._seg_mosaic_diam_um.value() == 0.0
    _choose(tw, "B2")
    assert tw._seg_mosaic_diam.value() == 90
    assert tw._seg_mosaic_diam_um.value() == pytest.approx(90 * tw._pxsz_spin.value(), abs=0.1), \
        "the µm box must show the same size as the pixel box"


def test_find_fewer_cells_in_one_well_steps_back_from_its_own_record(_app, tmp_path, monkeypatch):
    tw, logged, calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A3")
    tw._on_find_more_cells()
    tw._on_find_more_cells()
    logged.clear()
    tw._on_find_fewer_cells()
    assert calls[-1]["wells"] == ["A3"]
    assert any("well A3 again, one rung back" in m and f"was {2 + len(calls) - 1} cells" in m for m in logged), \
        "the log must name the well and count its own cells: " + " | ".join(logged)
    assert calls[-1]["knobs"]["cellprob_threshold"] == SENSITIVITY_STEPS[1]["cellprob_threshold"], calls[-1]


def test_all_wells_behaves_as_before(_app, tmp_path, monkeypatch):
    tw, logged, calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A2")
    tw._on_find_more_cells()
    _choose(tw, "")
    logged.clear()
    tw._on_find_more_cells()
    assert calls[-1]["wells"] == _ALL, calls[-1]
    cells = tw._state["mosaic_cells"]
    assert [c["id"] for c in cells] == list(range(1, len(cells) + 1)), "a whole run renumbers from 1"
    assert len(cells) == 6 * (2 + len(calls))
    assert "per_well" not in (tw._state.get("seg_params") or {}), "every well was just re-made"
    assert any("A2 included" in m for m in logged), \
        "replacing a well that was segmented on its own must be said: " + " | ".join(logged)


def test_the_chooser_is_locked_while_a_segmentation_runs(_app, tmp_path, monkeypatch):
    """Choosing a well puts its settings into the boxes, and a run's record is read from the boxes when it
    lands — so the choice may not move mid-run."""
    from raman.core import qt_worker
    tw, _logged, _calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A2")
    held = {}
    monkeypatch.setattr(qt_worker, "run_task", lambda work, on_done=None, **kw: held.update(
        work=work, on_done=on_done) or type("T", (), {"is_alive": lambda self: True})())
    tw._on_segment_mosaic()
    assert held, "control: the run launched"
    assert not tw._seg_scope_combo.isEnabled(), "Apply to can be changed while the run is in flight"
    tw._choose_seg_scope("B1")                  # a click on B1's name in the Slide Wells panel, mid-run
    assert tw._seg_scope_combo.currentData() == "A2", "the choice moved under the run"
    held["on_done"](held["work"](type("T", (), {"report": lambda self, m: None})()))
    assert tw._seg_scope_combo.isEnabled(), "Apply to stayed locked after the run"


def test_a_one_well_run_that_lands_after_another_well_was_opened_is_discarded(_app, tmp_path, monkeypatch):
    """The opened well changed mid-run, and the well now open ALSO names an A2 among its wells, so the later
    "no longer one of this slide's wells" check cannot catch it: only the well stamp on the run does."""
    from raman.core import qt_worker
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    tw._state["active_well_id"] = "W1"             # this slide is one well of an experiment
    _choose(tw, "A2")
    held = {}
    monkeypatch.setattr(qt_worker, "run_task", lambda work, on_done=None, **kw: held.update(
        work=work, on_done=on_done) or type("T", (), {"is_alive": lambda self: True})())
    tw._on_segment_mosaic()
    assert held, "control: the run launched"
    before = _frozen(tw._state["mosaic_cells"])
    tw._state["active_well_id"] = "W2"             # another well opened while the run was in flight
    assert "A2" in (tw._state.get("slide_regions") or {}), "control: the open well also has an A2"
    logged.clear()
    held["on_done"](held["work"](type("T", (), {"report": lambda self, m: None})()))
    assert _frozen(tw._state["mosaic_cells"]) == before, "W1's A2 cells were written into W2"
    assert any("Discarded" in m and "W1" in m and "W2" in m for m in logged), logged


def test_a_drawn_cell_never_takes_the_id_of_a_replaced_cell(_app, tmp_path, monkeypatch):
    """The well holding the highest ids comes back empty, and its cells are then drawn by hand: the drawn cell
    must not take an id a replaced cell carried (an audit row, a spectrum, a verdict still names it)."""
    from raman.imaging import segment_mosaic
    tw, _logged, _calls = _segmented(tmp_path, monkeypatch)
    ever = max(c["id"] for c in tw._state["mosaic_cells"])
    assert ever in {c["id"] for c in _in_well(tw, "B3")}, "control: B3 holds the highest ids"
    _choose(tw, "B3")
    monkeypatch.setattr(segment_mosaic, "run_segmentation_by_regions", lambda *a, **k: [])
    tw._on_segment_mosaic()
    assert _in_well(tw, "B3") == [], "control: B3 came back empty"
    cx, cy = (float(tw._state["slide_region_wells"]["B3"][k]) for k in ("cx", "cy"))
    tw._state["cell_draw_purpose"] = "add"
    tw._region_inprog["verts"] = _square(cx, cy, 6.0)
    tw._commit_cell_draw()
    drawn = _in_well(tw, "B3")
    assert len(drawn) == 1, f"control: the drawn cell is filed under B3: {drawn}"
    assert drawn[0]["id"] > ever, f"the drawn cell took id {drawn[0]['id']}, which a replaced cell carried"
    assert tw._state["seg_params"]["last_cell_id"] == drawn[0]["id"], \
        "the drawn cell's id is not remembered: removing it would hand the id out again"


def test_a_gated_well_segmented_again_says_its_new_cells_have_no_readouts(_app, tmp_path, monkeypatch):
    """A gate chosen for targeting and readouts computed; then one well is segmented again. Its new cells have
    no readout, so the gate targets none of them — the log line, the readouts indicator and the export's gate
    warning must each say so, with the count and the well."""
    import numpy as np
    from raman.imaging import fl_slots
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    fl = tw._state["fl"] = {"gates": {}, "readout_flatfield": {}}
    fl_slots.ensure_channel(fl, "0")["plane"] = np.zeros(tw._state["bf_img"].shape[:2], np.uint16)
    fl["readout_flatfield"]["0"] = {"applied": False, "method": None, "scope": None, "rot": 0, "offset": [0, 0]}
    fl["gates"]["0"] = {"thresholds": [50.0], "groups": [{"name": "negative"}, {"name": "positive", "target": True}]}
    fl["gate_channel"] = "0"
    for k, c in enumerate(tw._state["mosaic_cells"]):
        c["fl"], c["fl_raw"] = {"0": 10.0 + 17.0 * k}, {"0": 10.0 + 17.0 * k}
    tw._refresh_readouts_indicator()
    assert tw._gate_warning_text() == "", "control: every cell has a readout, so there is nothing to warn"
    assert "Blue ✓" in tw._lbl_readouts.text(), "control: " + tw._lbl_readouts.text()
    assert "#0a8a0a" in tw._lbl_readouts.styleSheet(), "control: every loaded color current reads green"
    # an exclude polygon over the left of A2, so some of the new cells are excluded — and only kept ones count
    cx, cy = (float(tw._state["slide_region_wells"]["A2"][k]) for k in ("cx", "cy"))
    tw._state["region_polys"] = [[[cx - 30, cy - 20], [cx - 20, cy - 20], [cx - 20, cy], [cx - 30, cy]]]
    _choose(tw, "A2")
    logged.clear()
    tw._on_segment_mosaic()
    new_a2 = [c for c in _in_well(tw, "A2") if not c.get("excluded")]
    assert new_a2 and all((c.get("fl") or {}).get("0") is None for c in new_a2), "control: no readouts yet"
    assert len(new_a2) < len(_in_well(tw, "A2")), "control: the polygon excluded some of the new cells"
    n = len(new_a2)
    said = " | ".join(m for m in logged if "Well A2 segmented again" in m)
    assert "no fluorescence readouts" in said and "Compute Per-Cell Readouts" in said, said
    warning = tw._gate_warning_text()
    assert f"{n} kept cells" in warning and "A2" in warning and "Compute Per-Cell Readouts" in warning, warning
    assert tw._export_gate_warning_lbl.text() == warning, "the export preview shows a stale gate warning"
    shown = tw._lbl_readouts.text()
    assert "Blue ✓" not in shown and f"Blue missing for {n} cells" in shown, shown
    assert "#c65d00" in tw._lbl_readouts.styleSheet(), "the indicator must read orange, not green"
    # an Object-mode color is not measured by Compute: the next step says to set it to Intensity first
    fl_slots.channel(fl, "0")["mode"] = "object"
    assert "set it to Intensity and press Compute Per-Cell Readouts" in tw._gate_warning_text()
    fl_slots.channel(fl, "0")["mode"] = "intensity"
    # computing the readouts again makes all three quiet
    for c in tw._state["mosaic_cells"]:
        c.setdefault("fl", {})["0"] = 5.0
    tw._refresh_readouts_indicator()
    assert tw._gate_warning_text() == "" and "Blue ✓" in tw._lbl_readouts.text()


def test_the_line_names_the_missing_readouts_when_only_the_replaced_cells_had_them(_app, tmp_path, monkeypatch):
    """Readouts on A2's cells alone (the other wells' cells were never computed): after A2 is segmented again no
    cell on the slide has a readout, and the line must still say the new cells have none."""
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    for c in _in_well(tw, "A2"):
        c["fl"] = {"0": 7.0 + c["id"]}
    _choose(tw, "A2")
    logged.clear()
    tw._on_segment_mosaic()
    said = " | ".join(m for m in logged if "Well A2 segmented again" in m)
    assert "no fluorescence readouts" in said and "Compute Per-Cell Readouts" in said, said


def test_a_stale_choice_refuses_and_names_the_next_step(_app, tmp_path, monkeypatch):
    tw, logged, calls = _segmented(tmp_path, monkeypatch)
    combo = tw._seg_scope_combo
    combo.blockSignals(True)
    combo.addItem("Well D6", "D6")                 # a choice whose well is not on the slide
    combo.setCurrentIndex(combo.findData("D6"))
    combo.blockSignals(False)
    n = len(calls)
    logged.clear()
    tw._on_segment_mosaic()
    assert len(calls) == n, "a well that is not on the slide was segmented"
    assert any("D6" in m and "Apply to" in m and "Segment Cells" in m for m in logged), logged
    logged.clear()
    before = _frozen(tw._state["mosaic_cells"])
    tw._apply_one_well_result("D6", [{"id": 1, "x": 5.0, "y": 5.0, "outline": _square(5.0, 5.0)}])
    assert _frozen(tw._state["mosaic_cells"]) == before, "cells were installed for a well not on the slide"
    assert any("D6" in m and "Discarded" in m for m in logged), logged


def test_one_well_needs_the_loaded_slide_image_and_says_so(_app, tmp_path, monkeypatch):
    tw, logged, calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A2")
    tw._state["stitch"] = {"plan": {"W": 10, "H": 10, "ref": "bf"}}   # a restored stitched mosaic
    n = len(calls)
    logged.clear()
    tw._on_segment_mosaic()
    assert len(calls) == n
    assert any("A2" in m and "All wells" in m for m in logged), logged


def test_the_raman_confirmation_names_the_one_well(_app, tmp_path, monkeypatch):
    from raman.app import dialogs
    tw, _logged, calls = _segmented(tmp_path, monkeypatch)
    tw._state["measured_ids"] = {_in_well(tw, "B1")[0]["id"]}
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda _p, text, **k: asked.append(text) or False)
    _choose(tw, "A2")
    n = len(calls)
    tw._on_segment_mosaic()
    assert len(calls) == n, "declined, nothing may run"
    assert asked and "well A2" in asked[0] and "other wells are not touched" in asked[0], asked


# ---- provenance per well ---------------------------------------------------------------------------------

def test_each_wells_record_is_saved_and_restored(_app, tmp_path, monkeypatch):
    tw, _logged, _calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "A2")
    tw._on_find_more_cells()
    saved = json.loads(json.dumps(tw._state["seg_params"]))       # what the manifest carries
    tw._restore_seg_params(None)                                    # another session in between
    _choose(tw, "")
    tw._restore_seg_params(saved)
    assert tw._state["seg_params"]["per_well"]["A2"]["cellprob_threshold"] == \
        SENSITIVITY_STEPS[1]["cellprob_threshold"]
    _choose(tw, "A2")
    assert tw._seg_prob_thr.value() == SENSITIVITY_STEPS[1]["cellprob_threshold"], \
        "the reopened well's own record did not reach the boxes"


def test_a_record_holding_only_one_wells_run_survives_a_reopen(_app, tmp_path, monkeypatch):
    """A slide whose only recorded run is one well's (its other cells came from a session saved before any
    record existed) has no slide-wide record — and must not lose the well's own on a reopen."""
    tw, _logged, _calls = _window(tmp_path, monkeypatch)
    rec = {"per_well": {"A1": {"flow_threshold": 0.6, "cellprob_threshold": -2.0, "diameter_px": 90.0}},
           "last_cell_id": 40}
    tw._restore_seg_params(json.loads(json.dumps({**rec, "per_well": {**rec["per_well"], "B1": "garbage"}})))
    assert tw._state["seg_params"] == rec, "the well's own record was lost, or an unreadable one kept"
    old = {"flow_threshold": 0.8, "cellprob_threshold": -3.0, "diameter_px": 0.0, "n_cells": 5}
    tw._restore_seg_params(dict(old))                               # a session from before this change
    assert tw._state["seg_params"] == old


def test_save_slide_wells_gives_each_well_its_own_record():
    from raman.session.capture_split import write_slide_wells
    rec = {"flow_threshold": 0.4, "cellprob_threshold": 0.0, "diameter_px": 0.0, "last_cell_id": 30,
           "per_well": {"A2": {"flow_threshold": 0.5, "cellprob_threshold": -1.0, "diameter_px": 90.0}}}
    state, written = {}, {}
    write_slide_wells(state, regions={"A1": (0, 0, 10, 10), "A2": (20, 0, 10, 10)}, parent_cells=[],
                      seg_params=rec, landmarks=[], um_per_px=None, materialize=lambda w: None,
                      compute_readouts=lambda: None,
                      save_well=lambda w: written.update({w: copy.deepcopy(state["seg_params"])}))
    assert written["A2"] == rec["per_well"]["A2"]
    assert written["A1"]["cellprob_threshold"] == 0.0 and "per_well" not in written["A1"], written["A1"]


# ---- Remove Debris in one well ---------------------------------------------------------------------------

def test_remove_debris_in_one_well_judges_only_that_wells_objects(_app, tmp_path, monkeypatch):
    from raman.imaging import debris_filter
    tw, logged, _calls = _segmented(tmp_path, monkeypatch)
    tw._state["image_um_per_px"] = 0.933
    tw._state["image_um_per_px_source"] = "well_geometry"
    _choose(tw, "A2")
    tw._on_find_more_cells()                  # A2's verdicts are withdrawn; B1's debris verdict stands
    judged = []

    def _classify(snapshot, bf, **_kw):
        judged.extend(c["id"] for c in snapshot)
        first = snapshot[0]["id"]
        return {"verdicts": {first: {"area_px": 1.0}}, "policy": {"rule": "stand-in"},
                "unjudged_dark": 0, "refused": []}
    monkeypatch.setattr(debris_filter, "classify_cells", _classify)
    logged.clear()
    tw._on_remove_debris()
    assert sorted(judged) == sorted(c["id"] for c in _in_well(tw, "A2")), \
        f"only A2's objects may be judged; B1 still carries a verdict and would refuse the whole slide: {logged}"
    assert sum(c.get("excl_reason") == "debris" for c in _in_well(tw, "A2")) == 1
    # All wells: B1's verdict on record refuses the pass, as before
    _choose(tw, "")
    judged.clear()
    tw._on_remove_debris()
    assert judged == [] and any("already" in m for m in logged), logged


def test_restore_debris_in_one_well_frees_only_that_wells_verdicts(_app, tmp_path, monkeypatch):
    tw, _logged, _calls = _segmented(tmp_path, monkeypatch)
    _choose(tw, "B1")
    tw._on_restore_debris()
    assert not [c for c in _in_well(tw, "B1") if c.get("excl_reason") == "debris"]
    assert [c for c in _in_well(tw, "A2") if c.get("excl_reason") == "debris"], "A2's verdict was freed too"
