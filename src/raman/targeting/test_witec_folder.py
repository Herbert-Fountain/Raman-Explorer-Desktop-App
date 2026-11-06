"""The For WITec folder: where it is, what each export supersedes, and the copy — nothing is ever deleted.

HERB, 2026-10-20: "I don't want the user to see the companion files, it will confuse them. We just want to give
them the coordinate file to give to the WITec." His decisions: a COPY of every coordinate file goes into
``<experiment>.rexp\\For WITec\\`` (one folder, files named by well); when a well is exported again, its older
coordinate files there move into ``For WITec\\Older`` — nothing is deleted; ``wells\\`` is left as it is.
"""
import datetime as _dt
import os

import pytest

from raman.targeting import witec_folder as wf

B = "A1_point_list"
NOW = _dt.datetime(2026, 10, 20, 15, 4, 5)


def _touch(folder, name, text="x"):
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


# --- where the folder is -----------------------------------------------------------------------------------

def test_a_list_held_by_another_program_is_reported_within_a_moment(monkeypatch):
    """A well save waits about 5 s for a reader to let go. A hand-off runs on the operator's click, and a list open in
    Excel will not let go, so it keeps its few tries over a fifth of a second."""
    calls = []

    def refuse(a, b):
        calls.append(a)
        raise PermissionError(32, "being used by another process", str(a))

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(PermissionError):
        wf.replace_retrying("a", "b")
    assert 1 < len(calls) <= 6


def test_folder_inside_an_experiment(tmp_path):
    exp = str(tmp_path / "E.rexp")
    got = wf.witec_folder_for(os.path.join(exp, "wells", "A1.zip"), experiment_of=lambda _p: exp)
    assert got == os.path.join(exp, wf.FOLDER_NAME)


def test_folder_for_a_standalone_session(tmp_path):
    sess = str(tmp_path / "sessions" / "S.zip")
    assert wf.witec_folder_for(sess, experiment_of=lambda _p: None) == \
        os.path.join(str(tmp_path / "sessions"), wf.FOLDER_NAME)


def test_folder_from_the_bright_field(tmp_path):
    bf = str(tmp_path / "raw" / "img.tif")
    assert wf.witec_folder_for(None, bf, experiment_of=lambda _p: None) == \
        os.path.join(str(tmp_path / "raw"), wf.FOLDER_NAME)


def test_no_folder_without_a_session_or_image():
    assert wf.witec_folder_for(None, None) is None and wf.witec_folder_for("", "") is None


def test_folder_with_an_ampersand(tmp_path):
    from raman.session import experiment_store
    exp = experiment_store.create_experiment(str(tmp_path / "Raman & Fluorescence" / "E.rexp"), name="E")
    got = wf.witec_folder_for(os.path.join(exp.folder, "wells", "A1.zip"))
    assert os.path.normcase(got) == os.path.normcase(os.path.join(exp.folder, "For WITec"))


# --- what is a slide ---------------------------------------------------------------------------------------

def test_a_one_well_image_with_its_circle_is_not_a_slide():
    assert wf.is_slide_session({"slide_regions": {"A1": {"x": 0}}}) is False
    assert wf.is_slide_session({}) is False


def test_what_is_a_slide(tmp_path):
    from raman.session import image_layout as _il
    assert wf.is_slide_session({"slide_regions": {"A1": {}, "B1": {}}}) is True
    st = {}
    _il.record_answer(st, _il.SLIDE)
    assert wf.is_slide_session(st) is True
    assert wf.is_slide_session({"session_path": str(tmp_path / "E.rexp" / "slides" / "cap_0123.zip")}) is True
    assert wf.is_slide_session({"session_path": str(tmp_path / "E.rexp" / "wells" / "A1.zip")}) is False


