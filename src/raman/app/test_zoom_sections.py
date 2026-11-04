"""The sidebar below the wells, on small files through the real pass, as ``test_zoom_figure_panel`` has them: the table, the folds
and the export's footer, pressed and typed into in a hidden window. A control is held to the document it changed and the words
it owes. What each operation does is ``test_zoom_ops``'s, so what is checked here is that a hand gets there and comes back."""
import time
import zipfile

import numpy as np
import pytest
import tifffile
from qtpy.QtCore import QEvent, Qt
from qtpy.QtGui import QColor, QKeyEvent
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QWidget

from raman.app import dialogs, gui_flows, zoom_export, zoom_figure_export
from raman.app.test_zoom_figure_panel import (_DIC, _HOECHST, _a_folder_of_its_own, _app, _bright_nuclei, _figure_pixels,  # noqa: F401
                                              _gray, _make_active, _no_hidden_stain_unless_asked, _overlay, _refused, _stain,
                                              add, amber_lines, b1_pair, channel, drag_box, fake_align, folder, hidden_job,
                                              make_panel, panel, panel_with_b1, press, settled, state, visible_buttons)
from raman.app.zoom_sections import NumberField
from raman.core import qt_wait, qt_worker
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo

_HOECHST_KIND = "hoechst:stain:uint16"


def type_number(panel, name, text):
    """As a hand does it: the field's own keys, then Return."""
    field = panel.findChild(QLineEdit, name)
    assert field is not None, name
    gui_flows.type_text(field, text)
    QTest.keyClick(field, Qt.Key.Key_Return)
    QApplication.processEvents()
    return field


def choose(panel, name, words):
    gui_flows.select_combo(panel.findChild(QComboBox, name), words)
    QApplication.processEvents()


def named(panel, name, cls=QAbstractButton):
    widget = panel.findChild(cls, name)
    assert widget is not None, name
    return widget


def well(panel, index=0):
    return state(panel)["wells"][index]


def resolved(panel, name):
    S = state(panel)
    return zm.resolved_contrast(S, next(c for w in S["wells"] for c in w["channels"] if c["name"] == name))


def steps(panel):
    return panel._history.steps()[0]


def open_fold(panel, title):
    panel.folds[title].set_open(True)
    QApplication.processEvents()


@pytest.fixture
def two_wells(panel, folder):
    """B1 and B2, each a DIC and a Hoechst, with different stain files, so that a shared range is a real claim."""
    return add(panel, _gray(folder / "P5_B1_DIC.tif"), _stain(folder / "P5_B1_Hoechst.tif", seed=2),
               _gray(folder / "P5_B2_DIC.tif", seed=5), _stain(folder / "P5_B2_Hoechst.tif", seed=9))


# --- the export -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def export_to(tmp_path):
    """Where the next export lands, and the suggestions the picker was given."""
    class Picker:
        def __init__(self):
            self.path = tmp_path / "out"
            self.path.mkdir()
            self.suggested = []
            self.answer = None

        def __call__(self, suggested):
            self.suggested.append(suggested)
            return self.answer
    return Picker()


def small(panel):
    """Panels of 48 px, since what is being checked is who is told what, and 1200 px of a 96 px file is only time."""
    panel.apply(zo.set_panel_height, 48)
    return settled(panel)


@pytest.fixture
def exporting_panel(make_panel, fake_align, b1_pair, export_to):
    panel = make_panel(pick_save_path=export_to)
    return small(add(panel, *b1_pair))


def test_export_tiff_lands_says_when_and_a_later_edit_says_changed(exporting_panel, export_to):
    panel = exporting_panel
    export_to.answer = str(export_to.path / "figure.tif")
    press(panel, "Export TIFF")
    settled(panel)
    assert (export_to.path / "figure.tif").is_file() and not panel.footer.progress.isVisibleTo(panel)
    words = named(panel, "zoom_last_export_words", QLabel)
    assert words.text().startswith("Last Export ") and "Changed" not in words.text()
    assert any(m.startswith("Exported figure.tif. ") and "Scale: None On 1 Well" in m for m in panel.messages())
    assert zcap.read_record(str(export_to.path / "figure.tif"))["id"] == zcap._record_id(state(panel), zm.panels(state(panel)))
    assert panel.is_unsaved()                                   # an export does not mark a figure saved
    drag_box(panel)
    assert words.text().endswith(", Changed Since")


@pytest.mark.parametrize("label, name", [("PNG", "figure.png"), ("SVG", "figure.svg")])
def test_png_and_svg_land_with_their_records(exporting_panel, export_to, label, name):
    export_to.answer = str(export_to.path / name)
    press(exporting_panel, label)
    settled(exporting_panel)
    assert zcap.read_record(str(export_to.path / name)) is not None


