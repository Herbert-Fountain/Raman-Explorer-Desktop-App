"""How many cells to collect per well, and which wells one export writes (Herb, 2026-09-22).

Herb, looking at the Targeting Setup right column: *"I still do not see a place where I can input the
number of cells I want to collect Raman for. I would like to say collect 500 cells per well for example
and then export the CSV that drives the WITec for either individual wells or all wells. If there are
less cells than in a well than the number specified then collect all cells present."*

Two different things are covered here, and only the second is new mechanism.

**The number was already there and unreadable.** The spin box in "Acquisition & Time Estimate" was
labelled "Maximum cells per well" and showed the word "All cells", so it reads like a status line, not
like a box to type 500 into. The draw itself was correct and is deliberately left alone (a random draw
within each well, per-well seeded, survivors in input order) — what changes is the label, the special
value, the suffix, the tooltip and a hint line, plus every other string in the app that named the
control by a different name. The affordance tests at the bottom read the RENDERED widget, not the
source, so a rename that never reached the form layout cannot pass them.

**One export wrote one file for the whole slide.** ``plan_gated_targets`` split files by gate group and
by focal tile only; nothing could write well A1 alone, or one point list per well, which is what an
18-well slide needs — one file per well is one WITec run per coverslip. The invariant that makes the
split trustworthy is that it re-FILES targets and never re-SELECTS them: the union of the per-well
files is the single all-wells file, cell for cell and point for point, in the same order within each
well, and "Only well A1" is exactly that file's A1 rows. Every test that asserts it runs the cap and
the split off the SAME seed, because a split that redrew the subsample would look right in every count
and target different cells.

Blanks are the one thing a per-well file cannot inherit unchanged, and the choice is stated rather
than left implicit: a well's file carries the blanks placed in THAT well, and a blank placed between
the wells (untagged) is written to no per-well file. A blank measures the substrate under its own
well — on this slide the ~1097 and ~569 cm-1 bands are the glass it is there to subtract — so a PDMS
point between two wells is not that well's background, and handing it over as one would be worse than
saying the well has none. The preview says both, and warns by name about a well whose file would carry
no blank at all.
"""
import csv
import json
import os

import numpy as np
import pytest

from raman.session.pointlist_results import well_tagged_name
from raman.targeting.targeting_export import plan_gated_targets
from raman.targeting.test_export_unification import _StubWindow, _Spin
from raman.targeting.test_per_well_export import _identity_transform, _well_cells


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------- #
# scaffold                                                                     #
# --------------------------------------------------------------------------- #
#: Three wells of DISTINCT size, so one number can be read three different ways in one export: A1 holds
#: fewer cells than the number asked for, A2 exactly it, A3 many more. A uniform fixture cannot tell
#: "give me all you have" from "give me the number" — both would print the same count.
_UNEVEN = {"A1": [(10.0 + 2 * i, 12.0 + i) for i in range(3)],
           "A2": [(40.0 + 2 * i, 12.0 + i) for i in range(5)],
           "A3": [(70.0 + i, 12.0 + i) for i in range(12)]}


def _uneven_cells():
    return _well_cells(_UNEVEN)


def _plan(cells=None, **kw):
    kw.setdefault("order_seed", 4242)
    return plan_gated_targets(cells if cells is not None else _uneven_cells(),
                              None, {}, _identity_transform(), **kw)


def _cell_names(plan):
    """``{suffix: [point name, ...]}`` in each file's written order — cells only."""
    return {f.suffix: [t.name for t in f.targets if t.kind == "cell"] for f in plan.files}


def _ids_by_well(plan):
    out = {}
    for f in plan.files:
        for t in f.targets:
            if t.kind == "cell":
                out.setdefault(t.name.split("__")[0], set()).add(int(t.source_label))
    return out


def _blank_names(plan):
    return {f.suffix: [t.name for t in f.targets if t.kind == "blank"] for f in plan.files}


def _blanks(*wells):
    """One blank TargetPoint per entry, tagged for that well (None = placed between the wells)."""
    from raman.targeting.targeting import TargetPoint
    return [TargetPoint(name=well_tagged_name(w, f"blank_{i:03d}"),
                        x_um=float(500 + i), y_um=float(600 + i), kind="blank", source_label=0)
            for i, w in enumerate(wells)]


# --------------------------------------------------------------------------- #
# 1. the number of cells to collect per well, on wells of different sizes      #
# --------------------------------------------------------------------------- #

