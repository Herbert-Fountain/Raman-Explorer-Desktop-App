import pytest

from raman.session.experiment import (
    Experiment,
    WellHandle,
    import_legacy_session,
    new_experiment,
    plate_well_ids,
    swap_active,
    well_status,
)


def test_plate_has_24_wells_A1_through_D6_in_row_major_order():
    ids = plate_well_ids()
    assert len(ids) == 24
    assert ids[0] == "A1" and ids[5] == "A6" and ids[6] == "B1" and ids[-1] == "D6"


def test_well_status_derives_from_bundle_and_metadata():
    assert well_status(WellHandle("A1")) == "empty"                          # nothing set
    assert well_status(WellHandle("A1", metadata={"cell_type": "Huh7"})) == "configured"
    assert well_status(WellHandle("A1", bundle_path="/x/A1.zip")) == "acquired"  # has data


def test_new_experiment_mints_a_uuid_and_starts_empty():
    e = new_experiment("Dox dose-response")
    assert e.name == "Dox dose-response"
    assert isinstance(e.experiment_id, str) and len(e.experiment_id) >= 32   # a uuid hex
    assert e.wells == {} and e.active_well_id is None


def test_add_well_get_and_set_active():
    e = new_experiment("x", experiment_id="exp-1")     # inject id for determinism
    e.add_well(WellHandle("B1", metadata={"treatment": "Dox"}))
    assert e.well("B1").metadata["treatment"] == "Dox"
    e.set_active("B1")
    assert e.active is e.well("B1") and e.active_well_id == "B1"


def test_add_well_rejects_a_non_plate_id_and_a_duplicate():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.add_well(WellHandle("Z9"))                    # not a plate well id
    e.add_well(WellHandle("A1"))
    with pytest.raises(ValueError):
        e.add_well(WellHandle("A1"))                    # duplicate


def test_set_active_rejects_an_unknown_well():
    import pytest
    e = new_experiment("x", experiment_id="exp-1")
    with pytest.raises(ValueError):
        e.set_active("A1")                              # not added


def test_import_legacy_session_wraps_a_bundle_as_a_1_well_experiment(tmp_path):
    bundle = tmp_path / "Save_Session_legacy.zip"
    bundle.write_bytes(b"PK\x03\x04")                 # a stand-in .zip (M1 does not open it)
    e = import_legacy_session(str(bundle), well_id="A1", experiment_id="exp-legacy", name="legacy")
    assert e.experiment_id == "exp-legacy"
    assert list(e.wells) == ["A1"]
    w = e.well("A1")
    assert w.bundle_path == str(bundle)
    assert w.status == "acquired"                     # a real bundle -> acquired
    assert e.active_well_id == "A1"                   # the sole well is active


def test_import_legacy_session_defaults_well_A1_and_mints_an_id(tmp_path):
    bundle = tmp_path / "s.zip"; bundle.write_bytes(b"PK\x03\x04")
    e = import_legacy_session(str(bundle))
    assert list(e.wells) == ["A1"] and len(e.experiment_id) >= 32


# --- M2 Task 4: swap_active pure orchestration over an injected driver ------------------------------
#
# swap_active is a PURE orchestration over a driver protocol (is_dirty / confirm / is_saving /
# wait_for_save / quiesce_workers / capture / load / restore) so its exact call ORDER — and the two
# contamination guards (dirty-decline and save-timeout, both of which must ABORT without touching the
# active well) — are unit-testable with no Qt. The real adapter (well_swap.WellSwapDriver) is tested
# separately; here the driver is a recording fake.


class _FakeDriver:
    """Records the swap protocol call order + carries scripted answers. `capture()` returns a fresh
    numbered snapshot each call so the test can prove WHICH well's snapshot was stored / restored."""

    def __init__(self, *, dirty=False, confirm=True, saving=False, save_ok=True):
        self.calls = []                 # ordered protocol-call log (str or (str, arg) tuples)
        self._dirty = dirty
        self._confirm = confirm
        self._saving = saving
        self._save_ok = save_ok
        self.loaded = []                # paths passed to load()
        self.restored = []              # snapshots passed to restore()
        self._snap_seq = 0

    def is_dirty(self):
        self.calls.append("is_dirty"); return self._dirty

    def confirm(self):
        self.calls.append("confirm"); return self._confirm

    def is_saving(self):
        self.calls.append("is_saving"); return self._saving

    def wait_for_save(self, timeout):
        self.calls.append(("wait_for_save", timeout)); return self._save_ok

    def quiesce_workers(self):
        self.calls.append("quiesce_workers")

    def capture(self):
        self.calls.append("capture")
        self._snap_seq += 1
        return {"snap": self._snap_seq}

    def load(self, path):
        self.calls.append(("load", path)); self.loaded.append(path)

    def restore(self, snap):
        self.calls.append(("restore", snap)); self.restored.append(snap)


