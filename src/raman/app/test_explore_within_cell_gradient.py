"""Explore's heat map as a WITHIN-CELL map: the measured points, and a gradient between them.

Herb collects about seven Raman points per cell, and "Heatmap: Band A" averaged them into ONE colour
per cell — throwing away exactly the within-cell chemical structure the acquisition paid for. This
file pins the two further readings of the same numbers and, above all, their HONESTY: that the default
mode is untouched, that a drawn point's colour is its OWN measurement, that no pixel outside a cell's
mask is ever coloured, that a cell with too few located points falls back to a flat mean AND is
counted, and that the standing note says how much of the picture is interpolation.

Every assertion reads the RENDERED state — the ImageItem's array, the ScatterPlotItem's own data and
brushes — never what the code meant to draw. pyqtgraph keeps its last ``setData``, so "the spots are
gone" has to be read off the item.
"""
import numpy as np
import pytest

from qtpy.QtCore import QPointF
from qtpy.QtWidgets import QApplication

from raman.analysis import cell_field_map as cfm
from raman.app import explore_window
from raman.app.explore_window import HEAT_MODES


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------------------------------
# the fixture: three cells on a 40 x 40 frame, two wells, and DISTINCT per-point probe values
# --------------------------------------------------------------------------------------------------
#
# Cell 1 (well A1) and cell 2 (well B1) carry four located points each; cell 3 carries two, which is
# below cell_field_map.MIN_FIELD_POINTS, so it is the fallback case. The probe LEVELS are all distinct
# and all different from every per-cell mean, so a wrong binding (point <-> colour, cell <-> mean,
# mode <-> scale) cannot coincide with the right answer.

_BLOCKS = {1: (4, 10, 4, 10), 2: (4, 10, 20, 26), 3: (20, 26, 4, 10)}
_POINTS = {
    1: {0: (5.0, 5.0), 1: (8.0, 5.0), 2: (5.0, 8.0), 3: (8.0, 8.0)},
    2: {0: (21.0, 5.0), 1: (24.0, 5.0), 2: (21.0, 8.0), 3: (24.0, 8.0)},
    3: {0: (5.0, 21.0), 1: (8.0, 24.0)},
}
_LEVELS = {1: {0: 10.0, 1: 20.0, 2: 30.0, 3: 40.0},
           2: {0: 50.0, 1: 60.0, 2: 70.0, 3: 80.0},
           3: {0: 90.0, 1: 95.0}}
_WELLS = {"A1": (0, 0, 16, 16), "B1": (18, 0, 16, 16)}
_BAND_C, _BAND_HW = 1200.0, 50.0        # inside the fixture axis, as a real band is


def _labels():
    lab = np.zeros((40, 40), dtype=np.int32)
    for cid, (r0, r1, c0, c1) in _BLOCKS.items():
        lab[r0:r1, c0:c1] = cid
    return lab


def _cells():
    out = []
    for cid, (r0, r1, c0, c1) in _BLOCKS.items():
        cx, cy = (c0 + c1 - 1) / 2.0, (r0 + r1 - 1) / 2.0
        th = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
        out.append({"id": cid, "x": cx, "y": cy, "area_px": float((r1 - r0) * (c1 - c0)),
                    "outline": [(cx + 3.0 * np.cos(t), cy + 3.0 * np.sin(t)) for t in th]})
    return out


def _state(with_positions=True, wells=True):
    """A real AppState with real merged band results whose sidecar carries the planned pixels."""
    from raman.core.app_state import AppState
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    names = {f"c{c}_p{s}": np.full(64, 1.0 + 0.01 * s) for c, subs in _LEVELS.items() for s in subs}
    sidecar = {f"c{c}_p{s}": xy for c, subs in _POINTS.items() for s, xy in subs.items()}
    merged = merge_band_results(["A"], reader=lambda _p: (names, wn),
                               sample_points=(sidecar if with_positions else None))
    st = AppState()
    st["bf_img"] = np.zeros((40, 40), dtype=np.float32)
    st["labels"] = _labels()
    st["um_per_px"] = 0.93
    st["mosaic_cells"] = _cells()
    st["band_results"] = merged
    st["band_results_token"] = f"tok-grad-{with_positions}"
    st["subtract_background"] = False
    if wells:
        st["slide_regions"] = dict(_WELLS)
    return st


class _Bridge:
    def __init__(self, state):
        self._state = state

    @property
    def state(self):
        return self._state

    def mark_dirty(self):
        pass


def _probe_art(ew):
    """Install the DISTINCT probe values on the built art, keeping the positions the real build
    carried. A single-bin wavenumber axis inside the Band A window makes the band scalar exactly the
    probe level for BOTH readers (``_band_means`` over the per-cell means, and
    ``cell_field_map.located_points`` over the per-point spectra), so the two cannot silently differ.
    The real preprocessor L2-normalises, which by design erases a constant scale factor — hence the
    probe levels go in here rather than being smuggled through it."""
    art = ew._art
    ids = [int(c) for c in art["ids"]]
    n = int(np.asarray(art["wn"]).size)
    art["spectra"] = np.array([np.full(n, float(np.mean(list(_LEVELS[c].values())))) for c in ids])
    art["point_spectra"] = {c: {s: np.full(n, float(v)) for s, v in _LEVELS[c].items()} for c in ids}
    ew._view_memo.clear()
    return ew


def _built(state=None, mode=None, interp=None, probe=None):
    ew = explore_window.ExploreWindow(
        cfg={}, viewer=None, cluster_palette=[(10, 20, 30, 255), (40, 50, 60, 255)],
        explore_ops={}, precompute_embeddings=lambda *a, **k: None,
        targeting_bridge=_Bridge(_state() if state is None else state), targeting_shared={})
    ew.open()
    ew._build_from_band_results(sync=True)
    (probe or _probe_art)(ew)
    ew._sA_c.setValue(_BAND_C)
    ew._sA_w.setValue(_BAND_HW)
    if mode is not None:
        ew._btn_heatmap.setChecked(True)          # the real toggled wiring
        if interp is not None:
            ew._interp_combo.setCurrentIndex(ew._interp_combo.findData(interp))
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        ew._redraw_bf_fills()
    return ew


def _choose_well(ew, well):
    ew._well_combo.setCurrentIndex(ew._well_combo.findData(well))


def _spot_colors(ew):
    """``{(x, y): (r, g, b, a)}`` read off the RENDERED locator scatter — from its PEN, because the
    ring is hollow: a filled disc would paint one measurement's colour over thousands of times the
    area that measurement covers (see the locator tests below)."""
    xs, ys = ew._ex_pts.getData()
    out = {}
    for i, (x, y) in enumerate(zip(np.asarray(xs), np.asarray(ys))):
        out[(float(x), float(y))] = tuple(ew._ex_pts.data["pen"][i].color().getRgb())
    return out


def _want_rgba(ew, v, vmin, vmax, alpha=255):
    """The colour ``v`` must map to, computed INDEPENDENTLY of the window: the chosen matplotlib
    colormap over (vmin, vmax), clipped, truncated to bytes — the documented rule."""
    from matplotlib import colormaps
    t = float(np.clip((v - vmin) / (vmax - vmin), 0.0, 1.0))
    r, g, b, _a = colormaps[ew._heat["name"]](t)
    return (int(r * 255), int(g * 255), int(b * 255), int(alpha))


# --------------------------------------------------------------------------------------------------
# 1. the mode control, and that the default mode is untouched
# --------------------------------------------------------------------------------------------------