# --- what a file is ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, base, want", [
    ("A1_point_list.csv", B, ("all", None)),
    ("A1_point_list_A2.csv", B, ("all", None)),
    ("A1_point_list_band_00_z-0.3.csv", B, ("band", 0)),
    ("A1_point_list_band_123_z+104.7.csv", B, ("band", 123)),
    ("A1_point_list_sensor_grid_z+2.50.csv", B, ("sensor", None)),
    ("A1_point_list_remaining.csv", B, ("remaining", None)),
    ("A1_point_list_band_00_z-0.3_remaining.csv", B, ("remaining", 0)),
    ("a1_point_list.CSV", B, ("all", None)),                # Windows ignores case
    ("A1_point_list.points.csv", B, None),
    ("A10_point_list.csv", B, None),
    ("A1_point_list - Copy.csv", B, None),
    ("A5 fork_point_list.csv", "A5_point_list", None),
    ("A1_point_list.manifest.json", B, None),
])
def test_classify_table(name, base, want):
    assert wf.classify(name, base) == want


# --- what each export supersedes ---------------------------------------------------------------------------

_EXISTING = [
    "A1_point_list.csv", "A1_point_list_band_00_z-0.3.csv", "A1_point_list_band_04_z+0.9.csv",
    "A1_point_list_remaining.csv", "A1_point_list_band_00_z-0.3_remaining.csv",
    "A1_point_list_band_04_z+0.9_remaining.csv", "A1_point_list_sensor_grid_z+2.50.csv", "B1_point_list.csv",
    "A1_point_list - Copy.csv",
]


@pytest.mark.parametrize("label, kw, new, want", [
    ("all cells retires every cell list of the well",
     dict(kind="all"), ["A1_point_list.csv"],
     {"A1_point_list.csv", "A1_point_list_band_00_z-0.3.csv", "A1_point_list_band_04_z+0.9.csv",
      "A1_point_list_remaining.csv", "A1_point_list_band_00_z-0.3_remaining.csv",
      "A1_point_list_band_04_z+0.9_remaining.csv"}),
    ("a band retires its own band, the all-cells lists, and bands the live plan no longer has",
     dict(kind="band", band_idx=4, live_band_z={0: "-0.3", 4: "+1.2"}), ["A1_point_list_band_04_z+1.2.csv"],
     {"A1_point_list.csv", "A1_point_list_remaining.csv", "A1_point_list_band_04_z+0.9.csv",
      "A1_point_list_band_04_z+0.9_remaining.csv"}),
    ("a renumbered plan retires every band file whose set-Z no longer matches",
     dict(kind="band", band_idx=4, live_band_z={0: "+0.1", 4: "+1.2"}), ["A1_point_list_band_04_z+1.2.csv"],
     {"A1_point_list.csv", "A1_point_list_remaining.csv", "A1_point_list_band_04_z+0.9.csv",
      "A1_point_list_band_04_z+0.9_remaining.csv", "A1_point_list_band_00_z-0.3.csv",
      "A1_point_list_band_00_z-0.3_remaining.csv"}),
    ("a remaining list from band 0 retires only what band 0's round wrote",
     dict(kind="remaining", band_idx=0), ["A1_point_list_band_00_z-0.3_remaining.csv"],
     {"A1_point_list.csv", "A1_point_list_remaining.csv", "A1_point_list_band_00_z-0.3.csv",
      "A1_point_list_band_00_z-0.3_remaining.csv"}),
    ("a remaining list of the all-cells run retires every cell list of the well",
     dict(kind="remaining"), ["A1_point_list_remaining.csv"],
     {"A1_point_list.csv", "A1_point_list_band_00_z-0.3.csv", "A1_point_list_band_04_z+0.9.csv",
      "A1_point_list_remaining.csv", "A1_point_list_band_00_z-0.3_remaining.csv",
      "A1_point_list_band_04_z+0.9_remaining.csv"}),
    ("a sensor grid retires only grids",
     dict(kind="sensor"), ["A1_point_list_sensor_grid_z+3.00.csv"], {"A1_point_list_sensor_grid_z+2.50.csv"}),
    ("a slide retires only the same name",
     dict(kind="all", slide=True), ["A1_point_list.csv"], {"A1_point_list.csv"}),
])
def test_superseded_table(label, kw, new, want):
    got = set(wf.superseded(_EXISTING, new, base=B, **kw))
    assert got == want, label


