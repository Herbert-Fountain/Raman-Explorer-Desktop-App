"""Tests for zoom_caption — the Legend, the record, and how both travel in an exported file.

The figures are the model's own, from what a pass and the aligner would hand over, so what is expected here follows from
the design's sections 7.4 to 7.10. The only files read are ones these tests write, in a folder with spaces and ``&`` in
its name, since this repo's own path holds both (Review Focus 5).
"""
import ast
import json
import re
import struct
import zlib
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from raman.core import provenance
from raman.core.channel_merge import BLENDS
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session.test_zoom_model import (DIC_ID, HOECHST_ID, HOECHST_KEY, _file, channel,
                                           d1_waiting_for_a_yes, dic, hoechst, ok_result, overlay, pair, place,
                                           placed_b1, refused_f1, untick, use_no_offset)
from raman.session.zoom_caption import legend, read_record, record, tiff_description
from raman.session.zoom_model import new_figure, panels

# A made-up pixel size, for the arithmetic only. It is no claim about the instrument.
FIXTURE_UM_PER_PX = 0.5
COMMIT = "abc1234-dirty"

# 98.9% of the pixels at exact zero and 59% of the rest in the top bin, the shape of an October Hoechst export.
SPARSE = np.zeros(65536)
SPARSE[0], SPARSE[1000], SPARSE[65535] = 98900, 451, 649

PIXELS = np.zeros((4, 6, 3), np.uint8)
DIC_FILE, HOECHST_FILE = "E:\\d\\P5_B1_DIC.tif", "E:\\d\\P5_B1_Hoechst.tif"
HARD_FOLDER = "E:\\Raman & Fluorescence Data\\P5 wells"
HARD_NAME = "β-Actin & Live"


@pytest.fixture(autouse=True)
def _no_git_per_record(monkeypatch):
    """git takes about 0.1 s a call, and test_provenance holds what it returns."""
    monkeypatch.setattr(provenance, "git_commit_stamp", lambda: COMMIT)


def gray_figure():
    return place(new_figure(), [dic("A2")])


def sparse_hoechst_figure():
    return place(new_figure(), [dic(), hoechst(hists=[SPARSE] * 3)], {("stain-B1", "dic-B1"): ok_result()})


def no_offset_figure():
    return use_no_offset(refused_f1(), "F1")


def figure_named(name, **kw):
    return place(new_figure(), [dic(**kw), hoechst(name=name, **kw)], {("stain-B1", "dic-B1"): ok_result()})


def two_stains_no_dic():
    return place(new_figure(), [hoechst(), _file("P5_B1_Green", "green-B1", "stain", 1)])


def typed_figure(S=None):
    return zm.set_typed_scale(placed_b1() if S is None else S, "w1", FIXTURE_UM_PER_PX)


def with_gamma(S, channel_id):
    S["shared"][channel(S, channel_id)["contrast_key"]]["gamma"] = 2
    return S


def mirrored(S, flip_h=True, flip_v=False, rot=270):
    for well in S["wells"]:
        well["orientation"] = {"flip_h": flip_h, "flip_v": flip_v, "rot": rot}
    return S


def two_wells():
    return pair(pair(new_figure(), "B1"), "B2")


def ranges_differ():
    """Two wells of one stain, unshared, on different ranges."""
    S = two_wells()
    S["unshared"].append(HOECHST_KEY)
    channel(S, "c6")["contrast"]["max"] = [1000.0]
    return S


def dics_on_gammas(*gammas):
    """One well per gamma, each DIC on its own, so the value can differ from well to well."""
    S = new_figure()
    for label in ("B1", "B2", "B3")[:len(gammas)]:
        S = pair(S, label)
    S["unshared"].append(channel(S, DIC_ID)["contrast_key"])
    for well, gamma in zip(S["wells"], gammas):
        well["channels"][0]["contrast"]["gamma"] = gamma
    return S


def same_field_said_yes():
    S = zm.treat_as_same_field(d1_waiting_for_a_yes(), HOECHST_ID)
    return zm.apply_alignment(S, "stain-D1", "dic-D1", ok_result(), channel_id=HOECHST_ID)


