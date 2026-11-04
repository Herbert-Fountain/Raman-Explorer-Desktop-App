"""The rig: Qt brought up hidden in a setup that says what it is, and pictures of a widget to read.

Anything that starts the application or changes the environment runs in a child process, on the offscreen platform
unless it says otherwise, so that a broken guard could not put a window on the operator's screen. ``capture`` runs here
on the suite's own offscreen application.
"""
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from qtpy.QtCore import Qt
from qtpy.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

import raman
from raman.app.zoom_eval import rig

_TREE = Path(raman.__file__).parents[2]
_IN_CI = os.environ.get("CI", "").lower() == "true"


def _child(args, *, cwd=_TREE, **env):
    """``python -B <args>``, by default from the tree's root, with its ``src`` to import from. An ``env`` value of
    ``None`` removes the variable."""
    merged = {**os.environ, "PYTHONPATH": str(_TREE / "src"), **env}
    merged = {key: value for key, value in merged.items() if value is not None}
    return subprocess.run([sys.executable, "-B", *args], cwd=str(cwd), env=merged, capture_output=True, text=True,
                          timeout=120)


def _script(code, *args, **env):
    return _child(["-c", textwrap.dedent(code), *map(str, args)], **env)


def _last_json(done):
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return json.loads(done.stdout.splitlines()[-1])


@pytest.fixture(scope="module")
def offscreen_run(tmp_path_factory):
    """One child process, to keep the suite's budget: the self-test in a folder no console can spell (alpha is not in
    the Windows console's code page), then what the process can still say afterwards. ``QT_SCALE_FACTOR`` is left in
    its shell, where it would multiply the scale asked for if it reached Qt."""
    out = tmp_path_factory.mktemp("rig") / "a b & c α"
    seen = _last_json(_script("""\
        import json, os, sys
        from raman.app import gui_env, gui_flows
        from raman.app.zoom_eval import rig
        out, run = sys.argv[1], os.path.join(sys.argv[1], "run")
        code = rig.main(["--selftest", "--out", out, "--platform", "offscreen"])
        facts = rig.start_app(platform="offscreen", run_dir=run)
        again = rig.start_app(platform="offscreen", run_dir=run)
        try:
            rig.start_app(platform="offscreen", scale=1.0, run_dir=run)
            refused = False
        except rig.RigRefused:
            refused = True
        before_dialogs = gui_flows.report()
        from qtpy.QtCore import QTimer
        from qtpy.QtGui import QFont
        from qtpy.QtWidgets import (QApplication, QColorDialog, QDialog, QFileDialog, QFontDialog, QInputDialog,
                                    QMessageBox, QProgressDialog)

        # A dialog the guards miss must fail a test by name and not sit out the child's timeout, so whatever really
        # opens is noted and closed.
        really_opened = []
        def _close_what_opened():
            modal = QApplication.activeModalWidget()
            if modal is not None:
                really_opened.append(f"{type(modal).__name__}({modal.windowTitle()!r})")
                modal.close()
        watchdog = QTimer()
        watchdog.timeout.connect(_close_what_opened)
        watchdog.start(100)

        QFileDialog.getOpenFileName(None, "Open Something")
        QFileDialog.getOpenFileNames(None, "Open Several")
        QFileDialog.getOpenFileUrl(None, "Open A Url")
        QFileDialog.getOpenFileUrls(None, "Open Some Urls")
        QFileDialog.getSaveFileUrl(None, "Save A Url")
        QFileDialog.getExistingDirectoryUrl(None, "Pick A Folder Url")
        QColorDialog.getColor(title="Pick A Color")
        QFontDialog.getFont(QFont(), None, "Pick A Font")
        QInputDialog.getText(None, "Name It", "Name")
        QMessageBox.warning(None, "Warn It", "Text")
        QMessageBox.information(None, "Tell It", "Text")
        QMessageBox.question(None, "Ask It", "Text")
        QMessageBox.critical(None, "Cry It", "Text")
        QMessageBox.about(None, "About It", "Text")
        QMessageBox.aboutQt(None, "About Qt")
        QDialog().exec()
        QMessageBox().exec()
        QFileDialog.saveFileContent(b"content", "Save Some Content")
        opened = [cls() for cls in (QDialog, QColorDialog, QFileDialog, QFontDialog, QInputDialog, QMessageBox,
                                    QProgressDialog)]
        for dialog in opened:
            dialog.setWindowTitle("Opened")
            dialog.open()
        QApplication.processEvents()
        print(json.dumps({"code": code, "facts": facts, "same": facts == again, "refused": refused,
                          "napari": "napari" in sys.modules,
                          "isolated": {key: os.environ[key] for key in
                                       ("NAPARI_CONFIG", "RAMAN_RECENT_FILE", gui_env.RECOVERY_ENV)},
                          "before_dialogs": before_dialogs, "after_dialogs": gui_flows.report(),
                          "dialogs": rig.dialogs_seen(), "really_opened": really_opened,
                          "showing": [type(w).__name__ for w in QApplication.topLevelWidgets() if w.isVisible()]}))
        """, out, QT_SCALE_FACTOR="3"))
    return {**seen, "out": out}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def form(app):
    """A small form. Closed after the test, since a shown top-level would outlive it otherwise."""
    root = QWidget()
    layout = QVBoxLayout(root)
    layout.addWidget(QLabel("Add Saved Wells"))
    press = QPushButton("Export Figure")
    press.setObjectName("export_button")
    press.setEnabled(False)
    layout.addWidget(press)
    yield root
    root.close()
    root.deleteLater()
    app.processEvents()


