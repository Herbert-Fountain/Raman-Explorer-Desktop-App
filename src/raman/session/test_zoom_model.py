"""Tests for zoom_model — the figure's document, what may change it, and the one place that says what state it is in.

No file is read. A :class:`PlacedFile` is what a pass and the aligner would hand over, with a made-up histogram, so
the numbers these tests expect follow from the rules in the design's sections 7.3 to 7.9 and from the mock sheet Herb
was shown, not from this module's output.
"""
import ast
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from raman.imaging.zoom_sources import FileIdentity, Scan
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session.test_zoom_geometry import A2_STATE
from raman.session.zoom_model import (MERGED, History, PlacedFile, PlacedGroup, Refused, apply_alignment, combine,
                                      combine_offer, export_refusal, figure_status, move_channel, needs_aligner,
                                      new_figure, panels, place_group, remove_channel, remove_well, set_table,
                                      table_kinds, views_for)

GRAY = zc.ROLE_GRAY
RANGE = (0, 65535)
HOECHST_KEY = "hoechst:stain:uint16"

# Ids are handed out in order, a well before its channels, so the first group placed is always w1, c2, c3.
DIC_ID, HOECHST_ID = "c2", "c3"
OTHER_WELL = "w4"       # The second well of hand_set_b1.
STAIN_WELL = "w3"       # The second well of stain_only_and_dic.
SECOND_COPY = "c6"      # The Hoechst of the second well of a pair placed twice.

# P4 D1's real sizes, rows by columns: the Hoechst is 3.3% shorter than its DIC, so it is measured only after a yes.
D1_DIC, D1_HOECHST = (9216, 10199), (8908, 10088)
PAST_THE_LIMIT = (5000, 6000)

# Evenly filled, so Auto lands at 159 To 59940 by hand: 0.1% and 99.9% of the 59900 values from 100.
EVEN = np.zeros(65536)
EVEN[100:60000] = 1.0


def _file(stem, sha, kind, plane, *, shape=(1000, 1200), name="", hists=None, folder="E:\\d", **kw):
    return PlacedFile(path=f"{folder}\\{stem}.tif", size=1, mtime_ns=1, sha256=sha, kind=kind, plane=plane, shape=shape,
                      dtype="uint16", hists=hists or [EVEN, EVEN, EVEN], value_range=RANGE, name=name, **kw)


def dic(label="B1", **kw):
    return _file(f"P5_{label}_DIC", f"dic-{label}", "gray", 0, hists=[EVEN], **kw)


def hoechst(label="B1", **kw):
    return _file(f"P5_{label}_Hoechst", f"stain-{label}", "stain", 2, **kw)


def overlay(stem="20x_XY01_Overlay_fullres", **kw):
    return _file(stem, f"overlay-{stem}", "overlay", None, **kw)


def ok_result(offset=(29, 23)):
    return {"ok": True, "offset": list(offset), "inliers": 27, "tiles": 28, "precision_px": 0.5, "at_limit": False,
            "reason": ""}


def refused_result(offset=(41, -3), at_limit=False):
    return {"ok": False, "offset": list(offset), "inliers": 5, "tiles": 12, "precision_px": 2.0, "at_limit": at_limit,
            "reason": "only 5 of 12 matchable image regions agreed on one shift"}


def place(S, files, results=None):
    return place_group(S, PlacedGroup(tuple(files), results or {}))


def pair(S, label="B1", result=None):
    """One DIC and one Hoechst, with the aligner's answer on them."""
    return place(S, [dic(label), hoechst(label)], {(f"stain-{label}", f"dic-{label}"): result or ok_result()})


def placed_b1():
    return pair(new_figure())


def refused_f1():
    return pair(new_figure(), "F1", refused_result())


def stain_only_and_dic():
    """B1's two files added in two presses, so they are two wells until someone combines them."""
    return place(place(new_figure(), [dic()]), [hoechst()])


def hand_set_b1():
    return place(zm.set_by_hand(placed_b1(), HOECHST_ID, (12, -4)), [dic("B2")])


def two_views_of_b1():
    return set_table(placed_b1(), show={HOECHST_KEY: True})


def d1_waiting_for_a_yes():
    """P4 D1 as the aligner first answers it: nothing measured, and a reason asking for a yes."""
    unconfirmed = {**refused_result(), "offset": None, "inliers": 0, "tiles": 0, "precision_px": None,
                   "reason": "The stain file is 3.3% fewer rows, so it is placed only once you confirm it."}
    return place(new_figure(), [dic("D1", shape=D1_DIC), hoechst("D1", shape=D1_HOECHST)],
                 {("stain-D1", "dic-D1"): unconfirmed})


def saved_channel(offset):
    return {"role": zc.ROLE_STAIN, "how": zm.HOW_FROM_EXPERIMENT, "offset": list(offset)}


def channel(S, channel_id):
    return next(c for w in S["wells"] for c in w["channels"] if c["id"] == channel_id)


def well_labelled(S, label):
    return next(w for w in S["wells"] if w["label"] == label)


def kind_called(S, name):
    return next(k for k in table_kinds(S) if k == name or k.startswith(zc.fold_name(name)))


def untick(S, kind):
    S.update(set_table(S, in_merged={kind: False}))


def show_only(S, name):
    wanted = kind_called(S, name)
    S.update(set_table(S, show={k: k == wanted for k in table_kinds(S)}))


def use_no_offset(S, label):
    well = well_labelled(S, label)
    return zm.use_no_offset(S, next(c["id"] for c in well["channels"] if c["id"] != well["reference"]))


def text_of(S, channel_id):
    return figure_status(S).channel_states[channel_id]["text"]


@pytest.fixture
def mixed_spellings():
    S = new_figure()
    for label, name in (("A1", "Live/Dead"), ("B1", "Live & Dead"), ("C1", "Live&Dead"), ("D1", "Hoechst ")):
        S = place(S, [dic(label), hoechst(label, name=name)], {(f"stain-{label}", f"dic-{label}"): ok_result()})
    return S


# --- the plan's tests ------------------------------------------------------------------------------------

def test_undo_cannot_strand_a_channel_at_aligning():
    S = placed_b1(); h = History(S)
    assert "Aligning" not in {c["how"] for w in S["wells"] for c in w["channels"]}
    h.commit(remove_well(S, "w1"))
    assert {c["how"] for w in h.undo()["wells"] for c in w["channels"]} == {zm.HOW_REFERENCE, zm.HOW_ALIGNED}


def test_a_late_result_for_moved_files_is_dropped():
    S = placed_b1()
    assert apply_alignment(S, "other", "other", ok_result()) is None


def test_could_not_align_refuses_export_in_merged_without_dic():
    S = refused_f1(); untick(S, "Bright Field Or DIC")
    assert "F1" in export_refusal(S)


def test_a_lone_channel_passes():
    S = refused_f1(); show_only(S, "Hoechst")
    assert export_refusal(S) is None


def test_use_no_offset_exports_with_amber():
    S = use_no_offset(refused_f1(), "F1")
    assert export_refusal(S) is None and any("No Offset" in a for a in figure_status(S).alignment_lines)


def test_saved_zero_offset_is_checked_and_nonzero_is_trusted():
    assert needs_aligner(saved_channel(offset=(0, 0))) and not needs_aligner(saved_channel(offset=(68, 31)))


def test_moving_a_dic_into_a_stain_well_refuses():
    with pytest.raises(Refused, match="Move The Stains"):
        move_channel(stain_only_and_dic(), DIC_ID, STAIN_WELL)


def test_moving_clears_a_hand_offset():
    S = move_channel(hand_set_b1(), HOECHST_ID, OTHER_WELL)
    assert channel(S, HOECHST_ID)["how"] != "Set By Hand"


def test_rows_of_a_well_share_one_chain_through_undo():
    S = two_views_of_b1(); S2 = json.loads(json.dumps(S))
    assert panels(S2)[0]["box"] == panels(S2)[4]["box"]


def test_one_tick_for_spellings(mixed_spellings):
    assert sum(k.lower().startswith("live") for k in table_kinds(mixed_spellings)) == 1


# --- the module ------------------------------------------------------------------------------------------

