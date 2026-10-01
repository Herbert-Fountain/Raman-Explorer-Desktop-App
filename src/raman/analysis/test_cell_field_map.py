"""Tests for cell_field_map — the single-cell chemical-field heatmap (Field Reconstruction tab).

Given one cell's per-point spectra + their true grid positions, krige the measured intensity at a
USER-CHOSEN wavenumber over the cell's pixel area and return a masked spatial raster (the paper-style
DNA/RNA/protein map, but for an arbitrary Raman shift). Pure numpy/sklearn, no Qt. The synthetic
fixture encodes smooth per-cell radial fields, so a correctly kriged map must vary in space and be
masked to the cell interior."""
import numpy as np

from raman.analysis import cell_field_map as cfm
from raman.analysis import field_reconstruction as fr
from raman.analysis.test_field_reconstruction import _multicell_fixture


def _fixture():
    ps, wn, _prov, sp, labels, _nuc, _mos = _multicell_fixture(
        n_cells=3, grid=(6, 6), pitch=6.0, seed=3, with_masks=True)
    return ps, wn, sp, labels


def _cfg():
    return fr.FieldReconConfig(gp_restarts=0)


def test_cell_scalar_at_points_joins_by_sub_and_drops_missing():
    ps, wn, sp, _labels = _fixture()
    xy, scal = cfm.cell_scalar_at_points(ps[1], sp[1], wn, 2900.0, 40.0)
    assert xy.shape == (36, 2) and scal.shape == (36,)      # all grid points located
    # A point present in the spectra but with no position is dropped; a position with no spectrum too.
    sp_partial = {0: sp[1][0], 1: None, 2: sp[1][2]}
    xy2, scal2 = cfm.cell_scalar_at_points(ps[1], sp_partial, wn, 2900.0, 40.0)
    assert xy2.shape == (2, 2) and scal2.shape == (2,)      # sub 1 dropped (None xy)


def test_render_cell_field_produces_a_masked_varying_map():
    ps, wn, sp, labels = _fixture()
    out = cfm.render_cell_field(ps[1], sp[1], wn, labels, 1, [2900.0], 40.0, _cfg())
    assert out is not None
    assert out["n_points"] == 36
    assert len(out["fields"]) == 1
    f = out["fields"][0]
    assert f["center"] == 2900.0
    raster = f["raster"]
    assert raster.ndim == 2
    finite = np.isfinite(raster)
    assert finite.any()                         # the cell interior is kriged
    assert (~finite).any()                      # the square bbox has masked (outside-cell) corners
    assert np.nanstd(raster) > 0                 # a real spatial gradient, not a flat fill
    lo, hi = f["levels"]
    assert lo < hi
    # The masked pixels line up with the label image (outside labels==1 -> NaN).
    y0, y1, x0, x1 = out["bbox"]
    interior = (labels[y0:y1, x0:x1] == 1)
    assert not np.isfinite(raster[~interior]).any()


def test_render_cell_field_caps_panels_and_dedupes():
    ps, wn, sp, labels = _fixture()
    out = cfm.render_cell_field(ps[1], sp[1], wn, labels, 1,
                                [1004, 1004, 1450, 2000, 2600, 2900, 3050], 20.0, _cfg())
    centers = [f["center"] for f in out["fields"]]
    assert len(centers) == 4                     # capped to max_panels
    assert centers == [1004, 1450, 2000, 2600]   # de-duped, order preserved


def test_pick_used_cell_label_hit_then_nearest_then_none():
    labels = np.zeros((20, 30), dtype=int)
    labels[2:8, 2:8] = 1                                        # cell 1 (used)
    labels[2:8, 20:26] = 3                                      # cell 3 (used)
    labels[14:18, 14:18] = 9                                    # cell 9 (NOT used)
    centroids = {1: (5.0, 5.0), 3: (23.0, 5.0)}
    used = {1, 3}
    assert cfm.pick_used_cell(labels, centroids, used, 5, 5) == 1        # exact label hit
    assert cfm.pick_used_cell(labels, centroids, used, 22, 4) == 3
    assert cfm.pick_used_cell(labels, centroids, used, 24, 12) == 3      # background → nearest used
    assert cfm.pick_used_cell(labels, centroids, used, 0, 0) == 1
    assert cfm.pick_used_cell(labels, centroids, used, 16, 16) in (1, 3)  # non-used cell → nearest used
    assert cfm.pick_used_cell(labels, centroids, set(), 5, 5) is None    # nothing used → None
    assert cfm.pick_used_cell(labels, centroids, used, 5, 5, snap_px=1) == 1   # exact hit ignores snap
    assert cfm.pick_used_cell(None, centroids, used, 100, 100, snap_px=5) is None  # too far, no label