def _nested(depth, parent=None):
    """``depth`` widgets, each inside the last, with a label in the innermost. Returns the outermost."""
    outer = parent or QWidget()
    inner = outer
    for level in range(depth):
        next_inner = QWidget(inner)
        next_inner.setObjectName(f"level_{level}")
        next_inner.move(0, 7)
        inner = next_inner
    QLabel("Deep Label", inner).setObjectName("deep_label")
    return outer


# --- what the plan pins ---------------------------------------------------------------------------

def test_rig_quotes_a_path_with_spaces_and_ampersand(tmp_path):
    out = tmp_path / "a b & c"
    r = subprocess.run([sys.executable, "-B", "-m", "raman.app.zoom_eval.rig", "--selftest", "--out", str(out)],
                       cwd=str(_TREE), env={**os.environ, "PYTHONPATH": str(_TREE / "src")},
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    assert r.returncode == 0 and (out / "selftest.png").exists()


# --- start_app ------------------------------------------------------------------------------------

def test_rig_takes_an_out_folder_no_console_can_spell(offscreen_run):
    assert offscreen_run["code"] == 0
    assert (offscreen_run["out"] / "selftest.png").exists()


def test_the_selftest_leaves_a_picture_its_crops_and_a_tree(offscreen_run):
    out = offscreen_run["out"]
    assert max(Image.open(out / "selftest.png").size) == rig.LONG_SIDE    # 1707x1067 at 150% is over the cap
    assert len(list(out.glob("selftest_crop_x*_y*.png"))) >= 2
    tree = (out / "selftest.tree.txt").read_text("utf-8")
    assert "Label Ten Levels Down" in tree and "µm" in tree


def test_start_app_says_what_it_set_up(offscreen_run):
    facts = offscreen_run["facts"]
    assert facts["platform"] == "offscreen" and facts["style"] == "fusion"
    assert facts["scale"] == 1.5
    assert facts["is_window_visible"] is False and facts["visible_windows"] == []
    assert isinstance(facts["timer_floor_ms"], float)
    if sys.platform == "win32":
        assert facts["families"] >= 2           # Arial and Segoe UI, loaded by hand on this platform
        assert facts["timer_resolution_kept"] or _IN_CI


def test_start_app_goes_through_the_environment_guard(offscreen_run):
    for path in offscreen_run["isolated"].values():
        assert os.path.normcase(path).startswith(os.path.normcase(str(offscreen_run["out"] / "run")))


def test_the_rig_does_not_import_napari(offscreen_run):
    assert offscreen_run["napari"] is False


def test_a_second_start_app_is_the_first_or_a_refusal(offscreen_run):
    assert offscreen_run["same"] is True and offscreen_run["refused"] is True


def test_every_route_the_guards_claim_is_refused_for_the_life_of_the_process(offscreen_run):
    """What the rig's docstring promises, route by route. On the offscreen platform nothing that got past could reach
    the screen, and a route with its own ``open`` on a subclass is named, since one on ``QDialog`` would not reach it."""
    seen = offscreen_run["dialogs"]
    for name in ("QFileDialog.getOpenFileName('Open Something')", "QFileDialog.getOpenFileNames('Open Several')",
                 "QFileDialog.getOpenFileUrl('Open A Url')", "QFileDialog.getOpenFileUrls('Open Some Urls')",
                 "QFileDialog.getSaveFileUrl('Save A Url')", "QFileDialog.getExistingDirectoryUrl('Pick A Folder Url')",
                 "QFileDialog.saveFileContent('Save Some Content')",
                 "QColorDialog.getColor('Pick A Color')", "QFontDialog.getFont('Pick A Font')",
                 "QInputDialog.getText('Name It')",
                 "QMessageBox.warning('Warn It')", "QMessageBox.information('Tell It')",
                 "QMessageBox.question('Ask It')", "QMessageBox.critical('Cry It')",
                 "QMessageBox.about('About It')", "QMessageBox.aboutQt('About Qt')",
                 "QDialog('')", "QMessageBox('')",
                 "QDialog('Opened').open", "QColorDialog('Opened').open", "QFileDialog('Opened').open",
                 "QFontDialog('Opened').open", "QInputDialog('Opened').open", "QMessageBox('Opened').open",
                 "QProgressDialog('Opened').open"):
        assert name in seen
    assert offscreen_run["really_opened"] == [] and offscreen_run["showing"] == []
    assert offscreen_run["before_dialogs"] == 0 and offscreen_run["after_dialogs"] == 1    # each one failed a step


def test_a_failed_step_and_a_touched_file_make_the_selftest_exit_one(tmp_path):
    """The exit code is what a later harness trusts. A refusal raises, so it says nothing about a step that simply
    fails: here a blank form and a run that rewrites the operator's settings, in a stand-in profile. ``FAILED:`` because
    a step's name is printed when it passes too."""
    profile = tmp_path / "profile"
    settings = profile / "napari" / "x" / "settings.yaml"
    settings.parent.mkdir(parents=True)
    settings.write_text("seeded: 1\n", "utf-8")
    done = _script("""\
        import sys
        from pathlib import Path
        from raman.app.zoom_eval import rig

        def _a_defective_form():
            from qtpy.QtWidgets import QWidget
            Path(sys.argv[2]).write_text("rewritten: 1\\n", "utf-8")
            return QWidget()

        rig._sample_form = _a_defective_form
        sys.exit(rig.main(["--selftest", "--out", sys.argv[1], "--platform", "offscreen"]))
        """, tmp_path / "out", settings, LOCALAPPDATA=str(profile), USERPROFILE=str(profile), HOME=str(profile))
    assert done.returncode == 1, done.stdout[-2000:] + done.stderr[-2000:]
    assert "FAILED: the picture has something on it" in done.stdout
    assert "FAILED: the operator's files were left alone" in done.stdout
    assert "settings.yaml" in done.stdout


def test_a_selftest_with_nothing_wrong_leaves_the_stand_in_profile_alone_and_exits_zero(tmp_path):
    """The other half of the one above, so that test cannot pass on a tripwire that always fires."""
    profile = tmp_path / "profile"
    settings = profile / "napari" / "x" / "settings.yaml"
    settings.parent.mkdir(parents=True)
    settings.write_text("seeded: 1\n", "utf-8")
    done = _child(["-m", "raman.app.zoom_eval.rig", "--selftest", "--out", str(tmp_path / "out"),
                   "--platform", "offscreen"], LOCALAPPDATA=str(profile), USERPROFILE=str(profile), HOME=str(profile))
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    assert settings.read_text("utf-8") == "seeded: 1\n"


@pytest.mark.skipif(sys.platform != "win32" or _IN_CI, reason="needs a Windows desktop")
def test_visible_windows_names_a_window_that_windows_calls_visible(tmp_path):
    """The one thing behind the refusals for a window on the real screen, in ``start_app`` and in ``show_hidden``. Every
    other test replaces it or finds it empty, so ``return []`` would pass them all. Nothing is shown: the window is
    native and hidden, and Windows's answer about it is what is stubbed, so nothing here can reach the screen."""
    seen = _last_json(_script("""\
        import ctypes, json, sys
        from raman.app.zoom_eval import rig
        rig._timer_floor_ms = lambda: 2.0       # not what this is about, and a busy machine could refuse on it
        rig.start_app(platform="windows", run_dir=sys.argv[1])
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QWidget
        hidden = QWidget()
        hidden.setWindowTitle("Seeded Hidden Window")
        hidden.setAttribute(Qt.WA_DontShowOnScreen, True)
        hidden.winId()                          # a native window now, and never shown

        class _CallsEveryWindowVisible:
            def __init__(self, dll):
                self._dll = dll
                self.IsWindowVisible = lambda _hwnd: 1

            def __getattr__(self, name):
                return getattr(self._dll, name)

        real_dll = ctypes.WinDLL
        ctypes.WinDLL = lambda name, *a, **k: _CallsEveryWindowVisible(real_dll(name, *a, **k))
        stubbed = rig._visible_windows()
        ctypes.WinDLL = real_dll
        print(json.dumps({"stubbed": stubbed, "real": rig._visible_windows(), "qt_visible": hidden.isVisible()}))
        """, tmp_path / "run"))
    assert "Seeded Hidden Window" in seen["stubbed"]
    assert seen["real"] == [] and seen["qt_visible"] is False


def test_start_app_at_one_hundred_percent(tmp_path):
    facts = _last_json(_script("""\
        import json, os, sys
        from raman.app.zoom_eval import rig
        facts = rig.start_app(platform="offscreen", scale=1.0, run_dir=sys.argv[1])
        facts["env"] = [os.environ.get(k) for k in ("QT_SCALE_FACTOR", "QT_ENABLE_HIGHDPI_SCALING", "QT_FONT_DPI")]
        print(json.dumps(facts))
        """, tmp_path / "run", QT_SCALE_FACTOR="3"))
    assert facts["scale"] == 1.0
    assert facts["env"] == [None, "0", "96"]


def test_start_app_refuses_once_napari_is_imported(tmp_path):
    done = _script("""\
        import sys
        sys.modules["napari"] = object()
        from raman.app.zoom_eval import rig
        rig.start_app(platform="offscreen", run_dir=sys.argv[1])
        """, tmp_path / "run")
    assert done.returncode != 0 and "before napari" in done.stderr


def test_the_rig_refuses_another_trees_code(tmp_path):
    done = _child(["-m", "raman.app.zoom_eval.rig", "--selftest", "--out", str(tmp_path / "out")], cwd=tmp_path)
    assert done.returncode == 1 and "not under" in done.stdout
    assert not (tmp_path / "out" / "selftest.png").exists()


def test_start_app_refuses_an_application_that_already_exists(tmp_path):
    """The platform and scale are read when the QApplication is built, so they would silently not apply."""
    done = _script("""\
        import os, sys
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_API", "pyside6")
        from qtpy.QtWidgets import QApplication
        app = QApplication([])
        from raman.app.zoom_eval import rig
        try:
            rig.start_app(platform="offscreen", run_dir=sys.argv[1])
        except rig.RigRefused as refused:
            print("REFUSED", refused)
        """, tmp_path / "run")
    assert done.returncode == 0 and "REFUSED" in done.stdout and "QApplication" in done.stdout


@pytest.mark.parametrize("patch, words", [
    ("_timer_floor_ms = lambda *a, **k: 15.6", "timer floor"),
    ("_visible_windows = lambda: ['Seeded Window']", "Seeded Window"),
])
def test_a_refusal_stops_the_selftest_with_no_picture(tmp_path, patch, words):
    done = _script(f"""\
        import sys
        from raman.app.zoom_eval import rig
        rig.{patch}
        sys.exit(rig.main(["--selftest", "--out", sys.argv[1], "--platform", "offscreen"]))
        """, tmp_path / "out", CI=None)
    assert done.returncode != 0
    assert words in done.stdout
    assert not (tmp_path / "out" / "selftest.png").exists()


def test_the_refusals_read_from_the_facts(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    good = {"is_window_visible": False, "scale": 1.5, "timer_floor_ms": 2.0}
    assert rig._refusals(good, scale=1.5) == []
    assert rig._refusals({**good, "timer_floor_ms": 5.0}, scale=1.5) == []
    assert "timer floor" in rig._refusals({**good, "timer_floor_ms": 15.6}, scale=1.5)[0]
    assert "on the real screen" in rig._refusals({**good, "is_window_visible": True}, scale=1.5)[0]
    assert "scale" in rig._refusals({**good, "scale": 2.25}, scale=1.5)[0]


def test_on_ci_no_timing_is_a_refusal_but_the_rest_still_are(monkeypatch):
    monkeypatch.setenv("CI", "true")
    good = {"is_window_visible": False, "scale": 1.5, "timer_floor_ms": 15.6}
    assert rig._refusals(good, scale=1.5) == []
    assert rig._refusals({**good, "is_window_visible": True}, scale=1.5)
    assert rig._refusals({**good, "scale": 2.25}, scale=1.5)


def test_an_unknown_platform_is_refused(tmp_path):
    done = _script("""\
        import sys
        from raman.app.zoom_eval import rig
        sys.exit(rig.main(["--selftest", "--out", sys.argv[1], "--platform", "minimal"]))
        """, tmp_path / "out")
    assert done.returncode == 1 and "minimal" in done.stdout


@pytest.mark.skipif(sys.platform == "win32", reason="the windows platform exists here")
def test_the_windows_platform_is_refused_where_it_does_not_exist(tmp_path):
    """Qt would abort the process with no message a harness could read."""
    done = _script("""\
        import sys
        from raman.app.zoom_eval import rig
        sys.exit(rig.main(["--selftest", "--out", sys.argv[1], "--platform", "windows"]))
        """, tmp_path / "out")
    assert done.returncode == 1 and "windows" in done.stdout


@pytest.mark.skipif(sys.platform != "win32" or _IN_CI, reason="needs a Windows desktop")
def test_the_native_rig_is_hidden_with_real_fonts_at_the_scale_asked(tmp_path):
    """The real recipe, as every picture of the tab is taken: the windows platform, hidden."""
    facts = _last_json(_script("""\
        import json, sys
        from raman.app.zoom_eval import rig
        facts = rig.start_app(platform="windows", scale=1.5, run_dir=sys.argv[1])
        form = rig._sample_form()
        paths = rig.capture(form, sys.argv[2], "native")
        facts["native_size"] = paths["size"]
        facts["visible_after"] = rig._visible_windows()
        form.close()
        print(json.dumps(facts))
        """, tmp_path / "run", tmp_path / "out"))
    assert facts["platform"] == "windows" and facts["style"] == "windows11"
    assert facts["scale"] == 1.5 and facts["native_size"] == [2561, 1601]    # 1707x1067 at 150%, Qt rounds up
    assert facts["families"] > 10
    assert facts["is_window_visible"] is False and facts["visible_after"] == []
    assert facts["timer_floor_ms"] <= rig.MAX_TIMER_FLOOR_MS


# --- capture --------------------------------------------------------------------------------------

def test_capture_writes_the_picture_its_crops_and_its_tree(form, tmp_path):
    form.resize(400, 300)
    paths = rig.capture(form, str(tmp_path / "new folder"), "panel")
    assert paths["png"] == str(tmp_path / "new folder" / "panel.png")
    assert Image.open(paths["png"]).size == (400, 300)
    assert paths["size"] == (400, 300)
    assert len(paths["crops"]) == 1 and re.search(r"panel_crop_x0_y0\.png$", paths["crops"][0])
    assert Image.open(paths["crops"][0]).size == (400, 300)
    assert paths["tree"].endswith("panel.tree.txt") and "Export Figure" in Path(paths["tree"]).read_text("utf-8")


def test_capture_flags_the_window_hidden_before_it_shows(form, tmp_path):
    rig.capture(form, str(tmp_path), "panel")
    assert form.testAttribute(Qt.WA_DontShowOnScreen) and form.isVisible()


def test_capture_caps_the_long_side_and_the_crops_stay_native(form, tmp_path):
    """The whole picture shrinks to what can be read at a glance, and the crops, stitched back, are every native pixel
    of it. A label that one crop cuts is whole in the next, so they overlap."""
    form.resize(3203, 1700)
    paths = rig.capture(form, str(tmp_path), "big")
    assert max(Image.open(paths["png"]).size) == rig.LONG_SIDE
    assert paths["size"] == (3203, 1700)

    form.grab().save(str(tmp_path / "whole.png"), "PNG")
    whole = np.asarray(Image.open(tmp_path / "whole.png").convert("RGB"))
    stitched = np.zeros_like(whole)
    covered = np.zeros(whole.shape[:2], bool)
    spans = []
    for crop in paths["crops"]:
        x, y = map(int, re.search(r"_crop_x(\d+)_y(\d+)\.png$", crop).groups())
        pixels = np.asarray(Image.open(crop).convert("RGB"))
        assert max(pixels.shape[:2]) <= rig.LONG_SIDE
        stitched[y:y + pixels.shape[0], x:x + pixels.shape[1]] = pixels
        covered[y:y + pixels.shape[0], x:x + pixels.shape[1]] = True
        spans.append((x, x + pixels.shape[1]))
    assert covered.all()
    assert np.array_equal(stitched, whole)
    first, second = sorted(set(spans))[:2]
    assert second[0] < first[1]                 # neighbours overlap


def test_the_tree_goes_past_depth_eight_with_enabled_and_y(app, tmp_path):
    root = _nested(12)
    root.resize(300, 200)
    try:
        paths = rig.capture(root, str(tmp_path), "deep")
        lines = Path(paths["tree"]).read_text("utf-8").splitlines()
    finally:
        root.close()
    deep = next(line for line in lines if "deep_label" in line)
    assert len(deep) - len(deep.lstrip()) > 2 * 8    # indented two per level, past where gui_probe.tree stops
    assert "y=84" in deep                            # twelve levels at y 7, in the captured widget's coordinates
    assert "enabled" in deep and "Deep Label" in deep


def test_the_tree_says_disabled_and_hidden(form, tmp_path):
    hidden = QLabel("Hidden Label", form)
    hidden.setObjectName("hidden_label")
    hidden.hide()
    lines = Path(rig.capture(form, str(tmp_path), "panel")["tree"]).read_text("utf-8").splitlines()
    assert "DISABLED" in next(line for line in lines if "export_button" in line)
    assert "(hidden)" in next(line for line in lines if "hidden_label" in line)


def test_capture_takes_a_name_outside_ascii(form, tmp_path):
    folder = tmp_path / "a b & c µ α"
    paths = rig.capture(form, str(folder), "Hoechst α")
    assert Path(paths["png"]).exists() and Path(paths["tree"]).exists() and Path(paths["crops"][0]).exists()
    assert Path(paths["png"]).name == "Hoechst α.png"


def test_capture_refuses_when_a_window_reached_the_screen(form, tmp_path, monkeypatch):
    monkeypatch.setattr(rig, "_visible_windows", lambda: ["Seeded Window"])
    with pytest.raises(rig.RigRefused, match="Seeded Window"):
        rig.capture(form, str(tmp_path), "panel")
    assert not (tmp_path / "panel.png").exists()


def test_capture_says_when_it_could_not_write(form, tmp_path, monkeypatch):
    """``QImage.save`` says False and raises nothing, which would leave a harness pointing at no picture."""
    monkeypatch.setattr(rig, "_crop_rects", lambda *_a: [])
    (tmp_path / "taken.png").mkdir()              # a folder where the picture should go
    with pytest.raises(OSError, match="could not write"):
        rig.capture(form, str(tmp_path), "taken")


def test_capture_gives_an_unsized_window_the_rigs_size_and_leaves_a_sized_one(app, form, tmp_path, monkeypatch):
    monkeypatch.setattr(rig, "_STARTED", {"size": (640, 480)})
    form.resize(300, 200)
    assert rig.capture(form, str(tmp_path), "sized")["size"] == (300, 200)
    unsized = QWidget()
    try:
        assert rig.capture(unsized, str(tmp_path), "unsized")["size"] == (640, 480)
    finally:
        unsized.close()


def test_capture_of_a_child_shows_its_window_and_grabs_the_child(form, tmp_path):
    form.resize(400, 300)
    press = form.findChild(QPushButton, "export_button")
    paths = rig.capture(press, str(tmp_path), "press")
    assert form.isVisible()
    assert paths["size"] == (press.width(), press.height())
