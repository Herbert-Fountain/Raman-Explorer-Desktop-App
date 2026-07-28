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

from raman.session.experiment import WellHandle, well_status
from raman.session.experiment_store import (
    INDEX_NAME,
    SCHEMA_VERSION,
    bundle_path_for,
    create_experiment,
    load_experiment,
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
    write_index(e)

    bundle.write_bytes(b"PK\x03\x04 and then some more bytes")   # touched outside the app
    back = load_experiment(str(folder))
    assert back.well("A1").has_spectra is None          # undetermined, NOT a trusted stale True


def test_a_missing_bundle_also_invalidates_the_cached_fact(tmp_path):
    folder = tmp_path / "e.rexp"
    e = create_experiment(str(folder), name="x")
    h = e.ensure_well("A1")
    h.bundle_path = bundle_path_for(e, "A1")
    (folder / "wells" / "A1.zip").write_bytes(b"PK\x03\x04")
    h.has_spectra = False
    write_index(e)
    (folder / "wells" / "A1.zip").unlink()              # bundle deleted behind the app's back
    back = load_experiment(str(folder))
    assert back.well("A1").has_spectra is None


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
