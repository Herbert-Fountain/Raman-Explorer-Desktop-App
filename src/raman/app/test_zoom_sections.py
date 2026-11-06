"""The sidebar below the wells, on small files through the real pass, as ``test_zoom_figure_panel`` has them: the table, the folds
and the export's footer, pressed and typed into in a hidden window. A control is held to the document it changed and the words
it owes. What each operation does is ``test_zoom_ops``'s, so what is checked here is that a hand gets there and comes back."""
import time
import zipfile
from contextlib import contextmanager
from threading import Event

import numpy as np
import pytest
import tifffile
from qtpy.QtCore import QEvent, QPoint, QPointF, Qt
from qtpy.QtGui import QColor, QKeyEvent, QWheelEvent
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QWidget

from raman.app import dialogs, gui_flows, zoom_export, zoom_figure_export, zoom_figure_files, zoom_preview, zoom_sections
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


@contextmanager
def under_the_apps_theme(panel, qss):
    """``qss`` in force over the panel from above it, as napari's theme is in the real window: on a window the panel is put inside, and
    not on the application. Qt merges a window's stylesheet into its descendants' by the one cascade, and the panel's own sheet wins a
    conflict over either, so what this holds is what the app's theme would show. The difference is the cost: the application's sheet
    re-polishes every widget alive in the process, which in the full suite is whatever thousands earlier modules left behind, and each of
    these two tests sat in that for over 400 s, where a window's sheet reaches this panel's few hundred and takes the same time anywhere."""
    window = QWidget()
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    window.setStyleSheet(qss)
    window.resize(panel.size())
    size = panel.size()
    panel.setParent(window)
    panel.setGeometry(0, 0, size.width(), size.height())
    window.show()
    panel.show()
    QApplication.processEvents()
    try:
        yield
    finally:
        panel.setParent(None)                    # a top-level window again, hidden, as make_panel made it and will end it
        panel.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        panel.resize(size)
        panel.show()
        window.deleteLater()
        QApplication.processEvents()


def test_the_apps_theme_puts_no_tint_behind_the_sidebar(panel_with_b1):
    """napari's light theme gives every plain QWidget and QFrame a background, which read as bands across the sidebar in the real
    window, and the approved mock has one color there. The same rule, from above the panel, with nothing of napari's."""
    panel = panel_with_b1
    for fold in panel.folds.values():
        fold.set_open(True)
    panel.wells._actions.toggle_well("w1")
    tint = QColor("#EFEBE9")
    with under_the_apps_theme(panel, f"QWidget {{ background-color: {tint.name()}; }}"):
        picture = panel.side_area.widget().grab().toImage()
    assert not [(x, y) for y in range(0, picture.height(), 3) for x in range(0, picture.width(), 3) if picture.pixelColor(x, y) == tint]


def test_a_wells_label_is_whole_on_its_line_under_the_apps_theme(panel_with_b1):
    """Seen in the real window's picture: B1 read B', because napari's theme gives a label a margin that its cap did not count."""
    panel = panel_with_b1
    with under_the_apps_theme(panel, "QLabel { margin: 1px; }"):
        panel.sync()
        QApplication.processEvents()
        label = panel.findChild(QLabel, "zoom_well_label")
        assert label.contentsRect().width() >= label.fontMetrics().horizontalAdvance(label.text()) > 0


def test_align_again_with_the_same_answer_says_what_it_found(panel_with_b1):
    """The census read Hoechst Was Not Moved, and then nothing, on a re-run that had no refusal to report."""
    panel = panel_with_b1
    panel.wells._actions.align_again(channel(panel, "Hoechst")["id"])
    settled(panel)
    assert "Hoechst Measured Again: The Same 29, 23 Px." in panel.messages()


def test_a_refused_re_run_still_says_why(panel_with_b1, fake_align):
    panel = panel_with_b1
    fake_align.answers[_HOECHST] = _refused()
    panel.wells._actions.align_again(channel(panel, "Hoechst")["id"])
    settled(panel)
    assert "Hoechst Was Not Moved: 5 Of 12 Agreed." in panel.messages()


def test_a_refused_re_run_gives_the_aligners_own_reason_in_the_pages_words(panel_with_b1, fake_align):
    """The aligner writes a lower-case clause. A stand-in's Title Case reason hid that from the census."""
    panel = panel_with_b1
    fake_align.answers[_HOECHST] = {**_refused(), "reason": "only 5 of 12 matchable image regions agreed on one shift (need 8), "
                                                            "so the match is not trustworthy"}
    panel.wells._actions.align_again(channel(panel, "Hoechst")["id"])
    settled(panel)
    assert ("Hoechst Was Not Moved: Only 5 Of 12 Matchable Image Regions Agreed On One Shift (Need 8), So The Match Is Not "
            "Trustworthy.") in panel.messages()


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
    assert words.text().startswith("Last Export ") and "figure.tif" in words.toolTip()
    assert any(m.startswith("Exported figure.tif. ") and "Scale: None On 1 Well" in m for m in panel.messages())
    assert zcap.read_record(str(export_to.path / "figure.tif"))["id"] == zcap._record_id(state(panel), zm.panels(state(panel)))
    assert panel.is_unsaved()                                   # an export does not mark a figure saved
    drag_box(panel)
    assert words.text().endswith(", Changed Since")


def test_new_and_open_forget_the_last_export_since_its_figure_has_gone(exporting_panel, export_to, tmp_path):
    """After New the footer read Last Export 13:46, Changed Since over an empty figure, and after Open it read Last Export of a
    figure the session had only opened, with Show In Folder beside it."""
    panel = exporting_panel
    export_to.answer = str(export_to.path / "figure.tif")
    press(panel, "Export TIFF")
    settled(panel)
    assert panel.footer.last.isVisibleTo(panel)
    panel.files._pick_save_path = lambda _suggested: str(tmp_path / "a.zoomfigure.json")
    assert panel.save_project()
    press(panel, "New")
    assert not panel.footer.last.isVisibleTo(panel) and panel.exports.view().last_time == ""
    assert panel.open_path(tmp_path / "a.zoomfigure.json")
    settled(panel)
    assert not panel.footer.last.isVisibleTo(panel) and "Show In Folder" not in visible_buttons(panel)


@pytest.mark.parametrize("label, name", [("PNG", "figure.png"), ("SVG", "figure.svg")])
def test_png_and_svg_land_with_their_records(exporting_panel, export_to, label, name):
    export_to.answer = str(export_to.path / name)
    press(exporting_panel, label)
    settled(exporting_panel)
    assert zcap.read_record(str(export_to.path / name)) is not None


