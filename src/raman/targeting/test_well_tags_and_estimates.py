"""Every exported point says which well it belongs to, and the numbers on screen agree with the file.

Found by the 2026-09-21 headless dry run over the 15-well culture array, and each one reproduced in the
running app by an independent verifier before it was fixed:

1. **A focal-band export dropped the well tag.** ``_export_one_band`` named points ``c{id}_p{k}`` from
   the band plan's live, untagged cell dicts, while the whole-population export of the same slide wrote
   ``A1__c1_p0``. An untagged file is imported WHOLE into an opened well: in the export harness, band 0
   of a 6-well slide put 58 cells from four other wells into A3, without a word.
2. **Blanks carried no well at all**, so an opened well that loaded a returned slide file kept none of
   them (0 of 6, one of them inside that well) and reported "+ 0 blanks" as if nothing happened.
3. **Cells to collect per well (named "Maximum cells per well" until 2026-09-22) did not
   reach an existing band plan**: after Compute Bands the spin box
   neither re-banded nor moved the time estimate.
4. **Two whole-slide time estimates were on screen at once** (2 h 26 min in the export preview, 2 h 48
   min in the Acquisition & Time Estimate group, on the 15-well culture array): the group counted every
   included cell x Points/cell, ignoring the hull clip, the per-well cap, cells too small for that many
   points, and the blanks.
5. **The export manifest counted debris-rule removals as manual exclusions.**
"""
from __future__ import annotations

import csv
import os
import re

import numpy as np
import pytest
from qtpy.QtWidgets import QApplication, QLabel, QPushButton

from raman.core.app_state import AppState
from raman.session.pointlist_results import parse_point_name, strip_well
from raman.targeting.targeting_acquisition import AcquisitionMixin
from raman.targeting.test_export_unification import _Spin, _StubWindow
from raman.targeting.test_per_well_export import _band_slide_state


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


class _Win(_StubWindow):
    """The export stand-in with the REAL blank builder: the stub's own returns no blanks, and a blank's
    name is exactly what is under test here."""
    _build_blank_targets = AcquisitionMixin._build_blank_targets


def _names(path):
    with open(path, newline="", encoding="latin-1") as f:
        return [row[0] for row in csv.reader(f) if row]


def _band_win(st, tmp_path, *, cap=0, npts=1, stem="slide"):
    win = _Win(st, os.path.join(str(tmp_path), f"{stem}.csv"), npts=npts)
    win._band_tol_spin = _Spin(1.0)
    win._max_per_well_spin = _Spin(cap)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    return win


def _export_every_band(win, st):
    names = []
    for band in sorted(st["band_plan"]["band_cells"]):
        msg = win._export_one_band(int(band))
        assert "wrote" in msg, msg
        names += _names(st["point_list_path"])
    return names


#: Three blanks: one inside well A1's box, one inside B1's, one on the slide between them.
_BLANKS = [(20.0, 30.0), (90.0, 90.0), (20.0, 80.0)]


def _with_blanks(st):
    st["blank_px"] = [list(p) for p in _BLANKS]
    st["blank_ids"] = [1, 2, 3]
    st["blank_seq"] = 3
    return st


# --------------------------------------------------------------------------- #
# 1. a focal-band export tags each point with its well                         #
# --------------------------------------------------------------------------- #

def test_the_whole_population_export_of_the_slide_tags_its_points(tmp_path):
    """The control, run first: the route the dry run verified to 0.0003 um DOES tag each point, so a
    band file without tags is the band path's own omission and not a harness that never tags."""
    st = _band_slide_state()
    win = _band_win(st, tmp_path, stem="whole")
    msg = win._export_gated_targets()
    assert not msg.startswith("ERROR"), msg
    wells = {strip_well(n)[0] for n in _names(os.path.join(str(tmp_path), "whole.csv"))}
    assert wells == {"A1", "B1"}, wells