def test_the_model_imports_neither_qt_nor_napari():
    tree = ast.parse(Path(zm.__file__).read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [n for n in names if n.split(".")[0] in {"napari", "qtpy", "PySide6", "PyQt5", "PyQt6"}]


def test_a_new_figure_holds_no_pixel_size_at_all():
    assert "pixel" not in json.dumps(new_figure()).lower() and "um_per" not in json.dumps(new_figure())


@pytest.mark.parametrize("op", [
    lambda S: place(S, [dic("C1")]),
    lambda S: move_channel(S, HOECHST_ID, None),
    lambda S: remove_channel(S, HOECHST_ID),
    lambda S: remove_well(S, "w1"),
    lambda S: apply_alignment(S, "stain-B1", "dic-B1", ok_result((1, 2))),
    lambda S: zm.use_no_offset(S, HOECHST_ID),
    lambda S: zm.set_by_hand(S, HOECHST_ID, (1, 2)),
    lambda S: zm.set_typed_scale(S, "w1", 0.5),
    lambda S: zm.set_row_label(S, "w1", MERGED, "Edited"),
    lambda S: set_table(S, layout=zm.LAYOUT_CHANNELS, blend="on_top"),
], ids=lambda op: op.__code__.co_firstlineno)
def test_an_op_leaves_what_it_was_given_alone(op):
    S = placed_b1(); before = json.dumps(S)
    assert json.dumps(op(S)) != before and json.dumps(S) == before


def test_a_placed_figure_is_plain_json_whatever_numpy_handed_it():
    floats = replace(dic("C1"), dtype="float32", value_range=(np.float32(0.5), np.float32(2.5)))
    result = {**ok_result(), "offset": np.array([1, 2]), "inliers": np.int64(3), "tiles": np.int64(4)}
    S = place(place(new_figure(), [floats]), [dic(), hoechst()], {("stain-B1", "dic-B1"): result})
    assert json.loads(json.dumps(S)) == S


# --- history and the unsaved flag ------------------------------------------------------------------------

def test_history_steps_back_and_forward_and_a_new_commit_drops_redo():
    a, b, c = new_figure(), placed_b1(), refused_f1()
    h = History(a); h.commit(b)
    assert h.undo() == a and h.undo() is None
    assert h.redo() == b and h.redo() is None
    h.undo(); h.commit(c)
    assert h.redo() is None and h.undo() == a


def test_a_retake_moves_what_undo_comes_back_from_with_no_step_and_no_loss_of_redo():
    a, b, c = new_figure(), placed_b1(), refused_f1()
    h = History(a); h.commit(b); h.commit(c)
    undone = h.undo()
    h.retake({**undone, "nextId": 99})
    assert h.steps() == (1, 1)
    assert not h.commit({**undone, "nextId": 99})
    assert h.redo() == c and h.undo()["nextId"] == 99


def test_a_commit_that_changes_nothing_is_no_step():
    S = placed_b1(); h = History(S)
    assert not h.commit(json.loads(json.dumps(S))) and h.undo() is None


def test_what_history_keeps_cannot_be_edited_afterwards():
    S = placed_b1(); h = History(new_figure()); h.commit(S)
    S["wells"][0]["label"] = "Edited after the commit"
    h.undo()
    assert h.redo()["wells"][0]["label"] == "B1"


def test_history_keeps_300_steps():
    S = new_figure(); h = History(S)
    for i in range(305):
        h.commit({**S, "nextId": i + 2})
    steps = 0
    while h.undo() is not None:
        steps += 1
    assert steps == 300


def test_unsaved_means_wells_that_differ_from_the_clean_copy():
    S = placed_b1()
    assert zm.is_unsaved(S, None) and zm.is_unsaved(S, new_figure())
    assert not zm.is_unsaved(json.loads(json.dumps(S)), S) and not zm.is_unsaved(new_figure(), None)


# --- which files make which wells ------------------------------------------------------------------------

@pytest.mark.parametrize("name, label", [
    # The first ten are the contract's section 17, measured on the tool.
    ("20x_XY01_Overlay_fullres.tif", ""), ("XY01.tif", ""), ("G2_arrest.tif", "G2"), ("B12_vitamin.tif", "B12"),
    ("a03_B2.tif", "B2"), ("O24.tif", "O24"), ("O25.tif", ""), ("A00.tif", ""), ("B025.tif", ""), ("A1A2.tif", ""),
    ("d2.TIF", "D2"), ("P21.tif", ""), ("E:\\Keyence\\P5_10_27_26_B1_Actin_PC_Hoechst.tif", "B1"),
])
def test_well_labels_as_the_tool_reads_them(name, label):
    assert zm.detect_well_label(name) == label


def test_a_path_with_spaces_and_an_ampersand_groups_like_any_other():
    folder = "C:\\Code\\Single Cell Area Scan Raman & Fluorescence Overlay Project"
    paths = [f"{folder}\\P5 B1 DIC.tif", f"{folder}\\P5 B1 Hoechst.tif"]
    assert zm.group_files(paths) == [paths]
    S = place(new_figure(), [replace(dic(), path=paths[0]), replace(hoechst(), path=paths[1])])
    assert [w["label"] for w in S["wells"]] == ["B1"] and combine_offer(S) == []


def test_files_group_by_folder_and_well_token_in_selection_order():
    paths = ["E:\\d\\P5_B2_DIC.tif", "E:\\d\\P5_B1_DIC.tif", "F:\\e\\P5_B1_Hoechst.tif", "E:\\d\\P5_B2_Hoechst.tif"]
    assert zm.group_files(paths) == [[paths[0], paths[3]], [paths[1]], [paths[2]]]
    assert len(zm.group_files(["E:\\D\\P5_B1_DIC.tif", "e:\\d\\P5_B1_Hoechst.tif"])) == 1     # One folder, two cases.


@pytest.mark.parametrize("names, groups", [
    (["Exp_one_DIC.tif", "Exp_one_Hoechst.tif"], 1),
    (["Exp2-DIC.tif", "Exp2-Hoechst.tif"], 1),
    (["Exp2 DIC.tif", "Exp2 Hoechst.tif"], 1),
    (["ab_DIC.tif", "ab_Hoechst.tif"], 2),           # The shared prefix is under 4 characters.
    (["abcdef.tif", "abcxyz.tif"], 2),               # It does not end at a separator.
    (["Exp_B1.tif", "Exp_Hoechst.tif"], 2),          # Only one has a well token.
])
def test_with_no_token_a_group_is_a_shared_name_prefix(names, groups):
    assert len(zm.group_files(names)) == groups


def test_a_stain_joins_the_gray_file_it_shares_the_most_name_with():
    S = place(new_figure(), [_file("B2_lyophilized", "a", "gray", 0), _file("B2_P21_PC_DIC", "b", "gray", 0),
                             _file("B2_P21_PC_Hoechst", "c", "stain", 2)])
    assert [[c["file"]["sha256"] for c in w["channels"]] for w in S["wells"]] == [["a"], ["b", "c"]]


def test_a_tied_prefix_is_settled_by_the_suffix():
    S = place(new_figure(), [_file("B1_DIC_before", "a", "gray", 0), _file("B1_DIC_after", "b", "gray", 0),
                             _file("B1_Hoechst_after", "c", "stain", 2)])
    assert [[c["file"]["sha256"] for c in w["channels"]] for w in S["wells"]] == [["a"], ["b", "c"]]


def test_the_prefix_beats_the_suffix_when_they_point_to_different_gray_files():
    S = place(new_figure(), [_file("B1_P21_DIC_before", "a", "gray", 0), _file("B1_DIC_after", "b", "gray", 0),
                             _file("B1_P21_Hoechst_after", "c", "stain", 2)])
    assert [[c["file"]["sha256"] for c in w["channels"]] for w in S["wells"]] == [["a", "c"], ["b"]]


def test_a_group_places_gray_first_as_the_reference_whatever_the_selection_order():
    well = place(new_figure(), [hoechst(), dic()])["wells"][0]
    assert [c["role"] for c in well["channels"]] == [GRAY, zc.ROLE_STAIN]
    assert well["reference"] == well["channels"][0]["id"]


def test_two_gray_files_make_two_wells_and_a_finished_overlay_stands_alone():
    S = place(new_figure(), [dic("B1"), overlay("P5_B1_Overlay"), dic("B1", shape=(9, 9))])
    assert [[c["role"] for c in w["channels"]] for w in S["wells"]] == [[GRAY], [zc.ROLE_OVERLAY], [GRAY]]


def test_a_finished_overlay_opens_linked_on_one_range():
    contrast = place(new_figure(), [overlay()])["wells"][0]["channels"][0]["contrast"]
    assert contrast["linked"] and len(set(contrast["min"])) == 1 and len(contrast["min"]) == 3


def test_stains_with_no_gray_file_make_one_well_saying_how_they_sit():
    S = place(new_figure(), [_file("Lam_x_Blue", "a", "stain", 2), _file("Lam_x_Green", "b", "stain", 1),
                             _file("Lam_x_Red", "c", "stain", 0, shape=(1000, 1100))])
    assert [c["how"] for c in S["wells"][0]["channels"]] == [zm.HOW_REFERENCE, zm.HOW_SAME_SIZE, zm.HOW_NOT_CHECKED]
    assert [c["color"] for c in S["wells"][0]["channels"]] == ["Blue", "Green", "Red"]


def test_an_all_zero_file_is_not_placed_and_is_said_in_a_sentence():
    empty = _file("P5_B1_Hoechst", "e", "empty", None)
    group = PlacedGroup((dic(), empty), {})
    assert [len(w["channels"]) for w in place_group(new_figure(), group)["wells"]] == [1]
    assert zm.placement_notes(group) == ["P5_B1_Hoechst.tif Is All Zero, So It Was Not Added."]


def test_a_stain_past_the_canvas_limit_is_left_out_and_said_with_its_sizes():
    group = PlacedGroup((dic("D1", shape=D1_DIC), hoechst("D1", shape=PAST_THE_LIMIT)), {})
    assert [len(w["channels"]) for w in place_group(new_figure(), group)["wells"]] == [1]
    assert [len(well) for well in zm.plan_wells(group.files)] == [1]    # So no aligner runs on the pair either.
    notes = zm.placement_notes(group)
    assert len(notes) == 1 and "P5_D1_Hoechst.tif" in notes[0]
    assert "5000 x 6000 px" in notes[0] and "9216 x 10199 px" in notes[0]


def test_a_stain_within_the_canvas_limit_is_placed_and_says_nothing():
    group = PlacedGroup((dic("D1", shape=D1_DIC), hoechst("D1", shape=D1_HOECHST)), {})
    assert [len(w["channels"]) for w in place_group(new_figure(), group)["wells"]] == [2]
    assert zm.placement_notes(group) == []


def test_nothing_in_a_group_means_no_well():
    assert place(new_figure(), [_file("x", "e", "empty", None)])["wells"] == []


@pytest.mark.parametrize("stem, kind, plane, typed, name", [
    ("B1_Actin_PC_Hoechst", "stain", 2, "", "Hoechst"),
    ("B2_P21_PC_Hoechst", "stain", 2, "", "Hoechst"),
    ("B1_something", "stain", 1, "", "Green"),
    ("B1_something", "stain", 2, "Hoechst ", "Hoechst"),
    ("B1_Actin_Positive_Control", "gray", 0, "", "DIC"),     # A gray file's name never comes from a word like Actin.
    ("B1_Bright_Field", "gray", 0, "", "Bright Field"),
    ("B1_BF", "gray", 0, "", "BF"),
    ("B1_Actin", "gray", 0, "Phase", "Phase"),
    ("B1_something", "stain", 2, "\u03b2-Actin", "\u03b2-Actin"),
    ("LaminB1_Blue", "stain", 2, "", "Blue"),                # A color word beats a marker, which is on every file.
    ("Actin_Green", "stain", 1, "", "Green"),
    ("B1_Red_Hoechst", "stain", 2, "", "Hoechst"),           # A dye still beats a color word.
    ("B1_Actin_Positive", "stain", 1, "", "Actin"),          # With no color word the marker still beats the plane.
])
def test_names_from_typing_then_the_file_then_the_color(stem, kind, plane, typed, name):
    assert place(new_figure(), [_file(stem, "a", kind, plane, name=typed)])["wells"][0]["channels"][0]["name"] == name


def test_a_set_named_by_color_is_one_row_and_one_contrast_per_color():
    """The design's multicolor set, by its real names. What each color holds is not recorded in these files, so a marker
    word on all four names none of them (docs/zoom_figure/overlays_on_disk.md)."""
    dim = np.zeros(65536)
    dim[2000:3000] = 1.0      # Green's own Auto is 2000 To 2998, as in _dim, and Blue's is not.
    S = place(new_figure(), [_file("LaminB1_BF", "b", "gray", 0, hists=[EVEN]), _file("LaminB1_Blue", "l", "stain", 2),
                             _file("LaminB1_Green", "g", "stain", 1, hists=[EVEN, dim, EVEN]),
                             _file("LaminB1_Red", "r", "stain", 0)], {(sha, "b"): ok_result() for sha in "lgr"})
    assert [c["name"] for c in S["wells"][0]["channels"]] == ["BF", "Blue", "Green", "Red"]
    assert table_kinds(S) == [GRAY, "blue:stain:uint16", "green:stain:uint16", "red:stain:uint16", MERGED]
    assert zm.contrast_groups(S) == [["c2"], ["c3"], ["c4"], ["c5"]]
    assert zm.resolved_contrast(S, channel(S, "c4"))["min"] == [2000]
    assert len(set(figure_status(S).alignment_lines)) == 3
    two_presses = place(place(new_figure(), [_file("Actin_Blue", "x", "stain", 2)]),
                        [_file("Actin_Green", "y", "stain", 1)])
    assert sorted(map(len, zm.contrast_groups(two_presses))) == [1, 1]


def test_a_placed_file_reads_a_real_scan_and_needs_a_hash():
    hists = [EVEN, EVEN, EVEN]
    scan = Scan(identity=FileIdentity("E:\\d\\a.tif", 7, 8), shape=(10, 20, 3), dtype="uint16", photometric="rgb",
                min_is_white=False, kind="stain", plane=2, plane_shares=(0, 0, 1), overview={}, f=1, hists=hists,
                value_range=RANGE, pyramid={})
    placed = PlacedFile.from_scan(scan, sha256="abc", name="Hoechst")
    assert (placed.path, placed.size, placed.mtime_ns, placed.sha256) == ("E:\\d\\a.tif", 7, 8, "abc")
    assert placed.shape == (10, 20) and placed.plane == 2 and placed.name == "Hoechst"
    with pytest.raises(ValueError, match="hash"):
        PlacedFile.from_scan(scan)


def test_a_channel_holds_what_the_plan_says_it_does():
    c = channel(placed_b1(), HOECHST_ID)
    assert c["file"] == {"path": "E:\\d\\P5_B1_Hoechst.tif", "size": 1, "mtime_ns": 1, "sha256": "stain-B1", "plane": 2}
    assert c["offset"] == [29, 23] and c["how"] == "Aligned" and c["aligner"]["inliers"] == 27
    assert c["contrast_key"] == HOECHST_KEY and c["name"] == "Hoechst"
    assert c["color"] == "Blue" and c["dtype"] == "uint16"


# --- moving, removing, combining -------------------------------------------------------------------------

def test_a_channel_moved_to_a_new_well_is_its_own_reference_on_its_own_frame():
    S = place(new_figure(), [dic(), hoechst(shape=(950, 1100))], {("stain-B1", "dic-B1"): ok_result()})
    S = move_channel(S, HOECHST_ID, None)
    moved = S["wells"][-1]
    assert moved["reference"] == HOECHST_ID and channel(S, HOECHST_ID)["how"] == zm.HOW_REFERENCE
    assert channel(S, HOECHST_ID)["offset"] == [0, 0] and moved["chain"][0] == {"x": 0, "y": 0, "w": 1100, "h": 950}


def test_a_move_leaves_no_stale_offset_on_either_path():
    c = channel(move_channel(hand_set_b1(), HOECHST_ID, OTHER_WELL), HOECHST_ID)
    assert (c["how"], c["offset"]) == (zm.HOW_NOT_CHECKED, [0, 0])
    S = place(place(new_figure(), [hoechst("B1"), _file("P5_B1_Green", "g", "stain", 1)]), [hoechst("B2")])
    c = channel(move_channel(zm.set_by_hand(S, "c3", (12, -4)), "c3", "w4"), "c3")
    assert (c["how"], c["offset"]) == (zm.HOW_SAME_SIZE, [0, 0])


def test_a_stain_past_the_canvas_limit_cannot_be_moved_or_combined_onto_a_dic():
    S = place(place(new_figure(), [dic("D1", shape=D1_DIC)]), [hoechst("D1", shape=PAST_THE_LIMIT)])
    assert combine_offer(S) == []
    with pytest.raises(Refused, match="5000 x 6000 px"):
        combine(S, STAIN_WELL, "w1")
    with pytest.raises(Refused, match="5000 x 6000 px"):
        move_channel(S, "c4", "w1")


def test_an_emptied_well_goes():
    S = move_channel(stain_only_and_dic(), "c4", "w1")
    assert [w["id"] for w in S["wells"]] == ["w1"]


def test_a_stain_moved_between_stain_only_wells_says_how_it_sits():
    S = place(place(new_figure(), [hoechst("B1")]), [_file("P5_B2_Green", "g", "stain", 1, shape=(5, 5))])
    assert channel(move_channel(S, "c4", "w1"), "c4")["how"] == zm.HOW_NOT_CHECKED
    S = place(place(new_figure(), [hoechst("B1")]), [_file("P5_B2_Green", "g", "stain", 1)])
    assert channel(move_channel(S, "c4", "w1"), "c4")["how"] == zm.HOW_SAME_SIZE


@pytest.mark.parametrize("build, channel_id, target, words", [
    (placed_b1, DIC_ID, None, "Move The Other Channels First"),
    (lambda: place(placed_b1(), [overlay()]), HOECHST_ID, "w4", "Finished Overlay"),
    (lambda: place(placed_b1(), [overlay()]), "c5", "w1", "Finished Overlay"),
])
def test_a_move_that_would_break_a_frame_refuses_with_a_sentence(build, channel_id, target, words):
    with pytest.raises(Refused, match=words):
        move_channel(build(), channel_id, target)


def test_removing_a_reference_refuses_while_others_remain():
    with pytest.raises(Refused, match="Reference"):
        remove_channel(placed_b1(), DIC_ID)
    S = remove_channel(remove_channel(placed_b1(), HOECHST_ID), DIC_ID)
    assert S["wells"] == [] and table_kinds(S) == [] and S["shared"] == {}


def test_two_presses_make_one_offer_and_combine_is_one_step_that_still_needs_its_result():
    S = stain_only_and_dic()
    offers = combine_offer(S)
    assert [o.text for o in offers] == ["Hoechst Belongs With B1 (Well 1) DIC?"]
    combined = combine(S, offers[0].stain_well, offers[0].dic_well)
    assert [w["id"] for w in combined["wells"]] == ["w1"] and channel(combined, "c4")["how"] == zm.HOW_NOT_CHECKED
    assert "B1" in export_refusal(combined)
    aligned = apply_alignment(combined, "stain-B1", "dic-B1", ok_result())
    assert export_refusal(aligned) is None and combine_offer(aligned) == []


@pytest.mark.parametrize("stain", [hoechst("B2"), hoechst("B1", folder="F:\\e")])
def test_combine_is_only_offered_to_a_stain_from_the_same_folder_and_well(stain):
    assert combine_offer(place(place(new_figure(), [dic("B1")]), [stain])) == []


def test_combine_refuses_a_well_that_is_not_stains_or_not_gray():
    with pytest.raises(Refused):
        combine(stain_only_and_dic(), "w1", STAIN_WELL)


# --- the table and what a panel draws --------------------------------------------------------------------

def test_show_starts_on_merged_for_zoom_levels_and_on_everything_for_channels():
    S = placed_b1()
    assert table_kinds(S) == [GRAY, HOECHST_KEY, MERGED] and views_for(S, S["wells"][0]) == [MERGED]
    S = set_table(S, layout=zm.LAYOUT_CHANNELS)
    assert views_for(S, S["wells"][0]) == [GRAY, HOECHST_KEY, MERGED]


def test_a_figure_with_no_multichannel_well_ticks_its_one_kind_and_has_no_merged_row():
    S = place(new_figure(), [dic()])
    assert table_kinds(S) == [GRAY] and views_for(S, S["wells"][0]) == [GRAY]


def _drawn_names(S):
    return [c["name"] for w in S["wells"] for v in views_for(S, w) for c in zm.view_channels(S, w, v)]


def test_one_press_on_two_files_that_share_no_name_draws_both_with_no_blank_panel():
    paths = ["C:\\Desktop\\Bright Field.tif", "C:\\Desktop\\Hoechst.tif"]
    files = {paths[0]: replace(dic(), path=paths[0]), paths[1]: replace(hoechst(), path=paths[1])}
    S = new_figure()
    for group in zm.group_files(paths):
        S = place(S, [files[p] for p in group])
    assert len(S["wells"]) == 2 and combine_offer(S) == [] and _drawn_names(S) == ["Bright Field", "Hoechst"]
    assert not [p for p in panels(S) if p["blank"]] and figure_status(S).notes == []


@pytest.mark.parametrize("first, second, names", [
    (dic("A2"), hoechst("C3"), ["DIC", "Hoechst"]),
    (hoechst("A2"), dic("C3"), ["Hoechst", "DIC"]),
    (_file("Set_Blue", "b", "stain", 2), _file("Set_Green", "g", "stain", 1), ["Blue", "Green"]),
])
def test_a_lone_file_added_beside_another_kind_draws_on_its_own_row(first, second, names):
    S = place(place(new_figure(), [first]), [second])
    assert _drawn_names(S) == names and [p["blank"] for p in panels(S) if p["level"] == 0] == [False, False]
    assert figure_status(S).notes == []


def test_with_no_merged_row_an_unticked_kind_is_a_named_blank_and_channels_keeps_its_grid():
    S = place(place(new_figure(), [dic("A2")]), [hoechst("C3")])
    unticked = set_table(S, show={HOECHST_KEY: False})
    assert [p["blank"] for p in panels(unticked) if p["level"] == 0] == [False, True]
    assert figure_status(unticked).notes == ["These Wells Have Blank Panels: C3"]
    grid = set_table(S, layout=zm.LAYOUT_CHANNELS)
    assert views_for(grid, grid["wells"][0]) == views_for(grid, grid["wells"][1]) == [GRAY, HOECHST_KEY]


def test_a_new_kind_stays_unticked_while_the_figure_has_a_merged_row():
    S = place(placed_b1(), [_file("P5_C1_Green", "g", "stain", 1)])
    assert views_for(S, S["wells"][0]) == [MERGED] and _drawn_names(S) == ["DIC", "Hoechst", "Green"]


def test_merged_comes_and_goes_with_the_first_multichannel_well():
    S = place(new_figure(), [dic("A2")])
    S = pair(S)
    assert table_kinds(S) == [GRAY, HOECHST_KEY, MERGED] and views_for(S, S["wells"][0]) == [MERGED]
    assert not panels(S)[0]["blank"]     # A2 has only its gray, so its Merged is that gray.
    S = remove_well(S, S["wells"][1]["id"])
    assert table_kinds(S) == [GRAY] and views_for(S, S["wells"][0]) == [GRAY]


def test_a_new_stain_goes_before_merged_and_a_new_gray_goes_first():
    S = place(place_group(new_figure(), PlacedGroup((hoechst(),), {})), [dic("B2"), hoechst("B2")])
    assert table_kinds(S) == [GRAY, HOECHST_KEY, MERGED]
    green = _file("P5_C1_Green", "g", "stain", 1)
    assert table_kinds(place(S, [green])) == [GRAY, HOECHST_KEY, "green:stain:uint16", MERGED]


def test_the_last_ticked_show_cannot_be_unticked():
    with pytest.raises(Refused, match="Last"):
        set_table(placed_b1(), show={MERGED: False})


def test_show_ticks_are_remembered_per_layout():
    S = set_table(placed_b1(), show={HOECHST_KEY: True})
    S = set_table(S, layout=zm.LAYOUT_CHANNELS, show={HOECHST_KEY: False})
    assert views_for(S, S["wells"][0]) == [GRAY, MERGED]
    S = set_table(S, layout=zm.LAYOUT_ZOOM)
    assert views_for(S, S["wells"][0]) == [HOECHST_KEY, MERGED]


def test_table_order_is_figure_order_and_must_name_every_kind():
    S = set_table(two_views_of_b1(), order=[MERGED, GRAY, HOECHST_KEY])
    assert views_for(S, S["wells"][0]) == [MERGED, HOECHST_KEY]
    assert [p["view"] for p in panels(S)][::4] == [MERGED, HOECHST_KEY]
    with pytest.raises(ValueError):
        set_table(S, order=[MERGED])


@pytest.mark.parametrize("change", [{"blend": "additive"}, {"layout": "rows"}, {"show": {"nothing": True}},
                                    {"in_merged": {"nothing": True}}])
def test_set_table_refuses_what_does_not_exist(change):
    with pytest.raises(ValueError):
        set_table(placed_b1(), **change)


def test_blend_defaults_to_screen_and_zoom_level_stays_in_the_chain():
    S = placed_b1()
    assert S["blend"] == "screen" and set_table(S, blend="on_top")["blend"] == "on_top"
    assert set_table(S, zoom_level=99)["zoom_level"] == S["nPanels"] - 1


def test_merged_draws_the_first_gray_then_each_ticked_stain():
    S = place(new_figure(), [dic(), _file("P5_B1_Green", "g", "stain", 1), hoechst()])
    second_gray = {**S["wells"][0]["channels"][0], "id": "gray2"}
    S["wells"][0]["channels"].insert(1, second_gray)
    well = S["wells"][0]
    assert [c["name"] for c in zm.view_channels(S, well, MERGED)] == ["DIC", "Green", "Hoechst"]
    assert second_gray["id"] not in [c["id"] for c in zm.view_channels(S, well, MERGED)]
    untick(S, HOECHST_KEY)
    assert [c["name"] for c in zm.view_channels(S, S["wells"][0], MERGED)] == ["DIC", "Green"]


def test_a_finished_overlays_view_is_merged_and_its_other_cells_are_blank():
    S = set_table(place(placed_b1(), [overlay()]), show={GRAY: True})
    well = S["wells"][1]
    assert [c["role"] for c in zm.view_channels(S, well, MERGED)] == [zc.ROLE_OVERLAY]
    assert zm.view_channels(S, well, GRAY) == []
    assert [p["blank"] for p in panels(S) if p["well"] == well["id"] and p["level"] == 0] == [True, False]
    untick(S, HOECHST_KEY); untick(S, GRAY)   # In Merged is for kinds, and an overlay has none.
    assert zm.view_channels(S, well, MERGED)


def test_a_single_view_draws_the_first_channel_of_its_kind():
    S = place(new_figure(), [dic(), hoechst(), _file("P5_B1_Hoechst_2", "h2", "stain", 2)])
    assert [c["id"] for c in zm.view_channels(S, S["wells"][0], HOECHST_KEY)] == [HOECHST_ID]


def test_merged_with_nothing_ticked_is_blank_and_named():
    S = placed_b1(); untick(S, GRAY); untick(S, HOECHST_KEY)
    assert all(p["blank"] for p in panels(S))
    assert zm.view_channels(S, S["wells"][0], MERGED) == [] and figure_status(S).notes == [
        "These Wells Have Blank Panels: B1"]
    assert export_refusal(S) == zm.NOTHING_TO_EXPORT


def test_a_stains_key_splits_on_dtype_and_polarity_but_not_on_spelling(mixed_spellings):
    keys = [c["contrast_key"] for w in mixed_spellings["wells"] for c in w["channels"] if c["role"] == zc.ROLE_STAIN]
    assert keys[:3] == ["livedead:stain:uint16"] * 3 and keys[3] == HOECHST_KEY


def test_one_stain_spelled_three_ways_is_one_row_and_one_contrast_group(mixed_spellings):
    S = set_table(mixed_spellings, show={"livedead:stain:uint16": True})
    assert views_for(S, S["wells"][0]) == ["livedead:stain:uint16", MERGED]
    ids = {c["id"] for w in S["wells"] for c in w["channels"] if c["contrast_key"].startswith("live")}
    assert ids in [set(g) for g in zm.contrast_groups(S)]


def test_a_gray_figure_draws_byte_identical_to_the_tool():
    file = PlacedFile(path="E:\\d\\P5_A2_lyophilized.tif", size=1, mtime_ns=1, sha256="a", kind="gray", plane=0,
                      shape=(11275, 11576), dtype="uint16", hists=[EVEN], value_range=RANGE)
    S = zm.set_typed_scale(place(new_figure(), [file]), "w1", 0.5895)
    layout = zm.figure_layout(S)
    tool = zg.compute_layout(A2_STATE, 1200)
    assert layout.widths == [1232, 1200, 1200, 1200] and layout.figure == (4880, 1224)
    assert zg.figure_ops(S, layout) == zg.figure_ops(A2_STATE, tool)


def test_a_record_names_its_well_view_and_level():
    S = two_views_of_b1()
    records = panels(S)
    assert len(records) == 8 and [(r["well"], r["level"]) for r in records[:2]] == [("w1", 0), ("w1", 1)]
    assert {r["view"] for r in records} == {HOECHST_KEY, MERGED} and not records[0]["blank"]


def test_a_well_without_a_ticked_stain_gets_a_blank_row_and_one_note():
    S = set_table(pair(place(new_figure(), [dic("A2")])), show={HOECHST_KEY: True})
    assert [p["blank"] for p in panels(S) if p["level"] == 0] == [True, False, False, False]
    assert figure_status(S).notes == ["These Wells Have Blank Panels: A2"]


@pytest.mark.parametrize("build, labels", [
    (placed_b1, ["B1"]),
    (two_views_of_b1, ["Hoechst", "Merged"]),
    (lambda: pair(placed_b1(), "B2"), ["B1", "B2"]),
    (lambda: set_table(pair(placed_b1(), "B2"), show={HOECHST_KEY: True}),
     ["B1 Hoechst", "B1 Merged", "B2 Hoechst", "B2 Merged"]),
])
def test_row_labels_follow_how_many_wells_and_views_there_are(build, labels):
    assert [p["label"] for p in panels(build()) if p["level"] == 0] == labels


def test_an_edited_label_never_changes_by_itself():
    S = zm.set_row_label(placed_b1(), "w1", MERGED, "Mine")
    S = set_table(pair(S, "B2"), show={HOECHST_KEY: True})
    assert [p["label"] for p in panels(S) if p["level"] == 0][:2] == ["B1 Hoechst", "Mine"]


def test_a_rows_label_names_this_wells_own_channel_and_not_the_figures_first_of_its_kind():
    """A well whose gray file is called BF read DIC on the figure, and in every sentence that used the row's name, once a DIC
    well was in the same figure: a wrong word over an exported panel. A blank cell has no channel of its own to name."""
    bf = _file("Lamin_B2_BF", "dic-B2", "gray", 0, hists=[EVEN])
    S = set_table(place(placed_b1(), [bf, hoechst("B2")], {("stain-B2", "dic-B2"): ok_result()}), show={GRAY: True})
    assert [p["label"] for p in panels(S) if p["level"] == 0] == ["B1 DIC", "B1 Merged", "B2 BF", "B2 Merged"]
    b1, b2 = S["wells"]
    assert zm.well_view_name(S, b2, GRAY) == "BF" and zm.well_view_name(S, b1, GRAY) == "DIC"
    assert zm.well_view_name(S, place(S, [hoechst("C1")])["wells"][2], GRAY) == "DIC"      # a blank cell, named as the view is
    assert zm.well_view_name(S, b2, MERGED) == MERGED


def test_two_wells_with_one_label_are_told_apart_in_every_sentence():
    """A DIC and its stain added in two presses, or one file placed twice, made two B1s that every sentence, offer and Show
    button named alike, as the HTML tool's rowName does not: it adds the row."""
    S = stain_only_and_dic()
    assert [zm._well_name(S, w) for w in S["wells"]] == ["B1 (Well 1)", "B1 (Well 2)"]
    assert [o.text for o in combine_offer(S)] == ["Hoechst Belongs With B1 (Well 1) DIC?"]
    S = pair(refused_f1(), "F1", refused_result())
    assert [name for _, name, _ in figure_status(S).not_ready] == ["F1 (Well 1)", "F1 (Well 2)"]
    S = pair(placed_b1(), "B2")
    assert [zm._well_name(S, w) for w in S["wells"]] == ["B1", "B2"]


def test_outline_is_on_for_a_new_stain_figure_off_for_gray_and_an_old_choice_stays():
    assert zm.outline_on(placed_b1()) and not zm.outline_on(place(new_figure(), [dic()]))
    S = placed_b1()
    S["style"]["label"]["outline"] = False
    assert not zm.outline_on(S)


def _outlined_roles(S):
    """What the document's two ways to the drawing list each draw with an outline, which must be the same."""
    state = zm.figure_state(S)
    by_state = zg.figure_ops(state, zg.compute_layout(state, S["export"]["panelH"]))
    assert by_state == zg.figure_ops(S, zm.figure_layout(S))
    return {op["role"] for op in by_state if "outline" in op}


def test_what_outline_on_says_is_what_is_drawn():
    """The Style line says Outline On, so a new stain figure's white label is not lost on bright DIC (spec 7.6)."""
    S = zm.set_typed_scale(placed_b1(), "w1", 0.5)
    assert _outlined_roles(S) == {"label", "scalebar", "scaletext"}
    S["style"]["scale"]["outline"] = False
    assert _outlined_roles(S) == {"label"}
    S["style"]["label"]["outline"] = False
    assert _outlined_roles(S) == set()
    assert _outlined_roles(zm.set_typed_scale(place(new_figure(), [dic()]), "w1", 0.5)) == set()


def test_channels_layout_is_not_built_yet_and_says_so():
    with pytest.raises(NotImplementedError, match="Delivery 2"):
        panels(set_table(placed_b1(), layout=zm.LAYOUT_CHANNELS))


# --- alignment -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("build, channel_id, text", [
    (placed_b1, DIC_ID, "Reference"),
    (placed_b1, HOECHST_ID, "Aligned: 29, 23 px (27 Of 28 Regions)"),
    (lambda: zm.set_by_hand(placed_b1(), HOECHST_ID, (12, -4)), HOECHST_ID, "Set By Hand: 12, -4 px"),
    (lambda: zm.try_best_match(refused_f1(), HOECHST_ID), HOECHST_ID, "Best Match: 41, -3 px (5 Of 12 Regions)"),
    (lambda: zm.use_no_offset(refused_f1(), HOECHST_ID), HOECHST_ID, "No Offset: Not Aligned"),
    (refused_f1, HOECHST_ID, "Could Not Align"),
    (lambda: place(new_figure(), [dic(), hoechst()]), HOECHST_ID, "Not Checked"),
])
def test_channel_states_read_as_the_design_table(build, channel_id, text):
    assert text_of(build(), channel_id) == text