def test_band_files_matching_the_live_plan_are_kept():
    """Review Focus 4: a reopened round has lost bands_exported, but its plan is unchanged — exporting band 4
    must keep band 0's file, whose set-Z still matches."""
    got = wf.superseded(["A1_point_list_band_00_z-0.3.csv"], ["A1_point_list_band_04_z+1.2.csv"],
                        kind="band", base=B, band_idx=4, live_band_z={0: "-0.3", 4: "+1.2"})
    assert got == []
    got = wf.superseded(["A1_point_list_band_00_z-0.3.csv"], ["A1_point_list_band_04_z+1.2.csv"],
                        kind="band", base=B, band_idx=4, live_band_z={0: "+0.1", 4: "+1.2"})
    assert got == ["A1_point_list_band_00_z-0.3.csv"]


# --- the names files get in Older --------------------------------------------------------------------------

def test_older_names_keep_the_name_when_free_and_never_collide():
    assert wf.older_name("A1_point_list.csv", [], NOW) == "A1_point_list.csv"
    first = wf.older_name("A1_point_list.csv", ["a1_point_list.csv"], NOW)
    assert first == "A1_point_list 2026-10-20 150405.csv" and ":" not in first
    second = wf.older_name("A1_point_list.csv", ["A1_point_list.csv", first], NOW)
    assert second == "A1_point_list 2026-10-20 150405 (2).csv"


# --- the copy ------------------------------------------------------------------------------------------------

def test_copy_is_byte_identical_and_retires_before_copying(tmp_path):
    wells, folder = str(tmp_path / "wells"), str(tmp_path / "For WITec")
    src = _touch(wells, "A1_point_list.csv", "c1_p0,1.0,2.0\n")
    old = _touch(folder, "A1_point_list.csv", "old\n")
    band = _touch(folder, "A1_point_list_band_00_z-0.3.csv", "band\n")
    h = wf.copy_for_witec([src], folder, kind="all", base=B, now=NOW)
    assert h.copied == [os.path.join(folder, "A1_point_list.csv")]
    assert open(h.copied[0], "rb").read() == open(src, "rb").read()
    older = os.path.join(folder, wf.OLDER_NAME)
    assert sorted(os.listdir(older)) == ["A1_point_list.csv", "A1_point_list_band_00_z-0.3.csv"]
    assert open(os.path.join(older, "A1_point_list.csv"), encoding="utf-8").read() == "old\n"
    assert not os.path.exists(band) and h.stuck == []
    assert {os.path.basename(s) for s, _d in h.moved} == {"A1_point_list.csv", "A1_point_list_band_00_z-0.3.csv"}


def test_a_locked_same_name_copies_nothing(tmp_path, monkeypatch):
    wells, folder = str(tmp_path / "wells"), str(tmp_path / "For WITec")
    src = _touch(wells, "A1_point_list.csv", "new\n")
    _touch(folder, "A1_point_list.csv", "old\n")
    real = os.rename

    def _locked(a, b):
        if os.path.basename(a) == "A1_point_list.csv":
            raise PermissionError(13, "The process cannot access the file", a)
        return real(a, b)
    monkeypatch.setattr(wf.os, "rename", _locked)
    with pytest.raises(OSError):
        wf.copy_for_witec([src], folder, kind="all", base=B, now=NOW)
    assert open(os.path.join(folder, "A1_point_list.csv"), encoding="utf-8").read() == "old\n"


def test_a_locked_other_file_is_named_and_the_new_file_lands(tmp_path, monkeypatch):
    wells, folder = str(tmp_path / "wells"), str(tmp_path / "For WITec")
    src = _touch(wells, "A1_point_list.csv", "new\n")
    _touch(folder, "A1_point_list_band_00_z-0.3.csv", "band\n")
    real = os.rename

    def _locked(a, b):
        if "band_00" in os.path.basename(a):
            raise PermissionError(13, "The process cannot access the file", a)
        return real(a, b)
    monkeypatch.setattr(wf.os, "rename", _locked)
    h = wf.copy_for_witec([src], folder, kind="all", base=B, now=NOW)
    assert h.stuck == ["A1_point_list_band_00_z-0.3.csv"]
    assert open(os.path.join(folder, "A1_point_list.csv"), encoding="utf-8").read() == "new\n"


