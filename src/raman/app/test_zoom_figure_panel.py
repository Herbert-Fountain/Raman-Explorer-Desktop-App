"""The panel, on small files it writes itself, as an operator would press it: by label, through ``gui_flows.press``, in a
hidden window. The real pass, hash and read run, inline as conftest has them unless a test asks for its threads. Only the
aligner answers at once, since these files are too small to measure, so what it says is what each test needs. The hidden stain
reads and blends every Merged panel at export size, a quarter of a second even on these, so it runs only where a test asks for
``hidden_job``. Real files, real threads and real timings are the rig's (``docs/zoom_figure/probes/harness``)."""
import gc
import hashlib
import json
import os
import shutil
import time
from threading import Event

import numpy as np
import pytest
import tifffile
from qtpy.QtCore import QEvent, QPointF, Qt
from qtpy.QtGui import QKeyEvent
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QMainWindow, QVBoxLayout, QWidget

from raman.app import dialogs, gui_flows, zoom_engine, zoom_figure_jobs, zoom_figure_panel
from raman.app.central_swapper import CentralWidgetSwapper
from raman.app.zoom_eval import census, placement
from raman.app.zoom_figure_panel import build_zoom_figure_panel
from raman.core import qt_wait, qt_worker
from raman.core.app_state import AppState
from raman.imaging import zoom_sources
from raman.imaging.zoom_align import AlignResult
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session import zoom_project as zp
from raman.session import zoom_render as zr
from raman.session.test_zoom_caption import write_with_record
from raman.session.zoom_model import export_refusal, figure_status
from raman.session.zoom_project import needs_save_as

_H, _W = 96, 128
_DIC = "P5_B1_DIC.tif"
_HOECHST = "P5_B1_Hoechst.tif"


@pytest.fixture(scope="module", autouse=True)
def _app():
    """The one application, and what earlier modules left alive frozen out of the collector for this module's span. ``_end``
    collects after every test, and a collection walks every object tracked, so inside the full suite each test paid for the
    120,000 widgets ten earlier modules leave behind (the notebook's census): ``test_zoom_sections.py`` alone took 30.2 s clean
    and 36.6 s with 100,000 stray labels alive, 8.6 against 12.3 s of it teardown. Frozen, they are a generation the collector
    does not visit, and the module's own panels are still collected on this thread; unfrozen at the end, they are as they were."""
    app = QApplication.instance() or QApplication([])
    gc.collect()
    gc.freeze()
    yield app
    gc.unfreeze()


_REAL_SCAN = zoom_sources.scan
_REAL_JUDGE = zoom_figure_panel.panels_to_judge


@pytest.fixture(autouse=True)
def _no_hidden_stain_unless_asked(monkeypatch):
    monkeypatch.setattr(zoom_figure_panel, "panels_to_judge", lambda _S: [])


@pytest.fixture
def hidden_job(monkeypatch):
    monkeypatch.setattr(zoom_figure_panel, "panels_to_judge", _REAL_JUDGE)


@pytest.fixture(autouse=True)
def _a_folder_of_its_own(tmp_path, monkeypatch):
    """Recovery copies per test, so what one test wrote is never another's crash, and no debounce to wait out."""
    monkeypatch.setenv(zp.RECOVERY_ENV, str(tmp_path / "recovery"))
    monkeypatch.setattr(zoom_figure_jobs, "_REFINE_DEBOUNCE_MS", 0)
    monkeypatch.setattr(zoom_figure_jobs, "_HIDDEN_DEBOUNCE_MS", 0)


class _FakeAlign:
    """Stands in for ``zoom_align.measure``. ``answers`` is ``{stain file name: result fields}``, and with no yes a file the
    app's rules place only on a yes gets the real thing's refusal, with no offset."""

    def __init__(self):
        self.answers = {}
        self.confirmed = None
        self.asked = []
        self.needs_yes = False

    def __call__(self, dic, stain, plane, *, confirmed=False, window=None):
        self.confirmed = confirmed
        self.asked.append(os.path.basename(stain.path))
        if self.needs_yes and not confirmed:
            return AlignResult(False, None, 0, 0, None, False, "placed only once you confirm it", stain.sha256, dic.sha256)
        answer = self.answers.get(os.path.basename(stain.path), _aligned())
        return AlignResult(stain_sha=stain.sha256, dic_sha=dic.sha256, **answer)


def _aligned(offset=(29, 23)):
    return dict(ok=True, offset=list(offset), inliers=27, tiles=28, precision_px=0.5, at_limit=False, reason="")


def _refused(offset=(41, -3)):
    return dict(ok=False, offset=list(offset), inliers=5, tiles=12, precision_px=2.0, at_limit=False, reason="5 of 12 agreed")


@pytest.fixture
def fake_align(monkeypatch):
    fake = _FakeAlign()
    monkeypatch.setattr(zoom_engine.zoom_align, "measure", fake)
    return fake


def _gray(path, seed=1, shape=(_H, _W)):
    tifffile.imwrite(path, np.random.default_rng(seed).integers(1000, 9000, shape, dtype=np.uint16))
    return str(path)


def _stain(path, seed=2, shape=(_H, _W), plane=2):
    data = np.zeros((*shape, 3), np.uint16)
    data[..., plane] = np.random.default_rng(seed).integers(1000, 60000, shape)
    tifffile.imwrite(path, data, photometric="rgb")
    return str(path)


def _overlay(path, shape=(_H, _W)):
    data = np.random.default_rng(3).integers(1000, 9000, (*shape, 3), dtype=np.uint16)
    tifffile.imwrite(path, data, photometric="rgb")
    return str(path)


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "Raman & Zoom"           # a space and an ampersand, like this repo's own path
    folder.mkdir()
    return folder


@pytest.fixture
def b1_pair(folder):
    return [_gray(folder / _DIC), _stain(folder / _HOECHST)]


def _build(**kw):
    """A panel, hidden, at the tab's size. A file picker is whatever the test hands in."""
    given = {"get_experiment": lambda: pytest.fail("no experiment is open"), "experiment_folder": lambda: None,
             "selected_well": lambda: None, "owner": None, "cfg": {}, **kw}
    panel = build_zoom_figure_panel(**given)
    panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    panel.resize(1200, 800)
    panel.show()
    QApplication.processEvents()
    return panel


def _end(panels):
    """Each stopped, closed and gone, before the next test: a panel left alive is a few hundred widgets the one QApplication keeps."""
    for panel in panels:
        panel.dispose()
        qt_wait.wait_for(panel.jobs.engine.idle, timeout_s=30)
        panel.close()
        panel.deleteLater()
    QApplication.processEvents()
    # Here and now, on this thread. processEvents leaves a deferred delete alone, so a dead panel's widgets lived on, tree and all,
    # until the collector found them, on whichever thread it then ran: zarr's, a level's. Deleted there, one stalled a read for good.
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # And what is left in a cycle goes here too: with only the delivery above, this list still hung three runs of three, and with
    # this it did not (the review of Task 20, measured, though with no native stack to prove the cause).
    gc.collect()


@pytest.fixture
def make_panel(request):
    """A panel, hidden, as many as a test asks for, each stopped at its end."""
    made = []

    def make(**kw):
        made.append(_build(**kw))
        return made[-1]

    yield make
    _end(made)


@pytest.fixture(scope="module")
def _shared_b1(tmp_path_factory):
    """One B1 panel for the tests that only read it, since a panel's build and end is most of such a test's time (the branch review's
    count). Its aligner, its recovery folder, its debounces and its hidden stain are its own, as the fixtures above are each test's and
    none is up when a module's fixture is built; they are in force for the build alone, since a module's patch left up would sit under
    every later test of the module. ``read_only_b1`` is the way in."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv(zp.RECOVERY_ENV, str(tmp_path_factory.mktemp("recovery")))
        patch.setattr(zoom_figure_jobs, "_REFINE_DEBOUNCE_MS", 0)
        patch.setattr(zoom_figure_jobs, "_HIDDEN_DEBOUNCE_MS", 0)
        patch.setattr(zoom_engine.zoom_align, "measure", _FakeAlign())
        patch.setattr(zoom_figure_panel, "panels_to_judge", lambda _S: [])
        folder = tmp_path_factory.mktemp("shared")
        panel = add(_build(), _gray(folder / _DIC), _stain(folder / _HOECHST))
    yield panel
    _end([panel])


@pytest.fixture
def read_only_b1(_shared_b1):
    """The shared B1 panel, held to being left as it was found: a test that edits the figure belongs on ``panel_with_b1``."""
    found = _shared_b1.state_json(), _shared_b1._history.steps()
    yield _shared_b1
    assert (_shared_b1.state_json(), _shared_b1._history.steps()) == found, "A Test On The Shared Panel Changed Its Figure. Give It panel_with_b1."


@pytest.fixture
def panel(make_panel, fake_align):
    return make_panel()


def settled(panel):
    assert qt_wait.wait_for(panel.when_idle, timeout_s=30, poll_s=0.002), qt_wait.stall_diagnosis()
    return panel


def state(panel):
    return json.loads(panel.state_json())


def press(panel, label):
    gui_flows.press(panel, label)
    QApplication.processEvents()
    return panel


def visible_buttons(panel):
    return {b.text() for b in panel.findChildren(QAbstractButton) if b.isVisibleTo(panel) and b.text()}


def amber_lines(panel):
    return [w.text() for w in panel.findChildren(QLabel) if w.isVisibleTo(panel) and w.property("amber")]


def channel(panel, name):
    return next(c for w in state(panel)["wells"] for c in w["channels"] if c["name"] == name)


def stain_state(panel, name="Hoechst"):
    S = state(panel)
    return figure_status(S).channel_states[channel(panel, name)["id"]]


def add(panel, *paths):
    panel.add_files(paths)
    return settled(panel)


@pytest.fixture
def panel_with_b1(panel, b1_pair):
    return add(panel, *b1_pair)


def _red_box_centre(panel, row=0):
    """The middle of the box on the row's first panel, in the canvas's own coordinates."""
    p = next(r for r in panel.layout_rects() if r["row"] == row and r["level"] == 0)
    dpr = panel.canvas.devicePixelRatioF()
    crop, box, img = p["box"], p["next_box"], p["img"]
    x = img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]
    y = img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]
    return x / dpr, y / dpr


def drag_box(panel, dx=12, dy=7, *, then_back=False):
    """A real drag of the first box, through ``sendEvent``, so nothing moves the operator's cursor."""
    x, y = _red_box_centre(panel)
    canvas, left, none = panel.canvas, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPointF(x, y), left, left)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPointF(x + dx, y + dy), none, left)
    if then_back:
        gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPointF(x, y), none, left)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, QPointF(x, y) if then_back else QPointF(x + dx, y + dy),
                          left, none)
    QApplication.processEvents()


