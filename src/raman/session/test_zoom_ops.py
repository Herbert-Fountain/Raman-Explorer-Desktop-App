"""Tests for zoom_ops — what a sidebar control does to a figure, beyond what ``zoom_model`` holds. Files are made-up, as in
``test_zoom_model``, so what is expected follows from the design's section 7.3."""
import json

import numpy as np
import pytest

from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session.test_zoom_model import (DIC_ID, EVEN, HOECHST_ID, HOECHST_KEY, channel, dic, hoechst, overlay, place,
                                           placed_b1, stain_only_and_dic)


def test_a_new_chain_leaves_the_figure_it_was_given_alone():
    S = placed_b1()
    before = json.dumps(S, sort_keys=True)
    chain = [dict(box, x=box["x"] + 1) for box in S["wells"][0]["chain"]]
    moved = zo.set_chain(S, "w1", chain)
    assert moved["wells"][0]["chain"] == chain and json.dumps(S, sort_keys=True) == before


def test_a_rename_that_changes_a_contrast_group_says_so():
    S = place(place(zm.new_figure(), [dic("B1"), hoechst("B1")]), [dic("B2"), hoechst("B2")])
    renamed = zo.rename_channel(S, HOECHST_ID, "Live & Dead")
    assert channel(renamed, HOECHST_ID)["contrast_key"] == "livedead:stain:uint16"
    assert zo.group_change_note(S, renamed, HOECHST_ID) == "Live & Dead Now Has Its Own Contrast."
    back = zo.rename_channel(renamed, HOECHST_ID, " hoechst ")
    assert zo.group_change_note(renamed, back, HOECHST_ID) == "hoechst Now Shares Contrast With B2 Hoechst."


def test_a_rename_inside_a_group_says_nothing_and_a_gray_rename_never_moves_its_group():
    S = placed_b1()
    spelled = zo.rename_channel(S, HOECHST_ID, "HOECHST")
    assert channel(spelled, HOECHST_ID)["contrast_key"] == HOECHST_KEY and not zo.group_change_note(S, spelled, HOECHST_ID)
    called = zo.rename_channel(S, DIC_ID, "Phase")
    assert channel(called, DIC_ID)["contrast_key"] == channel(S, DIC_ID)["contrast_key"]


def test_a_blank_name_is_refused():
    with pytest.raises(zm.Refused, match="Needs A Name"):
        zo.rename_channel(placed_b1(), HOECHST_ID, "   ")


def test_a_gray_reference_turned_stain_takes_the_next_unused_color_and_its_key():
    S = place(zm.new_figure(), [dic("B1"), hoechst("B1")])       # the Hoechst is Blue, from its file
    turned = zo.set_role(S, DIC_ID, zc.ROLE_STAIN)
    assert channel(turned, DIC_ID)["color"] == "Green" and ":stain:" in channel(turned, DIC_ID)["contrast_key"]
    assert channel(turned, DIC_ID)["how"] == zm.HOW_REFERENCE      # a frame does not change by a word


def test_a_stain_only_well_can_call_its_frame_gray():
    S = stain_only_and_dic()
    well = S["wells"][1]
    turned = zo.set_role(S, well["channels"][0]["id"], zc.ROLE_GRAY)
    c = turned["wells"][1]["channels"][0]
    assert c["role"] == zc.ROLE_GRAY and c["color"] is None and c["contrast_key"].startswith(zc.ROLE_GRAY)


@pytest.mark.parametrize("build, role, words", [
    (lambda: (placed_b1(), HOECHST_ID), zc.ROLE_GRAY, "Move It To A Well Of Its Own"),
    (lambda: (place(zm.new_figure(), [overlay()]), "c2"), zc.ROLE_GRAY, "Finished Overlay"),
])
def test_a_role_that_would_change_a_frame_or_an_overlay_is_refused(build, role, words):
    S, channel_id = build()
    with pytest.raises(zm.Refused, match=words):
        zo.set_role(S, channel_id, role)


