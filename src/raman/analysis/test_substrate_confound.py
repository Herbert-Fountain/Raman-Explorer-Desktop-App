"""Tests for substrate_confound — the diagnostic that stops the Clustering tab presenting a
beam-fill gradient as chemistry.

The fixtures are SYNTHETIC on purpose. The real session is one well with one verdict; what has to
be proved is that the verdict tracks the thing it names, so the tests build spectra where the
substrate contribution is known by construction and vary it:

* `_dataset(glass=...)` mixes a broad 1097+569 substrate endmember (measured widths, measured
  0.51 amplitude ratio) with a cellular endmember (CH stretch, 1450, Amide I, a NARROW 1097 PO2-)
  at a per-cell glass fraction, then L2-normalises exactly as the app does.
* A "clean" dataset carries the narrow cellular PO2- and NO broad substrate. It must come back
  `proxy not validated` — never `confounded` — because the whole risk of this module is that it
  calls a real phosphodiester band glass.
"""
import numpy as np
import pytest

from raman.analysis import substrate_confound as sc


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------
WN = np.linspace(380.0, 3100.0, 700)


def _g(centre, fwhm, height):
    return height * np.exp(-0.5 * ((WN - centre) / (fwhm / 2.3548)) ** 2)


#: The measured substrate: 1097 at FWHM 117, 569 at FWHM 90 and 0.51x the amplitude, a weak 787,
#: no CH stretch, no 1004 (MEASURED-BLANK.md section 3).
SUBSTRATE = _g(1096.0, 117.0, 1.0) + _g(570.0, 90.0, 0.51) + _g(787.0, 46.0, 0.05)
#: A cell: CH stretch, CH2 deformation, Amide I, phenylalanine, and a NARROW, genuinely cellular
#: phosphodiester band sitting right under the broad substrate one.
CELL = (_g(2940.0, 60.0, 1.0) + _g(1450.0, 40.0, 0.35) + _g(1660.0, 45.0, 0.30)
        + _g(1004.0, 12.0, 0.10) + _g(1095.0, 20.0, 0.12))
#: The same cell WITHOUT the narrow phosphodiester band. Used by the clean-well fixtures below,
#: where the question is whether a validated-substrate well can reach a green verdict; the
#: narrow-PO2- confusion those 0.12 counts create has its own dedicated negative controls above.
CELL_BASE = (_g(2940.0, 60.0, 1.0) + _g(1450.0, 40.0, 0.35) + _g(1660.0, 45.0, 0.30)
             + _g(1004.0, 12.0, 0.10))


def _dataset(n=120, glass_lo=0.0, glass_hi=0.0, bio_scale=1.0, seed=0, noise=0.002):
    """(raw, preprocessed, glass_fraction). ``glass_*`` bracket the per-cell substrate weight;
    ``bio_scale`` sets how much INDEPENDENT chemical variation rides on the cell endmember."""
    rng = np.random.default_rng(seed)
    glass = np.linspace(glass_lo, glass_hi, n)
    bio = rng.normal(0.0, bio_scale, n)
    amount = rng.lognormal(0.0, 0.25, n)
    raw = (amount[:, None] * (CELL[None, :] + bio[:, None] * _g(1660.0, 45.0, 0.30)[None, :])
           + glass[:, None] * SUBSTRATE[None, :]
           + rng.normal(0.0, noise, (n, WN.size)))
    pre = raw / np.linalg.norm(raw, axis=1, keepdims=True)
    return raw, pre, glass


def _pca(pre, k=5):
    from sklearn.decomposition import PCA
    p = PCA(n_components=min(k, pre.shape[0] - 1, pre.shape[1]), random_state=0)
    return p.fit_transform(pre), p.components_


#: A second, INDEPENDENT chemical axis, so a well can have two genuine chemistries to separate.
CHEM_A = _g(2880.0, 40.0, 0.30) + _g(1301.0, 25.0, 0.20)
CHEM_B = _g(1240.0, 35.0, 0.30) + _g(1580.0, 30.0, 0.25)


