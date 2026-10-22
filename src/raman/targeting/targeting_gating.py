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
#: dispatch in :meth:`GatingMixin._on_remove_debris` and the cancel in :meth:`GatingMixin.cancel_debris_run`,
#: which is what the active-well swap calls (it is listed in
#: :attr:`raman.app.well_swap.WellSwapDriver.QUIESCED_GROUPS`, never in ``CANCEL_GROUPS``, because a
#: bare ``cancel_group`` would strand the pass's progress bar). A second spelling of it in either place
#: would be a cancel that silently stops nothing.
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


def _dbf_default_remove_saturated() -> bool:
    """``debris_filter.REMOVE_SATURATED_DEFAULT``, imported where it is used so this module stays
    import-light — the rule itself is heavy and is imported inside the handler for that reason."""
    from raman.imaging.debris_filter import REMOVE_SATURATED_DEFAULT
    return bool(REMOVE_SATURATED_DEFAULT)


def _debris_arm_of(cell) -> str:
    """WHICH arm of the debris rule removed this cell — ``"small"``, ``"dark"``, ``"bright"`` — or ``""``.

    Read off the cell's own stored verdict, which is where ``classify_cells`` now records the label
    ``classify`` had already computed, so the audit writer needs no new argument and cannot disagree with
    the record. Empty for every cell this rule did not remove, and empty for a verdict stored before the
    label was carried: an absent label is "not recorded", which is what a blank column says.
    """
    from raman.imaging.debris_exclusion import REASON as _reason_debris
    if not isinstance(cell, dict) or cell.get("excl_reason") != _reason_debris:
        return ""
    return str((cell.get("debris_metrics") or {}).get("label") or "")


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


def _audit_outside_wells(win, cells, was_out):
    """Audit, and say, what one gate recompute did to the cells OUTSIDE EVERY WELL.

    ``was_out`` is the cells that carried the reason before the recompute. Every cell that gained it is
    written as ``excluded_outside_wells`` and every cell that lost it as ``restored_outside_wells`` —
    suffixed ``_but_gated`` when another gate still keeps it out (:func:`_audit_action`) — in one open
    of the log per action, because the first recompute over a whole-slide segmentation excludes
    thousands at once. Silent when nothing moved, so a recompute triggered by an unrelated click writes
    nothing and says nothing. The line says how many and what to do about one that belongs to a well.
    """
    from raman.session.capture_split import OUTSIDE_WELLS
    was = {id(c) for c in was_out}
    gained = [c for c in cells if c.get("excl_reason") == OUTSIDE_WELLS and id(c) not in was]
    lost = [c for c in was_out if c.get("excl_reason") != OUTSIDE_WELLS]
    if gained:
        win._append_exclusion_logs(gained, "excluded_outside_wells")
    for act, group in _audit_rows(lost, "restored_outside_wells").items():
        win._append_exclusion_logs(group, act)
    back = [c for c in lost if not c.get("excluded")]
    said = []
    if gained:
        n = len(gained)
        said.append(f"{n} cell{'' if n == 1 else 's'} lie{'s' if n == 1 else ''} outside every well "
                    f"and {'is' if n == 1 else 'are'} now excluded: left out of the point list and "
                    f"every analysis, and drawn grey. If one belongs to a well, drag or add a circle "
                    f"over it.")
    if back:
        n = len(back)
        said.append(f"{n} cell{'' if n == 1 else 's'} a well now covers "
                    f"{'is' if n == 1 else 'are'} back in the point list and every analysis.")
    if said:
        win._log(" ".join(said), color="orange" if gained else None)


