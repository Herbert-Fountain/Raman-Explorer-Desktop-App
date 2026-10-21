"""Which exported coordinate file a returned WITec result answers (spec §4.1; final review 2026-10-20).

The app cannot see which file WITec ran. It records, at export time, every coordinate file it writes — its kind
(all cells, one focal band, a remaining list of either, a sensor grid), its band and set-Z, and its cells — and a
result is matched against that record:

* a file whose cells are EXACTLY the result's answers it (a complete run) — whatever order the exports came in;
* otherwise the files that CONTAIN the result (a partial run);
* when the candidates are of different kinds the result is ambiguous: it is read as measured at one focus (no band
  is marked complete — the harm the spec exists to prevent) and the files are named;
* no candidate, or an empty cell set: today's behaviour (``kind`` None).
"""
from raman.targeting import export_record as er


def _log(*entries):
    out = []
    for e in entries:
        out = er.appended(out, [e])
    return out


ALL = er.entry("A1_point_list.csv", er.ALL, range(1, 9))
B0 = er.entry("A1_point_list_band_00_z+0.4.csv", er.BAND, [1, 2, 3, 4, 5], band=0, set_z=0.37)
B1 = er.entry("A1_point_list_band_01_z+0.9.csv", er.BAND, [6, 7, 8], band=1, set_z=0.87)


def test_an_entry_is_json_native_and_sorted():
    e = er.entry("x.csv", er.BAND, {3, 1, 2}, band=4, set_z=3.25)
    assert e == {"file": "x.csv", "kind": "band", "band": 4, "set_z": 3.25, "cells": [1, 2, 3]}
    assert er.entry("y.csv", er.ALL, [2]) == {"file": "y.csv", "kind": "all", "band": None, "set_z": None,
                                              "cells": [2]}


def test_the_record_is_append_only_and_an_identical_entry_moves_to_the_end():
    log = _log(ALL, B0, ALL)
    assert log == [B0, ALL]
    again = er.entry("A1_point_list.csv", er.ALL, range(1, 8))          # same name, other cells: kept apart
    assert _log(ALL, B0, again) == [ALL, B0, again]


def test_a_complete_run_answers_its_own_file_in_either_order():
    for log in (_log(ALL, B1), _log(B1, ALL)):
        a = er.answered_by(log, range(1, 9))
        assert a.kind == er.ALL and a.entry == ALL and a.exact
        b = er.answered_by(log, [6, 7, 8])
        assert b.kind == er.BAND and b.entry == B1 and b.exact


def test_an_earlier_version_of_a_same_named_file_still_answers_its_run():
    later = er.entry("A1_point_list.csv", er.ALL, range(1, 8))          # cell 8 excluded, re-exported
    a = er.answered_by(_log(ALL, B0, later), range(1, 9))
    assert a.kind == er.ALL and a.entry == ALL


def test_a_partial_run_inside_files_of_one_kind_answers_the_smallest_latest():
    a = er.answered_by(_log(ALL), [1, 2, 3])
    assert a.kind == er.ALL and not a.exact
    wider = er.entry("A1_point_list_band_00_z+0.4_tile.csv", er.BAND, [1, 2, 3, 4, 5, 6], band=0, set_z=0.37)
    b = er.answered_by(_log(wider, B0), [1, 2])
    assert b.kind == er.BAND and b.entry == B0
    old_b0 = er.entry("A1_point_list_band_00_z+0.3.csv", er.BAND, [1, 2, 3, 4, 5, 6], band=0, set_z=0.3)
    c = er.answered_by(_log(old_b0, B0), [1, 2])                         # two plans' band 0: focus not known
    assert c.kind == er.BAND and c.entry == dict(B0, set_z=None)


def test_candidates_of_different_kinds_are_ambiguous_and_named():
    a = er.answered_by(_log(ALL, B0), [1, 2, 3])                          # partial: inside ALL and band 0
    assert a.kind == er.AMBIGUOUS and a.entry is None
    assert er.file_names(a.candidates) == ["A1_point_list.csv", "A1_point_list_band_00_z+0.4.csv"]
    one_band = er.entry("A1_point_list_band_00_z+0.6.csv", er.BAND, range(1, 9), band=0, set_z=0.6)
    tie = er.answered_by(_log(ALL, one_band), range(1, 9))                # one-band well: identical cells
    assert tie.kind == er.AMBIGUOUS and tie.exact


def test_nothing_recorded_or_nothing_returned_answers_nothing():
    assert er.answered_by([], [1]).kind is None
    assert er.answered_by(None, [1]).kind is None
    assert er.answered_by(_log(B1), [1, 2]).kind is None                   # no file holds these cells
    assert er.answered_by(_log(ALL, B0), []).kind is None                  # a blanks-only result