def test_the_mode_control_offers_the_three_readings_and_defaults_to_one_colour_per_cell(_app):
    ew = _built()
    combo = ew._heat_mode_combo
    assert [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] == \
        [(lbl, key) for key, lbl in HEAT_MODES]
    assert combo.currentData() == "cell" and ew._heat_mode() == "cell"
    assert not combo.isEnabled(), "the mode chooser is live before the heat map is even on"
    # The interpolation chooser is hidden until it means something, and names its assumption in full.
    assert ew._interp_combo.isHidden()
    assert [ew._interp_combo.itemData(i) for i in range(ew._interp_combo.count())] == \
        ["krige", "nearest"]
    ew._btn_heatmap.setChecked(True)
    assert combo.isEnabled()
    assert ew._interp_combo.isHidden(), "the interpolator is offered in a mode that has none"
    ew._heat_mode_combo.setCurrentIndex(combo.findData("gradient"))
    assert not ew._interp_combo.isHidden() and ew._heat_interp() == "krige"


def test_one_colour_per_cell_still_paints_each_cells_own_mean_and_nothing_else(_app):
    """THE CONTROL for every mode below: the default reading still paints one colour per cell, that
    cell's own mean in Band A, with no measured-point spot, its own colorbar label and no standing note.

    One thing about it DID change, in the second review pass (section 12): the top of its colour scale
    is now the same robust percentile the two per-point readings use, because two rules for the top of
    the scale meant that switching reading recoloured a cell whose mean had not moved."""
    ew = _built(mode="cell")
    img = ew._ex_cov.image
    assert img.shape == (40, 40, 4)
    means = {c: float(np.mean(list(_LEVELS[c].values()))) for c in _LEVELS}
    vmin, vmax = ew._heat["vmin"], ew._heat["vmax"]
    assert (vmin, vmax) == ew._heat_scale(
        [v for subs in _LEVELS.values() for v in subs.values()] + list(means.values()))
    for cid, (r0, _r1, c0, _c1) in _BLOCKS.items():
        assert tuple(img[r0, c0]) == _want_rgba(ew, means[cid], vmin, vmax, 190)
    assert tuple(img[0, 0]) == (0, 0, 0, 0), "a background pixel was coloured"
    assert ew._ex_pts.getData()[0] is None or len(ew._ex_pts.getData()[0]) == 0
    assert ew._cbar.getAxis("left").labelText == "Mean Intensity in Band A (a.u.)"
    assert ew._lbl_field.isHidden() and ew._lbl_field.text() == ""


# --------------------------------------------------------------------------------------------------
# 2. "Measured Points": a point's colour is its OWN measurement
# --------------------------------------------------------------------------------------------------

def test_each_measured_point_is_drawn_at_its_own_pixel_in_its_own_colour(_app):
    ew = _built(mode="points")
    spots = _spot_colors(ew)
    want_pos = {xy for subs in _POINTS.values() for xy in subs.values()}
    assert set(spots) == want_pos, "a point was drawn somewhere other than its planned pixel"
    vmin, vmax = ew._heat["vmin"], ew._heat["vmax"]
    for cid, subs in _POINTS.items():
        for sub, xy in subs.items():
            assert spots[xy] == _want_rgba(ew, _LEVELS[cid][sub], vmin, vmax), (cid, sub)
    # The four points of one cell are FOUR DIFFERENT colours — the whole point of the mode.
    assert len({spots[xy] for xy in _POINTS[1].values()}) == 4
    # The true-spot overlay carries the same points, sized to the real laser spot in image pixels.
    xs_t, _ys_t = ew._ex_pts_true.getData()
    assert len(xs_t) == len(spots)
    assert ew._ex_pts_true.opts["size"] == pytest.approx(1.3 / 0.93, rel=1e-6)


def test_measured_points_mode_claims_no_colour_between_the_points(_app):
    ew = _built(mode="points")
    img = ew._ex_cov.image
    # The cells are shaded a neutral grey (r == g == b): a footprint, not an intensity.
    for cid, (r0, _r1, c0, _c1) in _BLOCKS.items():
        r, g, b, a = (int(v) for v in img[r0, c0])
        assert r == g == b and a > 0, (cid, img[r0, c0])
    assert tuple(img[0, 0]) == (0, 0, 0, 0)
    assert "no colour is claimed" in ew._lbl_field.text()


# --------------------------------------------------------------------------------------------------
# 3. "Within-Cell Gradient": the field is cell_field_map's, clipped to the cell
# --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("interp", ["krige", "nearest"])
def test_the_gradient_is_cell_field_maps_own_field_clipped_to_the_cells_mask(_app, interp):
    ew = _built(mode="gradient", interp=interp)
    img = ew._ex_cov.image
    assert img.shape == (40, 40, 4)
    vmin, vmax = ew._heat["vmin"], ew._heat["vmax"]
    lab = _labels()
    for cid in (1, 2):
        xy = np.array([_POINTS[cid][s] for s in sorted(_POINTS[cid])], dtype=float)
        scal = np.array([_LEVELS[cid][s] for s in sorted(_LEVELS[cid])], dtype=float)
        rr, cc = np.nonzero(lab == cid)
        want = cfm.interpolate_at(xy, scal, np.column_stack([cc, rr]).astype(float), kind=interp)
        for r, c, v in zip(rr, cc, want):
            assert tuple(img[r, c]) == _want_rgba(ew, v, vmin, vmax, 190), (cid, r, c)
    # NOT one colour per cell: the field really varies inside a cell.
    r0, r1, c0, c1 = _BLOCKS[1]
    assert len({tuple(px) for px in img[r0:r1, c0:c1].reshape(-1, 4)}) > 1
    # and nothing outside a cell is coloured at all
    assert not img[..., 3][lab == 0].any(), "a background pixel was coloured"


def test_a_cell_with_too_few_located_points_falls_back_to_its_mean_and_is_counted(_app):
    ew = _built(mode="gradient")
    img = ew._ex_cov.image
    r0, r1, c0, c1 = _BLOCKS[3]
    mean3 = float(np.mean(list(_LEVELS[3].values())))
    want = _want_rgba(ew, mean3, ew._heat["vmin"], ew._heat["vmax"], 190)
    patch = img[r0:r1, c0:c1].reshape(-1, 4)
    assert {tuple(px) for px in patch} == {want}, "cell 3 was interpolated from 2 points"
    txt = ew._lbl_field.text()
    assert "2 cell(s) interpolated" in txt
    assert "1 shown flat at their cell mean" in txt
    assert f"fewer than {cfm.MIN_FIELD_POINTS} located points" in txt


def test_the_note_states_how_many_points_each_mapped_cell_came_from(_app):
    ew = _built(mode="gradient")
    txt = ew._lbl_field.text()
    assert "from 4 measured points each (median 4)" in txt
    assert "drawn on top" in txt, "the note does not say the measurements stay visible"
    assert "Kriging" in txt and "point spacing" in txt
    # The tooltip is where the planned-vs-actual accuracy lives.
    tip = ew._lbl_field.toolTip()
    assert "PLANNED pixels" in tip and "landmark fit" in tip and "RMS" in tip


def test_the_measured_points_stay_drawn_over_the_gradient(_app):
    """(a) of the honesty requirement: the interpolation must never be shown alone."""
    ew = _built(mode="gradient")
    assert len(_spot_colors(ew)) == sum(len(s) for s in _POINTS.values())
    vmin, vmax = ew._heat["vmin"], ew._heat["vmax"]
    spots = _spot_colors(ew)
    assert spots[_POINTS[1][0]] == _want_rgba(ew, _LEVELS[1][0], vmin, vmax)


# --------------------------------------------------------------------------------------------------
# 4. the colour scale and the colorbar agree across modes
# --------------------------------------------------------------------------------------------------

