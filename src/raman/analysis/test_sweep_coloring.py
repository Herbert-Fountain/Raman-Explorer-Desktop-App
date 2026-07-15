import numpy as np
from raman.analysis import sweep_coloring as sc


def test_band_scalar_is_masked_mean():
    wn = np.array([100., 200., 300., 400.])
    spectra = np.array([[1., 2., 3., 4.], [10., 20., 30., 40.]])
    got = sc.band_scalar(spectra, wn, 150., 350.)          # cols at 200 & 300
    assert np.allclose(got, [(2 + 3) / 2, (20 + 30) / 2])


def test_band_scalar_empty_window_is_zero():
    wn = np.array([100., 200.])
    got = sc.band_scalar(np.ones((3, 2)), wn, 900., 1000.)  # no cols in window
    assert got.shape == (3,) and np.allclose(got, 0.0)


def test_continuous_colors_shape_and_nan_grey():
    vals = np.array([0.0, 1.0, 2.0, np.nan])
    cols = sc.continuous_colors(vals, cmap="viridis")
    assert cols.shape == (4, 4) and cols.min() >= 0.0 and cols.max() <= 1.0
    assert np.allclose(cols[3], sc.NEUTRAL_GREY)           # NaN -> grey
    assert not np.allclose(cols[0], cols[2])               # low != high


def test_threshold_colors_top_and_bottom():
    vals = np.arange(10, dtype=float)                      # 0..9
    pos = np.array([1., 0., 0., 1.]); neg = np.array([0., 0., 1., 1.])
    cols = sc.threshold_colors(vals, pct=20.0, mode="both", pos_color=pos, neg_color=neg)
    assert np.allclose(cols[9], pos) and np.allclose(cols[8], pos)   # top 20% (2 cells)
    assert np.allclose(cols[0], neg) and np.allclose(cols[1], neg)   # bottom 20%
    assert np.allclose(cols[5], sc.NEUTRAL_GREY)                     # middle
    only_pos = sc.threshold_colors(vals, pct=20.0, mode="positive", pos_color=pos, neg_color=neg)
    assert np.allclose(only_pos[0], sc.NEUTRAL_GREY)                 # bottom not colored


def test_continuous_range_percentiles():
    vals = np.arange(100, dtype=float)
    vmin, vmax = sc.continuous_range(vals, lo_pct=2, hi_pct=98)
    assert abs(vmin - 1.98) < 0.5 and abs(vmax - 97.02) < 0.5   # ~2nd/98th pct of 0..99
    assert sc.continuous_range(np.full(5, np.nan)) == (None, None)


def test_continuous_range_matches_colors_normalization():
    vals = np.array([0., 10., 20., 30., 40.])
    vmin, vmax = sc.continuous_range(vals, lo_pct=0, hi_pct=100)
    assert vmin == 0.0 and vmax == 40.0                        # full-range at 0/100 pct


def test_highlight_mask_marks_non_grey_cells():
    # threshold coloring: top/bottom cells are colored (highlighted), the middle is neutral grey.
    vals = np.arange(10, dtype=float)
    pos = np.array([1., 0., 0., 1.]); neg = np.array([0., 0., 1., 1.])
    cols = sc.threshold_colors(vals, pct=20.0, mode="both", pos_color=pos, neg_color=neg)
    hl = sc.highlight_mask(cols)
    assert hl.dtype == bool and hl.shape == (10,)
    assert hl[9] and hl[8] and hl[0] and hl[1]          # top+bottom 20% are highlighted
    assert not hl[5] and not hl[4]                      # neutral-grey middle is not


def test_highlight_mask_continuous_nan_is_not_highlighted():
    # NaN -> NEUTRAL_GREY (no data) must be background; finite-valued cells are highlighted.
    vals = np.array([0.0, 1.0, np.nan, 2.0])
    cols = sc.continuous_colors(vals, cmap="viridis")
    hl = sc.highlight_mask(cols)
    assert hl.tolist() == [True, True, False, True]


def test_highlight_mask_empty_is_empty_bool():
    hl = sc.highlight_mask(np.zeros((0, 4)))
    assert hl.dtype == bool and hl.shape == (0,)


def test_continuous_range_floor_is_clamped_to_zero():
    # baseline-subtracted intensities can dip slightly negative; with a positive range present the
    # scale floors at 0 (small negatives read as ~0 noise)
    vals = np.array([-0.6, -0.2, 0.3, 1.0, 5.0])
    vmin, vmax = sc.continuous_range(vals, lo_pct=0, hi_pct=100)
    assert vmin == 0.0 and vmax == 5.0
    # a normal all-positive range is unaffected
    vmin2, vmax2 = sc.continuous_range(np.array([2.0, 4.0, 6.0]), lo_pct=0, hi_pct=100)
    assert vmin2 == 2.0 and vmax2 == 6.0


def test_continuous_range_all_negative_keeps_true_range():
    # DATA INTEGRITY: a band window entirely below baseline yields all-negative means. Flooring at 0
    # there would make vmax <= 0 -> collapse every cell onto one floor color (contrast lost). The
    # true negative range must be kept instead, so cells stay distinguishable.
    vals = np.array([-3.0, -2.0, -1.0, -0.5])
    vmin, vmax = sc.continuous_range(vals, lo_pct=0, hi_pct=100)
    assert vmin == -3.0 and vmax == -0.5                 # NOT clamped to 0
    # spot-check the colors don't collapse: distinct values -> distinct colors
    cols = sc.continuous_colors(vals, cmap="magma", lo_pct=0, hi_pct=100)
    assert len(np.unique(cols, axis=0)) == 4
