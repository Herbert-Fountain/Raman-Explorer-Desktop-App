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


def _built(state=None, mode=None, interp=None):
    ew = explore_window.ExploreWindow(
        cfg={}, viewer=None, cluster_palette=[(10, 20, 30, 255), (40, 50, 60, 255)],
        explore_ops={}, precompute_embeddings=lambda *a, **k: None,
        targeting_bridge=_Bridge(_state() if state is None else state), targeting_shared={})
    ew.open()
    ew._build_from_band_results(sync=True)
    _probe_art(ew)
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
    """``{(x, y): (r, g, b, a)}`` read off the RENDERED locator scatter."""
    xs, ys = ew._ex_pts.getData()
    out = {}
    for i, (x, y) in enumerate(zip(np.asarray(xs), np.asarray(ys))):
        out[(float(x), float(y))] = tuple(ew._ex_pts.data["brush"][i].color().getRgb())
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


def test_one_colour_per_cell_renders_exactly_what_it_rendered_before(_app):
    """THE CONTROL for every mode below: the default mode's rendered LUT, its colour scale and its
    colorbar label must be bit-for-bit what they were, and no measured-point spot may appear."""
    ew = _built(mode="cell")
    img = ew._ex_cov.image
    assert img.shape == (40, 40, 4)
    means = {c: float(np.mean(list(_LEVELS[c].values()))) for c in _LEVELS}
    assert (ew._heat["vmin"], ew._heat["vmax"]) == (0.0, max(means.values()))
    for cid, (r0, _r1, c0, _c1) in _BLOCKS.items():
        assert tuple(img[r0, c0]) == _want_rgba(ew, means[cid], 0.0, max(means.values()), 190)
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
    ew = _built(mode="cell")
    assert (ew._heat["vmin"], ew._heat["vmax"]) == (0.0, max(means))
    for mode in ("points", "gradient"):
        ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData(mode))
        # vmin stays grounded at 0; vmax covers the per-POINT values, which reach higher than any
        # per-cell mean — keeping the per-cell vmax would clip the brightest measurements.
        assert (ew._heat["vmin"], ew._heat["vmax"]) == (0.0, max(all_points + means)), mode
        assert ew._heat["vmax"] > max(means), mode
        assert ew._cbar.getAxis("left").labelText != "Mean Intensity in Band A (a.u.)", mode
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("points"))
    assert "measured point" in ew._cbar.getAxis("left").labelText
    ew._heat_mode_combo.setCurrentIndex(ew._heat_mode_combo.findData("gradient"))
    assert "interpolated between measured points" in ew._cbar.getAxis("left").labelText
    ew._interp_combo.setCurrentIndex(ew._interp_combo.findData("nearest"))
    assert "nearest measured point" in ew._cbar.getAxis("left").labelText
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
