import pytest

from raman.session.experiment import (
    DEFAULT_GATE,
    GATE_QUANTITIES,
    Experiment,
    WellHandle,
    apply_experiment_meta,
    experiment_meta_dict,
    import_legacy_session,
    new_experiment,
    normalize_gate,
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


# --- the 'imaged' rung: a well can hold images with no spectra yet ---------------------------------
#
# A well acquires images (BF + optional FL) LONG before it is measured, and for the whole of that
# interval it is neither 'configured' (it has real data) nor 'acquired' (it has no spectra). Status is
# therefore derived from CONTENT, not from the mere existence of a bundle.

def test_a_well_with_an_image_source_and_no_bundle_reads_imaged():
    h = WellHandle("A3", source={"kind": "file", "bf": "/img/A3_BF.tif"})
    assert well_status(h) == "imaged"


def test_an_image_source_outranks_metadata_only_configured():
    h = WellHandle("A3", metadata={"cell_type": "Huh7"},
                   source={"kind": "file", "bf": "/img/A3_BF.tif"})
    assert well_status(h) == "imaged"                 # having images beats merely being configured


def test_a_saved_well_known_to_have_no_spectra_reads_imaged_not_acquired():
    # The well has been opened and saved (segmentation, targets) but never measured. Before this rung
    # existed the bundle alone made it read 'acquired' — a green well that holds no Raman at all.
    h = WellHandle("A3", bundle_path="/x/A3.zip", has_spectra=False)
    assert well_status(h) == "imaged"


def test_a_bundle_known_to_hold_spectra_reads_acquired():
    assert well_status(WellHandle("A3", bundle_path="/x/A3.zip", has_spectra=True)) == "acquired"


def test_a_bundle_of_undetermined_content_still_reads_acquired():
    # has_spectra is TRI-state: None means "not yet determined", which is not the same as False. A
    # legacy import records a bundle without opening it, and must keep reading 'acquired' as it does
    # today; the store overwrites None with a real answer when it indexes the well.
    h = WellHandle("A1", bundle_path="/x/A1.zip")
    assert h.has_spectra is None
    assert well_status(h) == "acquired"


def test_well_status_of_reports_imaged_then_acquired():
    """The content ladder. Named well-groups used to make a well 'configured' by membership alone;
    they were removed 2026-07-27, so 'configured' now means the well has metadata of its own."""
    e = new_experiment("x", experiment_id="e")
    e.ensure_well("A1").metadata["cell_type"] = "pHDF"
    assert e.well_status_of("A1") == "configured"                     # its own metadata
    e.ensure_well("A1").source = {"kind": "file", "bf": "/img/A1.tif"}
    assert e.well_status_of("A1") == "imaged"                         # images outrank metadata
    e.ensure_well("A1").bundle_path = "/x/A1.zip"
    e.ensure_well("A1").has_spectra = False
    assert e.well_status_of("A1") == "imaged"                         # saved, still unmeasured
    e.ensure_well("A1").has_spectra = True
    assert e.well_status_of("A1") == "acquired"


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
        self.materialized = []          # HANDLES passed to materialize()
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

    def materialize(self, handle):
        self.calls.append(("materialize", handle.well_id)); self.materialized.append(handle)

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
    # Exact protocol order: save-check → guard → quiesce → snapshot-out → load-in → restore-in. The
    # save-check comes first because the dirty flag is cleared by the save's own callback, so asked
    # before the wait it reports work the app is at that moment writing to disk as unsaved.
    assert _names(d) == ["is_saving", "is_dirty", "quiesce_workers",
                         "capture", "materialize", "restore"]
    assert [h.well_id for h in d.materialized] == ["B1"]   # the DESTINATION HANDLE was materialized
    assert d.materialized[0].bundle_path == "/b.zip"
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
    assert _names(d) == ["is_saving", "is_dirty", "confirm"]   # stopped at the decline — nothing after
    assert d.materialized == [] and "quiesce_workers" not in _names(d)
    assert e.active_well_id == "A1"                     # UNCHANGED
    assert e.well("A1").handle_transient is None        # nothing captured


def test_swap_active_dirty_accept_proceeds():
    e = _AB_experiment()
    d = _FakeDriver(dirty=True, confirm=True)           # user accepts → swap proceeds
    out = swap_active(e, "B1", d)
    assert _names(d) == ["is_saving", "is_dirty", "confirm", "quiesce_workers",
                         "capture", "materialize", "restore"]
    assert e.active_well_id == "B1" and out is not None


def test_swap_active_waits_for_an_in_flight_save_then_swaps():
    e = _AB_experiment()
    d = _FakeDriver(saving=True, save_ok=True)          # a save is mid-flight; the wait completes
    out = swap_active(e, "B1", d)
    # is_saving() reported True, so wait_for_save was invoked (with a positive timeout) BEFORE the
    # dirty guard, and therefore before quiesce.
    assert _names(d) == ["is_saving", "wait_for_save", "is_dirty", "quiesce_workers",
                         "capture", "materialize", "restore"]
    wait_call = next(c for c in d.calls if not isinstance(c, str) and c[0] == "wait_for_save")
    assert wait_call[1] > 0                              # a bounded timeout was passed
    assert e.active_well_id == "B1" and out is not None


def test_a_swap_during_a_save_that_lands_clean_asks_nothing():
    """The whole point of waiting BEFORE the guard: a save that lands leaves nothing unsaved to warn
    about, so the operator who clicked a well the instant Save As returned is not asked to choose
    between discarding and cancelling work the app was in the middle of writing.

    Measured before the reorder (``drive_operator.py --scenario fast``): the dialog appeared — "The
    current well has unsaved changes" — while ``_saving`` was True and the bundle landed intact
    seconds later. That is Herb's reported prompt, one route over.
    """
    e = _AB_experiment()

    class _LandsClean(_FakeDriver):
        def wait_for_save(self, timeout):
            self._dirty = False                 # what the save's own callback does when it lands
            return super().wait_for_save(timeout)
    d = _LandsClean(dirty=True, saving=True, confirm=False)
    out = swap_active(e, "B1", d)
    assert "confirm" not in _names(d), f"warned about work it had just written: {_names(d)}"
    assert out is not None and e.active_well_id == "B1"


def test_swap_active_save_timeout_aborts_and_leaves_active_unchanged():
    e = _AB_experiment()
    d = _FakeDriver(saving=True, save_ok=False)         # the save never settles → wait times out
    out = swap_active(e, "B1", d)
    assert out is None
    assert "quiesce_workers" not in _names(d)           # never quiesced / never materialized
    assert d.materialized == []
    assert e.active_well_id == "A1"                     # NEVER swap into a half-written well
    assert e.well("A1").handle_transient is None


def test_swap_active_restores_the_destinations_own_stored_snapshot():
    e = _AB_experiment()
    e.well("B1").handle_transient = {"snap": "B-prior"} # B was visited before and left state
    d = _FakeDriver()
    swap_active(e, "B1", d)
    assert d.restored == [{"snap": "B-prior"}]          # B's own snapshot comes back, not A's


def test_swap_active_rejects_an_unknown_well():
    e = _AB_experiment()
    d = _FakeDriver()
    with pytest.raises(ValueError):
        swap_active(e, "C1", d)                          # not a member of this experiment
    assert d.materialized == [] and e.active_well_id == "A1"


def test_swap_active_opens_an_empty_well_as_a_clean_slate():
    """Opening a well that holds nothing is how it GETS something: it becomes active and the workspace
    is cleared for it, so a brightfield loaded next belongs to that well. Refusing here left the
    operator selecting an empty well, switching to Targeting Setup, and seeing the PREVIOUS well's
    images — with no way to build the new one."""
    e = _AB_experiment()
    e.add_well(WellHandle("C1"))                         # no bundle, no images
    d = _FakeDriver()
    out = swap_active(e, "C1", d)
    assert out is not None
    assert [h.well_id for h in d.materialized] == ["C1"]
    assert e.active_well_id == "C1", "the empty well must become the active one"


def test_swap_active_materializes_a_well_that_has_images_but_no_bundle():
    """The images-only well is the whole point of the 'imaged' rung: it has never been saved, so it has
    no bundle, but it holds real data and MUST be openable. Before this it raised."""
    e = _AB_experiment()
    e.add_well(WellHandle("A3", source={"kind": "file", "bf": "/img/A3_BF.tif"}))
    d = _FakeDriver()
    out = swap_active(e, "A3", d)
    assert out is not None
    assert [h.well_id for h in d.materialized] == ["A3"]
    assert d.materialized[0].bundle_path is None         # nothing on disk — materialize from the source
    assert e.active_well_id == "A3"


def test_swap_active_passes_the_handle_so_the_driver_can_choose_its_branch():
    """The driver needs the HANDLE, not a path: only the handle says whether to load a bundle or build
    a fresh well from images. Passing a path could not express the second case."""
    e = _AB_experiment()
    d = _FakeDriver()
    swap_active(e, "B1", d)
    assert d.materialized[0] is e.well("B1")             # the live handle itself, by identity


# --- metadata entry cascade: plate default → per-well override (P3) ---------------------------------

def test_ensure_well_creates_a_bare_well_and_validates_the_id():
    e = new_experiment("x", experiment_id="e")
    h = e.ensure_well("C4")                               # not previously added
    assert h.well_id == "C4" and e.wells["C4"] is h
    assert e.ensure_well("C4") is h                       # idempotent — returns the same handle
    with pytest.raises(ValueError):
        e.ensure_well("Z9")                              # not a 24-well id


def test_set_field_at_well_scope_writes_an_override_and_updates_status():
    e = new_experiment("x", experiment_id="e")
    assert well_status(e.ensure_well("A1")) == "empty"
    e.set_field("A1", "treatment_agent", "Doxorubicin", scope="well")
    assert e.well("A1").metadata["treatment_agent"] == "Doxorubicin"
    assert e.well("A1").status == "configured"            # metadata now present → configured


def test_set_field_at_plate_scope_cascades_to_every_well_without_an_override():
    e = new_experiment("x", experiment_id="e")
    e.ensure_well("A1"); e.ensure_well("B1")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")  # a plate default (well arg is ignored for scope)
    assert e.plate_meta["cell_type"] == "Huh7"
    # every well without its own override resolves to the plate default...
    assert e.resolve_field("A1", "cell_type") == ("Huh7", "plate")
    assert e.resolve_field("B1", "cell_type") == ("Huh7", "plate")
    # ...until one gets a well-level override, which then wins (most-specific-wins).
    e.set_field("B1", "cell_type", "pHDF", scope="well")
    assert e.resolve_field("B1", "cell_type") == ("pHDF", "well")
    assert e.resolve_field("A1", "cell_type") == ("Huh7", "plate")   # A1 still the plate default


def test_resolve_field_reports_unset_as_empty_source():
    e = new_experiment("x", experiment_id="e")
    assert e.resolve_field("A1", "media") == (None, "")   # nothing anywhere


def test_set_field_empty_value_clears_at_that_scope():
    e = new_experiment("x", experiment_id="e")
    e.set_field("A1", "media", "DMEM", scope="plate")
    e.set_field("A1", "media", "", scope="plate")         # empty clears
    assert "media" not in e.plate_meta
    e.set_field("A1", "stain", "DAPI", scope="well")
    e.set_field("A1", "stain", None, scope="well")        # None clears too
    assert "stain" not in e.well("A1").metadata


def test_experiment_meta_dict_roundtrips_through_apply():
    e = new_experiment("Dox #3", experiment_id="e")
    e.add_well(WellHandle("A1", bundle_path="/a.zip"))    # acquired — its bundle must survive
    e.set_field("A1", "treatment", "Dox 200nM", scope="well")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")
    d = experiment_meta_dict(e)
    assert d["name"] == "Dox #3"
    assert d["plate_meta"] == {"cell_type": "Huh7"}
    assert d["wells"]["A1"] == {"treatment": "Dox 200nM"}
    # Re-hydrate a FRESH experiment (bundle refs come from the session, not this dict).
    e2 = new_experiment("", experiment_id="e")
    e2.add_well(WellHandle("A1", bundle_path="/a.zip"))
    apply_experiment_meta(e2, d)
    assert e2.name == "Dox #3"
    assert e2.resolve_field("A1", "treatment") == ("Dox 200nM", "well")
    assert e2.resolve_field("A1", "cell_type") == ("Huh7", "plate")
    assert e2.well("A1").bundle_path == "/a.zip"          # heavy ref preserved


# --- named well-groups were REMOVED -----------------------------------------------------------------
#
# The cascade was plate < group < well. Groups went on operator request 2026-07-27: painting parameters
# across wells and editing a multi-well selection together cover what they were for, and a three-tier
# cascade the operator could not describe is worse than a two-tier one they can.

def test_the_cascade_is_two_tiers():
    """A well's own value beats the plate default, and there is nothing in between."""
    e = new_experiment("x", experiment_id="e")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")
    assert e.resolve_field("A1", "cell_type") == ("Huh7", "plate")
    e.set_field("A1", "cell_type", "pHDF")
    assert e.resolve_field("A1", "cell_type") == ("pHDF", "well")


def test_the_group_api_is_gone():
    """Left behind, it would be a second way to write metadata that nothing displays."""
    e = new_experiment("x", experiment_id="e")
    for name in ("add_group", "set_group_field", "remove_group", "groups_of_well"):
        assert not hasattr(e, name), f"{name} survived the removal"
    assert not hasattr(e, "groups")


def _warnings_from(fn):
    """Run ``fn`` and return the WARNING records this package emitted.

    A handler attached directly to the logger, rather than ``caplog``: the application configures
    its own logging, so a fixture that hangs off the root logger captured nothing here and the test
    passed against a warning that was never emitted — a guard that could not fail.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.experiment")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


def test_an_index_written_before_the_removal_still_loads():
    """A .rexp saved with groups must open. Groups with VALUES are reported, not dropped in silence:
    those values used to cascade to their member wells and now do not, so a quiet drop would change
    resolved metadata with nothing to point at."""
    from raman.session.experiment import apply_experiment_meta
    e = new_experiment("x", experiment_id="e")
    said = _warnings_from(lambda: apply_experiment_meta(
        e, {"name": "P", "plate_meta": {}, "wells": {},
            "groups": {"Dosed": {"wells": ["A1"], "metadata": {"cell_type": "pHDF"}}}}))
    assert e.name == "P"
    assert "Dosed" in said, said


def test_an_empty_group_record_passes_without_comment():
    """Every experiment written by the previous build carries "groups": {} — warning on that would
    cry wolf on every open."""
    from raman.session.experiment import apply_experiment_meta
    e = new_experiment("x", experiment_id="e")
    said = _warnings_from(lambda: apply_experiment_meta(
        e, {"name": "P", "plate_meta": {}, "wells": {}, "groups": {}}))
    assert "group" not in said.lower(), said


# --- the cross-well fluorescence gate ---------------------------------------------------------------
#
# The gate is plate-wide and it is a SCIENTIFIC CLAIM: "above 5000 on corrected fluorescence is
# positive" produces the percent-positive column an operator writes into a figure. Until 2026-07-28 it
# lived only in the Gate and Counts widgets, so reopening the experiment silently reset it to 1000 on
# corrected fluorescence and the figure could not be reproduced. These tests pin the round trip, and in
# particular the 0.0 case, which is the one a truthiness bug turns back into the default.
#
# Every value used below is DISTINCT from the default and from the others, so a mutation that hands one
# field's value to another, or that ignores the stored gate and returns the default, cannot pass.

_A_GATE = {"threshold": 4321.5, "quantity": "fl_raw", "selected_only": True}


def test_a_new_experiment_starts_on_the_default_gate():
    e = new_experiment("x", experiment_id="e")
    assert e.gate_settings() == DEFAULT_GATE
    assert e.gate_settings() is not DEFAULT_GATE          # a copy: editing it must not move the default


def test_the_gate_quantities_match_the_ones_the_gate_arithmetic_accepts():
    """``experiment`` duplicates the tuple rather than importing ``well_gate`` (numpy, comparability).
    A duplicate that drifts would let a quantity be stored that ``gate_wells`` then rejects."""
    from raman.session.well_gate import QUANTITIES
    assert GATE_QUANTITIES == QUANTITIES


def test_setting_the_gate_reports_that_it_changed_and_a_repeat_reports_that_it_did_not():
    """This bool IS the dirty signal: the panel re-applies the stored gate every time it is shown, and
    marking the experiment dirty for a value that did not move would rewrite the index on every visit."""
    e = new_experiment("x", experiment_id="e")
    assert e.set_gate_settings(threshold=4321.5) is True
    assert e.set_gate_settings(threshold=4321.5) is False
    assert e.set_gate_settings(quantity="fl_raw") is True
    assert e.set_gate_settings(quantity="fl_raw") is False
    assert e.set_gate_settings(selected_only=True) is True
    assert e.set_gate_settings(selected_only=True) is False
    assert e.gate_settings() == _A_GATE                   # ...and the three writes did not clobber each other


def test_setting_only_the_threshold_leaves_the_quantity_alone():
    """``None`` means "leave this one as it is" — moving the line in the histogram must not silently
    re-point the gate at a different readout."""
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(quantity="fl_raw")
    e.set_gate_settings(threshold=4321.5)
    assert e.gate_settings() == {"threshold": 4321.5, "quantity": "fl_raw", "selected_only": False}


def test_a_threshold_of_zero_is_stored_as_zero_and_reported_as_a_change():
    """0.0 is a legitimate threshold (fluorescence straddles zero once a background is subtracted) and
    it is falsy. ``if threshold:`` would drop it and leave the default standing."""
    e = new_experiment("x", experiment_id="e")
    assert e.set_gate_settings(threshold=0.0) is True
    assert e.gate_settings()["threshold"] == 0.0
    assert e.gate_settings()["threshold"] != DEFAULT_GATE["threshold"]


def test_turning_selected_wells_only_back_off_is_a_change_and_is_stored():
    """The other falsy-but-real field. ``if selected_only:`` would apply the tick and refuse to
    un-tick it, so the gate would stay pinned to a well selection the operator had already dropped."""
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(selected_only=True)
    assert e.set_gate_settings(selected_only=False) is True
    assert e.gate_settings()["selected_only"] is False


def test_the_gate_survives_the_session_metadata_round_trip():
    e = new_experiment("Dox #3", experiment_id="e")
    e.set_gate_settings(**_A_GATE)
    d = experiment_meta_dict(e)
    assert d["gate"] == _A_GATE                            # ...and it is IN the snapshot, not derived later
    e2 = new_experiment("", experiment_id="e")
    apply_experiment_meta(e2, d)
    assert e2.gate_settings() == _A_GATE


def test_a_zero_threshold_survives_the_session_metadata_round_trip_as_zero():
    """The case a truthiness bug breaks, end to end: 0.0 out, 0.0 back — never the default."""
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(threshold=0.0, quantity="fl_raw")
    e2 = new_experiment("", experiment_id="e")
    apply_experiment_meta(e2, experiment_meta_dict(e))
    assert e2.gate_settings()["threshold"] == 0.0
    assert e2.gate_settings()["quantity"] == "fl_raw"


def test_metadata_written_before_the_gate_existed_restores_the_default_gate():
    """The compatibility floor: a snapshot from a build with no gate in it must open, on the default."""
    e = new_experiment("x", experiment_id="e")
    apply_experiment_meta(e, {"name": "P", "plate_meta": {}, "wells": {}})
    assert e.name == "P"                                   # ...and the rest of the payload still applied
    assert e.gate_settings() == DEFAULT_GATE


def test_restoring_metadata_with_no_gate_REPLACES_a_gate_already_held():
    """The carryover bug class, in this module. ``_get_experiment`` re-hydrates a container from the
    loaded session; a conditional restore would leave the PREVIOUS experiment's threshold in place and
    report it as this one's. Both the no-gate payload and the empty payload must reset."""
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(**_A_GATE)
    apply_experiment_meta(e, {"name": "P", "plate_meta": {}, "wells": {}})
    assert e.gate_settings() == DEFAULT_GATE

    e.set_gate_settings(**_A_GATE)
    apply_experiment_meta(e, {})
    assert e.gate_settings() == DEFAULT_GATE


def test_a_payload_with_no_gate_restores_NO_GATE_rather_than_the_default_applied():
    """"The default gate" and "no gate was ever applied" are different facts, and only the second one
    is true of a snapshot that carries no gate.

    It matters because ``gate_is_set`` is what decides whether a gate is written to disk at all. If a
    gateless payload restored the default AS AN APPLIED GATE, the very next save would write a
    threshold nobody chose, and a reader could not tell it from one the operator set.
    """
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(**_A_GATE)
    apply_experiment_meta(e, {"name": "P", "plate_meta": {}, "wells": {}})
    assert e.gate_is_set() is False, "a gateless payload left an applied gate behind"
    assert e.gate_settings() == DEFAULT_GATE      # ...and it still OPENS on the default
    assert "gate" not in experiment_meta_dict(e), experiment_meta_dict(e).get("gate")


def test_a_payload_that_carries_a_gate_restores_it_as_an_applied_one():
    """The control: restoring a real gate must still count as applied, or nothing would ever be
    written and the test above would pass against a build that dropped the gate entirely."""
    e = new_experiment("x", experiment_id="e")
    other = new_experiment("y", experiment_id="f")
    other.set_gate_settings(**_A_GATE)
    apply_experiment_meta(e, experiment_meta_dict(other))
    assert e.gate_is_set() is True
    assert experiment_meta_dict(e)["gate"] == _A_GATE


def test_a_gate_settings_read_cannot_be_used_to_mutate_the_experiment():
    """A gate changed behind ``set_gate_settings``'s back is a change nothing marks dirty."""
    e = new_experiment("x", experiment_id="e")
    got = e.gate_settings()
    got["threshold"] = 4321.5
    assert e.gate_settings()["threshold"] == DEFAULT_GATE["threshold"]


def test_an_unreadable_stored_threshold_falls_back_and_says_so():
    """Silence here would show a threshold the file does not contain."""
    said = _warnings_from(lambda: normalize_gate({"threshold": "abc", "quantity": "fl_raw"}))
    assert "abc" in said, said
    assert normalize_gate({"threshold": "abc", "quantity": "fl_raw"}) == {
        "threshold": DEFAULT_GATE["threshold"], "quantity": "fl_raw", "selected_only": False}


def test_a_nan_threshold_is_refused():
    """NaN compares false against everything, so a NaN gate reports every cell as negative — a
    plate of plausible-looking zeros rather than an error."""
    assert normalize_gate({"threshold": float("nan")})["threshold"] == DEFAULT_GATE["threshold"]
    assert normalize_gate({"threshold": float("inf")})["threshold"] == DEFAULT_GATE["threshold"]


def test_a_quantity_this_build_does_not_know_falls_back_and_says_so():
    said = _warnings_from(lambda: normalize_gate({"threshold": 4321.5, "quantity": "fl_ratio"}))
    assert "fl_ratio" in said, said
    got = normalize_gate({"threshold": 4321.5, "quantity": "fl_ratio"})
    assert got == {"threshold": 4321.5, "quantity": DEFAULT_GATE["quantity"], "selected_only": False}


def test_an_absent_gate_passes_without_comment():
    """The ordinary case — every experiment written before this change. Warning on it would cry wolf
    on every open and train the operator to ignore the real warning above."""
    assert _warnings_from(lambda: normalize_gate(None)) == ""
    assert _warnings_from(lambda: normalize_gate({})) == ""
    assert normalize_gate(None) == DEFAULT_GATE and normalize_gate({}) == DEFAULT_GATE


def test_a_gate_that_is_not_a_set_of_settings_at_all_falls_back_and_says_so():
    said = _warnings_from(lambda: normalize_gate(4321.5))
    assert "4321.5" in said, said
    assert normalize_gate(4321.5) == DEFAULT_GATE


def test_turning_the_narrowing_off_clears_the_wells_it_recorded():
    """The empty list is a real value, and the falsy-but-meaningful case of this field.

    With "Selected wells only" off the gate covered every well that carries fluorescence, so leaving
    the previous set attached would have the record name an operand the gate no longer had. ``if
    wells:`` here would apply a set and then refuse to drop it.
    """
    e = new_experiment("x", experiment_id="e")
    e.set_gate_settings(selected_only=True, wells=["A3", "B2"])
    assert e.gate_settings()["wells"] == ["A3", "B2"]
    assert e.set_gate_settings(selected_only=False, wells=[]) is True
    assert "wells" not in e.gate_settings(), e.gate_settings()


def test_a_gate_that_names_a_well_this_plate_does_not_have_says_so_and_drops_it():
    """A recorded well set is a claim about which cells produced the percentages. An id that is not
    on the plate makes that claim quietly wrong, so it is dropped BY NAME rather than kept."""
    e = new_experiment("x", experiment_id="e")
    said = _warnings_from(lambda: e.set_gate_settings(selected_only=True, wells=["A3", "Z9"]))
    assert e.gate_settings()["wells"] == ["A3"], e.gate_settings()
    assert "Z9" in said, said


# --- a destination whose file is not on this PC (2026-10-19) ---------------------------------------

def test_a_missing_bundle_is_refused_before_anything_is_asked():
    """A copied or partly copied experiment: the well's bundle is not here. The swap must refuse before
    it asks about unsaved work, quiesces anything or captures the outgoing well, so the screen keeps the
    open well exactly as it was. SharedCaptureError is what the controller already reports by name."""
    from raman.session.shared_capture import MissingInputError, SharedCaptureError

    class _Missing(_FakeDriver):
        def missing_input(self, handle):
            self.calls.append(("missing_input", handle.well_id))
            return handle.bundle_path

    e = _AB_experiment()
    d = _Missing(dirty=True)
    with pytest.raises(MissingInputError) as exc:
        swap_active(e, "B1", d)
    assert isinstance(exc.value, SharedCaptureError)
    assert "/b.zip" in str(exc.value) and "not on this PC" in str(exc.value), str(exc.value)
    assert _names(d) == ["missing_input"], d.calls
    assert e.active_well_id == "A1"


def test_a_driver_without_missing_input_behaves_as_before():
    """The protocol step is optional: a driver that cannot say (the fakes, an older adapter) swaps as
    it always did."""
    e = _AB_experiment()
    d = _FakeDriver()
    swap_active(e, "B1", d)
    assert _names(d)[0] == "is_saving" and e.active_well_id == "B1"
