"""Unit tests for the pure co-primary RAW-arm join (D2).

`raw_coprimary_matrix` replaces the raw-crop block that was copy-pasted across
three worker closures (Group-Stats `_run`, Ask `_ask_run_compare`,
`_ask_run_correlate`) and had DRIFTED: compare/group-stats fell back to the
UNcropped raw on an empty wavenumber window while correlate degraded to None.
This is the one science path that decides which spectra feed the headline RAW
co-primary result, so it is now one tested function.
"""
import numpy as np
import pytest

from raman.analysis.coprimary import raw_coprimary_matrix, RawCoprimary


class _Br:
    """Minimal stand-in for a MergedResult (cell_ids / spectra / wavenumbers)."""
    def __init__(self, cell_ids, spectra, wavenumbers):
        self.cell_ids = np.asarray(cell_ids)
        self.spectra = np.asarray(spectra, dtype=float)
        self.wavenumbers = np.asarray(wavenumbers, dtype=float)


def _br():
    # 3 cells, 5 wavenumbers; each row is a DISTINCT constant so a wrong row-join
    # is visible (equal values would hide a mispair).
    wn = np.array([100.0, 200.0, 300.0, 400.0, 500.0])
    spectra = np.array([[10, 11, 12, 13, 14],     # cell 30
                        [20, 21, 22, 23, 24],      # cell 10
                        [30, 31, 32, 33, 34]],     # cell 50
                       dtype=float)
    return _Br([30, 10, 50], spectra, wn)


# --- br absence / id-join ---------------------------------------------------- #

def test_none_when_br_is_none():
    assert raw_coprimary_matrix(None, [1, 2], [100.0, 500.0]) is None


def test_id_join_selects_the_right_rows_in_request_order():
    rc = raw_coprimary_matrix(_br(), [50, 30], [100.0, 500.0])
    assert isinstance(rc, RawCoprimary)
    # cell 50 -> row 2 (starts 30), cell 30 -> row 0 (starts 10), in THAT order
    assert list(rc.full_X[:, 0]) == [30.0, 10.0]


def test_none_on_id_join_miss():
    # cell 999 is not in br -> return None (never mispair to a wrong row)
    assert raw_coprimary_matrix(_br(), [30, 999], [100.0, 500.0]) is None


# --- crop to the preprocessed window ----------------------------------------- #

def test_crops_to_the_requested_wavenumber_window():
    rc = raw_coprimary_matrix(_br(), [30], [200.0, 400.0])
    # searchsorted(full_wn, 200) = 1 ; searchsorted(full_wn, 400, "right") = 4
    assert list(rc.wn) == [200.0, 300.0, 400.0]
    assert rc.X.shape == (1, 3)
    assert list(rc.X[0]) == [11.0, 12.0, 13.0]
    # the FULL (uncropped) arm is always retained (Group-Stats sensitivity uses it)
    assert rc.full_X.shape == (1, 5)
    assert list(rc.full_wn) == [100.0, 200.0, 300.0, 400.0, 500.0]


def test_crop_boundary_is_inclusive_of_the_window_max():
    rc = raw_coprimary_matrix(_br(), [30], [100.0, 500.0])
    assert list(rc.wn) == [100.0, 200.0, 300.0, 400.0, 500.0]   # whole axis kept


# --- CANONICAL empty-axis behavior: cropped None, full retained -------------- #

def test_empty_window_gives_no_cropped_arm_but_keeps_the_full():
    rc = raw_coprimary_matrix(_br(), [30], [])          # empty preprocessed window
    assert rc is not None
    assert rc.X is None and rc.wn is None               # no silent uncropped fallback
    assert rc.full_X.shape == (1, 5)                    # full still available


def test_empty_band_wavenumbers_gives_no_cropped_arm():
    br = _Br([30], np.zeros((1, 0)), np.array([]))      # degenerate band axis
    rc = raw_coprimary_matrix(br, [30], [100.0, 500.0])
    assert rc.X is None and rc.wn is None


# --- background subtraction -------------------------------------------------- #