def _chemical_well(n=300, sub_amp=2.0, sub_cv=0.01, seed=11, noise=0.0005):
    """A well whose EMBEDDING is chemistry, built end to end rather than as a metrics dict.

    Two real cell populations (a discrete `CHEM_A` difference) plus an independent continuous
    `CHEM_B` gradient, on top of the measured substrate at ``sub_amp`` with a per-cell coefficient
    of variation of ``sub_cv``. The defaults reproduce THIS instrument's ideal well: a coverslip
    that dominates the L2 norm (it always does — 57-60% on the real sessions) but is very nearly
    the same under every cell, so it cannot organise anything. Returns (raw, preprocessed, scores,
    components, explained_variance_ratio, kmeans labels).
    """
    from sklearn.cluster import KMeans
    from sklearn.decomposition import PCA
    rng = np.random.default_rng(seed)
    grp = rng.integers(0, 2, n).astype(float)
    grad = rng.normal(0.0, 1.0, n)
    raw = ((CELL_BASE[None, :] + grp[:, None] * CHEM_A[None, :]
            + 0.5 * grad[:, None] * CHEM_B[None, :])
           + (sub_amp * (1.0 + sub_cv * rng.normal(size=n)))[:, None] * SUBSTRATE[None, :]
           + rng.normal(0.0, noise, (n, WN.size)))
    pre = raw / np.linalg.norm(raw, axis=1, keepdims=True)
    p = PCA(n_components=10, random_state=0)
    scores = p.fit_transform(pre)
    labels = KMeans(n_clusters=3, random_state=0, n_init=10).fit_predict(scores)
    return raw, pre, scores, p.components_, p.explained_variance_ratio_, labels


# --------------------------------------------------------------------------
# Band metrics
# --------------------------------------------------------------------------
def test_band_height_measures_above_a_local_baseline():
    """A band riding on a sloping pedestal must return its own height, not the pedestal's."""
    ped = 50.0 + 0.02 * (WN - WN[0])
    y = ped + _g(1096.0, 117.0, 30.0)
    h = sc.band_height(y, WN, sc.BAND_1097, sc.FLANK_1097)
    assert h is not None and 28.0 < float(h[0]) < 31.0


def test_band_height_returns_none_off_axis():
    """A band outside the recorded axis is 'not evaluated', never a number. The caller keys its
    'unmeasured is not a pass' branch on exactly this None."""
    short = np.linspace(380.0, 900.0, 100)
    assert sc.band_height(np.ones((3, 100)), short, sc.BAND_1097, sc.FLANK_1097) is None


def test_band_fwhm_recovers_a_known_width():
    fwhm, peak = sc.band_fwhm(_g(1096.0, 117.0, 30.0), WN, sc.BAND_1097, sc.FLANK_1097)
    assert fwhm == pytest.approx(117.0, abs=6.0)
    assert peak == pytest.approx(1096.0, abs=6.0)


def test_band_fwhm_distinguishes_a_narrow_molecular_band():
    """The whole proxy validation rests on this: a 20 cm-1 PO2- band must not measure as the
    117 cm-1 substrate feature."""
    fwhm, _ = sc.band_fwhm(_g(1095.0, 20.0, 30.0), WN, sc.BAND_1097, sc.FLANK_1097)
    assert fwhm is not None and fwhm < sc.MIN_BAND_FWHM


# --------------------------------------------------------------------------
# Proxy validation — the guard against calling cellular PO2- 'glass'
# --------------------------------------------------------------------------
def test_proxy_is_valid_on_a_substrate_contaminated_dataset():
    raw, _pre, _g_ = _dataset(glass_lo=0.2, glass_hi=3.0)
    gp = sc.glass_proxy(raw, WN)
    assert gp.valid, gp.reasons
    assert gp.metrics["band_1097_fwhm"] > sc.MIN_BAND_FWHM
    assert gp.metrics["partner_band_r"] >= sc.PARTNER_BAND_R_MIN
    assert (sc.PARTNER_RATIO_RANGE[0] <= gp.metrics["partner_band_ratio"]
            <= sc.PARTNER_RATIO_RANGE[1])


def test_proxy_is_refused_when_the_1097_band_is_a_narrow_cellular_one():
    """THE central negative control. A dataset with a real, narrow phosphodiester band at 1095 and
    no substrate at all must NOT be declared confounded — the proxy must refuse itself first."""
    raw, pre, _ = _dataset(glass_lo=0.0, glass_hi=0.0, bio_scale=0.8)
    gp = sc.glass_proxy(raw, WN)
    assert not gp.valid
    # ...and the refusal is filed as a MEASURED absence, not as a failure to measure: every check
    # ran, and every one of them said "this is not the substrate".
    assert gp.absent and not gp.reasons, (gp.absent, gp.reasons)
    assert any("wide" in r or "phosphodiester" in r or "not one source" in r
               or "outside the measured substrate" in r for r in gp.absent_reasons), gp.absent_reasons
    scores, comps = _pca(pre)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores))
    assert rep.verdict == "ok"


