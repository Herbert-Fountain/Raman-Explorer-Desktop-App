"""targeting_acquisition.py — TargetingWindow.AcquisitionMixin: Raman scan acquisition: band planning, focal-Z banding, WITec point-list export, Run-pipeline, acq table/estimate.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

import getpass as _getpass

from raman.targeting import targeting_point_layout as _tpl
from raman.targeting.targeting_point_layout import point_layout_of as _point_layout_of
from raman.targeting.targeting_common import (
    _landmark_z_list,
    _logger,
    _acq_fit_table,
    _band_of_index,
    _reveal_folder,
    _sample_points_for_cell,
    POINTS_PER_CELL_TOOLTIP_AG,
    POINTS_PER_CELL_TOOLTIP_SPREAD,
    SPREAD_MAX_POINTS_PER_CELL,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


#: What the "Wells to export" chooser stores. The two slide-wide choices are sentinels rather than well
#: ids, and a single well is stored PREFIXED, so a well that happens to be named "each" can never be
#: read as "one file each".
EXPORT_SCOPE_ALL = ""
EXPORT_SCOPE_EACH = "@each"
EXPORT_SCOPE_WELL = "well:"

EXPORT_SCOPE_TOOLTIP = (
    "Which wells this export writes. All wells — one file: every well's cells in one point list, as "
    "before. All wells — one file each: one point list per well, named after the well, so each "
    "coverslip is its own WITec run. Only well A1 (and so on): that well alone.\n\n"
    "Splitting the files never changes which cells are targeted — a well's file holds exactly the rows "
    "that well has in the all-wells file. Each well's file carries the blanks placed in that well.")


def export_scope_choice(win):
    """``(split_by_well, only_well)`` for the "Wells to export" choice — the ONE reader of that combo.

    ``getattr`` and a plain default, like ``targeting_segmentation.chosen_well``: the headless export
    harnesses stand a window up from the widgets the export path reads, and a window with no chooser
    exports the way the app always has (every well, one file)."""
    combo = getattr(win, "_export_scope_combo", None)
    try:
        data = combo.currentData() if combo is not None else None
    except Exception:                      # a stand-in with no choice is not a choice of nothing
        return False, None
    if data == EXPORT_SCOPE_EACH:
        return True, None
    if isinstance(data, str) and data.startswith(EXPORT_SCOPE_WELL):
        return False, data[len(EXPORT_SCOPE_WELL):] or None
    return False, None


#: What the "Cells to export" chooser stores (Herb, 2026-10-20: "I want the default to be to collect all cells per
#: well with the option to choose only within a focal band if the user feels it is necessary"). A sentinel for the
#: band choice, so anything that is not exactly it — a missing chooser, a stand-in — is the default, All cells.
EXPORT_CELLS_ALL = ""
EXPORT_CELLS_BAND = "@band"

EXPORT_CELLS_TOOLTIP = (
    "Which cells this export writes. All cells in the well: every gated cell, in one run at one focus — the "
    "default, whether or not focal bands are computed. Only the selected focal band: the cells of the band "
    "selected in the band list or on the image, named with its set-Z, to run at that focus.\n\n"
    "Not the same as “Cells to collect per well” below, which caps how many cells each well contributes.")


#: The two refusals of "Only the selected focal band", in the export block and the preview alike.
_NEEDS_BAND_NO_PLAN = ("“Only the selected focal band” is chosen but no focal bands are computed — press Compute "
                       "Bands, then select a band in the band list or on the image, or choose “All cells in the "
                       "well”.")
_NEEDS_BAND_SELECTION = ("Select a focal band in the band list or on the image to export it — or choose “All "
                         "cells in the well”.")


def _said_the_spread(win, msg, prev, force_whole):
    """After an all-cells export from Targeting Setup, say in orange how many focal bands its cells span
    (Herb, 2026-10-20: warn, still export) — once, and only when the export wrote something. Returns ``msg``.
    Module level, so a stand-in window running the real export cannot swap its message for a mock."""
    if not force_whole and not str(msg).startswith("ERROR"):
        from raman.imaging.focal_bands import focus_spread_sentence as _spread_text
        _spread = _spread_text(prev.get("focus_spread"))
        if _spread:
            win._log(_spread, color="orange")
    return msg


def _remaining_source(st, base):
    """``(file name, band, kind)`` of the well's list a remaining list is made from — kind ``"all"``, ``"band"``
    or ``"sensor"`` (a sensor grid, final review M3): the recorded point list when it is one of this well's
    (``base``), else the export recorded by name in ``last_point_list`` (after a reopen ``point_list_path`` is a
    temp copy); ``(None, None, None)`` when neither is — the list is then named by the well. Remaining lists are
    never a source: a remaining list of a remaining list is still the well's remainder."""
    import os as _os
    from raman.targeting import witec_folder as _wf
    rec = st.get("last_point_list")
    rec = rec if isinstance(rec, dict) else {}
    for name, band in ((_os.path.basename(str(st.get("point_list_path") or "")), None),
                       (rec.get("file"), rec.get("band"))):
        cls = _wf.classify(name, base) if isinstance(name, str) and name else None
        if cls and cls[0] in ("all", "band", "sensor"):
            return name, cls[1] if cls[1] is not None else band, cls[0]
    return None, None, None


def _source_from_content(st, base, plists):
    """``(file name, band, kind)`` of the list a remaining list is made from, read from what the round's list
    HOLDS when no name says (third verification round, 2026-10-20): a session saved by an older build and
    reopened has a temp copy for its point list and no last point list, but its record is seeded with each band's
    exact set-Z. Its cells matching one recorded band EXACTLY name that band's file, so the remaining list is
    named, retired and recorded as that band's. ``(None, None, None)`` otherwise."""
    from raman.session import pointlist_results as _plr
    from raman.targeting import export_record as _er
    cells = set()
    for pl in plists or ():
        try:
            cells |= {int(c) for c in _plr.point_list_cell_ids(pl)}
        except Exception:
            return None, None, None
    a = _er.answered_by(st.get(_er.KEY), cells)
    if not (a.exact and a.kind == _er.BAND and a.entry.get("set_z") is not None):
        return None, None, None
    nn = a.entry.get("band")
    if nn is None:
        bc = (st.get("band_plan") or {}).get("band_cells") or {}
        nn = next((int(b) for b, cs in bc.items() if {int(c) for c in cs} == cells), None)
    if nn is None:
        return None, None, None
    return f"{base}_band_{int(nn):02d}_z{float(a.entry['set_z']):+.1f}.csv", int(nn), "band"


def _remaining_entry(st, src, kind, band, name, rows, base):
    """The export record of a remaining list, always written (second verification round, 2026-10-20): the kind,
    band and set-Z of the list it was made from — its recorded entry, found by the source's NAME whatever the well
    is called now — and the cells of its rows, so its result answers it exactly, never a band file that happens
    to hold the same cells. A band source recorded only as an older session's seeded band takes that band's exact
    set-Z, not the 0.1 µm text in its name. An unknown source is recorded as all cells (one focus): a remaining
    run is never read as a band on a guess."""
    import os as _os
    from raman.session import pointlist_results as _plr
    from raman.targeting import export_record as _er
    from raman.targeting import witec_folder as _wf
    cells = set()
    for row in rows:
        try:
            p = _plr.parse_point_name(row[0])
        except ValueError:
            continue
        if p.kind == "cell":
            cells.add(int(p.cell_id))
    log = list(st.get(_er.KEY) or ())
    for n in (src, _os.path.basename(str(st.get("point_list_path") or "")),
              (st.get("last_point_list") if isinstance(st.get("last_point_list"), dict) else {}).get("file")):
        same = [e for e in log if isinstance(n, str) and n and e.get("file")
                and _os.path.normcase(str(e["file"])) == _os.path.normcase(n)]
        if same:
            return _er.entry(name, same[-1]["kind"], cells, band=same[-1].get("band"),
                             set_z=same[-1].get("set_z"))
    if kind == "band":
        a = _er.answered_by(log, cells)
        if a.kind == _er.BAND and a.entry.get("set_z") is not None:
            return _er.entry(name, _er.BAND, cells, band=band, set_z=a.entry["set_z"])
        z = _wf.band_z_text(src, base)
        return _er.entry(name, _er.BAND, cells, band=band, set_z=None if z is None else float(z))
    return _er.entry(name, _er.SENSOR if kind == "sensor" else _er.ALL, cells)

def export_cells_band_only(win):
    """Is "Only the selected focal band" chosen? The ONE reader of the "Cells to export" combo, read like
    :func:`export_scope_choice`: no chooser, an unknown value or a stand-in that answers anything else means the
    default, All cells in the well."""
    combo = getattr(win, "_export_cells_combo", None)
    try:
        data = combo.currentData() if combo is not None else None
    except Exception:
        return False
    return data == EXPORT_CELLS_BAND


#: The cells whose KEPT spectra were not measured at their band's own focus alone (2026-10-20): from an all-cells
#: run, a sensor grid, a file that could be either, or a mix of two focuses. The band list says "measured at one
#: focus" for them instead of "✓ complete".
ONE_FOCUS_KEY = "cells_measured_at_one_focus"
#: Results answered as measured at one focus: no focal band is marked complete because of them.
_ONE_FOCUS_KINDS = ("all", "ambiguous", "sensor")


def _record_exports(state, entries):
    """Append the coordinate files an export just wrote to the session's record (``export_record``), which a
    returned result is matched against to tell an all-cells run from a band's (spec §4.1)."""
    from raman.targeting import export_record as _er
    state.update({_er.KEY: _er.appended(state.get(_er.KEY), entries)})


def _drop_partial(path):
    """Remove a file this app was itself still writing (``….writing``) and never handed to anyone — never a
    coordinate file of the operator's."""
    import os as _os
    try:
        if _os.path.isfile(path):
            _os.remove(path)
    except OSError:
        _logger.debug("leaving the partial file %s", path, exc_info=True)


def _held_points(result):
    """``{cell_id: {sub_point, ...}}`` the analysis holds — the merge keeps the FIRST spectrum of each point."""
    return {int(cid): set(subs) for (kind, cid), subs in (getattr(result, "point_spectra", None) or {}).items()
            if kind == "cell"}


def _record_measured_focus(state, answer, first, grew):
    """Write what is known of the focus of a loaded result's cells, so the collection Z and the one-focus mark
    describe the spectra the analysis KEEPS. ``first``: cells whose spectra this result put in for the first time;
    ``grew``: cells that already had spectra and gained points from it. Returns the cells whose spectra now mix
    two focuses.

    * A one-focus result (all cells, a sensor grid, or a file that could be either): ``first`` cells are marked
      one-focus, with the grid's set-Z when that is known and no Z otherwise.
    * A band file's result: ``first`` cells get its set-Z (none when its files disagree) and no one-focus mark.
    * A ``grew`` cell whose earlier focus differs from this result's — one-focus vs a band, or two set-Z — mixes
      two focuses: marked one-focus, no Z. Points added at the same set-Z change nothing."""
    from raman.targeting import export_record as _er
    one = {int(c) for c in (state.get(ONE_FOCUS_KEY) or ())}
    cz = {int(k): float(v) for k, v in (state.get("cell_collect_z") or {}).items()}
    z = (answer.entry or {}).get("set_z")
    one_focus = answer.kind in _ONE_FOCUS_KINDS
    for c in first:
        if one_focus:
            one.add(c)
        else:
            one.discard(c)
        if z is not None and answer.kind in (_er.BAND, _er.SENSOR):
            cz[c] = float(z)
        else:
            cz.pop(c, None)
    mixed = set()
    for c in grew:
        if answer.kind == _er.SENSOR:            # the same grid run again: its set-Z again
            same = z is not None and c in one and c in cz and abs(cz[c] - float(z)) < 1e-6
        elif one_focus:                           # one focus again, on a cell already at one focus, no Z
            same = c in one and c not in cz
        else:                                     # the same band's set-Z again
            same = z is not None and c not in one and c in cz and abs(cz[c] - float(z)) < 1e-6
        if not same:
            mixed.add(c)
            one.add(c)
            cz.pop(c, None)
    state.update({ONE_FOCUS_KEY: one, "cell_collect_z": cz})
    return mixed


def _wells_of_points(state, points):
    """``[well_id or None]`` for each ``(x, y)`` (full-res BF pixels) on a multi-coverslip slide, by the
    SAME membership rule the whole-population export tags its cells with (``capture_split.stamp_wells``:
    the well's box and, on a slide of circular wells, its disc). All ``None`` off a slide.

    Module-level and handed the state, so the band export, the blank builder and the tests all reach one
    rule. A point's ``'{well}__'`` name prefix is the ONLY thing that routes a returned spectrum back to
    its sample: a well opened off the slide loads only the points named for it.
    """
    regions = state.get("slide_regions")
    if not regions:
        return [None] * len(points)
    from raman.session.capture_split import stamp_wells as _stamp
    return [c.get("well") for c in _stamp([{"x": x, "y": y} for x, y in points], regions,
                                          state.get("slide_region_wells") or None)]


def _blanks_left_out_message(active_well, parts):
    """What an opened well's load of a slide result left out of its BLANKS, or None when it kept all.

    ``parts`` is the result split by well (``pointlist_results.partition_result_by_well``). Only the
    active well's part is loaded, which is right for cells and for blanks alike — a blank measures the
    substrate under its own well — but a background point that silently fails to arrive is how a run
    ends up with no background reference, so the count and the reason are always stated. Blanks with no
    well tag were placed between wells, or exported before blanks carried one."""
    from raman.session import pointlist_results as _plr

    def _n_blanks(spec):
        return sum(1 for k in _plr.classify_point_names(list(spec or {}))[0].values() if k == "blank")

    other = {w: _n_blanks(s) for w, s in parts.items() if w not in (None, active_well)}
    other = {w: n for w, n in sorted(other.items()) if n}
    untagged = _n_blanks(parts.get(None))
    n = sum(other.values()) + untagged
    if not n:
        return None
    why = []
    if other:
        why.append(f"{sum(other.values())} belong to other wells ("
                   + ", ".join(f"{w}: {k}" for w, k in other.items()) + ")")
    if untagged:
        why.append(f"{untagged} carry no well (placed between wells, or exported before blanks were "
                   f"named for their well)")
    own = _n_blanks(parts.get(active_well))
    return (f"{n} blank(s) in this file were left out of well {active_well}: " + "; ".join(why)
            + f". A blank measures the substrate under its own well, so only {active_well}'s "
            f"({own}) are loaded here. To use the others, load this file with no well open (the whole "
            f"slide)." + ("" if own else f" {active_well} has no background of its own in this file: "
                                         f"place a blank inside it and export again."))


def _dummy_blank_targets(n, wells=None):
    """``n`` placeholder blank targets: the right COUNT for a plan whose blank positions do not matter
    (a preview or a time estimate), without the real blank builder's ``_state`` side effects.

    ``wells`` is the well each placed blank sits in (``_wells_of_points``), so a placeholder carries the
    SAME ``'{well}__'`` tag the export will write (``pointlist_results.well_tagged_name``, applied in
    ``_build_blank_targets``). It is not cosmetic: the per-well split FILES a blank by that tag, so
    untagged placeholders made the preview report every blank as written to no file and every well as
    having no background, for an export that then gave each well its own blank — the preview
    contradicting the very file it was previewing. Off a slide, or where the wells are not known, the
    names are unchanged."""
    from raman.core.blank_ids import blank_point_name as _bpn
    from raman.session.pointlist_results import well_tagged_name as _wtn
    from raman.targeting.targeting import TargetPoint as _TP
    ws = list(wells or [])
    return [_TP(name=_wtn(ws[i] if i < len(ws) else None, _bpn(i)), x_um=0.0, y_um=0.0,
                kind="blank", source_label=0) for i in range(int(n))]


def _placed_blank_wells(state):
    """The well of each PLACED blank (the state's ``blank_px``), for the preview's placeholder blanks."""
    return _wells_of_points(state, list(state.get("blank_px") or []))


#: Below this many complete landmarks the leave-one-out check is not assessed (2026-10-02). With three, each
#: landmark is predicted from a fit to the other TWO — exactly determined, so two landmarks close together set
#: the rotation from a short baseline: on the real Doxo A5 well, three central landmarks gave a 59.5 um
#: held-out residual while the same three predicted the other 17 landmarks to a median 3.5 um (worst 8 um).
#: The accuracy region (core.landmarks.AccuracyRegion) still bounds every target at three.
LOO_MIN_LANDMARKS = 4