def test_the_scale_covers_the_values_actually_drawn_and_the_colorbar_says_which(_app):
    all_points = [v for subs in _LEVELS.values() for v in subs.values()]
    means = [float(np.mean(list(_LEVELS[c].values()))) for c in _LEVELS]
    want = float(np.percentile(sorted(all_points + means), explore_window.HEAT_VMAX_PERCENTILE))
    ew = _built(mode="cell")
    assert (ew._heat["vmin"], ew._heat["vmax"]) == (0.0, want), "cell"
    for mode in ("points", "gradient"):
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        # vmin stays grounded at 0; the top of the scale is a robust percentile of the per-POINT values
        # and the per-cell means of the WHOLE BUILD — per-point values reach higher than any per-cell
        # mean, so keeping the per-cell vmax would clip the brightest measurements.
        assert (ew._heat["vmin"], ew._heat["vmax"]) == (0.0, want), mode
        assert ew._heat["vmax"] > max(means), mode
        assert ew._cbar.getAxis("left").labelText != "Mean Intensity in Band A (a.u.)", mode
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("points"))
    assert "measured points" in ew._cbar.getAxis("left").labelText
    assert "at each measured point" in ew._cbar_widget.toolTip()
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("gradient"))
    assert "interpolated" in ew._cbar.getAxis("left").labelText
    assert "interpolated between the measured points" in ew._cbar_widget.toolTip()
    ew._interp_combo.setCurrentIndex(ew._interp_combo.findData("nearest"))
    assert "nearest point" in ew._cbar.getAxis("left").labelText
    assert cfm.SPARSE_INTERPOLATORS["nearest"] in ew._cbar_widget.toolTip()
    # The colorbar's own levels are the scale the pixels were coloured with, not a stale pair.
    assert ew._cbar.levels() == (ew._heat["vmin"], ew._heat["vmax"])


def test_the_colorbar_levels_follow_the_band_window(_app):
    ew = _built(mode="gradient")
    before = ew._heat["vmax"]
    ew._sA_c.setValue(1671.0)          # the real spin wiring -> recolor
    assert ew._cbar.levels() == (ew._heat["vmin"], ew._heat["vmax"])
    assert before > 0


# --------------------------------------------------------------------------------------------------
# 5. wells, groups, blanks, and leaving no stale raster behind
# --------------------------------------------------------------------------------------------------

def test_choosing_a_well_maps_only_that_wells_cells_in_every_mode(_app):
    for mode in ("points", "gradient"):
        ew = _built(mode=mode)
        _choose_well(ew, "A1")
        lab = _labels()
        img = ew._ex_cov.image
        assert ew._ex_cov.image.shape[:2] == (16, 16), mode      # A1's crop at full resolution
        # only cell 1's points are drawn
        assert set(_spot_colors(ew)) == set(_POINTS[1].values()), mode
        if mode == "gradient":
            sub = lab[0:16, 0:16]
            assert img[..., 3][sub == 1].all()
            assert not img[..., 3][sub == 0].any(), mode
        _choose_well(ew, "B1")
        assert set(_spot_colors(ew)) == set(_POINTS[2].values()), mode


def test_switching_mode_or_well_leaves_no_stale_raster_or_spots(_app):
    ew = _built(mode="gradient")
    grad = ew._ex_cov.image.copy()
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("cell"))
    assert not np.array_equal(ew._ex_cov.image, grad), "the gradient raster survived the mode change"
    xs, _ys = ew._ex_pts.getData()
    assert xs is None or len(xs) == 0, "the measured-point spots survived the mode change"
    assert ew._lbl_field.isHidden() and ew._lbl_field.text() == "", \
        "the gradient note survived the mode change"
    # ... and turning the heat map OFF clears them too, back to the plain green fills.
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("points"))
    assert len(_spot_colors(ew)) > 0
    ew._btn_heatmap.setChecked(False)
    xs, _ys = ew._ex_pts.getData()
    assert xs is None or len(xs) == 0
    assert tuple(ew._ex_cov.image[_BLOCKS[1][0], _BLOCKS[1][2]]) == (0, 110, 0, 150)


def test_a_well_crop_maps_the_field_in_the_windows_own_pixel_frame(_app):
    """The drawn array is a CROP mapped onto its box, so an off-by-origin field would still look
    plausible. Pin the crop's rect and one interior pixel against the interpolator directly."""
    ew = _built(mode="gradient")
    _choose_well(ew, "B1")
    r = ew._ex_cov.mapRectToParent(ew._ex_cov.boundingRect())
    assert (r.x(), r.y(), r.width(), r.height()) == (18.0, 0.0, 16.0, 16.0)
    xy = np.array([_POINTS[2][s] for s in sorted(_POINTS[2])], dtype=float)
    scal = np.array([_LEVELS[2][s] for s in sorted(_LEVELS[2])], dtype=float)
    want = cfm.interpolate_at(xy, scal, np.array([[22.0, 6.0]]), kind="krige")[0]
    got = tuple(ew._ex_cov.image[6, 22 - 18])
    assert got == _want_rgba(ew, want, ew._heat["vmin"], ew._heat["vmax"], 190)


def test_named_groups_and_the_gate_are_unaffected_by_the_new_modes(_app):
    ew = _built(mode="gradient")
    ew._groups.update({1: "live", 2: "dead"})
    ew._gated.update({1})
    ew._redraw_bf_fills()
    # Heat-map mode has always ignored group colours (the branch returns before them); the gradient
    # must not resurrect them, and the group/gate MEMBERSHIP must be untouched by drawing.
    r0, _r1, c0, _c1 = _BLOCKS[1]
    want_grp = tuple(ew._group_color("live")) + (160,)
    assert tuple(ew._ex_cov.image[r0, c0]) != want_grp
    assert ew._groups == {1: "live", 2: "dead"} and ew._gated == {1}
    # Turning the heat map off restores the group colours the palette gives.
    ew._btn_heatmap.setChecked(False)
    assert tuple(ew._ex_cov.image[r0, c0]) == want_grp


def test_including_blanks_never_puts_a_blank_in_a_within_cell_map(_app):
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    names = {f"c{c}_p{s}": np.full(64, 1.0 + 0.01 * s) for c, subs in _LEVELS.items() for s in subs}
    names["blank_0"] = np.full(64, 5.0)
    sidecar = {f"c{c}_p{s}": xy for c, subs in _POINTS.items() for s, xy in subs.items()}
    st = _state()
    st["band_results"] = merge_band_results(["A"], reader=lambda _p: (names, wn),
                                            sample_points=sidecar)
    st["band_results_token"] = "tok-grad-blank"
    st["blank_px"] = [(35.0, 35.0)]
    st["blank_ids"] = [0]
    ew = _built(state=st, mode="gradient")
    ew._chk_include_blanks.setChecked(True)          # the real toggle wiring
    ew._redraw_bf_fills()
    assert set(_spot_colors(ew)) == {xy for subs in _POINTS.values() for xy in subs.values()}
    assert (35.0, 35.0) not in _spot_colors(ew), "a background point was drawn as a cell measurement"


# --------------------------------------------------------------------------------------------------
# 6. positions: recorded, replayed, or refused — and the mode still draws something
# --------------------------------------------------------------------------------------------------

def test_the_note_says_the_positions_were_the_ones_the_export_recorded(_app):
    ew = _built(mode="gradient")
    assert "positions the export recorded" in ew._lbl_field.text()


def test_a_round_with_no_recorded_positions_replays_the_plan_and_says_so(_app):
    """Herb's already-collected rounds: the export never wrote the pixels down, so the positions are
    replayed from the acquisition plan — and the note must not pass that off as a recording."""
    st = _state(with_positions=False)
    st["band_npts"] = {0: 4}
    st["band_plan"] = {"cell_band": {1: 0, 2: 0, 3: 0}}
    ew = _built(state=st, mode="gradient")
    txt = ew._lbl_field.text()
    assert "replayed from the acquisition plan" in txt
    assert "positions the export recorded" not in txt
    assert len(_spot_colors(ew)) > 0, "nothing was drawn at all"


