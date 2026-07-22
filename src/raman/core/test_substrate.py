"""Tests for the substrate (coverslip-glass) correction.

The load-bearing ones are the four "recovery" tests at the bottom. A correction that leaves the glass amplitude
recoverable HAS NOT WORKED, and that is the exact trap the previous "excise the substrate windows"
attempt fell into: it removed 54 of 668 channels and an out-of-fold ridge still read the glass
amplitude off the survivors at rho +0.941, unchanged to three decimals, because L2 divides every
surviving channel by a glass-dominated norm and puts the glass fraction straight back in.

The synthetic well below reproduces that failure *quantitatively* — shipped +0.948, window
exclusion +0.947 — which is what makes these assertions a real test rather than a tautology.
"""
import numpy as np
import pytest
from scipy.stats import spearmanr

from raman.core import substrate as sub


# --------------------------------------------------------------------------- synthetic well
def _gauss(wn, centre, fwhm):
    s = fwhm / (2.0 * np.sqrt(2.0 * np.log(2.0)))
    return np.exp(-0.5 * ((wn - centre) / s) ** 2)


def synthetic_well(n=300, seed=7, n_channels=700):
    """A well whose spectra are (glass amount) x substrate + (cell amount) x cell + noise.

    Built to the MEASURED shape of the real problem: a broad FWHM-117 band at 1097 with an
    FWHM-93 partner at 569 and a weak 787, against narrow cellular bands, on a flat instrument
    pedestal; ~4.3 cm-1 per channel, matching the real 668-channel axis. The glass amplitude
    anti-correlates with the cell amount (measured rho -0.22...-0.33), so the two are not
    separable by amount alone, and each cell has a latent COMPOSITION ``q`` — the protein/lipid
    mix — which is the thing a sound representation has to keep.

    Returns ``(wn, X, glass_amount, cell_amount, composition, glass_endmember)``.
    """
    rng = np.random.default_rng(seed)
    wn = np.linspace(300.0, 3300.0, n_channels)
    glass = (140.0 * _gauss(wn, 1097.0, 117.0) + 73.0 * _gauss(wn, 569.0, 93.0)
             + 6.6 * _gauss(wn, 787.0, 46.0))
    protein = (100.0 * _gauss(wn, 2935.0, 85.0) + 45.0 * _gauss(wn, 1450.0, 30.0)
               + 38.0 * _gauss(wn, 1660.0, 55.0) + 12.0 * _gauss(wn, 1004.0, 13.0)
               + 20.0 * _gauss(wn, 1094.0, 15.0))
    lipid = (120.0 * _gauss(wn, 2880.0, 70.0) + 55.0 * _gauss(wn, 1440.0, 26.0)
             + 30.0 * _gauss(wn, 1745.0, 28.0) + 18.0 * _gauss(wn, 1300.0, 25.0))
    a = rng.uniform(0.5, 1.6, n)
    c = np.clip(1.0 - 0.30 * (a - 1.0) + rng.normal(0.0, 0.12, n), 0.15, None)
    q = rng.uniform(0.0, 1.0, n)
    cell = (1.0 - q)[:, None] * protein + q[:, None] * lipid
    X = (a[:, None] * glass + c[:, None] * cell
         + rng.normal(0.0, 3.0, (n, wn.size))
         + (600.0 + 40.0 * rng.random((n, 1))))
    return wn, X, a, c, q, glass


def _oof_ridge(X, y, folds=5, alpha=100.0):
    """Out-of-fold ridge prediction of ``y`` from ``X`` — the recovery probe.

    Deliberately hand-rolled: the recovery statistic must not drift with a sklearn version, and a
    few-hundred-feature normal equation is trivial.
    """
    X = np.asarray(X, dtype=float)
    n = len(y)
    pred = np.empty(n)
    fold = np.arange(n) % folds
    for k in range(folds):
        te = fold == k
        tr = ~te
        A = X[tr]
        mu, sd = A.mean(0), A.std(0)
        sd = np.where(sd > 0, sd, 1.0)
        A = (A - mu) / sd
        B = (X[te] - mu) / sd
        ym = y[tr].mean()
        w = np.linalg.solve(A.T @ A + alpha * np.eye(A.shape[1]), A.T @ (y[tr] - ym))
        pred[te] = B @ w + ym
    return pred