# --- wells: the plan's tests ----------------------------------------------------------------------------------------------

def test_add_files_places_b1_as_one_merged_well(panel, b1_pair):
    gui_flows.drop_files(panel, b1_pair)
    settled(panel)
    assert [w["label"] for w in state(panel)["wells"]] == ["B1"]
    S = state(panel)
    assert [zm.view_name(S, v) for v in zm.views_for(S, S["wells"][0])] == [zm.MERGED]


def test_two_presses_offer_combine(panel, b1_pair):
    add(panel, b1_pair[0])
    add(panel, b1_pair[1])
    assert "Hoechst Belongs With B1 (Well 1) DIC?" in panel.messages()      # two wells read B1, so the offer says which
    assert "Combine" in visible_buttons(panel)


def test_a_figure_edit_leaves_the_well_alone(make_panel, fake_align, b1_pair, tmp_path):
    """An experiment open, a well selected, and a drag: the figure moves, and neither the app's state nor the well's bundle
    knows. ``get_experiment`` is not even asked, since it can build a plate that was never saved."""
    bundle = tmp_path / "well.zip"
    bundle.write_bytes(b"a well's saved data")
    before = hashlib.sha256(bundle.read_bytes()).hexdigest()
    app_state = {"active_well_id": "A1"}
    panel = make_panel(experiment_folder=lambda: str(tmp_path), selected_well=lambda: app_state["active_well_id"])
    add(panel, *b1_pair)
    chain = state(panel)["wells"][0]["chain"]
    drag_box(panel)
    settled(panel)
    assert state(panel)["wells"][0]["chain"] != chain
    assert app_state == {"active_well_id": "A1"} and not app_state.get("_dirty")
    assert hashlib.sha256(bundle.read_bytes()).hexdigest() == before


def test_a_finished_overlay_opens_linked_and_alone(panel, folder):
    add(panel, _gray(folder / "XY01_DIC.tif"), _overlay(folder / "XY01_Overlay.tif"))
    S = state(panel)
    assert len(S["wells"]) == 2
    contrast = zm.resolved_contrast(S, channel(panel, "Overlay"))
    assert contrast["linked"] and len(contrast["min"]) == 3


def test_add_files_marks_the_project_not_saved(make_panel, fake_align, b1_pair, tmp_path):
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "empty.zoomfigure.json"))
    assert panel.save_project() and not panel.is_unsaved()
    add(panel, *b1_pair)
    assert panel.is_unsaved()
    assert panel.findChild(QLabel, "zoom_project_state").text() == "Project Not Saved"


def test_a_group_with_nothing_left_is_no_edit(panel, folder, b1_pair):
    """The engine delivers an empty group when every file failed, and that must not read as unsaved."""
    add(panel, str(folder / "not_there.tif"))
    assert not panel.is_unsaved() and panel.jobs.engine.notes and panel._history.steps() == (0, 0)


def _zero(path):
    tifffile.imwrite(path, np.zeros((_H, _W), np.uint16))
    return str(path)


def test_a_note_of_an_earlier_group_outlives_the_later_groups_of_its_press(panel, folder):
    """Each group lands as its own step, and a commit starts the page's sentences afresh, so what the first group said of an
    all-zero file was gone once the second group landed (spec 7.3's table: Empty, said in a sentence)."""
    zero, other = _zero(folder / "all_zero_u16.tif"), _gray(folder / "Other_C3_DIC.tif", seed=5)
    assert len(zm.group_files([zero, other])) == 2
    add(panel, zero, other)
    assert [w["label"] for w in state(panel)["wells"]] == ["C3"]
    assert "all_zero_u16.tif Is All Zero, So It Was Not Added." in panel.messages()


def test_a_refused_well_opens_itself_with_its_three_choices(panel, fake_align, b1_pair):
    fake_align.answers[_HOECHST] = _refused()
    add(panel, *b1_pair)
    assert {"Try 41, -3", "Check By Eye", "Use No Offset"} <= visible_buttons(panel)
    assert "Not Ready: B1 Alignment" in amber_lines(panel)


def test_a_refused_wells_choices_do_what_they_say(panel, fake_align, b1_pair):
    fake_align.answers[_HOECHST] = _refused()
    add(panel, *b1_pair)
    press(panel, "Try 41, -3")
    assert stain_state(panel)["text"] == "Best Match: 41, -3 px (5 Of 12 Regions)" and "Try 41, -3" not in visible_buttons(panel)
    panel.undo()
    press(panel, "Use No Offset")
    assert channel(panel, "Hoechst")["how"] == zm.HOW_NO_OFFSET and not state_refuses(panel)


def state_refuses(panel):
    return export_refusal(state(panel))


def test_check_by_eye_opens_the_view_and_harms_nothing(panel, fake_align, b1_pair):
    """What the view does is ``test_zoom_check_view``'s. Here, that the line's offer reaches it."""
    fake_align.answers[_HOECHST] = _refused()
    add(panel, *b1_pair)
    before = panel.state_json()
    press(panel, "Check By Eye")
    assert panel.state_json() == before and panel.check.is_open() and not panel.canvas_area.isVisibleTo(panel)


def test_treat_as_same_field_measures_again_and_lands_its_refusal(panel, fake_align, folder):
    fake_align.needs_yes = True
    fake_align.answers["P4_D1_Hoechst.tif"] = _refused((63, 150))
    add(panel, _gray(folder / "P4_D1_DIC.tif", shape=(100, 120)), _stain(folder / "P4_D1_Hoechst.tif", shape=(96, 119)))
    assert fake_align.confirmed is False and "Treat As Same Field" in visible_buttons(panel)
    press(panel, "Treat As Same Field")
    settled(panel)
    assert fake_align.confirmed and {"Try 63, 150", "Check By Eye", "Use No Offset"} <= visible_buttons(panel)
    assert channel(panel, "Hoechst")["same_field"]
    fake_align.confirmed = None
    panel.wells._actions.align_again(channel(panel, "Hoechst")["id"])
    settled(panel)
    assert fake_align.confirmed                      # a re-run carries the yes, or it would answer with no offset


def test_treat_as_same_field_is_one_undo_with_its_measure(panel, fake_align, folder):
    fake_align.needs_yes = True
    add(panel, _gray(folder / "P4_D1_DIC.tif", shape=(100, 120)), _stain(folder / "P4_D1_Hoechst.tif", shape=(96, 119)))
    steps = panel._history.steps()[0]
    press(panel, "Treat As Same Field")
    settled(panel)
    assert panel._history.steps()[0] == steps + 1
    panel.undo()
    assert not channel(panel, "Hoechst")["same_field"]


def test_show_f1_opens_the_well_at_fault_when_two_share_its_label(panel, fake_align, folder):
    fake_align.answers["F1_Hoechst.tif"] = _refused()
    one, two = folder / "one", folder / "two"
    one.mkdir(), two.mkdir()
    add(panel, _gray(one / "F1_DIC.tif"), _gray(two / "F1_DIC.tif", seed=9))
    add(panel, _gray(one / "A1_DIC.tif", seed=4), _stain(one / "A1_Hoechst.tif", seed=5))
    fake_align.answers["F1_Hoechst.tif"] = _refused()
    add(panel, _gray(one / "F1_DIC.tif"), _stain(one / "F1_Hoechst.tif", seed=6))
    S = state(panel)
    fault = figure_status(S).not_ready[0][0]
    assert [w["label"] for w in S["wells"]].count("F1") == 3 and S["wells"][0]["id"] != fault
    panel.select_well(S["wells"][0]["id"])
    assert "F1 (Well 4)" in panel.footer.show_well.toolTip()             # the button says which F1, as every sentence does
    press(panel, panel.footer.show_well.text())
    assert panel.selection()["well"] == fault


def test_a_chip_goes_to_its_well_by_id(panel, fake_align, b1_pair):
    fake_align.answers[_HOECHST] = _refused()
    add(panel, *b1_pair)
    panel.canvas.chip_pressed.emit("w1")
    assert panel.selection()["well"] == "w1"


def test_show_a_well_scrolls_the_canvas_to_its_row(panel, folder):
    """Show F1 and a chip's press selected the well and scrolled the sidebar, and left the canvas where it was, so a button
    named Show left the well's panels off screen."""
    add(panel, *[_gray(folder / f"X_{row}1_DIC.tif", seed=10 + i) for i, row in enumerate("ABCDEFGHIJ")])
    QApplication.processEvents()
    last = state(panel)["wells"][-1]["id"]
    bar = panel.canvas_area.verticalScrollBar()
    assert bar.maximum() > 0 and not any(panel.is_on_screen(p) for p in panel._layout.panels if p["well"] == last)
    panel.show_well(last)
    QApplication.processEvents()
    assert all(panel.is_on_screen(p) for p in panel._layout.panels if p["well"] == last)
    assert panel.selection()["well"] == last and bar.value() > 0


# --- moving and combining ------------------------------------------------------------------------------------------------

