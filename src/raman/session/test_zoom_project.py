"""Tests for zoom_project — a figure on disk: the project file, an old project's upgrade, the recovery copies.

What is expected follows from the design's sections 7.9 and 7.11 and from the tool. The version 1 example is Herb's own
project file, its numbers read off the file by eye, and its drawing list is held to ``zoom_geometry`` reading the old
state directly, the port that the goldens hold to the tool. Files are made here, with only their size and time
mattering, so a file on E: is never read. Every recovery copy goes where ``RAMAN_ZOOM_RECOVERY_DIR`` says, which
src/conftest.py points away from Herb's folder.
"""
import itertools
import json
import ntpath
import os
import random
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from PIL import Image

from raman.app import gui_env
from raman.core import provenance, zoom_recovery_env
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_project as zp
from raman.session.test_zoom_caption import PIXELS, write_with_record
from raman.session.test_zoom_model import (DIC_ID, HOECHST_ID, HOECHST_KEY, channel, dic, hoechst, ok_result, place,
                                           refused_f1)
from raman.session.zoom_caption import record
from raman.session.zoom_model import (Refused, contrast_groups, export_refusal, figure_status, new_figure, set_table,
                                      table_kinds)
from raman.session.zoom_project import (RECOVERY_ENV, load_project, needs_save_as, prune_recovery, recovery_candidates,
                                        save_project, upgrade_v1, write_recovery)

EXAMPLE = Path(zp.__file__).parent / "testdata" / "zoom_v1_example.json"

GRAY_KEY = f"{zc.ROLE_GRAY}:uint16"
HARD_FOLDER = "a b & c β"
HARD_NAME = "β-Actin & Live"
FORMATS = ("tiff", "png", "svg")


@pytest.fixture(autouse=True)
def _no_stamps_per_record(monkeypatch):
    """git and the library versions take 0.1 s and 20 ms a call, and test_provenance holds what they return."""
    monkeypatch.setattr(provenance, "git_commit_stamp", lambda: "abc1234")
    monkeypatch.setattr(provenance, "versions", dict)


@pytest.fixture
def save(tmp_path):
    def saving(S):
        path = tmp_path / "a.zoomfigure.json"
        save_project(S, path)
        return path
    return saving


def load_project_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def shared_range(S, i):
    """The range the ``i``-th well's first channel draws with."""
    contrast = zm.resolved_contrast(S, S["wells"][i]["channels"][0])
    return contrast["min"][0], contrast["max"][0]


def typed_um_per_px(S, i):
    """The ``i``-th well's pixel size, which has to be a typed one."""
    scale = S["wells"][i]["scale"]
    assert scale["state"] == zm.SCALE_TYPED
    return scale["um_per_px"]


def raise_permission_error(*_args, **_kw):
    raise PermissionError(13, "Access is denied")


def changed():
    return set_table(new_figure(), zoom_level=1)


