"""Offscreen unit tests for the gui_flows harness helpers.

The flows themselves boot the real app on the native platform and are run by hand
(``python -m raman.app.gui_flows --flow fl_channels``). Everything a flow leans on to decide PASS or
FAIL — which button it pressed, which dialog it answered, whether a drawn image is a given color's
plane, whether a memory budget held — is plain logic, and a harness helper that is wrong makes every
flow built on it wrong in the same silent way. So each one is pinned here, headless, in the fast suite.
"""
import copy
import inspect
import json
import logging
import os
import subprocess
import sys
import threading
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from qtpy.QtCore import QMimeData, QPointF, Qt, QTimer, QUrl
from qtpy.QtGui import QClipboard, QColor, QCursor, QDropEvent, QFont
from qtpy.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QColorDialog, QComboBox, QDialog,
                            QFileDialog, QFontDialog, QFormLayout, QFrame, QGroupBox, QInputDialog, QLabel, QLineEdit,
                            QMessageBox, QProgressDialog, QPushButton, QRadioButton, QScrollArea, QSpinBox,
                            QVBoxLayout, QWidget, QWizard)

from raman.app import gui_flows


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _two_groups():
    """A bright-field group and a fluorescence group that BOTH hold an 'Add Tiff File' — the ambiguity
    the per-color flow must never fall into."""
    root = QWidget()
    lay = QVBoxLayout(root)
    bf = QGroupBox("Load Bright Field Image")
    QVBoxLayout(bf).addWidget(QPushButton("Add Tiff File"))
    fl = QGroupBox("Load Fluorescence Channel Images")
    fl_lay = QVBoxLayout(fl)
    add_blue = QPushButton("Add Tiff File")
    add_blue.setObjectName("btn_fl_add_blue")
    add_red = QPushButton("Add Tiff File")
    add_red.setObjectName("btn_fl_add_red")
    fl_lay.addWidget(add_blue)
    fl_lay.addWidget(add_red)
    form = QFormLayout()
    spin_dx, spin_dy = QSpinBox(), QSpinBox()
    form.addRow("Horizontal alignment offset (pixels)", spin_dx)
    form.addRow("Vertical alignment offset (pixels)", spin_dy)
    fl_lay.addLayout(form)
    lay.addWidget(bf)
    lay.addWidget(fl)
    return root, dict(bf=bf, fl=fl, add_blue=add_blue, add_red=add_red, dx=spin_dx, dy=spin_dy)