def test_render_cell_field_flags_out_of_coverage_shifts():
    # A shift whose whole band window is outside the measured axis must be REFUSED, not silently mapped
    # from the nearest edge bin under the requested label (band_intensity's fallback would do the latter).
    ps, wn, sp, labels = _fixture()                              # wn spans ~[400, 3100]
    out = cfm.render_cell_field(ps[1], sp[1], wn, labels, 1, [2900.0, 3300.0], 8.0, _cfg())
    assert [f["center"] for f in out["fields"]] == [2900.0]      # 3300 dropped (window 3292–3308 > 3100)
    assert out["out_of_coverage"] == [3300.0]
    lo, hi = out["wn_range"]
    assert lo <= 400.0 and hi >= 3100.0


def test_render_cell_field_all_out_of_coverage_returns_no_fields():
    ps, wn, sp, labels = _fixture()
    out = cfm.render_cell_field(ps[1], sp[1], wn, labels, 1, [3300.0, 4000.0], 8.0, _cfg())
    assert out is not None and out["fields"] == []
    assert out["out_of_coverage"] == [3300.0, 4000.0]
    assert out["n_points"] == 0


def test_render_cell_field_partial_overlap_at_edge_is_kept():
    # A window that straddles the axis edge still has in-range bins → band_intensity averages them; keep it.
    ps, wn, sp, labels = _fixture()
    out = cfm.render_cell_field(ps[1], sp[1], wn, labels, 1, [3098.0], 20.0, _cfg())
    assert [f["center"] for f in out["fields"]] == [3098.0]
    assert out["out_of_coverage"] == []


def test_render_cell_field_unknown_cell_returns_none():
    ps, wn, sp, labels = _fixture()
    assert cfm.render_cell_field(ps[1], sp[1], wn, labels, 999, [2900.0], 40.0, _cfg()) is None


def test_render_cell_field_survives_a_single_located_point():
    ps, wn, sp, labels = _fixture()
    sp_one = {0: sp[1][0]}                        # only one grid point has a position
    out = cfm.render_cell_field(ps[1], sp_one, wn, labels, 1, [2900.0], 40.0, _cfg())
    assert out is not None and out["n_points"] == 1
    raster = out["fields"][0]["raster"]
    # A one-point reconstruction is a flat constant over the interior (kriging cannot interpolate a
    # single sample) — finite inside, still masked outside, and levels do not collapse to lo==hi.
    finite = np.isfinite(raster)
    assert finite.any() and (~finite).any()
    lo, hi = out["fields"][0]["levels"]
    assert hi > lo


# ── Sparse acquisition (~7 points/cell): the deterministic interpolator ────────────────────────────
#
# The module above was built for the Optimal Sensor Placement hex grid (18-110 points/cell). Herb's
# ordinary acquisition puts ~7 points in a cell, and at that count the free-length-scale / free-nugget
# GP above collapses: the fitted amplitude is driven to its lower bound, the white-noise term absorbs
# the whole normalised variance, and the returned field is FLAT (measured: range 0.6 counts out of a
# true 827, RMSE bit-for-bit equal to the per-cell mean, and a length scale that lands on the opposite
# kernel bound for 1 seed in 8). These tests pin the replacement: a closed-form Matern-3/2 posterior
# mean with the length scale FIXED to the cell's own point spacing and the nugget PINNED — no
# likelihood fit, hence no seed, no bound to pin to.

def _planner_cell(n=7, rx=16.0, ry=13.0, cx=40.0, cy=30.0):
    """One realistic cell and the points the REAL acquisition planner would put in it.

    A 32 x 26 px ellipse — the Huh7 geometry the sparse-path numbers were measured on — sampled by
    ``cell_sampling.points_for_outline``, the very function the focal-band export calls. Tidy random
    points would misrepresent the spacing this feature actually gets (the planner spreads its points
    deliberately, so the median nearest-neighbour distance is a large fraction of the diameter, and
    the length scale is derived from exactly that)."""
    from raman.imaging import cell_sampling as _cs
    t = np.linspace(0.0, 2.0 * np.pi, 64, endpoint=False)
    outline = [(cx + rx * np.cos(a), cy + ry * np.sin(a)) for a in t]
    pts = _cs.points_for_outline(outline, (cx, cy), n)
    return np.asarray(pts, dtype=float), outline, (cx, cy)