@pytest.mark.parametrize("room, on_the_line", [(100000, True), (0, False)])
def test_the_files_name_is_on_the_line_when_it_fits_and_always_in_its_tooltip(exporting_panel, export_to, monkeypatch, room, on_the_line):
    """By the room, since a name is never cut with an ellipsis. Offscreen's letters are boxes, so the room is set here."""
    monkeypatch.setattr(zoom_sections, "_LAST_LINE_W", room)
    panel = exporting_panel
    export_to.answer = str(export_to.path / "named.png")
    press(panel, "PNG")
    settled(panel)
    words = named(panel, "zoom_last_export_words", QLabel)
    assert words.text().endswith(", named.png") is on_the_line and "named.png" in words.toolTip()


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
    panel.jobs._hidden, panel.jobs._hidden_blend = {}, None     # as if the job had not landed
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
    panel.jobs._hidden = {"what the job last said": 0.5}
    press(panel, "PNG")
    assert panel.jobs._hidden == {"what the job last said": 0.5}


def test_a_gamma_beside_a_hidden_stain_is_in_the_export_check_and_the_hidden_line_on_the_page(exporting_panel, export_to):
    """Spec 7.2 and 7.8. Real P4 F1 with Gamma 1.5 said neither on the page nor in the done message that it had one."""
    panel = exporting_panel
    type_number(panel, "field_contrast_gamma", "1.5")
    wells = state(panel)["wells"]
    hidden = "B1: Up To 40% Of Hoechst Reads As White In A Merged Panel"
    panel.jobs.take_hidden({(wells[0]["id"], _HOECHST_KIND): 0.4}, state(panel)["blend"])
    check = [w.text() for w in panel.footer.findChildren(QLabel) if w.objectName().startswith("zoom_check_line") and w.isVisibleTo(panel)]
    assert check[2].startswith("Contrast: Hoechst") and check[2].endswith("Gamma 1.5")
    assert [w.text() for w in panel.notes.findChildren(QLabel, "zoom_note") if w.isVisibleTo(panel) and w.text()] == [hidden]
    assert "Use Stain On Top" in visible_buttons(panel)
    S = state(panel)
    legend = zcap.legend(S, hidden=panel.jobs.hidden_now(S["blend"]))
    assert "Gamma 1.5" in legend and "Reads As White" in legend
    done = panel.exports  # what the done message says of a file, from its own hidden number
    assert hidden in done._done_words(zm.figure_status(S, hidden=panel.jobs.hidden_now(S["blend"])))
    assert "Gamma 1.5" in done._done_words(zm.figure_status(S, hidden=panel.jobs.hidden_now(S["blend"])))


def test_an_export_carries_the_figure_as_it_was_at_the_press(hidden_job, make_panel, fake_align, folder, export_to, monkeypatch):
    """Spec 7.10. Use Stain On Top stays enabled during an export, so a snapshot taken any later than the press would have it."""
    panel = small(add(make_panel(pick_save_path=export_to), *_bright_nuclei(folder)))
    target = export_to.path / "at_the_press.png"
    export_to.answer = str(target)
    reached, go_on = Event(), Event()
    engine = panel.jobs.engine
    real = engine.export

    def held_export(work, **callbacks):
        def held(should_stop, report):
            reached.set()
            go_on.wait(30)
            return work(should_stop, report)
        return real(held, **callbacks)

    monkeypatch.setattr(engine, "export", held_export)
    was = qt_worker.set_synchronous(False)
    try:
        press(panel, "PNG")
        assert qt_wait.wait_for(reached.is_set, timeout_s=20)
        press(panel, "Use Stain On Top")
        assert state(panel)["blend"] == "on_top"
        go_on.set()
        settled(panel)
        assert zcap.read_record(str(target))["blend"]["name"] == "screen"
    finally:
        go_on.set()
        qt_worker.set_synchronous(was)


def test_use_stain_on_top_is_not_offered_when_blend_is_already_stain_on_top(panel_with_b1):
    """The button looked only at the hidden line and not at the blend in force, so the press changed nothing."""
    panel = panel_with_b1
    panel.commit(zm.set_table(state(panel), blend="on_top"))
    panel.jobs.take_hidden({(well(panel)["id"], _HOECHST_KIND): 0.82}, "on_top")
    assert panel._status.hidden_wells and "Use Stain On Top" not in visible_buttons(panel)


def test_a_hidden_stain_on_several_wells_is_one_line_on_the_page(panel_with_b1, folder):
    panel = panel_with_b1
    add(panel, _gray(folder / "P5_B2_DIC.tif", seed=4), _stain(folder / "P5_B2_Hoechst.tif", seed=6))
    wells = state(panel)["wells"]
    panel.jobs.take_hidden({(wells[0]["id"], _HOECHST_KIND): 0.2, (wells[1]["id"], _HOECHST_KIND): 0.3}, state(panel)["blend"])
    notes = [w.text() for w in panel.notes.findChildren(QLabel, "zoom_note") if w.isVisibleTo(panel) and w.text()]
    assert notes == ["B1, B2: Up To 30% Of Hoechst Reads As White In A Merged Panel"]


def test_the_footer_says_nothing_to_copy_on_an_empty_tab(make_panel):
    panel = make_panel()
    assert "Copy Caption" not in visible_buttons(panel) and not named(panel, "zoom_printed_size", QLabel).isVisibleTo(panel)


def test_the_printed_size_is_the_exports_own_words(panel_with_b1):
    panel = panel_with_b1
    assert named(panel, "zoom_printed_size", QLabel).text() == zoom_export.printed_size(state(panel))["words"]


# --- what a section owes the panel ----------------------------------------------------------------------------------------

def test_a_folds_header_goes_amber_with_the_line_it_states(panel_with_b1):
    """Spec 7.2: a folded section still gives the answer, and that includes whether to worry."""
    panel = panel_with_b1
    header = named(panel, "zoom_fold_state_contrast", QLabel)
    assert not header.property("amber") and header.property("muted")
    type_number(panel, "field_contrast_gamma", "1.5")
    assert header.property("amber") and not header.property("muted")


def test_a_shared_stains_header_goes_amber_too(two_wells):
    """It says Hoechst 1 To 65535, Shared By 2, where the Export Check says Same In All Wells."""
    panel = two_wells
    type_number(panel, "field_contrast_gamma", "1.5")
    assert named(panel, "zoom_fold_state_contrast", QLabel).text().endswith("Shared By 2")
    assert named(panel, "zoom_fold_state_contrast", QLabel).property("amber")


