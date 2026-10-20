"""Tests for experiment_store — the experiment FOLDER on disk (multi-well design §4).

This is the piece whose absence pinned the app to one well: with the plate map serialised inside a
single session's .zip, an experiment could not reference sibling wells. The store is that container —
``experiment.json`` alongside ``wells/`` and ``views/`` — and the properties that matter are:

* it round-trips everything the in-memory container holds (metadata cascade, captures, sources),
* the folder is MOVABLE (internal references are relative), and
* painting the plate never opens 24 zips: the expensive fact (does this well hold spectra?) is cached
  with a file stamp that invalidates it when the bundle changes underneath.
"""
import json

import pytest

from raman.session import experiment_store as _store_mod
from raman.session.experiment import DEFAULT_GATE, WellHandle, well_status
from raman.session.experiment_store import (
    INDEX_NAME,
    SCHEMA_VERSION,
    bundle_path_for,
    create_experiment,
    load_experiment,
    sync_wells,
    view_path_for,
    write_index,
)


def _exp_with_wells(folder):
    e = create_experiment(str(folder), name="Dox dose-response #3")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")
    e.ensure_well("A1").source = {"kind": "file", "bf": "/img/A1_BF.tif", "fl": "/img/A1_FL.tif"}
    e.ensure_well("A3").source = {"kind": "file", "bf": "/img/A3_BF.tif"}
    e.set_field("A3", "treatment_agent", "Doxorubicin", scope="well")
    # Named well-groups were removed 2026-07-27; the fixture used to build one here. What it was
    # really covering — that a per-well value and a plate default both survive a round trip — is
    # still covered by the two set_field calls above.
    e.set_field("A5", "concentration", 200, scope="well")
    return e


# --- creating the folder --------------------------------------------------------------------------

def test_create_experiment_lays_out_the_folder_and_writes_an_index(tmp_path):
    folder = tmp_path / "Dox #3.rexp"
    e = create_experiment(str(folder), name="Dox #3")
    assert (folder / INDEX_NAME).is_file()
    assert (folder / "wells").is_dir() and (folder / "views").is_dir()
    assert e.name == "Dox #3" and len(e.experiment_id) >= 32
    assert e.folder == str(folder)                     # the container knows where it lives
    on_disk = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    assert on_disk["schema"] == SCHEMA_VERSION and on_disk["experiment_id"] == e.experiment_id


def test_create_experiment_refuses_to_overwrite_an_existing_experiment(tmp_path):
    folder = tmp_path / "e.rexp"
    create_experiment(str(folder), name="first")
    with pytest.raises(FileExistsError):
        create_experiment(str(folder), name="second")   # never silently clobber someone's data


# --- round trip -----------------------------------------------------------------------------------

def test_round_trip_preserves_the_whole_cascade_and_its_sources(tmp_path):
    e = _exp_with_wells(tmp_path / "e.rexp")
    write_index(e)
    back = load_experiment(str(tmp_path / "e.rexp"))

    assert back.experiment_id == e.experiment_id and back.name == "Dox dose-response #3"
    assert back.resolve_field("A1", "cell_type") == ("Huh7", "plate")
    assert back.resolve_field("A3", "treatment_agent") == ("Doxorubicin", "well")
    assert back.resolve_field("A5", "concentration") == (200, "well")
    assert back.well("A1").source == {"kind": "file", "bf": "/img/A1_BF.tif", "fl": "/img/A1_FL.tif"}
    assert back.well("A3").source == {"kind": "file", "bf": "/img/A3_BF.tif"}
    assert well_status(back.well("A3")) == "imaged"