def test_a_saved_offset_reads_from_experiment():
    S = placed_b1()
    channel(S, HOECHST_ID).update(how=zm.HOW_FROM_EXPERIMENT, offset=[68, 31])
    assert text_of(S, HOECHST_ID) == "From Experiment: 68, 31 px"


def test_a_refused_channel_offers_its_three_choices_in_order():
    state = figure_status(refused_f1()).channel_states[HOECHST_ID]
    assert state["actions"] == ["Try 41, -3", "Check By Eye", "Use No Offset"] and "5 Of 12" in state["reason"]


def test_try_is_not_offered_at_the_search_limit_or_with_no_offset():
    at_limit = pair(new_figure(), "F1", refused_result(at_limit=True))
    assert figure_status(at_limit).channel_states[HOECHST_ID]["actions"] == ["Check By Eye", "Use No Offset"]
    with pytest.raises(Refused):
        zm.try_best_match(at_limit, HOECHST_ID)
    no_offset = pair(new_figure(), "F1", {**refused_result(), "offset": None})
    assert figure_status(no_offset).channel_states[HOECHST_ID]["actions"] == ["Check By Eye", "Use No Offset"]


def test_a_refused_offset_is_not_drawn_until_someone_chooses_it():
    S = refused_f1()
    assert channel(S, HOECHST_ID)["offset"] == [0, 0]
    assert channel(zm.try_best_match(S, HOECHST_ID), HOECHST_ID)["offset"] == [41, -3]


