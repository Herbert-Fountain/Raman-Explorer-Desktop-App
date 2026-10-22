"""targeting_point_layout.py — the Targeting window's glue to the point layouts (2026-10-02).

Which rules place a cell's Raman points, resolved for the open session, and what every export records
about them. The rules themselves are ``raman.imaging.cell_path_points`` (A–G) and
``raman.imaging.cell_sampling`` (the older spread layout); the Qt-free adapter between the A–G rules and
the app's cells is ``raman.targeting.point_layout``. This module is the part that needs the WINDOW — its
state, its "Include Points That Fail QC" tick, its log — written as module functions taking the window
(like ``targeting_acquisition.export_cells_band_only``), so the headless export harnesses that stand a window
up from a ``MagicMock`` reach the real behaviour instead of an auto-created mock method: every attribute
read here is type-checked (a mock attribute is neither a dict nor ``True``) and falls back to the default.

What lives here:

* :func:`point_layout_of` — the layout every planner, the preview and the exports place with: the A–G
  rules whenever the session has a nucleus layer, else the spread layout and the reason (said in orange).
  Resolved once per EPOCH (``AcquisitionMixin._invalidate_sample_pts_cache`` ends one) and re-checked on
  every call against the nucleus layer object (a weak reference, never its id), the number of cells and
  the well geometry (:func:`border_signature_of` — a moved circle moves the wall).
* :func:`record_exported_points` — the session record every export path writes (positions, layout,
  nucleus-layer signature) and the stamps that make the position replays refuse an A–G cell.
* :func:`write_point_sidecars` — ``{base}.points.csv`` / ``{base}.cells.csv`` beside an A–G point list.
* the log / status sentences: :func:`log_point_layout`, :func:`band_layout_text`,
  :func:`check_remaining_recorded`. The export preview states the layout in its own lines
  (``targeting_export.layout_preview_lines``); the orange is the export LOG's, at every export — the
  bold-orange preview label stays the per-plan shortfall's alone, so it is empty when nothing is short.
"""
from __future__ import annotations

import weakref as _wr

from raman.core.app_logging import get_logger as _get_logger
from raman.targeting import point_layout as _pl

_logger = _get_logger("targeting")


def include_failed_points(win) -> bool:
    """The "Include Points That Fail QC" tick (default off: a point that fails the A–G QC is left out of
    the point list). A window with no such box — or a stand-in whose box is not a real one — has it off."""
    chk = getattr(win, "_chk_include_failed_pts", None)
    if chk is None:
        return False
    try:
        return chk.isChecked() is True
    except Exception:
        return False


def _epoch(win):
    ep = getattr(win, "_ag_epoch", None)
    return ep if isinstance(ep, dict) else None


def _choose(win, nm):
    bf = win._state.get("bf_img")
    fac = (win._state.get("stitch") or {}).get("overview_factor", 1) or 1
    return _pl.choose_layout(nm, image_shape=None if bf is None else bf.shape[:2], overview_factor=fac)


def _seg_params(win):
    sp = win._state.get("seg_params")
    return sp if isinstance(sp, dict) else None


def legend_html() -> str:
    """The preview's key for the A–G points: the seven letters in the spec's colours, nucleus to far end
    (A, D, C, B, E, F, G — the order the palette runs), and the X a failed point INCLUDED by the operator
    is drawn with. Shown under "Include Points That Fail QC" while the A–G rules are the layout."""
    from raman.imaging import cell_path_points as _cpp
    sw = " ".join(f"<span style='color:{_cpp.LETTER_COLORS[k]}; font-size: 13px;'>&#9679;</span>{k}"
                  for k in _cpp.SPATIAL_ORDER)
    return (f"<span style='font-size: 10px; color: #555;'>Points: {sw} &nbsp;(nucleus &rarr; far end; "
            f"p0 = A … p6 = G) &nbsp; &#10005; = fails QC, included</span>")


