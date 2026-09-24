"""The Cell Spectra Figure's model: the baseline is flat AND it did not eat the bands.

The figure this module serves exists to show how one cell's spectrum changes from point to point, so
every guard here is about a way that story can be silently destroyed rather than about a crash:

* a baseline that leaves a curved background behind (the prototype's chord: +54 counts of climb, half a
  stacking step and larger than the weakest real trace in the figure),
* a baseline that buys flatness by removing half the band it is under (asPLS at λ = 1e4: −42 to −53 %
  of the C-H height, and the across-trace amplitude ratio inflated from 4.67 to 26.3),
* L2 normalisation, which rescales each trace by its own norm and so erases most of what the figure
  measures,
* wiring the operator's display crop into the baseline's analysis window, worth up to 61 % of the
  plotted amplitude,
* drawing points whose positions were replayed with a points-per-cell nobody recorded, which on this
  project's own bundle misplaces most cells by up to 176 px — outside the cell,
* and a distance axis in micrometres the session cannot actually justify.

The spectra here are SYNTHETIC on purpose: the numbers in the module's docstring were measured on the
real A5 bundle, which is not in the repository, so these tests build a background with the same three
parts (pedestal, broad coverslip hump, slow curve) and assert the RELATIONSHIPS that were measured.
"""
import json

import numpy as np
import pytest

from raman.analysis import cell_spectra_figure as csf

WN = np.linspace(200.0, 3500.0, 1024)

#: (centre, width, per-trace amplitude scale) of the bands the synthetic cell carries. The amplitudes
#: are scaled per trace by a factor that spans ~7x, which is the across-trace C-H ratio measured on the
#: real cells (7.22 / 7.05 / 5.18) — the quantity the figure is for.
_BANDS = ((2934.0, 18.0, 1.0), (2850.0, 14.0, 0.55), (1655.0, 22.0, 0.35),
          (1450.0, 20.0, 0.30), (1300.0, 18.0, 0.18), (1097.0, 12.0, 0.45), (569.0, 14.0, 0.30))


def _gauss(centre, width, height):
    return height * np.exp(-0.5 * ((WN - centre) / width) ** 2)


def _background():
    """The three parts of the real background: a flat pedestal, a broad coverslip hump at the low end,
    and a slow curved rise toward the C-H end. A straight chord through the ends of the window cannot
    follow the last two, which is the whole defect."""
    pedestal = np.full_like(WN, 690.0)
    hump = _gauss(430.0, 130.0, 130.0)
    curve = 70.0 * ((WN - 370.0) / 2730.0) ** 2
    return pedestal + hump + curve


def synthetic_cell(n_points=10, seed=3):
    """``(wavenumbers, spectra)`` for one cell: the same background under every trace, with band
    amplitudes spanning ~7x from the first trace to the last."""
    rng = np.random.default_rng(seed)
    base = _background()
    amps = np.linspace(1.0, 7.0, n_points)
    rows = []
    for a in amps:
        y = base.copy()
        for centre, width, scale in _BANDS:
            y = y + _gauss(centre, width, 40.0 * scale * a)
        rows.append(y + rng.normal(0.0, 1.2, WN.size))
    return WN.copy(), np.array(rows)


def _chord(wn, X, window):
    """The prototype's ``straight_baseline``: one straight chord through the mean of the first and last
    3 % of the PLOTTED window, subtracted. Reproduced here as the thing the default has to beat."""
    m = (wn >= window[0]) & (wn <= window[1])
    x, Y = wn[m], np.atleast_2d(X)[:, m]
    e = max(3, int(0.03 * x.size))
    x0, x1 = x[:e].mean(), x[-e:].mean()
    out = []
    for row in Y:
        y0, y1 = row[:e].mean(), row[-e:].mean()
        out.append(row - (y0 + (x - x0) * ((y1 - y0) / (x1 - x0))))
    return x, np.array(out)