def test_a_resegmentation_since_the_export_refuses_to_place_the_points(_app):
    st = _state(with_positions=False)
    st["band_npts"] = {0: 4}
    st["band_plan"] = {"cell_band": {1: 0, 2: 0, 3: 0}}
    st["exported_point_seg"] = "a-different-segmentation"
    ew = _built(state=st, mode="gradient")
    assert "segmentation has changed" in ew._lbl_field.text()
    assert len(_spot_colors(ew)) == 0, "points were placed against a segmentation that has changed"
    # Every cell still gets its honest flat mean rather than vanishing from the view.
    r0, _r1, c0, _c1 = _BLOCKS[1]
    mean1 = float(np.mean(list(_LEVELS[1].values())))
    assert tuple(ew._ex_cov.image[r0, c0]) == _want_rgba(
        ew, mean1, ew._heat["vmin"], ew._heat["vmax"], 190)


# --------------------------------------------------------------------------------------------------
# 7. the mode survives the per-well swap, including a snapshot that predates it
# --------------------------------------------------------------------------------------------------

def test_the_mode_round_trips_through_the_well_swap_snapshot(_app):
    ew = _built(mode="gradient", interp="nearest")
    snap = ew.capture_transient_state()
    assert snap["heat"]["mode"] == "gradient" and snap["heat"]["interp"] == "nearest"
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("cell"))
    ew.restore_transient_state(snap)
    assert ew._heat_mode() == "gradient" and ew._heat_interp() == "nearest"
    assert ew._heat_mode_combo.currentData() == "gradient"
    assert ew._interp_combo.currentData() == "nearest"


def test_a_snapshot_saved_before_this_feature_restores_without_raising(_app):
    """``restore_transient_state`` does ``_heat.clear()`` then ``update(snapshot)``, so an old
    snapshot would leave ``_heat`` with no mode at all."""
    ew = _built(mode="gradient")
    ew.restore_transient_state({"heat": {"on": True, "name": "magma", "vmin": 0.0, "vmax": 1.0}})
    assert ew._heat_mode() == "cell" and ew._heat_interp() == "krige"
    assert ew._ex_cov.image is not None


# --------------------------------------------------------------------------------------------------
# 8. the overlay may not claim area it did not measure (review: the scientific lens)
# --------------------------------------------------------------------------------------------------

def test_only_the_true_size_spot_is_filled_and_the_locator_ring_is_hollow(_app):
    """A FILLED 7-device-pixel disc carrying a measurement's own colour claims ~2,500x the area the
    1.3 um laser spot measured (measured in the real window: 70.8 image px = 65.8 um across at a
    whole-well view). The locator ring therefore carries its colour in its PEN and has no brush at
    all; the only filled mark is the one sized to the true spot."""
    from qtpy.QtCore import Qt
    ew = _built(mode="points")
    assert ew._ex_pts.opts["brush"].style() == Qt.NoBrush, "the locator ring is a filled disc"
    assert all(b is None for b in ew._ex_pts.data["brush"]), "a per-point brush filled the ring"
    vmin, vmax = ew._heat["vmin"], ew._heat["vmax"]
    xs, ys = ew._ex_pts.getData()
    pens = {(float(x), float(y)): ew._ex_pts.data["pen"][i].color().getRgb()
            for i, (x, y) in enumerate(zip(xs, ys))}
    for cid, subs in _POINTS.items():
        for sub, xy in subs.items():
            assert pens[xy] == _want_rgba(ew, _LEVELS[cid][sub], vmin, vmax), (cid, sub)
    # The true-size spot IS filled - it is the only mark whose area was actually measured.
    assert ew._ex_pts_true.data["brush"][0] is not None
    assert ew._ex_pts_true.opts["size"] == pytest.approx(1.3 / 0.93, rel=1e-6)


def test_the_user_visible_note_calls_the_rings_locators_rather_than_measured_area(_app):
    """The words "the ring is a LOCATOR, not an area claim" existed only in source comments, where no
    operator reads them. They belong in the note ON SCREEN, in both per-point modes."""
    for mode in ("points", "gradient"):
        ew = _built(mode=mode)
        txt = ew._lbl_field.text()
        assert "only locate" in txt, (mode, txt)
        assert "wider than the ~1.3 µm laser spot" in txt, (mode, txt)


def test_the_locator_ring_is_hidden_where_it_would_swallow_the_cell_it_locates(_app):
    """At a whole-well view a constant-size ring is wider than the gap between the points it marks, so
    seven rings cover the cell and the gradient underneath is invisible. Measured in the real app: the
    gradient and Measured Points rendered to a mean |dRGB| of 0.15/255 over the same canvas."""
    ew = _built(mode="gradient")
    vb = ew._bf_plot.getViewBox()
    vb.setRange(xRange=(0.0, 4000.0), yRange=(0.0, 4000.0), padding=0)
    assert not ew._ex_pts.isVisible(), "the rings hide the gradient at a whole-well view"
    assert "zoom in" in ew._lbl_field.text().lower()
    # ... and zoomed onto one cell they come back: there the ring locates rather than swallows.
    vb.setRange(xRange=(3.0, 11.0), yRange=(3.0, 11.0), padding=0)
    assert ew._ex_pts.isVisible(), "the measurements are not marked even at cell zoom"
    assert "zoom in" not in ew._lbl_field.text().lower()
    # The true-size spot is never hidden: it is honest at every zoom.
    assert ew._ex_pts_true.isVisible()


def test_the_ring_visibility_rule_is_the_spacing_of_the_points_it_locates(_app):
    """The pure rule, at the numbers the review measured: a 70.8 image-px ring against a planner
    spacing of 8.4 px does not locate anything; the same ring at cell zoom (0.18 px) does."""
    assert not explore_window.locator_ring_fits(70.8, 8.4)
    assert explore_window.locator_ring_fits(0.18, 8.4)
    assert not explore_window.locator_ring_fits(8.4, 8.4), "a ring as wide as the gap still fits"
    assert explore_window.locator_ring_fits(1.0, None) is True, "no spacing known -> no claim to hide"


# --------------------------------------------------------------------------------------------------
# 9. the colour scale: one slide-wide rule, robust, and what it clips is stated
# --------------------------------------------------------------------------------------------------

def test_the_scale_is_the_same_in_every_well_so_two_wells_can_be_compared(_app):
    """A well-scoped vmax put two wells of one slide on incommensurate colour scales - exactly the
    comparison a multi-well dox experiment is for - while One Colour per Cell kept one slide-wide
    scale. One rule for all three modes."""
    ew = _built(mode="gradient")
    allw = (ew._heat["vmin"], ew._heat["vmax"])
    _choose_well(ew, "A1")
    a1 = (ew._heat["vmin"], ew._heat["vmax"])
    _choose_well(ew, "B1")
    b1 = (ew._heat["vmin"], ew._heat["vmax"])
    assert a1 == b1 == allw, "the colour scale narrowed to the chosen well"
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("points"))
    assert (ew._heat["vmin"], ew._heat["vmax"]) == allw


def test_the_top_of_the_scale_is_robust_to_one_hot_measurement(_app):
    """A per-point vmax is ~6x more outlier-sensitive than a 7-point mean was (measured on the real
    Band A values of docs/reference-data: one point at 10x the bulk left the bulk of the data in the
    bottom 10 % of the colorbar, against 63 % for the per-cell means). The top of the scale is a high
    percentile of the values behind the picture, tested here at the size a real well has — 300 cells x
    7 points — because a percentile can only exclude what a sample is big enough to call an outlier."""
    ew = _built(mode="points")
    bulk = list(np.linspace(100.0, 900.0, 2100))
    plain = ew._heat_scale(bulk)
    hot = ew._heat_scale(bulk + [9000.0])
    assert plain[0] == hot[0] == 0.0, "vmin left the ground"
    assert hot[1] < 1.1 * plain[1], "one hot point flattened the whole colour scale"
    assert hot[1] >= 0.9 * plain[1]
    # ... and nothing above the top of the scale is hidden: the standing note counts it.
    hotter = dict(_LEVELS[2])
    hotter[0] = 10_000.0
    n = int(np.asarray(ew._art["wn"]).size)
    ew._art["point_spectra"][2] = {s: np.full(n, float(v)) for s, v in hotter.items()}
    ew._view_memo.clear()
    ew._redraw_bf_fills()
    assert "percentile" in ew._lbl_field.text()
    assert "above it" in ew._lbl_field.text(), "the clipped measurement is not reported"