def test_a_focal_band_export_names_every_point_exactly_as_the_whole_population_export(tmp_path):
    st = _band_slide_state()
    win = _band_win(st, tmp_path)
    ok, note = win._compute_band_plan()
    assert ok, note
    band_names = [n for n in _export_every_band(win, st) if parse_point_name(n).kind == "cell"]

    whole = _band_win(_band_slide_state(), tmp_path, stem="whole")
    assert not whole._export_gated_targets().startswith("ERROR")
    whole_names = _names(os.path.join(str(tmp_path), "whole.csv"))

    assert sorted(band_names) == sorted(whole_names), (
        "the band files name the slide's points differently from the whole-population export — an "
        f"untagged point cannot be routed back to its well\n band:  {sorted(band_names)}\n whole: "
        f"{sorted(whole_names)}")


def test_a_band_export_off_a_single_coverslip_keeps_its_plain_names(tmp_path):
    """No slide regions -> no well -> the single-well names are byte-for-byte what they always were."""
    st = _band_slide_state()
    st["slide_regions"] = None
    win = _band_win(st, tmp_path)
    ok, note = win._compute_band_plan()
    assert ok, note
    names = _export_every_band(win, st)
    assert names and all(re.fullmatch(r"c\d+_p\d+", n) for n in names), names


def _write_result(path, names):
    """A WITec per-point spectra export in the real byte layout (see test_band_roundtrip)."""
    axis_nm = np.linspace(522.8, 620.0, 12)
    with open(path, "w", newline="", encoding="latin-1") as f:
        f.write("X-Axis," + ",".join(
            f"{n}--Spectrum--{i + 4055:04d}--Spec.Data 1" for i, n in enumerate(names)) + "\n")
        f.write("nm," + ",".join("CCD cts" for _ in names) + "\n")
        for r, x in enumerate(axis_nm):
            f.write(",".join([f" {float(x):.9E}"] + [f" {700.0 + r:.9E}" for _ in names]) + "\n")
    return str(path)


def _opened_well(well_id, cells):
    """A stand-in for a well opened off the slide: its own cells, no slide regions, the active well set."""
    from unittest.mock import MagicMock
    from raman.targeting import targeting_window
    st = AppState()
    st["active_well_id"] = well_id
    st["mosaic_cells"] = [dict(c) for c in cells]
    ns = MagicMock()
    ns._state = st
    ns._cfg = {"maps": [{"laser_nm": 532.0}]}
    ns.logs = []
    ns._log = lambda msg, **k: ns.logs.append(str(msg))
    ns._set_band_results = lambda res: targeting_window.TargetingWindow._set_band_results(ns, res)
    return ns


def _load(ns, path):
    from raman.targeting import targeting_window
    return targeting_window.TargetingWindow._load_band_result(ns, str(path))


def test_an_opened_well_loads_only_its_own_cells_from_a_band_file_of_the_slide(tmp_path):
    """The measured effect: a band file of the slide, loaded into one opened well, merged the other
    wells' cells into it."""
    from raman.session.capture_split import stamp_wells
    st = _band_slide_state()
    win = _band_win(st, tmp_path)
    ok, note = win._compute_band_plan()
    assert ok, note
    names = _export_every_band(win, st)
    well_of = {int(c["id"]): c.get("well") for c in stamp_wells(st["mosaic_cells"], st["slide_regions"])}
    a1 = [c for c in st["mosaic_cells"] if well_of[int(c["id"])] == "A1"]
    assert a1 and len(a1) < len(st["mosaic_cells"])                      # the fixture has two wells

    ns = _opened_well("A1", a1)
    _load(ns, _write_result(tmp_path / "band_result.csv", names))
    loaded = {int(c) for c in ns._state["band_results"].cell_ids}
    assert loaded == {int(c["id"]) for c in a1}, (
        f"well A1 took cells {sorted(loaded)} from the slide's band file; its own are "
        f"{sorted(int(c['id']) for c in a1)}")


# --------------------------------------------------------------------------- #
# 2. blanks carry their well, and an opened well keeps its own                 #
# --------------------------------------------------------------------------- #

def _blank_names(names):
    return sorted(n for n in names if parse_point_name(n).kind == "blank")


