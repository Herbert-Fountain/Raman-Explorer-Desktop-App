"""targeting_acquisition.py — TargetingWindow.AcquisitionMixin: Raman scan acquisition: band planning, focal-Z banding, WITec point-list export, Run-pipeline, acq table/estimate.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.targeting.targeting_common import (
    _logger,
    _acq_fit_table,
    _band_of_index,
    _reveal_folder,
    _sample_points_for_cell,
)


class AcquisitionMixin:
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
        from raman.imaging import focal_bands as _fbx
        from raman.imaging.registration import apply_similarity as _apsim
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
                    from raman.imaging import nucleus_points as _ncp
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

    def _ensure_band_field(self):
        """Evaluate the coarse band-index field ONCE per plan and cache it in
        _state['band_field']. The surface eval is the only expensive part;
        recolouring on click/collect reuses this cache so it stays snappy."""
        fld = self._state.get("band_field")
        if fld is not None:
            return fld
        import numpy as _np_bo
        from raman.imaging import focal_bands as _fbx
        from raman.imaging.registration import apply_similarity as _apsim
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

    def _build_blank_targets(self, cal_transform):
        """Convert the PLACED blank pixel positions (_state['blank_px'], hand-
        picked or auto-picked in Targeting Setup) to stage-coordinate
        TargetPoints for the export — no recompute. Sets _state['_blank_diag']."""
        bpx = self._state.get("blank_px") or []
        if not bpx:
            self._state["_blank_diag"] = "no blanks placed"
            return []
        try:
            from raman.targeting import targeting as _tg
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
        from raman.core import sample_pts_cache as _spc
        return _spc.cached_points(
            self._state.setdefault("sample_pts_cache", {}),
            cell, n, _sample_points_for_cell)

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
        from raman.core import blank_ids as _bid_lb
        from raman.imaging import focal_bands as _fbx_lb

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
            from raman.imaging.registration import apply_similarity as _apsim_lb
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

    def _focus_surface_or_none(self):
        """Fit a focus height map from the Z-complete landmarks (stage µm, z),
        in the SAME stage frame the export uses. Returns (surface, note) on
        success or (None, reason). Requires >=6 focus-Z landmarks."""
        from raman.core import landmarks as _lmk
        import numpy as _np_fs
        from raman.imaging.focus_surface import fit_focus_surface as _ffs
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

    def _gated_cells_for_banding(self):
        """(cells, stage_xy (N,2), cell_ids (N,), transform, cell_group) for the
        CURRENT gated selection — the SAME cells the gated export would produce:
        excluded cells dropped, FL target-gates applied (capped), clipped to the
        landmark hull, mapped to stage µm. `cell_group` maps cell_id -> sanitized
        gate label (present only for target-gate cells) so the export bakes the
        gate into each point name and the collected Raman keeps that label. None
        on any precondition failure."""
        from raman.core import landmarks as _lmk
        import numpy as _np_gc, re as _re_gc
        cells_all = self._state.get("mosaic_cells") or []
        if not cells_all or self._corner_count() < 3:
            return None
        stage_pairs = self._read_stage_pairs()
        if stage_pairs is None:
            return None
        try:
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            from raman.imaging.registration import apply_similarity as _apsim
            from raman.imaging import fl_channels as _flcx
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
        from raman.imaging import focal_bands as _fbx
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
                from raman.core import blank_ids as _bid_c
                from raman.imaging.registration import apply_similarity as _apsim_bk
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
        from raman.core import landmarks as _lmk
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
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            from raman.imaging.registration import apply_similarity as _apsim
            from raman.targeting.targeting import TargetPoint as _TP
            from raman.targeting.pointlist_export import write_point_list_csv as _wplc
            from raman.imaging import fl_channels as _flcx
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
        from raman.targeting.targeting import _interleave_cells_and_blanks as _interleave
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
            from raman.targeting.pointlist_export import assign_focal_tiles as _aft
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

    def _on_run(self):
        from raman.core import landmarks as _lmk
        import numpy as _np
        from raman.imaging.landmark_fit import fit_pixel_to_stage
        from raman.imaging.cut_out_roi import detect_cut_out_roi
        from raman.targeting.targeting import build_target_list
        from raman.targeting.pointlist_export import write_point_list_csv
        from raman.imaging.registration import fit_similarity as _fit_sim, apply_similarity as _apply_sim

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
                from raman.targeting.targeting import TargetPoint as _TP
                from raman.imaging.registration import apply_similarity as _apsim
                from raman.imaging import fl_channels as _flc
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

                from raman.targeting.targeting import _interleave_cells_and_blanks as _intl_r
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

            from raman.imaging.registration import apply_inverse_similarity as _apinv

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
        from raman.imaging.registration import apply_similarity as _apsim
        from raman.targeting.pointlist_export import write_point_list_csv as _wplc
        from raman.targeting.targeting import TargetPoint as _TP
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
            from raman.session import pointlist_results as _plr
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

    def _load_band_result(self, path):
        """Load a band's WITec result file: accumulate coverage (its cells ->
        measured), identify + mark the matching band COMPLETE, and refresh the
        band list, overlay, and section-5 coverage. Bands load in any order."""
        import numpy as _np_lb
        from raman.session import pointlist_results as _plr
        from raman.imaging import focal_bands as _fbx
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

    def _apply_scan_from_path(self, path):
        """Classify + render coverage for the scan file at `path`. Shared by
        the 'Load Raman scan file' button and session-load. Returns True on
        success. The file is the full WITec spectra export (all per-cell
        Raman data); we read only its header here to learn which cells were
        measured, but the whole file is what gets saved into a session."""
        import numpy as _np
        import os as _os
        from raman.session import pointlist_results as _plr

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

    def _export_remaining(self):
        from qtpy.QtWidgets import QFileDialog
        import os as _os
        from raman.session import pointlist_results as _plr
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
            from raman.core import acquisition_time as _at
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

    def _on_band_row_clicked(self, _item=None):
        # Row click HIGHLIGHTS only; export is the per-row Export button.
        _bp = self._state.get("band_plan")
        if _bp is None:
            return
        _row = self._band_list.currentRow()
        if 0 <= _row < len(_bp["plan"].bands):
            self._select_band(_bp["plan"].bands[_row].index)

    def _click_band(self, event):
        if event.double():
            return
        _vp = self._plot.plotItem.vb.mapSceneToView(event.scenePos())
        self._handle_band_click(float(_vp.x()), float(_vp.y()))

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
