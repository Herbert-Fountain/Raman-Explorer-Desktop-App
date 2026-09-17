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
    ("spike_policy", "wh-point-exclusion-v0"),             # cosmic-ray policy changed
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


from raman.analysis.build_recipe import from_parts, recipe_from_explore_state


class _StubPre:
    def __init__(self): self.wavenumbers_ = None
    def fit_transform(self, X, wn):
        self.wavenumbers_ = np.asarray(wn, dtype=float); return np.asarray(X, dtype=float)
    def transform(self, X): return np.asarray(X, dtype=float)
    def get_params(self): return {"crop_enabled": True, "baseline_lam": 1e5}


def test_from_parts_builds_band_recipe():
    r = from_parts(np.array([1, 2]), np.array([600.0, 610.0]),
                   np.array([[1.0, 2.0], [3.0, 4.0]]),
                   {("cell", 1): {0: np.array([1.0, 2.0])}}, {1: "live"},
                   np.array([[0, 1], [2, 0]]), 0.5, _StubPre(),
                   fl_by_id={1: {"0": 10.0}})
    assert r.mode == "band"
    assert r.preprocessor is not None
    assert len(r.band_content_hash) == 64
    assert r.signature().startswith("band:")


def _st(**over):
    """A minimal Explore state dict (targeting-bridge shape)."""
    import types
    res = types.SimpleNamespace(
        cell_ids=np.array([1, 2]), wavenumbers=np.array([600.0, 610.0]),
        spectra=np.array([[1.0, 2.0], [3.0, 4.0]]),
        point_spectra={("cell", 1): {0: np.array([1.0, 2.0])}},
        groups={1: "live", 2: "dead"}, cell_round={})
    st = dict(
        band_results=res, band_results_token="tok-1",
        labels=np.array([[0, 1], [2, 0]]), um_per_px=0.5, subtract_background=False,
        round_view=None, acquisition_sessions=[],
        mosaic_cells=[{"id": 1, "fl": {"0": 10.0}, "area_px": 4.0, "x": 1.0, "y": 1.0},
                      {"id": 2, "fl": {"0": 20.0}, "area_px": 3.0, "x": 4.0, "y": 4.0}])
    st.update(over)
    return st


_CFG = {"preprocess": {"crop_enabled": True, "baseline_lam": 1e5}}


def test_setter_equals_comparer():
    st = _st()
    a = recipe_from_explore_state(st, _CFG).signature()
    b = recipe_from_explore_state(st, _CFG).signature()      # comparer re-derives from same state
    assert a == b


def test_exclude_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["mosaic_cells"][0]["excluded"] = True
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_fl_value_recompute_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["mosaic_cells"][0]["fl"]["0"] = 999.0
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_recalibration_moves_signature():
    st = _st()
    base = recipe_from_explore_state(st, _CFG).signature()
    st["um_per_px"] = 0.6
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_band_hash_memoized_on_token():
    # Same token → the expensive band hash is reused (memo hit), not re-derived.
    st = _st()
    recipe_from_explore_state(st, _CFG)
    cached = st.get("_recipe_band_hash")
    assert cached and cached[0] == "tok-1"
    # A token bump forces a re-hash (content changed).
    st["band_results_token"] = "tok-2"
    recipe_from_explore_state(st, _CFG)
    assert st["_recipe_band_hash"][0] == "tok-2"


def test_cells_mode_when_no_band_results():
    st = _st(band_results=None)
    r = recipe_from_explore_state(st, _CFG)
    assert r.mode == "cells" and r.signature().startswith("cells:")


def test_cells_signature_ignores_display_only_state():
    # A key that is NOT a build input (e.g. a display-name map) must not move the cells signature.
    st = _st(band_results=None)
    base = recipe_from_explore_state(st, _CFG).signature()
    st["fl_channel_names"] = {"0": "Live/Dead renamed"}
    assert recipe_from_explore_state(st, _CFG).signature() == base