def test_a_well_with_fewer_cells_than_the_number_gives_every_cell_it_has():
    """Herb's own sentence: "If there are less cells than in a well than the number specified then
    collect all cells present." A1 holds 3 and the number is 5."""
    counts = {w: len(ids) for w, ids in _ids_by_well(_plan(max_per_well=5)).items()}
    assert counts == {"A1": 3, "A2": 5, "A3": 5}, counts


def test_no_number_means_every_cell_in_every_well():
    """The control, run first: the fixture reaches all 20 cells, so the counts above are the number
    acting and not a lost well."""
    counts = {w: len(ids) for w, ids in _ids_by_well(_plan(max_per_well=0)).items()}
    assert counts == {"A1": 3, "A2": 5, "A3": 12} and sum(counts.values()) == 20


def test_the_same_number_draws_the_same_cells_twice():
    """A re-export has to target the cells the first file named, or the operator cannot tell which
    cells the instrument was pointed at."""
    assert _ids_by_well(_plan(max_per_well=5)) == _ids_by_well(_plan(max_per_well=5))
    # ...and it is a draw, not the head of the list: A3's ids are a contiguous block 9..20.
    drawn = _ids_by_well(_plan(max_per_well=5))["A3"]
    assert drawn != set(range(min(drawn), min(drawn) + 5)), drawn


# --------------------------------------------------------------------------- #
# 2. the export scope: all wells in one file, one file each, or one well alone  #
# --------------------------------------------------------------------------- #

def test_all_wells_in_one_file_is_what_the_planner_still_does_by_default():
    plan = _plan(max_per_well=5)
    assert [f.suffix for f in plan.files] == [""]
    assert plan.summary.n_files == 1 and not plan.summary.split_by_well


def test_one_file_each_writes_one_file_per_well_named_after_the_well():
    plan = _plan(max_per_well=5, split_by_well=True)
    assert [f.suffix for f in plan.files] == ["_A1", "_A2", "_A3"]
    assert plan.summary.n_files == 3 and plan.summary.split_by_well
    assert plan.summary.cells_by_well == {"A1": 3, "A2": 5, "A3": 5}


def test_a_per_well_file_holds_only_its_own_wells_points():
    for suffix, names in _cell_names(_plan(max_per_well=5, split_by_well=True)).items():
        wells = {n.split("__")[0] for n in names}
        assert wells == {suffix.lstrip("_")}, (suffix, wells)


def test_the_union_of_the_per_well_files_is_the_single_all_wells_file():
    """THE invariant: splitting re-files targets, it never re-selects them. Same cells, same points,
    same order within a well, off the same seed."""
    one = _plan(max_per_well=5)
    each = _plan(max_per_well=5, split_by_well=True)
    single = [t.name for t in one.files[0].targets if t.kind == "cell"]
    union = [n for f in each.files for t in f.targets if t.kind == "cell" for n in (t.name,)]
    assert sorted(union) == sorted(single), (sorted(union), sorted(single))
    for well, names in ((f.suffix.lstrip("_"), [t.name for t in f.targets if t.kind == "cell"])
                        for f in each.files):
        assert names == [n for n in single if n.split("__")[0] == well], well
    # ...and the stage coordinates, not only the names.
    xy_one = {t.name: (t.x_um, t.y_um) for t in one.files[0].targets if t.kind == "cell"}
    xy_each = {t.name: (t.x_um, t.y_um) for f in each.files for t in f.targets if t.kind == "cell"}
    assert xy_each == xy_one


def test_only_one_well_writes_exactly_that_wells_rows_of_the_all_wells_file():
    one = _plan(max_per_well=5)
    alone = _plan(max_per_well=5, only_well="A3")
    assert [f.suffix for f in alone.files] == ["_A3"]
    assert alone.summary.only_well == "A3" and alone.summary.n_files == 1
    got = [(t.name, t.x_um, t.y_um) for t in alone.files[0].targets if t.kind == "cell"]
    want = [(t.name, t.x_um, t.y_um) for t in one.files[0].targets
            if t.kind == "cell" and t.name.startswith("A3__")]
    assert got == want, (got, want)


