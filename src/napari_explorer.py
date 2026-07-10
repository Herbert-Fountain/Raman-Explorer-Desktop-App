"""
napari_explorer.py — the single-cell Raman + fluorescence desktop app (PySide6 / napari).

A full-window, session-based workflow for overlaying a WITec Raman area scan with
separately-acquired fluorescence images and analyzing the measured cells. The menu bar
exposes four modes, worked left-to-right:

  Targeting Setup — load the bright-field image, segment cells (Cellpose), mark the Raman
                    scan corners, and load the scan to determine which cells were measured.
  Explore         — inspect the targeted data cell by cell (per-cell spectra + gating).
  Results         — cluster/visualize the measured population (PCA/UMAP/t-SNE, heatmaps,
                    group statistics), with selection synced onto the cell image.
  Help            — this in-app reference.

State + data flow through a typed AppState and the Explore/Results/Targeting window
controllers (explore_window.py / results_window.py / targeting_window.py); a session is
saved/restored as a single .zip.

CLI:
    python src/napari_explorer.py --config configs/config.yaml
"""
from __future__ import annotations

import os as _os

# Disable numba's colorama-based error-message highlighting BEFORE numba is ever
# imported (numba/core/errors.py reads this env var at import time). Without it, numba
# takes its colorama path (ColorShell.__init__ -> colorama.init() -> a ctypes Windows
# console API call). numba is imported lazily on the "embed-precompute" background
# thread (UMAP), so that first-time init ran on a worker thread and, when a cyclic-GC
# pass fired mid-winapi-call, produced a "Windows fatal exception: access violation"
# that aborted the whole app (captured in logs/crash.log, 2026-07-05 17:53). With
# highlighting off, numba uses NOPColorScheme and never touches colorama — verified:
# type(numba.core.errors.termcolor()) becomes NOPColorScheme and ColorShell is never
# defined. Highlighted numba tracebacks are a dev nicety we don't rely on.
_os.environ.setdefault("NUMBA_DISABLE_ERROR_MESSAGE_HIGHLIGHTING", "1")

# Pin the Qt binding to PySide6 BEFORE qtpy is imported. The app is built and tested on
# PySide6, but qtpy auto-selects PyQt5 first when it is present — and an unrelated package
# (e.g. micro-sam / napari plugins) can pull PyQt5 into the environment, which would then
# hijack the binding and can break napari + this app. Pinning here makes the choice
# deterministic regardless of what else is installed. (setdefault → a user override wins.)
_os.environ.setdefault("QT_API", "pyside6")

import time as _time
_T_START = _time.perf_counter()
# Startup timing diagnostics are OFF by default (quiet logs). To re-profile the
# startup phases, set the env var RAMAN_STARTUP_TIMING=1 before launching, e.g.
#   set RAMAN_STARTUP_TIMING=1 && python src\napari_explorer.py --config ...
# and the [timing] lines reappear in app_log.txt. See project memory / docs.
_TIMING_ON = bool(_os.environ.get("RAMAN_STARTUP_TIMING"))

# Bound HERE, not further down with the other local imports, because `_t_mark` below is called at
# MODULE level (immediately after the heavy imports) and would otherwise raise NameError on `_logger`
# — but only when RAMAN_STARTUP_TIMING is set, so no ordinary run and no test would ever reveal it.
# `app_logging` imports nothing but stdlib logging/os/sys, so hoisting it costs no startup time.
from app_logging import get_logger as _get_logger

_logger = _get_logger("app")


def _t_mark(msg):
    """Startup timing marker — prints '[timing] +<elapsed>s  <msg>' to stdout
    (captured to app_log.txt), but ONLY when RAMAN_STARTUP_TIMING is set.
    No-op otherwise, so normal launches stay quiet."""
    if not _TIMING_ON:
        return
    _logger.info(f"[timing] +{_time.perf_counter() - _T_START:6.2f}s  {msg}")


import argparse
import sys
from pathlib import Path


def _force_utf8_stdio():
    """Make stdout/stderr UTF-8 so debug prints containing non-ASCII (e.g. the
    '→' / 'µ' / '×' that pepper our log strings) can't crash on Windows, whose
    default console/file codec is cp1252 ('charmap') and raises
    UnicodeEncodeError on those characters mid-callback. `errors="replace"` is a
    belt-and-suspenders fallback. Guarded: a no-op when a stream is absent
    (pythonw) or doesn't support reconfigure (e.g. pytest's capture object)."""
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass  # pre-logging: _force_utf8_stdio runs before sys.path/app_logging are set up


_force_utf8_stdio()

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).parent))
from register_landmarks import resolve_paths

_t_mark("top-level imports complete (numpy + local modules + heavy deps)")


# --- Crash capture -----------------------------------------------------------
# Native crashes (segfault / abort / "wrapped C/C++ object deleted" fatal) that a
# Python `except` can never catch, plus unhandled Python exceptions, are logged to
# <repo>/logs/crash.log so a trace survives a double-click launch with no console.
# Implementation extracted to crash_logging.py (behaviour unchanged).
from crash_logging import (install_crash_logging as _install_crash_logging,
                           wrap_excepthook as _wrap_excepthook,
                           write_session_end as _write_session_end)

# `_logger` is bound near the top of this module, above `_t_mark`'s first call site.

# Headless GUI-capture seam (test-support, see gui_capture.py). Normally None. A capture tool sets this
# to a callable BEFORE calling main(); when set, main() builds the entire app as usual but, instead of
# showing the window + entering napari.run(), hands the live objects to the callback and returns. Lets
# the offscreen GUI harness drive + screenshot the REAL wired app (no window ever appears on screen).
_CAPTURE_READY = None


def hide_in_capture(widget):
    """Flag a transient top-level window (splash, ``QProgressDialog``) ``WA_DontShowOnScreen`` when
    running under the headless GUI-capture harness, so it paints invisibly instead of flashing on the
    user's real screen. A no-op in normal interactive runs.

    ``WA_DontShowOnScreen`` does NOT inherit from a parent window, so even a dialog parented to the
    (already-hidden) main window is its own native top-level and must be flagged individually — which
    is why the busy/progress dialogs leaked onto the screen during captures while the main window did
    not. Best-effort; never raises."""
    if _CAPTURE_READY is None:
        return
    try:
        from qtpy.QtCore import Qt as _Qt_hc
        widget.setAttribute(_Qt_hc.WA_DontShowOnScreen, True)
    except Exception:
        _logger.debug("flagging capture widget wa_dontshowonscreen", exc_info=True)


