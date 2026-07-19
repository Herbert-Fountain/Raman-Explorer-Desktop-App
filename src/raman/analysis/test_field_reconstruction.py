"""Tests for field_reconstruction — the Phase-2 Optimal Sensor Placement analysis.

Built on a SYNTHETIC fixture (§5 of the Phase-2 prompt): a known smooth 2-D scalar field
is sampled on a hex grid over a cell, so kriging can be asserted to recover the field and the
accuracy-vs-N curve can be asserted to rise then plateau. There is no real dense-grid
acquisition on disk yet; when one exists it drops in with no code change.

Scientific pre-registration under test (config §8): 3 pooled-PCA scores + CH-stretch band as
the krigeable targets; Matern(nu=1.5) kernel; leave-one-cell-out kernel provenance;
N = 1..15 sweep; plateau knee = smallest N with R²(N) >= 0.95·A; 2000-resample bootstrap.
"""
from __future__ import annotations

import numpy as np
import pytest

from raman.analysis import field_reconstruction as fr


# --------------------------------------------------------------------------- fixtures

def _hex_grid(n_rows=8, n_cols=8, pitch=1.0):
    """A simple hex (row-offset) lattice of XY points — the shape a Phase-1 grid produces."""
    pts = []
    dy = pitch * np.sqrt(3.0) / 2.0
    for r in range(n_rows):
        for c in range(n_cols):
            x = c * pitch + (0.5 * pitch if (r % 2) else 0.0)
            y = r * dy
            pts.append((x, y))
    return np.asarray(pts, dtype=float)


def _radial_field(xy, cx, cy, scale):
    """A smooth radial Gaussian bump centred at (cx, cy) — the 'known field' to recover."""
    d2 = (xy[:, 0] - cx) ** 2 + (xy[:, 1] - cy) ** 2
    return np.exp(-d2 / (2.0 * scale ** 2))


def _spectrum_from_scalar(value, wn, rng):
    """Build a synthetic preprocessed-like spectrum whose dominant variation encodes ``value``
    (so pooled PCA's PC1 tracks the planted field) plus a CH-stretch bump scaled by ``value``."""
    shape = np.sin(wn / 180.0)                      # a fixed spectral shape
    ch = np.where((wn >= 2820) & (wn <= 2980), 1.0, 0.0)
    noise = rng.standard_normal(wn.size) * 1e-3
    return value * shape + value * ch + noise


# --------------------------------------------------------------------------- config

def test_config_from_dict_resolves_named_band():
    cfg = fr.FieldReconConfig.from_config({
        "field_reconstruction": {"pca_components": 3, "sanity_band": "CH stretch",
                                 "n_max": 15, "bootstrap_n": 2000},
        "sanity_bands": [{"name": "CH stretch", "center": 2900, "hw": 80}],
    })
    assert cfg.pca_components == 3
    assert cfg.band_center == 2900
    assert cfg.band_hw == 80
    assert cfg.n_max == 15
    assert cfg.bootstrap_n == 2000
    assert cfg.matern_nu == 1.5          # locked default


def test_config_defaults_are_the_preregistered_values():
    cfg = fr.FieldReconConfig()
    assert cfg.pca_components == 3
    assert list(cfg.table_rows) == [1, 3, 5, 8, 10, 15]
    assert cfg.min_heldout == 15
    assert cfg.plateau_frac == 0.95
    assert cfg.marginal_gain_thresh == 0.01
    assert cfg.bootstrap_n == 2000
    assert cfg.seed == 42


# --------------------------------------------------------------------------- target reduction

def test_band_intensity_is_mean_over_window():
    wn = np.linspace(400, 3100, 400)
    spec = np.where((wn >= 2820) & (wn <= 2980), 3.0, 0.0)
    val = fr.band_intensity(spec[None, :], wn, 2900, 80)
    assert val.shape == (1,)
    assert val[0] == pytest.approx(3.0)