def v1_doc():
    with open(EXAMPLE, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def v1_unshared():
    doc = v1_doc()
    doc["state"]["sameContrast"] = False
    return doc


def on_disk(folder, placed):
    """``placed`` as a real file in ``folder``, with the identity a pass would have taken."""
    path = Path(folder) / ntpath.basename(placed.path)
    path.write_bytes(b"not a picture")
    st = path.stat()
    return replace(placed, path=str(path), size=st.st_size, mtime_ns=st.st_mtime_ns)


def pair_on_disk(S, folder, label="B1", **stain):
    files = [on_disk(folder, dic(label)), on_disk(folder, hoechst(label, **stain))]
    return place(S, files, {(f"stain-{label}", f"dic-{label}"): ok_result()})


@pytest.fixture
def folder(tmp_path):
    hard = tmp_path / HARD_FOLDER
    hard.mkdir()
    return hard


@pytest.fixture
def b1(folder):
    """B1's DIC and Hoechst as real files, and a project beside them that names both."""
    S = pair_on_disk(new_figure(), folder)
    path = folder / "a.zoomfigure.json"
    save_project(S, path)
    return SimpleNamespace(S=S, path=path, stain=Path(channel(S, HOECHST_ID)["file"]["path"]))


# --- the plan's tests ------------------------------------------------------------------------------------

def test_html_refuses_version_2(save):
    assert load_project_json(save(new_figure()))["app"] != "ZoomFigure"


def test_v1_example_upgrades_with_its_shared_contrast():
    S, notes = upgrade_v1(json.load(open(EXAMPLE)))
    assert [w["label"] for w in S["wells"]] == ["A2", "B2", "C2"]
    assert shared_range(S, 0) == (1889, 56987)
    assert typed_um_per_px(S, 0) == 0.5895 and any("Old Project" in n for n in notes)


def test_v1_same_contrast_false_stays_unshared(v1_unshared):
    S, _ = upgrade_v1(v1_unshared)
    assert len(contrast_groups(S)) == len(S["wells"])


def test_v1_goes_to_save_as():
    S, _ = upgrade_v1(json.load(open(EXAMPLE)))
    assert needs_save_as(S)


def test_recovery_never_deleted_by_a_clean_close(tmp_path, monkeypatch):
    monkeypatch.setenv(RECOVERY_ENV, str(tmp_path))
    write_recovery(new_figure()); prune_recovery()
    assert len(recovery_candidates()) == 1


def test_save_is_atomic_on_a_failed_replace(tmp_path, monkeypatch):
    p = tmp_path / "a.zoomfigure.json"; save_project(new_figure(), p); before = p.read_bytes()
    monkeypatch.setattr(os, "replace", raise_permission_error)
    with pytest.raises(PermissionError):
        save_project(changed(), p)
    assert p.read_bytes() == before
    assert [f.name for f in tmp_path.iterdir()] == [p.name]       # And the refused temp file is gone.


# --- the project file ------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["a.zoomfigure.json", "P5 & B1_project.json"])
def test_a_figure_comes_back_whole_from_a_hard_path(folder, name):
    S = pair_on_disk(new_figure(), folder, name=HARD_NAME)
    path = folder / name
    save_project(S, path)
    assert load_project(str(path)) == (S, [])
    doc = load_project_json(path)
    assert set(doc) == {"app", "version", "state"}          # So no undo history, and S holds no pixels by its rules.
    assert doc["app"] == zm.APP and doc["version"] == zm.VERSION and doc["state"]["app"] == zm.APP


def test_a_file_with_a_byte_order_mark_opens_as_the_tool_opens_it(b1):
    b1.path.write_bytes(b"\xef\xbb\xbf" + b1.path.read_bytes())
    assert load_project(b1.path)[0] == b1.S


_PROJECT = {"app": zm.APP, "version": zm.VERSION}
_REFUSED_FILES = {
    "not JSON": (b"{not json", "Cannot Be Read"),
    "nothing": (b"", "Cannot Be Read"),
    "not text": (b"\xff\xfe\x00\x01\x80", "Cannot Be Read"),
    "nested past the parser": (b"[" * 200000, "Cannot Be Read"),
    "JSON but no object": (b"[1, 2, 3]", "Not A Zoom Figure Project"),
    "another program's": (json.dumps({"app": "Other", "state": {}}).encode(), "Not A Zoom Figure Project"),
    "no app and nothing of ours": (json.dumps({"a": 1}).encode(), "Not A Zoom Figure Project"),
    "a newer version": (json.dumps({**_PROJECT, "version": 3, "state": {"future": 1}}).encode(), "Newer"),
    "a newer tool": (json.dumps({"app": "ZoomFigure", "version": 2, "state": {"rows": []}}).encode(), "Newer"),
    "no state": (json.dumps(_PROJECT).encode(), "Cannot Be Read"),
    "half a figure": (json.dumps({**_PROJECT, "state": {"app": zm.APP, "version": 2, "wells": []}}).encode(),
                      "Cannot Be Read"),
    "a version that is no number": (json.dumps({**_PROJECT, "version": "2", "state": new_figure()}).encode(),
                                    "Cannot Be Read"),
    "a state of another version": (json.dumps({**_PROJECT, "state": {**new_figure(), "version": 1}}).encode(),
                                   "Cannot Be Read"),
    "an old row with half its fields": (json.dumps({"rows": [{"id": 1}]}).encode(), "Cannot Be Read"),
}


@pytest.mark.parametrize("content, words", _REFUSED_FILES.values(), ids=_REFUSED_FILES)
def test_what_cannot_be_opened_is_refused_in_plain_words(tmp_path, content, words):
    path = tmp_path / "P5 & B1.zoomfigure.json"
    path.write_bytes(content)
    with pytest.raises(Refused, match=words) as refused:
        load_project(path)
    assert "P5 & B1.zoomfigure.json" in str(refused.value)


def _renamed(part, old):
    part[old + "x"] = part.pop(old)


_DAMAGE_THAT_PARSES = {
    "a how no model knows": lambda S: channel(S, HOECHST_ID).update(how="Could Not Alignx"),
    "a role": lambda S: channel(S, HOECHST_ID).update(role="Stainx"),
    "a layout": lambda S: S.update(layout="zoomx"),
    "a blend": lambda S: S.update(blend="screenx"),
    "a turn": lambda S: S["wells"][0]["orientation"].update(rot=3),
    "a reference": lambda S: S["wells"][0].update(reference="c99"),
    "a figure's field": lambda S: _renamed(S, "contrastSource"),
    "a style's field": lambda S: _renamed(S["style"]["label"], "corner"),
    "a well's field": lambda S: _renamed(S["wells"][0], "orientation"),
    "a channel's field": lambda S: _renamed(channel(S, HOECHST_ID), "same_field"),
    "a file's field": lambda S: _renamed(channel(S, HOECHST_ID)["file"], "sha256"),
    "a box's field": lambda S: _renamed(S["wells"][0]["chain"][1], "x"),
    "a contrast's field": lambda S: _renamed(S["shared"][HOECHST_KEY], "auto"),
    # A wrong type opened with no word, and Add Files then raised, or the footer read a false scale.
    "a next id that is a word": lambda S: S.update(nextId="x"),
    "a next id that is a fraction": lambda S: S.update(nextId=2.5),
    "an auto percent with one number": lambda S: S.update(autoPct="x"),
    "a panel count that is a word": lambda S: S.update(nPanels="4"),
    "a background that is a number": lambda S: S["style"].update(bg=0),
    "a flip that is a word": lambda S: S["wells"][0]["orientation"].update(flip_h="yes"),
    "a label that is a number": lambda S: S["wells"][0].update(label=7),
    "a typed scale below zero": lambda S: S["wells"][0].update(scale={"state": zm.SCALE_TYPED, "um_per_px": -1, "how": "Typed"}),
    "a typed scale of zero": lambda S: S["wells"][0].update(scale={"state": zm.SCALE_TYPED, "um_per_px": 0, "how": "Typed"}),
    "a typed scale with no number": lambda S: S["wells"][0].update(scale={"state": zm.SCALE_TYPED, "um_per_px": None}),
    "a box with no width": lambda S: S["wells"][0]["chain"][1].update(w=0),
    "a box whose x is a word": lambda S: S["wells"][0]["chain"][0].update(x="12"),
}


@pytest.mark.parametrize("damage", _DAMAGE_THAT_PARSES.values(), ids=_DAMAGE_THAT_PARSES)
def test_damage_that_still_parses_is_refused_rather_than_met_at_a_later_click(b1, damage):
    doc = load_project_json(b1.path)
    damage(doc["state"])
    b1.path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(Refused, match="Cannot Be Read"):
        load_project(b1.path)


def _part(doc, path):
    for key in path:
        doc = doc[key]
    return doc


LATER = {"n": 1}
_IN_THE_FIGURE = {"the figure": (), "its export": ("export",), "its style": ("style",), "a label": ("style", "label"),
                  "a scale bar": ("style", "scale"), "its table": ("table",), "what it shows": ("table", "show")}
_IN_A_WELL = {"a well": (), "a well's orientation": ("orientation",), "a well's source": ("source",)}


def add_a_later_field(monkeypatch, in_figure=None, in_well=None):
    """The blanks of a later build, each holding ``later`` where it says, which nothing saved today has."""
    figure_today, well_today = zm.new_figure, zm._new_well

    def later_figure():
        blank = figure_today()
        if in_figure is not None:
            _part(blank, in_figure)["later"] = dict(LATER)
        return blank

    def later_well(S, label):
        blank = well_today(S, label)
        if in_well is not None:
            _part(blank, in_well)["later"] = dict(LATER)
        return blank

    monkeypatch.setattr(zm, "new_figure", later_figure)
    monkeypatch.setattr(zm, "_new_well", later_well)


@pytest.mark.parametrize("in_figure, in_well", [*((path, None) for path in _IN_THE_FIGURE.values()),
                                                *((None, path) for path in _IN_A_WELL.values())],
                         ids=[*_IN_THE_FIGURE, *_IN_A_WELL])
def test_a_project_from_before_a_field_was_added_opens_with_its_default(b1, monkeypatch, in_figure, in_well):
    """The false "It May Be Damaged" a fresh save can never show, since a fresh save always has the field. The typed
    scale is there because a typed one has no reason, which a fill from the blank well would give it."""
    S = zm.set_typed_scale(b1.S, "w1", 0.5)
    save_project(S, b1.path)
    expected = json.loads(json.dumps(S))
    if in_figure is not None:
        _part(expected, in_figure)["later"] = dict(LATER)
    else:
        _part(expected["wells"][0], in_well)["later"] = dict(LATER)
    add_a_later_field(monkeypatch, in_figure, in_well)
    assert load_project(b1.path) == (expected, [])


def test_an_export_from_before_a_field_was_added_opens_and_its_id_still_holds(tmp_path, folder, monkeypatch):
    """The id is a hash of the state as it was saved, so one with a default filled in must not be read as damage."""
    path = write_with_record(tmp_path, "png", record(pair_on_disk(new_figure(), folder)))
    add_a_later_field(monkeypatch, ("export",), ("orientation",))
    S, notes = load_project(path)
    assert notes == [] and S["export"]["later"] == LATER and S["wells"][0]["orientation"]["later"] == LATER


def test_the_frozen_fields_are_todays_so_the_next_field_added_has_to_decide():
    """Red means a field was added to a blank. Write it here, as ``zp._FIGURE_FIELDS | {"fit_whole"}``, and leave the
    frozen set alone: a file from before it rightly lacks it, and it opens with the blank's default. If no default can
    stand in for what it says, that is a new version, which an older build then refuses as newer."""
    blank, well = new_figure(), zm._new_well({"nextId": 1}, "")
    assert set(blank) == zp._FIGURE_FIELDS
    assert set(blank["style"]) == zp._STYLE_FIELDS and set(blank["export"]) == zp._EXPORT_FIELDS
    assert set(blank["style"]["label"]) == zp._LABEL_FIELDS and set(blank["style"]["scale"]) == zp._BAR_FIELDS
    assert set(blank["table"]) == zp._TABLE_FIELDS and set(blank["table"]["show"]) == zp._SHOW_FIELDS
    assert set(well) == zp._WELL_FIELDS
    assert set(well["orientation"]) == zp._ORIENTATION_FIELDS and set(well["source"]) == zp._SOURCE_FIELDS


def test_a_panels_fields_are_what_every_exported_id_was_hashed_over():
    """Red means a panel record changed, and every export made before it will open saying its record may be damaged,
    since its id is a hash over these. ``zoom_project._id_still_holds`` then has to hash an old record's panels."""
    assert set(zm.panels(place(new_figure(), [dic()]))[0]) == {
        "well", "level", "view", "cell", "img", "box", "blank", "row", "column", "next_box", "label", "um_per_px",
        "show_bar"}


@pytest.mark.parametrize("name", ["gone.zoomfigure.json", "gone.tif", "gone.png", "gone.svg"])
def test_a_file_that_is_not_there_is_a_refusal(tmp_path, name):
    with pytest.raises(Refused, match=f"{name} Is Not There"):
        load_project(tmp_path / name)


def test_a_folder_is_a_refusal(tmp_path):
    with pytest.raises(Refused, match=tmp_path.name):
        load_project(tmp_path)


@pytest.mark.parametrize("name", ["figure.tif", "figure.png", "figure.svg", "figure"])
def test_a_save_refuses_to_write_over_anything_but_a_project(tmp_path, name):
    """Opening an export and pressing Save must not turn the picture into JSON."""
    p = tmp_path / name
    p.write_bytes(b"pixels")
    with pytest.raises(Refused, match="Not A Project File"):
        save_project(new_figure(), p)
    assert p.read_bytes() == b"pixels"


# --- an exported file ------------------------------------------------------------------------------------

@pytest.mark.parametrize("fmt", FORMATS)
def test_an_export_opens_as_the_figure_it_holds(tmp_path, folder, fmt):
    S = pair_on_disk(new_figure(), folder, name=HARD_NAME)
    assert load_project(str(write_with_record(tmp_path, fmt, record(S)))) == (S, [])


def _plain_export(folder, fmt):
    path = folder / f"plain.{fmt}"
    if fmt == "tiff":
        tifffile.imwrite(path, PIXELS, photometric="rgb")
    elif fmt == "png":
        Image.fromarray(PIXELS).save(path)
    else:
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>', encoding="utf-8")
    return path


@pytest.mark.parametrize("fmt", FORMATS)
def test_an_export_with_no_record_is_a_plain_refusal(folder, fmt):
    with pytest.raises(Refused, match=f"plain.{fmt} Holds No Figure Record"):
        load_project(_plain_export(folder, fmt))


def test_an_export_from_a_newer_build_is_refused_and_not_half_loaded(tmp_path):
    rec = {**record(new_figure()), "project": {"app": zm.APP, "version": zm.VERSION + 1, "state": {"future": 1}}}
    with pytest.raises(Refused, match="Newer"):
        load_project(write_with_record(tmp_path, "png", rec))


def test_a_record_that_is_no_longer_what_its_id_says_opens_and_says_so(tmp_path, folder):
    """The damage ``read_record`` cannot see: inside the JSON, and it still parses. The picture is still good, and the
    box is one digit off, so it opens, and the note says what to do."""
    S = pair_on_disk(new_figure(), folder)
    rec = record(S)
    rec["project"]["state"]["wells"][0]["chain"][1]["x"] += 1
    back, notes = load_project(write_with_record(tmp_path, "png", rec))
    assert back["wells"][0]["chain"][1]["x"] == S["wells"][0]["chain"][1]["x"] + 1
    assert len(notes) == 1 and "May Be Damaged" in notes[0] and "figure.png" in notes[0]


@pytest.mark.parametrize("cut", [lambda panels: panels[:4], lambda panels: panels[4:8]], ids=["one row", "another row"])
def test_one_rows_export_is_not_taken_for_damage(tmp_path, folder, cut):
    S = set_table(pair_on_disk(new_figure(), folder), show={HOECHST_KEY: True})
    rec = record(S, cut(zm.panels(S)))
    assert load_project(write_with_record(tmp_path, "png", rec)) == (S, [])


def test_a_whole_figure_with_blank_panels_is_not_taken_for_damage(tmp_path, folder):
    """Its record lists only the filled panels, and its id is over all of them, blank ones too."""
    S = set_table(place(pair_on_disk(new_figure(), folder), [on_disk(folder, dic("C1"))]), show={HOECHST_KEY: True})
    assert any(p["blank"] for p in zm.panels(S))
    assert load_project(write_with_record(tmp_path, "png", record(S))) == (S, [])


def test_damage_to_what_open_does_not_read_says_nothing(tmp_path, folder):
    S = pair_on_disk(new_figure(), folder)
    assert load_project(write_with_record(tmp_path, "png", {**record(S), "time": "damaged"})) == (S, [])


# --- a file the project names that has gone or changed ---------------------------------------------------

def test_a_gone_file_keeps_its_channel_says_so_and_refuses_export(b1):
    b1.stain.unlink()
    S, notes = load_project(b1.path)
    assert channel(S, HOECHST_ID)["name"] == "Hoechst" and channel(S, HOECHST_ID)["offset"] == [29, 23]
    status = figure_status(S)
    assert notes == [] and status.not_ready == [("w1", "B1", "File Missing")]
    assert export_refusal(S) == status.refusal == "Not Ready: B1 File Missing"
    assert status.notes[0] == "File Missing: B1 Hoechst (P5_B1_Hoechst.tif)"
    assert status.channel_states[HOECHST_ID]["file"] == "File Missing"
    assert status.channel_states[HOECHST_ID]["actions"] == ["Relink"]
    assert status.channel_states[HOECHST_ID]["refuses"] is False     # Its alignment still stands, so no Not Aligned.
    assert status.channel_states[DIC_ID]["file"] == "" and status.channel_states[DIC_ID]["actions"] == []
    assert status.well_states["w1"] == {"text": "File Missing", "trouble": True}


def _another_size_at_the_same_time(p):
    st = p.stat()
    p.write_bytes(b"a picture of something else")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))