def test_a_hand_offset_keeps_the_aligners_number_beside_it():
    c = channel(zm.set_by_hand(placed_b1(), HOECHST_ID, (12, -4)), HOECHST_ID)
    assert c["how"] == "Set By Hand" and c["offset"] == [12, -4] and c["aligner"]["offset"] == [29, 23]


def test_the_reference_has_no_offset_to_set():
    for op in (lambda S: zm.set_by_hand(S, DIC_ID, (1, 1)), lambda S: zm.use_no_offset(S, DIC_ID)):
        with pytest.raises(Refused):
            op(placed_b1())
    assert apply_alignment(placed_b1(), "dic-B1", "dic-B1", ok_result(), channel_id=DIC_ID) is None


def test_align_again_on_ok_is_a_new_number_and_a_refused_rerun_changes_nothing():
    S = placed_b1()
    again = channel(apply_alignment(S, "stain-B1", "dic-B1", ok_result((30, 22))), HOECHST_ID)
    assert again["offset"] == [30, 22] and again["aligner"]["stain_sha"] == "stain-B1"
    assert apply_alignment(S, "stain-B1", "dic-B1", refused_result()) == S
    h = History(S)
    assert not h.commit(apply_alignment(S, "stain-B1", "dic-B1", refused_result()))


def test_a_result_awaited_is_taken_even_when_refused():
    S = place(new_figure(), [dic(), hoechst()])
    c = channel(apply_alignment(S, "stain-B1", "dic-B1", refused_result()), HOECHST_ID)
    assert c["how"] == "Could Not Align" and c["aligner"]["offset"] == [41, -3]