def test_reduce_targets_shapes_names_and_sub_order():
    rng = np.random.default_rng(0)
    wn = np.linspace(400, 3100, 220)
    point_spectra = {}
    for cid in (1, 2, 3):
        subs = {}
        for k in range(6):
            subs[k] = _spectrum_from_scalar(0.2 * k + cid, wn, rng)
        # deliberately insert sub indices out of order to prove sorting
        point_spectra[cid] = {k: subs[k] for k in (3, 0, 5, 1, 4, 2)}
    cfg = fr.FieldReconConfig(pca_components=3)
    targets, names = fr.reduce_targets(point_spectra, wn, cfg)
    assert names == ["PC1", "PC2", "PC3", "CH stretch"]
    assert set(targets) == {1, 2, 3}
    assert targets[1]["values"].shape == (6, 4)
    assert list(targets[1]["sub"]) == [0, 1, 2, 3, 4, 5]


def test_reduce_targets_pca_is_seeded_reproducible():
    rng = np.random.default_rng(1)
    wn = np.linspace(400, 3100, 200)
    ps = {c: {k: _spectrum_from_scalar(0.3 * k + c, wn, rng) for k in range(5)}
          for c in (1, 2, 3, 4)}
    cfg = fr.FieldReconConfig(pca_components=3)
    t1, _ = fr.reduce_targets(ps, wn, cfg)
    t2, _ = fr.reduce_targets(ps, wn, cfg)
    for c in ps:
        assert np.allclose(t1[c]["values"], t2[c]["values"])


# --------------------------------------------------------------------------- kriging / GP

