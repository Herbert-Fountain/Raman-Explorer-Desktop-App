"""rig.py — Qt brought up hidden, in a setup that says what it is, and pictures of a widget to read.

Every picture and every timing of the Zoom Figure tab is taken here, so a wrong setup would make all of them quietly
wrong. Offscreen has no fonts of its own and flatters a frame by 4.5x, and a process with no visible window drifts to a
15.6 ms timer. So :func:`start_app` measures what it got, says so in one line, and refuses a setup that would mislead:
a timer floor over 5 ms, a window on the real screen, or a scale other than the one asked for. No napari: the panel is
built alone, which takes about a second (design section 9.2, Panel rig).

:func:`start_app` enters ``gui_flows``'s guards and never leaves them, so ``exec`` or ``open`` on a Qt dialog, and every
static file, color, font and input picker and message box, fails a step in place of opening on the operator's screen.
That is what they cover, and they cover it only when it is called from Python. A window that comes up by a plain
``show``, as any dialog can, and as a ``QProgressDialog`` past its delay and a ``QErrorMessage`` do by themselves, gets
past them, and so does a ``QMenu``'s ``exec`` (measured offscreen, 2026-11-03). So do the print dialogs, which hold an
``exec`` of their own and were deliberately not run, since on Windows they should be the system's own window on any Qt
platform (recalled and not checked). Nothing in the app uses them. Only :func:`show_hidden`'s look at the real screen
would see a window shown this way, and only once it is there.

Check the rig itself (from the tree's root, with ``src`` on ``PYTHONPATH``, under the repo's venv), then read the PNG:

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.rig --selftest --out %TEMP%\\raman_zoom_eval\\rig

Exit code is 0 if the self-test passed and non-zero on any refusal or failed step. No Qt at import, because the
environment has to be set first.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from raman.app.zoom_eval.imgdiff import LONG_SIDE

#: The coarsest 2 ms heartbeat a timed run can stand (design section 9.1).
MAX_TIMER_FLOOR_MS = 5.0

_FLOOR_WINDOWS = 3          # a floor over the limit is looked at this many times before it is believed
_FLOOR_WINDOW_MS = 250
_CROP_OVERLAP = 100         # so a label that one crop cuts is whole in the next
_OFFSCREEN_FONTS = ("arial.ttf", "arialbd.ttf", "segoeui.ttf", "segoeuib.ttf")

_STARTED: dict | None = None    # what start_app was asked for and found, once it has accepted the setup
_APP = None                     # the QApplication, kept for the life of the process
_GUARDS: list = []              # entered once and never left


class RigRefused(RuntimeError):
    """The rig will not vouch for this setup, so nothing taken on it should be believed."""


def _say(text: str) -> None:
    """Print in ASCII, because a console or pipe that cannot spell a path would otherwise end the run on a print."""
    print(text.encode("ascii", "backslashreplace").decode("ascii"), flush=True)


def _in_ci() -> bool:
    return os.environ.get("CI", "").lower() == "true"


def _set_qt_environment(platform: str, scale: float) -> None:
    """The platform and the scale, for a QApplication not yet built.

    The display's own factor is turned off, so the scale asked for is the scale on any display. Measured on Herb's 150%
    display, 2026-11-03: ``QT_SCALE_FACTOR=1.5`` alone read 2.25, since it multiplies the display's factor, and with
    that factor off it read 1.5, and a grab was the same as the native 150% in every pixel. The same variable works
    offscreen. Without ``QT_FONT_DPI`` fonts come out at 18 px. A value left in the shell is cleared."""
    os.environ["QT_QPA_PLATFORM"] = platform
    os.environ.setdefault("QT_API", "pyside6")
    os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
    os.environ["QT_FONT_DPI"] = "96"
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    os.environ.pop("QT_SCALE_FACTOR", None)
    if scale != 1:
        os.environ["QT_SCALE_FACTOR"] = str(scale)


def _keep_timer_resolution() -> bool:
    """Set ``IGNORE_TIMER_RESOLUTION``, or a process with no visible window drifts from a 2 ms timer to 15.6 ms after a
    second or two (measured, and ``timeBeginPeriod`` did not help). True if Windows took it. It is a Windows 11 setting,
    so False says little by itself, and only the floor it leads to decides anything."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    class _ThrottlingState(ctypes.Structure):
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    process_power_throttling, ignore_timer_resolution = 4, 0x4
    state = _ThrottlingState(1, ignore_timer_resolution, 0)
    return bool(kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), process_power_throttling,
                                               ctypes.byref(state), ctypes.sizeof(state)))