def _one_cell_state():
    """One cell only, so the slide-wide scale is that cell's own points and the posterior mean's
    overshoot above the brightest measurement has nowhere to hide."""
    st = _state()
    st["labels"] = np.where(_labels() == 1, 1, 0).astype(np.int32)
    st["mosaic_cells"] = [c for c in _cells() if c["id"] == 1]
    st["slide_regions"] = {}
    st["band_results_token"] = "tok-grad-one"
    return st


def test_the_note_reports_the_interpolated_area_drawn_above_the_top_of_the_scale(_app):
    """The Matern posterior mean is NOT bounded by its data: on the real 7-point planner geometry it
    left the measured envelope in 2000/2000 draws, by up to 14.6 % of the measured span. The hottest
    patch of a cell is then a clipped plateau that reads as a chemical domain. It must be stated."""
    one = _built(state=_one_cell_state(), mode="gradient")
    vmax = one._heat["vmax"]
    xy = np.array([_POINTS[1][s] for s in sorted(_POINTS[1])], dtype=float)
    scal = np.array([_LEVELS[1][s] for s in sorted(_LEVELS[1])], dtype=float)
    lab = np.where(_labels() == 1, 1, 0)
    rr, cc = np.nonzero(lab == 1)
    f = cfm.interpolate_at(xy, scal, np.column_stack([cc, rr]).astype(float), kind="krige")
    assert (f > vmax).any(), "the fixture does not overshoot; the test would prove nothing"
    txt = one._lbl_field.text()
    assert "of the mapped area" in txt and "above it" in txt, txt
    # THE CONTROL: a view whose field stays inside the scale says nothing of the kind.
    ew = _built(mode="gradient")
    assert "of the mapped area" not in ew._lbl_field.text()
    assert "runs 0 to" in ew._lbl_field.text()


# --------------------------------------------------------------------------------------------------
# 10. every number in the standing note describes the cells on screen
# --------------------------------------------------------------------------------------------------

def test_the_notes_position_clause_counts_only_the_cells_on_screen(_app):
    ew = _built(mode="gradient")
    assert "3 cell(s) at positions the export recorded" in ew._lbl_field.text()
    _choose_well(ew, "A1")
    txt = ew._lbl_field.text()
    assert "1 cell(s) interpolated" in txt
    assert "1 cell(s) at positions the export recorded" in txt
    assert "3 cell(s) at positions the export recorded" not in txt


def test_the_note_states_how_little_of_the_cell_was_actually_measured(_app):
    """0.6-1.7 % of a real cell's area is measured; the rest of the colour is interpolation. That
    number is the most load-bearing fact about the picture, so it is on screen.

    This test asserted the words "of the coloured area" until the fraction was found to be counted over
    the INTERPOLATED cells alone (see
    ``test_the_coverage_clause_counts_over_the_area_it_names``); the arithmetic below is unchanged and
    is what proves that, so only the name of the population moved."""
    ew = _built(mode="gradient")
    txt = ew._lbl_field.text()
    assert "of the interpolated area" in txt
    assert "extrapolat" in txt, "the note still calls edge pixels interpolation"
    # The stated fraction is the laser spots' own area over the area actually interpolated - two cells
    # of 36 px, four points each - not a guess.
    spot = ew._laser_spot_px()
    want = 8 * (np.pi / 4.0) * spot ** 2 / (2 * 36) * 100.0
    assert f"{want:.2g}" in txt, (txt, want)


def test_a_cell_that_could_not_be_coloured_at_all_is_counted_in_the_note(_app):
    ew = _built(mode="gradient")
    ew._art["point_spectra"] = {1: ew._art["point_spectra"][1]}     # cells 2 and 3 lose their points
    ew._art["spectra"] = np.array([np.full(int(np.asarray(ew._art["wn"]).size), np.nan)
                                   if int(c) != 1 else
                                   np.full(int(np.asarray(ew._art["wn"]).size),
                                           float(np.mean(list(_LEVELS[1].values()))))
                                   for c in ew._art["ids"]])
    ew._view_memo.clear()
    ew._redraw_bf_fills()
    assert "could not be coloured" in ew._lbl_field.text(), ew._lbl_field.text()


def test_a_non_finite_value_draws_nothing_rather_than_the_bottom_of_the_scale(_app):
    """matplotlib returns (0, 0, 0, 0) for NaN and the vectorised colour rule then forced alpha back
    to 255 - so "no value" was drawn opaque black, pixel-identical to the bottom of magma."""
    ew = _built(mode="points")
    rows = ew._heat_rgba_many([10.0, np.nan], 0.0, 100.0, 255)
    assert tuple(int(v) for v in rows[1]) == (0, 0, 0, 0)
    assert tuple(int(v) for v in rows[0]) == _want_rgba(ew, 10.0, 0.0, 100.0)
    assert ew._heat_rgba(np.nan, 0.0, 100.0) == (0, 0, 0, 0)     # the two paths agree


# --------------------------------------------------------------------------------------------------
# 11. the header row, the colorbar label, and the cost of one band step
# --------------------------------------------------------------------------------------------------

def test_the_interpolation_chooser_does_not_squeeze_the_status_line_off_the_row(_app):
    """Measured in the real window: the full sentence as the combo's own text took the header row's
    minimumSizeHint from 442 px to 867 px, and the only elastic widget is the status label - which
    collapsed to one word per line while the combo itself was clipped mid-word."""
    ew = _built(mode="points")
    row = ew._heat_mode_combo.parentWidget()
    narrow = row.minimumSizeHint().width()
    assert ew._interp_combo.parentWidget() is not row, "the chooser is still on the status line's row"
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("gradient"))
    assert row.minimumSizeHint().width() == narrow, "the status line's row grew in gradient mode"
    assert ew._interp_row.isVisible() or not ew._interp_row.isHidden()
    assert ew._interp_combo.currentText() == "Kriging"
    assert "length scale" in ew._interp_combo.toolTip()
    assert cfm.SPARSE_INTERPOLATORS["krige"] in ew._lbl_field.text()


def test_the_colorbar_label_fits_the_colorbar_and_the_long_form_is_in_the_tooltip(_app):
    ew = _built(mode="cell")
    fits = len("Mean Intensity in Band A (a.u.)")
    for mode, interp in (("points", None), ("gradient", "krige"), ("gradient", "nearest")):
        if interp:
            ew._interp_combo.setCurrentIndex(ew._interp_combo.findData(interp))
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        got = ew._cbar.getAxis("left").labelText
        assert len(got) <= fits + 2, (mode, interp, got)
        assert "Band A" in got
        assert str(int(_BAND_C)) in ew._cbar_widget.toolTip(), (mode, interp)