def test_a_press_on_merged_leaves_the_tab_where_it_was(panel_with_b1):
    """Spec 7.2: Merged has no one channel to pick, and the last one in hand stays in hand."""
    panel = panel_with_b1
    panel.canvas.channel_selected.emit(zc.ROLE_GRAY)
    panel.canvas.channel_selected.emit(None)
    assert _contrast_on(panel)["name"] == "DIC"


def test_a_fold_stays_as_a_hand_left_it_across_runs(make_panel, fake_align):
    """Spec 7.2. A fold no hand has touched opens with a figure or not, as the mock does, and one a hand has stays."""
    first = make_panel()
    assert not first.folds["Boxes"].body.isVisibleTo(first)
    first.folds["Style"].button.click()
    first.folds["Contrast"].button.click()
    assert first.folds["Style"].body.isVisibleTo(first)
    second = make_panel()
    assert second.folds["Style"].body.isVisibleTo(second)
    assert not second.folds["Scale Bar"].body.isVisibleTo(second)
    second.sync()
    assert second.folds["Style"].body.isVisibleTo(second)


def test_a_fold_that_cannot_be_remembered_still_opens(make_panel, fake_align, monkeypatch):
    panel = make_panel()

    def refuse(_folds):
        raise PermissionError("no")

    monkeypatch.setattr(zoom_figure_files.zp, "remember_folds", refuse)
    panel.folds["Style"].button.click()
    assert panel.folds["Style"].body.isVisibleTo(panel)


def test_a_tab_made_when_a_well_is_selected_is_on_the_key_route_at_once(panel_with_b1, folder):
    """A press on a row makes the other well's tabs with no edit, and an arrow on one must reach the figure all the same."""
    panel = panel_with_b1
    add(panel, _gray(folder / "P5_C1_DIC.tif", seed=4), _stain(folder / "P5_C1_LaminB1.tif", seed=6))
    panel.select_well("w1")
    panel.select_well(well(panel, 1)["id"])
    tab = next(b for b in panel.findChildren(QAbstractButton, "btn_contrast_tab") if b.text() == "LaminB1")
    panel.canvas.set_selection(1, 1)
    QApplication.processEvents()      # a widget a layout has just taken in shows on the next pass of the loop
    _make_active(panel)
    try:
        tab.setFocus()
        before = well(panel, 1)["chain"]
        QApplication.sendEvent(tab, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier))
        assert well(panel, 1)["chain"] != before and QApplication.focusWidget() is tab
    finally:
        _make_active(None)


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


# --- a mark that has nearly gone on its picture -----------------------------------------------------------------------------

@pytest.fixture
def bright_gray(panel, folder):
    """A gray figure, so with Outline Off as it opens, on a picture Auto draws nearly white, as P5 B1's DIC is at its corners."""
    data = np.full((96, 128), 60000, np.uint16)
    data[:1, :4] = 100
    tifffile.imwrite(folder / _DIC, data)
    return add(panel, str(folder / _DIC))


def faint_lines(panel):
    return [w.text() for w in panel.notes.findChildren(QLabel, "zoom_faint_words") if w.isVisibleTo(panel)]


def test_a_label_lost_on_a_bright_picture_says_so_and_one_press_brings_it_back(bright_gray):
    """Contract section 19. White on nearly white, with nothing to say so."""
    panel = bright_gray
    assert not zm.outline_on(state(panel), "label")
    assert faint_lines(panel) == ["The Label On B1 Is Hard To See On This Background."]
    assert "The Label On B1 Is Hard To See On This Background." in panel.messages()
    before = steps(panel)
    press(panel, "Use Black")
    settled(panel)
    assert state(panel)["style"]["label"]["color"] == "#000000" and steps(panel) == before + 1
    assert not faint_lines(panel) and "Use Black" not in visible_buttons(panel)
    press(panel, "Undo")
    settled(panel)
    assert faint_lines(panel) == ["The Label On B1 Is Hard To See On This Background."]


def test_an_outline_is_what_makes_a_label_safe_on_anything(bright_gray):
    panel = bright_gray
    open_fold(panel, "Style")
    named(panel, "tick_label_outline").click()
    settled(panel)
    assert not faint_lines(panel)


def test_a_dark_label_on_a_dark_picture_is_offered_white(panel, folder):
    tifffile.imwrite(folder / _DIC, np.full((96, 128), 100, np.uint16))
    add(panel, str(folder / _DIC))
    panel.apply(zo.set_style, "labelColor", "#000000")
    panel.apply(zo.set_contrast_limit, channel(panel, "DIC")["id"], "min", 5000)
    settled(panel)
    assert faint_lines(panel) == ["The Label On B1 Is Hard To See On This Background."]
    press(panel, "Use White")
    assert state(panel)["style"]["label"]["color"] == "#ffffff"


def test_a_scale_bar_lost_on_its_picture_has_its_own_line_and_press(bright_gray):
    panel = bright_gray
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "0.5")
    settled(panel)
    assert "The Scale Bar On B1 Is Hard To See On This Background." in faint_lines(panel)
    line = next(w for w in panel.notes.findChildren(QWidget, "zoom_faint_line") if "Scale Bar" in w.findChild(QLabel).text())
    line.findChild(QAbstractButton).click()
    settled(panel)
    assert state(panel)["style"]["scale"]["color"] == "#000000" and state(panel)["style"]["label"]["color"] == "#ffffff"
    assert faint_lines(panel) == ["The Label On B1 Is Hard To See On This Background."]


def test_a_box_lost_on_its_picture_says_so_and_changes_what_opens_into_that_panel(bright_gray):
    """Spec 7.6: the hint extends to boxes. A box and the frame of the panel it opens into are one color."""
    panel = bright_gray
    panel.apply(zo.set_frame_color, 2, "#ffffff")
    panel.apply(zo.set_frame_color, 3, "#ffffff")
    settled(panel)
    assert "The Box On B1 Is Hard To See On This Background." in faint_lines(panel)
    line = next(w for w in panel.notes.findChildren(QWidget, "zoom_faint_line") if "Box" in w.findChild(QLabel).text())
    line.findChild(QAbstractButton).click()
    settled(panel)
    assert state(panel)["style"]["frameColors"][:4] == ["#000000", "#ff0000", "#000000", "#000000"]
    assert "The Box On B1 Is Hard To See On This Background." not in faint_lines(panel)


def test_nothing_is_said_of_a_mark_that_stands_out(panel_with_b1):
    assert not faint_lines(panel_with_b1)