def _timer_floor_ms() -> float:
    """The median gap of a 2 ms precise timer, in a real event loop. The best of up to three looks: a real 15.6 ms
    floor never reads under the limit, and a moment of load on a busy machine is not a setup that misleads."""
    from qtpy.QtCore import QEventLoop, Qt, QTimer
    floor = float("inf")
    for _ in range(_FLOOR_WINDOWS):
        beats: list[float] = []
        loop = QEventLoop()
        heartbeat = QTimer()
        heartbeat.setTimerType(Qt.PreciseTimer)
        heartbeat.setInterval(2)
        heartbeat.timeout.connect(lambda: beats.append(time.perf_counter()))
        QTimer.singleShot(_FLOOR_WINDOW_MS, loop.quit)
        heartbeat.start()
        loop.exec()
        heartbeat.stop()
        if len(beats) >= 2:
            floor = min(floor, statistics.median(b - a for a, b in zip(beats, beats[1:])) * 1000)
        if floor <= MAX_TIMER_FLOOR_MS:
            break
    return round(floor, 2)


def _visible_windows() -> list[str]:
    """The titles of this process's top-level windows that Windows itself calls visible. Asked of Windows and not of
    Qt, so a window Qt never mentions counts too. The console is left out: it is not ours, though Windows can name this
    process as its owner."""
    if sys.platform != "win32":
        return []
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    kernel32.GetConsoleWindow.restype = wintypes.HWND
    console = kernel32.GetConsoleWindow()
    found: list[str] = []

    def _look(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == os.getpid() and hwnd != console and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(200)
            user32.GetWindowTextW(hwnd, title, 200)
            found.append(title.value or "a window with no title")
        return True

    user32.EnumWindows(enum_proc(_look), 0)
    return found


def _refusals(facts: dict, *, scale: float) -> list[str]:
    """Why this setup should not be believed. On CI the timer is reported and decides nothing, since no timing is ever
    a pass or fail there."""
    reasons = []
    if facts["is_window_visible"]:
        reasons.append(f"a window of this process is on the real screen: {facts.get('visible_windows')}")
    if abs(facts["scale"] - scale) > 0.001:
        reasons.append(f"scale {scale} was asked for and a window reads {facts['scale']}")
    if facts["timer_floor_ms"] > MAX_TIMER_FLOOR_MS and not _in_ci():
        reasons.append(f"the timer floor is {facts['timer_floor_ms']} ms, over {MAX_TIMER_FLOOR_MS} ms")
    return reasons


def _pump() -> None:
    from qtpy.QtWidgets import QApplication
    for _ in range(20):
        QApplication.processEvents()


def start_app(*, platform: str = "windows", size: tuple[int, int] = (1707, 1067), scale: float = 1.5,
              run_dir: str | None = None) -> dict:
    """Bring up the one QApplication, hidden, with the guards on, and say what it is.

    ``gui_env.isolate`` comes first of all: a run keeps off the operator's settings even with no napari in it, in case
    what it drives ever reaches for them. ``run_dir`` is its folder, a new one under ``%TEMP%\\raman_zoom_eval`` by
    default. ``size`` is what a window with no size of its own is shown at (:func:`show_hidden`).

    Returns the facts, also printed as one line: ``platform``, ``style``, ``scale``, ``families`` (how many font
    families Qt can offer), ``timer_floor_ms``, ``is_window_visible``, ``visible_windows``, ``color_scheme`` and
    ``timer_resolution_kept``. Raises :class:`RigRefused` for a setup it will not vouch for. Called again with the same
    arguments it returns the same facts, and with others it refuses, because the setup is fixed when the application is
    built.
    """
    global _STARTED, _APP
    asked = {"platform": platform, "size": tuple(size), "scale": scale}
    if _STARTED is not None:
        if {key: _STARTED[key] for key in asked} != asked:
            raise RigRefused(f"the rig is already up as {_STARTED['facts']}, and cannot become {asked}")
        return _STARTED["facts"]
    if platform not in ("windows", "offscreen"):
        raise RigRefused(f"the rig runs on the windows or offscreen platform, not {platform!r}")
    if platform == "windows" and sys.platform != "win32":
        raise RigRefused("the windows platform needs Windows")     # Qt would abort the process with no word to read

    from raman.app import gui_env, gui_flows
    gui_env.isolate(run_dir=run_dir)
    _set_qt_environment(platform, scale)
    timer_resolution_kept = _keep_timer_resolution()

    from qtpy.QtCore import Qt
    from qtpy.QtGui import QFont, QFontDatabase
    from qtpy.QtWidgets import QApplication, QWidget
    if QApplication.instance() is not None:
        raise RigRefused("a QApplication already exists, so the platform and scale would silently not apply")
    _APP = QApplication([sys.argv[0]])
    _GUARDS.extend(guard.__enter__() for guard in (gui_flows.UndrivenModalGuard(), gui_flows.RealDialogGuard()))

    # Dark, as Herb's Windows is, so a picture does not depend on the machine's setting. The offscreen platform
    # has no theme to pin, and color_scheme then reads Unknown.
    _APP.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    if platform == "offscreen":
        # Offscreen has no fonts: every letter is an empty box. Loading them is not enough, since a widget with no
        # family of its own stays on the fake default until the application font is set.
        folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for name in _OFFSCREEN_FONTS:
            if os.path.isfile(os.path.join(folder, name)):
                QFontDatabase.addApplicationFont(os.path.join(folder, name))
        _APP.setFont(QFont("Segoe UI", 9))

    probe = QWidget()
    probe.setAttribute(Qt.WA_DontShowOnScreen, True)
    probe.resize(*size)
    probe.show()
    _pump()
    visible = _visible_windows()
    facts = {"platform": _APP.platformName(), "style": _APP.style().objectName(), "scale": probe.devicePixelRatioF(),
             "families": len(QFontDatabase.families()), "timer_floor_ms": _timer_floor_ms(),
             "is_window_visible": bool(visible), "visible_windows": visible,
             "color_scheme": _APP.styleHints().colorScheme().name, "timer_resolution_kept": timer_resolution_kept}
    probe.close()
    probe.deleteLater()
    _pump()
    _say("rig: " + " | ".join(f"{key}={value}" for key, value in facts.items()))
    reasons = _refusals(facts, scale=scale)
    if reasons:
        raise RigRefused("; ".join(reasons))
    _STARTED = {**asked, "facts": facts}
    return facts


def dialogs_seen() -> list[str]:
    """Every dialog the guards have refused since :func:`start_app`."""
    return [what for guard in _GUARDS for what in guard.seen]


def show_hidden(widget, size: tuple[int, int] | None = None):
    """The recipe for a true picture: ``WA_DontShowOnScreen``, resize, show, run the events. Returns ``widget``.

    Works on ``widget``'s window, and only if that is not up already. It is shown at ``size``, or, if it has no size of
    its own, at the rig's. Raises :class:`RigRefused` if a window of this process is on the real screen, by whatever
    route."""
    from qtpy.QtCore import Qt
    window = widget.window()
    if not window.isVisible():
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        if size is None and not window.testAttribute(Qt.WA_Resized) and _STARTED is not None:
            size = _STARTED.get("size")
        if size is not None:
            window.resize(*size)
        window.show()
    _pump()
    visible = _visible_windows()
    if visible:
        raise RigRefused(f"a window of this process is on the real screen: {visible}")
    return widget


def _save(image, path: str) -> str:
    """``QImage.save`` says False and raises nothing."""
    if not image.save(path, "PNG"):
        raise OSError(f"could not write {path}")
    return path


def _crop_rects(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """``(x, y, w, h)`` of the crops that cover an image: within :data:`LONG_SIDE`, and overlapping."""
    step = LONG_SIDE - _CROP_OVERLAP
    return [(x, y, min(LONG_SIDE, width - x), min(LONG_SIDE, height - y))
            for y in range(0, max(height - _CROP_OVERLAP, 1), step)
            for x in range(0, max(width - _CROP_OVERLAP, 1), step)]


def _tree(root) -> str:
    """``gui_probe.tree`` with what a fold check needs: no depth limit, since a panel's controls sit deeper than its 8
    levels, whether each is enabled, and its y in ``root``'s coordinates."""
    from qtpy.QtCore import QPoint, Qt
    from qtpy.QtWidgets import QWidget
    from raman.app.gui_probe import _value
    lines = []

    def _walk(w, depth):
        g = w.geometry()
        y = 0 if w is root else w.mapTo(root, QPoint(0, 0)).y()
        info = f"{'  ' * depth}{type(w).__name__}" + (f"#{w.objectName()}" if w.objectName() else "")
        info += f" [{g.width()}x{g.height()}] y={y} {'enabled' if w.isEnabled() else 'DISABLED'}"
        if not w.isVisibleTo(root):
            info += " (hidden)"
        value = _value(w)
        if value is not None:
            info += f"  = {value}"
        lines.append(info)
        for child in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            _walk(child, depth + 1)

    _walk(root, 0)
    return "\n".join(lines) + "\n"


def capture(widget, out_dir: str, name: str) -> dict:
    """Leave ``widget`` to be read: shown hidden if it is not up, then grabbed.

    Writes ``<name>.png`` with its long side capped at :data:`LONG_SIDE`, ``<name>_crop_x<X>_y<Y>.png`` at 1:1 from
    device pixel ``(X, Y)``, overlapping and covering the whole, and ``<name>.tree.txt``. Returns their paths as
    ``png``, ``crops`` and ``tree``, and ``size``, the grab's size in device pixels.
    """
    from qtpy.QtCore import Qt
    show_hidden(widget)
    image = widget.grab().toImage()
    width, height = image.width(), image.height()
    os.makedirs(out_dir, exist_ok=True)
    whole = image
    if max(width, height) > LONG_SIDE:
        whole = image.scaled(LONG_SIDE, LONG_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    tree = os.path.join(out_dir, f"{name}.tree.txt")
    Path(tree).write_text(_tree(widget), encoding="utf-8")
    return {"png": _save(whole, os.path.join(out_dir, f"{name}.png")),
            "crops": [_save(image.copy(x, y, w, h), os.path.join(out_dir, f"{name}_crop_x{x}_y{y}.png"))
                      for x, y, w, h in _crop_rects(width, height)],
            "tree": tree, "size": (width, height)}


# --- the self-test -------------------------------------------------------------------------------

def _sample_form():
    """A window like the tab's: a sidebar of every kind of control, a figure in Arial, and a label ten levels down.
    Named, so the tree is checkable, and with the words the tab's own text rules ask for."""
    from qtpy.QtGui import QFont
    from qtpy.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                                QPushButton, QSpinBox, QVBoxLayout, QWidget)
    root = QWidget()
    root.setObjectName("sample_form")
    row = QHBoxLayout(root)

    sidebar = QGroupBox("Sidebar In Segoe UI")
    sidebar.setObjectName("sample_sidebar")
    sidebar.setFixedWidth(360)
    column = QVBoxLayout(sidebar)
    for text, name in (("Add Files", "add_files"), ("Check By Eye", "check_by_eye"), ("Export Figure", "export")):
        button = QPushButton(text)
        button.setObjectName(name)
        button.setToolTip(text)
        column.addWidget(button)
    disabled = QPushButton("Save Figure (Disabled)")
    disabled.setObjectName("save_figure")
    disabled.setEnabled(False)
    column.addWidget(disabled)
    hidden = QPushButton("Hidden Button")
    hidden.setObjectName("hidden_button")
    hidden.hide()
    column.addWidget(hidden)
    check = QCheckBox("Show Scale Bar")
    check.setObjectName("show_scale_bar")
    column.addWidget(check)
    fields = QFormLayout()
    box = QComboBox()
    box.setObjectName("box_choice")
    box.addItems(["Whole Image", "Box 1", "Box 2"])
    fields.addRow("Show", box)
    stain = QLineEdit("Hoechst")
    stain.setObjectName("stain_name")
    fields.addRow("Stain Name", stain)
    offset = QSpinBox()
    offset.setObjectName("offset_x")
    offset.setValue(29)
    fields.addRow("Offset X", offset)
    column.addLayout(fields)
    column.addWidget(QLabel("Bar Length 10 \u00b5m, Color White"))
    parent = sidebar
    for level in range(10):
        frame = QFrame(parent)
        frame.setObjectName(f"nested_{level}")
        frame.setLayout(QVBoxLayout())
        frame.layout().setContentsMargins(4, 2, 4, 2)
        parent.layout().addWidget(frame)
        parent = frame
    deep = QLabel("Label Ten Levels Down")
    deep.setObjectName("deep_label")
    parent.layout().addWidget(deep)
    column.addStretch(1)
    row.addWidget(sidebar)

    figure = QLabel("Figure Text In Arial")
    figure.setObjectName("sample_figure")
    figure.setFont(QFont("Arial", 24))
    row.addWidget(figure, 1)
    return root


def _selftest(out: str, *, platform: str, scale: float) -> int:
    """Bring the rig up, capture the sample form, and check what it left. Returns the exit code: refusals raise."""
    from raman.app import gui_env, gui_flows
    before = gui_env.snapshot(gui_env.profile_paths())
    start_app(platform=platform, scale=scale, run_dir=os.path.join(out, "run"))
    form = _sample_form()
    paths = capture(form, out, "selftest")

    gui_flows.step("the window has the rig's size", form.size().toTuple() == _STARTED["size"], form.size().toTuple())
    with Image.open(paths["png"]) as png:
        gui_flows.step("the picture is within the long side", max(png.size) <= LONG_SIDE, png.size)
        gui_flows.step("the picture has something on it", np.asarray(png.convert("L")).std() > 1)
    gui_flows.step("the crops are written", len(paths["crops"]) >= 1, len(paths["crops"]))
    tree = Path(paths["tree"]).read_text(encoding="utf-8")
    for word in ("Add Files", "DISABLED", "(hidden)", "deep_label"):
        gui_flows.step(f"the tree has {word}", word in tree)
    gui_flows.step("no dialog tried to open", not dialogs_seen(), dialogs_seen())
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    gui_flows.step("the operator's files were left alone", not touched, touched)

    form.close()
    form.deleteLater()
    _pump()
    return gui_flows.report()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check the rig: capture a sample form and report what it found.")
    parser.add_argument("--selftest", action="store_true", required=True, help="run the self-test")
    parser.add_argument("--out", required=True, help="the folder for the pictures, outside the repo")
    # The suite's offscreen setting (src/conftest.py) reaches a child through this, so no test needs the desktop.
    parser.add_argument("--platform", default=os.environ.get("QT_QPA_PLATFORM") or "windows",
                        help="windows or offscreen (default: QT_QPA_PLATFORM if set, otherwise windows)")
    parser.add_argument("--scale", type=float, default=1.5, help="the display scale to emulate (default: 1.5)")
    args = parser.parse_args(argv)
    try:
        return _selftest(args.out, platform=args.platform, scale=args.scale)
    except RuntimeError as refused:             # RigRefused, and gui_env.isolate's own refusals
        _say(f"REFUSED: {refused}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