def test_a_saved_zero_offset_takes_the_aligners_answer():
    S = placed_b1()
    channel(S, HOECHST_ID).update(how=zm.HOW_FROM_EXPERIMENT, offset=[0, 0])
    assert channel(apply_alignment(S, "stain-B1", "dic-B1", refused_result()), HOECHST_ID)["how"] == "Could Not Align"


def test_a_result_for_the_right_stain_under_another_reference_is_dropped():
    S = move_channel(hand_set_b1(), HOECHST_ID, OTHER_WELL)
    assert apply_alignment(S, "stain-B1", "dic-B1", ok_result()) is None
    assert channel(apply_alignment(S, "stain-B1", "dic-B2", ok_result()), HOECHST_ID)["how"] == "Aligned"


def test_an_attribute_style_result_is_taken_too():
    result = SimpleNamespace(**ok_result(), stain_sha="ignored", dic_sha="ignored")
    c = channel(apply_alignment(placed_b1(), "stain-B1", "dic-B1", result), HOECHST_ID)
    assert c["aligner"]["inliers"] == 27 and c["aligner"]["stain_sha"] == "stain-B1"


@pytest.mark.parametrize("build, how, offset", [
    (lambda: zm.set_by_hand(pair(placed_b1()), SECOND_COPY, (12, -4)), zm.HOW_BY_HAND, [12, -4]),
    (lambda: zm.use_no_offset(pair(placed_b1()), SECOND_COPY), zm.HOW_NO_OFFSET, [0, 0]),
    (lambda: zm.try_best_match(pair(placed_b1(), "B1", refused_result()), SECOND_COPY), zm.HOW_BEST_MATCH, [41, -3]),
])
@pytest.mark.parametrize("asked", [{"channel_id": HOECHST_ID}, {}])
def test_align_again_on_one_copy_of_a_pair_leaves_a_choice_on_the_other(build, how, offset, asked):
    S = apply_alignment(build(), "stain-B1", "dic-B1", ok_result((30, 22)), **asked)
    assert channel(S, HOECHST_ID)["offset"] == [30, 22] and channel(S, HOECHST_ID)["how"] == zm.HOW_ALIGNED
    assert (channel(S, SECOND_COPY)["how"], channel(S, SECOND_COPY)["offset"]) == (how, offset)


def test_align_again_on_a_channel_touches_only_it_and_its_answer_stands():
    S = pair(placed_b1())
    again = apply_alignment(S, "stain-B1", "dic-B1", ok_result((30, 22)), channel_id=SECOND_COPY)
    assert channel(again, HOECHST_ID)["offset"] == [29, 23] and channel(again, SECOND_COPY)["offset"] == [30, 22]
    hand = zm.set_by_hand(S, SECOND_COPY, (12, -4))
    assert channel(apply_alignment(hand, "stain-B1", "dic-B1", ok_result((30, 22)), channel_id=SECOND_COPY),
                   SECOND_COPY)["how"] == zm.HOW_ALIGNED


def test_a_choice_made_while_a_job_ran_stands_when_it_lands():
    S = zm.set_by_hand(refused_f1(), HOECHST_ID, (40, -2))
    c = channel(apply_alignment(S, "stain-F1", "dic-F1", ok_result((1, 1))), HOECHST_ID)
    assert (c["how"], c["offset"]) == (zm.HOW_BY_HAND, [40, -2])


def test_a_saved_offset_is_measured_again_only_when_asked():
    S = placed_b1()
    channel(S, HOECHST_ID).update(how=zm.HOW_FROM_EXPERIMENT, offset=[68, 31])
    assert channel(apply_alignment(S, "stain-B1", "dic-B1", ok_result((1, 1))), HOECHST_ID)["offset"] == [68, 31]
    asked = channel(apply_alignment(S, "stain-B1", "dic-B1", ok_result((1, 1)), channel_id=HOECHST_ID), HOECHST_ID)
    assert (asked["how"], asked["offset"]) == (zm.HOW_ALIGNED, [1, 1])


def test_an_ok_lands_on_a_copy_still_refused_and_a_refused_rerun_on_a_channel_only_reports():
    S = pair(placed_b1(), "B1", refused_result())
    assert channel(apply_alignment(S, "stain-B1", "dic-B1", ok_result((30, 22))), SECOND_COPY)["how"] == zm.HOW_ALIGNED
    assert apply_alignment(S, "stain-B1", "dic-B1", refused_result(), channel_id=SECOND_COPY) == S


def test_align_again_for_a_channel_no_longer_on_the_pair_is_dropped():
    S = move_channel(hand_set_b1(), HOECHST_ID, OTHER_WELL)
    assert apply_alignment(S, "stain-B1", "dic-B1", ok_result(), channel_id=HOECHST_ID) is None
    assert apply_alignment(S, "stain-B1", "dic-B2", ok_result(), channel_id="c99") is None


def test_treat_as_same_field_is_offered_recorded_and_lets_the_confirmed_refusal_land():
    S = d1_waiting_for_a_yes()
    state = figure_status(S).channel_states[HOECHST_ID]
    assert state["text"] == "Could Not Align" and state["actions"] == ["Treat As Same Field", "Check By Eye",
                                                                       "Use No Offset"]
    assert not channel(S, HOECHST_ID)["same_field"]
    S = zm.treat_as_same_field(S, HOECHST_ID)
    c = channel(S, HOECHST_ID)
    assert c["same_field"] and c["how"] == zm.HOW_NOT_CHECKED and c["aligner"] is None and needs_aligner(c)
    assert json.loads(json.dumps(S)) == S
    assert figure_status(S).channel_states[HOECHST_ID]["actions"] == ["Check By Eye", "Use No Offset"]
    S = apply_alignment(S, "stain-D1", "dic-D1", {**refused_result((63, 150)), "inliers": 6, "tiles": 13},
                        channel_id=HOECHST_ID)
    state = figure_status(S).channel_states[HOECHST_ID]
    assert state["text"] == "Could Not Align" and state["actions"] == ["Try 63, 150", "Check By Eye", "Use No Offset"]
    assert channel(S, HOECHST_ID)["same_field"]
    assert text_of(zm.try_best_match(S, HOECHST_ID), HOECHST_ID) == "Best Match: 63, 150 px (6 Of 13 Regions)"


def test_a_confirmed_ok_is_aligned_and_keeps_the_record_of_the_yes():
    S = zm.treat_as_same_field(d1_waiting_for_a_yes(), HOECHST_ID)
    c = channel(apply_alignment(S, "stain-D1", "dic-D1", ok_result((63, 150))), HOECHST_ID)
    assert c["how"] == zm.HOW_ALIGNED and c["offset"] == [63, 150] and c["same_field"]