@pytest.mark.parametrize("share, says", [(0.5, True), (0.25, False)])
def test_a_label_half_on_a_white_corner_is_lost_though_its_mean_is_not(bright_gray, share, says):
    """P5 B1's DIC, alone: a white corner under part of its label and a dark well under the rest, with a mean of 207 under its 255."""
    panel = bright_gray
    S, layout = panel.state(), panel._layout
    label = next(mark for mark in zg.mark_regions(zm.figure_state(S), layout) if mark["part"] == "label")
    x0, y0, x1, y1 = label["rects"][0]
    img = next(p["img"] for p in layout.panels if (p["row"], p["column"]) == (label["row"], label["panel"]))
    pixels = np.full((img["h"], img["w"]), 0xff101010, np.uint32)
    left, top = int(x0 - img["x"]), int(y0 - img["y"])
    wide, tall = int(np.ceil(x1 - img["x"])) - left, int(np.ceil(y1 - img["y"])) - top
    pixels[top:top + tall, left:left + round(wide * share)] = 0xffffffff
    found = [faint for faint in zoom_preview.hard_to_see(S, layout, {(label["row"], label["panel"]): pixels}) if faint.part == "label"]
    assert bool(found) is says
    assert abs(((pixels[top:top + tall, left:left + wide] >> 8) & 255).mean() - 255) > 20


# --- what a row says on the figure --------------------------------------------------------------------------------------------

def row_label(panel, row=0):
    S = state(panel)
    return next(op for op in zg.figure_ops(zm.figure_state(S), zm.figure_layout(S)) if op.get("role") == "label" and op["row"] == row)


def row_fields(panel):
    QApplication.processEvents()      # a widget a layout has just taken in shows on the next pass of the loop
    return sorted((w for w in panel.findChildren(QLineEdit, "field_row_label") if w.isVisibleTo(panel)), key=lambda w: w.y())


def test_a_row_label_is_edited_there_as_one_step_and_never_changes_by_itself(panel_with_b1):
    """Spec 7.6. With one well in several rows, the Label field reaches no row at all."""
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    panel.select_well("w1")
    field = row_fields(panel)[0]
    assert field.text() == "B1"
    before = steps(panel)
    gui_flows.type_text(field, "Hoechst Merged")
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert row_label(panel)["text"] == "Hoechst Merged" and steps(panel) == before + 1
    panel.wells._actions.rename_well("w1", "B9")
    assert row_label(panel)["text"] == "Hoechst Merged"
    press(panel, "Undo")
    press(panel, "Undo")
    assert row_label(panel)["text"] == "B1" and field.text() == "B1"


def test_a_blank_row_label_draws_no_label(panel_with_b1):
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    panel.select_well("w1")
    field = row_fields(panel)[0]
    gui_flows.type_text(field, "")
    QTest.keyClick(field, Qt.Key.Key_Return)
    S = state(panel)
    assert not [op for op in zg.figure_ops(zm.figure_state(S), zm.figure_layout(S)) if op.get("role") == "label"]
    assert field.text() == ""


def test_a_row_label_field_passed_through_changes_nothing(panel_with_b1):
    """An edited label never changes by itself, so merely passing through must not freeze one that should still follow the well."""
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    panel.select_well("w1")
    before, text = steps(panel), panel.state_json()
    row_fields(panel)[0].editingFinished.emit()
    assert steps(panel) == before and panel.state_json() == text


def test_each_view_of_a_well_has_its_own_row_label(panel_with_b1):
    panel = panel_with_b1
    panel.wells._actions.toggle_well("w1")
    panel.select_well("w1")
    named(panel, "tick_show_hoechststainuint16").click()
    assert sorted(field.text() for field in row_fields(panel)) == ["Hoechst", "Merged"]
    assert sorted(w.text() for w in panel.findChildren(QLabel, "zoom_row_label_word") if w.isVisibleTo(panel)) == ["Hoechst", "Merged"]
    assert [row_label(panel, 0)["text"], row_label(panel, 1)["text"]] == [row_fields(panel)[0].text(), row_fields(panel)[1].text()]
    S = state(panel)
    views = zm.views_for(S, S["wells"][0])
    panel.wells._actions.set_row_label("w1", views[0], "First Row")
    assert row_label(panel, 0)["text"] == "First Row" and row_label(panel, 1)["text"] == zm.view_name(S, views[1])
    named(panel, "tick_show_merged").click()
    assert [field.text() for field in row_fields(panel)] == ["First Row" if views[0] != zm.MERGED else "Hoechst"]


# --- the table ------------------------------------------------------------------------------------------------------------

def test_a_show_tick_adds_a_row_and_the_last_one_will_not_go(panel_with_b1):
    panel = panel_with_b1
    named(panel, "tick_show_hoechststainuint16").click()
    assert sorted({r["view"] for r in panel.layout_rects()}) == sorted([zm.MERGED, _HOECHST_KIND])
    named(panel, "tick_show_merged").click()
    only = named(panel, "tick_show_hoechststainuint16")
    only.click()
    assert any("Last View Shown" in m for m in panel.messages())
    assert only.isChecked() and {r["view"] for r in panel.layout_rects()} == {_HOECHST_KIND}


def test_an_in_merged_tick_changes_the_picture_and_undoes(panel_with_b1):
    panel = panel_with_b1
    before = _figure_pixels(panel)
    tick = named(panel, "tick_in_merged_hoechststainuint16")
    tick.click()
    settled(panel)
    assert not state(panel)["table"]["in_merged"][_HOECHST_KIND]
    assert not np.array_equal(_figure_pixels(panel), before)
    press(panel, "Undo")
    assert state(panel)["table"]["in_merged"][_HOECHST_KIND] and tick.isChecked()


def test_a_figure_with_one_kind_has_no_merged_column(panel, folder):
    add(panel, _gray(folder / _DIC))
    assert not named(panel, "table_in_merged", QLabel).isVisibleTo(panel)
    assert not named(panel, "tick_in_merged_brightfieldordic").isVisibleTo(panel)


def test_blend_is_the_figures_and_comes_back_from_the_state(panel_with_b1):
    panel = panel_with_b1
    choose(panel, "cmb_blend", "Stain On Top")
    assert state(panel)["blend"] == "on_top"
    press(panel, "Undo")
    assert named(panel, "cmb_blend", QComboBox).currentData() == "screen"