def test_named_finds_exactly_one_and_refuses_ambiguity(_app):
    root, w = _two_groups()
    assert gui_flows.named(root, QPushButton, "btn_fl_add_red") is w["add_red"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.named(root, QPushButton, "btn_fl_add_green")
    w["add_red"].setObjectName("btn_fl_add_blue")          # two widgets now share the name
    with pytest.raises(AssertionError, match="found 2"):
        gui_flows.named(root, QPushButton, "btn_fl_add_blue")


def test_click_named_presses_only_a_visible_enabled_button(_app):
    root, w = _two_groups()
    pressed = []
    w["add_blue"].clicked.connect(lambda: pressed.append("blue"))
    w["add_red"].clicked.connect(lambda: pressed.append("red"))
    assert gui_flows.click_named(root, "btn_fl_add_red") is w["add_red"]
    assert pressed == ["red"]
    w["add_red"].setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.click_named(root, "btn_fl_add_red")
    w["add_blue"].setVisible(False)
    with pytest.raises(AssertionError, match="HIDDEN"):
        gui_flows.click_named(root, "btn_fl_add_blue")
    assert pressed == ["red"]


def test_click_text_is_exact_and_needs_a_scoped_root(_app):
    root, w = _two_groups()
    with pytest.raises(AssertionError, match="found 3"):                 # unscoped: ambiguous
        gui_flows.click_text(root, "Add Tiff File")
    pressed = []
    w["bf"].findChildren(QPushButton)[0].clicked.connect(lambda: pressed.append("bf"))
    gui_flows.click_text(gui_flows.group(root, "Load Bright Field Image"), "Add Tiff File")
    assert pressed == ["bf"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.click_text(root, "Add Tiff")                            # exact, not substring


def test_group_matches_the_exact_title(_app):
    root, w = _two_groups()
    assert gui_flows.group(root, "Load Fluorescence Channel Images") is w["fl"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.group(root, "Load Fluorescence Channel Image")


def test_form_field_returns_the_input_beside_its_label(_app):
    root, w = _two_groups()
    assert gui_flows.form_field(root, "Horizontal alignment offset (pixels)") is w["dx"]
    assert gui_flows.form_field(root, "Vertical alignment offset (pixels)") is w["dy"]
    with pytest.raises(AssertionError, match="found 0"):
        gui_flows.form_field(root, "Horizontal alignment offset")


def test_select_combo_picks_by_prefix_and_refuses_a_disabled_item(_app):
    combo = QComboBox()
    combo.setObjectName("cmb_gate_channel")
    combo.addItems(["No Fluorescence Gate", "Blue (HarnessBlue)", "Green (HarnessGreen)"])
    seen = []
    combo.currentIndexChanged.connect(lambda i: seen.append(i))
    assert gui_flows.select_combo(combo, "green") == 2
    assert combo.currentText() == "Green (HarnessGreen)" and seen == [2]
    combo.model().item(1).setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.select_combo(combo, "Blue")
    with pytest.raises(AssertionError, match="no item starting"):
        gui_flows.select_combo(combo, "Red")
    assert combo.currentIndex() == 2


def test_type_text_fires_text_edited_like_an_operator(_app):
    edit = QLineEdit("old name")
    edited = []
    edit.textEdited.connect(lambda t: edited.append(t))
    gui_flows.type_text(edit, "HarnessGreen")
    assert edit.text() == "HarnessGreen"
    assert edited and edited[-1] == "HarnessGreen"
    edit.setEnabled(False)
    with pytest.raises(AssertionError, match="DISABLED"):
        gui_flows.type_text(edit, "x")


def test_text_added_returns_only_the_new_log_lines():
    assert gui_flows.text_added("a\nb", "a\nb\nrefused: Blue row") == "\nrefused: Blue row"
    assert gui_flows.text_added("old", "trimmed\nnew") == "trimmed\nnew"


def test_file_dialog_answer_keeps_the_app_picker_and_restores_qt(_app):
    from raman.app import dialogs
    orig_open = QFileDialog.__dict__["getOpenFileName"]
    orig_save = QFileDialog.__dict__["getSaveFileName"]
    owner = QWidget()
    with gui_flows.FileDialogAnswer(open_paths=["C:/a_blue.tif", "C:/b_red.tif"],
                                    save_paths=["C:/s.zip"]) as ans:
        assert dialogs.get_open_file(owner, "Pick Blue") == "C:/a_blue.tif"
        assert dialogs.get_open_file(owner, "Pick Red") == "C:/b_red.tif"
        assert dialogs.get_save_file(owner, "Save") == "C:/s.zip"
        assert dialogs.get_open_file(owner, "One too many") == ""          # nothing queued: cancelled
    assert [(k, c) for k, c, _p in ans.calls] == [("open", "Pick Blue"), ("open", "Pick Red"),
                                                  ("save", "Save"), ("open", "One too many")]
    assert ans.unexpected == ["open: 'One too many'"]
    assert ans.bad_parents == []
    assert QFileDialog.__dict__["getOpenFileName"] is orig_open
    assert QFileDialog.__dict__["getSaveFileName"] is orig_save


def test_file_dialog_answer_flags_a_non_widget_parent(_app):
    with gui_flows.FileDialogAnswer(open_paths=["x.tif"]) as ans:
        QFileDialog.getOpenFileName("not a widget", "Pick")
    assert ans.bad_parents == [("open", "Pick", "str")]


def test_message_box_driver_answers_confirm_through_the_real_dialogs_path(_app):
    from raman.app import dialogs
    assert "exec_" not in QMessageBox.__dict__ and "exec" not in QMessageBox.__dict__
    with gui_flows.MessageBoxDriver(answer_yes=True) as yes:
        assert dialogs.confirm(None, "Removing Blue discards its per-cell readouts and gate.") is True
        dialogs.warn(None, "just so you know")
    assert yes.texts == ["Removing Blue discards its per-cell readouts and gate.", "just so you know"]
    with gui_flows.MessageBoxDriver(answer_yes=False) as no:
        assert dialogs.confirm(None, "Replace Green?") is False
    assert no.texts == ["Replace Green?"]
    assert "exec_" not in QMessageBox.__dict__ and "exec" not in QMessageBox.__dict__


def test_modal_driver_drives_exec_and_exec_underscore_and_restores(_app):
    orig = {n: QDialog.__dict__[n] for n in ("exec", "exec_")}
    seen = []

    def _interact(dlg):
        seen.append(dlg.windowTitle())

    with gui_flows.ModalDriver(QDialog, _interact) as drv:
        # Checked BEFORE calling exec_(): an undriven exec_() would open a real modal loop and hang the run.
        assert QDialog.__dict__["exec_"] is not orig["exec_"], "exec_ is not driven"
        d1 = QDialog()
        d1.setWindowTitle("Gate channel: HarnessGreen")
        assert d1.exec_() == QDialog.DialogCode.Accepted
        d2 = QDialog()
        d2.setWindowTitle("second")
        assert d2.exec() == QDialog.DialogCode.Accepted
    assert seen == ["Gate channel: HarnessGreen", "second"] and drv.error is None
    assert {n: QDialog.__dict__[n] for n in ("exec", "exec_")} == orig

    class _Sub(QDialog):
        pass

    def _boom(dlg):
        raise RuntimeError("layout changed")

    with gui_flows.ModalDriver(_Sub, _boom) as bad:
        assert "exec_" in _Sub.__dict__, "exec_ is not driven"
        assert _Sub().exec_() == QDialog.DialogCode.Rejected
    assert bad.error == "RuntimeError: layout changed"
    assert "exec_" not in _Sub.__dict__ and "exec" not in _Sub.__dict__


def test_stand_in_cells_are_app_shaped_disjoint_and_inside():
    h, w = 1485, 1981                                            # the LaminB1 frame: non-square
    cells = gui_flows.stand_in_cells(h, w)
    assert len(cells) == 48 and [c["id"] for c in cells] == list(range(1, 49))
    assert all(set(c) == {"id", "x", "y", "area_px", "outline"} for c in cells)
    boxes = []
    for c in cells:
        xs = [p[0] for p in c["outline"]]
        ys = [p[1] for p in c["outline"]]
        assert min(xs) - 7 >= 0 and max(xs) + 7 < w and min(ys) - 7 >= 0 and max(ys) + 7 < h
        boxes.append((min(xs), min(ys), max(xs), max(ys)))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]


def test_plane_digest_binds_shape_dtype_and_content():
    a = np.arange(300 * 500, dtype=np.uint16).reshape(300, 500)
    assert gui_flows.plane_digest(a) == gui_flows.plane_digest(a.copy())
    b = a.copy()
    b[97, 89] += 1                                               # a sampled pixel
    assert gui_flows.plane_digest(b) != gui_flows.plane_digest(a)
    assert gui_flows.plane_digest(a.view(np.int16)) != gui_flows.plane_digest(a)   # same bytes, other dtype
    assert gui_flows.plane_digest(a[:, :499]) != gui_flows.plane_digest(a)


def test_overview_matches_plane_agrees_with_the_real_overview_rule():
    from raman.targeting.targeting_display import DisplayMixin
    rng = np.random.default_rng(3)
    green = rng.integers(0, 60000, (130, 170), dtype=np.uint16)
    red = rng.integers(0, 60000, (130, 170), dtype=np.uint16)
    ov, ds, _h, _w = DisplayMixin._make_overview(None, green, max_side=40, max_px=1000)
    assert ds > 1
    assert gui_flows.overview_matches_plane(ov, green, ds)
    assert not gui_flows.overview_matches_plane(ov, red, ds)          # same shape, other color
    assert not gui_flows.overview_matches_plane(ov.astype(np.float32), green, ds)
    full, ds1, _h, _w = DisplayMixin._make_overview(None, green)
    assert ds1 == 1 and gui_flows.overview_matches_plane(full, green, 1)
    assert not gui_flows.overview_matches_plane(full, red, 1)


def test_item_rect_lut_rgb_and_rect_if_drawn_read_the_rendered_item(_app):
    import pyqtgraph as pg
    from qtpy.QtCore import QRectF
    from raman.targeting.targeting_common import _FL_COLORS
    item = pg.ImageItem()
    assert gui_flows.rect_if_drawn(item) is None and gui_flows.lut_rgb(item) is None
    item.setImage(np.zeros((30, 50), dtype=np.uint16), autoLevels=False, levels=(0, 1))
    item.setRect(QRectF(7.0, -5.0, 1981.0, 1485.0))
    lut = np.zeros((256, 4), dtype=np.ubyte)
    lut[:, :3] = np.arange(256)[:, None] * np.array(_FL_COLORS["green"]) // 255   # dark -> the color
    lut[:, 3] = np.arange(256)
    item.setLookupTable(lut)
    assert gui_flows.item_rect(item) == (7.0, -5.0, 1981.0, 1485.0)
    assert gui_flows.rect_if_drawn(item) == (7.0, -5.0, 1981.0, 1485.0)
    assert gui_flows.lut_rgb(item) == tuple(_FL_COLORS["green"])


def test_make_fl_channel_tiffs_puts_each_stain_in_its_own_plane_with_distinct_content(tmp_path):
    from raman.imaging import fl_channels
    h, w = 37, 53
    paths = gui_flows.make_fl_channel_tiffs(tmp_path, (h, w), tile=(16, 16), chunk_rows=10)
    assert sorted(paths) == ["blue", "green", "red"]
    stain_plane = {"red": 0, "green": 1, "blue": 2}               # photometric RGB order, stated here
    planes = {}
    for key, path in paths.items():
        with tifffile.TiffFile(path) as tf:
            assert tf.pages[0].photometric.name == "RGB"
            arr = tf.asarray()
        assert arr.shape == (h, w, 3) and arr.dtype == np.uint16
        for k in range(3):
            if k == stain_plane[key]:
                assert arr[..., k].min() > 0
            else:
                assert not arr[..., k].any()
        assert gui_flows.tiff_plane_info(path) == (h, w, np.dtype(np.uint16))
        planes[key] = arr[..., stain_plane[key]].copy()
    keys = sorted(planes)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            assert not np.array_equal(planes[a], planes[b])
    cell = [{"id": 1, "outline": [[10, 8], [30, 8], [30, 24], [10, 24]]}]
    for key in keys:                                            # a nudge changes every color's readout
        still = fl_channels.compute_cell_readouts(cell, planes[key])[1]
        moved = fl_channels.compute_cell_readouts(cell, planes[key], offset=(7, -5))[1]
        assert still != moved


def test_extract_zip_member_streams_and_skips_an_identical_copy(tmp_path):
    payload = os.urandom(200_000)
    zp = tmp_path / "session.zip"
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("bright_field.tif", payload)
    dst = tmp_path / "out" / "bright_field.tif"
    assert gui_flows.extract_zip_member(zp, "bright_field.tif", dst) == str(dst)
    assert dst.read_bytes() == payload
    os.utime(dst, (1_000_000, 1_000_000))
    gui_flows.extract_zip_member(zp, "bright_field.tif", dst)
    assert dst.stat().st_mtime == 1_000_000                       # same size: not rewritten
    assert not (tmp_path / "out" / "bright_field.tif.part").exists()


def test_budget_verdict_never_passes_an_unmeasured_budget():
    assert gui_flows.budget_verdict(3000.0, 3600.0)[0] is True
    assert gui_flows.budget_verdict(3601.0, 3600.0)[0] is False
    assert gui_flows.budget_verdict(float("nan"), 3600.0)[0] is False
    ok, detail = gui_flows.budget_verdict(5000.0, None)
    assert ok is True and "no budget" in detail
    assert gui_flows.rss_mb() > 0


def test_wait_fl_load_waits_for_the_flag_AND_the_color_record(_app):
    from types import SimpleNamespace
    from qtpy.QtCore import QTimer
    from raman.core.app_state import AppState, FLState
    from raman.imaging import fl_slots
    st = AppState()
    st.setdefault("fl", FLState.new_state_dict())
    st["_fl_loading"] = True
    tw = SimpleNamespace(_state=st)

    def _finish_green():
        fl_slots.ensure_channel(st.get("fl"), "1")["plane"] = np.zeros((5, 9), dtype=np.uint16)
        st["_fl_loading"] = False

    assert gui_flows.wait_fl_load(tw, "1", timeout_s=0.3) is False           # still loading
    QTimer.singleShot(50, _finish_green)
    assert gui_flows.wait_fl_load(tw, "1", timeout_s=10) is True
    assert gui_flows.wait_fl_load(tw, "2", timeout_s=0.3) is False           # idle, but Red never loaded
    assert gui_flows.wait_fl_load(tw, None, timeout_s=0.3) is True           # idle is enough for a refusal


def test_main_hands_each_color_its_own_path_and_the_budgets(monkeypatch):
    seen = {}

    def _flow(objs, workdir, **kw):
        seen.update(kw)

    monkeypatch.setitem(gui_flows.FLOWS, "fl_channels", _flow)
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    rc = gui_flows.main(["--flow", "fl_channels", "--bf", "bf.tif", "--fl-blue", "b.tif",
                         "--fl-green", "g.tif", "--fl-red", "r.tif", "--rss-steady-mb", "3634",
                         "--rss-peak-mb", "5423", "--rss-release-slack-mb", "300",
                         "--rss-reopen-peak-mb", "8218"])
    assert rc == 0
    assert seen["bf"] == "bf.tif"
    assert seen["fl"] == {"blue": "b.tif", "green": "g.tif", "red": "r.tif"}
    assert seen["rss"] == {"steady": 3634.0, "peak": 5423.0, "release_slack": 300.0,
                           "reopen_peak": 8218.0}
    for key in ("slide", "save_wells", "shot"):
        assert key in seen


def test_main_defaults_to_the_real_laminb1_files_and_has_no_single_fl_flag(monkeypatch):
    seen = {}
    monkeypatch.setitem(gui_flows.FLOWS, "fl_channels", lambda objs, workdir, **kw: seen.update(kw))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    gui_flows.main(["--flow", "fl_channels"])
    assert seen["bf"] == gui_flows.DEFAULT_BF and seen["fl"] == gui_flows.DEFAULT_FL
    assert seen["rss"] == {"steady": None, "peak": None, "release_slack": None, "reopen_peak": None}
    with pytest.raises(SystemExit):
        gui_flows.main(["--flow", "fl_channels", "--fl", "x.tif"])


def test_boot_selects_the_operators_qt_binding_before_napari_imports_qt():
    src = inspect.getsource(gui_flows.boot)
    assert 'os.environ.setdefault("QT_API", "pyside6")' in src
    assert src.index('os.environ.setdefault("QT_API", "pyside6")') < src.index("import napari")


def test_flow_slide_regions_accepts_the_shared_keyword_set():
    params = inspect.signature(gui_flows.flow_slide_regions).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    assert "fl" not in params


def test_every_registered_flow_accepts_the_options_main_passes():
    assert set(gui_flows.FLOWS) == {"slide_regions", "slide_wells", "fl_channels",
                                    "cell_spectra_figure", "new_experiment",
                                    "one_image_is_one_well", "nucleus_seeded", "extrapolated_export",
                                    "well_tracking", "loose_sessions", "save_as_filed_well",
                                    "open_recent", "file_new_experiment", "close_with_unsaved_work",
                                    "close_a_clean_session", "plate_layout", "scale_bar_refusal", "zoom_figure",
                                    "no_scale_readers"}
    for fn in gui_flows.FLOWS.values():
        inspect.signature(fn).bind({}, "workdir", slide=None, bf=None, fl={}, save_wells=False,
                                   segment=False, wells=None, session=None, shot=None, rss={})


def test_the_cell_spectra_figure_flow_is_registered_and_takes_the_shared_keyword_set():
    """The first flow that reaches Results. Registered by name so `--flow cell_spectra_figure` is a
    real choice, and taking `session` by name because the bundle it reads is real data the repository
    does not track — the flow has to be pointable at another one."""
    assert gui_flows.FLOWS["cell_spectra_figure"] is gui_flows.flow_cell_spectra_figure
    params = inspect.signature(gui_flows.flow_cell_spectra_figure).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    assert "session" in params


def test_main_passes_the_session_path_through(monkeypatch):
    seen = {}
    monkeypatch.setitem(gui_flows.FLOWS, "cell_spectra_figure",
                        lambda objs, workdir, **kw: seen.update(kw))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    gui_flows.main(["--flow", "cell_spectra_figure", "--session", "somewhere/A5.zip"])
    assert seen["session"] == "somewhere/A5.zip"


def test_the_cell_spectra_figure_flow_says_so_when_its_bundle_is_missing(tmp_path, capsys):
    """A flow whose data is absent must FAIL with the reason and the way to fix it, not boot the app and
    then report a cascade of confusing steps. The bundle is real data and is deliberately untracked, so
    "it is not here" is an ordinary outcome on any machine but Herb's."""
    before = len(gui_flows._STEPS)
    out = gui_flows.flow_cell_spectra_figure({}, str(tmp_path),
                                             session=str(tmp_path / "nope.zip"))
    assert out is None
    steps = gui_flows._STEPS[before:]
    assert len(steps) == 1 and not steps[0]["ok"]
    assert "--session" in steps[0]["detail"] and "nope.zip" in steps[0]["detail"]
    del gui_flows._STEPS[before:]


def test_the_cell_spectra_figure_flow_waits_on_a_condition_not_on_a_fixed_pump():
    """QTest.qWait spins on processEvents holding the GIL, which starves the qt_worker thread the draw
    and the export run on — measured at 22-27 s against 0.12-0.19 s for the same job. Asserted over the
    AST, because the flow legitimately calls gui_probe.settle for short PAINT settles and a textual
    check could not tell the two apart."""
    import ast
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(gui_flows.flow_cell_spectra_figure)))
    called = {(n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", ""))
              for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert "wait_for" in called, f"the flow never waits on a condition: {sorted(called)}"
    assert "qWait" not in called
    # the control for the check itself
    bad = ast.parse("def f():\n    QTest.qWait(50)\n")
    assert "qWait" in {n.func.attr for n in ast.walk(bad)
                       if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}


def test_the_slide_wells_flow_is_registered_and_takes_the_shared_keyword_set():
    params = inspect.signature(gui_flows.flow_slide_wells).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    assert "segment" in params, "the 7.5-minute real segmentation must be opt-in, by name"


def test_main_passes_the_segment_flag_through(monkeypatch):
    seen = {}
    monkeypatch.setitem(gui_flows.FLOWS, "slide_wells", lambda objs, workdir, **kw: seen.update(kw))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    assert gui_flows.main(["--flow", "slide_wells", "--segment"]) == 0
    assert seen["segment"] is True
    seen.clear()
    gui_flows.main(["--flow", "slide_wells"])
    assert seen["segment"] is False


def test_main_passes_the_expected_well_count_through(monkeypatch):
    """How many wells the slide holds is the operator's to state, because the only thing the flow could
    infer it from is the file name — and it did, which put the synthetic stand-in's six on any real export
    not called "Full Slide". Absent the flag the flow must receive nothing, not a number."""
    seen = {}
    monkeypatch.setitem(gui_flows.FLOWS, "slide_wells", lambda objs, workdir, **kw: seen.update(kw))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    assert gui_flows.main(["--flow", "slide_wells", "--wells", "18"]) == 0
    assert seen["wells"] == 18
    seen.clear()
    gui_flows.main(["--flow", "slide_wells"])
    assert seen["wells"] is None, "an unstated count must stay unstated, not become the stand-in's"


def test_find_wells_asserts_the_circle_count_against_the_count_the_slide_holds():
    """``rows > 0`` stays green through a partial detection, and a partial detection is not hypothetical
    here: this module found 16 of the slide's 18 wells for three days (``raman.imaging.well_detection``'s
    module docstring records both the regression and the repair). The detector trims EXTRAS down to the
    expected count, so an equality bites exactly where the history is: under-detection."""
    src = inspect.getsource(gui_flows.flow_slide_wells)
    guard = src.split("Find Wells puts a circle on every well")[1][:400]
    assert "rows == want_wells" in guard, f"the count must be asserted, not just its sign: {guard[:200]}"
    body = src.split('"""')[2]          # past the docstring, whose example command names the file legitimately
    assert "Full Slide" not in body, "the expected count must be stated (--wells), not read off a file name"


def test_the_per_well_count_step_asserts_the_number_placed_and_not_a_non_empty_string():
    """The failure this flow exists to catch: stand-ins that belong to no well leave a truthful zero in
    every per-well count, and ``all(texts)`` passes on "0" because "0" is a non-empty string. Only the
    area columns may be satisfied by a marker — this slide carries no pixel size, so their marker is the
    honest reading — and every row must be read, not only the one the flow nudged."""
    src = inspect.getsource(gui_flows.flow_slide_wells)
    tail = src.split("the table carries the per-well counts and size columns")[1]
    assert "pair == want_txt" in tail, f"the counts must be compared to the placed numbers: {tail[:300]}"
    assert "for r in range(n_rows)" in tail, "every row, not row 0"
    assert "gate._table.item(0," not in src, "reading row 0 alone leaves seventeen wells unchecked"


def test_the_diameter_step_reads_the_diameter_and_not_the_labels_own_styling():
    """The step "every row states the well's MEASURED diameter" was `"mm" in t or "px" in t`, and the
    swatch every label opens with carries ``font-size:15px`` — so the substring came from the STYLING and
    the step could not fail, not even on the rectangle branch, which states no diameter at all. What it
    has to look for is the thing ``diameter_text`` emits: a number, a space, and the unit."""
    from raman.targeting.targeting_slide_regions import SlideRegionsMixin, diameter_text

    panel = inspect.getsource(SlideRegionsMixin._renumber_region_rows)
    swatch_src = next(ln for ln in panel.splitlines() if "swatch = " in ln)
    assert "px" in swatch_src, f"the control for this guard is gone; re-read the label: {swatch_src}"
    swatch = '<span style="color:rgb(230,159,0); font-size:15px;">&#9632;</span> '
    assert gui_flows.states_a_diameter(swatch + f"Well 1  {diameter_text(3299.0)}  wall measured")
    assert gui_flows.states_a_diameter(swatch + f"Well 2  {diameter_text(3299.0, 0.93)}  CHECK THIS FIT")
    assert not gui_flows.states_a_diameter(swatch + "Coverslip 1"), \
        "the rectangle branch states no diameter, and this guard must go red on it"
    assert not gui_flows.states_a_diameter(swatch + "Well 1  wall measured")
    assert "all(states_a_diameter(t) for t in labels)" in inspect.getsource(gui_flows.flow_slide_wells), \
        "the flow's step must read the labels through this, not through a substring of its own"


def test_the_find_wells_copy_claim_is_conditional_on_the_frame_it_compares_against():
    """The closing claim — "a second copy of the frame would NOT hide here" — holds only when the frame
    costs more than the blind spot, which is true of the real slide and false of the synthetic stand-in,
    whose whole load costs a few MB against a blind spot of hundreds. Printed unconditionally it said a
    second copy had been ruled out on precisely the run that could not rule one out. The tripwire itself
    is unchanged on a small frame; what has to go is the claim, in the step's name as well as its detail."""
    slack = gui_flows.FIND_WELLS_PEAK_SLACK_MB
    # A real slide's shape: the load costs thousands of MB, far above the headroom it leaves behind.
    strong, ok, detail = gui_flows.find_wells_copy_verdict(700.0, 5700.0, 5700.0 + 2 * slack,
                                                           5700.0 + 2 * slack, 5710.0)
    assert ok and "without allocating another copy of the slide" in strong
    assert "would not" in detail, f"the earned claim must still be made: {detail}"

    # The stand-in slide's shape: a 3 MB frame under a blind spot of (30 MB headroom + the tolerance).
    weak, ok2, detail2 = gui_flows.find_wells_copy_verdict(300.0, 303.0, 333.0, 333.0, 303.0)
    assert ok2, "the peak did not move, so the tripwire this step still is must stay green"
    assert "without allocating another copy of the slide" not in weak, \
        f"the step's name must stop claiming what this run cannot show: {weak}"
    assert "would not" not in detail2, f"the strong claim must be gone, not merely softened: {detail2}"
    assert "cannot rule" in detail2 and "--slide" in detail2, \
        f"and the detail must say so, and what to run for the claim: {detail2}"


def test_the_find_wells_copy_guard_states_the_blind_spot_it_actually_has():
    """The tolerance is part of the blind spot: the step fails only above (peak headroom + tolerance), so
    a detail printing the headroom alone understates what can hide under it. The 1,500 MB slack came from
    the RSS-era version of this step, where the measurement itself was noisy run to run; a peak delta is
    not, and the honest cost of a detection pass is the overview plus its cue maps."""
    slack = gui_flows.FIND_WELLS_PEAK_SLACK_MB
    assert 0.0 < slack <= 512.0
    assert "blind_mb = before_pk - before_mb + FIND_WELLS_PEAK_SLACK_MB" in \
        inspect.getsource(gui_flows.find_wells_copy_verdict), \
        "the blind spot is the load's headroom PLUS the tolerance"
    # 2,000 MB of headroom left by the load: what can hide is that plus the tolerance, and the printed
    # sentence is what gets quoted, so the step has to print the sum and not the headroom alone.
    _name, _ok, detail = gui_flows.find_wells_copy_verdict(700.0, 5700.0, 7700.0, 7700.0, 5710.0)
    assert f"under {2000.0 + slack:.0f} MB would hide" in detail, detail
    assert f"+{slack:.0f}" in detail, f"the tolerance must be printed as the named, documented one: {detail}"


def test_a_freed_second_copy_is_invisible_to_a_sampled_rss_and_visible_in_the_peak():
    """Why the Find Wells memory step is read off the PEAK working set: a second copy of the frame that
    is freed before the pass returns leaves a before/after ``rss_mb()`` where it started, so that
    difference cannot rule out the very allocation the step exists to rule out. One GB is committed and
    released here; the peak has to have seen it and the sampled figure must not.

    The GB is taken in a FRESH interpreter, not in the pytest process. Both figures are per process and the
    peak only ever rises, and a full run reaches this test with the pytest process holding about 6 GB
    resident AT its own high-water mark (measured on the dev machine on 2026-11-09, after the 2,139 tests CI
    runs first: 6,152 MB resident, peak 6,152 MB, 7.9 GB committed). Whether that working set can grow by
    another GB at once is then a fact about the machine's free memory, not about these helpers, and
    windows-latest went red here in CI run 42695738948. Earlier in a run the opposite holds: for the 900-odd
    tests from the cell-spectra figure's to the experiment panel's, the peak sits 0.9 to 1.9 GB above the
    resident figure, and there the first assertion would pass without the peak seeing anything. A child
    starts both figures at a few tens of MB, and the peak is read before the GB as well as after it, so what
    is asserted is that the copy MOVED the peak, the same before/after difference the flow's verdict reads.
    If even the child cannot commit the GB or keep it resident, the machine is short of memory and this test
    cannot show anything there, so it skips and says so."""
    if not gui_flows.peak_rss_mb() > 0:
        pytest.skip("the peak working set is a Windows figure (psutil peak_wset)")
    code = ("import json, numpy as np\n"
            "from raman.app import gui_flows\n"
            "peak0, before = gui_flows.peak_rss_mb(), gui_flows.rss_mb()\n"
            "big = np.full(1_000_000_000, 1, dtype=np.uint8)\n"     # np.full writes, so the pages are really committed
            "assert big[-1] == 1\n"
            "held = gui_flows.rss_mb()\n"
            "del big\n"
            "print(json.dumps([peak0, before, held, gui_flows.peak_rss_mb(), gui_flows.rss_mb()]))\n")
    src = os.path.abspath(os.path.join(os.path.dirname(gui_flows.__file__), "..", ".."))
    path = os.pathsep.join(p for p in (src, os.environ.get("PYTHONPATH")) if p)
    done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=path), timeout=60)
    if done.returncode and ("MemoryError" in done.stderr or "paging file is too small" in done.stderr):
        pytest.skip("this machine could not commit another GB: " + done.stderr.strip().splitlines()[-1])
    assert done.returncode == 0, done.stderr[-2000:]
    peak0, before, held, peak, after = json.loads(done.stdout.splitlines()[-1])
    seen = (f"resident {before:.0f} -> {held:.0f} (holding) -> {after:.0f} MB, "
            f"peak {peak0:.0f} -> {peak:.0f} MB")
    if held - before < 900.0:
        pytest.skip(f"this machine did not keep the GB resident even in a fresh process ({seen})")
    assert peak - peak0 >= 900.0, seen      # a high-water mark: the copy moved it, and it cannot unsee it
    assert after - before < 500.0, seen     # ...while the sampled figure barely moved