def _cell_geometry(n_points=10):
    """An elongated mask with ``n_points`` measured spots strung along its long axis.

    The mask is a 61 x 21 ellipse rotated ~26° so the long axis is neither a row nor a column — an axis
    that happens to be axis-aligned would let a broken projection pass.
    """
    H, W = 90, 90
    yy, xx = np.mgrid[0:H, 0:W]
    cy, cx = 45.0, 45.0
    t = np.deg2rad(26.0)
    u = (xx - cx) * np.cos(t) + (yy - cy) * np.sin(t)
    v = -(xx - cx) * np.sin(t) + (yy - cy) * np.cos(t)
    mask = (u / 30.0) ** 2 + (v / 10.0) ** 2 <= 1.0
    s = np.linspace(-26.0, 26.0, n_points)
    pts = {i: (cx + si * np.cos(t), cy + si * np.sin(t)) for i, si in enumerate(s)}
    return mask, pts


def _assemble(settings=None, n_points=10):
    wn, X = synthetic_cell(n_points)
    mask, pts = _cell_geometry(n_points)
    return csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(n_points)),
                        settings=settings, positions=pts, mask=mask, cell_id=790, well="A5")


# --------------------------------------------------------------------------------------------------
# The baseline
# --------------------------------------------------------------------------------------------------
def test_the_default_baseline_flattens_a_curved_background():
    """Both halves of the acceptance criterion, in one test, because flatness alone is satisfiable by a
    baseline that removes the bands.

    Half one: the prototype's chord leaves tens of counts of climb between two band-free windows and the
    default leaves ~none. Half two: the across-trace C-H amplitude ratio — what the figure is FOR — is
    unchanged to within a few percent of the raw, baseline-independent estimate.
    """
    wn, X = synthetic_cell()
    x_chord, Y_chord = _chord(wn, X, (400.0, 3100.0))
    chord_flat = csf.flatness_of(x_chord, Y_chord, raw_wn=x_chord, raw=X[:, (wn >= 400) & (wn <= 3100)])
    assert abs(chord_flat.climb) > 40.0, (
        f"the chord fixture must reproduce the measured defect; climb is {chord_flat.climb:.1f} counts")

    got = _assemble()
    assert abs(got.flatness.climb) < 2.0, (
        f"the default baseline left {got.flatness.climb:.2f} counts of climb between "
        f"{csf.CLIMB_WINDOWS[0]} and {csf.CLIMB_WINDOWS[1]}")
    assert got.flatness.worst_silent_span < 5.0, (
        f"the worst trace is not flat across {csf.SILENT_WINDOW}: "
        f"{got.flatness.worst_silent_span:.2f} counts")
    # The CONTROL for half two, run before the comparison: the estimator must actually see the ~7x
    # spread the fixture built. Without it a `band_height` that returned a constant would make the
    # ratio comparison pass by measuring nothing on both sides — the failure mode this project has
    # been bitten by before (a guard that checks a binding, not a value).
    assert got.flatness.raw_ch_ratio is not None and got.flatness.ch_ratio is not None
    assert got.flatness.raw_ch_ratio > 3.0, (
        f"the raw across-trace C-H ratio reads {got.flatness.raw_ch_ratio:.2f} on a fixture built with "
        "a 7x spread, so the estimator is not measuring the amplitude story the next assert compares")
    assert abs(got.flatness.ratio_change_pct) < csf.RATIO_CHANGE_TOL_PCT, (
        f"the default baseline moved the across-trace C-H amplitude ratio from "
        f"{got.flatness.raw_ch_ratio:.2f} to {got.flatness.ch_ratio:.2f} "
        f"({got.flatness.ratio_change_pct:+.1f} %) — the figure's own subject")


