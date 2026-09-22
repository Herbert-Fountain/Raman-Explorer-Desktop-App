"""The Targeting Setup left column, simplified (Herb, 2026-09-22) — and the rule that makes hiding safe.

Three requests: (A) the Load Bright Field Image group loses the multi-coverslip hint and shows Camera
binning / Zoom only when needed; (B) the fluorescence group keeps Compute Per-Cell Readouts and puts the
alignment and flat-field options behind "Show Advanced Options", with the readout line shown only when it
asks something of the operator; (C) the Display group starts with a Channel picker that the per-channel
Opacity / Brightness / Contrast / Reset act on, and the four layer buttons are gone (the "Show" checkboxes
beside each file are the switch).

THE RULE: a hidden control that holds a NON-DEFAULT value would keep changing the data unseen, so a
hidden control stays hidden only while it is at its default. Every test here that checks something is
hidden also checks that a non-default value brings it back.

Built through the REAL ``open()`` against a real AppState (or the real Display + fluorescence builders on
a real TargetingWindow), and checked on RENDERED pyqtgraph state (``opacity()``, ``isVisible()``) with a
DISTINCT value per channel, each after a control assertion, so nothing here can pass vacuously.
"""
import inspect

import numpy as np
import pytest
from qtpy.QtWidgets import (QApplication, QCheckBox, QComboBox, QGroupBox, QLabel, QPushButton, QSlider,
                            QWidget)

from raman.imaging import fl_slots
from raman.targeting.targeting_session import SessionMixin
from raman.targeting.test_slide_wells_keep_one_capture import slide  # noqa: F401  (fixture)
from raman.targeting.test_targeting_window import _mk

N = 64                                          # square, so a quarter turn still fits the bright field
_BASE = {"0": 1000, "1": 20000, "2": 40000}
_FL_GROUP = "Load Fluorescence Channel Images"


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _bf():
    img = np.zeros((N, N), np.float32)
    return {"path": "/b/well.tif", "img": img, "ov": img, "ds": 1, "lo": 0.0, "hi": 1.0, "W": N, "H": N}


def _res(cid):
    yy, xx = np.mgrid[0:N, 0:N]
    return {"path": f"/fl/{cid}.tif", "plane": (_BASE[cid] + 10 * yy + xx).astype(np.uint16),
            "collapse": "plane", "plane_sums": (), "warning": None, "capture_field": None,
            "resampled_from": None, "rot": 0}


def _cells():
    return [{"id": 1, "x": 15.0, "y": 12.0, "outline": [[10, 8], [20, 8], [20, 16], [10, 16]]},
            {"id": 2, "x": 45.0, "y": 40.0, "outline": [[40, 36], [50, 36], [50, 44], [40, 44]]}]


def _window(loaded=()):
    tw, *_ = _mk()
    tw._test_central = tw.open()
    tw._apply_bf_loaded(_bf())
    for cid in loaded:
        assert tw._apply_fl_channel_loaded(_res(cid), cid, orig_name=f"stain_{cid}.tif") is True
    return tw


def _group(tw, title):
    hits = [g for g in tw._test_central.findChildren(QGroupBox) if g.title() == title]
    assert len(hits) == 1, (title, len(hits))
    return hits[0]


def _shown(widget, root):
    """Would the operator see it once the window is up: visible relative to its group."""
    return widget.isVisibleTo(root)


# ==== (A) Load Bright Field Image ======================================================================

def test_the_several_coverslips_hint_is_gone(_app):
    tw = _window()
    grp = _group(tw, "Load Bright Field Image")
    assert any(lbl.text().startswith("Imaging objective") for lbl in grp.findChildren(QLabel)), \
        "control: the group's own labels are found"
    texts = [lbl.text() for lbl in tw._test_central.findChildren(QLabel)]
    assert not any("Several coverslips" in t for t in texts)


