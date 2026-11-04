"""targeting_registration.py — TargetingWindow.RegistrationMixin: Scan-to-image registration: landmark corners, stage coordinates, affine fit + fit-accuracy, scale-bar geometry.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.core import acquisition_session as _ras_r
from raman.targeting.targeting_common import (
    _tgeo,
    _logger,
    _lm_num,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


#: The clause appended to the fit-accuracy readout when the image's own scale disagrees with the fit by
#: more than ``image_scale.SCALE_DISAGREEMENT_TOL``. A CONSTANT because ``_restate_scale_in_force`` both
#: appends and strips it: it now runs when either side of the comparison changes, so it has to be able to
#: take its own warning back off a label it did not rebuild.
_FIT_DISAGREE_SUFFIX = "  —  the image's own scale disagrees, see the log"


class RegistrationMixin(_Base):
    # Landmark-table columns: (header label, fixed column width in px). Shared by the header row
    # (built in targeting_window.open) and the per-row cells (_rebuild_landmark_table) so the centered
    # headers line up over their inputs. Names are Title Case (house style); "Residual" replaces the
    # old "resid" and is centered over its display.
    _LM_COLUMNS = (("Name", 36), ("Pixel", 36), ("Stage X", 52),
                   ("Stage Y", 52), ("Focus Z", 52), ("Residual", 50))

    def _next_landmark_to_place(self):
        """Index whose pixel the next image-click fills: the armed landmark
        (if still missing a pixel), else the first landmark without a pixel."""
        return _tgeo.next_landmark_to_place(self._state["landmarks"], self._state.get("active_landmark"))

    def _corner_count(self):
        """How many landmarks are complete (both pixel + stage)."""
        from raman.core import landmarks as _lmk
        return _lmk.n_complete(self._state["landmarks"])

    def _corner_pts(self):
        """Pixel coords [[x, y], ...] of the COMPLETE landmarks, in order —
        the fit / draw / ROI sites consume this (name kept for those
        callers). Aligned with _read_stage_pairs()."""
        from raman.core import landmarks as _lmk
        return [[float(lm["pixel"][0]), float(lm["pixel"][1])]
                for lm in _lmk.complete_landmarks(self._state["landmarks"])]

    def _read_stage_pairs(self):
        """[[x, y], …] stage µm for the COMPLETE landmarks (both pixel +
        stage), in the same order as _corner_pts(); None if fewer than 3."""
        from raman.core import landmarks as _lmk
        comp = _lmk.complete_landmarks(self._state["landmarks"])
        if len(comp) < 3:
            return None
        return [[float(lm["stage"][0]), float(lm["stage"][1])] for lm in comp]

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
        """Spot radius in BF pixels, or None if no scale / NA yet.

        Converting a spot DIAMETER in µm into pixels needs a scale, not a registration, so this asks
        :func:`image_scale.measurement_scale`. The error circle beside it is different and stays on
        ``_fit_worst_px``: that radius IS the fit's residual and is meaningless without the fit."""
        from raman.imaging.image_scale import measurement_scale as _ms_spot
        d = self._laser_spot_diam_um()
        umpp = _ms_spot(self._state)[0]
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
        from raman.core import landmarks as _lmk
        allpx = [lm["pixel"] for lm in self._state["landmarks"] if lm.get("pixel")]
        if allpx:
            self._corners_item.setData([p[0] for p in allpx],
                                  [p[1] for p in allpx])
        else:
            self._corners_item.setData([], [])
        self._redraw_accuracy_limit()

    def _redraw_accuracy_limit(self):
        """Draw the accuracy-limit outline and its readout. The outline is where the expected targeting error
        reaches the limit (a disc around the landmarks' centroid, core.landmarks.AccuracyRegion) — the export
        boundary since 2026-10-02, replacing the landmark hull: the fit extrapolates, so cells beyond the
        landmarks are targeted unless too far. Called on every refit (both branches of _refresh_fit_accuracy),
        every landmark edit and every change of the limit, so what is drawn is the region the export uses; it
        used to be redrawn only on a landmark click, and a refit from the stage fields left it standing
        (Herb, 2026-10-21). Hidden while Show Accuracy Limit is off."""
        import numpy as _np
        try:
            region = self._accuracy_region()
        except Exception:
            region = None
        if self._polygon_item is not None:
            try:
                r = region.radius_px() if region is not None else 0.0
                if r > 0:
                    t = _np.linspace(0, 2 * _np.pi, 181)
                    self._polygon_item.setData(region.centroid[0] + r * _np.cos(t),
                                               region.centroid[1] + r * _np.sin(t))
                else:
                    self._polygon_item.setData(_np.array([], float), _np.array([], float))
                _btn = getattr(self, "_btn_accuracy_limit", None)
                self._polygon_item.setVisible(_btn is None or _btn.isChecked())
            except Exception:
                _logger.debug("accuracy-limit outline redraw skipped", exc_info=True)  # cosmetic
        lbl = getattr(self, "_lbl_accuracy_limit", None)
        if lbl is not None:
            text, warn = self._accuracy_limit_readout(region)
            lbl.setText(text)
            lbl.setStyleSheet("color: #a05a00;" if warn else "color: gray;")
            lbl.setVisible(bool(text))

    def _accuracy_limit_readout(self, region):
        """``(text, warn)`` for the line under the limit: how far from the landmarks the limit reaches and how
        many cells it keeps, or — when nowhere is within it — the best this fit reaches and how to do better.
        Empty with no fit."""
        if region is None:
            return "", False
        lim = f"{region.limit_um:g} µm"
        r = region.radius_px()
        if r <= 0:
            return (f"No cell is within the {lim} accuracy limit: the best this fit reaches is "
                    f"{region.best_error_um():.1f} µm, at the landmarks' centre. Add landmarks spread across "
                    f"the well, or raise the limit."), True
        umpp = self._state.get("um_per_px")
        if umpp:
            r_um = r * float(umpp)
            where = (f"within {r_um / 1000:.2f} mm of the landmarks' centre" if r_um >= 1000
                     else f"within {r_um:.0f} µm of the landmarks' centre")
        else:
            where = "around the landmarks"
        cells = [c for c in (self._state.get("mosaic_cells") or []) if not c.get("excluded")]
        if not cells:
            return f"Accuracy limit {lim}: {where}.", False
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        n_out = len(region.beyond_limit(cells, fac))
        return (f"Accuracy limit {lim}: {where}. {len(cells) - n_out} of {len(cells)} cells inside, "
                f"{n_out} left out." + (" Add landmarks nearer them, or raise the limit." if n_out else "")), bool(n_out)

    def _toggle_accuracy_limit(self, on):
        """Show Accuracy Limit: the outline on or off (on by default). Only the drawing — the limit still holds
        cells back while it is hidden."""
        if self._polygon_item is not None:
            self._polygon_item.setVisible(bool(on))
        self._btn_accuracy_limit.setText("Hide Accuracy Limit" if on else "Show Accuracy Limit")

    def _hide_err_circle(self):
        """Take the error circle off the image and its button back to Show. With no fit there is no error to
        draw; left up, it sat over a new bright field at the old fit's size with its button still on Hide
        (Herb, 2026-10-21)."""
        circ = getattr(self, "_err_circle", None)
        if circ is not None:
            circ.setVisible(False)
        btn = getattr(self, "_btn_err_circle", None)
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)
            btn.setText("Show Error Circle")

    def _refresh_fit_accuracy(self):
        """Fit over the complete landmarks and report RMS + per-landmark
        residuals (worst highlighted in its table row) so a mistyped coord is
        easy to spot. Publishes µm/px early (Explore Cell Area axis). Needs ≥3
        complete landmarks (pixel + stage)."""
        import numpy as _np
        from raman.core import landmarks as _lmk
        try:                                  # multi-coverslip: the per-coverslip coverage warning
            self._refresh_slide_regions_summary()   # tracks the landmarks this fit is built from
        except Exception:
            _logger.debug("slide regions summary refresh skipped", exc_info=True)
        lms = self._state["landmarks"]
        comp = _lmk.complete_landmarks(lms)
        bf = self._state.get("bf_img")
        for rw in self._lm_row_widgets:                    # clear residual cells
            rw["res"].setText("—")
            rw["res"].setStyleSheet("color: gray; font-size: 11px;")
        if len(comp) < 3 or bf is None:
            # No valid fit -> DROP the fit-derived values so nothing downstream reads a registration
            # that no longer exists: _toggle_err_circle gates on _fit_worst_px (its "no fit yet" guard
            # then fires). Otherwise "Clear all" landmarks leaves the error-circle drawable at the
            # DELETED fit's precision while the text correctly says "need >=3" (task_48230369).
            # Clear both by SETTING them to None (not popping): both readers use _state.get(...) +
            # `not r`, so present-None ≡ absent here, and set-None is the form a routed key requires (a
            # routed key can't be popped/deleted). This makes _fit_worst_px ready to route into
            # RegistrationState (backlog A2) alongside um_per_px, which is already routed.
            #
            # Clearing um_per_px here is what makes it mean REGISTRATION rather than "pixel size", and
            # it is load-bearing: reopen_export_block_reason reads `um_per_px is None` to keep a
            # re-mounted committed well's coordinate export blocked, and _restore_acquisition_sessions
            # calls THIS METHOD one line after apply_reopen_safe_state nulls it. A fallback to any
            # non-landmark scale here (the image's metadata, the objective pick) would therefore
            # re-arm the export on a slide whose pixel->stage map is unknown — measured 2026-09-07,
            # and pinned by test_targeting_export. Measurements that need only a SCALE do not read
            # this field: cell area, µm gating and the laser-spot overlay go through
            # image_scale.measurement_scale, which falls back to state["image_um_per_px"] and is
            # untouched by the fit. A pixel size is not a calibration; the two now have two fields.
            self._state["_fit_worst_px"] = None       # error-circle radius: no fit -> no radius
            self._state["um_per_px"] = None           # routed AppState field (default None)
            # `fit_um_per_px` is DELIBERATELY LEFT STANDING. What is gone here is the REGISTRATION —
            # this mount's pixel->stage map — and not the knowledge of how big a pixel on this image is;
            # unmounting a slide, clearing the landmark table or reopening a committed well does not
            # change the optics. Two paths depend on it surviving: a committed well, whose
            # apply_reopen_safe_state nulls um_per_px and reduces the landmarks to pixels-only one line
            # before this method runs, and a session restore that puts the saved fitted scale back. Were
            # it cleared here, both would fall back to the image's own scale and report every area at it
            # — the 4.04x measured on Herb's well A5 on 2026-09-23. Only a NEW BRIGHT FIELD clears it
            # (targeting_display._apply_bf_loaded): a different image has no fit, ever.
            # No fit yet — leave the readout blank (the "need ≥3…" placeholder was removed). A
            # fit-dependent action attempted now explains the ≥3-landmark requirement via a dialog.
            self._lbl_fit_accuracy.setText("")
            self._fit_readout_style = "color: gray;"
            self._lbl_fit_accuracy.setStyleSheet(self._fit_readout_style)
            self._lbl_fit_accuracy.setToolTip("")
            self._lbl_fit_accuracy.setVisible(False)   # empty -> collapse the row (tight title↔button gap)
            self._hide_err_circle()           # no fit -> no error to draw
            self._redraw_accuracy_limit()     # ...and no region: the outline and its readout go
            try:                              # calibration cleared -> refresh preview
                self._refresh_export_preview()
            except Exception:
                _logger.debug("export preview refresh skipped", exc_info=True)
            self._restate_scale_in_force()    # after the label is reset, so nothing is appended to it
            return
        try:
            from raman.imaging.landmark_fit import fit_pixel_to_stage as _fps
            _tc = self._cfg.get("targeting", {})
            P, S = _lmk.landmark_arrays(lms)
            cal = _fps(P, S,
                       min_landmarks=int(_tc.get("landmark_min_count", 3)),
                       source_size=bf.shape, auto_flip=True)
        except Exception as exc:
            self._lbl_fit_accuracy.setText(f"Fit accuracy: could not fit — {exc}")
            self._lbl_fit_accuracy.setStyleSheet("color: #b00;")
            self._lbl_fit_accuracy.setVisible(True)
            return
        umpp = abs(cal.transform.a)
        # Compare this visit's fitted scale against the FIRST acquisition's and WARN on a material
        # difference — but do not override it. The operator's fresh fit is what drives the laser; if
        # they placed a full spread of landmarks it is a perfectly good estimate, and second-guessing
        # it would substitute this code's assumption for their measurement. The comparison is recorded
        # in the round's CalibrationRecord either way, so a later reader can see what was accepted.
        _locked = _ras_r.locked_scale(self._state.get("calibration_records"))
        self._state["_scale_check"] = None
        if _locked and umpp:
            from raman.imaging.landmark_fit import verify_inherited_scale as _vis
            _tol = float(self._cfg.get("targeting", {}).get("landmark_scale_tol", 0.02))
            _v = _vis(_np.array([[_locked, 0.0], [0.0, _locked]]),
                      _np.array([[umpp, 0.0], [0.0, umpp]]), _tol)
            self._state["_scale_check"] = {"ok": bool(_v.ok), "scale_ref": float(_v.scale_ref),
                                           "scale_new": float(_v.scale_new),
                                           "rel_change": float(_v.rel_change), "tol": float(_tol)}
            if not _v.ok:
                self._log(
                    f"WARNING: this fit's scale ({_v.scale_new:.5f} µm/px) differs from the first "
                    f"acquisition's ({_v.scale_ref:.5f} µm/px) by {_v.rel_change * 100:+.1f}% "
                    f"(warn above ±{_tol * 100:.0f}%). Proceeding with THIS fit — it is recorded in "
                    f"the round's calibration record. Worth a look at the landmark coordinates.",
                    color="red")
        if umpp:
            self._state["um_per_px"] = umpp        # calibrate early (Explore axis)
            # ...and the SAME number in the measurement-only slot, which is what gets SAVED and what
            # survives a committed well's reopen. The registration above is withdrawn by
            # apply_reopen_safe_state; this is not, because a scale is not a registration
            # (raman.imaging.image_scale, and AppState.ImageState.fit_um_per_px for the A5 measurement).
            self._state["fit_um_per_px"] = umpp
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
        # Kept so _restate_scale_in_force can take its warning suffix OFF again and put the readout's
        # OWN colour back -- green for a good RMS, red for a bad one -- instead of guessing at it.
        self._fit_readout_style = "color: #0a8a0a;" if ok else "color: #b00; font-weight: bold;"
        self._lbl_fit_accuracy.setStyleSheet(self._fit_readout_style)
        self._lbl_fit_accuracy.setVisible(True)   # a fit exists -> show the RMS readout row
        try:
            _pc = "   ".join(f"{lms[gi]['label']}: {res[k]:.2f} µm"
                             for k, gi in enumerate(comp_idx) if k < len(res))
            self._lbl_fit_accuracy.setToolTip(
                f"Per-landmark residual —\n{_pc}\nscale: {umpp:.4f} µm/px")
        except Exception:
            _logger.debug("fit-accuracy per-landmark tooltip update skipped", exc_info=True)
        self._update_err_circle()
        self._redraw_accuracy_limit()         # the export's region follows this fit; so does its outline
        try:                                  # laser spot shares the µm/px
            self._refresh_laser_label(); self._update_laser_circle()
        except Exception:
            _logger.debug("laser spot label and circle refresh skipped", exc_info=True)
        try:                                  # calibration changed -> refresh export preview
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)
        self._restate_scale_in_force()

    def _restate_scale_in_force(self):
        """Say, out loud and on screen, which µm/px the areas are using — and SHOUT when the landmark
        fit and the image's own scale disagree by more than ``image_scale.SCALE_DISAGREEMENT_TOL``.

        This is the line that was missing. Herb's well A5 held a 20-landmark fit at 1.5182 µm/px and a
        recorded image scale of 0.754884 µm/px, 101% apart, in the same bundle — and the app said nothing
        anywhere, while one subsystem sized its Raman grid at the fit and another converted the debris
        rule's 450 µm² cutoff at the objective's value, discarding 231 real objects as debris. A
        disagreement that large is not a rounding difference; it is either a save-time downsample or a
        wrong stage coordinate, and only the operator can tell which.

        WARN, never block, and never override the operator's fit: the precedent is the locked-scale
        warning a few lines above, and the 10% rule fires on genuinely fine configurations too (the
        18-well slide's wells-vs-objective disagreement is a real 24%). So the sentence states both
        numbers, names the one in force, and proceeds.

        Logged only when the sentence CHANGES, because this method runs on every landmark edit and a line
        repeated twenty times is a line nobody reads. The fit-accuracy label carries it as well, in red,
        so it is visible without scrolling the log.

        CALLED FROM BOTH SIDES of the comparison since 2026-09-23: from ``_refresh_fit_accuracy`` when the
        FIT changes, and from ``_show_image_scale`` when the IMAGE's scale does — the objective pick, the
        file's metadata, the well diameter. It used to run only on a landmark edit, so in the operator's
        own order (calibrate, then pick the objective) the disagreement came into existence with the log
        silent and the readout green; and in the reverse order the readout's red suffix was left standing
        after the two scales had come into agreement. The suffix is therefore STRIPPED and re-applied from
        the current state on every call rather than appended to, so this is idempotent and reversible.
        """
        from raman.imaging import image_scale as _isc
        # TWO sentences, memoised as one pair in the one existing memo slot: the
        # fit against the IMAGE's own scale, and — since 2026-09-23 — the fit against the one recorded for
        # this well's CAPTURE. The second was logged from the session RESTORE only, so the operator placing
        # the landmarks, the one moment when the two numbers can still be checked against the slide on the
        # stage, was told nothing (review finding). Each line is logged only when IT changes, so a landmark
        # edit that moves neither says nothing twice.
        lines = (_isc.scale_disagreement_sentence(self._state),
                 _isc.capture_fit_disagreement_sentence(self._state))
        before = self._state.get("_scale_disagreement_said")
        was = before if isinstance(before, tuple) else (before, None)
        for line, already in zip(lines, was):
            if line and line != already:
                self._log(line, color="red")
        said = lines[0]
        self._state["_scale_disagreement_said"] = lines
        try:            # the green image-scale label says when the fit has superseded it
            self._paint_image_scale_label()
        except Exception:
            _logger.debug("image-scale label repaint after a scale change skipped", exc_info=True)
        # Gated on the readout HAVING a fit line, not on isVisible(): the no-fit branch blanks that text
        # before calling this, and isVisible() is False for a window that has never been shown (every
        # offscreen test, and any run where Targeting Setup is not front) — which would have made this
        # line unverifiable and, worse, absent exactly when a fit was placed in a background window.
        # getattr-guarded: since this also runs from _show_image_scale, it can be reached while the
        # window is still being BUILT (the bright-field load sets a scale before the landmark panel
        # exists) and by a reduced build that has no fit readout at all.
        _lbl = getattr(self, "_lbl_fit_accuracy", None)
        base = _lbl.text() if _lbl is not None else ""
        if _lbl is not None and base.endswith(_FIT_DISAGREE_SUFFIX):   # strip: no accumulation
            base = base[:-len(_FIT_DISAGREE_SUFFIX)]
            _lbl.setText(base)
            _lbl.setStyleSheet(getattr(self, "_fit_readout_style", ""))
        if said and base and _lbl is not None:
            _lbl.setText(base + _FIT_DISAGREE_SUFFIX)
            _lbl.setStyleSheet("color: #b00; font-weight: bold;")
        try:                # the drawn scale bar and the Slide Wells line both state the scale in force
            self._refresh_scale_bar()
        except Exception:
            _logger.debug("scale bar refresh after a scale change skipped", exc_info=True)
        _summary = getattr(self, "_refresh_slide_regions_summary", None)
        if callable(_summary):
            try:
                _summary()
            except Exception:
                _logger.debug("slide-wells summary refresh after a scale change skipped", exc_info=True)
        _sensor = getattr(self, "_refresh_sensor_after_scale_change", None)
        if callable(_sensor):
            try:
                _sensor()
            except Exception:
                _logger.debug("sensor-placement refresh after a scale change skipped", exc_info=True)

    def _update_corner_ui(self):
        from raman.core import landmarks as _lmk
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
        _w_name, _w_pixel, _w_x, _w_y, _w_z, _w_res = (w for _, w in self._LM_COLUMNS)
        while self._lm_table_l.count():
            _w = self._lm_table_l.takeAt(0).widget()
            if _w is not None:
                _w.setParent(None)
        self._lm_row_widgets.clear()
        for i, lm in enumerate(self._state["landmarks"]):
            row = QWidget(); rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
            # Landmarks are auto-labeled L1, L2, … by POSITION and are NOT user-nameable (they
            # renumber on add/delete). Normalize the stored label here so the audit trail / exports
            # match what the operator sees.
            lm["label"] = f"L{i + 1}"
            name_w = QLabel(lm["label"])
            name_w.setFixedWidth(_w_name)
            name_w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            name_w.setStyleSheet("font-size: 11px;")
            place_w = QPushButton()
            place_w.setFixedWidth(_w_pixel)
            px = lm.get("pixel")
            # Compact: show a status glyph, not the (wide) pixel coord — the
            # exact pixel goes in the tooltip so the column stays narrow.
            place_w.setText("✓" if px else "Set")
            place_w.setToolTip(
                f"pixel ({px[0]:.0f}, {px[1]:.0f}) — click to re-place" if px
                else "Arm this landmark, then click the image to set its "
                     "pixel (freehand — click the exact feature).")
            x_w = QLineEdit(); x_w.setFixedWidth(_w_x)
            x_w.setAlignment(Qt.AlignmentFlag.AlignRight)
            y_w = QLineEdit(); y_w.setFixedWidth(_w_y)
            y_w.setAlignment(Qt.AlignmentFlag.AlignRight)
            # No QDoubleValidator on X/Y (same reason as the Z box below): it
            # would reject a whole paste that carries a stray character.
            # _lm_stage_from_fields extracts the numbers on commit.
            st = lm.get("stage")
            if st:
                x_w.setText(f"{st[0]:g}"); y_w.setText(f"{st[1]:g}")
            z_w = QLineEdit(); z_w.setFixedWidth(_w_z)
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
            res_w = QLabel("—"); res_w.setFixedWidth(_w_res)
            res_w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            res_w.setStyleSheet("color: gray; font-size: 11px;")
            del_w = QPushButton("✕"); del_w.setMaximumWidth(24)
            del_w.setToolTip("Remove this landmark.")
            for _w in (name_w, place_w, x_w, y_w, z_w, res_w, del_w):
                rl.addWidget(_w)
            rl.addStretch(1)
            self._lm_table_l.addWidget(row)
            self._lm_row_widgets.append({"place": place_w, "x": x_w, "y": y_w,
                                    "z": z_w, "res": res_w})

            def _mk_stage_upd(ii, xw, yw):
                def _u():
                    if 0 <= ii < len(self._state["landmarks"]):
                        _stg = self._lm_stage_from_fields(xw, yw)
                        self._state["landmarks"][ii]["stage"] = _stg
                        self._mark_dirty()            # nested landmarks[i]['stage'] edit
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
                    self._mark_dirty()                # nested landmarks[i]['z'] edit
                    if _val is not None:
                        _norm = f"{_val:g}"
                        if zw.text() != _norm:        # tidy the displayed text
                            zw.blockSignals(True)
                            zw.setText(_norm)
                            zw.blockSignals(False)
                return _u
            place_w.clicked.connect((lambda ii: (lambda: self._arm_landmark(ii)))(i))
            x_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
            y_w.editingFinished.connect(_mk_stage_upd(i, x_w, y_w))
            z_w.editingFinished.connect(_mk_z_upd(i, z_w))
            del_w.clicked.connect(
                (lambda ii: (lambda: self._delete_landmark(ii)))(i))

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

    def _sync_scale_bar_controls(self):
        """Make the Scale Bar tick box and its three settings read ``state["scale_bar"]``, then re-decide the bar.

        For whatever replaces those settings: a session restore, and ``reset_well_state``, which is why this
        is one of ``well_swap.OVERLAY_REFRESHERS``. Without it Remove and an empty well left "50 µm" on a blank
        canvas, or a ticked box over settings that say the bar is off, with a named scale in force and no bar
        and no reason on the next image (review finding, 2026-11-03). Signals blocked, because the settings
        are being read back and not chosen."""
        from raman.core import scale_bar as _sb
        sb = self._state.get("scale_bar") or _sb.default_settings()
        for _widget, _put, _value in (
                (self._chk_scalebar, self._chk_scalebar.setChecked, bool(sb.get("visible"))),
                (self._sb_um, self._sb_um.setValue, float(sb.get("length_um", 50.0))),
                (self._sb_font, self._sb_font.setValue, int(sb.get("font_size", 12))),
                (self._sb_thick, self._sb_thick.setValue, int(sb.get("thickness", 6)))):
            _widget.blockSignals(True)
            _put(_value)
            _widget.blockSignals(False)
        self._refresh_scale_bar()

    def _refresh_scale_bar(self):
        import pyqtgraph as _pg_setup
        from raman.core import scale_bar as _sb
        sb = self._state.get("scale_bar") or _sb.default_settings()
        fac = (self._state.get("stitch") or {}).get("overview_factor", 1) or 1
        # THE SCALE IN FORCE or no bar at all, and never the hidden pixel-size widget. The widget ships at
        # image_scale.PIXEL_SIZE_DEFAULT_UM = 0.363, a placeholder, and the landmark fit never touches
        # it: on Herb's well A5 a 50 µm bar drew 137.7 px where the fit says 32.9 px, a bar 4.18x too
        # long on an image whose fit sits in the same file. A drawn bar is a claim a reader measures off
        # the page — the 2026-07-29 withdrawal was exactly this. Until 2026-11-03 the widget stayed as the
        # fallback for an image with no scale at all, and the "50 µm" bar on Herb's A2 figure measures as
        # exactly that, so now such an image refuses and says why, as the Figure Board does. The tick stays
        # the operator's request: `_restate_scale_in_force` calls this whenever the scale changes, so the
        # bar arrives by itself once there is one.
        from raman.imaging.image_scale import measurement_scale as _ms_bar, scale_bar_refusal as _bar_refusal
        _refused = _bar_refusal(self._state)
        _say = _refused if sb.get("visible") else None     # asked for nothing, so nothing to refuse
        _lbl_refused = getattr(self, "_lbl_scale_bar_refused", None)   # this runs during the window's build
        if _lbl_refused is not None:
            _lbl_refused.setText(_say or "")
            _lbl_refused.setVisible(bool(_say))
        _Lfull = 0.0 if _refused else _sb.bar_length_px(sb.get("length_um", 50.0), _ms_bar(self._state)[0])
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
        # `sb["angle"]` is stored SCREEN-relative (0 = horizontal on screen); counter the
        # camera-matching viewport rotation so it draws horizontal regardless of view_rot.
        self._scalebar_roi.setAngle(
            _sb.screen_to_roi_angle(sb.get("angle", 0.0),
                                    self._state.get("view_rot", 0)))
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
        self._mark_dirty()                            # nested landmarks[i]['pixel'] placement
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

    def _do_reset_corners(self):
        """Reset to the four (empty) corner landmarks — used on a fresh BF
        load. A session restore repopulates landmarks afterwards."""
        from raman.core import landmarks as _lmk
        self._state["landmarks"] = _lmk.default_corner_landmarks()
        self._state["active_landmark"] = None
        self._hide_err_circle()               # a new image has no fit: the old one's circle goes with it
        self._rebuild_landmark_table()
        self._redraw_corners()
        self._update_corner_ui()

    def _toggle_err_circle(self, on):
        r = self._state.get("_fit_worst_px")
        if on and (not r or r <= 0):
            from raman.app import dialogs
            dialogs.warn(self, "The stage calibration isn't ready yet. Place at least 3 landmarks "
                         "and enter their WITec stage coordinates — the pixel ↔ stage fit needs "
                         "≥ 3 points before the targeting-error circle can be sized.")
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
        self._btn_err_circle.setText("Hide Error Circle" if on
                               else "Show Error Circle")

    def _toggle_laser_circle(self, on):
        r = self._laser_spot_radius_px()
        if on and (not r or r <= 0):
            from raman.app import dialogs
            dialogs.warn(self, "The stage calibration isn't ready yet. Place at least 3 landmarks "
                         "with their WITec stage coordinates first — the laser-spot size needs the "
                         "µm/px scale from the ≥ 3-point fit.")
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
        self._btn_laser_spot.setText("Hide Laser Spot" if on else "Show Laser Spot")


    def _add_landmark(self):
        n = len(self._state["landmarks"])
        # Auto-labeled L{n+1}; _rebuild_landmark_table re-derives it by position anyway.
        self._state["landmarks"].append(
            {"label": f"L{n + 1}", "pixel": None, "stage": None, "z": None})
        self._rebuild_landmark_table()
        self._arm_landmark(len(self._state["landmarks"]) - 1)
        self._mark_dirty()

    def _confirm_clear_all_landmarks(self):
        """The 'Clear All' BUTTON handler: warn + require confirmation before wiping the landmark
        set (a fit's worth of placed pixels + entered stage coordinates). The programmatic
        :meth:`_clear_all_landmarks` (used by Append Acquisition) stays confirm-free by design."""
        _n = len(self._state.get("landmarks") or [])
        if _n:
            from raman.app import dialogs
            if not dialogs.confirm(
                self, f"Clear all {_n} landmark(s)? Their placed pixels and entered stage "
                f"coordinates will be discarded. This cannot be undone."):
                return
        self._clear_all_landmarks()

    def _clear_all_landmarks(self):
        self._state["landmarks"] = []
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()
        self._mark_dirty()

    def _on_sb_len(self, v):
        self._state["scale_bar"]["length_um"] = float(v)
        self._refresh_scale_bar()

    def _on_laser_obj_changed(self):
        na = self._laser_obj_combo.currentData()
        if na is not None:
            self._na_edit.blockSignals(True)
            self._na_edit.setText(f"{float(na):.2f}")
            self._na_edit.blockSignals(False)
        self._refresh_laser_label(); self._update_laser_circle()
