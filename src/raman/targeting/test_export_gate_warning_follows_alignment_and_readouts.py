"""The orange targeting-gate warning above Export follows the actions that change it (review 8, 14).

`_export_gate_warning_lbl` says when the colour chosen for targeting has readouts that are out of date
(its rotation or alignment changed since they were computed) or whose last compute failed. It was only
written by `_refresh_export_preview`, which a nudge, a rotation and Compute Per-Cell Readouts never ran —
so after aligning, the warning the spec promises (§3.3) did not appear, and after a recompute a stale
"out of date" stayed up next to the Export button.

Real per-colour widgets and canvas items on a real TargetingWindow over a REAL AppState
(test_fl_channels_window._window), real export-preview widgets and the real `_refresh_export_preview`,
driven through the operator's controls (spin boxes, the Rotate button, `_on_compute_readouts`). Blue and
Green carry DISTINCT planes, readouts and gates, and Blue is nudged or rotated as a control, so a warning
bound to the wrong colour (the Aligning channel rather than the targeting one) cannot pass.
"""
import numpy as np
from qtpy.QtWidgets import QComboBox, QLabel, QPushButton

from raman.imaging import fl_channels, fl_slots
from raman.targeting.test_fl_channels_window import _VAL, _app, _load, _window  # noqa: F401

_PROV = {"applied": False, "method": None, "scope": None, "rot": 0, "offset": [0, 0]}
_GATE = {"thresholds": [500.0], "groups": [{"name": "negative", "exclude": False, "target": False},
                                           {"name": "positive", "exclude": False, "target": True}]}


def _export_window(hw):
    """Blue and Green loaded with current readouts and a gate each; Green's gate chosen for targeting."""
    w = _window(hw)
    w._cfg = {}
    w._central = None
    w._gate_channel_combo = QComboBox()
    w._export_preview_lbl = QLabel()
    w._export_gate_warning_lbl = QLabel()
    w._export_btn = QPushButton()
    w._ensure_blank_labels = lambda: None             # no bright-field label mask in this stand-in
    for cid in ("0", "1"):
        _load(w, cid, hw=hw)
    fl = w._state["fl"]
    w._state["mosaic_cells"] = [
        {"id": 1, "x": 10.0, "y": 10.0, "fl": {"0": 110.0, "1": 900.0}, "fl_raw": {"0": 110.5, "1": 900.5}},
        {"id": 2, "x": 20.0, "y": 20.0, "fl": {"0": 950.0, "1": 100.0}, "fl_raw": {"0": 950.5, "1": 100.5}},
    ]
    for cid in ("0", "1"):
        fl["readout_flatfield"][cid] = dict(_PROV)
        fl["gates"][cid] = dict(_GATE)
    w._set_gate_channel("1", by_operator=True)       # the operator chooses Green's gate (refreshes the preview)
    plans = []
    real_plan = w._preview_plan
    w._preview_plan = lambda *a, **k: plans.append(1) or real_plan(*a, **k)
    w.plans = plans
    return w


def _warning(w):
    lbl = w._export_gate_warning_lbl
    return lbl.text(), not lbl.isHidden()


def _align(w, cid, dx, dy):
    w._fl_align_combo.setCurrentIndex(w._fl_align_combo.findData(cid))
    w._spn_fl_dx.setValue(dx)
    w._spn_fl_dy.setValue(dy)


def _readouts_by_plane(fail_value=None):
    """A stand-in compute whose values come from the plane it is given (so each colour gets its own), and
    which raises for the plane whose value is ``fail_value``."""
    def _compute(cells, plane, **_k):
        v = float(np.asarray(plane)[0, 0])
        if v == fail_value:
            raise MemoryError("simulated")
        return ({c["id"]: v for c in cells}, {c["id"]: v + 0.5 for c in cells},       # (raw, active, provenance)
                {"applied": False, "method": None, "scope": None})
    return _compute


def test_nudging_the_targeting_color_shows_the_out_of_date_warning_without_re_planning(_app):
    w = _export_window((60, 84))
    assert _warning(w) == ("", False), "control: current readouts, no warning"
    _align(w, "0", 4, -3)                              # Blue is out of date, but Blue's gate is not chosen
    assert fl_slots.readouts_out_of_date(w._state["fl"], "0")
    assert _warning(w) == ("", False), "the warning names a colour whose gate does not drive targeting"
    _align(w, "1", 5, 0)                               # the targeting colour
    text, shown = _warning(w)
    assert "Green" in text and "out of date" in text and shown, (text, shown)
    assert w.plans == [], "a nudge changes no gated cell, so it must not re-plan the export per spin-box click"
    _align(w, "1", 0, 0)                               # nudged back to where the readouts were computed
    assert _warning(w) == ("", False), "a stale 'out of date' stayed after the alignment was restored"


def test_rotating_the_targeting_color_shows_the_out_of_date_warning(_app):
    w = _export_window((64, 64))                       # square: a quarter turn still fits the bright field
    w._fl_align_combo.setCurrentIndex(w._fl_align_combo.findData("0"))
    w._btn_rotate_fl.click()                           # RAMAN_SYNC_COMPUTE runs the worker inline
    assert fl_slots.channel(w._state["fl"], "0")["rot"] == 1, "control: Blue rotated"
    assert _warning(w) == ("", False)
    w._fl_align_combo.setCurrentIndex(w._fl_align_combo.findData("1"))
    w._btn_rotate_fl.click()
    assert fl_slots.channel(w._state["fl"], "1")["rot"] == 1, "control: Green rotated"
    text, shown = _warning(w)
    assert "Green" in text and "out of date" in text and shown, (text, shown)


def test_a_successful_recompute_clears_the_warning_and_re_plans_the_preview(_app, monkeypatch):
    w = _export_window((60, 84))
    _align(w, "1", 5, 0)
    w._refresh_export_preview()                        # e.g. a band click: the warning is up
    assert "out of date" in _warning(w)[0], "control: the warning is up"
    w._export_preview_lbl.setText("STALE PREVIEW")
    monkeypatch.setattr(fl_channels, "compute_readouts_dual", _readouts_by_plane())
    w._on_compute_readouts()
    assert [c["fl"]["1"] for c in w._state["mosaic_cells"]] == [_VAL["1"] + 0.5] * 2, "control: Green recomputed"
    assert _warning(w) == ("", False), "a stale 'out of date' warning stayed up after the recompute"
    assert w._export_preview_lbl.text() != "STALE PREVIEW", (
        "the gate selects by the new readouts, so the preview must be re-planned after a compute")


def test_a_failed_compute_of_the_targeting_color_shows_the_failed_warning(_app, monkeypatch):
    w = _export_window((60, 84))
    monkeypatch.setattr(fl_channels, "compute_readouts_dual", _readouts_by_plane(fail_value=float(_VAL["1"])))
    w._on_compute_readouts()
    assert [c["fl"]["0"] for c in w._state["mosaic_cells"]] == [_VAL["0"] + 0.5] * 2, "control: Blue computed"
    text, shown = _warning(w)
    assert "Computing Green readouts failed" in text and shown, (text, shown)
    monkeypatch.setattr(fl_channels, "compute_readouts_dual", _readouts_by_plane())
    w._on_compute_readouts()
    assert _warning(w) == ("", False), "the 'failed' warning stayed up after a successful recompute"