def test_background_is_subtracted_before_the_crop():
    bg = np.array([1.0, 1.0, 1.0, 1.0, 1.0])
    rc = raw_coprimary_matrix(_br(), [30], [100.0, 500.0], background=bg)
    assert list(rc.full_X[0]) == [9.0, 10.0, 11.0, 12.0, 13.0]   # 10..14 minus 1


def test_background_length_mismatch_raises():
    bg = np.array([1.0, 1.0])                            # wrong length (5 expected)
    with pytest.raises(ValueError):
        raw_coprimary_matrix(_br(), [30], [100.0, 500.0], background=bg)


def test_none_background_is_a_passthrough():
    rc = raw_coprimary_matrix(_br(), [30], [100.0, 500.0], background=None)
    assert list(rc.full_X[0]) == [10.0, 11.0, 12.0, 13.0, 14.0]


# --- characterization on the REAL band-09 fixture (1024 wavenumbers) --------- #

def test_on_the_real_band09_fixture():
    """The extraction must produce the SAME id-join + searchsorted crop the old
    inline block did — pinned here on the real merged band result (10 cells x
    1024 wn), byte-identical to an independent searchsorted.

    UPDATED 2026-07-21 (point-level cosmic-ray exclusion): this export carries one real cosmic
    hit — cell 780's sub-point 2 — so that ONE row is now the mean of its 3 surviving points
    instead of all 4, and the other 9 rows stay byte-identical to the merged means. The crop
    behaviour being pinned here is unchanged."""
    import os
    plr = pytest.importorskip("raman.session.pointlist_results")
    here = os.path.dirname(os.path.abspath(__file__))
    band = os.path.join(here, "..", "..", "..", "data", "targeting",
                        "fixtures", "band_09_result.csv")
    if not os.path.exists(band):
        pytest.skip("band-09 fixture not present")
    merged = plr.merge_band_results([band], laser_nm=532.0)
    ids = [int(c) for c in merged.cell_ids]                 # all 10 real cells
    wn = np.asarray(merged.wavenumbers, dtype=float)
    win = [float(wn[100]), float(wn[900])]                  # interior window
    rc = raw_coprimary_matrix(merged, ids, win)
    assert rc is not None
    assert rc.excluded_points == {780: (2,)}                # the one real cosmic hit
    spiked = ids.index(780)
    # full arm == the merged spectra in request (== cell_ids) order, EXCEPT the re-averaged row
    expect = np.asarray(merged.spectra, float).copy()
    subs = merged.point_spectra[("cell", 780)]
    expect[spiked] = np.mean(np.stack([v for s, v in subs.items() if s != 2]), axis=0)
    np.testing.assert_array_equal(rc.full_X, expect)
    assert not np.array_equal(rc.full_X[spiked], np.asarray(merged.spectra, float)[spiked])
    # cropped arm == an independent searchsorted crop (the old inline behavior)
    lo = int(np.searchsorted(wn, win[0]))
    hi = int(np.searchsorted(wn, win[1], side="right"))
    np.testing.assert_array_equal(rc.X, expect[:, lo:hi])
    np.testing.assert_array_equal(rc.wn, wn[lo:hi])
    # a missing id anywhere -> None (never mispair on real data either)
    assert raw_coprimary_matrix(merged, ids + [999999], win) is None


# --- R2: the SAME point-level cosmic-ray exclusion drives BOTH co-primary arms ------------
# The raw arm used to re-join br.spectra directly, so an exclusion applied at the ingest
# choke-point would have left the two arms on different data at the SAME n — an arm-vs-arm
# disagreement then confounded with a different sample. Both arms now recompute through the one
# implementation (analysis_ingest.spike_excluded_means).

class _BrPts(_Br):
    """MergedResult stand-in that also carries the per-point spectra the exclusion reads."""
    def __init__(self, cell_ids, spectra, wavenumbers, point_spectra):
        super().__init__(cell_ids, spectra, wavenumbers)
        self.point_spectra = point_spectra