def _ramp_points(n=7, slope=3.0):
    """The planner's points in that cell, valued by a pure linear ramp in x."""
    xy, _outline, _c = _planner_cell(n=n)
    return xy, 100.0 + slope * xy[:, 0]


def test_interpolate_at_reproduces_the_measured_value_at_a_measured_point():
    xy, val = _ramp_points()
    got = cfm.interpolate_at(xy, val, xy, kind="krige")
    # A pinned nugget is deliberately NOT zero, so the posterior mean smooths the data slightly; it
    # must still land far closer to each measurement than to the cell mean (the mode it replaces).
    assert np.max(np.abs(got - val)) < 0.05 * float(np.ptp(val))
    assert np.max(np.abs(got - val)) < np.max(np.abs(val.mean() - val))


def test_interpolate_at_follows_the_gradient_between_the_measured_points():
    xy, val = _ramp_points()
    # Sampled over the cell's whole interior, as the map draws it. The failure mode being guarded is
    # the shipped free-nugget fit, whose field spans ~0.1 % of the measured spread (i.e. one flat
    # colour per cell, which is the mode this one is meant to replace).
    gy, gx = np.mgrid[17:43:27j, 24:56:33j]        # the cell's own bounding box
    got = cfm.interpolate_at(xy, val, np.column_stack([gx.ravel(), gy.ravel()]), kind="krige")
    assert float(np.ptp(got)) > 0.5 * float(np.ptp(val))
    # ... and it is a better picture of the truth than the one colour it replaces. This is the whole
    # claim of the mode: against the true ramp, the interpolated field must beat the per-cell mean by
    # a wide margin (measured on a realistic cell: RMSE 128 vs 237 for the mean).
    truth = 100.0 + 3.0 * gx.ravel()
    rmse_field = float(np.sqrt(np.mean((got - truth) ** 2)))
    rmse_mean = float(np.sqrt(np.mean((val.mean() - truth) ** 2)))
    assert rmse_field < 0.6 * rmse_mean


def test_krige_field_is_deterministic_and_seed_free():
    xy, val = _ramp_points()
    q = np.array([[5.0, 5.0], [20.0, 25.0]], dtype=float)
    a = cfm.interpolate_at(xy, val, q, kind="krige")
    b = cfm.interpolate_at(xy, val, q, kind="krige")
    assert np.array_equal(a, b)
    # The length scale is the cell's own median nearest-neighbour spacing, not a fitted parameter.
    assert cfm.point_spacing(xy) > 0
    assert np.allclose(a, cfm.interpolate_at(xy, val, q, kind="krige",
                                             length_scale=cfm.point_spacing(xy)))


def test_nearest_interpolator_is_voronoi_over_the_measured_points():
    xy = np.array([[0.0, 0.0], [10.0, 0.0], [0.0, 10.0]], dtype=float)
    val = np.array([1.0, 2.0, 3.0])
    got = cfm.interpolate_at(xy, val, np.array([[0.4, 0.4], [9.0, 1.0], [1.0, 9.0]]), kind="nearest")
    assert got.tolist() == [1.0, 2.0, 3.0]
    # Every returned value is one of the MEASURED values — nearest never invents a level.
    assert set(cfm.interpolate_at(xy, val, np.array([[3.0, 3.0], [7.0, 2.0]]),
                                  kind="nearest").tolist()) <= set(val.tolist())


def test_a_constant_measurement_gives_a_constant_field():
    xy, _ = _ramp_points()
    got = cfm.interpolate_at(xy, np.full(xy.shape[0], 7.0), np.array([[1.0, 2.0], [20.0, 20.0]]),
                             kind="krige")
    assert np.allclose(got, 7.0)