def test_changing_the_band_window_does_not_re_resolve_the_point_positions(_app):
    """One arrow-key step on the Band A centre re-resolved 2,100 positions AND re-interpolated:
    525 ms measured in the real app. The positions do not depend on the band window at all."""
    from raman.analysis import point_positions as pp
    ew = _built(mode="gradient")
    calls = []
    real = pp.resolve_point_positions
    try:
        pp.resolve_point_positions = lambda **kw: (calls.append(1), real(**kw))[1]
        ew._sA_c.setValue(1210.0)           # the real spin wiring -> recolor
        ew._sA_c.setValue(1190.0)
        assert calls == [], "the band window re-resolved the positions"
        ew._art["built_from"] = "another-build"     # a NEW art must of course resolve again
        ew._view_memo.clear()
        ew._redraw_bf_fills()
        assert len(calls) == 1
    finally:
        pp.resolve_point_positions = real


def test_a_resegmentation_after_a_RECORDED_export_still_draws_but_says_the_outlines_moved(_app):
    """The real-app failure: every position recorded, the segmentation moved since the export, and the
    note read "positions the export recorded" with no caveat while 66 of 140 points had ended up outside
    their own cell's new mask. The pixels are still where the laser was sent — the cell drawn under them
    is not the cell they were planned in, and the app holds the proof either way."""
    from raman.core.sample_pts_cache import seg_signature
    st = _state()
    st["exported_point_seg"] = seg_signature([dict(c, x=c["x"] + 30.0) for c in _cells()])
    ew = _built(state=st, mode="gradient")
    txt = ew._lbl_field.text()
    assert "positions the export recorded" in txt
    assert "segmentation has changed" in txt, txt
    assert "not the ones they were planned in" in txt
    assert len(_spot_colors(ew)) == sum(len(s) for s in _POINTS.values()), "nothing was drawn"
    # THE CONTROL: the same session stamped with the segmentation it actually has says nothing of it.
    st2 = _state()
    st2["exported_point_seg"] = seg_signature(_cells())
    st2["band_results_token"] = "tok-grad-stamped"
    ok = _built(state=st2, mode="gradient")
    assert "segmentation has changed" not in ok._lbl_field.text()
    assert "positions the export recorded" in ok._lbl_field.text()


# --------------------------------------------------------------------------------------------------
# 12. the second review pass: the CANVAS, the denominator, what "unmapped" means, and one scale rule
# --------------------------------------------------------------------------------------------------
#
# All four are the same kind of defect as the ones above -- the difference between what the code wrote
# and what the operator can read off the screen -- so they are tested the same way: against the
# rendered canvas and against the sentence under the plots, never against the intent.

def _painted(ew, ix, iy, view=None, size=600):
    """``(r, g, b)`` the CANVAS actually shows at image pixel ``(ix, iy)``.

    Read off the widget's own rendering, not off the array handed to ``setImage``: pyqtgraph's
    ``ImageItem`` applies its ``levels`` between the two, so the array is exactly the wrong place to
    look for this family of bugs. ``view`` is the (x0, x1) image-pixel range to show, so the mapping
    from image pixels to device pixels is fixed by the test rather than by an autorange."""
    ew._bf_plot.resize(size, size)
    vb = ew._bf_plot.getViewBox()
    if view is not None:
        vb.setRange(xRange=view, yRange=view, padding=0)
    QApplication.instance().processEvents()
    img = ew._bf_plot.grab().toImage()
    dpr = float(img.devicePixelRatio() or 1.0)
    pt = vb.mapViewToScene(QPointF(float(ix) + 0.5, float(iy) + 0.5))
    px, py = int(round(pt.x() * dpr)), int(round(pt.y() * dpr))
    assert 0 <= px < img.width() and 0 <= py < img.height(), (px, py, img.width(), img.height())
    col = img.pixelColor(px, py)
    return (col.red(), col.green(), col.blue())


def _over_black(rgba):
    """What an RGBA byte quadruple composites to over the black brightfield underneath it."""
    a = float(rgba[3]) / 255.0
    return tuple(int(round(float(rgba[k]) * a)) for k in range(3))


def test_the_grey_footprint_is_painted_the_grey_the_code_asked_for(_app):
    """Measured Points writes only (0, 0, 0, 0) and (120, 120, 120, 55), so an auto-levelled ImageItem
    takes its levels from the array's own byte range -- [0, 120] -- and paints the footprint 4.5x too
    bright at 2.1x the opacity asked for. The colorbar beside it is unchanged, so the picture and the
    scale the operator reads it against disagree."""
    ew = _built(mode="points")
    # The far corner of cell 1's footprint: inside the cell, and far enough from every one of its four
    # measurements that no locator ring or true-size spot is painted over the grey being read.
    _r0, r1, _c0, c1 = _BLOCKS[1]
    wrote = tuple(int(v) for v in ew._ex_cov.image[r1 - 1, c1 - 1])
    assert wrote == (120, 120, 120, 55), wrote
    assert _painted(ew, c1 - 1, r1 - 1, view=(0.0, 40.0)) == _over_black(wrote), \
        "the canvas is not painted the colour the code wrote"


def test_a_well_scoped_gradient_is_painted_the_colour_its_own_value_maps_to(_app):
    """The worst case of the same defect, and the one a multi-well experiment walks into: well A1 holds
    the LOW cell while the slide-wide scale is topped by well B1, so every byte in the drawn window is
    well below 255 and the whole picture is stretched -- brighter, and fully opaque -- away from the
    colorbar it is read against."""
    ew = _built(mode="gradient")
    _choose_well(ew, "A1")
    wrote = tuple(int(v) for v in ew._ex_cov.image[6, 6])
    assert max(wrote) < 255, "the fixture's brightest byte is 255; the test would prove nothing"
    assert _painted(ew, 6, 6, view=(0.0, 16.0)) == _over_black(wrote), \
        "a well-scoped gradient is painted brighter than the value it claims"


def test_every_overlay_draw_pins_its_levels_so_none_can_be_auto_stretched(_app):
    """The static half of the same guard, over every draw site (the three heat paths, the plain green
    fills and the selection outline): an RGBA overlay is ALREADY in display bytes, so its levels are the
    byte range, never whatever the drawn window happens to contain."""
    import inspect
    import re
    src = inspect.getsource(explore_window)
    calls = re.findall(r"self\._ex_(?:sel_)?cov\.setImage\(([^\n]*)\)", src)
    assert len(calls) == 5, f"the overlay draw sites moved: found {len(calls)} -> {calls}"
    for call in calls:
        assert "levels=" in call, f"an overlay is drawn with auto-levels: setImage({call})"


def _flat_hot_state():
    """Cells 1 and 2 keep their four located points; cell 3 has a per-cell mean far above the top of
    the colour scale but NO located point, so it is filled FLAT at that mean -- the fallback case, and
    the only way a pixel outside the interpolated area can sit above the scale."""
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    names = {f"c{c}_p{s}": np.full(64, 1.0 + 0.01 * s) for c, subs in _LEVELS.items() for s in subs}
    sidecar = {f"c{c}_p{s}": xy for c, subs in _POINTS.items() for s, xy in subs.items() if c != 3}
    st = _state()
    st["band_results"] = merge_band_results(["A"], reader=lambda _p: (names, wn),
                                            sample_points=sidecar)
    st["band_results_token"] = "tok-grad-flathot"
    return st


def _flat_hot():
    """The window above, with cell 3's per-cell mean pushed to 1000 -- above the 99th percentile of the
    located points and the means, which is where the top of the colour scale is."""
    ew = _built(state=_flat_hot_state(), mode="gradient")
    n = int(np.asarray(ew._art["wn"]).size)
    ew._art["spectra"] = np.array(
        [np.full(n, 1000.0 if int(c) == 3 else float(np.mean(list(_LEVELS[int(c)].values()))))
         for c in ew._art["ids"]])
    ew._view_memo.clear()
    ew._redraw_bf_fills()
    return ew