def test_one_well_alone_is_still_planned_over_the_whole_slide_and_says_so():
    """The draw is order-DEPENDENT: cap_cells_per_well shuffles each well's cells in the order they
    arrive, and they arrive in the whole population's seeded visit order. Narrowing the input to one
    well BEFORE the draw therefore draws a different subsample of that well (measured on this fixture:
    a disjoint set of five of A3's twelve cells), which would break the one property a single-well
    re-export needs. So the plan is made for the slide and one well's rows are written, and the cells
    kept in the other wells are counted so the preview's arithmetic still closes."""
    s = _plan(max_per_well=5, only_well="A1").summary
    assert (s.n_input, s.n_matched, s.n_cells_exported) == (20, 20, 3)
    assert s.n_not_in_scope_well == 10, "A2's 5 and A3's drawn 5 are planned and not written"
    assert s.cells_by_well == {"A1": 3}
    from raman.targeting.targeting_export import format_plan_preview
    trust = [ln for ln in format_plan_preview(
        s, calibrated=True, rms_um=0.0, rms_max=5.0, scope="only well A1",
        gate_desc="No fluorescence gate", blanks_placed=0) if ln.startswith("Cells:")][0]
    assert "10 in the other wells" in trust and "3 exported" in trust, trust


def test_an_unnamed_well_cannot_be_asked_for():
    """A well that is not on the slide exports nothing rather than everything — a scope that silently
    fell back to all wells would put 18 coverslips into a file named for one."""
    s = _plan(max_per_well=0, only_well="D9").summary
    assert s.n_cells_exported == 0


# --------------------------------------------------------------------------- #
# 3. focal tiles compose with the split, and never mix two wells               #
# --------------------------------------------------------------------------- #

def test_a_per_well_file_may_still_be_tiled_and_a_tile_never_crosses_two_wells():
    """Tiling alone is not a per-well split: at 200 µm one tile holds A1 and A2 together. The split
    therefore runs FIRST and each well's cells then tile on their own, the suffixes composing."""
    mixed = _plan(max_per_well=0, tile_um=200.0)
    assert any(len({n.split("__")[0] for n in names}) > 1
               for names in _cell_names(mixed).values()), "control: a tile does cross wells"
    split = _plan(max_per_well=0, tile_um=200.0, split_by_well=True)
    for suffix, names in _cell_names(split).items():
        assert suffix.startswith("_A") and "_tile_c" in suffix, suffix
        assert {n.split("__")[0] for n in names} == {suffix.split("_tile_")[0].lstrip("_")}, suffix


# --------------------------------------------------------------------------- #
# 4. blanks                                                                    #
# --------------------------------------------------------------------------- #

def test_the_single_all_wells_file_still_carries_every_blank():
    """The control: nothing about blanks changes for the export Herb already runs."""
    plan = _plan(max_per_well=0, blanks=_blanks("A1", "A2", "A3", None))
    assert len(_blank_names(plan)[""]) == 4 and plan.summary.n_blanks_written == 4


def test_each_wells_file_carries_the_blanks_placed_in_that_well():
    plan = _plan(max_per_well=0, split_by_well=True, blanks=_blanks("A1", "A2", "A3", None))
    got = {sfx: [n.split("__")[0] for n in names] for sfx, names in _blank_names(plan).items()}
    assert got == {"_A1": ["A1"], "_A2": ["A2"], "_A3": ["A3"]}, got


def test_a_blank_placed_between_the_wells_is_written_to_no_per_well_file_and_is_counted():
    plan = _plan(max_per_well=0, split_by_well=True, blanks=_blanks("A1", "A2", "A3", None, None))
    assert plan.summary.n_blanks == 5 and plan.summary.n_blanks_written == 3
    assert plan.summary.n_blanks_unfiled == 2


def test_a_well_whose_file_would_carry_no_blank_is_named_in_the_preview():
    """A well acquired with no measured background is a lost experiment, and the aggregate cannot say
    so: A1 and A2 have blanks, so "blanks written: 2" looks healthy while A3 has none."""
    from raman.targeting.targeting_export import format_plan_preview
    plan = _plan(max_per_well=0, split_by_well=True, blanks=_blanks("A1", "A2"))
    assert plan.summary.wells_without_blank == ("A3",)
    lines = format_plan_preview(plan.summary, calibrated=True, rms_um=0.0, rms_max=5.0,
                               scope="all gated cells", gate_desc="No fluorescence gate",
                               blanks_placed=2)
    warn = [ln for ln in lines if ln.startswith("⚠") and "A3" in ln]
    assert warn, lines