def test_a_stain_placed_unmeasured_with_a_size_needing_a_yes_is_offered_it_too():
    S = place(new_figure(), [dic("D1", shape=D1_DIC), hoechst("D1", shape=D1_HOECHST)])
    assert figure_status(S).channel_states[HOECHST_ID]["actions"][0] == "Treat As Same Field"


@pytest.mark.parametrize("build", [
    refused_f1,
    lambda: pair(new_figure(), "F1", {**refused_result(), "offset": None}),
    lambda: place(new_figure(), [hoechst(shape=D1_DIC), _file("P5_B1_Green", "g", "stain", 1, shape=D1_HOECHST)]),
    lambda: zm.treat_as_same_field(d1_waiting_for_a_yes(), HOECHST_ID),
    lambda: zm.set_by_hand(d1_waiting_for_a_yes(), HOECHST_ID, (1, 1)),
    lambda: place(new_figure(), [dic("D1", shape=D1_DIC), hoechst("D1", shape=D1_HOECHST)],
                  {("stain-D1", "dic-D1"): refused_result()}),
], ids=["fits", "fits, nothing measured", "no DIC to confirm against", "already confirmed", "Herb chose", "measured"])
def test_treat_as_same_field_is_only_for_a_size_that_still_needs_a_yes(build):
    S = build()
    c = next(c for w in S["wells"] for c in w["channels"] if c["id"] != w["reference"])
    assert "Treat As Same Field" not in figure_status(S).channel_states[c["id"]]["actions"]
    with pytest.raises(Refused):
        zm.treat_as_same_field(S, c["id"])


def test_a_move_takes_the_yes_away_with_the_old_frame():
    S = place(zm.treat_as_same_field(d1_waiting_for_a_yes(), HOECHST_ID), [dic("B2", shape=D1_DIC)])
    assert not channel(move_channel(S, HOECHST_ID, OTHER_WELL), HOECHST_ID)["same_field"]
    assert not channel(move_channel(S, HOECHST_ID, None), HOECHST_ID)["same_field"]


# --- export refusal: one predicate -----------------------------------------------------------------------

@pytest.mark.parametrize("ticks", [{GRAY: True}, {HOECHST_KEY: True}])
def test_a_refused_channel_next_to_any_other_of_its_well_refuses(ticks):
    S = set_table(refused_f1(), show={GRAY: True, HOECHST_KEY: True, MERGED: False})
    assert export_refusal(S) == "Not Ready: F1 Alignment"
    S = set_table(refused_f1(), show={GRAY: False, HOECHST_KEY: False, MERGED: False, **ticks})
    assert export_refusal(S) is None


def test_not_checked_refuses_as_could_not_align_does():
    assert "B1" in export_refusal(place(new_figure(), [dic(), hoechst()]))


def test_a_refused_stain_left_out_of_merged_passes():
    S = refused_f1(); untick(S, HOECHST_KEY)
    assert export_refusal(S) is None


def test_the_refusal_holds_in_channels_too():
    assert export_refusal(set_table(refused_f1(), layout=zm.LAYOUT_CHANNELS)) == "Not Ready: F1 Alignment"


def test_a_refusal_names_every_well_and_a_well_at_fault_alone():
    S = pair(pair(pair(new_figure(), "F1", refused_result()), "B1"), "D1", refused_result())
    status = figure_status(S)
    assert status.not_ready == [("w1", "F1", "Alignment"), ("w7", "D1", "Alignment")] and not status.ready
    assert status.refusal == export_refusal(S) == "Not Ready: F1 Alignment, D1 Alignment"


def test_not_ready_says_which_of_two_wells_with_one_label_to_open():
    assert figure_status(pair(refused_f1(), "F1")).not_ready == [("w1", "F1 (Well 1)", "Alignment")]


def test_targets_ask_about_what_is_being_exported():
    S = set_table(refused_f1(), show={GRAY: True, HOECHST_KEY: True})
    assert export_refusal(S) is not None
    assert export_refusal(S, targets=[("w1", HOECHST_KEY)]) is None
    assert export_refusal(S, targets=[("w1", GRAY), ("w1", HOECHST_KEY)]) is not None
    assert export_refusal(S, targets=[("w1", MERGED)]) is not None


def test_nothing_to_draw_is_refused():
    assert export_refusal(new_figure()) == zm.NOTHING_TO_EXPORT and not figure_status(new_figure()).ready


def test_a_figure_past_the_268_megapixel_limit_is_refused():
    S = placed_b1()
    S["export"]["panelH"] = 20000
    assert "268 Megapixels" in export_refusal(S) and not figure_status(S).ready
    assert export_refusal(S, targets=[("w1", MERGED)]) is None     # One panel is not the whole figure.


@pytest.mark.parametrize("panel_h, refused", [(7877, False), (7878, True)])
def test_the_limit_falls_at_2_to_the_28_pixels(panel_h, refused):
    S = placed_b1()
    S["export"]["panelH"] = panel_h
    w, h = zm.figure_layout(S).figure
    assert (w * h > 2 ** 28) == refused and ("268 Megapixels" in (export_refusal(S) or "")) == refused


# --- scale -----------------------------------------------------------------------------------------------

def test_a_new_well_has_no_scale_and_does_not_inherit_a_typed_one():
    S = pair(zm.set_typed_scale(placed_b1(), "w1", 0.5), "B2")
    assert [w["scale"]["state"] for w in S["wells"]] == ["Typed", "None"]
    assert [p["um_per_px"] for p in panels(S) if p["level"] == 0] == [0.5, None]


@pytest.mark.parametrize("value", [None, 0, -1, float("nan"), float("inf"), 1e308])
def test_a_typed_value_that_is_not_positive_leaves_it_blank(value):
    S = zm.set_typed_scale(zm.set_typed_scale(placed_b1(), "w1", 0.5), "w1", value)
    assert S["wells"][0]["scale"]["state"] == "None" and S["wells"][0]["scale"]["um_per_px"] is None


@pytest.mark.parametrize("value", [float("inf"), 1e308, 1.1e6, 9e-7, 5e-324])
def test_a_typed_value_no_pixel_can_be_says_so_and_cannot_break_the_status(value):
    S = zm.set_typed_scale(placed_b1(), "w1", value)
    assert S["wells"][0]["scale"]["reason"] == f"{value:g} um/px Cannot Be A Pixel Size, So It Was Left Blank"
    assert figure_status(S).scale_lines == ["Scale: None On 1 Well"]


@pytest.mark.parametrize("value", [1e-6, 1e6])
def test_the_ends_of_what_a_pixel_can_be_are_kept_and_the_status_copes(value):
    S = zm.set_typed_scale(placed_b1(), "w1", value)
    assert S["wells"][0]["scale"]["um_per_px"] == value
    assert figure_status(S).scale_lines[0].startswith("Scale: B1 Typed")


def test_use_for_all_wells_applies_once_and_is_recorded_as_such():
    S = zm.use_for_all_wells(pair(zm.set_typed_scale(placed_b1(), "w1", 0.5), "B2"), "w1")
    assert [w["scale"]["um_per_px"] for w in S["wells"]] == [0.5, 0.5]
    assert S["wells"][1]["scale"]["how"] == "Use For All Wells" and S["wells"][0]["scale"]["how"] == "Typed"
    assert pair(S, "C1")["wells"][2]["scale"]["um_per_px"] is None


def test_use_for_all_wells_with_nothing_typed_refuses_rather_than_blanking_the_rest():
    S = pair(zm.set_typed_scale(placed_b1(), "w1", 0.5), "B2")
    with pytest.raises(Refused, match="Type A Pixel Size"):
        zm.use_for_all_wells(S, S["wells"][1]["id"])


def test_scale_lines_say_where_the_number_came_from_and_what_it_implies():
    status = figure_status(zm.set_typed_scale(placed_b1(), "w1", 0.5))
    assert status.scale_lines == ["Scale: B1 Typed 0.5 um/px, Whole Image 0.6 x 0.5 mm"]
    assert status.section_headers["Scale Bar"] == "B1 Typed 0.5 um/px, Whole Image 0.6 x 0.5 mm"
    assert status.scale_lines[0] in status.amber


def test_a_scale_of_the_design_example_reads_as_the_design_has_it():
    file = PlacedFile(path="E:\\d\\P5_A2_x.tif", size=1, mtime_ns=1, sha256="a", kind="gray", plane=0,
                      shape=(11275, 11576), dtype="uint16", hists=[EVEN], value_range=RANGE)
    S = zm.set_typed_scale(place(new_figure(), [file]), "w1", 0.5895)
    assert figure_status(S).scale_lines == ["Scale: A2 Typed 0.5895 um/px, Whole Image 6.8 x 6.6 mm"]


def test_no_scale_is_amber_and_counted_like_the_mock_sheet():
    S = pair(placed_b1(), "B2")
    status = figure_status(S)
    assert status.scale_lines == ["Scale: None On 2 Wells"] and status.section_headers["Scale Bar"] == "None On 2 Wells"
    assert "Scale: None On 2 Wells" in status.amber
    assert figure_status(placed_b1()).scale_lines == ["Scale: None On 1 Well"]
    assert S["wells"][0]["scale"]["reason"]


def test_mixed_scales_say_each():
    S = zm.use_for_all_wells(pair(zm.set_typed_scale(placed_b1(), "w1", 0.5), "B2"), "w1")
    S = pair(S, "C1")
    assert figure_status(S).scale_lines == ["Scale: 2 Wells Typed 0.5 um/px, B1 Whole Image 0.6 x 0.5 mm",
                                            "Scale: None On 1 Well"]


def test_a_measured_scale_is_not_amber():
    S = placed_b1()
    S["wells"][0]["scale"] = {"state": zm.SCALE_MEASURED, "um_per_px": 0.5, "how": "landmark_fit"}
    status = figure_status(S)
    assert status.scale_lines == ["Scale: B1 Measured 0.5 um/px, Whole Image 0.6 x 0.5 mm"] and status.amber == []


def test_a_well_with_a_typed_scale_comes_before_a_measured_one_in_the_export_check():
    S = zm.set_typed_scale(pair(placed_b1(), "B2"), OTHER_WELL, 0.25)
    S["wells"][0]["scale"] = {"state": zm.SCALE_MEASURED, "um_per_px": 0.5, "how": "landmark_fit"}
    status = figure_status(S)
    assert status.scale_lines == ["Scale: B2 Typed 0.25 um/px, Whole Image 0.3 x 0.2 mm",
                                  "Scale: B1 Measured 0.5 um/px, Whole Image 0.6 x 0.5 mm"]
    assert status.check_lines[1] == status.scale_lines[0]