def test_the_find_wells_copy_guard_is_measured_on_the_peak_not_the_resident_figure():
    flow = inspect.getsource(gui_flows.flow_slide_wells)
    assert "peak_rss_mb()" in flow
    assert "step(*find_wells_copy_verdict(base_mb, before_mb, before_pk, after_pk, after_mb))" in flow, \
        "the flow must report the helper's verdict verbatim, name and detail together"
    assert "after_pk - before_pk" in inspect.getsource(gui_flows.find_wells_copy_verdict)
    # The peak is the only figure that moves between these two calls, and it has to flip the verdict.
    slack = gui_flows.FIND_WELLS_PEAK_SLACK_MB
    assert gui_flows.find_wells_copy_verdict(700.0, 5700.0, 7700.0, 7700.0, 5710.0)[1] is True
    assert gui_flows.find_wells_copy_verdict(700.0, 5700.0, 7700.0, 7700.0 + 4 * slack, 5710.0)[1] is False


def test_the_remove_debris_tripwire_would_see_spec_3_3s_group_box(_app):
    """Spec 3.3 draws Remove Debris as a GROUP headed with that label and an Enabled checkbox inside it,
    and this app builds groups as ``QGroupBox``, which is not a ``QAbstractButton``. A button-only
    tripwire therefore stays green through exactly the panel it is watching for, and the flow would go on
    calling the handler directly while reporting that no control exists."""
    root = QWidget()
    grp = QGroupBox("Remove Debris", root)
    QCheckBox("Enabled", grp)
    assert gui_flows.find_widgets(root, QAbstractButton, "Remove Debris") == []
    assert gui_flows.find_widgets(root, QWidget, "Remove Debris") == [grp]
    line = next(ln for ln in inspect.getsource(gui_flows.flow_slide_wells).splitlines()
                if "find_widgets" in ln and "Remove Debris" in ln)
    assert "QWidget" in line, f"the tripwire must match a group box too: {line.strip()}"


