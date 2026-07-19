"""Regression tests for the focal-band completion fix.

Bug: a band's "complete" status was keyed to a bare band INDEX, which only means
``floor((z - z0)/width)`` — and ``z0`` (the min predicted-Z over the gated cell set)
shifts when a cell is excluded / an FL gate is edited over a multi-day collection. So a
stored "band 4 collected" index stopped naming the band its cells were actually collected
under, stranding 38% of measured cells in bands the UI showed as "remaining".

Fix #1: derive completion from the measured cells vs the CURRENT plan.
Fix #2: persist each cell's collection focus-Z so it never depends on a band index again.
"""
from raman.core.app_state import AppState, SAVABLE_KEYS
from raman.imaging import focal_bands as fb


def test_completion_survives_a_z0_shift_that_renumbers_bands():
    """The scenario that produced the bug: cells collected under one plan, then z0 shifts by a band
    width so every cell's index moves by 1. The OLD index-based check would call the collected band
    'remaining'; the measured-cell status stays correct."""
    # Plan A (collection time): band 4 held cells {1,2,3}, and they were all measured.
    measured = {1, 2, 3}
    # Plan B (now, after z0 dropped one band width): those same cells re-bin into band 3.
    band_cells_now = {3: [1, 2, 3], 4: [4, 5, 6]}
    status = fb.band_collection_status(band_cells_now, measured)
    assert status[3] == (3, 3)     # band 3 (where the cells now live) reads fully measured — CORRECT
    assert status[4] == (0, 3)     # band 4 correctly reads not-started
    # The stale index {4} would have marked band 4 complete + band 3 remaining — both wrong.


def test_partial_band_is_reported_as_partial():
    band_cells = {4: [1, 2, 3, 4, 5]}
    status = fb.band_collection_status(band_cells, {1, 2})
    assert status[4] == (2, 5)     # 2 of 5 -> UI shows "◐ 2/5 cells measured", not remaining/complete


def test_cell_collect_z_is_savable_and_unrouted():
    assert "cell_collect_z" in SAVABLE_KEYS
    s = AppState()
    fired = []
    s._dirty_cb = lambda k: fired.append(k)
    s["cell_collect_z"] = {7: 20.6, 12: 16.6}
    assert fired == ["cell_collect_z"]              # whole-value write marks dirty
    assert "cell_collect_z" in s._extra             # unrouted -> plain _extra dict
    s["cell_collect_z"] = {}                         # resettable (would KeyError if routed)
    del s["cell_collect_z"]


def test_cell_collect_z_manifest_round_trip_is_json_native():
    """The save side writes {str(cell_id): float(z)} into the display block; the restore side reads
    it back to {int: float}. Mirror that transform and prove it survives a JSON round-trip."""
    import json
    live = {7: 20.6, 12: 16.6}
    saved = {str(k): float(v) for k, v in live.items()}
    restored = {int(k): float(v) for k, v in json.loads(json.dumps(saved)).items()}
    assert restored == live


def test_reset_band_lifecycle_clears_index_keyed_state():
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    class _H: pass
    h = _H()
    h._state = {"bands_exported": {4, 9}, "bands_collected": {4, 9}, "band_npts": {4: 3},
                "band_timestamps": {4: "t"}, "band_plan": {"x": 1}, "_band_plan_sig": (1, 2, 3),
                "band_fill_rgba": ("cached",)}
    AcquisitionMixin._reset_band_lifecycle(h)
    # bands_exported is band-index-keyed exactly like bands_collected; because the reset nulls
    # _band_plan_sig it also disables the _compute_band_plan self-heal that would clear it, so it
    # MUST be cleared here or round-1 export markers bleed into round 2 (bands falsely 'exported').
    assert h._state["bands_exported"] == set()
    assert h._state["bands_collected"] == set()
    assert h._state["band_npts"] == {}
    assert h._state["band_timestamps"] == {}
    assert h._state["band_plan"] is None          # recomputed fresh for the new round's surface
    assert h._state["_band_plan_sig"] is None
    assert h._state["band_fill_rgba"] is None      # stale fill dropped
    # cell_collect_z is NOT cleared — it is per-cell provenance that must accumulate across rounds