def _scale_rows(tw):
    form = tw._imaging_scale_form
    return {name: (form.labelForField(field), field)
            for name, field in (("objective", tw._imaging_obj_combo), ("binning", tw._imaging_bin_spin),
                                ("zoom", tw._imaging_zoom_spin))}


def test_binning_and_zoom_rows_are_hidden_at_their_defaults(_app):
    tw = _window()
    grp = _group(tw, "Load Bright Field Image")
    rows = _scale_rows(tw)
    lbl, field = rows["objective"]
    assert lbl.text() == "Imaging objective:" and _shown(lbl, grp) and _shown(field, grp), \
        "control: the objective row stays"
    assert rows["binning"][0].text() == "Camera binning:" and rows["zoom"][0].text() == "Zoom:"
    assert tw._imaging_bin_spin.value() == 1 and tw._imaging_zoom_spin.value() == pytest.approx(1.0)
    for name in ("binning", "zoom"):
        lbl, field = rows[name]
        assert not _shown(lbl, grp) and not _shown(field, grp), f"the {name} row (label AND field) must hide"


@pytest.mark.parametrize("which, value", [("binning", 2), ("zoom", 1.5)])
def test_a_non_default_binning_or_zoom_shows_both_rows_again(_app, which, value):
    tw = _window()
    grp = _group(tw, "Load Bright Field Image")
    spin = tw._imaging_bin_spin if which == "binning" else tw._imaging_zoom_spin
    spin.setValue(value)
    for name in ("binning", "zoom"):
        lbl, field = _scale_rows(tw)[name]
        assert _shown(lbl, grp) and _shown(field, grp), f"{which}={value} is in use: the {name} row must show"
    spin.setValue(1)
    for name in ("binning", "zoom"):
        lbl, field = _scale_rows(tw)[name]
        assert not _shown(lbl, grp) and not _shown(field, grp), "back at the default, the rows hide again"


# ==== (B) Fluorescence: advanced options ===============================================================

def _advanced_widgets(tw):
    return [tw._fl_align_combo, tw._btn_rotate_fl, tw._spn_fl_dx, tw._spn_fl_dy, tw._btn_reset_fl_align,
            tw._chk_flatfield, tw._ff_method_combo]


def _assert_advanced_hidden(tw, grp):
    assert not _shown(tw._fl_advanced_box, grp)
    assert not any(_shown(w, grp) for w in _advanced_widgets(tw))


def _assert_locked_open(tw, grp, *words):
    chk = tw._chk_fl_advanced
    assert chk.isChecked() and not chk.isEnabled(), "in use: ticked AND locked"
    assert _shown(tw._fl_advanced_box, grp) and all(_shown(w, grp) for w in _advanced_widgets(tw))
    for word in words:
        assert word in chk.toolTip(), (word, chk.toolTip())
    assert "hid" in chk.toolTip(), "the tooltip must say resetting lets the options hide again"


def test_advanced_options_are_hidden_by_default_and_compute_stays_visible(_app):
    tw = _window(loaded=("0",))
    grp = _group(tw, _FL_GROUP)
    chk = tw._chk_fl_advanced
    assert chk.text() == "Show Advanced Options" and chk.objectName() == "chk_fl_advanced"
    assert _shown(tw._btn_compute_readouts, grp) and tw._btn_compute_readouts.isEnabled()
    assert _shown(chk, grp) and not chk.isChecked() and chk.isEnabled()
    assert not tw._chk_flatfield.isChecked(), "flat-field stays OFF by default (raw intensities)"
    _assert_advanced_hidden(tw, grp)
    chk.click()                                                   # the operator asks to see them
    assert _shown(tw._fl_advanced_box, grp) and all(_shown(w, grp) for w in _advanced_widgets(tw))
    chk.click()
    _assert_advanced_hidden(tw, grp)


def test_the_file_rows_stay_visible(_app):
    tw = _window(loaded=("0",))
    grp = _group(tw, _FL_GROUP)
    w = tw._fl_row_widgets["0"]
    for key in ("add", "remove", "file", "name", "mode", "gate"):
        assert _shown(w[key], grp), key