def test_the_area_above_the_scale_is_counted_over_the_area_the_percentage_is_of(_app):
    """``over_px`` counted ``field > vmax`` over the WHOLE field -- including a cell filled flat at its
    per-cell mean -- while the denominator counted only the interpolated pixels. On a well where the
    flat cells are the hot ones the note read "33 % of the mapped area lie above the top of the scale"
    where the true figure inside the mapped area was 0 %."""
    ew = _flat_hot()
    vmax = float(ew._heat["vmax"])
    lab = _labels()
    # The fixture really has the shape the defect needs, proved against the interpolator directly: a
    # flat fill above the scale, and nothing interpolated above it.
    pts = {c: (np.array([_POINTS[c][s] for s in sorted(_POINTS[c])], dtype=float),
               np.array([_LEVELS[c][s] for s in sorted(_LEVELS[c])], dtype=float)) for c in (1, 2)}
    means = {c: float(np.mean(list(_LEVELS[c].values()))) for c in (1, 2)}
    means[3] = 1000.0
    field, stats = cfm.render_labelled_field(lab, pts, means_by_cell=means)
    assert (stats["mapped"], stats["fallback"]) == (2, 1), stats
    assert np.nanmax(field[lab == 3]) > vmax, "the flat cell is not above the scale"
    assert not (field[(lab == 1) | (lab == 2)] > vmax).any(), "an interpolated cell overshoots too"
    assert "of the mapped area" not in ew._lbl_field.text(), ew._lbl_field.text()
    # ... and the honest half is still said: the flat fill IS clipped, and it is a cell mean.
    assert "runs 0 to" in ew._lbl_field.text()


def _with_an_unmeasured_cell():
    """The ordinary state of Herb's A5: the segmentation holds a cell the band results never mention,
    because it was never targeted. Cell 4 is in ``labels`` and in ``mosaic_cells``, and in no round."""
    th = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
    st = _state()
    lab = _labels()
    lab[20:26, 20:26] = 4
    st["labels"] = lab
    st["mosaic_cells"] = _cells() + [
        {"id": 4, "x": 22.5, "y": 22.5, "area_px": 36.0,
         "outline": [(22.5 + 3.0 * np.cos(t), 22.5 + 3.0 * np.sin(t)) for t in th]}]
    st["band_results_token"] = "tok-grad-unmeasured"
    return st


def test_a_cell_that_was_never_measured_is_not_reported_as_a_measurement_failure(_app):
    """A cell "could not be coloured at all (no finite value)" is a statement about a MEASUREMENT: its
    Raman came back unusable. A cell that is in the segmentation and in no round was never measured at
    all, and counting it there reported a failure that never happened."""
    ew = _built(state=_with_an_unmeasured_cell(), mode="gradient")
    txt = ew._lbl_field.text()
    assert 4 not in {int(c) for c in ew._art["ids"]}, "the fixture measured cell 4 after all"
    assert int(ew._ex_cov.image[22, 22, 3]) == 0, "an unmeasured cell was coloured"
    assert "could not be coloured at all" not in txt, txt
    assert "no Raman measurement" in txt, txt
    # THE CONTROL: a cell that WAS measured and has nothing finite to show is still counted as such.
    ew2 = _built(state=_with_an_unmeasured_cell(), mode="gradient")
    ew2._art["point_spectra"] = {1: ew2._art["point_spectra"][1]}
    n = int(np.asarray(ew2._art["wn"]).size)
    ew2._art["spectra"] = np.array([np.full(n, float(np.mean(list(_LEVELS[1].values()))))
                                    if int(c) == 1 else np.full(n, np.nan)
                                    for c in ew2._art["ids"]])
    ew2._view_memo.clear()
    ew2._redraw_bf_fills()
    assert "could not be coloured at all" in ew2._lbl_field.text(), ew2._lbl_field.text()


def test_a_cell_left_out_of_the_chosen_wells_scope_is_not_called_unmeasured_either(_app):
    """The other direction of the same false claim: a chosen well's crop box can hold the NEIGHBOURING
    well's cells, which this view does not colour and which were measured perfectly well. Only the cells
    that are in no round at all may be named as carrying no measurement."""
    ew = _built(mode="gradient")
    built = sorted(int(c) for c in ew._art["ids"])
    assert ew._unmeasured_clause({"out_of_scope_ids": built[:1], "out_of_scope": 1}) == "", \
        "a measured cell outside the chosen well's scope was reported as never measured"
    assert "1 cell(s) in view have no Raman measurement" in \
        ew._unmeasured_clause({"out_of_scope_ids": [max(built) + 99], "out_of_scope": 1})


def test_switching_reading_does_not_recolour_a_number_that_did_not_change(_app):
    """One rule for the top of the scale in all three readings. ``_draw_cell_heat`` used the MAXIMUM of
    the per-cell means while the two new modes used the 99th percentile of the points and the means, so
    the same cell, filled flat at the same mean, was painted two different colours depending on which
    reading was chosen -- and the notebook claimed the opposite."""
    ew = _built(mode="cell")
    scales, colours = {}, {}
    r0, _r1, c0, _c1 = _BLOCKS[3]
    for mode in ("cell", "points", "gradient"):
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        scales[mode] = (float(ew._heat["vmin"]), float(ew._heat["vmax"]))
    assert scales["cell"] == scales["points"] == scales["gradient"], scales
    # ... and the pixel proves it: cell 3 is a flat fill at its own mean in BOTH readings.
    for mode in ("cell", "gradient"):
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        colours[mode] = tuple(int(v) for v in ew._ex_cov.image[r0, c0])
    assert colours["cell"] == colours["gradient"], colours
    mean3 = float(np.mean(list(_LEVELS[3].values())))
    assert colours["cell"] == _want_rgba(ew, mean3, *scales["cell"], 190)
    # The colorbar must not go on stating the rule the default reading no longer uses.
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("cell"))
    assert "largest per-cell mean" not in ew._cbar_widget.toolTip()
    assert f"{explore_window.HEAT_VMAX_PERCENTILE:g}th percentile" in ew._cbar_widget.toolTip()


def test_the_default_readings_scale_is_robust_to_one_outlier_cell(_app):
    """Why the shared rule is the right way round to settle the disagreement: a MAXIMUM lets one cell
    decide the colour of every other one. Pinned on the per-cell means alone, which is what the default
    reading draws."""
    ew = _built(mode="cell")
    pool = [v for subs in _LEVELS.values() for v in subs.values()] + \
           [float(np.mean(list(_LEVELS[c].values()))) for c in _LEVELS]
    assert (ew._heat["vmin"], ew._heat["vmax"]) == ew._heat_scale(pool)
    assert float(ew._heat["vmax"]) != max(float(np.mean(list(_LEVELS[c].values()))) for c in _LEVELS), \
        "the default reading still tops its scale at the largest per-cell mean"
    # ... and that rule really is the robust one, at the size a real well has.
    means = list(np.linspace(100.0, 900.0, 300))        # a real well's worth of per-cell means
    plain = ew._heat_scale(means)
    hot = ew._heat_scale(means + [9000.0])
    assert plain[0] == hot[0] == 0.0, "vmin left the ground"
    assert hot[1] < 1.1 * plain[1], "one outlier cell still sets the colour of every other one"
    assert hot[1] >= 0.9 * plain[1]


# --------------------------------------------------------------------------------------------------
# 13. every fraction in the note is counted over the population the sentence names -- coverage too
# --------------------------------------------------------------------------------------------------