def test_labelled_field_is_clipped_to_each_cells_own_mask():
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1
    lab[7:11, 7:11] = 2
    xy1 = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    pts = {1: (xy1, np.array([10.0, 20.0, 30.0, 40.0]))}
    field, stats = cfm.render_labelled_field(lab, pts, kind="krige", means_by_cell={2: 99.0})
    assert field.shape == lab.shape
    assert np.isfinite(field[lab == 1]).all()
    assert np.allclose(field[lab == 2], 99.0)                 # cell 2: too few points -> its mean
    assert not np.isfinite(field[lab == 0]).any(), "a background pixel was coloured"
    assert stats["mapped"] == 1 and stats["fallback"] == 1
    assert stats["point_counts"] == [4]
    # The field over cell 1 must equal interpolate_at called on that cell's own pixels — the map is
    # nothing but the interpolator, so this pins the two together.
    rr, cc = np.nonzero(lab == 1)
    want = cfm.interpolate_at(xy1, pts[1][1], np.column_stack([cc, rr]).astype(float), kind="krige")
    assert np.allclose(field[rr, cc], want)


def test_labelled_field_maps_the_stride_and_origin_of_the_drawn_window():
    lab_full = np.zeros((20, 20), dtype=np.int32)
    lab_full[4:16, 4:16] = 1
    xy = np.array([[5.0, 5.0], [14.0, 5.0], [5.0, 14.0], [14.0, 14.0]], dtype=float)
    val = np.array([0.0, 100.0, 0.0, 100.0])                  # a pure x ramp
    sub = lab_full[2:18:2, 2:18:2]                            # the strided window Explore draws
    field, _stats = cfm.render_labelled_field(sub, {1: (xy, val)}, x0=2, y0=2, stride=2, kind="krige")
    rr, cc = np.nonzero(sub == 1)
    want = cfm.interpolate_at(xy, val, np.column_stack([2 + cc * 2, 2 + rr * 2]).astype(float),
                              kind="krige")
    assert np.allclose(field[rr, cc], want), "the strided window was queried in the wrong pixel frame"


def test_a_cell_with_no_points_and_no_mean_is_left_uncoloured():
    lab = np.zeros((6, 6), dtype=np.int32)
    lab[1:5, 1:5] = 3
    field, stats = cfm.render_labelled_field(lab, {}, kind="krige")
    assert not np.isfinite(field).any()
    assert stats["mapped"] == 0 and stats["fallback"] == 0 and stats["unmapped"] == 1


def test_located_points_pairs_each_cells_spectra_with_its_positions():
    ps, wn, sp, _labels = _fixture()
    got = cfm.located_points(ps, sp, wn, 2900.0, 40.0)
    assert set(got) == set(ps)
    xy, scal = got[1]
    want_xy, want_sc = cfm.cell_scalar_at_points(ps[1], sp[1], wn, 2900.0, 40.0)
    assert np.array_equal(xy, want_xy) and np.array_equal(scal, want_sc)
    # A cell with no located point at all is absent (not an empty entry the caller must guard).
    assert 1 not in cfm.located_points({1: ps[1]}, {1: {}}, wn, 2900.0, 40.0)


def test_the_interpolator_labels_name_what_the_operator_is_shown():
    assert set(cfm.SPARSE_INTERPOLATORS) == {"krige", "nearest"}
    assert "point spacing" in cfm.SPARSE_INTERPOLATORS["krige"]
    assert cfm.SPARSE_INTERPOLATORS["nearest"] == "Nearest Measured Point"
    assert cfm.MIN_FIELD_POINTS == 3


def test_a_non_finite_band_value_is_dropped_rather_than_erasing_the_whole_cell():
    """One NaN among a cell's points made ``scalar.mean()`` NaN, so the posterior mean was NaN
    everywhere and the cell drew NOTHING — while the status line still counted it as interpolated
    from all its points. The finite measurements are the measurements; the NaN is not one."""
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1
    xy = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    val = np.array([10.0, 20.0, 30.0, np.nan])
    field, stats = cfm.render_labelled_field(lab, {1: (xy, val)}, kind="krige",
                                            means_by_cell={1: 99.0})
    assert np.isfinite(field[lab == 1]).all(), "one NaN erased the cell"
    assert stats["mapped"] == 1 and stats["point_counts"] == [3], "the NaN was counted as a point"
    # The drawn field is the interpolation of the THREE finite measurements, nothing else.
    rr, cc = np.nonzero(lab == 1)
    want = cfm.interpolate_at(xy[:3], val[:3], np.column_stack([cc, rr]).astype(float), kind="krige")
    assert np.allclose(field[rr, cc], want)