def sync_legend(win, ag: bool) -> None:
    """Show the A–G key (:func:`legend_html`) while the A–G rules are the layout, hide it otherwise. A
    window without the label (a headless stand-in) is left alone."""
    lbl = getattr(win, "_ag_legend_lbl", None)
    if lbl is None or not callable(getattr(lbl, "setVisible", None)):
        return
    try:
        lbl.setVisible(bool(ag))
    except Exception:
        _logger.debug("A-G legend visibility not set", exc_info=True)


def border_signature_of(win) -> str:
    """``point_layout.border_signature`` of the session's wells and how they were segmented — cheap (a
    hash over a few wells), asked on every layout question so a moved circle is seen at once."""
    return _pl.border_signature(win._state.get("slide_regions"), win._state.get("slide_region_wells"),
                                _seg_params(win))


def _epoch_current(ep, nm, cells, bsig) -> bool:
    """Is the epoch still the session's: the same nucleus layer OBJECT (a weak reference, never its id),
    the same number of cells, and the same well geometry (:func:`border_signature_of`)?"""
    return (ep is not None and ep["nm"]() is nm and ep["n_cells"] == len(cells)
            and ep.get("border") == bsig)


def point_layout_of(win):
    """The point layout the planner, the preview and the exports place with — ``point_layout.AGLayout``
    whenever the session has a nucleus layer, else ``point_layout.SpreadLayout`` carrying the reason.

    Resolving places the A–G points of every INCLUDED cell in one batch, behind the loading indicator
    (Well A1, 343 placed of 375: ~9 s the first time; ~1 s after an edit, when only the cells whose
    inputs changed are placed again — see :func:`_resolve_ag_store`); right after Segment Cells, nothing:
    its worker placed every cell already (``seg_finish``). A cell asked for later (included again) is placed
    on demand by the layout's resolver. The epoch also ends when the WELLS change (a
    circle dragged, found again or removed after segmenting — review 2026-10-02): the wall a cell is
    judged against is part of its placement."""
    nm = win._state.get("nucleus_mask")
    cells = win._state.get("mosaic_cells") or []
    incl = include_failed_points(win)
    bsig = border_signature_of(win)
    ep = _epoch(win)
    if _epoch_current(ep, nm, cells, bsig):
        lay = ep["layouts"].get(incl)
        if lay is not None:
            if not lay.is_ag:
                lay.um_per_px = win._measurement_um_per_px()
            return lay
    name, why = _choose(win, nm)
    if name != _pl.LAYOUT_AG:
        lay = _pl.SpreadLayout(why, um_per_px=win._measurement_um_per_px())
        win._ag_epoch = {"nm": _wr.ref(nm) if nm is not None else (lambda: None),
                         "n_cells": len(cells), "border": bsig, "layouts": {incl: lay}}
        return lay
    store, sig, resolver = _resolve_ag_store(win, nm, cells, ep, bsig)
    lay = _pl.AGLayout(store, nucleus_sig=sig, include_failed=incl, resolver=resolver, border_sig=bsig)
    if ep is None or ep.get("store") is not store:
        ep = {"nm": _wr.ref(nm), "n_cells": len(cells), "border": bsig, "layouts": {}, "store": store,
              "sig": sig, "resolver": resolver}
    ep["layouts"][incl] = lay
    win._ag_epoch = ep
    return lay