def test_a_color_is_one_of_the_seven_and_a_name_that_was_a_color_follows_it():
    S = place(zm.new_figure(), [hoechst("B1", name="Blue")])
    green = zo.set_stain_color(S, "c2", "Green")
    assert channel(green, "c2")["color"] == "Green" and channel(green, "c2")["name"] == "Green"
    named = place(zm.new_figure(), [dic("B1"), hoechst("B1")])
    assert channel(zo.set_stain_color(named, HOECHST_ID, "Red"), HOECHST_ID)["name"] == "Hoechst"
    with pytest.raises(ValueError):
        zo.set_stain_color(named, HOECHST_ID, "Mauve")
    with pytest.raises(zm.Refused, match="Has No Color"):
        zo.set_stain_color(named, DIC_ID, "Red")


# --- typed numbers ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, value", [("6", 6.0), (" 0,5 ", 0.5), ("−3", -3.0), ("1e3", 1000.0), ("", None), ("abc", None),
                                         ("inf", None), ("nan", None)])
def test_a_number_is_what_a_person_or_a_locale_types_and_nothing_a_bar_cannot_use(text, value):
    assert zo.parse_number(text) == value


# --- boxes -----------------------------------------------------------------------------------------------------------------

def _chain(S, well="w1"):
    return zm._find_well(S, well)["chain"]


def test_a_typed_width_past_a_zoom_boxs_parent_is_limited_and_says_so():
    S = placed_b1()
    parent = _chain(S)[0]
    typed = zo.set_box_field(S, "w1", 1, "w", 99999)
    assert _chain(typed)[1]["w"] <= parent["w"] and _chain(typed)[1]["w"] == _chain(typed)[1]["h"]
    got = _chain(typed)[1]["w"]
    assert zo.box_field_note(typed, "w1", 1, "w", 99999) == f"Width 99999 Was Limited To {got} (Minimum 16 Px, Inside Its Parent)."
    small = zo.set_box_field(S, "w1", 1, "w", 5)
    assert _chain(small)[1]["w"] == 16 and "Limited To 16" in zo.box_field_note(small, "w1", 1, "w", 5)


def test_a_typed_x_carries_what_is_inside_and_a_value_that_fits_says_nothing():
    S = placed_b1()
    moved = zo.set_box_field(S, "w1", 1, "x", _chain(S)[1]["x"] + 10)
    assert _chain(moved)[1]["x"] == _chain(S)[1]["x"] + 10 and _chain(moved)[2]["x"] == _chain(S)[2]["x"] + 10
    assert zo.box_field_note(moved, "w1", 1, "x", _chain(S)[1]["x"] + 10) is None


def test_a_zoom_boxs_height_goes_through_its_aspect():
    S = zo.set_aspect(placed_b1(), 2)
    typed = zo.set_box_field(S, "w1", 1, "h", 100)
    assert (_chain(typed)[1]["w"], _chain(typed)[1]["h"]) == (200, 100)


def test_typing_panel_ones_crop_keeps_its_far_edge_and_makes_it_custom():
    """X, Y, Width, Height in tab order from the whole image (contract section 6)."""
    S = placed_b1()
    assert S["panel1Mode"] == "whole"
    typed = zo.set_box_field(S, "w1", 0, "x", 100)
    crop = _chain(typed)[0]
    assert (crop["x"], crop["x"] + crop["w"]) == (100, 1200) and typed["panel1Mode"] == "custom"
    assert zo.set_box_field(placed_b1(), "w1", 0, "x", 0)["panel1Mode"] == "whole"


def test_copy_box_sizes_takes_widths_keeps_each_wells_own_centre_and_leaves_panel_one():
    S = place(placed_b1(), [dic("B2"), hoechst("B2")])
    S = zo.set_box_field(S, "w1", 1, "w", 300)
    before = _chain(S, "w4")
    copied = zo.copy_box_sizes(S, "w1")
    after = _chain(copied, "w4")
    assert after[0] == before[0]
    assert (after[1]["w"], after[1]["h"]) == (300, 300)
    assert abs(after[1]["x"] + after[1]["w"] / 2 - before[1]["x"] - before[1]["w"] / 2) <= 1
    assert zo.copied_note(copied, "w1") == "Copied Box Sizes From B1 To B2."


def test_copy_box_sizes_says_why_with_nothing_to_copy_to():
    with pytest.raises(zm.Refused, match="No Other Well"):
        zo.copy_box_sizes(placed_b1(), "w1")


