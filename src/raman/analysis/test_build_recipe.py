"""BuildRecipe.signature() — canonical, mode-tagged, moves on every build input, stable across
irrelevant changes, no cross-scheme collision. Each 'moves' assertion is a mutation of exactly one
field, so a dropped field fails here (mutation-verified by construction)."""
import numpy as np
import pytest

from raman.analysis.build_recipe import BuildRecipe


def _band(**over):
    base = dict(
        mode="band",
        cell_ids=np.array([1, 2]), wavenumbers=np.array([600.0, 610.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])}},
        groups={1: "live", 2: "dead"},
        labels=np.array([[0, 1], [2, 0]]),
        preprocessor=None,
        um_per_px=0.5, background_on=False,
        excluded_ids=(), fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}},
        round_of_cell={1: "r1", 2: "r1"}, committed=False,
        fl_round=None, sessions=None, experiment_id=None, well_id=None,
        round_view=None,
        band_content_hash="A" * 64, labels_fingerprint="B" * 64,
        preprocess_config=(("baseline_lam", 1e5), ("crop_enabled", True)),
    )
    base.update(over)
    return BuildRecipe(**base)


def test_signature_is_mode_tagged_string():
    s = _band().signature()
    assert isinstance(s, str) and s.startswith("band:")


@pytest.mark.parametrize("field,val", [
    ("band_content_hash", "Z" * 64),                       # band content changed
    ("labels_fingerprint", "Z" * 64),                      # mask reshaped / re-segmented
    ("excluded_ids", (1,)),                                # a cell excluded
    ("preprocess_config", (("crop_enabled", False),)),     # preprocessing (incl. crop) changed
    ("background_on", True),                                # background toggle
    ("round_view", "r1"),                                  # round-view scope
    ("round_of_cell", {1: "r2", 2: "r1"}),                 # per-cell round remap
    ("fl_by_id", {1: {"0": 99.0}, 2: {"0": 20.0}}),        # FL value recompute
    ("um_per_px", 0.6),                                    # recalibration
    ("fl_round", "r1"),                                    # forward FL scope
    ("experiment_id", "E1"),                               # forward identity
    ("well_id", "W1"),
])
def test_signature_moves_on_each_input(field, val):
    assert _band().signature() != _band(**{field: val}).signature()


def test_signature_stable_across_irrelevant_change():
    # A pure display-name rename never reaches the recipe (FL keyed by cid), so equal fl_by_id →
    # equal signature. Re-ordering an fl_by_id dict must not matter (canonicalized).
    a = _band(fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}})
    b = _band(fl_by_id={2: {"0": 20.0}, 1: {"0": 10.0}})
    assert a.signature() == b.signature()


def test_signature_deterministic():
    assert _band().signature() == _band().signature()


def test_nan_fl_is_canonical():
    a = _band(fl_by_id={1: {"0": float("nan")}, 2: {"0": 20.0}})
    b = _band(fl_by_id={1: {"0": float("nan")}, 2: {"0": 20.0}})
    assert a.signature() == b.signature()                  # NaN != NaN must not break determinism


def _cells(**over):
    base = dict(mode="cells",
                cells=((1, 100.0, 5.0, 6.0), (2, 80.0, 7.0, 8.0)),
                fl_by_id={1: {"0": 10.0}, 2: {"0": 20.0}}, um_per_px=0.5, excluded_ids=())
    base.update(over)
    return BuildRecipe(**base)


def test_cells_signature_mode_tagged():
    assert _cells().signature().startswith("cells:")


@pytest.mark.parametrize("field,val", [
    ("cells", ((1, 999.0, 5.0, 6.0), (2, 80.0, 7.0, 8.0))),   # geometry (area) change
    ("cells", ((1, 100.0, 9.0, 6.0), (2, 80.0, 7.0, 8.0))),   # centroid change
    ("fl_by_id", {1: {"0": 99.0}, 2: {"0": 20.0}}),
    ("um_per_px", 0.6),
    ("excluded_ids", (2,)),
])
def test_cells_signature_moves(field, val):
    assert _cells().signature() != _cells(**{field: val}).signature()


def test_no_cross_scheme_collision():
    # A band recipe and a cells recipe can never hash-collide (different prefix AND payload shape).
    assert _band().signature().split(":", 1)[1] != _cells().signature().split(":", 1)[1]