def _resolve_ag_store(win, nm, cells, ep, bsig=None):
    """``(store, nucleus signature, resolver)`` for the A–G layout: the epoch's own when it is still the
    same nucleus layer, cell list and well geometry (only the QC tick changed), else every included cell
    placed in one batch, REUSING each cell whose exact inputs (raster, own nucleus, wall or region border,
    its well, image size, parameters — hashed by ``point_layout.place_ag``) are unchanged since it was last
    placed: exclusions, a nucleus edit elsewhere, a circle moved away from it or a reopened epoch cost only
    the hashing, never a stale point. The resolver is rebuilt with the epoch, so it never carries the old
    wells."""
    if bsig is None:
        bsig = border_signature_of(win)
    if _epoch_current(ep, nm, cells, bsig) and ep.get("store") is not None:
        return ep["store"], ep["sig"], ep["resolver"]
    wells = _pl.well_circles_for_cells(cells, win._state.get("slide_regions"),
                                       win._state.get("slide_region_wells"), _seg_params(win))
    prev = getattr(win, "_ag_placements", None)
    if not isinstance(prev, dict):
        prev = {}
        win._ag_placements = prev

    def resolver(ids):
        got = _pl.place_ag(cells, nm, ids, all_cells=cells, wells=wells, reuse=prev)
        prev.update(got)
        return got

    ids = [c["id"] for c in cells if c.get("id") is not None and not c.get("excluded")]
    ready = _seg_ready(win)
    got = ready.ag_for(nm, cells, wells, ids) if ready is not None else None
    if got is not None:
        # Segment Cells placed every cell on its worker, against this very layer, these cells and wells
        # (seg_finish): nothing to place or hash here, so the GUI thread does not stop (Herb, 2026-10-21).
        store, sig = got
        prev.update(store)
    else:
        try:
            win._show_loading(f"Placing the A–G points in {len(ids)} cells…")
        except Exception:
            _logger.debug("A-G placement loading indicator skipped", exc_info=True)
        try:
            store = dict(resolver(ids))
        finally:
            try:
                win._hide_loading()
            except Exception:
                _logger.debug("A-G placement loading indicator hide skipped", exc_info=True)
        sig = _pl.nucleus_signature(nm)
    live = {int(c["id"]) for c in cells if c.get("id") is not None}
    for k in [k for k in prev if k not in live]:        # cells that are gone: nothing can reuse them
        del prev[k]
    return store, sig, resolver


def _seg_ready(win):
    """The finishing products of the Segment Cells run being installed right now (``seg_finish.Ready``), or
    None — always None on a headless stand-in, whose auto-attribute is not one."""
    from raman.targeting import seg_finish as _sf
    ready = getattr(win, "_seg_ready", None)
    return ready if isinstance(ready, _sf.Ready) else None


def sample_points_variant(win):
    """The sample-point cache's ``variant`` for the layout in force, WITHOUT placing anything — what a
    session save checks its persisted cache against and a reopen checks it against: the µm/px for the
    spread layout (as before), ``point_layout.ag_variant`` (layout, nucleus-layer signature, parameters,
    QC choice, well geometry) for the A–G rules — the same string :func:`point_layout_of`'s layout
    carries."""
    nm = win._state.get("nucleus_mask")
    name, _why = _choose(win, nm)
    if name != _pl.LAYOUT_AG:
        return win._measurement_um_per_px()
    ep = _epoch(win)
    sig = (ep.get("sig") if ep is not None and ep.get("store") is not None and ep["nm"]() is nm
           else _pl.nucleus_signature(nm))
    return _pl.ag_variant(sig, None, include_failed_points(win), border_signature_of(win))