def test_combine_measures_and_is_one_undo_step(panel, b1_pair):
    add(panel, b1_pair[0])
    add(panel, b1_pair[1])
    press(panel, "Combine")
    settled(panel)
    assert len(state(panel)["wells"]) == 1 and channel(panel, "Hoechst")["how"] == zm.HOW_ALIGNED
    panel.undo()
    assert len(state(panel)["wells"]) == 2


def test_a_move_to_a_new_well_and_back_reports_a_refusal_in_a_sentence(panel_with_b1):
    panel = panel_with_b1
    dic = channel(panel, "DIC")
    panel.wells._actions.remove_channel(dic["id"])          # a reference goes last
    assert any("Is The Reference" in m for m in panel.messages())
    panel.wells._actions.move_channel(channel(panel, "Hoechst")["id"], None)
    assert [len(w["channels"]) for w in state(panel)["wells"]] == [1, 1]


def test_a_choice_made_while_a_measure_runs_is_not_replaced_when_it_ends(make_panel, fake_align, b1_pair, monkeypatch):
    """A job asked for one channel always lands, so the choice has to end it."""
    previous = qt_worker.set_synchronous(False)
    try:
        panel = make_panel()
        add(panel, *b1_pair)
        hoechst = channel(panel, "Hoechst")["id"]
        panel.wells._actions.align_again(hoechst)
        panel.wells._actions.channel_action(hoechst, "Use No Offset")
        settled(panel)
        assert channel(panel, "Hoechst")["how"] == zm.HOW_NO_OFFSET
    finally:
        qt_worker.set_synchronous(previous)


# --- relink and Look Again -----------------------------------------------------------------------------------------------

def _v1_project(path, rows):
    doc = {"app": "ZoomFigure", "version": 1, "state": {"nPanels": 2, "pixelLinked": True, "rows": rows}}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _v1_row(file_path, label):
    size = os.path.getsize(file_path)
    return {"fileName": os.path.basename(file_path), "fileSize": size, "width": _W, "height": _H, "channels": 1,
            "dtype": "uint16", "label": label,
            "contrast": {"min": [5], "max": [900], "gamma": 1, "invert": False, "linked": False, "auto": False}}


@pytest.fixture
def v1_files(folder):
    return [_gray(folder / "A2.tif"), _gray(folder / "B2.tif", seed=2)]


@pytest.fixture
def panel_with_v1(make_panel, fake_align, v1_files, tmp_path):
    project = _v1_project(tmp_path / "old_project.json", [_v1_row(v1_files[0], "A2"), _v1_row(v1_files[1], "B2")])
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "new.zoomfigure.json"))
    assert panel.open_path(project)
    return settled(panel)


def relink_each(panel, files):
    for path in files:
        name = os.path.basename(path)
        target = next(c["id"] for w in state(panel)["wells"] for c in w["channels"] if os.path.basename(c["file"]["path"]) == name)
        panel.jobs.relink(target, path)


def test_relink_lets_an_opened_version_1_project_export(panel_with_v1, v1_files):
    assert export_refusal(state(panel_with_v1)).startswith("Not Ready")
    relink_each(panel_with_v1, v1_files)
    settled(panel_with_v1)
    assert export_refusal(state(panel_with_v1)) is None and not panel_with_v1.is_unsaved()
    assert panel_with_v1._history.steps()[0] == 2         # Relink is a step, as in the tool


def test_relink_says_a_name_it_does_not_know(panel_with_v1, folder):
    panel = panel_with_v1
    panel.jobs.relink(state(panel)["wells"][0]["channels"][0]["id"], _gray(folder / "C9.tif"))
    settled(panel)
    assert "C9.tif Is Not Part Of This Project, So It Was Ignored." in panel.messages()
    assert export_refusal(state(panel)).startswith("Not Ready")


def _gone(panel, name=_HOECHST, folder=None):
    os.remove(folder / name)
    panel.files.look_again()
    return settled(panel)


@pytest.fixture
def panel_with_gone_stain(panel_with_b1, folder, tmp_path):
    shutil.copy2(folder / _HOECHST, tmp_path / "saved_copy.tif")
    return _gone(panel_with_b1, folder=folder)


def test_relink_keeps_the_alignment_on_a_match_and_re_checks_otherwise(panel_with_gone_stain, folder, tmp_path):
    panel = panel_with_gone_stain
    stain = channel(panel, "Hoechst")["id"]
    same = tmp_path / "same.tif"
    shutil.copy2(tmp_path / "saved_copy.tif", same)
    panel.jobs.relink(stain, same)
    settled(panel)
    assert stain_state(panel)["text"].startswith("Aligned: 29, 23 px")
    panel.jobs.relink(stain, _stain(tmp_path / "other.tif", seed=8))
    settled(panel)
    assert any("Different" in line for line in amber_lines(panel))
    assert "other.tif" in channel(panel, "Hoechst")["file"]["path"]


def test_the_relink_button_asks_for_the_file(make_panel, fake_align, b1_pair, folder, tmp_path):
    moved = tmp_path / "moved.tif"
    shutil.copy2(b1_pair[1], moved)
    panel = make_panel(pick_open_files=lambda: [str(moved)])
    add(panel, *b1_pair)
    _gone(panel, folder=folder)
    assert "Relink" in visible_buttons(panel)
    press(panel, "Relink")
    settled(panel)
    assert channel(panel, "Hoechst")["file"]["path"] == str(moved) and not figure_status(state(panel)).not_ready


def test_a_file_added_that_is_what_a_gone_channel_lost_fills_it(panel_with_gone_stain, folder, tmp_path):
    panel = panel_with_gone_stain
    again = tmp_path / "again"
    again.mkdir()
    shutil.copy2(tmp_path / "saved_copy.tif", again / _HOECHST)
    add(panel, str(again / _HOECHST))
    assert len(state(panel)["wells"]) == 1 and not figure_status(state(panel)).not_ready
    assert channel(panel, "Hoechst")["offset"] == [29, 23]


@pytest.fixture
def panel_with_no_drive(make_panel, fake_align, b1_pair, tmp_path, monkeypatch):
    """A project whose drive is not connected. ``_file_problem`` is the one place that asks a disk."""
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "b1.zoomfigure.json"))
    add(panel, *b1_pair)
    assert panel.save_project()
    real = zp._file_problem
    monkeypatch.setattr(zp, "_file_problem", lambda file: zm.DRIVE_NOT_CONNECTED.format("E:"))
    assert panel.open_path(tmp_path / "b1.zoomfigure.json")
    settled(panel)
    panel.drive_back = lambda: monkeypatch.setattr(zp, "_file_problem", real)
    return panel


def test_look_again_after_the_drive_returns_is_no_edit(panel_with_no_drive):
    panel = panel_with_no_drive
    assert figure_status(state(panel)).not_ready and not panel.is_unsaved()
    assert sorted(visible_buttons(panel) & {"Look Again", "Relink"}) == ["Look Again", "Relink"]
    panel.drive_back()
    press(panel, "Look Again")
    assert not figure_status(state(panel)).not_ready
    assert not panel.is_unsaved() and panel._history.steps() == (0, 0)


def test_undo_does_not_bring_back_what_the_disk_said_then(panel_with_no_drive):
    panel = panel_with_no_drive
    drag_box(panel)
    panel.drive_back()
    press(panel, "Look Again")
    panel.undo()
    assert not figure_status(state(panel)).not_ready


def test_undo_keeps_redo_though_the_disk_moved(panel_with_b1):
    panel = panel_with_b1
    drag_box(panel)
    moved = state(panel)["wells"][0]["chain"]
    panel.undo()
    panel.redo()
    assert state(panel)["wells"][0]["chain"] == moved


# --- the Recover Figure line ---------------------------------------------------------------------------------------------

def _copy_of_a_crash(S, pid, *, age_days=0):
    folder = os.environ[zp.RECOVERY_ENV]
    os.makedirs(folder, exist_ok=True)
    when = time.time() - age_days * 86400 - 5
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(when)) + f"{pid % 1000:03d}"
    path = os.path.join(folder, f"zoom_recovery_{stamp}_{pid}.zoomfigure.json")
    zp.save_project(S, path)
    os.utime(path, (when, when))
    return path


def _a_figure_with(b1_pair):
    placed = [zm.PlacedFile.from_scan(zoom_sources.scan(p), sha256=f"sha{i}") for i, p in enumerate(b1_pair)]
    return zm.place_group(zm.new_figure(), zm.PlacedGroup(tuple(placed), {}))


def test_recover_figure_is_offered_until_answered_and_prunes_only_then(make_panel, fake_align, b1_pair):
    _copy_of_a_crash(_a_figure_with(b1_pair), 101)
    past_its_age = _copy_of_a_crash(zm.new_figure(), 102, age_days=30)
    assert "Recover Figure" in visible_buttons(make_panel()) and os.path.exists(past_its_age)
    press(make_panel(), "Dismiss")
    assert "Recover Figure" not in visible_buttons(make_panel()) and not os.path.exists(past_its_age)


def test_recover_figure_opens_it_as_an_unsaved_figure_with_no_path(make_panel, fake_align, b1_pair):
    copy = _copy_of_a_crash(_a_figure_with(b1_pair), 101)
    panel = make_panel()
    press(panel, "Recover Figure")
    settled(panel)
    assert [w["label"] for w in state(panel)["wells"]] == ["B1"]
    assert panel.is_unsaved() and panel.files.path is None and "Recover Figure" not in visible_buttons(panel)
    assert os.path.exists(copy)


@pytest.fixture
def the_next_launch(monkeypatch):
    """What this run wrote, as the next one reads it: a copy from before a run began is another run's."""
    return lambda: monkeypatch.setattr(zp, "_RUN_STARTED_NS", time.time_ns() + 1)