class AcquisitionMixin(_Base):
    # ------------------------------------------------------------------ #
    # Phase-B methods — converted from `_state`-only closures in open().  #
    # symtable proved each reads only `_state` from open()'s scope, so    #
    # they resolve self._state (the same AppState object) identically.    #
    # ------------------------------------------------------------------ #
    def _invalidate_sample_pts_cache(self):
        """Drop all cached preview geometry. Call on any mosaic_cells swap
        (re-segmentation or session load): cell ids are re-numbered from
        scratch, so old cached points would be reused for new geometry.

        ...and end the point-layout epoch (:meth:`_point_layout`), so the next question re-reads the
        nucleus layer and the cells. The A–G placements themselves are kept: each is keyed on a hash of
        its exact inputs (raster, own nucleus, wall band), so an unchanged cell is reused and a changed one
        placed again — never served stale."""
        self._state.update(sample_pts_cache={})
        self._ag_epoch = None
        try:                                  # cell set changed -> refresh export preview
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

    def _on_well_geometry_changed(self):
        """A well's outline moved, appeared or went (SlideRegionsMixin's sync, on a real change only). The A–G
        rules judge a cell against where its well's segmenter cut cells off, so the layout epoch ends and
        the sample-point cache is dropped HERE (review 2026-10-02: a circle dragged after segmenting kept
        serving the old wall's points, and after a save and reopen the point list contradicted its own
        manifest). The layout's identity carries the well geometry too (``point_layout.border_signature``),
        so this is the prompt redraw, not the only guard; re-placing costs only the cells near the wall."""
        self._invalidate_sample_pts_cache()
        try:
            if self._chk_preview_pts.isChecked():
                self._update_sample_preview()
        except Exception:
            _logger.debug("sample-point preview refresh after a well edit skipped", exc_info=True)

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
        """The Raman points actually acquired per cell, at the positions the EXPORT RECORDED
        (``MergedResult.sample_points`` — fixed 2026-10-02: the overlay used to ignore them and replay
        every cell from its outline with the surviving-spectra count, a guess), replaying only the cells
        with no record — from the recorded points-per-cell of their band — and never a cell the A–G rules
        placed (``nucleus_points.replay_refused``: its unrecorded points are not drawn). As (x, y, label)
        with the nuclear/cytoplasm label once a nucleus layer exists. Cached in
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
                    pos = _ncp.reconstruct_point_positions(
                        _cbi, by_cell, sample_points=getattr(br, "sample_points", None) or None,
                        band_npts=self._state.get("band_npts"),
                        cell_band=(self._state.get("band_plan") or {}).get("cell_band"),
                        um_per_px=self._measurement_um_per_px())
                    _mask = self._state.get("nucleus_mask")
                    if _mask is not None:
                        # Label each acquired point nuclear/cytoplasm against the
                        # current nucleus mask, so points recolor as soon as nuclei
                        # are segmented (no need to run the Ask analysis first).
                        # ...each cell's points against its OWN nucleus (nucleus_link), judged against
                        # EVERY cell: an excluded neighbour still owns the nucleus it holds most of.
                        _labs = _ncp.label_points(pos, _mask, cells=cells)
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
        from raman.app import dialogs
        return dialogs.confirm(
            self,
            f"You have {len(_exp)} exported and {len(_col)} collected band(s) "
            "tracked for this acquisition.\n\nRecomputing the bands (which a "
            "tolerance / gate / exclusion change triggers) can RENUMBER them and "
            "clear that per-band export / collection / points-per-cell tracking. "
            "What is cleared is recorded to the band audit trail (saved with the "
            "session) either way.\n\nContinue and recompute?",
            destructive=True)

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
            # On a slide a blank inside a well is named for that well, exactly as that well's cells are:
            # an opened well keeps only points tagged with its own id, so an untagged blank reached no
            # well at all (export harness, 2026-09-21: an opened well kept 0 of 6 blanks, one of them
            # inside it). A blank between wells stays untagged — it measures no well's substrate. Off a
            # slide: unchanged.
            import dataclasses as _dc_bt
            from raman.session.pointlist_results import well_tagged_name as _wtn_bt
            targets = [_dc_bt.replace(t, name=_wtn_bt(w, t.name))
                       for t, w in zip(targets, _wells_of_points(self._state, bpx))]
            self._state["_blank_diag"] = f"{len(bpx)} blanks"
            return targets
        except Exception as _be:
            import traceback as _tb; _tb.print_exc()
            self._state["_blank_diag"] = f"blank error: {_be}"
            return []

    def _measurement_um_per_px(self):
        """The µm/px a MEASUREMENT may use, or None — ``image_scale.measurement_scale``'s
        preference (the landmark fit first), never the registration question. The point
        sampler needs it to convert its optical separation floor and its laser-spot edge
        margin into this frame's pixels; with no scale in force those two limits are simply
        not claimed."""
        from raman.imaging.image_scale import measurement_scale as _ms
        return _ms(self._state)[0]

    def _cached_sample_points(self, cell, n):
        """Memoized per-cell sample points (see sample_pts_cache.py): full-res
        points keyed by (N, cell_id). First preview at a given N pays the
        compute; every later toggle (exclude, gate colour, band scope, show/hide)
        is a pure cache hit + the cheap ÷fac / brush re-apply.

        WHICH rules place them is :meth:`_point_layout` (2026-10-02): the A–G rules whenever the session
        has a nucleus layer — ``(k, x, y)`` with k the FIXED letter index, a QC-failed letter left out
        unless "Include Points That Fail QC" is ticked, a skipped cell ``[]`` — else the old spread
        sampler, ``(x, y)``. Read them through ``point_layout.indexed_points``.

        The layout's ``variant`` rides along — not as part of the key: for the spread layout the µm/px
        in force (its physical limits are converted with it), for the A–G layout the layout id, the
        nucleus layer's signature, the parameters and the QC choice — so any of those changing drops the
        cache rather than serving points placed under the previous one."""
        from raman.core import sample_pts_cache as _spc
        lay = _point_layout_of(self)         # a module function: a stand-in window reaches the real one
        if lay.is_ag:
            return _spc.cached_points(self._state.setdefault("sample_pts_cache", {}), cell, n,
                                      lay.points, variant=lay.variant)
        umpp = lay.um_per_px
        return _spc.cached_points(
            self._state.setdefault("sample_pts_cache", {}),
            cell, n, lambda c, k: _sample_points_for_cell(c, k, um_per_px=umpp),
            variant=umpp)

    def _include_failed_points(self):
        """The "Include Points That Fail QC" tick (``targeting_point_layout.include_failed_points``)."""
        return _tpl.include_failed_points(self)

    def _sample_points_variant(self):
        """The sample-point cache's variant for the layout in force, without placing anything
        (``targeting_point_layout.sample_points_variant``) — what a session save tags its cache with."""
        return _tpl.sample_points_variant(self)

    def _on_include_failed_toggled(self):
        """"Include Points That Fail QC" changed: the cache variant carries the choice, so the preview, the
        time estimate and the export preview re-plan from the SAME placements with the failed points in or
        out. Ticking it is a departure from the A–G rules, so it is said in orange."""
        if self._include_failed_points():
            self._log("“Include Points That Fail QC” is on: points that fail the A–G QC will be written to the "
                      "point list (recorded in the manifest).", color="orange")
        if self._chk_preview_pts.isChecked():
            self._update_sample_preview()
        try:
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

    def _point_layout(self):
        """The point layout the planner, the preview and the exports place with: the A–G rules whenever the
        session has a nucleus layer, else the older spread layout and why
        (``targeting_point_layout.point_layout_of``)."""
        return _point_layout_of(self)

    def _live_band_blanks(self, bp, sync_ids=True):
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
        never raises into export).

        ``sync_ids=False`` reads without writing the reconciled ids back: the time estimate
        needs only each band's COUNT, and ``blank_ids`` is a saved key, so writing it from a
        display refresh would mark a just-opened session unsaved."""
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
            if sync_ids:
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
        """Build + cache the smoothed two-blue band FILL (dark = even band, light = odd). The alternating
        parity colours ARE the focal banding: a band's colour depends ONLY on its index parity and never
        changes because the band was exported or collected. That acquisition state is shown by the
        steel-blue measured cells + the band list — recolouring the stripe (the old amber 'in-flight'
        tint) broke the very pattern the operator reads the banding from, so it is gone. Every cell-bearing
        band in the CURRENT plan is painted (consistent across live AND review), using the plan's own idx
        field so the stripes stay aligned. Cached; rebuilt only when the plan changes. Returns (rgba, (W, H))."""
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
        in_band = _np_bo.isin(idx, _np_bo.array(sorted(bp["band_cells"].keys()) or [-1]))
        rgba = _np_bo.zeros((G, G, 4), dtype=_np_bo.uint8)
        paint = inh & in_band
        _even = paint & (idx % 2 == 0)
        _odd = paint & (idx % 2 == 1)
        rgba[_even, :3] = _np_bo.array([25, 65, 150], _np_bo.uint8)   # dark blue (even band)
        rgba[_even, 3] = 95
        rgba[_odd, :3] = _np_bo.array([120, 180, 235], _np_bo.uint8)  # light blue (odd band)
        rgba[_odd, 3] = 95
        try:                                  # bilinear upscale -> smooth edges
            rgba = _zoom(rgba, (4, 4, 1), order=1).astype(_np_bo.uint8)
        except Exception:
            _logger.debug("bilinear upscale of band-fill overlay for smooth edges failed", exc_info=True)
        cached = (rgba, (fld["W"], fld["H"]))
        self._state["band_fill_rgba"] = cached
        return cached

    def _focus_surface_or_none(self, transform):
        """Fit the focus height map from the Z-complete landmarks in the BF-PIXEL frame (P1-6b), then
        present it in stage µm through ``transform`` (THIS visit's pixel→stage similarity). Anchoring
        the surface to the frozen pixel frame — not stage coords — is what lets a re-mounted slide read
        the same surface through its own transform instead of stale day-0 stage coordinates. Returns
        (surface, note) on success or (None, reason). Requires >=6 focus-Z landmarks.

        (Model note: the surface is the ORIGINAL interpolating thin-plate-spline RBF (HeightMap.fit_pixel_frame
        selects it with ≥10 landmarks, else a plane for a sparse re-visit). It follows the focal-plane
        topography, so the focal bands undulate along the contour as they did before the 2026-07-16 plane
        rewrite; the pixel frame keeps the re-mount robustness that superseded the stage-frame RBF, and a
        thin-plate-spline is affine-covariant so the frame does not change its shape.)"""
        from raman.core import landmarks as _lmk
        from raman.imaging.height_map import HeightMap as _HM, stage_surface as _stage_surf
        px, z = _lmk.landmark_pixel_z_arrays(self._state["landmarks"])
        # One focus Z is enough for a flat sample (2026-10-02): 1-2 give a flat focus, 3+ a plane, 10+ the
        # spline. Z is never what stops an export.
        if px.shape[0] < 1:
            return None, "enter a focus Z for at least one landmark"
        try:
            # Hand-typed landmark Z are DELIBERATE measurements — fit them all (no autofocus-style
            # outlier rejection, which would drop good points and shrink the trustworthy hull). A
            # genuinely bad value shows up as a high leave-one-out RMS the user can see + fix.
            hm = _HM.fit_pixel_frame(px, z)
        except Exception as _e:
            return None, f"surface fit failed: {_e}"
        surf = _stage_surf(hm, transform)
        import math as _m_fs
        _rms_txt = (f"RMS {hm.rms_residual_um:.2f} µm" if _m_fs.isfinite(hm.rms_residual_um)
                    else "too few for an accuracy check")
        return surf, (f"surface ({hm.kind}): {hm.n_used} landmark(s) used, {_rms_txt} (BF-pixel frame)")

    def _refresh_focus_accuracy(self, hm):
        """Surface the focus-Z surface's leave-one-out reliability — its RMS and the single worst landmark —
        in the Focal Z-Banding panel, coloured green/red against ``targeting.focus_surface_rms_warn_um``. The
        surface INTERPOLATES the hand-typed landmark Z with no outlier rejection, so a mistyped Z would move
        cells across bands while the in-sample residual stays ~0; this leave-one-out readout is the honest
        signal, and naming the worst landmark points the operator straight at a suspect coordinate. ``hm`` is
        the fitted HeightMap (or None to clear the readout)."""
        lbl = getattr(self, "_lbl_focus_accuracy", None)
        if lbl is None:
            return
        import numpy as _np_fa
        res = None if hm is None else getattr(hm, "loo_residuals_um", None)
        if res is None or len(res) == 0:
            lbl.setText(""); lbl.setToolTip(""); lbl.setVisible(False); return
        res = _np_fa.abs(_np_fa.asarray(res, dtype=float))
        rms = float(getattr(hm, "rms_residual_um", 0.0))
        _wk = int(_np_fa.argmax(res)); worst = float(res[_wk])
        _kind = "spline" if getattr(hm, "kind", "") == "tps" else "plane"
        _tc = self._cfg.get("targeting", {})
        _warn_rms = float(_tc.get("focus_surface_rms_warn_um", 2.0))
        _warn_worst = float(_tc.get("focus_surface_worst_warn_um", 4.0))
        _label = self._focus_worst_landmark_label(hm, _wk)
        _txt = (f"Focus surface fit: RMS {rms:.2f} µm ({_kind}, {hm.n_used} landmarks); "
                f"worst {_label} off {worst:.1f} µm")
        lbl.setToolTip("Leave-one-out reliability of the focus-Z surface. The 'worst' landmark is the one "
                       "whose focus Z is least consistent with the others — a likely typo if large. A single "
                       "bad landmark is flagged by ITS residual, not the averaged RMS (which would dilute it).")
        # Warn on the WORST single landmark (the typo detector — one bad Z barely moves the averaged RMS on a
        # many-landmark well) OR on a generally-noisy surface (RMS). Name whichever tripped.
        _reasons = []
        if worst > _warn_worst:
            _reasons.append(f"{_label} is off {worst:.1f} µm (> {_warn_worst:.1f}) on leave-one-out — likely "
                            f"a mistyped focus Z")
        if rms > _warn_rms:
            _reasons.append(f"overall RMS {rms:.2f} µm (> {_warn_rms:.1f}) — the focus surface is noisy")
        if _reasons:
            lbl.setStyleSheet("color: #b00; font-weight: bold;")
            lbl.setText(f"⚠ {_txt} — " + "; ".join(_reasons) + ".")
            self._log(f"WARNING: focus-surface fit unreliable — " + "; ".join(_reasons)
                      + ". A wrong focus Z pushes cells into the wrong band; worth checking.", color="red")
        else:
            lbl.setStyleSheet("color: #0a6a0a;")
            lbl.setText(_txt)
        lbl.setVisible(True)

    def _focus_worst_landmark_label(self, hm, k):
        """Display label ('L{n}') of the k-th FIT landmark — mapping the residual index back through the
        finite filter and the Z-complete subset to the operator's landmark list. Best-effort ('#k')."""
        from raman.core import landmarks as _lmk_fa
        zc = _lmk_fa.z_complete_landmarks(self._state.get("landmarks") or [])
        kept = getattr(hm, "kept_mask", None)
        if kept is not None:
            kept = list(kept)
            zc = [zc[j] for j in range(len(zc)) if j < len(kept) and kept[j]]
        if 0 <= k < len(zc):
            return str(zc[k].get("label") or f"#{k + 1}")
        return f"#{k + 1}"

    def _accuracy_limit_um(self):
        """The accuracy limit (um) in the Fit Accuracy box — the operator's since 2026-10-21. ``getattr`` because
        the headless export harnesses stand a window up without the box, and those have the default."""
        from raman.core import landmarks as _lmk
        spin = getattr(self, "_accuracy_limit_spin", None)
        return float(spin.value()) if spin is not None else _lmk.TARGET_ACCURACY_LIMIT_UM

    def _live_accuracy_setting(self, include_low=False):
        """The accuracy setting in force now: today's rule at the limit in the box. The form a band plan records
        (``band_plan["accuracy"]``, saved as ``band_accuracy``), with the cells it held back added there."""
        from raman.core import landmarks as _lmk
        return {"rule": _lmk.ACCURACY_RULE, "limit_um": self._accuracy_limit_um(), "include_low": bool(include_low)}

    def _accuracy_region(self, cal=None, setting=None):
        """The targeting trust region for the complete landmarks (core.landmarks.AccuracyRegion), or
        None below 3 complete landmarks. ``cal`` is a fit already in hand (its RMS sets the scatter);
        otherwise the landmarks are fitted here. ``setting`` is a band plan's recorded accuracy setting (rule,
        limit, include) — None for the live limit in the box. Carries the operator's export override
        (``_export_include_low_accuracy``) while an export that chose it is running."""
        import numpy as _np_ar
        from raman.core import landmarks as _lmk
        pix = self._corner_pts()
        if len(pix) < 3:
            return None
        if cal is None:
            stage = self._read_stage_pairs()
            if stage is None:
                return None
            try:
                from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
                tcfg = self._cfg.get("targeting", {})
                cal = _fps(_np_ar.array(pix, dtype=float), _np_ar.array(stage, dtype=float),
                           min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                           source_size=self._state.get("bf_img").shape, auto_flip=True)
            except Exception:
                return None
        _s = setting or {}
        return _lmk.AccuracyRegion(
            pix, float(cal.rms_residual_um),
            limit_um=float(_s.get("limit_um", self._accuracy_limit_um())),
            rule=_s.get("rule", _lmk.ACCURACY_RULE),
            include_all=bool(_s.get("include_low")) or bool(getattr(self, "_export_include_low_accuracy", False)))

    def _banding_candidates(self):
        """The cells Compute Bands chooses among, before the accuracy limit, the gate and the per-well sample:
        segmented, not excluded, and not measured in an earlier round (acquisition_session.banding_candidates)."""
        from raman.core.acquisition_session import banding_candidates as _band_cand
        return [c for c in _band_cand(self._state.get("mosaic_cells") or [],
                                      self._state.get("acquisition_sessions") or [],
                                      self._state.get("draft_round") is not None)
                if not c.get("excluded")]

    def _gated_cells_for_banding(self, accuracy=None, held_back=None):
        """(cells, stage_xy (N,2), cell_ids (N,), transform, cell_group) for the
        CURRENT gated selection — the SAME cells the gated export would produce:
        excluded cells dropped, FL target-gates applied (capped), held to the
        accuracy limit, mapped to stage µm. `cell_group` maps cell_id -> sanitized
        gate label (present only for target-gate cells) so the export bakes the
        gate into each point name and the collected Raman keeps that label. None
        on any precondition failure. ``accuracy`` is the setting to band under (None: the box's limit, no
        cell beyond it included); the ids of the cells beyond its limit are appended to ``held_back`` when a
        list is given, whether or not they were included — they used to be counted and thrown away."""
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
        cells = self._banding_candidates()
        # The accuracy region, not the hull (2026-10-02): cells beyond the landmarks are banded too, unless
        # their expected targeting error exceeds the limit — and then too, when the operator chose to include
        # them at Compute Bands (2026-10-21).
        _region = self._accuracy_region(cal, setting=accuracy)
        if _region is not None and cells:
            _beyond = _region.beyond_limit(cells, fac)
            if held_back is not None:
                held_back.extend(int(c.get("id", -1)) for c in _beyond)
            if _beyond and not _region.include_all:
                _out = {id(c) for c in _beyond}
                cells = [c for c in cells if id(c) not in _out]
        # ONLY the gate chosen in "Gate used for targeting" — other colors' gates never select or exclude
        # cells (one color at a time, so a cell is never targeted twice under two colors' labels).
        from raman.imaging import fl_slots as _fls_gc
        gates = _fls_gc.gates_for_targeting(self._state.get("fl") or {})
        g_excl, g_targets = _flcx.resolve_gates(cells, gates)
        cells = [c for c in cells if c.get("id") not in g_excl]
        # The cells the A–G rules give no point, out BEFORE the gate's top N and the per-well sample size —
        # the whole-population planner's step 3a (review 2026-10-02): drawn first, they spent the operator's
        # "Cells to collect per well", and banded, they stood in the coverage as targets never measured.
        cells, g_targets = self._drop_cells_the_layout_skips(cells, g_targets)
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
        cells = self._cap_banding_cells_per_well(cells)
        if not cells:
            return None
        pix = _np_gc.array([[c["x"] / fac, c["y"] / fac] for c in cells],
                           dtype=float)
        stg = _apsim(cal.transform, pix)
        ids = _np_gc.array([int(c.get("id", i + 1))
                            for i, c in enumerate(cells)], dtype=int)
        return cells, stg, ids, cal.transform, cell_group

    def _drop_cells_the_layout_skips(self, cells, g_targets):
        """``(cells, g_targets)`` without the cells the A–G layout gives no point (R0), said in the log with
        the reasons; unchanged with the spread layout. For the focal-band candidates: a banded cell the rules
        skip would use up a place in the per-well sample and stay "remaining" in the coverage for ever.

        Not for a round whose bands were already exported without the A–G rules (every round before
        2026-10-02, or one begun before nuclei were segmented): its band plan is recomputed on reopen, and
        taking cells out of it then would move the band membership — and with it the band indices its
        recorded ``band_npts`` / ``bands_exported`` are keyed by — of a round already in progress. Kept, and
        said; a new round drops them."""
        lay = _point_layout_of(self)
        if not getattr(lay, "is_ag", False) or not cells:
            return cells, g_targets
        r0 = lay.skipped([int(c.get("id", -1)) for c in cells])
        if not r0:
            return cells, g_targets
        from raman.targeting.point_layout import skip_reason_counts as _src_b, skipped_text as _skt_b
        if _tpl.round_started_without_ag(self):
            self._log(f"[bands] The A–G rules give {len(r0)} cell(s) no points — {_skt_b(_src_b(r0))}; they "
                      f"stay in this round's focal-band plan, whose bands were exported with the older spread "
                      f"layout, so its band membership does not move.", color="gray")
            return cells, g_targets
        self._log(f"[bands] The A–G rules give {len(r0)} cell(s) no points — "
                  f"{_skt_b(_src_b(r0))}; they are left out of the focal-band plan.", color="gray")
        return ([c for c in cells if int(c.get("id", -1)) not in r0],
                {lab: [i for i in ids if int(i) not in r0] for lab, ids in (g_targets or {}).items()})

    def _cap_banding_cells_per_well(self, cells):
        """Apply the operator's per-well sample size to the FOCAL-BAND candidate list.

        The band path never reaches ``plan_gated_targets``, where the cap binds for the
        whole-population export: ``_compute_band_plan`` bins these cells and ``_export_one_band``
        writes straight out of the band plan. So the cap is applied here, once, BEFORE the bands are
        assigned — the band list, the band preview and every band's export then inherit one sampled
        set. Applying it per band instead would multiply it by the number of bands.

        The well a cell belongs to is derived the way the export planner derives it, from
        ``slide_regions`` and the circular wells' shapes (so a cell on the PDMS between two wells is
        not counted into either). That has to happen on COPIES: ``stamp_wells`` copies rather than
        tagging the live whole-slide segmentation, and ``band_plan["cells"]`` must stay those live
        dicts, because ``_export_one_band`` re-reads ``c["excluded"]`` off them to honour an exclusion
        made after Compute Bands. So the copies decide which ids survive and the originals ship. No
        slide regions → no ``well`` on any cell → one group, which is the cap's documented
        single-coverslip behaviour.
        """
        cap = self._max_cells_per_well()
        if cap <= 0 or not cells:
            return cells
        from raman.core import acquisition_session as _ras_cap
        from raman.targeting.targeting_export import cap_cells_per_well as _ccpw
        # The SAME seed the whole-population export draws with, so an operator who checks the gated
        # preview and then computes bands acquires that subsample, not a second independent one.
        _draft_cap = self._state.get("draft_round")
        _seed_cap = _ras_cap.round_target_seed(
            getattr(_draft_cap, "session_id", None) if _draft_cap else None)
        _regions_cap = self._state.get("slide_regions")
        if _regions_cap:
            from raman.session.capture_split import stamp_wells as _stamp_cap
            _tagged = _stamp_cap(cells, _regions_cap,
                                 self._state.get("slide_region_wells") or None)
        else:
            _tagged = cells
        _kept, _n_dropped = _ccpw(_tagged, cap, _seed_cap)
        _keep_ids = {int(c.get("id", -1)) for c in _kept}
        if _n_dropped:
            self._log(f"Cells to collect per well is {cap}: {_n_dropped} cell(s) are left out of the "
                      f"focal-band plan. To include more, raise \"Cells to collect per well\" and "
                      f"press Compute Bands again.", color="gray")
        return [c for c in cells if int(c.get("id", -1)) in _keep_ids]

    def _reset_band_lifecycle(self):
        """A new round re-mounts the coverslip, so the previous round's band-INDEX-keyed state
        (bands_exported / bands_collected / band_npts / band_timestamps) names bands that no longer
        exist. Clear it and the cached plan/fill so the new round starts from a fresh recompute.
        bands_exported must be cleared here explicitly: nulling _band_plan_sig below disables the
        _compute_band_plan self-heal (gated on the sig being non-None) that would otherwise drop it,
        so a stale round's export markers would bleed into the new plan's band list/overlay.
        cell_collect_z is NOT cleared — it is per-cell provenance (new cells each round → accumulates
        without collision)."""
        self._state["bands_exported"] = set()
        self._state["bands_collected"] = set()
        self._state["band_npts"] = {}
        self._state["band_timestamps"] = {}
        self._state["band_plan"] = None
        self._state["_band_plan_sig"] = None
        self._state["band_fill_rgba"] = None
        self._state.update(band_accuracy=None)    # the last round's answer about cells beyond the limit
        # The record of files exported for the previous mount: a result of the new round must not be matched to
        # them (2026-10-20). Cells measured then are not in the new round.
        self._state.update(exported_cell_files=[])

    def _compute_band_plan(self, accuracy=None):
        """Fit the surface + assign bands for the gated cells; store in
        _state['band_plan']. Returns (True, note) or (False, reason). ``accuracy`` is the setting to band
        under — the operator's answer at Compute Bands, or a reopened well's recorded one; None is the box's
        limit with no cell beyond it included. The plan records it with the cells it held back
        (``band_plan["accuracy"]``, saved as ``band_accuracy``)."""
        import numpy as _np
        from raman.imaging import focal_bands as _fbx
        _acc = dict(accuracy) if accuracy else self._live_accuracy_setting()
        _held = []
        # Get THIS visit's pixel→stage transform first — the pixel-frame focus surface (P1-6b) is
        # presented in stage µm through it, so the surface build needs the transform in hand.
        sel = self._gated_cells_for_banding(_acc, _held)
        _acc = {"rule": str(_acc.get("rule")), "limit_um": float(_acc.get("limit_um")),
                "include_low": bool(_acc.get("include_low")), "held_back": sorted(set(_held))}
        _beyond_note = ""
        if _acc["held_back"]:
            _n_b = len(_acc["held_back"])
            if _acc["include_low"]:
                self._log(f"[bands] {_n_b} cell(s) beyond the {_acc['limit_um']:g} µm accuracy limit are banded "
                          f"too, as chosen.", color="orange")
            else:
                self._log(f"[bands] {_n_b} cell(s) beyond the {_acc['limit_um']:g} µm accuracy limit are left out "
                          f"of the focal bands.", color="gray")
            _beyond_note = (f" · {_n_b} beyond the accuracy limit "
                            + ("included" if _acc["include_low"] else "left out"))
        if sel is None:
            self._state["band_plan"] = None
            self._state.update(band_accuracy=None)
            self._refresh_focus_accuracy(None)   # no fit -> clear the readout (don't leave a stale green one)
            return False, "no gated cells / calibration not ready" + _beyond_note
        cells, stg, ids, transform, cell_group = sel
        surf, note = self._focus_surface_or_none(transform)
        self._refresh_focus_accuracy(getattr(surf, "_hm", None))   # surface reliability readout + worst-landmark flag
        if surf is None:
            self._state["band_plan"] = None
            return False, note
        tol = float(self._band_tol_spin.value())
        # include_extrapolated=False: a cell OUTSIDE the focus-surface hull (the Z-complete-landmark hull)
        # has only an EXTRAPOLATED predicted Z, so it is NOT given a band and never exported. Otherwise it
        # would be binned by a Z the surface only guessed and measured at that band's set-Z — and the
        # curvature-aware surface makes that guess much larger than the old plane did (up to several µm,
        # the exact focus error this surface work exists to remove). The cell hull-clip upstream uses the
        # COMPLETE-landmark hull (pixel+stage, for the pixel→stage calibration); if a corner landmark has
        # no focus Z, that hull is a superset of the surface hull, and only this gate stops a gap cell from
        # being acquired out of focus. Herb's wells (all landmarks Z-complete) have no gap, so this is a
        # no-op there and a safety net elsewhere.
        # include_extrapolated=True since 2026-10-02: a cell beyond the focus-Z landmarks gets the band of
        # its EXTRAPOLATED Z (a plane outside the landmarks, HeightMap.predict_pixel) instead of being
        # dropped — Herb's samples are flat, and Z must not be what limits a run. Said, not hidden.
        plan = _fbx.assign_bands(stg, surf, tol, include_extrapolated=True)
        cell_band = {}
        band_cells = {}
        for i, cid in enumerate(ids.tolist()):
            bidx = _band_of_index(plan, i)
            if bidx is None:
                continue
            cell_band[int(cid)] = int(bidx)
            band_cells.setdefault(int(bidx), []).append(int(cid))
        _n_extrap = len(plan.extrapolated_indices)
        if _n_extrap:
            self._log(f"[bands] {_n_extrap} gated cell(s) lie beyond the landmarks with a focus Z; their "
                      f"focus is extrapolated (a plane) and they are banded by it. Add a focus Z near them "
                      f"if the sample is not flat there.", color="gray")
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
        import copy as _copy_bp
        import math as _math_bp
        from raman.imaging import fl_slots as _fls_bp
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
        _fl_bp = self._state.get("fl") or {}
        _gates_used = _copy_bp.deepcopy(_fls_bp.gates_for_targeting(_fl_bp))
        self._state["band_plan"] = {
            "plan": plan, "surface": surf, "transform": transform,
            "tolerance_um": tol, "z0_um": float(plan.z_min_um),
            "n_bands": int(plan.n_bands), "n_raw_bins": int(plan.n_raw_bins),
            "cell_ids": ids.tolist(), "cell_band": cell_band,
            "band_cells": band_cells, "cells": cells,
            "cell_group": cell_group,               # cell_id -> gate label
            # The targeting gate the band cells were selected with. The band export reuses this
            # snapshot, so the preview warns when the live choice/thresholds have since changed.
            "gates_used": _gates_used,
            # ... and the readouts that gate read (per gated color: provenance alignment + a digest of
            # every cell's value). Recomputing readouts leaves the gate dict unchanged, so without this a
            # realign + recompute cleared every warning while the band export still wrote the cells the
            # OLD readouts selected (review finding, 2026-09-15).
            "readouts_used": {cid: _fls_bp.readout_basis(_fl_bp, self._state.get("mosaic_cells"), cid)
                              for cid in _gates_used},
            "band_blanks": band_blanks,             # band_idx -> [blank idx]
            "blank_stg": _blank_stg,                # [[x_um, y_um], …] by blank idx
            "blank_ids_snap": _blank_ids_snap,      # stable id by blank idx (fallback)
            # The per-well sample size these cells were drawn under, so a later change to it can be
            # recognised as making this plan stale (_on_max_per_well_changed).
            "max_per_well": self._max_cells_per_well(),
            # The accuracy setting the cells were banded under, and the cells it held back (2026-10-21): a
            # reopen re-bands under it, a later change of the limit is recognised as making the plan stale, and
            # each band's export manifest records it.
            "accuracy": _acc,
        }
        self._state.update(band_accuracy=dict(_acc))
        self._state.analysis.invalidate()     # plan/transform changed → drop field + fill cache
        self._state["selected_band"] = None
        return True, (f"{plan.n_bands} bands · {note} · "
                      f"{len(plan.extrapolated_indices)} with extrapolated focus" + _beyond_note)

    def _plan_targets(self, transform, blanks=(), *, design_detail=False):
        """Plan the WITec targets for the current gated cells through the ONE
        pure planner (targeting_export.plan_gated_targets), so EVERY export
        entry point measures the SAME cells with the SAME naming, hull clip,
        points/cell and focal tiling. Qt/_state glue only: gathers the cells,
        the landmark hull, the FL gates and the pts/cell / focal-tile / combine
        knobs, then delegates. ``blanks`` is passed IN (the caller builds them
        via _build_blank_targets) so this can be called with NO blanks to probe
        whether anything will export BEFORE paying the blank build's _state side
        effects — the pre-refactor code built blanks only after its error checks."""
        from raman.core import landmarks as _lmk
        from raman.core import acquisition_session as _ras
        from raman.targeting.targeting_export import plan_gated_targets as _pgt
        cells_all = self._state.get("mosaic_cells") or []
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        # The accuracy region (2026-10-02) — each cell's expected targeting error against the limit — in
        # place of the landmark hull; the planner treats it as its trust region.
        hull = self._accuracy_region()
        # ONLY the gate chosen in "Gate used for targeting" ({} = no fluorescence gate): other colors'
        # gates are remembered but never select or exclude cells.
        from raman.imaging import fl_slots as _fls_pt
        gates = _fls_pt.gates_for_targeting(self._state.get("fl") or {})
        npts = int(self._pts_per_cell_spin.value())
        tile_um = float(self._focal_tile_spin.value())
        combine = bool((self._state.get("fl") or {}).get("combine_export", True))
        # stat-6: inside a DRAFT round, randomise the target ORDER, seeded from the round's id. Cells
        # arrive in segmentation-label order, which correlates with size and position, so an interrupted
        # round would otherwise measure a subset biased by exactly the properties under study. Derived
        # from session_id → reproducible, so a re-export replays the same order. No draft (a legacy /
        # single-visit well) → None → input order, exactly the prior behavior.
        _draft = self._state.get("draft_round")
        _seed = _ras.round_target_seed(getattr(_draft, "session_id", None) if _draft else None)
        # A cell measured in an EARLIER round is never a candidate again: re-hitting it would record
        # laser dose, not storage time (spec §7 — no re-measuring as a drift anchor). The pre-existing
        # `measured_ids` cannot cover this: it is populated by loading a scan file THIS session, so a
        # well reopened weeks later has none and would re-target every prior cell. Without this the
        # mistake surfaces only at COMMIT, where merge_band_results refuses the cross-round re-claim
        # (crit-2) — correct, but after the instrument time is already spent. No committed rounds (a
        # legacy well) → candidate_cells returns everything → prior behavior exactly.
        _sessions = self._state.get("acquisition_sessions") or []
        if _sessions:
            _before = len(cells_all)
            cells_all = _ras.candidate_cells(cells_all, _sessions)
            if len(cells_all) != _before:
                self._log(f"{_before - len(cells_all)} cell(s) measured in earlier rounds are excluded "
                          f"from this round's targets.", color="gray")
        # Multi-coverslip slide: tag each cell with the coverslip well it sits on, so the ONE exported
        # point list carries which sample each point belongs to (the planner turns 'well' into a
        # '{well}__' name prefix, and the returned spectra route back by it). No slide regions -> a
        # single well -> unchanged. On a slide of circular wells a cell must also sit inside its well's
        # DISC (the box corners are PDMS), and where two wells' boxes overlap a cell goes to the disc it
        # is in, not the first box by name. Save Slide Wells files by the same shapes, so a returned
        # spectrum never names a well whose bundle lacks the cell. None = rectangles.
        #
        # On a slide, NO CELL REACHES THE PLANNER WITHOUT A WELL. A cell in no well used to export
        # untagged — PDMS debris between the wells became laser targets whose spectra reached no sample.
        # The gate recompute excludes such a cell on the live segmentation ("outside_wells"); a cell that
        # arrives here untagged anyway is excluded on its COPY for the same reason, so the planner counts
        # it with them rather than writing it. A cell inside a well that is not named yet never gets this
        # far: _export_block refuses the export until that circle is named or removed.
        _regions = self._state.get("slide_regions")
        if _regions:
            from raman.session.capture_split import OUTSIDE_WELLS as _OUT, stamp_wells as _stamp
            cells_all = _stamp(cells_all, _regions, self._state.get("slide_region_wells") or None)
            for _c in cells_all:                          # copies: the live cells are not touched
                if _c.get("well") is None and not _c.get("excluded"):
                    _c["excluded"] = True
                    _c["excl_reason"] = _OUT
        # "Wells to export": one file for the slide (as before), one file per well, or one well alone.
        # Passed to the ONE planner rather than post-processed here, so the preview, the written files
        # and the manifest are the same plan seen three ways.
        _split, _only = export_scope_choice(self)
        return _pgt(cells_all, hull, gates, transform, npts=npts,
                    tile_um=tile_um, blanks=list(blanks), fac=fac, combine=combine,
                    label_to_name=self._fl_label_to_name,
                    sampler=self._cached_sample_points, order_seed=_seed,
                    max_per_well=self._max_cells_per_well(),
                    split_by_well=_split, only_well=_only,
                    # The SAME scale the injected sampler was built with, so the shortfall the
                    # preview and the manifest report names its binding geometry in micrometres
                    # rather than in pixels of an unstated size.
                    um_per_px=self._measurement_um_per_px(),
                    # ...and the per-cell SAMPLING-DESIGN record only for the plan that is actually
                    # written. It costs 0.96 ms/cell (1.0 s on well A5's 1059 objects, ~3 s on a slide)
                    # and this method is what the live preview re-plans through on every spin-box
                    # click, so the preview asks for the O(1) half alone — enough to quote the floor
                    # that was really used — and the manifest, written once, carries the provenance.
                    design_detail=bool(design_detail),
                    # WHICH rules the sampler places with (the A–G rules with a nucleus layer), so the
                    # plan can say which cells they gave no point and which points QC left out.
                    layout=_point_layout_of(self))

    def _on_max_per_well_changed(self, *_a):
        """Cells to collect per well was edited. The whole-population plan follows on its own (the preview
        re-plans with the new cap); a focal-band plan does not — its cells were DRAWN under the cap at
        Compute Bands — so a plan drawn under a different cap is withdrawn, and the operator is told to
        press Compute Bands again. Recomputing here instead would fit the surface on every spin-box
        step and can raise the recompute confirmation mid-edit (or mid-restore). The per-band export /
        collection tracking is left in place: the next Compute Bands handles it exactly as it does for a
        tolerance change (kept if the layout is unchanged, audited and cleared if not)."""
        bp = self._state.get("band_plan")
        cap = self._max_cells_per_well()
        if bp is None or int(bp.get("max_per_well") or 0) == cap:
            self._refresh_export_preview()
            return
        self._state["band_plan"] = None
        self._state["selected_band"] = None
        self._state.analysis.invalidate()     # the band field + fill belonged to the withdrawn plan
        _all = "All cells in the well"
        _msg = (f"Cells to collect per well is now {cap if cap else _all}, but the focal bands were "
                f"computed with {int(bp.get('max_per_well') or 0) or _all} — press Compute Bands "
                f"again to band the new sample.")
        self._lbl_fb_status.setText("⚠ " + _msg)
        self._log(f"[bands] {_msg}", color="orange")
        self._refresh_band_list()             # -> the time estimate -> the export preview
        self._refresh_band_overlay()

    def _on_accuracy_limit_changed(self, *_a):
        """The accuracy limit box was set. The outline and its readout follow at once, and so does the whole-well
        export (it plans with the live limit). A focal-band plan banded under another limit or rule is withdrawn
        and the operator told to press Compute Bands, for the reason ``_on_max_per_well_changed`` gives: the band
        export writes straight out of the plan, so a stale one would export the cells of the old limit."""
        try:
            self._redraw_accuracy_limit()
        except Exception:
            _logger.debug("accuracy-limit outline redraw skipped", exc_info=True)
        from raman.core import landmarks as _lmk
        bp = self._state.get("band_plan")
        lim = self._accuracy_limit_um()
        acc = (bp or {}).get("accuracy") or {}
        if bp is None or (float(acc.get("limit_um", lim)) == lim
                          and acc.get("rule", _lmk.ACCURACY_RULE) == _lmk.ACCURACY_RULE):
            self._refresh_export_preview()
            return
        self._state["band_plan"] = None
        self._state["selected_band"] = None
        self._state.analysis.invalidate()     # the band field + fill belonged to the withdrawn plan
        _msg = (f"The accuracy limit is now {lim:g} µm, but the focal bands were computed with "
                f"{float(acc.get('limit_um', lim)):g} µm — press Compute Bands again to band the cells within it.")
        self._lbl_fb_status.setText("⚠ " + _msg)
        self._log(f"[bands] {_msg}", color="orange")
        self._refresh_band_list()             # -> the time estimate -> the export preview
        self._refresh_band_overlay()

    def _ask_about_cells_beyond_the_limit(self):
        """The accuracy setting Compute Bands bands under: the limit in the box, and — when banding candidates
        are beyond it — the operator's answer to "Include them anyway?". Herb, 2026-10-21: well A3 lost 64 of
        its 131 cells here without a word, and its band manifest said none were dropped. Asked again only when
        the cells beyond the limit, the limit or the rule differ from the recorded answer, so a second press or
        a tolerance change does not ask twice."""
        acc = self._live_accuracy_setting()
        region = self._accuracy_region(setting=acc)
        if region is None:
            return acc
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        beyond = region.beyond_limit(self._banding_candidates(), fac)
        if not beyond:
            return acc
        ids = sorted({int(c.get("id", -1)) for c in beyond})
        prev = self._state.get("band_accuracy") or {}
        if (prev.get("rule") == acc["rule"] and prev.get("limit_um") == acc["limit_um"]
                and list(prev.get("held_back") or []) == ids):
            return dict(acc, include_low=bool(prev.get("include_low")))
        worst = region.worst_error_um(beyond, fac)
        from raman.app import dialogs
        include = dialogs.question(
            self, f"{len(ids)} cell(s) are beyond the targeting accuracy limit: their expected error is over "
                  f"{acc['limit_um']:g} µm" + (f" (up to {worst:.0f} µm)" if worst else "")
                  + ", because they lie far from the landmarks.\n\nInclude them anyway? Yes bands them too; No "
                    "leaves them out of the focal bands. The choice is recorded with the bands and in each band's "
                    "export manifest.",
            default_no=True)                 # including them is a deliberate choice, never an Enter
        return dict(acc, include_low=bool(include))

    # --- "Wells to export": all wells in one file, one file each, or one well alone ------------------
    def _sync_export_scope_combo(self):
        """List "Wells to export": the two slide-wide choices, then each well named on the slide.

        Runs on every change to the wells (``_refresh_slide_regions_summary``) and on every preview
        refresh. A choice stands while its well does; a well that is renamed or removed takes the choice
        back to All wells, and that is SAID, because the next Export then writes every well into one
        file. The row is hidden on an image with no named wells, where there is nothing to choose
        between — mirroring the segmentation panel's "Apply to" row. Skipped for a headless stand-in
        that holds a choice and no item list."""
        combo = getattr(self, "_export_scope_combo", None)
        if combo is None or not hasattr(combo, "itemData"):
            return
        wells = sorted((self._state or {}).get("slide_regions") or {})
        # "One file each" is a choice ABOUT wells, so it is offered only where there are wells. Left in
        # the list unconditionally it survived onto a single-coverslip image, where the export was then
        # planned — and audited — as a per-well split of a slide that has no wells.
        want = ([EXPORT_SCOPE_ALL] + ([EXPORT_SCOPE_EACH] if wells else [])
                + [f"{EXPORT_SCOPE_WELL}{w}" for w in wells])
        _split, chosen = export_scope_choice(self)
        cur = combo.currentData()
        if [combo.itemData(i) for i in range(combo.count())] != want:
            combo.blockSignals(True)          # re-listing is not the operator choosing
            try:
                combo.clear()
                combo.addItem("All wells — one file", EXPORT_SCOPE_ALL)
                if wells:
                    combo.addItem("All wells — one file each", EXPORT_SCOPE_EACH)
                for well in wells:
                    combo.addItem(f"Only well {well}", f"{EXPORT_SCOPE_WELL}{well}")
                combo.setCurrentIndex(combo.findData(cur) if cur in want else 0)
            finally:
                combo.blockSignals(False)
            # Any non-default choice that no longer exists is SAID, not only dropped, because the next
            # Export then writes every well into one file.
            if cur and cur not in want:
                _why = (f"named well {chosen}, which is no longer one of this slide's wells"
                        if chosen else "asked for one file per well, and this image has no wells")
                self._log(f"“Wells to export” {_why}, so it is back to All wells — one file: the next "
                          f"export writes every cell into one point list.", color="orange")
        row = getattr(self, "_export_scope_row", None)
        if row is not None:
            row.setVisible(bool(wells))
        combo.setEnabled(bool(wells))
        combo.setToolTip(EXPORT_SCOPE_TOOLTIP if wells else
                         "This image has no wells, so there is nothing to export well by well. Draw "
                         "the wells in the Slide Wells panel and name each one, then choose here.")

    def _on_export_scope_chosen(self, *_a):
        """The operator chose under "Wells to export": re-plan the preview, which is where the file
        count, the per-well counts and the blanks rule are stated."""
        self._refresh_export_preview()

    def _on_export_cells_chosen(self, *_a):
        """The operator chose under "Cells to export": re-plan the preview, which says which cells the file
        holds and, under All cells, how many focal bands they span."""
        self._refresh_export_preview()

    def _reset_export_cells(self):
        """Every new image or well starts at "All cells in the well" (Herb, 2026-10-20), so a band choice never
        carries over by accident. Called when a bright field lands and as a well-swap overlay refresher (an empty
        well and a File-menu open never load a bright field). No state is written; a partial window or a
        stand-in without the combo is left alone."""
        combo = getattr(self, "_export_cells_combo", None)
        if combo is None or not callable(getattr(combo, "setCurrentIndex", None)):
            return
        try:
            if combo.currentIndex() == 0:
                return
            combo.blockSignals(True)
            try:
                combo.setCurrentIndex(0)
            finally:
                combo.blockSignals(False)
        except Exception:
            _logger.debug("resetting Cells to export failed", exc_info=True)
            return
        try:
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh after the Cells to export reset failed", exc_info=True)

    def _export_scope_text(self):
        """The export's scope as the preview, the log and the provenance manifest name it."""
        split, only = export_scope_choice(self)
        if only:
            return f"only well {only}"
        if split:
            return "all wells — one file each"
        return "all gated cells"

    def _max_cells_per_well(self):
        """The per-well sample size the operator set, or 0 = every cell (the decided default).

        ``getattr`` because the headless export harnesses stand a window up from the widgets the
        export path reads, and a window with no such control has no cap — not a cap of nothing.
        """
        spin = getattr(self, "_max_per_well_spin", None)
        return int(spin.value()) if spin is not None else 0

    def _seconds_per_spectrum(self):
        """Integration × accumulations, or None when no integration time has been typed.

        None rather than 0 so the preview shows NO duration instead of "0 s": an operator who has
        not stated an integration time must not be handed a fabricated number."""
        integ = getattr(self, "_integration_spin", None)
        accum = getattr(self, "_accum_spin", None)
        if integ is None or accum is None:
            return None
        from raman.core.acquisition_time import time_per_spot_s as _tps
        try:
            return _tps(float(integ.value()), int(accum.value())) or None
        except ValueError:                 # a nonsensical accumulation count is the group's problem
            _logger.debug("no export time estimate: bad integration/accumulation", exc_info=True)
            return None

    def _write_plan(self, plan, out_path, *, scope="all gated cells", fit_rms_um=None):
        """Serialize a TargetPlan to disk: one WITec CSV per plan file, named
        {base}{suffix}{ext}, plus a {base}.manifest.json provenance sidecar
        (WITec imports the CSV; the manifest stays separate so it can't break
        WITec's parser). Records point_list_path. Returns the written CSV paths.

        Since 2026-10-02 it also RECORDS, in the session, the planned pixel of every point written and
        the layout that placed it (``targeting_point_layout.record_exported_points`` — the whole-population
        export never did, so reopening had to replay the plan), and with the A–G layout writes
        ``{base}.points.csv`` and ``{base}.cells.csv`` beside the point list (``write_point_sidecars``)."""
        import os as _os
        from raman.targeting.pointlist_export import write_point_list_csv as _wplc
        base, ext = _os.path.splitext(out_path)
        paths = []
        for f in plan.files:
            p = f"{base}{f.suffix}{ext}"
            _wplc(f.targets, p)
            paths.append(p)
        lay = _point_layout_of(self)
        _written = {int(t.source_label) for f in plan.files for t in f.targets if t.kind == "cell"}
        _tpl.record_exported_points(self, plan.planned_px, _written, lay, plan.summary.points_per_cell)
        # Every file this all-cells export wrote, by name and cells (2026-10-20): a returned result is matched to
        # the file it answers (export_record, spec §4.1). No cell's focus is touched — that is written when a
        # result is LOADED; a file that is never run must not change what is known about measured cells.
        from raman.targeting import export_record as _er
        _record_exports(self._state, [
            _er.entry(_os.path.basename(p), _er.ALL, {int(t.source_label) for t in f.targets if t.kind == "cell"})
            for f, p in zip(plan.files, paths)])
        sidecars = _tpl.write_point_sidecars(
            self, base, [t for f in plan.files for t in f.targets], plan.staged_ids,
            plan.summary.points_per_cell, lay, fit_rms_um)
        # The BASE path, even when a suffixed export (per well, per gate group, focal tiles) wrote
        # nothing there: it is the one name that stands for the whole round, and the files it wrote are
        # read back from the manifest beside it (``pointlist_export.written_point_lists``, which the
        # Coverage view and "Export remaining targets" both go through). Naming ONE of the files here
        # instead would make those two answer for one well of eighteen — 100 % measured, nothing
        # remaining — which is worse than the refusal they used to give.
        self._state["point_list_path"] = out_path
        # What this round last handed to WITec, by NAME (a reopen's point_list_path is a temp copy): Export
        # Remaining Targets names its list after it and knows which band it was (2026-10-20).
        self._state.update(last_point_list={"file": _os.path.basename(str(out_path)), "band": None})
        self._write_export_manifest(plan, base, paths, scope, sidecars=sidecars)
        return paths

    def _write_export_manifest(self, plan, base, csv_paths, scope, *, gates=None, readouts_used=None,
                               sidecars=None, layout_change=None, band_accuracy=None):
        """Write the {base}.manifest.json provenance sidecar. Best-effort: a
        manifest failure must never block the point-list export the operator
        needs, so it is logged, not raised. ``gates``: the {cid: gate} that
        selected these cells (None = the live targeting gate); ``readouts_used``:
        the readouts that gate read (None = the live readouts; see _gates_meta).
        ``sidecars``: the A–G per-point / per-cell CSVs written beside the point list.
        ``layout_change``: a band exported with a different point layout than this round's other bands
        (``targeting_point_layout.round_layout_change``), recorded as ``layout_changed_mid_round``."""
        import os as _os, json as _json
        from raman.targeting.targeting_export import build_export_manifest as _bem
        try:
            manifest = _bem(
                plan, scope=scope, gates_meta=self._gates_meta(gates, readouts_used),
                fiducial_labels=self._fiducial_labels(),
                output_files=[_os.path.basename(p) for p in csv_paths],
                timestamp=self._now_stamp(), git_commit=self._git_commit_stamp())
            manifest["targeting_accuracy"] = self._accuracy_manifest(band_accuracy=band_accuracy)
            # Cells the segmenter flagged (kept and exported like any other), among the cells THIS export
            # wrote: id -> reason, so their spectra can be looked at separately afterwards.
            _in_files = {int(t.source_label) for f in getattr(plan, "files", ()) for t in f.targets
                         if t.kind == "cell"}
            manifest["flagged_cells"] = {str(c.get("id")): c["flag"]
                                         for c in (self._state.get("mosaic_cells") or [])
                                         if c.get("flag") and not c.get("excluded")
                                         and int(c.get("id", 0)) in _in_files}
            if sidecars:
                manifest["point_sidecars"] = list(sidecars)
            if layout_change:
                manifest["layout_changed_mid_round"] = {k: layout_change.get(k)
                                                        for k in ("earlier", "now", "text")}
            with open(f"{base}.manifest.json", "w", encoding="utf-8") as _mf:
                _json.dump(manifest, _mf, indent=2)
        except Exception:
            _logger.warning("failed to write the export provenance manifest "
                            "sidecar (the point list was still written)",
                            exc_info=True)

    def _accuracy_manifest(self, band_accuracy=None):
        """What the export's targeting accuracy was and what the operator decided about it (2026-10-02):
        the 95% limit and the rule it is applied by, the fit's scatter, the worst expected error among the
        cells, and whether low-accuracy cells were included or a poor fit was exported anyway. Recorded because
        these are judgement calls made at the microscope, and the point list alone cannot show them afterwards.
        For a band (``band_accuracy``, the band plan's recorded setting): the limit the band was computed under,
        the operator's answer at Compute Bands and how many cells that limit held back there (2026-10-21) — the
        band manifest of well A3 said none were dropped while 64 had been."""
        from raman.core import landmarks as _lmk
        region = self._accuracy_region(setting=band_accuracy)
        cells = [c for c in (self._state.get("mosaic_cells") or []) if not c.get("excluded")]
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        out = {"model": "expected-error-95",
               "rule": (region.rule if region is not None
                        else (band_accuracy or {}).get("rule", _lmk.ACCURACY_RULE)),
               "limit_um": None if region is None else region.limit_um,
               "sigma_um": None if region is None else round(region.sigma_um, 3),
               "worst_expected_error_um": (None if region is None or not cells
                                           else round(region.worst_error_um(cells, fac), 2)),
               "low_accuracy_cells_included": bool(getattr(self, "_export_include_low_accuracy", False)),
               "poor_fit_exported_anyway": bool(getattr(self, "_export_override_fit", False))}
        if band_accuracy:
            out["low_accuracy_cells_included"] = bool(band_accuracy.get("include_low"))
            out["cells_beyond_limit_at_compute_bands"] = len(band_accuracy.get("held_back") or [])
        return out

    # ---- provenance / preview helpers (Stage 2) ------------------------- #
    def _now_stamp(self):
        from datetime import datetime as _dt
        return _dt.now().isoformat(timespec="seconds")

    def _git_commit_stamp(self):
        """Short HEAD hash, suffixed '-dirty' when the tree has uncommitted
        changes, or 'unknown' if git isn't available. Matches the analysis-side
        provenance style (ask_panel / group_stats_panel)."""
        import subprocess as _sp, os as _os
        cwd = _os.path.dirname(_os.path.abspath(__file__))
        try:
            commit = _sp.check_output(["git", "rev-parse", "--short", "HEAD"],
                                      cwd=cwd, stderr=_sp.DEVNULL).decode().strip()
        except Exception:
            return "unknown"
        try:
            dirty = bool(_sp.check_output(["git", "status", "--porcelain"],
                                          cwd=cwd, stderr=_sp.DEVNULL).decode().strip())
        except Exception:
            dirty = False
        return f"{commit}-dirty" if (commit and dirty) else (commit or "unknown")

    def _fiducial_labels(self):
        from raman.core import landmarks as _lmk
        return [str(lm.get("label", f"L{i}")) for i, lm in
                enumerate(_lmk.complete_landmarks(self._state["landmarks"]))]

    def _gates_meta(self, gates=None, readouts_used=None):
        """The APPLIED FL gate as plain dicts for the manifest: channel display name + its cid, whether the
        readouts that selected the cells were out of date at export, group name, thresholds, rank
        direction, target/exclude, per-group cap. Other colors' gates did not select cells, so they are
        not recorded as applied.

        ``gates`` is the ``{cid: gate}`` that selected the exported cells: by default the live choice
        (``fl_slots.gates_for_targeting``); a focal-band export passes the band plan's ``gates_used``
        snapshot, because its cells were selected when the bands were computed ({} = no gate).

        ``readouts_used`` is the matching ``{cid: fl_slots.readout_basis}`` (the band plan's): the readouts
        those cells were selected FROM. They are out of date when the color's alignment has moved since
        they were computed, or when its readouts have been recomputed or changed since the bands were
        computed — the band's cells then came from superseded readouts, even if the live ones are current.
        None (a whole-population export, or a plan without the record) = the live readouts."""
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        cells = self._state.get("mosaic_cells")
        gates = _fls.gates_for_targeting(fl) if gates is None else gates
        out = []
        for cid, g in gates.items():
            ths = list(g.get("thresholds") or [])
            stale = bool(_fls.readouts_out_of_date(fl, cid)
                         or _fls.readouts_changed_since((readouts_used or {}).get(cid), fl, cells, cid))
            for grp in (g.get("groups") or []):
                if not (grp.get("target") or grp.get("exclude")):
                    continue
                try:
                    rank = _flc.gate_rank_direction(gates, f"{cid}:{grp.get('name')}")
                except Exception:
                    rank = None
                out.append({"channel": _fls.display_name(fl, cid), "cid": cid,
                            "readouts_out_of_date": stale,
                            "name": grp.get("name"), "thresholds": ths,
                            "rank": rank, "target": bool(grp.get("target")),
                            "exclude": bool(grp.get("exclude")),
                            "limit": grp.get("limit")})
        return out

    def _gate_desc_text(self):
        """One-line description of the gate used for targeting, for the preview's "Gate:" line —
        which color, its target/exclude groups and its threshold."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        gates = _fls.gates_for_targeting(fl)
        if not gates:
            return "No fluorescence gate — all eligible cells will be targeted"
        cid, g = next(iter(gates.items()))
        parts = []
        for grp in (g.get("groups") or []):
            if grp.get("target"):
                parts.append(f"{grp.get('name')} (target)")
            elif grp.get("exclude"):
                parts.append(f"{grp.get('name')} (exclude)")
        ths = ", ".join(f"{float(t):.1f}" for t in (g.get("thresholds") or []))
        return (f"{_fls.channel_label(fl, cid)} — "
                + (", ".join(parts) if parts else "no target or exclude group")
                + (f"; threshold {ths}" if ths else ""))

    def _gate_warning_text(self):
        """Orange warnings about the targeting gate for the export preview ("" when none). Never blocks
        the export; it makes a surprising selection visible before instrument time is spent.

        With no gate chosen it ALWAYS says "No fluorescence gate — all eligible cells will be targeted."
        (spec §3.3 literal) — for a bright-field-only well too, and after Remove/Replace of the targeting
        color (clear_channel resets gate_channel to None): never a silent fallback."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        gc = fl.get("gate_channel")
        gates = _fls.gates_for_targeting(fl)
        lines = []
        if not gates:
            if gc is None:
                lines.append("No fluorescence gate — all eligible cells will be targeted.")
            else:
                lines.append(f"The {_fls.channel_label(fl, gc)} gate chosen for targeting no longer "
                             f"exists — no fluorescence gate is applied; all eligible cells will be "
                             f"targeted.")
        else:
            label = _fls.channel_label(fl, gc)
            cells = self._state.get("mosaic_cells") or []
            missing = _fls.cells_missing_readout(cells, gc)
            if not any((c.get("fl") or {}).get(gc) is not None for c in cells):
                lines.append(f"{label} has no per-cell readouts, so its gate selects and excludes "
                             f"nothing — compute per-cell readouts first.")
            elif missing:
                # Cells added since the compute (a well segmented again, a drawn outline) have no value,
                # so the gate targets none of them: a whole well can drop out of a gated export.
                from raman.session.capture_split import assign_cells_to_regions
                by_well = assign_cells_to_regions(missing, self._state.get("slide_regions") or {},
                                                  self._state.get("slide_region_wells"))["by_well"]
                wells = sorted(w for w, cs in by_well.items() if cs)
                n = len(missing)
                lines.append(f"{n} kept cell{'' if n == 1 else 's'}"
                             + (f" in well{'' if len(wells) == 1 else 's'} {', '.join(wells)}" if wells else "")
                             + f" {'has' if n == 1 else 'have'} no {label} readout, so its gate targets "
                               f"none of them — "
                             + ("" if _fls.measures_intensity(fl, gc) else "set it to Intensity and ")
                             + "press Compute Per-Cell Readouts before exporting.")
            if (_fls.channel(fl, gc) or {}).get("readout_error"):
                lines.append(f"Computing {label} readouts failed — the gate uses the readouts from an "
                             f"earlier compute.")
            if not _fls.measures_intensity(fl, gc):
                lines.append(f"{label} is set to Object mode, so Compute Per-Cell Readouts does not update its "
                             f"readouts — the gate uses whatever an earlier compute left, and cells added "
                             f"since have none. Set it to Intensity and compute again before exporting.")
            if _fls.readouts_out_of_date(fl, gc):
                lines.append(f"{label} readouts are out of date (its rotation or alignment changed "
                             f"since they were computed) — compute per-cell readouts again before "
                             f"exporting.")
        bp = self._state.get("band_plan")
        # Compared by what the gate SELECTS (fl_slots.same_targeting_gates), not dict equality: Explore
        # rewrites the shown color's unchanged gate with "limit: 0" where the Gate dialog wrote no key.
        if bp is not None and not _fls.same_targeting_gates(bp.get("gates_used", gates), gates):
            lines.append("Focal bands were computed with a different fluorescence gate — click Compute "
                         "Bands again so the band export uses the gate shown here.")
        elif bp is not None and gates and _fls.readouts_changed_since(
                (bp.get("readouts_used") or {}).get(gc), fl, self._state.get("mosaic_cells"), gc):
            # Same gate, different readouts: realigned and recomputed (as the line above asks), the
            # flat-field toggle, a replaced plane. The band export would write the cells the OLD readouts
            # selected.
            lines.append(f"{_fls.channel_label(fl, gc)} readouts changed after the focal bands were "
                         f"computed — click Compute Bands again so the band export targets the cells the "
                         f"current readouts select.")
        return "\n".join(lines)

    def _band_scope_plan(self, bp, band_idx, npts, n_blanks=None):
        """The plan focal band ``band_idx``'s export writes, or None when the band holds no cells.

        ONE count for the band's export preview and for its row of the time estimate. No re-gate and no
        re-clip — the band plan already did both — and the band plan's own transform, which is what
        ``_export_one_band`` writes with. A cell excluded after Compute Bands is dropped here exactly as
        the export skips it. ``n_blanks`` None = this band's live blank count (re-binned now, so blanks
        placed after Compute Bands count)."""
        from raman.targeting.targeting_export import plan_gated_targets as _pgt
        by_id = {int(c.get("id")): c for c in bp["cells"]}
        band_cells = [by_id[cid] for cid in bp["band_cells"].get(int(band_idx), []) if cid in by_id]
        if not band_cells:
            return None
        if n_blanks is None:
            n_blanks = len(self._live_band_blanks(bp).get(int(band_idx), []))
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        return _pgt(band_cells, None, {}, bp["transform"], npts=int(npts), tile_um=0.0,
                    blanks=_dummy_blank_targets(n_blanks), fac=fac,
                    sampler=self._cached_sample_points,
                    um_per_px=self._measurement_um_per_px(),
                    design_detail=False,          # a preview; see _plan_targets
                    layout=_point_layout_of(self))

    def _planned_run(self, prev=None):
        """What the export would write for the WHOLE run: ``(scope, n_cells, n_blanks, n_spectra, bands)``.

        The time estimate is made from this and nothing else, so it counts what the file will hold —
        after the landmark hull clip, the gate and Maximum cells per well, with a small cell's fewer
        points and the blanks included — rather than every included cell times Points/cell, which put
        2 h 48 min (10,080 spots) beside the preview's 2 h 26 min (8,781) on the 15-well culture array.

        With focal bands, ``bands`` is ``[(index, set_z_um, n_cells, n_spectra)]``, each band planned by
        :meth:`_band_scope_plan` at the points/cell it was exported at (the live value if it has not
        been). Without bands it is None and the counts are the whole-population plan's own summary:
        ``prev``, the plan the export preview has just rendered, or planned here when there is none.
        Before calibration the same planner runs through an identity transform — a stage transform moves
        coordinates, never counts — and the scope says the landmark hull clip is still to come."""
        import math as _m_pr
        bp = self._state.get("band_plan")
        band_only = export_cells_band_only(self)
        # The per-band breakdown only under "Only the selected focal band" (2026-10-20): "All cells in the well"
        # is one run at one focus, and the estimate counts the plan the preview shows — one plan, one number.
        if bp is not None and band_only:
            ppc = int(self._pts_per_cell_spin.value())
            bnpts = self._state.get("band_npts") or {}
            n_bk = {int(b): len(v) for b, v in self._live_band_blanks(bp, sync_ids=False).items()}
            zmap = {int(b.index): float(b.set_z_um) for b in bp["plan"].bands}
            rows = []
            for b in sorted(int(i) for i in bp["band_cells"]):
                plan = self._band_scope_plan(bp, b, int(bnpts.get(b, ppc)), n_bk.get(b, 0))
                s = plan.summary if plan is not None and plan.summary.n_cells_exported else None
                rows.append((b, zmap.get(b, _m_pr.nan), s.n_cells_exported if s else 0,
                             s.n_total_spectra if s else 0, s.n_blanks_written if s else 0))
            return ("focal bands", sum(r[2] for r in rows), sum(r[4] for r in rows),
                    sum(r[3] for r in rows), [r[:4] for r in rows])
        if prev is None or prev.get("band_idx") is not None or prev.get("needs_band"):
            prev = self._preview_plan(force_whole=True)
        s = prev.get("summary")
        # The band choice with no band plan (or none selected) still estimates every cell, and says so.
        scope = "no focal band selected — the estimate counts all cells" if band_only else "planned export"
        if s is None:
            from raman.imaging.registration import Similarity as _Sim_pr
            s = self._plan_targets(_Sim_pr(a=complex(1.0, 0.0), b=0j), _dummy_blank_targets(
                len(self._state.get("blank_px") or []),
                _placed_blank_wells(self._state))).summary
            scope = "before the landmark hull clip"
        if not s.n_cells_exported:            # nothing to export -> nothing is written, blanks included
            return scope, 0, 0, 0, None
        return scope, s.n_cells_exported, s.n_blanks_written, s.n_total_spectra, None

    def _preview_plan(self, force_whole=False):
        """Plan the export for the CURRENT scope WITHOUT writing or side effects
        (probe: no blanks built), for the export preview. Scope is ALL gated cells
        by default; the SELECTED focal band only under "Only the selected focal band"
        (its cells are already gated + hull-clipped by the band plan). Returns a dict
        with calibrated / summary / plan / rms_um / rms_ok / blanks_placed / scope /
        gate_desc / max_rms / needs_band / band_idx, plus ``focus_spread`` for an
        all-cells plan when bands are computed. ``needs_band`` is True when the band
        choice is made without a band plan (``_no_bands``) or a selected band.

        ``force_whole=True`` ignores the band plan entirely and always plans the
        whole gated population — used by the Explore FL-gate export button, which
        has no band list and so must not inherit the band-selection block."""
        import numpy as _np
        tcfg = self._cfg.get("targeting", {})
        max_rms = float(tcfg.get("landmark_max_rms_residual_um", 5.0))
        # The leave-one-out gate reuses the operator's EXISTING accuracy requirement by default —
        # inventing a second, tighter number would be fabricating a domain value. An installation
        # that wants a stricter held-out bound can set landmark_max_loo_residual_um explicitly.
        max_loo = float(tcfg.get("landmark_max_loo_residual_um", max_rms))
        bp = self._state.get("band_plan")
        sel = self._state.get("selected_band")
        out = dict(calibrated=False, summary=None, plan=None, rms_um=None,
                   rms_ok=True, blanks_placed=len(self._state.get("blank_px") or []),
                   scope=self._export_scope_text(), gate_desc=self._gate_desc_text(),
                   max_rms=max_rms, needs_band=False, band_idx=None,
                   loo_ok=True, loo_max_um=None, max_loo=max_loo)

        # "Cells to export" (Herb, 2026-10-20): every cell by default; a focal band only when chosen, and then
        # it needs a band plan and a selected band. Never `sel` without `bp`: a failed Compute Bands clears the
        # plan and can leave a selection behind.
        band_only = (not force_whole) and export_cells_band_only(self)
        if band_only and (bp is None or sel is None):
            out.update(needs_band=True, _no_bands=(bp is None),
                       scope="only the selected focal band — "
                             + ("no focal bands computed" if bp is None else "no band selected"))
            return out
        # ---- BAND scope: the selected band's (already gated + clipped) cells -- #
        if band_only:
            plan = self._band_scope_plan(bp, sel, int(self._pts_per_cell_spin.value()))
            # Empty band (e.g. a cell-less gap region selected on the image):
            # report it as an empty band, not "all cells excluded".
            if plan is None:
                out["needs_band"] = True
                out["scope"] = f"band #{int(sel):02d} has no cells"
                out["_empty_band"] = int(sel)
                return out
            _setz = {b.index: b.set_z_um for b in bp["plan"].bands}.get(int(sel), 0.0)
            out.update(calibrated=True, summary=plan.summary, plan=plan,
                       blanks_placed=plan.summary.n_blanks, band_idx=int(sel),
                       scope=f"band #{int(sel):02d}  (set-Z {_setz:+.1f} µm)")
            return out
        # ---- WHOLE-POPULATION scope: all gated cells ----------------------- #
        cells_all = self._state.get("mosaic_cells") or []
        bf = self._state.get("bf_img")
        stage_pairs = self._read_stage_pairs()
        if (not cells_all or bf is None or self._corner_count() < 3
                or stage_pairs is None):
            return out
        try:
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            cal = _fps(_np.array(self._corner_pts(), dtype=float),
                       _np.array(stage_pairs, dtype=float),
                       min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                       source_size=bf.shape, auto_flip=True)
        except Exception:
            return out
        plan = self._plan_targets(cal.transform,
                                  _dummy_blank_targets(len(self._state.get("blank_px") or []),
                                                       _placed_blank_wells(self._state)))
        rms = float(cal.rms_residual_um)
        # P1-2: the leave-one-out (PRESS) gate — the honest accuracy estimate, judged against the SAME
        # operator threshold as the in-sample RMS. In-sample RMS reports the fit's agreement with data
        # it already absorbed, and least squares has a breakdown point of zero, so at 4-6 landmarks one
        # mis-click hides inside it. Best-effort: if the LOO refit cannot run (too few landmarks for a
        # subset fit), report "not assessed" rather than blocking a legitimate export.
        _loo_max = None
        try:
            from raman.imaging.landmark_fit import loo_residuals_um as _loo
            if len(self._corner_pts()) < LOO_MIN_LANDMARKS:
                raise ValueError(f"fewer than {LOO_MIN_LANDMARKS} landmarks: leave-one-out not meaningful")
            _loo_vals = _loo(_np.array(self._corner_pts(), dtype=float),
                             _np.array(stage_pairs, dtype=float),
                             source_size=bf.shape, auto_flip=True)
            _loo_max = float(_np.max(_loo_vals)) if len(_loo_vals) else None
        except Exception as _le:
            _logger.debug(f"[export] leave-one-out gate not assessed: {_le}")
        out.update(calibrated=True, summary=plan.summary, plan=plan, rms_um=rms,
                   rms_ok=(rms <= max_rms), loo_max_um=_loo_max,
                   loo_ok=(True if _loo_max is None else _loo_max <= max_loo))
        # All cells at one focus: how many focal bands they span, when bands are computed (said, never stopped
        # on — Herb, 2026-10-20). Not for the Explore export, which has no band list to point at.
        if not force_whole and bp is not None:
            from raman.imaging.focal_bands import focus_spread as _spread
            _ids = {int(t.source_label) for f in plan.files for t in f.targets if t.kind == "cell"}
            out["focus_spread"] = _spread(_ids, bp.get("band_cells"), bp["plan"].bands)
        return out

    def _refresh_round_ui(self):
        """Reflect the acquisition-round state in the UI (Tasks 3.2/3.3): which of New / Commit /
        Discard is available, and a status line naming what this well currently holds.

        Only ONE draft may be open at a time — a second concurrent draft would make "commit" ambiguous
        about which round's cells it stamps. Commit/Discard are meaningless without a draft, so they are
        disabled rather than left clickable no-ops.

        The no-rounds status deliberately NAMES the tag the Raman carries (``session0``, shown as
        "session 0" — the stored id is the keyspace and is never prettified at the source): a
        single-visit well is perfectly valid, and the operator should be able to see that it is not
        being treated as a storage-time experiment.

        Append is also disabled on a well with no measured cells: there is no first visit to append to
        (see :func:`~raman.core.acquisition_session.append_round_blocker`). No-op if the widgets aren't
        built yet (early construction / stubs), mirroring :meth:`_refresh_segment_lock`."""
        btn_new = getattr(self, "_btn_new_round", None)
        if btn_new is None:
            return
        from raman.core.acquisition_session import (append_round_blocker as _arb,
                                                    pretty_round_id as _pri)
        draft = self._state.get("draft_round")
        sessions = self._state.get("acquisition_sessions") or []
        has_draft = draft is not None
        # Two independent reasons to disable, and the button says WHICH: one round open at a time, and
        # nothing to append to on a well that was never measured.
        _blocked = _arb(self._state.get("band_results"))
        btn_new.setEnabled(not has_draft and not _blocked)
        btn_new.setToolTip(_blocked or (
            "A round is already open. Save the session to record it." if has_draft else
            "Measure more cells on a well you have already acquired. Asks for the date, then clears "
            "the previous mount's landmarks so you can re-calibrate the re-seated slide."))
        lbl = getattr(self, "_lbl_round_status", None)
        if lbl is None:
            return
        if has_draft:
            _did = getattr(draft, "session_id", None) or (draft or {}).get("session_id")
            _dat = getattr(draft, "acq_date", None) or (draft or {}).get("acq_date")
            _r = _pri(_did) or str(_did)
            _txt = (f"{_r[:1].upper() + _r[1:]} ({_dat}) is open. Measure the un-measured cells, then "
                    f"save the session to record it. Not saving discards the round.")
        elif sessions:
            _txt = (f"{len(sessions)} recorded round(s). Cell masks are frozen. Start a round to "
                    f"measure more cells on this coverslip.")
        elif _blocked:
            # The "Not yet acquired…" guidance moved into the Append Acquisition tooltip: the disabled
            # button already explains why it is unavailable (append_round_blocker), so a fresh well
            # shows no status line at all rather than duplicating it.
            _txt = ""
        else:
            _txt = (f"Single visit, tagged {_pri('session0')}. Start a round to compare across "
                    f"storage time.")
        # Disclose an INHERITED pixel scale. On screen an inherited µm/px is indistinguishable from a
        # freshly-fitted one, and it drives every cell area — so the operator must be able to SEE that
        # it came from round 1's ~40 landmarks rather than this visit's handful. Composed into ONE
        # setText rather than appended to the widget's own text: reading a value back out of a widget
        # to rebuild it is how duplicated/stale text happens.
        _note = self._locked_scale_note(sessions)
        _full = _txt + ("\n\n" + _note if _note else "")
        lbl.setText(_full)
        lbl.setVisible(bool(_full))       # empty (fresh well) -> collapse so nothing gaps above Append
        self._refresh_rounds_table()

    def _locked_scale_note(self, sessions):
        """The disclosure line for an inherited pixel scale, or ``""`` when nothing is locked."""
        from raman.core.acquisition_session import locked_scale as _lsc
        from raman.analysis.round_filter import locked_calibration_note as _lcn
        _recs = self._state.get("calibration_records") or []
        _lock = _lsc(_recs)
        if not _lock:
            return ""
        _r0 = _recs[0]
        _rid = _r0.get("session_id") if isinstance(_r0, dict) else getattr(_r0, "session_id", None)
        _dt0 = None
        for _s in (sessions or []):
            _sid = _s.get("session_id") if isinstance(_s, dict) else getattr(_s, "session_id", None)
            if str(_sid) == str(_rid):
                _dt0 = _s.get("acq_date") if isinstance(_s, dict) else getattr(_s, "acq_date", None)
        return _lcn(_lock, _rid, _dt0)

    @staticmethod
    def _round_ids_included(view, all_ids):
        """The round ids currently INCLUDED, given a ``round_view`` value and the ids that exist.

        ``round_view`` is ``None`` (``ALL_ROUNDS`` — every round included, the default fast path in the
        filter), a single round id (a str), or an iterable of ids (a strict subset). Always intersected
        with ``all_ids`` so a stale id left over from a previous well never checks a box that isn't there."""
        _all = set(all_ids)
        if view is None:
            return set(_all)
        if isinstance(view, str):
            return {view} & _all
        return {str(v) for v in view} & _all

    def _refresh_rounds_table(self):
        """(Re)build the acquisition-rounds table and reflect the current include selection.

        One row per round PRESENT in the well, each with a "Show" checkbox. The rows come from the
        UNFILTERED art (``get_raw_art``), NOT the round-view-filtered one: an excluded round must still
        appear so it can be re-included — reading the filtered art would make a hidden round vanish from
        its own control surface and become permanently unselectable. The whole block is hidden when the
        well has no rounds yet — an empty table implies a choice that does not exist. Checkbox states are
        DERIVED from ``_state['round_view']`` (``None`` = all included; a set = only those), so a rebuild
        never silently changes what is on screen.

        No-op if the widgets aren't built yet (early construction / stubs)."""
        tbl_l = getattr(self, "_rounds_table_l", None)
        if tbl_l is None:
            return
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QWidget, QHBoxLayout, QLabel, QCheckBox
        from raman.analysis.round_filter import round_table as _rtab
        _art = self._explore_source.get_raw_art()     # EVERY round, not the current view's subset
        rows = _rtab(_art, self._state.get("acquisition_sessions"))
        while tbl_l.count():                          # drop the previous rows before rebuilding
            _it = tbl_l.takeAt(0)
            _w = _it.widget()
            if _w is not None:
                _w.setParent(None)
                _w.deleteLater()
        self._round_checks = {}
        _has = bool(rows)
        _hdr = getattr(self, "_rounds_hdr", None)
        if _hdr is not None:
            _hdr.setVisible(_has)
        _tbl = getattr(self, "_rounds_table", None)
        if _tbl is not None:
            _tbl.setVisible(_has)
        if not _has:
            return
        _cols = self._RT_COLUMNS
        _ids = [r["round_id"] for r in rows]
        _view = self._state.get("round_view")
        # Self-heal a STALE selection: if round_view names no round now present — a well switch left a
        # prior well's frozenset behind, or every cell of the only-shown round was excluded — it would
        # render every box unchecked and feed zero cells downstream. Reset to ALL_ROUNDS so the
        # "≥1 shown" invariant holds and the view is never silently empty.
        if _view is not None and not self._round_ids_included(_view, _ids):
            self._state["round_view"] = None
            _view = None
            # A stale set may already have driven a build that filtered the data to empty; re-feed so
            # the downstream art recovers now, not on some later refresh. autobuild is async (schedules
            # a rebuild), and round_view is None here so the next pass can't re-enter this heal.
            _src = getattr(self, "_explore_source", None)
            if _src is not None:
                try:
                    _src.autobuild()
                except Exception:
                    _logger.debug("self-heal autobuild skipped", exc_info=True)
        _included = self._round_ids_included(_view, _ids)
        for r in rows:
            _row = QWidget(); _rl = QHBoxLayout(_row)
            _rl.setContentsMargins(0, 0, 0, 0); _rl.setSpacing(4)
            _vals = [str(r["label"]), (r["date"] or "—"), str(r["n_cells"]), str(r["n_spectra"])]
            for (_cname, _cw), _v in zip(_cols[:4], _vals):
                _cell = QLabel(_v); _cell.setFixedWidth(_cw)
                _cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
                _cell.setStyleSheet("font-size: 11px;")
                _rl.addWidget(_cell)
            # Centre the bare checkbox under the "Show" header: a QCheckBox left-aligns its indicator,
            # so wrap it in a fixed-width, stretch-padded cell to line the tick up with the column.
            _chk = QCheckBox()
            _chk.setChecked(r["round_id"] in _included)
            _chk.setToolTip(f"Include {r['label']} in Explore and Results. Uncheck to hold this "
                            f"round's cells out of everything downstream.")
            _chk.toggled.connect(
                lambda _c, _sid=r["round_id"]: self._on_round_include_toggled(_sid, _c))
            _wrap = QWidget(); _wrap.setFixedWidth(_cols[4][1]); _wl = QHBoxLayout(_wrap)
            _wl.setContentsMargins(0, 0, 0, 0); _wl.addStretch(1); _wl.addWidget(_chk); _wl.addStretch(1)
            _rl.addWidget(_wrap)
            _rl.addStretch(1)
            self._round_checks[r["round_id"]] = _chk
            tbl_l.addWidget(_row)

    def _interleave_warning(self, cell_ids):
        """The interleave warning (P2-2), or ``None``: is this round's patch of coverslip disjoint from
        every prior round's?

        A round measured somewhere no earlier round touched makes storage-time inseparable from
        POSITION — any difference found could be the location rather than the storage. The remedy is to
        interleave: target cells among the prior rounds' regions, not in a fresh corner.

        Advisory, deliberately: a disjoint region is sometimes unavoidable (the earlier rounds may have
        consumed a patch entirely), and the caller who owns the science should decide, not a hard block.
        A first round has nothing to be disjoint FROM → no warning."""
        from raman.core.acquisition_session import region_for_cells
        from raman.targeting.targeting import is_disjoint
        _sessions = self._state.get("acquisition_sessions") or []
        _priors = [s.get("coverslip_region") if isinstance(s, dict)
                   else getattr(s, "coverslip_region", None) for s in _sessions]
        _priors = [p for p in _priors if p]
        if not _priors:
            return None
        region = region_for_cells(self._state.get("mosaic_cells") or [], cell_ids)
        if region is None or not is_disjoint(region, _priors):
            return None
        return ("This round's cells sit in a patch of coverslip DISJOINT from every earlier round, so "
                "storage-time would be confounded with position — a difference you find could be the "
                "location rather than the storage. Interleave with the earlier rounds' regions if you "
                "can.")

    def _reconcile_interrupted_round(self):
        """On reopen, offer to recover a round that exported coordinates but never committed (P2-1).

        The scenario: the operator started a round, exported its coordinates, the WITec measured some
        cells, and the app closed before Commit. The draft itself lives only in memory, so what survives
        is the sidecar record beside the session file (see :mod:`raman.session.interrupted_round`).
        Recovering restores the round's identity and its OPERATOR-CONFIRMED date, which is the part that
        cannot be reconstructed — the date is not inferable from anything on disk.

        Declining discards the round but keeps the operator's exclusions, and — the load-bearing part —
        does NOT record the targeted cells as measured. ``measured == has point spectra``: cells the
        laser was merely SENT to have no data, and writing them into the measured union would freeze
        them out of every future round for nothing, silently shrinking a single-coverslip sample.

        No record (the ordinary case: the last round was committed or discarded) → silent no-op."""
        from raman.app import dialogs
        from raman.session import interrupted_round as _ir
        from raman.core.acquisition_session import AcquisitionSession
        rec = _ir.read_record(self._state.get("session_path"))
        if not rec:
            return
        _n = len(rec.get("targeted_ids") or [])
        if dialogs.question(
            self,
            f"Round {rec.get('session_id')} ({rec.get('acq_date')}) exported coordinates for {_n} "
            f"cell(s) but was never committed — the app may have closed mid-round.\n\n"
            f"Recover it, so any spectra you collected can be committed under that round's date?\n\n"
            f"Choosing No discards the round. Your exclusions are kept, and the cells it targeted stay "
            f"available for a future round (they hold no data, so they are not marked measured)."):
            self._state["draft_round"] = AcquisitionSession(
                session_id=str(rec.get("session_id")), acq_date=str(rec.get("acq_date")),
                measured_cell_ids=[])
            self._log(f"Recovered the interrupted round {rec.get('session_id')} "
                      f"({rec.get('acq_date')}). Load its band results, then Commit.", color="green")
        else:
            _ir.clear_record(self._state.get("session_path"))
            self._state["draft_round"] = None
            self._log(f"Discarded the interrupted round {rec.get('session_id')}. Its targeted cells "
                      f"hold no spectra, so they remain available for a future round.", color="orange")
        self._refresh_round_ui()

    def _on_round_include_toggled(self, session_id, checked):
        """A round's "Show" checkbox was toggled: recompute the include-set and re-feed Explore + Results.

        ``round_view`` holds ``None`` when EVERY round is included (the default, and the filter's fast
        identity path) or a ``frozenset`` of the included round ids when a strict subset is shown. The
        rounds live here, in Targeting Setup, because a single source of truth is the point — Explore's
        plots and the Results tabs must never disagree about which cells are on screen.

        At least one round must stay included: unchecking the last one would feed an EMPTY dataset
        downstream, which reads as "all my cells vanished" rather than as a filter. That toggle is
        refused and the box re-checked."""
        _checks = getattr(self, "_round_checks", {}) or {}
        _all = set(_checks.keys())
        _included = {sid for sid, chk in _checks.items() if chk.isChecked()}
        if not _included:
            _chk = _checks.get(session_id)
            if _chk is not None:                      # refuse the last uncheck; restore it silently
                _chk.blockSignals(True); _chk.setChecked(True); _chk.blockSignals(False)
            self._log("At least one acquisition round must be shown. Re-check another round before "
                      "hiding this one.", color="gray")
            return
        from raman.analysis.round_filter import ALL_ROUNDS, describe as _rdesc
        _sel = ALL_ROUNDS if _included == _all else frozenset(_included)
        self._state["round_view"] = _sel
        # Describe against the UNFILTERED art (all rounds) so the log reads "round 1 + round 2 (2 of 3)";
        # the filtered art still holds the PREVIOUS view and would mislabel the new subset.
        self._log(f"Explore + Results are now fed: "
                  f"{_rdesc(self._explore_source.get_raw_art(), _sel, self._state.get('acquisition_sessions'))}.",
                  color="gray")
        self._explore_source.autobuild()      # rebuild the art through the filter

    def _record_outgoing_calibration(self, session_id):
        """Capture the calibration currently loaded as ``session_id``'s audit record, before Append
        clears it. Returns the record, or ``None`` if the landmarks cannot support an honest fit.

        This is the scientific-audit half of Append. The landmarks a saved session restores are the
        ones that round's targets were actually placed with, so they are that round's evidence: which
        points were used, what stage coordinates were read for them, how well the fit agreed, and how
        far each landmark was when held out. Appending clears them (they belong to a mount that no
        longer exists), so they are captured here first — otherwise adding round 2 would destroy the
        provenance of round 1.

        Records NOTHING rather than a fabricated entry when the landmarks are too few/incomplete to
        fit: an audit trail containing an invented row is worse than one with a gap, because a reader
        cannot tell which rows are real."""
        try:
            import numpy as _np
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps3
            from raman.analysis.calibration_record import build_calibration_record as _bcr2
            from raman.core.landmarks import complete_landmarks as _cl
            _tcfg = self._cfg.get("targeting", {})
            # ONE traversal of ONE source: pixel, stage and Z are read from the same complete-landmark
            # list in the same order, so the record's three lists cannot drift out of alignment with
            # each other (three separate readers could only stay aligned by luck).
            _comp = _cl(self._state.get("landmarks") or [])
            if len(_comp) < int(_tcfg.get("landmark_min_count", 3)):
                return None
            _px = _np.array([[float(lm["pixel"][0]), float(lm["pixel"][1])] for lm in _comp],
                            dtype=float)
            _st = [[float(lm["stage"][0]), float(lm["stage"][1])] for lm in _comp]
            _zs = [(float("nan") if lm.get("z") is None else float(lm["z"])) for lm in _comp]
            _bf = self._state.get("bf_img")
            _cal = _fps3(_px, _np.array(_st, dtype=float),
                         min_landmarks=int(_tcfg.get("landmark_min_count", 3)),
                         source_size=(_bf.shape if _bf is not None else None), auto_flip=True)
            _mr = float(_tcfg.get("landmark_max_rms_residual_um", 5.0))
            rec = _bcr2(session_id=session_id, operator=_getpass.getuser(),
                        pixel_pts=_px, stage_pts_um=_np.array(_st, dtype=float), cal=_cal,
                        max_loo_um=float(_tcfg.get("landmark_max_loo_residual_um", _mr)),
                        source_size=(_bf.shape if _bf is not None else None),
                        z_um=_zs, inherited_from=None)
            self._state["calibration_records"] = list(
                self._state.get("calibration_records") or []) + [rec]
            self._log(f"Preserved round {session_id}'s calibration ({len(_px)} landmarks) for the "
                      f"audit trail before clearing it.", color="gray")
            return rec
        except Exception as _oce:
            _logger.warning(f"[round] outgoing calibration not preserved: {_oce}")
            return None

    def _on_append_acquisition(self):
        """APPEND a new acquisition to a well that has already been measured — the whole point of the
        feature, from the operator's seat.

        The workflow this serves: load the session saved from an earlier visit, put the same glued
        coverslip back on the stage, and measure cells the first visit did NOT capture. Between visits
        exactly two things changed — the pixel→stage transform and the focal Z — so this refuses to
        reuse the previous mount's calibration and makes the operator re-register.

        What it does, in order:

        1. WARNS and requires an explicit Yes. This clears the calibration, so it must not be a
           one-click accident.
        2. BACKFILLS round 1 on a legacy well. A session saved before this feature has measured cells
           but NO round recorded, so the already-measured set has nothing to key off and a new round
           would happily re-target every cell already measured. Those cells are read from
           ``band_results`` — ``measured == has point spectra``, the same definition used everywhere —
           and the ORIGINAL measurement date is asked for, never inferred (P1-5).
        3. Opens the new draft round with its own operator-confirmed date.
        4. CLEARS the previous mount's landmarks and invalidates its scale, so a fresh set can be
           picked. Restoring 40 landmarks whose stage coordinates belong to a mount that no longer
           exists is precisely the "#1 hazard" (P1-1): the app looks fully calibrated while pointing the
           laser at coordinates from the old seating.

        Nothing is touched until BOTH dates are in: backing out at a prompt must not strand the well
        with its landmarks wiped and no round open."""
        from raman.app import dialogs
        from raman.core import acquisition_session as _ras2
        from raman.core.acquisition_session import AcquisitionSession, new_draft_session

        _sessions = list(self._state.get("acquisition_sessions") or [])
        _br = self._state.get("band_results")
        _measured = sorted({int(c) for c in getattr(_br, "cell_ids", [])}) if _br is not None else []
        if not _sessions and not _measured:
            self._log("Nothing to append to — this well has no measured cells yet. Acquire first; "
                      "Append Acquisition is for returning to a well you have already measured.",
                      color="orange")
            return

        _n_prior = len(_measured) if not _sessions else None
        _what = (f"This well already has {_n_prior} measured cell(s) but no acquisition round on "
                 f"record, so they will be recorded as round 1 — you will be asked when they were "
                 f"measured."
                 if _n_prior is not None else
                 f"This well has {len(_sessions)} recorded round(s).")
        if not dialogs.confirm(
                self,
                f"Append a NEW acquisition to this well?\n\n{_what}\n\n"
                f"The previous mount's landmarks and stage calibration will be CLEARED: the slide has "
                f"been re-seated, so those coordinates no longer point where they did. You will pick a "
                f"fresh set of landmarks and enter their stage coordinates.\n\n"
                f"Cells already measured are excluded automatically — re-measuring one would record "
                f"laser dose, not storage time.", destructive=True):
            return

        # 2. Legacy backfill — BEFORE anything is cleared, so a cancel here leaves the well untouched.
        if not _sessions and _measured:
            # Auto-log the DEFAULT from the session's own save stamp — NOT the computer clock. This
            # data was measured in the PAST, so today's date would claim both rounds happened on the
            # same day: storage time between them would read 0 and every trend computed against that
            # axis would be silently wrong. No stamp -> prefill nothing and ask, rather than guess.
            _seed1 = _ras2.session_saved_date(self._state.get("session_manifest")) or ""
            _d1, _ok1 = dialogs.text_input(
                self, "Date of the existing data",
                "When was this well's EXISTING data measured? (YYYY-MM-DD):", default=_seed1)
            if not _ok1 or not str(_d1).strip():
                return
            try:
                _r1 = AcquisitionSession(session_id="r1", acq_date=str(_d1).strip(),
                                         measured_cell_ids=_measured).validate()
            except ValueError:
                self._log(f"Invalid date {_d1!r} — use an ISO date (YYYY-MM-DD).", color="red")
                return
            # Store the backfilled round as a JSONABLE dict (like the loaded rounds), NOT the dataclass:
            # acquisition_sessions is serialized to JSON on save, and a bare AcquisitionSession object
            # here made the save fail ("... not JSON serializable") once a round was folded on top of it.
            from raman.core.acquisition_session import sessions_to_jsonable as _s2j_bf
            _sessions = _s2j_bf([_r1])

        # 3. The new round's date.
        # Auto-log the DEFAULT from the computer's clock: the operator clicks Append at the instrument
        # on the day they are measuring, so the machine date IS the acquisition date. Still editable —
        # a draft opened today for tomorrow's run is theirs to correct, and the app cannot know (P1-5).
        _d2, _ok2 = dialogs.text_input(
            self, "Append acquisition",
            "Date for the NEW acquisition (YYYY-MM-DD):", default=_ras2.today_iso())
        if not _ok2 or not str(_d2).strip():
            return
        try:
            _draft = new_draft_session(str(_d2).strip(), _sessions)
        except ValueError:
            self._log(f"Invalid date {_d2!r} — use an ISO date (YYYY-MM-DD).", color="red")
            return

        # 4. PRESERVE the outgoing round's calibration BEFORE clearing it. The landmarks a saved
        # session restores ARE the ones that round's coordinates were placed with, so wiping them
        # without capture would destroy the only record of how that acquisition was derived — the audit
        # trail would be broken by the very act of extending the experiment. Recorded only if the
        # landmarks actually support a fit: an invented entry is worse than a gap, because a reader
        # cannot then tell which entries are real.
        _prior_id = None
        if _sessions:
            _p = _sessions[-1]
            _prior_id = (_p.get("session_id") if isinstance(_p, dict)
                         else getattr(_p, "session_id", None))
        if _prior_id and not (self._state.get("calibration_records") or []):
            self._record_outgoing_calibration(_prior_id)

        # 5. Commit to it: record the rounds, then clear the previous mount's calibration.
        self._state["acquisition_sessions"] = _sessions
        self._state["draft_round"] = _draft
        self._reset_band_lifecycle()      # the previous mount's per-band index state is meaningless now
        # um_per_px is a ROUTED AppState field — set it to None, never pop it.
        self._state["um_per_px"] = None
        self._clear_all_landmarks()
        from raman.core.acquisition_session import measured_cell_union as _mcu2
        _n_excl = len(_mcu2(_sessions))
        self._log(f"Appending acquisition {_draft.session_id} ({_draft.acq_date}). "
                  f"{len(_sessions)} prior round(s); {_n_excl} cell(s) already measured are excluded. "
                  f"Place a NEW set of landmarks and enter their stage coordinates, then export.",
                  color="green")
        self._refresh_segment_lock()
        self._refresh_cell_edit_lock()   # the manual cell editor is frozen on the same condition
        self._refresh_round_ui()

    def _on_new_acquisition_round(self):
        """Start a NEW acquisition round on a reopened well (P1-1): prompt the operator for the
        storage-time date, open a draft ``AcquisitionSession`` (unique id, empty measured set — cells
        are stamped at commit, Task 3.3), and keep the frozen-labels lock in force. The date is
        OPERATOR-supplied and never inferred; a bad date is surfaced, not silently dropped."""
        from raman.app import dialogs
        from raman.core.acquisition_session import new_draft_session
        _sessions = self._state.get("acquisition_sessions") or []
        _date, _ok = dialogs.text_input(
            self, "New acquisition round",
            "Storage-time date for this round (YYYY-MM-DD):")
        if not _ok or not str(_date).strip():
            return
        try:
            draft = new_draft_session(str(_date).strip(), _sessions)
        except ValueError:
            self._log(f"Invalid date {_date!r} — use an ISO date (YYYY-MM-DD).", color="red")
            return
        self._state["draft_round"] = draft
        self._reset_band_lifecycle()      # a new round re-mounts the coverslip → prior per-band index
                                          # state names bands that no longer exist (mirror _on_append_acquisition)
        self._log(f"Started draft acquisition round {draft.session_id} (date {draft.acq_date}). "
                  f"Re-register the re-mounted slide, then target the un-measured cells.",
                  color="green")
        self._refresh_segment_lock()
        self._refresh_cell_edit_lock()   # the manual cell editor is frozen on the same condition
        self._refresh_round_ui()

    def _landmark_frame_block(self):
        """The ONE owner of "are these landmark pixels in the loaded image's frame?" — the reason to
        refuse a coordinate export (a string), or None.

        The three pieces of state the question needs (the landmarks, the loaded bright field's shape,
        and the crop origin that exempts a slide-cut well) are read here rather than at each writer
        because the app writes a WITec point list from more than one place: the gated plan through
        :meth:`_export_block`, and the Optimal Sensor Placement grid, which builds its own pixel->stage
        fit from the same landmarks. The first pass asked at the gated export only, and the grid export
        then wrote 43.7 mm off with every message green — so a new writer should have exactly one thing
        to call. All three reads use ``.get``: a session with no image or no landmarks yet is not this
        gate's business, and the calibration gate speaks for it.
        """
        from raman.targeting import targeting_export as _tex
        return _tex.landmark_frame_block_reason(
            self._state.get("landmarks"), getattr(self._state.get("bf_img"), "shape", None),
            crop_origin=self._state.get("crop_origin"))

    def _only_the_fit_blocks(self, prev):
        """True when the export is blocked ONLY by the landmark fit's accuracy (in-sample RMS or the
        leave-one-out check) — the block the operator may override (2026-10-02). Every other block (no
        calibration, nothing to export, the reopen and frame interlocks, an unnamed well) stays a block."""
        if self._export_block(prev) is None:
            return False
        return self._export_block(dict(prev, rms_ok=True, loo_ok=True)) is None

    def _export_block(self, prev):
        """The reason the export is blocked (a string) or None — the reopen guard, the landmark FRAME,
        then the pure calibration/RMS/empty checks plus the band-selection gate."""
        from raman.targeting import targeting_export as _tex
        # Cross-session re-acquisition (P1-1): a reopened committed well is blocked FIRST (before the
        # ordinary calibration/RMS gate) until the re-mounted slide is re-registered — with a message
        # that says to start a new round, not the generic "place landmarks".
        _reopen = _tex.reopen_export_block_reason(self._state)
        if _reopen is not None:
            return _reopen
        # The frame the landmark PIXELS are in. Checked here rather than beside the RMS because no
        # residual-based gate can see it: a constant pixel offset is absorbed by the fit's translation.
        _frame = self._landmark_frame_block()
        if _frame is not None:
            return _frame
        # A kept cell inside a well that is not named yet has no well its spectra could be filed under:
        # refused, naming the circle, rather than written untagged or silently dropped.
        from raman.targeting.targeting_slide_regions import unnamed_well_reason as _unnamed
        _nameless = _unnamed(self)
        if _nameless is not None:
            return _nameless
        # A one-well image's points are tagged with its circle's name, and that must be the well the image
        # is FILED under, or nothing measured from them reads back into it (Herb, 2026-10-02).
        from raman.targeting.targeting_slide_regions import misnamed_one_well_reason as _misnamed
        _wrong_well = _misnamed(self)
        if _wrong_well is not None:
            return _wrong_well
        # A well chosen under "Wells to export" that holds no cell: named, rather than reported as the
        # generic "all cells are excluded", which on a slide of eighteen wells says nothing useful.
        _split_b, _only_b = export_scope_choice(self)
        _sum_b = prev.get("summary")
        if _only_b and _sum_b is not None and not _sum_b.n_cells_exported:
            return (f"Well {_only_b} has no cells to export — choose another well under “Wells to "
                    f"export”, or All wells.")
        _eb = prev.get("_empty_band")
        if _eb is not None:
            return f"Band #{_eb:02d} has no cells — select a band that has cells."
        if prev.get("needs_band"):
            return _NEEDS_BAND_NO_PLAN if prev.get("_no_bands") else _NEEDS_BAND_SELECTION
        return _tex.export_block_reason(prev["summary"], calibrated=prev["calibrated"],
                                        rms_ok=prev["rms_ok"],
                                        loo_ok=prev.get("loo_ok", True),
                                        loo_max_um=prev.get("loo_max_um"))

    def _refresh_export_gate_warning(self):
        """Rewrite ONLY the orange targeting-gate warning under the export preview (the one writer of
        that label). A nudge or rotation changes whether the gate color's readouts are current but not
        which cells its gate selects, so it calls this rather than re-planning the whole export on every
        spin-box click; _refresh_export_preview calls it too. No-op before the export group is built."""
        _gwarn = getattr(self, "_export_gate_warning_lbl", None)
        if _gwarn is not None:
            _gtxt = self._gate_warning_text()
            _gwarn.setText(_gtxt)
            _gwarn.setVisible(bool(_gtxt))

    def _set_export_shortfall(self, text):
        """Write the points-per-cell shortfall into its own bold-orange label — the ONE writer of it,
        shown only when there is something to say, exactly as the gate warning above behaves.

        Separate from the grey preview text because the two say different KINDS of thing: the preview
        counts what the export will contain, this names cells that will not get the points the operator
        asked for. Blanked by :meth:`_refresh_export_preview` before every early return, so a stale
        warning can never outlive the plan it was computed from. No-op before the panel is built."""
        _lbl = getattr(self, "_export_shortfall_lbl", None)
        if _lbl is not None:
            _lbl.setText(text or "")
            _lbl.setVisible(bool(text))

    def _refresh_export_preview(self):
        """Re-render the export preview + enable/disable the export button, from
        the SAME plan the export would write — and the Acquisition & Time Estimate group
        from that plan too (_render_acq_estimate), so the two never state different times."""
        from raman.targeting import targeting_export as _tex
        self._sync_points_per_cell_limit()
        lbl = getattr(self, "_export_preview_lbl", None)
        if lbl is None:
            self._render_acq_estimate()      # the export panel is not built yet; the estimate may be
            return
        self._refresh_gate_channel_combo()
        self._sync_export_scope_combo()
        self._refresh_export_gate_warning()
        self._set_export_shortfall("")     # every early return below leaves no plan to read it from
        # Reopened committed well (P1-1): show the "re-register to start a new round" banner directly in
        # the preview label + disable export, short-circuiting the (now meaningless) plan preview.
        _reopen = _tex.reopen_export_block_reason(self._state)
        if _reopen is not None:
            lbl.setText(_reopen)
            _btn0 = getattr(self, "_export_btn", None)
            if _btn0 is not None:
                _btn0.setEnabled(False)
                _btn0.setToolTip(_reopen)
            self._render_acq_estimate(blocked=True)
            return
        # The landmark FRAME, surfaced the way every other block in _export_block is. With the pixels
        # in another frame the plan below is not merely un-exportable but meaningless — the hull its
        # cells are clipped against is built from those same pixels — so the reason belongs in the label
        # the operator reads, not only in the disabled button's tooltip.
        _frame = self._landmark_frame_block()
        if _frame is not None:
            lbl.setText(_frame)
            _btn_f = getattr(self, "_export_btn", None)
            if _btn_f is not None:
                _btn_f.setEnabled(False)
                _btn_f.setToolTip(_frame)
            self._render_acq_estimate(blocked=True)
            return
        prev = self._preview_plan()
        _eb = prev.get("_empty_band")
        if _eb is not None:
            lbl.setText(f"Band #{_eb:02d} has no cells — click a band that has cells.")
        elif prev.get("needs_band"):
            lbl.setText(_NEEDS_BAND_NO_PLAN if prev.get("_no_bands") else _NEEDS_BAND_SELECTION)
        else:
            _lines = _tex.format_plan_preview(
                prev["summary"], calibrated=prev["calibrated"], rms_um=prev["rms_um"],
                rms_max=prev["max_rms"], scope=prev["scope"],
                gate_desc=prev["gate_desc"], blanks_placed=prev["blanks_placed"],
                pre_clipped=(prev.get("band_idx") is not None),
                seconds_per_spectrum=self._seconds_per_spectrum(),
                scope_note=self._band_scope_note(prev))
            # The shortfall sentence moves OUT of the grey preview text and into its own bold-orange
            # label (2026-09-27), so a cell that will not get the operator's N points reads like the
            # warning it is. Filtered by identity against the same function that wrote it — one source
            # of truth, and the sentence can never end up on the panel twice or differ between the two.
            # `summary` is None before the landmark fit exists (format_plan_preview renders "Not
            # calibrated" for it), and there is then no plan to count a shortfall from.
            _short = ("" if prev["summary"] is None
                      else _tex.shortfall_preview_line(prev["summary"]))
            self._set_export_shortfall(_short)
            lbl.setText("\n".join(ln for ln in _lines if ln != _short))
        reason = self._export_block(prev)
        btn = getattr(self, "_export_btn", None)
        if btn is not None:
            # A poor fit alone leaves the button usable: Export explains and asks (2026-10-02).
            _fit_only = reason is not None and self._only_the_fit_blocks(prev)
            btn.setEnabled(reason is None or _fit_only)
            btn.setToolTip(("Warning — " + reason + " Export will ask before writing.") if _fit_only
                           else (reason or "Write the WITec point list + provenance manifest"))
        self._render_acq_estimate(prev)

    def _sync_points_per_cell_limit(self):
        """Points per Cell is 1–7 with the A–G rules (A … G; R9 returns the first n) and 1–50 with the older
        spread layout. Follows the layout in force; a value above 7 is brought down to 7 and that is SAID,
        because the time estimate and the export change with it."""
        from raman.targeting.point_layout import AG_MAX_POINTS
        spin = getattr(self, "_pts_per_cell_spin", None)
        if spin is None or not callable(getattr(spin, "setMaximum", None)):
            return                            # no box, or a headless stand-in's: nothing to limit
        try:
            ag = _point_layout_of(self).is_ag
        except Exception:
            _logger.debug("point layout not resolvable for the Points per Cell limit", exc_info=True)
            return
        _tpl.sync_legend(self, ag)            # the preview's A–G colour key follows the layout too
        want = AG_MAX_POINTS if ag else SPREAD_MAX_POINTS_PER_CELL
        if spin.maximum() == want:
            return
        before = int(spin.value())
        spin.blockSignals(True)               # the caller is re-rendering everything that reads it anyway
        try:
            spin.setMaximum(want)
        finally:
            spin.blockSignals(False)
        spin.setToolTip(POINTS_PER_CELL_TOOLTIP_AG if ag else POINTS_PER_CELL_TOOLTIP_SPREAD)
        if int(spin.value()) != before:
            self._log(f"Points per Cell is 1–{AG_MAX_POINTS} with the A–G rules (one point per letter, A … G), "
                      f"so it is now {int(spin.value())} (was {before}).", color="orange")
            if self._chk_preview_pts.isChecked():
                self._update_sample_preview()

    def _band_scope_note(self, prev):
        """The preview's sentence about focal bands for THIS export, or "".

        (a) A focal band is the scope and "Wells to export" divides: a band is one focus plane of the whole
        slide and its file is written straight out of the band plan, so the well scope does not apply to it.
        Said rather than left to be inferred: a chooser that appears to be set and is not acting is how an
        operator ends up with a file they believe is one well's.
        (b) All cells with a band highlighted: the highlight does not narrow the export any more (2026-10-20);
        said so a hand used to "click a band, press Export" is not surprised by a whole-well file.
        (c) All cells spanning two or more focal bands: the focus spread (Herb: warn, still export)."""
        if prev.get("band_idx") is not None:
            split, only = export_scope_choice(self)
            if not (split or only):
                return ""
            what = "one file per well" if split else f"only well {only}"
            return (f"“Wells to export” is set to {what}, which divides the whole-population export. A "
                    f"focal band writes its own file, holding that band's cells from every well — choose "
                    f"“All cells in the well” to export well by well.")
        if prev.get("needs_band"):
            return ""
        parts = []
        sel = self._state.get("selected_band")
        if sel is not None and self._state.get("band_plan") is not None:
            parts.append(f"Band #{int(sel):02d} is only highlighted: “All cells in the well” exports every cell.")
        from raman.imaging.focal_bands import focus_spread_sentence as _spread_text
        _spread = _spread_text(prev.get("focus_spread"))
        if _spread:
            parts.append(_spread)
        return " ".join(parts)

    def _export_with_confirm(self, force_whole=False):
        """The ONE guarded export both the Targeting 'Export WITec coordinates'
        button AND the Explore FL-gate export button go through. Scope-aware: a
        SELECTED focal band exports that band (already in-hull, no confirm); else
        all gated cells with block (bad/absent calibration, nothing to export) +
        confirm-on-surprise (cells dropped outside the hull). Returns a summary
        string ('ERROR:…' on a block; 'Cancelled…' if the hull-drop is declined).

        ``force_whole=True`` (the Explore FL-gate button, via the bridge) always
        exports the whole gated population — it has no band list, so it must not
        inherit the Targeting band-selection block."""
        from raman.app import dialogs
        import os as _osm
        from raman.targeting import targeting_export as _tex
        # What THIS export hands to WITec; never the previous one's copy (status line and reveal read it).
        self._state.update(witec_handoff=[])
        prev = self._preview_plan(force_whole=force_whole)
        reason = self._export_block(prev)
        override_fit = False
        if reason:
            if not self._only_the_fit_blocks(prev):
                return f"ERROR: {reason}"
            # The operator's call at the microscope (Herb, 2026-10-02): a poor fit warns, it does not stop.
            if not dialogs.confirm(
                    self, f"{reason}\n\nExport anyway? The targets may land off their cells; you can "
                          f"judge that at the microscope. This choice is recorded with the point list.",
                    destructive=True):
                return "Cancelled — the landmark fit is below the accuracy limit."
            override_fit = True
        if prev.get("band_idx") is not None:
            # A round whose other bands were placed with another layout (spread before 2026-10-02, or nuclei
            # segmented after some bands were exported) would mix two sampling designs, split by focal band
            # — asked here, said in orange and recorded by the band export (review 2026-10-02). Never
            # silently kept on the old layout: Herb's decision 3 keeps it only for reopening.
            _chg = _tpl.round_layout_change(self, prev["band_idx"], _point_layout_of(self))
            if _chg and not dialogs.confirm(
                    self, f"{_chg['text']}\n\nExport this band anyway? The change is recorded with the "
                          f"point list.", destructive=True):
                return "Cancelled — this round's other bands were placed with a different point layout."
            # Band cells come from the band plan (already gated + hull-clipped),
            # so no confirm-on-hull-drop is possible; write the band + a manifest.
            msg = self._export_one_band(prev["band_idx"])
            if "wrote" in str(msg) and self._state.get("point_list_path"):
                _base = _osm.path.splitext(self._state["point_list_path"])[0]
                # The band cells were selected at Compute Bands with the gate the band plan snapshotted,
                # reading the readouts it recorded; record THAT gate and whether THOSE readouts are out of
                # date, not whatever is chosen or recomputed now (the preview warns when they differ).
                _bp_m = self._state.get("band_plan") or {}
                self._write_export_manifest(
                    prev["plan"], _base,
                    [_osm.path.basename(self._state["point_list_path"])], prev["scope"],
                    gates=_bp_m.get("gates_used"), readouts_used=_bp_m.get("readouts_used"),
                    sidecars=getattr(self, "_band_sidecars", None),
                    layout_change=getattr(self, "_band_layout_change", None),
                    band_accuracy=_bp_m.get("accuracy"))
                self._hand_to_witec([self._state.get("point_list_path")], kind="band",
                                    band_idx=prev["band_idx"])
            self._refresh_band_list(); self._refresh_band_overlay()
            return msg
        include_low = False
        s0 = prev["summary"]
        if s0 is not None and s0.n_dropped_outside_hull:
            _region = self._accuracy_region()
            _fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
            _worst = (_region.worst_error_um([c for c in (self._state.get("mosaic_cells") or [])
                                              if not c.get("excluded")], _fac) if _region else None)
            _limit = _region.limit_um if _region else self._accuracy_limit_um()
            include_low = dialogs.question(
                self, f"{s0.n_dropped_outside_hull} cell(s) are beyond the targeting accuracy limit: their "
                      f"expected error is over {_limit:g} µm"
                      + (f" (up to {_worst:.0f} µm)" if _worst else "")
                      + ", because they lie far from the landmarks.\n\nInclude them anyway? Yes exports "
                        "them too; No leaves them out. The choice is recorded with the point list.",
                default_no=True)                 # including them is a deliberate choice, never an Enter
        if include_low or override_fit:
            self._export_include_low_accuracy = include_low
            self._export_override_fit = override_fit
            try:
                if include_low:
                    self._log(f"Including {s0.n_dropped_outside_hull} cell(s) beyond the targeting accuracy "
                              f"limit, as chosen.", color="orange")
                if override_fit:
                    self._log("Exporting with a landmark fit below the accuracy limit, as chosen.",
                              color="orange")
                return _said_the_spread(self, self._export_gated_targets(), prev, force_whole)
            finally:
                self._export_include_low_accuracy = False
                self._export_override_fit = False
        if _tex.export_needs_confirm(prev["summary"]):
            s = prev["summary"]
            # On a slide the aggregate is N different losses. Name the wells and their RATES here,
            # at the one moment the operator is deciding: the clip takes each well's outer annulus,
            # so a well at 19.5 % and a well at 0.0 % are no longer measuring the same population,
            # and nothing downstream can recover that from the exported point list.
            _by_well = _tex.hull_loss_by_well_lines(s)
            _per_well = ("\n\nPer coverslip — the clip takes each well's OUTER edge first, so these "
                         "wells are no longer comparable to the ones that lost nothing:\n  "
                         + "\n  ".join(_by_well)
                         + "\n\nAdding a landmark at the outward extreme of each perimeter well "
                           "shrinks this.") if _by_well else ""
            if not dialogs.confirm(
                self,
                f"{s.n_dropped_outside_hull} cell(s) beyond the targeting accuracy limit will NOT be "
                f"measured.{_per_well}\n\nExport the remaining {s.n_cells_exported} cell(s)?",
                destructive=True):
                return "Cancelled — the cells beyond the targeting accuracy limit were not exported."
        return _said_the_spread(self, self._export_gated_targets(), prev, force_whole)

    def _export_targets_bridge(self):
        """The Explore FL-gate export entry (registered as the bridge's
        ``export_targets`` callback): always the WHOLE gated population. A named
        bound method (not a lambda) so the shared callback keeps ``__self__`` —
        the GUI-golden harness reaches the window instance through it."""
        return self._export_with_confirm(force_whole=True)

    def _on_export_coords(self):
        """The Targeting-Setup 'Export WITec coordinates' button: run the guarded
        export, log the result, refresh the preview, reveal the output folder."""
        msg = self._export_with_confirm()
        self._log(msg, color=("red" if str(msg).startswith("ERROR")
                              else "gray" if str(msg).startswith("Cancelled")
                              else "black"))
        self._refresh_export_preview()
        if not (str(msg).startswith("ERROR") or str(msg).startswith("Cancelled")):
            _copies = self._state.get("witec_handoff") or []
            if _copies:                                # the file WITec is given, shown selected (2026-10-20)
                from raman.targeting import targeting_common as _tc
                from raman.targeting.witec_folder import status_line as _wsl
                self._log(_wsl(_copies), color="gray")
                _tc.reveal_in_file_manager(_copies[0])
                return
            if self._state.get("point_list_path"):     # the Output CSV box is hidden: say where it went
                self._log(f"Point list written to {self._state.get('point_list_path')}", color="gray")
            _reveal_folder(self._state.get("point_list_path"))

    def _plan_summary_text(self, plan, out_path, paths=None):
        """Human-readable one-liner built from the TargetPlan summary — the SAME
        numbers the files were written from, never recomputed.

        ``paths`` (what ``_write_plan`` actually wrote) so a multi-file export names its files instead of
        a base path nothing was written to. A single-file export's wording is byte-identical to before —
        the GUI-golden fingerprint pins it — and the per-well clause appears only when the files were
        split."""
        import os as _os
        from raman.targeting.targeting_export import per_well_count_text as _pwct
        s = plan.summary
        bits = [f"Exported {s.n_cells_exported} distinct cell(s), "
                f"{s.n_cell_points} point(s)"]
        if s.groups:
            bits.append(" (" + ", ".join(f"{n} {g.split(':')[-1]}"
                                         for g, n in s.groups.items()) + ")")
        _names = [_os.path.basename(p) for p in (paths or [out_path])]
        bits.append(f" → {', '.join(_names)}" if len(_names) <= 4 else
                    f" → {len(_names)} files beside {_os.path.basename(out_path)}")
        extras = []
        bn = self._state.get("_blank_diag")
        if bn:
            extras.append(str(bn))
        if s.n_dropped_outside_hull:
            extras.append(f"left out {s.n_dropped_outside_hull} beyond the targeting accuracy limit")
        if s.n_gate_excluded:
            extras.append(f"dropped {s.n_gate_excluded} gate-excluded")
        if s.points_per_cell > 1:
            extras.append(f"{s.points_per_cell} pts/cell")
        if s.n_cells_skipped_by_layout:
            # The A–G rules' own selection (border, well wall, nucleus count), apart from the operator's.
            from raman.targeting.point_layout import skipped_text as _skt
            extras.append(f"{s.n_cells_skipped_by_layout} cell(s) got no A–G points "
                          f"({_skt(s.layout_skipped_by_reason)})")
        if s.n_failed_points_excluded:
            extras.append(f"{s.n_failed_points_excluded} QC-failed point(s) left out")
        if s.n_failed_points_included:
            extras.append(f"{s.n_failed_points_included} QC-failed point(s) INCLUDED as chosen")
        if s.n_tiles:
            extras.append(f"split into {s.n_tiles} focal tiles")
        if s.only_well:
            extras.append(f"only well {s.only_well} of the wells planned")
        if s.split_by_well:
            # Wells and files counted apart, as the preview counts them: the gate-group and focal-tile
            # axes divide each well's file further, so the file count is not the well count.
            extras.append(f"{s.n_files} files, one per well ({_pwct(s.cells_by_well)} cells)"
                          if s.n_files == s.n_wells_filed else
                          f"{s.n_files} files for {s.n_wells_filed} well(s), divided further by gate "
                          f"group or focal tile ({_pwct(s.cells_by_well)} cells)")
        if s.n_blanks_unfiled:
            # The preview's own words. n_blanks_unfiled counts blanks placed BETWEEN the wells AND
            # blanks placed in a well this export does not write; calling all of them "between the
            # wells" told the operator their A2 blank was on the PDMS.
            extras.append(f"{s.n_blanks_unfiled} blank(s) placed between the wells (or in a well this "
                          f"export does not write) written to no file")
        if s.wells_without_blank:
            extras.append(f"NO blank for well {', '.join(s.wells_without_blank)}")
        if extras:
            bits.append("; " + "; ".join(extras))
        return "".join(bits)

    def _export_gated_targets(self):
        """Calibrate (corners + stage coords) and export the gated cells to
        WITec point list(s) through the ONE pure planner (targeting_export).
        Returns a human-readable summary; on a problem returns a string starting
        with 'ERROR:'. Exposed (via _targeting_shared) so the Explore
        Fluorescence-gate panel can trigger the export directly without
        switching to Run pipeline."""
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
        out_path = self._point_list_out_path()
        if not out_path:
            return "ERROR: set an Output CSV path in Targeting Setup."
        try:
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            tcfg = self._cfg.get("targeting", {})
            cal2 = _fps(
                _np.array(self._corner_pts(), dtype=float),
                _np.array(stage_pairs, dtype=float),
                min_landmarks=int(tcfg.get("landmark_min_count", 3)),
                source_size=self._state["bf_img"].shape, auto_flip=True)
        except Exception as exc:
            return f"ERROR: calibration failed — {exc}"
        self._state["um_per_px"] = abs(cal2.transform.a)
        # The same number in the measurement-only slot, so this fit is the scale the well's areas are
        # reported at after the session is saved and reopened (image_scale.fit_scale).
        self._state["fit_um_per_px"] = abs(cal2.transform.a)
        # Hard RMS abort (moved here from the retired Run-pipeline path): a bad
        # calibration would place every target off its cell, so refuse rather
        # than write coordinates the laser can't trust.
        max_rms = float(tcfg.get("landmark_max_rms_residual_um", 5.0))
        if float(cal2.rms_residual_um) > max_rms and not getattr(self, "_export_override_fit", False):
            return (f"ERROR: fit RMS {cal2.rms_residual_um:.2f} µm exceeds "
                    f"{max_rms:.1f} µm — recheck the landmark or stage "
                    f"coordinate with the largest residual before exporting.")
        # P1-2: the same abort on the HELD-OUT (leave-one-out) residual. The in-sample RMS above cannot
        # see a mis-click at the 4-6 landmarks of a re-registration — least squares bends the fit toward
        # the bad point, so its own residual shrinks and the RMS reports agreement with data the fit
        # already absorbed (measured: RMS 3.8 µm passes ≤5 while the held-out residual is 10.0 µm).
        # Same operator threshold by default; no new domain value invented. Not assessable → not blocked.
        _max_loo = float(tcfg.get("landmark_max_loo_residual_um", max_rms))
        try:
            from raman.imaging.landmark_fit import loo_residuals_um as _loo2
            if len(self._corner_pts()) < LOO_MIN_LANDMARKS:
                raise ValueError(f"fewer than {LOO_MIN_LANDMARKS} landmarks: leave-one-out not meaningful")
            _lv = _loo2(_np.array(self._corner_pts(), dtype=float),
                        _np.array(stage_pairs, dtype=float),
                        source_size=self._state["bf_img"].shape, auto_flip=True)
            _lmax = float(_np.max(_lv)) if len(_lv) else None
        except Exception as _le2:
            _logger.debug(f"[export] leave-one-out abort not assessed: {_le2}")
            _lmax = None
        if _lmax is not None and _lmax > _max_loo and not getattr(self, "_export_override_fit", False):
            _worst = int(_np.argmax(_lv))
            return (f"ERROR: landmark accuracy fails the leave-one-out check — the worst held-out "
                    f"residual is {_lmax:.2f} µm (limit {_max_loo:.1f} µm), at landmark #{_worst + 1}. "
                    f"The in-sample fit RMS ({cal2.rms_residual_um:.2f} µm) looks fine because that "
                    f"landmark pulls the fit toward itself. Recheck its stage coordinate.")
        # Probe with NO blanks first: only build blanks (which mutate _state)
        # once we know a cell will be exported, so the error returns below stay
        # side-effect-free — behavior-preserving with the pre-refactor code.
        plan = self._plan_targets(cal2.transform)
        if not plan.summary.n_cells_exported:
            # Distinguish the two empty outcomes the way the old code did.
            if (plan.summary.n_matched
                    and plan.summary.n_dropped_outside_hull == plan.summary.n_matched):
                return ("ERROR: every cell is beyond the targeting accuracy limit — add landmarks "
                        "nearer the cells, or include them when Export asks.")
            return "ERROR: all cells are excluded — nothing to export."
        blanks = self._build_blank_targets(cal2.transform)
        plan = self._plan_targets(cal2.transform, blanks, design_detail=True)
        _paths = self._write_plan(plan, out_path, scope=self._export_scope_text(),
                                  fit_rms_um=float(cal2.rms_residual_um))
        _tpl.log_point_layout(self, plan.summary)
        self._hand_to_witec(_paths, kind="all")
        # P2-1: the laser now HAS these coordinates. Record the round as interrupted-until-committed,
        # so a crash before Commit does not lose its id + operator date. Written beside the session
        # (never inside it), so Discard can remove it without rewriting the session.
        _draft2 = self._state.get("draft_round")
        if _draft2 is not None:
            # P1-3: record HOW this round's coordinates were calibrated — the landmarks clicked, the
            # stage coords read for them, the in-sample AND held-out residuals, the gate verdict and its
            # threshold, what was inherited vs fit fresh, and who/when. Built HERE because this is the
            # calibration the round's coordinates are actually placed with. Without it a marginal round
            # is unauditable: a subtly-bad earlier fit propagates into every round that carried its
            # linear part, with no way to tell which are contaminated.
            try:
                from raman.analysis.calibration_record import build_calibration_record as _bcr
                _prior_sessions = self._state.get("acquisition_sessions") or []
                _inh = None
                if _prior_sessions:
                    _last = _prior_sessions[-1]
                    _inh = (_last.get("session_id") if isinstance(_last, dict)
                            else getattr(_last, "session_id", None))
                self._state["draft_calibration_record"] = _bcr(
                    session_id=_draft2.session_id, operator=_getpass.getuser(),
                    pixel_pts=_np.array(self._corner_pts(), dtype=float),
                    stage_pts_um=_np.array(stage_pairs, dtype=float), cal=cal2,
                    max_loo_um=_max_loo, source_size=self._state["bf_img"].shape,
                    z_um=_landmark_z_list(self._state), inherited_from=_inh,
                    scale_check=self._state.get("_scale_check"))
            except Exception as _cre:
                _logger.warning(f"[round] calibration record not built: {_cre}")
            # P2-2: warn (do not block) if this round's patch is disjoint from every prior round's —
            # surfaced HERE, at the export, because that is the last moment it is actionable and before
            # any instrument time is spent. Advisory: a disjoint patch is sometimes unavoidable once
            # earlier rounds have consumed a region, and the science call is the operator's.
            from raman.session import interrupted_round as _ir2
            _tgt_now = sorted({int(t.source_label) for f in plan.files for t in f.targets
                               if t.kind == "cell"})
            _ir2.write_record(self._state.get("session_path"),
                              session_id=_draft2.session_id, acq_date=_draft2.acq_date,
                              targeted_ids=_tgt_now)
            # The warning judges the patch THIS ROUND occupies, so it reads back the record just
            # written, which unions the round's exports (interrupted_round.write_record). Exporting a
            # slide one well at a time is several exports of one round: judged on the well just written,
            # every well after the first looks like a fresh disjoint patch and the warning cries wolf.
            _rec2 = _ir2.read_record(self._state.get("session_path")) or {}
            _warn = self._interleave_warning(
                sorted({int(c) for c in (_rec2.get("targeted_ids") or _tgt_now)}))
            if _warn:
                self._log(f"WARNING: {_warn}", color="orange")
        return self._plan_summary_text(plan, out_path, _paths)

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
        from raman.core.blank_ids import blank_point_name as _bpn_e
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
        # The focus Z this band is acquired at (the band-centre set-Z). Recorded with this FILE's entry below
        # (export_record) and written to each cell's collection Z when this file's result is LOADED — stored as
        # data, not re-derived from a band index that a later z0 shift renumbers, and never stamped on cells by
        # an export that may not be run (2026-10-20: an export once relabelled cells measured at another focus).
        _set_z = None
        try:
            _set_z = float(next(b.set_z_um for b in bp["plan"].bands
                                if int(b.index) == int(band_idx)))
        except StopIteration:
            _set_z = None
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        # On a slide each point is named '{well}__...' exactly as the whole-population export names it.
        # The band plan holds the LIVE untagged cells (it must: an exclusion made after Compute Bands is
        # read off them below), so the well is derived here, from the same rule, not read off the cell.
        # Untagged, a band file of the slide was imported whole into an opened well (export harness,
        # 2026-09-21: band 0 of a 6-well slide put 58 cells from four other wells into A3), and the
        # per-well split of the result filed it under no well.
        from raman.session.pointlist_results import well_tagged_name as _wtn
        _band_live = [by_id[cid] for cid in cids if cid in by_id]
        _well_of = dict(zip((int(c.get("id")) for c in _band_live),
                            _wells_of_points(self._state, [(c.get("x"), c.get("y")) for c in _band_live])))
        rows = []      # (name, x_px, y_px, source_label)
        _planned_px = {}                       # canonical point name -> planned pixel (see the loop)
        _staged = []                           # cells this file plans (some may get no A–G point)
        from raman.targeting.point_layout import indexed_points as _indexed_points
        for cid in cids:
            c = by_id.get(cid)
            # Skip cells excluded AFTER Compute Bands (band_cells is a compute-time
            # snapshot): the exclude handler flips c['excluded'] on the live dict,
            # so honor it here — otherwise the laser would visit an excluded cell
            # and the written file would disagree with the preview (which filters
            # excluded via plan_gated_targets). Mirrors targeting_export.py's clip.
            if c is None or c.get("excluded"):
                continue
            grp = cell_group.get(cid)
            prefix = (grp + "_") if grp else ""
            # The SAME injected sampler the band preview, the export preview and the on-screen
            # dots use — self._cached_sample_points, which carries measurement_scale(state) — not a
            # bare _sample_points_for_cell() with no scale (fixed 2026-09-27). Without the scale
            # the sampler cannot convert either of its two physical limits, so it fell back to a
            # 1.0 px separation floor and dropped the laser-spot term from the edge margin: the
            # file the operator got was placed under a different, undisclosed floor from the plan
            # they had just read. Measured on A5's real geometry at N=10, the band preview would
            # warn that cells 858, 1126 and 1151 get 9, 2 and 4 points and state a 3.0 um floor,
            # while this writer handed those same cells 10, 6 and 10 points at 2.2 and 1.5 um.
            # exported_point_px below records these positions, so the unscaled placement was also
            # what the session stored as where the laser went.
            # ...and k is the point's FIXED index as the sampler gives it (2026-10-02): an A–G letter
            # (A = 0 … G = 6), so a letter QC left out leaves a gap rather than renumbering the rest.
            _staged.append(int(cid))
            for _k, _px, _py in _indexed_points(self._cached_sample_points(c, npts)):
                rows.append((_wtn(_well_of.get(cid), f"{prefix}c{cid}_p{_k}"), _px, _py, cid))
                # RECORD where in the image this point is going, keyed by the CANONICAL (gate- and
                # well-untagged) export name -- the key `merge_band_results` joins its sidecar on. The
                # export has always computed this pixel and then thrown it away at the stage
                # conversion two lines below, which is why a returned spectrum could be traced to its
                # cell but never to its place inside the cell. Recording it here makes the position a
                # measured fact of the export rather than something a later session has to re-derive
                # from outlines that may since have been re-segmented.
                _planned_px[f"c{cid}_p{_k}"] = (float(_px), float(_py))
        _lay = _point_layout_of(self)
        _skip_txt = _tpl.band_layout_text(self, _lay, _staged, npts, band_idx)
        # This round's OTHER exported bands placed with another layout: said in orange on every path (the
        # interactive export has already asked), and recorded in this band's manifest (_band_layout_change,
        # read by _export_with_confirm). Asked before this band's own record is written.
        self._band_layout_change = _tpl.round_layout_change(self, band_idx, _lay) if rows else None
        if self._band_layout_change:
            self._log(f"[bands] band {band_idx}: {self._band_layout_change['text']}", color="orange")
        if not rows:
            return f"band {band_idx}: no cells." + _skip_txt
        _short_txt = self._band_shortfall_text(rows, npts, _band_live, layout=_lay)
        pix = _np_b.array([[r[1] / fac, r[2] / fac] for r in rows], dtype=float)
        stg = _apsim(bp["transform"], pix)
        tgts = [_TP(name=rows[j][0], x_um=float(stg[j, 0]),
                    y_um=float(stg[j, 1]), kind="cell", source_label=rows[j][3])
                for j in range(len(rows))]
        # Append this band's blanks so per-band acquisition collects background
        # points → enables background subtraction. Re-binned LIVE from the current
        # placed blanks (_live_band_blanks), NOT bp's compute-time snapshot, so
        # blanks added AFTER Compute Bands are included in the export.
        _all_band_blanks = self._live_band_blanks(bp)
        _band_blanks = _all_band_blanks.get(int(band_idx), [])
        # A blank inside a well carries that well's tag, as in the whole-population export. The stable
        # blank ids run parallel to the placed positions (_live_band_blanks has just synced them).
        _blank_well = dict(zip((int(_i) for _i in self._state.get("blank_ids") or []),
                               _wells_of_points(self._state, self._state.get("blank_px") or [])))
        _nbk = 0; _n_out = 0
        for (_bid_, _bx, _by, _inh) in _band_blanks:
            tgts.append(_TP(name=_wtn(_blank_well.get(int(_bid_)), _bpn_e(int(_bid_))),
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
        # Say what happened to the BLANKS, including — especially — when the answer is
        # "none". Silence on a zero-blank band is what let 24 sessions be exported with no
        # background reference and no warning. See focal_bands.blank_export_report.
        from raman.imaging.focal_bands import blank_export_report as _ber
        for _msg, _col in _ber(int(band_idx), len(_band_blanks),
                               len(self._state.get("blank_px") or []),
                               sum(len(v) for v in _all_band_blanks.values())):
            self._log(f"[bands] {_msg}", color=_col)
        _setz = {b.index: b.set_z_um
                 for b in bp["plan"].bands}.get(int(band_idx), 0.0)
        out = self._point_list_out_path()
        base, ext = _os_b.path.splitext(out)
        path = f"{base}_band_{int(band_idx):02d}_z{_setz:+.1f}{ext or '.csv'}"
        _wplc(tgts, path)
        self._state["point_list_path"] = path
        self._state.setdefault("bands_exported", set()).add(int(band_idx))
        self._state.update(last_point_list={"file": _os_b.path.basename(path), "band": int(band_idx)})
        # The planned pixels of THIS band, accumulated across bands (each band writes its own file and
        # the names never collide), plus the identity of the segmentation they were planned against.
        # The signature is not needed to USE these positions -- they are values -- but it is the only
        # thing that can tell a later session whether an outline-derived RECOMPUTE for some other
        # round is still valid, so it is recorded at the one moment it is known to be true.
        # ...and the LAYOUT that placed them (2026-10-02), through the one recorder every export uses.
        _tpl.record_exported_points(self, _planned_px, {int(r[3]) for r in rows}, _lay, npts)
        from raman.targeting import export_record as _er
        _record_exports(self._state, [_er.entry(_os_b.path.basename(path), _er.BAND, {int(r[3]) for r in rows},
                                                band=int(band_idx), set_z=_set_z)])
        # The A–G per-point / per-cell record beside THIS band's file; its names reach the band's manifest
        # (written by _export_with_confirm right after this returns) through _band_sidecars.
        self._band_sidecars = _tpl.write_point_sidecars(self, _os_b.path.splitext(path)[0], tgts, _staged,
                                                        npts, _lay, _tpl.current_fit_rms_um(self))
        # The blank count is ALWAYS stated, including "+ 0 blanks": a summary that omits it
        # when there are none reads exactly like a summary from a band that had some. The
        # SPLIT is stated with it, because one band is not the acquisition: "+ 1 blanks" out
        # of 15 placed is a background reference only if the other bands are run too.
        return (f"band {band_idx} (set-Z {_setz:+.1f} µm): wrote {len(tgts)} "
                f"pts / {len(cids)} cells + {_nbk} blanks "
                f"(of {len(self._state.get('blank_px') or [])} placed)"
                + f" → {_os_b.path.basename(path)}" + _short_txt + _skip_txt)

    def _band_shortfall_text(self, rows, npts, band_cells, layout=None):
        """Say — in the log AND in the status line this band's export returns — how many of this
        band's cells will get fewer than ``npts`` points, and name them.

        The whole-population export has run its targets through
        :func:`targeting_export.point_shortfall` since 2026-09-25 and shows the result as a
        blocking preview line; the BAND writer never did, so the one export path that writes its
        own point list was also the one with no per-file shortfall count. Each band file is one
        WITec run, so "how many points does this cell get" has to be answerable per file, not only
        for the aggregate plan.

        Counted off the rows about to be written, exactly as ``point_shortfall`` counts off the
        planned targets, so the number describes the FILE. Never raises: a shortfall report must
        not be able to stop an export."""
        try:
            from raman.targeting.targeting_export import point_shortfall as _psf
            from raman.targeting.targeting import TargetPoint as _TPs
            _tg = [_TPs(name=str(r[0]), x_um=float(r[1]), y_um=float(r[2]), kind="cell",
                        source_label=r[3]) for r in rows]
            _short, _ = _psf(_tg, int(npts), {int(c.get("id")): c for c in band_cells},
                             self._measurement_um_per_px(), layout=layout)
        except Exception:
            # Broad and non-fatal on purpose (same reason as _shortfall_reason's): this is the
            # REPORT of a shortfall, not the placement. The file is already correct.
            _logger.warning("could not count this band's points-per-cell shortfall", exc_info=True)
            return ""
        if not _short:
            return ""
        _ids = sorted(_short)
        _shown = ", ".join(str(i) for i in _ids[:6])
        _more = f" (+{len(_ids) - 6} more)" if len(_ids) > 6 else ""
        self._log(f"[bands] ⚠ {len(_ids)} cell(s) in this band get FEWER than {npts} points — "
                  f"ids {_shown}{_more}. First: {_short[_ids[0]][1]}.", color="orange")
        return f"  ⚠ {len(_ids)} cell(s) short of {npts} points (ids {_shown}{_more})"

    def _update_band_sel_edge(self):
        """Draw the selected band's boundary as a smooth thick outline (vector, antialiased). The
        band-index field is coarse (a G-point grid), so tracing the raw binary mask and scaling to
        the full-res image gives a grid-resolution STAIRCASE. Fix: bilinear-UPSCALE + lightly blur
        the mask before contouring — the same smooth-edge trick the band FILL uses (_ensure_band_fill)
        — so marching-squares traces a smooth curve instead of ~35-px steps. A symmetric blur leaves
        the 0.5 iso-line on the true edge (straight plane-band edges don't shift; hull corners just
        round slightly). Fast — recomputed per selection; cleared when nothing is selected."""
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
        Gy = Gx = G                            # contour-grid size (updated if the upscale succeeds)
        try:
            from scipy.ndimage import zoom as _zoom_e, gaussian_filter as _gf_e
            mask = _gf_e(_zoom_e(mask, 4, order=1), 2.0)   # 4x finer grid, then de-staircase
            Gy, Gx = mask.shape
        except Exception:
            _logger.debug("smoothing the band-edge mask before contouring failed", exc_info=True)
        try:
            from skimage.measure import find_contours as _fc
            conts = _fc(mask, 0.5)
        except Exception:
            conts = []
        xs = []; ys = []
        for c in conts:                       # c is (row=y, col=x) on the (up)scaled grid
            xs.extend((c[:, 1] / (Gx - 1) * (W - 1)).tolist())
            ys.extend((c[:, 0] / (Gy - 1) * (H - 1)).tolist())
            xs.append(float("nan")); ys.append(float("nan"))   # break contours
        self._band_sel_edge_item.setData(xs, ys, connect="finite")

    def _band_review_active(self):
        """True when REVIEWING a completed well: no draft round in progress AND at least one committed
        round on record. In that state the band LIST shows the round's stored snapshot (the geometry it
        was measured with), so the same "review" gate is used to suppress the band OVERLAY — which is a
        LIVE recompute over the current surface and would otherwise paint a banding the operator never
        used, silently disagreeing with the list. Single source of truth for the review condition.

        A single-round / legacy well with a display-only ``collected_band_snapshot`` (and no session) is
        the same situation — the list shows a stored/reconstructed banding, so the live overlay must be
        suppressed too, or it would disagree with the list."""
        return (self._state.get("draft_round") is None
                and (bool(self._state.get("acquisition_sessions"))
                     or bool(self._state.get("collected_band_snapshot"))))

    def _refresh_band_overlay(self):
        # A collected-band snapshot IS paintable (its own z0 lines the stripes up with the band list), so
        # in that review state respect the Show-bands checkbox and paint the reconstructed geometry rather
        # than hiding — otherwise "Show bands on image" would silently do nothing. A finished MULTI-ROUND
        # well (session review, no single-round snapshot) has no paintable field here and stays hidden, so
        # the live recompute the operator never used is never shown.
        _snap_review = bool(self._band_review_active() and self._state.get("collected_band_snapshot"))
        if self._band_review_active() and not _snap_review:
            self._band_overlay_item.setVisible(False)
            self._band_sel_edge_item.setData([], [])
            return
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
        from raman.core.rgba_overlay import RGBA_LEVELS
        self._band_overlay_item.setImage(rgba, levels=RGBA_LEVELS)
        self._band_overlay_item.setRect(_QRectF_b(0.0, 0.0, float(W), float(H)))
        self._band_overlay_item.setVisible(True)
        self._update_band_sel_edge()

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
        # Snapshot review takes precedence over the live band list in exactly one state: a completed well
        # reopened with NO draft round. There, Task 1's draft-gated scoping means the recomputed all-cells
        # band_plan reflects the CURRENT surface, not any round's — so band_plan is non-None yet must NOT be
        # shown as the round's geometry. Gate on `draft_round is None` (NOT `bp is None`, which never fires
        # in this scenario and instead mislabels a prior round while a draft with zero candidates is active).
        # While a draft IS active the review is suppressed entirely. Select the TRUE newest committed round
        # (sessions are appended chronologically, newest last) and, if it has no stored snapshot, say so
        # rather than silently falling back to an older round under the same label.
        _review = None
        if self._state.get("draft_round") is None:
            _sessions = self._state.get("acquisition_sessions") or []
            if _sessions:
                _newest = _sessions[-1]
                _fp = (_newest.get("focal_band_plan") if isinstance(_newest, dict)
                       else getattr(_newest, "focal_band_plan", None))
                _sid = (_newest.get("session_id") if isinstance(_newest, dict)
                        else getattr(_newest, "session_id", None))
                _dat = (_newest.get("acq_date") if isinstance(_newest, dict)
                        else getattr(_newest, "acq_date", None))
                _review = (_fp, _sid, _dat)
        if _review is not None:
            from raman.imaging import focal_bands as _fbx_rev
            from qtpy.QtWidgets import QLabel as _QL, QListWidgetItem as _QI
            _snap, _sid, _dat = _review

            def _add_review_row(_txt, _italic=False):
                _it = _QI(); self._band_list.addItem(_it)
                _lbl = _QL(_txt)
                _lbl.setStyleSheet("color: #555;" + (" font-style: italic;" if _italic else ""))
                self._band_list.setItemWidget(_it, _lbl)

            _add_review_row(_fbx_rev.snapshot_review_header(_sid, _dat), _italic=True)
            _rows = _fbx_rev.snapshot_review_rows(_snap)
            if not _rows:
                # Newest round predates the snapshot feature (or its Task-3 attach failed): be explicit
                # that this round's geometry was not recorded instead of borrowing an older round's.
                _rid = str(_sid) if _sid is not None else "?"
                _add_review_row(f"Round {_rid} band geometry not recorded.")
            else:
                for _txt in _rows:
                    _add_review_row(_txt)
        elif self._state.get("draft_round") is None and self._state.get("collected_band_snapshot"):
            # A single-round / LEGACY well that carries a display-only collected-band snapshot (no
            # AcquisitionSession — attaching one would reclassify the well as committed and break analysis
            # ingest / calibration). Render it read-only, same widget shape as the multi-round review so
            # the a11y tree is unchanged. A reconstructed snapshot is labelled RECONSTRUCTED in the header
            # (collected_review_header) and its reconstruction_notes are shown, so backfilled geometry can
            # never be mistaken for geometry recorded live. Suppressed while a draft round is active.
            from raman.imaging import focal_bands as _fbx_cr
            from qtpy.QtWidgets import QLabel as _QLcr, QListWidgetItem as _QIcr
            _snap = self._state.get("collected_band_snapshot")

            def _add_cr_row(_txt, _italic=False):
                _it = _QIcr(); self._band_list.addItem(_it)
                _lbl = _QLcr(_txt)
                _lbl.setStyleSheet("color: #555;" + (" font-style: italic;" if _italic else ""))
                self._band_list.setItemWidget(_it, _lbl)

            _add_cr_row(_fbx_cr.collected_review_header(_snap), _italic=True)
            for _txt in _fbx_cr.snapshot_review_rows(_snap):
                _add_cr_row(_txt)
            _notes = _snap.get("reconstruction_notes") if isinstance(_snap, dict) else None
            if _notes:
                _add_cr_row(str(_notes), _italic=True)
        elif bp is not None:
            from raman.imaging import focal_bands as _fbx_bl
            # Completion is derived from the MEASURED cells against the current plan — NOT from a stored
            # band index, which a z0 shift (exclusion / gate edit over a multi-day collection) silently
            # invalidates, leaving measured cells stranded in bands the list called "remaining".
            _status = _fbx_bl.band_collection_status(bp["band_cells"], self._state.get("measured_ids"))
            _one_n = _fbx_bl.one_focus_counts(bp["band_cells"], self._state.get(ONE_FOCUS_KEY))
            exp = self._state.get("bands_exported") or set()
            ts = self._state.get("band_timestamps") or {}
            bnpts = self._state.get("band_npts") or {}
            for _i, _b in enumerate(bp["plan"].bands):
                _nm, _nc = _status.get(int(_b.index), (0, len(bp["band_cells"].get(_b.index, []))))
                _bn = bnpts.get(int(_b.index))     # points/cell this band used (best-effort, index-keyed)
                # ...and which rules placed them ("A–G", "spread"), so a round mixing the two shows it.
                _bl = _tpl.band_layout_label(self, _b.index) if _bn else ""
                _bn_s = (f"  · {_bn} pts/cell" + (f" ({_bl})" if _bl else "")) if _bn else ""
                _n1 = _one_n.get(int(_b.index), 0)
                if _nm > 0 and _n1 >= _nm:
                    # Every measured cell of this band is kept from a run at one focus (all cells, a sensor grid,
                    # or a file that could be either) — not this band's set-Z — so never "complete" (2026-10-20).
                    _mk = f"measured at one focus ({_nm}/{_nc} cells)" + _bn_s
                    _col = "#8a6d0a"
                elif _nm > 0 and _n1:
                    # Some at this band's focus, some at one focus: the kept spectra are both, so not "complete".
                    _mk = f"◐ {_nm - _n1}/{_nc} in focus, {_n1} at one focus" + _bn_s
                    _col = "#8a6d0a"
                elif _nc and _nm >= _nc:
                    _when = ts.get(int(_b.index))
                    _mk = ("✓ complete" + _bn_s + (f"  {_when}" if _when else ""))
                    _col = "#0a8a0a"
                elif _nm > 0:
                    _mk = f"◐ {_nm}/{_nc} cells measured" + _bn_s
                    _col = "#0a7a5a"
                elif _b.index in exp:
                    _mk = "exported" + _bn_s; _col = "#b8860b"
                else:
                    _mk = "remaining"; _col = "#444"
                _is_sel = (_sel is not None and int(_b.index) == int(_sel))
                # Each row is just a label. Clicking the row SELECTS the band
                # (see _on_band_row_clicked); the single "Export WITec
                # coordinates" button below the list exports the selected band.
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
                # With the A–G rules each point is coloured by its LETTER, in the spec's palette (A deep
                # blue at the nucleus … G dark red at the far end; the key is _ag_legend_lbl), so a skipped
                # letter shows as a missing colour; points QC left out are not drawn (they are not in the
                # point list either). A failed point INCLUDED by the operator is drawn as an X, as the
                # spec's QC overlay draws it, and a gate group keeps its colour as the outline (review
                # 2026-10-02: both were lost under the letter colours).
                from raman.targeting import point_layout as _pl_pv
                _lay_pv = _point_layout_of(self)
                _ag_cols = (_pl_pv.letter_rgb() if _lay_pv.is_ag else None)
                _failed_in = set()
                if _ag_cols and _lay_pv.include_failed:
                    _failed_in = {(cid, _pl_pv._cpp.LETTER_INDEX[_l]) for cid, _ls in
                                  _lay_pv.failed([int(c.get("id", -1)) for c in _cells], _n).items()
                                  for _l in _ls}
                _xs, _ys, _brs, _syms, _pens = [], [], [], [], []
                for _c in _cells:
                    _g = _gcol.get(_cgroup.get(int(_c.get("id", -1))))
                    _b = _brush_for(_g or (0, 220, 255))
                    _pen = _pg_setup.mkPen(_g[0], _g[1], _g[2], 255, width=1) if (_ag_cols and _g) else None
                    for _k, _x, _y in _pl_pv.indexed_points(self._cached_sample_points(_c, _n)):
                        _xs.append(_x / _fac)
                        _ys.append(_y / _fac)
                        _brs.append(_brush_for(_ag_cols[_k]) if _ag_cols and _k in _ag_cols else _b)
                        _syms.append("x" if (int(_c.get("id", -1)), _k) in _failed_in else "o")
                        _pens.append(_pen)
                if not _ag_cols:
                    self._sample_pts_item.setData(_xs, _ys, brush=_brs)
                else:
                    _kw = {"pen": _pens} if any(p is not None for p in _pens) else {}
                    self._sample_pts_item.setData(_xs, _ys, brush=_brs, symbol=_syms,
                                                  size=[7 if s == "x" else 4 for s in _syms], **_kw)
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
        self._mark_dirty()                            # measured Raman band results are a saved change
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

    def _sensor_placement_sample_points(self):
        """The sensor-placement sidecar map ``{export point name: (x, y)}``, or None.

        If a sensor-placement experiment exists, its PLANNED per-point XY (keyed by export
        name) is threaded into the merge so kriging reads each spectrum's TRUE measured
        position instead of a recomputed radial pattern. None for a normal session, in which
        case merge behaviour is unchanged.

        This used to live inline in the bulk ``_load_band_results``, which is gone (the UI is
        strictly one file per focal band, both directions). It is a named helper rather than
        another inline block because losing it would not fail anything loudly — the kriging
        would just silently fall back to a recomputed radial pattern.
        """
        try:
            _blk = self._state.get("sensor_placement")
            if not _blk:
                return None
            from raman.targeting import sensor_placement as _spmod
            # Prefer the FROZEN exported grid (what WITec actually measured) over the live
            # preview grid, which a later spacing nudge could have drifted.
            _grids = _spmod.grids_from_exported(_blk) or _spmod.grids_from_block(_blk)
            return _spmod.sample_points_map(_grids) or None
        except Exception:
            _logger.debug("sensor-placement sidecar map unavailable for merge", exc_info=True)
            return None

    def _planned_sample_points(self):
        """The sidecar ``{export point name: (x, y)}`` the merge joins per-point PLANNED PIXELS on.

        Two sources, and both are records rather than inferences. The ordinary focal-band export writes
        every point it plans into ``exported_point_px`` (:meth:`_export_one_band`); an Optimal Sensor
        Placement experiment holds its own frozen exported grid. A session with neither -> ``None``, so
        the merge behaves exactly as it did and the result's ``sample_points`` stays honestly empty.

        The sensor-placement grid wins a collision: it IS the exported geometry for the cells it covers,
        and a placement export re-plans those cells' points itself.
        """
        out = dict(self._state.get("exported_point_px") or {})
        out.update(self._sensor_placement_sample_points() or {})
        return out or None

    def _load_band_result(self, path):
        """Load a band's WITec result file: accumulate coverage (its cells ->
        measured), identify + mark the matching band COMPLETE, and refresh the
        band list, overlay, and section-5 coverage. Bands load in any order.

        THE ONE import entry point. Acquisition is sequential — one band exported, that
        band measured, that band loaded back — so there is deliberately no bulk/multi-file
        and no general "load a scan" alternative in the UI. Handles CELLS AND BLANKS."""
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
        # Multi-coverslip slide: one returned file holds every coverslip's points, each name tagged
        # with its well. Keep ONLY the active well's points, so coverage, band completion and the
        # merged spectra below are this coverslip's and its cell ids do not collide with another
        # coverslip's. An untagged (ordinary single-well) file is left exactly as it was read.
        _active = self._state.get("active_well_id")
        _parts = _plr.partition_result_by_well(names_spec)
        if _active and (set(_parts) - {None}):
            names_spec = _parts.get(_active, {})
            # Tagged with a name this image's circle had BEFORE it was renamed to the active well after an
            # export (review 2026-10-02): said by name, so the drop is not read as a wrong file. Never
            # loaded under the new name — in an experiment that also has a real well of the old name the
            # cell ids overlap, and that well's results would land here.
            from raman.targeting.targeting_slide_regions import former_names_of as _former
            _was = [w for w in _former(self._state, _active) if w in _parts]
            if not names_spec and _was:
                self._log(f"[bands] this file's points are tagged {', '.join(w + '__' for w in _was)}: they "
                          f"were exported when this well's circle was named {_was[-1]}, before the image "
                          f"was filed as {_active}. Nothing was loaded into {_active} — export the bands "
                          f"not yet measured again from {_active}.", color="orange")
            elif not names_spec:
                self._log(f"[bands] this file carries no points tagged for the active well "
                          f"{_active}; nothing was loaded into it.", color="orange")
            _left_out = _blanks_left_out_message(_active, _parts)
            if _left_out:
                self._log(f"[bands] {_left_out}", color="orange")
        # Classify EVERY column and keep what could not be classified. The old loop swallowed
        # those at DEBUG level, so a background column the instrument mangled would vanish
        # between the file and the analysis without a visible message.
        _kinds, _bad = _plr.classify_point_names(list(names_spec))
        ids = [_plr.parse_point_name(_n).cell_id
               for _n, _k in _kinds.items() if _k == "cell"]
        # `ids` has one entry per acquired POINT, so at the operator's usual 4 points/cell it is
        # four times the number of cells. Everything that counts CELLS therefore counts distinct
        # ids: the status line and the band-completion note both used to report `len(ids)` as
        # "cells", which turned a 5-cell band into "loaded 20 cells" — an over-report of exactly
        # the points/cell factor, in the one message the operator reads at the scope to decide
        # whether a band came back whole. The point total is still stated, named as points.
        _cell_ids = sorted(set(ids))
        _n_blank = sum(1 for _k in _kinds.values() if _k == "blank")
        if _bad:
            _blankish = [b for b in _bad if _plr.looks_like_blank(b)]
            self._log(f"[bands] {len(_bad)} point name(s) in this file could not be "
                      f"classified and were NOT imported: {_bad[:8]}"
                      + (f" — {len(_blankish)} of them look like BACKGROUND points "
                         f"({_blankish[:4]}); this file's background may be incomplete."
                         if _blankish else ""),
                      color=("red" if _blankish else "orange"))
        # Which exported file does this result answer (export_record; spec §4.1)? Read BEFORE anything is
        # marked. An all-cells file's result — or one that could answer files of different kinds — was measured
        # at one focus, and no focal band is marked complete because of it (2026-10-20). Nothing recorded:
        # today's behaviour.
        from raman.targeting import export_record as _er
        _ans = _er.answered_by(self._state.get(_er.KEY), _cell_ids)
        # A slide's file loaded into a well opened from it (it carries OTHER wells' points): the slide's exports
        # are recorded in the slide's session, not here, so an unmatched result of it is read as one focus —
        # never as a band on a guess (second verification round, 2026-10-20).
        # Whatever it matches here: a file carrying other wells' points cannot be this well's own export, so a
        # match is a coincidence of cell ids (third verification round).
        _from_slide = bool(_cell_ids) and bool(_active and (set(_parts) - {None, _active}))
        if _from_slide:
            _ans = _er.Answer(_er.AMBIGUOUS, None, [], False)
        _all = _ans.kind in _ONE_FOCUS_KINDS
        # The points the analysis already holds, per cell — what decides which cells this result measures FIRST
        # (the merge keeps the first spectrum of each point). Not measured_ids: a load whose merge failed still
        # adds its cells there, and must not use up their first measurement.
        _held = _held_points(self._state.get("band_results"))
        self._state["measured_ids"] = (set(self._state.get("measured_ids") or set())
                                  | set(ids))
        bp = self._state.get("band_plan")
        _note = ""
        if bp is not None and _ans.kind == _er.ALL:
            _note = " — from an all-cells export (one focus): no focal band is marked complete"
        elif bp is not None and _ans.kind == _er.SENSOR:
            _note = " — from a sensor-grid export (one focus): no focal band is marked complete"
        elif bp is not None and _all and not _ans.candidates:
            _note = (" — this file was exported from the slide, whose exports are not recorded in this well: read "
                     "as measured at one focus, no focal band is marked complete")
        elif bp is not None and _all:
            _files = _er.file_names(_ans.candidates) + sorted(
                {{_er.ALL: "an all-cells export", _er.BAND: "a band export"}.get(e.get("kind"), "an export")
                 + " saved before files were recorded" for e in _ans.candidates if e.get("file") is None})
            _note = (f" — this result could answer more than one exported file ({', '.join(_files)}): read as "
                     f"measured at one focus, no focal band is marked complete")
        if bp is not None and not _all:
            _bi, _nm_, _nu_ = _fbx.identify_collected_band(_cell_ids, bp["cell_band"])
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
            # The IMAGE is not the TALLY, and only the tally enables "Export Remaining Targets" --
            # the documented route for collecting cells segmented but not measured in an earlier
            # round. It used to be reached on import via `_apply_scan_from_path`, i.e. the
            # whole-population button; once that went, loading every band left the label at its
            # constructor default "(no scan loaded)" and the export permanently greyed out. It came
            # back only if the operator happened to exclude a cell or edit a nucleus -- accidental
            # recovery, not a route. Deliberately OUTSIDE the labels/band-plan guard above: a run
            # without a band plan still has a coverage tally to report.
            self._refresh_cov_counts()
        except Exception:
            _logger.debug("section-5 coverage image refresh after band load skipped", exc_info=True)
        # Auto-feed the Explore Raman analysis: merge this band's spectra into the
        # running band_results (seed=existing) so the spectral viewer lights up as
        # bands are collected — no separate "Load band results…" step needed. Reuse
        # the names_spec/_wn already read above (no second file read). A merge
        # failure (e.g. a wavenumber-axis mismatch vs. earlier bands) must NOT break
        # the coverage / completion tracking, so it is guarded and only logged.
        _merged = False
        try:
            _resm = _plr.merge_band_results(
                [path], reader=lambda _p: (names_spec, _wn), laser_nm=_laser,
                seed=self._state.get("band_results"),
                sample_points=self._planned_sample_points())
            self._set_band_results(_resm)
            _merged = True
            if _resm.n_blank_remapped:
                self._log(f"[bands] {_resm.n_blank_remapped} blank id(s) already used by an "
                          f"earlier round were re-keyed so this round's background is kept "
                          f"({_resm.blank_id_remap}).", color="orange")
        except Exception as _mbe:
            self._log(f"[bands] band loaded, but adding it to the Raman analysis "
                 f"failed ({_mbe}); the spectral viewer is unchanged.",
                 color="orange")
        # The focus record follows the spectra the analysis KEEPS (the merge keeps the first spectrum of each
        # point): written for the cells this result put spectra in for, once its spectra are in (2026-10-20).
        if _ans.kind is not None and _merged:
            _after = _held_points(_resm)
            _first = {c for c in _cell_ids if c in _after and c not in _held}
            _grew = {c for c in _cell_ids if c in _held and len(_after.get(c, ())) > len(_held[c])}
            _mixed = _record_measured_focus(self._state, _ans, _first, _grew)
            _kept = {c for c in _cell_ids if c in _held} - _grew
            if _kept:
                self._log(f"{len(_kept)} of these cells were measured before: the analysis keeps their earlier "
                          f"spectra, and their focus record is unchanged.", color="gray")
            if _mixed:
                self._log(f"{len(_mixed)} cells that already had spectra gained points from this result, measured "
                          f"at another focus: their spectra mix two focuses, so they are recorded as measured at "
                          f"one focus, with no collection Z.", color="orange")
        elif _all:
            # Its spectra were refused, but its cells now count as measured (the band list reads that): never let
            # them read as measured at their band's focus. A clean reload then records them as first measured.
            _record_measured_focus(self._state, _ans, {c for c in _cell_ids if c not in _held}, set())
        self._refresh_band_list()
        self._refresh_band_overlay()
        _ts = self._state.get("band_timestamps") or {}
        if len(_ts) >= 2 and not _all:        # composite-assembly time span (a band result only)
            _vals = sorted(_ts.values())
            try:
                from datetime import datetime as _dt2
                _span = (_dt2.fromisoformat(_vals[-1])
                         - _dt2.fromisoformat(_vals[0]))
                self._log(f"[bands] composite assembly: {len(_ts)} bands over "
                     f"{_span} ({_vals[0]} → {_vals[-1]})")
            except Exception:
                _logger.debug("composite assembly time-span logging skipped", exc_info=True)
        # ALWAYS report the blank count, zero included. Without it the operator can load every
        # band of a run and never learn whether a single background spectrum came back — which
        # is exactly how 24 sessions reached the analysis with point_kinds == {'cell': N}.
        _ps = getattr(self._state.get("band_results"), "point_spectra", None) or {}
        _tot_bk = sum(len(_subs) for _k, _subs in _ps.items() if _k[0] == "blank")
        return (f"loaded {len(_cell_ids)} cells ({len(ids)} points) + {_n_blank} blanks{_note}"
                f" — {_tot_bk} blank spectra in the analysis so far")

    def _apply_scan_from_path(self, path, *, feed_analysis=True):
        """Classify + render coverage for the scan file at `path`, and feed its spectra —
        cells AND BACKGROUND points — into the Raman analysis. Returns True on success.

        NO LONGER REACHABLE FROM THE UI, AND DELIBERATELY KEPT. Its only production caller is
        `_restore_scan` on SESSION REOPEN, which passes `feed_analysis=False`: it is how a
        session bundle that carries a `scan.csv` (every whole-population acquisition up to and
        including June 2026 — e.g. `Third Save Session with Covarage.zip`, 459 cells + 10
        blanks) still redraws its coverage overlay when reopened. Deleting it would make those
        archives unopenable, which is why only the *button* was removed. `feed_analysis=True`
        is exercised by the tests below and by the direct-call GUI golden.

        `feed_analysis=False` does the coverage half only. Session REOPEN passes it: at that
        point `band_results` still holds the PREVIOUSLY-OPEN session's data (it is cleared and
        rehydrated from the bundled npz later, in `_restore_display`), so merging against it as
        a seed would be merging two different wells.

        This used to read the header, hand it to `scan_measured_cell_ids` — whose entire return
        type is A SET OF CELL IDS — and stop. Blanks in the file parsed correctly as
        `kind='blank'` and were then simply never added: no log, no count, no error, and
        `band_results` was never written at all, so Explore's counter hit `if _br is None` and
        rendered an EMPTY label. That is what happened to the June 2026 acquisition: its 10
        measured `blank_*` columns reached this function and died here. It was reached from a
        button named "Load Raman Scan File" — the one whose name reads like the
        general-purpose choice, so the one an operator reached for by default. That button is
        now gone: a second, more general-sounding import next to the per-band one is exactly
        how a run's background gets dropped, so the sequential per-band pair is the only way
        in.
        """
        import numpy as _np
        import os as _os
        from raman.session import pointlist_results as _plr

        labels = self._state.get("labels")
        # EVERY file the round's export wrote, not one of them: a per-well / per-gate / tiled export
        # writes nothing at the recorded base path, and coverage measured against one well's file would
        # report the round complete while five wells are untouched.
        from raman.targeting.pointlist_export import written_point_lists as _wpl
        _plists = _wpl(self._state.get("point_list_path"))
        if labels is None or not _plists:
            self._log("ERROR: load a session (or run the pipeline) first — the "
                 "coverage view needs the cell outlines + point list to "
                 "compare against.", color="red")
            return False

        # The HEADER row alone says what was measured (columns like 'c2671_p0--Spectrum--…'),
        # so the coverage decision is instant even on a multi-MB export. Parse with the
        # canonical `parse_point_name` (via scan_point_census), NOT a `cell_{id}`-only regex —
        # this app exports `c{id}_p{k}` names, so the old inline pattern found zero cells on a
        # real WITec scan and the coverage view silently failed.
        try:
            with open(path, encoding="latin-1") as f:   # match read_pointlist_result; any byte decodes
                header = f.readline()
        except Exception as exc:
            self._log(f"ERROR reading scan file: {exc}", color="red")
            return False
        _census = _plr.scan_point_census(header)
        measured = _census.cell_ids
        if _census.blankish_unparsed:
            # A column that advertises itself as background and does not parse is the June
            # failure in a new costume — name it rather than letting it vanish into the
            # routine X-Axis skip.
            self._log(f"{len(_census.blankish_unparsed)} column(s) in this scan look like "
                      f"BACKGROUND points but their names do not parse "
                      f"({_census.blankish_unparsed[:4]}) — they are not being imported. "
                      f"Blanks must be named blank_<number>.", color="red")
        if not measured and not _census.blank_ids:
            self._log("ERROR: no cell or blank columns found — is this a WITec "
                 "spectra export?", color="red")
            return False
        if feed_analysis:
            self._feed_analysis_from_scan(path, _census)
        if not measured:
            self._log("This scan holds background points but no cell columns, so there is no "
                      "coverage to draw — the blanks above are still in the analysis.",
                      color="orange")
            return False

        target = set()
        for _pl in _plists:
            target |= _plr.point_list_cell_ids(_pl)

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
        # The denominator's SCOPE, said out loud when the round wrote more than one point list: "3/13
        # (23%)" means something different measured against one well's file and against the whole round.
        _over = (f" (the round's {len(_plists)} point-list files)" if len(_plists) > 1 else "")
        self._log(f"Loaded scan: {_os.path.basename(path)} — "
             f"{_n_done}/{_n_target} targets measured ({_pct:.0f}%){_over}.")
        return True

    def _feed_analysis_from_scan(self, path, census):
        """Merge a WHOLE-POPULATION scan export into the running Raman analysis, and say what
        happened to its background points — including when the answer is "there were none".

        Split out of `_apply_scan_from_path` so the retention rule is one readable block: the
        header census says how many blanks the instrument returned, the merge says how many
        reached `band_results`, and any gap between those two numbers is reported in red. A
        blank that is in the file and not in the analysis is the failure this whole path exists
        to prevent, so it is checked rather than assumed.

        The merge is SEEDED with the current `band_results`, exactly as the per-band loader is,
        so loading a scan adds to the analysis instead of replacing it — and so the cross-round
        refusal (a cell measured in two rounds) still fires where it should. A failure is logged,
        never raised: the coverage view is useful even when the merge is not.
        """
        import os as _os
        from raman.session import pointlist_results as _plr
        _n_hdr = len(census.blank_ids)
        try:
            _laser = float((self._cfg.get("maps") or [{}])[0].get("laser_nm", 532))
        except Exception:
            _laser = 532.0
        try:
            _res = _plr.merge_band_results([path], laser_nm=_laser,
                                           seed=self._state.get("band_results"))
        except Exception as _me:
            self._log(f"ERROR: this scan's spectra could NOT be added to the analysis ({_me})"
                      + (f" — including its {_n_hdr} background point(s), which are therefore "
                         f"not available for background subtraction." if _n_hdr else "."),
                      color="red")
            return
        self._set_band_results(_res)
        _ps = _res.point_spectra or {}
        _got = sum(1 for _k in _ps if _k[0] == "blank")
        _tot = sum(len(_s) for _k, _s in _ps.items() if _k[0] == "blank")
        if _got < _n_hdr:
            self._log(f"ERROR: this scan's header lists {_n_hdr} background point(s) but only "
                      f"{_got} reached the analysis. Do not treat this run as having a "
                      f"background reference.", color="red")
        # ALWAYS state the count, zero included. A scan with no background must not read like a
        # scan with background: that indistinguishability is the whole reason a bench session
        # was lost, and it costs one line to remove.
        self._log(f"Scan spectra added to the analysis: {_res.spectra.shape[0]} cells, "
                  f"{_n_hdr} blank (background) point(s) in this file"
                  f" — {_tot} blank spectra in the analysis so far."
                  + ("" if _tot else " Background subtraction will NOT be available."),
                  color=(None if _tot else "orange"))
        if _res.n_blank_remapped:
            self._log(f"[scan] {_res.n_blank_remapped} blank id(s) already used by an earlier "
                      f"round were re-keyed so this round's background is kept "
                      f"({_res.blank_id_remap}).", color="orange")
        try:
            _npz = _os.path.join(_os.path.dirname(path) or ".", "merged_per_cell_spectra.npz")
            _plr.write_merged_npz(_res, _npz)
            self._state["band_results_npz"] = _npz   # session re-hydrates from this
        except Exception as _we:
            self._log(f"[scan] spectra are in the analysis but the .npz sidecar could not be "
                      f"written ({_we}); they will not survive a reopen unless the session is "
                      f"saved.", color="orange")

    def _export_remaining(self):
        """Export Remaining Targets: the round's unmeasured points as one more coordinate file for WITec.

        Since 2026-10-20 it is named after the well's list it came from (``A1_point_list_remaining.csv``,
        ``A1_point_list_band_04_z+3.3_remaining.csv``) so lists of different wells cannot collide in the one
        shared folder, its dialog starts in For WITec, and — when saved there — what it was made from moves to
        For WITec\\Older first, so the full list cannot be handed to WITec again by mistake. Saved anywhere
        else, nothing moves. The rows are built before the dialog, so a refusal writes nothing."""
        from raman.app import dialogs
        import os as _os
        from datetime import datetime as _dt
        from raman.session import pointlist_results as _plr
        from raman.targeting import targeting_common as _tc
        from raman.targeting import witec_folder as _wf
        from raman.targeting.pointlist_export import written_point_lists as _wpl
        st = self._state
        st.update(witec_handoff=[])
        measured = st.get("measured_ids")
        # Every file the round wrote (see written_point_lists): a per-well round's remaining targets are
        # the unmeasured cells of ALL its wells, and a list built from one well's file would send the
        # operator back to the instrument with five wells silently missing.
        _plists = _wpl(st.get("point_list_path"))
        if not measured or not _plists:
            self._log("ERROR: load a scan file first.", color="red")
            return
        # Drop the already-measured cells via the canonical point-name parser (see
        # remaining_point_list_rows): the old inline `cell_{id}` regex never matched the
        # `c{id}_p{k}` names this app exports, so it dropped nothing and re-exported measured points.
        rows = [row for _pl in _plists for row in _plr.remaining_point_list_rows(_pl, measured)]
        base = _os.path.splitext(_os.path.basename(self._point_list_out_path()))[0]
        src, band, src_kind = _remaining_source(st, base)
        if src is None:
            src, band, src_kind = _source_from_content(st, base, _plists)
        folder = _wf.witec_folder_for(st.get("session_path"), st.get("bf_path"))
        path = dialogs.get_save_file(
            self, "Export remaining targets",
            start_dir=folder if folder and _os.path.isdir(folder) else self._sessions_dir(),
            name=f"{_os.path.splitext(src or base + '.csv')[0]}{_wf.REMAINING_SUFFIX}.csv",
            filt="CSV files (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        name = _os.path.basename(path)
        into = bool(folder) and (_os.path.normcase(_os.path.abspath(_os.path.dirname(path)))
                                 == _os.path.normcase(_os.path.abspath(folder)))
        # Written FIRST, beside its final name, and moved into place only once complete: a list that cannot be
        # written must not have sent the list it came from into Older (third verification round, 2026-10-20).
        _tmp = path + ".writing"
        try:
            with open(_tmp, "w", newline="") as fout:
                for row in rows:
                    fout.write(",".join(row) + "\n")
        except Exception as exc:
            _drop_partial(_tmp)
            self._log(f"ERROR exporting remaining: {exc}", color="red")
            return
        if into:
            try:
                # A grid's remaining list supersedes grids only; a cell list's, what it was made from (M3).
                handoff = _wf.retire_for(folder, name, kind="sensor" if src_kind == "sensor" else "remaining",
                                         base=base, band_idx=band, slide=_wf.is_slide_session(st), now=_dt.now())
            except OSError:
                _drop_partial(_tmp)
                self._log(f"{name} is open in another program, so the remaining list was not written. Close "
                          f"it and press Export Remaining Targets again.", color="red")
                return
        try:
            _wf.replace_retrying(_tmp, path)
        except OSError as exc:
            # Still refused: the list it came from goes back where it was, so nothing is left half-done — and
            # nothing is reported as moved.
            if into:
                _wf.put_back(handoff.moved)
            _drop_partial(_tmp)
            self._log(f"ERROR exporting remaining: {exc}", color="red")
            return
        if into:
            self._report_witec_handoff(handoff)     # only once the list is in place: what moved, stayed moved
        self._log(f"✓ Exported {len(rows)} remaining points → {name}"
                  + (f" (from the round's {len(_plists)} point-list files)"
                     if len(_plists) > 1 else ""))
        _tpl.check_remaining_recorded(self, [row[0] for row in rows])
        _record_exports(st, [_remaining_entry(st, src, src_kind, band, name, rows, base)])
        if into:
            st.update(witec_handoff=[path])
            self._log(_wf.status_line([path]), color="gray")
            _tc.reveal_in_file_manager(path)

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
        _acc = self._ask_about_cells_beyond_the_limit()
        self._show_loading("Computing focal bands …")
        try:
            ok, note = self._compute_band_plan(accuracy=_acc)
            self._lbl_fb_status.setText(note if ok else ("⚠ " + note))
            self._refresh_band_list()
            self._refresh_band_overlay()
            if self._chk_preview_pts.isChecked():   # re-scope preview to new bands
                self._update_sample_preview()
            # The export scope just changed (a band plan now exists, or was
            # cleared): re-render the export preview + button so it reflects
            # "select a band" instead of a stale whole-population plan.
            self._refresh_export_preview()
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
        """Refresh the Acquisition & Time Estimate group — the entry point the integration and
        accumulation boxes, Points/cell and the band list call.

        The group is DRAWN by :meth:`_refresh_export_preview` (via :meth:`_render_acq_estimate`) from the
        plan the preview itself renders, so refreshing the preview is refreshing the estimate: one plan,
        one number, shown in both places. The preview is refreshed from many more places than this (an
        exclusion, a blank, a landmark, Maximum cells per well), and an estimate drawn anywhere else
        would be left showing the previous plan's number beside the new one."""
        try:
            self._refresh_export_preview()
        except Exception:
            _logger.debug("time-estimate refresh skipped", exc_info=True)

    def _render_acq_estimate(self, prev=None, *, blocked=False):
        """Draw the Acquisition & Time Estimate group from :meth:`_planned_run` — the spectra the export
        will write. ``prev`` is the whole-population plan the export preview has just rendered (reused,
        not re-planned); ``blocked`` means the export cannot run at all, so there is no run to estimate.
        A no-op until the group is built."""
        if getattr(self, "_lbl_acq_total", None) is None:
            return
        try:
            from raman.core import acquisition_time as _at
            integ = float(self._integration_spin.value())
            accum = int(self._accum_spin.value())
            ppc = int(self._pts_per_cell_spin.value())
            self._tbl_acq_bands.setRowCount(0)
            self._tbl_acq_sens.setRowCount(0)
            if integ <= 0 or blocked:
                self._lbl_acq_total.setText(
                    "Enter integration time to estimate." if integ <= 0 else
                    "No estimate: the export is blocked. See Export WITec Coordinates for what to fix.")
                self._tbl_acq_bands.setVisible(False)
                self._lbl_acq_bands_note.setVisible(False)
                self._lbl_acq_sens_hdr.setVisible(False)
                self._tbl_acq_sens.setVisible(False)
                return
            tps = _at.time_per_spot_s(integ, accum)
            scope, n_cells, n_blanks, n_spectra, bands = self._planned_run(prev)
            if bands is not None:
                est = _at.estimate([(i, z, n) for i, z, n, _s in bands], ppc, integ, accum,
                                   spots_by_band={i: s for i, _z, _n, s in bands})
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
                self._tbl_acq_bands.setVisible(False)
                self._lbl_acq_bands_note.setText(
                    "“All cells in the well” is one run at one focus — choose “Only the selected focal band” "
                    "for the per-band breakdown." if self._state.get("band_plan") is not None
                    else "Compute Bands for the per-band breakdown.")
                self._lbl_acq_bands_note.setVisible(True)
            self._lbl_acq_total.setText(
                f"Whole sample ({scope}): {n_spectra} spectra × {tps:g} s → "
                f"{_at.format_duration(tps * n_spectra)}")
            # sensitivity table (always, once integration is set): the current row IS the plan above
            _sens = _at.planned_sensitivity(n_cells, n_blanks, n_spectra, ppc, [1, 2, 3, 5, 10],
                                            integ, accum)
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

    def _select_band(self, band_idx):
        """Highlight a band WITHOUT exporting — INSTANT: just restyle the row
        background and redraw the selected-edge contour. Does NOT rebuild the
        list or re-tint the fill overlay (both expensive and unchanged by a mere
        selection — the fill colours the bands, only the thin edge moves)."""
        self._state["selected_band"] = int(band_idx)
        self._apply_band_row_highlight()           # instant list highlight, no rebuild
        self._update_band_sel_edge()               # cheap edge redraw (~1 ms)
        try:                                       # scope changed -> refresh export preview
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

    def _handle_band_click(self, x_px, y_px):
        # Clicking a band region on the BF SELECTS that band (same as a list
        # row click); the single "Export WITec coordinates" button exports it.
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
        # Points/cell drives the sample-point preview (when shown), the
        # acquisition time estimate (always), and the export preview's
        # points/cell + total (so "what you see is what gets measured" holds).
        if self._chk_preview_pts.isChecked():
            self._update_sample_preview()
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()
        try:
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

    def _on_tol_changed(self, *_a):
        # Recompute; _compute_band_plan drops the per-band lifecycle state itself
        # when the band layout changes (which a tolerance change always does).
        self._on_compute_bands()

    def _on_load_band_result(self):
        from raman.app import dialogs
        _f = dialogs.get_open_file(
            self, "Load a band result file", filt="WITec export (*.csv *.txt)")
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
        # Row click SELECTS the band; the "Export WITec coordinates" button exports it.
        # In REVIEW mode the rows are a read-only snapshot (a finished round, or a reconstructed legacy
        # collection) whose indices do NOT correspond to the live recomputed band_plan — the live plan may
        # be renumbered by a z0 shift. Selecting `plan.bands[row]` there would bind the click to the WRONG
        # (scattered) band and mark the session dirty, so a read-only row must be inert.
        if self._band_review_active():
            return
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

    def _point_list_out_path(self):
        """Where the WITec point list is written: the path in the (hidden) Output CSV box when one is set;
        else beside the saved session (``<session>_point_list.csv``, the per-well default a reopened
        session already gets); else beside the bright-field image before the first save; else the old
        placeholder. Never a bare relative "output/…" path when either file is known, so a well's list
        cannot land in — and overwrite — whatever folder the app was started from."""
        import os as _os_p
        from raman.targeting.pointlist_export import default_point_list_path as _dplp
        typed = self._out_csv_edit.text().strip()
        if typed:
            return typed
        sess = _dplp(self._state.get("session_path"))
        if sess:
            return sess
        bf_path = self._state.get("bf_path")
        if bf_path:
            return _os_p.path.splitext(str(bf_path))[0] + "_point_list.csv"
        return self._out_csv_edit.placeholderText().strip()

    def _hand_to_witec(self, paths, *, kind, band_idx=None):
        """Copy the coordinate files an export just wrote into ``<experiment>\\For WITec`` — the one folder the
        operator hands to WITec (Herb, 2026-10-20) — moving the copies they supersede into For WITec\\Older
        first (``witec_folder``). Only for the DERIVED default path: a path typed or browsed in the Output CSV
        box keeps today's behaviour. Returns the copies (also kept in ``witec_handoff`` for the status line
        and the reveal); ``[]`` when nothing was copied. A copy that cannot be made never fails the export:
        the point list is written, and the orange line says where it is."""
        import os as _os
        from datetime import datetime as _dt
        from raman.targeting import witec_folder as _wf
        st = self._state
        if not paths or self._out_csv_edit.text().strip():
            return []
        folder = _wf.witec_folder_for(st.get("session_path"), st.get("bf_path"))
        if folder is None:
            return []
        base = _os.path.splitext(_os.path.basename(self._point_list_out_path()))[0]
        live = None
        if kind == "band":
            _plan = (st.get("band_plan") or {}).get("plan")
            live = ({int(b.index): f"{float(b.set_z_um):+.1f}" for b in _plan.bands}
                    if _plan is not None else None)
        try:
            handoff = _wf.copy_for_witec(paths, folder, kind=kind, base=base, band_idx=band_idx,
                                         slide=_wf.is_slide_session(st), live_band_z=live, now=_dt.now())
        except _wf.HandoffCopyError as exc:
            # A copy failed part-way (a full disk): no partial file carries a coordinate name, the old copies are
            # in Older, and some new ones may have landed — said file by file (third verification round).
            self._report_witec_handoff(_wf.Handoff([], exc.moved, exc.stuck))
            _landed = [_os.path.basename(c) for c in exc.copied]
            _missing = [_os.path.basename(str(p)) for p in paths if _os.path.basename(str(p)) not in _landed]
            self._log(f"The copy for WITec was not completed: {exc}. "
                      + (f"In For WITec now: {', '.join(_landed)}. " if _landed else "")
                      + f"Not copied: {', '.join(_missing)} — the coordinate file"
                      + ("s are" if len(paths) > 1 else " is") + f" in {_os.path.dirname(str(paths[0]))}.",
                      color="orange")
            return []
        except OSError as exc:
            # Raised before anything is copied, a same-named old copy could not be moved (open in WITec or Excel),
            # and the hand-off put everything back: every file this export supersedes that is still in For WITec
            # is the PREVIOUS export — the same-named ones and any it no longer writes — and WITec may be holding
            # exactly one of them (final review M5; second and third rounds). Each is named.
            _names = [_os.path.basename(str(p)) for p in paths]
            try:
                _stale = sorted(_wf.superseded_in(folder, _names, kind=kind, base=base, band_idx=band_idx,
                                                  slide=_wf.is_slide_session(st), live_band_z=live))
            except OSError:                       # the folder cannot even be listed: name what can be seen
                _stale = sorted(n for n in set(_names) if _os.path.isfile(_os.path.join(folder, n)))
            _one, _new = len(_stale) == 1, len(paths) == 1
            _it, _verb = ("it", "is") if _one else ("them", "are")
            _files = "file is" if _new else "files are"
            self._log(f"The copy for WITec was not made: {exc}. "
                      + (f"{', '.join(_stale)} in For WITec {_verb} still the PREVIOUS export — do not run {_it}. "
                         f"Close {_it} in WITec or Excel and export again; the new coordinate {_files} in "
                         if _stale else f"The coordinate {_files} in ")
                      + f"{_os.path.dirname(str(paths[0]))}.", color="orange")
            return []
        self._report_witec_handoff(handoff)
        st.update(witec_handoff=list(handoff.copied))
        return list(handoff.copied)

    def _report_witec_handoff(self, handoff):
        """Say what a hand-off moved into For WITec\\Older, and name in orange any superseded file that is
        open in another program and so is still in For WITec beside the new one."""
        import os as _os
        for src, _dst in handoff.moved:
            self._log(f"Moved {_os.path.basename(src)} to For WITec\\Older.", color="gray")
        for name in handoff.stuck:
            self._log(f"{name} is still in For WITec — it is open in another program. Close it and move it to "
                      f"For WITec\\Older yourself; it is superseded.", color="orange")

    def _on_browse_csv(self):
        from raman.app import dialogs
        path = dialogs.get_save_file(
            self, "Save point list CSV", filt="CSV files (*.csv)")
        if path:
            self._out_csv_edit.setText(path)
