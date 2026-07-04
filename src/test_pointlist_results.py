import numpy as np
import pytest
import pointlist_results as plr


def test_parse_gated_multipoint_name():
    p = plr.parse_point_name("HighFL_c42_p3")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 42, 3, "HighFL")


def test_parse_name_without_group():
    p = plr.parse_point_name("c7_p0")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 7, 0, None)


def test_parse_group_with_underscores_anchors_on_suffix():
    p = plr.parse_point_name("Low_FL_gate_c5_p2")
    assert (p.kind, p.cell_id, p.sub_point, p.group) == ("cell", 5, 2, "Low_FL_gate")


def test_parse_blank_name():
    p = plr.parse_point_name("blank_009")
    assert (p.kind, p.cell_id, p.sub_point) == ("blank", 9, 0)


def test_parse_simple_cell_name():
    p = plr.parse_point_name("cell_0042")
    assert (p.kind, p.cell_id, p.sub_point) == ("cell", 42, 0)


def test_parse_unparseable_raises():
    with pytest.raises(ValueError):
        plr.parse_point_name("totally_bogus")