def test_the_whole_population_export_names_a_blank_inside_a_well_with_that_well(tmp_path):
    st = _with_blanks(_band_slide_state())
    win = _band_win(st, tmp_path, stem="whole")
    assert not win._export_gated_targets().startswith("ERROR")
    assert _blank_names(_names(os.path.join(str(tmp_path), "whole.csv"))) == [
        "A1__blank_001", "B1__blank_002", "blank_003"]


def test_a_band_export_names_a_blank_inside_a_well_with_that_well(tmp_path):
    st = _with_blanks(_band_slide_state())
    win = _band_win(st, tmp_path)
    ok, note = win._compute_band_plan()
    assert ok, note
    assert _blank_names(_export_every_band(win, st)) == ["A1__blank_001", "B1__blank_002", "blank_003"]


def test_a_single_coverslip_export_keeps_plain_blank_names(tmp_path):
    """The control: with no slide regions a blank belongs to the one well there is, and its name is
    unchanged — the whole-population export stays byte-identical off a slide."""
    st = _with_blanks(_band_slide_state())
    st["slide_regions"] = None
    win = _band_win(st, tmp_path, stem="whole")
    assert not win._export_gated_targets().startswith("ERROR")
    assert _blank_names(_names(os.path.join(str(tmp_path), "whole.csv"))) == [
        "blank_001", "blank_002", "blank_003"]


def test_an_opened_well_keeps_the_blank_placed_inside_it(tmp_path):
    """End to end, off the slide's own export: the measured failure was 0 of 5 blanks kept, including
    the one sitting inside the opened well."""
    from raman.session.capture_split import stamp_wells
    st = _with_blanks(_band_slide_state())
    win = _band_win(st, tmp_path, stem="whole")
    assert not win._export_gated_targets().startswith("ERROR")
    names = _names(os.path.join(str(tmp_path), "whole.csv"))
    well_of = {int(c["id"]): c.get("well") for c in stamp_wells(st["mosaic_cells"], st["slide_regions"])}
    ns = _opened_well("A1", [c for c in st["mosaic_cells"] if well_of[int(c["id"])] == "A1"])
    msg = _load(ns, _write_result(tmp_path / "whole_result.csv", names))
    assert "+ 1 blanks" in msg, msg
    kept = sorted(b for (k, b) in ns._state["band_results"].point_spectra if k == "blank")
    assert kept == [1], kept


def test_an_opened_well_says_how_many_blanks_it_left_out_and_why(tmp_path):
    ns = _opened_well("A1", [{"id": 1, "x": 10.0, "y": 10.0}])
    path = _write_result(tmp_path / "r.csv", ["A1__c1_p0", "A1__blank_001", "B1__c5_p0",
                                              "B1__blank_002", "blank_003"])
    msg = _load(ns, path)
    assert "+ 1 blanks" in msg, msg
    said = [m for m in ns.logs if "blank" in m.lower() and "A1" in m]
    assert said, ns.logs
    assert re.search(r"\b2 blank", said[0]), said[0]
    assert "B1" in said[0] and "no well" in said[0].lower(), said[0]


def test_a_whole_slide_session_keeps_every_blank_and_says_nothing(tmp_path):
    """The control: with no well open nothing is routed away, so nothing is reported dropped."""
    ns = _opened_well(None, [{"id": 1, "x": 10.0, "y": 10.0}, {"id": 5, "x": 60.0, "y": 60.0}])
    path = _write_result(tmp_path / "r.csv", ["A1__c1_p0", "A1__blank_001", "B1__c5_p0",
                                              "B1__blank_002", "blank_003"])
    msg = _load(ns, path)
    assert "+ 3 blanks" in msg, msg
    assert not [m for m in ns.logs if "left out" in m.lower()], ns.logs


# --------------------------------------------------------------------------- #
# 3. Cells to collect per well reaches an existing band plan                      #
# --------------------------------------------------------------------------- #

class _Status:
    def __init__(self):
        self.text = ""

    def setText(self, t):
        self.text = str(t)