def test_a_flat_baseline_that_eats_the_band_fails_the_ratio_half_of_the_guard():
    """The ratio half of the guard above is not decoration: asPLS at λ = 1e4 passes the flatness half
    and fails the ratio half, which is exactly why :func:`sanitize` floors it at 1e6.

    Built by hand rather than through :func:`~raman.analysis.cell_spectra_figure.build_preprocessor`,
    because the settings model REFUSES to produce this configuration.
    """
    from raman.imaging.preprocess import RamanPreprocessor
    wn, X = synthetic_cell()
    pre = RamanPreprocessor(crop_enabled=True, crop_range=csf.ANALYSIS_WINDOW,
                            baseline_method="aspls", baseline_lam=1e4, normalize_enabled=False)
    Y = pre.fit_transform(X, wn)
    keep = (wn >= csf.ANALYSIS_WINDOW[0]) & (wn <= csf.ANALYSIS_WINDOW[1])
    flat = csf.flatness_of(pre.wavenumbers_, Y, raw_wn=wn[keep], raw=X[:, keep])
    assert abs(flat.climb) < 2.0, "asPLS at 1e4 is supposed to be flat — that is the trap"
    assert abs(flat.ratio_change_pct) > csf.RATIO_CHANGE_TOL_PCT, (
        "asPLS at 1e4 is supposed to distort the across-trace amplitude ratio past the threshold the "
        f"guard uses; it moved it by {flat.ratio_change_pct:+.1f} % against a tolerance of "
        f"{csf.RATIO_CHANGE_TOL_PCT} %, so the ratio half of the guard would not catch it")
    # This synthetic background is gentler than the real one, so the distortion here (~8 %) is milder
    # than the 4.67 -> 26.3 measured on the real cell 737. What the test pins is that the guard's own
    # threshold separates the two regimes, not the magnitude of a synthetic number.


def test_the_default_does_not_normalise():
    """L2 must never be reachable: it cuts the measured amplitude ratio from 7.22 to 4.68 and a third of
    the along-axis slope, and the figure's whole subject is that amplitude."""
    params = csf.build_preprocessor(csf.default_settings()).get_params()
    assert params["normalize_enabled"] is False
    assert params["baseline_method"] == "arpls"
    assert params["baseline_lam"] == 1e6
    assert tuple(params["crop_range"]) == csf.ANALYSIS_WINDOW
    assert _assemble().preprocess_params["normalize_enabled"] is False
    # Even the explicitly-labelled per-trace mode is a C-H division, never the preprocessor's L2.
    scaled = _assemble({"scale_traces_to_ch": True})
    assert scaled.preprocess_params["normalize_enabled"] is False
    assert scaled.normalised is True
    assert any("SHAPES" in line for line in scaled.caption_lines())


def test_every_trace_gets_the_same_parameters(monkeypatch):
    """ONE preprocessor, ONE ``fit_transform`` over the whole block — structurally, not by assertion.

    Counted rather than compared: if the traces were processed row by row, nothing in the output would
    look different until a parameter drifted, and then it would be a figure whose traces are not
    comparable while still looking like one.
    """
    from raman.imaging import preprocess as _pp
    seen = {"built": 0, "fits": []}
    real = _pp.RamanPreprocessor

    class Counting(real):
        def __init__(self, **kw):
            seen["built"] += 1
            super().__init__(**kw)

        def fit_transform(self, X, wavenumbers):
            seen["fits"].append(int(np.atleast_2d(X).shape[0]))
            return super().fit_transform(X, wavenumbers)

    monkeypatch.setattr(_pp, "RamanPreprocessor", Counting)
    got = _assemble(n_points=6)
    assert got.n_traces == 6
    assert seen["built"] == 1, f"{seen['built']} preprocessors were built for one figure"
    assert seen["fits"] == [6], (
        f"the block was fitted in {len(seen['fits'])} call(s) of {seen['fits']} row(s); one figure is "
        "one fit_transform over all the traces, which is what makes the parameters identical")