def test_proxy_reports_not_evaluated_without_a_raw_arm():
    """A rehydrated art with no RAW layer must land in `not_evaluated`, never in `ok`."""
    gp = sc.glass_proxy(None, None)
    assert not gp.valid and gp.reasons
    # ...and crucially NOT "absent": nothing was measured, so nothing may be declared negative.
    assert not gp.absent and not gp.absent_reasons
    rep = sc.assess({"proxy_valid": False, "proxy_invalid_reasons": gp.reasons,
                     "l2_substrate_share": 0.01, "l2_channel_share": 0.08})
    assert rep.verdict == "caveat" and rep.not_evaluated


def test_the_width_criterion_ALONE_refuses_a_narrow_partnered_band_pair():
    """The width criterion has to do work by itself.

    `test_proxy_is_refused_when_the_1097_band_is_a_narrow_cellular_one` fails validation for
    several reasons at once, so it stays green even with MIN_BAND_FWHM set to 0 — it proves the
    OUTCOME but not the criterion. This fixture is engineered so width is the ONLY thing wrong:
    a narrow 1097 and a narrow 569 in the measured substrate's 0.51 amplitude ratio, varied
    together across cells so the partner correlation is ~1 and every band height is positive.
    Everything except the width says "substrate"; the width says "molecular", and the width must
    win — otherwise a well whose PO2- happens to co-vary with a 569 band would be declared
    contaminated on the strength of a chemical signal.
    """
    n = 60
    narrow = _g(1095.0, 20.0, 1.0) + _g(568.0, 20.0, 0.51)
    amount = np.linspace(0.5, 3.0, n)
    raw = amount[:, None] * narrow[None, :] + np.ones((n, 1)) * CELL[None, :]
    gp = sc.glass_proxy(raw, WN)
    assert gp.metrics["unusable_fraction"] == 0.0
    assert gp.metrics["partner_band_r"] >= sc.PARTNER_BAND_R_MIN
    assert (sc.PARTNER_RATIO_RANGE[0] <= gp.metrics["partner_band_ratio"]
            <= sc.PARTNER_RATIO_RANGE[1])
    assert gp.metrics["band_1097_fwhm"] < sc.MIN_BAND_FWHM
    assert not gp.valid
    assert not gp.reasons, gp.reasons                      # nothing was unmeasurable
    assert len(gp.absent_reasons) == 1 and "wide" in gp.absent_reasons[0], gp.absent_reasons


def _narrow_partnered_dataset(n=60):
    """Bands that LOOK like substrate to every criterion except width: a narrow 1095 and a narrow
    568 in the measured 0.51 ratio, varied together, on top of a cell. Every band height is
    positive, so the proxy is a perfectly good NUMBER — it is just not a measurement of glass."""
    narrow = _g(1095.0, 20.0, 1.0) + _g(568.0, 20.0, 0.51)
    amount = np.linspace(0.5, 3.0, n)
    raw = amount[:, None] * narrow[None, :] + np.ones((n, 1)) * CELL[None, :]
    return raw, raw / np.linalg.norm(raw, axis=1, keepdims=True)


def test_a_computable_but_INVALID_proxy_cannot_produce_a_confound_verdict():
    """The proxy-validity short-circuit, isolated.

    Here the proxy is finite for every cell and correlates with PC1 essentially perfectly — if
    `assess` scored it, the verdict would be "confounded". But the width says the band is
    molecular, not glass, so nothing may be gated on it. This is the failure mode that would
    libel a real chemical axis, and it is the reason validation runs first rather than alongside.
    """
    raw, pre = _narrow_partnered_dataset()
    gp = sc.glass_proxy(raw, WN)
    assert not gp.valid
    assert np.isfinite(gp.primary).all(), "the proxy is computable — that is the whole point"
    scores, comps = _pca(pre)
    # The coupling that WOULD have fired: measured, and large.
    raw_coupling = sc.component_coupling(scores, gp.primary, gp.corroborating)
    assert max(c["r_min"] for c in raw_coupling) >= sc.COMPONENT_PROXY_R_MAX
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores))
    assert rep.verdict != "confounded", rep.findings
    assert not rep.findings