def _cap_win(st, tmp_path, cap):
    win = _band_win(st, tmp_path, cap=cap)
    win._lbl_fb_status = _Status()
    win._refresh_band_list = lambda: None
    win._refresh_band_overlay = lambda: None
    win._refresh_export_preview = lambda: None
    return win


def test_changing_the_cap_after_compute_bands_sends_the_operator_back_to_compute_bands(tmp_path):
    st = _band_slide_state()
    win = _cap_win(st, tmp_path, 0)
    ok, note = win._compute_band_plan()
    assert ok, note
    win._max_per_well_spin = _Spin(2)
    win._on_max_per_well_changed()
    assert st.get("band_plan") is None, (
        "the band plan still holds the cells chosen under the old sample size, so the band list, the "
        "time estimate and every band export ignore the new Cells to collect per well")
    assert "Compute Bands" in win._lbl_fb_status.text, win._lbl_fb_status.text


def test_the_cap_the_bands_were_computed_with_leaves_them_alone(tmp_path):
    """The control: a valueChanged that lands on the plan's own cap (e.g. the session restore) does not
    throw away a band plan that already honours it."""
    st = _band_slide_state()
    win = _cap_win(st, tmp_path, 2)
    ok, note = win._compute_band_plan()
    assert ok, note
    bp = st["band_plan"]
    win._on_max_per_well_changed()
    assert st.get("band_plan") is bp


def test_the_spin_box_is_wired_to_the_band_aware_handler():
    """Asserted on the source the window is built from: the handler is only a fix if the spin box
    calls it."""
    import ast
    src = open(os.path.join(os.path.dirname(__file__), "targeting_window.py"), encoding="utf-8").read()
    hits = [n for n in ast.walk(ast.parse(src))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "connect"
            and isinstance(n.func.value, ast.Attribute) and n.func.value.attr == "valueChanged"
            and isinstance(n.func.value.value, ast.Name) and n.func.value.value.id == "max_per_well_spin"]
    assert hits, "Cells to collect per well is not connected to anything"
    assert any("_on_max_per_well_changed" in ast.unparse(h) for h in hits), [ast.unparse(h) for h in hits]


# --------------------------------------------------------------------------- #
# 4. one whole-slide time estimate, from the points the export writes          #
# --------------------------------------------------------------------------- #

def _disc(cx, cy, r=9.0, n=24):
    th = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return [(cx + r * np.cos(t), cy + r * np.sin(t)) for t in th]


def _estimate_state():
    """A two-well slide built so that every way the old estimate went wrong is present at once:
    cells OUTSIDE the landmark hull (the hull clip), more cells in A1 than the cap (the cap), cells
    with no outline that take ONE point whatever Points/cell says (fewer points), and blanks."""
    st = AppState()
    st["bf_img"] = np.zeros((256, 256), dtype=np.uint8)
    st["landmarks"] = [{"label": f"L{i}", "pixel": [px, py], "stage": [2.0 * px + 1000.0, 2.0 * py + 2000.0],
                        "z": None} for i, (px, py) in enumerate([(0.0, 0.0), (120.0, 0.0), (0.0, 120.0),
                                                                  (120.0, 120.0)])]
    cells, cid = [], 1
    for x, y in [(12.0, 12.0), (30.0, 14.0), (14.0, 32.0), (34.0, 34.0), (22.0, 40.0)]:     # A1, outlined
        cells.append({"id": cid, "x": x, "y": y, "outline": _disc(x, y)})
        cid += 1
    for x, y in [(64.0, 70.0), (80.0, 90.0)]:                                              # B1, no outline
        cells.append({"id": cid, "x": x, "y": y})
        cid += 1
    for x, y in [(150.0, 150.0), (160.0, 140.0)]:                                          # B1, off the hull
        cells.append({"id": cid, "x": x, "y": y, "outline": _disc(x, y)})
        cid += 1
    st["mosaic_cells"] = cells
    st["slide_regions"] = {"A1": [0, 0, 50, 50], "B1": [50, 50, 130, 130]}
    st["fl"] = {"gates": {}}
    st["blank_px"] = [[45.0, 5.0], [100.0, 60.0]]
    st["blank_ids"] = [1, 2]
    st["blank_seq"] = 2
    return st