@pytest.mark.parametrize("change", [
    _another_size_at_the_same_time,
    lambda p: os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 10**9)),      # The same size is common here.
], ids=["size", "time"])
def test_a_changed_file_says_so_and_refuses_export(b1, change):
    change(b1.stain)
    S, _ = load_project(b1.path)
    assert export_refusal(S) == "Not Ready: B1 File Changed"
    assert "File Changed: B1 Hoechst (P5_B1_Hoechst.tif)" in figure_status(S).notes


@pytest.mark.parametrize("problem, offers", [(zm.FILE_MISSING, ["Relink"]), (zm.FILE_CHANGED, ["Relink"]),
                                             (zm.DRIVE_NOT_CONNECTED.format("Q:"), ["Look Again", "Relink"])],
                         ids=["missing", "changed", "no drive"])
def test_a_refused_channel_offers_its_file_ahead_of_its_alignment(problem, offers):
    """Nothing else can be checked without the file."""
    S = refused_f1()
    channel(S, HOECHST_ID)["file_problem"] = problem
    state = figure_status(S).channel_states[HOECHST_ID]
    assert state["actions"] == [*offers, "Try 41, -3", "Check By Eye", "Use No Offset"]
    assert state["refuses"] is True and state["file"] == problem


def test_look_again_says_what_the_disk_says_now_and_leaves_what_it_was_given_alone(b1):
    held, st = b1.stain.read_bytes(), b1.stain.stat()
    b1.stain.unlink()
    gone = zp.check_files(b1.S)
    assert channel(gone, HOECHST_ID)["file_problem"] == zm.FILE_MISSING
    assert "file_problem" not in channel(b1.S, HOECHST_ID)
    b1.stain.write_bytes(held)
    os.utime(b1.stain, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert zp.check_files(gone) == b1.S and channel(gone, HOECHST_ID)["file_problem"] == zm.FILE_MISSING


def test_a_lone_channel_whose_file_has_gone_still_refuses(b1):
    """Unlike a refused alignment, which a lone channel has nothing to be misaligned against. There are no pixels."""
    b1.stain.unlink()
    S, _ = load_project(b1.path)
    S = set_table(S, show={kind: kind == HOECHST_KEY for kind in table_kinds(S)})
    assert export_refusal(S) == "Not Ready: B1 File Missing"


def test_only_what_is_being_exported_refuses(folder):
    S = pair_on_disk(pair_on_disk(new_figure(), folder), folder, "C1")
    path = folder / "two.zoomfigure.json"
    save_project(S, path)
    Path(channel(S, HOECHST_ID)["file"]["path"]).unlink()
    S, _ = load_project(path)
    assert export_refusal(S) == "Not Ready: B1 File Missing"
    assert export_refusal(S, targets=[("w4", zm.MERGED)]) is None
    # B1 with its stain out of Merged draws only what it still has, and the note stays.
    S = set_table(S, in_merged={HOECHST_KEY: False})
    assert export_refusal(S, targets=[("w1", zm.MERGED)]) is None
    assert "P5_B1_Hoechst.tif" in figure_status(S).notes[0]


def test_a_file_that_comes_back_leaves_nothing_behind(b1):
    held = b1.stain.read_bytes()
    st = b1.stain.stat()
    b1.stain.unlink()
    S, _ = load_project(b1.path)
    save_project(S, b1.path)
    b1.stain.write_bytes(held)
    os.utime(b1.stain, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert load_project(b1.path) == (b1.S, [])


def test_a_drive_that_is_not_connected_is_named(folder):
    letter = next(d for d in "QXYZRSTUVW" if not os.path.exists(f"{d}:\\"))
    S = place(new_figure(), [replace(dic(), path=f"{letter}:\\P5 wells\\P5_B1_DIC.tif")])
    path = folder / "a.zoomfigure.json"
    save_project(S, path)
    back, _ = load_project(path)
    assert export_refusal(back) == f"Not Ready: B1 Drive {letter}: Not Connected"
    state = figure_status(back).channel_states[DIC_ID]
    assert state["file"] == f"Drive {letter}: Not Connected" and state["actions"] == ["Look Again", "Relink"]


def test_a_name_with_no_folder_is_missing_whatever_folder_the_app_runs_in(tmp_path, monkeypatch):
    """A version 1 project has no paths. A same-named file in the working folder must not stand in for its image."""
    doc = v1_doc()
    row = doc["state"]["rows"][0]
    (tmp_path / row["fileName"]).write_bytes(b"x" * 10)
    project = tmp_path / "old_project.json"
    project.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    S, _ = load_project(project)
    assert figure_status(S).channel_states[S["wells"][0]["channels"][0]["id"]]["file"] == zm.FILE_MISSING


# --- version 1 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["old.zoomfigure.json", "P5 & old_project.json"])
def test_an_old_project_opens_with_its_files_named_as_missing(tmp_path, name):
    p = tmp_path / name
    shutil.copyfile(EXAMPLE, p)
    S, notes = load_project(p)
    status = figure_status(S)
    assert [reason for _, _, reason in status.not_ready] == ["File Missing"] * 3
    assert "P5_10_27_26_A2_lyophilized.tif" in status.notes[0] and "P5_10_27_26_C2_lyophilized.tif" in status.notes[0]
    assert any("Old Project" in n and "0.5895" in n for n in notes)
    assert needs_save_as(S)


def test_v1_draws_what_the_tool_drew():
    """Herb's boxes, frames, labels and bars, as the port draws the old state itself."""
    doc = v1_doc()
    S, _ = upgrade_v1(doc)
    old = zg.compute_layout(doc["state"], doc["state"]["export"]["panelH"])
    new = zm.figure_layout(S)
    assert new.figure == old.figure and zg.figure_ops(S, new) == zg.figure_ops(doc["state"], old)
    assert any(op.get("role") == "scalebar" for op in zg.figure_ops(S, new))
    assert S["export"]["dpi"] == 300
    stained = place(S, [hoechst("D2")])      # With no stain the outline is off by default, whatever the upgrade chose.
    assert not zm.outline_on(stained, "label") and not zm.outline_on(stained, "scale")


def odd_v1():
    """An old project away from the example and the tool's defaults wherever a person can change something, and holding
    as little as the tool's ``normalizeState`` will fill: a wide uint8 row with no boxes, beside one with its own."""
    contrast = {"min": [3], "max": [200], "gamma": 1.2, "invert": False, "linked": False, "auto": False}
    wide = {"id": 7, "fileName": "wide.tif", "fileSize": 640123, "width": 800, "height": 300, "channels": 1,
            "dtype": "uint8", "bits": 8, "label": "D4", "contrast": contrast, "pixelSize": None}
    tall = {"id": 8, "fileName": "tall.tif", "fileSize": 200456, "width": 400, "height": 500, "channels": 1,
            "dtype": "uint8", "bits": 8, "label": "E4", "contrast": contrast, "pixelSize": None,
            "chain": [{"x": 0, "y": 100, "w": 400, "h": 400}, {"x": 40, "y": 160, "w": 150, "h": 100},
                      {"x": 70, "y": 180, "w": 60, "h": 40}]}
    return {"app": "ZoomFigure", "version": 1, "state": {
        "nPanels": 3, "panel1Mode": "square", "zoomAspect": 1.5, "interp": "nearest", "autoPct": [1, 99],
        "pixelLinked": True, "pixelSize": 0.25, "shared": {"1:uint8": contrast}, "rows": [wide, tall],
        "style": {"frameColors": ["#112233"], "rowAlign": "left", "label": {"size": 11, "corner": "br"},
                  "scale": {"color": "#00ff00"}},
        "export": {"panelH": 800, "dpi": 600}}}


def test_v1_away_from_every_default_keeps_what_it_says_and_draws_what_the_tool_drew():
    """What is held here is worked out by hand from the contract's defaults: the wide row's boxes are the centred square
    of 800 by 300, then a third of each at 1.5:1, and a bar is a quarter of its crop's width at 0.25 um/px, to a nice
    length."""
    doc = odd_v1()
    S, notes = upgrade_v1(doc)
    assert (S["panel1Mode"], S["zoomAspect"], S["interp"], S["autoPct"]) == ("square", 1.5, "nearest", [1, 99])
    assert S["export"] == {"panelH": 800, "dpi": 600}
    assert notes[1:] == ["D4, E4: Pixel Size 0.25 um/px Came From The Old Project, So It Stays Typed"]
    c = S["wells"][0]["channels"][0]
    assert c["file"] == {"path": "wide.tif", "size": 640123, "mtime_ns": None, "sha256": None, "plane": 0}
    assert c["shape"] == [300, 800] and c["dtype"] == "uint8" and c["contrast_key"] == f"{zc.ROLE_GRAY}:uint8"
    assert S["style"]["frameColors"] == ["#112233"] + ["#ffff00"] * 5
    assert S["style"]["label"]["inset"] == 5 and S["style"]["label"]["outline"] is False
    assert S["style"]["scale"]["thick"] == 1.4 and S["style"]["scale"]["outline"] is False
    wide_boxes = [{"x": 250, "y": 0, "w": 300, "h": 300}, {"x": 350, "y": 117, "w": 100, "h": 67},
                  {"x": 384, "y": 140, "w": 33, "h": 22}]
    rows = doc["state"]["rows"]
    assert S["wells"][0]["chain"] == wide_boxes and S["wells"][1]["chain"] == rows[1]["chain"]
    old = {**doc["state"], "rows": [{**rows[0], "chain": wide_boxes}, rows[1]],
           "style": {"frameColors": ["#112233"] + ["#ffff00"] * 5, "frameT": 0.8, "boxT": 0.7, "gap": 0.7, "margin": 1,
                     "bg": "#ffffff", "rowAlign": "left",
                     "label": {"size": 11, "inset": 5, "corner": "br", "color": "#ffffff", "bold": True},
                     "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#00ff00", "thick": 1.4,
                               "textSize": 9, "margin": 5, "gap": 3}}}
    layout_then = zg.compute_layout(old, 800)
    drawn_then = zg.figure_ops(old, layout_then)
    layout = zm.figure_layout(S)
    assert layout.figure == layout_then.figure and zg.figure_ops(S, layout) == drawn_then
    assert [op["text"] for op in drawn_then if op.get("role") == "scaletext"] == ["2 µm", "5 µm"]


def test_v1_keeps_each_rows_own_contrast_beside_the_shared_one():
    S, _ = upgrade_v1(v1_doc())
    c = S["wells"][0]["channels"][0]
    assert c["contrast"]["min"] == [14254] and c["contrast"]["max"] == [53304] and c["contrast"]["full"] is False
    assert c["contrast_key"] == GRAY_KEY and S["contrastSource"] == "pooled"
    assert S["shared"][GRAY_KEY]["min"] == [1889] and S["shared"][GRAY_KEY]["full"] is False


def test_v1_unshared_keeps_the_shared_values_for_when_it_is_ticked_again(v1_unshared):
    S, _ = upgrade_v1(v1_unshared)
    assert shared_range(S, 0) == (14254, 53304) and S["unshared"] == [GRAY_KEY]
    assert S["shared"][GRAY_KEY]["min"] == [1889]


def test_a_pixel_size_of_an_old_project_is_typed_and_labelled_on_each_row():
    doc = v1_doc()
    state = doc["state"]
    state["pixelLinked"], state["pixelSize"] = False, 0.1234
    state["rows"][0]["pixelSize"], state["rows"][2]["pixelSize"] = 0.5895, 0.566
    S, notes = upgrade_v1(doc)
    assert [w["scale"]["um_per_px"] for w in S["wells"]] == [0.5895, None, 0.566]
    assert [w["scale"]["state"] for w in S["wells"]] == [zm.SCALE_TYPED, zm.SCALE_NONE, zm.SCALE_TYPED]
    assert S["wells"][0]["scale"]["how"] == zp.HOW_OLD_PROJECT
    assert [n for n in notes if "0.5895" in n and "A2" in n and "Old Project" in n]
    assert [n for n in notes if "0.566" in n and "C2" in n and "Old Project" in n]
    assert not [n for n in notes if "0.1234" in n]
    amber = figure_status(S).amber
    assert any("Typed 0.5895" in line for line in amber) and any("None" in line for line in amber)


def test_no_pixel_size_makes_no_claim_about_one():
    doc = v1_doc()
    doc["state"]["pixelSize"] = None
    S, notes = upgrade_v1(doc)
    assert {w["scale"]["state"] for w in S["wells"]} == {zm.SCALE_NONE}
    assert not any("Pixel Size" in n for n in notes)


def _rgb_row(doc):
    return {**doc["state"]["rows"][0], "id": 9, "label": "E5", "channels": 3, "fileName": "20x_XY01_Overlay.tif",
            "contrast": {"min": [10, 20, 30], "max": [200, 210, 220], "gamma": 1.5, "invert": False, "linked": False,
                         "auto": False}}


def test_an_old_rgb_row_becomes_a_finished_overlay_with_its_contrast_intact():
    doc = v1_doc()
    doc["state"]["rows"].append(_rgb_row(doc))
    doc["state"]["shared"]["3:uint16"] = {"min": [1, 2, 3], "max": [4, 5, 6], "gamma": 1, "invert": False,
                                          "linked": True, "auto": False}
    S, _ = upgrade_v1(doc)
    well = S["wells"][3]
    c = well["channels"][0]
    assert c["role"] == zc.ROLE_OVERLAY and c["contrast_key"] == "3:uint16" and c["file"]["plane"] is None
    assert c["contrast"]["min"] == [10, 20, 30] and c["contrast"]["gamma"] == 1.5
    assert zm.resolved_contrast(S, c)["max"] == [4, 5, 6] and zm.resolved_contrast(S, c)["linked"] is True
    assert zm.view_channels(S, well, zm.MERGED) == [c] and len(zm.panels(S)) == 16     # And A2 to C2 still draw.
    assert [p["blank"] for p in zm.panels(S)] == [False] * 16


def test_v1_unshared_covers_every_group_and_not_only_the_first(v1_unshared):
    v1_unshared["state"]["rows"].append(_rgb_row(v1_unshared))
    v1_unshared["state"]["shared"]["3:uint16"] = {"min": [1, 2, 3], "max": [4, 5, 6], "gamma": 1, "invert": False,
                                                  "linked": True, "auto": False}
    S, _ = upgrade_v1(v1_unshared)
    assert S["unshared"] == [GRAY_KEY, "3:uint16"]
    assert zm.resolved_contrast(S, S["wells"][3]["channels"][0])["max"] == [200, 210, 220]


def test_an_old_row_that_says_min_is_white_keeps_its_own_group():
    doc = v1_doc()
    doc["state"]["rows"][1].update(minIsWhite=True)
    doc["state"]["rows"][1]["contrast"]["invert"] = True
    doc["state"]["shared"]["1:uint16:white"] = {"min": [7], "max": [8], "gamma": 1, "invert": True, "linked": False,
                                                "auto": False}
    S, _ = upgrade_v1(doc)
    c = S["wells"][1]["channels"][0]
    assert c["min_is_white"] is True and c["contrast_key"] == f"{GRAY_KEY}:white"
    assert shared_range(S, 1) == (7, 8) and shared_range(S, 0) == (1889, 56987)
    assert any(n.startswith("These Files Say Min Is White") for n in figure_status(S).notes)


@pytest.mark.parametrize("panels, lengths", [(3, [3, 3, 3]), (5, [5, 5, 5])])
def test_v1_chains_are_made_to_fit_the_panel_count_as_the_tool_does(panels, lengths):
    doc = v1_doc()
    doc["state"]["nPanels"] = panels
    S, _ = upgrade_v1(doc)
    assert [len(w["chain"]) for w in S["wells"]] == lengths
    original = v1_doc()["state"]["rows"][0]["chain"]
    assert S["wells"][0]["chain"][:min(panels, 4)] == original[:min(panels, 4)]
    if panels == 5:
        assert S["wells"][0]["chain"][4] == zg.seed_child(original[3], 1)


def test_v1_fills_what_the_tool_defaults():
    """``normalizeState``: an old project may hold less than the example, and its ``rows`` may be at the top."""
    row = v1_doc()["state"]["rows"][0]
    del row["chain"]
    S, notes = upgrade_v1({"rows": [row], "nPanels": 99, "style": {"frameColors": ["#123456"], "gap": 2}, "export": {}})
    assert S["nPanels"] == 6 and len(S["style"]["frameColors"]) == 6 and S["style"]["frameColors"][0] == "#123456"
    assert S["style"]["gap"] == 2 and S["style"]["margin"] == 1 and S["export"] == {"panelH": 1200, "dpi": 300}
    assert S["wells"][0]["chain"] == zg.seed_chain(11576, 11275, 6, 1, "whole")
    assert not any("Pixel Size" in n for n in notes)
    assert upgrade_v1({"state": {"nPanels": 3}})[0]["wells"] == []


def test_an_upgraded_well_is_a_well_like_any_other():
    """Every model operation reads these fields, so one the upgrade forgot would fail only when someone presses it."""
    S, _ = upgrade_v1(v1_doc())
    placed = place(new_figure(), [dic()])
    assert set(S["wells"][0]) == set(placed["wells"][0])
    assert set(S["wells"][0]["channels"][0]) == set(placed["wells"][0]["channels"][0]) == zp._CHANNEL_FIELDS
    assert set(S) - {"upgraded_from"} == set(placed)
    S = place(S, [dic("D2")])
    assert [w["label"] for w in S["wells"]] == ["A2", "B2", "C2", "D2"] and shared_range(S, 0) == (1889, 56987)
    assert export_refusal(zm.remove_well(zm.remove_well(zm.remove_well(S, "w1"), "w3"), "w5")) is None


@pytest.mark.parametrize("mark", [b"", b"\xef\xbb\xbf"], ids=["plain", "byte order mark"])
def test_a_save_never_replaces_a_version_1_file(tmp_path, mark):
    """Saving one would turn it into a file the HTML refuses, and the HTML is Herb's fallback (spec 7.11). The tool's
    loader tolerates a byte order mark, so this guard has to see through one too."""
    old = tmp_path / "old_project.json"
    old.write_bytes(mark + EXAMPLE.read_bytes())
    before = old.read_bytes()
    S, _ = load_project(old)
    with pytest.raises(Refused, match="New Name"):
        save_project(S, old)
    assert old.read_bytes() == before and [f.name for f in tmp_path.iterdir()] == [old.name]


def test_a_new_name_settles_it_and_a_recovery_copy_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv(RECOVERY_ENV, str(tmp_path / "recovery"))
    S, _ = upgrade_v1(v1_doc())
    assert needs_save_as(load_project(write_recovery(S))[0])
    new = tmp_path / "new.zoomfigure.json"
    save_project(S, new)
    back, notes = load_project(new)
    assert not needs_save_as(back) and not any("Old Project" in n for n in notes)
    assert back == zp.check_files(zp.without_upgrade_mark(S))
    assert back["wells"][0]["scale"] == {"state": zm.SCALE_TYPED, "um_per_px": 0.5895, "how": "Old Project"}
    assert not needs_save_as(zp.without_upgrade_mark(S)) and needs_save_as(S) and not needs_save_as(new_figure())


# --- recovery --------------------------------------------------------------------------------------------

@pytest.fixture
def recovery(tmp_path, monkeypatch):
    folder = tmp_path / "recovery & β"
    folder.mkdir()
    monkeypatch.setenv(RECOVERY_ENV, str(folder))
    return folder


def copy_of_a_run(folder, pid, n, *, age_s=0.0):
    """A recovery copy as an earlier ``write_recovery`` of process ``pid`` left it. Later ``n`` is newer."""
    path = folder / f"zoom_recovery_20261104_{n:09d}_{pid}.zoomfigure.json"
    path.write_text("{}", encoding="utf-8")
    when = time.time() - age_s + n * 0.001
    os.utime(path, (when, when))
    return str(path)


def test_a_recovery_copy_opens_as_a_project_and_is_named_with_time_and_process(recovery):
    S = changed()
    path = write_recovery(S)
    assert load_project(path) == (S, [])
    assert os.path.dirname(path) == str(recovery) and f"_{os.getpid()}." in os.path.basename(path)
    assert recovery_candidates() == [path] and os.listdir(recovery) == [os.path.basename(path)]


def test_candidates_come_newest_first_and_a_stray_temp_is_not_one(recovery):
    old, new = copy_of_a_run(recovery, 11, 1, age_s=100), copy_of_a_run(recovery, 12, 2)
    (recovery / ".zoomfigure_abc.tmp").write_text("half", encoding="utf-8")
    assert recovery_candidates() == [new, old]


def test_no_folder_is_no_candidates_and_nothing_is_made(tmp_path, monkeypatch):
    monkeypatch.setenv(RECOVERY_ENV, str(tmp_path / "never"))
    prune_recovery()
    assert recovery_candidates() == [] and list(tmp_path.iterdir()) == []


def test_changes_in_a_new_run_do_not_push_out_a_crashed_runs_copies(recovery):
    """The failure the review named: a copy goes after each change, so a last 10 counted across runs would be 10 drags
    of the new figure, and the only copy of the one lost in the crash would be gone."""
    crashed = [copy_of_a_run(recovery, 111, n, age_s=3600) for n in range(3)]
    run = [copy_of_a_run(recovery, 222, n) for n in range(15)]
    prune_recovery()
    assert set(recovery_candidates()) == set(crashed) | set(run[-10:])


@pytest.fixture
def writes(recovery, monkeypatch):
    """Copies from this process, each named a second after the last, or a fast disk could replace the one before."""
    ticks = itertools.count(time.time(), 1.0)
    monkeypatch.setattr(time, "time", lambda: next(ticks))
    return lambda n: [write_recovery(new_figure()) for _ in range(n)]


def test_a_run_holds_its_own_copies_to_its_last_10_as_it_writes(writes):
    """A copy goes after each change, an arrow press is one change, and the Recover Figure line can be left unanswered,
    so nothing else would ever cap them."""
    paths = writes(12)
    assert recovery_candidates() == paths[:-11:-1]


def test_a_write_never_touches_a_copy_of_another_run(recovery, writes):
    """By count alone and not by age, so a copy past its age still waits for its line to be answered. On Windows a
    process id comes back, so an earlier run with this one's id is another run too."""
    others = [copy_of_a_run(recovery, os.getpid() + 1, n, age_s=15 * 86400) for n in range(12)]
    earlier = copy_of_a_run(recovery, os.getpid(), 1, age_s=3600)
    mine = writes(11)
    assert set(recovery_candidates()) == {*others, earlier, *mine[-10:]}


def test_past_the_age_a_copy_goes_even_if_it_is_a_runs_last(recovery):
    old = [copy_of_a_run(recovery, 111, n, age_s=15 * 86400) for n in range(2)]
    young = copy_of_a_run(recovery, 222, 1, age_s=13 * 86400)
    prune_recovery()
    assert recovery_candidates() == [young] and not any(os.path.exists(p) for p in old)


def test_prune_touches_only_its_own_and_only_an_old_temp(recovery):
    theirs = recovery / "notes.zoomfigure.json"
    theirs.write_text("{}", encoding="utf-8")
    fresh, stale = recovery / ".zoomfigure_new.tmp", recovery / ".zoomfigure_old.tmp"   # A fresh one may be in flight.
    fresh.write_text("half", encoding="utf-8")
    stale.write_text("half", encoding="utf-8")
    long_ago = time.time() - 15 * 86400
    for path in (theirs, stale):
        os.utime(path, (long_ago, long_ago))
    prune_recovery()
    assert theirs.exists() and fresh.exists() and not stale.exists()


def test_with_no_override_the_copies_go_under_the_profile(tmp_path, monkeypatch):
    """Only the path is asked for, so nothing could reach Herb's folder if this patch ever stopped working."""
    monkeypatch.delenv(RECOVERY_ENV)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert zp._recovery_folder() == str(tmp_path / ".raman_cell_explorer" / "zoom_recovery")


def test_a_test_run_never_reaches_the_real_recovery_folder():
    """Holds src/conftest.py's spelling of the variable to the one this reads, or every test here would write there."""
    assert ".raman_cell_explorer" not in zp._recovery_folder()


def test_the_variables_name_has_one_definition():
    assert gui_env.RECOVERY_ENV is zp.RECOVERY_ENV is zoom_recovery_env.RECOVERY_ENV
    assert zoom_recovery_env.RECOVERY_ENV not in Path(gui_env.__file__).read_text(encoding="utf-8")


# --- damage ----------------------------------------------------------------------------------------------

def _damaged(good, rng):
    """``good`` with a letter or digit or two changed, so it has the best chance of still parsing."""
    spots = [i for i, b in enumerate(good) if chr(b).isalnum()]
    damaged = bytearray(good)
    for _ in range(rng.choice((1, 1, 2))):
        damaged[rng.choice(spots)] = ord(rng.choice("0123456789abcdefghijklmnopqrstuvwxyz"))
    return bytes(damaged)


def test_damage_is_a_refusal_or_a_figure_and_never_an_exception(tmp_path, folder):
    """Each thing the tab does on opening a figure, on whatever opens. The seed only has to be the same each run."""
    S = zm.set_typed_scale(pair_on_disk(pair_on_disk(new_figure(), folder), folder, "C1"), "w1", 0.5)
    path = tmp_path / "a.zoomfigure.json"
    save_project(S, path)
    good, rng, opened = path.read_bytes(), random.Random(12), 0
    for _ in range(100):
        path.write_bytes(_damaged(good, rng))
        try:
            back, _ = load_project(path)
        except Refused:
            continue
        opened += 1
        zcap.legend(back)
        zcap.record(back)
    assert opened        # Or this test has stopped testing what happens when damage parses.


# --- the module ------------------------------------------------------------------------------------------

def test_the_project_pulls_in_neither_qt_nor_napari(b1):
    code = ("import sys; from raman.session import zoom_project as z; z.load_project(sys.argv[1]);"
            "print([m for m in ('napari', 'qtpy', 'PySide6', 'pyqtgraph', 'raman.app') if m in sys.modules])")
    src = os.path.abspath(os.path.join(os.path.dirname(zp.__file__), "..", ".."))
    env = dict(os.environ, PYTHONPATH=src)
    out = subprocess.run([sys.executable, "-B", "-c", code, str(b1.path)], capture_output=True, text=True, env=env,
                         check=True)
    assert out.stdout.strip() == "[]"


# --- relink ----------------------------------------------------------------------------------------------

def _file_like(path, *, sha="sha-new", shape=(1000, 1200), kind="gray", plane=0, dtype="uint16", min_is_white=False):
    """A pass's answer on a file at ``path``, which need not be there: relink is told what was read."""
    return zm.PlacedFile(path=str(path), size=7, mtime_ns=8, sha256=sha, kind=kind, plane=plane, shape=shape, dtype=dtype,
                         hists=[np.ones(65536)], value_range=(0, 65535), min_is_white=min_is_white)


def _v1_row(name, label):
    return {"fileName": name, "fileSize": 7, "width": 1200, "height": 1000, "channels": 1, "dtype": "uint16",
            "label": label, "contrast": {"min": [5], "max": [900], "gamma": 1}}


def _v1_rows():
    """Two rows of one file and a row of another, opened, so each reads as missing."""
    doc = {"app": "ZoomFigure", "version": 1, "state": {
        "nPanels": 2, "rows": [_v1_row("a2.tif", "A2"), _v1_row("a2.tif", "A2 Again"), _v1_row("b2.tif", "B2")]}}
    return zp.check_files(upgrade_v1(doc)[0])


def _first_channel(S, i):
    return S["wells"][i]["channels"][0]


def test_every_channel_of_a_v1_name_links_at_once_and_nothing_else():
    S = _v1_rows()
    linked, notes, measure = zp.relink(S, _file_like(r"D:\new\a2.tif"), _first_channel(S, 0)["id"])
    files = [_first_channel(linked, i)["file"] for i in range(3)]
    assert [f["path"] for f in files] == [r"D:\new\a2.tif", r"D:\new\a2.tif", "b2.tif"]
    assert files[0]["sha256"] == "sha-new" and files[0]["mtime_ns"] == 8 and not notes and not measure
    assert [_first_channel(linked, i).get("file_problem") for i in range(3)] == [None, None, zm.FILE_MISSING]


def test_a_name_not_in_a_v1_project_is_ignored_with_a_warning():
    S = _v1_rows()
    linked, notes, _ = zp.relink(S, _file_like(r"D:\new\c9.tif"), _first_channel(S, 0)["id"])
    assert linked["wells"] == S["wells"] and notes == ["c9.tif Is Not Part Of This Project, So It Was Ignored."]


def test_a_v1_size_that_differs_says_so_and_links():
    S = _v1_rows()
    linked, notes, _ = zp.relink(S, replace(_file_like(r"D:\new\b2.tif"), size=99), _first_channel(S, 2)["id"])
    assert _first_channel(linked, 2)["file"]["size"] == 99
    assert notes == ["b2.tif Is 99 Bytes, And The Project Was Saved With 7 Bytes. Check That It Is The Same Image."]


def test_a_shape_that_differs_refits_and_says_so():
    S = _v1_rows()
    linked, notes, _ = zp.relink(S, _file_like(r"D:\new\b2.tif", shape=(500, 800)), _first_channel(S, 2)["id"])
    well = linked["wells"][2]
    assert well["channels"][0]["shape"] == [500, 800]
    assert well["chain"][0] == {"x": 0, "y": 0, "w": 800, "h": 500}
    assert all(box["x"] + box["w"] <= 800 and box["y"] + box["h"] <= 500 for box in well["chain"])
    assert notes == ["b2.tif Has Different Dimensions Than When The Project Was Saved, So Its Boxes Were Fitted Again."]


def test_a_same_size_relink_takes_the_new_files_type_and_polarity():
    """The tool leaves ``dtype`` stale after a same-size relink (contract, latent bugs)."""
    S = _v1_rows()
    placed = _file_like(r"D:\new\b2.tif", dtype="uint8", min_is_white=True)
    linked, _, _ = zp.relink(S, placed, _first_channel(S, 2)["id"])
    c = _first_channel(linked, 2)
    assert (c["dtype"], c["min_is_white"]) == ("uint8", True) and c["contrast_key"].endswith("uint8:white")
    assert c["contrast_key"] in linked["shared"]


def test_a_gray_row_given_a_finished_overlay_gets_a_contrast_with_three_planes():
    S = _v1_rows()
    placed = replace(_file_like(r"D:\new\b2.tif", kind="overlay", plane=None), hists=[np.ones(65536)] * 3)
    linked, _, _ = zp.relink(S, placed, _first_channel(S, 2)["id"])
    c = _first_channel(linked, 2)
    assert c["role"] == zc.ROLE_OVERLAY and len(c["contrast"]["min"]) == 3 and c["contrast"]["linked"]


def _b1_gone(folder):
    """B1 aligned at 29, 23, with its Hoechst gone from the disk."""
    S = pair_on_disk(new_figure(), folder)
    os.remove(channel(S, HOECHST_ID)["file"]["path"])
    return zp.check_files(S)


def test_a_stored_hash_that_matches_keeps_the_alignment(folder):
    S = _b1_gone(folder)
    same = _file_like(folder / "moved.tif", sha=channel(S, HOECHST_ID)["file"]["sha256"], kind="stain", plane=2)
    linked, notes, measure = zp.relink(S, same, HOECHST_ID)
    c = channel(linked, HOECHST_ID)
    assert c["offset"] == [29, 23] and c["how"] == zm.HOW_ALIGNED and c["file"]["path"] == same.path
    assert "file_problem" not in c and not notes and not measure


def test_a_different_hash_says_so_and_checks_again(folder):
    S = _b1_gone(folder)
    linked, notes, measure = zp.relink(S, _file_like(folder / "other.tif", kind="stain", plane=2), HOECHST_ID)
    c = channel(linked, HOECHST_ID)
    assert c["how"] == zm.HOW_NOT_CHECKED and c["offset"] == [0, 0] and c["aligner"] is None and measure == [HOECHST_ID]
    assert len(notes) == 1 and "Different File" in notes[0]


def test_a_different_hash_leaves_a_hand_set_offset_alone(folder):
    S = zp.check_files(zm.set_by_hand(_b1_gone(folder), HOECHST_ID, (12, -4)))
    linked, notes, measure = zp.relink(S, _file_like(folder / "other.tif", kind="stain", plane=2), HOECHST_ID)
    c = channel(linked, HOECHST_ID)
    assert (c["how"], c["offset"]) == (zm.HOW_BY_HAND, [12, -4]) and not measure
    assert len(notes) == 1 and "Different File" in notes[0]


def test_a_new_reference_checks_again_what_was_measured_against_it(folder):
    S = zp.check_files(pair_on_disk(new_figure(), folder))
    linked, notes, measure = zp.relink(S, _file_like(folder / "other_dic.tif"), DIC_ID)
    assert channel(linked, HOECHST_ID)["how"] == zm.HOW_NOT_CHECKED and measure == [HOECHST_ID]
    assert len(notes) == 1 and "Different File" in notes[0]


def test_a_file_that_holds_nothing_is_not_linked(folder):
    S = _b1_gone(folder)
    linked, notes, _ = zp.relink(S, _file_like(folder / "zero.tif", kind="empty", plane=None), HOECHST_ID)
    assert channel(linked, HOECHST_ID)["file"] == channel(S, HOECHST_ID)["file"] and "All Zero" in notes[0]


def test_a_gone_channel_finds_an_exact_match_by_name_size_and_hash(folder):
    S = _b1_gone(folder)
    gone = channel(S, HOECHST_ID)["file"]
    same = replace(_file_like(folder / "again" / ntpath.basename(gone["path"]), sha=gone["sha256"], kind="stain", plane=2),
                   size=gone["size"])
    assert zp.channels_it_fills(S, same) == [HOECHST_ID]
    assert not zp.channels_it_fills(S, replace(same, sha256="another"))
    assert not zp.channels_it_fills(zp.check_files(pair_on_disk(new_figure(), folder, label="B2")), same)


# --- answering the Recover Figure line --------------------------------------------------------------------

def _copy_of_another_run(pid, *, age_days=0):
    folder = Path(os.environ[RECOVERY_ENV])
    folder.mkdir(parents=True, exist_ok=True)
    when = time.time() - age_days * 86400 - 5
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(when)) + f"{pid % 1000:03d}"
    path = folder / f"zoom_recovery_{stamp}_{pid}.zoomfigure.json"
    save_project(new_figure(), path)
    os.utime(path, (when, when))
    return path