def test_round_trip_preserves_captures(tmp_path):
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.captures["cap_001"] = {"bf": "/img/plate_BF.tif", "fl": "/img/plate_FL.tif",
                             "um_per_px": 0.62, "acquired_at": "2026-08-02T14:10:00"}
    e.ensure_well("A1").source = {"kind": "crop", "capture": "cap_001", "roi": [120, 80, 900, 900]}
    write_index(e)
    back = load_experiment(str(tmp_path / "e.rexp"))
    assert back.captures["cap_001"]["um_per_px"] == 0.62
    assert back.well("A1").source["roi"] == [120, 80, 900, 900]


def test_an_experiment_with_no_wells_round_trips(tmp_path):
    e = create_experiment(str(tmp_path / "e.rexp"), name="empty")
    write_index(e)
    back = load_experiment(str(tmp_path / "e.rexp"))
    assert back.wells == {} and back.name == "empty"


# --- the folder must be movable -------------------------------------------------------------------

def test_internal_references_are_stored_relative_so_the_folder_can_move(tmp_path):
    folder = tmp_path / "here.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    h.view_path = view_path_for(e, "A1")
    (folder / "wells" / "A1.zip").write_bytes(b"PK\x03\x04")
    write_index(e)

    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["wells"]["A1"]["bundle"] == "wells/A1.zip"      # relative, forward slashes
    assert raw["wells"]["A1"]["view"] == "views/A1.npz"
    assert tmp_path.as_posix() not in json.dumps(raw), "an absolute path leaked into the index"

    moved = tmp_path / "moved.rexp"
    folder.rename(moved)
    back = load_experiment(str(moved))
    assert back.well("A1").bundle_path == str(moved / "wells" / "A1.zip")
    assert back.well("A1").view_path == str(moved / "views" / "A1.npz")