def test_a_cell_left_with_too_few_finite_values_falls_back_and_is_not_counted_as_mapped():
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1
    lab[7:11, 7:11] = 2
    xy = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    val = np.array([10.0, np.nan, np.nan, np.nan])
    field, stats = cfm.render_labelled_field(lab, {1: (xy, val)}, kind="krige",
                                            means_by_cell={1: 99.0})
    assert np.allclose(field[lab == 1], 99.0), "a cell with one finite point was interpolated"
    assert stats["mapped"] == 0 and stats["fallback"] == 1 and stats["point_counts"] == []
    # ... and with no mean to fall back on it is UNMAPPED, which is a count the caller must report.
    field2, stats2 = cfm.render_labelled_field(lab, {1: (xy, val)}, kind="krige")
    assert not np.isfinite(field2[lab == 1]).any()
    assert stats2["unmapped"] == 2 and stats2["mapped"] == 0


def test_the_field_reports_the_area_it_mapped_so_a_caller_can_state_the_coverage():
    """How much of a cell was actually MEASURED is the load-bearing number about the picture: the
    caller divides the laser spots' area by this to say what fraction of the colour is interpolated."""
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1                                     # 16 px
    lab[7:11, 7:11] = 2                                   # 16 px, falls back to its mean
    xy = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    _field, stats = cfm.render_labelled_field(lab, {1: (xy, np.array([10.0, 20.0, 30.0, 40.0]))},
                                             kind="krige", means_by_cell={2: 99.0})
    assert stats["mapped_px"] == 16, "the mapped area is not the interpolated cells' own pixels"


def test_the_mapped_mask_marks_exactly_the_pixels_mapped_px_counts():
    """``mapped_px`` is the DENOMINATOR of "x % of the mapped area lies above the top of the colour
    scale", so a caller counting that fraction needs to know WHICH pixels those are. Counted over the
    whole field instead, a cell filled flat at a hot per-cell mean inflated the numerator without
    touching the denominator."""
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1                                     # interpolated
    lab[7:11, 7:11] = 2                                   # flat at its mean
    xy = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    field, stats = cfm.render_labelled_field(lab, {1: (xy, np.array([10.0, 20.0, 30.0, 40.0]))},
                                            kind="krige", means_by_cell={2: 1000.0})
    assert stats["mapped_mask"].shape == lab.shape
    assert np.array_equal(stats["mapped_mask"], lab == 1)
    assert int(stats["mapped_mask"].sum()) == stats["mapped_px"]
    # The flat cell IS above any scale the interpolated cell reaches, and it is NOT in the mask.
    assert (field[lab == 2] > np.nanmax(field[lab == 1])).all()
    assert not stats["mapped_mask"][lab == 2].any()


def test_a_label_outside_the_scope_is_skipped_rather_than_called_a_measurement_failure():
    """Explore hands the whole segmentation's label window, so a cell that was segmented and never
    targeted was counted as ``unmapped`` and reported as a cell that "could not be coloured at all (no
    finite value)" — a statement about a measurement that was never attempted. Out of scope is its own
    count, and it is still not drawn."""
    lab = np.zeros((12, 12), dtype=np.int32)
    lab[2:6, 2:6] = 1                                     # measured and interpolated
    lab[7:11, 7:11] = 2                                   # measured, nothing finite to show
    lab[0:2, 9:12] = 9                                    # segmented, never targeted
    xy = np.array([[2.0, 2.0], [5.0, 2.0], [2.0, 5.0], [5.0, 5.0]], dtype=float)
    pts = {1: (xy, np.array([10.0, 20.0, 30.0, 40.0]))}
    field, stats = cfm.render_labelled_field(lab, pts, kind="krige", scope_ids={1, 2})
    assert (stats["mapped"], stats["fallback"]) == (1, 0)
    assert stats["unmapped"] == 1, "the measured cell with nothing finite stopped being counted"
    assert stats["out_of_scope"] == 1
    # NAMED, not just counted: only the caller knows whether a skipped label is a cell that carries no
    # measurement or simply the neighbouring well's, and those are opposite things to say about it.
    assert stats["out_of_scope_ids"] == [9]
    assert not np.isfinite(field[lab == 9]).any(), "a cell out of scope was coloured"
    # THE CONTROL: with no scope given, nothing is skipped and cell 9 is counted as before.
    _f, wide = cfm.render_labelled_field(lab, pts, kind="krige")
    assert wide["unmapped"] == 2 and wide["out_of_scope"] == 0
