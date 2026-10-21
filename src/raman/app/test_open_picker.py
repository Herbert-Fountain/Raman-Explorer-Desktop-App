"""The app's own Open window: an experiment is ONE item, picked with one gesture (Herb, 2026-10-19).

Herb: "I want to be able to select one folder and the data is loaded. I do not want to have to go into one
folder and select a sub folder to load the data." The native Windows open-file dialog cannot open a folder,
so an experiment had to be picked through the ``experiment.json`` inside it. This window lists each
``.rexp`` experiment as one item beside the old ``.zip`` sessions; double-click, Enter or Open on either
returns it, while the same gestures on an ordinary folder go into it and the window stays open.

Measured hazards this pins: Enter on an ordinary folder must not close the window (a QDialogButtonBox
default button would), and Delete must not delete anything (a non-native QFileDialog deletes a session
file permanently on the Delete key). Driven offscreen; rows arrive asynchronously from QFileSystemModel,
so every test waits for them.
"""
import os
import zipfile

import pytest
from qtpy.QtCore import Qt
from qtpy.QtTest import QTest
from qtpy.QtWidgets import QApplication, QDialog, QDialogButtonBox

from raman.app import dialogs, open_picker
from raman.core.qt_wait import wait_for


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _tree(tmp_path):
    exp = tmp_path / "X.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "experiment.json").write_text("{}")
    with zipfile.ZipFile(tmp_path / "old_session.zip", "w") as z:
        z.writestr("manifest.json", "{}")
    (tmp_path / "anim.gif").write_bytes(b"GIF89a")
    (tmp_path / "plain").mkdir()
    (tmp_path / "plain" / "inner").mkdir()
    part = tmp_path / "X.rexp.part"
    part.mkdir()
    (part / "experiment.json").write_text("{}")
    amp = tmp_path / "a & b" / "Y.rexp"
    amp.mkdir(parents=True)
    (amp / "experiment.json").write_text("{}")
    return tmp_path


@pytest.fixture
def picker(_app, tmp_path):
    root = _tree(tmp_path)
    dlg = open_picker.dialog_class()(None, start_dir=str(root), places=[])
    _wait_rows(dlg, {"X.rexp", "old_session.zip", "plain"})
    yield dlg
    dlg.close()
    dlg.deleteLater()


def _visible(dlg):
    view = dlg.findChild(object, "view")
    model, root = view.model(), view.rootIndex()
    return {model.fileName(model.index(r, 0, root)): model.index(r, 0, root)
            for r in range(model.rowCount(root)) if not view.isRowHidden(r, root)}


def _wait_rows(dlg, names):
    assert wait_for(lambda: names <= set(_visible(dlg)), timeout_s=15), sorted(_visible(dlg))


def _select(dlg, name):
    view = dlg.findChild(object, "view")
    view.setCurrentIndex(_visible(dlg)[name])


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def test_an_experiment_is_one_item_with_its_type(picker):
    model = picker.findChild(object, "view").model()
    idx = _visible(picker)["X.rexp"]
    assert not model.hasChildren(idx), "an experiment must not open like a folder"
    assert model.data(idx.sibling(idx.row(), 2)) == "Experiment"
    icon = model.data(idx, Qt.ItemDataRole.DecorationRole)
    assert icon.cacheKey() == open_picker._experiment_icon().cacheKey()


def test_a_single_file_experiment_is_listed_beside_experiments(picker):
    """An old ``.zip`` session is listed as an experiment too — Herb, 2026-10-20: "we are referring to
    experiments and sessions just as experiments now"."""
    model = picker.findChild(object, "view").model()
    idx = _visible(picker)["old_session.zip"]
    assert model.data(idx.sibling(idx.row(), 2)) == open_picker.SINGLE_FILE_TYPE == "Experiment (single file)"


def test_other_files_and_part_folders_are_not_listed(picker):
    names = set(_visible(picker))
    assert "anim.gif" not in names and "X.rexp.part" not in names, names