def test_labels_memo_keys_on_identity_not_int_id():
    """The labels memo must hold a STRONG reference to the hashed array and validate with `is`, NOT
    id(labels): CPython obmalloc can hand a freed ndarray-wrapper's address to a new array, so an
    int-id key can alias a replaced mask and return a STALE fingerprint — skipping the rebuild after
    a pure outline reshape (the stale-figure bug labels_fingerprint exists to prevent). Guards the
    binding, not a value."""
    st = _st()
    recipe_from_explore_state(st, _CFG)
    cached = st.get("_recipe_labels_fp")
    assert cached is not None
    assert cached[0] is st["labels"]        # strong ref to the actual array (RED if it stores id(labels))


def test_labels_reshape_moves_signature():
    """A pure outline reshape (new labels array, same ids + band content) must move the band
    signature — labels_fingerprint is the only geometry-sensitive band term, so if it went stale the
    reload would show pre-edit cell geometry."""
    st = _st()
    sig1 = recipe_from_explore_state(st, _CFG).signature()
    st["labels"] = np.array([[1, 1], [2, 0]])   # cell 1 reshaped to 2 px; a genuinely different mask
    sig2 = recipe_from_explore_state(st, _CFG).signature()
    assert sig2 != sig1


def test_spike_policy_defaults_to_the_policy_the_ingest_implements():
    """The exclusion policy is a code-version fact, not a config value, so it must ride in the
    signature by DEFAULT — otherwise an art cached before the policy existed keeps its old
    fingerprint, compares equal, and the two policies silently mix in one analysis."""
    from raman.analysis.analysis_ingest import SPIKE_POLICY_ID
    from raman.analysis.build_recipe import from_parts
    assert _band().spike_policy == SPIKE_POLICY_ID
    r = from_parts(np.array([1]), np.array([600.0]), np.array([[1.0]]), {}, {}, None, None, None)
    assert r.spike_policy == SPIKE_POLICY_ID


def test_spike_threshold_moves_the_signature_through_the_preprocess_config():
    # The THRESHOLD needs no field of its own: it is already part of the preprocessor's params.
    from raman.imaging.preprocess import RamanPreprocessor
    from raman.analysis.build_recipe import _preprocess_config_of
    a = _band(preprocess_config=_preprocess_config_of(RamanPreprocessor(despike_threshold=7.0)))
    b = _band(preprocess_config=_preprocess_config_of(RamanPreprocessor(despike_threshold=5.0)))
    assert a.signature() != b.signature()



# --- the substrate-corrected representation --------------------------------------------------
# The corrected arm ships as an EXPLICIT, selectable representation carrying its own policy id.
# Two invariants, and they pull against each other, which is why both are pinned:
#   * a corrected art must never compare equal to a legacy one, and
#   * a legacy art's signature must not have moved the day the feature landed.
# `substrate_policy` therefore enters the payload ONLY when it is set; absence means the old
# representation. See raman/core/substrate.py.
_LEGACY_BAND_SIGNATURE = ("band:a42881dc85cf2e9c4dd558a3eae629c1603af17abe5d80dee4a183b82df54838")
_LEGACY_CELLS_SIGNATURE = ("cells:2d25a8cb07cc3988ac05f139e9121e6b85bf89d87a6676664fa2794a1bb87d67")


def test_the_legacy_signature_is_byte_identical_to_what_it_was_before_the_substrate_arm():
    """A GOLDEN, deliberately. Any conditional-key mistake — folding `substrate_policy: null` into
    the payload unconditionally, say — moves EVERY existing artifact's fingerprint at once, marking
    every cached art in every saved session stale for a feature that is off by default and changed
    nothing about how they were built. This value was captured from the pre-feature code."""
    assert _band().signature() == _LEGACY_BAND_SIGNATURE
    assert BuildRecipe(mode="cells", cells=((1, 10.0, 2.0, 3.0),), fl_by_id={1: {"0": 5.0}},
                       um_per_px=0.5).signature() == _LEGACY_CELLS_SIGNATURE


