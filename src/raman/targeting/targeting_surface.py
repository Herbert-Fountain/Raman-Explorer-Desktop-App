"""_TargetingSurface — the shared self-surface of the TargetingWindow mixins.

The six subsystem mixins (Segmentation/Acquisition/Registration/Gating/Display/Session)
are verbatim-extracted from the old TargetingWindow god-class; they READ ~35 attributes
and CALL ~52 sibling methods that are actually defined on OTHER mixins or on the window
core. None of that resolves for mypy when each mixin is checked in isolation. Each mixin
inherits this Protocol UNDER ``TYPE_CHECKING`` only, so mypy sees the full surface while
runtime MRO/behaviour is unchanged.

Pattern each mixin uses (runtime-neutral)::

    from typing import TYPE_CHECKING
    if TYPE_CHECKING:
        from raman.targeting.targeting_surface import _TargetingSurface
        _Base = _TargetingSurface
    else:
        _Base = object

    class AcquisitionMixin(_Base):
        ...
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Protocol

if TYPE_CHECKING:  # all annotations are PEP 563 strings, so none of this runs at runtime
    from pathlib import Path

    import napari
    import pyqtgraph as pg
    from qtpy.QtCore import QTimer
    from qtpy.QtWidgets import (
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFormLayout,
        QGraphicsPathItem,
        QLabel,
        QLineEdit,
        QListWidget,
        QPlainTextEdit,
        QPushButton,
        QSlider,
        QSpinBox,
        QTableWidget,
        QVBoxLayout,
        QWidget,
    )

    from raman.app.bridges import ExploreDataSource
    from raman.app.drop_widget import _DropWidget
    from raman.core.app_state import AppState
    from raman.core.canvas_click import CanvasClickDispatcher


class _TargetingSurface(Protocol):
    """Structural surface every TargetingWindow mixin may assume about ``self``.

    Attributes are the UNION of the 123 ``self._X`` assignments in targeting_window.py
    and the attrs each mixin reads (the reads are a subset). Methods are the union of the
    cross-mixin calls; signatures are permissive on purpose — the aim is only to silence
    "has no attribute" / "unresolved" errors, not to type-check the call sites.
    """

    # ── ctor-injected core (__init__) ───────────────────────────────────────────
    _cfg: dict[str, Any]                       # config mapping: _cfg["targeting"][...], _cfg.get("maps")
    _root: Path                                # project root (cfg_path.parent.parent); used as str(self._root)
    _viewer: "napari.Viewer"                   # napari has no stubs -> effectively Any
    _qtimer: type["QTimer"]                    # holds the CLASS (QTimer.singleShot(...)), not an instance
    _drop_widget: type["_DropWidget"]          # holds the CLASS; instantiated as _DropWidget(on_drop=...)
    _explore_source: "ExploreDataSource"       # .autobuild() / .get_art()
    _targeting_session_ops: dict[str, Any]     # op registry: _targeting_session_ops["save"] = ...
    _targeting_setup_windows: list[tuple[Any, Any]]  # (central, plot) tuples; append + [0][0]
    _targeting_shared: dict[str, Any]          # shared-bridge dict
    _compute_results_snapshot: Callable[..., Any]    # ctor-injected callable (NOT a method stub)
    _results_embcache_path: Callable[..., Any]       #   "        "
    _results_snapshot_csv: Callable[..., Any]        #   "        "

    # ── session / geometry state ────────────────────────────────────────────────
    _state: "AppState"                         # dict-view AppState: .get/.setdefault/[]/.analysis + item-assign
    _CORNER_LABELS: list[str]                  # class-const copy of landmarks.CORNER_LABELS

    # ── top-level widgets ───────────────────────────────────────────────────────
    _central: "_DropWidget"                    # the composed central widget (parent for dialogs)
    _plot: "pg.PlotWidget"

    # ── labels ──────────────────────────────────────────────────────────────────
    _lbl_cov_counts: "QLabel"
    _lbl_bf_filename: "QLabel"
    _lbl_bf_scale: "QLabel"
    _lbl_next_corner: "QLabel"
    _lbl_acq_total: "QLabel"
    _lbl_acq_bands_note: "QLabel"
    _lbl_acq_sens_hdr: "QLabel"
    _lbl_blank_count: "QLabel"
    _lbl_seg_count: "QLabel"
    _lbl_readouts: "QLabel"
    _lbl_fit_accuracy: "QLabel"
    _lbl_accuracy_limit: "QLabel"              # RegistrationMixin: how far the limit reaches, cells kept
    _accuracy_limit_spin: "QDoubleSpinBox"     # Acquisition reads it; SessionMixin saves and restores it
    _slide_regions_btn: "QPushButton"          # SlideRegionsMixin
    _slide_regions_save_btn: "QPushButton"     # SlideRegionsMixin
    _slide_regions_summary_lbl: "QLabel"       # SlideRegionsMixin
    _slide_regions_coverage_lbl: "QLabel"      # SlideRegionsMixin
    # The well diameter the operator states, which is this slide's ruler: SlideRegionsMixin derives
    # image_um_per_px from it, and SessionMixin saves and restores the millimetres.
    _slide_wells_diameter_mm: "QDoubleSpinBox"  # SlideRegionsMixin + SessionMixin
    _lbl_fb_status: "QLabel"
    _lbl_focus_accuracy: "QLabel"
    _lbl_laser_spot: "QLabel"
    _nuc_status: "QLabel"
    _export_preview_lbl: "QLabel"
    _export_gate_warning_lbl: "QLabel"      # orange targeting-gate warnings under the export preview

    # ── buttons ─────────────────────────────────────────────────────────────────
    _btn_export_remaining: "QPushButton"
    _btn_excl_nonuc: "QPushButton"
    _btn_err_circle: "QPushButton"            # checkable
    _btn_accuracy_limit: "QPushButton"        # checkable; Show Accuracy Limit
    _export_btn: "QPushButton"
    _tgl_bf: "QPushButton"                    # checkable; backs the "Show" checkboxes, NOT in any layout
    _chk_show_bf: "QCheckBox"                 # "Show" beside the bright field's file; mirrors _tgl_bf
    _tgl_fl_channels: "dict[str, QPushButton]"   # cid -> checkable layer toggle backing its "Show"; not in a layout
    _btn_flip_h: "QPushButton"               # checkable
    _btn_flip_v: "QPushButton"               # checkable
    _btn_rotate_fl: "QPushButton"
    _btn_reset_fl_align: "QPushButton"
    _btn_auto_fl_align: "QPushButton"
    _btn_compute_readouts: "QPushButton"
    _btn_remove_bf: "QPushButton"
    _btn_laser_spot: "QPushButton"           # checkable

    # ── checkboxes ──────────────────────────────────────────────────────────────
    _chk_exclude_mode: "QCheckBox"
    _chk_region_mode: "QCheckBox"
    _chk_include_mode: "QCheckBox"
    _chk_blank_mode: "QCheckBox"
    _chk_excl: "QCheckBox"
    _chk_cell_edit: "QCheckBox"
    _chk_scalebar: "QCheckBox"
    _lbl_scale_bar_refused: "QLabel"
    _chk_nuc_edit: "QCheckBox"
    _chk_preview_pts: "QCheckBox"
    _chk_include_failed_pts: "QCheckBox"     # "Include Points That Fail QC" (A-G layout; default off)
    _chk_show_bands: "QCheckBox"
    _chk_band_click: "QCheckBox"
    _chk_flatfield: "QCheckBox"
    _chk_fl_advanced: "QCheckBox"            # "Show Advanced Options"; ticked + locked while an option is in use

    # ── spin / combo / line-edit / slider / list / table / text inputs ──────────
    _laser_power_spin: "QDoubleSpinBox"
    _integration_spin: "QDoubleSpinBox"
    _sb_um: "QDoubleSpinBox"
    _pxsz_spin: "QDoubleSpinBox"
    _imaging_obj_combo: "QComboBox"
    _imaging_bin_spin: "QSpinBox"
    _imaging_zoom_spin: "QDoubleSpinBox"
    _imaging_scale_form: "QFormLayout"       # objective / binning / zoom rows (binning + zoom hidden at 1)
    _band_tol_spin: "QDoubleSpinBox"
    _accum_spin: "QSpinBox"
    _sb_thick: "QSpinBox"
    _sb_font: "QSpinBox"
    _blank_spin: "QSpinBox"
    _pts_per_cell_spin: "QSpinBox"
    _max_per_well_spin: "QSpinBox"            # cells to collect per well (0 = every cell)
    _max_per_well_hint: "QLabel"              # the grey "type a number, for example 500" line under it
    _focal_tile_spin: "QSpinBox"              # hidden / legacy
    _spn_fl_dx: "QSpinBox"               # FL-to-BF alignment nudge, X, in full-res pixels
    _spn_fl_dy: "QSpinBox"               # FL-to-BF alignment nudge, Y, in full-res pixels
    _seg_mosaic_diam: "QSpinBox"         # cell diameter in pixels (what Cellpose receives; 0 = auto)
    _seg_mosaic_diam_um: "QDoubleSpinBox"  # same diameter in µm — the operator-facing physical anchor
    _seg_running: bool                   # a segmentation worker is in flight (UI lock)
    _seg_flow_thr: "QDoubleSpinBox"      # Cellpose flow_threshold — shape tolerance
    _seg_prob_thr: "QDoubleSpinBox"      # Cellpose cellprob_threshold — detection threshold
    _chk_seg_clahe: "QCheckBox"          # CLAHE bright-field enhancement (segmentation only)
    _seg_clahe_clip: "QDoubleSpinBox"    # CLAHE clip strength
    _chk_seg_by_region: "QCheckBox"      # segment each coverslip region on its own crop
    _chk_unlock_wells: "QCheckBox"       # Unlock Well Outline; unticked = locked (the default)
    _place_by_hand_btn: "QPushButton"    # Place Circle by Hand (one-well panel only): the red circle to place
    _seg_scope_combo: "QComboBox"        # "Apply to": All wells ("") or one named well's id
    _seg_scope_row: "QWidget"            # the "Apply to" row, shown only on a slide with named wells
    _seg_input_combo: "QComboBox"        # segment on bright field / fluorescence / both
    _seg_fl_channel_combo: "QComboBox"   # which loaded color "Segment on" fluorescence uses (cid data)
    _seg_fl_choice: "str | None"         # the operator's chosen segmentation color (cid), kept across reloads
    _gate_channel_combo: "QComboBox"     # "Gate used for targeting": None or the gated color's cid
    _export_cells_combo: "QComboBox"     # "Cells to export": All cells in the well (default) / one focal band
    _seg_model_combo: "QComboBox"        # cellpose-SAM (in-app) vs cyto3 (cellpose-3 sidecar)
    _acq_obj_combo: "QComboBox"
    _bc_target_combo: "QComboBox"
    _ff_method_combo: "QComboBox"
    _laser_obj_combo: "QComboBox"
    _out_csv_edit: "QLineEdit"
    _na_edit: "QLineEdit"
    _sld_opacity: "QSlider"                  # the Display channel's opacity (shows _opacity_vals[channel])
    _sld_bright: "QSlider"
    _sld_contrast: "QSlider"
    _band_list: "QListWidget"
    _tbl_acq_bands: "QTableWidget"
    _tbl_acq_sens: "QTableWidget"
    _status_box: "QPlainTextEdit"
    _lm_table_l: "QVBoxLayout"
    _fl_row_widgets: "dict[str, dict[str, Any]]"   # cid -> {"add","remove","file","name","mode","gate","details"}
    _fl_load_gen: "dict[str, int]"       # cid -> generation of that row's latest load (a Remove bumps it)
    _fl_align_combo: "QComboBox"         # "Aligning channel": the color rotate / offset / reset act on
    _fl_advanced_box: "QWidget"          # the alignment + flat-field block behind "Show Advanced Options"

    # ── pyqtgraph scene items ───────────────────────────────────────────────────
    _fl_items: "dict[str, pg.ImageItem]"       # cid -> FL overview item (z 2.0 + 0.1*cid)
    _coverage_item: "pg.ImageItem"
    _band_overlay_item: "pg.ImageItem"
    _bf_item: "pg.ImageItem"
    _bf_detail: "pg.ImageItem"
    _fl_details: "dict[str, pg.ImageItem]"     # cid -> full-res FL zoom-in item (z 3.0 + 0.1*cid)
    _nucleus_overlay_item: "pg.ImageItem"
    _band_sel_edge_item: "pg.PlotCurveItem"
    _region_polys_item: "pg.PlotCurveItem"
    _include_polys_item: "pg.PlotCurveItem"
    _region_draw_line: "pg.PlotCurveItem"
    _cell_sel_item: "pg.PlotCurveItem"
    _mosaic_outlines_item: "pg.PlotCurveItem"
    _mosaic_manual_outlines_item: "pg.PlotCurveItem"
    _mosaic_flagged_outlines_item: "pg.PlotCurveItem"
    _mosaic_excl_outlines_item: "pg.PlotCurveItem"
    _mosaic_region_outlines_item: "pg.PlotCurveItem"
    _polygon_item: "pg.PlotCurveItem | None"          # the ONLY Optional item (None in the except branch)
    _corners_item: "pg.ScatterPlotItem"
    _region_draw_dots: "pg.ScatterPlotItem"
    _nucleus_points_item: "pg.ScatterPlotItem"
    _mosaic_cells_item: "pg.ScatterPlotItem"
    _sample_pts_item: "pg.ScatterPlotItem"
    _mosaic_excl_dots_item: "pg.ScatterPlotItem"
    _mosaic_region_dots_item: "pg.ScatterPlotItem"
    _cells_item: "pg.ScatterPlotItem"
    _blanks_item: "pg.ScatterPlotItem"
    _ts_blanks: "pg.ScatterPlotItem"
    _scalebar_text: "pg.TextItem"
    _laser_circle: "pg.CircleROI"
    _err_circle: "pg.CircleROI"
    _scalebar_roi: "pg.ROI"                    # concrete type is a method-local _ScaleBarROI(pg.ROI) -> widened

    # ── QGraphicsPathItem overlays ──────────────────────────────────────────────
    _nucleus_outline_item: "QGraphicsPathItem"
    _nucleus_manual_item: "QGraphicsPathItem"
    _nuc_sel_item: "QGraphicsPathItem"
    _cell_fill_items: "dict[str, QGraphicsPathItem]"  # per-STATUS fills; mutated in place

    # ── misc / dispatchers / scalars ────────────────────────────────────────────
    _click_dispatcher: "CanvasClickDispatcher"
    _laser_nm: float
    _lm_row_widgets: list[Any]                 # parallel to _state["landmarks"]; mutated in place
    _ld_resyncers: list[Callable[..., Any]]    # resync callbacks; .append()ed in place
    _bc_vals: dict[str, list[int]]             # {"bf", "fl0", "fl1", "fl2"} -> [b, c]; mutated in place
    _opacity_vals: dict[str, int]              # same keys -> Display opacity in percent; mutated in place
    _region_inprog: dict[str, Any]             # {"verts": [...]} in-progress draw buffer
    _lod_detail_region: dict[str, Any]         # {"box": ...} level-of-detail state

    # ── Optimal Sensor Placement experiment (SensorPlacementMixin) ──────────────
    _grp_sensor: "QGroupBox"
    _chk_sensor_select_mode: "QCheckBox"
    _chk_sensor_region: "QCheckBox"
    _chk_sensor_show: "QCheckBox"
    _sensor_spacing_spin: "QDoubleSpinBox"
    _sensor_margin_spin: "QDoubleSpinBox"
    _sensor_setz_spin: "QDoubleSpinBox"
    _lbl_sensor_band: "QLabel"
    _lbl_sensor_sel: "QLabel"
    _lbl_sensor_counts: "QLabel"
    _lbl_sensor_budget: "QLabel"
    _lbl_sensor_power: "QLabel"
    _lbl_sensor_warn: "QLabel"
    _btn_sensor_export: "QPushButton"
    _btn_sensor_import: "QPushButton"
    _sensor_grid_item: "pg.ScatterPlotItem"
    _sensor_sel_item: "pg.ScatterPlotItem"
    _sensor_selected_ids: list                 # picked cell ids (D1); mutated in place
    _sensor_grids: dict                        # {cell_id: [(x, y), ...]} last generated
    _sensor_grid_cache: dict                   # memo keyed by (cid, spacing_px, margin_px, lattice, jitter)
    def _build_sensor_placement_section(self, *args: Any, **kwargs: Any) -> Any: ...   # window core calls it
    def _wire_sensor_mutual_exclusion(self, *args: Any, **kwargs: Any) -> Any: ...     # window core calls it
    def _click_sensor_select(self, *args: Any, **kwargs: Any) -> Any: ...              # dispatcher handler
    def _refresh_grid_preview(self, *args: Any, **kwargs: Any) -> Any: ...             # SessionMixin restore calls it
    def _refresh_sensor_after_scale_change(self, *args: Any, **kwargs: Any) -> Any: ...   # RegistrationMixin calls it
    def _laser_spot_diam_um(self, *args: Any, **kwargs: Any) -> Any: ...               # RegistrationMixin
    def _now_stamp(self, *args: Any, **kwargs: Any) -> Any: ...                        # AcquisitionMixin
    def _git_commit_stamp(self, *args: Any, **kwargs: Any) -> Any: ...                 # AcquisitionMixin
    def _fiducial_labels(self, *args: Any, **kwargs: Any) -> Any: ...                  # AcquisitionMixin
    def _pick_cell(self, *args: Any, **kwargs: Any) -> Any: ...                        # SegmentationMixin

    # ── cross-mixin methods (defined on sibling mixins / window core) ───────────
    # Permissive signatures: goal is only to resolve the cross-mixin CALLS.
    def _log(self, *args: Any, **kwargs: Any) -> Any: ...
    def _mark_dirty(self, *args: Any, **kwargs: Any) -> Any: ...    # SessionMixin; unsaved-changes flag
    def _mark_clean(self, *args: Any, **kwargs: Any) -> Any: ...    # SessionMixin; called on save/load
    def _mark_clean_if_unedited(self, *args: Any, **kwargs: Any) -> Any: ...   # SessionMixin
    def _savable_revision(self, *args: Any, **kwargs: Any) -> Any: ...         # SessionMixin
    def _update_window_title(self, *args: Any, **kwargs: Any) -> Any: ...   # SessionMixin
    def _show_loading(self, *args: Any, **kwargs: Any) -> Any: ...
    def _hide_loading(self, *args: Any, **kwargs: Any) -> Any: ...
    def _corner_count(self, *args: Any, **kwargs: Any) -> Any: ...
    def _corner_pts(self, *args: Any, **kwargs: Any) -> Any: ...
    def _read_stage_pairs(self, *args: Any, **kwargs: Any) -> Any: ...
    def _load_band_result(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin
    def _fl_label_to_name(self, *args: Any, **kwargs: Any) -> Any: ...
    def _fl_cid_to_name(self, *args: Any, **kwargs: Any) -> Any: ...   # GatingMixin; used by _fl_label_to_name
    def _refresh_seg_fl_channel_combo(self, *args: Any, **kwargs: Any) -> Any: ...  # SegmentationMixin
    def _apply_found_wells(self, *args: Any, **kwargs: Any) -> Any: ...    # SlideRegionsMixin; Segment Cells places a well
    def _well_record(self, *args: Any, **kwargs: Any) -> Any: ...          # SlideRegionsMixin (static)
    def _put_hand_circle(self, *args: Any, **kwargs: Any) -> Any: ...      # SlideRegionsMixin; Segment Cells' red circle
    def _place_single_well_now(self, *args: Any, **kwargs: Any) -> Any: ...   # SegmentationMixin
    def _reset_export_cells(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; DisplayMixin calls it
    def _on_segment_cells_pressed(self, *args: Any, **kwargs: Any) -> Any: ...  # SegmentationMixin
    def _sync_seg_model_controls(self, *args: Any, **kwargs: Any) -> Any: ...  # SegmentationMixin
    def _point_list_out_path(self, *args: Any, **kwargs: Any) -> Any: ...      # AcquisitionMixin; SensorPlacement too
    def _hand_to_witec(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; SensorPlacement copies its grid
    def _report_witec_handoff(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin
    def _sync_slide_wells_mode(self, *args: Any, **kwargs: Any) -> Any: ...    # SlideRegionsMixin; Display calls it
    def _experiment_on_the_bus(self, *args: Any, **kwargs: Any) -> Any: ...    # DisplayMixin; SlideRegions too
    def _ask_which_well_this_image_is(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _name_the_one_well(self, *args: Any, **kwargs: Any) -> Any: ...        # SlideRegionsMixin; on filing
    def _follow_the_filed_well(self, *args: Any, **kwargs: Any) -> Any: ...    # SlideRegionsMixin; filed/opened
    def _renaming_exported_circle_question(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin
    def _reset_seg_scope_quietly(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin; BF load
    def _accuracy_region(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; Registration + SensorPlacement
    def _accuracy_limit_um(self, *args: Any, **kwargs: Any) -> Any: ...  # AcquisitionMixin
    def _redraw_accuracy_limit(self, *args: Any, **kwargs: Any) -> Any: ...   # RegistrationMixin; Acquisition + Session
    def _on_seg_fl_channel_chosen(self, *args: Any, **kwargs: Any) -> Any: ...     # SegmentationMixin
    def _set_gate_channel(self, *args: Any, **kwargs: Any) -> Any: ...          # GatingMixin
    def _refresh_gate_channel_combo(self, *args: Any, **kwargs: Any) -> Any: ...  # GatingMixin; Acquisition + Segmentation call it
    def _open_gate_dialog(self, *args: Any, **kwargs: Any) -> Any: ...          # GatingMixin; a color row's Gate button
    def _gate_warning_text(self, *args: Any, **kwargs: Any) -> Any: ...         # AcquisitionMixin
    def _refresh_export_gate_warning(self, *args: Any, **kwargs: Any) -> Any: ...  # AcquisitionMixin; Display calls it after a nudge/rotation
    def _refresh_nucleus_points(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_segment_lock(self, *args: Any, **kwargs: Any) -> Any: ...   # SegmentationMixin; called by Acquisition + Session
    def _refresh_cell_edit_lock(self, *args: Any, **kwargs: Any) -> Any: ...  # SegmentationMixin; paired with the segment lock
    def _toggle_cell_edit(self, *args: Any, **kwargs: Any) -> Any: ...        # SegmentationMixin; the cell-edit lock disarms through it
    def _refresh_round_ui(self, *args: Any, **kwargs: Any) -> Any: ...       # AcquisitionMixin; called by Session + the window core
    def _reconcile_interrupted_round(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; called by Session on load
    def _on_append_acquisition(self, *args: Any, **kwargs: Any) -> Any: ...        # AcquisitionMixin; the Append Acquisition button
    def _record_outgoing_calibration(self, *args: Any, **kwargs: Any) -> Any: ...  # AcquisitionMixin; audit before clear
    def _on_round_include_toggled(self, *args: Any, **kwargs: Any) -> Any: ...    # AcquisitionMixin; a round's "Show" checkbox
    def _refresh_rounds_table(self, *args: Any, **kwargs: Any) -> Any: ...        # AcquisitionMixin; the per-round include table
    def _round_ids_included(self, *args: Any, **kwargs: Any) -> Any: ...          # AcquisitionMixin (staticmethod)
    def _locked_scale_note(self, *args: Any, **kwargs: Any) -> Any: ...           # AcquisitionMixin
    def _landmark_frame_block(self, *args: Any, **kwargs: Any) -> Any: ...        # AcquisitionMixin; the one reader of the export frame interlock's state (SensorPlacement calls it)
    _RT_COLUMNS: tuple                  # rounds-table column spec (name, width), set in the panel build
    _rounds_hdr: "QWidget"             # rounds-table header row
    _rounds_table: "QWidget"          # rounds-table body container
    _rounds_table_l: "QVBoxLayout"    # its row layout, rebuilt by _refresh_rounds_table
    _round_checks: dict               # session_id -> its "Show" QCheckBox
    def _clear_all_landmarks(self, *args: Any, **kwargs: Any) -> Any: ...         # RegistrationMixin; called by Append Acquisition
    def _interleave_warning(self, *args: Any, **kwargs: Any) -> Any: ...           # AcquisitionMixin (P2-2)
    def _show_coverage_image(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_layer_display(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_cov_counts(self, *args: Any, **kwargs: Any) -> Any: ...
    def _sessions_dir(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_export_preview(self, *args: Any, **kwargs: Any) -> Any: ...
    def _show_mosaic_cells(self, *args: Any, **kwargs: Any) -> Any: ...
    _mosaic_measured_dots_item: Any
    _mosaic_measured_outlines_item: Any
    def _rerender_coverage(self, *args: Any, **kwargs: Any) -> Any: ...
    def _invalidate_sample_pts_cache(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_well_geometry_changed(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; A-G wall
    def _measurement_um_per_px(self, *args: Any, **kwargs: Any) -> Any: ...
    def _point_layout(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin; A-G or spread
    def _include_failed_points(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin
    def _sample_points_variant(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin
    def _point_on_cell(self, *args: Any, **kwargs: Any) -> Any: ...
    def _ensure_blank_labels(self, *args: Any, **kwargs: Any) -> Any: ...
    def _recompute_spatial_gates(self, *args: Any, **kwargs: Any) -> Any: ...
    def _redraw_region_inprog(self, *args: Any, **kwargs: Any) -> Any: ...
    def _default_cell_diam_px(self, *args: Any, **kwargs: Any) -> Any: ...
    def _seg_pixel_size_um(self, *args: Any, **kwargs: Any) -> Any: ...
    def _sync_px_diam_from_um(self, *args: Any, **kwargs: Any) -> Any: ...
    def _sync_um_diam_from_px(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_seg_diam_um_changed(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_seg_diam_px_changed(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_pixel_size_changed_for_diam(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_seg_model_changed(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_well_slide_seg_defaults(self, *args: Any, **kwargs: Any) -> Any: ...  # SegmentationMixin
    def _acquired_points_disp(self, *args: Any, **kwargs: Any) -> Any: ...
    def _rebuild_fl_rows(self, *args: Any, **kwargs: Any) -> Any: ...
    def _remove_bf(self, *args: Any, **kwargs: Any) -> Any: ...
    def _remove_fl_channel(self, *args: Any, **kwargs: Any) -> Any: ...        # DisplayMixin
    # The "This Image Is:" row under the file name. SessionMixin calls it after a restore so the
    # control shows the answer the manifest carried, rather than whatever the last image left on it.
    def _sync_image_layout_row(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _on_imaging_scale_changed(self, *args: Any, **kwargs: Any) -> Any: ...
    def _repaint_well_overlays(self, *args: Any, **kwargs: Any) -> Any: ...
    def _reset_fl_controls(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_readouts_indicator(self, *args: Any, **kwargs: Any) -> Any: ...
    def _redraw_region_polys(self, *args: Any, **kwargs: Any) -> Any: ...
    def _redraw_include_polys(self, *args: Any, **kwargs: Any) -> Any: ...
    # The exclusions_log.csv audit writer; SlideRegionsMixin records a well-membership change through it
    def _append_region_log(self, *args: Any, **kwargs: Any) -> Any: ...              # GatingMixin
    # ...and its per-cell rows; SegmentationMixin audits the decisions a one-well re-segmentation withdraws
    def _append_exclusion_logs(self, *args: Any, **kwargs: Any) -> Any: ...          # GatingMixin
    def _do_reset_corners(self, *args: Any, **kwargs: Any) -> Any: ...
    def _update_corner_ui(self, *args: Any, **kwargs: Any) -> Any: ...
    def _place_scalebar_text(self, *args: Any, **kwargs: Any) -> Any: ...
    def _sync_scale_bar_controls(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_scale_bar(self, *args: Any, **kwargs: Any) -> Any: ...
    def _read_bf_arrays(self, *args: Any, **kwargs: Any) -> Any: ...
    def _read_fl_arrays(self, *args: Any, **kwargs: Any) -> Any: ...
    def _read_fl_channel(self, *args: Any, **kwargs: Any) -> Any: ...          # DisplayMixin (one color's tiff)
    def _read_fl_channel_legacy(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin (schema-3 max-merge)
    def _apply_bf_loaded(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_fl_channel_loaded(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _load_fl_channel_async(self, *args: Any, **kwargs: Any) -> Any: ...    # DisplayMixin
    def _on_load_fl_channel(self, *args: Any, **kwargs: Any) -> Any: ...       # DisplayMixin
    def _apply_scan_from_path(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_fl_status(self, *args: Any, **kwargs: Any) -> Any: ...
    def _show_fl_channel(self, *args: Any, **kwargs: Any) -> Any: ...          # DisplayMixin
    def _clear_fl_channel_items(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _fl_item_pair(self, *args: Any, **kwargs: Any) -> Any: ...             # DisplayMixin
    def _refresh_fl_row(self, *args: Any, **kwargs: Any) -> Any: ...           # DisplayMixin; GatingMixin calls it
    def _aligning_cid(self, *args: Any, **kwargs: Any) -> Any: ...             # DisplayMixin
    def _on_aligning_channel_changed(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _place_fl_channel_items(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin (nudge: setRect only)
    def _on_fl_name_edited(self, *args: Any, **kwargs: Any) -> Any: ...        # GatingMixin
    def _on_fl_mode_changed(self, *args: Any, **kwargs: Any) -> Any: ...       # GatingMixin
    def _on_remove_debris(self, *args: Any, **kwargs: Any) -> Any: ...      # GatingMixin
    def _on_restore_debris(self, *args: Any, **kwargs: Any) -> Any: ...     # GatingMixin
    def _build_remove_debris_section(self, *args: Any, **kwargs: Any) -> Any: ...   # TargetingWindow
    def _set_debris_progress(self, *args: Any, **kwargs: Any) -> Any: ...   # TargetingWindow; GatingMixin drives it
    def _set_debris_reason(self, *args: Any, **kwargs: Any) -> Any: ...   # TargetingWindow; GatingMixin drives it
    def _apply_view_flip(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_view_rot(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_view_orient(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_bc_target_changed(self, *args: Any, **kwargs: Any) -> Any: ...
    def _apply_bc(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_toggle_layers(self, *args: Any, **kwargs: Any) -> Any: ...
    def _on_layer_show_checkbox(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _sync_layer_show_checkboxes(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _build_bf_show_checkbox(self, *args: Any, **kwargs: Any) -> Any: ...   # TargetingWindow
    def _composite_fl_detail(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _fl_offset(self, *args: Any, **kwargs: Any) -> Any: ...             # DisplayMixin
    def _nudge_fl(self, *args: Any, **kwargs: Any) -> Any: ...             # DisplayMixin
    def _reset_fl_alignment(self, *args: Any, **kwargs: Any) -> Any: ...   # DisplayMixin
    def _auto_align_fl(self, *args: Any, **kwargs: Any) -> Any: ...        # DisplayMixin
    def _apply_auto_alignment(self, *args: Any, **kwargs: Any) -> Any: ... # DisplayMixin
    def _measure_fl_offset(self, *args: Any, **kwargs: Any) -> Any: ...    # DisplayMixin (static)
    def _sync_fl_offset_controls(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _sync_fl_advanced_options(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _opacity_pct(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _apply_opacity(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _sync_imaging_scale_rows(self, *args: Any, **kwargs: Any) -> Any: ...  # DisplayMixin
    def _clear_lod_detail(self, *args: Any, **kwargs: Any) -> Any: ...       # DisplayMixin
    def _fl_overview_visible(self, *args: Any, **kwargs: Any) -> Any: ...    # DisplayMixin
    def _resync_layer_panel(self, *args: Any, **kwargs: Any) -> Any: ...
    def _show_nucleus_overlay(self, *args: Any, **kwargs: Any) -> Any: ...
    def _clear_nucleus_overlay(self, *args: Any, **kwargs: Any) -> Any: ...
    def _compute_band_plan(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_band_list(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_band_overlay(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_focus_accuracy(self, *args: Any, **kwargs: Any) -> Any: ...   # AcquisitionMixin
    def _band_review_active(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_fit_accuracy(self, *args: Any, **kwargs: Any) -> Any: ...
    def _restate_scale_in_force(self, *args: Any, **kwargs: Any) -> Any: ...   # RegistrationMixin
    def _restore_fit_scale(self, *args: Any, **kwargs: Any) -> Any: ...        # SessionMixin
    def _warn_stored_debris_scale(self, *args: Any, **kwargs: Any) -> Any: ... # SessionMixin
    def _paint_image_scale_label(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin
    def _build_slide_regions_section(self, *args: Any, **kwargs: Any) -> Any: ...   # SlideRegionsMixin
    def _on_draw_slide_regions(self, *args: Any, **kwargs: Any) -> Any: ...         # SlideRegionsMixin
    def _on_save_slide_wells(self, *args: Any, **kwargs: Any) -> Any: ...           # SlideRegionsMixin
    def _refresh_slide_regions_summary(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin
    def _sync_seg_by_region_enabled(self, *args: Any, **kwargs: Any) -> Any: ...     # SlideRegionsMixin
    def _choose_seg_scope(self, *args: Any, **kwargs: Any) -> Any: ...               # SegmentationMixin
    def _apply_one_well_result(self, *args: Any, **kwargs: Any) -> Any: ...          # SegmentationMixin
    def _export_preview_held(self, *args: Any, **kwargs: Any) -> Any: ...            # AcquisitionMixin
    def _put_nucleus_overlay(self, *args: Any, **kwargs: Any) -> Any: ...            # SegmentationMixin
    def _lock_well_outlines_for_segmentation(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin
    def _reset_well_lock(self, *args: Any, **kwargs: Any) -> Any: ...                     # SlideRegionsMixin
    def _well_outlines_locked(self, *args: Any, **kwargs: Any) -> Any: ...                # SlideRegionsMixin
    def _apply_well_lock(self, *args: Any, **kwargs: Any) -> Any: ...                     # SlideRegionsMixin
    def _relock_well_outlines(self, *args: Any, **kwargs: Any) -> Any: ...                # SlideRegionsMixin
    def _slide_has_circles(self, *args: Any, **kwargs: Any) -> Any: ...              # SlideRegionsMixin
    def _outlines_left_out(self, *args: Any, **kwargs: Any) -> Any: ...              # SlideRegionsMixin
    def _on_add_region_box(self, *args: Any, **kwargs: Any) -> Any: ...              # SlideRegionsMixin
    def _on_place_region_boxes(self, *args: Any, **kwargs: Any) -> Any: ...          # SlideRegionsMixin
    def _band_rect(self, *args: Any, **kwargs: Any) -> Any: ...                      # SlideRegionsMixin
    def _add_region_box(self, *args: Any, **kwargs: Any) -> Any: ...                 # SlideRegionsMixin
    def _remove_region_box(self, *args: Any, **kwargs: Any) -> Any: ...              # SlideRegionsMixin
    def _clear_region_boxes(self, *args: Any, **kwargs: Any) -> Any: ...             # SlideRegionsMixin
    def _restore_region_boxes(self, *args: Any, **kwargs: Any) -> Any: ...           # SlideRegionsMixin
    def _sync_slide_regions_from_boxes(self, *args: Any, **kwargs: Any) -> Any: ...  # SlideRegionsMixin
    def _report_membership_change(self, *args: Any, **kwargs: Any) -> Any: ...        # SlideRegionsMixin
    def _renumber_region_rows(self, *args: Any, **kwargs: Any) -> Any: ...           # SlideRegionsMixin
    def _region_rects(self, *args: Any, **kwargs: Any) -> Any: ...                   # SlideRegionsMixin
    def _free_region_spot(self, *args: Any, **kwargs: Any) -> Any: ...               # SlideRegionsMixin
    def _slide_region_wells(self, *args: Any, **kwargs: Any) -> Any: ...             # SlideRegionsMixin
    def _fitted_mean_radius(self, *args: Any, **kwargs: Any) -> Any: ...             # SlideRegionsMixin
    def _bf_extent(self, *args: Any, **kwargs: Any) -> Any: ...                      # SlideRegionsMixin
    def _show_image_scale(self, *args: Any, **kwargs: Any) -> Any: ...               # SlideRegionsMixin
    def _restore_slide_regions(self, *args: Any, **kwargs: Any) -> Any: ...          # SessionMixin
    def _restore_slide_wells(self, *args: Any, **kwargs: Any) -> Any: ...            # SessionMixin
    def _rebuild_landmark_table(self, *args: Any, **kwargs: Any) -> Any: ...
    def _redraw_corners(self, *args: Any, **kwargs: Any) -> Any: ...
    def _update_dot_sizes(self, *args: Any, **kwargs: Any) -> Any: ...
    def _lod_update(self, *args: Any, **kwargs: Any) -> Any: ...
    def _refresh_blank_overlay(self, *args: Any, **kwargs: Any) -> Any: ...