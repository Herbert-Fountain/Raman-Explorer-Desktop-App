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
    1024 wn), byte-identical to an independent searchsorted."""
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
    # full arm == the merged spectra in request (== cell_ids) order
    np.testing.assert_array_equal(rc.full_X, np.asarray(merged.spectra, float))
    # cropped arm == an independent searchsorted crop (the old inline behavior)
    lo = int(np.searchsorted(wn, win[0]))
    hi = int(np.searchsorted(wn, win[1], side="right"))
    np.testing.assert_array_equal(rc.X, np.asarray(merged.spectra, float)[:, lo:hi])
    np.testing.assert_array_equal(rc.wn, wn[lo:hi])
    # a missing id anywhere -> None (never mispair on real data either)
    assert raw_coprimary_matrix(merged, ids + [999999], win) is None