def test_the_synthetic_well_slide_sits_in_the_real_slides_texture_regime_and_detects(tmp_path):
    """The stand-in scene is a WIRING check, but it must not be an easier scene than the slide the flow
    is for. The floor-to-PDMS local-SD ratio is what cue B's threshold is calibrated against, and a
    radius bias that was invisible at the synthetic scenes' old ratio landed squarely in the regime the
    real slide runs in (the 2026-09-20 notebook entry on the cue-B calibration has both figures)."""
    from raman.imaging import well_detection as wd
    r = 60
    path = gui_flows.make_well_slide(tmp_path / "wells.tif", rows=2, cols=3, r=r)
    ov = wd.read_overview(str(path))
    assert ov.stride == 1, "at this size the detector sees the image itself"
    sd = wd._local_sd(ov.image.astype(np.float32), wd.TEXTURE_WINDOW_PX)
    pitch = int(round(2.6 * r))
    yy, xx = np.mgrid[0:ov.image.shape[0], 0:ov.image.shape[1]]
    near = np.full(ov.image.shape, np.inf)
    for i in range(2):
        for j in range(3):
            near = np.minimum(near, np.hypot(xx - (j + 0.5) * pitch, yy - (i + 0.5) * pitch))
    edge = np.zeros(ov.image.shape, bool)               # the SD window is undefined against the border
    edge[wd.TEXTURE_WINDOW_PX:-wd.TEXTURE_WINDOW_PX, wd.TEXTURE_WINDOW_PX:-wd.TEXTURE_WINDOW_PX] = True
    floor = float(np.median(sd[edge & (near < 0.6 * r)]))
    pdms = float(np.median(sd[edge & (near > 1.2 * r) & (near < 1.5 * r)]))
    assert 5.0 < pdms / floor < 11.0, f"floor {floor:.0f} vs PDMS {pdms:.0f} is {pdms / floor:.1f}x"
    wells = wd.find_wells(ov.image, stride=ov.stride, expected=6)
    assert len(wells) == 6
    assert all(abs(w.r - r) < 0.05 * r for w in wells), [round(w.r, 1) for w in wells]
    # ``radius_fixed`` is deliberately NOT asserted here. Under the generalising detector (2026-09-21) it
    # reports whether this circle's own wall could be READ at the slide's radius, and on a 120 px-diameter
    # stand-in well that reading is marginal — it says nothing about the wiring this flow checks. What the
    # flag means on a real slide is pinned where there is a real wall to read, in
    # ``imaging/test_well_detection.py::test_detects_all_eighteen_wells_of_the_real_slide``.


def test_same_values_is_nan_aware_and_strict_about_keys_and_missing_readouts():
    nan = float("nan")
    assert gui_flows._same_values({1: 2.5, 2: nan}, {1: 2.5, 2: nan})
    assert not gui_flows._same_values({1: 2.5}, {1: 2.5000001})
    assert not gui_flows._same_values({1: 2.5, 2: nan}, {1: 2.5})
    assert not gui_flows._same_values({1: None}, {1: 0.0})
    assert not gui_flows._same_values({1: nan}, {1: None})
    assert gui_flows._same_values({1: None}, {1: None})


def test_same_snapshot_reports_the_first_difference_by_color_and_field():
    a = {"1": {"raw": {1: float("nan")}, "active": {1: 3.0}, "gate": {"thresholds": [1.0], "groups": []},
               "rects": ((7.0, -5.0, 1981.0, 1485.0), None)}}
    b = copy.deepcopy(a)
    assert gui_flows._flc_same_snapshot(a, b) == (True, "")
    b["1"]["rects"] = ((0.0, 0.0, 1981.0, 1485.0), None)
    ok, detail = gui_flows._flc_same_snapshot(a, b)
    assert not ok and detail.startswith("color 1 rects")
    assert gui_flows._flc_same_snapshot(a, {})[0] is False


def test_no_flow_searches_the_panel_for_the_unparented_layer_switches():
    """The Display layer buttons (objectName ``tgl_bf`` / ``tgl_fl_<color>``) are kept as the backing
    switch behind the Show checkboxes but are never added to a layout (2026-09-22), so ``named(root, ...)``
    — a findChildren under the panel — finds none of them and the flow dies mid-run. A flow reads them
    through ``ctx.tw._tgl_bf`` / ``ctx.tw._tgl_fl_channels[cid]`` instead."""
    import re
    src = inspect.getsource(gui_flows)
    assert "_tgl_fl_channels" in src, "control: the flows do read the backing switch"
    hits = re.findall(r"named\([^()]*[\"']tgl_", src)
    assert not hits, hits


def test_the_file_new_experiment_flow_drives_the_spec():
    """``--flow file_new_experiment`` drives File ▸ New Experiment in the real app (Herb, 2026-10-20; spec
    §3.2): never-named work saved as an experiment and then a blank one named, a modified well saved and
    closed, nothing unsaved asking only the name, and a Cancel at the name closing nothing. Its key is not
    "new_experiment", which is the older Save As sequence below."""
    assert gui_flows.FLOWS["file_new_experiment"] is gui_flows.flow_file_new_experiment
    params = inspect.signature(gui_flows.flow_file_new_experiment).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    src = inspect.getsource(gui_flows.flow_file_new_experiment)
    for step_text in ("File ▸ New Experiment saved the image on screen as A, then named and showed B",
                      "File ▸ New Experiment saved the well, then named and showed C",
                      "With nothing unsaved, only the name is asked",
                      "Cancel at the name keeps D open"):
        assert step_text in src, f"the flow no longer checks: {step_text}"


def test_the_new_experiment_flow_drives_the_sequence_the_operator_reported():
    """``--flow new_experiment`` is Herb's own 2026-09-28 sequence, end to end.

    Registered by name so it is a real choice, and pinned here because the sequence it protects —
    work, then "save a new experiment", then click another well — is the one that lost a segmentation
    and three blanks. It takes the shared keyword set like every other flow, so ``main`` can pass it
    the options it passes everyone.
    """
    assert gui_flows.FLOWS["new_experiment"] is gui_flows.flow_new_experiment
    params = inspect.signature(gui_flows.flow_new_experiment).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    src = inspect.getsource(gui_flows.flow_new_experiment)
    for step_text in ("the bright field loads", "Save As writes the WORK into the folder",
                      "opening another well asks NOTHING about unsaved changes",
                      "a SECOND Save As copies the experiment to the new folder"):
        assert step_text in src, f"the flow no longer checks: {step_text}"

def test_the_undriven_modal_guard_turns_a_hang_into_a_failed_step():
    """VERIFY THE DIAGNOSTIC ITSELF: crash the recorder on purpose, once.

    A hang READS AS PROGRESS — that is why two slide flows sat silently for minutes when the
    image-layout question was added to the bright-field load, with no failure and no output. The guard
    only earns trust if it is seen catching a modal, so this opens one with nobody driving it and asserts
    a failed step was recorded and the call returned instead of entering a nested event loop.

    It also pins the precedence the guard depends on: ``ModalDriver`` patches the dialog SUBCLASS, so a
    dialog that IS driven must never reach the guard."""
    from qtpy.QtWidgets import QApplication, QDialog
    _ = QApplication.instance() or QApplication([])
    before = len(gui_flows._STEPS)
    with gui_flows.UndrivenModalGuard() as guard:
        rc = QDialog().exec()
    added = gui_flows._STEPS[before:]
    assert guard.seen and rc == QDialog.DialogCode.Rejected
    assert added and all(s["ok"] is False for s in added), added
    assert "nobody driving it" in added[0]["name"]

    class _Driven(QDialog):
        pass

    with gui_flows.UndrivenModalGuard() as guard2:
        with gui_flows.ModalDriver(_Driven, lambda _dlg: None) as drv:
            _Driven().exec()
    assert len(drv.instances) == 1 and guard2.seen == [], (
        "a driven dialog must be answered by its driver and never reach the guard")
    del gui_flows._STEPS[before:]                      # this module's own steps are not a flow's report


def test_the_harness_will_not_press_a_control_the_app_hides(_app):
    """A flow "clicks the app like a user", so it may not click what a user cannot see.

    ``QAbstractButton.click()`` works on a HIDDEN button. The "This Image Is" row has been built and not
    shown since 2026-10-16, and until this guard the harness went on pressing it — so four flows that
    should have moved to Find Well Outline kept passing on a control no operator could reach. The check
    stops at the window: flows run headless, and the top-level window's shown state is the harness's,
    not the app's (measured: two flows read hidden only at the _QtMainWindow)."""
    from raman.session import image_layout as _il
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    tw = _real_window()
    assert not gui_flows._hidden_from_the_operator(tw._slide_wells_find_btn), \
        "control: Find Well Outline, which IS on screen, reads hidden"
    assert gui_flows._hidden_from_the_operator(tw._image_layout_buttons[_il.ONE_WELL])
    with pytest.raises(AssertionError, match="NOT ON SCREEN"):
        gui_flows.press_image_layout(tw, _il.ONE_WELL)


# ---- the app's own Open window, answered the way a flow answers it (2026-10-19) ------------------------------

