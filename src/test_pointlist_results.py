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


def _fake_reader_factory(band_data):
    """band_data: {path: (names_to_spectrum_dict, wavenumbers)}."""
    def _reader(path):
        return band_data[path]
    return _reader


def test_merge_two_disjoint_bands_means_per_cell():
    wn = np.array([100.0, 200.0, 300.0])
    band_a = ({"c1_p0": np.array([1., 1., 1.]),
               "c1_p1": np.array([3., 3., 3.])}, wn)       # cell 1: mean 2
    band_b = ({"c2_p0": np.array([10., 10., 10.])}, wn)     # cell 2: mean 10
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    order = {int(c): i for i, c in enumerate(res.cell_ids)}
    np.testing.assert_allclose(res.spectra[order[1]], [2., 2., 2.])
    np.testing.assert_allclose(res.spectra[order[2]], [10., 10., 10.])
    assert set(res.cell_ids.tolist()) == {1, 2}


def test_merge_rejects_mismatched_wavenumber_axis():
    band_a = ({"c1_p0": np.array([1., 1.])}, np.array([100., 200.]))
    band_b = ({"c2_p0": np.array([1., 1., 1.])}, np.array([100., 200., 300.]))
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    with pytest.raises(ValueError, match="wavenumber"):
        plr.merge_band_results(["A", "B"], reader=reader)


def test_merge_flags_duplicate_points():
    wn = np.array([1.0, 2.0])
    band_a = ({"c1_p0": np.array([1., 1.])}, wn)
    band_b = ({"c1_p0": np.array([9., 9.])}, wn)            # same point twice
    reader = _fake_reader_factory({"A": band_a, "B": band_b})
    res = plr.merge_band_results(["A", "B"], reader=reader)
    assert res.n_duplicates == 1
    np.testing.assert_allclose(res.spectra[0], [1., 1.])   # first-wins


def test_merge_preserves_group_label():
    wn = np.array([1.0, 2.0])
    band = ({"HighFL_c3_p0": np.array([5., 5.])}, wn)
    res = plr.merge_band_results(["A"], reader=_fake_reader_factory({"A": band}))
    assert res.groups[3] == "HighFL"