class GatingMixin(_Base):
    def _recompute_spatial_gates(self):
        """Re-derive each cell's exclusion from the saved gate sources so they
        COMPOSE correctly and are auditable. Precedence: a manual click-exclude
        is preserved; a "no_nucleus" exclusion persists ONLY while the cell still
        has no nucleus (positive nucleus evidence — e.g. a hand-drawn nucleus
        flipping its status off "none" — voids it, so an annotated cell re-enters
        acquisition/analysis); otherwise a cell is excluded if, on a slide with
        wells, its centre is outside every well ("outside_wells"), or it is inside any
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
        # OUTSIDE EVERY WELL. On a slide with wells a cell whose centre is in none of them is on the PDMS
        # between them — debris, not sample — and no exported point could be filed under a well for
        # it. Derived like a gate polygon, from the wells on the image NAMED OR NOT (geometry decides,
        # not naming: window_well_outlines), so a circle added, moved, resized or removed frees or
        # excludes cells here, and both directions are audited below. No wells, no gate: a single image
        # comes through this untouched. Checked BEFORE the polygons, because a cell outside every well
        # is outside the sample whatever else is drawn over it.
        from raman.session.capture_split import OUTSIDE_WELLS as _OUT, outline_index_of_cells as _oic
        from raman.targeting.targeting_slide_regions import window_well_outlines as _wwo
        _outlines = _wwo(self)
        _outside = ({i for i, k in enumerate(_oic(cells, [(o.box, o.shape) for o in _outlines]))
                     if k < 0} if _outlines else set())
        _was_out = [c for c in cells if c.get("excl_reason") == _OUT]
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
        for _i, c in enumerate(cells):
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
            if _i in _outside:
                c["excluded"] = True; c["excl_reason"] = _OUT
            elif cid in region_ids:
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
        _audit_outside_wells(self, cells, _was_out)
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
        Measured through this helper: 500 rows 1.7 s, 1,000 4.1 s, 2,000 8.9 s, 3,000 14.6 s. One Remove
        Debris press over a whole slide writes THOUSANDS of rows, and the log is append-only, so it goes
        on growing across presses and slides and the next press is slower again. The detection count and
        the debris rate those thousands are extrapolated from — and which population each of the two was
        measured on, which is not the same population — are in the notebook entry "Remove Debris, second
        code-quality pass" (2026-09-20).
        """
        import os as _osx, csv as _csvx
        cells = list(cells or [])
        if not cells:
            return                       # nothing to record: do not even touch the file
        try:
            path = _exclusions_log_path(self._state)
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
                        "true" if _meas else "false", _exclusion_log_user(),
                        _debris_arm_of(cell)])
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

    def _debris_pass_running(self):
        """Is a Remove Debris pass of this group still in flight? Read-only — it cancels nothing.

        The question :meth:`_debris_refused` has to ask before it lowers the bar. ``cancel_debris_run``
        asks the same question by CANCELLING and reading the answer, which is exactly what a refusal must
        not do, so the read is its own call. Reconciled against ``Task.is_alive()`` rather than trusting
        the group slot: a task already delivered can still be sitting in ``_GROUPS`` until the main thread
        gets to it, and treating that as "running" would put Herb's stranded bar back for one press."""
        from raman.core import qt_worker as _qw
        task = _qw._current_group_task(_DEBRIS_GROUP)
        if task is None or getattr(task, "cancelled", False):
            return False
        try:
            return bool(task.is_alive())
        except Exception:                       # a test double with no thread: not running
            return False

    def _debris_refused(self, why, *, log=None, color="red", bar_down=None):
        """The ONE exit for a Remove Debris press that ends with NOTHING EXCLUDED: bar down, reason
        beside the button, line in the log.

        Every refusal in :meth:`_on_remove_debris` returns through here, and so do the paths where a
        finished pass has its verdicts discarded, because to the operator all of them are the same event
        — "I pressed it and nothing happened" — and each used to answer in a different place, or not at
        all. Herb's 2026-09-28 report is what this is: he pressed the button on a freshly segmented 40x
        well and watched a progress bar sit at 0 %. The press had been refused (his bright field carries
        no pixel size, so the rule's 450 µm² cutoff cannot be turned into pixels), the handler had raised
        the bar BEFORE it tested the scale, and the refusal returned without lowering it — so the one
        state that means "working" was the state that meant "refused", indefinitely, while the reason sat
        in the status box at the other end of a scrolling column. Measured in the real offscreen window on
        his own saved well: the bar was still up at 0 % sixty seconds after the press, with no worker ever
        started, and a second press's refusal was invisible because the bar it would have raised was
        already up.

        Three things, in one call, so a refusal added later cannot do two of them:

        * ``_set_debris_progress(None)`` — the bar comes DOWN even for the refusals that sit BEFORE it
          goes up, because those return without touching it and so leave a bar an earlier refused press
          stranded. Idempotent: the paths in ``_apply`` have already lowered it. **Unless a pass of this
          group is still RUNNING**, in which case the bar is not this press's to take: a refused second
          press used to blank the first pass's bar, measured in the real window as 1 of 8 samples 120 ms
          apart with the task still in flight, until the running pass's next progress report put it back.
          ``bar_down=True`` overrides the check for the one caller that has just STOPPED the pass that
          owned the bar (:meth:`cancel_debris_run`) and for ``_apply``/``_err``, which own it by
          delivering.
        * ``_set_debris_reason(why)`` — the sentence goes on the group's own line, under the button.
        * ``_log`` — the status box keeps the line it always had, verbatim, because that box is the
          record an operator scrolls back through and the audit that goes with a session.

        ``why`` is the sentence, and the log gets ``"Remove debris: " + why`` unless ``log`` states the
        line in full (the error path, which has always led with "The debris rule"). ``color`` is the log's
        own colour and the line's: red for a refusal, orange for a caution. ``bar_down`` forces the bar
        down (True) or leaves the in-flight check to decide (None, the default)."""
        if bar_down or not self._debris_pass_running():
            self._set_debris_progress(None)
        self._log(log if log is not None else f"Remove debris: {why}", color=color)
        self._set_debris_reason(why, color=color)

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
        Marking, auditing and repainting all happen in ``_apply``.

        A verdict is keyed by cell id, and a re-segmentation renumbers every cell from 1, so ``_apply``
        first checks that the cells are the ones the worker was given. If the operator re-segmented,
        edited a cell or loaded another image while it ran, nothing is marked and the log says why:
        applying the verdicts then would exclude whichever real cells now carry those ids.

        THE SCALE DECIDES THE THRESHOLDS, and this is the only thread that knows it. The rule is stated
        in µm² — remove below 450, and the large-object clause at 2,000 — so
        ``debris_filter.thresholds_for_scale`` converts those at THIS image's pixel size, and the
        verdicts are still judged and stored in pixels. The scale and its provenance go into the record
        beside them, because the same 538 px² is a different physical area under a different scale.

        With NO scale it REFUSES rather than dispatching: the pixel constants were validated on one
        slide at 0.933 µm/px, and applying them to a capture sampled at another density silently changes
        the physical cutoff (about fourfold on the 2026-09-20 culture array). The refusal names the
        control that gives a well slide a scale — the well diameter in millimetres, which the Slide
        Wells panel turns into µm/px through the diameter the detector measured.

        CANCELLATION. A whole-slide pass is 73 s of numpy. The group supersedes a second press, but
        ``Task.cancel()`` only sets a flag — the daemon thread runs to the end unless the work reads
        it, so N presses were N concurrent runs, each holding its own snapshot, mask cache and
        per-object transients, all but the last with their callbacks suppressed, and the survivor
        could be starved for as long as the losers took. So the driver is handed the task's own flag
        and stops at its next detection. The active-well swap cancels the same group, because a
        verdict that lands after the operator has moved to another well is a silent data change.

        NO WIDGET IS BUILT OR TOUCHED HERE, on purpose. The Remove Debris group of spec §3.3 now exists
        (``TargetingWindow._build_remove_debris_section``) and owns both of this pass's surfaces — a
        progress bar and a line for saying why a press did nothing — so the 73 s pass is reported
        through that group's two methods, :meth:`TargetingWindow._set_debris_progress` and
        :meth:`TargetingWindow._set_debris_reason` (the latter always via :meth:`_debris_refused`), and
        through nothing else. Not the window's busy indicator: that is the ONE ``dialogs.Busy`` the whole
        Targeting window shares, an indicator a bright-field decode of a multi-gigabyte image may be the
        current owner of, and driving it from here is what the 2026-09-20 revert took out (notebook,
        "Remove Debris hands its progress surface back to the panel that will own it").
        """
        import copy as _copy
        from raman.core import qt_worker as _qw
        from raman.imaging import debris_exclusion as _pre_dbx
        from raman.imaging.image_scale import measurement_scale as _ms_debris
        from raman.targeting.targeting_segmentation import cells_of_well, chosen_well
        cells = self._state.get("mosaic_cells") or []
        bf = self._state.get("bf_img")
        if not cells or bf is None:
            self._debris_refused("load the bright field and segment the cells first.")
            return
        # "Apply to" (Segment Cells): ONE well's objects are judged, snapshotted, checked and marked, and no
        # other well's; so a well segmented again on its own can be judged again without restoring the
        # verdicts every other well already carries.
        well = chosen_well(self)
        where = f" in well {well}" if well else " on this image"
        if well:
            cells = cells_of_well(self, well)
            if not cells:
                self._debris_refused(f"well {well} holds no cells. Segment it first, or choose another "
                                     f"well under “Apply to”.")
                return
        # A second press on an image that already carries debris exclusions. `debris_exclusion.mark`
        # NEVER rewrites an existing debris record — deliberate, and tested, because that record is the
        # evidence the verdict was judged on — so the pass would re-judge every object for minutes and
        # then report "Excluded 0 of N object(s) as debris", which an operator reads as "the rule found
        # nothing on this image". Refused rather than restore-then-run, because freeing the exclusions
        # first and THEN dispatching an async pass loses them outright whenever that pass is cancelled
        # or its verdicts are discarded — the three `_apply` paths below. So the operator withdraws them
        # deliberately, with the audit rows that go with a withdrawal, and presses again.
        #
        # The refusal states the RECORD RULE and predicts NO OUTCOME. It used to end "this pass would
        # take minutes and exclude nothing", which is false whenever the image holds an object no
        # verdict names: `mark` skips only the cells that already carry the record, so a re-run judges
        # every other object and can exclude more of them. Two states reach it — a cell drawn by hand
        # after the pass (`_commit_cell_draw` appends it with no verdict), and an image whose wells were
        # not fitted when the rule first ran, where the darkness arm judged nothing at all and the
        # handler's own unjudged-darkness line says to "run it again to bring the darkness arm in".
        _already = sum(1 for c in cells if c.get("excl_reason") == _pre_dbx.REASON)
        if _already:
            self._debris_refused(f"{_already} of {len(cells)} object(s){where} are already excluded as "
                                 f"debris, and a verdict already on record is never re-judged. Press "
                                 f"Restore Debris Exclusions first, then Remove Debris again to run the "
                                 f"rule over every object{where}.", color="orange")
            return
        self._set_debris_progress(0.0)      # the panel's own bar, up for the whole pass
        # ...and the last press's reason comes DOWN with it. This is the one line in the method that is
        # only reached by a press that was ACCEPTED, so it is where "this image has no pixel size" stops
        # being true; left standing it would sit under a bar climbing to 100 %, which is a contradiction
        # the operator has to resolve on their own.
        self._set_debris_reason(None)
        # Read on the GUI thread, before the worker starts — a widget must never be touched off it.
        snapshot = [{"id": c.get("id"), "x": c.get("x"), "y": c.get("y"),
                     "area_px": c.get("area_px"), "outline": c.get("outline")} for c in cells]
        shapes = _copy.deepcopy(dict(self._state.get("slide_region_wells") or {}))
        # The scale in force now, read the same way every other measurement in this window reads it
        # (the landmark fit if there is one, else the image's own), WITH its provenance.
        _umpp, _src = _ms_debris(self._state)
        umpp = float(_umpp) if _umpp else None
        # What the rule may SAY about this scale before it converts anything at it: a refusal when the
        # image has no pixel size at all, and also when the number cannot name where it came from (a
        # value indistinguishable from the shipped placeholder — see debris_filter.scale_provenance for
        # why a recorded-but-unmeasured origin WARNS and runs instead). Cheap and pure, so it runs here
        # on the UI thread: a refusal must be a red line the operator reads, not an exception surfacing
        # from a worker.
        from raman.imaging.debris_filter import scale_provenance as _scale_prov
        _prov = _scale_prov(umpp, _src)
        if _prov["refusal"]:
            self._debris_refused(_prov["refusal"])
            return
        if _prov["warning"]:
            self._log(f"Remove debris: {_prov['warning']}", color="orange")
        # The disagreement the operator most needs to see before a verdict is written: a landmark fit and
        # an image scale more than 10% apart mean one of the two sets of areas is wrong by that factor
        # squared, and the debris cutoff moves with it (on well A5, 4.05x). Stated, never blocking.
        from raman.imaging.image_scale import scale_disagreement_sentence as _disagree
        _said_scale = _disagree(self._state)
        if _said_scale:
            self._log(f"Remove debris: {_said_scale}", color="red")
        try:
            # One place turns the rule into thresholds for the image at hand.
            from raman.imaging.debris_filter import thresholds_for_scale as _thr
            areas = _thr(umpp)
        except ValueError as exc:
            # Defensive, and kept: `scale_provenance` above already refuses the only state that reaches
            # this raise (no positive scale at all), so today this is unreachable — driven in the real
            # window on 2026-09-28, a scale-less image is refused two blocks earlier. A future cutoff
            # that cannot be converted for some other reason must not be the one refusal that strands
            # the bar again.
            self._debris_refused(str(exc))
            return

        # Read on the GUI thread with everything else the worker is handed, because it is a widget. The
        # checkbox for the saturation clause, which is OFF by default: its cutoff has no out-of-sample
        # evidence and costs 4 of Herb's 17 adjudicated cells at 1.10x his exposure
        # (debris_filter.REMOVE_SATURATED_DEFAULT). Absent panel -> the rule's own default, so the
        # headless harness and the unit tests run the shipped setting rather than an invented one.
        #
        # A CONTROL THAT CANNOT STATE A BOOLEAN HAS NOT STATED ONE, so the rule's own default stands. Not
        # pedantry: `bool(getattr(ns, "_chk_debris_saturated", None).isChecked())` is TRUE on a MagicMock
        # namespace, which is what every unit test here and the gui_flows harness hand this handler — so
        # the un-typed read silently turned the clause ON, in tests, for the one setting whose whole point
        # is that it is off. Caught by `test_remove_debris_runs_the_real_driver_on_the_state_it_reads`
        # comparing the stored record against `policy()`.
        _checked = None
        _chk_sat = getattr(self, "_chk_debris_saturated", None)
        if _chk_sat is not None:
            try:
                _checked = _chk_sat.isChecked()
            except Exception:                        # not a checkbox: it has not stated anything
                _checked = None
        _remove_sat = (_checked if isinstance(_checked, bool)
                       else _dbf_default_remove_saturated())

        def _identity(cs):
            return [(c.get("id"), c.get("x"), c.get("y"), c.get("area_px")) for c in cs]
        judged = _identity(snapshot)
        # The WELL these verdicts belong to, captured NOW — the second layer, copied verbatim in shape
        # from _apply_segmentation_result (targeting_segmentation.py). Cancelling the run on a swap is
        # the predictable behaviour; this stamp is the guarantee, because it holds for ANY route that
        # re-points the active well while the pass is in flight, including routes added later, and does
        # not depend on that route knowing to cancel this group. None when no experiment is open
        # (the historical single-session app), which makes the check below inert.
        for_well = self._state.get("active_well_id")

        def _compute(task):
            # REQUIRED positional, not `task=None`: qt_worker._call_fn hands the handle over only to a
            # work function that declares one, and leaves a parameter that has a default at its
            # default. Written `task=None` (as it was until 2026-09-20) this whole run got no handle in
            # the app — a `cancelled` probe that was constantly False, so a superseded or swap-quiesced
            # pass ran to the end anyway instead of stopping at its next detection. Still tolerant of a
            # None handle, which is what the unit-test doubles pass.
            #
            # The `progress` sink now has a reader — the panel's own bar — and rides `task.report` rather
            # than calling the slot directly: this runs on the worker thread, and qt_worker delivers a
            # reported value on the MAIN thread. A QProgressBar touched off it is a crash, not a glitch.
            from raman.imaging import debris_filter as _dbf     # the rule; heavy, imported here
            return _dbf.classify_cells(snapshot, bf, shapes=shapes, um_per_px=umpp,
                                       um_per_px_source=_src, remove_saturated=_remove_sat, **areas,
                                       progress=(lambda f: task.report(f) if task is not None else None),
                                       cancelled=(lambda: task is not None and task.cancelled))

        def _apply(res):
            from raman.imaging import debris_exclusion as _dbx
            # FIRST, before any of the branches below returns: the pass is over however it ended, and a
            # bar left at the fraction it stopped at makes the next press look like it did nothing.
            self._set_debris_progress(None)
            # ...and any reason line that landed WHILE this pass ran comes down with it. The
            # accepted-press clear above happens when a press STARTS, so it cannot reach a refusal that
            # arrived after that: the operator's second press, refused, left its red sentence standing
            # under a bar climbing to 100 % while the run logged its own success. Measured in the real
            # window, with "Excluded N of 3200 object(s)" and "well B2 holds no cells" on screen together.
            # A branch below that discards these verdicts says so through `_debris_refused`, which writes
            # its own line after this one — so clearing here loses nothing and asserts nothing.
            self._set_debris_reason(None)
            if res.get("cancelled"):
                # The driver withholds the verdicts of a partial pass, so there is nothing to apply and
                # nothing to claim: "Excluded 0 of N object(s) as debris" would read as a complete pass
                # that found nothing. A FAIL-SAFE, not a branch the app reaches today: the only thing
                # that makes the driver stop is this task's own flag, and qt_worker delivers no terminal
                # callback for a task whose flag is set — so a superseded press, and the well swap's
                # quiesce, are both silent here. It stays because the cost of being wrong about that is
                # a half-judged image reported as a finished one.
                self._debris_refused("the run was cancelled before it had judged every object; "
                                     "nothing was excluded.", color="orange", bar_down=True)
                return
            # Layer 2: these verdicts name one well's objects, so they are applied to that well or to
            # nowhere. Reached whenever the active well moved without this run being cancelled — a
            # route that never cancels the debris_filter group, or a cancel that raised and was
            # swallowed by the swap's defensive except. (A cancel that lands LATE is already covered:
            # qt_worker reads the flag when it DELIVERS, so the callback is suppressed even if the
            # numpy had already finished.) The check BELOW cannot stand in for it: it compares
            # (id, x, y, area_px), a fact about a re-segmentation or a cell edit, and nothing makes
            # two WELLS' objects differ in those four numbers.
            active = self._state.get("active_well_id")
            if for_well and active and for_well != active:
                self._debris_refused(f"discarded the verdicts computed for well {for_well} — well "
                                     f"{active} is open now. Nothing was excluded; press Remove Debris "
                                     f"again on {active} if you want them.", color="orange",
                                     bar_down=True)
                _logger.warning("dropped stale debris verdicts: computed for %s, active is %s",
                                for_well, active)
                return
            current = cells_of_well(self, well) if well else (self._state.get("mosaic_cells") or [])
            if _identity(current) != judged:
                self._debris_refused("the cells changed while the rule was running (a new "
                                     "segmentation, a cell edit or another image), so its verdicts no "
                                     "longer name the same cells. Nothing was excluded; press Remove "
                                     "Debris again.", color="orange", bar_down=True)
                return
            # THE LAST CHECK BEFORE ANYTHING IS EXCLUDED, and the one that answers Herb's
            # 2026-09-28 "the debris detector seems to perform worse now". Every refusal above is
            # about whether these verdicts still NAME these cells; this one is about whether they can
            # be RIGHT. A rule whose µm² cutoffs are converted at a pixel size that does not match the
            # image does not fail — it succeeds at removing nearly everything, and the only visible
            # sign is the proportion. On his well B5 it would have excluded 1,199 of 1,340 objects,
            # 16 of his 17 adjudicated real cells among them, and reported "Excluded 1199 of 1340
            # object(s) as debris" as though that were the answer.
            # Through the same one exit as every other refusal, so the bar comes down and the reason
            # lands beside the button rather than only in a scrolling log. `bar_down=True` because
            # `_apply` owns the bar by delivering. See debris_filter.MAX_REMOVED_FRACTION for the four
            # real runs the threshold is set from, and for why this is a guard and NOT a re-tuned floor.
            from raman.imaging.debris_filter import removal_refusal as _refuse_removal
            _too_much = _refuse_removal(len(res["verdicts"] or {}), len(current))
            if _too_much:
                self._debris_refused(_too_much, color="red", bar_down=True)
                _logger.warning("debris verdicts refused: %d of %d objects (%.1f%%)",
                                len(res["verdicts"] or {}), len(current),
                                100.0 * len(res["verdicts"] or {}) / max(1, len(current)))
                return
            marked = _dbx.mark(current, res["verdicts"], policy=res["policy"])
            # Audited like every manual click, but in ONE open: a press over a whole slide excludes
            # thousands of cells, and the per-row helper re-reads the whole log to check its header. The
            # timings, and where those thousands come from, are in :meth:`_append_exclusion_logs`.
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
            # The BRIGHT clause is quoted on its own terms, and it is NOT dropped when the darkness one
            # is: the bright arm has no wall margin, so on a well with no circle recorded — where the
            # darkness arm judges nothing at all — it is the only measurement still acting, and a line
            # that stayed silent about it would credit the whole removal to the minimum-area floor.
            # Its saturation half is quoted only when it VOTED — which by default it does not, because
            # that cutoff costs 4 of Herb's 17 adjudicated cells at 1.10x his exposure
            # (`debris_filter.REMOVE_SATURATED_DEFAULT`) — and only when the image could say where it
            # clips, for which see `debris_filter.saturation_level`. Quoting it otherwise names a test
            # that was not applied, which is the same defect the darkness clause above was fixed for.
            _clip = pol.get("saturation_level")
            _sat_on = bool(pol.get("remove_saturated")) and bool(_clip)
            _bright = "" if not pol.get("remove_bright") else (
                f", brightness {float(pol.get('bright_p05')):.2f}"
                + (f" and {float(pol.get('sat_frac')):.0%} clipped at {float(_clip):g}"
                   if _sat_on else ""))
            # WHERE the pixel cutoff came from, not just what it was: it is the rule's µm² converted at
            # this image's scale, so "517 px², validated at 0.933 µm/px" would read as if the pixel number
            # itself had been validated here — on another slide it is a different number entirely.
            from raman.imaging.debris_filter import MIN_AREA_UM2 as _min_um2
            _upp = pol.get("um_per_px")
            # Says whether that scale was MEASURED on this image or is a trusted table value, because
            # the pixel cutoff means a different physical area under each and the operator reading this
            # line is the only one who can tell whether the right one was in force (well A5: the same
            # 790 px² floor is 450 µm² at the objective's number and 1821 µm² at the well's own fit).
            _at = "" if not _upp else (
                f" (the rule's {_min_um2:g} µm² at {float(_upp):.4f} µm/px"
                + (f" from {pol['um_per_px_source']}" if pol.get("um_per_px_source") else "")
                + (", measured on this image" if pol.get("um_per_px_measured")
                   else ", a trusted value not measured on this image") + ")")
            # WHICH ARM DID THE WORK, and not only how many went. Herb asked specifically about the
            # BRIGHT pattern, and a total beside two quoted thresholds cannot tell him whether his specks
            # went for being bright or for being under the area floor — the question he pressed the button
            # to answer. The counts come from the label array the driver now returns, so they add up to
            # the total by construction and no arm can be double-counted (`classify` gives one label per
            # object). Named only when non-zero: "0 dark" on a well with no circle recorded credits a
            # silence to an arm that never ran.
            _arms = {"small": "below the minimum area", "dark": "dark", "bright": "bright"}
            _counted = [f"{n} {_arms[k]}" for k, n in (res.get("by_arm") or {}).items()
                        if _arms.get(k) and n]
            _how = f"{', '.join(_counted)}; " if _counted else ""
            self._log(f"Excluded {len(marked)} of {len(current)} "
                      f"object(s){where if well else ''} as debris ({_how}rule {pol.get('rule')}, minimum "
                      f"area {pol.get('min_area_px')} px²{_at}{_dark}{_bright}; the rule was validated at "
                      f"{pol.get('validated_um_per_px')} µm/px). Their Raman is dropped from the "
                      f"point list and from every statistic; press Restore Debris Exclusions to undo.")
            if _blind:
                # A well CUT FROM A SLIDE with no circle got it from Save Slide Wells, or never: its
                # circle is found on the slide, so that is where the operator is sent, not to Find Wells
                # inside a one-well crop.
                _next = ("This well was cut from a slide and carries no well circle: if the slide's wells "
                         "are round, open the slide, find its wells and press Save Slide Wells again to "
                         "carry each circle into its well, then run it again here."
                         if (not shapes and self._state.get("crop_origin") is not None) else
                         "Detect the well circles and run it again to bring the darkness arm in.")
                # WHICH ARMS DID ACT on those objects, named rather than assumed. Before the bright
                # arm this was always "only the minimum-area arm", and on a well with no circle that
                # was the whole rule. The bright arm has NO wall margin, so on exactly that well it
                # judges every object — and on Herb's B5 it is the only measurement that does. Saying
                # "only the minimum-area arm" there credits the removal to the wrong arm and hides the
                # one arm still working, so the sentence is built from what the record says ran.
                _still = (["the minimum-area"]
                          + (["the brightness"] if pol.get("remove_bright") else []))
                _acted = (" and ".join(_still) + (" arms" if len(_still) > 1 else " arm"))
                self._log(f"{_blind} of {len(current)} object(s) could not be judged on darkness — no "
                          f"fitted well wall to measure from, or no background could be fitted around "
                          f"them. {_acted[0].upper() + _acted[1:]} acted on those"
                          f"{', which here is the whole rule' if _blind >= len(current) else ''}. "
                          f"{_next}", color="orange")
            # HOW MUCH ROOM THE SATURATION CUTOFF HAD LEFT, on this image, at this exposure. The whole
            # reason the clause is off by default is that this gap closed to nothing 10% of an exposure
            # away from Herb's own settings (4 of his 17 adjudicated cells removed at 1.10x), so an
            # operator who has turned it on is told where they are standing instead of being left to
            # assume the 28% margin the one labelled well showed. Two facts, both measured on THIS run:
            # the gap to the brightest object the rule KEPT, and whether the frame's own clipped fraction
            # is inside the range any labelled evidence covers (one frame, at 29.2%).
            _ksat, _cut = res.get("kept_sat_max"), pol.get("sat_frac")
            _cfrac, _cmax = (pol.get("saturation_clipped_frac"),
                             pol.get("saturation_validated_clipped_frac"))
            if pol.get("remove_saturated") and _clip and _ksat is not None and _cut:
                _gap = float(_cut) - float(_ksat)
                _wide = _cfrac is not None and _cmax and float(_cfrac) > float(_cmax)
                if _gap < 0.07 or _wide:
                    self._log(
                        f"Clipping was judged with little room to spare: the cutoff is "
                        f"{float(_cut):.0%} and the most-clipped object the rule KEPT is at "
                        f"{float(_ksat):.0%} — a gap of {_gap:.0%}, against the {7:d}% the one "
                        f"hand-labelled 40x well showed. "
                        + (f"This frame is {float(_cfrac):.0%} clipped, outside the {float(_cmax):.0%} "
                           f"that clause was ever measured at. " if _wide else "")
                        + "A longer exposure moves real cells over that cutoff (4 of 17 hand-labelled "
                        "cells at 1.10x the measured exposure), so check what was removed, or clear "
                        "“Also Remove Objects The Camera Clipped” and press Remove Debris again.",
                        color="red")
            if pol.get("remove_bright") and pol.get("remove_saturated") and not _clip:
                # Quiet, but it changes what the rule DID: with no clip level every object's clipped
                # fraction was NaN and the saturation half abstained on all of them, which an operator
                # cannot tell from "nothing on this image was clipped". The p05 half still voted.
                self._log(f"This bright field could not say where it clips, so the bright arm's "
                          f"saturation half judged 0 of {len(current)} object(s); its "
                          f"{float(pol.get('bright_p05')):.2f} brightness half judged them all. An "
                          f"image that was never near its sensor's ceiling is the ordinary reason.",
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

        def _err(exc):
            # `log=` keeps the status-box line exactly as it has always read; the group's own line gets
            # the same sentence, because a press that raised is a press that excluded nothing.
            # `bar_down`: a raise IS the delivery, so this press owns the bar however the group slot
            # reads, and the reason line is cleared first for the same reason `_apply` clears it.
            self._set_debris_reason(None)
            self._debris_refused(f"The debris rule could not be run: {exc}",
                                 log=f"The debris rule could not be run: {exc}", bar_down=True)
            _logger.warning("debris classification failed", exc_info=exc)

        _qw.run_task(_compute, on_done=_apply, on_error=_err,
                     on_progress=self._set_debris_progress,
                     group=_DEBRIS_GROUP, name="debris_filter")

    def cancel_debris_run(self):
        """Stop an in-flight Remove Debris pass and TAKE ITS PROGRESS BAR DOWN. The swap's quiesce hook.

        Not a bare ``qt_worker.cancel_group``: a cancelled task delivers no terminal callback
        (``Task._deliver_terminal`` returns before ``on_done`` when the flag is set), and ``_apply`` /
        ``_err`` are the only two places the bar is put away — so a bare cancel left it frozen at the
        fraction the pass had reached, on the well the operator had just moved to, indefinitely and with
        nothing said. That is the ``ExploreWindow.cancel_build`` stranding in a third place, and this is
        :meth:`~raman.targeting.targeting_slide_regions.SlideRegionsMixin.cancel_find_wells`'s shape
        exactly, which is why :meth:`raman.app.well_swap.WellSwapDriver.quiesce_workers` routes this
        group through here instead of listing it in ``CANCEL_GROUPS``.

        Gated on the cancel having actually STOPPED something, per ``qt_worker.cancel_group``'s own rule
        for cleanup that is not private to the cancelled task: on a swap with no pass running there is
        no bar to take down (taking it down anyway would hide one a LATER press had just put up) and no
        run to report.

        The verdicts of a stopped pass are not applied anywhere, so the message says what to do next:
        press Remove Debris again on the well you want it for.
        """
        from raman.core import qt_worker as _qw
        if _qw.cancel_group(_DEBRIS_GROUP) is None:
            return
        # `bar_down`: the cancel above has just stopped the pass that owned the bar, and the daemon
        # thread it ran on may still be draining, so the in-flight check would report "running" for the
        # very pass this call exists to clean up after.
        self._debris_refused("Remove Debris was stopped because another well was opened; nothing was "
                             "excluded. Press Remove Debris again on the well you want it for.",
                             log="Remove Debris was stopped because another well was opened; nothing "
                                 "was excluded. Press Remove Debris again on the well you want it for.",
                             color="orange", bar_down=True)

    def _on_restore_debris(self):
        """Undo every debris exclusion, audited. Other reasons are untouched: a manual click and a
        gate polygon are different decisions and Restore All is about this rule.

        With a well chosen under "Apply to" (Segment Cells), only that well's debris verdicts are undone —
        the step Remove Debris names before it judges that well again."""
        from raman.imaging import debris_exclusion as _dbx
        from raman.targeting.targeting_segmentation import cells_of_well, chosen_well
        well = chosen_well(self)
        where_r = f" in well {well}" if well else " on this image"
        freed = _dbx.restore(cells_of_well(self, well) if well else (self._state.get("mosaic_cells") or []))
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
        self._log(f"Restored {len(freed)} debris exclusion(s)" + (f" in well {well}." if well else "."))
        # THE SAME SURFACE THE OTHER BUTTON GOT, for the same reason. This button is 20 px below Remove
        # Debris and had no reason line of its own: pressed with nothing to restore it said "Restored 0
        # debris exclusion(s)." to the status box only, which is the exact defect the 2026-09-28 pass fixed
        # above it — press, nothing visibly happens, and the account is metres of scroll away. Driven in
        # the real window as the FIRST press of a session, the group was pixel-identical before and after.
        #
        # And a restore that DID free something takes the line away, whatever it said. Every sentence this
        # group can print is a statement about the exclusions now on the image, so a successful restore
        # falsifies all of them — worst case the refusal that sent the operator to this very button, which
        # afterwards still claimed objects were excluded and still told them to press it. Measured: the
        # line was byte-identical before and after a restore that freed all six.
        self._set_debris_reason(
            None if freed else
            f"nothing to restore — no object{where_r} is excluded as debris. The rule's own exclusions "
            f"are the only ones this button withdraws: a cell you excluded by hand, or that a region "
            f"polygon keeps out, is left exactly as it is.", color="orange")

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
            path = _exclusions_log_path(self._state)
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
                    _exclusion_log_user(), ""])          # a region event names no debris arm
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
        # BEFORE _ensure_blank_labels(): that call rasterises every outline over the whole frame, which
        # on the real well slide is a 5 GB int32 mask on its own — so a guard placed after it would
        # already have spent most of what it exists to refuse. The shape comes from the loaded bright
        # field, which is the frame the mask would be built in.
        from raman.targeting.targeting import blank_pick_refusal as _bpr
        _bf = self._state.get("bf_img")
        _shape = getattr(_bf, "shape", None)
        _refusal = _bpr(_shape[:2]) if _shape is not None and len(_shape) >= 2 else None
        if _refusal:
            self._log(_refusal, color="orange")
            return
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
