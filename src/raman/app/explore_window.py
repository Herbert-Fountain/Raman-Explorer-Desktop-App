"""explore_window.py — the Explore mode (full-window) as a controller class (roadmap E13, stage C).

`ExploreWindow` is the extracted `napari_explorer.main()._open_explore_window` (~2000 lines): the
Explore-mode central widget — a bright-field / cell view on the LEFT and the targeted-scan scatter +
gating controls on the RIGHT, feeding the WITec point-list export and the Results tab.

The builder's former inner functions have since been flattened into ``ExploreWindow`` methods (the
``_recompute_scatter`` / ``_build_cells`` / ``_apply_gate`` / … family defined above ``open()``). ``open()``
itself no longer holds nested closures: it builds the Qt widgets and wires their signals to those methods
(plus a handful of small connection lambdas). The band-build's former ``_ExBuildSignals`` QObject was
retired in the threading-standardization migration; it now runs via ``qt_worker.run_task`` (see
``_build_from_band_results``). Only the eight `main()`-captures (symtable-verified: ``cfg``, ``viewer``,
``_cluster_palette``, ``_explore_ops``, ``_precompute_embeddings``, ``_targeting_bridge``,
``_targeting_shared`` and the ``_explore_windows`` singleton) are read inside ``open()``, so it opens with a
capture-binding preamble that rebinds them from ``self`` to locals. All eight are read-only in this scope, so
the preamble locals are never shadowed.

The ``_explore_windows`` singleton registry is owned by the instance (nothing outside the builder ever
referenced it). ``_explore_ops`` is mutated in place (``_explore_ops["set_selection"] = ...``) — it is
the SAME dict backing ``main()``'s ``ExploreDataSource`` bridge, so that wiring is preserved.

``main()`` keeps a thin ``_open_explore_window`` delegator so all three call sites are unchanged.
"""
from __future__ import annotations

from raman.analysis import round_filter as _rf

from typing import TYPE_CHECKING, Any, Callable

from raman.core.app_logging import get_logger as _get_logger
from raman.core.rgba_overlay import RGBA_LEVELS as _RGBA_LEVELS

if TYPE_CHECKING:  # PEP 563: every annotation below is a string, so none of this runs at runtime
    import napari
    import pyqtgraph as pg
    from qtpy.QtCore import QTimer
    from qtpy.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QGroupBox,
        QLabel,
        QLineEdit,
        QPushButton,
        QWidget,
    )

    from raman.session.raman_dataset import RamanDataset

_logger = _get_logger("explore")


#: The three readings of the SAME Band A numbers the heat map offers, ``(key, the label the operator
#: sees)``. "One Colour per Cell" is first, hence the default, so nothing changes for anyone who does
#: not ask for more. Which INTERPOLATOR the gradient uses is a separate, visible control
#: (``cell_field_map.SPARSE_INTERPOLATORS``), shown only in gradient mode — the assumption belongs in
#: front of the operator, not in a config file.
HEAT_MODES = (
    ("cell", "One Colour per Cell"),
    ("points", "Measured Points"),
    ("gradient", "Within-Cell Gradient"),
)
#: Diameter, in DEVICE pixels, of the constant-size ring that marks a measured point. It is a LOCATOR:
#: at a whole-well view it covers ~70 image px (~66 µm at 0.93 µm/px), which is 51x the laser spot's
#: diameter, so it is drawn hollow — no filled area ever carries a measurement's colour — and it is
#: hidden altogether where it would be wider than the gaps it marks (:func:`locator_ring_fits`).
POINT_LOCATOR_RING_PX = 7
#: How wide a locator ring may be, as a fraction of the spacing between the points it locates. At the
#: planner's own spacing (8.4 px on a 32 x 26 px cell) a whole-well ring is 8x too wide: seven opaque
#: rings then cover the cell completely and the field underneath is invisible — measured in the real
#: app, the gradient and Measured Points rendered to a mean |dRGB| of 0.15/255 over the same canvas.
MAX_RING_SPACING_FRACTION = 0.5
#: The percentile of the drawn values that becomes the TOP of the colour scale in the per-point modes.
#: A per-point value is a single acquisition, not a seven-point mean, so its maximum is ~6x more
#: outlier-sensitive than the per-cell maximum was: measured on the real Band A values of
#: docs/reference-data, one point at 10x the bulk left the bulk of the data in the bottom 10 % of the
#: colorbar, against 63 % for the per-cell means. Everything above the percentile is drawn at the top
#: colour and COUNTED in the standing note — the same robust stretch ``cell_field_map._levels`` uses.
HEAT_VMAX_PERCENTILE = 99.0
#: The levels EVERY RGBA overlay is drawn with — the byte range, because an RGBA array is already in
#: display bytes and pyqtgraph otherwise stretches it by 255/brightest-byte-present. Imported rather
#: than defined here: the identical defect was live in the Results window's own overlay (auto-levelled
#: to [0, 190] by whichever group colours happened to be named), so the constant and the static guard
#: that holds every module to it now live in :mod:`raman.core.rgba_overlay`, which keeps the measured
#: numbers for both windows.
RGBA_LEVELS = _RGBA_LEVELS


def locator_ring_fits(ring_image_px, spacing_px, fraction=MAX_RING_SPACING_FRACTION):
    """Is a constant-size locator ring of ``ring_image_px`` (its diameter in IMAGE pixels at the
    current zoom) still locating the measurements spaced ``spacing_px`` apart, rather than swallowing
    them? ``spacing_px`` of None (nothing drawn, or one point) means there is no claim to hide."""
    if not spacing_px or not ring_image_px:
        return True
    return float(ring_image_px) <= float(fraction) * float(spacing_px)