@pytest.fixture
def empty_recovery(tmp_path, monkeypatch):
    monkeypatch.setenv(RECOVERY_ENV, str(tmp_path / "recovery"))


def test_the_line_offers_the_newest_copy_of_another_run_and_not_this_ones(empty_recovery):
    assert zp.recovery_offer() is None
    write_recovery(changed())
    assert zp.recovery_offer() is None
    older, newer = _copy_of_another_run(101, age_days=2), _copy_of_another_run(102, age_days=1)
    assert zp.recovery_offer() == str(newer) and older.exists()


def test_a_process_id_that_came_back_is_another_run(empty_recovery):
    old = _copy_of_another_run(os.getpid(), age_days=1)
    assert zp.recovery_offer() == str(old)


def test_an_answer_is_kept_by_name_and_prunes_only_then(empty_recovery):
    answered, past_its_age = _copy_of_another_run(101), _copy_of_another_run(102, age_days=30)
    assert past_its_age.exists() and zp.recovery_offer() == str(answered)
    zp.answer_recovery()
    assert zp.recovery_offer() is None and not past_its_age.exists() and answered.exists()
    later = _copy_of_another_run(103)
    assert zp.recovery_offer() == str(later)


def test_the_answers_are_no_copy_and_pruning_leaves_them(empty_recovery):
    _copy_of_another_run(101)
    zp.answer_recovery()
    assert len(recovery_candidates()) == 1
    prune_recovery(keep=0, days=0)
    assert not recovery_candidates() and zp.recovery_offer() is None
    assert [p.name for p in Path(os.environ[RECOVERY_ENV]).iterdir()] == [zp._ANSWERS_NAME]