@pytest.mark.parametrize("n, got", [(5, 5), (6, 6), (9, 6), (3, 3), (2, 2), (1, 2)])
def test_panels_are_two_to_six_and_every_well_has_that_many_boxes(n, got):
    S = zo.set_panels(placed_b1(), n)
    assert S["nPanels"] == got and len(_chain(S)) == got


def test_fewer_panels_take_their_bars_with_them_and_more_seed_inside_the_last():
    S = zo.set_bar_panel(placed_b1(), 1, True)
    assert S["style"]["scale"]["panels"] == [1, 3]
    assert zo.set_panels(S, 3)["style"]["scale"]["panels"] == [1]
    more = zo.set_panels(placed_b1(), 5)
    last, new = _chain(more)[3], _chain(more)[4]
    assert last["x"] <= new["x"] and new["x"] + new["w"] <= last["x"] + last["w"]


def test_the_aspect_it_already_has_moves_no_box():
    """Custom and back to Square, in the list, is a hand changing its mind, and a box must not creep for it (found by the census)."""
    S = placed_b1()
    chain = [dict(box) for box in S["wells"][0]["chain"]]
    chain[1]["w"] += 1                 # A box that misses its aspect by a pixel, as a small crop or a parent's edge can make one.
    S = zo.set_chain(S, "w1", chain)
    assert zo.set_aspect(S, S["zoomAspect"])["wells"][0]["chain"] == chain


def test_the_aspect_is_limited_and_a_nonsense_one_refused():
    S = zo.set_aspect(placed_b1(), 16 / 9)
    box = _chain(S)[1]
    assert abs(box["w"] / box["h"] - 16 / 9) < 0.01
    assert zo.set_aspect(placed_b1(), 9)["zoomAspect"] == 5
    with pytest.raises(zm.Refused, match="Positive"):
        zo.set_aspect(placed_b1(), 0)


def test_panel_ones_mode_refits_every_well():
    S = zo.set_panel1_mode(placed_b1(), "square")
    crop, next_box = _chain(S)[0], _chain(S)[1]
    assert (crop["w"], crop["h"], crop["x"]) == (1000, 1000, 100)
    assert crop["x"] <= next_box["x"] and next_box["x"] + next_box["w"] <= crop["x"] + crop["w"]
    assert _chain(zo.set_panel1_mode(S, "whole"))[0] == {"x": 0, "y": 0, "w": 1200, "h": 1000}


def test_a_well_moved_up_is_a_row_up_and_first_for_contrast():
    S = place(placed_b1(), [dic("B2")])
    moved = zo.move_well_up(S, "w4")
    assert [w["label"] for w in moved["wells"]] == ["B2", "B1"]
    assert zm._text(zo.move_well_up(moved, "w4")) == zm._text(moved)


def test_a_view_moved_up_is_a_row_up():
    S = zm.set_table(placed_b1(), show={HOECHST_KEY: True})
    moved = zo.move_view_up(S, zm.MERGED)
    assert zm.views_for(moved, moved["wells"][0]) == [zm.MERGED, HOECHST_KEY]


# --- contrast --------------------------------------------------------------------------------------------------------------

def _resolved(S, channel_id=HOECHST_ID):
    return zm.resolved_contrast(S, channel(S, channel_id))


LOW = np.zeros(65536)
LOW[10:1000] = 1.0
HIGH = np.zeros(65536)
HIGH[30000:40000] = 1.0


def _hists_of(c):
    """What a pass left for each file: EVEN for what is not named, so a test can say which file a number came from."""
    h = {"stain-B1": LOW, "stain-B2": HIGH}.get(c["file"]["sha256"], EVEN)
    return [h, h, h], (0, 65535)


def _two_wells():
    return place(placed_b1(), [dic("B2"), hoechst("B2")])


def test_a_typed_min_past_max_stops_one_below_and_ends_auto():
    S = placed_b1()
    top = _resolved(S)["max"][0]
    typed = zo.set_contrast_limit(S, HOECHST_ID, "min", top + 5)
    assert _resolved(typed)["min"] == [top - 1] and not _resolved(typed)["auto"] and not _resolved(typed)["full"]
    assert zo.limit_note("Min", top + 5, _resolved(typed)["min"][0]).startswith(f"Min {top + 5:g} Was Limited To")