def everything_true():
    """Three wells that between them make every disclosure true, to see how many sentences that takes."""
    S = pair(sparse_hoechst_figure(), "F1", {**ok_result(), "ok": False, "offset": [41, -3]})
    S = zm.use_no_offset(S, "c6")
    S = pair(S, "B2")
    S = zm.set_by_hand(S, "c9", (12, -4))
    return mirrored(with_gamma(typed_figure(S), HOECHST_ID))


def sentences(text):
    return re.split(r"(?<=\.)\s", text)


# --- the plan's tests ------------------------------------------------------------------------------------

def test_hoechst_floor_comes_first_and_only_when_true():
    assert legend(sparse_hoechst_figure()).startswith("Values Are As Exported")
    assert "Exported" not in legend(gray_figure())


def test_no_offset_is_disclosed_first():
    assert "Not Aligned" in legend(no_offset_figure()).split(".")[0]


def test_tiff_description_is_ascii_with_a_non_ascii_stain():
    S = figure_named("β-Actin")
    d = tiff_description(legend(S), record(S, panels(S), {}))
    assert d.isascii() and "um" in d


@pytest.fixture(params=["tiff", "png", "svg"])
def each_format(request):
    return request.param


@pytest.fixture
def hard_figure():
    return figure_named(HARD_NAME, folder=HARD_FOLDER)


@pytest.fixture
def RECORD(hard_figure):
    return record(hard_figure)


def write_with_record(tmp_path, fmt, rec, text="A Legend & Its Sentence."):
    folder = tmp_path / "a b & c"
    folder.mkdir(exist_ok=True)
    path = folder / f"figure.{fmt}"
    if fmt == "tiff":
        tifffile.imwrite(path, PIXELS, photometric="rgb", compression="lzw", metadata=None,
                         description=tiff_description(text, rec))
    elif fmt == "png":
        Image.fromarray(PIXELS).save(path, pnginfo=zcap.png_info(text, rec))
    else:
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm">'
                        f'{zcap.svg_metadata(text, rec)}<rect width="1" height="1"/></svg>', encoding="utf-8")
    return path


def test_record_round_trips_through_each_format(tmp_path, each_format, RECORD):
    path = write_with_record(tmp_path, each_format, RECORD)
    assert read_record(path)["id"] == RECORD["id"]


# --- Review Focus 5: a path holding spaces and &, and a stain name beyond ASCII ---------------------------

def test_a_hard_path_and_a_hard_stain_come_back_whole_from_each_format(tmp_path, each_format, hard_figure, RECORD):
    path = write_with_record(tmp_path, each_format, RECORD, legend(hard_figure))
    back = read_record(str(path))
    assert back == RECORD
    state = back["project"]["state"]
    assert state["wells"][0]["channels"][1]["name"] == HARD_NAME
    assert state["wells"][0]["channels"][1]["file"]["path"].startswith(HARD_FOLDER)


@pytest.mark.parametrize("name, folded", [
    ("β-Actin", "beta-Actin"), ("γ-H2AX", "gamma-H2AX"), ("5 µm Beads", "5 um Beads"), ("5 μm Beads", "5 um Beads"),
    ("Café", "Cafe"), ("Live–Dead", "Live\\u2013Dead"),
])
def test_the_description_folds_a_name_without_losing_it(name, folded):
    S = figure_named(name)
    d = tiff_description(legend(S), record(S))
    assert d.isascii() and folded in d.splitlines()[0]
    assert json.loads(d.splitlines()[-1])["project"]["state"]["wells"][0]["channels"][1]["name"] == name


# --- reading a record back -------------------------------------------------------------------------------

def _tiff_saying(description):
    return lambda path: tifffile.imwrite(path, PIXELS, photometric="rgb", metadata=None, description=description)


def _shaped_tiff(path):
    tifffile.imwrite(path, PIXELS, photometric="rgb")      # tifffile's default: its own JSON, with no "app" in it


def _tiff_with_a_damaged_tag(path):
    """ImageLength marked as text, so tifffile compares a string with a number: a TypeError, from inside it."""
    tifffile.imwrite(path, PIXELS, photometric="rgb", metadata=None)
    with tifffile.TiffFile(path) as tf:
        at = tf.pages[0].tags[257].offset
    data = bytearray(path.read_bytes())
    data[at + 2:at + 4] = struct.pack("<H", 2)
    path.write_bytes(data)