def _estimate_win(st, *, ppc=4, cap=3, integ=2.0, accum=1):
    win = _Win(st, "unused.csv", npts=ppc)
    win._export_preview_lbl = QLabel()
    win._export_btn = QPushButton()
    win._max_per_well_spin = _Spin(cap)
    win._integration_spin = _Spin(float(integ))
    win._accum_spin = _Spin(int(accum))
    win._refresh_gate_channel_combo = lambda: None
    win._refresh_export_gate_warning = lambda: None
    win._lbl_acq_total = QLabel()
    win._lbl_acq_bands_note = QLabel()
    win._lbl_acq_sens_hdr = QLabel()
    win._tbl_acq_bands = win._acq_make_table(["Band", "Z (µm)", "Cells", "Spots", "Time"])
    win._tbl_acq_sens = win._acq_make_table(["Points/cell", "Time"])
    return win


_HEADLINE = re.compile(r"(\d+) spectra × ([\d.]+) s → (.+)$")
_PREVIEW_TOTAL = re.compile(r"Total spectra to acquire: (\d+)")
_PREVIEW_TIME = re.compile(r"Estimated acquisition time: (.+?) \(")


def _headline(win):
    m = _HEADLINE.search(win._lbl_acq_total.text())
    assert m, win._lbl_acq_total.text()
    return int(m.group(1)), m.group(3)


def _preview(win):
    txt = win._export_preview_lbl.text()
    n, t = _PREVIEW_TOTAL.search(txt), _PREVIEW_TIME.search(txt)
    assert n and t, txt
    return int(n.group(1)), t.group(1)


def _planned_total(st, *, ppc, cap):
    """The file's own count, computed independently of both labels: the planner itself."""
    from raman.core import landmarks as _lmk
    from raman.imaging.registration import Similarity
    from raman.session.capture_split import stamp_wells
    from raman.targeting.targeting import TargetPoint
    from raman.targeting.targeting_common import _sample_points_for_cell
    from raman.targeting.targeting_export import plan_gated_targets
    # The accuracy region the export uses (2026-10-02); the landmarks are exact, so the scatter is the floor.
    hull = _lmk.AccuracyRegion([lm["pixel"] for lm in st["landmarks"]], 0.0)
    blanks = [TargetPoint(name=f"blank_{i:03d}", x_um=0.0, y_um=0.0, kind="blank", source_label=0)
              for i in range(len(st["blank_px"]))]
    plan = plan_gated_targets(stamp_wells(st["mosaic_cells"], st["slide_regions"]), hull, {},
                              Similarity(a=complex(2.0, 0.0), b=complex(1000.0, 2000.0)), npts=ppc,
                              blanks=blanks, sampler=_sample_points_for_cell, max_per_well=cap)
    return plan.summary.n_total_spectra


def test_the_time_estimate_and_the_export_preview_state_one_number(_app):
    st = _estimate_state()
    win = _estimate_win(st, ppc=4, cap=3)
    win._update_acq_estimate()
    want = _planned_total(st, ppc=4, cap=3)
    # The fixture has to exercise every discrepancy, or equality below would be vacuous.
    assert want != (len(st["mosaic_cells"]) * 4), "the fixture no longer distinguishes plan from nominal"
    assert _preview(win)[0] == want
    assert _headline(win) == _preview(win), (
        f"two whole-slide estimates on screen: group {win._lbl_acq_total.text()!r} vs preview "
        f"{win._export_preview_lbl.text()!r}")


