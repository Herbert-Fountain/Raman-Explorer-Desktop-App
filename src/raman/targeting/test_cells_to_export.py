"""Cells to export: every cell of the well by default, one focal band only when the operator chooses it.

HERB, 2026-10-20: "Will this collect all cells in a well or only the ones in a focal band. I want the default to
be to collect all cells per well with the option to choose only within a focal band if the user feels it is
necessary." His decisions: a "Cells to export" choice beside the export button ("All cells in the well", the
default, or "Only the selected focal band"); when the cells span more focus than the band tolerance, say so and
still export; every new image or well starts back at "All cells in the well".

Before this, Compute Bands made the export refuse until a band was selected, and then it wrote only that band.
"""
import os

import numpy as np
import pytest
import tifffile

from raman.imaging import focal_bands as fb
from raman.targeting import targeting_acquisition as ta
from raman.targeting.test_export_unification import _cells, _state, _StubWindow, _Spin, _with_band_plan
from raman.targeting.test_opening_a_slide_cut_well import _app, _open, _real_window, slide  # noqa: F401


class _Combo:
    def __init__(self, data):
        self._d = data

    def currentData(self):
        return self._d


def _no_dialogs(monkeypatch):
    """Any question or confirm reached in these tests is a failure, never a hang."""
    from raman.app import dialogs

    def _asked(*a, **_k):
        raise AssertionError(f"a dialog was put in a test that answers none: {a[1:]!r}")
    monkeypatch.setattr(dialogs, "question", _asked)
    monkeypatch.setattr(dialogs, "confirm", _asked)


def _in_limit_win(tmp_path):
    """The headless export window over the two cells inside the accuracy limit (cell 3 is far outside)."""
    return _StubWindow(_state(cells=[c for c in _cells() if c["id"] != 3]),
                       os.path.join(str(tmp_path), "p.csv"), npts=1)


def _all_cells(win):
    win._export_cells_combo = _Combo(ta.EXPORT_CELLS_ALL)


def _band_only(win):
    win._export_cells_combo = _Combo(ta.EXPORT_CELLS_BAND)


def _spread_win(tmp_path, tol):
    """The two-well band fixture with a focus that tilts 0.05 µm per pixel down the image."""
    from raman.targeting.test_export_per_well import _band_win
    st, win = _band_win(tmp_path, None)
    for lm in st["landmarks"]:
        lm["z"] = 0.05 * float(lm["pixel"][1])
    win._band_tol_spin = _Spin(tol)
    _all_cells(win)
    ok, note = win._compute_band_plan()
    assert ok, note
    return st, win


# --- the reader ------------------------------------------------------------------------------------------

def test_only_the_band_sentinel_means_band_only():
    class _W:
        pass
    w = _W()
    assert ta.export_cells_band_only(w) is False                      # no combo: the default
    w._export_cells_combo = _Combo(ta.EXPORT_CELLS_ALL)
    assert ta.export_cells_band_only(w) is False
    w._export_cells_combo = _Combo("something else")
    assert ta.export_cells_band_only(w) is False
    w._export_cells_combo = _Combo(ta.EXPORT_CELLS_BAND)
    assert ta.export_cells_band_only(w) is True
    from unittest.mock import MagicMock
    assert ta.export_cells_band_only(MagicMock()) is False             # a stand-in is never a band choice


# --- the default and the refusals -------------------------------------------------------------------------

