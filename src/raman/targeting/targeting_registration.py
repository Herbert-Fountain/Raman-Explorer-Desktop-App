"""targeting_registration.py — TargetingWindow.RegistrationMixin: Scan-to-image registration: landmark corners, stage coordinates, affine fit + fit-accuracy, scale-bar geometry.

Extracted from the TargetingWindow god-class (E14). Methods moved VERBATIM; mixed into
TargetingWindow via the class bases, so `self` and cross-subsystem calls resolve via the MRO.
Shared module globals (helpers, constants, _tgeo, _logger) come from targeting_common."""
from __future__ import annotations

from raman.core import acquisition_session as _ras_r
from raman.targeting.targeting_common import (
    _tgeo,
    _logger,
    _STAGE_TEST_DEFAULTS,
    _lm_num,
)


from typing import TYPE_CHECKING as _TC   # D6: declared mixin surface (targeting_surface)
if _TC:  # runtime base stays object -> MRO/behaviour unchanged; mypy sees the full self-surface
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


class RegistrationMixin(_Base):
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
        from raman.core import landmarks as _lmk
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
        from raman.core import landmarks as _lmk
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
            # Clear both fit-derived values by SETTING them to None (not popping): both readers use
            # _state.get(...) + `not r`, so present-None ≡ absent here, and set-None is the form a routed
            # key requires (a routed key can't be popped/deleted). This makes _fit_worst_px ready to route
            # into RegistrationState (backlog A2) alongside um_per_px, which is already routed.
            self._state["_fit_worst_px"] = None       # error-circle radius: no fit -> no radius
            self._state["um_per_px"] = None           # routed AppState field (default None)
            self._lbl_fit_accuracy.setText(
                f"Fit accuracy: need ≥3 complete landmarks "
                f"(have {len(comp)}) + a BF image.")
            self._lbl_fit_accuracy.setStyleSheet("color: gray;")
            self._lbl_fit_accuracy.setToolTip("")
            try:                              # calibration cleared -> refresh preview
                self._refresh_export_preview()
            except Exception:
                _logger.debug("export preview refresh skipped", exc_info=True)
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
            return
        umpp = abs(cal.transform.a)
        # LOCK-AND-VERIFY the scale (spec §3). µm/pixel is an optical constant of the objective and of
        # the same bit-identical BF image — it cannot change because the coverslip was re-seated. Day 0
        # measured it with ~40 landmarks; a re-visit has 4-6, so adopting the re-visit's estimate hands
        # a known constant to a much noisier one, and any wobble silently moves EVERY cell's reported
        # area (area_px × scale²) — the same cell would change size between visits.
        # Not blind-locked: a genuine optics change (or bad landmarks) is the one signal a lock would
        # hide, so the fresh fit is still CHECKED against the inherited value and a disagreement is
        # announced loudly. The locked value stands either way; the operator decides what it means.
        _locked = _ras_r.locked_scale(self._state.get("calibration_records"))
        if _locked and umpp:
            from raman.imaging.landmark_fit import verify_inherited_scale as _vis
            _tol = float(self._cfg.get("targeting", {}).get("landmark_scale_tol", 0.02))
            # verify_inherited_scale takes a transform-like, not a bare number: a uniform scale s IS
            # the 2x2 diag(s, s), and sqrt|det| recovers exactly s.
            _v = _vis(_np.array([[_locked, 0.0], [0.0, _locked]]),
                      _np.array([[umpp, 0.0], [0.0, umpp]]), _tol)
            if not _v.ok:
                self._log(
                    f"WARNING: this fit's scale ({_v.scale_new:.5f} µm/px) differs from the first "
                    f"acquisition's locked scale ({_v.scale_ref:.5f} µm/px) by {_v.rel_change * 100:+.1f}% "
                    f"(tolerance ±{_tol * 100:.0f}%). The locked scale is still being used — µm/px "
                    f"cannot change from re-mounting. Recheck the landmark stage coordinates; if the "
                    f"OBJECTIVE really changed, this well's earlier rounds are not comparable.",
                    color="red")
            umpp = _locked                          # inherit; never re-derive a known constant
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
        try:                                  # calibration changed -> refresh export preview
            self._refresh_export_preview()
        except Exception:
            _logger.debug("export preview refresh skipped", exc_info=True)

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
        from raman.core import scale_bar as _sb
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

    def _do_reset_corners(self):
        """Reset to the four (empty) corner landmarks — used on a fresh BF
        load. A session restore repopulates landmarks afterwards."""
        from raman.core import landmarks as _lmk
        self._state["landmarks"] = _lmk.default_corner_landmarks()
        self._state["active_landmark"] = None
        self._rebuild_landmark_table()
        self._redraw_corners()
        self._update_corner_ui()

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

    def _add_landmark(self):
        n = len(self._state["landmarks"])
        self._state["landmarks"].append(
            {"label": f"P{n + 1}", "pixel": None, "stage": None, "z": None})
        self._rebuild_landmark_table()
        self._arm_landmark(len(self._state["landmarks"]) - 1)

    def _quick_add_corners(self):
        from raman.core import landmarks as _lmk
        self._state["landmarks"] = _lmk.default_corner_landmarks()
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()
        if self._state.get("bf_img") is not None:
            self._arm_landmark(0)

    def _clear_all_landmarks(self):
        self._state["landmarks"] = []
        self._state["active_landmark"] = None
        self._rebuild_landmark_table(); self._redraw_corners(); self._refresh_fit_accuracy()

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