def test_a_name_with_no_suffix_gets_the_formats_and_the_picker_is_offered_a_free_one(exporting_panel, export_to):
    panel = exporting_panel
    export_to.answer = str(export_to.path / "plain")
    press(panel, "PNG")
    settled(panel)
    assert (export_to.path / "plain.png").is_file()
    export_to.answer = None
    press(panel, "PNG")
    assert export_to.suggested[-1].endswith("ZoomFigure_B1.png") and export_to.path.as_posix() in export_to.suggested[-1].replace("\\", "/")


def test_cancelling_the_picker_exports_nothing(exporting_panel, export_to):
    press(exporting_panel, "Export TIFF")
    assert export_to.suggested and not list(export_to.path.iterdir()) and not exporting_panel.footer.last.isVisibleTo(exporting_panel)


def test_a_refused_figure_says_so_and_asks_for_no_path(make_panel, fake_align, b1_pair, export_to):
    fake_align.answers[_HOECHST] = _refused()
    panel = add(make_panel(pick_save_path=export_to), *b1_pair)
    press(panel, "Export TIFF")
    assert not export_to.suggested and any(m.startswith("Not Ready: B1 Alignment") for m in panel.messages())


def test_an_empty_figure_says_so(make_panel, fake_align, export_to):
    panel = make_panel(pick_save_path=export_to)
    press(panel, "Export TIFF")
    assert not export_to.suggested and zm.NOTHING_TO_EXPORT in panel.messages()


def test_a_source_of_the_figure_is_refused_as_the_target(make_panel, fake_align, b1_pair, export_to):
    panel = add(make_panel(pick_save_path=export_to), *b1_pair)
    export_to.answer = b1_pair[0]
    before = open(b1_pair[0], "rb").read()
    press(panel, "Export TIFF")
    settled(panel)
    assert any("Is A Source Of This Figure" in m for m in panel.messages()) and open(b1_pair[0], "rb").read() == before


def test_show_in_folder_reveals_what_landed(exporting_panel, export_to, monkeypatch):
    shown = []
    monkeypatch.setattr(zoom_figure_export._tc, "reveal_in_file_manager", shown.append)
    export_to.answer = str(export_to.path / "figure.png")
    press(exporting_panel, "PNG")
    settled(exporting_panel)
    press(exporting_panel, "Show In Folder")
    assert shown == [str(export_to.path / "figure.png")]


def test_copy_caption_copies_the_legend(panel_with_b1):
    panel = panel_with_b1
    with gui_flows.ClipboardGuard() as clipboard:
        press(panel, "Copy Caption")
    S = state(panel)
    assert clipboard.texts == [zcap.legend(S)] and "Caption Copied" in panel.messages()


def test_an_export_uses_what_was_there_at_the_press_and_keys_wait_for_it(make_panel, fake_align, b1_pair, export_to, monkeypatch):
    """A real thread and a real cancel. Nothing lands, nothing stays behind, and the figure can be edited again after."""
    panel = small(add(make_panel(pick_save_path=export_to), *b1_pair))
    target = export_to.path / "cancelled.tif"
    export_to.answer = str(target)
    started, real = [], zoom_export.export_figure

    def held(snapshot, path, fmt, *, on_progress=None, should_stop=None, dpi=None):
        started.append(snapshot)
        end = time.monotonic() + 20
        while not should_stop() and time.monotonic() < end:
            time.sleep(0.005)
        return real(snapshot, path, fmt, on_progress=on_progress, should_stop=should_stop, dpi=dpi)

    monkeypatch.setattr(zoom_export, "export_figure", held)
    was = qt_worker.set_synchronous(False)
    try:
        chain = well(panel)["chain"]
        press(panel, "Export TIFF")
        assert qt_wait.wait_for(lambda: bool(started), timeout_s=20)
        assert panel.canvas.paused and panel.footer.progress.isVisibleTo(panel)
        assert not panel.side_area.isEnabled() and not panel.footer.tiff.isEnabled()
        drag_box(panel)
        assert well(panel)["chain"] == chain and started[0]["wells"][0]["chain"] == chain
        press(panel, "Cancel Export")
        assert qt_wait.wait_for(panel.jobs.engine.idle, timeout_s=20)
        QApplication.processEvents()
        assert "Export Cancelled. No File Was Saved." in panel.messages()
        assert not target.exists() and not [p for p in export_to.path.iterdir()]
        assert not panel.canvas.paused and panel.side_area.isEnabled() and panel.footer.tiff.isEnabled()
    finally:
        qt_worker.set_synchronous(was)


