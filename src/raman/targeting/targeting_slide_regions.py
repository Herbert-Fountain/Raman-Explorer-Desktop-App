"""targeting_slide_regions.py — TargetingWindow.SlideRegionsMixin: draw N coverslip regions on one
stitched slide, commit them to the experiment, and warn on a coverslip with no landmark inside it.

The operator loads ONE stitched bright field (and fluorescence) that holds several coverslips, draws a
box around each, and says which well each is. Everything downstream happens in the parent slide frame
— one landmark fit spread across the coverslips, one segmentation, one point list — and the regions
are applied on the way out. See the multi-coverslip design (2026-07-30).

The coordinate and assignment rules are Qt-free in :mod:`raman.session.capture_split`; the experiment
commit is done by a controller callback (the window never holds the Experiment). This mixin is the
thin Qt shell: a button that opens the shared region dialog, a summary of what was drawn, and the
landmark-coverage warning placed beside the fit-accuracy readout.
"""
from __future__ import annotations

from typing import TYPE_CHECKING as _TC

from raman.targeting.targeting_common import _logger

if _TC:
    from raman.targeting.targeting_surface import _TargetingSurface as _Base
else:
    _Base = object


class SlideRegionsMixin(_Base):
    def _build_slide_regions_section(self, cov_layout):
        """Build the Slide Regions panel — a draw button, a summary of the drawn regions, and the
        landmark-coverage warning — and add it to the coverage column, just below the fit-accuracy
        readout so the two calibration cues sit together."""
        from qtpy.QtWidgets import QGroupBox, QLabel, QPushButton, QVBoxLayout
        grp = QGroupBox("Slide Regions")
        grp.setToolTip(
            "For one stitched image that holds several coverslips: draw a box around each coverslip "
            "and say which well it is. The whole slide is then segmented and exported once, and the "
            "results are split back to the wells.")
        v = QVBoxLayout(grp)
        intro = QLabel(
            "One stitched slide holding several coverslips → segment once and split the results back to "
            "per-well coverslips. Fluorescence stays comparable across coverslips (the illumination is "
            "corrected once on the whole slide, never per crop). "
            "<b>Requires an open experiment</b> (File → New / Open Experiment). Steps: "
            "① “Draw Slide Regions” opens a dialog — box each coverslip and assign its well; "
            "② tick “Segment each coverslip separately” under Segment Cells and run; "
            "③ “Save Slide Wells”. (The red corner dots on the image are the calibration landmarks, a "
            "different tool.)")
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #333; font-size: 11px; padding: 2px;")
        v.addWidget(intro)
        btn = QPushButton("Draw Slide Regions")
        btn.setToolTip("Opens a dialog on the loaded slide: drag a box over each coverslip and assign it "
                       "a well (use “Add Region” for more). Needs an open experiment.")
        btn.clicked.connect(self._on_draw_slide_regions)
        self._slide_regions_btn = btn
        v.addWidget(btn)
        save_btn = QPushButton("Save Slide Wells")
        save_btn.setToolTip("Split this slide's segmentation across the coverslips and save each as a "
                            "well, so the Experiment window can compare them. Draw the regions and "
                            "segment the slide first.")
        save_btn.setEnabled(False)          # nothing to save until regions are drawn (refresh re-enables)
        save_btn.clicked.connect(self._on_save_slide_wells)
        self._slide_regions_save_btn = save_btn
        v.addWidget(save_btn)
        summary = QLabel("")
        summary.setWordWrap(True)
        summary.setStyleSheet("color: #444; font-size: 11px;")
        summary.setVisible(False)
        self._slide_regions_summary_lbl = summary
        v.addWidget(summary)
        coverage = QLabel("")
        coverage.setWordWrap(True)
        coverage.setStyleSheet("color: #b00; font-size: 11px;")
        coverage.setVisible(False)
        self._slide_regions_coverage_lbl = coverage
        v.addWidget(coverage)
        # Anchor to the fit-accuracy group rather than appending. The coverage column already ends in
        # a stretch (added by the focal-Z builder, which runs first), so a bare addWidget() lands
        # BEHIND that stretch and strands this panel at the very bottom of the scroll — under Optimal
        # Sensor Placement — where an operator looking for the multi-coverslip workflow never sees it.
        # The Append-Acquisition group above had the identical bug; both are anchored now.
        # NEVER pass a None anchor to indexOf: a spacer's widget() is nullptr, so on PyQt5 `None`
        # MATCHES the trailing stretch and returns its index — which would re-create the very bug
        # this guards against. PySide6 returns -1 for the same call. Test explicitly for None first.
        _grp3 = getattr(self, "_grp_fit_accuracy", None)
        _anchor = cov_layout.indexOf(_grp3) if _grp3 is not None else -1
        if _anchor >= 0:
            cov_layout.insertWidget(_anchor + 1, grp)
        else:                       # no anchor: land before the trailing stretch, never after it
            _stretch = next((i for i in range(cov_layout.count())
                             if cov_layout.itemAt(i).spacerItem() is not None), cov_layout.count())
            cov_layout.insertWidget(_stretch, grp)
        self._grp_slide_regions = grp          # so the left column can scroll the operator to it
        self._refresh_slide_regions_summary()

    def _on_draw_slide_regions(self):
        """Open the shared region dialog on the loaded slide, commit the regions to the experiment via
        the controller callback, and store them for the segmentation split and the coverage warning."""
        from raman.app import dialogs
        bf_path = (self._state or {}).get("bf_path")
        if not bf_path:
            dialogs.warn(self, "Load the slide's bright field first, then draw a box around "
                                     "each coverslip.")
            return
        commit = (self._targeting_shared or {}).get("commit_slide_regions")
        if commit is None:
            dialogs.warn(self, "Slide regions cannot be committed here — no experiment is open.")
            return
        fl_path = (self._state.get("fl") or {}).get("path")
        # A whole-slide bright field is large and has to be previewed before the dialog can appear, so
        # say so. The BUSY CURSOR is set by the split callback around the preview read only, not here:
        # commit() runs the modal dialog inside itself, so an override held across this call would put
        # an hourglass over the entire box-drawing session.
        # Anything other than a ValueError used to escape this slot entirely: the click then did
        # NOTHING VISIBLE — no dialog, no message, not even a log line — which is exactly how a
        # failure here was first reported.
        self._log("Opening the slide-regions view — reading the bright field…")
        try:
            regions = commit(bf_path, fl_path)
        except ValueError as exc:                     # an overlap or an acquired well, from commit_capture
            dialogs.warn(self, f"Those regions could not be assigned: {exc}")
            return
        except MemoryError:
            _logger.exception("out of memory building the slide preview for %s", bf_path)
            dialogs.warn(self,
                         "There was not enough memory to open this slide for region drawing. Close "
                         "other applications and try again, or re-export the slide at a smaller size.")
            return
        except Exception as exc:                      # never let the click do nothing with no reason
            _logger.exception("could not open the slide-regions dialog for %s", bf_path)
            dialogs.warn(self,
                         f"The slide could not be opened for region drawing: {exc}")
            return
        if not regions:
            return                                    # cancelled, or the experiment guard declined
        self._state["slide_regions"] = dict(regions)
        self._mark_dirty()
        self._refresh_slide_regions_summary()
        self._log(f"Slide regions set: {', '.join(sorted(regions))}.")

    def _on_save_slide_wells(self):
        """Distribute this slide's segmentation across the coverslips and save each as a well, via the
        controller callback (which holds the experiment). Reports the per-well counts."""
        from raman.app import dialogs
        save = (self._targeting_shared or {}).get("save_slide_wells")
        if save is None:
            dialogs.warn(self, "Saving slide wells is unavailable here — no experiment is open.")
            return
        # Guarded for the same reason the draw slot is: an unhandled exception in a Qt slot makes the
        # button do NOTHING VISIBLE, which is the single failure mode this workflow keeps producing.
        try:
            report = save()
        except Exception as exc:
            _logger.exception("could not save the slide wells")
            dialogs.warn(self, f"The coverslips could not be saved as wells: {exc}")
            return
        if report:
            counts = ", ".join(f"{w}: {n}" for w, n in sorted(report.get("by_well", {}).items()))
            gap = report.get("unassigned", 0)
            self._log(f"Saved slide wells — {counts}"
                      + (f"; {gap} cell(s) between coverslips were not assigned." if gap else "."))

    def _sync_seg_by_region_enabled(self):
        """Keep "Segment each coverslip separately" enabled only while coverslip regions exist.

        Step ② of this panel's own instructions is that checkbox, which lives in the Segment Cells
        group in the LEFT column. It used to be permanently enabled: ticking it with no regions drawn
        made Segment Cells abort with nothing but a line in the status box, and after regions WERE
        drawn nothing indicated the box had become the right thing to tick.
        """
        chk = getattr(self, "_chk_seg_by_region", None)
        if chk is None:                      # built later than this panel, or a stubbed test panel
            return
        regions = (self._state or {}).get("slide_regions") or {}
        chk.setEnabled(bool(regions))
        if not regions:
            chk.setChecked(False)            # never leave a ticked box that would refuse to run
            chk.setToolTip("Draw the coverslip regions first — “Draw Slide Regions”, in the right "
                           "panel under Fit Accuracy.")

    def _refresh_slide_regions_summary(self):
        """Refresh the region summary and the landmark-coverage warning from ``_state``.

        Safe to call before the panel is built and with no regions (both labels then hide), so the
        landmark fit can trigger it whenever the operator places a fiducial. The coverage warning is
        advisory (design decision: warn, do not block): one affine fit spans the whole slide, but a
        coverslip with no fiducial near it is extrapolated onto rather than measured.
        """
        summary = getattr(self, "_slide_regions_summary_lbl", None)
        coverage = getattr(self, "_slide_regions_coverage_lbl", None)
        if summary is None or coverage is None:
            return
        regions = (self._state or {}).get("slide_regions") or {}
        save_btn = getattr(self, "_slide_regions_save_btn", None)
        if save_btn is not None:
            save_btn.setEnabled(bool(regions))     # Save Slide Wells only once regions are drawn
            save_btn.setToolTip(
                "Draw the coverslip regions first, then segment the slide."
                if not regions else
                "Split this slide's segmentation across the coverslips and save each as a well, so "
                "the Experiment window can compare them.")
        self._sync_seg_by_region_enabled()
        if not regions:
            summary.setVisible(False)
            coverage.setVisible(False)
            return
        from raman.session.capture_split import landmark_coverage, region_size_notice
        sizes = ", ".join(f"{wid}: {int(r[2])}×{int(r[3])} px"
                          for wid, r in sorted(regions.items()))
        note = region_size_notice(regions)
        summary.setText(f"{len(regions)} coverslip(s) drawn — {sizes}."
                        + (f"  {note}" if note else ""))
        summary.setVisible(True)
        uncovered = landmark_coverage(regions, (self._state or {}).get("landmarks") or [])
        if uncovered:
            coverage.setText(
                "No landmark inside: " + ", ".join(uncovered)
                + ". Place at least one landmark on each coverslip so its scale is measured, not "
                  "extrapolated across the slide.")
            coverage.setVisible(True)
        else:
            coverage.setVisible(False)
        _logger.debug("slide regions summary refreshed: %d region(s), uncovered=%s",
                      len(regions), uncovered)
