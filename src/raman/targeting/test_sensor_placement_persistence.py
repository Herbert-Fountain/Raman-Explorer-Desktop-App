"""Persistence tests for the Optimal Sensor Placement experiment (§5), driven
against a REAL AppState (not a plain-dict stand-in): a routed field like um_per_px
can only be SET to None, never popped, and a dict stand-in hides that — so the
save/restore + dirty behaviour is verified on the genuine state object.

The restore method is a pure SessionMixin method that only touches self._state /
self._log, so it is exercised via a tiny stub without booting Qt.
"""
from raman.core.app_state import AppState, SAVABLE_KEYS
from raman.targeting.targeting_session import SessionMixin
from raman.targeting import sensor_placement as sp


def _block(seg_signature="sig"):
    return sp.make_block(
        config={"spacing_um": 3.0, "spacing_px": 12.0, "margin_um": 1.5, "margin_px": 6.0,
                "lattice": "hex", "jitter_frac": 0.0, "jitter_seed": 0},
        selected_ids=[7, 12], band_index=2, set_z_um=1.5,
        grids={7: [(10.0, 20.0)], 12: [(30.0, 40.0)]},
        seg_signature=seg_signature, labels_sha256="lh")


class _Stub:
    """Minimal SessionMixin host: real AppState + a log sink."""
    def __init__(self, state):
        self._state = state
        self.logs = []

    def _log(self, msg, color=None):
        self.logs.append(str(msg))


def test_sensor_placement_is_savable_and_unrouted():
    assert "sensor_placement" in SAVABLE_KEYS
    s = AppState()
    s["sensor_placement"] = _block()
    assert "sensor_placement" in s._extra          # unrouted -> plain _extra dict
    s["sensor_placement"] = None                   # the clear never raises for an unrouted key
    del s["sensor_placement"]                       # poppable (a routed key would KeyError here)


def test_whole_value_write_marks_dirty_on_real_appstate():
    s = AppState()
    fired = []
    s._dirty_cb = lambda k: fired.append(k)
    s["sensor_placement"] = _block()               # H3: whole-value write of a SAVABLE key
    assert fired == ["sensor_placement"]


def test_restore_sets_block_from_manifest():
    s = AppState()
    stub = _Stub(s)
    block = _block(seg_signature=None)             # no seg guard noise
    SessionMixin._restore_sensor_placement(stub, {}, {"sensor_placement": block}, {}, "p")
    assert s.get("sensor_placement") == block


def test_restore_without_block_clears_prior_session():
    s = AppState()
    s["sensor_placement"] = _block()               # a previously-open session's grids
    stub = _Stub(s)
    SessionMixin._restore_sensor_placement(stub, {}, {}, {}, "p")   # new session carries no block
    assert s.get("sensor_placement") is None       # prior grids wiped, not leaked into this session


def test_restore_warns_on_segmentation_drift_but_keeps_block():
    s = AppState()
    s["mosaic_cells"] = [{"id": 7, "x": 1.0, "y": 2.0, "area_px": 5.0,
                          "outline": [[0, 0], [1, 0], [1, 1]]}]
    stub = _Stub(s)
    block = _block(seg_signature="STALE-SIGNATURE-THAT-WONT-MATCH")
    SessionMixin._restore_sensor_placement(stub, {}, {"sensor_placement": block}, {}, "p")
    assert any("segmentation changed" in m for m in stub.logs)     # WARNed
    assert s.get("sensor_placement") == block                      # but NOT discarded


class _SpinStub:
    def __init__(self):
        self._v = None
        self._blocked = False
    def setValue(self, v):
        self._v = float(v)
    def value(self):
        return self._v
    def blockSignals(self, b):
        self._blocked = bool(b)


class _ChkStub:
    def __init__(self):
        self._c = None
    def setChecked(self, b):
        self._c = bool(b)
    def blockSignals(self, b):
        pass


def test_hydrate_from_block_rehydrates_runtime_mirrors_and_spinners():
    """Regression (adversarial review): restore must rehydrate _sensor_selected_ids / _sensor_grids
    AND the spinners from the persisted block — otherwise the reopened experiment shows nothing and the
    next _commit_sensor_block rebuilds an EMPTY block over the saved one, and a re-export uses the wrong
    set-Z / spacing."""
    from raman.targeting.targeting_sensor_placement import SensorPlacementMixin

    class _Host:
        pass
    h = _Host()
    h._sensor_setz_spin = _SpinStub()
    h._sensor_spacing_spin = _SpinStub()
    h._sensor_margin_spin = _SpinStub()
    h._chk_sensor_region = _ChkStub()
    SensorPlacementMixin._hydrate_sensor_from_block(h, _block())

    assert h._sensor_selected_ids == [7, 12]
    assert h._sensor_grids == {7: [(10.0, 20.0)], 12: [(30.0, 40.0)]}
    assert h._sensor_setz_spin.value() == 1.5            # from block set_z_um
    assert h._sensor_spacing_spin.value() == 3.0          # from block config
    assert h._sensor_margin_spin.value() == 1.5


def test_restore_survives_a_bad_block_without_aborting():
    s = AppState()
    stub = _Stub(s)
    # a malformed block (not a mapping) must be caught, not raised — restore must go on
    SessionMixin._restore_sensor_placement(stub, {}, {"sensor_placement": 12345}, {}, "p")
    # cleared first, malformed block rejected -> ends None (no exception escaped)
    assert s.get("sensor_placement") is None