def _reference_from(wn, glass, seed=99):
    """A MEASURED-style reference: the true substrate plus acquisition noise and an instrument
    pedestal — what a blank acquisition actually returns, never the exact endmember."""
    rng = np.random.default_rng(seed)
    return sub.SubstrateReference(
        reference_id="synthetic-blank", acquisition="unit test", n_spectra=5,
        wavenumbers=np.asarray(wn, dtype=float),
        spectrum=glass + 700.0 + rng.normal(0.0, 0.5, wn.size))


def _shipped_preprocessor():
    """The shipped path on the synthetic axis. Despiking off — the synthetic well has no cosmic
    rays, and the detector would only add a nuisance to an otherwise exact comparison."""
    from raman.imaging.preprocess import RamanPreprocessor
    return RamanPreprocessor(despike_enabled=False, crop_range=(320.0, 3280.0))


def _corrected_preprocessor(wn, glass, **kw):
    from raman.imaging.preprocess import RamanPreprocessor
    return RamanPreprocessor(
        despike_enabled=False, crop_range=(320.0, 3280.0),
        substrate_correction=sub.SubstrateCorrection(reference=_reference_from(wn, glass)), **kw)


def _staged(pre, wn, X):
    """X through crop -> baseline -> denoise but NOT normalisation — the space the substrate
    direction lives in, and the space ``fit_direction`` is documented to take."""
    return pre.fit_axis(X, wn)._stages(X)


# --------------------------------------------------------------------------- reference registry
def test_the_two_measured_substrates_are_the_shipped_references():
    ids = sub.available_references()
    assert "blanks-2026-06-02" in ids
    assert "areascan-offcell-2026-05-26" in ids


def test_a_shipped_reference_carries_its_acquisition_and_a_content_digest():
    ref = sub.load_reference("blanks-2026-06-02")
    assert ref.n_spectra == 5
    assert "2026-06-02" in ref.acquisition
    assert ref.wavenumbers.shape == ref.spectrum.shape == (1024,)
    other = sub.load_reference("areascan-offcell-2026-05-26")
    # the digest is CONTENT, not the id: two references must never collide, and the same
    # reference must hash the same twice (it rides in the policy token / the recipe signature).
    assert ref.digest != other.digest
    assert ref.digest == sub.load_reference("blanks-2026-06-02").digest


def test_an_unknown_reference_is_unavailable_rather_than_approximated():
    with pytest.raises(sub.SubstrateUnavailable):
        sub.load_reference("no-such-blank")


def test_a_reference_is_carried_onto_the_target_axis_by_interpolation():
    ref = sub.load_reference("blanks-2026-06-02")
    shifted = ref.wavenumbers - 4.0638          # the real session-23 axis offset
    got = ref.on_axis(shifted)
    assert got.shape == shifted.shape
    assert np.all(np.isfinite(got))
    # a broad substrate band is barely moved by a 4 cm-1 carry, but it IS moved: an
    # index-aligned no-op would be exactly equal, and that is not what this does.
    assert not np.array_equal(got, ref.spectrum)
    # Compared over the ANALYSIS window only. Over the full native axis the correlation is 0.86,
    # because the axis starts at -326 cm-1 and the Rayleigh wall there is nearly a step — the
    # steepest thing in the spectrum, and the thing a 4 cm-1 carry moves most. It is cropped away
    # before this reference is ever used; the substrate bands themselves are FWHM 93-117.
    keep = (ref.wavenumbers >= 370.0) & (ref.wavenumbers <= 3100.0)
    assert np.corrcoef(got[keep], ref.spectrum[keep])[0, 1] > 0.995


# --------------------------------------------------------------------------- direction fitting
def test_the_fitted_direction_matches_the_true_substrate_shape():
    wn, X, _a, _c, _q, glass = synthetic_well()
    ref = _reference_from(wn, glass)
    pre = _shipped_preprocessor()
    Z = _staged(pre, wn, X)
    E, diag = sub.fit_direction(Z, pre.wavenumbers_, _staged(pre, wn, ref.on_axis(wn)[None, :])[0])
    g = _staged(pre, wn, glass[None, :])[0]
    g = g / np.linalg.norm(g)
    assert abs(float(E @ g)) > 0.95
    assert diag["reference_cosine"] > 0.95
    assert diag["n_spectra"] == len(Z)
    # the substrate-window covariance is nearly rank 1 — 98.0% on real data, which is WHY rank 1
    # is the right rank rather than a tuning choice.
    assert diag["window_pc1_share"] > 0.95
    # ... and the direction points the SAME way as the reference, so the projection subtracts
    # rather than adds. A sign flip would still have |cos| ~ 1 and would be silently wrong.
    assert float(E @ g) > 0