def test_answer_the_picker_selects_and_reports(_app, tmp_path):
    """FileDialogAnswer answers Qt's static pickers; the Open window is the app's own dialog, so a flow
    drives it with ModalDriver and answer_the_picker, which selects the item an operator would."""
    from raman.app import dialogs, open_picker
    exp = tmp_path / "X.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "experiment.json").write_text("{}")
    with gui_flows.ModalDriver(open_picker.dialog_class(), gui_flows.answer_the_picker(str(exp))) as drv:
        got = dialogs.get_experiment_or_session(None, start_dir=str(tmp_path), sessions_dir=str(tmp_path))
    assert drv.error is None, drv.error
    assert os.path.normcase(got) == os.path.normcase(os.path.abspath(str(exp)))


def test_answer_the_picker_fails_on_what_the_window_would_not_open(_app, tmp_path):
    from raman.app import dialogs, open_picker
    tif = tmp_path / "a.tif"
    tif.write_bytes(b"II*" + bytes(1))
    with gui_flows.ModalDriver(open_picker.dialog_class(), gui_flows.answer_the_picker(str(tif))) as drv:
        got = dialogs.get_experiment_or_session(None, start_dir=str(tmp_path), sessions_dir=str(tmp_path))
    assert drv.error and "would not open" in drv.error, drv.error
    assert got == ""


def test_the_plate_layout_flow_drives_each_experiments_own_grid():
    """``--flow plate_layout`` drives the well grid in the real app (Herb, 2026-10-21/22): a new experiment
    on 6 x 3, a saved well in row E, Layout … Change to 8 x 12 through the real dialog, a saved A10, a shrink
    refused by name, and the grid read back from disk."""
    assert gui_flows.FLOWS["plate_layout"] is gui_flows.flow_plate_layout
    params = inspect.signature(gui_flows.flow_plate_layout).parameters
    assert any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    src = inspect.getsource(gui_flows.flow_plate_layout)
    for step_text in ("a new experiment opens on 6 x 3",
                      'Save files the image under {well}', '_file_a_well("E1")', '_file_a_well("A10")',
                      "Layout … Change to 8 x 12 redraws the plate",
                      "a change back to 6 x 3 is refused, naming A10",
                      "the experiment read back from disk is 8 x 12"):
        assert step_text in src, f"the flow no longer checks: {step_text}"


# ---- the operator helpers: could an operator really reach this, and did it raise? (2026-11-03) ---------------

def _hidden_window(root, size=(320, 240)):
    """Show ``root`` the one way a harness may: flagged, so it never reaches the real screen."""
    root.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    root.resize(*size)
    root.show()
    QApplication.processEvents()
    return root


def _form_with_go():
    """A hidden window holding one "Go" button, and the list of presses its slot saw."""
    root = QWidget()
    btn = QPushButton("Go", root)
    btn.setGeometry(20, 20, 100, 30)
    pressed = []
    btn.clicked.connect(lambda: pressed.append("Go"))
    _hidden_window(root)
    return root, btn, pressed


@pytest.fixture
def form_with_covered_button(_app):
    root = QWidget()
    QPushButton("Go", root).setGeometry(20, 20, 100, 30)
    sticker = QFrame(root)                       # made after the button, so it sits on top of it
    sticker.setObjectName("sticker")
    sticker.setGeometry(0, 0, 200, 100)
    yield _hidden_window(root)
    root.close()


@pytest.fixture
def form_with_hidden_group(_app):
    root = QWidget()
    grp = QGroupBox("Advanced")
    QVBoxLayout(grp).addWidget(QPushButton("Go"))
    QVBoxLayout(root).addWidget(grp)
    _hidden_window(root)
    grp.hide()
    yield root
    root.close()


@pytest.fixture
def form_below_the_fold(_app):
    root = QWidget()
    scroll = QScrollArea(root)
    scroll.setGeometry(0, 0, 200, 120)
    content = QWidget()
    content.setFixedSize(180, 900)
    btn = QPushButton("Go", content)
    btn.setGeometry(10, 850, 100, 30)
    scroll.setWidget(content)
    form = SimpleNamespace(root=root, button=btn, pressed=0)

    def _count():
        form.pressed += 1

    btn.clicked.connect(_count)
    _hidden_window(root)
    yield form
    root.close()


@pytest.fixture
def form_with_raising_button(_app):
    root = QWidget()
    btn = QPushButton("Go", root)
    btn.setGeometry(20, 20, 100, 30)

    def _boom():
        raise TypeError("a slot that raises")

    btn.clicked.connect(_boom)
    yield _hidden_window(root)
    root.close()


class _DropTarget(QWidget):
    """Takes a drag only when it carries file paths, and keeps what a Drop delivered."""

    def __init__(self, accept=True):
        super().__init__()
        self.setAcceptDrops(accept)
        self.dropped = []

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.dropped.extend(u.toLocalFile() for u in event.mimeData().urls())
        event.acceptProposedAction()


@pytest.fixture
def drop_target(_app):
    target = _hidden_window(_DropTarget())
    yield target
    target.close()


@pytest.fixture
def own_steps(monkeypatch):
    """This test's own step list: a NOT RUN step left behind would turn the next ``main()``'s exit code to 2."""
    monkeypatch.setattr(gui_flows, "_STEPS", [])


def test_press_refuses_a_covered_button(form_with_covered_button):
    with pytest.raises(gui_flows.NotPressable, match="covered"):
        gui_flows.press(form_with_covered_button, "Go")


def test_press_refuses_a_hidden_ancestor(form_with_hidden_group):
    with pytest.raises(gui_flows.NotPressable, match="hidden"):
        gui_flows.press(form_with_hidden_group, "Go")


def test_press_scrolls_then_reaches_the_slot(form_below_the_fold):
    assert form_below_the_fold.button.visibleRegion().isEmpty(), "control: the button starts out of view"
    gui_flows.press(form_below_the_fold.root, "Go")
    assert form_below_the_fold.pressed == 1
    assert not form_below_the_fold.button.visibleRegion().isEmpty()


def test_slot_error_guard_sees_a_raising_slot(form_with_raising_button):
    with gui_flows.SlotErrorGuard() as guard:
        gui_flows.press(form_with_raising_button, "Go")
    assert "TypeError" in guard.errors[0]


def test_drop_needs_drag_enter_first(drop_target):
    gui_flows.drop_files(drop_target, ["a b & c.tif"])
    assert drop_target.dropped == ["a b & c.tif"]


def test_not_run_gives_exit_two(capsys, own_steps):
    gui_flows.step_not_run("real file", "E: is not connected")
    assert gui_flows.report() == 2
    out = capsys.readouterr().out
    assert "NOT RUN" in out and "E: is not connected" in out


def test_press_returns_the_one_exact_match_and_refuses_anything_else(_app):
    root, btn, pressed = _form_with_go()
    with pytest.raises(gui_flows.NotPressable, match="found 0"):
        gui_flows.press(root, "G")                                          # exact, not substring
    assert gui_flows.press(root, "Go") is btn and pressed == ["Go"]
    QPushButton("Go", root)
    with pytest.raises(gui_flows.NotPressable, match="found 2"):
        gui_flows.press(root, "Go")
    root.close()


def test_press_reads_a_label_as_the_operator_reads_it(_app):
    """Qt draws no ``&`` mark: "&Go" reads "Go", and a stain name "Live && Dead" reads "Live & Dead"."""
    root = QWidget()
    QPushButton("&Go", root).setGeometry(0, 0, 100, 30)
    dead = QPushButton("Live && Dead", root)
    dead.setGeometry(0, 40, 100, 30)
    _hidden_window(root)
    assert gui_flows.press(root, "Go").text() == "&Go"
    assert gui_flows.press(root, "Live & Dead") is dead
    root.close()


def test_press_refuses_a_disabled_button_and_says_why(_app):
    root, btn, pressed = _form_with_go()
    btn.setToolTip("Add a file first")
    btn.setEnabled(False)
    with pytest.raises(gui_flows.NotPressable, match="disabled.*Add a file first"):
        gui_flows.press(root, "Go")
    assert pressed == []
    root.close()


def test_press_names_the_hidden_ancestor(form_with_hidden_group):
    with pytest.raises(gui_flows.NotPressable, match="Advanced"):
        gui_flows.press(form_with_hidden_group, "Go")


def test_press_names_what_covers_the_button(form_with_covered_button):
    with pytest.raises(gui_flows.NotPressable, match="sticker"):
        gui_flows.press(form_with_covered_button, "Go")


def test_an_opaque_cover_still_reads_as_covered_not_out_of_view(_app):
    """An opaque cover empties the button's ``visibleRegion`` just as scrolling away does (measured), so that
    region alone cannot say which it is, and the operator needs the name of what is on top."""
    root = QWidget()
    btn = QPushButton("Go", root)
    btn.setGeometry(20, 20, 100, 30)
    sticker = QFrame(root)
    sticker.setObjectName("sticker")
    sticker.setAutoFillBackground(True)
    sticker.setGeometry(0, 0, 200, 100)
    _hidden_window(root)
    assert btn.visibleRegion().isEmpty(), "control: the cover really does empty the region"
    with pytest.raises(gui_flows.NotPressable, match="covered.*sticker"):
        gui_flows.press(root, "Go")
    root.close()


def test_press_refuses_a_button_no_scrolling_can_bring_into_view(_app):
    root = QWidget()
    holder = QWidget(root)
    holder.setGeometry(0, 0, 100, 50)
    QPushButton("Go", holder).setGeometry(10, 300, 80, 30)              # outside its parent, no scroll area
    _hidden_window(root)
    with pytest.raises(gui_flows.NotPressable, match="out of view"):
        gui_flows.press(root, "Go")
    root.close()


def test_press_refuses_a_window_that_is_not_shown(_app):
    """A window never shown has no real layout, so the hit test would be reading made-up positions. ``press``
    never shows it itself: that is how a window would reach the operator's screen."""
    root = QWidget()
    QPushButton("Go", root).setGeometry(20, 20, 100, 30)
    with pytest.raises(gui_flows.NotPressable, match="not shown"):
        gui_flows.press(root, "Go")
    assert not root.isVisible()


def test_press_is_a_real_mouse_press_and_release_not_click(_app):
    class _Button(QPushButton):
        def __init__(self, *args):
            super().__init__(*args)
            self.seen = []

        def click(self):
            raise AssertionError("press must not call click(): that skips everything a hand goes through")

        def mousePressEvent(self, event):
            self.seen.append(("press", event.position().toPoint(), event.button(), event.buttons()))
            super().mousePressEvent(event)

        def mouseReleaseEvent(self, event):
            self.seen.append(("release", event.position().toPoint(), event.button(), event.buttons()))
            super().mouseReleaseEvent(event)

    root = QWidget()
    btn = _Button("Go", root)
    btn.setGeometry(20, 20, 100, 30)
    fired = []
    btn.clicked.connect(lambda: fired.append("clicked"))
    _hidden_window(root)
    gui_flows.press(root, "Go")
    centre = btn.rect().center()
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    assert btn.seen == [("press", centre, left, left), ("release", centre, left, none)]
    assert fired == ["clicked"]
    root.close()


def test_press_lands_through_a_child_the_way_a_real_click_does(_app):
    """A label inside a button is what the mouse hits, and Qt passes the press it ignores up to the button."""
    root, btn, pressed = _form_with_go()
    inner = QLabel("Go", btn)
    inner.setGeometry(btn.rect())
    inner.show()
    QApplication.processEvents()
    gui_flows.press(root, "Go")
    assert pressed == ["Go"]
    root.close()