def test_scrolling_over_a_choice_does_not_change_it(panel_with_b1):
    """The sidebar scrolls, and a pointer crossing Blend must not be an edit."""
    panel = panel_with_b1
    combo = named(panel, "cmb_blend", QComboBox)
    at = QPointF(combo.width() / 2, combo.height() / 2)
    wheel = QWheelEvent(at, combo.mapToGlobal(at), QPoint(0, 0), QPoint(0, -120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(combo, wheel)
    assert state(panel)["blend"] == "screen" and combo.currentData() == "screen"


def test_a_view_moved_up_is_a_row_up_in_the_figure(panel_with_b1):
    panel = panel_with_b1
    named(panel, "tick_show_hoechststainuint16").click()
    assert panel.layout_rects()[0]["view"] == _HOECHST_KIND
    table = panel.table
    table._rows[zm.MERGED].up.click()
    assert panel.layout_rects()[0]["view"] == zm.MERGED


# --- boxes ----------------------------------------------------------------------------------------------------------------

def test_a_typed_box_number_is_one_step_and_says_what_it_was_limited_to(panel_with_b1):
    panel = panel_with_b1
    before = steps(panel)
    field = type_number(panel, "field_box_w", "99999")
    got = well(panel)["chain"][1]["w"]
    assert got < 99999 and field.text() == str(got) and steps(panel) == before + 1
    assert any("Was Limited To" in line for line in amber_lines(panel))


def test_a_field_with_focus_shows_what_its_own_number_became(panel_with_b1):
    """Contract section 22: a commit forces the field to the value in effect, focus or not. Only typing is left alone."""
    panel = panel_with_b1
    field = named(panel, "field_box_w", QLineEdit)
    _make_active(panel)
    try:
        field.setFocus()
        gui_flows.type_text(field, "99999")
        panel.tell_sections()
        assert field.text() == "99999"
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert field.text() == str(well(panel)["chain"][1]["w"]) != "99999"
    finally:
        _make_active(None)


def test_what_is_no_number_says_so_and_the_field_goes_back(panel_with_b1):
    panel = panel_with_b1
    was = str(well(panel)["chain"][1]["x"])
    field = type_number(panel, "field_box_x", "abc")
    assert field.text() == was and "X Must Be A Number, So It Stays As It Was." in panel.messages()


def test_a_box_tab_picks_the_canvas_selection_and_a_press_on_the_figure_moves_the_tab(panel_with_b1):
    panel = panel_with_b1
    press(panel, "Box 2")
    chain = well(panel)["chain"]
    assert panel.canvas.selected == (0, 2) and named(panel, "field_box_x", QLineEdit).text() == str(chain[2]["x"])
    drag_box(panel)
    assert panel.canvas.selected == (0, 1)
    assert named(panel, "field_box_x", QLineEdit).text() == str(well(panel)["chain"][1]["x"])
    assert named(panel, "btn_box_tab_1").property("on") and not named(panel, "btn_box_tab_2").property("on")


def test_panels_are_limited_with_a_word_and_a_tab_follows(panel_with_b1):
    panel = panel_with_b1
    press(panel, "Box 3")
    field = type_number(panel, "field_panels", "9")
    assert state(panel)["nPanels"] == 6 and field.text() == "6"
    assert "Panels 9 Was Limited To 6." in panel.messages()
    assert named(panel, "btn_box_tab_5").isVisibleTo(panel)
    type_number(panel, "field_panels", "2")
    assert not named(panel, "btn_box_tab_2").isVisibleTo(panel)
    assert panel.canvas.selected[1] == 1 and panel.selection()["box"] == 1


def test_copy_box_sizes_says_why_with_one_well_and_names_them_with_two(panel_with_b1, folder):
    panel = panel_with_b1
    press(panel, "Copy Box Sizes")
    assert any("No Other Well" in m for m in panel.messages())
    add(panel, _gray(folder / "P5_B2_DIC.tif"))
    panel.select_well("w1")
    type_number(panel, "field_box_w", "20")
    press(panel, "Copy Box Sizes")
    assert "Copied Box Sizes From B1 To B2." in panel.messages()
    assert well(panel, 1)["chain"][1]["w"] == 20


def test_panel_one_mode_and_a_custom_aspect_field(panel_with_b1):
    panel = panel_with_b1
    choose(panel, "cmb_panel1_mode", "Centered")
    assert state(panel)["panel1Mode"] == "square" and well(panel)["chain"][0]["w"] == 96
    aspect = named(panel, "field_aspect", QLineEdit)
    assert not aspect.isVisibleTo(panel)
    choose(panel, "cmb_zoom_aspect", "Custom")
    assert aspect.isVisibleTo(panel)
    type_number(panel, "field_aspect", "9")
    assert state(panel)["zoomAspect"] == 5 and "Aspect Ratio 9 Was Limited To 5." in panel.messages()


def test_a_custom_panel_one_is_what_a_typed_crop_makes_and_its_tab_comes_up(panel_with_b1):
    panel = panel_with_b1
    choose(panel, "cmb_panel1_mode", "Custom")
    assert panel.canvas.selected[1] == 0
    type_number(panel, "field_box_y", "10")
    assert well(panel)["chain"][0]["y"] == 10
    assert named(panel, "cmb_panel1_mode", QComboBox).currentData() == "custom"


def test_enlarging_changes_the_panels_interpolation(panel_with_b1):
    choose(panel_with_b1, "cmb_interp", "Nearest")
    assert state(panel_with_b1)["interp"] == "nearest"


def test_a_number_fields_ctrl_z_is_the_figures_and_shows_the_value_in_effect(panel_with_b1):
    """Contract section 22. A half-typed number does not survive an undo."""
    panel = panel_with_b1
    was = well(panel)["chain"][1]["w"]
    type_number(panel, "field_box_w", "40")
    field = named(panel, "field_box_w", QLineEdit)
    _make_active(panel)
    try:
        field.setFocus()
        field.setText("123")
        QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier))
        assert well(panel)["chain"][1]["w"] == was and field.text() == str(was)
    finally:
        _make_active(None)


def test_a_box_fields_focus_keeps_the_overlay_on(panel_with_b1):
    panel = panel_with_b1
    field = named(panel, "field_box_x", QLineEdit)
    _make_active(panel)
    try:
        field.setFocus()
        assert panel.canvas._box_field_focused
        panel.canvas.setFocus()
        assert not panel.canvas._box_field_focused
    finally:
        _make_active(None)


# --- contrast -------------------------------------------------------------------------------------------------------------

def _contrast_on(panel):
    return zm._find_channel(panel.state(), panel.findChild(QWidget, "zoom_contrast")._channel)[1]


def test_a_field_passed_through_changes_nothing(panel_with_b1):
    """Figure Width shows whole mm, so taking its words back as a value would move the panel height of a figure nobody touched."""
    panel = panel_with_b1
    before, text = steps(panel), panel.state_json()
    for name in ("field_contrast_max", "field_figure_width", "field_aspect", "field_box_w"):
        named(panel, name, QLineEdit).editingFinished.emit()
    assert steps(panel) == before and panel.state_json() == text