def test_a_nonzero_offset_forces_the_options_open_and_locked_until_reset(_app):
    tw = _window(loaded=("0",))
    grp = _group(tw, _FL_GROUP)
    tw._chk_fl_advanced.click()
    tw._spn_fl_dx.setValue(12)                                    # a nudge, as the operator makes it
    assert fl_slots.channel(tw._state["fl"], "0")["offset"] == [12, 0], "control: the offset is stored"
    _assert_locked_open(tw, grp, "Blue", "offset")
    tw._btn_reset_fl_align.click()
    assert fl_slots.channel(tw._state["fl"], "0")["offset"] == [0, 0]
    assert tw._chk_fl_advanced.isEnabled(), "reset: the checkbox unlocks"
    assert tw._chk_fl_advanced.isChecked(), "...and stays ticked until the operator unticks it"
    tw._chk_fl_advanced.click()
    _assert_advanced_hidden(tw, grp)


def test_a_nonzero_rotation_forces_the_options_open_and_locked_until_rotated_back(_app):
    tw = _window(loaded=("0",))
    grp = _group(tw, _FL_GROUP)
    tw._chk_fl_advanced.click()
    tw._btn_rotate_fl.click()                                     # synchronous under the test conftest
    assert fl_slots.channel(tw._state["fl"], "0")["rot"] == 1, "control: the rotation happened"
    _assert_locked_open(tw, grp, "Blue", "rotated")
    for _ in range(3):
        tw._btn_rotate_fl.click()
    assert fl_slots.channel(tw._state["fl"], "0")["rot"] == 0
    assert tw._chk_fl_advanced.isEnabled()


def test_flat_field_on_forces_the_options_open_and_locked_until_off(_app):
    tw = _window(loaded=("0",))
    grp = _group(tw, _FL_GROUP)
    tw._chk_fl_advanced.click()
    tw._chk_flatfield.click()
    assert tw._chk_flatfield.isChecked()
    _assert_locked_open(tw, grp, "flat-field")
    tw._chk_flatfield.click()
    assert tw._chk_fl_advanced.isEnabled()
    tw._chk_fl_advanced.click()
    _assert_advanced_hidden(tw, grp)


def test_an_offset_on_a_color_other_than_the_aligning_one_still_counts(_app):
    """Read from the channel records, not the spin boxes: they show only the Aligning channel."""
    tw = _window(loaded=("0", "1"))
    grp = _group(tw, _FL_GROUP)
    tw._fl_align_combo.setCurrentIndex(tw._fl_align_combo.findData("1"))
    tw._spn_fl_dy.setValue(-5)
    tw._fl_align_combo.setCurrentIndex(tw._fl_align_combo.findData("0"))
    assert (tw._spn_fl_dx.value(), tw._spn_fl_dy.value()) == (0, 0), "control: the spins show Blue's (0, 0)"
    _assert_locked_open(tw, grp, "Green")


def _restore_item(cid, **meta):
    return {"meta": {"cid": cid, **meta}, "res": _res(cid), "error": None, "path": None, "in_bundle": False}


@pytest.mark.parametrize("meta, disp, words", [
    ({"offset": [7, -3]}, {}, ("Blue", "offset")),
    ({"rot": 1}, {}, ("Blue", "rotated")),
    ({}, {"flatfield": True}, ("flat-field",)),
])
def test_a_session_restore_holding_an_in_use_option_opens_and_locks_it(_app, meta, disp, words):
    tw = _window()
    grp = _group(tw, _FL_GROUP)
    _assert_advanced_hidden(tw, grp)                              # control: nothing in use yet
    tw._restore_fl({"fl_channels": [_restore_item("0", **meta)]}, {}, [], "well.zip")
    tw._restore_display_settings(dict(disp), {"fl_channels": {"0": {"visible": True, "bc": [0, 0]}}})
    ch = fl_slots.channel(tw._state["fl"], "0")
    assert ch["plane"] is not None and ch["offset"] == list(meta.get("offset", [0, 0]))
    assert ch["rot"] == meta.get("rot", 0) and tw._chk_flatfield.isChecked() == bool(disp.get("flatfield"))
    _assert_locked_open(tw, grp, *words)