def test_source_paths_stay_absolute_because_they_point_outside_the_folder(tmp_path):
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.ensure_well("A1").source = {"kind": "file", "bf": "/img/elsewhere/A1_BF.tif"}
    write_index(e)
    raw = json.loads((tmp_path / "e.rexp" / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["wells"]["A1"]["source"]["bf"] == "/img/elsewhere/A1_BF.tif"


# --- the cached spectra fact + its stamp ----------------------------------------------------------

def test_has_spectra_is_cached_so_painting_the_plate_opens_no_bundles(tmp_path):
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    (folder / "wells" / "A1.zip").write_bytes(b"PK\x03\x04dummy")
    h.has_spectra = True
    # The fact is cached against the stamp it was PROBED at, which every writer records. Since
    # 2026-09-22 a fact with no probed stamp is written without one, so it is never paired with a file
    # it was not read from (test_floppy_saves_the_experiment: the stale-index test).
    h.bundle_stamp = _store_mod._stamp(h.bundle_path)
    write_index(e)

    back = load_experiment(str(folder))
    assert back.well("A1").has_spectra is True          # taken from the index, not from the zip
    assert well_status(back.well("A1")) == "acquired"


def test_a_bundle_changed_underneath_invalidates_the_cached_fact(tmp_path):
    """The index is the display authority, so a stale cache would paint a lying plate. The stamp is
    what stops that: a bundle edited outside the app reverts the well to 'undetermined', which the
    app then recomputes rather than trusting."""
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    bundle = folder / "wells" / "A1.zip"
    bundle.write_bytes(b"PK\x03\x04")
    h.has_spectra = True
    h.bundle_stamp = _store_mod._stamp(h.bundle_path)   # probed against THIS file
    write_index(e)

    bundle.write_bytes(b"PK\x03\x04 and then some more bytes")   # touched outside the app
    back = load_experiment(str(folder))
    assert back.well("A1").has_spectra is None          # undetermined, NOT a trusted stale True


def test_a_missing_bundle_keeps_its_cached_fact(tmp_path):
    """2026-10-19 (Herb: "never drop entries"; missing files are reported, plate colours do not change).
    A bundle that is not on this PC — a partial copy, an unplugged drive — keeps the fact recorded for it,
    so an IMAGED well still paints imaged, and the fact survives the index rewrite every open makes.
    A bundle that is present but CHANGED is still undetermined
    (test_a_bundle_changed_underneath_invalidates_the_cached_fact)."""
    import json as _json
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    (folder / "wells" / "A1.zip").write_bytes(b"PK\x03\x04")
    h.has_spectra = False
    h.bundle_stamp = _store_mod._stamp(h.bundle_path)    # the fact was probed against this file
    write_index(e)
    probed = h.bundle_stamp
    (folder / "wells" / "A1.zip").unlink()              # bundle not on this PC
    back = load_experiment(str(folder))
    assert back.well("A1").has_spectra is False
    assert well_status(back.well("A1")) == "imaged", "the plate colour changed because a file is missing"
    write_index(sync_wells(back))
    entry = _json.loads((folder / "experiment.json").read_text(encoding="utf-8"))["wells"]["A1"]
    assert entry.get("has_spectra") is False and entry.get("stamp") == probed, entry


def test_a_missing_slide_keeps_its_entry_and_provenance(tmp_path):
    """An open rewrites the index. A slide whose file is not here used to be dropped by that rewrite, and
    with it the only record of where it was acquired; when the file came back it returned as
    ``{file, saved}`` alone."""
    import json as _json
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    cap = "cap_0123456789abcdef"
    (folder / "slides").mkdir()
    slide = folder / "slides" / f"{cap}.zip"
    slide.write_bytes(b"PK\x03\x04")
    e.slides[cap] = {"file": str(slide), "saved": "2026-09-22T10:00:00", "bf_name": "Full Slide.tif",
                     "bf_source": "E:/Keyence/Full Slide.tif", "fl_sources": {"0": "E:/Keyence/Blue.tif"},
                     "wells": ["A1", "A2"]}
    write_index(e)
    slide.unlink()
    back = sync_wells(load_experiment(str(folder)))
    write_index(back)
    entry = _json.loads((folder / "experiment.json").read_text(encoding="utf-8"))["slides"][cap]
    assert set(entry) == {"file", "saved", "bf_name", "bf_source", "fl_sources", "wells"}, entry
    assert entry["bf_source"] == "E:/Keyence/Full Slide.tif" and entry["wells"] == ["A1", "A2"]


def test_missing_files_lists_wells_slides_and_kept_images(tmp_path):
    from raman.session.experiment_store import missing_files
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A5")
    h.bundle_path = bundle_path_for(e, "A5")              # never written: not on this PC
    cap = "cap_0123456789abcdef"
    e.slides[cap] = {"file": str(folder / "slides" / f"{cap}.zip"), "bf_name": "Full Slide.tif"}
    e.captures[cap] = {"bf": "E:/Keyence/Full Slide.tif",
                       "copy": {"bf": {"path": f"captures/{cap}/bright_field-0123456789abcdef.tif",
                                       "sha256": "0" * 64, "size": 10}}}
    assert missing_files(e) == ["well A5 (wells/A5.zip)", "slide Full Slide.tif",
                                f"kept image of capture {cap}"]


def test_missing_files_is_empty_for_a_whole_experiment(tmp_path):
    from raman.session.experiment_store import missing_files
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    (folder / "wells" / "A1.zip").write_bytes(b"PK\x03\x04")
    e.ensure_well("B2")                                   # configured only: no file to miss
    assert missing_files(e) == []


# --- refusals -------------------------------------------------------------------------------------

def test_loading_a_folder_without_an_index_is_refused(tmp_path):
    (tmp_path / "not_an_experiment").mkdir()
    with pytest.raises(FileNotFoundError):
        load_experiment(str(tmp_path / "not_an_experiment"))


def test_loading_a_newer_schema_is_refused_rather_than_guessed(tmp_path):
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    write_index(e)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    raw["schema"] = SCHEMA_VERSION + 1
    (folder / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        load_experiment(str(folder))


def test_an_index_naming_a_non_plate_well_is_refused(tmp_path):
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    write_index(e)
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    raw["wells"]["Z9"] = {"metadata": {}, "source": {}}
    (folder / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_experiment(str(folder))


# --- canonical locations --------------------------------------------------------------------------

def test_bundle_and_view_paths_are_derived_from_the_well_id(tmp_path):
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    assert bundle_path_for(e, "B4") == str(tmp_path / "e.rexp" / "wells" / "B4.zip")
    assert view_path_for(e, "B4") == str(tmp_path / "e.rexp" / "views" / "B4.npz")


def test_write_index_is_atomic_enough_to_survive_a_reload(tmp_path):
    """Rewriting the index in place must never leave a half-written file where the previous good one
    was — the index is the only record of which well is which."""
    folder = tmp_path / "e.rexp"
    e = _exp_with_wells(folder)
    write_index(e)
    for _ in range(3):
        write_index(e)                                  # repeated rewrites stay loadable
    assert load_experiment(str(folder)).well("A3").source["bf"] == "/img/A3_BF.tif"


# --- determining whether a bundle actually holds spectra ------------------------------------------
#
# The plate's `acquired` rung must mean "has Raman", not "has a file". A well that has been opened and
# saved after segmentation has a bundle and no spectra; painting it green would tell the operator that
# a well they have not measured is done.

def _zip_with_manifest(path, manifest):
    import zipfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(str(path), "w") as z:
        z.writestr("manifest.json", json.dumps(manifest))
    return str(path)


def test_a_bundle_with_measured_cells_holds_spectra(tmp_path):
    from raman.session.experiment_store import bundle_has_spectra
    p = _zip_with_manifest(tmp_path / "A1.zip", {"measured_ids": [1, 2, 3]})
    assert bundle_has_spectra(p) is True


def test_a_segmented_but_unmeasured_bundle_does_not_hold_spectra(tmp_path):
    from raman.session.experiment_store import bundle_has_spectra
    p = _zip_with_manifest(tmp_path / "A3.zip",
                           {"measured_ids": [], "bands_collected": [], "band_results": None})
    assert bundle_has_spectra(p) is False


def test_collected_bands_also_count_as_spectra(tmp_path):
    from raman.session.experiment_store import bundle_has_spectra
    p = _zip_with_manifest(tmp_path / "A5.zip", {"measured_ids": [], "bands_collected": [2]})
    assert bundle_has_spectra(p) is True


def test_an_unreadable_bundle_reports_undetermined_not_false(tmp_path):
    """None and False are different claims. False would assert 'this well holds no Raman', which the
    store cannot know from a file it could not open."""
    from raman.session.experiment_store import bundle_has_spectra
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"not a zip at all")
    assert bundle_has_spectra(str(bad)) is None
    assert bundle_has_spectra(str(tmp_path / "absent.zip")) is None


# --- adopting bundles that appeared in the folder --------------------------------------------------

def test_sync_wells_adopts_a_bundle_saved_into_its_canonical_place(tmp_path):
    """Saving a well writes wells/<id>.zip through the ordinary session save; the index picks it up
    here rather than needing a hook into the save path."""
    from raman.session.experiment_store import sync_wells
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    e.ensure_well("A3").source = {"kind": "file", "bf": "/img/A3.tif"}
    assert e.well("A3").bundle_path is None
    _zip_with_manifest(folder / "wells" / "A3.zip", {"measured_ids": [4, 5]})

    sync_wells(e)
    assert e.well("A3").bundle_path == str(folder / "wells" / "A3.zip")
    assert e.well("A3").has_spectra is True
    assert well_status(e.well("A3")) == "acquired"


def test_sync_wells_marks_a_saved_but_unmeasured_well_imaged_not_acquired(tmp_path):
    from raman.session.experiment_store import sync_wells
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    e.ensure_well("A3").source = {"kind": "file", "bf": "/img/A3.tif"}
    _zip_with_manifest(folder / "wells" / "A3.zip", {"measured_ids": []})
    sync_wells(e)
    assert e.well("A3").has_spectra is False
    assert well_status(e.well("A3")) == "imaged", "a segmented, unmeasured well must not read acquired"


def test_sync_wells_reprobes_only_when_the_bundle_changed(tmp_path):
    """Probing opens the bundle, so a 24-well plate must not re-probe every well on every index
    write. An unchanged stamp keeps the cached answer."""
    from raman.session.experiment_store import sync_wells
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    bundle = folder / "wells" / "A3.zip"
    _zip_with_manifest(bundle, {"measured_ids": []})
    sync_wells(e)
    assert e.well("A3").has_spectra is False

    probes = []
    import raman.session.experiment_store as store
    real = store.bundle_has_spectra
    store.bundle_has_spectra = lambda p: (probes.append(p), real(p))[1]
    try:
        sync_wells(e)                                  # nothing changed → no re-probe
        assert probes == []
        _zip_with_manifest(bundle, {"measured_ids": [1]})   # measured since
        sync_wells(e)
        assert probes == [str(bundle)] and e.well("A3").has_spectra is True
    finally:
        store.bundle_has_spectra = real


def test_sync_wells_ignores_a_folder_with_no_saved_bundles(tmp_path):
    from raman.session.experiment_store import sync_wells
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.ensure_well("A3").source = {"kind": "file", "bf": "/img/A3.tif"}
    sync_wells(e)
    assert e.well("A3").bundle_path is None and well_status(e.well("A3")) == "imaged"


# --- opening a folder written before named well-groups were removed --------------------------------

def _warnings_from(fn):
    """Run ``fn`` and return the WARNING messages the store emitted.

    A handler on the logger itself, NOT ``caplog``. The application configures its own logging with
    ``propagate = False``, so caplog — which hangs off the true root — captures nothing here. Both of
    these tests were written with caplog first and BOTH passed; mutating the loader to warn
    unconditionally left the "stays quiet" test green, which is how the empty capture was found.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.experiment_store")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)

def _write_raw(folder, **extra):
    """Write an index by hand, so a key this build no longer emits can still be put on disk."""
    e = create_experiment(str(folder), name="Old plate")
    raw = json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))
    raw.update(extra)
    (folder / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    return e


def test_a_folder_saved_with_groups_still_opens(tmp_path):
    """The compatibility floor. An experiment written by the previous build must not fail to load
    because a key it carries no longer has a home."""
    _write_raw(tmp_path, groups={"Dosed": {"wells": ["A1"], "metadata": {"cell_type": "pHDF"}}})
    exp = load_experiment(str(tmp_path))
    assert exp.name == "Old plate"


def test_group_values_that_no_longer_apply_are_reported_on_load(tmp_path):
    """Those values USED to cascade to the group's member wells and now do not. Dropping them in
    silence would change what a well resolves to with nothing to point at, so loading says so.

    This is the on-disk path — apply_experiment_meta covers the in-memory one, but a real .rexp
    reaches the operator through here.
    """
    _write_raw(tmp_path, groups={"Dosed": {"wells": ["A1"], "metadata": {"cell_type": "pHDF"}}})
    said = _warnings_from(lambda: load_experiment(str(tmp_path)))
    assert "Dosed" in said and "group" in said.lower(), said


def test_an_empty_group_record_loads_without_comment(tmp_path):
    """The COMMON case — every folder the previous build wrote carries "groups", usually with nothing
    in it. Warning on that would cry wolf on every open and train the operator to ignore the real one."""
    _write_raw(tmp_path, groups={"Selection": {"wells": ["A1"], "metadata": {}}})
    said = _warnings_from(lambda: load_experiment(str(tmp_path)))
    assert "group" not in said.lower(), said


# --- the cross-well fluorescence gate ---------------------------------------------------------------
#
# The gate ("positive is above 5000 on corrected fluorescence") is plate-wide and it is the input to the
# percent-positive column an operator copies into a figure. Before 2026-07-28 it lived only in the Gate
# and Counts widgets, so reopening the experiment reset it and the figure could not be reproduced.
#
# Distinct values throughout, none of them the default, so a mutation that returns the default gate — or
# that crosses two of the three fields — cannot pass.

_A_GATE = {"threshold": 4321.5, "quantity": "fl_raw", "selected_only": True}


def test_the_gate_round_trips_through_the_folder(tmp_path):
    e = create_experiment(str(tmp_path / "e.rexp"), name="Dox #3")
    assert e.set_gate_settings(**_A_GATE) is True
    write_index(e)
    on_disk = json.loads((tmp_path / "e.rexp" / INDEX_NAME).read_text(encoding="utf-8"))
    assert on_disk["gate"] == _A_GATE                  # ...in the file itself, not just in memory
    assert load_experiment(str(tmp_path / "e.rexp")).gate_settings() == _A_GATE


def test_the_quantity_the_threshold_was_set_on_round_trips_with_it(tmp_path):
    """A threshold with no record of which readout it cut is not reproducible: corrected and raw
    fluorescence are different numbers, so 4321.5 on one is a different population from 4321.5 on the
    other."""
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.set_gate_settings(threshold=4321.5, quantity="fl_raw")
    write_index(e)
    back = load_experiment(str(tmp_path / "e.rexp"))
    assert back.gate_settings()["quantity"] == "fl_raw"
    assert back.gate_settings()["threshold"] == 4321.5


def test_a_gate_threshold_of_zero_round_trips_through_the_folder_as_zero(tmp_path):
    """The falsy-but-real value. ``if raw.get("gate"):`` on the way in, or ``if v:`` per field, turns a
    deliberate cut at zero back into the 1000 default with nothing to show for it."""
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.set_gate_settings(threshold=0.0)
    write_index(e)
    back = load_experiment(str(tmp_path / "e.rexp"))
    assert back.gate_settings()["threshold"] == 0.0
    assert back.gate_settings()["threshold"] != DEFAULT_GATE["threshold"]


def test_a_gate_of_all_falsy_values_round_trips_intact(tmp_path):
    """Every field at its falsy value at once — the shape where a whole-dict truthiness guard on the
    way out (``if gate:`` before writing) would still be true but a per-field one would drop all three."""
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.set_gate_settings(threshold=0.0, quantity="fl", selected_only=False)
    write_index(e)
    assert load_experiment(str(tmp_path / "e.rexp")).gate_settings() == {
        "threshold": 0.0, "quantity": "fl", "selected_only": False}


def test_an_index_written_before_the_gate_existed_loads_on_the_default(tmp_path):
    """The compatibility floor. A .rexp from the previous build has no "gate" key at all; it must open,
    and it must open on the gate the panel used to start on.

    A gate is APPLIED first so the key is really there to remove — otherwise this build writes no gate
    at all and the removal would be a no-op, which is a test that cannot fail on the thing it names.
    """
    e = create_experiment(str(tmp_path), name="Old plate")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")
    e.set_gate_settings(**_A_GATE)
    write_index(e)
    raw = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw.pop("gate") == _A_GATE                  # ...it was there, and now it is not
    (tmp_path / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")

    back = load_experiment(str(tmp_path))
    assert back.name == "Old plate"
    assert back.resolve_field("A1", "cell_type") == ("Huh7", "plate")   # the rest still loads
    assert back.gate_settings() == DEFAULT_GATE


def test_an_experiment_whose_gate_was_never_applied_writes_no_gate_at_all(tmp_path):
    """The file must not claim a method nobody used.

    The index is rewritten on every switch into Experiment mode. Writing the gate unconditionally put
    the shipped default into every one of those files, so an experiment whose Gate and Counts tab was
    never opened claimed "positive is above 1000 on corrected fluorescence" — and no reader could tell
    that from a threshold an operator chose. Absence is the honest record of "no gate was applied".
    """
    e = create_experiment(str(tmp_path), name="Ungated")
    e.set_field("A1", "cell_type", "Huh7", scope="plate")
    write_index(e)
    raw = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert "gate" not in raw, raw.get("gate")
    assert e.gate_is_set() is False
    # ...and it still OPENS on the default, so nothing downstream has to handle a missing gate.
    assert load_experiment(str(tmp_path)).gate_settings() == DEFAULT_GATE


def test_reopening_an_experiment_that_never_had_a_gate_does_not_give_it_one(tmp_path):
    """Absence has to survive the ROUND TRIP, not just the first write.

    The index is rewritten on every switch into Experiment mode. A load that turned "no gate" into
    "the default gate, applied" would put the fabricated claim straight back into the file the next
    time the operator opened the tab — the same defect, one lap later, and this time with an
    experiment that had been saved without one.
    """
    e = create_experiment(str(tmp_path), name="Ungated")
    write_index(e)
    back = load_experiment(str(tmp_path))
    assert back.gate_is_set() is False, "loading invented a gate that was never applied"
    write_index(back)
    raw = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert "gate" not in raw, raw.get("gate")


def test_reopening_an_experiment_that_HAD_a_gate_keeps_it(tmp_path):
    """The control for the test above: a stored gate is still a gate after a reload, and is written
    back out. Otherwise "no gate key" could pass by never writing one at all."""
    e = create_experiment(str(tmp_path), name="Gated")
    e.set_gate_settings(**_A_GATE)
    write_index(e)
    back = load_experiment(str(tmp_path))
    assert back.gate_is_set() is True
    write_index(back)
    assert json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))["gate"] == _A_GATE


def test_applying_a_gate_is_what_puts_it_in_the_file(tmp_path):
    """The control for the test above: absence is a state that ENDS. The same experiment, one gate
    applied, writes it — so "no gate key" cannot be passing because the writer dropped the key."""
    e = create_experiment(str(tmp_path), name="Ungated")
    write_index(e)
    assert "gate" not in json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert e.set_gate_settings(threshold=4321.5) is True
    write_index(e)
    on_disk = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert on_disk["gate"]["threshold"] == 4321.5, on_disk.get("gate")


def test_the_wells_a_narrowed_gate_counted_are_recorded_with_it(tmp_path):
    """"Selected wells only" makes the well set the third part of the gate, and nothing else in the
    file records it. Without it a restored ``selected_only`` names a filter whose operand is unknown,
    so the percent-positive column still cannot be reproduced from the file."""
    e = create_experiment(str(tmp_path), name="x")
    e.set_gate_settings(threshold=4321.5, quantity="fl_raw", selected_only=True,
                        wells=["A3", "B2"])
    write_index(e)
    on_disk = json.loads((tmp_path / INDEX_NAME).read_text(encoding="utf-8"))
    assert on_disk["gate"]["wells"] == ["A3", "B2"], on_disk["gate"]
    assert load_experiment(str(tmp_path)).gate_settings()["wells"] == ["A3", "B2"]


def test_an_unreadable_stored_gate_does_not_stop_the_experiment_opening(tmp_path):
    """A hand-edited or corrupted gate falls back per field rather than failing the open — losing
    access to 24 wells' data over one bad number would be the worse failure. (The warning that says so
    is pinned in test_experiment.py, where the logger it uses lives.)"""
    _write_raw(tmp_path, gate={"threshold": "five thousand", "quantity": "fl_raw"})
    back = load_experiment(str(tmp_path))
    assert back.gate_settings() == {"threshold": DEFAULT_GATE["threshold"],
                                    "quantity": "fl_raw",        # the readable field is still honoured
                                    "selected_only": False}


def test_a_saved_gate_survives_a_folder_that_moved(tmp_path):
    """The store's movability promise covers the gate too — the numbers behind a figure must not
    depend on where the folder is."""
    src = tmp_path / "here.rexp"
    e = create_experiment(str(src), name="x")
    e.set_gate_settings(**_A_GATE)
    write_index(e)
    dest = tmp_path / "moved.rexp"
    src.rename(dest)
    assert load_experiment(str(dest)).gate_settings() == _A_GATE


def test_a_captures_colour_map_round_trips_and_an_older_reader_still_finds_one_file(tmp_path):
    """Why the index schema did not move for per-colour captures: the colour map is ADDITIVE. This build
    round-trips it exactly, and a reader that ignores the unknown key (any earlier build) still resolves
    the legacy ``fl`` path to one real fluorescence file of the same capture."""
    from raman.session.well_source import resolve_source
    e = create_experiment(str(tmp_path / "e.rexp"), name="x")
    e.captures["cap_rgb"] = {"bf": "/img/slide_BF.tif", "fl": "/img/slide_Blue.tif",
                             "fl_channels": {"0": "/img/slide_Blue.tif",
                                             "1": "/img/slide_Green.tif",
                                             "2": "/img/slide_Red.tif"},
                             "um_per_px": None, "acquired_at": None}
    e.ensure_well("A1").source = {"kind": "crop", "capture": "cap_rgb", "roi": [0, 0, 50, 40]}
    write_index(e)
    raw = json.loads((tmp_path / "e.rexp" / INDEX_NAME).read_text(encoding="utf-8"))
    assert raw["schema"] == SCHEMA_VERSION
    back = load_experiment(str(tmp_path / "e.rexp"))
    assert back.captures["cap_rgb"]["fl_channels"] == e.captures["cap_rgb"]["fl_channels"]
    older = {"cap_rgb": {k: v for k, v in back.captures["cap_rgb"].items() if k != "fl_channels"}}
    legacy = resolve_source(back.well("A1").source, older)
    assert legacy.fl_path == "/img/slide_Blue.tif" and legacy.fl_channels == ()


# ---- recheck_before_cut: which named wells a slide cut may replace (2026-09-22) ------------------

def _bundle_with(path, manifest):
    import zipfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
    return str(path)


def _cut_manifest(capture):
    return {"created": "", "slide_cut": {"capture": capture}, "display": {"bf_visible": True},
            "bright_field": {"shared": {"capture": capture}}}


def _session_manifest(capture):
    return {"created": "2026-09-22T10:00:00", "display": {"measured_ids": [], "bands_collected": []},
            "bright_field": {"shared": {"capture": capture}}}


@pytest.mark.parametrize("source_cap, manifest, reason", [
    (None, None, None),                                      # nothing saved yet: cut it
    ("cap_this", "cut:cap_this", None),                      # still this slide's cut: cut it again
    ("cap_other", None, "different slide"),                  # another slide's well, no bundle
    (None, "cut:cap_other", "different slide"),              # another slide's cut bundle
    ("cap_this", "session:cap_this", "saved on its own"),    # opened and saved since the cut
    (None, "session:cap_this", "its own image"),             # a well with its own whole image
])
def test_recheck_before_cut_leaves_every_well_a_cut_would_take_work_from(
        tmp_path, source_cap, manifest, reason):
    e = create_experiment(str(tmp_path / "exp"), name="cut")
    h = e.ensure_well("B2")
    if source_cap:
        h.source = {"kind": "crop", "capture": source_cap, "roi": [0, 0, 4, 4]}
    if manifest:
        kind, cap = manifest.split(":")
        man = _cut_manifest(cap) if kind == "cut" else _session_manifest(cap)
        h.bundle_path = _bundle_with(tmp_path / "exp" / "wells" / "B2.zip", man)
    left = _store_mod.recheck_before_cut(e, ["B2"], "cap_this")
    if reason is None:
        assert left == {}, left
    else:
        assert reason in left["B2"], left