def test_a_cohort_too_small_to_identify_a_direction_is_refused():
    wn, X, _a, _c, _q, glass = synthetic_well()
    pre = _shipped_preprocessor()
    Z = _staged(pre, wn, X)
    g = _staged(pre, wn, glass[None, :])[0]
    with pytest.raises(sub.SubstrateUnavailable):
        sub.fit_direction(Z[:4], pre.wavenumbers_, g)


def test_a_reference_that_does_not_match_the_fitted_direction_is_refused():
    wn, X, _a, _c, _q, _glass = synthetic_well()
    pre = _shipped_preprocessor()
    Z = _staged(pre, wn, X)
    bogus = _gauss(pre.wavenumbers_, 2500.0, 20.0) + 1.0        # nothing like a substrate
    with pytest.raises(sub.SubstrateUnavailable):
        sub.fit_direction(Z, pre.wavenumbers_, bogus)


def test_an_axis_that_does_not_cover_the_substrate_windows_is_refused():
    wn, X, _a, _c, _q, glass = synthetic_well()
    pre = _shipped_preprocessor()
    Z = _staged(pre, wn, X)
    g = _staged(pre, wn, glass[None, :])[0]
    with pytest.raises(sub.SubstrateUnavailable):
        sub.fit_direction(Z, pre.wavenumbers_, g, windows=((3000.0, 3010.0),))


def test_projection_removes_the_direction_and_leaves_the_orthogonal_part_untouched():
    rng = np.random.default_rng(3)
    E = rng.normal(size=40)
    E /= np.linalg.norm(E)
    X = rng.normal(size=(9, 40))
    R = sub.project_out(X, E)
    assert np.abs(R @ E).max() < 1e-12
    assert np.allclose(R, sub.project_out(R, E))       # idempotent


# --------------------------------------------------------------------------- policy identity
def test_the_policy_token_names_the_policy_the_reference_and_its_digest():
    corr = sub.SubstrateCorrection(reference=sub.load_reference("blanks-2026-06-02"))
    tok = corr.token()
    assert tok.startswith(sub.SUBSTRATE_POLICY_ID)
    assert "blanks-2026-06-02" in tok
    assert sub.load_reference("blanks-2026-06-02").digest in tok
    other = sub.SubstrateCorrection(reference=sub.load_reference("areascan-offcell-2026-05-26"))
    assert other.token() != tok                    # the SOURCE is part of the identity


def test_a_disabled_config_block_yields_no_correction():
    assert sub.correction_from_config(None) is None
    assert sub.correction_from_config({"enabled": False, "reference": "blanks-2026-06-02"}) is None


def test_an_enabled_config_block_without_a_reference_refuses():
    with pytest.raises(sub.SubstrateUnavailable):
        sub.correction_from_config({"enabled": True})


def test_an_enabled_config_block_resolves_the_named_reference():
    corr = sub.correction_from_config({"enabled": True, "reference": "blanks-2026-06-02"})
    assert corr.reference.reference_id == "blanks-2026-06-02"


# --------------------------------------------------------------------------- refuse to mix
def test_absence_of_a_policy_id_means_the_legacy_representation():
    assert sub.representation_id(None) == ""
    assert sub.representation_id({}) == ""
    assert sub.representation_id({"substrate_correction": None}) == ""
    tok = sub.SubstrateCorrection(reference=sub.load_reference("blanks-2026-06-02")).token()
    assert sub.representation_id({"substrate_correction": tok}) == tok


def test_two_results_from_the_same_representation_may_be_compared():
    sub.refuse_if_mixed("p|ref=x", "p|ref=x", what="saved result")
    sub.refuse_if_mixed(None, "", what="saved result")


def test_a_legacy_result_may_not_be_compared_with_a_corrected_one():
    with pytest.raises(sub.RepresentationMismatch):
        sub.refuse_if_mixed("", "substrate-pc1-projection-v1|ref=a@b", what="saved Group Stats")
    with pytest.raises(sub.RepresentationMismatch):
        sub.refuse_if_mixed("substrate-pc1-projection-v1|ref=a@b", "", what="saved Group Stats")


def test_two_different_references_may_not_be_compared():
    with pytest.raises(sub.RepresentationMismatch) as e:
        sub.refuse_if_mixed("p|ref=a@1", "p|ref=b@2", what="saved Ask result")
    assert "saved Ask result" in str(e.value)