def test_double_click_on_an_experiment_picks_the_folder(picker, tmp_path):
    view = picker.findChild(object, "view")
    view.doubleClicked.emit(_visible(picker)["X.rexp"])
    assert picker.result() == QDialog.DialogCode.Accepted
    assert _norm(picker.picked()) == _norm(tmp_path / "X.rexp")


def test_enter_on_a_folder_navigates_and_stays_open(picker, tmp_path):
    picker.show()
    _select(picker, "plain")
    QTest.keyClick(picker.findChild(object, "view"), Qt.Key.Key_Return)
    assert picker.isVisible(), "Enter on an ordinary folder closed the window"
    assert _norm(picker.current_directory()) == _norm(tmp_path / "plain")
    _wait_rows(picker, {"inner"})


def test_enter_on_a_zip_accepts_it(picker, tmp_path):
    picker.show()
    _select(picker, "old_session.zip")
    QTest.keyClick(picker.findChild(object, "view"), Qt.Key.Key_Return)
    assert picker.result() == QDialog.DialogCode.Accepted
    assert _norm(picker.picked()) == _norm(tmp_path / "old_session.zip")


def test_backspace_goes_to_the_parent(picker, tmp_path):
    picker.show()
    picker.set_directory(str(tmp_path / "plain"))
    _wait_rows(picker, {"inner"})
    QTest.keyClick(picker.findChild(object, "view"), Qt.Key.Key_Backspace)
    assert _norm(picker.current_directory()) == _norm(tmp_path)


def test_a_typed_path_inside_an_experiment_picks_the_experiment(picker, tmp_path):
    picker.show()
    box = picker.findChild(object, "path")
    box.setText(str(tmp_path / "X.rexp" / "wells"))
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert picker.result() == QDialog.DialogCode.Accepted
    assert _norm(picker.picked()) == _norm(tmp_path / "X.rexp")


def test_a_typed_ordinary_folder_is_entered_not_picked(picker, tmp_path):
    picker.show()
    box = picker.findChild(object, "path")
    box.setText(str(tmp_path / "plain"))
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert picker.isVisible() and _norm(picker.current_directory()) == _norm(tmp_path / "plain")


def test_delete_does_nothing(picker, tmp_path):
    picker.show()
    _select(picker, "old_session.zip")
    QTest.keyClick(picker.findChild(object, "view"), Qt.Key.Key_Delete)
    assert (tmp_path / "old_session.zip").is_file(), "the Open window deleted a session file"
    assert picker.isVisible()


def test_a_path_with_an_ampersand_is_returned_whole(picker, tmp_path):
    target = tmp_path / "a & b" / "Y.rexp"
    assert picker.select_path(str(target))
    assert _norm(picker.picked()) == _norm(target)


def test_the_title_and_buttons(picker):
    assert picker.windowTitle() == open_picker.TITLE == "Open Experiment"
    box = picker.findChild(QDialogButtonBox, "buttons")
    assert [b.text().replace("&", "") for b in box.buttons()] == ["Open", "Cancel"]


def test_open_with_nothing_picked_does_not_accept(picker):
    picker.findChild(object, "path").clear()
    picker.findChild(QDialogButtonBox, "buttons").button(QDialogButtonBox.StandardButton.Open).click()
    assert picker.result() != QDialog.DialogCode.Accepted


def test_an_unanswered_picker_fails_instead_of_hanging(_app, tmp_path):
    """conftest refuses the picker's exec, so a test that reaches it with nobody driving it FAILS."""
    with pytest.raises(AssertionError, match="Open picker"):
        dialogs.get_experiment_or_session(None, start_dir=str(tmp_path))


def test_a_driven_picker_returns_what_was_selected(_app, tmp_path):
    """The real-app harness drives the picker with ModalDriver; the seam returns the experiment."""
    from raman.app.gui_flows import ModalDriver
    root = _tree(tmp_path)

    def _interact(dlg):
        assert dlg.select_path(str(root / "X.rexp"))
    with ModalDriver(open_picker.dialog_class(), _interact) as drv:
        got = dialogs.get_experiment_or_session(None, start_dir=str(root), sessions_dir=str(root))
    assert drv.error is None, drv.error
    assert _norm(got) == _norm(root / "X.rexp")