def test_a_bar_that_does_not_fit_is_named_by_row_and_panel():
    S = zm.set_typed_scale(placed_b1(), "w1", 0.5)
    S["style"]["scale"].update(mode="manual", lengthUm=1e6, panels=[0, 3])
    assert figure_status(S).notes == ["A Bar This Long Does Not Fit B1 Panel 1, B1 Panel 4, So It Is Not Drawn There. "
                                      "Enter A Shorter Length."]
    S["style"]["scale"]["lengthUm"] = 5      # 12 px on panel 1 to the pixel. A length of 1 would be 2.4, which owes a note of its own.
    assert figure_status(S).notes == []


# --- contrast --------------------------------------------------------------------------------------------

def _dim(label="B2"):
    """A Hoechst whose own Auto differs from EVEN's: over the 1000 values from 2000 it opens on 2000 To 2998, before any
    sharing, and a percentile lands on a value by hand here too."""
    h = np.zeros(65536)
    h[2000:3000] = 1.0
    return hoechst(label, hists=[EVEN, EVEN, h])


def test_a_stain_opens_shared_with_the_first_well_of_its_key():
    S = place(placed_b1(), [dic("B2"), _dim()])
    stains = [c for w in S["wells"] for c in w["channels"] if c["role"] == zc.ROLE_STAIN]
    assert stains[1]["contrast"]["min"] != stains[0]["contrast"]["min"]
    assert zm.resolved_contrast(S, stains[1]) == zm.resolved_contrast(S, stains[0]) == S["shared"][HOECHST_KEY]
    assert S["shared"][HOECHST_KEY]["min"] == [159] and S["shared"][HOECHST_KEY]["auto"]


def test_a_channel_opens_on_the_figures_auto_percentiles():
    S = new_figure()
    S["autoPct"] = [1, 99]
    contrast = place(S, [dic()])["wells"][0]["channels"][0]["contrast"]
    assert (contrast["min"], contrast["max"]) == ([698], [59400])      # 1% and 99% of the 59900 values from 100.


def test_removing_the_first_well_lets_an_auto_contrast_follow_and_a_hand_one_stay():
    S = place(placed_b1(), [dic("B2"), _dim()])
    dim_min = channel(S, "c6")["contrast"]["min"]
    assert remove_well(S, "w1")["shared"][HOECHST_KEY]["min"] == dim_min
    S["shared"][HOECHST_KEY].update(min=[7], auto=False)
    assert remove_well(S, "w1")["shared"][HOECHST_KEY]["min"] == [7]


def test_a_pooled_contrast_does_not_follow_the_first_well():
    S = place(placed_b1(), [dic("B2"), _dim()])
    S["contrastSource"] = "pooled"
    assert remove_well(S, "w1")["shared"][HOECHST_KEY]["min"] == [159]


def test_an_auto_contrast_stays_put_while_its_first_channel_does():
    S = placed_b1()
    S["shared"][HOECHST_KEY]["min"] = [5]     # What pressing Auto at new percentiles would leave.
    assert place(S, [dic("B2"), _dim()])["shared"][HOECHST_KEY]["min"] == [5]


def test_following_the_first_well_keeps_gamma_and_invert():
    S = place(placed_b1(), [dic("B2"), _dim()])
    S["shared"][HOECHST_KEY].update(gamma=2, invert=True)
    follows = remove_well(S, "w1")["shared"][HOECHST_KEY]
    assert follows["gamma"] == 2 and follows["invert"] and follows["min"] == channel(S, "c6")["contrast"]["min"]


def test_an_unshared_key_is_one_group_per_channel_and_each_keeps_its_own():
    S = place(placed_b1(), [dic("B2"), _dim()])
    assert sorted(map(len, zm.contrast_groups(S))) == [2, 2]
    S["unshared"].append(HOECHST_KEY)
    assert sorted(map(len, zm.contrast_groups(S))) == [1, 1, 2]
    assert zm.resolved_contrast(S, channel(S, "c6")) == channel(S, "c6")["contrast"]


def test_a_min_is_white_file_opens_inverted_on_its_own_key():
    c = place(new_figure(), [dic(min_is_white=True)])["wells"][0]["channels"][0]
    assert c["contrast"]["invert"] and c["contrast_key"] == f"{GRAY}:uint16:white"


def test_contrast_line_for_one_well_and_for_several():
    assert figure_status(placed_b1()).contrast_lines == ["Contrast: Hoechst 159 To 59940, Gamma 1"]
    S = pair(placed_b1(), "B2")
    status = figure_status(S)
    assert status.contrast_lines == ["Contrast: Hoechst Same In All Wells, Gamma 1"] and status.amber == [
        "Scale: None On 2 Wells"]
    assert status.section_headers["Contrast"] == "Hoechst 159 To 59940, Shared By 2"


def test_a_range_that_differs_across_one_stain_names_wells_and_values_in_amber():
    S = place(placed_b1(), [dic("B2"), _dim()])
    S["unshared"].append(HOECHST_KEY)
    lo, hi = channel(S, "c6")["contrast"]["min"][0], channel(S, "c6")["contrast"]["max"][0]
    line = f"Contrast: Hoechst Differs: B1 159 To 59940, B2 {lo:g} To {hi:g}"
    status = figure_status(S)
    assert status.contrast_lines == [line] and line in status.amber
    assert "Shared By" not in status.section_headers["Contrast"]


def test_gamma_on_a_stain_is_amber_and_on_gray_is_not():
    S = pair(placed_b1(), "B2")
    S["shared"][HOECHST_KEY]["gamma"] = 1.5
    line = "Contrast: Hoechst Same In All Wells, Gamma 1.5"
    assert figure_status(S).contrast_lines == [line] and line in figure_status(S).amber
    S = place(new_figure(), [dic()])
    S["shared"][f"{GRAY}:uint16"]["gamma"] = 1.5
    status = figure_status(S)
    assert status.contrast_lines == ["Contrast: DIC 159 To 59940, Gamma 1.5"]
    assert status.contrast_lines[0] not in status.amber


def test_a_stain_that_differs_comes_before_one_that_matches_in_the_export_check():
    dim = np.zeros(65536)
    dim[2000:3000] = 1.0
    S = place(new_figure(), [dic("B1"), hoechst("B1"), _file("P5_B1_Green", "g1", "stain", 1)])
    S = place(S, [dic("B2"), hoechst("B2"), _file("P5_B2_Green", "g2", "stain", 1, hists=[EVEN, dim, EVEN])])
    S["unshared"].append("green:stain:uint16")
    status = figure_status(S)
    assert [line.split(" Differs")[0] for line in status.contrast_lines] == [
        "Contrast: Green", "Contrast: Hoechst Same In All Wells, Gamma 1"]
    assert status.check_lines[2] == status.contrast_lines[0]


def test_a_stain_not_drawn_says_nothing():
    S = pair(placed_b1(), "B2"); untick(S, HOECHST_KEY)
    S["shared"][HOECHST_KEY]["gamma"] = 1.5
    assert figure_status(S).contrast_lines == ["Contrast: DIC Same In All Wells, Gamma 1"]


def test_a_min_is_white_file_is_said_once_it_is_drawn():
    S = place(new_figure(), [dic(min_is_white=True)])
    assert figure_status(S).notes == ["These Files Say Min Is White, So They Open Inverted: B1 DIC"]


def test_a_finished_overlay_reads_all_three_planes():
    S = place(new_figure(), [overlay()])
    key = "3:uint16"
    assert figure_status(S).contrast_lines == ["Contrast: Overlay 159 To 59940, Gamma 1"]
    S["shared"][key].update(min=[1, 2, 3], max=[4, 5, 6], linked=False)
    assert figure_status(S).contrast_lines == ["Contrast: Overlay 1, 2, 3 To 4, 5, 6, Gamma 1"]


def _sparse(label, zero, at_100, at_maximum):
    """A Hoechst of ``zero`` exact zeros and the rest in two bins, so its shares can be read off by hand."""
    h = np.zeros(65536)
    h[0], h[100], h[65535] = zero, at_100, at_maximum
    return hoechst(label, hists=[EVEN, EVEN, h])


def test_a_sparse_stain_shows_numbers_only():
    S = place(new_figure(), [dic(), _sparse("B1", 99000, 410, 590)], {("stain-B1", "dic-B1"): ok_result()})
    assert figure_status(S).channel_states[HOECHST_ID]["signal"] == "99.0% Exact Zero, 59% Of Signal At Maximum"
    assert figure_status(placed_b1()).channel_states[HOECHST_ID]["signal"] == ""


@pytest.mark.parametrize("zero, shown", [(89, False), (90, False), (91, True)])
def test_a_stains_numbers_show_only_above_90_percent_exact_zero(zero, shown):
    S = place(new_figure(), [dic(), _sparse("B1", zero, 100 - zero, 0)])
    assert bool(figure_status(S).channel_states[HOECHST_ID]["signal"]) == shown


def test_files_of_one_stain_fifty_points_apart_are_named_in_one_note():
    S = place(new_figure(), [dic("A1"), _sparse("A1", 10, 500, 490)], {("stain-A1", "dic-A1"): ok_result()})
    S = place(S, [dic("B1"), _sparse("B1", 99000, 410, 590)], {("stain-B1", "dic-B1"): ok_result()})
    assert "These Wells' Hoechst Files Differ: A1 1% Zero, B1 99% Zero" in figure_status(S).notes
    S = place(new_figure(), [dic("A1"), _sparse("A1", 490, 250, 260)], {("stain-A1", "dic-A1"): ok_result()})
    S = place(S, [dic("B1"), _sparse("B1", 980, 10, 10)], {("stain-B1", "dic-B1"): ok_result()})
    assert figure_status(S).notes == []     # 49 and 98 percent: 49 points apart.
    S = place(new_figure(), [dic("A1"), _sparse("A1", 25, 75, 0)], {("stain-A1", "dic-A1"): ok_result()})
    S = place(S, [dic("B1"), _sparse("B1", 75, 25, 0)], {("stain-B1", "dic-B1"): ok_result()})
    assert figure_status(S).notes == ["These Wells' Hoechst Files Differ: A1 25% Zero, B1 75% Zero"]    # Exactly 50.


def test_a_float_files_lowest_bin_is_not_exact_zero():
    h = np.zeros(65536)
    h[0], h[100] = 90, 10
    floats = replace(hoechst(hists=[EVEN, EVEN, h]), dtype="float32", value_range=(0.5, 2.5))
    assert place(new_figure(), [floats])["wells"][0]["channels"][0]["zero_share"] == 0