def test_band_review_active_only_when_finished_round_and_no_draft():
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    class _H:
        def __init__(self, st): self._state = st
    review = _H({"draft_round": None, "acquisition_sessions": [{"session_id": "r1"}]})
    planning = _H({"draft_round": object(), "acquisition_sessions": [{"session_id": "r1"}]})
    fresh = _H({"draft_round": None, "acquisition_sessions": []})     # first round / fresh well
    assert AcquisitionMixin._band_review_active(review) is True
    assert AcquisitionMixin._band_review_active(planning) is False
    assert AcquisitionMixin._band_review_active(fresh) is False
    # A single-round / legacy well carrying a display-only collected_band_snapshot (no session) is ALSO in
    # review — the list shows that stored/reconstructed banding, so the live overlay must be suppressed.
    snap_review = _H({"draft_round": None, "acquisition_sessions": [], "collected_band_snapshot": {"n_bands": 6}})
    snap_planning = _H({"draft_round": object(), "collected_band_snapshot": {"n_bands": 6}})
    assert AcquisitionMixin._band_review_active(snap_review) is True     # NEW: snapshot -> review
    assert AcquisitionMixin._band_review_active(snap_planning) is False  # a draft still wins (show live)


def test_focus_accuracy_readout_gates_on_the_worst_landmark_not_just_rms():
    """The readout must catch a SINGLE mistyped landmark, which is exactly the case the averaged RMS dilutes:
    a big worst-residual with a LOW overall RMS must still go red (gate on the worst residual, like the sibling
    calibration check). Green only when both are within threshold; hidden when there is no surface."""
    from unittest.mock import MagicMock
    import numpy as np
    from raman.targeting.targeting_acquisition import AcquisitionMixin

    def _mk(res, rms, label="L25"):
        ns = MagicMock()
        ns._cfg = {"targeting": {"focus_surface_rms_warn_um": 2.0, "focus_surface_worst_warn_um": 4.0}}
        ns._focus_worst_landmark_label.return_value = label
        return ns, MagicMock(loo_residuals_um=np.array(res), rms_residual_um=rms, kind="tps", n_used=len(res))

    # good fit (both under threshold) -> green, named worst, NO warning log
    ns, hm = _mk([0.1, -0.5, 0.3], 0.4)
    AcquisitionMixin._refresh_focus_accuracy(ns, hm)
    txt = ns._lbl_focus_accuracy.setText.call_args[0][0]
    assert "RMS 0.40" in txt and "L25" in txt and not txt.startswith("⚠")
    ns._log.assert_not_called()
    ns._lbl_focus_accuracy.setVisible.assert_called_with(True)

    # THE REGRESSION THE REVIEW CAUGHT: a +8µm typo on a many-landmark well dilutes to a LOW rms (1.9 < 2.0)
    # but a HIGH worst (8.0 > 4.0) — must go red + name the suspect + log, NOT stay green.
    ns2, hm2 = _mk([0.2, 8.0, 0.1], 1.9)
    AcquisitionMixin._refresh_focus_accuracy(ns2, hm2)
    txt2 = ns2._lbl_focus_accuracy.setText.call_args[0][0]
    assert txt2.startswith("⚠") and "L25" in txt2 and "mistyped" in txt2
    assert ns2._log.called
    ns2._lbl_focus_accuracy.setStyleSheet.assert_called_with("color: #b00; font-weight: bold;")

    # a generally-noisy surface (rms over, worst under) -> red via the RMS reason
    ns3, hm3 = _mk([1.5, 1.8, 1.6], 2.6)
    AcquisitionMixin._refresh_focus_accuracy(ns3, hm3)
    txt3 = ns3._lbl_focus_accuracy.setText.call_args[0][0]
    assert txt3.startswith("⚠") and "noisy" in txt3
    assert ns3._log.called

    # no surface -> readout hidden
    ns4 = MagicMock()
    AcquisitionMixin._refresh_focus_accuracy(ns4, None)
    ns4._lbl_focus_accuracy.setVisible.assert_called_with(False)


def test_focus_worst_landmark_label_maps_through_the_finite_filter():
    """The worst-residual index (into the KEPT fit landmarks) maps back through the finite-drop + Z-complete
    subset to the operator's landmark label, so the readout names the right one."""
    from unittest.mock import MagicMock
    import numpy as np
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    ns = MagicMock()
    ns._state = {"landmarks": [{"label": f"L{i + 1}", "pixel": [i, i], "stage": [i, i], "z": float(i)}
                               for i in range(4)]}
    hm = MagicMock(kept_mask=np.array([True, False, True, True]))   # the fit dropped L2 (non-finite Z)
    # residual index 2 = the 3rd KEPT landmark = original L4
    assert AcquisitionMixin._focus_worst_landmark_label(ns, hm, 2) == "L4"