def test_proxy_refuses_a_mismatched_partner_ratio():
    """If 569 is not ~0.5x of 1097 the feature is not the measured substrate, whatever its width."""
    raw = (np.linspace(0.5, 3.0, 60)[:, None] * (_g(1096.0, 117.0, 1.0) + _g(570.0, 90.0, 0.02))
           + np.ones((60, 1)) * CELL[None, :])
    gp = sc.glass_proxy(raw, WN)
    assert not gp.valid
    assert any("h(569)/h(1097)" in r for r in gp.absent_reasons), gp.absent_reasons


# --------------------------------------------------------------------------
# Coupling metrics
# --------------------------------------------------------------------------
def test_component_coupling_finds_the_contaminated_component_and_corroborates_it():
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    gp = sc.glass_proxy(raw, WN)
    scores, _c = _pca(pre)
    comps = sc.component_coupling(scores, gp.primary, gp.corroborating)
    worst = max(comps, key=lambda c: c["r_min"])
    assert worst["r_min"] >= sc.COMPONENT_PROXY_R_MAX
    # corroboration is on 569 alone — a band no cellular phosphodiester occupies
    assert abs(worst["r_corroborating"]) >= sc.COMPONENT_PROXY_R_MAX


def test_component_gate_needs_BOTH_proxies_so_a_cellular_1097_cannot_trip_it_alone():
    """`r_min` is the corroborated magnitude. Fabricate a component that tracks the 1097 proxy
    perfectly but not the 569 one, and the gate must stay shut."""
    n = 80
    p97 = np.linspace(-1, 1, n)
    p569 = np.random.default_rng(1).normal(size=n)
    comps = sc.component_coupling(p97.reshape(n, 1), p97, p569)
    assert abs(comps[0]["r"]) > 0.99
    assert comps[0]["r_min"] < sc.COMPONENT_PROXY_R_MAX
    rep = sc.assess({"proxy_valid": True, "components": comps, "l2_substrate_share": 0.01})
    assert rep.verdict != "confounded"


def test_neighbourhood_coupling_is_high_on_a_gradient_and_null_on_a_permutation():
    """The method-agnostic statistic, with its own null measured rather than assumed."""
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    gp = sc.glass_proxy(raw, WN)
    scores, _c = _pca(pre)
    r, p, n = sc.neighbourhood_coupling(scores[:, :2], gp.primary)
    assert r >= sc.NEIGHBOURHOOD_R_MAX and p < 1e-6 and n == pre.shape[0]
    shuffled = np.random.default_rng(0).permutation(gp.primary)
    r0, _p0, _n0 = sc.neighbourhood_coupling(scores[:, :2], shuffled)
    assert abs(r0) < 0.25, "the null must sit near zero or the threshold means nothing"


def test_cluster_coupling_detects_glass_fraction_bins():
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    gp = sc.glass_proxy(raw, WN)
    scores, _c = _pca(pre)
    from sklearn.cluster import KMeans
    labels = KMeans(n_clusters=3, random_state=0, n_init=10).fit_predict(scores)
    m = sc.cluster_coupling(labels, gp.primary)
    assert m["cluster_eta2"] >= sc.CLUSTER_PROXY_ETA2_MAX
    assert m["n_clusters"] == 3 and len(m["cluster_medians"]) == 3


def test_cluster_coupling_ignores_hdbscan_noise_label():
    """-1 is 'unclustered', not a cluster; counting it as one would invent a group difference."""
    v = np.concatenate([np.zeros(30), np.ones(30), np.full(30, 5.0)])
    lab = np.concatenate([np.zeros(30, int), np.ones(30, int), np.full(30, -1)])
    m = sc.cluster_coupling(lab, v)
    assert m["n_clusters"] == 2 and set(m["cluster_medians"]) == {0, 1}


def test_the_l2_share_finding_requires_a_validated_proxy():
    """The L2-share criterion is window-based and blind to what is IN the window — a real, large
    cellular band at 1095 scores exactly like glass. So it may only be a FINDING once the proxy
    has established that these windows hold substrate in this session; otherwise it is a note.
    (This is not hypothetical: the narrow-partnered fixture puts 45% of the norm in 1050-1150.)"""
    same = {"l2_substrate_share": 0.55, "l2_channel_share": 0.08, "components": [],
            "has_component_scores": False, "neighbourhood_r": 0.85, "n_proxy_cells": 200}
    validated = sc.assess(dict(same, proxy_valid=True))
    unvalidated = sc.assess(dict(same, proxy_valid=False,
                                 proxy_invalid_reasons=["the 1097 band is only 20 cm-1 wide"]))
    assert validated.verdict == "confounded"
    assert any("own the distance metric" in f for f in validated.findings)
    assert unvalidated.verdict == "caveat" and not unvalidated.findings
    assert any("not evidence of contamination" in n for n in unvalidated.notes)


