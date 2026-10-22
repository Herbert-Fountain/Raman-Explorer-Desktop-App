"""Returned WITec spectra are filed by the well tag in each point name (``A3__c62_p0``). Since 2026-10-22 an
experiment can have rows E to H and columns 7 to 12, so the router must know every id such a grid names.
Until then its pattern was ``^([A-D][1-6])__``, and a point tagged E1 or A10 was filed under NO well with
no error — and on a one-well load ``E1__c17_p0`` read as cell 17 of a gate group called ``E1_``."""
import pytest

from raman.session.pointlist_results import parse_point_name, partition_result_by_well, strip_well


@pytest.mark.parametrize("well", ["E1", "A10", "H12", "F3", "B11"])
def test_a_point_tagged_with_a_well_beyond_d6_is_filed_under_that_well(well):
    assert strip_well(f"{well}__c17_p0") == (well, "c17_p0")
    parsed = parse_point_name(f"{well}__c17_p0")
    assert (parsed.kind, parsed.cell_id, parsed.group, parsed.well) == ("cell", 17, None, well)


def test_a_result_with_e1_and_a10_points_is_split_by_well_and_none_lands_in_no_well():
    names = {"A3__c1_p0": 1, "E1__c1_p0": 2, "E1__blank_000": 3, "A10__c4_p1": 4}
    parts = partition_result_by_well(names)
    assert set(parts) == {"A3", "E1", "A10"}
    assert parts["E1"] == {"c1_p0": 2, "blank_000": 3}
    assert parts["A10"] == {"c4_p1": 4}


@pytest.mark.parametrize("name", ["A13__c1_p0", "I1__c1_p0", "A0__c1_p0", "AA1__c1_p0"])
def test_a_tag_no_grid_can_name_is_not_read_as_a_well(name):
    assert strip_well(name)[0] is None


@pytest.mark.parametrize("name, well", [("A1__c6_p0", "A1"), ("A2__c6_p0", "A2"), ("A3__c62_p0", "A3"),
                                         ("B3__blank_004", "B3"), ("C2__c1_p1", "C2"), ("C3__c9_p0", "C3")])
def test_every_tag_in_herbs_files_reads_exactly_as_before(name, well):
    # The tags found in the 40 csv/txt files under data\ on 2026-10-21: A1, A2, A3, B3, C2, C3.
    assert strip_well(name)[0] == well


def test_a_gate_group_shaped_like_a_well_is_still_a_group():
    # A group prefix is followed by ONE underscore (targeting_export._safe collapses runs), so E1_c17_p0
    # is group "E1" with no well tag, as A2_c17_p0 always was.
    parsed = parse_point_name("E1_c17_p0")
    assert (parsed.group, parsed.well) == ("E1", None)


def test_blanks_left_out_of_a_well_are_listed_in_reading_order():
    """The note an opened well's load gives for other wells' blanks lists A2 before A10, as a person reads."""
    from raman.targeting.targeting_acquisition import _blanks_left_out_message
    parts = {"A1": {"blank_000": 1}, "A10": {"blank_001": 1}, "A2": {"blank_002": 1}}
    said = _blanks_left_out_message("A1", parts)
    assert said.index("A2: 1") < said.index("A10: 1"), said