def _names(driver):
    return [c if isinstance(c, str) else c[0] for c in driver.calls]


def _AB_experiment():
    """A→active, B→idle; both acquired (have a bundle_path)."""
    e = new_experiment("x", experiment_id="exp-1")
    e.add_well(WellHandle("A1", bundle_path="/a.zip")); e.set_active("A1")
    e.add_well(WellHandle("B1", bundle_path="/b.zip"))
    return e


def test_swap_active_call_order_capture_store_and_timing():
    e = _AB_experiment()
    d = _FakeDriver()                                   # clean, not saving
    out = swap_active(e, "B1", d)
    # Exact protocol order: guard → save-check → quiesce → snapshot-out → load-in → restore-in.
    assert _names(d) == ["is_dirty", "is_saving", "quiesce_workers",
                         "capture", "load", "restore"]
    assert d.loaded == ["/b.zip"]                       # the DESTINATION bundle was loaded
    assert e.well("A1").handle_transient == {"snap": 1} # the OUTGOING well's snapshot is stored on it
    assert d.restored == [None]                         # B had no prior snapshot → restore(None)
    assert e.active_well_id == "B1"                     # active pointer advanced last
    assert set(out) >= {"out_ms", "in_ms"}              # per C6: swap-out vs swap-in measured apart
    assert out["out_ms"] >= 0.0 and out["in_ms"] >= 0.0


def test_swap_active_dirty_decline_does_not_load_or_change_active():
    e = _AB_experiment()
    d = _FakeDriver(dirty=True, confirm=False)          # user declines the unsaved-changes prompt
    out = swap_active(e, "B1", d)
    assert out is None
    assert _names(d) == ["is_dirty", "confirm"]         # stopped at the decline — nothing after
    assert d.loaded == [] and "quiesce_workers" not in _names(d)
    assert e.active_well_id == "A1"                     # UNCHANGED
    assert e.well("A1").handle_transient is None        # nothing captured


def test_swap_active_dirty_accept_proceeds():
    e = _AB_experiment()
    d = _FakeDriver(dirty=True, confirm=True)           # user accepts → swap proceeds
    out = swap_active(e, "B1", d)
    assert _names(d) == ["is_dirty", "confirm", "is_saving", "quiesce_workers",
                         "capture", "load", "restore"]
    assert e.active_well_id == "B1" and out is not None


def test_swap_active_waits_for_an_in_flight_save_then_swaps():
    e = _AB_experiment()
    d = _FakeDriver(saving=True, save_ok=True)          # a save is mid-flight; the wait completes
    out = swap_active(e, "B1", d)
    # is_saving() reported True, so wait_for_save was invoked (with a positive timeout) BEFORE quiesce.
    assert _names(d) == ["is_dirty", "is_saving", "wait_for_save", "quiesce_workers",
                         "capture", "load", "restore"]
    wait_call = next(c for c in d.calls if not isinstance(c, str) and c[0] == "wait_for_save")
    assert wait_call[1] > 0                              # a bounded timeout was passed
    assert e.active_well_id == "B1" and out is not None


def test_swap_active_save_timeout_aborts_and_leaves_active_unchanged():
    e = _AB_experiment()
    d = _FakeDriver(saving=True, save_ok=False)         # the save never settles → wait times out
    out = swap_active(e, "B1", d)
    assert out is None
    assert "quiesce_workers" not in _names(d)           # never quiesced / never loaded
    assert d.loaded == []
    assert e.active_well_id == "A1"                     # NEVER swap into a half-written well
    assert e.well("A1").handle_transient is None


def test_swap_active_restores_the_destinations_own_stored_snapshot():
    e = _AB_experiment()
    e.well("B1").handle_transient = {"snap": "B-prior"} # B was visited before and left state
    d = _FakeDriver()
    swap_active(e, "B1", d)
    assert d.restored == [{"snap": "B-prior"}]          # B's own snapshot comes back, not A's


def test_swap_active_rejects_unknown_and_unacquired_wells():
    e = _AB_experiment()
    d = _FakeDriver()
    with pytest.raises(ValueError):
        swap_active(e, "C1", d)                          # not a member
    e.add_well(WellHandle("C1"))                         # member but no bundle_path (empty well)
    with pytest.raises(ValueError):
        swap_active(e, "C1", d)                          # cannot materialize an un-acquired well
    assert d.loaded == [] and e.active_well_id == "A1"