def test_the_tab_opens_on_the_stain_and_a_panels_press_picks_its_own(panel_with_b1):
    panel = panel_with_b1
    assert _contrast_on(panel)["name"] == "Hoechst"
    assert named(panel, "field_contrast_max", QLineEdit).text() == zm._number(resolved(panel, "Hoechst")["max"][0])
    panel.canvas.channel_selected.emit(zc.ROLE_GRAY)
    assert _contrast_on(panel)["name"] == "DIC" and panel.selection()["kind"] == zc.ROLE_GRAY
    assert named(panel, "field_contrast_max", QLineEdit).text() == zm._number(resolved(panel, "DIC")["max"][0])


def test_a_tab_press_says_which_kind_is_in_hand(panel_with_b1):
    panel = panel_with_b1
    tab = next(b for b in panel.findChildren(QAbstractButton, "btn_contrast_tab") if b.text() == "DIC")
    tab.click()
    assert _contrast_on(panel)["name"] == "DIC" and panel.selection()["kind"] == zc.ROLE_GRAY and tab.property("on")


def test_a_tab_says_who_shares_it_and_how(two_wells):
    panel = two_wells
    words = named(panel, "zoom_contrast_who", QLabel).text()
    assert words == "Auto, Shared By B1, B2"
    assert named(panel, "cmb_contrast_source", QComboBox).isVisibleTo(panel)


def test_min_and_max_typed_end_auto_and_say_when_limited(panel_with_b1):
    panel = panel_with_b1
    top = resolved(panel, "Hoechst")["max"][0]
    type_number(panel, "field_contrast_min", str(int(top) + 500))
    assert resolved(panel, "Hoechst")["min"] == [top - 1] and not resolved(panel, "Hoechst")["auto"]
    assert any("Because Min Must Stay Below Max" in m for m in panel.messages())
    assert named(panel, "zoom_contrast_who", QLabel).text().startswith("Fixed Values")


def test_gamma_is_typed_limited_and_stated_on_a_stain(panel_with_b1):
    panel = panel_with_b1
    field = type_number(panel, "field_contrast_gamma", "9")
    assert resolved(panel, "Hoechst")["gamma"] == 5 and field.text() == "5" and "Gamma 9 Was Limited To 5." in panel.messages()
    assert any("Gamma 5" in line for line in amber_lines(panel))
    assert resolved(panel, "Hoechst")["auto"]