def test_the_l2_share_ALONE_is_a_note_because_it_is_a_property_of_the_COVERSLIP():
    """The L2-share number does not depend on the embedding at all.

    It measures how big the substrate bands are, and on this instrument they are ALWAYS big — the
    real sessions put 57-60% of the norm there in every well, contaminated or not. Left as a
    standalone hard criterion it therefore fires on every well the proxy validates, which is a
    permanent red banner and a banner nobody reads. It may withdraw the plot only when something
    about THIS embedding — a dominant component, the neighbourhood layout, or the cluster overlay —
    is also organised by the substrate.
    """
    base = {"proxy_valid": True, "l2_substrate_share": 0.60, "l2_channel_share": 0.08,
            "components": [], "has_component_scores": False, "n_proxy_cells": 200}
    alone = sc.assess(dict(base, neighbourhood_r=0.05))
    with_coupling = sc.assess(dict(base, neighbourhood_r=0.85))
    assert alone.verdict == "ok", alone.findings
    assert not alone.findings
    assert any("property of this coverslip" in n for n in alone.notes), alone.notes
    # ...and the moment the embedding IS organised by it, the same share becomes a finding.
    assert with_coupling.verdict == "confounded"
    assert any("own the distance metric" in f for f in with_coupling.findings)


def test_l2_substrate_share_measures_the_normalised_matrix():
    raw, pre, _ = _dataset(glass_lo=0.5, glass_hi=3.0)
    m = sc.l2_substrate_share(pre, WN)
    assert m["l2_substrate_share"] > sc.L2_SUBSTRATE_SHARE_MAX
    assert 0.0 < m["l2_channel_share"] < 0.20
    assert set(m["l2_share_by_window"]) == {"1050-1150", "500-650"}


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------
def test_end_to_end_confounded_verdict_and_it_never_blocks():
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    scores, comps = _pca(pre)
    from sklearn.cluster import KMeans
    labels = KMeans(n_clusters=3, random_state=0, n_init=10).fit_predict(scores)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores, cluster_labels=labels))
    assert rep.verdict == "confounded" and rep.confounded and not rep.clean
    assert len(rep.findings) >= 3
    # The verdict vocabulary has no 'blocked': an embedding is exploratory and still draws.
    assert rep.verdict in ("ok", "caveat", "confounded")
    assert not hasattr(rep, "blocked")


def test_findings_name_the_measured_value_and_the_threshold():
    """A reason that survives being copied out of the app has both numbers in it."""
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    scores, comps = _pca(pre)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores))
    for f in rep.findings:
        assert "threshold" in f, f


def test_unmeasurable_is_never_a_pass():
    """The single line that wires 'we could not check' through every downstream consumer."""
    rep = sc.assess({"proxy_valid": True, "components": [], "has_component_scores": True,
                     "neighbourhood_r": None, "l2_substrate_share": None})
    assert rep.verdict == "caveat" and len(rep.not_evaluated) == 3


def test_a_nonlinear_embedding_without_components_is_not_permanently_caveated():
    """t-SNE and UMAP have no components. Treating that as a missing check would put every
    nonlinear tab in permanent 'caveat' and make the amber banner meaningless."""
    rep = sc.assess({"proxy_valid": True, "components": [], "has_component_scores": False,
                     "neighbourhood_r": 0.05, "l2_substrate_share": 0.05, "n_proxy_cells": 200})
    assert rep.verdict == "ok" and not rep.not_evaluated
    assert any("no linear components" in n for n in rep.notes)