def test_an_older_session_is_seeded_from_its_collection_z():
    """Sessions saved before the record have their band exports' Z (written at export by the old build): one
    band entry per distinct Z, oldest of all, so a band result still answers its band."""
    seeded = er.seeded({"1": 0.37, "2": 0.37, "6": 0.87, "x": "junk"})
    assert seeded == [er.entry(None, er.BAND, [1, 2], set_z=0.37), er.entry(None, er.BAND, [6], set_z=0.87)]
    assert er.seeded(None) == [] and er.seeded({}) == []
    log = er.appended(seeded, [ALL])
    assert er.answered_by(log, [1, 2]).kind == er.BAND


def test_restored_reads_the_record_else_seeds_it():
    disp = {"exported_cell_files": [dict(B0, cells=["1", "2"])], "cell_collect_z": {"9": 1.0}}
    assert er.restored(disp) == [dict(B0, cells=[1, 2])]
    assert er.restored({"cell_collect_z": {"9": 1.0}}) == [er.entry(None, er.BAND, [9], set_z=1.0)]
    assert er.restored({}) == []
    assert er.restored({"exported_cell_files": "junk"}) == []


def test_a_saved_collection_z_is_read_safely():
    """Restored with the record, unconditionally — so a malformed value is skipped, never raised."""
    assert er.collect_z({"1": 0.37, 2: "1.5", "x": 1.0, "3": "junk", "4": None}) == {1: 0.37, 2: 1.5}
    assert er.collect_z(None) == {} and er.collect_z("junk") == {}


# --- second verification round (2026-10-20) -----------------------------------------------------------------------

def test_band_files_that_disagree_on_set_z_give_no_focus():
    """Two band files with the same cells at different set-Z (a re-plan, then the band re-exported): the band is
    still known, its focus is not — a guessed Z would feed the focal-band covariate a focus nobody measured at."""
    newer = er.entry("A1_point_list_band_00_z+0.7.csv", er.BAND, range(1, 6), band=0, set_z=0.67)
    a = er.answered_by(_log(B0, newer), range(1, 6))
    assert a.kind == er.BAND and a.entry["set_z"] is None and a.entry["band"] == 0
    assert er.answered_by(_log(B0, newer), [1, 2]).entry["set_z"] is None
    assert er.answered_by(_log(B0), [1, 2]).entry["set_z"] == 0.37         # control: one focus known


def test_a_session_saved_by_the_first_build_keeps_its_all_cells_record():
    """The first build (77d2f8d) saved a per-cell scope instead of the record: its all-cells cells are seeded as
    one all-cells file, so its all-cells result still reads one focus after the upgrade."""
    disp = {"cells_export_scope": {"1": "all", "2": "all", "6": "band"}, "cell_collect_z": {"6": 0.87}}
    log = er.restored(disp)
    assert er.entry(None, er.ALL, [1, 2]) in log and er.entry(None, er.BAND, [6], set_z=0.87) in log
    assert er.answered_by(log, [1, 2]).kind == er.ALL


def test_malformed_saved_values_never_raise():
    assert er.seeded("junk") == [] and er.seeded([[1, 0.3]]) == []
    assert er.restored({"exported_cell_files": [{"kind": "all", "cells": [1e999]}, {"kind": "band", "band": 1e999,
                                                                                   "cells": [1]}]}) == []
    assert er.restored({"cell_collect_z": [[1, 0.3]]}) == []
    assert er.id_set(["1", 2, "x", None, 1e999, 3.0]) == {1, 2, 3}
    assert er.id_set("junk") == set() and er.id_set(None) == set()


def test_a_re_export_whose_set_z_text_is_unchanged_keeps_its_focus():
    """A re-plan that moves set-Z by less than the 0.1 µm in the file's name, then the band re-exported under the
    same name: the latest focus stands (the ordinary round's reading) — only a real difference gives no Z."""
    a = er.entry("A1_point_list_band_00_z+0.4.csv", er.BAND, range(1, 6), band=0, set_z=0.37)
    b = er.entry("A1_point_list_band_00_z+0.4.csv", er.BAND, range(1, 6), band=0, set_z=0.39)
    assert er.answered_by(_log(a, b), range(1, 6)).entry["set_z"] == 0.39


def test_sensor_grids_that_disagree_on_set_z_give_no_focus():
    """Two grids of the same cells at different set-Z (a Z-series): a result both could have produced has no one
    known focus (fourth verification round, 2026-10-20). Grids carry 0.01 µm in their names."""
    fine = er.entry("A1_point_list_sensor_grid_z+2.50.csv", er.SENSOR, [1, 2, 6], set_z=2.5)
    coarse = er.entry("A1_point_list_sensor_grid_z+4.00.csv", er.SENSOR, [1, 2, 6], set_z=4.0)
    assert er.answered_by(_log(fine, coarse), [1, 2, 6]).entry["set_z"] is None
    assert er.answered_by(_log(fine), [1, 2, 6]).entry["set_z"] == 2.5