def test_retyping_what_is_there_leaves_auto_on():
    S = placed_b1()
    assert zm._text(zo.set_contrast_limit(S, HOECHST_ID, "max", _resolved(S)["max"][0])) == zm._text(S)


def test_a_float_files_limits_are_not_rounded():
    S = placed_b1()
    assert _resolved(zo.set_contrast_limit(S, HOECHST_ID, "max", 1000.4))["max"] == [1000.0]
    for c in S["wells"][0]["channels"]:
        c["dtype"] = "float32"
    assert _resolved(zo.set_contrast_limit(S, HOECHST_ID, "max", 1000.4))["max"] == [1000.4]


def test_gamma_is_limited_refused_when_not_positive_and_does_not_end_auto():
    S = zo.set_gamma(placed_b1(), HOECHST_ID, 9)
    assert _resolved(S)["gamma"] == 5 and _resolved(S)["auto"]
    with pytest.raises(zm.Refused, match="Positive"):
        zo.set_gamma(S, HOECHST_ID, -1)


def test_an_edit_lands_on_what_the_channel_draws_with_and_unticking_keeps_the_shared_one():
    S = _two_wells()
    edited = zo.set_contrast_limit(S, HOECHST_ID, "max", 500)
    other = "c6"
    assert _resolved(edited, other)["max"] == [500]
    alone = zo.set_same_contrast(edited, HOECHST_ID, False)
    assert HOECHST_KEY in alone["unshared"] and _resolved(alone, other)["max"] != [500]
    apart = zo.set_contrast_limit(alone, HOECHST_ID, "max", 700)
    assert _resolved(apart)["max"] == [700] and _resolved(apart, other)["max"] != [700]
    assert _resolved(zo.set_same_contrast(apart, HOECHST_ID, True))["max"] == [500]


def test_auto_and_full_range_follow_the_tools_state_machine():
    """Contract section 15. Full Range is fixed values: they do not follow wells."""
    S = zo.set_contrast_limit(placed_b1(), HOECHST_ID, "max", 500)
    auto = zo.run_auto(S, HOECHST_ID, _hists_of)
    assert _resolved(auto)["auto"] and not _resolved(auto)["full"] and _resolved(auto)["max"] == [999.0]
    full = zo.run_full_range(auto, HOECHST_ID, _hists_of)
    assert not _resolved(full)["auto"] and not _resolved(full)["full"] and _resolved(full)["max"] == [999.0]


def test_auto_with_no_pass_yet_says_so():
    with pytest.raises(zm.Refused, match="Read"):
        zo.run_auto(placed_b1(), HOECHST_ID, lambda _c: None)


def test_a_percentile_applies_at_once_while_auto_and_is_only_saved_otherwise():
    S = zo.run_auto(placed_b1(), HOECHST_ID, _hists_of)
    assert _resolved(zo.set_percentile(S, HOECHST_ID, 1, 50, _hists_of))["max"][0] < 600
    fixed = zo.set_contrast_limit(S, HOECHST_ID, "max", 800)
    saved = zo.set_percentile(fixed, HOECHST_ID, 1, 50, _hists_of)
    assert saved["autoPct"][1] == 50 and _resolved(saved)["max"] == [800]


@pytest.mark.parametrize("i, value, words", [(0, 99.95, "Below The Upper"), (0, -1, "At Least 0"), (1, 0.05, "Above The Lower"),
                                             (1, 101, "At Most 100")])
def test_a_percentile_out_of_order_is_refused(i, value, words):
    with pytest.raises(zm.Refused, match=words):
        zo.set_percentile(placed_b1(), HOECHST_ID, i, value, _hists_of)


def test_pooling_sums_distinct_files_each_once_and_keeps_a_hand_set_range():
    S = _two_wells()
    pooled = zo.set_contrast_source(S, "pooled", _hists_of)
    assert _resolved(pooled)["min"][0] < 100 and _resolved(pooled)["max"][0] > 30000
    assert _resolved(zo.set_contrast_source(pooled, "first", _hists_of))["max"] == [999.0]
    hand = zo.set_contrast_limit(S, HOECHST_ID, "max", 12345)
    assert _resolved(zo.set_contrast_source(hand, "pooled", _hists_of))["max"] == [12345]
    # The same pair added again for a second region is one file, so it weighs no more in the pool.
    twice = place(S, [dic("B2"), hoechst("B2")])
    assert _resolved(zo.set_contrast_source(twice, "pooled", _hists_of))["min"] == _resolved(pooled)["min"]


