"""Headless regression tests for the Targeting Setup / Targeting QC panels.

These lock in the behavior of the four user-facing full-window modes:

  * The menubar exposes **Targeting Setup · Explore · Results · Help** — each a
    *full-window* mode that swaps the window's central widget for its own panel.
    (The old **Setup / Analysis** dock modes, which restored napari's bare cell-
    overlay canvas, were removed; no live mode shows that canvas anymore.)
  * **Targeting QC** no longer exists as a separate tab — its "overlay a
    previously-saved point_list.csv" capability was folded into Targeting Setup
    as the "Load existing point list CSV" button.
  * The active mode is marked with a ``●`` in the menubar, and switching modes is
    mutually exclusive.

What the tests check, through the real Qt object tree:
  * the Targeting Setup / Explore / Results / Help actions exist, and the removed
    Setup / Analysis / Targeting QC actions are gone;
  * each mode replaces the central widget with its own panel (Targeting Setup by
    the "1. Load Bright Field image" group box; Explore by its Build button;
    Results by its Clustering/Heatmap tabs), and switching between modes swaps it;
  * the active action's label starts with ``●`` and the others don't.

HOW TO RUN (on a machine with your normal napari env — not the dev sandbox):

    cd "<project root>"
    # macOS / Linux:
    QT_QPA_PLATFORM=offscreen pytest src/test_targeting_docks.py -v
    # Windows PowerShell:
    $env:QT_QPA_PLATFORM = "offscreen"; pytest src\test_targeting_docks.py -v

The tests build the explorer by calling ``napari_explorer.main()`` with the
blocking ``napari.run()`` event loop stubbed out, then introspect the live
viewer. They depend on the same config + data the app itself uses
(``configs/config.yaml``); if those aren't present the module is skipped.

Note: the offscreen platform means these validate *structure and behavior*
(central-swap, docking, visibility, the ● indicator), not pixel-level
appearance — for the latter, run the app and eyeball it.
"""
from __future__ import annotations

import os

# Must be set before any Qt/napari import so Qt picks the headless backend.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
from collections import namedtuple
from pathlib import Path

import pytest

# Skip cleanly in environments without the GUI stack (e.g. CI without Qt).
pytest.importorskip("qtpy", reason="qtpy not installed")
pytest.importorskip("napari", reason="napari not installed")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG = ROOT / "configs" / "config.yaml"

# Make sibling modules (napari_explorer, cell_data, ...) importable.
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def _gl_context_available() -> bool:
    """True iff Qt can actually create an OpenGL context on this box.

    napari/vispy's canvas needs a real GL context. The Windows ``offscreen`` QPA
    plugin refuses to create one — even with PySide6's bundled software Mesa GL
    (``opengl32sw.dll``) — so napari canvas init dies with ``GLError 1282``
    (``glGetIntegerv(GL_MAX_TEXTURE_SIZE)`` on a null context). Probe windowlessly
    (no top-level window is ever shown) so the fixture can skip cleanly instead of
    erroring 10x. Uses ``QApplication`` (not a bare ``QGuiApplication``) so that on
    a GL-capable machine napari reuses this very instance rather than colliding
    with a wrong-typed singleton.
    """
    try:
        from qtpy.QtWidgets import QApplication
        from qtpy.QtGui import QOffscreenSurface, QOpenGLContext
        QApplication.instance() or QApplication([])
        surface = QOffscreenSurface()
        surface.create()
        ctx = QOpenGLContext()
        if not ctx.create():
            return False
        ok = bool(ctx.makeCurrent(surface))
        if ok:
            ctx.doneCurrent()   # don't leave the probe context bound
        return ok
    except Exception:
        return False


