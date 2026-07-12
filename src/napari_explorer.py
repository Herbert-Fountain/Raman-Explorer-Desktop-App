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


def _embedding_cache_path(ctx=None):
    # Results supplies its own cache path via ctx.cache_path() — which may return
    # None to disable on-disk caching for session-scoped targeted scans.
    return ctx.cache_path() if ctx is not None else None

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

def _prewarm_analysis_imports():
    try:
        import sklearn.decomposition  # noqa: F401
        import sklearn.cluster        # noqa: F401
        import sklearn.metrics        # noqa: F401
    except Exception:
        _logger.debug("sklearn analysis import pre-warm", exc_info=True)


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





    # ----- Embedding cache (UMAP/t-SNE coords saved to disk) -------------
    import threading as _emb_threading
    import embedding_cache as _ec
    _embed_cache_lock = _emb_threading.Lock()   # single writer for the shared npz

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




    def _build_clustering_widget(ctx=None):
        import clustering_panel as _panel   # extracted cluster (roadmap E13-B); thin delegator
        return _panel.build_clustering_widget(ctx, _cache_load_embedding=_cache_load_embedding, _cache_save_embedding=_cache_save_embedding, _cluster_palette=_cluster_palette, _embed_precompute=_embed_precompute, _embed_refresh=_embed_refresh, _embedding_fit=_embedding_fit, _embedding_params_str=_embedding_params_str, _label_css=_label_css, _results_tab_state=_results_tab_state, _tick_font=_tick_font, _color_for_cid=_color_for_cid, _silhouette_indicator_html=_silhouette_indicator_html, _apply_selection_to_scatter=_apply_selection_to_scatter)

    def _build_heatmap_widget(ctx=None):
        import heatmap_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_heatmap_widget(ctx, _explore_source=_explore_source, _label_css=_label_css)

    def _build_group_stats_widget(ctx=None):
        import group_stats_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_group_stats_widget(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, cfg=cfg, _label_css=_label_css, _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)

    def _build_ask_widget(ctx=None):
        import ask_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_ask_widget(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, _targeting_shared=_targeting_shared, cfg=cfg, _label_css=_label_css, _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)

    def _build_help_widget():
        import help_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_help_widget()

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