def test_a_pool_with_a_file_not_read_keeps_what_it_has():
    S = zo.set_contrast_source(_two_wells(), "pooled", _hists_of)
    assert zm._text(zo.refresh_shared(S, lambda c: None)) == zm._text(S)


def test_a_figure_not_pooled_asks_for_no_histogram():
    S = placed_b1()
    assert zm._text(zo.refresh_shared(S, lambda c: pytest.fail("not pooled"))) == zm._text(S)


def test_a_new_well_changes_a_pool_it_joins():
    S = zo.set_contrast_source(placed_b1(), "pooled", _hists_of)
    assert _resolved(S)["max"] == [999.0]
    grown = zo.refresh_shared(place(S, [dic("B2"), hoechst("B2")]), _hists_of)
    assert _resolved(grown)["max"][0] > 30000


def test_an_overlays_link_copies_a_plane_and_its_auto_is_one_range():
    S = place(zm.new_figure(), [overlay()])
    c = S["wells"][0]["channels"][0]["id"]
    assert _resolved(S, c)["linked"]
    apart = zo.set_linked(S, c, False, 0)
    one = zo.set_contrast_limit(apart, c, "max", 700, plane=1)
    assert _resolved(one, c)["max"][1] == 700 and _resolved(one, c)["max"][0] != 700
    again = zo.set_linked(one, c, True, 1)
    assert _resolved(again, c)["max"] == [700, 700, 700]
    both = zo.set_contrast_limit(again, c, "max", 800, plane=2)
    assert _resolved(both, c)["max"] == [800, 800, 800]
    assert len(set(_resolved(zo.run_auto(both, c, _hists_of), c)["max"])) == 1


def test_invert_is_a_gray_channels():
    S = placed_b1()
    assert _resolved(zo.set_invert(S, DIC_ID, True), DIC_ID)["invert"]
    with pytest.raises(zm.Refused, match="Gray"):
        zo.set_invert(S, HOECHST_ID, True)


# --- style and the scale bar -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("field, good, bad, words", [
    ("frameT", 1.5, 21, "Frame Must Be Between 0 And 20, So It Stays At 0.8."),
    ("boxT", 0.05, 0, "Box Line Must Be Between 0.05 And 20, So It Stays At 0.7."),
    ("gap", 30, 31, "Gap Must Be Between 0 And 30, So It Stays At 0.7."),
    ("margin", 0, -1, "Margin Must Be Between 0 And 30, So It Stays At 1."),
    ("labelSize", 50, 51, "Label Size Must Be Between 0.5 And 50, So It Stays At 7."),
    ("labelInset", 60, 61, "Label Inset Must Be Between 0 And 60, So It Stays At 5."),
    ("barThick", 20, 21, "Bar Must Be Between 0.05 And 20, So It Stays At 1.4."),
    ("barText", 40, 41, "Text Must Be Between 0.5 And 40, So It Stays At 9."),
    ("barMargin", 30, 31, "Margin Must Be Between 0 And 30, So It Stays At 5."),
    ("barGap", 0, 31, "Gap Must Be Between 0 And 30, So It Stays At 3."),
])
def test_a_style_number_outside_the_tools_limits_stays_and_says_so(field, good, bad, words):
    S = placed_b1()
    assert zo.style_value(zo.set_style(S, field, good), field) == good
    with pytest.raises(zm.Refused) as refused:
        zo.set_style(S, field, bad)
    assert str(refused.value) == words


def test_style_choices_and_colors_are_checked_and_an_outline_is_a_choice():
    S = placed_b1()
    assert zo.set_style(S, "labelCorner", "br")["style"]["label"]["corner"] == "br"
    assert zo.set_style(S, "rowAlign", "left")["style"]["rowAlign"] == "left"
    assert zo.set_style(S, "labelColor", "#000000")["style"]["label"]["color"] == "#000000"
    assert zo.set_frame_color(S, 2, "#00ff00")["style"]["frameColors"][2] == "#00ff00"
    assert not zm.outline_on(zo.set_style(S, "labelOutline", False))
    assert zm.outline_on(S)
    for field, value in (("labelCorner", "middle"), ("bg", "red")):
        with pytest.raises(ValueError):
            zo.set_style(S, field, value)