def _br_pts(spike_amp=5000.0, n_wn=40):
    rng = np.random.default_rng(11)
    wn = np.linspace(500.0, 2000.0, n_wn)
    ps = {("cell", 30): {0: 100.0 + rng.normal(0.0, 1.0, n_wn),
                         1: 900.0 + rng.normal(0.0, 1.0, n_wn),
                         2: 300.0 + rng.normal(0.0, 1.0, n_wn)},
          ("cell", 10): {0: 70.0 + rng.normal(0.0, 1.0, n_wn),
                         1: 80.0 + rng.normal(0.0, 1.0, n_wn)}}
    ps[("cell", 30)][1][20] += spike_amp
    spectra = np.array([np.mean(np.stack(list(ps[("cell", c)].values())), axis=0)
                        for c in (30, 10)], dtype=float)
    return _BrPts([30, 10], spectra, wn, ps)


def test_raw_arm_reaverages_the_spiked_cell_from_its_surviving_points():
    br = _br_pts()
    rc = raw_coprimary_matrix(br, [30, 10], [500.0, 2000.0])
    assert rc.excluded_points == {30: (1,)}
    subs = br.point_spectra[("cell", 30)]
    np.testing.assert_array_equal(rc.full_X[0], np.mean(np.stack([subs[0], subs[2]]), axis=0))
    np.testing.assert_array_equal(rc.full_X[1], br.spectra[1])      # clean cell untouched


def test_raw_arm_is_bit_identical_on_clean_data():
    br = _br_pts(spike_amp=0.0)
    rc = raw_coprimary_matrix(br, [30, 10], [500.0, 2000.0])
    assert rc.excluded_points == {}
    np.testing.assert_array_equal(rc.full_X, br.spectra)            # merged means, untouched


def test_raw_arm_without_per_point_spectra_keeps_the_merged_means():
    # A legacy / rehydrated result carrying no per-point block cannot be re-averaged; the arm
    # degrades to the prior behaviour instead of failing.
    rc = raw_coprimary_matrix(_br(), [30, 10], [100.0, 500.0])
    assert rc.excluded_points == {}
    assert list(rc.full_X[:, 0]) == [10.0, 20.0]


def test_spike_exclusion_can_be_turned_off_for_the_raw_arm():
    br = _br_pts()
    rc = raw_coprimary_matrix(br, [30, 10], [500.0, 2000.0], spike_exclusion=False)
    assert rc.excluded_points == {}
    np.testing.assert_array_equal(rc.full_X, br.spectra)


def test_detection_uses_the_requested_window_not_the_full_axis():
    br = _br_pts()
    # window that excludes wn[20] (the spike) -> nothing to exclude
    wn = br.wavenumbers
    rc = raw_coprimary_matrix(br, [30, 10], [float(wn[0]), float(wn[10])])
    assert rc.excluded_points == {}
    np.testing.assert_array_equal(rc.full_X, br.spectra)


