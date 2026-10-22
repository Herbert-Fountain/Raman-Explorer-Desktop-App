"""targeting_window.py — the TargetingWindow controller (Targeting Setup mode).

The subsystem methods live in mixins (targeting_{segmentation,acquisition,registration,gating,
display,session}.py); this module keeps the window/UI-build core (__init__, open) and composes
the mixins. See targeting_common.py for the shared preamble."""
from __future__ import annotations

from raman.targeting.targeting_common import (  # noqa: F401 — re-exported for backward-compat targeting_window.<name> access
    _tgeo,
    _get_logger,
    _logger,
    _DOT_TARGET_SCREEN_PX,
    _DOT_CELL_FRACTION_CAP,
    _EXCL_PURPLE,
    _MEASURED_ROUND_STEEL,
    _REGION_GREY,
    _FL_COLORS,
    _SESSION_SCHEMA_VERSION,
    _acq_fit_table,
    _LM_DASHES,
    _lm_num,
    _band_of_index,
    _reveal_folder,
    _exclusions_log_path,
    _exclusion_log_user,
    _exclusion_log_now,
    _sample_points_for_cell,
    default_opacity,
    POINTS_PER_CELL_TOOLTIP_SPREAD,
)
from raman.targeting.targeting_segmentation import SegmentationMixin
from raman.targeting.targeting_acquisition import AcquisitionMixin
from raman.targeting.targeting_registration import RegistrationMixin
from raman.targeting.targeting_gating import GatingMixin
from raman.targeting.targeting_display import DisplayMixin
from raman.targeting.targeting_session import SessionMixin
from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
from raman.targeting.targeting_slide_regions import SlideRegionsMixin

#: The accuracy-limit outline (dashed) and the error circle (2026-10-21): neither red, so neither is taken for the
#: other or for the red well circle, landmark dots and untargeted-cell fill.
ACCURACY_LIMIT_COLOUR = (255, 176, 0)
ERROR_CIRCLE_COLOUR = (0, 190, 255)