def test_a_clean_well_built_END_TO_END_gets_a_GREEN_verdict():
    """There must be a path to green on this instrument, and it must be the ideal well.

    Every other "clean" test in this file hands `assess` a metrics dict built by hand, which is
    exactly why the shipped version could reach a state where no real dataset could pass. This one
    builds spectra: two genuine cell chemistries, and a coverslip at the amplitude the real
    instrument gives (it takes 76% of the L2 norm here, against 57-60% measured) but with a
    per-cell CV of 1% — big, and the same under every cell, so it cannot organise anything.

    The proxy VALIDATES (this is a real substrate, correctly identified). Nothing about the
    embedding is coupled to it: the neighbourhood statistic is ~0.06, the clusters explain none of
    it, and the one component that does track it carries 0.3% of the retained variance. A verdict
    of anything but "ok" here means the diagnostic cannot distinguish a contaminated well from a
    clean one, and a warning shown on every well is a warning nobody reads by well three.
    """
    raw, pre, scores, comps, var, labels = _chemical_well()
    gp = sc.glass_proxy(raw, WN)
    assert gp.valid, gp.reasons              # the substrate IS correctly identified here
    m = sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores, explained_variance_ratio=var, cluster_labels=labels)
    assert m["l2_substrate_share"] > sc.L2_SUBSTRATE_SHARE_MAX      # the coverslip DOES own the norm
    assert m["neighbourhood_r"] < sc.NEIGHBOURHOOD_R_MAX            # ...and organises nothing
    assert m["cluster_eta2"] < sc.CLUSTER_PROXY_ETA2_MAX
    rep = sc.assess(m)
    assert rep.verdict == "ok" and rep.clean, (rep.findings, rep.not_evaluated, rep.warnings)


def test_a_LOW_VARIANCE_contaminated_component_is_a_note_not_the_global_headline():
    """A contaminated minority direction does not withdraw the whole plot.

    Here the coverslip is small (1.6% of the L2 norm, so the L2 criterion is not in play at all)
    and varies enough to land on its own component — but that component is PC3, carrying ~1.4% of
    the retained variance, while PC1 and PC2 are the two real chemistries. Reporting "THIS
    EMBEDDING IS A CELL-vs-GLASS AXIS, NOT CHEMISTRY" over a plot whose visible structure is
    chemistry is false, and it is the false alarm that teaches a user to ignore the true one.

    What the report owes the reader instead is the component: it is named, with its size, in the
    notes.
    """
    raw, pre, scores, comps, var, labels = _chemical_well(sub_amp=0.10, sub_cv=0.15, noise=0.001)
    gp = sc.glass_proxy(raw, WN)
    assert gp.valid, gp.reasons
    m = sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores, explained_variance_ratio=var, cluster_labels=labels)
    tripped = [c for c in m["components"] if (c["r_min"] or 0) >= sc.COMPONENT_PROXY_R_MAX]
    assert len(tripped) == 1 and tripped[0]["component"] == 2, tripped
    assert tripped[0]["variance_share"] < sc.COMPONENT_VARIANCE_MIN
    assert m["l2_substrate_share"] < sc.L2_SUBSTRATE_SHARE_MAX      # isolates the component gate
    rep = sc.assess(m)
    assert rep.verdict != "confounded", rep.findings
    assert not rep.findings
    # ...but the coupling is NOT swallowed: the component is named, with its size.
    assert any("Component 3" in n and "variance" in n for n in rep.notes), rep.notes


def test_clean_metrics_pass():
    rep = sc.assess({"proxy_valid": True, "l2_substrate_share": 0.05, "l2_channel_share": 0.08,
                     "neighbourhood_r": 0.05, "n_proxy_cells": 200,
                     "components": [{"component": 0, "r": 0.1, "p": 0.4, "r_corroborating": 0.05,
                                     "r_min": 0.05, "loading_substrate_share": 0.05}]})
    assert rep.verdict == "ok" and rep.clean and not rep.findings


def test_small_n_is_not_refused_for_an_unremarkable_correlation():
    """|r| alone would refuse a tiny, clean well: at 8 cells an |r| of 0.6 between two noise series
    is ordinary. Both magnitude AND p must trip."""
    rep = sc.assess({"proxy_valid": True, "l2_substrate_share": 0.05, "n_proxy_cells": 8,
                     "components": [{"component": 0, "r": 0.7, "p": 0.06,
                                     "r_corroborating": 0.7, "r_min": 0.7}]})
    assert not rep.findings                       # no confound finding on p = 0.06
    assert rep.verdict == "caveat" and rep.warnings   # but the small n IS reported


def test_to_dict_is_json_native():
    import json
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    scores, comps = _pca(pre)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores))
    json.dumps(rep.to_dict())                      # raises on a numpy scalar