def record_exported_points(win, planned_px, cell_ids, layout, npts) -> dict:
    """Record, in the session, WHERE every point of this export is going and HOW it was placed — so a
    reopened session reads the positions instead of replaying a plan (2026-10-02; the band export recorded
    the pixels since 2026-09-23, the whole-population export never did). Returns the layout record.

    * ``exported_point_px`` gains ``{"c{id}_p{k}": (x, y)}`` for every point written (canonical, gate- and
      well-untagged — the key the merge joins its sidecar on); ``exported_point_seg`` the identity of the
      segmentation they were planned on.
    * ``exported_point_layout`` (``point_layout.record_export``) records, per cell, the design that placed
      it: the layout and version, and for the A–G rules its parameters, the QC choice and the nucleus
      layer's signature (for the spread layout the µm/px it placed with, and why).
    * every live cell an A–G export placed is stamped (``point_layout.stamp_cells``), which is what makes
      the position replays (``nucleus_points.replay_refused``) REFUSE it rather than re-run the old sampler.

    A cell exported again from CHANGED placement inputs — or with a different layout than before — loses
    its older pixel entries first, so the record is that of the export the cell is now planned in (a stale
    p6 from an earlier placement must not sit beside the new p0–p5). A cell exported again by the A–G rules
    from the SAME inputs keeps them all (its letters are fixed: an older p6 is where the earlier file sent
    the laser — review 2026-10-02), and a spread cell exported again with the spread layout keeps the old
    update-in-place behaviour (``point_layout.replaced_point_names``). Replacing the positions of cells
    whose earlier file has not been loaded yet is said in orange: that file's spectra will join the NEW
    positions by name (or none), because the record holds one position per name."""
    from raman.core.sample_pts_cache import seg_signature as _segsig
    cells = win._state.get("mosaic_cells") or []
    ids = {int(i) for i in cell_ids}
    try:
        seg = _segsig(cells)
    except Exception:
        _logger.debug("stamping the exported points' segmentation signature failed", exc_info=True)
        seg = None
    design = _pl.export_design(layout, npts, seg)
    old_rec = win._state.get("exported_point_layout") or {}
    old_px = win._state.get("exported_point_px") or {}
    gone = _pl.replaced_point_names(old_px, old_rec, design, ids, planned_px)
    _say_replaced_pending(win, gone)
    px = {name: xy for name, xy in old_px.items() if name not in gone}
    px.update({str(k): (float(v[0]), float(v[1])) for k, v in (planned_px or {}).items()})
    rec = _pl.record_export(old_rec, design, ids)
    win._state.update(exported_point_px=px, exported_point_seg=seg, exported_point_layout=rec)
    _pl.stamp_cells(cells, rec)
    return rec


def _say_replaced_pending(win, gone) -> int:
    """Say, in orange, how many of the replaced positions ``gone`` belong to cells whose earlier export has
    NOT had its results loaded (the cell is not in ``measured_ids``) — the one case where replacing them
    loses where that earlier file's laser went. Returns that count."""
    measured = {int(i) for i in (win._state.get("measured_ids") or ())}
    pending = []
    for name in gone or ():
        m = _pl._CANON_RE.match(str(name))
        if m and int(m.group(1)) not in measured:
            pending.append(name)
    if pending:
        n_cells = len({int(_pl._CANON_RE.match(n).group(1)) for n in pending})
        win._log(f"This export re-placed {n_cells} cell(s) whose earlier export has not been loaded yet: the "
                 f"recorded positions of {len(pending)} of that export's point(s) were replaced (the cell's "
                 f"placement inputs changed — nucleus layer, wells, rules or its outline). Load the earlier "
                 f"file's results BEFORE re-exporting, or its spectra will be placed at the new positions "
                 f"or none.", color="orange")
    return len(pending)


def write_point_sidecars(win, base, targets, staged_ids, npts, layout, fit_rms_um=None) -> list:
    """``{base}.points.csv`` (one row per written cell point: its name, well, stage X/Y as written, the A–G
    record R10 and REPORT-ONLY µm columns; then the points QC left out, ``written`` 0), ``{base}.cells.csv``
    (every staged cell, skipped ones with R0's reason) and the spec's QC overlay ``{base}.qc/<field>.png``
    (``point_layout.write_qc_overlays``) beside an A–G point list; the written names relative to the point
    list's folder, or [] for the spread layout. A failure is logged and skips only what failed — the point
    list the operator needs is already written. The µm come from ``image_scale.measurement_scale`` and
    never moved a point."""
    import os as _os
    if layout is None or not getattr(layout, "is_ag", False):
        return []
    out = []
    try:
        from raman.imaging.image_scale import measurement_scale as _ms
        paths = _pl.write_sidecars(base, targets, layout.store, staged_ids, npts,
                                   um_per_px=_ms(win._state)[0], fit_rms_um=fit_rms_um)
        out.extend(_os.path.basename(p) for p in paths)
    except Exception:
        _logger.warning("could not write the A-G point sidecars beside the point list (the point list "
                        "itself was written)", exc_info=True)
        win._log("⚠ The per-point A–G record (.points.csv / .cells.csv) could not be written beside the "
                 "point list; the point list itself was written.", color="orange")
    out.extend(write_point_qc_overlays(win, base, staged_ids, npts, layout))
    return out