def test_krige_recovers_smooth_field():
    xy = _hex_grid(9, 9, pitch=1.0)
    vals = _radial_field(xy, cx=4.0, cy=3.5, scale=2.5)
    rng = np.random.default_rng(3)
    idx = rng.permutation(len(xy))
    train, test = idx[:55], idx[55:]
    cfg = fr.FieldReconConfig()
    pred, sd = fr.krige_predict(xy[train], vals[train], xy[test],
                                length_scale=2.5, config=cfg)
    ss_res = float(np.sum((vals[test] - pred) ** 2))
    ss_tot = float(np.sum((vals[test] - vals[test].mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot
    assert r2 > 0.9
    assert pred.shape == (len(test),)
    assert sd.shape == pred.shape
    assert np.all(sd >= 0.0)


def test_krige_single_training_point_is_constant_not_crash():
    xy = _hex_grid(6, 6, 1.0)
    vals = _radial_field(xy, 2.5, 2.0, 2.0)
    cfg = fr.FieldReconConfig()
    pred, sd = fr.krige_predict(xy[:1], vals[:1], xy[1:], length_scale=2.0, config=cfg)
    assert pred.shape == (len(xy) - 1,)
    assert np.allclose(pred, vals[0])          # degenerate → constant = the one measured value


def test_per_cell_length_scale_positive_on_structured_field():
    xy = _hex_grid(8, 8, 1.0)
    vals = _radial_field(xy, 3.5, 3.0, 2.0)
    cfg = fr.FieldReconConfig()
    ls = fr.per_cell_length_scale(xy, vals, cfg)
    assert np.isfinite(ls) and ls > 0.0


def test_loco_length_scale_excludes_own_cell():
    per = {1: np.array([2.0, 3.0]), 2: np.array([2.2, 3.1]), 3: np.array([2.1, 2.9])}
    loco = fr.loco_length_scales(per)
    assert loco[1][0] == pytest.approx(np.median([2.2, 2.1]))
    assert loco[1][1] == pytest.approx(np.median([3.1, 2.9]))
    # A cell's own (here wildly different) fitted scale must not enter its OWN loco value.
    per2 = dict(per)
    per2[1] = np.array([99.0, 99.0])
    loco2 = fr.loco_length_scales(per2)
    assert loco2[1][0] == pytest.approx(loco[1][0])
    assert loco2[1][1] == pytest.approx(loco[1][1])


def test_loco_single_cell_falls_back_to_own_scale():
    # With only one cell there are no "other" cells; must not divide-by-empty — fall back.
    per = {7: np.array([2.5, 3.5])}
    loco = fr.loco_length_scales(per)
    assert np.all(np.isfinite(loco[7]))
    assert loco[7][0] == pytest.approx(2.5)


# --------------------------------------------------------------------------- greedy selection

def test_greedy_mi_order_is_permutation_and_deterministic():
    xy = _hex_grid(6, 6, 1.0)
    cfg = fr.FieldReconConfig()
    o1 = fr.greedy_mi_order(xy, length_scale=2.0, config=cfg)
    o2 = fr.greedy_mi_order(xy, length_scale=2.0, config=cfg)
    assert sorted(o1) == list(range(len(xy)))
    assert o1 == o2


def test_greedy_order_prefixes_are_strictly_nested():
    # The whole point of greedy submodular selection: the k-set is the prefix of the (k+1)-set.
    xy = _hex_grid(6, 6, 1.0)
    cfg = fr.FieldReconConfig()
    order = fr.greedy_mi_order(xy, length_scale=2.0, config=cfg)
    for k in range(1, len(order)):
        assert set(order[:k]) < set(order[:k + 1])            # k-set ⊂ (k+1)-set, differ by one
        assert order[:k] == order[:k + 1][:k]


def test_greedy_first_point_matches_the_ksg_criterion():
    # KSG with A empty selects argmax σ²(y|∅)/σ²(y|V\{y}); σ²(y|∅) is constant, so it is the point
    # BEST predicted by all the others (lowest conditional variance) — verify against brute force.
    xy = _hex_grid(5, 5, 1.0)
    cfg = fr.FieldReconConfig()
    nugget = 1e-6
    order = fr.greedy_mi_order(xy, length_scale=1.5, config=cfg, nugget=nugget)
    Sigma = fr._matern_cov(xy, 1.5, cfg.matern_nu, nugget=nugget)
    n = len(xy)
    condvar = []
    for y in range(n):
        rest = [j for j in range(n) if j != y]
        cv = Sigma[y, y] - Sigma[y, rest] @ np.linalg.solve(
            Sigma[np.ix_(rest, rest)], Sigma[rest, y])
        condvar.append(cv)
    assert order[0] == int(np.argmin(condvar))


def test_maximin_order_spreads_points():
    xy = _hex_grid(6, 6, 1.0)
    order = fr.maximin_order(xy)
    assert sorted(order) == list(range(len(xy)))

    def _min_pair(idxs):
        if len(idxs) < 2:
            return np.inf
        p = xy[idxs]
        d = np.sqrt(((p[:, None, :] - p[None, :, :]) ** 2).sum(-1))
        np.fill_diagonal(d, np.inf)
        return float(d.min())

    prev = np.inf
    for k in range(2, len(order) + 1):
        m = _min_pair(order[:k])
        assert m <= prev + 1e-9                # coverage min-distance is non-increasing
        prev = m


def test_random_order_is_seeded_permutation():
    xy = _hex_grid(5, 5, 1.0)
    o1 = fr.random_order(xy, seed=42)
    o2 = fr.random_order(xy, seed=42)
    o3 = fr.random_order(xy, seed=7)
    assert sorted(o1) == list(range(len(xy)))
    assert o1 == o2
    assert o1 != o3


# --------------------------------------------------------------------------- accuracy vs N

def test_accuracy_curve_rises_then_plateaus():
    xy = _hex_grid(9, 9, 1.0)                    # 81 points
    v1 = _radial_field(xy, 4.0, 3.5, 2.5)
    v2 = xy[:, 0] * 0.3                          # a linear gradient
    values = np.column_stack([v1, v2])
    cfg = fr.FieldReconConfig()
    order = fr.greedy_mi_order(xy, 2.5, cfg)
    ns = [1, 3, 5, 10, 20]
    ls = np.array([2.5, 3.0])
    curve = fr.accuracy_curve_for_cell(xy, values, order, ls, ns, cfg)
    assert curve[1]["n_test"] == 80
    assert curve[20]["n_test"] == 61
    # component 0 (smooth field): R² rises to high and beats the near-empty N=1 case.
    assert curve[20]["r2"][0] > 0.8
    assert curve[20]["r2"][0] > curve[1]["r2"][0]
    # normalized RMSE falls as N grows.
    assert curve[20]["nrmse"][0] < curve[3]["nrmse"][0]
    # mean kriging SD is reported and non-negative where finite.
    assert np.nanmin(curve[10]["mean_sd"]) >= 0.0


def test_accuracy_curve_skips_N_without_heldout():
    xy = _hex_grid(3, 3, 1.0)                    # 9 points
    values = _radial_field(xy, 1.0, 1.0, 1.5)[:, None]
    cfg = fr.FieldReconConfig()
    order = fr.greedy_mi_order(xy, 1.5, cfg)
    curve = fr.accuracy_curve_for_cell(xy, values, order, np.array([1.5]), [5, 9, 12], cfg)
    assert 5 in curve
    assert 9 not in curve                        # N==K: no held-out points → skipped
    assert 12 not in curve                       # N>K: skipped


def test_accuracy_curve_region_split_scores_each_region():
    xy = _hex_grid(9, 9, 1.0)
    v = _radial_field(xy, 4.0, 3.5, 2.5)[:, None]
    regions = np.array(["nuclear" if ((xy[i, 0] - 4.0) ** 2 + (xy[i, 1] - 3.5) ** 2) < 6.0
                        else "cytoplasm" for i in range(len(xy))], dtype=object)
    cfg = fr.FieldReconConfig()
    order = fr.greedy_mi_order(xy, 2.5, cfg)
    curve = fr.accuracy_curve_for_cell(xy, v, order, np.array([2.5]), [10], cfg, regions=regions)
    reg = curve[10]["region"]
    assert set(reg) == {"nuclear", "cytoplasm"}
    assert reg["nuclear"]["r2"].shape == (1,)
    assert reg["nuclear"]["n_test"] + reg["cytoplasm"]["n_test"] == curve[10]["n_test"]


# --------------------------------------------------------------------------- stats: bootstrap + plateau

def test_bootstrap_ci_seeded_and_brackets_mean():
    vals = np.array([0.50, 0.60, 0.55, 0.70, 0.65, 0.60, 0.58, 0.62])
    lo, hi = fr.bootstrap_ci(vals, n_boot=2000, seed=42)
    lo2, hi2 = fr.bootstrap_ci(vals, n_boot=2000, seed=42)
    assert (lo, hi) == (lo2, hi2)                 # seeded → reproducible
    assert lo < float(vals.mean()) < hi
    assert lo < hi


def test_bootstrap_ci_ignores_nan_cells():
    vals = np.array([0.50, np.nan, 0.60, 0.55, np.nan, 0.62])
    lo, hi = fr.bootstrap_ci(vals, n_boot=1000, seed=1)
    assert np.isfinite(lo) and np.isfinite(hi)
    assert lo <= hi


def test_bootstrap_ci_bounded_below_one_is_asymmetric():
    # R² near the 1.0 ceiling: percentile bootstrap must not push the upper CI far past the data.
    vals = np.array([0.90, 0.92, 0.95, 0.93, 0.97, 0.94, 0.96, 0.91])
    lo, hi = fr.bootstrap_ci(vals, n_boot=2000, seed=3)
    assert hi <= vals.max() + 1e-9


def test_plateau_fit_recovers_asymptote_and_knee():
    ns = list(range(1, 16))
    A_true, tau_true = 0.90, 3.0
    r2 = A_true * (1.0 - np.exp(-np.asarray(ns, dtype=float) / tau_true))
    cfg = fr.FieldReconConfig()
    fit = fr.plateau_fit_cell(ns, r2, cfg)
    assert fit["A"] == pytest.approx(0.90, abs=0.03)
    # knee = smallest N with R²(N) >= 0.95·A: 0.95 = 1-exp(-N/3) → N ≈ 8.99 → N = 9
    assert fit["knee"] == 9


def test_plateau_fit_degenerate_curve_is_nan_not_crash():
    cfg = fr.FieldReconConfig()
    fit = fr.plateau_fit_cell([1, 2], [0.1, 0.2], cfg)   # < 3 points
    assert np.isnan(fit["A"]) and np.isnan(fit["knee"])


# --------------------------------------------------------------------------- end-to-end + seam

def _multicell_fixture(n_cells=5, grid=(6, 6), pitch=6.0, wn_n=48, seed=0, with_masks=False):
    """A synthetic multi-cell dense-grid scene (§5). Each cell is densely sampled on a hex grid;
    each point spectrum encodes THREE independent smooth per-cell fields through three distinct
    spectral shapes (so all three pooled-PCA components track real spatial structure) plus a
    CH-stretch bump tracking field 0. Cells are laid out disjoint in a shared image frame.

    Returns ``(point_spectra, wn, provenance, sample_points)`` — or, with ``with_masks``, also
    ``(labels, nucleus_mask, mosaic_cells)`` so a test can route through the real
    ``provenance_from_cells`` seam."""
    rng = np.random.default_rng(seed)
    wn = np.linspace(400, 3100, wn_n)
    base = _hex_grid(grid[0], grid[1], pitch)
    span_x = float(base[:, 0].max()) + pitch
    span_y = float(base[:, 1].max()) + pitch
    shapes = [np.sin(wn / 180.0), np.cos(wn / 90.0), np.sin(wn / 320.0)]
    ch = np.where((wn >= 2820) & (wn <= 2980), 1.0, 0.0)

    point_spectra, points, sample_points, cell_geom = {}, [], {}, {}
    for i, ci in enumerate(range(1, n_cells + 1)):
        ox = pitch + i * (span_x + 2.0 * pitch)
        oy = pitch
        xy = base + np.array([ox, oy])
        centers = [(rng.uniform(ox + pitch, ox + span_x - pitch),
                    rng.uniform(oy + pitch, oy + span_y - pitch)) for _ in range(3)]
        fields = [_radial_field(xy, cx, cy, pitch * 1.6) for (cx, cy) in centers]
        subs, sp = {}, {}
        for k in range(xy.shape[0]):
            spec = sum(fields[j][k] * shapes[j] for j in range(3)) + fields[0][k] * ch
            spec = spec + rng.standard_normal(wn.size) * 1e-3
            subs[k] = spec
            region = ("nuclear" if ((xy[k, 0] - centers[0][0]) ** 2 +
                                    (xy[k, 1] - centers[0][1]) ** 2) < (pitch * 1.2) ** 2
                      else "cytoplasm")
            points.append({"cell_id": ci, "sub_idx": k,
                           "xy": (float(xy[k, 0]), float(xy[k, 1])), "region": region})
            sp[k] = (float(xy[k, 0]), float(xy[k, 1]))
        point_spectra[ci] = subs
        sample_points[ci] = sp
        cell_geom[ci] = (xy, centers[0])
    provenance = {"points": points, "provenance_complete": True}
    if not with_masks:
        return point_spectra, wn, provenance, sample_points

    W = int(pitch + n_cells * (span_x + 2.0 * pitch) + pitch)
    H = int(oy + span_y + 2.0 * pitch)
    labels = np.zeros((H, W), dtype=int)
    nucleus = np.zeros((H, W), dtype=bool)
    yy, xx = np.ogrid[:H, :W]
    mosaic_cells = []
    for ci, (xy, ncenter) in cell_geom.items():
        cx, cy = float(xy[:, 0].mean()), float(xy[:, 1].mean())
        rad = float(np.sqrt(((xy - np.array([cx, cy])) ** 2).sum(1)).max()) + pitch
        labels[(xx - cx) ** 2 + (yy - cy) ** 2 <= rad ** 2] = ci
        nucleus |= (xx - ncenter[0]) ** 2 + (yy - ncenter[1]) ** 2 <= (pitch * 1.2) ** 2
        mosaic_cells.append({"id": ci, "x": cx, "y": cy, "outline": None})
    return point_spectra, wn, provenance, sample_points, labels, nucleus, mosaic_cells


@pytest.fixture(scope="module")
def recon_result():
    """One expensive run reused by the table/curve assertions (gp_restarts=0 keeps it quick while
    exercising the full pipeline)."""
    ps, wn, prov, _ = _multicell_fixture(n_cells=5, grid=(6, 6), pitch=6.0, seed=1)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    return fr.run_field_reconstruction(ps, wn, prov, cfg)


def test_run_field_reconstruction_end_to_end_rises_and_plateaus(recon_result):
    res = recon_result
    assert res.n_cells_used == 5
    agg = res.aggregate["greedy"]
    r2_by_n = {N: agg["per_n"][N]["mean_r2"] for N in agg["per_n"]}
    assert r2_by_n[15] > r2_by_n[1]                 # accuracy grows with budget
    assert r2_by_n[15] > 0.6                         # 3 smooth fields reconstruct well by N=15
    assert np.isfinite(agg["plateau"]["mean_knee"])
    assert 1 <= agg["plateau"]["mean_knee"] <= 15


def test_deliverable_table_has_preregistered_rows_and_columns(recon_result):
    rows = fr.deliverable_table(recon_result, strategy="greedy")
    assert [r["N"] for r in rows] == [1, 3, 5, 8, 10, 15]
    for r in rows:
        assert set(r) >= {"N", "mean_r2", "sd", "ci", "nrmse", "mean_sd", "n_cells"}
        assert len(r["ci"]) == 2
        assert r["n_cells"] == 5
    sentence = fr.plateau_sentence(recon_result, strategy="greedy")
    assert "plateau" in sentence.lower()


def test_plateau_sentence_reports_the_plateau_level(recon_result):
    # Surface the asymptote LEVEL so a low-quality plateau (e.g. R²≈0.05) can never be read as a real
    # one — the §8 "don't over-read" mandate. The fitted-A value must appear in the headline.
    s = fr.plateau_sentence(recon_result, strategy="greedy")
    A = recon_result.aggregate["greedy"]["plateau"]["mean_A"]
    assert f"{A:.2f}" in s
    assert "R²" in s


def test_seam_provenance_from_cells_feeds_reconstruction():
    # The Phase-2 wire: a loaded MergedResult.sample_points → provenance_from_cells(sample_points=)
    # → field_reconstruction. Prove the reconstruction reads the TRUE grid XY, not a recompute.
    from raman.analysis import point_provenance as pp
    ps, wn, _, sample_points, labels, nucleus, mosaic = _multicell_fixture(
        n_cells=4, grid=(6, 6), pitch=6.0, seed=3, with_masks=True)
    prov = pp.provenance_from_cells(ps, mosaic_cells=mosaic, labels=labels,
                                    nucleus_mask=nucleus, sample_points=sample_points)
    # the seam passed the grid straight through (xy present on every point, equal to the grid)
    assert all(p["xy"] is not None for p in prov["points"])
    xy0 = next(p["xy"] for p in prov["points"] if p["cell_id"] == 1 and p["sub_idx"] == 0)
    assert xy0 == pytest.approx(sample_points[1][0])
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)
    rows = fr.deliverable_table(res, strategy="greedy")
    assert rows[-1]["N"] == 15
    assert res.n_cells_used == 4


def test_cells_too_small_are_skipped_and_counted():
    # grid of 5x5 = 25 points < n_max(15) + min_heldout(15) = 30 → every cell skipped.
    ps, wn, prov, _ = _multicell_fixture(n_cells=4, grid=(5, 5), pitch=6.0, seed=4)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)
    assert res.n_cells_used == 0
    assert res.n_cells_skipped == 4


# --------------------------------------------------------------------------- session convenience wire

def test_reconstruct_from_session_wires_sample_points_to_table():
    # The exact Phase-2 wire the Results tab runs on a worker: loaded sample_points + masks →
    # provenance_from_cells(sample_points=) → run_field_reconstruction → deliverable table.
    ps, wn, _, sample_points, labels, nucleus, mosaic = _multicell_fixture(
        n_cells=4, grid=(6, 6), pitch=6.0, seed=5, with_masks=True)
    cfg_dict = {"field_reconstruction": {"gp_restarts": 0}}
    res, rows, sentence = fr.reconstruct_from_session(
        ps, wn, sample_points, labels, nucleus, mosaic, cfg_dict, strategy="greedy")
    assert res.n_cells_used == 4
    assert [r["N"] for r in rows] == [1, 3, 5, 8, 10, 15]
    assert isinstance(sentence, str) and sentence


def test_per_cell_headline_at_N_returns_aligned_r2():
    ps, wn, prov, _ = _multicell_fixture(n_cells=5, grid=(6, 6), pitch=6.0, seed=8)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)
    r2 = fr.per_cell_headline_at_N(res, "greedy", 10)
    # one value per used cell, in used_cell_ids order; the mean matches the aggregate mean_r2 at N=10
    assert r2.shape == (res.n_cells_used,)
    assert np.nanmean(r2) == pytest.approx(res.aggregate["greedy"]["per_n"][10]["mean_r2"], rel=1e-6)