def test_a_histogram_drag_is_one_step_and_moves_the_picture(panel_with_b1):
    panel = panel_with_b1
    hist = named(panel, "zoom_histogram", QWidget)
    gui_flows._scroll_into_view(hist)
    QApplication.processEvents()
    before, pixels, was = steps(panel), _figure_pixels(panel), resolved(panel, "Hoechst")["max"][0]
    width = hist.width()
    gui_flows.drag_on(hist, [(width - 2, 30), (width // 2, 30), (width // 3, 30)])
    settled(panel)
    now = resolved(panel, "Hoechst")
    assert steps(panel) == before + 1 and now["max"][0] < was and not now["auto"]
    assert named(panel, "field_contrast_max", QLineEdit).text() == zm._number(now["max"][0])
    assert not np.array_equal(_figure_pixels(panel), pixels)
    press(panel, "Undo")
    assert resolved(panel, "Hoechst")["max"][0] == was


def test_a_press_on_the_histogram_grabs_the_nearer_handle(panel_with_b1):
    panel = panel_with_b1
    hist = named(panel, "zoom_histogram", QWidget)
    was = resolved(panel, "Hoechst")
    gui_flows.drag_on(hist, [(hist.width() // 4, 30), (hist.width() // 4 + 1, 30)])
    now = resolved(panel, "Hoechst")
    assert now["max"] == was["max"] and now["min"][0] > was["min"][0]
    gui_flows.drag_on(hist, [(hist.width() * 3 // 4, 30), (hist.width() * 3 // 4 + 1, 30)])
    assert resolved(panel, "Hoechst")["min"] == now["min"] and resolved(panel, "Hoechst")["max"][0] < was["max"][0]


def test_auto_and_full_range_from_the_files_own_histogram(panel_with_b1, folder):
    panel = panel_with_b1
    type_number(panel, "field_contrast_max", "20000")
    press(panel, "Full Range")
    full = resolved(panel, "Hoechst")
    assert not full["auto"] and not full["full"]
    hists, value_range = panel.pixels.hists_of(channel(panel, "Hoechst"))
    assert full["max"][0] == zc.full_range_from_hist(hists[2], value_range)[1]
    press(panel, "Auto")
    auto = resolved(panel, "Hoechst")
    assert auto["auto"] and auto["max"][0] == zc.auto_from_hist(hists[2], value_range)[1]


def test_a_percentile_saved_while_fixed_says_so_and_a_bad_one_is_refused(panel_with_b1):
    panel = panel_with_b1
    type_number(panel, "field_contrast_max", "20000")
    field = type_number(panel, "field_pct_high", "90")
    assert state(panel)["autoPct"][1] == 90 and resolved(panel, "Hoechst")["max"] == [20000.0]
    assert "Percentile Saved. Press Auto To Apply It." in panel.messages()
    assert field.text() == "90"
    field = type_number(panel, "field_pct_low", "95")
    assert state(panel)["autoPct"][0] != 95 and field.text() == "0.1"
    assert any("Percentile Is Not Valid" in m for m in panel.messages())


def test_use_same_contrast_lets_a_channel_apart_and_back(two_wells):
    panel = two_wells
    S = state(panel)
    other = S["wells"][1]["channels"][1]
    type_number(panel, "field_contrast_max", "30000")
    assert zm.resolved_contrast(state(panel), other)["max"] == [30000.0]
    named(panel, "tick_same_contrast").click()
    assert _HOECHST_KIND in state(panel)["unshared"]
    assert zm.resolved_contrast(state(panel), other)["max"] != [30000.0]
    assert named(panel, "zoom_contrast_who", QLabel).text().endswith("For This Channel Alone")
    named(panel, "tick_same_contrast").click()
    assert zm.resolved_contrast(state(panel), other)["max"] == [30000.0]


def test_values_from_pools_and_a_well_added_later_joins_the_pool(two_wells, folder):
    panel = two_wells
    choose(panel, "cmb_contrast_source", "All Wells")
    assert state(panel)["contrastSource"] == "pooled"
    first = resolved(panel, "Hoechst")["max"][0]
    data = np.zeros((96, 128, 3), np.uint16)
    data[..., 2] = 65535
    data[:5, :5, 2] = 7
    tifffile.imwrite(folder / "P5_C1_Hoechst.tif", data, photometric="rgb")
    add(panel, _gray(folder / "P5_C1_DIC.tif", seed=7), str(folder / "P5_C1_Hoechst.tif"))
    assert first < 65535 == resolved(panel, "Hoechst")["max"][0]


def test_a_hand_set_range_is_kept_when_the_source_changes(two_wells):
    panel = two_wells
    type_number(panel, "field_contrast_max", "30000")
    choose(panel, "cmb_contrast_source", "All Wells")
    assert resolved(panel, "Hoechst")["max"] == [30000.0]
    assert any("Your Contrast Values Are Kept" in m for m in panel.messages())


def test_drawn_at_full_color_comes_from_the_whole_histogram(panel_with_b1):
    panel = panel_with_b1
    hists, value_range = panel.pixels.hists_of(channel(panel, "Hoechst"))
    share = zc.drawn_at_full_color(hists[2], resolved(panel, "Hoechst")["max"][0], value_range) * 100
    assert named(panel, "zoom_drawn_at_full_color", QLabel).text() == f"Drawn At Full Color: {share:.0f}% Of Signal"
    panel.canvas.channel_selected.emit(zc.ROLE_GRAY)
    assert not named(panel, "zoom_drawn_at_full_color", QLabel).isVisibleTo(panel)


def test_a_sparse_stain_shows_its_numbers_and_no_more(panel, folder):
    data = np.zeros((96, 128, 3), np.uint16)
    data[:2, :2, 2] = 65535
    data[2, 2, 2] = 100
    tifffile.imwrite(folder / _HOECHST, data, photometric="rgb")
    add(panel, _gray(folder / _DIC), str(folder / _HOECHST))
    words = named(panel, "zoom_contrast_signal", QLabel).text()
    assert words.endswith("Of Signal At Maximum") and "Exact Zero" in words


def test_invert_is_offered_on_gray_and_not_on_a_stain(panel_with_b1):
    panel = panel_with_b1
    invert = named(panel, "tick_invert")
    assert not invert.isVisibleTo(panel)
    panel.canvas.channel_selected.emit(zc.ROLE_GRAY)
    assert invert.isVisibleTo(panel)
    invert.click()
    assert resolved(panel, "DIC")["invert"]


def test_an_overlay_edits_a_plane_or_all_three(panel, folder):
    add(panel, _overlay(folder / "XY01_Overlay.tif"))
    assert named(panel, "zoom_overlay_planes", QWidget).isVisibleTo(panel)
    assert not named(panel, "tick_invert").isVisibleTo(panel) and named(panel, "tick_link_planes").isChecked()
    type_number(panel, "field_contrast_max", "8000")
    assert resolved(panel, "Overlay")["max"] == [8000.0, 8000.0, 8000.0]
    named(panel, "tick_link_planes").click()
    press(panel, "G")
    type_number(panel, "field_contrast_max", "7000")
    assert resolved(panel, "Overlay")["max"] == [8000.0, 7000.0, 8000.0]


def test_a_tab_with_no_pass_yet_draws_no_histogram_and_auto_says_why(panel_with_b1):
    panel = panel_with_b1
    panel.pixels.scans.clear()
    panel.sync()
    press(panel, "Auto")
    assert any("Still Being Read" in m for m in panel.messages())


# --- the scale bar --------------------------------------------------------------------------------------------------------

def test_a_typed_pixel_size_shows_what_it_implies_and_is_this_wells_alone(two_wells):
    panel = two_wells
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "0.5")
    assert well(panel)["scale"]["state"] == zm.SCALE_TYPED and well(panel, 1)["scale"]["um_per_px"] is None
    words = named(panel, "zoom_scale_state", QLabel).text()
    assert words.startswith("Typed 0.5 um/px") and "Whole Image 0.1 x 0.0 mm" in words
    assert named(panel, "zoom_bar_words", QLabel).text().startswith("Panel 4: ")


def test_blank_takes_a_scale_away_and_the_reason_shows(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "0.5")
    type_number(panel, "field_pixel_size", "")
    assert well(panel)["scale"]["state"] == zm.SCALE_NONE
    assert named(panel, "zoom_scale_state", QLabel).text() == "None: Pixel Size Left Blank"


def test_use_last_value_and_use_for_all_wells_are_recorded_as_such(two_wells):
    panel = two_wells
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "0.5")
    panel.select_well("w4")
    press(panel, "Use Last Value 0.5 um/px")
    assert well(panel, 1)["scale"] == {"state": zm.SCALE_TYPED, "um_per_px": 0.5, "how": "Use Last Value"}
    type_number(panel, "field_pixel_size", "0.7")
    press(panel, "Use For All Wells")
    assert well(panel, 0)["scale"]["how"] == "Use For All Wells" and well(panel, 0)["scale"]["um_per_px"] == 0.7


def test_a_well_added_later_does_not_inherit_a_typed_value(panel_with_b1, folder):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "0.5")
    add(panel, _gray(folder / "P5_B2_DIC.tif", seed=4))
    assert well(panel, 1)["scale"]["um_per_px"] is None
    panel.select_well(well(panel, 1)["id"])
    assert named(panel, "field_pixel_size", QLineEdit).text() == ""


def test_entering_a_length_starts_from_the_automatic_and_a_long_one_says_it_does_not_fit(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "1")
    choose(panel, "cmb_bar_mode", "Enter")
    style = state(panel)["style"]["scale"]
    assert style["mode"] == "manual" and style["lengthUm"]
    assert named(panel, "field_bar_length", QLineEdit).text() == f"{style['lengthUm']:g}"
    type_number(panel, "field_bar_length", "9999")
    assert any("Does Not Fit" in m for m in panel.messages())
    type_number(panel, "field_bar_length", "")
    assert named(panel, "zoom_bar_blank", QLabel).text() == "The Length Is Blank, So The Automatic Length Is Used."


def test_a_length_that_rounds_far_off_says_so_once(panel_with_b1):
    """Spec 7.9. On panels 16 px tall a short bar is a pixel or two, so a whole pixel is far from its length."""
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    type_number(panel, "field_pixel_size", "10")
    choose(panel, "cmb_bar_mode", "Enter")
    type_number(panel, "field_bar_length", "13")
    panel.apply(zo.set_panel_height, 16)
    assert any("More Than 2% Off" in m for m in panel.messages())


def test_show_on_ticks_follow_the_panels(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    tick = named(panel, "tick_bar_panel_0")
    tick.click()
    assert state(panel)["style"]["scale"]["panels"] == [0, 3]
    assert not named(panel, "tick_bar_panel_4").isVisibleTo(panel)


def test_the_bars_outline_is_its_own_tick(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    tick = named(panel, "tick_bar_outline")
    assert tick.isChecked()
    tick.click()
    S = state(panel)
    assert S["style"]["scale"]["outline"] is False and not zm.outline_on(S, "scale") and zm.outline_on(S, "label")


def test_the_bars_look_is_the_styles(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Scale Bar")
    choose(panel, "cmb_bar_color", "Black")
    type_number(panel, "field_barThick", "2")
    field = type_number(panel, "field_barText", "99")
    style = state(panel)["style"]["scale"]
    assert style["color"] == "#000000" and style["thick"] == 2 and style["textSize"] == 9 and field.text() == "9"
    assert "Text Must Be Between 0.5 And 40, So It Stays At 9." in panel.messages()


# --- style ----------------------------------------------------------------------------------------------------------------

def test_a_frame_swatch_changes_the_drawing_list_and_other_asks(panel_with_b1, monkeypatch):
    panel = panel_with_b1
    open_fold(panel, "Style")
    named(panel, "swatch_frame_1_00ff00").click()
    assert state(panel)["style"]["frameColors"][1] == "#00ff00"
    monkeypatch.setattr(dialogs, "pick_color", lambda _owner, _initial=None: QColor("#123456"))
    named(panel, "btn_frame_color_2").click()
    assert state(panel)["style"]["frameColors"][2] == "#123456"
    monkeypatch.setattr(dialogs, "pick_color", lambda _owner, _initial=None: None)
    named(panel, "btn_background").click()
    assert state(panel)["style"]["bg"] == "#ffffff"


def test_a_style_number_outside_its_limits_goes_back_and_says_so(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Style")
    field = type_number(panel, "field_gap", "99")
    assert field.text() == "0.7" and "Gap Must Be Between 0 And 30, So It Stays At 0.7." in panel.messages()
    type_number(panel, "field_gap", "2")
    assert state(panel)["style"]["gap"] == 2
    assert panel.layout_rects()[1]["img"]["x"] - panel.layout_rects()[0]["img"]["x"] > panel.layout_rects()[0]["img"]["w"]


def test_outline_is_a_tick_and_the_folds_header_says_it(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Style")
    tick = named(panel, "tick_label_outline")
    assert tick.isChecked()
    tick.click()
    S = state(panel)
    assert S["style"]["label"]["outline"] is False and not zm.outline_on(S)
    assert named(panel, "zoom_fold_state_style", QLabel).text() == "Outline Off"
    assert zm.outline_on(S, "scale")


def test_label_corner_bold_and_row_align_reach_the_drawing_list(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Style")
    choose(panel, "cmb_label_corner", "Bottom Right")
    named(panel, "tick_label_bold").click()
    choose(panel, "cmb_row_align", "Panel 1 At Left")
    S = state(panel)
    op = next(op for op in zg.figure_ops(zm.figure_state(S), zm.figure_layout(S)) if op.get("role") == "label")
    assert op["anchor"] == "end" and not op["bold"] and S["style"]["rowAlign"] == "left"


# --- export options -------------------------------------------------------------------------------------------------------

def test_figure_width_solves_for_height_and_what_it_comes_to_shows(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Export Options")
    type_number(panel, "field_figure_width", "100")
    S = state(panel)
    assert S["export"]["panelH"] < 1200
    assert named(panel, "field_panel_height", QLineEdit).text() == str(S["export"]["panelH"])
    w, h = zm.figure_layout(S).figure
    assert named(panel, "zoom_figure_size", QLabel).text() == f"Figure {w} x {h} Px"


def test_dpi_changes_the_printed_size_and_no_pixel(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Export Options")
    before = zm.figure_layout(state(panel)).figure
    words = named(panel, "zoom_printed_size", QLabel).text()
    type_number(panel, "field_dpi", "300")
    assert zm.figure_layout(state(panel)).figure == before
    assert named(panel, "zoom_printed_size", QLabel).text() != words and "Printed" in words


def test_an_enlarged_panel_is_said_and_one_press_ends_it(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Export Options")
    assert "Is Enlarged" in named(panel, "zoom_enlarged_words", QLabel).text()
    assert "<b>" in named(panel, "zoom_ratio_table", QLabel).text()
    press(panel, "Set Height So Nothing Is Enlarged")
    assert not named(panel, "zoom_enlarged_words", QLabel).isVisibleTo(panel)
    assert not named(panel, "btn_no_enlargement").isVisibleTo(panel)
    assert "<b>" not in named(panel, "zoom_ratio_table", QLabel).text()


def test_preview_size_is_no_edit(panel_with_b1):
    panel = panel_with_b1
    open_fold(panel, "Export Options")
    before, text = steps(panel), panel.state_json()
    choose(panel, "cmb_preview_size", "Export Pixels")
    assert steps(panel) == before and panel.state_json() == text
    assert panel.layout_rects()[0]["img"]["h"] == state(panel)["export"]["panelH"]
    choose(panel, "cmb_preview_size", "Fit Window")
    assert panel.layout_rects()[0]["img"]["h"] < state(panel)["export"]["panelH"]


def test_one_panel_and_the_zip_land_with_no_dialog_per_panel(exporting_panel, export_to):
    panel = exporting_panel
    open_fold(panel, "Export Options")
    export_to.answer = str(export_to.path / "one.png")
    press(panel, "P2")
    settled(panel)
    assert (export_to.path / "one.png").is_file() and export_to.suggested[-1].endswith("_panel2.png")
    export_to.answer = str(export_to.path / "all.zip")
    press(panel, "All As Zip")
    settled(panel)
    with zipfile.ZipFile(export_to.path / "all.zip") as archive:
        assert len(archive.namelist()) == 4


def test_a_blank_panel_says_it_is_blank(make_panel, fake_align, folder, export_to):
    panel = add(make_panel(pick_save_path=export_to), _gray(folder / _DIC), _stain(folder / _HOECHST))
    add(panel, _gray(folder / "P5_C1_DIC.tif", seed=8))
    named(panel, "tick_show_hoechststainuint16").click()
    blank = next(p for p in panel.layout_rects() if p["blank"])
    panel.exports.press_panel(blank["row"], blank["column"])
    assert "That Panel Is Blank, So There Is Nothing To Export." in panel.messages() and not export_to.suggested


def test_every_number_field_is_on_the_figures_key_route(panel_with_b1):
    panel = panel_with_b1
    type_number(panel, "field_box_x", "3")
    fields = panel.findChildren(NumberField)
    assert len(fields) >= 20
    for field in fields:
        before = steps(panel)
        QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier))
        assert steps(panel) == before - 1, field.objectName()
        QApplication.sendEvent(field, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier))
        assert steps(panel) == before, field.objectName()
