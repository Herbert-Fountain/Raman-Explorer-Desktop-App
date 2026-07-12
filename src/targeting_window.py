"""targeting_window.py — the Targeting Setup mode (full-window) as a controller class (E13, stage D).

`TargetingWindow` is the extracted `napari_explorer.main()._open_targeting_setup_window` — at ~7800
lines and 200+ nested functions + 2 nested classes (`_ScaleBarROI`, `_NucSegSignals`),
by far the largest builder. It owns the Targeting Setup panel: bright-field load + display, cell/nucleus
segmentation and manual mask editing, FL channel gating, focal Z-banding, and the WITec point-list
export.

Extracted with the same size-safe, mechanically-provable transform as `ExploreWindow` (stage C): the
body is moved **verbatim** (every nested closure + class stays nested inside ``open()``, closing over
``open()``'s locals exactly as before), and only the capture surface changes. `symtable.get_frees()`
proved that surface is exactly 12 free vars, all read-only in scope:

    cfg, root, viewer, QTimer, _DropWidget, _explore_source, _targeting_session_ops,
    _targeting_setup_windows, _targeting_shared, _compute_results_snapshot,
    _results_embcache_path, _results_snapshot_csv

``open()`` opens with a capture-binding preamble rebinding all 12 from ``self`` to their original local
names, so the ~7800 lines below are byte-for-byte identical to the original. ``_targeting_setup_windows``
(the singleton registry) and ``_targeting_session_ops`` / ``_targeting_shared`` are injected BY
REFERENCE and mutated in place; the last three captures are the Results-mode helpers ``main()`` defines
after this function, injected as callables.

``main()`` constructs the instance after those Results helpers exist and keeps a thin
``_open_targeting_setup_window`` delegator (up where the function was) that closes over the instance —
so all call sites are unchanged.
"""
from __future__ import annotations

import targeting_geometry as _tgeo
from app_logging import get_logger as _get_logger

# Module-level logger. NOT named `_log`: open() defines a GUI-status closure `_log(msg, color=)`
# that would shadow it inside the builder, so the loud swallow sites use `_logger`
# (raman.targeting) - the Qt-free app-logging sink, safe from any closure or worker thread.
_logger = _get_logger("targeting")

# Target-dot on-screen sizing (read by _update_dot_sizes): the preferred screen diameter, and a cap
# at a fraction of the average cell so dots never balloon into blobs covering multiple cells.
_DOT_TARGET_SCREEN_PX = 9.0
_DOT_CELL_FRACTION_CAP = 0.5

# Overlay colours shared by the layer-display + exclusion overlays (Phase-B constant lift out of open()).
_EXCL_PURPLE = (170, 40, 220)     # user-excluded cells
_REGION_GREY = (150, 150, 150)    # region-of-interest outlines
# FL overlay colour map (name -> RGB); the LUT ramps alpha with intensity. Pure constant.
_FL_COLORS = {"blue": (40, 90, 255), "green": (0, 220, 0),
              "magenta": (230, 0, 230), "cyan": (0, 210, 210),
              "red": (255, 40, 40), "gray": (235, 235, 235)}

# Schema version STAMPED into every session we write (v3 adds the FL image + display settings).
# Its reader-side counterpart is ``session_io._KNOWN_SCHEMA_VERSION``, which flags a session written
# by a NEWER app. The two are separate constants and must be bumped together; see the roadmap note.
_SESSION_SCHEMA_VERSION = 3

# Hard-coded BL/TL/TR/BR stage coordinates (µm) for the "Fill test defaults (temp)" dev checkbox, which
# pre-populates the four landmark stage fields so the fit can be exercised without a real stage. Pure constant
# (Phase-B lift out of open()); consumed only by _on_toggle_test_defaults.
_STAGE_TEST_DEFAULTS = [
    (-531.7, -1506.4),   # BL
    (-531.6, 288.2),     # TL
    (1263.0, 287.9),     # TR
    (1263.0, -1506.4),   # BR
]


# --- Phase-B decomposition: pure leaf helpers lifted out of ``open()`` --------------------
# These seven were proven self-contained by ``symtable`` (zero free variables — they read
# nothing from ``open()``'s 7k-line scope, only their arguments + module globals), so they move
# to module scope with no behaviour change: the closures inside ``open()`` still resolve them as
# module globals exactly as before. Lifting them shrinks the god-method and makes the genuinely
# testable ones (``_lm_num`` the messy-paste parser, ``_band_of_index``) unit-testable in
# isolation without a Qt environment. See ``test_targeting_window_helpers.py``.

def _acq_fit_table(t):
    # Uniform row height; use sizeHintForRow as a fallback because rowHeight
    # can be 0 before the table is first laid out/shown.
    _rows = t.rowCount()
    _rh = t.rowHeight(0) or t.sizeHintForRow(0) or 24
    t.setFixedHeight(t.horizontalHeader().height()
                     + _rows * _rh + 2 * t.frameWidth() + 2)


# Dashes that a copy-paste can substitute for an ASCII hyphen-minus. U+2212 MINUS SIGN is what most
# UIs, PDFs and spreadsheets emit for a negative number, and the old regex simply did not match it —
# so a pasted stage coordinate of −636.1 µm silently parsed as +636.1 and moved that landmark by
# 1,272 µm. Normalized before any matching.
_LM_DASHES = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "‑": "-"})


def _lm_num(text):
    """Extract a numeric value from possibly-messy field/clipboard text (stray space/newline, or a
    label like ``'P6 13.78'``). Prefers a decimal token, else an integer. Returns None if there is no
    number **or if the text is ambiguous**. Shared by the stage X/Y and focus Z fields so a paste with
    stray characters still parses (a QDoubleValidator would reject the whole paste).

    These are STAGE COORDINATES in micrometres: they are fed to the pixel↔stage similarity fit, and
    every acquisition target this app writes is a bright-field pixel pushed through that transform. A
    mis-parse here does not look like corruption — it moves measured spots by a plausible amount. So
    this function refuses to guess. Where the old implementation silently returned the first integer
    run, it now returns None, and the caller (`_lm_stage_from_fields`) drops the landmark rather than
    fitting a wrong one. A missing landmark is visible; a wrong one is not.

    Refused as ambiguous (all of these previously returned a silently wrong number):

    ==============  =========  ==========================================================
    input           was        now
    ==============  =========  ==========================================================
    ``'8280,9'``    8280.0     None — decimal comma; 0.9 µm lost
    ``'1,234.5'``   234.5      None — digit-grouping comma; off by 1000 µm
    ``'8,280'``     8.0        None — grouping comma
    ``'3.2e3'``     3.2        None — scientific notation; off by 1000×
    ``'1.2.3'``     1.2        None — not a single number
    ``'−636.1'``    636.1      **-636.1** — U+2212 minus is now honoured, not dropped
    ==============  =========  ==========================================================

    Still parsed, unchanged: ``'13.78'``, ``'  13.78  '``, ``'P6 13.78'``, ``'x -3.5 y'``, ``'42'``,
    ``'-5'``, ``'+7'``, ``'5 then 3.14'`` (a decimal anywhere beats an earlier bare integer).
    """
    import re as _re_n
    t = (text or "").strip().translate(_LM_DASHES)
    if not t:
        return None
    for _pat in (r"[-+]?\d+\.\d+", r"[-+]?\d+"):
        m = _re_n.search(_pat, t)
        if m is None:
            continue
        s, e = m.span()
        after = t[e:e + 1]
        before = t[s - 1:s] if s else ""
        # A separator sitting between digits means the token we matched is only PART of the number:
        # "8280,9", "1,234.5", "1.2.3". Guessing which half is meant would move a landmark.
        if after in (",", ".") and t[e + 1:e + 2].isdigit():
            return None
        if before in (",", ".") and s >= 2 and t[s - 2:s - 1].isdigit():
            return None
        # Scientific notation: stage coordinates never use it, and truncating "3.2e3" to 3.2 is a
        # 1000x error. Refuse rather than interpret.
        if after in ("e", "E") and _re_n.match(r"[-+]?\d", t[e + 1:e + 3]):
            return None
        return float(m.group(0))
    return None


def _band_of_index(plan, i):
    """Band.index that input target i was assigned to (None if dropped)."""
    for _b in plan.bands:
        if i in _b.target_indices:
            return _b.index
    return None


def _reveal_folder(path):
    """Open the folder containing `path` in the file manager (Windows)."""
    try:
        import os as _os_rf
        _d = _os_rf.path.dirname(str(path)) or "."
        if _os_rf.path.isdir(_d):
            _os_rf.startfile(_d)
    except Exception:
        _logger.debug("folder reveal in file manager failed", exc_info=True)


def _exclusions_log_path():
    """Working path for the exclusions audit trail. Kept in a neutral,
    per-process temp file — NOT the WITec output folder — and bundled into
    the session zip on save (the session, not the export folder, is where
    this audit trail belongs); restored from the zip on session load."""
    import os as _osx, tempfile as _tf
    return _osx.path.join(
        _tf.gettempdir(), f"raman_explorer_exclusions_log_{_osx.getpid()}.csv")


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


def _sample_points_for_cell(cell, n):
    """Sample points to acquire *inside* one cell, in the cell's own coordinate frame (the SAME
    frame as ``cell['x'], cell['y']`` — its rasterised outline). Returns a list of ``(x, y)`` with
    the centre/body anchor first, so the caller feeds them through the identical pixel→stage
    conversion the centroid uses. ``n<=1`` or a cell without a usable outline falls back to the
    single centroid. Placement geometry is delegated to ``cell_sampling`` (radial for compact
    cells, medial-axis for spindly ones).

    MOVED here from ``napari_explorer`` (2026-07-09): the E13 extraction left this ``main()`` helper
    behind while the closures that call it (``_cached_sample_points`` + the preview/band/export
    paths below) moved into this module — so the references were dangling globals that raised
    ``NameError`` whenever those features ran (silently swallowed → the sample-points preview and
    those exports just did nothing). Defining it here as a real module global fixes them."""
    try:
        import cell_sampling as _cs
        return _cs.points_for_outline(cell.get("outline"),
                                      (cell["x"], cell["y"]), n)
    except Exception:
        return [(float(cell["x"]), float(cell["y"]))]