def test_both_coprimary_arms_are_computed_on_the_same_cells_and_points():
    """R2, on the real WITec band-09 export: the raw arm's per-cell means must be the SAME
    re-averaged means the ingest choke-point put in the preprocessed arm, from the SAME
    exclusion list — not a fresh join of br.spectra."""
    import os
    plr = pytest.importorskip("raman.session.pointlist_results")
    ai = pytest.importorskip("raman.analysis.analysis_ingest")
    from raman.analysis.build_recipe import from_parts
    from raman.imaging.preprocess import RamanPreprocessor
    here = os.path.dirname(os.path.abspath(__file__))
    band = os.path.join(here, "..", "..", "..", "data", "targeting", "fixtures",
                        "band_09_result.csv")
    if not os.path.exists(band):
        pytest.skip("band-09 fixture not present")
    merged = plr.merge_band_results([band], laser_nm=532.0)
    ids = np.asarray(merged.cell_ids)
    lab = np.zeros((1, int(ids.max()) + 1), dtype=int)
    for c in ids:
        lab[0, int(c)] = int(c)
    pre = RamanPreprocessor(crop_enabled=True, crop_range=(370.0, 3100.0),
                            baseline_enabled=False, denoise_enabled=False,
                            normalize_enabled=False)
    art = ai.build_art_from_merged(from_parts(
        ids, merged.wavenumbers, merged.spectra, merged.point_spectra, {}, lab, None, pre))
    rc = raw_coprimary_matrix(merged, art["ids"], art["wn"])
    # same exclusion list ...
    assert rc.excluded_points == art["spike_excluded_points"] == {780: (2,)}
    # ... and the same per-cell means (art stores float32; the raw arm computes float64)
    np.testing.assert_array_equal(np.asarray(rc.full_X, dtype=np.float32), art["spectra_raw"])
    # CONTROL: without the exclusion the two arms DIVERGE at the spiked cell, so the equality
    # above is a real agreement and not an artifact of both being the merged means.
    rc_off = raw_coprimary_matrix(merged, art["ids"], art["wn"], spike_exclusion=False)
    row = art["ids"].tolist().index(780)
    assert not np.array_equal(np.asarray(rc_off.full_X[row], dtype=np.float32),
                              art["spectra_raw"][row])
    assert np.array_equal(np.asarray(rc_off.full_X[row], dtype=np.float32),
                          np.asarray(merged.spectra[list(ids).index(780)], dtype=np.float32))


def test_shipped_config_despike_params_match_the_raw_arm_defaults():
    """The raw arm has no preprocessor to read, so it falls back to the module default. If the
    shipped config ever sets a different threshold — or disables despiking — the two co-primary
    arms would silently apply different exclusion rules; thread the value through instead."""
    import os
    import raman
    from raman.imaging import preprocess as pp
    cfg_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(raman.__file__)))), "configs", "config.yaml")
    if not os.path.exists(cfg_path):
        pytest.skip("configs/config.yaml not present")
    from raman.core import app_config
    pre = pp.preprocessor_from_config(app_config.load_config(cfg_path))
    assert pre.despike_enabled is True, (
        "config disables despiking: analysis_ingest then skips the point-level exclusion, so "
        "raw_coprimary_matrix must be called with spike_exclusion=False to stay on the same data")
    assert pre.despike_threshold == pp.DESPIKE_THRESHOLD_DEFAULT, (
        "config threshold has drifted from the raw arm's default — pass spike_threshold= from "
        "the configured preprocessor at the coprimary call sites")


def _br_shared_artifact(n_wn=40):
    """Every point carries the SAME narrow instrument artifact the blank measured. Un-subtracted
    it looks like a cosmic hit in every single point; subtracted, nothing is flagged at all."""
    rng = np.random.default_rng(4)
    wn = np.linspace(500.0, 2000.0, n_wn)
    artifact = np.zeros(n_wn)
    artifact[20] = 5000.0
    ps = {("cell", 30): {0: 100.0 + rng.normal(0.0, 1.0, n_wn) + artifact,
                         1: 300.0 + rng.normal(0.0, 1.0, n_wn) + artifact},
          ("cell", 10): {0: 70.0 + rng.normal(0.0, 1.0, n_wn) + artifact}}
    spectra = np.array([np.mean(np.stack(list(ps[("cell", c)].values())), axis=0)
                        for c in (30, 10)], dtype=float)
    return _BrPts([30, 10], spectra, wn, ps), artifact


def test_detector_sees_the_background_subtracted_spectra():
    # The preprocessed arm's despiker runs AFTER the blank is subtracted, so the raw arm's
    # detector must too — otherwise the two arms flag different points off the same well.
    br, artifact = _br_shared_artifact()
    rc = raw_coprimary_matrix(br, [30, 10], [500.0, 2000.0], background=artifact)
    assert rc.excluded_points == {}                       # nothing left to flag once subtracted
    np.testing.assert_array_equal(rc.full_X, br.spectra - artifact)
    # control: the same data with NO background is flagged in every point (so the probe bites)
    rc_nobg = raw_coprimary_matrix(br, [30, 10], [500.0, 2000.0])
    assert rc_nobg.excluded_points == {30: (0, 1), 10: (0,)}

