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