def test_the_preview_says_how_many_files_and_how_many_cells_in_each_well():
    from raman.targeting.targeting_export import format_plan_preview
    lines = format_plan_preview(_plan(max_per_well=5, split_by_well=True).summary, calibrated=True,
                                rms_um=0.0, rms_max=5.0, scope="all wells — one file each",
                                gate_desc="No fluorescence gate", blanks_placed=0)
    text = "\n".join(lines)
    assert "3 files" in text and "one per well" in text.lower(), text
    assert "A1 3" in text and "A2 5" in text and "A3 5" in text, text
    assert "only the blanks placed in that well" in text, text


def test_the_preview_names_the_control_the_way_the_form_does():
    """One name for one thing: the preview used to call it "the cap", which is a third name for the
    box the operator typed 5 into."""
    from raman.targeting.targeting_export import format_plan_preview
    text = "\n".join(format_plan_preview(
        _plan(max_per_well=5).summary, calibrated=True, rms_um=0.0, rms_max=5.0,
        scope="all gated cells", gate_desc="No fluorescence gate", blanks_placed=0))
    assert "cells to collect per well" in text.lower(), text
    assert "cap" not in text.lower(), text


# --------------------------------------------------------------------------- #
# 5. end to end through the REAL export: files on disk, log line, audit record #
# --------------------------------------------------------------------------- #

class _Combo:
    """A stand-in for the "Wells to export" chooser, holding one choice."""

    def __init__(self, data):
        self._d = data

    def currentData(self):
        return self._d


def _slide_state():
    return {"bf_img": np.zeros((512, 512), dtype=np.uint8),
            "landmarks": [{"label": "L0", "pixel": [0.0, 0.0], "stage": [0.0, 0.0], "z": None},
                          {"label": "L1", "pixel": [200.0, 5.0], "stage": [200.0, 5.0], "z": None},
                          {"label": "L2", "pixel": [195.0, 200.0], "stage": [195.0, 200.0], "z": None},
                          {"label": "L3", "pixel": [3.0, 196.0], "stage": [3.0, 196.0], "z": None}],
            "mosaic_cells": _uneven_cells(), "fl": {"gates": {}}}


def _export(tmp_path, name, scope_data, *, cap=5):
    """Run the REAL export with a scope chosen, and return (message, {basename: [row, ...]})."""
    os.makedirs(str(tmp_path), exist_ok=True)
    out = os.path.join(str(tmp_path), f"{name}.csv")
    win = _StubWindow(_slide_state(), out)
    win._max_per_well_spin = _Spin(cap)
    if scope_data is not None:
        win._export_scope_combo = _Combo(scope_data)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    rows = {}
    for fn in sorted(os.listdir(str(tmp_path))):
        if fn.startswith(name) and fn.endswith(".csv"):
            with open(os.path.join(str(tmp_path), fn), newline="", encoding="latin-1") as f:
                rows[fn] = [r for r in csv.reader(f) if r]
    return msg, rows, win


def test_one_file_each_writes_a_csv_per_well_beside_the_output_path(tmp_path):
    msg, rows, _win = _export(tmp_path, "slide", "@each")
    assert sorted(rows) == ["slide_A1.csv", "slide_A2.csv", "slide_A3.csv"], sorted(rows)
    assert {fn: len(r) for fn, r in rows.items()} == {
        "slide_A1.csv": 3, "slide_A2.csv": 5, "slide_A3.csv": 5}
    assert "3 file" in msg and "A1 3" in msg and "A3 5" in msg, msg


def test_the_per_well_files_hold_the_same_rows_as_the_one_all_wells_file(tmp_path):
    _m1, one, _w1 = _export(tmp_path / "all", "slide", None)
    _m2, each, _w2 = _export(tmp_path / "each", "slide", "@each")
    single = one["slide.csv"]
    union = [r for fn in sorted(each) for r in each[fn]]
    assert sorted(map(tuple, union)) == sorted(map(tuple, single))
    for fn in sorted(each):
        well = fn[len("slide_"):-len(".csv")]
        assert each[fn] == [r for r in single if r[0].startswith(f"{well}__")], fn


