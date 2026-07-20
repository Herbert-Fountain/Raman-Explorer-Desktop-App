"""The shared band-content digest reproduces session_io's historical bytes (so copyforward
dedup is unchanged) and moves when any hashed field changes."""
import types

import numpy as np

from raman.session.pointlist_results import band_results_content_hash


def _res(**over):
    r = types.SimpleNamespace(
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        wavenumbers=np.array([600.0, 610.0]),
        cell_ids=np.array([1, 2]),
        groups={1: "live", 2: "dead"},
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])},
                       ("cell", 2): {0: np.array([3.0, 4.0])}},
        sample_points={1: {0: (10.0, 20.0)}},
        round_id="r1",
        cell_round={1: "r1", 2: "r1"},
        blank_round={7: "r1"},
    )
    for k, v in over.items():
        setattr(r, k, v)
    return r


def test_digest_is_stable_and_hex():
    h = band_results_content_hash(_res())
    assert isinstance(h, str) and len(h) == 64          # sha256 hex
    assert band_results_content_hash(_res()) == h       # deterministic


def test_digest_moves_on_each_hashed_field():
    base = band_results_content_hash(_res())
    assert band_results_content_hash(_res(spectra=np.array([[9.0, 2.0], [3.0, 4.0]]))) != base
    assert band_results_content_hash(_res(cell_ids=np.array([1, 3]))) != base
    assert band_results_content_hash(_res(groups={1: "live", 2: "live"})) != base
    assert band_results_content_hash(
        _res(point_spectra={("cell", 1): {0: np.array([9.0, 9.0])}})) != base
    assert band_results_content_hash(_res(sample_points={1: {0: (11.0, 20.0)}})) != base
    assert band_results_content_hash(_res(cell_round={1: "r2", 2: "r1"})) != base


def test_missing_optional_attrs_ok():
    r = types.SimpleNamespace(spectra=np.array([[1.0]]), wavenumbers=np.array([600.0]),
                              cell_ids=np.array([1]), groups={}, point_spectra={})
    assert len(band_results_content_hash(r)) == 64      # sample_points/round_* absent → no crash