def test_display_crop_does_not_change_the_baseline():
    """The operator's crop is an axis range; the baseline's window is fixed.

    Bit-identical, not merely close: refitting arPLS inside a narrow window moves the baseline by up to
    53.96 counts on the real cell 790 — 61.4 % of the plotted amplitude — and the 1450 band height by
    −11.42 counts. Anything less than equality here means the crop reached ``crop_range``.
    """
    full = _assemble({"display_from": 370.0, "display_to": 3100.0})
    narrow = _assemble({"display_from": 1200.0, "display_to": 1800.0})
    m = (full.wavenumbers >= 1200.0) & (full.wavenumbers <= 1800.0)
    assert np.array_equal(narrow.wavenumbers, full.wavenumbers[m])
    assert np.array_equal(narrow.traces, full.traces[:, m]), (
        "the narrow-crop traces are not the full-window traces restricted to those channels, so the "
        "display crop is being fitted on")
    assert tuple(narrow.preprocess_params["crop_range"]) == csf.ANALYSIS_WINDOW


def test_the_stiffness_floor_rejects_a_band_eating_lambda():
    """1e4 is unreachable for every method and 1e5 additionally unreachable for asPLS."""
    assert csf.STIFFNESS_EXPONENTS == (5, 7)
    for asked in (1, 3, 4):
        assert csf.sanitize({"baseline_lam_exponent": asked})["baseline_lam_exponent"] == 5
    assert csf.sanitize({"baseline_lam_exponent": 99})["baseline_lam_exponent"] == 7
    aspls = csf.sanitize({"baseline_method": "aspls", "baseline_lam_exponent": 4})
    assert aspls["baseline_lam_exponent"] == csf.ASPLS_MIN_EXPONENT == 6, (
        "asPLS reached a λ where it removes 42–53 % of the C-H band")
    assert csf.baseline_lam({"baseline_method": "aspls", "baseline_lam_exponent": 5}) == 1e6
    # And the floor survives the JSON a session restores through, not only the spin box.
    assert csf.from_json(json.dumps({"baseline_method": "aspls",
                                     "baseline_lam_exponent": 4}))["baseline_lam_exponent"] == 6


# --------------------------------------------------------------------------------------------------
# Ordering
# --------------------------------------------------------------------------------------------------
def test_long_axis_order_is_signed_and_stable(monkeypatch):
    """Trace 1 is the minimum projection, and the eigenvector's sign does not renumber the figure.

    An eigen/SVD routine may return either ``v`` or ``−v`` for the same axis. If the ordering inherited
    that sign, re-running the same figure could reverse the numbering of every spot on the image and
    every "N µm" label beside the traces, with nothing on the page saying which run one is looking at.
    """
    mask, pts = _cell_geometry(8)
    points = np.array([pts[i] for i in range(8)])
    got = csf.order_points(mask, points, um_per_px=None, mode=csf.ORDER_LONG_AXIS)
    assert got.order == tuple(range(8)) or got.order == tuple(reversed(range(8)))
    assert got.distance[0] == pytest.approx(0.0), "trace 1 must sit at the minimum projection"
    assert np.all(np.diff(got.distance) > 0), "the distance coordinate must increase with the stack"
    assert got.units == "pixels" and got.axis is not None

    from raman.imaging import cell_sampling as _cs
    real = _cs._elongation_and_axis
    monkeypatch.setattr(_cs, "_elongation_and_axis",
                        lambda coords: (lambda t: (t[0], -np.asarray(t[1])))(real(coords)))
    flipped = csf.order_points(mask, points, um_per_px=None, mode=csf.ORDER_LONG_AXIS)
    assert flipped.order == got.order, "flipping the eigenvector's sign renumbered the traces"
    assert np.allclose(flipped.distance, got.distance)
    assert np.allclose(csf.canonical_axis((0.31, -0.95)), csf.canonical_axis((-0.31, 0.95)))


def test_radial_order_option():
    """The alternative coordinate, and the label that says which coordinate a slope would be in."""
    mask, _pts = _cell_geometry()
    centre = (45.0, 45.0)
    points = np.array([(45.0, 45.0 + r) for r in (12.0, 3.0, 20.0, 7.0)])
    got = csf.order_points(mask, points, um_per_px=2.0, mode=csf.ORDER_RADIAL, centroid=centre)
    assert got.order == (1, 3, 0, 2)
    assert got.units == "µm"
    assert got.distance == pytest.approx([6.0, 14.0, 24.0, 40.0])
    assert "centroid" in got.words and "%/µm" in got.words
    assert got.axis is None
    # Without a scale the coordinate stays in pixels rather than becoming fabricated micrometres.
    assert csf.order_points(mask, points, um_per_px=None, mode=csf.ORDER_RADIAL,
                            centroid=centre).units == "pixels"
    with pytest.raises(ValueError):
        csf.order_points(mask, points, mode="whatever")