def test_a_saved_figure_is_not_offered_at_the_next_launch(panel_with_b1, make_panel, the_next_launch, tmp_path):
    panel = panel_with_b1
    drag_box(panel)
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "a.zoomfigure.json")
    assert panel.save_project()
    panel.files.end_of_run()
    the_next_launch()
    assert "Recover Figure" not in visible_buttons(make_panel()) and zp.recovery_candidates()


def test_a_save_then_more_edits_and_close_without_saving_is_offered(panel_with_b1, make_panel, the_next_launch, tmp_path):
    panel = panel_with_b1
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "a.zoomfigure.json")
    assert panel.save_project()
    drag_box(panel)
    panel.files.end_of_run()
    the_next_launch()
    assert "Recover Figure" in visible_buttons(make_panel())


def test_a_crash_is_offered(panel_with_b1, make_panel, the_next_launch):
    drag_box(panel_with_b1)
    the_next_launch()
    assert "Recover Figure" in visible_buttons(make_panel())


def _emptied_by_new(panel):
    panel.new_figure()


def _emptied_by_the_last_remove(panel):
    panel.apply(zm.remove_well, panel.state()["wells"][0]["id"])


@pytest.mark.parametrize("empty_it", [_emptied_by_new, _emptied_by_the_last_remove])
def test_an_emptied_figure_is_offered(panel_with_b1, make_panel, the_next_launch, empty_it):
    drag_box(panel_with_b1)
    empty_it(panel_with_b1)
    assert not panel_with_b1.state()["wells"] and not panel_with_b1.is_unsaved()
    panel_with_b1.files.end_of_run()
    the_next_launch()
    assert "Recover Figure" in visible_buttons(make_panel())


@pytest.mark.parametrize("empty_it", [_emptied_by_new, _emptied_by_the_last_remove])
def test_a_figure_emptied_is_offered_only_if_the_run_ends_empty(panel_with_b1, b1_pair, make_panel, the_next_launch, tmp_path, empty_it):
    """What the spec's line and the page say: another figure saved by then settles the run, and what was dropped stays on disk only."""
    panel = panel_with_b1
    drag_box(panel)
    empty_it(panel)
    dropped = set(zp.recovery_candidates())
    add(panel, *b1_pair)
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "another.zoomfigure.json")
    assert panel.save_project() and not panel.is_unsaved()
    panel.files.end_of_run()
    the_next_launch()
    assert "Recover Figure" not in visible_buttons(make_panel()) and dropped and dropped <= set(zp.recovery_candidates())


def test_a_settled_copy_past_its_age_goes_at_a_new_panels_first_look(make_panel, fake_align, b1_pair):
    S = _a_figure_with(b1_pair)
    past_its_age, young = _copy_of_a_crash(S, 101, age_days=30), _copy_of_a_crash(S, 102, age_days=1)
    unanswered = _copy_of_a_crash(S, 103, age_days=30)
    zp._write_file({"answered": [os.path.basename(past_its_age), os.path.basename(young)]},
                   os.path.join(os.environ[zp.RECOVERY_ENV], zp._ANSWERS_NAME))
    make_panel()
    assert not os.path.exists(past_its_age) and os.path.exists(young) and os.path.exists(unanswered)


def test_a_figure_opened_over_unsaved_work_is_offered(panel_with_b1, make_panel, the_next_launch, tmp_path, monkeypatch):
    panel = panel_with_b1
    path = tmp_path / "other.zoomfigure.json"
    zp.save_project(state(panel), path)
    drag_box(panel)
    monkeypatch.setattr(dialogs, "question", lambda *_a, **_k: True)
    assert panel.open_path(path) and not panel.is_unsaved()
    panel.files.end_of_run()
    the_next_launch()
    assert "Recover Figure" in visible_buttons(make_panel())


@pytest.mark.parametrize("verb", ["save_project", "save_project_as"])
def test_a_number_being_typed_goes_in_before_a_save(panel_with_b1, tmp_path, verb):
    """The floppy takes no focus and a shortcut moves none, so a save used to write the figure without it and read saved."""
    panel = panel_with_b1
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "a.zoomfigure.json")
    assert panel.save_project() and not panel.is_unsaved()
    panel.folds["Scale Bar"].set_open(True)
    field = panel.findChild(QLineEdit, "field_pixel_size")
    field.setText("0.59")                  # typed, with no Return and no focus out
    assert not field.signalsBlocked() and field.is_typing()
    assert getattr(panel, verb)()
    assert zp.load_project(panel.files.path)[0]["wells"][0]["scale"]["um_per_px"] == 0.59
    assert not panel.is_unsaved() and field.text() == "0.59" and not field.is_typing()


def test_text_that_is_no_number_says_so_and_a_save_still_lands(panel_with_b1, tmp_path):
    panel = panel_with_b1
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "a.zoomfigure.json")
    panel.folds["Scale Bar"].set_open(True)
    field = panel.findChild(QLineEdit, "field_pixel_size")
    field.setText("not a size")
    assert panel.save_project()
    assert field.text() == "" and zp.load_project(panel.files.path)[0]["wells"][0]["scale"]["um_per_px"] is None


def test_the_line_opens_the_newest_copy_so_a_replaced_figure_may_be_on_disk_only(panel_with_b1, make_panel, the_next_launch, tmp_path, monkeypatch):
    """What the spec's line and the page say of it: the figure edited after the Open has the newest copy, and the line opens that."""
    panel = panel_with_b1
    path = tmp_path / "other.zoomfigure.json"
    zp.save_project(state(panel), path)
    drag_box(panel)
    replaced = zp.recovery_candidates()[0]
    monkeypatch.setattr(dialogs, "question", lambda *_a, **_k: True)
    assert panel.open_path(path)
    drag_box(panel, dx=-9, dy=5)
    panel.files.end_of_run()
    the_next_launch()
    offered = make_panel().files.offered_recovery
    assert offered == zp.recovery_candidates()[0] and offered != replaced and os.path.exists(replaced)


def test_a_figure_that_could_not_be_saved_says_why_for_the_close(panel_with_b1, tmp_path):
    panel = panel_with_b1
    (tmp_path / "a.zoomfigure.json").mkdir()                             # a folder of that name, so the replace cannot land
    panel.files.path = str(tmp_path / "a.zoomfigure.json")
    assert not panel.save_project()
    assert panel.files.not_saved_because in panel.messages() and "Could Not Be Saved" in panel.files.not_saved_because
    panel.files.path = None
    panel.files._pick_save_path = lambda _suggested: ""                  # a cancelled picker has no failure to report
    assert not panel.save_project() and panel.files.not_saved_because == ""


def test_a_recovery_copy_goes_after_a_step_and_this_runs_is_never_offered(panel_with_b1, make_panel):
    before = len(zp.recovery_candidates())
    drag_box(panel_with_b1)
    assert len(zp.recovery_candidates()) == before + 1
    assert "Recover Figure" not in visible_buttons(make_panel())


def test_a_recovery_copy_that_cannot_be_written_does_not_stop_the_edit(panel_with_b1, monkeypatch):
    def no_room(_S):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(zp, "write_recovery", no_room)
    drag_box(panel_with_b1)
    assert panel_with_b1.is_unsaved() and any("Recovery" in m for m in panel_with_b1.messages())


# --- saving --------------------------------------------------------------------------------------------------------------

def test_save_as_takes_the_upgrade_mark_off(panel_with_v1, tmp_path):
    assert needs_save_as(state(panel_with_v1))
    assert panel_with_v1.save_project()                   # with no file of its own yet, Save asks
    assert not needs_save_as(state(panel_with_v1)) and not panel_with_v1.is_unsaved()
    assert (tmp_path / "new.zoomfigure.json").exists()


def test_undo_past_a_save_as_does_not_bring_the_mark_back(panel_with_v1, v1_files):
    relink_each(panel_with_v1, v1_files[:1])
    settled(panel_with_v1)
    assert panel_with_v1.save_project()
    panel_with_v1.undo()
    assert not needs_save_as(state(panel_with_v1))


def test_a_figure_from_an_export_or_a_recovery_copy_goes_to_save_as(make_panel, fake_align, b1_pair, tmp_path):
    S = _a_figure_with(b1_pair)
    an_export = write_with_record(tmp_path, "png", zcap.record(S))
    a_recovery_copy = _copy_of_a_crash(S, 101)
    before = open(a_recovery_copy, "rb").read()
    asks = []
    panel = make_panel(pick_save_path=lambda suggested: asks.append(suggested) or "")
    for path in (an_export, a_recovery_copy):
        assert panel.open_path(path)
        assert not panel.save_project()
    assert len(asks) == 2 and open(a_recovery_copy, "rb").read() == before


def test_an_export_counts_as_saved_and_a_recovery_copy_does_not(make_panel, fake_align, b1_pair, tmp_path):
    S = _a_figure_with(b1_pair)
    panel = make_panel()
    panel.open_path(write_with_record(tmp_path, "png", zcap.record(S)))
    assert not panel.is_unsaved()
    panel.open_path(_copy_of_a_crash(S, 101))
    assert panel.is_unsaved()


def test_opening_over_unsaved_work_asks_first(make_panel, fake_align, b1_pair, tmp_path, monkeypatch):
    panel = make_panel(pick_save_path=lambda _suggested: str(tmp_path / "b1.zoomfigure.json"))
    add(panel, *b1_pair)
    assert panel.save_project()
    drag_box(panel)
    monkeypatch.setattr(dialogs, "question", lambda *_a, **_k: False)
    moved = panel.state_json()
    assert not panel.open_path(tmp_path / "b1.zoomfigure.json") and panel.state_json() == moved
    monkeypatch.setattr(dialogs, "question", lambda *_a, **_k: True)
    assert panel.open_path(tmp_path / "b1.zoomfigure.json") and panel.state_json() != moved