def _plain_png(path):
    info = PngInfo()
    info.add_itxt("Description", "A camera's own words")
    Image.fromarray(PIXELS).save(path, pnginfo=info)


def _png_with_corrupt_compressed_text(path):
    info = PngInfo()
    info.add(b"iTXt", b"Description\0\x01\0\0\0not zlib")
    Image.fromarray(PIXELS).save(path, pnginfo=info)


@pytest.mark.parametrize("name, write", [
    ("foreign.tif", _tiff_saying("ImageJ=1.53t\nimages=1")),
    ("shaped.tif", _shaped_tiff),
    # JSON on the last line, one key short of a record: Open would fail on either with a KeyError.
    ("only_an_id.tif", _tiff_saying('{"id": 7}')),
    ("only_the_app.tif", _tiff_saying(json.dumps({"app": zm.APP}))),
    ("plain.png", _plain_png),
    ("corrupt_text.png", _png_with_corrupt_compressed_text),
    ("plain.svg", lambda p: p.write_text('<svg xmlns="http://www.w3.org/2000/svg"><metadata>Words</metadata></svg>')),
    ("broken.svg", lambda p: p.write_text("<svg><metadata>")),
    ("bad_encoding.svg", lambda p: p.write_text('<?xml version="1.0" encoding="nonsense"?><svg/>')),   # LookupError
    ("not_really.tif", lambda p: p.write_bytes(b"not a tiff")),
    ("cut_to_2_bytes.tif", lambda p: p.write_bytes(b"II")),                                            # struct.error
    ("damaged_tag.tif", _tiff_with_a_damaged_tag),
    ("not_really.png", lambda p: p.write_bytes(b"not a png")),
    ("figure.jpg", lambda p: p.write_bytes(b"a kind that carries none")),
])
def test_a_file_with_no_record_says_none(tmp_path, name, write):
    write(tmp_path / name)
    assert read_record(tmp_path / name) is None


def test_a_missing_file_is_not_a_file_with_no_record(tmp_path):
    with pytest.raises(OSError):
        read_record(tmp_path / "gone.png")


def test_another_description_ahead_of_it_does_not_hide_the_record(tmp_path, RECORD):
    """A TIFF may hold several, and tifffile adds its own unless told not to, so the record may be any of them."""
    path = tmp_path / "f.TIF"
    tifffile.imwrite(path, PIXELS, photometric="rgb", description="Another program's words")
    with tifffile.TiffFile(path, mode="r+") as tf:
        _, shaped = [tag for tag in tf.pages[0].tags if tag.code == 270]
        shaped.overwrite(tiff_description("A Legend.", RECORD))
        assert tf.pages[0].description == "Another program's words"
    assert read_record(path) == RECORD


def test_another_metadata_ahead_of_it_does_not_hide_the_record(tmp_path, RECORD):
    path = tmp_path / "f.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg"><metadata>Words</metadata>'
                    f'{zcap.svg_metadata("A Legend.", RECORD)}</svg>', encoding="utf-8")
    assert read_record(path) == RECORD


def test_another_png_text_ahead_of_it_does_not_hide_the_record(tmp_path, RECORD):
    info = PngInfo()
    info.add_itxt("Description", "A camera's own words")
    info.add_itxt("Description", zcap._embedded("A Legend.", RECORD))
    Image.fromarray(PIXELS).save(tmp_path / "f.png", pnginfo=info)
    assert read_record(tmp_path / "f.png") == RECORD


def test_the_svg_metadata_is_ascii_and_keeps_the_name(hard_figure, RECORD):
    """So it means the same in any encoding the SVG around it declares."""
    element = zcap.svg_metadata(legend(hard_figure), RECORD)
    assert element.isascii() and "&#946;-Actin" in element


def test_a_png_past_pillows_limit_still_gives_its_record(tmp_path, RECORD):
    """The figure's limit is 268 Mpx and Pillow refuses past 179 Mpx, so reading its own export must not need Pillow."""
    path = write_with_record(tmp_path, "png", RECORD)
    data = bytearray(path.read_bytes())
    data[16:24] = struct.pack(">II", 16000, 16000)
    data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])))
    path.write_bytes(data)
    with pytest.raises(Image.DecompressionBombError):
        Image.open(path)
    assert read_record(path) == RECORD