def test_offsets_are_a_multiple_of_the_pooled_span():
    """The stack step is a fraction of the pooled 1–99 percentile span of the PLOTTED traces.

    A raw count would stop making sense the moment the baseline or the crop changed; 0.62 of the pooled
    span reproduces the prototype (span 328.7 counts → step 203.8) and 0.00 overlays the traces.
    """
    got = _assemble({"trace_spacing": 0.62})
    lo, hi = np.percentile(got.traces.reshape(-1), [1.0, 99.0])
    assert got.span == pytest.approx(hi - lo)
    assert got.step == pytest.approx(0.62 * got.span)
    assert got.offsets == pytest.approx(np.arange(got.n_traces) * got.step)
    flat = _assemble({"trace_spacing": 0.0})
    assert flat.step == 0.0 and np.all(flat.offsets == 0.0)
    # The span follows the crop, so the spacing control keeps its meaning after a crop.
    cropped = _assemble({"display_from": 1900.0, "display_to": 2200.0, "trace_spacing": 0.62})
    assert cropped.span < got.span


# --------------------------------------------------------------------------------------------------
# Positions and the scale
# --------------------------------------------------------------------------------------------------
def test_positions_refuse_an_unrecorded_point_count():
    """A replay with a points-per-cell nobody recorded is refused, not caveated.

    On the real A5 bundle that replay put 194 of 302 cells more than 1 px from the exported point list,
    up to 176 px — 267 µm, outside the cell the point is labelled with — while the manifest's recorded
    count put all 2116 points within 0.0000 px. There is no honest way to draw a dot that might be in
    another cell.
    """
    wn, X = synthetic_cell(4)
    mask, pts = _cell_geometry(4)
    kw = dict(wavenumbers=wn, spectra=X, sub_indices=[0, 1, 2, 3], positions=pts, mask=mask)
    for source in csf.REFUSED_POSITION_SOURCES:
        with pytest.raises(csf.CellFigureRefusal, match="never recorded"):
            csf.assemble(position_source=source, **kw)
    with pytest.raises(csf.CellFigureRefusal, match="does not know how to vouch"):
        csf.assemble(position_source="something_new", **kw)
    for source in csf.ACCEPTED_POSITION_SOURCES:
        assert csf.assemble(position_source=source, **kw).n_traces == 4
    # A point with no position at all is refused too, by sub-index.
    with pytest.raises(csf.CellFigureRefusal, match="no recorded position"):
        csf.assemble(position_source="recorded", wavenumbers=wn, spectra=X, sub_indices=[0, 1, 2, 3],
                     positions={0: pts[0], 2: pts[2], 3: pts[3]}, mask=mask)


