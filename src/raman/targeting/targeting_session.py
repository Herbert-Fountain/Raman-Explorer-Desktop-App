"""targeting_session.py — TargetingWindow.SessionMixin: Session persistence: save/load the session .zip (dir, write/read, restore).

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.targeting.targeting_common import (
    default_opacity,
    _logger,
    _SESSION_SCHEMA_VERSION,
    _exclusions_log_bytes,
    SPREAD_MAX_POINTS_PER_CELL,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


def _clamp_pct(value, default) -> int:
    """A saved opacity as an int percent in 0..100; ``default`` when absent or unreadable."""
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return int(default)


def acquisition_settings(window) -> dict:
    """The acquisition settings the Targeting window holds now, under the session manifest's keys.

    Named ONCE because two writers record them: File > Save (``_save_session``) for the open session,
    and Save Slide Wells (``slide_bundle.write_well_bundle``) for every well cut from the slide, which
    starts from the settings the slide had when the button was pressed. The second used to write fixed
    numbers instead (Points per cell 1, Blanks 0, Integration 0 s, Accumulations 1, Laser power 0,
    Maximum cells per well 0), so every opened well silently collected one spectrum per cell at the raw
    centroid. ``_restore_params`` reads the same keys back on open.

    A module function taking the window rather than a method, so the save's test doubles (a
    ``MagicMock`` standing in for the window) still reach their spin boxes through it.
    """
    return {
        "blanks": int(window._blank_spin.value()),
        "points_per_cell": int(window._pts_per_cell_spin.value()),
        # The per-well sample size the run was bounded by (0 = every cell). Saved because the
        # per-well export route reopens a bundle per well: without it the box reverts to "All
        # cells" on every reopen, so whether a well was bounded would depend on the operator
        # retyping the number once per coverslip, and the session would hold no record that a
        # bound was ever in force.
        "max_cells_per_well": int(window._max_per_well_spin.value()),
        # The targeting accuracy limit (um) cells are held back by (2026-10-21, the operator's since then):
        # what the exports of this well were bounded by, kept with the other settings that bound a run.
        "accuracy_limit_um": float(window._accuracy_limit_spin.value()),
        # Acquisition provenance + time-estimate inputs (Target Setup
        # "Acquisition & time estimate" section).
        "laser_power_mw": float(window._laser_power_spin.value()),
        "acq_objective": window._acq_obj_combo.currentText(),
        "acq_integration_s": float(window._integration_spin.value()),
        "acq_accumulations": int(window._accum_spin.value()),
    }


def withdrawn_band_plan_sig(state):
    """The layout signature of a focal-band plan WITHDRAWN (a new accuracy limit or per-well sample) while its
    round has bands exported or collected — saved, so the next Compute Bands after a reopen still compares the
    new layout with it and audits and clears the per-band marks if the bands moved (review of 2026-10-21; the
    reopen used to lose it, and a band could then read as collected with other cells in it). None otherwise."""
    sig = state.get("_band_plan_sig")
    if state.get("band_plan") is not None or not sig:
        return None
    if not (state.get("bands_exported") or state.get("bands_collected") or state.get("band_npts")):
        return None
    return list(sig)


def _restored_band_accuracy(raw):
    """A saved ``band_accuracy`` record as the band plan writes it, or None when absent or not one: a rule this
    version knows, a positive finite limit, a yes/no answer and the held-back cell ids. Anything else reads as
    no record, which re-bands the well as one saved before the record was."""
    from raman.core import landmarks as _lmk_ba
    if not isinstance(raw, dict) or raw.get("rule") not in (_lmk_ba.ACCURACY_RULE, _lmk_ba.LEGACY_ACCURACY_RULE):
        return None
    try:
        lim = float(raw.get("limit_um"))
        held = sorted({int(i) for i in (raw.get("held_back") or [])})
    except (TypeError, ValueError):
        return None
    if not (0 < lim < float("inf")) or not isinstance(raw.get("include_low"), bool):
        return None
    return {"rule": raw["rule"], "limit_um": lim, "include_low": raw["include_low"],
            "answered": raw.get("answered") is True, "held_back": held}


def _with_per_well_records(parsed, rec):
    """``parsed`` (the slide-wide record read from ``rec``, or None) with the record of each well that was
    segmented again ON ITS OWN (``rec["per_well"]``), each checked the way the slide-wide one is. Kept when
    the slide-wide record is unreadable or absent — a slide whose only recorded run is one well's — together
    with ``last_cell_id``, the highest cell id ever issued, which keeps the next well's new ids unused. A well
    record that cannot be read is dropped, and that well then inherits the slide-wide record."""
    per = {}
    raw = rec.get("per_well") if isinstance(rec, dict) else None
    for well, r in (raw.items() if isinstance(raw, dict) else ()):
        try:
            per[str(well)] = dict(r, flow_threshold=float(r["flow_threshold"]),
                                  cellprob_threshold=float(r["cellprob_threshold"]))
        except (KeyError, TypeError, ValueError):
            _logger.debug("session carried an unusable record for well %r: %r", well, r)
    if parsed is None:
        if not per:
            return None
        parsed = {k: rec[k] for k in ("last_cell_id",) if rec.get(k) is not None}
    parsed.pop("per_well", None)
    if per:
        parsed["per_well"] = per
    return parsed


class SessionMixin(_Base):
    def _sessions_dir(self):
        """Dedicated folder where session bundles are saved / opened from.
        Created on demand. Lives under the project's data/targeting tree."""
        import os as _os
        d = _os.path.join(str(self._root), "data", "targeting", "sessions")
        _os.makedirs(d, exist_ok=True)
        return d

    def _write_session_zip(self, data):
        """Thin delegator to session_io.write_session_zip (roadmap E6)."""
        from raman.session import session_io as _sio
        return _sio.write_session_zip(data)

    # ---- unsaved-changes tracking + window title -------------------------------------------------
    # A lightweight "dirty" flag drives the title bar's saved/unsaved indicator. It is set by the
    # coarse user-edit handlers (via _mark_dirty) and cleared on a successful save or a fresh load
    # (via _mark_clean). Deliberately NOT hooked to AppState.__setitem__: that fires on internal
    # bookkeeping (rebuilds, refreshes, navigation) too and would flicker "unsaved" when nothing the
    # operator did actually changed the saved data.
    def _mark_dirty(self):
        """Record that the session has unsaved changes, count the edit, and refresh the title bar.

        The title is refreshed on EVERY dirtying edit, not only the first one. It used to be refreshed
        only when the flag was not already set, and ``_load_bf_async`` marks dirty BEFORE ``bf_img``
        exists — so that single refresh computed the title for a state with no image, the branch
        written for "an image in no file yet" was never reached, and the title went on reading "Saved"
        over an experiment folder holding nothing but its index while 25 cells and 3 blanks sat in
        memory (measured 2026-09-28). ``_update_window_title`` only touches the viewer when the text
        actually changes, so the unconditional call costs a few dict reads.

        **Not while dirty-marking is SUSPENDED** (``AppState.suspend_dirty``). The state's own hook has
        always honoured the suspension; this did not, so a widget's signal fired while a well was being
        PREPARED marked it dirty — measured 2026-10-02: opening an untouched well whose images were
        attached set the pixel-size spin box, its ``valueChanged`` reached here, and the well opened reading
        "Unsaved changes", so the next well click asked to save work nobody had done. Only the well swap's
        materialisation and the well reset suspend it, and the operator cannot edit during either.
        """
        _depth = getattr(self._state, "_dirty_depth", 0)
        if isinstance(_depth, int) and _depth > 0:
            return
        _note = getattr(self._state, "note_savable_edit", None)
        if callable(_note):                  # a plain-dict state stand-in has no counter
            _note()
        if not self._state.get("_dirty"):
            self._state["_dirty"] = True
        self._update_window_title()

    def _mark_clean(self):
        """Clear the unsaved-changes flag (successful save / fresh load) and refresh the title."""
        if self._state.get("_dirty") or self._state.get("_title_shown") is None:
            self._state["_dirty"] = False
            self._update_window_title()

    def _savable_revision(self):
        """:meth:`raman.core.app_state.AppState.savable_revision`, or ``None`` for a dict stand-in."""
        _rev = getattr(self._state, "savable_revision", None)
        return _rev() if callable(_rev) else None

    def _mark_clean_if_unedited(self, since) -> bool:
        """Clear the unsaved-changes flag ONLY if nothing savable was written since ``since``.

        ``since`` is what :meth:`_savable_revision` read when a save gathered its data. A save writes
        what it gathered, so an edit that arrived afterwards is NOT in that file: clearing the flag for
        it would be the app saying "Saved" about work on disk nowhere, and the next well swap would
        then discard it without asking (measured 2026-09-28: a 4th blank placed during the write
        existed in no file and was gone with no warning). Returns True when the flag was cleared.
        """
        if self._savable_revision() != since:
            return False
        self._mark_clean()
        return True

    def _settle_launch_state(self):
        """Clear the dirty flag left by construction-time defaulting, so a freshly launched app does
        not claim unsaved changes before the operator has touched anything.

        Seeding a default is not an edit, but some of those defaults live under savable keys (the
        ``"fl"`` glue dict is seeded with ``setdefault`` during panel construction, and ``"fl"`` is in
        ``SAVABLE_KEYS``), so the shared-state hook fires and the title reads
        "Untitled session — Unsaved changes" on launch. A title that lies the moment the window opens
        is a title nobody reads afterwards.

        Only a launch with **nothing open** is provably clean. If a session is already named, its flag
        was set by the load/save path and is not ours to clear.
        """
        if self._state.get("session_path"):
            return
        self._mark_clean()

    def _update_window_title(self):
        """Set the napari window title.

        With an experiment open the EXPERIMENT is the document and the session is a well inside it::

            Raman Cell Explorer — Plate A Experiment
            Raman Cell Explorer — Plate A Experiment — Well A3 — Unsaved changes

        With a well open the indicator describes that well's SESSION. With no well open it describes
        the EXPERIMENT's own last write, which happens on every edit — "Saved" once the index is
        written, "NOT SAVED" if that write failed — rather than staying silent and leaving the operator
        to guess whether their typing landed. The well's
        bundle filename is deliberately not shown: inside an experiment ``wells/A3.zip`` is an
        implementation detail, and the operator is looking for the plate they named.

        Without an experiment the historical single-session form is unchanged::

            Raman Cell Explorer — <session file> — <Saved | Unsaved changes>
            Raman Cell Explorer — Untitled session — Unsaved changes
            Raman Cell Explorer
        """
        import os as _os
        _v = getattr(self, "_viewer", None)
        if _v is None:
            return
        _p = self._state.get("session_path")
        _dirty = bool(self._state.get("_dirty"))
        _exp = self._state.get("experiment_name")
        _well = self._state.get("active_well_id")
        if _exp:
            _parts = [str(_exp)]
            if _well:
                _parts.append(f"Well {_well}")
                _parts.append("Unsaved changes" if _dirty else "Saved")
            elif self._state.get("experiment_saved") is False:
                _parts.append("NOT SAVED")
            elif (self._state.get("bf_img") is not None
                  and (_dirty or not self._state.get("_slide_session_path"))):
                # An image with no well open (a slide, or one not filed yet) is in NO file until Save
                # As — saving its wells does not store the slide itself — so "Saved" would be false.
                # It is in a file of THIS experiment only once a slide session of it holds it, which is
                # what ``_slide_session_path`` records (set by the floppy's save and by Open Slide,
                # cleared by every fresh bright-field load). Without that second half the title read
                # "Saved" for a folder holding only its index whenever some OTHER save — a standalone
                # session zip written beside the experiment — had cleaned the flag (measured
                # 2026-09-28, the `mid` scenario).
                _parts.append("Unsaved changes")
            elif self._state.get("experiment_saved") is True:
                _parts.append("Saved")
            _title = "Raman Cell Explorer — " + " — ".join(_parts)
        elif _p:
            _title = (f"Raman Cell Explorer — {_os.path.basename(_p)} — "
                      f"{'Unsaved changes' if _dirty else 'Saved'}")
        elif _dirty:
            _title = "Raman Cell Explorer — Untitled session — Unsaved changes"
        else:
            _title = "Raman Cell Explorer"
        if self._state.get("_title_shown") == _title:
            return              # unchanged: _mark_dirty refreshes on every edit, so this is the norm
        self._state["_title_shown"] = _title
        try:
            _v.title = _title
        except Exception:
            _logger.debug("updating the window title failed", exc_info=True)

    def _save_session(self, save_as=False, *, into=None):
        """Save the session: to its own file (asking for a name only the first time, or on Save As), or —
        with ``into`` — to a file an EXPERIMENT names, decided off the UI thread.

        ``into`` (the floppy's slide save, :class:`raman.app.slide_files.SlideSave`) has
        ``busy_label``, ``prepare(data)`` and ``done(result_or_exception)``. Nothing is asked; the data is
        gathered here exactly as for any save, then ``prepare`` runs ON THE WORKER before the write: it
        names the file from the image's content, refuses an overwrite that would lose work, keeps the
        images once in the experiment and turns them into references (``data["zip_path"]`` is set
        there). ``done`` runs on the UI thread afterwards and decides whether the title may read Saved
        (only once everything the floppy saved has landed, and only if nothing was edited while the
        write ran — ``into.gathered_revision``, stamped below). One writer of the session format either
        way.
        """
        from raman.app import dialogs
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

        # Re-save to the file this session already has, without re-prompting — the operator names it
        # once. Prompt only for the FIRST save (no name yet) or an explicit Save As. ``session_path`` is
        # set on load (_read_session) and, now, after a successful save (_on_done), so it persists across
        # re-saves within a run.
        _existing = self._state.get("session_path")
        from raman.session.experiment_store import in_slides_folder as _in_slides
        if into is None and _in_slides(_existing):
            # After a slide save or Open Slide the session's file is the experiment's slide file, and it
            # survives a new bright field. Only the floppy writes there (named from the image, images by
            # reference, never over work not on screen), so this save asks for a place of its own.
            _existing = None
        from raman.app.work_in_an_experiment import holds_its_own_image as _its_own_image
        if (into is None and _existing and self._experiment_on_the_bus() is None
                and not _its_own_image(self._state)):
            # NOT ANOTHER IMAGE'S FILE (review 2026-10-02). The session's file name survives a new bright
            # field, so with no experiment open the next well's tiff loaded over a loose "Well A1
            # loose.zip" was written over it on the next Save — no question, A1's saved session gone, and
            # the only line "Saved session → Well A1 loose.zip". The file holds another image, so this
            # save asks for a name of its own, defaulting to THIS image's. Inside an experiment the save is
            # aimed at the open well's bundle on purpose, and the floppy decides that case.
            self._log(f"{_os.path.basename(str(_existing))} holds another image, so this image is saved "
                      f"as a new file — choose its name.", color="orange")
            _existing = None
        if into is not None:
            path = None                     # named on the worker, from the image's content (prepare)
        elif save_as or not _existing:
            _stem = _os.path.splitext(
                self._state.get("bf_orig_name") or _os.path.basename(bf_path))[0]
            _default = (_existing
                        or _os.path.join(self._sessions_dir(), f"{_stem or 'session'}.zip"))
            path = dialogs.get_save_file(
                self, "Save session", start_dir=_default, filt="Session bundle (*.zip)")
            if not path:
                return
            if not path.lower().endswith(".zip"):
                path += ".zip"
            if _in_slides(path):
                _msg = ("Nothing was saved: that is the experiment's slides folder, which holds each "
                        "slide's own session and is written only by Save (the floppy), so a saved slide "
                        "is never replaced by work that is not on screen and its images are never stored "
                        "twice. Choose a place outside the slides folder.")
                self._log(_msg, color="orange")
                dialogs.warn(self, _msg)
                return
        else:
            path = _existing

        # ---- Gather everything on the MAIN thread (widgets + state) -------
        # The big original-file reads + zip compression run on a worker, so
        # the SHA-256s (which require reading the ~1 GB originals) are filled
        # in there; we leave them None here.
        # (landmark stage coords are saved in the manifest 'landmarks' below)
        bf_ext = _os.path.splitext(bf_path)[1].lower() or ".png"
        bf_stored = "bright_field" + bf_ext
        # A well cut from a slide whose image is KEPT ONCE in its experiment folder (schema 5) is saved
        # back into that experiment as the same reference, never as a fresh copy of the whole capture;
        # saved anywhere its reference would not reach (a Save As out of the experiment) it embeds the
        # bytes as before, so that bundle stands alone. shared_capture.reference_holds decides both.
        from raman.session import shared_capture as _shc
        _bf_kept = self._state.get("bf_shared") or {}
        _bf_ref = (_bf_kept.get("ref")
                   if path and _shc.reference_holds(path, _bf_kept.get("ref"), bf_path) else None)

        # Fluorescence (schema v4): one manifest entry per color the session holds — loaded OR
        # metadata-only — so each color's name, mode, alignment and readout provenance survive even
        # when its file is gone; one embedded member per color whose file is still on disk. Each
        # entry's filename is the color's ORIGINAL name, never the basename of its path (after a
        # reopen that path is a session-scratch extract). The builder is Qt-free and unit-tested.
        from raman.session import session_io as _sio_fl
        _fl_block = _sio_fl.fl_save_block(self._state.get("fl"), target_zip=path)
        _references = _bf_ref is not None or any(e.get("shared") for e in _fl_block["channels"])
        for _flw in _fl_block["warnings"]:
            self._log(f"⚠ {_flw}", color="orange")

        from raman.core import sample_pts_cache as _spc_s
        _sample_pts_blob = _spc_s.serialize(          # current-N layer + sig + layout variant
            self._state.get("sample_pts_cache") or {},
            int(self._pts_per_cell_spin.value()), self._state.get("mosaic_cells"),
            variant=self._sample_points_variant())
        from raman.core import app_state as _app_state
        # The display orientation + bg-subtract flags round-trip through the typed
        # DisplayState (one place for the view_rot % 360 + bool normalization).
        _disp_state = _app_state.DisplayState.from_dict(self._state)
        display_manifest = {
            "bf_visible": bool(self._tgl_bf.isChecked()),
            # Per color {cid: {"visible", "bc", "opacity"}} (schema v4; opacity per color since 2026-09-22).
            **self._fl_display_manifest(),
            "bc": {"bf": list(self._bc_vals["bf"])},
            "bf_opacity": int(self._opacity_pct("bf")),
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
            # The two slide-wells ticks, so a slide reopened from its saved session is as it was left:
            # outlines locked after segmenting (a drag then pans instead of moving a well and re-filing
            # its cells), and whether each well is segmented on its own. A bright-field load resets both.
            **self._well_ticks_manifest(),
            # What the Imaging objective / Camera binning / Zoom boxes and Expected wells read, so a
            # reopened slide does not show "20x" beside the 10x scale it restored (display only: the
            # scale itself is image_um_per_px + its source, restored by _restore_image_scale).
            **self._imaging_controls_manifest(),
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
            # Saved Field-Reconstruction (Optimal Sensor Placement) result: the accuracy-vs-N
            # deliverable table + plateau/knee + precision + strategy comparison + params/provenance,
            # so the sampling-budget result is traceable and reproducible from the session.
            "field_reconstruction_result": self._state.get("field_reconstruction_result"),
            # Saved Ask-tab Compare results (list of provenance-stamped, JSON-
            # friendly per-wavenumber records) so plain-language comparisons are
            # traceable and reproducible from the session.
            "ask_results": list(self._state.get("ask_results") or []),
            # Saved Machine Learning runs (the ML window's leaderboard/registry): a list of JSON run
            # records (model, target, metrics, registered flag, provenance) so the leaderboard survives
            # a session save/load, mirroring ask_results.
            "ml_runs": list(self._state.get("ml_runs") or []),
            # Experiment/plate metadata entered in the Experiment tab (name + plate defaults + per-well
            # overrides; JSON-friendly, from experiment.experiment_meta_dict) so the entered design
            # parameters survive a session save/load — same unrouted-savable pattern as ml_runs.
            "experiment_meta": dict(self._state.get("experiment_meta") or {}),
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
            # The PLANNED PIXEL of every point the band exports wrote, keyed by the canonical export
            # point name, plus the segmentation those points were planned against. Persisted because
            # acquisition spans sittings: a band exported today is measured overnight and loaded back
            # tomorrow, and without these the returned spectra would arrive with no positions -- which
            # is the state every round collected before 2026-09-23 is in. JSON-native.
            "exported_point_px": {str(k): [float(v[0]), float(v[1])] for k, v in
                                  (self._state.get("exported_point_px") or {}).items()},
            "exported_point_seg": self._state.get("exported_point_seg"),
            # ...and HOW each exported cell's points were placed (2026-10-02): the layout per cell (the A–G
            # rules, or the older spread layout) with its parameters, the QC choice and the nucleus layer's
            # signature. Reopening stamps the A–G cells from it, so no replay ever re-places them with the
            # old sampler (raman.targeting.point_layout). JSON-native.
            "exported_point_layout": dict(self._state.get("exported_point_layout") or {}),
            # "Include Points That Fail QC" (default off), so a reopened session plans what it planned.
            "points_include_failed": bool(self._include_failed_points()),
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
            # Per-cell collection focus-Z: the band-centre set-Z each cell was exported/collected at,
            # so which focus-Z a cell was measured at is stored as data (never re-derived from a band
            # index that a later z0 shift renumbers). JSON-native {str(cell_id): float(z_um)}.
            "cell_collect_z": {str(k): float(v) for k, v in
                               (self._state.get("cell_collect_z") or {}).items()},
            # The round's last export by NAME and band ({"file", "band"}): after a reopen point_list_path
            # is a temp copy, and Export Remaining Targets names its list after this (2026-10-20).
            "last_point_list": self._state.get("last_point_list") or None,
            # Every coordinate file written (export_record) and the cells whose kept spectra are from an
            # all-cells run — so a reopened well still tells an all-cells result from a band's.
            "exported_cell_files": list(self._state.get("exported_cell_files") or []),
            "cells_measured_at_one_focus": sorted(
                int(i) for i in (self._state.get("cells_measured_at_one_focus") or ())),
            # Display-only collected-band snapshot for a single-round / legacy well that has no per-round
            # AcquisitionSession (the multi-round path carries its geometry in the session instead). A
            # JSON-native band_plan_snapshot; may be flagged reconstructed. Absent -> None -> normal
            # live band list. Kept off the acquisition-session path so it never reclassifies the well as
            # committed (which would invalidate calibration + make orphan cells fatal in analysis ingest).
            "collected_band_snapshot": self._state.get("collected_band_snapshot") or None,
            # The accuracy setting the focal bands were banded under — rule, limit, the operator's answer to
            # "Include them anyway?" and the cells the limit held back (2026-10-21) — so a reopen re-bands the
            # same cells without asking again.
            "band_accuracy": self._state.get("band_accuracy") or None,
            # The layout of a band plan withdrawn mid-round, so a reopen's next Compute Bands still checks it.
            "withdrawn_band_plan_sig": withdrawn_band_plan_sig(self._state),
        }

        # The image scale IN FORCE, and where it came from — saved so a reopen puts back that scale and
        # no other (_restore_image_scale). Never as the landmark fit (um_per_px).
        # A wells scale is saved as its SOURCE only WHEN THIS MANIFEST CAN RE-DERIVE IT — a stated well
        # diameter over a RULER on the image reproduces the number exactly, so it lives in one place.
        # When it cannot, the number is saved too: a well cut from a PDMS slide carries the slide's
        # wells scale, and without the number a well opened, saved and reopened lost the slide's scale
        # (Remove Debris then refused, or converted its 450 µm² cutoff at another scale).
        #
        # The ruler is what ``_apply_well_geometry_scale`` divides the millimetres by, so all four parts
        # of it are required here: a well_geometry scale, a stated diameter, the circles, AND a FITTED
        # mean radius (``_fitted_mean_radius``). A cut well has the first three and not the fourth — its
        # bundle carries its own circle but no ``slide_regions``, so the reopened well has no region row
        # and no fitted circle, and the millimetres have nothing to divide. Measured on a real window at
        # a derived 0.9322 µm/px: well B2 saved with the diameter it inherited from its slide reopened at
        # no scale at all. Since the diameter travels into every cut well (slide_bundle), the radius is
        # the only part of the test that tells a slide from a well cut out of it.
        from raman.imaging import image_scale as _iscale_save
        from raman.session import image_layout as _img_layout_save
        from raman.imaging.image_scale import SCALE_SOURCE_WELL_GEOMETRY as _WELL_SRC
        _img_src = self._state.get("image_um_per_px_source")
        _img_upp = self._state.get("image_um_per_px")
        _rederivable = (_img_src == _WELL_SRC
                        and float(self._slide_wells_diameter_mm.value()) > 0
                        and bool(self._state.get("slide_region_wells"))
                        and self._fitted_mean_radius() is not None)
        _img_upp = None if (_img_upp is None or _rederivable) else float(_img_upp)

        manifest = {
            "schema_version": (_shc.REFERENCE_SCHEMA_VERSION if _references
                               else _SESSION_SCHEMA_VERSION),
            "app": "raman_cell_explorer.targeting_setup",
            "created": _dt.datetime.now().isoformat(timespec="seconds"),
            "bright_field": {
                "filename": self._state.get("bf_orig_name") or _os.path.basename(bf_path),
                "stored_as": None if _bf_ref else bf_stored,
                # Filled by the worker for an embedded file; a kept file's is its recorded one.
                "sha256": _bf_ref["sha256"] if _bf_ref else None,
                "shape": list(self._state["bf_img"].shape),
                **({"shared": dict(_bf_ref)} if _bf_ref else {}),
            },
            "landmarks": [
                {"label": lm.get("label"),
                 "pixel": (list(lm["pixel"]) if lm.get("pixel") else None),
                 "stage": (list(lm["stage"]) if lm.get("stage") else None),
                 "z": lm.get("z")}     # focus Z round-trips (restore coerces it)
                for lm in self._state["landmarks"]],
            "pixel_size_um": float(self._pxsz_spin.value()),
            # THE LANDMARK FIT'S SCALE, and the only manifest key that means it. `pixel_size_um` above
            # is the hidden pixel-size WIDGET, which the fit never touches and which ships at
            # image_scale.PIXEL_SIZE_DEFAULT_UM = 0.363 — so on Herb's well A5 a bundle holding 20
            # complete landmarks that fit at 1.5182 µm/px recorded 0.363 as its pixel size and NO fitted
            # scale at all. Every area in that well was then computed at the objective's 0.754884,
            # 4.04x too small, and the debris rule's 450 µm² floor was applied as 1821 µm², which
            # discarded 231 real objects (measured 2026-09-23). Written from the STATE and never from a
            # widget, so a placeholder can never land in a field that means "measured".
            "fit_um_per_px": _iscale_save.fit_scale(self._state),
            # WHAT THE OPERATOR SAID THIS IMAGE IS: one already-cropped well, or a slide holding several
            # coverslips (raman.session.image_layout). One string, and the reason a reopened well bundle
            # knows it IS one well without re-deriving that from four pieces of state nobody can see —
            # the 2026-09-28 report, where the same gesture filed correctly on one route and as an
            # unfiled slide on another. Additive: a bundle written before the question existed carries
            # no key, restores to "never answered", and classifies exactly as it always did.
            "image_layout": _img_layout_save.answer_in(self._state),
            # Blanks, points per cell, the per-well sample size and the acquisition provenance, named
            # once for this save and for Save Slide Wells (see acquisition_settings).
            **acquisition_settings(self),
            "focal_tile_um": int(self._focal_tile_spin.value()),
            # Only a path the operator chose (Browse or typed); "" otherwise. Provenance only — a reopen
            # never restores it (_restore_params). Storing the PLACEHOLDER here recorded
            # "output/point_list.csv" in 22 real bundles as if somebody had picked it.
            "output_csv": self._out_csv_edit.text().strip(),
            "avg_cell_diam_px": self._state.get("avg_cell_diam_px"),
            # The Cellpose settings that produced mosaic_cells. Saved with the cells because they are
            # part of the method: a well reopened without them shows Cellpose's defaults over cells
            # made at something else entirely, which misreports what was done AND made "Find More
            # Cells" step backwards (measured: 9941 cells replaced by 6059).
            "seg_params": self._state.get("seg_params"),
            # The multi-coverslip split: {well_id: (x, y, w, h)} in PARENT pixels. JSON has no tuples,
            # so it round-trips as lists; every consumer indexes [0..3] rather than unpacking a tuple
            # type, and capture_split coerces with int()/float() at the boundary.
            "slide_regions": self._state.get("slide_regions") or None,
            # Each region's SHAPE, when it has one: {well_id: {"kind": "circle", cx, cy, r, fit,
            # detector}}. A sibling of slide_regions rather than a fifth roi number, because
            # well_source._roi_tuple refuses a 5-element roi and assign_regions cannot unpack one.
            # Additive: no schema bump (_SESSION_SCHEMA_VERSION is bumped only when the READER has to
            # branch, as it does for v4's per-colour fluorescence), and a session without this key
            # restores to {} = "every region is a rectangle".
            "slide_region_wells": self._state.get("slide_region_wells") or None,
            # The well diameter the operator STATED, in millimetres (the Slide Wells entry). The µm/px
            # derived from it is NOT saved: it is re-derived on reopen from these millimetres over the
            # circles above, which reproduces the same number exactly. Without the entry that re-derive
            # happened at the 6.00 mm default instead, silently rescaling every cell area on the slide.
            # 0.0 is the entry's "Not set" (WELL_DIAMETER_MM_NOT_SET): it reopens to no wells scale.
            "well_diameter_mm": float(self._slide_wells_diameter_mm.value()),
            # ...and WHETHER that scale was the one in force. The entry alone cannot say: it stays set
            # beside the objective the operator re-picked, and it carries over from the previous image
            # with nothing using it. Measured without these two keys, both reopened with the wells in
            # force — 0.7549 µm/px became 0.9244 (every area x1.50), and a slide with no scale got one.
            "image_um_per_px_source": _img_src,
            "image_um_per_px": _img_upp,
            # The origin this session's landmark PIXELS are relative to, when its image is a crop of a
            # larger capture. Carried through the ordinary save too: a slide well reopened, edited and
            # re-saved would otherwise come back with no origin, and the frame interlock would then
            # apply to landmarks that legitimately sit outside its crop.
            "crop_origin": self._state.get("crop_origin") or None,
            "roi_source": str(self._cfg.get("targeting", {}).get("roi_source", "polygon")),
            "scan": (
                {"filename": _os.path.basename(self._state["scan_path"]),
                 "stored_as": "scan.csv"}
                if (self._state.get("scan_path") and _os.path.exists(self._state["scan_path"]))
                else None
            ),
            "fluorescence_channels": _fl_block["channels"],
            "fl_gate_channel": _fl_block["gate_channel"],
            "display": display_manifest,
            # Cross-session re-acquisition: the monotonic session revision (bumped on a round commit;
            # 0 for a fresh well). read_session exposes it so a later commit can arm the concurrent-
            # write guard (crit-5).
            "revision": int(self._state.get("_session_revision") or 0),
            # Optimal Sensor Placement experiment (§5): the self-describing, JSON-native block
            # (grid config + selected cells + the one constant set_z + the generated grid geometry +
            # seg/labels signatures). Rides in the manifest — no array member needed (it is tiny). None
            # when no experiment exists; _restore_sensor_placement clears any prior session's block first.
            "sensor_placement": self._state.get("sensor_placement"),
        }

        # Per-cell table → CSV string (fast, pure data; done on main thread).
        mosaic_cells_csv = None
        _mc = self._state.get("mosaic_cells")
        if _mc:
            import csv as _csv_mc, json as _json_mc
            # The header and the two debris-evidence fields come from slide_bundle, which is the OTHER
            # writer of this same member. Each used to spell the columns out for itself, which is how
            # the debris metrics and policy could be added to a cell and reach neither writer.
            from raman.session.slide_bundle import CELL_COLUMNS as _CELL_COLUMNS
            from raman.session.slide_bundle import debris_columns as _debris_columns
            from raman.session.slide_bundle import nucleus_column as _nucleus_column
            _mcb = _io.StringIO()
            _wm = _csv_mc.writer(_mcb)
            _wm.writerow(list(_CELL_COLUMNS))
            for _c in _mc:
                _ol = _c.get("outline")
                _ol_s = _json_mc.dumps(
                    [[round(float(px), 2), round(float(py), 2)]
                     for px, py in _ol]) if _ol else ""
                _fl_s = _json_mc.dumps(_c.get("fl")) if _c.get("fl") else ""
                # fl_raw: the ALWAYS-preserved uncorrected readout (never discarded, even
                # when fl above is flat-field corrected). Empty for pre-fl_raw sessions.
                _flr_s = _json_mc.dumps(_c.get("fl_raw")) if _c.get("fl_raw") else ""
                _wm.writerow([_c.get("id"), f"{_c['x']:.1f}",
                              f"{_c['y']:.1f}", _c.get("area_px", ""),
                              _ol_s,
                              "true" if _c.get("excluded") else "false",
                              _c.get("excl_reason", ""),
                              _fl_s, _flr_s,
                              _c.get("provenance", "auto"),
                              *_debris_columns(_c),
                              _c.get("flag", ""),
                              # the cell's own nucleus (nucleus_link), so the link survives a reopen
                              _nucleus_column(_c)])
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

        # Saving IS committing: fold an open round in BEFORE the data dict is built, so its cells and
        # its round tag reach disk together. No draft -> no-op.
        self._fold_draft_round()
        _plp = self._state.get("point_list_path")
        _sp = self._state.get("scan_path")
        _bpx = self._state.get("blank_px")
        from raman.analysis import cell_spectra_figure as _csf_save
        data = {
            "zip_path": path,
            "manifest": manifest,
            "bf_path": None if _bf_ref else bf_path, "bf_stored": bf_stored,
            "fl_members": _fl_block["members"],
            "labels": self._state.get("labels"),
            "nucleus_mask": self._state.get("nucleus_mask"),
            "nucleus_manual_mask": self._state.get("nucleus_manual_mask"),
            "point_list_path": (_plp if (_plp and _os.path.exists(_plp)) else None),
            "scan_path": (_sp if (_sp and _os.path.exists(_sp)) else None),
            # This well's audit trail as it is now — read here, on the main thread, so the save bundles the
            # rows written before it was pressed and none written while its worker runs (2026-10-21).
            "exclusions_log_bytes": _exclusions_log_bytes(self._state),
            # ...and the other wells' rows a repair moved out of it, kept verbatim (exclusion_log_repair).
            "exclusions_log_foreign_bytes": self._state.get("exclusions_log_foreign"),
            "stitch_plan": (self._state.get("stitch")
                            if (self._state.get("stitch")
                                and self._state["stitch"].get("plan")) else None),
            "mosaic_cells_csv": mosaic_cells_csv,
            "gates": _fl_block["gates"] or None,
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
            "tsne_animation": self._state.get("tsne_animation") or None,
            # The Cell Spectra Figure tab's settings, read through the feature's own accessor so the
            # key is spelled in one place (cell_spectra_figure.STATE_KEY) rather than here as well.
            "cell_spectra_figure": _csf_save.settings_in(self._state) or None,
            "tsne_gifs": self._state.get("tsne_gif_store") or None,
            "results_emb_path": results_emb_path,
            "results_snapshot": results_snapshot,
            "results_csv": results_csv,
            # Acquired banded Raman data (per-cell means + per-point spectra),
            # passed as the in-memory MergedResult so _write_session_zip can
            # bundle it INTO the zip (self-contained) — even if the external
            # merged_per_cell_spectra.npz was moved/deleted. Was previously only
            # referenced by external path, which silently lost the data.
            "band_results": self._state.get("band_results"),
            # Cross-session re-acquisition metadata (persisted alongside the band results).
            "acquisition_sessions": self._state.get("acquisition_sessions") or [],
            "calibration_records": self._state.get("calibration_records") or [],
            "round_backgrounds": self._state.get("round_backgrounds") or {},
            # A round commit passes the loaded revision so write_session_zip refuses a stale overwrite
            # (crit-5). None on an ordinary save → no guard.
            "expected_revision": self._state.get("_expected_revision"),
        }

        # ---- Write the zip on a worker thread behind the busy dialog ------
        # Everything above gathered what goes in the file. Remember the edit count as of NOW: the
        # write runs on a worker (minutes, on a real session), the operator goes on working, and only
        # this number can tell afterwards whether the file holds what is on screen. Carried on the
        # ``into`` job so the floppy's own ``done`` can ask the same question (slide_files).
        _gathered_revision = self._savable_revision()
        if into is not None:
            into.gathered_revision = _gathered_revision
        self._state["_saving"] = True
        _saved_bf = self._state.get("bf_path")
        self._show_loading(into.busy_label if into is not None
                           else f"Saving {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_saving"] = False
            self._hide_loading()
            if isinstance(res, Exception):
                if into is not None:
                    into.done(res)              # it reports the failure (red) or the refusal (orange)
                    return
                self._log(f"ERROR saving session: {res}", color="red")
                return
            path = data["zip_path"]
            # Point the GIF store's lazy reads at the just-written zip (it now holds every member),
            # so a subsequent Save As — or moving/deleting the originally-loaded session — can't
            # break viewing/re-saving previously-loaded animations.
            _gstore = self._state.get("tsne_gif_store")
            if _gstore is not None:
                try:
                    _gstore.retarget(path)
                except Exception:
                    _logger.debug("tsne_gif_store retarget after save failed", exc_info=True)
            # Remember the file we just wrote as THIS session's name, so a later Save re-saves to it
            # without re-prompting, and drive the title bar's name + saved indicator off it.
            self._state["session_path"] = path
            self._state["_session_bf_path"] = _saved_bf     # the image that file now holds
            if into is not None:
                into.done(res)                  # the title waits for everything the floppy saved
                return
            # Tell the experiment a file LANDED (``session_saved``): a well bundle is adopted onto its
            # handle now, not at the next visit to the plate (raman.app.work_in_an_experiment).
            _landed = (self._targeting_shared or {}).get("session_saved")
            if callable(_landed):
                try:
                    _landed(path)
                except Exception:
                    _logger.exception("the experiment could not adopt the session just saved")
            _scan_note = " (incl. Raman scan)" if data["scan_path"] else ""
            self._log(f"✓ Saved session{_scan_note} → {_os.path.basename(path)}")
            if not self._mark_clean_if_unedited(_gathered_revision):
                self._log(f"{_os.path.basename(path)} holds the session as it was when the save "
                          f"started; what you changed while it was being written is not in it — save "
                          f"again to put it in the file.", color="orange")

        def _write():
            if into is not None:
                into.prepare(data)              # names the file, keeps the images, makes them references
            return self._write_session_zip(data)

        from raman.core import qt_worker as _qw
        self._state["_save_sig"] = _qw.run_in_thread(     # write the zip off-thread, notify on the main one
            _write, _on_done, name="session-save")

    def _well_ticks_manifest(self):
        """``{"well_outlines_locked", "segment_each_region_separately"}`` for the display block."""
        _seg = getattr(self, "_chk_seg_by_region", None)
        return {"well_outlines_locked": bool(self._well_outlines_locked()),
                "segment_each_region_separately": bool(_seg is not None and _seg.isChecked())}

    def _imaging_controls_manifest(self):
        """``{"imaging_objective", "imaging_binning", "imaging_zoom", "slide_wells_expected"}`` for the
        display block: what those boxes read when the session was saved."""
        out = {}
        for key, name, read in (("imaging_objective", "_imaging_obj_combo", lambda w: w.currentText()),
                                ("imaging_binning", "_imaging_bin_spin", lambda w: int(w.value())),
                                ("imaging_zoom", "_imaging_zoom_spin", lambda w: float(w.value())),
                                ("slide_wells_expected", "_slide_wells_expected",
                                 lambda w: int(w.value()))):
            widget = getattr(self, name, None)
            if widget is not None:
                out[key] = read(widget)
        return out

    def _restore_imaging_controls(self, disp):
        """Put back what :meth:`_imaging_controls_manifest` saved, SIGNALS BLOCKED: the boxes are made to
        read what was picked, and the scale in force (already restored from the manifest, with its
        source) is not re-derived from them. A session saved before they were recorded keeps what the
        boxes read."""
        for key, name, put in (("imaging_objective", "_imaging_obj_combo",
                                lambda w, v: w.setCurrentText(str(v))),
                               ("imaging_binning", "_imaging_bin_spin", lambda w, v: w.setValue(int(v))),
                               ("imaging_zoom", "_imaging_zoom_spin", lambda w, v: w.setValue(float(v))),
                               ("slide_wells_expected", "_slide_wells_expected",
                                lambda w, v: w.setValue(int(v)))):
            widget = getattr(self, name, None)
            if widget is None or disp.get(key) is None:
                continue
            widget.blockSignals(True)
            try:
                put(widget, disp[key])
            except (TypeError, ValueError):
                _logger.debug("restoring %s skipped", key, exc_info=True)
            finally:
                widget.blockSignals(False)
        _sync = getattr(self, "_sync_imaging_scale_rows", None)
        if callable(_sync):                       # a binning or zoom other than 1 shows its row
            _sync()

    def _restore_well_ticks(self, disp):
        """Put back the two ticks :meth:`_well_ticks_manifest` saved, after the boxes are on the image
        (the bright-field load unlocked them). A session saved before they were recorded keeps what the
        load left: unlocked, and the segment-by-well default."""
        _seg = getattr(self, "_chk_seg_by_region", None)
        if _seg is not None and disp.get("segment_each_region_separately") is not None:
            _seg.setChecked(bool(disp["segment_each_region_separately"]))
        # The saved tick is NOT put back (2026-10-16, Herb: an outline is locked as soon as it exists, and
        # unlocking is a deliberate act). An outline on a reopened image has just been generated on
        # screen, so it is locked, whatever the session it came from recorded; an Unlock was a moment's
        # editing, not a property of the work. The key is still written, as provenance.
        if getattr(self, "_chk_unlock_wells", None) is not None:
            self._relock_well_outlines()

    def _fl_display_manifest(self):
        """The per-color display part of a save: ``{"fl_channels": {cid: {"visible", "bc", "opacity"}}}``
        for every color the session holds (loaded or metadata-only). Each color's brightness/contrast and
        opacity are its own (``_bc_vals`` / ``_opacity_vals["fl<cid>"]``) — never another color's.

        The single ``"fl_opacity"`` of earlier saves is no longer written: no reader of a session saved
        from here needs it (each color carries its own), and one value beside three differing ones would
        be a second, contradictory answer. The restore still reads it from OLD sessions, as the opacity
        of every color."""
        from raman.imaging import fl_slots as _fls
        _fl = self._state.get("fl") or {}
        return {"fl_channels": {_c: {"visible": bool(self._tgl_fl_channels[_c].isChecked()),
                                     "bc": list(self._bc_vals["fl" + _c]),
                                     "opacity": int(self._opacity_pct("fl" + _c))}
                                for _c in _fls.present_cids(_fl)}}

    def _restore_display_settings(self, disp, fl_display=None):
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

        ``fl_display`` is the per-color block ``session_io`` assembled —
        ``{"fl_channels": {cid: {"visible", "bc", "opacity"}}, "fl_opacity"}``, already migrated for a
        schema-v3 session — so this method never reads the retired single-image keys (``fl_color``,
        ``fl_visible``, ``bc.fl``). It runs after ``_restore_fl``, so a color's toggle is enabled exactly
        when that color has an image; every color's brightness/contrast is reset, so a color this
        session lacks cannot keep the previous session's (never cross-applied, 2026-06-23).

        Opacity is per image (2026-09-22). A color without its own ``"opacity"`` — every session saved
        before then — takes the old shared ``"fl_opacity"`` (default 70); the bright field takes
        ``disp["bf_opacity"]``, else 100. Display only: no readout depends on it.
        """
        from raman.core import app_state as _app_state
        from raman.imaging import fl_slots as _fls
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
            _fld = fl_display if isinstance(fl_display, dict) else {}
            _per_color = _fld.get("fl_channels") if isinstance(_fld.get("fl_channels"), dict) else {}
            _shared_op = _fld.get("fl_opacity", default_opacity("fl0"))
            for _slot in _fls.SLOTS:
                _cd = _per_color.get(_slot.cid) if isinstance(_per_color.get(_slot.cid), dict) else {}
                self._bc_vals["fl" + _slot.cid] = list(_cd.get("bc") or [0, 0])
                self._opacity_vals["fl" + _slot.cid] = _clamp_pct(_cd.get("opacity", _shared_op),
                                                                  default_opacity("fl" + _slot.cid))
                self._apply_opacity("fl" + _slot.cid)
                _tg = self._tgl_fl_channels[_slot.cid]
                if _tg.isEnabled():
                    _tg.setChecked(bool(_cd.get("visible", True)))
            self._opacity_vals["bf"] = _clamp_pct(disp.get("bf_opacity"), default_opacity("bf"))
            self._apply_opacity("bf")
            self._tgl_bf.setChecked(bool(disp.get("bf_visible", True)))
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
            self._sync_fl_advanced_options()      # a restored flat-field ON keeps its options shown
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
            # The scale bar was already drawn by _restore_gates_and_overlays (which runs
            # BEFORE this, so it saw view_rot=0). Re-counter now that view_rot is known so
            # the bar renders horizontal on screen rather than tilted by the viewport spin.
            try:
                self._refresh_scale_bar()
            except Exception:
                _logger.debug("scale bar re-counter after display restore failed",
                              exc_info=True)
            self._on_bc_target_changed()
            self._apply_bc()
            self._on_toggle_layers()
        except Exception as _de:
            _logger.warning(f"[session] display restore skipped: {_de}")

    def _restore_analysis_results(self, disp):
        """Clear, then restore, the persisted analysis results (Group Stats / Field Reconstruction /
        Ask). ``self._state`` is REUSED across every session open, so each key is WIPED to its default
        FIRST: a session whose manifest carries no result must not inherit the previously-open
        session's — otherwise that earlier, provenance-stamped scientific result stays resident and is
        silently re-written into THIS session's next save, mis-attributing it to the wrong well. This
        is the same carryover rule the band_results block applies just below the caller.

        A result computed under a DIFFERENT spectral representation is refused here rather than
        restored (``core.substrate``): every one of these is a per-wavenumber measurement of the
        preprocessed spectra, so one built with the coverslip-substrate correction on is not a
        measurement of the same quantity as one built with it off. Restoring it would put the two
        in the same window with nothing to say they are incomparable. There is no migration — the
        spectra are still in the session, so the answer is to re-run it."""
        from raman.core import substrate as _sub
        try:
            _current = _sub.current_representation(self._cfg)
        except Exception as _ce:
            # A config asking for an unresolvable substrate reference is a real error, but it
            # belongs to the analysis build, not to opening a session. Treat the representation as
            # unknown here and let the build raise where the operator can act on it.
            _logger.warning(f"[session] spectral representation unresolved: {_ce}")
            _current = ""
        # Each key resets to its empty default, then takes the manifest's value only when present —
        # so a missing result WIPES the carryover rather than inheriting it. (Looped to keep the
        # per-key _state[...] writes to one site each.)
        for key, default in (("group_stats_result", None),
                             ("field_reconstruction_result", None),
                             ("ask_results", []),
                             ("ml_runs", []),
                             ("experiment_meta", {})):
            # ML runs (synthetic-preview) and experiment_meta (plain design metadata) carry no
            # spectral-representation stamp, so they are NOT representation-gated; the other results are
            # per-wavenumber measurements that are.
            val = (disp.get(key) if key in ("ml_runs", "experiment_meta")
                   else _sub.drop_foreign_representation(disp.get(key), _current, what=key,
                                                         warn=_logger.error))
            self._state[key] = (list(val) if key in ("ask_results", "ml_runs") and val
                                else dict(val) if key == "experiment_meta" and val
                                else (val if val else default))

    def _band_accuracy_on_reopen(self):
        """The accuracy setting a reopened well's focal bands are re-banded under: the one recorded with them,
        so its band membership is the one that was exported and the operator is not asked again (2026-10-21).
        A session saved before the record, whose bands were already exported or collected, was banded under the
        rule of 2026-10-02 at 10 um and keeps it, said in the log — the precedent of the A–G layout
        (``_drop_cells_the_layout_skips``): a round in progress does not have its band membership moved on
        reopen. With nothing exported there is nothing to keep, and the limit in the box applies (None)."""
        from raman.core import landmarks as _lmk_ro
        rec = self._state.get("band_accuracy")
        if rec:
            return rec
        if self._state.get("bands_exported") or self._state.get("bands_collected"):
            self._log(f"[bands] This round's focal bands were exported under the accuracy rule of "
                      f"{_lmk_ro.LEGACY_ACCURACY_RULE} ({_lmk_ro.LEGACY_ACCURACY_LIMIT_UM:g} µm), so they are "
                      f"re-banded under it and their cells do not move. Press Compute Bands to band under the "
                      f"limit set now.", color="gray")
            return {"rule": _lmk_ro.LEGACY_ACCURACY_RULE, "limit_um": _lmk_ro.LEGACY_ACCURACY_LIMIT_UM,
                    "include_low": False, "answered": False}
        return None

    def _restore_display(self, bundle, manifest, names, path):
        import numpy as _np
        import os as _os
        # 15. Display settings
        _disp = manifest.get("display") or {}
        # Rehydrate the banded analysis source from its merged npz (if it still
        # exists on disk), so reopening a session restores the Raman analysis
        # instead of silently falling back to the empty cell/FL dot plot. The
        # actual art build happens on Explore entry (labels are restored by then).
        self._restore_analysis_results(_disp)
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
                from raman.session import pointlist_results as _plr_r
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
                    from raman.session import pointlist_results as _plr_r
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
        # Snapshot the loaded (prior-round) band results so Discard can revert the in-memory union
        # back to exactly what is on disk (P1-1 draft-then-commit) — set on both branches.
        self._state["_loaded_band_results"] = _res_r
        # UNCONDITIONAL — null BOTH acquired-point caches, exactly as the gate recompute does. They
        # are runtime reconstructions of the measured Raman points (the unlabelled one derived from
        # band_results, which is itself cleared unconditionally above; the labelled one produced by
        # the Ask nuclear-vs-cytoplasm run and taking priority over it), neither is persisted, and
        # they were nulled only on the has-band-results branch — so opening a session with no Raman
        # left the PREVIOUSLY-OPEN session's measured-point positions, and its nuclear/cytoplasm
        # labels, drawn over this session's image.
        # (Looped for the same reason _restore_analysis_results is — one state write site — and
        # because the pair is exactly how the gate recompute already nulls them.)
        for _pk in ("acquired_points_disp",      # the reconstruction; recomputed lazily
                    "nucleus_point_disp"):       # ...and the Ask-labelled overlay that overrides it
            self._state[_pk] = None
        if _res_r is not None:
            self._state["band_results"] = _res_r
            self._state["band_results_token"] = _br_tok
        try:
            # Also unconditional: the caches are only state — this is what redraws the dots from
            # them, and without it the previous session's points stay on the canvas.
            self._refresh_nucleus_points()
        except Exception:
            _logger.debug("refreshing nucleus point overlay after band-results restore failed", exc_info=True)
        # Sample-point preview cache: repopulate ONLY if the persisted geometry
        # still matches the loaded segmentation (deserialize guards by signature
        # and returns {} on absence / mismatch / malformed data → lazy recompute,
        # never wrong points). mosaic_cells was set + the cache cleared in step 10.
        try:
            from raman.core import sample_pts_cache as _spc_r
            # "Include Points That Fail QC" first: it is part of the A–G cache variant below.
            # UNCONDITIONAL (absent = off) so the previously-open session's tick never carries over.
            _chk_if = getattr(self, "_chk_include_failed_pts", None)
            if _chk_if is not None:
                _chk_if.blockSignals(True)
                _chk_if.setChecked(bool(_disp.get("points_include_failed", False)))
                _chk_if.blockSignals(False)
            # ...and the SCALE it was computed at, alongside the segmentation signature: the
            # sampler converts its optical floor and its spot-sized edge margin with the µm/px in
            # force, so a session reopened at a different pixel size must recompute rather than
            # reuse. A committed well reopened has its registration withdrawn, which is exactly
            # when this differs. With a nucleus layer the variant names the A–G layout, the nucleus
            # layer's signature, the parameters and the QC choice instead (_sample_points_variant).
            self._state.update(sample_pts_cache=_spc_r.deserialize(
                _disp.get("sample_pts_cache"), self._state.get("mosaic_cells"),
                variant=self._sample_points_variant()))
        except Exception as _spce:
            _logger.debug(f"[session] sample-pts cache restore skipped: {_spce}")
        if _disp:
            self._restore_display_settings(_disp, bundle.get("fl_display"))
            try:
                self._restore_well_ticks(_disp)
            except Exception:
                _logger.debug("restoring the slide-wells ticks failed", exc_info=True)
            try:
                self._restore_imaging_controls(_disp)
            except Exception:
                _logger.debug("restoring the imaging objective boxes failed", exc_info=True)

        # Focal Z-banding: bring the bands + overlay back automatically (no
        # manual "Compute bands"). The plan holds a fitted surface that can't be
        # serialised, but it is deterministic from the restored landmark Z +
        # cells + tolerance, so we recompute it (fast) and restore the toggle.
        #
        # UNCONDITIONAL, and ABOVE the try: the band plan, its layout signature and the selected band
        # belong to the image they were computed on, and the recompute below runs only when this bundle
        # says bands were computed — a well cut from a slide never does. Left alone, the previously-open
        # well's plan stayed resident with its band still selected, so one press of Export wrote THAT
        # well's cells under this well's name (measured 2026-09-21: B3's band file held A3's 21 cells and
        # none of B3's). Above the try because anything in it that raises (a malformed tolerance) would
        # otherwise skip the clear. The cached band field and fill are the same plan's pictures and go
        # with it, as do the status line and focus-surface readout, its words ("3 bands · surface: 6
        # landmarks used"); the recompute puts back whatever THIS session's plan says.
        for _bk in ("band_plan", "_band_plan_sig", "selected_band", "band_field", "band_fill_rgba"):
            self._state[_bk] = None
        # Unconditional too (2026-10-20): an opened well without these records must not name its remaining list
        # after the previous well's export, nor read a result by the previous well's per-cell export record.
        # The export record, the one-focus mark and the collection Z are one record of what was measured at
        # which focus, so they are restored together here, outside the focal-band try below (a malformed band
        # block must not leave one well's Z beside another's record). A session saved before the record has it
        # seeded from its saved Z (export_record.restored).
        from raman.targeting import export_record as _er
        self._state.update(
            last_point_list=(_disp.get("last_point_list")
                             if isinstance(_disp.get("last_point_list"), dict)
                             and isinstance(_disp["last_point_list"].get("file"), str) else None),
            exported_cell_files=_er.restored(_disp),
            cells_measured_at_one_focus=_er.id_set(_disp.get("cells_measured_at_one_focus")),
            cell_collect_z=_er.collect_z(_disp.get("cell_collect_z")),
            # Unconditional too: an opened well without a record must not be re-banded under the previous
            # well's answer about cells beyond the accuracy limit.
            band_accuracy=_restored_band_accuracy(_disp.get("band_accuracy")))
        try:
            self._lbl_fb_status.setText("Bands: click “Compute Bands”.")
            self._refresh_focus_accuracy(None)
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
            # Planned per-point pixels + the segmentation they belong to (see the save side). Restored
            # as tuples, the shape merge_band_results' sidecar expects.
            self._state["exported_point_px"] = {
                str(k): (float(v[0]), float(v[1])) for k, v in
                (_disp.get("exported_point_px") or {}).items()}
            self._state["exported_point_seg"] = _disp.get("exported_point_seg") or None
            # The layout record, and its projection onto the live cells: every cell an A–G export placed
            # carries the stamp that makes the position replays refuse it (point_layout.stamp_cells). An
            # older session has no record — its cells stay unstamped and replay exactly as before.
            from raman.targeting import point_layout as _pl_r
            self._state.update(exported_point_layout=dict(_disp.get("exported_point_layout") or {}))
            _pl_r.stamp_cells(self._state.get("mosaic_cells") or [],
                              self._state.get("exported_point_layout"))
            self._state["band_timestamps"] = {
                int(k): v for k, v in
                (_disp.get("band_timestamps") or {}).items()}
            # Audit trail of prior band-tracking resets (see save side).
            self._state["band_audit"] = list(_disp.get("band_audit") or [])
            _mids = set(int(i) for i in _disp.get("measured_ids", []))
            if _mids:
                self._state["measured_ids"] = (
                    set(self._state.get("measured_ids") or set()) | _mids)
            # Display-only collected-band snapshot (single-round / legacy wells); None -> live band list.
            self._state["collected_band_snapshot"] = _disp.get("collected_band_snapshot") or None
            # A plan withdrawn mid-round comes back as its layout only, so the next Compute Bands compares the
            # new layout with it (audit + clear if the bands moved); a plan that was computed is recomputed below
            # with the signature None, which keeps the restored tracking (review of 2026-10-21).
            _wsig = _disp.get("withdrawn_band_plan_sig")
            self._state.update(_band_plan_sig=(
                tuple(_wsig) if isinstance(_wsig, list) and len(_wsig) == 3
                and not _disp.get("focal_bands_computed") else None))
            if _disp.get("focal_bands_computed"):
                # None → the layout-change clear inside _compute_band_plan is
                # skipped, so it can't wipe the lifecycle state restored above.
                self._state["_band_plan_sig"] = None
                _ok_b, _note_b = self._compute_band_plan(accuracy=self._band_accuracy_on_reopen())
                self._lbl_fb_status.setText(_note_b if _ok_b else ("⚠ " + _note_b))
            self._chk_show_bands.blockSignals(True)
            self._chk_show_bands.setChecked(bool(_disp.get("show_bands")))
            self._chk_show_bands.blockSignals(False)
            self._refresh_band_list()
            self._refresh_band_overlay()
        except Exception as _fbe:
            _logger.warning(f"[session] focal-band restore skipped: {_fbe}")
        # The measured-point overlay drawn near the top of this restore (to wipe the previous session's
        # dots) was reconstructed BEFORE this session's band plan, band_npts and A–G stamps existed, and
        # was cached: the replay then read none of them, and the first unrelated cache clear (an exclusion,
        # a nucleus edit) made ~44 % of Well A5's measured dots jump, a median 12 px (review 2026-10-02).
        # Rebuilt now that they are in. The early refresh stays: it is what removes the previous dots.
        self._state.update(acquired_points_disp=None)
        try:
            self._refresh_nucleus_points()
        except Exception:
            _logger.debug("rebuilding the measured-point overlay after the band restore failed", exc_info=True)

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
        # UNCONDITIONAL, for the same carryover reason as the label mask (see _restore_labels): a
        # bundle with no cells — absent member OR a swallowed decode failure, which session_io
        # reports identically — must WIPE the previously-open session's cell list, not inherit it.
        # The empty default is a real (mutable) list, matching SegmentationState.mosaic_cells: the
        # manual-cell-draw path appends to whatever this key hands back.
        self._state["mosaic_cells"] = bundle.get("cells") or []
        if bundle.get("cells") is not None:
            # The per-cell fluorescence readouts arrive ALREADY keyed by color id. For a schema-v3
            # session the Qt-free read re-keyed them exactly once (fl_slots.migrate_v3_fluorescence,
            # gated on the manifest's schema_version, with any key it could not place reported as a
            # load warning); for v4 the ids are authoritative. Nothing here migrates again:
            # migrate_fl_identity on a v4 key set drops or MERGES non-contiguous ids — a lone Red
            # readout "2" would land on Blue's "0" — putting one stain's values on another.
            self._log(f"  restored {len(bundle['cells'])} segmented cells")
            self._link_nuclei_of_older_session(bundle)
        # UNCONDITIONAL: clear the in-memory preview cache the instant the
        # cell list is replaced, independent of whether a display manifest
        # exists — otherwise a session with no "display" block would reuse
        # the previous session's points against these (id-reused) cells.
        # Clearing the list to [] IS such a replacement, so this follows the assign above rather
        # than sitting inside the has-cells branch.
        self._invalidate_sample_pts_cache()
        # Same reasoning, one cache along: the shape-clustering results are keyed by the outline
        # signature, so a stale entry can never be SERVED wrongly — but holding results for a
        # session that is no longer open is a straight leak.
        try:
            from raman.analysis.shape_clusters_panel import clear_result_cache as _csc
            _csc()
        except Exception:
            _logger.debug("shape-cluster cache clear skipped", exc_info=True)
        # Also unconditional: the previous session's outlines are still on the canvas, and only a
        # redraw (which no-ops every overlay item for an empty list) takes them off.
        try:
            self._show_mosaic_cells()
        except Exception:
            _logger.warning("drawing restored segmented cells during session load failed", exc_info=True)

    def _link_nuclei_of_older_session(self, bundle):
        """The restored cells' own-nucleus records (``cell["nucleus"]``, nucleus_link) when the session's
        cells table predates the ``nucleus`` column (2026-10-02). ``session_io`` normally derives them ONCE
        from the session's own nucleus mask while reading (on the reading thread: a worker for an interactive
        open, the calling thread for the synchronous well-swap load) and says so with
        ``cells_nucleus_derived``; this says it in the log, and derives them here only if that did not
        happen. A table with the column is taken as saved — its exact seeded records stay exact — and a
        session with no nucleus mask has nothing to derive from. A failure costs the link, never the load."""
        nm = self._state.get("nucleus_mask")
        cells = self._state.get("mosaic_cells") or []
        if bundle.get("cells_nucleus_column") or nm is None or not cells:
            return
        try:
            if not bundle.get("cells_nucleus_derived"):
                from raman.imaging.nucleus_link import link_nuclei
                link_nuclei(cells, nm)
            n_with = sum(1 for c in cells if isinstance(c.get("nucleus"), dict))
            self._log(f"  linked each cell to its own nucleus from the saved nucleus mask (a session saved "
                      f"before the link was stored): {n_with} of {len(cells)} cells have one")
        except Exception:
            _logger.warning("deriving the cell-nucleus link of an older session failed", exc_info=True)

    def _restore_gates_and_overlays(self, bundle, manifest, names, path):
        # 11/12/13. Gates / region polys / blanks
        from raman.core import app_state as _app_state
        from raman.imaging import fl_slots as _fls
        # isinstance rather than setdefault: the gate write below now runs on EVERY load, not just on
        # a session that carries gates, so an `fl` slot that is missing OR None (which setdefault
        # would hand straight back — `_apply_bf_loaded` reads it defensively for the same reason)
        # would turn every session open into a TypeError.
        if not isinstance(self._state.get("fl"), dict):
            self._state["fl"] = _app_state.FLState.new_state_dict()
        # UNCONDITIONAL, same carryover reason as the blanks below: session_io omits fl_gates.json
        # when the session has no gates, so an assign-only-if-present left the PREVIOUSLY-OPEN
        # session's thresholds resident. A gate decides which cells are targeted or excluded, and the
        # per-cell FL readouts it is applied to come back from THIS session's mosaic_cells.csv even
        # when no FL image does — so an inherited gate silently selects this session's cells by the
        # other session's thresholds, and every downstream statistic runs on the wrong cell set.
        # `{}` is the established empty value (FLState's default). The gates arrive keyed by color id —
        # a schema-v3 session's were re-keyed once by session_io — so they are only normalised here,
        # never migrated again (see _restore_cells for why a second migration would move a gate onto
        # another stain).
        _gm = _app_state.sanitize_gates(bundle.get("gates") or {})
        self._state["fl"]["gates"] = _gm
        # UNCONDITIONAL too: which ONE color's gate WITEC targeting uses. It may only name a color that
        # HAS a gate — a stale pointer from the previous session, or one naming a gate this session
        # does not carry, must never select cells for the laser. (Alias write: the carryover AST guard
        # cannot see it; test_session_carryover.py pins it behaviourally.)
        _gc = bundle.get("fl_gate_channel")
        _gc = str(_gc) if _gc is not None else None
        _fl_state = self._state.get("fl")
        _fl_state["gate_channel"] = _gc if _gc in _gm else None
        if _gc is not None and _gc not in _gm:
            _lbl = _fls.SLOT_BY_CID[_gc].label if _gc in _fls.SLOT_BY_CID else _gc
            self._log(f"⚠ This session named the {_lbl} gate for targeting, but no {_lbl} gate was "
                      "saved — targeting uses no fluorescence gate.", color="orange")
        if bundle.get("gates"):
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
        # The monotonic blank-id high-water mark, folded in INDEPENDENTLY of blank_px (a session saved
        # with the blanks CLEARED persists blank_seq but no blank_px). Kept via max so a blank placed
        # after such a restore cannot restart at id 1 and collide, across a clear→save→restart→
        # re-export boundary, with an already-exported blank_NNN.
        _seq_prev = max(int(self._state.get("blank_seq", 0) or 0),
                        int(bundle.get("blank_seq") or 0))
        # UNCONDITIONAL, for the carryover reason `labels` documents: session_io omits blank_px.json
        # entirely when the session has no blanks (`if data.get(_jkey):` on the save side), so an
        # absent member and an empty list are the same thing on the wire and an assign-only-if-present
        # left the PREVIOUSLY-OPEN session's blank spots resident — at ITS pixel coordinates, over
        # THIS session's image. Blanks are the acquisition targets for the mean blank, i.e. the
        # subtrahend of the co-primary RAW arm, so a carried-over spot measures "background" wherever
        # the other session's coordinate happens to land on this coverslip (plausibly on a cell) and
        # the exported WITec point list carries it. `[]` is this key's established empty value (what
        # "Clear blanks" sets, and the field default).
        _bpx = list(bundle.get("blank_px") or [])
        self._state["blank_px"] = _bpx
        # Restore the stable blank ids (+ monotonic counter) so blank_NNN names
        # stay fixed across the save/restore. Old sessions without them synth ids
        # 1..N in the restored order (backward compatible).
        # (Resolved into locals first so each key keeps ONE write site, as _restore_analysis_results
        # already does — the branches decide the value, not whether the key is written at all.)
        _rids = bundle.get("blank_ids"); _rseq = bundle.get("blank_seq")
        if _rids and len(_rids) == len(_bpx):
            _ids0, _seq0 = [int(v) for v in _rids], (int(_rseq) if _rseq else max(_rids))
        elif _bpx:
            from raman.core import blank_ids as _bid_r
            _ids0, _seq0 = _bid_r.synced([], len(_bpx), 0)
        else:
            # No spots -> no ids, and blank_seq keeps the high-water mark: resetting it would let a
            # blank placed after this load reuse an already-exported blank_NNN name.
            _ids0, _seq0 = [], _seq_prev
        # (Looped to keep the per-key state writes to one site each, as _restore_analysis_results
        # does. Safe for the carryover guard: neither key has a conditional write elsewhere in this
        # method that would need a constant-keyed unconditional write to exempt it.)
        for _bk, _bv in (("blank_ids", _ids0), ("blank_seq", _seq0)):
            self._state[_bk] = _bv
        # Also unconditional: the previous session's orange blank markers are still drawn, and only
        # the overlay refresh (a no-op redraw for an empty list) takes them off the canvas.
        self._refresh_blank_overlay()
        if _bpx:
            self._log(f"  restored {len(_bpx)} blank spot(s)")

        if bundle.get("layer_display") is not None:
            from raman.core import layer_display as _lds_a
            self._state["layer_display"] = _lds_a.sanitize(bundle["layer_display"])
            try:
                self._resync_layer_panel()
                self._apply_layer_display()
            except Exception as _lae:
                _logger.debug(f"[session] layer_display apply skipped: {_lae}")
        # UNCONDITIONAL, like the nucleus mask it is derived from (see _restore_labels). This
        # {cell_id: "auto"|"relaxed"|"none"} map is what "Exclude cells with no nucleus" drops cells
        # by, and an exclusion removes that cell's Raman from every downstream viewer and statistic
        # at the ingest choke-point, with an audit row recording it as a legitimate no-nucleus
        # exclusion. The previously-open session's map is keyed on ITS cell ids, so inheriting it
        # drops the WRONG cells of this session — plausibly and auditably, with no error. `None` (not
        # `{}`) is this key's established empty value: the field default, what a re-segmentation
        # clears it to, and what every reader takes as `or {}`.
        _nstat = bundle.get("nucleus_cell_status")
        self._state["nucleus_cell_status"] = dict(_nstat) if _nstat is not None else None
        try:
            # Also unconditional: a cleared map knows of no no-nucleus cell, so the button must go
            # back off rather than stay armed against the previous session's ids.
            self._btn_excl_nonuc.setEnabled(
                any(v == "none" for v in (_nstat or {}).values()))
        except Exception:
            _logger.debug("toggling the exclude-cells-without-nucleus button failed", exc_info=True)
        if bundle.get("tsne_animation") is not None:
            from raman.core import tsne_animation as _tanim
            self._state["tsne_animation"] = _tanim.sanitize(bundle["tsne_animation"])
        # UNCONDITIONAL, and through the feature's accessor (which sanitizes, so the asPLS stiffness
        # floor runs on a hand-edited file too). A session that saved no figure settings must land on
        # the DEFAULTS, never on what the previously-open session left in the key — the cross-session
        # carryover bug class. That guard (src/test_no_conditional_state_restore) recognises only a
        # literal string-keyed assignment into the state mapping, so it cannot see a write made through
        # an accessor; the contract is asserted BEHAVIOURALLY instead, in test_cell_spectra_figure and
        # in test_session_carryover. (Writing it as a subscript here is not an option either: the
        # stringly-keyed-state counter is at its ceiling, and it counts TEXT — a comment spelling the
        # idiom out costs one, which is how this comment came to be worded this way.)
        from raman.analysis import cell_spectra_figure as _csf_restore
        _csf_restore.restore_settings(self._state, bundle.get("cell_spectra_figure"))
        # Absence of saved GIFs must read as absence: clear any carryover from a previously-open
        # session BEFORE rehydrating this one. Without this, loading session A (with GIFs) then
        # session B (none) would leave A's store live in _state, so B's gallery would show A's GIFs
        # AND saving B would bake A's GIF bytes into B's zip (cross-session contamination). Mirrors
        # the band_results carryover-clear above.
        self._state["tsne_gif_store"] = None
        if bundle.get("tsne_gifs_meta"):
            from raman.session.gif_store import ZipGifStore
            from raman.session import session_io as _sio_gif
            self._state["tsne_gif_store"] = ZipGifStore(
                source_zip=bundle.get("path"),
                scratch_dir=getattr(_sio_gif, "_scratch_dir", None),
                meta=bundle["tsne_gifs_meta"])
        if bundle.get("scale_bar") is not None:
            from raman.core import scale_bar as _sb_a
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
        # UNCONDITIONAL, like the nucleus masks below and the band_results / sensor_placement /
        # analysis-result clears: absence of a mask must read as absence. ``_state`` is REUSED
        # across every session open and session_io leaves ``bundle["labels"]`` None both when the
        # member is ABSENT and when its decode raised and was swallowed, so an assign-only-if-present
        # left the PREVIOUSLY-OPEN session's mask resident — and the analysis build then derives cell
        # membership, centroids and areas from THAT segmentation while using this session's spectra.
        # A silently wrong figure, with no error. Cleared instead: every consumer already treats a
        # missing mask as missing (the Explore band build refuses to build, the cells build
        # reconstructs one from the restored outlines).
        self._state["labels"] = bundle.get("labels")

        # 5b. Nucleus mask (optional) — restore + redraw overlay. Restore the
        # hand-drawn (manual) mask first so the cyan overlay rebuilds with it.
        self._state["nucleus_manual_mask"] = bundle.get("nucleus_manual_mask")
        # UNCONDITIONAL, for the same carryover reason as `labels` above — and this one lands
        # further downstream. The nucleus mask is what the Ask tab's Nuclear-vs-Cytoplasm paired
        # test labels every measured point against (`nucleus_points.label_points`), so a mask left
        # over from the PREVIOUSLY-OPEN session assigns THIS session's points to the previous
        # session's nuclei and the paired per-wavenumber test answers from the wrong anatomy, with
        # no error. Cleared instead: `None` is the value both Ask templates already refuse on
        # ("Segment nuclei first…"), so the session with no mask gets no answer rather than a wrong
        # one, and it is the value app_state gives the field by default.
        _nmask = bundle.get("nucleus_mask")
        self._state["nucleus_mask"] = _nmask
        try:
            if _nmask is not None:
                self._show_nucleus_overlay(_nmask)
            else:
                # _show_nucleus_overlay contours the mask it is HANDED, so it cannot serve the
                # no-mask case; the clearing counterpart takes the previous session's magenta
                # outline, the cyan hand-drawn outline (whose only redraw is inside that call) and
                # the runtime nucleus overlays off the canvas together.
                self._clear_nucleus_overlay()
            self._apply_layer_display()
        except Exception as _nre:
            _logger.debug(f"[session] nucleus overlay redraw skipped: {_nre}")

    def _restore_landmarks(self, bundle, manifest, names, path):
        from raman.core import landmarks as _lmk
        # The frame this session's landmark PIXELS are in, from the bundle that recorded it
        # (slide_bundle.build_well_bundle_manifest). The ASSIGNMENT is what has to sit up here, above
        # the try below: _extra is one dict for the whole run, so an assign-only-if-present would keep
        # the PREVIOUSLY-OPEN well's origin and switch targeting_export.landmark_frame_block_reason
        # off for an image that never had a crop.
        self._state["crop_origin"] = _lmk.crop_origin_or_none(manifest.get("crop_origin"))
        # 2. Landmarks (pixel↔stage). Prefer the new field; fall back to the
        #    legacy corner_pixel_pts + stage_coords_um for old sessions.
        #    Guarded: a malformed landmark record must NEVER abort the rest of
        #    the restore (cells, gates, flat-field all come later) — mirrors
        #    the try/except every other step already has.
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

    def _restore_acquisition_sessions(self, bundle, manifest, names, path):
        """3b. Cross-session re-acquisition (P1-1): restore the per-round AcquisitionSession list and,
        for a COMMITTED well (≥1 round), enter the safe-state-default — invalidate the day-0
        calibration (um_per_px None) + reduce landmarks to pixels-only — so export stays blocked and
        the operator must re-register the re-mounted slide before starting a new round. Guarded: a bad
        record never aborts the rest of the restore. Runs right AFTER _restore_landmarks so the
        landmarks are in state before they are reduced."""
        from raman.targeting import targeting_export as _tex
        try:
            self._state["_loaded_revision"] = int(manifest.get("revision", 0) or 0)   # arms crit-5
            self._state["acquisition_sessions"] = bundle.get("acquisition_sessions") or []
            self._state["calibration_records"] = bundle.get("calibration_records") or []
            self._state["round_backgrounds"] = bundle.get("round_backgrounds") or {}
            if _tex.apply_reopen_safe_state(self._state):
                _dates = [s.get("acq_date") for s in self._state["acquisition_sessions"]
                          if isinstance(s, dict)]
                _latest = next((d for d in reversed(_dates) if d), "a prior date")
                self._log(f"Reopened a committed well (calibration from {_latest}); re-register "
                          f"the re-mounted slide to start a new acquisition round.", color="orange")
                self._rebuild_landmark_table()
                self._redraw_corners()
                self._refresh_fit_accuracy()
            # Reflect the frozen-labels lock on the Segment button whether committed or not (a fresh
            # legacy load must re-ENABLE it), so a prior committed session doesn't leave it disabled.
            self._refresh_segment_lock()
            self._refresh_cell_edit_lock()   # the manual cell editor is frozen on the same condition
            self._refresh_round_ui()   # same reason: a load must re-state the round controls/status
            # P2-1: a round that exported coordinates but never committed (the app closed mid-round)
            # is offered for recovery here — the ONLY moment its operator-confirmed date is still
            # recoverable, since nothing else on disk records it.
            self._reconcile_interrupted_round()
        except Exception as _ase:
            _logger.warning(f"[session] acquisition-sessions restore skipped: {_ase}")

    def _fold_draft_round(self):
        """Fold an open acquisition round into the well — called BY the save, so saving IS committing.

        Why this is not a separate button: an ordinary Save writes ``band_results`` (the live union, in
        which the round's measured bands are ALREADY merged) but wrote ``acquisition_sessions`` from
        state, which did not contain the draft. So a plain Save persisted the new cells WITHOUT their
        round, and on reload analysis_ingest tagged them ``session0`` — silently mixing the new round
        into the first one. That is crit-1 (storage time has no home) reachable by an ordinary Save.
        Folding here makes it unrepresentable: the cells and their round reach disk together or not at
        all.

        Committing is not really a decision to be prompted for, either — ``measured == has point
        spectra``. If the cells have spectra they WERE measured; recording that is bookkeeping, not a
        choice. The choice the operator does have is whether to save at all, and Discard (which reverts
        the in-memory union) is how they back out without it.

        No draft → no-op, so every ordinary save on every ordinary well is untouched (P0-2, crit-5)."""
        draft = self._state.get("draft_round")
        if draft is None:
            return
        # P2-2: stamp the region this round COVERED, derived from the cells it actually measured.
        # _round_ids is initialized BEFORE the try so the focal-band-snapshot block below (which reuses
        # it) never depends on this best-effort region block having succeeded — otherwise a failure here
        # would leave _round_ids unbound and silently drop the snapshot.
        _round_ids = []
        try:
            from raman.core.acquisition_session import region_for_cells as _rfc
            _br_now = self._state.get("band_results")
            _prior_br = self._state.get("_loaded_band_results")
            _now_ids = {int(c) for c in getattr(_br_now, "cell_ids", [])} if _br_now else set()
            _prior_ids = {int(c) for c in getattr(_prior_br, "cell_ids", [])} if _prior_br else set()
            _round_ids = sorted(_now_ids - _prior_ids)   # THIS round's NEW cells, not the whole union
            if _round_ids:
                draft.coverslip_region = _rfc(self._state.get("mosaic_cells") or [], _round_ids)
        except Exception as _rge:
            _logger.warning(f"[round] coverslip region not derived: {_rge}")
        try:
            from raman.imaging import focal_bands as _fbx_snap
            _bp = self._state.get("band_plan")
            if isinstance(_bp, dict) and _bp.get("plan") is not None:
                _coef = None
                _surf = _bp.get("surface")
                _hm = getattr(_surf, "height_map", None) or getattr(_surf, "_hm", None)
                if _hm is not None and getattr(_hm, "coef", None) is not None:
                    _coef = list(_hm.coef)
                draft.focal_band_plan = _fbx_snap.band_plan_snapshot(
                    _bp["plan"].bands, _bp.get("band_cells") or {}, set(_round_ids),
                    tolerance_um=float(_bp.get("tolerance_um") or 0.0),
                    z0_um=_bp.get("z0_um"), coeffs=_coef,
                    surface_kind=getattr(_hm, "kind", None))
        except Exception as _snape:
            _logger.warning(f"[round] focal-band snapshot not attached: {_snape}")
        from raman.session.session_io import assemble_committed_round
        upd = assemble_committed_round(
            loaded_band_results=self._state.get("band_results"),
            draft_band_paths=[],                         # bands already merged in-memory (incremental)
            reader=None, draft_session=draft,
            calibration_record=self._state.get("draft_calibration_record"),
            # round_background is NOT passed: it is derived from the blanks this round measured. It
            # used to read a state key nothing ever wrote, so round_backgrounds stayed empty forever.
            prior_sessions=self._state.get("acquisition_sessions") or [],
            prior_calibration_records=self._state.get("calibration_records") or [],
            prior_round_backgrounds=self._state.get("round_backgrounds") or {},
            loaded_revision=int(self._state.get("_loaded_revision") or 0))
        self._state["band_results"] = upd["band_results"]
        self._state["acquisition_sessions"] = upd["acquisition_sessions"]
        self._state["calibration_records"] = upd["calibration_records"]
        self._state["round_backgrounds"] = upd["round_backgrounds"]
        self._state["_session_revision"] = upd["revision"]
        self._state["_expected_revision"] = upd["expected_revision"]
        self._state["draft_round"] = None
        self._log(f"Round {draft.session_id} ({draft.acq_date}) folded into this well — "
                  f"{len(set(int(c) for c in upd['band_results'].cell_ids))} cells total.",
                  color="green")
        # The round now lives IN the session, so the pending-round record must go (P2-1).
        from raman.session import interrupted_round as _ir
        _ir.clear_record(self._state.get("session_path"))
        self._refresh_round_ui()
        self._refresh_segment_lock()
        self._refresh_cell_edit_lock()   # the manual cell editor is frozen on the same condition

    def _restore_sensor_placement(self, bundle, manifest, names, path):
        """Restore the Optimal Sensor Placement experiment block (§5).

        CROSS-SESSION CLEAR FIRST: unconditionally reset the in-memory key to its empty
        default BEFORE the guarded restore, so opening a session with no experiment wipes
        a previously-open session's grids (otherwise session A's grids leak into B and get
        baked into B's next save). The whole body is guarded so a bad block never aborts
        the rest of restore — the terminal ``_mark_clean()`` in _apply_session (not
        suspend_dirty) resets the transient dirty these writes raise."""
        self._state["sensor_placement"] = None          # empty default — clears any prior session
        try:
            block = manifest.get("sensor_placement")
            if not block:
                return
            if not isinstance(block, dict):              # a malformed block stays CLEARED, not half-set
                _logger.warning("[session] sensor-placement block was not a mapping; ignored")
                return
            self._state["sensor_placement"] = block
            n_cells = len(block.get("selected_cell_ids") or [])
            self._log(f"  restored sensor-placement experiment ({n_cells} cell(s))")
            # SEGMENTATION-DRIFT GUARD: the grid XY are pinned to the segmentation they were
            # generated on. If the current cells' signature differs, WARN (never silently
            # discard) — the stored grid may no longer match the masks on screen.
            try:
                from raman.core import sample_pts_cache as _spc
                cur = _spc.seg_signature(self._state.get("mosaic_cells") or [])
                old = block.get("seg_signature")
                if old and cur and old != cur:
                    self._log("  ⚠ segmentation changed since the sensor-placement grid was "
                              "generated — regenerate the grid before exporting.", color="orange")
            except Exception:
                _logger.debug("sensor-placement seg-signature check skipped", exc_info=True)
            # Rehydrate the runtime mirrors + spinners from the block, THEN redraw the preview
            # (getattr-guarded: the mixin may be absent in a reduced build). The hydrate is
            # load-bearing — without it the next edit rebuilds an EMPTY block over the saved one.
            _hydrate = getattr(self, "_hydrate_sensor_from_block", None)
            if callable(_hydrate):
                try:
                    _hydrate(block)
                except Exception:
                    _logger.debug("sensor-placement hydrate after restore skipped", exc_info=True)
            _refresh = getattr(self, "_refresh_grid_preview", None)
            if callable(_refresh):
                try:
                    _refresh()
                except Exception:
                    _logger.debug("sensor-placement preview redraw after restore skipped", exc_info=True)
        except Exception as _spe:
            _logger.warning(f"[session] sensor-placement restore skipped: {_spe}")

    def _restore_params(self, bundle, manifest, names, path):
        # 4. Params
        if manifest.get("pixel_size_um") is not None:
            self._pxsz_spin.setValue(float(manifest["pixel_size_um"]))
        self._restore_fit_scale(manifest, path)
        self._restore_image_layout(manifest)
        if manifest.get("blanks") is not None:
            self._blank_spin.setValue(int(manifest["blanks"]))
        if manifest.get("points_per_cell") is not None:
            # Points per Cell's limit follows the point layout (1–7 with the A–G rules, 1–50 with the older
            # spread layout), and this runs BEFORE this session's nucleus layer is in: restore the saved
            # value under the wider limit, so a spread session opened after an A–G one keeps its 10 rather
            # than the previous session's limit clamping it to 7; the layout sync brings it down — and says
            # so — if this session turns out to have a nucleus layer.
            if callable(getattr(self._pts_per_cell_spin, "setMaximum", None)):
                self._pts_per_cell_spin.setMaximum(SPREAD_MAX_POINTS_PER_CELL)
            self._pts_per_cell_spin.setValue(int(manifest["points_per_cell"]))
        # UNCONDITIONAL, for the reason spelled out at the Output CSV restore below: one window serves
        # the whole run, so "assign only if the bundle names one" reads as "keep the PREVIOUSLY-OPEN
        # well's sample size" — well B1 would then be bounded by a number chosen for coverslip A1.
        # Junk is read as the default rather than raised: this restore sits above the cells, gates,
        # fluorescence and slide-region restores, and an exception here would abort all of them.
        try:
            self._max_per_well_spin.setValue(int(manifest.get("max_cells_per_well") or 0))
        except (TypeError, ValueError):
            self._max_per_well_spin.setValue(0)
        # The accuracy limit, unconditional for the same reason: a session saved before the box opens at the
        # default, not at the previous well's limit. Signals blocked, so restoring it does not withdraw a band
        # plan (this well's is re-banded below under the setting recorded with it); the landmarks were restored
        # above, so the outline is redrawn here at the restored limit.
        from raman.core import landmarks as _lmk_rp
        try:
            _lim = float(manifest.get("accuracy_limit_um") or _lmk_rp.TARGET_ACCURACY_LIMIT_UM)
        except (TypeError, ValueError):
            _lim = _lmk_rp.TARGET_ACCURACY_LIMIT_UM
        if not (0 < _lim < float("inf")):
            _lim = _lmk_rp.TARGET_ACCURACY_LIMIT_UM
        self._accuracy_limit_spin.blockSignals(True)
        self._accuracy_limit_spin.setValue(_lim)
        self._accuracy_limit_spin.blockSignals(False)
        try:
            self._redraw_accuracy_limit()
        except Exception:
            _logger.debug("accuracy-limit outline redraw after restore skipped", exc_info=True)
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
        # Right after the settings it is about, so nothing restored below can skip it.
        self._warn_placeholder_acquisition(manifest)
        if manifest.get("focal_tile_um") is not None:
            self._focal_tile_spin.setValue(int(manifest["focal_tile_um"]))
        # UNCONDITIONAL, and EMPTY. One window is reused for the whole run, so "assign only if the bundle
        # names one" kept the PREVIOUSLY-OPEN session's path: opening A2 after exporting A1 left A1's
        # file name in the box and A2's export overwrote A1's point list and manifest. And a path the
        # bundle DOES name is not restored either (2026-10-19): two real wells stored an absolute path
        # inside their own experiment, so a Save As copy, an Explorer copy and a Ctrl+Shift+S fork all
        # exported back into the ORIGINAL's wells/ folder. With the box empty, _point_list_out_path
        # derives the destination from the LIVE session path at export time; a path picked with Browse
        # in this sitting still wins. The row has been hidden since 2026-10-02, so nothing visible moves.
        self._out_csv_edit.setText("")
        if manifest.get("avg_cell_diam_px"):
            self._state["avg_cell_diam_px"] = float(manifest["avg_cell_diam_px"])
        self._restore_seg_params(manifest.get("seg_params"))
        # The well diameter BEFORE the wells: _restore_slide_regions rebuilds the outlines and adopts the
        # pixel size they imply, and it has to do that at the millimetres the operator stated rather than
        # at whatever the entry held before. SIGNALS BLOCKED, because this is restoring a statement and
        # not the operator making one: at this point in the load the rows still hold the PREVIOUS session's
        # outlines (_restore_region_boxes clears them), so a live valueChanged would derive THIS slide's
        # scale from the last slide's wells. A session saved before this key existed simply has none.
        # A value that is not a number is IGNORED, not raised: float("6 mm") raises, this restore sits
        # above the cells, gates, fluorescence and slide-region restores, and inside a Qt slot an
        # exception here means the Open Well button does nothing visible. The entry is then left exactly
        # as it was, which is what a manifest stating no diameter at all already gets.
        if manifest.get("well_diameter_mm") is not None:
            _mm_spin = self._slide_wells_diameter_mm
            _mm_spin.blockSignals(True)
            try:
                _mm_spin.setValue(float(manifest["well_diameter_mm"]))
            except (TypeError, ValueError):
                _logger.debug("session carried an unusable well diameter in millimetres: %r",
                              manifest.get("well_diameter_mm"))
            finally:
                _mm_spin.blockSignals(False)
        # The scale that was in force, BEFORE the regions: their restore refreshes the summary, which
        # states the scale in force, and it re-derives the wells' scale only if that is what was saved.
        wells_scale = self._restore_image_scale(manifest)
        # Shapes FIRST: _restore_slide_regions ends by rebuilding the on-image items and refreshing
        # the summary, and the summary now passes the shapes to both checks it runs
        # (region_size_notice, landmark_coverage). Restoring the shapes second would refresh a summary
        # that has none — a reopened well slide would be judged, and warned about, as rectangles.
        self._restore_slide_wells(manifest.get("slide_region_wells"))
        self._restore_slide_regions(manifest.get("slide_regions"), wells_scale=wells_scale)

    def _restore_image_scale(self, manifest):
        """Put back the image scale that was IN FORCE when this session or well was saved; return whether
        the wells' scale may ALSO be re-derived from the saved well diameter (``_restore_region_boxes``).

        Two guarantees meet here, one from each of the fixes that wrote this method separately:

        * The scale IN FORCE comes back, not a guess at it. A reopen that derived the wells' scale whenever
          the diameter entry was set replaced the scale the data were judged by — measured in the running
          app, the objective's 0.7549 µm/px became the wells' 0.9244 (every area x1.50; on the culture
          array the same move is 6.44x). So an objective's or the file metadata's scale is put back as
          saved, with the green label naming it, over what the bright-field load put in the slot.
        * A slide-cut well gets the SLIDE's scale. Save Slide Wells writes the slide's scale into every
          well it cuts (a crop does not change µm/px); without it an opened well had no scale of its own,
          so Remove Debris refused or converted its 450 µm² cutoff at another scale than the slide's. That
          bundle carries no millimetres to re-derive a wells scale from, so a stated wells scale is WRITTEN
          here as well as re-derivable, and the written value stands wherever the entry cannot re-derive it.

        It goes into ``image_um_per_px`` and NEVER into ``um_per_px``, which is the landmark fit and which
        the export interlocks read as a registration; the two meet only in ``measurement_scale``. A value
        whose origin was never recorded is not put back. When nothing is stated, the scale the bright-field
        load set a moment ago from THIS image's own metadata stands — ``_apply_bf_loaded`` runs first on
        every open and assigns it unconditionally, so it is never the previously-open well's. A session
        saved before the source was recorded carries neither key and reopens as it always did, from the
        entry: a reopen cannot tell an untouched default from a typed one."""
        from raman.imaging.image_scale import (SCALE_SOURCE_WELL_GEOMETRY as _WELL_SRC,
                                               SCALE_SOURCE_WORDS)
        if "image_um_per_px_source" not in manifest:
            return True                               # saved before the source was: as it always did
        source = manifest.get("image_um_per_px_source")
        try:
            upp = float(manifest.get("image_um_per_px"))
        except (TypeError, ValueError):
            upp = None
        if source == _WELL_SRC and not (upp and upp > 0):
            return True                               # saved as its source only: re-derived from mm over circles
        if not (source in SCALE_SOURCE_WORDS and upp and upp > 0):
            return False                              # no scale stated, or no origin for it: keep this image's own
        said = f"from {SCALE_SOURCE_WORDS[source]}"
        self._state["image_um_per_px"] = upp
        self._state["image_um_per_px_source"] = source
        self._show_image_scale(upp, said, push_widget=False)
        self._log(f"  restored the pixel size in force when this was saved: {upp:.4f} µm/px, {said}.")
        return source == _WELL_SRC

    def _restore_image_layout(self, manifest):
        """Put back WHAT THE OPERATOR SAID this image is — one already-cropped well, or a slide holding
        several coverslips (:mod:`raman.session.image_layout`).

        UNCONDITIONAL, for the reason its neighbours here are: ``_state`` is one AppState reused for the
        whole run, so "assign only if the bundle names one" reads as "keep the PREVIOUSLY-OPEN
        session's answer", and the cost of that is filing this session the way the last one was filed.
        ``_apply_bf_loaded`` has already cleared it a few steps above, so a bundle written before the
        question existed reopens as "never answered" — which classifies exactly as it always did, and is
        the whole of requirement 7. Nothing is inferred here: a session is never read as one well or a
        slide because of which folder its file sits in (see that module's closing note).

        The answer is restored INSIDE the load's suspend-dirty bracket like every other manifest field,
        so reopening a bundle does not report unsaved changes for a value it just read back."""
        from raman.session import image_layout as _img_layout
        _img_layout.record_answer(self._state, manifest.get("image_layout"))
        # SHOW IT. Without this, reopening a well filed as One Already-Cropped Well left the permanent
        # "This Image Is" control reading whatever was ticked last — measured 2026-09-28: the control
        # said A Slide Holding Several Coverslips while the restored state said one_well and the floppy
        # would have filed it as a well. The control is the designated recovery surface for a wrong
        # answer, so a control that can disagree with the save is worse than no control. Guarded: the
        # restore must never abort over a widget, and a test double has no radio buttons to sync.
        try:
            self._sync_image_layout_row()
        except Exception:
            _logger.debug("could not re-state the image-layout control after a restore", exc_info=True)

    def _restore_fit_scale(self, manifest, path=None):
        """Put the saved LANDMARK-FIT SCALE back into ``state["fit_um_per_px"]``.

        UNCONDITIONAL, and set to None when the bundle states none. ``_state`` is one AppState reused for
        the whole run, so "assign only if the bundle names one" reads as "keep the PREVIOUSLY-OPEN well's
        fitted pixel size" — well B1's cell areas reported at a scale measured in well A1, silently.

        This is a MEASUREMENT and never a registration: it goes to ``fit_um_per_px``, which no export
        interlock reads, and never to ``um_per_px``, which four of them read as "is this mount
        registered". A committed well therefore reopens with its areas at the scale its operator
        measured AND its coordinate export still blocked until they re-register — the two answers
        `um_per_px` used to give at once (see ``image_scale``, and ``ImageState.fit_um_per_px`` for the
        4.04x this cost on Herb's well A5).

        An ordinary reopen re-derives the same number anyway, because ``_restore_landmarks`` re-fits the
        restored landmarks. This is what covers the cases it cannot: a committed well (whose landmarks
        are reduced to pixels-only on reopen), a well whose landmarks lost their stage coordinates, and
        every reader that is not the GUI.

        A bundle written before the key existed is RECOVERED rather than read as "no scale":
        ``manifest_scale.manifest_fit_um_per_px`` re-fits the manifest's own paired landmarks, which are
        a second, independent source for exactly this number and are still in the file even for a
        committed well whose live landmarks were just reduced to pixels-only. Junk is read as "no scale
        stated" rather than raised: this sits above the cells, gates, fluorescence and slide-region
        restores, and an exception here would abort all of them.

        A RECOVERED scale is reported WITH the residual of the fit it came from, and a recovery that
        cannot vouch for itself is refused upstream (``manifest_scale.refit``): "restored the landmark
        fit's measured pixel size" over a fit whose own landmarks miss by 99 µm would be this build's own
        rule broken — a number that cannot vouch for itself is not a measurement (review finding,
        2026-09-23)."""
        from raman.session.manifest_scale import manifest_fit_detail
        try:
            detail = manifest_fit_detail(manifest)
        except Exception:
            _logger.debug("could not read a saved fitted pixel size", exc_info=True)
            detail = None
        stated = None if detail is None else detail["um_per_px"]
        self._state["fit_um_per_px"] = stated
        if stated is not None:
            rms, n = detail.get("rms_um"), detail.get("n_landmarks")
            how = ("recorded in this bundle" if detail["origin"] == "recorded" else
                   "re-derived from this bundle's own paired landmarks")
            fit_of = ("" if rms is None or n is None else
                      f" Those {n} landmarks fit at RMS {rms:.2f} µm.")
            self._log(f"  restored the landmark fit's measured pixel size: {stated:.4f} µm/px ({how})."
                      f"{fit_of} Every cell area in this session is reported in µm² through it.")
        self._restore_capture_fit_scale(path, own=stated)

    def _restore_capture_fit_scale(self, path, *, own=None):
        """Put the CAPTURE's measured pixel size into ``state["capture_fit_um_per_px"]``, or clear it.

        A fit measures the CAPTURE and not the well it was placed in: every well cut from one capture is
        the same image at the same magnification (the capture id IS that image's SHA-256, and a crop does
        not change µm/px), so a fit obtained in ANY well of it measures all of them. This is what reaches
        the 14 siblings of Herb's well A5, which carry four unpaired landmark rows each and reported the
        objective table's 0.754884 while A5's own 20 landmarks measure 1.5182 — one plate table pooling
        square micrometres converted at two scales 2.011x apart (Herb's decision, 2026-09-23: use the
        Raman measured coordinates for the pixel size wherever they exist).

        UNCONDITIONAL, like the fit above and for the same reason: one AppState serves the whole run, so
        "assign only when the index names one" would read as "keep the previously-open well's capture".

        It goes into a slot NO export interlock reads, via ``image_scale.remember_capture_fit``, and under
        its OWN provenance tag — a well with no landmarks must never report "the landmark fit". Only the
        fit's MAGNITUDE travels; its pixel->stage map does not (A5's landmark pixels are well-local), which
        is why a well that has not been registered itself still refuses to export stage coordinates.

        A well WITH its own fit keeps it, and a disagreement with its capture's beyond
        ``image_scale.CAPTURE_FIT_AGREEMENT_TOL`` is REPORTED rather than averaged or silently resolved."""
        from raman.imaging import image_scale as _isc_cap
        from raman.session import capture_scale as _cap_scale
        try:
            detail = _cap_scale.capture_fit_for_bundle(path) if path else None
        except Exception:
            _logger.debug("could not read a capture's measured pixel size", exc_info=True)
            detail = None
        _isc_cap.remember_capture_fit(self._state, detail)
        if detail is None:
            return
        # CONTESTED FIRST, and in EVERY well of the capture. Two wells of one capture that measured its
        # pixel size differently are two measurements of one image, so the well that lost the comparison is
        # not the only one affected: every well reporting at the recorded number is reporting at a number
        # another well contradicts. The clash used to reach the python log on the one sync that read the
        # losing bundle and nowhere else (review finding, 2026-09-23).
        contested = _isc_cap.capture_fit_contest_sentence(self._state)
        if contested:
            self._log(contested, color="red")
        if own is None:
            self._log(f"  this well has no landmark fit of its own, so its areas are reported at the "
                      f"pixel size its CAPTURE was measured at: "
                      f"{float(detail['um_per_px']):.4f} µm/px, from "
                      f"{_isc_cap.capture_fit_words(detail)}. Every well cut from one capture is the same "
                      f"image at the same magnification, so a crop does not change µm/px.")
            return
        said = _isc_cap.capture_fit_disagreement_sentence(self._state)
        if said:
            self._log(said, color="red")

    def _warn_stored_debris_scale(self):
        """Say so when the debris verdicts STORED in this well were judged at a different µm/px than the
        one now in force.

        A verdict is judged, stored and re-derived in PIXELS, so the stored ones are internally
        consistent — but the µm² cutoff they came from was converted at whatever scale stood at the time,
        and that is recorded per cell (``debris_filter.policy``). Herb's A5 holds 231 exclusions judged at
        0.754884 µm/px from the objective, i.e. a 790 px² floor, while the well reopens reporting every
        area at the 1.5182 µm/px its own 20 landmarks measure — where that same floor is 1821 µm², 4.05x
        the rule as stated. On A5 the operator is saved by coincidence: the verdicts' scale happens to be
        the image scale, so the fit-vs-image warning covers it. Change the image scale instead — re-pick
        the objective, enter a well diameter — and the same mismatch is completely silent, while
        ``targeting_gating`` refuses a second Remove Debris while records exist, so the stale verdicts
        stand (review finding, 2026-09-23).

        The same 10% rule as the fit-vs-image sentence, for the same reason: below that the µm² cutoff is
        the same cutoff for practical purposes, and a line on every reopen is a line nobody reads. It
        BLOCKS nothing and re-labels nothing — which verdicts are right is the operator's decision, so
        this names the two numbers, what the stored floor costs under the scale now in force, and the two
        buttons that re-decide it."""
        from raman.imaging import image_scale as _isc
        from raman.imaging.debris_filter import MIN_AREA_UM2
        stored = None
        for cell in (self._state.get("mosaic_cells") or []):
            pol = cell.get("debris_policy") if isinstance(cell, dict) else None
            if isinstance(pol, dict) and _isc._positive(pol.get("um_per_px")) is not None:
                stored = pol
                break
        if stored is None:
            return                                  # no verdict on record: nothing to compare
        judged = _isc._positive(stored.get("um_per_px"))
        now, now_src = _isc.measurement_scale(self._state)
        if now is None:
            return                                  # no scale in force: the areas are honest px² already
        rel = (float(now) - judged) / judged
        if abs(rel) <= _isc.SCALE_DISAGREEMENT_TOL:
            return
        floor = _isc._positive(stored.get("min_area_px"))
        cost = ("" if floor is None else
                f" The {floor:g} px² floor they were judged by is {floor * float(now) ** 2:.0f} µm² at "
                f"the scale now in force, against the {MIN_AREA_UM2:g} µm² the rule states.")
        self._log(f"WARNING: the debris verdicts stored in this well were judged at {judged:.4f} µm/px, "
                  f"from {_isc.source_words(stored.get('um_per_px_source'))}, but every area here is now "
                  f"reported at {float(now):.4f} µm/px, from {_isc.in_force_words(self._state)} — "
                  f"{rel * 100:+.1f}% apart.{cost}{self._stored_debris_counts(now)} Nothing is blocked "
                  f"and nothing has been re-labelled. To re-decide them at the scale in force, press "
                  f"Restore Debris Exclusions and then Remove Debris.", color="red")

    def _stored_debris_counts(self, now):
        """How many stored verdicts a re-decision at ``now`` would actually change, as a clause.

        THE COUNT IS THE DECISION. "Your verdicts were judged at another scale" is a fact about the
        record; "2 of these 3 objects would be freed, and none would newly become debris" is what the
        operator is being asked to decide, and it is derivable from the records already in the file —
        every excluded object carries the four metrics and the policy that judged it
        (``debris_filter.count_reversals``, the one counting rule, shared with the reporting CLI so the
        app and the report cannot quote two different numbers). On Herb's slide the honest offer is 1156
        of 1412 verdicts freed across all 15 wells, and not one of the objects freed at the measured
        scale was ever measured by Raman, so freeing them loses nothing.

        OFFERED, never performed: this returns words. ``targeting_gating`` refuses a second Remove Debris
        while records exist, which is why the sentence sends the operator to Restore Debris Exclusions
        first."""
        from raman.imaging.debris_filter import count_reversals
        try:
            got = count_reversals(self._state.get("mosaic_cells") or [], now)
        except (TypeError, ValueError):
            return ""
        if not got["n_with_a_record"]:
            return ""
        unknown = ("" if not got["not_rederivable"] else
                   f", and {got['not_rederivable']} cannot be re-derived from their own records")
        return (f" Of the {got['n_with_a_record']} stored verdicts, {got['freed']} would be freed and "
                f"{got['become_debris']} more would become debris if they were re-decided at the scale "
                f"in force{unknown}.")

    def _warn_placeholder_acquisition(self, manifest):
        """Say so when a well opens with the placeholder acquisition settings an earlier Save Slide Wells
        wrote instead of the slide's (``slide_bundle.states_placeholder_acquisition``). Such a well
        collects one spectrum per cell at 0 s unless the operator notices, and a re-export from the same
        bundle does not change that: the bundle has to be rewritten, or the numbers set here."""
        from raman.session.slide_bundle import states_placeholder_acquisition
        if not states_placeholder_acquisition(manifest):
            return

        def _num(key):                     # as the bundle states it; a missing key is not made up
            try:
                return f"{float(manifest[key]):g}"
            except (KeyError, TypeError, ValueError):
                return "not stated"
        self._log(f"This well was cut from its slide by an earlier Save Slide Wells, which wrote "
                  f"placeholder acquisition settings instead of the slide's: Points per cell "
                  f"{_num('points_per_cell')}, Blanks {_num('blanks')}, Integration "
                  f"{_num('acq_integration_s')} s, Accumulations {_num('acq_accumulations')}, Laser "
                  f"power {_num('laser_power_mw')} mW, Cells to collect per well "
                  f"{_num('max_cells_per_well')}. Open the slide and press Save Slide Wells again, or "
                  f"set Points per cell, Blanks, Integration, Accumulations, Laser power and Cells to "
                  f"collect per well in this well before exporting.", color="orange")

    def _restore_slide_wells(self, rec):
        """Restore each region's SHAPE (the circular wells), and nothing else.

        UNCONDITIONAL, like ``_restore_seg_params`` and ``_restore_slide_regions``: ``_state`` is one
        AppState reused for the whole run, and ``session_io`` leaves a member ``None`` BOTH when it is
        absent and when its decode raised and was swallowed. So ``if rec:`` would mean "keep the
        PREVIOUS slide's circles" — this slide's cells judged against another slide's wells, silently.
        A session saved before shapes existed simply has none, which is exactly ``{}`` = "every region
        is a rectangle", the behaviour every consumer already has.

        Deliberately does NOT refresh anything: ``_restore_slide_regions`` runs immediately after and
        rebuilds the items and the summary once, with the shapes already in place. Coercion is
        ``capture_split.normalize_well_shapes`` and happens there and nowhere else, so an unreadable
        circle falls back to its rectangle rather than crashing the load. That fallback is SAID, by
        well: a well that lost its circle is judged by its clipped box again, so the next split counts
        the box's corner cells into it, and without the line nothing would show that it happened.
        """
        from raman.session.capture_split import normalize_well_shapes
        parsed = normalize_well_shapes(rec)
        self._state["slide_region_wells"] = parsed        # UNCONDITIONAL — see the docstring
        if parsed:
            self._log(f"  restored {len(parsed)} circular well(s): {', '.join(sorted(parsed))}.")
        if isinstance(rec, dict):
            dropped = sorted(set(map(str, rec)) - set(parsed))
            if dropped:
                self._log(f"  {len(dropped)} saved well circle(s) could not be read and fall back to "
                          f"their boxes: {', '.join(dropped)}.", color="orange")

    def _restore_slide_regions(self, rec, wells_scale=True):
        """Restore the multi-coverslip split, and refresh everything gated on it.

        ``wells_scale`` says whether the wells' scale was the one in force when the session was saved
        (``_restore_image_scale``); only then is it re-derived from the restored outlines.

        UNCONDITIONAL, like ``_restore_seg_params``: ``_state`` is one AppState reused for the whole
        run, so ``if rec: self._state[k] = rec`` would mean "keep the PREVIOUS session's coverslip
        boxes" whenever a session carries none — silently splitting one slide by another slide's
        geometry. A session saved before regions were persisted simply has none.

        JSON gives lists back where tuples went in; consumers index [0..3] and coerce at the
        boundary, so the shape is normalised to a 4-tuple of floats here and nowhere else.
        """
        parsed = {}
        if isinstance(rec, dict):
            for wid, roi in rec.items():
                try:
                    x, y, w, h = (float(v) for v in tuple(roi)[:4])
                except (TypeError, ValueError):
                    _logger.debug("session carried an unusable slide region for %r: %r", wid, roi)
                    continue
                parsed[str(wid)] = (x, y, w, h)
        self._state["slide_regions"] = parsed        # UNCONDITIONAL — see the docstring
        if parsed:
            self._log(f"  restored {len(parsed)} coverslip region(s): {', '.join(sorted(parsed))}.")
        # Put the boxes back ON THE IMAGE (this also clears any left over from the previous session),
        # then re-gate "Save Slide Wells" and "Segment each coverslip separately".
        self._restore_region_boxes(wells_scale=wells_scale)
        self._refresh_slide_regions_summary()

    def _restore_seg_params(self, rec):
        """Put the Cellpose settings that produced this well's cells back into the state AND the
        widgets.

        Both matter, for different reasons. The state is what "Find More Cells" steps forward from.
        The widgets are what an operator reads back when writing up their method — leaving them at
        Cellpose's defaults over cells made at flow 0.8 / cellprob -3.0 misreports the analysis.

        Assignment is UNCONDITIONAL, and that is load-bearing rather than stylistic. ``_state`` is one
        object mutated in place across every session open, so "assign only if the payload has it"
        means "keep whatever the PREVIOUSLY-OPEN well left here" — the carryover class that once put
        one well's labels, cells and nucleus mask under another well's image. A well with no record
        must end up with NO record, not the last well's, or its next save would inherit settings that
        never produced its cells. Same reason the knobs fall back to Cellpose's defaults rather than
        keeping whatever the previous well showed.

        Sessions saved before these were persisted carry nothing, which is reported rather than
        guessed at: the settings that made those cells are genuinely unknown.
        """
        from raman.imaging.segment_mosaic import SENSITIVITY_STEPS
        parsed = None
        if isinstance(rec, dict):
            try:
                parsed = dict(rec)
                parsed["flow_threshold"] = float(rec["flow_threshold"])
                parsed["cellprob_threshold"] = float(rec["cellprob_threshold"])
            except (KeyError, TypeError, ValueError):
                _logger.debug("session carried an unusable seg_params record: %r", rec)
                parsed = None
            parsed = _with_per_well_records(parsed, rec)
        self._state["seg_params"] = parsed          # UNCONDITIONAL — see the docstring
        base = parsed if (parsed or {}).get("flow_threshold") is not None else SENSITIVITY_STEPS[0]
        for widget, value in ((getattr(self, "_seg_flow_thr", None), base["flow_threshold"]),
                              (getattr(self, "_seg_prob_thr", None), base["cellprob_threshold"]),
                              (getattr(self, "_seg_mosaic_diam", None),
                               (parsed or {}).get("diameter_px"))):
            if widget is None or value is None:
                continue
            try:
                widget.blockSignals(True)      # a restore is not an edit
                widget.setValue(float(value))
            finally:
                widget.blockSignals(False)
        refresh = getattr(self, "_refresh_sensitivity_label", None)
        if callable(refresh):
            refresh()
        # The color these cells were segmented on becomes the "Fluorescence channel" choice again, so Segment
        # Cells / Find More Cells on the reopened well runs on that stain. It is applied when the colors are
        # (they are restored after this). Only a record naming a real color moves it: a bright-field run or a
        # session saved before the input was recorded names none, and the operator's own choice stands.
        from raman.imaging.fl_slots import SLOT_BY_CID
        _seg_cid = (parsed or {}).get("fl_cid")
        if isinstance(_seg_cid, str) and _seg_cid in SLOT_BY_CID:
            self._seg_fl_choice = _seg_cid
            refresh_fl = getattr(self, "_refresh_seg_fl_channel_combo", None)
            if callable(refresh_fl):
                refresh_fl()
        if parsed is None and (self._state.get("mosaic_cells") or []):
            # Saved before the settings travelled with the cells. Worth saying: "Find More Cells" has
            # nothing to step forward FROM, so it starts from Cellpose's defaults and its first press
            # may well find fewer cells than are already here.
            self._log("These cells were saved without the Cellpose settings that produced them, so "
                      "the detector starts from its defaults. Re-run Segment Cells at the setting you "
                      "want before using Find More Cells, or the next pass may find fewer.",
                      color="orange")

    def _restore_fl(self, bundle, manifest, names, path):
        # 14. Fluorescence colors (after cells + gates, so the restored readouts and gates survive).
        #
        # CLEAR-THEN-RESTORE, every color, unconditionally. A color's record is not inert without an
        # image: "Add Tiff File" on a row whose record survived is a REPLACE, which keeps that record's
        # rotation, and the alignment offset rides on the record too. A record left over from the
        # previously-open session would land the next file 90/180/270° off and pre-nudged by another
        # well's alignment — and every per-cell readout would then be sampled at the wrong pixels.
        # These writes go through the `_fl` alias, which the carryover AST guard cannot see; they are
        # pinned behaviourally in test_session_carryover.py instead.
        _fl = self._state.get("fl")
        if not isinstance(_fl, dict):
            _logger.warning("[session] fluorescence restore skipped: the fl state slot is missing")
            return
        from raman.imaging import fl_slots as _fls
        _fls.channels(_fl).clear()
        _items = [_it for _it in (bundle.get("fl_channels") or []) if isinstance(_it, dict)]
        # Per-color readout provenance — restored whether or not a color's image decodes, because it
        # describes the readouts (restored earlier), not the image.
        _fl["readout_flatfield"] = {
            str(_it["meta"].get("cid")): dict(_it["meta"]["readout_flatfield"])
            for _it in _items
            if isinstance(_it.get("meta"), dict)
            and isinstance(_it["meta"].get("readout_flatfield"), dict)}
        for _slot in _fls.SLOTS:
            try:
                self._clear_fl_channel_items(_slot.cid)
            except Exception:
                _logger.warning(f"[session] clearing the {_slot.label} fluorescence overlay failed",
                                exc_info=True)
        for _it in _items:
            try:
                self._restore_fl_channel(_it)
            except Exception as _fe:
                _logger.warning(f"[session] a fluorescence color could not be restored: {_fe}")
                self._log(f"⚠ A fluorescence color in this session could not be restored ({_fe}).",
                          color="orange")
        try:
            self._rebuild_fl_rows()
            self._refresh_fl_status()
            self._refresh_gate_channel_combo()
            self._sync_fl_offset_controls()
        except Exception:
            _logger.warning("[session] refreshing the fluorescence rows after restore failed",
                            exc_info=True)

    def _restore_fl_channel(self, item):
        """Restore ONE color from a session bundle entry ``{"meta", "res", "error", "path", "in_bundle"}``
        (session_io._assemble_fl_bundle); True if its image was applied.

        The color's metadata — name, mode, rotation, alignment offset, original file name, collapse rule
        — is written WHETHER OR NOT the image decoded or applied, so a missing or unreadable file, or an
        image whose apply raises, leaves a metadata-only row that still owns its per-cell readouts and
        gate (restored earlier under this color's id) instead of orphaning them. The image is applied
        with ``restoring=True`` (which keeps this color's readouts, gate and provenance) and then
        re-placed at the restored offset.

        A metadata-only color whose original IS embedded in the bundle keeps what a later Save needs to
        keep that original: the member's scratch extract as ``path`` (``fl_save_block`` re-embeds any
        color whose file exists, plane or not) and the bundle's recorded shape as ``saved_shape``. When
        the member could not even be streamed out (a damaged zip entry), ``embedded_unreadable`` records
        why, so that Save says it is leaving the image out. Both are runtime-only record fields. The
        extract is deliberately not deleted here: it lives in the session scratch, whose lifetime is the
        open session (session_io's scratch note)."""
        from raman.core import app_state as _app_state
        from raman.imaging import fl_slots as _fls
        _st = _app_state.FLChannelState.from_dict(item.get("meta"))     # ValueError on a non-color id
        _label = _fls.SLOT_BY_CID[_st.cid].label
        _res = item.get("res")
        _why = item.get("error")
        _extract = item.get("path") or None        # this color's embedded original, streamed out
        _in_bundle = bool(item.get("in_bundle"))
        # The experiment's kept copy it was read from (schema 5), so a Save writes the reference back.
        _shared = item.get("shared") or None
        # Name what actually went wrong: "file not found" told the operator to hunt for a file that was
        # sitting in the session bundle all along.
        if _shared:
            _problem = "its image, kept in the experiment's captures folder, could not be decoded"
        elif _extract:
            _problem = "its image is in the session file but could not be decoded"
        elif _in_bundle:
            _problem = "its image is in the session file but could not be read out of it"
        else:
            _problem = "file not found"
        _ok = False
        if _res is not None:
            _problem = "its image could not be applied"
            # The per-colour applier returns True or raises (Section 2a); a False would be a contract
            # break and is handled defensively. A raise is the real failure mode and is caught HERE, not
            # left to _restore_fl's catch-all: escaping would skip the metadata write below, leaving
            # this colour's readouts and gate on no row.
            try:
                _ok = bool(self._apply_fl_channel_loaded(_res, _st.cid, restoring=True,
                                                         orig_name=_st.orig_name))
                if not _ok:
                    _why = "the display apply returned False"
            except Exception as _ae:
                _logger.warning(f"[session] applying the {_label} fluorescence image failed",
                                exc_info=True)
                _why = f"{type(_ae).__name__}: {_ae}"
        _fl = self._state.get("fl")
        _rec = _fls.ensure_channel(_fl, _st.cid)
        _rec.update(name=_st.name, mode=_st.mode, rot=_st.rot, offset=list(_st.offset),
                    orig_name=_st.orig_name, collapse=_st.collapse, file_missing=not _ok,
                    shared=_shared, canvas_confirmed=_st.canvas_confirmed)
        _shown = _st.name or _label
        if _ok:
            self._place_fl_channel_items(_st.cid)
            self._log(f"  restored {_label} fluorescence ({_shown})")
            return True
        # Even a half-applied plane goes; the embedded original's extract (if any) stays for the Save.
        _rec.update(plane=None, path=_extract, base_levels=None, capture_field=None)
        _meta_shape = (item.get("meta") or {}).get("shape")
        try:
            _rec["saved_shape"] = [int(n) for n in _meta_shape[-2:]] if len(_meta_shape) >= 2 else None
        except (TypeError, ValueError):
            _rec["saved_shape"] = None
        if _in_bundle and not _extract:
            _rec["embedded_unreadable"] = _why or "its image could not be read out of the session file"
        self._clear_fl_channel_items(_st.cid)
        _kept = (", and the well still points at the kept image when it is saved" if _shared else
                 ", and the image stays in the session file when it is saved" if _extract else "")
        self._log(f"⚠ {_label} fluorescence ({_shown}): {_problem} — {_why or 'no image was saved'}. "
                  f"Its per-cell readouts and gate were kept for now{_kept}. Adding the file again with Add "
                  f"Tiff File in the {_label} row keeps its rotation and alignment but discards its per-cell "
                  f"readouts and gate — compute per-cell readouts and set its gate again afterwards.",
                  color="orange")
        return False

    def _read_session(self, path, progress_cb=None):
        """Thin delegator to session_io.read_session (roadmap E6). Also remembers the session's path:
        the interrupted-round record (P2-1) lives beside the session file, so Commit/Discard/reopen
        need to know where 'beside' is. ``progress_cb`` (optional, worker-thread) reports read
        fraction 0..1 for the load-progress dialog; None (headless / scripting) is a silent no-op."""
        from raman.session import session_io as _sio
        bundle = _sio.read_session(
            path, read_bf_arrays=self._read_bf_arrays,
            read_fl_arrays=self._read_fl_channel_legacy,     # a "max" color (a v3 session's image)
            read_fl_channel=self._read_fl_channel,           # a "plane" color (every v4 load)
            progress_cb=progress_cb)
        # Only once the read has SUCCEEDED: a refused read (a well whose kept capture file is missing
        # or altered, a frozen-labels mismatch) leaves the session that is still open — and a later
        # Save must go to ITS file, not to the one that could not be opened.
        self._state["session_path"] = path
        return bundle

    def _restore_well_working_files(self, bundle, manifest, names, path):
        # 6b. The well's own working files (2026-10-21): its exclusions audit trail, extracted by the read into
        # this load's scratch, and the key its Results embedding cache is named by. UNCONDITIONAL, like the
        # point list: a well whose bundle holds no log starts with none, never the previous well's. Then the
        # bundled embedding cache is MERGED into this well's cache file — after the key is this well's, which
        # is why the read no longer writes it.
        from raman.core.app_state import new_results_cache_key
        self._state.update(exclusions_log_path=bundle.get("exclusions_log_path") or None,
                           exclusions_log_foreign=bundle.get("exclusions_log_foreign_bytes") or None,
                           results_cache_key=bundle.get("results_cache_key") or new_results_cache_key())
        _emb = bundle.get("results_emb_bytes")
        if _emb:
            try:
                from raman.analysis import embedding_cache as _ec
                _ec.merge_cache_bytes(self._results_embcache_path(), _emb)
            except Exception as _re:
                _logger.warning(f"[session] results embedding cache restore skipped: {_re}")

    def _restore_scan(self, bundle, manifest, names, path):
        # 7. Raman scan (re-applies the coverage overlay).
        #
        # COVERAGE ONLY on reopen — and reopen is now the ONLY caller: the "Load Raman Scan File"
        # button was deleted on 2026-07-22 (import is strictly one file per focal band). The
        # function's feed_analysis=True half also merges the scan's spectra (cells + blanks) into
        # band_results, but that must not happen here: this step
        # runs BEFORE _restore_display, which is where band_results is cleared of the
        # previously-open session's data and rehydrated from THIS session's bundled npz. Merging
        # at this point would seed off another well's spectra, and would then be overwritten
        # moments later anyway. The blanks are not lost by skipping it — they are in the npz.
        if bundle.get("scan_path"):
            try:
                self._apply_scan_from_path(bundle["scan_path"], feed_analysis=False)
            except Exception as _sce:
                _logger.warning(f"[session] scan apply skipped: {_sce}")

    def _restore_point_list(self, bundle, manifest, names, path):
        # 6. Point list (path only; no stale overlay — gate workflow draws its own)
        # UNCONDITIONAL, same carryover reason as `labels`: a session that exported no point list (or
        # whose exported file has since moved away — the save only bundles a path that still exists)
        # must not inherit the PREVIOUSLY-OPEN session's. "Load scan file", the coverage view and the
        # remaining-targets export all parse this CSV against `labels`, which IS cleared per session,
        # so an inherited path maps THIS session's measured spectra onto cells by the other session's
        # point names. `None` is the field default and every reader gates on it being falsy.
        self._state["point_list_path"] = bundle.get("point_list_path") or None
        self._cells_item.setData([], [])
        self._blanks_item.setData([], [])
        self._update_dot_sizes()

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

    def _restore_bf(self, bundle, manifest, names, path):
        # 1. BF (resets corners + view + invalidates FL, like a fresh load).
        self._apply_bf_loaded(bundle["bf"])
        # The image this session's file holds — how the floppy tells it from one loaded over it later.
        self._state["_session_bf_path"] = self._state.get("bf_path")
        # ...and the FILE it was opened from, with that image, kept apart from the save target: a session
        # opened from X and saved again as Y is still X's image (work_in_an_experiment.holds_the_session_on_
        # screen — the plate with no experiment open reads X as its A1).
        self._state.update(_opened_session=(str(path) if path else None, self._state.get("bf_path")))
        _bf_stored = manifest["bright_field"]["stored_as"]
        _orig = manifest["bright_field"].get("filename", _bf_stored)
        self._state["bf_orig_name"] = _orig
        self._lbl_bf_filename.setText(_orig)
        self._lbl_bf_filename.setStyleSheet("color: black;")

    def _apply_session(self, bundle):
        """Main-thread half of a session open: push the decoded bundle into
        the viewer + widgets + state, mirroring the original restore order.
        MUST run on the GUI thread."""
        from raman.session import session_io as _sio
        manifest = bundle["manifest"]; names = bundle["names"]
        path = bundle["path"]
        # Keep the manifest reachable: Append Acquisition seeds a LEGACY well's original-round date
        # from its `created` save stamp. The computer clock cannot serve there — that data was measured
        # in the past — so this stamp is the only real signal available for the default.
        self._state["session_manifest"] = manifest

        # Absence of a mean blank must read as absence — the co-primary RAW arm's subtrahend.
        # ``background_spectrum`` is runtime-only (never serialized), has exactly ONE writer (the
        # Explore band-build _apply) and is read by Ask / Group Stats / band assignments as the
        # vector subtracted from the RAW spectra. Nothing reset it on load, so any route to analysis
        # that does not complete a band build — a session with no band results, a cancelled build, an
        # early-returning one — left the PREVIOUS session's blank resident and the panels subtracted
        # it from THIS session's raw spectra. Cleared FIRST, before any _restore_* runs: a completed
        # band build re-populates it exactly as it does today.
        self._state["background_spectrum"] = None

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
        self._restore_acquisition_sessions(bundle, manifest, names, path)
        self._restore_params(bundle, manifest, names, path)
        self._restore_labels(bundle, manifest, names, path)
        self._restore_point_list(bundle, manifest, names, path)
        self._restore_well_working_files(bundle, manifest, names, path)
        self._restore_scan(bundle, manifest, names, path)
        self._restore_stitch(bundle, manifest, names, path)
        self._restore_cells(bundle, manifest, names, path)
        self._restore_gates_and_overlays(bundle, manifest, names, path)
        # AFTER the cells (the verdict records live on them) and after _restore_params, which put the
        # scale in force back. Guarded like its siblings: a warning must never abort a restore.
        try:
            self._warn_stored_debris_scale()
        except Exception:
            _logger.debug("stored-debris scale check after restore skipped", exc_info=True)
        self._restore_sensor_placement(bundle, manifest, names, path)
        self._restore_fl(bundle, manifest, names, path)
        self._restore_display(bundle, manifest, names, path)

        # Re-state the round controls now that EVERYTHING is in, band_results included.
        # _restore_acquisition_sessions already refreshed them, but it runs 3rd and _restore_display —
        # which sets _state["band_results"] — runs last. Append is gated on measured cells, so that
        # early refresh necessarily reads band_results=None and greys the button out; without this
        # second call it would stay greyed on a fully-measured well, which is the only kind of well
        # Append is for. Cheap and idempotent; the restore order itself is load-bearing and pinned by
        # test, so the refresh moves rather than the order.
        try:
            self._refresh_round_ui()
        except Exception:
            _logger.debug("round UI refresh after restore skipped", exc_info=True)

        # This bundle IS the open session now, so the previous one's extracted images are
        # unreachable and can go. Committing HERE, not at the end of the worker-thread read,
        # is what keeps a failed load from deleting the still-displayed session's files.
        _sio.commit_session_scratch()

        # A just-loaded session matches its file on disk → clean. This also stamps the title bar with
        # the loaded file's name + "Saved" (session_path was set in _read_session).
        self._mark_clean()

    def _load_session(self, path=""):
        """Interactive session open: read + decode on a worker thread behind
        the busy dialog, then apply on the main thread when ready.

        ``path`` is the bundle to open; without one the window's own file picker asks. It is passed by
        File ▸ Open Experiment (2026-10-10), which has already asked — one picker there offers
        both an experiment and a bundle — and must not ask a second time. Everything after the question is
        shared, because a 1.03 GB bundle read on the UI thread would freeze the window either way."""
        from raman.app import dialogs
        import os as _os
        path = str(path or "") or dialogs.get_open_file(
            self, "Open session", start_dir=self._sessions_dir(),
            filt="Session bundle (*.zip)")
        if not path:
            return
        if self._state.get("_restoring"):
            self._log("A session is already loading — please wait.", color="orange")
            return
        self._state["_restoring"] = True
        self._show_loading(f"Opening {_os.path.basename(path)} …")
        def _on_done(res):
            self._state["_restoring"] = False
            if isinstance(res, Exception):
                self._hide_loading()
                self._log(f"ERROR loading session: {res}", color="red")
                return
            try:
                # The load dialog is the ONE progress indicator for the whole load; suppress the
                # child (autobuild) busy dialogs that would otherwise stack on top of it. Set BEFORE
                # _apply_session, since restoring the display kicks an async autobuild.
                self._state["_suppress_busy"] = True
                self._set_load_progress(48, "Restoring session")
                self._apply_session(res)
                # A session FILE opened by hand is not the open well's unless it is that well's own
                # bundle: the experiment decides, and lets the well go if not (``session_opened``).
                _opened = (self._targeting_shared or {}).get("session_opened")
                if callable(_opened):
                    try:
                        _opened(path)
                    except Exception:
                        _logger.exception("the experiment could not be told a session file was opened")
                # Eager-build EVERY mode now so the first click into Explore/Results/Help is instant
                # (the operator asked to wait longer up front rather than pay a per-tab delay). This is
                # the INTERACTIVE path only; the headless _load_session_path skips warm, so scripts and
                # the GUI golden are unaffected. warm drives the 55→100% band of the progress bar.
                _warm = self._targeting_shared.get("warm_all_modes")
                if _warm:
                    _warm(self._set_load_progress)
            except Exception as exc:
                import traceback
                traceback.print_exc()
                self._log(f"ERROR applying session: {exc}", color="red")
            finally:
                self._state["_suppress_busy"] = False
                self._hide_loading()

        from raman.core import qt_worker as _qw
        self._state["_restore_sig"] = _qw.run_task(
            lambda task: self._read_session(path, task.report),
            on_done=_on_done,
            on_progress=lambda frac: self._set_load_progress(
                int(45 * max(0.0, min(1.0, float(frac)))), "Reading session"),
            name="session-load")

    def _set_load_progress(self, pct, msg=None):
        """Drive the load busy-dialog as a DETERMINATE percent bar. No-op when there is no dialog
        (headless / scripted loads), so _load_session_path and unit tests are unaffected."""
        b = getattr(self, "_busy", None)
        if b is None:
            return
        try:
            if msg:
                b.show(msg)               # relabel (keeps the dialog up)
            b.progress(int(max(0, min(100, pct))), 100)
        except Exception:
            _logger.debug("load progress update skipped", exc_info=True)

    def _load_session_path(self, path):
        """Non-interactive session load (no file dialog, synchronous): read the bundle and apply it
        on the calling thread. For scripting / the headless GUI-capture harness. Returns the decoded
        bundle. Uses the SAME _read_session + _apply_session as the interactive load."""
        bundle = self._read_session(path)
        self._apply_session(bundle)
        return bundle