def test_a_restore_with_everything_at_default_keeps_the_options_hidden(_app):
    tw = _window()
    grp = _group(tw, _FL_GROUP)
    tw._restore_fl({"fl_channels": [_restore_item("0")]}, {}, [], "well.zip")
    tw._restore_display_settings({"flatfield": False}, {"fl_channels": {"0": {"visible": True}}})
    assert fl_slots.loaded_cids(tw._state["fl"]) == ["0"], "control: the color was restored"
    _assert_advanced_hidden(tw, grp)
    assert tw._chk_fl_advanced.isEnabled()


def test_removing_the_offset_color_or_the_bright_field_unlocks(_app, monkeypatch):
    tw = _window(loaded=("0",))
    monkeypatch.setattr(tw, "_fl_discard_confirmed", lambda *a, **k: True)
    tw._spn_fl_dx.setValue(4)
    assert not tw._chk_fl_advanced.isEnabled(), "control: locked by the offset"
    tw._remove_fl_channel("0")
    assert tw._chk_fl_advanced.isEnabled(), "the offset went with its color"
    tw._apply_fl_channel_loaded(_res("0"), "0", orig_name="b.tif")
    tw._spn_fl_dx.setValue(4)
    assert not tw._chk_fl_advanced.isEnabled()
    tw._remove_bf()
    assert tw._chk_fl_advanced.isEnabled(), "removing the bright field clears every color"


def test_a_well_swap_refresh_re_evaluates_from_state(_app):
    """The well swap resets state and then runs OVERLAY_REFRESHERS (which include _reset_fl_controls)."""
    tw = _window(loaded=("0",))
    assert tw._chk_fl_advanced.isEnabled(), "control"
    fl_slots.channel(tw._state["fl"], "0")["offset"] = [0, 9]     # the swapped-in well's alignment
    tw._reset_fl_controls()
    assert not tw._chk_fl_advanced.isEnabled() and tw._chk_fl_advanced.isChecked()
    fl_slots.channel(tw._state["fl"], "0")["offset"] = [0, 0]
    tw._reset_fl_controls()
    assert tw._chk_fl_advanced.isEnabled()


def _computed_with_flatfield():
    """Blue's readouts carry flat-field-corrected provenance while the checkbox is off — what a restored
    slide-cut well holds (its bundle says display.flatfield False beside the slide's corrected readouts).
    Toggling the checkbox in the window recomputes, so the mismatch only arrives with a restore."""
    tw = _current()
    assert tw._chk_fl_advanced.isEnabled(), "control: nothing in use yet"
    tw._state["fl"]["readout_flatfield"]["0"].update(applied=True, method="local", scope="image")
    tw._refresh_readouts_indicator()                              # every restore / well swap runs it
    assert not tw._chk_flatfield.isChecked(), "control: flat-field is off"
    return tw


def test_corrected_readouts_with_flat_field_off_keep_the_options_locked_open(_app):
    """Flat-field is in use while the readouts on hand were computed WITH it, even though the checkbox is
    off (a slide-cut well restores it off): the visible Compute would otherwise silently swap them for
    uncorrected values. A recompute with it off makes the readouts raw again and unlocks the options."""
    tw = _computed_with_flatfield()
    grp = _group(tw, _FL_GROUP)
    _assert_locked_open(tw, grp, "Blue", "flat-field corrected")
    tw._on_compute_readouts()
    assert tw._state["fl"]["readout_flatfield"]["0"]["applied"] is False, "control: now raw readouts"
    assert tw._chk_fl_advanced.isEnabled(), "readouts and checkbox agree again: the options unlock"
    tw._chk_fl_advanced.click()
    _assert_advanced_hidden(tw, grp)