def test_press_lets_a_child_keep_the_click_it_would_really_get(_app):
    """A child that takes the press keeps it, so a button built that way shows up as a button that did nothing.
    Sending the events straight to the button would have hidden that."""
    root, btn, pressed = _form_with_go()
    inner = QPushButton("Inner", btn)
    inner.setGeometry(btn.rect())
    inner.show()
    took = []
    inner.clicked.connect(lambda: took.append("Inner"))
    QApplication.processEvents()
    gui_flows.press(root, "Go")
    assert pressed == [] and took == ["Inner"]
    root.close()


@pytest.mark.parametrize("cls", [QCheckBox, QRadioButton])
def test_press_aims_at_the_part_of_a_check_box_that_takes_a_click(_app, cls):
    """A layout stretches a check box far past its words, and on some styles only the box and the words take a
    click: measured on offscreen, the centre of a 578 px box missed, and the press did nothing and said nothing."""
    root = QWidget()
    box = cls("Screen")
    QVBoxLayout(root).addWidget(box)
    _hidden_window(root, size=(600, 80))
    assert gui_flows.press(root, "Screen", cls=cls) is box
    assert box.isChecked()
    root.close()


def test_press_scrolls_nested_areas_and_sideways(_app):
    root = QWidget()
    outer = QScrollArea(root)
    outer.setGeometry(0, 0, 200, 120)
    outer_content = QWidget()
    outer_content.setFixedSize(180, 900)
    inner = QScrollArea(outer_content)
    inner.setGeometry(0, 700, 150, 100)
    inner_content = QWidget()
    inner_content.setFixedSize(800, 600)
    btn = QPushButton("Go", inner_content)
    btn.setGeometry(700, 550, 80, 30)
    inner.setWidget(inner_content)
    outer.setWidget(outer_content)
    pressed = []
    btn.clicked.connect(lambda: pressed.append("Go"))
    _hidden_window(root)
    gui_flows.press(root, "Go")
    assert pressed == ["Go"]
    root.close()


def test_press_reaches_a_wide_field_where_ensure_widget_visible_would_not(_app):
    """``ensureWidgetVisible`` on a ``QLineEdit`` brings only its cursor rectangle into view (measured: 12 false
    alarms in the placement probe), which leaves the middle of a wide field off to the side."""
    root = QWidget()
    scroll = QScrollArea(root)
    scroll.setGeometry(0, 0, 200, 120)
    content = QWidget()
    content.setFixedSize(1400, 100)
    field = QLineEdit("Name", content)
    field.setGeometry(100, 10, 1200, 30)
    field.setCursorPosition(0)
    scroll.setWidget(content)
    _hidden_window(root)
    scroll.ensureWidgetVisible(field)
    centre = field.mapTo(scroll.viewport(), field.rect().center())
    assert not scroll.viewport().rect().contains(centre), "control: the trap this guards against is real"
    assert gui_flows.press(root, "Name", cls=QLineEdit) is field
    root.close()


class _Pointer(QWidget):
    """Keeps every mouse event it gets: its kind, position, button and held buttons."""

    def __init__(self):
        super().__init__()
        self.seen = []

    def _keep(self, kind, event):
        self.seen.append((kind, event.position().toPoint().toTuple(), event.button(), event.buttons()))

    def mousePressEvent(self, event):
        self._keep("press", event)

    def mouseMoveEvent(self, event):
        self._keep("move", event)

    def mouseReleaseEvent(self, event):
        self._keep("release", event)


def test_drag_on_presses_moves_with_the_button_held_and_releases(_app):
    pad = _hidden_window(_Pointer())
    cursor = QCursor.pos()
    gui_flows.drag_on(pad, [(10, 10), (20, 15), (30, 40)])
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    assert pad.seen == [("press", (10, 10), left, left), ("move", (20, 15), none, left),
                        ("move", (30, 40), none, left), ("release", (30, 40), left, none)]
    assert QCursor.pos() == cursor, "the operator's real cursor never moves"
    pad.close()


def test_drag_on_carries_the_button_it_is_given(_app):
    pad = _hidden_window(_Pointer())
    right, none = Qt.MouseButton.RightButton, Qt.MouseButton.NoButton
    gui_flows.drag_on(pad, [(5, 5), (6, 6)], button=right)
    assert pad.seen == [("press", (5, 5), right, right), ("move", (6, 6), none, right),
                        ("release", (6, 6), right, none)]
    pad.close()


def test_drag_on_refuses_what_an_operator_could_not_touch(_app):
    root = QWidget()
    pad = _Pointer()
    pad.setParent(root)
    _hidden_window(root)
    pad.show()
    with pytest.raises(ValueError, match="at least one point"):
        gui_flows.drag_on(pad, [])
    pad.setEnabled(False)
    with pytest.raises(gui_flows.NotPressable, match="disabled"):
        gui_flows.drag_on(pad, [(1, 1)])
    pad.setEnabled(True)
    pad.hide()
    with pytest.raises(gui_flows.NotPressable, match="hidden"):
        gui_flows.drag_on(pad, [(1, 1)])
    assert pad.seen == []
    root.close()