def write_point_qc_overlays(win, base, staged_ids, npts, layout) -> list:
    """The spec's QC overlay (Output 3) beside an A–G point list — ``{base}.qc/<field>.png`` over the bright
    field, every staged cell (a skipped one with its reason; a failed point as an X). The relative paths,
    or [] (no image, the spread layout, or a failure — logged; the point list is already written)."""
    if layout is None or not getattr(layout, "is_ag", False):
        return []
    import os as _os
    import time as _time
    bf = win._state.get("bf_img")
    nm = win._state.get("nucleus_mask")
    cells = win._state.get("mosaic_cells") or []
    if bf is None or nm is None or not staged_ids:
        return []
    # ~1 s a field, mostly PNG encoding (real Well A1: 25 fields, 23 s, 84 MB) — so it is shown as work in
    # progress and its time is said, rather than freezing the export unexplained.
    try:
        win._show_loading("Writing the A–G QC overlay beside the point list…")
    except Exception:
        _logger.debug("QC overlay loading indicator skipped", exc_info=True)
    t0 = _time.time()
    try:
        got = _pl.write_qc_overlays(base, bf, layout.store, cells, nm, staged_ids, npts, all_cells=cells)
    except Exception:
        _logger.warning("could not write the A-G QC overlay beside the point list (the point list itself "
                        "was written)", exc_info=True)
        win._log("⚠ The A–G QC overlay (.qc folder) could not be written beside the point list; the point "
                 "list itself was written.", color="orange")
        return []
    finally:
        try:
            win._hide_loading()
        except Exception:
            _logger.debug("QC overlay loading indicator hide skipped", exc_info=True)
    if got:
        win._log(f"A–G QC overlay: {len(got)} field image(s) in {_os.path.basename(base)}.qc beside the point "
                 f"list ({_time.time() - t0:.0f} s) — each cell's outline, nucleus, path and letters; a failed "
                 f"point as an X.", color="gray")
    return got


def current_fit_rms_um(win):
    """The in-sample RMS (µm) of the landmark fit in force, or None — only REPORTED beside the A–G points
    (a pair closer than it is noted in the sidecar), never used to place one."""
    import numpy as _np
    try:
        pairs = win._read_stage_pairs()
        bf = win._state.get("bf_img")
        if pairs is None or bf is None or int(win._corner_count()) < 3:
            return None
        from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
        tcfg = win._cfg.get("targeting", {})
        cal = _fps(_np.array(win._corner_pts(), dtype=float), _np.array(pairs, dtype=float),
                   min_landmarks=int(tcfg.get("landmark_min_count", 3)), source_size=bf.shape,
                   auto_flip=True)
        return float(cal.rms_residual_um)
    except Exception:
        _logger.debug("no landmark fit RMS to report beside the points", exc_info=True)
        return None