def test_the_coverage_clause_counts_over_the_area_it_names(_app):
    """The same defect shape as the overshoot clause in the sentence right after it. `_coverage_clause`
    divides the spots of the INTERPOLATED cells (``point_counts`` is appended only in
    `render_labelled_field`'s mapped branch) by the INTERPOLATED area (``mapped_px``) -- and called the
    result a fraction "of the coloured area", which also holds every cell filled flat at its own mean.
    On the recheck's 60-cell well (3 interpolated, 57 flat) that sentence printed 2.4 % where the same
    fraction over the whole coloured area is 0.78 %: three times too measured-looking."""
    ew = _built(mode="gradient")
    txt = ew._lbl_field.text()
    spot = ew._laser_spot_px()
    counted = 8 * (np.pi / 4.0) * spot ** 2 / (2 * 36) * 100.0    # 2 interpolated cells of 36 px, 4 pts
    coloured = 10 * (np.pi / 4.0) * spot ** 2 / (3 * 36) * 100.0  # ... every coloured cell, cell 3 too
    assert f"{counted:.2g}" != f"{coloured:.2g}", \
        "on this fixture the two populations print the same number; the test would prove nothing"
    assert f"{counted:.2g}" in txt, txt                           # the arithmetic itself is unchanged
    assert "of the coloured area" not in txt, \
        "the fraction is counted over the interpolated cells and named after every coloured pixel"
    assert "interpolated area" in txt, txt
    assert "flat" in txt, "the note does not say which cells are left out of that fraction"


# --------------------------------------------------------------------------------------------------
# 14. the default reading clips now too, and says so
# --------------------------------------------------------------------------------------------------

_MANY = 60          # cells; enough that the 99th percentile of the pool falls BELOW the largest mean


def _many_cell_state():
    """``_MANY`` cells of two points each on one small frame, their values ramping between cells.

    The point of the size: the top of the shared scale is the 99th percentile of a pool of
    ``_MANY * 3`` values, and only with a pool this big does that percentile fall BELOW the largest
    per-cell mean -- which is the state the default reading could never reach before this branch (a
    maximum is never exceeded) and can now. Measured on the recheck's own 60-cell geometry: top of the
    scale 124.0 against per-cell means running to 124.25."""
    from raman.core.app_state import AppState
    from raman.session.pointlist_results import merge_band_results
    th = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
    lab = np.zeros((60, 100), dtype=np.int32)
    cells, names, sidecar = {}, {}, {}
    wn = np.linspace(600.0, 1800.0, 64)
    for i in range(_MANY):
        cid = i + 1
        r0, c0 = 10 * (i // 10) + 1, 10 * (i % 10) + 1
        lab[r0:r0 + 4, c0:c0 + 4] = cid
        cells[cid] = {"id": cid, "x": c0 + 1.5, "y": r0 + 1.5, "area_px": 16.0,
                      "outline": [(c0 + 1.5 + 2.0 * np.cos(t), r0 + 1.5 + 2.0 * np.sin(t)) for t in th]}
        for k in (0, 1):
            sidecar[f"c{cid}_p{k}"] = (float(c0 + 1 + k), float(r0 + 1))
            names[f"c{cid}_p{k}"] = np.full(64, 1.0 + 0.01 * k)
    st = AppState()
    st["bf_img"] = np.zeros(lab.shape, dtype=np.float32)
    st["labels"] = lab
    st["um_per_px"] = 0.93
    st["mosaic_cells"] = list(cells.values())
    st["band_results"] = merge_band_results(["A"], reader=lambda _p: (names, wn),
                                            sample_points=sidecar)
    st["band_results_token"] = "tok-grad-many"
    st["subtract_background"] = False
    return st


def _many_level(cid, k):
    """A between-cell ramp, two points per cell: the hottest cell's own mean ends up above the 99th
    percentile of the pool, while no single point is far enough out to be called an outlier."""
    return 10.0 + 2.0 * float(cid) + 0.5 * float(k)


def _many_probe(ew):
    """The ramp above installed on the built art, the way `_probe_art` installs the fixture's own
    probe levels and for the same reason: the real preprocessor L2-normalises."""
    n = int(np.asarray(ew._art["wn"]).size)
    ew._art["point_spectra"] = {int(c): {k: np.full(n, _many_level(int(c), k)) for k in (0, 1)}
                                for c in ew._art["ids"]}
    ew._art["spectra"] = np.array([np.full(n, float(np.mean([_many_level(int(c), k) for k in (0, 1)])))
                                   for c in ew._art["ids"]])
    ew._view_memo.clear()
    return ew


def _many(mode="cell"):
    return _built(state=_many_cell_state(), mode=mode, probe=_many_probe)


def test_the_default_reading_says_when_a_cell_is_drawn_at_the_top_of_the_scale(_app):
    """Routing One Colour per Cell through the shared percentile scale was right, but it introduced
    CLIPPING into a reading that could not clip before -- a maximum is never exceeded -- and that
    reading had no standing note at all: `_clear_heat_points` blanks `_lbl_field` on every cell-mode
    draw. So a cell was painted the top colour, indistinguishable from a cell exactly AT the top, with
    nothing on screen to say a number had been flattened."""
    ew = _many(mode="cell")
    vmax = float(ew._heat["vmax"])
    means = ew._band_means_by_id()
    hot = sorted(c for c, v in means.items() if v >= vmax)
    assert hot, f"the fixture does not clip (vmax {vmax}, max mean {max(means.values())})"
    txt = ew._lbl_field.text()
    assert txt, "the default reading says nothing about what it clipped"
    assert not ew._lbl_field.isHidden(), "the note was written but never shown"
    assert f"{len(hot)} of the {len(means)}" in txt, txt
    assert "top of the colour scale" in txt and "top colour" in txt, txt
    assert f"{vmax:.3g}" in txt, txt
    # The tooltip of this label is the per-point position-accuracy note; the default reading draws no
    # points, so it must not be left explaining the accuracy of measurements this picture does not show.
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("gradient"))
    assert ew._lbl_field.toolTip(), "control: a per-point reading does carry the accuracy tooltip"
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("cell"))
    assert ew._lbl_field.toolTip() == "", "a stale per-point accuracy tooltip survived into cell mode"
    # ... and the cell really is painted the top colour, not merely counted.
    top = _want_rgba(ew, vmax, *ew._heat_scale([vmax]), 190)
    r0, c0 = 10 * ((hot[0] - 1) // 10) + 1, 10 * ((hot[0] - 1) % 10) + 1
    assert tuple(int(v) for v in ew._ex_cov.image[r0, c0]) == top, "the clipped cell is not at the top"


def test_the_default_reading_stays_silent_when_it_clips_nothing(_app):
    """THE CONTROL. The note is a statement about this picture, so a view with no cell at the top of
    the scale must not carry it -- and the default reading's label stays blank, as it always was."""
    ew = _built(mode="cell")
    means = ew._band_means_by_id()
    assert max(means.values()) < float(ew._heat["vmax"]), "the control fixture clips after all"
    assert ew._lbl_field.text() == "" and ew._lbl_field.isHidden()
    # ... and it is not a dead branch: the same window, switched to a clipping build, does speak.
    assert _many(mode="cell")._lbl_field.text() != ""


def test_the_clipping_line_does_not_claim_the_top_is_below_the_largest_cell(_app):
    """The tail of the clipping sentence is conditional (review, 2026-09-23).

    On a build whose percentile does NOT cut below the largest per-cell mean, the top of the scale IS
    that mean: the only cell "at or above" it is the cell that set it, so the words "which is not the
    largest per-cell mean" would be false in exactly the state this line exists to explain."""
    ew = _built(mode="cell")
    means = ew._band_means_by_id()
    assert means, "control: the build has per-cell means"
    top = max(float(v) for v in means.values())
    maxL = max(int(c) for c in means)
    ew._heat["vmax"] = top                       # the percentile did not cut below the largest mean
    said = ew._clipped_cells_clause(maxL)
    assert said, "control: a cell at the top means the line is written at all"
    assert "which is not the largest per-cell mean" not in said, said
    assert "equals the largest per-cell mean" in said, said
    ew._heat["vmax"] = top * 0.5                 # now the top really is below the largest mean
    below = ew._clipped_cells_clause(maxL)
    assert "which is not the largest per-cell mean" in below, below