def test_a_substrate_corrected_recipe_can_never_compare_equal_to_a_legacy_one():
    legacy = _band()
    corrected = _band(substrate_policy="substrate-pc1-projection-v1|ref=blanks-2026-06-02@abc")
    assert corrected.signature() != legacy.signature()
    # and two corrected builds against DIFFERENT measured substrates are different
    # representations too — substrate shape is not reproducible between acquisitions.
    other = _band(substrate_policy="substrate-pc1-projection-v1|ref=areascan-2026-05-26@def")
    assert other.signature() != corrected.signature()


def test_the_policy_is_taken_from_the_preprocessor_so_it_cannot_be_forgotten():
    """The recipe DERIVES the policy from the preprocessor rather than accepting it separately:
    a caller who builds a corrected preprocessor cannot then assemble a recipe that claims the
    legacy representation."""
    from raman.analysis import build_recipe as br
    from raman.core import substrate as sub
    from raman.imaging.preprocess import RamanPreprocessor

    corr = sub.SubstrateCorrection(reference=sub.load_reference("blanks-2026-06-02"))
    pre = RamanPreprocessor(substrate_correction=corr)
    r = br.from_parts(np.array([1]), np.array([600.0]), np.array([[1.0]]), {}, {},
                      np.array([[1]]), 0.5, pre)
    assert r.substrate_policy == corr.token()
    assert br.from_parts(np.array([1]), np.array([600.0]), np.array([[1.0]]), {}, {},
                         np.array([[1]]), 0.5, RamanPreprocessor()).substrate_policy == ""


def test_a_stub_preprocessor_degrades_to_the_legacy_representation():
    """Same degradation contract as `_preprocess_config_of`: a duck-typed stub without the
    policy surface reads as the legacy representation, not as a crash."""
    from raman.analysis import build_recipe as br
    assert br._substrate_policy_of(object()) == ""
    assert br._substrate_policy_of(None) == ""


# --- the recipe's scale is the MEASUREMENT scale, not the registration -----------------------------
#
# recipe.um_per_px decides whether analysis_ingest reports every cell area in µm² or px², so it must be
# the best scale the image actually has. state["um_per_px"] alone is the LANDMARK-FIT scale (four
# export interlocks read it as "is this mount registered"), and reading it here reported px² for images
# carrying a real, downsample-proof micron scale of their own. px² areas are not comparable across
# images at different scales — 0.349 vs 0.698 µm/px on this project's own data is a 4x area difference
# — so pooling them across a plate was silently wrong. See raman.imaging.image_scale.

def test_the_recipe_scale_falls_back_to_the_images_own_metadata():
    st = _st(um_per_px=None, image_um_per_px=0.5109, image_um_per_px_source="image_metadata")
    assert recipe_from_explore_state(st, _CFG).um_per_px == pytest.approx(0.5109), (
        "an image that knows its own micron scale still produced a recipe with no scale, so every "
        "cell area in the analysis would be reported in px²")


def test_the_recipe_scale_prefers_the_landmark_fit():
    st = _st(um_per_px=0.62, image_um_per_px=0.5109, image_um_per_px_source="image_metadata")
    assert recipe_from_explore_state(st, _CFG).um_per_px == pytest.approx(0.62)


def test_the_recipe_has_no_scale_when_nothing_supplied_one():
    # The honest px² case must survive: no fit, no file scale, no objective pick -> no µm².
    st = _st(um_per_px=None, image_um_per_px=None)
    assert recipe_from_explore_state(st, _CFG).um_per_px is None


def test_the_images_own_scale_moves_the_signature():
    # A recalibration must invalidate cached analysis art; so must acquiring the scale by the new
    # route, or an area column silently changes unit behind a stale signature.
    st = _st(um_per_px=None, image_um_per_px=None)
    base = recipe_from_explore_state(st, _CFG).signature()
    st["image_um_per_px"] = 0.5109
    assert recipe_from_explore_state(st, _CFG).signature() != base


def test_the_cells_mode_recipe_uses_the_measurement_scale_too():
    # Cells mode (the BF+FL dot plot) reads the same field and had the same defect.
    st = _st(um_per_px=None, image_um_per_px=0.5109, image_um_per_px_source="image_metadata")
    st["band_results"] = None                       # -> cells mode
    assert recipe_from_explore_state(st, _CFG).um_per_px == pytest.approx(0.5109)