def test_a_png_another_program_compressed_still_gives_its_record(tmp_path, RECORD):
    text = zcap.png_info("A Legend.", RECORD).chunks[0][1].split(b"\0", 3)[3].lstrip(b"\0")
    info = PngInfo()
    info.add_itxt("Description", text.decode("utf-8"), zip=True)
    Image.fromarray(PIXELS).save(tmp_path / "f.png", pnginfo=info)
    assert read_record(tmp_path / "f.png") == RECORD


# --- the Legend ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("phrase, make", [
    ("Contrast: Hoechst 159 To 59940, Gamma 2", lambda: with_gamma(placed_b1(), HOECHST_ID)),
    ("DIC Gamma 2", lambda: with_gamma(placed_b1(), DIC_ID)),
    ("Overlay Gamma 2", lambda: with_gamma(place(new_figure(), [overlay()]), "c2")),
    ("Set By Hand: 12, -4 px On B1", lambda: zm.set_by_hand(placed_b1(), HOECHST_ID, (12, -4))),
    ("The Aligner Said 29, 23", lambda: zm.set_by_hand(placed_b1(), HOECHST_ID, (12, -4))),
    ("Best Match: 41, -3 px (5 Of 12 Regions) On F1", lambda: zm.try_best_match(refused_f1(), HOECHST_ID)),
    ("No Offset: Same File Size On", two_stains_no_dic),
    ("Treated As Same Field: D1 Hoechst", same_field_said_yes),
    ("B1 Typed 0.5 um/px, Whole Image 0.6 x 0.5 mm", typed_figure),
    ("Hoechst Differs", ranges_differ),
    ("Are Mirrored And Turned 270 Degrees", lambda: mirrored(two_wells())),
    ("B1 Is Flipped", lambda: mirrored(placed_b1(), flip_h=False, flip_v=True, rot=0)),
])
def test_each_disclosure_only_when_true(phrase, make):
    assert phrase in legend(make())
    assert phrase not in legend(placed_b1())


@pytest.mark.parametrize("gammas, said", [
    ((2, 0.5), "B1 DIC Gamma 2. B2 DIC Gamma 0.5. "),       # The first value must not stand for both,
    ((1, 0.5), "B2 DIC Gamma 0.5. "),                       # nor one well's for all of them.
    ((2, 2), "DIC Gamma 2. "),                              # All alike names no well,
    ((1, 1), ""),                                           # and a plain curve is not said.
    ((2, 2, 0.5), "B1, B2 DIC Gamma 2. B3 DIC Gamma 0.5. "),
])
def test_a_gamma_that_differs_across_a_dic_says_which_well(gammas, said):
    wells = ", ".join(("B1", "B2", "B3")[:len(gammas)])
    assert legend(dics_on_gammas(*gammas)).startswith(f"{said}{wells} Show ")


def test_a_refused_figure_says_so_first_should_it_ever_be_copied():
    assert legend(refused_f1()).startswith("Not Ready: F1 Alignment")


def test_no_offset_goes_ahead_of_the_floor_when_both_are_true():
    text = legend(zm.use_no_offset(sparse_hoechst_figure(), HOECHST_ID))
    assert "Not Aligned" in text.split(".")[0] and "Values Are As Exported" in text


def test_the_floor_goes_ahead_of_the_other_contrast_disclosures():
    assert legend(with_gamma(sparse_hoechst_figure(), HOECHST_ID)).startswith("Values Are As Exported")


def test_the_floor_states_its_numbers():
    assert "B1 Hoechst 98.9% Exact Zero, 59% Of Signal At Maximum" in legend(sparse_hoechst_figure())


def test_the_floor_is_not_claimed_for_a_stain_nothing_draws():
    S = sparse_hoechst_figure(); untick(S, HOECHST_KEY)
    assert "Exported" not in legend(S)