def test_scale_falls_back_to_pixels_without_a_landmark_fit():
    """Micrometres only when the scale in force is a landmark fit, or agrees with one.

    The third case is the live one on the A5 bundle: ``measurement_scale`` returns 0.754884 µm/px from
    the objective pick while the manifest's own 20 landmarks refit to 1.5181909 — a factor of 2.011 on
    every distance and 4.045 on every area. The figure says pixels and prints both numbers rather than
    labelling an axis in micrometres that are wrong by a factor of two.
    """
    from raman.imaging import image_scale

    nothing = csf.figure_scale({})
    assert nothing.um_per_px is None and nothing.in_micrometres is False
    assert nothing.units == "pixels" and "pixels" in nothing.warning

    fit = csf.figure_scale({"um_per_px": 1.5181909})
    assert fit.in_micrometres is True and fit.source == image_scale.SCALE_SOURCE_FIT
    assert fit.warning == "" and fit.units == "µm"

    a5 = csf.figure_scale({"image_um_per_px": 0.754884,
                           "image_um_per_px_source": image_scale.SCALE_SOURCE_OBJECTIVE},
                          refit_um_per_px=1.5181909)
    assert a5.in_micrometres is False, "a scale 2.011x from this capture's own landmarks claimed µm"
    assert a5.units == "pixels"
    assert "0.754884" in a5.warning and "1.51819" in a5.warning and "PIXELS" in a5.warning

    agrees = csf.figure_scale({"image_um_per_px": 1.52, "image_um_per_px_source": "image_metadata"},
                              refit_um_per_px=1.5181909)
    assert agrees.in_micrometres is True

    # And the refusal reaches the figure: no scale in force means a pixel distance axis, said out loud.
    got = _assemble()
    assert got.order.units == "pixels" and "pixels" in got.distance_label
    assert any("pixels" in n for n in got.notes)


# --------------------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------------------
def test_settings_sanitize_clamps():
    """Numbers clamped, choices checked, colours validated, unknown keys dropped — and the three
    cross-field rules a per-field clamp cannot express."""
    d = csf.default_settings()
    assert csf.sanitize(None) == d
    assert csf.sanitize({}) == d
    assert "nonsense" not in csf.sanitize({"nonsense": 1})

    got = csf.sanitize({"trace_linewidth": 500.0, "outline_thickness": -3.0, "fl_opacity": 900,
                        "dpi": 9, "spot_marker_pt": "not a number", "trace_colormap": "jet",
                        "outline_color": "fuchsia", "circle_means": "vibes",
                        "scale_bar_um": float("nan")})
    assert got["trace_linewidth"] == 10.0 and got["outline_thickness"] == 0.1
    assert got["fl_opacity"] == 100 and got["dpi"] == 72
    assert got["spot_marker_pt"] == d["spot_marker_pt"] and got["trace_colormap"] == "viridis"
    assert got["outline_color"] == csf.DEFAULT_OUTLINE_COLOR
    assert got["circle_means"] == csf.CIRCLE_FIT_ACCURACY
    assert got["scale_bar_um"] == d["scale_bar_um"], "a NaN must not reach the scale bar"
    assert csf.sanitize({"outline_color": "#abcdef"})["outline_color"] == "#ABCDEF"
    assert csf.sanitize({"outline_color": (255, 176, 0)})["outline_color"] == "#FFB000"

    # An even Savitzky-Golay window RAISES inside the preprocessor, and an order at or above the window
    # raises too, so both are resolved here rather than at draw time.
    assert csf.sanitize({"sg_window": 12})["sg_window"] == 11
    tight = csf.sanitize({"sg_window": 5, "sg_polyorder": 5})
    assert tight["sg_polyorder"] == 3
    csf.build_preprocessor(tight)            # would raise if the rule had not been applied

    # A reversed or degenerate display range would give matplotlib an inverted or empty axis.
    swapped = csf.sanitize({"display_from": 2000.0, "display_to": 900.0})
    assert (swapped["display_from"], swapped["display_to"]) == (900.0, 2000.0)
    degenerate = csf.sanitize({"display_from": 1500.0, "display_to": 1500.0})
    assert degenerate["display_to"] - degenerate["display_from"] >= csf.MIN_DISPLAY_SPAN

    assert csf.figure_height_in({}, 10) == pytest.approx(max(7.0, 0.62 * 10 + 3.2))
    assert csf.figure_height_in({"figure_height_in": 9.25}, 10) == 9.25