def test_the_bold_points_per_cell_row_states_the_same_time_as_the_headline(_app):
    """The sensitivity table's bold row is the current Points/cell's whole-run time — a third place the
    same number is shown, so it has to be the same number."""
    st = _estimate_state()
    win = _estimate_win(st, ppc=5, cap=3)
    win._update_acq_estimate()
    tbl = win._tbl_acq_sens
    bold = {tbl.item(r, 0).text(): tbl.item(r, 1).text() for r in range(tbl.rowCount())
            if tbl.item(r, 0).font().bold()}
    assert bold == {"5": _headline(win)[1]}, (bold, win._lbl_acq_total.text())


def test_the_time_estimate_follows_every_refresh_of_the_export_preview(_app):
    """A measured number lives in ONE place: the preview refreshes from many call sites (exclusions,
    blanks, landmarks, the cap), and the group must never be left showing the previous plan."""
    st = _estimate_state()
    win = _estimate_win(st, ppc=4, cap=0)
    win._update_acq_estimate()
    before = _headline(win)
    win._max_per_well_spin = _Spin(1)
    win._refresh_export_preview()                      # what the spin box (and every other edit) calls
    after = _headline(win)
    assert after != before, "the group kept the old plan's number after the preview moved"
    assert after == _preview(win)
    assert after[0] == _planned_total(st, ppc=4, cap=1)


def test_the_time_estimate_counts_the_planned_points_of_every_focal_band(_app, tmp_path):
    """With bands, the group is the sum of the bands, and each band row is what that band's preview —
    and so its file — says."""
    st = _band_slide_state()
    for lm in st["landmarks"]:                         # a 5 µm focus tilt across the slide -> several bands
        lm["z"] = 0.05 * lm["pixel"][1]
    for c in st["mosaic_cells"][:3]:                   # three outlined cells take the full count ...
        c["outline"] = _disc(c["x"], c["y"], r=8.0)
    _with_blanks(st)                                   # ... the rest take one point; blanks ride along
    win = _estimate_win(st, ppc=3, cap=0)
    from raman.targeting.test_export_unification import _BandChoice
    win._export_cells_combo = _BandChoice()           # the per-band breakdown is the band choice's (2026-10-20)
    win._band_tol_spin = _Spin(0.3)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    ok, note = win._compute_band_plan()
    assert ok, note
    bands = sorted(st["band_plan"]["band_cells"])
    assert len(bands) >= 2, "the fixture must span several bands, or a per-band mix-up could not show"
    win._update_acq_estimate()
    per_band = {}
    for b in bands:
        st["selected_band"] = int(b)
        win._refresh_export_preview()
        per_band[int(b)] = _preview(win)[0]
    total, _t = _headline(win)
    assert total == sum(per_band.values()), (total, per_band)
    tbl = win._tbl_acq_bands
    rows = {tbl.item(r, 0).text(): int(tbl.item(r, 3).text()) for r in range(tbl.rowCount())}
    assert rows == {f"b{b}": n for b, n in per_band.items()}, (rows, per_band)


def test_before_calibration_the_estimate_still_counts_the_planned_points(_app):
    """No landmarks yet, so the preview shows no total. The group still plans the run — the cap, the
    small cells and the blanks all bind before calibration — and says the hull clip is still to come."""
    st = _estimate_state()
    for lm in st["landmarks"]:
        lm["stage"] = None
    win = _estimate_win(st, ppc=4, cap=3)
    win._update_acq_estimate()
    assert "Total spectra" not in win._export_preview_lbl.text()          # the preview has no plan
    assert "before the landmark hull clip" in win._lbl_acq_total.text(), win._lbl_acq_total.text()
    from raman.imaging.registration import Similarity
    from raman.session.capture_split import stamp_wells
    from raman.targeting.targeting import TargetPoint
    from raman.targeting.targeting_common import _sample_points_for_cell
    from raman.targeting.targeting_export import plan_gated_targets
    blanks = [TargetPoint(name=f"blank_{i:03d}", x_um=0.0, y_um=0.0, kind="blank", source_label=0)
              for i in range(2)]
    want = plan_gated_targets(stamp_wells(st["mosaic_cells"], st["slide_regions"]), None, {},
                              Similarity(a=complex(1.0, 0.0), b=0j), npts=4, blanks=blanks,
                              sampler=_sample_points_for_cell, max_per_well=3).summary.n_total_spectra
    assert _headline(win)[0] == want