def test_the_number_merged_hides_is_handed_in_and_stated():
    wanted = "B1: Up To 24% Of Hoechst Reads As White In A Merged Panel"
    assert wanted in legend(placed_b1(), hidden={("w1", HOECHST_KEY): 0.24})
    assert "Reads As White" not in legend(placed_b1())


def test_a_saved_well_states_its_orientation_even_when_it_is_plain():
    S = placed_b1()
    S["wells"][0]["source"] = {"kind": "experiment"}
    assert "B1 Is Not Mirrored Or Turned" in legend(S)


@pytest.mark.parametrize("make, count", [(gray_figure, 3), (no_offset_figure, 4), (everything_true, 5)])
def test_three_to_five_sentences_however_much_is_true(make, count):
    assert len(sentences(legend(make()))) == count


def test_every_disclosure_survives_the_sentence_limit():
    text = legend(everything_true(), hidden={("w1", HOECHST_KEY): 0.24})
    for phrase in ("Not Aligned", "Values Are As Exported", "Gamma 2", "Set By Hand", "Typed", "24% Of Hoechst",
                   "Mirrored"):
        assert phrase in text
    assert len(sentences(text)) == 5


def test_it_ends_on_what_is_left_to_complete_and_the_id_of_its_record():
    S = placed_b1()
    wanted = f"To Complete: Exposure, Filter Set. Record {record(S)['id']}."
    assert legend(S).endswith(wanted)
    assert legend(json.loads(json.dumps(S)), panels(S)).endswith(wanted)        # reopened, so export again agrees
    assert not legend(typed_figure(S)).endswith(wanted)                          # a changed figure is another record


def test_an_edit_the_panels_do_not_show_is_still_another_record():
    assert record(with_gamma(placed_b1(), HOECHST_ID))["id"] != record(placed_b1())["id"]


def test_one_views_legend_keeps_to_that_view_and_names_that_views_record():
    S = zm.set_table(with_gamma(placed_b1(), HOECHST_ID), show={zc.ROLE_GRAY: True})
    one = [p for p in panels(S) if p["view"] == zc.ROLE_GRAY]
    assert "Gamma" in legend(S) and "Gamma" not in legend(S, one)
    assert legend(S, one).endswith(f"Record {record(S, one)['id']}.")
    assert record(S, one)["id"] != record(S)["id"]


def test_it_says_what_is_shown_and_how_merged_was_made():
    assert "A2 Shows DIC At 4 Zoom Levels." in legend(gray_figure())
    assert "B1 Shows Merged Of DIC And Hoechst In Blue By Screen (Keyence) At 4 Zoom Levels." in legend(placed_b1())
    assert "By Stain On Top" in legend(zm.set_table(placed_b1(), blend="on_top"))
    assert "B1, B2 Show Merged Of DIC And Hoechst In Blue By Screen (Keyence) At 4 Zoom Levels." in legend(two_wells())
    assert "Well 1 Shows Finished Overlay At 4 Zoom Levels." in legend(place(new_figure(), [overlay()]))


def test_a_stain_spelled_two_ways_is_named_once():
    S = new_figure()
    for label, name in (("A1", "Live/Dead"), ("C1", "Live & Dead")):
        S = place(S, [dic(label), hoechst(label, name=name)], {(f"stain-{label}", f"dic-{label}"): ok_result()})
    assert "Live/Dead In Blue" in legend(S) and "Live & Dead In Blue" not in legend(S)


@pytest.mark.parametrize("make", [
    lambda: place(new_figure(), [overlay()]),
    lambda: zm.set_table(placed_b1(), in_merged={zc.ROLE_GRAY: False}),
], ids=["finished overlay", "one channel"])
def test_a_panel_nothing_was_blended_in_claims_no_blend(make):
    assert "Screen" not in legend(make())


def test_a_bar_with_no_number_says_nothing_of_scale():
    assert "Scale" not in legend(placed_b1())


@pytest.mark.parametrize("state", [zm.SCALE_MEASURED, zm.SCALE_FROM_FILE])
def test_a_drawn_bar_always_names_its_source(state):
    S = placed_b1()
    S["wells"][0]["scale"] = {"state": state, "um_per_px": FIXTURE_UM_PER_PX}
    text = legend(S)
    assert f"B1 {state} 0.5 um/px" in text
    # A named source is no disclosure, so it does not go ahead of what the figure shows.
    assert text.index("Shows") < text.index(state)