def test_a_drop_with_no_drag_enter_never_arrives(drop_target):
    """Why ``drop_files`` sends both, and the control for ``test_drop_needs_drag_enter_first``: Qt hands a Drop
    to whichever widget took the DragEnter, so a Drop alone reaches nothing."""
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("a.tif")])
    QApplication.sendEvent(drop_target, QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime,
                                                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert drop_target.dropped == []


def test_drop_carries_many_paths_with_spaces_ampersands_and_non_ascii(drop_target):
    """Absolute paths as this platform's file manager sends them. A drive letter is Windows-only:
    ``QUrl.fromLocalFile`` turns ``C:/x`` into the URL path ``/C:/x`` everywhere, and only Qt's Windows
    build strips that ``/`` again in ``toLocalFile``, so on Linux the same drop read back as ``/C:/x``
    and both ubuntu jobs of CI run 42695738948 failed here."""
    root = "C:/a b & c" if sys.platform == "win32" else "/a b & c"
    paths = [f"{root}/P5 B1 DIC.tif", f"{root}/Hoechst µ 40×.tif"]
    gui_flows.drop_files(drop_target, paths)
    assert drop_target.dropped == paths


def test_drop_reaches_the_ancestor_that_takes_the_drag(_app):
    parent = _DropTarget()
    child = QWidget(parent)
    child.setGeometry(0, 0, 50, 50)
    _hidden_window(parent)
    gui_flows.drop_files(child, ["a.tif"])
    assert parent.dropped == ["a.tif"]
    parent.close()


def test_drop_refuses_a_widget_that_will_not_take_the_drag(_app):
    target = _hidden_window(_DropTarget(accept=False))
    with pytest.raises(gui_flows.NotPressable, match="refused the drag"):
        gui_flows.drop_files(target, ["a.tif"])
    assert target.dropped == []
    target.close()


def test_drop_refuses_a_hidden_target(_app):
    root = QWidget()
    target = _DropTarget()
    target.setParent(root)
    _hidden_window(root)
    target.hide()
    with pytest.raises(gui_flows.NotPressable, match="hidden"):
        gui_flows.drop_files(target, ["a.tif"])
    root.close()


def test_open_many_answers_the_apps_multi_file_picker_and_restores_qt(_app):
    from raman.app import dialogs
    orig = QFileDialog.__dict__["getOpenFileNames"]
    owner = QWidget()
    with gui_flows.FileDialogAnswer().open_many(["C:/a b/x.tif", "C:/a b/y & z.tif"]).open_many(["w.tif"]) as ans:
        assert dialogs.get_open_files(owner, "Add Files") == ["C:/a b/x.tif", "C:/a b/y & z.tif"]
        assert dialogs.get_open_files(owner, "Add Files") == ["w.tif"]
        assert dialogs.get_open_files(owner, "One too many") == []            # nothing queued: cancelled
        assert QFileDialog.getOpenFileNames(owner, "Direct") == ([], "")      # the shape Qt gives a cancel
    assert [(k, c) for k, c, _p in ans.calls] == [("open_many", "Add Files"), ("open_many", "Add Files"),
                                                  ("open_many", "One too many"), ("open_many", "Direct")]
    assert ans.unexpected == ["open_many: 'One too many'", "open_many: 'Direct'"]
    assert ans.bad_parents == []
    assert QFileDialog.__dict__["getOpenFileNames"] is orig


def test_slot_error_guard_sees_a_thread_and_a_clean_press_and_restores_both_hooks(_app):
    root, _btn, _pressed = _form_with_go()
    sys_hook, thread_hook = sys.excepthook, threading.excepthook
    with gui_flows.SlotErrorGuard() as guard:
        gui_flows.press(root, "Go")
        assert guard.errors == []

        def _boom():
            raise ValueError("a worker that raises")

        worker = threading.Thread(target=_boom)
        worker.start()
        worker.join()
    assert len(guard.errors) == 1 and "ValueError: a worker that raises" in guard.errors[0]
    assert sys.excepthook is sys_hook and threading.excepthook is thread_hook
    root.close()


def test_log_guard_keeps_the_raman_logger_records_only_while_on():
    logger = logging.getLogger("raman.zoom_figure_test")
    with gui_flows.LogGuard() as guard:
        logger.warning("the file is unavailable")
        logging.getLogger("someone_else").warning("not ours")
    logger.warning("after it came off")
    assert [r.getMessage() for r in guard.records] == ["the file is unavailable"]


def test_clipboard_guard_records_and_writes_nothing(_app):
    orig = QClipboard.__dict__["setText"]
    clip = QApplication.clipboard()
    before = clip.text()
    with gui_flows.ClipboardGuard() as guard:
        clip.setText("Scale bar 50 um")
        assert clip.text() == before
        clip.setMimeData(QMimeData())
        clip.clear()
    assert guard.texts == ["Scale bar 50 um"]
    assert [what for what, _value in guard.writes] == ["setText", "setMimeData", "clear"]
    assert clip.text() == before
    assert QClipboard.__dict__["setText"] is orig


def test_a_failed_step_outranks_a_step_not_run(capsys, own_steps):
    gui_flows.step_not_run("real file", "E: is not connected")
    gui_flows.step("a real step", False, "it broke")
    assert gui_flows.report() == 1
    out = capsys.readouterr().out
    assert "0/2 steps passed, 1 NOT RUN" in out
    assert "FAILED: a real step" in out and "NOT RUN: real file" in out


def test_a_step_not_run_never_counts_as_a_pass(capsys, own_steps):
    gui_flows.step("a real step", True)
    gui_flows.step_not_run("real file", "E: is not connected")
    assert gui_flows.report() == 2
    assert "1/2 steps passed, 1 NOT RUN" in capsys.readouterr().out
    assert all(s["ok"] is False for s in gui_flows._STEPS if s.get("not_run"))


def test_a_report_with_every_step_run_and_passed_exits_zero(capsys, own_steps):
    gui_flows.step("a real step", True)
    assert gui_flows.report() == 0
    assert "NOT RUN" not in capsys.readouterr().out


def test_main_exits_two_when_a_flow_could_not_run(monkeypatch, own_steps):
    monkeypatch.setitem(gui_flows.FLOWS, "fl_channels",
                        lambda objs, workdir, **kw: gui_flows.step_not_run("real file", "E: is not connected"))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    assert gui_flows.main(["--flow", "fl_channels"]) == 2


@pytest.mark.parametrize("cls, name", [(QColorDialog, "getColor"), (QInputDialog, "getText"),
                                       (QInputDialog, "getMultiLineText"), (QInputDialog, "getItem"),
                                       (QInputDialog, "getInt"), (QInputDialog, "getDouble")])
def test_a_real_color_or_input_dialog_fails_the_test_at_once(_app, cls, name):
    """Each of these opens a real modal, and with nobody to answer it the suite hangs, so conftest refuses them
    as it refuses the file dialogs."""
    # Checked BEFORE the call: without the refusal, calling Qt's own static would open the modal and hang the run.
    assert inspect.isfunction(getattr(cls, name)), f"conftest does not refuse {cls.__name__}.{name}"
    with pytest.raises(AssertionError, match=f"{cls.__name__}.{name}"):
        getattr(cls, name)()


def test_the_apps_color_and_text_prompts_reach_that_refusal(_app):
    from raman.app import dialogs
    assert inspect.isfunction(QColorDialog.getColor) and inspect.isfunction(QInputDialog.getText), \
        "conftest does not refuse these, and calling them would hang the run"
    with pytest.raises(AssertionError, match="QColorDialog.getColor"):
        dialogs.pick_color(None)
    with pytest.raises(AssertionError, match="QInputDialog.getText"):
        dialogs.text_input(None, "Title", "Label")


# ---- press looks after it has run what was queued, and a modal in front stops a hand (2026-11-03) -------------

def test_press_sees_a_disable_that_was_waiting_in_the_queue(_app):
    """``press`` runs the queue so a late layout cannot move its target, and that can change the answer too: looked
    at before, a button disabled by the queue got its events and did nothing, which is the silent no-op press exists
    to prevent."""
    root, btn, pressed = _form_with_go()
    QTimer.singleShot(0, lambda: btn.setEnabled(False))
    with pytest.raises(gui_flows.NotPressable, match="disabled"):
        gui_flows.press(root, "Go")
    assert pressed == [] and not btn.isEnabled()
    root.close()


def test_press_sees_a_hide_that_was_waiting_in_the_queue(_app):
    """Looked at before the queue ran, this read "covered: a click there lands on the bare window"."""
    root = QWidget()
    grp = QGroupBox("Advanced")
    QVBoxLayout(grp).addWidget(QPushButton("Go"))
    QVBoxLayout(root).addWidget(grp)
    _hidden_window(root)
    QTimer.singleShot(0, grp.hide)
    with pytest.raises(gui_flows.NotPressable, match="hidden"):
        gui_flows.press(root, "Go")
    root.close()


@pytest.fixture
def show_modal(_app):
    """Show a flagged modal window, and close it even when the test fails: one left up refuses every later press.
    What holds it is kept too, because a holder that goes with the test's locals deletes its dialog."""
    shown = []

    def _show(parent, modality, cls=QDialog, title="Working"):
        modal = cls(parent)
        modal.setWindowTitle(title)
        modal.setWindowModality(modality)
        modal.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        modal.resize(200, 100)
        modal.show()
        QApplication.processEvents()
        shown.append(gui_flows._with_holders(modal))
        return modal

    yield _show
    for modal, *_holders in reversed(shown):
        modal.close()


@pytest.mark.parametrize("modality, cls", [(Qt.WindowModality.ApplicationModal, QDialog),
                                           (Qt.WindowModality.WindowModal, QProgressDialog)])
def test_press_refuses_a_button_behind_a_modal(show_modal, modality, cls):
    """``dialogs.Busy`` is app-modal, so a flow could otherwise go green past an operator who is blocked."""
    root, btn, pressed = _form_with_go()
    modal = show_modal(root, modality, cls)
    assert QApplication.activeModalWidget() is modal, "control: Qt says this window is in front"
    with pytest.raises(gui_flows.NotPressable, match=f"behind {cls.__name__} 'Working'"):
        gui_flows.press(root, "Go")
    assert pressed == []
    modal.close()
    assert gui_flows.press(root, "Go") is btn and pressed == ["Go"]
    root.close()


def test_drag_and_drop_refuse_a_target_behind_a_modal(show_modal):
    pad = _hidden_window(_Pointer())
    target = _hidden_window(_DropTarget())
    show_modal(None, Qt.WindowModality.ApplicationModal)
    with pytest.raises(gui_flows.NotPressable, match="behind"):
        gui_flows.drag_on(pad, [(1, 1), (2, 2)])
    with pytest.raises(gui_flows.NotPressable, match="behind"):
        gui_flows.drop_files(target, ["a.tif"])
    assert pad.seen == [] and target.dropped == []
    pad.close()
    target.close()


def test_press_reaches_a_button_on_the_modal_itself(show_modal):
    root, _btn, pressed = _form_with_go()
    modal = show_modal(root, Qt.WindowModality.ApplicationModal)
    ok = QPushButton("OK", modal)
    ok.setGeometry(10, 10, 80, 30)
    ok.show()
    answered = []
    ok.clicked.connect(lambda: answered.append("OK"))
    QApplication.processEvents()
    assert gui_flows.press(modal, "OK") is ok and answered == ["OK"] and pressed == []
    root.close()


def test_press_reaches_a_window_the_modal_opened(show_modal):
    """Qt does not block a window opened from the modal, though ``isAncestorOf`` stops at a window and says no."""
    root, _btn, _pressed = _form_with_go()
    modal = show_modal(root, Qt.WindowModality.ApplicationModal)
    opened = QWidget(modal, Qt.WindowType.Window)
    near = QPushButton("Near", opened)
    near.setGeometry(10, 10, 80, 30)
    answered = []
    near.clicked.connect(lambda: answered.append("Near"))
    _hidden_window(opened)
    assert not modal.isAncestorOf(near), "control: the plain ancestor test would have refused this"
    assert gui_flows.press(opened, "Near") is near and answered == ["Near"]
    opened.close()
    root.close()


def test_a_window_modal_blocks_its_own_family_of_windows_and_no_other(show_modal):
    """Qt's rule for a window-modal dialog: its parents and their other children are blocked, and a window with no
    tie to it is not. An application-modal one blocks them all (``test_drag_and_drop_refuse_a_target_behind_a_modal``
    has one with no parent at all)."""
    top, _top_btn, _top_pressed = _form_with_go()
    parent = QWidget(top, Qt.WindowType.Window)
    sibling = QWidget(top, Qt.WindowType.Window)
    QPushButton("In Parent", parent).setGeometry(10, 10, 80, 30)
    QPushButton("In Sibling", sibling).setGeometry(10, 10, 80, 30)
    _hidden_window(parent)
    _hidden_window(sibling)
    other, _other_btn, other_pressed = _form_with_go()
    show_modal(parent, Qt.WindowModality.WindowModal)
    for root, label in ((top, "Go"), (parent, "In Parent"), (sibling, "In Sibling")):
        with pytest.raises(gui_flows.NotPressable, match="behind"):
            gui_flows.press(root, label)
    gui_flows.press(other, "Go")
    assert other_pressed == ["Go"]
    for window in (sibling, parent, top, other):
        window.close()


def test_a_driven_dialog_is_not_in_the_way(_app):
    """The drivers patch ``exec``, so a driven dialog is never shown and nothing is really in front of the window."""
    from raman.app import dialogs
    root, _btn, pressed = _form_with_go()

    class _Driven(QDialog):
        pass

    with gui_flows.ModalDriver(_Driven, lambda _dlg: gui_flows.press(root, "Go")) as drv:
        _Driven(root).exec()
    assert drv.error is None and pressed == ["Go"]
    with gui_flows.MessageBoxDriver() as boxes:
        dialogs.confirm(root, "Replace Green?")
        gui_flows.press(root, "Go")
    assert boxes.texts == ["Replace Green?"] and pressed == ["Go", "Go"]
    root.close()


# ---- no Qt static picker reaches the operator's screen (2026-11-03) ---------------------------------------------

_QT_PICKERS = [(QFileDialog, "getOpenFileName", (None, "Open One"), "Open One", ("", "")),
               (QFileDialog, "getSaveFileName", (None, "Save One"), "Save One", ("", "")),
               (QFileDialog, "getOpenFileNames", (None, "Add Files"), "Add Files", ([], "")),
               (QFileDialog, "getExistingDirectory", (None, "Pick Folder"), "Pick Folder", ""),
               (QColorDialog, "getColor", (QColor("white"), None, "Stain Color"), "Stain Color", QColor()),
               (QInputDialog, "getText", (None, "Name It", "Name"), "Name It", ("", False)),
               (QInputDialog, "getMultiLineText", (None, "Note It", "Note"), "Note It", ("", False)),
               (QInputDialog, "getItem", (None, "Pick One", "Well", ["A1"]), "Pick One", ("", False)),
               (QInputDialog, "getInt", (None, "Count It", "Count"), "Count It", (0, False)),
               (QInputDialog, "getDouble", (None, "Size It", "Size"), "Size It", (0.0, False)),
               (QFileDialog, "getOpenFileUrl", (None, "Open A Url"), "Open A Url", (QUrl(), "")),
               (QFileDialog, "getOpenFileUrls", (None, "Open Some Urls"), "Open Some Urls", ([], "")),
               (QFileDialog, "getSaveFileUrl", (None, "Save A Url"), "Save A Url", (QUrl(), "")),
               (QFileDialog, "getExistingDirectoryUrl", (None, "Pick A Folder Url"), "Pick A Folder Url", QUrl()),
               (QFileDialog, "saveFileContent", (b"content", "figure.png"), "figure.png", None),
               (QFontDialog, "getFont", (QFont(), None, "Figure Font"), "Figure Font", lambda: (False, QFont())),
               (QMessageBox, "warning", (None, "Warn It", "Text"), "Warn It", QMessageBox.StandardButton.Cancel),
               (QMessageBox, "information", (None, "Tell It", "Text"), "Tell It", QMessageBox.StandardButton.Cancel),
               (QMessageBox, "question", (None, "Ask It", "Text"), "Ask It", QMessageBox.StandardButton.Cancel),
               (QMessageBox, "critical", (None, "Cry It", "Text"), "Cry It", QMessageBox.StandardButton.Cancel),
               (QMessageBox, "about", (None, "About It", "Text"), "About It", None),
               (QMessageBox, "aboutQt", (None, "About Qt"), "About Qt", None)]


@pytest.mark.parametrize("cls, name, args, caption, cancelled", _QT_PICKERS,
                         ids=[f"{row[0].__name__}.{row[1]}" for row in _QT_PICKERS])
def test_a_flow_that_reaches_a_real_picker_exits_one_and_never_opens_it(_app, monkeypatch, own_steps, cls, name, args,
                                                                        caption, cancelled):
    """Exit 1 alone proves nothing here: conftest's refusal raises, and ``main`` turns that into a failed step too. So
    the static is replaced with a stand-in for Qt's own, and the flow must get a cancel and run on past it. A QFont's
    answer is built here, because one built before the application has another default to compare with."""
    opened = []
    monkeypatch.setattr(cls, name, staticmethod(lambda *a, **k: opened.append(name)))
    got = []
    monkeypatch.setitem(gui_flows.FLOWS, "fl_channels",
                        lambda objs, workdir, **kw: got.append(getattr(cls, name)(*args)))
    monkeypatch.setattr(gui_flows, "boot", lambda on_ready: on_ready({}))
    assert gui_flows.main(["--flow", "fl_channels"]) == 1
    assert opened == [] and got == [cancelled() if callable(cancelled) else cancelled]
    failed = [s for s in gui_flows._STEPS if not s["ok"]]
    assert len(failed) == 1, failed
    assert f"{cls.__name__}.{name}" in failed[0]["name"] and caption in failed[0]["name"]


def test_the_real_dialog_guard_restores_what_each_class_held(_app, own_steps):
    held = {(cls, name): cls.__dict__[name] for cls, name, *_rest in _QT_PICKERS}
    with gui_flows.RealDialogGuard():
        assert not [key for key, value in held.items() if key[0].__dict__[key[1]] is value], "left unguarded"
    assert {key: key[0].__dict__[key[1]] for key in held} == held
    assert gui_flows._STEPS == []


@pytest.fixture
def stand_in_boxes(monkeypatch):
    """So a guard that lets a box past fails its test, and no real modal opens in the suite's process."""
    for name in ("warning", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))