def test_ask_returns_nothing_when_disabled(_app, tmp_path, monkeypatch):
    monkeypatch.setattr(open_picker, "ASK_DISABLED", True)
    assert open_picker.ask(None, start_dir=str(tmp_path), sessions_dir=str(tmp_path)) == ""


def test_places_start_with_the_experiments_folder(_app, tmp_path):
    got = open_picker.places(str(tmp_path))
    assert got[0] == (open_picker.PLACE_LABEL, str(tmp_path)) == ("Experiments", str(tmp_path))
    assert all(isinstance(label, str) and isinstance(path, str) for label, path in got)


def test_no_open_window_text_says_session():
    """The Open window's own words say experiment, never session (spec §3.3)."""
    for text in (open_picker.TITLE, open_picker.HINT, open_picker.PATH_PLACEHOLDER,
                 open_picker.SINGLE_FILE_TYPE, open_picker.PLACE_LABEL):
        assert "session" not in text.lower(), text


def test_a_typed_path_that_is_no_experiment_says_so_without_session(picker, tmp_path):
    """The hint shown for a typed path that is neither kind is Open-window text too."""
    picker.show()
    box = picker.findChild(object, "path")
    box.setText(str(tmp_path / "anim.gif"))
    QTest.keyClick(box, Qt.Key.Key_Return)
    hint = picker.findChild(object, "hint").text()
    assert hint.startswith("anim.gif is not an experiment."), hint
    assert "session" not in hint.lower(), hint
    assert picker.isVisible()


# ---- found by the final review (2026-10-20) --------------------------------------------------------------

def test_enter_in_a_folder_that_lists_nothing_opens_nothing(picker, tmp_path):
    """The previous folder's selection must not survive into one that lists nothing: Enter there opened an
    experiment that was not on screen."""
    from qtpy.QtTest import QTest as _QT
    picker.show()
    _select(picker, "X.rexp")
    empty = tmp_path / "empty"
    empty.mkdir()
    picker.set_directory(str(empty))
    _QT.qWait(300)
    QTest.keyClick(picker.findChild(object, "view"), Qt.Key.Key_Return)
    assert picker.result() != QDialog.DialogCode.Accepted, picker.picked()
    assert picker.isVisible()


def test_a_typed_network_path_is_not_touched_on_the_gui_thread(picker, monkeypatch):
    """One stat of an offline share took 21 s: a pasted network path is handed on as typed, and the open
    route checks it off the GUI thread."""
    import os as _os
    from raman.app import open_target
    unc = r"\\offline-host\share\Far.rexp"
    monkeypatch.setattr(open_target, "is_network", lambda p: "offline-host" in str(p))
    real = {n: getattr(_os.path, n) for n in ("exists", "isdir", "isfile")}

    def _guard(name):
        def _check(p, *a, **k):
            assert "offline-host" not in str(p), f"the picker touched {p} with os.path.{name}"
            return real[name](p, *a, **k)
        return _check
    picker.show()
    for n in real:
        monkeypatch.setattr(_os.path, n, _guard(n))
    box = picker.findChild(object, "path")
    box.setText(unc)
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert picker.result() == QDialog.DialogCode.Accepted
    assert "offline-host" in picker.picked() and picker.picked().endswith("Far.rexp")


def test_a_typed_session_inside_an_experiment_is_that_session(picker, tmp_path):
    fork = tmp_path / "X.rexp" / "wells" / "A1 fork.zip"
    with zipfile.ZipFile(fork, "w") as z:
        z.writestr("manifest.json", "{}")
    picker.show()
    box = picker.findChild(object, "path")
    box.setText(str(fork))
    QTest.keyClick(box, Qt.Key.Key_Return)
    assert picker.result() == QDialog.DialogCode.Accepted
    assert _norm(picker.picked()) == _norm(fork)