def test_the_default_exports_every_cell_even_with_bands_and_a_selection(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    win = _in_limit_win(tmp_path)
    _with_band_plan(win, [1, 2])
    _all_cells(win)
    win._state["selected_band"] = 0
    prev = win._preview_plan()
    assert prev["band_idx"] is None and not prev["needs_band"], prev.get("scope")
    msg = win._export_with_confirm()
    assert not str(msg).startswith("ERROR"), msg
    written = sorted(os.listdir(str(tmp_path)))
    assert "p.csv" in written and not any("_band_" in n for n in written), written


def test_band_choice_with_no_plan_and_with_no_selection_are_refused_by_name(tmp_path):
    win = _in_limit_win(tmp_path)
    _band_only(win)
    prev = win._preview_plan()
    assert prev["needs_band"] and prev.get("_no_bands")
    assert win._export_block(prev) == (
        "“Only the selected focal band” is chosen but no focal bands are computed — press Compute Bands, then "
        "select a band in the band list or on the image, or choose “All cells in the well”.")
    _with_band_plan(win, [1, 2])
    _band_only(win)
    win._state["selected_band"] = None
    prev = win._preview_plan()
    assert prev["needs_band"] and not prev.get("_no_bands")
    assert win._export_block(prev) == (
        "Select a focal band in the band list or on the image to export it — or choose “All cells in the well”.")


def test_band_choice_exports_the_selected_band_as_today(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    win = _in_limit_win(tmp_path)
    _with_band_plan(win, [1, 2])
    _band_only(win)
    win._state["selected_band"] = 0
    win._refresh_band_list = lambda *a, **k: None
    win._refresh_band_overlay = lambda *a, **k: None
    msg = win._export_with_confirm()
    assert "wrote" in str(msg), msg
    assert "_band_00_z" in os.path.basename(win._state["point_list_path"])


# --- what the preview says ---------------------------------------------------------------------------------

def test_a_highlighted_band_under_all_cells_is_said_to_be_only_highlighted(tmp_path):
    win = _in_limit_win(tmp_path)
    _with_band_plan(win, [1, 2])
    _all_cells(win)
    win._state["selected_band"] = 0
    note = win._band_scope_note(win._preview_plan())
    assert "Band #00 is only highlighted: “All cells in the well” exports every cell." in note, note


def test_the_spread_is_said_in_the_preview_and_logged_only_for_two_or_more_bands(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    st, win = _spread_win(tmp_path / "three", 0.3)
    prev = win._preview_plan()
    spread = prev.get("focus_spread")
    assert spread and len(spread["bands"]) >= 2, spread
    sentence = fb.focus_spread_sentence(spread)
    assert sentence and sentence in win._band_scope_note(prev)
    msg = win._export_with_confirm()
    assert not str(msg).startswith("ERROR"), msg
    orange = [a[0] for a, k in win.logs if k.get("color") == "orange"]
    assert orange.count(sentence) == 1, orange
    st1, win1 = _spread_win(tmp_path / "one", 1.5)
    assert len(st1["band_plan"]["band_cells"]) == 1, "control: one band at this tolerance"
    prev1 = win1._preview_plan()
    assert fb.focus_spread_sentence(prev1.get("focus_spread")) == ""
    win1._export_with_confirm()
    assert not [a for a, k in win1.logs if k.get("color") == "orange" and "focal bands" in str(a[0])]


def test_the_explore_export_never_says_the_spread(tmp_path, monkeypatch):
    _no_dialogs(monkeypatch)
    st, win = _spread_win(tmp_path, 0.3)
    win._export_with_confirm(force_whole=True)
    assert not [a for a, k in win.logs if "focal bands, set-Z" in str(a[0] if a else "")], win.logs


# --- the time estimate counts one plan with the preview ---------------------------------------------------

def test_the_estimate_follows_the_cells_choice(tmp_path):
    st, win = _spread_win(tmp_path, 0.3)
    scope, n_cells, _nb, _ns, bands = win._planned_run()
    assert scope == "planned export" and bands is None, scope
    _band_only(win)
    scope_b, _n, _nb2, _ns2, bands_b = win._planned_run()
    assert scope_b == "focal bands" and bands_b and len(bands_b) >= 2, scope_b
    win2 = _in_limit_win(tmp_path / "none")
    _band_only(win2)
    scope_n, n_n, _a, _b, bands_n = win2._planned_run()
    assert scope_n == "no focal band selected — the estimate counts all cells" and bands_n is None
    assert n_n == 2, n_n


# --- the control itself ------------------------------------------------------------------------------------

def test_the_control_is_built_in_the_export_group(_app):
    from qtpy.QtWidgets import QComboBox, QGroupBox
    from raman.targeting.test_targeting_window import _mk
    tw, _reg, _ops, _shared = _mk()
    central = tw.open()
    exp = next(g for g in central.findChildren(QGroupBox) if g.title() == "Export WITec Coordinates")
    combo = exp.findChild(QComboBox, "cmb_export_cells")
    assert combo is tw._export_cells_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["All cells in the well",
                                                                  "Only the selected focal band"]
    assert [combo.itemData(i) for i in range(combo.count())] == [ta.EXPORT_CELLS_ALL, ta.EXPORT_CELLS_BAND]
    assert combo.currentIndex() == 0 and not combo.isHidden()
    lay = exp.layout()
    items = [lay.itemAt(i) for i in range(lay.count())]
    form_idx = next(i for i, it in enumerate(items)
                    if it.layout() is not None and it.layout().indexOf(combo) >= 0)
    prev_idx = next(i for i, it in enumerate(items) if it.widget() is tw._export_preview_lbl)
    assert form_idx < prev_idx


# --- every new image or well starts at All cells -----------------------------------------------------------

def test_a_new_bright_field_starts_at_all_cells(_app, tmp_path):
    tw = _real_window()
    tw._export_cells_combo.setCurrentIndex(1)
    path = str(tmp_path / "bf.tif")
    tifffile.imwrite(path, np.full((64, 64), 1000, np.uint16))
    tw._apply_bf_loaded(tw._read_bf_arrays(path))
    assert tw._export_cells_combo.currentIndex() == 0


def test_opening_another_well_starts_at_all_cells(slide):
    tw = slide.tw
    _open(slide, "A1")
    tw._export_cells_combo.setCurrentIndex(1)
    _open(slide, "B2")
    assert tw._export_cells_combo.currentIndex() == 0


def test_the_reset_is_an_overlay_refresher():
    from raman.app.well_swap import WellSwapDriver
    names = list(WellSwapDriver.OVERLAY_REFRESHERS)
    assert "_reset_export_cells" in names
    assert names.index("_reset_export_cells") < names.index("_show_mosaic_cells")