class TargetingWindow(SegmentationMixin, AcquisitionMixin, RegistrationMixin, GatingMixin, DisplayMixin, SessionMixin, SensorPlacementMixin, SlideRegionsMixin):
    """Builds the Targeting Setup central widget. Singleton via the injected ``targeting_setup_windows``
    registry: the first ``open()`` builds + registers ``(central, plot)``; later calls return the same
    ``central`` (matching the original closure's guard)."""

    def __init__(self, *, cfg, root, viewer, qtimer, drop_widget, explore_source,
                 targeting_session_ops, targeting_setup_windows, targeting_shared,
                 compute_results_snapshot, results_embcache_path, results_snapshot_csv):
        self._cfg = cfg
        self._root = root
        self._viewer = viewer
        self._qtimer = qtimer
        self._drop_widget = drop_widget
        self._explore_source = explore_source
        # Refresh the rounds table whenever the Explore art (re)builds. The table reads get_raw_art(),
        # which an async build populates AFTER the load already refreshed the table once — without this
        # the rounds would not appear until the operator triggered another refresh. Guarded so a test
        # double / older bridge without the hook is a no-op.
        _add_listener = getattr(explore_source, "add_art_rebuilt_listener", None)
        if _add_listener is not None:
            _add_listener(self._refresh_rounds_table)
        self._targeting_session_ops = targeting_session_ops
        self._targeting_setup_windows = targeting_setup_windows
        self._targeting_shared = targeting_shared
        self._compute_results_snapshot = compute_results_snapshot
        self._results_embcache_path = results_embcache_path
        self._results_snapshot_csv = results_snapshot_csv

    def _hide_loading(self):
        # Fully DISMISS and DESTROY the dialog (reset+close+deleteLater), never a bare hide():
        # a merely-hidden reused QProgressDialog keeps its force-show timer alive and can flash
        # back when the window is re-activated (the _RepaintOnWake filter's activate/show repaint).
        # dialogs.Busy.close preserves exactly that teardown.
        _b = getattr(self, "_busy", None)
        if _b is not None:
            _b.close()

    def _log(self, msg, color=None):
        """Append a message to the Targeting Setup status box (optionally in color
        via HTML). The GUI *status-line* writer — distinct from the module `_logger`
        (raman.targeting), which is the Qt-free developer-diagnostics sink."""
        if color:
            self._status_box.appendHtml(f'<span style="color:{color};">{msg}</span>')
        else:
            self._status_box.appendPlainText(msg)
        # Scroll to bottom
        sb = self._status_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _show_loading(self, msg):
        """Show a small modal busy dialog so a long load reads as 'working', not 'frozen'.
        Best-effort: if the indicator can't be created, the load still proceeds.

        Routed through the shared ``dialogs.Busy`` — the one busy indicator for the app. Busy
        parents to the MAIN window (not this tab's ``central``, which is swapped in/out and can be a
        detached hidden top-level with stale geometry), applies the app theme, hides under the
        capture harness, and tears down with reset()+close()+deleteLater()."""
        try:
            from raman.app import dialogs
            if getattr(self, "_busy", None) is None:
                self._busy = dialogs.Busy(self, title="Loading")
            self._busy.show(msg)
        except Exception as _e:
            _logger.debug(f"[loading] indicator skipped: {_e}")

    def _on_plot_mouse_clicked(self, event):
        """Left-click on the BF: routed by CanvasClickDispatcher to the active click mode's handler
        (edit modes > polygons > exclude/blank/band > landmark placement). See canvas_click.py."""
        from qtpy.QtCore import Qt
        try:
            if event.button() != Qt.LeftButton:
                return
            if self._state["bf_img"] is None:
                self._log("Load a BF image first.")
                return
            self._click_dispatcher.dispatch(event)
        except Exception as _exc:
            self._log(f"ERROR in click handler: {_exc}", color="red")

    def _hrow(self, *ws):
        from qtpy.QtWidgets import QWidget, QHBoxLayout
        _w = QWidget(); _h = QHBoxLayout(_w)
        _h.setContentsMargins(0, 0, 0, 0)
        for _x in ws:
            _h.addWidget(_x)
        return _w

    def _ctl_lbl(self, text):
        """Fixed-width control label so the slider columns line up across rows."""
        from qtpy.QtWidgets import QLabel
        _l = QLabel(text); _l.setFixedWidth(42)
        return _l

    def open(self):
        # --- capture-binding preamble: rebind the 12 symtable-verified main()-captures as locals so the
        # UI-build body below resolves them exactly as the original _open_targeting_setup_window did. All
        # 12 are read-only here, never shadowed. The Phase-B/E14 decomposition is complete: the former
        # ~200 nested closures are now methods spread across the six subsystem mixins (this class inherits
        # them) and open() is the ~1.6k-line UI builder that wires the widgets and calls self.<method>(). ---
        cfg = self._cfg
        root = self._root
        viewer = self._viewer
        QTimer = self._qtimer
        _DropWidget = self._drop_widget
        _explore_source = self._explore_source
        _targeting_session_ops = self._targeting_session_ops
        _targeting_setup_windows = self._targeting_setup_windows
        _targeting_shared = self._targeting_shared
        _compute_results_snapshot = self._compute_results_snapshot
        _results_embcache_path = self._results_embcache_path
        _results_snapshot_csv = self._results_snapshot_csv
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

        from raman.core import landmarks as _lmk
        from raman.core import app_state as _app_state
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
        # Phase-B decomposition seam: expose the SAME AppState object (by identity, not a
        # copy) on the instance so closures being converted to TargetingWindow methods can
        # read/write it via self._state and stay consistent with the remaining `_state`
        # closures. Set once on the first open(); the singleton guard early-returns on later
        # calls but this instance is reused, so self._state persists.
        self._state = _state
        # Unsaved-changes wiring. A WHOLE-VALUE write of any savable key (from ANY window sharing this
        # AppState) fires AppState's dirty hook -> _mark_dirty. Explore-side edits that never touch state
        # (naming a group, saving a t-SNE animation) call the SAME mark via the shared "mark_dirty"
        # channel. Nested in-place mutations + widget-backed fields are marked explicitly at their
        # handlers. Guarded so a plain-dict _state (tests) is a no-op.
        if hasattr(_state, "_dirty_cb"):
            _state._dirty_cb = lambda *_a: self._mark_dirty()
        _targeting_shared["mark_dirty"] = self._mark_dirty
        _CORNER_LABELS = _lmk.CORNER_LABELS   # legacy alias (a few log lines)
        self._CORNER_LABELS = _CORNER_LABELS   # Phase-B: read by _apply_bf_loaded method

        # ---- Helper: run cellpose -------------------------------------------
        # ---- Panel skeleton -------------------------------------------------
        # `central` is the docked content. It accepts BF image drops directly
        # (drop handler patched below once _load_bf_async is defined).
        central = _DropWidget(on_drop=None)
        self._central = central   # Phase-B: read by _on_segment_mosaic method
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
        self._plot = plot   # Phase-B: read by _update_dot_sizes
        plot.setBackground('w')
        plot.setAspectLocked(True)
        plot.invertY(True)            # image origin at top-left (standard)
        plot.hideAxis('left')
        plot.hideAxis('bottom')
        plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # The image, the corner-click scatter, and the result scatters
        # all live in this single plot.
        self._build_bf_display_items(_pg_setup, plot)
        # Fluorescence overlays: one overview + zoom-detail ImageItem pair per color (Blue, Green, Red),
        # above the BF and below the coverage / cell-marker overlays.
        self._build_fl_image_items(_pg_setup, plot)
        self._build_coverage_and_status_fill_items(_pg_setup, plot)
        self._build_plot_overlay_items(_pg_setup, plot)
        self._build_scalebar_and_laser_overlays(_pg_setup, plot)
        viewer_widget = plot

        # ---- RIGHT PANEL: collection coverage ------------------------------
        # Shows which targeted cells already have a spectrum vs which remain. It is
        # filled by the ONE import entry point — "Load Band Result", one file per
        # focal band, down in "4. Focal Z-banding" — and, on session reopen, by the
        # stored scan path. There is deliberately NO general "load a scan" button
        # here: acquisition is sequential, one band out and one band back, and a
        # second, more general-sounding import is how a whole run's background
        # points get silently dropped — which is exactly what happened to the June
        # 2026 acquisition (see `_apply_scan_from_path`, which survives as the
        # session-REOPEN path for those archives and carries the full account).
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

        grp_cov = QGroupBox("Collection Coverage")
        grp_cov_layout = QVBoxLayout(grp_cov)

        lbl_cov_legend = QLabel(
            "<span style='color:#00b400'>■</span> measured&nbsp;&nbsp;"
            "<span style='color:#e02828'>■</span> remaining&nbsp;&nbsp;"
            "<span style='color:#999999'>■</span> not targeted"
        )
        lbl_cov_legend.setTextFormat(Qt.TextFormat.RichText)
        grp_cov_layout.addWidget(lbl_cov_legend)

        lbl_cov_counts = QLabel("(no scan loaded)")
        self._lbl_cov_counts = lbl_cov_counts   # Phase-B: read by the _refresh_cov_counts method
        lbl_cov_counts.setWordWrap(True)
        lbl_cov_counts.setStyleSheet("color: gray;")
        grp_cov_layout.addWidget(lbl_cov_counts)

        btn_export_remaining = QPushButton("Export Remaining Targets")
        self._btn_export_remaining = btn_export_remaining   # Phase-B: read by the _refresh_cov_counts method
        btn_export_remaining.setToolTip(
            "Write a new point_list.csv containing only the targeted cells that "
            "do NOT yet have a spectrum, so you can resume collection."
        )
        btn_export_remaining.setEnabled(False)
        grp_cov_layout.addWidget(btn_export_remaining)

        cov_layout.addWidget(grp_cov)

        self._build_focal_z_banding(_SIDE_PANEL_W, cov_layout, cov_scroll, left_scroll, splitter, viewer_widget)
        # Optimal Sensor Placement experiment — a specialized branch AFTER Focal Z-Banding
        # (it reads the selected band's Z + segmented cells). Inserts before the trailing stretch.
        self._build_sensor_placement_section(cov_layout)

        # ---- Section 1: Load BF -------------------------------------------
        grp1 = QGroupBox("Load Bright Field Image")
        grp1_layout = QVBoxLayout(grp1)

        btn_open_bf = QPushButton("Add Tiff File")
        grp1_layout.addWidget(btn_open_bf)

        from raman.targeting.file_name_label import FileNameLabel   # a long name never widens the column
        lbl_bf_filename = FileNameLabel("(no file loaded)")
        self._lbl_bf_filename = lbl_bf_filename   # Phase-B: read by _apply_bf_loaded / _restore_bf methods
        lbl_bf_filename.setWordWrap(True)
        lbl_bf_filename.setStyleSheet("color: gray;")
        _bf_name_row = QHBoxLayout()
        _bf_name_row.setContentsMargins(0, 0, 0, 0)
        _bf_name_row.addWidget(lbl_bf_filename, 1)
        btn_remove_bf = QPushButton("Remove")
        btn_remove_bf.setObjectName("btn_remove_bf")
        btn_remove_bf.setToolTip("Unload the bright field so you can load a different tiff. This clears "
                                 "everything derived from it (cells, fluorescence, landmarks) — a wrong "
                                 "bright field invalidates all of it.")
        self._btn_remove_bf = btn_remove_bf
        btn_remove_bf.clicked.connect(self._remove_bf)
        _bf_name_row.addWidget(btn_remove_bf, 0)
        self._build_bf_show_checkbox(_bf_name_row)
        grp1_layout.addLayout(_bf_name_row)

        self._build_imaging_scale_section(grp1_layout)
        self._build_image_layout_row(grp1_layout)

        left_layout.addWidget(grp1)

        self._build_display_brightness_contrast(_targeting_shared, left_layout, plot)

        # ---- Section 2: Calibration landmarks ------------------------------
        # A landmark table (pixel ↔ WITec stage µm). Every complete landmark
        # feeds the least-squares fit; their convex hull bounds the export. Rows
        # are built by _rebuild_landmark_table() (defined below with the corner
        # helpers); here we just make the container widgets + buttons.
        grp2 = QGroupBox("Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)")
        grp2_layout = QVBoxLayout(grp2)
        # The next-landmark guidance label is still created + updated by the registration/display
        # methods, but intentionally NOT added to the panel — the operator preferred it removed.
        lbl_next_corner = QLabel("Next: (load BF first)")
        self._lbl_next_corner = lbl_next_corner   # updated by the landmark-table methods; not shown
        lbl_next_corner.setStyleSheet("font-weight: bold;")
        lbl_next_corner.setWordWrap(True)
        _lm_hdr = QWidget(); _lm_hdr_l = QHBoxLayout(_lm_hdr)
        _lm_hdr_l.setContentsMargins(0, 0, 0, 0); _lm_hdr_l.setSpacing(4)
        for _lt, _lw in self._LM_COLUMNS:
            _hl = QLabel(_lt); _hl.setStyleSheet("color: gray; font-size: 11px;")
            _hl.setFixedWidth(_lw)
            _hl.setAlignment(Qt.AlignmentFlag.AlignCenter)   # centered over its column
            _lm_hdr_l.addWidget(_hl)
        _lm_hdr_l.addStretch(1)
        grp2_layout.addSpacing(10)          # breathing room below the group title
        grp2_layout.addWidget(_lm_hdr)
        _lm_table = QWidget(); _lm_table_l = QVBoxLayout(_lm_table)
        self._lm_table_l = _lm_table_l   # Phase-B: read by the landmark-table methods
        _lm_table_l.setContentsMargins(0, 0, 0, 0); _lm_table_l.setSpacing(2)
        grp2_layout.addWidget(_lm_table)
        _lm_row_widgets = []   # parallel to _state["landmarks"]; refs per row
        self._lm_row_widgets = _lm_row_widgets   # Phase-B: the SAME list the table builder mutates in place (.clear()/index writes; never rebound)
        _btn_add_lm = QPushButton("Add Landmark")
        _btn_add_lm.setToolTip("Add a landmark, then click the image at the exact "
                               "feature and type the WITec stage X/Y you read "
                               "there. More well-spread points ⇒ a better fit.")
        btn_reset_corners = QPushButton("Clear All")
        _lm_btn_row = QWidget(); _lm_btn_l = QHBoxLayout(_lm_btn_row)
        _lm_btn_l.setContentsMargins(0, 0, 0, 0)
        _lm_btn_l.addWidget(_btn_add_lm)
        _lm_btn_l.addWidget(btn_reset_corners)
        grp2_layout.addSpacing(8)   # breathing room between the last landmark row and the buttons
        grp2_layout.addWidget(_lm_btn_row)
        cov_layout.insertWidget(0, grp2)

        # Fit accuracy FIRST: the rounds group anchors its position to that group's widget, so it has
        # to exist before we can insert above it.
        self._build_fit_accuracy_section(cfg, cov_layout)
        self._build_slide_regions_section(cov_layout)   # multi-coverslip: draw+assign, coverage warning
        self._build_acquisition_rounds_section(cov_layout)

        pxsz_spin, blank_spin, pts_per_cell_spin, browse_btn = \
            self._build_pipeline_params_section(cfg, left_layout)

        grp_seg, grp_seg_layout, chk_show_outlines, chk_preview_pts, btn_segment_mosaic = \
            self._build_full_mosaic_segmentation_section(pts_per_cell_spin)

        # ---- Acquisition & time estimate (right panel, after Focal Z-banding) ---
        # Records provenance (laser power, objective) and auto-estimates Raman
        # acquisition time for the whole sample + each focal band + a points/cell
        # sensitivity table. The time model is SPECTROMETER INTEGRATION ONLY
        # (spots × integration × accumulations); it excludes stage/readout/refocus
        # overhead (labeled as such) and uses the nominal cells × points/cell spot
        # count. All arithmetic lives in the pure, unit-tested acquisition_time.py.
        from qtpy.QtWidgets import (QDoubleSpinBox as _QDSBa, QComboBox as _QCBa,
                                    QSpinBox as _QSBa, QFormLayout as _QFLa)
        grp_acq = QGroupBox("Acquisition && Time Estimate")   # "&&": Qt reads a lone "&" as a shortcut marker
        grp_acq_l = QVBoxLayout(grp_acq)
        lbl_acq_laser = QLabel("Laser: 532 nm")          # fixed excitation
        lbl_acq_laser.setStyleSheet("color: gray;")
        grp_acq_l.addWidget(lbl_acq_laser)
        _acq_form = _QFLa()
        _acq_form.setFieldGrowthPolicy(_QFLa.AllNonFixedFieldsGrow)
        laser_power_spin = _QDSBa()
        self._laser_power_spin = laser_power_spin   # Phase-B: read by the _save_session method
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
        self._acq_obj_combo = acq_obj_combo   # Phase-B: read by the _save_session method
        for _acq_on in ("20×", "50×"):
            acq_obj_combo.addItem(_acq_on)
        acq_obj_combo.setCurrentText("50×")
        acq_obj_combo.setToolTip(
            "Objective used during Raman acquisition (provenance only).")
        _acq_form.addRow("Objective:", acq_obj_combo)
        integration_spin = _QDSBa()
        self._integration_spin = integration_spin   # Phase-B: read by the _save_session method
        integration_spin.setRange(0.0, 100000.0)
        integration_spin.setDecimals(2)
        integration_spin.setValue(1.0)                  # sensible default: 1 s
        integration_spin.setSuffix(" s")
        integration_spin.setToolTip(
            "Spectrometer integration time per accumulation.")
        _acq_form.addRow("Integration:", integration_spin)
        accum_spin = _QSBa()
        self._accum_spin = accum_spin   # Phase-B: read by the _save_session method
        accum_spin.setRange(1, 100000)
        accum_spin.setValue(1)
        accum_spin.setToolTip("Accumulations averaged per spot.")
        _acq_form.addRow("Accumulations:", accum_spin)
        # Points/cell lives here (moved from the left "Pipeline parameters" group)
        # so the spot-count driver sits right beside the time it drives. Same
        # widget object → all its existing wiring (export, bands, preview) is intact.
        # Cells to collect per well sits directly above Points/cell (Herb, 2026-09-22): cells per well
        # times points per cell is the number of spectra, which is the time shown below. Same widget
        # object as before, so its wiring (the export's per-well draw, the band-plan withdrawal, the
        # session save) is intact — this row is naming and affordance, not mechanism.
        _acq_form.addRow("Cells to collect per well:", self._max_per_well_spin)
        _max_per_well_hint = QLabel("Type a number, for example 500. Wells with fewer cells give all "
                                    "the cells they have.")
        _max_per_well_hint.setWordWrap(True)
        _max_per_well_hint.setStyleSheet("font-size: 10px; color: #777;")
        self._max_per_well_hint = _max_per_well_hint
        _acq_form.addRow(_max_per_well_hint)      # spans both columns, directly under the row
        _acq_form.addRow("Points/cell:", pts_per_cell_spin)
        _acq_form.addRow(chk_preview_pts)   # preview those points on the BF overlay
        # A point that fails the A–G QC (a cytoplasm point outside the cell, D outside the nucleus, the
        # cytoplasm too short for the spacing, …) is left out of the point list unless the operator says
        # otherwise here (Herb's spec: "excluded from the output for acquisition unless I override").
        # Recorded in the manifest and the session, and said in orange whenever it is on.
        chk_include_failed = QCheckBox("Include Points That Fail QC")
        self._chk_include_failed_pts = chk_include_failed
        chk_include_failed.setChecked(False)
        chk_include_failed.setToolTip(
            "Off (the default): a point that fails the A–G rules' quality checks is left out of the point "
            "list, and its name is skipped (e.g. no c12_p6) — never renumbered. On: those points are "
            "written too. The choice is recorded with the point list and said in the export log.")
        chk_include_failed.toggled.connect(lambda *_a: self._on_include_failed_toggled())
        _acq_form.addRow(chk_include_failed)
        # The preview's colour key for the A–G letters (and the X of an included failed point), shown only
        # while the A–G rules are the layout (targeting_point_layout.sync_legend, from the Points per Cell
        # limit sync). Review 2026-10-02: the dots were coloured by letter with no key anywhere.
        from raman.targeting.targeting_point_layout import legend_html as _ag_legend_html
        _ag_legend = QLabel(_ag_legend_html())
        _ag_legend.setWordWrap(True)
        _ag_legend.setVisible(False)
        self._ag_legend_lbl = _ag_legend
        _acq_form.addRow(_ag_legend)
        grp_acq_l.addLayout(_acq_form)
        # Config VALUES that persist to the session manifest but have no _state key (read from the widget
        # at save time), so the AppState dirty hook can't see them: connect each to _mark_dirty so
        # editing a value flags unsaved changes. Referenced by NAME + getattr-guarded so a missing/late
        # widget is skipped rather than raising and aborting the whole panel build (that regressed once,
        # when this loop lived in _build_focal_z_banding, which runs before these widgets are created).
        for _cwname, _csig in (("_laser_power_spin", "valueChanged"),
                               ("_integration_spin", "valueChanged"),
                               ("_accum_spin", "valueChanged"),
                               ("_acq_obj_combo", "currentIndexChanged"),
                               ("_pxsz_spin", "valueChanged"),
                               ("_blank_spin", "valueChanged"),
                               ("_pts_per_cell_spin", "valueChanged"),
                               ("_chk_include_failed_pts", "toggled"),
                               ("_max_per_well_spin", "valueChanged"),
                               ("_focal_tile_spin", "valueChanged"),
                               ("_band_tol_spin", "valueChanged"),
                               ("_out_csv_edit", "textEdited"),
                               ("_chk_show_bands", "toggled")):
            _cw = getattr(self, _cwname, None)
            if _cw is None:
                continue
            try:
                getattr(_cw, _csig).connect(lambda *_a: self._mark_dirty())
            except Exception:
                _logger.debug(f"wiring {_cwname} to the unsaved-changes flag failed", exc_info=True)
        lbl_acq_total = QLabel("Enter integration time to estimate.")
        self._lbl_acq_total = lbl_acq_total   # Phase-B: read by _update_acq_estimate method
        lbl_acq_total.setWordWrap(True)
        lbl_acq_total.setStyleSheet("font-weight: bold;")
        grp_acq_l.addWidget(lbl_acq_total)

        # Per-band breakdown (proper table, sized to fit all bands).
        tbl_acq_bands = self._acq_make_table(["Band", "Z (µm)", "Cells", "Spots", "Time"])
        self._tbl_acq_bands = tbl_acq_bands   # Phase-B: read by _update_acq_estimate method
        grp_acq_l.addWidget(tbl_acq_bands)
        lbl_acq_bands_note = QLabel("")          # shown in place of the empty table
        self._lbl_acq_bands_note = lbl_acq_bands_note   # Phase-B: read by _update_acq_estimate method
        lbl_acq_bands_note.setWordWrap(True)
        lbl_acq_bands_note.setStyleSheet("color: gray;")
        grp_acq_l.addWidget(lbl_acq_bands_note)

        # Points/cell sensitivity (proper table; the current row is bold).
        lbl_acq_sens_hdr = QLabel("Points/cell → whole-sample time:")
        self._lbl_acq_sens_hdr = lbl_acq_sens_hdr   # Phase-B: read by _update_acq_estimate method
        lbl_acq_sens_hdr.setStyleSheet("color: #333;")
        grp_acq_l.addWidget(lbl_acq_sens_hdr)
        tbl_acq_sens = self._acq_make_table(["Points/cell", "Time"])
        self._tbl_acq_sens = tbl_acq_sens   # Phase-B: read by _update_acq_estimate method
        grp_acq_l.addWidget(tbl_acq_sens)

        from raman.core import acquisition_time as _at_note
        # The exclusions are worded ONCE (acquisition_time.EXCLUDES) — the export preview's own
        # estimate line reads the same constant, and the two panels state the same number.
        lbl_acq_note = QLabel(
            _at_note.EXCLUDES[:1].upper() + _at_note.EXCLUDES[1:] + ". Spectra are the points the "
            "export will write — the same count as the export preview: planned cells (a small cell "
            "can take fewer than Points/cell) plus blanks.")
        lbl_acq_note.setWordWrap(True)
        lbl_acq_note.setStyleSheet("color: gray; font-size: 11px;")
        grp_acq_l.addWidget(lbl_acq_note)

        integration_spin.valueChanged.connect(self._update_acq_estimate)
        accum_spin.valueChanged.connect(self._update_acq_estimate)
        # Publish the callback so _refresh_band_list (defined earlier) can refresh
        # the estimate whenever the band plan changes.
        _state["_update_acq_estimate"] = self._update_acq_estimate
        # Land the section immediately BEFORE "5. Collection coverage" regardless
        # of the other sections' insert bookkeeping.
        cov_layout.insertWidget(cov_layout.indexOf(grp_cov), grp_acq)
        self._update_acq_estimate()                          # initial state
        chk_exclude_mode = QCheckBox("Exclude cells (click to remove artifacts)")
        self._chk_exclude_mode = chk_exclude_mode   # Phase-B: read by the mode-toggle methods (mutual exclusion)
        chk_exclude_mode.setToolTip(
            "When ON, clicking a cell marks it excluded (purple) so it is left "
            "OUT of the WITec point list; click again to restore. When OFF, "
            "clicks place the 4 grid corners as usual.")

        chk_exclude_mode.toggled.connect(self._toggle_exclude_mode)
        grp_seg_layout.addWidget(chk_exclude_mode)
        chk_region_mode = QCheckBox("Exclude region (draw polygon over FL debris)")
        self._chk_region_mode = chk_region_mode   # Phase-B: read by the mode-toggle methods (mutual exclusion)
        chk_region_mode.setToolTip(
            "When ON, click to drop polygon points around debris, double-click to "
            "close. Cells inside or touching the polygon are excluded (grey) and "
            "left out of analysis. Mutually exclusive with the artifact-click "
            "mode above.")

        chk_region_mode.toggled.connect(self._toggle_region_mode)
        grp_seg_layout.addWidget(chk_region_mode)
        btn_clear_regions = QPushButton("Clear Region Polygons")
        btn_clear_regions.setToolTip(
            "Remove all drawn FL-debris exclusion polygons and re-include the "
            "cells they excluded (grey → green).")
        grp_seg_layout.addWidget(btn_clear_regions)
        chk_include_mode = QCheckBox("Include region (draw polygon over GOOD areas)")
        self._chk_include_mode = chk_include_mode   # Phase-B: read by the mode-toggle methods (mutual exclusion)
        chk_include_mode.setToolTip(
            "When ON, draw polygon(s) around the good areas of the slide; double-"
            "click to close. As soon as ANY include polygon exists, ONLY cells "
            "inside them are kept for the point list — everything else is greyed "
            "out. Composes with the exclude tools (you can still drop debris or "
            "manually exclude cells within an included area). Mutually exclusive "
            "with the other click modes.")

        chk_include_mode.toggled.connect(self._toggle_include_mode)
        grp_seg_layout.addWidget(chk_include_mode)
        btn_clear_includes = QPushButton("Clear Include Polygons")
        btn_clear_includes.setToolTip(
            "Remove all include polygons; every segmented cell goes back in scope "
            "(minus any exclusions).")
        grp_seg_layout.addWidget(btn_clear_includes)
        chk_blank_mode = QCheckBox("Place blank points (click empty spots)")
        self._chk_blank_mode = chk_blank_mode   # Phase-B: read by the mode-toggle methods (mutual exclusion)
        chk_blank_mode.setToolTip(
            "When ON, click empty (cell-free) spots to place background/blank "
            "Raman targets (orange squares); clicking on a cell is rejected. Click "
            "a square to remove it. Stops at the Blanks count above.")

        chk_blank_mode.toggled.connect(self._toggle_blank_mode)
        self._pipeline_params_form.addRow(chk_blank_mode)    # under "Blanks:" (Herb, 2026-10-16)
        _blank_btn_row = QWidget()
        _blank_btn_h = QHBoxLayout(_blank_btn_row)
        _blank_btn_h.setContentsMargins(0, 0, 0, 0)
        btn_auto_blanks = QPushButton("Auto-Pick Blanks")
        btn_auto_blanks.setToolTip(
            "Place the Blanks count of background points automatically in the most "
            "cell-free, evenly-spread spots (replaces the current ones).")
        btn_clear_blanks = QPushButton("Clear Blanks")
        _blank_btn_h.addWidget(btn_auto_blanks)
        btn_auto_blanks.setVisible(False)                    # hidden, not removed: see _order_left_column
        _blank_btn_h.addWidget(btn_clear_blanks)
        self._pipeline_params_form.addRow(_blank_btn_row)
        lbl_blank_count = QLabel("blanks: 0 / 10")
        self._lbl_blank_count = lbl_blank_count   # Phase-B: read by _update_blank_count_label method
        lbl_blank_count.setStyleSheet("color: gray;")
        self._pipeline_params_form.addRow(lbl_blank_count)
        lbl_seg_count = QLabel("(not segmented yet)")
        self._lbl_seg_count = lbl_seg_count   # Phase-B: read by _show_mosaic_cells method
        lbl_seg_count.setStyleSheet("color: gray;")
        grp_seg_layout.addWidget(lbl_seg_count)
        left_layout.addWidget(grp_seg)

        # Spec section 3.3: the debris rule's own group, anchored directly under Segment Cells — which
        # is why grp_seg is handed over, and why this call comes AFTER it is in the column.
        self._build_remove_debris_section(left_layout, grp_seg)
        self._order_left_column(left_layout, grp_seg)        # Well, Segment Cells, Remove Debris, Blanks

        chk_show_nuclei, chk_show_nuc_points = \
            self._build_nucleus_segmentation_section(left_layout, _targeting_shared)

        self._build_fl_channels_panel(_state, grp1, left_layout)
        # (The single "Export WITec coordinates" button + live preview lives in
        # the RIGHT panel, under the focal-band listing — see below.)
        lbl_status_hdr = QLabel("Status / log:")
        left_layout.addWidget(lbl_status_hdr)

        status_box = QPlainTextEdit()
        status_box.setReadOnly(True)
        status_box.setMinimumHeight(150)
        status_box.setMaximumHeight(250)
        left_layout.addWidget(status_box)
        # Phase-B seam: expose the status box on the instance so the promoted
        # _log() method (converted from a closure) can write to it. Set here,
        # before any deferred handler that calls self._log() can fire.
        self._status_box = status_box

        left_layout.addStretch(1)

        # ---- Dynamic target-dot sizing -------------------------------------
        # Dots are drawn in DATA units (pxMode=False) but their size is
        # recomputed on every zoom/resize so that:
        #   * zoomed in  → a roughly constant on-screen size (~TARGET_SCREEN_PX),
        #     which is small relative to the now-large cell, so you can confirm
        #     each point sits inside the membrane;
        #   * zoomed out → capped at a fraction of the AVERAGE cell diameter, so
        #     dots can never balloon into blobs covering multiple cells.
        plot.getViewBox().sigRangeChanged.connect(self._update_dot_sizes)
        plot.getViewBox().sigResized.connect(self._update_dot_sizes)

        # (Corners scatter was created inline with the plot above as
        # _corners_item — no separate napari "Points layer" needed.)

        # ---- Helper functions -----------------------------------------------
        # ---- Landmark helpers -----------------------------------------------
        # _state["landmarks"] is a list of {label, pixel|None, stage|None}; a
        # landmark is "complete" once both are filled. These helpers give the
        # fit/draw/export sites a dense [[x, y], ...] of the complete landmarks
        # (name kept as _corner_* so those long-standing callers are untouched).
        # ---- Focal Z-banding: shared plan + per-band export -----------------
        _btn_add_lm.clicked.connect(self._add_landmark)
        btn_reset_corners.clicked.connect(self._confirm_clear_all_landmarks)
        self._rebuild_landmark_table()
        self._update_corner_ui()

        # ---- Loading indicator (busy dialog) --------------------------------
        # ---- BF load: heavy read off-thread, Qt apply on the main thread ----
        # (BF/FL load + rotate, and session save/load, now run via qt_worker.run_in_thread — the
        #  hand-rolled _BfLoadSignals carrier is gone. See E9. The old synchronous _load_bf helper
        #  was removed as dead code once every caller moved to the async path; see _load_bf_async.)

        # Patch drop handler now that the loaders are defined
        central._on_drop = self._load_bf_async

        self._wire_lod_and_click_dispatch(_state, plot)

        # ---- Button wiring --------------------------------------------------
        btn_open_bf.clicked.connect(self._on_open_bf)

        from raman.core import exclusion_log as _elog

        btn_clear_regions.clicked.connect(self._clear_region_polys)

        # ---- Include ("keep only these areas") polygons -----------------------
        btn_clear_includes.clicked.connect(self._clear_include_polys)

        btn_segment_mosaic.clicked.connect(self._on_segment_cells_pressed)

        browse_btn.clicked.connect(self._on_browse_csv)

        # Export button + preview live under the focal-band list (built earlier);
        # now that _out_csv_edit exists, refresh the preview when its path changes.
        self._out_csv_edit.textChanged.connect(
            lambda _=None: self._refresh_export_preview())
        self._refresh_export_preview()

        # (The standalone "Load existing point list CSV" button + its overlay helper were removed as dead
        # code — 2026-07-10. Session-load deliberately does NOT re-draw a saved point-list overlay; see
        # `_restore_point_list` ("path only; no stale overlay — gate workflow draws its own").)

        # ---- Session save / load -------------------------------------------
        # A session is a single .zip bundle: manifest.json (corners, stage
        # coords, params, calibration metadata) + the BF image + the cellpose
        # label mask (labels.npz) + point_list.csv. Folder-of-native-artifacts
        # style (mirrors data/interim/<map_id>/), zipped for easy sharing.
        # (_SESSION_SCHEMA_VERSION now lives at module scope — Phase-B constant lift.)

        from raman.session import session_io as _sio

        # Expose to the File-menu wrappers defined in main() scope.
        _targeting_session_ops["save"] = self._save_session
        _targeting_session_ops["load"] = self._load_session

        _targeting_session_ops["load_path"] = self._load_session_path

        btn_auto_blanks.clicked.connect(self._auto_pick_blanks)
        btn_clear_blanks.clicked.connect(self._clear_blanks)
        blank_spin.valueChanged.connect(lambda _=None: self._update_blank_count_label())
        self._update_blank_count_label()

        # Both export buttons go through the SAME guarded export (confirm-on-hull-
        # drop + RMS/empty blocks). The Explore FL-gate button forces the WHOLE
        # gated population — it has no band list, so it must not inherit the
        # Targeting band-selection block; the Targeting button stays scope-aware.
        _targeting_shared["export_targets"] = self._export_targets_bridge
        _targeting_shared["refresh_export_preview"] = self._refresh_export_preview

        # ---- Collection coverage (right panel) -----------------------------
        _BAND_PALETTE = _np.array([
            [228, 26, 28], [55, 126, 184], [77, 175, 74], [152, 78, 163],
            [255, 127, 0], [166, 86, 40], [247, 129, 191], [0, 176, 176],
            [200, 180, 0], [120, 120, 120],
        ], dtype=_np.uint8)

        # ---- Display layers panel (Sub-project A) --------------------------------
        from raman.core import layer_display as _lds
        _state.setdefault("layer_display", _lds.default_settings())
        _ld_resyncers = []
        self._ld_resyncers = _ld_resyncers   # Phase-B: the SAME list the layer panel appends to (never rebound)

        grp_ld = QGroupBox("Display Layers")
        _ld_l = QVBoxLayout(grp_ld)
        _ld_l.addWidget(QLabel("<b>Cells</b>"))
        self._mk_row(_ld_l, "cell_fills", "Cell fills (status)", None,
                [self._ctl_lbl("op"), self._mk_slider("cell_fills", "opacity", 0, 100, 0.01)])
        # Separate toggle to hide the manually-excluded (purple) outlines + fills.
        _exc_row = QWidget(); _exc_h = QHBoxLayout(_exc_row)
        _exc_h.setContentsMargins(0, 0, 0, 0); _exc_h.setSpacing(4)
        _chk_excl = QCheckBox()
        self._chk_excl = _chk_excl   # Phase-B: read by the converted _resync_excl method
        _chk_excl.setChecked(
            bool(_state["layer_display"]["excluded_cells"]["visible"]))
        _chk_excl.setToolTip("Show manually-excluded cells (purple outlines + fill).")
        _exc_h.addWidget(_chk_excl)
        _exc_h.addWidget(QLabel("Excluded cells")); _exc_h.addStretch(1)

        _chk_excl.toggled.connect(self._on_excl_vis)

        _ld_resyncers.append(self._resync_excl)
        _ld_l.addWidget(_exc_row)

        # --- Manual cell editing (sub-project B) ------------------------------
        from raman.imaging import cell_edit as _ce

        # --- Manual nucleus editing (sub-project C part 2) --------------------
        from raman.imaging import nucleus_edit as _nue

        chk_cell_edit = QCheckBox("Edit cells (click to select)")
        self._chk_cell_edit = chk_cell_edit   # Phase-B: read by the converted _start_cell_draw method
        chk_cell_edit.setToolTip(
            "When ON, click a cell to select it (highlighted white), then use "
            "Redraw or Delete. Draw new adds a cell. A single click never "
            "deletes.")

        chk_cell_edit.toggled.connect(self._toggle_cell_edit)
        _ld_l.addWidget(chk_cell_edit)

        _cell_btn_row = QWidget(); _cbh = QHBoxLayout(_cell_btn_row)
        _cbh.setContentsMargins(24, 0, 0, 6); _cbh.setSpacing(4)
        _btn_draw_cell = QPushButton("Draw New")
        _btn_redraw_cell = QPushButton("Redraw Selected")
        _btn_delete_cell = QPushButton("Delete Selected")
        # Stored so _refresh_cell_edit_lock can disable them on a COMMITTED well (one-pass rule),
        # exactly as _btn_segment_mosaic is stored for _refresh_segment_lock.
        self._btn_draw_cell = _btn_draw_cell
        self._btn_redraw_cell = _btn_redraw_cell
        self._btn_delete_cell = _btn_delete_cell
        _btn_draw_cell.clicked.connect(lambda: self._start_cell_draw("new"))
        _btn_redraw_cell.clicked.connect(lambda: self._start_cell_draw("redraw"))
        _btn_delete_cell.clicked.connect(self._on_delete_cell)
        for _b in (_btn_draw_cell, _btn_redraw_cell, _btn_delete_cell):
            _cbh.addWidget(_b)
        _ld_l.addWidget(_cell_btn_row)

        # --- Scale bar (movable, physical size) -------------------------------
        from raman.core import scale_bar as _sb
        _state.setdefault("scale_bar", _sb.default_settings())

        self._scalebar_roi.sigRegionChanged.connect(self._on_scalebar_moved)
        pxsz_spin.valueChanged.connect(lambda *_a: self._refresh_scale_bar())

        from qtpy.QtWidgets import (QSpinBox as _QSpin_sb, QFormLayout as _QForm_sb)
        _sb_row = QWidget(); _sbv = QVBoxLayout(_sb_row)
        _sbv.setContentsMargins(0, 0, 0, 0); _sbv.setSpacing(2)
        _chk_scalebar = QCheckBox("Scale bar")
        self._chk_scalebar = _chk_scalebar   # Phase-B: read by the _restore_gates_and_overlays method
        _chk_scalebar.setChecked(bool(_state["scale_bar"]["visible"]))   # off by default
        _chk_scalebar.setToolTip("Draggable, rotatable bar of a known physical size "
                                 "(needs the pixel size set). Drag the body to move, "
                                 "the end handle to rotate.")
        _sbv.addWidget(_chk_scalebar)
        # Controls stacked under the toggle (spelled-out, aligned labels).
        _sb_form_w = QWidget(); _sb_form = _QForm_sb(_sb_form_w)
        _sb_form.setContentsMargins(20, 0, 0, 0); _sb_form.setSpacing(3)
        _sb_um = QDoubleSpinBox()
        self._sb_um = _sb_um   # Phase-B: read by the _restore_gates_and_overlays method
        _sb_um.setRange(0.1, 100000.0); _sb_um.setDecimals(1)
        _sb_um.setValue(float(_state["scale_bar"]["length_um"]))
        _sb_um.setSuffix(" µm"); _sb_um.setKeyboardTracking(False)
        _sb_um.setFixedWidth(100)
        _sb_thick = _QSpin_sb()
        self._sb_thick = _sb_thick   # Phase-B: read by the _restore_gates_and_overlays method
        _sb_thick.setRange(1, 40)
        _sb_thick.setValue(int(_state["scale_bar"].get("thickness", 6)))
        _sb_thick.setSuffix(" px"); _sb_thick.setKeyboardTracking(False)
        _sb_thick.setToolTip("Scale-bar line thickness (screen pixels)")
        _sb_thick.setFixedWidth(100)
        _sb_font = _QSpin_sb()
        self._sb_font = _sb_font   # Phase-B: read by the _restore_gates_and_overlays method
        _sb_font.setRange(4, 96)
        _sb_font.setValue(int(_state["scale_bar"].get("font_size", 12)))
        _sb_font.setSuffix(" pt"); _sb_font.setKeyboardTracking(False)
        _sb_font.setToolTip("Scale-bar label font size")
        _sb_font.setFixedWidth(100)
        _sb_form.addRow("Length", _sb_um)
        _sb_form.addRow("Thickness", _sb_thick)
        _sb_form.addRow("Font", _sb_font)
        _sbv.addWidget(_sb_form_w)

        _chk_scalebar.toggled.connect(self._on_sb_vis)
        _sb_um.valueChanged.connect(self._on_sb_len)
        _sb_thick.valueChanged.connect(self._on_sb_thick)
        _sb_font.valueChanged.connect(self._on_sb_font)
        _ld_l.addWidget(_sb_row)
        self._refresh_scale_bar()
        self._mk_row(_ld_l, "cell_outlines", "Cell outlines", chk_show_outlines,
                [self._ctl_lbl("op"), self._mk_slider("cell_outlines", "opacity", 0, 100, 0.01),
                 self._ctl_lbl("thick"), self._mk_slider("cell_outlines", "thickness", 1, 24, 0.5),
                 self._mk_color_btn("cell_outlines", "color")])
        self._mk_row(_ld_l, "cell_centroids", "Centroids", None,
                [self._ctl_lbl("op"), self._mk_slider("cell_centroids", "opacity", 0, 100, 0.01),
                 self._ctl_lbl("size"), self._mk_slider("cell_centroids", "size", 1, 40, 1),
                 self._mk_color_btn("cell_centroids", "color")])
        _ld_l.addWidget(QLabel("<b>Nuclei</b>"))
        self._mk_row(_ld_l, "nucleus_overlay", "Nucleus (outline+fill)", chk_show_nuclei,
                [self._ctl_lbl("op"), self._mk_slider("nucleus_overlay", "opacity", 0, 100, 0.01),
                 self._ctl_lbl("thick"), self._mk_slider("nucleus_overlay", "thickness", 1, 24, 0.5),
                 self._mk_color_btn("nucleus_overlay", "color")])
        self._mk_row(_ld_l, "raman_points", "Raman points", chk_show_nuc_points,
                [self._ctl_lbl("size"), self._mk_slider("raman_points", "size", 1, 40, 1),
                 self._mk_color_btn("raman_points", "color_nuclear"),
                 self._mk_color_btn("raman_points", "color_cytoplasm")])
        # Manual nucleus editing (sub-project C part 2): mirrors the cell editor.
        chk_nuc_edit = QCheckBox("Edit nuclei (click to select)")
        self._chk_nuc_edit = chk_nuc_edit   # Phase-B: read by the converted _start_nuc_draw method
        chk_nuc_edit.setToolTip(
            "When ON, click a nucleus to select it (highlighted white), then use "
            "Redraw or Delete. Draw new adds a nucleus (cyan = hand-drawn). A "
            "single click never deletes.")

        chk_nuc_edit.toggled.connect(self._toggle_nuc_edit)
        _ld_l.addWidget(chk_nuc_edit)

        _nuc_btn_row = QWidget(); _nbh = QHBoxLayout(_nuc_btn_row)
        _nbh.setContentsMargins(24, 0, 0, 6); _nbh.setSpacing(4)
        _btn_draw_nuc = QPushButton("Draw New")
        _btn_redraw_nuc = QPushButton("Redraw Selected")
        _btn_delete_nuc = QPushButton("Delete Selected")
        _btn_draw_nuc.clicked.connect(lambda: self._start_nuc_draw("new"))
        _btn_redraw_nuc.clicked.connect(lambda: self._start_nuc_draw("redraw"))
        _btn_delete_nuc.clicked.connect(self._on_delete_nucleus)
        for _b in (_btn_draw_nuc, _btn_redraw_nuc, _btn_delete_nuc):
            _nbh.addWidget(_b)
        _ld_l.addWidget(_nuc_btn_row)
        # Place the panel ABOVE the Status/log section (insert before its header).
        _ld_idx = left_layout.indexOf(lbl_status_hdr)
        if _ld_idx >= 0:
            left_layout.insertWidget(_ld_idx, grp_ld)
        else:
            left_layout.addWidget(grp_ld)
        self._apply_layer_display()

        btn_export_remaining.clicked.connect(self._export_remaining)

        # Built as a standalone panel (config + image). It is NOT docked —
        # _switch_to_targeting_setup swaps it into the window's central area so
        # it fills the whole window with the config flush at the left edge.
        _targeting_setup_windows.append((central, plot))
        return central







    def _build_coverage_and_status_fill_items(self, _pg_setup, plot):
        """Build the legacy collection-coverage raster overlay (permanently hidden) and the vector status-
        fill items — one filled QGraphicsPathItem per status colour, built from each cell's outline polygon —
        that supersede it, and add them to the plot. Extracted VERBATIM from open() (Track B / B1.13);
        _pg_setup/plot threaded as same-named params; the block's own in-block imports move with it."""
        # Collection-coverage overlay: an RGBA image (same size as the BF) that
        # tints each cell's footprint by status (measured / remaining / not
        # targeted). Sits above the BF but below the corner/target markers.
        # This raster overlay is now legacy — kept but permanently hidden
        # (setVisible(False) below), superseded by the vector status fills; its
        # overview-RGBA producer (_build_coverage_rgba) was removed as dead code.
        # autoDownsample stays False for consistency with the other overview overlays.
        _coverage_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=False)
        self._coverage_item = _coverage_item   # Phase-B: read by the _apply_layer_display method
        _coverage_item.setZValue(5)
        _coverage_item.setVisible(False)   # superseded by the vector status fills below
        plot.addItem(_coverage_item)
        # Vector status fills: one filled QGraphicsPathItem per status colour, built
        # from each cell's stored outline polygon (see _render_cell_fills). Unlike the
        # legacy overview-RGBA ImageItem these hug the outline exactly and stay crisp
        # at any zoom — same idea as the nucleus fill. z=5 (above BF, below markers).
        from raman.imaging import cell_fill as _cfill
        from qtpy.QtGui import (QColor as _QC_cf, QBrush as _QBr_cf, QPen as _QPen_cf)
        from qtpy.QtWidgets import QGraphicsPathItem as _QGP_cf
        from qtpy.QtCore import Qt as _Qt_cf
        _cell_fill_items = {}
        self._cell_fill_items = _cell_fill_items   # Phase-B: the SAME dict the fill builders mutate in place (never rebound)
        for _s, _rgba in _cfill.STATUS_COLORS.items():
            _cfi = _QGP_cf()
            _cfi.setBrush(_QBr_cf(_QC_cf(int(_rgba[0]), int(_rgba[1]),
                                         int(_rgba[2]), int(_rgba[3]))))
            _cfi.setPen(_QPen_cf(_Qt_cf.NoPen))
            _cfi.setZValue(5)
            _cfi.setVisible(False)
            plot.addItem(_cfi)
            _cell_fill_items[_s] = _cfi

    def _build_plot_overlay_items(self, _pg_setup, plot):
        """Build the remaining base plot overlay items (focal-band overlay fill, selected-band edge,
        landmark corners scatter) and delegate to the per-group item sub-builders (nucleus overlays, mosaic-
        status overlays, gate polygons, target-dot + error). Extracted VERBATIM from open() (Track B /
        B1.12); _pg_setup/plot threaded as same-named params (no in-method imports)."""
        # Focal-band overlay: iso-Z bands from the fitted focus surface (toggle).
        # autoDownsample=False for the same reason — the band fill is an overview-
        # resolution RGBA mapped via setRect in _refresh_band_overlay.
        _band_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                 autoDownsample=False)
        _band_overlay_item.setZValue(4)
        _band_overlay_item.setVisible(False)
        plot.addItem(_band_overlay_item)
        self._band_overlay_item = _band_overlay_item   # Phase-B: read by _refresh_band_overlay method
        self._build_nucleus_overlay_items(_pg_setup, plot)
        # Selected-band outline: a smooth, thick vector line drawn over the fill
        # (fast to update per click; antialiased, so it reads as a clean edge).
        _band_sel_edge_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 235, 0), width=4))
        _band_sel_edge_item.setZValue(8)
        plot.addItem(_band_sel_edge_item)
        self._band_sel_edge_item = _band_sel_edge_item   # Phase-B: read by _update_band_sel_edge method
        _corners_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('white', width=2),
            brush=_pg_setup.mkBrush('red'),
            size=18, symbol='o', pxMode=True,
        )
        self._corners_item = _corners_item   # Phase-B: read by the _redraw_corners method
        plot.addItem(_corners_item)
        # Above _bf_detail (z=1) so placed landmark markers stay visible when
        # zoomed in — the high-res detail crop would otherwise paint over them.
        _corners_item.setZValue(10)
        self._build_mosaic_status_overlay_items(_pg_setup, plot)
        self._build_gate_polygon_items(_pg_setup, plot)
        self._build_target_dot_and_error_items(_pg_setup, plot)

    def _build_scalebar_and_laser_overlays(self, _pg_setup, plot):
        """Build the movable physical scale bar + move-only laser-spot circle overlays (both hidden until
        toggled). The scale bar is a rotatable physical-length ROI subclass (padded hit-shape so a zero-height
        bar stays grabbable); the laser circle is the diffraction-limited 532 nm Airy-disk footprint. Extracted
        VERBATIM from open() (main()-decomp); _pg_setup/plot threaded as same-named params. Stores
        _scalebar_roi/_scalebar_text/_laser_circle on self for the Phase-B gate/overlay-restore + landmark methods."""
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
                    _logger.debug("scale bar repaint padding computation failed", exc_info=True)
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
            _logger.debug("scale bar pen cosmetic styling failed", exc_info=True)
        # resizable=False + no scale handles => the physical length can't be dragged
        # out of calibration; only the rotate handle (below) and body-drag move it.
        _scalebar_roi = _ScaleBarROI([0, 0], [100, 0], movable=True, resizable=False,
                                     pen=_sb_pen)
        self._scalebar_roi = _scalebar_roi   # Phase-B: read by the gates/overlay-restore methods
        _scalebar_roi.addRotateHandle([1.0, 0.5], [0.5, 0.5])  # rotate about midpoint
        _scalebar_roi.setZValue(11)
        _scalebar_roi.setVisible(False)
        plot.addItem(_scalebar_roi)
        _scalebar_text = _pg_setup.TextItem("", color=(255, 255, 255),
                                            anchor=(0.5, 1.2))
        self._scalebar_text = _scalebar_text   # Phase-B: read by the gates/overlay-restore methods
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
        self._laser_circle = _laser_circle   # Phase-B: read by the landmark/laser-circle methods
        try:
            while _laser_circle.handles:         # make it move-only (no resize)
                _laser_circle.removeHandle(0)
        except Exception:
            _logger.debug("removing resize handles from laser spot circle failed", exc_info=True)
        _laser_circle.setZValue(9)
        _laser_circle.setVisible(False)
        plot.addItem(_laser_circle)

    def _order_left_column(self, left_layout, grp_seg):
        """Put the left column in the order the work is done (Herb, 2026-10-16): Load Bright Field Image,
        the fluorescence colours, **Well** (Find Well Outline), **Segment Cells**, Remove Debris, then
        **Pipeline Parameters** — which now holds the blank points, directly under the Blanks count.

        Run once, after Remove Debris has anchored itself under Segment Cells and BEFORE open() adds the
        column's trailing stretch, so every insert lands above it (see the Qt panel-placement notes:
        a bare addWidget after the stretch strands a group at the bottom).

        * The Well group is built into the RIGHT column by ``_build_slide_regions_section`` (it began as the
          multi-coverslip panel, beside the landmark fit). Herb wants Find Well Outline before Segment
          Cells, so it moves here; the group is the same object, so every reference to it still holds.
        * Pipeline Parameters is built before Segment Cells. It goes after Remove Debris rather than
          straight after Segment Cells, because Remove Debris edits the segmentation and its own spec
          anchors it directly under Segment Cells; placing blanks comes once the cell set is final.
        * Auto-Pick Blanks is hidden, not deleted: its handler and tests stay, so it can come back with one
          line if wanted.

        Every anchor is tested for None first: ``indexOf(None)`` matches the trailing spacer on PyQt5."""
        well = getattr(self, "_grp_slide_regions", None)
        if well is not None and left_layout.indexOf(grp_seg) >= 0:
            holder = well.parentWidget().layout() if well.parentWidget() is not None else None
            if holder is not None and holder is not left_layout:
                holder.removeWidget(well)
            left_layout.insertWidget(left_layout.indexOf(grp_seg), well)
        params = getattr(self, "_grp_pipeline_params", None)
        anchor = getattr(self, "_grp_remove_debris", None) or grp_seg
        if params is not None and left_layout.indexOf(anchor) >= 0:
            left_layout.removeWidget(params)
            left_layout.insertWidget(left_layout.indexOf(anchor) + 1, params)

    def _build_pipeline_params_section(self, cfg, left_layout):
        """Build 'Section 4: Pipeline parameters' (blanks count, points-per-cell, the hidden pixel-size +
        focal-tile spinners kept only for session save/restore, the output-CSV row, and the load-band-results
        button). Returns the 4 widgets wired up by later open() sections: (pxsz_spin, blank_spin,
        pts_per_cell_spin, browse_btn). Extracted VERBATIM from open() (main()-decomp); cfg/left_layout
        threaded as same-named params. Stores the persisted spinners/edit on self for
        _export_gated_targets."""
        from qtpy.QtWidgets import (QGroupBox, QFormLayout, QDoubleSpinBox, QSpinBox,
                                    QLineEdit, QPushButton, QWidget, QHBoxLayout)
        # ---- Section 4: Pipeline parameters --------------------------------
        grp4 = QGroupBox("Pipeline Parameters")
        grp4_layout = QFormLayout(grp4)
        grp4_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        # Kept on the window: open() puts the blank controls into this form under "Blanks:", and
        # _order_left_column moves the group below Remove Debris (Herb, 2026-10-16).
        self._grp_pipeline_params = grp4
        self._pipeline_params_form = grp4_layout

        # Pixel size is HIDDEN: the spatial scale is taken from the WITec
        # landmark fit (abs(cal.transform.a)), which overrides this value when
        # the pipeline runs. The widget is kept (hidden) so session save/restore
        # and the existing .value() reads still work. Default reflects the
        # calibrated ~0.363 µm/px so any stored value is sane.
        pxsz_spin = QDoubleSpinBox()
        pxsz_spin.setRange(0.001, 100.0)
        pxsz_spin.setDecimals(3)
        pxsz_spin.setSingleStep(0.1)
        from raman.imaging.image_scale import PIXEL_SIZE_DEFAULT_UM as _PXSZ_DEFAULT
        pxsz_spin.setValue(_PXSZ_DEFAULT)   # a placeholder, not a measurement (see the constant)
        pxsz_spin.setParent(grp4)
        pxsz_spin.setVisible(False)
        self._pxsz_spin = pxsz_spin   # Phase-B: read by _default_cell_diam_px

        blank_spin = QSpinBox()
        self._blank_spin = blank_spin   # Phase-B: blank-count spinbox (blank-count label)
        blank_spin.setRange(0, 100)
        try:
            blank_spin.setValue(int(cfg["targeting"]["blank_count"]))
        except Exception:
            blank_spin.setValue(10)
        grp4_layout.addRow("Blanks:", blank_spin)

        # Cells to collect per well. Nothing else bounds a well-slide run: the only other cap in the
        # planner is the fluorescence one, and a PDMS well slide has no fluorescence, so "every cell"
        # was the only option — ~8,400 in-hull points on the real 18-well slide. 0 = every cell,
        # which is the decided default; a lower number draws that many cells at random WITHIN each
        # well (never the first N, which would select on segmentation order and so on size and
        # position). The estimated run time beside the export preview follows this immediately.
        max_per_well_spin = QSpinBox()
        self._max_per_well_spin = max_per_well_spin
        max_per_well_spin.setRange(0, 100000)
        max_per_well_spin.setValue(0)
        # The number, and the fact that it IS a number to type, have to be readable at a glance: the row
        # read "Maximum cells per well" and showed the word "All cells", which Herb read as a status line
        # rather than as the box to type 500 into (2026-09-22). The suffix makes a typed number read
        # "500 cells"; Qt shows a suffix only for a real value, so 0 still reads as the default.
        max_per_well_spin.setSuffix(" cells")
        max_per_well_spin.setSpecialValueText("All cells in the well")
        max_per_well_spin.setToolTip(
            "How many cells to collect Raman for in EACH well. Type a number, for example 500. A well "
            "with fewer cells than that gives all the cells it has. 0 collects every cell in every "
            "well.\n\nA number lower than the well holds draws that many cells at random within the "
            "well, so the sample is not biased by cell size or position, and reproducibly — exporting "
            "again targets the same cells. The estimated acquisition time below follows this number.")
        max_per_well_spin.valueChanged.connect(
            lambda _=None: self._on_max_per_well_changed())
        # Laid out in "Acquisition & Time Estimate", beside Points/cell and the time the two drive
        # (Herb, 2026-09-22) — built here with the other sampling controls, placed there, where the row
        # label and the hint line under it are written.

        # Sample points per cell: 1 = one target at the cell centre (classic);
        # >1 places deliberate points inside each cell (centre + shape-adaptive
        # spread) for within-cell spatial / gradient sampling. Each point exports
        # as its own WITec target named c{id}_p{k}.
        pts_per_cell_spin = QSpinBox()
        self._pts_per_cell_spin = pts_per_cell_spin   # Phase-B: read by _export_gated_targets method
        pts_per_cell_spin.setRange(1, 50)
        try:
            pts_per_cell_spin.setValue(int(cfg["targeting"]["points_per_cell"]))
        except Exception:
            pts_per_cell_spin.setValue(5)
        # The tooltip and the upper limit follow the point layout in force (1–7 with the A–G rules, which
        # a nucleus layer switches on; 1–50 with the older spread layout): _sync_points_per_cell_limit.
        pts_per_cell_spin.setToolTip(POINTS_PER_CELL_TOOLTIP_SPREAD)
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
        self._focal_tile_spin = focal_tile_spin   # Phase-B: read by _export_gated_targets method

        out_csv_edit = QLineEdit()
        out_csv_edit.setPlaceholderText("output/point_list.csv")
        self._out_csv_edit = out_csv_edit   # Phase-B: read by _export_gated_targets method
        browse_btn = QPushButton("Browse")
        out_row = QWidget()
        out_row_layout = QHBoxLayout(out_row)
        out_row_layout.setContentsMargins(0, 0, 0, 0)
        out_row_layout.addWidget(out_csv_edit)
        out_row_layout.addWidget(browse_btn)
        grp4_layout.addRow("Output CSV:", out_row)
        # Hidden (Herb, 2026-10-02): the point list goes beside the saved session, or beside the bright
        # field before the first save (AcquisitionMixin._point_list_out_path), and every export names the
        # file it wrote. The box still carries a path a session restores or the Browse button sets.
        out_row.setVisible(False)
        _out_lbl = grp4_layout.labelForField(out_row)
        if _out_lbl is not None:
            _out_lbl.setVisible(False)

        # NO bulk "Load Band Results" here. Results come back the way they go out:
        # ONE file per focal band, through "Load Band Result" in "4. Focal Z-banding".
        left_layout.addWidget(grp4)
        return pxsz_spin, blank_spin, pts_per_cell_spin, browse_btn

    def _build_imaging_scale_section(self, grp1_layout):
        """Section-1 pixel-size controls: the metadata-derived µm/px readout, plus the Keyence objective
        / binning / zoom picker that sets the pixel size when the image carries no embedded scale.
        Extracted VERBATIM from open() (which builds the rest of Section 1) so open() stays a thin
        orchestrator of _build_*_section builders. Stores the widgets on self for _on_imaging_scale_changed
        / _apply_bf_loaded / _remove_bf."""
        from qtpy.QtWidgets import (QLabel, QComboBox as _QCombo_obj, QSpinBox as _QSpin_obj,
                                    QDoubleSpinBox as _QDSpin_obj, QFormLayout as _QForm_obj)
        lbl_bf_scale = QLabel("")                 # real µm/px read from the image metadata, set on BF load
        self._lbl_bf_scale = lbl_bf_scale
        lbl_bf_scale.setWordWrap(True)
        lbl_bf_scale.setStyleSheet("color: #0a7a3a; font-size: 11px;")
        lbl_bf_scale.setToolTip("Pixels → micrometres, read from the image's own metadata (BioTek / "
                                "Cytation). Sets the cell diameter for segmentation and cell area in µm².")
        lbl_bf_scale.setVisible(False)
        grp1_layout.addWidget(lbl_bf_scale)

        # Objective → pixel size (Keyence): the operator picks the objective used, and µm/px follows from
        # the sheet (S₁₁ = 7.54884/magnification × binning / zoom). This feeds the pixel-size widget →
        # the scale bar, the segmentation cell diameter, and cell area in µm². When a file instead carries
        # its own embedded scale (e.g. BioTek), that is read on load and overrides this.
        _obj_form = _QForm_obj()
        obj_combo = _QCombo_obj()
        obj_combo.setObjectName("imaging_objective_combo")
        for _olbl, _omag in (("4× (0.13)", 4.0), ("10× (0.3)", 10.0), ("20× (0.45)", 20.0),
                             ("40× (0.6)", 40.0), ("20× (0.75, Apo)", 20.0), ("40× (0.95, Apo)", 40.0)):
            obj_combo.addItem(_olbl, _omag)
        # 40× (0.6) by default (Herb, 2026-10-02): his wells are imaged at 40x, NA 0.60. A saved session
        # restores the objective it recorded (_restore_imaging_controls), so only new work starts here.
        obj_combo.setCurrentIndex(obj_combo.findText("40× (0.6)"))
        obj_combo.wheelEvent = lambda e: e.ignore()
        obj_combo.setToolTip("The objective used to acquire this image (Keyence). Sets the pixel size "
                             "(µm/px), which drives the scale bar, the segmentation cell diameter, and "
                             "cell area in µm².")
        self._imaging_obj_combo = obj_combo
        bin_spin = _QSpin_obj()
        bin_spin.setObjectName("imaging_binning_spin")
        bin_spin.setRange(1, 8); bin_spin.setValue(1); bin_spin.setSuffix(" ×")
        bin_spin.wheelEvent = lambda e: e.ignore()
        bin_spin.setToolTip("Camera binning at acquisition (1 = none). µm/px scales with binning.")
        self._imaging_bin_spin = bin_spin
        zoom_spin = _QDSpin_obj()
        zoom_spin.setObjectName("imaging_zoom_spin")
        zoom_spin.setRange(0.1, 20.0); zoom_spin.setDecimals(2); zoom_spin.setSingleStep(0.1)
        zoom_spin.setValue(1.0)
        zoom_spin.wheelEvent = lambda e: e.ignore()
        zoom_spin.setToolTip("Acquisition zoom slider (1 = none). µm/px = S₁₁ × binning / zoom.")
        self._imaging_zoom_spin = zoom_spin
        _obj_form.addRow("Imaging objective:", obj_combo)
        _obj_form.addRow("Camera binning:", bin_spin)
        _obj_form.addRow("Zoom:", zoom_spin)
        grp1_layout.addLayout(_obj_form)
        # Binning and Zoom rows are hidden while at 1 / 1.00 (the operator does not need them now); they
        # still feed the µm/px formula, and _sync_imaging_scale_rows shows them whenever either holds
        # another value, so a hidden field can never change the pixel size unseen.
        self._imaging_scale_form = _obj_form
        obj_combo.currentIndexChanged.connect(self._on_imaging_scale_changed)
        bin_spin.valueChanged.connect(self._on_imaging_scale_changed)
        zoom_spin.valueChanged.connect(self._on_imaging_scale_changed)
        bin_spin.valueChanged.connect(lambda _v: self._sync_imaging_scale_rows())
        zoom_spin.valueChanged.connect(lambda _v: self._sync_imaging_scale_rows())
        self._sync_imaging_scale_rows()

    def _build_image_layout_row(self, grp1_layout):
        """Section-1 "This Image Is" control: the permanent, always-visible home of the answer the load
        asked for — one already-cropped well, or a slide holding several coverslips.

        THIS IS THE RECOVERY SURFACE. A wrong answer cost Herb an hour of rework on 2026-09-28, so
        recovering from one cannot mean starting again: the answer lives here, pre-set to whatever is in
        force, and changing it re-files the SAME work the other way on the next Save. Neither button is
        ticked until something has been answered, so "not chosen yet" is a visible state rather than a
        default that looks like a choice.

        The consequence is written under each option rather than left to a tooltip, for the same reason
        the dialog writes it: an operator who has never seen this control should be able to choose
        correctly from the words in front of them. A helper rather than inline in ``open()`` because
        ``open()`` is 29 lines under the codebase-metrics ceiling and this is 40.
        """
        from qtpy.QtWidgets import QButtonGroup, QLabel, QRadioButton, QVBoxLayout, QWidget
        from raman.app import image_layout_dialog as _ild
        from raman.session import image_layout as _il

        # NOT SHOWN since 2026-10-16 (Herb: "Images moving forwards will always be a single cropped well so
        # this is unnecessary now"), while slides are not offered (image_layout.SLIDE_IS_OFFERED). Still
        # BUILT, in one container, because the recorded answer is still synced into it on every load and
        # restore and two older routes press it programmatically. Its one remaining job — re-asking which
        # well an unfiled image is — is Find Well Outline's now; see SlideRegionsMixin._one_well_name.
        _row = QWidget()
        _row_v = QVBoxLayout(_row)
        _row_v.setContentsMargins(0, 0, 0, 0)
        grp1_layout.addWidget(_row)
        _row.setVisible(_il.SLIDE_IS_OFFERED)
        self._image_layout_row = _row
        grp1_layout = _row_v                       # everything below lands inside the container

        title = QLabel("This Image Is:")
        title.setToolTip("What the image you loaded IS. It decides where your work is filed when you "
                         "press Save. Asked once per experiment when a tiff is added; change it here "
                         "whenever it was answered wrongly — nothing has to be done again.")
        grp1_layout.addWidget(title)
        # NOT EXCLUSIVE, and that is a correctness requirement rather than a style choice (measured
        # 2026-09-28, the second operator report on this build). An exclusive QButtonGroup IGNORES
        # setChecked(False) on the member that is ticked — it is the group's job to keep exactly one
        # ticked — so once anything had been answered in the session, `_sync_image_layout_row` could
        # never put the control back to "nothing chosen". After a cancelled question the control then
        # read "One Already-Cropped Well" while the recorded answer was UNANSWERED and the save was
        # refusing: the control CONTRADICTED the app, and the surface the refusal points at was the one
        # surface that could not be trusted. Exactly one member ticked (or none) is enforced by
        # `_sync_image_layout_row` instead, which is the only thing that ever writes the tick.
        # No parent: TargetingWindow is not a QObject (measured — QButtonGroup(self) raises TypeError
        # on PySide6), so the group is kept alive by this reference on the window instead.
        self._image_layout_group = QButtonGroup()
        self._image_layout_group.setExclusive(False)
        self._image_layout_buttons = {}
        for _answer, _label, _because in _ild.OPTIONS:
            _rb = QRadioButton(_label)
            _rb.setObjectName(f"rb_image_layout_{_answer}")
            _rb.setAutoExclusive(False)          # the group owns exclusivity; see above
            self._image_layout_group.addButton(_rb)
            grp1_layout.addWidget(_rb)
            _why = QLabel(_because)
            _why.setWordWrap(True)
            _why.setIndent(22)
            _why.setStyleSheet("color: gray; font-size: 11px;")
            grp1_layout.addWidget(_why)
            self._image_layout_buttons[_answer] = _rb
            # `clicked`, NOT `toggled`, and this is the second half of the same 2026-09-28 report.
            # Qt emits no `toggled` at all when an option that is ALREADY ticked is pressed — so the
            # one gesture the refusal asks for ("choose in Load Bright Field Image ▸ This Image Is",
            # when the control already shows the option wanted and the missing fact is the WELL) sent
            # no signal and did nothing. `clicked` fires on every press, ticked or not, which is what
            # makes the answer re-assertable. It also fires for a press that Qt read as un-ticking:
            # the handler re-asserts the answer either way and `_sync_image_layout_row` then puts the
            # tick back, so the control cannot be left blank by a stray press.
            _rb.clicked.connect(lambda _checked=False, a=_answer: self._on_image_layout_chosen(a))
        self._sync_image_layout_row()

    def _build_acquisition_rounds_section(self, cov_layout):
        """Build the 'Acquisition rounds' group: the per-round "Show" table + "Append Acquisition".

        A well ACCUMULATES rounds: return to the same glued coverslip on a later date and measure NEW,
        previously-unmeasured cells. The table summarises each round (date, cells, total spectra) and
        its "Show" checkbox includes/excludes that round from everything downstream (Explore + Results);
        ``_refresh_rounds_table`` (re)builds it from the live art.

        Sits in the RIGHT panel directly above "3. Fit accuracy & laser spot" (anchored to that group's
        widget, not an index), because appending is a calibration act: it clears the previous mount's
        landmarks and you immediately re-register.

        Append is DISABLED until the well has at least one measured cell — there is no first visit to
        append to otherwise. ``_refresh_round_ui`` owns every enabled state and tooltip from here on;
        the build only has to be deterministic, so it calls it once."""
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import (QGroupBox, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                                    QWidget)

        grp_round = QGroupBox("Acquisition Rounds")
        _l = QVBoxLayout(grp_round)

        # Rounds table: one row per acquisition round — its date, how many cells and how many total
        # point spectra it measured — with a per-round "Show" checkbox. Unchecking a round holds its
        # cells out of EVERYTHING downstream (Explore + Results), the multi-select successor to the old
        # single-round view combo. Header + rows are (re)built by _refresh_rounds_table from the live
        # art, and the whole block is hidden on a well that has no rounds yet.
        self._RT_COLUMNS = (("Round", 54), ("Date", 82), ("Cells", 42),
                            ("Spectra", 54), ("Show", 40))
        _rt_hdr = QWidget(); _rt_hdr_l = QHBoxLayout(_rt_hdr)
        _rt_hdr_l.setContentsMargins(0, 0, 0, 0); _rt_hdr_l.setSpacing(4)
        for _cname, _cw in self._RT_COLUMNS:
            _ch = QLabel(_cname); _ch.setFixedWidth(_cw)
            _ch.setAlignment(Qt.AlignmentFlag.AlignCenter)
            _ch.setStyleSheet("color: gray; font-size: 11px;")
            _rt_hdr_l.addWidget(_ch)
        _rt_hdr_l.addStretch(1)
        self._rounds_hdr = _rt_hdr
        _l.addWidget(_rt_hdr)

        _rounds_table = QWidget(); _rounds_table_l = QVBoxLayout(_rounds_table)
        _rounds_table_l.setContentsMargins(0, 0, 0, 0); _rounds_table_l.setSpacing(2)
        self._rounds_table = _rounds_table
        self._rounds_table_l = _rounds_table_l   # the SAME list-layout _refresh_rounds_table rebuilds
        self._round_checks = {}                  # session_id -> its "Show" QCheckBox (built per refresh)
        _l.addWidget(_rounds_table)

        lbl_round_status = QLabel("")
        self._lbl_round_status = lbl_round_status
        lbl_round_status.setWordWrap(True)
        lbl_round_status.setStyleSheet("color: gray;")
        _l.addWidget(lbl_round_status)

        btn_new_round = QPushButton("Append Acquisition")
        self._btn_new_round = btn_new_round
        btn_new_round.setToolTip(
            "Measure more cells on a well you have already acquired. Asks for the date, then clears "
            "the previous mount's landmarks so you can re-calibrate the re-seated slide.")
        btn_new_round.clicked.connect(self._on_append_acquisition)
        _l.addWidget(btn_new_round)

        # Sit directly ABOVE "3. Fit accuracy & laser spot", because appending is a calibration act: it
        # clears the previous mount's landmarks (section 2) and you immediately re-register (section 3),
        # so the button belongs on that path, not at the bottom of the panel.
        # ANCHORED to grp3's own widget rather than a literal index: this used to be addWidget(), which
        # silently appended it to the END of the panel while the docstring claimed it sat here. An index
        # would drift again the next time a group is inserted; indexOf cannot.
        # Test for None BEFORE calling indexOf: a spacer's widget() is nullptr, so on PyQt5 indexOf(None)
        # MATCHES the trailing stretch and returns its index (PySide6 returns -1) — the fallback would
        # then drop this group at the panel bottom, exactly the bug the anchor was added to prevent.
        _grp3 = getattr(self, "_grp_fit_accuracy", None)
        _anchor = cov_layout.indexOf(_grp3) if _grp3 is not None else -1
        if _anchor >= 0:
            cov_layout.insertWidget(_anchor, grp_round)
        else:                                         # fit-accuracy not built (stub/test) -> after grp2
            cov_layout.insertWidget(min(1, cov_layout.count()), grp_round)
        self._refresh_round_ui()                      # deterministic initial state
        return grp_round

    def _build_full_mosaic_segmentation_section(self, pts_per_cell_spin):
        """Build the 'Segment cells' group (cell-diameter spinner, Segment button, show-outlines toggle, and
        the preview-points checkbox that a later section re-parents into the right-panel Acquisition form).
        Returns the 5 widgets wired/re-parented by later open() sections: (grp_seg, grp_seg_layout,
        chk_show_outlines, chk_preview_pts, btn_segment_mosaic). Extracted VERBATIM from open() (main()-decomp);
        pts_per_cell_spin threaded as a same-named param (the section's inline QtWidgets import is folded into
        the method-top import). Stores the diameter/preview widgets on self for _on_segment_mosaic /
        _update_sample_preview."""
        from qtpy.QtWidgets import (QGroupBox, QVBoxLayout, QWidget, QLabel,
                                    QPushButton, QHBoxLayout, QSpinBox, QCheckBox,
                                    QDoubleSpinBox, QComboBox)
        # ---- Full-mosaic segmentation (independent of calibration) -----------
        grp_seg = QGroupBox("Segment Cells")
        grp_seg_layout = QVBoxLayout(grp_seg)
        # Which Cellpose model. The app ships cellpose-SAM (in-process); cyto3 — measured to segment
        # spindly fibroblasts as whole cells rather than fragments — is a cellpose-3 model that cannot
        # run in the app's interpreter, so it runs in a sidecar process (see cellpose3_env). Default
        # cellpose-SAM, so nothing changes until asked; cyto3 shows a setup hint if the sidecar is absent.
        _seg_model_row = QWidget()
        _seg_model_h = QHBoxLayout(_seg_model_row)
        _seg_model_h.setContentsMargins(0, 0, 0, 0)
        _seg_model_h.addWidget(QLabel("Model:"))
        seg_model_combo = QComboBox()
        self._seg_model_combo = seg_model_combo
        # Nucleus-seeded is the primary method (2026-10-01): one cell per nucleus of a loaded nuclear
        # stain, grown through the bright field's texture. Without a stain loaded, Segment Cells falls
        # back to Cellpose-SAM and says so.
        seg_model_combo.addItem("Nucleus-seeded (needs a nuclear stain)", "nucleus_seeded")
        seg_model_combo.addItem("Cellpose-SAM (in-app)", "cpsam")
        seg_model_combo.addItem("cyto3 (better for spindly cells)", "cyto3")
        seg_model_combo.setToolTip(
            "Cellpose-SAM runs in the app. cyto3 segments elongated cells as whole bodies (not "
            "fragments) but needs a one-time setup: run  python tools/setup_cellpose3_env.py")
        _seg_model_h.addWidget(seg_model_combo, 1)
        grp_seg_layout.addWidget(_seg_model_row)
        # Which channel(s) Cellpose segments on. Default Bright field + Fluorescence (2026-10-01): on the
        # Well A1 40x Hoechst it found 89% of the nuclei against <=38% for bright field alone at any cell
        # size. With no fluorescence loaded the run segments the bright field alone and says so.
        _seg_input_row = QWidget()
        _seg_input_h = QHBoxLayout(_seg_input_row)
        _seg_input_h.setContentsMargins(0, 0, 0, 0)
        _seg_input_h.addWidget(QLabel("Segment on:"))
        seg_input_combo = QComboBox()
        self._seg_input_combo = seg_input_combo
        seg_input_combo.addItem("Bright field", "bf")
        seg_input_combo.addItem("Fluorescence", "fl")
        seg_input_combo.addItem("Bright field + Fluorescence", "both")
        seg_input_combo.setCurrentIndex(seg_input_combo.findData("both"))
        seg_input_combo.setToolTip(
            "Which image Cellpose segments. Bright field + Fluorescence (the default) hands the model "
            "both as one 2-channel image; with a nuclear stain it finds far more cells than bright field "
            "alone. When no fluorescence is loaded, the bright field is segmented on its own. "
            "Fluorescence alone finds cells only where the stain marks them.")
        _seg_input_h.addWidget(seg_input_combo, 1)
        grp_seg_layout.addWidget(_seg_input_row)
        # Which loaded COLOR "Fluorescence" / "Bright field + Fluorescence" segments on (per-color
        # channels, 2026-09-14). Visible only for those two modes; lists the loaded colors. The chosen
        # color's plane is shifted into the bright-field frame by its own alignment offset first.
        _seg_fl_row = QWidget()
        _seg_fl_h = QHBoxLayout(_seg_fl_row)
        _seg_fl_h.setContentsMargins(0, 0, 0, 0)
        self._lbl_seg_fl_channel = QLabel("Fluorescence channel:")   # "Nuclear stain:" for nucleus-seeded
        _seg_fl_h.addWidget(self._lbl_seg_fl_channel)
        seg_fl_channel_combo = QComboBox()
        seg_fl_channel_combo.setObjectName("cmb_seg_fl_channel")
        seg_fl_channel_combo.setToolTip(
            "Which fluorescence color Cellpose segments on. The image is shifted by that color's "
            "horizontal/vertical alignment offset so the cells line up with the bright field.")
        self._seg_fl_channel_combo = seg_fl_channel_combo
        _seg_fl_h.addWidget(seg_fl_channel_combo, 1)
        grp_seg_layout.addWidget(_seg_fl_row)
        # The operator's color is kept apart from the list, which every well swap empties for a moment.
        self._seg_fl_choice = None
        seg_fl_channel_combo.currentIndexChanged.connect(lambda _i: self._on_seg_fl_channel_chosen())
        seg_fl_channel_combo.activated.connect(lambda _i: self._on_seg_fl_channel_chosen())
        seg_input_combo.currentIndexChanged.connect(lambda _i: self._refresh_seg_fl_channel_combo())
        self._refresh_seg_fl_channel_combo()
        _seg_diam_row = QWidget()
        _seg_diam_h = QHBoxLayout(_seg_diam_row)
        _seg_diam_h.setContentsMargins(0, 0, 0, 0)
        _seg_diam_h.addWidget(QLabel("Cell diameter (px, 0=auto):"))
        seg_mosaic_diam = QSpinBox()
        self._seg_mosaic_diam = seg_mosaic_diam   # Phase-B: read by _on_segment_mosaic method
        seg_mosaic_diam.setRange(0, 400); seg_mosaic_diam.setValue(0)  # 0 = auto
        seg_mosaic_diam.setKeyboardTracking(False)
        seg_mosaic_diam.setToolTip(
            "Cellpose's expected cell diameter in PIXELS. 0 = let Cellpose estimate it. This is what the "
            "segmenter actually receives; the µm field below just fills it in using the pixel size.")
        _seg_diam_h.addWidget(seg_mosaic_diam)
        grp_seg_layout.addWidget(_seg_diam_row)

        # The same diameter in PHYSICAL units. A scientist knows their cells are ~15 µm long, not how many
        # pixels that is at this objective — so let them size in µm and derive the pixel diameter from the
        # pixel size (objective / metadata). The two stay in lock-step: editing either updates the other,
        # and a change of objective (new µm/px) keeps the physical size fixed and recomputes the pixels, so
        # a diameter chosen in µm survives switching objectives. The pixel spinner above remains the value
        # segmentation reads; this only drives it. 0 = auto in both.
        _seg_diam_um_row = QWidget()
        _seg_diam_um_h = QHBoxLayout(_seg_diam_um_row)
        _seg_diam_um_h.setContentsMargins(0, 0, 0, 0)
        _seg_diam_um_h.addWidget(QLabel("Cell size (µm, 0=auto):"))
        seg_mosaic_diam_um = QDoubleSpinBox()
        self._seg_mosaic_diam_um = seg_mosaic_diam_um   # Phase-B: synced with _seg_mosaic_diam via px size
        seg_mosaic_diam_um.setRange(0.0, 500.0); seg_mosaic_diam_um.setDecimals(1)
        seg_mosaic_diam_um.setSingleStep(1.0); seg_mosaic_diam_um.setValue(0.0)  # 0 = auto
        seg_mosaic_diam_um.setKeyboardTracking(False)
        seg_mosaic_diam_um.setToolTip(
            "Your cells' typical diameter in micrometres. With the pixel size set (from the objective or "
            "the image metadata), this fills the pixel diameter above. 0 = let Cellpose estimate.")
        _seg_diam_um_h.addWidget(seg_mosaic_diam_um)
        grp_seg_layout.addWidget(_seg_diam_um_row)
        seg_mosaic_diam.valueChanged.connect(self._on_seg_diam_px_changed)
        seg_mosaic_diam_um.valueChanged.connect(self._on_seg_diam_um_changed)
        # A new pixel size (objective picked / metadata read / well diameter entered) re-derives the
        # pixel diameter from the µm anchor (_on_pixel_size_changed_for_diam). _pxsz_spin is built by
        # _build_pipeline_params_section, which open() runs before this.
        if getattr(self, "_pxsz_spin", None) is not None:
            self._pxsz_spin.valueChanged.connect(self._on_pixel_size_changed_for_diam)

        # Cellpose's two recall levers, previously not reachable at all — the app passed only the
        # diameter. Both DEFAULT TO CELLPOSE'S OWN defaults, so segmentation is unchanged until
        # deliberately tuned; they are passed explicitly rather than omitted so a session records what
        # was actually used. scripts/tune_segmentation.py measures their effect on a real image.
        _seg_flow_row = QWidget()
        _seg_flow_h = QHBoxLayout(_seg_flow_row)
        _seg_flow_h.setContentsMargins(0, 0, 0, 0)
        _seg_flow_h.addWidget(QLabel("Shape tolerance (flow):"))
        seg_flow_thr = QDoubleSpinBox()
        self._seg_flow_thr = seg_flow_thr
        seg_flow_thr.setRange(0.0, 3.0); seg_flow_thr.setSingleStep(0.1); seg_flow_thr.setDecimals(2)
        seg_flow_thr.setValue(0.4)                 # Cellpose default
        seg_flow_thr.setKeyboardTracking(False)
        seg_flow_thr.setToolTip(
            "How irregular a shape Cellpose will accept as a cell. Cellpose default 0.4. RAISE it "
            "(0.6-0.8) to keep long, thin, awkwardly-shaped cells that are otherwise rejected — "
            "relevant for spindly fibroblasts. Lower it to be stricter.")
        _seg_flow_h.addWidget(seg_flow_thr)
        grp_seg_layout.addWidget(_seg_flow_row)

        _seg_prob_row = QWidget()
        _seg_prob_h = QHBoxLayout(_seg_prob_row)
        _seg_prob_h.setContentsMargins(0, 0, 0, 0)
        _seg_prob_h.addWidget(QLabel("Detection threshold:"))
        seg_prob_thr = QDoubleSpinBox()
        self._seg_prob_thr = seg_prob_thr
        seg_prob_thr.setRange(-6.0, 6.0); seg_prob_thr.setSingleStep(0.5); seg_prob_thr.setDecimals(2)
        seg_prob_thr.setValue(0.0)                 # Cellpose default
        seg_prob_thr.setKeyboardTracking(False)
        seg_prob_thr.setToolTip(
            "How confident Cellpose must be before calling something a cell. Cellpose default 0.0. "
            "LOWER it (-1, -2) to recover faint cells that are being missed; raise it to reject "
            "debris. Check the result: a lower value finds more objects, and not all of them are cells.")
        _seg_prob_h.addWidget(seg_prob_thr)
        grp_seg_layout.addWidget(_seg_prob_row)

        # CLAHE bright-field contrast enhancement, for SEGMENTATION ONLY. Some acquisitions carry the
        # cells at very low contrast (faint spindly fibroblasts on a bright, flat field) and Cellpose
        # misses most of them; equalising local contrast before it runs recovers them (measured on a
        # real slide: 43 -> ~1100 cells). Off by default, so nothing changes until asked. The display
        # and every measurement always use the RAW image — this copy only feeds the segmenter.
        _seg_clahe_row = QWidget()
        _seg_clahe_h = QHBoxLayout(_seg_clahe_row)
        _seg_clahe_h.setContentsMargins(0, 0, 0, 0)
        chk_seg_clahe = QCheckBox("Enhance Contrast (CLAHE)")
        self._chk_seg_clahe = chk_seg_clahe
        chk_seg_clahe.setToolTip(
            "Locally boost bright-field contrast before segmenting, so faint cells are found. "
            "SEGMENTATION ONLY — the display and every measurement still use the raw image, so no "
            "intensity is changed. Turn it on when the cells are faint and Cellpose is missing most.")
        _seg_clahe_h.addWidget(chk_seg_clahe)
        _seg_clahe_h.addWidget(QLabel("Strength:"))
        seg_clahe_clip = QDoubleSpinBox()
        self._seg_clahe_clip = seg_clahe_clip
        seg_clahe_clip.setRange(0.005, 0.2)
        seg_clahe_clip.setSingleStep(0.01)
        seg_clahe_clip.setDecimals(3)
        seg_clahe_clip.setValue(0.03)
        seg_clahe_clip.setKeyboardTracking(False)
        seg_clahe_clip.setToolTip(
            "How hard to push the contrast. Higher lifts fainter cells but also amplifies noise; "
            "0.03 is a good starting point.")
        _seg_clahe_h.addWidget(seg_clahe_clip)
        grp_seg_layout.addWidget(_seg_clahe_row)

        # Per-coverslip segmentation. When the slide's coverslip regions are drawn, hand Cellpose one
        # coverslip's crop at a time instead of the whole slide, so its block seams and its
        # per-block contrast normalisation are bounded by a single coverslip rather than crossing the
        # dark gaps between them. Off by default on a coverslip slide (the whole-slide pass is the norm
        # there); on a slide of circular wells it reads "Segment each well separately" and is ticked by
        # default, once per image (spec §3.2). Enabled only once regions exist — kept in sync by
        # _refresh_slide_regions_summary, with the initial state set here because this section is built
        # AFTER the Slide Regions panel — and _on_segment_mosaic checks again before it runs. (This
        # comment used to claim the gating existed when it did not: ticking it with no regions let
        # Segment Cells abort with only a line in the status box.) Its label and tooltip belong to
        # _sync_seg_by_region_enabled, which re-states both on every change to the regions.
        chk_seg_by_region = QCheckBox("Segment each coverslip separately")
        self._chk_seg_by_region = chk_seg_by_region
        grp_seg_layout.addWidget(chk_seg_by_region)
        # "Apply to": one well, or every well (Herb, 2026-09-21: "an easy way to find more cells on a per well
        # basis"). One choice, then the buttons below as always; listed and shown by _sync_seg_scope_combo,
        # which every change to the wells runs, so it is built before the first sync reaches it.
        _seg_scope_row = QWidget()
        _seg_scope_h = QHBoxLayout(_seg_scope_row)
        _seg_scope_h.setContentsMargins(0, 0, 0, 0)
        _seg_scope_h.addWidget(QLabel("Apply to:"))
        seg_scope_combo = QComboBox()
        seg_scope_combo.setObjectName("cmb_seg_scope")
        seg_scope_combo.addItem("All wells", "")
        from raman.targeting.targeting_segmentation import SCOPE_TOOLTIP
        seg_scope_combo.setToolTip(SCOPE_TOOLTIP)
        seg_scope_combo.wheelEvent = lambda e: e.ignore()     # no accidental scroll onto another well
        seg_scope_combo.currentIndexChanged.connect(self._on_seg_scope_chosen)
        self._seg_scope_combo = seg_scope_combo
        self._seg_scope_row = _seg_scope_row
        _seg_scope_h.addWidget(seg_scope_combo, 1)
        grp_seg_layout.addWidget(_seg_scope_row)
        self._sync_seg_by_region_enabled()
        self._sync_seg_scope_combo()

        btn_segment_mosaic = QPushButton("Segment Cells")
        self._btn_segment_mosaic = btn_segment_mosaic   # stored so _refresh_segment_lock can disable it (P1-1)
        btn_segment_mosaic.setToolTip(
            "Find the cells, with the Model chosen below (nucleus-seeded by default: one cell per nucleus "
            "of the nuclear stain, inside the well). Places the well first if none is placed. Does NOT "
            "need the stage calibration — do that after, then export targets.")
        # FIRST in its group, above the Model dropdown (Herb, 2026-10-16): the press is what the group is
        # for, and the model has a default that is right for his data. Its reason line goes with it.
        grp_seg_layout.insertWidget(0, btn_segment_mosaic)
        # Why a press did not start a run, in red under the button (2026-10-02) — hidden until then.
        lbl_seg_reason = QLabel("")
        lbl_seg_reason.setObjectName("lbl_seg_reason")
        lbl_seg_reason.setWordWrap(True)
        lbl_seg_reason.setStyleSheet("color: #b00; font-size: 11px;")
        lbl_seg_reason.setVisible(False)
        self._lbl_seg_reason = lbl_seg_reason
        grp_seg_layout.insertWidget(1, lbl_seg_reason)

        # The plain-language front door to the two knobs above. "Shape tolerance" and "Detection
        # threshold" are Cellpose's names for real quantities, but nothing about them tells an operator
        # which way to move them or how far — so this walks a defined ladder instead, one rung a press.
        btn_find_more = QPushButton("Find More Cells")
        self._btn_find_more_cells = btn_find_more
        btn_find_more.setToolTip(
            "Make the detector more sensitive and segment again. Press repeatedly to keep going. "
            "Each press finds more cells — and eventually more debris, so check the result rather "
            "than assuming a bigger number is better.")
        btn_find_more.clicked.connect(self._on_find_more_cells)
        grp_seg_layout.addWidget(btn_find_more)

        # The undo. The rungs do not cost the same — past the measured cliff one press roughly
        # quintuples the fraction of sub-100 px objects — so overshooting is easy, and coming back
        # should cost one press rather than looking up two numbers.
        btn_find_fewer = QPushButton("Find Fewer Cells")
        self._btn_find_fewer_cells = btn_find_fewer
        btn_find_fewer.setToolTip(
            "Step the detector one rung LESS sensitive and segment again — the exact reverse of "
            "Find More Cells. Stops at Cellpose's own default.")
        btn_find_fewer.clicked.connect(self._on_find_fewer_cells)
        grp_seg_layout.addWidget(btn_find_fewer)

        lbl_sensitivity = QLabel("Sensitivity: Cellpose default")
        self._lbl_sensitivity = lbl_sensitivity
        lbl_sensitivity.setWordWrap(True)
        lbl_sensitivity.setStyleSheet("color: gray; font-size: 11px;")
        grp_seg_layout.addWidget(lbl_sensitivity)
        # Hand-editing either knob makes the ladder position meaningless, so the label stops claiming
        # one rather than showing a rung the settings no longer match.
        seg_flow_thr.valueChanged.connect(lambda *_a: self._refresh_sensitivity_label())
        seg_prob_thr.valueChanged.connect(lambda *_a: self._refresh_sensitivity_label())
        # Switching the model resets these knobs to that model's defaults. Connected HERE, after the flow/
        # cellprob/diameter widgets exist, so the handler can touch them — and after the combo was
        # populated above, so building the combo does not fire a spurious reset.
        self._seg_model_combo.currentIndexChanged.connect(self._on_seg_model_changed)
        # Cellpose's own settings are shown only when Cellpose is the model (Herb, 2026-10-02): nucleus-
        # seeded takes none of them, and a box that changes nothing is a box to wonder about.
        self._seg_input_row = _seg_input_row
        self._cellpose_only_widgets = [_seg_diam_row, _seg_diam_um_row, _seg_flow_row, _seg_prob_row,
                                       _seg_clahe_row, chk_seg_by_region, btn_find_more, btn_find_fewer,
                                       lbl_sensitivity]
        self._seg_model_combo.currentIndexChanged.connect(lambda *_a: self._sync_seg_model_controls())
        self._sync_seg_model_controls()

        chk_show_outlines = QCheckBox("Show cell outlines")
        chk_show_outlines.setChecked(True)
        chk_show_outlines.setToolTip(
            "Draw the yellow Cellpose cell boundaries over the image "
            "(green dots mark the centroids).")
        chk_show_outlines.toggled.connect(self._toggle_outlines)
        grp_seg_layout.addWidget(chk_show_outlines)
        self._toggle_outlines(chk_show_outlines.isChecked())  # deterministic initial state

        # Toggle showing the per-cell sample points on the BF overlay (cyan dots =
        # exactly what the export places). Created here (next to
        # _update_sample_preview) but ADDED to the right-panel Acquisition form,
        # directly under the Points/cell spinner (see that section).
        chk_preview_pts = QCheckBox("Preview points per cell")
        self._chk_preview_pts = chk_preview_pts   # Phase-B: read by the _update_sample_preview method
        chk_preview_pts.setToolTip(
            "Show the Raman sample points that WILL be exported: for the banded / "
            "gated cells once bands are computed, else every included cell. "
            "Recomputes when you change Points/cell or bands. Off = hidden.\n\n"
            "With a nucleus layer (the A–G rules) each point is coloured by its LETTER — "
            "A at the nucleus through G at the far end, as the key under the box shows — "
            "outlined in its FL gate's colour once bands are computed; a point that fails "
            "the QC is drawn only when “Include Points That Fail QC” is ticked, as an X. "
            "Without one (the older spread layout) points are coloured by FL gate, else cyan.")

        chk_preview_pts.toggled.connect(self._update_sample_preview)

        pts_per_cell_spin.valueChanged.connect(self._on_ppc_changed)
        return grp_seg, grp_seg_layout, chk_show_outlines, chk_preview_pts, btn_segment_mosaic

    def _build_remove_debris_section(self, left_layout, anchor=None):
        """Build the "Remove Debris" group (design spec section 3.3): the two buttons that reach the
        debris rule, and the progress bar this group OWNS.

        The rule itself shipped on 2026-09-18 and has been re-derivable, auditable and reversible ever
        since — but nothing in the interface reached either handler, so it could not be run at all: the
        operator's cell counts kept their junk and the Experiment window's "Debris removed" column read
        0 for every well. Two buttons are what was missing.

        The thresholds the rule is steered by (minimum area, darkness) are deliberately NOT exposed
        here. They are the numbers the rule was validated on against blind-labelled objects, the stored
        policy record already carries them so a verdict re-derives rather than being silently
        re-labelled, and an operator who edits them is running an unvalidated rule. The buttons are what
        Herb is blocked on; knobs can follow when there is evidence for a second setting.

        Anchored to the Segment Cells group with insertWidget, never appended. The left column ends in a
        trailing stretch (``open`` adds one after the status box), and a bare ``addWidget()`` lands
        BEHIND that stretch and strands the panel at the very bottom of the scroll — which is exactly
        how the Slide Wells panel went missing (notebook 2026-09-07, "The multi-coverslip Slide Regions
        panel was rendering below the fold"). NEVER pass a None anchor to ``indexOf``: a spacer's
        ``widget()`` is nullptr, so on PyQt5 ``None`` MATCHES the trailing stretch and returns its index,
        re-creating the very bug this guards against. Test for None first, as the Slide Wells builder
        does.
        """
        from qtpy.QtWidgets import (QCheckBox, QGroupBox, QLabel, QProgressBar, QPushButton,
                                    QVBoxLayout)
        grp = QGroupBox("Remove Debris")
        grp.setToolTip(
            "Remove the objects the segmentation found that are not cells — crumbs, wall marks and "
            "debris — using the rule validated on blind-labelled objects from this slide.")
        v = QVBoxLayout(grp)

        # THE ONE ARM WHOSE COST IS NOT KNOWN, and the only control in this group. FIRST in
        # the group, because it is an option for the press below it and because the reason line
        # must stay directly under the buttons — which is the whole point of that line, and what
        # `test_the_reason_line_sits_between_the_buttons_and_the_bar` pins. Everything else the
        # rule is steered by stays unexposed for the reason above — but this is not a threshold knob, it is
        # a whole half of the bright arm whose cutoff has NO out-of-sample evidence. Measured on Herb's own
        # B5 capture, a 10% longer exposure puts four of his seventeen adjudicated real cells over it
        # (debris_filter.REMOVE_SATURATED_DEFAULT carries the sweep), and the 88 blind double-labelled
        # cells cannot speak for it at all because a 10x exposure clips nothing. So it ships OFF and the
        # operator turns it on deliberately, told what it costs — the inverse of "knobs can follow when
        # there is evidence for a second setting": the control exists BECAUSE the evidence is missing.
        #
        # Not saved in _state: it is a choice about one press, like the press itself, and the setting that
        # judged each verdict is recorded in that verdict's own policy record (`remove_saturated`), which
        # is where a re-derivation reads it from. Nothing else needs to remember it.
        chk_sat = QCheckBox("Also Remove Objects The Camera Clipped")
        chk_sat.setChecked(False)
        chk_sat.setToolTip(
            "Off by default, and off is the tested setting. With this on, an object of which 32% or more "
            "sits exactly on the sensor's ceiling is removed as well. It catches more real debris on a "
            "40x well — 20 of 33 hand-labelled debris objects instead of 6 — but its cutoff was measured "
            "at ONE exposure, and at a 10% longer exposure it removed 4 of 17 hand-labelled real CELLS. "
            "Turn it on only if you can see that it is taking debris, and check what it removed.")
        self._chk_debris_saturated = chk_sat
        v.addWidget(chk_sat)

        btn_remove = QPushButton("Remove Debris")
        btn_remove.setToolTip(
            "Judge every detection on this image and exclude the ones the rule calls debris. Takes "
            "minutes on a whole slide, and runs in the background — the bar below shows how far it "
            "has got. An excluded object's Raman is dropped from the point list and from every "
            "statistic, and every exclusion is written to exclusions_log.csv.")
        btn_remove.clicked.connect(self._on_remove_debris)
        self._btn_remove_debris = btn_remove
        v.addWidget(btn_remove)

        btn_restore = QPushButton("Restore Debris Exclusions")
        btn_restore.setToolTip(
            "Undo every exclusion this rule made, and only those: a cell you excluded by hand, or that "
            "a region polygon keeps out, is left exactly as it is. Press this before running the rule "
            "again, because a verdict already on record is never re-judged.")
        btn_restore.clicked.connect(self._on_restore_debris)
        self._btn_restore_debris = btn_restore
        v.addWidget(btn_restore)

        # WHY THE LAST PRESS DID NOTHING, where the operator is looking. Herb pressed Remove Debris on a
        # freshly segmented 40x well and got a progress bar sitting at 0 %: the press had been REFUSED
        # (his bright field carries no pixel size, so the rule's µm² cutoff cannot be turned into pixels)
        # and the only place that said so was the status box at the other end of a scrolling column, which
        # he was not watching. A refusal and a hung pass were the same thing on screen. This line is the
        # group's own answer to "I pressed it and nothing happened", next to the button that was pressed.
        # Word-wrapped because every one of those sentences names the control that fixes it.
        lbl_why = QLabel("")
        lbl_why.setObjectName("debris_reason")
        lbl_why.setWordWrap(True)
        lbl_why.setVisible(False)                # nothing has been refused yet
        self._lbl_debris_why = lbl_why
        v.addWidget(lbl_why)

        # This group's OWN progress surface. A whole-slide pass is 73 s of numpy (notebook 2026-09-20,
        # "The debris rule now runs over every detection of a slide") and used to show nothing at all.
        # Its own bar, not the window's one cached dialogs.Busy: that indicator is SHARED, and a
        # bright-field decode of a multi-gigabyte image may be its current owner — driving it from here
        # is what the 2026-09-20 revert took back out.
        bar = QProgressBar()
        bar.setObjectName("debris_progress")
        bar.setRange(0, 100)
        bar.setVisible(False)               # nothing is running yet
        self._debris_progress = bar
        v.addWidget(bar)

        _anchor = left_layout.indexOf(anchor) if anchor is not None else -1
        if _anchor >= 0:
            left_layout.insertWidget(_anchor + 1, grp)
        else:                       # no anchor: land before the trailing stretch, never after it
            _stretch = next((i for i in range(left_layout.count())
                             if left_layout.itemAt(i).spacerItem() is not None), left_layout.count())
            left_layout.insertWidget(_stretch, grp)
        self._grp_remove_debris = grp

    def _set_debris_progress(self, frac):
        """Show this group's progress bar at ``frac`` (0..1); ``None`` means idle, so put it away.

        The one surface ``GatingMixin._on_remove_debris`` reports through, which is why it lives here
        and not there: the panel owns the widget, the handler owns the run. A missing bar is a no-op
        rather than an AttributeError — the handler is also driven headlessly by the gui_flows harness
        and by unit tests, and a raise on the final callback would lose a finished 73 s pass.

        The fraction is CLAMPED. ``classify_cells`` promises ~100 calls ending at 1.0, but a driver that
        over- or under-counted its objects would otherwise hand QProgressBar a value outside its range,
        which Qt draws as an empty bar mid-run.
        """
        bar = getattr(self, "_debris_progress", None)
        if bar is None:
            return
        if frac is None:
            bar.setVisible(False)
            return
        bar.setVisible(True)
        bar.setValue(max(0, min(100, int(round(100.0 * float(frac))))))

    def _set_debris_reason(self, text, color=None):
        """Say BESIDE THE BUTTON why the last Remove Debris press did nothing; ``None``/``""`` = idle.

        The reason surface ``GatingMixin`` reports through, a sibling of :meth:`_set_debris_progress` and
        here for the same reason: the panel owns the widget, the handler owns the run. It exists because a
        refused press and a hung pass were indistinguishable — the bar stayed up at 0 % and the sentence
        went only to the status box, which is metres of scroll away from the button (measured on Herb's
        own 40x well, 2026-09-28: the bar was still at 0 % sixty seconds after a refusal whose worker had
        never started).

        An empty sentence puts the line AWAY rather than leaving a blank gap under the buttons, so the
        group looks idle when it is. The colour is the one the same sentence is logged in, so a refusal
        reads as a refusal and a discarded pass as a caution; ``None`` falls back to grey rather than
        asserting a severity the caller did not state.

        A missing label is a no-op, not an AttributeError: this handler is also driven headlessly by the
        gui_flows harness and by unit tests, where no panel was ever built."""
        lbl = getattr(self, "_lbl_debris_why", None)
        if lbl is None:
            return
        said = "" if text is None else str(text).strip()
        lbl.setStyleSheet(f"color: {color or 'gray'}; font-size: 11px;")
        lbl.setText(said)
        lbl.setVisible(bool(said))

    def _build_nucleus_segmentation_section(self, left_layout, _targeting_shared):
        """Build the 'Segment nuclei (brightfield, aiSEGcell)' group: the segment button (disabled with an
        install hint if aiSEGcell is missing), the overlay + nuclear/cytoplasm-points toggles, a status label,
        the exclude-cells-with-no-nucleus button, and the one-time QObject signal class for the background
        nucleus worker. Returns the two display toggles read later by session/display restore:
        (chk_show_nuclei, chk_show_nuc_points). Extracted VERBATIM from open() (main()-decomp);
        left_layout/_targeting_shared threaded as same-named params (the section's inline nucleus_seg + QtCore
        imports travel with it). Stores status/button/signal-class on self for _on_segment_nuclei."""
        from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QPushButton, QCheckBox, QLabel
        # ---- Nucleus segmentation (brightfield, aiSEGcell) --------------------
        from raman.imaging import nucleus_seg as _nuc
        # "Nuclei" since 2026-10-16. Segment Cells with the Nucleus-seeded model (the default) segments the
        # nuclei FROM THE NUCLEAR STAIN and fills this layer itself (_install_seeded_nuclei), and Herb
        # always has a nuclear counterstain now. The aiSEGcell button segmented from the BRIGHTFIELD only,
        # was measured worse than a blind disc twice (July, and 2026-09-29 at 40x), and wrote the layer
        # outright — so pressed after Segment Cells it REPLACED the stain's nuclei with worse ones. It is
        # built and hidden rather than deleted, so an old session's path through it still runs. The
        # overlay toggles and Exclude Cells With No Nucleus act on the layer, whoever filled it, and stay.
        grp_nuc = QGroupBox("Nuclei")
        grp_nuc_layout = QVBoxLayout(grp_nuc)
        btn_segment_nuclei = QPushButton("Segment Nuclei")
        btn_segment_nuclei.setVisible(False)
        btn_segment_nuclei.setToolTip(
            "Detect cell nuclei from the loaded Bright Field image using the "
            "aiSEGcell nucleus model (no DAPI needed). Runs tiled on a "
            "background thread; the first run downloads a ~158 MB model.")
        grp_nuc_layout.addWidget(btn_segment_nuclei)
        chk_show_nuclei = QCheckBox("Show nuclei overlay")
        chk_show_nuclei.setChecked(True)
        chk_show_nuclei.setToolTip("Draw the magenta nucleus overlay over the "
                                   "Bright Field image.")

        chk_show_nuclei.toggled.connect(self._toggle_nuclei)
        grp_nuc_layout.addWidget(chk_show_nuclei)
        chk_show_nuc_points = QCheckBox("Show nuclear/cytoplasm points")
        chk_show_nuc_points.setChecked(True)
        chk_show_nuc_points.setToolTip(
            "After running Ask → 'Nuclear vs cytoplasm', overlay each acquired "
            "point colored by region (magenta = nuclear, cyan = cytoplasm).")
        grp_nuc_layout.addWidget(chk_show_nuc_points)
        _nuc_status = QLabel("")
        self._nuc_status = _nuc_status   # Phase-B: read by the _on_segment_nuclei method
        _nuc_status.setWordWrap(True)
        _nuc_status.setStyleSheet("color: gray;")
        grp_nuc_layout.addWidget(_nuc_status)
        _btn_excl_nonuc = QPushButton("Exclude Cells With No Nucleus")
        self._btn_excl_nonuc = _btn_excl_nonuc   # Phase-B: read by the _on_segment_nuclei method
        _btn_excl_nonuc.setEnabled(False)
        _btn_excl_nonuc.setToolTip(
            "Mark every cell where no nucleus was found (even after the relaxed "
            "retry) as excluded, so they drop out before imaging.")

        _btn_excl_nonuc.clicked.connect(self._on_exclude_no_nucleus)
        grp_nuc_layout.addWidget(_btn_excl_nonuc)

        # Optional dependency gate: no aiSEGcell -> disabled button + install hint.
        if not _nuc.aisegcell_available():
            btn_segment_nuclei.setEnabled(False)            # hidden anyway; no install hint to show

        left_layout.addWidget(grp_nuc)

        # Nucleus segmentation runs via qt_worker.run_task(on_progress=) (see _on_segment_nuclei) —
        # no bespoke signals class needed.
        btn_segment_nuclei.clicked.connect(self._on_segment_nuclei)

        chk_show_nuc_points.toggled.connect(lambda *_a: self._refresh_nucleus_points())
        _targeting_shared["show_nucleus_points"] = self._refresh_nucleus_points
        return chk_show_nuclei, chk_show_nuc_points

    def _build_gate_polygon_items(self, _pg_setup, plot):
        """Build the gate-polygon overlay items: the committed FL-debris exclusion (red) + include (green)
        polygon curves, the shared in-progress draw line/dots + vertex buffer, and the 4-corner ROI
        polygon-outline (guarded by try/except so a pyqtgraph quirk can't break the window). Extracted
        VERBATIM from open() (Track B / B1.11); _pg_setup/plot threaded as same-named params (no in-method imports)."""
        # FL-debris exclusion polygons: committed ones stay visible (red); the
        # in-progress one being drawn (orange) with its vertex dots.
        _region_polys_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((220, 50, 50), width=2), connect='finite')
        self._region_polys_item = _region_polys_item   # Phase-B: read by the gates/overlay-restore methods
        _region_polys_item.setZValue(7)
        plot.addItem(_region_polys_item)
        # Include ("keep only these areas") polygons — committed ones stay green.
        # Shares the in-progress draw items (_region_draw_*) with the exclude
        # tool since only one draw mode is active at a time.
        _include_polys_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((40, 180, 60), width=2), connect='finite')
        self._include_polys_item = _include_polys_item   # Phase-B: read by the gates/overlay-restore methods
        _include_polys_item.setZValue(7)
        plot.addItem(_include_polys_item)
        _region_draw_line = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 140, 0), width=2))
        _region_draw_line.setZValue(8)
        plot.addItem(_region_draw_line)
        self._region_draw_line = _region_draw_line   # Phase-B: read by _redraw_region_inprog method
        _region_draw_dots = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(255, 140, 0), size=8, pxMode=True)
        _region_draw_dots.setZValue(8)
        plot.addItem(_region_draw_dots)
        self._region_draw_dots = _region_draw_dots   # Phase-B: read by _redraw_region_inprog method
        _region_inprog = {"verts": []}
        self._region_inprog = _region_inprog   # Phase-B: shared in-progress polygon buffer (mutate-in-place)
        # The accuracy-limit outline: the disc around the landmarks' centroid inside which a target is expected to
        # land within the limit (core.landmarks.AccuracyRegion), drawn by _redraw_accuracy_limit and shown or
        # hidden by Show Accuracy Limit. Amber and dashed (Herb, 2026-10-21): drawn in solid red it was taken for
        # the error circle, beside the red well circle, landmark dots and untargeted-cell fill. Wrapped in
        # try/except so a pyqtgraph version quirk creating the curve item doesn't break the whole window — we'd
        # just lose the outline, the rest still works.
        try:
            from qtpy.QtCore import Qt as _QtOutline
            _polygon_item = _pg_setup.PlotCurveItem(
                pen=_pg_setup.mkPen(ACCURACY_LIMIT_COLOUR, width=2, style=_QtOutline.PenStyle.DashLine),
            )
            plot.addItem(_polygon_item)
            _polygon_item.setZValue(8)   # above _bf_detail (z=1) when zoomed in
        except Exception as _exc:
            _logger.debug(f"[Targeting Setup] WARNING: polygon-outline item failed to "
                  f"create ({_exc}). Will proceed without it.")
            _polygon_item = None
        self._polygon_item = _polygon_item   # Phase-B: bound in BOTH try/except branches (item or None), so always defined

    def _build_mosaic_status_overlay_items(self, _pg_setup, plot):
        """Build the segmented-cell mosaic status overlays (centroid dots, per-cell sample-point preview,
        nuclear/cytoplasm point labels, auto + manual cell outlines, selected-cell highlight, and the
        excluded [purple] / region-excluded [grey] dot+outline items), add them to the plot, and expose them
        on self for the _show_mosaic_cells / _on_segment_mosaic methods. Extracted VERBATIM from open()
        (Track B / B1.10); _pg_setup/plot threaded as same-named params (no in-method imports)."""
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
        self._nucleus_points_item = _nucleus_points_item   # Phase-B: read by the nucleus-overlay methods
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
        # Flagged cells (nucleus-seeded, 2026-10-02: a nucleus that does not look like one ordinary nucleus —
        # hook / worm / triangle cells, saturated stain, an ambiguous core) render ORANGE. They are INCLUDED
        # like any other cell (Herb: "They can be flagged but should be included"); the colour only says
        # "look at this one".
        _mosaic_flagged_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 140, 0), width=1), connect='finite')
        _mosaic_flagged_outlines_item.setZValue(5)
        plot.addItem(_mosaic_flagged_outlines_item)
        # Selected-cell highlight (white, thick) for the Edit-cells mode.
        _cell_sel_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen((255, 255, 255), width=3))
        _cell_sel_item.setZValue(9)
        plot.addItem(_cell_sel_item)
        self._cell_sel_item = _cell_sel_item   # Phase-B: read by _draw_cell_selection method
        # Excluded cells (artifacts the user clicked to remove) render PURPLE —
        # dot + outline — so they're clearly marked and reversible; they are
        # omitted from the WITec point list. Same z-levels as the included items.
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
        _mosaic_region_dots_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(*_REGION_GREY, 220),
            size=6, symbol='o', pxMode=True)
        _mosaic_region_dots_item.setZValue(6)
        plot.addItem(_mosaic_region_dots_item)
        _mosaic_region_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen(_REGION_GREY, width=1), connect='finite')
        _mosaic_region_outlines_item.setZValue(5)
        plot.addItem(_mosaic_region_outlines_item)
        # Cells measured in an EARLIER round render STEEL BLUE — this coverslip's completed work, which
        # a new round can never re-target. Deliberately not _REGION_GREY: they are not excluded
        # artifacts, and conflating the two would hide whether a round has candidates left.
        _mosaic_measured_dots_item = _pg_setup.ScatterPlotItem(
            pen=None, brush=_pg_setup.mkBrush(*_MEASURED_ROUND_STEEL, 200),
            size=6, symbol='o', pxMode=True)
        _mosaic_measured_dots_item.setZValue(6)
        plot.addItem(_mosaic_measured_dots_item)
        _mosaic_measured_outlines_item = _pg_setup.PlotCurveItem(
            pen=_pg_setup.mkPen(_MEASURED_ROUND_STEEL, width=1), connect='finite')
        _mosaic_measured_outlines_item.setZValue(5)
        plot.addItem(_mosaic_measured_outlines_item)
        self._mosaic_measured_dots_item = _mosaic_measured_dots_item
        self._mosaic_measured_outlines_item = _mosaic_measured_outlines_item
        # Phase-B: expose the mosaic overlay items so the _show_mosaic_cells / _on_segment_mosaic
        # methods can reach them (locals kept for the many closures still using them).
        self._mosaic_cells_item = _mosaic_cells_item
        self._sample_pts_item = _sample_pts_item
        self._mosaic_outlines_item = _mosaic_outlines_item
        self._mosaic_manual_outlines_item = _mosaic_manual_outlines_item
        self._mosaic_flagged_outlines_item = _mosaic_flagged_outlines_item
        self._mosaic_excl_dots_item = _mosaic_excl_dots_item
        self._mosaic_excl_outlines_item = _mosaic_excl_outlines_item
        self._mosaic_region_dots_item = _mosaic_region_dots_item
        self._mosaic_region_outlines_item = _mosaic_region_outlines_item

    def _build_bf_display_items(self, _pg_setup, plot):
        """Build the brightfield display items: the base ImageItem (overview / autoDownsample default), the
        whole-slide full-resolution detail-overlay ImageItem (native pixels for the visible region on zoom),
        and the LOD detail-region tracker dict, and add them to the plot. Extracted VERBATIM from open()
        (Track B / B1.9); _pg_setup/plot threaded as same-named params (no in-method imports)."""
        # Big mosaics are shown as a small precomputed overview (see _read_bf_arrays),
        # mapped onto the full-res coordinate box, with full-res detail composited
        # on zoom-in (_lod_update_single). autoDownsample here is only a safe
        # default before the first load. Display only — the full-res array in
        # _state["bf_img"] still drives segmentation/analysis.
        _bf_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=True)
        self._bf_item = _bf_item   # Phase-B: read by the _lod_update methods
        plot.addItem(_bf_item)
        # Whole-slide detail overlay: when a stitched mosaic is loaded, the base
        # _bf_item shows the downsampled overview; this item shows full-resolution
        # pixels for the currently-visible region (loaded on zoom from the tiles),
        # so zooming in reveals native 20x detail without holding the whole
        # gigapixel mosaic in memory. Sits just above the overview.
        _bf_detail = _pg_setup.ImageItem(axisOrder='row-major')
        self._bf_detail = _bf_detail   # Phase-B: read by the _lod_update methods
        _bf_detail.setZValue(1)
        plot.addItem(_bf_detail)
        # Full-res region currently loaded into _bf_detail (x0,y0,x1,y1 in full-res
        # px), or None. Lets the LOD updater skip a re-crop while the viewport is
        # still inside the loaded native-pixel region — keeps short pans sharp.
        _lod_detail_region = {"box": None}
        self._lod_detail_region = _lod_detail_region   # Phase-B: the SAME dict the LOD methods mutate in place (never rebound), so the seam holds

    def _build_fl_image_items(self, _pg_setup, plot):
        """One overview + one full-resolution zoom-detail ImageItem PER COLOR (Blue, Green, Red), added
        to the plot. Each color is its own pair, so its LUT, levels, offset and visibility never touch
        another color's.

        Default SourceOver compositing with the intensity-alpha LUT (dark → transparent so the bright
        field shows through, bright → the color); additive modes are not used because they wash out on
        the white plot background and on a bright bright field. Stacked Blue (bottom) → Green → Red at
        fractional Z inside the fluorescence band: overviews 2.0 / 2.1 / 2.2, details 3.0 / 3.1 / 3.2 —
        above the bright-field detail (1), below the band overlay (4) and the cell outlines (5). Where
        two stains overlap, the upper color occludes the lower; the per-color toggles are the remedy.
        A color's overview is hidden while its detail covers the view, so its two semi-transparent
        layers never stack. Display only — the full-res planes drive readouts and gating.

        Built here rather than inline in open(), which sits close to the function-length ceiling."""
        from raman.imaging import fl_slots as _fls
        self._fl_items = {}
        self._fl_details = {}
        for _slot in _fls.SLOTS:
            _k = int(_slot.cid)
            _lut = self._fl_lut(_slot.key)
            _ov = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=True)
            _ov.setZValue(2.0 + 0.1 * _k)
            _det = _pg_setup.ImageItem(axisOrder='row-major')
            _det.setZValue(3.0 + 0.1 * _k)
            for _it in (_ov, _det):
                _it.setVisible(False)
                _it.setLookupTable(_lut)
                _it.setOpacity(default_opacity("fl" + _slot.cid) / 100.0)   # the color's Opacity default
                plot.addItem(_it)
            self._fl_items[_slot.cid] = _ov
            self._fl_details[_slot.cid] = _det

    def _build_target_dot_and_error_items(self, _pg_setup, plot):
        """Build the acquisition target/blank scatter overlays (yellow zoom-scaled cell dots + orange
        zoom-scaled blank squares + the screen-px timeseries-blank squares) and the draggable targeting-
        error circle, then add them to the plot. Extracted VERBATIM from open() (Track B / B1.8); _pg_setup
        /plot threaded as same-named params (no in-method imports — uses _pg_setup + module-level _logger)."""
        # pxMode=False → `size` is in DATA units (image pixels). This is just
        # the initial size; the _update_dot_sizes() method recomputes it on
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
        self._cells_item = _cells_item   # Phase-B: read by _update_dot_sizes
        _blanks_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0),  # orange
            size=_TARGET_DOT_PX, symbol='s', pxMode=False,   # square = blank
        )
        plot.addItem(_blanks_item)
        _blanks_item.setZValue(6)    # above _bf_detail (z=1) when zoomed in
        self._blanks_item = _blanks_item   # Phase-B: read by _update_dot_sizes
        # Blank/background spots from the mosaic export — orange squares in SCREEN
        # pixels (pxMode) so they are always visible (unlike _blanks_item, whose
        # size scales with zoom). Mirrors the Explore _ex_blanks item.
        _ts_blanks = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0), size=11, symbol='s', pxMode=True)
        self._ts_blanks = _ts_blanks   # Phase-B: read by the gates/overlay-restore methods
        _ts_blanks.setZValue(7)
        plot.addItem(_ts_blanks)
        # Draggable error circle (radius = the fit's worst landmark residual in px),
        # hidden until 'Show error circle'. Drag it over a cell to compare the
        # positioning wobble to the cell size. Cyan since 2026-10-21 (Herb kept it, in
        # another colour): red, it was one of four red overlays and taken for the outline.
        _err_circle = _pg_setup.CircleROI(
            [0, 0], [10, 10], movable=True,
            pen=_pg_setup.mkPen(ERROR_CIRCLE_COLOUR, width=2))
        self._err_circle = _err_circle   # Phase-B: read by the landmark/laser-circle methods
        try:
            while _err_circle.handles:           # make it move-only (no resize)
                _err_circle.removeHandle(0)
        except Exception:
            _logger.debug("removing resize handles from error circle failed", exc_info=True)
        _err_circle.setZValue(9)
        _err_circle.setVisible(False)
        plot.addItem(_err_circle)

    def _build_nucleus_overlay_items(self, _pg_setup, plot):
        """Build the nucleus-related pyqtgraph overlay items (aiSEGcell segmentation ImageItem + the three
        vector QGraphicsPathItem overlays: all-nuclei outline, manual/hand-drawn outline, selection
        highlight) and add them to the plot. Extracted VERBATIM from open() (Track B / B1.7); _pg_setup/plot
        threaded as same-named params; the block's own in-block import (QGraphicsPathItem as _QGPath) moves with it."""
        # Nucleus-segmentation overlay (aiSEGcell). Same overview-RGBA + setRect
        # mechanism as _coverage_item/_band_overlay_item so pan/zoom never
        # re-downsamples a gigapixel RGBA. Above coverage (z=5) so nuclei read
        # on top of cell-status tints. Hidden until a mask is computed.
        _nucleus_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                    autoDownsample=False)
        self._nucleus_overlay_item = _nucleus_overlay_item   # Phase-B: read by the nucleus-overlay methods
        _nucleus_overlay_item.setZValue(6)
        _nucleus_overlay_item.setVisible(False)
        plot.addItem(_nucleus_overlay_item)
        # Nucleus fill + outline as ONE vector path (fill and outline share the exact
        # same full-res contour, so they always coincide at any zoom — unlike a
        # downsampled ImageItem fill). Pen/brush/opacity come from Display-layers.
        from qtpy.QtWidgets import QGraphicsPathItem as _QGPath
        _nucleus_outline_item = _QGPath()
        self._nucleus_outline_item = _nucleus_outline_item   # Phase-B: read by the nucleus-overlay methods
        _nucleus_outline_item.setZValue(7)
        _nucleus_outline_item.setVisible(False)
        plot.addItem(_nucleus_outline_item)
        # Manual (hand-drawn) nuclei: a cyan outline drawn on top of the magenta
        # all-nuclei path so hand-edited nuclei read distinctly (provenance).
        _nucleus_manual_item = _QGPath()
        self._nucleus_manual_item = _nucleus_manual_item   # Phase-B: read by the nucleus-overlay methods
        _nucleus_manual_item.setZValue(9)
        _nucleus_manual_item.setVisible(False)
        plot.addItem(_nucleus_manual_item)
        # Selected-nucleus highlight (bright white) shown while Edit-nuclei is on.
        _nuc_sel_item = _QGPath()
        self._nuc_sel_item = _nuc_sel_item   # Phase-B: read by _apply_layer_display + _draw_nuc_selection
        _nuc_sel_item.setZValue(10)
        _nuc_sel_item.setVisible(False)
        plot.addItem(_nuc_sel_item)

    def _wire_lod_and_click_dispatch(self, _state, plot):
        """Wire the whole-slide level-of-detail refresh timer + the canvas-click dispatcher (routes each
        click to the highest-priority active mode). Extracted VERBATIM from open() (Track B / B1.6); _state
        and plot threaded as same-named params; the block's own in-block imports (QTimer/QRectF/canvas_click) move with it."""
        # ---- Whole-slide level-of-detail (full-res zoom for stitched mosaics) -
        from qtpy.QtCore import QTimer as _QTimer_lod, QRectF as _QRectF_lod
        _lod_timer = _QTimer_lod()
        _lod_timer.setSingleShot(True)
        _lod_timer.setInterval(80)     # detail resolves sooner after you stop panning

        _lod_timer.timeout.connect(self._lod_update)
        plot.getViewBox().sigRangeChanged.connect(lambda *a: _lod_timer.start())

        # E15: canvas click dispatch. Each click MODE is a small handler closure (verbatim bodies over
        # the coupled targeting state); CanvasClickDispatcher routes a click to the highest-priority
        # active one (edit modes > polygons > exclude/blank/band > landmark). See canvas_click.py.
        from raman.core import canvas_click as _cc

        _click_dispatcher = (_cc.CanvasClickDispatcher()
                             .register("sensor_select", lambda: _state.get("sensor_select_mode"), self._click_sensor_select)
                             .register("cell_edit", lambda: _state.get("cell_edit_mode"), self._click_cell_edit)
                             .register("nucleus_edit", lambda: _state.get("nucleus_edit_mode"), self._click_nucleus_edit)
                             .register("region_poly", lambda: _state.get("region_poly_mode"), self._click_region_poly)
                             .register("include_poly", lambda: _state.get("include_poly_mode"), self._click_include_poly)
                             .register("exclude", lambda: _state.get("exclude_mode"), self._click_exclude)
                             .register("blank", lambda: _state.get("blank_pick_mode"), self._click_blank)
                             .register("band", lambda: _state.get("band_click_mode"), self._click_band)
                             .set_default(self._click_landmark))
        self._click_dispatcher = _click_dispatcher   # Phase-B: read by the converted _on_plot_mouse_clicked

        plot.scene().sigMouseClicked.connect(self._on_plot_mouse_clicked)
        # Sensor-placement select-cells mode: turning ON any sibling click mode turns it OFF
        # (all sibling checkboxes exist by now). Getattr-guarded inside.
        self._wire_sensor_mutual_exclusion()

    def _build_fit_accuracy_section(self, cfg, cov_layout):
        """Build the Section-3 fit-accuracy controls (residual label, error-circle toggle) and invoke the
        laser-spot sub-builder. Extracted VERBATIM from open() (Track B / B1.5); cfg/cov_layout threaded as
        same-named params, main()-capture Qt classes imported in-method."""
        from qtpy.QtWidgets import QCheckBox, QFormLayout, QGroupBox, QLabel, QPushButton
        # ---- Section 3: Fit accuracy & laser spot --------------------------
        # Stage µm are now typed per-landmark in the section-2 table; this
        # section just reports the aggregate fit + the laser-spot / error tools.
        grp3 = QGroupBox("Fit Accuracy && Laser Spot")   # "&&": Qt reads a lone "&" as a shortcut marker
        self._grp_fit_accuracy = grp3      # anchor: the rounds group inserts directly above this
        grp3_layout = QFormLayout(grp3)
        grp3_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # Fit-accuracy readout: EMPTY until a fit exists (≥3 complete landmarks + a BF image), then it
        # shows the RMS (set in _refresh_fit_accuracy). The persistent "need ≥3…" placeholder and the
        # dev-only "Fill test defaults" checkbox were removed; a calibration-dependent action attempted
        # with too few points now explains itself via a dialog instead.
        lbl_fit_accuracy = QLabel("")
        self._lbl_fit_accuracy = lbl_fit_accuracy   # Phase-B: read by the _refresh_fit_accuracy method
        lbl_fit_accuracy.setWordWrap(True)
        lbl_fit_accuracy.setStyleSheet("color: gray;")
        # Hidden while empty so its QFormLayout row collapses — the title then sits just above the
        # "Show Error Circle" button instead of leaving a gap. _refresh_fit_accuracy reveals it once a fit exists.
        lbl_fit_accuracy.setVisible(False)
        grp3_layout.addRow(lbl_fit_accuracy)
        self._build_accuracy_limit_controls(grp3_layout)
        btn_err_circle = QPushButton("Show Error Circle")
        self._btn_err_circle = btn_err_circle   # Phase-B: read by _toggle_err_circle method
        btn_err_circle.setCheckable(True)
        btn_err_circle.setToolTip(
            "Draw a draggable cyan circle whose radius is the fit's worst landmark "
            "residual (px). Drag it over a cell to compare the wobble to the cell.")
        grp3_layout.addRow(btn_err_circle)

        self._build_laser_spot_controls(cfg, grp3, grp3_layout, cov_layout, btn_err_circle)

    def _build_focal_z_banding(self, _SIDE_PANEL_W, cov_layout, cov_scroll, left_scroll, splitter, viewer_widget):
        """Build the Focal Z-banding right-panel controls (tolerance, compute/show-bands, per-band list).
        Extracted VERBATIM from open() (Track B / B1.4); shared open()-locals threaded as same-named params,
        open()'s main()-capture Qt classes imported in-method."""
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QCheckBox, QGroupBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
        # ---- 4. Focal Z-banding (right panel) -------------------------------
        from qtpy.QtWidgets import QDoubleSpinBox as _QDSB, QListWidget as _QLW
        grp_fb = QGroupBox("Focal Z-Banding")
        grp_fb_l = QVBoxLayout(grp_fb)
        _fb_tol_row = QWidget(); _fb_tol_h = QHBoxLayout(_fb_tol_row)
        _fb_tol_h.setContentsMargins(0, 0, 0, 0)
        _fb_tol_h.addWidget(QLabel("Band ± tolerance:"))
        band_tol_spin = _QDSB()
        band_tol_spin.setRange(0.1, 50.0); band_tol_spin.setSingleStep(0.5)
        band_tol_spin.setValue(1.0); band_tol_spin.setSuffix(" µm")
        band_tol_spin.setKeyboardTracking(False)
        band_tol_spin.setToolTip("Focus tolerance; band width = 2×this, set-Z = "
                                 "band centre. Changing this recomputes bands and "
                                 "CLEARS collection state.")
        _fb_tol_h.addWidget(band_tol_spin)
        self._band_tol_spin = band_tol_spin   # Phase-B: read by the _compute_band_plan method
        grp_fb_l.addWidget(_fb_tol_row)
        btn_compute_bands = QPushButton("Compute Bands")
        grp_fb_l.addWidget(btn_compute_bands)
        lbl_fb_status = QLabel("Bands: click “Compute bands”.")
        self._lbl_fb_status = lbl_fb_status   # Phase-B: read by the _restore_display method
        lbl_fb_status.setWordWrap(True)
        lbl_fb_status.setStyleSheet("font-size: 11px; color: #333;")
        grp_fb_l.addWidget(lbl_fb_status)
        # Focus-surface reliability readout (like the laser-spot "Fit accuracy"): the leave-one-out RMS of
        # the focus Z surface + the worst single landmark, coloured green/red against a threshold, so a
        # mistyped landmark Z (which an interpolating spline would otherwise absorb invisibly) is caught.
        lbl_focus_accuracy = QLabel("")
        self._lbl_focus_accuracy = lbl_focus_accuracy   # set by _refresh_focus_accuracy
        lbl_focus_accuracy.setWordWrap(True)
        lbl_focus_accuracy.setVisible(False)
        grp_fb_l.addWidget(lbl_focus_accuracy)
        chk_show_bands = QCheckBox("Show bands on image")
        self._chk_show_bands = chk_show_bands   # Phase-B: read by _refresh_band_overlay method
        grp_fb_l.addWidget(chk_show_bands)
        chk_band_click = QCheckBox("Highlight band (click a region)")
        self._chk_band_click = chk_band_click   # stored so the sensor-placement mode is mutually exclusive with it
        chk_band_click.setToolTip("When on, click a band region on the image (or a "
                                  "row below) to select that band. Choose “Only the "
                                  "selected focal band” under Cells to export to export it.")
        grp_fb_l.addWidget(chk_band_click)

        chk_band_click.toggled.connect(self._toggle_band_click)
        grp_fb_l.addWidget(QLabel("Bands (set-Z · #cells · status):"))
        band_list = _QLW()
        self._band_list = band_list   # Phase-B: read by _refresh_band_list method
        band_list.setToolTip(
            "Click a band to SELECT it. Choose “Only the selected focal band” under "
            "Cells to export below to export that band alone.")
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

        band_list.itemClicked.connect(self._on_band_row_clicked)
        # ---- Export WITec coordinates: the single export surface ------------
        # Exports every gated cell of the well by default, or the SELECTED focal band
        # under "Cells to export" (2026-10-20). The preview renders the SAME TargetPlan the export writes,
        # so what you see is what gets measured. Populated by
        # _refresh_export_preview(); updates when you pick a band / gate / blank.
        _exp_grp = QGroupBox("Export WITec Coordinates")
        _exp_v = QVBoxLayout(_exp_grp)
        # ONE color's fluorescence gate selects the targeted cells (per-color channels, 2026-09-14);
        # the other colors' gates are remembered but never select or exclude cells.
        from qtpy.QtWidgets import QComboBox as _QCB_gate, QFormLayout as _QFL_gate
        _gate_form = _QFL_gate()
        _gate_form.setContentsMargins(0, 0, 0, 0)
        gate_channel_combo = _QCB_gate()
        gate_channel_combo.setObjectName("cmb_gate_channel")
        gate_channel_combo.setToolTip(
            "Which color's fluorescence gate selects the cells to target. Only one gate is used at a "
            "time; the other colors' gates are kept but do not select or exclude cells.")
        self._gate_channel_combo = gate_channel_combo
        _gate_form.addRow("Gate used for targeting", gate_channel_combo)
        # "Wells to export": all wells in one file (as before), one file per well, or one well alone
        # (Herb, 2026-09-22: "export the CSV that drives the WITec for either individual wells or all
        # wells"). One spanning row so the whole thing can be hidden on an image with no wells, exactly
        # as the segmentation panel's "Apply to" row is; listed and shown by _sync_export_scope_combo,
        # which every change to the wells and every preview refresh runs.
        _exp_scope_row = QWidget()
        _exp_scope_h = QHBoxLayout(_exp_scope_row)
        _exp_scope_h.setContentsMargins(0, 0, 0, 0)
        _exp_scope_h.addWidget(QLabel("Wells to export:"))
        export_scope_combo = _QCB_gate()
        export_scope_combo.setObjectName("cmb_export_scope")
        export_scope_combo.wheelEvent = lambda e: e.ignore()   # no accidental scroll onto another well
        _exp_scope_h.addWidget(export_scope_combo, 1)
        self._export_scope_combo = export_scope_combo
        self._export_scope_row = _exp_scope_row
        _gate_form.addRow(_exp_scope_row)
        # "Cells to export" (Herb, 2026-10-20): every cell of the well by default, one focal band only by
        # choice. Its own always-visible row — never inside _exp_scope_row, which is hidden on images without
        # named wells. Not saved: every new image or well starts at All cells (_reset_export_cells).
        from raman.targeting.targeting_acquisition import (
            EXPORT_CELLS_ALL as _CELLS_ALL, EXPORT_CELLS_BAND as _CELLS_BAND, EXPORT_CELLS_TOOLTIP as _CELLS_TIP)
        export_cells_combo = _QCB_gate()
        export_cells_combo.setObjectName("cmb_export_cells")
        export_cells_combo.wheelEvent = lambda e: e.ignore()
        export_cells_combo.addItem("All cells in the well", _CELLS_ALL)
        export_cells_combo.addItem("Only the selected focal band", _CELLS_BAND)
        export_cells_combo.setToolTip(_CELLS_TIP)
        self._export_cells_combo = export_cells_combo
        _gate_form.addRow("Cells to export", export_cells_combo)
        _exp_v.addLayout(_gate_form)
        export_preview_lbl = QLabel("")
        export_preview_lbl.setWordWrap(True)
        export_preview_lbl.setStyleSheet("font-size: 11px; color: #333;")
        _exp_v.addWidget(export_preview_lbl)
        # The points-per-cell shortfall gets its OWN label, styled like the gate warning beside it
        # (added 2026-09-27). It used to be one more line inside export_preview_lbl above — 11 px, #333,
        # among ~10 other preview lines — so the sentence naming the cells that will NOT get the
        # operator's N points read exactly like the sentence counting the files. A broken promise is a
        # warning, and the panel already has a house style for one. _refresh_export_preview writes this
        # and drops the same sentence from the preview text, so it appears once.
        export_shortfall_lbl = QLabel("")
        export_shortfall_lbl.setObjectName("lbl_export_shortfall")
        export_shortfall_lbl.setWordWrap(True)
        export_shortfall_lbl.setStyleSheet("font-size: 11px; color: #c65d00; font-weight: bold;")
        export_shortfall_lbl.setVisible(False)
        self._export_shortfall_lbl = export_shortfall_lbl
        _exp_v.addWidget(export_shortfall_lbl)
        export_gate_warning_lbl = QLabel("")
        export_gate_warning_lbl.setObjectName("lbl_export_gate_warning")
        export_gate_warning_lbl.setWordWrap(True)
        export_gate_warning_lbl.setStyleSheet("font-size: 11px; color: #c65d00; font-weight: bold;")
        export_gate_warning_lbl.setVisible(False)
        self._export_gate_warning_lbl = export_gate_warning_lbl
        _exp_v.addWidget(export_gate_warning_lbl)
        btn_export = QPushButton("Export WITec Coordinates")
        btn_export.setStyleSheet("font-weight: bold; padding: 6px;")
        _exp_v.addWidget(btn_export)
        grp_fb_l.addWidget(_exp_grp)
        self._export_btn = btn_export
        self._export_preview_lbl = export_preview_lbl
        gate_channel_combo.currentIndexChanged.connect(self._on_gate_channel_combo_changed)
        export_scope_combo.currentIndexChanged.connect(self._on_export_scope_chosen)
        export_cells_combo.currentIndexChanged.connect(self._on_export_cells_chosen)
        self._sync_export_scope_combo()      # list it before the first preview reads a choice from it
        cov_layout.insertWidget(cov_layout.count() - 1, grp_fb)

        btn_compute_bands.clicked.connect(self._on_compute_bands)

        chk_show_bands.toggled.connect(self._on_show_bands_toggled)

        band_tol_spin.valueChanged.connect(self._on_tol_changed)

        btn_export.clicked.connect(self._on_export_coords)
        # NOTE: _out_csv_edit doesn't exist yet here (this section is built before
        # the mosaic-segmentation section that creates it) — its textChanged is
        # wired later in open(), once it exists.
        self._refresh_export_preview()   # initial render

        btn_load_band_result = QPushButton("Load Band Result")
        btn_load_band_result.setToolTip(
            "Load a WITec result file: its cells are marked measured; a result from a "
            "focal-band export also marks that band complete. Load results in any order.")
        grp_fb_l.addWidget(btn_load_band_result)

        btn_load_band_result.clicked.connect(self._on_load_band_result)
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

    def _build_display_brightness_contrast(self, _targeting_shared, left_layout, plot):
        """Build the Display group, top to bottom: the Channel picker (Bright Field or a loaded color),
        view mirroring, view rotation, then that channel's Opacity, Brightness and Contrast and a Reset
        for it. Layer visibility is the "Show" checkbox beside each image's file; the layer toggles that
        back it are created here but never added to a layout. Extracted from open() (Track B / B1.3);
        shared open()-locals are threaded as SAME-NAMED params and open()'s main()-capture Qt classes are
        imported in-method."""
        from qtpy.QtCore import QTimer
        from qtpy.QtWidgets import QGroupBox, QLabel, QPushButton, QVBoxLayout
        # ---- Display: brightness / contrast (non-destructive view controls) --
        from qtpy.QtWidgets import QSlider as _QSlider, QComboBox as _QCombo
        from qtpy.QtCore import Qt as _QtBC
        from raman.imaging import fl_slots as _fls

        grp_bc = QGroupBox("Display")
        grp_bc_layout = QVBoxLayout(grp_bc)

        # Layer visibility switches: Bright Field + one per fluorescence color (any combination overlays).
        # They are the backing state of the "Show" checkbox beside each file (_on_layer_show_checkbox) and
        # are read by save/restore, but — like _lbl_next_corner — intentionally NOT added to the panel:
        # the operator asked for the checkboxes to be the one visible switch. A color's toggle stays
        # disabled until that color is loaded.
        tgl_bf = QPushButton("Bright Field"); tgl_bf.setCheckable(True)
        self._tgl_bf = tgl_bf   # Phase-B: read by the _save_session method; not shown
        tgl_bf.setChecked(True)
        self._tgl_fl_channels = {}
        for _slot in _fls.SLOTS:
            _tgl = QPushButton(f"{_slot.label} Fluorescence"); _tgl.setCheckable(True)
            _tgl.setObjectName(f"tgl_fl_{_slot.key}")
            _tgl.setEnabled(False)
            self._tgl_fl_channels[_slot.cid] = _tgl

        # The channel the Opacity / Brightness / Contrast sliders and Reset act on. Each image — the
        # bright field and each color — keeps its own values (_bc_vals, _opacity_vals; persisted per
        # session). A color that is not loaded is listed but disabled.
        bc_target_combo = _QCombo()
        bc_target_combo.setObjectName("cmb_display_channel")
        self._bc_target_combo = bc_target_combo   # Phase-B: read by the display-restore methods
        bc_target_combo.addItem("Bright Field", "bf")
        for _slot in _fls.SLOTS:
            bc_target_combo.addItem(f"{_slot.label} Fluorescence", "fl" + _slot.cid)
            bc_target_combo.model().item(bc_target_combo.count() - 1).setEnabled(False)
        grp_bc_layout.addWidget(self._hrow(QLabel("Channel:"), bc_target_combo))

        # View mirroring — orientation aid ONLY. The Keyence images the slide from
        # below (inverted objective) while the Raman images it from above, so the
        # BF/FL view is mirrored vs what you see driving the Raman stage. These
        # buttons flip the pyqtgraph VIEW axes (not the pixel data), mirroring the
        # BF + FL + every overlay (cells, landmarks, hull, laser) together. Clicks
        # still map to the true image pixel, so recorded landmarks and exported
        # stage coordinates are unchanged. (The plot's baseline is invertY=True so
        # the image origin sits top-left; a vertical flip toggles that.)
        btn_flip_h = QPushButton("⇋ Mirror Horizontal"); btn_flip_h.setCheckable(True)
        self._btn_flip_h = btn_flip_h   # Phase-B: read by the _restore_display method
        btn_flip_h.setToolTip("Mirror the view left–right to match the Raman "
                              "objective. Display only — does not change recorded "
                              "coordinates.")
        btn_flip_v = QPushButton("⇅ Flip Vertical"); btn_flip_v.setCheckable(True)
        self._btn_flip_v = btn_flip_v   # Phase-B: read by the _restore_display method
        btn_flip_v.setToolTip("Flip the view top–bottom to match the Raman "
                              "objective. Display only — does not change recorded "
                              "coordinates.")

        btn_flip_h.toggled.connect(self._on_flip_h)
        btn_flip_v.toggled.connect(self._on_flip_v)
        grp_bc_layout.addWidget(self._hrow(btn_flip_h, btn_flip_v))

        # Rotate the view in 90° steps (also display-only). Unlike the flips (which
        # are ViewBox axis inversions), this rotates the pyqtgraph VIEWPORT, which
        # pyqtgraph resets on every resize — so the current rotation is re-applied
        # one event-loop turn after each resize. mapSceneToView is unaffected by
        # the viewport rotation, so clicks still resolve to the true image pixel.
        from qtpy.QtWidgets import QGraphicsView as _QGV
        try:
            plot.setTransformationAnchor(_QGV.ViewportAnchor.AnchorViewCenter)
        except Exception:
            _logger.debug("setting viewport rotation anchor failed", exc_info=True)

        btn_rotate = QPushButton("⟳ Rotate 90°")
        btn_rotate.setToolTip("Rotate the view 90° to match the Raman camera. "
                              "Display only — does not change recorded coordinates.")
        btn_rotate.clicked.connect(self._on_rotate)
        grp_bc_layout.addWidget(btn_rotate)
        # pyqtgraph re-fits the scene to the widget on EVERY resize, wiping the viewport
        # rotation back to identity (view_rot=0) — the "glitching and rotating back to a
        # previous state that is actually wrong" the operator reported. Re-apply after,
        # but DEBOUNCED ~30 ms after the LAST resize so a settle/resize burst coalesces
        # into ONE apply (no shake) while a genuine resize still re-anchors the rotation.
        # The previous bare `singleShot(0, _apply_view_rot)` per event both shook AND, if
        # the final deferred call was starved during rapid mode-switching, could leave
        # the view stuck un-rotated. The timer is stored on self so it is not GC'd (a
        # collected QTimer silently stops firing — the exact gotcha Results documents).
        self._orient_timer = QTimer(); self._orient_timer.setSingleShot(True)
        self._orient_timer.setInterval(30)
        self._orient_timer.timeout.connect(self._apply_view_orient)
        plot.getViewBox().sigResized.connect(lambda *a: self._orient_timer.start())
        # Re-apply the WHOLE view orientation (flips + rotation + scale bar) when the
        # Targeting Setup panel is re-shown (e.g. returning from Explore/Results): the
        # central-widget swap resets the viewport transform. Same combined apply as the
        # resize path so the two can never drift.
        _targeting_shared["reapply_orient"] = self._apply_view_orient
        # Paint-hold hook: the switch handler freezes the BF before showing Targeting Setup so the
        # un-rotated frame never flashes; _apply_view_orient re-enables paint once oriented.
        _targeting_shared["hold_targeting_paint"] = lambda: plot.setUpdatesEnabled(False)

        # Opacity of the selected channel's image (overview AND zoom detail). Per image, display only.
        sld_opacity = _QSlider(_QtBC.Orientation.Horizontal)
        self._sld_opacity = sld_opacity   # Phase-B: shows/edits _opacity_vals[selected channel]
        sld_opacity.setRange(0, 100); sld_opacity.setValue(default_opacity("bf"))
        grp_bc_layout.addWidget(QLabel("Opacity"))
        grp_bc_layout.addWidget(sld_opacity)
        sld_bright = _QSlider(_QtBC.Orientation.Horizontal)
        self._sld_bright = sld_bright   # Phase-B: read by the display-restore methods
        sld_bright.setRange(-100, 100); sld_bright.setValue(0)
        sld_contrast = _QSlider(_QtBC.Orientation.Horizontal)
        self._sld_contrast = sld_contrast   # Phase-B: read by the display-restore methods
        sld_contrast.setRange(-100, 100); sld_contrast.setValue(0)
        grp_bc_layout.addWidget(QLabel("Brightness"))
        grp_bc_layout.addWidget(sld_bright)
        grp_bc_layout.addWidget(QLabel("Contrast"))
        grp_bc_layout.addWidget(sld_contrast)
        _btn_bc_reset = QPushButton("Reset")
        _btn_bc_reset.setToolTip("Put the selected channel's opacity, brightness and contrast back to "
                                 "their defaults. The other channels are not changed.")
        grp_bc_layout.addWidget(_btn_bc_reset)
        left_layout.addWidget(grp_bc)

        # Per-image brightness/contrast slider values (persisted per session): "bf" plus "fl<cid>" per color.
        _bc_vals = {"bf": [0, 0], **{"fl" + _slot.cid: [0, 0] for _slot in _fls.SLOTS}}
        self._bc_vals = _bc_vals   # Phase-B: the SAME dict the slider callbacks mutate in place (never rebound), so the seam holds
        # Per-image opacity in percent, same keys (persisted per session). Mutated in place, never rebound.
        self._opacity_vals = {_k: default_opacity(_k) for _k in _bc_vals}

        sld_bright.valueChanged.connect(self._on_bc_slider)
        sld_contrast.valueChanged.connect(self._on_bc_slider)
        bc_target_combo.currentIndexChanged.connect(self._on_bc_target_changed)
        _btn_bc_reset.clicked.connect(self._reset_bc)
        tgl_bf.toggled.connect(self._on_toggle_layers)
        for _tgl in self._tgl_fl_channels.values():
            _tgl.toggled.connect(self._on_toggle_layers)
        sld_opacity.valueChanged.connect(self._on_opacity_slider)


    def _build_fl_channels_panel(self, _state, grp1, left_layout):
        """Build the "Load Fluorescence Channel Images" panel: one row per color (Blue, Green, Red) with
        its own Add / Replace Tiff File, filename + Remove and — once present — stain name, readout mode
        and Gate; then Compute Per-Cell Readouts, the readout indicator (shown only when it needs the
        operator), and "Show Advanced Options" over ONE hidden-by-default block holding the Aligning
        channel with its rotate / offset / reset controls and the flat-field options — a block that is
        forced open while any of them is away from its default (_sync_fl_advanced_options). Inserted
        directly under the bright-field group (grp1), although open() builds it later."""
        from qtpy.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QGroupBox, QHBoxLayout,
                                    QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget)
        from raman.core import app_state as _app_state
        from raman.imaging import fl_slots as _fls
        _state.setdefault("fl", _app_state.FLState.new_state_dict())
        self._fl_load_gen = {}      # cid -> generation of that row's latest load; a Remove bumps it too

        grp_fl = QGroupBox("Load Fluorescence Channel Images")
        grp_fl_layout = QVBoxLayout(grp_fl)
        _rows_form = QFormLayout()
        _rows_form.setContentsMargins(0, 0, 0, 0)
        self._fl_row_widgets = {}
        for _slot in _fls.SLOTS:
            self._fl_row_widgets[_slot.cid] = self._build_fl_channel_row(_slot, _rows_form)
        grp_fl_layout.addLayout(_rows_form)
        _sep = QFrame()
        _sep.setFrameShape(QFrame.Shape.HLine)
        _sep.setFrameShadow(QFrame.Shadow.Sunken)
        grp_fl_layout.addWidget(_sep)
        # Rotation and the FL-to-BF alignment nudge are PER COLOR (each color is its own file and may
        # register differently). The block below acts on the Aligning channel; choosing a color shows its
        # stored values without moving anything. The overlay moves live; per-cell readouts are sampled at
        # a color's offset the next time they are computed.
        _fl_align_form = QFormLayout()
        _fl_align_form.setContentsMargins(0, 0, 0, 0)
        fl_align_combo = QComboBox()
        fl_align_combo.setObjectName("cmb_fl_align")
        for _slot in _fls.SLOTS:
            fl_align_combo.addItem(_slot.label, _slot.cid)
        fl_align_combo.setEnabled(False)
        fl_align_combo.setToolTip("The color the rotate, offset and reset controls below act on. Each color "
                                  "keeps its own rotation and alignment offset.")
        self._fl_align_combo = fl_align_combo
        _fl_align_form.addRow("Aligning channel", fl_align_combo)
        btn_rotate_fl = QPushButton("Rotate Fluorescence Image 90°")
        self._btn_rotate_fl = btn_rotate_fl   # Phase-B: read by the _sync_fl_offset_controls method
        btn_rotate_fl.setEnabled(False)
        _fl_align_form.addRow(btn_rotate_fl)
        spn_fl_dx = QSpinBox()
        spn_fl_dx.setRange(-100000, 100000)
        spn_fl_dx.setSingleStep(1)
        spn_fl_dx.setEnabled(False)
        spn_fl_dx.setToolTip("Shift the aligning color's overlay horizontally, in full-resolution pixels, to "
                             "line it up with the bright field. Positive moves it right. Recompute per-cell "
                             "readouts after aligning.")
        self._spn_fl_dx = spn_fl_dx
        spn_fl_dy = QSpinBox()
        spn_fl_dy.setRange(-100000, 100000)
        spn_fl_dy.setSingleStep(1)
        spn_fl_dy.setEnabled(False)
        spn_fl_dy.setToolTip("Shift the aligning color's overlay vertically, in full-resolution pixels, to "
                             "line it up with the bright field. Positive moves it down. Recompute per-cell "
                             "readouts after aligning.")
        self._spn_fl_dy = spn_fl_dy
        _fl_align_form.addRow("Horizontal alignment offset (pixels)", spn_fl_dx)
        _fl_align_form.addRow("Vertical alignment offset (pixels)", spn_fl_dy)
        btn_reset_fl_align = QPushButton("Reset Fluorescence Alignment")
        btn_reset_fl_align.setEnabled(False)
        self._btn_reset_fl_align = btn_reset_fl_align
        btn_auto_fl_align = QPushButton("Auto-Align Fluorescence")
        btn_auto_fl_align.setEnabled(False)
        btn_auto_fl_align.setToolTip("Measure the aligning color's shift against the bright field automatically "
                                     "(by matching cells in a grid of image regions) and apply it. Done "
                                     "automatically when a color is added; use this for a color loaded "
                                     "earlier. Recompute per-cell readouts after aligning.")
        self._btn_auto_fl_align = btn_auto_fl_align
        _fl_align_form.addRow(btn_auto_fl_align)
        _fl_align_form.addRow(btn_reset_fl_align)
        # The alignment block and the flat-field block live in ONE advanced box, hidden behind "Show
        # Advanced Options" — but never while it holds a non-default value (_sync_fl_advanced_options).
        fl_advanced_box = QWidget()
        fl_advanced_box.setObjectName("fl_advanced_box")
        _adv_l = QVBoxLayout(fl_advanced_box)
        _adv_l.setContentsMargins(0, 0, 0, 0)
        _adv_l.addLayout(_fl_align_form)
        self._fl_advanced_box = fl_advanced_box
        btn_compute_readouts = QPushButton("Compute Per-Cell Readouts")
        self._btn_compute_readouts = btn_compute_readouts   # Phase-B: read by the _reset_fl_controls method
        btn_compute_readouts.setEnabled(False)
        btn_compute_readouts.setToolTip("For each loaded color in Intensity mode, compute each "
                                        "cell's mean intensity inside its outline.")
        # NB: added to the layout further down — directly under the color rows, with the readout
        # indicator below it; the advanced options (alignment, flat-field) follow, hidden by default.
        chk_flatfield = QCheckBox("Apply Flatfield Correction")
        self._chk_flatfield = chk_flatfield   # Phase-B: read by the _save_session method
        chk_flatfield.setToolTip(
            "Corrects for uneven illumination across the image, so a cell's brightness reflects its "
            "staining and not where it happens to sit in the field. The illumination is estimated "
            "from the background (cells excluded) and divided out, separately for each color. Off = raw "
            "values. The raw values are always kept either way.")
        _adv_l.addWidget(chk_flatfield)
        ff_method_combo = QComboBox()
        self._ff_method_combo = ff_method_combo   # Phase-B: read by the _save_session method
        ff_method_combo.addItem("Smooth Polynomial", "polynomial")   # default — safer for sorting
        ff_method_combo.addItem("Local Patchy", "local")
        ff_method_combo.setToolTip(
            "Smooth Polynomial (default): one low-order global surface — removes only a smooth "
            "vignette, the safer choice for intensity-based sorting. Local Patchy: a smoothed "
            "background map that follows patchy / multi-directional non-uniformity — more thorough, "
            "but can absorb a real large-scale gradient.")
        # Size to the widest item ("Smooth Polynomial") so the selected label is not clipped; the cap
        # keeps it inside the narrow left panel and the row's trailing stretch stops it over-expanding.
        ff_method_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        ff_method_combo.setMaximumWidth(210)
        # Method on its own indented line so the checkbox + a wide combo don't
        # exceed the narrow left panel (which would force a horizontal scrollbar
        # and clip every row).
        _ffm_row = QWidget(); _ffm_l = QHBoxLayout(_ffm_row)
        _ffm_l.setContentsMargins(18, 0, 0, 0)
        _ffm_l.addWidget(QLabel("Method:")); _ffm_l.addWidget(ff_method_combo)
        _ffm_l.addStretch(1)
        _adv_l.addWidget(_ffm_row)
        grp_fl_layout.addWidget(btn_compute_readouts)
        lbl_readouts = QLabel("Readout Not Computed")
        self._lbl_readouts = lbl_readouts   # Phase-B: read by _refresh_readouts_indicator method
        lbl_readouts.setStyleSheet("color: gray;")
        lbl_readouts.setWordWrap(True)
        lbl_readouts.setVisible(False)      # shown only when it asks something of the operator
        grp_fl_layout.addWidget(lbl_readouts)
        chk_fl_advanced = QCheckBox("Show Advanced Options")
        chk_fl_advanced.setObjectName("chk_fl_advanced")
        self._chk_fl_advanced = chk_fl_advanced
        grp_fl_layout.addWidget(chk_fl_advanced)
        grp_fl_layout.addWidget(fl_advanced_box)
        # Place the FL panel directly under the brightfield group (grp1), even
        # though this code runs later in the build order.
        left_layout.insertWidget(left_layout.indexOf(grp1) + 1, grp_fl)

        btn_rotate_fl.clicked.connect(self._on_rotate_fl)
        fl_align_combo.currentIndexChanged.connect(self._on_aligning_channel_changed)
        spn_fl_dx.valueChanged.connect(lambda _v: self._nudge_fl())
        spn_fl_dy.valueChanged.connect(lambda _v: self._nudge_fl())
        btn_reset_fl_align.clicked.connect(self._reset_fl_alignment)
        btn_auto_fl_align.clicked.connect(self._auto_align_fl)
        btn_compute_readouts.clicked.connect(self._on_compute_readouts)
        # Toggling flat-field re-runs the readouts (units change), but only once cells and at least one
        # color are loaded — otherwise it's a no-op (SegmentationMixin._on_flatfield_toggled).
        chk_flatfield.toggled.connect(self._on_flatfield_toggled)
        chk_flatfield.toggled.connect(lambda _on: self._sync_fl_advanced_options())
        ff_method_combo.currentIndexChanged.connect(self._on_flatfield_method_changed)
        chk_fl_advanced.toggled.connect(lambda _on: self._sync_fl_advanced_options())
        self._sync_fl_advanced_options()

    def _build_bf_show_checkbox(self, bf_name_row):
        """The "Show" checkbox at the start of the bright field's file row. It is the same switch as the
        Bright Field toggle in the Display group (:meth:`_on_layer_show_checkbox`), shown only while a bright
        field is loaded (:meth:`_sync_layer_show_checkboxes`)."""
        from qtpy.QtWidgets import QCheckBox
        chk = QCheckBox("Show")
        chk.setObjectName("chk_show_bf")
        chk.setToolTip("Show or hide the bright field image on the canvas. Display only: the same switch as "
                       "Bright Field in the Display group.")
        chk.setChecked(True)
        chk.setVisible(False)
        chk.toggled.connect(lambda checked: self._on_layer_show_checkbox("bf", checked))
        bf_name_row.insertWidget(0, chk, 0)
        self._chk_show_bf = chk

    def _build_fl_channel_row(self, slot, form):
        """One color row of the fluorescence panel, added to ``form`` under the color's label. Returns its
        widgets keyed "add", "remove", "show", "file", "name", "mode", "gate", "details".

        Every widget carries a stable objectName (btn_fl_add_<color>, btn_fl_remove_<color>, chk_fl_show_<color>,
        lbl_fl_file_<color>, edt_fl_name_<color>, cmb_fl_mode_<color>, btn_fl_gate_<color>): the bright-
        field group also has "Add Tiff File" and "Remove", so a harness must never click by label. Each
        handler binds the color's cid as a DEFAULT argument, never a late-binding loop variable, so row k
        can only ever act on color k."""
        from qtpy.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit
        from qtpy.QtWidgets import QPushButton, QVBoxLayout, QWidget
        cid, key, label = slot.cid, slot.key, slot.label
        box = QWidget()
        box_l = QVBoxLayout(box)
        box_l.setContentsMargins(0, 0, 0, 0)
        box_l.setSpacing(2)
        btn_add = QPushButton("Add Tiff File")
        btn_add.setObjectName(f"btn_fl_add_{key}")
        btn_add.setToolTip(f"Load the {label} fluorescence tiff, acquired at the same field of view as the "
                           f"bright field. An RGB file uses its {key} plane; a grayscale file is used as is.")
        box_l.addWidget(btn_add)
        from raman.targeting.file_name_label import FileNameLabel
        lbl_file = FileNameLabel("(no file loaded)")        # a long name never widens the fixed-width column
        lbl_file.setObjectName(f"lbl_fl_file_{key}")
        lbl_file.setStyleSheet("color: gray;")
        lbl_file.setWordWrap(True)
        btn_remove = QPushButton("Remove")
        btn_remove.setObjectName(f"btn_fl_remove_{key}")
        btn_remove.setToolTip(f"Unload the {label} fluorescence image together with its per-cell readouts and "
                              f"gate. The other colors, the bright field and the cells are kept.")
        btn_remove.setVisible(False)
        # The same switch as this color's toggle in the Display group, beside the file it shows or hides.
        chk_show = QCheckBox("Show")
        chk_show.setObjectName(f"chk_fl_show_{key}")
        chk_show.setToolTip(f"Show or hide the {label} fluorescence layer on the canvas. Display only: the same "
                            f"switch as {label} Fluorescence in the Display group.")
        chk_show.setVisible(False)
        file_row = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        file_row.addWidget(chk_show, 0)
        file_row.addWidget(lbl_file, 1)
        file_row.addWidget(btn_remove, 0)
        box_l.addLayout(file_row)
        details = QWidget()
        det_form = QFormLayout(details)
        det_form.setContentsMargins(0, 0, 0, 0)
        edt_name = QLineEdit()
        edt_name.setObjectName(f"edt_fl_name_{key}")
        edt_name.setPlaceholderText(f"{label} stain name")
        cmb_mode = QComboBox()
        cmb_mode.setObjectName(f"cmb_fl_mode_{key}")
        cmb_mode.addItem("Intensity", "intensity")   # display Title-Cased; data drives the readout
        cmb_mode.addItem("Object", "object")
        btn_gate = QPushButton("Gate")
        btn_gate.setObjectName(f"btn_fl_gate_{key}")
        btn_gate.setToolTip(f"Threshold the {label} per-cell readout into two groups (compute readouts first).")
        det_form.addRow("Stain name", edt_name)
        det_form.addRow("Readout mode", self._hrow(cmb_mode, btn_gate))
        details.setVisible(False)
        box_l.addWidget(details)
        lbl_color = QLabel(label)
        lbl_color.setStyleSheet("font-weight: bold;")
        form.addRow(lbl_color, box)
        btn_add.clicked.connect(lambda *_a, _cid=cid: self._on_load_fl_channel(_cid))
        btn_remove.clicked.connect(lambda *_a, _cid=cid: self._remove_fl_channel(_cid))
        chk_show.toggled.connect(lambda checked, _cid=cid: self._on_layer_show_checkbox(_cid, checked))
        btn_gate.clicked.connect(lambda *_a, _cid=cid: self._open_gate_dialog(_cid))
        # textEdited fires on USER keystrokes only (NOT textChanged): a programmatic setText during a
        # session restore or a row refresh must not mark a freshly loaded session dirty.
        edt_name.textEdited.connect(lambda _text, _cid=cid: self._on_fl_name_edited(_cid, _text))
        cmb_mode.currentIndexChanged.connect(lambda *_a, _cid=cid: self._on_fl_mode_changed(_cid))
        return {"add": btn_add, "remove": btn_remove, "show": chk_show, "file": lbl_file, "name": edt_name,
                "mode": cmb_mode, "gate": btn_gate, "details": details}

    def _build_accuracy_limit_controls(self, grp3_layout):
        """The accuracy limit's row in Fit Accuracy & Laser Spot (Herb, 2026-10-21): the limit itself, which every
        export and Compute Bands hold cells back by, its outline's Show/Hide (on by default), and a readout of
        how far the limit reaches and how many cells it keeps. The readout is hidden until a fit exists."""
        from qtpy.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QWidget
        from raman.core import landmarks as _lmk
        spin = QDoubleSpinBox()
        self._accuracy_limit_spin = spin
        spin.setRange(0.5, 100.0)
        spin.setDecimals(1)
        spin.setSingleStep(0.5)
        spin.setSuffix(" µm")
        spin.setValue(_lmk.TARGET_ACCURACY_LIMIT_UM)
        spin.setKeyboardTracking(False)      # one change per typed number, not one per keystroke
        spin.setMaximumWidth(84)
        spin.setToolTip(
            "Targeting accuracy limit: a cell whose expected targeting error (95%) is over this is held back "
            "from the export and from the focal bands unless you include it. The error grows with distance "
            "from the landmarks; the dashed amber outline is where it reaches this limit.")
        btn = QPushButton("Hide Accuracy Limit")
        self._btn_accuracy_limit = btn
        btn.setCheckable(True)
        btn.setChecked(True)
        btn.setToolTip(
            "Show or hide the dashed amber accuracy limit outline: cells outside it are expected to be "
            "targeted less accurately than the limit, and are held back unless you include them.")
        row = QWidget()
        row_l = QHBoxLayout(row)
        row_l.setContentsMargins(0, 0, 0, 0)
        row_l.setSpacing(4)
        row_l.addWidget(QLabel("Accuracy limit:"))
        row_l.addWidget(spin)
        row_l.addWidget(btn)
        row_l.addStretch(1)
        grp3_layout.addRow(row)
        lbl = QLabel("")
        self._lbl_accuracy_limit = lbl
        lbl.setWordWrap(True)
        lbl.setStyleSheet("color: gray;")
        lbl.setVisible(False)
        grp3_layout.addRow(lbl)
        spin.valueChanged.connect(lambda *_: self._on_accuracy_limit_changed())
        btn.toggled.connect(self._toggle_accuracy_limit)

    def _build_laser_spot_controls(self, cfg, grp3, grp3_layout, cov_layout, btn_err_circle):
        """Build the laser-spot footprint controls (objective/NA picker, spot-Ø label, show-spot
        toggle) + the Airy-disk laser-circle wiring, and insert the coverage group. Extracted VERBATIM
        from open() (Track B / B1); the five shared locals are threaded as SAME-NAMED params so the
        body is byte-identical to the original inline block, plus the qtpy imports below — open() supplies
        Qt/QWidget/QHBoxLayout/QLabel/QPushButton as main()-capture locals, but they are not module-level here."""
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget
        # --- Laser-spot footprint (diffraction-limited Airy disk = 1.22·λ/NA) -
        from qtpy.QtWidgets import QComboBox as _QComboLS, QLineEdit as _QLineLS
        from qtpy.QtGui import QDoubleValidator as _QDVLS
        _laser_nm = float((cfg.get("maps") or [{}])[0].get("laser_nm", 532))
        self._laser_nm = _laser_nm   # Phase-B: excitation wavelength from config (always 532 nm in practice); read by the laser-spot methods
        laser_obj_combo = _QComboLS()
        self._laser_obj_combo = laser_obj_combo   # Phase-B: objective picker; read by _on_laser_obj_changed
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
        # 50× by default (Herb, 2026-10-02): the WITec objective he measures with. Set before the
        # currentIndexChanged connection below, with the NA box built to match.
        laser_obj_combo.setCurrentText("50×")
        # Keep the combo narrow so it does NOT force the right panel wider than
        # its scroll area (which clipped the stage-coordinate fields), and so the
        # NA box sits right next to it instead of being pushed off the edge.
        laser_obj_combo.setSizeAdjustPolicy(
            _QComboLS.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        # Reserve room for the wide "×" glyph + the dropdown arrow so "20×"/"50×" is not clipped,
        # while still narrow enough not to force the right panel past its scroll area.
        laser_obj_combo.setMinimumContentsLength(5)
        laser_obj_combo.setMaximumWidth(76)
        na_edit = _QLineLS(f"{float(laser_obj_combo.currentData()):.2f}")   # the default objective's NA
        self._na_edit = na_edit   # Phase-B: objective NA field; read by the laser-spot methods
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
        _laser_row_l.addWidget(QLabel("Objective:"))
        _laser_row_l.addWidget(laser_obj_combo)      # no stretch → stays narrow
        _laser_row_l.addWidget(QLabel("Numerical Aperture:"))
        _laser_row_l.addWidget(na_edit)
        _laser_row_l.addStretch(1)                   # slack collects right of NA
        grp3_layout.addRow(_laser_row)
        lbl_laser_spot = QLabel("Spot: enter NA")
        self._lbl_laser_spot = lbl_laser_spot   # Phase-B: read by the landmark/laser-circle methods
        lbl_laser_spot.setWordWrap(True)
        lbl_laser_spot.setStyleSheet("color: gray;")
        grp3_layout.addRow(lbl_laser_spot)
        btn_laser_spot = QPushButton("Show Laser Spot")
        self._btn_laser_spot = btn_laser_spot   # Phase-B: read by _toggle_laser_circle method
        btn_laser_spot.setCheckable(True)
        btn_laser_spot.setToolTip(
            "Draw a draggable green circle the size of the diffraction-limited "
            "laser spot (1.22·λ/NA). Drag it over a cell to compare the Raman "
            "footprint to the cell.")
        grp3_layout.addRow(btn_laser_spot)

        btn_err_circle.toggled.connect(self._toggle_err_circle)

        # ---- Laser-spot circle: Airy-disk diameter = 1.22·λ/NA --------------
        laser_obj_combo.currentIndexChanged.connect(
            lambda *_: self._on_laser_obj_changed())
        na_edit.editingFinished.connect(
            lambda: (self._refresh_laser_label(), self._update_laser_circle()))
        btn_laser_spot.toggled.connect(self._toggle_laser_circle)
        self._refresh_laser_label()

        cov_layout.insertWidget(1, grp3)