Ctx = namedtuple(
    "Ctx",
    ["viewer", "qt_window", "menubar", "ts_central", "startup_active_targeting"],
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _norm(text: str) -> str:
    """Action label with accelerator (&), active marker (●) and surrounding
    whitespace stripped, for stable matching regardless of active state."""
    return (text or "").replace("&", "").replace("●", "").strip()


def _action(menubar, label: str):
    """Find a top-level menubar action by its normalized label (exact match)."""
    for act in menubar.actions():
        if _norm(act.text()).lower() == label.lower():
            return act
    return None


def _dock_by_title(qt_window, title: str):
    """Find a QDockWidget by its (normalized) window title."""
    from qtpy.QtWidgets import QDockWidget

    for dw in qt_window.findChildren(QDockWidget):
        if (dw.windowTitle() or "").strip().lower() == title.strip().lower():
            return dw
    return None


def _has_groupbox(widget, title_prefix: str) -> bool:
    """True if `widget` contains a QGroupBox whose title starts with prefix."""
    from qtpy.QtWidgets import QGroupBox

    if widget is None:
        return False
    return any(
        (g.title() or "").strip().startswith(title_prefix)
        for g in widget.findChildren(QGroupBox)
    )


# --------------------------------------------------------------------------- #
# Fixture: build the explorer once, headlessly
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def ctx():
    if not CONFIG.exists():
        pytest.skip(f"config not found, cannot build explorer: {CONFIG}")
    if not _gl_context_available():
        pytest.skip(
            "no OpenGL context under this Qt platform "
            f"(QT_QPA_PLATFORM={os.environ.get('QT_QPA_PLATFORM')!r}); napari's "
            "GL canvas can't init headlessly here — run on a real display, or in "
            "CI with QT_QPA_PLATFORM=windows + QT_OPENGL=software (see module docstring)"
        )

    import napari
    from raman.app import napari_explorer as ne

    # Don't enter the blocking Qt event loop; build, then hand back the viewer.
    orig_run = napari.run
    orig_argv = sys.argv[:]
    napari.run = lambda *a, **k: None
    sys.argv = ["napari_explorer.py", "--config", str(CONFIG)]

    v = None
    try:
        ne.main()
        v = napari.current_viewer()
        assert v is not None, "main() did not create a napari viewer"
        qt_window = v.window._qt_window
        menubar = qt_window.menuBar()
        # main() lands on Targeting Setup, so the startup central widget IS the
        # Targeting Setup panel. Record whether it's the active mode, and capture
        # that panel as the reference the swap tests compare the other modes against
        # (there is no longer a bare-canvas mode to switch to).
        startup_active_targeting = (
            _action(menubar, "Targeting Setup").text().startswith("●")
        )
        ts_central = qt_window.centralWidget()
        yield Ctx(v, qt_window, menubar, ts_central, startup_active_targeting)
    finally:
        sys.argv = orig_argv
        napari.run = orig_run
        if v is not None:
            try:
                v.close()
            except Exception:
                pass


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #
def test_mode_actions(ctx):
    for label in ("Targeting Setup", "Explore", "Results", "Help"):
        assert _action(ctx.menubar, label) is not None, f"missing menubar action: {label!r}"
    # The old Setup/Analysis dock modes were removed outright, and Targeting QC was
    # folded into Targeting Setup ("Load existing point list CSV").
    for gone in ("Setup", "Analysis", "Targeting QC"):
        assert _action(ctx.menubar, gone) is None, (
            f"{gone!r} menubar action should have been removed"
        )


def test_startup_lands_on_targeting_setup(ctx):
    assert ctx.startup_active_targeting, (
        "the app should open on Targeting Setup (it wasn't the active mode at startup)"
    )


def test_targeting_setup_is_immediately_after_file(ctx):
    labels = [_norm(a.text()) for a in ctx.menubar.actions()]
    assert "File" in labels, labels
    fi = labels.index("File")
    assert fi + 1 < len(labels) and labels[fi + 1] == "Targeting Setup", (
        f"Targeting Setup should sit immediately right of File; menubar = {labels}"
    )


def test_session_actions_live_in_file_menu(ctx):
    file_menu = None
    for a in ctx.menubar.actions():
        if a.menu() and _norm(a.text()).lower() == "file":
            file_menu = a.menu()
            break
    assert file_menu is not None, "could not find the File menu"
    # Only our two session entries should be VISIBLE; napari's built-in File
    # actions are hidden (still present in the menu, just not shown).
    visible = [_norm(a.text()) for a in file_menu.actions()
               if a.isVisible() and not a.isSeparator()]
    assert any("Save Session" in t for t in visible), visible
    assert any("Open Session" in t for t in visible), visible
    assert all("Session" in t for t in visible), (
        f"napari's built-in File entries should be hidden; visible = {visible}"
    )


def test_targeting_setup_takes_over_central_and_marks_active(ctx):
    _action(ctx.menubar, "Targeting Setup").trigger()

    central = ctx.qt_window.centralWidget()
    assert _has_groupbox(central, "1. Load Bright Field"), (
        "central widget after switching to Targeting Setup is not the "
        "config+image panel (missing the 'Load Bright Field image' group box)"
    )

    # ● appears on the active action, and only on it.
    assert _action(ctx.menubar, "Targeting Setup").text().startswith("●")
    for other in ("Explore", "Results", "Help"):
        assert not _action(ctx.menubar, other).text().startswith("●")


def test_explore_mode_builds_and_swaps_central(ctx):
    # Explore is a standalone full-window mode (like Targeting Setup). Triggering
    # it should build its panel and swap it into the central area.
    from qtpy.QtWidgets import QPushButton

    act = _action(ctx.menubar, "Explore")
    assert act is not None, "Explore action missing from the menubar"

    act.trigger()
    central = ctx.qt_window.centralWidget()
    assert central is not ctx.ts_central, "Explore did not take over the central area"
    button_texts = [(b.text() or "") for b in central.findChildren(QPushButton)]
    assert any("Build" in t and "scan" in t.lower() for t in button_texts), (
        f"Explore panel missing its 'Build … from current scan' button; "
        f"buttons found: {button_texts}"
    )
    assert _action(ctx.menubar, "Explore").text().startswith("●")
    # Leaving Explore for Targeting Setup swaps its config panel back in.
    _action(ctx.menubar, "Targeting Setup").trigger()
    assert _has_groupbox(ctx.qt_window.centralWidget(), "1. Load Bright Field")


def test_results_is_immediately_after_explore(ctx):
    labels = [_norm(a.text()) for a in ctx.menubar.actions()]
    assert "Explore" in labels and "Results" in labels, labels
    ei = labels.index("Explore")
    assert ei + 1 < len(labels) and labels[ei + 1] == "Results", (
        f"Results should sit immediately right of Explore; menubar = {labels}"
    )


def test_results_mode_builds_and_swaps_central(ctx):
    # Results is a standalone full-window mode (like Explore) that mirrors the
    # Analysis tab's [Clustering, Heatmap] tabs, fed by the Explore data.
    from qtpy.QtWidgets import QTabWidget

    act = _action(ctx.menubar, "Results")
    assert act is not None, "Results action missing from the menubar"

    act.trigger()
    central = ctx.qt_window.centralWidget()
    assert central is not ctx.ts_central, "Results did not take over the central area"

    tab_titles = []
    for tw in central.findChildren(QTabWidget):
        for i in range(tw.count()):
            tab_titles.append(tw.tabText(i))
    assert "Clustering" in tab_titles and "Heatmap" in tab_titles, (
        f"Results panel should mirror the Analysis [Clustering, Heatmap] tabs; "
        f"found tabs: {tab_titles}"
    )
    assert _action(ctx.menubar, "Results").text().startswith("●")

    # Leaving Results for Targeting Setup swaps its config panel back in.
    _action(ctx.menubar, "Targeting Setup").trigger()
    assert _has_groupbox(ctx.qt_window.centralWidget(), "1. Load Bright Field")


def test_no_standalone_load_csv_button(ctx):
    # The "Load existing point list CSV" button was removed — loading a saved
    # session now covers re-displaying a point list.
    from qtpy.QtWidgets import QPushButton

    _action(ctx.menubar, "Targeting Setup").trigger()
    central = ctx.qt_window.centralWidget()
    button_texts = [(b.text() or "") for b in central.findChildren(QPushButton)]
    assert not any("Load existing point list" in t for t in button_texts), (
        f"the standalone Load-CSV button should have been removed; "
        f"buttons found: {button_texts}"
    )


def test_switching_between_central_modes_swaps_central(ctx):
    # Every live mode is a full-window central-override mode; switching between two
    # of them swaps the central widget and moves the ● marker.
    _action(ctx.menubar, "Targeting Setup").trigger()
    ts_widget = ctx.qt_window.centralWidget()
    assert _has_groupbox(ts_widget, "1. Load Bright Field")

    _action(ctx.menubar, "Explore").trigger()
    assert ctx.qt_window.centralWidget() is not ts_widget, (
        "switching to Explore did not swap the central widget"
    )
    # Active marker moved to Explore.
    assert _action(ctx.menubar, "Explore").text().startswith("●")
    assert not _action(ctx.menubar, "Targeting Setup").text().startswith("●")