def test_a_slide_cut_well_with_corrected_readouts_opens_with_the_options_locked(slide):
    """The real path: Save Slide Wells writes display.flatfield False beside corrected readouts; opening
    the well restores the checkbox off. The options must not be hidden."""
    from raman.targeting.test_slide_wells_keep_one_capture import _OPENED, _open
    tw = slide.tw
    _open(slide, _OPENED)
    assert (tw._state["fl"].get("readout_flatfield") or {}).get("0", {}).get("applied") is True,         "control: the well's readouts are flat-field corrected"
    assert not tw._chk_flatfield.isChecked(), "control: the restored checkbox says off"
    assert not tw._fl_advanced_box.isHidden() and not tw._chk_fl_advanced.isEnabled()
    assert "flat-field corrected" in tw._chk_fl_advanced.toolTip()


# ==== (B) the readout line =============================================================================

def _line(tw):
    return _shown(tw._lbl_readouts, _group(tw, _FL_GROUP)), tw._lbl_readouts.text()


def test_the_readout_line_is_hidden_with_nothing_loaded(_app):
    tw = _window()
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert text == "Readout Not Computed" and not shown


def test_the_readout_line_shows_a_color_never_computed_then_hides_once_current(_app):
    tw = _window(loaded=("0",))
    shown, text = _line(tw)
    assert "Blue not computed" in text and shown
    tw._state["mosaic_cells"] = _cells()
    tw._on_compute_readouts()
    shown, text = _line(tw)
    assert "Blue ✓" in text and "#0a8a0a" in tw._lbl_readouts.styleSheet(), "control: every color current"
    assert not shown, "the green all-current line is hidden"


def _current(loaded=("0",)):
    tw = _window(loaded=loaded)
    tw._state["mosaic_cells"] = _cells()
    tw._on_compute_readouts()
    assert not _line(tw)[0], "control: all current, hidden"
    return tw


def test_the_readout_line_shows_when_out_of_date(_app):
    tw = _current()
    tw._spn_fl_dx.setValue(3)
    shown, text = _line(tw)
    assert "Blue out of date" in text and shown


def test_the_readout_line_shows_when_readouts_are_missing_for_some_cells(_app):
    tw = _current()
    tw._state["mosaic_cells"].append({"id": 3, "x": 30.0, "y": 30.0,
                                      "outline": [[28, 28], [32, 28], [32, 32], [28, 32]]})
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert "Blue missing for 1 cell" in text and shown


def test_the_readout_line_shows_when_the_last_compute_failed(_app):
    tw = _current()
    fl_slots.channel(tw._state["fl"], "0")["readout_error"] = "boom"
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert "Blue failed" in text and shown


def test_the_readout_line_shows_when_a_file_is_missing(_app):
    tw = _current()
    rec = fl_slots.ensure_channel(tw._state["fl"], "1")
    rec.update(file_missing=True)
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert "Green file missing" in text and shown


def test_the_readout_line_shows_object_mode_holding_old_readouts(_app):
    tw = _current()
    fl_slots.channel(tw._state["fl"], "0")["mode"] = "object"
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert "Blue not recomputed (Object mode)" in text and shown


def test_the_readout_line_stays_hidden_for_an_object_mode_color_with_no_readouts(_app):
    tw = _window(loaded=("0",))
    assert _line(tw)[0], "control: an Intensity color never computed shows"
    fl_slots.channel(tw._state["fl"], "0")["mode"] = "object"
    tw._refresh_readouts_indicator()
    shown, text = _line(tw)
    assert "Blue not computed (Object mode)" in text and not shown, "Compute never asks for it: nothing to do"


# ==== (C) Display ======================================================================================

def _describe(widget):
    """What the operator sees in one Display row, as a short tuple of labels."""
    if isinstance(widget, QLabel):
        return (widget.text(),)
    if isinstance(widget, QPushButton):
        return (widget.text(),)
    if isinstance(widget, QSlider):
        return ("<slider>",)
    if isinstance(widget, QComboBox):
        return ("<combo>",)
    out = ()
    for child in widget.findChildren(QWidget):
        if child.parent() is widget:
            out += _describe(child)
    return out