def test_a_dropped_project_opens_as_a_project(make_panel, fake_align, b1_pair, tmp_path):
    path = tmp_path / "b1.zoomfigure.json"
    zp.save_project(_a_figure_with(b1_pair), path)
    panel = make_panel()
    gui_flows.drop_files(panel, [path])
    settled(panel)
    assert panel.files.path == str(path) and [w["label"] for w in state(panel)["wells"]] == ["B1"]


def test_cancel_stops_what_is_being_read_and_nothing_lands(make_panel, fake_align, b1_pair, monkeypatch):
    previous = qt_worker.set_synchronous(False)
    reached, go_on = Event(), Event()

    def held(path, *, on_progress=None, should_stop=None, **options):
        on_progress(1, 2)
        reached.set()
        go_on.wait(30)
        return _REAL_SCAN(path, on_progress=on_progress, should_stop=should_stop, **options)

    monkeypatch.setattr(zoom_sources, "scan", held)
    try:
        panel = make_panel()
        panel.add_files(b1_pair)
        assert qt_wait.wait_for(reached.is_set, timeout_s=30)
        assert qt_wait.wait_for(lambda: panel.strip.isVisibleTo(panel), timeout_s=30)
        gui_flows.press_widget(panel.findChild(QAbstractButton, "btn_cancel_reading"))
        go_on.set()
        settled(panel)
        assert not state(panel)["wells"] and not panel.strip.isVisibleTo(panel)
    finally:
        go_on.set()
        qt_worker.set_synchronous(previous)


def test_the_reading_strip_says_what_is_known(make_panel, fake_align, b1_pair, monkeypatch):
    previous = qt_worker.set_synchronous(False)
    reached, go_on = Event(), Event()

    def held(path, *, on_progress=None, should_stop=None, **options):
        on_progress(380 * 10 ** 6, 761 * 10 ** 6)
        reached.set()
        go_on.wait(30)
        return _REAL_SCAN(path, **options)

    monkeypatch.setattr(zoom_sources, "scan", held)
    try:
        panel = make_panel()
        panel.add_files(b1_pair)
        assert qt_wait.wait_for(reached.is_set, timeout_s=30)
        assert qt_wait.wait_for(lambda: panel.strip.isVisibleTo(panel), timeout_s=30)
        words = panel.strip.words.text()
        assert words.startswith(f"Reading {os.path.basename(b1_pair[0])}, 380 Of 761 MB, About ")
        assert words.endswith("s Left, File 1 Of 2") and panel.canvas.words() == words
    finally:
        go_on.set()
        settled(panel)
        qt_worker.set_synchronous(previous)


def test_a_press_on_a_row_selects_its_well(make_panel, fake_align, folder):
    panel = make_panel()
    add(panel, _gray(folder / "A1_DIC.tif"), _gray(folder / "A2_DIC.tif", seed=9))
    rects = panel.layout_rects()
    second = next(r for r in rects if r["row"] == 1 and r["level"] == 3)
    dpr = panel.canvas.devicePixelRatioF()
    at = QPointF((second["img"]["x"] + 5) / dpr, (second["img"]["y"] + 5) / dpr)
    left = Qt.MouseButton.LeftButton
    gui_flows._send_mouse(panel.canvas, QEvent.Type.MouseButtonPress, at, left, left)
    gui_flows._send_mouse(panel.canvas, QEvent.Type.MouseButtonRelease, at, left, Qt.MouseButton.NoButton)
    assert panel.selection()["well"] == second["well"] != rects[0]["well"]


def test_the_figure_s_undo_key_reaches_the_document(panel_with_b1):
    panel = panel_with_b1
    chain = state(panel)["wells"][0]["chain"]
    drag_box(panel)
    panel.canvas.undo_step.emit(-1)
    assert state(panel)["wells"][0]["chain"] == chain
    panel.canvas.undo_step.emit(1)
    assert state(panel)["wells"][0]["chain"] != chain


def test_new_is_one_undo_step_and_pending_files_vanish(make_panel, fake_align, b1_pair):
    previous = qt_worker.set_synchronous(False)
    try:
        panel = make_panel()
        add(panel, *b1_pair)
        panel.add_files(b1_pair)
        press(panel, "New")
        settled(panel)
        assert not state(panel)["wells"]
        panel.undo()
        assert [w["label"] for w in state(panel)["wells"]] == ["B1"]
    finally:
        qt_worker.set_synchronous(previous)


def test_new_then_save_asks_for_a_name_and_leaves_the_last_project_alone(make_panel, fake_align, b1_pair, folder, tmp_path):
    """Save after New wrote the new figure over the old project, with no picker, and the empty figure's header read Saved."""
    first, second, asks = tmp_path / "figure_a.zoomfigure.json", tmp_path / "figure_b.zoomfigure.json", []
    answers = iter([first, second, tmp_path / "figure_a_again.zoomfigure.json"])
    panel = make_panel(pick_save_path=lambda suggested: asks.append(suggested) or str(next(answers)))
    add(panel, *b1_pair)
    assert panel.save_project()
    saved = first.read_bytes()
    press(panel, "New")
    assert panel.findChild(QLabel, "zoom_project_state").text() == "Project Not Saved" and panel.files.path is None
    add(panel, _gray(folder / "P5_C1_DIC.tif", seed=4))
    assert panel.save_project() and len(asks) == 2
    assert first.read_bytes() == saved and [w["label"] for w in json.loads(second.read_text("utf-8"))["state"]["wells"]] == ["C1"]


def test_an_undo_of_new_goes_to_save_as_too(make_panel, fake_align, b1_pair, tmp_path):
    first, asks = tmp_path / "figure_a.zoomfigure.json", []
    panel = make_panel(pick_save_path=lambda suggested: asks.append(suggested) or str(first if not asks[1:] else tmp_path / "again.json"))
    add(panel, *b1_pair)
    assert panel.save_project()
    press(panel, "New")
    panel.undo()
    assert [w["label"] for w in state(panel)["wells"]] == ["B1"] and panel.is_unsaved()
    assert panel.save_project() and len(asks) == 2


def test_a_project_opened_in_a_fresh_panel_gets_its_pixels(make_panel, fake_align, b1_pair, tmp_path):
    """A project holds no pixels, so nothing shows until a pass reads its files. Without one it stays Image Needed for good, with no
    histogram to set a contrast by."""
    path = tmp_path / "b1.zoomfigure.json"
    first = make_panel(pick_save_path=lambda _suggested: str(path))
    add(first, *b1_pair)
    assert first.save_project()
    panel = make_panel()
    assert panel.open_path(path)
    settled(panel)
    assert panel.panel_quality() and "none" not in _quality(panel) and not panel.is_unsaved()
    picture = panel.findChild(QWidget, "zoom_histogram").grab().toImage()
    assert len({picture.pixel(x, picture.height() - 2) for x in range(picture.width())}) > 1      # bars, on its white


# --- a file dropped on a well's line -------------------------------------------------------------------------------------------

def _dropped_on(panel, well_id, *paths):
    gui_flows.drop_files(panel.wells.block_of(well_id), paths)
    return settled(panel)


@pytest.fixture
def two_gray_wells(panel, folder):
    return add(panel, _gray(folder / "P5_B1_DIC.tif"), _gray(folder / "P5_B2_DIC.tif", seed=9))


def test_a_file_dropped_on_a_well_line_joins_that_well_and_is_measured_as_one_step(two_gray_wells, fake_align, folder):
    """Spec 7.3. Dropped anywhere else it would start a well of its own."""
    panel = two_gray_wells
    second = state(panel)["wells"][1]["id"]
    steps = panel._history.steps()[0]
    _dropped_on(panel, second, _stain(folder / "Later_Hoechst.tif"))
    wells = state(panel)["wells"]
    assert [[c["name"] for c in w["channels"]] for w in wells] == [["DIC"], ["DIC", "Hoechst"]]
    assert channel(panel, "Hoechst")["how"] == zm.HOW_ALIGNED and fake_align.asked == ["Later_Hoechst.tif"]
    assert panel._history.steps()[0] == steps + 1
    panel.undo()
    assert [len(w["channels"]) for w in state(panel)["wells"]] == [1, 1]


@pytest.mark.parametrize("make, words", [(lambda folder: _stain(folder / "Small_Hoechst.tif", shape=(40, 40)), "Hoechst"),
                                         (lambda folder: _overlay(folder / "XY01_Overlay.tif"), "A Finished Overlay Stands Alone")],
                         ids=["a size no canvas rule takes", "a finished overlay"])
def test_a_file_a_well_will_not_take_is_refused_with_a_sentence_and_adds_nothing(two_gray_wells, folder, make, words):
    panel = two_gray_wells
    before = panel.state_json()
    steps = panel._history.steps()[0]
    _dropped_on(panel, state(panel)["wells"][0]["id"], make(folder))
    assert panel.state_json() == before and panel._history.steps()[0] == steps
    assert any(words in message for message in panel.messages())


def test_a_dic_dropped_on_a_stain_only_well_is_refused_with_a_sentence(panel, folder):
    add(panel, _stain(folder / _HOECHST))
    well = state(panel)["wells"][0]
    _dropped_on(panel, well["id"], _gray(folder / _DIC))
    assert len(state(panel)["wells"][0]["channels"]) == 1
    assert any("Is Framed On Its First Stain" in message for message in panel.messages())


def test_a_project_dropped_on_a_well_line_opens_as_a_project(two_gray_wells, b1_pair, tmp_path):
    path = tmp_path / "b1.zoomfigure.json"
    zp.save_project(_a_figure_with(b1_pair), path)
    panel = two_gray_wells
    with gui_flows.MessageBoxDriver():
        _dropped_on(panel, state(panel)["wells"][0]["id"], path)
    assert panel.files.path == str(path) and [w["label"] for w in state(panel)["wells"]] == ["B1"]