def test_retire_for_moves_but_copies_nothing(tmp_path):
    folder = str(tmp_path / "For WITec")
    _touch(folder, "A1_point_list.csv")
    h = wf.retire_for(folder, "A1_point_list_remaining.csv", kind="remaining", base=B, now=NOW)
    assert h.copied == [] and [os.path.basename(s) for s, _d in h.moved] == ["A1_point_list.csv"]
    assert os.listdir(folder) == [wf.OLDER_NAME]


def test_the_module_never_names_the_point_list_writer():
    """The crop-frame tripwire counts any function whose source mentions the writer as a coordinate writer."""
    import inspect
    assert "write_point_list" + "_csv" not in inspect.getsource(wf)


# --- the reveal: opens the folder with the new file selected, never under test ------------------------------

def test_the_select_command_quotes_the_path(tmp_path, monkeypatch):
    import subprocess
    import sys
    from raman.targeting import targeting_common as tc
    p = _touch(str(tmp_path / "Raman & Fluorescence" / "E.rexp" / "For WITec"), "A1_point_list.csv")
    seen = []
    monkeypatch.setattr(tc, "REVEAL_DISABLED", False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, *a, **k: seen.append(cmd))
    assert tc.reveal_in_file_manager(p) == os.path.dirname(os.path.abspath(p))
    assert seen == [f'explorer /select,"{os.path.normpath(os.path.abspath(p))}"']


def test_disabled_reveal_runs_nothing(tmp_path, monkeypatch):
    import subprocess
    from raman.targeting import targeting_common as tc
    p = _touch(str(tmp_path), "A1_point_list.csv")
    seen = []
    monkeypatch.setattr(tc, "REVEAL_DISABLED", True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: seen.append(a))
    monkeypatch.setattr(os, "startfile", lambda *a, **k: seen.append(a), raising=False)
    assert tc.reveal_in_file_manager(p) is None and seen == []


def test_the_suite_runs_with_reveals_disabled():
    from raman.targeting import targeting_common as tc
    assert tc.REVEAL_DISABLED is True


def test_explore_reveals_through_the_switch(tmp_path, monkeypatch):
    from raman.app.explore_window import ExploreWindow
    from raman.targeting import targeting_common as tc
    seen = []
    monkeypatch.setattr(tc, "reveal_in_file_manager", lambda p: (seen.append(p), "folder")[1])
    assert ExploreWindow._reveal_path(object(), str(tmp_path / "x.csv")) == "folder"
    assert seen == [str(tmp_path / "x.csv")]


def test_a_grids_remaining_list_is_a_grid():
    """A sensor grid's remaining list (final review M3) is classified with the grids: a later grid supersedes it,
    a cell export never does."""
    base = "A1_point_list"
    assert wf.classify("A1_point_list_sensor_grid_z+2.50_remaining.csv", base) == ("sensor", None)
    names = ["A1_point_list_sensor_grid_z+2.50_remaining.csv", "A1_point_list.csv"]
    assert wf.superseded(names, ["A1_point_list_sensor_grid_z+1.00.csv"], kind="sensor", base=base) == [names[0]]
    assert wf.superseded(names, ["A1_point_list.csv"], kind="all", base=base) == ["A1_point_list.csv"]


def test_a_locked_second_old_copy_moves_nothing(tmp_path, monkeypatch):
    """A multi-file export (focal tiles, gate groups): when the SECOND same-named old copy cannot be moved, the
    first is put back — the hand-off is all or nothing, so For WITec never loses a file the message does not
    name (second verification round, 2026-10-20)."""
    folder = tmp_path / "For WITec"
    folder.mkdir()
    for n in ("A1_point_list_tile_c00.csv", "A1_point_list_tile_c01.csv"):
        (folder / n).write_text("old\n")
    src = tmp_path / "wells"
    src.mkdir()
    paths = []
    for n in ("A1_point_list_tile_c00.csv", "A1_point_list_tile_c01.csv"):
        (src / n).write_text("new\n")
        paths.append(str(src / n))
    real = os.rename

    def _rename(a, b):
        if os.path.basename(str(a)) == "A1_point_list_tile_c01.csv" and "Older" in str(b):
            raise PermissionError(13, "in use", str(a))
        return real(a, b)
    monkeypatch.setattr(os, "rename", _rename)
    with pytest.raises(OSError):
        wf.copy_for_witec(paths, str(folder), kind="all", base="A1_point_list", now=_dt.datetime(2026, 10, 20))
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["A1_point_list_tile_c00.csv",
                                                                       "A1_point_list_tile_c01.csv"]
    assert (folder / "A1_point_list_tile_c00.csv").read_text() == "old\n"
    assert not list((folder / "Older").glob("*")) if (folder / "Older").exists() else True