def test_peak_gain_N_is_mid_curve_not_the_plateau():
    # The greedy-vs-random advantage is largest in the sparse-budget regime and vanishes at the
    # plateau (both strategies saturate) — peak_gain_N must report where placement actually helps.
    ps, wn, prov, _ = _multicell_fixture(n_cells=8, grid=(7, 6), pitch=6.0, wn_n=110, seed=2)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg, strategies=("greedy", "random"))
    N = fr.peak_gain_N(res, "greedy", "random")
    assert N in (1, 3, 5, 8, 10)                    # a sparse-to-mid N, NOT the saturated plateau (15)
    # the gain at the peak N is the maximum over the table rows — in particular >= the near-plateau
    # top row, where both strategies have converged and the advantage has vanished.
    def _gain(n):
        a = fr.per_cell_headline_at_N(res, "greedy", n)
        b = fr.per_cell_headline_at_N(res, "random", n)
        m = np.isfinite(a) & np.isfinite(b)
        return float(np.mean(a[m] - b[m]))
    assert _gain(N) >= _gain(15) - 1e-9
    assert _gain(N) >= _gain(10) - 1e-9


def test_peak_gain_N_none_without_comparison():
    ps, wn, prov, _ = _multicell_fixture(n_cells=4, grid=(6, 6), pitch=6.0, seed=2)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)     # greedy only
    assert fr.peak_gain_N(res, "greedy", "random") is None