def test_a_drop_for_a_well_gone_by_then_starts_a_well_of_its_own(make_panel, fake_align, folder):
    """A drop is not placed until its pass has ended, and an undo may have taken the well away by then."""
    previous = qt_worker.set_synchronous(False)
    try:
        panel = make_panel()
        add(panel, _gray(folder / "P5_B1_DIC.tif"))
        add(panel, _gray(folder / "P5_B2_DIC.tif", seed=9))
        second = state(panel)["wells"][1]["id"]
        gui_flows.drop_files(panel.wells.block_of(second), [_stain(folder / "Later_Hoechst.tif")])
        panel.undo()
        settled(panel)
        assert [[c["name"] for c in w["channels"]] for w in state(panel)["wells"]] == [["DIC"], ["Hoechst"]]
    finally:
        qt_worker.set_synchronous(previous)


# --- what is typed while a file lands -----------------------------------------------------------------------------------------

def _typing_in(panel, name):
    field = panel.findChild(QLineEdit, name)
    gui_flows._scroll_into_view(field)
    field.setFocus()
    assert QApplication.focusWidget() is field
    return field


def test_a_group_landing_leaves_a_number_being_typed_alone(panel_with_b1, folder):
    """Max on its way to 30000 was committed as 300, and the rest of the number went to the canvas."""
    panel = panel_with_b1
    was = zm.resolved_contrast(state(panel), channel(panel, "Hoechst"))["max"]
    steps = panel._history.steps()[0]
    _make_active(panel)
    try:
        field = _typing_in(panel, "field_contrast_max")
        QTest.keyClicks(field, "300")
        add(panel, _gray(folder / "P5_C1_DIC.tif", seed=4))
        assert QApplication.focusWidget() is field and field.text().endswith("300")
        assert zm.resolved_contrast(state(panel), channel(panel, "Hoechst"))["max"] == was
        assert panel._history.steps()[0] == steps + 1            # the group, and nothing half typed with it
    finally:
        _make_active(None)


def test_a_group_landing_otherwise_gives_the_figure_the_keys(panel_with_b1, folder):
    panel = panel_with_b1
    _make_active(panel)
    try:
        panel.findChild(QAbstractButton, "btn_add_files").setFocus()
        add(panel, _gray(folder / "P5_C1_DIC.tif", seed=4))
        assert QApplication.focusWidget() is panel.canvas
    finally:
        _make_active(None)


@pytest.fixture
def parked_under_another_tab(panel_with_b1):
    """The panel under the app's own swapper with another tab on screen and the keys in a field of that tab, as when a reading
    lands while Herb types elsewhere (ZOOM_FIGURE.md item 8). The window is hidden and made active from code, since only then is
    there a real focus chain."""
    window = QMainWindow()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    window.resize(1400, 900)
    window.setCentralWidget(QWidget())                         # napari's canvas, stood in for
    other_tab = QWidget()
    field = QLineEdit(other_tab)
    field.setObjectName("field_of_another_tab")
    QVBoxLayout(other_tab).addWidget(field)
    swapper = CentralWidgetSwapper(window)
    window.show()
    swapper.show_override(panel_with_b1)                      # Zoom Figure pressed
    swapper.show_override(other_tab)                           # another tab pressed: the panel is parked under the hidden holder
    _make_active(window)
    field.setFocus()
    QApplication.processEvents()
    assert not panel_with_b1.isVisible() and QApplication.focusWidget() is field
    yield panel_with_b1, field
    _make_active(None)
    panel_with_b1.setParent(None)                              # make_panel's teardown closes it, so it has to outlive this window
    window.close()
    window.deleteLater()


def test_a_group_landing_while_another_tab_is_on_screen_takes_no_keys_from_it(parked_under_another_tab, folder):
    """A landing on the parked tab gave its invisible canvas the keys: letters typed on the other tab vanished, an arrow moved a
    box of the figure unseen, as an undo step and a recovery copy, and Ctrl+Z undid the figure."""
    panel, field = parked_under_another_tab
    chain, steps = state(panel)["wells"][0]["chain"], panel._history.steps()[0]
    add(panel, _gray(folder / "P5_C1_DIC.tif", seed=4))
    assert QApplication.focusWidget() is field
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClicks(QApplication.focusWidget(), "xyz")
    QApplication.processEvents()
    assert field.text() == "xyz"
    assert state(panel)["wells"][0]["chain"] == chain and panel._history.steps()[0] == steps + 1


# --- a long sentence stays in the room it has -----------------------------------------------------------------------------------

_LONG = "Exported P5_10_27_26_B1_Actin_Positive_Control_Merged_With_Hoechst_For_The_Committee_Meeting.png. " * 2


def test_a_long_done_message_leaves_the_panels_width_and_is_whole_in_its_tooltip(read_only_b1):
    """A label's width is its words, so 200 characters held a 1366 window at 1507 and redid the figure's height and pixels."""
    panel = read_only_b1
    QApplication.processEvents()
    width = panel.minimumSizeHint().width()
    panel.flash(_LONG)
    QApplication.processEvents()
    assert panel.minimumSizeHint().width() == width and panel.status_line.toolTip() == _LONG


def test_a_long_file_being_read_leaves_the_panels_width_and_is_whole_in_its_tooltip(make_panel, fake_align, folder, monkeypatch):
    previous = qt_worker.set_synchronous(False)
    reached, go_on = Event(), Event()
    path = _gray(folder / ("P5_B1_A_Very_Long_Name_Of_A_File_" * 3 + "DIC.tif"))

    def held(path, *, on_progress=None, should_stop=None, **options):
        on_progress(380 * 10 ** 6, 761 * 10 ** 6)
        reached.set()
        go_on.wait(30)
        return _REAL_SCAN(path, **options)

    monkeypatch.setattr(zoom_sources, "scan", held)
    try:
        panel = make_panel()
        panel.add_files([path])
        assert qt_wait.wait_for(reached.is_set, timeout_s=30)
        assert qt_wait.wait_for(lambda: panel.strip.isVisibleTo(panel), timeout_s=30)
        QApplication.processEvents()
        words = panel.strip.words
        assert os.path.basename(path) in words.toolTip() and words.minimumSizeHint().width() > 400
        assert panel.strip.minimumSizeHint().width() < words.minimumSizeHint().width()       # none of the words count
    finally:
        go_on.set()
        settled(panel)
        qt_worker.set_synchronous(previous)


# --- the figures folder, and what a picker is called ------------------------------------------------------------------------

@pytest.fixture
def experiment(tmp_path):
    folder = tmp_path / "Fake Experiment.rexp"
    folder.mkdir()
    (folder / "index.json").write_text("{}", encoding="utf-8")
    return folder


def test_a_cancelled_save_writes_nothing_to_the_experiment(make_panel, fake_align, b1_pair, experiment):
    """Only the figure's own file may be written under an experiment (spec 7.13), and a press that lands none has none."""
    asks = []
    panel = make_panel(experiment_folder=lambda: str(experiment), pick_save_path=lambda suggested: asks.append(suggested) or "")
    add(panel, *b1_pair)
    assert not panel.save_project()
    press(panel, "PNG")
    assert sorted(os.listdir(experiment)) == ["index.json"]
    assert all(os.path.dirname(asked) == str(experiment / "figures") for asked in asks) and len(asks) == 2


def test_a_real_picker_opens_in_the_figures_folder_and_a_cancel_takes_it_away(make_panel, fake_align, b1_pair, experiment, monkeypatch):
    """Qt falls back on the last folder for a start that is not there, so it has to be there while a picker is open."""
    seen = []
    monkeypatch.setattr(dialogs, "get_save_file", lambda _owner, _title, *, start_dir, name, filt: seen.append(os.path.isdir(start_dir)) or "")
    panel = add(make_panel(experiment_folder=lambda: str(experiment)), *b1_pair)
    assert not panel.save_project()
    press(panel, "PNG")
    assert seen == [True, True] and sorted(os.listdir(experiment)) == ["index.json"]


def test_a_save_and_an_export_make_the_figures_folder_when_a_file_lands(make_panel, fake_align, b1_pair, experiment):
    figures, answers = experiment / "figures", iter(["figure.zoomfigure.json", "figure.png"])
    panel = make_panel(experiment_folder=lambda: str(experiment), pick_save_path=lambda _suggested: str(figures / next(answers)))
    panel.apply(zo.set_panel_height, 48)
    add(panel, *b1_pair)
    assert panel.save_project() and (figures / "figure.zoomfigure.json").is_file()
    shutil.rmtree(figures)
    press(panel, "PNG")
    settled(panel)
    assert (figures / "figure.png").is_file()


def test_the_relink_picker_names_the_file_and_takes_one(make_panel, fake_align, b1_pair, folder, tmp_path, monkeypatch):
    moved, titles = tmp_path / "moved.tif", []
    shutil.copy2(b1_pair[1], moved)

    def asks(_owner, title, *, start_dir, filt):
        titles.append(title)
        return str(moved)

    monkeypatch.setattr(dialogs, "get_open_file", asks)
    panel = make_panel()
    add(panel, *b1_pair)
    _gone(panel, folder=folder)
    press(panel, "Relink")
    settled(panel)
    assert titles == [f"Choose Where {_HOECHST} Is Now"]
    assert channel(panel, "Hoechst")["file"]["path"] == str(moved) and not figure_status(state(panel)).not_ready


@pytest.mark.parametrize("make", [lambda folder: folder / "picture.png", lambda folder: folder / "a folder"], ids=["png", "folder"])
def test_what_is_there_and_no_tiff_says_so_and_not_that_it_is_gone(panel, folder, make):
    path = make(folder)
    if path.suffix:
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    else:
        path.mkdir()
    add(panel, str(path))
    assert f"{path.name} Is Not A TIFF, So It Was Not Added." in panel.messages() and not state(panel)["wells"]
    assert panel.jobs.engine.notes == []