# ==========================================================================================
# THE SUBSTRATE-FREE WELL - the case that made a permanent on-plot warning wrong.
#
# The proxy recognises ONE substrate: the coverslip glass measured in docs/evidence (broad 1097,
# its 569 partner, their ~0.5 amplitude ratio). Run the same code on a well acquired on anything
# that does not produce that signature and every proxy-based check fails. An earlier version read
# those failures as "could not verify" and showed an amber "do not read this plot as chemistry".
# That is backwards, and it is why the operator was right to want the warning off the plots: no
# detectable substrate is the GOOD case, and it has to be silent.
# ==========================================================================================
def _substrate_free_well(**kw):
    """A well with NO substrate contribution whatsoever - the CaF2 / different-coverslip case.

    ``_chemical_well(sub_amp=0.0)`` is literally ``0 * SUBSTRATE``: two real cell chemistries, a
    continuous gradient, noise, and nothing else. The 1020-1180 window holds no band at all.
    """
    return _chemical_well(sub_amp=0.0, **kw)


def test_a_well_with_NO_SUBSTRATE_AT_ALL_is_a_silent_ok():
    """THE regression this whole change is for, end to end from spectra to verdict.

    Every proxy criterion here is unevaluated, and for the best possible reason: the thing they
    measure is not in the data. The proxy must report that as a MEASURED ABSENCE (``absent``), not
    as a gap (``reasons``), and ``assess`` must turn it into a clean ``ok`` carrying no finding, no
    warning and no ``not_evaluated`` entry - nothing any caller could render as an alarm.
    """
    raw, pre, scores, comps, var, labels = _substrate_free_well()
    gp = sc.glass_proxy(raw, WN)

    # Premise: the spectra are FINE. The CH stretch - the strongest genuinely cellular feature -
    # is positive in every cell. What is missing is the substrate, not the data.
    assert gp.metrics["positive_fraction_ch"] == 1.0
    assert gp.metrics["positive_fraction_1097"] < 0.5

    assert not gp.valid                       # there is no glass signature to validate against
    assert gp.absent, "measured absence, not a failed measurement"
    assert not gp.reasons, f"nothing here was unmeasurable: {gp.reasons}"
    assert gp.absent_reasons

    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores, explained_variance_ratio=var, cluster_labels=labels))
    assert rep.verdict == "ok" and rep.clean, (rep.findings, rep.not_evaluated, rep.warnings)
    assert not rep.findings, rep.findings
    assert not rep.warnings, rep.warnings
    assert not rep.not_evaluated, rep.not_evaluated
    # The notes explain the silence rather than warning through it, and they are honest about the
    # limit of the claim: this proxy sees ONE substrate.
    assert any("No substrate signature" in n for n in rep.notes), rep.notes
    assert any("invisible to it" in n for n in rep.notes), rep.notes


def test_the_undefined_partner_correlation_does_not_become_a_caveat():
    """The single line a reviewer flagged as the remaining route to a warning on a clean well.

    With no 1097 band there is no usable cell, so ``partner_band_r`` is None - PARTNER_BAND_R_MIN
    has nothing to correlate. That None is a CONSEQUENCE of the absence already measured, not an
    independent unknown, and filing it under ``reasons`` would drag the whole verdict back to
    "caveat" through the one door this change exists to close.
    """
    raw, _pre, _s, _c, _v, _l = _substrate_free_well()
    gp = sc.glass_proxy(raw, WN)
    assert gp.metrics["partner_band_r"] is None, "premise: there is no band pair to correlate"
    assert not any("partner correlation" in r for r in gp.reasons), gp.reasons
    assert gp.absent


def test_a_genuinely_unmeasurable_well_is_NOT_called_absent():
    """The control for the test above, and the direction in which being wrong would matter.

    Two cells carrying a real, broad substrate band: the partner correlation needs >= 3 cells and
    cannot be computed. Nothing here says the substrate is missing - it plainly is not - so this
    must stay "caveat". If ``absent`` were set on any uncomputable check, a well nobody could check
    would report as a well that was checked and found clean.
    """
    raw, pre, _gl = _dataset(n=2, glass_lo=1.0, glass_hi=1.2)
    gp = sc.glass_proxy(raw, WN)
    assert not gp.valid
    assert not gp.absent, "unknown is not absent"
    assert any("partner correlation" in r for r in gp.reasons), gp.reasons
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=None, spectra_raw=raw, wn_raw=WN))
    assert rep.verdict == "caveat" and rep.not_evaluated