def test_annotation_lines_round_trip():
    """The seeded marks, an edited one, a removed one, and a JSON round trip that keeps all of it."""
    lines = csf.default_annotation_lines()
    assert [ln["wavenumber"] for ln in lines] == [2934, 2850, 1655, 1450, 1300, 1097, 569]
    kinds = {ln["wavenumber"]: ln["kind"] for ln in lines}
    assert kinds[1097] == kinds[569] == csf.ANNOTATION_SUBSTRATE
    assert kinds[2934] == csf.ANNOTATION_CELL
    # Cell and substrate marks are visually distinguished, as the prototype distinguished them.
    cell = [ln for ln in lines if ln["kind"] == csf.ANNOTATION_CELL]
    glass = [ln for ln in lines if ln["kind"] == csf.ANNOTATION_SUBSTRATE]
    assert {ln["color"] for ln in cell} != {ln["color"] for ln in glass}
    assert {ln["style"] for ln in cell} != {ln["style"] for ln in glass}

    edited = [dict(lines[0], label="C-H stretch (protein + lipid)", color="#00ff00", opacity=85,
                   thickness=2.5, style="dashed", font_pt=14, show_label=False),
              dict(lines[5])]
    back = csf.from_json(csf.to_json({"annotation_lines": edited}))["annotation_lines"]
    assert len(back) == 2
    assert back[0]["label"] == "C-H stretch (protein + lipid)"
    assert back[0]["color"] == "#00FF00" and back[0]["opacity"] == 85
    assert back[0]["thickness"] == 2.5 and back[0]["style"] == "dashed"
    assert back[0]["font_pt"] == 14 and back[0]["show_label"] is False
    assert back[1]["wavenumber"] == 1097.0

    # An empty list is "the operator removed every mark", not "seed the defaults".
    assert csf.sanitize({"annotation_lines": []})["annotation_lines"] == []
    # A missing key IS "the defaults", and a mark off the analysis window is dropped rather than drawn
    # outside the data it annotates.
    assert csf.sanitize({})["annotation_lines"] == lines
    kept = csf.sanitize({"annotation_lines": [{"wavenumber": 40.0, "label": "off axis"},
                                              {"wavenumber": 1004.0, "label": "Phe"}]})
    assert [(ln["wavenumber"], ln["label"]) for ln in kept["annotation_lines"]] == [(1004.0, "Phe")]
    assert set(kept["annotation_lines"][0]) == set(lines[0]), "a partial record must gain every field"


def test_the_provenance_and_the_caption_say_what_the_figure_no_longer_shows():
    """Nothing in this app writes provenance into an exported figure today; a paper figure needs it.

    And the caption has to carry the two ways a background-removed figure can be over-read: zero is not
    detector dark, and the baseline absorbed broad substrate/fluorescence structure.
    """
    got = _assemble()
    rows = dict(got.provenance_rows())
    assert rows["well"] == "A5" and rows["cell_id"] == "790"
    assert rows["analysis_window_cm-1"] == "370-3100"
    assert rows["display_window_cm-1"] == "400-3100"
    assert rows["um_per_px_source"] == "not recorded" and rows["distance_units"] == "pixels"
    assert rows["preprocess.normalize_enabled"] == "False"
    assert rows["preprocess.baseline_lam"] == "1000000.0"
    assert rows["ordering"] == csf.ORDER_LONG_AXIS
    assert float(rows["stack_step_counts"]) == pytest.approx(got.step)

    caption = " ".join(got.caption_lines())
    assert "BACKGROUND REMOVED" in caption and "no absolute count level" in caption
    assert "broad background" in caption
    assert "No trace was normalised" in caption
    assert "SAME parameters" in caption
    assert csf.SILENT_WINDOW[0] == 1900.0 and "1900–2200" in caption


def test_a_cell_with_no_spectra_and_an_empty_display_window_are_refused():
    """Both are cases with a plausible wrong answer available — an empty figure, or one drawn off the
    recorded axis — so both say why instead."""
    mask, pts = _cell_geometry(4)
    with pytest.raises(csf.CellFigureRefusal, match="no measured spectra"):
        csf.assemble(wavenumbers=WN, spectra=np.zeros((0, WN.size)), positions={}, mask=mask)
    wn, X = synthetic_cell(4)
    with pytest.raises(ValueError, match="channels against"):
        csf.assemble(wavenumbers=WN[:-1], spectra=X, positions=pts, mask=mask)