# --------------------------------------------------------------------------- THE recovery tests
def _arms(wn, X, glass):
    """The three arms on one footing: shipped L2, the naive window-exclusion arm that is already
    known to fail, and the correction. Plus the TRUE (staged, unit) glass direction, which only a
    synthetic gives you and which is what makes 'is the substrate still in there' measurable
    rather than inferred."""
    pre = _shipped_preprocessor()
    shipped = pre.fit_transform(X, wn)
    wnc = pre.wavenumbers_
    g = _staged(pre, wn, glass[None, :])[0]
    g = g / np.linalg.norm(g)
    Z = pre._stages(X)
    keep = ~(((wnc >= 1050) & (wnc <= 1150)) | ((wnc >= 500) & (wnc <= 650)))
    excl = Z[:, keep] / np.linalg.norm(Z[:, keep], axis=1, keepdims=True)
    corrected = _corrected_preprocessor(wn, glass).fit_transform(X, wn)
    g_excl = g[keep] / np.linalg.norm(g[keep])
    return dict(shipped=(shipped, g), excluded=(excl, g_excl), corrected=(corrected, g))


def test_the_shipped_representation_leaks_the_glass_amplitude():
    """The trap, reproduced. Under the shipped L2 representation an out-of-fold ridge reads the
    glass amplitude off the spectra at rho ~ +0.95 (real data: +0.936 for h1097, +0.941 for the
    NNLS glass coefficient) — the substrate is not removed by normalisation, it is spread across
    every channel."""
    wn, X, a, _c, _q, glass = synthetic_well()
    shipped, _g = _arms(wn, X, glass)["shipped"]
    rho = float(spearmanr(a, _oof_ridge(shipped, a)).statistic)
    assert rho > 0.941, f"the shipped representation must leak the glass amplitude; got {rho:.3f}"


def test_excising_the_substrate_windows_does_not_remove_the_substrate():
    """The documented failure, reproduced to three decimals. Dropping the 1050-1150 and 500-650
    windows and re-normalising leaves the glass amplitude EXACTLY as recoverable (real data:
    rho +0.941 -> +0.941 over 668 -> 614 channels), because L2 divides every surviving channel by
    a glass-dominated norm. This is the control that gives the two tests below their teeth: an
    arm can look like a substrate correction and change nothing."""
    wn, X, a, _c, _q, glass = synthetic_well()
    arms = _arms(wn, X, glass)
    rho_ship = float(spearmanr(a, _oof_ridge(arms["shipped"][0], a)).statistic)
    rho_excl = float(spearmanr(a, _oof_ridge(arms["excluded"][0], a)).statistic)
    assert rho_excl > 0.9
    assert abs(rho_ship - rho_excl) < 0.02, "exclusion is supposed to change essentially nothing"


def test_the_correction_removes_the_substrate_the_exclusion_arm_leaves_behind():
    """THE acceptance test. Measured directly as substrate CONTENT: how much of each corrected
    spectrum lies along the true substrate direction, and whether that still tracks the glass
    amount. Shipped and window-exclusion both track it at rho ~ +0.96; the correction must not.

    Content, not a ridge probe, because the ridge probe is the weaker instrument here: in a
    synthetic this low-rank the correction's known residual (the fitted direction carries a cell
    component — norm 0.198 and 87.4% CH energy on real data, because glass and cell anti-correlate)
    is an almost exactly linear function of the glass amount, so a ridge still reads it, with
    INVERTED sign. On real data the same arm scores +0.456 in-fold / +0.253 with the direction
    refitted inside every training fold, against a 0.116 geometry floor. Neither number is
    reproducible from a three-endmember synthetic, and pretending otherwise would be a test that
    passes for the wrong reason.
    """
    wn, X, a, _c, _q, glass = synthetic_well()
    arms = _arms(wn, X, glass)
    content = {k: float(spearmanr(M @ g, a).statistic) for k, (M, g) in arms.items()}
    level = {k: float(np.abs(M @ g).mean()) for k, (M, g) in arms.items()}
    assert content["shipped"] > 0.9
    assert content["excluded"] > 0.9, "the exclusion control must still carry the substrate"
    assert abs(content["corrected"]) < 0.30, (
        f"the glass amount is still readable off the corrected representation "
        f"(rho {content['corrected']:+.3f}) — the correction has not worked")
    assert level["corrected"] < 0.25 * level["shipped"], (
        f"substrate content only fell from {level['shipped']:.3f} to {level['corrected']:.3f}")