def _panel_2_boxes(b1, b2):
    """B1 and B2 sharing a contrast, in panels 100 px high, so a box wider than 100 px is really reduced."""
    S = pair(placed_b1(), "B2")
    S["export"]["panelH"] = 100
    for well, width in zip(S["wells"], (b1, b2)):
        well["chain"][1].update(w=width, h=width)
    return S


def test_rows_sharing_contrast_at_different_reduction_get_one_note():
    assert figure_status(pair(placed_b1(), "B2")).notes == []
    assert figure_status(_panel_2_boxes(333, 200)).notes == ["Panel 2 Is Reduced Unevenly: B2 2.00 x, B1 3.33 x"]


@pytest.mark.parametrize("b1, b2, notes", [
    (200, 218, []),                                                     # 9% apart.
    (200, 222, ["Panel 2 Is Reduced Unevenly: B1 2.00 x, B2 2.22 x"]),  # 11% apart.
    (25, 34, []),                                                       # Both enlarged, so neither is reduced.
    (50, 105, []),                                                      # Enlarged beside 5% of reduction.
    (50, 150, ["Panel 2 Is Reduced Unevenly: B1 0.50 x, B2 1.50 x"]),   # Enlarged beside a real reduction.
])
def test_only_a_real_reduction_counts_and_it_must_differ_by_more_than_10_percent(b1, b2, notes):
    assert figure_status(_panel_2_boxes(b1, b2)).notes == notes


# --- the hidden stain, and the rest of the status --------------------------------------------------------

def test_a_stain_hidden_in_merged_is_said_only_above_5_percent_and_with_no_panel_of_its_own():
    S = placed_b1()
    line = "B1: Up To 24% Of Hoechst Reads As White In A Merged Panel"
    status = figure_status(S, hidden={("w1", HOECHST_KEY): 0.24})
    assert status.notes == [line] and status.hidden_wells == ["w1"]
    assert status.check_lines == ["Aligned: B1 29, 23 px (27 Of 28 Regions)", "Scale: None On 1 Well", line]
    assert line in status.amber
    status = figure_status(S, hidden={("w1", HOECHST_KEY): 0.05})
    assert status.notes == [] and status.hidden_wells == [] and status.check_lines[2].startswith("Contrast: Hoechst")
    status = figure_status(two_views_of_b1(), hidden={("w1", HOECHST_KEY): 0.24})
    assert status.notes == [] and status.hidden_wells == []


def test_a_well_hiding_two_stains_is_one_well_for_use_stain_on_top_and_the_first_line_is_the_one_said():
    S = place(new_figure(), [dic(), hoechst(), _file("P5_B1_Green", "g", "stain", 1)])
    status = figure_status(S, hidden={("w1", HOECHST_KEY): 0.24, ("w1", "green:stain:uint16"): 0.3})
    assert status.hidden_wells == ["w1"] and len(status.notes) == 2
    assert status.check_lines[2] == status.notes[0] and status.notes[1] not in status.amber


def test_an_amber_contrast_line_keeps_its_place_and_the_hidden_line_goes_to_the_page():
    """Spec 7.2 and 7.8: the Export Check names a gamma on a stain, on exactly the wells where a stain is hidden too."""
    S = placed_b1()
    S["shared"][HOECHST_KEY]["gamma"] = 1.5
    line = "B1: Up To 24% Of Hoechst Reads As White In A Merged Panel"
    status = figure_status(S, hidden={("w1", HOECHST_KEY): 0.24})
    assert status.check_lines[2].startswith("Contrast: Hoechst") and status.check_lines[2].endswith("Gamma 1.5")
    assert status.check_lines[2] in status.amber
    assert status.hidden_summary == [line] and line in status.amber and status.hidden_wells == ["w1"]


def test_a_range_that_differs_across_one_stain_is_not_pushed_out_by_a_hidden_line():
    S = pair(pair(new_figure(), "B1"), "B2")
    S["unshared"] = [HOECHST_KEY]
    S["wells"][0]["channels"][1]["contrast"]["max"] = [40000]
    w1, w2 = (well["id"] for well in S["wells"])
    status = figure_status(S, hidden={(w1, HOECHST_KEY): 0.2, (w2, HOECHST_KEY): 0.3})
    assert "Differs" in status.check_lines[2] and status.check_lines[2] in status.amber
    assert status.hidden_summary == ["B1, B2: Up To 30% Of Hoechst Reads As White In A Merged Panel"]


def test_the_export_check_is_at_most_three_lines_with_the_worst_first():
    status = figure_status(refused_f1())
    assert status.check_lines == ["Not Ready: F1 Alignment", "Scale: None On 1 Well",
                                  "Contrast: Hoechst 159 To 59940, Gamma 1"]
    assert "Not Ready: F1 Alignment" in status.amber
    status = figure_status(zm.try_best_match(refused_f1(), HOECHST_ID))
    assert status.check_lines[0] == "Best Match: F1 41, -3 px (5 Of 12 Regions)"
    assert status.check_lines[0] in status.amber
    status = figure_status(pair(zm.use_no_offset(refused_f1(), HOECHST_ID), "B1"))
    assert status.alignment_lines == ["No Offset: F1 Not Aligned", "Aligned: B1 29, 23 px (27 Of 28 Regions)"]
    assert status.check_lines[0] == "No Offset: F1 Not Aligned"


def test_alignment_lines_count_wells_that_are_fine_and_name_a_stain_only_when_they_must():
    assert figure_status(pair(placed_b1(), "B2")).alignment_lines == ["Aligned: 2 Wells"]
    S = place(new_figure(), [dic(), hoechst(), _file("P5_B1_Green", "g", "stain", 1)],
              {("stain-B1", "dic-B1"): ok_result(), ("g", "dic-B1"): ok_result((1, 2))})
    assert figure_status(S).alignment_lines == ["Aligned: B1 Hoechst 29, 23 px (27 Of 28 Regions)",
                                                "Aligned: B1 Green 1, 2 px (27 Of 28 Regions)"]
    assert figure_status(place(new_figure(), [dic()])).alignment_lines == []


def test_a_well_in_trouble_says_so_and_a_lone_well_says_nothing():
    status = figure_status(pair(refused_f1(), "B1"))
    assert status.well_states["w1"] == {"text": "Could Not Align", "trouble": True}
    assert status.well_states["w4"] == {"text": "Aligned", "trouble": False}
    assert figure_status(place(new_figure(), [dic()])).well_states["w1"] == {"text": "", "trouble": False}


def test_a_well_with_no_label_is_still_named():
    S = pair(new_figure(), "XY01", refused_result())
    assert S["wells"][0]["label"] == "" and export_refusal(S) == "Not Ready: Well 1 Alignment"
    S = zm.set_typed_scale(placed_b1(), "w1", 0.5)
    S["wells"][0]["label"] = ""
    S["style"]["scale"].update(mode="manual", lengthUm=1e6)
    assert figure_status(S).notes[0].startswith("A Bar This Long Does Not Fit Well 1 Panel 4,")


def test_every_section_header_carries_its_state():
    headers = figure_status(placed_b1()).section_headers
    assert set(headers) == {"Boxes", "Contrast", "Scale Bar", "Style", "Export Options"}
    assert headers["Boxes"] == "4 Panels, Aspect 1" and headers["Style"] == "Outline On"
    assert headers["Export Options"] == "600 DPI, Panel Height 1200 Px"
    assert figure_status(place(new_figure(), [dic()])).section_headers["Style"] == "Outline Off"


def test_an_empty_figure_has_a_status_and_no_lines():
    status = figure_status(new_figure())
    assert (status.scale_lines, status.contrast_lines, status.alignment_lines, status.notes) == ([], [], [], [])
    assert status.check_lines == [zm.NOTHING_TO_EXPORT] and status.section_headers["Contrast"] == ""


def test_status_works_in_channels_without_a_channels_layout():
    status = figure_status(set_table(pair(placed_b1(), "B2"), layout=zm.LAYOUT_CHANNELS))
    assert status.ready and status.alignment_lines == ["Aligned: 2 Wells"]


def test_the_page_says_a_hidden_stain_once_however_many_wells_and_the_legends_lines_stay():
    """Spec 7.2, one note per cause: the line is common on lightly hidden wells, and nine of them would push the table away."""
    S = pair(pair(new_figure(), "B1"), "B2")
    well_ids = [well["id"] for well in S["wells"]]
    hidden = {(well_ids[0], HOECHST_KEY): 0.2, (well_ids[1], HOECHST_KEY): 0.3}
    status = figure_status(S, hidden=hidden)
    assert status.hidden_summary == ["B1, B2: Up To 30% Of Hoechst Reads As White In A Merged Panel"]
    assert [note for note in status.notes if "Reads As White" in note] == status.hidden_lines and len(status.hidden_lines) == 2
    assert figure_status(S, hidden={(well_ids[0], HOECHST_KEY): 0.2}).hidden_summary == []


# --- the aligner's own words on the page ---------------------------------------------------------------

def _blobs(seed, shape=(600, 600), count=60):
    """Sparse soft spots, the least that gives the aligner something to say about each of its reasons."""
    import cv2
    rng = np.random.default_rng(seed)
    picture = np.zeros(shape, np.float32)
    picture[rng.integers(0, shape[0], count), rng.integers(0, shape[1], count)] = 1
    picture = cv2.GaussianBlur(picture, (0, 0), 6)
    return picture / picture.max() * 60000


def _the_aligners_reasons() -> list:
    """Its four reasons, from running it: a stand-in's would say nothing of how the real ones read."""
    from raman.imaging.fl_autoalign import estimate_fl_offset as measure
    stain = _blobs(1)
    return [measure(np.zeros((100, 100)), np.zeros((100, 100)))["reason"],
            measure(np.zeros((300, 300)), np.zeros((300, 300)))["reason"],
            measure(_blobs(2), stain)["reason"],
            measure(np.roll(stain, 66, axis=1), stain)["reason"]]


def test_the_aligners_own_reasons_read_in_title_case():
    reasons = _the_aligners_reasons()
    assert [reason.split()[0] for reason in reasons] == ["the", "no", "only", "the"], reasons     # Lower case, as it writes them.
    for reason in reasons:
        words = zm.reason_words(reason)
        assert not [word for word in words.split() if word.strip("(),.").lstrip("0123456789-")[:1].islower()
                    and "x" not in word], words
    assert "(100x100 Px)" in zm.reason_words(reasons[0])     # Its size keeps its x.
    assert "(Need" in zm.reason_words(reasons[2]) and "Pixel Search Window" in zm.reason_words(reasons[3])