def test_a_message_box_static_answers_cancel_whatever_buttons_it_offers(_app, own_steps, stand_in_boxes):
    """A box asking Ok or Cancel must not read as Ok, which is what a real one closed with no press says when it offers
    only Ok. So one answer for all of them, and the app's ``!= Yes`` and ``== Ok`` both go down the cancel path."""
    buttons = QMessageBox.StandardButton
    with gui_flows.RealDialogGuard():
        assert QMessageBox.warning(None, "Sure", "Text", buttons.Ok | buttons.Cancel) == buttons.Cancel
        assert QMessageBox.question(None, "Sure", "Text", buttons.Yes | buttons.No) == buttons.Cancel


def test_each_refusal_says_how_to_answer_what_it_refused(_app, own_steps, stand_in_boxes):
    """A message box has no answer class of its own, so the step has to say where one can be answered."""
    with gui_flows.RealDialogGuard():
        QMessageBox.warning(None, "Warn It", "Text")
    assert "raman.app.dialogs" in gui_flows._STEPS[0]["detail"]
    assert "MessageBoxDriver" in gui_flows._STEPS[0]["detail"]


_OPENS = [QDialog, QColorDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox, QProgressDialog]


@pytest.mark.parametrize("cls", _OPENS, ids=[cls.__name__ for cls in _OPENS])
def test_open_is_refused_on_each_dialog_class_that_holds_its_own(_app, own_steps, cls):
    """``open`` shows the dialog and returns, so it would never hang, and on the native platform it would sit on the
    operator's screen. These classes each hold their own, so a patch on ``QDialog`` alone reaches only ``QDialog``.
    A flow waiting on ``finished`` goes on from a reject, as it would from Esc."""
    assert "open" in cls.__dict__
    orig = cls.__dict__["open"]
    dlg = cls()
    dlg.setWindowTitle("Open Me")
    finished = []
    dlg.finished.connect(finished.append)
    with gui_flows.UndrivenModalGuard() as guard:
        dlg.open()
        assert not dlg.isVisible() and QApplication.activeModalWidget() is None
    assert finished == [QDialog.DialogCode.Rejected]
    assert guard.seen == [f"{cls.__name__}('Open Me').open"]
    assert len(gui_flows._STEPS) == 1 and not gui_flows._STEPS[0]["ok"]
    assert "Open Me" in gui_flows._STEPS[0]["name"]
    assert cls.__dict__["open"] is orig


def test_open_on_a_subclass_reaches_the_guard_through_what_it_inherits(_app, own_steps):
    class _Mine(QDialog):
        pass

    with gui_flows.UndrivenModalGuard() as guard:
        _Mine().open()
        QWizard().open()
    assert guard.seen == ["_Mine('').open", "QWizard('').open"]


def test_the_undriven_modal_guard_restores_exec_and_every_open(_app, own_steps):
    held = [(QDialog, "exec"), (QDialog, "exec_"), *((cls, "open") for cls in _OPENS)]
    before = {key: key[0].__dict__[key[1]] for key in held}
    with gui_flows.UndrivenModalGuard():
        assert not [key for key in held if key[0].__dict__[key[1]] is before[key]], "left unguarded"
    assert {key: key[0].__dict__[key[1]] for key in held} == before
    assert gui_flows._STEPS == []


def test_the_apps_own_pickers_reach_the_real_dialog_guard(_app, own_steps):
    from raman.app import dialogs
    with gui_flows.RealDialogGuard() as guard:
        assert dialogs.get_open_file(None, "Open One") == ""
        assert dialogs.get_save_file(None, "Save One") == ""
        assert dialogs.get_open_files(None, "Add Files") == []
        assert dialogs.pick_color(None) is None
        assert dialogs.text_input(None, "Name It", "Name") == ("", False)
        assert dialogs.choose_item(None, "Pick One", "Well", ["A1"]) == ("", False)
    assert [what.split("(")[0] for what in guard.seen] == [
        "QFileDialog.getOpenFileName", "QFileDialog.getSaveFileName", "QFileDialog.getOpenFileNames",
        "QColorDialog.getColor", "QInputDialog.getText", "QInputDialog.getItem"]
    assert len(gui_flows._STEPS) == 6 and not any(s["ok"] for s in gui_flows._STEPS)


def test_every_answer_nests_inside_the_real_dialog_guard_and_the_guard_comes_back(_app, own_steps):
    with gui_flows.RealDialogGuard() as guard:
        with gui_flows.FileDialogAnswer(open_paths=["a.tif"]).open_many(["b.tif"]):
            assert QFileDialog.getOpenFileName(None, "One") == ("a.tif", "")
            assert QFileDialog.getOpenFileNames(None, "Many") == (["b.tif"], "")
            assert QFileDialog.getExistingDirectory(None, "Folder") == ""     # not one it answers: still the guard's
        with gui_flows.ColorDialogAnswer(["#00ff00"]):
            assert QColorDialog.getColor() == QColor("#00ff00")
        with gui_flows.InputDialogAnswer(["B1"]):
            assert QInputDialog.getText(None, "Name It", "Name") == ("B1", True)
        assert guard.seen == ["QFileDialog.getExistingDirectory('Folder')"]
        assert QFileDialog.getOpenFileName(None, "Again") == ("", "")
        assert QColorDialog.getColor() == QColor()
        assert QInputDialog.getText(None, "Again", "Name") == ("", False)
    assert len(guard.seen) == 4 and len(gui_flows._STEPS) == 4


def test_color_dialog_answer_answers_the_apps_picker_and_restores_qt(_app):
    from raman.app import dialogs
    orig = QColorDialog.__dict__["getColor"]
    owner = QWidget()
    with gui_flows.ColorDialogAnswer(["#00ff00", QColor(1, 2, 3), None]) as ans:
        assert dialogs.pick_color(owner) == QColor("#00ff00")
        assert dialogs.pick_color(owner) == QColor(1, 2, 3)
        assert dialogs.pick_color(owner) is None                              # None queued: the operator cancels
        assert ans.unexpected == []
        assert dialogs.pick_color(owner) is None                              # nothing queued: cancelled, and noted
        assert QColorDialog.getColor(QColor("white"), owner, "Stain Color") == QColor()
    assert ans.unexpected == ["color: ''", "color: 'Stain Color'"]
    assert [k for k, _c, _p in ans.calls] == ["color"] * 5 and ans.bad_parents == []
    assert QColorDialog.__dict__["getColor"] is orig


def test_color_dialog_answer_flags_a_non_widget_parent(_app):
    with gui_flows.ColorDialogAnswer(["red"]) as ans:
        QColorDialog.getColor(QColor("white"), "not a widget", "Pick")
    assert ans.bad_parents == [("color", "Pick", "str")]


def test_input_dialog_answer_gives_each_static_its_own_shape_and_restores_qt(_app):
    names = ("getText", "getMultiLineText", "getItem", "getInt", "getDouble")
    orig = {name: QInputDialog.__dict__[name] for name in names}
    with gui_flows.InputDialogAnswer(["B1 DIC", "two\nlines", "A2", 7, 0.5]) as ans:
        assert QInputDialog.getText(None, "T1", "L") == ("B1 DIC", True)
        assert QInputDialog.getMultiLineText(None, "T2", "L") == ("two\nlines", True)
        assert QInputDialog.getItem(None, "T3", "L", ["A1", "A2"], 0, False) == ("A2", True)
        assert QInputDialog.getInt(None, "T4", "L") == (7, True)
        assert QInputDialog.getDouble(None, "T5", "L") == (0.5, True)
    assert [(k, c) for k, c, _p in ans.calls] == [("getText", "T1"), ("getMultiLineText", "T2"), ("getItem", "T3"),
                                                  ("getInt", "T4"), ("getDouble", "T5")]
    assert ans.unexpected == [] and ans.bad_parents == []
    assert {name: QInputDialog.__dict__[name] for name in names} == orig
    with gui_flows.InputDialogAnswer(["7", "0.5", 12]):                       # what the dialog would hand back
        assert QInputDialog.getInt(None, "T", "L") == (7, True)
        assert QInputDialog.getDouble(None, "T", "L") == (0.5, True)
        assert QInputDialog.getText(None, "T", "L") == ("12", True)


def test_input_dialog_answer_cancels_in_each_statics_own_shape(_app):
    with gui_flows.InputDialogAnswer([None, None]) as ans:
        assert QInputDialog.getText(None, "T", "L") == ("", False)            # None queued: the operator cancels
        assert QInputDialog.getInt(None, "T", "L") == (0, False)
        assert ans.unexpected == []
        assert QInputDialog.getDouble(None, "Asked", "L") == (0.0, False)     # nothing queued: cancelled, and noted
    assert ans.unexpected == ["getDouble: 'Asked'"]


def test_input_dialog_answer_answers_the_apps_prompts(_app):
    from raman.app import dialogs
    owner = QWidget()
    with gui_flows.InputDialogAnswer(["2026-07-17", "A2"]) as ans:
        assert dialogs.text_input(owner, "Storage Date", "Date") == ("2026-07-17", True)
        assert dialogs.choose_item(owner, "Pick One", "Well", ["A1", "A2"]) == ("A2", True)
    assert ans.bad_parents == []


def test_input_dialog_answer_will_not_pick_an_item_that_was_not_offered(_app):
    """An operator cannot pick what the list does not hold, so an answer that does not fit is a cancel, and noted.
    An editable list takes anything, as a field does."""
    with gui_flows.InputDialogAnswer(["B9", "B9"]) as ans:
        assert QInputDialog.getItem(None, "Pick One", "Well", ["A1", "A2"], 0, False) == ("", False)
        assert QInputDialog.getItem(None, "Name One", "Well", ["A1", "A2"]) == ("B9", True)
    assert ans.unexpected == ["getItem: 'Pick One' has no 'B9'"]
