"""targeting_segmentation.py — TargetingWindow.SegmentationMixin: Cell + nucleus segmentation (detection, re-segment, Cellpose, coverage readouts, manual mask/nucleus editing).

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

import contextlib

from raman.targeting.targeting_common import (
    _tgeo,
    _logger,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


#: How many segmentation runs this PROCESS has started. The crash that mattered only ever happened on
#: a second press, and the log could not tell a second run from a first — so the count is recorded.
_SEG_RUN_COUNT = 0

#: Smallest halo, in pixels, around a segmentation block — the overlap that lets a cell straddling two
#: blocks still be measured whole.
#:
#: ``segment_mosaic_iter`` keeps a cell only when its centroid falls in its block's CORE, and a cell
#: clipped in every block that sees it is dropped from the table with nothing but a log line. So the
#: halo has to clear the longest cell the segmenter can produce.
#:
#: RAISED FROM 128 TO 256 ON 2026-09-28, and **only because the niter lift made it necessary** — the
#: order matters, because "the halo is why large cells go missing" was measured and REFUTED first: at
#: cellpose's own niter 200 nothing reached the halo, and margins 128 / 256 / 512 gave 1340 / 1300 /
#: 1339 cells on the real well, which is no size-biased loss. Once
#: :data:`~raman.imaging.segment_mosaic.AUTO_DIAMETER_NITER` lets cells reach 524 px it becomes a real
#: cause: at block 1024 — what ``choose_block_size`` returns with 2-4 GiB free — margin 128 drops 11 of
#: 2061 cells, Feret median 323, while margin 256 drops 0 at every block size for both populations.
#:
#: These two constants are ONE change. Lifting the iteration count without this would trade a ceiling
#: for a silent, hardware-dependent loss that appears only on a busy GPU.
MIN_SEGMENTATION_MARGIN_PX = 256
#: The range of cell diameters (µm) a typed Cellpose diameter must fall in at the scale in force. Run #3
#: of 2026-10-01 segmented a 40x well at 14 px = 2.6 µm (0.1887 µm/px; 5.3 µm at the wrongly chosen 20x
#: scale) — smaller than any cell — and outlined fragments and the striped rim instead of the cells.
PLAUSIBLE_CELL_DIAMETER_UM = (6.0, 400.0)


def _seg_run_note(knobs, diam, W, H):
    """Write the "a segmentation is starting" breadcrumb, from the worker thread, before any heavy
    work. Records the run number and the OS thread, because both were the missing facts.

    The OS thread id is here because a POOLED thread reused across runs is what carried the stale
    pybind11 thread-state pointer behind "Fatal Python error: _PyThreadState_Attach". If a future
    crash log ever shows two runs sharing one thread id, the pool hardening has regressed.

    Never raises: a breadcrumb must not be the thing that breaks a run.
    """
    global _SEG_RUN_COUNT
    try:
        import threading
        from raman.core.crash_logging import crash_log_note
        _SEG_RUN_COUNT += 1
        crash_log_note(
            f"segmentation run #{_SEG_RUN_COUNT} starting: thread={threading.get_native_id()} "
            f"diameter={diam or 'auto'} flow={knobs.get('flow_threshold')} "
            f"cellprob={knobs.get('cellprob_threshold')} image={W}x{H}")
    except Exception:
        _logger.debug("could not write the segmentation start breadcrumb", exc_info=True)


#: What the operator reads beside "Apply to": which lever finds a well's missed cells. The diameter figures
#: are the 2026-09-17 blind scoring of the 18-well slide (notebook, "Circular PDMS wells on one slide");
#: the sensitivity figures are the same misses re-scored per knob (notebook 2026-09-21, "Find More Cells in
#: one chosen well").
SCOPE_TOOLTIP = (
    "Which wells Segment Cells, Find More Cells, Find Fewer Cells, Remove Debris and Restore Debris "
    "Exclusions act on. All wells: every well, as before. One well: only that well is segmented again, with "
    "the cell diameter and sensitivity in the boxes above — its cells are replaced, and every other well's "
    "cells are kept exactly as they are. Choosing a well puts the settings that made its cells into the "
    "boxes. You can also click a well's name in the Slide Wells panel.\n\n"
    "Missing cells? Try the cell diameter first. On the 18-well slide a 90 px diameter recovered 59% of the "
    "blind-verified missed cells whole (Cellpose's auto estimate: 9%); the sensitivity settings Find More "
    "Cells steps through recovered fewer, mostly in pieces (detection threshold -3 alone: 31%; shape "
    "tolerance 0.8 alone: 41%, with 3.5 times the debris).")


def chosen_well(win):
    """The well "Apply to" names, or ``None`` for All wells. Read with ``getattr``: the headless stand-ins
    for the window have no chooser, and anything that is not a well id counts as All wells."""
    combo = getattr(win, "_seg_scope_combo", None)
    try:
        well = combo.currentData() if combo is not None else None
    except Exception:
        return None
    return well if isinstance(well, str) and well else None


def _scope_record(win, well):
    """The record of the settings that made the cells in scope: the chosen well's own, when it was segmented
    again on its own, else the slide-wide record it inherited (``capture_split.well_seg_params``)."""
    from raman.session.capture_split import well_seg_params
    rec = win._state.get("seg_params") or {}
    return well_seg_params(rec, well) if well else rec


def cells_of_well(win, well):
    """The cells filed under ``well`` on this slide — the ones segmenting it again replaces."""
    from raman.session.capture_split import cells_in_well
    st = win._state
    return cells_in_well(st.get("mosaic_cells") or [], well, st.get("slide_regions"),
                         st.get("slide_region_wells"))


def _discarded_for_another_well(win, for_well):
    """True — and said — when a segmentation started for ``for_well`` lands after another well was opened."""
    active = win._state.get("active_well_id")
    if not (for_well and active and for_well != active):
        return False
    win._log(f"Discarded a segmentation computed for well {for_well} — well {active} is "
             f"open now. Re-run it on {active} if you still want it.", color="orange")
    _logger.warning("dropped stale segmentation: computed for %s, active is %s", for_well, active)
    return True


def _next_cell_id(state):
    """One past the highest cell id this slide has EVER used: the ids on screen, the measured ones, and the
    high-water mark a per-well re-segmentation records (``last_cell_id``), which remembers the ids of cells
    it replaced. So a new cell never takes an id an old record — an exclusion, a verdict, an audit row, a
    readout, a spectrum — still names."""
    ids = []
    for i in ([c.get("id") for c in (state.get("mosaic_cells") or [])]
              + list(state.get("measured_ids") or ())
              + [(state.get("seg_params") or {}).get("last_cell_id")]):
        try:
            ids.append(int(i))
        except (TypeError, ValueError):
            continue                     # no id, or an unreadable one: it names no cell
    return max(ids, default=0) + 1


def _link_run_cells(cells, nucleus_mask):
    """A Cellpose / cyto3 run's new cells linked to their own nuclei in ``nucleus_mask`` — the nucleus layer
    as it was at launch (``raman.imaging.nucleus_link``), in place, ON THE WORKER: on the UI thread that cost
    ~0.6 ms a cell, 4 s for a 6,422-cell slide (2026-10-02 review). Returns the very mask linked against, so
    the install can tell whether the layer has changed since (``_install_seeded_nuclei``); None when there was
    nothing to link or it failed — a failure costs the link, never the cells (the install then derives it)."""
    if nucleus_mask is None or not isinstance(cells, list) or not cells:
        return None
    try:
        from raman.imaging import nucleus_link as _nl
        _nl.link_nuclei(cells, nucleus_mask)
        return nucleus_mask
    except Exception:
        _logger.warning("the new cells' nucleus link was not derived on the worker", exc_info=True)
        return None


#: Segment Cells could not place the one well and put the operator's red circle there instead (Herb,
#: 2026-10-20). It is shown under the button as the reason this press did not segment.
HAND_CIRCLE_SEGMENT_SAID = ("Nucleus-seeded segmentation works inside the well, and the well could not be placed "
                            "automatically on this image, so a red circle was put on it for you to place. Drag "
                            "inside it to move it onto the well's wall, and drag the small square on its rim to "
                            "resize it — it stays a circle — then press Segment Cells again.")


def _fls_loaded(state):
    """True when at least one fluorescence colour has a plane loaded."""
    from raman.imaging import fl_slots as _fls
    return bool(_fls.loaded_cids((state or {}).get("fl") or {}))


class SegmentationMixin(_Base):
    def _ensure_blank_labels(self):
        """Return the label mask, reconstructing it from the cell outlines (and
        caching it) when the single-tiff segmentation left _state['labels']
        unset. Used by auto-pick + the place-blank cell-safety check.

        THE GUARD IS ``labels is None``, so this is a fill-an-empty-key path and NOT a repair path:
        a mask left over from a previous, differently-numbered segmentation is indistinguishable
        from a correctly-cached one and would be returned as-is. Every writer that RENUMBERS cells
        must therefore clear the key itself — see `_apply_segmentation_result`, and
        `test_resegment_invalidation.py` for the regression guard.

        Rasterizes EVERY cell in ``mosaic_cells``, including excluded ones: the mask records where
        cells physically are, and `_auto_pick_blanks` reads label 0 as background when choosing
        blank-reference pixels. Omitting an excluded cell would let a blank land on top of it."""
        labels = self._state.get("labels")
        if (labels is None and self._state.get("mosaic_cells")
                and self._state.get("bf_img") is not None):
            try:
                from raman.imaging.fl_channels import outlines_to_labels as _o2l
                labels = _o2l(self._state["mosaic_cells"],
                              self._state["bf_img"].shape[:2])
                self._state["labels"] = labels
            except Exception as _le:
                _logger.warning(f"[blanks] mask reconstruction failed: {_le}")
                labels = None
        return labels

    def _apply_segmentation_result(self, cells, for_well=None, seg_input=None):
        """Install a fresh segmentation result into state, invalidating everything keyed to the OLD
        cell numbering. ``seg_input`` is which image the run segmented, captured when it was launched
        (see :meth:`_record_segmentation_params`).

        Extracted from the ``_finish_ok`` closure inside ``_on_segment_mosaic`` so the invalidation
        set is a single testable unit — as a nested closure it could not be exercised without
        standing up the whole Qt window and running Cellpose.

        ``segment_mosaic_iter`` renumbers every cell ``i + 1``, so cell id 7 after a re-segmentation
        is a DIFFERENT physical cell from id 7 before it. Anything keyed on the old ids is therefore
        not merely stale but actively WRONG, and must be dropped here rather than left for a
        consumer to trip over.

        ``for_well`` is the well the run was STARTED for. If the active well has changed since — the
        operator switched wells while the segmentation was still running — the result is discarded.
        Measured 2026-07-27: without this, 77 of well A1's cells were written into A3, silently, and
        A3 would then be saved with them, exported for targeting and measured. Nothing downstream
        disagrees, because every consumer sees one consistent and wrong well.

        The segmentation runs on napari's ``thread_worker`` rather than through ``qt_worker`` with a
        ``group=``, so the swap's worker quiesce never reached it. This stamp holds regardless of how
        the well changed, including routes added later.
        """
        if _discarded_for_another_well(self, for_well):
            return
        self._state["mosaic_cells"] = cells
        # Record the settings alongside the cells they produced. Without this the next session cannot
        # tell what made them, and "find more cells" steps from Cellpose's defaults instead.
        self._record_segmentation_params(len(cells), seg_input)
        self._invalidate_sample_pts_cache()   # ids re-numbered → old points stale
        # The label MASK is keyed on cell id too, and is the one that bites hardest: consumers do
        # `labels[y, x] -> cid` (the Results BF click handler) and `labels == cid` (the BF overlays),
        # so a mask left over from the previous segmentation silently resolves the WRONG CELL rather
        # than failing. It cannot be repaired lazily either — `_ensure_blank_labels` rebuilds only
        # when the key is None, so a stale array is indistinguishable from a valid cached one and
        # would survive for the rest of the session and into the saved zip.
        #
        # Clearing (rather than rebuilding here) keeps this cheap: rasterizing every outline over a
        # gigapixel mosaic is expensive, and the lazy reconstruction already exists for consumers
        # that actually need the mask.
        self._state["labels"] = None
        # The record of exported coordinate files lists cells by id (export_record), so after the renumbering a
        # returned result would be matched to files that hold OTHER cells under these ids (2026-10-20).
        self._state.update(exported_cell_files=[])
        # Per-cell NUCLEUS STATUS is a {cell_id: "auto"|"relaxed"|"none"} map, so it is stale in the
        # same way — and it converts into something worse than a wrong highlight. `_on_exclude_no_
        # nucleus` excludes every cell whose status is "none", and an excluded cell's Raman is
        # dropped from every downstream viewer and statistic at the ingest choke-point, with an audit
        # row recording it as a legitimate no-nucleus exclusion. A stale map therefore removes the
        # WRONG cells from the dataset permanently, plausibly and auditably, with no error.
        #
        # It is also invisible at re-segmentation time: `_recompute_spatial_gates` reads the map, but
        # fresh cells carry no `excl_reason`, so nothing looks wrong until the operator later clicks
        # "Exclude cells with no nucleus". The nucleus MASK itself is a pixel mask and stays
        # spatially valid — only the id-keyed status has to be re-derived.
        self._state["nucleus_cell_status"] = None
        # A FOCAL-BAND PLAN is keyed on the old cells as well: it holds their records and ids ("cells",
        # "cell_ids", "band_cells"), so after the renumbering an Export of the still-selected band writes
        # the previous cells under ids that now name different ones. Measured on the Add Tiff File route
        # (A3's 21 cells written into slide_after_band_00_z+104.7.csv) and withdrawn there and on the
        # one-well path; withdrawn here the same way, and said — logged before the repaint, so the
        # operator is told even if the repaint fails.
        if self._state.get("band_plan") is not None:
            self._state["band_plan"] = None
            self._state["selected_band"] = None
            self._state.analysis.invalidate()          # the band field + fill belonged to that plan
            _msg = ("The cells were segmented again, so the focal bands computed over the previous "
                    "cells no longer name them — press Compute Bands again.")
            self._log(f"[bands] {_msg}", color="orange")
            try:
                self._lbl_fb_status.setText("⚠ " + _msg)
                self._refresh_band_list()                # -> the time estimate -> the export preview
                self._refresh_band_overlay()
            except Exception:
                _logger.debug("repainting the withdrawn focal bands failed", exc_info=True)
        # New cell IDs → manual excludes are gone, but the spatial gates
        # (include/exclude polygons) still apply; re-derive them.
        self._recompute_spatial_gates()
        self._show_mosaic_cells()
        self._refresh_readouts_indicator()   # new cells → readouts now stale
        # ...and the Remove Debris group's line, for the same reason as everything else invalidated here:
        # it is a statement about the LAST PRESS, and this run renumbers every cell from 1, so a sentence
        # like "6 of 18 object(s) are already excluded as debris" now names cells that no longer exist.
        # Measured in the real window on 2026-09-28 (scene T6).
        self._set_debris_reason(None)

    def _apply_one_well_result(self, well, cells, for_well=None, seg_input=None):
        """Install a segmentation of ONE well ("Apply to"): that well's cells replaced, nothing else touched.

        The cells filed under ``well`` — by the rule the export and Save Slide Wells use
        (``capture_split.cells_in_well``) — go, and the new ones come in with NEW ids
        (``capture_split.replace_well_cells`` from :func:`_next_cell_id`). Every other cell stays the very
        object it was: same id, outline, exclusion and verdict. So the invalidation of
        :meth:`_apply_segmentation_result` applies only to what the replaced ids carried:

        * their manual, debris and no-nucleus exclusions are WITHDRAWN with them — said, and written to the
          exclusion audit log, one row per cell and one for the well;
        * the label mask is keyed on every id, so it is cleared for the lazy rebuild, as after any run;
        * the replaced ids' nucleus status is dropped; every other well's is kept;
        * a focal-band plan is withdrawn: it was computed over the cells before, so it holds cells that are
          gone and none of the new ones (the withdrawal a change of Maximum cells per well makes);
        * the new cells carry no fluorescence readouts, so a gate targets none of them until Compute Per-Cell
          Readouts runs again: the log line says so when any cell had readouts, the readouts indicator counts
          them (``fl_slots.cells_missing_readout``: "Blue missing for N cells", never ✓), and the export's gate
          warning names how many and in which wells.

        The settings are recorded as THIS well's (``seg_params["per_well"]``). Discarded, and said, when the
        run belongs to a well swapped away from, or ``well`` is no longer one of the slide's wells.

        Returns the new cells' ids — the cell<->nucleus link after the run touches only them and what
        reaches into the well (:meth:`_install_seeded_nuclei`) — or None when the result was discarded.
        """
        from raman.imaging import debris_exclusion as _dbx
        from raman.session.capture_split import replace_well_cells
        if _discarded_for_another_well(self, for_well):
            return
        regions = self._state.get("slide_regions") or {}
        if well not in regions:
            self._log(f"Discarded the new segmentation of well {well}: it is no longer one of this slide's "
                      f"wells, so there is nowhere to put its cells. Choose the well again in the Slide Wells "
                      f"panel, then press Segment Cells.", color="orange")
            return
        first = _next_cell_id(self._state)
        merged, removed, added = replace_well_cells(
            self._state.get("mosaic_cells") or [], well, cells, regions,
            self._state.get("slide_region_wells"), first_id=first)
        last = first + len(added) - 1
        # Audited while the replaced cells still carry their reasons: one row per withdrawn decision.
        withdrawn = [c for c in removed if c.get("excluded")
                     and c.get("excl_reason") in ("manual", _dbx.REASON, "no_nucleus")]
        self._append_exclusion_logs(withdrawn, "withdrawn_well_resegmented")
        self._state["mosaic_cells"] = merged
        self._record_segmentation_params(len(added), seg_input, well=well, last_cell_id=last)
        self._invalidate_sample_pts_cache()
        self._state.segmentation.labels = None
        gone = {str(c.get("id")) for c in removed}
        status = self._state.get("nucleus_cell_status")
        if status:
            self._state.segmentation.nucleus_cell_status = {
                k: v for k, v in status.items() if str(k) not in gone}
        n = {r: sum(1 for c in withdrawn if c.get("excl_reason") == r)
             for r in ("manual", _dbx.REASON, "no_nucleus")}
        parts = [f"{k} {what}{'' if k == 1 else 's'}" for k, what in (
            (n["manual"], "manual exclusion"), (n[_dbx.REASON], "debris verdict"),
            (n["no_nucleus"], "no-nucleus exclusion")) if k]
        said = (f"Well {well} segmented again: {len(removed)} cell{'' if len(removed) == 1 else 's'} replaced "
                f"by {len(added)}" + (f" (new ids {first}–{last})" if added else "") + ".")
        if parts:
            said += (f" Its {', '.join(parts[:-1]) + ' and ' if len(parts) > 1 else ''}{parts[-1]} "
                     f"{'was' if len(withdrawn) == 1 else 'were'} withdrawn with them"
                     + (" — press Remove Debris again for this well." if n[_dbx.REASON] else "."))
        measured = set(self._state.get("measured_ids") or ())
        n_meas = sum(1 for c in removed if c.get("id") in measured)
        if n_meas:
            said += (f" {n_meas} of the replaced cells had Raman measured; those spectra now name no cell "
                     f"on screen.")
        if added and any(v is not None for c in removed + merged for v in (c.get("fl") or {}).values()):
            said += (" Its new cells have no fluorescence readouts, so a fluorescence gate targets none of "
                     "them — press Compute Per-Cell Readouts.")
        said += " Every other well's cells are unchanged."
        if self._state.get("band_plan") is not None:
            self._state.acquisition.band_plan = None
            self._state.analysis.selected_band = None
            self._state.analysis.invalidate()
            said += " The focal bands were computed over the cells before: press Compute Bands again."
            try:
                self._lbl_fb_status.setText(f"⚠ Well {well} was segmented again — press Compute Bands "
                                            f"again.")
                self._refresh_band_list()
                self._refresh_band_overlay()
            except Exception:
                _logger.debug("repainting the withdrawn focal bands failed", exc_info=True)
        self._append_region_log(
            f"well_resegmented {well} ({len(removed)} cells replaced by {len(added)}"
            + (f", new ids {first}-{last}" if added else "") + f"; {n['manual']} manual, "
            f"{n[_dbx.REASON]} debris and {n['no_nucleus']} no_nucleus exclusions dropped)", None)
        self._recompute_spatial_gates()      # the new cells answer to the wells and the polygons
        self._show_mosaic_cells()
        self._refresh_readouts_indicator()   # the new cells carry no readouts: "missing for N cells"
        self._log(said)
        return [int(c["id"]) for c in added]

    def _point_on_cell(self, x, y):
        """True if (x, y) full-res px falls inside any cell outline."""
        return _tgeo.point_on_cell(self._state.get("mosaic_cells") or [], x, y)

    def _pick_cell(self, x, y):
        return _tgeo.pick_cell(self._state.get("mosaic_cells") or [], x, y)

    def _segmentation_knobs(self):
        """The tuning knobs for this run, read from the panel on the GUI thread.

        Returned as explicit values rather than omitted-when-default: the run then records exactly
        what it used, which is what makes a segmentation reproducible after the settings are changed.
        The panel's defaults ARE Cellpose's, so an untouched panel segments exactly as before.
        """
        def _val(name, fallback):
            w = getattr(self, name, None)
            try:
                return float(w.value())
            except Exception:
                return fallback

        return {"flow_threshold": _val("_seg_flow_thr", 0.4),
                "cellprob_threshold": _val("_seg_prob_thr", 0.0)}

    def _log_seeded_info(self, info, where=""):
        """One nucleus-seeded pass, said: its threshold and counts, and — in orange — the three things that
        mean its cells should not be trusted as they stand (no nuclei at all; a nucleus cut that sits in
        the cytoplasm; many cell-sized areas with no nucleus, i.e. a stain that does not mark every
        nucleus)."""
        from raman.imaging import nucleus_seeded as _ns
        if info.get("no_nuclei_reason"):
            self._log(f"  {where}no cells: {info['no_nuclei_reason']}.", color="orange")
            return
        n_cells = int(info.get("n_cells", 0))
        self._log(f"  {where}{info.get('n_nuclei', 0)} nuclei (nucleus above "
                  f"{info.get('nucleus_above', 0):,.0f} counts; {info.get('n_split', 0)} touching pair(s) "
                  f"split along a dim seam; {info.get('n_on_wall', 0)} on the well wall left out) → "
                  f"{n_cells} cells; {info.get('n_without_nucleus', 0)} textured area(s) with no nucleus "
                  f"left out.")
        holes = info.get("holes") or {}
        n_gaps = int(holes.get("n_left_open", holes.get("n_open", 0)) or 0)
        if n_gaps:
            self._log(f"  {where}{n_gaps} gap(s) of glass between touching cells left open (not counted as "
                      f"cell).")
        n_flag = int(info.get("n_flagged", 0))
        if n_flag:
            self._log(f"  {where}{n_flag} cell(s) flagged in orange — the nucleus is not one ordinary nucleus "
                      f"(very large, irregular, saturated stain, an unclear core, or it fills its cell). They are "
                      f"kept; check them on the image.")
        ratio = info.get("nucleus_to_cell_area")
        if ratio is not None and ratio > _ns.MAX_NUCLEUS_TO_CELL:
            _ref = info.get("refined_nucleus_to_cell_area")
            self._log(f"  {where}the stain above the nucleus threshold covers {100 * ratio:.0f}% of each "
                      f"cell's area (typically under {100 * _ns.MAX_NUCLEUS_TO_CELL:.0f}%"
                      + (f"; the nuclei themselves {100 * _ref:.0f}%" if _ref is not None else "")
                      + "): the threshold may have landed in the cytoplasm, so the borders between touching "
                        "cells may follow cytoplasmic stain. Check the nuclei and the cell borders on the "
                        "image.", color="orange")
        n_bare = int(info.get("n_cell_sized_without_nucleus", 0))
        if n_cells and n_bare > 0.2 * n_cells:
            self._log(f"  {where}{n_bare} cell-sized area(s) have no nucleus in the chosen colour and were "
                      f"not segmented. If that stain does not mark every nucleus (EdU marks dividing cells "
                      f"only), choose Cellpose-SAM under Model.", color="orange")

    def _install_seeded_nuclei(self, nuclei_out, for_well=None, new_ids=None, one_well=None,
                               linked_against=None, ready=None):
        """Put a nucleus-seeded run's nuclei into the nucleus layer, AFTER its cells are installed, and
        re-derive each cell's nucleus status and the overlay through the same resync a nucleus edit uses.
        Only the boxes the run covered are replaced (one well under "Apply to"); elsewhere the layer is
        kept. Nothing happens for a result discarded for another well.

        The cell<->nucleus link (nucleus_link) after the run, without re-deriving what did not change —
        on the UI thread that cost ~0.6 ms a cell, 4 s for a 6,422-cell slide (2026-10-02 review):

        * another model (Cellpose): the worker already linked its cells against the nucleus layer as it
          was at launch (``linked_against``, the very array). Only if the layer has changed since are this
          run's cells (``new_ids``; every cell after a whole-slide run) re-derived here.
        * ``one_well`` (the "Apply to" well; ``new_ids`` its new cells): every other well's cells are the
          very objects they were, records included; only a cell of another well whose outline reaches into
          this well's box — the one place a nucleus can be shared across the replacement — is re-judged
          (:meth:`_relink_beside_well`).

        ``ready`` (``seg_finish.Ready``): what the run's worker already made from these nuclei — the merged
        layer, the link, the label image, the status, the overlay, the A–G points — each used only while what
        it was made from is still the session's (2026-10-22)."""
        import numpy as _np
        mask = (nuclei_out or {}).get("mask")
        active = self._state.get("active_well_id")
        if for_well and active and for_well != active:
            return                       # the cells were discarded for this, and that was said once
        if mask is None:
            live = self._state.get("nucleus_mask")
            if live is not linked_against:
                if live is None:         # the layer went while the run was out: no link to keep
                    _ids = None if new_ids is None else {int(i) for i in new_ids}
                    for c in self._state.get("mosaic_cells") or []:
                        if _ids is None or (c.get("id") is not None and int(c["id"]) in _ids):
                            c.pop("nucleus", None)
                else:
                    self._relink_nuclei(only_ids=new_ids)
            if one_well:
                self._relink_beside_well(one_well, new_ids)
            return
        boxes = nuclei_out.get("boxes")
        old = self._state.get("nucleus_mask")
        merged = bool(boxes and old is not None and _np.shape(old) == mask.shape)
        new = ready.layer_for(old) if ready is not None else None
        if new is None:
            from raman.targeting.seg_finish import merged_layer
            new = merged_layer(old, mask, boxes)
        # Through update(), i.e. the mapping's __setitem__: these are saved keys, so the write must reach
        # the dirty tracking exactly as a subscript would.
        self._state.update(nucleus_mask=new)
        # The cells this run just made carry no status yet; seeded as "auto" so the resync (which calls a
        # cell it has no status for "manual" once a map exists — an "Apply to" run keeps the map) records
        # the machine-found nucleus as found, and still writes "none" where no nucleus overlaps a cell.
        _st = self._state.get("nucleus_cell_status")
        if _st is not None:
            _known = {str(k) for k in _st}
            self._state.update(nucleus_cell_status={
                **_st, **{int(c["id"]): "auto" for c in (self._state.get("mosaic_cells") or [])
                          if c.get("id") is not None and str(c["id"]) not in _known}})
        # This run's cells keep the exact record of the seed that grew them. After one well merged into the
        # layer, only another well's cell reaching into its box is re-judged; otherwise the resync re-derives
        # every cell WITHOUT an exact record (nucleus_link) — after a whole-slide run, none.
        if one_well and merged:
            self._relink_beside_well(one_well, new_ids, keep_ids=new_ids)
            self._resync_after_nuc_edit(relink=False, ready=ready)
        else:
            self._resync_after_nuc_edit(ready=ready)
        _st = self._state.get("nucleus_cell_status") or {}
        _with = sum(1 for v in _st.values() if v != "none")
        self._log(f"Nuclei from the nuclear stain are in the nucleus layer: {_with} of {len(_st)} cells "
                  f"have one.")

    def _apply_nucleus_links(self, linked):
        """Install own-nucleus records a worker derived (``linked``: ``[{"id", "outline", "nucleus"?}]``,
        :func:`raman.imaging.nucleus_link.link_nuclei` run on a snapshot of the outlines taken at launch).
        A cell whose outline is no longer the very list the worker saw (redrawn meanwhile), or that is new,
        is re-derived here instead; a cell with no outline is left as it is."""
        live = {int(c["id"]): c for c in (self._state.get("mosaic_cells") or []) if c.get("id") is not None}
        seen, again = set(), []
        for snap in linked or ():
            cid = int(snap["id"])
            seen.add(cid)
            cell = live.get(cid)
            if cell is None or snap.get("outline") is None:
                continue
            if cell.get("outline") is not snap["outline"]:
                again.append(cid)
            elif isinstance(snap.get("nucleus"), dict):
                cell["nucleus"] = snap["nucleus"]
            else:
                cell.pop("nucleus", None)
        again += [cid for cid in live if cid not in seen]
        if again:
            # ...with every cell sharing a nucleus with them, judged against their outlines as they are now.
            self._relink_nuclei(only_ids=again, around=[])

    def _relink_beside_well(self, well, new_ids, keep_ids=None):
        """After ONE well was segmented again: re-judge the link of every OTHER cell whose outline reaches
        into that well's box, with every cell sharing a nucleus with it (``keep_ids``: cells whose exact
        record stays — a nucleus-seeded run's own). Normally none: wells are apart, so this costs a pass over
        the outlines' bounding boxes and nothing else."""
        import numpy as _np
        box = (self._state.get("slide_regions") or {}).get(well)
        if box is None or self._state.get("nucleus_mask") is None:
            return
        x0, y0, w, h = (float(v) for v in tuple(box)[:4])
        new = {int(i) for i in new_ids or ()}
        near = []
        for c in self._state.get("mosaic_cells") or []:
            if c.get("id") is None or int(c["id"]) in new or not c.get("outline"):
                continue
            try:
                p = _np.asarray(c["outline"], dtype=float)
                if (p[:, 0].max() >= x0 - 1 and p[:, 0].min() <= x0 + w + 1
                        and p[:, 1].max() >= y0 - 1 and p[:, 1].min() <= y0 + h + 1):
                    near.append(int(c["id"]))
            except (TypeError, ValueError, IndexError):
                continue
        if near:
            self._relink_nuclei(only_ids=near, around=[], keep_ids=keep_ids)

    def _relink_nuclei(self, only_ids=None, changed=None, around=None, keep_ids=None):
        """Keep every cell's own-nucleus record (``cell["nucleus"]``, :mod:`raman.imaging.nucleus_link`)
        current after the nucleus layer or the cells changed (Herb, 2026-10-02: keep nuclear data tied to
        the cell it belongs to).

        ``changed`` (bool, the frame): the pixels a nucleus edit changed — the cells holding one, and every
        cell holding part of a nucleus the edit touched (whose nucleus it is depends on all of them), are
        re-derived, so the exact seeded record of every other cell survives the edit. ``only_ids``: exactly
        these cells are re-derived (an outline redrawn, a whole new nucleus layer). ``around`` (outlines,
        possibly none): the region of ``only_ids``' outlines plus these (outlines an edit took away) — every
        cell holding part of a nucleus there is re-derived too. ``keep_ids``: never re-derived here (cells
        whose exact seeded record was just written). None of them: every cell without an exact seeded
        record. Without a nucleus layer nothing is done — the records are what the session stored. A failure
        costs the link its update, never the edit."""
        import numpy as _np
        nm = self._state.get("nucleus_mask")
        cells = self._state.get("mosaic_cells") or []
        if nm is None or not cells:
            return
        from raman.imaging import nucleus_link as _nl
        try:
            if changed is not None:
                only_ids = set(only_ids or ()) | _nl.touched_ids(cells, changed, nucleus_mask=nm)
            if around is not None:
                ids = {int(i) for i in only_ids or ()}
                outlines = list(around) + [c.get("outline") for c in cells
                                           if c.get("id") is not None and int(c["id"]) in ids]
                regions = [_nl.cell_raster({"outline": o}, _np.shape(nm)) for o in outlines]
                only_ids = ids | _nl.sharing_ids(cells, nm, regions)
            if keep_ids and only_ids is not None:
                only_ids = set(only_ids) - {int(i) for i in keep_ids}
            _nl.link_nuclei(cells, nm, only_ids=only_ids)
        except Exception:
            _logger.warning("the cell-nucleus link was not updated", exc_info=True)

    def _sync_seg_model_controls(self):
        """Show Cellpose's settings (diameter, cell size, shape tolerance, detection threshold, CLAHE,
        per-coverslip, Find More / Fewer) and "Segment on" only for a Cellpose model; for nucleus-seeded,
        the colour row reads "Nuclear stain:". Run at build and on every model change."""
        _mc = getattr(self, "_seg_model_combo", None)
        cellpose = _mc is None or _mc.currentData() in ("cpsam", "cyto3")
        for w in getattr(self, "_cellpose_only_widgets", None) or []:
            w.setVisible(cellpose)
        row = getattr(self, "_seg_input_row", None)
        if row is not None:
            row.setVisible(cellpose)
        lbl = getattr(self, "_lbl_seg_fl_channel", None)
        if lbl is not None:
            lbl.setText("Fluorescence channel:" if cellpose else "Nuclear stain:")
        _refresh = getattr(self, "_refresh_seg_fl_channel_combo", None)
        if callable(_refresh):
            _refresh()

    def _place_single_well_now(self):
        """Place the one round well of this image from its dark floor (well_detection.find_single_well),
        through the same applier Find Wells uses, and say so. True when a well is now placed. Synchronous:
        on a reduced overview it is about a second."""
        bf = self._state.get("bf_img")
        if bf is None:
            return False
        from raman.imaging import well_detection
        from raman.session import image_layout as _il
        from raman.targeting.targeting_slide_regions import one_well_facts
        notes, best = [], []
        try:
            ov = well_detection.overview_from_array(bf)
            well = well_detection.find_single_well(ov.image, stride=ov.stride, notes=notes, best=best)
        except Exception as exc:
            self._log(f"The well could not be found automatically: {exc}", color="orange")
            well = None
        if well is None:
            for one in one_well_facts(notes):
                self._log(one, color="orange")
            # Herb, 2026-10-20: a red circle for the operator to place — never over an outline already on the
            # image, which is theirs.
            if not getattr(self, "_slide_region_rows", None) and not _il.is_slide(self._state):
                self._put_hand_circle(best[0] if best else None,
                                      for_well=self._state.get("active_well_id"), plane=bf)
            return False
        self._log("No well was placed yet — placed this image's round well automatically (as Find Wells "
                  "does). Check that its circle sits on the wall; drag it if not.")
        self._apply_found_wells([self._well_record(well, ov.stride)],
                                for_well=self._state.get("active_well_id"), plane=bf,
                                notes=["Found the round well from its dark floor."])
        return bool(self._state.get("slide_regions"))

    def _on_segment_cells_pressed(self):
        """The Segment Cells button. Runs the segmentation; if no run started, the reason the app logged
        is ALSO shown in red under the button — the status box is often scrolled out of sight, and a press
        that does nothing visible reads as a hang (Herb, 2026-10-02: "nothing appears to happen")."""
        box = getattr(self, "_status_box", None)
        before = box.toPlainText() if box is not None else ""
        launched = getattr(self, "_seg_launches", 0)
        lbl = getattr(self, "_lbl_seg_reason", None)
        if lbl is not None:
            lbl.setVisible(False)
        self._on_segment_mosaic()
        if getattr(self, "_seg_launches", 0) != launched or lbl is None:
            return
        after = box.toPlainText() if box is not None else ""
        added = after[len(before):] if after.startswith(before) else after
        lines = [ln.strip() for ln in added.splitlines() if ln.strip()]
        lbl.setText("Segmentation did not start: " + (lines[-1] if lines else
                    "no reason was given — check the status box below."))
        lbl.setVisible(True)

    def _sensitivity_steps_do_not_apply(self):
        """True (and says so) when the model is nucleus-seeded: Find More / Find Fewer Cells step
        Cellpose's two thresholds, and nucleus-seeded has neither — it finds one cell per nucleus."""
        _combo = getattr(self, "_seg_model_combo", None)
        if _combo is None or _combo.currentData() != "nucleus_seeded":
            return False
        self._log("Find More / Find Fewer Cells step Cellpose's thresholds; nucleus-seeded segmentation "
                  "has none to step — it makes one cell per nucleus. Choose Cellpose-SAM under Model to "
                  "use them.", color="orange")
        return True

    def _on_find_more_cells(self):
        """Step the detector one rung more sensitive and segment again.

        One press = one defined step + a re-run, because the button says "find more cells" and setting
        two numbers without re-running would not have found anything. Every guard on the ordinary
        Segment Cells path still applies — the committed-rounds hard lock and the re-segmentation
        confirm both live in :meth:`_on_segment_mosaic`, which this calls rather than reimplements.
        """
        from raman.imaging.segment_mosaic import next_sensitivity_step
        if self._segmentation_in_flight():
            self._log("A segmentation is already running — wait for it to finish before asking for "
                      "more cells.", color="orange")
            return
        if self._sensitivity_steps_do_not_apply():
            return
        # Step from what produced the cells ON SCREEN, not from whatever the widgets happen to show.
        # MEASURED 2026-07-27: a saved well held 9941 cells made at flow 0.8 / cellprob -3.0, the
        # manifest stored neither number, so reopening it left the knobs at Cellpose's defaults. This
        # button then stepped to rung 1 (0.5 / -1.0) — LESS sensitive than what made those cells —
        # re-segmented, and replaced 9941 with 6059. "Find more" delivered fewer.
        # With a well chosen under "Apply to", all of it is about THAT well: its record, its cells.
        well = chosen_well(self)
        knobs = self._segmentation_baseline()
        before = len(cells_of_well(self, well) if well else (self._state.get("mosaic_cells") or []))
        nxt = next_sensitivity_step(knobs["flow_threshold"], knobs["cellprob_threshold"])
        if nxt is None:
            from raman.imaging.segment_mosaic import LADDER_EXHAUSTED_HINT
            self._log(LADDER_EXHAUSTED_HINT, color="orange")
            self._refresh_sensitivity_label()
            return
        _idx, step = nxt
        # The guarantee, independent of where the baseline came from: a pass that could only find
        # fewer cells than are already on screen must not run at all. This holds even for a legacy
        # session that carries no record, and even if restoring the parameters ever regresses.
        if before and (step["cellprob_threshold"] > knobs["cellprob_threshold"]
                       or step["flow_threshold"] < knobs["flow_threshold"]):
            self._log(f"Refusing to re-segment: the {before} cells "
                      f"{f'in well {well}' if well else 'on screen'} were found at a MORE "
                      f"sensitive setting (shape tolerance {knobs['flow_threshold']}, detection "
                      f"{knobs['cellprob_threshold']}) than this would use. Running it would find "
                      f"fewer cells, not more.", color="orange")
            return
        self._seg_flow_thr.setValue(float(step["flow_threshold"]))
        self._seg_prob_thr.setValue(float(step["cellprob_threshold"]))
        self._refresh_sensitivity_label()
        self._log(f"Segmenting {f'well {well} ' if well else ''}again, {step['label']}"
                  + (f" (was {before} cells)." if before else ".")
                  + (" If its cells are missed whole rather than in pieces, the cell diameter is the "
                     "better lever — see the tooltip on “Apply to”." if well else ""), color="gray")
        self._run_step_or_restore(knobs)

    def _on_find_fewer_cells(self):
        """Step the detector one rung LESS sensitive and segment again — the mirror of the button
        above.

        Overshooting is easy, because the ladder's rungs do not cost the same: past the measured
        cliff a single press roughly quintuples the fraction of sub-100 px objects. Undoing it should
        cost one press too, not a trip back to two numbers the operator would have to look up.

        Deliberately NOT subject to the never-find-fewer refusal in :meth:`_on_find_more_cells`.
        Finding fewer cells is this button's entire purpose; the refusal exists to stop a button
        labelled "more" from delivering less, and applying it here would disable the undo.
        """
        from raman.imaging.segment_mosaic import prev_sensitivity_step
        if self._segmentation_in_flight():
            self._log("A segmentation is already running — wait for it to finish before stepping "
                      "back.", color="orange")
            return
        if self._sensitivity_steps_do_not_apply():
            return
        # Same baseline as the forward walk: step down from what produced the cells on screen, not
        # from whatever the widgets happen to show after a well was reopened.
        knobs = self._segmentation_baseline()
        prev = prev_sensitivity_step(knobs["flow_threshold"], knobs["cellprob_threshold"])
        if prev is None:
            self._log("Already at Cellpose's own default sensitivity — there is no less sensitive "
                      "rung below it. If too much is still being detected, exclude regions or set "
                      "the cell diameter by hand.", color="orange")
            self._refresh_sensitivity_label()
            return
        _idx, step = prev
        well = chosen_well(self)             # "Apply to": the baseline above was this well's record
        before = len(cells_of_well(self, well) if well else (self._state.get("mosaic_cells") or []))
        self._seg_flow_thr.setValue(float(step["flow_threshold"]))
        self._seg_prob_thr.setValue(float(step["cellprob_threshold"]))
        self._refresh_sensitivity_label()
        self._log(f"Segmenting {f'well {well} ' if well else ''}again, one rung back — {step['label']}"
                  + (f" (was {before} cells)." if before else "."), color="gray")
        self._run_step_or_restore(knobs)

    def _run_step_or_restore(self, knobs):
        """Segment at the rung just written; if Segment Cells refused and no run started (a refused cell
        size, a missing input…), put the knobs back to ``knobs`` so the next press steps from the rung
        that made the cells on screen, not from one that never ran (review 2026-10-02)."""
        launched = getattr(self, "_seg_launches", 0)
        self._on_segment_mosaic()
        if getattr(self, "_seg_launches", 0) == launched:
            self._seg_flow_thr.setValue(float(knobs["flow_threshold"]))
            self._seg_prob_thr.setValue(float(knobs["cellprob_threshold"]))
            self._refresh_sensitivity_label()

    def _segmentation_baseline(self):
        """The settings to measure "more sensitive" AGAINST: those that produced the cells currently
        on screen, falling back to the widgets.

        The widgets are not authoritative. They are reset to Cellpose's defaults whenever a well is
        opened, while the cells drawn over the image may have come from a far more sensitive run in an
        earlier session — so trusting them makes "find more cells" walk backwards and destroy the
        better result. ``seg_params`` is written when a segmentation completes and restored from the
        manifest, so it survives the round trip that the widgets do not.

        Falls back to the widgets when there is no record (a fresh well, or a session saved before
        these were persisted) and when there are no cells to protect — in both cases there is nothing
        the record could tell us that the widgets do not.

        With a well chosen under "Apply to" the record is THAT well's: its own, once it was segmented on its
        own, else the slide-wide one it inherited. A well pressed twice steps from its own last run, and a
        well never re-run steps from what made its cells — not from another well's settings.
        """
        knobs = self._segmentation_knobs()
        rec = _scope_record(self, chosen_well(self))
        if not (self._state.get("mosaic_cells") or []):
            return knobs
        try:
            flow = float(rec["flow_threshold"])
            prob = float(rec["cellprob_threshold"])
        except (KeyError, TypeError, ValueError):
            return knobs
        # Whichever is MORE sensitive wins: an operator who hand-raised the knobs above the recorded
        # run means it, and the record must not drag them back down.
        return {"flow_threshold": max(flow, knobs["flow_threshold"]),
                "cellprob_threshold": min(prob, knobs["cellprob_threshold"])}

    def _record_segmentation_params(self, n_cells, seg_input=None, well=None, last_cell_id=None):
        """Remember what produced this cell set, so a later session can step forward from it.

        ``well`` names the ONE well a run segmented ("Apply to"). The record is then that well's own, under
        ``per_well``, beside the slide-wide record the other wells' cells were made with, which stays as it
        was; and ``last_cell_id`` (the highest cell id issued) is kept with it, so no later cell reuses the id
        of one this run replaced. Two wells can now have been made with different settings, and each has to
        be able to say which. Without ``well`` the run made every cell, so its record replaces the lot.

        ``seg_input`` (from the launch) adds WHICH image Cellpose saw: ``input`` ("bf" | "fl" | "both") and,
        for fluorescence, ``fl_cid``, ``fl_name``, ``fl_offset`` and ``fl_rot``. That is part of the method as
        much as the knobs are: the manifest and the slide / coverslip bundles copy only this record, and a cell
        set cut from a fluorescence stain is biased toward the cells that stain marks, so without it a reopened
        well could not say whether its cells came from bright field, Blue or Green, or at what offset. Absent
        (a caller that does not know) records the knobs alone, as before."""
        knobs = self._segmentation_knobs()
        _combo = getattr(self, "_seg_model_combo", None)
        _model = _combo.currentData() if _combo is not None else "cpsam"
        rec = {
            "flow_threshold": float(knobs["flow_threshold"]),
            "cellprob_threshold": float(knobs["cellprob_threshold"]),
            "diameter_px": float(self._seg_mosaic_diam.value()),
            "model": _model if isinstance(_model, str) else "cpsam",  # cpsam | cyto3 — segmentation provenance
            "n_cells": int(n_cells),
        }
        # Fresh lists: the record is saved state and must not alias the launch's capture.
        rec.update({k: (list(v) if isinstance(v, (list, tuple)) else v) for k, v in (seg_input or {}).items()})
        if rec.get("model") == "nucleus_seeded":     # what actually RAN (seg_input), not the combo now
            # Which version of the method: 2 (2026-10-02) changed the nucleus contour, the borders between
            # touching cells and the glass gaps, so cells and nucleus labels from 1 and 2 are not alike.
            from raman.imaging.nucleus_seeded import VERSION as _seeded_version
            rec["version"] = int(_seeded_version)
        else:
            rec.pop("version", None)
        if well is not None:
            whole = dict(self._state.get("seg_params") or {})
            whole["per_well"] = {**(whole.get("per_well") or {}), str(well): rec}
            if last_cell_id is not None:
                whole["last_cell_id"] = int(last_cell_id)
            rec = whole
        self._state["seg_params"] = rec

    def _refresh_sensitivity_label(self):
        """Say which rung is in use, or 'custom' once the knobs no longer match one.

        Showing a rung the settings have drifted from would be worse than showing nothing — it is the
        label an operator would read back when writing up what they did.
        """
        from raman.imaging.segment_mosaic import SENSITIVITY_STEPS, next_sensitivity_step
        lbl = getattr(self, "_lbl_sensitivity", None)
        if lbl is None:
            return
        knobs = self._segmentation_knobs()
        match = next((s for s in SENSITIVITY_STEPS
                      if s["flow_threshold"] == knobs["flow_threshold"]
                      and s["cellprob_threshold"] == knobs["cellprob_threshold"]), None)
        if match is None:
            lbl.setText("Sensitivity: custom (set by hand)")
        else:
            lbl.setText(f"Sensitivity: {match['label']}")
        at_top = next_sensitivity_step(knobs["flow_threshold"], knobs["cellprob_threshold"]) is None
        btn = getattr(self, "_btn_find_more_cells", None)
        if btn is not None:
            # A greyed-out button with no explanation is the state the operator hit and could not
            # interpret. It stays disabled — pressing it genuinely could not do anything, and a button
            # that runs a 45-second segmentation to change nothing is worse — but it now SAYS why, on
            # itself and in its tooltip, and names the lever that is left.
            from raman.imaging.segment_mosaic import LADDER_EXHAUSTED_HINT
            btn.setEnabled(not at_top)
            btn.setToolTip(LADDER_EXHAUSTED_HINT if at_top else
                           "Step the detector one rung more sensitive and segment again.")
            back = getattr(self, "_btn_find_fewer_cells", None)
            if back is not None:
                from raman.imaging.segment_mosaic import prev_sensitivity_step
                at_bottom = prev_sensitivity_step(knobs["flow_threshold"],
                                                  knobs["cellprob_threshold"]) is None
                back.setEnabled(not at_bottom)
                back.setToolTip("Already at Cellpose's own default — there is nothing less "
                                "sensitive to step back to." if at_bottom else
                                "Step the detector one rung LESS sensitive and segment again.")
            if at_top:
                # Visible without hovering: a disabled control the operator cannot interpret is what
                # sent them to ask why the button had stopped working.
                lbl.setText(lbl.text() + " — this is the maximum; see the button's tooltip")

    # --- "Apply to": one well, or every well -----------------------------------------------------------
    def _sync_seg_scope_combo(self):
        """List "Apply to": All wells, then each well named on the slide (``slide_regions``), in order.

        Runs on every change to the wells (``_refresh_slide_regions_summary``). A choice stands while its
        well does. A well that stops being one — un-named, renamed or removed — takes the choice back to All
        wells, and that is SAID, because the next press of Find More Cells then acts on every well. The row
        is hidden on an image with no wells, where there is nothing to choose between.
        """
        combo = getattr(self, "_seg_scope_combo", None)
        if combo is None:
            return
        wells = sorted((self._state or {}).get("slide_regions") or {})
        chosen = chosen_well(self)
        if [combo.itemData(i) for i in range(combo.count())] != ["", *wells]:
            combo.blockSignals(True)          # re-listing is not the operator choosing
            try:
                combo.clear()
                combo.addItem("All wells", "")
                for well in wells:
                    combo.addItem(f"Well {well}", well)
                combo.setCurrentIndex(combo.findData(chosen) if chosen in wells else 0)
            finally:
                combo.blockSignals(False)
            if chosen and chosen not in wells:
                self._log(f"“Apply to” named well {chosen}, which is no longer one of this slide's wells, so "
                          f"it is back to All wells: Segment Cells, Find More Cells, Find Fewer Cells and "
                          f"Remove Debris now act on every well.", color="orange")
                self._show_seg_record(_scope_record(self, None))
        row = getattr(self, "_seg_scope_row", None)
        if row is not None:
            row.setVisible(bool(wells))

    def _on_seg_scope_chosen(self, *_a):
        """The operator chose under "Apply to": put the settings that made THAT choice's cells into the boxes.

        So the boxes describe the well about to be segmented, and Find More Cells steps from what they show:
        a well segmented on its own shows its own record, any other well the slide-wide one. With nothing
        recorded yet the boxes are left as they are."""
        well = chosen_well(self)
        shown = self._show_seg_record(_scope_record(self, well))
        if well:
            n = len(cells_of_well(self, well))
            self._log(f"Apply to: well {well} ({n} cell{'' if n == 1 else 's'}). Segment Cells, Find More "
                      f"Cells, Find Fewer Cells and Remove Debris now act on this well only; every other well "
                      f"is kept as it is." + (f" The boxes show what made its cells: {shown}." if shown else ""))
        else:
            self._log("Apply to: all wells. Segment Cells, Find More Cells, Find Fewer Cells and Remove Debris "
                      "act on every well." + (f" The boxes show the slide's settings: {shown}." if shown else ""))

    def _choose_seg_scope(self, well):
        """Choose ``well`` under "Apply to" — what a click on its name in the Slide Wells panel does. Refused
        with the next step when the well is not one of the slide's, or while a segmentation runs."""
        combo = getattr(self, "_seg_scope_combo", None)
        idx = combo.findData(well) if (combo is not None and well) else -1
        if idx < 0:
            self._log("That outline has no well chosen yet, so it cannot be segmented on its own. Choose its "
                      "well in its row first.", color="orange")
            return
        if not combo.isEnabled():
            self._log("A segmentation is running — choose the well again when it has finished.",
                      color="orange")
            return
        combo.setCurrentIndex(idx)            # the choice's own handler fills the boxes and says so

    def _show_seg_record(self, rec):
        """Put a segmentation record's settings into the boxes, signals blocked (this restates a record; it
        is not the operator choosing a diameter), and return them in words — ``""`` when there is none."""
        try:
            flow, prob = float(rec["flow_threshold"]), float(rec["cellprob_threshold"])
        except (KeyError, TypeError, ValueError):
            return ""
        try:
            diam = int(round(float(rec.get("diameter_px"))))
        except (TypeError, ValueError):
            diam = None
        for widget, value in ((self._seg_flow_thr, flow), (self._seg_prob_thr, prob),
                              (self._seg_mosaic_diam, diam)):
            if value is None:
                continue
            widget.blockSignals(True)
            try:
                widget.setValue(value)
            finally:
                widget.blockSignals(False)
        self._sync_um_diam_from_px()
        self._refresh_sensitivity_label()
        size = "cell diameter unrecorded" if diam is None else (
            f"cell diameter {diam} px" if diam else "cell diameter auto")
        return f"{size}, shape tolerance {flow:.2f}, detection threshold {prob:.2f}"

    def _default_cell_diam_px(self):
        # Fallback until cellpose has measured real cells (e.g. Load-CSV
        # path before any Run): assume a ~15 µm cell.
        # Through the scale IN FORCE, for the reason spelled out at _seg_pixel_size_um: converting a
        # physical cell size at the hidden widget's placeholder made a 15 µm cell 41 px where the fit
        # says 10 px.
        px = self._seg_pixel_size_um()
        return 15.0 / (px if px > 0 else 0.5)

    # --- Cell-diameter: physical (µm) ⇄ pixels ---------------------------------------------------
    # The operator sizes cells in µm (what they know); segmentation needs pixels. µm is the anchor and
    # the pixel spinbox — the value Cellpose actually receives — is derived from it through the pixel
    # size. Every setter blocks the OTHER widget's signal so the two updates never ping-pong. 0 in
    # either means "auto" (let Cellpose estimate), and 0 maps to 0 so auto is preserved both ways.
    # A well slide's measured default is a physical size too (_apply_well_slide_seg_defaults), so it
    # follows the same rule.
    def _seg_pixel_size_um(self):
        """The µm/px this µm↔px conversion uses: the scale IN FORCE, else the pixel-size widget.

        ``image_scale.measurement_scale`` — the landmark fit, else the image's own scale — exactly as the
        drawn scale bar and ``_offer_well_slide_diameter`` already do. It read the hidden pixel-size
        WIDGET until 2026-09-23, and the widget is the one number in this window that no measurement ever
        writes: it ships at ``PIXEL_SIZE_DEFAULT_UM`` = 0.363 and only the objective/metadata loaders
        push it. MEASURED in the real window with a 1.3700 µm/px fit standing: typing 20 µm gave 26 px,
        so Cellpose was asked for 35.6 µm cells while the panel displayed "20 µm" and "26 px" together as
        though they agreed — a 1.81x error in the size that decides which objects are found at all, on a
        screen where the areas, the debris cutoff and the scale bar were all using the fit (review
        finding, 2026-09-23).

        The widget stays as the FALLBACK, for a window with no scale from any source: the conversion has
        to produce something rather than divide by zero, and 0.363 is at least a number the operator can
        see and change. Already-recorded segmentations do not move — ``seg_params`` stores
        ``diameter_px``, which is what Cellpose received and what ``_restore_seg_params`` puts back.

        What this deliberately does NOT do is re-derive the DISPLAYED pair the moment a fit arrives. The
        widget's own ``valueChanged`` already re-derives it whenever the image's scale changes (every
        image-scale writer pushes the widget), and re-deriving it on a fit change as well would fire
        during a session restore — where ``_restore_seg_params`` runs BEFORE the scale is put back — and
        overwrite the recorded diameter of a segmentation that has already happened. So a bare fit change
        leaves the pair as it stands and the operator's next edit of either field converts correctly."""
        from raman.imaging.image_scale import measurement_scale
        # getattr, because this conversion is also exercised over a bare stand-in that has no state at
        # all; measurement_scale(None) is (None, None), which falls through to the widget below.
        upp = measurement_scale(getattr(self, "_state", None))[0]
        if upp:
            return float(upp)
        spin = getattr(self, "_pxsz_spin", None)
        return spin.value() if spin is not None else 0.0

    def _sync_px_diam_from_um(self):
        """Physical cell size → pixel diameter (the value segmentation reads)."""
        px = self._seg_pixel_size_um()
        um = self._seg_mosaic_diam_um.value()
        dpx = int(round(um / px)) if (um > 0 and px > 0) else 0
        self._seg_mosaic_diam.blockSignals(True)
        self._seg_mosaic_diam.setValue(dpx)
        self._seg_mosaic_diam.blockSignals(False)

    def _sync_um_diam_from_px(self):
        """The reverse — keep the µm readout consistent when the operator edits pixels directly."""
        px = self._seg_pixel_size_um()
        dpx = self._seg_mosaic_diam.value()
        um = float(dpx) * px if (dpx > 0 and px > 0) else 0.0
        self._seg_mosaic_diam_um.blockSignals(True)
        self._seg_mosaic_diam_um.setValue(um)
        self._seg_mosaic_diam_um.blockSignals(False)

    def _on_seg_diam_um_changed(self, *_a):
        self._diameter_chosen_by_operator()
        self._sync_px_diam_from_um()

    def _on_seg_diam_px_changed(self, *_a):
        self._diameter_chosen_by_operator()
        self._sync_um_diam_from_px()

    def _diameter_chosen_by_operator(self):
        """A change that reached the diameter's own handlers — the operator typing either field, or a
        model's reset to its defaults — makes the cell diameter the operator's.

        So a well-slide default still owed to this image is settled and never paid over their choice,
        a deliberate auto included (``_pay_owed_well_slide_diameter``), and the diameter is no longer
        the app's to take back on a new image (``_return_well_slide_diameter_to_auto``). Every
        programmatic write blocks these handlers except the default's own, which marks itself again
        right after (``_offer_well_slide_diameter``).
        """
        st = getattr(self, "_state", None)       # the diameter pair is built before a state exists
        if st is not None and st.get("_well_slide_diameter_owed"):
            self._state["_well_slide_diameter_owed"] = None
        self._seg_diam_is_well_default = False

    def _return_well_slide_diameter_to_auto(self):
        """A new image: a cell diameter the APP set as a well slide's default goes back to auto (0).

        That default is a cell size converted at the OLD image's scale, and the new image has not been
        offered its own. Left standing, the new bright field's pixel-size push re-derived it through
        whatever that push held — on a slide with no scale, the 0.363 µm/px placeholder: measured in the
        running app, 83.8 µm became 231 px, 2.5x the validated cell, with no scale in force, nothing in
        the log and a µm field that read as measured. A diameter the operator chose is theirs and
        carries. Signals blocked: the app taking its own value back is not the operator choosing auto.
        """
        if not getattr(self, "_seg_diam_is_well_default", False):
            return
        self._seg_diam_is_well_default = False
        spin = getattr(self, "_seg_mosaic_diam", None)
        was = spin.value() if spin is not None else 0
        for widget in (spin, getattr(self, "_seg_mosaic_diam_um", None)):
            if widget is None:
                continue
            widget.blockSignals(True)
            try:
                widget.setValue(0)
            finally:
                widget.blockSignals(False)
        self._log(f"  Cell diameter back to auto (0): the {was} px the app set was the well-slide "
                  f"default converted at the previous image's pixel size.")

    def _on_pixel_size_changed_for_diam(self, *_a):
        """A new pixel size (objective picked / metadata read / well diameter entered / a pixel-size
        edit) keeps the PHYSICAL cell size fixed and re-derives the pixel diameter, so a diameter chosen
        in µm stays correct across objectives — the well slide's measured default included, which is a
        physical size (84 µm) and not the 90 px it was once held at: held in pixels, a default offered at
        the objective's 0.755 µm/px became a different cell the moment the wells' scale arrived."""
        um = getattr(self, "_seg_mosaic_diam_um", None)
        if um is not None and um.value() > 0:
            self._sync_px_diam_from_um()

    def _apply_well_slide_seg_defaults(self):
        """On a slide of circular wells, offer the MEASURED segmentation defaults — once per image.

        Two defaults (spec §3.2). "Segment each well separately" is ticked, because the whole-slide
        pass neither uses the per-well crops the diameter was validated on nor drops a detection
        outside a well's circle. And the cell diameter starts at the measured cell size — only if it is
        still 0 (auto), so a diameter the operator entered is never overwritten
        (:meth:`_offer_well_slide_diameter`). With no scale in force that diameter is OWED, and paid
        by a later call once there is one (:meth:`_pay_owed_well_slide_diameter`).

        ONCE per image, because the panel refresh that calls this runs on every box drag: pushing
        either back at an operator who deliberately undid it would be the same defect as Find More
        Cells stepping backwards. The one-shot is a routed state key that a new bright field and the
        well reset both clear, so a second slide opened in the same run is offered them again.

        NEVER over a recorded segmentation. ``seg_params`` records the settings that made the cells
        on screen, and a session open puts them back into the widgets (_restore_seg_params) just
        before the region restore refreshes this panel. Overriding them there would make the widgets
        misreport the method, and the next Segment or Find More Cells run would use settings that
        made none of these cells.
        """
        if not (self._state.get("slide_region_wells") or {}):
            return                                   # coverslips: the 90 px was measured on 6 mm wells
        if self._state.get("seg_params") is not None:
            return                                   # a recorded segmentation: its settings stand
        spin = getattr(self, "_seg_mosaic_diam", None)
        if spin is None:
            return
        if self._state.get("_well_slide_defaults_offered"):
            self._pay_owed_well_slide_diameter(spin)     # offered already: only a debt is still paid
            return
        self._state["_well_slide_defaults_offered"] = True   # routed: cleared with every new image
        said = [self._offer_well_slide_diameter(spin)] if spin.value() == 0 else []
        chk = getattr(self, "_chk_seg_by_region", None)
        if chk is not None:
            chk.setChecked(True)
            said.append("“Segment each well separately” is ticked: each well is segmented on its own "
                        "box, and a detection outside its circle is dropped.")
        if said:
            self._log("Well slide: " + " ".join(said))

    def _pay_owed_well_slide_diameter(self, spin):
        """Pay the well-slide cell diameter this image is still owed, at the first trusted scale in force.

        Owed when the defaults were offered with no scale (:meth:`_offer_well_slide_diameter`) — which is
        the order gui_flows.flow_slide_wells itself uses: Find Wells, name the wells, then enter the
        diameter. Decided once, it stayed auto for the image: measured in a fresh app, 0 px with 0.9244
        µm/px in force, where on the 18-well slide the validated 90 px captured 59% of the missed cells
        against auto's 9%. Every write of the scale re-renders the Slide Wells summary, whose sync lands
        here, so the moment is the scale's own — the well diameter entered, the objective picked, the
        landmark fit. (A file's metadata scale arrives with its image, before any offer, so it is simply
        the scale the offer converts at.) A diameter the operator chose meanwhile settled the debt
        (:meth:`_diameter_chosen_by_operator`). Only a MEASURED scale pays it; the objective pick does not.

        The other direction too: the app's own default, standing, when the scale in force stops being a
        measured one — the objective re-picked over the wells' scale. The pixel-size push has just
        re-derived the default through the objective's table value, which is exactly what the offer refuses
        to do, so the default goes back to auto and is owed again, and the log says so.
        """
        from raman.imaging.image_scale import MEASURED_SCALE_SOURCES, measurement_scale
        measured = measurement_scale(self._state)[1] in MEASURED_SCALE_SOURCES
        if getattr(self, "_seg_diam_is_well_default", False) and not measured:
            self._seg_diam_is_well_default = False
            was = spin.value()
            for widget in (spin, getattr(self, "_seg_mosaic_diam_um", None)):
                if widget is not None:
                    widget.blockSignals(True)            # the app taking its own value back, not a choice
                    try:
                        widget.setValue(0)
                    finally:
                        widget.blockSignals(False)
            self._state["_well_slide_diameter_owed"] = True
            self._log(f"Well slide: cell diameter back to auto (0). The {was} px the app set was the measured "
                      f"cell size converted at a measured pixel size, and the pixel size in force now is not "
                      f"a measured one (the imaging objective's table value, or none at all). It is set again "
                      f"the moment a measured one is in force: enter the well diameter.", color="orange")
            return
        if not self._state.get("_well_slide_diameter_owed"):
            return
        if not measured:
            return                                   # still no measured scale: still owed
        self._state["_well_slide_diameter_owed"] = None
        self._log("Well slide: " + self._offer_well_slide_diameter(spin))

    def _offer_well_slide_diameter(self, spin):
        """Set the measured well-slide cell size at the scale IN FORCE, and return the sentence saying so.

        The measurement was 90 px on an image at 0.933 µm/px — a cell of 84 µm — so this image is given
        84 µm in ITS pixels (``segment_mosaic.well_slide_diameter_px``). Held at 90 px it asked the
        2026-09-20 culture array for cells of another size: 2,821 objects against 4,021 at auto, 30%
        fewer, with the edge wells near empty. Only a MEASURED scale converts it
        (``image_scale.MEASURED_SCALE_SOURCES``: the file's metadata, the well diameter entered, the
        landmark fit). The objective pick is not one: it is the Keyence table's number, which on these
        exports has been the least trustworthy in the chain — 0.755 µm/px on the 18-well slide whose wells
        measure ~0.93 — and through it the culture array's default was 111 px, the size that found fewest
        (2,154 objects against 2,821 at 90 px and 4,021 at auto). With no measured scale the diameter stays
        0 and Cellpose estimates it, the log says why, and the diameter is recorded as OWED to the image,
        to be set when a measured scale comes into force.

        Sets the PIXEL spin, which is what segmentation reads; its valueChanged drives the µm field,
        and from then on the ordinary rule holds: a later scale change keeps the µm and re-derives the
        pixels (_on_pixel_size_changed_for_diam) — unless the scale that arrives is not measured, when the
        default is taken back to auto (:meth:`_pay_owed_well_slide_diameter`). It is marked as the APP's
        diameter, which a new image takes back (:meth:`_return_well_slide_diameter_to_auto`).
        """
        from raman.imaging.image_scale import (
            MEASURED_SCALE_SOURCES, SCALE_SOURCE_OBJECTIVE, SCALE_SOURCE_WORDS, measurement_scale,
        )
        from raman.imaging.segment_mosaic import (
            WELL_SLIDE_DIAMETER_PX, WELL_SLIDE_DIAMETER_UM,
            WELL_SLIDE_DIAMETER_VALIDATED_UM_PER_PX as _VAL_SCALE, well_slide_diameter_px,
        )
        upp, source = measurement_scale(self._state)
        evidence = (f"The default is a cell size, {WELL_SLIDE_DIAMETER_UM:.0f} µm: {WELL_SLIDE_DIAMETER_PX} "
                    f"px at the {_VAL_SCALE} µm/px it was measured at on 2026-09-17, where it captured "
                    f"59% of 69 blind-verified missed cells (Cellpose's auto estimate: 9%) and cut 18 "
                    f"wells from 26 min to 7.5 min.")
        # Appended, not replaced: the existing tooltip says what the field IS, which still holds.
        # Appended once, and the same on every slide: the default is offered again on each new one.
        base = spin.toolTip()
        note = (f"This app's measured default for a slide of circular wells is a cell size of "
                f"{WELL_SLIDE_DIAMETER_UM:.0f} µm ({WELL_SLIDE_DIAMETER_PX} px at {_VAL_SCALE} µm/px), "
                f"converted at a MEASURED pixel size — the image's own metadata, the well diameter you "
                f"entered, or the landmark fit; never the objective's table value — or, with none yet, the "
                f"moment there is one. Change it freely — it is set once per slide, and never put back.")
        if note not in base:
            spin.setToolTip((f"{base}\n\n" if base else "") + note)
        if source not in MEASURED_SCALE_SOURCES:     # no measured scale: the default is owed, not guessed
            self._state["_well_slide_diameter_owed"] = True    # routed: cleared with every new image
            if source == SCALE_SOURCE_OBJECTIVE:
                return (f"cell diameter left at auto (0): the pixel size in force, {float(upp):.4f} µm/px, is "
                        f"the imaging objective's table value, not a measurement of this image, and on these "
                        f"exports it has been the least trustworthy number in the chain (0.755 µm/px against "
                        f"the 18-well slide's measured ~0.93, 24% off). Converting the validated cell size "
                        f"through it would be a guess, so Cellpose estimates the diameter instead. {evidence} "
                        f"It is set the moment this image has a measured pixel size: enter the well diameter "
                        f"in the Slide Wells panel. A diameter you set yourself is kept.")
            return (f"cell diameter left at auto (0) for now — no measured pixel size is in force, so there "
                    f"is no way to turn a cell size into pixels. {evidence} It is set the moment one is: "
                    f"enter the well diameter in the Slide Wells panel (the imaging objective's table value "
                    f"does not set it). A diameter you set yourself before then is kept.")
        px = well_slide_diameter_px(upp)
        spin.setValue(px)                            # drives the µm field through its signal
        self._seg_diam_is_well_default = True        # after the setValue, whose handler clears it
        return (f"cell diameter set to {px} px — {px * float(upp):.0f} µm at {float(upp):.4f} µm/px, the "
                f"pixel size from {SCALE_SOURCE_WORDS[source]}. {evidence} Change it if your cells are a "
                f"different size.")

    def _on_seg_model_changed(self, *_a):
        """Switching the segmentation model resets the sensitivity + diameter knobs to THAT model's
        recommended defaults. cellpose-SAM and cyto3 interpret flow/cellprob differently and cyto3 is
        diameter-sensitive, so leaving values tuned for one model when switching to the other is how a
        cyto3 run inherits cellpose-SAM's cranked settings (the 0.8 / -3.0 that over-fragment). Setting
        the widgets fires their own signals, so the sensitivity label and the µm↔px diameter sync follow
        for free."""
        from raman.imaging.segment_mosaic import model_defaults
        combo = getattr(self, "_seg_model_combo", None)
        model = combo.currentData() if combo is not None else "cpsam"
        d = model_defaults(model)
        self._seg_flow_thr.setValue(float(d["flow_threshold"]))
        self._seg_prob_thr.setValue(float(d["cellprob_threshold"]))
        self._seg_mosaic_diam.setValue(int(d["diameter_px"]))     # 0 = auto; also drives the µm field
        if model == "nucleus_seeded":
            self._log("Nucleus-seeded selected — one cell per nucleus of the loaded nuclear stain, grown "
                      "through the bright field. Cell diameter and the Cellpose thresholds are not used "
                      "(they apply only if it falls back to Cellpose-SAM).")
            return
        name = "cyto3" if model == "cyto3" else "Cellpose-SAM"
        diam_txt = "auto diameter" if not d["diameter_px"] else f"{int(d['diameter_px'])} px diameter"
        self._log(f"{name} selected — reset to its defaults: shape tolerance "
                  f"{d['flow_threshold']:.2f}, detection {d['cellprob_threshold']:.2f}, {diam_txt}.")

    def _refresh_readouts_indicator(self):
        """Per-color readout status (fl_slots.readout_status_text): ✓ / out of date / missing for N cells /
        failed / not (re)computed (Object mode) / not computed / not loaded / file missing for Blue, Green and
        Red. Orange when any loaded color is out of date, its last compute failed, it holds readouts that
        Compute no longer updates (Object mode), or kept cells added since its compute have none; green when
        every loaded color is current, gray otherwise. The line is VISIBLE only while it asks something of
        the operator (fl_slots.readout_line_needed). Also re-syncs the two dropdowns that list colors
        ("Fluorescence channel" for segmentation, "Gate used for targeting") — this refresher already runs
        after every per-color load, remove, restore and well swap (well_swap.OVERLAY_REFRESHERS)."""
        from raman.imaging import fl_slots as _fls
        cells = self._state.get("mosaic_cells") or []
        fl = self._state.get("fl") or {}
        text = _fls.readout_status_text(fl, cells)
        self._lbl_readouts.setText(text)
        loaded = _fls.loaded_cids(fl)
        stale = _fls.stale_readout_cids(fl, cells)
        if stale:
            self._lbl_readouts.setStyleSheet("color: #c65d00; font-weight: bold;")
        elif loaded and "✓" in text and "not computed" not in text:
            self._lbl_readouts.setStyleSheet("color: #0a8a0a; font-weight: bold;")
        else:
            self._lbl_readouts.setStyleSheet("color: gray;")
        # Shown only when it asks the operator for something (stale, never computed, file missing);
        # hidden when nothing is loaded or every loaded color is current. The text above is set either way.
        self._lbl_readouts.setVisible(_fls.readout_line_needed(fl, cells))
        # The readouts' flat-field provenance counts toward "in use" for the advanced options, and this
        # runs after every compute, restore and well swap.
        self._sync_fl_advanced_options()
        self._refresh_seg_fl_channel_combo()
        self._refresh_gate_channel_combo()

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
            self._mosaic_flagged_outlines_item.setData([], [])
            self._mosaic_manual_outlines_item.setData([], [])
            self._mosaic_excl_dots_item.setData([], [])
            self._mosaic_excl_outlines_item.setData([], [])
            self._mosaic_measured_dots_item.setData([], [])
            self._mosaic_measured_outlines_item.setData([], [])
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
        # Cells measured in an EARLIER round are this coverslip's completed work — frozen out of every
        # later round. They get their own STEEL BLUE category rather than being drawn as included
        # (green implies still-targetable) or lumped with the grey region-excluded artifacts.
        from raman.core.acquisition_session import measured_cell_union as _mcu
        _measured = _mcu(self._state.get("acquisition_sessions") or [])
        meas = [c for c in shown if int(c.get("id", -1)) in _measured] if _measured else []
        inc = [c for c in shown
               if not c.get("excluded") and int(c.get("id", -1)) not in _measured]
        exc = [c for c in shown if c.get("excluded")           # purple = manual
               and c.get("excl_reason") == "manual"]
        # Grey = every AUTOMATIC exclusion: a gate polygon, the include filter, the debris rule, or a
        # missing nucleus. The reason must be listed here or the cell is in NO bucket and VANISHES
        # from the image (measured: region dots ([], []), excluded dots ([], []) for a debris cell) —
        # so a count of "195 excluded as debris" would have nothing behind it to look at. Both
        # "debris" and "no_nucleus" were missing; cell_fill.cell_status already colours any
        # non-manual reason 5, so the vector status fills were right and only the dots were not.
        # "outside_wells" (a cell outside every well on a well slide) is automatic too, and listed here
        # for the same reason: missing, the PDMS objects it excludes would vanish instead of greying.
        from raman.session.capture_split import OUTSIDE_WELLS as _OUT
        exr = [c for c in shown if c.get("excluded")
               and c.get("excl_reason") in ("region", "outside_include", "debris", "no_nucleus", _OUT)]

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

        # On a well slide each kept cell's dot is drawn in ITS WELL's colour — the colour the Slide Wells
        # panel gives that well's circle and row — so which well a cell is counted into can be checked by
        # eye. None off a well slide, and then the call is exactly what it always was.
        from raman.targeting.targeting_slide_regions import well_dot_brushes as _wdb
        _brushes = _wdb(self, inc)
        if _brushes is None:
            self._mosaic_cells_item.setData([c["x"] / fac for c in inc],
                                            [c["y"] / fac for c in inc])
        else:
            self._mosaic_cells_item.setData([c["x"] / fac for c in inc],
                                            [c["y"] / fac for c in inc], brush=_brushes)
        self._mosaic_excl_dots_item.setData([c["x"] / fac for c in exc],
                                       [c["y"] / fac for c in exc])
        self._mosaic_region_dots_item.setData([c["x"] / fac for c in exr],
                                         [c["y"] / fac for c in exr])
        self._mosaic_measured_dots_item.setData([c["x"] / fac for c in meas],
                                                [c["y"] / fac for c in meas])
        _inc_auto = [c for c in inc if c.get("provenance") != "manual"]
        _inc_man = [c for c in inc if c.get("provenance") == "manual"]
        # Orange = a flagged cell (nucleus-seeded: its nucleus is not one ordinary nucleus), hand-edited or
        # not, so the screen says what the saved table and the export manifest say. Still included.
        _inc_flag = [c for c in inc if c.get("flag")]
        self._mosaic_outlines_item.setData(*_outline_xy([c for c in _inc_auto if not c.get("flag")]))
        self._mosaic_flagged_outlines_item.setData(*_outline_xy(_inc_flag))
        self._mosaic_manual_outlines_item.setData(*_outline_xy([c for c in _inc_man if not c.get("flag")]))
        self._mosaic_excl_outlines_item.setData(*_outline_xy(exc))
        self._mosaic_region_outlines_item.setData(*_outline_xy(exr))
        self._mosaic_measured_outlines_item.setData(*_outline_xy(meas))
        _n_exc = sum(1 for c in cells if c.get("excluded"))
        _n_out = sum(1 for c in cells if c.get("excluded") and c.get("excl_reason") == _OUT)
        _excl_said = (f" ({_n_exc} excluded"
                      + (f", {_n_out} of them outside every well" if _n_out else "") + ")")
        self._lbl_seg_count.setText(f"{len(cells)} cells segmented" + (_excl_said if _n_exc else ""))
        self._lbl_seg_count.setStyleSheet("color: black;")
        # Live cell-count changed (exclude / restore / region / include) →
        # refresh the acquisition time estimate's no-bands fallback count.
        _acb = self._state.get("_update_acq_estimate")
        if _acb:
            _acb()

        # The accuracy limit's readout counts these cells (review of 2026-10-21): it went stale after a
        # segmentation or an exclusion, because it was redrawn only on a refit.
        _redraw_acc = getattr(self, "_redraw_accuracy_limit", None)
        if callable(_redraw_acc):
            try:
                _redraw_acc()
            except Exception:
                _logger.debug("accuracy-limit readout refresh after the cells changed skipped", exc_info=True)
    def _refresh_segment_lock(self):
        """Reflect the cross-session HARD-LOCK in the UI (P1-1): disable 'Segment cells' for a
        COMMITTED well (its masks/IDs are frozen; re-segmenting would orphan every prior round's
        Raman). The `_on_segment_mosaic` handler refuses regardless, but disabling the button makes the
        lock visible. No-op if the button isn't built yet (early construction / stubs)."""
        btn = getattr(self, "_btn_segment_mosaic", None)
        if btn is None:
            return
        _locked = bool(self._state.get("acquisition_sessions"))
        btn.setEnabled(not _locked)
        if _locked:
            btn.setToolTip("Locked — this well has committed acquisition rounds; its cell masks are "
                           "frozen. Start a new acquisition round instead of re-segmenting.")

    def _refresh_cell_edit_lock(self):
        """Reflect the SAME cross-session HARD-LOCK on the MANUAL CELL EDITOR (one-pass rule): a well
        gets exactly ONE segmentation pass, so once it has committed acquisition rounds its cell
        outlines are frozen too. Reshaping, adding or deleting an outline by hand re-keys the
        spectra↔cell binding the way re-segmenting does — and `_resync_after_cell_edit` rebuilds the
        whole labels raster from outlines, which can drop a MEASURED cell out of the mask entirely.
        Locked on the same condition as `_refresh_segment_lock`, so the two can never disagree.

        Scoped to POST-acquisition on purpose: under the one-pass rule, fixing a bad outline before
        the first round is committed is the operator's only chance to get the well right, so the
        editor stays fully available until then. NUCLEUS editing is deliberately NOT locked — a
        nucleus is an annotation inside an already-fixed cell, so it can never orphan a spectrum.

        The three handlers refuse regardless, but disabling the controls makes the lock visible.
        No-op for any control that isn't built yet (early construction / stubs)."""
        _locked = bool(self._state.get("acquisition_sessions"))
        for _n in ("_chk_cell_edit", "_btn_draw_cell", "_btn_redraw_cell", "_btn_delete_cell"):
            _w = getattr(self, _n, None)
            if _w is None:
                continue
            _w.setEnabled(not _locked)
            if _locked:
                _w.setToolTip("Locked — this well has committed acquisition rounds; its cell "
                              "outlines are frozen. Fix cell outlines BEFORE acquiring; nucleus "
                              "editing stays available on a measured well.")
        _chk = getattr(self, "_chk_cell_edit", None)
        if not _locked or _chk is None:
            return
        # Disabling the checkbox does not DISARM the mode, and `cell_edit_mode` is runtime-only
        # state on a `_state` that is REUSED across every session open — so a well left in edit
        # mode arrives here still armed, and the canvas click dispatcher routes on that flag alone
        # (see the "cell_edit" registration). Take the mode down, which also cancels any half-drawn
        # outline. Both the checkbox and the direct call, so the guarantee does not depend on the
        # toggled signal being connected; `_toggle_cell_edit(False)` is idempotent.
        _chk.setChecked(False)
        self._toggle_cell_edit(False)

    def _cell_edit_locked(self):
        """True when manual CELL editing is hard-locked (and log why) — the shared refusal behind
        `_toggle_cell_edit` / `_start_cell_draw` / `_on_delete_cell`.

        The cell-editor twin of the inline refusal in `_on_segment_mosaic`, factored out only
        because three handlers need it. Defense in depth: `_refresh_cell_edit_lock` already greys
        the controls out, but a disabled widget stops a mouse click and nothing else — every one of
        these is reachable programmatically."""
        if not self._state.get("acquisition_sessions"):
            return False
        self._log("Manual cell editing is locked — this well has committed acquisition rounds, so "
                  "its cell outlines are frozen. Reshaping, adding or deleting a cell now would "
                  "re-key the measured spectra to the wrong cells. Fix cell outlines BEFORE "
                  "acquiring; nucleus editing is still available.", color="red")
        return True

    def _segmentation_in_flight(self) -> bool:
        """True while a segmentation worker is running.

        The progress dialog is deliberately non-modal so the run can be cancelled, which also leaves
        both segmentation buttons clickable. Starting a second Cellpose run over a gigapixel mosaic
        while the first still holds its GPU allocation is not a recoverable Python error — it takes
        the process down with no traceback.

        The ``_seg_running`` flag is a CACHE of that fact, cleared by the run's terminal callback
        (``_teardown``). But that callback is not guaranteed to fire: ``run_task`` suppresses it for a
        cancelled task, and drops it if the signal carrier dies mid-emit — either of which strands the
        flag ``True`` and then blocks EVERY well swap for the rest of the session (measured 2026-08-06:
        the operator hit exactly this, with the GPU idle and no worker alive). So reconcile the cache
        against the worker THREAD, which is the ground truth: if the flag is set but the task is no
        longer alive, the callback was lost — self-heal and report not-in-flight.
        """
        if getattr(self, "_seg_running", False) is not True:
            return False
        task = getattr(self, "_seg_task", None)
        if task is not None and task.is_alive():
            return True
        _logger.warning("clearing a stale segmentation lock: the flag was set but no worker is alive "
                        "(a lost terminal callback); it was blocking well swaps")
        self._set_segmentation_running(False)
        return False

    def _set_segmentation_running(self, running: bool):
        """Mark the run and reflect it on every button that can start one."""
        self._seg_running = bool(running)
        # "Apply to" too: choosing a well puts ITS settings into the boxes, and the run's record is read from
        # the boxes when the run lands — a choice made mid-run would record settings the run never used.
        for name in ("_btn_segment_mosaic", "_btn_find_more_cells", "_btn_find_fewer_cells",
                     "_seg_scope_combo"):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setEnabled(not running)
        if not running:
            # Restore whatever the committed-rounds lock and the ladder position say. The cell-edit
            # lock is refreshed alongside it because the two move together under the one-pass rule —
            # an invariant the suite pins (test_cell_edit_lock).
            self._refresh_segment_lock()
            self._refresh_cell_edit_lock()
            self._refresh_sensitivity_label()

    def _cell_diameter_is_plausible(self, diam_px):
        """False (and says why, in red) when a TYPED Cellpose diameter is not a cell's size at the scale
        in force — outside :data:`PLAUSIBLE_CELL_DIAMETER_UM`. Without a scale nothing can be judged and
        the run goes ahead. Auto (0) is never checked: Cellpose-SAM is trained across cell sizes and
        needs no diameter."""
        from raman.imaging.image_scale import measurement_scale, SCALE_SOURCE_WORDS
        upp, src = measurement_scale(self._state)
        if not upp:
            return True
        d_um = float(diam_px) * float(upp)
        lo, hi = PLAUSIBLE_CELL_DIAMETER_UM
        if lo <= d_um <= hi:
            return True
        _from = SCALE_SOURCE_WORDS.get(src, "the image's scale") if src else "the image's scale"
        self._log(f"A cell diameter of {diam_px:.0f} px is {d_um:.1f} µm at {upp:.4f} µm/px ({_from}) — "
                  f"{'smaller' if d_um < lo else 'larger'} than a cell, so Cellpose would look for the "
                  f"wrong objects. Set the cell diameter to 0 (Auto; Cellpose-SAM does not need one), or "
                  f"to the cells' real size, and check the imaging objective is right; then press Segment "
                  f"Cells again.", color="red")
        return False

    def _on_segment_mosaic(self):
        # Cross-session HARD-LOCK (P1-1): a well with committed acquisition rounds has FROZEN cell
        # masks/IDs (Task 1.7's frozen-labels invariant). Re-segmenting renumbers every cell and would
        # orphan EVERY prior round's Raman across the whole well — unrecoverable and un-auditable — so
        # refuse outright, not merely with a confirm. (The within-session confirm below still handles a
        # not-yet-committed run that has measured_ids/band_results.)
        if self._state.get("acquisition_sessions"):
            self._log("Segmentation is locked — this well has committed acquisition rounds; its cell "
                      "masks are frozen. Re-segmenting would orphan every measured round. Start a new "
                      "round instead of re-segmenting.", color="red")
            return
        # Guard: re-segmenting renumbers every cell, so it BREAKS the link between
        # already-acquired Raman and cells (spectra are keyed to this run's label
        # ids). If Raman has been collected, require an explicit confirmation —
        # this is not a recoverable operation for the measured data.
        if self._segmentation_in_flight():
            self._log("A segmentation is already running — wait for it to finish, or cancel it.",
                      color="orange")
            return
        import numpy as _np
        # "Apply to": ONE well, or None for every well. Every guard above and below still applies to it.
        _one = chosen_well(self)
        if _one and _one not in (self._state.get("slide_regions") or {}):
            self._log(f"Well {_one} is not one of this slide's wells any more, so there is nothing to segment "
                      f"for it. Choose a well under “Apply to”, or All wells, then press Segment Cells "
                      f"again.", color="red")
            return
        _has_raman = (self._state.get("band_results") is not None
                      or bool(self._state.get("measured_ids")))
        if _has_raman:
            from raman.app import dialogs
            _n_meas = len(self._state.get("measured_ids") or ())
            if not dialogs.confirm(
                self,
                "Raman data has already been collected for the current "
                "segmentation"
                + (f" ({_n_meas} measured cell(s))" if _n_meas else "")
                + (f".\n\nSegmenting well {_one} again replaces its cells with new ones, which BREAKS "
                   f"the link between the spectra acquired in {_one} and its cells: that Raman can no "
                   f"longer be matched to the new cells, and the well's manual exclusions are "
                   f"discarded. The other wells are not touched. This cannot be undone.\n\n"
                   f"Segment well {_one} again anyway?" if _one else
                   ".\n\nRe-segmenting renumbers every cell, which BREAKS the link "
                   "between the acquired spectra and the cells: the measured Raman can "
                   "no longer be matched to the new cells, and all manual exclusions "
                   "are discarded. This cannot be undone.\n\nRe-segment anyway?"),
                destructive=True):
                self._log("Re-segmentation cancelled — acquired Raman data preserved.")
                return
        _prev_exc = 0 if _one else sum(1 for c in (self._state.get("mosaic_cells") or [])
                                       if c.get("excluded"))   # one well: said when its cells land
        if _prev_exc:
            self._log(f"Re-segmenting discards {_prev_exc} current exclusion(s) — "
                 f"cells are renumbered. (The exclusions_log.csv history is "
                 f"preserved.)", color="red")
        self._mark_dirty()                            # (re)segmentation changes the saved cell set
        from qtpy.QtCore import Qt as _Qt3
        from raman.app import dialogs as _dialogs
        from raman.core import qt_worker as _qt_worker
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
            from raman.imaging import segment_mosaic as _seg
        except Exception as exc:
            self._log(f"ERROR: segmentation needs segment_mosaic + scipy + cellpose: "
                 f"{exc}", color="red")
            return
        # Which model: nucleus-seeded (the primary), cellpose-SAM in-process, or cyto3 in the cellpose-3 sidecar.
        # Read before any image is touched: a nucleus-seeded run reads the session's bright field and nuclear stain
        # as they are, so the source Cellpose would read is never built for it (a float32 copy of the bright field
        # and a 2-channel stack, 1.6 GB and 0.6 s of the GUI thread on Well A1). When it cannot run it falls back
        # to Cellpose-SAM, said below where the fallback is taken.
        _model = self._seg_model_combo.currentData()
        _seeded_why = None
        if _model == "nucleus_seeded":
            if not _fls_loaded(self._state):
                _seeded_why = "no nuclear stain is loaded"
            elif _bf is None or (st and st.get("plan")):
                _seeded_why = "it needs the loaded bright-field image, and this is a restored mosaic"
        _cellpose = _model != "nucleus_seeded" or _seeded_why is not None    # reads the source "Segment on" says
        # Which channel(s) Cellpose sees: bright field, fluorescence, or both stacked as a 2-channel
        # image. FL resolves the confluent low-contrast cells that BF alone misses; combined lets the
        # model use BF morphology AND FL signal. FL/combined need the fluorescence loaded and the same
        # pixel frame as BF (they are, being acquired/stitched together).
        _mode = self._seg_input_combo.currentData()          # "bf" | "fl" | "both"
        if _mode == "both" and not _fls_loaded(self._state):
            # The default; with no fluorescence loaded there is nothing to add to the bright field.
            self._log("No fluorescence is loaded, so the bright field is segmented on its own.", color="gray")
            _mode = "bf"
        _fl2d = None
        _seg_input = {"input": _mode}                        # recorded with the cells (seg_params)
        if _cellpose and _mode in ("fl", "both"):
            _fl2d = self._segmentation_fl_plane()           # the chosen color, in the BF frame
            if _fl2d is None:
                return
            _seg_input.update(self._segmentation_fl_source())   # captured NOW: the plane just taken
            if _bf is not None and tuple(_fl2d.shape[:2]) != (int(_bf.shape[0]), int(_bf.shape[1])):
                self._log(f"Bright field {tuple(_bf.shape[:2])} and fluorescence {tuple(_fl2d.shape[:2])} "
                          f"are different sizes; they must match to segment on fluorescence.", color="red")
                return
        _mode_label = {"bf": "bright field", "fl": "fluorescence",
                       "both": "bright field + fluorescence"}[_mode]
        # Per-coverslip mode: hand Cellpose one drawn coverslip crop at a time instead of the whole
        # slide, so block seams and per-block contrast normalisation never cross the gaps between
        # coverslips. Needs the loaded slide ARRAY (not a composited mosaic) and the regions drawn.
        _regions = self._state.get("slide_regions") or None
        # Each region's SHAPE, when it has one. A circular well is judged by its DISC: the crop is its
        # clipped box, but a detection in that box's corner is on the PDMS, not in the well.
        _shapes = self._state.get("slide_region_wells") or None
        _by_region = bool(self._chk_seg_by_region.isChecked())
        if _one:
            # ONE well, on its own box and judged by its own circle — the same per-well engine, handed one
            # well. Whatever the checkbox says: one well segmented on the whole slide would be the slide.
            _regions = {_one: _regions[_one]}
            _shapes = {_one: _shapes[_one]} if (_shapes and _one in _shapes) else None
            _by_region = True
        # CLAHE contrast enhancement, applied to the BRIGHT-FIELD channel only (FL is already high
        # contrast) — SEGMENTATION ONLY; the raw images still drive the display and every readout.
        _enhance = None
        _enhance_spec = None                       # picklable form of _enhance for the cyto3 sidecar
        if self._chk_seg_clahe.isChecked() and _mode in ("bf", "both"):
            from raman.imaging.contrast import clahe_enhance as _clahe
            _clip = float(self._seg_clahe_clip.value())
            _enhance_spec = {"clahe_clip": _clip, "mode": _mode}
            self._log(f"Enhancing bright-field contrast (CLAHE, strength {_clip:.3f}) for segmentation.")
            if _mode == "both":
                def _enhance(_a, _c=_clip):        # a is (H,W,2): enhance BF (ch0), keep FL (ch1)
                    return _np.stack([_clahe(_a[..., 0], clip_limit=_c).astype(_np.float32),
                                      _a[..., 1].astype(_np.float32)], axis=-1)
            else:
                def _enhance(_a, _c=_clip):
                    return _clahe(_a, clip_limit=_c)
        _src = None                                # the in-memory source array (2-D, or (H,W,2) combined)
        if st and st.get("plan"):
            # Restored stitched-mosaic session: composite blocks from tiles (bright field only).
            if _mode != "bf":
                self._log("Segment on fluorescence/combined needs the loaded images; this restored "
                          "mosaic has only bright field — segmenting bright field.", color="orange")
                _mode = "bf"; _mode_label = "bright field"
                _seg_input = {"input": "bf"}
            if _one:
                self._log(f"Segmenting well {_one} on its own needs the loaded slide image, and this restored "
                          f"mosaic has none. Choose All wells under “Apply to”, or load the slide's bright "
                          f"field, then press Segment Cells again.", color="red")
                return
            if _by_region:
                self._log("Per-coverslip segmentation needs the loaded slide image — segmenting the "
                          "whole mosaic instead.", color="orange")
                _by_region = False
            plan = st["plan"]
            bfk = st.get("bf_channel") or plan["ref"]
            W, H = plan["W"], plan["H"]
            read_block = _seg.make_tile_reader(plan, bfk)
            if _enhance is not None:               # enhance each composited block (halo hides the seams)
                _base_rb = read_block

                def read_block(x0, y0, x1, y1, _b=_base_rb, _e=_enhance):
                    return _e(_b(x0, y0, x1, y1))
        else:
            # Single loaded image(s): build the source array for the chosen channel(s).
            if _by_region and not _regions:
                # A slide of circles is told what to do on IT: the circles are on screen, so "place a
                # box over each coverslip" sent the operator looking for a step that does not apply.
                self._log("No circle on this slide has a well chosen, so there is no well to segment "
                          "inside. Press Find Wells to pick each circle's well by its position, or "
                          "choose them in the Slide Wells panel, then press Segment Cells again."
                          if self._slide_has_circles() else
                          "Place a box over each coverslip first (Slide Wells), then re-run to "
                          "segment each coverslip separately.", color="red")
                return
            H, W = int(_bf.shape[0]), int(_bf.shape[1])      # "fl" and "both": the stain is this size (above)
            if not _cellpose:
                read_block = None                  # nucleus-seeded: the session's own arrays, read on the worker
            else:
                _bfc = _np.asarray(_bf).astype(_np.float32)
                if _mode == "bf":
                    _src = _bfc
                elif _mode == "fl":
                    _src = _np.asarray(_fl2d).astype(_np.float32)
                else:
                    _src = _np.stack([_bfc, _np.asarray(_fl2d).astype(_np.float32)], axis=-1)
                # Per-coverslip enhances each crop on its own (via _enhance); the whole-image path bakes
                # the enhancement in once here so the block engine reads it straight.
                if _by_region:
                    read_block = None
                elif _enhance is not None:
                    read_block = _seg.make_array_reader(_enhance(_src))
                else:
                    read_block = _seg.make_array_reader(_src)
        diam = float(self._seg_mosaic_diam.value())
        # The model (read above) is resolved + gated on the GUI thread, so a missing input is reported before any
        # worker.
        _nuc_stain = None                          # nucleus-seeded: the stain as stored + its offset (worker shifts)
        if _model == "nucleus_seeded":
            if _seeded_why:
                self._log(f"Nucleus-seeded segmentation needs a nuclear stain and the bright field, and "
                          f"{_seeded_why} — segmenting with Cellpose-SAM instead.", color="orange")
                _model = "cpsam"
            else:
                # Never on the whole frame: both of its thresholds are taken inside the well, and over a
                # frame the dark surround becomes the background class, so cytoplasm passes as nucleus
                # (review 2026-10-02, real A1 with no circle: 533 cells, median 119,667 px vs 15,690).
                # With wells on the image it segments inside them even when "Segment each well
                # separately" is unticked; with none it stops and says what to do.
                if not _by_region:
                    _had_outline = bool(getattr(self, "_slide_region_rows", None))
                    if not _regions and self._place_single_well_now():
                        # One well per image (2026-10-02): no well placed yet, so place it now, exactly
                        # as Find Wells would, rather than stopping the operator at the microscope.
                        _regions = self._state.get("slide_regions") or None
                        _shapes = self._state.get("slide_region_wells") or None
                    from raman.session import image_layout as _ilay
                    from raman.targeting import targeting_slide_regions as _tsr
                    if _regions:
                        _by_region = True
                    elif getattr(self, "_slide_region_rows", None) and (
                            _had_outline or not _tsr.has_hand_circle(self)):
                        # The circle IS on the image — the operator's, or one just FOUND — and what is missing
                        # is its well, which is asked rather than taken from its position (2026-10-02) — and
                        # was not answered.
                        self._log("The well's circle is on the image, but no well is chosen for it, so "
                                  "nothing was segmented: its well names every point exported from it. "
                                  "Choose its well in the Well panel, then press Segment Cells.", color="red")
                        return
                    elif getattr(self, "_slide_region_rows", None):
                        # _place_single_well_now just put the red circle there: it is placed by the operator
                        # first, and this press stops (Herb, 2026-10-20). One line: the reason under the
                        # button is the last line logged.
                        unnamed = "" if self._state.get("slide_regions") else " " + _tsr.HAND_CIRCLE_UNNAMED_SAID
                        self._log(HAND_CIRCLE_SEGMENT_SAID + unnamed, color="red")
                        return
                    elif _ilay.is_slide(self._state):
                        self._log("Nucleus-seeded segmentation works inside the wells, and they could not be "
                                  "placed automatically on this image. Press Find Wells, or place the outlines "
                                  "with Place Boxes or Add One More Well, then press Segment Cells again.",
                                  color="red")
                        return
                    else:
                        self._log("Nucleus-seeded segmentation works inside the well, and the well could "
                                  "not be placed automatically on this image. Press Place Circle by Hand, "
                                  "drag the circle onto the well's wall, then press Segment Cells again.",
                                  color="red")
                        return
                # The chosen colour, taken once; the worker shifts it into the BF frame (a copy of the whole plane).
                _nuc_stain = self._segmentation_fl_choice()
                if _nuc_stain is None:
                    return
                if tuple(_nuc_stain[0].shape[:2]) != (H, W):
                    self._log(f"Bright field {(H, W)} and the nuclear stain {tuple(_nuc_stain[0].shape[:2])} are "
                              f"different sizes; they must match to segment on the nuclear stain.", color="red")
                    return
                _seg_input = {"input": "both", **self._segmentation_fl_source()}
                _mode_label = "bright field + nuclear stain (nucleus-seeded)"
        _seg_input["model"] = _model                          # what actually ran, fallback included
        if _model != "nucleus_seeded" and diam and not self._cell_diameter_is_plausible(diam):
            return
        self._log(f"Segmenting on {_mode_label}.")
        _cp3_py = None
        if _model == "cyto3":
            from raman.imaging import cellpose3_env as _cp3env
            _cp3_py = _cp3env.cellpose3_python()
            if not _cp3_py:
                self._log(_cp3env.SETUP_HINT, color="red")
                return
            if _src is None:                       # the restored-mosaic path reads tiles, not an array
                self._log("cyto3 needs a loaded bright-field image — it can't segment a restored "
                          "mosaic. Load the bright field, or choose Cellpose-SAM.", color="red")
                return
            self._log("Segmenting with cyto3 (cellpose-3 sidecar).")
        # Read on the GUI thread, before any worker starts — a widget must never be touched off it.
        seg_knobs = self._segmentation_knobs()
        from raman.imaging.image_scale import measurement_scale as _mscale
        _seeded_upp = _mscale(self._state)[0]         # the smallest nucleus is set in µm² when known
        # The well this run belongs to. Captured NOW so a result that arrives after a well swap can be
        # recognised as belonging elsewhere and discarded rather than applied to whatever is open.
        seg_for_well = self._state.get("active_well_id")
        # The Cellpose model load, GPU/VRAM probe, block-size auto-tune and
        # segmentation ALL run inside the worker below, so the UI never
        # blocks — even the model load (a few seconds) is off the GUI thread.
        # gpu / free-VRAM aren't known until the worker reports them via the
        # sentinel yield. Block size is chosen dynamically and verified by a
        # measured probe that backs off on GPU out-of-memory.
        margin = (max(MIN_SEGMENTATION_MARGIN_PX, int(round(diam))) if diam
                  else MIN_SEGMENTATION_MARGIN_PX)
        _unit = "well" if _shapes else "coverslip"       # a slide of circles holds wells, not coverslips
        self._lock_well_outlines_for_segmentation()     # a drag inside a well must not move it from here on
        _own = sorted(((self._state.get("seg_params") or {}).get("per_well") or {}))
        if not _one and _own and self._state.get("mosaic_cells"):
            self._log(f"This replaces the cells of every {_unit}, {', '.join(_own)} included — "
                      f"{'it was' if len(_own) == 1 else 'they were'} segmented again on "
                      f"{'its' if len(_own) == 1 else 'their'} own. To change one {_unit} only, choose it "
                      f"under “Apply to”.", color="orange")
        if _one:
            self._log(f"Segmenting {_unit} {_one} only, at cell diameter "
                      f"{f'{int(diam)} px' if diam else 'auto'}, shape tolerance "
                      f"{seg_knobs['flow_threshold']:.2f} and detection threshold "
                      f"{seg_knobs['cellprob_threshold']:.2f}: its cells will be replaced, and every other "
                      f"{_unit}'s cells are kept as they are.")
        elif _by_region:
            self._log(f"Segmenting each of {len(_regions)} {_unit}(s) on its own — Cellpose sees one "
                      f"{_unit} at a time, never the whole slide.")
            # The per-well pass covers the NAMED outlines only; the rest are said by the label on their
            # row, never left to be noticed as a well with no cells (and never a reason to refuse).
            _left_out = self._outlines_left_out()
            if _left_out:
                self._log("Not segmented: " + "; ".join(f"{lbl} — {why}" for lbl, why in _left_out)
                          + ". Choose each one's well in the Slide Wells panel and press Segment Cells "
                            "again to include it.", color="orange")
        elif self._slide_has_circles():
            # A cell found on the PDMS is excluded as "outside_wells" by the gate recompute, and the export
            # never writes one untagged (targeting_slide_regions.well_outlines), so the line says exactly
            # that — "would be exported" was true only before that exclusion existed.
            self._log("Segmenting the whole slide, not each well: cells outside the wells will be found "
                      "on the PDMS too, and they will be excluded from export. Tick “Segment each well "
                      "separately” to segment inside the wells only.", color="orange")
        # Name the model in the loading message: cyto3 loads in the sidecar (subprocess start + cellpose 3
        # + the model, a few seconds longer than the in-app model), so "Loading Cellpose model" alone
        # reads as a hang. Only cyto3 differs from the shipped model, so it is the one worth naming. The
        # dialog title-cases its label, so keep it short and plain; the log carries the sidecar detail.
        if _model == "cyto3":
            _dlg_msg = "Loading cyto3 model…"
            self._log("Segmenting cells — loading cyto3 (cellpose-3 sidecar)…")
        elif _model == "nucleus_seeded":
            _dlg_msg = "Finding nuclei and growing cells…"
            self._log("Segmenting cells — nucleus-seeded…")
        else:
            _dlg_msg = "Loading Cellpose-SAM model…"
            self._log("Segmenting cells — loading Cellpose-SAM model…")
        dlg = _dialogs.make_progress(
            self, _dlg_msg, title="Segmenting cells",
            cancel_label="Cancel", minimum=0, maximum=0)
        # ONE dialog for the whole run, taken down only by _teardown. Qt's default resets and hides a
        # progress dialog the moment its bar reaches the maximum; per well the block counter restarts,
        # so the dialog vanished at the end of every well and came back on the next one's first block.
        dlg.setAutoReset(False)
        dlg.setAutoClose(False)
        dlg.setValue(0)
        t0 = _t.time()
        from qtpy.QtCore import QTimer as _QTimer
        from raman.targeting import seg_finish as _sf
        # The bar is BUSY from start to end, and the label names the well, the step running and the time so
        # far — never a percentage or a time left (Herb, 2026-10-21: the bar was full and read "about 0s left"
        # at the worker's last step, with the finishing work still to do). Both engines visit the wells in
        # sorted order; the finishing steps (seg_finish) come after the last.
        _order = sorted(_regions) if (_by_region and _regions) else []
        _seeded = _model == "nucleus_seeded"
        _prog = {"well": 0, "where": None,
                 "step": _sf.seeded_step_text(0) if _seeded else _dlg_msg[:1].lower() + _dlg_msg[1:]}

        def _show():
            where, i = _prog["where"], _prog["well"]
            if where is None:
                where = _sf.where_text(_unit, _order[i], i + 1, len(_order)) if i < len(_order) else ""
            step = "cancelling after the current step" if _prog.get("cancelling") else _prog["step"]
            dlg.setLabelText(_sf.dialog_text(where, step, _t.time() - t0))

        _tick = _QTimer()                    # the time so far moves on between the worker's messages
        _tick.setInterval(1000)
        _tick.timeout.connect(_show)
        _tick.start()
        _show()

        _nuclei_out = {}                    # nucleus-seeded: its nuclei, written by the worker before it returns
        # Another model: the nucleus layer as it is now (the very array — an edit replaces it, never writes
        # into it), which the worker links the new cells against (nucleus_link); "against" is set only once
        # that has succeeded, so the install knows whether to re-derive.
        _link = {"mask": (None if _model == "nucleus_seeded" else self._state.get("nucleus_mask")),
                 "against": None}

        def _finish_ok(cells, ready=None):
            _prog.update(where="Finishing", step=_sf.step_install(len(cells)))
            _show()
            dlg.repaint()                        # painted now: the install holds the GUI thread till it ends
            # The cells go in before their nuclei, so the export preview waits for the nuclei (it would plan
            # the spread layout for nothing); the A–G layout reads `ready`, the worker's products.
            _held = (self._export_preview_held() if _nuclei_out.get("mask") is not None
                     else contextlib.nullcontext())
            self._seg_ready = ready
            try:
                if _one:                            # ONE well: its cells replaced, and nothing else
                    with _held:
                        _new_ids = self._apply_one_well_result(_one, cells, for_well=seg_for_well,
                                                               seg_input=_seg_input)
                    if _new_ids is not None:
                        self._install_seeded_nuclei(_nuclei_out, for_well=seg_for_well, new_ids=_new_ids,
                                                    one_well=_one, linked_against=_link["against"], ready=ready)
                    return
                with _held:
                    self._apply_segmentation_result(cells, for_well=seg_for_well, seg_input=_seg_input)
                self._install_seeded_nuclei(_nuclei_out, for_well=seg_for_well, linked_against=_link["against"],
                                            ready=ready)
            finally:
                self._seg_ready = None
            self._log(f"✓ Segmented {len(cells)} cells in {_sf.fmt_duration(_t.time()-t0)}."
                 f" Now pick the 4 corners + enter stage coords, then Run "
                 f"pipeline to export targets.")

        # Dispatched through qt_worker.run_task, like every other background job in this application.
        # It was the last handler on napari's thread_worker, which runs its workers as QRunnables on
        # the shared QThreadPool — a pooled OS thread that outlives the job. run_task uses a fresh
        # threading.Thread that exits when it is done. That also gives the well-swap driver something
        # it can actually quiesce; the thread_worker was structurally unreachable from it, which is
        # why the for_well stamp on the result exists.
        dlg.setWindowModality(_Qt3.WindowModality.NonModal)
        # Cancellation is signalled with an Event owned by THIS run, never with Task.cancel():
        # run_task suppresses every callback for a cancelled Task, so cancelling it would strand
        # _seg_running=True and, with it, block every well swap for the rest of the session.
        # Because the Task is never cancelled, on_done always fires and is the single teardown site —
        # the role napari's `finished` signal played before.
        import threading as _threading
        cancel_ev = _threading.Event()
        self._seg_cancel = cancel_ev

        def _on_plan(blk, gpu, vram):
            """The chosen plan, on the GUI thread. Replaces the old sentinel yield."""
            self._log(f"  auto block size = {blk}px (GPU={gpu}"
                      + (f", free VRAM {vram/1e9:.1f} GB" if vram else "") + ")")
            _prog["step"] = f"segmenting in {blk} px blocks"
            _show()

        def _plan_note(blk, gpu, vram):
            """...and to disk, because a hard GPU crash takes the in-app log with it. Written from the
            WORKER thread on purpose: task.report is marshalled by a queued Qt connection that only
            lands when the GUI thread next spins, so it cannot outrun a native abort. crash_log_note
            is a synchronous line-buffered write."""
            try:
                from raman.core.crash_logging import crash_log_note
                crash_log_note(
                    f"segmenting: block={blk}px gpu={gpu} free_vram={vram/1e9:.1f}GB "
                    f"diameter={diam or 'auto'} "
                    f"flow={seg_knobs.get('flow_threshold')} "
                    f"cellprob={seg_knobs.get('cellprob_threshold')} "
                    f"image={W}x{H}")
            except Exception:
                _logger.debug("crash-log breadcrumb failed", exc_info=True)

        def _work(task):
            res = _cells_of_run(task)
            _link["against"] = _link_run_cells(res, _link["mask"])      # on the worker, not the UI thread
            if not isinstance(res, list):
                return res                                              # cancelled
            # ...and the finishing work, here too (seg_finish): ~24 s on the GUI thread for Well A1 before.
            try:
                ready = _sf.prepare(res, _nuclei_out, _snap, stop=cancel_ev.is_set,
                                    step=lambda k, n, text: task.report(("finish", k, n, text)))
            except Exception:                   # costs the speed only: the install then does it as before
                _logger.warning("the segmentation's finishing work failed on the worker; the install "
                                "computes it on the GUI thread", exc_info=True)
                ready = None
            # A Cancel answered at any moment before the install installs nothing — the last step included.
            return _seg.CANCELLED if (ready is _sf.CANCELLED or cancel_ev.is_set()) else (res, ready)

        def _cells_of_run(task):
            # FIRST thing on the worker thread, before anything that can take the process down.
            on_start = lambda: _seg_run_note(seg_knobs, diam, W, H)
            on_plan = lambda blk, gpu, vram: (_plan_note(blk, gpu, vram),
                                              task.report(("plan", blk, gpu, vram)))[0]
            progress = lambda done, total: task.report(("block", done, total))
            # NOT `or task.cancelled`: the Task is never cancelled by design, so that term is dead in
            # the happy path and a trap if anything ever cancels it — the job would stop while run_task
            # suppressed the callback that unlocks the UI.
            is_cancelled = cancel_ev.is_set
            on_region = lambda w, i, n, c: task.report(("region", w, i, n, c))
            on_dropped = lambda w, n: task.report(("dropped", w, n))
            if _model == "nucleus_seeded":
                from raman.imaging import fl_slots as _fls
                from raman.imaging.nucleus_seeded import segment_nucleus_seeded_regions
                on_start()
                return segment_nucleus_seeded_regions(
                    _np.asarray(_bf), _fls.shift_plane_to_bf(*_nuc_stain), (_regions if _by_region else None),
                    shapes=_shapes,
                    um_per_px=_seeded_upp, progress=progress,
                    on_region=(on_region if _by_region else None),
                    on_info=lambda w, info: task.report(("seeded_info", w, info)),
                    is_cancelled=is_cancelled, nuclei_out=_nuclei_out)
            if _model == "cyto3":
                # cyto3 can't run in this interpreter (cellpose 4) — hand the whole job to the cellpose-3
                # sidecar process. The raw _src + the enhance SPEC cross the boundary (the closure can't);
                # the child rebuilds the enhancement and runs the SAME segment_mosaic engine under cyto3.
                from raman.imaging import cellpose3_worker as _cp3w
                res = _cp3w.run_cellpose3_segmentation(
                    _cp3_py, _src, W, H, by_region=_by_region, regions=_regions, shapes=_shapes,
                    diameter=diam, knobs=seg_knobs, margin=margin, enhance=_enhance_spec,
                    on_start=on_start, on_plan=on_plan, progress=progress,
                    on_region=(on_region if _by_region else None),
                    on_dropped=(on_dropped if _by_region else None), is_cancelled=is_cancelled)
                return _seg.CANCELLED if res is _cp3w.CANCELLED else res
            if _by_region:
                return _seg.run_segmentation_by_regions(
                    _src, _regions, shapes=_shapes, diameter=diam, knobs=seg_knobs, margin=margin,
                    enhance=_enhance, on_start=on_start, on_plan=on_plan, progress=progress,
                    on_region=on_region, on_dropped=on_dropped, is_cancelled=is_cancelled)
            return _seg.run_segmentation_job(
                read_block, W, H, diameter=diam, knobs=seg_knobs, margin=margin,
                on_start=on_start, on_plan=on_plan, progress=progress, is_cancelled=is_cancelled)

        def _on_progress(msg):
            kind = msg[0]
            if kind == "plan":
                _on_plan(msg[1], msg[2], msg[3])
            elif kind == "region":
                _, well_id, index, count, n_cells = msg
                self._log(f"  {_unit.capitalize()} {well_id} ({index}/{count}): {n_cells} cell(s).")
                _prog["well"] = int(index)       # the next well, from its first step
                _prog["step"] = (_sf.seeded_step_text(0) if _seeded else "starting")
                if int(index) >= len(_order):
                    _prog.update(where="Finishing", step="starting")
                _show()
            elif kind == "finish":
                _, k, n, text = msg
                _prog.update(where="Finishing", step=f"step {k} of {n}: {text}")
                _show()
            elif kind == "seeded_info":
                _, well_id, info = msg
                self._log_seeded_info(info, (f"{_unit.capitalize()} {well_id}: " if well_id else ""))
            elif kind == "dropped":
                _, well_id, n = msg
                self._log(f"  {well_id}: {n} detection(s) outside the well's circle were dropped "
                          f"(the crop is the circle's box; its corners are not in the well).")
            else:
                done, total = int(msg[1]), int(msg[2])
                _prog["step"] = _sf.seeded_step_text(done) if _seeded else _sf.block_step_text(done, total)
                _show()

        def _teardown():
            """Release the UI lock and dispose of the dialog. Runs LAST, and exactly once."""
            self._seg_cancel = None
            _tick.stop()
            self._set_segmentation_running(False)
            try:
                # QProgressDialog.close() EMITS canceled() — verified, once per close. Without this
                # disconnect every successful run would log a cancellation and re-enter the cancel
                # path. reset() before close() is the same teardown the nucleus dialog uses.
                dlg.canceled.disconnect()
            except Exception:
                pass
            try:
                dlg.reset()
                dlg.close()
                dlg.deleteLater()
            except Exception:
                _logger.debug("closing the segmentation dialog", exc_info=True)

        def _on_done(res):
            # Result FIRST, lock released LAST: re-enabling the buttons before the cells are applied
            # would re-open the double-start window this lock exists to close. `finally` so the lock
            # is released even if applying the result raises.
            try:
                if res is _seg.CANCELLED or cancel_ev.is_set():      # ...or once the worker's result is queued
                    self._log("Segmentation cancelled.", color="red")
                    return
                _finish_ok(*(res if isinstance(res, tuple) else (res, None)))   # bare cells: none made
            finally:
                _teardown()

        def _on_error(exc):
            try:
                import traceback; traceback.print_exc()
                self._log(f"ERROR during segmentation: {exc}", color="red")
                # A failed run can leave the GPU model in a bad state; drop it so the next run
                # rebuilds rather than inheriting it.
                from raman.imaging.segment_mosaic import release_cellpose_model
                release_cellpose_model()
            finally:
                _teardown()

        def _on_cancel():
            """Ask the run to stop at the next block or step boundary — the finishing steps on the worker
            included, so a Cancel there leaves the session as it was. Deliberately does NOT unlock the UI:
            Cellpose still owns the GPU until the current block returns, and starting a second run
            while the first holds its allocation is the double-start that takes the process down."""
            if not cancel_ev.is_set():
                cancel_ev.set()
                self._log("Cancelling — stopping after the current step…", color="gray")
                _prog["cancelling"] = True
                _show()

        # What the finishing work depends on, read here on the GUI thread (seg_finish.launch_snapshot). Without
        # it nothing is made on the worker and the install computes as before: slower, never wrong.
        try:
            _snap = _sf.launch_snapshot(self, model=_model, one_well=_one,
                                        first_id=_next_cell_id(self._state) if _one else None)
        except Exception:
            _logger.warning("no launch snapshot for the segmentation's finishing work", exc_info=True)
            _snap = {}
        dlg.canceled.connect(_on_cancel)
        dlg.show()
        self._set_segmentation_running(True)
        # Un-grouped on purpose: group supersession calls cancel() on the previous task, and a
        # cancelled Task delivers no callbacks at all. The in-flight guard already prevents a second
        # run, so there is nothing for a group to supersede.
        self._seg_launches = getattr(self, "_seg_launches", 0) + 1   # a run started (Find More reads it)
        self._seg_task = _qt_worker.run_task(
            _work, on_done=_on_done, on_error=_on_error, on_progress=_on_progress,
            name="cell-segmentation",
            # Closing the window mid-run asks the job to stop at the next block boundary, and exit
            # then WAITS for it — the guarantee napari's thread_worker used to provide via
            # aboutToQuit -> waitForDone. Finalising the interpreter under a live CUDA call is its
            # own class of fatal error.
            on_quit=cancel_ev.set)

    def _segmentation_fl_plane(self):
        """The fluorescence plane "Segment on: Fluorescence" (or "Bright field + Fluorescence") hands
        Cellpose: the color chosen in "Fluorescence channel", shifted into the bright-field frame by that
        color's alignment offset (fl_slots.shift_plane_to_bf — the same x-dx, y-dy convention the
        readouts use), so the cells are cut where the operator aligned the fluorescence, not in the raw
        file frame. Returns the 2-D plane, or None after logging why (nothing chosen / not loaded)."""
        from raman.imaging import fl_slots as _fls
        choice = self._segmentation_fl_choice()
        return None if choice is None else _fls.shift_plane_to_bf(*choice)

    def _segmentation_fl_choice(self):
        """The GUI-thread half of :meth:`_segmentation_fl_plane`: ``(plane, (dx, dy))``, the chosen color's plane as
        stored (the session's own array, never written into) and its alignment offset, with what was chosen said in
        the log; or None after logging why. The other half, ``fl_slots.shift_plane_to_bf(plane, (dx, dy))``, copies
        the whole plane, so a nucleus-seeded run does it on its worker."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        combo = getattr(self, "_seg_fl_channel_combo", None)
        cid = combo.currentData() if combo is not None and combo.count() else None
        plane = _fls.plane(fl, cid) if cid is not None else None
        if plane is None:
            self._log("Segment on fluorescence needs a fluorescence image loaded first — add a color, "
                      "then choose it in 'Fluorescence channel'.", color="red")
            return None
        chosen = getattr(self, "_seg_fl_choice", None)
        if chosen is not None and chosen != cid:
            # The operator's color is not loaded in this well, so the dropdown fell back to another one.
            # Said in orange: a cell set cut from a different stain is not comparable with the last one.
            self._log(f"{_fls.channel_label(fl, chosen)}, the color chosen for segmentation, is not loaded "
                      f"— segmenting on {_fls.channel_label(fl, cid)} instead.", color="orange")
        dx, dy = self._fl_offset(cid)
        if round(dx) or round(dy):
            self._log(f"Segmenting on {_fls.channel_label(fl, cid)}, shifted by its alignment offset "
                      f"({int(round(dx)):+d}, {int(round(dy)):+d}) px into the bright-field frame.")
        else:
            self._log(f"Segmenting on {_fls.channel_label(fl, cid)}.")
        return plane, (dx, dy)

    def _segmentation_fl_source(self):
        """Which fluorescence plane "Segment on" handed Cellpose, for the method record (seg_params): the color
        shown in "Fluorescence channel", its stain name (display_name), and the alignment offset and rotation its
        plane was in. Called at launch right after :meth:`_segmentation_fl_plane` succeeded, on the GUI thread,
        so it describes that plane — a nudge or a re-pick while Cellpose runs must not rewrite the record."""
        from raman.imaging import fl_slots as _fls
        fl = self._state.get("fl") or {}
        cid = self._seg_fl_channel_combo.currentData()
        dx, dy = self._fl_offset(cid)
        return {"fl_cid": cid, "fl_name": _fls.display_name(fl, cid), "fl_offset": [int(dx), int(dy)],
                "fl_rot": int((_fls.channel(fl, cid) or {}).get("rot") or 0)}

    def _on_seg_fl_channel_chosen(self):
        """The operator picked a color in "Fluorescence channel": remember it as THE choice, apart from the
        dropdown's contents. A well swap, session open or bright-field load clears every color — emptying
        the dropdown for a moment — and re-adds the new well's colors Blue first, so a choice kept only in
        the dropdown came back as Blue while "Segment on:" stayed on Fluorescence, and the next Segment
        Cells ran on another stain. Wired to ``activated`` as well as ``currentIndexChanged``: deliberately
        re-picking the color already shown (a fallback) is a choice too."""
        combo = getattr(self, "_seg_fl_channel_combo", None)
        cid = combo.currentData() if combo is not None and combo.count() else None
        if cid is not None:
            self._seg_fl_choice = cid

    def _refresh_seg_fl_channel_combo(self):
        """Re-list the loaded colors in "Fluorescence channel" and show the row only when "Segment on:" uses
        fluorescence. Selects the operator's chosen color (``_seg_fl_choice``) whenever it is loaded — even
        after the list was emptied in between — else keeps the color shown, else the first loaded one; a
        fallback never replaces the choice. Signals blocked: a refresh is never an operator choice."""
        from raman.imaging import fl_slots as _fls
        combo = getattr(self, "_seg_fl_channel_combo", None)
        if combo is None:
            return
        fl = self._state.get("fl") or {}
        prev = combo.currentData() if combo.count() else None
        chosen = getattr(self, "_seg_fl_choice", None)
        combo.blockSignals(True)
        try:
            combo.clear()
            for cid in _fls.loaded_cids(fl):
                combo.addItem(_fls.channel_label(fl, cid), cid)
            idx = -1
            for want in (chosen, prev):
                if want is not None and idx < 0:
                    idx = combo.findData(want)
            combo.setCurrentIndex(idx if idx >= 0 else (0 if combo.count() else -1))
        finally:
            combo.blockSignals(False)
        combo.setEnabled(combo.count() > 0)
        row = combo.parentWidget()
        if row is not None:
            # Only with a colour to choose: Bright field + Fluorescence is the default, and an empty
            # disabled list under it while nothing is loaded would ask for a choice that does not exist.
            # Nucleus-seeded always needs its nuclear stain, whatever "Segment on" reads.
            _mc = getattr(self, "_seg_model_combo", None)
            _seeded = _mc is not None and _mc.currentData() == "nucleus_seeded"
            row.setVisible((_seeded or self._seg_input_combo.currentData() in ("fl", "both"))
                           and combo.count() > 0)

    def _on_flatfield_method_changed(self, *_):
        """Flat-field METHOD changed. Warn before the more-aggressive 'Local Patchy' is applied — it
        can absorb a real large-scale staining gradient — and revert to the safe default if declined.
        Then re-run the readouts (only) if flat-field is on and there is something to correct."""
        if self._ff_method_combo.currentData() == "local":
            from raman.app import dialogs
            if not dialogs.confirm(
                self,
                "Local Patchy follows patchy, multi-directional background variation, so it corrects "
                "uneven illumination more aggressively than Smooth Polynomial. If a real large-scale "
                "gradient in staining lines up with a background gradient, it can absorb part of that "
                "real signal — which would distort intensity-based sorting.\n\nSmooth Polynomial (the "
                "default) removes only a smooth vignette and is the safer choice.\n\nUse Local Patchy "
                "anyway?", destructive=True):
                _pi = self._ff_method_combo.findData("polynomial")   # revert to the safe default
                self._ff_method_combo.blockSignals(True)
                if _pi >= 0:
                    self._ff_method_combo.setCurrentIndex(_pi)
                self._ff_method_combo.blockSignals(False)
                return
        from raman.imaging import fl_slots as _fls
        if (self._chk_flatfield.isChecked() and self._state.get("mosaic_cells")
                and _fls.loaded_cids(self._state.get("fl") or {})):
            self._on_compute_readouts()

    def _on_flatfield_toggled(self, *_):
        """"Apply Flatfield Correction" toggled: the readout units change, so recompute every loaded
        Intensity color — but only once cells and at least one color are loaded (otherwise a no-op)."""
        from raman.imaging import fl_slots as _fls
        if self._state.get("mosaic_cells") and _fls.loaded_cids(self._state.get("fl") or {}):
            self._on_compute_readouts()

    def _on_compute_readouts(self):
        """Compute per-cell readouts for every LOADED color whose mode is Intensity, each from its own
        plane, with its own alignment offset and its own capture-scoped illumination model. The flat-field
        checkbox and method are global. Other colors' stored readouts, and Object-mode colors, are left
        exactly as they were (per-cid merge). A color whose compute raises keeps its earlier readouts but
        is marked failed (``readout_error`` on its record), so the indicator never shows ✓ for it."""
        from raman.imaging import fl_channels as _flc
        from raman.imaging import fl_slots as _fls
        cells = self._state.get("mosaic_cells") or []
        fl = self._state.get("fl") or {}
        if not cells:
            self._log("Segment cells first.", color="red")
            return
        loaded = _fls.loaded_cids(fl)
        if not loaded:
            _missing = [_fls.channel_label(fl, c) for c in _fls.present_cids(fl)]
            self._log("Load a fluorescence tiff into a color row first."
                      + (f" ({', '.join(_missing)}: file not found — add it again.)" if _missing else ""),
                      color="red")
            return
        if self._state.get("_readouts_running"):
            return                                   # ignore re-entrant calls
        chans = [cid for cid in loaded if _fls.measures_intensity(fl, cid)]
        if not chans:
            self._log("No loaded color is set to Intensity — set a color's mode to Intensity to compute "
                      "its readouts.", color="red")
            return
        _skipped = [_fls.channel_label(fl, cid) for cid in loaded if cid not in chans]
        if _skipped:
            # Said, not silent: a skipped color keeps readouts from an earlier compute (from before any cell
            # edit or flat-field change since), a cell added since has none, and its gate may still target.
            self._log(f"Not recomputed (Object mode): {', '.join(_skipped)} — earlier readouts, if any, are "
                      f"kept as they were. Set a color's mode to Intensity to compute it.", color="orange")
        # Computed on the MAIN thread on purpose. A background-threaded version
        # hard-crashed the app: numpy + matplotlib.path + scipy running on a Qt
        # worker thread isn't reliably safe and can segfault (no catchable
        # error). The busy dialog is shown + painted first so there is still a
        # visible indicator; the window may read "busy" during a long compute.
        flatfield_on = self._chk_flatfield.isChecked()
        method = self._ff_method_combo.currentData() or "local"
        # Route through the lazy rebuild, NOT the raw key. `cell_mask` is the term that removes cell
        # pixels from the background sample in `estimate_flatfield`; with None it silently skips
        # cell exclusion, so the illumination model is fitted over a background that still contains
        # every (bright, stained) cell and the divisor comes out inflated where cells are dense —
        # biasing the stored per-cell FL LOW exactly there. Those values are not display: they are
        # persisted onto each cell, joined onto the Raman art by id, drive the FL gating axis, and
        # are the continuous ML target. The checkbox tooltip also promises "cells excluded".
        #
        # This was the ONE direct reader of the key in this file — lines 509, 618 and 871 all use
        # the rebuild. It mattered little while the key was only ever empty on a fresh segmentation,
        # but `_apply_segmentation_result` now clears it deliberately, and its own last line tells
        # the operator the readouts are stale — i.e. prompts exactly the recompute that was degraded.
        self._state["_readouts_running"] = True
        self._mark_dirty()                            # per-cell FL readouts are a saved change
        self._show_loading("Computing per-cell readouts …")
        # AFTER the busy dialog: the rebuild is now the first expensive step (a full-mosaic int32
        # allocation plus a per-cell polygon rasterization), and the comment above promises the
        # indicator is painted first. It was briefly placed before it.
        labels = self._ensure_blank_labels()
        cmask = (labels > 0) if labels is not None else None
        _failed = []
        try:
            for cid_key in chans:
                ch = _fls.channels(fl).get(cid_key)
                name = _fls.channel_label(fl, cid_key)
                try:
                    # Keep BOTH the raw and the (optionally) flat-field-corrected readout, and record the
                    # modification — the raw is never discarded (data traceability). Each color brings
                    # its OWN plane, its OWN alignment offset (readouts sample at x-dx, y-dy; the
                    # flat-field lookup stays at the unshifted centroid — 2026-08-06) and its OWN
                    # capture-scoped illumination model: one color's model must never divide another
                    # color's intensities. A well cropped from a shared multi-well capture carries the
                    # model fitted over that whole capture; refitting per crop would leave the
                    # between-well illumination difference uncorrected. The ONE bright-field cell mask
                    # is shared by every color (built above via _ensure_blank_labels).
                    # The bright-field cell mask moved into THIS colour's plane frame before the flat-field
                    # fit reads it: with a non-zero alignment offset (the default since auto-align) the
                    # unshifted mask left a rim of every cell in the "background" (review 2026-10-02).
                    _off = self._fl_offset(cid_key)
                    _cm = (None if cmask is None else
                           _fls.shift_plane_to_bf(cmask, (-int(round(_off[0])), -int(round(_off[1])))))
                    raw, active, prov = _flc.compute_readouts_dual(
                        cells, ch["plane"], flatfield_on=flatfield_on, cell_mask=_cm, method=method,
                        field=ch.get("capture_field"), offset=_off, valid_box=ch.get("valid_box"))
                except Exception as _exc:
                    # Per color: earlier readouts (if any) stay, but the color is marked failed so the
                    # indicator and the export preview never present them as a current ✓.
                    ch["readout_error"] = f"{type(_exc).__name__}: {_exc}"
                    _failed.append(name)
                    self._log(f"ERROR computing {name} readouts: {_exc} — its earlier readouts, if any, "
                              f"are kept and marked failed.", color="red")
                    continue
                if prov["applied"] and prov.get("scope") == "capture":
                    self._log(f"{name}: flat-field corrected using the model fitted over "
                              f"the whole capture (comparable across its wells).", color="gray")
                elif prov["applied"]:
                    self._log(f"{name}: flat-field corrected (per image).", color="gray")
                elif flatfield_on:
                    self._log(f"{name}: flat-field skipped — too little background.", color="orange")
                # The alignment the values were sampled at: a later rotate/nudge of this color makes
                # them "out of date" (fl_slots.readouts_out_of_date) instead of silently current.
                # size_fit: how the file was brought to the bright field's size, so readouts measured on
                # a stretched near-same-size file (before 2026-10-01) report out of date once it is read
                # pixel-for-pixel ("canvas") instead.
                prov = dict(prov, rot=int(ch.get("rot") or 0),
                            offset=list(ch.get("offset") or [0, 0]),
                            size_fit=ch.get("size_fit"))
                for c in cells:
                    # Keyed by the color's FIXED slot cid, merged per cid: recomputing Green never
                    # touches Blue's or Red's stored values. `fl` = the active (corrected when applied)
                    # value the app uses; `fl_raw` = the always-preserved raw.
                    _id = c.get("id")
                    c.setdefault("fl", {})[cid_key] = active.get(_id)
                    c.setdefault("fl_raw", {})[cid_key] = raw.get(_id)
                fl.setdefault("readout_flatfield", {})[cid_key] = prov
                ch.pop("readout_error", None)
                vals = [v for v in active.values() if v == v]  # drop NaN
                if vals:
                    self._log(f"{name}: readout range [{min(vals):.1f}, {max(vals):.1f}] over "
                              f"{len(vals)} cells.")
        except Exception as _exc:
            self._log(f"ERROR computing readouts: {_exc}", color="red")
        finally:
            self._state["_readouts_running"] = False
            self._hide_loading()
        if _failed:
            self._log(f"Readouts failed for {', '.join(_failed)} — see the errors above. The other "
                      f"colors were computed.", color="red")
        self._refresh_readouts_indicator()
        try:                                          # the targeting gate selects by these readouts, and its
            self._refresh_export_preview()            # "out of date" / "failed" warning follows this compute
        except Exception as _pe:                      # display-only: never hide the readouts just computed
            self._log(f"Could not refresh the export preview: {_pe}", color="orange")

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

    def _show_nucleus_overlay(self, mask):
        """Draw the in-cell nucleus regions as a single filled+outlined vector
        path — fill and outline share the exact same full-res boundary, so they
        always coincide at any zoom. Auto-nuclei that fall entirely outside any
        cell border (aiSEGcell debris false-positives) are hidden; the raw mask
        in _state['nucleus_mask'] is untouched (analysis only tests in-cell
        points, so it is unaffected).

        The drawing itself is ``seg_finish.nucleus_overlay`` — the same function Segment
        Cells' worker runs, so a run's overlay is made off the GUI thread (2026-10-22)."""
        from raman.targeting.seg_finish import nucleus_overlay as _overlay
        self._put_nucleus_overlay(*_overlay(mask, self._nucleus_cell_footprint(),
                                            self._state.get("nucleus_manual_mask")))

    def _put_nucleus_overlay(self, disp, path, manual_path):
        """Put a drawn nucleus overlay on screen: the in-cell mask, the magenta path of the
        nuclei and, on top, the cyan path of the hand-drawn ones."""
        self._state["nucleus_mask_disp"] = disp
        self._nucleus_outline_item.setPath(path)
        self._nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
        self._nucleus_manual_item.setPath(manual_path)

    def _clear_nucleus_overlay(self):
        """Take every nucleus overlay down — the no-mask counterpart of
        _show_nucleus_overlay, which cannot serve that case because it contours
        the mask it is handed.

        Needed on the session LOAD path: _state is reused across every open, so
        without this a well with no nucleus mask would still show the previously
        loaded well's nuclei. Both paths are emptied rather than hidden, matching
        how the BF load drops the stale vector cell fills — an empty path cannot
        be re-shown wrongly by a later visibility toggle, whereas a hidden one
        still holds the old geometry. The two runtime overlays app_state
        documents as "rebuilt from nucleus_mask + interaction" go with it: the
        in-cell display mask, and the edit-mode selection whose white highlight
        only _draw_nuc_selection takes down."""
        from qtpy.QtGui import QPainterPath as _QPP_c
        self._state["nucleus_mask_disp"] = None
        self._state["nucleus_sel_mask"] = None
        self._nucleus_outline_item.setPath(_QPP_c())
        self._nucleus_manual_item.setPath(_QPP_c())
        self._nucleus_overlay_item.setVisible(False)   # legacy ImageItem fill unused
        self._draw_nuc_selection()

    def _on_segment_nuclei(self):
        from raman.imaging import nucleus_seg as _nuc
        from raman.core import qt_worker as _qw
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
        self._mark_dirty()                            # nucleus masks are saved data

        ckpt = _nuc.default_checkpoint_path()
        need_download = not ckpt.exists()
        from raman.app import dialogs as _dialogs
        if need_download:
            if not _dialogs.question(
                self,
                "The aiSEGcell nucleus model (~158 MB) is not downloaded "
                "yet. Download it now? (one-time)"):
                return
            self._log("Downloading aiSEGcell nucleus model (~158 MB)…")

        self._state["_nuc_seg_running"] = True
        self._nuc_status.setText("Segmenting nuclei…")
        dlg = _dialogs.make_progress(
            self, "Segmenting nuclei…", title="Segmenting nuclei",
            cancel_label=None, minimum=0, maximum=100)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)

        # Read on the MAIN thread, use on the worker: the label raster and the cell ids
        # are what the post-processing needs, and _ensure_blank_labels may rebuild the
        # raster from the vector cells (a UI-side operation).
        _labels = self._ensure_blank_labels()
        _cids = [int(c["id"]) for c in (self._state.get("mosaic_cells") or [])
                 if c.get("id") is not None]
        # The outlines as they are NOW (the very lists), for the cell<->nucleus link the worker derives.
        _link_cells = [{"id": int(c["id"]), "outline": c.get("outline")}
                       for c in (self._state.get("mosaic_cells") or []) if c.get("id") is not None]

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
            # `res` is (mask, per-cell status, quality) — all of it computed on the
            # worker (see _work), because on a 190-megapixel mosaic the two-pass
            # threshold, the cleanup and the quality measurement together cost ~10 s and
            # this slot runs on the UI thread.
            _mask, _cstat, _qual, _linked = res
            self._state["nucleus_mask"] = _mask
            self._state["nucleus_cell_status"] = _cstat
            # A whole new nucleus layer: every cell's own-nucleus record is re-derived from it (an exact
            # seeded record named the nuclei this layer has just replaced) — computed on the worker.
            self._apply_nucleus_links(_linked)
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
            # Say NOW whether this mask can carry a nuclear analysis. The same criteria
            # are re-measured by nucleus_confound when the Ask tab runs, but the operator
            # is at the microscope now and a mask that finds 2% of each cell is a reason
            # to change the acquisition, not something to discover weeks later.
            for _ln in _nuc.quality_lines(_qual):
                self._log(_ln, color="orange" if "NOT finding" in _ln else "gray")

        def _work(task):
            if need_download:
                _nuc.download_checkpoint(ckpt)
            _prob = _nuc.segment_nuclei_prob(
                bf, ckpt, progress=lambda f: task.report(float(f)))
            # Threshold 0.5, recover missed cells at a relaxed 0.3 within their
            # footprint, then the definitional cleanup (drop detections that lie in no
            # cell, fill closed outlines) and the quality measurement.
            # Quality is measured on the RAW model output, before the in-cell cleanup.
            # refine_nucleus_mask is `mask & (labels > 0)`, so measuring after it makes
            # `mask_outside_cells_fraction` structurally ~0 for ANY machine-produced mask --
            # it would report 1.6e-06 on a well whose true value is 0.465, and the criterion
            # would be unfalsifiable forever. That fraction is the sharpest evidence we have
            # that the model is firing on texture rather than on nuclei: out-of-cell objects
            # are the SAME SIZE CLASS as the kept ones (median 3.86 vs 4.86 um), and in-cell
            # detection density is only 8.2x that of bare substrate -- so if the same process
            # fires inside cells, a large share of the surviving mask is the same artifact.
            # Deleting those pixels is a location argument, not evidence, and it must not be
            # allowed to silence the measurement.
            _raw = _prob >= 0.5
            _quality = _nuc.mask_quality(_raw, _labels, _cids)
            if _labels is not None and _cids:
                _mask, _cstat = _nuc.coverage_two_pass(_prob, _labels, _cids,
                                                       hi=0.5, lo=0.3)
            else:
                _mask = (_raw if _labels is None else _nuc.refine_nucleus_mask(_raw, _labels))
                _cstat = {}
            # Each cell's own nucleus in the new layer (nucleus_link), against the outlines as they were
            # at launch: about a millisecond a cell, which on a large well is seconds the UI is spared.
            from raman.imaging import nucleus_link as _nl
            _nl.link_nuclei(_link_cells, _mask, only_ids=[c["id"] for c in _link_cells])
            return _mask, _cstat, _quality, _link_cells

        dlg.show()
        # Off-thread segmentation: on_progress drives the determinate dialog, on_done applies on the
        # main thread. A raise routes to on_done (no on_error given), which already handles
        # isinstance(res, Exception) — the same result as the old catch-and-emit. run_task keeps the
        # task alive until on_done fires (retiring the manual _nuc_seg_sig keep-alive).
        _qw.run_task(_work, on_done=_on_done, on_progress=_on_prog, name="nucleus-seg")

    def _render_cell_fills(self, measured, target, present):
        """Fill each cell's stored outline polygon by coverage status, as one
        vector QGraphicsPathItem per status colour. Crisp at any zoom (hugs the
        outline exactly), unlike the legacy strided-down RGBA overlay. Manual-
        excluded (purple, status 4) is always built; its visibility follows the
        'Excluded cells' toggle in _apply_layer_display."""
        from raman.imaging import cell_fill as _cfill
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

    def _resync_after_cell_edit(self, edited_ids=None, old_outlines=None):
        """Everything that hangs off the cell outlines, after a cell was drawn, redrawn or deleted.
        ``edited_ids``: the cells whose outline is new — their own-nucleus record is re-derived from the
        nucleus layer (a redrawn outline can take in or leave out nucleus pixels; nucleus_link).
        ``old_outlines``: the outlines the edit took away (a redrawn cell's previous one, a deleted cell's)
        — with the new ones, the region whose nuclei are re-judged: every cell holding part of a nucleus
        there is re-derived, because whose nucleus a shared nucleus is depends on every cell holding it."""
        if edited_ids or old_outlines:
            self._relink_nuclei(only_ids=edited_ids, around=old_outlines)
        try:
            from raman.imaging.fl_channels import outlines_to_labels as _o2l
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
        self._refresh_readouts_indicator()      # a drawn cell has no readout: "missing for 1 cell"
        self._refresh_export_gate_warning()

    def _commit_cell_draw(self, dx=None, dy=None):
        from raman.imaging import cell_edit as _ce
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
        _old_outlines = []
        if self._state.get("cell_draw_purpose") == "redraw":
            _sel = self._state.get("cell_edit_selected")
            _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
            if _tgt is None:
                self._log("No selected cell to redraw."); return
            _old_outlines = [_tgt.get("outline")]       # what it held before: re-judged below (nucleus_link)
            _tgt["outline"] = [[float(x), float(y)] for x, y in _verts]
            _tgt["x"], _tgt["y"] = _ce.polygon_centroid(_verts)
            _tgt["area_px"] = _ce.polygon_area(_verts)
            _tgt["provenance"] = "manual"
            # A flag about the nucleus stays; "nucleus fills its cell" was about the OLD outline.
            _keep = [r for r in str(_tgt.get("flag") or "").split("+") if r and r != "nucleus fills its cell"]
            if _keep:
                _tgt["flag"] = "+".join(_keep)
            else:
                _tgt.pop("flag", None)
            # Its nucleus record was for the OLD outline: dropped here, re-derived by the resync below.
            _tgt.pop("nucleus", None)
            _edited = _sel
            self._log(f"Redrew cell {_sel} (now manual).")
        else:
            # Past every id EVER used, not just the ones on screen: a cell a per-well run replaced is still
            # named by an audit row, a verdict or a spectrum. The high-water mark then holds it too.
            _nc = _ce.make_manual_cell(_verts, _next_cell_id(self._state))
            _rec = self._state.get("seg_params")
            if isinstance(_rec, dict):           # no record, no segmentation: no id was ever replaced
                self._state["seg_params"] = dict(_rec, last_cell_id=_nc["id"])
            _cells.append(_nc)
            self._state["cell_edit_selected"] = _nc["id"]
            _edited = _nc["id"]
            self._log(f"Added manual cell {_nc['id']} "
                 f"({len(_cells)} cells total).")
        self._resync_after_cell_edit(edited_ids=[_edited], old_outlines=_old_outlines)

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

    def _resync_after_nuc_edit(self, changed=None, relink=True, ready=None):
        """Rebuild the nucleus overlay (auto + cyan manual), relabel the Raman
        points against the edited mask, redraw the selection, and re-derive the
        spatial gates. Re-deriving matters: a hand-drawn nucleus VOIDS a prior
        "no_nucleus" exclusion, so the annotated cell must re-enter the acquisition
        point list + all analysis (the reverse-order twin of the annotate->exclude
        fix; without it the exclude->annotate order silently dropped the cell).

        ``changed`` (bool, the frame): the pixels the edit changed. Only the cells
        holding one, or part of a nucleus it touched, have their own-nucleus record
        re-derived (nucleus_link), so an untouched cell keeps its exact seeded record;
        without it, every cell lacking an exact record is re-derived (a new layer from
        a nucleus-seeded run). ``relink`` False: the caller has brought the link up to
        date itself (one well's nucleus-seeded run).

        ``ready`` (``seg_finish.Ready``, Segment Cells only): the link, the label image, the
        status and the overlay its worker made — each used while what it was made from is still
        the session's, else computed here as for any edit."""
        self._state["acquired_points_disp"] = None
        self._state["nucleus_point_disp"] = None
        if relink and not (ready is not None and ready.apply_links(self)):
            self._relink_nuclei(changed=changed)
        _nm = self._state.get("nucleus_mask")
        if _nm is not None:
            # Keep the per-cell nucleus status in sync with the EDITED mask, from the mask
            # itself (the probability map that seeded coverage_two_pass is gone by now). Without
            # this, a cell the segmentation called "none" that the user then hand-draws a nucleus
            # into would stay "none" and still be dropped by "Exclude cells with no nucleus".
            _labels = ready.labels_for(self) if ready is not None else None
            if _labels is None:
                _labels = self._ensure_blank_labels()
            _cids = [int(c["id"]) for c in (self._state.get("mosaic_cells") or [])
                     if c.get("id") is not None]
            if _labels is not None and _cids:
                from raman.imaging import nucleus_seg as _nucseg
                _prev = self._state.get("nucleus_cell_status")
                _st = ready.status_for(_nm, _labels, _cids, _prev) if ready is not None else None
                self._state["nucleus_cell_status"] = (
                    _st if _st is not None else _nucseg.status_from_mask(_nm, _labels, _cids, _prev))
            if not (ready is not None and ready.show_overlay(self, _nm)):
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
        from raman.imaging import nucleus_edit as _nue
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
        _changed = _poly                  # the pixels this edit changes, for the cell<->nucleus link
        if _redraw:      # remove the selected component first
            _sel = self._state.get("nucleus_sel_mask")
            if _sel is not None:
                _changed = _poly | _np.asarray(_sel, dtype=bool)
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
        self._resync_after_nuc_edit(changed=_changed)

    def _select_nucleus_at(self, x, y):
        from raman.imaging import nucleus_edit as _nue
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
        self._resync_after_nuc_edit(changed=_selb)
        self._log("Deleted the selected nucleus.")

    def _on_delete_cell(self):
        if self._cell_edit_locked():          # frozen outlines on a committed well (one-pass rule)
            return
        _sel = self._state.get("cell_edit_selected")
        _cells = self._state.get("mosaic_cells") or []
        _tgt = next((c for c in _cells if int(c.get("id", -1)) == _sel), None)
        if _tgt is None:
            self._log("Select a cell first (click it in edit mode), then Delete.")
            return
        _cells.remove(_tgt)
        self._state["cell_edit_selected"] = None
        # A nucleus it shared with a neighbour is the neighbour's now: re-judged (nucleus_link).
        self._resync_after_cell_edit(old_outlines=[_tgt.get("outline")])
        self._log(f"Deleted cell {_sel}.")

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
        if self._cell_edit_locked():          # frozen outlines on a committed well (one-pass rule)
            return
        if purpose == "redraw" and self._state.get("cell_edit_selected") is None:
            self._log("Select a cell first, then Redraw."); return
        self._state["cell_edit_mode"] = True
        if getattr(self, "_chk_cell_edit", None) is not None:   # the panel no longer builds it
            self._chk_cell_edit.setChecked(True)
        self._state["cell_draw_active"] = True
        self._state["cell_draw_purpose"] = purpose
        self._region_inprog["verts"] = []
        self._redraw_region_inprog()
        self._log("Click to add outline points; double-click to close.")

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

    def _toggle_nuc_edit(self, on):
        self._state["nucleus_edit_mode"] = bool(on)
        if on:
            for _m in (self._chk_exclude_mode, self._chk_region_mode, self._chk_include_mode,
                       self._chk_blank_mode, getattr(self, "_chk_cell_edit", None)):
                if _m is None:            # the cell-edit checkbox is no longer built
                    continue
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
        # Refuse to ARM on a committed well (one-pass rule) — arming re-opens the canvas route to
        # select→redraw/delete even with the buttons greyed out. One-way: DISARMING is never
        # refused, because it is the cancel path `_refresh_cell_edit_lock` itself calls.
        if on and self._cell_edit_locked():
            _chk = getattr(self, "_chk_cell_edit", None)
            if _chk is not None:
                _chk.setChecked(False)
            return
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