def test_an_answer_lists_names_and_no_process_id_as_a_run(empty_recovery):
    copy = _copy_of_another_run(101)
    zp.answer_recovery()
    doc = json.loads((Path(os.environ[RECOVERY_ENV]) / zp._ANSWERS_NAME).read_text(encoding="ascii"))
    assert doc == {"answered": [copy.name]}


@pytest.fixture
def the_next_launch(monkeypatch):
    """What this run wrote, as the next one reads it: a copy from before a run began is another run's."""
    return lambda: monkeypatch.setattr(zp, "_RUN_STARTED_NS", time.time_ns() + 1)


def test_a_run_that_ended_with_nothing_unsaved_is_not_offered_and_keeps_its_copies(empty_recovery, the_next_launch):
    copies = [write_recovery(changed()), write_recovery(changed())]
    zp.settle_recovery()
    the_next_launch()
    assert zp.recovery_offer() is None and set(recovery_candidates()) == set(copies)


def test_a_crash_leaves_no_settled_mark_and_is_offered(empty_recovery, the_next_launch):
    copy = write_recovery(changed())
    the_next_launch()
    assert zp.recovery_offer() == copy


def test_a_save_then_more_edits_and_close_without_saving_is_offered(empty_recovery, the_next_launch, tmp_path):
    """Nothing about a save settles a run. Only how it ended does, so the last edit's copy comes back."""
    S = changed()
    write_recovery(S)
    save_project(S, tmp_path / "a.zoomfigure.json")
    clean = zm._copy(S)
    edited = zm.set_table(S, blend="on_top")
    last = write_recovery(edited)
    assert not zp.ended_settled(edited, clean)      # Close Without Saving: still unsaved as the app goes
    the_next_launch()
    assert zp.recovery_offer() == last