def test_bars_on_panels_normalise_to_last_as_the_tool_does():
    S = placed_b1()
    assert S["style"]["scale"]["panels"] == "last"
    two = zo.set_bar_panel(S, 1, True)
    assert two["style"]["scale"]["panels"] == [1, 3]
    assert zo.set_bar_panel(two, 1, False)["style"]["scale"]["panels"] == "last"
    assert zo.bar_shown(two, 1) and not zo.bar_shown(two, 0)
    assert zo.set_bar_panel(zo.set_bar_panel(two, 1, False), 3, False)["style"]["scale"]["panels"] == []


def test_entering_a_length_starts_from_the_automatic_one_so_the_bar_does_not_jump():
    S = zm.set_typed_scale(placed_b1(), "w1", 0.5)
    panel_w = zm._find_well(S, "w1")["chain"][3]["w"]
    typed = zo.set_bar_mode(S, "manual", "w1")
    assert typed["style"]["scale"]["mode"] == "manual"
    assert typed["style"]["scale"]["lengthUm"] == zg.nice_bar_length(0.25 * panel_w * 0.5)
    assert zo.set_bar_length(typed, 0)["style"]["scale"]["lengthUm"] is None


def test_a_typed_length_that_a_whole_pixel_misses_by_over_two_percent_says_so_once():
    """Spec 7.9. On panels 16 px tall a short bar is a pixel or two, so a whole pixel is far from its length."""
    typed = zm.set_typed_scale(zo.set_panel_height(placed_b1(), 16), "w1", 200)
    tiny = zo.set_bar_length(zo.set_bar_mode(typed, "manual"), 103)
    bar = next(op for op in zg.figure_ops(zm.figure_state(tiny), zm.figure_layout(tiny)) if op.get("role") == "scalebar")
    assert abs(bar["w"] - bar["barPx"]) > 0.02 * bar["barPx"]
    assert sum("More Than 2% Off" in note for note in zm.figure_status(tiny).notes) == 1
    assert not any("More Than 2% Off" in note for note in zm.figure_status(zo.set_bar_mode(tiny, "auto")).notes)
    exact = zo.set_bar_length(zo.set_bar_mode(zm.set_typed_scale(placed_b1(), "w1", 0.5), "manual"), 50)
    assert not any("More Than 2% Off" in note for note in zm.figure_status(exact).notes)


def test_a_bars_words_say_what_it_comes_to_at_export():
    S = zm.set_typed_scale(placed_b1(), "w1", 0.5)
    assert " = " in zo.bar_words(S, "w1") and zo.bar_words(S, "w1").startswith("Panel 4: ")
    assert zo.bar_words(placed_b1(), "w1") == ""


# --- export options ----------------------------------------------------------------------------------------------------------

def test_panel_height_and_dpi_keep_the_tools_limits():
    assert zo.set_panel_height(placed_b1(), 800.4)["export"]["panelH"] == 800
    with pytest.raises(zm.Refused, match="Panel Height Must Be Between 16 And 8000, So It Stays At 1200"):
        zo.set_panel_height(placed_b1(), 9000)
    assert zo.set_dpi(placed_b1(), 300)["export"]["dpi"] == 300
    with pytest.raises(zm.Refused, match="DPI Must Be Between 1 And 4800, So It Stays At 600"):
        zo.set_dpi(placed_b1(), 0)


def test_figure_width_solves_for_panel_height():
    S = zo.set_figure_width(placed_b1(), 100)
    w, _ = zm.figure_layout(S).figure
    assert abs(w / S["export"]["dpi"] * 25.4 - 100) < 0.5
    with pytest.raises(zm.Refused, match="Positive"):
        zo.set_figure_width(placed_b1(), -2)


def test_panel_ratios_say_which_panels_are_enlarged_and_the_height_that_ends_it():
    S = placed_b1()
    rows, enlarged = zo.panel_ratios(S)
    assert [name for name, _ in rows] == ["B1"] and len(rows[0][1]) == 4
    assert enlarged and all("Is Enlarged" in words for words in enlarged)
    fixed = zo.set_panel_height(S, zo.height_with_no_enlargement(S))
    assert zo.panel_ratios(fixed)[1] == []