def log_point_layout(win, summary, where=""):
    """Say, in the log, which rules placed this export's points and what they left out: the older spread
    layout and why (orange — the A–G rules need a nuclear stain); the cells the A–G rules gave no point,
    with the reasons; the points that failed QC — left out, or included as chosen (orange: a deliberate
    departure from the rules)."""
    s = summary
    if not getattr(s, "layout", ""):
        return
    if not _pl.is_ag(s.layout):
        win._log(f"{where}Points were placed with the older spread layout: {s.layout_note or 'as chosen'}.",
                 color="orange")
        return
    if s.n_cells_skipped_by_layout:
        win._log(f"{where}A–G rules: {s.n_cells_skipped_by_layout} cell(s) got no points — "
                 f"{_pl.skipped_text(s.layout_skipped_by_reason)} (each listed with its reason in the "
                 f".cells.csv beside the point list).", color="gray")
    if s.n_failed_points_included:
        win._log(f"{where}{s.n_failed_points_included} point(s) that FAIL the A–G QC were written, because "
                 f"“Include Points That Fail QC” is ticked.", color="orange")
    elif s.n_failed_points_excluded:
        win._log(f"{where}{s.n_failed_points_excluded} point(s) failed the A–G QC and were left out (their "
                 f"names are skipped, never renumbered).", color="gray")


def band_layout_text(win, layout, staged, npts, band_idx) -> str:
    """Say which rules placed one band's points and what they left out — in the log and on the status line
    the band export returns: the spread layout and why (orange), or the cells the A–G rules gave no point
    (with reasons) and the points QC left out or, as chosen, included."""
    if layout is None:
        return ""
    if not layout.is_ag:
        win._log(f"[bands] band {band_idx}: points were placed with the older spread layout — "
                 f"{layout.note or 'as chosen'}.", color="orange")
        return ""
    skipped = layout.skipped(staged)
    failed = layout.failed([c for c in staged if c not in skipped], npts)
    n_failed = sum(len(v) for v in failed.values())
    bits = []
    if skipped:
        txt = _pl.skipped_text(_pl.skip_reason_counts(skipped))
        win._log(f"[bands] band {band_idx}: the A–G rules gave {len(skipped)} cell(s) no points — {txt}.",
                 color="gray")
        bits.append(f"{len(skipped)} cell(s) got no A–G points ({txt})")
    if n_failed and layout.include_failed:
        win._log(f"[bands] band {band_idx}: {n_failed} point(s) that FAIL the A–G QC were written, because "
                 f"“Include Points That Fail QC” is ticked.", color="orange")
        bits.append(f"{n_failed} QC-failed point(s) included")
    elif n_failed:
        bits.append(f"{n_failed} QC-failed point(s) left out")
    return ("  " + "; ".join(bits)) if bits else ""



def check_remaining_recorded(win, names) -> int:
    """The remaining points are COPIES of rows the round's export already wrote — same names (an A–G gap
    stays a gap), same stage coordinates, nothing re-placed — so their planned pixels and layout are the
    ones that export recorded (``exported_point_px`` / ``exported_point_layout``). Say so, and say how many
    have NO recorded position (a round exported before positions were recorded): a spectrum returned for
    them can only be placed by a replay, and never for an A–G cell. Returns that count."""
    from raman.session import pointlist_results as _plr
    rec = win._state.get("exported_point_px") or {}
    missing = 0
    for name in names:
        try:
            p = _plr.parse_point_name(name)
        except ValueError:
            continue                        # not a point the round wrote (the copy keeps it as it was)
        if p.kind == "cell" and f"c{int(p.cell_id)}_p{int(p.sub_point)}" not in rec:
            missing += 1
    if missing:
        win._log(f"{missing} of the remaining point(s) have no recorded position in this session (their round "
                 f"was exported before positions were recorded); a spectrum returned for them is placed by "
                 f"replaying the plan, never for an A–G cell.", color="orange")
    elif names:
        win._log("The remaining points keep their names and positions exactly as the round exported them; "
                 "their planned pixels are recorded in this session.", color="gray")
    return missing


def round_started_without_ag(win) -> bool:
    """Has this round already exported bands, none of them with the A–G rules? True when bands are
    exported (``bands_exported`` / ``band_npts``) and the session's ``exported_point_layout`` names no
    A–G design — a round exported before 2026-10-02 (no record at all: every export then used the spread
    layout), or one begun before the session had a nucleus layer. Read from the record, not the band plan,
    because the plan is exactly what is being recomputed when this is asked."""
    st = win._state
    if not (st.get("bands_exported") or st.get("band_npts")):
        return False
    designs = (st.get("exported_point_layout") or {}).get("designs") or {}
    return not any(_pl.is_ag(d.get("design")) for d in designs.values() if isinstance(d, dict))


