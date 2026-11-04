"""Tests for zoom_ops — what a sidebar control does to a figure, beyond what ``zoom_model`` holds. Files are made-up, as in
``test_zoom_model``, so what is expected follows from the design's section 7.3."""
import json

import pytest

from raman.session import zoom_contrast as zc
from raman.session import zoom_model as zm
from raman.session import zoom_ops as zo
from raman.session.test_zoom_model import (DIC_ID, HOECHST_ID, HOECHST_KEY, channel, dic, hoechst, overlay, place,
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