def test_a_copy_that_fails_part_way_says_which_copies_landed(tmp_path, monkeypatch):
    """A full disk on the second copy: the error names the copies already made, so the caller never calls a NEW
    copy "the previous export" (second verification round, 2026-10-20)."""
    import shutil
    folder = tmp_path / "For WITec"
    src = tmp_path / "wells"
    src.mkdir()
    paths = []
    for n in ("A1_point_list_tile_c00.csv", "A1_point_list_tile_c01.csv"):
        (src / n).write_text("new\n")
        paths.append(str(src / n))
    real = shutil.copyfile

    def _copy(a, b):
        if os.path.basename(str(a)) == "A1_point_list_tile_c01.csv":
            raise OSError(28, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(shutil, "copyfile", _copy)
    with pytest.raises(wf.HandoffCopyError) as err:
        wf.copy_for_witec(paths, str(folder), kind="all", base="A1_point_list", now=_dt.datetime(2026, 10, 20))
    assert [os.path.basename(c) for c in err.value.copied] == ["A1_point_list_tile_c00.csv"]


def test_a_copy_that_fails_part_way_leaves_no_partial_file_under_a_coordinate_name(tmp_path, monkeypatch):
    """The disk fills while the second copy is being written: no truncated file may carry its name in For WITec,
    and the error says what moved into Older (third verification round, 2026-10-20)."""
    import shutil
    folder = tmp_path / "For WITec"
    folder.mkdir()
    (folder / "A1_point_list_tile_c01.csv").write_text("old\n")
    src = tmp_path / "wells"
    src.mkdir()
    paths = []
    for n in ("A1_point_list_tile_c00.csv", "A1_point_list_tile_c01.csv"):
        (src / n).write_text("new\n")
        paths.append(str(src / n))
    real = shutil.copyfile

    def _copy(a, b):
        if os.path.basename(str(a)) == "A1_point_list_tile_c01.csv":
            with open(b, "w") as f:
                f.write("ne")
            raise OSError(28, "No space left on device")
        return real(a, b)
    monkeypatch.setattr(shutil, "copyfile", _copy)
    with pytest.raises(wf.HandoffCopyError) as err:
        wf.copy_for_witec(paths, str(folder), kind="all", base="A1_point_list", now=_dt.datetime(2026, 10, 20))
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["A1_point_list_tile_c00.csv"]
    assert [os.path.basename(s) for s, _d in err.value.moved] == ["A1_point_list_tile_c01.csv"]


# --- the same rules on every operating system (CI, 2026-10-22) ------------------------------------------------
#
# The fast suite failed on GitHub's Linux runners and passed on Windows: names were compared through
# os.path.normcase, which folds case on Windows only. The For WITec folder is read by Windows, where
# "a1_point_list.CSV" and "A1_point_list.csv" are one file, so the rules fold case themselves, everywhere.

@pytest.mark.parametrize("name, want", [("a1_point_list.CSV", ("all", None)),
                                        ("A1_POINT_LIST_band_00_z-0.3.csv", ("band", 0))])
def test_the_rules_ignore_case_where_the_os_does_not(monkeypatch, name, want):
    import posixpath
    monkeypatch.setattr(os.path, "normcase", posixpath.normcase)     # what Linux and macOS do
    assert wf.classify(name, B) == want


def test_a_name_differing_only_in_case_collides_where_the_os_does_not(monkeypatch):
    import posixpath
    monkeypatch.setattr(os.path, "normcase", posixpath.normcase)
    assert wf.older_name("A1_point_list.csv", ["a1_point_list.csv"], NOW) == "A1_point_list 2026-10-20 150405.csv"
