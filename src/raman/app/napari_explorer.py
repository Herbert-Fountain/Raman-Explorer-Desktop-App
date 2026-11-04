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
    python src/raman/app/napari_explorer.py --config configs/config.yaml
    (or, equivalently: PYTHONPATH=src python -m raman.app.napari_explorer --config configs/config.yaml)
"""
from __future__ import annotations

import os as _os

# Run-as-script bootstrap: when executed directly (`python src/raman/app/napari_explorer.py`) rather than via
# `python -m raman.app.napari_explorer`, put src/ (the dir that contains the `raman` package) on sys.path so
# the `from raman...` imports below resolve. No-op when imported as a package module.
if __package__ in (None, ""):
    import sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # -> src/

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
#   set RAMAN_STARTUP_TIMING=1 && python src\raman\app\napari_explorer.py --config ...
# and the [timing] lines reappear in app_log.txt. See project memory / docs.
_TIMING_ON = bool(_os.environ.get("RAMAN_STARTUP_TIMING"))

# Bound HERE, not further down with the other local imports, because `_t_mark` below is called at
# MODULE level (immediately after the heavy imports) and would otherwise raise NameError on `_logger`
# — but only when RAMAN_STARTUP_TIMING is set, so no ordinary run and no test would ever reveal it.
# `app_logging` imports nothing but stdlib logging/os/sys, so hoisting it costs no startup time.
from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("app")


def _t_mark(msg):
    """Startup timing marker — prints '[timing] +<elapsed>s  <msg>' to stdout
    (captured to app_log.txt), but ONLY when RAMAN_STARTUP_TIMING is set.

    Doubles as the startup-splash progress driver: each milestone message advances the splash's
    determinate progress bar (see :data:`_SPLASH_STAGES`). That makes the bar reflect REAL completed
    startup work rather than a timed animation, and — because the milestones already exist — costs
    ``main()`` no extra lines."""
    _splash_step(msg)
    if not _TIMING_ON:
        return
    _logger.info(f"[timing] +{_time.perf_counter() - _T_START:6.2f}s  {msg}")


# --------------------------------------------------------------------------------------------------
# Startup splash — an app-styled loading window shown the instant the process starts (before the
# ~2s napari.Viewer() build). Light to match the app; its progress bar is DETERMINATE and advanced
# by the real startup milestones through _t_mark, so it is accurate stage-by-stage, not a fake timer.
# --------------------------------------------------------------------------------------------------
_SPLASH = None

#: milestone message -> (percent, status line). Keys are the exact _t_mark() messages emitted in
#: main() between showing and closing the splash.
_SPLASH_STAGES = {
    "early loading splash shown": (8, "Starting up"),
    "data loaded; napari imported; constructing Viewer": (22, "Loading napari"),
    "napari.Viewer() object constructed": (50, "Preparing the viewer"),
    "icon + splash refreshed": (60, "Building panels"),
    "ALL panels/docks/analysis tabs built; revealing window": (94, "Finishing up"),
    "window shown; entering napari event loop (STARTUP DONE)": (100, "Ready"),
}

_SPLASH_QSS = """
#ramanSplash { background: #ffffff; border: 1px solid #cbd2dc; }
#ramanSplash #splashTitle { color: #1f2937; font-size: 30px; font-weight: 700; }
#ramanSplash #splashStatus { color: #6b7280; font-size: 13px; }
#ramanSplash QProgressBar { background: #eef1f4; border: 1px solid #d9dee5; border-radius: 5px; }
#ramanSplash QProgressBar::chunk { background: #2f6fdb; border-radius: 4px; }
"""


def _build_splash(app, icon_path):
    """Create + show the app-styled startup splash (icon, large title, status line, determinate
    progress bar) and store it in the module-level ``_SPLASH`` so :func:`_t_mark` can advance it.
    Best-effort: returns the widget, or ``None`` if it could not be built (never blocks startup)."""
    global _SPLASH
    try:
        from qtpy.QtCore import Qt, QSize
        from qtpy.QtGui import QIcon
        from qtpy.QtWidgets import QWidget, QVBoxLayout, QLabel, QProgressBar
        w = QWidget(); w.setObjectName("ramanSplash")
        w.setWindowFlags(Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        w.setStyleSheet(_SPLASH_QSS)
        lay = QVBoxLayout(w); lay.setContentsMargins(44, 30, 44, 26); lay.setSpacing(12)
        try:
            # The .ico bundles resolutions up to 256×256. Use QIcon.pixmap (picks the best-matching
            # frame) rendered at the DEVICE pixel ratio, so the icon is crisp on high-DPI displays
            # rather than an upscaled small frame (which read as low-res). QPixmap(path) alone would
            # grab a default (small) frame and upscaling it is what looked pixelated.
            _side = 64
            try:
                _dpr = max(1.0, float(app.devicePixelRatio()))
            except Exception:
                _dpr = 1.0
            _pm = QIcon(icon_path).pixmap(QSize(round(_side * _dpr), round(_side * _dpr)))
            if not _pm.isNull():
                _pm.setDevicePixelRatio(_dpr)
                _ic = QLabel(); _ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _ic.setPixmap(_pm)
                lay.addWidget(_ic)
        except Exception:
            _logger.debug("splash icon load failed", exc_info=True)
        _title = QLabel("Raman Cell Explorer"); _title.setObjectName("splashTitle")
        _title.setAlignment(Qt.AlignmentFlag.AlignCenter); lay.addWidget(_title)
        _status = QLabel("Starting up"); _status.setObjectName("splashStatus")
        _status.setAlignment(Qt.AlignmentFlag.AlignCenter); lay.addWidget(_status)
        _bar = QProgressBar(); _bar.setRange(0, 100); _bar.setValue(0)
        _bar.setTextVisible(False); _bar.setFixedHeight(8); lay.addWidget(_bar)
        w.setFixedSize(480, 280)
        try:
            _scr = app.primaryScreen().availableGeometry()
            w.move(_scr.center().x() - w.width() // 2, _scr.center().y() - w.height() // 2)
        except Exception:
            _logger.debug("centering splash failed", exc_info=True)
        w._splash_status = _status      # stashed so _splash_step can update them
        w._splash_bar = _bar
        w.show(); app.processEvents()
        _SPLASH = w
        return w
    except Exception:
        _logger.debug("startup splash unavailable", exc_info=True)
        _SPLASH = None
        return None


def _splash_step(msg):
    """Advance the splash to the milestone named by ``msg``. No-op when there is no splash (unit
    tests, the headless capture harness) or the message is not a known milestone."""
    s = _SPLASH
    if s is None:
        return
    stage = _SPLASH_STAGES.get(msg)
    if stage is None:
        return
    try:
        pct, text = stage
        s._splash_bar.setValue(int(pct))
        s._splash_status.setText(text)
        from qtpy.QtWidgets import QApplication
        QApplication.processEvents()
    except Exception:
        _logger.debug("splash progress step failed", exc_info=True)


def _close_splash():
    """Fill the bar to 100%, paint once, then fully dismiss + destroy the splash."""
    global _SPLASH
    s, _SPLASH = _SPLASH, None
    if s is None:
        return
    try:
        s._splash_bar.setValue(100)
        s._splash_status.setText("Ready")
        from qtpy.QtWidgets import QApplication
        QApplication.processEvents()
        s.close(); s.deleteLater()
    except Exception:
        _logger.debug("closing startup splash failed", exc_info=True)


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
from raman.core import app_config

from raman.imaging.register_landmarks import resolve_paths

_t_mark("top-level imports complete (numpy + local modules + heavy deps)")


# --- Crash capture -----------------------------------------------------------
# Native crashes (segfault / abort / "wrapped C/C++ object deleted" fatal) that a
# Python `except` can never catch, plus unhandled Python exceptions, are logged to
# <repo>/logs/crash.log so a trace survives a double-click launch with no console.
# Implementation extracted to crash_logging.py (behaviour unchanged).
from raman.core.crash_logging import (install_crash_logging as _install_crash_logging,
                           wrap_excepthook as _wrap_excepthook,
                           write_session_end as _write_session_end)
from raman.core.qt_worker import (harden_global_threadpool as _harden_global_threadpool,
                           await_live_tasks as _await_live_tasks)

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
      TEAL = significant increase (delta > 0), VERMILLION = significant decrease
      (delta < 0), BLUE = not significant either way — the colorblind-safe
      Okabe-Ito trio, see diff_display for why not tab10 green/red. `sig` is the
      significance mask from the selected correction. Optional ±threshold guide
      lines. `plot` is a pyqtgraph PlotWidget; `Qt` is qtpy.QtCore.Qt (passed so
      this stays scope-independent)."""
    import numpy as _np
    import pyqtgraph as _pg
    from raman.analysis.diff_display import (sig_point_classes as _spc,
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


def _draw_equiv_on(plot, wn, delta, ci_lo, ci_hi, margin, equiv_sig, Qt=None):
    """Draw the EQUIVALENCE (TOST) plot — inverted semantics vs _draw_diff_on. Shows the
    Δ = mean_B − mean_A curve, the bootstrap CI on Δ (faint band), and the ±equivalence-margin
    band (dashed); each tested wavenumber gets a dot colored EQUIVALENT (the CI sits entirely
    inside the margin band) vs NOT ESTABLISHED. `margin` may be a per-wavenumber Cohen's-d bound
    with NaN gaps where the bound is undefined (pyqtgraph breaks the line there). `plot` is a
    pyqtgraph PlotWidget; `Qt` is qtpy.QtCore.Qt (passed so this stays scope-independent)."""
    import numpy as _np
    import pyqtgraph as _pg
    from raman.analysis.diff_display import (equiv_point_classes as _epc,
                              COLOR_EQUIV as _CE, COLOR_NOT_EQUIV as _CNE)
    plot.clear()
    _wn = _np.asarray(wn, dtype=float); _dv = _np.asarray(delta, dtype=float)
    _lo = _np.asarray(ci_lo, dtype=float); _hi = _np.asarray(ci_hi, dtype=float)
    _mg = _np.asarray(margin, dtype=float)
    _dash = Qt.PenStyle.DashLine if Qt is not None else None
    plot.addLine(y=0, pen=_pg.mkPen((150, 150, 150), style=_dash))
    # Bootstrap CI on Δ as a faint grey band — this is WHAT the test compares to the margin.
    try:
        _c_lo = _pg.PlotDataItem(_wn, _lo, pen=_pg.mkPen((120, 120, 120, 90), width=1))
        _c_hi = _pg.PlotDataItem(_wn, _hi, pen=_pg.mkPen((120, 120, 120, 90), width=1))
        plot.addItem(_c_lo); plot.addItem(_c_hi)
        plot.addItem(_pg.FillBetweenItem(_c_lo, _c_hi, brush=(120, 120, 120, 45)))
    except Exception:
        _logger.debug("equivalence CI band draw failed", exc_info=True)
    # ±equivalence-margin band (dashed orange; NaN gaps where the standardized bound is undefined).
    _dot = Qt.PenStyle.DotLine if Qt is not None else None
    plot.plot(_wn, _mg, pen=_pg.mkPen((180, 120, 30), style=_dot))
    plot.plot(_wn, -_mg, pen=_pg.mkPen((180, 120, 30), style=_dot))
    plot.plot(_wn, _dv, pen=_pg.mkPen((30, 30, 30), width=1))
    _cls = _epc(equiv_sig)
    if _cls["not_equiv"].any():
        plot.plot(_wn[_cls["not_equiv"]], _dv[_cls["not_equiv"]], pen=None, symbol="o",
                  symbolSize=4, symbolBrush=_CNE + (80,), symbolPen=None)
    if _cls["equiv"].any():
        plot.plot(_wn[_cls["equiv"]], _dv[_cls["equiv"]], pen=None, symbol="o",
                  symbolSize=6, symbolBrush=_CE, symbolPen=None)


def _reveal_oriented(central, show_override, *, hold=None, reapply=None):
    """Swap `central` into the central area with its BF view orientation already applied on the FIRST
    painted frame — no un-rotated 'catch-up' flash and no blank 'load' flash on a mode switch.

    pyqtgraph resets the QGraphicsView viewport transform when the panel is reparented + resized by
    the swap, so the rotation must be re-applied. Doing that one event-loop turn later (a `singleShot`)
    let the compositor show the intervening frame — un-rotated (no paint-hold) or blank (paint held
    until the deferred reveal). Instead this freezes the plot's paints, shows, flushes the switch
    resize SYNCHRONOUSLY (so pyqtgraph's reset happens now, with paints suppressed), then re-applies
    the orientation and releases paint — all before returning to the event loop, so only the final
    oriented frame is ever composited. Empirically (see the orient-timing probe) a synchronous reapply
    right after the swap lands the correct transform and it sticks.

    `hold` disables the plot's paints (published per window); `reapply` applies flips+rotation AND
    re-enables paint. Paint is only held when a `reapply` exists to release it, so the BF can't be
    left blank."""
    from qtpy.QtCore import QCoreApplication as _QCA
    if hold is not None and reapply is not None:
        try:
            hold()
        except Exception:
            _logger.debug("orient paint-hold before switch failed", exc_info=True)
    show_override(central)
    try:
        _QCA.sendPostedEvents(central, 0)   # deliver the reparent/resize now; paints stay suppressed
    except Exception:
        _logger.debug("flushing posted events before orient reveal failed", exc_info=True)
    if reapply is not None:
        try:
            reapply()                       # flips+rotation + release paint, synchronously
        except Exception:
            _logger.debug("synchronous orient reveal failed", exc_info=True)


def _warm_all_modes(progress=None, *, open_explore, explore_source, open_results,
                    results_state, results_token, populate_results, help_holder, build_help):
    """Eager-build Explore + Results + Help at the end of a session load so the FIRST click into each
    tab is instant (the operator asked to wait longer up front rather than pay a per-tab build delay).
    Runs on the MAIN thread — all Qt widget construction must — pumping the event loop between stages
    so the determinate load-progress bar advances. Each stage is guarded: a mode that fails to warm
    just rebuilds lazily on first click, never blocking the others. `progress(pct, msg)` is the
    optional load-dialog setter (None under scripting/tests). The main()-local factories are injected
    (this stays module-level so it does not grow the already-oversized main())."""
    from qtpy.QtWidgets import QApplication as _QA_warm

    def _tick(pct, msg):
        if progress is not None:
            try:
                progress(pct, msg)
            except Exception:
                _logger.debug("[warm] progress tick failed", exc_info=True)
        try:
            _QA_warm.processEvents()
        except Exception:
            _logger.debug("[warm] processEvents failed", exc_info=True)

    # 1) Explore panel + the per-cell `art` — the biggest main-thread build; Results reads it.
    try:
        _tick(58, "Building cell data")
        open_explore()
        explore_source.autobuild(sync=True)
    except Exception:
        _logger.warning("[warm] Explore/art build failed", exc_info=True)
    # 2) Results: the BF overview + all four analysis tabs. SEED the reuse token so the first switch
    #    to Results takes the fast reuse path instead of rebuilding everything.
    try:
        _tick(78, "Building Results")
        open_results(rebuild=True)
        results_state["token"] = results_token()
        populate_results()                 # sets results_state["built"]=True on success
    except Exception:
        _logger.warning("[warm] Results build failed", exc_info=True)
    # 3) Help (trivial to build; cache it so the first Help click is instant too).
    try:
        _tick(94, "Building Help")
        if help_holder["widget"] is None:
            help_holder["widget"] = build_help()
    except Exception:
        _logger.warning("[warm] Help build failed", exc_info=True)
    _tick(100, "Ready")


def _prewarm_analysis_imports():
    try:
        import sklearn.decomposition  # noqa: F401
        import sklearn.cluster        # noqa: F401
        import sklearn.metrics        # noqa: F401
    except Exception:
        _logger.debug("sklearn analysis import pre-warm", exc_info=True)


def _safe_switch_mode(mode_router, mode_name):
    """Switch the central full-window mode via the router, surfacing any Qt exception to the log
    instead of a silent click-into-the-void. Wired to the menubar mode actions."""
    import traceback as _tb
    _logger.debug("[%s] action triggered — switching to panel…", mode_name)
    try:
        mode_router.switch(mode_name)
        _logger.debug("[%s] switch call returned.", mode_name)
    except Exception as _exc:
        _logger.error("[%s] ERROR: %s", mode_name, _exc)
        _tb.print_exc()


def _square_menu_corners(file_menu):
    """Ask Windows 11's DWM compositor not to round this popup menu's corners — a stylesheet can't
    override the OS compositor. Best-effort + Windows-only; harmless elsewhere."""
    try:
        import ctypes
        from ctypes import wintypes
        _hwnd = int(file_menu.winId())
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


def _full_repaint(viewer):
    """Force a full SYNCHRONOUS re-render over any stale backing store (after the monitor slept, the
    session locked, the window moved monitors, or a minimize/alt-tab return — which can leave
    doubled/ghosted panels). Toggling updates-enabled marks the whole tree dirty so it truly
    re-renders, then repaints the window, central widget, every scroll/graphics viewport, and the
    vispy canvas (pyqtgraph is useOpenGL=False, so each viewport keeps its own raster backing)."""
    from qtpy.QtWidgets import QAbstractScrollArea as _RScroll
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


def _install_repaint_handlers(viewer):
    """Install the wake/expose repaint handlers that clear stale backing-store pixels — Windows can leave
    ghosted / doubled panels behind after the monitor sleeps/wakes, minimize→restore, alt-tab activate,
    session lock/unlock, or a DPI change — plus an F5 manual escape hatch. Returns a KEEPALIVE list of the
    created Qt objects (two timers, two event filters, the shortcut): installEventFilter and unparented
    QTimer/QObject do NOT keep a Python reference alive, so if the caller drops this list the handlers are
    silently garbage-collected and stop firing. Extracted from main() (main()-decomp); the block previously
    survived only on main()'s stack frame persisting for the app's lifetime."""
    _keepalive = []
    try:
        from qtpy.QtCore import (QObject as _RObject, QEvent as _REvent,
                                 QTimer as _RTimer)
        from qtpy.QtWidgets import QApplication as _RApp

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

        _repaint_timer.timeout.connect(lambda: _full_repaint(viewer))
        _repaint_timer2.timeout.connect(lambda: _full_repaint(viewer))
        _keepalive += [_repaint_timer, _repaint_timer2]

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
        _keepalive.append(_repaint_on_wake)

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
        _keepalive.append(_repaint_on_expose)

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
            _refresh_shortcut.activated.connect(lambda: _full_repaint(viewer))
            _keepalive.append(_refresh_shortcut)
        except Exception:
            _logger.debug("f5 full-repaint shortcut not installed", exc_info=True)
    except Exception as _exc:
        _logger.debug(f"[repaint] wake filter install failed: {_exc}")
    return _keepalive


def _bw_save_icon():
    """A crisp BLACK-AND-WHITE 'save' (floppy-disk) QIcon, hand-drawn rather than pulled from the OS
    theme so it is monochrome regardless of platform styling. Drawn at 48 px; the button scales it to
    its icon size."""
    from qtpy.QtCore import Qt, QRectF, QPointF
    from qtpy.QtGui import QPixmap, QPainter, QPen, QColor, QPolygonF, QBrush, QIcon
    _n = 48
    pm = QPixmap(_n, _n)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _blk = QColor(25, 25, 25)
    pen = QPen(_blk); pen.setWidthF(3.0); pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
    L, T, R, B = _n * 0.16, _n * 0.16, _n * 0.84, _n * 0.84
    w, h = R - L, B - T
    cut = w * 0.26
    # Floppy body, with the classic cut top-right corner.
    p.drawPolygon(QPolygonF([QPointF(L, T), QPointF(R - cut, T), QPointF(R, T + cut),
                             QPointF(R, B), QPointF(L, B)]))
    # Metal shutter (upper strip).
    p.drawRect(QRectF(L + w * 0.16, T, w * 0.42, h * 0.28))
    # Label block (lower) — filled so the icon reads clearly as a floppy.
    p.setBrush(QBrush(_blk))
    p.drawRect(QRectF(L + w * 0.18, B - h * 0.42, w * 0.64, h * 0.30))
    p.end()
    return QIcon(pm)


#: What the floppy says it does, on any tab but Zoom Figure and on that one (design section 5, item 10).
_SAVE_BUTTON_TIP = "Save session (Ctrl+S)"
_SAVE_BUTTON_TIP_ON_THE_FIGURE = "Save The Zoom Figure (Ctrl+S)"


def _install_save_button(menubar, qt_window, on_save, on_save_as=None):
    """Put the session Save button at the menubar's top-left corner, to the LEFT of the File menu, and
    bind the session shortcuts. Returns ``(save_button, None)``.

    **One button, one more verb, no more icons.** A Save-As and an Open button were added here on
    2026-07-28 when the File-menu rewrite left session ``.zip`` saving and opening with no route at
    all; the operator removed both icons the same day. Save As is kept, on a shortcut, because the
    toolbar floppy hard-codes ``save_as=False`` (so without it a named session can only ever be
    overwritten — no fork-before-I-edit on a lab data record). The OPEN shortcut, Ctrl+Shift+O, was
    removed on 2026-10-19 (Herb's decision): File ▸ Open Experiment opens a session bundle
    too, so it is the one way in.

    Ctrl+Shift+S saves under a new name. Ctrl+O is deliberately NOT used: it is napari's own "Open
    File(s)", hidden but not deleted, and two actions claiming one sequence resolve to an ambiguous
    shortcut that fires NEITHER.

    A shortcut with no visible affordance is not discoverable, and that is a real cost recorded here
    rather than hidden — it is the operator's call, and the verbs are one line from being visible
    again if they want them somewhere else.
    """
    from qtpy.QtCore import Qt, QSize
    from qtpy.QtGui import QKeySequence
    from qtpy.QtWidgets import QToolButton, QShortcut

    # Back to ONE bare button, no wrapper: QMenuBar takes one corner widget, and with a single button
    # there is nothing for a container to add — and nothing for it to collapse to zero width, which an
    # older note here suspected of hiding the icon.
    btn = QToolButton(menubar)
    btn.setIcon(_bw_save_icon())
    btn.setIconSize(QSize(24, 24))
    btn.setToolTip(_SAVE_BUTTON_TIP)
    btn.setAutoRaise(True)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    btn.setStyleSheet("QToolButton { padding: 2px; margin-left: 12px; margin-right: 6px; }")
    btn.clicked.connect(lambda: on_save())
    menubar.setCornerWidget(btn, Qt.Corner.TopLeftCorner)
    # Keep refs so nothing is garbage-collected out from under the menubar. The two button attributes
    # stay, as None: callers and tests read them to assert the icons are ABSENT.
    menubar._save_button = btn
    menubar._save_as_button = None
    menubar._open_session_button = None
    menubar._session_corner_widget = None
    _sc = QShortcut(QKeySequence.StandardKey.Save, qt_window)
    _sc.activated.connect(lambda: on_save())
    menubar._save_shortcut = _sc
    menubar._save_as_shortcut = None
    if on_save_as is not None:
        _sc_as = QShortcut(QKeySequence("Ctrl+Shift+S"), qt_window)
        _sc_as.activated.connect(lambda: on_save_as())
        menubar._save_as_shortcut = _sc_as
    return btn, None


def _make_analysis_panel_controller(*, _explore_source, _targeting_bridge, _targeting_shared, cfg,
                                    _label_css, _emb, _cluster_palette, _tick_font,
                                    _apply_selection_to_scatter):
    """Assemble the Results/Analysis ``AnalysisPanel`` controller from ``main()``'s dependencies.

    Lifted out of ``main()`` (2026-07-19) so it stays under the CI function-length ceiling
    (``test_codebase_metrics.MAX_FN_LINES``) with headroom for a new analysis tab. The five per-tab
    builder closures move here BYTE-FOR-BYTE — each free var is re-supplied as a same-named
    keyword-only parameter, so only their enclosing scope changed. The module-level draw/colour
    helpers they call (``_draw_diff_on`` / ``_draw_equiv_on`` / ``_gs_sig_mask`` / ``_color_for_cid`` /
    ``_silhouette_indicator_html``) resolve as this module's globals, exactly as inside ``main()``.

    Constructing the ``AnalysisPanel`` merely stores these callables (no Qt built until ``.build()``),
    so it is safe to call this AFTER the bridge deps exist even though the old inline construction ran
    earlier — the closures capture the deps by reference and fire only when Results opens.
    """
    from raman.analysis import analysis_panel as _ap

    def _build_clustering_widget(ctx=None):
        from raman.analysis import clustering_panel as _panel   # extracted cluster (roadmap E13-B); thin delegator
        return _panel.build_clustering_widget(ctx, _cache_load_embedding=_emb.load_embedding, _cache_save_embedding=_emb.save_embedding, _cluster_palette=_cluster_palette, _embed_precompute=_emb.state, _embed_refresh=_emb.refresh, _embedding_fit=_emb.embedding_fit, _embedding_params_str=_emb.embedding_params_str, _label_css=_label_css, _results_tab_state=_results_tab_state, _tick_font=_tick_font, _color_for_cid=_color_for_cid, _silhouette_indicator_html=_silhouette_indicator_html, _apply_selection_to_scatter=_apply_selection_to_scatter)

    def _build_heatmap_widget(ctx=None):
        from raman.analysis import heatmap_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_heatmap_widget(ctx, _explore_source=_explore_source, _label_css=_label_css)

    def _build_group_stats_widget(ctx=None):
        from raman.analysis import group_stats_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_group_stats_widget(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, cfg=cfg, _label_css=_label_css, _draw_diff_on=_draw_diff_on, _gs_sig_mask=_gs_sig_mask)

    def _build_ask_widget(ctx=None):
        from raman.analysis import ask_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_ask_widget(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, _targeting_shared=_targeting_shared, cfg=cfg, _label_css=_label_css, _draw_diff_on=_draw_diff_on, _draw_equiv_on=_draw_equiv_on, _gs_sig_mask=_gs_sig_mask)

    def _build_field_reconstruction_widget(ctx=None):
        # Phase-2 Optimal Sensor Placement tab: wires the loaded MergedResult.sample_points (each
        # spectrum's true grid location) into provenance -> field_reconstruction -> the accuracy-vs-N
        # deliverable table. Thin delegator, mirroring the four siblings above.
        from raman.analysis import field_reconstruction_panel as _panel
        return _panel.build_field_reconstruction_widget(ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, cfg=cfg, _label_css=_label_css)

    def _build_band_assignments_widget(ctx=None):
        # Band Assignments viewer (ML-spec §6.5 Route-A, display only): mean±std spectrum + cited
        # literature band overlays + linked table. Thin delegator, mirroring the siblings above.
        from raman.analysis import band_assignments_panel as _panel
        return _panel.build_band_assignments_widget(ctx, _targeting_bridge=_targeting_bridge, cfg=cfg, _label_css=_label_css)

    def _build_shape_clusters_widget(ctx=None):
        # Shape Clusters tab: groups cells by the shape of their stored segmentation OUTLINE, so a
        # shape class can become a grouping variable to test FL/Raman against. Reads no Raman data.
        # Thin delegator, mirroring the siblings above.
        from raman.analysis import shape_clusters_panel as _panel
        return _panel.build_shape_clusters_widget(
            ctx, _targeting_bridge=_targeting_bridge, cfg=cfg, _label_css=_label_css,
            _cluster_palette=_cluster_palette, _color_for_cid=_color_for_cid,
            _apply_selection_to_scatter=_apply_selection_to_scatter, _tick_font=_tick_font)

    def _build_cell_spectra_figure_widget(ctx=None):
        # Cell Spectra Figure tab: one cell's bright field beside its measured spectra, stacked and
        # exported as a paper figure. Thin delegator, mirroring the siblings above.
        from raman.analysis import cell_spectra_panel as _panel
        return _panel.build_cell_spectra_figure_widget(
            ctx, _explore_source=_explore_source, _targeting_bridge=_targeting_bridge, cfg=cfg,
            _label_css=_label_css)

    # Remembers the last-open Results tab (top-level index) and Clustering sub-tab index across panel
    # rebuilds (every Explore->Results switch rebuilds the panel), so the user returns to where they
    # left off. Session-run scope only. Owned by this controller (nothing in main() reads it).
    _results_tab_state = {"top": 0, "clustering": 0}
    return _ap.AnalysisPanel(
        build_ask=_build_ask_widget, build_clustering=_build_clustering_widget,
        build_heatmap=_build_heatmap_widget, build_group_stats=_build_group_stats_widget,
        build_band_assignments=_build_band_assignments_widget,
        build_field_reconstruction=_build_field_reconstruction_widget,
        build_shape_clusters=_build_shape_clusters_widget,
        build_cell_spectra_figure=_build_cell_spectra_figure_widget,
        results_tab_state=_results_tab_state)


def _show_and_dispose(show_central_override, slot, widget):
    """Swap ``widget`` in as the central widget, then destroy the one this mode built last time.

    Only for modes that build a FRESH widget on every entry — Experiment and Machine Learning. The
    persistent modes (Targeting Setup, Explore) reuse one widget each and must never come through
    here: destroying theirs would take the whole session's state with it.

    MEASURED 2026-07-27: six visits to the Experiment tab left seven live ``_ExperimentPanel``
    instances parented to the window, one per visit and none freed, each holding a plate widget and a
    gate panel that caches per-well arrays. A hidden one accepted a field edit and fired ``on_dirty``,
    so they were not inert — a stale panel could write metadata nobody could see.

    ``CentralWidgetSwapper`` is deliberately not the place to fix this: it parks swapped-out widgets
    under a hidden holder ON PURPOSE, precisely because the persistent modes rely on theirs surviving.
    Only a mode that rebuilds knows it has something disposable.

    Order is load-bearing. The new widget is shown FIRST, so the outgoing one is no longer the central
    widget when it is destroyed. ``deleteLater`` rather than an immediate delete, and no reparenting:
    the widget is already hidden under the holder, and making it briefly parentless would turn it into
    an independent top-level — the ghosted-pixels bug the holder exists to avoid.
    """
    show_central_override(widget)
    previous = slot.get("widget")
    slot["widget"] = widget
    if previous is None or previous is widget:
        return
    try:
        previous.deleteLater()
    except RuntimeError:
        pass                    # already destroyed elsewhere; the swap still stands


#: Suffix for the half-built copy a Save As assembles before it publishes. Sits BESIDE the
#: destination, never inside it, so a folder called ``X.rexp`` is only ever created complete.
#: Defined in the store so the pure open rules (raman.app.open_target) can refuse such a folder.
from raman.session.experiment_store import PARTIAL_SUFFIX as _PARTIAL_SUFFIX  # noqa: E402

#: Bytes per read while copying a bundle. A well is ~1.6 GB, so this is ~200 chunks: often enough
#: that a Cancel is felt within a fraction of a second, large enough that the syscalls are noise.
_COPY_CHUNK_BYTES = 8 * 1024 * 1024


class _CopyCancelled(Exception):
    """The operator cancelled a Save As copy. Not an error — nothing was written."""


def _discard_tree(path):
    """Delete ``path`` and everything under it, never raising.

    Cleanup runs on failure paths, where raising would replace the real failure with a second one and
    lose the first. A leftover ``.part`` folder is untidy; a swallowed cause is unfixable.
    """
    import shutil as _shutil
    try:
        _shutil.rmtree(path, ignore_errors=True)
    except Exception:
        _logger.debug("could not discard the partial copy at %s", path, exc_info=True)


def _copy_one_file(src, dest, *, task=None, on_bytes=None):
    """Copy one file in chunks, checking for cancellation between them.

    Chunked rather than ``shutil.copy2`` for one reason: a well bundle is ~1.6 GB and ``copy2`` is a
    single uninterruptible call, so a Cancel offered during it would be a button that does nothing
    for minutes. Metadata is copied afterwards, as ``copy2`` would.
    """
    import shutil as _shutil
    with open(src, "rb") as fh_in, open(dest, "wb") as fh_out:
        while True:
            if task is not None and task.cancelled:
                raise _CopyCancelled()
            chunk = fh_in.read(_COPY_CHUNK_BYTES)
            if not chunk:
                break
            fh_out.write(chunk)
            if on_bytes is not None:
                on_bytes(len(chunk))
    _shutil.copystat(src, dest)


def _tree_contents(src):
    """``(relative_dirs, [(absolute_file, relative_file)], total_bytes)`` for everything under ``src``.

    Directories are listed separately so an EMPTY one still comes across: a fresh experiment's
    ``wells/`` and ``views/`` are empty, and a copy that dropped them would hand the reader a folder
    the store then has to re-create. ``total_bytes`` is what makes the progress bar a fraction rather
    than a spinner; a file whose size cannot be read counts as zero rather than aborting the copy.
    """
    import os as _os
    dirs, files, total = [], [], 0
    for root, _subdirs, names in _os.walk(src):
        rel_root = _os.path.relpath(root, src)
        if rel_root != ".":
            dirs.append(rel_root)
        for name in names:
            full = _os.path.join(root, name)
            files.append((full, _os.path.join(rel_root, name) if rel_root != "." else name))
            try:
                total += _os.path.getsize(full)
            except OSError:
                _logger.debug("could not size %s", full, exc_info=True)
    return dirs, files, total


def _publish_copied_tree(staged, dest):
    """Move a fully built ``staged`` copy into place at ``dest``. Returns ``dest``.

    ONE RENAME when ``dest`` does not exist, which is the ordinary case: the folder appears whole, so
    there is no instant at which it holds an index and only some of its wells.

    ``dest`` can exist while holding no ``experiment.json`` — the caller refuses one that does — and
    then the tree is merged in with THE INDEX WRITTEN LAST. That order is the point: the index is the
    file that makes a folder read as an experiment, so a merge that dies part-way leaves bundles and
    no index. Such a folder is not a complete-looking experiment, and it is still a legal Save As
    destination, so the operator can simply retry into it.
    """
    import os as _os
    import shutil as _shutil
    from raman.session import experiment_store as _store
    if not _os.path.exists(dest):
        _os.replace(staged, dest)
        return dest
    index_name = _os.path.basename(_store.index_path(dest))
    held = staged + ".index"                    # a SIBLING of the staging folder, so it is not merged
    staged_index = _os.path.join(staged, index_name)
    if _os.path.exists(staged_index):
        _os.replace(staged_index, held)
    try:
        _shutil.copytree(staged, dest, dirs_exist_ok=True)
        if _os.path.exists(held):
            _os.replace(held, _os.path.join(dest, index_name))
    finally:
        # A merge that raised leaves the index parked outside the staging folder, where the caller's
        # ``_discard_tree(staged)`` cannot reach it. Put it back inside so the discard takes it —
        # otherwise every failed Save As leaves an orphaned ``<dest>.part.index`` next to the folder.
        if _os.path.exists(held):
            _os.replace(held, staged_index)
    _discard_tree(staged)
    return dest


def _copy_experiment_tree(src, dest, *, task=None, on_progress=None):
    """Copy an experiment folder to ``dest``, ALL OR NOTHING. Returns ``dest``.

    The predecessor was one ``shutil.copytree(src, dest, dirs_exist_ok=True)``, writing straight into
    the destination. Reproduced 2026-07-28: an ``OSError`` part-way left ``dest`` holding a complete
    ``experiment.json`` next to ONE of three well bundles, the app still pointed at the source, and
    the retry was refused with "already contains an experiment. Open it instead" — advice that opens
    an index whose bundle refs name files that were never copied. That is precisely the outcome
    :func:`_make_experiment_controller`'s ``save_experiment_as`` says copying exists to prevent, and
    it is not exotic: a real plate is 24 × ~1.6 GB, so a full disk, a dropped network share or a
    force-quit during a multi-minute copy all land here.

    So the copy is built in a sibling ``<dest>.part`` folder and only then published
    (:func:`_publish_copied_tree`). ANY failure — including a cancel — discards the staging and leaves
    ``dest`` exactly as it was, which also leaves it a legal destination for the retry.

    No Qt, no shared state: this is the body handed to ``qt_worker.run_task``. ``task`` is the run
    handle (cancellation), ``on_progress`` takes a 0-1 fraction and is called ON THE WORKER THREAD —
    ``run_task`` marshals it to the main thread via ``task.report``.
    """
    import os as _os
    staged = str(dest).rstrip("\\/") + _PARTIAL_SUFFIX
    _discard_tree(staged)
    dirs, files, total = _tree_contents(src)
    copied = [0]

    def _advance(n):
        copied[0] += n
        if on_progress is not None and total:
            on_progress(min(1.0, copied[0] / float(total)))

    try:
        _os.makedirs(staged, exist_ok=True)
        for rel in dirs:
            _os.makedirs(_os.path.join(staged, rel), exist_ok=True)
        for full, rel in files:
            _copy_one_file(full, _os.path.join(staged, rel), task=task, on_bytes=_advance)
        if task is not None and task.cancelled:
            raise _CopyCancelled()
        _publish_copied_tree(staged, dest)
    except BaseException:
        _discard_tree(staged)
        raise
    return dest


def _copy_experiment_tree_off_thread(src, dest, *, parent=None):
    """Run :func:`_copy_experiment_tree` on a worker, with a modal progress dialog and a Cancel.
    ``True`` when the folder was copied, ``False`` when the operator cancelled; anything the copy
    raised is re-raised here, on the main thread, for the caller's own error reporting.

    A whole-folder copy used to run inline in the QAction handler. On the module's own figures — up to
    24 wells at ~1.6 GB — that is many minutes of a frozen, non-repainting window, which reads as a
    crash and invites the force-quit that produces a half-written destination. The project's rule is
    that background work goes through ``qt_worker.run_task``; this is that rule applied.

    WHY A NESTED EVENT LOOP rather than a callback. ``save_experiment_as`` must adopt the copy
    afterwards — load the index, rename, switch mode, refresh the title — all main-thread work, and
    its callers (the menu handler, the tests) read a status dict back. Splitting it across a callback
    would make the return value mean different things in synchronous and asynchronous mode, which is
    the sort of mode-dependent contract that hides bugs. An APPLICATION-MODAL dialog plus a nested
    loop keeps one synchronous contract while the event loop really does run, so the window repaints
    and the Cancel button is live.

    In synchronous mode (``RAMAN_SYNC_COMPUTE=1``, which the test conftest sets) ``run_task`` has
    already finished before it returns, so no dialog is ever built and no loop is ever entered.

    A cancel returns as soon as it is asked for. The worker notices ``task.cancelled`` within one
    chunk and discards its own staging; nothing in ``dest`` was ever touched, so there is nothing to
    wait for.
    """
    from raman.core.qt_worker import run_task
    outcome, ui = {}, {"dialog": None, "loop": None}

    def _settle(key, value):
        outcome.setdefault(key, value)
        if ui["loop"] is not None:
            ui["loop"].quit()

    def _progress(frac):
        if ui["dialog"] is not None:
            ui["dialog"].setValue(int(max(0.0, min(1.0, float(frac))) * 1000))

    # NO ``group=``, deliberately. A group auto-cancels the previous task in it AND SUPPRESSES ITS
    # CALLBACKS — so a second Save As would leave the first one's nested loop with nothing left to
    # quit it, hanging the window on a modal dialog. The dialog is what makes a second Save As
    # impossible anyway; the group would only add the failure mode.
    task = run_task(lambda handle: _copy_experiment_tree(src, dest, task=handle,
                                                         on_progress=handle.report),
                    on_done=lambda res: _settle("ok", res),
                    on_error=lambda exc: _settle("error", exc),
                    on_progress=_progress, name="experiment-save-as")
    if not outcome:                              # still in flight => asynchronous mode
        _wait_for_copy(task, outcome, ui, src, dest, parent)
    if "error" in outcome:
        raise outcome["error"]
    return "ok" in outcome


def _wait_for_copy(task, outcome, ui, src, dest, parent):
    """Show the modal progress dialog and spin a nested event loop until ``task`` settles.

    Split out of :func:`_copy_experiment_tree_off_thread` to keep both readable; it is never called
    on its own. The task's callbacks were installed by the caller and write into ``outcome``; this
    hands them the dialog and the loop through ``ui`` so they can drive and then quit them.

    ``outcome`` is re-checked immediately before ``exec()``: a modal ``QProgressDialog.setValue``
    pumps the event queue itself, which can deliver the task's terminal callback early — and
    ``QEventLoop.quit()`` before ``exec()`` is a no-op, so entering the loop after that would hang
    the application on a dialog with nothing left to close it.
    """
    import os as _os
    from qtpy.QtCore import QEventLoop, Qt
    from qtpy.QtWidgets import QProgressDialog
    from raman.app import dialogs
    # RESOLVED to a real widget, never trusted as one: every caller passes the TargetingWindow, which
    # is a plain controller (not a QWidget), and PySide6 refuses it — "QProgressDialog.__init__ called
    # with wrong argument types" raised inside the Save As handler, which then reported "Could not save
    # the experiment" over a destination folder that had been written in full (measured 2026-09-28).
    # dialogs.main_parent is the module that already answers this question for every popup in the app.
    dlg = QProgressDialog(f"Copying {_os.path.basename(str(src))} to "
                          f"{_os.path.basename(str(dest))}", "Cancel", 0, 1000,
                          dialogs.main_parent(parent))
    dlg.setWindowTitle("Saving the experiment")
    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    loop = QEventLoop()
    ui["dialog"], ui["loop"] = dlg, loop

    def _cancelled():
        task.cancel()             # the worker discards its own staging; dest was never touched
        outcome.setdefault("cancelled", True)
        loop.quit()

    dlg.canceled.connect(_cancelled)
    try:
        dlg.setValue(0)
        if not outcome:
            loop.exec() if hasattr(loop, "exec") else loop.exec_()
    finally:
        ui["loop"] = None
        dlg.close()


def _repair_view_records(folder):
    """Rebuild any comparison record left holding NaN by the per-channel fluorescence bug.

    Records regenerate on save, so the alternative is asking the operator to open and save all 24
    wells to fix a writer's mistake. Checking is 0.7 ms a record — 17 ms for a full plate — so it
    runs on every open and does nothing at all once a plate is healthy. Never fatal: a repair that
    fails must not stop an experiment from opening.
    """
    try:
        from raman.session.view_repair import repair_experiment_views
        result = repair_experiment_views(str(folder))
    except Exception:
        _logger.debug("view-record repair failed", exc_info=True)
        return
    if result.get("repaired"):
        _logger.info("repaired the comparison records for %s",
                     ", ".join(result["repaired"]))
    if result.get("unrepairable"):
        # Two causes, and the repair logs which per well: the bundle is missing (a record can
        # outlive it), or the bundle cannot redraw a thumbnail the record already has — in which
        # case the record is left EXACTLY as it was rather than rewritten without its picture.
        _logger.warning("could not repair the comparison record for %s — those wells are left as "
                        "they were; see the per-well reason above",
                        ", ".join(result["unrepairable"]))


def _default_slide_split(targeting_window, bf_path, wells):
    """Open the shared region dialog on ``bf_path`` and return ``{well_id: (x,y,w,h)}`` in parent
    pixels on accept, else ``None``. The Qt half of :func:`capture_split.plan_slide_regions`;
    injectable so that function stays testable without a dialog."""
    from qtpy.QtCore import Qt as _Qt
    from qtpy.QtWidgets import QApplication as _QApp
    from raman.app import dialogs
    from raman.app.capture_split_dialog import _CaptureSplitDialog, load_capture_preview
    # The busy cursor belongs ONLY around the preview read. setOverrideCursor is
    # application-wide, so holding it across dlg.exec() below would leave an hourglass over the
    # whole drawing session — on a drag-to-draw UI, suppressing every resize-handle cursor.
    _QApp.setOverrideCursor(_Qt.CursorShape.WaitCursor)
    try:
        image, scale, parent_shape = load_capture_preview(bf_path)
    finally:
        _QApp.restoreOverrideCursor()
    # dialogs.main_parent, NOT targeting_window._root: `_root` is the project-root Path the
    # window was constructed with, and QDialog(Path) raises TypeError. That made this dialog
    # impossible to open in the real app — the operator's click simply did nothing, because the
    # only exception the caller caught was ValueError. main_parent resolves the napari main
    # window, so the dialog is also centred on the app instead of floating unparented.
    dlg = _CaptureSplitDialog(image=image, scale=scale, wells=wells,
                              parent=dialogs.main_parent(targeting_window),
                              title="Draw one box per coverslip",
                              parent_shape=parent_shape)
    dlg.resize(1000, 760)
    return dlg.assignments() if dlg.exec() else None


def _default_experiment_location(targeting_window):
    """Where session bundles are saved — experiments belong beside them, which is where the operator
    already looks for their data. Empty if the targeting window cannot say yet."""
    getter = getattr(targeting_window, "_sessions_dir", None)
    if not callable(getter):
        return ""
    try:
        return str(getter() or "")
    except Exception:
        _logger.debug("could not resolve the sessions directory", exc_info=True)
        return ""


def _open_session_bundle(targeting_window, path, prepare=None):
    """Open the session BUNDLE at ``path`` through the Targeting window's own interactive load (2026-10-10).

    The body of the controller's ``open_session_file``; at module scope to keep that controller under the CI
    function-length ceiling. The interactive load is the point: it reads and decodes on a worker thread
    behind the progress dialog, so Herb's 1.03 GB ``Well A1 Bright Field 40x 10_2_26.zip`` does not freeze
    the window — the headless ``_load_session_path`` would. It publishes ``session_opened`` when the
    bundle lands, so ``_on_session_opened`` is what tells the operator what was opened.

    Unsaved work on screen is asked about FIRST (:func:`raman.app.well_swap.keep_unsaved_work_before`), and
    before ``prepare`` runs: a load replaces everything on screen, and this route is on the File menu now,
    where it is easy to reach by accident. Cancelled, nothing is loaded and nothing is shown.

    ``prepare`` SWITCHES to Targeting Setup rather than only building that panel: the File menu is reachable from the Experiment plate, and building alone left the operator
    looking at the plate while a 1.1 GB session loaded into a page they could not see — the line saying
    what the file is included, since it is written in that page's status box.
    """
    from raman.app.well_swap import keep_unsaved_work_before
    if not keep_unsaved_work_before(targeting_window, path):
        return None
    if callable(prepare):
        prepare()
    load = getattr(targeting_window, "_load_session", None)
    if not callable(load):
        raise AttributeError("the Targeting window cannot open a session bundle")
    return load(str(path))


def _segmentation_in_flight(targeting_window):
    """True while a segmentation worker is in flight on the targeting window."""
    check = getattr(targeting_window, "_segmentation_in_flight", None)
    try:
        return bool(check()) if callable(check) else False
    except Exception:
        return False


class _NotConnected(Exception):
    """The drive or share a picked path lives on is not connected (the message names it)."""


def _classify_reaching(path):
    """``open_target.classify(path)``, run OFF the GUI thread when the path is on a network root: one
    ``os.path.exists`` on an unreachable share took 21 s here (measured 2026-10-19), and the window would
    freeze with no word for that long. A root that is not connected raises :class:`_NotConnected`."""
    import os as _os
    from raman.app import open_target as _ot

    def _work():
        # EVERY path, not only network ones: Herb's E: is a USB disk, which Windows reports as a fixed drive,
        # and unplugged it must read "not connected" rather than "gone" (final review, 2026-10-20). Only the
        # hop off the GUI thread is kept for network roots, where the stat itself can stall.
        if _ot.reachability(path) == "not-connected":
            return ("not-connected", _ot.root_of(path))
        return ("ok", _ot.classify(path))

    if not _ot.is_network(path):
        outcome = {"r": _work()}
    else:
        from qtpy.QtCore import QEventLoop, Qt
        from qtpy.QtWidgets import QApplication
        from raman.core import qt_worker
        outcome, loop = {}, QEventLoop()

        def _settle(key, value):
            outcome[key] = value
            loop.quit()
        # No group=: a group would suppress the callbacks that end the loop (see the Save As copy).
        qt_worker.run_task(_work, on_done=lambda r: _settle("r", r), on_error=lambda e: _settle("e", e),
                           name="open-reachability")
        if not outcome:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                loop.exec()
            finally:
                QApplication.restoreOverrideCursor()
    if "e" in outcome:
        raise outcome["e"]
    kind, value = outcome["r"]
    if kind == "not-connected":
        raise _NotConnected(f"{value} is not connected, so {_os.path.basename(str(path).rstrip(chr(92) + '/'))} "
                            f"could not be opened. Connect it and try again.")
    return value


def _say_missing_files(controller, owner):
    """One sentence, once, when an experiment opened with files that are not on this PC (2026-10-19). Plate
    colours are left as they were; opening such a well or slide is refused by name."""
    from raman.app import dialogs
    from raman.app.work_in_an_experiment import say
    from raman.session import experiment_store as _store
    getter = getattr(controller, "get_experiment", None)
    exp = getter() if callable(getter) else None
    missing = _store.missing_files(exp) if exp is not None and getattr(exp, "folder", None) else []
    if not missing:
        return
    n = len(missing)
    text = (f"{n} file{'s' if n != 1 else ''} of this experiment {'are' if n != 1 else 'is'} not on this PC: "
            f"{', '.join(missing[:5])}{' and more' if n > 5 else ''}. Those wells and slides will not open "
            f"until the files are copied back into the experiment folder.")
    window = getattr(controller, "targeting_window", None)
    if window is not None:
        say(window, text)
    dialogs.warn(owner, text)


def _open_resolved(path, *, controller, owner=None, router=None) -> bool:
    """Open what File ▸ Open Experiment or File ▸ Open Recent was pointed at — the ONE open route
    (2026-10-19). True when something was opened (or the experiment already open was shown).

    In this order: (1) say what the path is, off the GUI thread for a network path; (2) the experiment
    already open just shows its plate — nothing is replaced, so nothing is asked and edits stay; (3) refuse
    while a segmentation is running; (4) wait for a save that is still being written, BEFORE asking about
    unsaved work (asked first, the dirty flag reports work being written at that moment as unsaved); (5) for
    another experiment, ask about unsaved work, then release the open well and leave Targeting Setup empty and
    clean (an experiment open loads nothing, so without this Discard would discard nothing) — a session is
    not asked here because its own loader asks; (6) open it, with the plate shown; (7) record an experiment
    for Open Recent, remember the folder for the picker, and say once what is missing.

    Module scope only to keep the controller under the CI function-length ceiling."""
    from raman.app import dialogs
    from raman.app import open_target as _ot
    from raman.app import recent_experiments as _rx
    from raman.app import well_swap as _ws
    window = getattr(controller, "targeting_window", None)
    state = getattr(window, "_state", None)
    try:
        kind, target = _classify_reaching(path)
    except _NotConnected as exc:
        dialogs.warn(owner, str(exc))
        return False
    except (FileNotFoundError, ValueError) as exc:
        dialogs.error(owner, str(exc))
        return False
    name = _os.path.basename(str(target).rstrip("\\/"))
    if kind == _ot.EXPERIMENT:
        open_now = getattr(controller, "experiment_folder", lambda: None)()
        if open_now and _rx.key(open_now) == _rx.key(target):
            switch = getattr(router, "switch", None) or getattr(controller, "switch", None)
            if callable(switch):
                switch("Experiment") if router is not None else switch()
            _rx.record(target)
            return True
    if window is not None and _segmentation_in_flight(window):
        dialogs.warn(owner, "A segmentation is still running; wait for it to finish, or cancel it, first.")
        return False
    if state is not None and state.get("_saving") and not _ws.wait_for_save(
            window, _ws.SAVE_BEFORE_SWAP_TIMEOUT_S):
        dialogs.warn(owner, f"A save is still being written, so {name} was not opened. Try again in a moment.")
        return False
    if kind == _ot.EXPERIMENT and state is not None:
        if not _ws.keep_unsaved_work_before(window, target):
            return False
        release = getattr(controller, "release_well", None)
        if callable(release):
            release()
        _ws.clear_workspace(window)
    try:
        if kind == _ot.SESSION:
            opener = getattr(controller, "open_session", None)
            if not callable(opener):
                raise AttributeError("this build cannot open a session from the File menu")
            opener(target)
        else:
            controller.open_experiment(target)
    except FileNotFoundError:
        dialogs.error(owner, f"{name} is not an experiment folder.")
        return False
    except Exception as exc:
        _logger.exception("could not open what the File menu was pointed at")
        dialogs.error(owner, f"Could not open {name}: {exc}")
        return False
    _rx.set_last_folder(_os.path.dirname(str(target).rstrip("\\/")))
    if kind == _ot.EXPERIMENT:
        _rx.record(target)
        _say_missing_files(controller, owner)
    return True


def _start_new_experiment(*, controller, owner=None, router=None) -> bool:
    """New Experiment: settle the work that is open, name the new experiment, then close the old one and show
    the new one's empty plate. True only when the new experiment is open.

    HERB, 2026-10-20: "When a user starts a new experiment … the currently open one should be saved and
    closed." Since 2026-07-28 Save As had absorbed this entry, which works only while nothing is open: with an
    experiment open, Save As COPIES it, and there was no way to start afresh short of restarting the app. His
    answers, gathered the same day (spec ``docs/superpowers/specs/2026-10-20-new-experiment-design.md``):
    saved work closes without a question; work never named is offered a name; modified work is asked about;
    a save is waited for as long as it takes ("wait until it's done"); the new experiment is named right away
    and starts as a blank plate.

    In this order — and NOTHING is closed until the new folder exists, so a Cancel anywhere leaves the app
    exactly as it was (Open, by contrast, clears before it opens):

    1. refuse while a job could still deliver a result into the workspace (:mod:`raman.app.work_on_screen`);
    2. wait, with a Cancel, for a save still being written;
    3. settle the work on screen (:func:`_settle_the_work_on_screen`) — a Discard answer is only carried out
       at step 5;
    4. ask for the new experiment's name and folder; a folder that holds an experiment is refused here;
    5. if nothing changed meanwhile (a job, a save, a savable edit landing while the name was asked), create
       the folder, record the experiment being closed in Open Recent, and close it
       (:func:`_close_for_new`);
    6. open the new one on its plate, record it on top of Open Recent and remember its folder.

    ``router`` is accepted for symmetry with :func:`_open_resolved`; the controller lands on the plate through
    its own router. Module scope only to keep the controller under the CI function-length ceiling."""
    from raman.app import dialogs
    from raman.app import recent_experiments as _rx
    from raman.app import well_swap as _ws
    from raman.app import work_on_screen as _wos
    from raman.session import experiment_store as _store
    window = getattr(controller, "targeting_window", None)
    state = getattr(window, "_state", None)
    st = state if state is not None else {}
    explore = getattr(controller, "explore_window", None)
    job = _wos.background_job(window, explore)
    if job:
        dialogs.warn(owner, _wos.refusal(job))
        return False
    if st.get("_saving") and not _ws.wait_until_saved(
            window, "Finishing the save before starting the new experiment…", owner=owner):
        return False                                    # the operator pressed Cancel: nothing to say
    if not _settle_the_work_on_screen(window, controller, owner):
        return False
    revision = getattr(state, "savable_revision", None)
    before = revision() if callable(revision) else None
    picked = _ask_new_experiment_folder(controller, owner)
    if not picked:
        return False
    folder, name = picked
    if (_wos.background_job(window, explore) or st.get("_saving")
            or (revision() if callable(revision) else None) != before):
        dialogs.warn(owner, "Something changed in the work on screen while the new experiment was being named, "
                            "so nothing was closed. Choose New Experiment again.")
        return False
    try:
        from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT
        _store.create_experiment(folder, name=name, layout=NEW_EXPERIMENT_LAYOUT)   # Herb, 2026-10-22
    except FileExistsError:
        dialogs.error(owner, _already_an_experiment(folder))
        return False
    except OSError as exc:
        _logger.exception("could not create the new experiment folder")
        dialogs.error(owner, f"Could not create {name}: {exc}")
        return False
    old = getattr(controller, "experiment_folder", lambda: None)()
    if old:
        _rx.record(old)            # nothing else records it: the quit hook will see only the new one
    _close_for_new(window, controller)
    try:
        controller.open_experiment(folder)
    except Exception as exc:
        _logger.exception("the new experiment was created but could not be opened")
        dialogs.error(owner, f"{name} was created but could not be opened: {exc}")
        _rx.record(folder)
        return False
    _rx.record(folder)
    _rx.set_last_folder(_os.path.dirname(_os.path.abspath(folder)))
    return True


def _already_an_experiment(folder) -> str:
    """Save As's words for a folder that already holds an experiment, so the two routes say it alike."""
    return f"{folder} already contains an experiment. Open it instead, or choose a different name."


def _start_dir_of(controller) -> str:
    """Where the folder questions start: beside the saved experiments, or Qt's default if it cannot say."""
    getter = getattr(controller, "default_location", None)
    try:
        return str(getter() or "") if callable(getter) else ""
    except Exception:
        return ""


def _settle_the_work_on_screen(window, controller, owner) -> bool:
    """Step 3 of :func:`_start_new_experiment`: True to go on, False to stop (spec §3.2 step 3).

    Saved → go on. Modified (an experiment open, an image with unsaved changes) → New Experiment's own
    unsaved-work question, whose save is waited for with no time limit. Never named (nothing open, and an image
    or typed plate parameters in no file) → offered a name through Save As's creation route; "Them" whenever
    typed parameters are part of it (Herb counted those, answering the design review). A Discard answer goes
    on: the close at step 5 is what discards."""
    from raman.app import dialogs
    from raman.app import well_swap as _ws
    from raman.app import work_on_screen as _wos
    if not _index_saved_or_given_up(controller, owner):
        return False
    work = _wos.classify(window, controller)
    if work.kind == _wos.SAVED:
        return True
    if work.kind == _wos.MODIFIED:
        what = work.well or work.image_name or "the work on screen"
        return bool(_ws.keep_unsaved_work_before_a_new_experiment(
            window, waiting_label=f"Saving {what} before starting the new experiment…", owner=owner))
    them = work.parameters
    answer = dialogs.save_discard_cancel(
        owner, _wos.never_named_question(work, _wos.NEW_EXPERIMENT),
        save_label="Save Them as an Experiment…" if them else "Save It as an Experiment…",
        discard_label="Discard Them" if them else "Discard It")
    if answer == "discard":
        return True
    if answer != "save":
        return False
    return _save_never_named(window, controller, owner, work)


def _index_saved_or_given_up(controller, owner) -> bool:
    """With an experiment open, write its index once more before anything closes; True to go on.

    Every Experiment-page edit rewrites the index at once, so normally there is nothing to write and the same
    bytes go back. But when that write FAILED (a drive that dropped for a moment: the panel says "Could not save
    to …" and the title NOT SAVED), the in-memory experiment is the only copy of the edit, and closing it would
    lose the typed parameters without the operator ever choosing Discard (final review, 2026-10-20 — the spec's
    first anti-goal). So: retry; if it still fails, ask, with Cancel the default, whether to discard them."""
    from raman.app import dialogs
    folder = getattr(controller, "experiment_folder", lambda: None)()
    save = getattr(controller, "save_experiment", None)
    if not folder or not callable(save):
        return True
    status = save() or {}
    if status.get("saved") is not False:
        return True
    name = _os.path.basename(str(folder).rstrip("\\/"))
    note = str(status.get("note") or f"Could not save to {name}").rstrip(".")
    return bool(dialogs.confirm(owner, f"{note}. Start a new experiment and discard the changes to {name} that "
                                       f"were not saved?", destructive=True))


def _save_never_named(window, controller, owner, work, route=None) -> bool:
    """Save never-named work as an experiment through Save As's creation route from a cold start (which keeps
    the typed parameters and asks which well the image is), wait for it to land, and record it for Open
    Recent. True when it has landed.

    From a cold start ``save_experiment_as`` creates and ADOPTS the folder and switches to the Experiment page,
    where the Targeting status box is not shown — so every way this stops says so in a box. ``refused`` is the
    note ``new_experiment.keep_the_session`` leaves for its caller to show, as File ▸ Save As shows it. The one
    Cancel that is reported is the wait's: by then the app has changed, and the operator is told which
    experiment is open. Never routed through the floppy: with no image and no experiment it does nothing.

    ``route`` (:class:`raman.app.work_on_screen.Route`) names the route in those stops: New Experiment by
    default, or closing the window (:mod:`raman.app.exit_guard`, 2026-10-21)."""
    from raman.app import dialogs
    from raman.app import recent_experiments as _rx
    from raman.app import well_swap as _ws
    from raman.app import work_in_an_experiment as _wie
    from raman.app import work_on_screen as _wos
    from raman.session import experiment_store as _store
    route = route or _wos.NEW_EXPERIMENT
    picked = _wie.ask_experiment_folder(owner, start_dir=_start_dir_of(controller),
                                        suggested=_experiment_folder_name("Experiment"), suffix=EXPERIMENT_SUFFIX)
    if not picked:
        return False
    folder, name = picked
    if _os.path.exists(_store.index_path(folder)):
        dialogs.error(owner, _already_an_experiment(folder))
        return False
    try:
        status = controller.save_experiment_as(folder, name=name) or {}
    except FileExistsError:
        dialogs.error(owner, _already_an_experiment(folder))
        return False
    except Exception as exc:
        _logger.exception("could not save the work on screen as an experiment before New Experiment")
        dialogs.error(owner, f"Could not save the experiment: {exc}")
        return False
    if status.get("saved") is False:
        dialogs.error(owner, str(status.get("note") or "The experiment could not be saved."))
        return False
    session = status.get("session")
    if session == "refused":
        dialogs.warn(owner, f"{status.get('note') or 'The image on screen was not saved into the experiment.'} "
                            f"{route.stopped}; {name} is open.")
        return False
    if session == "written" and not _ws.wait_until_saved(
            window, f"Saving {work.image_name or 'the image'} into {name} {route.while_saving}…", owner=owner):
        dialogs.info(owner, f"{route.stopped}. The save goes on and lands in {name}, which is open.")
        return False
    state = getattr(window, "_state", None) or {}
    if work.image and (state.get("_saving") or state.get("_dirty") or not _wie.holds_its_own_image(state)):
        dialogs.warn(owner, f"{name} was created, but the image on screen did not land in it, {route.so_stopped} "
                            f"and nothing was discarded. The log on the Targeting Setup page says why.")
        return False
    if session == "none":
        mark_clean = getattr(window, "_mark_clean", None)   # parameters only: the index already holds them
        if callable(mark_clean):
            mark_clean()
    _rx.record(folder)                                      # below the new one, which is recorded last
    return True


def _ask_new_experiment_folder(controller, owner):
    """Step 4 of :func:`_start_new_experiment`: ``(folder, name)`` for the NEW experiment, or None. The same
    one-question dialog Save As uses, titled so it cannot be mistaken for the old work's; a folder that already
    holds an experiment is refused here, before anything closes."""
    from raman.app import dialogs
    from raman.app import work_in_an_experiment as _wie
    from raman.session import experiment_store as _store
    picked = _wie.ask_experiment_folder(owner, start_dir=_start_dir_of(controller),
                                        suggested=_experiment_folder_name("Experiment"), suffix=EXPERIMENT_SUFFIX,
                                        title="New Experiment")
    if not picked:
        return None
    if _os.path.exists(_store.index_path(picked[0])):
        dialogs.error(owner, _already_an_experiment(picked[0]))
        return None
    return picked


def _close_for_new(window, controller) -> None:
    """Step 5 of :func:`_start_new_experiment`: close the experiment that was open. Release its well, forget
    the plate selection (left over, it would open the same-named well of the new experiment on the next tab
    click), stop the cancellable workers, clear Targeting Setup — which is where a Discard answer takes
    effect — and make Explore forget what it built. Everything through ``getattr``, so test doubles work."""
    from raman.app import well_swap as _ws
    for member in ("release_well", "forget_selection"):
        fn = getattr(controller, member, None)
        if callable(fn):
            fn()
    explore = getattr(controller, "explore_window", None)
    _ws.WellSwapDriver(window, explore).quiesce_workers()
    _ws.clear_workspace(window)
    forget = getattr(explore, "forget_built_data", None)
    if callable(forget):
        try:
            forget()
        except Exception:
            _logger.exception("Explore could not forget the closed experiment's data")


def _write_view_record(exp, st):
    """The body of the controller's ``_write_active_view``: write ``exp``'s ACTIVE well's cross-well
    comparison record from the live state ``st``. Module scope only to keep the controller under the CI
    function-length ceiling. Failures are logged, never raised."""
    from raman.session import experiment_store as _store
    well_id = getattr(exp, "active_well_id", None)
    if not well_id or st is None:
        return
    handle = exp.wells.get(well_id)
    src = (getattr(handle, "source", None) or {})
    roi = src.get("roi") or (0, 0)
    try:
        from raman.session import well_view as _well_view
        path = _well_view.write_view_record(
            st, _store.view_path_for(exp, well_id), well_id=well_id,
            capture_id=src.get("capture"), origin=(int(roi[0]), int(roi[1])))
        if path and handle is not None:
            handle.view_path = path
    except Exception:
        _logger.exception("could not write the view record for well %s", well_id)


def _commit_slide_regions(targeting_window, exp, bf_path, fl_path=None, split=None):
    """The body of the experiment controller's ``commit_slide_regions`` (see there)."""
    from raman.app import dialogs
    from raman.session import capture_split as _cs
    # The OWNER, not a widget: dialogs.main_parent resolves it. `_root` is the project-root
    # Path the window was built with, and Path HAS a .root attribute (a str), which
    # main_parent used to hand straight to QMessageBox -> TypeError into a Qt slot.
    parent = targeting_window
    if exp is None or getattr(exp, "folder", None) is None:
        dialogs.warn(parent, "Create or open an experiment first (File then New or Open "
                             "Experiment). The coverslip regions are saved into its wells.")
        return None
    try:
        return _cs.plan_slide_regions(
            exp, bf=bf_path, fl=fl_path,
            split=split or (lambda bf, wells: _default_slide_split(targeting_window, bf, wells)))
    except ValueError as exc:                # overlapping regions, or an already-acquired well
        dialogs.warn(parent, f"Those regions could not be assigned: {exc}")
        return None


def _say_well_not_opened(targeting_window, well_id, exc):
    """A well whose image is kept once in the experiment folder could not be opened: that file is missing
    or not the one recorded. Refused BEFORE anything was loaded (session_io verifies first), so the
    outgoing well is still the one on screen and still the active one: say so, and why. Module scope only
    to keep the controller under the CI function-length ceiling."""
    _logger.warning("well %s not opened: %s", well_id, exc)
    _log_tw = getattr(targeting_window, "_log", None)
    if callable(_log_tw):
        _log_tw(f"Well {well_id} was not opened. {exc}", color="red")
    from raman.app import dialogs
    dialogs.warn(targeting_window, f"Well {well_id} was not opened.\n\n{exc}")


def _plate_before_any_folder(path, state):
    """The plate the Experiment page shows while no experiment folder is open: the loaded session read as
    well A1 (or an empty plate), with whatever was typed there re-hydrated from the session.

    On the grid a NEW experiment starts on (Herb, 2026-10-22), because this is the plate Save As turns
    into a new experiment, carrying its grid (``new_experiment_folder``). The rung comes from what the
    bundle HOLDS: an image-only session is 'imaged', not 'acquired'."""
    from raman.session import experiment as _exp_mod
    from raman.session import experiment_store as _store
    from raman.session.plate_layout import NEW_EXPERIMENT_LAYOUT
    exp = (_exp_mod.import_legacy_session(path, well_id="A1", has_spectra=_store.bundle_has_spectra(path),
                                          layout=NEW_EXPERIMENT_LAYOUT) if path
           else _exp_mod.new_experiment(name="Experiment", layout=NEW_EXPERIMENT_LAYOUT))
    if state is not None:                          # re-hydrate entered metadata from the loaded session
        _exp_mod.apply_experiment_meta(exp, state.get("experiment_meta") or {})
    return exp


def _make_experiment_controller(*, cluster_palette, show_central_override, set_active_mode_style,
                                open_targeting_setup_window, open_explore_window, router,
                                targeting_window, explore_window):
    """Assemble the Experiment-tab (24-well plate) controller (Phase-2 Task 1).

    Lifted to module scope — like ``_make_analysis_panel_controller`` — so wiring the Experiment mode
    into ``main()`` costs it a compact construction + one ModeSpec/styler/register line each, NOT a full
    ``_switch_to_experiment`` closure body (``main()`` is at the CI function-length ceiling).

    The container is the Phase-2 M1 bootstrap: the CURRENT single-session bundle read as a 1-well
    ``Experiment`` (well ``A1``). It is derived LAZILY through a holder keyed on the loaded session path
    (``session_io._current_session_path``) rather than captured once at startup — because at construction
    time no session is loaded yet, and a later ``Open Session`` must be reflected. Before any load the
    plate shows an empty 24-well grid (no ``bundle_path`` → nothing acquired → ``Open`` disabled).

    ``on_open_well`` drives the already-built active-well swap (``well_swap.WellSwapDriver`` +
    ``session/experiment.swap_active``): it first ensures BOTH windows are built (the driver reaches into
    their live load/save + transient-state surfaces), performs the swap, and — unless the swap
    guard-aborts (``None``: a dirty-decline or save-timeout) — routes to Targeting Setup so the operator
    lands on the freshly-materialized well. The plate is rebuilt on each ``switch()`` so it always
    reflects the live container (cheap: a scatter + a form)."""
    from types import SimpleNamespace
    from raman.app.experiment_panel import build_experiment_widget
    from raman.app import new_experiment as _new_exp
    from raman.app import work_in_an_experiment as _wie
    from raman.app.well_swap import WellSwapDriver
    from raman.session import capture_scale as _cap_scale
    from raman.session import experiment as _exp_mod
    from raman.session import experiment_store as _store

    # "exp"/"path": the legacy bootstrap (the open session read as a 1-well experiment), keyed by
    # session path. "folder": set once a real experiment FOLDER is opened or created, after which it
    # is the container and the session-derived bootstrap is bypassed entirely.
    _holder = {"exp": None, "path": None, "folder": None, "selected": None}
    _driver = {"obj": None}

    def _state():
        # The shared AppState (same object the session save/restore + swap driver use), or None before
        # Targeting Setup is built. Reached via the targeting window rather than a new main() arg.
        return getattr(targeting_window, "_state", None)

    def _get_experiment():
        if _holder["folder"] is not None:
            return _holder["exp"]                  # a real experiment folder is open — it IS the container
        from raman.session import session_io as _sio
        path = getattr(_sio, "_current_session_path", None)
        if _holder["exp"] is None or _holder["path"] != path:
            _holder["exp"] = _plate_before_any_folder(path, _state())
            _holder["path"] = path
        return _holder["exp"]

    def _publish_title_context(exp_name=None, well_id=None):
        """Tell the window title which experiment (and well) is open.

        Both keys are deliberately absent from ``SAVABLE_KEYS`` — they describe what is on screen, not
        what is in the file — so writing them cannot mark the session dirty, and they survive the
        per-well state reset on a swap, which only clears savable and well-derived keys."""
        st = _state()
        if st is None:
            return
        st["experiment_name"] = _shown_experiment_name(exp_name, _holder["folder"])   # + folder if it differs
        st["active_well_id"] = well_id
        _refresh_title()

    def _adopt(exp, land=True):
        """Make a folder-backed experiment the active container and (``land``) land on the plate."""
        _holder["exp"] = exp
        _holder["folder"] = exp.folder
        _holder["path"] = None
        # A newly adopted experiment has no open well yet, so the title names the experiment alone.
        _publish_title_context(exp.name, None)
        _publish_save_state(True, f"Saved to {_shown_experiment_name(exp.name, exp.folder)}.")
        if land:
            router.switch("Experiment")
        return exp

    def default_location():
        return _default_experiment_location(targeting_window)

    def new_experiment_folder(folder, name="", land=True):
        """Lay out a NEW experiment folder, carry across whatever is already held, then make it active.

        Reached from File ▸ Save As while nothing is open — the app's only creation route.

        **The carry-across is the point, not a nicety.** Until a folder exists the Experiment page is
        fully usable: plate defaults and per-well parameters typed there live on the derived in-memory
        experiment and in ``state["experiment_meta"]``, and the page tells the operator they are "held
        in the session only" until they save. ``create_experiment`` mints a BRAND-NEW empty
        ``Experiment``, so adopting it verbatim would throw those entries away at the exact moment the
        operator asked for them to be written — the page's own message would have been a lie. So the
        metadata snapshot is taken BEFORE the container changes and re-applied afterwards.

        The typed folder name wins over the carried one: ``apply_experiment_meta`` restores the
        snapshot's ``name``, which is the placeholder the bootstrap was given ("Experiment" /
        "Imported experiment"), and the operator just told us what this experiment is called.

        Well REFERENCES are carried too, and by reference rather than by copy: the only well a
        bootstrap can hold is the loaded session read as ``A1``, whose bundle is an existing ``.zip``
        somewhere else on disk. Copying it would silently duplicate ~1.6 GB; dropping it would blank a
        well the operator can currently see. The index keeps out-of-folder paths absolute, so the
        reference resolves, and the next save through the well prompt brings it inside the folder.
        EXCEPT when that session is the one ON SCREEN (2026-10-02): it is then filed under the well the
        operator names (:func:`raman.app.new_experiment.file_the_image_on_screen`), and carrying the
        bootstrap's "A1" too would put one session at two wells — and claim A1 by fiat. "On screen" means
        that file AND its image (:func:`raman.app.work_in_an_experiment.holds_the_session_on_screen`): a
        session reopened and then overlaid with another well's tiff is no longer on screen, so it IS carried,
        and the status box says so by file rather than leaving a well of the plate unexplained.
        """
        bootstrap = _get_experiment()
        held = _exp_mod.experiment_meta_dict(bootstrap)
        carried = list(bootstrap.wells.items())
        exp = _store.create_experiment(str(folder), name=name)
        _exp_mod.apply_experiment_meta(exp, held)
        exp.name = str(name or exp.name)
        for wid, handle in carried:
            if not (handle.bundle_path or handle.source) or _wie.holds_the_session_on_screen(handle, _state()):
                continue          # metadata-only wells already came across with the snapshot
            kept = exp.ensure_well(wid)
            kept.bundle_path = kept.bundle_path or handle.bundle_path
            kept.source = kept.source or dict(handle.source or {})
            kept.has_spectra = handle.has_spectra
            kept.bundle_stamp = handle.bundle_stamp
            kept.status = _exp_mod.well_status(kept)
            if kept.bundle_path:
                _wie.say(targeting_window, _wie.carried_line(exp.name, wid, kept.bundle_path), color=None)
        _store.write_index(exp)
        return _adopt(exp, land=land)

    def _create_keeping_the_session(folder, name="", land=True):
        """CREATE an experiment at ``folder`` and keep the session on screen in it: the experiment, then
        the well the image on screen IS — asked, never preset (Herb, 2026-10-02) — then the floppy, and only
        THEN (``land``) the plate, so it is drawn from the filed state. Drawn first (review 2026-10-02) it
        showed the well just filed as empty. What became of the session is kept for the well-click route."""
        new_experiment_folder(folder, name=name, land=False)
        _new_exp.file_the_image_on_screen(targeting_window, _holder["exp"])
        status = _publish_save_state(*_new_exp.keep_the_session(targeting_window, folder))
        _holder["kept"] = status.get("session")
        if land:
            router.switch("Experiment")
        return status

    def offer_an_experiment(well_id=None, for_save=False):
        """With NO experiment open, offer one (:mod:`raman.app.work_in_an_experiment`): ``CREATED`` /
        ``STANDALONE`` / ``DECLINED``. Accepted, the experiment is made without leaving the tab the
        operator is on — the caller decides where to go next."""
        return _wie.offer(targeting_window, create=lambda f, n: _create_keeping_the_session(f, n, land=False),
                          start_dir=default_location(), suggested=_experiment_folder_name("Experiment"),
                          suffix=EXPERIMENT_SUFFIX, well_id=well_id, image=_wie.image_name(_state()),
                          for_save=for_save, slide=_wie.is_slide(_state()))

    def save_experiment_as(folder, name=""):
        """File ▸ Save As — write the experiment to ``folder``. Returns ``{"saved", "note"}``.

        Two cases, and the one that matters is the first:

        * **Nothing open** — CREATE the experiment there, and KEEP THE SESSION ON SCREEN IN IT (see
          :mod:`raman.app.new_experiment`). The app's only creation route, so it works from a cold
          start, keeping the typed parameters (:func:`new_experiment_folder`) AND the work.
        * **An experiment IS open** — COPY the whole folder to the new one and continue in the copy.

        **Why copy and not re-point.** An experiment is a folder — an index plus ``wells/<id>.zip``
        (~1.6 GB each) and ``views/<id>.npz``. Re-pointing would write a fresh index at the new
        location while every bundle stayed at the old one, so the new folder would look like a
        complete experiment and hold no data: the plate would paint 24 wells from an index whose
        bundle refs pointed outside, and moving or archiving that folder — the ordinary reason to
        Save As — would break every well in it. Copying is slower and honest; losing bundles silently
        is neither. The index is flushed first so the copy carries the entries made this session.

        Saving onto the folder already open is a plain Save (flush the index) rather than a
        copy-onto-itself. A destination that already holds an ``experiment.json`` is REFUSED with
        ``FileExistsError``, the same rule ``create_experiment`` applies, so a Save As can never merge
        into somebody else's experiment; a destination inside the source is refused for the same
        reason a folder cannot contain itself.

        The copy itself is ALL-OR-NOTHING and runs OFF the UI thread — see
        :func:`_copy_experiment_tree` for what a part-written destination used to look like, and
        :func:`_copy_experiment_tree_off_thread` for why a multi-minute copy must not freeze the
        window. A cancelled copy leaves the app in the source folder and still reports ``saved`` —
        the index flush already happened, nothing was written to the destination, and a cancel the
        operator asked for is not an error to report.
        """
        import os as _os
        dest = _os.path.abspath(str(folder))
        if _holder["folder"] is None:
            return _create_keeping_the_session(dest, name=name)
        src = _os.path.abspath(str(_holder["folder"]))
        status = save_experiment()                 # flush the index BEFORE anything is copied
        if status.get("saved") is False:
            return status                          # a failed write must not be copied over
        if _os.path.normcase(src) == _os.path.normcase(dest):
            return status                    # Save-As onto the open folder is just a Save
        if _os.path.normcase(dest).startswith(_os.path.normcase(src) + _os.sep):
            raise ValueError("an experiment cannot be saved inside itself — choose a folder outside "
                             f"{_os.path.basename(src)}.")
        if _os.path.exists(_store.index_path(dest)):
            raise FileExistsError(f"{dest!r} already contains an experiment")
        if not _copy_experiment_tree_off_thread(src, dest, parent=targeting_window):
            # ``saved=True``, not ``None``: the index flush above DID happen, so the open experiment
            # really is saved and the title must go on saying so. Only the copy did not happen, and
            # the operator is the one who stopped it.
            return _publish_save_state(True, f"Save As was cancelled — {_os.path.basename(src)} is "
                                             f"still open, and saved.")
        # A NEW record naming its source: own experiment_id, derived_from = the source's (2026-10-19).
        _adopt(_store.fork_experiment(dest, name=name))
        return _publish_save_state(True, f"Saved to {_os.path.basename(dest)}.")

    def open_experiment_folder(folder):
        """File ▸ Open Experiment, on a folder — read the index, adopt any bundle saved into it
        since, then activate."""
        _repair_view_records(folder)
        return _adopt(_store.sync_wells(_store.load_experiment(str(folder))))

    def open_session_file(path):
        """File ▸ Open Experiment, on a session BUNDLE — :func:`_open_session_bundle`."""
        return _open_session_bundle(targeting_window, path, prepare=lambda: router.switch("Targeting Setup"))

    def _on_meta_dirty():
        """An Experiment-tab edit -> persist it, and REPORT what happened.

        A folder-backed experiment writes its index immediately, so entries are on disk the moment they
        are made; the legacy 1-well case folds them into the savable session key instead, where they
        wait for a Save. Returns ``{"saved": bool, "note": str}`` so the panel can say which — a write
        that silently failed is otherwise indistinguishable from one that silently succeeded.
        """
        import os as _os
        exp = _get_experiment()
        if _holder["folder"] is not None:
            where = _os.path.basename(str(_holder["folder"]))
            try:
                _store.write_index(exp)
            except Exception as exc:
                _logger.exception("could not write the experiment index")
                return _publish_save_state(False, f"Could not save to {where}: {exc}")
            return _publish_save_state(True, f"All changes saved to {where}.")
        st = _state()
        if st is not None:
            st["experiment_meta"] = _exp_mod.experiment_meta_dict(exp)
        # Names the route that EXISTS. The File menu's entries are Save As and Open Experiment
        # (plus the Open Recent submenu, 2026-10-19), and Save As with nothing open creates the folder AND
        # carries these entries into it (see new_experiment_folder), so this stays true, not merely current.
        return _publish_save_state(None, "Held in the session only — File ▸ Save As to store these "
                                         "parameters on disk.")

    def _publish_save_state(saved, note, session=None):
        """Outcome for the window title + the panel; ``session``: ``new_experiment.keep_the_session``."""
        st = _state()
        if st is not None:
            st["experiment_saved"] = saved
        _refresh_title()
        return {"saved": saved, "note": note, "session": session}

    def _refresh_title():
        refresh = getattr(targeting_window, "_update_window_title", None)
        if callable(refresh):
            try:
                refresh()
            except Exception:
                _logger.debug("refreshing the window title failed", exc_info=True)

    def save_experiment():
        """Flush the open experiment's index and REPORT the outcome as ``{"saved", "note"}``.

        Its File-menu entry was removed on 2026-07-28 (the index is rewritten on every Experiment-tab
        edit, so the entry only ever confirmed a write that had already happened), which briefly left
        this with no caller at all. It has one again, and a load-bearing one:
        :func:`save_experiment_as` flushes through it before copying a folder, and refuses to copy
        when the flush reports ``saved is False`` — a Save As that duplicated a stale index would put
        an out-of-date plate map next to up-to-date bundles. (``scripts/verify_multiwell.py`` also
        drives it, on a GL box.)"""
        if _holder["folder"] is None:
            return {"saved": None,
                    "note": "No experiment is open. File ▸ Save As creates one."}
        return _on_meta_dirty()

    def _swap_driver():
        if _driver["obj"] is None:                 # the two windows must be BUILT before it is exercised
            _driver["obj"] = WellSwapDriver(targeting_window, explore_window, get_experiment=_get_experiment,
                                            get_captures=lambda: _get_experiment().captures)
        return _driver["obj"]

    def _write_active_view():
        """Capture the ACTIVE well's cross-well comparison record from the live state.

        Written when leaving a well — returning to the plate, or opening a different one — because
        that is exactly when the well is still resident and about to stop being. Only one well is ever
        in memory, so a later comparison reads these small records rather than re-materializing wells.
        Failures are logged, never raised: losing a thumbnail must not block a well swap.
        """
        if _holder["folder"] is not None:
            _write_view_record(_holder["exp"], _state())

    def _aim_session_at_the_well(well_id):
        """Point the session save at this well's canonical slot inside the experiment folder, so the
        ordinary Save re-saves there with no prompt (``_save_session`` re-uses ``session_path`` when
        set). That is how a well's bundle comes to exist without a bespoke save path. It reads the OPEN
        experiment, never one a caller bound earlier: ``bundle_path_for`` RAISES on a folderless one."""
        st = _state()
        if st is None or _holder["folder"] is None:
            return
        st["session_path"] = _store.bundle_path_for(_holder["exp"], well_id)

    def release_well():
        """Stop treating the image on screen as the open well — the floppy found it is not that well's
        image (a slide, or another image, was loaded over it). The active well and a save aimed at its
        bundle outlive a new bright field, and would otherwise keep naming it in the title and filing
        the next leave-the-well record under it. Returns the well released, or ``None``."""
        exp, st = _holder["exp"], _state()
        well_id = getattr(exp, "active_well_id", None)
        if not well_id or _holder["folder"] is None:
            return None
        exp.active_well_id = None
        aimed = (st or {}).get("session_path")
        if aimed and _os.path.normcase(_os.path.abspath(str(aimed))) == _os.path.normcase(
                _os.path.abspath(_store.bundle_path_for(exp, well_id))):
            st["session_path"] = None
        _publish_title_context(exp.name, None)
        _wie.tell(targeting_window, "_lock_the_one_well_row")      # nothing is filed: the Well row is free
        return well_id

    def _segmentation_running():
        return _segmentation_in_flight(targeting_window)

    def _open_well(well_id):
        """Make ``well_id`` the active well. True once it is; False if a swap guard aborted.

        Does NOT change mode — the caller decides. Keeping the two apart is what lets the pre-switch
        hook activate a well without re-entering the router. The open well, on screen and aimed at its
        own bundle, is already open (:func:`raman.app.work_in_an_experiment.is_already_open`).
        """
        if _wie.is_already_open(_holder["exp"] if _holder["folder"] else None, well_id, _state()):
            return True
        if _segmentation_running():
            # Leaving a well mid-segmentation means the result is computed for one well and discarded
            # on arrival (the stamp in _apply_segmentation_result). Refusing here is the predictable
            # behaviour — the operator keeps the run they started rather than losing it silently.
            _logger.info("well swap to %s refused: a segmentation is running", well_id)
            from raman.app import dialogs
            dialogs.warn(targeting_window,
                         "A segmentation is still running on the current well. Wait for it to "
                         "finish, or cancel it, before switching wells.")
            return False
        open_targeting_setup_window()              # ensure the single-session load/save surface exists
        open_explore_window()                      # ensure the Explore transient-state/build surface exists
        exp = _get_experiment()
        exp.ensure_well(well_id)                   # an empty well is openable: that is how it gets images
        _write_active_view()                       # snapshot the OUTGOING well while it is still resident
        from raman.session.shared_capture import SharedCaptureError
        try:
            swapped = _exp_mod.swap_active(exp, well_id, _swap_driver())
        except SharedCaptureError as exc:
            _say_well_not_opened(targeting_window, well_id, exc)   # refused before anything was loaded
            return False
        if swapped is None:
            return False                           # guarded abort — active well unchanged
        _aim_session_at_the_well(well_id)
        if _holder["folder"] is not None:
            _publish_title_context(exp.name, well_id)
            # A one-well image's circle IS the well it is filed under, on every route into the well — a
            # bundle saved before 2026-10-02 named it A1 by position — and the Well row is held to it.
            _wie.tell(targeting_window, "_follow_the_filed_well", well_id)
        _holder["selected"] = well_id
        return True

    def _on_open_well(well_id):
        """The plate's Open (double-click). Returns the sentence to show on the plate when nothing opened."""
        opened = (_open_well(well_id) if _holder["folder"] is not None
                  else _well_without_an_experiment(well_id))
        if opened is True:
            router.switch("Targeting Setup")
        return opened if isinstance(opened, str) else None

    def _well_without_an_experiment(well_id):
        """A plate well clicked with NO experiment open (Herb, 2026-10-02). True when the switch may go
        on (the well, or the session on screen, is what will show), False when a swap guard aborted it,
        and the sentence said when nothing was opened. The plate's own read-out of the loose session on
        screen is that session, so it is shown as before; any other well is offered an experiment, and
        a decline is said in plain words and clears the selection so the next tab press does not re-ask."""
        if not well_id or _wie.is_the_session_on_screen(_get_experiment(), well_id, _state()):
            # It IS on screen: nothing to open. The double click used to swap A1 to A1 (reloading the
            # bundle over unsaved work, and able to create an experiment mid-swap — review 2026-10-10).
            return True
        if offer_an_experiment(well_id) != _wie.CREATED:
            _holder["selected"] = None
            return _wie.say_declined(targeting_window, well_id, _state())
        if _holder.get("kept") == "refused" and (_state() or {}).get("bf_img") is not None:
            # Created, but the image on screen was NOT filed (its well question cancelled, or refused):
            # opening the clicked well would take it off the screen unsaved, so it is not opened, and said.
            _holder["selected"] = None
            return _wie.say(targeting_window, _wie.not_filed_line(_holder["exp"].name, well_id,
                                                                  _wie.image_name(_state())))
        return True if _holder["exp"].active_well_id == well_id else _open_well(well_id)

    def _on_well_filed(well_id):
        """The image on screen was just filed under ``well_id`` (``image_layout.aim_at_well``, from the
        Targeting window over the shared bus): it is the open well now — on the plate (a handle, so the
        bundle its save writes is adopted when it lands), selected, named in the title, and the well
        results are read back into."""
        if _holder["folder"] is not None and well_id:
            _holder["exp"].ensure_well(well_id)
            _holder["selected"] = well_id
            _publish_title_context(_holder["exp"].name, well_id)

    def _on_session_saved(path):
        """``session_saved`` on the bus: a well bundle that just LANDED is adopted now
        (:func:`raman.app.work_in_an_experiment.adopt_a_landed_bundle`), and a plate on screen redrawn."""
        changed = _wie.adopt_a_landed_bundle(_holder["exp"] if _holder["folder"] else None, path)
        if changed and getattr(router, "current", None) == "Experiment":
            _show_and_dispose(show_central_override, _built, build_widget())

    def _on_session_opened(path):
        """``session_opened`` on the bus: a session FILE opened by hand inside an experiment that is not the
        open well's own bundle lets that well go (review 2026-10-02: the title went on naming B3, read-back
        kept only B3's points, and the next return to the plate wrote B3's comparison record from the
        loose session). Said in one plain line; returns it, or None when there was nothing to say."""
        exp = _holder["exp"] if _holder["folder"] is not None else None
        if exp is None:            # in no experiment: said here, with the one press that files it
            return _wie.say(targeting_window, _wie.standalone_session_line(path))
        own = _wie.well_of_bundle(exp, path)
        if own and own == exp.active_well_id:
            _aim_session_at_the_well(own)              # the open well's own bundle, reopened: still that well
            return None
        _holder["selected"] = None
        return _wie.say(targeting_window, _wie.loose_session_line(exp.name, path, release_well(), own))

    def _on_select_well(well_id):
        """Remember which well the operator picked on the plate. The plate widget is rebuilt on every
        mode switch, so the selection cannot live inside it."""
        _holder["selected"] = well_id

    def follow_selection(mode_name):
        """Pre-switch hook: leaving the plate for a well-bound tab lands on the SELECTED well.

        Selecting A3 and clicking Targeting Setup used to show whichever well happened to be active —
        usually A1 — so the operator saw one well's images while believing they were working in
        another, and had no route to build the well they had just picked. Anything loaded next would
        have gone to the wrong well.

        Returns False (vetoing the switch) only when the swap itself was aborted by its own guards —
        an unsaved-changes decline or a save that would not settle. Landing on a tab showing a
        different well than the one selected is exactly what this exists to prevent.

        With NO experiment open this used to return at once, so the tab showed the image on screen
        under whatever well was clicked, silently (Herb, 2026-10-02: "every well opens A1's data").
        Now the click is offered an experiment; declined, the switch goes on with a plain line saying
        the image on screen is not that well (:func:`_well_without_an_experiment`).
        """
        if mode_name not in _WELL_BOUND_MODES:
            return True
        if _holder["folder"] is None:              # offered an experiment, never shown silently (2026-10-02)
            return _well_without_an_experiment(_holder["selected"]) is not False
        exp, selected = _holder["exp"], _holder["selected"]
        if not selected or selected == exp.active_well_id:
            return True
        return _open_well(selected)

    def _on_open_slide(capture_id):
        """Open Slide: the slide's whole session, with NO well active (raman.app.slide_files)."""
        from raman.app import slide_files as _sf
        if _sf.open_slide(exp=_get_experiment(), capture_id=capture_id, get_driver=_swap_driver,
                          window=targeting_window, segmentation_running=_segmentation_running,
                          prepare=lambda: (open_targeting_setup_window(), open_explore_window(),
                                           _write_active_view())):
            _holder["selected"] = None             # else follow_selection swaps straight to that well
            _publish_title_context(_holder["exp"].name, None)
            router.switch("Targeting Setup")

    #: The widget this mode built last time, so the next build can destroy it.
    _built = {}

    def build_widget():
        return build_experiment_widget(get_experiment=_get_experiment, on_open_well=_on_open_well,
                                       cluster_palette=cluster_palette, on_dirty=_on_meta_dirty,
                                       on_select_well=_on_select_well, on_open_slide=_on_open_slide)

    def switch():
        # Returning to the plate is the operator leaving the active well: snapshot its comparison
        # record, then adopt anything saved into the folder since we last looked (a well bundle
        # written by the ordinary Save), so the plate reflects disk and not only what this run did.
        if _holder["folder"] is not None:
            _write_active_view()
            try:
                _store.sync_wells(_holder["exp"])
                _store.write_index(_holder["exp"])   # persist adopted bundles + view refs
            except Exception:
                _logger.exception("could not re-scan the experiment folder")
        _show_and_dispose(show_central_override, _built, build_widget())
        set_active_mode_style("Experiment")

    def commit_slide_regions(bf_path, fl_path=None, *, split=None):
        """Draw one region per coverslip on the loaded slide and commit them to the experiment as a
        shared capture; return ``{well_id: (x,y,w,h)}`` in parent pixels, or ``None``.

        The Targeting window calls this through ``_targeting_shared`` — it never holds the Experiment
        itself. A real experiment FOLDER is required, since the crop sources have to be persisted into
        the wells (the legacy one-well bootstrap cannot). ``split`` is injectable for tests. The body is
        :func:`_commit_slide_regions`, at module scope to keep this controller under the CI ceiling.
        """
        return _commit_slide_regions(targeting_window, _get_experiment(), bf_path, fl_path, split)

    def _slide_note(msg, *, busy=None):
        """Show (``busy``) or take down the busy dialog, and put ``msg`` in the status box in orange.
        Every Save Slide Wells refusal goes through here, so none is a dialog the log never saw."""
        _busy_fn = getattr(targeting_window, "_show_loading" if busy else "_hide_loading", None)
        if callable(_busy_fn):
            _busy_fn(*((busy,) if busy else ()))
        _log_tw = getattr(targeting_window, "_log", None)
        if msg and callable(_log_tw):
            _log_tw(msg, color="orange")

    def _refuse_slide_wells(parent, msg):
        from raman.app import dialogs
        _slide_note(msg)
        dialogs.warn(parent, msg)

    def save_slide_wells():
        """Save Slide Wells — the button, and the floppy on a slide whose wells are named. A well a cut
        would take work from (Raman, its own saved edits, its own image, another slide's cut) is left
        exactly as it was (the report's ``left_as_they_were`` says which and why) and the others are
        saved; the busy dialog is always taken down."""
        try:
            return _save_slide_wells()
        finally:
            _slide_note(None)

    def _save_slide_wells():
        """From the loaded slide's ONE segmentation, write each coverslip's per-well comparison record.

        Synchronous, and deliberately so: it crops the parent bright field and EVERY loaded fluorescence
        colour per region, distributes the cells into each coverslip's own frame, carries the slide's
        landmarks + scale onto each well (the materialize reset would otherwise wipe them), and writes
        ``views/<well>.npz`` plus the well's bundle for each. The per-cell readouts were measured once on
        the slide and ride ON the cells, so each well inherits the same values and each colour's own
        flat-field provenance. The capture is registered with each colour's file (``fl_channels``) and
        collapse rule (``fl_collapse``) and, for builds that do not know colours, the first colour's
        file as ``fl``. The capture's files themselves are kept ONCE in the experiment folder and every
        well's bundle references them (:mod:`raman.session.shared_capture`); the capture record's
        ``copy`` says where. Returns the per-well counts, or ``None`` if a prerequisite is missing or
        the images could not be kept.
        """
        from raman.imaging import fl_slots as _fls
        from raman.session import capture_split as _cs
        from raman.session import slide_bundle as _sb
        from raman.session import well_view as _wv
        from raman.session.well_source import apply_roi as _apply_roi
        from raman.app import slide_files as _slide_files
        exp = _get_experiment()
        st = _state()
        # The OWNER, not a widget: dialogs.main_parent resolves it. `_root` is the project-root
        # Path the window was built with, and Path HAS a .root attribute (a str), which
        # main_parent used to hand straight to QMessageBox -> TypeError into a Qt slot.
        parent = targeting_window
        if exp is None or getattr(exp, "folder", None) is None:
            return _refuse_slide_wells(parent, "Create or open an experiment first.")
        regions = (st or {}).get("slide_regions") or {}
        cells = (st or {}).get("mosaic_cells") or []
        if not regions:
            return _refuse_slide_wells(parent, "Add a box over each coverslip first (Slide Wells, then "
                                               "“Place Boxes”), and choose each one's well.")
        fl = (st or {}).get("fl") or {}
        # A rotated colour cannot be cut into coverslips. The boxes are in the bright field's frame, but
        # the capture record and every coverslip bundle keep the colour's file AS SAVED, and a crop is
        # never rotated (the fresh loader and the repair both refuse it). Cutting it anyway would file
        # the wrong pixels under each well on every later reopen, so it is refused out loud.
        rotated = [_fls.SLOT_BY_CID[c].label for c in _fls.loaded_cids(fl)
                   if int((_fls.channel(fl, c) or {}).get("rot") or 0) % 4]
        if rotated:
            names = " and ".join(rotated)
            return _refuse_slide_wells(
                parent, f"The {names} fluorescence is rotated. Coverslip wells are cut from each "
                        "colour's file as it was saved, so a rotated colour would be cut in the wrong "
                        "place. Export that colour in the bright field's orientation and add it again "
                        "before saving the coverslip wells.")
        # Deliberately NOT gated on segmentation. Defining which coverslip is which well is SETUP —
        # an operator marks the slide out before deciding anything about cells, and refusing until
        # Cellpose has run (~40 minutes on a whole-slide export) blocks the one step they came to do.
        # With no cells this writes each coverslip as a well with its crop, its image and the slide's
        # landmarks; pressing it again after segmenting re-materialises the same wells and fills in
        # the cells. The report says which of the two just happened.
        # Register the capture and stamp each well's crop source HERE. The boxes are drawn on the
        # main image and live in session state, so an experiment is not needed to draw them — which
        # is the point: an operator can frame the coverslips before deciding where they are filed.
        # This is where the experiment first has to exist, and where assign_regions gets to refuse an
        # overlap or an already-acquired well. Re-committing an unchanged split is harmless: it
        # re-registers the same capture id (the bright field's content) and re-stamps the same sources.
        fl_channels = _sb.slide_fl_channels(fl)
        fl_files = {ch["cid"]: ch["path"] for ch in fl_channels if ch["path"]}
        # Each colour's collapse rule goes into the capture with its file. A coverslip whose bundle
        # could not be written is rebuilt from the capture alone, and a colour this slide carried over
        # from a schema-3 session was measured on the per-pixel max of its planes: recorded as a bare
        # path it would be re-read by its row's plane rule — other pixels, or a refused file.
        fl_rules = {ch["cid"]: ch["collapse"] for ch in fl_channels if ch["path"]}
        # Each well's SHAPE, on a slide whose wells are circles. Both calls below need it: the commit
        # judges overlap by the discs and records each circle on its well's source, and the split
        # writes a well only the cells inside its disc. Without it a circular well is its clipped
        # box, and a cell in the box's corner, which is PDMS and not sample, is counted into the well.
        # None on a coverslip slide, which is exactly the rectangle behaviour both calls default to.
        shapes = (st or {}).get("slide_region_wells") or None
        # The slide's image files are kept ONCE in the experiment folder (captures/<capture id>/) and
        # every well's bundle REFERENCES them, instead of each bundle re-embedding the whole capture
        # (11.6 GB for the 15-well culture array). Copied now, from the files the slide was loaded from
        # — the originals live on a drive that gets unplugged — and verified before anything points at
        # them. The capture id is the bright field's content, so pressing this again over the same
        # slide finds its files already kept and writes no second copy.
        from raman.session import shared_capture as _shc
        # The boxes are in the frame of the image ON SCREEN, and the capture every well will reference is
        # the FILE. Inside an opened well those differ (the image is that well's window of the kept
        # slide), and wells cut there would reference the whole slide at window-frame origins — the
        # wrong place, overwriting real wells' bundles. Refused unless the image is the file, whole.
        from raman.imaging.image_probe import image_shape as _image_shape
        try:
            _file_hw = tuple(int(n) for n in _image_shape((st or {}).get("bf_path"))[:2])
        except Exception:                          # an unreadable header: keep_capture reports the file
            _file_hw = None
        if st.get("bf_img") is not None and _file_hw is not None \
                and _file_hw != tuple(st["bf_img"].shape[:2]):
            return _refuse_slide_wells(parent, "The image open here is one well's window of a larger "
                                               "slide, not the slide, so no wells can be cut from it. "
                                               "Open the slide's own bright field and save there.")
        # A well is cut only where that loses nothing: nothing saved yet, or still exactly the cut of
        # THIS slide. One holding Raman, work saved on its own since the cut, its own image, or a cut
        # of a different slide is left out of the commit AND the writes, and the others are saved.
        # Re-probed ON DISK (a cached fact can predate the save). The capture id is the bright field's
        # hash, taken first so the decision is made before anything is copied (and handed on, so the
        # file is not read again for it).
        _slide_note(None, busy="Saving the slide's wells …")
        try:
            bf_sha = _shc.file_sha256((st or {}).get("bf_path"))
            left = _store.recheck_before_cut(exp, regions, _shc.capture_id_for(bf_sha))
        except (OSError, ValueError) as exc:
            return _refuse_slide_wells(parent, f"The slide's bright field could not be read, so no "
                                               f"well was saved: {exc}")
        todo = {w: roi for w, roi in regions.items() if w not in left}
        if not todo:
            from raman.targeting.targeting_slide_regions import nothing_cut_message
            return _refuse_slide_wells(parent, nothing_cut_message(left))
        try:
            kept = _shc.keep_capture(exp.folder, (st or {}).get("bf_path"), fl_files,
                                     bf_sha256=bf_sha)
        except (OSError, _shc.SharedCaptureError) as exc:
            return _refuse_slide_wells(parent, f"The slide's images could not be kept in the "
                                               f"experiment folder, so no well was saved: {exc}")
        _prior = dict(exp.captures.get(kept["capture"]) or {})   # its provenance, if already recorded
        try:
            _cs.commit_capture(exp, bf=(st or {}).get("bf_path"),
                               fl=next(iter(fl_files.values()), None),
                               fl_channels=fl_files or None, fl_collapse=fl_rules or None,
                               regions=todo, shapes=shapes, capture_id=kept["capture"])
        except ValueError as exc:                  # overlapping wells
            return _refuse_slide_wells(parent, f"Those coverslip boxes could not be assigned: {exc}")
        cap = kept["capture"]                      # every region well now points at this capture
        exp.captures[cap]["copy"] = _shc.capture_record_copy(kept)
        _slide_files.keep_acquired_paths(exp, cap, _prior)   # a reopened slide's image is the kept copy
        shared = {"capture": cap, "bf": kept["bf"], "fl": kept["fl"]}
        bf_name = (st or {}).get("bf_orig_name") or _os.path.basename(str((st or {}).get("bf_path")))
        # The slide's acquisition settings AS THEY ARE NOW, read once for every well: a well starts from
        # the points per cell, blanks, integration, accumulations, laser power, objective and per-well
        # sample size its slide had when this was pressed. Written as fixed numbers instead, every well
        # opened collecting one spectrum per cell. Only a window whose panel was never built has no spin
        # boxes to read (a test double); its wells then state slide_bundle's unstated values.
        from raman.targeting.targeting_session import acquisition_settings as _acq_settings
        try:
            acquisition = _acq_settings(targeting_window)
        except AttributeError:
            acquisition = None
            _logger.warning("Save Slide Wells: no acquisition settings to read from the Targeting "
                            "window, so the wells state none")
        # ...and the slide's IMAGING provenance, read the same way and for the same reason: a cut well
        # that stated none of it reopened showing the app's construction defaults (20x (0.45), Expected
        # wells 18) although its slide was imaged at 10x with 15 wells, and the objective box is wired
        # to the scale (slide_bundle._IMAGING_KEYS). The stated well diameter travels with them: it is
        # the entry the wells' measured µm/px was derived from.
        _imaging_of = getattr(targeting_window, "_imaging_controls_manifest", None)
        imaging = _imaging_of() if callable(_imaging_of) else None
        _mm_spin = getattr(targeting_window, "_slide_wells_diameter_mm", None)
        well_mm = float(_mm_spin.value()) if _mm_spin is not None else None
        bf = st.get("bf_img")
        readout_ff = fl.get("readout_flatfield") or {}
        # The whole-slide segmentation mask, cropped per well below so each bundle carries its own
        # cells' labels (needed to match returned Raman results). Built from the cells if not resident.
        parent_labels = st.get("labels")
        if parent_labels is None:
            _mk_labels = getattr(targeting_window, "_ensure_blank_labels", None)
            if callable(_mk_labels):
                try:
                    parent_labels = _mk_labels()
                except Exception:
                    _logger.debug("could not build the slide label mask for the well bundles",
                                  exc_info=True)
        work = {}

        def materialize(well):
            x, y, ww, hh = (int(v) for v in regions[well])
            work["bf_img"] = _apply_roi(bf, (x, y, ww, hh)) if bf is not None else None
            work["fl"] = _sb.crop_fl_state(fl, (x, y, ww, hh))     # every colour, each a view
            work["labels"] = (_apply_roi(parent_labels, (x, y, ww, hh))
                              if parent_labels is not None else None)
            work["landmarks"] = []

        def save_well(well):
            # write_slide_wells records this beside the landmark pixels it shifted by it, and BOTH
            # writers below read that one name for it, so the pixels and the origin they are relative
            # to can never disagree. Deliberately not a .get() with a fallback: a second source for the
            # same number would make a well written without its frame stated silently plausible, and
            # would make the origin unverifiable. A missing record is a loud KeyError instead.
            origin = work["crop_origin"]
            # (1) the lightweight comparison record the Experiment window reads.
            _wv.write_view_record(work, _store.view_path_for(exp, well), well_id=well,
                                  capture_id=cap, origin=origin)
            exp.ensure_well(well).view_path = _store.view_path_for(exp, well)
            # (2) the FULL session bundle: the coverslip's own openable well, with its segmentation,
            # its cells, a reference to the experiment's kept copy of every capture file, and the
            # slide's landmarks so its calibration is honest.
            if work.get("bf_img") is not None:
                bpath = _store.bundle_path_for(exp, well)
                try:
                    _sb.write_well_bundle(
                        bpath, bf_path=None, shared=shared, bf_filename=bf_name,
                        crop_hw=work["bf_img"].shape[:2],
                        labels=work.get("labels"), cells=work.get("mosaic_cells") or [],
                        landmarks=work.get("landmarks") or [], um_per_px=work.get("um_per_px"),
                        # The slide's landmark fit as a MEASUREMENT, which survives a committed slide's
                        # stood-down registration and is what every cell area in this well is reported
                        # through (raman.imaging.image_scale.fit_scale).
                        fit_um_per_px=work.get("fit_um_per_px"),
                        crop_origin=origin,
                        seg_params=work.get("seg_params"), fl_channels=fl_channels,
                        readout_flatfield=readout_ff, acquisition=acquisition,
                        # The well's own circle (moved into its frame by the bundle) and the slide's
                        # MEASUREMENT scale, so Remove Debris inside the opened well has a wall to
                        # measure darkness from and converts its µm² cutoff at the slide's scale.
                        well_id=well, well_circle=(shapes or {}).get(well),
                        image_um_per_px=work.get("image_um_per_px"),
                        image_um_per_px_source=work.get("image_um_per_px_source"),
                        imaging=imaging, well_diameter_mm=well_mm)
                    _h = exp.ensure_well(well)
                    _h.bundle_path = bpath
                    _h.has_spectra = False           # segmented + imaged, but no Raman collected yet
                    _h.bundle_stamp = _store._stamp(bpath)   # ...a fact about THIS file, so stamped
                    _h.status = _exp_mod.well_status(_h)
                except Exception as exc:
                    _logger.exception("could not write the full bundle for slide well %s", well)
                    failed[well] = str(exc)

        failed = {}
        from raman.imaging import image_scale as _iscale_wells
        report = _cs.write_slide_wells(work, regions=regions, shapes=shapes, parent_cells=cells,
                                       seg_params=(st.get("seg_params") or {}),
                                       landmarks=(st.get("landmarks") or []),
                                       um_per_px=st.get("um_per_px"),
                                       # The slide's fitted SCALE: not the same as its registration on a
                                       # committed slide, and the number every cut well's areas use.
                                       fit_um_per_px=_iscale_wells.fit_scale(st),
                                       # The MEASUREMENT scale beside the REGISTRATION one: this slide
                                       # has no fiducials, so the objective pick or the file's own
                                       # metadata is the only scale each well's cell areas will have.
                                       image_um_per_px=st.get("image_um_per_px"),
                                       image_um_per_px_source=st.get("image_um_per_px_source"),
                                       materialize=materialize, wells=sorted(todo),
                                       compute_readouts=lambda: None, save_well=save_well)
        for well in failed:                        # a well whose bundle failed is NOT saved
            report["by_well"].pop(well, None)
        if failed:
            report["failed"] = failed
        if left:
            report["left_as_they_were"] = left
        try:
            report.update(_cap_scale.scale_disagreement_report(exp))   # the capture's measured px size
            _store.write_index(exp)
        except Exception as exc:
            _logger.exception("could not write the experiment index after saving slide wells")
            report["index_error"] = str(exc)
        return report

    try:                                          # hand the Targeting window a way to reach the experiment
        targeting_window._targeting_shared["commit_slide_regions"] = commit_slide_regions
        targeting_window._targeting_shared["save_slide_wells"] = save_slide_wells
        targeting_window._targeting_shared["get_experiment"] = _get_experiment
        targeting_window._targeting_shared["well_filed"] = _on_well_filed
        targeting_window._targeting_shared.update(session_saved=_on_session_saved, session_opened=_on_session_opened)
    except (AttributeError, TypeError):           # a test double without the shared bus
        _logger.debug("slide-regions callbacks not registered (no targeting_shared)", exc_info=True)

    return SimpleNamespace(switch=switch, build_widget=build_widget, on_open_well=_on_open_well,
                           get_experiment=_get_experiment, new_experiment=new_experiment_folder,
                           open_experiment=open_experiment_folder, open_session=open_session_file,
                           default_location=default_location,
                           save_experiment=save_experiment,
                           save_experiment_as=save_experiment_as,
                           experiment_folder=lambda: _holder["folder"],
                           targeting_window=targeting_window, explore_window=explore_window,
                           commit_slide_regions=commit_slide_regions,
                           save_slide_wells=save_slide_wells, release_well=release_well,
                           follow_selection=follow_selection, open_slide=_on_open_slide,
                           offer_an_experiment=offer_an_experiment, forget_selection=lambda: _holder.update(selected=None))


def _build_file_menu(file_menu):
    """Style the File menu and hide napari's own entries. Adds nothing itself.

    Every OTHER File entry is hidden — this workflow does not need napari's layer / IO / screenshot
    actions. Entries are HIDDEN rather than removed so napari's internals and keyboard shortcuts stay
    intact, and the prune re-runs on ``aboutToShow`` in case napari repopulates the menu.

    **The File menu is two entries from 2026-07-28 (operator decision) — "Save As" and "Open
    Experiment", both acting on the EXPERIMENT FOLDER — and, from 2026-10-19, the Open Recent submenu; from
    2026-10-20 "New Experiment" comes first.** All of them are added by :func:`_wire_experiment_file_actions`, which runs later in ``main()`` once the
    experiment controller exists — this function is called before that and so has nothing left to add. It still
    runs first because the prune and the frame styling must be installed on the menu regardless, and
    the visible-action set it returns is what the later entries register into.

    **Sessions moved off this menu, they did not go away.** A session ``.zip`` is saved by the
    toolbar's floppy button (Ctrl+S, see :func:`_install_save_button`) and opened, since 2026-10-10,
    by File ▸ Open Experiment, which lists bundles beside experiments. Both routes must
    exist: the Targeting Setup drop widget takes images only, and every ``.zip`` saved before
    experiments existed is such a bundle. An earlier pass deleted the menu entry without providing the
    replacement and made those files unopenable; the open entry (2026-10-10) is the replacement.

    Returns the set of actions that stay visible — empty on return, filled by the caller once the
    experiment actions exist. The prune closure re-reads the set on every show, so those late
    additions survive. When napari gave us no File menu there is nothing to prune and the returned set
    is simply unused (``_wire_experiment_file_actions`` falls back to the menubar itself).

    Module scope so ``main()`` stays under the CI function-length ceiling.
    """
    session_acts = set()
    if file_menu is None:
        return session_acts

    # Square corners + a little wider. A stylesheet makes Qt draw the menu frame itself (square
    # border), and min-width widens it.
    file_menu.setStyleSheet(
        "QMenu { border: 1px solid #9a9a9a; border-radius: 0px;"
        " min-width: 200px; }"
        "QMenu::item { padding: 6px 28px; }"
    )

    def _prune_file_menu():
        for act in file_menu.actions():
            act.setVisible(act in session_acts)
        _square_menu_corners(file_menu)

    _prune_file_menu()
    try:
        file_menu.aboutToShow.connect(_prune_file_menu)
    except Exception:
        _logger.debug("file menu prune-on-show signal connect", exc_info=True)
    return session_acts


#: Characters a folder name cannot contain on Windows. An experiment is named by the operator and
#: becomes a directory, so the name is sanitised rather than handed to the filesystem verbatim.
_UNSAFE_NAME_CHARS = '<>:"/\\|?*'
#: Suffix marking an experiment folder. A plain suffix (not a real archive) — the folder must stay
#: browsable so a well bundle can be copied out of it with no special tooling.
EXPERIMENT_SUFFIX = ".rexp"


def _make_session_toolbar_ops(open_targeting_setup_window, session_ops, *, targeting_shared=None,
                              controller=None):
    """The two session WRITE handlers behind the menubar's corner buttons: ``(save, save_as)``.

    BOTH exist, and the difference between them is the point. The floppy (and Ctrl+S) saves everything
    that has a place to go and NEVER asks — see :mod:`raman.app.floppy_save` for what it saves in each
    case. Save As always prompts for a session file name, so a session can be kept, renamed, or forked
    before an edit, without overwriting the original. The 2026-07-28 File menu rewrite deleted
    ``_menu_save_session``, which was the only caller of ``targeting_session._save_session(save_as=True)``,
    and gave the operator no replacement: from then until this was restored, a named session ``.zip`` —
    a lab data record — could only be overwritten.

    Until 2026-09-22 the floppy asked which well of the experiment had just been imaged whenever a bright
    field was loaded, including over a whole slide whose wells were already named — where answering
    would have filed the slide as one well. It no longer asks anything (floppy_save).

    Module scope, taking main()'s captures as parameters, because ``main()`` is at the CI
    function-length ceiling.
    """
    def _save():
        from raman.app import floppy_save as _fs
        return _fs.guarded_save(controller=controller, targeting_shared=targeting_shared,
                                session_ops=session_ops,
                                open_targeting_setup_window=open_targeting_setup_window)

    def _save_as():
        """Ctrl+Shift+S — a session under a typed name, THROUGH the same offer as the floppy.

        Herb, 2026-10-10: a save goes into an experiment. Once the floppy's "Save Without an Experiment"
        button went, this was the last operator route that still wrote a loose bundle — and the quietest
        one, since it has no icon. So with no experiment open it offers one (created, the image is filed in
        it and this press is done; cancelled, nothing is written). Inside an experiment it is unchanged:
        naming a copy of a session is how a lab data record is forked before an edit.
        """
        from raman.app import work_in_an_experiment as _wie
        folder = getattr(controller, "experiment_folder", None)
        state = (targeting_shared or {}).get("state") or {}
        if not (callable(folder) and folder()) and _wie.save_offer_applies(state):
            offer = getattr(controller, "offer_an_experiment", None)
            if callable(offer):
                answer = offer(for_save=True)
                if answer == _wie.DECLINED:
                    _wie.say(getattr(controller, "targeting_window", None), _wie.SAVE_DECLINED)
                if answer != _wie.STANDALONE:
                    # CREATED filed the image through the floppy; DECLINED wrote nothing. Either way this
                    # press is over — STANDALONE is the headless answer, and falls through to the save.
                    return
        open_targeting_setup_window()
        op = session_ops.get("save")
        if op:
            op(save_as=True)

    return _save, _save_as


#: Modes that render the ACTIVE well's data. Switching to one of these must land on whichever well the
#: operator selected on the plate — otherwise they are looking at one well while believing they are in
#: another, and anything they load goes to the wrong place.
_WELL_BOUND_MODES = ("Targeting Setup", "Explore", "Results")


def _experiment_folder_name(name: str) -> str:
    """A safe folder name for an experiment called ``name``."""
    cleaned = "".join(("_" if ch in _UNSAFE_NAME_CHARS else ch) for ch in str(name)).strip(" .")
    return f"{cleaned or 'Experiment'}{EXPERIMENT_SUFFIX}"


def _folder_stem(folder) -> str:
    """``…/Doxo.rexp`` -> ``Doxo``; a folder without the suffix (``Doxo.rexp - Copy``) stays itself;
    no folder -> ``""``."""
    if not folder:
        return ""
    base = _os.path.basename(_os.path.normpath(str(folder)))
    return base[:-len(EXPERIMENT_SUFFIX)] if base.lower().endswith(EXPERIMENT_SUFFIX) else base


def _shown_experiment_name(name, folder):
    """How the title and the save status NAME an experiment: its stored name, plus its folder in
    brackets when that folder is not the one the name would be saved as (:func:`_experiment_folder_name`)
    — a copy made in Windows Explorer, a renamed folder, a Plate Name rename. Otherwise such a copy reads
    exactly like its original (Herb, 2026-10-19). Display only: experiment.json keeps the stored name."""
    if not name or not folder:
        return name
    base = _os.path.basename(_os.path.normpath(str(folder)))
    return name if base == _experiment_folder_name(name) else f"{name} ({base})"


#: The File menu, in order, exactly as the operator decided it on 2026-07-28. Save As acts on the
#: EXPERIMENT FOLDER; the open entry takes either an experiment folder or a session bundle since
#: 2026-10-10 — Herb could not find a 1.03 GB session he had saved, because a folder picker cannot show a
#: file (:mod:`raman.app.open_target`). Session SAVING lives on the toolbar (``_install_save_button``).
#: The open entry, by NAME (2026-10-20): the harness and tests look it up, and an entry added in front must
#: not silently repoint it. Herb, 2026-10-20: experiments and sessions are both called experiments, so the
#: entry that opens either kind is "Open Experiment".
OPEN_ENTRY = "Open Experiment"
#: File ▸ New Experiment (Herb, 2026-10-20): first, because once an experiment is open Save As copies it, and
#: there was no other way to start afresh. No shortcut: napari 0.7 binds Ctrl+N to its own New Image from
#: Clipboard, and the design says to ship without one rather than collide.
NEW_ENTRY = "New Experiment"
FILE_MENU_ENTRIES = (NEW_ENTRY, "Save As", OPEN_ENTRY)
#: File ▸ Open Recent: a SUBMENU after the entries above (2026-10-19), deliberately not in
#: FILE_MENU_ENTRIES, which is zipped with one handler per entry and asserted at boot.
OPEN_RECENT_MENU = "Open Recent"
#: Every File-menu route an app sentence may send the operator to.
FILE_MENU_ROUTES = FILE_MENU_ENTRIES + (OPEN_RECENT_MENU,)


def _wire_experiment_file_actions(file_menu, menubar, session_acts, controller, owner=None, router=None):
    """Add the whole File menu: ▸ New Experiment, ▸ Save As, ▸ Open Experiment, and the ▸ Open Recent
    submenu. Nothing else goes on it.

    Called AFTER the experiment controller is built, because the entries need it and it cannot exist
    when ``_build_file_menu`` runs. The actions are appended then registered with the prune set, which
    the menu's ``aboutToShow`` handler re-reads, so they survive napari repopulating the menu.

    **One-click Open and Open Recent, decided 2026-10-19.** Herb: "I want to be able to select one folder
    and the data is loaded." Open is the app's own window (:mod:`raman.app.open_picker`), where an
    experiment is one item; everything after the pick is :func:`_open_resolved`, which Open Recent shares.
    Open Recent is a submenu, not an entry, so it is not in FILE_MENU_ENTRIES (which is zipped with one
    handler each); Ctrl+Shift+O, the shortcut that opened a bundle, was removed the same day.

    **Two entries, decided 2026-07-28.** "Save Experiment" is gone and stays gone — every
    Experiment-tab edit calls the controller's ``on_dirty``, which rewrites the index immediately, so
    the entry only ever confirmed a write that had already happened. "New Experiment" went too, because
    **Save As absorbed it**: creating an experiment is what Save As does when none is open. That is not a
    detail — if Save As did not create, the app could open an experiment folder and never make one, on the
    very page it launches onto.

    **New Experiment is back, 2026-10-20 (Herb), as its own route** (:func:`_start_new_experiment`): once an
    experiment is open Save As copies it, and there was no way to start a fresh one short of restarting the
    app. It settles the open work, names the new experiment, then closes the old one and shows the new
    plate. It is the first entry; its handler is looked up as a module global when pressed, so a test can
    replace the route. The return value stays the two handlers it always was (Save As, open): seventeen
    callers unpack exactly two.

    An experiment is a FOLDER (index + per-well bundles), so Save As asks ONE save-file question — the
    typed name IS the folder — starting in the directory where session bundles already live, which is
    where the operator looks for their data. What happens to the folder afterwards (create, or copy
    the open one) is :func:`_make_experiment_controller`'s ``save_experiment_as``; this layer only
    asks the question and reports the answer.

    **One prompt, deliberately.** The first cut asked for a name via ``dialogs.text_input`` and then a
    directory, which shipped two bugs in one line: ``text_input`` returns ``(text, ok)`` — a TUPLE —
    so a Cancel returned ``("", False)``, which is truthy and sailed straight past the falsiness
    check, and the tuple then travelled into ``Experiment.name`` where the panel's ``QLabel(name)``
    raised. A save-file prompt has neither failure mode.

    Kept at module scope so wiring it into ``main()`` costs one line — ``main()`` is at the CI
    function-length ceiling.
    """
    from raman.app import dialogs

    def _start_dir():
        """Where session bundles live, so experiments land beside them. Empty (Qt's default) when the
        controller cannot say yet — the targeting window may not be built."""
        getter = getattr(controller, "default_location", None)
        try:
            return str(getter() or "") if callable(getter) else ""
        except Exception:
            _logger.debug("could not resolve the default experiment location", exc_info=True)
            return ""

    def _suggested_name():
        """The open experiment's FOLDER name (else its name, as a folder name), so Save As offers
        something recognisable. The folder, not the stored name, since 2026-10-19: a copy made in
        Windows Explorer keeps the original's name, so offering it offered the ORIGINAL's folder and
        was refused beside it. Falls back to ``Experiment.rexp`` — including on a cold start, where
        there is nothing to suggest and that is the right default."""
        try:
            getter = getattr(controller, "get_experiment", None)
            exp = getter() if callable(getter) else None
            return _experiment_folder_name(_folder_stem(getattr(exp, "folder", None))
                                           or getattr(exp, "name", "") or "Experiment")
        except Exception:
            _logger.debug("could not resolve the current experiment name", exc_info=True)
            return f"Experiment{EXPERIMENT_SUFFIX}"

    def _save_as():
        # The one folder question, shared with the offer to create an experiment (2026-10-02). The folder
        # stem IS the name — always a str, and always what the operator typed.
        from raman.app.work_in_an_experiment import ask_experiment_folder
        picked = ask_experiment_folder(owner, start_dir=_start_dir(), suggested=_suggested_name(),
                                       suffix=EXPERIMENT_SUFFIX)
        if not picked:
            return
        folder, name = picked
        try:
            status = controller.save_experiment_as(folder, name=name) or {}
        except FileExistsError:
            dialogs.error(owner, f"{folder} already contains an experiment. Open it instead, or "
                                 f"choose a different name.")
        except Exception as exc:
            _logger.exception("could not save the experiment folder")
            dialogs.error(owner, f"Could not save the experiment: {exc}")
        else:
            # The folder now open (the copy, the new one — or still the source after a cancelled copy).
            _record_the_open_experiment()
            # A write that failed reports itself rather than raising, and must not pass for a save.
            if status.get("saved") is False:
                dialogs.error(owner, str(status.get("note")
                                         or "The experiment could not be saved."))
            elif status.get("session") == "refused":
                # The folder was made, the session on screen was NOT put in it. Said here, in front of
                # the operator: returned as a note under saved=True it reached nobody, and the title
                # then read Saved for a folder holding only its index (measured 2026-09-28).
                dialogs.warn(owner, str(status.get("note")
                                        or "The image on screen was not saved into the experiment."))

    def _open_experiment_or_session():
        """The open entry: an experiment FOLDER or a session BUNDLE, picked as ONE item (2026-10-19).

        Herb: "I want to be able to select one folder and the data is loaded." The native open-file dialog
        cannot open a folder, so an experiment was picked through the ``experiment.json`` inside it; the
        app's own window (:mod:`raman.app.open_picker`) returns the folder itself, and old ``.zip`` sessions
        sit beside it as before (2026-10-10). It starts where the last open came from — unless that is on a
        network root, which could stall the window — else in the sessions folder. Everything after the pick
        is :func:`_open_resolved`, shared with File ▸ Open Recent.
        """
        from raman.app import open_target as _ot
        from raman.app import recent_experiments as _rx
        last = _rx.last_folder()
        start = last if last and not _ot.is_network(last) and _os.path.isdir(last) else _start_dir()
        picked = dialogs.get_experiment_or_session(owner, start_dir=start, sessions_dir=_start_dir())
        if picked:
            _open_resolved(picked, controller=controller, owner=owner, router=router)

    def _record_the_open_experiment():
        """Put the experiment now open at the top of Open Recent. Also how an experiment made by the save
        offer (the floppy, Ctrl+Shift+S, a plate click — none of which pass through this menu) gets on the
        list: this runs when the Open Recent menu is about to show and when the app quits."""
        from raman.app import recent_experiments as _rx
        getter = getattr(controller, "experiment_folder", None)
        try:
            folder = getter() if callable(getter) else None
        except Exception:
            folder = None
        if folder:
            _rx.record(folder)

    def _open_recent(path, *_checked):
        """One Open Recent entry was clicked (``triggered`` also hands a ``checked`` flag; it never reaches
        ``path``). A drive or share that is not connected keeps its entry; a folder that is gone from a drive
        that is here is forgotten only if the operator says so; anything else goes the File-menu way."""
        from raman.app import recent_experiments as _rx
        name = _os.path.basename(str(path).rstrip("\\/"))
        try:
            _classify_reaching(path)
        except _NotConnected as exc:
            dialogs.warn(owner, f"{exc} It stays in Open Recent.")
            return
        except FileNotFoundError:
            # No is the default: a different disk mounted at the same letter also reads as "gone".
            if dialogs.confirm(owner, f"{name} is no longer at {_os.path.dirname(str(path))}. Remove it from "
                                      f"Open Recent?", destructive=False, default_no=True):
                _rx.remove(path)
            return
        except ValueError as exc:
            dialogs.error(owner, str(exc))
            return
        _open_resolved(path, controller=controller, owner=owner, router=router)

    def _fill_recent(menu):
        """Rebuild Open Recent from the stored list — labels from the paths alone, no listed folder is
        stat'ed (one on an offline share took 21 s)."""
        import functools
        from raman.app import recent_experiments as _rx
        _record_the_open_experiment()
        menu.clear()
        _square_menu_corners(menu)
        paths = _rx.entries()
        if not paths:
            menu.addAction("(No Recent Experiments)").setEnabled(False)
            return
        for label, path in zip(_rx.menu_labels(paths), paths):
            act = menu.addAction(label, functools.partial(_open_recent, path))
            act.setToolTip(path)
            act.setStatusTip(path)
        menu.addSeparator()
        menu.addAction("Clear List", _rx.clear)

    # Zipped against FILE_MENU_ENTRIES rather than keyed by label, so renaming an entry cannot leave a
    # handler dict keyed on the old string and raise KeyError at wiring time. Order is the contract.
    def _new_experiment_entry():
        """File ▸ New Experiment — the route at module scope (:func:`_start_new_experiment`)."""
        _start_new_experiment(controller=controller, owner=owner, router=router)

    handlers = (_new_experiment_entry, _save_as, _open_experiment_or_session)
    assert len(handlers) == len(FILE_MENU_ENTRIES), "a File entry has no handler"
    target = file_menu if file_menu is not None else menubar
    if target is not None:
        acts = tuple(target.addAction(text, fn)
                     for text, fn in zip(FILE_MENU_ENTRIES, handlers))
        if file_menu is not None and session_acts is not None:
            session_acts.update(acts)             # so the prune-on-show keeps them visible
    if file_menu is not None:
        # File ▸ Open Recent (2026-10-19): its own submenu, after the entries; skipped in the menubar
        # fallback, which has no menu to hang it on. Its menuAction joins the prune set or the File menu's
        # show-time cleanup would hide it.
        recent = file_menu.addMenu(OPEN_RECENT_MENU)
        if session_acts is not None:
            session_acts.add(recent.menuAction())
        set_tips = getattr(recent, "setToolTipsVisible", None)
        if callable(set_tips):
            set_tips(True)
        recent.aboutToShow.connect(lambda: _fill_recent(recent))
        try:
            from qtpy.QtWidgets import QApplication, QMenu
            app = QApplication.instance()
            if app is not None and isinstance(file_menu, QMenu):
                app.aboutToQuit.connect(_record_the_open_experiment)
        except Exception:
            _logger.debug("Open Recent will not record the open experiment at quit", exc_info=True)
    return _save_as, _open_experiment_or_session


def _make_ml_controller(*, show_central_override, set_active_mode_style, explore_source,
                        targeting_bridge, cfg, label_css):
    """Assemble the Machine Learning mode controller — its own top-level central-swap window, to the
    right of Results. Mirrors ``_make_experiment_controller`` so wiring it into ``main()`` costs only a
    compact construction + one ModeSpec/styler/register line each (``main()`` is at the CI
    function-length ceiling).

    The ML panel is REBUILT on each switch (like the Experiment tab), reading the run history from the
    session state (``ml_runs``) on build — so a session's saved leaderboard re-appears, and a freshly
    loaded session is reflected. The persistent state is the leaderboard/registry, which lives in
    ``ml_runs`` (not the widget); the transient preview plots reset on switch, which is fine. It reads
    spectra lazily via the Explore source at run time, so building before any session is loaded is
    fine — the panel renders its layout with no data."""
    from types import SimpleNamespace
    from raman.analysis.ml_panel import build_ml_widget

    def build_widget():
        return build_ml_widget(None, _explore_source=explore_source, _targeting_bridge=targeting_bridge,
                               cfg=cfg, _label_css=label_css)

    _built = {}                                    # the widget built last time; destroyed on rebuild

    def switch():
        # rebuild → reads the current session's ml_runs; the previous one is destroyed, not stashed
        _show_and_dispose(show_central_override, _built, build_widget())
        set_active_mode_style("Machine Learning")

    return SimpleNamespace(switch=switch, build_widget=build_widget)


def _make_zoom_figure_controller(*, show_central_override, set_active_mode_style, get_experiment,
                                 experiment_folder, owner, cfg, router=None, menubar=None, exit_controller=None):
    """Assemble the Zoom Figure mode controller: a full-window mode to the right of Machine Learning, not bound
    to a well (design section 7.1), so clicking it never swaps wells or asks anything.

    Help's lifetime, not Machine Learning's: built on the first visit and re-shown after that, because a figure
    holds loaded images and hand-placed boxes. The import is lazy so the panel stays out of the boot path. A
    build that fails says so through ``dialogs.error``, since ``_safe_switch_mode`` only logs, and raises on, so
    the router does not record a tab that never appeared.

    ``get_experiment`` is to be called only when ``experiment_folder()`` is not None: with no folder it builds a
    plate that was never saved. Nothing asks which well is selected yet: saved wells arrive with Delivery 3.

    **The floppy, Ctrl+S and Ctrl+Shift+S are wrapped here,** so ``main()`` gains no line (spec 7.11): on this tab they save the
    figure and never the well, and anywhere else the well and never the figure. Only what ``_install_save_button`` is handed goes
    through :func:`routed_saves`. The shared bus keeps the real floppy, because the well's close question and the well swap press
    it to save a well, and on this tab a routed one would save the figure and leave the well as it was. ``exit_controller`` gets
    ``zoom_figure_unsaved``, ``zoom_figure_moves_not_done`` and ``zoom_figure_save``, which ``exit_guard`` asks first."""
    from types import SimpleNamespace
    held = {"widget": None}

    def floppy_says(tip):
        button = getattr(menubar, "_save_button", None)
        if button is not None:
            button.setToolTip(tip)

    def switch():
        if held["widget"] is None:
            try:
                from qtpy.QtCore import QCoreApplication
                from raman.app.zoom_figure_panel import build_zoom_figure_panel
                held["widget"] = build_zoom_figure_panel(get_experiment=get_experiment,
                                                         experiment_folder=experiment_folder,
                                                         selected_well=lambda: None, owner=owner, cfg=cfg)
                app = QCoreApplication.instance()
                if app is not None:
                    app.aboutToQuit.connect(held["widget"].files.end_of_run)
            except Exception as exc:
                from raman.app import dialogs
                dialogs.error(owner, f"The Zoom Figure Tab Could Not Be Built: {exc}")
                raise
        held["widget"].refresh_from_app()
        show_central_override(held["widget"])
        set_active_mode_style("Zoom Figure")
        floppy_says(_SAVE_BUTTON_TIP_ON_THE_FIGURE)

    def leaving(name):
        """Runs after the hook that can veto a switch, so a switch that was refused leaves the tooltip as it was."""
        if name != "Zoom Figure":
            floppy_says(_SAVE_BUTTON_TIP)

    def routed_saves(on_save, on_save_as):
        """``(save, save_as)`` for the floppy and its shortcuts: the figure's on this tab, and the given ones anywhere else."""
        def routed(figure_verb, well_verb):
            def press():
                panel = held["widget"]
                if panel is not None and router is not None and router.current == "Zoom Figure":
                    return getattr(panel, figure_verb)()
                return well_verb()
            return press
        return routed("save_project", on_save), routed("save_project_as", on_save_as)

    def save_before_closing():
        """The figure's Save, from the close question, on whichever tab that was asked. The panel's line about a save that did
        not land may be out of sight there, so it is said in a box as well. A cancelled picker has nothing to say."""
        panel = held["widget"]
        if panel.save_project():
            return True
        if panel.files.not_saved_because:
            from raman.app import dialogs
            dialogs.warn(owner, f"{panel.files.not_saved_because} The Window Was Not Closed.")
        return False

    if router is not None:
        router.add_pre_switch(leaving)
    if exit_controller is not None:
        exit_controller.zoom_figure_unsaved = lambda: held["widget"] is not None and held["widget"].files.unsaved_at_the_close()
        exit_controller.zoom_figure_moves_not_done = lambda: held["widget"] is not None and held["widget"].check.has_moves()
        exit_controller.zoom_figure_save = save_before_closing
    return SimpleNamespace(switch=switch, held=held, routed_saves=routed_saves)


def _quiesce_background_work():
    """Stop and WAIT for in-flight background tasks, after the event loop has returned.

    napari used to provide this for the segmentation worker: it wires ``aboutToQuit`` to superqt's
    ``await_workers``, which quits every worker and then blocks on ``QThreadPool.waitForDone(-1)``.
    Segmentation no longer runs there — it goes through ``qt_worker.run_task``, whose thread is a
    daemon that nothing joins — so without this the interpreter could begin finalising while a
    Cellpose/CUDA call was still executing on it, which is its own class of fatal error.

    Bounded inside ``await_live_tasks``; never raises, because failing to exit cleanly must not
    become failing to exit.
    """
    try:
        _await_live_tasks()
    except Exception:
        _logger.debug("waiting for background tasks at exit", exc_info=True)


#: The mode the app opens on, and the one it falls back to if that mode cannot be entered.
_STARTUP_MODE = "Experiment"
_STARTUP_FALLBACK_MODE = "Targeting Setup"

#: Returned by ``getattr(router, "current", …)`` when the router does not track a current mode at all
#: (a stand-in in a test). Distinct from ``None``, which a REAL router reports before its first
#: successful switch — and which is exactly what a vetoed first switch leaves behind.
_CURRENT_UNKNOWN = object()


def _switched_to(mode_router, name) -> bool:
    """``mode_router.switch(name)``, reporting whether the mode was actually ENTERED.

    ``ModeRouter.switch`` returns **silently** when a pre-switch hook returns ``False``: the veto is
    the hook's whole purpose, so it is not an error and nothing is raised, and the mode's ``enter()``
    simply never runs (``app_shell.ModeRouter.switch``). A caller that reads "did not raise" as
    "landed" therefore reports a screen the operator never got — and at startup that means skipping
    the fallback and leaving napari's bare canvas up while claiming success.

    ``current`` is assigned only after ``enter()`` returns, so it is the veto's one observable. A
    router that does not expose ``current`` at all cannot be interrogated, and then "did not raise" is
    the best answer available.
    """
    mode_router.switch(name)
    current = getattr(mode_router, "current", _CURRENT_UNKNOWN)
    return current is _CURRENT_UNKNOWN or current == name


def _land_on_startup_mode(mode_router, build_targeting_setup):
    """Show the Experiment plate as the app's first screen. Returns the mode actually entered.

    **Why the plate and not Targeting Setup** (changed 2026-07-28, operator request): the plate is the
    front door. Targeting Setup configures ONE well, so opening on it showed a well's panel before any
    well had been chosen — with no experiment open that well is an implicit "A1" nobody picked, and
    anything loaded into it lands there.

    **Targeting Setup is still BUILT first, and deliberately not shown.** Its ``open()`` is what
    creates the shared ``AppState`` and publishes it (``targeting_shared["state"]``, the
    unsaved-changes hook, the window-title refresher). The Experiment page reads that SAME state: it
    is where typed plate parameters are held while no experiment folder is open, and where the window
    title gets the experiment/well names from. Land on Experiment without building it and
    ``_make_experiment_controller._state()`` returns ``None``, so parameters typed before the
    operator's first visit to Targeting Setup are silently dropped, and ``_settle_launch_state`` has
    no state to settle (the title then reads napari's default). Building is not showing — the swap
    below decides what is central — and the main window is still hidden at this point in ``main()``,
    so nothing about the two-step reaches the screen.

    A fresh launch with **no experiment open** is a legitimate first screen, not an empty one: with no
    session path and no experiment folder the controller derives a brand-new in-memory ``Experiment``
    and the page draws the full 24-well grid with every well un-acquired (Open disabled).

    Nothing else calls ``switch`` during startup — opening a session from the File menu (which lands
    on Targeting Setup) is an operator action long after this — so landing here
    cannot override a restore that should have gone elsewhere.

    Never fatal: a startup that cannot reach the plate falls back to Targeting Setup rather than
    leaving napari's bare canvas as the first thing the operator sees. **Two ways the plate can fail
    to open, and both take the fallback**: the switch raises, or a pre-switch hook VETOES it — which
    raises nothing at all (see :func:`_switched_to`). No hook vetoes at startup today — at launch no
    experiment folder is open and nothing is selected but, at most, the derived plate's own read-out of
    the session on screen, which ``follow_selection`` lets through without an offer — but the contract
    this helper advertises is that it always lands somewhere, and "the router returned" does not
    establish that.
    """
    try:
        build_targeting_setup()          # build only; publishes the shared state the plate reads
        if _switched_to(mode_router, _STARTUP_MODE):
            return _STARTUP_MODE
        _logger.warning("[startup] the switch to %s was vetoed by a pre-switch hook; falling back "
                        "to %s", _STARTUP_MODE, _STARTUP_FALLBACK_MODE)
    except Exception as exc:
        _logger.warning("[startup] could not open %s: %s", _STARTUP_MODE, exc)
    try:
        if _switched_to(mode_router, _STARTUP_FALLBACK_MODE):
            return _STARTUP_FALLBACK_MODE
        _logger.warning("[startup] the switch to %s was vetoed too", _STARTUP_FALLBACK_MODE)
    except Exception as exc:
        _logger.warning("[startup] could not open %s either: %s", _STARTUP_FALLBACK_MODE, exc)
    return None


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
    cfg = app_config.load_config(cfg_path)   # D1b: UTF-8 read + fail-fast validation (was yaml.safe_load)
    paths = resolve_paths(cfg, root)

    # ---- App identity (BEFORE the first window) ------------------------------
    # Windows groups taskbar buttons by AppUserModelID and shows THAT identity's
    # icon. It must be set before the process creates its first top-level window
    # (the splash below, then napari's window) — otherwise the taskbar has
    # already grouped the process under python.exe and shows the generic Python
    # icon. So set it first, before the QApplication + splash are created.
    _icon_path = str(Path(__file__).resolve().parents[3] / "raman_icon.ico")   # src/raman/app/<mod> -> repo root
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
        from qtpy.QtWidgets import QApplication as _SQApp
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
        from raman.app import wheel_guard as _wg   # scroll a panel without changing value widgets
        _wg.install(_sapp)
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
            _splash = _build_splash(_sapp, _icon_path)   # app-styled; progress driven by _t_mark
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
    _harden_global_threadpool()   # no pooled thread may outlive a job; see qt_worker for the crash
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
        _icon_path = _os_ic.path.join(   # 4 dirs up: app, raman, src, repo
            _os_ic.path.dirname(_os_ic.path.dirname(_os_ic.path.dirname(_os_ic.path.dirname(_os_ic.path.abspath(__file__))))),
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
    # Force a full repaint whenever the window is re-activated or its state changes
    # (monitor sleep/wake, minimize→restore, session lock/unlock, DPI change) — Windows
    # can otherwise leave stale backing-store pixels (ghosted / doubled panels). Keep the
    # returned Qt objects alive for the app's lifetime (unparented timers/filters would
    # otherwise be garbage-collected and stop firing). See _install_repaint_handlers.
    _repaint_keepalive = _install_repaint_handlers(viewer)

    # ---- Shared Qt / pyqtgraph imports + plot theme (hoisted out of the removed Setup
    # body; consumed by the live Results/Targeting analysis builders below) ----
    import pyqtgraph as pg
    from qtpy.QtCore import Qt, QSize, QTimer, QObject, QEvent
    from qtpy.QtGui import QFont
    from qtpy.QtWidgets import QLabel   # the only top-level QtWidgets class main() still uses (line ~1051);
    # the rest of this block went dead — QWidget/QVBoxLayout when B2.4 deleted _wrap_analysis_panel, and
    # QHBoxLayout/QPushButton/QDoubleSpinBox/QApplication/QScrollArea/QSpinBox/QCheckBox earlier when E13 moved
    # the panel builders + splash/app setup to their own modules / local aliased imports (verified 0 AST Load-uses).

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

    from raman.app.scatter_selection import apply_selection_to_scatter as _apply_selection_to_scatter   # Track B/B2.3

    # ----- Embedding cache (UMAP/t-SNE coords saved to disk) -------------
    # Background embedding precompute + the shared embedding-cache accessors,
    # lifted to embedding_runner.EmbeddingPrecompute (D5 — keeps main() under the
    # CI function-length ceiling). results_cache_path is passed as a GETTER because
    # _results_embcache_path is a closure defined later in main() (late binding).
    from raman.analysis.embedding_runner import EmbeddingPrecompute as _EmbPre
    _emb = _EmbPre(_embedding_cache_path, lambda: _results_embcache_path)

    # ----- Clustering overlay (HDBSCAN / K-means on any embedding) -------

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

    def _build_help_widget():
        from raman.analysis import help_panel as _panel   # extracted (roadmap E13-B); thin delegator
        return _panel.build_help_widget()

    def _set_active_mode_style(active):
        """Thin delegator to ModeStyler (roadmap E14). setFont(bold) is unreliable on QMenuBar, so the
        active mode is marked by prefixing a ● bullet to its label (the ``&`` preserves the Alt
        accelerator). The styler is built once the seven mode actions exist (just below); this closure
        resolves it at call time."""
        return _mode_styler.set_active(active)

    # E14 foundation: the central-widget swap machinery is now the CentralWidgetSwapper class
    # (src/central_swapper.py) — a verbatim lift, injected with the app's single live QMainWindow so it
    # is unit-testable offscreen (see test_central_swapper.py, 17 characterization cases). main() keeps
    # thin _show_central_override / _restore_napari_central delegators so every mode-switch call site is
    # unchanged. Entering a full-window mode (Targeting Setup / Explore / Results / Help) swaps napari's
    # canvas out for that mode's panel and stashes the canvas under a hidden holder (so it is never a
    # parentless top-level that ghosts on re-expose); switching back restores it.
    from raman.app import central_swapper as _cs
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

    # Targeting Setup · Explore · Results, built from a declarative spec list
    # (mode_wiring.build_mode_actions) so a new central-swap mode is ONE ModeSpec. Each
    # enter dispatches through _safe_switch_mode / _mode_router (late-bound below, exactly
    # as the prior explicit connects did) — behaviourally identical wiring.
    from raman.app.mode_wiring import build_mode_actions, ModeSpec
    _mode_handle = build_mode_actions(_menubar, [
        ModeSpec("Experiment", "&Experiment", lambda: _safe_switch_mode(_mode_router, "Experiment")),
        ModeSpec("Targeting Setup", "&Targeting Setup", lambda: _safe_switch_mode(_mode_router, "Targeting Setup")),
        ModeSpec("Explore", "&Explore", lambda: _safe_switch_mode(_mode_router, "Explore")),
        ModeSpec("Results", "&Results", lambda: _safe_switch_mode(_mode_router, "Results")),
        ModeSpec("Machine Learning", "&Machine Learning", lambda: _safe_switch_mode(_mode_router, "Machine Learning")),
        ModeSpec("Zoom Figure", "&Zoom Figure", lambda: _safe_switch_mode(_mode_router, "Zoom Figure")),
    ], after_action=_after_file_action)
    _targeting_setup_action = _mode_handle.actions["Targeting Setup"]
    _explore_action = _mode_handle.actions["Explore"]
    _results_action = _mode_handle.actions["Results"]
    # Help is also a full-window mode; created here so the active-mode styler can
    # reference it. Inserted into the menubar (where napari's Help menu sits) and
    # wired to _switch_to_help further below.
    _help_action = QAction("&Help", _menubar)

    # E14: the active-mode menubar styling is now ModeStyler (src/app_shell.py); the
    # _set_active_mode_style closure above delegates to it. Built here, once the seven mode actions exist.
    from raman.app import app_shell as _ash
    _mode_styler = _ash.ModeStyler([
        ("Experiment", _mode_handle.actions["Experiment"], "&Experiment"),
        ("Targeting Setup", _targeting_setup_action, "&Targeting Setup"),
        ("Explore", _explore_action, "&Explore"),
        ("Results", _results_action, "&Results"),
        ("Machine Learning", _mode_handle.actions["Machine Learning"], "&Machine Learning"),
        ("Zoom Figure", _mode_handle.actions["Zoom Figure"], "&Zoom Figure"),
        ("Help", _help_action, "&Help"),
    ])

    # Pre-warm the analysis imports (scikit-learn) in a background thread at
    # startup. The first time these are imported, Python does a few seconds of
    # work; doing it lazily during the first switch to Analysis / Results froze
    # the UI mid-build and flashed a brief stray window. Warming the import
    # cache now means the first build is instant and there's no flash. Daemon
    # thread so it never blocks shutdown; failures are harmless (the builders
    # still import lazily as a fallback).
    # Intentional exception to the unified qt_worker.run_task scheme: pure fire-and-forget with no
    # result, progress, cancel, or main-thread callback — a Task would add only ceremony here.
    import threading as _threading

    try:
        _threading.Thread(target=_prewarm_analysis_imports, daemon=True).start()
    except Exception as _exc:
        _logger.debug(f"[analysis] import pre-warm skipped: {_exc}")

    # Provisional bullet on the mode we intend to land on; the startup switch re-asserts it (or the
    # fallback's) once the switch fns — which depend on the panel builders — are defined further below.
    _set_active_mode_style(_STARTUP_MODE)

    # Session save/load live on the menubar's corner buttons (the File menu is two experiment-folder
    # entries). The actual handlers are defined when the Targeting Setup panel is first built and
    # registered here; the wrappers below ensure the panel exists, then invoke them.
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
    from raman.app import bridges as _bridges
    _explore_source = _bridges.ExploreDataSource(_explore_ops)
    _targeting_bridge = _bridges.TargetingBridge(_targeting_shared)

    # Results/Analysis panel controller (roadmap E13; the builder closures + AnalysisPanel construction
    # were lifted to module-level _make_analysis_panel_controller to keep main() under the CI length
    # ceiling). Built HERE — after its bridge deps exist — since the closures capture them by reference
    # and only fire when Results opens. `_make_analysis_panel` stays a thin delegator so both call
    # sites (results panel populate + the ops dict) are unchanged.
    _analysis_panel = _make_analysis_panel_controller(
        _explore_source=_explore_source, _targeting_bridge=_targeting_bridge,
        _targeting_shared=_targeting_shared, cfg=cfg, _label_css=_label_css, _emb=_emb,
        _cluster_palette=_cluster_palette, _tick_font=_tick_font,
        _apply_selection_to_scatter=_apply_selection_to_scatter)

    def _make_analysis_panel(ctx=None, parent=None):
        """Thin delegator to the extracted AnalysisPanel controller (roadmap E13)."""
        return _analysis_panel.build(ctx, parent)

    # The frame styling + the prune-on-show that hides napari's own File actions. Adds no entries of
    # its own — its entries (two, and the Open Recent submenu) act on the experiment folder, added by
    # _wire_experiment_file_actions once the controller exists. Returns the visible-action set they
    # register into.
    _session_acts = _build_file_menu(_file_menu)

    # ---- Targeting Setup window --------------------------------------------
    # Drag-and-drop a BF mosaic, click 4 outer grid corners, type 4 stage
    # coords (µm), set parameters, click Run — the full pipeline executes
    # in-process and shows cell + blank targets overlaid on the BF.

    _targeting_setup_windows = []

    from raman.app.drop_widget import _DropWidget   # Track B/B2.1: was a main-local class (name kept — it's in the a11y-tree golden)

    # E13 stage D: thin delegator to the extracted TargetingWindow controller (src/targeting_window.py).
    # The controller is constructed lower in main() (after its Results-helper captures exist); this
    # closure resolves it at call time (first call = the startup switch, well after that construction).
    def _open_targeting_setup_window():
        """Thin delegator to the extracted TargetingWindow controller (roadmap E13)."""
        return _targeting_window_obj.open()

    # E13 stage C: the Explore mode central widget is now the ExploreWindow controller class
    # (src/explore_window.py). Only 8 symtable-verified main()-captures are injected; the 86 nested
    # closures stay INSIDE open() as a verbatim body (a capture-binding preamble rebinds the 8 to locals),
    # so the moved code is byte-identical apart from that preamble. The instance owns the
    # _explore_windows singleton (nothing else in main() referenced it).
    from raman.app import explore_window as _ew
    _explore_window_obj = _ew.ExploreWindow(
        cfg=cfg, viewer=viewer, cluster_palette=_cluster_palette, explore_ops=_explore_ops,
        precompute_embeddings=_emb.precompute, targeting_bridge=_targeting_bridge,
        targeting_shared=_targeting_shared,
    )

    def _open_explore_window():
        """Thin delegator to the extracted ExploreWindow controller (roadmap E13)."""
        return _explore_window_obj.open()

    def _switch_to_targeting_setup():
        central = _open_targeting_setup_window()   # builds + registers on first call
        # Re-apply the view orientation SYNCHRONOUSLY as the panel is shown — the reparent/re-show
        # resets pyqtgraph's viewport rotation, and deferring the re-apply a turn let the un-rotated
        # frame flash. _reveal_oriented holds paint, shows, flushes the resize, re-rotates + reveals,
        # all before the first paint.
        _reveal_oriented(central, _show_central_override,
                         hold=_targeting_shared.get("hold_targeting_paint"),
                         reapply=_targeting_shared.get("reapply_orient"))
        _set_active_mode_style("Targeting Setup")

    def _switch_to_explore():
        central = _open_explore_window()           # builds on first call
        _reveal_oriented(central, _show_central_override,
                         hold=_targeting_shared.get("hold_explore_paint"),
                         reapply=_targeting_shared.get("reapply_explore_orient"))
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

        Since 2026-10-21 the key is the WELL's (``results_cache_key`` in its state, session_io.results_cache_file):
        named for the session last loaded, a never-saved well wrote its embeddings into the loaded well's file and
        bundled that file.
        """
        from raman.session import session_io as _sio_cache
        return _sio_cache.results_cache_file(root / cfg["paths"]["processed_dir"], _targeting_shared.get("state"))

    from raman.analysis import results_snapshot as _rs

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
        return _rs.compute_snapshot(art, band_ab, groups, current=_explore_source.art_is_current())

    _results_snapshot_csv = _rs.snapshot_csv   # extracted -> results_snapshot (E4)

    # E13 stage D: construct the TargetingWindow controller HERE (not at the delegator ~line 5267)
    # because 3 of its 12 symtable-verified captures — _compute_results_snapshot / _results_embcache_path
    # / _results_snapshot_csv — are the Results-mode helpers defined just above. All other captures are
    # defined earlier in main(); registries + ops dicts are injected by reference and mutated in place.
    from raman.targeting import targeting_window as _tw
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
    from raman.analysis import results_window as _rw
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
        _ro_rs = _targeting_shared.get("reapply_results_orient")
        if _reuse:
            # Panel already built (usually pre-warmed) — show it with the orientation applied
            # SYNCHRONOUSLY so neither the un-rotated frame nor a blank 'load' frame is ever
            # composited (see _reveal_oriented).
            _reveal_oriented(central, _show_central_override,
                             hold=_targeting_shared.get("hold_results_paint"),
                             reapply=_ro_rs)
            _set_active_mode_style("Results")
        else:
            _show_central_override(central)
            _set_active_mode_style("Results")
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

    # Eager-build all modes on load (module-level _warm_all_modes; main()-local factories injected so
    # it doesn't grow the already-oversized main()). Interactive load only — _load_session invokes it.
    _targeting_shared["warm_all_modes"] = lambda progress=None: _warm_all_modes(
        progress, open_explore=_open_explore_window, explore_source=_explore_source,
        open_results=_open_results_window, results_state=_results_state,
        results_token=_results_token, populate_results=_populate_results_panel,
        help_holder=_help_holder, build_help=_build_help_widget)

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

    # (The three central actions' triggered->_safe_switch_mode connections are made inside
    # build_mode_actions above; Help is wired just above.)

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
    # Phase-2 Experiment tab (24-well plate + cascade inspector + active-well swap): switch/build/open
    # closures live in the module-level _make_experiment_controller factory to keep main() at the ceiling.
    _experiment_controller = _make_experiment_controller(
        cluster_palette=_cluster_palette, show_central_override=_show_central_override, set_active_mode_style=_set_active_mode_style, router=_mode_router,
        open_targeting_setup_window=_open_targeting_setup_window, open_explore_window=_open_explore_window, targeting_window=_targeting_window_obj, explore_window=_explore_window_obj)
    _mode_router.register("Experiment", _experiment_controller.switch, kind="central")
    # The File menu's entries (``FILE_MENU_ENTRIES``) + Open Recent. Wired HERE, not with the rest
    # above, because the actions need the controller, which cannot be built until the two windows exist.
    _wire_experiment_file_actions(_file_menu, _menubar, _session_acts, _experiment_controller, owner=_targeting_window_obj, router=_mode_router)
    # Switching to a well-bound tab activates the well selected on the plate.
    _mode_router.add_pre_switch(_experiment_controller.follow_selection)
    # Machine Learning mode (right of Results); switch/build live in _make_ml_controller to keep main() lean.
    _ml_controller = _make_ml_controller(
        show_central_override=_show_central_override, set_active_mode_style=_set_active_mode_style,
        explore_source=_explore_source, targeting_bridge=_targeting_bridge, cfg=cfg, label_css=_label_css)
    _mode_router.register("Machine Learning", _ml_controller.switch, kind="central")
    # Zoom Figure mode (right of Machine Learning), not bound to a well; see _make_zoom_figure_controller.
    _zoom_figure_controller = _make_zoom_figure_controller(
        show_central_override=_show_central_override, set_active_mode_style=_set_active_mode_style, get_experiment=_experiment_controller.get_experiment,
        experiment_folder=_experiment_controller.experiment_folder, owner=_targeting_window_obj, cfg=cfg, router=_mode_router, menubar=_menubar, exit_controller=_experiment_controller)
    _mode_router.register("Zoom Figure", _zoom_figure_controller.switch, kind="central")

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
    # LEGACY MENU CLEANUP — REMOVE the napari built-in menus we don't use
    # ========================================================================
    # The menubar exposes File · Targeting Setup · Explore · Results · Help as the
    # user-facing entry points. napari's own built-in top-level menus (View, Layers,
    # Plugins, Window) are unused in this workflow and are REMOVED outright (operator
    # request 2026-07-17). They used to be merely hidden behind a "Show/Hide Extra
    # Menus" toggle in the File menu; that toggle is removed too. Removing (rather than
    # hiding) also drops napari's keyboard shortcuts for those menus — unused here.
    _LEGACY_HIDDEN_TITLES = {"view", "layers", "plugins", "window"}
    try:
        # Iterate a COPY: removeAction mutates the live action list.
        for _a in list(_menubar.actions()):
            if _a.text().replace("&", "").strip().lower() in _LEGACY_HIDDEN_TITLES:
                _menubar.removeAction(_a)
    except Exception as _exc:
        _logger.debug(f"[menu-cleanup] could not remove legacy menus: {_exc}")

    # The floppy (silent re-save) and the two-floppies Save As (always prompts), from a module-level
    # factory — main() is at the CI function-length ceiling, and that factory is where the reason BOTH
    # exist is written down. Built HERE, not up with the other session closures: it takes
    # _open_targeting_setup_window BY VALUE, and that name is not bound until further down main()
    # (a boot caught the UnboundLocalError the earlier placement produced).
    _toolbar_save_session, _toolbar_save_session_as = _make_session_toolbar_ops(
        _open_targeting_setup_window, _targeting_session_ops,
        targeting_shared=_targeting_shared, controller=_experiment_controller)
    # Two routes need the floppy itself, and neither can be handed it as an argument: creating an
    # experiment (File ▸ Save As with nothing open) must KEEP the work on screen rather than leave it in
    # no file at all, and the well-swap guard must be able to offer Save instead of only Discard. Both
    # are built above this line, so they read it off the shared bus — see raman.app.new_experiment.
    from raman.app import exit_guard as _exit_guard, new_experiment as _new_experiment
    _targeting_shared[_new_experiment.SAVE_SESSION] = _toolbar_save_session

    # The session Save button to the LEFT of the File menu, with Ctrl+S and Ctrl+Shift+S. Opening a
    # session .zip is File ▸ Open Experiment (Ctrl+Shift+O was removed 2026-10-19).
    try:
        _install_save_button(_menubar, viewer.window._qt_window,
                             *_zoom_figure_controller.routed_saves(_toolbar_save_session, _toolbar_save_session_as))
    except Exception as _exc:
        _logger.debug(f"[toolbar] could not add the session buttons: {_exc}")

    # First screen: the Experiment plate (Targeting Setup is built, not shown). See
    # _land_on_startup_mode for why the plate is the front door and why the build still happens here.
    _land_on_startup_mode(_mode_router, _open_targeting_setup_window)

    # Headless GUI-capture seam: if a ready-callback was registered (gui_capture.py), hand it the live,
    # fully-wired app and return WITHOUT showing the window or entering napari.run(). The window is
    # flagged WA_DontShowOnScreen first so the capture tool can render it (and every panel) at full
    # fidelity with nothing ever appearing on screen. Normal runs skip this block entirely.
    # Construction seeds defaults under savable keys (the "fl" glue dict is seeded with setdefault and
    # IS savable), which fires the shared state's dirty hook — so without this the window opens
    # claiming "Unsaved changes" before the operator has touched anything. Placed BEFORE the capture
    # branch so the headless harness settles identically and can verify it.
    try:
        _targeting_window_obj._settle_launch_state()
    except Exception:
        _logger.debug("settling the launch dirty state failed", exc_info=True)
    _exit_guard.install(viewer.window._qt_window, controller=_experiment_controller)   # the X asks first (2026-10-21)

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
            "targeting_window": _targeting_window_obj,   # capture-only: lets a scenario drive the controller
            "experiment_controller": _experiment_controller,   # capture-only: create/open an experiment
            "explore_source": _explore_source,
            "open_targeting_setup_window": _open_targeting_setup_window,
            "open_explore_window": _open_explore_window,
            "open_results_window": _open_results_window,
            "make_analysis_panel": _make_analysis_panel,
        })
        return

    # Everything is built and the Experiment plate is showing — reveal the
    # fully-built window, then drop the splash. (Targeting Setup is BUILT by the
    # startup landing but deliberately not shown; see _land_on_startup_mode.)
    # The window was created hidden (show=False) so the user never saw the blank
    # canvas during startup.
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
    _close_splash()     # fills the bar to 100%, paints once, then dismisses + destroys the splash

    _t_mark("window shown; entering napari event loop (STARTUP DONE)")
    # napari swapped sys.excepthook for its GUI notifier while building the
    # Viewer — re-chain crash-log capture on top so both keep working.
    try:
        _wrap_excepthook()
    except Exception:
        _logger.debug("re-chaining crash-log excepthook wrapper", exc_info=True)
    # napari.run() itself re-installs its notifier as sys.excepthook for the whole session, which
    # replaces the chain above; wrap the notifier so errors in slots reach logs/crash.log (2026-10-02).
    try:
        from raman.core.crash_logging import wrap_napari_notifications as _wrap_napari_notifications
        _wrap_napari_notifications()
    except Exception:
        _logger.debug("wrapping napari's notification manager for crash logging", exc_info=True)
    napari.run()
    _quiesce_background_work()
    # Clean exit: napari.run() returned normally (the user closed the window). Mark
    # it so a real crash — a "session start" with no matching "session end" — is
    # unambiguous in logs/crash.log, vs a normal close.
    try:
        _write_session_end()
    except Exception:
        _logger.debug("writing session-end marker to log", exc_info=True)


if __name__ == "__main__":
    main()