def test_a_failure_while_the_tab_is_hidden_raises_a_dialog(make_panel, fake_align, b1_pair, export_to, monkeypatch):
    panel = add(make_panel(pick_save_path=export_to), *b1_pair)
    export_to.answer = str(export_to.path / "x.tif")
    said = []
    monkeypatch.setattr(dialogs, "error", lambda _owner, text: said.append(text))

    def broke(*_a, **_k):
        raise zm.Refused("The Disk Is Full.")

    monkeypatch.setattr(zoom_export, "export_figure", broke)
    panel.exports.press("tiff")
    assert not said and "The Disk Is Full." in panel.messages()
    panel.hide()
    panel.exports.press("tiff")
    assert said == ["The Disk Is Full."]
    panel.show()


def test_a_bug_in_an_export_is_a_sentence_and_the_tab_comes_back(exporting_panel, export_to, monkeypatch):
    panel = exporting_panel
    export_to.answer = str(export_to.path / "x.tif")

    def broke(*_a, **_k):
        raise RuntimeError("a bug")

    monkeypatch.setattr(zoom_export, "export_figure", broke)
    panel.exports.press("tiff")
    assert any("The Export Failed" in m for m in panel.messages())
    assert not panel.canvas.paused and panel.header.isEnabled()


def test_an_exports_hidden_number_is_the_one_shown_after_it(hidden_job, make_panel, fake_align, folder, export_to):
    """The low-priority job reads the same thing at the same size, so what the file found takes its place at once."""
    panel = small(add(make_panel(pick_save_path=export_to), *_bright_nuclei(folder)))
    shown = panel.jobs.hidden_now(state(panel)["blend"])
    assert shown
    panel.jobs._hidden = {}                     # as if the job had not landed
    export_to.answer = str(export_to.path / "x.png")
    press(panel, "PNG")
    settled(panel)
    now = panel.jobs.hidden_now(state(panel)["blend"])
    assert now.keys() == shown.keys() and all(abs(now[k] - shown[k]) < 0.05 for k in now)
    assert any("Reads As White In A Merged Panel" in m for m in panel.messages())


def test_an_exports_hidden_number_is_dropped_if_the_figure_has_moved_on(hidden_job, make_panel, fake_align, folder, export_to,
                                                                        monkeypatch):
    panel = small(add(make_panel(pick_save_path=export_to), *_bright_nuclei(folder)))
    export_to.answer = str(export_to.path / "x.png")
    real = zoom_export.export_figure

    def edits_first(snapshot, path, fmt, **kw):
        result = real(snapshot, path, fmt, **kw)
        panel._S = {**panel._S, "blend": "on_top"}
        return result

    monkeypatch.setattr(zoom_export, "export_figure", edits_first)
    before = panel.jobs._hidden
    press(panel, "PNG")
    assert panel.jobs._hidden == before


def test_the_footer_says_nothing_to_copy_on_an_empty_tab(make_panel):
    panel = make_panel()
    assert "Copy Caption" not in visible_buttons(panel) and not named(panel, "zoom_printed_size", QLabel).isVisibleTo(panel)


def test_the_printed_size_is_the_exports_own_words(panel_with_b1):
    panel = panel_with_b1
    assert named(panel, "zoom_printed_size", QLabel).text() == zoom_export.printed_size(state(panel))["words"]


# --- what a section owes the panel ----------------------------------------------------------------------------------------

def test_every_control_has_a_name_and_a_tooltip(panel_with_b1):
    """A plan rule, held where it is cheap. Qt's own parts of a composite control have no name, and are not ours."""
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    for title in panel.folds:
        open_fold(panel, title)
    missing = []
    for widget in (*panel.findChildren(QAbstractButton), *panel.findChildren(QLineEdit), *panel.findChildren(QComboBox)):
        if widget.objectName().startswith("qt_") or isinstance(widget.parent(), QComboBox):
            continue
        if not widget.objectName() or not widget.toolTip():
            missing.append((type(widget).__name__, widget.objectName(), widget.text() if hasattr(widget, "text") else ""))
    assert not missing


def test_well_moved_up_is_a_row_up(panel_with_b1, folder):
    panel = panel_with_b1
    add(panel, _gray(folder / "P5_B2_DIC.tif", seed=4))
    second = well(panel, 1)["id"]
    panel.wells._actions.toggle_well(second)
    panel.select_well(second)
    button = panel.wells.block_of(second).findChild(QAbstractButton, "btn_move_well_up")
    button.click()
    assert [w["label"] for w in state(panel)["wells"]] == ["B2", "B1"]
