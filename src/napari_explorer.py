"""
napari_explorer.py — Napari-based single-cell Raman explorer (Phase 1).

Replaces the matplotlib UI in cell_explorer.py with a native Qt application
built on Napari's scene-graph viewer. Phase 1 is the minimum-viable viewer:
opens FL channels + cell labels + Raman scan polygon as Napari layers. No
interactivity or analytics yet — those come in subsequent phases:

  Phase 1 (this file): layers visible; user can pan/zoom natively.
  Phase 2: cell-click selection, polygon gates (Napari Shapes layer).
  Phase 3: docked pyqtgraph spectra panel with draggable band window.
  Phase 4: docked scatter / heatmap / PCA / histogram panels.
  Phase 5: package as raman_cell_explorer, AnnData export.

Reuses the existing analytical pipeline ENTIRELY unchanged:
  - cells.py outputs (cell_labels.npy, cells.parquet, per_cell_spectra.npz)
  - Stage-2 registration.json
  - Same configs/config.yaml

CLI:
    python src/napari_explorer.py --config configs/config.yaml [--map-id <id>]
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


def _t_mark(msg):
    """Startup timing marker — prints '[timing] +<elapsed>s  <msg>' to stdout
    (captured to app_log.txt), but ONLY when RAMAN_STARTUP_TIMING is set.
    No-op otherwise, so normal launches stay quiet."""
    if not _TIMING_ON:
        return
    print(f"[timing] +{_time.perf_counter() - _T_START:6.2f}s  {msg}", flush=True)


import argparse
import json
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
            pass


_force_utf8_stdio()

import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).parent))
from cell_data import load_cell_artifacts
from cell_extraction import scan_polygon_in_fl
from registration import Similarity
from register_landmarks import resolve_paths, load_image

_t_mark("top-level imports complete (numpy + local modules + heavy deps)")


def _sample_points_for_cell(cell, n):
    """Sample points to acquire *inside* one cell, in the cell's own coordinate
    frame (the SAME frame as ``cell['x'], cell['y']`` — its rasterised outline).
    Returns a list of ``(x, y)`` with the centre/body anchor first, so the caller
    can feed them through the identical pixel→stage conversion the centroid uses.

    n<=1, or a cell without a usable outline, falls back to the single centroid
    (i.e. the previous one-point-per-cell behaviour). Placement geometry is
    delegated to cell_sampling.sample_cell_points (radial for compact cells,
    medial-axis for spindly ones); its edge-margin / min-spacing are cell-relative
    (a fraction of the cell radius) so they're independent of the pixel scale."""
    try:
        import cell_sampling as _cs
        return _cs.points_for_outline(cell.get("outline"),
                                      (cell["x"], cell["y"]), n)
    except Exception:
        return [(float(cell["x"]), float(cell["y"]))]


# --- Crash capture -----------------------------------------------------------
# Native crashes (segfault / abort / "wrapped C/C++ object deleted" fatal) that a
# Python `except` can never catch, plus unhandled Python exceptions, are logged to
# <repo>/logs/crash.log so a trace survives a double-click launch with no console.
# Implementation extracted to crash_logging.py (behaviour unchanged).
from crash_logging import (install_crash_logging as _install_crash_logging,
                           wrap_excepthook as _wrap_excepthook,
                           write_session_end as _write_session_end)


def main():
    # Install crash capture FIRST — before any window, import, or data load — so
    # an early or silent close still leaves a trace in <repo>/logs/crash.log.
    try:
        _install_crash_logging()
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="configs/config.yaml")
    ap.add_argument("--map-id", default=None)
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    root = cfg_path.parent.parent
    with cfg_path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    paths = resolve_paths(cfg, root)
    map_id = args.map_id or paths["map_id"]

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
        pass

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
            pass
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
            pass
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
            pass
        _splash.show()
        _sapp.processEvents()
        _t_mark("early loading splash shown")
    except Exception as _exc:
        print(f"[splash] early splash skipped: {_exc}", flush=True)
        _splash = None

    _t_mark("config parsed; loading data artifacts")
    print(f"[napari_explorer] loading artifacts for {map_id}...")
    artifacts = load_cell_artifacts(root / cfg["paths"]["processed_dir"], map_id)
    fl_bf = load_image(paths["fl_bf"])
    fl_dapi = load_image(paths["fl_dapi"])
    reg = json.loads(
        (root / cfg["paths"]["interim_dir"] / map_id / "registration.json").read_text()
    )
    transform = Similarity.from_dict(reg["similarity"])

    # Scan polygon — convert from (x, y) ordering (registration.py convention)
    # to (row, col) = (y, x), which is what Napari Shapes layers expect.
    scan_xy = scan_polygon_in_fl(transform)              # (4, 2) [x, y]
    scan_yx = scan_xy[:, [1, 0]]                          # (4, 2) [y, x]

    # ----- Napari viewer setup ----------------------------------------------
    # Import here so the rest of the file is testable without Qt installed.
    import napari   # noqa: E402

    _t_mark("data loaded; napari imported; constructing Viewer")
    print(f"[napari_explorer] starting napari (PySide6 backend)...")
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
            pass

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
                pass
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
                pass
    except Exception as _ic_e:
        print(f"[napari_explorer] app icon not set: {_ic_e}")

    # Splash is now created EARLY (top of main(), before the heavy napari
    # import + Viewer construction) so the user gets immediate feedback. Just
    # refresh/raise it here so it repaints cleanly after the viewer work.
    if _splash is not None:
        try:
            from qtpy.QtWidgets import QApplication as _SQApp
            _splash.raise_()
            _SQApp.processEvents()
        except Exception:
            pass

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
                        pass
                try:
                    viewer.window.qt_viewer.canvas.native.update()
                except Exception:
                    pass
            except Exception:
                pass
        _repaint_timer.timeout.connect(_full_repaint)
        _repaint_timer2.timeout.connect(_full_repaint)

        def _kick_repaint():
            try:
                _repaint_timer.start(); _repaint_timer2.start()
            except Exception:
                pass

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
                    pass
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
                    pass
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
            pass
    except Exception as _exc:
        print(f"[repaint] wake filter install failed: {_exc}", flush=True)

    # FL channels — BF first as visible base, DAPI added but hidden by default
    # so user can toggle. `additive` blending lets the two channels combine
    # cleanly when both are visible (DAPI nuclei pop against BF morphology).
    viewer.add_image(
        fl_bf, name="Bright Field", colormap="gray",
        blending="additive",
    )
    viewer.add_image(
        fl_dapi, name="DAPI", colormap="blue",
        blending="additive", visible=False,
    )

    # Cell labels — Napari renders this as colored regions with one color per
    # label ID. Built-in: click on a cell to read its label value in the
    # status bar; brush/eraser tools available for manual cleanup.
    viewer.add_labels(
        artifacts.labels.astype(np.uint16), name="Cells",
        opacity=0.45,
    )

    # Raman scan polygon — Shapes layer drawn as a yellow outline. User can
    # toggle visibility; doesn't interfere with interaction underneath.
    viewer.add_shapes(
        [scan_yx], shape_type="polygon",
        name="Raman scan area",
        edge_color="yellow", face_color="transparent",
        edge_width=3, opacity=0.85,
    )

    _t_mark("base layers added (FL BF/DAPI, cell labels, scan polygon)")
    # ----- Phase 2: cell selection + polygon gating ------------------------
    # Selection state lives in a Python set (single source of truth). The
    # "Selected" overlay is a Labels layer rendering CONTOURS only (a bright
    # outline around each selected cell), which sits cleanly over any
    # underlying coloring (magma band painting, BF, group overlays). All
    # selected cells share the same cyan outline color via a per-label
    # DirectLabelColormap.
    from napari.utils.colormaps import DirectLabelColormap

    max_label = int(artifacts.labels.max())

    def _build_solid_colormap(rgba):
        """All positive labels → same RGBA; 0 / None → transparent.
        Napari 0.5+ DirectLabelColormap requires integer keys; passing
        a single color for every possible label gives us a 'one color for
        everything selected' overlay effect."""
        cdict = {None: (0.0, 0.0, 0.0, 0.0)}
        for i in range(1, max_label + 1):
            cdict[i] = rgba
        return DirectLabelColormap(color_dict=cdict)

    selected_cell_ids: set[int] = set()
    # Per-cell outline color override. Populated by the cluster-select click
    # handler so cells selected via a cluster get the cluster's palette color
    # instead of the default cyan. Cells NOT in this dict but in
    # selected_cell_ids get the default cyan at render time. The dict is
    # synced (stale entries pruned) every refresh.
    selected_cell_colors: dict[int, tuple] = {}
    # Track which colormap is currently bound to selected_layer so we don't
    # reassign it on every refresh. Gate drags call the refresh ~60×/sec —
    # reassigning a colormap each frame is wasteful when the static cyan
    # colormap is still correct (no cluster colors active).
    _static_cyan_in_use = [True]
    # Group sets are declared up here (instead of in Phase 4e) so the scatter
    # panel in Phase 4b can reference them safely on its initial paint —
    # otherwise Python's free-variable lookup raises "not associated with a
    # value in enclosing scope" because the slot is unbound when _refresh_scatter
    # first runs. The Group A/B Labels LAYERS are still created later.
    group_a_cell_ids: set[int] = set()
    group_b_cell_ids: set[int] = set()
    selection_overlay = np.zeros(artifacts.labels.shape, dtype=np.uint16)
    selected_layer = viewer.add_labels(
        selection_overlay, name="Selected (cyan)", opacity=1.0,
    )
    selected_layer.colormap = _build_solid_colormap((0.0, 1.0, 1.0, 1.0))
    selected_layer.contour = 6   # thick enough to survive zoom-out

    def _selection_overlay_image_only():
        # Fast image-only update — LUT-based mask. Called every frame during
        # gate drags, so it has to be cheap. np.isin would sort-search the
        # test array per pixel (~50 ms for our label image); the LUT path
        # is one fancy-index over a small boolean array (~1 ms).
        selection_overlay[:] = 0
        if selected_cell_ids:
            sel_lut = np.zeros(max_label + 1, dtype=bool)
            sel_arr = np.fromiter(selected_cell_ids, dtype=np.int64)
            sel_arr = sel_arr[(sel_arr > 0) & (sel_arr <= max_label)]
            sel_lut[sel_arr] = True
            mask = sel_lut[artifacts.labels]
            selection_overlay[mask] = artifacts.labels[mask]
        selected_layer.data = selection_overlay

        # Prune stale per-cell color entries (cells no longer selected).
        for cid in list(selected_cell_colors):
            if cid not in selected_cell_ids:
                del selected_cell_colors[cid]

        # Colormap management. Two modes:
        #   * static cyan-for-all (used at startup and whenever no cluster
        #     colors are active) — set once, never touched per frame.
        #   * per-cell DirectLabelColormap — built fresh when at least one
        #     cell has a custom (cluster) color. Cells without an override
        #     fall back to cyan so manual single-cell clicks still look cyan.
        if selected_cell_colors:
            cdict = {None: (0.0, 0.0, 0.0, 0.0)}
            cyan = (0.0, 1.0, 1.0, 1.0)
            for cid in selected_cell_ids:
                cid_i = int(cid)
                if 0 < cid_i <= max_label:
                    cdict[cid_i] = selected_cell_colors.get(cid_i, cyan)
            selected_layer.colormap = DirectLabelColormap(color_dict=cdict)
            _static_cyan_in_use[0] = False
        elif not _static_cyan_in_use[0]:
            # Transitioning back to all-cyan — reassign the static colormap
            # exactly once, then leave it alone on subsequent refreshes.
            selected_layer.colormap = _build_solid_colormap((0.0, 1.0, 1.0, 1.0))
            _static_cyan_in_use[0] = True

    def _refresh_selection_overlay():
        # Image overlay + status text. Wrapped later in Phase 4a/4b to also
        # cascade into spectra + scatter dot rebuilds for non-drag callers.
        _selection_overlay_image_only()
        viewer.status = (f"Selected {len(selected_cell_ids)} cell"
                         f"{'' if len(selected_cell_ids) == 1 else 's'}")

    # Click handler on the Cells layer — only fires when Cells is the active
    # layer (Napari's default behavior). Toggles the clicked cell in/out of
    # the selection set.
    cells_layer = viewer.layers["Cells"]

    def _print_cell_diag(cid):
        """Print cell metadata + spectrum stats to console — for investigating
        outliers (low n_raman_px, tiny area, all-NaN or constant spectrum)."""
        try:
            df_row = artifacts.cells_df[artifacts.cells_df["cell_id"] == cid]
            if len(df_row):
                r = df_row.iloc[0]
                bits = [
                    f"cell {cid}:",
                    f"area={r['area_um2']:.1f}µm²",
                    f"scan_class={r['scan_class']}",
                    f"coverage={r['coverage_pct']:.1f}%",
                ]
                if "n_raman_px" in r:
                    bits.append(f"n_raman_px={int(r['n_raman_px'])}")
                if "mean_dapi_intensity" in r:
                    bits.append(f"dapi={r['mean_dapi_intensity']:.0f}")
                print("  " + " ".join(bits))
            id_map = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
            if cid in id_map:
                spec = artifacts.spectra[id_map[cid]]
                finite = spec[np.isfinite(spec)]
                if finite.size:
                    print(
                        f"  spectrum: mean={finite.mean():.4f} "
                        f"std={finite.std():.4f} "
                        f"min={finite.min():.4f} max={finite.max():.4f} "
                        f"n_finite={finite.size}/{spec.size}"
                    )
                else:
                    print(f"  spectrum: ALL NaN ({spec.size} wavenumbers)")
        except Exception as e:
            print(f"  [diag] cell info lookup failed: {e}")

    @cells_layer.mouse_drag_callbacks.append
    def _on_cell_click(layer, event):
        # Only fires when Cells is the active layer (Napari routes clicks to
        # the active layer's drag callbacks). event.button == 1 → left click.
        if event.button != 1:
            return
        # event.position is (y, x) in world coords; convert to data-index space
        # and look up the label directly. Avoids the fragile get_value() path
        # with its 3D-only kwargs that silently return None on 2D layers.
        try:
            data_pos = layer.world_to_data(event.position)
            y = int(round(float(data_pos[-2])))
            x = int(round(float(data_pos[-1])))
        except Exception as e:
            print(f"[cell-click] could not resolve position: {e}")
            return
        H, W = layer.data.shape
        if not (0 <= y < H and 0 <= x < W):
            return
        cid = int(layer.data[y, x])
        print(f"[image-click] (y={y}, x={x}) → label {cid}")
        if cid == 0:
            return
        _print_cell_diag(cid)
        if cid in selected_cell_ids:
            selected_cell_ids.discard(cid)
        else:
            selected_cell_ids.add(cid)
        _refresh_selection_overlay()

    # Gates layer — empty Shapes layer the user can draw polygons on. Napari's
    # built-in polygon tool (click vertices, press Esc / double-click to close)
    # is native and smooth. We listen for the data-changed event, look at the
    # newest polygon, and add cells whose centroids fall inside it to the
    # selection.
    gates_layer = viewer.add_shapes(
        name="Gates (draw polygon ↓)",
        edge_color="cyan", face_color=[0.2, 1.0, 1.0, 0.10],
        edge_width=2, opacity=0.85,
    )
    # Make polygon-add the default tool for this layer so the user just clicks
    # "Gates" in the layer list and starts drawing.
    gates_layer.mode = "add_polygon"

    # We use a Matplotlib Path for the inside-polygon test — same trick as the
    # matplotlib explorer's gate handler.
    from matplotlib.path import Path as MplPath
    centroids_xy = artifacts.cells_df[["centroid_x_fl", "centroid_y_fl"]].to_numpy()
    cell_ids_arr = artifacts.cells_df["cell_id"].astype(int).to_numpy()

    @gates_layer.events.data.connect
    def _on_gate_drawn(event):
        polys = gates_layer.data
        print(f"[gate] data event fired; current polygon count = {len(polys)}")
        if not polys:
            return
        # Newest polygon = last in the list. Napari shape coords are (y, x);
        # MplPath wants (x, y) to match how we stored centroids.
        last_poly_yx = np.asarray(polys[-1])
        if last_poly_yx.shape[0] < 3:
            print(f"[gate] last polygon has only {last_poly_yx.shape[0]} vertices, skipping")
            return
        last_poly_xy = last_poly_yx[:, [1, 0]]
        path = MplPath(last_poly_xy)
        inside = path.contains_points(centroids_xy)
        new_ids = set(int(c) for c in cell_ids_arr[inside])
        print(f"[gate] polygon vertices: {last_poly_xy.shape[0]}, "
              f"cells inside: {len(new_ids)}")
        if not new_ids:
            viewer.status = ("Gate drawn but enclosed no cell centroids — "
                             "make sure you drew on the 'Gates' layer, not 'Cells'")
            return
        selected_cell_ids.update(new_ids)
        _refresh_selection_overlay()
        viewer.status = (f"Gate added {len(new_ids)} cells; "
                         f"total selected = {len(selected_cell_ids)}")

    _t_mark("selection + gates layers added (Phase 2)")
    # ----- Phase 3: docked pyqtgraph spectra panel -------------------------
    # pyqtgraph renders to a Qt OpenGL/raster canvas with a scene graph, so
    # the draggable band-window region (LinearRegionItem) updates at 60+ fps
    # with no blit gymnastics. This is the feature matplotlib couldn't deliver.
    import pyqtgraph as pg
    from qtpy.QtCore import Qt, QSize, QTimer, QObject, QEvent
    from qtpy.QtGui import QFont
    from qtpy.QtWidgets import (
        QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QDoubleSpinBox,
        QApplication,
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

    # Mutable state shared with the spectra widget. Two band windows: A
    # drives the cell painting + scatter X axis; B drives the scatter Y axis.
    band_state   = {"center": 1440.0, "hw": 50.0}    # band A — lipid CH2 bend (ORANGE)
    band_state_b = {"center": 2900.0, "hw": 50.0}    # band B — CH stretch    (BLUE)

    spectra_container = QWidget()
    _layout = QVBoxLayout(spectra_container)
    _layout.setContentsMargins(14, 14, 14, 14)
    _layout.setSpacing(8)
    _title = QLabel("<b>Selected-Cell Spectra</b>")
    _layout.addWidget(_title)

    spectra_plot = pg.PlotWidget()
    spectra_plot.setLabel("bottom", "Raman Shift (rel. cm⁻¹)", **_label_css)
    spectra_plot.setLabel("left", "Intensity (L2-Norm a.u.)", **_label_css)
    spectra_plot.getAxis("bottom").setStyle(tickFont=_tick_font)
    spectra_plot.getAxis("left").setStyle(
        tickFont=_tick_font, tickTextWidth=32, autoExpandTextSpace=False,
    )
    spectra_plot.showGrid(x=True, y=True, alpha=0.3)
    # PlotWidget.setContentsMargins is a no-op here because QGraphicsView's
    # viewport fills the widget regardless — so we add margins on the
    # PlotItem's internal QGraphicsGridLayout instead. That pushes the
    # axes + viewbox inward within the scene, leaving white-background
    # padding at the widget edge. Defaults are (1,1,1,1).
    spectra_plot.getPlotItem().layout.setContentsMargins(15, 10, 15, 10)
    # Disable pyqtgraph's auto SI-prefix exponent annotation — for our
    # L2-normalized spectra (values ~0.05) it formats as "(x0.00)" which
    # is uninformative and widens the y-axis label until it clips against
    # the widget edge. Raw tick values are clearer.
    spectra_plot.getAxis("left").enableAutoSIPrefix(False)
    spectra_plot.getAxis("bottom").enableAutoSIPrefix(False)
    _layout.addWidget(spectra_plot)

    # Two draggable band windows: A (grey) drives cell painting + scatter X;
    # B (light blue) drives scatter Y. Both live in the spectra panel so you
    # can position both bands while watching the actual spectrum.
    band_region = pg.LinearRegionItem(
        values=(band_state["center"] - band_state["hw"],
                band_state["center"] + band_state["hw"]),
        brush=pg.mkBrush((255, 140, 30, 90)),     # orange
        pen=pg.mkPen((220, 110, 20, 200), width=1),
        hoverBrush=pg.mkBrush((255, 180, 90, 110)),
    )
    band_region.setZValue(-10)
    # Lock the filter half-width: disable per-edge dragging so the region
    # can only be translated as a whole. Width is driven only by the
    # "Filter ±" spin box below the plot — single source of truth.
    for _line in band_region.lines:
        _line.setMovable(False)
    spectra_plot.addItem(band_region)

    band_region_b = pg.LinearRegionItem(
        values=(band_state_b["center"] - band_state_b["hw"],
                band_state_b["center"] + band_state_b["hw"]),
        brush=pg.mkBrush((120, 180, 230, 70)),   # light blue
        pen=pg.mkPen((80, 130, 200, 200), width=1),
        hoverBrush=pg.mkBrush((150, 200, 240, 100)),
    )
    band_region_b.setZValue(-11)
    for _line in band_region_b.lines:
        _line.setMovable(False)
    spectra_plot.addItem(band_region_b)

# ----- Numeric input boxes for exact band-center / half-width entry ----
    # Bidirectionally bound with the draggable band regions above: dragging
    # the region updates the boxes; typing / stepping a box moves the
    # region. setKeyboardTracking(False) makes valueChanged fire only when
    # the user finishes editing (Enter/Tab/focus loss), not per keystroke,
    # so typing "2900" triggers one recompute rather than four.
    def _make_spin(value, lo, hi):
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setSingleStep(5.0)
        s.setDecimals(0)
        s.setValue(value)
        # No setSuffix — Qt embeds the suffix in the editable text field
        # and blocks the cursor from crossing it, which makes editing
        # painful. The "1/cm" label sits outside the spin box instead.
        s.setKeyboardTracking(False)
        s.setMinimumWidth(75)
        return s

    _wn_lo = float(artifacts.wavenumbers.min())
    _wn_hi = float(artifacts.wavenumbers.max())

    band_a_center_spin = _make_spin(band_state["center"],   _wn_lo, _wn_hi)
    band_a_hw_spin     = _make_spin(band_state["hw"],        1.0, 1000.0)
    band_b_center_spin = _make_spin(band_state_b["center"], _wn_lo, _wn_hi)
    band_b_hw_spin     = _make_spin(band_state_b["hw"],      1.0, 1000.0)

    def _make_band_row(label_text, c_spin, hw_spin):
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel(label_text))
        row.addWidget(QLabel("Wavenumber:"))
        row.addWidget(c_spin)
        row.addWidget(QLabel("cm⁻¹"))
        row.addWidget(QLabel("Filter ±:"))
        row.addWidget(hw_spin)
        row.addWidget(QLabel("cm⁻¹"))
        row.addStretch(1)
        return row

    _layout.addLayout(_make_band_row("Band A:", band_a_center_spin, band_a_hw_spin))
    _layout.addLayout(_make_band_row("Band B:", band_b_center_spin, band_b_hw_spin))

    def _on_band_a_spin_changed(_=None):
        # Spin box edited by the user — push into band_region with signals
        # blocked so we don't recurse via _on_band_region_changed, then run
        # the same downstream effects that handler would have run.
        c  = band_a_center_spin.value()
        hw = band_a_hw_spin.value()
        band_region.blockSignals(True)
        band_region.setRegion((c - hw, c + hw))
        band_region.blockSignals(False)
        band_state["center"] = c
        band_state["hw"]     = hw
        viewer.status = f"Band A: {c:.0f} ± {hw:.0f} cm⁻¹"
        _refresh_band_intensity()
        try:
            _axis_cache["means_a"] = None
            _axis_cache["means_b"] = None
            _refresh_scatter()
        except NameError:
            pass    # scatter / cache not yet built (initial setup)

    def _on_band_b_spin_changed(_=None):
        c  = band_b_center_spin.value()
        hw = band_b_hw_spin.value()
        band_region_b.blockSignals(True)
        band_region_b.setRegion((c - hw, c + hw))
        band_region_b.blockSignals(False)
        band_state_b["center"] = c
        band_state_b["hw"]     = hw
        viewer.status = f"Band B: {c:.0f} ± {hw:.0f} cm⁻¹"
        try:
            _axis_cache["means_a"] = None
            _axis_cache["means_b"] = None
            _refresh_scatter()
        except NameError:
            pass

    band_a_center_spin.valueChanged.connect(_on_band_a_spin_changed)
    band_a_hw_spin.valueChanged.connect(_on_band_a_spin_changed)
    band_b_center_spin.valueChanged.connect(_on_band_b_spin_changed)
    band_b_hw_spin.valueChanged.connect(_on_band_b_spin_changed)

    # Track the currently-plotted curves so we can clear them on selection change.
    spectra_curves: list = []

    def _refresh_spectra():
        # Clear previous curves; plot one per currently-selected cell.
        for curve in spectra_curves:
            spectra_plot.removeItem(curve)
        spectra_curves.clear()
        if not selected_cell_ids:
            return
        id_to_row = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
        wn = artifacts.wavenumbers
        # tab10 palette indices, recycled if user selects more than 10 cells.
        palette = [(31, 119, 180), (255, 127, 14), (44, 160, 44), (214, 39, 40),
                   (148, 103, 189), (140, 86, 75), (227, 119, 194), (127, 127, 127),
                   (188, 189, 34), (23, 190, 207)]
        for idx, cid in enumerate(sorted(selected_cell_ids)):
            k = id_to_row.get(int(cid))
            if k is None:
                continue
            y = artifacts.spectra[k]
            if np.isnan(y).all():
                continue
            color = palette[idx % len(palette)]
            curve = spectra_plot.plot(wn, y, pen=pg.mkPen(color, width=1.2),
                                      name=f"cell {cid}")
            spectra_curves.append(curve)

    # ----- Phase 4a: cell-painting by current band -------------------------
    # When the user drags the band region in the spectra panel, recompute the
    # mean band intensity per cell and repaint the "Band Intensity" Image
    # layer accordingly. The Cells Labels layer (random colors) stays alive
    # for click-selection but is hidden by default — the magma overlay is the
    # primary visualization.
    from bands import band_integral

    # Precompute a label → row lookup and the cells_df row order so we can
    # build the per-pixel intensity image via a LUT (O(N_cells) to build the
    # LUT + O(H·W) numpy fancy-index, instead of a per-cell mask loop).
    max_label = int(artifacts.labels.max())
    cells_id_to_row = {int(c): k for k, c in enumerate(artifacts.cell_ids)}

    band_intensity_image = np.zeros(artifacts.labels.shape, dtype=np.float32)
    band_layer = viewer.add_image(
        band_intensity_image, name="Band Intensity (cells)",
        colormap="magma", blending="translucent",
        opacity=0.8, contrast_limits=[0.0, 1.0],
    )
    # Move the band-intensity layer ABOVE the random-color Cells labels so it
    # paints over them; hide the raw Cells layer by default (still clickable
    # when the user toggles its visibility or selects it in the layer list).
    cells_layer.visible = False

    _t_mark("band-intensity image layer added (Phase 4a)")
    def _refresh_band_intensity():
        # 1. Per-cell mean intensity in the current band window.
        means = band_integral(
            artifacts.spectra, artifacts.wavenumbers,
            center=band_state["center"], hw=band_state["hw"],
            subtract_bg=False,
        )
        # 2. Build a label → intensity LUT, then index the label image into it.
        lut = np.full(max_label + 1, np.nan, dtype=np.float32)
        for cid_int, row_idx in cells_id_to_row.items():
            if 0 < cid_int <= max_label:
                lut[cid_int] = means[row_idx]
        intensity_img = lut[artifacts.labels]
        # 3. NaN pixels (background, cells with no data) → 0 so they paint at
        #    the bottom of the colormap (and additive/translucent blending
        #    keeps them showing the BF underneath).
        intensity_img = np.nan_to_num(intensity_img, nan=0.0)
        # 4. Percentile-clipped contrast for stable color mapping across drags.
        finite_vals = intensity_img[intensity_img > 0]
        if finite_vals.size > 5:
            vmin = float(np.percentile(finite_vals, 2))
            vmax = float(np.percentile(finite_vals, 98))
            if vmax > vmin:
                band_layer.contrast_limits = (vmin, vmax)
        band_layer.data = intensity_img.astype(np.float32)

    def _on_band_region_changed():
        lo, hi = band_region.getRegion()
        band_state["center"] = float((lo + hi) / 2.0)
        band_state["hw"] = float((hi - lo) / 2.0)
        viewer.status = (f"Band A: {band_state['center']:.0f} ± "
                         f"{band_state['hw']:.0f} cm⁻¹")
        _refresh_band_intensity()
        try:
            # Invalidate the axis-means cache so the next read recomputes
            # against the new band window. Wrapped with _refresh_scatter in
            # the same try-block since both depend on Phase 4b being built.
            _axis_cache["means_a"] = None
            _axis_cache["means_b"] = None
            _refresh_scatter()
        except NameError:
            pass    # scatter widget / cache not yet built
        # Sync the spin boxes back from the dragged region. blockSignals
        # prevents recursion via _on_band_a_spin_changed.
        try:
            band_a_center_spin.blockSignals(True)
            band_a_center_spin.setValue(band_state["center"])
            band_a_center_spin.blockSignals(False)
            band_a_hw_spin.blockSignals(True)
            band_a_hw_spin.setValue(band_state["hw"])
            band_a_hw_spin.blockSignals(False)
        except NameError:
            pass    # spin boxes not yet built
    band_region.sigRegionChanged.connect(_on_band_region_changed)

    def _on_band_region_b_changed():
        lo, hi = band_region_b.getRegion()
        band_state_b["center"] = float((lo + hi) / 2.0)
        band_state_b["hw"] = float((hi - lo) / 2.0)
        viewer.status = (f"Band B: {band_state_b['center']:.0f} ± "
                         f"{band_state_b['hw']:.0f} cm⁻¹")
        try:
            _axis_cache["means_a"] = None
            _axis_cache["means_b"] = None
            _refresh_scatter()
        except NameError:
            pass
        try:
            band_b_center_spin.blockSignals(True)
            band_b_center_spin.setValue(band_state_b["center"])
            band_b_center_spin.blockSignals(False)
            band_b_hw_spin.blockSignals(True)
            band_b_hw_spin.setValue(band_state_b["hw"])
            band_b_hw_spin.blockSignals(False)
        except NameError:
            pass
    band_region_b.sigRegionChanged.connect(_on_band_region_b_changed)
    # Initial paint so the cells are colored before the user touches anything.
    _refresh_band_intensity()

    # Wire the existing selection refresh to also update the spectra plot.
    # The cleanest way is to wrap the existing function in a new one.
    _original_refresh = _refresh_selection_overlay
    def _refresh_selection_overlay_v2():   # type: ignore[no-redef]
        _original_refresh()
        _refresh_spectra()
    # Rebind the local name so subsequent callers (gate handler, key handler)
    # invoke the wrapped version. Python closures look up free variables by
    # name at call time, so reassigning works.
    _refresh_selection_overlay = _refresh_selection_overlay_v2   # noqa: F841

    # Right-dock the spectra panel next to the image. Width constraint keeps
    # the image panel from being squished — the spectra plot is wide enough
    # to read clearly but doesn't take half the window.
    spectra_container.setMinimumWidth(450)
    spectra_container.setMaximumWidth(720)
    _spectra_dock = viewer.window.add_dock_widget(
        spectra_container, area="right", name="Selected-Cell Spectra",
    )

    # ----- Phase 4b: bottom-docked scatter panel ---------------------------
    # Flow-cytometry-style two-band scatter. Each in-scan cell is one dot.
    # X = mean band A; Y = mean band B. Click a dot → select cell. Draw a
    # polygon (Right-click → "Add ROI" → Polygon) to gate multiple cells.
    scatter_container = QWidget()
    _scl = QVBoxLayout(scatter_container)
    _scl.setContentsMargins(14, 14, 14, 14)
    _scl.setSpacing(8)
    _scatter_title = QLabel("<b>Two-Band Scatter</b>")
    _scl.addWidget(_scatter_title)

    scatter_plot = pg.PlotWidget()
    scatter_plot.showGrid(x=True, y=True, alpha=0.3)
    scatter_plot.getAxis("bottom").setStyle(tickFont=_tick_font)
    scatter_plot.getAxis("left").setStyle(
        tickFont=_tick_font, tickTextWidth=33, autoExpandTextSpace=False,
    )
    # Same padding + autoSIPrefix-off treatment as the spectra plot —
    # gives axis labels breathing room from the panel grey edge and stops
    # "(x0.00)" annotations on the small-magnitude band-mean values.
    scatter_plot.getPlotItem().layout.setContentsMargins(15, 10, 15, 10)
    scatter_plot.getAxis("left").enableAutoSIPrefix(False)
    scatter_plot.getAxis("bottom").enableAutoSIPrefix(False)
    _scl.addWidget(scatter_plot)

    # Precompute axis-ordered cell IDs once.
    df = artifacts.cells_df
    in_scan_mask = df["scan_class"].isin(["full", "partial"])
    scatter_cell_ids = df.loc[in_scan_mask, "cell_id"].astype(int).to_numpy()
    id_to_row_all = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
    # Precompute scatter cell → spectra row indexing so the gate hot path
    # can vectorize axis-mean lookups instead of dict-getting per cell.
    scatter_rows = np.array(
        [id_to_row_all.get(int(c), -1) for c in scatter_cell_ids], dtype=int,
    )

    # The ScatterPlotItem is created once and its data is updated on every
    # band-region change. dots.data carries the cell_id per point so that
    # sigClicked can map event → cell_id without any per-dot lookup.
    dots = pg.ScatterPlotItem(
        size=10, pen=pg.mkPen(None), brush=pg.mkBrush(80, 80, 80, 180),
        hoverable=True, hoverPen=pg.mkPen("cyan", width=2),
        hoverBrush=pg.mkBrush("white"),
    )
    scatter_plot.addItem(dots)

    # Bar items for histogram mode (when Cell Count is on an axis). Two
    # separate items — one vertical, one horizontal — because pg.BarGraphItem
    # is finicky about switching orientation via setOpts; cleaner to keep a
    # dedicated item per layout and toggle visibility.
    bars_v = pg.BarGraphItem(
        x=[], height=[], width=1.0,
        brush=pg.mkBrush(80, 80, 80, 180), pen=pg.mkPen(None),
    )
    bars_h = pg.BarGraphItem(
        x0=[], x1=[], y=[], height=1.0,
        brush=pg.mkBrush(80, 80, 80, 180), pen=pg.mkPen(None),
    )
    bars_v.setVisible(False)
    bars_h.setVisible(False)
    scatter_plot.addItem(bars_v)
    scatter_plot.addItem(bars_h)

    def _compute_axis(state):
        """Mean band intensity per scatter cell at the current band region."""
        return band_integral(
            artifacts.spectra, artifacts.wavenumbers,
            center=state["center"], hw=state["hw"], subtract_bg=False,
        )

    # Cached axis means — recomputed only when a band region changes.
    # band_integral over the full spectra matrix dominates the per-frame
    # cost of gate dragging; without this cache, _refresh_scatter and
    # _apply_scatter_gate together re-integrate 4× per frame.
    _axis_cache = {"means_a": None, "means_b": None}

    def _refresh_axis_cache():
        _axis_cache["means_a"] = _compute_axis(band_state)
        _axis_cache["means_b"] = _compute_axis(band_state_b)

    # ----- Axis-selection state (right-click on axis title to switch) ------
    # Each scatter axis renders one of several per-cell metrics. The user
    # changes which metric via right-click on the axis title; the handler
    # lives in _on_scatter_scene_clicked below.
    scatter_axis_state = {"x": "band_a", "y": "band_b"}

    # cells_df filtered to in-scan cells, in the same row order as
    # scatter_cell_ids (since both come from df.loc[in_scan_mask, ...]).
    # Reset the index so positional indexing aligns with scatter_cell_ids.
    in_scan_df = df.loc[in_scan_mask].reset_index(drop=True)

    def _axis_options():
        """dict[key, (display_label, per-scatter-cell value array)]. Called
        each render so band-dependent options reflect current band states.
        Non-band options skip themselves silently if the cells_df column
        isn't present, so the menu only offers what's actually available."""
        if _axis_cache["means_a"] is None:
            _refresh_axis_cache()
        opts = {
            "band_a": (
                f"Mean Intensity in Band A: {band_state['center']:.0f} ± "
                f"{band_state['hw']:.0f} cm⁻¹",
                _axis_cache["means_a"][scatter_rows],
            ),
            "band_b": (
                f"Mean Intensity in Band B: {band_state_b['center']:.0f} ± "
                f"{band_state_b['hw']:.0f} cm⁻¹",
                _axis_cache["means_b"][scatter_rows],
            ),
        }
        if "area_um2" in in_scan_df.columns:
            opts["cell_area"] = (
                "Cell Area (µm²)",
                in_scan_df["area_um2"].to_numpy(dtype=float),
            )
        if "mean_dapi_intensity" in in_scan_df.columns:
            opts["hoechst"] = (
                "Fluorescence Intensity (a.u.)",
                in_scan_df["mean_dapi_intensity"].to_numpy(dtype=float),
            )
        # Cell Count: triggers histogram mode in _refresh_scatter — the
        # value array (ordinal index) is only used by the scatter branch
        # for the degenerate both-axes=cell_count case.
        opts["cell_count"] = (
            "Cell Count",
            np.arange(1, len(scatter_cell_ids) + 1, dtype=float),
        )
        return opts

    def _set_scatter_axis(which, key):
        """Switch X or Y axis to the named metric and refresh. Clears any
        existing gate (its polygon coords were in the old axis's units)
        and disables the gate-draw button in histogram mode — polygon
        gating over a 1D bar chart doesn't make sense."""
        scatter_axis_state[which] = key
        if scatter_gate_state.get("gate") is not None:
            _clear_existing_gate()
        is_hist = (
            scatter_axis_state["x"] == "cell_count"
            or scatter_axis_state["y"] == "cell_count"
        )
        if is_hist and scatter_gate_state["mode"] == "drawing":
            _exit_drawing_mode()
        try:
            btn_draw_gate.setEnabled(not is_hist)
        except NameError:
            pass    # button not yet built (initial setup)
        # Adapt Y-axis tickTextWidth to the new metric's value range.
        # Without this, Fluorescence Intensity (~60000, 5-digit ticks)
        # overflows the fixed 33px width set at scatter creation and
        # crowds the tick numbers against the axis title.
        if which == "y":
            opts = _axis_options()
            _, vals = opts.get(key, opts["band_b"])
            finite = vals[np.isfinite(vals)] if len(vals) else vals
            max_val = (float(np.nanmax(np.abs(finite)))
                       if len(finite) > 0 else 1.0)
            if   max_val >= 10000: tick_w = 55
            elif max_val >= 1000:  tick_w = 45
            elif max_val >= 100:   tick_w = 38
            elif max_val >= 10:    tick_w = 30
            else:                  tick_w = 33
            scatter_plot.getAxis("left").setStyle(
                tickFont=_tick_font, tickTextWidth=tick_w,
                autoExpandTextSpace=False,
            )
        # Defensive: re-apply tickFont on the bottom axis after any restyle.
        # pg's setStyle only updates passed keys (tickFont should persist),
        # but explicit re-application guarantees both axes share the same
        # tick-number point size regardless of internal pg state.
        scatter_plot.getAxis("bottom").setStyle(tickFont=_tick_font)
        _refresh_scatter()
        viewer.status = f"Scatter {which.upper()} → {_axis_options()[key][0]}"

    def _show_axis_menu(which):
        """Pop a context menu listing all available axis metrics; switch on
        selection. Built each call so band-dependent labels are fresh."""
        from qtpy.QtWidgets import QMenu
        from qtpy.QtGui import QCursor
        menu_labels = {
            "band_a":     "Band A",
            "band_b":     "Band B",
            "cell_area":  "Cell Area",
            "hoechst":    "Fluorescence Intensity",
            "cell_count": "Cell Count",
        }
        menu = QMenu()
        for key in _axis_options():
            action = menu.addAction(menu_labels.get(key, key))
            action.triggered.connect(
                lambda checked=False, k=key, w=which: _set_scatter_axis(w, k)
            )
        menu.exec_(QCursor.pos())

    def _refresh_scatter():
        opts = _axis_options()
        x_key = scatter_axis_state["x"]
        y_key = scatter_axis_state["y"]
        x_is_count = (x_key == "cell_count")
        y_is_count = (y_key == "cell_count")

        # Degenerate: both axes = Cell Count → no meaningful plot.
        if x_is_count and y_is_count:
            dots.setVisible(False)
            bars_v.setVisible(False)
            bars_h.setVisible(False)
            scatter_plot.setLabel("bottom", "Cell Count", **_label_css)
            scatter_plot.setLabel("left",   "Cell Count", **_label_css)
            return

        # Vertical histogram: Y = count, X = other metric.
        if y_is_count:
            x_label, vals = opts[x_key]
            vals_f = vals[np.isfinite(vals)]
            if len(vals_f) > 0:
                counts, edges = np.histogram(vals_f, bins=20)
                bin_centers = (edges[:-1] + edges[1:]) / 2
                bin_width = (edges[1] - edges[0]) * 0.9
                bars_v.setOpts(x=bin_centers, height=counts.astype(float),
                               width=bin_width)
            dots.setVisible(False)
            bars_h.setVisible(False)
            bars_v.setVisible(True)
            scatter_plot.setLabel("bottom", x_label, **_label_css)
            scatter_plot.setLabel("left",   "Cell Count", **_label_css)
            return

        # Horizontal histogram: X = count, Y = other metric.
        if x_is_count:
            y_label, vals = opts[y_key]
            vals_f = vals[np.isfinite(vals)]
            if len(vals_f) > 0:
                counts, edges = np.histogram(vals_f, bins=20)
                bin_centers = (edges[:-1] + edges[1:]) / 2
                bin_thickness = (edges[1] - edges[0]) * 0.9
                bars_h.setOpts(
                    x0=np.zeros_like(counts, dtype=float),
                    x1=counts.astype(float),
                    y=bin_centers,
                    height=bin_thickness,
                )
            dots.setVisible(False)
            bars_v.setVisible(False)
            bars_h.setVisible(True)
            scatter_plot.setLabel("bottom", "Cell Count", **_label_css)
            scatter_plot.setLabel("left",   y_label, **_label_css)
            return

        # Standard scatter — neither axis is Cell Count.
        bars_v.setVisible(False)
        bars_h.setVisible(False)
        dots.setVisible(True)
        x_label, x_vals = opts[x_key]
        y_label, y_vals = opts[y_key]
        # Build dots positionally — x_vals/y_vals are aligned with
        # scatter_cell_ids order via either scatter_rows (for band axes)
        # or in_scan_df row order (for cell-property axes).
        spots = []
        for i, cid in enumerate(scatter_cell_ids):
            x = x_vals[i]; y = y_vals[i]
            if not (np.isfinite(x) and np.isfinite(y)):
                continue
            cid_i = int(cid)
            if cid_i in group_a_cell_ids:
                color = (214, 39, 40, 200)
            elif cid_i in group_b_cell_ids:
                color = (44, 160, 44, 200)
            elif cid_i in selected_cell_ids:
                color = (0, 200, 255, 200)
            else:
                color = (80, 80, 80, 160)
            spots.append({"pos": (x, y), "data": cid_i,
                          "brush": pg.mkBrush(color)})
        dots.setData(spots)
        scatter_plot.setLabel("bottom", x_label, **_label_css)
        scatter_plot.setLabel("left",   y_label, **_label_css)

    # Manually re-center scatter axis titles after every refresh. pg's
    # auto-centering uses the AxisItem's full bounding rect (which can
    # include grid-layout padding and the y-tick label area), so longer
    # labels drift visibly off the data area's center. We re-shift each
    # label so its center matches the ViewBox center on the relevant axis.
    def _recenter_scatter_axis_labels():
        try:
            vb = scatter_plot.plotItem.vb
            vb_rect = vb.sceneBoundingRect()
            bottom = scatter_plot.getAxis("bottom").label
            b_rect = bottom.sceneBoundingRect()
            bottom.setPos(
                bottom.pos().x() + (vb_rect.center().x() - b_rect.center().x()),
                bottom.pos().y(),
            )
            left = scatter_plot.getAxis("left").label
            l_rect = left.sceneBoundingRect()
            left.setPos(
                left.pos().x(),
                left.pos().y() + (vb_rect.center().y() - l_rect.center().y()),
            )
        except Exception:
            pass

    # Wrap _refresh_scatter so every refresh also defers a re-center pass.
    # QTimer.singleShot(0, ...) waits one event-loop tick — by then pg has
    # finished its own label positioning and our shift sticks rather than
    # getting overwritten by pg's resize handlers.
    _refresh_scatter_impl = _refresh_scatter
    def _refresh_scatter():
        _refresh_scatter_impl()
        QTimer.singleShot(0, _recenter_scatter_axis_labels)

    # Also re-center on ViewBox resize — pg re-positions labels during
    # layout passes triggered by window resizes, so we re-apply after.
    scatter_plot.plotItem.vb.sigResized.connect(
        lambda: QTimer.singleShot(0, _recenter_scatter_axis_labels)
    )

    def _on_scatter_dot_clicked(plot_item, points):
        # Skip dot toggling while drawing a polygon gate — those clicks are
        # vertex-adds handled by _on_scatter_scene_clicked below.
        if scatter_gate_state["mode"] == "drawing":
            return
        # Toggle the clicked cells in the selection and dump diagnostics
        # (same helper as the image cell-click handler — outliers visible
        # only in the scatter can be inspected here).
        for p in points:
            cid = int(p.data())
            print(f"[scatter-click] cell {cid}")
            _print_cell_diag(cid)
            if cid in selected_cell_ids:
                selected_cell_ids.discard(cid)
            else:
                selected_cell_ids.add(cid)
        _refresh_selection_overlay()
        _refresh_scatter()
    dots.sigClicked.connect(_on_scatter_dot_clicked)

    # ----- Polygon gate: click-to-draw + edge-drag translation -----------
    # NovoCyte-style workflow:
    #   1. Click "Polygon Gate" button → enter drawing mode.
    #   2. Click on the scatter to add vertices (orange dots + line).
    #   3. Double-click to close the polygon.
    #   4. Drag any EDGE of the resulting gate to translate the whole gate;
    #      drag a vertex handle to reshape; right-click a segment for
    #      pyqtgraph's "Insert handle" menu.
    # The gate IS the selection — cells inside light up live as you drag.
    scatter_gate_state = {
        "mode": "idle",         # "idle" or "drawing"
        "gate": None,           # current _DraggablePolygonGate or None
        "draft_vertices": [],   # list of (x, y) while drawing
        "draft_line": None,     # pg.PlotCurveItem connecting draft vertices
        "draft_dots": None,     # pg.ScatterPlotItem at each draft vertex
    }

    # Throttle for live gate updates. sigRegionChanged fires at the mouse
    # poll rate (~125 Hz) and is SYNCHRONOUS — setPos blocks until every
    # slot returns, so even a 30 ms apply makes the gate visual stutter.
    # The timer coalesces rapid sigRegionChanged into ≤20 applies/sec,
    # letting Qt translate the polygon at the full mouse rate.
    _apply_timer = QTimer()
    _apply_timer.setSingleShot(True)
    _apply_timer.setInterval(50)
    # _apply_scatter_gate is defined below — bind via lambda so the name
    # resolves at fire time, not connect time.
    _apply_timer.timeout.connect(lambda: _apply_scatter_gate())

    def _request_apply():
        if not _apply_timer.isActive():
            _apply_timer.start()

    class _DraggablePolygonGate(pg.PolyLineROI):
        """PolyLineROI where dragging any EDGE translates the whole polygon
        (NovoCyte-style). Pyqtgraph's default drags the edge alone, which
        deforms the polygon — useful for ROI editing, wrong for flow-cyt
        gates. Vertex handles still drag individual vertices, so the user
        can reshape; only the per-segment drag is rebound."""

        def addSegment(self, h1, h2, index=None):
            # pyqtgraph's PolyLineROI.addSegment appends the new segment to
            # self.segments but does NOT return it, so we fetch it back from
            # the list after delegating. Without this, seg is None and the
            # subsequent attribute set raises 'NoneType has no attribute'.
            super().addSegment(h1, h2, index)
            seg = self.segments[-1] if index is None else self.segments[index]
            seg._parent_gate = self
            seg.mouseDragEvent = _polygon_segment_drag.__get__(seg, type(seg))
            return seg

    def _polygon_segment_drag(self, ev):
        """Bound onto each PolyLineROI segment as its mouseDragEvent.
        Left-drag translates the parent gate; other buttons fall through."""
        if ev.button() != Qt.MouseButton.LeftButton:
            ev.ignore()
            return
        parent = getattr(self, "_parent_gate", None)
        if parent is None:
            ev.ignore()
            return
        if ev.isStart():
            self._drag_parent_origin = parent.pos()
            self._drag_scene_origin  = ev.buttonDownScenePos()
            ev.accept()
            return
        if ev.isFinish():
            parent.sigRegionChangeFinished.emit(parent)
            ev.accept()
            return
        vb = parent.getViewBox()
        if vb is None:
            ev.ignore()
            return
        p_now   = vb.mapSceneToView(ev.scenePos())
        p_start = vb.mapSceneToView(self._drag_scene_origin)
        parent.setPos(pg.Point(
            self._drag_parent_origin.x() + (p_now.x() - p_start.x()),
            self._drag_parent_origin.y() + (p_now.y() - p_start.y()),
        ), finish=False)
        ev.accept()

    def _apply_scatter_gate():
        # Live during gate drag — must be FAST. Reads cached axis means
        # (refreshed only when bands change) and updates ONLY the image
        # overlay; spectra + scatter dot colors catch up in
        # _apply_scatter_gate_finished on sigRegionChangeFinished.
        gate = scatter_gate_state["gate"]
        if gate is None:
            return
        from matplotlib.path import Path as MplPath
        handles = gate.getHandles()
        if len(handles) < 3:
            return
        roi_pos = gate.pos()
        verts = np.array([
            (h.pos().x() + roi_pos.x(), h.pos().y() + roi_pos.y())
            for h in handles
        ])
        path = MplPath(verts)
        # Use current axis state — gate coords are in whatever units the
        # axes are currently displaying, so membership has to be tested
        # against the same arrays the scatter dots were placed with.
        opts = _axis_options()
        x_vals = opts.get(scatter_axis_state["x"], opts["band_a"])[1]
        y_vals = opts.get(scatter_axis_state["y"], opts["band_b"])[1]
        xy = np.column_stack([x_vals, y_vals])
        finite = np.isfinite(xy[:, 0]) & np.isfinite(xy[:, 1])
        inside = path.contains_points(xy) & finite
        new_sel: set[int] = set(int(c) for c in scatter_cell_ids[inside])
        if new_sel == selected_cell_ids:
            return   # no change → no redraw needed
        selected_cell_ids.clear()
        selected_cell_ids.update(new_sel)
        # Image-overlay cost scales with selection size — Napari's Labels-
        # with-contour recompute dominates per-frame work once many cells
        # are selected, which is exactly what happens when the gate drags
        # into a dense data cluster. Skip the live overlay above ~30 cells
        # so the gate stays smooth; the overlay catches up on drag-finish
        # via _apply_scatter_gate_finished. Status-bar count stays live.
        if len(new_sel) <= 30:
            _selection_overlay_image_only()
        viewer.status = f"Gate contains {len(new_sel)} cells"

    def _apply_scatter_gate_finished():
        # Drag/edit ended — cancel any pending throttled apply, run the
        # final apply immediately so the selection matches the released
        # gate position, then catch up the panels we skipped during drag.
        _apply_timer.stop()
        _apply_scatter_gate()
        _refresh_spectra()
        _refresh_scatter()

    def _clear_existing_gate():
        g = scatter_gate_state["gate"]
        if g is not None:
            scatter_plot.removeItem(g)
            scatter_gate_state["gate"] = None
        btn_clear_gate.setEnabled(False)
        # Clearing the gate also clears the selection it was driving.
        selected_cell_ids.clear()
        _refresh_selection_overlay()

    def _exit_drawing_mode():
        scatter_gate_state["mode"] = "idle"
        btn_draw_gate.setText("Polygon Gate")
        btn_draw_gate.setEnabled(True)
        if scatter_gate_state["draft_line"] is not None:
            scatter_plot.removeItem(scatter_gate_state["draft_line"])
            scatter_gate_state["draft_line"] = None
        if scatter_gate_state["draft_dots"] is not None:
            scatter_plot.removeItem(scatter_gate_state["draft_dots"])
            scatter_gate_state["draft_dots"] = None
        scatter_gate_state["draft_vertices"] = []
        scatter_plot.unsetCursor()

    def _start_drawing_gate():
        _clear_existing_gate()
        scatter_gate_state["mode"] = "drawing"
        scatter_gate_state["draft_vertices"] = []
        line = pg.PlotCurveItem(pen=pg.mkPen((230, 140, 0, 230), width=2))
        line.setZValue(20)
        dots_item = pg.ScatterPlotItem(
            size=10, pen=pg.mkPen("k", width=1),
            brush=pg.mkBrush(230, 140, 0, 255),
        )
        dots_item.setZValue(21)
        scatter_plot.addItem(line)
        scatter_plot.addItem(dots_item)
        scatter_gate_state["draft_line"] = line
        scatter_gate_state["draft_dots"] = dots_item
        btn_draw_gate.setText("Cancel Drawing")
        scatter_plot.setCursor(Qt.CursorShape.CrossCursor)
        viewer.status = ("Click to add polygon vertices; close by "
                         "double-clicking or clicking the first (larger) vertex.")

    def _update_draft_visual():
        verts = scatter_gate_state["draft_vertices"]
        line  = scatter_gate_state["draft_line"]
        dots_item = scatter_gate_state["draft_dots"]
        if not verts:
            line.setData([], [])
            dots_item.setData([])
            return
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        line.setData(xs, ys)
        # Enlarge the first dot once the polygon is closeable (>=3 vertices)
        # so the click-to-close target is visible. Matches the close-radius
        # threshold in _on_scatter_scene_clicked.
        if len(verts) >= 3:
            sizes = [18] + [10] * (len(verts) - 1)
        else:
            sizes = [10] * len(verts)
        dots_item.setData(
            x=xs, y=ys, size=sizes,
            pen=pg.mkPen("k", width=1),
            brush=pg.mkBrush(230, 140, 0, 255),
        )

    def _finish_drawing_gate():
        verts = scatter_gate_state["draft_vertices"]
        if len(verts) < 3:
            viewer.status = "Need at least 3 vertices for a polygon gate."
            _exit_drawing_mode()
            return
        gate = _DraggablePolygonGate(
            verts, closed=True,
            pen=pg.mkPen((230, 140, 0), width=2),
            hoverPen=pg.mkPen((255, 200, 50), width=3),
        )
        scatter_plot.addItem(gate)
        scatter_gate_state["gate"] = gate
        # Live sigRegionChanged → throttled via QTimer (see _request_apply);
        # sigRegionChangeFinished runs the final apply + heavy refreshes.
        gate.sigRegionChanged.connect(_request_apply)
        gate.sigRegionChangeFinished.connect(_apply_scatter_gate_finished)
        _exit_drawing_mode()
        btn_clear_gate.setEnabled(True)
        viewer.status = (
            f"Gate created with {len(verts)} vertices. "
            "Drag an edge to move the whole gate; drag a vertex to reshape."
        )
        _apply_scatter_gate()

    def _on_scatter_scene_clicked(event):
        # Right-click on an axis title → metric picker for that axis.
        # Checked before drawing-mode logic so the menu works regardless.
        if event.button() == Qt.MouseButton.RightButton and not event.double():
            scene_pos = event.scenePos()
            x_label_item = scatter_plot.getAxis("bottom").label
            y_label_item = scatter_plot.getAxis("left").label
            if x_label_item.sceneBoundingRect().contains(scene_pos):
                _show_axis_menu("x")
                event.accept()
                return
            if y_label_item.sceneBoundingRect().contains(scene_pos):
                _show_axis_menu("y")
                event.accept()
                return

        if scatter_gate_state["mode"] != "drawing":
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        vb = scatter_plot.plotItem.vb
        if not vb.sceneBoundingRect().contains(event.scenePos()):
            return
        pt = vb.mapSceneToView(event.scenePos())
        if event.double():
            # The first click of this double already pushed a vertex; pop it
            # so the polygon doesn't close on a duplicate vertex.
            if scatter_gate_state["draft_vertices"]:
                scatter_gate_state["draft_vertices"].pop()
            _finish_drawing_gate()
            event.accept()
            return
        # If we already have a triangle and the click landed near the first
        # vertex (within ~the dot radius in scene pixels), close the polygon —
        # matches the NovoCyte/Photoshop "click your start point to close"
        # convention. Threshold is in scene px so it feels the same at any zoom.
        verts = scatter_gate_state["draft_vertices"]
        if len(verts) >= 3:
            first_scene = vb.mapViewToScene(pg.Point(verts[0][0], verts[0][1]))
            dx = first_scene.x() - event.scenePos().x()
            dy = first_scene.y() - event.scenePos().y()
            if (dx * dx + dy * dy) ** 0.5 < 18.0:
                _finish_drawing_gate()
                event.accept()
                return
        verts.append((float(pt.x()), float(pt.y())))
        _update_draft_visual()
        event.accept()

    def _toggle_drawing():
        if scatter_gate_state["mode"] == "drawing":
            _exit_drawing_mode()
            viewer.status = "Polygon drawing canceled."
        else:
            _start_drawing_gate()

    btn_draw_gate  = QPushButton("Polygon Gate")
    btn_clear_gate = QPushButton("Clear Gate")
    btn_clear_gate.setEnabled(False)
    btn_draw_gate.clicked.connect(_toggle_drawing)
    btn_clear_gate.clicked.connect(_clear_existing_gate)
    scatter_plot.scene().sigMouseClicked.connect(_on_scatter_scene_clicked)

    # Group A/B + selection controls live in this same button row, to the
    # right of the gate buttons. Originally in the spectra panel; moved
    # here to consolidate all action buttons next to the scatter.
    btn_set_a = QPushButton("Set Group A")
    btn_set_b = QPushButton("Set Group B")
    btn_reset = QPushButton("Reset Groups")
    btn_clear = QPushButton("Clear Selection")
    btn_set_a.setStyleSheet("QPushButton { background: #ffd5d5; }")
    btn_set_b.setStyleSheet("QPushButton { background: #d5f0d5; }")

    _gate_btn_row = QHBoxLayout()
    _gate_btn_row.setSpacing(4)
    # Equal stretch around each button so they distribute evenly across
    # the panel width rather than clumping at the left.
    _gate_btn_row.addStretch(1)
    for _btn in (btn_draw_gate, btn_clear_gate, btn_set_a, btn_set_b, btn_reset, btn_clear):
        _gate_btn_row.addWidget(_btn)
        _gate_btn_row.addStretch(1)
    _scl.addLayout(_gate_btn_row)

    # Right-dock the scatter and constrain to a SQUARE-ish shape so X vs Y
    # readability isn't distorted by the dock aspect ratio. Min == max on
    # both width and height (within a tight range) keeps the plot square
    # regardless of how the user resizes the window.
    scatter_container.setMinimumSize(QSize(520, 520))
    scatter_container.setMaximumSize(QSize(720, 720))
    _scatter_dock = viewer.window.add_dock_widget(
        scatter_container, area="right", name="Two-Band Scatter",
    )

    # Same pattern as Phase 3 used to wrap the selection refresh — now we
    # also kick the scatter on every selection change so cyan dots update
    # when the user picks/de-picks cells on the image.
    _v2 = _refresh_selection_overlay
    def _refresh_selection_overlay_v3():
        _v2()
        try:
            _refresh_scatter()
        except Exception:
            pass
    _refresh_selection_overlay = _refresh_selection_overlay_v3   # noqa: F841

    # Initial paint of the scatter so dots are visible before any user action.
    _refresh_scatter()

    # ----- Phase 4e: Group A / Group B comparison ---------------------------
    # 'a' freezes the current selection as Group A; 'b' as Group B; 'r' clears
    # both. The two groups are drawn as red/green overlay Image layers
    # (same pattern as the cyan "Selected" layer) and the spectra panel adds
    # mean ± std fill-bands for each frozen group so the chemistry difference
    # between them is visually obvious.
    # group_a_cell_ids / group_b_cell_ids were hoisted up to Phase 2 so the
    # scatter panel in Phase 4b can reference them safely. Layers + overlays
    # below.
    group_a_overlay = np.zeros(artifacts.labels.shape, dtype=np.uint16)
    group_b_overlay = np.zeros(artifacts.labels.shape, dtype=np.uint16)
    group_a_layer = viewer.add_labels(
        group_a_overlay, name="Group A (red)", opacity=1.0,
    )
    group_a_layer.colormap = _build_solid_colormap((1.0, 0.15, 0.15, 1.0))
    group_a_layer.contour = 6
    group_b_layer = viewer.add_labels(
        group_b_overlay, name="Group B (green)", opacity=1.0,
    )
    group_b_layer.colormap = _build_solid_colormap((0.1, 1.0, 0.3, 1.0))
    group_b_layer.contour = 6

    _t_mark("Group A/B overlay layers added (Phase 4e)")
    # Track plotted Group A/B artists separately so we can clear them without
    # touching the individual-selected-cell curves.
    group_curves: list = []

    def _refresh_groups():
        # Rebuild both group overlays. Same Labels-layer-with-contour pattern
        # as the Selection layer: write the actual label IDs, let the
        # DirectLabelColormap paint them solid red/green at the contour edge.
        if group_a_cell_ids:
            mask_a = np.isin(artifacts.labels, list(group_a_cell_ids))
            group_a_overlay[:] = 0
            group_a_overlay[mask_a] = artifacts.labels[mask_a]
        else:
            group_a_overlay[:] = 0
        if group_b_cell_ids:
            mask_b = np.isin(artifacts.labels, list(group_b_cell_ids))
            group_b_overlay[:] = 0
            group_b_overlay[mask_b] = artifacts.labels[mask_b]
        else:
            group_b_overlay[:] = 0
        group_a_layer.data = group_a_overlay
        group_b_layer.data = group_b_overlay
        # Also kick the scatter so its red/green dot colors update when the
        # frozen groups change. _refresh_scatter is defined in Phase 4b
        # earlier in main(); guard in case the scatter widget isn't present.
        try:
            _refresh_scatter()
        except Exception:
            pass

    def _refresh_group_spectra():
        # Clear previous group artists, then redraw mean ± std for any frozen group.
        for art in group_curves:
            spectra_plot.removeItem(art)
        group_curves.clear()
        wn = artifacts.wavenumbers
        id_to_row = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
        for ids, color, label in [
            (group_a_cell_ids, (214, 39, 40), "A"),
            (group_b_cell_ids, (44, 160, 44), "B"),
        ]:
            if not ids:
                continue
            rows = [id_to_row[int(c)] for c in ids if int(c) in id_to_row]
            if not rows:
                continue
            sub = artifacts.spectra[rows]
            m = np.nanmean(sub, axis=0)
            s = np.nanstd(sub, axis=0)
            # Mean line — thick + opaque so it reads over the individual curves.
            mean_curve = spectra_plot.plot(
                wn, m, pen=pg.mkPen(color, width=2.5),
                name=f"Group {label} mean (n={len(rows)})",
            )
            # ±std band — translucent fill between mean-std and mean+std.
            upper = spectra_plot.plot(wn, m + s, pen=pg.mkPen(color + (60,), width=0))
            lower = spectra_plot.plot(wn, m - s, pen=pg.mkPen(color + (60,), width=0))
            fill = pg.FillBetweenItem(
                upper, lower, brush=pg.mkBrush(color + (60,)),
            )
            spectra_plot.addItem(fill)
            group_curves.extend([mean_curve, upper, lower, fill])

    # ----- Keyboard shortcuts (Napari's @viewer.bind_key) -------------------
    @viewer.bind_key("c", overwrite=True)
    def _clear_selection(viewer):
        selected_cell_ids.clear()
        _refresh_selection_overlay()
        viewer.status = "Cleared selection (gates still drawn — press 'x' to clear gates)"

    @viewer.bind_key("x", overwrite=True)
    def _clear_gates(viewer):
        gates_layer.data = []   # remove all drawn polygons
        viewer.status = "Cleared all drawn gates"

    def _activate_cells_layer():
        """Make Cells the active layer so subsequent clicks fire our cell-
        select handler instead of the now-active overlay layer's tools."""
        try:
            viewer.layers.selection.active = cells_layer
        except Exception:
            pass

    @viewer.bind_key("a", overwrite=True)
    def _freeze_group_a(viewer):
        print(f"[keypress] 'a' — current selection: {len(selected_cell_ids)} cells")
        if not selected_cell_ids:
            viewer.status = ("No cells selected — click 'Cells' in the layer "
                             "list (left), click cells on the image, THEN press 'a'")
            return
        group_a_cell_ids.clear()
        group_a_cell_ids.update(selected_cell_ids)
        selected_cell_ids.clear()
        _refresh_groups()
        _refresh_selection_overlay()
        _refresh_group_spectra()
        # Re-activate Cells layer so user's NEXT clicks select cells for Group B.
        _activate_cells_layer()
        viewer.status = (f"Group A frozen ({len(group_a_cell_ids)} cells). "
                         f"Cells layer re-activated — click new cells and press 'b' for Group B.")

    @viewer.bind_key("b", overwrite=True)
    def _freeze_group_b(viewer):
        print(f"[keypress] 'b' — current selection: {len(selected_cell_ids)} cells")
        if not selected_cell_ids:
            viewer.status = ("No cells selected — activate Cells layer, click "
                             "some cells, THEN press 'b'")
            return
        group_b_cell_ids.clear()
        group_b_cell_ids.update(selected_cell_ids)
        selected_cell_ids.clear()
        _refresh_groups()
        _refresh_selection_overlay()
        _refresh_group_spectra()
        _activate_cells_layer()
        msg = f"Group B frozen ({len(group_b_cell_ids)} cells)"
        if group_a_cell_ids:
            msg += (f" — compare red (Group A, n={len(group_a_cell_ids)}) vs "
                    f"green (Group B) mean spectra in the right panel.")
        viewer.status = msg

    @viewer.bind_key("r", overwrite=True)
    def _reset_groups(viewer):
        group_a_cell_ids.clear()
        group_b_cell_ids.clear()
        _refresh_groups()
        _refresh_group_spectra()
        viewer.status = ("Cleared Group A and Group B "
                         "(selection still active — press 'c' to clear that too)")

    # ----- Zoom shortcuts (trackpad pinch isn't reliable on all platforms) -
    @viewer.bind_key("=", overwrite=True)
    def _zoom_in(viewer):
        viewer.camera.zoom *= 1.25
        viewer.status = f"Zoom: {viewer.camera.zoom:.2f}×"

    @viewer.bind_key("-", overwrite=True)
    def _zoom_out(viewer):
        viewer.camera.zoom /= 1.25
        viewer.status = f"Zoom: {viewer.camera.zoom:.2f}×"

    @viewer.bind_key("Control-0", overwrite=True)
    def _zoom_fit(viewer):
        viewer.reset_view()
        viewer.status = "Zoom reset to fit"

    # ----- Trackpad pinch-to-zoom support ---------------------------------
    # napari/VisPy doesn't translate trackpad pinch gestures to camera
    # zoom by default. Grab the gesture on the canvas widget and feed
    # scaleFactor → camera.zoom. Handles both Windows (Qt Gesture events)
    # and macOS (Qt NativeGesture / ZoomNativeGesture) gesture paths.
    try:
        _canvas_widget = viewer.window.qt_viewer.canvas.native

        # Sensitivity exponent on the CUMULATIVE pinch scale. 2.0 means a
        # 2× physical pinch produces a 4× zoom. Higher = more sensitive.
        _PINCH_SENS = 2.0

        class _PinchZoomFilter(QObject):
            # Anchor zoom captured at gesture START — we set absolute zoom
            # to (base * scaleFactor^SENS) on every update, so sparse or
            # jittery events still produce smooth cumulative behavior
            # (no accumulation error from compounding per-event deltas).
            _base_zoom = None

            def eventFilter(self, obj, event):
                et = event.type()
                if et in (QEvent.Type.Gesture, QEvent.Type.GestureOverride):
                    pinch = event.gesture(Qt.GestureType.PinchGesture)
                    if pinch is None:
                        return False
                    state = pinch.state()
                    if (state == Qt.GestureState.GestureStarted
                            or self._base_zoom is None):
                        self._base_zoom = float(viewer.camera.zoom)
                        return True
                    scale = float(pinch.scaleFactor())
                    if scale > 0:
                        viewer.camera.zoom = (
                            self._base_zoom * (scale ** _PINCH_SENS)
                        )
                    if state in (
                        Qt.GestureState.GestureFinished,
                        Qt.GestureState.GestureCanceled,
                    ):
                        self._base_zoom = None
                    return True
                elif et == QEvent.Type.NativeGesture:
                    try:
                        if event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                            viewer.camera.zoom *= (1.0 + float(event.value()) * _PINCH_SENS)
                            return True
                    except AttributeError:
                        pass  # older Qt without NativeGestureType
                return False

        # Enable touch events on the canvas — required on Windows for the
        # OS to deliver WM_GESTURE (pinch) messages to Qt at all. Without
        # this attribute, pinch gestures get filtered before reaching our
        # event filter.
        try:
            _canvas_widget.setAttribute(
                Qt.WidgetAttribute.WA_AcceptTouchEvents, True
            )
        except Exception:
            pass
        _canvas_widget.grabGesture(Qt.GestureType.PinchGesture)
        # Also grab on the parent window so gestures aren't lost if the
        # canvas isn't the direct focus target.
        try:
            _canvas_widget.window().grabGesture(Qt.GestureType.PinchGesture)
        except Exception:
            pass
        _pinch_filter = _PinchZoomFilter()
        # Install on QApplication so gestures dispatched anywhere in the
        # window chain are caught — napari's canvas often delegates events
        # to nested VisPy children that would otherwise swallow them.
        QApplication.instance().installEventFilter(_pinch_filter)
    except Exception as _e:
        print(f"[napari_explorer] pinch-zoom setup failed: {_e}")

    # Wire the spectra-panel buttons to the same handler functions used by the
    # keyboard shortcuts above. Buttons work regardless of which widget owns
    # Qt focus, so they're the reliable way to trigger Group A/B from inside
    # the spectra panel itself.
    btn_set_a.clicked.connect(lambda: _freeze_group_a(viewer))
    btn_set_b.clicked.connect(lambda: _freeze_group_b(viewer))
    btn_reset.clicked.connect(lambda: _reset_groups(viewer))
    btn_clear.clicked.connect(lambda: _clear_selection(viewer))

    # ===== Segmentation tuning panel (left dock) ===========================
    # Live re-segmentation. The "Re-Segment" button re-runs the full pipeline
    # (DAPI seeds → BF mask → watershed → per-cell properties → per-cell
    # Raman spectra) and refreshes every dependent layer + panel. Cell IDs
    # are renumbered, so selection / group A / group B / gate are reset.
    from qtpy.QtWidgets import QSpinBox, QCheckBox, QScrollArea
    import pandas as pd
    from segmentation import (
        segment_dapi_markers, segment_bf_mask, validate_bf_mask, watershed_cells,
    )
    from cell_extraction import (
        raman_pixels_per_cell, per_cell_mean_spectrum, compute_coverage_pct,
    )
    from cells import _filter_labels, _classify_coverage

    # cells.py reads these at startup — napari_explorer doesn't need them
    # for browse-only use, but the re-segment callback does.
    ccfg = cfg["cells"]
    um_per_px = float(ccfg["fl_um_per_px"])

    # Alias FL images to the names cells.py uses, so the segmentation
    # helpers can reference them by short name (`bf`, `dapi`).
    bf   = fl_bf
    dapi = fl_dapi

    _seg_panel = QWidget()
    _seg_layout = QVBoxLayout(_seg_panel)
    _seg_layout.setContentsMargins(8, 8, 8, 8)
    _seg_layout.setSpacing(4)

    def _seg_spin_float(value, lo, hi, step, decimals):
        s = QDoubleSpinBox()
        s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(decimals)
        s.setValue(float(value)); s.setKeyboardTracking(False)
        s.setMinimumWidth(80)
        # Disable wheel-stepping so scrolling over the panel scrolls the
        # QScrollArea instead of changing this value. Spinboxes otherwise
        # consume the wheel event for value stepping, blocking the scroll.
        s.wheelEvent = lambda e: e.ignore()
        return s

    def _seg_spin_int(value, lo, hi, step=1):
        s = QSpinBox()
        s.setRange(lo, hi); s.setSingleStep(step)
        s.setValue(int(value)); s.setKeyboardTracking(False)
        s.setMinimumWidth(80)
        s.wheelEvent = lambda e: e.ignore()
        return s

    def _seg_row(text, widget):
        row = QHBoxLayout()
        row.addWidget(QLabel(text))
        row.addStretch(1)
        row.addWidget(widget)
        _seg_layout.addLayout(row)

    _seg_layout.addWidget(QLabel("<b>DAPI Nuclei</b>"))
    seg_dapi_peak  = _seg_spin_float(ccfg.get("dapi_min_peak_distance_um", 2.5),
                                       0.5, 20.0, 0.5, 1)
    seg_dapi_sigma = _seg_spin_float(ccfg.get("dapi_gaussian_sigma_px", 1.0),
                                       0.1, 10.0, 0.1, 1)
    seg_dapi_otsu  = _seg_spin_float(ccfg.get("dapi_otsu_offset", 0.0),
                                       -10000, 10000, 50, 0)
    seg_dapi_area  = _seg_spin_float(ccfg.get("dapi_min_nucleus_area_um2", 15.0),
                                       1.0, 200.0, 1, 1)
    _seg_row("Min Peak Distance (µm):", seg_dapi_peak)
    _seg_row("Gaussian Sigma (px):",    seg_dapi_sigma)
    _seg_row("Otsu Offset:",            seg_dapi_otsu)
    _seg_row("Min Nucleus Area (µm²):", seg_dapi_area)

    _seg_layout.addSpacing(6)
    _seg_layout.addWidget(QLabel("<b>Brightfield Mask</b>"))
    seg_bf_sigma = _seg_spin_float(ccfg.get("bf_gaussian_sigma_px", 1.0),
                                     0.1, 10.0, 0.1, 1)
    seg_bf_otsu  = _seg_spin_float(ccfg.get("bf_otsu_offset", 0.0),
                                     -10000, 10000, 50, 0)
    seg_bf_close = _seg_spin_int(ccfg.get("bf_morph_close_radius_px", 3), 0, 20)
    seg_bf_open  = _seg_spin_int(ccfg.get("bf_morph_open_radius_px", 2), 0, 20)
    seg_bf_fill  = QCheckBox("Fill Holes")
    seg_bf_fill.setChecked(bool(ccfg.get("bf_fill_holes", True)))
    _seg_row("Gaussian Sigma (px):", seg_bf_sigma)
    _seg_row("Otsu Offset:",         seg_bf_otsu)
    _seg_row("Close Radius (px):",   seg_bf_close)
    _seg_row("Open Radius (px):",    seg_bf_open)
    _seg_layout.addWidget(seg_bf_fill)

    _seg_layout.addSpacing(6)
    _seg_layout.addWidget(QLabel("<b>Cell Filtering</b>"))
    seg_min_cell = _seg_spin_float(ccfg.get("min_cell_area_um2", 40.0),
                                     1.0, 500.0, 5, 1)
    _seg_row("Min Cell Area (µm²):", seg_min_cell)

    _seg_layout.addSpacing(6)
    _seg_layout.addWidget(QLabel("<b>Engine</b>"))
    seg_use_cellpose = QCheckBox("Use Cellpose (cyto3, BF + DAPI)")
    seg_use_cellpose.setChecked(False)
    _seg_layout.addWidget(seg_use_cellpose)
    seg_cellpose_diam = _seg_spin_float(0.0, 0.0, 200.0, 5.0, 0)
    _seg_row("Cell Diameter (px, 0=auto):", seg_cellpose_diam)

    _seg_layout.addSpacing(8)
    btn_resegment = QPushButton("Re-Segment")
    btn_resegment.setStyleSheet("QPushButton { font-weight: bold; padding: 6px; }")
    _seg_layout.addWidget(btn_resegment)
    btn_save_seg = QPushButton("Save Segmentation to Disk")
    btn_save_seg.setStyleSheet("QPushButton { padding: 6px; }")
    btn_save_seg.setToolTip(
        "Write current cell_labels, cells.parquet, and per_cell_spectra to "
        "data/processed/<map_id>/ — persists for next launch."
    )
    _seg_layout.addWidget(btn_save_seg)
    _seg_status = QLabel("")
    _seg_status.setStyleSheet("color: gray;")
    _seg_status.setWordWrap(True)
    # Initial readout: cells in the loaded artifacts (committed state).
    _initial_n = int(artifacts.cells_df.shape[0])
    _initial_in_scan = int(
        artifacts.cells_df["scan_class"].isin(["full", "partial"]).sum()
    )
    _seg_status.setText(
        f"Current: {_initial_n} cells total — "
        f"{_initial_in_scan} in Raman scan area"
    )
    _seg_layout.addWidget(_seg_status)
    _seg_layout.addStretch(1)

    # Cellpose model cache — model loads on first use (~5 sec) and stays
    # resident for subsequent re-segments. Auto-detects GPU if available.
    _cellpose_cache = {"model": None}

    def _segment_with_cellpose():
        """Run Cellpose on stacked BF + DAPI → cell label image. Handles
        both v3 (models.Cellpose with model_type='cyto3') and v4
        (models.CellposeModel — cellpose-SAM universal model, no
        model_type / channels args)."""
        if _cellpose_cache["model"] is None:
            _seg_status.setText("Loading Cellpose model…")
            QApplication.processEvents()
            from cellpose import models as cellpose_models
            try:
                from cellpose.core import use_gpu
                gpu_flag = use_gpu()
            except Exception:
                gpu_flag = False
            # v3 → v4 API: Cellpose class removed in v4, replaced by
            # CellposeModel (no model_type, no channels arg).
            if hasattr(cellpose_models, "Cellpose"):
                _cellpose_cache["model"] = cellpose_models.Cellpose(
                    model_type="cyto3", gpu=gpu_flag,
                )
                _cellpose_cache["api"] = "v3"
            else:
                _cellpose_cache["model"] = cellpose_models.CellposeModel(
                    gpu=gpu_flag,
                )
                _cellpose_cache["api"] = "v4"
        model = _cellpose_cache["model"]
        api   = _cellpose_cache["api"]
        img = np.stack([bf, dapi], axis=-1).astype(np.float32)
        diam = seg_cellpose_diam.value()
        diam_or_none = (diam if diam > 0 else None)
        if api == "v3":
            masks, _f, _s, _d = model.eval(
                img, diameter=diam_or_none,
                channels=[1, 2],   # cyto=BF (ch1), nucleus=DAPI (ch2)
            )
        else:
            # cellpose-SAM v4: 3 return values, no channels arg.
            result = model.eval(img, diameter=diam_or_none)
            masks = result[0]
        return masks.astype(np.uint16)

    # Lazy-load cache for the full Raman cube — only loaded the first time
    # the user re-segments, so cold start stays fast for browse-only use.
    _raman_cache = {"spectra": None, "xy": None}
    def _lazy_load_raman():
        if _raman_cache["spectra"] is None:
            proc_npz = np.load(
                root / cfg["paths"]["processed_dir"] / map_id / "processed.npz"
            )
            _raman_cache["spectra"] = proc_npz["spectra"].astype(np.float64)
            _raman_cache["xy"] = proc_npz["xy"]
        return _raman_cache["spectra"], _raman_cache["xy"]

    def _do_resegment():
        """Re-run the segmentation pipeline with current UI values and
        refresh every dependent layer + panel. Resets selection / groups /
        gate because cell IDs are renumbered."""
        nonlocal max_label, cells_id_to_row, scatter_cell_ids, scatter_rows
        nonlocal in_scan_df, id_to_row_all
        # Cancel any pending preview so it can't race with this commit.
        try:
            _seg_preview_timer.stop()
        except NameError:
            pass    # preview timer not yet built (first ever click)
        # Capture before-counts so the status line can show before→after.
        n_before = int(artifacts.cells_df.shape[0])
        n_before_in_scan = int(
            artifacts.cells_df["scan_class"].isin(["full", "partial"]).sum()
        )

        # Convert µm-scale params to pixel-scale.
        p_dapi_peak = seg_dapi_peak.value()
        px_per_um2 = 1.0 / (um_per_px ** 2)
        min_nucleus_px = int(np.ceil(seg_dapi_area.value() * px_per_um2))
        min_cell_px    = int(np.ceil(seg_min_cell.value() * px_per_um2))
        min_peak_distance_px = (int(np.ceil(p_dapi_peak / um_per_px))
                                if p_dapi_peak > 0 else None)

        if seg_use_cellpose.isChecked():
            _seg_status.setText("Running Cellpose (this can take 10-30 s)…")
            QApplication.processEvents()
            try:
                cp_labels = _segment_with_cellpose()
            except Exception as e:
                _seg_status.setText(f"Cellpose error: {e}")
                return
            new_labels = _filter_labels(
                cp_labels,
                min_area_px=min_cell_px,
                drop_border=bool(ccfg.get("drop_border_cells", True)),
            ).astype(np.uint16)
        else:
            _seg_status.setText("Re-segmenting…")
            QApplication.processEvents()
            new_markers = segment_dapi_markers(
                dapi,
                sigma_px=seg_dapi_sigma.value(),
                otsu_offset=seg_dapi_otsu.value(),
                min_area_px=min_nucleus_px,
                erode_radius_px=int(ccfg.get("dapi_erode_radius_px", 1)),
                min_peak_distance_px=min_peak_distance_px,
            )
            new_bf_mask = segment_bf_mask(
                bf,
                sigma_px=seg_bf_sigma.value(),
                otsu_offset=seg_bf_otsu.value(),
                close_radius_px=int(seg_bf_close.value()),
                open_radius_px=int(seg_bf_open.value()),
                fill_holes=seg_bf_fill.isChecked(),
            )
            ok, reason = validate_bf_mask(
                new_bf_mask, new_markers,
                min_fraction=float(ccfg["bf_min_mask_fraction"]),
                max_fraction=float(ccfg["bf_max_mask_fraction"]),
            )
            if not ok:
                _seg_status.setText(f"BF validation failed: {reason}")
                return
            new_labels_raw = watershed_cells(new_markers, new_bf_mask)
            new_labels = _filter_labels(
                new_labels_raw,
                min_area_px=min_cell_px,
                drop_border=bool(ccfg.get("drop_border_cells", True)),
            ).astype(np.uint16)
        if new_labels.max() == 0:
            _seg_status.setText("Re-segmentation produced 0 cells — relax params.")
            return

        n_new = int(new_labels.max())
        _seg_status.setText(f"{n_new} cells; computing per-cell props…")
        QApplication.processEvents()

        # Per-cell properties (centroid, area, mean DAPI, mean BF, coverage)
        from skimage.measure import regionprops
        rprops_dapi = {rp.label: rp for rp in regionprops(new_labels, intensity_image=dapi)}
        rprops_bf   = {rp.label: rp for rp in regionprops(new_labels, intensity_image=bf)}
        new_coverage = compute_coverage_pct(new_labels, scan_xy)
        new_rows = []
        for rp in regionprops(new_labels):
            cid = int(rp.label)
            cov = float(new_coverage.get(cid, 0.0))
            scan_class = _classify_coverage(
                cov,
                float(ccfg["coverage_full_pct"]),
                float(ccfg["coverage_partial_pct"]),
            )
            new_rows.append({
                "cell_id": cid,
                "centroid_x_fl": float(rp.centroid[1]),
                "centroid_y_fl": float(rp.centroid[0]),
                "centroid_x_um": float(rp.centroid[1]) * um_per_px,
                "centroid_y_um": float(rp.centroid[0]) * um_per_px,
                "area_um2": float(rp.area) * (um_per_px ** 2),
                "mean_dapi_intensity": float(rprops_dapi[cid].intensity_mean),
                "mean_bf_intensity":   float(rprops_bf[cid].intensity_mean),
                "coverage_pct": cov,
                "scan_class": scan_class,
            })

        # Per-cell Raman spectra (lazy-loads the raw cube on first call)
        _seg_status.setText(f"{n_new} cells; computing per-cell spectra…")
        QApplication.processEvents()
        raman_spectra, raman_xy = _lazy_load_raman()
        cell_to_raman = raman_pixels_per_cell(new_labels, transform, raman_xy)
        new_cell_ids_arr = np.array([r["cell_id"] for r in new_rows], dtype=np.int32)
        new_per_cell = per_cell_mean_spectrum(
            raman_spectra, cell_to_raman,
            n_cells=new_cell_ids_arr.size,
            n_wn=artifacts.wavenumbers.size,
            cell_ids=new_cell_ids_arr,
        )
        # Match cells.py schema: add n_raman_px column so Save round-trips.
        for r in new_rows:
            r["n_raman_px"] = int(
                cell_to_raman.get(r["cell_id"], np.array([])).size
            )
        new_df = pd.DataFrame(new_rows)

        # Update artifacts (mutate fields so the rest of the app sees new data)
        artifacts.labels   = new_labels
        artifacts.cells_df = new_df
        artifacts.spectra  = new_per_cell.astype(np.float32)
        artifacts.cell_ids = new_cell_ids_arr

        # Rebind derived state (these are int / list / dict — can't mutate in place)
        max_label        = n_new
        cells_id_to_row  = {int(c): k for k, c in enumerate(new_cell_ids_arr)}
        id_to_row_all    = dict(cells_id_to_row)
        in_scan_mask_new = new_df["scan_class"].isin(["full", "partial"])
        scatter_cell_ids = new_df.loc[in_scan_mask_new, "cell_id"].astype(int).to_numpy()
        scatter_rows     = np.array(
            [id_to_row_all.get(int(c), -1) for c in scatter_cell_ids], dtype=int,
        )
        in_scan_df       = new_df.loc[in_scan_mask_new].reset_index(drop=True)

        # Clear cell-id-dependent state (IDs are renumbered)
        if scatter_gate_state.get("gate") is not None:
            _clear_existing_gate()
        selected_cell_ids.clear()
        group_a_cell_ids.clear()
        group_b_cell_ids.clear()
        selection_overlay[:] = 0
        group_a_overlay[:]   = 0
        group_b_overlay[:]   = 0

        # Push new label data + rebuild colormaps (they enumerate to max_label)
        cells_layer.data = new_labels
        selected_layer.colormap = _build_solid_colormap((0.0, 1.0, 1.0, 1.0))
        group_a_layer.colormap  = _build_solid_colormap((1.0, 0.15, 0.15, 1.0))
        group_b_layer.colormap  = _build_solid_colormap((0.1, 1.0, 0.3, 1.0))
        selected_layer.data = selection_overlay
        group_a_layer.data  = group_a_overlay
        group_b_layer.data  = group_b_overlay

        # Refresh band intensity painting + scatter/spectra panels
        _refresh_band_intensity()
        _axis_cache["means_a"] = None
        _axis_cache["means_b"] = None
        _refresh_spectra()
        _refresh_scatter()

        # Restore Band Intensity (preview hides it because stale cell IDs
        # would paint garbage; on commit it's coherent again).
        band_layer.visible = True

        n_in_scan = int(in_scan_mask_new.sum())
        _seg_status.setText(
            f"Re-segmented: total {n_before}→{n_new} cells, "
            f"in Raman area {n_before_in_scan}→{n_in_scan} "
            f"(selection cleared)"
        )
        viewer.status = _seg_status.text()

    btn_resegment.clicked.connect(_do_resegment)

    def _save_segmentation():
        """Persist current artifacts to disk in the same format cells.py
        writes, so the next napari launch picks them up automatically."""
        try:
            processed_dir = root / cfg["paths"]["processed_dir"] / map_id
            processed_dir.mkdir(parents=True, exist_ok=True)
            np.save(
                processed_dir / "cell_labels.npy",
                artifacts.labels.astype(np.uint16),
            )
            artifacts.cells_df.to_parquet(
                processed_dir / "cells.parquet", index=False,
            )
            np.savez(
                processed_dir / "per_cell_spectra.npz",
                spectra=artifacts.spectra.astype(np.float32),
                wavenumbers=artifacts.wavenumbers,
                cell_ids=artifacts.cell_ids,
            )
            n = int(len(artifacts.cell_ids))
            _seg_status.setText(
                f"Saved {n} cells → data/processed/{map_id}/"
            )
        except Exception as e:
            _seg_status.setText(f"Save failed: {e}")
    btn_save_seg.clicked.connect(_save_segmentation)

    # ----- Live preview: debounced re-segmentation on parameter change ----
    # _do_resegment above is the explicit "Apply" path that recomputes
    # everything (including per-cell Raman spectra — slow). This preview
    # path runs just segmentation + label rendering on every spinbox
    # change so the user can see boundary shifts in real time, then
    # commits with the button when satisfied.
    _seg_preview_timer = QTimer()
    _seg_preview_timer.setSingleShot(True)
    _seg_preview_timer.setInterval(250)

    def _do_preview_resegment():
        """Fast preview: re-run segmentation only, update Cells layer.
        Does NOT recompute per-cell properties or Raman spectra; the
        scatter and spectra panels stay on the previous (committed)
        segmentation until the user clicks 'Re-Segment'."""
        # Cellpose is too slow for live preview — require explicit Re-Segment.
        if seg_use_cellpose.isChecked():
            _seg_status.setText(
                "Cellpose mode — preview disabled. Click Re-Segment to run."
            )
            return
        p_dapi_peak = seg_dapi_peak.value()
        px_per_um2 = 1.0 / (um_per_px ** 2)
        min_nucleus_px = int(np.ceil(seg_dapi_area.value() * px_per_um2))
        min_cell_px    = int(np.ceil(seg_min_cell.value() * px_per_um2))
        min_peak_distance_px = (int(np.ceil(p_dapi_peak / um_per_px))
                                if p_dapi_peak > 0 else None)
        try:
            new_markers = segment_dapi_markers(
                dapi,
                sigma_px=seg_dapi_sigma.value(),
                otsu_offset=seg_dapi_otsu.value(),
                min_area_px=min_nucleus_px,
                erode_radius_px=int(ccfg.get("dapi_erode_radius_px", 1)),
                min_peak_distance_px=min_peak_distance_px,
            )
            new_bf_mask = segment_bf_mask(
                bf,
                sigma_px=seg_bf_sigma.value(),
                otsu_offset=seg_bf_otsu.value(),
                close_radius_px=int(seg_bf_close.value()),
                open_radius_px=int(seg_bf_open.value()),
                fill_holes=seg_bf_fill.isChecked(),
            )
            ok, reason = validate_bf_mask(
                new_bf_mask, new_markers,
                min_fraction=float(ccfg["bf_min_mask_fraction"]),
                max_fraction=float(ccfg["bf_max_mask_fraction"]),
            )
            if not ok:
                _seg_status.setText(f"Preview: BF validation failed — {reason}")
                return
            new_labels_raw = watershed_cells(new_markers, new_bf_mask)
            new_labels = _filter_labels(
                new_labels_raw,
                min_area_px=min_cell_px,
                drop_border=bool(ccfg.get("drop_border_cells", True)),
            ).astype(np.uint16)
        except Exception as e:
            _seg_status.setText(f"Preview error: {e}")
            return
        n = int(new_labels.max())
        if n == 0:
            _seg_status.setText("Preview: 0 cells — relax params")
            return
        # Show new labels and hide Band Intensity (it would paint with
        # stale cell IDs from before the preview — looks like garbage).
        # Both restore on full Re-Segment commit.
        cells_layer.data = new_labels
        cells_layer.visible = True
        band_layer.visible = False
        _n_before_preview = int(artifacts.cells_df.shape[0])
        _seg_status.setText(
            f"Preview: total {_n_before_preview}→{n} cells "
            "(in-Raman count requires Re-Segment commit)"
        )

    _seg_preview_timer.timeout.connect(_do_preview_resegment)

    def _trigger_seg_preview():
        # Restart the debounce timer — coalesces rapid edits into one preview.
        _seg_preview_timer.start()

    for _w in (seg_dapi_peak, seg_dapi_sigma, seg_dapi_otsu, seg_dapi_area,
               seg_bf_sigma, seg_bf_otsu, seg_bf_close, seg_bf_open,
               seg_min_cell):
        _w.valueChanged.connect(_trigger_seg_preview)
    seg_bf_fill.stateChanged.connect(_trigger_seg_preview)

    # Wrap the panel in a QScrollArea so it stays usable when the window
    # isn't tall enough to fit every section. setWidgetResizable=True lets
    # the panel match the dock width while scrolling vertically.
    _seg_scroll = QScrollArea()
    _seg_scroll.setWidgetResizable(True)
    _seg_scroll.setWidget(_seg_panel)
    _seg_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    _seg_dock = viewer.window.add_dock_widget(
        _seg_scroll, area="left", name="Segmentation Tuning",
    )
    # Position at the TOP of the left dock area with the bulk of the
    # vertical space. We split EACH existing left-area dock below ours
    # (not just the first), then call resizeDocks to hint that ours
    # should get ~700px while napari's layer panels share ~180px.
    try:
        from qtpy.QtWidgets import QDockWidget
        qt_window = viewer.window._qt_window
        _left_docks_other = [
            _dw for _dw in qt_window.findChildren(QDockWidget)
            if _dw is not _seg_dock
            and qt_window.dockWidgetArea(_dw) == Qt.DockWidgetArea.LeftDockWidgetArea
        ]
        for _dw in _left_docks_other:
            qt_window.splitDockWidget(_seg_dock, _dw, Qt.Orientation.Vertical)
        if _left_docks_other:
            qt_window.resizeDocks(
                [_seg_dock] + _left_docks_other,
                [700] + [180] * len(_left_docks_other),
                Qt.Orientation.Vertical,
            )
    except Exception:
        pass

    # ----- Final layer z-order ----------------------------------------------
    # Napari renders later-added layers on top. We want the selection /
    # group contour overlays ABOVE the magma band painting so the user can
    # see them, but ALL of those above the BF/DAPI image. Move the band
    # painting layer down so it sits just above the FL channels.
    # `viewer.layers.move(src, dest)` reorders by index; we want the final
    # bottom-to-top order to be:
    #   BF → DAPI → Cells (hidden) → Band Intensity → Raman scan area →
    #   Gates → Selected → Group A → Group B
    desired = ["Bright Field", "DAPI", "Cells",
               "Band Intensity (cells)", "Raman scan area",
               "Gates (draw polygon ↓)",
               "Selected (cyan)", "Group A (red)", "Group B (green)"]
    for target_idx, name in enumerate(desired):
        try:
            cur_idx = viewer.layers.index(name)
            if cur_idx != target_idx:
                viewer.layers.move(cur_idx, target_idx)
        except ValueError:
            pass   # layer not present; skip silently

    # Banner.
    _t_mark("Viewer + base layers built ('viewer ready' banner)")
    print(f"[napari_explorer] viewer ready — "
          f"{artifacts.cells_df.shape[0]} cells, "
          f"{artifacts.spectra.shape[1]} wavenumbers per cell.")
    print(f"[napari_explorer] usage:")
    print(f"  - pan: drag; zoom: scroll")
    print(f"  - SELECT A CELL: click 'Cells' in the layer list (left), then "
          f"left-click a cell on the image")
    print(f"  - IMAGE GATE: click 'Gates ...' in the layer list (left), "
          f"then use the polygon tool to draw — vertices = click, "
          f"close = double-click or Enter")
    print(f"  - SCATTER GATE: click 'Polygon Gate' in the scatter panel, "
          f"click vertices on the scatter, double-click to close. "
          f"Drag any edge to translate the whole gate.")
    print(f"  - 'c' clears selection, 'x' clears all image gates")
    print(f"  - GROUPS: 'a' freezes selection as Group A (red), "
          f"'b' as Group B (green), 'r' resets both")
    print(f"  - quit with X")
    # Aggressively suppress every "hint" mechanism in the stack — until a
    # dedicated help tab is built, the UI should be silent. Three independent
    # paths can pop hints; we kill each one separately.
    #
    #  1) Napari's status-bar help widget (the long "use <1> for ..." text).
    #     hide() alone doesn't stick because Napari calls show() internally
    #     on layer-mode changes (hovering plots can shift focus). Override
    #     show/setVisible to lock it permanently.
    try:
        _help_widget = viewer.window._qt_window.statusBar()._help
        _help_widget.hide()
        _help_widget.show       = lambda: None
        _help_widget.setVisible = lambda visible: None
    except Exception:
        pass
    #
    #  2) Standard Qt tooltips (layer rows, dock controls, buttons). Consume
    #     ToolTip / ToolTipChange / WhatsThis events before they reach the
    #     target widget. Filter must stay alive — held by main()'s scope
    #     for the lifetime of napari.run().
    class _NoTooltipsFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (
                QEvent.Type.ToolTip,
                QEvent.Type.ToolTipChange,
                QEvent.Type.WhatsThis,
            ):
                return True
            return False
    _no_tooltips_filter = _NoTooltipsFilter()
    QApplication.instance().installEventFilter(_no_tooltips_filter)
    #
    # Wheel guard: value widgets (spin boxes, sliders, combo boxes) must NOT change
    # their value from a mouse-wheel / trackpad scroll — that silently corrupts an
    # input when the user is only trying to scroll a panel. Swallow the wheel on
    # those widgets and redirect it to the enclosing scroll area so the PANEL scrolls
    # instead. QScrollBar (a QAbstractSlider but NOT a QSlider) is deliberately not
    # matched, and the pyqtgraph canvas (not a value widget) keeps its wheel-zoom.
    # Filter must stay alive — held by main()'s scope for the life of napari.run().
    from qtpy.QtWidgets import (QAbstractSpinBox as _QASB, QSlider as _QSl,
                                QComboBox as _QCb, QAbstractScrollArea as _QASA,
                                QLineEdit as _QLE)

    class _WheelGuard(QObject):
        def eventFilter(self, obj, event):
            try:
                if event.type() != QEvent.Type.Wheel:
                    return False
                w = obj
                if isinstance(w, _QLE) and isinstance(w.parentWidget(), _QASB):
                    w = w.parentWidget()          # a spin box's internal line edit
                if not isinstance(w, (_QASB, _QSl, _QCb)):
                    return False
                _sa = w.parentWidget()
                while _sa is not None and not isinstance(_sa, _QASA):
                    _sa = _sa.parentWidget()
                if _sa is not None:               # scroll the panel under the cursor
                    QApplication.sendEvent(_sa.viewport(), event)
                return True                       # never let the widget change value
            except Exception:
                return False
    _wheel_guard = _WheelGuard()
    QApplication.instance().installEventFilter(_wheel_guard)
    #
    #  3) Direct QToolTip.showText() calls (pyqtgraph plot items and some
    #     Napari paths bypass the event queue entirely). Monkey-patch the
    #     static method to a no-op so even direct invocations show nothing.
    from qtpy.QtWidgets import QToolTip
    QToolTip.showText = lambda *args, **kwargs: None

    # Make Cells the default active layer so the user can left-click cells
    # on the image immediately without first selecting the layer.
    _activate_cells_layer()

    # ===== Analysis: single tabbed window, opened from a menubar action ===
    # Top-level menubar entry behaves like a button (no dropdown) — single
    # click opens the Analysis window containing PCA / Heatmap tabs.
    from qtpy.QtWidgets import QMainWindow, QTabWidget

    _analysis_windows = []   # keep refs alive — Qt GCs unreferenced windows

    # ----- Shared helpers for Clustering sub-tabs -------------------------
    def _placeholder(msg):
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        return lbl

    def _get_analysis_data():
        """Return (spec_matrix, cell_ids) for cells that are in the Raman
        scan area AND have all-finite spectra. Used as the input matrix
        for every dimensionality-reduction method."""
        df = artifacts.cells_df
        in_scan = df["scan_class"].isin(["full", "partial"]).to_numpy()
        in_scan_ids = df.loc[in_scan, "cell_id"].astype(int).to_numpy()
        id_map = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
        rows = []
        keep_ids = []
        for cid in in_scan_ids:
            if cid in id_map:
                r = id_map[cid]
                if np.isfinite(artifacts.spectra[r]).all():
                    rows.append(r)
                    keep_ids.append(cid)
        if not rows:
            return None, None
        return artifacts.spectra[rows], np.array(keep_ids, dtype=int)

    def _color_for_cid(cid_int, ctx=None):
        """Group/selection palette (same as main scatter).

        ``ctx`` is the analysis context (see ``_make_analysis_panel``). When
        None we read the napari-canvas selection globals (the Analysis tab);
        when populated we read the context's own selection sets (the Results
        tab, backed by the Explore bright-field)."""
        ga = group_a_cell_ids if ctx is None else ctx.group_a
        gb = group_b_cell_ids if ctx is None else ctx.group_b
        sel = selected_cell_ids if ctx is None else ctx.selected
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
    # Populated when a sub-tab is built; iterated on every selection change
    # so all open embedding plots show selected cells cyan-outlined.
    _embedding_scatters = []

    def _apply_selection_to_scatter(entry, ctx=None):
        """Re-render one embedding scatter with cyan pen + larger size on
        currently-selected cells. Called per-entry from the selection-refresh
        cascade so all open embeddings stay in sync with image selection."""
        sel = selected_cell_ids if ctx is None else ctx.selected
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
        and selection-aware: clicking toggles the cell in selected_cell_ids,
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
        # Selection plumbing — read either the napari-canvas globals (Analysis,
        # ctx is None) or the context's own sets (Results). `sel`/`colors` are
        # the SAME objects the rest of that context mutates, so set operations
        # below stay in sync. `do_refresh` repaints the owning view (napari
        # overlay or Explore BF); `reg` is the per-context scatter registry.
        sel       = selected_cell_ids       if ctx is None else ctx.selected
        colors    = selected_cell_colors    if ctx is None else ctx.selected_colors
        do_refresh = _refresh_selection_overlay if ctx is None else ctx.refresh
        reg       = _embedding_scatters     if ctx is None else ctx.scatters
        diag      = _print_cell_diag if ctx is None else getattr(ctx, "print_diag", None)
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
                    print(f"[cluster-deselect] cluster {target}: "
                          f"removed {len(cluster_cids)} cells")
                else:
                    sel.update(cluster_cids)
                    for cid in cluster_cids:
                        colors[cid] = cluster_rgba_01
                    print(f"[cluster-select] cluster {target}: "
                          f"added {len(cluster_cids)} cells "
                          f"(outline RGB={tuple(int(c*255) for c in cluster_rgba_01[:3])})")
            else:
                for p in points:
                    cid = int(p.data())
                    print(f"[clustering-click] cell {cid}")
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
                pass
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
    _embed_cache_lock = _emb_threading.Lock()   # single writer for the shared npz

    def _embedding_cache_path(ctx=None):
        # Results (ctx populated) supplies its own cache path via ctx.cache_path()
        # — which may return None to disable on-disk caching for session-scoped
        # targeted scans. Analysis (ctx is None) caches under the map_id dir.
        if ctx is not None:
            return ctx.cache_path()
        return root / cfg["paths"]["processed_dir"] / map_id / "embeddings_cache.npz"

    def _data_fingerprint(spec):
        """Quick fingerprint of the spectra matrix for cache invalidation.
        Hashing the whole matrix is slow; (shape, first 512 bytes) is enough
        to detect when spectra change after re-segmentation."""
        import hashlib
        h = hashlib.md5()
        h.update(str(spec.shape).encode())
        h.update(spec.tobytes()[:512])
        return h.hexdigest()[:16]

    def _cache_load_embedding(method, params, spec, ctx=None):
        """Return cached coords for this (method, params, data) or None. Reads under
        the same lock as the writer, so a read never catches a half-written npz (a
        partial read would else miss → force a blocking main-thread recompute)."""
        path = _embedding_cache_path(ctx)
        if path is None or not path.exists():
            return None
        try:
            with _embed_cache_lock:
                npz = np.load(path, allow_pickle=False)
                key = f"{method}__{params}__{_data_fingerprint(spec)}"
                if key in npz.files:
                    return np.array(npz[key])
        except Exception:
            pass
        return None

    def _cache_save_embedding(method, params, spec, coords, ctx=None):
        """Persist coords to the shared npz cache (keyed by method+params+fp).
        Existing entries are preserved so multiple methods coexist. Guarded by a
        lock because the background precompute writes from a worker thread while the
        on-demand builds may write from the main thread."""
        path = _embedding_cache_path(ctx)
        if path is None:
            return
        key = f"{method}__{params}__{_data_fingerprint(spec)}"
        with _embed_cache_lock:
            existing = {}
            if path.exists():
                try:
                    npz = np.load(path, allow_pickle=False)
                    existing = {k: np.array(npz[k]) for k in npz.files}
                except Exception:
                    pass
            existing[key] = coords.astype(np.float32)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                np.savez(path, **existing)
            except Exception as e:
                print(f"[cache] failed to save embedding: {e}")

    # ----- Embedding params + fit (single source of truth) --------------
    # Both the on-demand _build_umap/_build_tsne AND the background precompute use
    # these, so their cache keys (params_str) and fits are guaranteed identical —
    # the precomputed coords are found by the sub-tab that later opens.
    def _embedding_params_str(method, n):
        if method == "umap":
            return "n_neighbors=15_min_dist=0.1"
        if method == "tsne":
            return f"perplexity={int(min(30, max(2, n - 1)))}"
        return ""

    def _embedding_fit(method, spec):
        """Compute 2-D coords for `method` on `spec`. Raises ImportError if the
        backing library is missing (caller decides how to surface it). Pure numpy
        in/out — safe to call on a worker thread."""
        if method == "umap":
            import umap
            return umap.UMAP(n_components=2, random_state=42).fit_transform(spec)
        if method == "tsne":
            from sklearn.manifold import TSNE
            perp = int(min(30, max(2, len(spec) - 1)))
            return TSNE(n_components=2, random_state=42,
                        perplexity=perp).fit_transform(spec)
        raise ValueError(f"unknown embedding method: {method}")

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
                pass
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
                    pass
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
                km = KMeans(n_clusters=K, random_state=42, n_init=10)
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
        get_data = _get_analysis_data if ctx is None else ctx.get_data
        wavenumbers = artifacts.wavenumbers if ctx is None else ctx.wavenumbers
        reg = _embedding_scatters if ctx is None else ctx.scatters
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
        pca = PCA(n_components=n_comp)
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
        get_data = _get_analysis_data if ctx is None else ctx.get_data
        reg = _embedding_scatters if ctx is None else ctx.scatters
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
        get_data = _get_analysis_data if ctx is None else ctx.get_data
        reg = _embedding_scatters if ctx is None else ctx.scatters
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

        Analysis (ctx is None) derives rows from the area-scan artifacts;
        Results (ctx populated) uses the context's own get_data() — which
        already returns the targeted-scan spectra in the same shape."""
        if ctx is None:
            # Legacy Analysis path — unchanged: a bare, fixed-order heatmap.
            spec = artifacts.spectra
            if spec.size == 0:
                lbl = QLabel("No spectra to display.")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                return lbl
            df = artifacts.cells_df
            in_scan_mask = df["scan_class"].isin(["full", "partial"])
            in_scan_ids = df.loc[in_scan_mask, "cell_id"].astype(int).to_numpy()
            id_map = {int(c): k for k, c in enumerate(artifacts.cell_ids)}
            rows = np.array(
                [id_map[c] for c in in_scan_ids if c in id_map], dtype=int,
            )
            if len(rows) == 0:
                lbl = QLabel("No cells in Raman scan area.")
                lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                return lbl
            img_data = np.nan_to_num(spec[rows], nan=0.0)
            wn = artifacts.wavenumbers
            plot = pg.PlotWidget()
            plot.setLabel("bottom", "Raman Shift (cm⁻¹)", **_label_css)
            plot.setLabel("left",   "Cell (in Raman area)", **_label_css)
            plot.getPlotItem().layout.setContentsMargins(15, 10, 15, 10)
            img = pg.ImageItem(img_data, axisOrder="row-major")
            img.setRect(float(wn.min()), 0.0, float(wn.max() - wn.min()),
                        float(img_data.shape[0]))
            try:
                img.setColorMap(pg.colormap.get("magma"))
            except Exception:
                pass
            plot.addItem(img)
            return plot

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
        _art0 = (_explore_ops.get("get_art", lambda: None)() or {})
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
                pass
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
            art = _explore_ops.get("get_art", lambda: None)() or {}
            art_ids = art.get("ids")
            if label == "Cell Area":
                src = art.get("area")
            elif label in ("Band A mean", "Band B mean"):
                _a, _b = _explore_ops.get("band_means", lambda: (None, None))()
                src = _a if label == "Band A mean" else _b
            elif label.startswith("Fluorescence: "):
                src = (art.get("fl") or {}).get(label.split(": ", 1)[1])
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
            if ctx is None:
                spec, ids = _get_analysis_data(); wn = artifacts.wavenumbers
            else:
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
                _grp = _explore_ops.get("get_groups", lambda: {})() or {}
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
            elif ctx is None:
                # Legacy Analysis tab: fixed area-scan A/B module-level sets.
                a = {int(c) for c in group_a_cell_ids}
                b = {int(c) for c in group_b_cell_ids}
            else:  # named groups (Results): distinct user-typed names in _groups
                _grp = _explore_ops.get("get_groups", lambda: {})() or {}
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
                    ("poly+L2", mk("poly", True))]
            ok = []
            for nm, f in cand:                     # keep only variants that construct
                try:
                    f()
                    ok.append((nm, f))
                except Exception:
                    pass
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
                st = _targeting_shared.get("state") or {}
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
                pass
            payload = {
                "wavenumbers": np.asarray(pay["wn"]).tolist(),
                "delta": np.asarray(res.delta).tolist(),
                "p_raw": np.asarray(res.p_raw).tolist(),
                "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                "params": {"grouping": pay["grouping"], "group_a": pay["group_a"],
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
            if pay["sens"] is not None:
                payload["sensitivity_agreement"] = \
                    np.asarray(pay["sens"]["agreement"]).astype(int).tolist()
            _st = _targeting_shared.get("state")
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
        groups = _explore_ops.get("get_groups", lambda: {})() or {}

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
        _art0 = (_explore_ops.get("get_art", lambda: None)() or {})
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
            pass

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
            art = _explore_ops.get("get_art", lambda: None)() or {}
            if label == "Cell Area":
                return np.asarray(art.get("area"), dtype=float)
            if label in ("Band A mean", "Band B mean"):
                bm = _explore_ops.get("band_means", lambda: (None, None))()
                a, b = bm
                return np.asarray(a if label == "Band A mean" else b, dtype=float)
            if label.startswith("Fluorescence: "):
                ch = label.split(": ", 1)[1]
                return np.asarray((art.get("fl") or {}).get(ch), dtype=float)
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
            grp = _explore_ops.get("get_groups", lambda: {})() or {}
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
                st = _targeting_shared.get("state") or {}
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
            st = _targeting_shared.get("state") or {}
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
            st = _targeting_shared.get("state") or {}
            mask = st.get("nucleus_mask")
            if mask is None:
                status.setText("Segment nuclei first (Targeting Setup → "
                               "Segment nuclei), then Run.")
                save_btn.setEnabled(False); return
            psp = _explore_ops.get("get_point_spectra", lambda: None)() or {}
            if not psp:
                status.setText("No per-point spectra — import banded results first.")
                save_btn.setEnabled(False); return
            art = _explore_ops.get("get_art", lambda: None)() or {}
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
            _targeting_shared.get("show_nucleus_points", lambda *_a: None)(disp)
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
                pass
            if pay.get("template") == "correlate":
                payload = {
                    "template": "correlate",
                    "variable": pay["variable"], "direction": pay["direction"],
                    "wavenumbers": np.asarray(pay["wn"]).tolist(),
                    "rho": np.asarray(res.rho).tolist(),
                    "p_raw": np.asarray(res.p_raw).tolist(),
                    "fwer_sig": np.asarray(res.fwer_sig).astype(int).tolist(),
                    "fdr_sig": np.asarray(res.fdr_sig).astype(int).tolist(),
                    "params": {"correction": pay["corr"], "n_perm": pay["n_perm"],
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
                _targeting_shared.setdefault("state", {})
                _st = _targeting_shared.get("state")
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
                    "params": {"correction": pay["corr"], "n_perm": pay["n_perm"],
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
                _targeting_shared.get("state").setdefault(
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
                "params": {"correction": pay["corr"], "n_perm": pay["n_perm"],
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
            _targeting_shared.setdefault("state", {})
            _st = _targeting_shared.get("state")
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
            grp_live = _explore_ops.get("get_groups", lambda: {})() or {}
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
            _artL = _explore_ops.get("get_art", lambda: None)() or {}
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

    # Setup-mode dock list: which docks belong to the Setup view. Mode
    # switching hides everything in this list and shows analysis docks
    # (and vice versa). Image canvas stays visible in both modes.
    _setup_docks = [_spectra_dock, _scatter_dock, _seg_dock]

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

    def _make_analysis_panel(ctx=None, parent=None):
        """Build the [Clustering, Heatmap] tab widget — the shared body of
        both the Analysis tab and the Results tab.

        ``parent`` parents the top QTabWidget immediately so it can never be
        shown as a stray top-level window mid-build (callers pass an already-
        visible holder).

        ``ctx`` is the analysis context. When None, the builders read the
        area-scan artifacts and sync selection to the napari canvas (the
        Analysis tab). When populated it must provide:

            get_data()        -> (spectra[N×W] float, ids[N] int)  or (None, None)
            wavenumbers       -> 1-D cm⁻¹ axis matching spectra columns
            selected          -> set[int]   (mutated in place)
            selected_colors   -> dict[int, rgba01]  (cluster outline colors)
            group_a, group_b  -> set[int]
            refresh()         -> repaint the owning view after selection change
            scatters          -> list   (per-context embedding-scatter registry)
            cache_path()      -> Path | None  (None disables on-disk caching)
            print_diag        -> callable(cid) | None  (optional)

        This is what lets the Results tab reuse the exact same clustering /
        heatmap code against the Explore tab's targeted-scan data."""
        # No-Raman guard: when a ctx is supplied but has no spectra / wavenumbers yet
        # (cells-mode Explore, or a session with no band results), the clustering /
        # heatmap / group-stats builders would crash at construction on the missing
        # wavenumber axis (plot.plot(None,…), wn.min()), and the exception — swallowed
        # by the deferred build — left Results permanently blank. Show a placeholder
        # instead so Results always renders something useful.
        if ctx is not None:
            try:
                _sp0, _ = ctx.get_data()
            except Exception:
                _sp0 = None
            if _sp0 is None or getattr(ctx, "wavenumbers", None) is None:
                _ph = QWidget(parent); _phl = QVBoxLayout(_ph)
                _lbl0 = QLabel("No Raman spectra loaded yet.\n\nLoad band results in "
                               "Targeting Setup (or collect a band), then reopen "
                               "Results — the clustering, heatmap, and Group Stats "
                               "tabs analyze the acquired Raman spectra.")
                _lbl0.setWordWrap(True)
                _lbl0.setStyleSheet("color:#666; padding:28px; font-size:13px;")
                _phl.addWidget(_lbl0); _phl.addStretch(1)
                return _ph
        tabs = QTabWidget(parent)
        _ask_tab = _build_ask_widget(ctx)
        tabs.addTab(_ask_tab, "Ask")
        tabs.addTab(_build_clustering_widget(ctx), "Clustering")
        tabs.addTab(_build_heatmap_widget(ctx),    "Heatmap")
        tabs.addTab(_build_group_stats_widget(ctx), "Group Stats")
        # Refresh the Ask tab's pickers when switched to, AND remember the last-open
        # tab so returning to Results (which rebuilds the panel) reopens it.
        def _on_analysis_tab_changed(_i):
            _results_tab_state["top"] = int(_i)
            if _i == tabs.indexOf(_ask_tab):
                _rf = getattr(_ask_tab, "_ask_refresh", None)
                if callable(_rf):
                    _rf()
        tabs.currentChanged.connect(_on_analysis_tab_changed)
        _want_top = _results_tab_state.get("top", 0)
        if 0 <= _want_top < tabs.count():
            tabs.setCurrentIndex(_want_top)
        # Wider so a square scatter (~520 px) fits with room for scree + controls.
        tabs.setMinimumWidth(720)
        return tabs

    _analysis_holder = {"holder": None, "built": False}

    def _ensure_analysis_dock():
        """Create the Analysis dock *shell* (an empty docked holder). Called
        once at startup while the main window is still hidden, so the
        add_dock_widget() doesn't flash as a floating window the first time
        the user switches to Analysis. The heavy clustering/heatmap content is
        built lazily on first entry (see _populate_analysis_dock)."""
        if _analysis_windows:
            return _analysis_windows[0]
        holder = QWidget()
        _hl = QVBoxLayout(holder)
        _hl.setContentsMargins(0, 0, 0, 0)
        holder.setMinimumWidth(720)
        dock = viewer.window.add_dock_widget(
            holder, area="right", name="Analysis",
        )
        _analysis_holder["holder"] = holder
        _analysis_windows.append(dock)
        return dock

    def _populate_analysis_dock():
        """Build the clustering/heatmap panel into the dock shell on first
        entry — keeps cold start fast for users who never open Analysis."""
        if _analysis_holder["built"]:
            return
        _analysis_holder["built"] = True
        _h = _analysis_holder["holder"]
        _h.layout().addWidget(_make_analysis_panel(parent=_h))

    def _set_active_mode_style(active):
        """Prepend a ● to the active menubar action. setFont(bold) is
        unreliable on QMenuBar (system style overrides), so we mark the
        active mode by mutating the label text instead — works everywhere.
        The leading `&` preserves the Alt+S / Alt+A keyboard accelerator."""
        _setup_action.setText("● &Setup" if active == "Setup" else "&Setup")
        _analysis_action.setText("● &Analysis" if active == "Analysis" else "&Analysis")
        _targeting_setup_action.setText(
            "● &Targeting Setup" if active == "Targeting Setup" else "&Targeting Setup")
        _explore_action.setText(
            "● &Explore" if active == "Explore" else "&Explore")
        _results_action.setText(
            "● &Results" if active == "Results" else "&Results")
        _help_action.setText("● &Help" if active == "Help" else "&Help")

    # Targeting Setup runs as a *full-window* mode: entering it swaps napari's
    # central canvas out for the Targeting Setup panel (config + BF image), so
    # the colorful cell canvas isn't shown and the config sits flush at the
    # window's left edge. Switching to any other mode restores the canvas.
    _central_swap = {"napari": None, "active": False}
    # Persistent, permanently-hidden holder that OWNS every swapped-out central
    # widget. takeCentralWidget() only transfers ownership to the caller — it does
    # NOT reparent — so the outgoing widget is left parentless, and per Qt "a
    # widget without a parent widget is always an independent window". On Windows
    # that hidden top-level keeps its own backing store and can flush ghost /
    # doubled pixels over the real window on re-expose (alt-tab back, restore).
    # Reparenting the outgoing widget into this hidden holder gives it a real Qt
    # parent, so it can never be a top-level and can never paint as a ghost. The
    # holder is a child of the main window and is never shown.
    _swap_holder = QWidget(viewer.window._qt_window)
    _swap_holder.hide()

    def _stash(cur):
        """Park a swapped-out central widget under the hidden holder so it is NOT
        a stray parentless top-level (the root cause of the ghosted/doubled
        panels after the window is occluded and re-exposed)."""
        if cur is not None:
            cur.setParent(_swap_holder)      # off None → owned, hidden child
            cur.setVisible(False)

    def _show_central_override(widget):
        """Put `widget` in the main window's central area. The first time, the
        napari canvas is stashed (not destroyed); subsequent calls swap one
        full-window override (e.g. Targeting Setup) for another (e.g. Explore)
        without losing the canvas reference."""
        qtw = viewer.window._qt_window
        cur = qtw.takeCentralWidget()        # napari canvas OR a prior override
        if cur is widget:                    # already showing it — re-add, done
            qtw.setCentralWidget(widget)
            widget.setVisible(True)
            _central_swap["active"] = True
            return
        if not _central_swap["active"]:
            # `cur` is napari's own canvas — stash it (retained, not deleted).
            _central_swap["napari"] = cur
        # else: `cur` is the previous override, kept alive by its *_windows list.
        _stash(cur)                          # park under the hidden holder
        qtw.setCentralWidget(widget)
        widget.setVisible(True)
        _central_swap["active"] = True

    def _restore_napari_central():
        """Undo _show_targeting_setup_central: put napari's canvas back as the
        central widget. No-op if Targeting Setup isn't currently shown."""
        qtw = viewer.window._qt_window
        if not _central_swap["active"]:
            return
        cur = qtw.takeCentralWidget()        # the override (kept alive by its *_windows list)
        _stash(cur)                          # park under the hidden holder, not None
        if _central_swap["napari"] is not None:
            qtw.setCentralWidget(_central_swap["napari"])
            _central_swap["napari"].setVisible(True)
        _central_swap["active"] = False

    def _switch_to_setup():
        # Restore the canvas (in case we're leaving Targeting Setup), hide
        # analysis + targeting docks, then show setup docks.
        _restore_napari_central()
        for d in _analysis_windows:
            d.setVisible(False)
        for d in _setup_docks:
            d.setVisible(True)
        _set_active_mode_style("Setup")

    def _switch_to_analysis():
        _restore_napari_central()
        for d in _setup_docks:
            d.setVisible(False)
        dock = _ensure_analysis_dock()
        dock.setVisible(True)
        dock.raise_()
        _set_active_mode_style("Analysis")
        # Build heavy content AFTER the dock is shown, so the panel's widgets are
        # created as children of an already-visible parent (no stray top-level
        # flash) and the dock paints immediately.
        QTimer.singleShot(0, _populate_analysis_dock)

    # Help mode — full-window, like Targeting Setup / Explore / Results: clicking
    # Help swaps the central area to the app help document (built once, reused).
    _help_holder = {"widget": None}

    def _switch_to_help():
        for d in _setup_docks:
            d.setVisible(False)
        for d in _analysis_windows:
            d.setVisible(False)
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

    _setup_action    = _menubar.addAction("&Setup")
    _analysis_action = _menubar.addAction("&Analysis")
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

    _setup_action.triggered.connect(_switch_to_setup)
    _analysis_action.triggered.connect(_switch_to_analysis)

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
            pass
    try:
        _threading.Thread(target=_prewarm_analysis_imports, daemon=True).start()
    except Exception as _exc:
        print(f"[analysis] import pre-warm skipped: {_exc}", flush=True)

    # Targeting Setup action is wired to its switch fn further below, once the
    # switch fn (which depends on the panel builder) is defined.
    _set_active_mode_style("Setup")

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

    def _menu_save_session():
        _open_targeting_setup_window()       # ensure panel + handlers exist
        op = _targeting_session_ops.get("save")
        if op:
            op()

    def _menu_load_session():
        _switch_to_targeting_setup()         # build + show the panel, then load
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
                pass

        def _prune_file_menu():
            for _act in _file_menu.actions():
                _act.setVisible(_act in _session_acts)
            _square_menu_corners()

        _prune_file_menu()
        try:
            _file_menu.aboutToShow.connect(_prune_file_menu)
        except Exception:
            pass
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

    def _open_targeting_setup_window():
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import (
            QMainWindow, QWidget, QSplitter, QVBoxLayout, QHBoxLayout,
            QPushButton, QLabel, QDoubleSpinBox, QSpinBox, QLineEdit,
            QFileDialog, QCheckBox, QPlainTextEdit, QFrame, QSizePolicy,
            QFormLayout, QGroupBox, QScrollArea,
        )
        from skimage.io import imread as _imread
        import numpy as _np

        # ---- Singleton guard ------------------------------------------------
        # Returns the existing dock so the caller (_switch_to_targeting_setup)
        # can re-show it without rebuilding the panel.
        if _targeting_setup_windows:
            return _targeting_setup_windows[0][0]

        import landmarks as _lmk
        import app_state as _app_state
        # ---- State ----------------------------------------------------------
        # The runtime state is an AppState mapping (roadmap E11 dict-view shim): it behaves like the
        # legacy dict for every _state[...] access, but the AnalysisState concern is now a typed
        # source of truth (see app_state.AppState). Seeded here with the initial keys; the other
        # ~77 keys grow lazily. Published by identity to the Explore/Results bridge just below.
        _state = _app_state.AppState.from_runtime({
            "bf_img": None,          # (H, W) float grayscale numpy array
            "bf_path": None,         # str path
            # Calibration landmarks: a growing list of
            #   {"label": str, "pixel": [x, y] | None, "stage": [x, y] | None}.
            # Generalizes the old fixed 4 grid corners — EVERY complete
            # (pixel + stage) landmark feeds the least-squares fit, and their
            # convex hull is the region within which targets are exported (no
            # extrapolation past the outer fiducials). Defaults to the 4 corner
            # labels (the recommended, best-spread fiducials).
            "landmarks": _lmk.default_corner_landmarks(),
            # Index of the landmark whose pixel the next image-click fills; None
            # → the first landmark still missing a pixel.
            "active_landmark": None,
            # Display-only view mirroring (helps match the Raman objective's
            # orientation vs the Keyence acquisition). These flip the pyqtgraph
            # VIEW axes, not the image data, so clicks/cells/landmarks and the
            # exported stage coordinates are unaffected.
            "view_flip_h": False,
            "view_flip_v": False,
            # Display-only view rotation in degrees (0 / 90 / 180 / 270),
            # applied to the pyqtgraph viewport (not the data).
            "view_rot": 0,
        })
        # Publish the live state object so the Explore panel can read the
        # currently loaded BF / labels / scan. Identity matters: the AppState
        # instance itself is shared (never a snapshot).
        _targeting_shared["state"] = _state
        _CORNER_LABELS = _lmk.CORNER_LABELS   # legacy alias (a few log lines)

        # ---- Helper: run cellpose -------------------------------------------
        def _run_cellpose_setup(bf):
            from cellpose import models as cellpose_models
            if hasattr(cellpose_models, "CellposeModel"):
                model = cellpose_models.CellposeModel(gpu=False)
                masks, *_ = model.eval(bf, diameter=None)
            else:
                model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
                masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
            return masks.astype(_np.int32)

        # ---- Panel skeleton -------------------------------------------------
        # `central` is the docked content. It accepts BF image drops directly
        # (drop handler patched below once _load_bf is defined).
        central = _DropWidget(on_drop=None)
        central.setMinimumWidth(900)
        outer_layout = QHBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Horizontal)
        outer_layout.addWidget(splitter)

        # ---- LEFT PANEL (controls) -----------------------------------------
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        # Both side panels share one fixed width so they render equal; 390px is
        # wide enough that the widest content (the compact section-2 landmark row,
        # ~330px + margins) never compresses, so the horizontal scrollbar is off.
        _SIDE_PANEL_W = 390
        left_scroll.setMinimumWidth(_SIDE_PANEL_W)
        left_scroll.setMaximumWidth(_SIDE_PANEL_W)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(10)
        left_scroll.setWidget(left_widget)

        # ---- RIGHT PANEL (pyqtgraph image view) -----------------------------
        # Originally tried napari embedded as a sub-widget; the OpenGL canvas
        # refused to render when the viewer was created with show=False. We
        # already use pyqtgraph throughout this app (spectra panel, scatter)
        # — it embeds cleanly with zero GL-context drama. Image + click +
        # overlay scatters are all we need.
        import pyqtgraph as _pg_setup
        plot = _pg_setup.PlotWidget()
        plot.setBackground('w')
        plot.setAspectLocked(True)
        plot.invertY(True)            # image origin at top-left (standard)
        plot.hideAxis('left')
        plot.hideAxis('bottom')
        plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # The image, the corner-click scatter, and the result scatters
        # all live in this single plot.
        # Big mosaics are shown as a small precomputed overview (see _load_bf),
        # mapped onto the full-res coordinate box, with full-res detail composited
        # on zoom-in (_lod_update_single). autoDownsample here is only a safe
        # default before the first load. Display only — the full-res array in
        # _state["bf_img"] still drives segmentation/analysis.
        _bf_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=True)
        plot.addItem(_bf_item)
        # Whole-slide detail overlay: when a stitched mosaic is loaded, the base
        # _bf_item shows the downsampled overview; this item shows full-resolution
        # pixels for the currently-visible region (loaded on zoom from the tiles),
        # so zooming in reveals native 20x detail without holding the whole
        # gigapixel mosaic in memory. Sits just above the overview.
        _bf_detail = _pg_setup.ImageItem(axisOrder='row-major')
        _bf_detail.setZValue(1)
        plot.addItem(_bf_detail)
        # Full-res region currently loaded into _bf_detail (x0,y0,x1,y1 in full-res
        # px), or None. Lets the LOD updater skip a re-crop while the viewport is
        # still inside the loaded native-pixel region — keeps short pans sharp.
        _lod_detail_region = {"box": None}
        # Fluorescence overlay: the single collapsed FL channel, colorized via a
        # colour+alpha LUT (dark = transparent so the BF shows through; bright =
        # the chosen colour) at an adjustable opacity. Sits above the BF, below
        # the coverage / cell-marker overlays.
        _fl_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=True)
        _fl_item.setZValue(2)
        _fl_item.setVisible(False)
        plot.addItem(_fl_item)
        # Collection-coverage overlay: an RGBA image (same size as the BF) that
        # tints each cell's footprint by status (measured / remaining / not
        # targeted). Sits above the BF but below the corner/target markers.
        # autoDownsample MUST stay False: the coverage RGBA is built at OVERVIEW
        # resolution and mapped onto the full-res box via setRect (see
        # _show_coverage_image / _build_coverage_rgba), so pyqtgraph never
        # re-downsamples a full-res (up to gigapixel) RGBA on every zoom/pan frame —
        # which is what made the BF sluggish once acquired data populated the fills.
        _coverage_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=False)
        _coverage_item.setZValue(5)
        _coverage_item.setVisible(False)   # superseded by the vector status fills below
        plot.addItem(_coverage_item)
        # Vector status fills: one filled QGraphicsPathItem per status colour, built
        # from each cell's stored outline polygon (see _render_cell_fills). Unlike the
        # legacy overview-RGBA ImageItem these hug the outline exactly and stay crisp
        # at any zoom — same idea as the nucleus fill. z=5 (above BF, below markers).
        import cell_fill as _cfill
        from qtpy.QtGui import (QColor as _QC_cf, QBrush as _QBr_cf, QPen as _QPen_cf)
        from qtpy.QtWidgets import QGraphicsPathItem as _QGP_cf
        from qtpy.QtCore import Qt as _Qt_cf
        _cell_fill_items = {}
        for _s, _rgba in _cfill.STATUS_COLORS.items():
            _cfi = _QGP_cf()
            _cfi.setBrush(_QBr_cf(_QC_cf(int(_rgba[0]), int(_rgba[1]),
                                         int(_rgba[2]), int(_rgba[3]))))
            _cfi.setPen(_QPen_cf(_Qt_cf.NoPen))
            _cfi.setZValue(5)
            _cfi.setVisible(False)
            plot.addItem(_cfi)
            _cell_fill_items[_s] = _cfi
        # Focal-band overlay: iso-Z bands from the fitted focus surface (toggle).
        # autoDownsample=False for the same reason — the band fill is an overview-
        # resolution RGBA mapped via setRect in _refresh_band_overlay.
        _band_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                 autoDownsample=False)
        _band_overlay_item.setZValue(4)
        _band_overlay_item.setVisible(False)
        plot.addItem(_band_overlay_item)
        # Nucleus-segmentation overlay (aiSEGcell). Same overview-RGBA + setRect
        # mechanism as _coverage_item/_band_overlay_item so pan/zoom never
        # re-downsamples a gigapixel RGBA. Above coverage (z=5) so nuclei read
        # on top of cell-status tints. Hidden until a mask is computed.
        _nucleus_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                    autoDownsample=False)
        _nucleus_overlay_item.setZValue(6)
        _nucleus_overlay_item.setVisible(False)
        plot.addItem(_nucleus_overlay_item)
        # Nucleus fill + outline as ONE vector path (fill and outline share the exact
        # same full-res contour, so they always coincide at any zoom — unlike a
        # downsampled ImageItem fill). Pen/brush/opacity come from Display-layers.
        from qtpy.QtWidgets import QGraphicsPathItem as _QGPath
        _nucleus_outline_item = _QGPath()
        _nucleus_outline_item.setZValue(7)
        _nucleus_outline_item.setVisible(False)
        plot.addItem(_nucleus_outline_item)
        # Manual (hand-drawn) nuclei: a cyan outline drawn on top of the magenta
        # all-nuclei path so hand-edited nuclei read distinctly (provenance).
        _nucleus_manual_item = _QGPath()
        _nucleus_manual_item.setZValue(9)
        _nucleus_manual_item.setVisible(False)
        plot.addItem(_nucleus_manual_item)
        # Selected-nucleus highlight (bright white) shown while Edit-nuclei is on.
        _nuc_sel_item = _QGPath()
        _nuc_sel_item.setZValue(10)
        _nuc_sel_item.setVisible(False)
        plot.addItem(_nuc_sel_item)
        # Selected-band outline: a smooth, thick vector line drawn over the fill
        # (fast to update per click; antialiased, so it reads as a clean edge).
        _band_sel_edge_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 235, 0), width=4))
        _band_sel_edge_item.setZValue(8)
        plot.addItem(_band_sel_edge_item)
        _corners_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('white', width=2),
            brush=_pg_setup.mkBrush('red'),
            size=18, symbol='o', pxMode=True,
        )
        plot.addItem(_corners_item)
        # Above _bf_detail (z=1) so placed landmark markers stay visible when
        # zoomed in — the high-res detail crop would otherwise paint over them.
        _corners_item.setZValue(10)
        # Segmented-cell centroids from the full-mosaic segmentation (shown in
        # overview coordinates). Small green dots above the BF.
        _mosaic_cells_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(0, 220, 0, 180),
            size=6, symbol='o', pxMode=True,
        )
        _mosaic_cells_item.setZValue(6)
        plot.addItem(_mosaic_cells_item)
        # Preview of the per-cell SAMPLE points (Points/cell > 1): cyan, small,
        # above the green centroids. Only populated when "Preview sample points"
        # is ticked; shows exactly where the export would place each cell's points.
        _sample_pts_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(0, 200, 255, 220),
            size=4, symbol='o', pxMode=True)
        _sample_pts_item.setZValue(7)
        plot.addItem(_sample_pts_item)
        # Nuclear/cytoplasm point-label overlay (Phase 2). Populated when the Ask
        # "Nuclear vs cytoplasm" template runs; magenta = nuclear, cyan = cytoplasm.
        _nucleus_points_item = _pg_setup.ScatterPlotItem(
            pen=None, size=5, symbol='o', pxMode=True)
        _nucleus_points_item.setZValue(8)
        _nucleus_points_item.setVisible(False)
        plot.addItem(_nucleus_points_item)
        # Yellow cell outlines (Cellpose boundaries), drawn BELOW the green dots
        # so the centroids stay visible. One curve holds every cell polygon,
        # NaN-separated (connect='finite' skips the gaps) for a single fast draw.
        _mosaic_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen('y', width=1), connect='finite',
        )
        _mosaic_outlines_item.setZValue(5)
        plot.addItem(_mosaic_outlines_item)
        # Hand-edited (manual-provenance) cell outlines render CYAN so they stand
        # out from the yellow auto (Cellpose) outlines.
        _mosaic_manual_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((0, 220, 220), width=1), connect='finite')
        _mosaic_manual_outlines_item.setZValue(5)
        plot.addItem(_mosaic_manual_outlines_item)
        # Selected-cell highlight (white, thick) for the Edit-cells mode.
        _cell_sel_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 255, 255), width=3))
        _cell_sel_item.setZValue(9)
        plot.addItem(_cell_sel_item)
        # Excluded cells (artifacts the user clicked to remove) render PURPLE —
        # dot + outline — so they're clearly marked and reversible; they are
        # omitted from the WITec point list. Same z-levels as the included items.
        _EXCL_PURPLE = (170, 40, 220)
        _mosaic_excl_dots_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(*_EXCL_PURPLE, 210),
            size=6, symbol='o', pxMode=True,
        )
        _mosaic_excl_dots_item.setZValue(6)
        plot.addItem(_mosaic_excl_dots_item)
        _mosaic_excl_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen(_EXCL_PURPLE, width=1), connect='finite',
        )
        _mosaic_excl_outlines_item.setZValue(5)
        plot.addItem(_mosaic_excl_outlines_item)
        # Region-excluded cells (under a hand-drawn FL-debris polygon) render GREY
        # — distinct from the purple manual artifact-clicks — at the same z-levels.
        _REGION_GREY = (150, 150, 150)
        _mosaic_region_dots_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(*_REGION_GREY, 220),
            size=6, symbol='o', pxMode=True)
        _mosaic_region_dots_item.setZValue(6)
        plot.addItem(_mosaic_region_dots_item)
        _mosaic_region_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen(_REGION_GREY, width=1), connect='finite')
        _mosaic_region_outlines_item.setZValue(5)
        plot.addItem(_mosaic_region_outlines_item)
        # FL-debris exclusion polygons: committed ones stay visible (red); the
        # in-progress one being drawn (orange) with its vertex dots.
        _region_polys_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((220, 50, 50), width=2), connect='finite')
        _region_polys_item.setZValue(7)
        plot.addItem(_region_polys_item)
        # Include ("keep only these areas") polygons — committed ones stay green.
        # Shares the in-progress draw items (_region_draw_*) with the exclude
        # tool since only one draw mode is active at a time.
        _include_polys_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((40, 180, 60), width=2), connect='finite')
        _include_polys_item.setZValue(7)
        plot.addItem(_include_polys_item)
        _region_draw_line = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 140, 0), width=2))
        _region_draw_line.setZValue(8)
        plot.addItem(_region_draw_line)
        _region_draw_dots = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(255, 140, 0), size=8, pxMode=True)
        _region_draw_dots.setZValue(8)
        plot.addItem(_region_draw_dots)
        _region_inprog = {"verts": []}
        # Polygon outline — connects the 4 corners (TL → TR → BR → BL → TL)
        # so the ROI boundary is visually unambiguous. Empty until 4 corners
        # are clicked. Wrapped in try/except so a pyqtgraph version quirk
        # creating the curve item doesn't break the whole window — we'd just
        # lose the dashed boundary line, the rest still works.
        try:
            _polygon_item = _pg_setup.PlotCurveItem(
                pen=_pg_setup.mkPen('red', width=2),
            )
            plot.addItem(_polygon_item)
            _polygon_item.setZValue(8)   # above _bf_detail (z=1) when zoomed in
        except Exception as _exc:
            print(f"[Targeting Setup] WARNING: polygon-outline item failed to "
                  f"create ({_exc}). Will proceed without it.", flush=True)
            _polygon_item = None
        # pxMode=False → `size` is in DATA units (image pixels). This is just
        # the initial size; _update_dot_sizes() (defined below) recomputes it on
        # every zoom/resize — roughly constant on-screen when zoomed in, capped
        # at a fraction of the average cell when zoomed out. (Corner markers
        # above stay pxMode=True so they remain easy click targets at any zoom.)
        _TARGET_DOT_PX = 6
        _cells_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush('yellow'),
            size=_TARGET_DOT_PX, symbol='o', pxMode=False,
        )
        plot.addItem(_cells_item)
        _cells_item.setZValue(6)     # above _bf_detail (z=1) when zoomed in
        _blanks_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0),  # orange
            size=_TARGET_DOT_PX, symbol='s', pxMode=False,   # square = blank
        )
        plot.addItem(_blanks_item)
        _blanks_item.setZValue(6)    # above _bf_detail (z=1) when zoomed in
        # Blank/background spots from the mosaic export — orange squares in SCREEN
        # pixels (pxMode) so they are always visible (unlike _blanks_item, whose
        # size scales with zoom). Mirrors the Explore _ex_blanks item.
        _ts_blanks = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0), size=11, symbol='s', pxMode=True)
        _ts_blanks.setZValue(7)
        plot.addItem(_ts_blanks)
        # Draggable error circle (radius = worst-case targeting error in px),
        # hidden until 'Show error circle'. Drag it over a cell to compare the
        # positioning wobble to the cell size.
        _err_circle = _pg_setup.CircleROI(
            [0, 0], [10, 10], movable=True,
            pen=_pg_setup.mkPen((255, 70, 70), width=2))
        try:
            while _err_circle.handles:           # make it move-only (no resize)
                _err_circle.removeHandle(0)
        except Exception:
            pass
        _err_circle.setZValue(9)
        _err_circle.setVisible(False)
        plot.addItem(_err_circle)
        # Movable + rotatable physical scale bar. A plain zero-height ROI can't be
        # grabbed (zero-area hit shape) and can't rotate, so subclass it: draw a solid
        # line via the pen, pad the boundingRect + fatten shape() so it's easy to drag,
        # and add a rotate handle. Length stays physical (no scale handles).
        class _ScaleBarROI(_pg_setup.ROI):
            def _bar_len(self):
                try:
                    return float(self.state['size'][0])
                except Exception:
                    return 0.0

            def boundingRect(self):
                from qtpy.QtCore import QRectF as _QRF_sb
                _w = self._bar_len()
                _pad = max(_w * 0.06, 10.0)   # vertical grab margin (local coords)
                _hm = 2.0
                # The pen is cosmetic (constant device thickness); its extent in DATA
                # units grows as you zoom out. Pad the rect by the stroke's data-space
                # half-width so a zoomed-out bar never leaves a 1px repaint trail.
                try:
                    _ph = self.pixelHeight(); _pw = self.pixelWidth()
                    if _ph:
                        _pad = max(_pad, 8.0 * float(_ph))
                    if _pw:
                        _hm = max(_hm, 6.0 * float(_pw))
                except Exception:
                    pass
                return _QRF_sb(-_hm, -_pad, _w + 2.0 * _hm, 2.0 * _pad)

            def shape(self):
                from qtpy.QtGui import (QPainterPath as _QPP_sb,
                                        QPainterPathStroker as _QPPS_sb)
                from qtpy.QtCore import QPointF as _QPt_sb
                _w = self._bar_len()
                _p = _QPP_sb()
                _p.moveTo(_QPt_sb(0.0, 0.0)); _p.lineTo(_QPt_sb(_w, 0.0))
                _st = _QPPS_sb(); _st.setWidth(max(_w * 0.08, 12.0))
                return _st.createStroke(_p)

            def paint(self, p, *args):
                from qtpy.QtCore import QPointF as _QPt_sb2
                p.setPen(getattr(self, 'currentPen', self.pen))
                _w = self._bar_len()
                p.drawLine(_QPt_sb2(0.0, 0.0), _QPt_sb2(_w, 0.0))
        _sb_pen = _pg_setup.mkPen((255, 255, 255), width=6)
        try:
            _sb_pen.setCosmetic(True)   # constant on-screen thickness at any zoom
        except Exception:
            pass
        # resizable=False + no scale handles => the physical length can't be dragged
        # out of calibration; only the rotate handle (below) and body-drag move it.
        _scalebar_roi = _ScaleBarROI([0, 0], [100, 0], movable=True, resizable=False,
                                     pen=_sb_pen)
        _scalebar_roi.addRotateHandle([1.0, 0.5], [0.5, 0.5])  # rotate about midpoint
        _scalebar_roi.setZValue(11)
        _scalebar_roi.setVisible(False)
        plot.addItem(_scalebar_roi)
        _scalebar_text = _pg_setup.TextItem("", color=(255, 255, 255),
                                            anchor=(0.5, 1.2))
        _scalebar_text.setZValue(11)
        _scalebar_text.setVisible(False)
        plot.addItem(_scalebar_text)
        # Draggable laser-spot circle: diameter = diffraction-limited Airy disk
        # (1.22·λ/NA) for the chosen objective. Green to read as the 532 nm
        # laser; hidden until 'Show laser spot'. Drag it over a cell to compare
        # the Raman measurement footprint to the cell size.
        _laser_circle = _pg_setup.CircleROI(
            [0, 0], [10, 10], movable=True,
            pen=_pg_setup.mkPen((30, 200, 30), width=2))
        try:
            while _laser_circle.handles:         # make it move-only (no resize)
                _laser_circle.removeHandle(0)
        except Exception:
            pass
        _laser_circle.setZValue(9)
        _laser_circle.setVisible(False)
        plot.addItem(_laser_circle)
        viewer_widget = plot

        # ---- RIGHT PANEL: collection coverage ------------------------------
        # After cells are targeted and (partially) measured on the instrument,
        # load the WITec scan file here to see which targeted cells have a
        # spectrum vs which remain.
        cov_scroll = QScrollArea()
        cov_scroll.setWidgetResizable(True)
        cov_scroll.setMinimumWidth(_SIDE_PANEL_W)   # equal to left_scroll
        cov_scroll.setMaximumWidth(_SIDE_PANEL_W)
        cov_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cov_widget = QWidget()
        cov_layout = QVBoxLayout(cov_widget)
        cov_layout.setContentsMargins(10, 10, 10, 10)
        cov_layout.setSpacing(10)
        cov_scroll.setWidget(cov_widget)

        grp_cov = QGroupBox("5. Collection coverage")
        grp_cov_layout = QVBoxLayout(grp_cov)

        btn_load_scan = QPushButton("Load Raman scan file…")
        btn_load_scan.setToolTip(
            "Load the WITec scan export (the spectra CSV) collected from this "
            "point list. Cells with a spectrum are shown green; targeted cells "
            "still missing a spectrum are red; other segmented cells are gray."
        )
        grp_cov_layout.addWidget(btn_load_scan)

        lbl_cov_legend = QLabel(
            "<span style='color:#00b400'>■</span> measured&nbsp;&nbsp;"
            "<span style='color:#e02828'>■</span> remaining&nbsp;&nbsp;"
            "<span style='color:#999999'>■</span> not targeted"
        )
        lbl_cov_legend.setTextFormat(Qt.TextFormat.RichText)
        grp_cov_layout.addWidget(lbl_cov_legend)

        lbl_cov_counts = QLabel("(no scan loaded)")
        lbl_cov_counts.setWordWrap(True)
        lbl_cov_counts.setStyleSheet("color: gray;")
        grp_cov_layout.addWidget(lbl_cov_counts)

        btn_export_remaining = QPushButton("Export remaining targets…")
        btn_export_remaining.setToolTip(
            "Write a new point_list.csv containing only the targeted cells that "
            "do NOT yet have a spectrum, so you can resume collection."
        )
        btn_export_remaining.setEnabled(False)
        grp_cov_layout.addWidget(btn_export_remaining)

        cov_layout.addWidget(grp_cov)

        # ---- 4. Focal Z-banding (right panel) -------------------------------
        from qtpy.QtWidgets import QDoubleSpinBox as _QDSB, QListWidget as _QLW
        grp_fb = QGroupBox("4. Focal Z-banding")
        grp_fb_l = QVBoxLayout(grp_fb)
        _fb_tol_row = QWidget(); _fb_tol_h = QHBoxLayout(_fb_tol_row)
        _fb_tol_h.setContentsMargins(0, 0, 0, 0)
        _fb_tol_h.addWidget(QLabel("Band ± tol:"))
        band_tol_spin = _QDSB()
        band_tol_spin.setRange(0.1, 50.0); band_tol_spin.setSingleStep(0.5)
        band_tol_spin.setValue(1.0); band_tol_spin.setSuffix(" µm")
        band_tol_spin.setKeyboardTracking(False)
        band_tol_spin.setToolTip("Focus tolerance; band width = 2×this, set-Z = "
                                 "band centre. Changing this recomputes bands and "
                                 "CLEARS collection state.")
        _fb_tol_h.addWidget(band_tol_spin)
        grp_fb_l.addWidget(_fb_tol_row)
        btn_compute_bands = QPushButton("Compute bands")
        grp_fb_l.addWidget(btn_compute_bands)
        lbl_fb_status = QLabel("Bands: click “Compute bands”.")
        lbl_fb_status.setWordWrap(True)
        lbl_fb_status.setStyleSheet("font-size: 11px; color: #333;")
        grp_fb_l.addWidget(lbl_fb_status)
        chk_show_bands = QCheckBox("Show bands on image")
        grp_fb_l.addWidget(chk_show_bands)
        chk_band_click = QCheckBox("Highlight band (click a region)")
        chk_band_click.setToolTip("When on, click a band region on the image (or a "
                                  "row below) to highlight that band. Export via a "
                                  "band's Export button.")
        grp_fb_l.addWidget(chk_band_click)

        def _toggle_band_click(on):
            _state["band_click_mode"] = bool(on)
            if on:                                   # keep click modes exclusive
                for _cm in (chk_exclude_mode, chk_region_mode, chk_include_mode,
                            chk_blank_mode):
                    try:
                        _cm.setChecked(False)
                    except Exception:
                        pass
        chk_band_click.toggled.connect(_toggle_band_click)
        grp_fb_l.addWidget(QLabel("Bands (set-Z · #cells · status):"))
        band_list = _QLW()
        band_list.setToolTip(
            "Click a band to highlight it on the image; use its Export button to "
            "export that band (and open the file location).")
        # No scroll-inside-a-scroll: the right panel already scrolls. Turn OFF this
        # list's own scrollbars; _refresh_band_list sizes it to fit all rows so the
        # outer panel is what scrolls.
        band_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        band_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The selected band is shown by our own light-blue row background
        # (_apply_band_row_highlight); suppress Qt's native selection paint + focus
        # rect so there is no second, differently-timed "selection shadow".
        band_list.setStyleSheet(
            "QListWidget { outline: 0; }"
            "QListWidget::item:selected { background: transparent; }")
        grp_fb_l.addWidget(band_list)

        def _on_band_row_clicked(_item=None):
            # Row click HIGHLIGHTS only; export is the per-row Export button.
            _bp = _state.get("band_plan")
            if _bp is None:
                return
            _row = band_list.currentRow()
            if 0 <= _row < len(_bp["plan"].bands):
                _select_band(_bp["plan"].bands[_row].index)
        band_list.itemClicked.connect(_on_band_row_clicked)
        btn_export_remaining_bands = QPushButton("Export all remaining bands")
        grp_fb_l.addWidget(btn_export_remaining_bands)
        cov_layout.insertWidget(cov_layout.count() - 1, grp_fb)

        def _refresh_band_list():
            from qtpy.QtWidgets import QListWidgetItem as _QLWI
            from qtpy.QtCore import QSize as _QSize_bl
            band_list.blockSignals(True)
            band_list.clear()
            bp = _state.get("band_plan")
            _sel = _state.get("selected_band")
            _sel_row = -1
            _row_h = 0
            if bp is not None:
                done = _state.get("bands_collected") or set()
                exp = _state.get("bands_exported") or set()
                ts = _state.get("band_timestamps") or {}
                bnpts = _state.get("band_npts") or {}
                for _i, _b in enumerate(bp["plan"].bands):
                    _nc = len(bp["band_cells"].get(_b.index, []))
                    _bn = bnpts.get(int(_b.index))     # points/cell this band used
                    _bn_s = f"  · {_bn} pts/cell" if _bn else ""
                    if _b.index in done:
                        _when = ts.get(int(_b.index))
                        _mk = ("✓ complete" + _bn_s
                               + (f"  {_when}" if _when else ""))
                        _col = "#0a8a0a"
                    elif _b.index in exp:
                        _mk = "exported" + _bn_s; _col = "#b8860b"
                    else:
                        _mk = "remaining"; _col = "#444"
                    _is_sel = (_sel is not None and int(_b.index) == int(_sel))
                    # Each row is [label | Export button]. Clicking the row only
                    # HIGHLIGHTS the band (see _on_band_row_clicked); the button is
                    # the only thing that exports.
                    _row = QWidget()
                    _row.setObjectName("bandrow")
                    if _is_sel:                       # highlight the selected band
                        _row.setStyleSheet("#bandrow { background: #cfe0ff; }")
                    _rl = QHBoxLayout(_row)
                    _rl.setContentsMargins(6, 2, 6, 2)
                    _rl.setSpacing(6)
                    _lbl = QLabel(f"#{_b.index:02d}  z {_b.set_z_um:+.1f} µm  "
                                  f"{_nc} cells  —  {_mk}")
                    _lbl.setStyleSheet(f"color: {_col};")
                    _rl.addWidget(_lbl, 1)
                    _btn = QPushButton("Export")
                    _btn.setMaximumWidth(64)
                    _btn.setToolTip("Export this band's cells as a WITec point "
                                    "list and open the file location.")
                    _btn.clicked.connect(
                        lambda _=False, _bi=int(_b.index):
                        _export_band_from_button(_bi))
                    _rl.addWidget(_btn)
                    _item = _QLWI()
                    band_list.addItem(_item)
                    # Width 0 (not the row's full sizeHint width): the list has its
                    # horizontal scrollbar OFF, so if any row's content (e.g. a long
                    # "✓ complete … <timestamp>" label) is wider than the viewport,
                    # a full-width sizeHint makes the LIST size every row to that
                    # width and pushes the right-pinned Export button off-screen for
                    # ALL rows. A 0-width hint lets rows stretch to the viewport so
                    # the Export button stays visible; the long label clips instead.
                    _item.setSizeHint(_QSize_bl(0, _row.sizeHint().height()))
                    band_list.setItemWidget(_item, _row)
                    _row_h = max(_row_h, _row.sizeHint().height())
                    if _is_sel:
                        _sel_row = _i
            band_list.blockSignals(False)
            if _sel_row >= 0:
                band_list.setCurrentRow(_sel_row)    # indicate the selected band
            # Size the list to fit ALL rows so the outer panel scrolls, not this
            # sub-list (no scroll-inside-a-scroll).
            _cnt = band_list.count()
            if _cnt:
                _rh = _row_h or band_list.sizeHintForRow(0) or 28
                band_list.setFixedHeight(
                    _rh * _cnt + 2 * band_list.frameWidth() + 4)
            else:
                band_list.setFixedHeight(24)
            # Refresh the acquisition time estimate (per-band cells changed). Via a
            # _state slot because this function also runs during the initial UI
            # build, before the acquisition section (and its callback) exist.
            _acb = _state.get("_update_acq_estimate")
            if _acb:
                _acb()

        def _refresh_band_list_soon():
            # Rebuild on the NEXT event-loop turn. Used from row / Export-button
            # click handlers because _refresh_band_list clears the list — which
            # destroys the very row widget (and button) being clicked; doing that
            # synchronously inside the click is a use-after-free.
            from qtpy.QtCore import QTimer as _QTz
            _QTz.singleShot(0, _refresh_band_list)

        def _confirm_band_recompute():
            """If mid-run export/collection tracking exists, WARN before a recompute
            that could renumber the bands and clear it. Returns True to proceed. No
            prompt on a first/fresh compute (nothing to lose)."""
            _exp = _state.get("bands_exported") or set()
            _col = _state.get("bands_collected") or set()
            if not (_exp or _col or (_state.get("band_npts") or {})):
                return True
            from qtpy.QtWidgets import QMessageBox as _QMB
            _r = _QMB.question(
                None, "Recompute focal bands?",
                f"You have {len(_exp)} exported and {len(_col)} collected band(s) "
                "tracked for this acquisition.\n\nRecomputing the bands (which a "
                "tolerance / gate / exclusion change triggers) can RENUMBER them and "
                "clear that per-band export / collection / points-per-cell tracking. "
                "What is cleared is recorded to the band audit trail (saved with the "
                "session) either way.\n\nContinue and recompute?",
                _QMB.StandardButton.Yes | _QMB.StandardButton.Cancel,
                _QMB.StandardButton.Cancel)
            return _r == _QMB.StandardButton.Yes

        def _on_compute_bands():
            # Synchronous busy indicator (same _show_loading/_hide_loading pattern
            # the sample-points preview uses): fitting the surface + evaluating it
            # on the overlay grid takes a beat, and the follow-up touches Qt widgets
            # (overlay setImage, band list), so we keep it on the main thread with
            # the modal dialog rather than a worker thread.
            if not _confirm_band_recompute():
                # Cancelled → revert the tolerance spinner to the active plan's value
                # so the spinner and the (unchanged) plan stay consistent.
                _bp0 = _state.get("band_plan")
                if _bp0 is not None:
                    band_tol_spin.blockSignals(True)
                    band_tol_spin.setValue(float(_bp0.get("tolerance_um",
                                                          band_tol_spin.value())))
                    band_tol_spin.blockSignals(False)
                return
            _show_loading("Computing focal bands …")
            try:
                ok, note = _compute_band_plan()
                lbl_fb_status.setText(note if ok else ("⚠ " + note))
                _refresh_band_list()
                _refresh_band_overlay()  # defined later; resolved at call time
                if chk_preview_pts.isChecked():   # re-scope preview to new bands
                    _update_sample_preview()
            finally:
                _hide_loading()
        btn_compute_bands.clicked.connect(_on_compute_bands)

        def _on_show_bands_toggled(*_a):
            if not chk_show_bands.isChecked():
                _refresh_band_overlay()      # just hides the item; cheap
                return
            _show_loading("Rendering focal bands …")   # rebuilds the grid
            try:
                _refresh_band_overlay()
            finally:
                _hide_loading()
        chk_show_bands.toggled.connect(_on_show_bands_toggled)

        def _on_tol_changed(*_a):
            # Recompute; _compute_band_plan drops the per-band lifecycle state itself
            # when the band layout changes (which a tolerance change always does).
            _on_compute_bands()
        band_tol_spin.valueChanged.connect(_on_tol_changed)

        def _on_export_remaining():
            bp = _state.get("band_plan")
            if bp is None:
                _log("[bands] compute bands first.")
                return
            done = _state.get("bands_collected") or set()
            exp = _state.get("bands_exported") or set()
            todo = [b.index for b in bp["plan"].bands
                    if b.index not in done and b.index not in exp]
            for _bi in todo:
                _log("[bands] " + _export_one_band(_bi))
            _state.analysis.invalidate(fill_only=True)   # exported-status changed → re-tint fill only
            _refresh_band_list()
            _refresh_band_overlay()
            _log(f"[bands] exported {len(todo)} remaining band(s).")
            _reveal_folder(_state.get("point_list_path"))
        btn_export_remaining_bands.clicked.connect(_on_export_remaining)

        btn_load_band_result = QPushButton("Load band result…")
        btn_load_band_result.setToolTip(
            "After acquiring a band, load its WITec result file: the app marks that "
            "band COMPLETE and its cells measured. Load bands in any order.")
        grp_fb_l.addWidget(btn_load_band_result)

        def _on_load_band_result():
            from qtpy.QtWidgets import QFileDialog
            _f, _s = QFileDialog.getOpenFileName(
                None, "Load a band result file", "",
                "WITec export (*.csv *.txt);;All files (*)")
            if _f:
                _log("[bands] " + _load_band_result(_f))
        btn_load_band_result.clicked.connect(_on_load_band_result)
        cov_layout.addStretch(1)

        splitter.addWidget(left_scroll)
        splitter.addWidget(viewer_widget)
        splitter.addWidget(cov_scroll)
        # Config + coverage strips stay narrow at the edges; the image panel
        # absorbs all extra width so the BF renders large.
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([_SIDE_PANEL_W, 1900, _SIDE_PANEL_W])

        # ---- Section 1: Load BF -------------------------------------------
        grp1 = QGroupBox("1. Load Bright Field image")
        grp1_layout = QVBoxLayout(grp1)

        btn_open_bf = QPushButton("Open file…")
        grp1_layout.addWidget(btn_open_bf)

        lbl_bf_filename = QLabel("(no file loaded)")
        lbl_bf_filename.setWordWrap(True)
        lbl_bf_filename.setStyleSheet("color: gray;")
        grp1_layout.addWidget(lbl_bf_filename)

        left_layout.addWidget(grp1)

        # ---- Display: brightness / contrast (non-destructive view controls) --
        from qtpy.QtWidgets import QSlider as _QSlider, QComboBox as _QCombo
        from qtpy.QtCore import Qt as _QtBC

        def _hrow(*ws):
            _w = QWidget(); _h = QHBoxLayout(_w)
            _h.setContentsMargins(0, 0, 0, 0)
            for _x in ws:
                _h.addWidget(_x)
            return _w

        # Colorized fluorescence LUTs: dark → transparent (BF shows through),
        # bright → the chosen colour. Default blue (Hoechst is usually blue).
        _FL_COLORS = {"blue": (40, 90, 255), "green": (0, 220, 0),
                      "magenta": (230, 0, 230), "cyan": (0, 210, 210),
                      "red": (255, 40, 40), "gray": (235, 235, 235)}

        def _fl_lut(color_name):
            r, g, b = _FL_COLORS.get(color_name, _FL_COLORS["blue"])
            lut = _np.zeros((256, 4), dtype=_np.ubyte)
            lut[:, 0] = r; lut[:, 1] = g; lut[:, 2] = b
            lut[:, 3] = _np.arange(256, dtype=_np.ubyte)   # alpha ∝ intensity
            return lut

        grp_bc = QGroupBox("Display")
        grp_bc_layout = QVBoxLayout(grp_bc)

        # Layer visibility toggles: Bright Field / Fluorescence (both on = overlay).
        tgl_bf = QPushButton("Bright Field"); tgl_bf.setCheckable(True)
        tgl_bf.setChecked(True)
        tgl_fl = QPushButton("Fluorescence 1"); tgl_fl.setCheckable(True)
        tgl_fl.setEnabled(False)
        grp_bc_layout.addWidget(_hrow(tgl_bf, tgl_fl))

        # View mirroring — orientation aid ONLY. The Keyence images the slide from
        # below (inverted objective) while the Raman images it from above, so the
        # BF/FL view is mirrored vs what you see driving the Raman stage. These
        # buttons flip the pyqtgraph VIEW axes (not the pixel data), mirroring the
        # BF + FL + every overlay (cells, landmarks, hull, laser) together. Clicks
        # still map to the true image pixel, so recorded landmarks and exported
        # stage coordinates are unchanged. (The plot's baseline is invertY=True so
        # the image origin sits top-left; a vertical flip toggles that.)
        def _apply_view_flip():
            try:
                vb = plot.getViewBox()
                vb.invertX(bool(_state.get("view_flip_h")))
                vb.invertY(not bool(_state.get("view_flip_v")))
            except Exception:
                pass
        btn_flip_h = QPushButton("⇋ Mirror H"); btn_flip_h.setCheckable(True)
        btn_flip_h.setToolTip("Mirror the view left–right to match the Raman "
                              "objective. Display only — does not change recorded "
                              "coordinates.")
        btn_flip_v = QPushButton("⇅ Flip V"); btn_flip_v.setCheckable(True)
        btn_flip_v.setToolTip("Flip the view top–bottom to match the Raman "
                              "objective. Display only — does not change recorded "
                              "coordinates.")

        def _on_flip_h(on):
            _state["view_flip_h"] = bool(on); _apply_view_flip()

        def _on_flip_v(on):
            _state["view_flip_v"] = bool(on); _apply_view_flip()
        btn_flip_h.toggled.connect(_on_flip_h)
        btn_flip_v.toggled.connect(_on_flip_v)
        grp_bc_layout.addWidget(_hrow(btn_flip_h, btn_flip_v))

        # Rotate the view in 90° steps (also display-only). Unlike the flips (which
        # are ViewBox axis inversions), this rotates the pyqtgraph VIEWPORT, which
        # pyqtgraph resets on every resize — so the current rotation is re-applied
        # one event-loop turn after each resize. mapSceneToView is unaffected by
        # the viewport rotation, so clicks still resolve to the true image pixel.
        from qtpy.QtWidgets import QGraphicsView as _QGV
        try:
            plot.setTransformationAnchor(_QGV.ViewportAnchor.AnchorViewCenter)
        except Exception:
            pass

        def _apply_view_rot():
            try:
                plot.resetTransform()
                _r = int(_state.get("view_rot", 0)) % 360
                if _r:
                    plot.rotate(_r)
            except Exception:
                pass

        def _on_rotate():
            _state["view_rot"] = (int(_state.get("view_rot", 0)) + 90) % 360
            _apply_view_rot()
        btn_rotate = QPushButton("⟳ Rotate 90°")
        btn_rotate.setToolTip("Rotate the view 90° to match the Raman camera. "
                              "Display only — does not change recorded coordinates.")
        btn_rotate.clicked.connect(_on_rotate)
        grp_bc_layout.addWidget(btn_rotate)
        # pyqtgraph resets the viewport transform on resize → re-apply after.
        plot.getViewBox().sigResized.connect(
            lambda *a: QTimer.singleShot(0, _apply_view_rot))
        # Re-apply the WHOLE view orientation (flips + rotation) when the Targeting
        # Setup panel is re-shown (e.g. returning from Explore). The central-widget
        # swap resets the viewport rotation and sigResized doesn't reliably re-fire,
        # so the BF would otherwise come back mis-rotated. The switch handler calls
        # this (deferred) after re-adding the panel.
        _targeting_shared["reapply_orient"] = lambda: (_apply_view_flip(),
                                                       _apply_view_rot())

        # FL colour + overlay opacity (meaningful once an FL image is loaded).
        fl_color_combo = _QCombo()
        for _cn in _FL_COLORS:
            fl_color_combo.addItem(_cn)
        sld_fl_opacity = _QSlider(_QtBC.Orientation.Horizontal)
        sld_fl_opacity.setRange(0, 100); sld_fl_opacity.setValue(70)
        grp_bc_layout.addWidget(_hrow(QLabel("FL colour"), fl_color_combo))
        grp_bc_layout.addWidget(QLabel("FL opacity"))
        grp_bc_layout.addWidget(sld_fl_opacity)

        # Brightness / contrast, applied to whichever image is selected here. Each
        # image keeps its own values (stored in _bc_vals, persisted per session).
        bc_target_combo = _QCombo()
        bc_target_combo.addItem("Bright Field", "bf")
        bc_target_combo.addItem("Fluorescence", "fl")
        grp_bc_layout.addWidget(_hrow(QLabel("Adjusting"), bc_target_combo))
        sld_bright = _QSlider(_QtBC.Orientation.Horizontal)
        sld_bright.setRange(-100, 100); sld_bright.setValue(0)
        sld_contrast = _QSlider(_QtBC.Orientation.Horizontal)
        sld_contrast.setRange(-100, 100); sld_contrast.setValue(0)
        grp_bc_layout.addWidget(QLabel("Brightness"))
        grp_bc_layout.addWidget(sld_bright)
        grp_bc_layout.addWidget(QLabel("Contrast"))
        grp_bc_layout.addWidget(sld_contrast)
        _btn_bc_reset = QPushButton("Reset")
        grp_bc_layout.addWidget(_btn_bc_reset)
        left_layout.addWidget(grp_bc)

        # Per-image brightness/contrast slider values (persisted per session).
        _bc_vals = {"bf": [0, 0], "fl": [0, 0]}

        def _bc_target():
            return bc_target_combo.currentData() or "bf"

        def _levels_for(which):
            base = _state.get("bf_base_levels" if which == "bf"
                              else "fl_base_levels")
            if not base:
                return None
            lo0, hi0 = base
            mid = 0.5 * (lo0 + hi0); width = max(1e-6, hi0 - lo0)
            b = _bc_vals[which][0] / 100.0
            c = _bc_vals[which][1] / 100.0
            w = width * (1.0 - 0.85 * c) if c >= 0 else width * (1.0 - 2.0 * c)
            m = mid - b * 0.5 * width          # +brightness lifts the window
            lo = m - 0.5 * w; hi = m + 0.5 * w
            if hi <= lo:
                hi = lo + 1.0
            return (lo, hi)

        def _apply_levels(which):
            lv = _levels_for(which)
            if lv is None:
                return
            try:
                if which == "bf":
                    _bf_item.setLevels(lv)
                    if getattr(_bf_detail, "image", None) is not None:
                        _bf_detail.setLevels(lv)
                elif getattr(_fl_item, "image", None) is not None:
                    _fl_item.setLevels(lv)
            except Exception:
                pass

        def _on_bc_slider(_=None):
            which = _bc_target()
            _bc_vals[which] = [sld_bright.value(), sld_contrast.value()]
            _apply_levels(which)

        def _on_bc_target_changed(_=None):
            which = _bc_target()
            for _s, _v in ((sld_bright, _bc_vals[which][0]),
                           (sld_contrast, _bc_vals[which][1])):
                _s.blockSignals(True); _s.setValue(int(_v)); _s.blockSignals(False)

        def _reset_bc():
            which = _bc_target()
            _bc_vals[which] = [0, 0]
            for _s in (sld_bright, sld_contrast):
                _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
            _apply_levels(which)

        def _apply_bc():
            """Re-apply both images' stored B/C (after a load / session restore)."""
            _apply_levels("bf"); _apply_levels("fl")

        def _on_toggle_layers(_=None):
            _bf_item.setVisible(tgl_bf.isChecked())
            _bf_detail.setVisible(tgl_bf.isChecked())
            _fl_item.setVisible(tgl_fl.isChecked()
                                and getattr(_fl_item, "image", None) is not None)

        def _on_fl_color(_=None):
            _fl_item.setLookupTable(_fl_lut(fl_color_combo.currentText()))

        def _on_fl_opacity(_=None):
            _fl_item.setOpacity(sld_fl_opacity.value() / 100.0)

        sld_bright.valueChanged.connect(_on_bc_slider)
        sld_contrast.valueChanged.connect(_on_bc_slider)
        bc_target_combo.currentIndexChanged.connect(_on_bc_target_changed)
        _btn_bc_reset.clicked.connect(_reset_bc)
        tgl_bf.toggled.connect(_on_toggle_layers)
        tgl_fl.toggled.connect(_on_toggle_layers)
        fl_color_combo.currentTextChanged.connect(_on_fl_color)
        sld_fl_opacity.valueChanged.connect(_on_fl_opacity)
        _fl_item.setLookupTable(_fl_lut("blue"))
        _fl_item.setOpacity(0.70)

        # ---- Section 2: Calibration landmarks ------------------------------
        # A landmark table (pixel ↔ WITec stage µm). Every complete landmark
        # feeds the least-squares fit; their convex hull bounds the export. Rows
        # are built by _rebuild_landmark_table() (defined below with the corner
        # helpers); here we just make the container widgets + buttons.
        grp2 = QGroupBox("2. Landmarks (pixel ↔ stage µm)")
        grp2_layout = QVBoxLayout(grp2)
        lbl_next_corner = QLabel("Next: (load BF first)")
        lbl_next_corner.setStyleSheet("font-weight: bold;")
        lbl_next_corner.setWordWrap(True)
        grp2_layout.addWidget(lbl_next_corner)
        _lm_hdr = QWidget(); _lm_hdr_l = QHBoxLayout(_lm_hdr)
        _lm_hdr_l.setContentsMargins(0, 0, 0, 0); _lm_hdr_l.setSpacing(4)
        for _lt, _lw in (("name", 48), ("pixel", 36), ("stage X", 60),
                         ("stage Y", 60), ("focus Z", 60), ("resid", 38)):
            _hl = QLabel(_lt); _hl.setStyleSheet("color: gray; font-size: 11px;")
            _hl.setMinimumWidth(_lw); _lm_hdr_l.addWidget(_hl)
        _lm_hdr_l.addStretch(1)
        grp2_layout.addWidget(_lm_hdr)
        _lm_table = QWidget(); _lm_table_l = QVBoxLayout(_lm_table)
        _lm_table_l.setContentsMargins(0, 0, 0, 0); _lm_table_l.setSpacing(2)
        grp2_layout.addWidget(_lm_table)
        _lm_row_widgets = []   # parallel to _state["landmarks"]; refs per row
        _btn_add_lm = QPushButton("Add landmark")
        _btn_add_lm.setToolTip("Add a landmark, then click the image at the exact "
                               "feature and type the WITec stage X/Y you read "
                               "there. More well-spread points ⇒ a better fit.")
        _btn_quick_corners = QPushButton("Quick-add 4 corners")
        _btn_quick_corners.setToolTip("Reset to the 4 grid-corner landmarks "
                                      "(best spread); place + type each.")
        btn_reset_corners = QPushButton("Clear all")
        _lm_btn_row = QWidget(); _lm_btn_l = QHBoxLayout(_lm_btn_row)
        _lm_btn_l.setContentsMargins(0, 0, 0, 0)
        _lm_btn_l.addWidget(_btn_add_lm); _lm_btn_l.addWidget(_btn_quick_corners)
        _lm_btn_l.addWidget(btn_reset_corners)
        grp2_layout.addWidget(_lm_btn_row)
        cov_layout.insertWidget(0, grp2)

        # ---- Section 3: Fit accuracy & laser spot --------------------------
        # Stage µm are now typed per-landmark in the section-2 table; this
        # section just reports the aggregate fit + the laser-spot / error tools.
        grp3 = QGroupBox("3. Fit accuracy & laser spot")
        grp3_layout = QFormLayout(grp3)
        grp3_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # The four corner coords remain a handy test default; ticking fills the
        # stage of the first ≤4 landmarks, unticking clears them.
        _STAGE_TEST_DEFAULTS = [
            (-531.7, -1506.4),   # BL
            (-531.6, 288.2),     # TL
            (1263.0, 287.9),     # TR
            (1263.0, -1506.4),   # BR
        ]

        chk_test_defaults = QCheckBox("Fill test defaults (temp)")

        def _on_toggle_test_defaults(_checked):
            lms = _state["landmarks"]
            if chk_test_defaults.isChecked():
                for i, (xd, yd) in enumerate(_STAGE_TEST_DEFAULTS):
                    if i < len(lms):
                        lms[i]["stage"] = [float(xd), float(yd)]
            else:
                for i in range(min(len(_STAGE_TEST_DEFAULTS), len(lms))):
                    lms[i]["stage"] = None
            _rebuild_landmark_table()
            _refresh_fit_accuracy()

        chk_test_defaults.toggled.connect(_on_toggle_test_defaults)
        grp3_layout.addRow(chk_test_defaults)
        lbl_fit_accuracy = QLabel("Fit accuracy: place ≥3 landmarks + stage "
                                  "coords.")
        lbl_fit_accuracy.setWordWrap(True)
        lbl_fit_accuracy.setStyleSheet("color: gray;")
        grp3_layout.addRow(lbl_fit_accuracy)
        btn_err_circle = QPushButton("Show error circle")
        btn_err_circle.setCheckable(True)
        btn_err_circle.setToolTip(
            "Draw a draggable red circle whose radius is the worst-case targeting "
            "error (px). Drag it over a cell to compare the wobble to the cell.")
        grp3_layout.addRow(btn_err_circle)

        # --- Laser-spot footprint (diffraction-limited Airy disk = 1.22·λ/NA) -
        from qtpy.QtWidgets import QComboBox as _QComboLS, QLineEdit as _QLineLS
        from qtpy.QtGui import QDoubleValidator as _QDVLS
        _laser_nm = float((cfg.get("maps") or [{}])[0].get("laser_nm", 532))
        laser_obj_combo = _QComboLS()
        laser_obj_combo.setToolTip(f"Raman laser: {_laser_nm:.0f} nm")
        # (label, NA). Add objectives here as their NA is characterised; the spot
        # math + circle work unchanged. Working distances are informational only
        # (not used in the 1.22·λ/NA spot calc):
        #   20×: NA 0.50.
        #   50×: Zeiss LD EC Epiplan-Neofluar DIC, 50×/0.55, WD 9.1 mm.
        # Labels are just the magnification — the NA shows in its own box beside
        # the combo, so repeating "(NA 0.50)" here only widened the dropdown.
        for _oname, _ona in [("20×", 0.50),
                             ("50×", 0.55)]:
            laser_obj_combo.addItem(_oname, _ona)
        # Keep the combo narrow so it does NOT force the right panel wider than
        # its scroll area (which clipped the stage-coordinate fields), and so the
        # NA box sits right next to it instead of being pushed off the edge.
        laser_obj_combo.setSizeAdjustPolicy(
            _QComboLS.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        laser_obj_combo.setMinimumContentsLength(4)
        laser_obj_combo.setMaximumWidth(64)
        na_edit = _QLineLS("0.50")
        na_edit.setValidator(_QDVLS(0.01, 2.0, 3))
        na_edit.setMaximumWidth(64)
        na_edit.setAlignment(Qt.AlignmentFlag.AlignRight)
        na_edit.setToolTip("Objective numerical aperture. Spot Ø = 1.22 × λ / NA.")
        # Objective + NA on ONE spanning row (single-arg addRow): a two-arg
        # addRow would put a long label in the form's shared label column and
        # widen every row (including the stage coords), overflowing the panel.
        _laser_row = QWidget()
        _laser_row_l = QHBoxLayout(_laser_row)
        _laser_row_l.setContentsMargins(0, 0, 0, 0)
        _laser_row_l.setSpacing(4)
        _laser_row_l.addWidget(QLabel("Obj:"))
        _laser_row_l.addWidget(laser_obj_combo)      # no stretch → stays narrow
        _laser_row_l.addWidget(QLabel("NA:"))
        _laser_row_l.addWidget(na_edit)
        _laser_row_l.addStretch(1)                   # slack collects right of NA
        grp3_layout.addRow(_laser_row)
        lbl_laser_spot = QLabel("Spot: enter NA")
        lbl_laser_spot.setWordWrap(True)
        lbl_laser_spot.setStyleSheet("color: gray;")
        grp3_layout.addRow(lbl_laser_spot)
        btn_laser_spot = QPushButton("Show laser spot")
        btn_laser_spot.setCheckable(True)
        btn_laser_spot.setToolTip(
            "Draw a draggable green circle the size of the diffraction-limited "
            "laser spot (1.22·λ/NA). Drag it over a cell to compare the Raman "
            "footprint to the cell.")
        grp3_layout.addRow(btn_laser_spot)

        def _read_stage_pairs():
            """[[x, y], …] stage µm for the COMPLETE landmarks (both pixel +
            stage), in the same order as _corner_pts(); None if fewer than 3."""
            comp = _lmk.complete_landmarks(_state["landmarks"])
            if len(comp) < 3:
                return None
            return [[float(lm["stage"][0]), float(lm["stage"][1])] for lm in comp]

        def _refresh_fit_accuracy():
            """Fit over the complete landmarks and report RMS + per-landmark
            residuals (worst highlighted in its table row) so a mistyped coord is
            easy to spot. Publishes µm/px early (Explore Cell Area axis). Needs ≥3
            complete landmarks (pixel + stage)."""
            lms = _state["landmarks"]
            comp = _lmk.complete_landmarks(lms)
            bf = _state.get("bf_img")
            for rw in _lm_row_widgets:                    # clear residual cells
                rw["res"].setText("—")
                rw["res"].setStyleSheet("color: gray; font-size: 11px;")
            if len(comp) < 3 or bf is None:
                lbl_fit_accuracy.setText(
                    f"Fit accuracy: need ≥3 complete landmarks "
                    f"(have {len(comp)}) + a BF image.")
                lbl_fit_accuracy.setStyleSheet("color: gray;")
                lbl_fit_accuracy.setToolTip("")
                return
            try:
                from landmark_fit import fit_pixel_to_stage as _fps
                _tc = cfg.get("targeting", {})
                P, S = _lmk.landmark_arrays(lms)
                cal = _fps(P, S,
                           min_landmarks=int(_tc.get("landmark_min_count", 3)),
                           source_size=bf.shape, auto_flip=True)
            except Exception as exc:
                lbl_fit_accuracy.setText(f"Fit accuracy: could not fit — {exc}")
                lbl_fit_accuracy.setStyleSheet("color: #b00;")
                return
            umpp = abs(cal.transform.a)
            if umpp:
                _state["um_per_px"] = umpp        # calibrate early (Explore axis)
            rms_um = float(cal.rms_residual_um)
            rms_px = rms_um / umpp if umpp else float("nan")
            res = list(cal.residuals_um)
            worst_um = float(max((abs(r) for r in res), default=rms_um))
            worst_px = worst_um / umpp if umpp else float("nan")
            _state["_fit_worst_px"] = worst_px    # error-circle radius
            # Map residuals back to the COMPLETE landmarks' table rows (in order).
            comp_idx = [i for i, lm in enumerate(lms)
                        if lm.get("pixel") is not None
                        and lm.get("stage") is not None]
            worst_k = int(_np.argmax([abs(r) for r in res])) if res else -1
            for k, gi in enumerate(comp_idx):
                if gi < len(_lm_row_widgets) and k < len(res):
                    _lm_row_widgets[gi]["res"].setText(f"{res[k]:.2f}")
                    _lm_row_widgets[gi]["res"].setStyleSheet(
                        ("color: #b00; font-weight: bold;" if k == worst_k
                         else "color: #444;") + " font-size: 11px;")
            adp = _state.get("avg_cell_diam_px")
            _pct = (f" ≈ {100.0 * rms_px / adp:.0f}% of a cell"
                    if adp and adp > 0 else "")
            _max = float(_tc.get("landmark_max_rms_residual_um", 5.0))
            ok = rms_um <= _max
            lbl_fit_accuracy.setText(
                f"Fit RMS: {rms_um:.2f} µm ({rms_px:.1f} px{_pct}) over "
                f"{len(comp)} landmarks; worst {worst_um:.2f} µm"
                + ("" if ok else " — high, recheck a landmark/coord")
                + (f"; flip '{cal.flip_axis}'" if cal.flip_axis else ""))
            lbl_fit_accuracy.setStyleSheet(
                "color: #0a8a0a;" if ok else "color: #b00; font-weight: bold;")
            try:
                _pc = "   ".join(f"{lms[gi]['label']}: {res[k]:.2f} µm"
                                 for k, gi in enumerate(comp_idx) if k < len(res))
                lbl_fit_accuracy.setToolTip(
                    f"Per-landmark residual —\n{_pc}\nscale: {umpp:.4f} µm/px")
            except Exception:
                pass
            _update_err_circle()
            try:                                  # laser spot shares the µm/px
                _refresh_laser_label(); _update_laser_circle()
            except Exception:
                pass

        def _update_err_circle():
            r = _state.get("_fit_worst_px")
            if not _err_circle.isVisible() or not r or r <= 0:
                return
            p = _err_circle.pos(); s = _err_circle.size()
            cx = p.x() + s.x() / 2.0; cy = p.y() + s.y() / 2.0
            _err_circle.setSize([2 * r, 2 * r], update=False)
            _err_circle.setPos([cx - r, cy - r])

        def _toggle_err_circle(on):
            r = _state.get("_fit_worst_px")
            if on and (not r or r <= 0):
                _log("Pick the 4 corners + stage coords first (no fit yet).",
                     color="orange")
                btn_err_circle.blockSignals(True)
                btn_err_circle.setChecked(False)
                btn_err_circle.blockSignals(False)
                return
            if on:
                vr = plot.getViewBox().viewRange()   # centre in the CURRENT view
                cx = (vr[0][0] + vr[0][1]) / 2.0
                cy = (vr[1][0] + vr[1][1]) / 2.0
                _err_circle.setSize([2 * r, 2 * r], update=False)
                _err_circle.setPos([cx - r, cy - r])
            _err_circle.setVisible(bool(on))
            btn_err_circle.setText("Hide error circle" if on
                                   else "Show error circle")
        btn_err_circle.toggled.connect(_toggle_err_circle)

        # ---- Laser-spot circle: Airy-disk diameter = 1.22·λ/NA --------------
        def _laser_na():
            try:
                v = float(na_edit.text())
                return v if v > 0 else None
            except (ValueError, TypeError):
                return None

        def _laser_spot_diam_um():
            """Diffraction-limited spot diameter (µm), or None if NA invalid."""
            na = _laser_na()
            return (1.22 * (_laser_nm / 1000.0) / na) if na else None

        def _laser_spot_radius_px():
            """Spot radius in BF pixels, or None if no calibration / NA yet."""
            d = _laser_spot_diam_um()
            umpp = _state.get("um_per_px")
            if not d or not umpp or umpp <= 0:
                return None
            return (d / 2.0) / umpp

        def _refresh_laser_label():
            d = _laser_spot_diam_um()
            if not d:
                lbl_laser_spot.setText("Spot: enter NA")
                lbl_laser_spot.setStyleSheet("color: gray;")
                return
            r = _laser_spot_radius_px()
            px = f"  ({2 * r:.1f} px)" if r else "  (run fit for px)"
            lbl_laser_spot.setText(f"{_laser_nm:.0f} nm spot Ø {d:.2f} µm{px}")
            lbl_laser_spot.setStyleSheet("color: #0a6a0a;")

        def _update_laser_circle():
            r = _laser_spot_radius_px()
            if not _laser_circle.isVisible() or not r or r <= 0:
                return
            p = _laser_circle.pos(); s = _laser_circle.size()
            cx = p.x() + s.x() / 2.0; cy = p.y() + s.y() / 2.0
            _laser_circle.setSize([2 * r, 2 * r], update=False)
            _laser_circle.setPos([cx - r, cy - r])

        def _toggle_laser_circle(on):
            r = _laser_spot_radius_px()
            if on and (not r or r <= 0):
                _log("Pick 4 corners + stage coords first (need µm/px to size "
                     "the laser spot).", color="orange")
                btn_laser_spot.blockSignals(True)
                btn_laser_spot.setChecked(False)
                btn_laser_spot.blockSignals(False)
                return
            if on:
                vr = plot.getViewBox().viewRange()   # centre in the CURRENT view
                cx = (vr[0][0] + vr[0][1]) / 2.0
                cy = (vr[1][0] + vr[1][1]) / 2.0
                _laser_circle.setSize([2 * r, 2 * r], update=False)
                _laser_circle.setPos([cx - r, cy - r])
            _laser_circle.setVisible(bool(on))
            btn_laser_spot.setText("Hide laser spot" if on else "Show laser spot")

        def _on_laser_obj_changed():
            na = laser_obj_combo.currentData()
            if na is not None:
                na_edit.blockSignals(True)
                na_edit.setText(f"{float(na):.2f}")
                na_edit.blockSignals(False)
            _refresh_laser_label(); _update_laser_circle()

        laser_obj_combo.currentIndexChanged.connect(
            lambda *_: _on_laser_obj_changed())
        na_edit.editingFinished.connect(
            lambda: (_refresh_laser_label(), _update_laser_circle()))
        btn_laser_spot.toggled.connect(_toggle_laser_circle)
        _refresh_laser_label()

        cov_layout.insertWidget(1, grp3)

        # ---- Section 4: Pipeline parameters --------------------------------
        grp4 = QGroupBox("4. Pipeline parameters")
        grp4_layout = QFormLayout(grp4)
        grp4_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # Pixel size is HIDDEN: the spatial scale is taken from the WITec
        # landmark fit (abs(cal.transform.a)), which overrides this value when
        # the pipeline runs. The widget is kept (hidden) so session save/restore
        # and the existing .value() reads still work. Default reflects the
        # calibrated ~0.363 µm/px so any stored value is sane.
        pxsz_spin = QDoubleSpinBox()
        pxsz_spin.setRange(0.001, 100.0)
        pxsz_spin.setDecimals(3)
        pxsz_spin.setSingleStep(0.1)
        pxsz_spin.setValue(0.363)
        pxsz_spin.setParent(grp4)
        pxsz_spin.setVisible(False)

        blank_spin = QSpinBox()
        blank_spin.setRange(0, 100)
        try:
            blank_spin.setValue(int(cfg["targeting"]["blank_count"]))
        except Exception:
            blank_spin.setValue(10)
        grp4_layout.addRow("Blanks:", blank_spin)

        # Sample points per cell: 1 = one target at the cell centre (classic);
        # >1 places deliberate points inside each cell (centre + shape-adaptive
        # spread) for within-cell spatial / gradient sampling. Each point exports
        # as its own WITec target named c{id}_p{k}.
        pts_per_cell_spin = QSpinBox()
        pts_per_cell_spin.setRange(1, 50)
        try:
            pts_per_cell_spin.setValue(int(cfg["targeting"]["points_per_cell"]))
        except Exception:
            pts_per_cell_spin.setValue(5)
        pts_per_cell_spin.setToolTip(
            "How many Raman points to place INSIDE each cell. 1 = cell centre "
            "only. >1 spreads points across the cell (centre + radial spokes for "
            "compact cells, along the spine for spindly ones) so you can measure "
            "within-cell chemical gradients. Points are named c<id>_p0, c<id>_p1, …")
        # NOTE: this spinner is added to the right-panel "Acquisition & time
        # estimate" form (under Accumulations), not here — see that section.

        # Focal-plane XY tiling and the old "export as bands" checkbox are
        # superseded by the interactive focal Z-banding on the right panel
        # ("4. Focal Z-banding"). Keep a hidden, 0-valued focal_tile_spin so older
        # sessions still load (save/restore reference it); it is never shown and
        # never tiles.
        focal_tile_spin = QSpinBox()
        focal_tile_spin.setRange(0, 100000); focal_tile_spin.setValue(0)
        focal_tile_spin.setVisible(False)

        out_csv_edit = QLineEdit()
        out_csv_edit.setPlaceholderText("output/point_list.csv")
        browse_btn = QPushButton("Browse…")
        out_row = QWidget()
        out_row_layout = QHBoxLayout(out_row)
        out_row_layout.setContentsMargins(0, 0, 0, 0)
        out_row_layout.addWidget(out_csv_edit)
        out_row_layout.addWidget(browse_btn)
        grp4_layout.addRow("Output CSV:", out_row)

        def _set_band_results(res):
            """Make `res` the ACTIVE merged Raman analysis source and refresh Explore.
            Shared by the per-band loader and the bulk loader so ANY band-result load
            feeds the analysis and auto-opens the spectral viewer (Explore's
            _maybe_autobuild switches to Raman mode whenever band_results exists). A
            monotonic generation counter makes the token change on every update so the
            rebuild always fires, and stays collision-free across sessions."""
            _state["band_results"] = res
            _state["band_results_gen"] = int(_state.get("band_results_gen", 0)) + 1
            _state["band_results_token"] = (
                f"bandresults:live:{_state['band_results_gen']}:"
                f"{res.spectra.shape[0]}")
            _state["acquired_points_disp"] = None    # new points → recompute overlay
            try:
                _refresh_nucleus_points()
            except Exception:
                pass
            _ab = _explore_ops.get("autobuild")   # refresh Explore if already built
            if _ab:
                try:
                    _ab()
                except Exception as _abe:
                    # This fires on every band load, so a silent failure would leave a
                    # stale/blank viewer with no clue — log it (never raises).
                    _log(f"[bands] Explore refresh after loading Raman data failed: "
                         f"{_abe}", color="orange")

        def _load_band_results(paths):
            """Merge the selected per-band WITec result files into ONE per-cell dataset
            and make it the active Raman analysis, REPLACING whatever was loaded (also
            saved as merged_per_cell_spectra.npz next to them). Because it replaces, the
            bulk loader doubles as the reset/redo path after a wrong per-band add: just
            re-pick the correct full set. (The per-band 'Load band result…' is the
            additive one that accumulates as you collect.) Returns a summary; 'ERROR:
            ...' on failure."""
            if not paths:
                return "ERROR: pick one or more band result files."
            try:
                import pointlist_results as _plr
                _laser = 532.0
                try:
                    _laser = float((cfg.get("maps") or [{}])[0].get(
                        "laser_nm", 532))
                except Exception:
                    pass
                res = _plr.merge_band_results(list(paths), laser_nm=_laser)
            except Exception as exc:
                return f"ERROR: merge failed — {exc}"
            import os as _osld
            _set_band_results(res)
            try:
                _outdir = _osld.path.dirname(list(paths)[0]) or "."
                _npz_path = _osld.path.join(_outdir, "merged_per_cell_spectra.npz")
                _plr.write_merged_npz(res, _npz_path)   # per-cell + per-point + groups
                _state["band_results_npz"] = _npz_path  # session re-hydrates from this
            except Exception as _e:
                return (f"Loaded {res.spectra.shape[0]} cells but npz save "
                        f"failed: {_e}")
            return (f"Merged {len(paths)} band file(s) → {res.spectra.shape[0]} "
                    f"cells × {res.spectra.shape[1]} wn"
                    + (f"; {res.n_duplicates} dup pts" if res.n_duplicates else "")
                    + (f"; {res.n_blanks} blanks" if res.n_blanks else "")
                    + " → merged_per_cell_spectra.npz")

        btn_load_bands = QPushButton("Load band results…")
        btn_load_bands.setToolTip(
            "Pick the per-band WITec result files; merge them into one per-cell "
            "dataset saved as merged_per_cell_spectra.npz next to the files.")

        def _on_load_bands():
            from qtpy.QtWidgets import QFileDialog
            files, _sel = QFileDialog.getOpenFileNames(
                None, "Select band result files", "",
                "WITec export (*.csv *.txt);;All files (*)")
            if files:
                _log(_load_band_results(files))
        btn_load_bands.clicked.connect(_on_load_bands)
        grp4_layout.addRow("", btn_load_bands)

        left_layout.addWidget(grp4)

        # ---- Full-mosaic segmentation (independent of calibration) -----------
        from qtpy.QtWidgets import QHBoxLayout, QSpinBox, QCheckBox
        grp_seg = QGroupBox("Segment cells")
        grp_seg_layout = QVBoxLayout(grp_seg)
        _seg_diam_row = QWidget()
        _seg_diam_h = QHBoxLayout(_seg_diam_row)
        _seg_diam_h.setContentsMargins(0, 0, 0, 0)
        _seg_diam_h.addWidget(QLabel("Cell diameter (px, 0=auto):"))
        seg_mosaic_diam = QSpinBox()
        seg_mosaic_diam.setRange(0, 400); seg_mosaic_diam.setValue(0)  # 0 = auto
        seg_mosaic_diam.setKeyboardTracking(False)
        _seg_diam_h.addWidget(seg_mosaic_diam)
        grp_seg_layout.addWidget(_seg_diam_row)
        btn_segment_mosaic = QPushButton("Segment cells")
        btn_segment_mosaic.setToolTip(
            "Run Cellpose over the loaded Bright Field image to detect cells "
            "(tiled, with a progress bar). Does NOT need the stage calibration — "
            "do that after, then export targets.")
        grp_seg_layout.addWidget(btn_segment_mosaic)
        chk_show_outlines = QCheckBox("Show cell outlines")
        chk_show_outlines.setChecked(True)
        chk_show_outlines.setToolTip(
            "Draw the yellow Cellpose cell boundaries over the image "
            "(green dots mark the centroids).")
        def _toggle_outlines(on):
            _mosaic_outlines_item.setVisible(on)
            _mosaic_excl_outlines_item.setVisible(on)
            _mosaic_region_outlines_item.setVisible(on)
        chk_show_outlines.toggled.connect(_toggle_outlines)
        grp_seg_layout.addWidget(chk_show_outlines)
        _toggle_outlines(chk_show_outlines.isChecked())  # deterministic initial state

        # Toggle showing the per-cell sample points on the BF overlay (cyan dots =
        # exactly what the export places). Created here (next to
        # _update_sample_preview) but ADDED to the right-panel Acquisition form,
        # directly under the Points/cell spinner (see that section).
        chk_preview_pts = QCheckBox("Preview points per cell")
        chk_preview_pts.setToolTip(
            "Show the Raman sample points that WILL be exported: for the banded / "
            "gated cells (coloured by FL gate) once bands are computed, else every "
            "included cell (cyan). Recomputes when you change Points/cell or bands. "
            "Off = hidden.")

        def _invalidate_sample_pts_cache():
            """Drop all cached preview geometry. Call on any mosaic_cells swap
            (re-segmentation or session load): cell ids are re-numbered from
            scratch, so old cached points would be reused for new geometry."""
            _state["sample_pts_cache"] = {}

        def _cached_sample_points(cell, n):
            """Memoized _sample_points_for_cell (see sample_pts_cache.py): full-res
            points keyed by (N, cell_id). First preview at a given N pays the
            compute; every later toggle (exclude, gate colour, band scope, show/hide)
            is a pure cache hit + the cheap ÷fac / brush re-apply."""
            import sample_pts_cache as _spc
            return _spc.cached_points(
                _state.setdefault("sample_pts_cache", {}),
                cell, n, _sample_points_for_cell)

        def _update_sample_preview(*_a):
            try:
                if not chk_preview_pts.isChecked():
                    _sample_pts_item.setData([], [])
                    return
                # Scope to the cells that will actually be exported: the banded /
                # gated cells (coloured by gate) once bands are computed; else fall
                # back to every included cell (cyan) so it still works pre-banding.
                bp = _state.get("band_plan")
                if bp is not None:
                    _cells = bp.get("cells") or []
                    _cgroup = bp.get("cell_group") or {}
                else:
                    _cells = [c for c in (_state.get("mosaic_cells") or [])
                              if not c.get("excluded")]
                    _cgroup = {}
                _n = int(pts_per_cell_spin.value())
                if not _cells:
                    _sample_pts_item.setData([], [])
                    return
                try:
                    _show_loading(f"Placing {_n} points/cell over "
                                  f"{len(_cells)} cells…")
                except Exception:
                    pass
                try:
                    # Display is in overview coords (÷fac), same as the green
                    # centroids — divide our cell-frame points to match.
                    _fac = (_state.get("stitch") or {}).get("overview_factor",
                                                            1) or 1
                    _pal = [(0, 200, 255), (255, 80, 200), (120, 255, 120),
                            (255, 180, 40), (200, 120, 255), (255, 255, 120)]
                    _groups = sorted(
                        {_cgroup.get(int(c.get("id", -1))) for c in _cells}
                        - {None})
                    _gcol = {g: _pal[i % len(_pal)] for i, g in enumerate(_groups)}
                    _brush_cache = {}

                    def _brush_for(_col):
                        _b = _brush_cache.get(_col)
                        if _b is None:
                            _b = _pg_setup.mkBrush(_col[0], _col[1], _col[2], 220)
                            _brush_cache[_col] = _b
                        return _b
                    _xs, _ys, _brs = [], [], []
                    for _c in _cells:
                        _b = _brush_for(_gcol.get(
                            _cgroup.get(int(_c.get("id", -1))), (0, 220, 255)))
                        for _x, _y in _cached_sample_points(_c, _n):
                            _xs.append(_x / _fac)
                            _ys.append(_y / _fac)
                            _brs.append(_b)
                    _sample_pts_item.setData(_xs, _ys, brush=_brs)
                finally:
                    try:
                        _hide_loading()
                    except Exception:
                        pass
            except Exception as _e:
                print(f"[preview] sample points failed: {_e}", flush=True)
        chk_preview_pts.toggled.connect(_update_sample_preview)

        def _on_ppc_changed(*_a):
            # Points/cell drives both the sample-point preview (when shown) and the
            # acquisition time estimate (always).
            if chk_preview_pts.isChecked():
                _update_sample_preview()
            _acb = _state.get("_update_acq_estimate")
            if _acb:
                _acb()
        pts_per_cell_spin.valueChanged.connect(_on_ppc_changed)

        # ---- Acquisition & time estimate (right panel, after Focal Z-banding) ---
        # Records provenance (laser power, objective) and auto-estimates Raman
        # acquisition time for the whole sample + each focal band + a points/cell
        # sensitivity table. The time model is SPECTROMETER INTEGRATION ONLY
        # (spots × integration × accumulations); it excludes stage/readout/refocus
        # overhead (labeled as such) and uses the nominal cells × points/cell spot
        # count. All arithmetic lives in the pure, unit-tested acquisition_time.py.
        from qtpy.QtWidgets import (QDoubleSpinBox as _QDSBa, QComboBox as _QCBa,
                                    QSpinBox as _QSBa, QFormLayout as _QFLa)
        grp_acq = QGroupBox("Acquisition & time estimate")
        grp_acq_l = QVBoxLayout(grp_acq)
        lbl_acq_laser = QLabel("Laser: 532 nm")          # fixed excitation
        lbl_acq_laser.setStyleSheet("color: gray;")
        grp_acq_l.addWidget(lbl_acq_laser)
        _acq_form = _QFLa()
        _acq_form.setFieldGrowthPolicy(_QFLa.AllNonFixedFieldsGrow)
        laser_power_spin = _QDSBa()
        laser_power_spin.setRange(0.0, 100000.0)
        laser_power_spin.setDecimals(1)
        laser_power_spin.setSuffix(" mW")
        laser_power_spin.setSpecialValueText("—")        # 0 reads as "unset"
        laser_power_spin.setValue(15.0)                  # sensible default: 15 mW
        laser_power_spin.setToolTip(
            "Laser power at the sample (provenance for your methods; does NOT "
            "affect the time estimate).")
        _acq_form.addRow("Laser power:", laser_power_spin)
        acq_obj_combo = _QCBa()
        for _acq_on in ("20×", "50×"):
            acq_obj_combo.addItem(_acq_on)
        acq_obj_combo.setCurrentText("50×")
        acq_obj_combo.setToolTip(
            "Objective used during Raman acquisition (provenance only).")
        _acq_form.addRow("Objective:", acq_obj_combo)
        integration_spin = _QDSBa()
        integration_spin.setRange(0.0, 100000.0)
        integration_spin.setDecimals(2)
        integration_spin.setValue(1.0)                  # sensible default: 1 s
        integration_spin.setSuffix(" s")
        integration_spin.setToolTip(
            "Spectrometer integration time per accumulation.")
        _acq_form.addRow("Integration:", integration_spin)
        accum_spin = _QSBa()
        accum_spin.setRange(1, 100000)
        accum_spin.setValue(1)
        accum_spin.setToolTip("Accumulations averaged per spot.")
        _acq_form.addRow("Accumulations:", accum_spin)
        # Points/cell lives here (moved from the left "Pipeline parameters" group)
        # so the spot-count driver sits right beside the time it drives. Same
        # widget object → all its existing wiring (export, bands, preview) is intact.
        _acq_form.addRow("Points/cell:", pts_per_cell_spin)
        _acq_form.addRow(chk_preview_pts)   # preview those points on the BF overlay
        grp_acq_l.addLayout(_acq_form)
        lbl_acq_total = QLabel("Enter integration time to estimate.")
        lbl_acq_total.setWordWrap(True)
        lbl_acq_total.setStyleSheet("font-weight: bold;")
        grp_acq_l.addWidget(lbl_acq_total)

        from qtpy.QtWidgets import (QTableWidget as _QTW, QTableWidgetItem as _QTWI,
                                    QHeaderView as _QHV, QAbstractItemView as _QAIV)

        def _acq_make_table(headers):
            """A compact, read-only, non-scrolling results table. Sized to its
            content by _acq_fit_table so the OUTER panel scrolls (no
            scroll-inside-a-scroll), matching the band work list."""
            t = _QTW(0, len(headers))
            t.setHorizontalHeaderLabels(headers)
            t.verticalHeader().setVisible(False)
            t.setEditTriggers(_QAIV.NoEditTriggers)
            t.setSelectionMode(_QAIV.NoSelection)
            t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            t.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            t.horizontalHeader().setSectionResizeMode(_QHV.ResizeToContents)
            t.horizontalHeader().setStretchLastSection(True)
            t.setAlternatingRowColors(True)
            return t

        def _acq_fit_table(t):
            # Uniform row height; use sizeHintForRow as a fallback because rowHeight
            # can be 0 before the table is first laid out/shown.
            _rows = t.rowCount()
            _rh = t.rowHeight(0) or t.sizeHintForRow(0) or 24
            t.setFixedHeight(t.horizontalHeader().height()
                             + _rows * _rh + 2 * t.frameWidth() + 2)

        def _acq_cell(t, r, c, text, *, bold=False, right=False):
            it = _QTWI(str(text))
            if bold:
                _f = it.font(); _f.setBold(True); it.setFont(_f)
            if right:
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                    | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, it)

        # Per-band breakdown (proper table, sized to fit all bands).
        tbl_acq_bands = _acq_make_table(["Band", "Z (µm)", "Cells", "Spots", "Time"])
        grp_acq_l.addWidget(tbl_acq_bands)
        lbl_acq_bands_note = QLabel("")          # shown in place of the empty table
        lbl_acq_bands_note.setWordWrap(True)
        lbl_acq_bands_note.setStyleSheet("color: gray;")
        grp_acq_l.addWidget(lbl_acq_bands_note)

        # Points/cell sensitivity (proper table; the current row is bold).
        lbl_acq_sens_hdr = QLabel("Points/cell → whole-sample time:")
        lbl_acq_sens_hdr.setStyleSheet("color: #333;")
        grp_acq_l.addWidget(lbl_acq_sens_hdr)
        tbl_acq_sens = _acq_make_table(["Points/cell", "Time"])
        grp_acq_l.addWidget(tbl_acq_sens)

        lbl_acq_note = QLabel(
            "Spectrometer integration time only — excludes stage/readout/refocus "
            "overhead. Spots ≈ cells × points/cell.")
        lbl_acq_note.setWordWrap(True)
        lbl_acq_note.setStyleSheet("color: gray; font-size: 11px;")
        grp_acq_l.addWidget(lbl_acq_note)

        def _acq_cells_and_bands():
            """(total_cells, bands) where bands = [(index, set_z_um, n_cells)] from
            the current band plan; or (n_included_cells, None) if no plan yet."""
            bp = _state.get("band_plan")
            if bp is not None:
                band_cells = bp.get("band_cells") or {}
                zmap = {}
                try:
                    zmap = {int(_b.index): float(_b.set_z_um)
                            for _b in bp["plan"].bands}
                except Exception:
                    pass
                bands = [(int(_bi), zmap.get(int(_bi), float("nan")), len(_cids))
                         for _bi, _cids in band_cells.items()]
                total = sum(len(_cids) for _cids in band_cells.values())
                return total, bands
            inc = [c for c in (_state.get("mosaic_cells") or [])
                   if not c.get("excluded")]
            return len(inc), None

        def _update_acq_estimate(*_a):
            try:
                import acquisition_time as _at
                integ = float(integration_spin.value())
                accum = int(accum_spin.value())
                ppc = int(pts_per_cell_spin.value())
                total_cells, bands = _acq_cells_and_bands()
                tbl_acq_bands.setRowCount(0)
                tbl_acq_sens.setRowCount(0)
                if integ <= 0:
                    lbl_acq_total.setText("Enter integration time to estimate.")
                    tbl_acq_bands.setVisible(False)
                    lbl_acq_bands_note.setVisible(False)
                    lbl_acq_sens_hdr.setVisible(False)
                    tbl_acq_sens.setVisible(False)
                    return
                tps = _at.time_per_spot_s(integ, accum)
                if bands is not None:
                    # Bands already exported at a different points/cell keep that
                    # count; not-yet-exported bands use the current spinner (ppc).
                    est = _at.estimate(bands, ppc, integ, accum,
                                       npts_by_band=_state.get("band_npts"))
                    # "gated, in-hull" flags that this counts only the banded cells
                    # (FL-gated + inside the landmark hull), a subset of the pre-band
                    # "all included cells" total.
                    lbl_acq_total.setText(
                        f"Whole sample (gated, in-hull): {est.total_spots} spots × "
                        f"{tps:g} s → {_at.format_duration(est.total_seconds)}")
                    if est.per_band:
                        tbl_acq_bands.setRowCount(len(est.per_band))
                        for _r, _b in enumerate(est.per_band):
                            _acq_cell(tbl_acq_bands, _r, 0, f"b{_b.index}")
                            _acq_cell(tbl_acq_bands, _r, 1,
                                      f"{_b.set_z_um:+.1f}", right=True)
                            _acq_cell(tbl_acq_bands, _r, 2, _b.n_cells, right=True)
                            _acq_cell(tbl_acq_bands, _r, 3, _b.n_spots, right=True)
                            _acq_cell(tbl_acq_bands, _r, 4,
                                      _at.format_duration(_b.seconds), right=True)
                        _acq_fit_table(tbl_acq_bands)
                        tbl_acq_bands.setVisible(True)
                        lbl_acq_bands_note.setVisible(False)
                    else:
                        tbl_acq_bands.setVisible(False)
                        lbl_acq_bands_note.setText("(no cells in the band plan)")
                        lbl_acq_bands_note.setVisible(True)
                else:
                    _sec = _at.total_seconds(total_cells, ppc, integ, accum)
                    lbl_acq_total.setText(
                        f"Whole sample (all {total_cells} included cells): "
                        f"{total_cells * ppc} spots × {tps:g} s → "
                        f"{_at.format_duration(_sec)}")
                    tbl_acq_bands.setVisible(False)
                    lbl_acq_bands_note.setText(
                        "Compute bands to gate + get the per-band breakdown "
                        "(the total then counts only gated, in-hull cells).")
                    lbl_acq_bands_note.setVisible(True)
                # sensitivity table (always, once integration is set)
                _sens = _at.sensitivity(total_cells, [1, 2, 3, 5, 10], integ, accum)
                tbl_acq_sens.setRowCount(len(_sens))
                for _r, (_p, _s) in enumerate(_sens):
                    _cur = (_p == ppc)
                    _acq_cell(tbl_acq_sens, _r, 0, _p, bold=_cur, right=True)
                    _acq_cell(tbl_acq_sens, _r, 1,
                              _at.format_duration(_s), bold=_cur, right=True)
                _acq_fit_table(tbl_acq_sens)
                lbl_acq_sens_hdr.setVisible(True)
                tbl_acq_sens.setVisible(True)
            except Exception as _e:
                print(f"[acq-time] estimate failed: {_e}", flush=True)

        integration_spin.valueChanged.connect(_update_acq_estimate)
        accum_spin.valueChanged.connect(_update_acq_estimate)
        # Publish the callback so _refresh_band_list (defined earlier) can refresh
        # the estimate whenever the band plan changes.
        _state["_update_acq_estimate"] = _update_acq_estimate
        # Land the section immediately BEFORE "5. Collection coverage" regardless
        # of the other sections' insert bookkeeping.
        cov_layout.insertWidget(cov_layout.indexOf(grp_cov), grp_acq)
        _update_acq_estimate()                          # initial state
        chk_exclude_mode = QCheckBox("Exclude cells (click to remove artifacts)")
        chk_exclude_mode.setToolTip(
            "When ON, clicking a cell marks it excluded (purple) so it is left "
            "OUT of the WITec point list; click again to restore. When OFF, "
            "clicks place the 4 grid corners as usual.")

        def _toggle_exclude_mode(on):
            _state["exclude_mode"] = bool(on)
            if on:
                chk_region_mode.setChecked(False)   # the click modes conflict
                chk_blank_mode.setChecked(False)
                chk_include_mode.setChecked(False)
                _log("Exclude mode ON — click cells to remove artifacts "
                     "(purple = excluded, left out of the point list). Turn it "
                     "off to place grid corners.")
        chk_exclude_mode.toggled.connect(_toggle_exclude_mode)
        grp_seg_layout.addWidget(chk_exclude_mode)
        chk_region_mode = QCheckBox("Exclude region (draw polygon over FL debris)")
        chk_region_mode.setToolTip(
            "When ON, click to drop polygon points around debris, double-click to "
            "close. Cells inside or touching the polygon are excluded (grey) and "
            "left out of analysis. Mutually exclusive with the artifact-click "
            "mode above.")

        def _toggle_region_mode(on):
            _state["region_poly_mode"] = bool(on)
            if on:
                chk_exclude_mode.setChecked(False)   # the click modes conflict
                chk_blank_mode.setChecked(False)
                chk_include_mode.setChecked(False)
                _log("Region-exclude ON — click to add polygon points, double-"
                     "click to close. Cells inside/touching turn grey (excluded).")
            else:
                _region_inprog["verts"] = []
                _redraw_region_inprog()
        chk_region_mode.toggled.connect(_toggle_region_mode)
        grp_seg_layout.addWidget(chk_region_mode)
        btn_clear_regions = QPushButton("Clear region polygons")
        btn_clear_regions.setToolTip(
            "Remove all drawn FL-debris exclusion polygons and re-include the "
            "cells they excluded (grey → green).")
        grp_seg_layout.addWidget(btn_clear_regions)
        chk_include_mode = QCheckBox("Include region (draw polygon over GOOD areas)")
        chk_include_mode.setToolTip(
            "When ON, draw polygon(s) around the good areas of the slide; double-"
            "click to close. As soon as ANY include polygon exists, ONLY cells "
            "inside them are kept for the point list — everything else is greyed "
            "out. Composes with the exclude tools (you can still drop debris or "
            "manually exclude cells within an included area). Mutually exclusive "
            "with the other click modes.")

        def _toggle_include_mode(on):
            _state["include_poly_mode"] = bool(on)
            if on:
                chk_exclude_mode.setChecked(False)
                chk_region_mode.setChecked(False)
                chk_blank_mode.setChecked(False)
                _log("Include-region ON — draw polygon(s) around GOOD areas, "
                     "double-click to close. Only cells inside are kept (green); "
                     "the rest go grey.")
            else:
                _region_inprog["verts"] = []
                _redraw_region_inprog()
        chk_include_mode.toggled.connect(_toggle_include_mode)
        grp_seg_layout.addWidget(chk_include_mode)
        btn_clear_includes = QPushButton("Clear include polygons")
        btn_clear_includes.setToolTip(
            "Remove all include polygons; every segmented cell goes back in scope "
            "(minus any exclusions).")
        grp_seg_layout.addWidget(btn_clear_includes)
        chk_blank_mode = QCheckBox("Place blank points (click empty spots)")
        chk_blank_mode.setToolTip(
            "When ON, click empty (cell-free) spots to place background/blank "
            "Raman targets (orange squares); clicking on a cell is rejected. Click "
            "a square to remove it. Stops at the Blanks count. Or use 'Auto-pick'.")

        def _toggle_blank_mode(on):
            _state["blank_pick_mode"] = bool(on)
            if on:
                chk_exclude_mode.setChecked(False)
                chk_region_mode.setChecked(False)
                chk_include_mode.setChecked(False)
                _log("Place-blank ON — click empty spots to drop background "
                     "points (orange squares); click a square to remove it.")
        chk_blank_mode.toggled.connect(_toggle_blank_mode)
        grp_seg_layout.addWidget(chk_blank_mode)
        _blank_btn_row = QWidget()
        _blank_btn_h = QHBoxLayout(_blank_btn_row)
        _blank_btn_h.setContentsMargins(0, 0, 0, 0)
        btn_auto_blanks = QPushButton("Auto-pick blanks")
        btn_auto_blanks.setToolTip(
            "Place the Blanks count of background points automatically in the most "
            "cell-free, evenly-spread spots (replaces the current ones).")
        btn_clear_blanks = QPushButton("Clear blanks")
        _blank_btn_h.addWidget(btn_auto_blanks)
        _blank_btn_h.addWidget(btn_clear_blanks)
        grp_seg_layout.addWidget(_blank_btn_row)
        lbl_blank_count = QLabel("blanks: 0 / 10")
        lbl_blank_count.setStyleSheet("color: gray;")
        grp_seg_layout.addWidget(lbl_blank_count)
        lbl_seg_count = QLabel("(not segmented yet)")
        lbl_seg_count.setStyleSheet("color: gray;")
        grp_seg_layout.addWidget(lbl_seg_count)
        left_layout.addWidget(grp_seg)

        # ---- Nucleus segmentation (brightfield, aiSEGcell) --------------------
        import nucleus_seg as _nuc
        grp_nuc = QGroupBox("Segment nuclei (brightfield, aiSEGcell)")
        grp_nuc_layout = QVBoxLayout(grp_nuc)
        btn_segment_nuclei = QPushButton("Segment nuclei")
        btn_segment_nuclei.setToolTip(
            "Detect cell nuclei from the loaded Bright Field image using the "
            "aiSEGcell nucleus model (no DAPI needed). Runs tiled on a "
            "background thread; the first run downloads a ~158 MB model.")
        grp_nuc_layout.addWidget(btn_segment_nuclei)
        chk_show_nuclei = QCheckBox("Show nuclei overlay")
        chk_show_nuclei.setChecked(True)
        chk_show_nuclei.setToolTip("Draw the magenta nucleus overlay over the "
                                   "Bright Field image.")

        def _toggle_nuclei(on):
            _nucleus_overlay_item.setVisible(
                bool(on) and _state.get("nucleus_mask") is not None)
        chk_show_nuclei.toggled.connect(_toggle_nuclei)
        grp_nuc_layout.addWidget(chk_show_nuclei)
        chk_show_nuc_points = QCheckBox("Show nuclear/cytoplasm points")
        chk_show_nuc_points.setChecked(True)
        chk_show_nuc_points.setToolTip(
            "After running Ask → 'Nuclear vs cytoplasm', overlay each acquired "
            "point colored by region (magenta = nuclear, cyan = cytoplasm).")
        grp_nuc_layout.addWidget(chk_show_nuc_points)
        _nuc_status = QLabel("")
        _nuc_status.setWordWrap(True)
        _nuc_status.setStyleSheet("color: gray;")
        grp_nuc_layout.addWidget(_nuc_status)
        _btn_excl_nonuc = QPushButton("Exclude cells with no nucleus")
        _btn_excl_nonuc.setEnabled(False)
        _btn_excl_nonuc.setToolTip(
            "Mark every cell where no nucleus was found (even after the relaxed "
            "retry) as excluded, so they drop out before imaging.")

        def _on_exclude_no_nucleus():
            _cstat = _state.get("nucleus_cell_status") or {}
            _none_ids = {int(c) for c, v in _cstat.items() if v == "none"}
            if not _none_ids:
                _nuc_status.setText("No cells to exclude — every cell has a nucleus.")
                return
            _n = 0
            for _c in (_state.get("mosaic_cells") or []):
                if int(_c.get("id", -1)) in _none_ids and not _c.get("excluded"):
                    _c["excluded"] = True
                    _c["excl_reason"] = "no_nucleus"
                    _n += 1
            try:
                _invalidate_sample_pts_cache()
            except Exception:
                pass
            _show_mosaic_cells()
            _apply_layer_display()
            try:
                _rerender_coverage()
            except Exception:
                pass
            _nuc_status.setText(f"Excluded {_n} cell(s) with no nucleus.")
            _log(f"Excluded {_n} cell(s) with no detectable nucleus "
                 f"(reason=no_nucleus).")
        _btn_excl_nonuc.clicked.connect(_on_exclude_no_nucleus)
        grp_nuc_layout.addWidget(_btn_excl_nonuc)

        # Optional dependency gate: no aiSEGcell -> disabled button + install hint.
        if not _nuc.aisegcell_available():
            btn_segment_nuclei.setEnabled(False)
            _nuc_status.setText(
                "Install aiSEGcell to enable brightfield nucleus segmentation:\n"
                "pip install aisegcell")

        left_layout.addWidget(grp_nuc)

        from qtpy.QtCore import QObject as _QObjectNuc, Signal as _SignalNuc

        class _NucSegSignals(_QObjectNuc):
            progress = _SignalNuc(float)     # 0..1 fraction
            done = _SignalNuc(object)        # bool mask ndarray, or Exception

        def _on_segment_nuclei():
            import threading
            bf = _state.get("bf_img")
            if bf is None:
                _log("Load a Bright Field image first.", color="orange")
                return
            if _state.get("_nuc_seg_running"):
                _log("Nucleus segmentation already running — please wait.",
                     color="orange")
                return
            if not _nuc.aisegcell_available():
                _log("aiSEGcell is not installed. Run: pip install aisegcell",
                     color="red")
                return

            ckpt = _nuc.default_checkpoint_path()
            need_download = not ckpt.exists()
            if need_download:
                from qtpy.QtWidgets import QMessageBox as _QMB
                ans = _QMB.question(
                    central, "Download nucleus model?",
                    "The aiSEGcell nucleus model (~158 MB) is not downloaded "
                    "yet. Download it now? (one-time)")
                if ans != _QMB.StandardButton.Yes:
                    return
                _log("Downloading aiSEGcell nucleus model (~158 MB)…")

            from qtpy.QtWidgets import QProgressDialog as _QPDnuc
            _state["_nuc_seg_running"] = True
            _nuc_status.setText("Segmenting nuclei…")
            dlg = _QPDnuc("Segmenting nuclei…", None, 0, 100, central)
            dlg.setWindowTitle("Nucleus segmentation")
            dlg.setCancelButton(None)
            dlg.setMinimumDuration(0)
            dlg.setAutoClose(False)
            dlg.setAutoReset(False)
            dlg.setValue(0)

            sig = _NucSegSignals()
            _state["_nuc_seg_sig"] = sig     # keep a ref so it isn't GC'd

            def _on_prog(frac):
                dlg.setValue(max(0, min(100, int(frac * 100))))

            def _on_done(res):
                _state["_nuc_seg_running"] = False
                try:
                    dlg.reset(); dlg.close(); dlg.deleteLater()
                except Exception:
                    pass
                if isinstance(res, Exception):
                    _nuc_status.setText("Nucleus segmentation failed (see log).")
                    import traceback
                    traceback.print_exception(type(res), res, res.__traceback__)
                    _log(f"ERROR during nucleus segmentation: {res}", color="red")
                    return
                # `res` is the full-res probability map. Two-pass: threshold 0.5,
                # then recover missed cells at a relaxed 0.3 within their footprint.
                _prob = res
                _labels = _ensure_blank_labels()
                _cells = _state.get("mosaic_cells") or []
                _cids = [int(c["id"]) for c in _cells if c.get("id") is not None]
                if _labels is not None and _cids:
                    _mask, _cstat = _nuc.coverage_two_pass(_prob, _labels, _cids,
                                                           hi=0.5, lo=0.3)
                else:
                    _mask = _prob >= 0.5
                    _cstat = {}
                _state["nucleus_mask"] = _mask
                _state["nucleus_cell_status"] = _cstat
                _state["acquired_points_disp"] = None   # relabel points vs new nuclei
                _show_nucleus_overlay(_mask)
                _apply_layer_display()
                _n_auto = sum(1 for v in _cstat.values() if v == "auto")
                _n_relax = sum(1 for v in _cstat.values() if v == "relaxed")
                _n_none = sum(1 for v in _cstat.values() if v == "none")
                _frac_nuc = 100.0 * float(_mask.sum()) / float(max(1, _mask.size))
                if _cstat:
                    _n_have = _n_auto + _n_relax
                    _nuc_status.setText(
                        f"{_n_have} of {len(_cstat)} cells have a nucleus "
                        f"({_n_relax} via relaxed retry); {_n_none} have none.")
                    _log(f"✓ Nuclei: {_n_have}/{len(_cstat)} cells found "
                         f"({_n_relax} relaxed, {_n_none} none). "
                         f"{_frac_nuc:.1f}% of the BF is nuclear.")
                    _btn_excl_nonuc.setEnabled(_n_none > 0)
                else:
                    _nuc_status.setText(
                        f"Done — {_frac_nuc:.1f}% of the image is nuclear.")
                    _log(f"✓ Nucleus segmentation done — {_frac_nuc:.1f}% of the "
                         f"Bright Field is nuclear.")

            try:
                sig.progress.connect(_on_prog, Qt.QueuedConnection)
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.progress.connect(_on_prog)
                sig.done.connect(_on_done)

            def _work():
                try:
                    if need_download:
                        _nuc.download_checkpoint(ckpt)
                    prob = _nuc.segment_nuclei_prob(
                        bf, ckpt,
                        progress=lambda f: sig.progress.emit(float(f)))
                    r = prob
                except Exception as e:
                    r = e
                sig.done.emit(r)

            dlg.show()
            threading.Thread(target=_work, daemon=True,
                             name="nucleus-seg").start()

        btn_segment_nuclei.clicked.connect(_on_segment_nuclei)

        def _acquired_points_disp():
            """The Raman points actually acquired per cell, reconstructed from the
            band results (cell outline + sub-point index -> full-res BF position),
            as (x, y, None) with no nuclear/cytoplasm label yet. Cached in
            _state['acquired_points_disp']; returns [] if no band results."""
            cached = _state.get("acquired_points_disp")
            if cached is not None:
                return cached
            out = []
            br = _state.get("band_results")
            cells = _state.get("mosaic_cells") or []
            psp = getattr(br, "point_spectra", None) or {}
            if psp and cells:
                by_cell = {}
                for _k, _subs in psp.items():
                    _kind, _cid = (_k if isinstance(_k, tuple) else ("cell", _k))
                    if _kind == "cell":
                        by_cell.setdefault(int(_cid), {}).update(_subs)
                if by_cell:
                    try:
                        import nucleus_points as _ncp
                        # Excluded cells' acquired points are not shown (they are also
                        # dropped from all analysis at the ingest choke-point).
                        _cbi = {int(c["id"]): c for c in cells
                                if c.get("id") is not None and not c.get("excluded")}
                        pos = _ncp.reconstruct_point_positions(_cbi, by_cell)
                        _mask = _state.get("nucleus_mask")
                        if _mask is not None:
                            # Label each acquired point nuclear/cytoplasm against the
                            # current nucleus mask, so points recolor as soon as nuclei
                            # are segmented (no need to run the Ask analysis first).
                            _labs = _ncp.label_points(pos, _mask)
                            out = [(pos[k][0], pos[k][1], _labs.get(k)) for k in pos]
                        else:
                            out = [(pos[k][0], pos[k][1], None) for k in pos]
                    except Exception as _ape:
                        print(f"[points] acquired-point reconstruct skipped: {_ape}",
                              flush=True)
            _state["acquired_points_disp"] = out
            return out

        def _refresh_nucleus_points(disp=None):
            """Draw the acquired Raman points on the BF. If the Ask 'Nuclear vs
            cytoplasm' analysis has run, points are colored by region; otherwise the
            acquired points are shown in the nuclear color (unlabeled). Colors, dot
            size, and visibility come from the Display-layers (raman_points) settings;
            coords are ÷overview_factor to match the sample-point preview / centroids."""
            import layer_display as _lds
            if disp is not None:
                _state["nucleus_point_disp"] = list(disp)
            d = _state.get("nucleus_point_disp")
            if not d:                                  # no labels yet -> show acquired
                d = _acquired_points_disp()
            d = d or []
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            rp = (_state.get("layer_display") or _lds.default_settings())["raman_points"]
            _bn = _pg_setup.mkBrush(*rp["color_nuclear"], 220)     # nuclear/unlabeled
            _bc = _pg_setup.mkBrush(*rp["color_cytoplasm"], 220)   # cytoplasm
            _xs, _ys, _brs = [], [], []
            for _x, _y, _lab in d:
                _xs.append(float(_x) / fac); _ys.append(float(_y) / fac)
                _brs.append(_bc if _lab == "cytoplasm" else _bn)
            _nucleus_points_item.setData(_xs, _ys, brush=_brs,
                                         size=int(rp["size"]))
            _nucleus_points_item.setVisible(bool(rp["visible"]) and bool(d))

        chk_show_nuc_points.toggled.connect(lambda *_a: _refresh_nucleus_points())
        _targeting_shared["show_nucleus_points"] = _refresh_nucleus_points

        # ---- Fluorescence channels (Phase 0: load + config + per-cell readout) -
        from qtpy.QtWidgets import QComboBox, QLineEdit as _QLE
        import fl_channels as _flc
        import app_state as _app_state
        _state.setdefault("fl", _app_state.FLState.new_state_dict())

        grp_fl = QGroupBox("Fluorescence channels (optional)")
        grp_fl_layout = QVBoxLayout(grp_fl)
        btn_load_fl = QPushButton("Load multichannel FL tiff…")
        btn_load_fl.setToolTip("Load one multichannel fluorescence tiff acquired "
                               "at the SAME field of view as the brightfield. "
                               "It must match the BF size.")
        grp_fl_layout.addWidget(btn_load_fl)
        btn_rotate_fl = QPushButton("Rotate FL 90°")
        btn_rotate_fl.setEnabled(False)
        grp_fl_layout.addWidget(btn_rotate_fl)
        lbl_fl_status = QLabel("(no FL loaded)")
        lbl_fl_status.setStyleSheet("color: gray;")
        lbl_fl_status.setWordWrap(True)
        grp_fl_layout.addWidget(lbl_fl_status)
        # one row per channel: [name field] [mode combo]; rebuilt on load
        _fl_rows_holder = QWidget()
        _fl_rows_layout = QVBoxLayout(_fl_rows_holder)
        _fl_rows_layout.setContentsMargins(0, 0, 0, 0)
        grp_fl_layout.addWidget(_fl_rows_holder)
        btn_compute_readouts = QPushButton("Compute per-cell readouts")
        btn_compute_readouts.setEnabled(False)
        btn_compute_readouts.setToolTip("For each intensity channel, compute each "
                                        "cell's mean intensity inside its outline.")
        grp_fl_layout.addWidget(btn_compute_readouts)
        chk_flatfield = QCheckBox("Flat-field correct")
        chk_flatfield.setToolTip(
            "Per-image correction of uneven excitation/illumination across the "
            "field before "
            "computing per-cell intensity. Estimates a background field from THIS "
            "image (cells excluded) and divides it out, so the same stain reads "
            "the same everywhere. Off = raw pixel means. Toggling recomputes; a "
            "threshold set in raw units won't match corrected units.")
        grp_fl_layout.addWidget(chk_flatfield)
        ff_method_combo = QComboBox()
        ff_method_combo.addItem("local (patchy)", "local")
        ff_method_combo.addItem("smooth (poly)", "polynomial")
        ff_method_combo.setToolTip(
            "local = smoothed background map, follows patchy / multi-directional "
            "non-uniformity (recommended); smooth = one low-order global surface "
            "(removes only a smooth gradient).")
        ff_method_combo.setMaximumWidth(150)
        # Method on its own indented line so the checkbox + a wide combo don't
        # exceed the narrow left panel (which would force a horizontal scrollbar
        # and clip every row).
        _ffm_row = QWidget(); _ffm_l = QHBoxLayout(_ffm_row)
        _ffm_l.setContentsMargins(18, 0, 0, 0)
        _ffm_l.addWidget(QLabel("method:")); _ffm_l.addWidget(ff_method_combo)
        _ffm_l.addStretch(1)
        grp_fl_layout.addWidget(_ffm_row)
        lbl_readouts = QLabel("readouts not computed yet")
        lbl_readouts.setStyleSheet("color: gray;")
        grp_fl_layout.addWidget(lbl_readouts)
        # Place the FL panel directly under the brightfield group (grp1), even
        # though this code runs later in the build order.
        left_layout.insertWidget(left_layout.indexOf(grp1) + 1, grp_fl)

        def _rebuild_fl_rows():
            while _fl_rows_layout.count():
                _w = _fl_rows_layout.takeAt(0).widget()
                if _w is not None:
                    _w.setParent(None)
            _state["fl"]["channels"] = []
            stack = _state["fl"]["stack"]
            if stack is None:
                return
            for _i in range(stack.shape[0]):
                _row = QWidget()
                _rl = QHBoxLayout(_row)
                _rl.setContentsMargins(0, 0, 0, 0)
                _rl.addWidget(QLabel(f"Ch {_i}:"))
                _name = _QLE()
                _name.setPlaceholderText(f"channel {_i} name")
                _rl.addWidget(_name)
                _mode = QComboBox()
                _mode.addItems(["intensity", "object"])
                _rl.addWidget(_mode)
                _gate_btn = QPushButton("Gate…")
                _gate_btn.setToolTip("Threshold this channel's per-cell readout "
                                     "into two groups (compute readouts first).")
                _rl.addWidget(_gate_btn)
                _fl_rows_layout.addWidget(_row)
                _ch = {"index": _i, "name_w": _name, "mode_w": _mode}
                _state["fl"]["channels"].append(_ch)
                _gate_btn.clicked.connect(
                    (lambda ch: lambda: _open_gate_dialog(ch["index"]))(_ch))

        def _refresh_fl_status():
            stack = _state["fl"]["stack"]
            if stack is None:
                lbl_fl_status.setText("(no FL loaded)")
                lbl_fl_status.setStyleSheet("color: gray;")
                return
            n, h, w = stack.shape
            import os as _osfl
            _fl_name = (_state["fl"].get("orig_name")
                        or _osfl.path.basename(_state["fl"].get("path") or ""))
            _fl_pfx = f"{_fl_name} — " if _fl_name else ""
            lbl_fl_status.setText(f"FL loaded: {_fl_pfx}{n} channel(s), {h}×{w} "
                                  f"(rot {_state['fl']['rot'] * 90}°)")
            lbl_fl_status.setStyleSheet("color: black;")

        def _make_overview(arr, max_side=5000):
            """A strided, display-only downsample of a big mosaic so the viewer
            blits a small fixed image instead of re-downsampling hundreds of Mpx
            on every zoom/pan frame. Returns (overview, downsample_factor, H, W).
            The full-resolution array is untouched and still drives analysis."""
            H, W = int(arr.shape[0]), int(arr.shape[1])
            ds = max(1, int(_np.ceil(max(H, W) / float(max_side))))
            ov = _np.ascontiguousarray(arr[::ds, ::ds]) if ds > 1 else arr
            return ov, ds, H, W

        def _show_fl_image():
            """(Re)display the current FL channel as the colorized overlay layer,
            recomputing its percentile base levels and re-applying its B/C."""
            stack = _state["fl"].get("stack")
            if stack is None:
                return
            img = _np.asarray(stack[0])
            from qtpy.QtCore import QRectF as _QRectF
            ov, ds, H_full, W_full = _make_overview(img)
            lo = float(_np.percentile(ov, 2.0))
            hi = float(_np.percentile(ov, 98.0))
            if hi <= lo:
                hi = lo + 1.0
            _state["fl_base_levels"] = (lo, hi)
            # Show the FL as a fixed overview mapped onto the full-res box (same
            # as the BF), so zoom/pan blits a small image instead of re-rendering
            # the whole mosaic each frame.
            _fl_item.setOpts(autoDownsample=False)
            _fl_item.setImage(ov, autoLevels=False)
            if ds > 1:
                _fl_item.setRect(_QRectF(0.0, 0.0, float(W_full), float(H_full)))
            _fl_item.setLookupTable(_fl_lut(fl_color_combo.currentText()))
            _fl_item.setOpacity(sld_fl_opacity.value() / 100.0)
            _apply_levels("fl")

        def _read_fl_arrays(path, bf_hw, rot):
            """Qt-free half of an FL load: read the tiff, collapse the single
            stain (per-pixel max over planes), rotate, and validate dimensions.
            Returns a dict; raises on a bad/mismatched FL. Safe on a worker
            thread (no Qt, no _state mutation)."""
            raw = _flc.load_fl_stack(path)
            stack = _flc.as_channel_stack(raw, bf_hw)
            # Single-stain workflow: a tiff with multiple color planes (e.g. an
            # RGB export of one Hoechst stain) is collapsed to a single intensity
            # channel by per-pixel max. Capture per-plane peaks first so a
            # genuinely multi-stain image is easy to spot (more than one plane
            # carrying high signal).
            n_in = int(stack.shape[0])
            plane_peaks = ([int(_np.asarray(stack[i]).max())
                            for i in range(n_in)] if n_in > 1 else None)
            stack = _flc.collapse_single_stain(stack)
            stack = _flc.rotate_stack(stack, rot)
            _flc.validate_fl_dims(stack, bf_hw)
            return {"path": path, "stack": stack,
                    "n_in": n_in, "plane_peaks": plane_peaks}

        def _apply_fl_loaded(res, announce=True, clear_readouts=True):
            """Main-thread half of an FL load: store the collapsed stack and
            refresh the overlay + dependent UI. MUST run on the GUI thread."""
            path = res["path"]; stack = res["stack"]
            n_in = res["n_in"]; plane_peaks = res["plane_peaks"]
            if clear_readouts:
                for _c in (_state.get("mosaic_cells") or []):
                    _c.pop("fl", None)        # old readouts are stale for a new FL
                # A genuinely-new FL may map plane indices to different stains, so id-keyed
                # gates from the previous FL are stale — drop them. (Session restore passes
                # clear_readouts=False and keeps its restored gates.) Guards the plane-index
                # identity against silently applying an old gate to a different stain.
                if (_state.get("fl") or {}).get("gates"):
                    _state["fl"]["gates"] = {}
            _state["fl"]["stack"] = stack
            _state["fl"]["path"] = path
            _state["fl"]["orig_name"] = None   # restore overrides with the real name
            _bc_vals["fl"] = [0, 0]
            if _bc_target() == "fl":
                for _s in (sld_bright, sld_contrast):
                    _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
            _show_fl_image()
            tgl_fl.setEnabled(True)
            tgl_fl.blockSignals(True); tgl_fl.setChecked(True)
            tgl_fl.blockSignals(False)
            _on_toggle_layers()
            btn_rotate_fl.setEnabled(True)
            btn_compute_readouts.setEnabled(True)
            _rebuild_fl_rows()
            _refresh_fl_status()
            _refresh_readouts_indicator()
            if announce:
                if plane_peaks is not None:
                    _log(f"FL tiff had {n_in} color planes (peak per plane: "
                         f"{plane_peaks}); collapsed to 1 channel by max "
                         f"projection. If more than one peak is high this image "
                         f"may be multi-stain - tell me and I'll keep the "
                         f"channels separate.", color="gray")
                _log(f"Loaded FL: {stack.shape[0]} channel(s) at "
                     f"{stack.shape[1]}×{stack.shape[2]}.")
            return True

        def _load_fl_from_path(path, announce=True, clear_readouts=True):
            """Synchronous FL load — used by session restore. Returns True on
            success. (Interactive loads use _load_fl_async.)"""
            if _state.get("bf_img") is None:
                _log("Load a brightfield image first.", color="red")
                return False
            bf_hw = _state["bf_img"].shape[:2]
            try:
                res = _read_fl_arrays(path, bf_hw, _state["fl"]["rot"])
            except Exception as exc:
                _log(f"FL rejected: {exc}", color="red")
                return False
            return _apply_fl_loaded(res, announce=announce,
                                    clear_readouts=clear_readouts)

        def _load_fl_async(path):
            """Interactive FL load: read the (possibly multi-GB) tiff on a worker
            thread behind the busy dialog so the window stays responsive, then
            apply it on the main thread when ready."""
            if _state.get("bf_img") is None:
                _log("Load a brightfield image first.", color="red")
                return
            if _state.get("_fl_loading"):
                _log("Still loading the previous image — please wait.",
                     color="orange")
                return
            import os as _os, threading
            bf_hw = _state["bf_img"].shape[:2]
            rot = _state["fl"]["rot"]
            _state["_fl_loading"] = True
            _show_loading(f"Loading {_os.path.basename(str(path))} …")
            sig = _BfLoadSignals()           # generic Signal(object) carrier
            _state["_fl_load_sig"] = sig     # keep a ref so it isn't GC'd mid-load

            def _on_done(res):
                _state["_fl_loading"] = False
                _hide_loading()
                if isinstance(res, Exception):
                    _log(f"FL rejected: {res}", color="red")
                    return
                try:
                    _apply_fl_loaded(res)
                except Exception as exc:
                    _log(f"ERROR displaying FL: {exc}", color="red")

            try:
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.done.connect(_on_done)

            def _work():
                try:
                    r = _read_fl_arrays(str(path), bf_hw, rot)
                except Exception as e:
                    r = e
                sig.done.emit(r)

            threading.Thread(target=_work, daemon=True, name="fl-load").start()

        def _on_load_fl():
            from qtpy.QtWidgets import QFileDialog
            if _state.get("bf_img") is None:
                _log("Load a brightfield image first.", color="red")
                return
            path, _ = QFileDialog.getOpenFileName(
                central, "Select multichannel FL tiff", "",
                "Images (*.tif *.tiff);;All files (*)")
            if not path:
                return
            _load_fl_async(path)

        def _on_rotate_fl():
            stack = _state["fl"]["stack"]
            if stack is None:
                return
            if _state.get("_fl_rotating"):
                _log("Still rotating — please wait.", color="orange")
                return
            bf_hw = _state["bf_img"].shape[:2]
            # rot90 on an ~800 Mpx stack is a multi-GB transpose; run it on a
            # worker thread behind the busy dialog so the window stays responsive.
            _state["_fl_rotating"] = True
            _show_loading("Rotating fluorescence 90° …")
            sig = _BfLoadSignals()
            _state["_fl_rot_sig"] = sig

            def _on_done(res):
                _state["_fl_rotating"] = False
                _hide_loading()
                if isinstance(res, Exception):
                    _log(f"Rotate rejected: {res}", color="red")
                    return
                _state["fl"]["stack"] = res
                _state["fl"]["rot"] = (_state["fl"]["rot"] + 1) % 4
                _show_fl_image()
                _refresh_fl_status()
                _log("Rotated FL 90°.")

            try:
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.done.connect(_on_done)

            def _work():
                try:
                    rotated = _flc.rotate_stack(stack, 1)
                    _flc.validate_fl_dims(rotated, bf_hw)
                    r = rotated
                except Exception as e:
                    r = e
                sig.done.emit(r)

            import threading
            threading.Thread(target=_work, daemon=True, name="fl-rotate").start()

        def _refresh_readouts_indicator():
            cells = _state.get("mosaic_cells") or []
            n = sum(1 for c in cells if c.get("fl"))
            if n:
                lbl_readouts.setText(f"✓ readouts computed ({n} cells)")
                lbl_readouts.setStyleSheet("color: #0a8a0a; font-weight: bold;")
            else:
                lbl_readouts.setText("readouts not computed yet")
                lbl_readouts.setStyleSheet("color: gray;")

        def _fl_name_for_index(idx):
            """Current display NAME for FL channel plane ``idx`` — widget text, else the persisted
            channel_names map, else the ``ch{idx}`` fallback. The stable KEY is ``_flc.cid(idx)``;
            the name is display-only (axis labels, dialog titles, export target names)."""
            for _ch in (_state.get("fl") or {}).get("channels", []):
                if _ch.get("index") == idx:
                    _nm = _ch["name_w"].text().strip()
                    if _nm:
                        return _nm
                    break
            _names = (_state.get("fl") or {}).get("channel_names") or []
            if 0 <= idx < len(_names) and str(_names[idx]).strip():
                return str(_names[idx]).strip()
            return f"ch{idx}"

        def _fl_cid_to_name():
            """``{cid: current display name}`` for every FL channel plane. The id->name map that
            keeps art['fl'], Explore axis labels and export target names name-based on top of
            id-keyed storage. Falls back to the persisted channel_names when no widgets exist yet."""
            out = {}
            _chs = (_state.get("fl") or {}).get("channels", [])
            if _chs:
                for _ch in _chs:
                    out[_flc.cid(_ch["index"])] = _fl_name_for_index(_ch["index"])
            else:
                for _i, _nm in enumerate((_state.get("fl") or {}).get("channel_names") or []):
                    out[_flc.cid(_i)] = (str(_nm).strip() or f"ch{_i}")
            return out

        def _fl_label_to_name(label):
            """Translate a resolve_gates ``'{cid}:{group}'`` label to ``'{name}:{group}'`` for the
            human-facing export tag / filename. Call ONLY after cap_gate_targets/gate_rank_direction
            (which re-parse the cid out of the label) — never before, or their id lookups break."""
            _c, _sep, _grp = str(label).partition(":")
            return f"{_fl_cid_to_name().get(_c, _c)}{_sep}{_grp}"

        def _on_compute_readouts():
            cells = _state.get("mosaic_cells") or []
            stack = _state["fl"]["stack"]
            if not cells:
                _log("Segment cells first.", color="red")
                return
            if stack is None:
                _log("Load an FL tiff first.", color="red")
                return
            if _state.get("_readouts_running"):
                return                                   # ignore re-entrant calls
            chans = [(ch["index"],
                      ch["name_w"].text().strip() or f"ch{ch['index']}")
                     for ch in _state["fl"]["channels"]
                     if ch["mode_w"].currentText() == "intensity"]
            if not chans:
                _log("No intensity channels configured.", color="red")
                return
            # Computed on the MAIN thread on purpose. A background-threaded version
            # hard-crashed the app: numpy + matplotlib.path + scipy running on a Qt
            # worker thread isn't reliably safe and can segfault (no catchable
            # error). The busy dialog is shown + painted first so there is still a
            # visible indicator; the window may read "busy" during a long compute.
            flatfield_on = chk_flatfield.isChecked()
            method = ff_method_combo.currentData() or "local"
            labels = _state.get("labels")
            cmask = (labels > 0) if labels is not None else None
            _state["_readouts_running"] = True
            _show_loading("Computing per-cell readouts …")
            try:
                for idx, name in chans:
                    img = stack[idx]
                    readouts = _flc.compute_cell_readouts(cells, img)
                    if flatfield_on:
                        model = _flc.estimate_flatfield(
                            img, cell_mask=cmask, method=method)
                        if model.get("ok"):
                            readouts = _flc.correct_readouts(
                                readouts, cells, model, img.shape[:2])
                            _log(f"Channel '{name}': flat-field corrected "
                                 "(per image).", color="gray")
                        else:
                            _log(f"Channel '{name}': flat-field skipped — too "
                                 "little background.", color="orange")
                    for c in cells:
                        # Key per-cell readouts by the STABLE channel id (plane index), not the
                        # mutable name, so a later rename never orphans them. `name` is kept for
                        # the log lines / flat-field messages only.
                        c.setdefault("fl", {})[_flc.cid(idx)] = readouts.get(c.get("id"))
                    vals = [v for v in readouts.values() if v == v]  # drop NaN
                    if vals:
                        _log(f"Channel '{name}': readout range "
                             f"[{min(vals):.1f}, {max(vals):.1f}] over "
                             f"{len(vals)} cells.")
            except Exception as _exc:
                _log(f"ERROR computing readouts: {_exc}", color="red")
            finally:
                _state["_readouts_running"] = False
                _hide_loading()
            _refresh_readouts_indicator()

        def _open_gate_dialog(ch_index):
            """Histogram + one draggable threshold splitting a channel's per-cell
            readouts into two named groups (e.g. negative/positive), each with
            exclude/target. Writes _state['fl']['gates'][cid] where cid = the stable
            channel id (plane index) — NOT the mutable name — so the gate survives a
            rename. The channel name is used only for the dialog title / messages. The
            continuous readout cell['fl'][cid] is never modified — gating derives labels."""
            from qtpy.QtWidgets import (QDialog, QDialogButtonBox,
                                        QCheckBox as _QCB)
            _cid = _flc.cid(ch_index)
            ch_name = _fl_name_for_index(ch_index)
            cells = _state.get("mosaic_cells") or []
            vals = [c["fl"][_cid] for c in cells
                    if c.get("fl") and c["fl"].get(_cid) is not None
                    and c["fl"][_cid] == c["fl"][_cid]]   # drop NaN
            if not vals:
                _log(f"Compute readouts for '{ch_name}' first.", color="red")
                return
            varr = _np.asarray(vals, dtype=float)
            prev = (_state["fl"].get("gates") or {}).get(_cid)
            dlg = QDialog(central)
            dlg.setWindowTitle(f"Gate channel: {ch_name}")
            dlg.resize(540, 460)
            lay = QVBoxLayout(dlg)
            pw = _pg_setup.PlotWidget()
            counts, edges = _np.histogram(varr, bins=50)
            centers = (edges[:-1] + edges[1:]) / 2.0
            width = float(edges[1] - edges[0]) if len(edges) > 1 else 1.0
            pw.addItem(_pg_setup.BarGraphItem(x=centers, height=counts,
                                              width=width, brush=(120, 120, 210)))
            line = _pg_setup.InfiniteLine(pos=float(_np.median(varr)), angle=90,
                                          movable=True,
                                          pen=_pg_setup.mkPen('r', width=2))
            pw.addItem(line)
            pw.setLabel('bottom', f"{ch_name} mean intensity (continuous, retained)")
            pw.setLabel('left', "cells")
            lay.addWidget(pw)
            count_lbl = QLabel()
            lay.addWidget(count_lbl)

            def _grp_row(default_name):
                row = QWidget(); h = QHBoxLayout(row)
                h.setContentsMargins(0, 0, 0, 0)
                nm = _QLE(); nm.setText(default_name)
                h.addWidget(nm)
                exc = _QCB("exclude"); tgt = _QCB("target")
                h.addWidget(exc); h.addWidget(tgt)
                lay.addWidget(row)
                return {"name": nm, "exclude": exc, "target": tgt}

            g0 = _grp_row("negative")
            g1 = _grp_row("positive")

            def _update_counts():
                t = float(line.value())
                lo = int((varr <= t).sum()); hi = int((varr > t).sum())
                count_lbl.setText(f"threshold = {t:.1f}    "
                                  f"{g0['name'].text() or 'low'}: {lo}    "
                                  f"{g1['name'].text() or 'high'}: {hi}")
            line.sigPositionChanged.connect(_update_counts)
            for _w in (g0, g1):
                _w["name"].textChanged.connect(lambda *_: _update_counts())
            if prev:
                _pths = sorted(float(t) for t in prev.get("thresholds", []))
                if _pths:
                    line.setValue(_pths[0])
                for _w, gg in zip((g0, g1), prev.get("groups", [])):
                    _w["name"].setText(gg.get("name", _w["name"].text()))
                    _w["exclude"].setChecked(bool(gg.get("exclude")))
                    _w["target"].setChecked(bool(gg.get("target")))
            _update_counts()

            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(dlg.accept)
            bb.rejected.connect(dlg.reject)
            lay.addWidget(bb)
            if dlg.exec_() != QDialog.Accepted:
                return
            groups = [{"name": g0["name"].text().strip() or "negative",
                       "exclude": g0["exclude"].isChecked(),
                       "target": g0["target"].isChecked()},
                      {"name": g1["name"].text().strip() or "positive",
                       "exclude": g1["exclude"].isChecked(),
                       "target": g1["target"].isChecked()}]
            _state["fl"].setdefault("gates", {})[_cid] = {
                "thresholds": [float(line.value())], "groups": groups}
            _excl = [g["name"] for g in groups if g["exclude"]]
            _tgt = [g["name"] for g in groups if g["target"]]
            _log(f"Gate '{ch_name}': threshold {line.value():.1f}; "
                 f"exclude={_excl or 'none'}, target={_tgt or 'none'}.")

        btn_load_fl.clicked.connect(_on_load_fl)
        btn_rotate_fl.clicked.connect(_on_rotate_fl)
        btn_compute_readouts.clicked.connect(_on_compute_readouts)
        # Toggling flat-field re-runs the readouts (units change), but only once
        # cells + an FL stack are actually loaded — otherwise it's a no-op.
        chk_flatfield.toggled.connect(
            lambda _=None: _on_compute_readouts()
            if (_state.get("mosaic_cells") and _state["fl"].get("stack") is not None)
            else None)
        ff_method_combo.currentIndexChanged.connect(
            lambda _=None: _on_compute_readouts()
            if (chk_flatfield.isChecked() and _state.get("mosaic_cells")
                and _state["fl"].get("stack") is not None)
            else None)

        # ---- Run button + status log ----------------------------------------
        btn_run = QPushButton("Run pipeline")
        btn_run.setStyleSheet("font-weight: bold; padding: 6px;")
        left_layout.addWidget(btn_run)

        lbl_status_hdr = QLabel("Status / log:")
        left_layout.addWidget(lbl_status_hdr)

        status_box = QPlainTextEdit()
        status_box.setReadOnly(True)
        status_box.setMinimumHeight(150)
        status_box.setMaximumHeight(250)
        left_layout.addWidget(status_box)

        left_layout.addStretch(1)

        # ---- Dynamic target-dot sizing -------------------------------------
        # Dots are drawn in DATA units (pxMode=False) but their size is
        # recomputed on every zoom/resize so that:
        #   * zoomed in  → a roughly constant on-screen size (~TARGET_SCREEN_PX),
        #     which is small relative to the now-large cell, so you can confirm
        #     each point sits inside the membrane;
        #   * zoomed out → capped at a fraction of the AVERAGE cell diameter, so
        #     dots can never balloon into blobs covering multiple cells.
        _DOT_TARGET_SCREEN_PX = 9.0      # preferred on-screen diameter
        _DOT_CELL_FRACTION_CAP = 0.5     # max dot = half an average cell

        def _default_cell_diam_px():
            # Fallback until cellpose has measured real cells (e.g. Load-CSV
            # path before any Run): assume a ~15 µm cell.
            px = pxsz_spin.value() if pxsz_spin.value() > 0 else 0.5
            return 15.0 / px

        def _update_dot_sizes(*_args):
            vb = plot.getViewBox()
            try:
                px_per_screen = float(vb.viewPixelSize()[0])  # data units / screen px
            except Exception:
                return
            if px_per_screen <= 0:
                return
            avg_diam = _state.get("avg_cell_diam_px") or _default_cell_diam_px()
            cap_data = _DOT_CELL_FRACTION_CAP * avg_diam
            size_data = min(cap_data, _DOT_TARGET_SCREEN_PX * px_per_screen)
            _cells_item.setSize(size_data)
            _blanks_item.setSize(size_data)

        plot.getViewBox().sigRangeChanged.connect(_update_dot_sizes)
        plot.getViewBox().sigResized.connect(_update_dot_sizes)

        # (Corners scatter was created inline with the plot above as
        # _corners_item — no separate napari "Points layer" needed.)

        # ---- Helper functions -----------------------------------------------
        def _log(msg, color=None):
            """Append a message to the status box (optionally in color via HTML)."""
            if color:
                status_box.appendHtml(f'<span style="color:{color};">{msg}</span>')
            else:
                status_box.appendPlainText(msg)
            # Scroll to bottom
            sb = status_box.verticalScrollBar()
            sb.setValue(sb.maximum())

        # ---- Landmark helpers -----------------------------------------------
        # _state["landmarks"] is a list of {label, pixel|None, stage|None}; a
        # landmark is "complete" once both are filled. These helpers give the
        # fit/draw/export sites a dense [[x, y], ...] of the complete landmarks
        # (name kept as _corner_* so those long-standing callers are untouched).
        def _corner_pts():
            """Pixel coords [[x, y], ...] of the COMPLETE landmarks, in order —
            the fit / draw / ROI sites consume this (name kept for those
            callers). Aligned with _read_stage_pairs()."""
            return [[float(lm["pixel"][0]), float(lm["pixel"][1])]
                    for lm in _lmk.complete_landmarks(_state["landmarks"])]

        def _corner_count():
            """How many landmarks are complete (both pixel + stage)."""
            return _lmk.n_complete(_state["landmarks"])

        def _next_landmark_to_place():
            """Index whose pixel the next image-click fills: the armed landmark
            (if still missing a pixel), else the first landmark without a pixel."""
            lms = _state["landmarks"]
            ac = _state.get("active_landmark")
            if (ac is not None and 0 <= ac < len(lms)
                    and lms[ac].get("pixel") is None):
                return ac
            for i, lm in enumerate(lms):
                if lm.get("pixel") is None:
                    return i
            return None

        def _lm_num(text):
            """Extract a numeric value from possibly-messy field/clipboard text
            (stray space/comma/newline, or a label like 'P6 13.78'). Prefers a
            decimal token, else an integer; None if there is no number. Shared by
            the stage X/Y and focus Z fields so a paste with stray characters
            still parses (a QDoubleValidator would reject the whole paste)."""
            import re as _re_n
            t = (text or "").strip()
            if not t:
                return None
            m = _re_n.search(r"[-+]?\d+\.\d+", t) or _re_n.search(r"[-+]?\d+", t)
            return float(m.group(0)) if m else None

        def _lm_stage_from_fields(x_w, y_w):
            xv, yv = _lm_num(x_w.text()), _lm_num(y_w.text())
            if xv is None or yv is None:
                return None
            return [xv, yv]

        def _focus_surface_or_none():
            """Fit a focus height map from the Z-complete landmarks (stage µm, z),
            in the SAME stage frame the export uses. Returns (surface, note) on
            success or (None, reason). Requires >=6 focus-Z landmarks."""
            import numpy as _np_fs
            from focus_surface import fit_focus_surface as _ffs
            xy, z = _lmk.landmark_xyz_arrays(_state["landmarks"])
            if xy.shape[0] < 6:
                return None, f"need >=6 focus-Z landmarks, have {xy.shape[0]}"
            try:
                # Hand-typed landmark Z are DELIBERATE measurements — use all of
                # them (outlier_k huge = no autofocus-style rejection, which would
                # otherwise drop good points and shrink the trustworthy hull). A
                # genuinely bad value shows up as a high RMS the user can see + fix.
                surf = _ffs(_np_fs.column_stack([xy, z]), outlier_k=1e9)
            except Exception as _e:
                return None, f"surface fit failed: {_e}"
            return surf, (f"surface: {surf.n_used}/{xy.shape[0]} landmarks used, "
                          f"RMS {surf.rms_residual_um:.2f} µm")

        # ---- Focal Z-banding: shared plan + per-band export -----------------
        def _band_of_index(plan, i):
            """Band.index that input target i was assigned to (None if dropped)."""
            for _b in plan.bands:
                if i in _b.target_indices:
                    return _b.index
            return None

        def _gated_cells_for_banding():
            """(cells, stage_xy (N,2), cell_ids (N,), transform, cell_group) for the
            CURRENT gated selection — the SAME cells the gated export would produce:
            excluded cells dropped, FL target-gates applied (capped), clipped to the
            landmark hull, mapped to stage µm. `cell_group` maps cell_id -> sanitized
            gate label (present only for target-gate cells) so the export bakes the
            gate into each point name and the collected Raman keeps that label. None
            on any precondition failure."""
            import numpy as _np_gc, re as _re_gc
            cells_all = _state.get("mosaic_cells") or []
            if not cells_all or _corner_count() < 3:
                return None
            stage_pairs = _read_stage_pairs()
            if stage_pairs is None:
                return None
            try:
                from landmark_fit import fit_pixel_to_stage as _fps
                from registration import apply_similarity as _apsim
                import fl_channels as _flcx
                tcfg = cfg.get("targeting", {})
                cal = _fps(_np_gc.array(_corner_pts(), dtype=float),
                           _np_gc.array(stage_pairs, dtype=float),
                           min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                           source_size=_state["bf_img"].shape, auto_flip=True)
            except Exception:
                return None
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            cells = [c for c in cells_all if not c.get("excluded")]
            _hull = _lmk.convex_hull_polygon(_corner_pts())
            if _hull is not None and cells:
                from matplotlib.path import Path as _HPath
                _hp = _HPath([(float(v[0]), float(v[1])) for v in _hull])
                _ins = _hp.contains_points(
                    _np_gc.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                                 dtype=float))
                cells = [c for c, ok in zip(cells, _ins) if ok]
            gates = (_state.get("fl") or {}).get("gates") or {}
            g_excl, g_targets = _flcx.resolve_gates(cells, gates)
            cells = [c for c in cells if c.get("id") not in g_excl]
            cell_group = {}
            if g_targets:
                # Match the gated export: keep only the (capped) target-gate cells,
                # each tagged with its gate group so the collected Raman spectra stay
                # attached to that gate.
                try:
                    g_capped = _flcx.cap_gate_targets(cells, gates, g_targets)
                except Exception:
                    g_capped = g_targets
                _keep = set()
                for _label, _ids in g_capped.items():
                    # Translate the '{cid}:{group}' label back to the channel NAME for the
                    # exported group tag (after capping, which needs the cid label).
                    _safe = _re_gc.sub(r"[^A-Za-z0-9]+", "_",
                                       _fl_label_to_name(_label)).strip("_")
                    for _cid in _ids:
                        cell_group[int(_cid)] = _safe
                        _keep.add(int(_cid))
                cells = [c for c in cells if int(c.get("id", -1)) in _keep]
            if not cells:
                return None
            pix = _np_gc.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                               dtype=float)
            stg = _apsim(cal.transform, pix)
            ids = _np_gc.array([int(c.get("id", i + 1))
                                for i, c in enumerate(cells)], dtype=int)
            return cells, stg, ids, cal.transform, cell_group

        def _compute_band_plan():
            """Fit the surface + assign bands for the gated cells; store in
            _state['band_plan']. Returns (True, note) or (False, reason)."""
            import focal_bands as _fbx
            surf, note = _focus_surface_or_none()
            if surf is None:
                _state["band_plan"] = None
                return False, note
            sel = _gated_cells_for_banding()
            if sel is None:
                _state["band_plan"] = None
                return False, "no gated cells / calibration not ready"
            cells, stg, ids, transform, cell_group = sel
            tol = float(band_tol_spin.value())
            plan = _fbx.assign_bands(stg, surf, tol)
            cell_band = {}
            band_cells = {}
            for i, cid in enumerate(ids.tolist()):
                bidx = _band_of_index(plan, i)
                if bidx is None:
                    continue
                cell_band[int(cid)] = int(bidx)
                band_cells.setdefault(int(bidx), []).append(int(cid))
            # Distribute the PLACED blanks across the SAME bands by predicted Z, using
            # the cell plan's z0 + raw bins (via band_index_field, NOT a fresh
            # assign_bands) so blank band indices match the cells'. This is what makes
            # blanks appear in per-band acquisition → the collected results contain
            # blank spectra and background subtraction becomes available.
            band_blanks = {}
            _blank_stg = []
            _blank_ids_snap = []
            _bpx = _state.get("blank_px") or []
            if _bpx:
                try:
                    import blank_ids as _bid_c
                    from registration import apply_similarity as _apsim_bk
                    _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
                    _bpix = _np.array([[bx / _fac, by / _fac] for bx, by in _bpx],
                                      dtype=float)
                    _bstg = _apsim_bk(transform, _bpix)
                    _blank_stg = _bstg.tolist()
                    # Stable id per blank, snapshotted alongside blank_stg so the export
                    # fallback path can still name blanks by id (parallel to _blank_stg).
                    _bids_c, _bseq_c = _bid_c.synced(
                        _state.get("blank_ids") or [], len(_bpx),
                        int(_state.get("blank_seq", 0)))
                    _state["blank_ids"] = _bids_c; _state["blank_seq"] = _bseq_c
                    _blank_ids_snap = list(_bids_c)
                    _bb_idx, _bb_inh = _fbx.band_index_field(
                        _bstg, surf, tol, float(plan.z_min_um), int(plan.n_raw_bins))
                    # Bin every blank by its Z into the cell-bearing bands, INCLUDING
                    # out-of-hull blanks (extrapolated Z) — see bin_blanks_to_bands. This
                    # is only the compute-time snapshot for the log; export re-bins the
                    # LIVE blank set (_live_band_blanks) so blanks placed AFTER compute
                    # are still exported.
                    band_blanks, _n_extrap = _fbx.bin_blanks_to_bands(
                        _bb_idx, _bb_inh, band_cells)
                    if _n_extrap:
                        _log(f"[bands] {_n_extrap} blank(s) outside the focus-surface "
                             "hull — binned by extrapolated Z (add landmarks near them "
                             "for a measured Z).", color="orange")
                except Exception as _bke:
                    _log(f"[bands] blank band-assignment skipped: {_bke}",
                         color="orange")
            # Band indices are NOT stable across recomputes: index i is the fixed-Z
            # slice [z0 + i·width, …] with z0 = min predicted-Z of the gated set, so a
            # gate / exclusion / landmark-Z / tolerance change that shifts z0 (or the
            # width / bin count) renumbers the bands. When that layout changes, any
            # per-band export / collection / points-per-cell / timestamp state now
            # refers to a DIFFERENT physical band — drop it so nothing stale survives
            # (and the time estimate can't be silently wrong). An identical recompute
            # keeps it. Restore sets _band_plan_sig=None so it can re-apply saved state.
            import math as _math_bp
            _z0 = float(plan.z_min_um)
            _new_sig = (round(_z0, 4) if _math_bp.isfinite(_z0) else "empty",
                        round(float(plan.band_width_um), 4), int(plan.n_raw_bins))
            if (_state.get("_band_plan_sig") is not None
                    and _state["_band_plan_sig"] != _new_sig
                    and (_state.get("bands_exported") or _state.get("bands_collected")
                         or _state.get("band_npts"))):
                # TRACE what is being cleared into an audit trail (persisted in the
                # session) so a mid-run reset of the export/collection tracking is
                # never silently lost — a scientist can reconstruct what happened.
                import datetime as _dt_ba
                _rec = {
                    "when": _dt_ba.datetime.now().isoformat(timespec="seconds"),
                    "reason": "band layout changed (bands renumbered by a "
                              "tolerance / gate / exclusion change)",
                    "exported": sorted(int(i)
                                       for i in (_state.get("bands_exported") or set())),
                    "collected": sorted(int(i)
                                        for i in (_state.get("bands_collected") or set())),
                    "npts": {str(k): int(v)
                             for k, v in (_state.get("band_npts") or {}).items()},
                    "timestamps": {str(k): v for k, v
                                   in (_state.get("band_timestamps") or {}).items()},
                }
                _state.setdefault("band_audit", []).append(_rec)
                _n_exp = len(_rec["exported"]); _n_col = len(_rec["collected"])
                _state["bands_exported"] = set()
                _state["bands_collected"] = set()
                _state["band_npts"] = {}
                _state["band_timestamps"] = {}
                _log(f"[bands] band layout changed — CLEARED tracking for {_n_exp} "
                     f"exported / {_n_col} collected band(s); recorded to the band "
                     "audit trail (saved with the session).", color="orange")
            _state["_band_plan_sig"] = _new_sig
            _state["band_plan"] = {
                "plan": plan, "surface": surf, "transform": transform,
                "tolerance_um": tol, "z0_um": float(plan.z_min_um),
                "n_bands": int(plan.n_bands), "n_raw_bins": int(plan.n_raw_bins),
                "cell_ids": ids.tolist(), "cell_band": cell_band,
                "band_cells": band_cells, "cells": cells,
                "cell_group": cell_group,               # cell_id -> gate label
                "band_blanks": band_blanks,             # band_idx -> [blank idx]
                "blank_stg": _blank_stg,                # [[x_um, y_um], …] by blank idx
                "blank_ids_snap": _blank_ids_snap,      # stable id by blank idx (fallback)
            }
            _state.analysis.invalidate()     # plan/transform changed → drop field + fill cache
            _state["selected_band"] = None
            return True, (f"{plan.n_bands} bands · {note} · "
                          f"{len(plan.extrapolated_indices)} cells outside hull")

        def _live_band_blanks(bp):
            """Return ``{band_idx: [(blank_id, x_um, y_um, in_hull), ...]}`` for the
            CURRENT placed blanks, re-binned into the stored band plan at call time so
            blanks added AFTER Compute Bands are exported (the ``band_blanks``/
            ``blank_stg`` in ``bp`` are only the compute-time snapshot). The stored plan
            geometry (z0, n_raw_bins, transform, surface, tolerance, band_cells) does NOT
            depend on the blank set, so re-binning keeps the blank band indices consistent
            with the cells'.

            ``blank_id`` is the STABLE per-blank id (``_state['blank_ids']``, kept parallel
            to the placed blanks) so per-band exports never collide on a blank number even
            when blanks are removed between exports; ``in_hull`` False marks a blank binned
            by extrapolated Z (so export can warn). On any error it FALLS BACK to bp's
            compute-time snapshot (never fewer blanks than the old snapshot-only path;
            never raises into export)."""
            import numpy as _np_lb
            import blank_ids as _bid_lb
            import focal_bands as _fbx_lb

            def _from_snapshot():
                _bb = bp.get("band_blanks") or {}
                _stg = bp.get("blank_stg") or []
                _sids = bp.get("blank_ids_snap") or []
                out = {}
                for _bidx, _poss in _bb.items():
                    lst = []
                    for _p in _poss:
                        if 0 <= int(_p) < len(_stg):
                            _x, _y = _stg[int(_p)]
                            _id = _sids[int(_p)] if int(_p) < len(_sids) else int(_p) + 1
                            lst.append((int(_id), float(_x), float(_y), True))
                    if lst:
                        out[int(_bidx)] = lst
                return out

            _bpx = _state.get("blank_px") or []
            if not _bpx:
                # No blanks currently placed (removed since compute) → export none.
                return {}
            try:
                from registration import apply_similarity as _apsim_lb
                _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
                _bpix = _np_lb.array([[bx / _fac, by / _fac] for bx, by in _bpx],
                                     dtype=float)
                _bstg = _apsim_lb(bp["transform"], _bpix)
                _bb_idx, _bb_inh = _fbx_lb.band_index_field(
                    _bstg, bp["surface"], float(bp["tolerance_um"]),
                    float(bp["z0_um"]), int(bp["n_raw_bins"]))
                # Stable id per position (self-healing any length drift vs blank_px).
                _ids, _seq = _bid_lb.synced(_state.get("blank_ids") or [], len(_bpx),
                                            int(_state.get("blank_seq", 0)))
                _state["blank_ids"] = _ids; _state["blank_seq"] = _seq
                _bb, _ = _fbx_lb.bin_blanks_to_bands(
                    _bb_idx, _bb_inh, bp.get("band_cells") or {})
                _stgl = _bstg.tolist()
                out = {}
                for _bidx, _poss in _bb.items():
                    out[int(_bidx)] = [
                        (int(_ids[_p]) if _p < len(_ids) else int(_p) + 1,
                         float(_stgl[_p][0]), float(_stgl[_p][1]), bool(_bb_inh[_p]))
                        for _p in _poss]
                return out
            except Exception as _lbe:
                _log(f"[bands] live blank re-bin failed ({_lbe}); using the "
                     "compute-time blank snapshot instead.", color="orange")
                return _from_snapshot()

        def _export_one_band(band_idx):
            """Write band `band_idx`'s cells as a WITec point-list CSV next to the
            Output CSV. Each cell expands to its sample points named
            `{gate}_c{id}_p{k}` (gate prefix only where a target gate applies), so
            the collected Raman keeps the gate label. Marks the band exported.
            Returns a summary string; the file path lands in _state['point_list_path']."""
            import os as _os_b, numpy as _np_b
            from registration import apply_similarity as _apsim
            from pointlist_export import write_point_list_csv as _wplc
            from targeting import TargetPoint as _TP
            bp = _state.get("band_plan")
            if bp is None:
                return "ERROR: compute bands first."
            cids = bp["band_cells"].get(int(band_idx), [])
            if not cids:
                return f"band {band_idx}: no cells."
            by_id = {int(c.get("id")): c for c in bp["cells"]}
            cell_group = bp.get("cell_group") or {}
            # LIVE points/cell (not the compute-time snapshot) so the operator can
            # vary it band-to-band; record what THIS band was exported at so it is
            # tracked, persisted, and shown in the band list + time estimate. Cell
            # membership is Z-based and npts-independent, and each cell lives in one
            # band, so per-band point counts never conflict.
            npts = int(pts_per_cell_spin.value())
            _state.setdefault("band_npts", {})[int(band_idx)] = npts
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            rows = []      # (name, x_px, y_px, source_label)
            for cid in cids:
                c = by_id.get(cid)
                if c is None:
                    continue
                grp = cell_group.get(cid)
                prefix = (grp + "_") if grp else ""
                for _k, (_px, _py) in enumerate(_sample_points_for_cell(c, npts)):
                    rows.append((f"{prefix}c{cid}_p{_k}", _px, _py, cid))
            if not rows:
                return f"band {band_idx}: no cells."
            pix = _np_b.array([[r[1] / fac, r[2] / fac] for r in rows], dtype=float)
            stg = _apsim(bp["transform"], pix)
            tgts = [_TP(name=rows[j][0], x_um=float(stg[j, 0]),
                        y_um=float(stg[j, 1]), kind="cell", source_label=rows[j][3])
                    for j in range(len(rows))]
            # Append this band's blanks so per-band acquisition collects background
            # points → enables background subtraction. Re-binned LIVE from the current
            # placed blanks (_live_band_blanks), NOT bp's compute-time snapshot, so
            # blanks added AFTER Compute Bands are included in the export.
            _band_blanks = _live_band_blanks(bp).get(int(band_idx), [])
            _nbk = 0; _n_out = 0
            for (_bid_, _bx, _by, _inh) in _band_blanks:
                tgts.append(_TP(name=f"blank_{int(_bid_):03d}",
                                x_um=float(_bx), y_um=float(_by),
                                kind="blank", source_label=0))
                _nbk += 1
                if not _inh:
                    _n_out += 1
            # Same visibility as band-compute: warn when a blank landed here by
            # extrapolated (out-of-hull) Z, so an operator placing blanks after Compute
            # Bands still sees it (compute-time blanks already got this notice).
            if _n_out:
                _log(f"[bands] band {band_idx}: {_n_out} blank(s) outside the "
                     "focus-surface hull — binned by extrapolated Z (add landmarks near "
                     "them for a measured Z).", color="orange")
            _setz = {b.index: b.set_z_um
                     for b in bp["plan"].bands}.get(int(band_idx), 0.0)
            out = (out_csv_edit.text().strip()
                   or out_csv_edit.placeholderText().strip())
            base, ext = _os_b.path.splitext(out)
            path = f"{base}_band_{int(band_idx):02d}_z{_setz:+.1f}{ext or '.csv'}"
            _wplc(tgts, path)
            _state["point_list_path"] = path
            _state.setdefault("bands_exported", set()).add(int(band_idx))
            return (f"band {band_idx} (set-Z {_setz:+.1f} µm): wrote {len(tgts)} "
                    f"pts / {len(cids)} cells"
                    + (f" + {_nbk} blanks" if _nbk else "")
                    + f" → {_os_b.path.basename(path)}")

        def _band_index_at_pixel(x_px, y_px):
            """Band index at a BF pixel, or None if no plan / outside the hull."""
            import numpy as _np_bc
            import focal_bands as _fbx
            from registration import apply_similarity as _apsim
            bp = _state.get("band_plan")
            if bp is None:
                return None
            stg = _apsim(bp["transform"], _np_bc.array([[x_px, y_px]], dtype=float))
            idx, inh = _fbx.band_index_field(stg, bp["surface"], bp["tolerance_um"],
                                             bp["z0_um"], bp["n_raw_bins"])
            if not bool(inh[0]):
                return None
            return int(idx[0])

        def _reveal_folder(path):
            """Open the folder containing `path` in the file manager (Windows)."""
            try:
                import os as _os_rf
                _d = _os_rf.path.dirname(str(path)) or "."
                if _os_rf.path.isdir(_d):
                    _os_rf.startfile(_d)
            except Exception:
                pass

        def _apply_band_row_highlight():
            """Reflect selected_band in the row backgrounds — synchronous, touching
            only the existing row widgets (no list rebuild), so the highlight is
            instant."""
            sel = _state.get("selected_band")
            bp = _state.get("band_plan")
            if bp is None:
                return
            _bands = bp["plan"].bands
            for _i in range(min(band_list.count(), len(_bands))):
                _it = band_list.item(_i)
                _w = band_list.itemWidget(_it) if _it is not None else None
                if _w is None:
                    continue
                _on = (sel is not None and int(_bands[_i].index) == int(sel))
                _w.setStyleSheet("#bandrow { background: #cfe0ff; }" if _on else "")

        def _select_band(band_idx):
            """Highlight a band WITHOUT exporting — INSTANT: just restyle the row
            background and redraw the selected-edge contour. Does NOT rebuild the
            list or re-tint the fill overlay (both expensive and unchanged by a mere
            selection — the fill colours the bands, only the thin edge moves)."""
            _state["selected_band"] = int(band_idx)
            _apply_band_row_highlight()           # instant list highlight, no rebuild
            _update_band_sel_edge()               # cheap edge redraw (~1 ms)

        def _export_band_from_button(band_idx):
            """Per-row Export button: highlight + export this band and open its
            folder. The list rebuild is DEFERRED so the clicked button isn't
            destroyed mid-click."""
            _state["selected_band"] = int(band_idx)
            _msg = _export_one_band(band_idx)
            _state.analysis.invalidate(fill_only=True)   # re-tint (exported status changed)
            _refresh_band_overlay()
            _log("[bands] " + _msg)
            _reveal_folder(_state.get("point_list_path"))
            _refresh_band_list_soon()

        def _handle_band_click(x_px, y_px):
            # Clicking a band region on the BF HIGHLIGHTS that band (same as a list
            # row click); export is the list's per-row Export button.
            bi = _band_index_at_pixel(x_px, y_px)
            if bi is None:
                _log("[bands] no band here (compute bands; click inside the hull).")
                return
            _select_band(bi)
            _has_cells = bi in (_state.get("band_plan") or {}).get("band_cells", {})
            _log(f"[bands] highlighted band {bi}"
                 + ("" if _has_cells else " (no cells here)") + ".")

        def _load_band_result(path):
            """Load a band's WITec result file: accumulate coverage (its cells ->
            measured), identify + mark the matching band COMPLETE, and refresh the
            band list, overlay, and section-5 coverage. Bands load in any order."""
            import numpy as _np_lb
            import pointlist_results as _plr
            import focal_bands as _fbx
            try:
                _laser = float((cfg.get("maps") or [{}])[0].get("laser_nm", 532))
            except Exception:
                _laser = 532.0
            try:
                names_spec, _wn = _plr.read_pointlist_result(path, laser_nm=_laser)
            except Exception as exc:
                return f"ERROR: could not read — {exc}"
            ids = []
            for _nm in names_spec:
                try:
                    _p = _plr.parse_point_name(_nm)
                    if _p.kind == "cell":
                        ids.append(int(_p.cell_id))
                except ValueError:
                    pass
            _state["measured_ids"] = (set(_state.get("measured_ids") or set())
                                      | set(ids))
            bp = _state.get("band_plan")
            _note = ""
            if bp is not None:
                _bi, _nm_, _nu_ = _fbx.identify_collected_band(ids, bp["cell_band"])
                if _bi is None:
                    _note = " (no band matched — stale plan?)"
                else:
                    _state.setdefault("bands_collected", set()).add(int(_bi))
                    from datetime import datetime as _dt_lb
                    _now = _dt_lb.now().isoformat(timespec="seconds")
                    _state.setdefault("band_timestamps", {})[int(_bi)] = _now
                    _note = f" → band {_bi} COMPLETE ({_nm_} cells) @ {_now}"
            _state.analysis.invalidate(fill_only=True)   # collected-status changed → re-tint fill only
            try:                                   # refresh section-5 coverage green
                _labels = _state.get("labels")
                if _labels is not None and bp is not None:
                    _present = {int(v) for v in _np_lb.unique(_labels) if v != 0}
                    _target = set(int(k) for k in bp["cell_band"].keys())
                    _measured = _state.get("measured_ids") or set()
                    _show_coverage_image(_labels, _measured, _target, _present)
                    _apply_layer_display()   # show the vector fills per the toggle
            except Exception:
                pass
            # Auto-feed the Explore Raman analysis: merge this band's spectra into the
            # running band_results (seed=existing) so the spectral viewer lights up as
            # bands are collected — no separate "Load band results…" step needed. Reuse
            # the names_spec/_wn already read above (no second file read). A merge
            # failure (e.g. a wavenumber-axis mismatch vs. earlier bands) must NOT break
            # the coverage / completion tracking, so it is guarded and only logged.
            try:
                _resm = _plr.merge_band_results(
                    [path], reader=lambda _p: (names_spec, _wn), laser_nm=_laser,
                    seed=_state.get("band_results"))
                _set_band_results(_resm)
            except Exception as _mbe:
                _log(f"[bands] band loaded, but adding it to the Raman analysis "
                     f"failed ({_mbe}); the spectral viewer is unchanged.",
                     color="orange")
            _refresh_band_list()
            _refresh_band_overlay()
            _ts = _state.get("band_timestamps") or {}
            if len(_ts) >= 2:                     # composite-assembly time span
                _vals = sorted(_ts.values())
                try:
                    from datetime import datetime as _dt2
                    _span = (_dt2.fromisoformat(_vals[-1])
                             - _dt2.fromisoformat(_vals[0]))
                    _log(f"[bands] composite assembly: {len(_ts)} bands over "
                         f"{_span} ({_vals[0]} → {_vals[-1]})")
                except Exception:
                    pass
            return f"loaded {len(ids)} cells{_note}"

        def _rebuild_landmark_table():
            """Rebuild the section-2 rows from _state['landmarks']. Called on
            add / delete / place / restore — NOT on stage edits (those update the
            model in place so the field keeps focus)."""
            from qtpy.QtGui import QDoubleValidator as _QDV_lm
            while _lm_table_l.count():
                _w = _lm_table_l.takeAt(0).widget()
                if _w is not None:
                    _w.setParent(None)
            _lm_row_widgets.clear()
            for i, lm in enumerate(_state["landmarks"]):
                row = QWidget(); rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
                name_w = QLineEdit(str(lm.get("label", f"P{i + 1}")))
                # 11px (matches the header) + 76px so "TOP-RIGHT"/"BOT-RIGHT"
                # fit with margin and stay legible when the panel compresses.
                name_w.setMaximumWidth(48)
                name_w.setStyleSheet("font-size: 11px;")
                place_w = QPushButton()
                place_w.setMinimumWidth(34); place_w.setMaximumWidth(36)
                px = lm.get("pixel")
                # Compact: show a status glyph, not the (wide) pixel coord — the
                # exact pixel goes in the tooltip so the column stays narrow.
                place_w.setText("✓" if px else "set")
                place_w.setToolTip(
                    f"pixel ({px[0]:.0f}, {px[1]:.0f}) — click to re-place" if px
                    else "Arm this landmark, then click the image to set its "
                         "pixel (freehand — click the exact feature).")
                x_w = QLineEdit(); x_w.setMaximumWidth(60)
                x_w.setAlignment(Qt.AlignmentFlag.AlignRight)
                y_w = QLineEdit(); y_w.setMaximumWidth(60)
                y_w.setAlignment(Qt.AlignmentFlag.AlignRight)
                # No QDoubleValidator on X/Y (same reason as the Z box below): it
                # would reject a whole paste that carries a stray character.
                # _lm_stage_from_fields extracts the numbers on commit.
                st = lm.get("stage")
                if st:
                    x_w.setText(f"{st[0]:g}"); y_w.setText(f"{st[1]:g}")
                z_w = QLineEdit(); z_w.setMaximumWidth(60)
                # NB: intentionally NO QDoubleValidator here. A QDoubleValidator
                # marks the whole string Invalid and Qt then rejects the ENTIRE
                # paste whenever the clipboard carries a stray space/comma/newline
                # (e.g. a value copied out of a comma list or a table cell) — which
                # surfaced as "some Z boxes won't accept a paste". _mk_z_upd below
                # tolerantly extracts + normalizes the number on commit instead.
                z_w.setAlignment(Qt.AlignmentFlag.AlignRight)
                _zz = lm.get("z")
                if _zz is not None:
                    z_w.setText(f"{_zz:g}")
                res_w = QLabel("—"); res_w.setMinimumWidth(38)
                res_w.setStyleSheet("color: gray; font-size: 11px;")
                del_w = QPushButton("✕"); del_w.setMaximumWidth(24)
                del_w.setToolTip("Remove this landmark.")
                for _w in (name_w, place_w, x_w, y_w, z_w, res_w, del_w):
                    rl.addWidget(_w)
                rl.addStretch(1)
                _lm_table_l.addWidget(row)
                _lm_row_widgets.append({"place": place_w, "x": x_w, "y": y_w,
                                        "z": z_w, "res": res_w})

                def _mk_name_upd(ii, w):
                    def _u():
                        if 0 <= ii < len(_state["landmarks"]):
                            _state["landmarks"][ii]["label"] = (
                                w.text().strip() or f"P{ii + 1}")
                    return _u

                def _mk_stage_upd(ii, xw, yw):
                    def _u():
                        if 0 <= ii < len(_state["landmarks"]):
                            _stg = _lm_stage_from_fields(xw, yw)
                            _state["landmarks"][ii]["stage"] = _stg
                            if _stg is not None:      # tidy messy pasted text
                                for _w2, _v2 in ((xw, _stg[0]), (yw, _stg[1])):
                                    _n2 = f"{_v2:g}"
                                    if _w2.text() != _n2:
                                        _w2.blockSignals(True)
                                        _w2.setText(_n2)
                                        _w2.blockSignals(False)
                        _refresh_fit_accuracy()
                    return _u

                def _mk_z_upd(ii, zw):
                    """Persist the per-landmark focus Z (µm), tolerant of a messy
                    paste (via _lm_num) and normalizing the field. Blank/no-number
                    clears it. Feeds the Z-banding height map."""
                    def _u():
                        if not (0 <= ii < len(_state["landmarks"])):
                            return
                        _val = _lm_num(zw.text())
                        _state["landmarks"][ii]["z"] = _val
                        if _val is not None:
                            _norm = f"{_val:g}"
                            if zw.text() != _norm:        # tidy the displayed text
                                zw.blockSignals(True)
                                zw.setText(_norm)
                                zw.blockSignals(False)
                    return _u
                name_w.editingFinished.connect(_mk_name_upd(i, name_w))
                place_w.clicked.connect((lambda ii: (lambda: _arm_landmark(ii)))(i))
                x_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
                y_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
                z_w.editingFinished.connect(_mk_z_upd(i, z_w))
                del_w.clicked.connect(
                    (lambda ii: (lambda: _delete_landmark(ii)))(i))

        def _arm_landmark(i):
            _state["active_landmark"] = i
            _update_corner_ui()
            lm = _state["landmarks"][i] if 0 <= i < len(_state["landmarks"]) else {}
            _log(f"Click the image to "
                 f"{'re-place' if lm.get('pixel') else 'place'} "
                 f"'{lm.get('label', '')}'.", color="#aa4400")

        def _add_landmark():
            n = len(_state["landmarks"])
            _state["landmarks"].append(
                {"label": f"P{n + 1}", "pixel": None, "stage": None, "z": None})
            _rebuild_landmark_table()
            _arm_landmark(len(_state["landmarks"]) - 1)

        def _delete_landmark(i):
            if 0 <= i < len(_state["landmarks"]):
                del _state["landmarks"][i]
            _state["active_landmark"] = None
            _rebuild_landmark_table(); _redraw_corners(); _refresh_fit_accuracy()

        def _quick_add_corners():
            _state["landmarks"] = _lmk.default_corner_landmarks()
            _state["active_landmark"] = None
            _rebuild_landmark_table(); _redraw_corners(); _refresh_fit_accuracy()
            if _state.get("bf_img") is not None:
                _arm_landmark(0)

        def _clear_all_landmarks():
            _state["landmarks"] = []
            _state["active_landmark"] = None
            _rebuild_landmark_table(); _redraw_corners(); _refresh_fit_accuracy()

        def _update_corner_ui():
            if _state.get("bf_img") is None:
                lbl_next_corner.setText("Next: (load BF first)")
                lbl_next_corner.setStyleSheet("font-weight: bold;")
            else:
                nxt = _next_landmark_to_place()
                if nxt is not None:
                    lbl_next_corner.setText(
                        f"Next: click image to place "
                        f"'{_state['landmarks'][nxt]['label']}'")
                    lbl_next_corner.setStyleSheet(
                        "font-weight: bold; color: #aa4400;")
                else:
                    nc = _lmk.n_complete(_state["landmarks"])
                    lbl_next_corner.setText(
                        f"✓ pixels placed — {nc} complete landmark(s)")
                    lbl_next_corner.setStyleSheet(
                        "font-weight: bold; color: green;")
            ac = _state.get("active_landmark")
            for _i2, rw in enumerate(_lm_row_widgets):
                rw["place"].setStyleSheet(
                    "border: 1px solid #aa4400;" if _i2 == ac else "")
            _refresh_fit_accuracy()

        _btn_add_lm.clicked.connect(_add_landmark)
        _btn_quick_corners.clicked.connect(_quick_add_corners)
        btn_reset_corners.clicked.connect(_clear_all_landmarks)
        _rebuild_landmark_table()
        _update_corner_ui()

        # ---- Loading indicator (busy dialog) --------------------------------
        def _show_loading(msg):
            """Show a small modal busy dialog so a long load reads as 'working',
            not 'frozen'. Best-effort: if the dialog can't be created, the load
            still proceeds (just without the indicator)."""
            try:
                from qtpy.QtWidgets import QProgressDialog, QApplication as _QApp
                dlg = _state.get("_load_dlg")
                if dlg is None:
                    # Parent to the MAIN WINDOW, not this tab's `central`. The
                    # Targeting and Explore panels are swapped in/out of the main
                    # window's central area (_show_central_override →
                    # takeCentralWidget reparents the inactive one to None, i.e. a
                    # hidden top-level with stale geometry). Parenting the busy
                    # dialog to `central` made it appear in a different position
                    # when saving from Explore (Targeting central hidden/detached)
                    # vs from Targeting (central visible). The main window is
                    # always visible, so the dialog now centers identically
                    # regardless of which tab triggered the save/load.
                    try:
                        _dlg_parent = viewer.window._qt_window
                    except Exception:
                        _dlg_parent = central
                    dlg = QProgressDialog(msg, None, 0, 0, _dlg_parent)  # 0,0 = busy
                    dlg.setWindowTitle("Loading")
                    dlg.setCancelButton(None)
                    dlg.setMinimumDuration(0)
                    dlg.setAutoClose(False)
                    dlg.setAutoReset(False)
                    try:
                        dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
                    except Exception:
                        pass
                    _state["_load_dlg"] = dlg
                dlg.setLabelText(msg)
                dlg.show(); dlg.raise_()
                _QApp.processEvents()        # paint it before the worker starts
            except Exception as _e:
                print(f"[loading] indicator skipped: {_e}", flush=True)

        def _hide_loading():
            # Fully DISMISS and DESTROY the dialog rather than just hide()-ing it.
            # A reused QProgressDialog that is only hidden keeps its internal
            # force-show timer/state alive and can briefly re-appear when the
            # window is re-activated (e.g. after the monitor sleeps or you switch
            # back to the app) — the _RepaintOnWake filter's activate/show repaint
            # is enough to make a stale hidden dialog flash. reset() is its proper
            # dismissal; deleteLater() ensures no lingering hidden modal window.
            try:
                dlg = _state.get("_load_dlg")
                if dlg is not None:
                    _state["_load_dlg"] = None
                    dlg.reset()
                    dlg.close()
                    dlg.deleteLater()
            except Exception:
                pass

        # ---- BF load: heavy read off-thread, Qt apply on the main thread ----
        def _read_bf_arrays(path):
            """Heavy, Qt-free half of a BF load: read the file, make a float32
            grayscale, build the display overview, and compute percentile
            contrast. Returns a dict. Safe to run on a worker thread."""
            path = str(path)
            img = _imread(path)
            if img.ndim == 3:
                # Accumulate the channel mean directly in float32 (not numpy's
                # default float64) — on an ~800 Mpx RGB mosaic that halves a
                # multi-GB transient with no meaningful precision loss.
                img = img.mean(axis=-1, dtype=_np.float32)
            else:
                img = img.astype(_np.float32)
            ov, ds, H_full, W_full = _make_overview(img)
            lo = float(_np.percentile(ov, 2.0))   # off the overview: fast + representative
            hi = float(_np.percentile(ov, 98.0))
            if hi <= lo:
                hi = lo + 1.0
            return {"path": path, "img": img, "ov": ov, "ds": ds,
                    "lo": lo, "hi": hi, "H": H_full, "W": W_full}

        def _apply_bf_loaded(res):
            """Main-thread half of a BF load: push the arrays into the viewer and
            reset all dependent UI/state. MUST run on the GUI thread."""
            from qtpy.QtCore import QRectF as _QRectF
            path = res["path"]; img = res["img"]
            _state["bf_img"] = img
            _state["bf_path"] = path
            # Show a small overview mapped onto the full-res coordinate box (via
            # setRect) instead of the whole ~800 Mpx array, so pan/zoom blits a
            # fixed small QImage rather than re-downsampling the mosaic every
            # frame. Full-res detail is composited on zoom-in (_lod_update_single).
            ov = res["ov"]; ds = res["ds"]; lo = res["lo"]; hi = res["hi"]
            W_full = res["W"]; H_full = res["H"]
            _state["bf_overview_ds"] = ds
            _bf_item.setOpts(autoDownsample=False)
            _bf_item.setImage(ov, levels=(lo, hi), autoLevels=False)
            if ds > 1:
                _bf_item.setRect(_QRectF(0.0, 0.0, float(W_full), float(H_full)))
            # Remember the percentile base levels + reset B/C sliders to neutral.
            _state["bf_base_levels"] = (lo, hi)
            _bc_vals["bf"] = [0, 0]
            if _bc_target() == "bf":
                for _s in (sld_bright, sld_contrast):
                    _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
            # Fit the whole BF into the view so it fills the panel (aspect-locked).
            _h, _w = int(img.shape[0]), int(img.shape[1])
            plot.getViewBox().setRange(xRange=(0, _w), yRange=(0, _h), padding=0.02)
            _log(f"  BF shape: {img.shape}")

            # New BF → any prior coverage overlay is stale; restore the plain dots.
            _coverage_item.clear()
            try:
                from qtpy.QtGui import QPainterPath as _QPP_clr
                for _cfi_clr in _cell_fill_items.values():
                    _cfi_clr.setPath(_QPP_clr())   # drop stale vector status fills
            except Exception:
                pass
            _state["_cov_args"] = None
            _state["measured_ids"] = None
            _state["scan_path"] = None
            _cells_item.setVisible(True)
            _blanks_item.setVisible(True)
            # A plain BF load clears any stitched-mosaic level-of-detail state;
            # the stitch handler re-sets _state["stitch"] AFTER calling _load_bf.
            _state["stitch"] = None
            # A new BF invalidates any drawn gate polygons (they're image-specific).
            # Clear them + their curves so a later restore/recompute can never gate
            # the new cells against a previous image's polygons. A session restore
            # (which starts with this apply) then re-populates only what it saved.
            _state["region_polys"] = []
            _state["include_polys"] = []
            _redraw_region_polys()
            _redraw_include_polys()
            _bf_detail.clear()
            _lod_detail_region["box"] = None   # stale crop must not be reused
            # A new/different BF invalidates any loaded FL overlay (different FOV)
            # and its per-cell readouts; force a fresh FL load + recompute.
            _fl = _state.get("fl")
            if _fl is not None:
                _fl["stack"] = None; _fl["path"] = None; _fl["orig_name"] = None
            _fl_item.clear()
            tgl_fl.blockSignals(True); tgl_fl.setChecked(False)
            tgl_fl.setEnabled(False); tgl_fl.blockSignals(False)
            for _c in (_state.get("mosaic_cells") or []):
                _c.pop("fl", None)
            _refresh_fl_status()
            _refresh_readouts_indicator()

            # Clear corners
            _do_reset_corners()

            import os as _os
            short = _os.path.basename(path)
            _state["bf_orig_name"] = short
            lbl_bf_filename.setText(short)
            lbl_bf_filename.setStyleSheet("color: black;")
            _update_corner_ui()
            lbl_next_corner.setText(f"Next: {_CORNER_LABELS[0]}")
            lbl_next_corner.setStyleSheet("font-weight: bold; color: #aa4400;")
            _log(f"Loaded BF: {short}")

        def _load_bf(path):
            """Synchronous BF load — used by session restore / programmatic
            callers that must have the image in place before continuing."""
            try:
                res = _read_bf_arrays(path)
            except Exception as exc:
                _log(f"ERROR loading BF: {exc}", color="red")
                return
            _apply_bf_loaded(res)

        from qtpy.QtCore import QObject as _QObject, Signal as _Signal

        class _BfLoadSignals(_QObject):
            done = _Signal(object)        # carries the result dict, or an Exception

        def _load_bf_async(path):
            """Interactive BF load: read the (possibly multi-GB) file on a worker
            thread behind a busy dialog so the window stays responsive, then apply
            it on the main thread when ready."""
            path = str(path)
            if _state.get("_bf_loading"):
                _log("Still loading the previous image — please wait.",
                     color="orange")
                return
            import os as _os, threading
            _state["_bf_loading"] = True
            _show_loading(f"Loading {_os.path.basename(path)} …")
            sig = _BfLoadSignals()
            _state["_bf_load_sig"] = sig    # keep a ref so it isn't GC'd mid-load

            def _on_done(res):
                _state["_bf_loading"] = False
                _hide_loading()
                if isinstance(res, Exception):
                    _log(f"ERROR loading BF: {res}", color="red")
                    return
                try:
                    _apply_bf_loaded(res)
                except Exception as exc:
                    _log(f"ERROR displaying BF: {exc}", color="red")

            try:                            # force main-thread (queued) delivery
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.done.connect(_on_done)

            def _work():
                try:
                    r = _read_bf_arrays(path)
                except Exception as e:
                    r = e
                sig.done.emit(r)

            threading.Thread(target=_work, daemon=True, name="bf-load").start()

        # Patch drop handler now that the loaders are defined
        central._on_drop = _load_bf_async

        # ---- Whole-slide level-of-detail (full-res zoom for stitched mosaics) -
        from qtpy.QtCore import QTimer as _QTimer_lod, QRectF as _QRectF_lod
        _lod_timer = _QTimer_lod()
        _lod_timer.setSingleShot(True)
        _lod_timer.setInterval(80)     # detail resolves sooner after you stop panning

        def _lod_update_single():
            """Detail layer for a single in-memory pre-stitched TIFF: when zoomed
            in past a threshold, crop the visible region from the full-res array
            (_state["bf_img"]) onto _bf_detail so native pixels show through the
            downsampled overview; clear it when zoomed out. No-op until a big BF
            (overview downsample factor > 1) is loaded.

            To keep panning sharp, the crop covers the viewport PLUS a margin, and
            a re-crop is skipped entirely while the viewport stays inside the
            already-loaded crop — so short drags never flash the blurry overview."""
            full = _state.get("bf_img")
            ds = _state.get("bf_overview_ds", 1)
            if full is None or ds <= 1:
                _bf_detail.clear(); _lod_detail_region["box"] = None
                return
            try:
                H, W = int(full.shape[0]), int(full.shape[1])
                (vx0, vx1), (vy0, vy1) = plot.getViewBox().viewRange()
                x0 = max(0, int(vx0)); y0 = max(0, int(vy0))
                x1 = min(W, int(_np.ceil(vx1))); y1 = min(H, int(_np.ceil(vy1)))
                vw = x1 - x0; vh = y1 - y0
                DETAIL_MAX = 4000     # only crop once the view is small/cheap enough
                if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                    _bf_detail.clear(); _lod_detail_region["box"] = None
                    return
                # Already-loaded native pixels cover the viewport → nothing to do.
                # A crop stays valid for any sub-view of the region it covers, so
                # small pans (and zoom-ins) reuse it instead of flashing the
                # overview — this is what removes the blur on a short drag.
                box = _lod_detail_region["box"]
                if (box is not None and _bf_detail.isVisible()
                        and box[0] <= x0 and box[1] <= y0
                        and box[2] >= x1 and box[3] >= y1):
                    return
                # Load the viewport PLUS a margin so the next few small drags land
                # inside the crop. Cap the crop side so the margin can't blow up
                # memory near the DETAIL_MAX zoom.
                MARGIN = 0.4; CROP_MAX = 6000
                mx = int(vw * MARGIN); my = int(vh * MARGIN)
                cx0 = max(0, x0 - mx); cy0 = max(0, y0 - my)
                cx1 = min(W, x1 + mx); cy1 = min(H, y1 + my)
                if (cx1 - cx0) > CROP_MAX or (cy1 - cy0) > CROP_MAX:
                    cx0, cy0, cx1, cy1 = x0, y0, x1, y1     # margin too big → exact
                crop = full[cy0:cy1, cx0:cx1]
                lv = getattr(_bf_item, "levels", None)
                if lv is not None:
                    _bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])),
                                        autoLevels=False)
                else:
                    _bf_detail.setImage(crop, autoLevels=False)
                _bf_detail.setRect(_QRectF_lod(float(cx0), float(cy0),
                                               float(cx1 - cx0), float(cy1 - cy0)))
                _bf_detail.setVisible(tgl_bf.isChecked())
                _lod_detail_region["box"] = (cx0, cy0, cx1, cy1)
            except Exception as _exc:
                print(f"[LOD-single] detail skipped: {_exc}", flush=True)
                _bf_detail.clear(); _lod_detail_region["box"] = None

        def _lod_update():
            """When a stitched mosaic is loaded and the user zooms in past a
            threshold, composite full-resolution pixels for the visible region
            from the original tiles and show them over the overview. Cleared
            (overview only) when zoomed out or no mosaic is loaded."""
            st = _state.get("stitch")
            if not st or not st.get("plan"):
                _lod_update_single()      # single pre-stitched TIFF detail path
                return
            try:
                import tifffile as _tff3
                plan = st["plan"]; fac = st["overview_factor"]; bfk = st["bf_channel"]
                tw, th = plan["tw"], plan["th"]; W, H = plan["W"], plan["H"]
                (vx0, vx1), (vy0, vy1) = plot.getViewBox().viewRange()
                fx0 = max(0.0, vx0 * fac); fy0 = max(0.0, vy0 * fac)
                fx1 = min(float(W), vx1 * fac); fy1 = min(float(H), vy1 * fac)
                vw = fx1 - fx0; vh = fy1 - fy0
                DETAIL_MAX = 5000  # full-res px; only load detail when zoomed in
                if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                    _bf_detail.clear()
                    return
                fx0i = int(fx0); fy0i = int(fy0)
                fx1i = int(_np.ceil(fx1)); fy1i = int(_np.ceil(fy1))
                cw = fx1i - fx0i; ch = fy1i - fy0i
                crop = _np.zeros((ch, cw), _np.uint16)
                paths = plan["tiles"][bfk]; pos = plan["pos"]
                # Flat-field (lazy-computed once + cached) flattens per-tile
                # vignette; placing only each tile's non-overlapping CORE trims
                # the vignette-darkened borders so tiles abut without a seam.
                ff = st.get("flatfield")
                if ff is None and not st.get("_ff_tried"):
                    st["_ff_tried"] = True
                    try:
                        import stitch_montage as _sm3
                        ff = _sm3.estimate_flatfield(plan, bfk, sample=80)
                        st["flatfield"] = ff
                    except Exception as _ffe:
                        print(f"[LOD] flat-field skipped: {_ffe}", flush=True)
                for idx, (tx, ty) in pos.items():
                    if idx not in paths:
                        continue
                    if tx + tw <= fx0i or tx >= fx1i or ty + th <= fy0i or ty >= fy1i:
                        continue
                    img = _tff3.imread(paths[idx])
                    if ff is not None:
                        img = _np.clip(img.astype(_np.float32)
                                       / _np.maximum(ff, 1e-3), 0, 65535).astype(_np.uint16)
                    dx0 = max(tx, fx0i); dy0 = max(ty, fy0i)
                    dx1 = min(tx + tw, fx1i); dy1 = min(ty + th, fy1i)
                    crop[dy0 - fy0i:dy1 - fy0i, dx0 - fx0i:dx1 - fx0i] = \
                        img[dy0 - ty:dy1 - ty, dx0 - tx:dx1 - tx]
                lv = getattr(_bf_item, "levels", None)
                if lv is not None:
                    _bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])))
                else:
                    _bf_detail.setImage(crop)
                _bf_detail.setRect(_QRectF_lod(fx0i / fac, fy0i / fac,
                                               cw / fac, ch / fac))
                _bf_detail.setVisible(tgl_bf.isChecked())   # respect BF toggle
            except Exception as _exc:
                print(f"[LOD] detail load skipped: {_exc}", flush=True)
                _bf_detail.clear()

        _lod_timer.timeout.connect(_lod_update)
        plot.getViewBox().sigRangeChanged.connect(lambda *a: _lod_timer.start())

        def _redraw_corners():
            # A dot at EVERY placed landmark pixel (complete or not).
            allpx = [lm["pixel"] for lm in _state["landmarks"] if lm.get("pixel")]
            if allpx:
                _corners_item.setData([p[0] for p in allpx],
                                      [p[1] for p in allpx])
            else:
                _corners_item.setData([], [])
            # Outline = convex hull of the COMPLETE landmarks — the export
            # boundary: targets outside it are dropped (no extrapolation past the
            # outer fiducials).
            if _polygon_item is not None:
                try:
                    hull = _lmk.convex_hull_polygon(_corner_pts())
                    if hull is not None and len(hull) >= 3:
                        hx = _np.array([v[0] for v in hull] + [hull[0][0]], float)
                        hy = _np.array([v[1] for v in hull] + [hull[0][1]], float)
                        _polygon_item.setData(hx, hy)
                    else:
                        _polygon_item.setData(_np.array([], float),
                                              _np.array([], float))
                except Exception:
                    pass  # cosmetic — don't break the click handler

        def _do_reset_corners():
            """Reset to the four (empty) corner landmarks — used on a fresh BF
            load. A session restore repopulates landmarks afterwards."""
            _state["landmarks"] = _lmk.default_corner_landmarks()
            _state["active_landmark"] = None
            _rebuild_landmark_table()
            _redraw_corners()
            _update_corner_ui()

        def _on_plot_mouse_clicked(event):
            """Left-click: in region-polygon mode adds a vertex (double-click
            closes); in exclude mode toggles a cell; otherwise places a corner."""
            try:
                if event.button() != Qt.LeftButton:
                    return
                if _state["bf_img"] is None:
                    _log("Load a BF image first.")
                    return
                # Cell-edit mode (takes priority): draw a new/replacement outline
                # (click adds a vertex, double-click closes) or click to select.
                if _state.get("cell_edit_mode"):
                    _vpc = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _cxe, _cye = float(_vpc.x()), float(_vpc.y())
                    if _state.get("cell_draw_active"):
                        if event.double():
                            _commit_cell_draw(_cxe, _cye)
                        else:
                            _region_inprog["verts"].append([_cxe, _cye])
                            _redraw_region_inprog()
                    else:
                        _select_cell_at(_cxe, _cye)
                    return
                # Nucleus-edit mode (also priority): draw a new/replacement nucleus
                # (click adds a vertex, double-click closes) or click to select one.
                if _state.get("nucleus_edit_mode"):
                    _vpn = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _nxe, _nye = float(_vpn.x()), float(_vpn.y())
                    if _state.get("nuc_draw_active"):
                        if event.double():
                            _commit_nuc_draw(_nxe, _nye)
                        else:
                            _region_inprog["verts"].append([_nxe, _nye])
                            _redraw_region_inprog()
                    else:
                        _select_nucleus_at(_nxe, _nye)
                    return
                # Region-exclude polygon: click adds a vertex, double-click closes
                # it and excludes the cells inside/touching it (grey).
                if _state.get("region_poly_mode"):
                    _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    if event.double():
                        _commit_region_polygon(float(_vp.x()), float(_vp.y()))
                    else:
                        _region_inprog["verts"].append(
                            [float(_vp.x()), float(_vp.y())])
                        _redraw_region_inprog()
                    return
                # Include-region polygon: click adds a vertex, double-click closes
                # it; only cells inside include polygons are kept (green).
                if _state.get("include_poly_mode"):
                    _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    if event.double():
                        _commit_include_polygon(float(_vp.x()), float(_vp.y()))
                    else:
                        _region_inprog["verts"].append(
                            [float(_vp.x()), float(_vp.y())])
                        _redraw_region_inprog()
                    return
                if event.double():
                    return
                # Exclude mode: a click toggles a cell's exclusion (artifact
                # removal) instead of placing a grid corner.
                if _state.get("exclude_mode"):
                    _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _toggle_cell_exclusion(float(_vp.x()), float(_vp.y()))
                    return
                # Place-blank mode: click empty spots to drop background points.
                if _state.get("blank_pick_mode"):
                    _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _place_or_remove_blank(float(_vp.x()), float(_vp.y()))
                    return
                # Focal-band export: click a band region to highlight + export it.
                if _state.get("band_click_mode"):
                    _vp = plot.plotItem.vb.mapSceneToView(event.scenePos())
                    _handle_band_click(float(_vp.x()), float(_vp.y()))
                    return
                slot = _next_landmark_to_place()
                if slot is None:
                    _log("All landmark pixels placed — 'Add landmark' to add "
                         "more, or a row's pixel button to re-place one.")
                    return
                # Scene pos → image data coords (in pixels of the BF)
                view_pos = plot.plotItem.vb.mapSceneToView(event.scenePos())
                x_pix = float(view_pos.x())
                y_pix = float(view_pos.y())
                H, W = _state["bf_img"].shape
                if not (0 <= x_pix < W and 0 <= y_pix < H):
                    _log("Click outside image bounds; ignored.")
                    return
                _state["landmarks"][slot]["pixel"] = [x_pix, y_pix]
                _state["active_landmark"] = None
                if slot < len(_lm_row_widgets):
                    _pw = _lm_row_widgets[slot]["place"]
                    _pw.setText("✓")
                    _pw.setToolTip(f"pixel ({x_pix:.0f}, {y_pix:.0f}) — "
                                   f"click to re-place")
                _redraw_corners()
                _update_corner_ui()
                _log(f"'{_state['landmarks'][slot]['label']}': pixel "
                     f"({x_pix:.1f}, {y_pix:.1f})")
            except Exception as _exc:
                _log(f"ERROR in click handler: {_exc}", color="red")

        plot.scene().sigMouseClicked.connect(_on_plot_mouse_clicked)

        # ---- Button wiring --------------------------------------------------
        def _on_open_bf():
            path, _ = QFileDialog.getOpenFileName(
                central, "Select BF mosaic", "",
                "Images (*.tif *.tiff *.png *.bmp);;All files (*)"
            )
            if path:
                _load_bf_async(path)

        btn_open_bf.clicked.connect(_on_open_bf)

        def _show_mosaic_cells():
            """Overlay segmented cells on the BF in overview coords: included =
            green dots + yellow outlines; excluded (artifacts the user clicked) =
            purple dots + purple outlines. Subsamples if there are very many
            cells, to keep the view snappy."""
            cells = _state.get("mosaic_cells") or []
            st = _state.get("stitch") or {}
            fac = st.get("overview_factor", 1) or 1
            if not cells:
                _mosaic_cells_item.setData([], [])
                _mosaic_outlines_item.setData([], [])
                _mosaic_excl_dots_item.setData([], [])
                _mosaic_excl_outlines_item.setData([], [])
                _mosaic_region_dots_item.setData([], [])
                _mosaic_region_outlines_item.setData([], [])
                _sample_pts_item.setData([], [])   # clear any stale point preview
                lbl_seg_count.setText("(not segmented yet)")
                lbl_seg_count.setStyleSheet("color: gray;")
                _acb = _state.get("_update_acq_estimate")
                if _acb:
                    _acb()
                return
            step = max(1, len(cells) // 100000)   # cap displayed dots ~100k
            shown = cells[::step]
            inc = [c for c in shown if not c.get("excluded")]
            exc = [c for c in shown if c.get("excluded")           # purple = manual
                   and c.get("excl_reason") == "manual"]
            exr = [c for c in shown if c.get("excluded")           # grey = region / outside-include
                   and c.get("excl_reason") in ("region", "outside_include")]

            def _outline_xy(subset):
                # Concatenate each cell polygon (closed) with a NaN break between
                # cells so they render as separate loops in one curve.
                ox, oy = [], []
                for c in subset:
                    poly = c.get("outline")
                    if not poly:
                        continue
                    for px, py in poly:
                        ox.append(px / fac); oy.append(py / fac)
                    ox.append(poly[0][0] / fac); oy.append(poly[0][1] / fac)  # close
                    ox.append(float("nan")); oy.append(float("nan"))          # break
                return _np.array(ox, dtype=float), _np.array(oy, dtype=float)

            _mosaic_cells_item.setData([c["x"] / fac for c in inc],
                                       [c["y"] / fac for c in inc])
            _mosaic_excl_dots_item.setData([c["x"] / fac for c in exc],
                                           [c["y"] / fac for c in exc])
            _mosaic_region_dots_item.setData([c["x"] / fac for c in exr],
                                             [c["y"] / fac for c in exr])
            _inc_auto = [c for c in inc if c.get("provenance") != "manual"]
            _inc_man = [c for c in inc if c.get("provenance") == "manual"]
            _mosaic_outlines_item.setData(*_outline_xy(_inc_auto))
            _mosaic_manual_outlines_item.setData(*_outline_xy(_inc_man))
            _mosaic_excl_outlines_item.setData(*_outline_xy(exc))
            _mosaic_region_outlines_item.setData(*_outline_xy(exr))
            _n_exc = sum(1 for c in cells if c.get("excluded"))
            lbl_seg_count.setText(
                f"{len(cells)} cells segmented"
                + (f" ({_n_exc} excluded)" if _n_exc else ""))
            lbl_seg_count.setStyleSheet("color: black;")
            # Live cell-count changed (exclude / restore / region / include) →
            # refresh the acquisition time estimate's no-bands fallback count.
            _acb = _state.get("_update_acq_estimate")
            if _acb:
                _acb()

        def _exclusions_log_path():
            """Working path for the exclusions audit trail. Kept in a neutral,
            per-process temp file — NOT the WITec output folder — and bundled into
            the session zip on save (the session, not the export folder, is where
            this audit trail belongs); restored from the zip on session load."""
            import os as _osx, tempfile as _tf
            return _osx.path.join(
                _tf.gettempdir(), f"raman_explorer_exclusions_log_{_osx.getpid()}.csv")

        import exclusion_log as _elog

        def _exclusion_log_user():
            try:
                import getpass as _gp
                return _gp.getuser()
            except Exception:
                return ""

        def _exclusion_log_now():
            import datetime as _dtx
            try:                                    # timezone-aware, so events from
                return _dtx.datetime.now().astimezone().isoformat(timespec="seconds")
            except Exception:
                return _dtx.datetime.now().isoformat(timespec="seconds")

        def _ensure_exclusion_log(path):
            """Make `path` exist with the current header. If it holds an older, narrower
            header (a session saved before these columns existed), migrate it in place
            (schema + migration live in exclusion_log.py) so the file never goes ragged."""
            import os as _osx, csv as _csvx
            if not _osx.path.exists(path):
                with open(path, "w", newline="", encoding="utf-8") as _f:
                    _csvx.writer(_f).writerow(_elog.HEADER)
                return
            try:
                with open(path, "r", newline="", encoding="utf-8") as _f:
                    rows = list(_csvx.reader(_f))
                if not _elog.needs_migration(rows):
                    return                              # already current
                with open(path, "w", newline="", encoding="utf-8") as _f:
                    _csvx.writer(_f).writerows(_elog.migrate_rows(rows))
            except Exception as _e:
                print(f"[exclusions] header migrate skipped: {_e}", flush=True)

        def _append_exclusion_log(cell, action):
            """Append one timestamped exclude/restore event to exclusions_log.csv.
            Records was_measured (whether the cell had acquired Raman at removal time —
            i.e. a POST-acquisition removal), the reason, and the OS user, so a later
            scientist can audit who removed what and when. Append-only; auto-migrates
            an older narrower log."""
            import os as _osx, csv as _csvx
            try:
                path = _exclusions_log_path()
                _osx.makedirs(_osx.path.dirname(path) or ".", exist_ok=True)
                _ensure_exclusion_log(path)
                _meas = bool(cell.get("id") in (_state.get("measured_ids") or set()))
                with open(path, "a", newline="", encoding="utf-8") as _f:
                    _csvx.writer(_f).writerow([
                        _exclusion_log_now(), cell.get("id"),
                        f"{cell['x']:.1f}", f"{cell['y']:.1f}",
                        cell.get("area_px", ""), action,
                        cell.get("excl_reason", "") or "",
                        "true" if _meas else "false", _exclusion_log_user()])
            except Exception as _e:
                _log(f"[exclusions] could not write log: {_e}", color="red")

        def _append_region_log(action, verts):
            """Append a timestamped gate-polygon event (include/exclude region added or
            cleared) to the same append-only exclusions_log.csv audit trail, so every
            gate is scientifically trackable. Shares the exclusion log's columns."""
            import os as _osx, csv as _csvx
            try:
                path = _exclusions_log_path()
                _osx.makedirs(_osx.path.dirname(path) or ".", exist_ok=True)
                _ensure_exclusion_log(path)
                note = action
                if verts:
                    xs = [p[0] for p in verts]; ys = [p[1] for p in verts]
                    note = (f"{action} ({len(verts)} pts, bbox "
                            f"{min(xs):.0f},{min(ys):.0f}-{max(xs):.0f},{max(ys):.0f})")
                with open(path, "a", newline="", encoding="utf-8") as _f:
                    _csvx.writer(_f).writerow([
                        _exclusion_log_now(), "", "", "", "", note, "", "",
                        _exclusion_log_user()])
            except Exception as _e:
                _log(f"[audit] could not write region log: {_e}", color="red")

        def _recompute_spatial_gates():
            """Re-derive each cell's exclusion from the saved gate sources so they
            COMPOSE correctly and are auditable. Precedence: a manual click-exclude
            is preserved; otherwise a cell is excluded if it is inside any EXCLUDE
            polygon, or (when any INCLUDE polygon exists) it is outside all of them.
            Idempotent — clearing one gate never wrongly re-includes a cell that is
            still gated out by another. Called after every gate change / re-segment."""
            cells = _state.get("mosaic_cells") or []
            if not cells:
                return
            import fl_channels as _flcg
            region_polys = _state.get("region_polys") or []
            include_polys = _state.get("include_polys") or []
            region_ids = set()
            for p in region_polys:
                region_ids |= _flcg.cells_in_polygon(cells, p)
            include_ids = None
            if include_polys:
                include_ids = set()
                for p in include_polys:
                    include_ids |= _flcg.cells_in_polygon(cells, p)
            for c in cells:
                if c.get("excl_reason") in ("manual", "no_nucleus"):
                    continue          # manual + no-nucleus excludes win + persist
                cid = c.get("id")
                if cid in region_ids:
                    c["excluded"] = True; c["excl_reason"] = "region"
                elif include_ids is not None and cid not in include_ids:
                    c["excluded"] = True; c["excl_reason"] = "outside_include"
                else:
                    c["excluded"] = False; c.pop("excl_reason", None)

        def _toggle_cell_exclusion(x, y):
            """Toggle the excluded flag of the cell at (x, y) in full-res px.
            Prefers the cell whose outline polygon contains the click; falls back
            to the nearest centroid within ~40 px."""
            cells = _state.get("mosaic_cells") or []
            if not cells:
                return
            from matplotlib.path import Path as _MplPath
            hit = None
            nearest = None
            nearest_d2 = None
            for c in cells:
                dx = c["x"] - x; dy = c["y"] - y
                d2 = dx * dx + dy * dy
                if nearest_d2 is None or d2 < nearest_d2:
                    nearest_d2 = d2; nearest = c
                poly = c.get("outline")
                if poly and len(poly) >= 3:
                    _xs = [p[0] for p in poly]; _ys = [p[1] for p in poly]
                    if (min(_xs) <= x <= max(_xs) and min(_ys) <= y <= max(_ys)
                            and _MplPath(poly).contains_point((x, y))):
                        hit = c
                        break
            target = hit if hit is not None else (
                nearest if (nearest_d2 is not None and nearest_d2 <= 40 * 40)
                else None)
            if target is None:
                _log("Exclude: no cell at that spot.")
                return
            if target.get("excl_reason") == "manual":
                target["excluded"] = False
                target.pop("excl_reason", None)
                action = "restored"
            else:
                target["excluded"] = True
                target["excl_reason"] = "manual"
                action = "excluded"
            # A restore may leave the cell still gated out by a region/include
            # polygon — recompute so composition stays correct.
            _recompute_spatial_gates()
            # Keep the audit trail truthful: if a "restore" left the cell still gated
            # out (region/include polygon), don't claim it was fully restored.
            if action == "restored" and target.get("excluded"):
                action = "restored_but_gated"
            _append_exclusion_log(target, action)
            _show_mosaic_cells()
            # Repaint the canvas so the exclusion is visible immediately: the status
            # fill flips to purple (or the cell vanishes if the Excluded toggle is off)
            # and the cell's acquired Raman dots disappear. Mirrors the cell-edit resync.
            # Null BOTH point caches: acquired_points_disp (unlabeled) AND
            # nucleus_point_disp (the Ask nuc-vs-cyt labeled overlay, which otherwise
            # shadows the filtered fallback and keeps the excluded cell's dots painted).
            _state["acquired_points_disp"] = None
            _state["nucleus_point_disp"] = None
            _refresh_nucleus_points()                  # redraw dots (now filtered)
            _rerender_coverage()                       # rebuild status fills
            _refresh_cov_counts()                      # keep the tally consistent
            _apply_layer_display()                     # honor the Excluded-cells toggle
            # Rebuild the analysis dataset so EVERY viewer/statistic drops (or re-admits,
            # on restore) this cell's spectra — but only when acquired data exists.
            if _state.get("band_results") is not None:
                try:
                    _build_from_band_results()
                except Exception as _bre:
                    print(f"[exclude] analysis rebuild skipped: {_bre}", flush=True)
            _n = sum(1 for c in cells if c.get("excluded"))
            _log(f"Cell {target.get('id')} {action} — {_n} excluded "
                 f"(purple; dropped from the point list and all analysis).")

        def _redraw_region_inprog():
            st = _state.get("stitch") or {}
            fac = st.get("overview_factor", 1) or 1
            v = _region_inprog["verts"]
            _region_draw_dots.setData([p[0] / fac for p in v],
                                      [p[1] / fac for p in v])
            _region_draw_line.setData([p[0] / fac for p in v],
                                      [p[1] / fac for p in v])

        def _redraw_region_polys():
            st = _state.get("stitch") or {}
            fac = st.get("overview_factor", 1) or 1
            ox, oy = [], []
            for poly in (_state.get("region_polys") or []):
                if len(poly) < 3:
                    continue
                for px, py in poly:
                    ox.append(px / fac); oy.append(py / fac)
                ox.append(poly[0][0] / fac); oy.append(poly[0][1] / fac)  # close
                ox.append(float("nan")); oy.append(float("nan"))          # break
            _region_polys_item.setData(_np.array(ox, dtype=float),
                                       _np.array(oy, dtype=float))

        def _commit_region_polygon(dx=None, dy=None):
            verts = list(_region_inprog["verts"])
            # pyqtgraph fires a single-click (which appended a vertex) immediately
            # before the double-click; drop that auto-added vertex at the close
            # point so a double-click only CLOSES — it doesn't place an extra point.
            if dx is not None and verts:
                _lx, _ly = verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    verts = verts[:-1]
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            if len(verts) < 3:
                _log("Region polygon needs at least 3 points "
                     "(then double-click to close).")
                return
            _state.setdefault("region_polys", []).append(verts)
            _recompute_spatial_gates()
            _redraw_region_polys()
            _show_mosaic_cells()
            _append_region_log("exclude_region_added", verts)
            _n = sum(1 for c in (_state.get("mosaic_cells") or [])
                     if c.get("excluded"))
            _log(f"Exclude region added ({len(verts)} pts). "
                 f"{len(_state['region_polys'])} exclude polygon(s); "
                 f"{_n} cell(s) excluded total.")

        def _clear_region_polys():
            _state["region_polys"] = []
            _recompute_spatial_gates()
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _redraw_region_polys()
            _show_mosaic_cells()
            _append_region_log("exclude_region_cleared", None)
            _log("Cleared exclude-region polygons (manual + include gates kept).")

        btn_clear_regions.clicked.connect(_clear_region_polys)

        # ---- Include ("keep only these areas") polygons -----------------------
        def _redraw_include_polys():
            st = _state.get("stitch") or {}
            fac = st.get("overview_factor", 1) or 1
            ox, oy = [], []
            for poly in (_state.get("include_polys") or []):
                if len(poly) < 3:
                    continue
                for px, py in poly:
                    ox.append(px / fac); oy.append(py / fac)
                ox.append(poly[0][0] / fac); oy.append(poly[0][1] / fac)   # close
                ox.append(float("nan")); oy.append(float("nan"))           # break
            _include_polys_item.setData(_np.array(ox, dtype=float),
                                        _np.array(oy, dtype=float))

        def _commit_include_polygon(dx=None, dy=None):
            verts = list(_region_inprog["verts"])       # shared in-progress buffer
            if dx is not None and verts:
                _lx, _ly = verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    verts = verts[:-1]                   # drop the double-click's extra pt
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            if len(verts) < 3:
                _log("Include polygon needs at least 3 points "
                     "(then double-click to close).")
                return
            _state.setdefault("include_polys", []).append(verts)
            _recompute_spatial_gates()
            _redraw_include_polys()
            _show_mosaic_cells()
            _append_region_log("include_region_added", verts)
            _n_in = sum(1 for c in (_state.get("mosaic_cells") or [])
                        if not c.get("excluded"))
            _log(f"Include region added ({len(verts)} pts). "
                 f"{len(_state['include_polys'])} include polygon(s); "
                 f"only {_n_in} in-scope cell(s) will be targeted.")

        def _clear_include_polys():
            _state["include_polys"] = []
            _recompute_spatial_gates()
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _redraw_include_polys()
            _show_mosaic_cells()
            _append_region_log("include_region_cleared", None)
            _log("Cleared include-region polygons; all cells back in scope "
                 "(minus exclusions).")

        btn_clear_includes.clicked.connect(_clear_include_polys)

        def _on_segment_mosaic():
            # Guard: re-segmenting renumbers every cell, so it BREAKS the link between
            # already-acquired Raman and cells (spectra are keyed to this run's label
            # ids). If Raman has been collected, require an explicit confirmation —
            # this is not a recoverable operation for the measured data.
            _has_raman = (_state.get("band_results") is not None
                          or bool(_state.get("measured_ids")))
            if _has_raman:
                from qtpy.QtWidgets import QMessageBox as _QMB
                _n_meas = len(_state.get("measured_ids") or ())
                _resp = _QMB.warning(
                    central, "Re-segment after Raman was collected?",
                    "Raman data has already been collected for the current "
                    "segmentation"
                    + (f" ({_n_meas} measured cell(s))" if _n_meas else "")
                    + ".\n\nRe-segmenting renumbers every cell, which BREAKS the link "
                    "between the acquired spectra and the cells: the measured Raman can "
                    "no longer be matched to the new cells, and all manual exclusions "
                    "are discarded. This cannot be undone.\n\nRe-segment anyway?",
                    _QMB.StandardButton.Yes | _QMB.StandardButton.No,
                    _QMB.StandardButton.No)
                if _resp != _QMB.StandardButton.Yes:
                    _log("Re-segmentation cancelled — acquired Raman data preserved.")
                    return
            _prev_exc = sum(1 for c in (_state.get("mosaic_cells") or [])
                            if c.get("excluded"))
            if _prev_exc:
                _log(f"Re-segmenting discards {_prev_exc} current exclusion(s) — "
                     f"cells are renumbered. (The exclusions_log.csv history is "
                     f"preserved.)", color="red")
            from qtpy.QtWidgets import (QProgressDialog as _QPD2,
                                        QApplication as _QApp3)
            from qtpy.QtCore import Qt as _Qt3
            import time as _t
            # Source of the image to segment: either a restored stitched mosaic
            # (composite blocks from its tiles via the plan) or — the normal case
            # now — a single loaded Bright Field image (read blocks straight from
            # the in-memory array). The block engine below is identical either way.
            st = _state.get("stitch")
            _bf = _state.get("bf_img")
            if (not st or not st.get("plan")) and _bf is None:
                _log("Segment: load a Bright Field image first.", color="red")
                return
            try:
                import segment_mosaic as _seg
            except Exception as exc:
                _log(f"ERROR: segmentation needs segment_mosaic + scipy + cellpose: "
                     f"{exc}", color="red")
                return
            if st and st.get("plan"):
                # Restored stitched-mosaic session: composite blocks from tiles.
                plan = st["plan"]
                bfk = st.get("bf_channel") or plan["ref"]
                W, H = plan["W"], plan["H"]
                read_block = _seg.make_tile_reader(plan, bfk)
            else:
                # Single pre-stitched BF image: read blocks from the loaded array.
                H, W = int(_bf.shape[0]), int(_bf.shape[1])
                read_block = _seg.make_array_reader(_bf)
            diam = float(seg_mosaic_diam.value())
            # The Cellpose model load, GPU/VRAM probe, block-size auto-tune and
            # segmentation ALL run inside the worker below, so the UI never
            # blocks — even the model load (a few seconds) is off the GUI thread.
            # gpu / free-VRAM aren't known until the worker reports them via the
            # sentinel yield. Block size is chosen dynamically and verified by a
            # measured probe that backs off on GPU out-of-memory.
            margin = max(128, int(round(diam))) if diam else 128
            _log("Segmenting cells — loading Cellpose model…")
            dlg = _QPD2("Loading Cellpose model…",
                        "Cancel", 0, 0, central)
            dlg.setMinimumDuration(0); dlg.setValue(0)
            t0 = _t.time()

            def _fmt_dur(s):
                """Human-readable duration: s -> '45s' / '3m 05s' / '2h 11m'."""
                s = max(0, int(round(s)))
                if s < 90:
                    return f"{s}s"
                m, sec = divmod(s, 60)
                if m < 90:
                    return f"{m}m {sec:02d}s"
                h, m = divmod(m, 60)
                return f"{h}h {m:02d}m"

            def _upd(done, total):
                el = _t.time() - t0
                eta = (el / done * (total - done)) if done else 0.0
                dlg.setMaximum(total)
                dlg.setLabelText(f"Block {done}/{total}   elapsed {_fmt_dur(el)}"
                                 f"   eta {_fmt_dur(eta)}")
                dlg.setValue(done)

            def _finish_ok(cells):
                _state["mosaic_cells"] = cells
                _invalidate_sample_pts_cache()   # ids re-numbered → old points stale
                # New cell IDs → manual excludes are gone, but the spatial gates
                # (include/exclude polygons) still apply; re-derive them.
                _recompute_spatial_gates()
                _show_mosaic_cells()
                _refresh_readouts_indicator()   # new cells → readouts now stale
                _log(f"✓ Segmented {len(cells)} cells in {_fmt_dur(_t.time()-t0)}."
                     f" Now pick the 4 corners + enter stage coords, then Run "
                     f"pipeline to export targets.")

            # Run on a background thread (napari thread_worker) so the window
            # stays responsive and can be brought to the front while a long
            # segmentation runs. Progress/result are delivered to the main
            # thread via Qt signals. Falls back to a synchronous run if
            # thread_worker is unavailable.
            try:
                from napari.qt.threading import thread_worker as _tw
            except Exception:
                _tw = None

            if _tw is not None:
                dlg.setWindowModality(_Qt3.WindowModality.NonModal)
                _segstate = {"cancelled": False, "done": False}

                @_tw
                def _job():
                    run_seg, gpu = _seg.make_cellpose_runner(diam)   # off-thread
                    free_vram = _seg.gpu_free_bytes()
                    start = _seg.choose_block_size(W, H, gpu, free_vram)
                    block = _seg.autotune_block(read_block, run_seg, W, H, gpu,
                                                start, margin=margin)
                    # sentinel: chosen block size + gpu flag + free VRAM
                    yield (-1, block, int(bool(gpu)), float(free_vram or 0))
                    gen = _seg.segment_mosaic_iter(read_block, W, H, run_seg,
                                                   block=block, margin=margin,
                                                   outlines=True)
                    cells = yield from gen
                    return cells

                worker = _job()

                def _on_return(cells):
                    _segstate["done"] = True
                    _finish_ok(cells)

                def _on_error(exc):
                    _segstate["done"] = True
                    import traceback; traceback.print_exc()
                    _log(f"ERROR during segmentation: {exc}", color="red")

                def _on_finished():
                    dlg.close()
                    if _segstate["cancelled"] and not _segstate["done"]:
                        _log("Segmentation cancelled.", color="red")

                def _on_cancel():
                    _segstate["cancelled"] = True
                    worker.quit()

                def _on_yield(dt):
                    if int(dt[0]) < 0:            # sentinel: block, gpu, vram
                        _blk = int(dt[1])
                        _gpu = bool(dt[2]) if len(dt) > 2 else False
                        _vr = float(dt[3]) if len(dt) > 3 else 0.0
                        vram = (f", free VRAM {_vr/1e9:.1f} GB" if _vr else "")
                        _log(f"  auto block size = {_blk}px (GPU={_gpu}{vram})")
                        dlg.setLabelText(f"Segmenting cells (block {_blk}px)…")
                        return
                    _upd(int(dt[0]), int(dt[1]))

                worker.yielded.connect(_on_yield)
                worker.returned.connect(_on_return)
                worker.errored.connect(_on_error)
                worker.finished.connect(_on_finished)
                dlg.canceled.connect(_on_cancel)
                dlg.show()
                worker.start()
                return

            # ---- synchronous fallback (no thread_worker available) ----
            dlg.setWindowModality(_Qt3.WindowModality.WindowModal)
            _QApp3.processEvents()
            try:
                run_seg, gpu = _seg.make_cellpose_runner(diam)
            except Exception as exc:
                dlg.close(); import traceback; traceback.print_exc()
                _log(f"ERROR loading Cellpose: {exc}", color="red")
                return
            _free_vram = _seg.gpu_free_bytes()
            _blk = _seg.autotune_block(
                read_block, run_seg, W, H, gpu,
                _seg.choose_block_size(W, H, gpu, _free_vram), margin=margin)
            _log(f"  auto block size = {_blk}px (GPU={gpu})")

            class _Cancel(Exception):
                pass

            def _p(done, total):
                _upd(done, total)
                _QApp3.processEvents()
                if dlg.wasCanceled():
                    raise _Cancel()

            try:
                cells = _seg.segment_mosaic(read_block, W, H, run_seg,
                                            block=_blk, margin=margin, progress=_p,
                                            outlines=True)
            except _Cancel:
                dlg.close(); _log("Segmentation cancelled.", color="red")
                return
            except Exception as exc:
                dlg.close(); import traceback; traceback.print_exc()
                _log(f"ERROR during segmentation: {exc}", color="red")
                return
            dlg.close()
            _finish_ok(cells)

        btn_segment_mosaic.clicked.connect(_on_segment_mosaic)

        def _on_browse_csv():
            path, _ = QFileDialog.getSaveFileName(
                central, "Save point list CSV", "",
                "CSV files (*.csv);;All files (*)"
            )
            if path:
                out_csv_edit.setText(path)

        browse_btn.clicked.connect(_on_browse_csv)

        # ---- Run pipeline ---------------------------------------------------
        def _on_run():
            from landmark_fit import fit_pixel_to_stage
            from cut_out_roi import detect_cut_out_roi
            from targeting import build_target_list
            from pointlist_export import write_point_list_csv
            from registration import fit_similarity as _fit_sim, apply_similarity as _apply_sim

            # Validation
            errors = []
            if _state["bf_img"] is None:
                errors.append("No BF image loaded.")
            if _corner_count() < 3:
                errors.append(f"Need ≥3 complete landmarks (pixel + stage); "
                              f"have {_corner_count()}.")
            pxsz_spin.interpretText()
            blank_spin.interpretText()
            # None when fewer than 3 landmarks have both a pixel and stage coord.
            stage_pairs = _read_stage_pairs()
            if stage_pairs is None:
                errors.append("Each targeted landmark needs both a placed pixel "
                              "and a stage X/Y (≥3 total).")
            if pxsz_spin.value() <= 0:
                errors.append("Pixel size must be > 0.")
            # If the user didn't type a CSV path, use the placeholder text as
            # the default. The placeholder is a relative path (output/point_list.csv);
            # writing to that path makes it land relative to cwd.
            out_path = out_csv_edit.text().strip()
            if not out_path:
                out_path = out_csv_edit.placeholderText().strip()
                if out_path:
                    _log(f"Using default output path: {out_path}", color="gray")
            if not out_path:
                errors.append("Output CSV path is empty.")

            if errors:
                for e in errors:
                    _log(f"ERROR: {e}", color="red")
                return

            bf = _state["bf_img"]
            pixel_pts = _np.array(_corner_pts(), dtype=float)  # (4, 2) (x, y)
            stage_pts = _np.array(stage_pairs, dtype=float)                  # (4, 2) (x, y)
            pixel_size_um = pxsz_spin.value()
            n_blanks = blank_spin.value()
            tcfg = cfg.get("targeting", {})

            _log("--- Starting pipeline ---")

            # 1. Landmark fit (auto-tries Y-flip / X-flip to handle the common
            # case of camera-Y-down vs stage-Y-up axis convention mismatch)
            try:
                _log(f"[landmark_fit] fitting with {len(pixel_pts)} landmarks...")
                cal = fit_pixel_to_stage(
                    pixel_pts, stage_pts,
                    min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                    source_size=bf.shape,
                    auto_flip=True,
                )
                # Calibrated µm per pixel (|scale| of the similarity fit) —
                # published for Explore's Cell Area (µm²) axis.
                _state["um_per_px"] = abs(cal.transform.a)
                # The landmark fit IS the spatial calibration, so derive the
                # pixel size from it rather than the manual field. This is what
                # sizes the cell-area debris cutoff (and the cut-out ROI buffer);
                # using the fit's scale keeps everything self-consistent and
                # removes the stale hand-entered value as a source of error.
                pixel_size_um = abs(cal.transform.a)
                _log(f"  calibrated pixel size = {pixel_size_um:.4f} µm/px "
                     f"(from landmark fit) — used for cell-area filtering")
                if cal.flip_axis is not None:
                    _log(
                        f"  axis flip chosen: '{cal.flip_axis}' — pixel-{cal.flip_axis.upper()} "
                        f"and stage-{cal.flip_axis.upper()} point in opposite directions",
                        color="gray",
                    )
                _log(f"  RMS residual = {cal.rms_residual_um:.3f} µm")
                # Per-landmark residuals — helps identify WHICH landmark has a
                # typo when the fit is bad.
                _comp_lms = _lmk.complete_landmarks(_state["landmarks"])
                for lm, r in zip(_comp_lms, cal.residuals_um):
                    _log(f"  {lm.get('label')} residual: {r:.2f} µm")
                # Edge-width sanity only makes sense for the 4 rectangular grid
                # corners; skip it for a general landmark set.
                if [lm.get("label") for lm in _comp_lms] == _lmk.CORNER_LABELS:
                    _log(
                        f"  edge widths (µm): "
                        f"top={stage_pts[1,0]-stage_pts[0,0]:.1f}, "
                        f"bottom={stage_pts[3,0]-stage_pts[2,0]:.1f}; "
                        f"left={stage_pts[2,1]-stage_pts[0,1]:.1f}, "
                        f"right={stage_pts[3,1]-stage_pts[1,1]:.1f}",
                        color="gray",
                    )
                    _log("  (top vs bottom should be ~equal; left vs right too)",
                         color="gray")
                max_rms = float(tcfg.get("landmark_max_rms_residual_um", 5.0))
                if cal.rms_residual_um > max_rms:
                    _log(
                        f"ABORT: RMS {cal.rms_residual_um:.3f} µm exceeds threshold "
                        f"{max_rms} µm — recheck the corner with the largest "
                        f"per-corner residual above. Common cause: typo in stage "
                        f"X or Y (e.g., misread a digit on the WITec display).",
                        color="red",
                    )
                    return
            except Exception as exc:
                _log(f"ERROR in landmark_fit: {exc}", color="red")
                return

            # ---- Full-mosaic path: if a full-mosaic segmentation already exists,
            # build targets directly from those cell centroids using the
            # calibration just computed, and skip the single-image ROI/Cellpose
            # path. (Centroids are full-res px → overview px ÷ factor → stage µm.)
            if _state.get("mosaic_cells"):
                try:
                    from targeting import TargetPoint as _TP
                    from registration import apply_similarity as _apsim
                    import fl_channels as _flc
                    import os as _osg, re as _reg
                    _all_cells = _state["mosaic_cells"]
                    # Manual artifact exclusions never become targets.
                    _cells = [c for c in _all_cells if not c.get("excluded")]
                    _n_manual = len(_all_cells) - len(_cells)
                    # Intensity gates: drop gate-excluded cells; collect per-target-
                    # group cell-id lists (only if some group is marked 'target').
                    _gates = (_state.get("fl") or {}).get("gates") or {}
                    _g_excl, _g_targets = _flc.resolve_gates(_cells, _gates)
                    # Honor each group's per-group top-N 'limit' cap, consistent with
                    # _export_gated_targets — both export paths now emit the SAME capped cell set
                    # for the same gate (labels stay cid-prefixed here; translated to the channel
                    # name only in the export loop below, after the cap's internal cid re-parse).
                    _g_targets = _flc.cap_gate_targets(_cells, _gates, _g_targets)
                    if _g_excl:
                        _cells = [c for c in _cells if c.get("id") not in _g_excl]
                    if not _cells:
                        _log("All cells excluded — no targets to export.",
                             color="red")
                        return
                    _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1

                    from targeting import _interleave_cells_and_blanks as _intl_r
                    _blanks_run = _build_blank_targets(cal.transform)

                    def _export_group(cells_subset, path, prefix):
                        if not cells_subset:
                            return 0
                        pix = _np.array([[c["x"] / _fac, c["y"] / _fac]
                                         for c in cells_subset], dtype=float)
                        stg = _apsim(cal.transform, pix)
                        tgts = [
                            _TP(name=f"{prefix}cell{int(c.get('id', i + 1))}",
                                x_um=float(stg[i, 0]), y_um=float(stg[i, 1]),
                                kind="cell", source_label=int(c.get("id", i + 1)))
                            for i, c in enumerate(cells_subset)]
                        write_point_list_csv(_intl_r(tgts, _blanks_run), path)
                        return len(tgts)

                    if _g_targets:
                        # one WITec point list per target group (separate files).
                        _base, _ext = _osg.path.splitext(out_path)
                        _by_id = {c.get("id"): c for c in _cells}
                        _total = 0
                        for _label, _ids in _g_targets.items():
                            _subset = [_by_id[i] for i in _ids if i in _by_id]
                            # '{cid}:{group}' -> '{name}:{group}' for the on-disk filename/label.
                            _disp = _fl_label_to_name(_label)
                            _safe = _reg.sub(r"[^A-Za-z0-9]+", "_", _disp).strip("_")
                            _gpath = f"{_base}_{_safe}{_ext}"
                            _n = _export_group(_subset, _gpath, prefix=f"{_safe}_")
                            _total += _n
                            _log(f"[pointlist_export] {_disp}: {_n} cells → {_gpath}")
                        _state["point_list_path"] = out_path
                        _log(f"[pointlist_export] wrote {_total} targeted cell(s) "
                             f"across {len(_g_targets)} group(s); dropped "
                             f"{_n_manual} manual + {len(_g_excl)} gate-excluded.")
                    else:
                        _n = _export_group(_cells, out_path, prefix="")
                        _state["point_list_path"] = out_path
                        _log(f"[pointlist_export] wrote {_n} cell targets "
                             f"(dropped {_n_manual} manual + {len(_g_excl)} "
                             f"gate-excluded) → {out_path}")
                except Exception as exc:
                    import traceback; traceback.print_exc()
                    _log(f"ERROR exporting mosaic targets: {exc}", color="red")
                return

            # 2. ROI selection
            # Two ROI sources are supported:
            #   * polygon (default): the quadrilateral defined by the 4 clicked
            #     corners — appropriate when cells live INSIDE the grid (intact
            #     sticker, drop-deposited cells)
            #   * cut_out_roi: auto-detect a clean-glass window — appropriate
            #     for the scalpel-cut-window slide prep where cells live in a
            #     small cleared region of the sticker
            # Selected via config: targeting.roi_source = "polygon" | "auto_cutout"
            roi_source = str(tcfg.get("roi_source", "polygon")).lower()
            try:
                if roi_source == "auto_cutout":
                    _log("[ROI] auto-detecting cut-out window (low-variance region)...")
                    roi = detect_cut_out_roi(
                        bf,
                        pixel_size_um=pixel_size_um,
                        downsample_factor=int(tcfg.get("roi_downsample_factor", 8)),
                        window_size_px=int(tcfg.get("roi_window_size_px", 32)),
                        buffer_um=float(tcfg.get("roi_buffer_um", 100.0)),
                        min_component_frac=float(tcfg.get("roi_min_component_frac", 0.05)),
                    )
                else:
                    # Default: the CONVEX HULL of the landmark pixels. This is
                    # the calibration trust region — targets outside it would need
                    # the fit extrapolated past the outer fiducials, so they are
                    # dropped. (Concave good-tissue filtering is handled separately
                    # by the include/exclude-region gates.)
                    from skimage.draw import polygon as _skimage_polygon
                    hull = _lmk.convex_hull_polygon(pixel_pts)
                    if hull is None:
                        _log("ERROR: landmarks are collinear/degenerate — can't "
                             "form a ROI hull. Add a spread-out landmark.",
                             color="red")
                        return
                    _log(f"[ROI] convex hull of {len(pixel_pts)} landmarks "
                         f"({len(hull)} hull vertices).")
                    ys = [float(v[1]) for v in hull]
                    xs = [float(v[0]) for v in hull]
                    roi = _np.zeros(bf.shape, dtype=bool)
                    rr, cc = _skimage_polygon(ys, xs, shape=bf.shape)
                    roi[rr, cc] = True
                _log(f"  ROI covers {roi.mean()*100:.1f}% of image")
                if roi.mean() < 0.01:
                    _log(
                        "WARNING: ROI is very small (< 1% of image). "
                        "Cells outside ROI will be discarded.",
                        color="orange",
                    )
            except Exception as exc:
                _log(f"ERROR computing ROI: {exc}", color="red")
                return

            # 3. Cellpose segmentation
            try:
                _log("[cellpose] running segmentation (this may take a minute)...")
                labels = _run_cellpose_setup(bf)
                _state["labels"] = labels   # kept for session save + future QC
                _log(f"  found {labels.max()} candidate cells (pre-ROI-filter)")
                # Measure average cell diameter (px) → drives the dynamic
                # dot-size cap so dots never exceed a fraction of a real cell.
                _counts = _np.bincount(labels.ravel())
                _counts = _counts[1:]              # drop background (label 0)
                _counts = _counts[_counts > 0]
                if _counts.size:
                    _avg_area = float(_counts.mean())
                    _state["avg_cell_diam_px"] = 2.0 * (_avg_area / _np.pi) ** 0.5
                    _update_dot_sizes()
            except Exception as exc:
                _log(f"ERROR in cellpose: {exc}", color="red")
                return

            # 4. Build target list
            try:
                _log("[targeting] building target list...")
                targets = build_target_list(
                    labels, cal.transform, roi,
                    blank_count=n_blanks,
                    blank_min_distance_um=float(tcfg.get("blank_min_distance_um", 30.0)),
                    min_cell_area_um2=float(tcfg.get("min_cell_area_um2", 40.0)),
                    pixel_size_um=pixel_size_um,
                    rng_seed=int(tcfg.get("rng_seed", 42)),
                    centroid_erosion_px=int(tcfg.get("centroid_erosion_px", 2)),
                )
                n_cells_out = sum(1 for t in targets if t.kind == "cell")
                n_blanks_out = sum(1 for t in targets if t.kind == "blank")
                _log(f"  {n_cells_out} cell targets + {n_blanks_out} blanks (after ROI filter)")
            except Exception as exc:
                _log(f"ERROR in targeting: {exc}", color="red")
                return

            # 5. Write CSV
            try:
                write_point_list_csv(targets, out_path)
                _state["point_list_path"] = out_path   # for session save
                _log(f"[pointlist_export] wrote {len(targets)} points to {out_path}")
            except Exception as exc:
                _log(f"ERROR writing CSV: {exc}", color="red")
                return

            # 6. Overlay results on the plot
            # Build inverse mapping: stage µm → BF pixel (x, y).
            # We compute this algebraically from the forward Similarity rather
            # than refitting — the refit would face the same axis-flip issue
            # the forward fit handled, but in the opposite direction.
            try:
                _fwd = cal.transform  # pixel → stage µm

                def _um_to_xy(x_um, y_um):
                    # Forward (with flip): stage = a * flip(pixel) + b  (complex)
                    # So:               flip(pixel) = (stage - b) / a
                    # Then unflip to get pixel coords back.
                    z_stage = complex(x_um, y_um)
                    z_pix_f = (z_stage - _fwd.b) / _fwd.a
                    px_f = _np.array([[z_pix_f.real, z_pix_f.imag]])
                    if _fwd.flip_axis is None:
                        px = px_f
                    else:
                        # Mirror the flipped axis around (size-1) midpoint.
                        # source_size is (H, W); flip 'y' touches col 1 (y),
                        # flip 'x' touches col 0 (x).
                        H, W = _fwd.source_size
                        px = px_f.copy()
                        if _fwd.flip_axis == "y":
                            px[:, 1] = (H - 1) - px[:, 1]
                        elif _fwd.flip_axis == "x":
                            px[:, 0] = (W - 1) - px[:, 0]
                    return (float(px[0, 0]), float(px[0, 1]))  # (x, y) for pyqtgraph

                cell_xs, cell_ys = [], []
                blank_xs, blank_ys = [], []
                for t in targets:
                    xp, yp = _um_to_xy(t.x_um, t.y_um)
                    if t.kind == "cell":
                        cell_xs.append(xp); cell_ys.append(yp)
                    else:
                        blank_xs.append(xp); blank_ys.append(yp)

                _cells_item.setData(cell_xs, cell_ys)
                _blanks_item.setData(blank_xs, blank_ys)
                _update_dot_sizes()
                # Diagnostic: dump pixel ranges of dots vs polygon AABB, plus
                # per-dot inside/outside count vs the actual polygon (not just
                # bounding box — uses matplotlib Path).
                if cell_xs:
                    _cp = _corner_pts()
                    poly_x_min = min(p[0] for p in _cp)
                    poly_x_max = max(p[0] for p in _cp)
                    poly_y_min = min(p[1] for p in _cp)
                    poly_y_max = max(p[1] for p in _cp)
                    cells_x_min, cells_x_max = min(cell_xs), max(cell_xs)
                    cells_y_min, cells_y_max = min(cell_ys), max(cell_ys)
                    _log(
                        f"  polygon AABB (px): x {poly_x_min:.1f}..{poly_x_max:.1f}, "
                        f"y {poly_y_min:.1f}..{poly_y_max:.1f}",
                        color="gray",
                    )
                    _log(
                        f"  cell-dots AABB (px): x {cells_x_min:.1f}..{cells_x_max:.1f}, "
                        f"y {cells_y_min:.1f}..{cells_y_max:.1f}",
                        color="gray",
                    )
                    # Per-dot inside-polygon count (uses the real quad, not AABB)
                    from matplotlib.path import Path as _MplPath
                    poly_perim_xy = _np.array([
                        _cp[0], _cp[1], _cp[2], _cp[3],
                    ], dtype=float)
                    _path = _MplPath(poly_perim_xy)
                    cell_pts_xy = _np.column_stack([cell_xs, cell_ys])
                    inside = _path.contains_points(cell_pts_xy)
                    n_in = int(inside.sum())
                    n_out = int((~inside).sum())
                    if n_out > 0:
                        _log(
                            f"  ⚠ {n_out} of {n_in + n_out} cell-dots are OUTSIDE the "
                            f"polygon (geometric bug — should be 0 per ROI filter).",
                            color="red",
                        )
                        # Log a sample
                        out_idx = _np.where(~inside)[0][:3]
                        for i in out_idx:
                            _log(
                                f"    sample outside: pixel ({cell_xs[i]:.1f}, {cell_ys[i]:.1f})",
                                color="red",
                            )
                    else:
                        _log(
                            f"  ✓ all {n_in} cell-dots inside polygon (per matplotlib.Path).",
                            color="gray",
                        )
            except Exception as exc:
                _log(f"WARNING: could not overlay result points: {exc}", color="orange")

            _log(
                f"✓ Wrote {n_cells_out} cells + {n_blanks_out} blanks to {out_path}",
                color="green",
            )

        btn_run.clicked.connect(_on_run)

        def _overlay_pointlist_from_path(path):
            """Project a saved point_list.csv (stage µm) onto the BF using the
            current BF + 4 corners + stage coords for the µm→pixel calibration
            (cells = yellow, blanks = orange). Returns True on success; logs and
            returns False otherwise. Shared by the 'Load existing CSV' button and
            session load. Does NOT run cellpose."""
            from landmark_fit import fit_pixel_to_stage
            import csv as _csv
            import os as _os

            if _state["bf_img"] is None:
                _log("ERROR: load a Bright Field image first.", color="red")
                return False
            if _corner_count() < 3:
                _log(f"ERROR: need ≥3 complete landmarks first (have "
                     f"{_corner_count()}).", color="red")
                return False
            stage_pairs = _read_stage_pairs()
            if stage_pairs is None:
                _log("ERROR: fill in the stage coordinates for every placed "
                     "landmark first (or tick 'Fill test defaults').",
                     color="red")
                return False

            bf = _state["bf_img"]
            pixel_pts = _np.array(_corner_pts(), dtype=float)
            stage_pts = _np.array(stage_pairs, dtype=float)
            tcfg = cfg.get("targeting", {})
            try:
                cal = fit_pixel_to_stage(
                    pixel_pts, stage_pts,
                    min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                    source_size=bf.shape, auto_flip=True,
                )
            except Exception as exc:
                _log(f"ERROR fitting calibration: {exc}", color="red")
                return False
            _state["um_per_px"] = abs(cal.transform.a)   # for Explore Cell Area

            # Inverse map (stage µm → BF pixel), same algebra as the Run path.
            _fwd = cal.transform
            def _um_to_xy(x_um, y_um):
                z_stage = complex(x_um, y_um)
                z_pix_f = (z_stage - _fwd.b) / _fwd.a
                px_f = _np.array([[z_pix_f.real, z_pix_f.imag]])
                if _fwd.flip_axis is None:
                    px = px_f
                else:
                    H, W = _fwd.source_size
                    px = px_f.copy()
                    if _fwd.flip_axis == "y":
                        px[:, 1] = (H - 1) - px[:, 1]
                    elif _fwd.flip_axis == "x":
                        px[:, 0] = (W - 1) - px[:, 0]
                return (float(px[0, 0]), float(px[0, 1]))

            cell_xs, cell_ys, blank_xs, blank_ys = [], [], [], []
            try:
                with open(path) as f:
                    for row in _csv.reader(f):
                        if not row or len(row) < 3:
                            continue
                        name = row[0]
                        try:
                            sx, sy = float(row[1]), float(row[2])
                        except ValueError:
                            continue   # skip header / non-numeric rows
                        xp, yp = _um_to_xy(sx, sy)
                        if str(name).startswith("blank"):
                            blank_xs.append(xp); blank_ys.append(yp)
                        else:
                            cell_xs.append(xp); cell_ys.append(yp)
            except Exception as exc:
                _log(f"ERROR reading CSV: {exc}", color="red")
                return False

            _cells_item.setData(cell_xs, cell_ys)
            _blanks_item.setData(blank_xs, blank_ys)
            _update_dot_sizes()
            _state["point_list_path"] = path
            _log(f"Loaded point list: {_os.path.basename(path)} "
                 f"({len(cell_xs)} cells, {len(blank_xs)} blanks) — overlaid "
                 f"via current calibration.")
            return True

        # NOTE: _overlay_pointlist_from_path is retained because session-load
        # uses it to draw the bundled point list. The standalone "Load existing
        # point list CSV" button was removed — loading a session now covers it.

        # ---- Session save / load -------------------------------------------
        # A session is a single .zip bundle: manifest.json (corners, stage
        # coords, params, calibration metadata) + the BF image + the cellpose
        # label mask (labels.npz) + point_list.csv. Folder-of-native-artifacts
        # style (mirrors data/interim/<map_id>/), zipped for easy sharing.
        _SESSION_SCHEMA_VERSION = 3   # v3 adds the FL image + display settings

        def _sessions_dir():
            """Dedicated folder where session bundles are saved / opened from.
            Created on demand. Lives under the project's data/targeting tree."""
            import os as _os
            d = _os.path.join(str(root), "data", "targeting", "sessions")
            _os.makedirs(d, exist_ok=True)
            return d

        def _write_session_zip(data):
            """Heavy, Qt-free half of a session save. Assembles the artifact list and
            writes the zip via session_incremental: unchanged big artifacts are
            copied forward from the prior zip (skipping re-serialization), big
            already-compressed binaries are STORED (no wasteful re-DEFLATE), and the
            .tmp is verified before the atomic replace so a bad save can never
            overwrite the previous session. Safe on a worker thread (no Qt, no _log)."""
            import json as _json, os as _os, io as _io, hashlib as _hashlib
            import session_incremental as _si
            manifest = data["manifest"]
            with open(data["bf_path"], "rb") as _f:
                bf_bytes = _f.read()
            _bf_h = _hashlib.sha256(bf_bytes).hexdigest()
            manifest["bright_field"]["sha256"] = _bf_h
            fl_bytes = None; _fl_h = None
            if data.get("fl_path"):
                with open(data["fl_path"], "rb") as _ff:
                    fl_bytes = _ff.read()
                _fl_h = _hashlib.sha256(fl_bytes).hexdigest()
                if manifest.get("fluorescence"):
                    manifest["fluorescence"]["sha256"] = _fl_h

            entries = []

            def _add(name, produce, source_hash="", stored=False, copyforward=False):
                entries.append({"name": name, "produce": produce,
                                "source_hash": source_hash, "stored": stored,
                                "copyforward": copyforward})

            def _file_bytes(path):
                with open(path, "rb") as _f2:
                    return _f2.read()

            # Big already-compressed binaries → STORED (skip wasteful re-DEFLATE).
            _add(data["bf_stored"], (lambda _b=bf_bytes: _b), _bf_h, stored=True)
            if fl_bytes is not None and data.get("fl_stored"):
                _add(data["fl_stored"], (lambda _b=fl_bytes: _b), _fl_h, stored=True)
            # labels: the big copy-forward win — hash the array cheaply, run the
            # expensive np.savez_compressed only when the labels actually changed.
            if data.get("labels") is not None:
                _lab = _np.ascontiguousarray(data["labels"])
                _lab_h = _hashlib.sha256(
                    _lab.tobytes() + repr(_lab.shape).encode()
                    + repr(_lab.dtype).encode()).hexdigest()

                def _produce_labels(_l=_lab):
                    _lb = _io.BytesIO(); _np.savez_compressed(_lb, labels=_l)
                    return _lb.getvalue()
                _add("labels.npz", _produce_labels, _lab_h, stored=True,
                     copyforward=True)
            # nucleus mask (bool): same copy-forward win as labels — hash cheap,
            # savez_compressed only when it actually changed.
            if data.get("nucleus_mask") is not None:
                _nm = _np.ascontiguousarray(data["nucleus_mask"])
                _nm_h = _hashlib.sha256(
                    _nm.tobytes() + repr(_nm.shape).encode()
                    + repr(_nm.dtype).encode()).hexdigest()

                def _produce_nucleus(_m=_nm):
                    _mb = _io.BytesIO()
                    _np.savez_compressed(_mb, nucleus_mask=_m)
                    return _mb.getvalue()
                _add("nucleus_mask.npz", _produce_nucleus, _nm_h, stored=True,
                     copyforward=True)
            # Hand-drawn nucleus mask (bool, sub-project C part 2): same scheme.
            if data.get("nucleus_manual_mask") is not None:
                _mm = _np.ascontiguousarray(data["nucleus_manual_mask"])
                _mm_h = _hashlib.sha256(
                    _mm.tobytes() + repr(_mm.shape).encode()
                    + repr(_mm.dtype).encode()).hexdigest()

                def _produce_nuc_manual(_m=_mm):
                    _mb = _io.BytesIO()
                    _np.savez_compressed(_mb, nucleus_manual_mask=_m)
                    return _mb.getvalue()
                _add("nucleus_manual_mask.npz", _produce_nuc_manual, _mm_h,
                     stored=True, copyforward=True)
            # Text/CSV → always fresh (cheap; DEFLATE compresses text well).
            if data.get("point_list_path"):
                _add("point_list.csv",
                     (lambda _p=data["point_list_path"]: _file_bytes(_p)))
            if data.get("scan_path"):
                _add("scan.csv", (lambda _p=data["scan_path"]: _file_bytes(_p)))
            if data.get("exclusions_log_path"):
                _add("exclusions_log.csv",
                     (lambda _p=data["exclusions_log_path"]: _file_bytes(_p)))
            # Stitched-montage provenance (legacy tile path): raw tiles + manifest.
            st = data.get("stitch_plan")
            if st and st.get("plan"):
                _plan = st["plan"]; _tile_manifest = []; _seen = set()
                for _ch, _d in _plan["tiles"].items():
                    for _idx, _tp in _d.items():
                        _nm = _os.path.basename(_tp)
                        if _nm in _seen or not _os.path.exists(_tp):
                            continue
                        _seen.add(_nm)
                        with open(_tp, "rb") as _tf2:
                            _tb = _tf2.read()
                        _th = _hashlib.sha256(_tb).hexdigest()
                        _add("tiles/" + _nm, (lambda _b=_tb: _b), _th,
                             stored=True, copyforward=True)
                        _tile_manifest.append({
                            "name": _nm, "channel": _ch, "idx": int(_idx),
                            "sha256": _th, "bytes": len(_tb)})
                _stitch_bytes = _json.dumps({
                    "source_folder": st.get("out_dir"),
                    "channels": _plan["channels"], "um_per_px": _plan["um_per_px"],
                    "overview_factor": st.get("overview_factor"),
                    "bf_channel": st.get("bf_channel"),
                    "tw": _plan["tw"], "th": _plan["th"],
                    "W": _plan["W"], "H": _plan["H"],
                    "positions": {str(_i): [int(_p[0]), int(_p[1])]
                                  for _i, _p in _plan["pos"].items()},
                    "n_tiles": len(_tile_manifest), "tiles": _tile_manifest,
                }, indent=2).encode("utf-8")
                _add("stitch.json", (lambda _b=_stitch_bytes: _b))
            if data.get("mosaic_cells_csv"):
                _mcb = data["mosaic_cells_csv"]
                if isinstance(_mcb, str):
                    _mcb = _mcb.encode("utf-8")
                _add("mosaic_cells.csv", (lambda _b=_mcb: _b))
            for _jname, _jkey in (("fl_gates.json", "gates"),
                                  ("region_polys.json", "region_polys"),
                                  ("include_polys.json", "include_polys"),
                                  ("blank_px.json", "blank_px"),
                                  ("blank_ids.json", "blank_ids"),
                                  ("blank_seq.json", "blank_seq"),
                                  ("layer_display.json", "layer_display"),
                                  ("nucleus_cell_status.json", "nucleus_cell_status"),
                                  ("scale_bar.json", "scale_bar")):
                if data.get(_jkey):
                    _jb = _json.dumps(data[_jkey], indent=2).encode("utf-8")
                    _add(_jname, (lambda _b=_jb: _b))
            # Results caches are best-effort (recomputable): pre-read here so a glitch
            # SKIPS them rather than failing the whole session save.
            if data.get("results_emb_path"):
                try:
                    _reb = _file_bytes(data["results_emb_path"])
                    _add("results_embeddings.npz", (lambda _b=_reb: _b),
                         _hashlib.sha256(_reb).hexdigest(), stored=True)
                except Exception as _re:
                    print(f"[session] results embedding cache skipped: {_re}",
                          flush=True)
            if data.get("results_snapshot"):
                try:
                    _snap = data["results_snapshot"]
                    _num = {k: _np.asarray(v) for k, v in _snap.items()
                            if k in ("ids", "band_a", "band_b", "area",
                                     "pca", "pca_var", "cluster_kmeans3")}
                    _rbuf = _io.BytesIO(); _np.savez_compressed(_rbuf, **_num)
                    _rbytes = _rbuf.getvalue()
                    _add("results.npz", (lambda _b=_rbytes: _b), stored=True)
                    if data.get("results_csv"):
                        _rc = data["results_csv"]
                        if isinstance(_rc, str):
                            _rc = _rc.encode("utf-8")
                        _add("results.csv", (lambda _b=_rc: _b))
                except Exception as _re:
                    print(f"[session] results snapshot skipped: {_re}", flush=True)

            # Banded Raman analysis source: bundle the merged per-cell + per-point
            # npz INTO the session so it is SELF-CONTAINED (this is the acquired
            # data, not a recomputable cache — it must live in the bundle). Hash the
            # arrays cheaply and serialize only in produce() so an unchanged result
            # copies forward from the prior zip instead of re-serializing. Mirrors
            # labels.npz. The external band_results_npz path stays in the manifest
            # as a secondary fallback for old sessions.
            _br = data.get("band_results")
            if _br is not None:
                try:
                    # COMPLETE content hash: cover every array write_merged_npz
                    # serializes — the per-cell means, axis, ids, AND the gate-group
                    # labels + per-point sub-spectra. Omitting groups/point_spectra
                    # would let a re-merge that changed only those (same per-cell mean)
                    # copy the STALE bundle forward. Mirrors labels.npz hashing its
                    # full array bytes.
                    _brhash = _hashlib.sha256()
                    for _a in (_br.spectra, _br.wavenumbers, _br.cell_ids):
                        _brhash.update(_np.ascontiguousarray(_a).tobytes())
                    _brhash.update(repr(sorted(
                        (int(_k), str(_v))
                        for _k, _v in (_br.groups or {}).items())).encode())
                    for (_knd, _cid), _subs in sorted(
                            (_br.point_spectra or {}).items()):
                        for _s in sorted(_subs):
                            _brhash.update(f"{_knd}:{_cid}:{_s}:".encode())
                            _brhash.update(
                                _np.ascontiguousarray(_subs[_s]).tobytes())
                    _br_h = _brhash.hexdigest()

                    def _produce_band_results(_r=_br):
                        import pointlist_results as _plr_w
                        _bb = _io.BytesIO(); _plr_w.write_merged_npz(_r, _bb)
                        return _bb.getvalue()
                    _add("band_results.npz", _produce_band_results, _br_h,
                         stored=True, copyforward=True)
                except Exception as _bre:
                    print(f"[session] band-results bundle skipped: {_bre}", flush=True)

            _si.write_zip_incremental(data["zip_path"], manifest, entries,
                                      prior_path=data["zip_path"])

        def _save_session():
            import json as _json, os as _os, io as _io, datetime as _dt

            if _state["bf_img"] is None or not _state.get("bf_path"):
                _log("ERROR: load a Bright Field image before saving a session.",
                     color="red")
                return
            bf_path = _state["bf_path"]
            if not _os.path.exists(bf_path):
                _log(f"ERROR: BF source file no longer exists: {bf_path}",
                     color="red")
                return
            if _state.get("_saving"):
                _log("A session save is already in progress — please wait.",
                     color="orange")
                return

            # Default the save dialog into the dedicated sessions folder, with a
            # suggested filename based on the BF image.
            _stem = _os.path.splitext(
                _state.get("bf_orig_name") or _os.path.basename(bf_path))[0]
            _default = _os.path.join(_sessions_dir(), f"{_stem or 'session'}.zip")
            path, _ = QFileDialog.getSaveFileName(
                central, "Save session", _default,
                "Session bundle (*.zip)"
            )
            if not path:
                return
            if not path.lower().endswith(".zip"):
                path += ".zip"

            # ---- Gather everything on the MAIN thread (widgets + state) -------
            # The big original-file reads + zip compression run on a worker, so
            # the SHA-256s (which require reading the ~1 GB originals) are filled
            # in there; we leave them None here.
            # (landmark stage coords are saved in the manifest 'landmarks' below)
            bf_ext = _os.path.splitext(bf_path)[1].lower() or ".png"
            bf_stored = "bright_field" + bf_ext

            _fl_path = (_state.get("fl") or {}).get("path")
            import app_state as _app_state
            # The persisted FL concern (rot / channel_names / orig_name / gates) round-trips
            # through the typed FLState — one place for the rot % 4 + gate-shape normalization.
            # Built unconditionally so the gates key below is typed even when no FL image path
            # exists (gates persist independently of the image).
            _fl_typed = _app_state.FLState(
                rot=int((_state.get("fl") or {}).get("rot", 0)),
                channel_names=[ch["name_w"].text().strip()
                               for ch in (_state.get("fl") or {}).get("channels", [])],
                orig_name=(_os.path.basename(_fl_path) if _fl_path else None),
                gates=(_state.get("fl") or {}).get("gates"),
            ).to_dict()
            fl_stored = None; fl_manifest = None
            if _fl_path and _os.path.exists(_fl_path):
                _fl_ext = _os.path.splitext(_fl_path)[1].lower() or ".tif"
                fl_stored = "fluorescence" + _fl_ext
                _fl_stack = _state["fl"].get("stack")
                fl_manifest = {
                    "filename": _os.path.basename(_fl_path),
                    "stored_as": fl_stored,
                    "sha256": None,                 # filled by the worker
                    "rot": _fl_typed["rot"],
                    "channel_names": _fl_typed["channel_names"],
                    "shape": (list(_fl_stack.shape)
                              if _fl_stack is not None else None),
                }
            else:
                _fl_path = None

            import sample_pts_cache as _spc_s
            _sample_pts_blob = _spc_s.serialize(          # current-N layer + sig
                _state.get("sample_pts_cache") or {},
                int(pts_per_cell_spin.value()), _state.get("mosaic_cells"))
            import app_state as _app_state
            # The display orientation + bg-subtract flags round-trip through the typed
            # DisplayState (one place for the view_rot % 360 + bool normalization).
            _disp_state = _app_state.DisplayState.from_dict(_state)
            display_manifest = {
                "bf_visible": bool(tgl_bf.isChecked()),
                "fl_visible": bool(tgl_fl.isChecked()),
                "fl_color": fl_color_combo.currentText(),
                "fl_opacity": int(sld_fl_opacity.value()),
                "bc": {"bf": list(_bc_vals["bf"]), "fl": list(_bc_vals["fl"])},
                "flatfield": bool(chk_flatfield.isChecked()),
                "flatfield_method": ff_method_combo.currentData() or "local",
                "view_flip_h": _disp_state.view_flip_h,
                "view_flip_v": _disp_state.view_flip_v,
                "view_rot": _disp_state.view_rot,
                # Blank-based background subtraction toggle — the mean blank itself is
                # recomputed from the restored band results, so only the flag is saved.
                "subtract_background": _disp_state.subtract_background,
                # Focal Z-banding: save the tolerance, whether bands were computed,
                # and the show-bands toggle so a reopened session brings the bands
                # back (recomputed on load — deterministic) without a manual click.
                "focal_band_tolerance_um": float(band_tol_spin.value()),
                "focal_bands_computed": _state.get("band_plan") is not None,
                "show_bands": bool(chk_show_bands.isChecked()),
                # Banded analysis source: reference the merged npz so a reopened
                # session rehydrates the Explore/Results Raman analysis (the npz
                # lives in the output dir, not the bundle; None if it moved away).
                "band_results_npz": (
                    _state.get("band_results_npz")
                    if (_state.get("band_results_npz")
                        and _os.path.exists(_state["band_results_npz"])) else None),
                # Saved Group-Stats result (per-wavenumber delta + p + significance
                # + params + provenance stamp) so a statistical result is traceable
                # and reproducible from the session. JSON-friendly (lists/scalars).
                "group_stats_result": _state.get("group_stats_result"),
                # Saved Ask-tab Compare results (list of provenance-stamped, JSON-
                # friendly per-wavenumber records) so plain-language comparisons are
                # traceable and reproducible from the session.
                "ask_results": list(_state.get("ask_results") or []),
                # Sample-point preview cache (current-N layer only, signature-tagged)
                # so a reopened session shows the preview without recomputing it.
                "sample_pts_cache": _sample_pts_blob,
                # band lifecycle + acquisition timeline (for tracking assembly time)
                "bands_exported": sorted(
                    int(i) for i in (_state.get("bands_exported") or set())),
                "bands_collected": sorted(
                    int(i) for i in (_state.get("bands_collected") or set())),
                # per-band points/cell (operator may vary it band-to-band)
                "band_npts": {str(k): int(v) for k, v in
                              (_state.get("band_npts") or {}).items()},
                "band_timestamps": {
                    str(k): v for k, v in
                    (_state.get("band_timestamps") or {}).items()},
                # Audit trail: each time a band recompute renumbered the bands and
                # cleared the export/collection/points-per-cell tracking, one record
                # of exactly what was lost (timestamped) is appended here so a
                # mid-acquisition reset is always reconstructable.
                "band_audit": list(_state.get("band_audit") or []),
                "measured_ids": sorted(
                    int(i) for i in (_state.get("measured_ids") or set())),
            }

            manifest = {
                "schema_version": _SESSION_SCHEMA_VERSION,
                "app": "raman_cell_explorer.targeting_setup",
                "created": _dt.datetime.now().isoformat(timespec="seconds"),
                "bright_field": {
                    "filename": _state.get("bf_orig_name") or _os.path.basename(bf_path),
                    "stored_as": bf_stored,
                    "sha256": None,                 # filled by the worker
                    "shape": list(_state["bf_img"].shape),
                },
                "landmarks": [
                    {"label": lm.get("label"),
                     "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                     "stage": (list(lm["stage"]) if lm.get("stage") else None),
                     "z": lm.get("z")}     # focus Z round-trips (restore coerces it)
                    for lm in _state["landmarks"]],
                "pixel_size_um": float(pxsz_spin.value()),
                "blanks": int(blank_spin.value()),
                "points_per_cell": int(pts_per_cell_spin.value()),
                # Acquisition provenance + time-estimate inputs (Target Setup
                # "Acquisition & time estimate" section).
                "laser_power_mw": float(laser_power_spin.value()),
                "acq_objective": acq_obj_combo.currentText(),
                "acq_integration_s": float(integration_spin.value()),
                "acq_accumulations": int(accum_spin.value()),
                "focal_tile_um": int(focal_tile_spin.value()),
                "output_csv": out_csv_edit.text().strip()
                              or out_csv_edit.placeholderText().strip(),
                "avg_cell_diam_px": _state.get("avg_cell_diam_px"),
                "roi_source": str(cfg.get("targeting", {}).get("roi_source", "polygon")),
                "scan": (
                    {"filename": _os.path.basename(_state["scan_path"]),
                     "stored_as": "scan.csv"}
                    if (_state.get("scan_path") and _os.path.exists(_state["scan_path"]))
                    else None
                ),
                "fluorescence": fl_manifest,
                "display": display_manifest,
            }

            # Per-cell table → CSV string (fast, pure data; done on main thread).
            mosaic_cells_csv = None
            _mc = _state.get("mosaic_cells")
            if _mc:
                import csv as _csv_mc, json as _json_mc
                _mcb = _io.StringIO()
                _wm = _csv_mc.writer(_mcb)
                _wm.writerow(["id", "x_px", "y_px", "area_px", "outline",
                              "excluded", "excl_reason", "fl", "provenance"])
                for _c in _mc:
                    _ol = _c.get("outline")
                    _ol_s = _json_mc.dumps(
                        [[round(float(px), 2), round(float(py), 2)]
                         for px, py in _ol]) if _ol else ""
                    _fl_s = _json_mc.dumps(_c.get("fl")) if _c.get("fl") else ""
                    _wm.writerow([_c.get("id"), f"{_c['x']:.1f}",
                                  f"{_c['y']:.1f}", _c.get("area_px", ""),
                                  _ol_s,
                                  "true" if _c.get("excluded") else "false",
                                  _c.get("excl_reason", ""),
                                  _fl_s,
                                  _c.get("provenance", "auto")])
                mosaic_cells_csv = _mcb.getvalue()

            # Results snapshot (small arrays; computed on the main thread).
            results_snapshot = None; results_csv = None
            try:
                results_snapshot = _compute_results_snapshot()
                if results_snapshot:
                    results_csv = _results_snapshot_csv(results_snapshot)
            except Exception as _re:
                print(f"[session] results snapshot skipped: {_re}", flush=True)
                results_snapshot = None
            try:
                _rc = _results_embcache_path()
                results_emb_path = str(_rc) if _rc.exists() else None
            except Exception:
                results_emb_path = None

            _plp = _state.get("point_list_path")
            _sp = _state.get("scan_path")
            _bpx = _state.get("blank_px")
            data = {
                "zip_path": path,
                "manifest": manifest,
                "bf_path": bf_path, "bf_stored": bf_stored,
                "fl_path": _fl_path, "fl_stored": fl_stored,
                "labels": _state.get("labels"),
                "nucleus_mask": _state.get("nucleus_mask"),
                "nucleus_manual_mask": _state.get("nucleus_manual_mask"),
                "point_list_path": (_plp if (_plp and _os.path.exists(_plp)) else None),
                "scan_path": (_sp if (_sp and _os.path.exists(_sp)) else None),
                "exclusions_log_path": (_exclusions_log_path()
                    if _os.path.exists(_exclusions_log_path()) else None),
                "stitch_plan": (_state.get("stitch")
                                if (_state.get("stitch")
                                    and _state["stitch"].get("plan")) else None),
                "mosaic_cells_csv": mosaic_cells_csv,
                "gates": _fl_typed["gates"] or None,
                "region_polys": _state.get("region_polys") or None,
                "include_polys": _state.get("include_polys") or None,
                "blank_px": ([[float(x), float(y)] for x, y in _bpx] if _bpx else None),
                # Stable blank ids + monotonic counter, so blank_NNN names stay fixed per
                # physical blank across a save/restore (see blank_ids.py).
                "blank_ids": (list(_state.get("blank_ids")) if _state.get("blank_ids")
                              else None),
                "blank_seq": (int(_state.get("blank_seq", 0)) or None),
                "layer_display": _state.get("layer_display") or None,
                "nucleus_cell_status": ({str(k): v for k, v in
                                        _state["nucleus_cell_status"].items()}
                                        if _state.get("nucleus_cell_status")
                                        else None),
                "scale_bar": _state.get("scale_bar") or None,
                "results_emb_path": results_emb_path,
                "results_snapshot": results_snapshot,
                "results_csv": results_csv,
                # Acquired banded Raman data (per-cell means + per-point spectra),
                # passed as the in-memory MergedResult so _write_session_zip can
                # bundle it INTO the zip (self-contained) — even if the external
                # merged_per_cell_spectra.npz was moved/deleted. Was previously only
                # referenced by external path, which silently lost the data.
                "band_results": _state.get("band_results"),
            }

            # ---- Write the zip on a worker thread behind the busy dialog ------
            _state["_saving"] = True
            _show_loading(f"Saving {_os.path.basename(path)} …")
            sig = _BfLoadSignals()           # generic Signal(object) carrier
            _state["_save_sig"] = sig        # keep a ref so it isn't GC'd mid-save

            def _on_done(res):
                _state["_saving"] = False
                _hide_loading()
                if isinstance(res, Exception):
                    _log(f"ERROR saving session: {res}", color="red")
                    return
                _scan_note = " (incl. Raman scan)" if data["scan_path"] else ""
                _log(f"✓ Saved session{_scan_note} → {_os.path.basename(path)}")

            try:
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.done.connect(_on_done)

            def _work():
                try:
                    _write_session_zip(data)
                    r = None
                except Exception as e:
                    r = e
                sig.done.emit(r)

            import threading
            threading.Thread(target=_work, daemon=True, name="session-save").start()

        def _read_session(path):
            """Qt-free half of a session open: read the zip, DECODE the BF/FL
            images (via the same _read_*_arrays used by interactive loads), and
            parse every sub-dataset into a plain bundle. Heavy I/O + decode;
            safe on a worker thread (no Qt, no _state mutation)."""
            import json as _json, os as _os, io as _io
            import zipfile as _zip, tempfile as _tf
            bundle = {"path": path}
            with _zip.ZipFile(path, "r") as z:
                names = set(z.namelist())
                bundle["names"] = names
                manifest = _json.loads(z.read("manifest.json"))
                bundle["manifest"] = manifest

                # BF (required) + FL (optional): extract both from the zip, then
                # DECODE them in PARALLEL on worker threads. numpy/tifffile release
                # the GIL during decode, so the two overlap; the small sub-datasets
                # below also parse while the decodes run. bf_hw is taken from the
                # manifest so the FL decode needn't wait on the BF decode.
                import threading as _threading
                bf_stored = manifest["bright_field"]["stored_as"]
                _suffix = _os.path.splitext(bf_stored)[1] or ".png"
                _tmp = _tf.NamedTemporaryFile(delete=False, suffix=_suffix)
                _tmp.write(z.read(bf_stored)); _tmp.close()

                _flm = manifest.get("fluorescence")
                _fl_tmp = None; _fl_rot = 0
                if _flm and _flm.get("stored_as") in names:
                    _fls = _flm["stored_as"]
                    _sfx = _os.path.splitext(_fls)[1] or ".tif"
                    _tmpf = _tf.NamedTemporaryFile(delete=False, suffix=_sfx)
                    _tmpf.write(z.read(_fls)); _tmpf.close()
                    _fl_tmp = _tmpf.name
                    _fl_rot = int(_flm.get("rot", 0))

                _bf_shape = manifest["bright_field"].get("shape")
                _bf_hw_hint = ((int(_bf_shape[0]), int(_bf_shape[1]))
                               if _bf_shape and len(_bf_shape) >= 2 else None)

                _dec = {}
                def _decode_bf():
                    try:
                        _dec["bf"] = _read_bf_arrays(_tmp.name)
                    except Exception as _e:
                        _dec["bf_err"] = _e
                _t_bf = _threading.Thread(target=_decode_bf, name="sess-bf-decode")
                _t_bf.start()

                _t_fl = None
                if _fl_tmp is not None and _bf_hw_hint is not None:
                    def _decode_fl():
                        try:
                            _dec["fl"] = _read_fl_arrays(_fl_tmp, _bf_hw_hint, _fl_rot)
                        except Exception as _e:
                            _dec["fl_err"] = _e
                    _t_fl = _threading.Thread(target=_decode_fl, name="sess-fl-decode")
                    _t_fl.start()

                # Labels (optional).
                bundle["labels"] = None
                if "labels.npz" in names:
                    try:
                        with _io.BytesIO(z.read("labels.npz")) as _buf:
                            bundle["labels"] = _np.load(_buf)["labels"]
                    except Exception as _e:
                        print(f"[session] labels read skipped: {_e}", flush=True)

                # Nucleus mask (optional).
                bundle["nucleus_mask"] = None
                if "nucleus_mask.npz" in names:
                    try:
                        with _io.BytesIO(z.read("nucleus_mask.npz")) as _nbuf:
                            bundle["nucleus_mask"] = _np.load(_nbuf)["nucleus_mask"]
                    except Exception as _ne:
                        print(f"[session] nucleus_mask read skipped: {_ne}",
                              flush=True)
                bundle["nucleus_manual_mask"] = None
                if "nucleus_manual_mask.npz" in names:
                    try:
                        with _io.BytesIO(z.read("nucleus_manual_mask.npz")) as _mbuf:
                            bundle["nucleus_manual_mask"] = _np.load(
                                _mbuf)["nucleus_manual_mask"]
                    except Exception as _me:
                        print(f"[session] nucleus_manual_mask read skipped: {_me}",
                              flush=True)

                # Point list + scan: extract to temp files (read on disk later).
                bundle["point_list_path"] = None
                if "point_list.csv" in names:
                    _tmpc = _tf.NamedTemporaryFile(delete=False, suffix=".csv")
                    _tmpc.write(z.read("point_list.csv")); _tmpc.close()
                    bundle["point_list_path"] = _tmpc.name
                bundle["scan_path"] = None
                if "scan.csv" in names:
                    _tmps = _tf.NamedTemporaryFile(delete=False, suffix=".csv")
                    _tmps.write(z.read("scan.csv")); _tmps.close()
                    bundle["scan_path"] = _tmps.name
                # Exclusions audit trail → restore to the working path so it
                # continues (and stays complete) for this session.
                if "exclusions_log.csv" in names:
                    try:
                        with open(_exclusions_log_path(), "wb") as _elf:
                            _elf.write(z.read("exclusions_log.csv"))
                    except Exception:
                        pass

                # Results embedding cache → write straight to disk (no apply).
                if "results_embeddings.npz" in names:
                    try:
                        _rcp = _results_embcache_path()
                        _rcp.parent.mkdir(parents=True, exist_ok=True)
                        with open(_rcp, "wb") as _rf:
                            _rf.write(z.read("results_embeddings.npz"))
                    except Exception as _re:
                        print(f"[session] results cache restore skipped: {_re}",
                              flush=True)

                # Banded Raman data → extract the BUNDLED npz to a temp file so the
                # apply half rehydrates from it (self-contained), regardless of
                # whether the original external npz still exists on disk.
                bundle["band_results_npz_path"] = None
                if "band_results.npz" in names:
                    try:
                        _tmpbr = _tf.NamedTemporaryFile(delete=False, suffix=".npz")
                        _tmpbr.write(z.read("band_results.npz")); _tmpbr.close()
                        bundle["band_results_npz_path"] = _tmpbr.name
                    except Exception as _bre:
                        print(f"[session] band-results extract skipped: {_bre}",
                              flush=True)

                # Stitched montage (legacy/optional): extract tiles + build plan.
                bundle["stitch"] = None; bundle["stitch_ntiles"] = 0
                if "stitch.json" in names:
                    try:
                        import stitch_montage as _sm2
                        _sj = _json.loads(z.read("stitch.json"))
                        _tdir = _os.path.join(
                            _os.path.dirname(path),
                            _os.path.splitext(_os.path.basename(path))[0] + "_tiles")
                        _os.makedirs(_tdir, exist_ok=True)
                        _tnames = [n for n in names if n.startswith("tiles/")]
                        for _n in _tnames:
                            _dst = _os.path.join(_tdir, _os.path.basename(_n))
                            if not _os.path.exists(_dst):
                                with open(_dst, "wb") as _of:
                                    _of.write(z.read(_n))
                        _plan2 = _sm2.build_plan(_tdir)
                        if _sj.get("positions"):
                            try:
                                _sm2.apply_positions(_plan2, {
                                    int(_k): tuple(_v)
                                    for _k, _v in _sj["positions"].items()})
                            except Exception as _pe:
                                print(f"[session] refined positions skip: {_pe}",
                                      flush=True)
                        bundle["stitch"] = {
                            "out_dir": _tdir,
                            "overview_factor": (_sj.get("overview_factor")
                                                or _sm2.overview_factor(_plan2)),
                            "um_per_px_full": _sj.get("um_per_px"),
                            "bf_fullres": None, "dapi_fullres": None,
                            "channels": _plan2["channels"],
                            "plan": _plan2,
                            "bf_channel": _sj.get("bf_channel") or _plan2["ref"],
                        }
                        bundle["stitch_ntiles"] = len(_tnames)
                    except Exception as _se:
                        print(f"[session] stitch restore skipped: {_se}", flush=True)

                # Full-mosaic segmentation cells (optional).
                bundle["cells"] = None
                if "mosaic_cells.csv" in names:
                    try:
                        import csv as _csv_mc2
                        import json as _json_mc2
                        _rows = list(_csv_mc2.DictReader(
                            _io.StringIO(z.read("mosaic_cells.csv").decode())))

                        def _row_to_cell(i, r):
                            cell = {
                                "id": int(r["id"]) if r.get("id") else i + 1,
                                "x": float(r["x_px"]), "y": float(r["y_px"]),
                                "area_px": int(float(r["area_px"]))
                                if r.get("area_px") else 0,
                            }
                            _ostr = r.get("outline")
                            if _ostr:
                                try:
                                    cell["outline"] = _json_mc2.loads(_ostr)
                                except Exception:
                                    pass
                            if str(r.get("excluded", "")).strip().lower() in (
                                    "true", "1", "yes"):
                                cell["excluded"] = True
                            _rr = (r.get("excl_reason") or "").strip()
                            if _rr:
                                cell["excl_reason"] = _rr
                            _flstr = r.get("fl")
                            if _flstr:
                                try:
                                    cell["fl"] = _json_mc2.loads(_flstr)
                                except Exception:
                                    pass
                            _prov = (r.get("provenance") or "").strip().lower()
                            cell["provenance"] = (_prov if _prov in
                                                  ("auto", "manual") else "auto")
                            return cell
                        bundle["cells"] = [_row_to_cell(i, r)
                                           for i, r in enumerate(_rows)]
                    except Exception as _ce:
                        print(f"[session] cells parse skipped: {_ce}", flush=True)

                # Gates / region polys / blank spots (small JSON).
                bundle["gates"] = None
                if "fl_gates.json" in names:
                    try:
                        bundle["gates"] = _json.loads(z.read("fl_gates.json").decode())
                    except Exception as _ge:
                        print(f"[session] fl gates parse skipped: {_ge}", flush=True)
                bundle["region_polys"] = None
                if "region_polys.json" in names:
                    try:
                        bundle["region_polys"] = _json.loads(
                            z.read("region_polys.json").decode())
                    except Exception as _rpe:
                        print(f"[session] region polys parse skipped: {_rpe}",
                              flush=True)
                bundle["include_polys"] = None
                if "include_polys.json" in names:
                    try:
                        bundle["include_polys"] = _json.loads(
                            z.read("include_polys.json").decode())
                    except Exception as _ipe:
                        print(f"[session] include polys parse skipped: {_ipe}",
                              flush=True)
                bundle["blank_px"] = None
                if "blank_px.json" in names:
                    try:
                        bundle["blank_px"] = [
                            (float(p[0]), float(p[1])) for p in
                            _json.loads(z.read("blank_px.json").decode())]
                    except Exception as _bpe:
                        print(f"[session] blank_px parse skipped: {_bpe}", flush=True)
                bundle["blank_ids"] = None; bundle["blank_seq"] = None
                if "blank_ids.json" in names:
                    try:
                        bundle["blank_ids"] = [int(v) for v in
                                               _json.loads(z.read("blank_ids.json").decode())]
                    except Exception as _bie:
                        print(f"[session] blank_ids parse skipped: {_bie}", flush=True)
                if "blank_seq.json" in names:
                    try:
                        bundle["blank_seq"] = int(_json.loads(z.read("blank_seq.json").decode()))
                    except Exception as _bse:
                        print(f"[session] blank_seq parse skipped: {_bse}", flush=True)
                bundle["layer_display"] = None
                if "layer_display.json" in names:
                    try:
                        import layer_display as _lds_r
                        bundle["layer_display"] = _lds_r.from_json(
                            z.read("layer_display.json").decode())
                    except Exception as _lde:
                        print(f"[session] layer_display parse skipped: {_lde}",
                              flush=True)
                bundle["nucleus_cell_status"] = None
                if "nucleus_cell_status.json" in names:
                    try:
                        _ncs = _json.loads(
                            z.read("nucleus_cell_status.json").decode())
                        bundle["nucleus_cell_status"] = {int(k): str(v)
                                                         for k, v in _ncs.items()}
                    except Exception as _ncse:
                        print(f"[session] nucleus_cell_status parse skipped: "
                              f"{_ncse}", flush=True)
                bundle["scale_bar"] = None
                if "scale_bar.json" in names:
                    try:
                        import scale_bar as _sb_r
                        bundle["scale_bar"] = _sb_r.from_json(
                            z.read("scale_bar.json").decode())
                    except Exception as _sbe:
                        print(f"[session] scale_bar parse skipped: {_sbe}",
                              flush=True)

                # ---- Join the parallel image decodes + finalize the bundle ----
                _t_bf.join()
                if "bf_err" in _dec:
                    raise _dec["bf_err"]          # BF is required → propagate
                bundle["bf"] = _dec["bf"]

                bundle["fl"] = None
                if _t_fl is not None:
                    _t_fl.join()
                    if "fl" in _dec:
                        bundle["fl"] = _dec["fl"]
                elif _fl_tmp is not None:
                    # No manifest shape to seed bf_hw → decode FL now that BF is done.
                    try:
                        _hw = (int(bundle["bf"]["img"].shape[0]),
                               int(bundle["bf"]["img"].shape[1]))
                        _dec["fl"] = _read_fl_arrays(_fl_tmp, _hw, _fl_rot)
                        bundle["fl"] = _dec["fl"]
                    except Exception as _e:
                        _dec["fl_err"] = _e
                if bundle["fl"] is not None:
                    bundle["fl_rot"] = _fl_rot
                    bundle["fl_channel_names"] = _flm.get("channel_names") or []
                    bundle["fl_orig_name"] = _flm.get("filename")
                elif _fl_tmp is not None and "fl_err" in _dec:
                    print(f"[session] FL image read skipped: {_dec['fl_err']}",
                          flush=True)
            return bundle

        def _apply_session(bundle):
            """Main-thread half of a session open: push the decoded bundle into
            the viewer + widgets + state, mirroring the original restore order.
            MUST run on the GUI thread."""
            import os as _os
            manifest = bundle["manifest"]; names = bundle["names"]
            path = bundle["path"]

            # 1. BF (resets corners + view + invalidates FL, like a fresh load).
            _apply_bf_loaded(bundle["bf"])
            _bf_stored = manifest["bright_field"]["stored_as"]
            _orig = manifest["bright_field"].get("filename", _bf_stored)
            _state["bf_orig_name"] = _orig
            lbl_bf_filename.setText(_orig)
            lbl_bf_filename.setStyleSheet("color: black;")

            # 2. Landmarks (pixel↔stage). Prefer the new field; fall back to the
            #    legacy corner_pixel_pts + stage_coords_um for old sessions.
            #    Guarded: a malformed landmark record must NEVER abort the rest of
            #    the restore (cells, gates, flat-field all come later) — mirrors
            #    the try/except every other step already has.
            try:
                if manifest.get("landmarks"):
                    _state["landmarks"] = _lmk.sanitize_landmarks(
                        manifest["landmarks"])
                else:
                    _state["landmarks"] = _lmk.corners_to_landmarks(
                        manifest.get("corner_pixel_pts"),
                        manifest.get("stage_coords_um"))
                _state["active_landmark"] = None
                _rebuild_landmark_table()
                _redraw_corners()
                _update_corner_ui()
                _refresh_fit_accuracy()
            except Exception as _lme:
                import traceback as _tb_lm
                _tb_lm.print_exc()
                print(f"[session] landmark restore skipped: {_lme}", flush=True)

            # 4. Params
            if manifest.get("pixel_size_um") is not None:
                pxsz_spin.setValue(float(manifest["pixel_size_um"]))
            if manifest.get("blanks") is not None:
                blank_spin.setValue(int(manifest["blanks"]))
            if manifest.get("points_per_cell") is not None:
                pts_per_cell_spin.setValue(int(manifest["points_per_cell"]))
            # Acquisition provenance + time-estimate inputs (setters' valueChanged
            # refresh the estimate; the objective combo does not, so refresh once).
            if manifest.get("laser_power_mw") is not None:
                laser_power_spin.setValue(float(manifest["laser_power_mw"]))
            if manifest.get("acq_objective"):
                acq_obj_combo.setCurrentText(str(manifest["acq_objective"]))
            if manifest.get("acq_integration_s") is not None:
                integration_spin.setValue(float(manifest["acq_integration_s"]))
            if manifest.get("acq_accumulations") is not None:
                accum_spin.setValue(int(manifest["acq_accumulations"]))
            _acb = _state.get("_update_acq_estimate")
            if _acb:
                _acb()
            if manifest.get("focal_tile_um") is not None:
                focal_tile_spin.setValue(int(manifest["focal_tile_um"]))
            if manifest.get("output_csv"):
                out_csv_edit.setText(manifest["output_csv"])
            if manifest.get("avg_cell_diam_px"):
                _state["avg_cell_diam_px"] = float(manifest["avg_cell_diam_px"])

            # 5. Labels
            if bundle.get("labels") is not None:
                _state["labels"] = bundle["labels"]

            # 5b. Nucleus mask (optional) — restore + redraw overlay. Restore the
            # hand-drawn (manual) mask first so the cyan overlay rebuilds with it.
            _state["nucleus_manual_mask"] = bundle.get("nucleus_manual_mask")
            if bundle.get("nucleus_mask") is not None:
                _state["nucleus_mask"] = bundle["nucleus_mask"]
                try:
                    _show_nucleus_overlay(_state["nucleus_mask"])
                    _apply_layer_display()
                except Exception as _nre:
                    print(f"[session] nucleus overlay redraw skipped: {_nre}",
                          flush=True)

            # 6. Point list (path only; no stale overlay — gate workflow draws its own)
            if bundle.get("point_list_path"):
                _state["point_list_path"] = bundle["point_list_path"]
            _cells_item.setData([], [])
            _blanks_item.setData([], [])
            _update_dot_sizes()

            # 7. Raman scan (re-applies the coverage overlay).
            if bundle.get("scan_path"):
                try:
                    _apply_scan_from_path(bundle["scan_path"])
                except Exception as _sce:
                    print(f"[session] scan apply skipped: {_sce}", flush=True)

            # 9. Stitched montage → re-enable level-of-detail.
            if bundle.get("stitch"):
                _state["stitch"] = bundle["stitch"]
                try:
                    _lod_update()
                except Exception:
                    pass
                _log(f"  restored stitched mosaic ({bundle.get('stitch_ntiles', 0)} "
                     f"tiles) → full-detail zoom enabled")

            # 10. Segmentation cells
            if bundle.get("cells") is not None:
                _state["mosaic_cells"] = bundle["cells"]
                # Migrate name-keyed per-cell FL readouts from a pre-Phase-2 session to the stable
                # channel id (cid). New sessions are already cid-keyed -> a no-op (migrate is
                # idempotent). This keeps c["fl"] keys consistent with the id-keyed gates so a
                # later recompute can't leave a stale name-keyed value that resolve_gates reads.
                import fl_channels as _flc_mig
                _fl_names_mig = bundle.get("fl_channel_names") or []
                _all_fl_keys = set()
                for _c in _state["mosaic_cells"]:
                    if _c.get("fl"):
                        _all_fl_keys |= set(_c["fl"].keys())
                if _all_fl_keys:
                    _, _unmapped = _flc_mig.migrate_fl_identity(
                        {k: None for k in _all_fl_keys}, _fl_names_mig, report=True)
                    if _unmapped:
                        _log(f"⚠ {len(_unmapped)} FL readout channel(s) could not be mapped to "
                             f"a channel id and were dropped: {_unmapped}", color="orange")
                    for _c in _state["mosaic_cells"]:
                        if _c.get("fl"):
                            _c["fl"] = _flc_mig.migrate_fl_identity(_c["fl"], _fl_names_mig)
                # UNCONDITIONAL: clear the in-memory preview cache the instant the
                # cell list is replaced, independent of whether a display manifest
                # exists — otherwise a session with no "display" block would reuse
                # the previous session's points against these (id-reused) cells.
                _invalidate_sample_pts_cache()
                try:
                    _show_mosaic_cells()
                except Exception:
                    pass
                _log(f"  restored {len(bundle['cells'])} segmented cells")

            # 11/12/13. Gates / region polys / blanks
            if bundle.get("gates") is not None:
                import app_state as _app_state
                import fl_channels as _flc_mig2
                _state.setdefault("fl", _app_state.FLState.new_state_dict())
                # Normalize shape, then migrate name-keys -> cid (name-keyed pre-Phase-2 sessions;
                # a no-op for already-cid-keyed new sessions) so gates match the id-keyed readouts.
                _gm = _app_state.sanitize_gates(bundle["gates"])
                _state["fl"]["gates"] = _flc_mig2.migrate_fl_identity(
                    _gm, bundle.get("fl_channel_names") or [])
                _log(f"  restored {len(bundle['gates'])} FL gate(s)")
            if bundle.get("region_polys") is not None:
                _state["region_polys"] = bundle["region_polys"]
                _redraw_region_polys()
                _log(f"  restored {len(bundle['region_polys'])} "
                     f"exclude polygon(s)")
            if bundle.get("include_polys") is not None:
                _state["include_polys"] = bundle["include_polys"]
                _redraw_include_polys()
                _log(f"  restored {len(bundle['include_polys'])} "
                     f"include polygon(s)")
            # Re-derive exclusions from the restored polygons (manual excludes come
            # back via the per-cell excl_reason in mosaic_cells.csv and are kept).
            try:
                _recompute_spatial_gates()
                _show_mosaic_cells()
            except Exception as _rge:
                print(f"[session] gate recompute skipped: {_rge}", flush=True)
            # Restore the monotonic blank-id counter INDEPENDENTLY of blank_px (kept
            # monotonic via max), so a session saved with the blanks CLEARED — which
            # persists blank_seq but no blank_px — still advances it. Otherwise a blank
            # placed after such a restore restarts at id 1 and could, across a
            # clear→save→restart→re-export boundary, collide with an already-exported id.
            if bundle.get("blank_seq") is not None:
                _state["blank_seq"] = max(int(_state.get("blank_seq", 0)),
                                          int(bundle["blank_seq"]))
            if bundle.get("blank_px") is not None:
                _state["blank_px"] = bundle["blank_px"]
                # Restore the stable blank ids (+ monotonic counter) so blank_NNN names
                # stay fixed across the save/restore. Old sessions without them synth ids
                # 1..N in the restored order (backward compatible).
                import blank_ids as _bid_r
                _rids = bundle.get("blank_ids"); _rseq = bundle.get("blank_seq")
                if _rids and len(_rids) == len(bundle["blank_px"]):
                    _state["blank_ids"] = [int(v) for v in _rids]
                    _state["blank_seq"] = int(_rseq) if _rseq else max(_rids)
                else:
                    _ids0, _seq0 = _bid_r.synced([], len(bundle["blank_px"]), 0)
                    _state["blank_ids"] = _ids0; _state["blank_seq"] = _seq0
                _refresh_blank_overlay()
                _log(f"  restored {len(bundle['blank_px'])} blank spot(s)")

            if bundle.get("layer_display") is not None:
                import layer_display as _lds_a
                _state["layer_display"] = _lds_a.sanitize(bundle["layer_display"])
                try:
                    _resync_layer_panel()
                    _apply_layer_display()
                except Exception as _lae:
                    print(f"[session] layer_display apply skipped: {_lae}", flush=True)
            if bundle.get("nucleus_cell_status") is not None:
                _state["nucleus_cell_status"] = dict(bundle["nucleus_cell_status"])
                try:
                    _btn_excl_nonuc.setEnabled(
                        any(v == "none"
                            for v in _state["nucleus_cell_status"].values()))
                except Exception:
                    pass
            if bundle.get("scale_bar") is not None:
                import scale_bar as _sb_a
                _state["scale_bar"] = _sb_a.sanitize(bundle["scale_bar"])
                try:
                    _chk_scalebar.blockSignals(True)
                    _chk_scalebar.setChecked(bool(_state["scale_bar"]["visible"]))
                    _chk_scalebar.blockSignals(False)
                    _sb_um.blockSignals(True)
                    _sb_um.setValue(float(_state["scale_bar"]["length_um"]))
                    _sb_um.blockSignals(False)
                    _sb_font.blockSignals(True)
                    _sb_font.setValue(int(_state["scale_bar"].get("font_size", 12)))
                    _sb_font.blockSignals(False)
                    _sb_thick.blockSignals(True)
                    _sb_thick.setValue(int(_state["scale_bar"].get("thickness", 6)))
                    _sb_thick.blockSignals(False)
                    _refresh_scale_bar()
                except Exception as _sbre:
                    print(f"[session] scale_bar apply skipped: {_sbre}", flush=True)

            # 14. FL image (after cells so restored readouts survive).
            if bundle.get("fl") is not None:
                try:
                    import app_state as _app_state
                    _fl_r = _app_state.FLState.from_dict({
                        "rot": bundle.get("fl_rot", 0),
                        "channel_names": bundle.get("fl_channel_names") or [],
                        "orig_name": bundle.get("fl_orig_name"),
                    })
                    _state.setdefault("fl", _app_state.FLState.new_state_dict())
                    _state["fl"]["rot"] = _fl_r.rot
                    if _apply_fl_loaded(bundle["fl"], announce=False,
                                        clear_readouts=False):
                        for _ch, _nm in zip(
                                _state["fl"].get("channels", []),
                                _fl_r.channel_names):
                            _ch["name_w"].setText(_nm)
                        _state["fl"]["orig_name"] = _fl_r.orig_name
                        _refresh_fl_status()
                        _log("  restored fluorescence image")
                except Exception as _fe:
                    print(f"[session] FL image apply skipped: {_fe}", flush=True)

            # 15. Display settings
            _disp = manifest.get("display") or {}
            # Rehydrate the banded analysis source from its merged npz (if it still
            # exists on disk), so reopening a session restores the Raman analysis
            # instead of silently falling back to the empty cell/FL dot plot. The
            # actual art build happens on Explore entry (labels are restored by then).
            _gsr = _disp.get("group_stats_result")
            if _gsr:                              # restore the saved statistical result
                _state["group_stats_result"] = _gsr
            _ar = _disp.get("ask_results")
            if _ar:                               # restore saved Ask-tab Compare records
                _state["ask_results"] = list(_ar)
            # Absence of band results must read as absence: clear any carryover from
            # a previously-open session BEFORE rehydrating this one, so opening a
            # session without Raman never leaves a prior session's spectra in _state.
            _state["band_results"] = None
            _state["band_results_npz"] = None
            _state["band_results_token"] = None
            # Prefer the copy BUNDLED in the session zip (self-contained); fall back
            # to the external npz path only for OLD sessions saved before bundling.
            # The token must be SESSION-unique (like the live-load token, which uses
            # paths+mtimes): a bare "restored:{n_cells}" token would collide across
            # two sessions with the same cell count, so _maybe_autobuild would skip
            # the Explore rebuild and show the previous session's stale spectra.
            _res_r = None; _br_tok = None
            _brb = bundle.get("band_results_npz_path")
            if _brb and _os.path.exists(_brb):
                try:
                    import pointlist_results as _plr_r
                    _res_r = _plr_r.read_merged_npz(_brb)
                    _eh = (manifest.get("entry_hashes") or {}).get(
                        "band_results.npz", "")
                    _br_tok = (f"bandresults:bundle:{bundle.get('path')}:"
                               f"{_eh}:{_res_r.spectra.shape[0]}")
                except Exception as _bre:
                    print(f"[session] bundled band-results rehydrate skipped: "
                          f"{_bre}", flush=True)
            if _res_r is None:
                _brn = _disp.get("band_results_npz")
                if _brn and _os.path.exists(_brn):
                    try:
                        import pointlist_results as _plr_r
                        _res_r = _plr_r.read_merged_npz(_brn)
                        _state["band_results_npz"] = _brn
                        try:
                            _mt = _os.path.getmtime(_brn)
                        except Exception:
                            _mt = 0
                        _br_tok = (f"bandresults:external:{_brn}:{_mt:.0f}:"
                                   f"{_res_r.spectra.shape[0]}")
                    except Exception as _bre:
                        print(f"[session] external band-results rehydrate skipped: "
                              f"{_bre}", flush=True)
            if _res_r is not None:
                _state["band_results"] = _res_r
                _state["band_results_token"] = _br_tok
                _state["acquired_points_disp"] = None   # restored points → recompute
                try:
                    _refresh_nucleus_points()
                except Exception:
                    pass
            # Sample-point preview cache: repopulate ONLY if the persisted geometry
            # still matches the loaded segmentation (deserialize guards by signature
            # and returns {} on absence / mismatch / malformed data → lazy recompute,
            # never wrong points). mosaic_cells was set + the cache cleared in step 10.
            try:
                import sample_pts_cache as _spc_r
                _state["sample_pts_cache"] = _spc_r.deserialize(
                    _disp.get("sample_pts_cache"), _state.get("mosaic_cells"))
            except Exception as _spce:
                print(f"[session] sample-pts cache restore skipped: {_spce}",
                      flush=True)
            if _disp:
                try:
                    _bcv = _disp.get("bc") or {}
                    _bc_vals["bf"] = list(_bcv.get("bf", [0, 0]))
                    _bc_vals["fl"] = list(_bcv.get("fl", [0, 0]))
                    _cix = fl_color_combo.findText(_disp.get("fl_color", "blue"))
                    if _cix >= 0:
                        fl_color_combo.setCurrentIndex(_cix)
                    sld_fl_opacity.setValue(int(_disp.get("fl_opacity", 70)))
                    tgl_bf.setChecked(bool(_disp.get("bf_visible", True)))
                    if tgl_fl.isEnabled():
                        tgl_fl.setChecked(bool(_disp.get("fl_visible", True)))
                    # Flat-field setting — block signals so restoring it doesn't
                    # kick off a recompute (the readouts already came back from
                    # mosaic_cells.csv).
                    _ffi = ff_method_combo.findData(
                        _disp.get("flatfield_method", "local"))
                    ff_method_combo.blockSignals(True)
                    if _ffi >= 0:
                        ff_method_combo.setCurrentIndex(_ffi)
                    ff_method_combo.blockSignals(False)
                    chk_flatfield.blockSignals(True)
                    chk_flatfield.setChecked(bool(_disp.get("flatfield", False)))
                    chk_flatfield.blockSignals(False)
                    # View mirroring + bg-subtract (display-only) via typed DisplayState:
                    # one place for the view_rot % 360 + bool normalization.
                    import app_state as _app_state
                    _disp_state = _app_state.DisplayState.from_dict(_disp)
                    _fh = _disp_state.view_flip_h
                    _fv = _disp_state.view_flip_v
                    _state["view_flip_h"] = _fh
                    _state["view_flip_v"] = _fv
                    for _b, _v in ((btn_flip_h, _fh), (btn_flip_v, _fv)):
                        _b.blockSignals(True); _b.setChecked(_v)
                        _b.blockSignals(False)
                    _apply_view_flip()
                    _state["view_rot"] = _disp_state.view_rot
                    _apply_view_rot()
                    # Background-subtraction toggle — restored into _state before the
                    # Explore autobuild, which applies it via the build signature.
                    _state["subtract_background"] = _disp_state.subtract_background
                    _on_bc_target_changed()
                    _apply_bc()
                    _on_toggle_layers()
                except Exception as _de:
                    print(f"[session] display restore skipped: {_de}", flush=True)

            # Focal Z-banding: bring the bands + overlay back automatically (no
            # manual "Compute bands"). The plan holds a fitted surface that can't be
            # serialised, but it is deterministic from the restored landmark Z +
            # cells + tolerance, so we recompute it (fast) and restore the toggle.
            try:
                _tol = _disp.get("focal_band_tolerance_um")
                if _tol is not None:
                    band_tol_spin.blockSignals(True)
                    band_tol_spin.setValue(float(_tol))
                    band_tol_spin.blockSignals(False)
                # lifecycle + acquisition timeline. Set before the recompute below;
                # that recompute's layout-change clear is disabled (sig=None) so it
                # preserves exactly this restored state.
                _state["bands_exported"] = set(
                    int(i) for i in _disp.get("bands_exported", []))
                _state["bands_collected"] = set(
                    int(i) for i in _disp.get("bands_collected", []))
                _state["band_npts"] = {
                    int(k): int(v) for k, v in
                    (_disp.get("band_npts") or {}).items()}
                _state["band_timestamps"] = {
                    int(k): v for k, v in
                    (_disp.get("band_timestamps") or {}).items()}
                # Audit trail of prior band-tracking resets (see save side).
                _state["band_audit"] = list(_disp.get("band_audit") or [])
                _mids = set(int(i) for i in _disp.get("measured_ids", []))
                if _mids:
                    _state["measured_ids"] = (
                        set(_state.get("measured_ids") or set()) | _mids)
                if _disp.get("focal_bands_computed"):
                    # None → the layout-change clear inside _compute_band_plan is
                    # skipped, so it can't wipe the lifecycle state restored above.
                    _state["_band_plan_sig"] = None
                    _ok_b, _note_b = _compute_band_plan()
                    lbl_fb_status.setText(_note_b if _ok_b else ("⚠ " + _note_b))
                chk_show_bands.blockSignals(True)
                chk_show_bands.setChecked(bool(_disp.get("show_bands")))
                chk_show_bands.blockSignals(False)
                _refresh_band_list()
                _refresh_band_overlay()
            except Exception as _fbe:
                print(f"[session] focal-band restore skipped: {_fbe}", flush=True)

            # Re-render the GREEN coverage fill for measured cells. measured_ids is
            # restored above, but the coverage overlay is only drawn live by
            # _load_band_result / _apply_scan_from_path — neither runs on reopen — so
            # without this the acquired (measured) cells come back NON-green even
            # though the data (measured_ids + the bundled band_results) is fully
            # intact. Mirrors the live coverage draw in _load_band_result.
            try:
                _labels_cov = _state.get("labels")
                _meas_cov = _state.get("measured_ids") or set()
                if _labels_cov is not None and _meas_cov:
                    _bp_cov = _state.get("band_plan")
                    _present_cov = {int(v) for v in _np.unique(_labels_cov)
                                    if v != 0}
                    _target_cov = (set(int(k) for k in _bp_cov["cell_band"].keys())
                                   if _bp_cov else set())
                    _show_coverage_image(_labels_cov, _meas_cov, _target_cov,
                                         _present_cov)
                    _apply_layer_display()   # show the vector fills per the toggle
            except Exception as _cove:
                print(f"[session] coverage redraw skipped: {_cove}", flush=True)

            _refresh_readouts_indicator()
            try:
                _refresh_fit_accuracy()   # coords set via setText (no signal)
            except Exception:
                pass
            # Refresh the Explore panel to the just-loaded session NOW (if it was
            # already built — e.g. it's the active view, or was opened earlier this
            # run). Otherwise a session loaded while sitting in Explore would show
            # stale data until you left and came back, and the spectral viewer would
            # not auto-open. autobuild only rebuilds when the token changed (cheap
            # no-op otherwise); it's absent until Explore is first built, in which
            # case entering Explore builds it fresh anyway.
            try:
                _ab_r = _explore_ops.get("autobuild")
                if _ab_r:
                    _ab_r()
            except Exception as _abre:
                print(f"[session] Explore refresh after load skipped: {_abre}",
                      flush=True)
            _res_note = " (incl. Results)" if "results.npz" in names else ""
            _log(f"✓ Loaded session{_res_note} ← {_os.path.basename(path)}")

        def _load_session():
            """Interactive session open: read + decode on a worker thread behind
            the busy dialog, then apply on the main thread when ready."""
            import os as _os, threading
            path, _ = QFileDialog.getOpenFileName(
                central, "Open session", _sessions_dir(),
                "Session bundle (*.zip);;All files (*)"
            )
            if not path:
                return
            if _state.get("_restoring"):
                _log("A session is already loading — please wait.", color="orange")
                return
            _state["_restoring"] = True
            _show_loading(f"Opening {_os.path.basename(path)} …")
            sig = _BfLoadSignals()
            _state["_restore_sig"] = sig

            def _on_done(res):
                _state["_restoring"] = False
                _hide_loading()
                if isinstance(res, Exception):
                    _log(f"ERROR loading session: {res}", color="red")
                    return
                try:
                    _apply_session(res)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    _log(f"ERROR applying session: {exc}", color="red")

            try:
                sig.done.connect(_on_done, Qt.QueuedConnection)
            except Exception:
                sig.done.connect(_on_done)

            def _work():
                try:
                    r = _read_session(path)
                except Exception as e:
                    r = e
                sig.done.emit(r)

            threading.Thread(target=_work, daemon=True, name="session-load").start()

        # Expose to the File-menu wrappers defined in main() scope.
        _targeting_session_ops["save"] = _save_session
        _targeting_session_ops["load"] = _load_session

        def _refresh_blank_overlay():
            """Draw the stored blank pixel positions on the Targeting Setup BF as
            orange squares (_ts_blanks; pxMode so they're always visible)."""
            bpx = _state.get("blank_px") or []
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            _ts_blanks.setData([x / fac for x, y in bpx],
                               [y / fac for x, y in bpx])

        def _ensure_blank_labels():
            """Return the label mask, reconstructing it from the cell outlines (and
            caching it) when the single-tiff segmentation left _state['labels']
            unset. Used by auto-pick + the place-blank cell-safety check."""
            labels = _state.get("labels")
            if (labels is None and _state.get("mosaic_cells")
                    and _state.get("bf_img") is not None):
                try:
                    from fl_channels import outlines_to_labels as _o2l
                    labels = _o2l(_state["mosaic_cells"],
                                  _state["bf_img"].shape[:2])
                    _state["labels"] = labels
                except Exception as _le:
                    print(f"[blanks] mask reconstruction failed: {_le}", flush=True)
                    labels = None
            return labels

        def _blank_roi(shape):
            """The 4-corner polygon as a bool mask (whole image if < 4 corners)."""
            pp = _corner_pts()
            if len(pp) >= 4:
                try:
                    from skimage.draw import polygon as _skpoly
                    ppa = _np.array(pp, dtype=float)
                    roi = _np.zeros(shape, dtype=bool)
                    rr, cc = _skpoly([float(p[1]) for p in ppa],
                                     [float(p[0]) for p in ppa], shape=shape)
                    roi[rr, cc] = True
                    return roi
                except Exception:
                    pass
            return _np.ones(shape, dtype=bool)

        def _point_on_cell(x, y):
            """True if (x, y) full-res px falls inside any cell outline."""
            from matplotlib.path import Path as _MplPath
            for c in (_state.get("mosaic_cells") or []):
                poly = c.get("outline")
                if poly and len(poly) >= 3:
                    _xs = [p[0] for p in poly]; _ys = [p[1] for p in poly]
                    if (min(_xs) <= x <= max(_xs) and min(_ys) <= y <= max(_ys)
                            and _MplPath(poly).contains_point((x, y))):
                        return True
            return False

        def _update_blank_count_label():
            try:
                n = int(blank_spin.value())
            except Exception:
                n = 0
            lbl_blank_count.setText(
                f"blanks: {len(_state.get('blank_px') or [])} / {n}")

        def _place_or_remove_blank(x, y):
            """Click an empty spot -> place a blank (rejected on a cell, capped at
            the Blanks count); click near an existing blank -> remove it."""
            bpx = _state.setdefault("blank_px", [])
            try:
                vps = float(plot.plotItem.vb.viewPixelSize()[0])
            except Exception:
                vps = 1.0
            thr = max(8.0, 12.0 * vps)               # zoom-aware click tolerance
            for i, (bx, by) in enumerate(bpx):
                if (bx - x) ** 2 + (by - y) ** 2 <= thr * thr:
                    bpx.pop(i)
                    import blank_ids as _bid
                    _state["blank_ids"] = _bid.remove_at(
                        _state.get("blank_ids") or [], i)   # survivors keep their id
                    _refresh_blank_overlay(); _update_blank_count_label()
                    _log(f"Blank removed ({len(bpx)} left).")
                    return
            if _point_on_cell(x, y):
                _log("That spot is on a cell — pick an empty background area.",
                     color="orange")
                return
            try:
                n_target = int(blank_spin.value())
            except Exception:
                n_target = 0
            if n_target and len(bpx) >= n_target:
                _log(f"Already placed {n_target} blanks (the Blanks count). "
                     f"Remove one or raise Blanks to place more.", color="orange")
                return
            bpx.append((float(x), float(y)))
            import blank_ids as _bid
            _nids, _nseq = _bid.add_one(_state.get("blank_ids") or [],
                                        int(_state.get("blank_seq", 0)))
            _state["blank_ids"] = _nids; _state["blank_seq"] = _nseq
            _refresh_blank_overlay(); _update_blank_count_label()
            _log(f"Blank {len(bpx)}/{n_target} placed.")

        def _auto_pick_blanks():
            labels = _ensure_blank_labels()
            if labels is None:
                _log("Segment cells first, then auto-pick blanks.", color="red")
                return
            try:
                n = int(blank_spin.value())
            except Exception:
                n = 0
            if n <= 0:
                _log("Set the Blanks count (> 0) first.", color="orange")
                return
            from targeting import pick_blank_pixels as _pbp
            bpx = _pbp(labels, _blank_roi(labels.shape), n)
            _state["blank_px"] = [(float(x), float(y)) for x, y in bpx]
            import blank_ids as _bid   # auto-pick REPLACES the set → all-new ids
            _nids, _nseq = _bid.assign_fresh(len(_state["blank_px"]),
                                             int(_state.get("blank_seq", 0)))
            _state["blank_ids"] = _nids; _state["blank_seq"] = _nseq
            _refresh_blank_overlay(); _update_blank_count_label()
            _log(f"Auto-picked {len(bpx)} blank spot(s).")

        def _clear_blanks():
            _state["blank_px"] = []
            _state["blank_ids"] = []      # keep blank_seq monotonic (do not reset)
            _refresh_blank_overlay(); _update_blank_count_label()
            _log("Cleared blank spots.")

        btn_auto_blanks.clicked.connect(_auto_pick_blanks)
        btn_clear_blanks.clicked.connect(_clear_blanks)
        blank_spin.valueChanged.connect(lambda _=None: _update_blank_count_label())
        _update_blank_count_label()

        def _build_blank_targets(cal_transform):
            """Convert the PLACED blank pixel positions (_state['blank_px'], hand-
            picked or auto-picked in Targeting Setup) to stage-coordinate
            TargetPoints for the export — no recompute. Sets _state['_blank_diag']."""
            bpx = _state.get("blank_px") or []
            if not bpx:
                _state["_blank_diag"] = "no blanks placed"
                return []
            try:
                from registration import apply_similarity as _apsimb
                from targeting import TargetPoint as _TPb
                fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
                bpix = _np.array([[bx / fac, by / fac] for bx, by in bpx],
                                 dtype=float)
                bstg = _apsimb(cal_transform, bpix)
                _state["_blank_diag"] = f"{len(bpx)} blanks"
                import blank_ids as _bid_t   # stable ids so names match the band exports
                _ids_t, _seq_t = _bid_t.synced(_state.get("blank_ids") or [], len(bpx),
                                               int(_state.get("blank_seq", 0)))
                _state["blank_ids"] = _ids_t; _state["blank_seq"] = _seq_t
                return [_TPb(name=f"blank_{int(_ids_t[i]):03d}",
                             x_um=float(bstg[i, 0]), y_um=float(bstg[i, 1]),
                             kind="blank", source_label=0)
                        for i in range(len(bpx))]
            except Exception as _be:
                import traceback as _tb; _tb.print_exc()
                _state["_blank_diag"] = f"blank error: {_be}"
                return []

        def _export_gated_targets():
            """Calibrate (corners + stage coords) and export the gated cells to
            WITec point list(s): one file per group marked 'target', else all
            gated-in cells to one file. Returns a human-readable summary; on a
            problem returns a string starting with 'ERROR:'. Exposed (via
            _targeting_shared) so the Explore Fluorescence-gate panel can trigger
            the export directly without switching to Run pipeline."""
            cells_all = _state.get("mosaic_cells") or []
            if not cells_all:
                return "ERROR: segment cells in Targeting Setup first."
            if _corner_count() < 3:
                return ("ERROR: place ≥3 complete landmarks (pixel + stage) in "
                        "Targeting Setup, then export.")
            stage_pairs = _read_stage_pairs()
            if stage_pairs is None:
                return ("ERROR: fill in the stage coordinates for every placed "
                        "landmark in Targeting Setup, then export.")
            out_path = (out_csv_edit.text().strip()
                        or out_csv_edit.placeholderText().strip())
            if not out_path:
                return "ERROR: set an Output CSV path in Targeting Setup."
            try:
                from landmark_fit import fit_pixel_to_stage as _fps
                from registration import apply_similarity as _apsim
                from targeting import TargetPoint as _TP
                from pointlist_export import write_point_list_csv as _wplc
                import fl_channels as _flcx
                import os as _osx2, re as _rex2
                tcfg = cfg.get("targeting", {})
                cal2 = _fps(
                    _np.array(_corner_pts(), dtype=float),
                    _np.array(stage_pairs, dtype=float),
                    min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                    source_size=_state["bf_img"].shape, auto_flip=True)
            except Exception as exc:
                return f"ERROR: calibration failed — {exc}"
            _state["um_per_px"] = abs(cal2.transform.a)
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            cells = [c for c in cells_all if not c.get("excluded")]
            # Clip to the calibration trust region: drop cells outside the convex
            # hull of the landmarks. Their stage coords would need the fit
            # extrapolated past the outer fiducials, so we never emit them (the
            # "no coordinates beyond the outer points" rule). Cell pixel coords
            # (c["x"], c["y"]) and the landmark pixels both live in the overview
            # space the fit maps from, so the hull test is done in that space
            # (divide by `fac` to match _corner_pts()). Concave good-tissue
            # filtering stays with the FL gates below.
            _n_out_hull = 0
            _hull = _lmk.convex_hull_polygon(_corner_pts())
            if _hull is not None and cells:
                from matplotlib.path import Path as _HPath
                _hp = _HPath([(float(v[0]), float(v[1])) for v in _hull])
                _cxy = _np.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                                 dtype=float)
                _ins = _hp.contains_points(_cxy)
                _n_out_hull = int((~_ins).sum())
                cells = [c for c, ok in zip(cells, _ins) if ok]
                if not cells:
                    return ("ERROR: no cells fall inside the landmark convex "
                            "hull — add landmarks that enclose the cells.")
            _hull_note = (f"  (dropped {_n_out_hull} outside landmark hull)"
                          if _n_out_hull else "")
            gates = (_state.get("fl") or {}).get("gates") or {}
            g_excl, g_targets = _flcx.resolve_gates(cells, gates)
            cells = [c for c in cells if c.get("id") not in g_excl]
            if not cells:
                return "ERROR: all cells are excluded — nothing to export."
            from targeting import _interleave_cells_and_blanks as _interleave
            _blanks = _build_blank_targets(cal2.transform)

            # Sample points per cell (default 1 = the classic centroid-only export;
            # >1 places deliberate points inside each cell for spatial/gradient
            # sampling). Each cell expands to points named c{id}_p{k}, p0 = centre.
            _npts = int(pts_per_cell_spin.value())
            _pc_note = f"  [{_npts} pts/cell]" if _npts > 1 else ""
            # Focal-plane tiling: 0 = one file; >0 splits each written list into
            # square tiles of that side (µm) so each file shares one focal plane.
            _tile_um = float(focal_tile_spin.value())
            _tiles_written = [0]

            def _tnote():
                return (f"  (split into {_tiles_written[0]} focal tiles of "
                        f"{int(_tile_um)} µm → *_tile_cCC_rRR)"
                        if _tile_um > 0 else "")

            def _write_targets(tgts, blanks, path):
                """Write `tgts` (+ interleaved blanks) to `path` as a single file.
                Focal Z-banding is now the interactive right-panel flow ("4. Focal
                Z-banding"), not part of this whole-population export."""
                if _tile_um <= 0 or not tgts:
                    _wplc(_interleave(tgts, blanks), path)
                    return
                from pointlist_export import assign_focal_tiles as _aft
                _base, _ext = _osx2.path.splitext(path)
                _all = list(tgts) + list(blanks)
                _order, _tmap = _aft([(t.x_um, t.y_um) for t in _all], _tile_um)
                for _c, _r in _order:
                    _mem = [_all[i] for i in _tmap[(_c, _r)]]
                    _cellpts = [m for m in _mem
                                if getattr(m, "kind", "cell") != "blank"]
                    _blpts = [m for m in _mem
                              if getattr(m, "kind", "cell") == "blank"]
                    if not _cellpts:
                        continue
                    _wplc(_interleave(_cellpts, _blpts),
                          f"{_base}_tile_c{_c:02d}_r{_r:02d}{_ext}")
                    _tiles_written[0] += 1

            def _exp(subset, path, prefix):
                if not subset:
                    return 0
                rows = []                              # (name, x, y, cell_id)
                for _i, c in enumerate(subset):
                    _cid = int(c.get("id", _i + 1))
                    for _k, (_px, _py) in enumerate(
                            _sample_points_for_cell(c, _npts)):
                        rows.append((f"{prefix}c{_cid}_p{_k}", _px, _py, _cid))
                if not rows:
                    return 0
                pix = _np.array([[r[1] / fac, r[2] / fac] for r in rows],
                                dtype=float)
                stg = _apsim(cal2.transform, pix)
                tgts = [_TP(name=rows[j][0], x_um=float(stg[j, 0]),
                            y_um=float(stg[j, 1]), kind="cell",
                            source_label=rows[j][3]) for j in range(len(rows))]
                _write_targets(tgts, _blanks, path)   # one file, or per focal tile
                return len(rows)

            def _exp_combined(items, path):
                """One file for MANY groups: `items` is a list of (prefix, cell).
                Each point keeps its group prefix so both populations are labeled
                in a single WITec list; blanks are interleaved once."""
                if not items:
                    return 0
                rows = []
                for _pfx, c in items:
                    _cid = int(c.get("id", 1))
                    for _k, (_px, _py) in enumerate(
                            _sample_points_for_cell(c, _npts)):
                        rows.append((f"{_pfx}c{_cid}_p{_k}", _px, _py, _cid))
                if not rows:
                    return 0
                pix = _np.array([[r[1] / fac, r[2] / fac] for r in rows],
                                dtype=float)
                stg = _apsim(cal2.transform, pix)
                tgts = [_TP(name=rows[j][0], x_um=float(stg[j, 0]),
                            y_um=float(stg[j, 1]), kind="cell",
                            source_label=rows[j][3]) for j in range(len(rows))]
                _write_targets(tgts, _blanks, path)
                return len(rows)

            if g_targets:
                by_id = {c.get("id"): c for c in cells}
                # Cap each targeted group to its per-gate 'limit' (top-N by the
                # extremes-of-FL rule) before writing anything.
                g_capped = _flcx.cap_gate_targets(cells, gates, g_targets)
                # Default True: one combined labeled file (matches the Explore
                # checkbox, which now defaults checked). Only an explicit uncheck
                # sets this False.
                combine = bool((_state.get("fl") or {}).get("combine_export", True))
                if combine:
                    # ONE labeled file: every targeted gate, each point prefixed
                    # by its group so both populations are captured/labeled in one
                    # run.
                    items, parts = [], []
                    for label, ids in g_capped.items():
                        # '{cid}:{group}' -> '{name}:{group}' for the labeled point prefix.
                        safe = _rex2.sub(r"[^A-Za-z0-9]+", "_",
                                         _fl_label_to_name(label)).strip("_")
                        subset = [by_id[i] for i in ids if i in by_id]
                        items.extend((f"{safe}_", c) for c in subset)
                        parts.append(f"{len(subset)} {label.split(':')[-1]}")
                    _exp_combined(items, out_path)
                    _state["point_list_path"] = out_path
                    _bn = _state.get("_blank_diag")
                    return ("Exported " + ", ".join(parts) + " cells → "
                            + _osx2.path.basename(out_path)
                            + (f"; {_bn}" if _bn else "")
                            + (f"  (dropped {len(g_excl)} gate-excluded)"
                               if g_excl else "")
                            + _hull_note + _pc_note + _tnote())
                base, ext = _osx2.path.splitext(out_path)
                parts = []
                for label, ids in g_capped.items():
                    subset = [by_id[i] for i in ids if i in by_id]
                    safe = _rex2.sub(r"[^A-Za-z0-9]+", "_",
                                     _fl_label_to_name(label)).strip("_")
                    gpath = f"{base}_{safe}{ext}"
                    n = _exp(subset, gpath, prefix=f"{safe}_")
                    parts.append(f"{n} pts → {_osx2.path.basename(gpath)}")
                _state["point_list_path"] = out_path
                _bn = _state.get("_blank_diag")
                return ("Exported " + "; ".join(parts)
                        + (f"; {_bn}" if _bn else "")
                        + (f"  (dropped {len(g_excl)} gate-excluded)"
                           if g_excl else "")
                        + _hull_note + _pc_note + _tnote())
            n = _exp(cells, out_path, prefix="")
            _state["point_list_path"] = out_path
            _bn = _state.get("_blank_diag")
            return (f"No group marked 'target' — exported {n} points from "
                    f"{len(cells)} gated-in cell(s)"
                    + (f"; {_bn}" if _bn else "")
                    + _hull_note + _pc_note + _tnote()
                    + f" → {_osx2.path.basename(out_path)}.")
        _targeting_shared["export_targets"] = _export_gated_targets

        # ---- Collection coverage (right panel) -----------------------------
        _BAND_PALETTE = _np.array([
            [228, 26, 28], [55, 126, 184], [77, 175, 74], [152, 78, 163],
            [255, 127, 0], [166, 86, 40], [247, 129, 191], [0, 176, 176],
            [200, 180, 0], [120, 120, 120],
        ], dtype=_np.uint8)

        def _ensure_band_field():
            """Evaluate the coarse band-index field ONCE per plan and cache it in
            _state['band_field']. The surface eval is the only expensive part;
            recolouring on click/collect reuses this cache so it stays snappy."""
            fld = _state.get("band_field")
            if fld is not None:
                return fld
            import numpy as _np_bo
            import focal_bands as _fbx
            from registration import apply_similarity as _apsim
            bp = _state.get("band_plan")
            bf = _state.get("bf_img")
            if bp is None or bf is None:
                return None
            H, W = int(bf.shape[0]), int(bf.shape[1])
            G = 400
            mx, my = _np_bo.meshgrid(_np_bo.linspace(0, W - 1, G),
                                     _np_bo.linspace(0, H - 1, G))
            # image (col=x, row=y) -> stage via the same calibration the export uses
            stg = _apsim(bp["transform"],
                         _np_bo.column_stack([mx.ravel(), my.ravel()]))
            idx, inh = _fbx.band_index_field(stg, bp["surface"], bp["tolerance_um"],
                                             bp["z0_um"], bp["n_raw_bins"])
            fld = {"idx": idx, "inh": inh, "G": int(G), "W": W, "H": H}
            _state["band_field"] = fld
            return fld

        def _ensure_band_fill():
            """Build + cache the smoothed two-blue band FILL (dark = even band,
            light = odd; collected bands greyed). This does the expensive bilinear
            smoothing, so it is cached and only rebuilt when the plan or the
            collected set changes — NOT on selection. Returns (rgba, (W, H))."""
            cached = _state.get("band_fill_rgba")
            if cached is not None:
                return cached
            import numpy as _np_bo
            from scipy.ndimage import zoom as _zoom
            fld = _ensure_band_field()
            bp = _state.get("band_plan")
            if fld is None or bp is None:
                return None
            G = fld["G"]
            idx = _np_bo.asarray(fld["idx"]).reshape(G, G)
            inh = _np_bo.asarray(fld["inh"]).reshape(G, G)
            in_band = _np_bo.isin(idx, _np_bo.array(
                sorted(bp["band_cells"].keys()) or [-1]))
            collected = _state.get("bands_collected") or set()
            exported = _state.get("bands_exported") or set()
            is_coll = _np_bo.isin(idx, _np_bo.array(sorted(collected) or [-1]))
            is_exp = (_np_bo.isin(idx, _np_bo.array(sorted(exported) or [-1]))
                      & ~is_coll)
            rgba = _np_bo.zeros((G, G, 4), dtype=_np_bo.uint8)
            live = inh & in_band & ~is_coll & ~is_exp                     # remaining
            _even = live & (idx % 2 == 0)
            _odd = live & (idx % 2 == 1)
            rgba[_even, :3] = _np_bo.array([25, 65, 150], _np_bo.uint8)   # dark blue
            rgba[_even, 3] = 95
            rgba[_odd, :3] = _np_bo.array([120, 180, 235], _np_bo.uint8)  # light blue
            rgba[_odd, 3] = 95
            _exp_m = inh & in_band & is_exp                              # exported
            rgba[_exp_m, :3] = _np_bo.array([235, 160, 30], _np_bo.uint8)  # amber
            rgba[_exp_m, 3] = 90
            grey = inh & in_band & is_coll                               # complete
            rgba[grey] = _np_bo.array([150, 150, 150, 55], dtype=_np_bo.uint8)
            try:                                  # bilinear upscale -> smooth edges
                rgba = _zoom(rgba, (4, 4, 1), order=1).astype(_np_bo.uint8)
            except Exception:
                pass
            cached = (rgba, (fld["W"], fld["H"]))
            _state["band_fill_rgba"] = cached
            return cached

        def _update_band_sel_edge():
            """Draw the selected band's boundary as a smooth thick outline (vector,
            antialiased). Fast — recomputed per selection; cleared when nothing is
            selected."""
            import numpy as _np_bo
            sel = _state.get("selected_band")
            fld = _state.get("band_field")
            if sel is None or fld is None:
                _band_sel_edge_item.setData([], [])
                return
            G = fld["G"]; W = fld["W"]; H = fld["H"]
            idx = _np_bo.asarray(fld["idx"]).reshape(G, G)
            inh = _np_bo.asarray(fld["inh"]).reshape(G, G)
            mask = (inh & (idx == int(sel))).astype(float)
            try:
                from skimage.measure import find_contours as _fc
                conts = _fc(mask, 0.5)
            except Exception:
                conts = []
            xs = []; ys = []
            for c in conts:                       # c is (row=y, col=x) coarse grid
                xs.extend((c[:, 1] / (G - 1) * (W - 1)).tolist())
                ys.extend((c[:, 0] / (G - 1) * (H - 1)).tolist())
                xs.append(float("nan")); ys.append(float("nan"))   # break contours
            _band_sel_edge_item.setData(xs, ys, connect="finite")

        def _refresh_band_overlay():
            if not chk_show_bands.isChecked():
                _band_overlay_item.setVisible(False)
                _band_sel_edge_item.setData([], [])
                return
            _fill = _ensure_band_fill()
            if _fill is None:
                _band_overlay_item.setVisible(False)
                _band_sel_edge_item.setData([], [])
                return
            rgba, (W, H) = _fill
            from qtpy.QtCore import QRectF as _QRectF_b
            _band_overlay_item.setImage(rgba, levels=(0, 255))
            _band_overlay_item.setRect(_QRectF_b(0.0, 0.0, float(W), float(H)))
            _band_overlay_item.setVisible(True)
            _update_band_sel_edge()

        def _build_coverage_rgba(labels, measured, target, present):
            """RGBA overlay tinting each cell footprint by status: measured=green,
            targeted-but-remaining=red, segmented-but-not-targeted=gray,
            background=transparent.

            Built at OVERVIEW resolution — the label mask is strided down (same ``ds``
            the Explore fills use) BEFORE the LUT lookup, so the RGBA stays overview-
            sized instead of full/gigapixel and every allocation is cheap. The caller
            (:func:`_show_coverage_image`) maps it onto the full-res box with setRect;
            paired with ``autoDownsample=False`` this stops pyqtgraph re-downsampling
            the overlay on every zoom/pan frame. Mirrors ``_redraw_bf_fills``.
            """
            maxL = int(labels.max())                # status sized from full-res ids
            ds = max(1, int(_np.ceil(max(labels.shape[0], labels.shape[1]) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels
            status = _np.zeros(maxL + 1, dtype=_np.uint8)
            for i in present:                       # default: segmented (gray)
                if 0 < i <= maxL:
                    status[i] = 3
            for i in target:                        # targeted but not measured
                if 0 < i <= maxL:
                    status[i] = 2
            for i in measured:                      # measured (overrides above)
                if 0 < i <= maxL:
                    status[i] = 1
            # Excluded cells (override everything): manual click-exclude = purple,
            # any other exclusion (region / outside-include / out-of-bounds) = grey.
            # The 'Excluded cells' display toggle hides the manual (purple) fills.
            _show_excl = bool(((_state.get("layer_display") or {}).get(
                "excluded_cells") or {}).get("visible", True))
            for _c in (_state.get("mosaic_cells") or []):
                if not _c.get("excluded"):
                    continue
                _cid = int(_c.get("id", 0))
                if 0 < _cid <= maxL:
                    if _c.get("excl_reason") == "manual":
                        status[_cid] = 4 if _show_excl else 0   # 0 = hidden
                    else:
                        status[_cid] = 5
            status[0] = 0
            colors = _np.array([
                [0, 0, 0, 0],          # 0 background — transparent
                [0, 180, 0, 110],      # 1 measured — green
                [224, 40, 40, 110],    # 2 remaining — red
                [150, 150, 150, 60],   # 3 not targeted — gray
                [170, 40, 220, 120],   # 4 manually excluded — purple
                [150, 150, 150, 120],  # 5 auto excluded — grey
            ], dtype=_np.uint8)
            return colors[status[lab]]

        def _render_cell_fills(measured, target, present):
            """Fill each cell's stored outline polygon by coverage status, as one
            vector QGraphicsPathItem per status colour. Crisp at any zoom (hugs the
            outline exactly), unlike the legacy strided-down RGBA overlay. Manual-
            excluded (purple, status 4) is always built; its visibility follows the
            'Excluded cells' toggle in _apply_layer_display."""
            from qtpy.QtGui import QPainterPath as _QPP_cf, QPolygonF as _QPoly_cf
            from qtpy.QtCore import QPointF as _QPt_cf
            _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            _ms = set(int(v) for v in (measured or ()))
            _tg = set(int(v) for v in (target or ()))
            _pr = set(int(v) for v in (present or ()))
            _paths = {_s: _QPP_cf() for _s in _cfill.STATUS_COLORS}
            for _c in (_state.get("mosaic_cells") or []):
                _poly = _c.get("outline")
                if not _poly or len(_poly) < 3:
                    continue
                _s = _cfill.cell_status(int(_c.get("id", 0)),
                                        bool(_c.get("excluded")),
                                        _c.get("excl_reason"), _ms, _tg, _pr)
                if _s == 0:
                    continue
                _qp = _QPoly_cf([_QPt_cf(float(x) / _fac, float(y) / _fac)
                                 for x, y in _poly])
                _paths[_s].addPolygon(_qp)   # addPolygon auto-closes for the fill
            for _s, _it in _cell_fill_items.items():
                _it.setPath(_paths[_s])

        def _show_coverage_image(labels, measured, target, present):
            """Render the section-5 coverage status fills. Cached args let the
            'Excluded cells' toggle rebuild without recomputing the id sets. Kept the
            name + (labels, measured, target, present) signature so every call site is
            unchanged; `labels` is retained only for the cached-arg contract."""
            _state["_cov_args"] = (labels, measured, target, present)
            _render_cell_fills(measured, target, present)
            _coverage_item.setVisible(False)   # legacy raster overlay stays hidden

        def _rerender_coverage():
            """Rebuild the coverage fills from the last args — used when the
            'Excluded cells' toggle changes which excluded cells are filled."""
            _a = _state.get("_cov_args")
            if _a:
                _show_coverage_image(*_a)

        def _refresh_cov_counts():
            """Recompute the section-5 'Measured / Remaining / …' tally from the cached
            coverage args, subtracting currently-excluded cells so the numbers stay
            consistent with the (filtered) analysis after a post-acquisition exclusion.
            No-op until a scan/coverage has populated _cov_args."""
            _a = _state.get("_cov_args")
            if not _a:
                return
            _labels, _measured, _target, _present = _a
            _excl = {int(c["id"]) for c in (_state.get("mosaic_cells") or [])
                     if c.get("excluded") and c.get("id") is not None}
            measured = set(int(v) for v in _measured) - _excl
            target = set(int(v) for v in _target) - _excl
            present = set(int(v) for v in _present) - _excl
            n_target = len(target)
            n_done = len(measured & target)
            n_remaining = n_target - n_done
            n_not_targeted = len(present - target)
            n_extra = len(measured - target)
            pct = (100.0 * n_done / n_target) if n_target else 0.0
            _msg = (f"Measured: {n_done} / {n_target} targets ({pct:.0f}%)\n"
                    f"Remaining: {n_remaining}\n"
                    f"Segmented, not targeted: {n_not_targeted}")
            if n_extra:
                _msg += f"\n(+{n_extra} measured not in target list)"
            lbl_cov_counts.setText(_msg)
            lbl_cov_counts.setStyleSheet("color: black;")
            btn_export_remaining.setEnabled(n_remaining > 0)

        def _build_nucleus_rgba(mask, color=(200, 0, 200), alpha=120):
            """Translucent RGBA of the nucleus mask at OVERVIEW resolution (bool
            strided down before allocation). `color` (r,g,b) + `alpha` set the fill."""
            ds = max(1, int(_np.ceil(max(mask.shape[0], mask.shape[1]) / 5000.0)))
            m = mask[::ds, ::ds] if ds > 1 else mask
            rgba = _np.zeros((m.shape[0], m.shape[1], 4), dtype=_np.uint8)
            rgba[m.astype(bool)] = (int(color[0]), int(color[1]), int(color[2]),
                                    int(alpha))
            return rgba

        def _nucleus_contour_xy(mask):
            """Full-res (x, y) NaN-separated polyline of every nucleus boundary,
            cached in _state['nucleus_contours']. skimage-guarded: returns ([],[])
            if scikit-image is unavailable (fill still renders, outline skipped)."""
            cached = _state.get("nucleus_contours")
            if cached is not None:
                return cached
            xs, ys = [], []
            try:
                from skimage import measure as _skm
                for c in _skm.find_contours(_np.asarray(mask, dtype=float), 0.5):
                    # find_contours returns (row, col) = (y, x)
                    xs.extend(list(c[:, 1]) + [_np.nan])
                    ys.extend(list(c[:, 0]) + [_np.nan])
            except Exception as _ce:
                print(f"[nucleus] contour extraction skipped: {_ce}", flush=True)
                xs, ys = [], []
            _state["nucleus_contours"] = (xs, ys)
            return xs, ys

        def _nucleus_cell_footprint():
            """Full-res boolean 'inside any segmented cell' mask (labels>0), or None
            if there are no cells. Used to hide auto-nuclei outside cell borders."""
            labs = _ensure_blank_labels()
            if labs is None:
                return None
            try:
                return _np.asarray(labs) > 0
            except Exception:
                return None

        def _show_nucleus_overlay(mask):
            """Draw the in-cell nucleus regions as a single filled+outlined vector
            path — fill and outline share the exact same full-res boundary, so they
            always coincide at any zoom. Auto-nuclei that fall entirely outside any
            cell border (aiSEGcell debris false-positives) are hidden; the raw mask
            in _state['nucleus_mask'] is untouched (analysis only tests in-cell
            points, so it is unaffected)."""
            from qtpy.QtGui import QPainterPath as _QPP
            _m = _np.asarray(mask, dtype=bool)
            _foot = _nucleus_cell_footprint()
            if _foot is not None and _foot.shape == _m.shape:
                _m = _m & _foot
            _state["nucleus_mask_disp"] = _m
            _path = _QPP()
            try:
                from skimage import measure as _skm
                for _c in _skm.find_contours(_m.astype(float), 0.5):
                    # _c is (row, col) = (y, x) in full-res pixel coords
                    _path.moveTo(float(_c[0, 1]), float(_c[0, 0]))
                    for _k in range(1, len(_c)):
                        _path.lineTo(float(_c[_k, 1]), float(_c[_k, 0]))
                    _path.closeSubpath()
            except Exception as _ce:
                print(f"[nucleus] contour path skipped: {_ce}", flush=True)
            _nucleus_outline_item.setPath(_path)
            _nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
            # Manual (hand-drawn) nuclei -> cyan outline on top of the magenta path.
            _mm = _state.get("nucleus_manual_mask")
            _mpath = _QPP()
            try:
                if _mm is not None:
                    _mmb = _np.asarray(_mm, dtype=bool)
                    if _foot is not None and _foot.shape == _mmb.shape:
                        _mmb = _mmb & _foot
                    if _mmb.any():
                        from skimage import measure as _skm2
                        for _c in _skm2.find_contours(_mmb.astype(float), 0.5):
                            _mpath.moveTo(float(_c[0, 1]), float(_c[0, 0]))
                            for _k in range(1, len(_c)):
                                _mpath.lineTo(float(_c[_k, 1]), float(_c[_k, 0]))
                            _mpath.closeSubpath()
            except Exception as _mce:
                print(f"[nucleus] manual contour skipped: {_mce}", flush=True)
            _nucleus_manual_item.setPath(_mpath)

        # ---- Display layers panel (Sub-project A) --------------------------------
        import layer_display as _lds
        _state.setdefault("layer_display", _lds.default_settings())
        _ld_resyncers = []

        def _apply_layer_display():
            """Push _state['layer_display'] onto every controlled item. Single source
            of truth for visibility/opacity/color/thickness/size of the five layers."""
            ld = _state.get("layer_display") or _lds.default_settings()
            cf = ld["cell_fills"]
            _coverage_item.setVisible(False)   # legacy raster overlay never shown
            # Vector status fills: opacity/visibility from the Cell-fills layer; the
            # manual-excluded (purple, status 4) fill is ALSO gated by the separate
            # 'Excluded cells' toggle so you can hide just those.
            _cf_exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
            for _sfill, _itfill in _cell_fill_items.items():
                _itfill.setOpacity(float(cf["opacity"]))
                _vis = bool(cf["visible"])
                if _sfill == 4:
                    _vis = _vis and _cf_exc_vis
                _itfill.setVisible(_vis)
            co = ld["cell_outlines"]; _wid = float(co["thickness"])

            def _cos_pen(_col, _w):
                # Cosmetic pen: width in SCREEN px, so a wide outline over 6000+
                # polygons doesn't force slow data-space stroking on every frame.
                _p = _pg_setup.mkPen(_col, width=_w)
                try:
                    _p.setCosmetic(True)
                except Exception:
                    pass
                return _p
            _mosaic_outlines_item.setPen(_cos_pen(tuple(co["color"]), _wid))
            _mosaic_excl_outlines_item.setPen(_cos_pen(_EXCL_PURPLE, _wid))
            _mosaic_region_outlines_item.setPen(_cos_pen(_REGION_GREY, _wid))
            _mosaic_manual_outlines_item.setPen(_cos_pen((0, 220, 220), _wid))
            for _it in (_mosaic_outlines_item, _mosaic_manual_outlines_item,
                        _mosaic_region_outlines_item):
                _it.setOpacity(float(co["opacity"])); _it.setVisible(bool(co["visible"]))
            # Manually-excluded (purple) outlines + dots are ALSO gated by the
            # separate 'Excluded cells' toggle, so you can keep the good outlines.
            _exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
            _mosaic_excl_outlines_item.setOpacity(float(co["opacity"]))
            _mosaic_excl_outlines_item.setVisible(bool(co["visible"]) and _exc_vis)
            _mosaic_excl_dots_item.setVisible(_exc_vis)
            cc = ld["cell_centroids"]
            _mosaic_cells_item.setBrush(_pg_setup.mkBrush(*cc["color"], 180))
            _mosaic_cells_item.setSize(int(cc["size"]))
            _mosaic_cells_item.setOpacity(float(cc["opacity"]))
            _mosaic_cells_item.setVisible(bool(cc["visible"]))
            no = ld["nucleus_overlay"]
            _have = _state.get("nucleus_mask") is not None
            _nucleus_overlay_item.setVisible(False)      # replaced by the vector path
            from qtpy.QtGui import (QColor as _QC_n, QPen as _QPen_n,
                                    QBrush as _QBr_n)
            _nc = tuple(int(v) for v in no["color"])
            _pen = _QPen_n(_QC_n(_nc[0], _nc[1], _nc[2]))
            _pen.setWidthF(float(no["thickness"])); _pen.setCosmetic(True)
            _nucleus_outline_item.setPen(_pen)
            _nucleus_outline_item.setBrush(_QBr_n(_QC_n(_nc[0], _nc[1], _nc[2], 120)))
            _nucleus_outline_item.setOpacity(float(no["opacity"]))
            _nucleus_outline_item.setVisible(bool(no["visible"]) and _have)
            # Hand-drawn nuclei: cyan outline (fixed color = provenance), following
            # the nucleus layer's thickness/opacity/visibility. No fill (reads as an
            # edge over the magenta path). Same cyan as manual cell outlines.
            _mpen = _QPen_n(_QC_n(0, 220, 220))
            _mpen.setWidthF(float(no["thickness"])); _mpen.setCosmetic(True)
            _nucleus_manual_item.setPen(_mpen)
            _nucleus_manual_item.setOpacity(float(no["opacity"]))
            _have_manual = _state.get("nucleus_manual_mask") is not None
            _nucleus_manual_item.setVisible(bool(no["visible"]) and _have and _have_manual)
            # Selected-nucleus highlight: bright white, thicker; visibility is driven
            # by the edit handlers (only shown while a nucleus is selected).
            _spen = _QPen_n(_QC_n(255, 255, 255))
            _spen.setWidthF(max(2.0, float(no["thickness"]) + 1.0)); _spen.setCosmetic(True)
            _nuc_sel_item.setPen(_spen)
            _refresh_nucleus_points()   # colors/size/visibility from raman_points

        def _resync_layer_panel():
            """Set every panel control from _state['layer_display'] (after a restore)."""
            for _f in _ld_resyncers:
                try:
                    _f()
                except Exception:
                    pass

        def _mk_color_btn(layer, field):
            from qtpy.QtWidgets import QPushButton as _QPB, QColorDialog as _QCD
            from qtpy.QtGui import QColor as _QColor
            btn = _QPB(); btn.setFixedWidth(28)

            def _paint():
                c = _state["layer_display"][layer][field]
                btn.setStyleSheet(
                    f"background-color: rgb({c[0]},{c[1]},{c[2]}); border:1px solid #555;")
            _paint(); _ld_resyncers.append(_paint)

            def _pick():
                c = _state["layer_display"][layer][field]
                col = _QCD.getColor(_QColor(c[0], c[1], c[2]), central, "Layer color")
                if col.isValid():
                    _state["layer_display"][layer][field] = [col.red(), col.green(),
                                                             col.blue()]
                    _paint(); _apply_layer_display()
            btn.clicked.connect(_pick)
            return btn

        def _mk_slider(layer, field, lo, hi, scale):
            from qtpy.QtWidgets import QSlider as _QSl
            from qtpy.QtCore import Qt as _QtS
            sld = _QSl(_QtS.Orientation.Horizontal)
            sld.setRange(lo, hi); sld.setFixedWidth(84)

            def _resync():
                cur = _state["layer_display"][layer][field]
                sld.blockSignals(True)
                sld.setValue(int(round(cur / scale)))
                sld.blockSignals(False)
            _resync(); _ld_resyncers.append(_resync)

            def _changed(v):
                _state["layer_display"][layer][field] = (
                    v * scale if scale != 1 else int(v))
                _apply_layer_display()
            sld.valueChanged.connect(_changed)
            return sld

        def _mk_row(parent_layout, layer, label, chk, controls):
            from qtpy.QtWidgets import (QWidget as _QW, QHBoxLayout as _QHB,
                                        QLabel as _QL, QCheckBox as _QChk)
            # Line 1: checkbox + layer name.
            top = _QW(); th = _QHB(top)
            th.setContentsMargins(0, 0, 0, 0); th.setSpacing(4)
            if chk is None:
                chk = _QChk()
                chk.setChecked(bool(_state["layer_display"][layer]["visible"]))
            chk.setText(""); chk.setToolTip(label)   # reparented boxes keep old text
            th.addWidget(chk); th.addWidget(_QL(label)); th.addStretch(1)
            parent_layout.addWidget(top)
            # Line 2: the controls, indented under the name (so they always fit).
            if controls:
                bot = _QW(); bh = _QHB(bot)
                bh.setContentsMargins(24, 0, 0, 6); bh.setSpacing(4)
                for c in controls:
                    bh.addWidget(c)
                bh.addStretch(1)
                parent_layout.addWidget(bot)

            def _on_vis(on):
                _state["layer_display"][layer]["visible"] = bool(on)
                _apply_layer_display()
            chk.toggled.connect(_on_vis)

            def _resync_chk(_c=chk, _lyr=layer):
                _c.blockSignals(True)
                _c.setChecked(bool(_state["layer_display"][_lyr]["visible"]))
                _c.blockSignals(False)
            _ld_resyncers.append(_resync_chk)
            return chk

        def _ctl_lbl(text):
            """Fixed-width control label so the slider columns line up across rows."""
            _l = QLabel(text); _l.setFixedWidth(42)
            return _l

        grp_ld = QGroupBox("Display layers")
        _ld_l = QVBoxLayout(grp_ld)
        _ld_l.addWidget(QLabel("<b>Cells</b>"))
        _mk_row(_ld_l, "cell_fills", "Cell fills (status)", None,
                [_ctl_lbl("op"), _mk_slider("cell_fills", "opacity", 0, 100, 0.01)])
        # Separate toggle to hide the manually-excluded (purple) outlines + fills.
        _exc_row = QWidget(); _exc_h = QHBoxLayout(_exc_row)
        _exc_h.setContentsMargins(0, 0, 0, 0); _exc_h.setSpacing(4)
        _chk_excl = QCheckBox()
        _chk_excl.setChecked(
            bool(_state["layer_display"]["excluded_cells"]["visible"]))
        _chk_excl.setToolTip("Show manually-excluded cells (purple outlines + fill).")
        _exc_h.addWidget(_chk_excl)
        _exc_h.addWidget(QLabel("Excluded cells")); _exc_h.addStretch(1)

        def _on_excl_vis(on):
            _state["layer_display"]["excluded_cells"]["visible"] = bool(on)
            # The purple (manual-excluded) fill path is always built; _apply_layer_display
            # toggles its visibility, so no coverage rebuild is needed here.
            _apply_layer_display()
        _chk_excl.toggled.connect(_on_excl_vis)

        def _resync_excl():
            _chk_excl.blockSignals(True)
            _chk_excl.setChecked(
                bool(_state["layer_display"]["excluded_cells"]["visible"]))
            _chk_excl.blockSignals(False)
        _ld_resyncers.append(_resync_excl)
        _ld_l.addWidget(_exc_row)

        # --- Manual cell editing (sub-project B) ------------------------------
        import cell_edit as _ce

        def _pick_cell(x, y):
            from matplotlib.path import Path as _MPc
            _cs = _state.get("mosaic_cells") or []
            _near = None; _nd = None
            for _c in _cs:
                _dx = _c["x"] - x; _dy = _c["y"] - y; _d2 = _dx * _dx + _dy * _dy
                if _nd is None or _d2 < _nd:
                    _nd = _d2; _near = _c
                _poly = _c.get("outline")
                if _poly and len(_poly) >= 3:
                    _xs = [p[0] for p in _poly]; _ys = [p[1] for p in _poly]
                    if (min(_xs) <= x <= max(_xs) and min(_ys) <= y <= max(_ys)
                            and _MPc(_poly).contains_point((x, y))):
                        return _c
            return _near if (_nd is not None and _nd <= 40 * 40) else None

        def _draw_cell_selection():
            _sel = _state.get("cell_edit_selected")
            _tgt = next((c for c in (_state.get("mosaic_cells") or [])
                         if int(c.get("id", -1)) == _sel), None)
            _fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            if _tgt and _tgt.get("outline"):
                _p = _tgt["outline"]
                _cell_sel_item.setData(
                    [q[0] / _fac for q in _p] + [_p[0][0] / _fac],
                    [q[1] / _fac for q in _p] + [_p[0][1] / _fac])
            else:
                _cell_sel_item.setData([], [])

        def _resync_after_cell_edit():
            try:
                from fl_channels import outlines_to_labels as _o2l
                if _state.get("bf_img") is not None:
                    _state["labels"] = _o2l(_state.get("mosaic_cells") or [],
                                            _state["bf_img"].shape[:2])
            except Exception as _re:
                print(f"[cell-edit] labels rebuild skipped: {_re}", flush=True)
            try:
                _invalidate_sample_pts_cache()
            except Exception:
                pass
            _state["acquired_points_disp"] = None
            _recompute_spatial_gates()
            _show_mosaic_cells()
            _draw_cell_selection()
            _apply_layer_display()
            try:
                _rerender_coverage()
            except Exception:
                pass

        def _select_cell_at(x, y):
            _c = _pick_cell(x, y)
            _state["cell_edit_selected"] = (int(_c["id"]) if _c else None)
            _draw_cell_selection()
            if _c:
                _log(f"Selected cell {_c['id']} "
                     f"({_c.get('provenance', 'auto')}). Redraw or Delete it.")
            else:
                _log("No cell there — click inside a cell to select it.")

        def _commit_cell_draw(dx=None, dy=None):
            _verts = list(_region_inprog["verts"])
            if dx is not None and _verts:
                _lx, _ly = _verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    _verts = _verts[:-1]      # drop the double-click's extra vertex
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _state["cell_draw_active"] = False
            if len(_verts) < 3:
                _log("A cell outline needs at least 3 points "
                     "(double-click to close).")
                return
            _cells = _state.setdefault("mosaic_cells", [])
            if _state.get("cell_draw_purpose") == "redraw":
                _sel = _state.get("cell_edit_selected")
                _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
                if _tgt is None:
                    _log("No selected cell to redraw."); return
                _tgt["outline"] = [[float(x), float(y)] for x, y in _verts]
                _tgt["x"], _tgt["y"] = _ce.polygon_centroid(_verts)
                _tgt["area_px"] = _ce.polygon_area(_verts)
                _tgt["provenance"] = "manual"
                _log(f"Redrew cell {_sel} (now manual).")
            else:
                _nc = _ce.make_manual_cell(_verts, _ce.next_cell_id(_cells))
                _cells.append(_nc)
                _state["cell_edit_selected"] = _nc["id"]
                _log(f"Added manual cell {_nc['id']} "
                     f"({len(_cells)} cells total).")
            _resync_after_cell_edit()

        def _start_cell_draw(purpose):
            if purpose == "redraw" and _state.get("cell_edit_selected") is None:
                _log("Select a cell first, then Redraw."); return
            _state["cell_edit_mode"] = True
            chk_cell_edit.setChecked(True)
            _state["cell_draw_active"] = True
            _state["cell_draw_purpose"] = purpose
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _log("Click to add outline points; double-click to close.")

        def _on_delete_cell():
            _sel = _state.get("cell_edit_selected")
            _cells = _state.get("mosaic_cells") or []
            _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
            if _tgt is None:
                _log("Select a cell first (click it in edit mode), then Delete.")
                return
            _cells.remove(_tgt)
            _state["cell_edit_selected"] = None
            _resync_after_cell_edit()
            _log(f"Deleted cell {_sel}.")

        # --- Manual nucleus editing (sub-project C part 2) --------------------
        import nucleus_edit as _nue

        def _nuc_mask_shape():
            """(H, W) for nucleus masks: the existing nucleus_mask, else the BF."""
            _nm = _state.get("nucleus_mask")
            if _nm is not None:
                return _np.asarray(_nm).shape[:2]
            _bf = _state.get("bf_img")
            if _bf is not None:
                return _bf.shape[:2]
            return None

        def _nuc_manual_store():
            """The (H, W) bool hand-drawn-nucleus mask, lazily created to match the
            nucleus/BF shape. None if there is no image yet."""
            _shp = _nuc_mask_shape()
            if _shp is None:
                return None
            _mm = _state.get("nucleus_manual_mask")
            if _mm is None or tuple(_np.asarray(_mm).shape[:2]) != tuple(_shp):
                _mm = _np.zeros(_shp, dtype=bool)
                _state["nucleus_manual_mask"] = _mm
            return _mm

        def _draw_nuc_selection():
            """White outline of the currently selected nucleus component (or clear)."""
            from qtpy.QtGui import QPainterPath as _QPP2
            _sel = _state.get("nucleus_sel_mask")
            _has_sel = _sel is not None and _np.asarray(_sel, dtype=bool).any()
            _sp = _QPP2()
            try:
                if _has_sel:
                    _selb = _np.asarray(_sel, dtype=bool)
                    from skimage import measure as _skm3
                    for _c in _skm3.find_contours(_selb.astype(float), 0.5):
                        _sp.moveTo(float(_c[0, 1]), float(_c[0, 0]))
                        for _k in range(1, len(_c)):
                            _sp.lineTo(float(_c[_k, 1]), float(_c[_k, 0]))
                        _sp.closeSubpath()
            except Exception as _se:
                print(f"[nuc-edit] selection contour skipped: {_se}", flush=True)
            _nuc_sel_item.setPath(_sp)
            _nuc_sel_item.setVisible(bool(_has_sel))

        def _resync_after_nuc_edit():
            """Rebuild the nucleus overlay (auto + cyan manual), relabel the Raman
            points against the edited mask, and redraw the selection."""
            _state["acquired_points_disp"] = None
            if _state.get("nucleus_mask") is not None:
                _show_nucleus_overlay(_state["nucleus_mask"])
            _apply_layer_display()      # also calls _refresh_nucleus_points()
            _draw_nuc_selection()

        def _select_nucleus_at(x, y):
            _nm = _state.get("nucleus_mask")
            if _nm is None:
                _state["nucleus_sel_mask"] = None
                _draw_nuc_selection()
                _log("No nuclei yet — segment or Draw new first.")
                return
            _comp = _nue.component_at(_nm, x, y)
            if _comp.any():
                _state["nucleus_sel_mask"] = _comp
                _draw_nuc_selection()
                _log("Selected a nucleus. Redraw or Delete it "
                     "(a single click never deletes).")
            else:
                _state["nucleus_sel_mask"] = None
                _draw_nuc_selection()
                _log("No nucleus there — click on a nucleus to select it.")

        def _commit_nuc_draw(dx=None, dy=None):
            _verts = list(_region_inprog["verts"])
            if dx is not None and _verts:
                _lx, _ly = _verts[-1]
                if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                    _verts = _verts[:-1]      # drop the double-click's extra vertex
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _state["nuc_draw_active"] = False
            if len(_verts) < 3:
                _log("A nucleus outline needs at least 3 points "
                     "(double-click to close).")
                return
            _shp = _nuc_mask_shape()
            if _shp is None:
                _log("Load a BF image first."); return
            _poly = _nue.rasterize_polygon(_verts, _shp)
            if not _poly.any():
                _log("Drawn nucleus was empty (outside image?)."); return
            _redraw = _state.get("nuc_draw_purpose") == "redraw"
            if _redraw:      # remove the selected component first
                _sel = _state.get("nucleus_sel_mask")
                if _sel is not None:
                    _selb = _np.asarray(_sel, dtype=bool)
                    _nm0 = _state.get("nucleus_mask")
                    if _nm0 is not None:
                        _nm0 = _np.asarray(_nm0, dtype=bool).copy()
                        _nm0[_selb] = False
                        _state["nucleus_mask"] = _nm0
                    _mm0 = _nuc_manual_store()
                    if _mm0 is not None:
                        _mm0[_selb] = False
                _state["nucleus_sel_mask"] = None
            _nm = _state.get("nucleus_mask")
            _nm = (_np.zeros(_shp, dtype=bool) if _nm is None
                   else _np.asarray(_nm, dtype=bool).copy())
            _nm[_poly] = True
            _state["nucleus_mask"] = _nm
            _mm = _nuc_manual_store()
            _mm[_poly] = True
            _log("Redrew the selected nucleus (now manual)." if _redraw
                 else "Added a manual nucleus.")
            _resync_after_nuc_edit()

        def _start_nuc_draw(purpose):
            if purpose == "redraw" and _state.get("nucleus_sel_mask") is None:
                _log("Select a nucleus first, then Redraw."); return
            if _nuc_mask_shape() is None:
                _log("Load a BF image first."); return
            _state["nucleus_edit_mode"] = True
            chk_nuc_edit.setChecked(True)
            _state["nuc_draw_active"] = True
            _state["nuc_draw_purpose"] = purpose
            _region_inprog["verts"] = []
            _redraw_region_inprog()
            _log("Click to add nucleus outline points; double-click to close.")

        def _on_delete_nucleus():
            _sel = _state.get("nucleus_sel_mask")
            if _sel is None or not _np.asarray(_sel, dtype=bool).any():
                _log("Select a nucleus first (click it in edit mode), then Delete.")
                return
            _selb = _np.asarray(_sel, dtype=bool)
            _nm = _state.get("nucleus_mask")
            if _nm is not None:
                _nm = _np.asarray(_nm, dtype=bool).copy()
                _nm[_selb] = False
                _state["nucleus_mask"] = _nm
            _mm = _nuc_manual_store()
            if _mm is not None:
                _mm[_selb] = False
            _state["nucleus_sel_mask"] = None
            _resync_after_nuc_edit()
            _log("Deleted the selected nucleus.")

        chk_cell_edit = QCheckBox("Edit cells (click to select)")
        chk_cell_edit.setToolTip(
            "When ON, click a cell to select it (highlighted white), then use "
            "Redraw or Delete. Draw new adds a cell. A single click never "
            "deletes.")

        def _toggle_cell_edit(on):
            _state["cell_edit_mode"] = bool(on)
            if on:
                for _m in (chk_exclude_mode, chk_region_mode, chk_include_mode,
                           chk_blank_mode, chk_nuc_edit):
                    try:
                        _m.setChecked(False)
                    except Exception:
                        pass
            else:
                _state["cell_draw_active"] = False
                _state["cell_edit_selected"] = None
                _region_inprog["verts"] = []
                _redraw_region_inprog()
                _draw_cell_selection()
        chk_cell_edit.toggled.connect(_toggle_cell_edit)
        _ld_l.addWidget(chk_cell_edit)

        _cell_btn_row = QWidget(); _cbh = QHBoxLayout(_cell_btn_row)
        _cbh.setContentsMargins(24, 0, 0, 6); _cbh.setSpacing(4)
        _btn_draw_cell = QPushButton("Draw new")
        _btn_redraw_cell = QPushButton("Redraw selected")
        _btn_delete_cell = QPushButton("Delete selected")
        _btn_draw_cell.clicked.connect(lambda: _start_cell_draw("new"))
        _btn_redraw_cell.clicked.connect(lambda: _start_cell_draw("redraw"))
        _btn_delete_cell.clicked.connect(_on_delete_cell)
        for _b in (_btn_draw_cell, _btn_redraw_cell, _btn_delete_cell):
            _cbh.addWidget(_b)
        _ld_l.addWidget(_cell_btn_row)

        # --- Scale bar (movable, physical size) -------------------------------
        import scale_bar as _sb
        _state.setdefault("scale_bar", _sb.default_settings())

        def _refresh_scale_bar():
            sb = _state.get("scale_bar") or _sb.default_settings()
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            _px = pxsz_spin.value() if pxsz_spin.value() > 0 else 0.0
            _Lfull = _sb.bar_length_px(sb.get("length_um", 50.0), _px)
            if not (bool(sb.get("visible")) and _Lfull > 0):
                _scalebar_roi.setVisible(False)
                _scalebar_text.setVisible(False)
                return
            _pos = sb.get("pos")
            if _pos is None and _state.get("bf_img") is not None:
                _h, _w = _state["bf_img"].shape[:2]
                _pos = [float(_w) * 0.5, float(_h) * 0.5]   # image centre
                _state["scale_bar"]["pos"] = _pos
            if _pos is None:
                _pos = [0.0, 0.0]
            _dx, _dy = _pos[0] / fac, _pos[1] / fac
            _Ldisp = _Lfull / fac
            _scalebar_roi.blockSignals(True)
            _scalebar_roi.setSize([_Ldisp, 0.0])
            _scalebar_roi.setPos([_dx, _dy])
            _scalebar_roi.setAngle(float(sb.get("angle", 0.0)))
            _scalebar_roi.blockSignals(False)
            _sbpen = _pg_setup.mkPen((255, 255, 255),
                                     width=int(sb.get("thickness", 6)))
            try:
                _sbpen.setCosmetic(True)   # constant on-screen thickness at any zoom
            except Exception:
                pass
            _scalebar_roi.setPen(_sbpen)
            _scalebar_roi.setVisible(True)
            from qtpy.QtGui import QFont as _QFont_sb
            _fnt = _QFont_sb(); _fnt.setPointSize(int(sb.get("font_size", 12)))
            _scalebar_text.setFont(_fnt)
            _scalebar_text.setText(f"{sb.get('length_um', 50.0):g} µm")
            _scalebar_text.setVisible(True)   # visible BEFORE placing: TextItem's
            _place_scalebar_text(_Ldisp)      # updateTransform no-ops while hidden

        def _place_scalebar_text(_Ldisp):
            """Put the label at the bar's (rotated) midpoint and align its orientation to
            the bar. Uses TextItem.rotateAxis (aligns to the bar's data-space direction
            vector) rather than setAngle, so the label tracks the bar's ON-SCREEN
            direction exactly — robust to the view's Y/X inversion and non-square aspect,
            where a bare setAngle(angle) would counter-rotate or skew."""
            from qtpy.QtCore import QPointF as _QPt_txt
            try:
                _L = float(_Ldisp)
                _p0 = _scalebar_roi.mapToParent(_QPt_txt(0.0, 0.0))
                _p1 = _scalebar_roi.mapToParent(_QPt_txt(_L, 0.0))
                _mid = _scalebar_roi.mapToParent(_QPt_txt(_L / 2.0, 0.0))
                _scalebar_text.setPos(float(_mid.x()), float(_mid.y()))
                _scalebar_text.rotateAxis = _pg_setup.Point(
                    float(_p1.x() - _p0.x()), float(_p1.y() - _p0.y()))
                _scalebar_text.setAngle(0.0)   # forces updateTransform -> align to axis
            except Exception:
                pass

        def _on_scalebar_moved():
            fac = (_state.get("stitch") or {}).get("overview_factor", 1) or 1
            _p = _scalebar_roi.pos()
            _sbst = _state.setdefault("scale_bar", _sb.default_settings())
            _sbst_pos = [float(_p.x()) * fac, float(_p.y()) * fac]
            _sbst["pos"] = _sbst_pos
            try:
                _sbst["angle"] = float(_scalebar_roi.angle())
            except Exception:
                pass
            try:
                _place_scalebar_text(float(_scalebar_roi.size()[0]))
            except Exception:
                pass
        _scalebar_roi.sigRegionChanged.connect(_on_scalebar_moved)
        pxsz_spin.valueChanged.connect(lambda *_a: _refresh_scale_bar())

        from qtpy.QtWidgets import (QSpinBox as _QSpin_sb, QFormLayout as _QForm_sb)
        _sb_row = QWidget(); _sbv = QVBoxLayout(_sb_row)
        _sbv.setContentsMargins(0, 0, 0, 0); _sbv.setSpacing(2)
        _chk_scalebar = QCheckBox("Scale bar")
        _chk_scalebar.setChecked(bool(_state["scale_bar"]["visible"]))   # off by default
        _chk_scalebar.setToolTip("Draggable, rotatable bar of a known physical size "
                                 "(needs the pixel size set). Drag the body to move, "
                                 "the end handle to rotate.")
        _sbv.addWidget(_chk_scalebar)
        # Controls stacked under the toggle (spelled-out, aligned labels).
        _sb_form_w = QWidget(); _sb_form = _QForm_sb(_sb_form_w)
        _sb_form.setContentsMargins(20, 0, 0, 0); _sb_form.setSpacing(3)
        _sb_um = QDoubleSpinBox()
        _sb_um.setRange(0.1, 100000.0); _sb_um.setDecimals(1)
        _sb_um.setValue(float(_state["scale_bar"]["length_um"]))
        _sb_um.setSuffix(" µm"); _sb_um.setKeyboardTracking(False)
        _sb_um.setFixedWidth(100)
        _sb_thick = _QSpin_sb()
        _sb_thick.setRange(1, 40)
        _sb_thick.setValue(int(_state["scale_bar"].get("thickness", 6)))
        _sb_thick.setSuffix(" px"); _sb_thick.setKeyboardTracking(False)
        _sb_thick.setToolTip("Scale-bar line thickness (screen pixels)")
        _sb_thick.setFixedWidth(100)
        _sb_font = _QSpin_sb()
        _sb_font.setRange(4, 96)
        _sb_font.setValue(int(_state["scale_bar"].get("font_size", 12)))
        _sb_font.setSuffix(" pt"); _sb_font.setKeyboardTracking(False)
        _sb_font.setToolTip("Scale-bar label font size")
        _sb_font.setFixedWidth(100)
        _sb_form.addRow("Length", _sb_um)
        _sb_form.addRow("Thickness", _sb_thick)
        _sb_form.addRow("Font", _sb_font)
        _sbv.addWidget(_sb_form_w)

        def _on_sb_vis(on):
            _state["scale_bar"]["visible"] = bool(on)
            _refresh_scale_bar()

        def _on_sb_len(v):
            _state["scale_bar"]["length_um"] = float(v)
            _refresh_scale_bar()

        def _on_sb_thick(v):
            _state["scale_bar"]["thickness"] = int(v)
            _refresh_scale_bar()

        def _on_sb_font(v):
            _state["scale_bar"]["font_size"] = int(v)
            _refresh_scale_bar()
        _chk_scalebar.toggled.connect(_on_sb_vis)
        _sb_um.valueChanged.connect(_on_sb_len)
        _sb_thick.valueChanged.connect(_on_sb_thick)
        _sb_font.valueChanged.connect(_on_sb_font)
        _ld_l.addWidget(_sb_row)
        _refresh_scale_bar()
        _mk_row(_ld_l, "cell_outlines", "Cell outlines", chk_show_outlines,
                [_ctl_lbl("op"), _mk_slider("cell_outlines", "opacity", 0, 100, 0.01),
                 _ctl_lbl("thick"), _mk_slider("cell_outlines", "thickness", 1, 24, 0.5),
                 _mk_color_btn("cell_outlines", "color")])
        _mk_row(_ld_l, "cell_centroids", "Centroids", None,
                [_ctl_lbl("op"), _mk_slider("cell_centroids", "opacity", 0, 100, 0.01),
                 _ctl_lbl("size"), _mk_slider("cell_centroids", "size", 1, 40, 1),
                 _mk_color_btn("cell_centroids", "color")])
        _ld_l.addWidget(QLabel("<b>Nuclei</b>"))
        _mk_row(_ld_l, "nucleus_overlay", "Nucleus (outline+fill)", chk_show_nuclei,
                [_ctl_lbl("op"), _mk_slider("nucleus_overlay", "opacity", 0, 100, 0.01),
                 _ctl_lbl("thick"), _mk_slider("nucleus_overlay", "thickness", 1, 24, 0.5),
                 _mk_color_btn("nucleus_overlay", "color")])
        _mk_row(_ld_l, "raman_points", "Raman points", chk_show_nuc_points,
                [_ctl_lbl("size"), _mk_slider("raman_points", "size", 1, 40, 1),
                 _mk_color_btn("raman_points", "color_nuclear"),
                 _mk_color_btn("raman_points", "color_cytoplasm")])
        # Manual nucleus editing (sub-project C part 2): mirrors the cell editor.
        chk_nuc_edit = QCheckBox("Edit nuclei (click to select)")
        chk_nuc_edit.setToolTip(
            "When ON, click a nucleus to select it (highlighted white), then use "
            "Redraw or Delete. Draw new adds a nucleus (cyan = hand-drawn). A "
            "single click never deletes.")

        def _toggle_nuc_edit(on):
            _state["nucleus_edit_mode"] = bool(on)
            if on:
                for _m in (chk_exclude_mode, chk_region_mode, chk_include_mode,
                           chk_blank_mode, chk_cell_edit):
                    try:
                        _m.setChecked(False)
                    except Exception:
                        pass
            else:
                _state["nuc_draw_active"] = False
                _state["nucleus_sel_mask"] = None
                _region_inprog["verts"] = []
                _redraw_region_inprog()
                _draw_nuc_selection()
        chk_nuc_edit.toggled.connect(_toggle_nuc_edit)
        _ld_l.addWidget(chk_nuc_edit)

        _nuc_btn_row = QWidget(); _nbh = QHBoxLayout(_nuc_btn_row)
        _nbh.setContentsMargins(24, 0, 0, 6); _nbh.setSpacing(4)
        _btn_draw_nuc = QPushButton("Draw new")
        _btn_redraw_nuc = QPushButton("Redraw selected")
        _btn_delete_nuc = QPushButton("Delete selected")
        _btn_draw_nuc.clicked.connect(lambda: _start_nuc_draw("new"))
        _btn_redraw_nuc.clicked.connect(lambda: _start_nuc_draw("redraw"))
        _btn_delete_nuc.clicked.connect(_on_delete_nucleus)
        for _b in (_btn_draw_nuc, _btn_redraw_nuc, _btn_delete_nuc):
            _nbh.addWidget(_b)
        _ld_l.addWidget(_nuc_btn_row)
        # Place the panel ABOVE the Status/log section (insert before its header).
        _ld_idx = left_layout.indexOf(lbl_status_hdr)
        if _ld_idx >= 0:
            left_layout.insertWidget(_ld_idx, grp_ld)
        else:
            left_layout.addWidget(grp_ld)
        _apply_layer_display()

        def _apply_scan_from_path(path):
            """Classify + render coverage for the scan file at `path`. Shared by
            the 'Load Raman scan file' button and session-load. Returns True on
            success. The file is the full WITec spectra export (all per-cell
            Raman data); we read only its header here to learn which cells were
            measured, but the whole file is what gets saved into a session."""
            import csv as _csv, os as _os, re as _re

            labels = _state.get("labels")
            plp = _state.get("point_list_path")
            if labels is None or not plp or not _os.path.exists(plp):
                _log("ERROR: load a session (or run the pipeline) first — the "
                     "coverage view needs the cell outlines + point list to "
                     "compare against.", color="red")
                return False

            # Measured cell IDs come from the spectra file's HEADER row only
            # (columns like 'cell_2671--Spectrum--…'); the spectra themselves
            # are not loaded, so even a huge file is read instantly.
            try:
                with open(path) as f:
                    header = f.readline()
            except Exception as exc:
                _log(f"ERROR reading scan file: {exc}", color="red")
                return False
            measured = set()
            for tok in header.split(","):
                m = _re.search(r"cell[_]?0*(\d+)", tok)
                if m:
                    measured.add(int(m.group(1)))
            if not measured:
                _log("ERROR: no 'cell_<id>' columns found — is this a WITec "
                     "spectra export?", color="red")
                return False

            target = set()
            with open(plp) as f:
                for row in _csv.reader(f):
                    if row:
                        m = _re.match(r"\s*cell[_]?0*(\d+)", row[0])
                        if m:
                            target.add(int(m.group(1)))

            present = {int(v) for v in _np.unique(labels) if v != 0}

            # Mismatch guard: measured IDs should mostly exist in this session.
            hit = len(measured & present)
            if hit / max(len(measured), 1) < 0.2:
                _log(f"WARNING: only {hit}/{len(measured)} of the scan's cell "
                     "IDs match this session — wrong scan file, or a different "
                     "segmentation run? Showing what matched.", color="orange")

            _state["measured_ids"] = measured
            _state["scan_path"] = path

            _show_coverage_image(labels, measured, target, present)
            _apply_layer_display()   # show the vector status fills per the toggle
            # The colored fills replace the plain target dots while reviewing.
            _cells_item.setVisible(False)
            _blanks_item.setVisible(False)

            _refresh_cov_counts()   # tally from _cov_args, minus excluded cells
            _n_target = len(target); _n_done = len(measured & target)
            _pct = (100.0 * _n_done / _n_target) if _n_target else 0.0
            _log(f"Loaded scan: {_os.path.basename(path)} — "
                 f"{_n_done}/{_n_target} targets measured ({_pct:.0f}%).")
            return True

        def _load_scan_file():
            labels = _state.get("labels")
            plp = _state.get("point_list_path")
            if labels is None or not plp:
                _log("ERROR: load a session (or run the pipeline) first — the "
                     "coverage view needs the cell outlines + point list.",
                     color="red")
                return
            import os as _os
            path, _ = QFileDialog.getOpenFileName(
                central, "Load Raman scan file", _sessions_dir(),
                "Scan / spectra (*.csv *.txt);;All files (*)"
            )
            if path:
                _apply_scan_from_path(path)

        def _export_remaining():
            import csv as _csv, os as _os, re as _re
            measured = _state.get("measured_ids")
            plp = _state.get("point_list_path")
            if not measured or not plp or not _os.path.exists(plp):
                _log("ERROR: load a scan file first.", color="red")
                return
            path, _ = QFileDialog.getSaveFileName(
                central, "Export remaining targets",
                _os.path.join(_sessions_dir(), "remaining_point_list.csv"),
                "CSV files (*.csv)"
            )
            if not path:
                return
            if not path.lower().endswith(".csv"):
                path += ".csv"
            kept = 0
            try:
                with open(plp) as fin, open(path, "w", newline="") as fout:
                    for row in _csv.reader(fin):
                        if not row:
                            continue
                        m = _re.match(r"\s*cell[_]?0*(\d+)", row[0])
                        if m and int(m.group(1)) in measured:
                            continue   # already measured → drop from remaining
                        fout.write(",".join(row) + "\n")
                        kept += 1
            except Exception as exc:
                _log(f"ERROR exporting remaining: {exc}", color="red")
                return
            _log(f"✓ Exported {kept} remaining points → {_os.path.basename(path)}")

        btn_load_scan.clicked.connect(_load_scan_file)
        btn_export_remaining.clicked.connect(_export_remaining)

        # Built as a standalone panel (config + image). It is NOT docked —
        # _switch_to_targeting_setup swaps it into the window's central area so
        # it fills the whole window with the config flush at the left edge.
        _targeting_setup_windows.append((central, plot))
        return central

    def _open_explore_window():
        """Explore mode (standalone full-window panel): browse the targeted
        Raman data collected for the loaded session. Mirrors Setup's analysis
        features — Selected-Cell Spectra + Two-Band Scatter — but sourced from
        the Targeting Setup session + scan. Click a measured cell (or a scatter
        point) to see its preprocessed spectrum. (Gating/grouping: future.)"""
        if _explore_windows:
            return _explore_windows[0]

        from qtpy.QtCore import Qt, QRectF
        from qtpy.QtWidgets import (
            QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
            QSplitter, QSizePolicy, QDoubleSpinBox, QGroupBox, QScrollArea,
            QComboBox, QLineEdit, QCheckBox,
        )
        import pyqtgraph as _pg
        import numpy as _np

        def _get_cmap(name):
            import matplotlib
            try:
                return matplotlib.colormaps[name]          # mpl ≥ 3.5
            except Exception:
                import matplotlib.cm as _cm
                return _cm.get_cmap(name)

        def _get_pg_cmap(name):
            try:
                return _pg.colormap.get(name, source='matplotlib')
            except Exception:
                try:
                    return _pg.colormap.getFromMatplotlib(name)
                except Exception:
                    return _pg.colormap.get('viridis')

        def _row(*widgets):
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
            for x in widgets:
                h.addWidget(x)
            return w

        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter)

        # ---- LEFT: BF + measured-cell FILLS (clickable) --------------------
        bf_plot = _pg.PlotWidget()
        bf_plot.setBackground('w')
        bf_plot.setAspectLocked(True)
        bf_plot.invertY(True)
        bf_plot.hideAxis('left'); bf_plot.hideAxis('bottom')
        bf_plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        from qtpy.QtCore import QTimer as _QT_ex

        def _apply_explore_orient():
            """Mirror the Explore BF view to match Targeting Setup's Mirror H /
            Flip V / Rotate (stored in the shared _state) so the BF looks the same
            across windows. Baseline invertY=True (image origin top-left).

            Always re-applies (resetTransform + rotate) so the rotation is re-anchored
            on the CURRENT viewport — a genuine resize (e.g. the heatmap colorbar
            appearing) must re-anchor, or the rotation is left about the old centre and
            the image looks rotated. The shake from many settle-resize fires is handled
            NOT by skipping (which broke resize re-anchoring) but by DEBOUNCING the
            resize trigger below into a single apply."""
            _st = _targeting_shared.get("state") or {}
            _s = (bool(_st.get("view_flip_h")), bool(_st.get("view_flip_v")),
                  int(_st.get("view_rot") or 0) % 360)
            try:
                _vb = bf_plot.getViewBox()
                _vb.invertX(_s[0]); _vb.invertY(not _s[1])
                bf_plot.resetTransform()
                if _s[2]:
                    bf_plot.rotate(_s[2])
            except Exception:
                pass
        try:
            from qtpy.QtWidgets import QGraphicsView as _QGV_ex
            bf_plot.setTransformationAnchor(
                _QGV_ex.ViewportAnchor.AnchorViewCenter)
        except Exception:
            pass
        # Debounce: re-apply the orientation ONCE ~30 ms after the last resize event,
        # so a settle burst coalesces into a single apply (no shake) while a real
        # resize (heatmap colorbar toggled on/off, window resize) still re-anchors the
        # rotation. Replaces the earlier skip-if-unchanged guard, which left the
        # rotation stale after a resize (the "rotates when the heatmap is on" bug).
        _ex_orient_timer = _QT_ex(); _ex_orient_timer.setSingleShot(True)
        _ex_orient_timer.setInterval(30)
        _ex_orient_timer.timeout.connect(_apply_explore_orient)
        bf_plot.getViewBox().sigResized.connect(lambda *a: _ex_orient_timer.start())
        _targeting_shared["reapply_explore_orient"] = _apply_explore_orient

        _ex_bf = _pg.ImageItem(axisOrder='row-major', autoDownsample=True)
        bf_plot.addItem(_ex_bf)
        # Measured cells are shown as FILLED footprints (RGBA built from the
        # label mask), like the Targeting Setup coverage view — not dots. Fills
        # scale naturally with zoom (they're an image). autoDownsample MUST stay
        # False: these overlays are drawn at OVERVIEW resolution and mapped onto
        # the full-res box via setRect (see _redraw_bf_fills), so pyqtgraph never
        # re-downsamples a gigapixel RGBA on every zoom frame (which is what made
        # the overlay sluggish once per-cell readouts populated the fills).
        _ex_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        _ex_cov.setZValue(5)
        bf_plot.addItem(_ex_cov)
        # Cyan MEMBRANE OUTLINE of the currently selected / gated cell(s) —
        # an RGBA overlay tracing each selected label's boundary (not a ring).
        # Also overview-resolution + setRect; autoDownsample stays False.
        _ex_sel_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        _ex_sel_cov.setZValue(8)
        bf_plot.addItem(_ex_sel_cov)
        # Blank/background target spots (orange squares), shown after an export so
        # the user can see where the cell-free background points landed.
        _ex_blanks = _pg.ScatterPlotItem(
            pen=_pg.mkPen('black', width=1), brush=_pg.mkBrush(255, 140, 0),
            size=11, symbol='s', pxMode=True)
        _ex_blanks.setZValue(9)
        bf_plot.addItem(_ex_blanks)

        # ---- COLORBAR (pyqtgraph ColorBarItem), shown only in heatmap mode --
        cbar_widget = _pg.GraphicsLayoutWidget()
        cbar_widget.setBackground('w')
        cbar_widget.setMinimumWidth(150); cbar_widget.setMaximumWidth(180)
        cbar_widget.setMaximumHeight(460)      # don't fill the whole window
        _cbar_label = "Mean Intensity in Band A (a.u.)"
        try:
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), colorMap=_get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        except TypeError:
            # Older pyqtgraph uses `cmap=` instead of `colorMap=`.
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), cmap=_get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        cbar_widget.addItem(_cbar)
        # Wrap with vertical spacers so the (capped-height) colorbar sits
        # centered rather than stretching the full window height.
        cbar_container = QWidget()
        _cbar_lay = QVBoxLayout(cbar_container)
        _cbar_lay.setContentsMargins(0, 0, 0, 0)
        _cbar_lay.addStretch(1)
        _cbar_lay.addWidget(cbar_widget)
        _cbar_lay.addStretch(1)
        cbar_container.setVisible(False)

        # ---- RIGHT: controls + spectra + scatter ---------------------------
        # The two plots stretch to share the available height (and shrink on a
        # short window) so the whole column fits without a scroll bar.
        right = QWidget()
        right.setMinimumWidth(480); right.setMaximumWidth(900)
        right_l = QVBoxLayout(right)

        hdr = QLabel("Explore — targeted Raman")
        hdr.setStyleSheet("font-weight: bold;")
        right_l.addWidget(hdr)
        btn_build = QPushButton("Refresh from current scan")
        right_l.addWidget(btn_build)
        lbl_status = QLabel("Load a session + Raman scan in Targeting Setup, "
                            "then click Build.")
        lbl_status.setWordWrap(True); lbl_status.setStyleSheet("color: gray;")

        # Heatmap toggle + colormap dropdown (color cells by Band A intensity).
        btn_heatmap = QPushButton("Heatmap: Band A")
        btn_heatmap.setCheckable(True)
        btn_heatmap.setToolTip("Color the cells on the BF by their Band A "
                               "intensity (a heat map), with a colorbar.")
        cmap_combo = QComboBox()
        for _cn in ("magma", "inferno", "viridis", "plasma",
                    "cividis", "turbo", "gray"):
            cmap_combo.addItem(_cn)

        def _on_heatmap_toggle(_=None):
            _heat["on"] = btn_heatmap.isChecked()
            cbar_container.setVisible(_heat["on"])
            _redraw_bf_fills()

        def _on_cmap_changed(_=None):
            _heat["name"] = cmap_combo.currentText()
            if _heat["on"]:
                _redraw_bf_fills()

        btn_heatmap.toggled.connect(_on_heatmap_toggle)
        cmap_combo.currentTextChanged.connect(_on_cmap_changed)

        _hdr_row = QWidget()
        _hdr_row_l = QHBoxLayout(_hdr_row)
        _hdr_row_l.setContentsMargins(0, 0, 0, 0)
        _hdr_row_l.addWidget(lbl_status, 1)
        _hdr_row_l.addWidget(btn_heatmap)
        _hdr_row_l.addWidget(cmap_combo)
        right_l.addWidget(_hdr_row)

        # Toggle for the spectral viewer. Default ON — it auto-opens whenever there
        # is Raman data (see _set_mode_raman); unticking collapses just the spectrum
        # plot without leaving Raman mode. Defaults open each session (state not
        # persisted).
        chk_show_spec = QCheckBox("Show spectral viewer")
        chk_show_spec.setChecked(True)
        chk_show_spec.setToolTip("Show the selected-cell Raman spectrum plot. "
                                 "Auto-opens whenever Raman data is loaded.")
        # Background-subtraction toggle + session counters, on the same row, to the
        # right of "Show spectral viewer".
        chk_subtract_bg = QCheckBox("Subtract background (blanks)")
        chk_subtract_bg.setToolTip(
            "Subtract the mean of the collected blank spectra from every cell "
            "(measured-background removal) across the whole analysis.")
        chk_subtract_bg.blockSignals(True)
        chk_subtract_bg.setChecked(
            bool((_targeting_shared.get("state") or {}).get("subtract_background")))
        chk_subtract_bg.blockSignals(False)
        lbl_counts = QLabel(""); lbl_counts.setStyleSheet("color:#555;")

        def _update_counts():
            """Live 'Cells imaged: N · Cell spectra: M' from the band results (blanks
            excluded from the spectra count, per the design)."""
            st = _targeting_shared.get("state") or {}
            _br = st.get("band_results")
            if _br is None:
                lbl_counts.setText(""); return
            _nc = int(_np.asarray(getattr(_br, "cell_ids", [])).size)
            _ps = getattr(_br, "point_spectra", None) or {}
            _ns = sum(len(_subs) for (_k, _cid), _subs in _ps.items() if _k == "cell")
            lbl_counts.setText(f"Cells imaged: {_nc} · Cell spectra: {_ns}")

        def _on_subtract_bg(_checked):
            st = _targeting_shared.get("state") or {}
            if _checked:
                import background as _bgm
                _br = st.get("band_results")
                _mb = (_bgm.mean_blank_spectrum(getattr(_br, "point_spectra", None))
                       if _br is not None else None)
                if _mb is None:                    # nothing to subtract → revert + tell
                    chk_subtract_bg.blockSignals(True)
                    chk_subtract_bg.setChecked(False)
                    chk_subtract_bg.blockSignals(False)
                    lbl_status.setText("No blanks collected yet — acquire blank points "
                                       "to enable background subtraction.")
                    lbl_status.setStyleSheet("color:#b00;")
                    return
            st["subtract_background"] = bool(_checked)
            _build_from_band_results()             # rebuild so all analysis reflects it
        chk_subtract_bg.toggled.connect(_on_subtract_bg)

        from qtpy.QtWidgets import QHBoxLayout as _QHB_sv, QWidget as _QW_sv
        _sv_row = _QW_sv(); _sv_l = _QHB_sv(_sv_row)
        _sv_l.setContentsMargins(0, 0, 0, 0)
        _sv_l.addWidget(chk_show_spec); _sv_l.addWidget(chk_subtract_bg)
        _sv_l.addStretch(1); _sv_l.addWidget(lbl_counts)
        right_l.addWidget(_sv_row)
        _update_counts()
        spec_lbl = QLabel("Selected-Cell Spectra")
        right_l.addWidget(spec_lbl)
        spec_plot = _pg.PlotWidget()
        spec_plot.setBackground('w')
        spec_plot.showGrid(x=True, y=True, alpha=0.3)
        spec_plot.setLabel('bottom', "Raman Shift (rel. cm⁻¹)")
        spec_plot.setLabel('left', "Intensity (L2-Norm a.u.)")
        spec_plot.setMinimumHeight(130)        # can shrink; stretches to fit
        # Lock the spectrum view: no mouse pan/zoom (the band windows below are
        # still draggable — they're separate items with their own handling).
        spec_plot.getViewBox().setMouseEnabled(x=False, y=False)
        spec_plot.getViewBox().setMenuEnabled(False)
        _spec_curve = spec_plot.plot([], [], pen=_pg.mkPen((30, 30, 30), width=2))
        _spec_curve.setZValue(10)         # per-cell mean stays on top of the overlay
        _pt_curves = []                   # per-point overlay pool (banded data only)

        def _clear_pt_overlay():
            """Remove the per-point overlay curves from spec_plot. Called wherever
            the spectrum is blanked so the faint traces never linger after a rebuild
            / gate / axis change (they otherwise self-heal only on the next click)."""
            for _cv in _pt_curves:
                spec_plot.removeItem(_cv)
            _pt_curves.clear()
        _regA = _pg.LinearRegionItem(brush=(255, 165, 0, 45), movable=True)
        _regB = _pg.LinearRegionItem(brush=(90, 150, 255, 45), movable=True)
        _regA.setZValue(-5); _regB.setZValue(-5)
        spec_plot.addItem(_regA); spec_plot.addItem(_regB)
        right_l.addWidget(spec_plot, 2)        # stretch: shares height

        def _on_toggle_spec_viewer(_checked):
            # Only meaningful in Raman mode (in cells mode the label/plot and this
            # checkbox are hidden anyway). Collapse/expand just the spectrum viewer.
            spec_lbl.setVisible(bool(_checked))
            spec_plot.setVisible(bool(_checked))
        chk_show_spec.toggled.connect(_on_toggle_spec_viewer)

        sA_c = QDoubleSpinBox(); sA_c.setRange(0, 5000); sA_c.setDecimals(0); sA_c.setValue(1440)
        sA_w = QDoubleSpinBox(); sA_w.setRange(1, 1000); sA_w.setDecimals(0); sA_w.setValue(50)
        sB_c = QDoubleSpinBox(); sB_c.setRange(0, 5000); sB_c.setDecimals(0); sB_c.setValue(2900)
        sB_w = QDoubleSpinBox(); sB_w.setRange(1, 1000); sB_w.setDecimals(0); sB_w.setValue(50)
        bands_box = QGroupBox("Bands (cm⁻¹)")
        bands_l = QVBoxLayout(bands_box)
        bands_l.addWidget(_row(QLabel("Band A:  center"), sA_c, QLabel("±"), sA_w))
        bands_l.addWidget(_row(QLabel("Band B:  center"), sB_c, QLabel("±"), sB_w))
        right_l.addWidget(bands_box)

        scat_lbl = QLabel("Two-Band Scatter")
        right_l.addWidget(scat_lbl)
        scat_plot = _pg.PlotWidget()
        scat_plot.setBackground('w')
        scat_plot.showGrid(x=True, y=True, alpha=0.3)
        # Disable pyqtgraph's default right-click menu (View All / Export / …) —
        # it was overlapping our axis-metric menu and garbling its text. Pan/zoom
        # still works; our axis menu is shown from the scene-click handler.
        scat_plot.getPlotItem().setMenuEnabled(False)
        scat_plot.setMinimumHeight(170)        # can shrink; stretches to fit
        scat_plot.setLabel('bottom', "Mean Intensity in Band A")
        scat_plot.setLabel('left', "Mean Intensity in Band B")
        _scat = _pg.ScatterPlotItem(
            size=8, pxMode=True, pen=_pg.mkPen((60, 60, 60), width=0.5),
            brush=_pg.mkBrush(90, 90, 90, 170), antialias=False)
        # antialias=False on the ~2000-point cloud: the small dots look the same but
        # the per-frame paint is cheaper, so pan/zoom stays smooth at 2k cells (line
        # plots keep the global antialias=True). See _point_brushes for the bigger win.
        scat_plot.addItem(_scat)
        _hist = _pg.BarGraphItem(x=[], height=[], width=0)   # vertical: count on Y
        scat_plot.addItem(_hist)
        # Horizontal bars for x = Cell Count (count on X, metric kept on Y). A
        # SEPARATE item because BarGraphItem is finicky switching orientation via
        # setOpts; we just toggle which one is visible (mirrors the napari-canvas
        # scatter's bars_v / bars_h pair).
        _hist_h = _pg.BarGraphItem(x0=[], x1=[], y=[], height=0)
        scat_plot.addItem(_hist_h)
        _hist.setVisible(False); _hist_h.setVisible(False)
        # Remembers how to fit the view for the current plot: which axis holds the
        # cell count and how tall the tallest bar is, so a Cell Count histogram
        # scales the count axis to the data instead of over-scaling (2.4k cells
        # shouldn't sit at the bottom of a 20k-tall axis). count_axis None → normal
        # scatter (generic autoRange). Populated by _recompute_scatter.
        _hist_fit = {"count_axis": None, "count_hi": 1.0, "m_lo": 0.0, "m_hi": 1.0}
        # Top layer: the selected / gated point(s), drawn above all others so a
        # selected cell's dot is never hidden behind the cloud.
        _scat_top = _pg.ScatterPlotItem(
            size=11, pxMode=True, pen=_pg.mkPen('black', width=0.5),
            brush=_pg.mkBrush(255, 0, 0, 255))
        _scat_top.setZValue(20)
        scat_plot.addItem(_scat_top)
        # Sliding FL threshold gate (cell mode): a draggable horizontal line that
        # splits cells into negative (≤ line) / positive (> line) by the Y value.
        _thr_line = _pg.InfiniteLine(
            angle=0, movable=True, pen=_pg.mkPen('orange', width=2),
            hoverPen=_pg.mkPen('red', width=3))
        _thr_line.setZValue(30)
        _thr_line.setVisible(False)
        scat_plot.addItem(_thr_line)
        right_l.addWidget(scat_plot, 3)        # stretch: scatter gets more height
        chk_log_fl = QCheckBox("Log fluorescence axis")
        chk_log_fl.setToolTip(
            "Show the fluorescence axis on a LOG scale (like flow cytometry), so a "
            "dim live population with a bright dead tail reads more clearly. "
            "Display + gate-line only — the underlying values are unchanged.")
        right_l.addWidget(chk_log_fl)

        def _fl_log_x():
            return chk_log_fl.isChecked() and _axis_state["x"] == "fluor"

        def _fl_log_y():
            return chk_log_fl.isChecked() and _axis_state["y"] == "fluor"

        # Gating + grouping (NovoCyte-style polygon gate on the scatter).
        btn_gate = QPushButton("Polygon Gate")
        btn_clear_gate = QPushButton("Clear Gate")
        from qtpy.QtWidgets import QLineEdit as _QLineEdit_g
        grp_name_edit = _QLineEdit_g(); grp_name_edit.setPlaceholderText("group name e.g. live")
        btn_name_group = QPushButton("Name this group")
        btn_reset_grp = QPushButton("Reset Groups")
        btn_clear_sel = QPushButton("Clear Selection")
        row_gate = _row(btn_gate, btn_clear_gate)
        row_grp = _row(grp_name_edit, btn_name_group)
        row_grp2 = _row(btn_reset_grp, btn_clear_sel)
        right_l.addWidget(row_gate)
        right_l.addWidget(row_grp)
        right_l.addWidget(row_grp2)

        # ---- FL gate (cell mode): slide the threshold to split neg / pos -----
        fl_box = QGroupBox("Fluorescence gate")
        fl_box_l = QVBoxLayout(fl_box)
        fl_combo = QComboBox()
        fl_box_l.addWidget(_row(QLabel("Channel:"), fl_combo))
        from qtpy.QtGui import QIntValidator as _QIntVal

        def _mk_limit(tip):
            # A QLineEdit (not a spinbox) so it can be genuinely EMPTY by default —
            # empty = no cap, shown as a faint "all" placeholder. (A QSpinBox can't
            # render blank; the stage-coordinate boxes use QLineEdit for the same
            # reason.)
            le = QLineEdit(); le.setMaximumWidth(56)
            le.setValidator(_QIntVal(0, 1000000, le))
            le.setPlaceholderText("all"); le.setToolTip(tip)
            return le

        def _limit_val(w):
            t = w.text().strip()
            try:
                return int(t) if t else 0            # empty → 0 → no cap
            except ValueError:
                return 0

        def _set_limit(w, n):
            try:
                n = int(n or 0)
            except (TypeError, ValueError):
                n = 0
            w.blockSignals(True)
            w.setText(str(n) if n > 0 else "")       # 0 → blank
            w.blockSignals(False)

        def _gate_row(lbl, name_w, excl_w, tgt_w, limit_w):
            w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(QLabel(lbl)); h.addWidget(name_w)
            h.addWidget(excl_w); h.addWidget(tgt_w)
            h.addWidget(QLabel("max")); h.addWidget(limit_w)
            h.addStretch(1)                          # trailing slack: widgets stay
            return w                                 # left-packed, never clip right
        neg_name_w = QLineEdit("negative"); neg_name_w.setMaximumWidth(84)
        neg_excl_w = QCheckBox("exclude"); neg_tgt_w = QCheckBox("target")
        neg_limit_w = _mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "LOWEST-FL cells (the most confident negatives).")
        pos_name_w = QLineEdit("positive"); pos_name_w.setMaximumWidth(84)
        pos_excl_w = QCheckBox("exclude"); pos_tgt_w = QCheckBox("target")
        pos_tgt_w.setChecked(True)
        pos_limit_w = _mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "HIGHEST-FL cells (the strongest positives).")
        fl_box_l.addWidget(_gate_row("≤ line:", neg_name_w, neg_excl_w,
                                     neg_tgt_w, neg_limit_w))
        fl_box_l.addWidget(_gate_row("> line:", pos_name_w, pos_excl_w,
                                     pos_tgt_w, pos_limit_w))
        chk_combine = QCheckBox("Combine gates into one file (labeled)")
        chk_combine.setToolTip(
            "Write BOTH targeted gates into a SINGLE WITec point list — each point "
            "name-prefixed by its group (e.g. ch0_positive_cell42) so you can "
            "capture and label both populations in one run. Off = one file per "
            "group.")
        chk_combine.setChecked(True)   # default: one combined, labeled file
        fl_box_l.addWidget(chk_combine)
        fl_count_lbl = QLabel("—")
        fl_box_l.addWidget(fl_count_lbl)
        lbl_export = QLabel("")
        lbl_export.setWordWrap(True)
        lbl_export.setStyleSheet("color: #555;")
        fl_box_l.addWidget(lbl_export)
        btn_export = QPushButton("Export WITec targets…")
        btn_export.setToolTip(
            "Write a WITec point list for the group(s) marked 'target', using the "
            "corner + stage calibration from Targeting Setup. Set a per-gate 'max' "
            "to export only the top-N by fluorescence; tick 'Combine' to put both "
            "gates in one labeled file.")
        fl_box_l.addWidget(btn_export)
        fl_box.setVisible(False)
        right_l.addWidget(fl_box)

        splitter.addWidget(bf_plot)
        splitter.addWidget(cbar_container)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([1300, 120, 820])

        # Click a filled cell on the BF to select it — hit-test the label mask
        # under the cursor (there are no dots to click anymore).
        def _on_bf_click(ev):
            if art["ids"] is None:
                return
            labels = (_targeting_shared.get("state") or {}).get("labels")
            if labels is None:
                return
            p = bf_plot.getViewBox().mapSceneToView(ev.scenePos())
            x = int(round(p.x())); y = int(round(p.y()))
            H, W = labels.shape[0], labels.shape[1]
            if 0 <= y < H and 0 <= x < W:
                cid = int(labels[y, x])
                if cid > 0 and cid in {int(c) for c in art["ids"]}:
                    _select_cell(cid)
            ev.accept()
        bf_plot.scene().sigMouseClicked.connect(_on_bf_click)

        # ---- data + interactions -------------------------------------------
        art = {"ids": None, "wn": None, "spectra": None, "xs": None, "ys": None,
               "area": None, "built_from": None,
               # per-point (banded multi-point) data; None in area-scan/cell modes
               "point_spectra": None, "gate_group": None}

        def _parse_scan(path):
            # REMOVE-LATER(2026-07-05, pilot area-scan pipeline superseded by banded
            # multi-point results → analysis_ingest): parses a whole-region WITec
            # area scan. unwire: readers are _build() (scan branch) and
            # _apply_scan_from_path/scan_path load; band results now take precedence
            # in _maybe_autobuild. Safe to remove once no session reanalyses the
            # pilot scan — delete _parse_scan, _build()'s scan branch, the scan_path
            # load action, and the scan_path session save/restore.
            """Return (ids, wavenumbers_cm⁻¹, spectra[N,n_wn]) from a WITec
            spectra export. Detects the X-axis unit (nm vs rel. 1/cm) and
            converts nm → Raman shift using the 532 nm laser."""
            import pandas as _pd, re as _re
            with open(path) as f:
                _ = f.readline()                       # names row
                units = f.readline().rstrip("\n").split(",")
            x_unit = (units[0].strip().lower() if units else "")
            df = _pd.read_csv(path, skiprows=[1])      # drop the units row
            x = df.iloc[:, 0].to_numpy(dtype=float)
            ids, rows = [], []
            for c in df.columns[1:]:
                m = _re.search(r"cell[_]?0*(\d+)", str(c))
                if not m:
                    continue
                ids.append(int(m.group(1)))
                rows.append(df[c].to_numpy(dtype=float))
            spectra = _np.asarray(rows, dtype=float)
            ids = _np.asarray(ids, dtype=int)
            if "nm" in x_unit:
                laser = 532.0
                try:
                    laser = float((cfg.get("maps") or [{}])[0].get("laser_nm", 532))
                except Exception:
                    pass
                wn = 1e7 * (1.0 / laser - 1.0 / x)
            else:
                wn = x
            if wn.size > 1 and wn[0] > wn[-1]:         # ensure ascending axis
                order = _np.argsort(wn)
                wn = wn[order]; spectra = spectra[:, order]
            return ids, wn, spectra

        def _band_means():
            if art["spectra"] is None or art["spectra"].size == 0:
                return None, None
            wn, sp = art["wn"], art["spectra"]
            mA = (wn >= sA_c.value() - sA_w.value()) & (wn <= sA_c.value() + sA_w.value())
            mB = (wn >= sB_c.value() - sB_w.value()) & (wn <= sB_c.value() + sB_w.value())
            a = sp[:, mA].mean(axis=1) if mA.any() else _np.zeros(sp.shape[0])
            b = sp[:, mB].mean(axis=1) if mB.any() else _np.zeros(sp.shape[0])
            return a, b

        # Two-way sync between the spin boxes and the DRAGGABLE spectral band
        # windows; the re-entrancy guard prevents feedback loops.
        _sync = {"on": False}
        _sel = {"cid": None}
        _groups = {}                 # cid -> user-typed group name (e.g. "live")
        _gated = set()               # cids currently inside the polygon gate
        _gate = {"mode": "idle", "roi": None, "verts": [], "line": None, "dots": None}

        def _group_color(name):
            """Stable RGB for a group NAME, shared by the scatter points and the
            BF fills so the two views always agree. Colors are assigned by the
            name's rank among the currently-defined group names (sorted), cycling
            through the cluster palette so an unlimited number of named groups
            each get a distinct color."""
            names = sorted(set(_groups.values()))
            try:
                idx = names.index(name)
            except ValueError:
                idx = len(names)
            r, g, b, _a = _cluster_palette[idx % len(_cluster_palette)]
            return (int(r), int(g), int(b))
        _axis_state = {"x": "band_a", "y": "band_b"}
        # Which Explore view we're in ("raman" / "cells" / None). A Raman *refresh*
        # (more spectra loaded) must keep the user's chosen scatter axis instead of
        # snapping back to the two-band default — only a fresh entry INTO Raman mode
        # (from cells / first load) applies that default. See _set_mode_raman.
        _view_mode = {"mode": None}
        _heat = {"on": False, "name": "magma", "vmin": 0.0, "vmax": 1.0}

        # Reuse ONE QBrush object per distinct color across refreshes. Building a fresh
        # mkBrush for each of ~2000 cells cost ~6.7 ms of pure Python PER refresh (measured)
        # — dwarfing the ~3.5 ms repaint — so every threshold-line drag / gate / selection
        # rebuilt 2000 brushes each pixel and felt laggy. Cached lookup is ~0.08 ms, and
        # pyqtgraph's symbol atlas dedupes on the few shared brushes. Colors are stable
        # (base grey/green, per-group colors, red = selected), so the cache stays tiny.
        _brush_cache = {}
        def _brush(rgba):
            b = _brush_cache.get(rgba)
            if b is None:
                b = _pg.mkBrush(*rgba); _brush_cache[rgba] = b
            return b

        def _point_brushes(scatter):
            base = (90, 90, 90, 170) if scatter else (0, 180, 0, 170)
            sel = _gated if _gated else (
                {int(_sel["cid"])} if _sel["cid"] is not None else set())
            out = []
            for cid in art["ids"]:
                ci = int(cid)
                if ci in sel:
                    out.append(_brush((255, 0, 0, 255)))          # selected → red
                else:
                    g = _groups.get(ci)
                    if g:
                        r, gg, bb = _group_color(g)
                        out.append(_brush((int(r), int(gg), int(bb), 220)))
                    else:
                        out.append(_brush(base))
            return out

        def _update_colorbar():
            """Update the ColorBarItem's colormap + value range."""
            cm = _get_pg_cmap(_heat["name"])
            try:
                _cbar.setColorMap(cm)
            except Exception:
                try:
                    _cbar.setCmap(cm)        # older pyqtgraph
                except Exception:
                    pass
            try:
                _cbar.setLevels((float(_heat["vmin"]), float(_heat["vmax"])))
            except Exception as _exc:
                print(f"[Explore] colorbar level update failed: {_exc}", flush=True)

        def _redraw_bf_fills():
            """Fill each measured cell's footprint on the BF. Default: green;
            each named group gets a distinct color from the cluster palette
            (shared with the scatter via _group_color). Heatmap mode: color by
            Band A intensity through the selected colormap, with a colorbar."""
            labels = (_targeting_shared.get("state") or {}).get("labels")
            if labels is None or art["ids"] is None or art["ids"].size == 0:
                return
            maxL = int(labels.max())
            # Draw the fills at OVERVIEW resolution and map onto the full-res box
            # (same ds the BF overview uses), so zooming never re-downsamples a
            # gigapixel RGBA. Striding the label mask BEFORE the LUT lookup keeps
            # every allocation overview-sized instead of full-resolution.
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(labels.shape[0]), int(labels.shape[1])
            ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels

            if _heat["on"]:
                a, _ = _band_means()
                lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
                if a is not None and a.size:
                    finite = a[_np.isfinite(a)]
                    # Ground the scale at 0 — negative means (baseline/L2 noise)
                    # aren't meaningful, so they map to the bottom color.
                    vmin = 0.0
                    vmax = float(finite.max()) if finite.size else 1.0
                    if vmax <= vmin:
                        vmax = vmin + 1.0
                    _heat["vmin"], _heat["vmax"] = vmin, vmax
                    cmap = _get_cmap(_heat["name"])
                    for cid, v in zip(art["ids"], a):
                        ci = int(cid)
                        if 0 < ci <= maxL and _np.isfinite(v):
                            t = (v - vmin) / (vmax - vmin)
                            r, g, b, _al = cmap(float(_np.clip(t, 0.0, 1.0)))
                            lut[ci] = (int(r * 255), int(g * 255), int(b * 255), 190)
                _ex_cov.setImage(lut[lab])
                _ex_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
                _update_colorbar()
                return

            # Per-cell RGBA LUT: background transparent, measured cells green,
            # and each named group its own palette color (shared with the scatter
            # via _group_color) so an unlimited number of groups render distinctly.
            lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
            for cid in art["ids"]:
                ci = int(cid)
                if 0 < ci <= maxL:
                    lut[ci] = (0, 110, 0, 150)          # measured — darker green
            for cid, g in _groups.items():
                ci = int(cid)
                if 0 < ci <= maxL:
                    r, gg, bb = _group_color(g)
                    lut[ci] = (r, gg, bb, 160)          # named group color
            # Cell mode (no Raman): color the FL-gate split — positives (gated) red,
            # the rest stay green — so the BF overlay tracks the threshold line.
            if art.get("spectra") is None:
                for ci in _gated:
                    ci = int(ci)
                    if 0 < ci <= maxL:
                        lut[ci] = (180, 30, 30, 160)    # positive → red
            lut[0] = (0, 0, 0, 0)                        # background transparent
            _ex_cov.setImage(lut[lab])
            _ex_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))

        def _set_selection_outline(ids):
            """Trace the membrane (label boundary) of the given cells over the
            BF; clears the overlay when nothing is selected. Built at OVERVIEW
            resolution and mapped onto the full-res box (like the fills) so a
            selection never forces a full-res re-downsample on every zoom."""
            labels = (_targeting_shared.get("state") or {}).get("labels")
            if labels is None or not ids:
                _ex_sel_cov.clear(); return
            from scipy import ndimage as _ndi
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(labels.shape[0]), int(labels.shape[1])
            ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels
            sel = _np.isin(lab, [int(i) for i in ids])
            if not sel.any():
                _ex_sel_cov.clear(); return
            # Dilate/erode on the SMALL (overview) mask. One overview pixel spans
            # `ds` full-res px, so a couple of iterations already give a bold
            # outward halo; the outward bias keeps a thin membrane visible after
            # striding, without hiding the cell interior.
            border = (_ndi.binary_dilation(sel, iterations=2)
                      & ~_ndi.binary_erosion(sel, iterations=1))
            rgba = _np.zeros(sel.shape + (4,), dtype=_np.uint8)
            rgba[border] = (255, 0, 0, 255)        # red selection outline
            _ex_sel_cov.setImage(rgba)
            _ex_sel_cov.setRect(_QRectF(0.0, 0.0, float(W), float(H)))

        def _apply_spins_to_regions():
            _sync["on"] = True
            _regA.setRegion((sA_c.value() - sA_w.value(), sA_c.value() + sA_w.value()))
            _regB.setRegion((sB_c.value() - sB_w.value(), sB_c.value() + sB_w.value()))
            _sync["on"] = False

        # ---- selectable scatter axes ---------------------------------------
        _AXIS_MENU = [
            ("band_a", "Raman Band A"),
            ("band_b", "Raman Band B"),
            ("cell_area", "Cell Area"),
            ("cell_count", "Cell Count"),
            ("fluor", "Fluorescence Intensity"),
        ]

        def _axis_values(key):
            """(axis_label, per-cell value array) for an axis metric. None
            values mean 'not a scatter quantity' (Cell Count → histogram;
            Fluorescence → not implemented yet)."""
            a, b = _band_means()
            if key == "band_a":
                return (f"Mean Intensity in Band A: {int(sA_c.value())} "
                        f"± {int(sA_w.value())} cm⁻¹", a)
            if key == "band_b":
                return (f"Mean Intensity in Band B: {int(sB_c.value())} "
                        f"± {int(sB_w.value())} cm⁻¹", b)
            if key == "cell_area":
                return (art.get("area_label", "Cell Area"), art.get("area"))
            if key == "fluor":
                fl = art.get("fl") or {}
                ch = _current_fl_channel()
                if ch and ch in fl:
                    return (f"Fluorescence: {ch}", fl[ch])
                return ("Fluorescence Intensity", None)
            if key == "cell_count":
                return ("Cell Count", None)
            return (key, None)

        def _fit_view_to_axes():
            """Refit the scatter view for the current axes (one-shot). A Cell Count
            histogram scales its COUNT axis tightly to the tallest bar (a little
            headroom) so e.g. 2.4k cells don't sit at the bottom of a 20k-tall
            axis; its metric axis is fit to the histogram's data span. A normal
            scatter (no count axis) uses pyqtgraph's generic autoRange. Explicit
            ranges are used for the histogram because generic autoRange can be
            polluted by a leftover threshold line sitting at a large FL value."""
            # In log-FL mode the metric axis is logarithmic, so the explicit
            # linear ranges below don't apply — let pyqtgraph fit both axes.
            if chk_log_fl.isChecked() and (
                    _axis_state["x"] == "fluor" or _axis_state["y"] == "fluor"):
                try:
                    scat_plot.getViewBox().autoRange()
                except Exception:
                    pass
                return
            try:
                ca = _hist_fit.get("count_axis")
                if ca == "y":
                    scat_plot.setXRange(_hist_fit["m_lo"], _hist_fit["m_hi"], padding=0.03)
                    scat_plot.setYRange(0.0, _hist_fit["count_hi"], padding=0.0)
                elif ca == "x":
                    scat_plot.setXRange(0.0, _hist_fit["count_hi"], padding=0.0)
                    scat_plot.setYRange(_hist_fit["m_lo"], _hist_fit["m_hi"], padding=0.03)
                else:
                    scat_plot.getViewBox().autoRange()
            except Exception:
                pass

        def _set_axis(which, key):
            _axis_state[which] = key
            # Axis units changed → an existing gate / selection no longer maps.
            _clear_gate(); _gated.clear(); _sel["cid"] = None
            _set_selection_outline(set()); _spec_curve.setData([], []); _clear_pt_overlay()
            _recompute_scatter()
            # Update the threshold gate FIRST so a leftover line (from the previous
            # axes, e.g. still sitting at a large FL value) can't pollute the view
            # fit below. The line only applies when Y is fluorescence.
            if _axis_state["y"] == "fluor" and art.get("fl"):
                _position_threshold()
            else:
                _thr_line.setVisible(False)
            # Then refit: the metric / orientation changed, so the previous view
            # range no longer fits (a scatter's large area range vs a histogram's
            # small count range). One-shot so it won't fight later threshold drags.
            _fit_view_to_axes()

        def _show_axis_menu(which):
            from qtpy.QtWidgets import QMenu
            from qtpy.QtGui import QCursor
            menu = QMenu()
            # Force an OPAQUE background; the default themed menu is slightly
            # translucent, so the rotated axis label behind it bled through the
            # top items and garbled their text.
            menu.setStyleSheet(
                "QMenu { background-color: #3c3c3c; color: #f0f0f0;"
                " border: 1px solid #6a6a6a; }"
                "QMenu::item { padding: 4px 22px; }"
                "QMenu::item:selected { background-color: #5a5a5a; }")
            for key, label in _AXIS_MENU:
                act = menu.addAction(label)
                act.triggered.connect(
                    lambda _checked=False, k=key, w=which: _set_axis(w, k))
            menu.exec_(QCursor.pos())

        def _recompute_scatter():
            xk, yk = _axis_state["x"], _axis_state["y"]
            xl, xv = _axis_values(xk)
            yl, yv = _axis_values(yk)
            x_count = (xk == "cell_count")
            y_count = (yk == "cell_count")
            # Log-scale the fluorescence axis when requested (flow-cytometry view).
            # Also disable the SI prefix on a logged axis — a log axis + autoSIPrefix
            # renders nonsense like "x1e+27".
            _lx, _ly = _fl_log_x(), _fl_log_y()
            scat_plot.setLogMode(x=_lx, y=_ly)
            scat_plot.getAxis('bottom').enableAutoSIPrefix(not _lx)
            scat_plot.getAxis('left').enableAutoSIPrefix(not _ly)

            if x_count and y_count:                     # degenerate
                _scat.setData([], []); _scat_top.setData([], [])
                _hist.setVisible(False); _hist_h.setVisible(False)
                _hist_fit["count_axis"] = None
                scat_plot.setLabel('bottom', "Cell Count")
                scat_plot.setLabel('left', "Cell Count")
                return

            if x_count or y_count:                      # histogram of the metric
                metric_label, vals = (yl, yv) if x_count else (xl, xv)
                _scat.setData([], []); _scat_top.setData([], [])
                v = vals[_np.isfinite(vals)] if vals is not None else _np.array([])
                metric_is_x = y_count                   # vertical hist → metric on X
                mlog = _fl_log_x() if metric_is_x else _fl_log_y()
                counts = centers = None
                m_lo, m_hi, cnt_hi, span = 0.0, 1.0, 1.0, 1.0
                if v.size:
                    if mlog:            # bin in LOG10 space: the bar item doesn't
                                        # self-log, so we work in log10 units and let
                                        # setLogMode just relabel the axis as 10^x.
                        vp = v[v > 0]
                        if vp.size:
                            lo = float(_np.log10(vp.min()))
                            hi = max(float(_np.log10(vp.max())), lo + 1e-3)
                            edges = _np.linspace(lo, hi, 21)
                            counts, edges = _np.histogram(_np.log10(vp), bins=edges)
                    else:
                        counts, edges = _np.histogram(v, bins=20)
                    if counts is not None and counts.size:
                        centers = (edges[:-1] + edges[1:]) / 2.0
                        span = float(edges[1] - edges[0]) * 0.9
                        m_lo, m_hi = float(edges[0]), float(edges[-1])
                        cmax = float(counts.max())
                        cnt_hi = cmax * 1.08 if cmax > 0 else 1.0   # headroom
                _brush = _pg.mkBrush(90, 90, 90, 200)
                if metric_is_x:
                    # VERTICAL bars: metric on X, count on Y (height).
                    if counts is not None:
                        _hist.setOpts(x=centers, height=counts.astype(float),
                                      width=span, brush=_brush)
                    else:
                        _hist.setOpts(x=[], height=[], width=0)
                    _hist.setVisible(True); _hist_h.setVisible(False)
                    _hist_fit.update(count_axis="y", count_hi=cnt_hi,
                                     m_lo=m_lo, m_hi=m_hi)
                    scat_plot.setLabel('bottom', metric_label)
                    scat_plot.setLabel('left', "Cell Count")
                else:
                    # HORIZONTAL bars: metric on Y, count on X. Metric stays on Y so
                    # the horizontal gate line still splits it.
                    if counts is not None:
                        _hist_h.setOpts(x0=_np.zeros_like(counts, dtype=float),
                                        x1=counts.astype(float), y=centers,
                                        height=span, brush=_brush)
                    else:
                        _hist_h.setOpts(x0=[], x1=[], y=[], height=0)
                    _hist.setVisible(False); _hist_h.setVisible(True)
                    _hist_fit.update(count_axis="x", count_hi=cnt_hi,
                                     m_lo=m_lo, m_hi=m_hi)
                    scat_plot.setLabel('bottom', "Cell Count")
                    scat_plot.setLabel('left', metric_label)
                return

            # normal scatter
            _hist.setVisible(False); _hist_h.setVisible(False)
            _hist_fit["count_axis"] = None
            scat_plot.setLabel('bottom', xl)
            scat_plot.setLabel('left', yl)
            if xv is None or yv is None:
                _scat.setData([], []); _scat_top.setData([], [])
                return
            # A ScatterPlotItem does NOT self-log, so on a log axis we log10 the
            # data ourselves (setLogMode only relabels the axis as 10^x).
            # Non-positive values → NaN (skipped for BOTH drawing and range) while
            # keeping length/alignment with ids + brushes.
            def _axlog(a):
                arr = _np.asarray(a, dtype=float)
                out = _np.full(arr.shape, _np.nan)
                p = arr > 0
                out[p] = _np.log10(arr[p])
                return out
            xs_ = _axlog(xv) if _lx else xv
            ys_ = _axlog(yv) if _ly else yv
            _scat.setData(xs_, ys_, data=list(art["ids"]), brush=_point_brushes(True))
            # Draw the selected / gated point(s) again on the TOP layer so they
            # are never hidden behind other dots.
            sel = _gated if _gated else (
                {int(_sel["cid"])} if _sel["cid"] is not None else set())
            if sel:
                m = _np.array([int(c) in sel for c in art["ids"]])
                _scat_top.setData(_np.asarray(xs_)[m], _np.asarray(ys_)[m])
            else:
                _scat_top.setData([], [])

        def _on_spin_changed(_=None):
            if _sync["on"]:
                return
            _apply_spins_to_regions()
            _recompute_scatter()
            if _heat["on"]:
                _redraw_bf_fills()       # Band A changed → recolor the heatmap

        # Coalesce band-region drags. A scatter setData on EVERY drag pixel — plus the
        # gigapixel BF-fill redraw when the heatmap is on — combined with a GC pass
        # segfaulted pyqtgraph's ScatterPlotItem (access violation → app abort; see
        # logs/crash.log 2026-07-05). So the drag only updates the spins live +
        # debounces a light scatter recompute; the heavy recompute + BF fills run once
        # on release (sigRegionChangeFinished). Mirrors the scatter-gate throttle.
        from qtpy.QtCore import QTimer as _QT_band
        _band_timer = _QT_band(); _band_timer.setSingleShot(True)
        _band_timer.setInterval(40)
        _band_timer.timeout.connect(_recompute_scatter)

        def _region_to_spins(region, c_spin, w_spin):
            if _sync["on"]:
                return
            lo, hi = region.getRegion()
            _sync["on"] = True
            c_spin.setValue(round(0.5 * (lo + hi)))
            w_spin.setValue(round(max(1.0, 0.5 * abs(hi - lo))))
            _sync["on"] = False
            _band_timer.start()          # debounced light recompute (no BF fills)

        def _region_finished(*_a):
            _band_timer.stop()
            _recompute_scatter()
            if _heat["on"]:
                _redraw_bf_fills()       # heavy gigapixel redraw only on release

        _regA.sigRegionChanged.connect(lambda: _region_to_spins(_regA, sA_c, sA_w))
        _regB.sigRegionChanged.connect(lambda: _region_to_spins(_regB, sB_c, sB_w))
        _regA.sigRegionChangeFinished.connect(_region_finished)
        _regB.sigRegionChangeFinished.connect(_region_finished)

        def _select_cell(cid):
            if art["ids"] is None:
                return
            idx = _np.where(art["ids"] == cid)[0]
            if idx.size == 0:
                return
            i = int(idx[0])
            _gated.clear()                 # single-click selection overrides a gate
            _sel["cid"] = int(cid)
            _clear_pt_overlay()            # clear any previous per-point overlay
            if art.get("spectra") is not None:
                _spec_curve.setData(art["wn"], art["spectra"][i])
                # Overlay this cell's individual point spectra (banded data only):
                # faint coloured curves behind the bold per-cell mean, so within-cell
                # heterogeneity is visible at a glance.
                _ps = (art.get("point_spectra") or {}).get(int(cid))
                if _ps and art.get("wn") is not None:
                    _pal = [(31, 119, 180), (255, 127, 14), (44, 160, 44),
                            (214, 39, 40), (148, 103, 189), (140, 86, 75),
                            (227, 119, 194), (127, 127, 127), (188, 189, 34),
                            (23, 190, 207)]
                    for _k, _sub in enumerate(sorted(_ps)):
                        _cv = spec_plot.plot(
                            art["wn"], _ps[_sub],
                            pen=_pg.mkPen(_pal[_k % len(_pal)] + (110,), width=1))
                        _pt_curves.append(_cv)
            else:
                _spec_curve.setData([], []); _clear_pt_overlay()    # cell mode: no Raman spectrum
            _set_selection_outline({int(cid)})
            _recompute_scatter()           # recolors the selected dot cyan

        def _on_pt_clicked(_item, pts):
            if _gate["mode"] == "drawing":
                return
            if len(pts):
                d = pts[0].data()
                if d is not None:
                    _select_cell(int(d))
        _scat.sigClicked.connect(_on_pt_clicked)   # BF clicks handled by _on_bf_click

        # ---- Polygon gating + groups ---------------------------------------
        def _highlight_gated():
            _set_selection_outline(_gated if _gated else set())
            _recompute_scatter()           # gated dots → cyan via brushes

        def _apply_gate():
            roi = _gate["roi"]
            if roi is None or art["ids"] is None or art["ids"].size == 0:
                return
            # Gate against whatever the axes currently show; no gating over a
            # histogram (Cell Count) or an unavailable metric.
            if _axis_state["x"] == "cell_count" or _axis_state["y"] == "cell_count":
                return
            _, xv = _axis_values(_axis_state["x"])
            _, yv = _axis_values(_axis_state["y"])
            if xv is None or yv is None:
                return
            from matplotlib.path import Path as _MplPath
            handles = roi.getHandles()
            if len(handles) < 3:
                return
            rp = roi.pos()
            verts = _np.array([(h.pos().x() + rp.x(), h.pos().y() + rp.y())
                               for h in handles])
            inside = _MplPath(verts).contains_points(_np.column_stack([xv, yv]))
            _gated.clear()
            _gated.update(int(c) for c in _np.asarray(art["ids"])[inside])
            _sel["cid"] = None
            _spec_curve.setData([], []); _clear_pt_overlay()
            _highlight_gated()
            lbl_status.setText(f"Gate: {len(_gated)} cells selected.")
            lbl_status.setStyleSheet("color: black;")

        def _finish_gate():
            verts = list(_gate["verts"])
            for k in ("line", "dots"):
                if _gate[k] is not None:
                    scat_plot.removeItem(_gate[k]); _gate[k] = None
            _gate["mode"] = "idle"
            if len(verts) < 3:
                lbl_status.setText("Gate needs at least 3 points."); return
            roi = _pg.PolyLineROI([list(v) for v in verts], closed=True,
                                  pen=_pg.mkPen('orange', width=2))
            scat_plot.addItem(roi)
            _gate["roi"] = roi
            roi.sigRegionChanged.connect(_apply_gate)
            _apply_gate()

        def _on_scene_click(ev):
            # Right-click an axis title → metric picker for that axis.
            if ev.button() == Qt.MouseButton.RightButton and not ev.double():
                sp = ev.scenePos()
                if scat_plot.getAxis("bottom").label.sceneBoundingRect().contains(sp):
                    _show_axis_menu("x"); ev.accept(); return
                if scat_plot.getAxis("left").label.sceneBoundingRect().contains(sp):
                    _show_axis_menu("y"); ev.accept(); return
            if _gate["mode"] != "drawing":
                return
            p = scat_plot.getViewBox().mapSceneToView(ev.scenePos())
            if ev.double():
                _finish_gate(); ev.accept(); return
            _gate["verts"].append((float(p.x()), float(p.y())))
            vx = [v[0] for v in _gate["verts"]]; vy = [v[1] for v in _gate["verts"]]
            _gate["dots"].setData(vx, vy)
            _gate["line"].setData(vx, vy)
            ev.accept()
        scat_plot.scene().sigMouseClicked.connect(_on_scene_click)

        def _clear_gate():
            for k in ("roi", "line", "dots"):
                if _gate[k] is not None:
                    scat_plot.removeItem(_gate[k]); _gate[k] = None
            _gate["mode"] = "idle"; _gate["verts"] = []

        def _start_gate():
            if art["ids"] is None:
                lbl_status.setText("Build the scan first."); return
            _clear_gate()
            _gate["mode"] = "drawing"; _gate["verts"] = []
            _gate["line"] = _pg.PlotCurveItem(pen=_pg.mkPen('orange', width=2))
            _gate["dots"] = _pg.ScatterPlotItem(size=8, brush=_pg.mkBrush('orange'))
            scat_plot.addItem(_gate["line"]); scat_plot.addItem(_gate["dots"])
            lbl_status.setText("Gate: click to add points, double-click to close.")
            lbl_status.setStyleSheet("color: #aa4400;")

        def _clear_selection():
            _gated.clear(); _sel["cid"] = None
            _set_selection_outline(set())
            _spec_curve.setData([], []); _clear_pt_overlay()
            _recompute_scatter()           # reset dot colors

        def _set_group(name):
            name = (name or "").strip()
            if not name:
                lbl_status.setText("Type a group name first."); return
            if not _gated:
                lbl_status.setText("Gate some cells, then name the group."); return
            for cid in _gated:
                _groups[int(cid)] = name
            _redraw_bf_fills(); _recompute_scatter()
            _msg = f"Assigned {len(_gated)} cells to group '{name}'."
            _fls = _group_fl_summary()          # exploratory Live/Dead per group
            if _fls:
                _msg += "  " + _fls
            lbl_status.setText(_msg)
            lbl_status.setStyleSheet("color: black;")

        def _reset_groups():
            _groups.clear(); _redraw_bf_fills(); _recompute_scatter()

        # ---- FL threshold gating (cell mode: BF + FL, no Raman) ------------
        def _as_float(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return float("nan")

        def _fl_cid_to_name_expl():
            """``{cid: current display name}`` for FL channels, read from the bridged targeting
            state (widgets if present, else the persisted channel_names). Used on the MAIN thread
            to translate the id-keyed per-cell readouts into a name-keyed art['fl'] for display."""
            import fl_channels as _flc_e
            _fl = (_targeting_shared.get("state") or {}).get("fl") or {}
            out = {}
            _chs = _fl.get("channels") or []
            if _chs:
                for _ch in _chs:
                    _nm = (_ch["name_w"].text().strip()
                           if _ch.get("name_w") else "") or f"ch{_ch['index']}"
                    out[_flc_e.cid(_ch["index"])] = _nm
            else:
                for _i, _nm in enumerate(_fl.get("channel_names") or []):
                    out[_flc_e.cid(_i)] = (str(_nm).strip() or f"ch{_i}")
            return out

        def _sync_fl_combo(names):
            fl_combo.blockSignals(True)
            fl_combo.clear()
            _fc = art.get("fl_cid") or {}
            for n in names:
                fl_combo.addItem(n, _fc.get(n))     # itemData = stable channel id (cid)
            fl_combo.blockSignals(False)

        def _current_fl_channel():
            """The current FL channel's DISPLAY NAME (art['fl'] is name-keyed)."""
            return fl_combo.currentText().strip() if fl_combo.count() else None

        def _current_fl_cid():
            """The current FL channel's STABLE id (cid) from the combo itemData — the key for
            _state['fl']['gates']. id-exact (survives renames; unambiguous for duplicate names)."""
            if not fl_combo.count():
                return None
            _d = fl_combo.currentData()
            return str(_d) if _d is not None else None

        def _saved_stain_threshold(ch):
            """The Live/Dead stain threshold the user set on the FL gate for the current channel
            (persisted in _state['fl']['gates'] keyed by cid), or None if none set. Used only for
            the exploratory '% stained' readout in _group_fl_summary."""
            try:
                _cid = _current_fl_cid()
                _g = (((_targeting_shared.get("state") or {}).get("fl") or {})
                      .get("gates") or {}).get(_cid) or {}
                _t = _g.get("thresholds")
                return float(_t[0]) if _t else None
            except Exception:
                return None

        def _group_fl_summary():
            """One-line Live/Dead comparison of the Raman-defined groups — median FL
            and % above the stain threshold per group — or '' when there's no FL join
            or no groups yet. Exploratory only; the rigorous comparison is Group Stats."""
            import group_fl as _gfl
            _fl = art.get("fl") or {}
            _ch = _current_fl_channel()
            _ids = art.get("ids")
            if not _fl or not _ch or _ch not in _fl or _ids is None or not _groups:
                return ""
            try:
                _summ = _gfl.group_fl_summary(_ids, _fl[_ch], _groups,
                                              _saved_stain_threshold(_ch))
                return _gfl.format_group_fl_summary(_ch, _summ)
            except Exception:
                return ""

        def _write_fl_gate_config(t=None):
            """Persist the slider into the SAME gate config the Run pipeline
            reads: _state['fl']['gates'][channel] = {thresholds:[t], groups:[…]}."""
            if _axis_state["y"] != "fluor":
                return
            _cid = _current_fl_cid()
            if not _cid:
                return
            if t is None:
                t = float(_thr_line.value())
            st = _targeting_shared.get("state") or {}
            fl_state = st.get("fl")
            if not isinstance(fl_state, dict):
                fl_state = {}
                st["fl"] = fl_state
            # Single-stain workflow: keep exactly ONE active FL gate, so merely
            # browsing the channel dropdown can't leave stale per-channel gates
            # that the Run pipeline would all apply. (Revisit for multi-channel.)
            # Keyed by the STABLE channel id (cid) so a rename never orphans it.
            fl_state["gates"] = {_cid: {"thresholds": [float(t)], "groups": [
                {"name": neg_name_w.text().strip() or "negative",
                 "exclude": neg_excl_w.isChecked(),
                 "target": neg_tgt_w.isChecked(),
                 "limit": _limit_val(neg_limit_w)},    # 0 = export all
                {"name": pos_name_w.text().strip() or "positive",
                 "exclude": pos_excl_w.isChecked(),
                 "target": pos_tgt_w.isChecked(),
                 "limit": _limit_val(pos_limit_w)},
            ]}}

        def _apply_threshold(finalize=False):
            """Split cells by the draggable line: > line = positive (gated red).
            During a drag only the dots recolor (cheap); the BF membrane outline
            (an expensive full-image trace) catches up when the drag finishes."""
            if not _thr_line.isVisible() or art.get("ids") is None:
                return
            _, yv = _axis_values(_axis_state["y"])
            if yv is None:
                return
            t = float(_thr_line.value())
            if _fl_log_y():                              # line is in log10 units
                t = 10.0 ** t
            ids = _np.asarray(art["ids"])
            yv = _np.asarray(yv, dtype=float)
            finite = _np.isfinite(yv)
            pos = (yv > t) & finite
            _gated.clear()
            _gated.update(int(c) for c in ids[pos])
            _sel["cid"] = None
            _recompute_scatter()                     # recolor dots (cheap)
            npos = int(pos.sum()); nneg = int((finite & ~pos).sum())
            fl_count_lbl.setText(
                f"{nneg} {neg_name_w.text().strip() or 'negative'}  /  "
                f"{npos} {pos_name_w.text().strip() or 'positive'}   "
                f"(line = {t:.1f})")
            if finalize:                             # expensive BF recolor
                # Persist the gate config + refresh the export summary only on RELEASE.
                # During a drag these ran on EVERY pixel (dict rebuild + widget scans)
                # for no visible benefit — only the final threshold matters.
                _write_fl_gate_config(t)
                _refresh_export_summary()
                _set_selection_outline(set())        # clear any single-cell outline
                # Persist the split as named groups so the BF fills / group tools
                # reflect the neg/pos names the user typed. Only finite-FL cells are
                # labelled; non-finite FL cells are left ungrouped.
                _neg = (neg_name_w.text().strip() or "negative")
                _pos = (pos_name_w.text().strip() or "positive")
                _groups.clear()
                for c in ids[finite & ~pos]:
                    _groups[int(c)] = _neg
                for c in ids[pos]:
                    _groups[int(c)] = _pos
                _redraw_bf_fills()                   # positives → red fill on BF
                # The '% stained' in the group summary is computed against this
                # threshold, so refresh it when the threshold is moved (else it goes
                # stale). Only when Raman groups exist; _write_fl_gate_config above
                # already saved the new threshold that _group_fl_summary reads.
                if _groups:
                    _fls = _group_fl_summary()
                    if _fls:
                        lbl_status.setText("Stain threshold → " + _fls)
                        lbl_status.setStyleSheet("color: black;")

        def _load_gate_into_ui():
            """Restore the threshold line value + the group name/exclude/target
            widgets for the current channel from the saved gate config, so a user's
            gate is remembered across rebuilds / tab switches / session reloads.
            Returns the saved threshold, or None if there is no saved gate."""
            _cid = _current_fl_cid()
            if not _cid:
                return None
            st = _targeting_shared.get("state") or {}
            g = ((st.get("fl") or {}).get("gates") or {}).get(_cid)
            if not g or not g.get("thresholds"):
                return None
            groups = g.get("groups") or []
            if len(groups) >= 2:
                for _w, _txt in ((neg_name_w, groups[0].get("name", "negative")),
                                 (pos_name_w, groups[1].get("name", "positive"))):
                    _w.blockSignals(True); _w.setText(_txt); _w.blockSignals(False)
                for _w, _v in ((neg_excl_w, groups[0].get("exclude")),
                               (neg_tgt_w, groups[0].get("target")),
                               (pos_excl_w, groups[1].get("exclude")),
                               (pos_tgt_w, groups[1].get("target"))):
                    _w.blockSignals(True); _w.setChecked(bool(_v))
                    _w.blockSignals(False)
                for _w, _lim in ((neg_limit_w, groups[0].get("limit")),
                                 (pos_limit_w, groups[1].get("limit"))):
                    _set_limit(_w, _lim)
            try:
                return float(g["thresholds"][0])
            except (TypeError, ValueError, IndexError):
                return None

        def _position_threshold():
            """Place the line at the user's saved gate threshold if one exists for
            this channel, else at the median FL value; then apply once (full). This
            is what makes a set gate persist across rebuilds and tab switches."""
            if _axis_state["y"] != "fluor":
                _thr_line.setVisible(False); return
            _, yv = _axis_values("fluor")
            if yv is None:
                _thr_line.setVisible(False); return
            saved = _load_gate_into_ui()
            if saved is not None:
                _tval = float(saved)
            else:
                finite = _np.asarray(yv, dtype=float)
                finite = finite[_np.isfinite(finite)]
                _tval = float(_np.median(finite)) if finite.size else None
            if _tval is not None:
                # The line lives in the axis's coordinates — log10 when the FL
                # axis is logged, linear otherwise.
                _thr_line.setValue(_np.log10(_tval)
                                   if (_fl_log_y() and _tval > 0) else _tval)
            _thr_line.setVisible(True)
            _apply_threshold(finalize=True)

        def _set_mode_raman():
            # Default to the two-band scatter only when ENTERING Raman mode; on a
            # refresh that is already in Raman mode (e.g. more spectra just loaded),
            # keep whatever axis the user chose — including Y = Fluorescence for
            # live/dead — so new data never resets their view.
            if _view_mode.get("mode") != "raman":
                _axis_state["x"] = "band_a"; _axis_state["y"] = "band_b"
            _view_mode["mode"] = "raman"
            art["fl"] = {}; art["fl_cid"] = {}; _sync_fl_combo([])  # stale FL must not leak into Raman
            hdr.setText("Explore — targeted Raman")
            scat_lbl.setText("Two-Band Scatter")
            # Raman data present → the spectral viewer is available. Show its toggle;
            # the plot itself follows the toggle (default ON → open by default).
            chk_show_spec.setVisible(True)
            _sv = chk_show_spec.isChecked()
            spec_lbl.setVisible(_sv); spec_plot.setVisible(_sv)
            for w in (bands_box, btn_heatmap, cmap_combo,
                      row_gate, row_grp, row_grp2):
                w.setVisible(True)
            fl_box.setVisible(False)
            _thr_line.setVisible(False)

        def _set_mode_cells():
            _view_mode["mode"] = "cells"
            hdr.setText("Explore — cells (BF + FL, no Raman yet)")
            scat_lbl.setText("Cell dot plot  (area × fluorescence)")
            chk_show_spec.setVisible(False)     # no Raman → no viewer / no toggle
            for w in (spec_lbl, spec_plot, bands_box, btn_heatmap, cmap_combo,
                      row_gate, row_grp, row_grp2):
                w.setVisible(False)
            fl_box.setVisible(True)

        def _build_cells():
            """Build the Explore dot plot from segmentation + FL only (no scan):
            per-cell area + fluorescence, gated by the sliding threshold line."""
            st = _targeting_shared.get("state") or {}
            bf = st.get("bf_img"); labels = st.get("labels")
            cells = [c for c in (st.get("mosaic_cells") or [])
                     if not c.get("excluded")]
            # The dot plot needs only per-cell data (id / area / FL from
            # mosaic_cells). The label MASK is OPTIONAL here — it is used only to
            # shade cells on the BF image; _redraw_bf_fills / _set_selection_outline
            # already no-op without it. A session saved without labels.npz must
            # still be gateable.
            if bf is None or not cells:
                lbl_status.setText("Load a brightfield + segment cells in "
                                   "Targeting Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            # Reconstruct a label mask from the cell outlines if the session has
            # none, so the BF gate overlay works (and a re-save includes it). Done
            # once; a real segmentation mask always takes precedence.
            if labels is None:
                try:
                    import fl_channels as _flc_e
                    labels = _flc_e.outlines_to_labels(cells, bf.shape[:2])
                    st["labels"] = labels
                    print("[Explore] reconstructed cell mask from outlines for "
                          "the BF overlay.", flush=True)
                except Exception as _re:
                    print(f"[Explore] mask reconstruction skipped: {_re}",
                          flush=True)
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = (_targeting_shared.get("state") or {}).get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:
                lo = float(_np.percentile(_ov, 2)); hi = float(_np.percentile(_ov, 98))
                if hi <= lo:
                    hi = lo + 1.0
            _ex_bf.setOpts(autoDownsample=False)
            _ex_bf.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                _ex_bf.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)
            _apply_explore_orient()      # match Targeting Setup's flip/rotate

            ids = _np.array([int(c["id"]) for c in cells], dtype=int)
            xs = _np.array([_as_float(c.get("x")) for c in cells])
            ys = _np.array([_as_float(c.get("y")) for c in cells])
            area_px = _np.array([_as_float(c.get("area_px")) for c in cells])
            umpp = st.get("um_per_px")
            if umpp:
                art["area"] = area_px * float(umpp) ** 2
                art["area_label"] = "Cell Area (µm²)"
            else:
                art["area"] = area_px
                art["area_label"] = "Cell Area (px²)"
            # c["fl"] is keyed by the stable channel id (cid); translate to a NAME-keyed
            # art["fl"] for display and keep art["fl_cid"] = {name: cid} for id-exact gating.
            _c2n = _fl_cid_to_name_expl()
            _cids = sorted({k for c in cells for k in (c.get("fl") or {})})
            art["fl"], art["fl_cid"] = {}, {}
            for _cid in _cids:
                _nm = _c2n.get(_cid, _cid)
                art["fl"][_nm] = _np.array([_as_float((c.get("fl") or {}).get(_cid))
                                            for c in cells])
                art["fl_cid"][_nm] = _cid
            art["ids"] = ids; art["xs"] = xs; art["ys"] = ys
            art["spectra"] = None; art["wn"] = None
            # Token uses the stable cids (matches _maybe_autobuild, which derives from the same
            # c["fl"] keys) so returning here AFTER computing readouts still triggers a rebuild.
            art["built_from"] = f"cells:{len(cells)}:{','.join(_cids)}"
            art["point_spectra"] = None; art["gate_group"] = None   # no per-point here
            _sync_fl_combo(list(art["fl"].keys()))
            _axis_state["x"] = "cell_area"
            _axis_state["y"] = "fluor"
            _sel["cid"] = None
            _groups.clear(); _gated.clear(); _clear_gate()
            _set_mode_cells()
            _set_selection_outline(set())
            _exb = (st.get("blank_px") or [])   # show last/restored blank spots
            _ex_blanks.setData([x for x, y in _exb], [y for x, y in _exb])
            _spec_curve.setData([], []); _clear_pt_overlay()
            _redraw_bf_fills()
            _recompute_scatter()
            if not ch_names:
                _thr_line.setVisible(False)
                lbl_status.setText("No FL readouts yet — in Targeting Setup load "
                                   "an FL tiff and click 'Compute per-cell "
                                   "readouts', then return here.")
                lbl_status.setStyleSheet("color: #b00;")
            else:
                _position_threshold()
                _note = ("" if labels is not None else "  (cell shading on the "
                         "image needs the segmentation mask; re-save the session "
                         "after segmenting to include it)")
                lbl_status.setText(f"{ids.size} cells — drag the orange line to "
                                   "split negative / positive, then Run pipeline "
                                   f"in Targeting Setup to export.{_note}")
                lbl_status.setStyleSheet("color: black;")

        btn_gate.clicked.connect(_start_gate)
        btn_clear_gate.clicked.connect(lambda: (_clear_gate(), _clear_selection()))
        btn_name_group.clicked.connect(lambda: _set_group(grp_name_edit.text()))
        btn_reset_grp.clicked.connect(_reset_groups)
        btn_clear_sel.clicked.connect(_clear_selection)

        # FL threshold gate wiring (cell mode). Live recolor on drag; the heavy
        # BF outline + a final config write happen when the drag finishes.
        # Throttle the live recolor to ~60 fps while dragging the threshold line: coalesce
        # the rapid sigPositionChanged bursts so the scatter recolor can't pile up behind
        # the cursor on a big cell set (the line itself follows the cursor natively). The
        # full split (BF recolor, gate config, groups) is applied once on release.
        from qtpy.QtCore import QTimer as _QT_thr
        _thr_throttle = _QT_thr(); _thr_throttle.setSingleShot(True)
        _thr_throttle.setInterval(16)
        _thr_throttle.timeout.connect(lambda: _apply_threshold(False))
        _thr_line.sigPositionChanged.connect(
            lambda: None if _thr_throttle.isActive() else _thr_throttle.start())
        _thr_line.sigPositionChangeFinished.connect(
            lambda: (_thr_throttle.stop(), _apply_threshold(True)))
        fl_combo.currentTextChanged.connect(
            lambda _=None: (_recompute_scatter(), _position_threshold()))

        def _on_log_fl_toggled(_=None):
            # Redraw (sets log mode + re-bins), reposition the gate line into the
            # new (log/linear) coordinates, then refit the view.
            _recompute_scatter()
            if _axis_state["y"] == "fluor" and art.get("fl"):
                _position_threshold()
            _fit_view_to_axes()
        chk_log_fl.toggled.connect(_on_log_fl_toggled)
        def _refresh_export_summary():
            import fl_channels as _flce
            st = _targeting_shared.get("state") or {}
            cells = [c for c in (st.get("mosaic_cells") or [])
                     if not c.get("excluded")]
            gates = (st.get("fl") or {}).get("gates") or {}
            if not cells or not gates:
                lbl_export.setText("")
                return
            _, targets = _flce.resolve_gates(cells, gates)
            if targets:
                capped = _flce.cap_gate_targets(cells, gates, targets)
                parts = []
                for lbl, ids in targets.items():
                    name = lbl.split(":")[-1]
                    n_all = len(ids); n_cap = len(capped.get(lbl, ids))
                    if n_cap < n_all:
                        # "highest N" (above-line gate) vs "lowest N" (below-line
                        # gate) — spell out the direction the cap actually ranks by.
                        direction = _flce.gate_rank_direction(gates, lbl)
                        parts.append(f"{name} ({direction} {n_cap} of {n_all})")
                    else:
                        parts.append(f"{name} ({n_all})")
                where = ("one combined file" if chk_combine.isChecked()
                         else "one WITec list per group")
                lbl_export.setText("Will export: " + ", ".join(parts)
                                   + f" — {where}.")
            else:
                lbl_export.setText("No group marked 'target' — would export all "
                                   f"{len(cells)} gated-in cell(s) to one list.")

        def _reveal_path(p):
            """Open the OS file browser at `p`'s folder, selecting the file if it
            exists — so the freshly-exported point list is easy to find. Returns
            the folder that was opened (or None)."""
            import os as _osr, sys as _sysr, subprocess as _spr
            try:
                p = _osr.path.abspath(p)
                folder = p if _osr.path.isdir(p) else _osr.path.dirname(p)
                if _sysr.platform.startswith("win"):
                    if _osr.path.isfile(p):
                        # explorer needs the odd `/select,"<path>"` form with the
                        # path attached to the comma (no space) — the single-string
                        # form is the reliable one. explorer returns a non-zero
                        # exit code even on success, so we don't check it.
                        _spr.Popen(f'explorer /select,"{_osr.path.normpath(p)}"')
                    else:
                        _osr.startfile(folder)
                elif _sysr.platform == "darwin":
                    _spr.Popen(["open", "-R", p] if _osr.path.exists(p)
                               else ["open", folder])
                else:
                    _spr.Popen(["xdg-open", folder])
                return folder
            except Exception as _e:
                print(f"[reveal] could not open output folder: {_e}", flush=True)
                return None

        def _on_export_targets():
            fn = _targeting_shared.get("export_targets")
            if not callable(fn):
                lbl_status.setText("Export unavailable — open Targeting Setup once.")
                lbl_status.setStyleSheet("color: #b00;"); return
            try:
                msg = fn()
            except Exception as exc:                  # incl. file-write failures
                msg = f"ERROR: export failed — {exc}"
            # On success, open the output folder (file selected) so it's easy to
            # find, and show the full folder path in the status.
            if not msg.startswith("ERROR"):
                _p = (_targeting_shared.get("state") or {}).get("point_list_path")
                if _p:
                    _folder = _reveal_path(_p)
                    if _folder:
                        msg = msg + f"\nSaved in {_folder} (opened)."
            lbl_status.setText(msg)
            lbl_status.setStyleSheet("color: #b00;" if msg.startswith("ERROR")
                                     else "color: black;")
            # Show the placed blank spots on the Explore BF as orange squares.
            _bpx = (_targeting_shared.get("state") or {}).get("blank_px") or []
            _ex_blanks.setData([x for x, y in _bpx], [y for x, y in _bpx])

        for _w in (neg_excl_w, neg_tgt_w, pos_excl_w, pos_tgt_w):
            _w.toggled.connect(
                lambda _=None: (_write_fl_gate_config(), _refresh_export_summary()))
        for _w in (neg_limit_w, pos_limit_w):
            _w.editingFinished.connect(
                lambda: (_write_fl_gate_config(), _refresh_export_summary()))

        def _on_combine_toggled(checked):
            # Export-time preference (not part of the gate math); stash on the
            # shared state so the Targeting-side exporter can read it.
            import collections.abc as _cabc
            st = _targeting_shared.get("state")
            # _state is now an AppState (a MutableMapping, not a dict) — the check must accept both
            # (a plain dict too, for the pre-publish defensive-placeholder case). E11 dict-view shim.
            if isinstance(st, _cabc.MutableMapping):
                st.setdefault("fl", {})["combine_export"] = bool(checked)
            _refresh_export_summary()
        chk_combine.toggled.connect(_on_combine_toggled)
        for _w in (neg_name_w, pos_name_w):
            _w.editingFinished.connect(lambda: _apply_threshold(True))
        btn_export.clicked.connect(_on_export_targets)

        def _build():
            # REMOVE-LATER(2026-07-05, legacy): the scan_path branch below is the
            # pilot area-scan path, superseded by _build_from_band_results. Kept so
            # sessions with a scan still open; band results win in _maybe_autobuild.
            from preprocess import preprocessor_from_config
            import os as _os
            from scipy import ndimage as _ndi
            st = _targeting_shared.get("state") or {}
            # Band results are the ACTIVE Raman source once loaded — "Refresh from
            # current scan" must refresh FROM them (staying in Raman mode) rather than
            # dropping to the cells dot plot, which made the Raman viewer disappear.
            # Mirrors _maybe_autobuild's preference (band results win over scan).
            if st.get("band_results") is not None:
                _build_from_band_results()
                return
            if not st.get("scan_path"):
                _build_cells()            # no Raman scan → cell/FL dot plot
                return
            _set_mode_raman()
            bf = st.get("bf_img"); labels = st.get("labels"); scan = st.get("scan_path")
            if bf is None or labels is None or not scan:
                lbl_status.setText("Need a session + scan loaded in Targeting "
                                   "Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            if not _os.path.exists(scan):
                lbl_status.setText("Scan file no longer exists.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = (_targeting_shared.get("state") or {}).get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:
                lo = float(_np.percentile(_ov, 2)); hi = float(_np.percentile(_ov, 98))
                if hi <= lo:
                    hi = lo + 1.0
            _ex_bf.setOpts(autoDownsample=False)
            _ex_bf.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                _ex_bf.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)

            try:
                ids, wn_full, raw = _parse_scan(scan)
            except Exception as exc:
                lbl_status.setText(f"Scan parse error: {exc}")
                lbl_status.setStyleSheet("color: #b00;"); return
            try:
                pp = preprocessor_from_config(cfg)
                proc = pp.fit_transform(raw, wn_full)
                wn = pp.wavenumbers_
            except Exception as exc:
                lbl_status.setText(f"Preprocess error: {exc}")
                lbl_status.setStyleSheet("color: #b00;"); return

            maxL = int(labels.max())
            coms = _ndi.center_of_mass(_np.ones(labels.shape), labels, list(ids))
            xs = _np.full(ids.size, _np.nan); ys = _np.full(ids.size, _np.nan)
            for k, (cid, c) in enumerate(zip(ids, coms)):
                if not (0 < int(cid) <= maxL):
                    continue
                r, cc = c
                if r == r and cc == cc:               # both not NaN
                    ys[k] = r; xs[k] = cc

            valid = _np.isfinite(xs)
            art["ids"] = ids[valid]
            art["spectra"] = proc[valid]
            art["wn"] = wn
            art["xs"] = xs[valid]
            art["ys"] = ys[valid]
            # Per-cell area from the label mask, aligned to art["ids"]. Convert
            # pixel counts → µm² using the landmark calibration's µm/px scale
            # when available (falls back to px² otherwise).
            _pix_counts = _np.bincount(labels.ravel())
            _area_px = _np.array(
                [float(_pix_counts[int(c)]) if int(c) < _pix_counts.size else 0.0
                 for c in art["ids"]], dtype=float)
            _umpp = (_targeting_shared.get("state") or {}).get("um_per_px")
            if _umpp:
                art["area"] = _area_px * float(_umpp) ** 2
                art["area_label"] = "Cell Area (µm²)"
            else:
                art["area"] = _area_px
                art["area_label"] = "Cell Area (px²)"

            _sel["cid"] = None
            art["built_from"] = scan
            art["point_spectra"] = None; art["gate_group"] = None   # area-scan: no per-point
            _groups.clear(); _gated.clear(); _clear_gate()
            _redraw_bf_fills()
            _set_selection_outline(set())
            _spec_curve.setData([], []); _clear_pt_overlay()
            _apply_spins_to_regions()
            _recompute_scatter()
            lbl_status.setText(f"{art['ids'].size} measured cells — click a cell "
                               "or a scatter point to see its spectrum.")
            lbl_status.setStyleSheet("color: black;")

        # --- Async band-results build -----------------------------------------
        # The per-cell preprocessing (analysis_ingest.build_art_from_merged) is the
        # heavy part and runs on EVERY band load (_set_band_results -> autobuild) as
        # well as on Explore entry — it froze the window for seconds. Run it on a
        # worker thread behind a small busy dialog so the window stays responsive;
        # ALL Qt work happens back on the main thread in _apply. Self-contained
        # because the Explore scope has no access to the Targeting _show_loading.
        from qtpy.QtCore import (QObject as _ExQObject, Signal as _ExSignal,
                                 Qt as _QtEx, QRectF as _QRectF)

        class _ExBuildSignals(_ExQObject):
            done = _ExSignal(object)          # carries the payload dict, or Exception

        _build_busy = {"on": False, "pending": False, "dlg": None, "sig": None}

        def _ex_show_busy(msg):
            """Small app-modal busy dialog parented to the MAIN window (stable
            position regardless of which panel is active). Best-effort."""
            try:
                from qtpy.QtWidgets import QProgressDialog, QApplication as _QApp
                dlg = _build_busy.get("dlg")
                if dlg is None:
                    try:
                        _parent = viewer.window._qt_window
                    except Exception:
                        _parent = None
                    dlg = QProgressDialog(msg, None, 0, 0, _parent)  # 0,0 = busy
                    dlg.setWindowTitle("Working")
                    dlg.setCancelButton(None)
                    dlg.setMinimumDuration(0)
                    dlg.setAutoClose(False); dlg.setAutoReset(False)
                    try:
                        dlg.setWindowModality(_QtEx.WindowModality.ApplicationModal)
                    except Exception:
                        pass
                    _build_busy["dlg"] = dlg
                dlg.setLabelText(msg); dlg.show(); dlg.raise_()
                _QApp.processEvents()         # paint it before the worker starts
            except Exception:
                pass

        def _ex_hide_busy():
            try:
                dlg = _build_busy.get("dlg")
                if dlg is not None:
                    _build_busy["dlg"] = None
                    dlg.reset(); dlg.close(); dlg.deleteLater()
            except Exception:
                pass

        def _build_from_band_results(sync=False):
            """Build `art` from the loaded banded multi-point results — the ACTIVE
            analysis source once band results are loaded. Mirrors _build but sources
            per-cell means + per-point spectra from _state["band_results"] via the
            pure analysis_ingest helper, and retains per-point in art["point_spectra"].
            The heavy preprocessing runs on a worker thread (see the async note above);
            the Qt display update happens on the main thread in _apply.

            `sync=True` runs the compute + apply inline (still behind the busy dialog)
            so callers that read `art` on the very next line — Results snapshot /
            Results-mode entry — get a fully-populated `art`. The band-load and
            Explore-entry paths use the default async build for responsiveness."""
            from preprocess import preprocessor_from_config
            import analysis_ingest as _ai
            import threading as _threading_bb
            st = _targeting_shared.get("state") or {}
            res = st.get("band_results")
            bf = st.get("bf_img"); labels = st.get("labels")
            if res is None or bf is None or labels is None:
                lbl_status.setText("Load a session + band results in Targeting "
                                   "Setup first.")
                lbl_status.setStyleSheet("color: #b00;")
                return
            if _build_busy["on"]:
                if sync:
                    # A caller needs `art` NOW but an async build is mid-flight for
                    # the current data — pump the event loop until it delivers (its
                    # queued _apply runs during processEvents), then return.
                    from qtpy.QtWidgets import QApplication as _QApp
                    import time as _time_bb
                    _guard = 0
                    while _build_busy["on"] and _guard < 4000:   # ~20 s ceiling
                        _QApp.processEvents()
                        _time_bb.sleep(0.005)
                        _guard += 1
                    return
                # Async: remember that the data changed and rebuild once when the
                # in-flight build finishes (coalesces rapid successive loads).
                _build_busy["pending"] = True
                return
            _build_busy["on"] = True
            # Background subtraction changes the spectra but NOT band_results_token, so
            # fold it into the build signature — else the Results-reuse / autobuild
            # caches would serve stale (un-subtracted) data.
            _bg_on = bool(st.get("subtract_background"))
            _token = f"{st.get('band_results_token')}|bg={int(_bg_on)}"
            _umpp = st.get("um_per_px")
            _mcells = st.get("mosaic_cells") or []
            _base_levels = st.get("bf_base_levels")   # snapshot: read on the worker
            _ex_show_busy("Processing Raman spectra…")
            sig = _ExBuildSignals()
            _build_busy["sig"] = sig          # keep a ref so it isn't GC'd mid-run

            def _apply(payload):
                _build_busy["on"] = False
                _ex_hide_busy()
                if isinstance(payload, Exception):
                    lbl_status.setText(f"Band-results ingest error: {payload}")
                    lbl_status.setStyleSheet("color: #b00;")
                    if _build_busy.get("pending"):
                        _build_busy["pending"] = False
                        _build_from_band_results()
                    return
                out = payload["out"]
                # _set_mode_raman preserves the user's chosen axis on a refresh and
                # clears art["fl"] (repopulated below from the FL join).
                _set_mode_raman()
                _ex_bf.setOpts(autoDownsample=False)
                _ex_bf.setImage(payload["ov"], levels=(payload["lo"], payload["hi"]),
                                autoLevels=False)
                if payload["ds"] > 1:
                    _ex_bf.setRect(_QRectF(0.0, 0.0, float(payload["W"]),
                                           float(payload["H"])))
                bf_plot.getViewBox().setRange(
                    xRange=(0, payload["W"]), yRange=(0, payload["H"]), padding=0.02)
                art["ids"] = out["ids"]; art["spectra"] = out["spectra"]
                art["wn"] = out["wn"]; art["xs"] = out["xs"]; art["ys"] = out["ys"]
                art["area"] = out["area"]; art["area_label"] = out["area_label"]
                art["point_spectra"] = out["point_spectra"]   # per-point retained
                art["gate_group"] = out["gate_group"]
                art["built_from"] = _token
                # Stash the mean-blank vector (or None) so the co-primary RAW path in
                # Group Stats / Ask subtracts the same background when the toggle is on.
                st["background_spectrum"] = payload.get("background")
                # payload["fl"] is keyed by cid (computed off-thread); translate to a NAME-keyed
                # art["fl"] here on the MAIN thread (widget reads) + keep the fl_cid map.
                _c2n = _fl_cid_to_name_expl()
                art["fl"], art["fl_cid"] = {}, {}
                for _cid in (payload["ch_fl"] or []):
                    _nm = _c2n.get(_cid, _cid)
                    art["fl"][_nm] = payload["fl"][_cid]
                    art["fl_cid"][_nm] = _cid
                _sync_fl_combo(list(art["fl"].keys()))
                _sel["cid"] = None
                _groups.clear(); _gated.clear(); _clear_gate()
                _redraw_bf_fills()
                _set_selection_outline(set())
                _spec_curve.setData([], []); _clear_pt_overlay()
                _apply_spins_to_regions()
                _recompute_scatter()
                _nu = int(out.get("n_unmatched", 0))
                lbl_status.setText(
                    f"{art['ids'].size} cells from band results — click a cell or a "
                    "scatter point to see its spectrum."
                    + (f"  ({_nu} id(s) not in this segmentation — skipped)"
                       if _nu else ""))
                lbl_status.setStyleSheet("color: black;")
                _update_counts()
                # Spectra are ready → auto-compute UMAP/t-SNE in the background so
                # the Clustering tab opens without a wait (no-op if already cached
                # / in flight for this data).
                try:
                    _precompute_embeddings(art.get("spectra"), art.get("ids"))
                except Exception:
                    pass
                # If more band data arrived mid-build, rebuild once more now.
                if _build_busy.get("pending"):
                    _build_busy["pending"] = False
                    _build_from_band_results()

            try:
                sig.done.connect(_apply, _QtEx.QueuedConnection)
            except Exception:
                sig.done.connect(_apply)

            def _compute():
                # Qt-FREE heavy half. Only pure numpy/preprocessing here — never
                # touch a widget or pyqtgraph item (runs on a worker thread when
                # async). Returns the payload dict, or the Exception on failure.
                try:
                    import background as _bgm
                    _pre = preprocessor_from_config(cfg)
                    # Mean blank (raw) subtracted before preprocessing when the toggle
                    # is on; None (no blanks / off) is unchanged behavior.
                    _bg = (_bgm.mean_blank_spectrum(res.point_spectra)
                           if _bg_on else None)
                    # Drop user-excluded cells (artifacts, bad regions, etc.) at the
                    # single analysis choke-point, so their Raman never reaches ANY
                    # viewer/statistic — even if it was already acquired.
                    _excl_ids = {int(_c["id"]) for _c in _mcells
                                 if _c.get("excluded") and _c.get("id") is not None}
                    out = _ai.build_art_from_merged(
                        res.cell_ids, res.wavenumbers, res.spectra,
                        res.point_spectra, res.groups, labels, _umpp, _pre,
                        background=_bg, excluded_ids=_excl_ids)
                    H, W = int(bf.shape[0]), int(bf.shape[1])
                    ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
                    ov = _np.ascontiguousarray(bf[::ds, ::ds]) if ds > 1 else bf
                    _lv = _base_levels
                    if _lv:
                        lo, hi = float(_lv[0]), float(_lv[1])
                    else:
                        lo = float(_np.percentile(ov, 2))
                        hi = float(_np.percentile(ov, 98))
                        if hi <= lo:
                            hi = lo + 1.0
                    # Join per-cell FL readouts (from Targeting Setup) onto the Raman
                    # cells BY CELL ID, aligned to out["ids"], so the Fluorescence
                    # scatter axis works in Raman mode. NaN where a cell has no FL.
                    _fl_by_id = {int(_c["id"]): (_c.get("fl") or {})
                                 for _c in _mcells
                                 if _c.get("id") is not None and _c.get("fl")}
                    _ch_fl = sorted({_k for _fl in _fl_by_id.values() for _k in _fl})
                    if _ch_fl:
                        fl = {_ch: _np.array(
                            [_as_float(_fl_by_id.get(int(_id), {}).get(_ch))
                             for _id in out["ids"]]) for _ch in _ch_fl}
                    else:
                        fl = {}
                    return {"out": out, "ov": ov, "lo": lo, "hi": hi, "ds": ds,
                            "H": H, "W": W, "fl": fl, "ch_fl": _ch_fl,
                            "background": _bg}
                except Exception as e:
                    return e

            if sync:
                # Inline: block (behind the busy dialog) so `art` is ready on return.
                _apply(_compute())
                return

            def _work():
                sig.done.emit(_compute())

            _threading_bb.Thread(target=_work, daemon=True,
                                 name="band-build").start()

        def _maybe_autobuild(sync=False):
            """Called when entering Explore: build from the currently loaded
            session/scan if there's data and it hasn't already been built from
            that same scan. Leaves the panel empty (with a hint) if no data.

            `sync=True` forces the band-results build to complete before returning
            (used by callers that read `art` immediately, e.g. Results snapshot /
            Results-mode entry); the default is the responsive async build."""
            st = _targeting_shared.get("state") or {}
            # Keep the toggle in sync with restored/loaded state — the Explore window
            # (and its checkbox) is a singleton built once, so a later session load only
            # updates _state; re-sync here (the restore block can't reach this widget).
            try:
                _want_bg = bool(st.get("subtract_background"))
                if chk_subtract_bg.isChecked() != _want_bg:
                    chk_subtract_bg.blockSignals(True)
                    chk_subtract_bg.setChecked(_want_bg)
                    chk_subtract_bg.blockSignals(False)
            except Exception:
                pass
            if st.get("band_results") is not None:     # active source; wins over scan
                # Composite signature includes the background-subtraction flag so a
                # toggle (which changes the spectra, not the token) triggers a rebuild.
                _expect = (f"{st.get('band_results_token')}"
                           f"|bg={int(bool(st.get('subtract_background')))}")
                if _expect != art.get("built_from"):
                    _build_from_band_results(sync=sync)
                _update_counts()
                return
            scan = st.get("scan_path")
            if scan:
                if scan != art.get("built_from"):
                    _build()
            else:
                cells = [c for c in (st.get("mosaic_cells") or [])
                         if not c.get("excluded")]
                ch = sorted({k for c in cells for k in (c.get("fl") or {})})
                token = f"cells:{len(cells)}:{','.join(ch)}"
                if cells and art.get("built_from") != token:
                    _build_cells()

        _explore_ops["autobuild"] = _maybe_autobuild
        # Expose the live `art` dict (ids / preprocessed spectra / wn / area …)
        # so the Results tab can run the shared clustering/heatmap builders on
        # the SAME targeted-scan data the Explore tab is showing.
        _explore_ops["get_art"] = lambda: art
        # Expose the current Group A/B assignments (cid -> "A"/"B") so Results
        # can color its embedding dots + BF fills by group, mirroring how the
        # Analysis tab reflects the global group sets.
        _explore_ops["get_groups"] = lambda: dict(_groups)
        # Expose the per-cell Band A/B means (current band windows) so a saved
        # session can record them in the Results snapshot.
        _explore_ops["band_means"] = _band_means
        # Per-point (banded multi-point) spectra {cell_id: {sub_idx: spectrum}} or
        # None — for the future Cell-Map / Group-Stats / ML consumers.
        _explore_ops["get_point_spectra"] = lambda: art.get("point_spectra")
        # Acquisition FL-gate label per cell {cell_id: label} (or None) — the group
        # variable for the Group Stats tab (live/dead).
        _explore_ops["get_gate_group"] = lambda: art.get("gate_group")

        def _set_external_selection(ids):
            """Select the given cell ids from another tab (Results). Mirrors a
            gate selection so the cells show red on the BF outline + the scatter
            top layer; passing an empty set clears the selection."""
            _gated.clear()
            _gated.update(int(c) for c in ids)
            _sel["cid"] = None
            _highlight_gated()
        _explore_ops["set_selection"] = _set_external_selection

        btn_build.clicked.connect(_build)
        for _s in (sA_c, sA_w, sB_c, sB_w):
            _s.valueChanged.connect(_on_spin_changed)

        _explore_windows.append(central)
        return central

    def _switch_to_targeting_setup():
        for d in _setup_docks:
            d.setVisible(False)
        for d in _analysis_windows:
            d.setVisible(False)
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

    _explore_windows = []

    def _switch_to_explore():
        for d in _setup_docks:
            d.setVisible(False)
        for d in _analysis_windows:
            d.setVisible(False)
        central = _open_explore_window()           # builds on first call
        _show_central_override(central)
        _ro_ex = _targeting_shared.get("reapply_explore_orient")
        if _ro_ex:
            from qtpy.QtCore import QTimer as _QT_roe
            _QT_roe.singleShot(0, _ro_ex)          # match Targeting flip/rotate
        _set_active_mode_style("Explore")
        # Auto-load from the currently loaded session/scan (no manual Build
        # needed); rebuilds only when the scan changed since last time.
        auto = _explore_ops.get("autobuild")
        if auto:
            auto()

    # ---- Results mode: the Analysis clustering/heatmap panel, driven by the
    # Explore tab's targeted-scan data (via the shared _make_analysis_panel) ---
    _results_windows = []
    # Holds the (empty) panel holder + ctx for the most recent Results build, so
    # _populate_results_panel can build the heavy panel into it AFTER the central
    # widget is shown (avoids a stray top-level flash during construction).
    _results_state = {"holder": None, "ctx": None, "built": False, "token": None}

    def _results_embcache_path():
        """Session-scoped cache for Results' UMAP/t-SNE coordinates. Bundled
        into the session zip on save and restored on load so the (slow)
        embeddings are not recomputed every time the dataset is reopened."""
        return root / cfg["paths"]["processed_dir"] / "results_embeddings_cache.npz"

    def _compute_results_snapshot():
        """Compute the Results-tab per-cell outputs for the currently loaded
        targeted scan so they can be persisted in the session: cell ids, Band
        A/B means, cell area, group, the PCA embedding, and default K-means
        cluster labels. Deterministic + fast (UMAP/t-SNE are not recomputed
        here — those come from the bundled embedding cache). Returns a dict of
        arrays, or None when there's no targeted data loaded."""
        import numpy as _np
        _open_explore_window()
        ab = _explore_ops.get("autobuild")
        if ab:
            try:
                ab(sync=True)   # need `art` populated on the next line
            except Exception:
                pass
        art = _explore_ops.get("get_art", lambda: None)()
        if not art or art.get("ids") is None or art.get("spectra") is None:
            return None
        ids = _np.asarray(art["ids"])
        spec = _np.asarray(art["spectra"], dtype=float)
        if ids.size == 0 or spec.size == 0:
            return None
        finite = _np.isfinite(spec).all(axis=1)
        ids_f = ids[finite]
        spec_f = spec[finite]
        if ids_f.size == 0:
            return None
        snap = {"ids": ids_f.astype(int)}
        bm = _explore_ops.get("band_means")
        if bm:
            try:
                a, b = bm()
                if a is not None and _np.asarray(a).shape[0] == finite.shape[0]:
                    snap["band_a"] = _np.asarray(a)[finite]
                    snap["band_b"] = _np.asarray(b)[finite]
            except Exception:
                pass
        area = art.get("area")
        if area is not None and _np.asarray(area).shape[0] == finite.shape[0]:
            snap["area"] = _np.asarray(area)[finite]
            snap["area_label"] = art.get("area_label", "Cell Area")
        groups = _explore_ops.get("get_groups", lambda: {})()
        snap["group"] = _np.array([groups.get(int(c), "") for c in ids_f], dtype=object)
        try:
            from sklearn.decomposition import PCA
            if spec_f.shape[0] >= 2:
                ncomp = int(min(10, spec_f.shape[0] - 1, spec_f.shape[1]))
                pca = PCA(n_components=ncomp)
                coords = pca.fit_transform(spec_f)
                snap["pca"] = coords[:, :2]
                snap["pca_var"] = pca.explained_variance_ratio_ * 100.0
                try:
                    from sklearn.cluster import KMeans
                    if spec_f.shape[0] >= 3:
                        km = KMeans(n_clusters=3, random_state=42, n_init=10)
                        snap["cluster_kmeans3"] = km.fit_predict(coords)
                except Exception:
                    pass
        except Exception:
            pass
        return snap

    def _results_snapshot_csv(snap):
        """Render a results snapshot dict to CSV text (one row per cell)."""
        import io as _io, csv as _csv
        ids = snap.get("ids")
        n = 0 if ids is None else len(ids)
        buf = _io.StringIO()
        w = _csv.writer(buf)
        has = lambda k: k in snap
        cols = ["cell_id"]
        if has("band_a"):
            cols.append("band_a_mean")
        if has("band_b"):
            cols.append("band_b_mean")
        if has("area"):
            cols.append(snap.get("area_label", "area"))
        if has("group"):
            cols.append("group")
        if has("pca"):
            cols += ["PC1", "PC2"]
        if has("cluster_kmeans3"):
            cols.append("kmeans3_cluster")
        w.writerow(cols)
        for i in range(n):
            row = [int(ids[i])]
            if has("band_a"):
                row.append(float(snap["band_a"][i]))
            if has("band_b"):
                row.append(float(snap["band_b"][i]))
            if has("area"):
                row.append(float(snap["area"][i]))
            if has("group"):
                row.append(snap["group"][i])
            if has("pca"):
                row += [float(snap["pca"][i, 0]), float(snap["pca"][i, 1])]
            if has("cluster_kmeans3"):
                row.append(int(snap["cluster_kmeans3"][i]))
            w.writerow(row)
        return buf.getvalue()

    def _open_results_window(rebuild=False):
        """Results mode (full-window): the SAME clustering + heatmap panel as
        the Analysis tab, but fed by the Explore tab's targeted-scan data.
        Layout mirrors Analysis — a cell image on the LEFT, the [Clustering,
        Heatmap] tabs on the RIGHT. Selection feeds back to this BF: clicking an
        embedding dot (or a cell) outlines it red, and an active cluster overlay
        colors the cells by cluster — the Results-side analog of how Analysis
        syncs selection onto the napari canvas."""
        if _results_windows and not rebuild:
            return _results_windows[0]

        from qtpy.QtCore import Qt as _Qt
        from qtpy.QtWidgets import (
            QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QSizePolicy,
        )
        import pyqtgraph as _pg
        import numpy as _np

        art = _explore_ops.get("get_art", lambda: None)()

        # ---- LEFT: BF + measured-cell fills (cluster / selection aware) -----
        bf_plot = _pg.PlotWidget()
        bf_plot.setBackground('w')
        bf_plot.setAspectLocked(True)
        bf_plot.invertY(True)
        bf_plot.hideAxis('left'); bf_plot.hideAxis('bottom')
        bf_plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # Hold paints until the first post-resize orient reveals the BF (see
        # _apply_results_orient) — prevents the visible orientation "catch-up".
        bf_plot.setUpdatesEnabled(False)

        from qtpy.QtCore import QTimer as _QT_rs

        # rotate() is anchored on the viewport CENTER, which isn't sized until the
        # Results widget is actually shown. Because Results rebuilds the BF fresh each
        # time (unlike Explore, which reuses an already-sized panel), applying the
        # rotate during the pre-show build is wrong, and the deferred post-resize
        # re-apply visibly "catches up". Fix: the BF's paints are suppressed at build
        # (setUpdatesEnabled(False) below) and revealed only after the first
        # POST-resize orient — so the wrong-orientation frame is never shown. The
        # `revealed` flag forces exactly ONE post-resize re-apply (same-sig calls
        # would otherwise be skipped, leaving the stale pre-show rotate).
        # `hold` keeps the BF paints suppressed until the heavy analysis panel has
        # been built, so the BF and the tabs appear TOGETHER on a rebuild rather than
        # the BF flashing in ahead of the charts. Starts held on every build; cleared
        # by _reveal_results (called after _populate_results_panel, or by the backstop
        # below so the BF can never stay permanently hidden).
        _res_orient = {"revealed": False, "hold": True}
        def _apply_results_orient(reveal=False):
            """Match Targeting Setup's Mirror H / Flip V / Rotate (shared _state) so
            the Results BF looks the same across windows. Baseline invertY=True.

            ALWAYS re-applies the transform (resetTransform + rotate) so a genuine
            resize — switching to another Results tab and back, a mode re-show, the
            window resizing — re-anchors the rotation on the CURRENT viewport centre.
            The earlier skip-if-unchanged guard left the rotation anchored about the OLD
            centre after such a resize, so the BF came back looking rotated (the 'switch
            tabs and back → rotated' bug). The settle-resize burst is coalesced by
            DEBOUNCING the resize trigger below (no shake). The paint REVEAL still waits
            for `hold` to clear (panel built) so BF + tabs appear together with no
            wrong-orientation flash."""
            _st = _targeting_shared.get("state") or {}
            _s = (bool(_st.get("view_flip_h")), bool(_st.get("view_flip_v")),
                  int(_st.get("view_rot") or 0) % 360)
            try:
                _vb = bf_plot.getViewBox()
                _vb.invertX(_s[0]); _vb.invertY(not _s[1])
                bf_plot.resetTransform()
                if _s[2]:
                    bf_plot.rotate(_s[2])
            except Exception:
                pass
            if reveal and not _res_orient["revealed"] and not _res_orient["hold"]:
                _res_orient["revealed"] = True
                try:
                    bf_plot.setUpdatesEnabled(True)
                except Exception:
                    pass

        def _reveal_results():
            """Release the hold and reveal/reapply the BF orientation — called once
            the analysis panel is built (so BF + tabs show together)."""
            _res_orient["hold"] = False
            _apply_results_orient(reveal=True)

        try:
            from qtpy.QtWidgets import QGraphicsView as _QGV_rs
            bf_plot.setTransformationAnchor(
                _QGV_rs.ViewportAnchor.AnchorViewCenter)
        except Exception:
            pass
        # Debounce: coalesce the settle-resize burst into ONE re-apply ~30 ms after the
        # last resize (no shake) while still re-anchoring the rotation on a real resize
        # (Results tab switch, mode re-show, window resize). Mirrors the Explore BF fix;
        # replaces the earlier singleShot(0) + skip-if-unchanged guard that left the
        # rotation stale after a resize (the 'switch tabs and back → rotated' bug).
        _res_orient_timer = _QT_rs(); _res_orient_timer.setSingleShot(True)
        _res_orient_timer.setInterval(30)
        _res_orient_timer.timeout.connect(lambda: _apply_results_orient(reveal=True))
        bf_plot.getViewBox().sigResized.connect(lambda *a: _res_orient_timer.start())
        _targeting_shared["reapply_results_orient"] = _reveal_results
        # Backstop: never leave the BF permanently held/hidden if the panel build is
        # slow or fails — force the reveal after a short grace period.
        _QT_rs.singleShot(700, _reveal_results)

        _bf_img = _pg.ImageItem(axisOrder='row-major', autoDownsample=True)
        bf_plot.addItem(_bf_img)
        # Overview-resolution overlays (see _redraw_bf): autoDownsample MUST stay
        # False so zooming a gigapixel mosaic never re-downsamples a full-res RGBA
        # every frame (matches the Explore tab + the _bf_img base below).
        _cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False); _cov.setZValue(5)
        bf_plot.addItem(_cov)
        _sel_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False); _sel_cov.setZValue(8)
        bf_plot.addItem(_sel_cov)

        st = _targeting_shared.get("state") or {}
        bf = st.get("bf_img"); labels = st.get("labels")
        if bf is not None:
            # Display a small overview mapped onto the full-res coordinate box
            # (like Targeting Setup) instead of building a full-res QImage of an
            # ~800 Mpx mosaic every time Results is opened — that rebuild was the
            # slow part. Reuse the contrast levels already computed at BF load;
            # fall back to a fast strided percentile if they're absent.
            from qtpy.QtCore import QRectF as _QRectF
            H, W = int(bf.shape[0]), int(bf.shape[1])
            _ds = max(1, int(_np.ceil(max(H, W) / 5000.0)))
            _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
            _lv = st.get("bf_base_levels")
            if _lv:
                lo, hi = float(_lv[0]), float(_lv[1])
            else:
                lo = float(_np.percentile(_ov, 2)); hi = float(_np.percentile(_ov, 98))
                if hi <= lo:
                    hi = lo + 1.0
            _bf_img.setOpts(autoDownsample=False)
            _bf_img.setImage(_ov, levels=(lo, hi), autoLevels=False)
            if _ds > 1:
                _bf_img.setRect(_QRectF(0.0, 0.0, float(W), float(H)))
            bf_plot.getViewBox().setRange(xRange=(0, W), yRange=(0, H), padding=0.02)
            _apply_results_orient()      # match Targeting Setup's flip/rotate

        # ---- Results-owned selection state (drives the BF above) -----------
        _sel = set()            # selected cell ids
        _sel_colors = {}        # cid -> rgba01 cluster color (set via Select-cluster)
        _grp_a = set()
        _grp_b = set()
        _scatters = []          # this context's embedding-scatter registry
        # Seed Group A/B from the Explore tab's gating so the Results plots +
        # BF reflect the same groups (the Analysis-tab analog of the global
        # group sets). Snapshot at build time; re-entering Results re-seeds.
        _ex_groups = _explore_ops.get("get_groups", lambda: {})()
        for _cid, _g in _ex_groups.items():
            (_grp_a if _g == "A" else _grp_b).add(int(_cid))

        def _redraw_bf():
            if labels is None or art is None or art.get("ids") is None:
                return
            maxL = int(labels.max())
            # Render the fills/outline at OVERVIEW resolution mapped onto the
            # full-res box (same ds as _bf_img), so zooming never re-downsamples a
            # gigapixel RGBA. Stride the label mask BEFORE the LUT lookup so every
            # allocation stays overview-sized (matches the Explore tab).
            from qtpy.QtCore import QRectF as _QRectF2
            Hh, Ww = int(labels.shape[0]), int(labels.shape[1])
            ds = max(1, int(_np.ceil(max(Hh, Ww) / 5000.0)))
            lab = labels[::ds, ::ds] if ds > 1 else labels
            lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
            for cid in art["ids"]:
                ci = int(cid)
                if 0 < ci <= maxL:
                    lut[ci] = (0, 110, 0, 150)            # measured — green
            for ci in _grp_a:
                if 0 < int(ci) <= maxL:
                    lut[int(ci)] = (180, 30, 30, 160)     # group A — red
            for ci in _grp_b:
                if 0 < int(ci) <= maxL:
                    lut[int(ci)] = (30, 70, 190, 160)     # group B — blue
            for ci in _sel:
                ci = int(ci)
                if 0 < ci <= maxL:
                    c = _sel_colors.get(ci)
                    if c is not None:                     # cluster color (rgba 0-1)
                        lut[ci] = (int(c[0] * 255), int(c[1] * 255),
                                   int(c[2] * 255), 200)
                    else:
                        lut[ci] = (0, 200, 255, 200)      # plain selection — cyan
            _cov.setImage(lut[lab])
            _cov.setRect(_QRectF2(0.0, 0.0, float(Ww), float(Hh)))
            # Red membrane outline of selected cell(s), also built on the strided
            # mask so it stays cheap; the outward dilation bias keeps a thin
            # membrane visible after downsampling.
            if _sel:
                from scipy import ndimage as _ndi
                m = _np.isin(lab, [int(i) for i in _sel])
                if m.any():
                    border = (_ndi.binary_dilation(m, iterations=2)
                              & ~_ndi.binary_erosion(m, iterations=1))
                    rgba = _np.zeros(m.shape + (4,), dtype=_np.uint8)
                    rgba[border] = (255, 0, 0, 255)
                    _sel_cov.setImage(rgba)
                    _sel_cov.setRect(_QRectF2(0.0, 0.0, float(Ww), float(Hh)))
                else:
                    _sel_cov.clear()
            else:
                _sel_cov.clear()

        def _refresh():
            # Re-style every embedding scatter for the current selection, then
            # repaint the BF — the Results analog of the Analysis refresh cascade.
            for e in list(_scatters):
                try:
                    _apply_selection_to_scatter(e, _ctx)
                except Exception:
                    pass
            _redraw_bf()
            # Mirror the selection into the Explore tab so switching back shows
            # the SAME cells highlighted on its bright field + scatter plot.
            mirror = _explore_ops.get("set_selection")
            if mirror:
                try:
                    mirror(set(_sel))
                except Exception:
                    pass

        import types as _types
        _ctx = _types.SimpleNamespace(
            get_data=(lambda: (art["spectra"], art["ids"])
                      if (art and art.get("ids") is not None
                          and art.get("spectra") is not None
                          and len(art["ids"]) > 0)
                      else (None, None)),
            wavenumbers=(art.get("wn") if art else None),
            selected=_sel,
            selected_colors=_sel_colors,
            group_a=_grp_a,
            group_b=_grp_b,
            gate_group=(art.get("gate_group") if art else None),   # acq FL gate label
            refresh=_refresh,
            scatters=_scatters,
            # Cache UMAP/t-SNE coords to a session-scoped file so reopening the
            # dataset doesn't recompute them; this file is bundled into / restored
            # from the session zip (see _save_session / _load_session).
            cache_path=_results_embcache_path,
            print_diag=None,
        )

        # Click a filled cell on the BF → toggle it in the selection.
        def _on_bf_click(ev):
            if labels is None or art is None or art.get("ids") is None:
                return
            p = bf_plot.getViewBox().mapSceneToView(ev.scenePos())
            x = int(round(p.x())); y = int(round(p.y()))
            Hh, Ww = labels.shape[0], labels.shape[1]
            if 0 <= y < Hh and 0 <= x < Ww:
                cid = int(labels[y, x])
                if cid > 0 and cid in {int(c) for c in art["ids"]}:
                    if cid in _sel:
                        _sel.discard(cid)
                    else:
                        _sel.add(cid)
                    _refresh()
            ev.accept()
        bf_plot.scene().sigMouseClicked.connect(_on_bf_click)

        _redraw_bf()

        # ---- RIGHT: empty holder for the shared Clustering + Heatmap panel --
        # We DON'T build the heavy panel here. It's built by
        # _populate_results_panel AFTER this central widget is shown, so its
        # widgets are created as children of an already-visible parent and can
        # never flash as a stray top-level window during construction.
        panel_holder = QWidget()
        _ph = QVBoxLayout(panel_holder)
        _ph.setContentsMargins(0, 0, 0, 0)
        panel_holder.setMinimumWidth(720)

        central = QWidget()
        outer = QHBoxLayout(central); outer.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(_Qt.Horizontal)
        splitter.addWidget(bf_plot)
        splitter.addWidget(panel_holder)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setSizes([1300, 820])
        outer.addWidget(splitter)

        _results_state["holder"] = panel_holder
        _results_state["ctx"] = _ctx
        _results_state["built"] = False
        _results_windows[:] = [central]   # keep alive; replace any prior build
        # Safety net: guarantee the BF is revealed (updates re-enabled) after this
        # event-loop turn — i.e. after _switch_to_results shows the widget — even if
        # sigResized never fires. Idempotent with the sigResized / reapply reveals.
        _QT_rs.singleShot(0, lambda: _apply_results_orient(reveal=True))
        return central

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
            print(f"[results] analysis panel build failed: {_rpe}", flush=True)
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
                pass

    def _results_token():
        """Signature of everything the Results view is built from — the loaded art
        (data) and the current named groups (BF fills + group displays). When this is
        unchanged, the already-built Results window can be reused (fast); when it
        differs (new band / re-segmentation / re-gating) the panel is rebuilt."""
        art = _explore_ops.get("get_art", lambda: None)() or {}
        grp = _explore_ops.get("get_groups", lambda: {})() or {}
        return (art.get("built_from"),
                tuple(sorted((int(k), str(v)) for k, v in grp.items())))

    def _switch_to_results():
        for d in _setup_docks:
            d.setVisible(False)
        for d in _analysis_windows:
            d.setVisible(False)
        # Results reads the Explore tab's `art`; make sure it's built first.
        # sync=True so a just-loaded band is fully processed before Results builds.
        _open_explore_window()
        ab = _explore_ops.get("autobuild")
        if ab:
            ab(sync=True)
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
                        pass
                try:
                    _populate_results_panel()
                finally:
                    if holder is not None:
                        try:
                            holder.setUpdatesEnabled(True)
                        except Exception:
                            pass
                    if _ro_rs:
                        _ro_rs()          # reveal the BF now the panel is ready
            QTimer.singleShot(0, _populate_then_reveal)

    def _safe_open_results():
        import traceback as _tb
        print("[Results] action triggered — switching to panel…", flush=True)
        try:
            _switch_to_results()
            print("[Results] switch call returned.", flush=True)
        except Exception as _exc:
            print(f"[Results] ERROR: {_exc}", flush=True)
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
    _help_action.triggered.connect(_switch_to_help)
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
        print("[Targeting Setup] action triggered — switching to panel…", flush=True)
        try:
            _switch_to_targeting_setup()
            print("[Targeting Setup] switch call returned.", flush=True)
        except Exception as _exc:
            print(f"[Targeting Setup] ERROR: {_exc}", flush=True)
            _tb.print_exc()

    def _safe_open_explore():
        import traceback as _tb
        print("[Explore] action triggered — switching to panel…", flush=True)
        try:
            _switch_to_explore()
            print("[Explore] switch call returned.", flush=True)
        except Exception as _exc:
            print(f"[Explore] ERROR: {_exc}", flush=True)
            _tb.print_exc()

    # Actions were created up top (so the active-mode styler can reference them);
    # wire their triggers here now that the switch fns exist.
    _targeting_setup_action.triggered.connect(_safe_open_targeting_setup)
    _explore_action.triggered.connect(_safe_open_explore)
    _results_action.triggered.connect(_safe_open_results)  # Results mode (after Explore)

    # Extend the selection-refresh cascade once more: after image / spectra /
    # scatter update, also re-style every live embedding scatter so selected
    # cells get cyan outlines on their corresponding PCA / UMAP / t-SNE dots.
    _v3_for_emb = _refresh_selection_overlay
    def _refresh_selection_overlay_v4():
        _v3_for_emb()
        for _entry in _embedding_scatters:
            _apply_selection_to_scatter(_entry)
    _refresh_selection_overlay = _refresh_selection_overlay_v4   # noqa: F841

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
        pass

    # ========================================================================
    # LEGACY MENU CLEANUP — hide (do NOT remove) menubar tabs we no longer use
    # ========================================================================
    # The menubar now exposes File · Targeting Setup · Explore · Results · Help
    # as the user-facing entry points. The six tabs below are HIDDEN to declutter
    # the UI but kept fully wired, so the decision is fully reversible:
    #
    #     View, Layers, Plugins, Window   — napari built-ins (unused in this
    #                                       workflow)
    #     Setup, Analysis                 — OLD custom modes, superseded by
    #                                       Targeting Setup / Explore / Results
    #
    # NOTE FOR LATER DEVELOPMENT: these are only HIDDEN, not deleted. Once we're
    # confident they're unneeded, the Setup/Analysis actions (and their
    # _switch_to_setup / _switch_to_analysis handlers) can be removed outright;
    # the napari built-ins would stay (they're napari's, not ours). Until then,
    # "Show Hidden Menus" in the File menu brings them all back for the session.
    _LEGACY_HIDDEN_TITLES = {"view", "layers", "plugins", "window"}
    _hidden_menu_actions = []
    try:
        # napari built-ins — matched by (static) title.
        for _a in _menubar.actions():
            if _a.text().replace("&", "").strip().lower() in _LEGACY_HIDDEN_TITLES:
                _a.setVisible(False)
                _hidden_menu_actions.append(_a)
        # Setup / Analysis (OLD custom modes) — hide via their direct action
        # handles, NOT by title: the active-mode styler prefixes the active one's
        # label with a "● " bullet (e.g. "● Setup"), so a title match would miss
        # whichever mode is currently active.
        for _legacy_act in (_setup_action, _analysis_action):
            _legacy_act.setVisible(False)
            _hidden_menu_actions.append(_legacy_act)
    except Exception as _exc:
        print(f"[menu-cleanup] could not hide legacy menus: {_exc}", flush=True)

    # Unhide escape hatch — a toggle at the bottom of the File menu. Session-only
    # (the tabs hide again on next launch). Added to _session_acts so the File
    # menu's prune-on-show (_prune_file_menu) keeps it visible.
    if _file_menu is not None and _hidden_menu_actions:
        def _toggle_hidden_menus():
            _make_visible = not _hidden_menu_actions[0].isVisible()
            for _act in _hidden_menu_actions:
                _act.setVisible(_make_visible)
            _unhide_act.setText(
                "Hide Extra Menus" if _make_visible else "Show Hidden Menus")
            print(f"[menu-cleanup] legacy menus "
                  f"{'shown' if _make_visible else 'hidden'}.", flush=True)
        _unhide_sep = _file_menu.addSeparator()
        _unhide_act = _file_menu.addAction("Show Hidden Menus",
                                           _toggle_hidden_menus)
        try:
            _session_acts.add(_unhide_sep)
            _session_acts.add(_unhide_act)
        except Exception:
            pass

    # Land on Targeting Setup at startup (instead of the default Setup view).
    try:
        _switch_to_targeting_setup()
    except Exception as _exc:
        print(f"[startup] could not open Targeting Setup: {_exc}", flush=True)

    # Everything is built and Targeting Setup is showing — reveal the
    # fully-built window, then drop the splash. The window was created hidden
    # (show=False) so the user never saw the blank canvas during startup.
    _t_mark("ALL panels/docks/analysis tabs built; revealing window")
    try:
        # Open maximized (fills the screen) rather than at the 1800x1050 restore
        # size. showMaximized() both shows and maximizes the hidden window.
        viewer.window._qt_window.showMaximized()
    except Exception as _exc:
        print(f"[startup] window show failed: {_exc}", flush=True)
        try:
            viewer.show()
        except Exception:
            pass
    # Re-assert the custom window icon AFTER the window is shown — napari can set
    # its own icon on show, which would otherwise win over the earlier assignment.
    try:
        import os as _os_ic2
        if _os_ic2.path.exists(_icon_path):
            from qtpy.QtGui import QIcon as _QIcon2
            viewer.window._qt_window.setWindowIcon(_QIcon2(_icon_path))
    except Exception:
        pass
    if _splash is not None:
        try:
            _splash.close()
        except Exception:
            pass

    _t_mark("window shown; entering napari event loop (STARTUP DONE)")
    # napari swapped sys.excepthook for its GUI notifier while building the
    # Viewer — re-chain crash-log capture on top so both keep working.
    try:
        _wrap_excepthook()
    except Exception:
        pass
    napari.run()
    # Clean exit: napari.run() returned normally (the user closed the window). Mark
    # it so a real crash — a "session start" with no matching "session end" — is
    # unambiguous in logs/crash.log, vs a normal close.
    try:
        _write_session_end()
    except Exception:
        pass


if __name__ == "__main__":
    main()
