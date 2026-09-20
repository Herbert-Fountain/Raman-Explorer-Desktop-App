"""targeting_gating.py — TargetingWindow.GatingMixin: Cell gating: region/include/exclude polygons, blank spots, sticky-exclusion + spatial-gate recompute, groups.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.targeting.targeting_common import (
    _logger,
    _exclusions_log_path,
    _exclusion_log_user,
    _exclusion_log_now,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


#: The ``qt_worker`` group the Remove Debris pass runs under. One name for the two sides of it: the
#: dispatch in :meth:`GatingMixin._on_remove_debris` and the cancel in
#: :meth:`GatingMixin.cancel_debris_run`, which the active-well swap calls. A second spelling of it in
#: either place would be a cancel that silently stops nothing.
_DEBRIS_GROUP = "debris_filter"


def _audit_action(action, cell):
    """``action``, suffixed ``_but_gated`` when ``cell`` came out of the recompute STILL excluded.

    One helper for every route that WITHDRAWS an exclusion, because each of them writes a row into
    exclusions_log.csv and a row that says "restored" for a cell a region or include polygon still keeps
    out contradicts itself. The three debris routes disagreed three ways on one scene (a region polygon
    over the freed cell), measured through the real handlers: the gate recompute's own re-derivation
    wrote `restored_debris_rederived` beside `{'excluded': True, 'excl_reason': 'region'}`,
    `_on_restore_debris` wrote a bare `restored_debris` because it audited BEFORE its own recompute and
    so could never see the gate, and only the click suffixed. The base still names the route — which
    verdict was withdrawn, and by what — while the suffix is the fact about the cell.
    """
    return f"{action}_but_gated" if action.startswith("restored") and cell.get("excluded") else action


def _audit_rows(cells, action):
    """``{row action: the cells that get it}`` for a withdrawal covering many cells.

    One entry per distinct action, because :func:`_audit_action` suffixes a cell that a gate polygon
    still keeps out and leaves the rest alone — and one entry is one ``_append_exclusion_logs`` call,
    which is one open of the log instead of one per cell.
    """
    rows: dict = {}
    for cell in cells:
        rows.setdefault(_audit_action(action, cell), []).append(cell)
    return rows


class GatingMixin(_Base):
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
        from raman.imaging import fl_channels as _flcg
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
        # A debris exclusion is RE-DERIVED here, from the cell's own stored metrics and policy, instead
        # of cleared. The `else` branch below pops excl_reason for any reason it does not know, so
        # without this a debris exclusion would evaporate on the operator's next click — a cell
        # silently back in the point list and in every statistic. Re-derived rather than merely
        # preserved: the exclusion stands only while the rule, run on the recorded evidence, still
        # says debris. A record it no longer supports is freed (and audited); one it cannot read is
        # kept and reported. A scale change alone moves nothing: metrics and thresholds are both pixels.
        from raman.imaging import debris_exclusion as _dbx
        _decide = getattr(self, "_debris_decide", None)
        if _decide is None:
            from raman.imaging import debris_filter as _dbf   # the rule; injected in tests
            _decide = _dbf.is_debris
        _dbg_stuck = 0
        _dbg_freed = []
        for c in cells:
            reason = c.get("excl_reason")
            if reason == "manual":
                continue          # a manual click-exclude always wins + persists
            if reason == _dbx.REASON:
                _still = _dbx.redecide(c, _decide)
                if _still is None:
                    _dbg_stuck += 1
                    continue          # cannot be recomputed: keep it, and say so below
                if _still:
                    continue          # still debris -> the exclusion is sticky, like no_nucleus
                _dbx.clear(c)         # no longer debris -> free it, records and all
                _dbg_freed.append(c)
                reason = None         # ...then let the region/include gates have their say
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
        # The rule withdrew its verdict: audited like any re-inclusion, and in one open per row action —
        # a gate change over a whole slide can free thousands at once, and the per-row helper re-reads
        # the whole log to check its header.
        for _act, _cs in _audit_rows(_dbg_freed, "restored_debris_rederived").items():
            self._append_exclusion_logs(_cs, _act)
        if _dbg_stuck:
            self._log(f"{_dbg_stuck} debris exclusion(s) could not be re-derived (no stored metrics "
                      f"or an unreadable policy) and were kept as they are. Press Restore Debris "
                      f"Exclusions and run the rule again to refresh them.", color="orange")

    def _fl_cid_to_name(self):
        """``{cid: current display name}`` for all three color slots: a present color's typed stain
        name (fl_slots.cid_to_name), else its slot label. The id->name map that keeps export target
        names name-based on top of cid-keyed storage; a rename changes the name, never the key, so
        gates and readouts are not orphaned."""
        from raman.imaging import fl_slots as _fls
        out = {s.cid: s.label for s in _fls.SLOTS}
        out.update(_fls.cid_to_name(self._state.get("fl") or {}))
        return out

    def _fl_label_to_name(self, label):
        """Translate a resolve_gates ``'{cid}:{group}'`` label to ``'{name}:{group}'`` for the
        human-facing export tag / filename. Call ONLY after cap_gate_targets/gate_rank_direction
        (which re-parse the cid out of the label) — never before, or their id lookups break."""
        _c, _sep, _grp = str(label).partition(":")
        return f"{self._fl_cid_to_name().get(_c, _c)}{_sep}{_grp}"

    def _open_gate_dialog(self, cid):
        """Histogram + one draggable threshold splitting a color's per-cell readouts into two named
        groups (e.g. negative/positive), each with exclude/target. ``cid`` is the color's fixed slot id
        ("0" Blue, "1" Green, "2" Red; an int is accepted and canonicalised).

        On OK it writes ONLY this color's gate (``fl['gates'][cid]``) — other colors' gates are
        untouched — keeps any per-group ``limit`` (top-N cap) already set on this color in Explore,
        marks the session dirty (a nested write the AppState hook cannot see) and makes this color the
        gate used for WITec targeting (``_set_gate_channel(cid, by_operator=True)``). The continuous
        readout ``cell['fl'][cid]`` is never modified — gating derives labels."""
        from qtpy.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget, QLineEdit as _QLE
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        import numpy as _np
        import pyqtgraph as _pg_setup
        from qtpy.QtWidgets import (QDialog, QDialogButtonBox,
                                    QCheckBox as _QCB)
        from raman.app import dialogs as _dialogs
        _cid = _flc.cid(cid)
        fl = self._state.get("fl")
        if not isinstance(fl, dict):
            return
        ch_name = _fls.channel_label(fl, _cid)
        cells = self._state.get("mosaic_cells") or []
        vals = [c["fl"][_cid] for c in cells
                if c.get("fl") and c["fl"].get(_cid) is not None
                and c["fl"][_cid] == c["fl"][_cid]]   # drop NaN
        if not vals:
            self._log(f"Compute readouts for {ch_name} first.", color="red")
            return
        varr = _np.asarray(vals, dtype=float)
        prev = (fl.get("gates") or {}).get(_cid)
        dlg = QDialog(self._central)
        dlg.setWindowTitle(f"Gate channel: {ch_name}")
        dlg.resize(540, 460)
        _dialogs.style_dialog(dlg, self)     # shared themed look + capture-hiding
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

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec_() != QDialog.DialogCode.Accepted:
            return
        groups = [{"name": g0["name"].text().strip() or "negative",
                   "exclude": g0["exclude"].isChecked(),
                   "target": g0["target"].isChecked()},
                  {"name": g1["name"].text().strip() or "positive",
                   "exclude": g1["exclude"].isChecked(),
                   "target": g1["target"].isChecked()}]
        # This dialog has no top-N field, so a per-group cap set on this color in Explore must survive
        # the OK — dropping it would silently export every cell of that group instead of the top N.
        for _k, _prev_grp in enumerate((prev or {}).get("groups") or []):
            if _k < len(groups) and _prev_grp.get("limit") is not None:
                groups[_k]["limit"] = _prev_grp.get("limit")
        fl.setdefault("gates", {})[_cid] = {
            "thresholds": [float(line.value())], "groups": groups}
        self._mark_dirty()                            # nested fl['gates'] write — the hook can't see it
        _excl = [g["name"] for g in groups if g["exclude"]]
        _tgt = [g["name"] for g in groups if g["target"]]
        self._log(f"Gate {ch_name}: threshold {line.value():.1f}; "
             f"exclude={_excl or 'none'}, target={_tgt or 'none'}.")
        self._set_gate_channel(_cid, by_operator=True)

    def _set_gate_channel(self, cid, *, by_operator=True):
        """Choose which ONE color's gate selects the cells for WITec targeting (``None`` = no
        fluorescence gate). Other colors' gates stay stored but never select or exclude cells.

        ``by_operator=True`` (the Gate dialog's OK, the "Gate used for targeting" dropdown): a change
        marks the session dirty and is logged. ``by_operator=False``: a programmatic sync, silent. A
        color with no usable gate (none, an empty config, or not a color slot) is refused (logged) — the
        choice must always name a gate that fl_slots.gates_for_targeting will actually apply."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl")
        if not isinstance(fl, dict):
            return
        new = None if cid is None else str(cid)
        if new is not None and (new not in _fls.SLOT_BY_CID or not (fl.get("gates") or {}).get(new)):
            self._log(f"{_fls.channel_label(fl, new)} has no gate yet — set one with its Gate button "
                      f"first.", color="orange")
            self._refresh_export_preview()
            return
        old = fl.get("gate_channel")
        fl["gate_channel"] = new
        if by_operator and new != old:
            self._mark_dirty()
            if new is None:
                self._log("WITec targeting now uses no fluorescence gate — all eligible cells will be "
                          "targeted.", color="orange")
            else:
                self._log(f"WITec targeting now uses the {_fls.channel_label(fl, new)} gate.")
        self._refresh_export_preview()

    def _refresh_gate_channel_combo(self):
        """Re-list "Gate used for targeting": "No Fluorescence Gate" plus each color that HAS a usable
        gate (e.g. "Green (LaminB1)", fl_slots.channel_label), selecting ``gate_channel``. Signals
        blocked — a refresh is never an operator choice. A ``gate_channel`` whose gate no longer exists
        shows as "No Fluorescence Gate" (the export applies no gate then, and the preview says so in
        orange)."""
        from raman.imaging import fl_slots as _fls
        combo = getattr(self, "_gate_channel_combo", None)
        if combo is None:
            return
        fl = self._state.get("fl") or {}
        gates = fl.get("gates") or {}
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem("No Fluorescence Gate", None)
            for s in _fls.SLOTS:
                if gates.get(s.cid):                  # an empty config is not a gate (gates_for_targeting)
                    combo.addItem(_fls.channel_label(fl, s.cid), s.cid)
            gc = fl.get("gate_channel")
            idx = combo.findData(gc) if gc is not None else 0
            combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            combo.blockSignals(False)

    def _on_gate_channel_combo_changed(self, *_):
        """The operator picked a gate in "Gate used for targeting"."""
        self._set_gate_channel(self._gate_channel_combo.currentData(), by_operator=True)

    def _ensure_exclusion_log(self, path):
        """Make `path` exist with the current header. If it holds an older, narrower
        header (a session saved before these columns existed), migrate it in place
        (schema + migration live in exclusion_log.py) so the file never goes ragged."""
        from raman.core import exclusion_log as _elog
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
        an older narrower log.

        One row, written by :meth:`_append_exclusion_logs` so there is one row format and not two."""
        self._append_exclusion_logs([cell], action)

    def _append_exclusion_logs(self, cells, action):
        """Append one row per cell in ``cells``, all under ONE open of exclusions_log.csv.

        The same row, in the same order, in the same append-only file as :meth:`_append_exclusion_log`
        — this is that method for a decision that covers many cells at once, and that one now writes its
        single row through here.

        It exists because the header check is not free: :meth:`_ensure_exclusion_log` re-READS the whole
        log to compare its header, so a row-at-a-time bulk write is quadratic in the log's length.
        Measured through this helper: 500 rows 1.7 s, 1,000 4.1 s, 2,000 8.9 s, 3,000 14.6 s. The real
        slide is ~10,976 detections of which ~28% are judged debris in the published validation (101 of
        366), so one Remove Debris press is ~3,000 rows — and the log is append-only, so it goes on
        growing across presses and slides and the next press is slower again.
        """
        import os as _osx, csv as _csvx
        cells = list(cells or [])
        if not cells:
            return                       # nothing to record: do not even touch the file
        try:
            path = _exclusions_log_path()
            _osx.makedirs(_osx.path.dirname(path) or ".", exist_ok=True)
            self._ensure_exclusion_log(path)          # ONCE for the batch, not once per row
            _measured = self._state.get("measured_ids") or set()
            with open(path, "a", newline="", encoding="utf-8") as _f:
                _writer = _csvx.writer(_f)
                for cell in cells:
                    # Timestamp and user per row, exactly as the single-row path wrote them, so the bytes
                    # of a bulk row and of a click's row are the same bytes.
                    _meas = bool(cell.get("id") in _measured)
                    _writer.writerow([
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
        # The click WITHDRAWS every exclusion nothing re-derives from a polygon: its own "manual",
        # "debris" (spec §3.3: "reversible by the existing click-restore") and "no_nucleus". For each of
        # those, clearing the reason IS the restore, because the recompute below keeps such an exclusion
        # only while the reason is written on the cell (debris_exclusion._STICKY_REASONS). Without an arm
        # of its own a reason fell through to the `else` and was RELABELLED "manual", which
        #   * logged "excluded" for a cell that was already excluded — a row for a decision nobody made;
        #   * made the exclusion permanent, because "manual" is preserved unconditionally by the
        #     recompute: the re-admission its docstring promises a "no_nucleus" cell that later gains a
        #     nucleus was voided by one stray click, dropping a real cell out of acquisition and out of
        #     every statistic for good;
        #   * left "debris"'s debris_metrics/debris_policy stranded on a cell no longer under them, so
        #     Restore Debris Exclusions could not free it (restore() looks for the reason) and anything
        #     reading those records later — an export, a per-well "Debris removed" count — reported a
        #     judgement that had been withdrawn.
        # A "region"/"outside_include" exclusion is deliberately NOT clicked away: the recompute below
        # re-derives it from the polygon, so clearing it here would only flicker.
        from raman.imaging import debris_exclusion as _dbx
        _reason = target.get("excl_reason")
        if _reason == _dbx.REASON:
            _dbx.clear(target)       # the stored verdict goes with the exclusion, as everywhere else
            action = "restored_debris"
        elif _reason == "manual":
            target["excluded"] = False
            target.pop("excl_reason", None)
            action = "restored"
        elif _reason == "no_nucleus":
            target["excluded"] = False
            target.pop("excl_reason", None)
            action = "restored_no_nucleus"   # the same row the recompute writes when a nucleus frees one
        else:
            target["excluded"] = True
            target["excl_reason"] = "manual"
            action = "excluded"
        self._mark_dirty()                            # a cell was actually excluded / restored
        # A restore may leave the cell still gated out by a region/include
        # polygon — recompute so composition stays correct.
        self._recompute_spatial_gates()
        # Keep the audit trail truthful: if a "restore" left the cell still gated
        # out (region/include polygon), don't claim it was fully restored. Suffixed rather than
        # replaced so the debris arm keeps saying which verdict it withdrew
        # ("restored_debris_but_gated"), while the manual arm's row is the same string it always was.
        # Through the shared helper, because the other two withdrawal routes owe the same row.
        action = _audit_action(action, target)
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

    def _on_remove_debris(self):
        """Run the debris rule over this image's cells and exclude what it flags — off the UI thread.

        The metrics are per-object and fit a quadratic background surface around each one, so on a
        9,000-cell slide this is seconds of numpy. Dispatched through ``qt_worker.run_task`` with a
        group, exactly as the shape-clustering panel does, so a second press supersedes the first
        rather than racing it.

        WHAT STAYS ON THE MAIN THREAD, and why it is not a style choice: everything fluorescence.
        ``_on_compute_readouts`` is main-thread ON PURPOSE — "a background-threaded version hard-
        crashed the app: numpy + matplotlib.path + scipy running on a Qt worker thread isn't reliably
        safe and can segfault (no catchable error)". So the worker reads the bright-field array and
        the stored outlines only, never a readout, never ``_ensure_blank_labels``, never a widget.
        Marking, auditing and repainting all happen in ``_done``.

        A verdict is keyed by cell id, and a re-segmentation renumbers every cell from 1, so ``_done``
        first checks that the cells are the ones the worker was given. If the operator re-segmented,
        edited a cell or loaded another image while it ran, nothing is marked and the log says why:
        applying the verdicts then would exclude whichever real cells now carry those ids.

        The SCALE goes into the stored record, though no verdict depends on it: the thresholds are in
        pixels on purpose, and ``um_per_px`` is what tells a later reader which scale the µm
        equivalents beside the decision were shown at. Only this thread knows it.

        FEEDBACK AND CANCELLATION, which are one problem. A whole-slide pass is 73 s of numpy. The
        group supersedes a second press, but ``Task.cancel()`` only sets a flag — the daemon thread
        runs to the end unless the work reads it, so N presses were N concurrent runs, each holding
        its own snapshot, mask cache and per-object transients, all but the last with their callbacks
        suppressed, and the survivor could be starved for as long as the losers took. So: the driver
        is handed the task's own flag and stops at the next detection, and the run reports itself
        through this window's busy indicator (the session load drives it from a worker task the same
        way) — app-modal, so it both shows the run and keeps the second press from happening. The
        indicator is dismissed on every way out, including the error path.
        """
        import copy as _copy
        from raman.core import qt_worker as _qw
        from raman.imaging.image_scale import measurement_scale as _ms_debris
        cells = self._state.get("mosaic_cells") or []
        bf = self._state.get("bf_img")
        if not cells or bf is None:
            self._log("Remove debris: load the bright field and segment the cells first.", color="red")
            return
        # Read on the GUI thread, before the worker starts — a widget must never be touched off it.
        snapshot = [{"id": c.get("id"), "x": c.get("x"), "y": c.get("y"),
                     "area_px": c.get("area_px"), "outline": c.get("outline")} for c in cells]
        shapes = _copy.deepcopy(dict(self._state.get("slide_region_wells") or {}))
        # The scale in force now, read the same way every other measurement in this window reads it
        # (the landmark fit if there is one, else the image's own). None until something supplies one,
        # and the record then says so rather than quoting a scale nothing measured.
        _umpp = _ms_debris(self._state)[0]
        umpp = float(_umpp) if _umpp else None

        def _identity(cs):
            return [(c.get("id"), c.get("x"), c.get("y"), c.get("area_px")) for c in cs]
        judged = _identity(snapshot)
        # The WELL these verdicts belong to, captured NOW — the second layer, copied verbatim in shape
        # from _apply_segmentation_result (targeting_segmentation.py). Cancelling the run on a swap is
        # the predictable behaviour; this stamp is the guarantee, because it holds for ANY route that
        # re-points the active well while the pass is in flight, including routes added later, and does
        # not depend on that route knowing to call cancel_debris_run. None when no experiment is open
        # (the historical single-session app), which makes the check below inert.
        for_well = self._state.get("active_well_id")

        def _compute(task):
            # REQUIRED positional, not `task=None`: qt_worker._call_fn hands the handle over only to a
            # work function that declares one, and leaves a parameter that has a default at its
            # default. Written `task=None` (as it was until 2026-09-20) this whole run got no handle in
            # the app — a `progress` sink of None, so the app-modal indicator stayed blank through 73 s,
            # and a `cancelled` probe that was constantly False, so a superseded or swap-quiesced pass
            # ran to the end anyway instead of stopping at its next detection. Still tolerant of a None
            # handle, which is what the unit-test doubles pass.
            from raman.imaging import debris_filter as _dbf     # the rule; heavy, imported here
            return _dbf.classify_cells(snapshot, bf, shapes=shapes, um_per_px=umpp,
                                       progress=(task.report if task is not None else None),
                                       cancelled=(lambda: task is not None and task.cancelled))

        def _apply(res):
            from raman.imaging import debris_exclusion as _dbx
            if res.get("cancelled"):
                # The driver withholds the verdicts of a partial pass, so there is nothing to apply and
                # nothing to claim: "Excluded 0 of N object(s) as debris" would read as a complete pass
                # that found nothing. A FAIL-SAFE, not a branch the app reaches today: the only thing
                # that makes the driver stop is this task's own flag, and qt_worker delivers no terminal
                # callback for a task whose flag is set — so a superseded press, and the well swap's
                # quiesce, are both silent here. It stays because the cost of being wrong about that is
                # a half-judged image reported as a finished one.
                self._log("Remove debris: the run was cancelled before it had judged every object; "
                          "nothing was excluded.", color="orange")
                return
            # Layer 2: these verdicts name one well's objects, so they are applied to that well or to
            # nowhere. Reached whenever the active well moved without this run being cancelled — a
            # route that never calls cancel_debris_run, or a cancel that raised and was swallowed by
            # the swap's defensive except. (A cancel that lands LATE is already covered: qt_worker
            # reads the flag when it DELIVERS, so the callback is suppressed even if the numpy had
            # already finished.) The check BELOW cannot stand in for it:
            # it compares (id, x, y, area_px), a fact about a re-segmentation or a cell edit, and
            # nothing makes two WELLS' objects differ in those four numbers.
            active = self._state.get("active_well_id")
            if for_well and active and for_well != active:
                self._log(f"Remove debris: discarded the verdicts computed for well {for_well} — "
                          f"well {active} is open now. Nothing was excluded; press Remove Debris "
                          f"again on {active} if you want them.", color="orange")
                _logger.warning("dropped stale debris verdicts: computed for %s, active is %s",
                                for_well, active)
                return
            current = self._state.get("mosaic_cells") or []
            if _identity(current) != judged:
                self._log("Remove debris: the cells changed while the rule was running (a new "
                          "segmentation, a cell edit or another image), so its verdicts no longer "
                          "name the same cells. Nothing was excluded; press Remove Debris again.",
                          color="orange")
                return
            marked = _dbx.mark(current, res["verdicts"], policy=res["policy"])
            # Audited like every manual click, but in ONE open: ~28% of the real slide's ~10,976
            # detections are judged debris in the published validation, and the per-row helper re-reads
            # the whole log to check its header (14.6 s for 3,000 rows, measured).
            self._append_exclusion_logs(marked, "excluded_debris")
            if marked:
                self._mark_dirty()                                 # the saved cell set changed
            self._invalidate_sample_pts_cache()
            self._recompute_spatial_gates()
            self._show_mosaic_cells()
            # The same propagation the manual exclude-toggle and the nucleus-edit resync do, for the
            # same reason: an excluded cell's Raman leaves the point list and every statistic, so the
            # caches that DRAW those dots and the tally that COUNTS them have to be rebuilt. Null both
            # point caches — acquired_points_disp is written unconditionally and returned verbatim on
            # every later call, and nucleus_point_disp shadows the filtered fallback — or the removed
            # object's dots stay painted. _rerender_coverage never touches _lbl_cov_counts, so without
            # _refresh_cov_counts "Measured: n / N targets / Remaining" keeps counting it.
            self._state["acquired_points_disp"] = None
            self._state["nucleus_point_disp"] = None
            self._refresh_nucleus_points()
            self._rerender_coverage()
            self._refresh_cov_counts()
            self._apply_layer_display()
            pol = res["policy"]
            # The darkness clause is DROPPED when nothing could be judged on darkness at all. The arm is
            # validated only inside fitted wells behind its wall margin, so with no well circle recorded
            # there is no wall to measure from, every comparison against NaN is False and the rule is a
            # pure minimum-area filter — and spec §3.3 puts this group under Segment Cells generally, so
            # that is the ordinary coverslip well and not a corner case. Quoting "darkness 0.7" there
            # names a test that was not applied.
            _blind = int(res.get("unjudged_dark") or 0)
            _dark = "" if _blind >= len(current) else f", darkness {pol.get('dark_p05')}"
            self._log(f"Excluded {len(marked)} of {len(current)} "
                      f"object(s) as debris (rule {pol.get('rule')}, minimum area "
                      f"{pol.get('min_area_px')} px²{_dark}, validated at "
                      f"{pol.get('validated_um_per_px')} µm/px). Their Raman is dropped from the "
                      f"point list and from every statistic; press Restore Debris Exclusions to undo.")
            if _blind:
                self._log(f"{_blind} of {len(current)} object(s) could not be judged on darkness — no "
                          f"fitted well wall to measure from, or no background could be fitted around "
                          f"them. Only the minimum-area arm acted on those"
                          f"{', which here is the whole rule' if _blind >= len(current) else ''}. "
                          f"Detect the well circles and run it again to bring the darkness arm in.",
                          color="orange")
            # A refused detection was not judged on its darkness at all, so the count above is a pass
            # over fewer objects than the image holds. Say so: "Excluded 1 of 2" reads as a complete
            # pass, and an operator who is not told will take an unmeasured wall mark for a kept cell.
            _refused = list(res.get("refused") or ())
            if _refused:
                self._log(f"{len(_refused)} object(s) were too large to measure safely (over "
                          f"{pol.get('max_window_px')} window px or {pol.get('max_object_px')} object "
                          f"px — one detection that follows a scratch or a wall mark across a well can "
                          f"cost gigabytes on its own). Their darkness is unmeasured, so only the "
                          f"minimum-area arm judged them: "
                          f"{', '.join(str(r.get('id')) for r in _refused[:10])}"
                          f"{' …' if len(_refused) > 10 else ''}.", color="orange")

        def _done(res):
            """Apply the verdicts, then dismiss the busy indicator — in that order, and whichever way
            ``_apply`` returns.

            It used to be dismissed FIRST, and the app then froze with nothing on screen saying why:
            everything after it is real work on the operator's slide (marking, one audit row per cell,
            the repaint and the coverage tally), and on ~10,976 detections with ~28% judged debris that
            was ~3,000 audit rows through a helper whose cost is quadratic in the log's length. The
            indicator is app-modal, which is also what keeps a second press from starting a second 73 s
            run while this one finishes, so it belongs up for the whole of it."""
            try:
                _apply(res)
            finally:
                self._hide_loading()

        def _err(exc):
            self._hide_loading()
            self._log(f"The debris rule could not be run: {exc}", color="red")
            _logger.warning("debris classification failed", exc_info=exc)

        self._show_loading(f"Finding debris in {len(snapshot)} object(s) …")
        _qw.run_task(_compute, on_done=_done, on_error=_err,
                     on_progress=lambda frac: self._set_load_progress(100.0 * float(frac)),
                     group=_DEBRIS_GROUP, name="debris_filter")

    def cancel_debris_run(self):
        """Stop an in-flight Remove Debris pass and dismiss its indicator. Called by the active-well
        swap (``WellSwapDriver.quiesce_workers``); idempotent, and a no-op when nothing is running.

        WHY THE SWAP STOPS THIS RUN AT ALL. ``_apply`` above excludes cells in the ACTIVE well's own
        ``mosaic_cells``, writes one audit row per cell and marks the session dirty, and an excluded
        cell's Raman leaves the point list and every statistic, so verdicts that name a well the
        operator has left are a silent data change. ``_apply``'s own "did the cells change?" check is
        not the guard for that: it compares ``(id, x, y, area_px)``, which is a fact about a
        re-segmentation or a cell edit, and nothing makes two WELLS' objects differ in those four
        numbers. ``_apply``'s ``for_well`` stamp is the second layer, for the routes this cancel does
        not cover.

        WHICH ROUTES ACTUALLY REACH A SWAP MID-RUN — CORRECTED 2026-09-20. This docstring first said "a
        whole-slide pass is 73 s, so the operator can click another well while one runs", and that is
        measurably false for as long as the run's own indicator is up: ``_show_loading`` puts up
        ``dialogs.Busy(..., modal=True)``, which is an ApplicationModal dialog. MEASURED over the real
        ``Busy`` on the offscreen platform (probes kept at ``scratchpad/modal_probe{,2,3}.py``): a
        window-level click — the path a platform mouse event takes — reaches the other window's button
        0 times while that dialog is up and 1 time once it closes, and the same holds when the dialog
        carries the capture harness's ``WA_DontShowOnScreen``. The MEASURED A1→A3 segmentation race
        (2026-07-27) does not transfer, because that progress dialog is explicitly
        ``setWindowModality(NonModal)`` (``targeting_segmentation.py``). The routes that do reach a
        swap mid-run, and that the tests exercise, are:

        * **programmatic activation**, which the same probe shows is NOT blocked: ``btn.click()``
          invokes the handler with the app-modal dialog up, and that is how ``gui_flows`` drives every
          button and how ``scripts/bench_swap.py`` calls ``swap_active`` directly;
        * **no indicator at all** — ``_show_loading`` is documented best-effort ("if the indicator
          can't be created, the load still proceeds"), and with no dialog there is no modal block;
        * **defence in depth / anti-drift** — ``Busy(modal=False)`` is a supported option one argument
          away, and the worker-quiesce guard test requires every worker group to be either quiesced
          here or classified documented-safe, which this one cannot honestly be.

        WHY THIS IS A METHOD AND NOT A BARE ``cancel_group``, which is the half that is easy to lose:
        ``_done`` is the ONLY place the busy indicator is dismissed, and ``qt_worker`` delivers no
        terminal callback for a cancelled task. A bare cancel would therefore leave the app-modal
        "Finding debris in N object(s) …" dialog on screen with nothing left to close it, and the
        operator could not use the window they had just swapped into — the same shape of stranding
        ``ExploreWindow.cancel_build`` exists for. So the indicator is dismissed here. The numpy driver
        reads the task's own flag and stops at its next detection; the verdicts of a run stopped this
        way are never applied anywhere, so pressing Remove Debris again is a clean, complete pass.

        AND WHY THAT DISMISSAL IS CONDITIONAL — CORRECTED 2026-09-20; it was unconditional when this
        shipped, and that was a bug of its own. ``_show_loading``/``_hide_loading`` are not this run's
        private indicator: they share the ONE ``dialogs.Busy`` the whole Targeting window owns (a single
        cached ``self._busy``, and ``Busy.close`` is reset + close + deleteLater). Two async workers hold
        that same indicator across their run and are deliberately NOT quiesced by the swap, because
        cancelling them would strand worse state — the ``bf-load`` decode of a possibly multi-GB image
        and the ``fl-load`` decode, both classified documented-safe in
        ``test_well_swap._UNGROUPED_CLASSIFICATION`` — and nothing refuses a swap while either runs
        (``_open_well`` refuses only for ``_segmentation_running()``). So on exactly the routes listed
        above, a swap with NO debris run in flight was destroying a decode's dialog mid-read, with
        nothing left to re-show it and the app-modal block it was providing for the rest of the decode
        gone with it. That is the "window working with its indicator gone" failure this feature already
        shipped once (984c501). ``cancel_group`` therefore reports WHAT it cancelled, and the indicator
        is dismissed only when a debris task really was in flight — the one case where this method is
        the owner of what is on screen."""
        from raman.core import qt_worker as _qw
        if _qw.cancel_group(_DEBRIS_GROUP) is not None:
            self._hide_loading()

    def _on_restore_debris(self):
        """Undo every debris exclusion, audited. Other reasons are untouched: a manual click and a
        gate polygon are different decisions and Restore All is about this rule."""
        from raman.imaging import debris_exclusion as _dbx
        freed = _dbx.restore(self._state.get("mosaic_cells") or [])
        if freed:
            self._mark_dirty()
        self._invalidate_sample_pts_cache()
        self._recompute_spatial_gates()      # a freed cell may still be gated out by a polygon
        # Audited AFTER the recompute, so a cell a region/include polygon still keeps out gets the
        # `_but_gated` row the click has always written. Auditing first — which is what this did — meant
        # the gate had not been applied yet and every row read as a clean restore, whatever followed.
        for _act, _cs in _audit_rows(freed, "restored_debris").items():
            self._append_exclusion_logs(_cs, _act)
        self._show_mosaic_cells()
        # A freed cell's Raman re-ENTERS the point list and every statistic, which needs the same
        # propagation as removing it: both point caches nulled (acquired_points_disp is returned
        # verbatim once written, nucleus_point_disp shadows the filtered fallback) and the coverage
        # tally refreshed, which _rerender_coverage does not do. See _on_remove_debris and
        # _toggle_cell_exclusion, which do exactly this.
        self._state["acquired_points_disp"] = None
        self._state["nucleus_point_disp"] = None
        self._refresh_nucleus_points()
        self._rerender_coverage()
        self._refresh_cov_counts()
        self._apply_layer_display()
        self._log(f"Restored {len(freed)} debris exclusion(s).")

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

    def _rebuild_fl_rows(self):
        """Refresh every color row from its channel record. Nothing is destroyed or recreated — the
        rows are built once with the panel — so a stain name typed in one row, or its readout mode,
        survives a load, replace or remove in another row."""
        from raman.imaging import fl_slots as _fls
        for _slot in _fls.SLOTS:
            self._refresh_fl_row(_slot.cid)

    def _on_fl_name_edited(self, cid, text):
        """A keystroke in color ``cid``'s stain-name field: store it on THAT color's record (the name
        export labels, the Gate dialog and Explore read) and mark the session dirty — a nested write the
        AppState hook cannot see. Stored as typed; display_name() strips it.

        Then refresh the readouts indicator, which re-lists the two dropdowns that label colors with the
        stain name ("Fluorescence channel", "Gate used for targeting" — fl_slots.channel_label), so they
        never show the old name. The export preview's Gate line relabels at its next refresh (it re-plans
        the export, too expensive per keystroke)."""
        from raman.imaging import fl_slots as _fls
        ch = _fls.channel(self._state.get("fl") or {}, cid)
        if ch is None:
            return
        ch["name"] = str(text)
        self._mark_dirty()
        self._refresh_readouts_indicator()

    def _on_fl_mode_changed(self, cid):
        """Color ``cid``'s readout mode changed (Intensity / Object): store it on that color's record — it
        decides whether Compute Per-Cell Readouts measures the color — and mark the session dirty.

        Then refresh the readouts indicator and the export preview: an Object-mode color's readouts are no
        longer kept current, so neither may go on showing them as a ✓ or gating on them without a warning
        until something else happens to refresh them."""
        from raman.imaging import fl_slots as _fls
        ch = _fls.channel(self._state.get("fl") or {}, cid)
        w = (getattr(self, "_fl_row_widgets", None) or {}).get(cid)
        if ch is None or w is None:
            return
        ch["mode"] = w["mode"].currentData() or "intensity"
        self._mark_dirty()
        self._refresh_readouts_indicator()
        self._refresh_export_preview()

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
        self._mark_dirty()                            # nested region_polys.append
        self._recompute_spatial_gates()
        self._redraw_region_polys()
        self._show_mosaic_cells()
        self._append_region_log("exclude_region_added", verts)
        _n = sum(1 for c in (self._state.get("mosaic_cells") or [])
                 if c.get("excluded"))
        self._log(f"Exclude region added ({len(verts)} pts). "
             f"{len(self._state['region_polys'])} exclude polygon(s); "
             f"{_n} cell(s) excluded total.")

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
        self._mark_dirty()                            # nested include_polys.append
        self._recompute_spatial_gates()
        self._redraw_include_polys()
        self._show_mosaic_cells()
        self._append_region_log("include_region_added", verts)
        _n_in = sum(1 for c in (self._state.get("mosaic_cells") or [])
                    if not c.get("excluded"))
        self._log(f"Include region added ({len(verts)} pts). "
             f"{len(self._state['include_polys'])} include polygon(s); "
             f"only {_n_in} in-scope cell(s) will be targeted.")

    def _update_blank_count_label(self):
        try:
            n = int(self._blank_spin.value())
        except Exception:
            n = 0
        self._lbl_blank_count.setText(
            f"blanks: {len(self._state.get('blank_px') or [])} / {n}")
        # Blank count feeds the export preview's "Blanks placed" + total; keep it
        # in sync (this is the common hook every blank mutator already calls).
        try:
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

    def _place_or_remove_blank(self, x, y):
        """Click an empty spot -> place a blank (rejected on a cell, capped at
        the Blanks count); click near an existing blank -> remove it."""
        self._mark_dirty()                            # placing/removing a blank is a saved change
        bpx = self._state.setdefault("blank_px", [])
        try:
            vps = float(self._plot.plotItem.vb.viewPixelSize()[0])
        except Exception:
            vps = 1.0
        thr = max(8.0, 12.0 * vps)               # zoom-aware click tolerance
        for i, (bx, by) in enumerate(bpx):
            if (bx - x) ** 2 + (by - y) ** 2 <= thr * thr:
                bpx.pop(i)
                from raman.core import blank_ids as _bid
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
        from raman.core import blank_ids as _bid
        _nids, _nseq = _bid.add_one(self._state.get("blank_ids") or [],
                                    int(self._state.get("blank_seq", 0)))
        self._state["blank_ids"] = _nids; self._state["blank_seq"] = _nseq
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log(f"Blank {len(bpx)}/{n_target} placed.")
        self._warn_if_blank_too_close(x, y)

    def _warn_if_blank_too_close(self, x, y):
        """Warn (never refuse) when a hand-placed blank sits closer to a cell than the
        configured clearance. The on-a-cell test alone accepts a point one pixel outside an
        outline — and half of the one real blank acquisition landed on cells or debris. The
        operator keeps the final say (a crowded field may leave no better spot), but the
        number is stated so the choice is informed."""
        _min_um, _min_px = self._blank_min_clearance()
        if not _min_px:
            # The clearance is CONFIGURED but cannot be applied — say so instead of returning
            # in silence. Silence here is indistinguishable from "checked, and it is fine",
            # which is the worst of the three possible readings. Said once, on the FIRST blank
            # of the set: the missing calibration is a property of the well, not of each spot,
            # so repeating it 15 times would train the operator to skip the log.
            if _min_um > 0 and len(self._state.get("blank_px") or []) <= 1:
                self._log(f"The ≥ {_min_um:.0f} µm blank clearance is NOT enforced on this "
                          f"well: distances need a µm-per-pixel scale, which comes from "
                          f"landmark registration, and none is set yet. Blanks placed now are "
                          f"only checked for not landing inside a cell outline. Register "
                          f"landmarks to have the distance measured.", color="orange")
            return
        try:
            labels = self._ensure_blank_labels()
            if labels is None:
                return
            # LOCAL search bounded by the clearance threshold — never a full-image distance transform.
            # For a single placed point the full transform cost ~4 s and ~666 MB on the operator's
            # full-res mosaic, run on EVERY click, which nearly froze the app each time a blank landed.
            from raman.targeting.targeting import blank_clearance_px_local as _bcpl
            _cl_px = _bcpl(x, y, labels, int(_min_px) + 1)
        except Exception:
            _logger.debug("blank clearance check skipped", exc_info=True)
            return
        if _cl_px < _min_px:
            from raman.imaging.image_scale import measurement_scale as _ms_blank
            _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
            # Same scale _blank_min_clearance used to derive _min_px — they must agree, or the
            # message quotes a distance in different microns from the threshold it just failed.
            _cl_um = _cl_px * float(_ms_blank(self._state)[0]) / float(_fac)
            self._log(f"That blank is only {_cl_um:.1f} µm from the nearest cell "
                      f"(target ≥ {_min_um:.0f} µm) — it may measure cell rather than bare "
                      f"substrate. Kept; move it if you have a clearer spot.", color="orange")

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
        from raman.targeting.targeting import pick_blank_pixels as _pbp
        _min_um, _min_px = self._blank_min_clearance()
        bpx = _pbp(labels, self._blank_roi(labels.shape), n,
                   min_clearance_px=_min_px)
        self._state["blank_px"] = [(float(x), float(y)) for x, y in bpx]
        from raman.core import blank_ids as _bid   # auto-pick REPLACES the set → all-new ids
        _nids, _nseq = _bid.assign_fresh(len(self._state["blank_px"]),
                                         int(self._state.get("blank_seq", 0)))
        self._state["blank_ids"] = _nids; self._state["blank_seq"] = _nseq
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log(f"Auto-picked {len(bpx)} blank spot(s)"
                  + (f", each ≥ {_min_um:.0f} µm from any cell." if _min_px else "."))
        if _min_um > 0 and not _min_px:
            # The configured hard filter was SKIPPED. Without this the only signal was the
            # ABSENCE of the "each ≥ 30 µm" phrase above — an operator cannot notice a missing
            # clause, so the constraint lapsed invisibly on any well with no µm/px scale at all.
            # 5 of the 10 blanks in the one real acquisition landed on cells or debris, which is
            # exactly what this filter is for, so its silent absence has to become a visible one.
            # This now fires far less often: since the SCALE was split from the REGISTRATION, a
            # file carrying its own embedded µm/px (or an objective pick) satisfies the constraint
            # with no landmarks placed, so the message must not tell the operator that landmark
            # registration is the only way out of it — it would send them the long way round.
            self._log(f"…but the ≥ {_min_um:.0f} µm minimum clearance from cells was NOT "
                      f"enforced: it needs a µm-per-pixel scale, and this well has none from any "
                      f"source. These spots avoid cell outlines only. Pick the imaging objective, "
                      f"load an image that carries its own scale, or fit landmarks, then re-run "
                      f"auto-pick — or check each spot by eye before exporting.", color="orange")
        if _min_px and len(bpx) < n:
            # Never silently substitute a closer spot: an under-cleared blank measures cell,
            # not substrate, and the operator can only fix it (widen the ROI, lower the
            # requirement, place by hand) if they are told.
            self._log(f"Only {len(bpx)} of {n} blanks could be placed ≥ {_min_um:.0f} µm from "
                      f"a cell (targeting.blank_min_distance_um). Place the rest by hand in a "
                      f"clear area, or lower the requirement.", color="orange")

    def _blank_min_clearance(self):
        """``(min_um, min_px)`` for a blank's distance to the nearest cell — the configured
        ``targeting.blank_min_distance_um`` converted into the BF-pixel space that ``blank_px``
        and ``labels`` live in. ``min_px`` is None when NO scale is known at all (no landmark fit, no
        embedded file scale, no objective pick), in which case the constraint is simply not applied
        rather than guessed. It asks :func:`image_scale.measurement_scale`, not ``um_per_px``: how far
        a blank sits from a cell is a distance on the image, and a file that carries its own micron
        scale can answer it without any landmarks.

        ``um_per_px`` is µm per OVERVIEW pixel while ``blank_px``/``labels`` are in
        overview*``overview_factor`` pixels, so the factor multiplies in."""
        try:
            _um = float((self._cfg.get("targeting", {}) or {}).get(
                "blank_min_distance_um", 0.0) or 0.0)
        except Exception:
            _um = 0.0
        from raman.imaging.image_scale import measurement_scale as _ms_clear
        _upp = _ms_clear(self._state)[0]
        if _um <= 0 or not _upp:
            return _um, None
        _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        return _um, float(_um) * float(_fac) / float(_upp)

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

    def _clear_region_polys(self):
        self._state["region_polys"] = []
        self._recompute_spatial_gates()
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._redraw_region_polys()
        self._show_mosaic_cells()
        self._append_region_log("exclude_region_cleared", None)
        self._log("Cleared exclude-region polygons (manual + include gates kept).")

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
        self._mark_dirty()
        self._state["blank_px"] = []
        self._state["blank_ids"] = []      # keep blank_seq monotonic (do not reset)
        self._refresh_blank_overlay(); self._update_blank_count_label()
        self._log("Cleared blank spots.")