def test_a_png_beside_a_stain_does_not_hold_the_stain_back(panel, folder):
    """It cannot be the gray file the stain belongs with, so there is nothing for the stain to wait for."""
    (folder / "P5_B1_Picture.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    add(panel, str(folder / "P5_B1_Picture.png"), _stain(folder / _HOECHST))
    assert channel(panel, "Hoechst") and "P5_B1_Picture.png Is Not A TIFF, So It Was Not Added." in panel.messages()


def test_a_file_that_is_no_tiff_is_said_once_since_it_never_reads_again(panel, folder, b1_pair):
    """A stray PNG's sentence was filed under its file until that file read again, which for a PNG is never, so one pick
    held a line of the pinned footer through every later add, undo and export until New."""
    png = folder / "01 P5_C2_5x_lyophilized.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    add(panel, str(png))
    assert any("Is Not A TIFF" in m for m in panel.messages())
    add(panel, *b1_pair)
    assert not any("Is Not A TIFF" in m for m in panel.messages()) and panel.jobs.engine.notes == []


def test_a_relink_to_a_file_that_is_no_tiff_says_so_and_keeps_the_channel(panel_with_b1, folder):
    """A PNG's sentence is its group's and is filed under nothing (the test above), so a relink's landing has to say it: with no
    file to place it returned in silence, and a person who picked a picture for Relink saw no word and no change."""
    panel = panel_with_b1
    png = folder / "P5_B1_Hoechst_picture.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(64))
    before = channel(panel, "Hoechst")["file"]["path"]
    panel.jobs.relink(channel(panel, "Hoechst")["id"], png)
    settled(panel)
    assert f"{png.name} Is Not A TIFF, So It Was Not Added." in panel.messages()
    assert channel(panel, "Hoechst")["file"]["path"] == before and panel.jobs.engine.notes == []


# --- pixels --------------------------------------------------------------------------------------------------------------

@pytest.fixture
def big_enough(monkeypatch):
    """A factor over 1 on these small files, so that the pyramid and the file's own pixels are not the same thing."""
    monkeypatch.setattr(zoom_sources, "_OVERVIEW_TARGET", 32)


def _quality(panel):
    return [row["quality"] for row in panel.panel_quality()]


def _figure_pixels(panel):
    """What the canvas draws, as RGB, and the panels' rectangles to look at it through."""
    image = panel.canvas.grab().toImage().convertToFormat(panel.canvas.grab().toImage().Format.Format_RGB888)
    h, w = image.height(), image.width()
    pixels = np.frombuffer(image.constBits(), np.uint8, h * image.bytesPerLine()).reshape(h, image.bytesPerLine())
    return pixels[:, :w * 3].reshape(h, w, 3).copy()


def test_a_figure_draws_the_stain_where_its_offset_puts_it(panel, fake_align, folder):
    """Hoechst only in one small square of its file: on panel 1 of Merged it must sit there plus the offset, in blue."""
    fake_align.answers[_HOECHST] = _aligned((30, 20))
    data = np.zeros((_H, _W, 3), np.uint16)
    data[10:20, 10:20, 2] = 60000
    tifffile.imwrite(folder / _HOECHST, data, photometric="rgb")
    tifffile.imwrite(folder / _DIC, np.full((_H, _W), 1000, np.uint16))
    add(panel, str(folder / _DIC), str(folder / _HOECHST))
    pixels = _figure_pixels(panel)
    p = next(r for r in panel.layout_rects() if r["level"] == 0)
    img = p["img"]
    sx, sy = img["w"] / _W, img["h"] / _H
    at = pixels[int(img["y"] + 35 * sy), int(img["x"] + 45 * sx)]
    elsewhere = pixels[int(img["y"] + 70 * sy), int(img["x"] + 100 * sx)]
    assert at[2] > 200 and at[2] > at[0] + 50 and elsewhere[2] == elsewhere[0]


def test_a_settled_panel_shows_exact_pixels_and_a_drag_shows_the_pyramid_first(big_enough, make_panel, fake_align, b1_pair):
    panel = make_panel()
    add(panel, *b1_pair)
    assert "exact" in _quality(panel) and "waiting" not in _quality(panel)
    x, y = _red_box_centre(panel)
    canvas, left = panel.canvas, Qt.MouseButton.LeftButton
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPointF(x, y), left, left)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPointF(x + 15, y + 15), Qt.MouseButton.NoButton, left)
    assert "waiting" in _quality(panel)                    # the boxes below moved, and nothing has read them yet
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, QPointF(x + 15, y + 15), left, Qt.MouseButton.NoButton)
    settled(panel)
    assert "waiting" not in _quality(panel)


def test_a_drag_out_and_back_still_gets_its_exact_pixels_though_it_makes_no_step(big_enough, make_panel, fake_align, b1_pair):
    panel = make_panel()
    add(panel, *b1_pair)
    steps = panel._history.steps()
    drag_box(panel, then_back=True)
    settled(panel)
    assert panel._history.steps() == steps and "waiting" not in _quality(panel)


def test_a_merged_panel_stays_on_the_pyramid_until_all_its_reads_are_exact(big_enough, make_panel, fake_align, b1_pair):
    panel = make_panel()
    add(panel, *b1_pair)
    pixels = panel.pixels
    p = next(p for p in panel._layout.panels if pixels.quality(p) == "exact")
    reads = zr.panel_reads(state(panel), p)
    assert len(reads) == 2
    pixels._exact.pop(reads[0])
    assert pixels.quality(p) == "waiting"


def test_the_engine_drops_a_refine_for_where_a_box_was(big_enough, make_panel, fake_align, b1_pair):
    previous = qt_worker.set_synchronous(False)
    try:
        panel = make_panel()
        add(panel, *b1_pair)
        drag_box(panel, 15, 15)
        panel.jobs.refine_now()
        panel.jobs.on_drag_started()
        assert not {k for k in panel.jobs.engine.status().keys if k[0] == "refine"}
    finally:
        qt_worker.set_synchronous(previous)


def test_several_rows_scroll_with_no_resize_loop_and_keep_their_width(make_panel, fake_align, folder):
    panel = make_panel()
    paths = []
    for i, label in enumerate(("A1", "A2", "A3", "A4", "A5", "A6")):
        paths.append(_gray(folder / f"{label}_DIC.tif", seed=i))
    add(panel, *paths)
    QApplication.processEvents()
    height = panel._layout.panel_h
    assert panel.canvas_area.verticalScrollBar().maximum() > 0
    calls = []
    real = panel.canvas.set_view
    panel.canvas.set_view = lambda *a: (calls.append(1), real(*a))[1]
    panel.resize(1200, 700)
    for _ in range(20):
        QApplication.processEvents()
    assert panel._layout.panel_h == height                 # only the height changed, and several rows scroll
    assert len(calls) == 0


def test_a_wider_window_gets_a_taller_figure_once(make_panel, fake_align, b1_pair):
    panel = make_panel()
    add(panel, *b1_pair)
    height = panel._layout.panel_h
    panel.resize(1500, 800)
    for _ in range(20):
        QApplication.processEvents()
    assert panel._layout.panel_h > height


# --- the hidden stain ----------------------------------------------------------------------------------------------------

def _bright_nuclei(folder):
    """A stain whose every stained pixel lands on bright DIC, so that Screen reads it as white."""
    tifffile.imwrite(folder / _DIC, np.full((_H, _W), 60000, np.uint16))
    data = np.zeros((_H, _W, 3), np.uint16)
    data[:, :, 2] = 60000
    tifffile.imwrite(folder / _HOECHST, data, photometric="rgb")
    return [str(folder / _DIC), str(folder / _HOECHST)]


def test_the_hidden_stain_says_so_in_amber_and_refuses_nothing(hidden_job, panel, folder):
    add(panel, *_bright_nuclei(folder))
    assert any("Reads As White" in line for line in amber_lines(panel))
    assert "Use Stain On Top" in visible_buttons(panel) and export_refusal(state(panel)) is None


def test_use_stain_on_top_ends_the_line_at_once(hidden_job, panel, folder):
    add(panel, *_bright_nuclei(folder))
    gui_flows.press(panel, "Use Stain On Top")
    assert state(panel)["blend"] == "on_top" and not any("Reads As White" in line for line in amber_lines(panel))
    settled(panel)
    assert "Use Stain On Top" not in visible_buttons(panel)


def test_a_hidden_stain_job_goes_when_the_state_moves(hidden_job, make_panel, fake_align, b1_pair):
    previous = qt_worker.set_synchronous(False)
    try:
        panel = make_panel()
        add(panel, *b1_pair)
        panel.jobs._start_hidden()
        key = panel.jobs._hidden_key
        assert key is not None
        drag_box(panel)
        assert key not in panel.jobs.engine.status().keys
    finally:
        qt_worker.set_synchronous(previous)


def test_a_stain_with_its_own_panel_is_not_judged(hidden_job, panel_with_b1):
    """Spec 7.7: the export-size read is the longest there is, and with its own panel in the figure nothing is hidden for good."""
    panel = panel_with_b1
    assert zoom_figure_panel.panels_to_judge(panel.state())
    panel.apply(lambda S: zm.set_table(S, show={"hoechst:stain:uint16": True}))
    assert not zoom_figure_panel.panels_to_judge(panel.state())


def test_nothing_is_judged_under_stain_on_top(hidden_job, panel_with_b1):
    """That blend hides no stain (``zoom_render.hidden_shares``), so the export-size read would be spent on a number the line
    would misname."""
    panel = panel_with_b1
    panel.apply(lambda S: zm.set_table(S, blend="on_top"))
    assert not zoom_figure_panel.panels_to_judge(panel.state())


def test_a_box_drag_reads_panel_one_again_for_no_hidden_share(hidden_job, panel_with_b1, monkeypatch):
    from raman.app import zoom_preview
    judged = []
    real = zoom_preview.zr.hidden_shares

    def counting(S, panels, reader):
        judged.append(panels[0]["level"])
        return real(S, panels, reader)

    monkeypatch.setattr(zoom_preview.zr, "hidden_shares", counting)
    drag_box(panel_with_b1)
    settled(panel_with_b1)
    assert judged and 0 not in judged