def test_the_display_group_order_is_channel_flips_rotate_opacity_brightness_contrast_reset(_app):
    tw = _window()
    grp = _group(tw, "Display")
    lay = grp.layout()
    rows = [_describe(lay.itemAt(i).widget()) for i in range(lay.count()) if lay.itemAt(i).widget()]
    assert rows == [("Channel:", "<combo>"), ("⇋ Mirror Horizontal", "⇅ Flip Vertical"), ("⟳ Rotate 90°",),
                    ("Opacity",), ("<slider>",), ("Brightness",), ("<slider>",), ("Contrast",), ("<slider>",),
                    ("Reset",)], rows
    combo = tw._bc_target_combo
    assert combo.parent() is not None and combo in grp.findChildren(QComboBox)
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Bright Field", "Blue Fluorescence", "Green Fluorescence", "Red Fluorescence"]
    assert [combo.model().item(i).isEnabled() for i in range(combo.count())] == [True, False, False, False]
    texts = [lbl.text() for lbl in tw._test_central.findChildren(QLabel)]
    assert "Fluorescence Opacity" not in texts and "Adjusting" not in texts


def test_no_layer_toggle_button_is_on_the_panel(_app):
    tw = _window(loaded=("0", "1", "2"))
    central = tw._test_central
    toggles = [tw._tgl_bf, *tw._tgl_fl_channels.values()]
    assert all(t.isCheckable() for t in toggles) and tw._tgl_fl_channels["1"].isEnabled(), \
        "control: the backing switches exist and follow the loads"
    in_panel = set(central.findChildren(QPushButton))
    assert not any(t in in_panel for t in toggles), "a layer toggle is still in the window"
    names = {b.text() for b in in_panel}
    assert not names & {"Bright Field", "Blue Fluorescence", "Green Fluorescence", "Red Fluorescence"}


def _show_chk(tw, key):
    name = "chk_show_bf" if key == "bf" else f"chk_fl_show_{key}"
    (hit,) = [c for c in tw._test_central.findChildren(QCheckBox) if c.objectName() == name]
    return hit


def test_the_show_checkboxes_are_the_layer_switch(_app):
    tw = _window(loaded=("0", "1", "2"))
    items = {"bf": tw._bf_item, "blue": tw._fl_items["0"], "green": tw._fl_items["1"], "red": tw._fl_items["2"]}
    assert all(it.isVisible() for it in items.values()), "control: everything drawn"
    for key, item in items.items():
        chk = _show_chk(tw, key)
        chk.click()
        assert not item.isVisible(), f"unticking {key}'s Show must hide its layer"
        assert all(o.isVisible() for k, o in items.items() if k != key), f"{key} hid another layer"
        chk.click()
        assert item.isVisible()


# ---- per-channel opacity, on the rendered overview AND zoom-detail items ------------------------------

def _zoomed():
    """The real Display + fluorescence builders on a real TargetingWindow, zoomed in on a downsampled
    bright field so every image has BOTH an overview and a full-res detail item drawn."""
    from raman.targeting import test_fl_channels_window as fx
    w, bf_hw = fx._zoomed_window()
    for c in ("0", "1", "2"):
        fx._draw(w, c, hw=bf_hw)
    w._bf_detail.setImage(np.zeros((10, 10), np.float32))
    w._reset_fl_controls = lambda: None
    fx.tw.TargetingWindow._lod_update_single(w)
    for c in ("0", "1", "2"):
        w._bc_target_combo.model().item(w._bc_target_combo.findData("fl" + c)).setEnabled(True)
    return w


_DISTINCT = {"bf": 40, "fl0": 25, "fl1": 55, "fl2": 85}


def _items_of(w, key):
    return (w._bf_item, w._bf_detail) if key == "bf" else (w._fl_items[key[2:]], w._fl_details[key[2:]])