def test_only_one_well_writes_that_wells_rows_of_the_all_wells_file(tmp_path):
    _m1, one, _w1 = _export(tmp_path / "all", "slide", None)
    msg, alone, win = _export(tmp_path / "a1", "slide", "well:A1")
    assert sorted(alone) == ["slide_A1.csv"], sorted(alone)
    assert alone["slide_A1.csv"] == [r for r in one["slide.csv"] if r[0].startswith("A1__")]
    assert "only well A1" in msg, msg
    assert os.path.basename(win._state["point_list_path"]) == "slide_A1.csv", (
        "a split export writes nothing at the base path, so the state has to name a file that exists "
        "or the Coverage view and Export remaining targets simply refuse")


def test_the_audit_record_lists_every_file_that_was_written(tmp_path):
    _msg, rows, _win = _export(tmp_path, "slide", "@each")
    with open(os.path.join(str(tmp_path), "slide.manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    assert sorted(man["output_files"]) == sorted(rows), man["output_files"]
    assert man["counts"]["cells_exported_by_well"] == {"A1": 3, "A2": 5, "A3": 5}
    assert man["counts"]["max_cells_per_well"] == 5, "the on-disk provenance key is unchanged"
    assert man["export_scope"] == {"split_by_well": True, "only_well": ""}
    assert "one file each" in man["scope"], man["scope"]


def test_the_default_export_still_writes_one_file_at_the_path_the_operator_typed(tmp_path):
    """The control for all of the above: with no scope chosen nothing about the export changes."""
    _msg, rows, win = _export(tmp_path, "slide", None)
    assert sorted(rows) == ["slide.csv"]
    assert win._state["point_list_path"] == os.path.join(str(tmp_path), "slide.csv")
    with open(os.path.join(str(tmp_path), "slide.manifest.json"), encoding="utf-8") as f:
        man = json.load(f)
    assert "export_scope" not in man, "a default export's manifest is byte-identical to before"


# --------------------------------------------------------------------------- #
# 6. a focal-band export still works with a scope chosen                       #
# --------------------------------------------------------------------------- #

def _band_win(tmp_path, scope_data):
    """The two-well band fixture from the sibling file (six landmarks with Z, so the focus surface
    fits), with a scope chosen."""
    from raman.targeting.test_per_well_export import _band_slide_state
    os.makedirs(str(tmp_path), exist_ok=True)
    st = _band_slide_state()
    win = _StubWindow(st, os.path.join(str(tmp_path), "band.csv"))
    win._band_tol_spin = _Spin(1.0)
    win._max_per_well_spin = _Spin(3)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    if scope_data is not None:
        win._export_scope_combo = _Combo(scope_data)
    return st, win


@pytest.mark.parametrize("scope_data", [None, "@each", "well:A1"])
def test_a_focal_band_export_still_writes_its_band_in_every_scope(tmp_path, scope_data):
    """A band file is one band of the whole slide, so the well scope does not divide it — but it must
    keep working, and the preview has to say so rather than leave the operator to infer it."""
    st, win = _band_win(tmp_path / str(scope_data).replace(":", "_"), scope_data)
    ok, note = win._compute_band_plan()
    assert ok, note
    band = sorted(st["band_plan"]["band_cells"])[0]
    msg = win._export_one_band(int(band))
    assert "wrote" in msg, msg
    assert os.path.exists(st["point_list_path"]), msg


def test_the_preview_says_the_scope_does_not_divide_a_band_file(_app):
    """Not silently ignored: with a band selected and a per-well scope chosen, the preview states that
    the band writes its own file."""
    from qtpy.QtWidgets import QLabel, QPushButton
    st, win = _band_win(os.path.join(os.environ.get("TEMP", "."), "raman_band_preview"), "@each")
    ok, note = win._compute_band_plan()
    assert ok, note
    st["selected_band"] = sorted(st["band_plan"]["band_cells"])[0]
    win._export_preview_lbl = QLabel()
    win._export_btn = QPushButton()
    win._integration_spin = _Spin(0.0)
    win._accum_spin = _Spin(1)
    win._refresh_gate_channel_combo = lambda: None
    win._refresh_export_gate_warning = lambda: None
    win._render_acq_estimate = lambda *_a, **_k: None
    win._refresh_export_preview()
    text = win._export_preview_lbl.text()
    assert "band" in text.lower() and "one file per well" in text.lower(), text


# --------------------------------------------------------------------------- #
# 7. the control the operator types the number into                            #
# --------------------------------------------------------------------------- #

def test_the_row_asks_how_many_cells_to_collect_per_well(_app, tmp_path, monkeypatch):
    from qtpy.QtWidgets import QFormLayout
    from raman.targeting.test_segment_inside_the_wells import _well_slide_window
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    spin = tw._max_per_well_spin
    form = [lay for lay in spin.window().findChildren(QFormLayout) if lay.indexOf(spin) >= 0][0]
    assert form.labelForField(spin).text() == "Cells to collect per well:"
    spin.setValue(0)
    assert spin.text() == "All cells in the well", spin.text()
    spin.setValue(500)
    assert spin.text() == "500 cells", spin.text()
    hint = tw._max_per_well_hint
    assert "for example 500" in hint.text() and "fewer cells" in hint.text(), hint.text()
    row_cap, _r = form.getWidgetPosition(spin)
    row_hint, _r2 = form.getWidgetPosition(hint)
    row_ppc, _r3 = form.getWidgetPosition(tw._pts_per_cell_spin)
    assert (row_hint, row_ppc) == (row_cap + 1, row_cap + 2), (row_cap, row_hint, row_ppc)
    assert "500" in spin.toolTip() and "Maximum" not in spin.toolTip(), spin.toolTip()


def test_the_wells_to_export_row_lists_every_well_on_the_slide(_app, tmp_path, monkeypatch):
    from raman.targeting.test_segment_inside_the_wells import _well_slide_window
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    combo = tw._export_scope_combo
    assert tw._export_scope_row.isVisibleTo(tw._export_scope_row.parentWidget()),         "the row is hidden until the slide has named wells, and this slide has six"
    assert [combo.itemData(i) for i in range(combo.count())] == [
        "", "@each", "well:A1", "well:A2", "well:A3", "well:B1", "well:B2", "well:B3"]
    assert combo.itemText(0) == "All wells — one file"
    assert combo.itemText(1) == "All wells — one file each"
    assert combo.itemText(2) == "Only well A1"
    assert combo.currentIndex() == 0, "today's behaviour stays the default"


def test_there_is_nothing_to_choose_between_on_an_image_with_no_wells(_app):
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    tw = _real_window()
    assert not (tw._state.get("slide_regions") or {}), "control: no wells"
    assert not tw._export_scope_row.isVisibleTo(tw._export_scope_row.parentWidget()),         "there is no well to export on its own, so the row has nothing to offer"
    assert tw._export_scope_combo.toolTip(), "a control the operator cannot use has to say why"


def test_choosing_a_well_that_stops_being_one_goes_back_to_all_wells(_app, tmp_path, monkeypatch):
    """A choice stands while its well does; when the well is renamed or removed the choice is taken
    back, and that is SAID, because the next Export writes every well."""
    from raman.targeting.test_segment_inside_the_wells import _well_slide_window
    tw, logged = _well_slide_window(tmp_path, monkeypatch)
    combo = tw._export_scope_combo
    combo.setCurrentIndex(combo.findData("well:A2"))
    tw._state["slide_regions"] = {w: b for w, b in (tw._state.get("slide_regions") or {}).items()
                                 if w != "A2"}
    tw._sync_export_scope_combo()
    assert combo.currentData() == "", [combo.itemData(i) for i in range(combo.count())]
    assert any("A2" in m and "All wells" in m for m in logged), logged


# --------------------------------------------------------------------------- #
# 8. the app says ONE name for the control                                     #
# --------------------------------------------------------------------------- #

_SRC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_no_user_visible_string_still_says_maximum_cells_per_well():
    """Grepped over the package, because the name appeared in five places the form label is not: the
    band-withdrawal warning, the focal-band log, the cut-well placeholder log and the export preview.
    Comments and docstrings are exempt — they are not what the operator reads — so the scan looks at
    string literals only."""
    import ast
    offenders = []
    for root, _dirs, files in os.walk(_SRC_ROOT):
        for fn in files:
            if not fn.endswith(".py") or fn.startswith("test_"):
                continue
            path = os.path.join(root, fn)
            tree = ast.parse(open(path, encoding="utf-8").read())
            docs = {id(d.value) for d in ast.walk(tree)
                    if isinstance(d, ast.Expr) and isinstance(d.value, ast.Constant)}
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and "aximum cells per well" in node.value and id(node) not in docs):
                    offenders.append(f"{os.path.relpath(path, _SRC_ROOT)}:{node.lineno}")
    assert not offenders, f"still says \"Maximum cells per well\": {offenders}"