def test_a_typed_number_no_bar_uses_is_not_disclosed():
    S = typed_figure()
    S["style"]["scale"]["panels"] = []
    assert "Typed" not in legend(S)


def test_a_typed_number_is_disclosed_only_for_the_well_whose_bar_fits():
    S = zm.set_typed_scale(typed_figure(two_wells()), "w4", 10 * FIXTURE_UM_PER_PX)
    # On the last zoom level, 50 um is 324 px at 5 um/px and 3240 px at 0.5, which is wider than that panel.
    S["style"]["scale"].update(mode="manual", lengthUm=50)
    assert [bar["well"] for bar in record(S)["bars"]] == ["w4"]
    assert "B2 Typed 5 um/px" in legend(S) and "B1 Typed" not in legend(S)


def test_one_panels_legend_speaks_only_of_that_panel():
    S = use_no_offset(pair(placed_b1(), "F1", {**ok_result(), "ok": False, "offset": [41, -3]}), "F1")
    b1, f1 = [[p for p in panels(S) if p["well"] == w] for w in ("w1", "w4")]
    assert "Not Aligned" in legend(S) and "Not Aligned" in legend(S, f1) and "Not Aligned" not in legend(S, b1)
    assert "F1" not in legend(S, b1).rsplit("Record", 1)[0]


def test_a_blank_label_keeps_the_figures_name_for_it_in_one_panels_legend():
    S = pair(placed_b1(), "B2")
    S["wells"][1]["label"] = ""
    second = [p for p in panels(S) if p["well"] == "w4"]
    assert legend(S, second).startswith("Well 2 Shows")


def test_a_figure_with_nothing_in_it_still_has_a_legend():
    assert legend(new_figure()).startswith(zm.NOTHING_TO_EXPORT)


# --- the record ------------------------------------------------------------------------------------------

def test_the_record_holds_what_the_design_lists():
    S = typed_figure(); S["export"]["panelH"] = 100
    r = record(S, panels(S), None)
    assert r["app"] == zm.APP and r["commit"] == COMMIT
    assert set(r["versions"]) >= {"numpy", "cv2", "tifffile", "Pillow", "Qt"}
    assert r["project"] == {"app": zm.APP, "version": zm.VERSION, "state": S}
    assert r["hashes"] == {DIC_FILE: "dic-B1", HOECHST_FILE: "stain-B1"}
    assert datetime.fromisoformat(r["time"]).tzinfo is not None
    assert {"channel", "file", "rect_in_file", "output_size", "resampling", "factor"} <= set(r["panels"][0])
    assert json.loads(json.dumps(r)) == r


def test_a_hash_handed_in_beats_the_one_in_the_figure():
    assert record(placed_b1(), None, {DIC_FILE: "checked"})["hashes"][DIC_FILE] == "checked"


@pytest.mark.parametrize("blend", BLENDS)
def test_every_blend_has_its_formula_in_the_record_and_its_name_in_the_legend(blend):
    S = zm.set_table(placed_b1(), blend=blend)
    assert record(S)["blend"]["formula"].startswith("out = ") and zcap.BLEND_LABELS[blend] in legend(S)


def test_a_merged_panel_has_a_row_per_channel_and_a_blank_cell_none():
    S = pair(place(new_figure(), [dic("A1")]), "B1")
    S = zm.set_table(S, show={HOECHST_KEY: True})
    rows = record(S)["panels"]
    assert sum(r["well"] == "w3" and r["view"] == zm.MERGED and r["level"] == 0 for r in rows) == 2
    assert not [r for r in rows if r["well"] == "w1" and r["view"] == HOECHST_KEY]


def test_a_panel_lists_only_the_channels_it_draws():
    S = zm.set_table(placed_b1(), show={zc.ROLE_GRAY: True})
    r = record(S, [p for p in panels(S) if p["view"] == zc.ROLE_GRAY])
    assert [row["level"] for row in r["panels"]] == [0, 1, 2, 3]
    assert {(row["channel"], row["name"], row["file"]) for row in r["panels"]} == {(DIC_ID, "DIC", DIC_FILE)}
    assert r["hashes"] == {DIC_FILE: "dic-B1"}