def _rendered(w):
    return {k: tuple(round(it.opacity(), 4) for it in _items_of(w, k)) for k in _DISTINCT}


def _set_opacity(w, key, value):
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData(key))
    w._sld_opacity.setValue(value)


def test_default_opacity_is_bright_field_100_and_each_color_70(_app):
    w = _zoomed()
    assert all(getattr(w._fl_details[c], "image", None) is not None for c in ("0", "1", "2")), \
        "control: every color's detail is drawn"
    assert _rendered(w) == {"bf": (1.0, 1.0), "fl0": (0.7, 0.7), "fl1": (0.7, 0.7), "fl2": (0.7, 0.7)}
    assert w._sld_opacity.value() == 100, "Bright Field is selected: the slider shows its 100"


def test_opacity_is_per_channel_on_the_overview_and_the_detail(_app):
    w = _zoomed()
    for key, value in _DISTINCT.items():
        _set_opacity(w, key, value)
    assert _rendered(w) == {k: (v / 100, v / 100) for k, v in _DISTINCT.items()}
    assert w._opacity_vals == _DISTINCT


def test_a_redrawn_color_keeps_its_own_opacity(_app):
    w = _zoomed()
    for key, value in _DISTINCT.items():
        _set_opacity(w, key, value)
    w._show_fl_channel("1")                                       # a redraw (load, rotate) re-sets opacity
    assert _rendered(w)["fl1"] == (0.55, 0.55) and _rendered(w)["fl0"] == (0.25, 0.25)


def test_switching_channel_shows_its_value_and_changes_no_item(_app):
    w = _zoomed()
    for key, value in _DISTINCT.items():
        _set_opacity(w, key, value)
    before = _rendered(w)
    for key, value in _DISTINCT.items():
        w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData(key))
        assert w._sld_opacity.value() == value, key
        assert _rendered(w) == before, f"choosing {key} changed a drawn opacity"


def test_reset_restores_only_the_selected_channel(_app):
    w = _zoomed()
    for key, value in _DISTINCT.items():
        _set_opacity(w, key, value)
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData("fl0"))
    w._sld_bright.setValue(30)
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData("fl1"))
    w._sld_bright.setValue(-20)
    w._sld_contrast.setValue(15)
    w._reset_bc()
    got = _rendered(w)
    assert got["fl1"] == (0.7, 0.7) and w._sld_opacity.value() == 70
    assert w._bc_vals["fl1"] == [0, 0] and (w._sld_bright.value(), w._sld_contrast.value()) == (0, 0)
    assert {k: got[k] for k in ("bf", "fl0", "fl2")} == {"bf": (0.4, 0.4), "fl0": (0.25, 0.25),
                                                          "fl2": (0.85, 0.85)}
    assert w._bc_vals["fl0"] == [30, 0], "another channel's brightness was reset"
    w._bc_target_combo.setCurrentIndex(w._bc_target_combo.findData("bf"))
    w._reset_bc()
    assert _rendered(w)["bf"] == (1.0, 1.0) and _rendered(w)["fl2"] == (0.85, 0.85)


# ---- opacity through save / restore ---------------------------------------------------------------------

def test_the_save_writes_each_colors_opacity_and_the_bright_fields(_app):
    tw = _window(loaded=("0", "1", "2"))
    for key, value in _DISTINCT.items():
        tw._bc_target_combo.setCurrentIndex(tw._bc_target_combo.findData(key))
        tw._sld_opacity.setValue(value)
    out = tw._fl_display_manifest()
    assert {c: d["opacity"] for c, d in out["fl_channels"].items()} == {"0": 25, "1": 55, "2": 85}
    assert "fl_opacity" not in out, "one shared value beside three differing ones would contradict them"
    src = inspect.getsource(SessionMixin._save_session)
    assert '"bf_opacity": int(self._opacity_pct("bf"))' in src