# --- the engine's sentences ----------------------------------------------------------------------------------------------

def test_a_stain_held_back_says_so_above_export(panel, folder):
    """Its group's other files are export-ready with the stain missing, so the sentence has to be in the pinned footer."""
    paths = [_gray(folder / _DIC), str(folder / "P5_B1_LaminB1_gone.tif"), _stain(folder / _HOECHST)]
    add(panel, *paths)
    held = [w.text() for w in panel.footer.findChildren(QLabel, "zoom_engine_note") if w.isVisibleTo(panel)]
    assert any("Was Not Added" in line and "Add Only The Files Still Missing" in line for line in held)
    assert export_refusal(state(panel)) is None


# --- keys ----------------------------------------------------------------------------------------------------------------

def _make_active(window):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        QApplication.setActiveWindow(window)


def test_every_button_gives_an_arrow_to_the_figure_and_keeps_focus(panel_with_b1):
    """A button takes an arrow to hand focus to its neighbour, before its parent is asked, so an unrouted one drops the nudge
    and moves focus to where the next Space would press it (contract section 23). Walked with every fold open, on a well opened
    and selected, so that nothing a section builds gets past it."""
    rows = census.arrow_walk(panel_with_b1)
    assert len(rows) >= 60
    assert not [row["name"] for row in rows if not (row["moved"] and row["kept_focus"])]


def test_a_name_field_keeps_its_ctrl_z_and_a_drop_passes_it(read_only_b1):
    """Text fields are not on the route (contract section 22), and a line edit would swallow a dropped path."""
    panel = read_only_b1
    panel.wells._actions.toggle_well("w1")
    field = panel.findChild(QLineEdit, "field_channel_name")
    assert not field.acceptDrops()


def test_the_frame_log_holds_the_real_scale_a_drag_and_keys_that_reach_the_panel(make_panel, fake_align, b1_pair, tmp_path,
                                                                                 monkeypatch):
    log = tmp_path / "frames.jsonl"
    monkeypatch.setenv("RAMAN_ZOOM_FRAMES", str(log))
    panel = make_panel()
    add(panel, *b1_pair)
    panel.canvas.grab()
    drag_box(panel)
    panel.canvas.grab()
    QApplication.sendEvent(panel, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F7, Qt.KeyboardModifier.NoModifier))
    panel.canvas.frames.flush()
    lines = [json.loads(line) for line in log.read_text(encoding="ascii").splitlines()]
    kinds = {line["kind"] for line in lines}
    assert {"start", "paint", "move", "key"} <= kinds
    assert next(line for line in lines if line["kind"] == "start")["dpr"] == panel.canvas.devicePixelRatioF()
    assert any(line.get("key") == "F7" for line in lines if line["kind"] == "key")


# --- what a line edits ---------------------------------------------------------------------------------------------------

def test_a_rename_that_moves_a_contrast_group_says_so(panel_with_b1):
    panel = panel_with_b1
    panel.wells._actions.rename_channel(channel(panel, "Hoechst")["id"], "Lamin")
    assert channel(panel, "Lamin")["contrast_key"].startswith("lamin:")
    assert "Lamin Now Has Its Own Contrast." in panel.messages()


def test_a_field_with_focus_keeps_what_is_being_typed(panel_with_b1):
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    field = panel.findChild(QLineEdit, "field_channel_name")
    _make_active(panel)
    try:
        field.setFocus()
        field.setText("Half Ty")
        panel.sync()
        assert field.text() == "Half Ty"
    finally:
        _make_active(None)


def test_a_swatch_changes_the_stain_and_the_picture(panel_with_b1):
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    block = panel.wells.block_of("w1")._channels[channel(panel, "Hoechst")["id"]]
    swatch = block.findChild(QAbstractButton, "swatch_red")
    before = _figure_pixels(panel)
    swatch.click()
    settled(panel)
    assert channel(panel, "Hoechst")["color"] == "Red"
    assert not np.array_equal(_figure_pixels(panel), before)


def test_role_words_are_the_models(panel_with_b1):
    panel = panel_with_b1
    assert channel(panel, "DIC")["role"] == zc.ROLE_GRAY
    panel.wells._actions.set_role(channel(panel, "Hoechst")["id"], zc.ROLE_GRAY)
    assert any("Cannot Be Its Bright Field Or DIC" in m for m in panel.messages())


# --- the plan's: scale, outline, Preview Size --------------------------------------------------------------------------------

def type_scale(panel, value):
    panel.folds["Scale Bar"].set_open(True)
    field = panel.findChild(QLineEdit, "field_pixel_size")
    gui_flows.type_text(field, str(value))
    QTest.keyClick(field, Qt.Key.Key_Return)
    QApplication.processEvents()


def scale_line(panel):
    return next(w.text() for w in panel.footer.findChildren(QLabel) if w.isVisibleTo(panel) and w.text().startswith("Scale:"))


def label_outline(panel):
    S = state(panel)
    op = next(op for op in zg.figure_ops(zm.figure_state(S), zm.figure_layout(S)) if op.get("role") == "label")
    return "outline" in op


def test_a_typed_scale_reaches_nothing_else(make_panel, fake_align, b1_pair):
    """Spec 7.9. The app's real state, a real recovery folder and the config the panel was given: none hears of it, and the
    figure does."""
    app_state, cfg = AppState(), {"pixel_size_um": 0.363}
    panel = add(make_panel(selected_well=lambda: app_state.get("active_well_id"), cfg=cfg), *b1_pair)
    type_scale(panel, 0.58912)
    assert state(panel)["wells"][0]["scale"]["um_per_px"] == 0.58912
    assert "0.58912" not in repr(dict(app_state)) and cfg == {"pixel_size_um": 0.363}


def test_outline_is_on_for_a_new_stain_figure_and_off_for_gray(read_only_b1, make_panel, fake_align, folder):
    panel_gray = add(make_panel(), _gray(folder / "P5_C1_DIC.tif"))
    assert label_outline(read_only_b1) and not label_outline(panel_gray)


def test_preview_size_export_pixels_scrolls_the_canvas(panel_with_b1):
    panel = panel_with_b1
    fit = panel.layout_rects()[0]["img"]["h"]
    panel.folds["Export Options"].set_open(True)
    gui_flows.select_combo(panel.findChild(QComboBox, "cmb_preview_size"), "Export Pixels")
    QApplication.processEvents()
    settled(panel)
    export_height = state(panel)["export"]["panelH"]
    assert fit < panel.layout_rects()[0]["img"]["h"] == export_height
    assert panel.canvas_area.horizontalScrollBar().maximum() > 0
    panel.canvas.grab()
    assert panel.canvas._frame.height() >= export_height
    gui_flows.select_combo(panel.findChild(QComboBox, "cmb_preview_size"), "Fit Window")
    QApplication.processEvents()
    assert panel.layout_rects()[0]["img"]["h"] == fit and panel.canvas_area.horizontalScrollBar().maximum() == 0


def test_the_export_check_names_a_typed_scale_with_its_field_size(panel_with_b1):
    type_scale(panel_with_b1, 0.5)
    assert "Typed" in scale_line(panel_with_b1) and "mm" in scale_line(panel_with_b1)


def test_no_recovery_copy_is_written_for_an_empty_figure(panel_with_b1):
    before = len(zp.recovery_candidates())
    press(panel_with_b1, "New")
    assert len(zp.recovery_candidates()) == before


# --- the plan's: the census and the fold ---------------------------------------------------------------------------------------

_WALKED = {}


@pytest.fixture
def walked(panel_with_b1, tmp_path):
    """One walk for the tests that read it, since it is the suite's longest thing, on panels of 48 px, since what it asks is who
    is told what. Returns the rows, the report, and whether the figure came back as it was."""
    if not _WALKED:
        panel_with_b1.apply(zo.set_panel_height, 48)
        settled(panel_with_b1)
        before = panel_with_b1.state_json()
        rows = census.walk(panel_with_b1, tmp_path / "census")
        report = json.loads((tmp_path / "census" / "controls.json").read_text(encoding="utf-8"))
        _WALKED.update(rows=rows, report=report, came_back=panel_with_b1.state_json() == before)
    return _WALKED


def test_every_control_does_something(walked):
    rows = walked["rows"]
    assert not [r for r in rows if not r["changed"] and r["name"] not in census.NO_CHANGE_ALLOWED]
    assert not [(r["name"], r["problems"]) for r in rows if r["problems"]] and walked["came_back"]
    assert all(where != "Nowhere" for where in walked["report"]["not_walked"].values()), walked["report"]["not_walked"]


def test_labels_follow_house_rules(walked):
    for r in walked["rows"]:
        assert census.is_title_case(r["text"]) and "..." not in r["text"] and r["tooltip"]
    assert not walked["report"]["bad_words"] and not walked["report"]["order_problems"]


@pytest.fixture
def panel_with_nine_wells(make_panel, fake_align, folder):
    """At the smallest of the audit's window sizes, whose fold is the one that can be missed."""
    panel = make_panel()
    panel.resize(1366, 768)
    add(panel, *[path for row in "ABC" for column in "123" for path in (_gray(folder / f"P5_{row}{column}_DIC.tif"),
                                                                        _stain(folder / f"P5_{row}{column}_Hoechst.tif"))])
    assert len(state(panel)["wells"]) == 9
    return panel


def test_nine_wells_keep_export_and_the_table_above_the_fold(panel_with_nine_wells):
    rows = {r["name"]: r for r in placement.audit(panel_with_nine_wells)}
    for name in ("btn_export_tiff", "table_show", "cmb_blend"):
        assert not rows[name]["below_fold"] and rows[name]["reachable"]