def test_per_cell_headline_at_N_unknown_strategy_or_N_is_empty():
    ps, wn, prov, _ = _multicell_fixture(n_cells=4, grid=(6, 6), pitch=6.0, seed=8)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)
    assert fr.per_cell_headline_at_N(res, "maximin", 10).size == 0     # strategy not run
    assert np.all(~np.isfinite(fr.per_cell_headline_at_N(res, "greedy", 99)))  # N never scored


def test_reconstruct_from_session_runs_comparison_strategy():
    ps, wn, _, sample_points, labels, nucleus, mosaic = _multicell_fixture(
        n_cells=4, grid=(6, 6), pitch=6.0, seed=12, with_masks=True)
    cfg_dict = {"field_reconstruction": {"gp_restarts": 0}}
    res, rows, _ = fr.reconstruct_from_session(
        ps, wn, sample_points, labels, nucleus, mosaic, cfg_dict,
        strategy="greedy", compare="random")
    assert set(res.per_cell) == {"greedy", "random"}     # both ordered + scored
    assert [r["N"] for r in rows] == [1, 3, 5, 8, 10, 15]  # table still the primary strategy


def test_deliverable_csv_has_header_rows_and_plateau_line():
    ps, wn, prov, _ = _multicell_fixture(n_cells=5, grid=(6, 6), pitch=6.0, seed=13)
    cfg = fr.FieldReconConfig(gp_restarts=0)
    res = fr.run_field_reconstruction(ps, wn, prov, cfg)
    csv = fr.deliverable_csv(res, strategy="greedy")
    lines = [ln for ln in csv.splitlines() if ln.strip()]
    assert any(ln.startswith("N,") for ln in lines)              # the column header
    assert sum(1 for ln in lines if ln[0:1].isdigit()) == 6      # six data rows (1,3,5,8,10,15)
    assert any("plateau" in ln.lower() for ln in lines)          # the knee/plateau sentence is included


def test_reconstruct_from_session_without_positions_returns_empty_table():
    # No sample_points (a normal, non-grid acquisition) → provenance recompute yields few points per
    # cell; every cell is skipped and the table is empty (honest, not a crash).
    ps, wn, _, _, labels, nucleus, mosaic = _multicell_fixture(
        n_cells=3, grid=(6, 6), pitch=6.0, seed=6, with_masks=True)
    cfg_dict = {"field_reconstruction": {"gp_restarts": 0}}
    res, rows, _ = fr.reconstruct_from_session(
        ps, wn, None, labels, nucleus, mosaic, cfg_dict, strategy="greedy")
    assert res.n_cells_used == 0
    assert rows == []