def _layout_family(lid) -> str:
    return str(lid or _pl.LAYOUT_SPREAD).split("/", 1)[0]


def _layout_words(lid) -> str:
    """``"the A–G rules (version 2)"`` / ``"the older spread layout"`` — a design id said in the log."""
    if _layout_family(lid) == _pl.LAYOUT_AG:
        v = str(lid).split("/", 1)[1] if "/" in str(lid) else "?"
        return f"the A–G rules (version {v})"
    return "the older spread layout"


def band_layouts(win, band_idx) -> list:
    """The design ids that placed band ``band_idx``'s exported cells (``exported_point_layout``, over the
    band plan's cells), sorted — ``["spread"]`` for a band exported before layouts were recorded
    (2026-10-02: every export before then used the spread layout). [] for a band not exported."""
    st = win._state
    exported = {int(b) for b in (st.get("bands_exported") or ())} | {int(b) for b in (st.get("band_npts") or {})}
    if int(band_idx) not in exported:
        return []
    bp = st.get("band_plan") or {}
    cids = (bp.get("band_cells") or {}).get(int(band_idx)) or []
    rec = st.get("exported_point_layout") or {}
    got = sorted({lid for lid in (_pl.layout_of_cell(rec, c) for c in cids) if lid})
    return got or [_pl.LAYOUT_SPREAD]


def band_layout_label(win, band_idx) -> str:
    """The band list's word for which rules placed an exported band's points ("A–G", "spread", "A–G +
    spread" for a band re-exported under both), or "" for a band not exported."""
    fams = sorted({_layout_family(lid) for lid in band_layouts(win, band_idx)},
                  key=lambda f: 0 if f == _pl.LAYOUT_AG else 1)
    return " + ".join("A–G" if f == _pl.LAYOUT_AG else "spread" for f in fams)


def round_layout_change(win, band_idx, layout):
    """``{"earlier": {design id: [bands]}, "now": design id, "text": str}`` when this round's OTHER exported
    bands were placed with a different layout (or A–G version) than ``layout`` — e.g. a round reopened with
    bands 0–1 exported with the spread layout before 2026-10-02 and band 2 about to be exported with the A–G
    rules, or nuclei segmented after some bands were exported. Per-cell spectra of one round would then mix
    two sampling designs, split by focal band (which correlates with Z and position). None when there is
    nothing to say. Herb's decision 3 keeps the old rules only for reopening, so this WARNS and the
    interactive export asks; it never silently keeps the old layout."""
    if layout is None:
        return None
    now = getattr(layout, "id", None) or _pl.spread_layout_id()
    st = win._state
    done = ({int(b) for b in (st.get("bands_exported") or ())} | {int(b) for b in (st.get("band_npts") or {})})
    done.discard(int(band_idx))
    earlier: dict = {}
    for b in sorted(done):
        for lid in band_layouts(win, b):
            same = (_layout_family(lid) == _layout_family(now)
                    and (lid == now or "/" not in str(lid) or _layout_family(now) == _pl.LAYOUT_SPREAD))
            if not same:
                earlier.setdefault(lid, []).append(int(b))
    if not earlier:
        return None
    parts = [f"band(s) {', '.join(str(b) for b in bs)} with {_layout_words(lid)}"
             for lid, bs in sorted(earlier.items())]
    text = (f"This round's earlier {'; '.join(parts)}; band {int(band_idx)} would use {_layout_words(now)} — "
            f"per-cell spectra in this round would mix two sampling designs, split by focal band.")
    return {"earlier": {str(k): v for k, v in sorted(earlier.items())}, "now": now, "text": text}
