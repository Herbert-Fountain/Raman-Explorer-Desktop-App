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