class TargetingWindow:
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
        self._targeting_session_ops = targeting_session_ops
        self._targeting_setup_windows = targeting_setup_windows
        self._targeting_shared = targeting_shared
        self._compute_results_snapshot = compute_results_snapshot
        self._results_embcache_path = results_embcache_path
        self._results_snapshot_csv = results_snapshot_csv

    # ------------------------------------------------------------------ #
    # Phase-B methods — converted from `_state`-only closures in open().  #
    # symtable proved each reads only `_state` from open()'s scope, so    #
    # they resolve self._state (the same AppState object) identically.    #
    # ------------------------------------------------------------------ #
    def _invalidate_sample_pts_cache(self):
        """Drop all cached preview geometry. Call on any mosaic_cells swap
        (re-segmentation or session load): cell ids are re-numbered from
        scratch, so old cached points would be reused for new geometry."""
        self._state["sample_pts_cache"] = {}

    def _band_index_at_pixel(self, x_px, y_px):
        """Band index at a BF pixel, or None if no plan / outside the hull."""
        import numpy as _np_bc
        import focal_bands as _fbx
        from registration import apply_similarity as _apsim
        bp = self._state.get("band_plan")
        if bp is None:
            return None
        stg = _apsim(bp["transform"], _np_bc.array([[x_px, y_px]], dtype=float))
        idx, inh = _fbx.band_index_field(stg, bp["surface"], bp["tolerance_um"],
                                         bp["z0_um"], bp["n_raw_bins"])
        if not bool(inh[0]):
            return None
        return int(idx[0])

    def _acquired_points_disp(self):
        """The Raman points actually acquired per cell, reconstructed from the
        band results (cell outline + sub-point index -> full-res BF position),
        as (x, y, None) with no nuclear/cytoplasm label yet. Cached in
        _state['acquired_points_disp']; returns [] if no band results."""
        cached = self._state.get("acquired_points_disp")
        if cached is not None:
            return cached
        out = []
        br = self._state.get("band_results")
        cells = self._state.get("mosaic_cells") or []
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
                    _mask = self._state.get("nucleus_mask")
                    if _mask is not None:
                        # Label each acquired point nuclear/cytoplasm against the
                        # current nucleus mask, so points recolor as soon as nuclei
                        # are segmented (no need to run the Ask analysis first).
                        _labs = _ncp.label_points(pos, _mask)
                        out = [(pos[k][0], pos[k][1], _labs.get(k)) for k in pos]
                    else:
                        out = [(pos[k][0], pos[k][1], None) for k in pos]
                except Exception as _ape:
                    _logger.debug(f"[points] acquired-point reconstruct skipped: {_ape}")
        self._state["acquired_points_disp"] = out
        return out

    def _confirm_band_recompute(self):
        """If mid-run export/collection tracking exists, WARN before a recompute
        that could renumber the bands and clear it. Returns True to proceed. No
        prompt on a first/fresh compute (nothing to lose)."""
        _exp = self._state.get("bands_exported") or set()
        _col = self._state.get("bands_collected") or set()
        if not (_exp or _col or (self._state.get("band_npts") or {})):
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

    def _acq_cells_and_bands(self):
        """(total_cells, bands) where bands = [(index, set_z_um, n_cells)] from
        the current band plan; or (n_included_cells, None) if no plan yet."""
        bp = self._state.get("band_plan")
        if bp is not None:
            band_cells = bp.get("band_cells") or {}
            zmap = {}
            try:
                zmap = {int(_b.index): float(_b.set_z_um)
                        for _b in bp["plan"].bands}
            except Exception:
                _logger.debug("band set-z map parse for acquisition estimate skipped", exc_info=True)
            bands = [(int(_bi), zmap.get(int(_bi), float("nan")), len(_cids))
                     for _bi, _cids in band_cells.items()]
            total = sum(len(_cids) for _cids in band_cells.values())
            return total, bands
        inc = [c for c in (self._state.get("mosaic_cells") or [])
               if not c.get("excluded")]
        return len(inc), None

    def _fl_name_for_index(self, idx):
        """Current display NAME for FL channel plane ``idx`` — widget text, else the persisted
        channel_names map, else the ``ch{idx}`` fallback. The stable KEY is ``_flc.cid(idx)``;
        the name is display-only (axis labels, dialog titles, export target names)."""
        for _ch in (self._state.get("fl") or {}).get("channels", []):
            if _ch.get("index") == idx:
                _nm = _ch["name_w"].text().strip()
                if _nm:
                    return _nm
                break
        _names = (self._state.get("fl") or {}).get("channel_names") or []
        if 0 <= idx < len(_names) and str(_names[idx]).strip():
            return str(_names[idx]).strip()
        return f"ch{idx}"

    def _ensure_band_field(self):
        """Evaluate the coarse band-index field ONCE per plan and cache it in
        _state['band_field']. The surface eval is the only expensive part;
        recolouring on click/collect reuses this cache so it stays snappy."""
        fld = self._state.get("band_field")
        if fld is not None:
            return fld
        import numpy as _np_bo
        import focal_bands as _fbx
        from registration import apply_similarity as _apsim
        bp = self._state.get("band_plan")
        bf = self._state.get("bf_img")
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
        self._state["band_field"] = fld
        return fld

    def _hide_loading(self):
        # Fully DISMISS and DESTROY the dialog rather than just hide()-ing it.
        # A reused QProgressDialog that is only hidden keeps its internal
        # force-show timer/state alive and can briefly re-appear when the
        # window is re-activated (e.g. after the monitor sleeps or you switch
        # back to the app) — the _RepaintOnWake filter's activate/show repaint
        # is enough to make a stale hidden dialog flash. reset() is its proper
        # dismissal; deleteLater() ensures no lingering hidden modal window.
        try:
            dlg = self._state.get("_load_dlg")
            if dlg is not None:
                self._state["_load_dlg"] = None
                dlg.reset()
                dlg.close()
                dlg.deleteLater()
        except Exception:
            _logger.debug("load dialog dismissal and destruction failed", exc_info=True)

    def _recompute_spatial_gates(self):
        """Re-derive each cell's exclusion from the saved gate sources so they
        COMPOSE correctly and are auditable. Precedence: a manual click-exclude
        is preserved; a "no_nucleus" exclusion persists ONLY while the cell still
        has no nucleus (positive nucleus evidence — e.g. a hand-drawn nucleus
        flipping its status off "none" — voids it, so an annotated cell re-enters
        acquisition/analysis); otherwise a cell is excluded if it is inside any
        EXCLUDE polygon, or (when any INCLUDE polygon exists) it is outside all of
        them. Idempotent — clearing one gate never wrongly re-includes a cell that
        is still gated out by another. Called after every gate change / re-segment
        AND after a nucleus edit (see _resync_after_nuc_edit)."""
        cells = self._state.get("mosaic_cells") or []
        if not cells:
            return
        import fl_channels as _flcg
        region_polys = self._state.get("region_polys") or []
        include_polys = self._state.get("include_polys") or []
        region_ids = set()
        for p in region_polys:
            region_ids |= _flcg.cells_in_polygon(cells, p)
        include_ids = None
        if include_polys:
            include_ids = set()
            for p in include_polys:
                include_ids |= _flcg.cells_in_polygon(cells, p)
        _nuc_status = self._state.get("nucleus_cell_status") or {}
        # Cells with POSITIVE nucleus evidence (any status other than "none"). int-keyed to
        # match _on_exclude_no_nucleus, because nucleus_cell_status keys may be JSON strings
        # after a session reload while the cell ids are ints.
        _has_nucleus = {int(k) for k, v in _nuc_status.items() if v != "none"}
        # Snapshot the cells currently excluded for "no_nucleus" so we can AUDIT the ones this
        # recompute frees (a nucleus gained via edit OR re-segmentation). Auditing HERE — the single
        # choke-point that actually frees them — keeps the provenance trail complete no matter which
        # caller triggered the recompute (nucleus edit, re-seg, or a later gate change).
        _was_no_nuc = [c for c in cells if c.get("excl_reason") == "no_nucleus"]
        for c in cells:
            reason = c.get("excl_reason")
            if reason == "manual":
                continue          # a manual click-exclude always wins + persists
            if reason == "no_nucleus" and int(c.get("id", -1)) not in _has_nucleus:
                continue          # still no nucleus -> the no-nucleus gate stays sticky
            # reason is region/outside_include/None, OR a no_nucleus cell that NOW has a nucleus
            # (e.g. hand-drawn) -> re-derive so the annotation is honored and the cell re-enters
            # acquisition + analysis, UNLESS a region/include gate still excludes it.
            cid = c.get("id")
            if cid in region_ids:
                c["excluded"] = True; c["excl_reason"] = "region"
            elif include_ids is not None and cid not in include_ids:
                c["excluded"] = True; c["excl_reason"] = "outside_include"
            else:
                c["excluded"] = False; c.pop("excl_reason", None)
        for c in _was_no_nuc:
            if not c.get("excluded"):
                self._append_exclusion_log(c, "restored_no_nucleus")   # provenance for the re-inclusion

    def _ensure_blank_labels(self):
        """Return the label mask, reconstructing it from the cell outlines (and
        caching it) when the single-tiff segmentation left _state['labels']
        unset. Used by auto-pick + the place-blank cell-safety check."""
        labels = self._state.get("labels")
        if (labels is None and self._state.get("mosaic_cells")
                and self._state.get("bf_img") is not None):
            try:
                from fl_channels import outlines_to_labels as _o2l
                labels = _o2l(self._state["mosaic_cells"],
                              self._state["bf_img"].shape[:2])
                self._state["labels"] = labels
            except Exception as _le:
                _logger.warning(f"[blanks] mask reconstruction failed: {_le}")
                labels = None
        return labels

    def _build_blank_targets(self, cal_transform):
        """Convert the PLACED blank pixel positions (_state['blank_px'], hand-
        picked or auto-picked in Targeting Setup) to stage-coordinate
        TargetPoints for the export — no recompute. Sets _state['_blank_diag']."""
        bpx = self._state.get("blank_px") or []
        if not bpx:
            self._state["_blank_diag"] = "no blanks placed"
            return []
        try:
            import targeting as _tg
            fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
            targets, _ids_t, _seq_t = _tg.build_blank_targets(
                bpx, cal_transform, fac,
                self._state.get("blank_ids") or [], int(self._state.get("blank_seq", 0)))
            self._state["blank_ids"] = _ids_t; self._state["blank_seq"] = _seq_t
            self._state["_blank_diag"] = f"{len(bpx)} blanks"
            return targets
        except Exception as _be:
            import traceback as _tb; _tb.print_exc()
            self._state["_blank_diag"] = f"blank error: {_be}"
            return []

    def _cached_sample_points(self, cell, n):
        """Memoized _sample_points_for_cell (see sample_pts_cache.py): full-res
        points keyed by (N, cell_id). First preview at a given N pays the
        compute; every later toggle (exclude, gate colour, band scope, show/hide)
        is a pure cache hit + the cheap ÷fac / brush re-apply."""
        import sample_pts_cache as _spc
        return _spc.cached_points(
            self._state.setdefault("sample_pts_cache", {}),
            cell, n, _sample_points_for_cell)

    def _next_landmark_to_place(self):
        """Index whose pixel the next image-click fills: the armed landmark
        (if still missing a pixel), else the first landmark without a pixel."""
        return _tgeo.next_landmark_to_place(self._state["landmarks"], self._state.get("active_landmark"))

    def _point_on_cell(self, x, y):
        """True if (x, y) full-res px falls inside any cell outline."""
        return _tgeo.point_on_cell(self._state.get("mosaic_cells") or [], x, y)

    def _pick_cell(self, x, y):
        return _tgeo.pick_cell(self._state.get("mosaic_cells") or [], x, y)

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

    def _live_band_blanks(self, bp):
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

        _bpx = self._state.get("blank_px") or []
        if not _bpx:
            # No blanks currently placed (removed since compute) → export none.
            return {}
        try:
            from registration import apply_similarity as _apsim_lb
            _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
            _bpix = _np_lb.array([[bx / _fac, by / _fac] for bx, by in _bpx],
                                 dtype=float)
            _bstg = _apsim_lb(bp["transform"], _bpix)
            _bb_idx, _bb_inh = _fbx_lb.band_index_field(
                _bstg, bp["surface"], float(bp["tolerance_um"]),
                float(bp["z0_um"]), int(bp["n_raw_bins"]))
            # Stable id per position (self-healing any length drift vs blank_px).
            _ids, _seq = _bid_lb.synced(self._state.get("blank_ids") or [], len(_bpx),
                                        int(self._state.get("blank_seq", 0)))
            self._state["blank_ids"] = _ids; self._state["blank_seq"] = _seq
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
            self._log(f"[bands] live blank re-bin failed ({_lbe}); using the "
                 "compute-time blank snapshot instead.", color="orange")
            return _from_snapshot()

    def _ensure_band_fill(self):
        """Build + cache the smoothed two-blue band FILL (dark = even band,
        light = odd; collected bands greyed). This does the expensive bilinear
        smoothing, so it is cached and only rebuilt when the plan or the
        collected set changes — NOT on selection. Returns (rgba, (W, H))."""
        cached = self._state.get("band_fill_rgba")
        if cached is not None:
            return cached
        import numpy as _np_bo
        from scipy.ndimage import zoom as _zoom
        fld = self._ensure_band_field()
        bp = self._state.get("band_plan")
        if fld is None or bp is None:
            return None
        G = fld["G"]
        idx = _np_bo.asarray(fld["idx"]).reshape(G, G)
        inh = _np_bo.asarray(fld["inh"]).reshape(G, G)
        in_band = _np_bo.isin(idx, _np_bo.array(
            sorted(bp["band_cells"].keys()) or [-1]))
        collected = self._state.get("bands_collected") or set()
        exported = self._state.get("bands_exported") or set()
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
            _logger.debug("bilinear upscale of band-fill overlay for smooth edges failed", exc_info=True)
        cached = (rgba, (fld["W"], fld["H"]))
        self._state["band_fill_rgba"] = cached
        return cached

    def _corner_count(self):
        """How many landmarks are complete (both pixel + stage)."""
        import landmarks as _lmk
        return _lmk.n_complete(self._state["landmarks"])

    def _corner_pts(self):
        """Pixel coords [[x, y], ...] of the COMPLETE landmarks, in order —
        the fit / draw / ROI sites consume this (name kept for those
        callers). Aligned with _read_stage_pairs()."""
        import landmarks as _lmk
        return [[float(lm["pixel"][0]), float(lm["pixel"][1])]
                for lm in _lmk.complete_landmarks(self._state["landmarks"])]

    def _read_stage_pairs(self):
        """[[x, y], …] stage µm for the COMPLETE landmarks (both pixel +
        stage), in the same order as _corner_pts(); None if fewer than 3."""
        import landmarks as _lmk
        comp = _lmk.complete_landmarks(self._state["landmarks"])
        if len(comp) < 3:
            return None
        return [[float(lm["stage"][0]), float(lm["stage"][1])] for lm in comp]

    def _focus_surface_or_none(self):
        """Fit a focus height map from the Z-complete landmarks (stage µm, z),
        in the SAME stage frame the export uses. Returns (surface, note) on
        success or (None, reason). Requires >=6 focus-Z landmarks."""
        import landmarks as _lmk
        import numpy as _np_fs
        from focus_surface import fit_focus_surface as _ffs
        xy, z = _lmk.landmark_xyz_arrays(self._state["landmarks"])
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

    def _fl_cid_to_name(self):
        """``{cid: current display name}`` for every FL channel plane. The id->name map that
        keeps art['fl'], Explore axis labels and export target names name-based on top of
        id-keyed storage. Falls back to the persisted channel_names when no widgets exist yet."""
        import fl_channels as _flc
        out = {}
        _chs = (self._state.get("fl") or {}).get("channels", [])
        if _chs:
            for _ch in _chs:
                out[_flc.cid(_ch["index"])] = self._fl_name_for_index(_ch["index"])
        else:
            for _i, _nm in enumerate((self._state.get("fl") or {}).get("channel_names") or []):
                out[_flc.cid(_i)] = (str(_nm).strip() or f"ch{_i}")
        return out

    def _fl_label_to_name(self, label):
        """Translate a resolve_gates ``'{cid}:{group}'`` label to ``'{name}:{group}'`` for the
        human-facing export tag / filename. Call ONLY after cap_gate_targets/gate_rank_direction
        (which re-parse the cid out of the label) — never before, or their id lookups break."""
        _c, _sep, _grp = str(label).partition(":")
        return f"{self._fl_cid_to_name().get(_c, _c)}{_sep}{_grp}"

    def _gated_cells_for_banding(self):
        """(cells, stage_xy (N,2), cell_ids (N,), transform, cell_group) for the
        CURRENT gated selection — the SAME cells the gated export would produce:
        excluded cells dropped, FL target-gates applied (capped), clipped to the
        landmark hull, mapped to stage µm. `cell_group` maps cell_id -> sanitized
        gate label (present only for target-gate cells) so the export bakes the
        gate into each point name and the collected Raman keeps that label. None
        on any precondition failure."""
        import landmarks as _lmk
        import numpy as _np_gc, re as _re_gc
        cells_all = self._state.get("mosaic_cells") or []
        if not cells_all or self._corner_count() < 3:
            return None
        stage_pairs = self._read_stage_pairs()
        if stage_pairs is None:
            return None
        try:
            from landmark_fit import fit_pixel_to_stage as _fps
            from registration import apply_similarity as _apsim
            import fl_channels as _flcx
            tcfg = self._cfg.get("targeting", {})
            cal = _fps(_np_gc.array(self._corner_pts(), dtype=float),
                       _np_gc.array(stage_pairs, dtype=float),
                       min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                       source_size=self._state["bf_img"].shape, auto_flip=True)
        except Exception:
            return None
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        cells = [c for c in cells_all if not c.get("excluded")]
        _hull = _lmk.convex_hull_polygon(self._corner_pts())
        if _hull is not None and cells:
            cells, _ = _lmk.cells_inside_hull(cells, _hull, fac)
        gates = (self._state.get("fl") or {}).get("gates") or {}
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
                                   self._fl_label_to_name(_label)).strip("_")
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

    def _compute_band_plan(self):
        """Fit the surface + assign bands for the gated cells; store in
        _state['band_plan']. Returns (True, note) or (False, reason)."""
        import numpy as _np
        import focal_bands as _fbx
        surf, note = self._focus_surface_or_none()
        if surf is None:
            self._state["band_plan"] = None
            return False, note
        sel = self._gated_cells_for_banding()
        if sel is None:
            self._state["band_plan"] = None
            return False, "no gated cells / calibration not ready"
        cells, stg, ids, transform, cell_group = sel
        tol = float(self._band_tol_spin.value())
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
        _bpx = self._state.get("blank_px") or []
        if _bpx:
            try:
                import blank_ids as _bid_c
                from registration import apply_similarity as _apsim_bk
                _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
                _bpix = _np.array([[bx / _fac, by / _fac] for bx, by in _bpx],
                                  dtype=float)
                _bstg = _apsim_bk(transform, _bpix)
                _blank_stg = _bstg.tolist()
                # Stable id per blank, snapshotted alongside blank_stg so the export
                # fallback path can still name blanks by id (parallel to _blank_stg).
                _bids_c, _bseq_c = _bid_c.synced(
                    self._state.get("blank_ids") or [], len(_bpx),
                    int(self._state.get("blank_seq", 0)))
                self._state["blank_ids"] = _bids_c; self._state["blank_seq"] = _bseq_c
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
                    self._log(f"[bands] {_n_extrap} blank(s) outside the focus-surface "
                         "hull — binned by extrapolated Z (add landmarks near them "
                         "for a measured Z).", color="orange")
            except Exception as _bke:
                self._log(f"[bands] blank band-assignment skipped: {_bke}",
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
        if (self._state.get("_band_plan_sig") is not None
                and self._state["_band_plan_sig"] != _new_sig
                and (self._state.get("bands_exported") or self._state.get("bands_collected")
                     or self._state.get("band_npts"))):
            # TRACE what is being cleared into an audit trail (persisted in the
            # session) so a mid-run reset of the export/collection tracking is
            # never silently lost — a scientist can reconstruct what happened.
            import datetime as _dt_ba
            _rec = {
                "when": _dt_ba.datetime.now().isoformat(timespec="seconds"),
                "reason": "band layout changed (bands renumbered by a "
                          "tolerance / gate / exclusion change)",
                "exported": sorted(int(i)
                                   for i in (self._state.get("bands_exported") or set())),
                "collected": sorted(int(i)
                                    for i in (self._state.get("bands_collected") or set())),
                "npts": {str(k): int(v)
                         for k, v in (self._state.get("band_npts") or {}).items()},
                "timestamps": {str(k): v for k, v
                               in (self._state.get("band_timestamps") or {}).items()},
            }
            self._state.setdefault("band_audit", []).append(_rec)
            _n_exp = len(_rec["exported"]); _n_col = len(_rec["collected"])
            self._state["bands_exported"] = set()
            self._state["bands_collected"] = set()
            self._state["band_npts"] = {}
            self._state["band_timestamps"] = {}
            self._log(f"[bands] band layout changed — CLEARED tracking for {_n_exp} "
                 f"exported / {_n_col} collected band(s); recorded to the band "
                 "audit trail (saved with the session).", color="orange")
        self._state["_band_plan_sig"] = _new_sig
        self._state["band_plan"] = {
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
        self._state.analysis.invalidate()     # plan/transform changed → drop field + fill cache
        self._state["selected_band"] = None
        return True, (f"{plan.n_bands} bands · {note} · "
                      f"{len(plan.extrapolated_indices)} cells outside hull")

    def _export_gated_targets(self):
        """Calibrate (corners + stage coords) and export the gated cells to
        WITec point list(s): one file per group marked 'target', else all
        gated-in cells to one file. Returns a human-readable summary; on a
        problem returns a string starting with 'ERROR:'. Exposed (via
        _targeting_shared) so the Explore Fluorescence-gate panel can trigger
        the export directly without switching to Run pipeline."""
        import landmarks as _lmk
        import numpy as _np
        cells_all = self._state.get("mosaic_cells") or []
        if not cells_all:
            return "ERROR: segment cells in Targeting Setup first."
        if self._corner_count() < 3:
            return ("ERROR: place ≥3 complete landmarks (pixel + stage) in "
                    "Targeting Setup, then export.")
        stage_pairs = self._read_stage_pairs()
        if stage_pairs is None:
            return ("ERROR: fill in the stage coordinates for every placed "
                    "landmark in Targeting Setup, then export.")
        out_path = (self._out_csv_edit.text().strip()
                    or self._out_csv_edit.placeholderText().strip())
        if not out_path:
            return "ERROR: set an Output CSV path in Targeting Setup."
        try:
            from landmark_fit import fit_pixel_to_stage as _fps
            from registration import apply_similarity as _apsim
            from targeting import TargetPoint as _TP
            from pointlist_export import write_point_list_csv as _wplc
            import fl_channels as _flcx
            import os as _osx2, re as _rex2
            tcfg = self._cfg.get("targeting", {})
            cal2 = _fps(
                _np.array(self._corner_pts(), dtype=float),
                _np.array(stage_pairs, dtype=float),
                min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                source_size=self._state["bf_img"].shape, auto_flip=True)
        except Exception as exc:
            return f"ERROR: calibration failed — {exc}"
        self._state["um_per_px"] = abs(cal2.transform.a)
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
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
        _hull = _lmk.convex_hull_polygon(self._corner_pts())
        if _hull is not None and cells:
            cells, _n_out_hull = _lmk.cells_inside_hull(cells, _hull, fac)
            if not cells:
                return ("ERROR: no cells fall inside the landmark convex "
                        "hull — add landmarks that enclose the cells.")
        _hull_note = (f"  (dropped {_n_out_hull} outside landmark hull)"
                      if _n_out_hull else "")
        gates = (self._state.get("fl") or {}).get("gates") or {}
        g_excl, g_targets = _flcx.resolve_gates(cells, gates)
        cells = [c for c in cells if c.get("id") not in g_excl]
        if not cells:
            return "ERROR: all cells are excluded — nothing to export."
        from targeting import _interleave_cells_and_blanks as _interleave
        _blanks = self._build_blank_targets(cal2.transform)

        # Sample points per cell (default 1 = the classic centroid-only export;
        # >1 places deliberate points inside each cell for spatial/gradient
        # sampling). Each cell expands to points named c{id}_p{k}, p0 = centre.
        _npts = int(self._pts_per_cell_spin.value())
        _pc_note = f"  [{_npts} pts/cell]" if _npts > 1 else ""
        # Focal-plane tiling: 0 = one file; >0 splits each written list into
        # square tiles of that side (µm) so each file shares one focal plane.
        _tile_um = float(self._focal_tile_spin.value())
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
            combine = bool((self._state.get("fl") or {}).get("combine_export", True))
            if combine:
                # ONE labeled file: every targeted gate, each point prefixed
                # by its group so both populations are captured/labeled in one
                # run.
                items, parts = [], []
                for label, ids in g_capped.items():
                    # '{cid}:{group}' -> '{name}:{group}' for the labeled point prefix.
                    safe = _rex2.sub(r"[^A-Za-z0-9]+", "_",
                                     self._fl_label_to_name(label)).strip("_")
                    subset = [by_id[i] for i in ids if i in by_id]
                    items.extend((f"{safe}_", c) for c in subset)
                    parts.append(f"{len(subset)} {label.split(':')[-1]}")
                _exp_combined(items, out_path)
                self._state["point_list_path"] = out_path
                _bn = self._state.get("_blank_diag")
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
                                 self._fl_label_to_name(label)).strip("_")
                gpath = f"{base}_{safe}{ext}"
                n = _exp(subset, gpath, prefix=f"{safe}_")
                parts.append(f"{n} pts → {_osx2.path.basename(gpath)}")
            self._state["point_list_path"] = out_path
            _bn = self._state.get("_blank_diag")
            return ("Exported " + "; ".join(parts)
                    + (f"; {_bn}" if _bn else "")
                    + (f"  (dropped {len(g_excl)} gate-excluded)"
                       if g_excl else "")
                    + _hull_note + _pc_note + _tnote())
        n = _exp(cells, out_path, prefix="")
        self._state["point_list_path"] = out_path
        _bn = self._state.get("_blank_diag")
        return (f"No group marked 'target' — exported {n} points from "
                f"{len(cells)} gated-in cell(s)"
                + (f"; {_bn}" if _bn else "")
                + _hull_note + _pc_note + _tnote()
                + f" → {_osx2.path.basename(out_path)}.")

    def _default_cell_diam_px(self):
        # Fallback until cellpose has measured real cells (e.g. Load-CSV
        # path before any Run): assume a ~15 µm cell.
        px = self._pxsz_spin.value() if self._pxsz_spin.value() > 0 else 0.5
        return 15.0 / px


    def _run_cellpose_setup(self, bf):
        import numpy as _np
        from cellpose import models as cellpose_models
        if hasattr(cellpose_models, "CellposeModel"):
            model = cellpose_models.CellposeModel(gpu=False)
            masks, *_ = model.eval(bf, diameter=None)
        else:
            model = cellpose_models.Cellpose(model_type="cyto3", gpu=False)
            masks, *_ = model.eval(bf, channels=[0, 0], diameter=None)
        return masks.astype(_np.int32)


    def _update_dot_sizes(self, *_args):
        vb = self._plot.getViewBox()
        try:
            px_per_screen = float(vb.viewPixelSize()[0])  # data units / screen px
        except Exception:
            return
        if px_per_screen <= 0:
            return
        avg_diam = self._state.get("avg_cell_diam_px") or self._default_cell_diam_px()
        cap_data = _DOT_CELL_FRACTION_CAP * avg_diam
        size_data = min(cap_data, _DOT_TARGET_SCREEN_PX * px_per_screen)
        self._cells_item.setSize(size_data)
        self._blanks_item.setSize(size_data)


    def _on_run(self):
        import landmarks as _lmk
        import numpy as _np
        from landmark_fit import fit_pixel_to_stage
        from cut_out_roi import detect_cut_out_roi
        from targeting import build_target_list
        from pointlist_export import write_point_list_csv
        from registration import fit_similarity as _fit_sim, apply_similarity as _apply_sim

        # Validation
        errors = []
        if self._state["bf_img"] is None:
            errors.append("No BF image loaded.")
        if self._corner_count() < 3:
            errors.append(f"Need ≥3 complete landmarks (pixel + stage); "
                          f"have {self._corner_count()}.")
        self._pxsz_spin.interpretText()
        self._blank_spin.interpretText()
        # None when fewer than 3 landmarks have both a pixel and stage coord.
        stage_pairs = self._read_stage_pairs()
        if stage_pairs is None:
            errors.append("Each targeted landmark needs both a placed pixel "
                          "and a stage X/Y (≥3 total).")
        if self._pxsz_spin.value() <= 0:
            errors.append("Pixel size must be > 0.")
        # If the user didn't type a CSV path, use the placeholder text as
        # the default. The placeholder is a relative path (output/point_list.csv);
        # writing to that path makes it land relative to cwd.
        out_path = self._out_csv_edit.text().strip()
        if not out_path:
            out_path = self._out_csv_edit.placeholderText().strip()
            if out_path:
                self._log(f"Using default output path: {out_path}", color="gray")
        if not out_path:
            errors.append("Output CSV path is empty.")

        if errors:
            for e in errors:
                self._log(f"ERROR: {e}", color="red")
            return

        bf = self._state["bf_img"]
        pixel_pts = _np.array(self._corner_pts(), dtype=float)  # (4, 2) (x, y)
        stage_pts = _np.array(stage_pairs, dtype=float)                  # (4, 2) (x, y)
        pixel_size_um = self._pxsz_spin.value()
        n_blanks = self._blank_spin.value()
        tcfg = self._cfg.get("targeting", {})

        self._log("--- Starting pipeline ---")

        # 1. Landmark fit (auto-tries Y-flip / X-flip to handle the common
        # case of camera-Y-down vs stage-Y-up axis convention mismatch)
        try:
            self._log(f"[landmark_fit] fitting with {len(pixel_pts)} landmarks...")
            cal = fit_pixel_to_stage(
                pixel_pts, stage_pts,
                min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                source_size=bf.shape,
                auto_flip=True,
            )
            # Calibrated µm per pixel (|scale| of the similarity fit) —
            # published for Explore's Cell Area (µm²) axis.
            self._state["um_per_px"] = abs(cal.transform.a)
            # The landmark fit IS the spatial calibration, so derive the
            # pixel size from it rather than the manual field. This is what
            # sizes the cell-area debris cutoff (and the cut-out ROI buffer);
            # using the fit's scale keeps everything self-consistent and
            # removes the stale hand-entered value as a source of error.
            pixel_size_um = abs(cal.transform.a)
            self._log(f"  calibrated pixel size = {pixel_size_um:.4f} µm/px "
                 f"(from landmark fit) — used for cell-area filtering")
            if cal.flip_axis is not None:
                self._log(
                    f"  axis flip chosen: '{cal.flip_axis}' — pixel-{cal.flip_axis.upper()} "
                    f"and stage-{cal.flip_axis.upper()} point in opposite directions",
                    color="gray",
                )
            self._log(f"  RMS residual = {cal.rms_residual_um:.3f} µm")
            # Per-landmark residuals — helps identify WHICH landmark has a
            # typo when the fit is bad.
            _comp_lms = _lmk.complete_landmarks(self._state["landmarks"])
            for lm, r in zip(_comp_lms, cal.residuals_um):
                self._log(f"  {lm.get('label')} residual: {r:.2f} µm")
            # Edge-width sanity only makes sense for the 4 rectangular grid
            # corners; skip it for a general landmark set.
            if [lm.get("label") for lm in _comp_lms] == _lmk.CORNER_LABELS:
                self._log(
                    f"  edge widths (µm): "
                    f"top={stage_pts[1,0]-stage_pts[0,0]:.1f}, "
                    f"bottom={stage_pts[3,0]-stage_pts[2,0]:.1f}; "
                    f"left={stage_pts[2,1]-stage_pts[0,1]:.1f}, "
                    f"right={stage_pts[3,1]-stage_pts[1,1]:.1f}",
                    color="gray",
                )
                self._log("  (top vs bottom should be ~equal; left vs right too)",
                     color="gray")
            max_rms = float(tcfg.get("landmark_max_rms_residual_um", 5.0))
            if cal.rms_residual_um > max_rms:
                self._log(
                    f"ABORT: RMS {cal.rms_residual_um:.3f} µm exceeds threshold "
                    f"{max_rms} µm — recheck the corner with the largest "
                    f"per-corner residual above. Common cause: typo in stage "
                    f"X or Y (e.g., misread a digit on the WITec display).",
                    color="red",
                )
                return
        except Exception as exc:
            self._log(f"ERROR in landmark_fit: {exc}", color="red")
            return

        # ---- Full-mosaic path: if a full-mosaic segmentation already exists,
        # build targets directly from those cell centroids using the
        # calibration just computed, and skip the single-image ROI/Cellpose
        # path. (Centroids are full-res px → overview px ÷ factor → stage µm.)
        if self._state.get("mosaic_cells"):
            try:
                from targeting import TargetPoint as _TP
                from registration import apply_similarity as _apsim
                import fl_channels as _flc
                import os as _osg, re as _reg
                _all_cells = self._state["mosaic_cells"]
                # Manual artifact exclusions never become targets.
                _cells = [c for c in _all_cells if not c.get("excluded")]
                _n_manual = len(_all_cells) - len(_cells)
                # Intensity gates: drop gate-excluded cells; collect per-target-
                # group cell-id lists (only if some group is marked 'target').
                _gates = (self._state.get("fl") or {}).get("gates") or {}
                _g_excl, _g_targets = _flc.resolve_gates(_cells, _gates)
                # Honor each group's per-group top-N 'limit' cap, consistent with
                # _export_gated_targets — both export paths now emit the SAME capped cell set
                # for the same gate (labels stay cid-prefixed here; translated to the channel
                # name only in the export loop below, after the cap's internal cid re-parse).
                _g_targets = _flc.cap_gate_targets(_cells, _gates, _g_targets)
                if _g_excl:
                    _cells = [c for c in _cells if c.get("id") not in _g_excl]
                if not _cells:
                    self._log("All cells excluded — no targets to export.",
                         color="red")
                    return
                _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1

                from targeting import _interleave_cells_and_blanks as _intl_r
                _blanks_run = self._build_blank_targets(cal.transform)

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
                        _disp = self._fl_label_to_name(_label)
                        _safe = _reg.sub(r"[^A-Za-z0-9]+", "_", _disp).strip("_")
                        _gpath = f"{_base}_{_safe}{_ext}"
                        _n = _export_group(_subset, _gpath, prefix=f"{_safe}_")
                        _total += _n
                        self._log(f"[pointlist_export] {_disp}: {_n} cells → {_gpath}")
                    self._state["point_list_path"] = out_path
                    self._log(f"[pointlist_export] wrote {_total} targeted cell(s) "
                         f"across {len(_g_targets)} group(s); dropped "
                         f"{_n_manual} manual + {len(_g_excl)} gate-excluded.")
                else:
                    _n = _export_group(_cells, out_path, prefix="")
                    self._state["point_list_path"] = out_path
                    self._log(f"[pointlist_export] wrote {_n} cell targets "
                         f"(dropped {_n_manual} manual + {len(_g_excl)} "
                         f"gate-excluded) → {out_path}")
            except Exception as exc:
                import traceback; traceback.print_exc()
                self._log(f"ERROR exporting mosaic targets: {exc}", color="red")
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
                self._log("[ROI] auto-detecting cut-out window (low-variance region)...")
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
                    self._log("ERROR: landmarks are collinear/degenerate — can't "
                         "form a ROI hull. Add a spread-out landmark.",
                         color="red")
                    return
                self._log(f"[ROI] convex hull of {len(pixel_pts)} landmarks "
                     f"({len(hull)} hull vertices).")
                ys = [float(v[1]) for v in hull]
                xs = [float(v[0]) for v in hull]
                roi = _np.zeros(bf.shape, dtype=bool)
                rr, cc = _skimage_polygon(ys, xs, shape=bf.shape)
                roi[rr, cc] = True
            self._log(f"  ROI covers {roi.mean()*100:.1f}% of image")
            if roi.mean() < 0.01:
                self._log(
                    "WARNING: ROI is very small (< 1% of image). "
                    "Cells outside ROI will be discarded.",
                    color="orange",
                )
        except Exception as exc:
            self._log(f"ERROR computing ROI: {exc}", color="red")
            return

        # 3. Cellpose segmentation
        try:
            self._log("[cellpose] running segmentation (this may take a minute)...")
            labels = self._run_cellpose_setup(bf)
            self._state["labels"] = labels   # kept for session save + future QC
            self._log(f"  found {labels.max()} candidate cells (pre-ROI-filter)")
            # Measure average cell diameter (px) → drives the dynamic
            # dot-size cap so dots never exceed a fraction of a real cell.
            _counts = _np.bincount(labels.ravel())
            _counts = _counts[1:]              # drop background (label 0)
            _counts = _counts[_counts > 0]
            if _counts.size:
                _avg_area = float(_counts.mean())
                self._state["avg_cell_diam_px"] = 2.0 * (_avg_area / _np.pi) ** 0.5
                self._update_dot_sizes()
        except Exception as exc:
            self._log(f"ERROR in cellpose: {exc}", color="red")
            return

        # 4. Build target list
        try:
            self._log("[targeting] building target list...")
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
            self._log(f"  {n_cells_out} cell targets + {n_blanks_out} blanks (after ROI filter)")
        except Exception as exc:
            self._log(f"ERROR in targeting: {exc}", color="red")
            return

        # 5. Write CSV
        try:
            write_point_list_csv(targets, out_path)
            self._state["point_list_path"] = out_path   # for session save
            self._log(f"[pointlist_export] wrote {len(targets)} points to {out_path}")
        except Exception as exc:
            self._log(f"ERROR writing CSV: {exc}", color="red")
            return

        # 6. Overlay results on the plot
        # Build inverse mapping: stage µm → BF pixel (x, y).
        # We compute this algebraically from the forward Similarity rather
        # than refitting — the refit would face the same axis-flip issue
        # the forward fit handled, but in the opposite direction.
        try:
            _fwd = cal.transform  # pixel → stage µm

            from registration import apply_inverse_similarity as _apinv

            def _um_to_xy(x_um, y_um):
                # Inverse of apply_similarity (stage µm → BF pixel), computed
                # algebraically from the forward Similarity (mirror included).
                px = _apinv(_fwd, [[x_um, y_um]])[0]
                return (float(px[0]), float(px[1]))  # (x, y) for pyqtgraph

            cell_xs, cell_ys = [], []
            blank_xs, blank_ys = [], []
            for t in targets:
                xp, yp = _um_to_xy(t.x_um, t.y_um)
                if t.kind == "cell":
                    cell_xs.append(xp); cell_ys.append(yp)
                else:
                    blank_xs.append(xp); blank_ys.append(yp)

            self._cells_item.setData(cell_xs, cell_ys)
            self._blanks_item.setData(blank_xs, blank_ys)
            self._update_dot_sizes()
            # Diagnostic: dump pixel ranges of dots vs polygon AABB, plus
            # per-dot inside/outside count vs the actual polygon (not just
            # bounding box — uses matplotlib Path).
            if cell_xs:
                _cp = self._corner_pts()
                poly_x_min = min(p[0] for p in _cp)
                poly_x_max = max(p[0] for p in _cp)
                poly_y_min = min(p[1] for p in _cp)
                poly_y_max = max(p[1] for p in _cp)
                cells_x_min, cells_x_max = min(cell_xs), max(cell_xs)
                cells_y_min, cells_y_max = min(cell_ys), max(cell_ys)
                self._log(
                    f"  polygon AABB (px): x {poly_x_min:.1f}..{poly_x_max:.1f}, "
                    f"y {poly_y_min:.1f}..{poly_y_max:.1f}",
                    color="gray",
                )
                self._log(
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
                    self._log(
                        f"  ⚠ {n_out} of {n_in + n_out} cell-dots are OUTSIDE the "
                        f"polygon (geometric bug — should be 0 per ROI filter).",
                        color="red",
                    )
                    # Log a sample
                    out_idx = _np.where(~inside)[0][:3]
                    for i in out_idx:
                        self._log(
                            f"    sample outside: pixel ({cell_xs[i]:.1f}, {cell_ys[i]:.1f})",
                            color="red",
                        )
                else:
                    self._log(
                        f"  ✓ all {n_in} cell-dots inside polygon (per matplotlib.Path).",
                        color="gray",
                    )
        except Exception as exc:
            self._log(f"WARNING: could not overlay result points: {exc}", color="orange")

        self._log(
            f"✓ Wrote {n_cells_out} cells + {n_blanks_out} blanks to {out_path}",
            color="green",
        )


    def _export_one_band(self, band_idx):
        """Write band `band_idx`'s cells as a WITec point-list CSV next to the
        Output CSV. Each cell expands to its sample points named
        `{gate}_c{id}_p{k}` (gate prefix only where a target gate applies), so
        the collected Raman keeps the gate label. Marks the band exported.
        Returns a summary string; the file path lands in _state['point_list_path']."""
        import os as _os_b, numpy as _np_b
        from registration import apply_similarity as _apsim
        from pointlist_export import write_point_list_csv as _wplc
        from targeting import TargetPoint as _TP
        bp = self._state.get("band_plan")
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
        npts = int(self._pts_per_cell_spin.value())
        self._state.setdefault("band_npts", {})[int(band_idx)] = npts
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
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
        _band_blanks = self._live_band_blanks(bp).get(int(band_idx), [])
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
            self._log(f"[bands] band {band_idx}: {_n_out} blank(s) outside the "
                 "focus-surface hull — binned by extrapolated Z (add landmarks near "
                 "them for a measured Z).", color="orange")
        _setz = {b.index: b.set_z_um
                 for b in bp["plan"].bands}.get(int(band_idx), 0.0)
        out = (self._out_csv_edit.text().strip()
               or self._out_csv_edit.placeholderText().strip())
        base, ext = _os_b.path.splitext(out)
        path = f"{base}_band_{int(band_idx):02d}_z{_setz:+.1f}{ext or '.csv'}"
        _wplc(tgts, path)
        self._state["point_list_path"] = path
        self._state.setdefault("bands_exported", set()).add(int(band_idx))
        return (f"band {band_idx} (set-Z {_setz:+.1f} µm): wrote {len(tgts)} "
                f"pts / {len(cids)} cells"
                + (f" + {_nbk} blanks" if _nbk else "")
                + f" → {_os_b.path.basename(path)}")


    def _refresh_readouts_indicator(self):
        cells = self._state.get("mosaic_cells") or []
        n = sum(1 for c in cells if c.get("fl"))
        if n:
            self._lbl_readouts.setText(f"✓ readouts computed ({n} cells)")
            self._lbl_readouts.setStyleSheet("color: #0a8a0a; font-weight: bold;")
        else:
            self._lbl_readouts.setText("readouts not computed yet")
            self._lbl_readouts.setStyleSheet("color: gray;")


    def _show_mosaic_cells(self):
        """Overlay segmented cells on the BF in overview coords: included =
        green dots + yellow outlines; excluded (artifacts the user clicked) =
        purple dots + purple outlines. Subsamples if there are very many
        cells, to keep the view snappy."""
        import numpy as _np
        cells = self._state.get("mosaic_cells") or []
        st = self._state.get("stitch") or {}
        fac = st.get("overview_factor", 1) or 1
        if not cells:
            self._mosaic_cells_item.setData([], [])
            self._mosaic_outlines_item.setData([], [])
            self._mosaic_excl_dots_item.setData([], [])
            self._mosaic_excl_outlines_item.setData([], [])
            self._mosaic_region_dots_item.setData([], [])
            self._mosaic_region_outlines_item.setData([], [])
            self._sample_pts_item.setData([], [])   # clear any stale point preview
            self._lbl_seg_count.setText("(not segmented yet)")
            self._lbl_seg_count.setStyleSheet("color: gray;")
            _acb = self._state.get("_update_acq_estimate")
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

        self._mosaic_cells_item.setData([c["x"] / fac for c in inc],
                                   [c["y"] / fac for c in inc])
        self._mosaic_excl_dots_item.setData([c["x"] / fac for c in exc],
                                       [c["y"] / fac for c in exc])
        self._mosaic_region_dots_item.setData([c["x"] / fac for c in exr],
                                         [c["y"] / fac for c in exr])
        _inc_auto = [c for c in inc if c.get("provenance") != "manual"]
        _inc_man = [c for c in inc if c.get("provenance") == "manual"]
        self._mosaic_outlines_item.setData(*_outline_xy(_inc_auto))
        self._mosaic_manual_outlines_item.setData(*_outline_xy(_inc_man))
        self._mosaic_excl_outlines_item.setData(*_outline_xy(exc))
        self._mosaic_region_outlines_item.setData(*_outline_xy(exr))
        _n_exc = sum(1 for c in cells if c.get("excluded"))
        self._lbl_seg_count.setText(
            f"{len(cells)} cells segmented"
            + (f" ({_n_exc} excluded)" if _n_exc else ""))
        self._lbl_seg_count.setStyleSheet("color: black;")
        # Live cell-count changed (exclude / restore / region / include) →
        # refresh the acquisition time estimate's no-bands fallback count.
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()


    def _on_segment_mosaic(self):
        # Guard: re-segmenting renumbers every cell, so it BREAKS the link between
        # already-acquired Raman and cells (spectra are keyed to this run's label
        # ids). If Raman has been collected, require an explicit confirmation —
        # this is not a recoverable operation for the measured data.
        import numpy as _np
        _has_raman = (self._state.get("band_results") is not None
                      or bool(self._state.get("measured_ids")))
        if _has_raman:
            from qtpy.QtWidgets import QMessageBox as _QMB
            _n_meas = len(self._state.get("measured_ids") or ())
            _resp = _QMB.warning(
                self._central, "Re-segment after Raman was collected?",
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
                self._log("Re-segmentation cancelled — acquired Raman data preserved.")
                return
        _prev_exc = sum(1 for c in (self._state.get("mosaic_cells") or [])
                        if c.get("excluded"))
        if _prev_exc:
            self._log(f"Re-segmenting discards {_prev_exc} current exclusion(s) — "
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
        st = self._state.get("stitch")
        _bf = self._state.get("bf_img")
        if (not st or not st.get("plan")) and _bf is None:
            self._log("Segment: load a Bright Field image first.", color="red")
            return
        try:
            import segment_mosaic as _seg
        except Exception as exc:
            self._log(f"ERROR: segmentation needs segment_mosaic + scipy + cellpose: "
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
        diam = float(self._seg_mosaic_diam.value())
        # The Cellpose model load, GPU/VRAM probe, block-size auto-tune and
        # segmentation ALL run inside the worker below, so the UI never
        # blocks — even the model load (a few seconds) is off the GUI thread.
        # gpu / free-VRAM aren't known until the worker reports them via the
        # sentinel yield. Block size is chosen dynamically and verified by a
        # measured probe that backs off on GPU out-of-memory.
        margin = max(128, int(round(diam))) if diam else 128
        self._log("Segmenting cells — loading Cellpose model…")
        dlg = _QPD2("Loading Cellpose model…",
                    "Cancel", 0, 0, self._central)
        dlg.setMinimumDuration(0); dlg.setValue(0)
        import napari_explorer as _ne_cap
        _ne_cap.hide_in_capture(dlg)     # invisible under the headless capture harness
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
            self._state["mosaic_cells"] = cells
            self._invalidate_sample_pts_cache()   # ids re-numbered → old points stale
            # New cell IDs → manual excludes are gone, but the spatial gates
            # (include/exclude polygons) still apply; re-derive them.
            self._recompute_spatial_gates()
            self._show_mosaic_cells()
            self._refresh_readouts_indicator()   # new cells → readouts now stale
            self._log(f"✓ Segmented {len(cells)} cells in {_fmt_dur(_t.time()-t0)}."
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
                self._log(f"ERROR during segmentation: {exc}", color="red")

            def _on_finished():
                dlg.close()
                if _segstate["cancelled"] and not _segstate["done"]:
                    self._log("Segmentation cancelled.", color="red")

            def _on_cancel():
                _segstate["cancelled"] = True
                worker.quit()

            def _on_yield(dt):
                if int(dt[0]) < 0:            # sentinel: block, gpu, vram
                    _blk = int(dt[1])
                    _gpu = bool(dt[2]) if len(dt) > 2 else False
                    _vr = float(dt[3]) if len(dt) > 3 else 0.0
                    vram = (f", free VRAM {_vr/1e9:.1f} GB" if _vr else "")
                    self._log(f"  auto block size = {_blk}px (GPU={_gpu}{vram})")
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
            self._log(f"ERROR loading Cellpose: {exc}", color="red")
            return
        _free_vram = _seg.gpu_free_bytes()
        _blk = _seg.autotune_block(
            read_block, run_seg, W, H, gpu,
            _seg.choose_block_size(W, H, gpu, _free_vram), margin=margin)
        self._log(f"  auto block size = {_blk}px (GPU={gpu})")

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
            dlg.close(); self._log("Segmentation cancelled.", color="red")
            return
        except Exception as exc:
            dlg.close(); import traceback; traceback.print_exc()
            self._log(f"ERROR during segmentation: {exc}", color="red")
            return
        dlg.close()
        _finish_ok(cells)


    def _open_gate_dialog(self, ch_index):
        """Histogram + one draggable threshold splitting a channel's per-cell
        readouts into two named groups (e.g. negative/positive), each with
        exclude/target. Writes _state['fl']['gates'][cid] where cid = the stable
        channel id (plane index) — NOT the mutable name — so the gate survives a
        rename. The channel name is used only for the dialog title / messages. The
        continuous readout cell['fl'][cid] is never modified — gating derives labels."""
        from qtpy.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget, QLineEdit as _QLE
        import fl_channels as _flc
        import numpy as _np
        import pyqtgraph as _pg_setup
        from qtpy.QtWidgets import (QDialog, QDialogButtonBox,
                                    QCheckBox as _QCB)
        _cid = _flc.cid(ch_index)
        ch_name = self._fl_name_for_index(ch_index)
        cells = self._state.get("mosaic_cells") or []
        vals = [c["fl"][_cid] for c in cells
                if c.get("fl") and c["fl"].get(_cid) is not None
                and c["fl"][_cid] == c["fl"][_cid]]   # drop NaN
        if not vals:
            self._log(f"Compute readouts for '{ch_name}' first.", color="red")
            return
        varr = _np.asarray(vals, dtype=float)
        prev = (self._state["fl"].get("gates") or {}).get(_cid)
        dlg = QDialog(self._central)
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
        self._state["fl"].setdefault("gates", {})[_cid] = {
            "thresholds": [float(line.value())], "groups": groups}
        _excl = [g["name"] for g in groups if g["exclude"]]
        _tgt = [g["name"] for g in groups if g["target"]]
        self._log(f"Gate '{ch_name}': threshold {line.value():.1f}; "
             f"exclude={_excl or 'none'}, target={_tgt or 'none'}.")


    def _update_band_sel_edge(self):
        """Draw the selected band's boundary as a smooth thick outline (vector,
        antialiased). Fast — recomputed per selection; cleared when nothing is
        selected."""
        import numpy as _np_bo
        sel = self._state.get("selected_band")
        fld = self._state.get("band_field")
        if sel is None or fld is None:
            self._band_sel_edge_item.setData([], [])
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
        self._band_sel_edge_item.setData(xs, ys, connect="finite")


    def _refresh_band_overlay(self):
        if not self._chk_show_bands.isChecked():
            self._band_overlay_item.setVisible(False)
            self._band_sel_edge_item.setData([], [])
            return
        _fill = self._ensure_band_fill()
        if _fill is None:
            self._band_overlay_item.setVisible(False)
            self._band_sel_edge_item.setData([], [])
            return
        rgba, (W, H) = _fill
        from qtpy.QtCore import QRectF as _QRectF_b
        self._band_overlay_item.setImage(rgba, levels=(0, 255))
        self._band_overlay_item.setRect(_QRectF_b(0.0, 0.0, float(W), float(H)))
        self._band_overlay_item.setVisible(True)
        self._update_band_sel_edge()


    def _refresh_band_list_soon(self):
        # Rebuild on the NEXT event-loop turn. Used from row / Export-button
        # click handlers because _refresh_band_list clears the list — which
        # destroys the very row widget (and button) being clicked; doing that
        # synchronously inside the click is a use-after-free.
        from qtpy.QtCore import QTimer as _QTz
        _QTz.singleShot(0, self._refresh_band_list)


    def _export_band_from_button(self, band_idx):
        """Per-row Export button: highlight + export this band and open its
        folder. The list rebuild is DEFERRED so the clicked button isn't
        destroyed mid-click."""
        self._state["selected_band"] = int(band_idx)
        _msg = self._export_one_band(band_idx)
        self._state.analysis.invalidate(fill_only=True)   # re-tint (exported status changed)
        self._refresh_band_overlay()
        self._log("[bands] " + _msg)
        _reveal_folder(self._state.get("point_list_path"))
        self._refresh_band_list_soon()


    def _refresh_band_list(self):
        from qtpy.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget
        from qtpy.QtWidgets import QListWidgetItem as _QLWI
        from qtpy.QtCore import QSize as _QSize_bl
        self._band_list.blockSignals(True)
        self._band_list.clear()
        bp = self._state.get("band_plan")
        _sel = self._state.get("selected_band")
        _sel_row = -1
        _row_h = 0
        if bp is not None:
            done = self._state.get("bands_collected") or set()
            exp = self._state.get("bands_exported") or set()
            ts = self._state.get("band_timestamps") or {}
            bnpts = self._state.get("band_npts") or {}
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
                    self._export_band_from_button(_bi))
                _rl.addWidget(_btn)
                _item = _QLWI()
                self._band_list.addItem(_item)
                # Width 0 (not the row's full sizeHint width): the list has its
                # horizontal scrollbar OFF, so if any row's content (e.g. a long
                # "✓ complete … <timestamp>" label) is wider than the viewport,
                # a full-width sizeHint makes the LIST size every row to that
                # width and pushes the right-pinned Export button off-screen for
                # ALL rows. A 0-width hint lets rows stretch to the viewport so
                # the Export button stays visible; the long label clips instead.
                _item.setSizeHint(_QSize_bl(0, _row.sizeHint().height()))
                self._band_list.setItemWidget(_item, _row)
                _row_h = max(_row_h, _row.sizeHint().height())
                if _is_sel:
                    _sel_row = _i
        self._band_list.blockSignals(False)
        if _sel_row >= 0:
            self._band_list.setCurrentRow(_sel_row)    # indicate the selected band
        # Size the list to fit ALL rows so the outer panel scrolls, not this
        # sub-list (no scroll-inside-a-scroll).
        _cnt = self._band_list.count()
        if _cnt:
            _rh = _row_h or self._band_list.sizeHintForRow(0) or 28
            self._band_list.setFixedHeight(
                _rh * _cnt + 2 * self._band_list.frameWidth() + 4)
        else:
            self._band_list.setFixedHeight(24)
        # Refresh the acquisition time estimate (per-band cells changed). Via a
        # _state slot because this function also runs during the initial UI
        # build, before the acquisition section (and its callback) exist.
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()


    def _sessions_dir(self):
        """Dedicated folder where session bundles are saved / opened from.
        Created on demand. Lives under the project's data/targeting tree."""
        import os as _os
        d = _os.path.join(str(self._root), "data", "targeting", "sessions")
        _os.makedirs(d, exist_ok=True)
        return d


    def _write_session_zip(self, data):
        """Thin delegator to session_io.write_session_zip (roadmap E6)."""
        import session_io as _sio
        return _sio.write_session_zip(data)

    def _show_loading(self, msg):
        """Show a small modal busy dialog so a long load reads as 'working',
        not 'frozen'. Best-effort: if the dialog can't be created, the load
        still proceeds (just without the indicator)."""
        try:
            # Both imports stay INSIDE the guard: `Qt` used to come from open()'s scope, and
            # hoisting it above the try would let an import failure escape a function whose
            # whole contract is that a missing indicator never blocks the load.
            from qtpy.QtCore import Qt
            from qtpy.QtWidgets import QProgressDialog, QApplication as _QApp
            dlg = self._state.get("_load_dlg")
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
                    _dlg_parent = self._viewer.window._qt_window
                except Exception:
                    _dlg_parent = self._central
                dlg = QProgressDialog(msg, None, 0, 0, _dlg_parent)  # 0,0 = busy
                dlg.setWindowTitle("Loading")
                dlg.setCancelButton(None)
                dlg.setMinimumDuration(0)
                dlg.setAutoClose(False)
                dlg.setAutoReset(False)
                try:
                    dlg.setWindowModality(Qt.WindowModality.ApplicationModal)
                except Exception:
                    _logger.debug("progress dialog application-modality not set", exc_info=True)
                import napari_explorer as _ne_cap
                _ne_cap.hide_in_capture(dlg)     # invisible under the headless capture harness
                self._state["_load_dlg"] = dlg
            dlg.setLabelText(msg)
            dlg.show(); dlg.raise_()
            _QApp.processEvents()        # paint it before the worker starts
        except Exception as _e:
            _logger.debug(f"[loading] indicator skipped: {_e}")


    def _save_session(self):
        from qtpy.QtWidgets import QFileDialog
        import json as _json, os as _os, io as _io, datetime as _dt

        if self._state["bf_img"] is None or not self._state.get("bf_path"):
            self._log("ERROR: load a Bright Field image before saving a session.",
                 color="red")
            return
        bf_path = self._state["bf_path"]
        if not _os.path.exists(bf_path):
            self._log(f"ERROR: BF source file no longer exists: {bf_path}",
                 color="red")
            return
        if self._state.get("_saving"):
            self._log("A session save is already in progress — please wait.",
                 color="orange")
            return

        # Default the save dialog into the dedicated sessions folder, with a
        # suggested filename based on the BF image.
        _stem = _os.path.splitext(
            self._state.get("bf_orig_name") or _os.path.basename(bf_path))[0]
        _default = _os.path.join(self._sessions_dir(), f"{_stem or 'session'}.zip")
        path, _ = QFileDialog.getSaveFileName(
            self._central, "Save session", _default,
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

        _fl_path = (self._state.get("fl") or {}).get("path")
        import app_state as _app_state
        # The persisted FL concern (rot / channel_names / orig_name / gates) round-trips
        # through the typed FLState — one place for the rot % 4 + gate-shape normalization.
        # Built unconditionally so the gates key below is typed even when no FL image path
        # exists (gates persist independently of the image).
        _fl_typed = _app_state.FLState(
            rot=int((self._state.get("fl") or {}).get("rot", 0)),
            channel_names=[ch["name_w"].text().strip()
                           for ch in (self._state.get("fl") or {}).get("channels", [])],
            orig_name=(_os.path.basename(_fl_path) if _fl_path else None),
            gates=(self._state.get("fl") or {}).get("gates"),
        ).to_dict()
        fl_stored = None; fl_manifest = None
        if _fl_path and _os.path.exists(_fl_path):
            _fl_ext = _os.path.splitext(_fl_path)[1].lower() or ".tif"
            fl_stored = "fluorescence" + _fl_ext
            _fl_stack = self._state["fl"].get("stack")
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
            self._state.get("sample_pts_cache") or {},
            int(self._pts_per_cell_spin.value()), self._state.get("mosaic_cells"))
        import app_state as _app_state
        # The display orientation + bg-subtract flags round-trip through the typed
        # DisplayState (one place for the view_rot % 360 + bool normalization).
        _disp_state = _app_state.DisplayState.from_dict(self._state)
        display_manifest = {
            "bf_visible": bool(self._tgl_bf.isChecked()),
            "fl_visible": bool(self._tgl_fl.isChecked()),
            "fl_color": self._fl_color_combo.currentText(),
            "fl_opacity": int(self._sld_fl_opacity.value()),
            "bc": {"bf": list(self._bc_vals["bf"]), "fl": list(self._bc_vals["fl"])},
            "flatfield": bool(self._chk_flatfield.isChecked()),
            "flatfield_method": self._ff_method_combo.currentData() or "local",
            "view_flip_h": _disp_state.view_flip_h,
            "view_flip_v": _disp_state.view_flip_v,
            "view_rot": _disp_state.view_rot,
            # Blank-based background subtraction toggle — the mean blank itself is
            # recomputed from the restored band results, so only the flag is saved.
            "subtract_background": _disp_state.subtract_background,
            # Focal Z-banding: save the tolerance, whether bands were computed,
            # and the show-bands toggle so a reopened session brings the bands
            # back (recomputed on load — deterministic) without a manual click.
            "focal_band_tolerance_um": float(self._band_tol_spin.value()),
            "focal_bands_computed": self._state.get("band_plan") is not None,
            "show_bands": bool(self._chk_show_bands.isChecked()),
            # Banded analysis source: reference the merged npz so a reopened
            # session rehydrates the Explore/Results Raman analysis (the npz
            # lives in the output dir, not the bundle; None if it moved away).
            "band_results_npz": (
                self._state.get("band_results_npz")
                if (self._state.get("band_results_npz")
                    and _os.path.exists(self._state["band_results_npz"])) else None),
            # Saved Group-Stats result (per-wavenumber delta + p + significance
            # + params + provenance stamp) so a statistical result is traceable
            # and reproducible from the session. JSON-friendly (lists/scalars).
            "group_stats_result": self._state.get("group_stats_result"),
            # Saved Ask-tab Compare results (list of provenance-stamped, JSON-
            # friendly per-wavenumber records) so plain-language comparisons are
            # traceable and reproducible from the session.
            "ask_results": list(self._state.get("ask_results") or []),
            # Sample-point preview cache (current-N layer only, signature-tagged)
            # so a reopened session shows the preview without recomputing it.
            "sample_pts_cache": _sample_pts_blob,
            # band lifecycle + acquisition timeline (for tracking assembly time)
            "bands_exported": sorted(
                int(i) for i in (self._state.get("bands_exported") or set())),
            "bands_collected": sorted(
                int(i) for i in (self._state.get("bands_collected") or set())),
            # per-band points/cell (operator may vary it band-to-band)
            "band_npts": {str(k): int(v) for k, v in
                          (self._state.get("band_npts") or {}).items()},
            "band_timestamps": {
                str(k): v for k, v in
                (self._state.get("band_timestamps") or {}).items()},
            # Audit trail: each time a band recompute renumbered the bands and
            # cleared the export/collection/points-per-cell tracking, one record
            # of exactly what was lost (timestamped) is appended here so a
            # mid-acquisition reset is always reconstructable.
            "band_audit": list(self._state.get("band_audit") or []),
            "measured_ids": sorted(
                int(i) for i in (self._state.get("measured_ids") or set())),
        }

        manifest = {
            "schema_version": _SESSION_SCHEMA_VERSION,
            "app": "raman_cell_explorer.targeting_setup",
            "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "bright_field": {
                "filename": self._state.get("bf_orig_name") or _os.path.basename(bf_path),
                "stored_as": bf_stored,
                "sha256": None,                 # filled by the worker
                "shape": list(self._state["bf_img"].shape),
            },
            "landmarks": [
                {"label": lm.get("label"),
                 "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                 "stage": (list(lm["stage"]) if lm.get("stage") else None),
                 "z": lm.get("z")}     # focus Z round-trips (restore coerces it)
                for lm in self._state["landmarks"]],
            "pixel_size_um": float(self._pxsz_spin.value()),
            "blanks": int(self._blank_spin.value()),
            "points_per_cell": int(self._pts_per_cell_spin.value()),
            # Acquisition provenance + time-estimate inputs (Target Setup
            # "Acquisition & time estimate" section).
            "laser_power_mw": float(self._laser_power_spin.value()),
            "acq_objective": self._acq_obj_combo.currentText(),
            "acq_integration_s": float(self._integration_spin.value()),
            "acq_accumulations": int(self._accum_spin.value()),
            "focal_tile_um": int(self._focal_tile_spin.value()),
            "output_csv": self._out_csv_edit.text().strip()
                          or self._out_csv_edit.placeholderText().strip(),
            "avg_cell_diam_px": self._state.get("avg_cell_diam_px"),
            "roi_source": str(self._cfg.get("targeting", {}).get("roi_source", "polygon")),
            "scan": (
                {"filename": _os.path.basename(self._state["scan_path"]),
                 "stored_as": "scan.csv"}
                if (self._state.get("scan_path") and _os.path.exists(self._state["scan_path"]))
                else None
            ),
            "fluorescence": fl_manifest,
            "display": display_manifest,
        }

        # Per-cell table → CSV string (fast, pure data; done on main thread).
        mosaic_cells_csv = None
        _mc = self._state.get("mosaic_cells")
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
            results_snapshot = self._compute_results_snapshot()
            if results_snapshot:
                results_csv = self._results_snapshot_csv(results_snapshot)
        except Exception as _re:
            _logger.warning(f"[session] results snapshot skipped: {_re}")
            results_snapshot = None
        try:
            _rc = self._results_embcache_path()
            results_emb_path = str(_rc) if _rc.exists() else None
        except Exception:
            results_emb_path = None

        _plp = self._state.get("point_list_path")
        _sp = self._state.get("scan_path")
        _bpx = self._state.get("blank_px")
        data = {
            "zip_path": path,
            "manifest": manifest,
            "bf_path": bf_path, "bf_stored": bf_stored,
            "fl_path": _fl_path, "fl_stored": fl_stored,
            "labels": self._state.get("labels"),
            "nucleus_mask": self._state.get("nucleus_mask"),
            "nucleus_manual_mask": self._state.get("nucleus_manual_mask"),
            "point_list_path": (_plp if (_plp and _os.path.exists(_plp)) else None),
            "scan_path": (_sp if (_sp and _os.path.exists(_sp)) else None),
            "exclusions_log_path": (_exclusions_log_path()
                if _os.path.exists(_exclusions_log_path()) else None),
            "stitch_plan": (self._state.get("stitch")
                            if (self._state.get("stitch")
                                and self._state["stitch"].get("plan")) else None),
            "mosaic_cells_csv": mosaic_cells_csv,
            "gates": _fl_typed["gates"] or None,
            "region_polys": self._state.get("region_polys") or None,
            "include_polys": self._state.get("include_polys") or None,
            "blank_px": ([[float(x), float(y)] for x, y in _bpx] if _bpx else None),
            # Stable blank ids + monotonic counter, so blank_NNN names stay fixed per
            # physical blank across a save/restore (see blank_ids.py).
            "blank_ids": (list(self._state.get("blank_ids")) if self._state.get("blank_ids")
                          else None),
            "blank_seq": (int(self._state.get("blank_seq", 0)) or None),
            "layer_display": self._state.get("layer_display") or None,
            "nucleus_cell_status": ({str(k): v for k, v in
                                    self._state["nucleus_cell_status"].items()}
                                    if self._state.get("nucleus_cell_status")
                                    else None),
            "scale_bar": self._state.get("scale_bar") or None,
            "results_emb_path": results_emb_path,
            "results_snapshot": results_snapshot,
            "results_csv": results_csv,
            # Acquired banded Raman data (per-cell means + per-point spectra),
            # passed as the in-memory MergedResult so _write_session_zip can
            # bundle it INTO the zip (self-contained) — even if the external
            # merged_per_cell_spectra.npz was moved/deleted. Was previously only
            # referenced by external path, which silently lost the data.
            "band_results": self._state.get("band_results"),
        }

        # ---- Write the zip on a worker thread behind the busy dialog ------
        self._state["_saving"] = True
        self._show_loading(f"Saving {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_saving"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"ERROR saving session: {res}", color="red")
                return
            _scan_note = " (incl. Raman scan)" if data["scan_path"] else ""
            self._log(f"✓ Saved session{_scan_note} → {_os.path.basename(path)}")

        import qt_worker as _qw
        self._state["_save_sig"] = _qw.run_in_thread(     # write the zip off-thread, notify on the main one
            lambda: self._write_session_zip(data), _on_done, name="session-save")


    def _lod_update_single(self):
        """Detail layer for a single in-memory pre-stitched TIFF: when zoomed
        in past a threshold, crop the visible region from the full-res array
        (_state["bf_img"]) onto _bf_detail so native pixels show through the
        downsampled overview; clear it when zoomed out. No-op until a big BF
        (overview downsample factor > 1) is loaded.

        To keep panning sharp, the crop covers the viewport PLUS a margin, and
        a re-crop is skipped entirely while the viewport stays inside the
        already-loaded crop — so short drags never flash the blurry overview."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF_lod
        full = self._state.get("bf_img")
        ds = self._state.get("bf_overview_ds", 1)
        if full is None or ds <= 1:
            self._bf_detail.clear(); self._lod_detail_region["box"] = None
            return
        try:
            H, W = int(full.shape[0]), int(full.shape[1])
            (vx0, vx1), (vy0, vy1) = self._plot.getViewBox().viewRange()
            x0 = max(0, int(vx0)); y0 = max(0, int(vy0))
            x1 = min(W, int(_np.ceil(vx1))); y1 = min(H, int(_np.ceil(vy1)))
            vw = x1 - x0; vh = y1 - y0
            DETAIL_MAX = 4000     # only crop once the view is small/cheap enough
            if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                self._bf_detail.clear(); self._lod_detail_region["box"] = None
                return
            # Already-loaded native pixels cover the viewport → nothing to do.
            # A crop stays valid for any sub-view of the region it covers, so
            # small pans (and zoom-ins) reuse it instead of flashing the
            # overview — this is what removes the blur on a short drag.
            box = self._lod_detail_region["box"]
            if (box is not None and self._bf_detail.isVisible()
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
            lv = getattr(self._bf_item, "levels", None)
            if lv is not None:
                self._bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])),
                                    autoLevels=False)
            else:
                self._bf_detail.setImage(crop, autoLevels=False)
            self._bf_detail.setRect(_QRectF_lod(float(cx0), float(cy0),
                                           float(cx1 - cx0), float(cy1 - cy0)))
            self._bf_detail.setVisible(self._tgl_bf.isChecked())
            self._lod_detail_region["box"] = (cx0, cy0, cx1, cy1)
        except Exception as _exc:
            _logger.debug(f"[LOD-single] detail skipped: {_exc}")
            self._bf_detail.clear(); self._lod_detail_region["box"] = None


    def _lod_update(self):
        """When a stitched mosaic is loaded and the user zooms in past a
        threshold, composite full-resolution pixels for the visible region
        from the original tiles and show them over the overview. Cleared
        (overview only) when zoomed out or no mosaic is loaded."""
        import numpy as _np
        from qtpy.QtCore import QRectF as _QRectF_lod
        st = self._state.get("stitch")
        if not st or not st.get("plan"):
            self._lod_update_single()      # single pre-stitched TIFF detail path
            return
        try:
            import tifffile as _tff3
            plan = st["plan"]; fac = st["overview_factor"]; bfk = st["bf_channel"]
            tw, th = plan["tw"], plan["th"]; W, H = plan["W"], plan["H"]
            (vx0, vx1), (vy0, vy1) = self._plot.getViewBox().viewRange()
            fx0 = max(0.0, vx0 * fac); fy0 = max(0.0, vy0 * fac)
            fx1 = min(float(W), vx1 * fac); fy1 = min(float(H), vy1 * fac)
            vw = fx1 - fx0; vh = fy1 - fy0
            DETAIL_MAX = 5000  # full-res px; only load detail when zoomed in
            if vw <= 1 or vh <= 1 or max(vw, vh) > DETAIL_MAX:
                self._bf_detail.clear()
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
                    _logger.debug(f"[LOD] flat-field skipped: {_ffe}")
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
            lv = getattr(self._bf_item, "levels", None)
            if lv is not None:
                self._bf_detail.setImage(crop, levels=(float(lv[0]), float(lv[1])))
            else:
                self._bf_detail.setImage(crop)
            self._bf_detail.setRect(_QRectF_lod(fx0i / fac, fy0i / fac,
                                           cw / fac, ch / fac))
            self._bf_detail.setVisible(self._tgl_bf.isChecked())   # respect BF toggle
        except Exception as _exc:
            _logger.debug(f"[LOD] detail load skipped: {_exc}")
            self._bf_detail.clear()


    def _update_sample_preview(self, *_a):
        import pyqtgraph as _pg_setup
        try:
            if not self._chk_preview_pts.isChecked():
                self._sample_pts_item.setData([], [])
                return
            # Scope to the cells that will actually be exported: the banded /
            # gated cells (coloured by gate) once bands are computed; else fall
            # back to every included cell (cyan) so it still works pre-banding.
            bp = self._state.get("band_plan")
            if bp is not None:
                _cells = bp.get("cells") or []
                _cgroup = bp.get("cell_group") or {}
            else:
                _cells = [c for c in (self._state.get("mosaic_cells") or [])
                          if not c.get("excluded")]
                _cgroup = {}
            _n = int(self._pts_per_cell_spin.value())
            if not _cells:
                self._sample_pts_item.setData([], [])
                return
            try:
                self._show_loading(f"Placing {_n} points/cell over "
                              f"{len(_cells)} cells…")
            except Exception:
                _logger.debug("sample-points loading indicator display skipped", exc_info=True)
            try:
                # Display is in overview coords (÷fac), same as the green
                # centroids — divide our cell-frame points to match.
                _fac = (self._state.get("stitch") or {}).get("overview_factor",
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
                    for _x, _y in self._cached_sample_points(_c, _n):
                        _xs.append(_x / _fac)
                        _ys.append(_y / _fac)
                        _brs.append(_b)
                self._sample_pts_item.setData(_xs, _ys, brush=_brs)
            finally:
                try:
                    self._hide_loading()
                except Exception:
                    _logger.debug("loading indicator hide skipped", exc_info=True)
        except Exception as _e:
            _logger.debug(f"[preview] sample points failed: {_e}")

    def _on_compute_readouts(self):
        import fl_channels as _flc
        cells = self._state.get("mosaic_cells") or []
        stack = self._state["fl"]["stack"]
        if not cells:
            self._log("Segment cells first.", color="red")
            return
        if stack is None:
            self._log("Load an FL tiff first.", color="red")
            return
        if self._state.get("_readouts_running"):
            return                                   # ignore re-entrant calls
        chans = [(ch["index"],
                  ch["name_w"].text().strip() or f"ch{ch['index']}")
                 for ch in self._state["fl"]["channels"]
                 if ch["mode_w"].currentText() == "intensity"]
        if not chans:
            self._log("No intensity channels configured.", color="red")
            return
        # Computed on the MAIN thread on purpose. A background-threaded version
        # hard-crashed the app: numpy + matplotlib.path + scipy running on a Qt
        # worker thread isn't reliably safe and can segfault (no catchable
        # error). The busy dialog is shown + painted first so there is still a
        # visible indicator; the window may read "busy" during a long compute.
        flatfield_on = self._chk_flatfield.isChecked()
        method = self._ff_method_combo.currentData() or "local"
        labels = self._state.get("labels")
        cmask = (labels > 0) if labels is not None else None
        self._state["_readouts_running"] = True
        self._show_loading("Computing per-cell readouts …")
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
                        self._log(f"Channel '{name}': flat-field corrected "
                             "(per image).", color="gray")
                    else:
                        self._log(f"Channel '{name}': flat-field skipped — too "
                             "little background.", color="orange")
                for c in cells:
                    # Key per-cell readouts by the STABLE channel id (plane index), not the
                    # mutable name, so a later rename never orphans them. `name` is kept for
                    # the log lines / flat-field messages only.
                    c.setdefault("fl", {})[_flc.cid(idx)] = readouts.get(c.get("id"))
                vals = [v for v in readouts.values() if v == v]  # drop NaN
                if vals:
                    self._log(f"Channel '{name}': readout range "
                         f"[{min(vals):.1f}, {max(vals):.1f}] over "
                         f"{len(vals)} cells.")
        except Exception as _exc:
            self._log(f"ERROR computing readouts: {_exc}", color="red")
        finally:
            self._state["_readouts_running"] = False
            self._hide_loading()
        self._refresh_readouts_indicator()


    def _nucleus_cell_footprint(self):
        """Full-res boolean 'inside any segmented cell' mask (labels>0), or None
        if there are no cells. Used to hide auto-nuclei outside cell borders."""
        import numpy as _np
        labs = self._ensure_blank_labels()
        if labs is None:
            return None
        try:
            return _np.asarray(labs) > 0
        except Exception:
            return None


    def _refresh_nucleus_points(self, disp=None):
        """Draw the acquired Raman points on the BF. If the Ask 'Nuclear vs
        cytoplasm' analysis has run, points are colored by region; otherwise the
        acquired points are shown in the nuclear color (unlabeled). Colors, dot
        size, and visibility come from the Display-layers (raman_points) settings;
        coords are ÷overview_factor to match the sample-point preview / centroids."""
        import pyqtgraph as _pg_setup
        import layer_display as _lds
        if disp is not None:
            self._state["nucleus_point_disp"] = list(disp)
        d = self._state.get("nucleus_point_disp")
        if not d:                                  # no labels yet -> show acquired
            d = self._acquired_points_disp()
        d = d or []
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        rp = (self._state.get("layer_display") or _lds.default_settings())["raman_points"]
        _bn = _pg_setup.mkBrush(*rp["color_nuclear"], 220)     # nuclear/unlabeled
        _bc = _pg_setup.mkBrush(*rp["color_cytoplasm"], 220)   # cytoplasm
        _xs, _ys, _brs = [], [], []
        for _x, _y, _lab in d:
            _xs.append(float(_x) / fac); _ys.append(float(_y) / fac)
            _brs.append(_bc if _lab == "cytoplasm" else _bn)
        self._nucleus_points_item.setData(_xs, _ys, brush=_brs,
                                     size=int(rp["size"]))
        self._nucleus_points_item.setVisible(bool(rp["visible"]) and bool(d))


    def _show_nucleus_overlay(self, mask):
        """Draw the in-cell nucleus regions as a single filled+outlined vector
        path — fill and outline share the exact same full-res boundary, so they
        always coincide at any zoom. Auto-nuclei that fall entirely outside any
        cell border (aiSEGcell debris false-positives) are hidden; the raw mask
        in _state['nucleus_mask'] is untouched (analysis only tests in-cell
        points, so it is unaffected)."""
        import numpy as _np
        from qtpy.QtGui import QPainterPath as _QPP
        _m = _np.asarray(mask, dtype=bool)
        _foot = self._nucleus_cell_footprint()
        if _foot is not None and _foot.shape == _m.shape:
            _m = _m & _foot
        self._state["nucleus_mask_disp"] = _m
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
            _logger.debug(f"[nucleus] contour path skipped: {_ce}")
        self._nucleus_outline_item.setPath(_path)
        self._nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
        # Manual (hand-drawn) nuclei -> cyan outline on top of the magenta path.
        _mm = self._state.get("nucleus_manual_mask")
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
            _logger.debug(f"[nucleus] manual contour skipped: {_mce}")
        self._nucleus_manual_item.setPath(_mpath)


    def _apply_layer_display(self):
        """Push _state['layer_display'] onto every controlled item. Single source
        of truth for visibility/opacity/color/thickness/size of the five layers."""
        import pyqtgraph as _pg_setup
        import layer_display as _lds
        ld = self._state.get("layer_display") or _lds.default_settings()
        cf = ld["cell_fills"]
        self._coverage_item.setVisible(False)   # legacy raster overlay never shown
        # Vector status fills: opacity/visibility from the Cell-fills layer; the
        # manual-excluded (purple, status 4) fill is ALSO gated by the separate
        # 'Excluded cells' toggle so you can hide just those.
        _cf_exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
        for _sfill, _itfill in self._cell_fill_items.items():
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
                _logger.debug("cosmetic pen flag on cell outline pen failed", exc_info=True)
            return _p
        self._mosaic_outlines_item.setPen(_cos_pen(tuple(co["color"]), _wid))
        self._mosaic_excl_outlines_item.setPen(_cos_pen(_EXCL_PURPLE, _wid))
        self._mosaic_region_outlines_item.setPen(_cos_pen(_REGION_GREY, _wid))
        self._mosaic_manual_outlines_item.setPen(_cos_pen((0, 220, 220), _wid))
        for _it in (self._mosaic_outlines_item, self._mosaic_manual_outlines_item,
                    self._mosaic_region_outlines_item):
            _it.setOpacity(float(co["opacity"])); _it.setVisible(bool(co["visible"]))
        # Manually-excluded (purple) outlines + dots are ALSO gated by the
        # separate 'Excluded cells' toggle, so you can keep the good outlines.
        _exc_vis = bool((ld.get("excluded_cells") or {}).get("visible", True))
        self._mosaic_excl_outlines_item.setOpacity(float(co["opacity"]))
        self._mosaic_excl_outlines_item.setVisible(bool(co["visible"]) and _exc_vis)
        self._mosaic_excl_dots_item.setVisible(_exc_vis)
        cc = ld["cell_centroids"]
        self._mosaic_cells_item.setBrush(_pg_setup.mkBrush(*cc["color"], 180))
        self._mosaic_cells_item.setSize(int(cc["size"]))
        self._mosaic_cells_item.setOpacity(float(cc["opacity"]))
        self._mosaic_cells_item.setVisible(bool(cc["visible"]))
        no = ld["nucleus_overlay"]
        _have = self._state.get("nucleus_mask") is not None
        self._nucleus_overlay_item.setVisible(False)      # replaced by the vector path
        from qtpy.QtGui import (QColor as _QC_n, QPen as _QPen_n,
                                QBrush as _QBr_n)
        _nc = tuple(int(v) for v in no["color"])
        _pen = _QPen_n(_QC_n(_nc[0], _nc[1], _nc[2]))
        _pen.setWidthF(float(no["thickness"])); _pen.setCosmetic(True)
        self._nucleus_outline_item.setPen(_pen)
        self._nucleus_outline_item.setBrush(_QBr_n(_QC_n(_nc[0], _nc[1], _nc[2], 120)))
        self._nucleus_outline_item.setOpacity(float(no["opacity"]))
        self._nucleus_outline_item.setVisible(bool(no["visible"]) and _have)
        # Hand-drawn nuclei: cyan outline (fixed color = provenance), following
        # the nucleus layer's thickness/opacity/visibility. No fill (reads as an
        # edge over the magenta path). Same cyan as manual cell outlines.
        _mpen = _QPen_n(_QC_n(0, 220, 220))
        _mpen.setWidthF(float(no["thickness"])); _mpen.setCosmetic(True)
        self._nucleus_manual_item.setPen(_mpen)
        self._nucleus_manual_item.setOpacity(float(no["opacity"]))
        _have_manual = self._state.get("nucleus_manual_mask") is not None
        self._nucleus_manual_item.setVisible(bool(no["visible"]) and _have and _have_manual)
        # Selected-nucleus highlight: bright white, thicker; visibility is driven
        # by the edit handlers (only shown while a nucleus is selected).
        _spen = _QPen_n(_QC_n(255, 255, 255))
        _spen.setWidthF(max(2.0, float(no["thickness"]) + 1.0)); _spen.setCosmetic(True)
        self._nuc_sel_item.setPen(_spen)
        self._refresh_nucleus_points()   # colors/size/visibility from raman_points


    def _on_segment_nuclei(self):
        import nucleus_seg as _nuc
        from qtpy.QtCore import Qt
        import threading
        bf = self._state.get("bf_img")
        if bf is None:
            self._log("Load a Bright Field image first.", color="orange")
            return
        if self._state.get("_nuc_seg_running"):
            self._log("Nucleus segmentation already running — please wait.",
                 color="orange")
            return
        if not _nuc.aisegcell_available():
            self._log("aiSEGcell is not installed. Run: pip install aisegcell",
                 color="red")
            return

        ckpt = _nuc.default_checkpoint_path()
        need_download = not ckpt.exists()
        if need_download:
            from qtpy.QtWidgets import QMessageBox as _QMB
            ans = _QMB.question(
                self._central, "Download nucleus model?",
                "The aiSEGcell nucleus model (~158 MB) is not downloaded "
                "yet. Download it now? (one-time)")
            if ans != _QMB.StandardButton.Yes:
                return
            self._log("Downloading aiSEGcell nucleus model (~158 MB)…")

        from qtpy.QtWidgets import QProgressDialog as _QPDnuc
        self._state["_nuc_seg_running"] = True
        self._nuc_status.setText("Segmenting nuclei…")
        dlg = _QPDnuc("Segmenting nuclei…", None, 0, 100, self._central)
        dlg.setWindowTitle("Nucleus segmentation")
        dlg.setCancelButton(None)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        import napari_explorer as _ne_cap
        _ne_cap.hide_in_capture(dlg)     # invisible under the headless capture harness

        sig = self._NucSegSignals()
        self._state["_nuc_seg_sig"] = sig     # keep a ref so it isn't GC'd

        def _on_prog(frac):
            dlg.setValue(max(0, min(100, int(frac * 100))))

        def _on_done(res):
            self._state["_nuc_seg_running"] = False
            try:
                dlg.reset(); dlg.close(); dlg.deleteLater()
            except Exception:
                _logger.debug("nucleus segmentation progress dialog cleanup failed", exc_info=True)
            if isinstance(res, Exception):
                self._nuc_status.setText("Nucleus segmentation failed (see log).")
                import traceback
                traceback.print_exception(type(res), res, res.__traceback__)
                self._log(f"ERROR during nucleus segmentation: {res}", color="red")
                return
            # `res` is the full-res probability map. Two-pass: threshold 0.5,
            # then recover missed cells at a relaxed 0.3 within their footprint.
            _prob = res
            _labels = self._ensure_blank_labels()
            _cells = self._state.get("mosaic_cells") or []
            _cids = [int(c["id"]) for c in _cells if c.get("id") is not None]
            if _labels is not None and _cids:
                _mask, _cstat = _nuc.coverage_two_pass(_prob, _labels, _cids,
                                                       hi=0.5, lo=0.3)
            else:
                _mask = _prob >= 0.5
                _cstat = {}
            self._state["nucleus_mask"] = _mask
            self._state["nucleus_cell_status"] = _cstat
            # Re-segmentation may have given a nucleus to a cell previously excluded for "no_nucleus"
            # — reconcile the gates so it re-enters acquisition + analysis (and gets an audit row) now,
            # instead of lingering excluded until some later unrelated recompute frees it silently.
            self._recompute_spatial_gates()
            self._state["acquired_points_disp"] = None   # relabel points vs new nuclei
            self._show_nucleus_overlay(_mask)
            self._show_mosaic_cells()        # a freed cell must reappear in the mosaic overlay
            self._apply_layer_display()
            _n_auto = sum(1 for v in _cstat.values() if v == "auto")
            _n_relax = sum(1 for v in _cstat.values() if v == "relaxed")
            _n_none = sum(1 for v in _cstat.values() if v == "none")
            _frac_nuc = 100.0 * float(_mask.sum()) / float(max(1, _mask.size))
            if _cstat:
                _n_have = _n_auto + _n_relax
                self._nuc_status.setText(
                    f"{_n_have} of {len(_cstat)} cells have a nucleus "
                    f"({_n_relax} via relaxed retry); {_n_none} have none.")
                self._log(f"✓ Nuclei: {_n_have}/{len(_cstat)} cells found "
                     f"({_n_relax} relaxed, {_n_none} none). "
                     f"{_frac_nuc:.1f}% of the BF is nuclear.")
                self._btn_excl_nonuc.setEnabled(_n_none > 0)
            else:
                self._nuc_status.setText(
                    f"Done — {_frac_nuc:.1f}% of the image is nuclear.")
                self._log(f"✓ Nucleus segmentation done — {_frac_nuc:.1f}% of the "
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


    def _render_cell_fills(self, measured, target, present):
        """Fill each cell's stored outline polygon by coverage status, as one
        vector QGraphicsPathItem per status colour. Crisp at any zoom (hugs the
        outline exactly), unlike the legacy strided-down RGBA overlay. Manual-
        excluded (purple, status 4) is always built; its visibility follows the
        'Excluded cells' toggle in _apply_layer_display."""
        import cell_fill as _cfill
        from qtpy.QtGui import QPainterPath as _QPP_cf, QPolygonF as _QPoly_cf
        from qtpy.QtCore import QPointF as _QPt_cf
        _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        _ms = set(int(v) for v in (measured or ()))
        _tg = set(int(v) for v in (target or ()))
        _pr = set(int(v) for v in (present or ()))
        _paths = {_s: _QPP_cf() for _s in _cfill.STATUS_COLORS}
        for _c in (self._state.get("mosaic_cells") or []):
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
        for _s, _it in self._cell_fill_items.items():
            _it.setPath(_paths[_s])


    def _refresh_cov_counts(self):
        """Recompute the section-5 'Measured / Remaining / …' tally from the cached
        coverage args, subtracting currently-excluded cells so the numbers stay
        consistent with the (filtered) analysis after a post-acquisition exclusion.
        No-op until a scan/coverage has populated _cov_args."""
        _a = self._state.get("_cov_args")
        if not _a:
            return
        _labels, _measured, _target, _present = _a
        _excl = {int(c["id"]) for c in (self._state.get("mosaic_cells") or [])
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
        self._lbl_cov_counts.setText(_msg)
        self._lbl_cov_counts.setStyleSheet("color: black;")
        self._btn_export_remaining.setEnabled(n_remaining > 0)


    def _show_coverage_image(self, labels, measured, target, present):
        """Render the section-5 coverage status fills. Cached args let the
        'Excluded cells' toggle rebuild without recomputing the id sets. Kept the
        name + (labels, measured, target, present) signature so every call site is
        unchanged; `labels` is retained only for the cached-arg contract."""
        self._state["_cov_args"] = (labels, measured, target, present)
        self._render_cell_fills(measured, target, present)
        self._coverage_item.setVisible(False)   # legacy raster overlay stays hidden


    def _rerender_coverage(self):
        """Rebuild the coverage fills from the last args — used when the
        'Excluded cells' toggle changes which excluded cells are filled."""
        _a = self._state.get("_cov_args")
        if _a:
            self._show_coverage_image(*_a)


    def _ensure_exclusion_log(self, path):
        """Make `path` exist with the current header. If it holds an older, narrower
        header (a session saved before these columns existed), migrate it in place
        (schema + migration live in exclusion_log.py) so the file never goes ragged."""
        import exclusion_log as _elog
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
            _logger.warning(f"[exclusions] header migrate skipped: {_e}")


    def _append_exclusion_log(self, cell, action):
        """Append one timestamped exclude/restore event to exclusions_log.csv.
        Records was_measured (whether the cell had acquired Raman at removal time —
        i.e. a POST-acquisition removal), the reason, and the OS user, so a later
        scientist can audit who removed what and when. Append-only; auto-migrates
        an older narrower log."""
        import exclusion_log as _elog
        import os as _osx, csv as _csvx
        try:
            path = _exclusions_log_path()
            _osx.makedirs(_osx.path.dirname(path) or ".", exist_ok=True)
            self._ensure_exclusion_log(path)
            _meas = bool(cell.get("id") in (self._state.get("measured_ids") or set()))
            with open(path, "a", newline="", encoding="utf-8") as _f:
                _csvx.writer(_f).writerow([
                    _exclusion_log_now(), cell.get("id"),
                    f"{cell['x']:.1f}", f"{cell['y']:.1f}",
                    cell.get("area_px", ""), action,
                    cell.get("excl_reason", "") or "",
                    "true" if _meas else "false", _exclusion_log_user()])
        except Exception as _e:
            self._log(f"[exclusions] could not write log: {_e}", color="red")


    def _toggle_cell_exclusion(self, x, y):
        """Toggle the excluded flag of the cell at (x, y) in full-res px.
        Prefers the cell whose outline polygon contains the click; falls back
        to the nearest centroid within ~40 px."""
        cells = self._state.get("mosaic_cells") or []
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
            self._log("Exclude: no cell at that spot.")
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
        self._recompute_spatial_gates()
        # Keep the audit trail truthful: if a "restore" left the cell still gated
        # out (region/include polygon), don't claim it was fully restored.
        if action == "restored" and target.get("excluded"):
            action = "restored_but_gated"
        self._append_exclusion_log(target, action)
        self._show_mosaic_cells()
        # Repaint the canvas so the exclusion is visible immediately: the status
        # fill flips to purple (or the cell vanishes if the Excluded toggle is off)
        # and the cell's acquired Raman dots disappear. Mirrors the cell-edit resync.
        # Null BOTH point caches: acquired_points_disp (unlabeled) AND
        # nucleus_point_disp (the Ask nuc-vs-cyt labeled overlay, which otherwise
        # shadows the filtered fallback and keeps the excluded cell's dots painted).
        self._state["acquired_points_disp"] = None
        self._state["nucleus_point_disp"] = None
        self._refresh_nucleus_points()                  # redraw dots (now filtered)
        self._rerender_coverage()                       # rebuild status fills
        self._refresh_cov_counts()                      # keep the tally consistent
        self._apply_layer_display()                     # honor the Excluded-cells toggle
        # The exclusion is recorded on the cell (mosaic_cells[*]['excluded']); the analysis
        # dataset drops (or re-admits) its spectra when Explore/Results next rebuilds via the
        # analysis_ingest excluded_ids choke-point. (A bare _build_from_band_results() call used
        # to sit here, but that is an ExploreWindow closure and was an unresolved global in this
        # module since the E13 extraction — it never ran. Removed: rebuilding while the user is in
        # Targeting Setup, not viewing analysis, had no visible effect anyway.)
        _n = sum(1 for c in cells if c.get("excluded"))
        self._log(f"Cell {target.get('id')} {action} — {_n} excluded "
             f"(purple; dropped from the point list and all analysis).")


    def _set_band_results(self, res):
        """Make `res` the ACTIVE merged Raman analysis source and refresh Explore.
        Shared by the per-band loader and the bulk loader so ANY band-result load
        feeds the analysis and auto-opens the spectral viewer (Explore's
        _maybe_autobuild switches to Raman mode whenever band_results exists). A
        monotonic generation counter makes the token change on every update so the
        rebuild always fires, and stays collision-free across sessions."""
        self._state["band_results"] = res
        self._state["band_results_gen"] = int(self._state.get("band_results_gen", 0)) + 1
        self._state["band_results_token"] = (
            f"bandresults:live:{self._state['band_results_gen']}:"
            f"{res.spectra.shape[0]}")
        self._state["acquired_points_disp"] = None    # new points → recompute overlay
        try:
            self._refresh_nucleus_points()
        except Exception:
            _logger.debug("nucleus points overlay refresh skipped", exc_info=True)
        try:                                  # refresh Explore if already built
            self._explore_source.autobuild()
        except Exception as _abe:
            # This fires on every band load, so a silent failure would leave a
            # stale/blank viewer with no clue — log it (never raises).
            self._log(f"[bands] Explore refresh after loading Raman data failed: "
                 f"{_abe}", color="orange")


    def _laser_na(self):
        try:
            v = float(self._na_edit.text())
            return v if v > 0 else None
        except (ValueError, TypeError):
            return None


    def _laser_spot_diam_um(self):
        """Diffraction-limited spot diameter (µm), or None if NA invalid."""
        na = self._laser_na()
        return (1.22 * (self._laser_nm / 1000.0) / na) if na else None


    def _laser_spot_radius_px(self):
        """Spot radius in BF pixels, or None if no calibration / NA yet."""
        d = self._laser_spot_diam_um()
        umpp = self._state.get("um_per_px")
        if not d or not umpp or umpp <= 0:
            return None
        return (d / 2.0) / umpp


    def _lm_stage_from_fields(self, x_w, y_w):
        xv, yv = _lm_num(x_w.text()), _lm_num(y_w.text())
        if xv is None or yv is None:
            return None
        return [xv, yv]


    def _update_err_circle(self):
        r = self._state.get("_fit_worst_px")
        if not self._err_circle.isVisible() or not r or r <= 0:
            return
        p = self._err_circle.pos(); s = self._err_circle.size()
        cx = p.x() + s.x() / 2.0; cy = p.y() + s.y() / 2.0
        self._err_circle.setSize([2 * r, 2 * r], update=False)
        self._err_circle.setPos([cx - r, cy - r])


    def _update_laser_circle(self):
        r = self._laser_spot_radius_px()
        if not self._laser_circle.isVisible() or not r or r <= 0:
            return
        p = self._laser_circle.pos(); s = self._laser_circle.size()
        cx = p.x() + s.x() / 2.0; cy = p.y() + s.y() / 2.0
        self._laser_circle.setSize([2 * r, 2 * r], update=False)
        self._laser_circle.setPos([cx - r, cy - r])


    def _refresh_laser_label(self):
        d = self._laser_spot_diam_um()
        if not d:
            self._lbl_laser_spot.setText("Spot: enter NA")
            self._lbl_laser_spot.setStyleSheet("color: gray;")
            return
        r = self._laser_spot_radius_px()
        px = f"  ({2 * r:.1f} px)" if r else "  (run fit for px)"
        self._lbl_laser_spot.setText(f"{self._laser_nm:.0f} nm spot Ø {d:.2f} µm{px}")
        self._lbl_laser_spot.setStyleSheet("color: #0a6a0a;")


    def _redraw_corners(self):
        # A dot at EVERY placed landmark pixel (complete or not).
        import numpy as _np
        import landmarks as _lmk
        allpx = [lm["pixel"] for lm in self._state["landmarks"] if lm.get("pixel")]
        if allpx:
            self._corners_item.setData([p[0] for p in allpx],
                                  [p[1] for p in allpx])
        else:
            self._corners_item.setData([], [])
        # Outline = convex hull of the COMPLETE landmarks — the export
        # boundary: targets outside it are dropped (no extrapolation past the
        # outer fiducials).
        if self._polygon_item is not None:
            try:
                hull = _lmk.convex_hull_polygon(self._corner_pts())
                if hull is not None and len(hull) >= 3:
                    hx = _np.array([v[0] for v in hull] + [hull[0][0]], float)
                    hy = _np.array([v[1] for v in hull] + [hull[0][1]], float)
                    self._polygon_item.setData(hx, hy)
                else:
                    self._polygon_item.setData(_np.array([], float),
                                          _np.array([], float))
            except Exception:
                pass  # cosmetic — don't break the click handler


    def _refresh_fit_accuracy(self):
        """Fit over the complete landmarks and report RMS + per-landmark
        residuals (worst highlighted in its table row) so a mistyped coord is
        easy to spot. Publishes µm/px early (Explore Cell Area axis). Needs ≥3
        complete landmarks (pixel + stage)."""
        import numpy as _np
        import landmarks as _lmk
        lms = self._state["landmarks"]
        comp = _lmk.complete_landmarks(lms)
        bf = self._state.get("bf_img")
        for rw in self._lm_row_widgets:                    # clear residual cells
            rw["res"].setText("—")
            rw["res"].setStyleSheet("color: gray; font-size: 11px;")
        if len(comp) < 3 or bf is None:
            # No valid fit -> DROP the fit-derived values so nothing downstream reads a registration
            # that no longer exists: _toggle_err_circle gates on _fit_worst_px (its "no fit yet" guard
            # then fires), and _laser_spot_radius_px + the Explore Cell-Area axis reuse um_per_px.
            # Otherwise "Clear all" landmarks leaves the error-circle drawable at the DELETED fit's
            # precision while the text correctly says "need >=3" (task_48230369).
            self._state.pop("_fit_worst_px", None)   # transient plain key -> drop it
            self._state["um_per_px"] = None           # routed AppState field (default None): SET it;
            #                                           a routed key can't be popped/deleted
            self._lbl_fit_accuracy.setText(
                f"Fit accuracy: need ≥3 complete landmarks "
                f"(have {len(comp)}) + a BF image.")
            self._lbl_fit_accuracy.setStyleSheet("color: gray;")
            self._lbl_fit_accuracy.setToolTip("")
            return
        try:
            from landmark_fit import fit_pixel_to_stage as _fps
            _tc = self._cfg.get("targeting", {})
            P, S = _lmk.landmark_arrays(lms)
            cal = _fps(P, S,
                       min_landmarks=int(_tc.get("landmark_min_count", 3)),
                       source_size=bf.shape, auto_flip=True)
        except Exception as exc:
            self._lbl_fit_accuracy.setText(f"Fit accuracy: could not fit — {exc}")
            self._lbl_fit_accuracy.setStyleSheet("color: #b00;")
            return
        umpp = abs(cal.transform.a)
        if umpp:
            self._state["um_per_px"] = umpp        # calibrate early (Explore axis)
        rms_um = float(cal.rms_residual_um)
        rms_px = rms_um / umpp if umpp else float("nan")
        res = list(cal.residuals_um)
        worst_um = float(max((abs(r) for r in res), default=rms_um))
        worst_px = worst_um / umpp if umpp else float("nan")
        self._state["_fit_worst_px"] = worst_px    # error-circle radius
        # Map residuals back to the COMPLETE landmarks' table rows (in order).
        comp_idx = [i for i, lm in enumerate(lms)
                    if lm.get("pixel") is not None
                    and lm.get("stage") is not None]
        worst_k = int(_np.argmax([abs(r) for r in res])) if res else -1
        for k, gi in enumerate(comp_idx):
            if gi < len(self._lm_row_widgets) and k < len(res):
                self._lm_row_widgets[gi]["res"].setText(f"{res[k]:.2f}")
                self._lm_row_widgets[gi]["res"].setStyleSheet(
                    ("color: #b00; font-weight: bold;" if k == worst_k
                     else "color: #444;") + " font-size: 11px;")
        adp = self._state.get("avg_cell_diam_px")
        _pct = (f" ≈ {100.0 * rms_px / adp:.0f}% of a cell"
                if adp and adp > 0 else "")
        _max = float(_tc.get("landmark_max_rms_residual_um", 5.0))
        ok = rms_um <= _max
        self._lbl_fit_accuracy.setText(
            f"Fit RMS: {rms_um:.2f} µm ({rms_px:.1f} px{_pct}) over "
            f"{len(comp)} landmarks; worst {worst_um:.2f} µm"
            + ("" if ok else " — high, recheck a landmark/coord")
            + (f"; flip '{cal.flip_axis}'" if cal.flip_axis else ""))
        self._lbl_fit_accuracy.setStyleSheet(
            "color: #0a8a0a;" if ok else "color: #b00; font-weight: bold;")
        try:
            _pc = "   ".join(f"{lms[gi]['label']}: {res[k]:.2f} µm"
                             for k, gi in enumerate(comp_idx) if k < len(res))
            self._lbl_fit_accuracy.setToolTip(
                f"Per-landmark residual —\n{_pc}\nscale: {umpp:.4f} µm/px")
        except Exception:
            _logger.debug("fit-accuracy per-landmark tooltip update skipped", exc_info=True)
        self._update_err_circle()
        try:                                  # laser spot shares the µm/px
            self._refresh_laser_label(); self._update_laser_circle()
        except Exception:
            _logger.debug("laser spot label and circle refresh skipped", exc_info=True)


    def _update_corner_ui(self):
        import landmarks as _lmk
        if self._state.get("bf_img") is None:
            self._lbl_next_corner.setText("Next: (load BF first)")
            self._lbl_next_corner.setStyleSheet("font-weight: bold;")
        else:
            nxt = self._next_landmark_to_place()
            if nxt is not None:
                self._lbl_next_corner.setText(
                    f"Next: click image to place "
                    f"'{self._state['landmarks'][nxt]['label']}'")
                self._lbl_next_corner.setStyleSheet(
                    "font-weight: bold; color: #aa4400;")
            else:
                nc = _lmk.n_complete(self._state["landmarks"])
                self._lbl_next_corner.setText(
                    f"✓ pixels placed — {nc} complete landmark(s)")
                self._lbl_next_corner.setStyleSheet(
                    "font-weight: bold; color: green;")
        ac = self._state.get("active_landmark")
        for _i2, rw in enumerate(self._lm_row_widgets):
            rw["place"].setStyleSheet(
                "border: 1px solid #aa4400;" if _i2 == ac else "")
        self._refresh_fit_accuracy()


    def _arm_landmark(self, i):
        self._state["active_landmark"] = i
        self._update_corner_ui()
        lm = self._state["landmarks"][i] if 0 <= i < len(self._state["landmarks"]) else {}
        self._log(f"Click the image to "
             f"{'re-place' if lm.get('pixel') else 'place'} "
             f"'{lm.get('label', '')}'.", color="#aa4400")


    def _delete_landmark(self, i):
        if 0 <= i < len(self._state["landmarks"]):
            del self._state["landmarks"][i]
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()


    def _rebuild_landmark_table(self):
        """Rebuild the section-2 rows from _state['landmarks']. Called on
        add / delete / place / restore — NOT on stage edits (those update the
        model in place so the field keeps focus)."""
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget
        from qtpy.QtGui import QDoubleValidator as _QDV_lm
        while self._lm_table_l.count():
            _w = self._lm_table_l.takeAt(0).widget()
            if _w is not None:
                _w.setParent(None)
        self._lm_row_widgets.clear()
        for i, lm in enumerate(self._state["landmarks"]):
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
            self._lm_table_l.addWidget(row)
            self._lm_row_widgets.append({"place": place_w, "x": x_w, "y": y_w,
                                    "z": z_w, "res": res_w})

            def _mk_name_upd(ii, w):
                def _u():
                    if 0 <= ii < len(self._state["landmarks"]):
                        self._state["landmarks"][ii]["label"] = (
                            w.text().strip() or f"P{ii + 1}")
                return _u

            def _mk_stage_upd(ii, xw, yw):
                def _u():
                    if 0 <= ii < len(self._state["landmarks"]):
                        _stg = self._lm_stage_from_fields(xw, yw)
                        self._state["landmarks"][ii]["stage"] = _stg
                        if _stg is not None:      # tidy messy pasted text
                            for _w2, _v2 in ((xw, _stg[0]), (yw, _stg[1])):
                                _n2 = f"{_v2:g}"
                                if _w2.text() != _n2:
                                    _w2.blockSignals(True)
                                    _w2.setText(_n2)
                                    _w2.blockSignals(False)
                    self._refresh_fit_accuracy()
                return _u

            def _mk_z_upd(ii, zw):
                """Persist the per-landmark focus Z (µm), tolerant of a messy
                paste (via _lm_num) and normalizing the field. Blank/no-number
                clears it. Feeds the Z-banding height map."""
                def _u():
                    if not (0 <= ii < len(self._state["landmarks"])):
                        return
                    _val = _lm_num(zw.text())
                    self._state["landmarks"][ii]["z"] = _val
                    if _val is not None:
                        _norm = f"{_val:g}"
                        if zw.text() != _norm:        # tidy the displayed text
                            zw.blockSignals(True)
                            zw.setText(_norm)
                            zw.blockSignals(False)
                return _u
            name_w.editingFinished.connect(_mk_name_upd(i, name_w))
            place_w.clicked.connect((lambda ii: (lambda: self._arm_landmark(ii)))(i))
            x_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
            y_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
            z_w.editingFinished.connect(_mk_z_upd(i, z_w))
            del_w.clicked.connect(
                (lambda ii: (lambda: self._delete_landmark(ii)))(i))


    def _load_band_results(self, paths):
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
                _laser = float((self._cfg.get("maps") or [{}])[0].get(
                    "laser_nm", 532))
            except Exception:
                _logger.debug("laser wavelength parse from config failed, using 532", exc_info=True)
            res = _plr.merge_band_results(list(paths), laser_nm=_laser)
        except Exception as exc:
            return f"ERROR: merge failed — {exc}"
        import os as _osld
        self._set_band_results(res)
        try:
            _outdir = _osld.path.dirname(list(paths)[0]) or "."
            _npz_path = _osld.path.join(_outdir, "merged_per_cell_spectra.npz")
            _plr.write_merged_npz(res, _npz_path)   # per-cell + per-point + groups
            self._state["band_results_npz"] = _npz_path  # session re-hydrates from this
        except Exception as _e:
            return (f"Loaded {res.spectra.shape[0]} cells but npz save "
                    f"failed: {_e}")
        return (f"Merged {len(paths)} band file(s) → {res.spectra.shape[0]} "
                f"cells × {res.spectra.shape[1]} wn"
                + (f"; {res.n_duplicates} dup pts" if res.n_duplicates else "")
                + (f"; {res.n_blanks} blanks" if res.n_blanks else "")
                + " → merged_per_cell_spectra.npz")


    def _bc_target(self):
        return self._bc_target_combo.currentData() or "bf"


    def _levels_for(self, which):
        base = self._state.get("bf_base_levels" if which == "bf"
                          else "fl_base_levels")
        if not base:
            return None
        lo0, hi0 = base
        mid = 0.5 * (lo0 + hi0); width = max(1e-6, hi0 - lo0)
        b = self._bc_vals[which][0] / 100.0
        c = self._bc_vals[which][1] / 100.0
        w = width * (1.0 - 0.85 * c) if c >= 0 else width * (1.0 - 2.0 * c)
        m = mid - b * 0.5 * width          # +brightness lifts the window
        lo = m - 0.5 * w; hi = m + 0.5 * w
        if hi <= lo:
            hi = lo + 1.0
        return (lo, hi)


    def _apply_levels(self, which):
        lv = self._levels_for(which)
        if lv is None:
            return
        try:
            if which == "bf":
                self._bf_item.setLevels(lv)
                if getattr(self._bf_detail, "image", None) is not None:
                    self._bf_detail.setLevels(lv)
            elif getattr(self._fl_item, "image", None) is not None:
                self._fl_item.setLevels(lv)
        except Exception:
            _logger.debug("brightness/contrast display level update skipped", exc_info=True)


    def _apply_bc(self):
        """Re-apply both images' stored B/C (after a load / session restore)."""
        self._apply_levels("bf"); self._apply_levels("fl")


    def _on_bc_target_changed(self, _=None):
        which = self._bc_target()
        for _s, _v in ((self._sld_bright, self._bc_vals[which][0]),
                       (self._sld_contrast, self._bc_vals[which][1])):
            _s.blockSignals(True); _s.setValue(int(_v)); _s.blockSignals(False)


    def _on_toggle_layers(self, _=None):
        self._bf_item.setVisible(self._tgl_bf.isChecked())
        self._bf_detail.setVisible(self._tgl_bf.isChecked())
        self._fl_item.setVisible(self._tgl_fl.isChecked()
                            and getattr(self._fl_item, "image", None) is not None)


    def _apply_view_flip(self):
        try:
            vb = self._plot.getViewBox()
            vb.invertX(bool(self._state.get("view_flip_h")))
            vb.invertY(not bool(self._state.get("view_flip_v")))
        except Exception:
            _logger.debug("applying view flip to viewbox failed", exc_info=True)

    def _apply_view_rot(self):
        try:
            self._plot.resetTransform()
            _r = int(self._state.get("view_rot", 0)) % 360
            if _r:
                self._plot.rotate(_r)
        except Exception:
            _logger.debug("applying view rotation failed", exc_info=True)


    def _restore_display_settings(self, disp):
        """Re-apply a session's saved display settings — and, first and separately, the one saved value
        in that block which is not a display setting at all.

        `subtract_background` decides whether the mean blank spectrum is subtracted from EVERY cell's
        Raman spectrum. `explore_window` folds it into the analysis build signature, and the Explore
        autobuild runs shortly after this method returns. It used to be assigned in the middle of the
        `try` below, beneath roughly thirty-five widget calls that can raise — a bad combo index, an
        out-of-range slider value, a toggle on a not-yet-enabled layer. Any one of them threw, the
        handler logged "display restore skipped", and the session then rebuilt its analysis with the
        WRONG preprocessing. A cosmetic failure silently changed a scientific result.

        So the flag is restored before the `try` is entered, and nothing that can fail runs above it.
        The GUI golden could never have caught this: it pins `subtract_background: false`, which is
        also the default, so a skipped restore looks identical to a successful one.

        If the saved display block is corrupt enough that it cannot even be parsed, the flag is left
        exactly as it was and the failure is logged loudly, rather than being quietly defaulted.
        """
        import app_state as _app_state
        _disp_state = None
        try:
            _disp_state = _app_state.DisplayState.from_dict(disp)
        except Exception as _dse:
            _logger.warning(
                f"[session] display block unparseable; subtract_background NOT restored and the "
                f"analysis may use the wrong background-subtraction state: {_dse}")
        if _disp_state is not None:
            self._state["subtract_background"] = _disp_state.subtract_background

        try:
            _bcv = disp.get("bc") or {}
            self._bc_vals["bf"] = list(_bcv.get("bf", [0, 0]))
            self._bc_vals["fl"] = list(_bcv.get("fl", [0, 0]))
            _cix = self._fl_color_combo.findText(disp.get("fl_color", "blue"))
            if _cix >= 0:
                self._fl_color_combo.setCurrentIndex(_cix)
            self._sld_fl_opacity.setValue(int(disp.get("fl_opacity", 70)))
            self._tgl_bf.setChecked(bool(disp.get("bf_visible", True)))
            if self._tgl_fl.isEnabled():
                self._tgl_fl.setChecked(bool(disp.get("fl_visible", True)))
            # Flat-field setting — block signals so restoring it doesn't
            # kick off a recompute (the readouts already came back from
            # mosaic_cells.csv).
            _ffi = self._ff_method_combo.findData(
                disp.get("flatfield_method", "local"))
            self._ff_method_combo.blockSignals(True)
            if _ffi >= 0:
                self._ff_method_combo.setCurrentIndex(_ffi)
            self._ff_method_combo.blockSignals(False)
            self._chk_flatfield.blockSignals(True)
            self._chk_flatfield.setChecked(bool(disp.get("flatfield", False)))
            self._chk_flatfield.blockSignals(False)
            # View mirroring — genuinely display-only: both end at `vb.invertX` / a canvas rotation.
            _fh = _disp_state.view_flip_h
            _fv = _disp_state.view_flip_v
            self._state["view_flip_h"] = _fh
            self._state["view_flip_v"] = _fv
            for _b, _v in ((self._btn_flip_h, _fh), (self._btn_flip_v, _fv)):
                _b.blockSignals(True); _b.setChecked(_v)
                _b.blockSignals(False)
            self._apply_view_flip()
            self._state["view_rot"] = _disp_state.view_rot
            self._apply_view_rot()
            self._on_bc_target_changed()
            self._apply_bc()
            self._on_toggle_layers()
        except Exception as _de:
            _logger.warning(f"[session] display restore skipped: {_de}")

    def _restore_display(self, bundle, manifest, names, path):
        import numpy as _np
        import os as _os
        # 15. Display settings
        _disp = manifest.get("display") or {}
        # Rehydrate the banded analysis source from its merged npz (if it still
        # exists on disk), so reopening a session restores the Raman analysis
        # instead of silently falling back to the empty cell/FL dot plot. The
        # actual art build happens on Explore entry (labels are restored by then).
        _gsr = _disp.get("group_stats_result")
        if _gsr:                              # restore the saved statistical result
            self._state["group_stats_result"] = _gsr
        _ar = _disp.get("ask_results")
        if _ar:                               # restore saved Ask-tab Compare records
            self._state["ask_results"] = list(_ar)
        # Absence of band results must read as absence: clear any carryover from
        # a previously-open session BEFORE rehydrating this one, so opening a
        # session without Raman never leaves a prior session's spectra in _state.
        self._state["band_results"] = None
        self._state["band_results_npz"] = None
        self._state["band_results_token"] = None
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
                _logger.warning(f"[session] bundled band-results rehydrate skipped: "
                      f"{_bre}")
        if _res_r is None:
            _brn = _disp.get("band_results_npz")
            if _brn and _os.path.exists(_brn):
                try:
                    import pointlist_results as _plr_r
                    _res_r = _plr_r.read_merged_npz(_brn)
                    self._state["band_results_npz"] = _brn
                    try:
                        _mt = _os.path.getmtime(_brn)
                    except Exception:
                        _mt = 0
                    _br_tok = (f"bandresults:external:{_brn}:{_mt:.0f}:"
                               f"{_res_r.spectra.shape[0]}")
                except Exception as _bre:
                    _logger.warning(f"[session] external band-results rehydrate skipped: "
                          f"{_bre}")
        if _res_r is not None:
            self._state["band_results"] = _res_r
            self._state["band_results_token"] = _br_tok
            self._state["acquired_points_disp"] = None   # restored points → recompute
            try:
                self._refresh_nucleus_points()
            except Exception:
                _logger.debug("refreshing nucleus point overlay after band-results restore failed", exc_info=True)
        # Sample-point preview cache: repopulate ONLY if the persisted geometry
        # still matches the loaded segmentation (deserialize guards by signature
        # and returns {} on absence / mismatch / malformed data → lazy recompute,
        # never wrong points). mosaic_cells was set + the cache cleared in step 10.
        try:
            import sample_pts_cache as _spc_r
            self._state["sample_pts_cache"] = _spc_r.deserialize(
                _disp.get("sample_pts_cache"), self._state.get("mosaic_cells"))
        except Exception as _spce:
            _logger.debug(f"[session] sample-pts cache restore skipped: {_spce}")
        if _disp:
            self._restore_display_settings(_disp)

        # Focal Z-banding: bring the bands + overlay back automatically (no
        # manual "Compute bands"). The plan holds a fitted surface that can't be
        # serialised, but it is deterministic from the restored landmark Z +
        # cells + tolerance, so we recompute it (fast) and restore the toggle.
        try:
            _tol = _disp.get("focal_band_tolerance_um")
            if _tol is not None:
                self._band_tol_spin.blockSignals(True)
                self._band_tol_spin.setValue(float(_tol))
                self._band_tol_spin.blockSignals(False)
            # lifecycle + acquisition timeline. Set before the recompute below;
            # that recompute's layout-change clear is disabled (sig=None) so it
            # preserves exactly this restored state.
            self._state["bands_exported"] = set(
                int(i) for i in _disp.get("bands_exported", []))
            self._state["bands_collected"] = set(
                int(i) for i in _disp.get("bands_collected", []))
            self._state["band_npts"] = {
                int(k): int(v) for k, v in
                (_disp.get("band_npts") or {}).items()}
            self._state["band_timestamps"] = {
                int(k): v for k, v in
                (_disp.get("band_timestamps") or {}).items()}
            # Audit trail of prior band-tracking resets (see save side).
            self._state["band_audit"] = list(_disp.get("band_audit") or [])
            _mids = set(int(i) for i in _disp.get("measured_ids", []))
            if _mids:
                self._state["measured_ids"] = (
                    set(self._state.get("measured_ids") or set()) | _mids)
            if _disp.get("focal_bands_computed"):
                # None → the layout-change clear inside _compute_band_plan is
                # skipped, so it can't wipe the lifecycle state restored above.
                self._state["_band_plan_sig"] = None
                _ok_b, _note_b = self._compute_band_plan()
                self._lbl_fb_status.setText(_note_b if _ok_b else ("⚠ " + _note_b))
            self._chk_show_bands.blockSignals(True)
            self._chk_show_bands.setChecked(bool(_disp.get("show_bands")))
            self._chk_show_bands.blockSignals(False)
            self._refresh_band_list()
            self._refresh_band_overlay()
        except Exception as _fbe:
            _logger.warning(f"[session] focal-band restore skipped: {_fbe}")

        # Re-render the GREEN coverage fill for measured cells. measured_ids is
        # restored above, but the coverage overlay is only drawn live by
        # _load_band_result / _apply_scan_from_path — neither runs on reopen — so
        # without this the acquired (measured) cells come back NON-green even
        # though the data (measured_ids + the bundled band_results) is fully
        # intact. Mirrors the live coverage draw in _load_band_result.
        try:
            _labels_cov = self._state.get("labels")
            _meas_cov = self._state.get("measured_ids") or set()
            if _labels_cov is not None and _meas_cov:
                _bp_cov = self._state.get("band_plan")
                _present_cov = {int(v) for v in _np.unique(_labels_cov)
                                if v != 0}
                _target_cov = (set(int(k) for k in _bp_cov["cell_band"].keys())
                               if _bp_cov else set())
                self._show_coverage_image(_labels_cov, _meas_cov, _target_cov,
                                     _present_cov)
                self._apply_layer_display()   # show the vector fills per the toggle
        except Exception as _cove:
            _logger.debug(f"[session] coverage redraw skipped: {_cove}")

        self._refresh_readouts_indicator()
        try:
            self._refresh_fit_accuracy()   # coords set via setText (no signal)
        except Exception:
            _logger.debug("refreshing registration fit-accuracy readout failed", exc_info=True)
        # Refresh the Explore panel to the just-loaded session NOW (if it was
        # already built — e.g. it's the active view, or was opened earlier this
        # run). Otherwise a session loaded while sitting in Explore would show
        # stale data until you left and came back, and the spectral viewer would
        # not auto-open. autobuild only rebuilds when the token changed (cheap
        # no-op otherwise); it's absent until Explore is first built, in which
        # case entering Explore builds it fresh anyway.
        try:
            self._explore_source.autobuild()
        except Exception as _abre:
            _logger.warning(f"[session] Explore refresh after load skipped: {_abre}")
        _res_note = " (incl. Results)" if "results.npz" in names else ""
        self._log(f"✓ Loaded session{_res_note} ← {_os.path.basename(path)}")


    def _restore_cells(self, bundle, manifest, names, path):
        # 10. Segmentation cells
        if bundle.get("cells") is not None:
            self._state["mosaic_cells"] = bundle["cells"]
            # Migrate name-keyed per-cell FL readouts from a pre-Phase-2 session to the stable
            # channel id (cid). New sessions are already cid-keyed -> a no-op (migrate is
            # idempotent). This keeps c["fl"] keys consistent with the id-keyed gates so a
            # later recompute can't leave a stale name-keyed value that resolve_gates reads.
            import fl_channels as _flc_mig
            _fl_names_mig = bundle.get("fl_channel_names") or []
            _all_fl_keys = set()
            for _c in self._state["mosaic_cells"]:
                if _c.get("fl"):
                    _all_fl_keys |= set(_c["fl"].keys())
            if _all_fl_keys:
                _, _unmapped = _flc_mig.migrate_fl_identity(
                    {k: None for k in _all_fl_keys}, _fl_names_mig, report=True)
                if _unmapped:
                    self._log(f"⚠ {len(_unmapped)} FL readout channel(s) could not be mapped to "
                         f"a channel id and were dropped: {_unmapped}", color="orange")
                for _c in self._state["mosaic_cells"]:
                    if _c.get("fl"):
                        _c["fl"] = _flc_mig.migrate_fl_identity(_c["fl"], _fl_names_mig)
            # UNCONDITIONAL: clear the in-memory preview cache the instant the
            # cell list is replaced, independent of whether a display manifest
            # exists — otherwise a session with no "display" block would reuse
            # the previous session's points against these (id-reused) cells.
            self._invalidate_sample_pts_cache()
            try:
                self._show_mosaic_cells()
            except Exception:
                _logger.warning("drawing restored segmented cells during session load failed", exc_info=True)
            self._log(f"  restored {len(bundle['cells'])} segmented cells")


    def _resync_layer_panel(self):
        """Set every panel control from _state['layer_display'] (after a restore)."""
        for _f in self._ld_resyncers:
            try:
                _f()
            except Exception:
                _logger.debug("layer panel control resync failed", exc_info=True)


    def _refresh_blank_overlay(self):
        """Draw the stored blank pixel positions on the Targeting Setup BF as
        orange squares (_ts_blanks; pxMode so they're always visible)."""
        bpx = self._state.get("blank_px") or []
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        self._ts_blanks.setData([x / fac for x, y in bpx],
                           [y / fac for x, y in bpx])


    def _redraw_include_polys(self):
        import numpy as _np
        st = self._state.get("stitch") or {}
        fac = st.get("overview_factor", 1) or 1
        ox, oy = [], []
        for poly in (self._state.get("include_polys") or []):
            if len(poly) < 3:
                continue
            for px, py in poly:
                ox.append(px / fac); oy.append(py / fac)
            ox.append(poly[0][0] / fac); oy.append(poly[0][1] / fac)   # close
            ox.append(float("nan")); oy.append(float("nan"))           # break
        self._include_polys_item.setData(_np.array(ox, dtype=float),
                                    _np.array(oy, dtype=float))


    def _redraw_region_polys(self):
        import numpy as _np
        st = self._state.get("stitch") or {}
        fac = st.get("overview_factor", 1) or 1
        ox, oy = [], []
        for poly in (self._state.get("region_polys") or []):
            if len(poly) < 3:
                continue
            for px, py in poly:
                ox.append(px / fac); oy.append(py / fac)
            ox.append(poly[0][0] / fac); oy.append(poly[0][1] / fac)  # close
            ox.append(float("nan")); oy.append(float("nan"))          # break
        self._region_polys_item.setData(_np.array(ox, dtype=float),
                                   _np.array(oy, dtype=float))


    def _place_scalebar_text(self, _Ldisp):
        """Put the label at the bar's (rotated) midpoint and align its orientation to
        the bar. Uses TextItem.rotateAxis (aligns to the bar's data-space direction
        vector) rather than setAngle, so the label tracks the bar's ON-SCREEN
        direction exactly — robust to the view's Y/X inversion and non-square aspect,
        where a bare setAngle(angle) would counter-rotate or skew."""
        import pyqtgraph as _pg_setup
        from qtpy.QtCore import QPointF as _QPt_txt
        try:
            _L = float(_Ldisp)
            _p0 = self._scalebar_roi.mapToParent(_QPt_txt(0.0, 0.0))
            _p1 = self._scalebar_roi.mapToParent(_QPt_txt(_L, 0.0))
            _mid = self._scalebar_roi.mapToParent(_QPt_txt(_L / 2.0, 0.0))
            self._scalebar_text.setPos(float(_mid.x()), float(_mid.y()))
            self._scalebar_text.rotateAxis = _pg_setup.Point(
                float(_p1.x() - _p0.x()), float(_p1.y() - _p0.y()))
            self._scalebar_text.setAngle(0.0)   # forces updateTransform -> align to axis
        except Exception:
            _logger.debug("scale bar label placement failed", exc_info=True)


    def _refresh_scale_bar(self):
        import pyqtgraph as _pg_setup
        import scale_bar as _sb
        sb = self._state.get("scale_bar") or _sb.default_settings()
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        _px = self._pxsz_spin.value() if self._pxsz_spin.value() > 0 else 0.0
        _Lfull = _sb.bar_length_px(sb.get("length_um", 50.0), _px)
        if not (bool(sb.get("visible")) and _Lfull > 0):
            self._scalebar_roi.setVisible(False)
            self._scalebar_text.setVisible(False)
            return
        _pos = sb.get("pos")
        if _pos is None and self._state.get("bf_img") is not None:
            _h, _w = self._state["bf_img"].shape[:2]
            _pos = [float(_w) * 0.5, float(_h) * 0.5]   # image centre
            self._state["scale_bar"]["pos"] = _pos
        if _pos is None:
            _pos = [0.0, 0.0]
        _dx, _dy = _pos[0] / fac, _pos[1] / fac
        _Ldisp = _Lfull / fac
        self._scalebar_roi.blockSignals(True)
        self._scalebar_roi.setSize([_Ldisp, 0.0])
        self._scalebar_roi.setPos([_dx, _dy])
        self._scalebar_roi.setAngle(float(sb.get("angle", 0.0)))
        self._scalebar_roi.blockSignals(False)
        _sbpen = _pg_setup.mkPen((255, 255, 255),
                                 width=int(sb.get("thickness", 6)))
        try:
            _sbpen.setCosmetic(True)   # constant on-screen thickness at any zoom
        except Exception:
            _logger.debug("cosmetic pen flag on scale bar pen failed", exc_info=True)
        self._scalebar_roi.setPen(_sbpen)
        self._scalebar_roi.setVisible(True)
        from qtpy.QtGui import QFont as _QFont_sb
        _fnt = _QFont_sb(); _fnt.setPointSize(int(sb.get("font_size", 12)))
        self._scalebar_text.setFont(_fnt)
        self._scalebar_text.setText(f"{sb.get('length_um', 50.0):g} µm")
        self._scalebar_text.setVisible(True)   # visible BEFORE placing: TextItem's
        self._place_scalebar_text(_Ldisp)      # updateTransform no-ops while hidden


    def _load_band_result(self, path):
        """Load a band's WITec result file: accumulate coverage (its cells ->
        measured), identify + mark the matching band COMPLETE, and refresh the
        band list, overlay, and section-5 coverage. Bands load in any order."""
        import numpy as _np_lb
        import pointlist_results as _plr
        import focal_bands as _fbx
        try:
            _laser = float((self._cfg.get("maps") or [{}])[0].get("laser_nm", 532))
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
                _logger.debug("unparseable point name skipped while collecting cell ids", exc_info=True)
        self._state["measured_ids"] = (set(self._state.get("measured_ids") or set())
                                  | set(ids))
        bp = self._state.get("band_plan")
        _note = ""
        if bp is not None:
            _bi, _nm_, _nu_ = _fbx.identify_collected_band(ids, bp["cell_band"])
            if _bi is None:
                _note = " (no band matched — stale plan?)"
            else:
                self._state.setdefault("bands_collected", set()).add(int(_bi))
                from datetime import datetime as _dt_lb
                _now = _dt_lb.now().isoformat(timespec="seconds")
                self._state.setdefault("band_timestamps", {})[int(_bi)] = _now
                _note = f" → band {_bi} COMPLETE ({_nm_} cells) @ {_now}"
        self._state.analysis.invalidate(fill_only=True)   # collected-status changed → re-tint fill only
        try:                                   # refresh section-5 coverage green
            _labels = self._state.get("labels")
            if _labels is not None and bp is not None:
                _present = {int(v) for v in _np_lb.unique(_labels) if v != 0}
                _target = set(int(k) for k in bp["cell_band"].keys())
                _measured = self._state.get("measured_ids") or set()
                self._show_coverage_image(_labels, _measured, _target, _present)
                self._apply_layer_display()   # show the vector fills per the toggle
        except Exception:
            _logger.debug("section-5 coverage image refresh after band load skipped", exc_info=True)
        # Auto-feed the Explore Raman analysis: merge this band's spectra into the
        # running band_results (seed=existing) so the spectral viewer lights up as
        # bands are collected — no separate "Load band results…" step needed. Reuse
        # the names_spec/_wn already read above (no second file read). A merge
        # failure (e.g. a wavenumber-axis mismatch vs. earlier bands) must NOT break
        # the coverage / completion tracking, so it is guarded and only logged.
        try:
            _resm = _plr.merge_band_results(
                [path], reader=lambda _p: (names_spec, _wn), laser_nm=_laser,
                seed=self._state.get("band_results"))
            self._set_band_results(_resm)
        except Exception as _mbe:
            self._log(f"[bands] band loaded, but adding it to the Raman analysis "
                 f"failed ({_mbe}); the spectral viewer is unchanged.",
                 color="orange")
        self._refresh_band_list()
        self._refresh_band_overlay()
        _ts = self._state.get("band_timestamps") or {}
        if len(_ts) >= 2:                     # composite-assembly time span
            _vals = sorted(_ts.values())
            try:
                from datetime import datetime as _dt2
                _span = (_dt2.fromisoformat(_vals[-1])
                         - _dt2.fromisoformat(_vals[0]))
                self._log(f"[bands] composite assembly: {len(_ts)} bands over "
                     f"{_span} ({_vals[0]} → {_vals[-1]})")
            except Exception:
                _logger.debug("composite assembly time-span logging skipped", exc_info=True)
        return f"loaded {len(ids)} cells{_note}"


    def _mk_row(self, parent_layout, layer, label, chk, controls):
        from qtpy.QtWidgets import (QWidget as _QW, QHBoxLayout as _QHB,
                                    QLabel as _QL, QCheckBox as _QChk)
        # Line 1: checkbox + layer name.
        top = _QW(); th = _QHB(top)
        th.setContentsMargins(0, 0, 0, 0); th.setSpacing(4)
        if chk is None:
            chk = _QChk()
            chk.setChecked(bool(self._state["layer_display"][layer]["visible"]))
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
            self._state["layer_display"][layer]["visible"] = bool(on)
            self._apply_layer_display()
        chk.toggled.connect(_on_vis)

        def _resync_chk(_c=chk, _lyr=layer):
            _c.blockSignals(True)
            _c.setChecked(bool(self._state["layer_display"][_lyr]["visible"]))
            _c.blockSignals(False)
        self._ld_resyncers.append(_resync_chk)
        return chk


    def _restore_gates_and_overlays(self, bundle, manifest, names, path):
        # 11/12/13. Gates / region polys / blanks
        if bundle.get("gates") is not None:
            import app_state as _app_state
            import fl_channels as _flc_mig2
            self._state.setdefault("fl", _app_state.FLState.new_state_dict())
            # Normalize shape, then migrate name-keys -> cid (name-keyed pre-Phase-2 sessions;
            # a no-op for already-cid-keyed new sessions) so gates match the id-keyed readouts.
            _gm = _app_state.sanitize_gates(bundle["gates"])
            self._state["fl"]["gates"] = _flc_mig2.migrate_fl_identity(
                _gm, bundle.get("fl_channel_names") or [])
            self._log(f"  restored {len(bundle['gates'])} FL gate(s)")
        if bundle.get("region_polys") is not None:
            self._state["region_polys"] = bundle["region_polys"]
            self._redraw_region_polys()
            self._log(f"  restored {len(bundle['region_polys'])} "
                 f"exclude polygon(s)")
        if bundle.get("include_polys") is not None:
            self._state["include_polys"] = bundle["include_polys"]
            self._redraw_include_polys()
            self._log(f"  restored {len(bundle['include_polys'])} "
                 f"include polygon(s)")
        # Re-derive exclusions from the restored polygons (manual excludes come
        # back via the per-cell excl_reason in mosaic_cells.csv and are kept).
        try:
            self._recompute_spatial_gates()
            self._show_mosaic_cells()
        except Exception as _rge:
            _logger.warning(f"[session] gate recompute skipped: {_rge}")
        # Restore the monotonic blank-id counter INDEPENDENTLY of blank_px (kept
        # monotonic via max), so a session saved with the blanks CLEARED — which
        # persists blank_seq but no blank_px — still advances it. Otherwise a blank
        # placed after such a restore restarts at id 1 and could, across a
        # clear→save→restart→re-export boundary, collide with an already-exported id.
        if bundle.get("blank_seq") is not None:
            self._state["blank_seq"] = max(int(self._state.get("blank_seq", 0)),
                                      int(bundle["blank_seq"]))
        if bundle.get("blank_px") is not None:
            self._state["blank_px"] = bundle["blank_px"]
            # Restore the stable blank ids (+ monotonic counter) so blank_NNN names
            # stay fixed across the save/restore. Old sessions without them synth ids
            # 1..N in the restored order (backward compatible).
            import blank_ids as _bid_r
            _rids = bundle.get("blank_ids"); _rseq = bundle.get("blank_seq")
            if _rids and len(_rids) == len(bundle["blank_px"]):
                self._state["blank_ids"] = [int(v) for v in _rids]
                self._state["blank_seq"] = int(_rseq) if _rseq else max(_rids)
            else:
                _ids0, _seq0 = _bid_r.synced([], len(bundle["blank_px"]), 0)
                self._state["blank_ids"] = _ids0; self._state["blank_seq"] = _seq0
            self._refresh_blank_overlay()
            self._log(f"  restored {len(bundle['blank_px'])} blank spot(s)")

        if bundle.get("layer_display") is not None:
            import layer_display as _lds_a
            self._state["layer_display"] = _lds_a.sanitize(bundle["layer_display"])
            try:
                self._resync_layer_panel()
                self._apply_layer_display()
            except Exception as _lae:
                _logger.debug(f"[session] layer_display apply skipped: {_lae}")
        if bundle.get("nucleus_cell_status") is not None:
            self._state["nucleus_cell_status"] = dict(bundle["nucleus_cell_status"])
            try:
                self._btn_excl_nonuc.setEnabled(
                    any(v == "none"
                        for v in self._state["nucleus_cell_status"].values()))
            except Exception:
                _logger.debug("toggling the exclude-cells-without-nucleus button failed", exc_info=True)
        if bundle.get("scale_bar") is not None:
            import scale_bar as _sb_a
            self._state["scale_bar"] = _sb_a.sanitize(bundle["scale_bar"])
            try:
                self._chk_scalebar.blockSignals(True)
                self._chk_scalebar.setChecked(bool(self._state["scale_bar"]["visible"]))
                self._chk_scalebar.blockSignals(False)
                self._sb_um.blockSignals(True)
                self._sb_um.setValue(float(self._state["scale_bar"]["length_um"]))
                self._sb_um.blockSignals(False)
                self._sb_font.blockSignals(True)
                self._sb_font.setValue(int(self._state["scale_bar"].get("font_size", 12)))
                self._sb_font.blockSignals(False)
                self._sb_thick.blockSignals(True)
                self._sb_thick.setValue(int(self._state["scale_bar"].get("thickness", 6)))
                self._sb_thick.blockSignals(False)
                self._refresh_scale_bar()
            except Exception as _sbre:
                _logger.debug(f"[session] scale_bar apply skipped: {_sbre}")


    def _restore_labels(self, bundle, manifest, names, path):
        # 5. Labels
        if bundle.get("labels") is not None:
            self._state["labels"] = bundle["labels"]

        # 5b. Nucleus mask (optional) — restore + redraw overlay. Restore the
        # hand-drawn (manual) mask first so the cyan overlay rebuilds with it.
        self._state["nucleus_manual_mask"] = bundle.get("nucleus_manual_mask")
        if bundle.get("nucleus_mask") is not None:
            self._state["nucleus_mask"] = bundle["nucleus_mask"]
            try:
                self._show_nucleus_overlay(self._state["nucleus_mask"])
                self._apply_layer_display()
            except Exception as _nre:
                _logger.debug(f"[session] nucleus overlay redraw skipped: {_nre}")


    def _restore_landmarks(self, bundle, manifest, names, path):
        # 2. Landmarks (pixel↔stage). Prefer the new field; fall back to the
        #    legacy corner_pixel_pts + stage_coords_um for old sessions.
        #    Guarded: a malformed landmark record must NEVER abort the rest of
        #    the restore (cells, gates, flat-field all come later) — mirrors
        #    the try/except every other step already has.
        import landmarks as _lmk
        try:
            if manifest.get("landmarks"):
                self._state["landmarks"] = _lmk.sanitize_landmarks(
                    manifest["landmarks"])
            else:
                self._state["landmarks"] = _lmk.corners_to_landmarks(
                    manifest.get("corner_pixel_pts"),
                    manifest.get("stage_coords_um"))
            self._state["active_landmark"] = None
            self._rebuild_landmark_table()
            self._redraw_corners()
            self._update_corner_ui()
            self._refresh_fit_accuracy()
        except Exception as _lme:
            import traceback as _tb_lm
            _tb_lm.print_exc()
            _logger.warning(f"[session] landmark restore skipped: {_lme}")


    def _restore_params(self, bundle, manifest, names, path):
        # 4. Params
        if manifest.get("pixel_size_um") is not None:
            self._pxsz_spin.setValue(float(manifest["pixel_size_um"]))
        if manifest.get("blanks") is not None:
            self._blank_spin.setValue(int(manifest["blanks"]))
        if manifest.get("points_per_cell") is not None:
            self._pts_per_cell_spin.setValue(int(manifest["points_per_cell"]))
        # Acquisition provenance + time-estimate inputs (setters' valueChanged
        # refresh the estimate; the objective combo does not, so refresh once).
        if manifest.get("laser_power_mw") is not None:
            self._laser_power_spin.setValue(float(manifest["laser_power_mw"]))
        if manifest.get("acq_objective"):
            self._acq_obj_combo.setCurrentText(str(manifest["acq_objective"]))
        if manifest.get("acq_integration_s") is not None:
            self._integration_spin.setValue(float(manifest["acq_integration_s"]))
        if manifest.get("acq_accumulations") is not None:
            self._accum_spin.setValue(int(manifest["acq_accumulations"]))
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()
        if manifest.get("focal_tile_um") is not None:
            self._focal_tile_spin.setValue(int(manifest["focal_tile_um"]))
        if manifest.get("output_csv"):
            self._out_csv_edit.setText(manifest["output_csv"])
        if manifest.get("avg_cell_diam_px"):
            self._state["avg_cell_diam_px"] = float(manifest["avg_cell_diam_px"])


    def _refresh_fl_status(self):
        stack = self._state["fl"]["stack"]
        if stack is None:
            self._lbl_fl_status.setText("(no FL loaded)")
            self._lbl_fl_status.setStyleSheet("color: gray;")
            return
        n, h, w = stack.shape
        import os as _osfl
        _fl_name = (self._state["fl"].get("orig_name")
                    or _osfl.path.basename(self._state["fl"].get("path") or ""))
        _fl_pfx = f"{_fl_name} — " if _fl_name else ""
        self._lbl_fl_status.setText(f"FL loaded: {_fl_pfx}{n} channel(s), {h}×{w} "
                              f"(rot {self._state['fl']['rot'] * 90}°)")
        self._lbl_fl_status.setStyleSheet("color: black;")


    def _fl_lut(self, color_name):
        import numpy as _np
        r, g, b = _FL_COLORS.get(color_name, _FL_COLORS["blue"])
        lut = _np.zeros((256, 4), dtype=_np.ubyte)
        lut[:, 0] = r; lut[:, 1] = g; lut[:, 2] = b
        lut[:, 3] = _np.arange(256, dtype=_np.ubyte)   # alpha ∝ intensity
        return lut


    def _make_overview(self, arr, max_side=5000):
        """A strided, display-only downsample of a big mosaic so the viewer
        blits a small fixed image instead of re-downsampling hundreds of Mpx
        on every zoom/pan frame. Returns (overview, downsample_factor, H, W).
        The full-resolution array is untouched and still drives analysis."""
        import numpy as _np
        H, W = int(arr.shape[0]), int(arr.shape[1])
        ds = max(1, int(_np.ceil(max(H, W) / float(max_side))))
        ov = _np.ascontiguousarray(arr[::ds, ::ds]) if ds > 1 else arr
        return ov, ds, H, W


    def _show_fl_image(self):
        """(Re)display the current FL channel as the colorized overlay layer,
        recomputing its percentile base levels and re-applying its B/C."""
        import numpy as _np
        stack = self._state["fl"].get("stack")
        if stack is None:
            return
        img = _np.asarray(stack[0])
        from qtpy.QtCore import QRectF as _QRectF
        ov, ds, H_full, W_full = self._make_overview(img)
        lo = float(_np.percentile(ov, 2.0))
        hi = float(_np.percentile(ov, 98.0))
        if hi <= lo:
            hi = lo + 1.0
        self._state["fl_base_levels"] = (lo, hi)
        # Show the FL as a fixed overview mapped onto the full-res box (same
        # as the BF), so zoom/pan blits a small image instead of re-rendering
        # the whole mosaic each frame.
        self._fl_item.setOpts(autoDownsample=False)
        self._fl_item.setImage(ov, autoLevels=False)
        if ds > 1:
            self._fl_item.setRect(_QRectF(0.0, 0.0, float(W_full), float(H_full)))
        self._fl_item.setLookupTable(self._fl_lut(self._fl_color_combo.currentText()))
        self._fl_item.setOpacity(self._sld_fl_opacity.value() / 100.0)
        self._apply_levels("fl")


    def _rebuild_fl_rows(self):
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QComboBox, QPushButton, QLineEdit as _QLE
        while self._fl_rows_layout.count():
            _w = self._fl_rows_layout.takeAt(0).widget()
            if _w is not None:
                _w.setParent(None)
        self._state["fl"]["channels"] = []
        stack = self._state["fl"]["stack"]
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
            self._fl_rows_layout.addWidget(_row)
            _ch = {"index": _i, "name_w": _name, "mode_w": _mode}
            self._state["fl"]["channels"].append(_ch)
            _gate_btn.clicked.connect(
                (lambda ch: lambda: self._open_gate_dialog(ch["index"]))(_ch))


    def _apply_fl_loaded(self, res, announce=True, clear_readouts=True):
        """Main-thread half of an FL load: store the collapsed stack and
        refresh the overlay + dependent UI. MUST run on the GUI thread."""
        path = res["path"]; stack = res["stack"]
        n_in = res["n_in"]; plane_peaks = res["plane_peaks"]
        if clear_readouts:
            for _c in (self._state.get("mosaic_cells") or []):
                _c.pop("fl", None)        # old readouts are stale for a new FL
            # A genuinely-new FL may map plane indices to different stains, so id-keyed
            # gates from the previous FL are stale — drop them. (Session restore passes
            # clear_readouts=False and keeps its restored gates.) Guards the plane-index
            # identity against silently applying an old gate to a different stain.
            if (self._state.get("fl") or {}).get("gates"):
                self._state["fl"]["gates"] = {}
        self._state["fl"]["stack"] = stack
        self._state["fl"]["path"] = path
        self._state["fl"]["orig_name"] = None   # restore overrides with the real name
        self._bc_vals["fl"] = [0, 0]
        if self._bc_target() == "fl":
            for _s in (self._sld_bright, self._sld_contrast):
                _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        self._show_fl_image()
        self._tgl_fl.setEnabled(True)
        self._tgl_fl.blockSignals(True); self._tgl_fl.setChecked(True)
        self._tgl_fl.blockSignals(False)
        self._on_toggle_layers()
        self._btn_rotate_fl.setEnabled(True)
        self._btn_compute_readouts.setEnabled(True)
        self._rebuild_fl_rows()
        self._refresh_fl_status()
        self._refresh_readouts_indicator()
        if announce:
            if plane_peaks is not None:
                self._log(f"FL tiff had {n_in} color planes (peak per plane: "
                     f"{plane_peaks}); collapsed to 1 channel by max "
                     f"projection. If more than one peak is high this image "
                     f"may be multi-stain - tell me and I'll keep the "
                     f"channels separate.", color="gray")
            self._log(f"Loaded FL: {stack.shape[0]} channel(s) at "
                 f"{stack.shape[1]}×{stack.shape[2]}.")
        return True


    def _restore_fl(self, bundle, manifest, names, path):
        # 14. FL image (after cells so restored readouts survive).
        if bundle.get("fl") is not None:
            try:
                import app_state as _app_state
                _fl_r = _app_state.FLState.from_dict({
                    "rot": bundle.get("fl_rot", 0),
                    "channel_names": bundle.get("fl_channel_names") or [],
                    "orig_name": bundle.get("fl_orig_name"),
                })
                self._state.setdefault("fl", _app_state.FLState.new_state_dict())
                self._state["fl"]["rot"] = _fl_r.rot
                if self._apply_fl_loaded(bundle["fl"], announce=False,
                                    clear_readouts=False):
                    for _ch, _nm in zip(
                            self._state["fl"].get("channels", []),
                            _fl_r.channel_names):
                        _ch["name_w"].setText(_nm)
                    self._state["fl"]["orig_name"] = _fl_r.orig_name
                    self._refresh_fl_status()
                    self._log("  restored fluorescence image")
            except Exception as _fe:
                _logger.warning(f"[session] FL image apply skipped: {_fe}")


    def _on_rotate_fl(self):
        import fl_channels as _flc
        stack = self._state["fl"]["stack"]
        if stack is None:
            return
        if self._state.get("_fl_rotating"):
            self._log("Still rotating — please wait.", color="orange")
            return
        bf_hw = self._state["bf_img"].shape[:2]
        # rot90 on an ~800 Mpx stack is a multi-GB transpose; run it on a
        # worker thread behind the busy dialog so the window stays responsive.
        self._state["_fl_rotating"] = True
        self._show_loading("Rotating fluorescence 90° …")
        def _on_done(res):
            self._state["_fl_rotating"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"Rotate rejected: {res}", color="red")
                return
            self._state["fl"]["stack"] = res
            self._state["fl"]["rot"] = (self._state["fl"]["rot"] + 1) % 4
            self._show_fl_image()
            self._refresh_fl_status()
            self._log("Rotated FL 90°.")

        def _rotate_fl():
            rotated = _flc.rotate_stack(stack, 1)
            _flc.validate_fl_dims(rotated, bf_hw)
            return rotated

        import qt_worker as _qw
        self._state["_fl_rot_sig"] = _qw.run_in_thread(_rotate_fl, _on_done, name="fl-rotate")


    def _read_fl_arrays(self, path, bf_hw, rot):
        """Qt-free half of an FL load: read the tiff, collapse the single
        stain (per-pixel max over planes), rotate, and validate dimensions.
        Returns a dict; raises on a bad/mismatched FL. Safe on a worker
        thread (no Qt, no _state mutation)."""
        import fl_channels as _flc
        import numpy as _np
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


    def _load_fl_async(self, path):
        """Interactive FL load: read the (possibly multi-GB) tiff on a worker
        thread behind the busy dialog so the window stays responsive, then
        apply it on the main thread when ready."""
        if self._state.get("bf_img") is None:
            self._log("Load a brightfield image first.", color="red")
            return
        if self._state.get("_fl_loading"):
            self._log("Still loading the previous image — please wait.",
                 color="orange")
            return
        import os as _os, threading
        bf_hw = self._state["bf_img"].shape[:2]
        rot = self._state["fl"]["rot"]
        self._state["_fl_loading"] = True
        self._show_loading(f"Loading {_os.path.basename(str(path))} …")
        def _on_done(res):
            self._state["_fl_loading"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"FL rejected: {res}", color="red")
                return
            try:
                self._apply_fl_loaded(res)
            except Exception as exc:
                self._log(f"ERROR displaying FL: {exc}", color="red")

        import qt_worker as _qw
        self._state["_fl_load_sig"] = _qw.run_in_thread(     # off-thread decode, applied on the main thread
            lambda: self._read_fl_arrays(str(path), bf_hw, rot), _on_done, name="fl-load")


    def _apply_scan_from_path(self, path):
        """Classify + render coverage for the scan file at `path`. Shared by
        the 'Load Raman scan file' button and session-load. Returns True on
        success. The file is the full WITec spectra export (all per-cell
        Raman data); we read only its header here to learn which cells were
        measured, but the whole file is what gets saved into a session."""
        import numpy as _np
        import os as _os
        import pointlist_results as _plr

        labels = self._state.get("labels")
        plp = self._state.get("point_list_path")
        if labels is None or not plp or not _os.path.exists(plp):
            self._log("ERROR: load a session (or run the pipeline) first — the "
                 "coverage view needs the cell outlines + point list to "
                 "compare against.", color="red")
            return False

        # Measured cell IDs come from the spectra file's HEADER row only
        # (columns like 'c2671_p0--Spectrum--…'); the spectra themselves are not
        # loaded, so even a huge file is read instantly. Parse with the canonical
        # `parse_point_name` (via scan_measured_cell_ids), NOT a `cell_{id}`-only
        # regex — this app exports `c{id}_p{k}` names, so the old inline pattern
        # found zero cells on a real WITec scan and the coverage view silently failed.
        try:
            with open(path, encoding="latin-1") as f:   # match read_pointlist_result; any byte decodes
                header = f.readline()
        except Exception as exc:
            self._log(f"ERROR reading scan file: {exc}", color="red")
            return False
        measured = _plr.scan_measured_cell_ids(header)
        if not measured:
            self._log("ERROR: no cell columns found — is this a WITec "
                 "spectra export?", color="red")
            return False

        target = _plr.point_list_cell_ids(plp)

        present = {int(v) for v in _np.unique(labels) if v != 0}

        # Mismatch guard: measured IDs should mostly exist in this session.
        hit = len(measured & present)
        if hit / max(len(measured), 1) < 0.2:
            self._log(f"WARNING: only {hit}/{len(measured)} of the scan's cell "
                 "IDs match this session — wrong scan file, or a different "
                 "segmentation run? Showing what matched.", color="orange")

        self._state["measured_ids"] = measured
        self._state["scan_path"] = path

        self._show_coverage_image(labels, measured, target, present)
        self._apply_layer_display()   # show the vector status fills per the toggle
        # The colored fills replace the plain target dots while reviewing.
        self._cells_item.setVisible(False)
        self._blanks_item.setVisible(False)

        self._refresh_cov_counts()   # tally from _cov_args, minus excluded cells
        _n_target = len(target); _n_done = len(measured & target)
        _pct = (100.0 * _n_done / _n_target) if _n_target else 0.0
        self._log(f"Loaded scan: {_os.path.basename(path)} — "
             f"{_n_done}/{_n_target} targets measured ({_pct:.0f}%).")
        return True


    def _on_exclude_no_nucleus(self):
        _cstat = self._state.get("nucleus_cell_status") or {}
        _none_ids = {int(c) for c, v in _cstat.items() if v == "none"}
        if not _none_ids:
            self._nuc_status.setText("No cells to exclude — every cell has a nucleus.")
            return
        _n = 0
        for _c in (self._state.get("mosaic_cells") or []):
            if int(_c.get("id", -1)) in _none_ids and not _c.get("excluded"):
                _c["excluded"] = True
                _c["excl_reason"] = "no_nucleus"
                _n += 1
        try:
            self._invalidate_sample_pts_cache()
        except Exception:
            _logger.warning("sample points cache not invalidated after excluding no-nucleus cells", exc_info=True)
        self._show_mosaic_cells()
        self._apply_layer_display()
        try:
            self._rerender_coverage()
        except Exception:
            _logger.debug("coverage re-render after no-nucleus exclusion skipped", exc_info=True)
        self._nuc_status.setText(f"Excluded {_n} cell(s) with no nucleus.")
        self._log(f"Excluded {_n} cell(s) with no detectable nucleus "
             f"(reason=no_nucleus).")

    def _export_remaining(self):
        from qtpy.QtWidgets import QFileDialog
        import os as _os
        import pointlist_results as _plr
        measured = self._state.get("measured_ids")
        plp = self._state.get("point_list_path")
        if not measured or not plp or not _os.path.exists(plp):
            self._log("ERROR: load a scan file first.", color="red")
            return
        path, _ = QFileDialog.getSaveFileName(
            self._central, "Export remaining targets",
            _os.path.join(self._sessions_dir(), "remaining_point_list.csv"),
            "CSV files (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        # Drop the already-measured cells via the canonical point-name parser (see
        # remaining_point_list_rows): the old inline `cell_{id}` regex never matched the
        # `c{id}_p{k}` names this app exports, so it dropped nothing and re-exported measured points.
        kept = 0
        try:
            with open(path, "w", newline="") as fout:
                for row in _plr.remaining_point_list_rows(plp, measured):
                    fout.write(",".join(row) + "\n")
                    kept += 1
        except Exception as exc:
            self._log(f"ERROR exporting remaining: {exc}", color="red")
            return
        self._log(f"✓ Exported {kept} remaining points → {_os.path.basename(path)}")


    def _redraw_region_inprog(self):
        st = self._state.get("stitch") or {}
        fac = st.get("overview_factor", 1) or 1
        v = self._region_inprog["verts"]
        self._region_draw_dots.setData([p[0] / fac for p in v],
                                  [p[1] / fac for p in v])
        self._region_draw_line.setData([p[0] / fac for p in v],
                                  [p[1] / fac for p in v])


    def _append_region_log(self, action, verts):
        """Append a timestamped gate-polygon event (include/exclude region added or
        cleared) to the same append-only exclusions_log.csv audit trail, so every
        gate is scientifically trackable. Shares the exclusion log's columns."""
        import os as _osx, csv as _csvx
        try:
            path = _exclusions_log_path()
            _osx.makedirs(_osx.path.dirname(path) or ".", exist_ok=True)
            self._ensure_exclusion_log(path)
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
            self._log(f"[audit] could not write region log: {_e}", color="red")


    def _commit_region_polygon(self, dx=None, dy=None):
        verts = list(self._region_inprog["verts"])
        # pyqtgraph fires a single-click (which appended a vertex) immediately
        # before the double-click; drop that auto-added vertex at the close
        # point so a double-click only CLOSES — it doesn't place an extra point.
        if dx is not None and verts:
            _lx, _ly = verts[-1]
            if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                verts = verts[:-1]
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        if len(verts) < 3:
            self._log("Region polygon needs at least 3 points "
                 "(then double-click to close).")
            return
        self._state.setdefault("region_polys", []).append(verts)
        self._recompute_spatial_gates()
        self._redraw_region_polys()
        self._show_mosaic_cells()
        self._append_region_log("exclude_region_added", verts)
        _n = sum(1 for c in (self._state.get("mosaic_cells") or [])
                 if c.get("excluded"))
        self._log(f"Exclude region added ({len(verts)} pts). "
             f"{len(self._state['region_polys'])} exclude polygon(s); "
             f"{_n} cell(s) excluded total.")


    def _draw_cell_selection(self):
        _sel = self._state.get("cell_edit_selected")
        _tgt = next((c for c in (self._state.get("mosaic_cells") or [])
                     if int(c.get("id", -1)) == _sel), None)
        _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        if _tgt and _tgt.get("outline"):
            _p = _tgt["outline"]
            self._cell_sel_item.setData(
                [q[0] / _fac for q in _p] + [_p[0][0] / _fac],
                [q[1] / _fac for q in _p] + [_p[0][1] / _fac])
        else:
            self._cell_sel_item.setData([], [])


    def _resync_after_cell_edit(self):
        try:
            from fl_channels import outlines_to_labels as _o2l
            if self._state.get("bf_img") is not None:
                self._state["labels"] = _o2l(self._state.get("mosaic_cells") or [],
                                        self._state["bf_img"].shape[:2])
        except Exception as _re:
            _logger.warning(f"[cell-edit] labels rebuild skipped: {_re}")
        try:
            self._invalidate_sample_pts_cache()
        except Exception:
            _logger.warning("sample points cache invalidation after cell edit skipped", exc_info=True)
        self._state["acquired_points_disp"] = None
        self._recompute_spatial_gates()
        self._show_mosaic_cells()
        self._draw_cell_selection()
        self._apply_layer_display()
        try:
            self._rerender_coverage()
        except Exception:
            _logger.debug("coverage overlay rerender after cell edit skipped", exc_info=True)


    def _commit_include_polygon(self, dx=None, dy=None):
        verts = list(self._region_inprog["verts"])       # shared in-progress buffer
        if dx is not None and verts:
            _lx, _ly = verts[-1]
            if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                verts = verts[:-1]                   # drop the double-click's extra pt
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        if len(verts) < 3:
            self._log("Include polygon needs at least 3 points "
                 "(then double-click to close).")
            return
        self._state.setdefault("include_polys", []).append(verts)
        self._recompute_spatial_gates()
        self._redraw_include_polys()
        self._show_mosaic_cells()
        self._append_region_log("include_region_added", verts)
        _n_in = sum(1 for c in (self._state.get("mosaic_cells") or [])
                    if not c.get("excluded"))
        self._log(f"Include region added ({len(verts)} pts). "
             f"{len(self._state['include_polys'])} include polygon(s); "
             f"only {_n_in} in-scope cell(s) will be targeted.")


    def _commit_cell_draw(self, dx=None, dy=None):
        import cell_edit as _ce
        _verts = list(self._region_inprog["verts"])
        if dx is not None and _verts:
            _lx, _ly = _verts[-1]
            if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                _verts = _verts[:-1]      # drop the double-click's extra vertex
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._state["cell_draw_active"] = False
        if len(_verts) < 3:
            self._log("A cell outline needs at least 3 points "
                 "(double-click to close).")
            return
        _cells = self._state.setdefault("mosaic_cells", [])
        if self._state.get("cell_draw_purpose") == "redraw":
            _sel = self._state.get("cell_edit_selected")
            _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
            if _tgt is None:
                self._log("No selected cell to redraw."); return
            _tgt["outline"] = [[float(x), float(y)] for x, y in _verts]
            _tgt["x"], _tgt["y"] = _ce.polygon_centroid(_verts)
            _tgt["area_px"] = _ce.polygon_area(_verts)
            _tgt["provenance"] = "manual"
            self._log(f"Redrew cell {_sel} (now manual).")
        else:
            _nc = _ce.make_manual_cell(_verts, _ce.next_cell_id(_cells))
            _cells.append(_nc)
            self._state["cell_edit_selected"] = _nc["id"]
            self._log(f"Added manual cell {_nc['id']} "
                 f"({len(_cells)} cells total).")
        self._resync_after_cell_edit()


    def _nuc_mask_shape(self):
        """(H, W) for nucleus masks: the existing nucleus_mask, else the BF."""
        import numpy as _np
        _nm = self._state.get("nucleus_mask")
        if _nm is not None:
            return _np.asarray(_nm).shape[:2]
        _bf = self._state.get("bf_img")
        if _bf is not None:
            return _bf.shape[:2]
        return None


    def _draw_nuc_selection(self):
        """White outline of the currently selected nucleus component (or clear)."""
        import numpy as _np
        from qtpy.QtGui import QPainterPath as _QPP2
        _sel = self._state.get("nucleus_sel_mask")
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
            _logger.debug(f"[nuc-edit] selection contour skipped: {_se}")
        self._nuc_sel_item.setPath(_sp)
        self._nuc_sel_item.setVisible(bool(_has_sel))


    def _nuc_manual_store(self):
        """The (H, W) bool hand-drawn-nucleus mask, lazily created to match the
        nucleus/BF shape. None if there is no image yet."""
        import numpy as _np
        _shp = self._nuc_mask_shape()
        if _shp is None:
            return None
        _mm = self._state.get("nucleus_manual_mask")
        if _mm is None or tuple(_np.asarray(_mm).shape[:2]) != tuple(_shp):
            _mm = _np.zeros(_shp, dtype=bool)
            self._state["nucleus_manual_mask"] = _mm
        return _mm


    def _resync_after_nuc_edit(self):
        """Rebuild the nucleus overlay (auto + cyan manual), relabel the Raman
        points against the edited mask, redraw the selection, and re-derive the
        spatial gates. Re-deriving matters: a hand-drawn nucleus VOIDS a prior
        "no_nucleus" exclusion, so the annotated cell must re-enter the acquisition
        point list + all analysis (the reverse-order twin of the annotate->exclude
        fix; without it the exclude->annotate order silently dropped the cell)."""
        self._state["acquired_points_disp"] = None
        self._state["nucleus_point_disp"] = None
        _nm = self._state.get("nucleus_mask")
        if _nm is not None:
            # Keep the per-cell nucleus status in sync with the EDITED mask, from the mask
            # itself (the probability map that seeded coverage_two_pass is gone by now). Without
            # this, a cell the segmentation called "none" that the user then hand-draws a nucleus
            # into would stay "none" and still be dropped by "Exclude cells with no nucleus".
            _labels = self._ensure_blank_labels()
            _cids = [int(c["id"]) for c in (self._state.get("mosaic_cells") or [])
                     if c.get("id") is not None]
            if _labels is not None and _cids:
                import nucleus_seg as _nucseg
                self._state["nucleus_cell_status"] = _nucseg.status_from_mask(
                    _nm, _labels, _cids, self._state.get("nucleus_cell_status"))
            self._show_nucleus_overlay(_nm)
        # A nucleus edit can void a "no_nucleus" exclusion (a cell that just gained a nucleus) —
        # re-derive the gates so it re-enters acquisition + analysis (the recompute audits each freed
        # cell itself), then mirror the manual exclude-toggle propagation so the point caches /
        # mosaic overlay / coverage / counts all stay consistent with the new exclusion state.
        try:
            self._invalidate_sample_pts_cache()
        except Exception:
            _logger.warning("sample points cache not invalidated after nucleus edit", exc_info=True)
        self._recompute_spatial_gates()
        self._show_mosaic_cells()        # rebuild the mosaic overlay so a re-included cell reappears
        self._refresh_nucleus_points()
        self._rerender_coverage()
        self._refresh_cov_counts()
        self._apply_layer_display()      # also calls _refresh_nucleus_points()
        self._draw_nuc_selection()


    def _commit_nuc_draw(self, dx=None, dy=None):
        import numpy as _np
        import nucleus_edit as _nue
        _verts = list(self._region_inprog["verts"])
        if dx is not None and _verts:
            _lx, _ly = _verts[-1]
            if abs(_lx - dx) < 1e-6 and abs(_ly - dy) < 1e-6:
                _verts = _verts[:-1]      # drop the double-click's extra vertex
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._state["nuc_draw_active"] = False
        if len(_verts) < 3:
            self._log("A nucleus outline needs at least 3 points "
                 "(double-click to close).")
            return
        _shp = self._nuc_mask_shape()
        if _shp is None:
            self._log("Load a BF image first."); return
        _poly = _nue.rasterize_polygon(_verts, _shp)
        if not _poly.any():
            self._log("Drawn nucleus was empty (outside image?)."); return
        _redraw = self._state.get("nuc_draw_purpose") == "redraw"
        if _redraw:      # remove the selected component first
            _sel = self._state.get("nucleus_sel_mask")
            if _sel is not None:
                _selb = _np.asarray(_sel, dtype=bool)
                _nm0 = self._state.get("nucleus_mask")
                if _nm0 is not None:
                    _nm0 = _np.asarray(_nm0, dtype=bool).copy()
                    _nm0[_selb] = False
                    self._state["nucleus_mask"] = _nm0
                _mm0 = self._nuc_manual_store()
                if _mm0 is not None:
                    _mm0[_selb] = False
            self._state["nucleus_sel_mask"] = None
        _nm = self._state.get("nucleus_mask")
        _nm = (_np.zeros(_shp, dtype=bool) if _nm is None
               else _np.asarray(_nm, dtype=bool).copy())
        _nm[_poly] = True
        self._state["nucleus_mask"] = _nm
        _mm = self._nuc_manual_store()
        _mm[_poly] = True
        self._log("Redrew the selected nucleus (now manual)." if _redraw
             else "Added a manual nucleus.")
        self._resync_after_nuc_edit()


    def _mk_slider(self, layer, field, lo, hi, scale):
        from qtpy.QtWidgets import QSlider as _QSl
        from qtpy.QtCore import Qt as _QtS
        sld = _QSl(_QtS.Orientation.Horizontal)
        sld.setRange(lo, hi); sld.setFixedWidth(84)

        def _resync():
            cur = self._state["layer_display"][layer][field]
            sld.blockSignals(True)
            sld.setValue(int(round(cur / scale)))
            sld.blockSignals(False)
        _resync(); self._ld_resyncers.append(_resync)

        def _changed(v):
            self._state["layer_display"][layer][field] = (
                v * scale if scale != 1 else int(v))
            self._apply_layer_display()
        sld.valueChanged.connect(_changed)
        return sld


    def _update_blank_count_label(self):
        try:
            n = int(self._blank_spin.value())
        except Exception:
            n = 0
        self._lbl_blank_count.setText(
            f"blanks: {len(self._state.get('blank_px') or [])} / {n}")


    def _place_or_remove_blank(self, x, y):
        """Click an empty spot -> place a blank (rejected on a cell, capped at
        the Blanks count); click near an existing blank -> remove it."""
        bpx = self._state.setdefault("blank_px", [])
        try:
            vps = float(self._plot.plotItem.vb.viewPixelSize()[0])
        except Exception:
            vps = 1.0
        thr = max(8.0, 12.0 * vps)               # zoom-aware click tolerance
        for i, (bx, by) in enumerate(bpx):
            if (bx - x) ** 2 + (by - y) ** 2 <= thr * thr:
                bpx.pop(i)
                import blank_ids as _bid
                self._state["blank_ids"] = _bid.remove_at(
                    self._state.get("blank_ids") or [], i)   # survivors keep their id
                self._refresh_blank_overlay(); self._update_blank_count_label()
                self._log(f"Blank removed ({len(bpx)} left).")
                return
        if self._point_on_cell(x, y):
            self._log("That spot is on a cell — pick an empty background area.",
                 color="orange")
            return
        try:
            n_target = int(self._blank_spin.value())
        except Exception:
            n_target = 0
        if n_target and len(bpx) >= n_target:
            self._log(f"Already placed {n_target} blanks (the Blanks count). "
                 f"Remove one or raise Blanks to place more.", color="orange")
            return
        bpx.append((float(x), float(y)))
        import blank_ids as _bid
        _nids, _nseq = _bid.add_one(self._state.get("blank_ids") or [],
                                    int(self._state.get("blank_seq", 0)))
        self._state["blank_ids"] = _nids; self._state["blank_seq"] = _nseq
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log(f"Blank {len(bpx)}/{n_target} placed.")


    def _blank_roi(self, shape):
        """The 4-corner polygon as a bool mask (whole image if < 4 corners)."""
        import numpy as _np
        pp = self._corner_pts()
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
                _logger.warning("blank roi polygon rasterization failed, fell back to whole image", exc_info=True)
        return _np.ones(shape, dtype=bool)


    def _auto_pick_blanks(self):
        labels = self._ensure_blank_labels()
        if labels is None:
            self._log("Segment cells first, then auto-pick blanks.", color="red")
            return
        try:
            n = int(self._blank_spin.value())
        except Exception:
            n = 0
        if n <= 0:
            self._log("Set the Blanks count (> 0) first.", color="orange")
            return
        from targeting import pick_blank_pixels as _pbp
        bpx = _pbp(labels, self._blank_roi(labels.shape), n)
        self._state["blank_px"] = [(float(x), float(y)) for x, y in bpx]
        import blank_ids as _bid   # auto-pick REPLACES the set → all-new ids
        _nids, _nseq = _bid.assign_fresh(len(self._state["blank_px"]),
                                         int(self._state.get("blank_seq", 0)))
        self._state["blank_ids"] = _nids; self._state["blank_seq"] = _nseq
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log(f"Auto-picked {len(bpx)} blank spot(s).")


    def _click_landmark(self, event):
        if event.double():
            return
        slot = self._next_landmark_to_place()
        if slot is None:
            self._log("All landmark pixels placed — 'Add landmark' to add "
                 "more, or a row's pixel button to re-place one.")
            return
        view_pos = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        x_pix = float(view_pos.x())
        y_pix = float(view_pos.y())
        H, W = self._state["bf_img"].shape
        if not (0 <= x_pix < W and 0 <= y_pix < H):
            self._log("Click outside image bounds; ignored.")
            return
        self._state["landmarks"][slot]["pixel"] = [x_pix, y_pix]
        self._state["active_landmark"] = None
        if slot < len(self._lm_row_widgets):
            _pw = self._lm_row_widgets[slot]["place"]
            _pw.setText("✓")
            _pw.setToolTip(f"pixel ({x_pix:.0f}, {y_pix:.0f}) — "
                           f"click to re-place")
        self._redraw_corners()
        self._update_corner_ui()
        self._log(f"'{self._state['landmarks'][slot]['label']}': pixel "
             f"({x_pix:.1f}, {y_pix:.1f})")


    def _select_nucleus_at(self, x, y):
        import nucleus_edit as _nue
        _nm = self._state.get("nucleus_mask")
        if _nm is None:
            self._state["nucleus_sel_mask"] = None
            self._draw_nuc_selection()
            self._log("No nuclei yet — segment or Draw new first.")
            return
        _comp = _nue.component_at(_nm, x, y)
        if _comp.any():
            self._state["nucleus_sel_mask"] = _comp
            self._draw_nuc_selection()
            self._log("Selected a nucleus. Redraw or Delete it "
                 "(a single click never deletes).")
        else:
            self._state["nucleus_sel_mask"] = None
            self._draw_nuc_selection()
            self._log("No nucleus there — click on a nucleus to select it.")


    def _on_export_remaining(self):
        bp = self._state.get("band_plan")
        if bp is None:
            self._log("[bands] compute bands first.")
            return
        done = self._state.get("bands_collected") or set()
        exp = self._state.get("bands_exported") or set()
        todo = [b.index for b in bp["plan"].bands
                if b.index not in done and b.index not in exp]
        for _bi in todo:
            self._log("[bands] " + self._export_one_band(_bi))
        self._state.analysis.invalidate(fill_only=True)   # exported-status changed → re-tint fill only
        self._refresh_band_list()
        self._refresh_band_overlay()
        self._log(f"[bands] exported {len(todo)} remaining band(s).")
        _reveal_folder(self._state.get("point_list_path"))

    def _on_delete_nucleus(self):
        import numpy as _np
        _sel = self._state.get("nucleus_sel_mask")
        if _sel is None or not _np.asarray(_sel, dtype=bool).any():
            self._log("Select a nucleus first (click it in edit mode), then Delete.")
            return
        _selb = _np.asarray(_sel, dtype=bool)
        _nm = self._state.get("nucleus_mask")
        if _nm is not None:
            _nm = _np.asarray(_nm, dtype=bool).copy()
            _nm[_selb] = False
            self._state["nucleus_mask"] = _nm
        _mm = self._nuc_manual_store()
        if _mm is not None:
            _mm[_selb] = False
        self._state["nucleus_sel_mask"] = None
        self._resync_after_nuc_edit()
        self._log("Deleted the selected nucleus.")


    def _apply_band_row_highlight(self):
        """Reflect selected_band in the row backgrounds — synchronous, touching
        only the existing row widgets (no list rebuild), so the highlight is
        instant."""
        sel = self._state.get("selected_band")
        bp = self._state.get("band_plan")
        if bp is None:
            return
        _bands = bp["plan"].bands
        for _i in range(min(self._band_list.count(), len(_bands))):
            _it = self._band_list.item(_i)
            _w = self._band_list.itemWidget(_it) if _it is not None else None
            if _w is None:
                continue
            _on = (sel is not None and int(_bands[_i].index) == int(sel))
            _w.setStyleSheet("#bandrow { background: #cfe0ff; }" if _on else "")


    def _read_bf_arrays(self, path):
        """Heavy, Qt-free half of a BF load: read the file, make a float32
        grayscale, build the display overview, and compute percentile
        contrast. Returns a dict. Safe to run on a worker thread."""
        import numpy as _np
        from skimage.io import imread as _imread
        path = str(path)
        img = _imread(path)
        if img.ndim == 3:
            # Accumulate the channel mean directly in float32 (not numpy's
            # default float64) — on an ~800 Mpx RGB mosaic that halves a
            # multi-GB transient with no meaningful precision loss.
            img = img.mean(axis=-1, dtype=_np.float32)
        else:
            img = img.astype(_np.float32)
        ov, ds, H_full, W_full = self._make_overview(img)
        lo = float(_np.percentile(ov, 2.0))   # off the overview: fast + representative
        hi = float(_np.percentile(ov, 98.0))
        if hi <= lo:
            hi = lo + 1.0
        return {"path": path, "img": img, "ov": ov, "ds": ds,
                "lo": lo, "hi": hi, "H": H_full, "W": W_full}


    def _mk_color_btn(self, layer, field):
        from qtpy.QtWidgets import QPushButton as _QPB, QColorDialog as _QCD
        from qtpy.QtGui import QColor as _QColor
        btn = _QPB(); btn.setFixedWidth(28)

        def _paint():
            c = self._state["layer_display"][layer][field]
            btn.setStyleSheet(
                f"background-color: rgb({c[0]},{c[1]},{c[2]}); border:1px solid #555;")
        _paint(); self._ld_resyncers.append(_paint)

        def _pick():
            c = self._state["layer_display"][layer][field]
            col = _QCD.getColor(_QColor(c[0], c[1], c[2]), self._central, "Layer color")
            if col.isValid():
                self._state["layer_display"][layer][field] = [col.red(), col.green(),
                                                         col.blue()]
                _paint(); self._apply_layer_display()
        btn.clicked.connect(_pick)
        return btn


    def _on_compute_bands(self):
        # Synchronous busy indicator (same _show_loading/_hide_loading pattern
        # the sample-points preview uses): fitting the surface + evaluating it
        # on the overlay grid takes a beat, and the follow-up touches Qt widgets
        # (overlay setImage, band list), so we keep it on the main thread with
        # the modal dialog rather than a worker thread.
        if not self._confirm_band_recompute():
            # Cancelled → revert the tolerance spinner to the active plan's value
            # so the spinner and the (unchanged) plan stay consistent.
            _bp0 = self._state.get("band_plan")
            if _bp0 is not None:
                self._band_tol_spin.blockSignals(True)
                self._band_tol_spin.setValue(float(_bp0.get("tolerance_um",
                                                      self._band_tol_spin.value())))
                self._band_tol_spin.blockSignals(False)
            return
        self._show_loading("Computing focal bands …")
        try:
            ok, note = self._compute_band_plan()
            self._lbl_fb_status.setText(note if ok else ("⚠ " + note))
            self._refresh_band_list()
            self._refresh_band_overlay()
            if self._chk_preview_pts.isChecked():   # re-scope preview to new bands
                self._update_sample_preview()
        finally:
            self._hide_loading()

    def _read_session(self, path):
        """Thin delegator to session_io.read_session (roadmap E6)."""
        import session_io as _sio
        return _sio.read_session(
            path, read_bf_arrays=self._read_bf_arrays, read_fl_arrays=self._read_fl_arrays,
            exclusions_log_path=_exclusions_log_path, results_embcache_path=self._results_embcache_path)

    def _restore_scan(self, bundle, manifest, names, path):
        # 7. Raman scan (re-applies the coverage overlay).
        if bundle.get("scan_path"):
            try:
                self._apply_scan_from_path(bundle["scan_path"])
            except Exception as _sce:
                _logger.warning(f"[session] scan apply skipped: {_sce}")


    def _restore_point_list(self, bundle, manifest, names, path):
        # 6. Point list (path only; no stale overlay — gate workflow draws its own)
        if bundle.get("point_list_path"):
            self._state["point_list_path"] = bundle["point_list_path"]
        self._cells_item.setData([], [])
        self._blanks_item.setData([], [])
        self._update_dot_sizes()


    def _do_reset_corners(self):
        """Reset to the four (empty) corner landmarks — used on a fresh BF
        load. A session restore repopulates landmarks afterwards."""
        import landmarks as _lmk
        self._state["landmarks"] = _lmk.default_corner_landmarks()
        self._state["active_landmark"] = None
        self._rebuild_landmark_table()
        self._redraw_corners()
        self._update_corner_ui()


    def _restore_stitch(self, bundle, manifest, names, path):
        # 9. Stitched montage → re-enable level-of-detail.
        if bundle.get("stitch"):
            self._state["stitch"] = bundle["stitch"]
            try:
                self._lod_update()
            except Exception:
                _logger.debug("level-of-detail zoom refresh for restored stitched mosaic failed", exc_info=True)
            self._log(f"  restored stitched mosaic ({bundle.get('stitch_ntiles', 0)} "
                 f"tiles) → full-detail zoom enabled")


    def _apply_bf_loaded(self, res):
        """Main-thread half of a BF load: push the arrays into the viewer and
        reset all dependent UI/state. MUST run on the GUI thread."""
        from qtpy.QtCore import QRectF as _QRectF
        path = res["path"]; img = res["img"]
        self._state["bf_img"] = img
        self._state["bf_path"] = path
        # Show a small overview mapped onto the full-res coordinate box (via
        # setRect) instead of the whole ~800 Mpx array, so pan/zoom blits a
        # fixed small QImage rather than re-downsampling the mosaic every
        # frame. Full-res detail is composited on zoom-in (_lod_update_single).
        ov = res["ov"]; ds = res["ds"]; lo = res["lo"]; hi = res["hi"]
        W_full = res["W"]; H_full = res["H"]
        self._state["bf_overview_ds"] = ds
        self._bf_item.setOpts(autoDownsample=False)
        self._bf_item.setImage(ov, levels=(lo, hi), autoLevels=False)
        if ds > 1:
            self._bf_item.setRect(_QRectF(0.0, 0.0, float(W_full), float(H_full)))
        # Remember the percentile base levels + reset B/C sliders to neutral.
        self._state["bf_base_levels"] = (lo, hi)
        self._bc_vals["bf"] = [0, 0]
        if self._bc_target() == "bf":
            for _s in (self._sld_bright, self._sld_contrast):
                _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        # Fit the whole BF into the view so it fills the panel (aspect-locked).
        _h, _w = int(img.shape[0]), int(img.shape[1])
        self._plot.getViewBox().setRange(xRange=(0, _w), yRange=(0, _h), padding=0.02)
        self._log(f"  BF shape: {img.shape}")

        # New BF → any prior coverage overlay is stale; restore the plain dots.
        self._coverage_item.clear()
        try:
            from qtpy.QtGui import QPainterPath as _QPP_clr
            for _cfi_clr in self._cell_fill_items.values():
                _cfi_clr.setPath(_QPP_clr())   # drop stale vector status fills
        except Exception:
            _logger.debug("clearing stale vector status fills on cells failed", exc_info=True)
        self._state["_cov_args"] = None
        self._state["measured_ids"] = None
        self._state["scan_path"] = None
        self._cells_item.setVisible(True)
        self._blanks_item.setVisible(True)
        # A plain BF load clears any stitched-mosaic level-of-detail state;
        # the stitch handler re-sets _state["stitch"] AFTER the BF load.
        self._state["stitch"] = None
        # A new BF invalidates any drawn gate polygons (they're image-specific).
        # Clear them + their curves so a later restore/recompute can never gate
        # the new cells against a previous image's polygons. A session restore
        # (which starts with this apply) then re-populates only what it saved.
        self._state["region_polys"] = []
        self._state["include_polys"] = []
        self._redraw_region_polys()
        self._redraw_include_polys()
        self._bf_detail.clear()
        self._lod_detail_region["box"] = None   # stale crop must not be reused
        # A new/different BF invalidates any loaded FL overlay (different FOV)
        # and its per-cell readouts; force a fresh FL load + recompute.
        _fl = self._state.get("fl")
        if _fl is not None:
            _fl["stack"] = None; _fl["path"] = None; _fl["orig_name"] = None
        self._fl_item.clear()
        self._tgl_fl.blockSignals(True); self._tgl_fl.setChecked(False)
        self._tgl_fl.setEnabled(False); self._tgl_fl.blockSignals(False)
        for _c in (self._state.get("mosaic_cells") or []):
            _c.pop("fl", None)
        self._refresh_fl_status()
        self._refresh_readouts_indicator()

        # Clear corners
        self._do_reset_corners()

        import os as _os
        short = _os.path.basename(path)
        self._state["bf_orig_name"] = short
        self._lbl_bf_filename.setText(short)
        self._lbl_bf_filename.setStyleSheet("color: black;")
        self._update_corner_ui()
        self._lbl_next_corner.setText(f"Next: {self._CORNER_LABELS[0]}")
        self._lbl_next_corner.setStyleSheet("font-weight: bold; color: #aa4400;")
        self._log(f"Loaded BF: {short}")


    def _restore_bf(self, bundle, manifest, names, path):
        # 1. BF (resets corners + view + invalidates FL, like a fresh load).
        self._apply_bf_loaded(bundle["bf"])
        _bf_stored = manifest["bright_field"]["stored_as"]
        _orig = manifest["bright_field"].get("filename", _bf_stored)
        self._state["bf_orig_name"] = _orig
        self._lbl_bf_filename.setText(_orig)
        self._lbl_bf_filename.setStyleSheet("color: black;")


    def _apply_session(self, bundle):
        """Main-thread half of a session open: push the decoded bundle into
        the viewer + widgets + state, mirroring the original restore order.
        MUST run on the GUI thread."""
        import session_io as _sio
        manifest = bundle["manifest"]; names = bundle["names"]
        path = bundle["path"]

        # Surface any load warnings / skipped fields session_io accumulated (a forward-incompatible
        # schema version, or an optional dataset that failed to decode) rather than failing silently,
        # so the user knows the session loaded but something may be incomplete.
        for _w in bundle.get("warnings", []):
            self._log(_w, color="orange")
        _skipped = bundle.get("skipped", [])
        if _skipped:
            self._log("Session loaded, but these could not be restored: "
                 + ", ".join(_skipped), color="orange")


        # Restore each sub-dataset in the original order (see the _restore_* methods).
        # Each is guarded; a bad one never aborts the rest.
        self._restore_bf(bundle, manifest, names, path)
        self._restore_landmarks(bundle, manifest, names, path)
        self._restore_params(bundle, manifest, names, path)
        self._restore_labels(bundle, manifest, names, path)
        self._restore_point_list(bundle, manifest, names, path)
        self._restore_scan(bundle, manifest, names, path)
        self._restore_stitch(bundle, manifest, names, path)
        self._restore_cells(bundle, manifest, names, path)
        self._restore_gates_and_overlays(bundle, manifest, names, path)
        self._restore_fl(bundle, manifest, names, path)
        self._restore_display(bundle, manifest, names, path)

        # This bundle IS the open session now, so the previous one's extracted images are
        # unreachable and can go. Committing HERE, not at the end of the worker-thread read,
        # is what keeps a failed load from deleting the still-displayed session's files.
        _sio.commit_session_scratch()


    def _load_session(self):
        """Interactive session open: read + decode on a worker thread behind
        the busy dialog, then apply on the main thread when ready."""
        from qtpy.QtWidgets import QFileDialog
        import os as _os
        path, _ = QFileDialog.getOpenFileName(
            self._central, "Open session", self._sessions_dir(),
            "Session bundle (*.zip);;All files (*)"
        )
        if not path:
            return
        if self._state.get("_restoring"):
            self._log("A session is already loading — please wait.", color="orange")
            return
        self._state["_restoring"] = True
        self._show_loading(f"Opening {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_restoring"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"ERROR loading session: {res}", color="red")
                return
            try:
                self._apply_session(res)
            except Exception as exc:
                import traceback
                traceback.print_exc()
                self._log(f"ERROR applying session: {exc}", color="red")

        import qt_worker as _qw
        self._state["_restore_sig"] = _qw.run_in_thread(
            lambda: self._read_session(path), _on_done, name="session-load")


    def _load_bf_async(self, path):
        """Interactive BF load: read the (possibly multi-GB) file on a worker
        thread behind a busy dialog so the window stays responsive, then apply
        it on the main thread when ready."""
        path = str(path)
        if self._state.get("_bf_loading"):
            self._log("Still loading the previous image — please wait.",
                 color="orange")
            return
        import os as _os
        self._state["_bf_loading"] = True
        self._show_loading(f"Loading {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_bf_loading"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                self._log(f"ERROR loading BF: {res}", color="red")
                return
            try:
                self._apply_bf_loaded(res)
            except Exception as exc:
                self._log(f"ERROR displaying BF: {exc}", color="red")

        # Read the (possibly multi-GB) file off the GUI thread; deliver the result / exception to
        # _on_done on the main thread. Keep the ref so the signals object isn't GC'd mid-load.
        import qt_worker as _qw
        self._state["_bf_load_sig"] = _qw.run_in_thread(
            lambda: self._read_bf_arrays(path), _on_done, name="bf-load")


    def _acq_cell(self, t, r, c, text, *, bold=False, right=False):
        from qtpy.QtWidgets import QTableWidgetItem as _QTWI
        from qtpy.QtCore import Qt
        it = _QTWI(str(text))
        if bold:
            _f = it.font(); _f.setBold(True); it.setFont(_f)
        if right:
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                | Qt.AlignmentFlag.AlignVCenter)
        t.setItem(r, c, it)


    def _update_acq_estimate(self, *_a):
        try:
            import acquisition_time as _at
            integ = float(self._integration_spin.value())
            accum = int(self._accum_spin.value())
            ppc = int(self._pts_per_cell_spin.value())
            total_cells, bands = self._acq_cells_and_bands()
            self._tbl_acq_bands.setRowCount(0)
            self._tbl_acq_sens.setRowCount(0)
            if integ <= 0:
                self._lbl_acq_total.setText("Enter integration time to estimate.")
                self._tbl_acq_bands.setVisible(False)
                self._lbl_acq_bands_note.setVisible(False)
                self._lbl_acq_sens_hdr.setVisible(False)
                self._tbl_acq_sens.setVisible(False)
                return
            tps = _at.time_per_spot_s(integ, accum)
            if bands is not None:
                # Bands already exported at a different points/cell keep that
                # count; not-yet-exported bands use the current spinner (ppc).
                est = _at.estimate(bands, ppc, integ, accum,
                                   npts_by_band=self._state.get("band_npts"))
                # "gated, in-hull" flags that this counts only the banded cells
                # (FL-gated + inside the landmark hull), a subset of the pre-band
                # "all included cells" total.
                self._lbl_acq_total.setText(
                    f"Whole sample (gated, in-hull): {est.total_spots} spots × "
                    f"{tps:g} s → {_at.format_duration(est.total_seconds)}")
                if est.per_band:
                    self._tbl_acq_bands.setRowCount(len(est.per_band))
                    for _r, _b in enumerate(est.per_band):
                        self._acq_cell(self._tbl_acq_bands, _r, 0, f"b{_b.index}")
                        self._acq_cell(self._tbl_acq_bands, _r, 1,
                                  f"{_b.set_z_um:+.1f}", right=True)
                        self._acq_cell(self._tbl_acq_bands, _r, 2, _b.n_cells, right=True)
                        self._acq_cell(self._tbl_acq_bands, _r, 3, _b.n_spots, right=True)
                        self._acq_cell(self._tbl_acq_bands, _r, 4,
                                  _at.format_duration(_b.seconds), right=True)
                    _acq_fit_table(self._tbl_acq_bands)
                    self._tbl_acq_bands.setVisible(True)
                    self._lbl_acq_bands_note.setVisible(False)
                else:
                    self._tbl_acq_bands.setVisible(False)
                    self._lbl_acq_bands_note.setText("(no cells in the band plan)")
                    self._lbl_acq_bands_note.setVisible(True)
            else:
                _sec = _at.total_seconds(total_cells, ppc, integ, accum)
                self._lbl_acq_total.setText(
                    f"Whole sample (all {total_cells} included cells): "
                    f"{total_cells * ppc} spots × {tps:g} s → "
                    f"{_at.format_duration(_sec)}")
                self._tbl_acq_bands.setVisible(False)
                self._lbl_acq_bands_note.setText(
                    "Compute bands to gate + get the per-band breakdown "
                    "(the total then counts only gated, in-hull cells).")
                self._lbl_acq_bands_note.setVisible(True)
            # sensitivity table (always, once integration is set)
            _sens = _at.sensitivity(total_cells, [1, 2, 3, 5, 10], integ, accum)
            self._tbl_acq_sens.setRowCount(len(_sens))
            for _r, (_p, _s) in enumerate(_sens):
                _cur = (_p == ppc)
                self._acq_cell(self._tbl_acq_sens, _r, 0, _p, bold=_cur, right=True)
                self._acq_cell(self._tbl_acq_sens, _r, 1,
                          _at.format_duration(_s), bold=_cur, right=True)
            _acq_fit_table(self._tbl_acq_sens)
            self._lbl_acq_sens_hdr.setVisible(True)
            self._tbl_acq_sens.setVisible(True)
        except Exception as _e:
            _logger.debug(f"[acq-time] estimate failed: {_e}")


    def _load_scan_file(self):
        from qtpy.QtWidgets import QFileDialog
        labels = self._state.get("labels")
        plp = self._state.get("point_list_path")
        if labels is None or not plp:
            self._log("ERROR: load a session (or run the pipeline) first — the "
                 "coverage view needs the cell outlines + point list.",
                 color="red")
            return
        path, _ = QFileDialog.getOpenFileName(
            self._central, "Load Raman scan file", self._sessions_dir(),
            "Scan / spectra (*.csv *.txt);;All files (*)"
        )
        if path:
            self._apply_scan_from_path(path)


    def _on_scalebar_moved(self):
        import scale_bar as _sb
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        _p = self._scalebar_roi.pos()
        _sbst = self._state.setdefault("scale_bar", _sb.default_settings())
        _sbst_pos = [float(_p.x()) * fac, float(_p.y()) * fac]
        _sbst["pos"] = _sbst_pos
        try:
            _sbst["angle"] = float(self._scalebar_roi.angle())
        except Exception:
            _logger.debug("scale bar angle capture on move failed", exc_info=True)
        try:
            self._place_scalebar_text(float(self._scalebar_roi.size()[0]))
        except Exception:
            _logger.debug("scale bar label reposition on move failed", exc_info=True)

    def _toggle_err_circle(self, on):
        r = self._state.get("_fit_worst_px")
        if on and (not r or r <= 0):
            self._log("Pick the 4 corners + stage coords first (no fit yet).",
                 color="orange")
            self._btn_err_circle.blockSignals(True)
            self._btn_err_circle.setChecked(False)
            self._btn_err_circle.blockSignals(False)
            return
        if on:
            vr = self._plot.getViewBox().viewRange()   # centre in the CURRENT view
            cx = (vr[0][0] + vr[0][1]) / 2.0
            cy = (vr[1][0] + vr[1][1]) / 2.0
            self._err_circle.setSize([2 * r, 2 * r], update=False)
            self._err_circle.setPos([cx - r, cy - r])
        self._err_circle.setVisible(bool(on))
        self._btn_err_circle.setText("Hide error circle" if on
                               else "Show error circle")

    def _toggle_laser_circle(self, on):
        r = self._laser_spot_radius_px()
        if on and (not r or r <= 0):
            self._log("Pick 4 corners + stage coords first (need µm/px to size "
                 "the laser spot).", color="orange")
            self._btn_laser_spot.blockSignals(True)
            self._btn_laser_spot.setChecked(False)
            self._btn_laser_spot.blockSignals(False)
            return
        if on:
            vr = self._plot.getViewBox().viewRange()   # centre in the CURRENT view
            cx = (vr[0][0] + vr[0][1]) / 2.0
            cy = (vr[1][0] + vr[1][1]) / 2.0
            self._laser_circle.setSize([2 * r, 2 * r], update=False)
            self._laser_circle.setPos([cx - r, cy - r])
        self._laser_circle.setVisible(bool(on))
        self._btn_laser_spot.setText("Hide laser spot" if on else "Show laser spot")


    def _on_delete_cell(self):
        _sel = self._state.get("cell_edit_selected")
        _cells = self._state.get("mosaic_cells") or []
        _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
        if _tgt is None:
            self._log("Select a cell first (click it in edit mode), then Delete.")
            return
        _cells.remove(_tgt)
        self._state["cell_edit_selected"] = None
        self._resync_after_cell_edit()
        self._log(f"Deleted cell {_sel}.")


    def _select_band(self, band_idx):
        """Highlight a band WITHOUT exporting — INSTANT: just restyle the row
        background and redraw the selected-edge contour. Does NOT rebuild the
        list or re-tint the fill overlay (both expensive and unchanged by a mere
        selection — the fill colours the bands, only the thin edge moves)."""
        self._state["selected_band"] = int(band_idx)
        self._apply_band_row_highlight()           # instant list highlight, no rebuild
        self._update_band_sel_edge()               # cheap edge redraw (~1 ms)


    def _handle_band_click(self, x_px, y_px):
        # Clicking a band region on the BF HIGHLIGHTS that band (same as a list
        # row click); export is the list's per-row Export button.
        bi = self._band_index_at_pixel(x_px, y_px)
        if bi is None:
            self._log("[bands] no band here (compute bands; click inside the hull).")
            return
        self._select_band(bi)
        _has_cells = bi in (self._state.get("band_plan") or {}).get("band_cells", {})
        self._log(f"[bands] highlighted band {bi}"
             + ("" if _has_cells else " (no cells here)") + ".")


    def _on_load_fl(self):
        from qtpy.QtWidgets import QFileDialog
        if self._state.get("bf_img") is None:
            self._log("Load a brightfield image first.", color="red")
            return
        path, _ = QFileDialog.getOpenFileName(
            self._central, "Select multichannel FL tiff", "",
            "Images (*.tif *.tiff);;All files (*)")
        if not path:
            return
        self._load_fl_async(path)


    def _select_cell_at(self, x, y):
        _c = self._pick_cell(x, y)
        self._state["cell_edit_selected"] = (int(_c["id"]) if _c else None)
        self._draw_cell_selection()
        if _c:
            self._log(f"Selected cell {_c['id']} "
                 f"({_c.get('provenance', 'auto')}). Redraw or Delete it.")
        else:
            self._log("No cell there — click inside a cell to select it.")


    def _click_cell_edit(self, event):
        _vpc = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        _cxe, _cye = float(_vpc.x()), float(_vpc.y())
        if self._state.get("cell_draw_active"):
            if event.double():
                self._commit_cell_draw(_cxe, _cye)
            else:
                self._region_inprog["verts"].append([_cxe, _cye])
                self._redraw_region_inprog()
        else:
            self._select_cell_at(_cxe, _cye)


    def _clear_include_polys(self):
        self._state["include_polys"] = []
        self._recompute_spatial_gates()
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._redraw_include_polys()
        self._show_mosaic_cells()
        self._append_region_log("include_region_cleared", None)
        self._log("Cleared include-region polygons; all cells back in scope "
             "(minus exclusions).")


    def _start_nuc_draw(self, purpose):
        if purpose == "redraw" and self._state.get("nucleus_sel_mask") is None:
            self._log("Select a nucleus first, then Redraw."); return
        if self._nuc_mask_shape() is None:
            self._log("Load a BF image first."); return
        self._state["nucleus_edit_mode"] = True
        self._chk_nuc_edit.setChecked(True)
        self._state["nuc_draw_active"] = True
        self._state["nuc_draw_purpose"] = purpose
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._log("Click to add nucleus outline points; double-click to close.")


    def _start_cell_draw(self, purpose):
        if purpose == "redraw" and self._state.get("cell_edit_selected") is None:
            self._log("Select a cell first, then Redraw."); return
        self._state["cell_edit_mode"] = True
        self._chk_cell_edit.setChecked(True)
        self._state["cell_draw_active"] = True
        self._state["cell_draw_purpose"] = purpose
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._log("Click to add outline points; double-click to close.")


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

    def _click_nucleus_edit(self, event):
        _vpn = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        _nxe, _nye = float(_vpn.x()), float(_vpn.y())
        if self._state.get("nuc_draw_active"):
            if event.double():
                self._commit_nuc_draw(_nxe, _nye)
            else:
                self._region_inprog["verts"].append([_nxe, _nye])
                self._redraw_region_inprog()
        else:
            self._select_nucleus_at(_nxe, _nye)


    def _on_toggle_test_defaults(self, _checked):
        lms = self._state["landmarks"]
        if self._chk_test_defaults.isChecked():
            for i, (xd, yd) in enumerate(_STAGE_TEST_DEFAULTS):
                if i < len(lms):
                    lms[i]["stage"] = [float(xd), float(yd)]
        else:
            for i in range(min(len(_STAGE_TEST_DEFAULTS), len(lms))):
                lms[i]["stage"] = None
        self._rebuild_landmark_table()
        self._refresh_fit_accuracy()


    def _clear_region_polys(self):
        self._state["region_polys"] = []
        self._recompute_spatial_gates()
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._redraw_region_polys()
        self._show_mosaic_cells()
        self._append_region_log("exclude_region_cleared", None)
        self._log("Cleared exclude-region polygons (manual + include gates kept).")


    def _on_show_bands_toggled(self, *_a):
        if not self._chk_show_bands.isChecked():
            self._refresh_band_overlay()      # just hides the item; cheap
            return
        self._show_loading("Rendering focal bands …")   # rebuilds the grid
        try:
            self._refresh_band_overlay()
        finally:
            self._hide_loading()

    def _on_ppc_changed(self, *_a):
        # Points/cell drives both the sample-point preview (when shown) and the
        # acquisition time estimate (always).
        if self._chk_preview_pts.isChecked():
            self._update_sample_preview()
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()

    def _on_tol_changed(self, *_a):
        # Recompute; _compute_band_plan drops the per-band lifecycle state itself
        # when the band layout changes (which a tolerance change always does).
        self._on_compute_bands()

    def _toggle_exclude_mode(self, on):
        self._state["exclude_mode"] = bool(on)
        if on:
            self._chk_region_mode.setChecked(False)   # the click modes conflict
            self._chk_blank_mode.setChecked(False)
            self._chk_include_mode.setChecked(False)
            self._log("Exclude mode ON — click cells to remove artifacts "
                 "(purple = excluded, left out of the point list). Turn it "
                 "off to place grid corners.")

    def _toggle_region_mode(self, on):
        self._state["region_poly_mode"] = bool(on)
        if on:
            self._chk_exclude_mode.setChecked(False)   # the click modes conflict
            self._chk_blank_mode.setChecked(False)
            self._chk_include_mode.setChecked(False)
            self._log("Region-exclude ON — click to add polygon points, double-"
                 "click to close. Cells inside/touching turn grey (excluded).")
        else:
            self._region_inprog["verts"] = []
            self._redraw_region_inprog()

    def _toggle_include_mode(self, on):
        self._state["include_poly_mode"] = bool(on)
        if on:
            self._chk_exclude_mode.setChecked(False)
            self._chk_region_mode.setChecked(False)
            self._chk_blank_mode.setChecked(False)
            self._log("Include-region ON — draw polygon(s) around GOOD areas, "
                 "double-click to close. Only cells inside are kept (green); "
                 "the rest go grey.")
        else:
            self._region_inprog["verts"] = []
            self._redraw_region_inprog()

    def _toggle_blank_mode(self, on):
        self._state["blank_pick_mode"] = bool(on)
        if on:
            self._chk_exclude_mode.setChecked(False)
            self._chk_region_mode.setChecked(False)
            self._chk_include_mode.setChecked(False)
            self._log("Place-blank ON — click empty spots to drop background "
                 "points (orange squares); click a square to remove it.")

    def _toggle_nuc_edit(self, on):
        self._state["nucleus_edit_mode"] = bool(on)
        if on:
            for _m in (self._chk_exclude_mode, self._chk_region_mode, self._chk_include_mode,
                       self._chk_blank_mode, self._chk_cell_edit):
                try:
                    _m.setChecked(False)
                except Exception:
                    _logger.debug("unchecking other edit-mode checkboxes failed", exc_info=True)
        else:
            self._state["nuc_draw_active"] = False
            self._state["nucleus_sel_mask"] = None
            self._region_inprog["verts"] = []
            self._redraw_region_inprog()
            self._draw_nuc_selection()

    def _toggle_cell_edit(self, on):
        self._state["cell_edit_mode"] = bool(on)
        if on:
            for _m in (self._chk_exclude_mode, self._chk_region_mode, self._chk_include_mode,
                       self._chk_blank_mode, self._chk_nuc_edit):
                try:
                    _m.setChecked(False)
                except Exception:
                    _logger.debug("unchecking other edit-mode checkboxes failed", exc_info=True)
        else:
            self._state["cell_draw_active"] = False
            self._state["cell_edit_selected"] = None
            self._region_inprog["verts"] = []
            self._redraw_region_inprog()
            self._draw_cell_selection()

    def _on_load_bands(self):
        from qtpy.QtWidgets import QFileDialog
        files, _sel = QFileDialog.getOpenFileNames(
            None, "Select band result files", "",
            "WITec export (*.csv *.txt);;All files (*)")
        if files:
            self._log(self._load_band_results(files))

    def _on_load_band_result(self):
        from qtpy.QtWidgets import QFileDialog
        _f, _s = QFileDialog.getOpenFileName(
            None, "Load a band result file", "",
            "WITec export (*.csv *.txt);;All files (*)")
        if _f:
            self._log("[bands] " + self._load_band_result(_f))

    def _load_session_path(self, path):
        """Non-interactive session load (no file dialog, synchronous): read the bundle and apply it
        on the calling thread. For scripting / the headless GUI-capture harness. Returns the decoded
        bundle. Uses the SAME _read_session + _apply_session as the interactive load."""
        bundle = self._read_session(path)
        self._apply_session(bundle)
        return bundle


    def _acq_make_table(self, headers):
        """A compact, read-only, non-scrolling results table. Sized to its
        content by _acq_fit_table so the OUTER panel scrolls (no
        scroll-inside-a-scroll), matching the band work list."""
        from qtpy.QtWidgets import QTableWidget as _QTW
        from qtpy.QtWidgets import QHeaderView as _QHV
        from qtpy.QtWidgets import QAbstractItemView as _QAIV
        from qtpy.QtCore import Qt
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


    def _add_landmark(self):
        n = len(self._state["landmarks"])
        self._state["landmarks"].append(
            {"label": f"P{n + 1}", "pixel": None, "stage": None, "z": None})
        self._rebuild_landmark_table()
        self._arm_landmark(len(self._state["landmarks"]) - 1)


    def _on_excl_vis(self, on):
        self._state["layer_display"]["excluded_cells"]["visible"] = bool(on)
        # The purple (manual-excluded) fill path is always built; _apply_layer_display
        # toggles its visibility, so no coverage rebuild is needed here.
        self._apply_layer_display()

    def _on_band_row_clicked(self, _item=None):
        # Row click HIGHLIGHTS only; export is the per-row Export button.
        _bp = self._state.get("band_plan")
        if _bp is None:
            return
        _row = self._band_list.currentRow()
        if 0 <= _row < len(_bp["plan"].bands):
            self._select_band(_bp["plan"].bands[_row].index)

    def _quick_add_corners(self):
        import landmarks as _lmk
        self._state["landmarks"] = _lmk.default_corner_landmarks()
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()
        if self._state.get("bf_img") is not None:
            self._arm_landmark(0)


    def _resync_excl(self):
        self._chk_excl.blockSignals(True)
        self._chk_excl.setChecked(
            bool(self._state["layer_display"]["excluded_cells"]["visible"]))
        self._chk_excl.blockSignals(False)

    def _click_exclude(self, event):
        if event.double():
            return
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._toggle_cell_exclusion(float(_vp.x()), float(_vp.y()))


    def _click_blank(self, event):
        if event.double():
            return
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._place_or_remove_blank(float(_vp.x()), float(_vp.y()))


    def _click_band(self, event):
        if event.double():
            return
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._handle_band_click(float(_vp.x()), float(_vp.y()))


    def _click_region_poly(self, event):
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        if event.double():
            self._commit_region_polygon(float(_vp.x()), float(_vp.y()))
        else:
            self._region_inprog["verts"].append([float(_vp.x()), float(_vp.y())])
            self._redraw_region_inprog()


    def _click_include_poly(self, event):
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        if event.double():
            self._commit_include_polygon(float(_vp.x()), float(_vp.y()))
        else:
            self._region_inprog["verts"].append([float(_vp.x()), float(_vp.y())])
            self._redraw_region_inprog()


    def _clear_blanks(self):
        self._state["blank_px"] = []
        self._state["blank_ids"] = []      # keep blank_seq monotonic (do not reset)
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log("Cleared blank spots.")


    def _clear_all_landmarks(self):
        self._state["landmarks"] = []
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()


    def _on_sb_vis(self, on):
        self._state["scale_bar"]["visible"] = bool(on)
        self._refresh_scale_bar()


    def _on_sb_len(self, v):
        self._state["scale_bar"]["length_um"] = float(v)
        self._refresh_scale_bar()


    def _on_sb_thick(self, v):
        self._state["scale_bar"]["thickness"] = int(v)
        self._refresh_scale_bar()


    def _on_sb_font(self, v):
        self._state["scale_bar"]["font_size"] = int(v)
        self._refresh_scale_bar()


    def _on_open_bf(self):
        from qtpy.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self._central, "Select BF mosaic", "",
            "Images (*.tif *.tiff *.png *.bmp);;All files (*)"
        )
        if path:
            self._load_bf_async(path)


    def _on_laser_obj_changed(self):
        na = self._laser_obj_combo.currentData()
        if na is not None:
            self._na_edit.blockSignals(True)
            self._na_edit.setText(f"{float(na):.2f}")
            self._na_edit.blockSignals(False)
        self._refresh_laser_label(); self._update_laser_circle()


    def _on_rotate(self):
        self._state["view_rot"] = (int(self._state.get("view_rot", 0)) + 90) % 360
        self._apply_view_rot()

    def _on_flip_h(self, on):
        self._state["view_flip_h"] = bool(on); self._apply_view_flip()


    def _on_flip_v(self, on):
        self._state["view_flip_v"] = bool(on); self._apply_view_flip()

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


    def _toggle_band_click(self, on):
        self._state["band_click_mode"] = bool(on)
        if on:                                   # keep click modes exclusive
            for _cm in (self._chk_exclude_mode, self._chk_region_mode, self._chk_include_mode,
                        self._chk_blank_mode):
                try:
                    _cm.setChecked(False)
                except Exception:
                    _logger.debug("unchecking other click-mode checkboxes failed", exc_info=True)

    def _on_browse_csv(self):
        from qtpy.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self._central, "Save point list CSV", "",
            "CSV files (*.csv);;All files (*)"
        )
        if path:
            self._out_csv_edit.setText(path)


    def _reset_bc(self):
        which = self._bc_target()
        self._bc_vals[which] = [0, 0]
        for _s in (self._sld_bright, self._sld_contrast):
            _s.blockSignals(True); _s.setValue(0); _s.blockSignals(False)
        self._apply_levels(which)


    def _on_bc_slider(self, _=None):
        which = self._bc_target()
        self._bc_vals[which] = [self._sld_bright.value(), self._sld_contrast.value()]
        self._apply_levels(which)


    def _toggle_nuclei(self, on):
        self._nucleus_overlay_item.setVisible(
            bool(on) and self._state.get("nucleus_mask") is not None)

    def _toggle_outlines(self, on):
        self._mosaic_outlines_item.setVisible(on)
        self._mosaic_excl_outlines_item.setVisible(on)
        self._mosaic_region_outlines_item.setVisible(on)

    def _on_fl_opacity(self, _=None):
        self._fl_item.setOpacity(self._sld_fl_opacity.value() / 100.0)


    def _on_fl_color(self, _=None):
        self._fl_item.setLookupTable(self._fl_lut(self._fl_color_combo.currentText()))


    def open(self):
        # --- capture-binding preamble: rebind the 12 symtable-verified main()-captures as locals so the
        # body below (now 206 nested closures + 3 nested classes) resolves them exactly as the original
        # _open_targeting_setup_window did. All 12 are read-only here, never shadowed. Phase-B
        # decomposition has begun: 7 provably self-contained leaf helpers were lifted to module scope
        # (they read nothing from this scope), so the body is no longer byte-for-byte the original. ---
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
        # Phase-B decomposition seam: expose the SAME AppState object (by identity, not a
        # copy) on the instance so closures being converted to TargetingWindow methods can
        # read/write it via self._state and stay consistent with the remaining `_state`
        # closures. Set once on the first open(); the singleton guard early-returns on later
        # calls but this instance is reused, so self._state persists.
        self._state = _state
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
        self._plot = plot   # Phase-B: read by _update_dot_sizes / _on_run methods
        plot.setBackground('w')
        plot.setAspectLocked(True)
        plot.invertY(True)            # image origin at top-left (standard)
        plot.hideAxis('left')
        plot.hideAxis('bottom')
        plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # The image, the corner-click scatter, and the result scatters
        # all live in this single plot.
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
        # Fluorescence overlay: the single collapsed FL channel, colorized via a
        # colour+alpha LUT (dark = transparent so the BF shows through; bright =
        # the chosen colour) at an adjustable opacity. Sits above the BF, below
        # the coverage / cell-marker overlays.
        _fl_item = _pg_setup.ImageItem(axisOrder='row-major', autoDownsample=True)
        self._fl_item = _fl_item   # Phase-B: read by the display-restore methods
        _fl_item.setZValue(2)
        _fl_item.setVisible(False)
        plot.addItem(_fl_item)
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
        import cell_fill as _cfill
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
        # Focal-band overlay: iso-Z bands from the fitted focus surface (toggle).
        # autoDownsample=False for the same reason — the band fill is an overview-
        # resolution RGBA mapped via setRect in _refresh_band_overlay.
        _band_overlay_item = _pg_setup.ImageItem(axisOrder='row-major',
                                                 autoDownsample=False)
        _band_overlay_item.setZValue(4)
        _band_overlay_item.setVisible(False)
        plot.addItem(_band_overlay_item)
        self._band_overlay_item = _band_overlay_item   # Phase-B: read by _refresh_band_overlay method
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
        # Phase-B: expose the mosaic overlay items so the _show_mosaic_cells / _on_segment_mosaic
        # methods can reach them (locals kept for the many closures still using them).
        self._mosaic_cells_item = _mosaic_cells_item
        self._sample_pts_item = _sample_pts_item
        self._mosaic_outlines_item = _mosaic_outlines_item
        self._mosaic_manual_outlines_item = _mosaic_manual_outlines_item
        self._mosaic_excl_dots_item = _mosaic_excl_dots_item
        self._mosaic_excl_outlines_item = _mosaic_excl_outlines_item
        self._mosaic_region_dots_item = _mosaic_region_dots_item
        self._mosaic_region_outlines_item = _mosaic_region_outlines_item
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
            _logger.debug(f"[Targeting Setup] WARNING: polygon-outline item failed to "
                  f"create ({_exc}). Will proceed without it.")
            _polygon_item = None
        self._polygon_item = _polygon_item   # Phase-B: bound in BOTH try/except branches (item or None), so always defined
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
        self._cells_item = _cells_item   # Phase-B: read by _update_dot_sizes / _on_run methods
        _blanks_item = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0),  # orange
            size=_TARGET_DOT_PX, symbol='s', pxMode=False,   # square = blank
        )
        plot.addItem(_blanks_item)
        _blanks_item.setZValue(6)    # above _bf_detail (z=1) when zoomed in
        self._blanks_item = _blanks_item   # Phase-B: read by _update_dot_sizes / _on_run methods
        # Blank/background spots from the mosaic export — orange squares in SCREEN
        # pixels (pxMode) so they are always visible (unlike _blanks_item, whose
        # size scales with zoom). Mirrors the Explore _ex_blanks item.
        _ts_blanks = _pg_setup.ScatterPlotItem(
            pen=_pg_setup.mkPen('black', width=1),
            brush=_pg_setup.mkBrush(255, 140, 0), size=11, symbol='s', pxMode=True)
        self._ts_blanks = _ts_blanks   # Phase-B: read by the gates/overlay-restore methods
        _ts_blanks.setZValue(7)
        plot.addItem(_ts_blanks)
        # Draggable error circle (radius = worst-case targeting error in px),
        # hidden until 'Show error circle'. Drag it over a cell to compare the
        # positioning wobble to the cell size.
        _err_circle = _pg_setup.CircleROI(
            [0, 0], [10, 10], movable=True,
            pen=_pg_setup.mkPen((255, 70, 70), width=2))
        self._err_circle = _err_circle   # Phase-B: read by the landmark/laser-circle methods
        try:
            while _err_circle.handles:           # make it move-only (no resize)
                _err_circle.removeHandle(0)
        except Exception:
            _logger.debug("removing resize handles from error circle failed", exc_info=True)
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
        self._lbl_cov_counts = lbl_cov_counts   # Phase-B: read by the _refresh_cov_counts method
        lbl_cov_counts.setWordWrap(True)
        lbl_cov_counts.setStyleSheet("color: gray;")
        grp_cov_layout.addWidget(lbl_cov_counts)

        btn_export_remaining = QPushButton("Export remaining targets…")
        self._btn_export_remaining = btn_export_remaining   # Phase-B: read by the _refresh_cov_counts method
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
        self._band_tol_spin = band_tol_spin   # Phase-B: read by the _compute_band_plan method
        grp_fb_l.addWidget(_fb_tol_row)
        btn_compute_bands = QPushButton("Compute bands")
        grp_fb_l.addWidget(btn_compute_bands)
        lbl_fb_status = QLabel("Bands: click “Compute bands”.")
        self._lbl_fb_status = lbl_fb_status   # Phase-B: read by the _restore_display method
        lbl_fb_status.setWordWrap(True)
        lbl_fb_status.setStyleSheet("font-size: 11px; color: #333;")
        grp_fb_l.addWidget(lbl_fb_status)
        chk_show_bands = QCheckBox("Show bands on image")
        self._chk_show_bands = chk_show_bands   # Phase-B: read by _refresh_band_overlay method
        grp_fb_l.addWidget(chk_show_bands)
        chk_band_click = QCheckBox("Highlight band (click a region)")
        chk_band_click.setToolTip("When on, click a band region on the image (or a "
                                  "row below) to highlight that band. Export via a "
                                  "band's Export button.")
        grp_fb_l.addWidget(chk_band_click)

        chk_band_click.toggled.connect(self._toggle_band_click)
        grp_fb_l.addWidget(QLabel("Bands (set-Z · #cells · status):"))
        band_list = _QLW()
        self._band_list = band_list   # Phase-B: read by _refresh_band_list method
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

        band_list.itemClicked.connect(self._on_band_row_clicked)
        btn_export_remaining_bands = QPushButton("Export all remaining bands")
        grp_fb_l.addWidget(btn_export_remaining_bands)
        cov_layout.insertWidget(cov_layout.count() - 1, grp_fb)

        btn_compute_bands.clicked.connect(self._on_compute_bands)

        chk_show_bands.toggled.connect(self._on_show_bands_toggled)

        band_tol_spin.valueChanged.connect(self._on_tol_changed)

        btn_export_remaining_bands.clicked.connect(self._on_export_remaining)

        btn_load_band_result = QPushButton("Load band result…")
        btn_load_band_result.setToolTip(
            "After acquiring a band, load its WITec result file: the app marks that "
            "band COMPLETE and its cells measured. Load bands in any order.")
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

        # ---- Section 1: Load BF -------------------------------------------
        grp1 = QGroupBox("1. Load Bright Field image")
        grp1_layout = QVBoxLayout(grp1)

        btn_open_bf = QPushButton("Open file…")
        grp1_layout.addWidget(btn_open_bf)

        lbl_bf_filename = QLabel("(no file loaded)")
        self._lbl_bf_filename = lbl_bf_filename   # Phase-B: read by _apply_bf_loaded / _restore_bf methods
        lbl_bf_filename.setWordWrap(True)
        lbl_bf_filename.setStyleSheet("color: gray;")
        grp1_layout.addWidget(lbl_bf_filename)

        left_layout.addWidget(grp1)

        # ---- Display: brightness / contrast (non-destructive view controls) --
        from qtpy.QtWidgets import QSlider as _QSlider, QComboBox as _QCombo
        from qtpy.QtCore import Qt as _QtBC

        # Colorized fluorescence LUTs: dark → transparent (BF shows through),
        # bright → the chosen colour. Default blue (Hoechst is usually blue).
        # (_FL_COLORS lifted to module scope — a pure constant.)

        grp_bc = QGroupBox("Display")
        grp_bc_layout = QVBoxLayout(grp_bc)

        # Layer visibility toggles: Bright Field / Fluorescence (both on = overlay).
        tgl_bf = QPushButton("Bright Field"); tgl_bf.setCheckable(True)
        self._tgl_bf = tgl_bf   # Phase-B: read by the _save_session method
        tgl_bf.setChecked(True)
        tgl_fl = QPushButton("Fluorescence 1"); tgl_fl.setCheckable(True)
        self._tgl_fl = tgl_fl   # Phase-B: read by the _save_session method
        tgl_fl.setEnabled(False)
        grp_bc_layout.addWidget(self._hrow(tgl_bf, tgl_fl))

        # View mirroring — orientation aid ONLY. The Keyence images the slide from
        # below (inverted objective) while the Raman images it from above, so the
        # BF/FL view is mirrored vs what you see driving the Raman stage. These
        # buttons flip the pyqtgraph VIEW axes (not the pixel data), mirroring the
        # BF + FL + every overlay (cells, landmarks, hull, laser) together. Clicks
        # still map to the true image pixel, so recorded landmarks and exported
        # stage coordinates are unchanged. (The plot's baseline is invertY=True so
        # the image origin sits top-left; a vertical flip toggles that.)
        btn_flip_h = QPushButton("⇋ Mirror H"); btn_flip_h.setCheckable(True)
        self._btn_flip_h = btn_flip_h   # Phase-B: read by the _restore_display method
        btn_flip_h.setToolTip("Mirror the view left–right to match the Raman "
                              "objective. Display only — does not change recorded "
                              "coordinates.")
        btn_flip_v = QPushButton("⇅ Flip V"); btn_flip_v.setCheckable(True)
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
        # pyqtgraph resets the viewport transform on resize → re-apply after.
        plot.getViewBox().sigResized.connect(
            lambda *a: QTimer.singleShot(0, self._apply_view_rot))
        # Re-apply the WHOLE view orientation (flips + rotation) when the Targeting
        # Setup panel is re-shown (e.g. returning from Explore). The central-widget
        # swap resets the viewport rotation and sigResized doesn't reliably re-fire,
        # so the BF would otherwise come back mis-rotated. The switch handler calls
        # this (deferred) after re-adding the panel.
        _targeting_shared["reapply_orient"] = lambda: (self._apply_view_flip(),
                                                       self._apply_view_rot())

        # FL colour + overlay opacity (meaningful once an FL image is loaded).
        fl_color_combo = _QCombo()
        self._fl_color_combo = fl_color_combo   # Phase-B: read by the _save_session method
        for _cn in _FL_COLORS:
            fl_color_combo.addItem(_cn)
        sld_fl_opacity = _QSlider(_QtBC.Orientation.Horizontal)
        self._sld_fl_opacity = sld_fl_opacity   # Phase-B: read by the _save_session method
        sld_fl_opacity.setRange(0, 100); sld_fl_opacity.setValue(70)
        grp_bc_layout.addWidget(self._hrow(QLabel("FL colour"), fl_color_combo))
        grp_bc_layout.addWidget(QLabel("FL opacity"))
        grp_bc_layout.addWidget(sld_fl_opacity)

        # Brightness / contrast, applied to whichever image is selected here. Each
        # image keeps its own values (stored in _bc_vals, persisted per session).
        bc_target_combo = _QCombo()
        self._bc_target_combo = bc_target_combo   # Phase-B: read by the display-restore methods
        bc_target_combo.addItem("Bright Field", "bf")
        bc_target_combo.addItem("Fluorescence", "fl")
        grp_bc_layout.addWidget(self._hrow(QLabel("Adjusting"), bc_target_combo))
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
        grp_bc_layout.addWidget(_btn_bc_reset)
        left_layout.addWidget(grp_bc)

        # Per-image brightness/contrast slider values (persisted per session).
        _bc_vals = {"bf": [0, 0], "fl": [0, 0]}
        self._bc_vals = _bc_vals   # Phase-B: the SAME dict the slider callbacks mutate in place (never rebound), so the seam holds

        sld_bright.valueChanged.connect(self._on_bc_slider)
        sld_contrast.valueChanged.connect(self._on_bc_slider)
        bc_target_combo.currentIndexChanged.connect(self._on_bc_target_changed)
        _btn_bc_reset.clicked.connect(self._reset_bc)
        tgl_bf.toggled.connect(self._on_toggle_layers)
        tgl_fl.toggled.connect(self._on_toggle_layers)
        fl_color_combo.currentTextChanged.connect(self._on_fl_color)
        sld_fl_opacity.valueChanged.connect(self._on_fl_opacity)
        _fl_item.setLookupTable(self._fl_lut("blue"))
        _fl_item.setOpacity(0.70)

        # ---- Section 2: Calibration landmarks ------------------------------
        # A landmark table (pixel ↔ WITec stage µm). Every complete landmark
        # feeds the least-squares fit; their convex hull bounds the export. Rows
        # are built by _rebuild_landmark_table() (defined below with the corner
        # helpers); here we just make the container widgets + buttons.
        grp2 = QGroupBox("2. Landmarks (pixel ↔ stage µm)")
        grp2_layout = QVBoxLayout(grp2)
        lbl_next_corner = QLabel("Next: (load BF first)")
        self._lbl_next_corner = lbl_next_corner   # Phase-B: read by the landmark-table methods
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
        self._lm_table_l = _lm_table_l   # Phase-B: read by the landmark-table methods
        _lm_table_l.setContentsMargins(0, 0, 0, 0); _lm_table_l.setSpacing(2)
        grp2_layout.addWidget(_lm_table)
        _lm_row_widgets = []   # parallel to _state["landmarks"]; refs per row
        self._lm_row_widgets = _lm_row_widgets   # Phase-B: the SAME list the table builder mutates in place (.clear()/index writes; never rebound)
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
        chk_test_defaults = QCheckBox("Fill test defaults (temp)")
        self._chk_test_defaults = chk_test_defaults   # Phase-B: read by the converted _on_toggle_test_defaults

        chk_test_defaults.toggled.connect(self._on_toggle_test_defaults)
        grp3_layout.addRow(chk_test_defaults)
        lbl_fit_accuracy = QLabel("Fit accuracy: place ≥3 landmarks + stage "
                                  "coords.")
        self._lbl_fit_accuracy = lbl_fit_accuracy   # Phase-B: read by the _refresh_fit_accuracy method
        lbl_fit_accuracy.setWordWrap(True)
        lbl_fit_accuracy.setStyleSheet("color: gray;")
        grp3_layout.addRow(lbl_fit_accuracy)
        btn_err_circle = QPushButton("Show error circle")
        self._btn_err_circle = btn_err_circle   # Phase-B: read by _toggle_err_circle method
        btn_err_circle.setCheckable(True)
        btn_err_circle.setToolTip(
            "Draw a draggable red circle whose radius is the worst-case targeting "
            "error (px). Drag it over a cell to compare the wobble to the cell.")
        grp3_layout.addRow(btn_err_circle)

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
        # Keep the combo narrow so it does NOT force the right panel wider than
        # its scroll area (which clipped the stage-coordinate fields), and so the
        # NA box sits right next to it instead of being pushed off the edge.
        laser_obj_combo.setSizeAdjustPolicy(
            _QComboLS.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        laser_obj_combo.setMinimumContentsLength(4)
        laser_obj_combo.setMaximumWidth(64)
        na_edit = _QLineLS("0.50")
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
        _laser_row_l.addWidget(QLabel("Obj:"))
        _laser_row_l.addWidget(laser_obj_combo)      # no stretch → stays narrow
        _laser_row_l.addWidget(QLabel("NA:"))
        _laser_row_l.addWidget(na_edit)
        _laser_row_l.addStretch(1)                   # slack collects right of NA
        grp3_layout.addRow(_laser_row)
        lbl_laser_spot = QLabel("Spot: enter NA")
        self._lbl_laser_spot = lbl_laser_spot   # Phase-B: read by the landmark/laser-circle methods
        lbl_laser_spot.setWordWrap(True)
        lbl_laser_spot.setStyleSheet("color: gray;")
        grp3_layout.addRow(lbl_laser_spot)
        btn_laser_spot = QPushButton("Show laser spot")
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
        self._pxsz_spin = pxsz_spin   # Phase-B: read by _default_cell_diam_px / _on_run methods

        blank_spin = QSpinBox()
        self._blank_spin = blank_spin   # Phase-B: read by _on_run method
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
        self._pts_per_cell_spin = pts_per_cell_spin   # Phase-B: read by _export_gated_targets method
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
        self._focal_tile_spin = focal_tile_spin   # Phase-B: read by _export_gated_targets method

        out_csv_edit = QLineEdit()
        out_csv_edit.setPlaceholderText("output/point_list.csv")
        self._out_csv_edit = out_csv_edit   # Phase-B: read by _export_gated_targets method
        browse_btn = QPushButton("Browse…")
        out_row = QWidget()
        out_row_layout = QHBoxLayout(out_row)
        out_row_layout.setContentsMargins(0, 0, 0, 0)
        out_row_layout.addWidget(out_csv_edit)
        out_row_layout.addWidget(browse_btn)
        grp4_layout.addRow("Output CSV:", out_row)

        btn_load_bands = QPushButton("Load band results…")
        btn_load_bands.setToolTip(
            "Pick the per-band WITec result files; merge them into one per-cell "
            "dataset saved as merged_per_cell_spectra.npz next to the files.")

        btn_load_bands.clicked.connect(self._on_load_bands)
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
        self._seg_mosaic_diam = seg_mosaic_diam   # Phase-B: read by _on_segment_mosaic method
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
            "gated cells (coloured by FL gate) once bands are computed, else every "
            "included cell (cyan). Recomputes when you change Points/cell or bands. "
            "Off = hidden.")

        chk_preview_pts.toggled.connect(self._update_sample_preview)

        pts_per_cell_spin.valueChanged.connect(self._on_ppc_changed)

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
        _acq_form.addRow("Points/cell:", pts_per_cell_spin)
        _acq_form.addRow(chk_preview_pts)   # preview those points on the BF overlay
        grp_acq_l.addLayout(_acq_form)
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

        lbl_acq_note = QLabel(
            "Spectrometer integration time only — excludes stage/readout/refocus "
            "overhead. Spots ≈ cells × points/cell.")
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
        btn_clear_regions = QPushButton("Clear region polygons")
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
        btn_clear_includes = QPushButton("Clear include polygons")
        btn_clear_includes.setToolTip(
            "Remove all include polygons; every segmented cell goes back in scope "
            "(minus any exclusions).")
        grp_seg_layout.addWidget(btn_clear_includes)
        chk_blank_mode = QCheckBox("Place blank points (click empty spots)")
        self._chk_blank_mode = chk_blank_mode   # Phase-B: read by the mode-toggle methods (mutual exclusion)
        chk_blank_mode.setToolTip(
            "When ON, click empty (cell-free) spots to place background/blank "
            "Raman targets (orange squares); clicking on a cell is rejected. Click "
            "a square to remove it. Stops at the Blanks count. Or use 'Auto-pick'.")

        chk_blank_mode.toggled.connect(self._toggle_blank_mode)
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
        self._lbl_blank_count = lbl_blank_count   # Phase-B: read by _update_blank_count_label method
        lbl_blank_count.setStyleSheet("color: gray;")
        grp_seg_layout.addWidget(lbl_blank_count)
        lbl_seg_count = QLabel("(not segmented yet)")
        self._lbl_seg_count = lbl_seg_count   # Phase-B: read by _show_mosaic_cells method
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
        _btn_excl_nonuc = QPushButton("Exclude cells with no nucleus")
        self._btn_excl_nonuc = _btn_excl_nonuc   # Phase-B: read by the _on_segment_nuclei method
        _btn_excl_nonuc.setEnabled(False)
        _btn_excl_nonuc.setToolTip(
            "Mark every cell where no nucleus was found (even after the relaxed "
            "retry) as excluded, so they drop out before imaging.")

        _btn_excl_nonuc.clicked.connect(self._on_exclude_no_nucleus)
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
        self._NucSegSignals = _NucSegSignals   # Phase-B: the class object, created ONCE in open() (keeps the Qt import lazy); read by the _on_segment_nuclei method

        btn_segment_nuclei.clicked.connect(self._on_segment_nuclei)

        chk_show_nuc_points.toggled.connect(lambda *_a: self._refresh_nucleus_points())
        _targeting_shared["show_nucleus_points"] = self._refresh_nucleus_points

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
        self._btn_rotate_fl = btn_rotate_fl   # Phase-B: read by the _apply_fl_loaded method
        btn_rotate_fl.setEnabled(False)
        grp_fl_layout.addWidget(btn_rotate_fl)
        lbl_fl_status = QLabel("(no FL loaded)")
        self._lbl_fl_status = lbl_fl_status   # Phase-B: read by the _refresh_fl_status method
        lbl_fl_status.setStyleSheet("color: gray;")
        lbl_fl_status.setWordWrap(True)
        grp_fl_layout.addWidget(lbl_fl_status)
        # one row per channel: [name field] [mode combo]; rebuilt on load
        _fl_rows_holder = QWidget()
        _fl_rows_layout = QVBoxLayout(_fl_rows_holder)
        self._fl_rows_layout = _fl_rows_layout   # Phase-B: read by the _rebuild_fl_rows method
        _fl_rows_layout.setContentsMargins(0, 0, 0, 0)
        grp_fl_layout.addWidget(_fl_rows_holder)
        btn_compute_readouts = QPushButton("Compute per-cell readouts")
        self._btn_compute_readouts = btn_compute_readouts   # Phase-B: read by the _apply_fl_loaded method
        btn_compute_readouts.setEnabled(False)
        btn_compute_readouts.setToolTip("For each intensity channel, compute each "
                                        "cell's mean intensity inside its outline.")
        grp_fl_layout.addWidget(btn_compute_readouts)
        chk_flatfield = QCheckBox("Flat-field correct")
        self._chk_flatfield = chk_flatfield   # Phase-B: read by the _save_session method
        chk_flatfield.setToolTip(
            "Per-image correction of uneven excitation/illumination across the "
            "field before "
            "computing per-cell intensity. Estimates a background field from THIS "
            "image (cells excluded) and divides it out, so the same stain reads "
            "the same everywhere. Off = raw pixel means. Toggling recomputes; a "
            "threshold set in raw units won't match corrected units.")
        grp_fl_layout.addWidget(chk_flatfield)
        ff_method_combo = QComboBox()
        self._ff_method_combo = ff_method_combo   # Phase-B: read by the _save_session method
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
        self._lbl_readouts = lbl_readouts   # Phase-B: read by _refresh_readouts_indicator method
        lbl_readouts.setStyleSheet("color: gray;")
        grp_fl_layout.addWidget(lbl_readouts)
        # Place the FL panel directly under the brightfield group (grp1), even
        # though this code runs later in the build order.
        left_layout.insertWidget(left_layout.indexOf(grp1) + 1, grp_fl)

        btn_load_fl.clicked.connect(self._on_load_fl)
        btn_rotate_fl.clicked.connect(self._on_rotate_fl)
        btn_compute_readouts.clicked.connect(self._on_compute_readouts)
        # Toggling flat-field re-runs the readouts (units change), but only once
        # cells + an FL stack are actually loaded — otherwise it's a no-op.
        chk_flatfield.toggled.connect(
            lambda _=None: self._on_compute_readouts()
            if (_state.get("mosaic_cells") and _state["fl"].get("stack") is not None)
            else None)
        ff_method_combo.currentIndexChanged.connect(
            lambda _=None: self._on_compute_readouts()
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
        _btn_quick_corners.clicked.connect(self._quick_add_corners)
        btn_reset_corners.clicked.connect(self._clear_all_landmarks)
        self._rebuild_landmark_table()
        self._update_corner_ui()

        # ---- Loading indicator (busy dialog) --------------------------------
        # ---- BF load: heavy read off-thread, Qt apply on the main thread ----
        # (BF/FL load + rotate, and session save/load, now run via qt_worker.run_in_thread — the
        #  hand-rolled _BfLoadSignals carrier is gone. See E9. The old synchronous _load_bf helper
        #  was removed as dead code once every caller moved to the async path; see _load_bf_async.)

        # Patch drop handler now that the loaders are defined
        central._on_drop = self._load_bf_async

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
        import canvas_click as _cc

        _click_dispatcher = (_cc.CanvasClickDispatcher()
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

        # ---- Button wiring --------------------------------------------------
        btn_open_bf.clicked.connect(self._on_open_bf)

        import exclusion_log as _elog

        btn_clear_regions.clicked.connect(self._clear_region_polys)

        # ---- Include ("keep only these areas") polygons -----------------------
        btn_clear_includes.clicked.connect(self._clear_include_polys)

        btn_segment_mosaic.clicked.connect(self._on_segment_mosaic)

        browse_btn.clicked.connect(self._on_browse_csv)

        # ---- Run pipeline ---------------------------------------------------
        btn_run.clicked.connect(self._on_run)

        # (The standalone "Load existing point list CSV" button + its overlay helper were removed as dead
        # code — 2026-07-10. Session-load deliberately does NOT re-draw a saved point-list overlay; see
        # `_restore_point_list` ("path only; no stale overlay — gate workflow draws its own").)

        # ---- Session save / load -------------------------------------------
        # A session is a single .zip bundle: manifest.json (corners, stage
        # coords, params, calibration metadata) + the BF image + the cellpose
        # label mask (labels.npz) + point_list.csv. Folder-of-native-artifacts
        # style (mirrors data/interim/<map_id>/), zipped for easy sharing.
        # (_SESSION_SCHEMA_VERSION now lives at module scope — Phase-B constant lift.)

        import session_io as _sio

        # Expose to the File-menu wrappers defined in main() scope.
        _targeting_session_ops["save"] = self._save_session
        _targeting_session_ops["load"] = self._load_session

        _targeting_session_ops["load_path"] = self._load_session_path

        btn_auto_blanks.clicked.connect(self._auto_pick_blanks)
        btn_clear_blanks.clicked.connect(self._clear_blanks)
        blank_spin.valueChanged.connect(lambda _=None: self._update_blank_count_label())
        self._update_blank_count_label()

        _targeting_shared["export_targets"] = self._export_gated_targets

        # ---- Collection coverage (right panel) -----------------------------
        _BAND_PALETTE = _np.array([
            [228, 26, 28], [55, 126, 184], [77, 175, 74], [152, 78, 163],
            [255, 127, 0], [166, 86, 40], [247, 129, 191], [0, 176, 176],
            [200, 180, 0], [120, 120, 120],
        ], dtype=_np.uint8)

        # ---- Display layers panel (Sub-project A) --------------------------------
        import layer_display as _lds
        _state.setdefault("layer_display", _lds.default_settings())
        _ld_resyncers = []
        self._ld_resyncers = _ld_resyncers   # Phase-B: the SAME list the layer panel appends to (never rebound)

        grp_ld = QGroupBox("Display layers")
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
        import cell_edit as _ce

        # --- Manual nucleus editing (sub-project C part 2) --------------------
        import nucleus_edit as _nue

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
        _btn_draw_cell = QPushButton("Draw new")
        _btn_redraw_cell = QPushButton("Redraw selected")
        _btn_delete_cell = QPushButton("Delete selected")
        _btn_draw_cell.clicked.connect(lambda: self._start_cell_draw("new"))
        _btn_redraw_cell.clicked.connect(lambda: self._start_cell_draw("redraw"))
        _btn_delete_cell.clicked.connect(self._on_delete_cell)
        for _b in (_btn_draw_cell, _btn_redraw_cell, _btn_delete_cell):
            _cbh.addWidget(_b)
        _ld_l.addWidget(_cell_btn_row)

        # --- Scale bar (movable, physical size) -------------------------------
        import scale_bar as _sb
        _state.setdefault("scale_bar", _sb.default_settings())

        _scalebar_roi.sigRegionChanged.connect(self._on_scalebar_moved)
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
        _btn_draw_nuc = QPushButton("Draw new")
        _btn_redraw_nuc = QPushButton("Redraw selected")
        _btn_delete_nuc = QPushButton("Delete selected")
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

        btn_load_scan.clicked.connect(self._load_scan_file)
        btn_export_remaining.clicked.connect(self._export_remaining)

        # Built as a standalone panel (config + image). It is NOT docked —
        # _switch_to_targeting_setup swaps it into the window's central area so
        # it fills the whole window with the config flush at the left edge.
        _targeting_setup_windows.append((central, plot))
        return central