def _boxed(S, box, orientation=None, panel_h=None):
    """The first zoom level of the first well on ``box``, by hand."""
    well = S["wells"][0]
    well["chain"][1] = box
    if orientation:
        well["orientation"] = orientation
    if panel_h:
        S["export"]["panelH"] = panel_h
    return S


def _row(S, channel_id, level=1):
    return next(r for r in record(S)["panels"] if r["channel"] == channel_id and r["level"] == level)


def test_a_row_names_the_file_and_plane_of_its_own_channel():
    S = placed_b1()
    stain, gray = _row(S, HOECHST_ID), _row(S, DIC_ID)
    assert (stain["name"], stain["file"], stain["plane"]) == ("Hoechst", HOECHST_FILE, 2)
    assert (gray["name"], gray["file"], gray["plane"]) == ("DIC", DIC_FILE, 0)


@pytest.mark.parametrize("orientation, rect", [
    # Frame W 1200, H 1000, on-screen box (100, 50, 200, 100), offset (29, 23), worked by hand from spec section 7.5.
    ({"flip_h": False, "flip_v": False, "rot": 0}, [71, 27, 200, 100]),
    ({"flip_h": True, "flip_v": False, "rot": 270}, [21, 77, 100, 200]),     # 270: (1050, 100, 100, 200), then the flip
    ({"flip_h": False, "flip_v": True, "rot": 90}, [21, 77, 100, 200]),      # 90: (50, 700, 100, 200), then the flip
    # Doxo A5's. The two above are one picture and W and H cancel in both, so only this one tells them apart.
    ({"flip_h": True, "flip_v": False, "rot": 90}, [1021, 677, 100, 200]),   # 90 as above, then rx = 1200 - 50 - 100
])
def test_rect_in_file_follows_the_orientation_table_and_the_offset(orientation, rect):
    box = {"x": 100, "y": 50, "w": 200, "h": 100}
    S = _boxed(placed_b1(), box, orientation)
    assert _row(S, HOECHST_ID)["rect_in_file"] == rect
    assert _row(S, DIC_ID)["rect_in_file"] == [rect[0] + 29, rect[1] + 23, rect[2], rect[3]]
    assert _row(S, HOECHST_ID)["output_size"] == [2400, 1200]                # As it reads on screen, whatever the turn.


@pytest.mark.parametrize("w, h, panel_h, resampling, factor", [
    (1000, 1000, 100, "area average", 10),
    (50, 50, 100, "bilinear", 0.5),
    (1000, 999, 1000, "area average across, bilinear down", 1),     # Within tolerance of 1:1, so the panel is square.
])
def test_resampling_and_factor_say_what_the_reader_does(w, h, panel_h, resampling, factor):
    row = _row(_boxed(placed_b1(), {"x": 0, "y": 0, "w": w, "h": h}, panel_h=panel_h), HOECHST_ID)
    assert row["resampling"] == resampling and row["factor"] == pytest.approx(factor)
    assert row["output_size"] == [panel_h, panel_h]


def test_the_tools_nearest_is_what_the_record_says_when_it_was_chosen():
    S = _boxed(placed_b1(), {"x": 0, "y": 0, "w": 50, "h": 50}, panel_h=100)
    S["interp"] = "nearest"
    assert _row(S, HOECHST_ID)["resampling"] == "nearest"


def test_the_drawn_bar_is_in_the_record():
    S = typed_figure()
    S["wells"][0]["chain"][3] = {"x": 0, "y": 0, "w": 400, "h": 400}
    # A quarter of 400 px at 0.5 um/px is 50 um, which is 100 file px, drawn 3 times over: a 1200 panel on a 400 crop.
    assert record(S)["bars"] == [{"well": "w1", "view": zm.MERGED, "level": 3, "bar": "300 px = 50.0 um"}]


# --- the module ------------------------------------------------------------------------------------------

def test_the_caption_imports_neither_qt_nor_napari():
    tree = ast.parse(Path(zcap.__file__).read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [n for n in names if n.split(".")[0] in {"napari", "qtpy", "PySide6", "PyQt5", "PyQt6"}]