def test_review_mode_band_rows_are_inert():
    """The read-only review rows (finished round OR reconstructed legacy snapshot) must NOT act on a click:
    their indices do not map to the live, possibly z0-renumbered band_plan, so selecting/using them would
    bind to the WRONG band and dirty the session. Both itemClicked handlers must no-op in review mode."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin
    # band-row click: no selection into the live plan
    ns = MagicMock(); ns._band_review_active.return_value = True
    AcquisitionMixin._on_band_row_clicked(ns)
    ns._select_band.assert_not_called()
    # sensor "use band Z" click: no set-Z move, no dirty-marking commit
    ns2 = MagicMock(); ns2._band_review_active.return_value = True
    SensorPlacementMixin._sensor_use_band_z(ns2)
    ns2._sensor_setz_spin.setValue.assert_not_called()
    ns2._commit_sensor_block.assert_not_called()
    # control (proves the guard is what blocks it): NOT in review -> a click DOES select the band
    ns3 = MagicMock(); ns3._band_review_active.return_value = False
    ns3._state.get.return_value = {"plan": MagicMock(bands=[MagicMock(index=7)])}
    ns3._band_list.currentRow.return_value = 0
    AcquisitionMixin._on_band_row_clicked(ns3)
    ns3._select_band.assert_called_once_with(7)


def test_refresh_band_overlay_suppressed_while_reviewing_a_finished_round():
    """In review mode the band list shows the round's stored snapshot, so the OVERLAY (a live recompute
    over the current surface) must be hidden rather than paint a banding the operator never used —
    otherwise the image disagrees with the list. Suppressed even with 'Show bands' ON, and the live fill
    is never even built."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    ns = MagicMock()
    ns._band_review_active.return_value = True
    ns._state = {}                          # a finished MULTI-ROUND well: no paintable single-round snapshot
    ns._chk_show_bands.isChecked.return_value = True
    AcquisitionMixin._refresh_band_overlay(ns)
    ns._band_overlay_item.setVisible.assert_called_once_with(False)
    ns._ensure_band_fill.assert_not_called()
    ns._band_sel_edge_item.setData.assert_called_once_with([], [])


def test_snapshot_review_paints_the_overlay_when_show_bands_on():
    """A collected-band snapshot is paintable (its own z0 lines the stripes up with the band list), so
    'Show bands on image' must actually PAINT the reconstructed bands in review mode — not silently hide
    them the way the multi-round session review does."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_acquisition import AcquisitionMixin
    ns = MagicMock()
    ns._band_review_active.return_value = True
    ns._state = {"collected_band_snapshot": {"z0_um": 0.5, "bands": [{"index": 4}, {"index": 9}]}}
    ns._chk_show_bands.isChecked.return_value = True
    ns._ensure_band_fill.return_value = (object(), (10, 10))     # a real (rgba, (W,H)) so paint proceeds
    AcquisitionMixin._refresh_band_overlay(ns)
    ns._ensure_band_fill.assert_called_once()                   # painted, not hidden
    ns._band_overlay_item.setVisible.assert_called_with(True)
    # and with Show-bands OFF the snapshot overlay hides (checkbox is still respected)
    ns2 = MagicMock()
    ns2._band_review_active.return_value = True
    ns2._state = {"collected_band_snapshot": {"z0_um": 0.5, "bands": [{"index": 4}]}}
    ns2._chk_show_bands.isChecked.return_value = False
    AcquisitionMixin._refresh_band_overlay(ns2)
    ns2._band_overlay_item.setVisible.assert_called_once_with(False)


def test_two_round_provenance_join_has_no_collision():
    """The cross-round-safe answer to 'different bands across rounds': never key on a band index —
    join per cell. round_of_cell (round per cell) + cell_collect_z (focus-Z per cell) reconstruct each
    cell's (round, collection-Z) with no band identity and no id collision (new cells each round)."""
    from raman.core.acquisition_session import AcquisitionSession, round_of_cell
    # round 1 measured {1,2} at focus 20.6; round 2 (a different mount) measured {3,4} at focus 18.6
    sessions = [AcquisitionSession(session_id="r1", acq_date="2026-07-05", measured_cell_ids=[1, 2]),
                AcquisitionSession(session_id="r2", acq_date="2026-07-12", measured_cell_ids=[3, 4])]
    cell_round = round_of_cell(sessions)                # one-cell-one-round (raises on a cross-round dup)
    cell_collect_z = {1: 20.6, 2: 20.6, 3: 18.6, 4: 18.6}
    joined = {c: (cell_round[c], cell_collect_z[c]) for c in cell_round}
    assert joined == {1: ("r1", 20.6), 2: ("r1", 20.6), 3: ("r2", 18.6), 4: ("r2", 18.6)}