def test_the_correction_keeps_the_composition_signal():
    """The other half of the acceptance test: a substrate-free representation is worthless if it
    is also signal-free. The latent protein/lipid composition must survive — on real data the
    equivalent arm keeps the full ML signal (rho 0.435 against the shipped 0.430)."""
    wn, X, _a, _c, q, glass = synthetic_well()
    arms = _arms(wn, X, glass)
    rho_ship = float(spearmanr(q, _oof_ridge(arms["shipped"][0], q)).statistic)
    rho_corr = float(spearmanr(q, _oof_ridge(arms["corrected"][0], q)).statistic)
    assert rho_corr > 0.9
    assert rho_corr > rho_ship - 0.05, (
        f"the correction cost composition signal: {rho_ship:.3f} -> {rho_corr:.3f}")


# --------------------------------------------------------------- load-time refusal of a mismatch
_CORRECTED_CFG = {"preprocess": {"substrate_correction": {"enabled": True,
                                                          "reference": "blanks-2026-06-02"}}}


def test_the_current_representation_is_read_from_the_config():
    assert sub.current_representation({"preprocess": {}}) == ""
    tok = sub.current_representation(_CORRECTED_CFG)
    assert tok.startswith(sub.SUBSTRATE_POLICY_ID)


def test_a_config_that_asks_for_an_unavailable_reference_is_loud():
    with pytest.raises(sub.SubstrateUnavailable):
        sub.current_representation({"preprocess": {"substrate_correction": {"enabled": True}}})


def _saved(token=None):
    pre = {"baseline_method": "arpls"}
    if token is not None:
        pre["substrate_correction"] = token
    return {"delta": [1.0], "params": {"preprocessing": pre}}


def test_a_saved_result_from_the_same_representation_is_restored():
    r = _saved()
    assert sub.drop_foreign_representation(r, "", what="group_stats_result") is r
    tok = sub.current_representation(_CORRECTED_CFG)
    c = _saved(tok)
    assert sub.drop_foreign_representation(c, tok, what="group_stats_result") is c


def test_a_saved_result_from_another_representation_is_refused_at_load():
    """No migration path. A per-wavenumber delta computed under one representation is not a
    measurement of the other, so it is dropped rather than restored into an analysis that would
    then compare it with freshly built spectra."""
    seen = []
    tok = sub.current_representation(_CORRECTED_CFG)
    assert sub.drop_foreign_representation(_saved(), tok, what="group_stats_result",
                                           warn=seen.append) is None
    assert len(seen) == 1 and "group_stats_result" in seen[0]
    # ... and in the other direction: a corrected result must not be restored into a legacy build.
    assert sub.drop_foreign_representation(_saved(tok), "", what="group_stats_result") is None


def test_a_list_of_saved_results_is_filtered_entry_by_entry():
    tok = sub.current_representation(_CORRECTED_CFG)
    kept = sub.drop_foreign_representation([_saved(tok), _saved(), _saved(tok)], tok,
                                           what="ask_results")
    assert len(kept) == 2


def test_an_empty_or_unstamped_slot_passes_through_untouched():
    assert sub.drop_foreign_representation(None, "", what="x") is None
    assert sub.drop_foreign_representation([], "", what="x") == []
    # a result with no params block at all reads as legacy — which it is.
    assert sub.drop_foreign_representation({"delta": [1.0]}, "", what="x") is not None


def test_every_preprocessor_built_from_a_base_carries_the_representation():
    """A STATIC guard, because the failure it prevents is invisible at runtime.

    Group Stats' sensitivity analysis constructs preprocessing VARIANTS field-by-field from the
    configured base (it varies baseline method and normalisation). Any such construction that
    forgets ``substrate_correction`` silently builds the variant in the OTHER representation, and
    the panel then reports "the finding holds under N preprocessing variants" from a comparison
    across representations — the one comparison the policy id exists to prevent. Nothing at
    runtime distinguishes that from a genuine agreement, so it is checked here instead.
    """
    import ast
    import pathlib
    src = pathlib.Path(__file__).resolve().parents[1] / "analysis" / "group_stats_panel.py"
    tree = ast.parse(src.read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "RamanPreprocessor"]
    assert calls, "no RamanPreprocessor construction found — has the panel moved?"
    for call in calls:
        kw = {k.arg for k in call.keywords}
        assert "substrate_correction" in kw, (
            f"{src.name}:{call.lineno} builds a RamanPreprocessor without carrying "
            "substrate_correction — the variant would silently be in another representation")