def _well_of_its_own():
    return place(new_figure(), [dic("B1"), hoechst("B1")], {("stain-B1", "dic-B1"): ok_result()})


@pytest.mark.parametrize("how_it_ended, settled", [
    ({"clean": True}, True),
    ({"clean": False}, False),              # Close Without Saving, or the save that did not land
    ({"clean": True, "replaced_unsaved": True}, False),   # Open In Its Place dropped work that no question asks about again
])
def test_how_a_run_ended_says_if_it_settled(how_it_ended, settled):
    S = _well_of_its_own()
    clean = zm._copy(S) if how_it_ended["clean"] else None
    assert zp.ended_settled(S, clean, replaced_unsaved=how_it_ended.get("replaced_unsaved", False)) is settled


def test_an_emptied_figure_is_no_settled_run(empty_recovery):
    """New or the last Remove asks nothing at the close, since an empty figure is never worth asking about, so a misclick's
    only way back is the copy."""
    assert not zp.ended_settled(new_figure(), None)


def test_settling_leaves_another_runs_copy_on_offer(empty_recovery, the_next_launch):
    crashed = _copy_of_another_run(101, age_days=1)
    write_recovery(changed())
    zp.settle_recovery()
    the_next_launch()
    assert zp.recovery_offer() == str(crashed)


