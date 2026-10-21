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
    ["viewer", "qt_window", "menubar", "startup_central", "startup_active_experiment",
     "startup_plate_wells", "startup_targeting_panels", "startup_central_is_targeting"],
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


def _plate_wells_in(widget):
    """The 24-well plate's well ids, if ``widget`` contains an Experiment plate; ``None`` if not.

    Positive identification of the Experiment page. Keys on the widget CLASS NAME (the same
    ``_PlateWidget`` the a11y golden keys on) rather than on some group box's absence — an absence is
    true of any number of widgets, including the one it is meant to rule out.
    """
    from qtpy.QtWidgets import QWidget

    if widget is None:
        return None
    for w in [widget] + list(widget.findChildren(QWidget)):
        if type(w).__name__ == "_PlateWidget":
            return list(getattr(w, "well_ids", []) or [])
    return None


def _targeting_central_widgets():
    """Every Targeting Setup central widget the application holds, shown or not.

    ``TargetingWindow.open()`` builds its central ``_DropWidget`` PARENTLESS and hands it to the mode
    router, so while another mode is central the panel is not anywhere in the main window's Qt tree —
    the application's widget list is the only place that can answer "was it built at all". Used to
    prove the launch built Targeting Setup without showing it.
    """
    from qtpy.QtWidgets import QApplication

    app = QApplication.instance()
    return [w for w in (app.allWidgets() if app is not None else [])
            if type(w).__name__ == "_DropWidget"]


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
        # main() lands on the Experiment plate (operator request 2026-07-28), so the
        # startup central widget IS the Experiment panel. Record whether it's the
        # active mode, and capture that panel as the reference the swap tests compare
        # the other modes against (there is no longer a bare-canvas mode to switch to).
        startup_active_experiment = (
            _action(menubar, "Experiment").text().startswith("●")
        )
        startup_central = qt_window.centralWidget()
        # Captured HERE, not in the test: both facts are about the LAUNCH, and the tests below run
        # after other tests have triggered mode switches that would build the very panels these
        # measure. `startup_targeting_panels` is how many Targeting Setup central widgets exist at
        # this moment — the launch builds it parentless and does not show it, so 1 is "built, not
        # shown" and 0 is "the build was skipped".
        startup_plate_wells = _plate_wells_in(startup_central)
        targeting_panels = _targeting_central_widgets()
        startup_targeting_panels = len(targeting_panels)
        startup_central_is_targeting = startup_central in targeting_panels
        yield Ctx(v, qt_window, menubar, startup_central, startup_active_experiment,
                  startup_plate_wells, startup_targeting_panels, startup_central_is_targeting)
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


def test_startup_lands_on_the_experiment_page(ctx):
    assert ctx.startup_active_experiment, (
        "the app should open on the Experiment plate (it wasn't the active mode at startup)"
    )


def test_the_plate_and_not_targeting_setup_is_the_startup_central_widget(ctx):
    """Identified POSITIVELY — the central widget holds the 24-well plate — and negatively against the
    Targeting Setup panel by identity, not by a missing group box.

    The first version of this test asserted ``not _has_groupbox(central, "1. Load Bright Field")``.
    The Targeting Setup central widget is a ``_DropWidget`` that carries no such group box either (it
    only appears once a bright field has been loaded), so the assertion was true in BOTH modes:
    mutating the launch to land on Targeting Setup left this test green while the regression it is
    named for was present.
    """
    assert ctx.startup_central is not None, "no central widget after startup"
    assert ctx.startup_central_is_targeting is False, (
        "the Targeting Setup panel was central at startup, not the Experiment plate"
    )
    assert ctx.startup_plate_wells is not None, (
        f"the startup central widget ({type(ctx.startup_central).__name__}) holds no 24-well plate — "
        "the app did not open on the Experiment page"
    )
    assert len(ctx.startup_plate_wells) == 24, ctx.startup_plate_wells
    assert ctx.startup_plate_wells[0] == "A1" and ctx.startup_plate_wells[-1] == "D6"


def test_the_targeting_setup_panel_is_still_built_at_startup(ctx):
    """Landing on the plate must not skip BUILDING Targeting Setup.

    Its ``open()`` is what creates and publishes the shared ``AppState`` — the object the Experiment
    page holds typed plate parameters in, and the one the window title is refreshed from. The panel is
    built PARENTLESS and simply not shown, so the main window's Qt tree cannot answer this; the
    application's widget list can, and a launch that skipped the build has no Targeting Setup central
    widget in existence at all.

    Not the window title, which is what this test used to read: ``napari.Viewer(title="Raman Cell
    Explorer", show=False)`` sets that string unconditionally at viewer construction, long before any
    panel exists, and the no-session/no-experiment title ``_update_window_title`` produces is that
    same bare string. Deleting ``build_targeting_setup()`` from the launch left the title assertion
    GREEN on a real boot while ``targeting_shared["state"]`` was None — the exact silent
    parameter-loss this guards.
    """
    assert ctx.startup_targeting_panels == 1, (
        f"{ctx.startup_targeting_panels} Targeting Setup panel(s) existed at startup; expected "
        "exactly one — built (so the shared AppState the Experiment page writes into exists) and "
        "not shown"
    )


def test_targeting_setup_is_immediately_after_file(ctx):
    labels = [_norm(a.text()) for a in ctx.menubar.actions()]
    assert "File" in labels, labels
    fi = labels.index("File")
    assert fi + 1 < len(labels) and labels[fi + 1] == "Targeting Setup", (
        f"Targeting Setup should sit immediately right of File; menubar = {labels}"
    )


def test_the_file_menu_shows_exactly_this_apps_entries(ctx):
    """The File menu is exactly ``napari_explorer.FILE_MENU_ENTRIES`` — New Experiment (2026-10-20), then
    Save As and Open Experiment, both acting on the EXPERIMENT FOLDER (operator decision 2026-07-28) — then
    the Open Recent submenu (2026-10-19). Session ``.zip`` save/open moved to the
    menubar's corner buttons; napari's own File actions stay hidden (still present, just not shown).

    Read from the module constant rather than re-typed here: a literal list in this file, which SKIPS
    on any box without a GL context, is a copy that silently rots. What the entries actually DO — and
    that the session buttons still exist — is asserted in ``test_napari_explorer_helpers.py``; this is
    the boot-level check that they reach the real menu and that napari's do not.
    """
    from raman.app import napari_explorer as _ne
    file_menu = None
    for a in ctx.menubar.actions():
        if a.menu() and _norm(a.text()).lower() == "file":
            file_menu = a.menu()
            break
    assert file_menu is not None, "could not find the File menu"
    file_menu.aboutToShow.emit()            # the prune runs on show; assert what the operator sees
    visible = [_norm(a.text()) for a in file_menu.actions()
               if a.isVisible() and not a.isSeparator()]
    assert visible == list(_ne.FILE_MENU_ENTRIES) + [_ne.OPEN_RECENT_MENU], visible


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
    assert central is not ctx.startup_central, "Explore did not take over the central area"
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
    assert central is not ctx.startup_central, "Results did not take over the central area"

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