def main():
    # Install crash capture FIRST — before any window, import, or data load — so
    # an early or silent close still leaves a trace in <repo>/logs/crash.log.
    try:
        _install_crash_logging()
    except Exception:
        _logger.debug("installing crash logging", exc_info=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)

    # ---- App identity (BEFORE the first window) ------------------------------
    # Windows groups taskbar buttons by AppUserModelID and shows THAT identity's
    # icon. It must be set before the process creates its first top-level window
    # (the splash below, then napari's window) — otherwise the taskbar has
    # already grouped the process under python.exe and shows the generic Python
    # icon. So set it first, before the QApplication + splash are created.
    _icon_path = str(Path(__file__).resolve().parent.parent / "raman_icon.ico")
    try:
        import os as _os_aid
        if _os_aid.name == "nt":
            import ctypes as _ct_aid
            _ct_aid.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "Cornell.RamanCellExplorer")
    except Exception:
        _logger.debug("setting windows app user model id for taskbar icon", exc_info=True)

    # ---- Early loading splash ------------------------------------------------
    # Show a "Loading…" window the INSTANT the app starts — before the heavy
    # data load, `import napari`, and the ~2 s napari.Viewer() construction.
    # Without it the user double-clicks and stares at a blank screen for ~3 s,
    # which reads as "frozen". We create the QApplication here ourselves;
    # napari.Viewer() below detects and REUSES this same instance (napari's
    # get_app() returns the existing QApplication), so nothing is duplicated.
    # The splash is closed right before napari.run() at the end of main().
    _splash = None
    try:
        from qtpy.QtCore import Qt as _SQt
        from qtpy.QtWidgets import QApplication as _SQApp, QLabel as _SQLabel
        # napari sets AA_ShareOpenGLContexts BEFORE it creates the QApplication
        # (vispy needs it for GL-context sharing). Since we're creating the app
        # first to show this splash early, set the same attribute here so
        # napari/vispy GL behaviour is identical to the napari-creates-app path.
        try:
            _SQApp.setAttribute(
                _SQt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        except Exception:
            _logger.debug("setting aa_shareopenglcontexts application attribute", exc_info=True)
        _sapp = _SQApp.instance() or _SQApp([])
        # Set the app-wide window icon NOW (before any window is shown) so the
        # splash and every later window — including napari's — inherit the custom
        # icon rather than the default. Re-asserted on the main window later.
        try:
            import os as _os_ic0
            if _os_ic0.path.exists(_icon_path):
                from qtpy.QtGui import QIcon as _QIcon0
                _sapp.setWindowIcon(_QIcon0(_icon_path))
        except Exception:
            _logger.debug("setting app-wide splash window icon", exc_info=True)
        # Skip the VISIBLE splash under the headless GUI-capture harness (gui_capture sets
        # _CAPTURE_READY before main()). The main window is flagged WA_DontShowOnScreen, but this
        # splash is a separate top-level window that would otherwise flash on the real screen during
        # an offscreen capture. The QApplication/icon/GL setup above still runs (the app needs it).
        if _CAPTURE_READY is None:
            _splash = _SQLabel(
                "Raman Cell Explorer\n\nLoading… preparing viewer, please wait.")
            _splash.setAlignment(_SQt.AlignmentFlag.AlignCenter)
            _splash.setStyleSheet(
                "background: #1e1e1e; color: #f0f0f0; font-size: 18px;"
                " border: 1px solid #555;")
            _splash.setWindowFlags(
                _SQt.WindowType.SplashScreen
                | _SQt.WindowType.FramelessWindowHint
                | _SQt.WindowType.WindowStaysOnTopHint)
            _splash.resize(560, 240)
            try:
                _scr = _SQApp.primaryScreen().availableGeometry()
                _splash.move(_scr.center().x() - 280, _scr.center().y() - 120)
            except Exception:
                _logger.debug("centering splash on primary screen", exc_info=True)
            _splash.show()
            _sapp.processEvents()
            _t_mark("early loading splash shown")
    except Exception as _exc:
        _logger.debug(f"[splash] early splash skipped: {_exc}")
        _splash = None

    # ----- Napari viewer setup ----------------------------------------------
    # Import here so the rest of the file is testable without Qt installed.
    import napari   # noqa: E402

    _t_mark("data loaded; napari imported; constructing Viewer")
    _logger.info(f"[napari_explorer] starting napari (PySide6 backend)...")
    # Create the viewer HIDDEN (show=False) so the user never sees napari's
    # blank canvas painting while main() builds all the panels. We show the
    # fully-built window (and drop the splash) right before napari.run().
    viewer = napari.Viewer(title="Raman Cell Explorer", show=False)
    _t_mark("napari.Viewer() object constructed")
    # Light theme by default — switch with viewer.theme = "dark" in console
    # if you prefer the dark UI later.
    viewer.theme = "light"
    # Open at a size that fits image + layer panel + right-docked spectra
    # without anything being squished. Tweak via the window's native resize
    # handle once running.
    try:
        viewer.window.resize(1800, 1050)
    except Exception:
        # Older napari API path — go through the Qt window directly.
        try:
            viewer.window._qt_window.resize(1800, 1050)
        except Exception:
            _logger.debug("resizing napari viewer window via fallback qt path", exc_info=True)

    # App identity / icon — make the taskbar + title-bar icon match the desktop
    # shortcut (raman_icon.ico) instead of the generic Python icon. On Windows
    # the taskbar groups by AppUserModelID, so we set an explicit one or the
    # icon is ignored and the process shows under python.exe.
    try:
        import os as _os_ic
        _icon_path = _os_ic.path.join(
            _os_ic.path.dirname(_os_ic.path.dirname(_os_ic.path.abspath(__file__))),
            "raman_icon.ico")
        if _os_ic.name == "nt":
            try:
                import ctypes as _ct
                _ct.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "Cornell.RamanCellExplorer")
            except Exception:
                _logger.debug("setting windows taskbar app user model id failed", exc_info=True)
        if _os_ic.path.exists(_icon_path):
            from qtpy.QtGui import QIcon as _QIcon
            from qtpy.QtWidgets import QApplication as _QApp_ic
            _ic = _QIcon(_icon_path)
            _app_ic = _QApp_ic.instance()
            if _app_ic is not None:
                _app_ic.setWindowIcon(_ic)
            try:
                viewer.window._qt_window.setWindowIcon(_ic)
            except Exception:
                _logger.debug("setting napari window icon failed", exc_info=True)
    except Exception as _ic_e:
        _logger.debug(f"[napari_explorer] app icon not set: {_ic_e}")

    # Splash is now created EARLY (top of main(), before the heavy napari
    # import + Viewer construction) so the user gets immediate feedback. Just
    # refresh/raise it here so it repaints cleanly after the viewer work.
    if _splash is not None:
        try:
            from qtpy.QtWidgets import QApplication as _SQApp
            _splash.raise_()
            _SQApp.processEvents()
        except Exception:
            _logger.debug("raising/refreshing the splash screen failed", exc_info=True)

    _t_mark("icon + splash refreshed")
    # Force a full repaint whenever the window is re-activated or its state
    # changes (e.g. after the monitor sleeps/wakes, or minimize→restore).
    # Windows can otherwise leave stale backing-store pixels behind, showing
    # ghosted / doubled panels until the next interaction. update() on the
    # central widget cascades the repaint to all its children (BF + plots).
    try:
        from qtpy.QtCore import (QObject as _RObject, QEvent as _REvent,
                                 QTimer as _RTimer)
        from qtpy.QtWidgets import (QAbstractScrollArea as _RScroll,
                                    QApplication as _RApp)

        # Coalesce a burst of wake/expose events into ONE synchronous repaint ~60 ms
        # after the last one, so the window has finished re-exposing / resizing before
        # we force pixels (repainting mid-resize would just leave a new stale frame).
        _repaint_timer = _RTimer(); _repaint_timer.setSingleShot(True)
        _repaint_timer.setInterval(60)
        # A SECOND, later pass: a monitor wake / DPI change can re-expose the window in
        # stages, so a single 60 ms repaint can land while it is still settling and leave
        # the ghost. Repainting again ~300 ms later catches that.
        _repaint_timer2 = _RTimer(); _repaint_timer2.setSingleShot(True)
        _repaint_timer2.setInterval(300)

        def _full_repaint():
            # Force a full, SYNCHRONOUS re-render over any stale backing store left after
            # the monitor slept, the session locked, the window moved between monitors, or
            # a minimize / alt-tab return — which can leave DOUBLED / GHOSTED panels. A
            # plain repaint() can just blit the stale buffer, so toggle updates-enabled
            # first (marks the whole widget tree dirty → truly re-rendered), THEN repaint
            # the window, the central widget, every scroll/graphics viewport, and the
            # vispy canvas. (pyqtgraph is useOpenGL=False → each viewport keeps its own
            # raster backing store, so the viewports are repainted explicitly.)
            try:
                _qtw = viewer.window._qt_window
                _qtw.setUpdatesEnabled(False); _qtw.setUpdatesEnabled(True)
                _qtw.repaint()
                cw = _qtw.centralWidget()
                if cw is not None:
                    cw.setUpdatesEnabled(False); cw.setUpdatesEnabled(True)
                    cw.repaint()
                for _sa in _qtw.findChildren(_RScroll):
                    try:
                        _sa.viewport().repaint()
                    except Exception:
                        _logger.debug("repainting a scroll-area viewport failed", exc_info=True)
                try:
                    viewer.window.qt_viewer.canvas.native.update()
                except Exception:
                    _logger.debug("updating the vispy canvas failed", exc_info=True)
            except Exception:
                _logger.debug("full window repaint pass failed", exc_info=True)
        _repaint_timer.timeout.connect(_full_repaint)
        _repaint_timer2.timeout.connect(_full_repaint)

        def _kick_repaint():
            try:
                _repaint_timer.start(); _repaint_timer2.start()
            except Exception:
                _logger.debug("starting the repaint timers failed", exc_info=True)

        # Window-level triggers: minimize→restore, alt-tab activate, show, AND geometry
        # changes (resize / move — the case where a monitor wake resizes/moves the window
        # and leaves the old frame behind, i.e. the doubled panels).
        class _RepaintOnWake(_RObject):
            def eventFilter(self, obj, ev):
                try:
                    if ev.type() in (_REvent.Type.WindowActivate,
                                     _REvent.Type.WindowStateChange,
                                     _REvent.Type.Show, _REvent.Type.Resize,
                                     _REvent.Type.Move):
                        _kick_repaint()
                except Exception:
                    _logger.debug("repaint-on-wake event filter failed", exc_info=True)
                return False

        _repaint_on_wake = _RepaintOnWake()
        viewer.window._qt_window.installEventFilter(_repaint_on_wake)

        # App-level: when the monitor sleeps/wakes or the session locks/unlocks, the
        # window usually stays active + un-minimized, so NONE of the window events above
        # fire — that "came back after being away → ghosted/doubled panels" case. Those
        # do deliver an Expose to the window's QWindow and an ApplicationStateChange when
        # focus returns; catch both application-wide (cheap — only two types act).
        class _RepaintOnExpose(_RObject):
            def eventFilter(self, obj, ev):
                try:
                    _t = ev.type()
                    if _t == _REvent.Type.ApplicationStateChange:
                        _kick_repaint()
                    elif _t == _REvent.Type.Expose:
                        _wh = viewer.window._qt_window.windowHandle()
                        if _wh is not None and obj is _wh:
                            _kick_repaint()
                except Exception:
                    _logger.debug("repaint kick on expose/app-state-change skipped", exc_info=True)
                return False

        _repaint_on_expose = _RepaintOnExpose()
        _RApp.instance().installEventFilter(_repaint_on_expose)

        # GUARANTEED manual escape hatch: F5 forces the full repaint immediately, so if a
        # ghost/double ever slips past every automatic trigger the user can clear it with
        # one key. (Also a diagnostic: if F5 clears it, it's a stale-buffer paint issue.)
        try:
            from qtpy.QtGui import QKeySequence
            try:
                from qtpy.QtGui import QShortcut          # Qt6 / PySide6
            except Exception:
                from qtpy.QtWidgets import QShortcut      # older bindings
            _refresh_shortcut = QShortcut(QKeySequence("F5"),
                                          viewer.window._qt_window)
            _refresh_shortcut.activated.connect(_full_repaint)
        except Exception:
            _logger.debug("f5 full-repaint shortcut not installed", exc_info=True)
    except Exception as _exc:
        _logger.debug(f"[repaint] wake filter install failed: {_exc}")

    # ---- Shared Qt / pyqtgraph imports + plot theme (hoisted out of the removed Setup
    # body; consumed by the live Results/Targeting analysis builders below) ----
    import pyqtgraph as pg
    from qtpy.QtCore import Qt, QSize, QTimer, QObject, QEvent
    from qtpy.QtGui import QFont
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QDoubleSpinBox,
        QApplication, QScrollArea, QSpinBox, QCheckBox,
    )

    # White-background theme for both pyqtgraph plots, set BEFORE any plot
    # is created (configs are baked in at widget-create time). Foreground
    # black makes axes/labels/ticks readable on the white background.
    pg.setConfigOptions(antialias=True, useOpenGL=False,
                        background="w", foreground="k")

    # Shared font for tick labels — sized large enough to read at the
    # window scale we're working with (1800px wide window).
    _tick_font = QFont()
    _tick_font.setPointSize(10)
    _label_css = {"font-size": "11pt", "color": "k"}

    # ===== Shared analysis-panel builders ================================
    # PCA / Clustering / Heatmap / Group-Stats / Ask tab builders, shared by the
    # live Results mode (see _make_analysis_panel below). These were also the
    # content of the old hidden Analysis dock mode, now removed.
    from qtpy.QtWidgets import QTabWidget

    # ----- Shared helpers for Clustering sub-tabs -------------------------
    def _placeholder(msg):
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lbl

    def _color_for_cid(cid_int, ctx=None):
        """Group/selection palette (same as main scatter).

        ``ctx`` is the analysis context (see ``_make_analysis_panel``); we read
        the context's own selection sets (the Results tab, backed by the Explore
        bright-field)."""
        ga = ctx.group_a
        gb = ctx.group_b
        sel = ctx.selected
        if cid_int in ga:
            return (214, 39, 40, 200)
        if cid_int in gb:
            return (44, 160, 44, 200)
        if cid_int in sel:
            return (0, 200, 255, 200)
        return (80, 80, 80, 160)

    def _silhouette_indicator_html(score):
        """Return colored-dot + descriptor for a silhouette score, using
        the standard Kaufman & Rousseeuw (1990) interpretation thresholds:
            > 0.7  strong structure
            > 0.5  reasonable structure
            > 0.25 weak / could be artificial
            ≤ 0.25 poor / no substantial structure
        Returns HTML so QLabel renders the ● in color inline with the
        rest of the silhouette text. Thresholds documented in the Help tab."""
        if not np.isfinite(score):
            return "<span style='color: gray;'>● N/A</span>"
        if score > 0.7:
            color, word = "#2ca02c", "Strong Clustering"
        elif score > 0.5:
            color, word = "#7fbf3f", "Reasonable Clustering"
        elif score > 0.25:
            color, word = "#ff9f00", "Weak Clustering"
        else:
            color, word = "#d62728", "Poor Clustering"
        return f"<span style='color: {color}; font-weight: bold;'>● {word}</span>"

    # All live embedding scatters — list of dicts {"dots", "base_spots", "ids"}.

    def _apply_selection_to_scatter(entry, ctx=None):
        """Re-render one embedding scatter with cyan pen + larger size on
        currently-selected cells. Called per-entry from the selection-refresh
        cascade so all open embeddings stay in sync with image selection."""
        sel = ctx.selected
        new_spots = []
        for i, base in enumerate(entry["base_spots"]):
            cid = int(entry["ids"][i])
            spot = dict(base)
            if cid in sel:
                spot["pen"] = pg.mkPen("cyan", width=2)
                spot["size"] = 14
            else:
                spot["pen"] = pg.mkPen(None)
                spot["size"] = 10
            new_spots.append(spot)
        entry["dots"].setData(new_spots)

    def _embedding_widget(coords, ids, x_label, y_label, color_overrides=None,
                          ctx=None):
        """Generic 2-D embedding scatter — used by all four methods.
        color_overrides (per-cell) supersedes the group/selection palette
        (used by PCA + K-means to color by cluster ID). Dots are clickable
        and selection-aware: clicking toggles the cell in the context selection,
        the cyan outline appears on the image, AND the dot itself gets a
        cyan pen + larger size (matching the cell-side outline)."""
        plot = pg.PlotWidget()
        plot.setLabel("bottom", x_label, **_label_css)
        plot.setLabel("left",   y_label, **_label_css)
        plot.showGrid(x=True, y=True, alpha=0.3)
        plot.getPlotItem().layout.setContentsMargins(15, 10, 15, 10)
        # Constrain to square-ish bounds so all embedding scatters share
        # the same visual footprint. Range is 420-560 px so the plot
        # adapts to dock width but stays close to square.
        plot.setMinimumSize(QSize(420, 420))
        plot.setMaximumSize(QSize(560, 560))
        _analysis_plot_polish(plot)
        # Selection plumbing — read the context's own sets (Results). `sel`/`colors`
        # are the SAME objects the rest of that context mutates, so set operations
        # below stay in sync. `do_refresh` repaints the owning view (the Explore BF);
        # `reg` is the per-context scatter registry.
        sel        = ctx.selected
        colors     = ctx.selected_colors
        do_refresh = ctx.refresh
        reg        = ctx.scatters
        diag       = getattr(ctx, "print_diag", None)
        # Build base spots (position + base color). Pen + size get added
        # in _apply_selection_to_scatter based on current selection.
        base_spots = []
        for i, cid in enumerate(ids):
            cid_i = int(cid)
            col = color_overrides[i] if color_overrides else _color_for_cid(cid_i, ctx)
            base_spots.append({"pos": (float(coords[i, 0]), float(coords[i, 1])),
                               "data": cid_i, "brush": pg.mkBrush(col)})
        dots = pg.ScatterPlotItem(
            hoverable=True,
            hoverPen=pg.mkPen("cyan", width=2), hoverBrush=pg.mkBrush("white"),
        )

        # Build the entry first so the click handler can read cluster-mode
        # state via closure. _add_clustering_overlay later writes into
        # entry["_cluster_labels"] and entry["_select_cluster_btn"] when the
        # user picks a clustering method — the click handler then auto-switches
        # to "toggle whole cluster" mode without any rewiring.
        entry = {"dots": dots, "base_spots": base_spots, "ids": ids,
                 "_cluster_labels": None, "_select_cluster_btn": None}

        def _on_dot_clicked(plot_item, points):
            if not len(points):
                return
            btn = entry.get("_select_cluster_btn")
            labels = entry.get("_cluster_labels")
            in_cluster_mode = (btn is not None and btn.isChecked()
                               and labels is not None)
            if in_cluster_mode:
                # Use the first clicked dot to identify the target cluster,
                # then toggle every cell with that same cluster label.
                cid_clicked = int(points[0].data())
                try:
                    idx = list(entry["ids"]).index(cid_clicked)
                except ValueError:
                    return
                target = int(labels[idx])
                cluster_cids = {
                    int(c) for i, c in enumerate(entry["ids"])
                    if int(labels[i]) == target
                }
                # Match the cluster's palette color so the image-canvas
                # outline matches the dot color the user clicked. -1 is the
                # HDBSCAN noise bucket (grey in the embedding plot).
                if target == -1:
                    cluster_rgba_01 = (128/255, 128/255, 128/255, 1.0)
                else:
                    pal = _cluster_palette[target % len(_cluster_palette)]
                    cluster_rgba_01 = (pal[0]/255, pal[1]/255, pal[2]/255, 1.0)
                # Whole-cluster toggle: if any member is currently selected,
                # remove them all; otherwise add them all.
                if cluster_cids & sel:
                    sel.difference_update(cluster_cids)
                    # Color cleanup happens in _selection_overlay_image_only.
                    _logger.debug(f"[cluster-deselect] cluster {target}: "
                          f"removed {len(cluster_cids)} cells")
                else:
                    sel.update(cluster_cids)
                    for cid in cluster_cids:
                        colors[cid] = cluster_rgba_01
                    _logger.debug(f"[cluster-select] cluster {target}: "
                          f"added {len(cluster_cids)} cells "
                          f"(outline RGB={tuple(int(c*255) for c in cluster_rgba_01[:3])})")
            else:
                for p in points:
                    cid = int(p.data())
                    _logger.debug(f"[clustering-click] cell {cid}")
                    if diag is not None:
                        diag(cid)
                    if cid in sel:
                        sel.discard(cid)
                    else:
                        sel.add(cid)
            do_refresh()
        dots.sigClicked.connect(_on_dot_clicked)
        plot.addItem(dots)

        # Register this scatter so selection refreshes can re-style its dots.
        reg.append(entry)
        _apply_selection_to_scatter(entry, ctx)  # initial paint reflects current selection
        return plot

    def _analysis_plot_polish(plot):
        """Shared polish for every Analysis-tab plot: disable autoSIPrefix
        (the '(x0.001)' annotation that widens labels off the white area),
        apply the standard tick font, and defer a centering pass so labels
        sit centered on the ViewBox rather than the AxisItem extent."""
        plot.getAxis("left").enableAutoSIPrefix(False)
        plot.getAxis("bottom").enableAutoSIPrefix(False)
        plot.getAxis("left").setStyle(tickFont=_tick_font)
        plot.getAxis("bottom").setStyle(tickFont=_tick_font)

        def _recenter():
            try:
                vb = plot.plotItem.vb
                vb_rect = vb.sceneBoundingRect()
                bot = plot.getAxis("bottom").label
                b_rect = bot.sceneBoundingRect()
                bot.setPos(
                    bot.pos().x() + (vb_rect.center().x() - b_rect.center().x()),
                    bot.pos().y(),
                )
                lft = plot.getAxis("left").label
                l_rect = lft.sceneBoundingRect()
                lft.setPos(
                    lft.pos().x(),
                    lft.pos().y() + (vb_rect.center().y() - l_rect.center().y()),
                )
            except Exception:
                _logger.debug("axis label recentering skipped", exc_info=True)
        QTimer.singleShot(0, _recenter)

    def _make_scree_widget(var_pct):
        """Compact bar plot of variance explained per PC. Goes below the
        scatter in PCA-based tabs as a quantitative diagnostic."""
        plot = pg.PlotWidget()
        plot.setMinimumHeight(140)
        plot.setMaximumHeight(170)
        plot.setLabel("bottom", "PC #", **_label_css)
        plot.setLabel("left",   "Variance (%)", **_label_css)
        plot.getPlotItem().layout.setContentsMargins(10, 5, 15, 5)
        _analysis_plot_polish(plot)
        bars = pg.BarGraphItem(
            x=np.arange(1, len(var_pct) + 1, dtype=float),
            height=var_pct.astype(float),
            width=0.7,
            brush=pg.mkBrush(80, 80, 80, 180),
            pen=pg.mkPen(None),
        )
        plot.addItem(bars)
        return plot

    def _make_loadings_widget(components, wavenumbers):
        """Stacked PC1 + PC2 loadings vs wavenumber. Each PC is a linear
        combination of wavenumber intensities — the loading curve directly
        tells you which spectral regions drive that PC (interpretation).
        Legend is rendered as an external QLabel above the plot so it
        never occludes a data line."""
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)

        legend = QLabel(
            "<span style='color: #1f77b4; font-weight: bold;'>● PC1</span>"
            "    "
            "<span style='color: #ff7f0e; font-weight: bold;'>● PC2</span>"
        )
        legend.setAlignment(Qt.AlignmentFlag.AlignRight)
        legend.setStyleSheet("padding-right: 12px;")
        layout.addWidget(legend)

        plot = pg.PlotWidget()
        plot.setMinimumHeight(140)
        plot.setMaximumHeight(170)
        plot.setLabel("bottom", "Wavenumber (cm⁻¹)", **_label_css)
        plot.setLabel("left",   "Loading", **_label_css)
        plot.getPlotItem().layout.setContentsMargins(10, 5, 15, 5)
        _analysis_plot_polish(plot)
        plot.showGrid(x=True, y=True, alpha=0.3)
        # Zero reference line — loadings above 0 contribute positively,
        # below 0 negatively. Crossings tell you "neutral" wavenumbers.
        zero = pg.InfiniteLine(
            pos=0, angle=0,
            pen=pg.mkPen((150, 150, 150, 150), style=Qt.PenStyle.DashLine),
        )
        plot.addItem(zero)
        # No pg.addLegend() — the colored QLabel above serves as the legend,
        # always outside the plot area and never covering data lines.
        plot.plot(wavenumbers, components[0],
                  pen=pg.mkPen((31, 119, 180), width=1.5))
        plot.plot(wavenumbers, components[1],
                  pen=pg.mkPen((255, 127, 14), width=1.5))
        layout.addWidget(plot)
        return container

    # ----- Embedding cache (UMAP/t-SNE coords saved to disk) -------------
    import threading as _emb_threading
    import embedding_cache as _ec
    _embed_cache_lock = _emb_threading.Lock()   # single writer for the shared npz

    def _embedding_cache_path(ctx=None):
        # Results supplies its own cache path via ctx.cache_path() — which may return
        # None to disable on-disk caching for session-scoped targeted scans.
        return ctx.cache_path() if ctx is not None else None

    _data_fingerprint = _ec.data_fingerprint   # extracted -> embedding_cache (E3)

    def _cache_load_embedding(method, params, spec, ctx=None):
        return _ec.load_embedding(_embedding_cache_path(ctx), method, params, spec,
                                  lock=_embed_cache_lock)

    def _cache_save_embedding(method, params, spec, coords, ctx=None):
        _ec.save_embedding(_embedding_cache_path(ctx), method, params, spec, coords,
                           lock=_embed_cache_lock)

    # ----- Embedding params + fit (single source of truth) --------------
    # Both the on-demand _build_umap/_build_tsne AND the background precompute use
    # these, so their cache keys (params_str) and fits are guaranteed identical —
    # the precomputed coords are found by the sub-tab that later opens.
    _embedding_params_str = _ec.embedding_params_str   # extracted -> embedding_cache (E3)

    _embedding_fit = _ec.embedding_fit   # extracted -> embedding_cache (E3)

    # ----- Background embedding precompute ------------------------------
    # Fit UMAP + t-SNE as soon as band data loads (ONE worker thread, sequential so
    # the shared npz cache has a single writer) and cache them, so the Clustering
    # sub-tabs open instantly instead of waiting for a click. A persistent signal
    # lets any open "Computing…" sub-tab refresh when a method lands — emitted from
    # the worker, delivered on the main thread (the worker never touches Qt).
    from qtpy.QtCore import QObject as _EmbQObject, Signal as _EmbSignal

    class _EmbedPrecomputeSignals(_EmbQObject):
        done = _EmbSignal(str)          # method name just written to the cache

    _embed_signals = _EmbedPrecomputeSignals()
    _embed_precompute = {"token": None, "in_flight": False, "status": {}}
    # The Clustering widget is rebuilt on every Results entry; rather than connect a
    # new handler to the persistent signal each time (which would accumulate stale
    # connections into deleted widgets), the signal is connected ONCE to a dispatcher
    # that forwards to whatever the *current* Clustering widget registered here.
    _embed_refresh = {"cb": None}

    def _embed_dispatch(_method):
        cb = _embed_refresh.get("cb")
        if callable(cb):
            try:
                cb(_method)
            except Exception:
                _logger.debug("embedding overlay refresh dispatch to clustering widget skipped", exc_info=True)
    _embed_signals.done.connect(_embed_dispatch)

    def _precompute_embeddings(spec, ids=None):
        """Kick off (if needed) a background fit of UMAP + t-SNE for `spec`, writing
        to the Results embedding cache. No-op when the data is unchanged and a run is
        already in flight, or when everything is already cached. Call on the main
        thread (from the band-results build)."""
        import embed_precompute as _ep
        import types as _t_emb, threading as _t_thr
        if spec is None:
            return
        spec = np.asarray(spec)
        if spec.ndim != 2 or spec.shape[0] < 4:
            return
        token = _data_fingerprint(spec)
        methods = ("umap", "tsne")
        # Write to / read from the SAME file the Results Clustering tab uses.
        _shim = _t_emb.SimpleNamespace(cache_path=_results_embcache_path)
        cached = {m for m in methods
                  if _cache_load_embedding(
                      m, _embedding_params_str(m, spec.shape[0]), spec, _shim)
                  is not None}
        todo = _ep.embed_needs_compute(methods, cached, token,
                                       _embed_precompute["token"],
                                       _embed_precompute["in_flight"])
        _embed_precompute["token"] = token
        _embed_precompute["status"] = {m: "ready" for m in cached}
        if not todo:
            _embed_precompute["in_flight"] = False
            return
        _embed_precompute["in_flight"] = True
        for _m in todo:
            _embed_precompute["status"][_m] = "pending"

        def _work(my_token=token):
            # Guard every bookkeeping write by `my_token`: if a newer band load has
            # since started its own precompute (different token), this stale worker
            # must NOT clobber the current run's in_flight/status — else opening a
            # sub-tab could see a bogus "ready"/not-in-flight and fall through to a
            # BLOCKING main-thread re-fit. The stale worker still emits `done`
            # (harmless — the fingerprint mismatch makes it a no-op for consumers).
            for m in todo:
                try:
                    coords = _embedding_fit(m, spec)
                    _cache_save_embedding(
                        m, _embedding_params_str(m, spec.shape[0]), spec, coords,
                        _shim)
                    if _embed_precompute.get("token") == my_token:
                        _embed_precompute["status"][m] = "ready"
                except Exception:
                    if _embed_precompute.get("token") == my_token:
                        _embed_precompute["status"][m] = "error"
                try:
                    _embed_signals.done.emit(m)
                except Exception:
                    _logger.debug("embedding-done signal emit skipped", exc_info=True)
            if _embed_precompute.get("token") == my_token:
                _embed_precompute["in_flight"] = False

        _t_thr.Thread(target=_work, daemon=True, name="embed-precompute").start()

    # ----- Clustering overlay (HDBSCAN / K-means on any embedding) -------
    def _add_clustering_overlay(entry, coords, container_layout, ctx=None):
        """Add a method dropdown + per-method param spin + silhouette label
        below an embedding scatter. Selecting K-means / HDBSCAN clusters
        ON THE 2-D EMBEDDING COORDS and re-colors the dots; selecting None
        restores the group/selection palette."""
        from qtpy.QtWidgets import QComboBox

        sil_label = QLabel("")
        sil_label.setStyleSheet("color: gray; padding: 2px;")
        sil_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        method_combo = QComboBox()
        method_combo.addItems(["None", "K-means", "HDBSCAN"])
        method_combo.wheelEvent = lambda e: e.ignore()

        k_lbl  = QLabel("K:")
        k_spin = QSpinBox()
        k_spin.setRange(2, 8); k_spin.setValue(3)
        k_spin.setKeyboardTracking(False)
        k_spin.wheelEvent = lambda e: e.ignore()

        msize_lbl  = QLabel("Min size:")
        msize_spin = QSpinBox()
        msize_spin.setRange(2, 50); msize_spin.setValue(5)
        msize_spin.setKeyboardTracking(False)
        msize_spin.wheelEvent = lambda e: e.ignore()

        # Select-cluster mode toggle. When checked, clicking any dot in this
        # plot selects every cell sharing that dot's cluster label (instead of
        # toggling just the clicked cell). Disabled until a clustering method
        # has actually computed labels — there's no cluster to pick from when
        # the overlay is "None". Auto-resets on method/param change because
        # the cluster IDs change too — a stale "cluster 2" no longer means the
        # same thing after re-running.
        sel_btn = QPushButton("Select cluster")
        sel_btn.setCheckable(True)
        sel_btn.setEnabled(False)
        sel_btn.setToolTip(
            "When ON, clicking a dot selects every cell in that dot's cluster "
            "(toggles the whole group on/off)."
        )
        entry["_select_cluster_btn"] = sel_btn

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Cluster overlay:"))
        controls.addWidget(method_combo)
        controls.addWidget(k_lbl)
        controls.addWidget(k_spin)
        controls.addWidget(msize_lbl)
        controls.addWidget(msize_spin)
        controls.addStretch(1)
        controls.addWidget(sel_btn)

        def _set_visibility(method):
            k_lbl.setVisible(method == "K-means")
            k_spin.setVisible(method == "K-means")
            msize_lbl.setVisible(method == "HDBSCAN")
            msize_spin.setVisible(method == "HDBSCAN")

        def _apply():
            method = method_combo.currentText()
            _set_visibility(method)
            # Reset select-cluster button on every re-cluster — labels are
            # about to change, so prior "cluster N selected" semantics no
            # longer apply. Defaults: unchecked + disabled + no labels. The
            # K-means / HDBSCAN branches re-enable on success.
            sel_btn.setChecked(False)
            sel_btn.setEnabled(False)
            entry["_cluster_labels"] = None
            if method == "None":
                # Restore base group/selection colors (recompute fresh so
                # any new group memberships are reflected).
                for i, base in enumerate(entry["base_spots"]):
                    cid = int(entry["ids"][i])
                    base["brush"] = pg.mkBrush(_color_for_cid(cid, ctx))
                sil_label.setText("")
            elif method == "K-means":
                try:
                    from sklearn.cluster import KMeans
                    from sklearn.metrics import silhouette_score
                except ImportError:
                    sil_label.setText("scikit-learn not installed")
                    return
                K = k_spin.value()
                from analysis_seed import ANALYSIS_SEED as _seed
                km = KMeans(n_clusters=K, random_state=_seed, n_init=10)
                labels = km.fit_predict(coords)
                try:
                    sil = silhouette_score(coords, labels)
                except Exception:
                    sil = float("nan")
                for i, base in enumerate(entry["base_spots"]):
                    base["brush"] = pg.mkBrush(
                        _cluster_palette[labels[i] % len(_cluster_palette)]
                    )
                sil_label.setText(
                    f"K-means K={K}  •  silhouette = {sil:.3f}  "
                    f"{_silhouette_indicator_html(sil)}"
                )
                entry["_cluster_labels"] = labels
                sel_btn.setEnabled(True)
            elif method == "HDBSCAN":
                try:
                    import hdbscan
                    from sklearn.metrics import silhouette_score
                except ImportError:
                    sil_label.setText("HDBSCAN not installed — pip install hdbscan")
                    return
                min_size = msize_spin.value()
                clusterer = hdbscan.HDBSCAN(min_cluster_size=min_size)
                labels = clusterer.fit_predict(coords)
                for i, base in enumerate(entry["base_spots"]):
                    lab = int(labels[i])
                    if lab == -1:
                        base["brush"] = pg.mkBrush((128, 128, 128, 120))  # noise
                    else:
                        base["brush"] = pg.mkBrush(
                            _cluster_palette[lab % len(_cluster_palette)]
                        )
                mask = labels != -1
                n_clust = int(len(set(labels)) - (1 if -1 in labels else 0))
                n_noise = int((labels == -1).sum())
                try:
                    sil = (silhouette_score(coords[mask], labels[mask])
                           if mask.sum() > 1 and n_clust > 1 else float("nan"))
                except Exception:
                    sil = float("nan")
                sil_label.setText(
                    f"HDBSCAN: {n_clust} clusters, {n_noise} noise (grey)"
                    f"  •  silhouette = {sil:.3f}  "
                    f"{_silhouette_indicator_html(sil)}"
                )
                entry["_cluster_labels"] = labels
                sel_btn.setEnabled(True)
            _apply_selection_to_scatter(entry, ctx)

        # Add the controls to the parented layout FIRST. This parents k_lbl /
        # k_spin / msize_lbl / msize_spin to the container widget *before*
        # _set_visibility runs. Otherwise setCurrentText below fires _apply →
        # _set_visibility → k_spin.setVisible(True) while the spinbox is still
        # parentless, and Qt shows a parentless widget made visible as a brief
        # floating top-level window (the stray flash on first Results/Analysis).
        container_layout.addLayout(controls)
        container_layout.addWidget(sil_label)

        method_combo.currentTextChanged.connect(_apply)
        k_spin.valueChanged.connect(_apply)
        msize_spin.valueChanged.connect(_apply)
        # Default to K-means so the user sees cluster coloring + a ready
        # Select-cluster button immediately on opening the tab — no extra
        # click needed to start exploring. setCurrentText fires _apply via
        # the currentTextChanged signal connected just above, which both
        # runs K-means AND updates spin-box visibility, so we don't need
        # the separate _set_visibility call any more.
        method_combo.setCurrentText("K-means")

    def _wrap_analysis_panel(scatter, metric=None, controls_layout=None):
        """Stack a square scatter + optional metric widget + optional
        controls layout vertically, centered horizontally."""
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        if metric is not None:
            layout.addWidget(metric)
        if controls_layout is not None:
            layout.addLayout(controls_layout)
        layout.addStretch(1)
        return container

    # ----- Per-method builders --------------------------------------------
    def _build_pca(ctx=None):
        """PCA scatter + cluster overlay dropdown (None / K-means / HDBSCAN)
        + scree + loadings. Clustering runs on the full n-component PCA
        representation, not just the 2D scatter coords — more info for the
        clustering algorithm than what's visible. The 2D scatter is for
        visualization only."""
        get_data = ctx.get_data
        wavenumbers = ctx.wavenumbers
        reg = ctx.scatters
        try:
            from sklearn.decomposition import PCA
        except ImportError:
            return _placeholder("PCA needs scikit-learn — pip install scikit-learn")
        spec, ids = get_data()
        if spec is None or len(spec) < 2:
            return _placeholder("Need ≥ 2 in-Raman cells with valid spectra")
        # Compute up to 10 PCs (or fewer if dataset is small) for the
        # scree plot, loadings, and (when overlay is on) for the clustering
        # input. The scatter shows just PC1 + PC2.
        n_comp = int(min(10, spec.shape[0] - 1, spec.shape[1]))
        # Seeded for the same reason as `results_snapshot`: at these shapes sklearn's
        # `svd_solver='auto'` selects the randomized solver, which draws from the global RNG unless
        # given a `random_state`. The cluster overlay below feeds on `coords_all`.
        from analysis_seed import ANALYSIS_SEED as _seed
        pca = PCA(n_components=n_comp, random_state=_seed)
        coords_all = pca.fit_transform(spec)
        var = pca.explained_variance_ratio_ * 100
        scatter = _embedding_widget(
            coords_all[:, :2], ids,
            f"PC1 ({var[0]:.1f}%)", f"PC2 ({var[1]:.1f}%)",
            ctx=ctx,
        )
        entry = reg[-1]
        scree = _make_scree_widget(var)
        loadings = _make_loadings_widget(pca.components_, wavenumbers)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        _add_clustering_overlay(entry, coords_all, layout, ctx)
        layout.addWidget(scree)
        layout.addWidget(loadings)
        layout.addStretch(1)
        return container

    _cluster_palette = [
        (31, 119, 180, 200),    # blue
        (255, 127, 14, 200),    # orange
        (44, 160, 44, 200),     # green
        (214, 39, 40, 200),     # red
        (148, 103, 189, 200),   # purple
        (140, 86, 75, 200),     # brown
        (227, 119, 194, 200),   # pink
        (127, 127, 127, 200),   # grey
    ]


    def _build_umap(ctx=None):
        get_data = ctx.get_data
        reg = ctx.scatters
        spec, ids = get_data()
        if spec is None or len(spec) < 4:
            return _placeholder("Need ≥ 4 in-Raman cells with valid spectra")
        # Try cache first (saves the ~5-30 sec UMAP fit on subsequent runs
        # with the same data + params, incl. the background precompute). Cache
        # invalidates automatically when spectra change (fingerprint differs).
        params_str = _embedding_params_str("umap", len(spec))
        coords = _cache_load_embedding("umap", params_str, spec, ctx)
        if coords is None:
            try:
                coords = _embedding_fit("umap", spec)
            except ImportError:
                return _placeholder(
                    "UMAP needs umap-learn — pip install umap-learn"
                )
            _cache_save_embedding("umap", params_str, spec, coords, ctx)
        scatter = _embedding_widget(coords, ids, "UMAP 1", "UMAP 2", ctx=ctx)
        entry = reg[-1]

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        _add_clustering_overlay(entry, coords, layout, ctx)
        layout.addStretch(1)
        return container

    def _build_tsne(ctx=None):
        get_data = ctx.get_data
        reg = ctx.scatters
        spec, ids = get_data()
        if spec is None or len(spec) < 4:
            return _placeholder("Need ≥ 4 in-Raman cells with valid spectra")
        # Perplexity must be < n_samples; cap at 30 for typical datasets.
        perplexity = int(min(30, max(2, len(spec) - 1)))
        params_str = _embedding_params_str("tsne", len(spec))
        coords = _cache_load_embedding("tsne", params_str, spec, ctx)
        if coords is None:
            try:
                coords = _embedding_fit("tsne", spec)
            except ImportError:
                return _placeholder("t-SNE needs scikit-learn")
            _cache_save_embedding("tsne", params_str, spec, coords, ctx)
        scatter = _embedding_widget(coords, ids, "t-SNE 1", "t-SNE 2", ctx=ctx)
        entry = reg[-1]
        info = QLabel(f"Perplexity: {perplexity}")
        info.setStyleSheet("color: gray;")
        info.setAlignment(Qt.AlignmentFlag.AlignCenter)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(scatter, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(info)
        _add_clustering_overlay(entry, coords, layout, ctx)
        layout.addStretch(1)
        return container

    def _build_clustering_widget(ctx=None):
        """Inner-tabbed widget with PCA / UMAP / t-SNE. Each tab is lazy-built on
        first activation. UMAP + t-SNE are ALSO precomputed in the background as soon
        as band data loads (see _precompute_embeddings): if the coords are cached the
        tab opens instantly; if the background fit is still running the tab shows
        'Computing…' and swaps in the scatter when it lands — it never kicks off a
        blocking main-thread fit."""
        inner_tabs = QTabWidget()
        methods = [
            ("PCA",   None,   lambda: _build_pca(ctx)),
            ("UMAP",  "umap", lambda: _build_umap(ctx)),
            ("t-SNE", "tsne", lambda: _build_tsne(ctx)),
        ]
        for name, key, build_fn in methods:
            ph = QWidget()
            ph_layout = QVBoxLayout(ph)
            ph_layout.addWidget(_placeholder(f"Click to load {name}…"))
            ph._build_fn = build_fn
            ph._built = False
            ph._method = key
            ph._layout = ph_layout
            inner_tabs.addTab(ph, name)

        def _swap(w, real):
            while w._layout.count():
                item = w._layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            w._layout.addWidget(real)

        def _build_now(w):
            w._built = True
            # processEvents lets a placeholder paint before a (possibly slow) compute
            # — but ONLY once on screen; pumping while unparented (the eager first
            # build) flashes the half-built widget as a stray top-level window.
            if inner_tabs.isVisible():
                QApplication.processEvents()
            _swap(w, w._build_fn())

        def _maybe_build(idx):
            w = inner_tabs.widget(idx)
            if getattr(w, "_built", True):
                return
            _method = getattr(w, "_method", None)
            _st = _embed_precompute.get("status", {}).get(_method)
            if _method and _embed_precompute.get("in_flight") and _st == "pending":
                # Background fit still running — show progress, don't block. It is
                # rebuilt by _on_embed_done when the coords land (or lazily on the
                # next open, by then a cache hit).
                _swap(w, _placeholder(
                    f"Computing {inner_tabs.tabText(idx)} in the background…"))
                return
            _build_now(w)

        def _on_embed_done(method):
            # A background embedding landed — but only rebuild when the CURRENT run
            # actually marked it ready (a stale/old-token worker also emits `done`;
            # rebuilding then could cache-miss and trigger a blocking main-thread
            # fit). status is token-scoped, so "ready" guarantees a cache hit → instant.
            if _embed_precompute.get("status", {}).get(method) != "ready":
                return
            for i in range(inner_tabs.count()):
                wtab = inner_tabs.widget(i)
                if (getattr(wtab, "_method", None) == method
                        and not getattr(wtab, "_built", True)
                        and inner_tabs.currentIndex() == i):
                    _build_now(wtab)
        _embed_refresh["cb"] = _on_embed_done   # only the newest widget stays active

        def _on_inner_changed(idx):
            _results_tab_state["clustering"] = int(idx)   # remember for next open
            _maybe_build(idx)
        inner_tabs.currentChanged.connect(_on_inner_changed)
        _want = _results_tab_state.get("clustering", 0)
        _want = _want if 0 <= _want < inner_tabs.count() else 0
        inner_tabs.setCurrentIndex(_want)  # fires _on_inner_changed when _want != 0
        _maybe_build(_want)                # ensure the shown tab is built (covers 0)
        return inner_tabs

    def _build_heatmap_widget(ctx=None):
        """Return a QWidget showing the (in-Raman-area) cells × wavenumbers
        heatmap. Cells outside the Raman scan area have no spectra data
        and would render as solid black rows — filtering them out makes
        the rendered range meaningful (one row per cell with real data).

        Results (ctx populated) uses the context's own get_data() — which
        returns the targeted-scan spectra."""
        # Results path: interactive + sortable. Rows can be ordered by a per-cell
        # variable (fluorescence / area / band mean), shown as a color strip pinned
        # to the heatmap's left edge, with static (non-draggable) colorbars for both
        # the sort variable and the Raman intensity.
        import heatmap_sort as _hms
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel as _QLabel,
            QPushButton)
        spec, ids = ctx.get_data()
        if spec is None or len(spec) == 0:
            lbl = QLabel("No spectra to display.")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            return lbl
        img_data = np.nan_to_num(np.asarray(spec), nan=0.0)
        wn = np.asarray(ctx.wavenumbers)
        ids = np.asarray(ids)
        n_cells = int(img_data.shape[0])
        wn_min = float(wn.min()); wn_max = float(wn.max())
        # Robust intensity range (1st–99th pct) so a rare bright peak doesn't wash
        # the whole map to black; reordering rows never changes the value range, so
        # this is computed once and held fixed.
        _hlo, _hhi = (float(_x) for _x in np.percentile(img_data, [1, 99]))
        if _hhi <= _hlo:
            _hhi = _hlo + 1.0

        w = QWidget(); lay = QVBoxLayout(w)
        crow = QWidget(); cr = QHBoxLayout(crow); cr.setContentsMargins(0, 0, 0, 0)
        sort_combo = QComboBox()
        sort_combo.addItem("Acquisition order", None)
        _art0 = (_explore_source.get_art() or {})
        for _ch in ((_art0.get("fl") or {}).keys()):
            sort_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
        # Sort-by is intentionally limited to acquisition order + fluorescence for now
        # (Herb's request). Cell Area / Band A/B mean are still handled by _var_values
        # if re-added here later, but are kept off the menu to reduce clutter.
        # Direction as an explicit current-STATE label ("Currently: highest at top")
        # plus a separate "Flip" ACTION button — so it's never ambiguous whether the
        # control shows the present arrangement or what a click would switch to.
        _dir = {"top": True}
        dir_lbl = _QLabel(""); dir_lbl.setStyleSheet("color:#222; font-weight:600;")
        flip_btn = QPushButton("Flip ↕")
        flip_btn.setToolTip("Reverse the order — swap which end the highest values "
                            "are on.")
        reset_btn = QPushButton("Reset")
        reset_btn.setToolTip("Back to acquisition order (unsorted) and refit the view.")
        status_lbl = _QLabel(""); status_lbl.setStyleSheet("color:#555;")
        cr.addWidget(_QLabel("Sort rows by:")); cr.addWidget(sort_combo)
        cr.addWidget(dir_lbl); cr.addWidget(flip_btn); cr.addWidget(reset_btn)
        cr.addStretch(1); cr.addWidget(status_lbl)
        lay.addWidget(crow)

        # One GraphicsLayout so the strip sits flush against the heatmap and both
        # share the cell (Y) scale:  [Cell axis + strip] [heatmap] [intensity bar]
        # [variable bar].
        glw = pg.GraphicsLayoutWidget()
        strip_p = glw.addPlot(row=0, col=0)
        strip_p.setLabel("left", "Cell (in Raman area)", **_label_css)
        strip_p.hideAxis("bottom")
        strip_p.getViewBox().setMouseEnabled(x=False, y=False)
        strip_p.setMenuEnabled(False)
        strip_img = pg.ImageItem(axisOrder="row-major")
        strip_p.addItem(strip_img)
        strip_img.setImage(np.zeros((n_cells, 1), dtype=float), autoLevels=False)
        heat_p = glw.addPlot(row=0, col=1)
        heat_p.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        heat_p.hideAxis("left")
        heat_img = pg.ImageItem(axisOrder="row-major")
        heat_p.addItem(heat_img)
        heat_img.setImage(img_data, autoLevels=False)
        strip_p.setYLink(heat_p)           # strip scrolls/zooms with the heatmap
        # Static colorbars: plain labeled scales, no draggable contrast handles.
        try:
            heat_cbar = pg.ColorBarItem(colorMap=pg.colormap.get("magma"),
                                        label="Raman intensity (a.u.)", interactive=False)
            heat_cbar.setImageItem(heat_img); heat_cbar.setLevels((_hlo, _hhi))
            glw.addItem(heat_cbar, row=0, col=2)
        except Exception:
            heat_cbar = None
            try:
                heat_img.setColorMap(pg.colormap.get("magma"))
            except Exception:
                _logger.debug("heatmap fallback magma colormap not applied", exc_info=True)
            heat_img.setLevels((_hlo, _hhi))
        try:
            strip_cbar = pg.ColorBarItem(colorMap=pg.colormap.get("viridis"),
                                         interactive=False)
            strip_cbar.setImageItem(strip_img)
            glw.addItem(strip_cbar, row=0, col=3)
        except Exception:
            strip_cbar = None
        _glay = glw.ci.layout
        _glay.setColumnFixedWidth(0, 78)   # Cell axis + a ~30 px color strip
        _glay.setColumnStretchFactor(1, 1)  # heatmap absorbs the remaining width
        lay.addWidget(glw, 1)

        def _var_values(label):
            """Per-cell sort value aligned to the heatmap `ids` BY CELL ID (NaN
            where a cell has no readout), or None for acquisition order. Fetched
            live from the Explore art so it reflects the current gating."""
            if not label:
                return None
            import raman_dataset as _rds
            rd = _rds.RamanDataset.from_art(_explore_source.get_art())
            art_ids = rd.ids
            if label == "Cell Area":
                src = rd.area
            elif label in ("Band A mean", "Band B mean"):
                _a, _b = _explore_source.band_means()
                src = _a if label == "Band A mean" else _b
            elif label.startswith("Fluorescence: "):
                src = rd.fl.get(label.split(": ", 1)[1])
            else:
                return None
            if art_ids is None or src is None:
                return None
            art_ids = np.asarray(art_ids); src = np.asarray(src, dtype=float)
            if src.size != art_ids.size:
                return None
            by_id = {int(i): float(x) for i, x in zip(art_ids, src)}
            return np.array([by_id.get(int(c), np.nan) for c in ids], dtype=float)

        def _set_strip_visible(vis):
            strip_img.setVisible(vis)
            if strip_cbar is not None:
                strip_cbar.setVisible(vis)

        def _redraw(*_a):
            label = sort_combo.currentData()
            most_top = _dir["top"]
            v = _var_values(label)
            if v is None:
                order = np.arange(n_cells)
                strip_p.setLabel("left", "Cell (in Raman area)", **_label_css)
                _set_strip_visible(False)
                dir_lbl.setVisible(False); flip_btn.setVisible(False)
                status_lbl.setText(f"{n_cells} cells · unsorted (acquisition order)")
            else:
                order = _hms.heatmap_sort_order(v, most_at_top=most_top)
                _end = "top" if most_top else "bottom"
                strip_p.setLabel("left", "Cell — sorted", **_label_css)
                _set_strip_visible(True)
                dir_lbl.setVisible(True); flip_btn.setVisible(True)
                dir_lbl.setText(f"Currently: highest at {_end}")
                _vs = v[order].astype(float)
                _fin = np.isfinite(_vs)
                if _fin.any():
                    _lo = float(np.min(_vs[_fin])); _hi = float(np.max(_vs[_fin]))
                else:
                    _lo, _hi = 0.0, 1.0
                if _hi <= _lo:
                    _hi = _lo + 1.0
                # NaN (missing readout) -> the low end (renders as the lowest color).
                _col = np.where(_fin, _vs, _lo).reshape(-1, 1)
                strip_img.setImage(_col, autoLevels=False)
                strip_img.setRect(0.0, 0.0, 1.0, float(n_cells))
                if strip_cbar is not None:
                    strip_cbar.setLevels((_lo, _hi))
                    # Name the strip's colorbar after the variable it shows, so the two
                    # colorbars are unambiguous: magma = "Raman intensity (a.u.)" for the
                    # heatmap, viridis = e.g. "Fluorescence: Live/Dead" for this strip.
                    strip_cbar.setLabel("left", str(label))
                else:
                    strip_img.setLevels((_lo, _hi))
                strip_p.getViewBox().setXRange(0.0, 1.0, padding=0.0)
                _nmiss = int((~_fin).sum())
                status_lbl.setText(
                    f"{n_cells} cells · sorted by {label} · highest at {_end}"
                    + (f" · {_nmiss} missing" if _nmiss else ""))
            heat_img.setImage(img_data[order], autoLevels=False)
            heat_img.setRect(wn_min, 0.0, wn_max - wn_min, float(n_cells))
            heat_p.getViewBox().setRange(
                xRange=(wn_min, wn_max), yRange=(0, n_cells), padding=0.0)

        def _flip(*_a):
            _dir["top"] = not _dir["top"]
            _redraw()

        def _reset(*_a):
            sort_combo.blockSignals(True); sort_combo.setCurrentIndex(0)
            sort_combo.blockSignals(False)
            _dir["top"] = True
            _redraw()

        sort_combo.currentIndexChanged.connect(_redraw)
        flip_btn.clicked.connect(_flip)
        reset_btn.clicked.connect(_reset)
        _redraw()
        return w

    def _build_group_stats_widget(ctx=None):
        """Results tab: compare two groups of per-cell spectra with a per-wavenumber
        two-tailed PERMUTATION test (group_stats.permutation_test) + FWER/FDR
        correction + a preprocessing-sensitivity check. ctx=None (legacy Analysis)
        uses the area-scan artifacts + A/B groups; Results uses ctx (acquisition FL
        gate or A/B). Reports the permutation test on the PREPROCESSED and the truly-RAW
        spectra as CO-PRIMARY (stacked difference plots), plus the preprocessing-
        sensitivity check — the Fixable Blue stain is UV-excited, so raw carries no
        532 nm stain-fluorescence artifact and is a valid headline result."""
        import group_stats as _gsx
        # These Qt widgets are NOT in this nested scope by default (siblings import
        # them locally, e.g. the flat-field method combo) — import them here so the
        # Group Stats tab actually builds. (Was a latent NameError masked until the
        # analysis panel built far enough to reach this third tab.)
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QSpinBox,
            QDoubleSpinBox, QCheckBox, QPushButton, QApplication)
        w = QWidget(); lay = QVBoxLayout(w)
        _gg = None if ctx is None else getattr(ctx, "gate_group", None)

        row1 = QWidget(); r1 = QHBoxLayout(row1); r1.setContentsMargins(0, 0, 0, 0)
        grp_combo = QComboBox()
        if _gg:
            grp_combo.addItem("FL gate", "gate")
        grp_combo.addItem("Named groups", "ab")
        ref_combo = QComboBox(); oth_combo = QComboBox()
        corr_combo = QComboBox()
        for _cn, _cd in (("Max-stat FWER", "fwer"), ("Permutation-FDR", "fdr"),
                         ("Raw p", "raw")):
            corr_combo.addItem(_cn, _cd)
        nperm_spin = QSpinBox(); nperm_spin.setRange(200, 500000)
        nperm_spin.setSingleStep(1000); nperm_spin.setValue(5000); nperm_spin.setPrefix("N=")
        alpha_spin = QDoubleSpinBox(); alpha_spin.setRange(0.001, 0.5)
        alpha_spin.setDecimals(3); alpha_spin.setSingleStep(0.01); alpha_spin.setValue(0.05)
        alpha_spin.setPrefix("α=")
        for _wd in (QLabel("Group by:"), grp_combo, QLabel("A (ref):"), ref_combo,
                    QLabel("B:"), oth_combo, corr_combo, nperm_spin, alpha_spin):
            r1.addWidget(_wd)
        r1.addStretch(1); lay.addWidget(row1)

        row2 = QWidget(); r2 = QHBoxLayout(row2); r2.setContentsMargins(0, 0, 0, 0)
        sens_chk = QCheckBox("Sensitivity across preprocessing variants")
        run_btn = QPushButton("Run permutation test")
        save_btn = QPushButton("Save result → session"); save_btn.setEnabled(False)
        for _wd in (sens_chk, run_btn, save_btn):
            r2.addWidget(_wd)
        r2.addStretch(1); lay.addWidget(row2)

        mean_plot = pg.PlotWidget(); mean_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        mean_plot.setLabel("left", "Group mean ± std", **_label_css)
        mean_plot.addLegend()
        diff_plot = pg.PlotWidget(); diff_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        diff_plot.setLabel("left", "Δ preprocessed = B − A", **_label_css)
        diff_plot.setXLink(mean_plot)
        # Co-primary RAW difference spectrum, stacked below the preprocessed one and
        # X-linked. Raw and preprocessed are reported side by side (the Fixable Blue
        # stain is UV-excited, so raw carries no 532 nm stain-fluorescence artifact).
        raw_diff_plot = pg.PlotWidget()
        raw_diff_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        raw_diff_plot.setLabel("left", "Δ raw = B − A", **_label_css)
        raw_diff_plot.setXLink(mean_plot)
        lay.addWidget(mean_plot, 1); lay.addWidget(diff_plot, 1)
        lay.addWidget(raw_diff_plot, 1)
        import diff_display as _dd_gs
        _diff_legend = QLabel(_dd_gs.legend_html())
        _diff_legend.setStyleSheet("padding:2px 0 4px 2px; color:#333;")
        lay.addWidget(_diff_legend)
        status = QLabel("Pick two groups and press Run.")
        status.setWordWrap(True); status.setStyleSheet("color:#333;")
        lay.addWidget(status)

        # Collapsible plain-language interpretation (filled on Run).
        from qtpy.QtWidgets import QGroupBox as _QGB_gs
        means_box = _QGB_gs("What this means")
        means_box.setCheckable(True); means_box.setChecked(True)
        _mbg_l = QVBoxLayout(means_box); _mbg_l.setContentsMargins(8, 4, 8, 6)
        means_lbl = QLabel(""); means_lbl.setWordWrap(True)
        means_lbl.setStyleSheet("color:#222; font-size:12px;")
        _mbg_l.addWidget(means_lbl)
        means_box.toggled.connect(means_lbl.setVisible)
        means_box.setVisible(False)
        lay.addWidget(means_box)

        _last = {"payload": None}

        def _spec_ids_wn():
            spec, ids = ctx.get_data(); wn = ctx.wavenumbers
            return spec, ids, wn

        def _populate_groups(*_a):
            ref_combo.clear(); oth_combo.clear()
            if grp_combo.currentData() == "gate" and _gg:
                for _L in sorted({str(v) for v in _gg.values()}):
                    ref_combo.addItem(_L, _L); oth_combo.addItem(_L, _L)
                if oth_combo.count() > 1:
                    oth_combo.setCurrentIndex(1)
            else:
                _grp = _explore_source.get_groups() or {}
                _names = sorted({str(v) for v in _grp.values()})
                for _n in _names:
                    ref_combo.addItem(_n, _n); oth_combo.addItem(_n, _n)
                if oth_combo.count() > 1:
                    oth_combo.setCurrentIndex(1)   # default B to a different name
        grp_combo.currentIndexChanged.connect(_populate_groups); _populate_groups()

        def _group_sets(ids):
            """(a_set, b_set) of cell ids for the chosen grouping, or (None, msg)."""
            if grp_combo.currentData() == "gate" and _gg:
                a_lab = ref_combo.currentData(); b_lab = oth_combo.currentData()
                if a_lab == b_lab:
                    return None, "Pick two DIFFERENT gate groups for A and B."
                a = {int(c) for c, L in _gg.items() if str(L) == a_lab}
                b = {int(c) for c, L in _gg.items() if str(L) == b_lab}
            else:  # named groups (Results): distinct user-typed names in _groups
                _grp = _explore_source.get_groups() or {}
                a_lab = ref_combo.currentData() or ref_combo.currentText()
                b_lab = oth_combo.currentData() or oth_combo.currentText()
                if a_lab == b_lab:
                    return None, "Pick two DIFFERENT groups."
                a = {int(c) for c, L in _grp.items() if str(L) == str(a_lab)}
                b = {int(c) for c, L in _grp.items() if str(L) == str(b_lab)}
            return a, b

        def _variant_factories():
            from preprocess import RamanPreprocessor, preprocessor_from_config
            base = preprocessor_from_config(cfg)

            def mk(bm, nz):
                def _f(_bm=bm, _nz=nz):
                    return RamanPreprocessor(
                        despike_enabled=base.despike_enabled,
                        despike_threshold=base.despike_threshold,
                        despike_window=base.despike_window,
                        crop_enabled=base.crop_enabled, crop_range=base.crop_range,
                        baseline_enabled=True, baseline_method=_bm,
                        baseline_lam=base.baseline_lam,
                        baseline_poly_order=base.baseline_poly_order,
                        baseline_asls_p=base.baseline_asls_p,
                        denoise_enabled=base.denoise_enabled,
                        sg_window=base.sg_window, sg_polyorder=base.sg_polyorder,
                        normalize_enabled=_nz, norm_method="l2")
                return _f
            cand = [("arpls+L2", mk("arpls", True)), ("arpls, no-L2", mk("arpls", False)),
                    ("imodpoly+L2", mk("imodpoly", True))]   # was "poly" (unsupported → silently dropped)
            ok = []
            for nm, f in cand:                     # keep only variants that construct
                try:
                    f()
                    ok.append((nm, f))
                except Exception:
                    _logger.warning("preprocessing sensitivity-analysis variant silently dropped", exc_info=True)
            return ok

        def _run(*_a):
            spec, ids, wn = _spec_ids_wn()
            if spec is None or len(spec) == 0:
                status.setText("No spectra loaded (load band results, then open Results)."); return
            gs_ = _group_sets(ids)
            if gs_[0] is None:
                status.setText(gs_[1]); return
            a_set, b_set = gs_
            # Labels for the status line + plot legend. Gate/named branches carry
            # real names in the combos; the legacy ctx=None A/B path has none.
            if ctx is None and grp_combo.currentData() == "ab":
                a_lab, b_lab = "A", "B"
            else:
                a_lab = ref_combo.currentData() or ref_combo.currentText() or "A"
                b_lab = oth_combo.currentData() or oth_combo.currentText() or "B"
            ids = np.asarray(ids)
            in_a = np.array([int(c) in a_set for c in ids])
            in_b = np.array([int(c) in b_set for c in ids])
            keep = in_a | in_b
            if in_a.sum() < 1 or in_b.sum() < 1:
                status.setText("Each group needs ≥1 cell with spectra "
                               "(freeze A/B in Explore, or check the gate labels)."); return
            X = np.asarray(spec)[keep]; mask_b = in_b[keep]; wn = np.asarray(wn)
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            run_btn.setEnabled(False)
            status.setText(f"Running {n_perm} permutations over {X.shape[1]} wavenumbers…")
            QApplication.processEvents()
            try:
                res = _gsx.permutation_test(X, mask_b, n_perm=n_perm, alpha=alpha, seed=0)
                # CO-PRIMARY raw test: truly-raw per-cell spectra for the SAME cells
                # (from band_results), same labels. Always run when raw is available so
                # raw and preprocessed are reported side by side.
                res_raw = None; raw_X = None; raw_wn = None
                _raw_full = None; _raw_wn_full = None
                st = _targeting_bridge.state or {}
                br = st.get("band_results")
                # Only join raw from band_results on the band-results Results path
                # (ctx is not None). The legacy ctx=None Analysis tab uses a SEPARATE
                # area-scan pipeline whose ids must not be mapped onto band_results (a
                # different segmentation source) — that could mispair cells.
                if ctx is not None and br is not None:
                    _id2row = {int(c): i for i, c in enumerate(br.cell_ids)}
                    _rows = [_id2row.get(int(c)) for c in ids[keep]]
                    if all(r is not None for r in _rows):
                        _raw_full = np.asarray(br.spectra)[_rows]
                        _raw_wn_full = np.asarray(br.wavenumbers)
                        # Background subtraction (co-primary raw): subtract the SAME mean
                        # blank the preprocessed path used, so raw + preprocessed stay
                        # consistent. Applied to the full raw before the crop, so the
                        # sensitivity analysis (which crops itself) is also subtracted.
                        _bgv = st.get("background_spectrum")
                        if _bgv is not None:
                            import background as _bgx
                            _raw_full = _bgx.subtract_background(_raw_full, _bgv)
                        # Restrict the raw co-primary test to the SAME wavenumber window
                        # the preprocessed test uses (preprocessing CROPS, not resamples,
                        # e.g. 370–3100), so the two results cover identical wavenumbers —
                        # directly comparable and the "agree on N" count is well-defined.
                        _wn_a = np.asarray(wn)
                        if _raw_wn_full.size and _wn_a.size:
                            _lo = int(np.searchsorted(_raw_wn_full, _wn_a.min()))
                            _hi = int(np.searchsorted(_raw_wn_full, _wn_a.max(),
                                                      side="right"))
                            raw_X = _raw_full[:, _lo:_hi]; raw_wn = _raw_wn_full[_lo:_hi]
                        else:
                            raw_X = _raw_full; raw_wn = _raw_wn_full
                        res_raw = _gsx.permutation_test(raw_X, mask_b, n_perm=n_perm,
                                                        alpha=alpha, seed=0)
                sens = None
                if sens_chk.isChecked() and _raw_full is not None:
                    # Sensitivity gets the FULL raw (its variants do their own crop).
                    sens = _gsx.sensitivity(
                        _raw_full, _raw_wn_full, mask_b, _variant_factories(),
                        n_perm=n_perm, alpha=alpha, seed=0, correction=corr)
            except Exception as _e:
                status.setText(f"Error: {_e}"); run_btn.setEnabled(True); return
            _draw(X, mask_b, wn, res, corr, raw_X, raw_wn, res_raw,
                  a_name=a_lab, b_name=b_lab)
            sig = _sig_mask(res, corr)
            msg = (f"{a_lab} (n={res.n_a}) vs {b_lab} (n={res.n_b}) · N={n_perm} · "
                   f"{corr.upper()} @ α={alpha}  —  Preprocessed: {int(np.sum(sig))} sig")
            if res_raw is not None:
                sig_r = _sig_mask(res_raw, corr)
                msg += f" · Raw: {int(np.sum(sig_r))} sig"
                _wn_a = np.asarray(wn)
                if (raw_wn.shape == _wn_a.shape and np.allclose(raw_wn, _wn_a)):
                    msg += f" · agree on {int(np.sum(sig & sig_r))}"
                else:
                    msg += " (raw/preproc wavenumber axes differ — not per-wn comparable)"
            else:
                msg += " · Raw: n/a (no band_results loaded)"
            if sens is not None:
                msg += (f"  ·  robust across {len(sens['variants'])} preproc "
                        f"variants: {int(np.sum(sens['agreement']))}")
            status.setText(msg)

            # "What this means" — raw vs preprocessed + sensitivity robustness (neutral).
            import ask_summary as _asg
            _n_pre = int(np.sum(sig))
            if res_raw is not None:
                _sig_rg = _sig_mask(res_raw, corr); _wn_g = np.asarray(wn)
                _al = (raw_wn.shape == _wn_g.shape and np.allclose(raw_wn, _wn_g))
                _n_raw = int(np.sum(_sig_rg))
                _n_agree = int(np.sum(sig & _sig_rg)) if _al else 0
            else:
                _n_raw = 0; _n_agree = 0
            _rvpg = _asg.raw_vs_preprocessed(_n_pre, _n_raw, _n_agree, np.asarray(wn).size)
            _gp = [f"Comparing {a_lab} (n={res.n_a}) and {b_lab} (n={res.n_b}).",
                   f"Preprocessed (shape / composition): {_rvpg['n_pre']} significant.",
                   (f"Raw (amplitude and shape): {_rvpg['n_raw']}"
                    + (f"; {_rvpg['n_agree']} agree." if res_raw is not None else "."))]
            if _rvpg["raw_broad"]:
                _gp.append("The raw difference is broad — an overall-amplitude effect, "
                           "not band-specific; preprocessed isolates the composition "
                           "bands.")
            _hg = _asg.compare_highlights(res.delta, sig, np.asarray(wn), res.p_raw)
            if _hg is not None:
                _gp.append(f"Largest preprocessed change: ~{_hg['wn']:.0f} cm⁻¹ "
                           f"({a_lab}→{b_lab} the signal "
                           f"{'rises' if _hg['rises'] else 'falls'} there).")
            if sens is not None:
                _rb = _asg.robustness(int(np.sum(sens['agreement'])), _n_pre,
                                      len(sens['variants']))
                _extra = (" The finding depends on the preprocessing choice; interpret "
                          "cautiously." if _rb['label'] == 'not robust'
                          else (" Stable regardless of preprocessing."
                                if _rb['label'] == 'robust' else ""))
                _gp.append(f"Robustness: {_rb['n_agree']} of {_rb['n_pre']} significant "
                           f"bands hold under all {_rb['n_variants']} preprocessing "
                           f"variants — {_rb['label']}." + _extra)
            means_lbl.setText("  ".join(_gp))
            means_box.setVisible(True)

            _last["payload"] = {"res": res, "res_raw": res_raw, "raw_wn": raw_wn,
                                "wn": wn, "corr": corr, "alpha": alpha,
                                "n_perm": n_perm, "grouping": grp_combo.currentText(),
                                "group_a": a_lab, "group_b": b_lab, "sens": sens}
            save_btn.setEnabled(True); run_btn.setEnabled(True)
        run_btn.clicked.connect(_run)

        def _sig_mask(res, corr):
            """Thin wrapper over the panel-scope shared helper (see _gs_sig_mask)."""
            return _gs_sig_mask(res, corr)

        def _draw_diff(plot, wn, res, corr):
            """Draw one difference spectrum (Δ = B − A) via the shared _draw_diff_on
            helper; FWER draws the ±threshold guide lines."""
            sig = _gs_sig_mask(res, corr)
            _draw_diff_on(plot, wn, res.delta, sig,
                          fwer_threshold=(res.fwer_threshold if corr == "fwer" else None),
                          Qt=Qt)

        def _draw(X, mask_b, wn, res, corr, raw_X=None, raw_wn=None, res_raw=None,
                  a_name="A", b_name="B"):
            # Group mean±std uses the PREPROCESSED spectra (the interpretable, baseline-
            # removed picture); the two difference spectra below it are the co-primary
            # statistical result — preprocessed and raw, each with its own significance.
            mean_plot.clear()
            for _mask, _name, _col in ((~mask_b, a_name, (31, 119, 180)),
                                       (mask_b, b_name, (214, 39, 40))):
                m = X[_mask].mean(0); s = X[_mask].std(0)
                up = mean_plot.plot(wn, m + s, pen=None)
                lo = mean_plot.plot(wn, m - s, pen=None)
                mean_plot.addItem(pg.FillBetweenItem(up, lo, brush=(*_col, 40)))
                mean_plot.plot(wn, m, pen=pg.mkPen(_col, width=2), name=_name)
            _draw_diff(diff_plot, wn, res, corr)
            raw_diff_plot.clear()
            if res_raw is not None and raw_wn is not None:
                _draw_diff(raw_diff_plot, raw_wn, res_raw, corr)

        def _save(*_a):
            import datetime as _dt, os as _os_gs
            import provenance as _prov
            pay = _last["payload"]
            if pay is None:
                return
            res = pay["res"]
            # Provenance stamp: params + git commit + timestamp.
            _commit = "unknown"
            try:
                import subprocess as _sp
                _commit = _sp.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=_os_gs.path.dirname(_os_gs.path.abspath(__file__)),
                    stderr=_sp.DEVNULL).decode().strip() or "unknown"
            except Exception:
                _logger.debug("git commit provenance stamp left as unknown", exc_info=True)
            payload = {
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                "p_raw": np.asarray(res.p_raw).tolist(),
                "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "grouping": pay["grouping"], "group_a": pay["group_a"],
                           "group_b": pay["group_b"], "correction": pay["corr"],
                           "n_perm": pay["n_perm"], "alpha": pay["alpha"],
                           "n_a": res.n_a, "n_b": res.n_b,
                           "fwer_threshold": float(res.fwer_threshold),
                           "test": "two-tailed permutation (without replacement); "
                                   "delta=mean_B-mean_A; empirical (count+1)/(N+1) p; "
                                   "corrections max-stat FWER / permutation-FDR; "
                                   "CO-PRIMARY: preprocessed here + raw in the 'raw' block",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(timespec="seconds")},
            }
            _res_raw = pay.get("res_raw")
            if _res_raw is not None:
                payload["raw"] = {
                    "wavenumbers": np.asarray(pay["raw_wn"]).tolist(),
                    "delta": np.asarray(_res_raw.delta).tolist(),
                    "p_raw": np.asarray(_res_raw.p_raw).tolist(),
                    "fwer_sig": np.asarray(_res_raw.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(_res_raw.fdr_sig).astype(int).tolist(),
                    "n_a": _res_raw.n_a, "n_b": _res_raw.n_b,
                    "fwer_threshold": float(_res_raw.fwer_threshold),
                }
                payload["raw"]["preprocessing"] = _prov.RAW_ARM_NOTE
            if pay["sens"] is not None:
                payload["sensitivity_agreement"] = \
                    np.asarray(pay["sens"]["agreement"]).astype(int).tolist()
                # Per-variant preprocessing behind the sensitivity agreement (arpls+L2 / arpls no-L2 /
                # poly+L2 that construct), so the sensitivity arm is reproducible too.
                payload["sensitivity_variants"] = _prov.variant_preprocessing(_variant_factories)
            _st = _targeting_bridge.state
            if _st is not None:
                _st["group_stats_result"] = payload   # bundled into the next session save
            status.setText(status.text() + "  ✓ saved to session (and stamped with "
                           f"commit {_commit}).")
        save_btn.clicked.connect(_save)
        return w

    def _build_ask_widget(ctx=None):
        """Results tab: a plain-language "Ask" front-end that picks the right test
        and runs it. This task implements the **Compare** template only (Correlate
        is a disabled placeholder built in a later task). Compare reuses the SAME
        co-primary permutation test as the Group Stats tab — preprocessed spectra
        vs. truly-raw band_results spectra, restricted to the identical wavenumber
        window — so its result is directly comparable and identically corrected.
        Groups come from the named-group map (gate + name cells in Explore)."""
        import group_stats as _gsx
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QLabel, QSpinBox,
            QDoubleSpinBox, QCheckBox, QPushButton, QApplication)
        w = QWidget(); lay = QVBoxLayout(w)

        # Snapshot of data + groups at build time. Groups are re-read fresh on each
        # run (see _ask_run_compare) so the latest gating is always used; the build-
        # time copy only seeds the combos + the "Your groups" summary label.
        try:
            spec, ids = ctx.get_data() if ctx is not None else (None, None)
        except Exception:
            spec, ids = None, None
        wn = None if ctx is None else getattr(ctx, "wavenumbers", None)
        groups = _explore_source.get_groups() or {}

        def _group_counts(grp):
            """{name: n_cells} for the distinct named groups, sorted by name."""
            out = {}
            for _c, _L in (grp or {}).items():
                out[str(_L)] = out.get(str(_L), 0) + 1
            return out

        counts = _group_counts(groups)
        groups_lbl = QLabel(); groups_lbl.setWordWrap(True)
        groups_lbl.setStyleSheet("color:#333;")
        if counts:
            groups_lbl.setText("Groups: " + " · ".join(
                f"{_n} ({_k})" for _n, _k in sorted(counts.items())))
        else:
            groups_lbl.setText("No named groups yet — gate + name some cells in "
                               "Explore.")
        lay.addWidget(groups_lbl)

        # Template selector. "compare" is implemented; "correlate" is present but
        # its controls are a disabled placeholder for the next task.
        trow = QWidget(); tr = QHBoxLayout(trow); tr.setContentsMargins(0, 0, 0, 0)
        tmpl_combo = QComboBox()
        tmpl_combo.addItem("Compare two groups", "compare")
        tmpl_combo.addItem("Correlate with a variable", "correlate")
        tmpl_combo.addItem("Nuclear vs cytoplasm", "nuc_cyt")
        tr.addWidget(QLabel("Ask:")); tr.addWidget(tmpl_combo)
        tr.addStretch(1); lay.addWidget(trow)

        # --- Compare row ---------------------------------------------------------
        crow = QWidget(); cr = QHBoxLayout(crow); cr.setContentsMargins(0, 0, 0, 0)
        groupA_combo = QComboBox(); groupB_combo = QComboBox()
        _names = sorted(counts.keys())
        for _n in _names:
            groupA_combo.addItem(_n, _n); groupB_combo.addItem(_n, _n)
        if groupB_combo.count() > 1:
            groupB_combo.setCurrentIndex(1)   # default B to a different name
        # Compare-ONLY controls (this row is HIDDEN in Correlate mode). The shared
        # N / α / correction / Run / Save live in `srow` below so switching template
        # never hides the Run button (it used to live here → Correlate had no Run).
        for _wd in (QLabel("A:"), groupA_combo, QLabel("B:"), groupB_combo):
            cr.addWidget(_wd)
        cr.addStretch(1); lay.addWidget(crow)

        # --- Correlate row -------------------------------------------------------
        # Correlate the Raman spectrum, per wavenumber, against ONE continuous
        # per-cell variable (fluorescence channel / area / band mean) via Spearman
        # ρ with permutation inference (correlation.spearman_perm). The N=/α=/
        # correction/Run/Save/status controls are SHARED with Compare (built above);
        # this row only adds the variable + direction pickers.
        korow = QWidget(); ko = QHBoxLayout(korow); ko.setContentsMargins(0, 0, 0, 0)
        var_combo = QComboBox()
        _art0 = (_explore_source.get_art() or {})
        for _ch in ((_art0.get("fl") or {}).keys()):
            var_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
        for _vn in ("Cell Area", "Band A mean", "Band B mean"):
            var_combo.addItem(_vn, _vn)
        dir_combo = QComboBox()
        for _dn in ("increases", "decreases", "changes either way"):
            dir_combo.addItem(_dn, _dn)
        ko.addWidget(QLabel("As")); ko.addWidget(var_combo)
        ko.addWidget(dir_combo); ko.addWidget(QLabel(", the Raman signal…"))
        ko.addStretch(1); korow.setVisible(False); lay.addWidget(korow)

        # --- Shared controls (ALWAYS visible, both templates) --------------------
        # N / α / correction / Run / Save. These MUST be outside crow/korow — the
        # template toggle hides one of those rows, and the Run button used to sit in
        # crow, so Correlate showed no Run button.
        srow = QWidget(); sr = QHBoxLayout(srow); sr.setContentsMargins(0, 0, 0, 0)
        nperm_spin = QSpinBox(); nperm_spin.setRange(200, 500000)
        nperm_spin.setSingleStep(1000); nperm_spin.setValue(5000)
        nperm_spin.setPrefix("N=")
        alpha_spin = QDoubleSpinBox(); alpha_spin.setRange(0.001, 0.5)
        alpha_spin.setDecimals(3); alpha_spin.setSingleStep(0.01)
        alpha_spin.setValue(0.05); alpha_spin.setPrefix("α=")
        corr_combo = QComboBox()
        for _cn, _cd in (("Max-stat FWER", "fwer"), ("Permutation-FDR", "fdr"),
                         ("Raw p", "raw")):
            corr_combo.addItem(_cn, _cd)
        run_btn = QPushButton("Run")
        save_btn = QPushButton("Save → session"); save_btn.setEnabled(False)
        for _wd in (nperm_spin, alpha_spin, corr_combo, run_btn, save_btn):
            sr.addWidget(_wd)
        sr.addStretch(1); lay.addWidget(srow)

        # Plain-language result header (auto-filled on Run) above the terse status.
        header = QLabel("")
        header.setWordWrap(True)
        header.setStyleSheet("color:#111; font-size:13px; font-weight:600;"
                             " padding:2px 0;")
        header.setToolTip("A between-group difference of the mean spectra (a permutation "
                          "test), not an observed time course.")
        lay.addWidget(header)
        status = QLabel("Pick two groups and press Run.")
        status.setWordWrap(True); status.setStyleSheet("color:#555;")
        lay.addWidget(status)

        mean_plot = pg.PlotWidget()
        mean_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        mean_plot.setLabel("left", "Group mean ± std", **_label_css)
        mean_plot.addLegend()
        diff_plot = pg.PlotWidget()
        diff_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        diff_plot.setLabel("left", "Δ preprocessed = B − A", **_label_css)
        diff_plot.setXLink(mean_plot)
        raw_diff_plot = pg.PlotWidget()
        raw_diff_plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
        raw_diff_plot.setLabel("left", "Δ raw = B − A", **_label_css)
        raw_diff_plot.setXLink(mean_plot)
        lay.addWidget(mean_plot, 1); lay.addWidget(diff_plot, 1)
        lay.addWidget(raw_diff_plot, 1)
        import diff_display as _dd_ask
        _diff_legend = QLabel(_dd_ask.legend_html())
        _diff_legend.setStyleSheet("padding:2px 0 4px 2px; color:#333;")
        lay.addWidget(_diff_legend)

        # Explains the analysed wavenumber window (answers "why ~600, not all?").
        wn_note = QLabel("")
        wn_note.setWordWrap(True); wn_note.setStyleSheet("color:#777; font-size:11px;")
        lay.addWidget(wn_note)

        # Collapsible plain-language interpretation (filled on Run).
        from qtpy.QtWidgets import QGroupBox as _QGB_ask
        means_box = _QGB_ask("What this means")
        means_box.setCheckable(True); means_box.setChecked(True)
        _mb_l = QVBoxLayout(means_box); _mb_l.setContentsMargins(8, 4, 8, 6)
        means_lbl = QLabel(""); means_lbl.setWordWrap(True)
        means_lbl.setStyleSheet("color:#222; font-size:12px;")
        _mb_l.addWidget(means_lbl)
        means_box.toggled.connect(means_lbl.setVisible)   # uncheck → collapse content
        means_box.setVisible(False)                       # shown once there's a result
        lay.addWidget(means_box)
        try:
            lay.setSpacing(6)              # a little breathing room between rows/plots
        except Exception:
            _logger.debug("ask-tab layout spacing tweak", exc_info=True)

        _last = {"payload": None}

        def _on_template(*_a):
            _mode = tmpl_combo.currentData()
            is_cmp = _mode == "compare"
            is_nuc = _mode == "nuc_cyt"
            crow.setVisible(is_cmp)
            korow.setVisible(_mode == "correlate")
            raw_diff_plot.setVisible(not is_nuc)   # no raw per-point axis
            header.setText(""); wn_note.setText("")   # clear stale interpretation
            means_lbl.setText(""); means_box.setVisible(False)
            # Relabel the diff plots for the active template's meaning.
            if is_cmp:
                mean_plot.setLabel("left", "Group mean ± std", **_label_css)
                diff_plot.setLabel("left", "Δ preprocessed = B − A", **_label_css)
                raw_diff_plot.setLabel("left", "Δ raw = B − A", **_label_css)
                status.setText("Pick two groups and press Run.")
            elif is_nuc:
                mean_plot.setLabel("left", "Region mean (nuclear/cytoplasm)",
                                   **_label_css)
                diff_plot.setLabel("left", "Δ = nuclear − cytoplasm", **_label_css)
                status.setText("Press Run to compare nuclear vs cytoplasm "
                               "(needs a nucleus mask + per-point spectra).")
            else:
                mean_plot.setLabel("left", "(no group means for correlation)",
                                   **_label_css)
                diff_plot.setLabel("left", "ρ preprocessed", **_label_css)
                raw_diff_plot.setLabel("left", "ρ raw", **_label_css)
                status.setText("Pick a variable + direction and press Run.")
            save_btn.setEnabled(False)
        tmpl_combo.currentIndexChanged.connect(_on_template)

        def _gs_corr_sig(res, corr):
            """Significant-wavenumber bool for a correlation.CorrResult under `corr`
            ('raw' -> p_raw<alpha, 'fdr' -> fdr_sig, else fwer_sig)."""
            return ((res.p_raw < res.alpha) if corr == "raw"
                    else (res.fdr_sig if corr == "fdr" else res.fwer_sig))

        def _ask_variable_values(label):
            """Per-cell values for the chosen continuous variable, aligned to
            art['ids'] (== the Ask tab's `ids` from ctx.get_data())."""
            import raman_dataset as _rds
            rd = _rds.RamanDataset.from_art(_explore_source.get_art())
            if label == "Cell Area":
                return np.asarray(rd.area, dtype=float)
            if label in ("Band A mean", "Band B mean"):
                bm = _explore_source.band_means()
                a, b = bm
                return np.asarray(a if label == "Band A mean" else b, dtype=float)
            if label.startswith("Fluorescence: "):
                ch = label.split(": ", 1)[1]
                return np.asarray(rd.fl.get(ch), dtype=float)
            return None

        def _ask_run_compare(*_a):
            # Re-fetch spectra/ids/wavenumbers FRESH each run — the dataset can be
            # replaced after this panel is built (session reload, re-segmentation,
            # or newly loaded band results reassign art['ids']/art['spectra']).
            # Using the build-time snapshot could silently pair current groups
            # against stale spectra by cell-id coincidence. (Mirrors
            # _ask_run_correlate + Group Stats' _spec_ids_wn.)
            try:
                spec_now, ids_now = ctx.get_data() if ctx is not None else (None, None)
            except Exception:
                spec_now, ids_now = None, None
            wn_now = None if ctx is None else getattr(ctx, "wavenumbers", None)
            if spec_now is None or ids_now is None or wn_now is None:
                status.setText("Load band results, then set groups in Explore.")
                return
            # Re-read groups fresh so the latest Explore gating is reflected.
            grp = _explore_source.get_groups() or {}
            nameA = groupA_combo.currentData() or groupA_combo.currentText()
            nameB = groupB_combo.currentData() or groupB_combo.currentText()
            if not nameA or not nameB or str(nameA) == str(nameB):
                status.setText("Pick two DIFFERENT named groups (gate + name them "
                               "in Explore).")
                return
            a_set = {int(c) for c, L in grp.items() if str(L) == str(nameA)}
            b_set = {int(c) for c, L in grp.items() if str(L) == str(nameB)}
            if not a_set or not b_set:
                status.setText("Each group needs ≥1 named cell — gate + name some "
                               "cells in Explore.")
                return
            ids_arr = np.asarray(ids_now)
            in_a = np.array([int(c) in a_set for c in ids_arr])
            in_b = np.array([int(c) in b_set for c in ids_arr])
            keep = in_a | in_b
            if in_a.sum() < 1 or in_b.sum() < 1:
                status.setText("Each group needs ≥1 cell WITH spectra (check the "
                               "gate/name labels).")
                return
            X = np.asarray(spec_now)[keep]; mask_b = in_b[keep]
            wn_a = np.asarray(wn_now)
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            run_btn.setEnabled(False); run_btn.setText("Running…")
            status.setText(f"Running {n_perm} permutations over {X.shape[1]} "
                           "wavenumbers…")
            from qtpy.QtCore import Qt as _QtWC
            QApplication.setOverrideCursor(_QtWC.CursorShape.WaitCursor)
            QApplication.processEvents()
            try:
                res = _gsx.permutation_test(X, mask_b, n_perm=n_perm,
                                            alpha=alpha, seed=0)
                # CO-PRIMARY raw test — truly-raw per-cell spectra for the SAME
                # cells from band_results, cropped to the identical preprocessed
                # wavenumber window. (Crop logic copied from
                # _build_group_stats_widget._run so the two paths are identical.)
                res_raw = None; raw_X = None; raw_wn = None
                st = _targeting_bridge.state or {}
                br = st.get("band_results")
                if br is not None:
                    _id2row = {int(c): i for i, c in enumerate(br.cell_ids)}
                    _rows = [_id2row.get(int(c)) for c in ids_arr[keep]]
                    if all(r is not None for r in _rows):
                        raw_full = np.asarray(br.spectra)[_rows]
                        raw_wn_full = np.asarray(br.wavenumbers)
                        _bgv = st.get("background_spectrum")   # co-primary raw subtract
                        if _bgv is not None:
                            import background as _bgx
                            raw_full = _bgx.subtract_background(raw_full, _bgv)
                        if raw_wn_full.size and wn_a.size:
                            lo = int(np.searchsorted(raw_wn_full, wn_a.min()))
                            hi = int(np.searchsorted(raw_wn_full, wn_a.max(),
                                                     side="right"))
                            raw_X = raw_full[:, lo:hi]; raw_wn = raw_wn_full[lo:hi]
                        else:
                            raw_X = raw_full; raw_wn = raw_wn_full
                        res_raw = _gsx.permutation_test(raw_X, mask_b,
                                                        n_perm=n_perm,
                                                        alpha=alpha, seed=0)
            except Exception as _e:
                QApplication.restoreOverrideCursor()
                status.setText(f"Error: {_e}")
                run_btn.setText("Run"); run_btn.setEnabled(True); return

            # Draw: mean±std (blue A / red B), then the two co-primary diff plots via
            # the shared _draw_diff_on / _gs_sig_mask helpers (no duplicated logic).
            mean_plot.clear()
            for _mask, _name, _col in ((~mask_b, str(nameA), (31, 119, 180)),
                                       (mask_b, str(nameB), (214, 39, 40))):
                m = X[_mask].mean(0); s = X[_mask].std(0)
                up = mean_plot.plot(wn_a, m + s, pen=None)
                dn = mean_plot.plot(wn_a, m - s, pen=None)
                mean_plot.addItem(pg.FillBetweenItem(up, dn, brush=(*_col, 40)))
                mean_plot.plot(wn_a, m, pen=pg.mkPen(_col, width=2), name=_name)
            _draw_diff_on(diff_plot, wn_a, res.delta, _gs_sig_mask(res, corr),
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            raw_diff_plot.clear()
            if res_raw is not None and raw_wn is not None:
                _draw_diff_on(raw_diff_plot, raw_wn, res_raw.delta,
                              _gs_sig_mask(res_raw, corr),
                              fwer_threshold=(res_raw.fwer_threshold
                                              if corr == "fwer" else None), Qt=Qt)

            # Group-named diff-plot axes (clearer than the fixed "B − A").
            diff_plot.setLabel("left", f"Δ = {nameB} − {nameA} (×0.001)", **_label_css)
            raw_diff_plot.setLabel("left", f"Δ raw = {nameB} − {nameA}", **_label_css)

            sig = _gs_sig_mask(res, corr)
            msg = f"{nameA} vs {nameB}: Preprocessed {int(np.sum(sig))} sig"
            if res_raw is not None:
                sig_r = _gs_sig_mask(res_raw, corr)
                msg += f" · Raw {int(np.sum(sig_r))} sig"
                if raw_wn is not None and raw_wn.shape == wn_a.shape \
                        and np.allclose(raw_wn, wn_a):
                    msg += f" · agree on {int(np.sum(sig & sig_r))}"
            status.setText(msg)
            _last["payload"] = {"res": res, "res_raw": res_raw, "raw_wn": raw_wn,
                                "wn": wn_a, "corr": corr, "alpha": alpha,
                                "n_perm": n_perm, "template": "compare",
                                "group_a": str(nameA), "group_b": str(nameB)}
            # Restore the UI FIRST so a header-formatting hiccup can never leave the
            # wait cursor set or the Run button disabled.
            QApplication.restoreOverrideCursor()
            run_btn.setText("Run")
            save_btn.setEnabled(True); run_btn.setEnabled(True)

            # Plain-language header (A→B transition framing) + wavenumber-window note.
            import ask_summary as _asum
            _cname = {"fwer": "Max-stat FWER", "fdr": "Permutation-FDR",
                      "raw": "Raw p"}.get(corr, corr)
            _h = _asum.compare_highlights(res.delta, sig, wn_a, res.p_raw)
            if _h is None:
                header.setText(f"From {nameA} to {nameB}: no wavenumbers reach "
                               f"significance ({_cname}, α={alpha:g}).")
            else:
                _pfl = 1.0 / (n_perm + 1)
                _ptxt = (f"p<{_pfl:.2g}" if _h["p"] <= _pfl else f"p={_h['p']:.3g}")
                _verb = "rises" if _h["rises"] else "falls"
                header.setText(
                    f"From {nameA} to {nameB}: {_h['n_sig']} wavenumbers change "
                    f"significantly ({_cname}, α={alpha:g}). Largest change at "
                    f"~{_h['wn']:.0f} cm⁻¹ — the signal {_verb} there "
                    f"(Δ={_h['delta']:+.3g}, {_ptxt}).")
            wn_note.setText(
                f"Analysis: {wn_a.min():.0f}–{wn_a.max():.0f} cm⁻¹ ({wn_a.size} points). "
                "Preprocessing crops to the informative Raman window — the region near "
                "the laser line and beyond ~3100 cm⁻¹ carries little cell signal and is "
                "dropped.")

            # "What this means" — raw (amplitude) vs preprocessed (composition), neutral.
            if res_raw is not None:
                _sig_r2 = _gs_sig_mask(res_raw, corr)
                _aligned = (raw_wn is not None and raw_wn.shape == wn_a.shape
                            and np.allclose(raw_wn, wn_a))
                _n_raw = int(np.sum(_sig_r2))
                _n_agree = int(np.sum(sig & _sig_r2)) if _aligned else 0
            else:
                _n_raw = 0; _n_agree = 0
            _rvp = _asum.raw_vs_preprocessed(int(np.sum(sig)), _n_raw, _n_agree, wn_a.size)
            _parts = [
                f"Comparing the mean spectra of {nameA} and {nameB}.",
                f"Preprocessed (baseline removed, then L2-normalized → shape / "
                f"composition, independent of overall brightness): {_rvp['n_pre']} "
                f"wavenumbers differ significantly.",
                (f"Raw (amplitude and shape): {_rvp['n_raw']}"
                 + (f"; {_rvp['n_agree']} agree." if res_raw is not None else ".")),
            ]
            if _rvp["raw_broad"]:
                _parts.append("The raw difference is broad — an overall-amplitude "
                              "difference (total signal), not band-specific; the "
                              "preprocessed result isolates the compositional bands.")
            if _h is not None:
                _parts.append(f"Largest preprocessed change: ~{_h['wn']:.0f} cm⁻¹ "
                              f"({nameA}→{nameB} the signal "
                              f"{'rises' if _h['rises'] else 'falls'} there).")
            means_lbl.setText("  ".join(_parts))
            means_box.setVisible(True)

        def _ask_run_correlate(*_a):
            import correlation as _corr
            spec, ids = ctx.get_data() if ctx is not None else (None, None)
            wn_a = np.asarray(ctx.wavenumbers) if (
                ctx is not None and ctx.wavenumbers is not None) else None
            if spec is None or wn_a is None:
                status.setText("Load band results first."); return
            dir_map = {"increases": "increase", "decreases": "decrease",
                       "changes either way": "either"}
            d = dir_map.get(dir_combo.currentText(), "either")
            xv = _ask_variable_values(var_combo.currentText())
            if xv is None or np.asarray(xv).size != np.asarray(spec).shape[0]:
                status.setText("That variable has no values for these cells."); return
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            run_btn.setEnabled(False); run_btn.setText("Running…")
            status.setText(f"Running {n_perm} permutations over "
                           f"{np.asarray(spec).shape[1]} wavenumbers…")
            from qtpy.QtCore import Qt as _QtWC
            QApplication.setOverrideCursor(_QtWC.CursorShape.WaitCursor)
            QApplication.processEvents()
            try:
                res = _corr.spearman_perm(np.asarray(spec), xv, direction=d,
                                          n_perm=n_perm, alpha=alpha, seed=0)
            except Exception as _e:
                QApplication.restoreOverrideCursor()
                status.setText(f"Error: {_e}")
                run_btn.setText("Run"); run_btn.setEnabled(True); return
            # CO-PRIMARY raw: truly-raw band_results spectra for these cells, cropped
            # to the SAME wavenumber window as the preprocessed spectra (identical
            # searchsorted crop to _ask_run_compare / Group Stats _run).
            res_raw = None; raw_wn = None
            st = _targeting_bridge.state or {}
            br = st.get("band_results")
            if br is not None:
                _id2row = {int(c): i for i, c in enumerate(br.cell_ids)}
                _rows = [_id2row.get(int(c)) for c in np.asarray(ids)]
                if all(r is not None for r in _rows):
                    # Whole block guarded (matches _ask_run_compare / Group Stats): a
                    # background length mismatch or crop error degrades to res_raw=None,
                    # never an uncaught exception that would wedge the Run button.
                    try:
                        raw_full = np.asarray(br.spectra)[_rows]
                        raw_wn_full = np.asarray(br.wavenumbers)
                        _bgv = st.get("background_spectrum")   # co-primary raw subtract
                        if _bgv is not None:
                            import background as _bgx
                            raw_full = _bgx.subtract_background(raw_full, _bgv)
                        lo = int(np.searchsorted(raw_wn_full, wn_a.min()))
                        hi = int(np.searchsorted(raw_wn_full, wn_a.max(), side="right"))
                        raw_X = raw_full[:, lo:hi]; raw_wn = raw_wn_full[lo:hi]
                        res_raw = _corr.spearman_perm(raw_X, xv, direction=d,
                                                      n_perm=n_perm, alpha=alpha,
                                                      seed=0)
                    except Exception:
                        res_raw = None; raw_wn = None
            mean_plot.clear()   # no A/B means for a correlation; top plot stays empty
            _draw_diff_on(diff_plot, wn_a, res.rho, _gs_corr_sig(res, corr),
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            diff_plot.setLabel("left", "ρ preprocessed", **_label_css)
            if res_raw is not None:
                _draw_diff_on(raw_diff_plot, raw_wn, res_raw.rho,
                              _gs_corr_sig(res_raw, corr),
                              fwer_threshold=(res_raw.fwer_threshold
                                              if corr == "fwer" else None), Qt=Qt)
                raw_diff_plot.setLabel("left", "ρ raw", **_label_css)
            else:
                raw_diff_plot.clear()
            _msg = (f"{var_combo.currentText()} vs Raman ({d}): "
                    f"{int(_gs_corr_sig(res, corr).sum())} sig (n={res.n})")
            if res_raw is not None:
                _msg += (f" · Raw: {int(_gs_corr_sig(res_raw, corr).sum())} sig "
                         f"(n={res_raw.n})")
                # spearman_perm drops non-finite rows independently for the raw vs
                # preprocessed spectra; if a preprocessing step introduced a NaN in
                # one but not the other the co-primary counts are over different
                # cells — surface that rather than compare them silently.
                if res_raw.n != res.n:
                    _msg += " · ⚠ raw/preprocessed used different cell counts"
            status.setText(_msg)
            _last["payload"] = {"template": "correlate",
                                "variable": var_combo.currentText(),
                                "direction": d, "res": res, "res_raw": res_raw,
                                "wn": wn_a, "raw_wn": raw_wn, "corr": corr,
                                "alpha": alpha, "n_perm": n_perm}
            # Restore the UI FIRST so a header-formatting hiccup can never leave the
            # wait cursor set or the Run button disabled.
            QApplication.restoreOverrideCursor()
            run_btn.setText("Run")
            save_btn.setEnabled(True); run_btn.setEnabled(True)

            # Plain-language header + wavenumber-window note.
            import ask_summary as _asum2
            _sig_c = _gs_corr_sig(res, corr)
            _hc = _asum2.correlate_highlights(res.rho, _sig_c, wn_a, res.p_raw)
            _var = var_combo.currentText()
            _dirw = {"increase": "increases", "decrease": "decreases",
                     "either": "changes"}.get(d, "changes")
            if _hc is None:
                header.setText(f"As {_var} {_dirw}: no wavenumbers reach significance "
                               f"(α={alpha:g}).")
            else:
                _pfl = 1.0 / (n_perm + 1)
                _ptxt = (f"p<{_pfl:.2g}" if _hc["p"] <= _pfl else f"p={_hc['p']:.3g}")
                _sign = "positively" if _hc["positive"] else "negatively"
                header.setText(
                    f"As {_var} {_dirw}, the Raman signal correlates most strongly at "
                    f"~{_hc['wn']:.0f} cm⁻¹ (ρ={_hc['rho']:+.2f}, {_sign}; {_ptxt}); "
                    f"{_hc['n_sig']} of {wn_a.size} wavenumbers significant.")
            wn_note.setText(
                f"Analysis: {wn_a.min():.0f}–{wn_a.max():.0f} cm⁻¹ ({wn_a.size} points). "
                "Preprocessing crops to the informative Raman window — the region near "
                "the laser line and beyond ~3100 cm⁻¹ carries little cell signal and is "
                "dropped.")

            # "What this means" — raw (amplitude) vs preprocessed (composition), neutral.
            _n_raw_c = 0; _n_agree_c = 0
            if res_raw is not None:
                _sig_rc = _gs_corr_sig(res_raw, corr)
                _n_raw_c = int(np.sum(_sig_rc))
                if raw_wn is not None and raw_wn.shape == wn_a.shape \
                        and np.allclose(raw_wn, wn_a):
                    _n_agree_c = int(np.sum(_sig_c & _sig_rc))
            _rvp_c = _asum2.raw_vs_preprocessed(int(np.sum(_sig_c)), _n_raw_c,
                                                _n_agree_c, wn_a.size)
            _cparts = [
                f"Correlating {_var} with the Raman intensity at each wavenumber.",
                f"Preprocessed (shape): {_rvp_c['n_pre']} bands correlate significantly.",
                f"Raw (amplitude): {_rvp_c['n_raw']}.",
            ]
            if _rvp_c["raw_broad"]:
                _cparts.append("Raw is broadly correlated across the window — an "
                               f"overall-amplitude effect (brighter cells); preprocessed "
                               f"isolates which bands track {_var}. Trust the "
                               "preprocessed bands for composition.")
            if _hc is not None:
                _cparts.append(f"Strongest preprocessed correlation: ~{_hc['wn']:.0f} "
                               f"cm⁻¹ (ρ={_hc['rho']:+.2f}, "
                               f"{'positively' if _hc['positive'] else 'negatively'}).")
            means_lbl.setText("  ".join(_cparts))
            means_box.setVisible(True)

        def _ask_run_nuc_cyt(*_a):
            import nucleus_points as _ncp
            st = _targeting_bridge.state or {}
            mask = st.get("nucleus_mask")
            if mask is None:
                status.setText("Segment nuclei first (Targeting Setup → "
                               "Segment nuclei), then Run.")
                save_btn.setEnabled(False); return
            psp = _explore_source.get_point_spectra() or {}
            if not psp:
                status.setText("No per-point spectra — import banded results first.")
                save_btn.setEnabled(False); return
            art = _explore_source.get_art() or {}
            wn = np.asarray(art.get("wn"), dtype=float)
            cells = st.get("mosaic_cells") or []
            cells_by_id = {int(c["id"]): c for c in cells
                           if c.get("id") is not None and not c.get("excluded")}
            positions = _ncp.reconstruct_point_positions(cells_by_id, psp)
            labels = _ncp.label_points(positions, mask)
            deltas, cell_ids, counts = _ncp.paired_cell_deltas(psp, labels)
            if len(cell_ids) < 2:
                status.setText("Not enough cells with BOTH a nuclear and a "
                               f"cytoplasm point (need ≥2; have {len(cell_ids)}).")
                save_btn.setEnabled(False); return
            n_perm = int(nperm_spin.value()); alpha = float(alpha_spin.value())
            corr = corr_combo.currentData()
            res = _gsx.paired_permutation_test(deltas, n_perm=n_perm,
                                               alpha=alpha, seed=0)
            nm, ns_, cm, cs = _ncp.pooled_region_means(psp, labels)
            mean_plot.clear()
            if nm.size:
                mean_plot.plot(wn, nm, pen=pg.mkPen((200, 30, 200), width=2),
                               name="nuclear")
            if cm.size:
                mean_plot.plot(wn, cm, pen=pg.mkPen((0, 170, 200), width=2),
                               name="cytoplasm")
            sig = _gs_sig_mask(res, corr)
            _draw_diff_on(diff_plot, wn, res.delta, sig,
                          fwer_threshold=(res.fwer_threshold if corr == "fwer"
                                          else None), Qt=Qt)
            n_sig = int(np.asarray(sig).sum())
            header.setText(f"Nuclear vs cytoplasm — {len(cell_ids)} cells paired, "
                           f"{n_sig} significant wavenumber(s) ({str(corr).upper()}).")
            status.setText(
                f"{counts['n_paired_cells']} cells paired · "
                f"{counts['n_nuclear_points']} nuclear pts · "
                f"{counts['n_cytoplasm_points']} cytoplasm pts · "
                f"{counts['n_excluded_cells']} cells excluded (single-region).")
            # Overlay the labeled points on the Targeting Setup BF (cross-scope).
            disp = [(positions[k][0], positions[k][1], labels[k])
                    for k in positions if k in labels]
            _targeting_bridge.show_nucleus_points(disp)
            _last["payload"] = {"template": "nuc_cyt", "res": res,
                                "wn": wn, "n_perm": n_perm, "alpha": alpha,
                                "corr": corr, "counts": counts,
                                "cell_ids": list(cell_ids)}
            save_btn.setEnabled(True)

        def _run(*_a):
            _m = tmpl_combo.currentData()
            if _m == "correlate":
                _ask_run_correlate()
            elif _m == "nuc_cyt":
                _ask_run_nuc_cyt()
            else:
                _ask_run_compare()
        run_btn.clicked.connect(_run)

        def _ask_save(*_a):
            """Persist the last Ask result as a provenance-stamped, JSON-friendly
            record appended to _state['ask_results'] (bundled into the next session
            save). Mirrors _build_group_stats_widget._save — same git-commit stamp,
            same co-primary preprocessed + raw payload structure. Handles both the
            Compare (delta / mean_B-mean_A) and Correlate (Spearman ρ) templates."""
            import datetime as _dt, os as _os_ask
            import provenance as _prov
            pay = _last["payload"]
            if pay is None:
                return
            res = pay["res"]
            _commit = "unknown"
            try:
                import subprocess as _sp
                _commit = _sp.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    cwd=_os_ask.path.dirname(_os_ask.path.abspath(__file__)),
                    stderr=_sp.DEVNULL).decode().strip() or "unknown"
            except Exception:
                _logger.debug("git commit hash lookup for provenance record", exc_info=True)
            if pay.get("template") == "correlate":
                payload = {
                    "template": "correlate",
                    "variable": pay["variable"], "direction": pay["direction"],
                    "wavenumbers": np.asarray(pay["wn"]).tolist(),
                    "rho": np.asarray(res.rho).tolist(),
                    "p_raw": np.asarray(res.p_raw).tolist(),
                    "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                    "params": {"preprocessing": _prov.preprocessing_params(cfg),
                               "correction": pay["corr"], "n_perm": pay["n_perm"],
                               "alpha": pay["alpha"], "n": res.n,
                               "fwer_threshold": float(res.fwer_threshold),
                               "test": "per-wavenumber Spearman ρ; permutation-only "
                                       "inference (x-rank shuffle w/o replacement); "
                                       "empirical (count+1)/(N+1) p; tail per "
                                       "direction; corrections max-stat FWER / "
                                       "permutation-FDR; CO-PRIMARY preprocessed + raw",
                               "git_commit": _commit,
                               "saved_at": _dt.datetime.now().isoformat(
                                   timespec="seconds")},
                }
                _res_raw = pay.get("res_raw")
                if _res_raw is not None:
                    payload["raw"] = {
                        "wavenumbers": np.asarray(pay["raw_wn"]).tolist(),
                        "rho": np.asarray(_res_raw.rho).tolist(),
                        "p_raw": np.asarray(_res_raw.p_raw).tolist(),
                        "fwer_sig": np.asarray(_res_raw.fwer_sig).astype(int).tolist(),
                        "fdr_sig": np.asarray(_res_raw.fdr_sig).astype(int).tolist(),
                        "n": _res_raw.n,
                        "fwer_threshold": float(_res_raw.fwer_threshold),
                    }
                    payload["raw"]["preprocessing"] = _prov.RAW_ARM_NOTE
                _targeting_shared.setdefault("state", {})
                _st = _targeting_bridge.state
                _st.setdefault("ask_results", []).append(payload)
                status.setText(status.text() +
                               f"  ✓ saved to session (commit {_commit}).")
                return
            if pay.get("template") == "nuc_cyt":
                res = pay["res"]
                payload = {
                    "template": "nuc_cyt",
                    "wavenumbers": np.asarray(pay["wn"]).tolist(),
                    "delta": np.asarray(res.delta).tolist(),
                    "p_raw": np.asarray(res.p_raw).tolist(),
                    "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                    "params": {"preprocessing": _prov.preprocessing_params(cfg),
                               "correction": pay["corr"], "n_perm": pay["n_perm"],
                               "alpha": pay["alpha"],
                               "n_paired_cells": pay["counts"]["n_paired_cells"],
                               "n_excluded_cells": pay["counts"]["n_excluded_cells"],
                               "n_nuclear_points": pay["counts"]["n_nuclear_points"],
                               "n_cytoplasm_points": pay["counts"]["n_cytoplasm_points"],
                               "cell_ids": pay["cell_ids"],
                               "fwer_threshold": float(res.fwer_threshold),
                               "test": "within-cell paired sign-flip permutation; "
                                       "delta=mean(nuclear)-mean(cytoplasm) per cell; "
                                       "empirical (count+1)/(N+1) p; corrections "
                                       "max-stat FWER / permutation-FDR",
                               "git_commit": _commit,
                               "saved_at": _dt.datetime.now().isoformat(
                                   timespec="seconds")},
                }
                _targeting_shared.setdefault("state", {})
                _targeting_bridge.state.setdefault(
                    "ask_results", []).append(payload)
                status.setText(status.text() +
                               f"  ✓ saved to session (commit {_commit}).")
                return
            payload = {
                "template": "compare",
                "group_a": pay["group_a"], "group_b": pay["group_b"],
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                "p_raw": np.asarray(res.p_raw).tolist(),
                "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                "params": {"preprocessing": _prov.preprocessing_params(cfg),
                           "correction": pay["corr"], "n_perm": pay["n_perm"],
                           "alpha": pay["alpha"], "n_a": res.n_a, "n_b": res.n_b,
                           "fwer_threshold": float(res.fwer_threshold),
                           "test": "two-tailed permutation (without replacement); "
                                   "delta=mean_B-mean_A; empirical (count+1)/(N+1) p; "
                                   "corrections max-stat FWER / permutation-FDR; "
                                   "CO-PRIMARY preprocessed + raw",
                           "git_commit": _commit,
                           "saved_at": _dt.datetime.now().isoformat(
                               timespec="seconds")},
            }
            _res_raw = pay.get("res_raw")
            if _res_raw is not None:
                payload["raw"] = {
                    "wavenumbers": np.asarray(pay["raw_wn"]).tolist(),
                    "delta": np.asarray(_res_raw.delta).tolist(),
                    "p_raw": np.asarray(_res_raw.p_raw).tolist(),
                    "fwer_sig": np.asarray(_res_raw.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(_res_raw.fdr_sig).astype(int).tolist(),
                    "n_a": _res_raw.n_a, "n_b": _res_raw.n_b,
                    "fwer_threshold": float(_res_raw.fwer_threshold),
                }
                payload["raw"]["preprocessing"] = _prov.RAW_ARM_NOTE
            _targeting_shared.setdefault("state", {})
            _st = _targeting_bridge.state
            _st.setdefault("ask_results", []).append(payload)
            status.setText(status.text() +
                           f"  ✓ saved to session (commit {_commit}).")
        save_btn.clicked.connect(_ask_save)

        def _ask_refresh(*_a):
            """Repopulate the group + variable pickers from the LIVE named groups /
            art, so groups gated or renamed (and FL channels loaded) AFTER this
            panel was first built appear as selectable options. Wired to fire when
            the Ask tab becomes visible; preserves the current selections when they
            are still valid so switching tabs never silently changes a run."""
            grp_live = _explore_source.get_groups() or {}
            cnt = _group_counts(grp_live)
            if cnt:
                groups_lbl.setText("Groups: " + " · ".join(
                    f"{_n} ({_k})" for _n, _k in sorted(cnt.items())))
            else:
                groups_lbl.setText("No named groups yet — gate + name some cells in "
                                   "Explore.")
            names_live = sorted(cnt.keys())
            for _cb, _default_idx in ((groupA_combo, 0), (groupB_combo, 1)):
                _prev = _cb.currentData()
                _cb.blockSignals(True)
                _cb.clear()
                for _n in names_live:
                    _cb.addItem(_n, _n)
                if _prev in names_live:
                    _cb.setCurrentIndex(names_live.index(_prev))
                elif _cb.count() > _default_idx:
                    _cb.setCurrentIndex(_default_idx)
                _cb.blockSignals(False)
            _artL = _explore_source.get_art() or {}
            _prevv = var_combo.currentData()
            var_combo.blockSignals(True)
            var_combo.clear()
            for _ch in ((_artL.get("fl") or {}).keys()):
                var_combo.addItem(f"Fluorescence: {_ch}", f"Fluorescence: {_ch}")
            for _vn in ("Cell Area", "Band A mean", "Band B mean"):
                var_combo.addItem(_vn, _vn)
            _vi = var_combo.findData(_prevv)
            if _vi >= 0:
                var_combo.setCurrentIndex(_vi)
            var_combo.blockSignals(False)
        w._ask_refresh = _ask_refresh

        if spec is None:
            run_btn.setEnabled(False)
            status.setText("Load band results, then set groups in Explore.")

        _on_template()
        return w

    def _build_help_widget():
        """App help window content (opened from the Help menu). Covers the
        whole workflow — modes, Targeting Setup, Explore selection/gating/
        bands — plus a Results/Analysis reference. Keep extending the html
        string as features change."""
        html = """
        <h2>Raman Cell Explorer &mdash; Help</h2>

        <h3>What this app is</h3>
        <p><b>Raman Cell Explorer</b> is a desktop application, built on the napari viewer, for exploring single-cell Raman spectra alongside fluorescence and bright-field images of the same cells. It loads a bright-field image, segmented cells, and a WITEC Raman area scan, then lets you target which cells were measured, inspect their preprocessed spectra, and analyze the population with clustering and heatmaps.</p>

        <h3>The top-level modes</h3>
        <p>The app works as a set of <b>full-window modes</b>, reached from the menu bar (next to napari's <code>File</code> menu). Entering a mode swaps the main window's central area for that mode's panel; switching modes swaps it back. The active mode is marked in the menu bar with a leading <b>&#9679;</b> bullet.</p>
        <ul>
        <li><b>Targeting Setup</b> &mdash; the starting point. Load your bright-field image and configuration, identify cells, and mark the corners of the Raman scan area so the scan can be aligned to the image and the measured cells identified. This is where a session begins.</li>
        <li><b>Explore</b> &mdash; browse the targeted Raman data for the loaded session. Click a measured cell (or a point on the two-band scatter) to view its preprocessed spectrum in the docked Selected-Cell Spectra panel. Entering Explore auto-loads from the current session and scan, so no manual build step is needed; it rebuilds only when the scan has changed.</li>
        <li><b>Results</b> &mdash; population-level analysis of the targeted scan. The same clustering and heatmap panel as the older Analysis view, but fed by the Explore data: a cell image on the left and <i>Clustering</i> / <i>Heatmap</i> tabs on the right (PCA, UMAP, t-SNE, K-means/HDBSCAN). Selection is two-way &mdash; clicking an embedding dot or a cell outlines it (in red), and an active cluster overlay colors the cells by cluster.</li>
        </ul>

        <h3>Help</h3>
        <p>Click <b>Help</b> in the menu bar to open this window at any time. It documents the whole app: the modes above, the Explore controls (selection, gating, bands) below, and a reference for the Results / Analysis tools at the end.</p>

        <h3>Switching modes</h3>
        <p>Click <b>Targeting Setup</b>, <b>Explore</b>, or <b>Results</b> in the menu bar to switch. The app <i>lands on Targeting Setup</i> automatically at startup. The Targeting Setup and Explore panels are each built once and re-shown when you return, so the work in them is retained; the Results panel is rebuilt from the current Explore data each time you enter it.</p>
        <p><i>Note:</i> the menu bar also has a <b>Show Hidden Menus</b> item at the bottom of the <code>File</code> menu. The older <b>Setup</b> and <b>Analysis</b> modes (and napari's built-in <code>View</code>, <code>Layers</code>, <code>Plugins</code>, and <code>Window</code> menus) are hidden by default to reduce clutter; this toggle brings them back for the current session.</p>

        <h3>Typical end-to-end workflow</h3>
        <p>Work left-to-right through the modes in the order they appear in the menu bar:</p>
        <ul>
        <li><b>1. Targeting Setup</b> &mdash; load the bright-field image and config, segment/identify cells, mark the four Raman scan corners, and load the scan to determine which cells were measured.</li>
        <li><b>2. Explore</b> &mdash; review the targeted data cell by cell; click cells or scatter points to inspect individual spectra.</li>
        <li><b>3. Results</b> &mdash; cluster and visualize the whole measured population (PCA/UMAP/t-SNE embeddings, heatmaps), with selection synced back onto the cell image.</li>
        </ul>

        <h3>Targeting Setup</h3>
        <p><b>Targeting Setup</b> is the mode where you segment cells on the brightfield (BF) image and define the targets for a Raman scan. You load a BF mosaic, click the four outer grid corners, type the matching stage coordinates, set parameters, and run the pipeline to produce a list of cell and blank-spot targets overlaid on the BF.</p>
        <p>The <b>Segmentation Tuning</b> panel (left dock) lets you re-run the cell-detection pipeline interactively. Detection runs in two stages: DAPI nuclei provide watershed seeds, the BF image provides the whole-cell mask, and the two are combined to split touching cells into individual labels. Adjust a value and the <i>Cells</i> layer updates a moment later as a live preview; click <b>Re-Segment</b> to commit.</p>
        <p><b>DAPI Nuclei</b> (seed nuclei from the DAPI channel):</p>
        <ul>
        <li><b>Min Peak Distance (µm)</b> — splits touching nuclei that share one threshold blob. Two nucleus centers closer than this are merged into a single label, so smaller values split dense clusters more aggressively.</li>
        <li><b>Gaussian Sigma (px)</b> — blur applied before thresholding, to suppress hot pixels.</li>
        <li><b>Otsu Offset</b> — value added to the automatic Otsu threshold. Positive is more selective (fewer/smaller nuclei); negative is more permissive.</li>
        <li><b>Min Nucleus Area (µm²)</b> — nuclei smaller than this are dropped.</li>
        </ul>
        <p><b>Brightfield Mask</b> (whole-cell mask from the BF image; cells appear dark on a bright background):</p>
        <ul>
        <li><b>Gaussian Sigma (px)</b> — blur applied before thresholding.</li>
        <li><b>Otsu Offset</b> — added to the automatic BF threshold; positive is more selective, negative more permissive.</li>
        <li><b>Close Radius (px)</b> — morphological closing that seals small gaps inside a cell so it stays one solid blob.</li>
        <li><b>Open Radius (px)</b> — morphological opening that erodes thin features to break narrow bridges between adjacent cells. Set to <code>0</code> to skip.</li>
        <li><b>Fill Holes</b> — patches remaining interior holes in the mask.</li>
        </ul>
        <p><b>Cell Filtering:</b> <i>Min Cell Area (µm²)</i> is a debris cutoff — cells smaller than this are dropped.</p>
        <p><b>Engine:</b> by default segmentation uses the DAPI-seed + BF-mask + watershed pipeline above. You can instead switch to Cellpose:</p>
        <ul>
        <li><b>Use Cellpose (cyto3, BF + DAPI)</b> — runs the Cellpose deep-learning model on the stacked BF + DAPI image instead of the built-in pipeline. The model loads on first use (this can take several seconds). In Cellpose mode the live preview is disabled — you must click <b>Re-Segment</b> to run.</li>
        <li><b>Cell Diameter (px, 0=auto)</b> — expected cell diameter passed to Cellpose; leave at <code>0</code> to let Cellpose estimate it automatically. Only used in Cellpose mode.</li>
        </ul>
        <p><b>Re-Segment</b> commits the current parameters: it re-runs the full pipeline (nuclei → BF mask → watershed → per-cell properties → per-cell Raman spectra) and refreshes every dependent layer and panel. Cell IDs are renumbered, so your current selection, Group A, Group B, and any gate are cleared. <b>Save Segmentation to Disk</b> writes the current cell labels, per-cell table, and per-cell spectra into <code>data/processed/&lt;map_id&gt;/</code> so they persist and load automatically next launch. The grey status line below the buttons shows the current cell count and how many cells lie in the Raman scan area.</p>

        <h3>Selecting, Gating &amp; Grouping Cells</h3>
        <p>The app keeps a single <i>working selection</i> of cells. Selected cells are outlined in <b>cyan</b> on the image (the <code>Selected (cyan)</code> layer). The same selection drives the spectra panel and the scatter plot. You build it by clicking individual cells, by drawing a gate on the image, or by drawing a gate on the scatter.</p>
        <ul>
        <li><b>Select on the image:</b> click <code>Cells</code> in the layer list (left), then <b>left-click</b> a cell. Clicking a cell toggles it in or out of the selection; clicking empty background does nothing.</li>
        <li><b>Select on the scatter:</b> click a dot to toggle that cell in or out of the selection (disabled while you are drawing a scatter gate).</li>
        </ul>
        <p>Each click also prints the cell's metadata and spectrum statistics to the console, handy for inspecting outliers.</p>
        <p><b>Image gate</b> — click the <code>Gates (draw polygon ↓)</code> layer in the layer list; the polygon tool is already its active mode. Click to place vertices, then close the polygon (double-click closes; the startup usage banner notes Enter as well). Every cell whose centroid falls inside the polygon is <b>added</b> to the current selection. If the polygon encloses no centroids, the status bar warns you may have drawn on the wrong layer.</p>
        <p><b>Scatter gate</b> — in the two-band scatter panel, click <b>Polygon Gate</b>, click vertices on the scatter, then close by double-clicking (or by clicking the first, enlarged vertex). Unlike the other tools, the scatter gate <b>is</b> the selection: cells inside it light up live, and dragging any <i>edge</i> translates the whole gate while the selection follows (drag a vertex to reshape). <b>Clear Gate</b> removes the scatter gate and clears the selection it was driving.</p>
        <p><b>Clearing:</b> <code>c</code> (or <b>Clear Selection</b>) empties the working selection (drawn image gates stay on screen); <code>x</code> removes all polygons from the image <code>Gates</code> layer.</p>
        <p><b>Group A vs Group B</b> — freeze a selection as a named group to compare two populations. Group A draws a <b>red</b> outline, Group B a <b>green</b> outline, and the spectra panel adds a mean ± std band for each frozen group.</p>
        <ul>
        <li><code>a</code> / <b>Set Group A</b> — freeze the current selection as Group A, then clear the working selection so you can pick the next group.</li>
        <li><code>b</code> / <b>Set Group B</b> — freeze the current selection as Group B (same behavior).</li>
        <li><code>r</code> / <b>Reset Groups</b> — clear both groups. The working selection is left untouched.</li>
        </ul>
        <p>Each freeze replaces (not adds to) that group's previous contents and re-activates the <code>Cells</code> layer so your next clicks select cells. Pressing <code>a</code> or <code>b</code> with nothing selected just shows a reminder in the status bar.</p>

        <h3>Spectra, Bands &amp; Two-Band Scatter</h3>
        <p>Two right-docked panels let you read the Raman spectrum of any selected cell, define two spectral bands, and compare per-cell band intensities across the whole scan.</p>
        <p><b>Selected-Cell Spectra</b> draws one curve per currently selected cell. The x-axis is <b>Raman Shift (rel. cm⁻¹)</b> and the y-axis is <b>Intensity (L2-Norm a.u.)</b>. Each cell gets its own color; curves clear and redraw whenever the selection changes. Cells whose spectrum is entirely missing (all-NaN) are skipped.</p>
        <p><b>Band A and Band B</b> — two shaded windows sit on the spectrum: <b>Band A</b> (orange) and <b>Band B</b> (blue). Each is defined by a center wavenumber and a half-width ("filter"). Set them two ways:</p>
        <ul>
        <li><b>Drag</b> a shaded band left or right to move its center; the width is locked while dragging.</li>
        <li><b>Type exact values</b> in the row below the plot: each band has a <code>Wavenumber:</code> box (center, <code>cm⁻¹</code>) and a <code>Filter ±:</code> box (half-width, <code>cm⁻¹</code>). The <code>Filter ±</code> box is the only control for band width.</li>
        </ul>
        <p>Drag and numeric boxes stay in sync. Adjusting <b>Band A</b> repaints the <b>Band Intensity (cells)</b> image layer: each cell is colored (magma colormap) by its mean intensity within the Band A window, with contrast auto-scaled to the 2nd–98th percentile so colors stay readable as you move the band.</p>
        <p><b>Two-Band Scatter</b> — each in-scan cell is one dot. By default the axes are <b>Mean Intensity in Band A</b> (x) versus <b>Mean Intensity in Band B</b> (y), both reflecting the current band windows, so moving a band moves the dots. Dot colors mark state: gray = unselected, cyan = selected, red = Group A, green = Group B.</p>
        <ul>
        <li><b>Click a dot</b> to toggle that cell in/out of the selection.</li>
        <li><b>Polygon Gate</b> enters drawing mode (the gate <i>is</i> the selection, updating live as you drag it); <b>Clear Gate</b> removes it.</li>
        <li><b>Right-click an axis title</b> to change what that axis shows. Besides Band A and Band B, the menu offers <b>Cell Area</b> (µm²), <b>Fluorescence Intensity</b> (a.u.), and <b>Cell Count</b>. Choosing Cell Count on one axis turns the plot into a histogram of the other axis's metric (polygon gating is disabled in that mode).</li>
        </ul>

        <h3>Keyboard Shortcuts &amp; Navigation</h3>
        <p>The image canvas uses standard napari navigation, plus single-key shortcuts for selection and grouping. These keys act on the viewer, so make sure the image canvas (not a text box) has focus when you press them.</p>
        <ul>
        <li><b>Pan</b> &mdash; <i>drag</i> with the mouse. <b>Zoom</b> &mdash; <i>scroll</i> (trackpad <i>pinch</i> also works on some machines).</li>
        <li><code>=</code> &mdash; zoom in (1.25&times;); <code>-</code> &mdash; zoom out; <code>Ctrl</code>+<code>0</code> &mdash; reset the view to fit.</li>
        <li><code>c</code> &mdash; clear the current selection (drawn gates stay). <code>x</code> &mdash; clear all drawn image gates.</li>
        <li><code>a</code> / <code>b</code> &mdash; freeze the selection as Group A (red) / Group B (green). <code>r</code> &mdash; reset both groups (the live selection is left untouched).</li>
        </ul>

        <h2>Results &amp; Analysis Reference</h2>

        <h3>Silhouette Score</h3>
        <p>A clustering-quality metric in the range [-1, +1]. Higher = clearer
        cluster separation. We use the standard Kaufman &amp; Rousseeuw (1990)
        interpretation thresholds:</p>
        <ul>
            <li><b style='color: #2ca02c;'>● Strong Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.7</li>
            <li><b style='color: #7fbf3f;'>● Reasonable Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.5</li>
            <li><b style='color: #ff9f00;'>● Weak Clustering</b> &nbsp;&mdash;&nbsp; score &gt; 0.25 &nbsp;(may be artifact, interpret cautiously)</li>
            <li><b style='color: #d62728;'>● Poor Clustering</b> &nbsp;&mdash;&nbsp; score &le; 0.25 &nbsp;(no substantial structure)</li>
        </ul>

        <h3>Clustering Sub-Tabs</h3>
        <p>All three sub-tabs share the same <i>Cluster overlay</i> dropdown.
        The default is <b>K-means</b> so clusters and the <i>Select cluster</i>
        button are ready on tab open; switch to <b>HDBSCAN</b> for density-based
        clustering, or <b>None</b> for the raw embedding (colored by
        group/selection). Silhouette indicator reports cluster quality live.</p>
        <p><b>PCA</b> &mdash; Linear projection onto the top 2 principal components.
        Cluster overlay runs on the full 10-component PCA representation so it
        uses more information than just the visible 2-D scatter. The
        <i>loadings</i> plot at the bottom shows which wavenumbers contribute
        most to each PC (direct biochemical interpretation).</p>
        <p><b>UMAP / t-SNE</b> &mdash; Nonlinear embeddings preserving local
        spectral structure. Cluster overlay runs on the 2-D embedding
        coordinates (which IS the method's full output).</p>

        <h3>K-means vs HDBSCAN</h3>
        <p><b>K-means</b> requires you to set K explicitly and assumes roughly
        spherical clusters of similar size. Good for quick exploration.</p>
        <p><b>HDBSCAN</b> finds clusters of arbitrary shape by local density.
        It chooses the number of clusters automatically and labels low-density
        points as <i>noise</i> (shown grey). Tune <i>Min size</i> to control
        how dense a region must be to count as a cluster.</p>

        <h3>Select Cluster</h3>
        <p>Enables only after a clustering method is active. Toggle the
        <i>Select cluster</i> button ON, then click any dot &mdash; every cell
        in that dot's cluster gets added to the selection (or removed if any of
        them were already selected). Selection propagates to the image canvas
        and every other open embedding plot. Cell outlines on the image canvas
        are drawn in the same color as the cluster's dots, so it's easy to tell
        which cluster a cell belongs to at a glance; cells added by other
        means (manual click, gates) still get the default cyan outline.
        Changing the cluster method or K / Min size auto-resets the button
        (cluster IDs would otherwise become stale). For HDBSCAN, clicking a
        grey noise dot selects all noise cells.</p>

        <h3>What's in "in Raman scan area"?</h3>
        <p>Cells whose centroid lies inside the yellow Raman scan polygon
        (scan_class &isin; &#123;full, partial&#125;). Only these cells have
        Raman spectra, so analyses operate on this subset only.</p>

        <h3>Embedding Cache</h3>
        <p>UMAP and t-SNE coordinates are saved to
        <code>data/processed/&lt;map_id&gt;/embeddings_cache.npz</code>. Subsequent
        runs with the same data + parameters load instantly. Re-segmenting
        changes the spectra fingerprint and automatically invalidates the cache.</p>
        """
        text = QLabel(html)
        text.setWordWrap(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setAlignment(Qt.AlignmentFlag.AlignTop)
        text.setStyleSheet("padding: 14px; background: white;")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(text)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        return scroll

    def _gs_sig_mask(res, corr):
        """Significant-wavenumber bool for a group_stats.PermResult under `corr`
        ('raw' -> p_raw<alpha, 'fdr' -> fdr_sig, else fwer_sig)."""
        return ((res.p_raw < res.alpha) if corr == "raw"
                else (res.fdr_sig if corr == "fdr" else res.fwer_sig))

    def _draw_diff_on(plot, wn, delta, sig, fwer_threshold=None, Qt=None):
        """Draw one difference/correlation curve (`delta` vs `wn`). Every tested
        wavenumber gets a dot colored by DIRECTION × significance:
          GREEN = significant increase (delta > 0), RED = significant decrease
          (delta < 0), BLUE = not significant either way. `sig` is the significance
          mask from the selected correction. Optional ±threshold guide lines. `plot`
          is a pyqtgraph PlotWidget; `Qt` is qtpy.QtCore.Qt (passed so this stays
          scope-independent)."""
        import numpy as _np
        import pyqtgraph as _pg
        from diff_display import (sig_point_classes as _spc,
                                  COLOR_UP as _CU, COLOR_DOWN as _CD, COLOR_NS as _CN)
        plot.clear()
        _dash = Qt.PenStyle.DashLine if Qt is not None else None
        plot.addLine(y=0, pen=_pg.mkPen((150, 150, 150), style=_dash))
        _wn = _np.asarray(wn); _dv = _np.asarray(delta)
        plot.plot(_wn, _dv, pen=_pg.mkPen((30, 30, 30), width=1))
        if fwer_threshold is not None:
            _dot = Qt.PenStyle.DotLine if Qt is not None else None
            for _y in (fwer_threshold, -fwer_threshold):
                plot.addLine(y=_y, pen=_pg.mkPen((180, 120, 30), style=_dot))
        _cls = _spc(_dv, sig)
        # Non-significant dots first (smaller + semi-transparent) so the significant
        # green/red dots sit on top and stay legible even across the ~600-point window.
        if _cls["ns"].any():
            plot.plot(_wn[_cls["ns"]], _dv[_cls["ns"]], pen=None, symbol="o",
                      symbolSize=4, symbolBrush=_CN + (80,), symbolPen=None)
        for _m, _c in ((_cls["up"], _CU), (_cls["down"], _CD)):
            if _m.any():
                plot.plot(_wn[_m], _dv[_m], pen=None, symbol="o", symbolSize=6,
                          symbolBrush=_c, symbolPen=None)

    # Remembers the last-open Results tab (top-level index) and Clustering sub-tab
    # index across panel rebuilds (every Explore->Results switch rebuilds the panel),
    # so the user returns to where they left off. Session-run scope only.
    _results_tab_state = {"top": 0, "clustering": 0}

    # E13 stage A: the analysis tab panel is now the AnalysisPanel controller class
    # (src/analysis_panel.py). The four per-tab builders stay as closures here and are injected as
    # callables (their deep main()-capture surface never touches the class); _results_tab_state is
    # shared by reference so the last-open tab persists across rebuilds. `_make_analysis_panel` stays
    # a thin delegator so both call sites are unchanged.
    import analysis_panel as _ap
    _analysis_panel = _ap.AnalysisPanel(
        build_ask=_build_ask_widget, build_clustering=_build_clustering_widget,
        build_heatmap=_build_heatmap_widget, build_group_stats=_build_group_stats_widget,
        results_tab_state=_results_tab_state)

    def _make_analysis_panel(ctx=None, parent=None):
        """Thin delegator to the extracted AnalysisPanel controller (roadmap E13)."""
        return _analysis_panel.build(ctx, parent)

    def _set_active_mode_style(active):
        """Thin delegator to ModeStyler (roadmap E14). setFont(bold) is unreliable on QMenuBar, so the
        active mode is marked by prefixing a ● bullet to its label (the ``&`` preserves the Alt
        accelerator). The styler is built once the six mode actions exist (just below); this closure
        resolves it at call time."""
        return _mode_styler.set_active(active)

    # E14 foundation: the central-widget swap machinery is now the CentralWidgetSwapper class
    # (src/central_swapper.py) — a verbatim lift, injected with the app's single live QMainWindow so it
    # is unit-testable offscreen (see test_central_swapper.py, 17 characterization cases). main() keeps
    # thin _show_central_override / _restore_napari_central delegators so every mode-switch call site is
    # unchanged. Entering a full-window mode (Targeting Setup / Explore / Results / Help) swaps napari's
    # canvas out for that mode's panel and stashes the canvas under a hidden holder (so it is never a
    # parentless top-level that ghosts on re-expose); switching back restores it.
    import central_swapper as _cs
    _central_swapper = _cs.CentralWidgetSwapper(viewer.window._qt_window)
    # The swapper early-binds this QMainWindow; valid only because napari keeps ONE _qt_window for the
    # app lifetime (see the hazard note in central_swapper). Assert the ghost-prevention holder really
    # parented to it.
    assert _central_swapper.holder.parent() is viewer.window._qt_window

    def _show_central_override(widget):
        """Thin delegator to CentralWidgetSwapper.show_override (roadmap E14 foundation)."""
        return _central_swapper.show_override(widget)

    def _restore_napari_central():
        """Thin delegator to CentralWidgetSwapper.restore (roadmap E14 foundation)."""
        return _central_swapper.restore()

    # Help mode — full-window, like Targeting Setup / Explore / Results: clicking
    # Help swaps the central area to the app help document (built once, reused).
    _help_holder = {"widget": None}

    def _switch_to_help():
        if _help_holder["widget"] is None:
            _help_holder["widget"] = _build_help_widget()
        _show_central_override(_help_holder["widget"])
        _set_active_mode_style("Help")

    # Mode actions in the menubar — click switches mode.
    from qtpy.QtWidgets import QAction
    _menubar = viewer.window._qt_window.menuBar()

    # Locate napari's built-in "File" menu and the top-level action right after
    # it, so we can (a) add Save/Load Session into File and (b) place Targeting
    # Setup immediately to the right of File.
    _file_menu = None
    _after_file_action = None
    _top_actions = _menubar.actions()
    for _i, _a in enumerate(_top_actions):
        if _a.menu() and _a.text().replace("&", "").strip().lower() == "file":
            _file_menu = _a.menu()
            if _i + 1 < len(_top_actions):
                _after_file_action = _top_actions[_i + 1]
            break

    # Targeting Setup, then Explore, sit right after File rather than at the end.
    _targeting_setup_action = QAction("&Targeting Setup", _menubar)
    _explore_action = QAction("&Explore", _menubar)
    _results_action = QAction("&Results", _menubar)
    # Help is also a full-window mode; created here so the active-mode styler can
    # reference it. Inserted into the menubar (where napari's Help menu sits) and
    # wired to _switch_to_help further below.
    _help_action = QAction("&Help", _menubar)
    if _after_file_action is not None:
        # insertAction puts each item BEFORE the reference, so inserting in this
        # order yields: File · Targeting Setup · Explore · Results · …
        _menubar.insertAction(_after_file_action, _targeting_setup_action)
        _menubar.insertAction(_after_file_action, _explore_action)
        _menubar.insertAction(_after_file_action, _results_action)
    else:
        _menubar.addAction(_targeting_setup_action)
        _menubar.addAction(_explore_action)
        _menubar.addAction(_results_action)

    # E14: the active-mode menubar styling is now ModeStyler (src/app_shell.py); the
    # _set_active_mode_style closure above delegates to it. Built here, once the six mode actions exist.
    import app_shell as _ash
    _mode_styler = _ash.ModeStyler([
        ("Targeting Setup", _targeting_setup_action, "&Targeting Setup"),
        ("Explore", _explore_action, "&Explore"),
        ("Results", _results_action, "&Results"),
        ("Help", _help_action, "&Help"),
    ])

    # Pre-warm the analysis imports (scikit-learn) in a background thread at
    # startup. The first time these are imported, Python does a few seconds of
    # work; doing it lazily during the first switch to Analysis / Results froze
    # the UI mid-build and flashed a brief stray window. Warming the import
    # cache now means the first build is instant and there's no flash. Daemon
    # thread so it never blocks shutdown; failures are harmless (the builders
    # still import lazily as a fallback).
    import threading as _threading

    def _prewarm_analysis_imports():
        try:
            import sklearn.decomposition  # noqa: F401
            import sklearn.cluster        # noqa: F401
            import sklearn.metrics        # noqa: F401
        except Exception:
            _logger.debug("sklearn analysis import pre-warm", exc_info=True)
    try:
        _threading.Thread(target=_prewarm_analysis_imports, daemon=True).start()
    except Exception as _exc:
        _logger.debug(f"[analysis] import pre-warm skipped: {_exc}")

    # Targeting Setup action is wired to its switch fn further below, once the
    # switch fn (which depends on the panel builder) is defined.
    _set_active_mode_style("Targeting Setup")

    # Save/Load Session live as entries in the File menu. The actual handlers
    # are defined when the Targeting Setup panel is first built and registered
    # here; these menu wrappers ensure the panel exists, then invoke them.
    _targeting_session_ops = {}
    # Shared handle to the Targeting Setup panel's live state dict (bf_img,
    # labels, scan_path, point_list_path, …), so the Explore panel can read the
    # currently loaded session/scan. Populated when Targeting Setup is built.
    _targeting_shared = {}
    # Explore panel ops (e.g. auto-build on entry), registered when it's built.
    _explore_ops = {}
    # Typed facades over the two bridge dicts (roadmap E12) — the stable surface the window builders
    # take (E13). Wrap the live dicts (populated later by the builders), centralizing each op's
    # correct fallback. Additive for now; consumers migrate onto them cluster by cluster.
    import bridges as _bridges
    _explore_source = _bridges.ExploreDataSource(_explore_ops)
    _targeting_bridge = _bridges.TargetingBridge(_targeting_shared)

    def _menu_save_session():
        _open_targeting_setup_window()       # ensure panel + handlers exist
        op = _targeting_session_ops.get("save")
        if op:
            op()

    def _menu_load_session():
        _mode_router.switch("Targeting Setup")   # build + show the panel, then load
        op = _targeting_session_ops.get("load")
        if op:
            op()

    if _file_menu is not None:
        # Add our session entries, then hide every OTHER File entry — this
        # workflow doesn't need napari's layer / IO / screenshot actions. We
        # hide (not remove) so napari's internals + keyboard shortcuts stay
        # intact, and re-apply on aboutToShow in case napari repopulates the
        # menu.
        _save_act = _file_menu.addAction("Save Session", _menu_save_session)
        _open_act = _file_menu.addAction("Open Session", _menu_load_session)
        _session_acts = {_save_act, _open_act}

        # Square corners + a little wider. A stylesheet makes Qt draw the menu
        # frame itself (square border), and min-width widens it.
        _file_menu.setStyleSheet(
            "QMenu { border: 1px solid #9a9a9a; border-radius: 0px;"
            " min-width: 200px; }"
            "QMenu::item { padding: 6px 28px; }"
        )

        def _square_menu_corners():
            # On Windows 11 the rounded corners come from the OS compositor
            # (DWM), which a stylesheet can't override — ask DWM not to round
            # this popup. Best-effort + Windows-only; harmless elsewhere.
            try:
                import ctypes
                from ctypes import wintypes
                _hwnd = int(_file_menu.winId())
                _DWMWA_WINDOW_CORNER_PREFERENCE = 33
                _DWMWCP_DONOTROUND = 1
                _val = ctypes.c_int(_DWMWCP_DONOTROUND)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    wintypes.HWND(_hwnd),
                    ctypes.c_uint(_DWMWA_WINDOW_CORNER_PREFERENCE),
                    ctypes.byref(_val), ctypes.sizeof(_val),
                )
            except Exception:
                _logger.debug("file menu square-corner styling", exc_info=True)

        def _prune_file_menu():
            for _act in _file_menu.actions():
                _act.setVisible(_act in _session_acts)
            _square_menu_corners()

        _prune_file_menu()
        try:
            _file_menu.aboutToShow.connect(_prune_file_menu)
        except Exception:
            _logger.debug("file menu prune-on-show signal connect", exc_info=True)
    else:
        _menubar.addAction("Save Session", _menu_save_session)
        _menubar.addAction("Open Session", _menu_load_session)

    # ---- Targeting Setup window --------------------------------------------
    # Drag-and-drop a BF mosaic, click 4 outer grid corners, type 4 stage
    # coords (µm), set parameters, click Run — the full pipeline executes
    # in-process and shows cell + blank targets overlaid on the BF.

    _targeting_setup_windows = []

    class _DropWidget(QWidget):
        """Plain QWidget that accepts image file drops. Used as the central
        content of the Targeting Setup *dock* (we no longer pop a separate
        QMainWindow, so the drop handling lives on the docked widget itself)."""
        def __init__(self, on_drop, *a, **kw):
            super().__init__(*a, **kw)
            self.setAcceptDrops(True)
            self._on_drop = on_drop

        def dragEnterEvent(self, e):
            if e.mimeData().hasUrls():
                e.acceptProposedAction()

        def dropEvent(self, e):
            for url in e.mimeData().urls():
                p = url.toLocalFile()
                if p.lower().endswith((".tif", ".tiff", ".png", ".bmp")):
                    self._on_drop(p)
                    break

    # E13 stage D: thin delegator to the extracted TargetingWindow controller (src/targeting_window.py).
    # The controller is constructed lower in main() (after its Results-helper captures exist); this
    # closure resolves it at call time (first call = the startup switch, well after that construction).
    def _open_targeting_setup_window():
        """Thin delegator to the extracted TargetingWindow controller (roadmap E13)."""
        return _targeting_window_obj.open()

    # E13 stage C: the Explore mode central widget is now the ExploreWindow controller class
    # (src/explore_window.py). Only 8 symtable-verified main()-captures are injected; the 86 nested
    # closures + _ExBuildSignals stay INSIDE open() as a verbatim body (a capture-binding preamble
    # rebinds the 8 to locals), so the moved code is byte-identical apart from that preamble. The
    # instance owns the _explore_windows singleton (nothing else in main() referenced it).
    import explore_window as _ew
    _explore_window_obj = _ew.ExploreWindow(
        cfg=cfg, viewer=viewer, cluster_palette=_cluster_palette, explore_ops=_explore_ops,
        precompute_embeddings=_precompute_embeddings, targeting_bridge=_targeting_bridge,
        targeting_shared=_targeting_shared,
    )

    def _open_explore_window():
        """Thin delegator to the extracted ExploreWindow controller (roadmap E13)."""
        return _explore_window_obj.open()

    def _switch_to_targeting_setup():
        central = _open_targeting_setup_window()   # builds + registers on first call
        _show_central_override(central)
        # Re-apply the view orientation: the reparent/re-show resets the viewport
        # rotation, so re-run flips+rotation one event-loop turn after the panel is
        # back and re-sized (else the BF returns mis-rotated).
        _ro = _targeting_shared.get("reapply_orient")
        if _ro:
            from qtpy.QtCore import QTimer as _QT_ro
            _QT_ro.singleShot(0, _ro)
        _set_active_mode_style("Targeting Setup")

    def _switch_to_explore():
        central = _open_explore_window()           # builds on first call
        _show_central_override(central)
        _ro_ex = _targeting_shared.get("reapply_explore_orient")
        if _ro_ex:
            from qtpy.QtCore import QTimer as _QT_roe
            _QT_roe.singleShot(0, _ro_ex)          # match Targeting flip/rotate
        _set_active_mode_style("Explore")
        # Auto-load from the currently loaded session/scan (no manual Build
        # needed); rebuilds only when the scan changed since last time.
        _explore_source.autobuild()

    # ---- Results mode: the Analysis clustering/heatmap panel, driven by the
    # Explore tab's targeted-scan data (via the shared _make_analysis_panel) ---
    _results_windows = []
    # Holds the (empty) panel holder + ctx for the most recent Results build, so
    # _populate_results_panel can build the heavy panel into it AFTER the central
    # widget is shown (avoids a stray top-level flash during construction).
    _results_state = {"holder": None, "ctx": None, "built": False, "token": None}

    def _results_embcache_path():
        """Per-session cache for Results' UMAP/t-SNE coordinates. Bundled into the session zip on save and
        restored on load, so a 5-30 s embedding fit is not repeated every time a dataset is reopened.

        The filename carries ``session_io.current_session_key()``. Until 2026-07-10 every session shared
        ONE file (``results_embeddings_cache.npz``) which ``read_session`` overwrote on load, and a session
        carrying no cache left the previous session's file sitting there. This docstring already claimed
        "session-scoped"; the path did not. It is scoped now.

        Named by session rather than placed in the session SCRATCH dir (which the roadmap suggested): the
        scratch dir is deleted at process exit, and this cache exists precisely so the fit survives until
        the same session is next opened. Keying the filename keeps that property while making cross-session
        reuse impossible. Before any session is loaded the key is ``"nosession"``; with the full-array
        fingerprint landed earlier, sharing that bucket is harmless — a foreign entry can never match.
        """
        import session_io as _sio_cache
        return (root / cfg["paths"]["processed_dir"]
                / f"results_embeddings_cache_{_sio_cache.current_session_key()}.npz")

    import results_snapshot as _rs

    def _compute_results_snapshot():
        """Gather the Results snapshot inputs — open Explore + autobuild so `art` is populated, then
        read art / band means / groups from the bridge — and delegate the pure compute to
        results_snapshot.compute_snapshot (roadmap E4)."""
        _open_explore_window()
        try:
            _explore_source.autobuild(sync=True)   # need `art` populated
        except Exception:
            _logger.warning("explore autobuild to populate art before results snapshot", exc_info=True)
        art = _explore_source.get_art()
        band_ab = None
        try:
            band_ab = _explore_source.band_means()
        except Exception:
            band_ab = None
        groups = _explore_source.get_groups()
        return _rs.compute_snapshot(art, band_ab, groups)

    _results_snapshot_csv = _rs.snapshot_csv   # extracted -> results_snapshot (E4)

    # E13 stage D: construct the TargetingWindow controller HERE (not at the delegator ~line 5267)
    # because 3 of its 12 symtable-verified captures — _compute_results_snapshot / _results_embcache_path
    # / _results_snapshot_csv — are the Results-mode helpers defined just above. All other captures are
    # defined earlier in main(); registries + ops dicts are injected by reference and mutated in place.
    import targeting_window as _tw
    _targeting_window_obj = _tw.TargetingWindow(
        cfg=cfg, root=root, viewer=viewer, qtimer=QTimer, drop_widget=_DropWidget,
        explore_source=_explore_source, targeting_session_ops=_targeting_session_ops,
        targeting_setup_windows=_targeting_setup_windows, targeting_shared=_targeting_shared,
        compute_results_snapshot=_compute_results_snapshot,
        results_embcache_path=_results_embcache_path, results_snapshot_csv=_results_snapshot_csv,
    )

    # E13 stage B: the Results mode central widget is now the ResultsWindow controller class
    # (src/results_window.py). Its seven main()-captures are injected explicitly; _results_windows and
    # _results_state are shared BY REFERENCE with _populate_results_panel / _switch_to_results below,
    # and _apply_selection_to_scatter / _results_embcache_path are injected as callables (deep
    # main()-captures). `_open_results_window` stays a thin delegator so all call sites are unchanged.
    import results_window as _rw
    _results_window_obj = _rw.ResultsWindow(
        explore_source=_explore_source,
        targeting_bridge=_targeting_bridge,
        targeting_shared=_targeting_shared,
        results_windows=_results_windows,
        results_state=_results_state,
        apply_selection_to_scatter=_apply_selection_to_scatter,
        results_embcache_path=_results_embcache_path,
    )

    def _open_results_window(rebuild=False):
        """Thin delegator to the extracted ResultsWindow controller (roadmap E13)."""
        return _results_window_obj.open(rebuild=rebuild)

    def _populate_results_panel():
        """Build the clustering/heatmap panel into the (already-shown) Results
        holder. Deferred from _switch_to_results so the panel's widgets are
        created under a visible parent — no stray top-level flash."""
        holder = _results_state.get("holder")
        if holder is None or _results_state.get("built"):
            return
        # Build first, flag built only on success, and log any failure — so a builder
        # exception is VISIBLE (not silently swallowed by the deferred call) and a
        # later reopen of Results retries instead of staying permanently blank.
        try:
            _panel = _make_analysis_panel(_results_state["ctx"], parent=holder)
            holder.layout().addWidget(_panel)
            _results_state["built"] = True
        except Exception as _rpe:
            import traceback as _tb_rp
            _trace = _tb_rp.format_exc()
            _tb_rp.print_exc()
            _logger.error(f"[results] analysis panel build failed: {_rpe}")
            # Show the failure IN the panel (not just the console) so it's never a
            # silent blank; keep built=False so reopening Results retries.
            try:
                _errlbl = QLabel("Results panel failed to build:\n\n"
                                 f"{type(_rpe).__name__}: {_rpe}\n\n"
                                 "Full traceback:\n" + _trace)
                _errlbl.setWordWrap(True)
                _errlbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                _errlbl.setStyleSheet("color:#b00; padding:16px; font-size:11px;")
                holder.layout().addWidget(_errlbl)
            except Exception:
                _logger.debug("results panel build-failure error label display", exc_info=True)

    def _results_token():
        """Signature of everything the Results view is built from — the loaded art
        (data) and the current named groups (BF fills + group displays). When this is
        unchanged, the already-built Results window can be reused (fast); when it
        differs (new band / re-segmentation / re-gating) the panel is rebuilt."""
        art = _explore_source.get_art() or {}
        grp = _explore_source.get_groups() or {}
        return (art.get("built_from"),
                tuple(sorted((int(k), str(v)) for k, v in grp.items())))

    def _switch_to_results():
        # Results reads the Explore tab's `art`; make sure it's built first.
        # sync=True so a just-loaded band is fully processed before Results builds.
        _open_explore_window()
        _explore_source.autobuild(sync=True)
        # REUSE the existing Results window when nothing it depends on changed —
        # rebuilding the BF fills + all four analysis tabs (incl. PCA / the heatmap
        # image) on every switch was the entry delay. Only rebuild when the data or
        # gating actually changed (mirrors how Explore reuses its window).
        _tok = _results_token()
        _reuse = bool(_results_windows and _results_state.get("built")
                      and _results_state.get("token") == _tok)
        if _reuse:
            central = _results_windows[0]
        else:
            central = _open_results_window(rebuild=True)
            _results_state["token"] = _tok
        _show_central_override(central)
        _set_active_mode_style("Results")
        _ro_rs = _targeting_shared.get("reapply_results_orient")
        if _reuse:
            # Panel already built — just reveal / reapply the orient on the existing BF.
            if _ro_rs:
                from qtpy.QtCore import QTimer as _QT_ror
                _QT_ror.singleShot(0, _ro_rs)
        else:
            # Build the heavy panel (deferred, under the now-visible parent to avoid a
            # stray top-level flash), THEN reveal the BF + the panel together — so the
            # two sides appear at once instead of the BF flashing in ahead of the
            # charts (or, because the clustering build pumps the event loop, the
            # charts flashing in ahead of the BF). The holder's paints are suppressed
            # during the build so that event-loop pumping can't paint half a panel.
            def _populate_then_reveal():
                holder = _results_state.get("holder")
                if holder is not None:
                    try:
                        holder.setUpdatesEnabled(False)
                    except Exception:
                        _logger.debug("holder repaint suppression during results build", exc_info=True)
                try:
                    _populate_results_panel()
                finally:
                    if holder is not None:
                        try:
                            holder.setUpdatesEnabled(True)
                        except Exception:
                            _logger.debug("re-enabling results holder repaint after populating panel", exc_info=True)
                    if _ro_rs:
                        _ro_rs()          # reveal the BF now the panel is ready
            QTimer.singleShot(0, _populate_then_reveal)

    def _safe_open_results():
        import traceback as _tb
        _logger.debug("[Results] action triggered — switching to panel…")
        try:
            _mode_router.switch("Results")
            _logger.debug("[Results] switch call returned.")
        except Exception as _exc:
            _logger.error(f"[Results] ERROR: {_exc}")
            _tb.print_exc()

    # Help is a full-window MODE (see _help_action / _switch_to_help defined up
    # top with the other modes). We hide napari's built-in Help dropdown — its
    # entries are napari/developer features, not help for this app — and put our
    # Help mode action where napari's Help menu was.
    _napari_help_action = None
    for _act in _menubar.actions():
        if _act.menu() and _act.text().replace("&", "").strip().lower() == "help":
            _napari_help_action = _act
            break
    _help_action.triggered.connect(lambda: _mode_router.switch("Help"))
    if _napari_help_action is not None:
        _menubar.insertAction(_napari_help_action, _help_action)
        _napari_help_action.setVisible(False)
    else:
        _menubar.addAction(_help_action)

    # Top-level "Targeting Setup" menubar action. Wrap in try/except so any
    # silent Qt exception surfaces to the console instead of clicking-into-the-
    # void with no feedback.
    def _safe_open_targeting_setup():
        import traceback as _tb
        _logger.debug("[Targeting Setup] action triggered — switching to panel…")
        try:
            _mode_router.switch("Targeting Setup")
            _logger.debug("[Targeting Setup] switch call returned.")
        except Exception as _exc:
            _logger.error(f"[Targeting Setup] ERROR: {_exc}")
            _tb.print_exc()

    def _safe_open_explore():
        import traceback as _tb
        _logger.debug("[Explore] action triggered — switching to panel…")
        try:
            _mode_router.switch("Explore")
            _logger.debug("[Explore] switch call returned.")
        except Exception as _exc:
            _logger.error(f"[Explore] ERROR: {_exc}")
            _tb.print_exc()

    # Actions were created up top (so the active-mode styler can reference them);
    # wire their triggers here now that the switch fns exist.
    _targeting_setup_action.triggered.connect(_safe_open_targeting_setup)
    _explore_action.triggered.connect(_safe_open_explore)
    _results_action.triggered.connect(_safe_open_results)  # Results mode (after Explore)

    # E14: centralized mode dispatch (src/app_shell.py). Each mode's enter is the verbatim _switch_to_*
    # closure above; the router just looks it up, calls it, and records the current mode (the seam E15's
    # canvas-click dispatcher keys off). ALL entry points below (menubar lambdas, the _safe_open_*
    # wrappers, startup, load-session) dispatch through switch(), so `current` is always accurate.
    # Registered with the CORE _switch_to_* — NEVER the _safe_open_* wrappers, which call router.switch
    # and would otherwise recurse.
    _mode_router = _ash.ModeRouter(swapper=_central_swapper, styler=_mode_styler)
    _mode_router.register("Help", _switch_to_help, kind="central")
    _mode_router.register("Targeting Setup", _switch_to_targeting_setup, kind="central")
    _mode_router.register("Explore", _switch_to_explore, kind="central")
    _mode_router.register("Results", _switch_to_results, kind="central")

    # Hide napari's built-in Layer List + Layer Controls docks at startup
    # so the segmentation panel takes the full left height. The user can
    # re-show either via the Window menu when needed. We find them by
    # windowTitle substring since the private attribute names vary across
    # napari versions.
    try:
        from qtpy.QtWidgets import QDockWidget
        _qt_window = viewer.window._qt_window
        for _dw in _qt_window.findChildren(QDockWidget):
            _title = (_dw.windowTitle() or "").lower()
            if "layer list" in _title or "layer controls" in _title:
                _dw.setVisible(False)
    except Exception:
        _logger.debug("hiding napari built-in layer list/controls docks", exc_info=True)

    # ========================================================================
    # LEGACY MENU CLEANUP — hide the napari built-in menus we don't use
    # ========================================================================
    # The menubar exposes File · Targeting Setup · Explore · Results · Help as the
    # user-facing entry points. napari's own built-in top-level menus (View, Layers,
    # Plugins, Window) are unused in this workflow and hidden to declutter; the
    # "Show Hidden Menus" toggle in the File menu brings them back for the session.
    # (The old Setup / Analysis custom modes — superseded by Targeting Setup /
    # Explore / Results — were removed outright, together with their legacy
    # `artifacts` data model; there is nothing custom left to hide here.)
    _LEGACY_HIDDEN_TITLES = {"view", "layers", "plugins", "window"}
    _hidden_menu_actions = []
    try:
        # napari built-ins — matched by (static) title.
        for _a in _menubar.actions():
            if _a.text().replace("&", "").strip().lower() in _LEGACY_HIDDEN_TITLES:
                _a.setVisible(False)
                _hidden_menu_actions.append(_a)
    except Exception as _exc:
        _logger.debug(f"[menu-cleanup] could not hide legacy menus: {_exc}")

    # Unhide escape hatch — a toggle at the bottom of the File menu. Session-only
    # (the tabs hide again on next launch). Added to _session_acts so the File
    # menu's prune-on-show (_prune_file_menu) keeps it visible.
    if _file_menu is not None and _hidden_menu_actions:
        def _toggle_hidden_menus():
            _make_visible = _ash.toggle_hidden_menus(_hidden_menu_actions, _unhide_act)
            _logger.debug(f"[menu-cleanup] legacy menus "
                  f"{'shown' if _make_visible else 'hidden'}.")
        _unhide_sep = _file_menu.addSeparator()
        _unhide_act = _file_menu.addAction("Show Hidden Menus",
                                           _toggle_hidden_menus)
        try:
            _session_acts.add(_unhide_sep)
            _session_acts.add(_unhide_act)
        except Exception:
            _logger.debug("registering show-hidden-menus action for session cleanup", exc_info=True)

    # Land on Targeting Setup at startup (instead of the default Setup view).
    try:
        _mode_router.switch("Targeting Setup")
    except Exception as _exc:
        _logger.warning(f"[startup] could not open Targeting Setup: {_exc}")

    # Headless GUI-capture seam: if a ready-callback was registered (gui_capture.py), hand it the live,
    # fully-wired app and return WITHOUT showing the window or entering napari.run(). The window is
    # flagged WA_DontShowOnScreen first so the capture tool can render it (and every panel) at full
    # fidelity with nothing ever appearing on screen. Normal runs skip this block entirely.
    if _CAPTURE_READY is not None:
        try:
            from qtpy.QtCore import Qt as _Qt_cap
            viewer.window._qt_window.setAttribute(_Qt_cap.WA_DontShowOnScreen, True)
        except Exception:
            _logger.debug("setting offscreen-render attribute for headless capture", exc_info=True)
        _CAPTURE_READY({
            "viewer": viewer,
            "mode_router": _mode_router,
            "central_swapper": _central_swapper,
            "mode_styler": _mode_styler,
            "targeting_session_ops": _targeting_session_ops,
            "targeting_shared": _targeting_shared,
            "explore_source": _explore_source,
            "open_targeting_setup_window": _open_targeting_setup_window,
            "open_explore_window": _open_explore_window,
            "open_results_window": _open_results_window,
            "make_analysis_panel": _make_analysis_panel,
        })
        return

    # Everything is built and Targeting Setup is showing — reveal the
    # fully-built window, then drop the splash. The window was created hidden
    # (show=False) so the user never saw the blank canvas during startup.
    _t_mark("ALL panels/docks/analysis tabs built; revealing window")
    try:
        # Open maximized (fills the screen) rather than at the 1800x1050 restore
        # size. showMaximized() both shows and maximizes the hidden window.
        viewer.window._qt_window.showMaximized()
    except Exception as _exc:
        _logger.debug(f"[startup] window show failed: {_exc}")
        try:
            viewer.show()
        except Exception:
            _logger.debug("fallback viewer show after showMaximized already failed", exc_info=True)
    # Re-assert the custom window icon AFTER the window is shown — napari can set
    # its own icon on show, which would otherwise win over the earlier assignment.
    try:
        import os as _os_ic2
        if _os_ic2.path.exists(_icon_path):
            from qtpy.QtGui import QIcon as _QIcon2
            viewer.window._qt_window.setWindowIcon(_QIcon2(_icon_path))
    except Exception:
        _logger.debug("re-asserting custom window icon after show", exc_info=True)
    if _splash is not None:
        try:
            _splash.close()
        except Exception:
            _logger.debug("closing startup splash screen", exc_info=True)

    _t_mark("window shown; entering napari event loop (STARTUP DONE)")
    # napari swapped sys.excepthook for its GUI notifier while building the
    # Viewer — re-chain crash-log capture on top so both keep working.
    try:
        _wrap_excepthook()
    except Exception:
        _logger.debug("re-chaining crash-log excepthook wrapper", exc_info=True)
    napari.run()
    # Clean exit: napari.run() returned normally (the user closed the window). Mark
    # it so a real crash — a "session start" with no matching "session end" — is
    # unambiguous in logs/crash.log, vs a normal close.
    try:
        _write_session_end()
    except Exception:
        _logger.debug("writing session-end marker to log", exc_info=True)


if __name__ == "__main__":
    main()