def test_a_dead_CH_stretch_is_unmeasurable_not_absent():
    """The CH stretch is the cell-amount denominator of both proxies and the strongest genuinely
    cellular band there is. If it does not rise above its own baseline in most cells these are not
    usable cell spectra, and nothing may be concluded from them - INCLUDING that the substrate is
    absent. Unknown, not clean.

    The fixture inverts the CH window rather than emptying it, because an EMPTY window still
    measures positive: h() is a max over the band, and the max of noise sits above the chord
    through the flank medians. To drive h(CH) negative the flanks have to sit ABOVE the band, so
    this builds spectra with structure at 2700 and 3075 and a hole where the CH stretch belongs —
    which is what a mis-calibrated or wrongly-cropped high-wavenumber arm looks like.
    """
    rng = np.random.default_rng(5)
    broken = _g(2700.0, 80.0, 1.0) + _g(3075.0, 40.0, 1.0) + _g(1004.0, 12.0, 0.1)
    raw = (rng.lognormal(0.0, 0.2, 40)[:, None] * broken[None, :]
           + rng.normal(0.0, 1e-4, (40, WN.size)))
    gp = sc.glass_proxy(raw, WN)
    assert gp.metrics["positive_fraction_ch"] < 0.5, "premise: the CH denominator is dead"
    assert not gp.valid and not gp.absent, (gp.absent, gp.absent_reasons)
    assert any("CH-stretch denominator" in r for r in gp.reasons), gp.reasons


def test_absence_does_not_disarm_the_diagnostic_on_a_well_that_IS_contaminated():
    """The control that stops the silent-ok path being a blanket amnesty: the same code, on the
    well the module was written against, still reaches "confounded". A fix that silenced
    everything would pass every other clean-side test in this file."""
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    gp = sc.glass_proxy(raw, WN)
    assert gp.valid and not gp.absent
    scores, comps = _pca(pre)
    from sklearn.cluster import KMeans
    labels = KMeans(n_clusters=3, random_state=0, n_init=10).fit_predict(scores)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores, cluster_labels=labels))
    assert rep.verdict == "confounded" and rep.findings


# ==========================================================================================
# There is no presentation layer, and one must not quietly grow back.
# ==========================================================================================
def test_the_module_exposes_NO_rendering_surface():
    """``banner_html``, ``caption_line``, ``cluster_verdict_html``, ``banner_bullets``,
    ``axis_notes``, ``csv_column_suffix`` and ``STILL_VALID_USES`` were removed on 2026-07-22 at the
    operator's instruction: no substrate warning on or around the clustering plots, and none welded
    onto an exported column name either.

    This module is a MEASUREMENT. The way that decision gets quietly undone is somebody adding a
    small helper here that returns a bit of HTML "just for the tooltip", so the absence is pinned
    rather than left to be noticed. ``to_dict`` stays - it is a record, not a rendering.
    """
    for name in ("banner_html", "caption_line", "cluster_verdict_html", "banner_bullets",
                 "axis_notes", "csv_column_suffix", "STILL_VALID_USES"):
        assert not hasattr(sc, name), (
            f"substrate_confound.{name} is back - the substrate verdict must not render itself. "
            "If the operator asked for it, say so here and drop this name from the list.")
    assert not hasattr(sc.SubstrateReport(), "bullets")     # the banner's bullet list


def test_the_report_carries_no_markup():
    """Findings and notes are prose a human reads, not fragments something paints. A
    ``<span style='color:#b00020'>`` reaching a caller is the on-plot warning growing back through
    the report object."""
    raw, pre, _ = _dataset(glass_lo=0.2, glass_hi=3.0)
    scores, comps = _pca(pre)
    rep = sc.assess(sc.embedding_confound_metrics(
        spectra=pre, wn=WN, coords=scores[:, :2], spectra_raw=raw, wn_raw=WN,
        components=comps, scores=scores))
    import re
    assert rep.findings, "premise: this well HAS findings to inspect"
    # A bare "<" is legitimate \u2014 the findings quote thresholds like "|rho| < 0.50". What must not
    # appear is a TAG or the warning glyph the removed banner keyed its red treatment on.
    for text in rep.findings + rep.notes + rep.warnings + rep.not_evaluated:
        assert not re.search(r"</?[a-zA-Z]", text), text
        assert "\u26a0" not in text, text