class ExploreWindow:
    """Builds the Explore-mode central widget. Singleton per instance: the first ``open()`` builds and
    registers the widget; later calls return the same one (matching the original ``_open_explore_window``)."""

    # ── declared instance attributes (external review D6: explicit, typed contract) ──
    # Annotations ONLY — no assignments, no code — so runtime behaviour is unchanged (with
    # ``from __future__ import annotations`` every annotation is a PEP-563 string that is never
    # evaluated). This block documents + type-checks the ~72 ``self._X`` attributes ExploreWindow
    # assigns across ``__init__`` and ``open()``. Qt / pyqtgraph / napari ship no type stubs, so
    # those annotations collapse to ``Any`` under ``--ignore-missing-imports``; they are kept for
    # human readers and to pin the naming convention.

    # ── ctor-injected core (__init__) ───────────────────────────────────────────
    _cfg: dict[str, Any]                        # config mapping: preprocessor_from_config(self._cfg)
    _viewer: "napari.Viewer"                    # napari has no stubs -> effectively Any
    _cluster_palette: list[Any]                 # indexed for (r,g,b,a): palette[idx % len(palette)]
    _explore_ops: dict[str, Any]                # op registry, mutated in place (_explore_ops["autobuild"]=)
    _precompute_embeddings: Callable[..., Any]  # ctor-injected callable (NOT a method stub)
    _targeting_bridge: Any                      # bridge object; read via .state (unknown concrete type)
    _targeting_shared: dict[str, Any]           # shared-bridge dict (["reapply_explore_orient"]=)
    _explore_windows: list[Any]                 # singleton registry (= []; .append)

    # ── Qt widgets (open()) — typed by naming convention ────────────────────────
    _hdr: "QLabel"
    _lbl_status: "QLabel"
    _lbl_counts: "QLabel"
    _spec_lbl: "QLabel"
    _scat_lbl: "QLabel"
    _fl_count_lbl: "QLabel"
    _lbl_export: "QLabel"
    _btn_heatmap: "QPushButton"
    _chk_show_spec: "QCheckBox"
    _chk_include_blanks: "QCheckBox"           # DISPLAY-only "Include Blanks" toggle (was "Subtract background")
    _chk_combine: "QCheckBox"
    _btn_gate: "QPushButton"                   # gating controls, promoted so the blank-lockout can disable them
    _btn_name_group: "QPushButton"
    _btn_reset_grp: "QPushButton"
    _grp_name_edit: "QLineEdit"
    _neg_tgt_w: "QCheckBox"
    _neg_excl_w: "QCheckBox"
    _pos_tgt_w: "QCheckBox"
    _pos_excl_w: "QCheckBox"
    _cmap_combo: "QComboBox"
    _heat_mode_combo: "QComboBox"              # HEAT_MODES chooser beside the heat-map toggle
    _interp_combo: "QComboBox"                 # which interpolator the within-cell gradient uses
    _lbl_interp: "QLabel"
    _interp_row: "QWidget"                     # the interpolation chooser's own row, off the header
    _lbl_field: "QLabel"                       # standing within-cell-map provenance note
    _cbar_widget: "object"                     # the colorbar's own GraphicsLayoutWidget (tooltip host)
    _fl_combo: "QComboBox"
    _sA_c: "QDoubleSpinBox"
    _sA_w: "QDoubleSpinBox"
    _sB_c: "QDoubleSpinBox"
    _sB_w: "QDoubleSpinBox"
    _neg_name_w: "QLineEdit"
    _pos_name_w: "QLineEdit"
    _neg_limit_w: "QLineEdit"                   # _mk_limit(...) -> QLineEdit
    _pos_limit_w: "QLineEdit"                   # _mk_limit(...) -> QLineEdit
    _bands_box: "QGroupBox"
    _fl_box: "QGroupBox"
    _cbar_container: "QWidget"
    _row_gate: "QWidget"                        # _row(...) -> QWidget
    _row_grp: "QWidget"                         # _row(...) -> QWidget
    _row_grp2: "QWidget"                        # _row(...) -> QWidget
    _well_row: "QWidget"                        # "Well" chooser row; hidden on an image with no wells
    _well_combo: "QComboBox"                    # All wells + each named well of the slide (itemData = id)
    _well_count_lbl: "QLabel"                   # "312 cells in B5" (+ a downsample note when one applies)
    _sat_lbl: "QLabel"                          # camera-saturation note under the dot plot

    # ── pyqtgraph plot widgets + scene items (open()) ───────────────────────────
    _bf_plot: "pg.PlotWidget"
    _spec_plot: "pg.PlotWidget"
    _bg_spec_plot: "pg.PlotWidget"             # NEW "Background Spectra" plot (blanks only), below the cell plot
    _bg_spec_lbl: "QLabel"
    _scat_plot: "pg.PlotWidget"
    _ex_bf: "pg.ImageItem"
    _ex_cov: "pg.ImageItem"
    _ex_sel_cov: "pg.ImageItem"
    _ex_blanks: "pg.ScatterPlotItem"
    _scat: "pg.ScatterPlotItem"
    _scat_top: "pg.ScatterPlotItem"
    _scat_blanks: "pg.ScatterPlotItem"         # orange SQUARES: blank band-means on the two-band scatter
    _cbar: "pg.ColorBarItem"
    _spec_curve: "pg.PlotDataItem"             # spec_plot.plot(...) -> PlotDataItem
    _regA: "pg.LinearRegionItem"
    _regB: "pg.LinearRegionItem"
    _bg_regA: "pg.LinearRegionItem"            # linked band windows mirrored onto the Background Spectra plot
    _bg_regB: "pg.LinearRegionItem"
    _bg_curves: list[Any]                      # per-blank overlay curves on the Background Spectra plot
    _blank_spectra: Any                        # (n_blank, n_wn) preprocessed blank matrix, or None
    _include_blanks: bool                      # DISPLAY toggle state (show blanks); NOT a subtraction
    _gate_tooltips: dict[Any, Any]             # widget -> its normal tooltip, restored when the lockout lifts
    _hist: "pg.BarGraphItem"
    _hist_h: "pg.BarGraphItem"
    _thr_line: "pg.InfiniteLine"
    _thr_drag_cancelled: bool                  # the line's next "finished" signal is a right-click cancel
    _thr_preview: dict | None                  # cid -> group the dragged line's release would write
    _pt_curves: list[Any]                      # per-point overlay pool (= []; PlotDataItems)

    # ── plain state (dicts / sets / list / timer / dataset) ─────────────────────
    _art: "RamanDataset"                       # live analysis dataset (dict-like MutableMapping)
    _band_timer: "QTimer"
    _sync: dict[str, Any]                      # {"on": bool} re-entrancy guard
    _sel: dict[str, Any]                       # {"cid": ...} current selection
    _groups: dict[Any, Any]                    # cid -> user-typed group name
    _gated: set[Any]                           # cids currently inside the polygon gate
    _gate: dict[str, Any]                      # polygon-gate state machine
    _axis_state: dict[str, Any]                # {"x":..., "y":...} scatter axes
    _view_mode: dict[str, Any]                 # {"mode": "raman"/"cells"/None}
    _heat: dict[str, Any]                      # heatmap {"on","name","vmin","vmax"}
    _brush_cache: dict[Any, Any]               # color -> QBrush reuse cache
    _hist_fit: dict[str, Any]                  # histogram view-fit hints
    _build_busy: dict[str, Any]                # async band-build busy state
    _AXIS_MENU: list[tuple[str, str]]          # (key, label) scatter-axis menu
    _well_sel: dict[str, Any]                  # {"well": id | None (All wells), "img": weakref to its BF,
                                               #  "drawn": the (x0, y0, w, h, ds) window last drawn}
    _bf_levels: Any                            # (lo, hi) the last build drew the bright field with
    _outline_ids: set[Any]                     # cids the selection outline currently traces
    _view_memo: dict[str, Any]                 # name -> (value key, value): per-cell well / saturation

    #: Longest side, in drawn pixels, of the bright field / fills / outline Explore draws. The whole slide
    #: is strided down to it (a gigapixel RGBA re-downsampled per zoom frame was the old hang); one well
    #: fits inside it and is drawn at full resolution.
    _VIEW_LONG_SIDE_PX = 5000
    #: A pixel of the FL plane at least this fraction of its integer ceiling is at the camera's saturation
    #: limit -- the same 98 % cut estimate_flatfield uses to drop saturated pixels from its background.
    _SATURATION_FRACTION = 0.98
    #: The saturation note also counts the cells with at least this share of their readout pixels saturated.
    _HEAVILY_SATURATED_SHARE = 0.25

    def __init__(self, *, cfg, viewer, cluster_palette, explore_ops,
                 precompute_embeddings, targeting_bridge, targeting_shared):
        self._cfg = cfg
        self._viewer = viewer
        self._cluster_palette = cluster_palette
        self._explore_ops = explore_ops
        self._precompute_embeddings = precompute_embeddings
        self._targeting_bridge = targeting_bridge
        self._targeting_shared = targeting_shared
        # Singleton registry — was a main() local; nothing outside the builder referenced it.
        self._explore_windows = []
        # One well at a time: the chosen well (None = All wells) and the image it was chosen on.
        self._well_sel = {"well": None, "img": None, "drawn": None}
        self._bf_levels = None
        self._outline_ids = set()
        self._view_memo = {}

    def _get_cmap(self, name):
        import matplotlib
        try:
            return matplotlib.colormaps[name]          # mpl ≥ 3.5
        except Exception:
            import matplotlib.cm as _cm
            return _cm.get_cmap(name)


    def _limit_val(self, w):
        t = w.text().strip()
        try:
            return int(t) if t else 0            # empty → 0 → no cap
        except ValueError:
            return 0


    def _set_limit(self, w, n):
        try:
            n = int(n or 0)
        except (TypeError, ValueError):
            n = 0
        w.blockSignals(True)
        w.setText(str(n) if n > 0 else "")       # 0 → blank
        w.blockSignals(False)


    def _as_float(self, v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return float("nan")


    def _reveal_path(self, p):
        """Open the OS file browser at `p`'s folder, selecting the file if it exists — so the freshly-exported
        point list is easy to find. Returns the folder that was opened (or None). The one reveal
        (``targeting_common.reveal_in_file_manager``), so its off switch covers this export too."""
        from raman.targeting import targeting_common as _tc
        return _tc.reveal_in_file_manager(p)


    def _fl_cid_to_name_expl(self):
        """``{cid: current display name}`` for the three color slots, read from the bridged targeting
        state's channel RECORDS (a present color's typed stain name, else its slot label) — never from
        Targeting's row widgets, which a Remove may have deleted. Same map as
        GatingMixin._fl_cid_to_name. Used on the MAIN thread to translate the cid-keyed per-cell
        readouts into a name-keyed art['fl'] for display."""
        from raman.imaging import fl_slots as _fls_e
        _fl = (self._targeting_bridge.state or {}).get("fl") or {}
        out = {s.cid: s.label for s in _fls_e.SLOTS}
        out.update(_fls_e.cid_to_name(_fl))
        return out


    def _get_pg_cmap(self, name):
        import pyqtgraph as _pg
        try:
            return _pg.colormap.get(name, source='matplotlib')
        except Exception:
            try:
                return _pg.colormap.getFromMatplotlib(name)
            except Exception:
                return _pg.colormap.get('viridis')


    def _current_fl_channel(self):
        """The current FL channel's DISPLAY NAME (art['fl'] is name-keyed)."""
        return self._fl_combo.currentText().strip() if self._fl_combo.count() else None


    def _current_fl_cid(self):
        """The current FL channel's STABLE id (cid) from the combo itemData — the key for
        _state['fl']['gates']. id-exact (survives renames; unambiguous for duplicate names)."""
        if not self._fl_combo.count():
            return None
        _d = self._fl_combo.currentData()
        return str(_d) if _d is not None else None


    def _ex_hide_busy(self):
        _b = getattr(self, "_ex_busy", None)
        if _b is not None:
            _b.close()


    def _region_to_spins(self, region, c_spin, w_spin):
        if self._sync["on"]:
            return
        lo, hi = region.getRegion()
        self._sync["on"] = True
        c_spin.setValue(round(0.5 * (lo + hi)))
        w_spin.setValue(round(max(1.0, 0.5 * abs(hi - lo))))
        self._sync["on"] = False
        # Mirror the just-moved band window onto the linked Background Spectra plot LIVE during the drag
        # (the spin-driven redraw is suppressed by the sync guard above, so do it here directly).
        self._apply_spins_to_bg_regions()
        self._band_timer.start()          # debounced light recompute (no BF fills)


    def _clear_gate(self):
        for k in ("roi", "line", "dots"):
            if self._gate[k] is not None:
                self._scat_plot.removeItem(self._gate[k]); self._gate[k] = None
        self._gate["mode"] = "idle"; self._gate["verts"] = []


    def _saved_stain_threshold(self, ch):
        """The Live/Dead stain threshold the user set on the FL gate for the current channel
        (persisted in _state['fl']['gates'] keyed by cid), or None if none set. Used only for
        the exploratory '% stained' readout in _group_fl_summary."""
        try:
            _cid = self._current_fl_cid()
            _g = (((self._targeting_bridge.state or {}).get("fl") or {})
                  .get("gates") or {}).get(_cid) or {}
            _t = _g.get("thresholds")
            return float(_t[0]) if _t else None
        except Exception:
            return None


    def _sync_fl_combo(self, names):
        """Repopulate the Fluorescence Gate channel combo (itemData = cid), KEEPING the color that was
        selected when it is still listed — a rebuild (new readouts, a well refresh) must not silently
        move the gate line to another stain. With nothing selected yet, the color whose gate is used
        for targeting is preferred; else the first color."""
        _prev = self._current_fl_cid()
        if _prev is None:
            _gc = ((self._targeting_bridge.state or {}).get("fl") or {}).get("gate_channel")
            _prev = str(_gc) if _gc is not None else None
        self._fl_combo.blockSignals(True)
        self._fl_combo.clear()
        _fc = self._art.get("fl_cid") or {}
        for n in names:
            self._fl_combo.addItem(n, _fc.get(n))     # itemData = stable channel id (cid)
        if _prev is not None:
            _i = self._fl_combo.findData(_prev)
            if _i >= 0:
                self._fl_combo.setCurrentIndex(_i)
        self._fl_combo.blockSignals(False)


    def _refresh_export_summary(self):
        from raman.imaging import fl_channels as _flce
        # Keep Targeting Setup's authoritative export preview (with the landmark-
        # hull clip + total point count) in sync with the gate drawn here. That
        # preview is the single source of truth; this label reports only the
        # GATE-level selection (it deliberately does NOT recompute the exported
        # count, which depends on the hull clip that only the planner applies).
        try:
            self._targeting_bridge.refresh_export_preview()
        except Exception:
            pass
        from raman.imaging import fl_slots as _flse
        st = self._targeting_bridge.state or {}
        cells = [c for c in (st.get("mosaic_cells") or [])
                 if not c.get("excluded")]
        fl = st.get("fl") or {}
        _tail = (" — Targeting Setup shows the final export (after the "
                 "landmark-hull clip) and the total point count.")
        if not cells or not (fl.get("gates") or {}):
            self._lbl_export.setText("")
            return
        # Only the gate chosen for targeting selects cells — describe THAT one, by color.
        gates = _flse.gates_for_targeting(fl)
        if not gates:
            self._lbl_export.setText(
                "No fluorescence gate is used for targeting — all eligible cells will be targeted. "
                "Release the threshold line on a color, or choose a gate in Targeting Setup."
                + _tail)
            return
        _head = f"Gate used for targeting: {_flse.channel_label(fl, next(iter(gates)))}. "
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
            self._lbl_export.setText(_head + "Gated: " + ", ".join(parts) + _tail)
        else:
            self._lbl_export.setText(
                _head + f"No group marked 'target' — {len(cells)} gated-in cell(s)." + _tail)


    def _on_export_targets(self):
        try:
            msg = self._targeting_bridge.export_targets()
        except Exception as exc:                  # incl. file-write failures
            msg = f"ERROR: export failed — {exc}"
        if msg is None:            # callback not published — Targeting Setup never opened
            self._lbl_status.setText("Export unavailable — open Targeting Setup once.")
            self._lbl_status.setStyleSheet("color: #b00;"); return
        # On success (not an ERROR block or a "Cancelled" hull-drop decline),
        # open the output folder (file selected) so it's easy to find.
        _blocked = msg.startswith("ERROR") or msg.startswith("Cancelled")
        _copies = [] if _blocked else ((self._targeting_bridge.state or {}).get("witec_handoff") or [])
        if _copies:            # the file WITec is given, in For WITec, shown selected (2026-10-20)
            from raman.targeting.witec_folder import status_line as _wsl
            self._reveal_path(_copies[0])
            msg = msg + "\n" + _wsl(_copies)
        elif not _blocked:
            _p = (self._targeting_bridge.state or {}).get("point_list_path")
            if _p:
                _folder = self._reveal_path(_p)
                if _folder:
                    msg = msg + f"\nSaved in {_folder} (opened)."
        self._lbl_status.setText(msg)
        self._lbl_status.setStyleSheet("color: #b00;" if msg.startswith("ERROR")
                                 else "color: black;")
        # The placed blank spots are shown on the Explore BF (orange squares) only while Include Blanks
        # is on — the toggle is the single gate for the blank overlay now (requirement 5).
        self._refresh_blank_overlay()


    def _ex_show_busy(self, msg):
        """Small app-modal busy dialog parented to the MAIN window (stable position regardless of
        which panel is active). Best-effort. Routed through the shared ``dialogs.Busy`` — the one
        busy indicator for the app (see targeting_window._show_loading)."""
        try:
            # During a session load the load dialog is the ONE unified progress indicator; a second
            # (autobuild) busy would stack on top of it. Suppress ours while that flag is up.
            if (self._targeting_bridge.state or {}).get("_suppress_busy"):
                return
        except Exception:
            _logger.debug("suppress-busy check during load", exc_info=True)
        try:
            from raman.app import dialogs
            if getattr(self, "_ex_busy", None) is None:
                self._ex_busy = dialogs.Busy(self, title="Working")
            self._ex_busy.show(msg)
        except Exception:
            _logger.debug("showing the busy/working progress dialog", exc_info=True)


    def _start_gate(self):
        import pyqtgraph as _pg
        if getattr(self, "_include_blanks", False):
            # Data-integrity lockout: never let a gate be drawn while background spectra are on screen.
            self._lbl_status.setText("Gating is locked while Include Blanks is on — turn it off to gate.")
            self._lbl_status.setStyleSheet("color:#aa4400;"); return
        if self._art["ids"] is None:
            self._lbl_status.setText("Build the scan first."); return
        self._clear_gate()
        self._gate["mode"] = "drawing"; self._gate["verts"] = []
        self._gate["line"] = _pg.PlotCurveItem(pen=_pg.mkPen('orange', width=2))
        self._gate["dots"] = _pg.ScatterPlotItem(size=8, brush=_pg.mkBrush('orange'))
        self._scat_plot.addItem(self._gate["line"]); self._scat_plot.addItem(self._gate["dots"])
        self._lbl_status.setText("Gate: click to add points, double-click to close.")
        self._lbl_status.setStyleSheet("color: #aa4400;")


    def _group_fl_summary(self):
        """One-line Live/Dead comparison of the Raman-defined groups — median FL
        and % above the stain threshold per group — or '' when there's no FL join
        or no groups yet. Exploratory only; the rigorous comparison is Group Stats."""
        from raman.analysis import group_fl as _gfl
        _fl = self._art.get("fl") or {}
        _ch = self._current_fl_channel()
        _ids = self._art.get("ids")
        if not _fl or not _ch or _ch not in _fl or _ids is None or not self._groups:
            return ""
        try:
            _summ = _gfl.group_fl_summary(_ids, _fl[_ch], self._groups,
                                          self._saved_stain_threshold(_ch))
            return _gfl.format_group_fl_summary(_ch, _summ)
        except Exception:
            return ""


    def _on_combine_toggled(self, checked):
        # Export-time preference (not part of the gate math); stash on the
        # shared state so the Targeting-side exporter can read it.
        import collections.abc as _cabc
        st = self._targeting_bridge.state
        # _state is now an AppState (a MutableMapping, not a dict) — the check must accept both
        # (a plain dict too, for the pre-publish defensive-placeholder case). E11 dict-view shim.
        if isinstance(st, _cabc.MutableMapping):
            st.setdefault("fl", {})["combine_export"] = bool(checked)
        self._refresh_export_summary()

    def _row(self, *widgets):
        from qtpy.QtWidgets import QWidget, QHBoxLayout
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
        for x in widgets:
            h.addWidget(x)
        return w


    def _apply_explore_orient(self):
        """Mirror the Explore BF view to match Targeting Setup's Mirror H /
        Flip V / Rotate (stored in the shared _state) so the BF looks the same
        across windows. Baseline invertY=True (image origin top-left).

        Always re-applies (resetTransform + rotate) so the rotation is re-anchored
        on the CURRENT viewport — a genuine resize (e.g. the heatmap colorbar
        appearing) must re-anchor, or the rotation is left about the old centre and
        the image looks rotated. The shake from many settle-resize fires is handled
        NOT by skipping (which broke resize re-anchoring) but by DEBOUNCING the
        resize trigger below into a single apply."""
        _st = self._targeting_bridge.state or {}
        _s = (bool(_st.get("view_flip_h")), bool(_st.get("view_flip_v")),
              int(_st.get("view_rot") or 0) % 360)
        try:
            _vb = self._bf_plot.getViewBox()
            _vb.invertX(_s[0]); _vb.invertY(not _s[1])
            self._bf_plot.resetTransform()
            if _s[2]:
                self._bf_plot.rotate(_s[2])
        except Exception:
            _logger.debug("applying brightfield view orientation failed", exc_info=True)
        # Re-enable painting: the switch handler freezes the BF plot BEFORE showing Explore (via
        # hold_explore_paint) so the un-oriented frame never flashes; the first painted frame is the
        # oriented one. Idempotent on the resize-debounce path (already enabled there).
        try:
            self._bf_plot.setUpdatesEnabled(True)
        except Exception:
            _logger.debug("re-enabling brightfield paint after orient failed", exc_info=True)

    def _update_counts(self):
        """Live 'Cells imaged: N · Cell spectra: M · Blank spectra: B' from the band
        results. Blanks stay OUT of the cell-spectra count (they are not cells) but are
        reported alongside it: whether a measured background exists at all was previously
        invisible until the operator ticked the subtract toggle and got a refusal, so a
        session acquired with no blanks looked identical to one acquired with them."""
        import numpy as _np
        st = self._targeting_bridge.state or {}
        _br = st.get("band_results")
        if _br is None:
            self._lbl_counts.setText(""); return
        _nc = int(_np.asarray(getattr(_br, "cell_ids", [])).size)
        _ps = getattr(_br, "point_spectra", None) or {}
        _ns = sum(len(_subs) for (_k, _cid), _subs in _ps.items() if _k == "cell")
        _nb = sum(len(_subs) for (_k, _cid), _subs in _ps.items() if _k == "blank")
        self._lbl_counts.setText(f"Cells imaged: {_nc} · Cell spectra: {_ns} · "
                                 f"Blank spectra: {_nb}")


    def _clear_pt_overlay(self):
        """Remove the per-point overlay curves from spec_plot. Called wherever
        the spectrum is blanked so the faint traces never linger after a rebuild
        / gate / axis change (they otherwise self-heal only on the next click)."""
        for _cv in self._pt_curves:
            self._spec_plot.removeItem(_cv)
        self._pt_curves.clear()

    def _on_toggle_spec_viewer(self, _checked):
        # Only meaningful in Raman mode (in cells mode the label/plot and this
        # checkbox are hidden anyway). Collapse/expand just the spectrum viewer.
        self._spec_lbl.setVisible(bool(_checked))
        self._spec_plot.setVisible(bool(_checked))

    # The "Log fluorescence axis" option was removed (operator request): the axis is always linear.
    # These stay as constant-False predicates so the scatter / threshold-line paths that queried them
    # keep working without a widget, rather than threading the removal through every call site.
    def _fl_log_x(self):
        return False


    def _fl_log_y(self):
        return False


    def _mk_limit(self, tip):
        # A QLineEdit (not a spinbox) so it can be genuinely EMPTY by default —
        # empty = no cap, shown as a faint "all" placeholder. (A QSpinBox can't
        # render blank; the stage-coordinate boxes use QLineEdit for the same
        # reason.)
        from qtpy.QtWidgets import QLineEdit
        from qtpy.QtGui import QIntValidator as _QIntVal
        le = QLineEdit(); le.setMaximumWidth(56)
        le.setValidator(_QIntVal(0, 1000000, le))
        le.setPlaceholderText("all"); le.setToolTip(tip)
        return le


    def _gate_row(self, lbl, name_w, excl_w, tgt_w, limit_w):
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel(lbl)); h.addWidget(name_w)
        h.addWidget(excl_w); h.addWidget(tgt_w)
        h.addWidget(QLabel("max")); h.addWidget(limit_w)
        h.addStretch(1)                          # trailing slack: widgets stay
        return w                                 # left-packed, never clip right

    def _band_means(self):
        import numpy as _np
        if self._art["spectra"] is None or self._art["spectra"].size == 0:
            return None, None
        wn, sp = self._art["wn"], self._art["spectra"]
        mA = (wn >= self._sA_c.value() - self._sA_w.value()) & (wn <= self._sA_c.value() + self._sA_w.value())
        mB = (wn >= self._sB_c.value() - self._sB_w.value()) & (wn <= self._sB_c.value() + self._sB_w.value())
        # float64 accumulator over the float32-stored spectra (store-float32/compute-float64):
        # keeps the band-mean scatter + the exported Results band_a/band_b columns double-precision.
        a = sp[:, mA].mean(axis=1, dtype=_np.float64) if mA.any() else _np.zeros(sp.shape[0])
        b = sp[:, mB].mean(axis=1, dtype=_np.float64) if mB.any() else _np.zeros(sp.shape[0])
        return a, b


    def _group_color(self, name, groups=None):
        """Stable RGB for a group NAME, shared by the scatter points and the
        BF fills so the two views always agree. Colors are assigned by the
        name's rank among the currently-defined group names (sorted), cycling
        through the cluster palette so an unlimited number of named groups
        each get a distinct color. ``groups`` ranks among another cid -> name
        map instead (a threshold drag's preview, _point_brushes)."""
        names = sorted(set((self._groups if groups is None else groups).values()))
        try:
            idx = names.index(name)
        except ValueError:
            idx = len(names)
        r, g, b, _a = self._cluster_palette[idx % len(self._cluster_palette)]
        return (int(r), int(g), int(b))

    def _brush(self, rgba):
        import pyqtgraph as _pg
        b = self._brush_cache.get(rgba)
        if b is None:
            b = _pg.mkBrush(*rgba); self._brush_cache[rgba] = b
        return b


    def _update_colorbar(self):
        """Update the ColorBarItem's colormap + value range."""
        cm = self._get_pg_cmap(self._heat["name"])
        try:
            self._cbar.setColorMap(cm)
        except Exception:
            try:
                self._cbar.setCmap(cm)        # older pyqtgraph
            except Exception:
                _logger.debug("colorbar colormap update failed on older pyqtgraph fallback", exc_info=True)
        try:
            self._cbar.setLevels((float(self._heat["vmin"]), float(self._heat["vmax"])))
        except Exception as _exc:
            _logger.debug(f"[Explore] colorbar level update failed: {_exc}")
        # ... and WHAT the scale is of. The label is baked in at construction, so a mode that shows a
        # different quantity (a single measurement, or an interpolation between measurements) has to
        # rewrite it or the colorbar would keep claiming "mean per cell".
        try:
            self._cbar.setLabel("left", self._cbar_text())
            self._cbar_widget.setToolTip(self._cbar_tooltip())
        except Exception:
            _logger.debug("colorbar label update failed", exc_info=True)

    # ── One well at a time (2026-09-21) ───────────────────────────────────────────────────────────────
    # A slide of wells is shown whole at an overview stride, or ONE well at full resolution with a dot
    # plot of only its cells. The choice is a VIEW: the data, the gate and every export are unchanged.

    def _memo(self, name, key, compute):
        """``compute()``, cached under ``name`` for as long as ``key`` -- a VALUE (bytes, reprs), never an
        id() -- is unchanged. Keeps per-cell lookups off the 60 fps threshold-line drag."""
        hit = self._view_memo.get(name)
        if hit is not None and hit[0] == key:
            return hit[1]
        val = compute()
        self._view_memo[name] = (key, val)
        return val

    @staticmethod
    def _mosaic_by_id(st):
        """``{cell id: mosaic cell}`` over the segmentation, every cell (excluded ones too)."""
        out = {}
        for c in st.get("mosaic_cells") or []:
            try:
                out[int(c.get("id"))] = c
            except (TypeError, ValueError):
                continue
        return out

    @staticmethod
    def _well_sort_key(well):
        """Natural order for the chooser: A2 before A10 (the one rule, raman.session.plate_layout)."""
        from raman.session.plate_layout import well_sort_key
        return well_sort_key(well)

    def _cell_wells(self):
        """Object array over ``art['ids']``: each cell's well id, or None for a cell in no well; None when
        the image has no wells.

        Membership is the app's ONE rule, not a second one: the cell's own ``well`` tag when it carries
        one, else ``capture_split.stamp_wells`` -- its centre inside the well's box and, on a slide of
        circles, its disc -- over the SAME segmentation cells the export stamps. A cell without a mosaic
        record falls back to the art's centroid. Cached on the ids, centroids and well geometry by value,
        so an edit to the wells in Targeting Setup is seen on the next redraw without any rebuild."""
        import numpy as _np
        st = self._targeting_bridge.state or {}
        regions = st.get("slide_regions") or {}
        ids = self._art.get("ids")
        if ids is None or not regions:
            return None
        shapes = st.get("slide_region_wells") or None
        n = len(ids)
        xs, ys = self._art.get("xs"), self._art.get("ys")
        xs = _np.full(n, _np.nan) if xs is None else _np.asarray(xs, dtype=float)
        ys = _np.full(n, _np.nan) if ys is None else _np.asarray(ys, dtype=float)
        key = (_np.asarray(ids).tobytes(), xs.tobytes(), ys.tobytes(),
               repr(sorted(regions.items())), repr(sorted((shapes or {}).items())))

        def _compute():
            from raman.session.capture_split import stamp_wells as _stamp
            by_id = self._mosaic_by_id(st)
            rows = [by_id.get(int(cid)) or {"x": xs[k], "y": ys[k]} for k, cid in enumerate(ids)]
            stamped = _stamp(rows, regions, shapes)
            return _np.array([r.get("well") or s.get("well") for r, s in zip(rows, stamped)], dtype=object)
        return self._memo("wells", key, _compute)

    def _well_mask(self):
        """Bool mask over ``art['ids']`` of the chosen well's cells, or None for All wells."""
        import numpy as _np
        well = self._well_sel["well"]
        if well is None:
            return None
        wells = self._cell_wells()
        return None if wells is None else _np.asarray(wells == well, dtype=bool)

    def _view_window(self, H, W):
        """``(x0, y0, w, h, ds)``: the window of the H x W image Explore draws, and its stride, in IMAGE px.

        All wells: the whole image, strided so its long side is at most ``_VIEW_LONG_SIDE_PX`` -- exactly
        the overview Explore has always drawn. A chosen well: its box clipped to the image (the crop rule
        everywhere else, ``capture_split.clip_box``), at FULL resolution unless its own long side exceeds
        the same budget, and then strided only as much as that needs."""
        import math
        box = None
        well = self._well_sel["well"]
        if well is not None:
            roi = ((self._targeting_bridge.state or {}).get("slide_regions") or {}).get(well)
            if roi is not None:
                from raman.session.capture_split import clip_box as _clip
                box = _clip(roi, W, H)
        x0, y0, w, h = box if box is not None else (0, 0, int(W), int(H))
        ds = max(1, int(math.ceil(max(h, w) / float(self._VIEW_LONG_SIDE_PX))))
        return int(x0), int(y0), int(w), int(h), ds

    def _draw_bf_view(self, bf, ov=None):
        """Draw the bright field in the window ``_view_window`` picks. ``ov`` is the whole-slide overview
        when a build already made it. The drawn array is mapped onto its box in IMAGE pixels on EVERY
        draw -- ds == 1 included, because setImage never resets the item's transform -- so the view, the
        fills, the selection outline and a click all share ONE frame, the full image's, whichever window
        is on screen (a well's crop sits at its origin; nothing downstream subtracts it)."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF
        if bf is None or self._bf_levels is None:
            return
        x0, y0, w, h, ds = self._view_window(int(bf.shape[0]), int(bf.shape[1]))
        if ov is None:
            ov = _np.ascontiguousarray(bf[y0:y0 + h:ds, x0:x0 + w:ds])
        self._ex_bf.setOpts(autoDownsample=False)
        self._ex_bf.setImage(ov, levels=self._bf_levels, autoLevels=False)
        self._ex_bf.setRect(_QRectF(float(x0), float(y0), float(w), float(h)))
        self._bf_plot.getViewBox().setRange(xRange=(x0, x0 + w), yRange=(y0, y0 + h), padding=0.02)
        self._well_sel["drawn"] = (x0, y0, w, h, ds)

    def _sync_well_chooser(self):
        """Refill the Well chooser from the slide's named wells (``slide_regions``) and hide it on an image
        with none. A NEW bright field -- a different image object, held by weak reference so a replaced
        slide is not kept alive -- resets the choice to All wells; the same image keeps it (a rebuild, a
        return to this tab). A chosen well no longer on the slide falls back to All wells. Returns True
        when the choice changed."""
        import weakref
        st = self._targeting_bridge.state or {}
        bf = st.get("bf_img")
        prev = self._well_sel["well"]
        ref = self._well_sel.get("img")
        if ref is None or ref() is not bf:
            self._well_sel["well"] = None
            try:
                self._well_sel["img"] = weakref.ref(bf)
            except TypeError:                  # no image, or a type without weak references
                self._well_sel["img"] = None
        wells = sorted(st.get("slide_regions") or {}, key=self._well_sort_key)
        if self._well_sel["well"] not in wells:
            self._well_sel["well"] = None
        combo = self._well_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("All wells", None)
        for w in wells:
            combo.addItem(str(w), w)
        combo.setCurrentIndex(0 if self._well_sel["well"] is None
                              else max(0, combo.findData(self._well_sel["well"])))
        combo.blockSignals(False)
        self._well_row.setVisible(bool(wells))
        return self._well_sel["well"] != prev

    def _on_well_changed(self, _index=None):
        """The operator chose a well, or All wells."""
        self._well_sel["well"] = self._well_combo.currentData()
        self._show_well_view()

    def _show_well_view(self):
        """Redraw everything the Well choice decides: the image window, the fills and selection outline in
        it, the dot plot and the split readout. Never the gate -- the threshold line stays ONE line for the
        whole slide -- and never the data."""
        bf = (self._targeting_bridge.state or {}).get("bf_img")
        if bf is not None:
            self._draw_bf_view(bf)
            self._apply_explore_orient()
        self._redraw_bf_fills()
        self._set_selection_outline(self._outline_ids)
        self._recompute_scatter()
        self._refresh_split_label()
        self._fit_view_to_axes()

    def _split_text(self, yv, t, nneg, npos):
        """The threshold readout: the slide-wide split (``nneg`` / ``npos`` over every cell, under the ONE
        line) and, with a well chosen, that well's own split under the SAME line beside it."""
        import numpy as _np
        from raman.analysis import gating as _gating
        neg = self._neg_name_w.text().strip() or "negative"
        pos = self._pos_name_w.text().strip() or "positive"
        txt = f"{nneg} {neg}  /  {npos} {pos}   (line = {t:.1f})"
        m = self._well_mask()
        if m is not None:
            _, _, wpos, wneg = _gating.threshold_split(_np.asarray(yv)[m], _np.asarray(self._art["ids"])[m], t)
            txt += f"   ·   {self._well_sel['well']}: {wneg} {neg} / {wpos} {pos}"
        return txt

    def _refresh_split_label(self):
        """Re-state the split for the line where it stands, WITHOUT re-gating: a change of well must not
        move, re-apply or re-save the slide's one threshold."""
        if not self._thr_line.isVisible() or self._art.get("ids") is None:
            return
        _, yv = self._axis_values(self._axis_state["y"])
        if yv is None:
            return
        t = float(self._thr_line.value())
        if self._fl_log_y():                              # line is in log10 units
            t = 10.0 ** t
        from raman.analysis import gating as _gating
        _, _, npos, nneg = _gating.threshold_split(yv, self._art["ids"], t)
        self._fl_count_lbl.setText(self._split_text(yv, t, nneg, npos))

    def _saturated_shares(self):
        """Float array over ``art['ids']``: the share of the pixels each cell's readout for the shown colour
        averaged that are at the camera's saturation limit (at least ``_SATURATION_FRACTION`` of the FL
        plane's integer ceiling -- 65,535 for a 16-bit capture). Any such pixel makes the cell's mean a
        lower bound, whatever the mean itself is. The pixels are the readout's own: the cell's outline
        shifted by the alignment offset the readouts were sampled at (their provenance; else the channel's
        offset), rasterised by the same ``fl_channels.compute_cell_readouts``. NaN for a cell with no
        readout or no outline. None when not knowable: no colour, no plane loaded, or a float plane,
        which has no ceiling. DISPLAY only."""
        import numpy as _np
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        ch, cid = self._current_fl_channel(), self._current_fl_cid()
        ids = self._art.get("ids")
        vals = (self._art.get("fl") or {}).get(ch) if ch else None
        if ids is None or cid is None or vals is None:
            return None
        st = self._targeting_bridge.state or {}
        fl = st.get("fl") or {}
        try:
            plane = _fls.plane(fl, cid)
        except (TypeError, ValueError):                   # a cid that is not a colour slot
            return None
        dt = getattr(plane, "dtype", None)
        if dt is None or not _np.issubdtype(dt, _np.integer):
            return None
        # An integer cut (64,225 for 16 bits) keeps the whole-plane comparison in the plane's own dtype.
        cut = int(_np.ceil(self._SATURATION_FRACTION * float(_np.iinfo(dt).max)))
        prov = (fl.get("readout_flatfield") or {}).get(cid)
        off = prov.get("offset") if isinstance(prov, dict) else None
        if off is None:
            off = (_fls.channel(fl, cid) or {}).get("offset")
        try:
            off = (int(off[0]), int(off[1]))
        except (TypeError, ValueError, IndexError):
            off = (0, 0)
        vals = _np.asarray(vals, dtype=float)
        _vb = (_fls.channel(fl, cid) or {}).get("valid_box")     # the file's own pixels, not its padding
        _vb = tuple(int(v) for v in _vb) if _vb else None
        key = (cid, cut, tuple(plane.shape), off, _vb, _np.asarray(ids).tobytes(), vals.tobytes())

        def _compute():
            by_id = self._mosaic_by_id(st)
            cells = [by_id[int(i)] for i in ids if int(i) in by_id]
            share = {int(k): v for k, v in
                     _flc.compute_cell_readouts(cells, plane >= cut, offset=off, valid_box=_vb).items()}
            out = _np.array([share.get(int(i), _np.nan) for i in ids], dtype=float)
            return _np.where(_np.isfinite(vals), out, _np.nan)
        return self._memo("saturation", key, _compute)

    def _refresh_well_notes(self):
        """The chooser's count line ("312 cells in B5", plus the stride when the well had to be strided)
        and the saturation note under the dot plot, both for the cells the plot shows."""
        import numpy as _np
        m = self._well_mask()
        txt = ""
        if m is not None:
            n = int(m.sum())
            txt = f"{n} cell{'' if n == 1 else 's'} in {self._well_sel['well']}"
            bf = (self._targeting_bridge.state or {}).get("bf_img")
            ds = 1 if bf is None else self._view_window(int(bf.shape[0]), int(bf.shape[1]))[4]
            if ds > 1:
                txt += (f" — image shown at 1/{ds} resolution: the well is larger than "
                        f"{self._VIEW_LONG_SIDE_PX:,} px")
        self._well_count_lbl.setText(txt)
        share = None
        if "fluor" in (self._axis_state["x"], self._axis_state["y"]):
            share = self._saturated_shares()
        if share is not None and m is not None:
            share = share[m]
        n_sat = 0 if share is None else int(_np.sum(share > 0))            # NaN compares False
        n_heavy = 0 if share is None else int(_np.sum(share >= self._HEAVILY_SATURATED_SHARE))
        if n_sat == 1:
            self._sat_lbl.setText("1 cell has pixels at the camera's saturation limit"
                                  + (" (a quarter or more of it)" if n_heavy else "")
                                  + " — its fluorescence is a lower bound.")
        elif n_sat:
            self._sat_lbl.setText(f"{n_sat:,} cells have pixels at the camera's saturation limit"
                                  + (f" ({n_heavy:,} with a quarter or more of the cell)" if n_heavy else "")
                                  + " — their fluorescence is a lower bound.")
        self._sat_lbl.setVisible(bool(n_sat))

    def _set_selection_outline(self, ids):
        """Trace the membrane (label boundary) of the given cells over the
        BF; clears the overlay when nothing is selected. Built at OVERVIEW
        resolution and mapped onto the full-res box (like the fills) so a
        selection never forces a full-res re-downsample on every zoom. Drawn in the Well choice's window
        (``_view_window``): one well is traced at full resolution."""
        import numpy as _np
        self._outline_ids = {int(i) for i in (ids or ())}   # redrawn as-is when the well changes
        labels = (self._targeting_bridge.state or {}).get("labels")
        if labels is None or not ids:
            self._ex_sel_cov.clear(); return
        from scipy import ndimage as _ndi
        from qtpy.QtCore import QRectF as _QRectF
        H, W = int(labels.shape[0]), int(labels.shape[1])
        x0, y0, w, h, ds = self._view_window(H, W)
        lab = labels[y0:y0 + h:ds, x0:x0 + w:ds]
        sel = _np.isin(lab, [int(i) for i in ids])
        if not sel.any():
            self._ex_sel_cov.clear(); return
        # Dilate/erode on the SMALL (overview) mask. One overview pixel spans
        # `ds` full-res px, so a couple of iterations already give a bold
        # outward halo; the outward bias keeps a thin membrane visible after
        # striding, without hiding the cell interior.
        border = (_ndi.binary_dilation(sel, iterations=2)
                  & ~_ndi.binary_erosion(sel, iterations=1))
        rgba = _np.zeros(sel.shape + (4,), dtype=_np.uint8)
        rgba[border] = (255, 0, 0, 255)        # red selection outline
        self._ex_sel_cov.setImage(rgba, levels=RGBA_LEVELS)
        self._ex_sel_cov.setRect(_QRectF(float(x0), float(y0), float(w), float(h)))


    def _apply_spins_to_regions(self):
        self._sync["on"] = True
        self._regA.setRegion((self._sA_c.value() - self._sA_w.value(), self._sA_c.value() + self._sA_w.value()))
        self._regB.setRegion((self._sB_c.value() - self._sB_w.value(), self._sB_c.value() + self._sB_w.value()))
        self._sync["on"] = False
        self._apply_spins_to_bg_regions()

    def _apply_spins_to_bg_regions(self):
        """Mirror the two band windows onto the linked Background Spectra plot so a band move (spin or a
        drag of the cell-plot region) shifts the SAME cm⁻¹ window on both spectral plots (requirement 3).
        The bg regions are non-movable and carry no connected slots, so setting them needs no sync guard."""
        _ra = getattr(self, "_bg_regA", None)
        if _ra is None:
            return
        self._bg_regA.setRegion((self._sA_c.value() - self._sA_w.value(),
                                 self._sA_c.value() + self._sA_w.value()))
        self._bg_regB.setRegion((self._sB_c.value() - self._sB_w.value(),
                                 self._sB_c.value() + self._sB_w.value()))

    def _blank_band_means(self):
        """(band-A mean, band-B mean) per collected BLANK spectrum, computed on the SAME preprocessed
        representation and the SAME band windows as the cells (``_band_means``) — so the two are directly
        comparable on the two-band scatter. ``(None, None)`` when no blanks were collected."""
        import numpy as _np
        sp = getattr(self, "_blank_spectra", None)
        wn = self._art.get("wn")
        if sp is None or wn is None or len(sp) == 0:
            return None, None
        wn = _np.asarray(wn)
        mA = (wn >= self._sA_c.value() - self._sA_w.value()) & (wn <= self._sA_c.value() + self._sA_w.value())
        mB = (wn >= self._sB_c.value() - self._sB_w.value()) & (wn <= self._sB_c.value() + self._sB_w.value())
        a = sp[:, mA].mean(axis=1, dtype=_np.float64) if mA.any() else _np.zeros(sp.shape[0])
        b = sp[:, mB].mean(axis=1, dtype=_np.float64) if mB.any() else _np.zeros(sp.shape[0])
        return a, b

    def _blank_axis_values(self, key):
        """Blank band-means placed in the SAME floored coordinates the cell dots use for this axis, so the
        orange squares line up with the cell cloud. Only ``band_a`` / ``band_b`` have a blank value — a
        blank is not a cell, so it has no area / fluorescence. ``None`` = 'no blank value for this axis'.

        The floor shift is derived from the CELLS (the same ``-min`` translation ``_display_floor`` applies
        in ``_axis_values``); applying the cells' shift — not the blanks' own — keeps both series in one
        coordinate frame."""
        import numpy as _np
        if key not in ("band_a", "band_b"):
            return None
        ba, bb = self._blank_band_means()
        ca, cb = self._band_means()
        bv = ba if key == "band_a" else bb
        cv = ca if key == "band_a" else cb
        if bv is None or cv is None:
            return None
        cv = _np.asarray(cv, dtype=float)
        fin = cv[_np.isfinite(cv)]
        shift = -float(fin.min()) if fin.size and float(fin.min()) < 0 else 0.0
        return _np.asarray(bv, dtype=float) + shift

    def _redraw_bg_spectra(self):
        """(Re)draw the Background Spectra plot: one faint orange curve per collected blank spectrum, plus
        a bolder orange mean, on the cell wavenumber axis. Cleared (and a no-op) unless Include Blanks is
        on. Display-only — reads the preprocessed ``_blank_spectra`` the build computed, never the data."""
        import numpy as _np
        import pyqtgraph as _pg
        for _cv in getattr(self, "_bg_curves", []):
            self._bg_spec_plot.removeItem(_cv)
        self._bg_curves = []
        _old_txt = getattr(self, "_bg_empty_text", None)
        if _old_txt is not None:
            self._bg_spec_plot.removeItem(_old_txt)
            self._bg_empty_text = None
        if not self._include_blanks:
            return
        sp = getattr(self, "_blank_spectra", None)
        wn = self._art.get("wn")
        if sp is None or wn is None or len(sp) == 0:
            # Small indicator so the empty plot explains itself (Herb: if none collected, say so).
            _txt = _pg.TextItem("No blanks collected in this session", color=(170, 68, 0),
                                anchor=(0.5, 0.5))
            self._bg_spec_plot.addItem(_txt)
            try:
                _rng = self._bg_spec_plot.getViewBox().viewRange()
                _txt.setPos((_rng[0][0] + _rng[0][1]) / 2.0, (_rng[1][0] + _rng[1][1]) / 2.0)
            except Exception:
                _txt.setPos(0.0, 0.0)
            self._bg_empty_text = _txt
            return
        for _row in sp:
            _cv = self._bg_spec_plot.plot(wn, _row, pen=_pg.mkPen((255, 140, 0, 120), width=1))
            self._bg_curves.append(_cv)
        _mean = _pg.mkPen((200, 90, 0), width=2)
        _cvm = self._bg_spec_plot.plot(wn, _np.asarray(sp, dtype=float).mean(axis=0), pen=_mean)
        _cvm.setZValue(10)
        self._bg_curves.append(_cvm)

    def _sync_bg_plot_visibility(self):
        """The Background Spectra plot is shown only when Include Blanks is on AND there is Raman (band)
        data to compare against — a cells-only (BF+FL) view has no spectra, so the plot stays hidden."""
        _show = bool(self._include_blanks) and self._view_mode.get("mode") == "raman"
        self._bg_spec_lbl.setVisible(_show)
        self._bg_spec_plot.setVisible(_show)

    def _refresh_blank_overlay(self):
        """Orange squares on the Overview BF marking WHERE the ACTUALLY-COLLECTED blanks were acquired —
        shown only while Include Blanks is on. A placed ``blank_px`` position is drawn only if a blank was
        really MEASURED there: its stable id (``blank_ids`` on the shared state, kept parallel to
        ``blank_px``) must be in ``_blank_ids_collected``, the set of blank ids present in the merged
        ``point_spectra``. Placed-but-uncollected positions are never drawn (Herb) — so a session with
        blanks placed but none collected shows no squares, and the Background Spectra plot says so."""
        if not getattr(self, "_include_blanks", False):
            self._ex_blanks.setData([], [])
            return
        _collected = getattr(self, "_blank_ids_collected", None) or set()
        _st = self._targeting_bridge.state or {}
        _bpx = _st.get("blank_px") or []
        _bids = _st.get("blank_ids") or []
        _pts = [(x, y) for _i, (x, y) in enumerate(_bpx)
                if (_bids[_i] if _i < len(_bids) else None) in _collected]
        self._ex_blanks.setData([x for x, y in _pts], [y for x, y in _pts])

    def _apply_blank_lockout(self):
        """Data-integrity lockout (requirement 4): while Include Blanks is on, DISABLE every gating /
        group-creating control on the two-band scatter so a background spectrum can never be pulled into
        a group used downstream. Each disabled control's tooltip explains why (refusals explain
        themselves); the original tooltips are restored when the lockout lifts. Also cancels an
        in-progress polygon draw."""
        locked = bool(getattr(self, "_include_blanks", False))
        _reason = ("Disabled while Include Blanks is on: gating is locked so a background spectrum can "
                   "never be grouped into a population used downstream. Turn Include Blanks off to gate.")
        for _w in (self._btn_gate, self._btn_name_group, self._btn_reset_grp, self._grp_name_edit):
            _w.setEnabled(not locked)
            _w.setToolTip(_reason if locked else self._gate_tooltips.get(_w, ""))
        if locked and self._gate["mode"] == "drawing":
            self._clear_gate()

    def _on_toggle_include_blanks(self, checked):
        """DISPLAY-only toggle. Shows/hides the collected blank spectra (Background Spectra plot, orange
        squares on the scatter + the BF) and locks gating while they are shown. It does NOT subtract:
        the co-primary RAW background subtraction is a separate build input (``subtract_background``) that
        this control deliberately no longer touches, so nothing here rebuilds or alters the analysis."""
        self._include_blanks = bool(checked)
        self._apply_blank_lockout()
        self._sync_bg_plot_visibility()
        self._redraw_bg_spectra()
        self._refresh_blank_overlay()
        self._recompute_scatter()
        _n = 0 if getattr(self, "_blank_spectra", None) is None else len(self._blank_spectra)
        if self._include_blanks:
            if _n:
                self._lbl_status.setText(f"Include Blanks on — showing {_n} background spectra (orange). "
                                         "Gating is locked while blanks are shown.")
            else:
                self._lbl_status.setText("Include Blanks on — this view has no collected blank spectra "
                                         "to show.")
            self._lbl_status.setStyleSheet("color:#aa4400;")


    def _fit_view_to_axes(self):
        """Refit the scatter view for the current axes (one-shot). A Cell Count
        histogram scales its COUNT axis tightly to the tallest bar (a little
        headroom) so e.g. 2.4k cells don't sit at the bottom of a 20k-tall
        axis; its metric axis is fit to the histogram's data span. A normal
        scatter (no count axis) uses pyqtgraph's generic autoRange. Explicit
        ranges are used for the histogram because generic autoRange can be
        polluted by a leftover threshold line sitting at a large FL value."""
        try:
            ca = self._hist_fit.get("count_axis")
            if ca == "y":
                self._scat_plot.setXRange(self._hist_fit["m_lo"], self._hist_fit["m_hi"], padding=0.03)
                self._scat_plot.setYRange(0.0, self._hist_fit["count_hi"], padding=0.0)
            elif ca == "x":
                self._scat_plot.setXRange(0.0, self._hist_fit["count_hi"], padding=0.0)
                self._scat_plot.setYRange(self._hist_fit["m_lo"], self._hist_fit["m_hi"], padding=0.03)
            else:
                self._scat_plot.getViewBox().autoRange()
        except Exception:
            _logger.debug("fitting scatter/histogram axis ranges failed", exc_info=True)


    def _point_brushes(self, scatter):
        base = (90, 90, 90, 170) if scatter else (0, 180, 0, 170)
        sel = self._gated if self._gated else (
            {int(self._sel["cid"])} if self._sel["cid"] is not None else set())
        # While the threshold line is being dragged the dots preview the groups its release will write
        # (_apply_threshold); any other time they show the named groups as they are.
        _live, _line = getattr(self, "_thr_preview", None), getattr(self, "_thr_line", None)
        groups = _live if (_live is not None and _line is not None and _line.moving) else self._groups
        out = []
        for cid in self._art["ids"]:
            ci = int(cid)
            if ci in sel:
                out.append(self._brush((255, 0, 0, 255)))          # selected → red
            else:
                g = groups.get(ci)
                if g:
                    r, gg, bb = self._group_color(g, groups)
                    out.append(self._brush((int(r), int(gg), int(bb), 220)))
                else:
                    out.append(self._brush(base))
        return out


    # ── Heat-map MODE: one colour per cell, the measured points, or a within-cell field ───────────
    #
    # "Heatmap: Band A" has always coloured each cell with ONE value — the mean of its points. Herb
    # collects about seven points per cell, so that mean throws away every bit of within-cell
    # structure the acquisition paid for. These three methods add the other two readings of the SAME
    # numbers, on the same colour scale and the same colorbar, and they are deliberately honest about
    # the difference: the measured points are drawn ON TOP of an interpolated field, and the standing
    # note under the plots says how much of the picture is measurement and how much is interpolation.

    def _heat_mode(self):
        """The heat-map mode key, defaulting to today's one-colour-per-cell.

        Read through ``.get`` on purpose: ``restore_transient_state`` does ``_heat.clear()`` then
        ``update(snapshot)``, so a snapshot taken by a session saved before this feature leaves
        ``_heat`` with no ``"mode"`` key at all."""
        m = str(self._heat.get("mode") or "cell")
        return m if m in dict(HEAT_MODES) else "cell"

    def _heat_interp(self):
        """Which interpolator the within-cell gradient uses (``cell_field_map.SPARSE_INTERPOLATORS``).
        Same ``.get`` reasoning as :meth:`_heat_mode` — an old snapshot carries no such key."""
        from raman.analysis import cell_field_map as _cfm
        k = str(self._heat.get("interp") or "krige")
        return k if k in _cfm.SPARSE_INTERPOLATORS else "krige"

    def _sync_heat_controls(self):
        """Point the mode + interpolation choosers at ``_heat``, grey them out while the heat map is
        off, and show the interpolation chooser only where it means something."""
        combo = self._heat_mode_combo
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(self._heat_mode())))
        combo.blockSignals(False)
        icombo = self._interp_combo
        icombo.blockSignals(True)
        icombo.setCurrentIndex(max(0, icombo.findData(self._heat_interp())))
        icombo.blockSignals(False)
        on = bool(self._heat.get("on"))
        combo.setEnabled(on)
        gradient = self._heat_mode() == "gradient"
        for w in (self._lbl_interp, icombo):
            w.setEnabled(on)
            w.setVisible(gradient)
        self._interp_row.setVisible(gradient)

    def _on_heat_mode_changed(self, _index=None):
        self._heat["mode"] = self._heat_mode_combo.currentData() or "cell"
        self._sync_heat_controls()
        if self._heat.get("on"):
            self._redraw_bf_fills()

    def _on_interp_changed(self, _index=None):
        self._heat["interp"] = self._interp_combo.currentData() or "krige"
        if self._heat.get("on") and self._heat_mode() == "gradient":
            self._redraw_bf_fills()

    def _heat_scope_ids(self):
        """The cell ids the current view colours — every built cell, or only the chosen well's."""
        import numpy as _np
        ids = _np.asarray(self._art["ids"], dtype=int)
        _wm = self._well_mask()
        return set(int(c) for c in (ids[_wm] if _wm is not None else ids))

    def _heat_rgba_many(self, values, vmin, vmax, alpha=190):
        """THE one colour rule, vectorised: ``(K, 4)`` uint8 for a 1-D array of intensities — the
        chosen colormap over ``(vmin, vmax)``, clipped, truncated to bytes, at ``alpha``. Every heat
        surface goes through this (the per-point spots, the field raster, and ``_heat_rgba`` for a
        single value), so a pixel and a spot of the same intensity cannot be different colours."""
        import numpy as _np
        v = _np.asarray(values, dtype=float).reshape(-1)
        span = (float(vmax) - float(vmin)) or 1.0
        t = _np.clip((v - float(vmin)) / span, 0.0, 1.0)
        out = (_np.asarray(self._get_cmap(self._heat["name"])(t)) * 255).astype(_np.uint8)
        out[:, 3] = int(alpha)
        # A non-finite value is NOT a measurement and must draw nothing. matplotlib already returns
        # (0, 0, 0, 0) for NaN, but forcing the alpha back up would turn "no value" into opaque black —
        # pixel-identical to the bottom of magma (0, 0, 4). Same rule as the single-value _heat_rgba.
        bad = ~_np.isfinite(v)
        if bad.any():
            out[bad] = 0
        return out

    def _heat_rgba(self, v, vmin, vmax, alpha=190):
        """``_heat_rgba_many`` for one value. A non-finite one is fully transparent — it must draw
        NOTHING rather than read as the bottom of the colorbar."""
        import numpy as _np
        if v is None or not _np.isfinite(float(v)):
            return (0, 0, 0, 0)
        return tuple(int(c) for c in self._heat_rgba_many([v], vmin, vmax, alpha)[0])

    def _rgba_heat_field(self, field, vmin, vmax, alpha=190):
        """RGBA (H, W, 4) uint8 of a per-pixel scalar field. NaN (no measurement behind that pixel) is
        fully transparent.

        Only the FINITE pixels are colour-mapped. That is a performance decision with a measured
        reason: the drawn window is ~6.8 M pixels of which only ~0.7 M are cell interior, and mapping
        the whole window pushed a redraw over a second (a matplotlib colormap over 6.8 M values
        materialises a 6.8 M x 4 float64 intermediate, ~216 MB)."""
        import numpy as _np
        f = _np.asarray(field, dtype=float)
        rgba = _np.zeros(f.shape + (4,), dtype=_np.uint8)
        fin = _np.isfinite(f)
        if fin.any():
            rgba[fin] = self._heat_rgba_many(f[fin], vmin, vmax, alpha)
        return rgba

    def _laser_spot_px(self, spot_um=1.3):
        """The laser spot's TRUE diameter in image pixels, for the true-size point overlay. Falls back
        to one pixel on an image with no micron scale (honest: no scale, no claim)."""
        from raman.imaging.image_scale import measurement_scale as _ms
        umpp = _ms(self._targeting_bridge.state or {})[0]
        if not umpp:
            return 1.0
        return max(0.5, float(spot_um) / float(umpp))

    def _heat_positions(self):
        """The :class:`~raman.analysis.point_positions.ResolvedPositions` of this build's points.

        Memoized on VALUES (the built-art fingerprint) — never on an object id — and DELIBERATELY not
        on the band window: where a point is has nothing to do with which Raman shift is being shown,
        and resolving ~2,100 positions walks the whole segmentation. Sharing one memo with the band
        scalar made a single arrow-key step on the Band A centre cost 525 ms in the real app."""
        from raman.analysis import point_positions as _pp
        from raman.imaging.image_scale import measurement_scale as _ms

        def _compute():
            st = self._targeting_bridge.state or {}
            return _pp.resolve_point_positions(
                point_spectra=self._art.get("point_spectra") or {},
                recorded=self._art.get("point_xy"),
                mosaic_cells=st.get("mosaic_cells"), band_npts=st.get("band_npts"),
                cell_band=(st.get("band_plan") or {}).get("cell_band"),
                exported_seg_signature=st.get("exported_point_seg"),
                # The scale the EXPORT placed with (see point_positions.resolve_point_positions).
                um_per_px=_ms(st)[0])

        return self._memo("heat_positions", (str(self._art.get("built_from")),), _compute)

    def _heat_point_field(self):
        """``(ResolvedPositions, {cid: (xy, scalar)})`` for the per-point heat modes.

        The positions come from :meth:`_heat_positions`; only the band SCALAR is memoized on the Band A
        window here. The scalar is ``cell_field_map.located_points``, i.e. the same
        mean-over-the-band-window that ``_band_means`` gives the per-cell mode, so the two modes cannot
        disagree about the chemistry."""
        from raman.analysis import cell_field_map as _cfm
        res = self._heat_positions()
        key = (str(self._art.get("built_from")), float(self._sA_c.value()), float(self._sA_w.value()))

        def _compute():
            return _cfm.located_points(self._art.get("point_spectra") or {}, res.positions,
                                       self._art["wn"], float(self._sA_c.value()),
                                       float(self._sA_w.value()))

        return res, self._memo("heat_point_scalar", key, _compute)

    def _draw_heat_spots(self, pts, vmin, vmax):
        """The measured points themselves, at their planned pixels, on the same colour scale.

        TWO items, because one cannot do both jobs: ``_ex_pts_true`` is sized in DATA units to the
        real ~1.3 µm laser spot (1.4 px at this project's scale — the honest footprint, which becomes
        readable as the operator zooms in), and ``_ex_pts`` is a constant-on-screen ring that makes
        the points findable at a whole-well view.

        The ring is a LOCATOR and is drawn as one: its measurement's colour goes in its PEN and it has
        NO brush, so the only filled mark on screen is the one sized to the spot that was actually
        measured. A filled 7-device-pixel disc at a whole-well view spans ~70 image px (~66 µm), which
        is 2,565x the area of the 1.3 µm spot whose value it would have been carrying — and the seven
        discs of one cell would overlap into a single blob whose colour is whichever point was painted
        last. :meth:`_sync_point_spot_scale` hides the ring entirely where it would be wider than the
        gaps it marks, and the standing note then says to zoom in.

        Pens are built directly rather than through ``_brush``: a continuous colour per point would
        otherwise grow that cache without bound as the band window is dragged.
        """
        import numpy as _np
        import pyqtgraph as _pg
        xs, ys, vals = [], [], []
        for _cid, (xy, scalar) in pts.items():
            for (px, py), v in zip(xy, scalar):
                xs.append(float(px))
                ys.append(float(py))
                vals.append(float(v))
        # One colormap call for every point, then ONE QBrush per distinct colour. A fresh mkBrush per
        # point cost ~7 ms per redraw at 2,100 points and grew the shared brush cache without bound as
        # the band window was dragged; the local cache is bounded by the colormap's own 256 levels.
        cols = self._heat_rgba_many(vals, vmin, vmax, 255) if vals else _np.zeros((0, 4), _np.uint8)
        cache, brushes, pens = {}, [], []
        for row in cols:
            key = (int(row[0]), int(row[1]), int(row[2]), int(row[3]))
            hit = cache.get(key)
            if hit is None:
                hit = cache[key] = (_pg.mkBrush(*key), _pg.mkPen(*key, width=1))
            brushes.append(hit[0])
            pens.append(hit[1])
        self._ex_pts.setData(xs, ys, pen=pens)                 # hollow: no brush, colour in the pen
        self._ex_pts_true.setData(xs, ys, brush=brushes, size=self._laser_spot_px())
        # The median nearest-neighbour spacing of the points ON SCREEN is what decides whether the
        # constant-size ring still locates them; recorded here because it is a property of the data,
        # while the ring's size in image pixels is a property of the zoom (_sync_point_spot_scale).
        self._heat_point_spacing = self._median_point_spacing(pts)
        self._sync_point_spot_scale()

    def _clear_heat_points(self):
        """Leave no measured-point spots and no standing note behind when a mode stops drawing them."""
        self._ex_pts.setData([], [])
        self._ex_pts_true.setData([], [])
        self._heat_point_spacing = None
        self._field_note = ""
        self._lbl_field.setText("")
        # ... and its TOOLTIP, which is the position-accuracy note of the points that were drawn. The
        # default reading now writes a note of its own into this label (the clipping line), so a tooltip
        # left over from a per-point draw would explain the accuracy of measurements this picture does
        # not show.
        self._lbl_field.setToolTip("")
        self._lbl_field.setVisible(False)

    @staticmethod
    def _median_point_spacing(pts):
        """The median over cells of each cell's own median nearest-neighbour point spacing (px), or
        None when nothing with two points is drawn. This is the length the locator ring is judged
        against, and it is the same measure the kriging uses for its length scale."""
        import numpy as _np
        from raman.analysis.cell_field_map import point_spacing as _ps
        sp = [float(_ps(xy)) for (xy, _sc) in (pts or {}).values() if _np.asarray(xy).shape[0] >= 2]
        sp = [v for v in sp if _np.isfinite(v) and v > 0]
        return float(_np.median(sp)) if sp else None

    def _ring_image_px(self):
        """The constant-size locator ring's diameter in IMAGE pixels at the current zoom, or None when
        the view cannot say (no viewbox yet). ``viewPixelSize()`` is data units per device pixel."""
        try:
            sx, _sy = self._bf_plot.getViewBox().viewPixelSize()
        except Exception:
            _logger.debug("reading the BF view pixel size for the locator ring failed", exc_info=True)
            return None
        return float(POINT_LOCATOR_RING_PX) * float(sx)

    def _sync_point_spot_scale(self, *_a):
        """Show the locator rings only while they still LOCATE the measurements.

        At a whole-well view a 7-device-pixel ring is several times wider than the gap between the
        points it marks, so the rings cover the cell and the gradient they are meant to qualify cannot
        be seen at all. Hiding them there claims nothing that was not measured: the true-size spot item
        stays drawn at every zoom, and the standing note says to zoom in to see the measurements. Wired
        to the view's own range changes, because a pyqtgraph zoom never redraws the fills."""
        try:
            fits = locator_ring_fits(self._ring_image_px(), self._heat_point_spacing)
            self._ex_pts.setVisible(bool(fits))
        except Exception:
            _logger.debug("syncing the measured-point locator rings failed", exc_info=True)
            return
        self._apply_field_note()

    def _band_means_by_id(self):
        """``{cell_id: mean intensity in Band A}`` over EVERY built cell (not only a chosen well's) —
        the per-cell numbers the default mode colours with, keyed so a mode can look one up."""
        import numpy as _np
        a, _ = self._band_means()
        out = {}
        if a is not None and a.size:
            for cid, v in zip(self._art["ids"], a):
                if _np.isfinite(v):
                    out[int(cid)] = float(v)
        return out

    def _heat_scale(self, values):
        """``(vmin, vmax)`` for the per-point modes: 0 to the ``HEAT_VMAX_PERCENTILE``-th percentile.

        ``values`` is every per-point value and every per-cell mean of the WHOLE BUILD, not of the
        chosen well. Two things follow, both deliberate. The scale does not move when a well is chosen,
        so a picture of well A1 and a picture of well A5 are on the same colour scale and can be
        compared — which is what a multi-well experiment is for, and what the per-cell mode has always
        done. And the top of the scale is a high percentile rather than a maximum, so one hot single
        acquisition cannot push every other cell into the bottom of the colormap; what lies above it is
        drawn at the top colour and COUNTED in the standing note rather than hidden."""
        import numpy as _np
        v = _np.asarray([x for x in values if _np.isfinite(x)], dtype=float)
        if not v.size:
            return 0.0, 1.0
        vmax = float(_np.percentile(v, HEAT_VMAX_PERCENTILE))
        if not _np.isfinite(vmax) or vmax <= 0.0:
            vmax = float(v.max())
        return 0.0, (vmax if vmax > 0.0 else 1.0)

    def _heat_scale_pool(self):
        """The values the top of the colour scale is taken from, for ALL THREE readings: every located
        per-point value and every per-cell mean of the WHOLE BUILD.

        One pool, so ``vmax`` is bit-identical whichever reading is chosen and a cell filled flat at its
        own unchanged mean keeps its colour across a mode switch. The per-point half costs 5.8 ms over a
        real well (300 cells x 7 points x 668 wavenumbers) and is memoized on the band window, so the
        default reading pays for the comparability in the noise."""
        pool = list(self._band_means_by_id().values())
        try:
            _res, pts = self._heat_point_field()
        except Exception:
            _logger.debug("reading the per-point values for the colour scale failed", exc_info=True)
            return pool
        return [float(v) for (_xy, sc) in pts.values() for v in sc] + pool

    def _draw_cell_heat(self, lab, maxL, rect, only_the_well):
        """ONE colour per cell — the mean intensity in Band A — on the same colour scale as the two
        per-point readings (:meth:`_heat_scale` over :meth:`_heat_scale_pool`).

        It used to take the top of its scale from the MAXIMUM of the per-cell means while the per-point
        readings took a robust percentile, so the same cell — filled flat at the same unchanged mean —
        was painted two different colours depending on which reading was chosen. Switching reading must
        not recolour a number that did not change, so the two rules are now one; the percentile is the
        rule that won because a maximum lets a single outlier cell decide the colour of every other one.

        That was right and it has a cost this reading did not have before: a percentile CAN be exceeded
        where a maximum never is, so the default reading now clips — and it was clipping silently,
        because ``_clear_heat_points`` blanks the standing note on every cell-mode draw. A cell painted
        the top colour because its mean is above the top of the scale is indistinguishable from a cell
        exactly at the top, which is precisely the plateau the per-point readings have always been made
        to declare. :meth:`_clipped_cells_clause` declares it here too.
        """
        import numpy as _np
        self._clear_heat_points()
        a, _ = self._band_means()
        lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
        if a is not None and a.size:
            # Ground the scale at 0 — negative means (baseline/L2 noise)
            # aren't meaningful, so they map to the bottom color.
            vmin, vmax = self._heat_scale(self._heat_scale_pool())
            self._heat["vmin"], self._heat["vmax"] = vmin, vmax
            cmap = self._get_cmap(self._heat["name"])
            for cid, v in zip(self._art["ids"], a):
                ci = int(cid)
                if 0 < ci <= maxL and _np.isfinite(v):
                    t = (v - vmin) / (vmax - vmin)
                    r, g, b, _al = cmap(float(_np.clip(t, 0.0, 1.0)))
                    lut[ci] = (int(r * 255), int(g * 255), int(b * 255), 190)
        self._ex_cov.setImage(only_the_well(lut)[lab], levels=RGBA_LEVELS)
        self._ex_cov.setRect(rect)
        self._field_note = self._clipped_cells_clause(maxL)
        self._apply_field_note()

    def _clipped_cells_clause(self, maxL):
        """The default reading's only standing note: how many of the cells it drew are AT OR ABOVE the
        top of the shared colour scale and so painted the top colour, or "" when none is — a note is a
        statement about this picture, and on most views there is nothing to state.

        Counted over the cells this view actually fills: in the chosen well's scope
        (:meth:`_heat_scope_ids`) and inside the drawn label window, which is the same population
        ``_draw_cell_heat`` colours. Measured on the recheck's 60-cell geometry, where the top of the
        scale is 124.0 and the per-cell means run to 124.25: one cell, drawn at the top colour, with
        nothing on screen to say so before this."""
        vmax = float(self._heat.get("vmax") or 0.0)
        if vmax <= 0.0:
            return ""
        scope = self._heat_scope_ids()
        drawn = [v for c, v in self._band_means_by_id().items() if c in scope and 0 < c <= int(maxL)]
        n = sum(1 for v in drawn if float(v) >= vmax)
        if not n:                       # nothing is clipped, so there is nothing to say
            return ""
        # The tail holds only when the percentile really cut below the largest per-cell mean. On a
        # small or tight build it does not: the top IS that largest mean, and the only cell "at or
        # above" it is the one that set it. Saying otherwise would print a false sentence in the one
        # state this line exists to explain (review, 2026-09-23).
        _top = max((float(v) for v in drawn), default=0.0)
        _tail = ("which is not the largest per-cell mean" if _top > vmax
                 else "which here equals the largest per-cell mean, so only that cell touches the top")
        return (f"{n} of the {len(drawn)} cell(s) coloured here lie at or above the top of the colour "
                f"scale and are drawn at the top colour: the scale runs 0 to {vmax:.3g}, the "
                f"{HEAT_VMAX_PERCENTILE:g}th percentile of every per-point value and per-cell mean "
                f"behind the three readings, {_tail}.")

    def _draw_point_heat(self, lab, maxL, x0, y0, ds, rect):
        """The measured points, or a within-cell field interpolated between them.

        The colour scale is :meth:`_heat_scale` — grounded at 0 as it always has been, topped by a
        robust percentile of every per-point value and per-cell mean in the BUILD (not in the chosen
        well), so the three modes and the wells of one slide are all on one comparable scale. Per-point
        intensities span a wider range than the per-cell means they average to (measured on a synthetic
        300-cell well, the per-point maximum is 1.65x the per-cell-mean maximum), so this mode needs a
        top of its own; what still lies above it — including an interpolated field, whose posterior
        mean is NOT bounded by its data — is counted and reported rather than silently plateaued.
        """
        import numpy as _np
        from raman.analysis import cell_field_map as _cfm
        mode = self._heat_mode()
        kind = self._heat_interp()
        scope = self._heat_scope_ids()
        res, pts_all = self._heat_point_field()
        pts = {c: v for c, v in pts_all.items() if c in scope}
        means = {c: v for c, v in self._band_means_by_id().items() if c in scope}
        vmin, vmax = self._heat_scale(self._heat_scale_pool())
        self._heat["vmin"], self._heat["vmax"] = vmin, vmax
        if mode == "points":
            # No colour is claimed BETWEEN the measurements, so the cells are shaded neutral grey and
            # every coloured pixel on screen is a place the laser actually visited.
            lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
            for ci in scope:
                if 0 < ci <= maxL:
                    lut[ci] = (120, 120, 120, 55)
            img = lut[lab]
            self._ex_cov.setImage(img, levels=RGBA_LEVELS)
            stats = {"mapped": 0, "fallback": 0, "unmapped": 0, "over_px": 0,
                     "mapped_px": int(_np.count_nonzero(img[..., 3])),
                     "point_counts": sorted(int(_np.asarray(v[0]).shape[0]) for v in pts.values())}
        else:
            field, stats = _cfm.render_labelled_field(
                lab, pts, x0=x0, y0=y0, stride=ds, kind=kind, means_by_cell=means, scope_ids=scope)
            # Counted over the INTERPOLATED pixels only, which is the area ``mapped_px`` measures and
            # the area the note states this as a fraction OF. Over the whole field it also counted the
            # cells filled flat at their per-cell mean — a different population, in a different
            # denominator: one hot flat cell printed "33 % of the mapped area lie above the top of the
            # scale" on a view where nothing interpolated was above it at all.
            stats["over_px"] = int(_np.count_nonzero((field > vmax) & stats["mapped_mask"]))
            self._ex_cov.setImage(self._rgba_heat_field(field, vmin, vmax), levels=RGBA_LEVELS)
        stats["over_points"] = int(sum(1 for (_xy, sc) in pts.values() for v in sc
                                       if _np.isfinite(v) and float(v) > vmax))
        self._ex_cov.setRect(rect)
        self._draw_heat_spots(pts, vmin, vmax)
        self._refresh_field_note(mode, kind, res.scoped(scope), stats, ds=ds)

    def _refresh_field_note(self, mode, kind, res, stats, ds=1):
        """The standing line under the plots: what was interpolated, from how many measurements, how
        much of the coloured area was actually MEASURED, what fell back, what is drawn off the top of
        the colour scale, and where the positions came from. It lives in its OWN label beside the cell
        counts rather than in ``_lbl_status``, which any gate or group action overwrites.

        ``res`` is already narrowed to the cells this view draws, so every count in the sentence is a
        count of cells on screen — the halves of one sentence cannot describe two populations."""
        from raman.analysis import cell_field_map as _cfm
        from raman.analysis import point_positions as _pp
        counts = list(stats.get("point_counts") or [])
        span = ""
        if counts:
            med = counts[len(counts) // 2] if len(counts) % 2 else \
                (counts[len(counts) // 2 - 1] + counts[len(counts) // 2]) / 2.0
            span = (f"{counts[0]}" if counts[0] == counts[-1] else f"{counts[0]}–{counts[-1]}")
            span = f" from {span} measured points each (median {med:g})"
        if mode == "points":
            head = (f"{len(counts)} cell(s) show their measured points{span}. "
                    f"The grey shading is only the cell footprint — no colour is claimed between "
                    f"the points, and the rings only locate the measurements: a ring is far wider "
                    f"than the ~1.3 µm laser spot (the small filled dots).")
        else:
            head = (f"{_cfm.SPARSE_INTERPOLATORS[kind]}: {stats.get('mapped', 0)} cell(s) "
                    f"interpolated{span}; {stats.get('fallback', 0)} shown flat at their cell mean "
                    f"(fewer than {_cfm.MIN_FIELD_POINTS} located points)"
                    f"{self._unmapped_clause(stats)}{self._unmeasured_clause(stats)}. "
                    f"The measured points are drawn on top, and the "
                    f"rings only locate them: a ring is far wider than the ~1.3 µm laser spot (the "
                    f"small filled dots).")
        bits = [head, self._coverage_clause(counts, stats, ds), self._scale_clause(stats),
                res.note()]
        umpp = None
        try:
            from raman.imaging.image_scale import measurement_scale as _ms
            umpp = _ms(self._targeting_bridge.state or {})[0]
        except Exception:
            _logger.debug("reading the measurement scale for the field note failed", exc_info=True)
        self._field_note = " ".join(b for b in bits if b)
        self._lbl_field.setToolTip(_pp.position_accuracy_note(
            fit_rms_um=self._landmark_fit_rms_um(), um_per_px=umpp))
        self._apply_field_note()

    def _apply_field_note(self):
        """Put the standing note on screen, with the one clause that depends on the ZOOM rather than on
        the data: where the locator rings are hidden, the note says to zoom in to see the individual
        measurements — otherwise "the measured points are drawn on top" would not be true of what is
        actually on the screen."""
        note = getattr(self, "_field_note", "") or ""
        if not note:
            self._lbl_field.setText("")
            self._lbl_field.setVisible(False)
            return
        if not locator_ring_fits(self._ring_image_px(), getattr(self, "_heat_point_spacing", None)):
            note += (" At this zoom a marker would be wider than the gaps between the measurements, "
                     "so the individual measurements are not marked — zoom in to see where they are.")
        self._lbl_field.setText(note)
        self._lbl_field.setVisible(True)

    @staticmethod
    def _unmapped_clause(stats):
        """The MEASURED cells in view that got no colour at all — neither enough located points nor a
        finite per-cell mean. Left uncoloured is right; leaving them uncounted is not."""
        n = int(stats.get("unmapped") or 0)
        return f"; {n} could not be coloured at all (no finite value)" if n else ""

    def _unmeasured_clause(self, stats):
        """The cells whose footprint is in view but which carry NO Raman at all — segmented and never
        targeted, or targeted and absent from these band results.

        They were counted in ``unmapped`` and so reported as cells that "could not be coloured at all
        (no finite value)", which is a statement about a MEASUREMENT: that the Raman came back unusable.
        On a well of Herb's that is ordinarily several cells whose spectra were never acquired, so the
        note reported a failure that never happened. They are still not coloured — there is nothing to
        colour them with — and they are still counted, as what they actually are.

        Only the cells that are in NO round are named. A chosen well's crop box can also contain the
        NEIGHBOURING well's cells, which are out of this view's scope and equally unfilled — but they
        were measured, and calling them unmeasured would be the same kind of false claim in the other
        direction. That they are not drawn is what choosing a well means."""
        built = self._art["ids"]
        built = set() if built is None else {int(c) for c in built}
        n = sum(1 for c in (stats.get("out_of_scope_ids") or ()) if int(c) not in built)
        return f"; {n} cell(s) in view have no Raman measurement at all and are left unfilled" \
            if n else ""

    def _coverage_clause(self, counts, stats, ds):
        """How much of the area this figure covers was MEASURED, in words: the laser spots' own area
        over that area. On a real cell this is 0.6–1.7 % at seven points — the single most load-bearing
        fact about the picture, so it is on screen rather than in the notebook only.

        BOTH HALVES ARE THE SAME POPULATION, AND THE SENTENCE SAYS WHICH. In the interpolated readings
        the numerator is ``point_counts``, which ``render_labelled_field`` appends only in its MAPPED
        branch, and the denominator is ``mapped_px``, the pixels of those same interpolated cells — so
        the fraction is a statement about the interpolated cells and nothing else. It used to be
        printed as a fraction "of the coloured area", which also holds every cell filled flat at its own
        mean: on the recheck's 60-cell well (3 interpolated, 57 flat) it read 2.4 % where the same
        fraction over the whole coloured area is 0.78 %, i.e. three times too measured-looking, and in
        the direction that flatters the picture. The flat cells are not swept under the rug — the head
        of the same note counts them, and the clause names them as left out — because the rest of this
        sentence ("what the interpolation predicts there") is true of the interpolated cells only.

        In Measured Points there is no interpolation and the two halves are the whole shaded footprint:
        every measurement drawn, over every pixel shaded grey."""
        area = float(stats.get("mapped_px") or 0.0) * float(ds) ** 2
        n = int(sum(counts))
        if not area or not n:
            return ""
        import math
        spot = float(self._laser_spot_px())
        frac = n * math.pi * (spot / 2.0) ** 2 / area
        frac = min(frac, 1.0)
        if stats.get("mapped"):
            return (f"Inside the interpolated cells the measurements themselves cover "
                    f"{frac * 100.0:.2g} % of the interpolated area (the cells shown flat at their mean "
                    f"are in neither half of that fraction); the rest is what the interpolation "
                    f"predicts there — and beyond the outermost points, towards the cell edge, "
                    f"extrapolates.")
        return (f"The measurements themselves cover {frac * 100.0:.2g} % of the shaded cell "
                f"footprint.")

    def _scale_clause(self, stats):
        """What the colour scale is, and what is drawn off the top of it.

        Both halves matter. The top is a percentile, so one hot single acquisition cannot flatten every
        other cell — and a reader is entitled to know that the scale is not the maximum. And the
        interpolated field is NOT bounded by the measurements it interpolates (measured on the real
        7-point planner geometry: it left the measured envelope in 2000/2000 random draws, by up to
        14.6 % of the measured span), so the hottest patch of a cell can be a CLIPPED PLATEAU that
        would otherwise read as a chemical domain with a boundary."""
        vmax = float(self._heat.get("vmax") or 0.0)
        txt = (f"The colour scale runs 0 to {vmax:.3g} (the {HEAT_VMAX_PERCENTILE:g}th percentile of "
               f"the values behind the picture, so one hot measurement cannot flatten the rest)")
        over_p = int(stats.get("over_points") or 0)
        over_px = int(stats.get("over_px") or 0)
        area = int(stats.get("mapped_px") or 0)
        bits = []
        if over_p:
            bits.append(f"{over_p} measured point(s)")
        if over_px and area:
            bits.append(f"{100.0 * over_px / area:.2g} % of the mapped area")
        if not bits:
            return txt + "."
        return txt + "; " + " and ".join(bits) + " lie above it and are drawn at the top colour."

    def _landmark_fit_rms_um(self):
        """The session's own measured pixel→stage landmark RMS residual (µm), or None. Read from the
        newest calibration record, which is where the export gate reads it from too."""
        recs = (self._targeting_bridge.state or {}).get("calibration_records") or []
        for rec in reversed(list(recs)):
            try:
                v = float((rec or {}).get("rms_residual_um"))
            except (TypeError, ValueError):
                continue
            if v > 0:
                return v
        return None

    def _cbar_text(self):
        """What the colorbar is a scale OF, per mode — so the operator is never left guessing whether
        a colour is one cell's mean, one measurement, or an interpolation between measurements.

        Kept SHORT on purpose: the label is drawn along the colorbar's own axis, which is shorter than
        the widget is tall, and a longer string is clipped — losing the units off the top, which is the
        one part that must not be lost. The band window and the full sentence go in
        :meth:`_cbar_tooltip` instead."""
        mode = self._heat_mode()
        if mode == "cell":
            return "Mean Intensity in Band A (a.u.)"      # unchanged: the default mode's own label
        if mode == "points":
            return "Band A at measured points (a.u.)"
        if self._heat_interp() == "nearest":
            return "Band A, nearest point (a.u.)"
        return "Band A, interpolated (a.u.)"

    def _cbar_tooltip(self):
        """The colorbar's label in full, with the band window and the scale rule — what does not fit
        along the axis itself."""
        band = f"{int(self._sA_c.value())} ± {int(self._sA_w.value())} cm⁻¹"
        mode = self._heat_mode()
        if mode == "cell":
            what = f"the mean intensity in Band A ({band}) over each cell's points"
        else:
            from raman.analysis.cell_field_map import SPARSE_INTERPOLATORS as _SPI
            what = (f"Band A ({band}) at each measured point"
                    if mode == "points" else
                    f"Band A ({band}) interpolated between the measured points — {_SPI[self._heat_interp()]}")
        # ONE rule, stated the same way in every reading: a cell filled flat at its own unchanged mean
        # must keep its colour when the reading is switched, so the scale cannot depend on the reading.
        rule = (f"0 to the {HEAT_VMAX_PERCENTILE:g}th percentile of every per-point value and "
                f"per-cell mean in this build (the same scale in every well and in every reading, so "
                f"two wells — and two readings of one well — can be compared); values above it are "
                f"drawn at the top colour")
        if mode != "cell":
            rule += " and counted in the note under the plots"
        return f"Colour scale of {what}, in arbitrary units. The scale runs {rule}."

    def _redraw_bf_fills(self):
        """Fill each measured cell's footprint on the BF. Default: green;
        each named group gets a distinct color from the cluster palette
        (shared with the scatter via _group_color). Heatmap mode: color by
        Band A intensity through the selected colormap, with a colorbar — as one
        colour per cell, as the measured points themselves, or as a within-cell
        field interpolated between them (``HEAT_MODES`` / ``_draw_point_heat``)."""
        import numpy as _np
        labels = (self._targeting_bridge.state or {}).get("labels")
        if labels is None or self._art["ids"] is None or self._art["ids"].size == 0:
            return
        maxL = int(labels.max())
        # Draw the fills at OVERVIEW resolution and map onto the full-res box
        # (same ds the BF overview uses), so zooming never re-downsamples a
        # gigapixel RGBA. Striding the label mask BEFORE the LUT lookup keeps
        # every allocation overview-sized instead of full-resolution. With a well chosen the window is that
        # well at full resolution (``_view_window``), and only ITS cells are filled -- the same cells its
        # dot plot shows; a cell in the box corner outside the well's circle stays unfilled.
        from qtpy.QtCore import QRectF as _QRectF
        H, W = int(labels.shape[0]), int(labels.shape[1])
        x0, y0, w, h, ds = self._view_window(H, W)
        lab = labels[y0:y0 + h:ds, x0:x0 + w:ds]
        _wm = self._well_mask()
        _rect = _QRectF(float(x0), float(y0), float(w), float(h))

        def _only_the_well(lut):
            if _wm is not None:
                keep = _np.zeros(lut.shape[0], dtype=bool)
                _in = _np.asarray(self._art["ids"], dtype=int)[_wm]
                keep[_in[(_in > 0) & (_in <= maxL)]] = True
                lut[~keep] = 0
            return lut

        if self._heat["on"]:
            # Three readings of the same Band A numbers (HEAT_MODES). Without per-point spectra there
            # is only one reading available, so a cells-only view keeps the per-cell colouring.
            if self._heat_mode() == "cell" or self._art.get("spectra") is None:
                self._draw_cell_heat(lab, maxL, _rect, _only_the_well)
            else:
                self._draw_point_heat(lab, maxL, x0, y0, ds, _rect)
            self._update_colorbar()
            return

        self._clear_heat_points()
        # Per-cell RGBA LUT: background transparent, measured cells green,
        # and each named group its own palette color (shared with the scatter
        # via _group_color) so an unlimited number of groups render distinctly.
        lut = _np.zeros((maxL + 1, 4), dtype=_np.uint8)
        for cid in self._art["ids"]:
            ci = int(cid)
            if 0 < ci <= maxL:
                lut[ci] = (0, 110, 0, 150)          # measured — darker green
        for cid, g in self._groups.items():
            ci = int(cid)
            if 0 < ci <= maxL:
                r, gg, bb = self._group_color(g)
                lut[ci] = (r, gg, bb, 160)          # named group color
        # Cell mode (no Raman): color the FL-gate split — positives (gated) red,
        # the rest stay green — so the BF overlay tracks the threshold line.
        if self._art.get("spectra") is None:
            for ci in self._gated:
                ci = int(ci)
                if 0 < ci <= maxL:
                    lut[ci] = (180, 30, 30, 160)    # positive → red
        lut[0] = (0, 0, 0, 0)                        # background transparent
        self._ex_cov.setImage(_only_the_well(lut)[lab], levels=RGBA_LEVELS)
        self._ex_cov.setRect(_rect)


    @staticmethod
    def _display_floor(v):
        """Shift a band-mean array up so its minimum is 0 — DISPLAY ONLY. Baseline subtraction leaves a
        weak band's per-cell mean a SIGNED residual (noise scatters below 0); the operator wants the
        scatter to read non-negative. This adds a single constant (``-min`` when the min is negative), so
        it is a pure translation: every cell's RANK and all pairwise differences are preserved, and the
        polygon gate + threshold split — which read these same values — select exactly the same cells.

        Applied ONLY here, in ``_axis_values`` (scatter axes + gate/threshold). The TRUE signed values
        stay everywhere they matter: ``art['spectra']`` (stats / ML feature vectors) and the
        ``band_means`` op (Results / Group Stats / the heatmap) are untouched. The zero is arbitrary
        (anchored to the current view's most-negative cell), so this is a viewing convenience, not a
        physical intensity — see RESEARCH_NOTEBOOK 2026-07-17."""
        import numpy as _np
        if v is None:
            return v
        _v = _np.asarray(v, dtype=float)
        _fin = _v[_np.isfinite(_v)]
        if _fin.size == 0:
            return v
        _mn = float(_fin.min())
        return _v - _mn if _mn < 0 else _v

    def _axis_values(self, key):
        """(axis_label, per-cell value array) for an axis metric. None
        values mean 'not a scatter quantity' (Cell Count → histogram;
        Fluorescence → not implemented yet).

        Band metrics are floored to a 0 minimum for DISPLAY (``_display_floor``); the stats/ML pipeline
        reads the unshifted signed values via ``art['spectra']`` / the ``band_means`` op."""
        a, b = self._band_means()
        if key == "band_a":
            return (f"Mean Intensity in Band A: {int(self._sA_c.value())} "
                    f"± {int(self._sA_w.value())} cm⁻¹", self._display_floor(a))
        if key == "band_b":
            return (f"Mean Intensity in Band B: {int(self._sB_c.value())} "
                    f"± {int(self._sB_w.value())} cm⁻¹", self._display_floor(b))
        if key == "cell_area":
            return (self._art.get("area_label", "Cell Area"), self._art.get("area"))
        if key == "fluor":
            fl = self._art.get("fl") or {}
            ch = self._current_fl_channel()
            if ch and ch in fl:
                return (f"Fluorescence: {ch}", fl[ch])
            return ("Fluorescence Intensity", None)
        if key == "cell_count":
            return ("Cell Count", None)
        return (key, None)


    def _on_heatmap_toggle(self, _=None):
        self._heat["on"] = self._btn_heatmap.isChecked()
        self._cbar_container.setVisible(self._heat["on"])
        self._sync_heat_controls()
        self._redraw_bf_fills()


    def _on_cmap_changed(self, _=None):
        self._heat["name"] = self._cmap_combo.currentText()
        if self._heat["on"]:
            self._redraw_bf_fills()


    def _recompute_scatter(self):
        import numpy as _np
        import pyqtgraph as _pg
        xk, yk = self._axis_state["x"], self._axis_state["y"]
        xl, xv = self._axis_values(xk)
        yl, yv = self._axis_values(yk)
        # One well at a time: with a well chosen the plot keeps ONLY its cells (_wm masks every per-cell
        # array below); All wells (_wm None) is the whole slide, unchanged.
        _wm = self._well_mask()
        self._refresh_well_notes()
        # Blank/background squares are re-derived below in the normal-scatter branch; clear them here so
        # every early return (degenerate axes / histogram) leaves no stale orange squares behind.
        _sb = getattr(self, "_scat_blanks", None)
        if _sb is not None:
            _sb.setData([], [])
        x_count = (xk == "cell_count")
        y_count = (yk == "cell_count")
        # Log-scale the fluorescence axis when requested (flow-cytometry view).
        # Also disable the SI prefix on a logged axis — a log axis + autoSIPrefix
        # renders nonsense like "x1e+27".
        _lx, _ly = self._fl_log_x(), self._fl_log_y()
        self._scat_plot.setLogMode(x=_lx, y=_ly)
        self._scat_plot.getAxis('bottom').enableAutoSIPrefix(not _lx)
        self._scat_plot.getAxis('left').enableAutoSIPrefix(not _ly)

        if x_count and y_count:                     # degenerate
            self._scat.setData([], []); self._scat_top.setData([], [])
            self._hist.setVisible(False); self._hist_h.setVisible(False)
            self._hist_fit["count_axis"] = None
            self._scat_plot.setLabel('bottom', "Cell Count")
            self._scat_plot.setLabel('left', "Cell Count")
            return

        if x_count or y_count:                      # histogram of the metric
            metric_label, vals = (yl, yv) if x_count else (xl, xv)
            self._scat.setData([], []); self._scat_top.setData([], [])
            if vals is not None and _wm is not None:
                vals = _np.asarray(vals)[_wm]
            v = vals[_np.isfinite(vals)] if vals is not None else _np.array([])
            metric_is_x = y_count                   # vertical hist → metric on X
            mlog = self._fl_log_x() if metric_is_x else self._fl_log_y()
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
            # A LOCAL, never ``self._brush``: that name is the cached-brush METHOD every dot redraw calls.
            # Assigning the attribute (B3.4, 2026-07-12) shadowed it after the first Cell Count histogram, so
            # every later redraw raised and the dot plot stayed empty (Herb, 2026-10-02).
            bar_brush = _pg.mkBrush(90, 90, 90, 200)
            if metric_is_x:
                # VERTICAL bars: metric on X, count on Y (height).
                if counts is not None:
                    self._hist.setOpts(x=centers, height=counts.astype(float),
                                  width=span, brush=bar_brush)
                else:
                    self._hist.setOpts(x=[], height=[], width=0)
                self._hist.setVisible(True); self._hist_h.setVisible(False)
                self._hist_fit.update(count_axis="y", count_hi=cnt_hi,
                                 m_lo=m_lo, m_hi=m_hi)
                self._scat_plot.setLabel('bottom', metric_label)
                self._scat_plot.setLabel('left', "Cell Count")
            else:
                # HORIZONTAL bars: metric on Y, count on X. Metric stays on Y so
                # the horizontal gate line still splits it.
                if counts is not None:
                    self._hist_h.setOpts(x0=_np.zeros_like(counts, dtype=float),
                                    x1=counts.astype(float), y=centers,
                                    height=span, brush=bar_brush)
                else:
                    self._hist_h.setOpts(x0=[], x1=[], y=[], height=0)
                self._hist.setVisible(False); self._hist_h.setVisible(True)
                self._hist_fit.update(count_axis="x", count_hi=cnt_hi,
                                 m_lo=m_lo, m_hi=m_hi)
                self._scat_plot.setLabel('bottom', "Cell Count")
                self._scat_plot.setLabel('left', metric_label)
            return

        # normal scatter
        self._hist.setVisible(False); self._hist_h.setVisible(False)
        self._hist_fit["count_axis"] = None
        self._scat_plot.setLabel('bottom', xl)
        self._scat_plot.setLabel('left', yl)
        if xv is None or yv is None:
            self._scat.setData([], []); self._scat_top.setData([], [])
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
        _ids, _brushes = self._art["ids"], self._point_brushes(True)
        if _wm is not None:
            xs_, ys_, _ids = _np.asarray(xs_)[_wm], _np.asarray(ys_)[_wm], _np.asarray(_ids)[_wm]
            _brushes = [b for b, k in zip(_brushes, _wm) if k]
        self._scat.setData(xs_, ys_, data=list(_ids), brush=_brushes)
        # Draw the selected / gated point(s) again on the TOP layer so they
        # are never hidden behind other dots.
        sel = self._gated if self._gated else (
            {int(self._sel["cid"])} if self._sel["cid"] is not None else set())
        if sel:
            m = _np.array([int(c) in sel for c in _ids], dtype=bool)
            self._scat_top.setData(_np.asarray(xs_)[m], _np.asarray(ys_)[m])
        else:
            self._scat_top.setData([], [])
        # Orange SQUARES: the collected background spectra placed in the SAME (floored) band-mean
        # coordinates as the cell dots, so the operator can see where the background sits relative to the
        # cell cloud. Only while Include Blanks is on, only on band axes, only on a linear scale.
        _bx = _by = None
        if (getattr(self, "_include_blanks", False) and not (_lx or _ly)
                and xk in ("band_a", "band_b") and yk in ("band_a", "band_b")):
            _bx = self._blank_axis_values(xk)
            _by = self._blank_axis_values(yk)
        if _bx is not None and _by is not None and len(_bx):
            self._scat_blanks.setData(_np.asarray(_bx, dtype=float), _np.asarray(_by, dtype=float))

        # Safety re-fit. Several paths repopulate the scatter WITHOUT re-fitting the view — a session
        # restore, a well swap (restore_transient_state), a band-centre change (_on_spin_changed) — so a
        # stale range left by a previous metric/well can strand the whole cell cloud in a tiny blob at
        # the origin while the axes read a much larger, unrelated span (the bug Herb hit on load: band
        # means fine, view blown out). If the data now sits off-screen or occupies < 2% of the view in
        # either dimension, snap back to it. A deliberate zoom keeps the data a meaningful fraction of
        # the view (and a zoom-IN leaves it straddling/exceeding the view), so this never fights it.
        try:
            _xa = _np.asarray(xs_, dtype=float); _ya = _np.asarray(ys_, dtype=float)
            _xa = _xa[_np.isfinite(_xa)]; _ya = _ya[_np.isfinite(_ya)]
            if _xa.size and _ya.size:
                (_vx0, _vx1), (_vy0, _vy1) = self._scat_plot.getViewBox().viewRange()
                _vw = max(abs(_vx1 - _vx0), 1e-30); _vh = max(abs(_vy1 - _vy0), 1e-30)
                _xf = float(_xa.max() - _xa.min()) / _vw
                _yf = float(_ya.max() - _ya.min()) / _vh
                _off = (_xa.max() < _vx0 or _xa.min() > _vx1 or _ya.max() < _vy0 or _ya.min() > _vy1)
                if _off or min(_xf, _yf) < 0.02:
                    self._fit_view_to_axes()
        except Exception:
            _logger.debug("scatter safety re-fit skipped", exc_info=True)


    def _on_spin_changed(self, _=None):
        if self._sync["on"]:
            return
        self._apply_spins_to_regions()
        self._recompute_scatter()
        if self._heat["on"]:
            self._redraw_bf_fills()       # Band A changed → recolor the heatmap


    def _region_finished(self, *_a):
        self._band_timer.stop()
        self._recompute_scatter()
        if self._heat["on"]:
            self._redraw_bf_fills()       # heavy gigapixel redraw only on release


    def _select_cell(self, cid):
        import numpy as _np
        import pyqtgraph as _pg
        if self._art["ids"] is None:
            return
        idx = _np.where(self._art["ids"] == cid)[0]
        if idx.size == 0:
            return
        i = int(idx[0])
        self._gated.clear()                 # single-click selection overrides a gate
        self._sel["cid"] = int(cid)
        self._clear_pt_overlay()            # clear any previous per-point overlay
        if self._art.get("spectra") is not None:
            self._spec_curve.setData(self._art["wn"], self._art["spectra"][i])
            # Overlay this cell's individual point spectra (banded data only):
            # faint coloured curves behind the bold per-cell mean, so within-cell
            # heterogeneity is visible at a glance.
            _ps = (self._art.get("point_spectra") or {}).get(int(cid))
            if _ps and self._art.get("wn") is not None:
                _pal = [(31, 119, 180), (255, 127, 14), (44, 160, 44),
                        (214, 39, 40), (148, 103, 189), (140, 86, 75),
                        (227, 119, 194), (127, 127, 127), (188, 189, 34),
                        (23, 190, 207)]
                for _k, _sub in enumerate(sorted(_ps)):
                    _cv = self._spec_plot.plot(
                        self._art["wn"], _ps[_sub],
                        pen=_pg.mkPen(_pal[_k % len(_pal)] + (110,), width=1))
                    self._pt_curves.append(_cv)
        else:
            self._spec_curve.setData([], []); self._clear_pt_overlay()    # cell mode: no Raman spectrum
        self._set_selection_outline({int(cid)})
        self._recompute_scatter()           # recolors the selected dot cyan


    def _highlight_gated(self):
        self._set_selection_outline(self._gated if self._gated else set())
        self._recompute_scatter()           # gated dots → cyan via brushes


    def _clear_selection(self):
        self._gated.clear(); self._sel["cid"] = None
        self._set_selection_outline(set())
        self._spec_curve.setData([], []); self._clear_pt_overlay()
        self._recompute_scatter()           # reset dot colors


    def _set_group(self, name):
        if getattr(self, "_include_blanks", False):
            self._lbl_status.setText("Grouping is locked while Include Blanks is on — turn it off to name a group.")
            self._lbl_status.setStyleSheet("color:#aa4400;"); return
        name = (name or "").strip()
        if not name:
            self._lbl_status.setText("Type a group name first."); return
        if not self._gated:
            self._lbl_status.setText("Gate some cells, then name the group."); return
        for cid in self._gated:
            self._groups[int(cid)] = name
        self._redraw_bf_fills(); self._recompute_scatter()
        self._targeting_bridge.mark_dirty()      # groups live on this window, not in _state
        _msg = f"Assigned {len(self._gated)} cells to group '{name}'."
        _fls = self._group_fl_summary()          # exploratory Live/Dead per group
        if _fls:
            _msg += "  " + _fls
        self._lbl_status.setText(_msg)
        self._lbl_status.setStyleSheet("color: black;")


    def _reset_groups(self):
        self._groups.clear(); self._redraw_bf_fills(); self._recompute_scatter()
        self._targeting_bridge.mark_dirty()


    def _write_fl_gate_config(self, t=None, *, by_operator=False):
        """Persist the slider into the SAME gate config the WITec export reads, for the DISPLAYED color
        only: ``_state['fl']['gates'][cid] = {thresholds: [t], groups: [...]}``. Other colors' gates are
        left exactly as they are (per-color channels, 2026-09-14 — this used to replace the whole dict,
        wiping every other color's gate).

        ``by_operator=True`` — ONLY the release of a dragged threshold line — also makes this color the
        gate used for WITec targeting (``gate_channel``). Every other writer (the automatic median line
        placed on a build / color switch, checkbox and cap edits, name edits) never sets or moves
        ``gate_channel``, so opening Explore can't put a gate nobody set in charge of the laser."""
        if self._axis_state["y"] != "fluor":
            return
        _cid = self._current_fl_cid()
        if not _cid:
            return
        if t is None:
            t = float(self._thr_line.value())
        st = self._targeting_bridge.state or {}
        fl_state = st.get("fl")
        if not isinstance(fl_state, dict):
            fl_state = {}
            st["fl"] = fl_state
        gates = fl_state.get("gates")
        if not isinstance(gates, dict):
            gates = {}
            fl_state["gates"] = gates
        # Keyed by the color's FIXED slot cid so a rename never orphans it.
        gates[_cid] = {"thresholds": [float(t)], "groups": [
            {"name": self._neg_name_w.text().strip() or "negative",
             "exclude": self._neg_excl_w.isChecked(),
             "target": self._neg_tgt_w.isChecked(),
             "limit": self._limit_val(self._neg_limit_w)},    # 0 = export all
            {"name": self._pos_name_w.text().strip() or "positive",
             "exclude": self._pos_excl_w.isChecked(),
             "target": self._pos_tgt_w.isChecked(),
             "limit": self._limit_val(self._pos_limit_w)},
        ]}
        if by_operator:
            fl_state["gate_channel"] = _cid
        self._targeting_bridge.mark_dirty()      # nested fl['gates'] write — hook can't see it


    def _load_gate_into_ui(self):
        """Restore the threshold line value + the group name/exclude/target
        widgets for the current channel from the saved gate config, so a user's
        gate is remembered across rebuilds / tab switches / session reloads.
        Returns the saved threshold, or None if there is no saved gate."""
        _cid = self._current_fl_cid()
        if not _cid:
            return None
        st = self._targeting_bridge.state or {}
        g = ((st.get("fl") or {}).get("gates") or {}).get(_cid)
        if not g or not g.get("thresholds"):
            # No saved gate for THIS color: reset the group widgets to their defaults, so the automatic
            # gate written for it never inherits the previously shown color's names, target/exclude
            # flags or top-N caps.
            for _w, _txt in ((self._neg_name_w, "negative"), (self._pos_name_w, "positive")):
                _w.blockSignals(True); _w.setText(_txt); _w.blockSignals(False)
            for _w, _v in ((self._neg_excl_w, False), (self._neg_tgt_w, False),
                           (self._pos_excl_w, False), (self._pos_tgt_w, True)):
                _w.blockSignals(True); _w.setChecked(_v); _w.blockSignals(False)
            for _w in (self._neg_limit_w, self._pos_limit_w):
                self._set_limit(_w, 0)
            return None
        groups = g.get("groups") or []
        if len(groups) >= 2:
            for _w, _txt in ((self._neg_name_w, groups[0].get("name", "negative")),
                             (self._pos_name_w, groups[1].get("name", "positive"))):
                _w.blockSignals(True); _w.setText(_txt); _w.blockSignals(False)
            for _w, _v in ((self._neg_excl_w, groups[0].get("exclude")),
                           (self._neg_tgt_w, groups[0].get("target")),
                           (self._pos_excl_w, groups[1].get("exclude")),
                           (self._pos_tgt_w, groups[1].get("target"))):
                _w.blockSignals(True); _w.setChecked(bool(_v))
                _w.blockSignals(False)
            for _w, _lim in ((self._neg_limit_w, groups[0].get("limit")),
                             (self._pos_limit_w, groups[1].get("limit"))):
                self._set_limit(_w, _lim)
        try:
            return float(g["thresholds"][0])
        except (TypeError, ValueError, IndexError):
            return None


    def _set_mode_raman(self):
        # Default to the two-band scatter only when ENTERING Raman mode; on a
        # refresh that is already in Raman mode (e.g. more spectra just loaded),
        # keep whatever axis the user chose — including Y = Fluorescence for
        # live/dead — so new data never resets their view.
        if self._view_mode.get("mode") != "raman":
            self._axis_state["x"] = "band_a"; self._axis_state["y"] = "band_b"
        self._view_mode["mode"] = "raman"
        self._art["fl"] = {}; self._art["fl_cid"] = {}; self._sync_fl_combo([])  # stale FL must not leak into Raman
        self._hdr.setText("Explore — targeted Raman")
        self._scat_lbl.setText("Two-Band Scatter")
        # Raman data present → the spectral viewer is available. Show its toggle;
        # the plot itself follows the toggle (default ON → open by default).
        self._chk_show_spec.setVisible(True)
        _sv = self._chk_show_spec.isChecked()
        self._spec_lbl.setVisible(_sv); self._spec_plot.setVisible(_sv)
        for w in (self._bands_box, self._btn_heatmap, self._heat_mode_combo, self._cmap_combo,
                  self._row_gate, self._row_grp, self._row_grp2):
            w.setVisible(True)
        self._sync_heat_controls()      # the interpolation chooser: shown only in gradient mode
        self._fl_box.setVisible(False)
        self._thr_line.setVisible(False)
        self._chk_include_blanks.setVisible(True)   # blanks-vs-cells is a Raman-mode comparison
        self._sync_bg_plot_visibility()


    def _set_mode_cells(self):
        self._view_mode["mode"] = "cells"
        self._hdr.setText("Explore — cells (Bright Field + Fluorescence, no Raman yet)")
        self._scat_lbl.setText("Cell dot plot  (area × fluorescence)")
        self._chk_show_spec.setVisible(False)     # no Raman → no viewer / no toggle
        for w in (self._spec_lbl, self._spec_plot, self._bands_box, self._btn_heatmap,
                  self._heat_mode_combo, self._lbl_interp, self._interp_combo, self._interp_row,
                  self._cmap_combo, self._row_gate, self._row_grp, self._row_grp2):
            w.setVisible(False)
        self._fl_box.setVisible(True)
        # No Raman spectra to compare a blank against → hide the Include Blanks control + its plot.
        self._chk_include_blanks.setVisible(False)
        self._sync_bg_plot_visibility()


    def _on_bf_click(self, ev):
        if self._art["ids"] is None:
            return
        labels = (self._targeting_bridge.state or {}).get("labels")
        if labels is None:
            return
        # The view is in full-image pixels whichever window is drawn (a well's crop sits at its origin),
        # so the label under the cursor is read straight off the full mask. Pixel (r, c) is drawn over
        # [c, c+1) x [r, r+1): the pixel under the cursor is the FLOOR -- round() picked the neighbour
        # for the far half of every pixel, which a well at full resolution makes visible.
        import math
        p = self._bf_plot.getViewBox().mapSceneToView(ev.scenePos())
        x = int(math.floor(p.x())); y = int(math.floor(p.y()))
        H, W = labels.shape[0], labels.shape[1]
        if 0 <= y < H and 0 <= x < W:
            cid = int(labels[y, x])
            _ids, _wm = self._art["ids"], self._well_mask()
            if _wm is not None:                   # only the chosen well's cells are on screen
                _ids = _ids[_wm]
            if cid > 0 and cid in {int(c) for c in _ids}:
                self._select_cell(cid)
        ev.accept()

    def _on_pt_clicked(self, _item, pts):
        if self._gate["mode"] == "drawing":
            return
        if len(pts):
            d = pts[0].data()
            if d is not None:
                self._select_cell(int(d))

    def _apply_gate(self):
        import numpy as _np
        roi = self._gate["roi"]
        if roi is None or self._art["ids"] is None or self._art["ids"].size == 0:
            return
        # Gate against whatever the axes currently show; no gating over a
        # histogram (Cell Count) or an unavailable metric.
        if self._axis_state["x"] == "cell_count" or self._axis_state["y"] == "cell_count":
            return
        _, xv = self._axis_values(self._axis_state["x"])
        _, yv = self._axis_values(self._axis_state["y"])
        if xv is None or yv is None:
            return
        handles = roi.getHandles()
        if len(handles) < 3:
            return
        rp = roi.pos()
        verts = _np.array([(h.pos().x() + rp.x(), h.pos().y() + rp.y())
                           for h in handles])
        from raman.analysis import gating as _gating
        _ids, _wm = self._art["ids"], self._well_mask()
        if _wm is not None:                       # a gate drawn on one well's plot gates only its cells
            xv, yv, _ids = _np.asarray(xv)[_wm], _np.asarray(yv)[_wm], _np.asarray(_ids)[_wm]
        self._gated.clear()
        self._gated.update(_gating.select_in_polygon(verts, xv, yv, _ids))
        self._sel["cid"] = None
        self._spec_curve.setData([], []); self._clear_pt_overlay()
        self._highlight_gated()
        self._lbl_status.setText(f"Gate: {len(self._gated)} cells selected.")
        self._lbl_status.setStyleSheet("color: black;")


    def _apply_threshold(self, finalize=False, *, by_operator=False):
        """Split cells by the draggable line: > line = positive (gated red).
        During a drag only the dots recolor (cheap); the BF membrane outline
        (an expensive full-image trace) catches up when the drag finishes.
        ``by_operator`` is True only for the release of a dragged line (see _write_fl_gate_config), never
        for a drag cancelled with a right-click (see _on_threshold_line_finished)."""
        if not self._thr_line.isVisible() or self._art.get("ids") is None:
            return
        _, yv = self._axis_values(self._axis_state["y"])
        if yv is None:
            return
        t = float(self._thr_line.value())
        if self._fl_log_y():                              # line is in log10 units
            t = 10.0 ** t
        from raman.analysis import gating as _gating
        positive_ids, negative_ids, npos, nneg = _gating.threshold_split(yv, self._art["ids"], t)
        # The named groups this line makes, with the neg/pos names the user typed. Only finite-FL cells are
        # labelled (threshold_split leaves non-finite FL cells out of both lists); they stay ungrouped.
        _neg = (self._neg_name_w.text().strip() or "negative")
        _pos = (self._pos_name_w.text().strip() or "positive")
        split = {int(c): _neg for c in negative_ids}      # finite FL, at/below the line
        split.update({int(c): _pos for c in positive_ids})  # above the line
        self._gated.clear()
        self._gated.update(positive_ids)
        self._sel["cid"] = None
        if finalize:
            # Persist the split as named groups so the BF fills / group tools reflect it -- BEFORE the dots
            # are redrawn. Redrawn first, every dot the line had just crossed kept the color of its old group
            # (Herb, 2026-09-22: moving the line up left the cells it passed "orange", the positive color).
            self._groups.clear()
            self._groups.update(split)
        # A drag previews the split its release will write (_point_brushes shows it only while the line is
        # moving), so a right-click cancel shows the named groups again: an abandoned drag writes no groups.
        self._thr_preview = None if finalize else split
        self._recompute_scatter()                     # recolor dots (cheap)
        # The split is over EVERY cell (one line for the whole slide); a chosen well's own split under that
        # same line is added beside it (_split_text).
        self._fl_count_lbl.setText(self._split_text(yv, t, nneg, npos))
        if finalize:                             # expensive BF recolor
            # Persist the gate config + refresh the export summary only on RELEASE.
            # During a drag these ran on EVERY pixel (dict rebuild + widget scans)
            # for no visible benefit — only the final threshold matters.
            self._write_fl_gate_config(t, by_operator=by_operator)
            self._refresh_export_summary()
            self._set_selection_outline(set())        # clear any single-cell outline
            self._redraw_bf_fills()                   # the groups set above; positives → red fill on BF
            # The '% stained' in the group summary is computed against this
            # threshold, so refresh it when the threshold is moved (else it goes
            # stale). Only when Raman groups exist; _write_fl_gate_config above
            # already saved the new threshold that _group_fl_summary reads.
            if self._groups:
                _fls = self._group_fl_summary()
                if _fls:
                    self._lbl_status.setText("Stain threshold → " + _fls)
                    self._lbl_status.setStyleSheet("color: black;")


    def _on_threshold_line_clicked(self, line, ev):
        """sigClicked of the threshold line: note whether this click CANCELS a drag. pyqtgraph's InfiniteLine
        answers a right-click during a drag by snapping back to where the drag started and emitting
        sigPositionChangeFinished — the same signal a release emits. sigClicked fires first, while the line
        is still ``moving``, which is the only moment the two can be told apart."""
        from qtpy.QtCore import Qt as _Qt_c
        self._thr_drag_cancelled = bool(line.moving) and ev.button() == _Qt_c.MouseButton.RightButton


    def _on_threshold_line_dragged(self, line):
        """sigDragged of the threshold line: while a drag is really in progress (``moving``), no earlier
        cancel note applies, so a stale one can never swallow this drag's release. pyqtgraph's own cancel
        emits sigDragged after clearing ``moving``, so it leaves its note in place."""
        if line.moving:
            self._thr_drag_cancelled = False


    def _on_threshold_line_finished(self):
        """sigPositionChangeFinished of the threshold line: a release or a right-click cancel.

        A release is the operator's completed action: apply the split, save the gate and make the shown
        color the gate used for targeting. A cancel only redraws the split at the restored line. Nothing
        is written during a drag, so writing nothing leaves every gate and ``gate_channel`` exactly as they
        were before it — an abandoned gesture must not choose the targeting gate (spec §5.6), least of all
        a color showing only its automatic median gate, which nobody set."""
        cancelled, self._thr_drag_cancelled = self._thr_drag_cancelled, False
        if cancelled:
            self._apply_threshold(False)
        else:
            self._apply_threshold(True, by_operator=True)


    def _set_external_selection(self, ids):
        """Select the given cell ids from another tab (Results). Mirrors a
        gate selection so the cells show red on the BF outline + the scatter
        top layer; passing an empty set clears the selection."""
        self._gated.clear()
        self._gated.update(int(c) for c in ids)
        self._sel["cid"] = None
        self._highlight_gated()

    def _rebuild_gate_outline_from_verts(self):
        """(Re)draw the closed polygon-gate OUTLINE from ``self._gate['verts']`` and wire it so a later
        drag re-gates via ``_apply_gate``. Shared by ``_finish_gate`` (fresh draw) and
        ``restore_transient_state`` (swap-back). It does NOT recompute ``_gated`` — membership is owned by
        ``_gated`` (finalized by the caller: _finish_gate calls _apply_gate after; restore keeps the
        restored set). No-op for a degenerate (<3-vertex) gate. Returns the ROI (or None)."""
        import pyqtgraph as _pg
        verts = list(self._gate["verts"])
        if len(verts) < 3:
            return None
        roi = _pg.PolyLineROI([list(v) for v in verts], closed=True,
                              pen=_pg.mkPen('orange', width=2))
        self._scat_plot.addItem(roi)
        self._gate["roi"] = roi
        roi.sigRegionChanged.connect(self._apply_gate)
        return roi

    def _finish_gate(self):
        verts = list(self._gate["verts"])
        for k in ("line", "dots"):
            if self._gate[k] is not None:
                self._scat_plot.removeItem(self._gate[k]); self._gate[k] = None
        self._gate["mode"] = "idle"
        if len(verts) < 3:
            self._lbl_status.setText("Gate needs at least 3 points."); return
        self._rebuild_gate_outline_from_verts()
        self._apply_gate()


    def _position_threshold(self):
        """Place the line at the user's saved gate threshold if one exists for
        this channel, else at the median FL value; then apply once (full). This
        is what makes a set gate persist across rebuilds and tab switches."""
        import numpy as _np
        if self._axis_state["y"] != "fluor":
            self._thr_line.setVisible(False); return
        _, yv = self._axis_values("fluor")
        if yv is None:
            self._thr_line.setVisible(False); return
        saved = self._load_gate_into_ui()
        if saved is not None:
            _tval = float(saved)
        else:
            finite = _np.asarray(yv, dtype=float)
            finite = finite[_np.isfinite(finite)]
            _tval = float(_np.median(finite)) if finite.size else None
        if _tval is not None:
            # The line lives in the axis's coordinates — log10 when the FL
            # axis is logged, linear otherwise.
            self._thr_line.setValue(_np.log10(_tval)
                               if (self._fl_log_y() and _tval > 0) else _tval)
        self._thr_line.setVisible(True)
        self._apply_threshold(finalize=True)


    def _set_axis(self, which, key):
        self._axis_state[which] = key
        # Axis units changed → an existing gate / selection no longer maps.
        self._clear_gate(); self._gated.clear(); self._sel["cid"] = None
        self._set_selection_outline(set()); self._spec_curve.setData([], []); self._clear_pt_overlay()
        self._recompute_scatter()
        # Update the threshold gate FIRST so a leftover line (from the previous
        # axes, e.g. still sitting at a large FL value) can't pollute the view
        # fit below. The line only applies when Y is fluorescence.
        if self._axis_state["y"] == "fluor" and self._art.get("fl"):
            self._position_threshold()
        else:
            self._thr_line.setVisible(False)
        # Then refit: the metric / orientation changed, so the previous view
        # range no longer fits (a scatter's large area range vs a histogram's
        # small count range). One-shot so it won't fight later threshold drags.
        self._fit_view_to_axes()


    def _build_cells(self):
        """Build the Explore dot plot from segmentation + FL only (no scan):
        per-cell area + fluorescence, gated by the sliding threshold line."""
        import numpy as _np
        from raman.session import raman_dataset as _rds
        st = self._targeting_bridge.state or {}
        bf = st.get("bf_img"); labels = st.get("labels")
        cells = [c for c in (st.get("mosaic_cells") or [])
                 if not c.get("excluded")]
        # The dot plot needs only per-cell data (id / area / FL from
        # mosaic_cells). The label MASK is OPTIONAL here — it is used only to
        # shade cells on the BF image; _redraw_bf_fills / _set_selection_outline
        # already no-op without it. A session saved without labels.npz must
        # still be gateable.
        if bf is None or not cells:
            # Nothing to build for THIS well, so nothing of the previous one may stay (Herb, 2026-10-21): its
            # cells and spectra would be shown, offered to Results and bundled by this well's save.
            self.forget_built_data()
            self._lbl_status.setText("Load a brightfield + segment cells in "
                               "Targeting Setup first.")
            self._lbl_status.setStyleSheet("color: #b00;")
            return
        # Start from an EMPTY analysis: the layers a previous well's band build added (raw spectra, measured
        # positions, batch ids…) are not overwritten below, and beside this well's cells they made the
        # integrity check refuse the build while the previous well's spectra stayed on screen (Herb, C3 after
        # A3, 2026-10-21). Reset in place — Results holds the art by identity.
        self._reset_art_in_place()
        # Reconstruct a label mask from the cell outlines if the session has none, so the BF gate
        # overlay works (and a re-save includes it). Done once, only when the key is empty.
        #
        # RASTERIZE EVERY CELL, not the excluded-filtered `cells` list above. The mask is a PHYSICAL
        # FACT about where cells are, and it is written into the SHARED state key that
        # targeting's `_ensure_blank_labels` consumers read — including `_auto_pick_blanks`, which
        # picks background pixels for blank reference spectra by looking for label 0. If this path
        # populated the key first with excluded cells omitted, their pixels would read as background
        # and a blank could be placed ON TOP OF A REAL CELL, contaminating the background reference.
        # Exclusion is a gating decision and belongs at draw/analysis time: `_redraw_bf_fills` builds
        # a zero-initialized LUT and fills only measured ids, so cells absent from the analysis set
        # render transparent whether or not they are in the mask.
        if labels is None:
            try:
                from raman.imaging import fl_channels as _flc_e
                labels = _flc_e.outlines_to_labels(st.get("mosaic_cells") or [], bf.shape[:2])
                st["labels"] = labels
                _logger.info("[Explore] reconstructed cell mask from outlines for "
                      "the BF overlay.")
            except Exception as _re:
                _logger.debug(f"[Explore] mask reconstruction skipped: {_re}")
        H, W = int(bf.shape[0]), int(bf.shape[1])
        _ds = max(1, int(_np.ceil(max(H, W) / float(self._VIEW_LONG_SIDE_PX))))   # == _view_window, All wells
        _ov = _np.ascontiguousarray(bf[::_ds, ::_ds]) if _ds > 1 else bf
        _lv = (self._targeting_bridge.state or {}).get("bf_base_levels")
        if _lv:
            lo, hi = float(_lv[0]), float(_lv[1])
        else:                                    # the same default Targeting Setup stores (2026-10-02)
            from raman.core.rgba_overlay import bf_display_window
            lo, hi = bf_display_window(_ov)
        # The whole slide's levels, kept for a chosen well too so the wells stay comparable by eye. A new
        # image resets the Well chooser to All wells; the same image keeps the chosen well's full-res view.
        self._bf_levels = (lo, hi)
        self._sync_well_chooser()
        self._draw_bf_view(bf, _ov if self._well_sel["well"] is None else None)
        self._apply_explore_orient()      # match Targeting Setup's flip/rotate

        ids = _np.array([int(c["id"]) for c in cells], dtype=int)
        xs = _np.array([self._as_float(c.get("x")) for c in cells])
        ys = _np.array([self._as_float(c.get("y")) for c in cells])
        area_px = _np.array([self._as_float(c.get("area_px")) for c in cells])
        # The MEASUREMENT scale (landmark fit, else the image's own metadata / objective), so the
        # axis matches what analysis_ingest reports rather than falling to px² on an unregistered
        # image that knows its own micron scale. See raman.imaging.image_scale.
        from raman.imaging.image_scale import measurement_scale as _ms_area
        umpp = _ms_area(st)[0]
        if umpp:
            self._art["area"] = area_px * float(umpp) ** 2
            self._art["area_label"] = "Cell Area (µm²)"
        else:
            self._art["area"] = area_px
            self._art["area_label"] = "Cell Area (px²)"
        # c["fl"] is keyed by the stable channel id (cid); translate to a NAME-keyed
        # art["fl"] for display and keep art["fl_cid"] = {name: cid} for id-exact gating.
        _c2n = self._fl_cid_to_name_expl()
        _cids = sorted({k for c in cells for k in (c.get("fl") or {})})
        from raman.imaging import fl_channels as _flc_u
        _uniq = _flc_u.unique_channel_names(_cids, _c2n)   # unique display keys: no channel dropped
        self._art["fl"], self._art["fl_cid"] = {}, {}
        for _cid in _cids:
            _nm = _uniq[_cid]
            self._art["fl"][_nm] = _np.array([self._as_float((c.get("fl") or {}).get(_cid))
                                        for c in cells])
            self._art["fl_cid"][_nm] = _cid
        self._art["ids"] = ids; self._art["xs"] = xs; self._art["ys"] = ys
        self._art["spectra"] = None; self._art["wn"] = None
        self._art["point_spectra"] = None; self._art["gate_group"] = None   # no per-point here
        # A cells-only art (BF+FL, no Raman) has NO measured acquisition rounds — clear round_id so a
        # prior band-built well's rounds don't linger in self._art, and point _art_raw at this art so
        # get_raw_art() (the rounds table + banners) reflects the CURRENT well, not a stale one.
        self._art["round_id"] = None
        self._art_raw = self._art
        # INTEGRITY CHOKE-POINT (roadmap P0). The ids and every FL column above are built by
        # iterating the SAME `cells` list, so row i describes the same cell in both — by
        # construction. `validate_or_raise` enforces what it CAN cheaply enforce: that every FL
        # column has one value per cell (length == n_obs) and that fl / fl_cid share a key set. It
        # does NOT detect a same-length REORDERING of a column — that has the right length and keys
        # (see test_validate_does_NOT_catch_a_reordered_fl_channel); catching it would need
        # id-keyed FL storage, i.e. the AnnData/obs migration. So this raises on a truncated,
        # extra, or mis-keyed FL column — an edit that filters one list and not the other — not on
        # a permutation, which cannot arise while both are built from one `cells` list.
        # As in the Raman+FL join, a failure is surfaced as a red "refuse + explain" status rather
        # than escaping to _build_cells' callers as an uncaught traceback.
        try:
            self._art.validate_or_raise("explore_window: BF+FL cell build")
        except _rds.DataModelError as _dme:
            self._clear_raman_display()           # never leave the previous well's spectra under a refusal
            self._lbl_status.setText(f"Data integrity error — analysis not built: {_dme}")
            self._lbl_status.setStyleSheet("color: #b00;")
            return
        # Canonical staleness signature (cells mode): per-cell id + geometry (area_px/x/y) + FL values
        # + um_per_px. A cell swap / re-exclude / readout recompute / recalibration all move it and
        # re-trigger a rebuild; _maybe_autobuild derives the SAME signature via the one helper (setter
        # ==comparer). Strictly more complete than the old cells_content_token (which omitted geometry
        # + um_per_px), and mode-tagged so it can't collide with a band signature.
        # Stamped ONLY after the validate above passes — the same reason as in the band path: a
        # DataModelError returns early, so a fingerprint written before it would mark a half-applied,
        # rejected art as current and _maybe_autobuild would never rebuild it.
        from raman.analysis.build_recipe import recipe_from_explore_state as _recipe_from_state
        self._art["built_from"] = _recipe_from_state(st, self._cfg).signature()
        self._sync_fl_combo(list(self._art["fl"].keys()))
        self._axis_state["x"] = "cell_area"
        self._axis_state["y"] = "fluor"
        self._sel["cid"] = None
        self._groups.clear(); self._gated.clear(); self._clear_gate()
        self._set_mode_cells()
        self._set_selection_outline(set())
        # A cells-only (BF+FL) view has no acquired Raman → no measured blank SPECTRA. Clear any left over
        # from a prior banded well so the Background Spectra plot cannot show stale traces; only the
        # COLLECTED blanks' positions are shown on the BF, and only when Include Blanks is on.
        self._blank_spectra = None
        self._blank_ids_collected = set()
        self._redraw_bg_spectra()
        self._refresh_blank_overlay()
        self._spec_curve.setData([], []); self._clear_pt_overlay()
        self._update_counts()                    # no Raman here: the counts line is empty, never the last well's
        self._redraw_bf_fills()
        self._recompute_scatter()
        if not _cids:                            # no FL channels/readouts on any cell (see above)
            self._thr_line.setVisible(False)
            self._lbl_status.setText("No Fluorescence readouts yet — in Targeting Setup load "
                               "a Fluorescence tiff and click 'Compute Per-Cell "
                               "Readouts', then return here.")
            self._lbl_status.setStyleSheet("color: #b00;")
        else:
            self._position_threshold()
            _note = ("" if labels is not None else "  (cell shading on the "
                     "image needs the segmentation mask; re-save the session "
                     "after segmenting to include it)")
            self._lbl_status.setText(f"{ids.size} cells — drag the orange line to "
                               "split negative / positive, then 'Export WITec "
                               f"coordinates' in Targeting Setup.{_note}")
            self._lbl_status.setStyleSheet("color: black;")
        self._notify_art_rebuilt()   # a cells-only art (round_id=None) also refreshes the rounds table


    def _show_axis_menu(self, which):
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
        for key, label in self._AXIS_MENU:
            act = menu.addAction(label)
            act.triggered.connect(
                lambda _checked=False, k=key, w=which: self._set_axis(w, k))
        menu.exec_(QCursor.pos())


    def _on_scene_click(self, ev):
        # Right-click an axis title → metric picker for that axis.
        from qtpy.QtCore import Qt
        if ev.button() == Qt.MouseButton.RightButton and not ev.double():
            sp = ev.scenePos()
            if self._scat_plot.getAxis("bottom").label.sceneBoundingRect().contains(sp):
                self._show_axis_menu("x"); ev.accept(); return
            if self._scat_plot.getAxis("left").label.sceneBoundingRect().contains(sp):
                self._show_axis_menu("y"); ev.accept(); return
        if self._gate["mode"] != "drawing":
            return
        p = self._scat_plot.getViewBox().mapSceneToView(ev.scenePos())
        if ev.double():
            self._finish_gate(); ev.accept(); return
        self._gate["verts"].append((float(p.x()), float(p.y())))
        vx = [v[0] for v in self._gate["verts"]]; vy = [v[1] for v in self._gate["verts"]]
        self._gate["dots"].setData(vx, vy)
        self._gate["line"].setData(vx, vy)
        ev.accept()

    def _refresh_round_view_banner(self, art, state):
        """Say which acquisition round(s) this window is showing. Silent when there is nothing to
        disambiguate (a legacy well / one round) — a banner on every pre-re-acquisition session would
        be noise. Tolerant of being called before the widget exists (early build)."""
        lbl = getattr(self, "_lbl_round_view", None)
        if lbl is None:
            return
        _txt = _rf.view_banner(art, (state or {}).get("round_view"),
                               (state or {}).get("acquisition_sessions"))
        lbl.setText(_txt)
        lbl.setVisible(bool(_txt))

    def _build_from_band_results(self, sync=False):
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
        import numpy as _np
        from raman.session import raman_dataset as _rds
        from raman.analysis import analysis_ingest as _ai
        from raman.core import qt_worker as _qw
        st = self._targeting_bridge.state or {}
        res = st.get("band_results")
        bf = st.get("bf_img"); labels = st.get("labels")
        if res is None or bf is None or labels is None:
            self._lbl_status.setText("Load a session + band results in Targeting "
                               "Setup first.")
            self._lbl_status.setStyleSheet("color: #b00;")
            return
        if self._build_busy["on"]:
            if not sync:
                # Async: remember that the data changed and rebuild once when the
                # in-flight build finishes (coalesces rapid successive loads).
                self._build_busy["pending"] = True
                return
            # A caller needs `art` NOW but an async build is mid-flight. Rather than
            # pump a nested event loop until it delivers (re-entrant, and up to a 20 s
            # freeze if the worker never emits), SUPERSEDE it: the generation bump below
            # makes the in-flight build's queued _apply a no-op when it fires, and we
            # rebuild inline. The stale worker keeps running its Qt-free _compute on its
            # own captured snapshot and does no harm — only _apply touches `art`, and
            # only on the main thread, so the two never race. Its coalesce is now moot.
            self._build_busy["pending"] = False
        # Claim this build: mark busy and take the next generation. Case A (nothing in
        # flight) and the sync-supersede fall-through both land here.
        self._build_busy["on"] = True
        self._build_busy["gen"] += 1
        _my_gen = self._build_busy["gen"]
        # Assemble the COMPLETE BuildRecipe on the MAIN thread — a frozen snapshot of every build
        # input (band content, labels, exclude, preprocess incl. crop, background flag, round scope,
        # per-cell FL + geometry, um_per_px, forward spine) — and derive the canonical staleness
        # signature here. This is the SAME helper the autobuild comparer calls, so setter and comparer
        # are byte-identical (no rebuild storm). The worker then builds PURELY from `_recipe` and reads
        # no widget/_state value. See build_recipe.recipe_from_explore_state + BuildRecipe.signature.
        from raman.analysis.build_recipe import recipe_from_explore_state as _recipe_from_state
        _recipe = _recipe_from_state(st, self._cfg)
        _sig = _recipe.signature()
        _base_levels = st.get("bf_base_levels")   # display overlay snapshot (NOT a build input)
        self._ex_show_busy("Processing Raman spectra…")

        def _apply(payload):
            if _my_gen != self._build_busy["gen"]:
                # Superseded: a newer (sync) build claimed the generation while this one
                # was in flight and has already updated `art` + hidden the dialog inline.
                # Applying this stale payload would clobber it and reset the user's
                # selection/gate, so do nothing (the newer build owns the busy state).
                return
            self._build_busy["on"] = False
            self._ex_hide_busy()
            if isinstance(payload, Exception):
                self._lbl_status.setText(f"Band-results ingest error: {payload}")
                self._lbl_status.setStyleSheet("color: #b00;")
                if self._build_busy.get("pending"):
                    self._build_busy["pending"] = False
                    self._build_from_band_results()
                return
            out = payload["out"]
            # _set_mode_raman preserves the user's chosen axis on a refresh and
            # clears art["fl"] (repopulated below from the FL join).
            self._set_mode_raman()
            # Same drawing as the cells build: the slide's levels kept, the chooser synced (a new image
            # resets it), then the whole-slide overview -- or the chosen well at full resolution.
            self._bf_levels = (payload["lo"], payload["hi"])
            self._sync_well_chooser()
            self._draw_bf_view(bf, payload["ov"] if self._well_sel["well"] is None else None)
            # ONE round selector, in Targeting Setup, decides which acquisition round's data is FED to
            # Explore and Results. Applied HERE, where the art is built, rather than at the bridge:
            # Explore's own plots read self._art directly while Results/Ask/Clustering pull through
            # get_art(), so filtering at the bridge would let the two disagree about which round is on
            # screen. One source of truth. Unset (the default) = every round combined, and returns the
            # same object, so a legacy well pays nothing.
            # Keep the UNFILTERED art (every round present) BEFORE applying the round-view filter, and
            # publish it via get_raw_art(). The rounds table (its own control surface) and both round
            # banners must see EVERY round: a table/banner read off the filtered art would drop the
            # excluded rounds entirely (they'd become unselectable) and mislabel a "2 of 3" subset as
            # "all rounds combined". apply_round_view(·, None) returns the SAME object, so a legacy /
            # all-rounds well keeps _art_raw is out and pays nothing.
            self._art_raw = out
            out = _rf.apply_round_view(out, st.get("round_view"))
            self._refresh_round_view_banner(self._art_raw, st)
            self._art["ids"] = out["ids"]; self._art["spectra"] = out["spectra"]
            self._art["wn"] = out["wn"]; self._art["xs"] = out["xs"]; self._art["ys"] = out["ys"]
            self._art["area"] = out["area"]; self._art["area_label"] = out["area_label"]
            self._art["point_spectra"] = out["point_spectra"]   # per-point retained
            self._art["gate_group"] = out["gate_group"]
            self._art["round_id"] = out["round_id"]              # per-cell acquisition round (crit-1)
            # Plate/experiment SPINE + first-class RAW keys (Phase 1 C1). analysis_ingest.build_art_from_merged
            # stamps these at the choke-point, but the 13-key legacy sync above only ever reached self._art_raw
            # (rounds table / banners) — the analysis-facing self._art (read by every Results/Ask/Clustering
            # panel via get_art()) was left with the RamanDataset defaults (None/{}), so pooled analysis / the
            # split-governor / n_batches would silently read a None spine even after ingest computed real values.
            # Copy EXACTLY the spine+raw keys build_art_from_merged emits, sourced from the round-filtered `out`
            # so the per-cell arrays (batch_id, spectra_raw) and the cid-keyed per-point raw layer stay aligned
            # to the filtered `ids` — NOT from self._art_raw, which is unfiltered. In place (self._art["k"]=…),
            # never a rebind: Results captures this object BY IDENTITY (results_window get_art()), and the
            # dataset routes these onto typed fields. `out.get` is defensive; identity scalars pass through
            # verbatim (None on the current app path, correct on the RamanDataset).
            self._art["batch_id"] = out.get("batch_id")           # per-cell batch obs (spine)
            self._art["experiment_id"] = out.get("experiment_id") # dataset-level identity scalar
            self._art["well_id"] = out.get("well_id")             # dataset-level identity scalar
            self._art["spectra_raw"] = out.get("spectra_raw")     # first-class RAW per-cell means (A19)
            self._art["point_spectra_raw"] = out.get("point_spectra_raw")  # first-class RAW per-point
            # WHERE each surviving point was measured (its planned pixel, in the labels frame). Same
            # cid-keyed shape as point_spectra and round-filtered by `out` with it, so the within-cell
            # map cannot be drawn from one round's positions over another round's spectra.
            self._art["point_xy"] = out.get("point_xy")
            self._art["wn_raw"] = out.get("wn_raw")               # native/uncropped axis for the raw spectra
            # Stash the mean-blank vector (or None) so the co-primary RAW path in
            # Group Stats / Ask subtracts the same background when the toggle is on.
            st["background_spectrum"] = payload.get("background")
            # DISPLAY-only: the preprocessed blank spectra for the Include Blanks toggle (comparable to
            # the cell spectra). Held on the window, refreshed via the toggle; NEVER fed to analysis.
            self._blank_spectra = payload.get("blanks")
            # The ids of the blanks actually COLLECTED, so the BF overlay shows only those positions.
            self._blank_ids_collected = set(payload.get("blank_cids") or [])
            # payload["fl"] is keyed by cid (computed off-thread); translate to a NAME-keyed
            # art["fl"] here on the MAIN thread (widget reads) + keep the fl_cid map.
            _c2n = self._fl_cid_to_name_expl()
            from raman.imaging import fl_channels as _flc_u
            _uniq = _flc_u.unique_channel_names(list(payload["ch_fl"] or []), _c2n)
            self._art["fl"], self._art["fl_cid"] = {}, {}
            for _cid in (payload["ch_fl"] or []):
                _nm = _uniq[_cid]
                self._art["fl"][_nm] = payload["fl"][_cid]
                self._art["fl_cid"][_nm] = _cid
            # INTEGRITY CHOKE-POINT (roadmap P0). The worker joined FL onto the Raman cells BY CELL
            # ID, in the same id order as the spectra rows. This is the one place a Raman row and an
            # FL value are married, and everything downstream — the FL gate, the group statistics,
            # the exported point list — trusts that marriage. `validate_or_raise` catches a
            # truncated, extra, or mis-keyed FL column (length / key-set mismatch), NOT a same-length
            # reordering (which needs id-keyed storage; see test_validate_does_NOT_catch_a_reordered_fl_channel).
            # A failure is surfaced as "refuse + explain" (a red status), the same treatment the
            # worker-side ingest failure gets in the `payload is Exception` branch above — NOT left to
            # escape this QueuedConnection slot as an uncaught traceback, and NOT drawing a scatter
            # from data we just declared inconsistent.
            try:
                self._art.validate_or_raise("explore_window: Raman + FL join")
            except _rds.DataModelError as _dme:
                self._lbl_status.setText(f"Data integrity error — analysis not built: {_dme}")
                self._lbl_status.setStyleSheet("color: #b00;")
                if self._build_busy.get("pending"):
                    self._build_busy["pending"] = False
                    self._build_from_band_results()
                return
            # Stamp the staleness fingerprint ONLY now — the art is fully built AND validated, so the
            # value the autobuild comparer meets always describes an art that was actually applied.
            # `_sig` is still the signature of the SAME main-thread recipe frozen before the build (the
            # setter==comparer symmetry is untouched); only the moment it is STORED moved. Stamping it
            # before the validate above meant a DataModelError — which returns early, leaving _groups /
            # _gated / _gate un-wiped, the scatter un-redrawn and no _notify_art_rebuilt — still left
            # `built_from` EQUAL to what _maybe_autobuild computes, so the gate declared the
            # half-applied art current and never rebuilt it again (sticky failed art).
            self._art["built_from"] = _sig
            self._sync_fl_combo(list(self._art["fl"].keys()))
            self._sel["cid"] = None
            self._groups.clear(); self._gated.clear(); self._clear_gate()
            self._redraw_bf_fills()
            self._set_selection_outline(set())
            self._spec_curve.setData([], []); self._clear_pt_overlay()
            self._apply_spins_to_regions()
            self._recompute_scatter()
            self._redraw_bg_spectra()          # refresh the Background Spectra plot (no-op unless on)
            self._refresh_blank_overlay()      # refresh the BF orange squares (no-op unless on)
            _nu = int(out.get("n_unmatched", 0))
            self._lbl_status.setText(
                f"{self._art['ids'].size} cells from band results — click a cell or a "
                "scatter point to see its spectrum."
                + (f"  ({_nu} id(s) not in this segmentation — skipped)"
                   if _nu else ""))
            self._lbl_status.setStyleSheet("color: black;")
            self._update_counts()
            # Spectra are ready → auto-compute UMAP/t-SNE in the background so
            # the Clustering tab opens without a wait (no-op if already cached
            # / in flight for this data).
            try:
                self._precompute_embeddings(self._art.get("spectra"), self._art.get("ids"))
            except Exception:
                _logger.debug("background precompute of umap/t-sne embeddings", exc_info=True)
            # If more band data arrived mid-build, rebuild once more now.
            if self._build_busy.get("pending"):
                self._build_busy["pending"] = False
                self._build_from_band_results()
            # The (possibly async) build has landed and self._art / _art_raw are now current — tell any
            # listener (e.g. Targeting Setup's rounds table) so it can refresh off the freshly-built art
            # instead of the stale one it read when the load first fired _refresh_round_ui.
            self._notify_art_rebuilt()

        def _compute():
            # Qt-FREE heavy half. Only pure numpy/preprocessing here — never
            # touch a widget or pyqtgraph item (runs on a worker thread when
            # async). Returns the payload dict, or the Exception on failure.
            try:
                from raman.imaging import background as _bgm
                # Build PURELY from the frozen recipe (no self._cfg / _state / widget reads). Every
                # input — preprocessor, exclude set, round map, committed flag, background — is carried
                # by `_recipe`, so the build's inputs are exactly those the signature hashed.
                out = _ai.build_art_from_merged(_recipe)
                H, W = int(bf.shape[0]), int(bf.shape[1])
                ds = max(1, int(_np.ceil(max(H, W) / float(self._VIEW_LONG_SIDE_PX))))
                ov = _np.ascontiguousarray(bf[::ds, ::ds]) if ds > 1 else bf
                _lv = _base_levels
                if _lv:
                    lo, hi = float(_lv[0]), float(_lv[1])
                else:                            # the same default Targeting Setup stores (2026-10-02)
                    from raman.core.rgba_overlay import bf_display_window
                    lo, hi = bf_display_window(ov)
                # Join per-cell FL readouts onto the Raman cells BY CELL ID, aligned to out["ids"], so
                # the Fluorescence scatter axis works in Raman mode. Sourced from the recipe (the single
                # input snapshot), NOT a fresh _state read — keeps the build's inputs pure and symmetric
                # with the signature. NaN where a cell has no FL.
                _fl_by_id = _recipe.fl_by_id
                _ch_fl = sorted({_k for _fl in _fl_by_id.values() for _k in _fl})
                if _ch_fl:
                    fl = {_ch: _np.array(
                        [self._as_float(_fl_by_id.get(int(_id), {}).get(_ch))
                         for _id in out["ids"]]) for _ch in _ch_fl}
                else:
                    fl = {}
                # Mean blank vector for the co-primary RAW path (stashed on _state in _apply); derived
                # from the recipe's point_spectra exactly as build_art_from_merged derives it internally.
                _bg = (_bgm.mean_blank_spectrum(_recipe.point_spectra)
                       if _recipe.background_on else None)
                # DISPLAY-only preprocessed BLANK spectra for the Include Blanks toggle. Each collected
                # blank sub-spectrum is run through the SAME preprocessor instance build_art_from_merged
                # just FITTED on the cell means (recipe.preprocessor is fitted in place above), so blanks
                # share the cells' exact crop + baseline/denoise params + substrate direction and are
                # directly comparable on the two-band scatter. Same background subtracted as the cells
                # (None when off). transform() raises if the build fitted nothing (no cells) -> None.
                _blanks = None
                # The stable ids of the blanks that were actually MEASURED (present in point_spectra),
                # so the BF overlay can show only collected positions, not every placed blank_px.
                _bcids = sorted({int(_cid) for (_k, _cid) in (_recipe.point_spectra or {})
                                 if _k == "blank"})
                _braw = [_np.asarray(_subs[_s], dtype=float)
                         for (_k, _cid), _subs in (_recipe.point_spectra or {}).items()
                         if _k == "blank" for _s in sorted(_subs)]
                if _braw:
                    try:
                        _stack = _bgm.subtract_background(_np.asarray(_braw, dtype=float), _bg)
                        _blanks = _np.asarray(_recipe.preprocessor.transform(_stack), dtype=float)
                    except Exception:
                        _blanks = None
                return {"out": out, "ov": ov, "lo": lo, "hi": hi, "ds": ds,
                        "H": H, "W": W, "fl": fl, "ch_fl": _ch_fl,
                        "background": _bg, "blanks": _blanks, "blank_cids": _bcids}
            except Exception as e:
                return e

        if sync:
            # Inline: block (behind the busy dialog) so `art` is ready on return.
            _apply(_compute())
            return

        # Async: heavy Qt-free compute on a worker thread; _apply runs on the MAIN thread via on_done.
        # _compute internalizes its own exceptions (returns the Exception), so _apply's
        # isinstance(payload, Exception) branch handles failure — no on_error needed. The generation
        # guard in _apply drops a superseded build; run_task keeps the task alive until _apply fires
        # (retiring the manual self._build_busy["sig"] keep-alive + the GC footgun it guarded).
        # group="band-build" lets the active-well swap quiesce an in-flight build via
        # cancel_build() (which also un-strands _build_busy). A superseding same-group task
        # cancels the prior — the SAME coalescing intent as the _build_busy guard, which is
        # kept as the in-window debounce; the group only adds an external cancel handle.
        _qw.run_task(_compute, on_done=_apply, name="band-build", group="band-build")


    def cancel_build(self):
        """Quiesce an in-flight band-build for the active-well swap (BLOCKER-FIX B).

        Cancelling the task alone is NOT enough: ``_apply`` is the ONLY place ``_build_busy['on']`` is
        reset, and a cancelled task's ``_apply`` never fires, so a bare ``cancel_group('band-build')``
        would leave ``on`` stuck ``True``. The next well's ``autobuild()`` would then see ``on==True`` +
        async, set ``pending``, and return WITHOUT building — Explore keeps showing the OLD well. So we
        also clear the busy flag (and its coalesce ``pending``) and hide the busy dialog here, leaving the
        window ready to rebuild for the destination well. Idempotent and safe when nothing is in flight."""
        from raman.core import qt_worker as _qw
        _qw.cancel_group("band-build")
        self._build_busy["on"] = False
        self._build_busy["pending"] = False
        self._ex_hide_busy()

    def _reset_art_in_place(self):
        """Empty the analysis IN PLACE (every routed key back to a fresh RamanDataset's value, the extras
        cleared): ``get_art`` and Results hold the object by identity, so it is never rebound — and never
        ``clear()``-ed, whose routed ``__delitem__`` raises and is swallowed (see :meth:`forget_built_data`)."""
        from raman.session.raman_dataset import RamanDataset as _RDS
        fresh = _RDS()
        for key in _RDS._KEY_TO_ATTR:
            self._art[key] = fresh[key]
        self._art._extra.clear()
        self._art_raw = None

    def _clear_raman_display(self):
        """Take a previous analysis's Raman off the screen: the selected cell's spectrum and points, the
        background spectra and the counts line."""
        self._spec_curve.setData([], [])
        self._clear_pt_overlay()
        self._blank_spectra = None
        self._blank_ids_collected = set()
        self._redraw_bg_spectra()
        self._update_counts()

    def art_is_current(self):
        """Was the analysis built from the well now on screen? Its build signature against the one the
        current state gives (the same helper both builds stamp with). A session save asks before it bundles
        results, so a well can never be saved with results built for another (Herb, 2026-10-21)."""
        built = self._art.get("built_from") if getattr(self, "_art", None) is not None else None
        if built is None:
            return False
        from raman.analysis.build_recipe import recipe_from_explore_state as _recipe_from_state
        return built == _recipe_from_state(self._targeting_bridge.state or {}, self._cfg).signature()

    def forget_built_data(self):
        """Forget everything built for the experiment being closed — New Experiment's close (spec
        2026-10-20 §3.2 step 5). Nothing of the old experiment may appear in the new one (spec §5).

        Why it is needed: neither ``well_swap.clear_workspace`` nor a later autobuild clears what Explore
        built — with no band results and no cells ``_maybe_autobuild`` neither rebuilds nor clears. So the
        old cells and spectra stayed: on the canvas, in Targeting Setup's rounds table, and, measured by the
        2026-10-20 audit, in the next well's bundle, whose image-only save copied them in as ``results.csv``.

        The art is reset IN PLACE, never rebound: ``get_art`` and Results hold that object by identity. Never
        ``self._art.clear()`` / ``pop`` / ``del`` — the routed ``__delitem__`` raises ``KeyError``, which
        ``MutableMapping.clear()`` swallows, so it would silently clear nothing.

        Runs after ``clear_workspace``: the counts, the Well chooser and the round banner read the bridge's
        state, which must already be empty. Last, :meth:`_notify_art_rebuilt`, so the rounds table re-reads
        the now-empty art (the cells-only build does the same). Before ``open()`` there is nothing built and
        nothing to forget."""
        if getattr(self, "_art", None) is None or getattr(self, "_build_busy", None) is None:
            return
        self.cancel_build()
        self._reset_art_in_place()
        self._groups.clear()
        self._blank_spectra = None
        self._blank_ids_collected = set()
        self._well_sel.update(well=None, img=None, drawn=None)

        def _quietly(what, fn):
            try:
                fn()
            except Exception:
                _logger.debug("forget_built_data: %s failed", what, exc_info=True)

        _quietly("gate", self._clear_gate)
        _quietly("selection", self._clear_selection)        # _gated, _sel, outline, curve, points, scatter
        _quietly("bright field", self._ex_bf.clear)         # not _redraw_bf_fills: a no-op when ids is None
        _quietly("fills", self._ex_cov.clear)
        _quietly("heat points", self._clear_heat_points)
        _quietly("background spectra", self._redraw_bg_spectra)
        _quietly("blank overlay", self._refresh_blank_overlay)
        _quietly("well chooser", self._sync_well_chooser)
        _quietly("fl combo", lambda: self._sync_fl_combo([]))
        _quietly("threshold line", lambda: self._thr_line.setVisible(False))
        _quietly("fl count", lambda: self._fl_count_lbl.setText(""))
        _quietly("export summary", lambda: self._lbl_export.setText(""))
        _quietly("round banner",
                 lambda: self._refresh_round_view_banner(self._art, self._targeting_bridge.state or {}))
        _quietly("status", lambda: self._lbl_status.setText(""))
        _quietly("counts", self._update_counts)
        self._notify_art_rebuilt()


    def capture_transient_state(self):
        """Snapshot the per-well Explore view + group state for the active-well swap (M2 C2 / Herb's Q2 =
        restore exactly as left). Returns a PLAIN, deep-copied, Qt-free dict — it holds NONE of the live
        pyqtgraph handles (``_gate['roi']/'line'/'dots'``), only the gate ``mode`` + ``verts``, so the
        WellHandle can carry it (and it pickles). The band-build ``_apply`` wipes ``_groups``/``_gated``/
        ``_gate`` on rebuild (explore_window ~1617), so the swap captures this BEFORE loading the next
        well and restores it after the destination art is built."""
        import copy
        return {
            "sel": copy.deepcopy(self._sel),
            "groups": copy.deepcopy(self._groups),
            "gated": [int(c) for c in self._gated],          # membership set → list (Qt-free, ordered)
            "axis_state": copy.deepcopy(self._axis_state),
            "view_mode": copy.deepcopy(self._view_mode),
            "heat": copy.deepcopy(self._heat),
            # ONLY the polygon geometry + mode — never the live ROI/line/dots items.
            "gate": {"mode": self._gate["mode"],
                     "verts": [list(v) for v in (self._gate["verts"] or [])]},
        }

    def restore_transient_state(self, snap):
        """Re-apply a ``capture_transient_state`` snapshot after the destination well's art is built.
        Repopulates ``_sel``/``_groups``/``_gated``/``_axis_state``/``_view_mode``/``_heat`` IN PLACE (the
        Explore ops — e.g. ``get_groups`` — captured these objects by identity, so they must be mutated,
        not rebound), forces the gate ``mode`` to ``idle``, then re-applies the visuals via the existing
        redraws and redraws the polygon OUTLINE from ``verts``. Restoring the ``_gated`` MEMBERSHIP SET is
        what re-gates cells (every downstream consumer reads ``_gated``, not the polygon), so the outline
        is cosmetic and we do NOT recompute it. A falsy snapshot is a no-op."""
        if not snap:
            return
        self._sel.clear(); self._sel.update(snap.get("sel") or {"cid": None})
        self._groups.clear()
        self._groups.update({int(k): v for k, v in (snap.get("groups") or {}).items()})
        self._gated.clear()
        self._gated.update(int(c) for c in (snap.get("gated") or []))
        _ax = snap.get("axis_state") or {"x": "band_a", "y": "band_b"}
        self._axis_state.clear(); self._axis_state.update(_ax)
        self._view_mode.clear(); self._view_mode.update(snap.get("view_mode") or {"mode": None})
        self._heat.clear(); self._heat.update(snap.get("heat") or {})
        self._heat.setdefault("mode", "cell")     # a snapshot from before this feature carries neither
        self._heat.setdefault("interp", "krige")
        self._sync_heat_controls()
        # Gate: reset the live items, restore the geometry, force idle. _clear_gate keeps the full key
        # structure (roi/line/dots→None) that _clear_gate/_finish_gate rely on.
        _gsnap = snap.get("gate") or {}
        self._clear_gate()
        self._gate["verts"] = [list(v) for v in (_gsnap.get("verts") or [])]
        self._gate["mode"] = "idle"
        # Re-apply the axis / heat / group visuals via the existing redraws (they READ the attrs set
        # above), then re-highlight the restored gated membership.
        self._redraw_bf_fills()
        self._recompute_scatter()
        self._highlight_gated()
        # Cosmetic: redraw the polygon outline from the restored verts (does not touch _gated).
        self._rebuild_gate_outline_from_verts()


    def _build(self):
        # Banded multi-point results are the Raman source for Explore. A session without
        # them shows the cell/FL dot plot. The pilot whole-region area-scan analysis (which
        # assumed one spectrum per cell and could not represent the banded multi-point model)
        # was removed 2026-07-10. `scan_path` is still used by the Targeting coverage overlay
        # (`_apply_scan_from_path`) — a separate feature that only tallies measured cell ids.
        st = self._targeting_bridge.state or {}
        if st.get("band_results") is not None:
            self._build_from_band_results()
            return
        self._build_cells()            # no banded Raman → cell/FL dot plot


    def _maybe_autobuild(self, sync=False):
        """Called when entering Explore: build from the currently loaded
        session/scan if there's data and it hasn't already been built from
        that same scan. Leaves the panel empty (with a hint) if no data.

        `sync=True` forces the band-results build to complete before returning
        (used by callers that read `art` immediately, e.g. Results snapshot /
        Results-mode entry); the default is the responsive async build."""
        st = self._targeting_bridge.state or {}
        # NOTE: the old "Subtract background (blanks)" checkbox was replaced by the DISPLAY-only "Include
        # Blanks" toggle (2026-07-22). The `subtract_background` build input is UNCHANGED — the recipe
        # still reads st["subtract_background"], so a session saved with it on still subtracts on load —
        # but it is no longer surfaced or synced to a widget here (Include Blanks never sets it).
        if st.get("band_results") is not None:     # active source; wins over scan
            # The canonical staleness signature — computed by the SAME helper the band setter uses, so
            # setter==comparer (byte-identical for unchanged inputs → no rebuild storm). It moves on any
            # input that changes the built art: band content, exclude, preprocess (incl. crop), the
            # background flag, round-view scope, per-cell FL/geometry, labels, um_per_px. (Previously a
            # `band_results_token|bg|rv` string that OMITTED exclude/preprocess/FL/labels/um_per_px, so
            # those edits silently served a stale art.)
            from raman.analysis.build_recipe import recipe_from_explore_state as _recipe_from_state
            _expect = _recipe_from_state(st, self._cfg).signature()
            if _expect != self._art.get("built_from"):
                self._build_from_band_results(sync=sync)
            else:
                self._refresh_well_choice()
            self._update_counts()
            return
        # No banded Raman → the cell/FL dot plot. `scan_path` no longer drives an Explore build
        # (the pilot area-scan analysis was removed 2026-07-10); it only feeds the Targeting
        # coverage overlay. Guard the build on the cells CONTENT TOKEN — the same value
        # `_build_cells` writes to `built_from` — so re-entry with unchanged cells is a no-op and
        # the user's in-progress FL gate / groups / selection survive. (Keying on `scan_path`
        # here compared a path against a token: never equal → rebuild every re-entry → gate-wipe.)
        cells = [c for c in (st.get("mosaic_cells") or [])
                 if not c.get("excluded")]
        from raman.analysis.build_recipe import recipe_from_explore_state as _recipe_from_state
        token = _recipe_from_state(st, self._cfg).signature()
        if cells and self._art.get("built_from") != token:
            self._build_cells()
        elif not cells and self._art.get("built_from") is not None:
            self.forget_built_data()              # a well with nothing to build keeps nothing of the last one
        else:
            self._refresh_well_choice()

    def _refresh_well_choice(self):
        """Explore re-entered WITHOUT a rebuild: the wells may have been renamed, moved or removed in
        Targeting Setup meanwhile (they are not a build input). Re-list them, and redraw only when the
        choice fell back to All wells or the chosen well's window moved -- otherwise the operator's zoom
        into the well survives the tab switch."""
        if self._art.get("ids") is None:
            return
        changed = self._sync_well_chooser()
        bf = (self._targeting_bridge.state or {}).get("bf_img")
        moved = (bf is not None and self._well_sel["well"] is not None
                 and self._view_window(int(bf.shape[0]), int(bf.shape[1])) != self._well_sel.get("drawn"))
        if changed or moved:
            self._show_well_view()


    @staticmethod
    def _round_view_token(st):
        """Canonical cache key for the current round-view selection, folded into the build signature so
        a round include/exclude actually re-triggers the round-filtered rebuild. The build is otherwise
        debounced on ``band_results_token|bg`` — which a ``round_view`` change does not move — so without
        this an unchecked round would be silently kept in every downstream analysis. ``None`` = all
        rounds; a str = one round; a set = an explicit subset (order-independent)."""
        rv = (st or {}).get("round_view")
        if rv is None:
            return "all"
        if isinstance(rv, str):
            return "one:" + rv
        return "set:" + ",".join(sorted(str(x) for x in rv))

    def _notify_art_rebuilt(self):
        """Invoke post-rebuild listeners after ``self._art`` (and ``_art_raw``) are current — for UIs
        that read ``get_raw_art``/``get_art`` and must refresh once an ASYNC build lands. Without this the
        Targeting-Setup rounds table, refreshed synchronously on load before the build completes, would
        stay empty (or show a prior well's rounds) until the operator happened to trigger another refresh.

        Listeners live in the shared ``_explore_ops`` dict (registered via
        ``ExploreDataSource.add_art_rebuilt_listener``), so registration works regardless of the
        explore/targeting build order. A listener that raises is logged, never propagated."""
        for _cb in list(self._explore_ops.get("art_rebuilt_listeners", ())):
            try:
                _cb()
            except Exception:
                _logger.debug("art-rebuilt listener failed", exc_info=True)

    def open(self):
        """Explore mode (standalone full-window panel): browse the targeted
        Raman data collected for the loaded session. Mirrors Setup's analysis
        features — Selected-Cell Spectra + Two-Band Scatter — but sourced from
        the Targeting Setup session + scan. Click a measured cell (or a scatter
        point) to see its preprocessed spectrum. (Gating/grouping: future.)"""
        # --- capture-binding preamble: rebind the 8 symtable-verified main()-captures as locals so the
        # widget-build body below (and its connection lambdas) resolve them exactly as the original
        # _open_explore_window did. All 8 are read-only here, so these locals are never shadowed. ---
        cfg = self._cfg
        viewer = self._viewer
        _cluster_palette = self._cluster_palette
        _explore_ops = self._explore_ops
        _precompute_embeddings = self._precompute_embeddings
        _targeting_bridge = self._targeting_bridge
        _targeting_shared = self._targeting_shared
        _explore_windows = self._explore_windows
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

        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        splitter = QSplitter(Qt.Horizontal)
        outer.addWidget(splitter)

        # ---- LEFT: BF + measured-cell FILLS (clickable) --------------------
        bf_plot = _pg.PlotWidget()
        self._bf_plot = bf_plot   # Phase-B batch promotion
        bf_plot.setBackground('w')
        bf_plot.setAspectLocked(True)
        bf_plot.invertY(True)
        bf_plot.hideAxis('left'); bf_plot.hideAxis('bottom')
        bf_plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        from qtpy.QtCore import QTimer as _QT_ex

        try:
            from qtpy.QtWidgets import QGraphicsView as _QGV_ex
            bf_plot.setTransformationAnchor(
                _QGV_ex.ViewportAnchor.AnchorViewCenter)
        except Exception:
            _logger.debug("setting brightfield view transformation anchor failed", exc_info=True)
        # Debounce: re-apply the orientation ONCE ~30 ms after the last resize event,
        # so a settle burst coalesces into a single apply (no shake) while a real
        # resize (heatmap colorbar toggled on/off, window resize) still re-anchors the
        # rotation. Replaces the earlier skip-if-unchanged guard, which left the
        # rotation stale after a resize (the "rotates when the heatmap is on" bug).
        _ex_orient_timer = _QT_ex(); _ex_orient_timer.setSingleShot(True)
        _ex_orient_timer.setInterval(30)
        _ex_orient_timer.timeout.connect(self._apply_explore_orient)
        bf_plot.getViewBox().sigResized.connect(lambda *a: _ex_orient_timer.start())
        _targeting_shared["reapply_explore_orient"] = self._apply_explore_orient
        # Paint-hold hook: the switch handler freezes the BF plot before showing Explore so the
        # un-oriented frame never flashes; _apply_explore_orient re-enables paint once oriented.
        _targeting_shared["hold_explore_paint"] = lambda: bf_plot.setUpdatesEnabled(False)

        _ex_bf = _pg.ImageItem(axisOrder='row-major', autoDownsample=True)
        self._ex_bf = _ex_bf   # Phase-B wave promotion
        bf_plot.addItem(_ex_bf)
        # Measured cells are shown as FILLED footprints (RGBA built from the
        # label mask), like the Targeting Setup coverage view — not dots. Fills
        # scale naturally with zoom (they're an image). autoDownsample MUST stay
        # False: these overlays are drawn at OVERVIEW resolution and mapped onto
        # the full-res box via setRect (see _redraw_bf_fills), so pyqtgraph never
        # re-downsamples a gigapixel RGBA on every zoom frame (which is what made
        # the overlay sluggish once per-cell readouts populated the fills).
        _ex_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        self._ex_cov = _ex_cov   # Phase-B batch promotion
        _ex_cov.setZValue(5)
        bf_plot.addItem(_ex_cov)
        # Cyan MEMBRANE OUTLINE of the currently selected / gated cell(s) —
        # an RGBA overlay tracing each selected label's boundary (not a ring).
        # Also overview-resolution + setRect; autoDownsample stays False.
        _ex_sel_cov = _pg.ImageItem(axisOrder='row-major', autoDownsample=False)
        self._ex_sel_cov = _ex_sel_cov   # Phase-B batch promotion
        _ex_sel_cov.setZValue(8)
        bf_plot.addItem(_ex_sel_cov)
        # Blank/background target spots (orange squares), shown after an export so
        # the user can see where the cell-free background points landed.
        _ex_blanks = _pg.ScatterPlotItem(
            pen=_pg.mkPen('black', width=1), brush=_pg.mkBrush(255, 140, 0),
            size=11, symbol='s', pxMode=True)
        self._ex_blanks = _ex_blanks   # Phase-B batch promotion
        _ex_blanks.setZValue(9)
        bf_plot.addItem(_ex_blanks)
        # The MEASURED Raman points, in the per-point heat-map modes. TWO items, because pyqtgraph
        # sizes one item one way only: _ex_pts_true is in DATA units (the real ~1.3 um laser spot,
        # 1.4 px at this project's scale -- correct at every zoom, sub-pixel at a whole-well view),
        # and _ex_pts is a constant-on-screen ring so the points can be FOUND at that view. The ring
        # is a locator, not an area claim. Both stay empty outside those modes (_clear_heat_points).
        _ex_pts_true = _pg.ScatterPlotItem(pen=None, size=1.4, symbol="o", pxMode=False)
        self._ex_pts_true = _ex_pts_true
        _ex_pts_true.setZValue(10)
        bf_plot.addItem(_ex_pts_true)
        # HOLLOW: brush=None, and each point's own colour goes in its PEN (_draw_heat_spots). A filled
        # constant-size disc would paint one 1.3 um measurement's colour over ~2,565x the area it
        # measured at a whole-well view, and the seven of one cell would merge into one blob.
        _ex_pts = _pg.ScatterPlotItem(brush=None, size=POINT_LOCATOR_RING_PX,
                                      symbol="o", pxMode=True)
        self._ex_pts = _ex_pts
        _ex_pts.setZValue(11)
        bf_plot.addItem(_ex_pts)
        self._heat_point_spacing = None
        self._field_note = ""
        # A pyqtgraph zoom never redraws the fills, so the one thing that depends on the zoom -- whether
        # a constant-size locator ring still locates the measurements or swallows the cell -- has to
        # follow the view's own range changes. The handler only toggles visibility and one label.
        try:
            bf_plot.getViewBox().sigRangeChanged.connect(self._sync_point_spot_scale)
        except Exception:
            _logger.debug("wiring the locator-ring zoom rule to the BF view failed", exc_info=True)

        # ---- COLORBAR (pyqtgraph ColorBarItem), shown only in heatmap mode --
        cbar_widget = _pg.GraphicsLayoutWidget()
        self._cbar_widget = cbar_widget
        cbar_widget.setBackground('w')
        cbar_widget.setMinimumWidth(150); cbar_widget.setMaximumWidth(180)
        cbar_widget.setMaximumHeight(460)      # don't fill the whole window
        _cbar_label = "Mean Intensity in Band A (a.u.)"
        try:
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), colorMap=self._get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        except TypeError:
            # Older pyqtgraph uses `cmap=` instead of `colorMap=`.
            _cbar = _pg.ColorBarItem(
                values=(0.0, 1.0), cmap=self._get_pg_cmap("magma"),
                label=_cbar_label, interactive=False, width=22)
        self._cbar = _cbar   # Phase-B batch promotion
        cbar_widget.addItem(_cbar)
        # Wrap with vertical spacers so the (capped-height) colorbar sits
        # centered rather than stretching the full window height.
        cbar_container = QWidget()
        self._cbar_container = cbar_container   # Phase-B batch promotion
        _cbar_lay = QVBoxLayout(cbar_container)
        _cbar_lay.setContentsMargins(0, 0, 0, 0)
        _cbar_lay.addStretch(1)
        _cbar_lay.addWidget(cbar_widget)
        _cbar_lay.addStretch(1)
        cbar_container.setVisible(False)

        # ---- RIGHT: controls + spectra + scatter ---------------------------
        # Wrapped in a vertical QScrollArea (requirement 6): with three plots (Selected-Cell Spectra, the
        # new Background Spectra, and the Two-Band Scatter) plus the gate/group controls, the column no
        # longer always fits a short window, so it scrolls instead of squashing every plot below its
        # minimum. setWidgetResizable keeps the inner column at the viewport width (never a horizontal
        # scrollbar); the plots keep their stretch factors within whatever height the viewport gives.
        right = QWidget()
        right_l = QVBoxLayout(right)

        hdr = QLabel("Explore — targeted Raman")
        self._hdr = hdr   # Phase-B wave promotion
        hdr.setStyleSheet("font-weight: bold;")
        right_l.addWidget(hdr)
        btn_build = QPushButton("Refresh From Current Scan")
        right_l.addWidget(btn_build)
        # Which acquisition round(s) this window is fed (set by the ONE selector in Targeting Setup).
        # Shown because a plot read off the wrong subset is a SILENT error: it looks normal, it just
        # answers a different question. Hidden when there is nothing to disambiguate.
        lbl_round_view = QLabel("")
        self._lbl_round_view = lbl_round_view
        lbl_round_view.setWordWrap(True)
        lbl_round_view.setStyleSheet("color: #2a6099; font-weight: bold;")
        lbl_round_view.setVisible(False)
        right_l.addWidget(lbl_round_view)
        lbl_status = QLabel("Load a session + Raman scan in Targeting Setup, "
                            "then click Build.")
        self._lbl_status = lbl_status   # Phase-B batch promotion
        lbl_status.setWordWrap(True); lbl_status.setStyleSheet("color: gray;")

        # Heatmap toggle + colormap dropdown (color cells by Band A intensity).
        btn_heatmap = QPushButton("Heatmap: Band A")
        self._btn_heatmap = btn_heatmap   # Phase-B batch promotion
        btn_heatmap.setCheckable(True)
        btn_heatmap.setToolTip("Color the cells on the BF by their Band A "
                               "intensity (a heat map), with a colorbar.")
        cmap_combo = QComboBox()
        self._cmap_combo = cmap_combo   # Phase-B batch promotion
        for _cn in ("magma", "inferno", "viridis", "plasma",
                    "cividis", "turbo", "gray"):
            cmap_combo.addItem(_cn)
        # HOW the heat map reads the per-point data behind each cell. The label the operator picks IS
        # the methodological statement, which is why the interpolator is named in the mode itself.
        heat_mode_combo = QComboBox()
        self._heat_mode_combo = heat_mode_combo
        for _mk, _ml in HEAT_MODES:
            heat_mode_combo.addItem(_ml, _mk)
        heat_mode_combo.setToolTip(
            "What the heat map colours. One Colour per Cell is the mean of that cell's points. "
            "Measured Points draws each acquired point at its own position and claims nothing "
            "between them. A Within-Cell Gradient interpolates between those points to show the "
            "chemical gradient inside the cell, with the measured points kept drawn on top so it is "
            "always visible how much of the picture is interpolation. The points are drawn at the "
            "PLANNED pixels of the export, not where the stage actually landed \u2014 the note under "
            "the plots says how far apart those can be.")
        heat_mode_combo.setEnabled(False)
        # WHICH interpolator the gradient uses, named in full. Shown only in gradient mode, and never
        # a hidden default: at about seven points per cell the interpolator is a real methodological
        # choice (see cell_field_map), so the operator reads it off the screen rather than the source.
        lbl_interp = QLabel("Interpolation:")
        self._lbl_interp = lbl_interp
        interp_combo = QComboBox()
        self._interp_combo = interp_combo
        # SHORT names in the combo, the full statement in the tooltip and in the standing note: the
        # full sentence as the combo's own text took this row's minimum width from 442 to 867 px, and
        # the only elastic widget in it is the status label -- which collapsed to one word per line
        # while the combo itself was clipped mid-word (so the assumption it exists to state was the
        # first thing lost). cell_field_map.SPARSE_INTERPOLATORS still names it in full under the plots.
        from raman.analysis.cell_field_map import SPARSE_INTERPOLATOR_SHORT as _SPI_SHORT
        for _ik, _il in _SPI_SHORT.items():
            interp_combo.addItem(_il, _ik)
        interp_combo.setToolTip(
            "How the colour BETWEEN two measured points is decided. Kriging is a Gaussian-process "
            "posterior mean with the length scale fixed to this cell's own point spacing and the "
            "nugget pinned, so it is deterministic and assumes no structure finer than the sampling. "
            "Nearest Measured Point shows only values that were actually measured, which is the "
            "honest lower bound on how much a map of seven points can claim.")
        for _w in (lbl_interp, interp_combo):
            _w.setVisible(False)
            _w.setEnabled(False)

        btn_heatmap.toggled.connect(self._on_heatmap_toggle)
        cmap_combo.currentTextChanged.connect(self._on_cmap_changed)
        heat_mode_combo.currentIndexChanged.connect(self._on_heat_mode_changed)
        interp_combo.currentIndexChanged.connect(self._on_interp_changed)

        _hdr_row = QWidget()
        _hdr_row_l = QHBoxLayout(_hdr_row)
        _hdr_row_l.setContentsMargins(0, 0, 0, 0)
        _hdr_row_l.addWidget(lbl_status, 1)
        _hdr_row_l.addWidget(btn_heatmap)
        _hdr_row_l.addWidget(heat_mode_combo)
        _hdr_row_l.addWidget(cmap_combo)
        right_l.addWidget(_hdr_row)
        # The interpolation chooser gets its OWN row, under the cell counts and beside the standing note
        # that names the interpolator in prose -- NOT the header row. On the header row it pushed the
        # row's minimum width from 442 to 867 px in the real window, and the only elastic widget there is
        # the status label: it collapsed to one word per line while the chooser itself was clipped
        # mid-word, so the control that exists to put the assumption in front of the operator was the
        # first thing the layout threw away.
        _interp_row = QWidget()
        self._interp_row = _interp_row
        _interp_row_l = QHBoxLayout(_interp_row)
        _interp_row_l.setContentsMargins(0, 0, 0, 0)
        _interp_row_l.addWidget(lbl_interp)
        _interp_row_l.addWidget(interp_combo)
        _interp_row_l.addStretch(1)
        _interp_row.setVisible(False)

        # Toggle for the spectral viewer. Default ON — it auto-opens whenever there
        # is Raman data (see _set_mode_raman); unticking collapses just the spectrum
        # plot without leaving Raman mode. Defaults open each session (state not
        # persisted).
        chk_show_spec = QCheckBox("Show spectral viewer")
        self._chk_show_spec = chk_show_spec   # Phase-B wave promotion
        chk_show_spec.setChecked(True)
        chk_show_spec.setToolTip("Show the selected-cell Raman spectrum plot. "
                                 "Auto-opens whenever Raman data is loaded.")
        # "Include Blanks" — a DISPLAY-only toggle (replaces the old "Subtract background (blanks)"
        # checkbox), on the same row, to the right of "Show spectral viewer". It VISUALISES the collected
        # background spectra (a Background Spectra plot below the cell plot, orange squares on the two-band
        # scatter + the BF) and NEVER subtracts — the co-primary RAW subtraction is a separate build input
        # (subtract_background) this control does not touch. Gating is locked out while blanks are shown.
        chk_include_blanks = QCheckBox("Include Blanks")
        self._chk_include_blanks = chk_include_blanks
        chk_include_blanks.setToolTip(
            "Show the collected blank/background spectra: a Background Spectra plot below the cell "
            "spectra, and orange squares on the Two-Band Scatter and the Overview image. This is a "
            "display aid only — it does not subtract anything. Gating is locked while blanks are shown "
            "so a background spectrum can never be grouped into a population used downstream.")
        chk_include_blanks.setChecked(False)          # display state, not persisted (defaults off each session)
        lbl_counts = QLabel(""); lbl_counts.setStyleSheet("color:#555;")
        self._lbl_counts = lbl_counts   # Phase-B batch promotion
        # The STANDING statement about a within-cell map: how many cells were mapped, from how many
        # measurements, how many fell back, and where the positions came from. Deliberately NOT
        # _lbl_status, which every gate / group / blanks action overwrites.
        lbl_field = QLabel(""); lbl_field.setWordWrap(True)
        lbl_field.setStyleSheet("color:#7a4b00;")
        lbl_field.setVisible(False)
        self._lbl_field = lbl_field

        chk_include_blanks.toggled.connect(self._on_toggle_include_blanks)

        from qtpy.QtWidgets import QHBoxLayout as _QHB_sv, QWidget as _QW_sv
        _sv_row = _QW_sv(); _sv_l = _QHB_sv(_sv_row)
        _sv_l.setContentsMargins(0, 0, 0, 0)
        _sv_l.addWidget(chk_show_spec); _sv_l.addWidget(chk_include_blanks)
        _sv_l.addStretch(1); _sv_l.addWidget(lbl_counts)
        right_l.addWidget(_sv_row)
        right_l.addWidget(_interp_row)     # the gradient's interpolator, beside the note that names it
        right_l.addWidget(lbl_field)       # directly UNDER the cell counts it qualifies
        self._update_counts()
        spec_lbl = QLabel("Selected-Cell Spectra")
        self._spec_lbl = spec_lbl   # Phase-B batch promotion
        right_l.addWidget(spec_lbl)
        spec_plot = _pg.PlotWidget()
        self._spec_plot = spec_plot   # Phase-B batch promotion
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
        self._spec_curve = _spec_curve   # Phase-B wave promotion
        _spec_curve.setZValue(10)         # per-cell mean stays on top of the overlay
        _pt_curves = []                   # per-point overlay pool (banded data only)
        self._pt_curves = _pt_curves   # Phase-B batch promotion

        _regA = _pg.LinearRegionItem(brush=(255, 165, 0, 45), movable=True)
        self._regA = _regA   # Phase-B batch promotion
        _regB = _pg.LinearRegionItem(brush=(90, 150, 255, 45), movable=True)
        self._regB = _regB   # Phase-B batch promotion
        _regA.setZValue(-5); _regB.setZValue(-5)
        spec_plot.addItem(_regA); spec_plot.addItem(_regB)
        right_l.addWidget(spec_plot, 2)        # stretch: shares height

        # ---- Background Spectra plot (the collected blanks), BELOW the cell plot ----
        # Shown only while "Include Blanks" is on. Its band windows (_bg_regA/_bg_regB) MIRROR the cell
        # plot's, non-movably, so moving a band (spin or a drag on the cell plot) shifts the SAME cm⁻¹
        # window on both spectral plots (requirement 3).
        bg_spec_lbl = QLabel("Background Spectra")
        self._bg_spec_lbl = bg_spec_lbl
        bg_spec_lbl.setVisible(False)
        right_l.addWidget(bg_spec_lbl)
        bg_spec_plot = _pg.PlotWidget()
        self._bg_spec_plot = bg_spec_plot
        bg_spec_plot.setBackground('w')
        bg_spec_plot.showGrid(x=True, y=True, alpha=0.3)
        bg_spec_plot.setLabel('bottom', "Raman Shift (rel. cm⁻¹)")
        bg_spec_plot.setLabel('left', "Intensity (L2-Norm a.u.)")
        bg_spec_plot.setMinimumHeight(120)
        bg_spec_plot.getViewBox().setMouseEnabled(x=False, y=False)
        bg_spec_plot.getViewBox().setMenuEnabled(False)
        bg_spec_plot.setXLink(spec_plot)       # keep the two spectral plots x-aligned
        _bg_curves = []
        self._bg_curves = _bg_curves
        _bg_regA = _pg.LinearRegionItem(brush=(255, 165, 0, 45), movable=False)
        self._bg_regA = _bg_regA
        _bg_regB = _pg.LinearRegionItem(brush=(90, 150, 255, 45), movable=False)
        self._bg_regB = _bg_regB
        _bg_regA.setZValue(-5); _bg_regB.setZValue(-5)
        bg_spec_plot.addItem(_bg_regA); bg_spec_plot.addItem(_bg_regB)
        bg_spec_plot.setVisible(False)
        right_l.addWidget(bg_spec_plot, 2)     # stretch: shares height with the cell plot

        chk_show_spec.toggled.connect(self._on_toggle_spec_viewer)

        sA_c = QDoubleSpinBox(); sA_c.setRange(0, 5000); sA_c.setDecimals(0); sA_c.setValue(1440)
        self._sA_c = sA_c   # Phase-B batch promotion
        sA_w = QDoubleSpinBox(); sA_w.setRange(1, 1000); sA_w.setDecimals(0); sA_w.setValue(50)
        self._sA_w = sA_w   # Phase-B batch promotion
        sB_c = QDoubleSpinBox(); sB_c.setRange(0, 5000); sB_c.setDecimals(0); sB_c.setValue(2900)
        self._sB_c = sB_c   # Phase-B batch promotion
        sB_w = QDoubleSpinBox(); sB_w.setRange(1, 1000); sB_w.setDecimals(0); sB_w.setValue(50)
        self._sB_w = sB_w   # Phase-B batch promotion
        bands_box = QGroupBox("Bands (cm⁻¹)")
        self._bands_box = bands_box   # Phase-B wave promotion
        bands_l = QVBoxLayout(bands_box)
        bands_l.addWidget(self._row(QLabel("Band A:  center"), sA_c, QLabel("±"), sA_w))
        bands_l.addWidget(self._row(QLabel("Band B:  center"), sB_c, QLabel("±"), sB_w))
        right_l.addWidget(bands_box)

        scat_lbl = QLabel("Two-Band Scatter")
        self._scat_lbl = scat_lbl   # Phase-B wave promotion
        right_l.addWidget(scat_lbl)
        # One well at a time: the chooser sits directly above the dot plot it filters. Hidden until an image
        # with named wells is built (_sync_well_chooser); "All wells" is the whole slide.
        well_combo = QComboBox()
        self._well_combo = well_combo
        well_combo.addItem("All wells", None)
        well_combo.setToolTip(
            "Show one well of the slide: the dot plot keeps only that well's cells and the image shows the "
            "well at full resolution. The threshold line stays one line for the whole slide. All wells "
            "shows the whole slide.")
        well_count_lbl = QLabel("")
        self._well_count_lbl = well_count_lbl
        well_count_lbl.setStyleSheet("color:#555;")
        well_row = self._row(QLabel("Well:"), well_combo, well_count_lbl)
        well_row.layout().addStretch(1)
        self._well_row = well_row
        well_row.setVisible(False)
        right_l.addWidget(well_row)
        well_combo.currentIndexChanged.connect(self._on_well_changed)
        scat_plot = _pg.PlotWidget()
        self._scat_plot = scat_plot   # Phase-B batch promotion
        scat_plot.setBackground('w')
        # Breathing room so the rotated y-axis title and the x-axis title don't sit flush against the
        # widget edge. The whole widget is white (setBackground above), so this margin reads as extra
        # white space around the plot rather than a grey border.
        scat_plot.setContentsMargins(10, 6, 10, 10)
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
        self._scat = _scat   # Phase-B batch promotion
        # antialias=False on the ~2000-point cloud: the small dots look the same but
        # the per-frame paint is cheaper, so pan/zoom stays smooth at 2k cells (line
        # plots keep the global antialias=True). See _point_brushes for the bigger win.
        scat_plot.addItem(_scat)
        _hist = _pg.BarGraphItem(x=[], height=[], width=0)   # vertical: count on Y
        self._hist = _hist   # Phase-B batch promotion
        scat_plot.addItem(_hist)
        # Horizontal bars for x = Cell Count (count on X, metric kept on Y). A
        # SEPARATE item because BarGraphItem is finicky switching orientation via
        # setOpts; we just toggle which one is visible (mirrors the napari-canvas
        # scatter's bars_v / bars_h pair).
        _hist_h = _pg.BarGraphItem(x0=[], x1=[], y=[], height=0)
        self._hist_h = _hist_h   # Phase-B batch promotion
        scat_plot.addItem(_hist_h)
        _hist.setVisible(False); _hist_h.setVisible(False)
        # Remembers how to fit the view for the current plot: which axis holds the
        # cell count and how tall the tallest bar is, so a Cell Count histogram
        # scales the count axis to the data instead of over-scaling (2.4k cells
        # shouldn't sit at the bottom of a 20k-tall axis). count_axis None → normal
        # scatter (generic autoRange). Populated by _recompute_scatter.
        _hist_fit = {"count_axis": None, "count_hi": 1.0, "m_lo": 0.0, "m_hi": 1.0}
        self._hist_fit = _hist_fit   # Phase-B batch promotion
        # Top layer: the selected / gated point(s), drawn above all others so a
        # selected cell's dot is never hidden behind the cloud.
        _scat_top = _pg.ScatterPlotItem(
            size=11, pxMode=True, pen=_pg.mkPen('black', width=0.5),
            brush=_pg.mkBrush(255, 0, 0, 255))
        self._scat_top = _scat_top   # Phase-B batch promotion
        _scat_top.setZValue(20)
        scat_plot.addItem(_scat_top)
        # Orange SQUARES: the collected background/blank spectra, in the SAME band-mean coordinates as the
        # cell dots (a shape channel, not colour alone, so it reads for colour-blind users). Shown only
        # while Include Blanks is on and both axes are band metrics — see _recompute_scatter.
        _scat_blanks = _pg.ScatterPlotItem(
            size=12, pxMode=True, symbol='s', pen=_pg.mkPen('black', width=1),
            brush=_pg.mkBrush(255, 140, 0))
        self._scat_blanks = _scat_blanks
        _scat_blanks.setZValue(25)
        scat_plot.addItem(_scat_blanks)
        # Sliding FL threshold gate (cell mode): a draggable horizontal line that
        # splits cells into negative (≤ line) / positive (> line) by the Y value.
        _thr_line = _pg.InfiniteLine(
            angle=0, movable=True, pen=_pg.mkPen('orange', width=2),
            hoverPen=_pg.mkPen('red', width=3))
        self._thr_line = _thr_line   # Phase-B wave promotion
        _thr_line.setZValue(30)
        _thr_line.setVisible(False)
        scat_plot.addItem(_thr_line)
        right_l.addWidget(scat_plot, 3)        # stretch: scatter gets more height
        # A visible note only (it changes no number, gate or export): cells with readout pixels at the
        # camera's ceiling. See _saturated_shares.
        sat_lbl = QLabel("")
        self._sat_lbl = sat_lbl
        sat_lbl.setToolTip(
            "A cell's fluorescence readout averages the pixels inside its outline. A pixel at the camera's "
            "saturation limit (98 % of the top of its range or more — 64,225 and up on a 16-bit capture) "
            "recorded less light than reached it, so a cell with any such pixel reads low: its value is a "
            "lower bound, and the more of the cell is saturated, the further below the truth it is. This "
            "note changes no number, gate or export.")
        sat_lbl.setWordWrap(True)
        sat_lbl.setStyleSheet("color:#aa4400;")
        sat_lbl.setVisible(False)
        right_l.addWidget(sat_lbl)

        # Gating + grouping (NovoCyte-style polygon gate on the scatter). btn_gate / btn_name_group /
        # btn_reset_grp / grp_name_edit are promoted so the Include-Blanks lockout can disable them (with
        # an explaining tooltip) and re-enable them; their normal tooltips are remembered in _gate_tooltips.
        btn_gate = QPushButton("Polygon Gate")
        self._btn_gate = btn_gate
        btn_clear_gate = QPushButton("Clear Gate")
        from qtpy.QtWidgets import QLineEdit as _QLineEdit_g
        grp_name_edit = _QLineEdit_g(); grp_name_edit.setPlaceholderText("group name e.g. live")
        self._grp_name_edit = grp_name_edit
        btn_name_group = QPushButton("Name This Group")
        self._btn_name_group = btn_name_group
        btn_reset_grp = QPushButton("Reset Groups")
        self._btn_reset_grp = btn_reset_grp
        btn_clear_sel = QPushButton("Clear Selection")
        self._gate_tooltips = {btn_gate: btn_gate.toolTip(), btn_name_group: btn_name_group.toolTip(),
                               btn_reset_grp: btn_reset_grp.toolTip(),
                               grp_name_edit: grp_name_edit.toolTip()}
        row_gate = self._row(btn_gate, btn_clear_gate)
        self._row_gate = row_gate   # Phase-B wave promotion
        row_grp = self._row(grp_name_edit, btn_name_group)
        self._row_grp = row_grp   # Phase-B wave promotion
        row_grp2 = self._row(btn_reset_grp, btn_clear_sel)
        self._row_grp2 = row_grp2   # Phase-B wave promotion
        right_l.addWidget(row_gate)
        right_l.addWidget(row_grp)
        right_l.addWidget(row_grp2)

        # ---- FL gate (cell mode): slide the threshold to split neg / pos -----
        fl_box = QGroupBox("Fluorescence Gate")
        self._fl_box = fl_box   # Phase-B wave promotion
        fl_box_l = QVBoxLayout(fl_box)
        fl_combo = QComboBox()
        self._fl_combo = fl_combo        # Phase-B: FL channel picker; read by _current_fl_channel/_cid
        fl_box_l.addWidget(self._row(QLabel("Channel:"), fl_combo))
        from qtpy.QtGui import QIntValidator as _QIntVal

        neg_name_w = QLineEdit("negative"); neg_name_w.setMaximumWidth(84)
        self._neg_name_w = neg_name_w   # Phase-B wave promotion
        neg_excl_w = QCheckBox("exclude"); neg_tgt_w = QCheckBox("target")
        self._neg_tgt_w = neg_tgt_w   # Phase-B wave promotion
        self._neg_excl_w = neg_excl_w   # Phase-B wave promotion
        neg_limit_w = self._mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "LOWEST-FL cells (the most confident negatives).")
        self._neg_limit_w = neg_limit_w   # Phase-B wave promotion
        pos_name_w = QLineEdit("positive"); pos_name_w.setMaximumWidth(84)
        self._pos_name_w = pos_name_w   # Phase-B wave promotion
        pos_excl_w = QCheckBox("exclude"); pos_tgt_w = QCheckBox("target")
        self._pos_tgt_w = pos_tgt_w   # Phase-B wave promotion
        self._pos_excl_w = pos_excl_w   # Phase-B wave promotion
        pos_tgt_w.setChecked(True)
        pos_limit_w = self._mk_limit("Max cells to export from this gate (blank = all). "
                                "Ranked by fluorescence — this gate keeps its "
                                "HIGHEST-FL cells (the strongest positives).")
        self._pos_limit_w = pos_limit_w   # Phase-B wave promotion
        fl_box_l.addWidget(self._gate_row("≤ line:", neg_name_w, neg_excl_w,
                                     neg_tgt_w, neg_limit_w))
        fl_box_l.addWidget(self._gate_row("> line:", pos_name_w, pos_excl_w,
                                     pos_tgt_w, pos_limit_w))
        chk_combine = QCheckBox("Combine gates into one file (labeled)")
        self._chk_combine = chk_combine   # Phase-B batch promotion
        chk_combine.setToolTip(
            "Write BOTH targeted gates into a SINGLE WITec point list — each point "
            "name-prefixed by its group (e.g. LaminB1_positive_cell42) so you can "
            "capture and label both populations in one run. Off = one file per "
            "group.")
        chk_combine.setChecked(True)   # default: one combined, labeled file
        fl_box_l.addWidget(chk_combine)
        fl_count_lbl = QLabel("—")
        self._fl_count_lbl = fl_count_lbl   # Phase-B wave promotion
        fl_count_lbl.setWordWrap(True)
        fl_count_lbl.setToolTip(
            "The threshold is one line for the whole slide: every well has the same stain and the same "
            "exposure, so a separate line per well would make the wells incomparable. With a well chosen, "
            "that well's own split under the same line is shown after the slide-wide split.")
        fl_box_l.addWidget(fl_count_lbl)
        lbl_export = QLabel("")
        self._lbl_export = lbl_export   # Phase-B batch promotion
        lbl_export.setWordWrap(True)
        lbl_export.setStyleSheet("color: #555;")
        fl_box_l.addWidget(lbl_export)
        btn_export = QPushButton("Export WITec Targets")
        btn_export.setToolTip(
            "Write a WITec point list for the group(s) marked 'target', using the "
            "corner + stage calibration from Targeting Setup. Set a per-gate 'max' "
            "to export only the top-N by fluorescence; tick 'Combine' to put both "
            "gates in one labeled file.")
        fl_box_l.addWidget(btn_export)
        fl_box.setVisible(False)
        right_l.addWidget(fl_box)

        # The whole right column scrolls vertically once the extra Background Spectra plot crowds it.
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setWidget(right)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setMinimumWidth(480); right_scroll.setMaximumWidth(900)

        splitter.addWidget(bf_plot)
        splitter.addWidget(cbar_container)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([1300, 120, 820])

        # Click a filled cell on the BF to select it — hit-test the label mask
        # under the cursor (there are no dots to click anymore).
        bf_plot.scene().sigMouseClicked.connect(self._on_bf_click)

        # ---- data + interactions -------------------------------------------
        # The live analysis state (roadmap E17 Phase 4): a RamanDataset that behaves like the legacy
        # `art` dict for every art[...] / .get / truthiness access, but routes the 13 keys onto typed
        # fields. Created ONCE and published by identity (get_art + the Results ctx capture this same
        # object), so it is never reassigned. Its fresh state reads exactly like the old 9-key
        # skeleton for consumers (skeleton keys None; area_label/fl/fl_cid default via .get).
        from raman.session import raman_dataset as _rds
        art = _rds.RamanDataset()
        self._art = art   # Phase-B batch promotion

        # Two-way sync between the spin boxes and the DRAGGABLE spectral band
        # windows; the re-entrancy guard prevents feedback loops.
        _sync = {"on": False}
        self._sync = _sync   # Phase-B batch promotion
        _sel = {"cid": None}
        self._sel = _sel   # Phase-B batch promotion
        _groups = {}                 # cid -> user-typed group name (e.g. "live")
        self._groups = _groups   # Phase-B batch promotion
        _gated = set()               # cids currently inside the polygon gate
        self._gated = _gated   # Phase-B batch promotion
        _gate = {"mode": "idle", "roi": None, "verts": [], "line": None, "dots": None}
        self._gate = _gate   # Phase-B batch promotion

        # DISPLAY-only "Include Blanks" state. `_include_blanks` mirrors the checkbox (off each session,
        # not persisted); `_blank_spectra` holds the preprocessed blank matrix the band-build computes,
        # or None. Neither is ever fed to analysis.
        self._include_blanks = False
        self._blank_spectra = None
        self._blank_ids_collected = set()   # ids of blanks with measured spectra (BF overlay filter)

        _axis_state = {"x": "band_a", "y": "band_b"}
        self._axis_state = _axis_state   # Phase-B batch promotion
        # Which Explore view we're in ("raman" / "cells" / None). A Raman *refresh*
        # (more spectra loaded) must keep the user's chosen scatter axis instead of
        # snapping back to the two-band default — only a fresh entry INTO Raman mode
        # (from cells / first load) applies that default. See _set_mode_raman.
        _view_mode = {"mode": None}
        self._view_mode = _view_mode   # Phase-B wave promotion
        # "mode" is one of HEAT_MODES; it round-trips through capture/restore_transient_state with the
        # rest of _heat, and is always READ via _heat_mode() because an OLD snapshot has no such key.
        _heat = {"on": False, "name": "magma", "vmin": 0.0, "vmax": 1.0,
                 "mode": "cell", "interp": "krige"}
        self._heat = _heat   # Phase-B batch promotion

        # Reuse ONE QBrush object per distinct color across refreshes. Building a fresh
        # mkBrush for each of ~2000 cells cost ~6.7 ms of pure Python PER refresh (measured)
        # — dwarfing the ~3.5 ms repaint — so every threshold-line drag / gate / selection
        # rebuilt 2000 brushes each pixel and felt laggy. Cached lookup is ~0.08 ms, and
        # pyqtgraph's symbol atlas dedupes on the few shared brushes. Colors are stable
        # (base grey/green, per-group colors, red = selected), so the cache stays tiny.
        _brush_cache = {}
        self._brush_cache = _brush_cache   # Phase-B batch promotion
        # ---- selectable scatter axes ---------------------------------------
        _AXIS_MENU = [
            ("band_a", "Raman Band A"),
            ("band_b", "Raman Band B"),
            ("cell_area", "Cell Area"),
            ("cell_count", "Cell Count"),
            ("fluor", "Fluorescence Intensity"),
        ]
        self._AXIS_MENU = _AXIS_MENU   # Phase-B wave promotion

        # Coalesce band-region drags. A scatter setData on EVERY drag pixel — plus the
        # gigapixel BF-fill redraw when the heatmap is on — combined with a GC pass
        # segfaulted pyqtgraph's ScatterPlotItem (access violation → app abort; see
        # logs/crash.log 2026-07-05). So the drag only updates the spins live +
        # debounces a light scatter recompute; the heavy recompute + BF fills run once
        # on release (sigRegionChangeFinished). Mirrors the scatter-gate throttle.
        from qtpy.QtCore import QTimer as _QT_band
        _band_timer = _QT_band(); _band_timer.setSingleShot(True)
        self._band_timer = _band_timer   # Phase-B batch promotion
        _band_timer.setInterval(40)
        _band_timer.timeout.connect(self._recompute_scatter)

        _regA.sigRegionChanged.connect(lambda: self._region_to_spins(_regA, sA_c, sA_w))
        _regB.sigRegionChanged.connect(lambda: self._region_to_spins(_regB, sB_c, sB_w))
        _regA.sigRegionChangeFinished.connect(self._region_finished)
        _regB.sigRegionChangeFinished.connect(self._region_finished)

        _scat.sigClicked.connect(self._on_pt_clicked)   # BF clicks handled by _on_bf_click

        # ---- Polygon gating + groups ---------------------------------------
        scat_plot.scene().sigMouseClicked.connect(self._on_scene_click)

        # ---- FL threshold gating (cell mode: BF + FL, no Raman) ------------
        btn_gate.clicked.connect(self._start_gate)
        btn_clear_gate.clicked.connect(lambda: (self._clear_gate(), self._clear_selection()))
        btn_name_group.clicked.connect(lambda: self._set_group(grp_name_edit.text()))
        btn_reset_grp.clicked.connect(self._reset_groups)
        btn_clear_sel.clicked.connect(self._clear_selection)

        # FL threshold gate wiring (cell mode). Live recolor on drag; the heavy
        # BF outline + a final config write happen when the drag finishes.
        # Throttle the live recolor to ~60 fps while dragging the threshold line: coalesce
        # the rapid sigPositionChanged bursts so the scatter recolor can't pile up behind
        # the cursor on a big cell set (the line itself follows the cursor natively). The
        # full split (BF recolor, gate config, groups) is applied once on release.
        from qtpy.QtCore import QTimer as _QT_thr
        _thr_throttle = _QT_thr(); _thr_throttle.setSingleShot(True)
        _thr_throttle.setInterval(16)
        _thr_throttle.timeout.connect(lambda: self._apply_threshold(False))
        _thr_line.sigPositionChanged.connect(
            lambda: None if _thr_throttle.isActive() else _thr_throttle.start())
        # pyqtgraph emits sigPositionChangeFinished for a RIGHT-CLICK that cancels a drag as well as for a
        # release; sigClicked runs first, while the line is still moving, so a cancel is noted there.
        self._thr_drag_cancelled = False
        self._thr_preview = None
        _thr_line.sigClicked.connect(self._on_threshold_line_clicked)
        _thr_line.sigDragged.connect(self._on_threshold_line_dragged)
        _thr_line.sigPositionChangeFinished.connect(      # released (may set gate_channel) or cancelled
            lambda: (_thr_throttle.stop(), self._on_threshold_line_finished()))
        fl_combo.currentTextChanged.connect(
            lambda _=None: (self._recompute_scatter(), self._position_threshold()))

        for _w in (neg_excl_w, neg_tgt_w, pos_excl_w, pos_tgt_w):
            _w.toggled.connect(
                lambda _=None: (self._write_fl_gate_config(), self._refresh_export_summary()))
        for _w in (neg_limit_w, pos_limit_w):
            _w.editingFinished.connect(
                lambda: (self._write_fl_gate_config(), self._refresh_export_summary()))

        chk_combine.toggled.connect(self._on_combine_toggled)
        for _w in (neg_name_w, pos_name_w):
            # textEdited (user keystrokes only) flushes the typed group name into fl['gates'] AND marks
            # the session dirty immediately (via _write_fl_gate_config), so the title flips to "Unsaved
            # changes" as you type rather than only on focus-out. editingFinished keeps the expensive
            # BF recolor on commit. _write_fl_gate_config with no threshold reads the current one.
            _w.textEdited.connect(lambda *_a: self._write_fl_gate_config())
            _w.editingFinished.connect(lambda: self._apply_threshold(True))
        btn_export.clicked.connect(self._on_export_targets)

        # --- Async band-results build -----------------------------------------
        # The per-cell preprocessing (analysis_ingest.build_art_from_merged) is the
        # heavy part and runs on EVERY band load (_set_band_results -> autobuild) as
        # well as on Explore entry — it froze the window for seconds. Run it on a
        # worker thread behind a small busy dialog so the window stays responsive;
        # ALL Qt work happens back on the main thread in _apply. Self-contained
        # because the Explore scope has no access to the Targeting _show_loading.
        # The band-build now runs on a worker via qt_worker.run_task (the old _ExBuildSignals QObject was
        # retired in the threading-standardization migration); _build_from_band_results is a method
        # (imports Qt/QRectF locally).

        # "gen" is a monotonic build generation (roadmap E18): each build claims the next
        # generation; only the newest is current. A build whose _apply fires after a newer
        # build claimed the generation is superseded and applies nothing (see _apply's guard).
        # This lets a sync caller supersede an in-flight async build and rebuild inline instead
        # of pumping a nested event loop until it delivers.
        _build_busy = {"on": False, "pending": False, "gen": 0}   # async-rebuild debounce state
        self._build_busy = _build_busy   # Phase-B: busy-debounce state (mutate-in-place). The busy
        self._ex_busy = None             # DIALOG is a shared dialogs.Busy, set lazily by _ex_show_busy

        _explore_ops["autobuild"] = self._maybe_autobuild
        # Expose the live `art` dict (ids / preprocessed spectra / wn / area …)
        # so the Results tab can run the shared clustering/heatmap builders on
        # the SAME targeted-scan data the Explore tab is showing.
        _explore_ops["get_art"] = lambda: art
        _explore_ops["art_is_current"] = self.art_is_current
        # The UNFILTERED art (every acquisition round present), for the rounds table + round banners
        # that must reflect the whole dataset, not the round-view-filtered subset. Falls back to the
        # filtered art until the first build stashes _art_raw (they are the SAME object unless a strict
        # round-subset is being viewed).
        _explore_ops["get_raw_art"] = lambda: getattr(self, "_art_raw", None) or art
        # Expose the current Group A/B assignments (cid -> "A"/"B") so Results
        # can color its embedding dots + BF fills by group, mirroring how the
        # Analysis tab reflects the global group sets.
        _explore_ops["get_groups"] = lambda: dict(_groups)
        # Expose the per-cell Band A/B means (current band windows) so a saved
        # session can record them in the Results snapshot.
        _explore_ops["band_means"] = self._band_means
        # Per-point (banded multi-point) spectra {cell_id: {sub_idx: spectrum}} or
        # None — for the future Cell-Map / Group-Stats / ML consumers.
        _explore_ops["get_point_spectra"] = lambda: art.get("point_spectra")
        # Acquisition FL-gate label per cell {cell_id: label} (or None) — the group
        # variable for the Group Stats tab (live/dead).
        _explore_ops["get_gate_group"] = lambda: art.get("gate_group")
        # The loaded per-round AcquisitionSession list (jsonable dicts), so the Ask / storage-QC
        # analysis (Task 4.1) can reach each round's acq_date for storage_days. Reads live state;
        # absent → [] (never None).
        _explore_ops["get_acquisition_sessions"] = lambda: (
            (self._targeting_bridge.state or {}).get("acquisition_sessions") or [])

        _explore_ops["set_selection"] = self._set_external_selection

        btn_build.clicked.connect(self._build)
        for _s in (sA_c, sA_w, sB_c, sB_w):
            _s.valueChanged.connect(self._on_spin_changed)

        # Seed the gate controls' tooltips + enabled state for the current (off) Include-Blanks state.
        self._apply_blank_lockout()

        _explore_windows.append(central)
        return central