def test_a_blocked_export_has_no_estimate_rather_than_a_stale_one(_app):
    st = _estimate_state()
    st["crop_origin"] = None
    st["landmarks"][0]["pixel"] = [5000.0, 5000.0]     # a landmark in another image's frame
    win = _estimate_win(st, ppc=4, cap=3)
    win._update_acq_estimate()
    assert "blocked" in win._lbl_acq_total.text().lower(), win._lbl_acq_total.text()
    assert not _HEADLINE.search(win._lbl_acq_total.text())


def test_drawing_the_band_estimate_does_not_mark_the_session_unsaved(_app, tmp_path):
    """The estimate re-bins the live blanks to count each band's, and blank_ids is a SAVED key: writing
    it from a display refresh would flag a just-opened session as having unsaved changes."""
    st = _with_blanks(_band_slide_state())
    win = _estimate_win(st, ppc=2, cap=0)
    from raman.targeting.test_export_unification import _BandChoice
    win._export_cells_combo = _BandChoice()           # so the BAND branch of the estimate is the one drawn
    win._band_tol_spin = _Spin(1.0)
    win._refresh_focus_accuracy = lambda *_a, **_k: None
    ok, note = win._compute_band_plan()
    assert ok, note
    dirty = []
    st._dirty_cb = dirty.append
    win._render_acq_estimate()
    assert _HEADLINE.search(win._lbl_acq_total.text()), win._lbl_acq_total.text()   # it did draw
    assert not dirty, f"drawing the estimate marked {dirty} unsaved"


def test_the_preview_and_the_group_say_what_the_estimate_leaves_out():
    from raman.core import acquisition_time as _at
    from raman.targeting.targeting_export import PlanSummary, format_plan_preview
    s = PlanSummary(n_input=1, n_excluded_manual=0, n_matched=1, n_dropped_outside_hull=0,
                    n_gate_excluded=0, n_cells_exported=1, points_per_cell=1, n_tiles=0, n_blanks=0,
                    n_cell_points=1, n_total_spectra=1)
    line = [ln for ln in format_plan_preview(s, calibrated=True, rms_um=0.0, rms_max=5.0, scope="x",
                                             gate_desc="x", blanks_placed=0, seconds_per_spectrum=1.0)
            if "acquisition time" in ln.lower()][0]
    for word in ("stage travel", "readout", "refocus"):
        assert word in _at.EXCLUDES, _at.EXCLUDES
    assert _at.EXCLUDES in line, line
    src = open(os.path.join(os.path.dirname(__file__), "targeting_window.py"), encoding="utf-8").read()
    assert "_at_note.EXCLUDES" in src, "the group's note does not state the shared exclusion text"


# --------------------------------------------------------------------------- #
# 5. the manifest tells the debris rule from the operator                      #
# --------------------------------------------------------------------------- #

def test_the_manifest_counts_debris_rule_removals_apart_from_manual_exclusions():
    from raman.imaging.registration import Similarity
    from raman.targeting.targeting_export import build_export_manifest, plan_gated_targets
    cells = [{"id": 1, "x": 10.0, "y": 10.0},
             {"id": 2, "x": 12.0, "y": 10.0, "excluded": True, "excl_reason": "manual"},
             {"id": 3, "x": 14.0, "y": 10.0, "excluded": True, "excl_reason": "debris"},
             {"id": 4, "x": 16.0, "y": 10.0, "excluded": True, "excl_reason": "debris"}]
    plan = plan_gated_targets(cells, None, {}, Similarity(a=complex(1.0, 0.0), b=0j))
    counts = build_export_manifest(plan, scope="all", gates_meta=[], fiducial_labels=[], output_files=[],
                                   timestamp="t", git_commit="g")["counts"]
    assert counts["excluded_manual"] == 1, counts
    assert counts["excluded_debris"] == 2, counts
    assert counts["matched"] == 1, counts
