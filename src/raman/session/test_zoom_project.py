"""Tests for zoom_project — a figure on disk: the project file, an old project's upgrade, the recovery copies.

What is expected follows from the design's sections 7.9 and 7.11 and from the tool. The version 1 example is Herb's own
project file, its numbers read off the file by eye, and its drawing list is held to ``zoom_geometry`` reading the old
state directly, the port that the goldens hold to the tool. Files are made here, with only their size and time
mattering, so a file on E: is never read. Every recovery copy goes where ``RAMAN_ZOOM_RECOVERY_DIR`` says, which
src/conftest.py points away from Herb's folder.
"""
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
from raman.session.test_zoom_model import DIC_ID, HOECHST_ID, HOECHST_KEY, channel, dic, hoechst, ok_result, place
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
}


@pytest.mark.parametrize("damage", _DAMAGE_THAT_PARSES.values(), ids=_DAMAGE_THAT_PARSES)
def test_damage_that_still_parses_is_refused_rather_than_met_at_a_later_click(b1, damage):
    doc = load_project_json(b1.path)
    damage(doc["state"])
    b1.path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(Refused, match="Cannot Be Read"):
        load_project(b1.path)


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
    assert status.channel_states[DIC_ID]["file"] == "" and status.channel_states[DIC_ID]["actions"] == []
    assert status.well_states["w1"] == {"text": "File Missing", "trouble": True}


@pytest.mark.parametrize("change", [
    lambda p: p.write_bytes(b"a picture of something else"),
    lambda p: os.utime(p, ns=(p.stat().st_atime_ns, p.stat().st_mtime_ns + 10**9)),      # The same size is common here.
], ids=["size", "time"])
def test_a_changed_file_says_so_and_refuses_export(b1, change):
    change(b1.stain)
    S, _ = load_project(b1.path)
    assert export_refusal(S) == "Not Ready: B1 File Changed"
    assert "File Changed: B1 Hoechst (P5_B1_Hoechst.tif)" in figure_status(S).notes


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
    assert S["export"]["dpi"] == 300 and not zm.outline_on(S, "label") and not zm.outline_on(S, "scale")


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


def test_a_save_never_replaces_a_version_1_file(tmp_path):
    """Saving one would turn it into a file the HTML refuses, and the HTML is Herb's fallback (spec 7.11)."""
    old = tmp_path / "old_project.json"
    shutil.copyfile(EXAMPLE, old)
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