def _v4_fl_display(display):
    """What session_io hands the restore for a v4 manifest's display block."""
    from raman.session import session_io
    bundle = {"warnings": [], "cells": None, "gates": None}
    session_io._assemble_fl_bundle(bundle, {"display": display}, True, [], {}, [])
    return bundle["fl_display"]


def test_opacity_round_trips_through_a_save_and_a_restore(_app):
    src = _window(loaded=("0", "1", "2"))
    for key, value in _DISTINCT.items():
        src._bc_target_combo.setCurrentIndex(src._bc_target_combo.findData(key))
        src._sld_opacity.setValue(value)
    display = {"bf_opacity": src._opacity_pct("bf"), **src._fl_display_manifest()}
    dst = _window(loaded=("0", "1", "2"))
    assert dst._opacity_vals == {"bf": 100, "fl0": 70, "fl1": 70, "fl2": 70}, "control: a fresh window"
    dst._bc_target_combo.setCurrentIndex(dst._bc_target_combo.findData("fl1"))
    dst._restore_display_settings(display, _v4_fl_display(display))
    assert dst._opacity_vals == _DISTINCT
    drawn = {"bf": dst._bf_item.opacity(), **{"fl" + c: dst._fl_items[c].opacity() for c in ("0", "1", "2")}}
    assert drawn == pytest.approx({k: v / 100 for k, v in _DISTINCT.items()})
    assert dst._fl_details["2"].opacity() == pytest.approx(0.85) and dst._bf_detail.opacity() == pytest.approx(0.4)
    assert dst._sld_opacity.value() == 55, "the slider shows the selected channel's restored value"


def test_an_old_session_with_one_fl_opacity_gives_it_to_every_color_and_the_bright_field_100(_app):
    tw = _window(loaded=("0", "1", "2"))
    for key, value in _DISTINCT.items():                          # a previous session's values
        tw._bc_target_combo.setCurrentIndex(tw._bc_target_combo.findData(key))
        tw._sld_opacity.setValue(value)
    old = {"bf_visible": True, "fl_opacity": 35,
           "fl_channels": {c: {"visible": True, "bc": [0, 0]} for c in ("0", "1", "2")}}
    fl_display = _v4_fl_display(old)
    assert fl_display["fl_opacity"] == 35, "control: session_io passes the old shared value through"
    tw._restore_display_settings(old, fl_display)
    assert tw._opacity_vals == {"bf": 100, "fl0": 35, "fl1": 35, "fl2": 35}
    assert tw._bf_item.opacity() == pytest.approx(1.0)
    assert [tw._fl_items[c].opacity() for c in ("0", "1", "2")] == pytest.approx([0.35] * 3)


def test_a_v3_session_migrated_opacity_reaches_its_color(_app):
    """A schema-3 session's fl_opacity comes through migrate_v3_fluorescence into the same block."""
    disp = {"fl_color": "green", "fl_visible": True, "fl_opacity": 45}
    mig = fl_slots.migrate_v3_fluorescence({"channel_names": ["x"], "rot": 0, "offset": [0, 0]}, disp, [], {})
    tw = _window(loaded=("1",))
    tw._restore_display_settings(disp, mig["display"])
    assert tw._opacity_vals["fl1"] == 45 and tw._fl_items["1"].opacity() == pytest.approx(0.45)


# ==== (B) the readout line after a hand-drawn cell =====================================================

def test_a_hand_drawn_cell_after_compute_shows_the_readout_line(_app):
    """A cell drawn by hand after Compute has no readout: the line must come back and say so."""
    tw = _current()
    tw._region_inprog = {"verts": [[28.0, 28.0], [34.0, 28.0], [34.0, 34.0], [28.0, 34.0]]}
    tw._state["cell_draw_purpose"] = "add"
    tw._commit_cell_draw()
    assert len(tw._state["mosaic_cells"]) == 3, "control: the hand-drawn cell was added"
    shown, text = _line(tw)
    assert "Blue missing for 1 cell" in text and shown, text