def test_settling_with_no_copy_writes_nothing(empty_recovery):
    zp.settle_recovery()
    assert not Path(os.environ[RECOVERY_ENV]).exists()


def test_a_settled_copy_goes_at_its_age_and_an_unanswered_one_does_not(empty_recovery):
    """A line that seldom comes up is seldom answered, and an answer is what used to prune. An unanswered copy may be all there
    is of a crash, so it waits for its line as it always has."""
    settled, unanswered, young = (_copy_of_another_run(101, age_days=30), _copy_of_another_run(102, age_days=30),
                                  _copy_of_another_run(103))
    folder = Path(os.environ[RECOVERY_ENV])
    (folder / zp._ANSWERS_NAME).write_text(json.dumps({"answered": [settled.name, young.name]}), encoding="ascii")
    zp.prune_answered()
    assert not settled.exists() and unanswered.exists() and young.exists()
    assert json.loads((folder / zp._ANSWERS_NAME).read_text(encoding="ascii")) == {"answered": [young.name]}


def test_folds_come_back_as_left_and_a_damaged_record_is_no_folds(tmp_path, monkeypatch):
    monkeypatch.setenv(zp.RECOVERY_ENV, str(tmp_path / "recovery"))
    assert zp.remembered_folds() == {}
    zp.remember_folds({"Style": True, "Boxes": False})
    assert zp.remembered_folds() == {"Style": True, "Boxes": False}
    (tmp_path / "recovery" / zp._FOLDS_NAME).write_text("not json", encoding="ascii")
    assert zp.remembered_folds() == {}
    assert zp.recovery_candidates() == []
    zp.prune_recovery()
    assert (tmp_path / "recovery" / zp._FOLDS_NAME).exists()
