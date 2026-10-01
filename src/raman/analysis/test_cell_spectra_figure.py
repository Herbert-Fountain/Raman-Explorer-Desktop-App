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
import csv
import dataclasses
import io
import json
import os

import copy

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
    # comparison pass by measuring nothing on both sides — the failure mode this project has been
    # bitten by before (a guard that checks a binding, not a value).
    assert got.flatness.raw_ch_ratio is not None and got.flatness.ch_ratio is not None
    assert got.flatness.raw_ch_ratio > 3.0, (
        f"the raw across-trace C-H ratio reads {got.flatness.raw_ch_ratio:.2f} on a fixture built with "
        "a 7x spread, so the estimator is not measuring the amplitude story the next assert compares")
    # Half two is the DISTORTION, not the ratio. The ratio was the criterion until the 2026-09-24
    # review measured that it cannot be one: it is a max/min, so the weakest trace sets it, and on this
    # very fixture the default reads +4.5 % against a 5 % tolerance (0.5 points of margin) while asPLS
    # at 1e3 — which removes three quarters of the band on real cells — reads +1.0 % and PASSED.
    assert got.flatness.strong_height_slope is not None
    assert got.flatness.strong_height_slope >= csf.STRONG_SLOPE_MIN, (
        f"the default baseline left the strong traces a slope of "
        f"{got.flatness.strong_height_slope:.3f} against their raw C-H heights, below the "
        f"{csf.STRONG_SLOPE_MIN} floor — it is eating the band it is under")
    assert got.flatness.strong_height_recovery is not None
    assert got.flatness.strong_height_recovery > 0.9, (
        f"the strong traces kept only {100 * got.flatness.strong_height_recovery:.0f} % of their raw "
        "C-H height under the shipped default")
    assert csf.band_cost_warning(got.flatness) == "", (
        f"the default tripped the band-cost warning: {csf.band_cost_warning(got.flatness)}")


#: The 20 real single-cell spectra this repository keeps on purpose (``docs/reference-data``, a
#: documented exception to "source code only", ~300 KB). The band-eating guard is measured on THEM and
#: not on the synthetic fixture, because the synthetic background is gentler than the real one and a
#: baseline that ruins a real cell barely marks the synthetic: asPLS at λ = 1e3 leaves the strong traces
#: 88 % of their band on the fixture and 24.5 % on these spectra (25.6 % over the 97 real A5 cells).
_REFERENCE_CSV = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
    "docs", "reference-data", "spectra_raw.csv")


def real_reference_block():
    """``(wavenumbers, (20, 1024) spectra)`` of the committed reference cells, on the native axis.

    Not skipped when the file is missing: a guard that quietly skips is a guard that does not exist, and
    ``CLAUDE.md`` names this directory as deliberately kept. It fails and says where the file belongs.
    """
    assert os.path.exists(_REFERENCE_CSV), (
        f"{_REFERENCE_CSV} is missing. It is the 20 real spectra CLAUDE.md keeps as a documented "
        "exception to 'source code only'; the band-eating guard is measured on them because the "
        "synthetic fixture is too gentle to show the failure. Restore it rather than skipping.")
    with io.open(_REFERENCE_CSV, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    wn = np.array([float(h) for h in rows[0][3:]], dtype=float)
    block = np.array([[float(v) for v in r[3:]] for r in rows[1:]], dtype=float)
    return wn, block


def _distortion(method, lam, *, sg=9):
    """:class:`Flatness` for the real reference block under one baseline regime.

    Built by hand rather than through :func:`~raman.analysis.cell_spectra_figure.build_preprocessor`
    for the band eaters, because the settings model REFUSES to produce those configurations.
    """
    from raman.imaging.preprocess import RamanPreprocessor
    wn, X = real_reference_block()
    pre = RamanPreprocessor(crop_enabled=True, crop_range=csf.ANALYSIS_WINDOW, despike_enabled=True,
                            despike_threshold=7.0, despike_window=4, baseline_enabled=True,
                            baseline_method=method, baseline_lam=lam, denoise_enabled=bool(sg),
                            sg_window=(sg or 9), sg_polyorder=3, normalize_enabled=False)
    Y = np.asarray(pre.fit_transform(X, wn), dtype=float)
    keep = (wn >= csf.ANALYSIS_WINDOW[0]) & (wn <= csf.ANALYSIS_WINDOW[1])
    return csf.flatness_of(np.asarray(pre.wavenumbers_, dtype=float), Y, raw_wn=wn[keep],
                           raw=X[:, keep])


def test_a_flat_baseline_that_eats_the_band_is_caught_on_real_spectra():
    """Both band eaters are flat, and both are caught — which is the whole acceptance argument.

    Measured on the 20 committed reference spectra (and reproduced over all 97 ten-point cells of the A5
    bundle, medians in brackets): the strong traces' slope against their raw C-H heights reads 0.966
    [0.961] under the shipped default, 0.833 [0.833] under asPLS at λ = 1e4 and 0.272 [0.263] under asPLS
    at λ = 1e3, while every one of those three is flat across the silent region to ~2 counts. The old
    ratio tolerance caught the first eater and MISSED the second.
    """
    ok = _distortion("arpls", 1e6)
    assert ok.strong_height_slope >= csf.STRONG_SLOPE_MIN, (
        f"the shipped default reads {ok.strong_height_slope:.3f} on real spectra, below its own floor")
    assert csf.band_cost_warning(ok) == ""
    for method, lam in (("aspls", 1e4), ("aspls", 1e3)):
        flat = _distortion(method, lam)
        assert flat.worst_silent_span < 5.0, (
            f"{method} at {lam:g} is supposed to be FLAT — that is the trap; it read "
            f"{flat.worst_silent_span:.2f} counts across the silent region")
        assert flat.strong_height_slope < csf.STRONG_SLOPE_MIN, (
            f"{method} at {lam:g} left the strong traces a slope of {flat.strong_height_slope:.3f}, "
            f"which is not below the {csf.STRONG_SLOPE_MIN} floor, so the guard would not catch it")
        assert "REMOVED BAND" in csf.band_cost_warning(flat)


def test_the_distortion_is_read_over_the_traces_that_have_signal():
    """The recovery is a median over the STRONG half, and that restriction is load-bearing.

    The pipeline costs each trace a roughly constant couple of counts, so on a trace whose band is a few
    counts tall it is a large fraction and says nothing about the baseline: measured on real cells, the
    worst trace keeps 31 %, 48 %, 66 % and 95 % of its raw height on four cells whose STRONG traces all
    keep 93–99 %. Read over every trace, the recovery would accuse those figures of a distortion they do
    not have. Here three of six traces are attenuated by 60 % and the other three left alone: the strong
    half must still report ~100 %, while the worst trace's loss is reported rather than hidden.
    """
    wn, X = synthetic_cell(6)
    keep = (wn >= 370.0) & (wn <= 3100.0)
    from raman.analysis.substrate_confound import band_height
    Y = X[:, keep].copy()
    heights = np.asarray(band_height(Y, wn[keep], csf.CH_BAND, csf.CH_FLANKS), dtype=float)
    for k in np.argsort(heights)[:3]:
        Y[k] = Y[k] - 0.60 * (Y[k] - np.median(Y[k]))

    flat = csf.flatness_of(wn[keep], Y, raw_wn=wn[keep], raw=X[:, keep])
    assert flat.worst_height_recovery < 0.6, (
        f"the contrived attenuation did not reach the weak traces ({flat.worst_height_recovery}), so "
        "this test cannot be evidence about which traces the recovery is read over")
    assert flat.strong_height_recovery > 0.9, (
        f"the strong traces were left alone and still read {100 * flat.strong_height_recovery:.0f} % — "
        "the recovery is being read over the weak traces too, which is what makes it unusable")
    assert csf.band_cost_warning(flat) == "", (
        "a cell whose weakest traces are near noise is not a cell whose baseline ate the band")


def test_the_across_trace_ratio_cannot_be_the_acceptance_measure():
    """Why the criterion moved off the ratio — measured, in one test, so it cannot be moved back.

    On the real reference spectra the SHIPPED DEFAULT moves the across-trace C-H ratio by ~31 % (a median
    22.6 % over the 97 real A5 cells, 88 of them past the 5 % tolerance that used to be the guard), while
    on the synthetic fixture the band eater asPLS at 1e3 moves it by only +1.0 %. So a tolerance tight
    enough to catch the eater rejects the default, and one loose enough to pass the default passes the
    eater. The ratio is a ``max/min``: the weakest trace sets it, and the pipeline's cost is a roughly
    constant couple of counts per trace rather than a fraction of each band.
    """
    real_default = _distortion("arpls", 1e6)
    assert abs(real_default.ratio_change_pct) > 20.0, (
        f"the default moved the ratio by {real_default.ratio_change_pct:+.1f} % on real spectra; the "
        "case for dropping the ratio as the criterion rests on this being large")
    assert real_default.strong_height_slope >= csf.STRONG_SLOPE_MIN, (
        "...while the distortion measure says the strong traces came through, which is the point")

    from raman.imaging.preprocess import RamanPreprocessor
    wn, X = synthetic_cell()
    pre = RamanPreprocessor(crop_enabled=True, crop_range=csf.ANALYSIS_WINDOW, despike_enabled=True,
                            despike_threshold=7.0, despike_window=4, baseline_enabled=True,
                            baseline_method="aspls", baseline_lam=1e3, denoise_enabled=True,
                            sg_window=9, sg_polyorder=3, normalize_enabled=False)
    Y = np.asarray(pre.fit_transform(X, wn), dtype=float)
    keep = (wn >= csf.ANALYSIS_WINDOW[0]) & (wn <= csf.ANALYSIS_WINDOW[1])
    eater = csf.flatness_of(np.asarray(pre.wavenumbers_, dtype=float), Y, raw_wn=wn[keep],
                            raw=X[:, keep])
    assert abs(eater.ratio_change_pct) < 5.0, (
        f"the eater moved the synthetic fixture's ratio by {eater.ratio_change_pct:+.1f} %, so this "
        "fixture no longer demonstrates that a 5 % ratio tolerance passes a band eater")
    assert eater.strong_height_slope < real_default.strong_height_slope, (
        "the distortion measure must order these two the way the science does, whatever the ratio says")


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
    # In `figure_warnings`, not `caption_lines`: since the 2026-09-25 review the sentences that
    # LIMIT what the figure may be read for are kept out of the descriptive block so the short caption
    # can print them whatever Detailed Notes says.
    assert any("SHAPES" in line for line in csf.figure_warnings(scaled))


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
    """The TYPED stack step is a fraction of the pooled 1–99 percentile span of the PLOTTED traces.

    A raw count would stop making sense the moment the baseline or the crop changed; 0.62 of the pooled
    span reproduces the prototype (span 328.7 counts → step 203.8) and 0.00 overlays the traces.

    Updated on 2026-09-27, when the automatic rules landed and became the default: the multiple is now
    what the TYPED rule draws and the floor the automatic ones start from, so the spacing mode is named
    here rather than assumed. What the multiple means is unchanged.
    """
    got = _assemble({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.62})
    lo, hi = np.percentile(got.traces.reshape(-1), [1.0, 99.0])
    assert got.span == pytest.approx(hi - lo)
    assert got.step == pytest.approx(0.62 * got.span)
    assert got.offsets == pytest.approx(np.arange(got.n_traces) * got.step)
    flat = _assemble({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.0})
    assert flat.step == 0.0 and np.all(flat.offsets == 0.0)
    # The span follows the crop, so the spacing control keeps its meaning after a crop.
    cropped = _assemble({"display_from": 1900.0, "display_to": 2200.0,
                         "trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.62})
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
    # This sentence is PRINTED on the figure, so it has to read as one. It was garbled — "in micrometres
    # nothing measured" — from the day it was written until the 2026-09-24 review, unpinned by any test.
    assert nothing.warning.endswith("in micrometres that nothing measured."), (
        f"the no-scale warning does not read as a sentence: {nothing.warning!r}")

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
    assert "No trace was normalised" in " ".join(csf.figure_warnings(got))
    assert "SAME parameters" in caption
    assert csf.SILENT_WINDOW[0] == 1900.0 and "1900–2200" in caption


def test_the_caption_says_the_blank_was_subtracted_and_what_that_does_to_the_glass_marks():
    """The largest subtraction in the pipeline, and the only one whose consequence is visible.

    The blank carries ~97 counts of the coverslip's 1097 cm⁻¹ band, so wherever the cell displaces the
    coverslip the subtraction over-corrects: measured over all 97 ten-point cells of the A5 bundle the
    median trace sits BELOW ZERO at the seeded "Glass" mark 1097 on 37 of them and at 569 on 40, down to
    −45 counts. Those two marks are the figure's own "this cannot change chemically" control, so a
    reader who is not told sees two bands labelled Glass pointing at troughs. Until the 2026-09-24 review
    the caption mentioned a blank only in the NEGATIVE case, and the sidecar's ``blank_subtracted`` row
    does not travel with the image.
    """
    wn, X = synthetic_cell()
    mask, pts = _cell_geometry()
    blank = np.full(wn.size, 4.0)
    subtracted = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(10)), blank=blank,
                              settings={"subtract_blank": True}, positions=pts, mask=mask,
                              cell_id=790, well="A5")
    assert subtracted.blank_subtracted is True
    said = " ".join(csf.figure_warnings(subtracted))
    assert "MEAN BLANK" in said, f"the caption does not mention the blank at all: {said}"
    assert "1097" in said and "569" in said and "BELOW ZERO" in said, (
        "the caption states the subtraction but not its visible consequence on the two Glass marks")

    # The control: with no blank to subtract the figure says THAT instead, and does not warn about
    # troughs it cannot have.
    without = _assemble()
    assert without.blank_subtracted is False
    other = " ".join(csf.figure_warnings(without))
    assert "MEAN BLANK" not in other and "no blank" in other.lower()


def test_a_cell_with_no_spectra_and_an_empty_display_window_are_refused():
    """Both are cases with a plausible wrong answer available — an empty figure, or one drawn off the
    recorded axis — so both say why instead."""
    mask, pts = _cell_geometry(4)
    with pytest.raises(csf.CellFigureRefusal, match="no measured spectra"):
        csf.assemble(wavenumbers=WN, spectra=np.zeros((0, WN.size)), positions={}, mask=mask)
    wn, X = synthetic_cell(4)
    with pytest.raises(ValueError, match="channels against"):
        csf.assemble(wavenumbers=WN[:-1], spectra=X, positions=pts, mask=mask)


# --------------------------------------------------------------------------------------------------
# The renderer — asserted through the Figure's ARTISTS, never through pixels
# --------------------------------------------------------------------------------------------------
# A pixel comparison of a matplotlib figure is a golden image: it fails on a font, a version bump or a
# hinting change, and it cannot say WHICH control stopped working. Every test below reads the artist the
# control is supposed to have produced — the line's data and width, the axis range, the axvline's colour
# and alpha, the collection's linewidth, the count of circle patches, the label texts.

def _panel(n_points=10):
    """A bright-field window around the synthetic cell, with its outline ring in full-res pixels."""
    mask, _pts = _cell_geometry(n_points)
    ys, xs = np.nonzero(mask)
    y0, y1 = int(ys.min()) - 4, int(ys.max()) + 5
    x0, x1 = int(xs.min()) - 4, int(xs.max()) + 5
    rng = np.random.default_rng(11)
    image = 0.35 + 0.1 * rng.random((y1 - y0, x1 - x0)) + 0.4 * mask[y0:y1, x0:x1]
    t = np.linspace(0.0, 2.0 * np.pi, 33)
    ring = np.column_stack([45.0 + 28.0 * np.cos(t), 45.0 + 12.0 * np.sin(t)])
    return csf.CellPanel(image=image, origin=(x0, y0), outline=ring, title="Bright field",
                         outline_source="the cell's stored outline polygon")


def _axes(fig, second=False):
    """``(cell axes, stack axes)`` in the order :func:`render` adds them."""
    return fig.axes[0], fig.axes[2 if second else 1]


def _lines(ax, prefix):
    return [ln for ln in ax.lines if str(ln.get_label()).startswith(prefix)]


def test_the_figure_draws_one_line_per_trace_at_its_own_offset():
    """One Line2D per measured point, carrying exactly the assembled trace plus its own offset."""
    got = _assemble()
    fig = csf.render(got, panel=_panel())
    _img, ax = _axes(fig)
    traces = _lines(ax, "trace ")
    assert len(traces) == got.n_traces == 10
    for k, line in enumerate(traces):
        x, y = line.get_data()
        assert np.array_equal(x, got.wavenumbers)
        assert np.allclose(y, got.traces[k] + got.offsets[k])
        assert line.get_linewidth() == pytest.approx(got.settings["trace_linewidth"])
    # Distinct colours, and the dot on the image is the SAME colour as its trace.
    assert len({tuple(line.get_color()) for line in traces}) == got.n_traces
    spots = _lines(_axes(fig)[0], "spot ")
    assert len(spots) == got.n_traces
    for line, spot in zip(traces, spots):
        assert tuple(spot.get_color()) == tuple(line.get_color())
    thick = csf.render(_assemble({"trace_linewidth": 3.5}), panel=_panel())
    assert _lines(_axes(thick)[1], "trace ")[0].get_linewidth() == pytest.approx(3.5)


def test_the_display_crop_is_the_axis_range_and_nothing_else():
    """Herb's crop is an x limit. The traces handed to the axes are the cropped ones, and the analysis
    window recorded in the provenance is untouched."""
    got = _assemble({"display_from": 900.0, "display_to": 1800.0})
    fig = csf.render(got, panel=_panel())
    _img, ax = _axes(fig)
    assert ax.get_xlim() == (900.0, 1800.0)
    x, _y = _lines(ax, "trace ")[0].get_data()
    assert x.min() >= 900.0 and x.max() <= 1800.0
    assert dict(got.provenance_rows())["analysis_window_cm-1"] == "370-3100"


def test_the_annotation_lines_carry_their_colour_width_opacity_and_style():
    """Every property the operator can set on a mark reaches the artist, and a mark outside the displayed
    window is not drawn at all."""
    lines = [dict(csf.default_annotation_lines()[0], wavenumber=1450.0, label="CH₂ bend",
                  color="#123456", thickness=2.25, opacity=65, style="dashed", font_pt=13),
             dict(csf.default_annotation_lines()[5], wavenumber=1097.0)]
    got = _assemble({"annotation_lines": lines, "display_from": 1000.0, "display_to": 1600.0})
    fig = csf.render(got, panel=_panel())
    _img, ax = _axes(fig)
    marks = {str(ln.get_label()): ln for ln in _lines(ax, "mark ")}
    assert set(marks) == {"mark 1450", "mark 1097"}
    one = marks["mark 1450"]
    assert one.get_linewidth() == pytest.approx(2.25)
    assert one.get_alpha() == pytest.approx(0.65)
    assert one.get_linestyle() == "--"
    from matplotlib.colors import to_hex
    assert to_hex(one.get_color()).lower() == "#123456"
    assert marks["mark 1097"].get_linestyle() == "--"          # the seeded substrate style
    texts = [t.get_text().strip() for t in ax.texts]
    assert "CH₂ bend" in texts

    # Removing every mark leaves the traces alone; dropping the labels keeps the lines.
    bare = csf.render(_assemble({"annotation_lines": []}), panel=_panel())
    assert _lines(_axes(bare)[1], "mark ") == []
    assert len(_lines(_axes(bare)[1], "trace ")) == 10
    quiet = _assemble({"annotation_lines": [dict(lines[0], show_label=False)],
                       "display_from": 1000.0, "display_to": 1600.0})
    qfig = csf.render(quiet, panel=_panel())
    assert len(_lines(_axes(qfig)[1], "mark ")) == 1
    assert "CH₂ bend" not in [t.get_text().strip() for t in _axes(qfig)[1].texts]


def test_the_outline_is_a_collection_at_the_typed_thickness_and_can_be_turned_off():
    """"Turn the cell segmentation outline on or off and increase or decrease the line thickness by typed
    pt number" — both, read off the artist."""
    from matplotlib.collections import LineCollection
    fig = csf.render(_assemble({"outline_thickness": 3.25, "outline_color": "#00AAFF"}),
                     panel=_panel())
    img, _ax = _axes(fig)
    rings = [c for c in img.collections if isinstance(c, LineCollection)]
    assert len(rings) == 1
    assert rings[0].get_linewidth()[0] == pytest.approx(3.25)
    from matplotlib.colors import to_hex
    assert to_hex(rings[0].get_colors()[0]).lower() == "#00aaff"
    off = csf.render(_assemble({"show_outline": False}), panel=_panel())
    assert [c for c in _axes(off)[0].collections if isinstance(c, LineCollection)] == []


def test_there_is_one_circle_per_measured_point_and_they_can_be_turned_off():
    """"Turn off the error circle outlines around each point if they wish" — and the radius is the one
    Targeting already draws, never an invented one."""
    from matplotlib.patches import Circle
    scale = csf.figure_scale({"um_per_px": 1.5181909})
    wn, X = synthetic_cell(6)
    mask, pts = _cell_geometry(6)
    got = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(6)), positions=pts,
                       mask=mask, scale=scale, cell_id=790, well="A5")
    fig = csf.render(got, panel=_panel(6), fit_residual_um=3.499)
    circles = [p for p in _axes(fig)[0].patches if isinstance(p, Circle)]
    assert len(circles) == 6
    assert circles[0].get_radius() == pytest.approx(3.499)     # the panel is drawn in micrometres
    assert any("landmarks this fit was made on, 3.50 µm" in c
               for c in csf.full_caption_for(got, csf.circle_spec(got.settings, scale,
                                                             fit_residual_um=3.499)))
    spots = [ln for ln in _axes(fig)[0].lines if str(ln.get_label()).startswith("spot ")]
    assert spots and {str(s.get_markeredgecolor()) for s in spots} == {"white"}

    off_inputs = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(6)),
                              positions=pts, mask=mask, scale=scale,
                              settings={"show_circles": False})
    off = csf.render(off_inputs, panel=_panel(6), fit_residual_um=3.499)
    assert [p for p in _axes(off)[0].patches if isinstance(p, Circle)] == []
    # ...and the WHITE MARKER EDGE goes with them. It is the outline the operator actually sees around
    # every spot — the prototype's rings were exactly that, `mec="white", mew=1.4` on an 11-point marker
    # — so until the 2026-09-24 review unchecking the box left the page looking identical.
    off_spots = [ln for ln in _axes(off)[0].lines if str(ln.get_label()).startswith("spot ")]
    assert len(off_spots) == 6
    assert {str(s.get_markeredgecolor()) for s in off_spots} == {"none"}, (
        "the white outline is still drawn around every spot with the circles turned off, so the control "
        "removes nothing an operator can see")
    assert {float(s.get_markeredgewidth()) for s in off_spots} == {0.0}


def test_the_spot_number_is_readable_on_its_own_marker():
    """The number on the dot links it to its trace; drawn black on the dark end of viridis it vanishes.

    Measured on the exported figure of cell 211: spots 2..10 legible, the first (viridis position 0,
    #440154) showed no number at all. The colour now follows the marker's luminance, so the link the
    whole figure rests on survives every colour map.
    """
    from matplotlib.colors import to_rgb
    got = _assemble()
    fig = csf.render(got, panel=_panel())
    ax = _axes(fig)[0]
    numbers = {t.get_text(): t for t in ax.texts if t.get_text() in {str(k) for k in range(1, 11)}}
    assert len(numbers) == got.n_traces, "not every spot carries its number"
    spots = [ln for ln in ax.lines if str(ln.get_label()).startswith("spot ")]
    for k, spot in enumerate(spots):
        r, g, b = to_rgb(spot.get_color())
        light = (0.299 * r + 0.587 * g + 0.114 * b) > csf._DARK_MARKER_LUMINANCE
        assert numbers[str(k + 1)].get_color() == ("black" if light else "white"), (
            f"spot {k + 1}'s number is drawn in {numbers[str(k + 1)].get_color()} on a marker of "
            f"luminance {0.299 * r + 0.587 * g + 0.114 * b:.2f}")
    # The control: this fixture must actually CONTAIN a dark marker and a light one, or the assertion
    # above is satisfied by a colour map that happens to be uniform.
    assert {numbers[str(k + 1)].get_color() for k in range(len(spots))} == {"black", "white"}


def test_a_radius_that_cannot_be_placed_is_not_described_as_if_it_were():
    """A ring in micrometres on a figure drawn in pixels reaches the page as nothing.

    ``_draw_cell`` adds the patch only when ``radius_px`` is not None, and ``figure_scale`` returns pixels
    for any session whose scale is not a landmark fit — so the caption used to assert "Circle radius = the
    worst ... 3.50 µm" on figures carrying no ring at all. A caption describing a mark that is not there
    is worse than no caption.
    """
    from matplotlib.patches import Circle
    from raman.imaging import image_scale
    pixels = csf.figure_scale({"image_um_per_px": 0.754884,
                               "image_um_per_px_source": image_scale.SCALE_SOURCE_OBJECTIVE},
                              refit_um_per_px=1.5181909)
    assert pixels.in_micrometres is False
    got = _assemble()
    got.scale = pixels
    circle = csf.circle_spec(got.settings, pixels, fit_residual_um=3.499)
    assert circle.draw and circle.radius_um is not None and circle.radius_px is None
    caption = csf.full_caption_for(got, circle)
    assert not any("Circle radius =" in line for line in caption), (
        "the caption asserts a ring radius on a figure that draws no ring")
    assert any("No ring is drawn" in line and "in pixels" in line for line in caption), (
        "the caption says nothing about the ring the operator asked for and did not get")
    fig = csf.render(got, panel=_panel(), fit_residual_um=3.499)
    assert [p for p in _axes(fig)[0].patches if isinstance(p, Circle)] == [], (
        "the premise of this test is wrong: a ring WAS drawn")
    # The marker-edge claims, which describe an edge that IS drawn, still reach the caption.
    plain = csf.circle_spec({"circle_means": csf.CIRCLE_MARKER_ONLY}, pixels)
    assert any("no measurement is claimed" in line for line in csf.full_caption_for(got, plain))


def test_the_circle_says_which_position_accuracy_it_claims():
    """Three different claims, and one of them is "none" — which is what the prototype's white rings
    actually were. Asking for the fit's accuracy without a recorded residual must not substitute one."""
    scale = csf.figure_scale({"um_per_px": 1.5181909})
    fit = csf.circle_spec({}, scale, fit_residual_um=3.499,
                          residual_words="a refit of this session's 20 landmarks")
    assert fit.draw and fit.radius_um == pytest.approx(3.499)
    assert fit.radius_px == pytest.approx(3.499 / 1.5181909)
    assert "the worst residual of the landmarks this fit was made on" in fit.words
    # It says IN-SAMPLE, and it no longer claims to bound where a point may have landed: the in-sample
    # worst is measured at the points the fit minimised, and A5's leave-one-out worst is 3.901 µm
    # against this 3.499 µm.
    assert "IN-SAMPLE" in fit.words and "away from a landmark can be larger" in fit.words
    assert "may actually have landed" not in fit.words
    # And it names WHERE the number came from, because there are three possible sources and one of them
    # is a refit this tab did itself.
    assert "a refit of this session's 20 landmarks" in fit.words

    spot = csf.circle_spec({"circle_means": csf.CIRCLE_LASER_SPOT}, scale)
    assert spot.radius_um == pytest.approx(csf.DEFAULT_LASER_SPOT_UM / 2.0)
    assert "laser spot at true size" in spot.words and "diameter" in spot.words

    plain = csf.circle_spec({"circle_means": csf.CIRCLE_MARKER_ONLY}, scale)
    assert plain.draw and plain.radius_um is None and "no measurement is claimed" in plain.words

    missing = csf.circle_spec({}, scale, fit_residual_um=None)
    assert missing.radius_um is None, "a radius was invented for a session with no landmark residual"
    assert "records no landmark-fit residual" in missing.words
    assert csf.circle_spec({"show_circles": False}, scale).draw is False


def test_the_right_hand_labels_say_the_distance_and_its_unit():
    """One label per trace, in the stack's own order, in the unit the scale can justify.

    Since the 2026-09-25 review the label leads with the SPOT NUMBER, then the ordering coordinate,
    then the one the ordering discarded; what this test pins is the distance and its unit, because a
    distance in fabricated micrometres is the failure it was written for.
    """
    got = _assemble()
    fig = csf.render(got, panel=_panel())
    _img, ax = _axes(fig)
    labels = [t.get_text().strip() for t in ax.texts
              if str(t.get_label()).startswith("distance ")]
    assert len(labels) == got.n_traces
    assert labels[0].startswith(f"1   {float(got.order.distance[0]):.1f} pixels")
    assert labels[-1].startswith(
        f"{got.n_traces}   {float(got.order.distance[-1]):.1f} pixels")

    scale = csf.figure_scale({"um_per_px": 1.5181909})
    wn, X = synthetic_cell(4)
    mask, pts = _cell_geometry(4)
    micro = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(4)), positions=pts,
                         mask=mask, scale=scale)
    mfig = csf.render(micro, panel=_panel(4))
    assert [t.get_text().strip() for t in _axes(mfig)[1].texts
            if str(t.get_label()).startswith("distance ")][0].split()[2] == "µm"


def test_the_scale_bar_is_drawn_only_when_a_pixel_size_justifies_it():
    """``figure_board.scale_bar`` REFUSES without a scale, and the refusal is honoured rather than worked
    around: a bar of confidently wrong length cannot be told from a measured one."""
    from matplotlib.patches import Rectangle

    def _bars(fig):
        return [p for p in fig.axes[0].patches
                if isinstance(p, Rectangle) and str(p.get_label()) == "scale bar"]

    assert _bars(csf.render(_assemble(), panel=_panel())) == [], \
        "a scale bar was drawn on a figure whose distances are in pixels"
    scale = csf.figure_scale({"um_per_px": 1.5181909})
    wn, X = synthetic_cell(4)
    mask, pts = _cell_geometry(4)
    got = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(4)), positions=pts,
                       mask=mask, scale=scale, settings={"scale_bar_um": 20.0})
    bars = _bars(csf.render(got, panel=_panel(4)))
    assert len(bars) == 1 and bars[0].get_width() == pytest.approx(20.0)
    assert _bars(csf.render(csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(4)),
                                         positions=pts, mask=mask, scale=scale,
                                         settings={"show_scale_bar": False}),
                            panel=_panel(4))) == []


def test_the_second_box_sits_beside_the_bright_field_and_needs_stated_levels():
    """"A specific fluorescence overlay or the gradient heatmap ... in a separate box" — its own axes,
    never composited on the bright field, and a scalar field must state the levels its colours mean."""
    got = _assemble(n_points=6)
    rgba = np.zeros((20, 20, 4), dtype=np.uint8)
    rgba[..., 2] = 200
    rgba[..., 3] = 180
    fig = csf.render(got, panel=_panel(6),
                     second=csf.SecondPanel(image=rgba, title="Blue Fluorescence",
                                            note="Alignment offset [0, 0]."))
    assert len(fig.axes) == 3
    assert fig.axes[1].get_title() == "Blue Fluorescence"
    assert len(fig.axes[1].images) == 1 and len(fig.axes[0].images) == 1
    field = np.linspace(700.0, 1000.0, 400).reshape(20, 20)
    ok = csf.render(got, panel=_panel(6),
                    second=csf.SecondPanel(image=field, title="Within-Cell Gradient",
                                           levels=(700.0, 1000.0), colorbar_label="counts"))
    im = ok.axes[1].images[0]
    assert im.get_clim() == (700.0, 1000.0)
    with pytest.raises(csf.CellFigureRefusal, match="no stated levels"):
        csf.render(got, panel=_panel(6),
                   second=csf.SecondPanel(image=field, title="Within-Cell Gradient"))


def test_the_caption_reaches_the_figure():
    """The sentences that limit what the figure may be read for are ON the figure, not only in the panel."""
    got = _assemble()
    fig = csf.render(got, panel=_panel())
    printed = " ".join(t.get_text() for t in fig.texts)
    # The short form carries the two a background-removed figure cannot be read without, and says what
    # it is holding back. The rest is one checkbox away, and IS on the page when it is ticked.
    assert "BACKGROUND REMOVED" in printed
    assert "no recorded pixel size" in printed and "distances in pixels" in printed
    assert "Detailed Notes" in printed
    detailed = " ".join(t.get_text() for t in
                        csf.render(_assemble({"detailed_notes": True}), panel=_panel()).texts)
    assert "broad background" in detailed
    assert "stored outline polygon" in detailed
    # The heading is set with loc="left", so it is the LEFT title and not the centre one.
    heading = fig.axes[1].get_title(loc="left")
    assert got.order.words in heading
    assert "Cell 790 of well A5" in heading


def test_no_pyplot_import():
    """``pyplot`` keeps a process-global figure manager and mutates the backend process-wide; two modules
    in this codebase already mutate it, and this renderer runs on a worker thread. An AST walk, so the
    ban survives a refactor that moves the import inside a function."""
    import ast
    import pathlib
    tree = ast.parse(pathlib.Path(csf.__file__).read_text(encoding="utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            hits += [a.name for a in node.names if "pyplot" in a.name]
        elif isinstance(node, ast.ImportFrom):
            if "pyplot" in str(node.module or ""):
                hits.append(str(node.module))
            hits += [a.name for a in node.names if "pyplot" in a.name]
    assert hits == [], f"the renderer imports pyplot: {hits}"


def test_render_runs_on_a_worker_thread_without_pyplot():
    """The whole build-and-rasterise path off the main thread, which is where it will actually run.

    ``QPixmap`` off the GUI thread is forbidden and an un-``end()``ed ``QPainter`` has taken Qt down in
    this codebase with no traceback, so the worker's job ends at a numpy array and the pixmap is made by
    the caller on the GUI thread.
    """
    import threading
    got = _assemble()
    out = {}

    def work():
        try:
            fig = csf.render(got, panel=_panel())
            out["rgba"] = csf.to_rgba(fig)
            out["canvas"] = type(fig.canvas).__name__
            out["manager"] = fig.canvas.manager
        except BaseException as exc:                      # noqa: BLE001 - reported, not swallowed
            out["error"] = exc

    t = threading.Thread(target=work)
    t.start()
    t.join(120)
    assert not t.is_alive(), "rendering did not finish on the worker thread"
    assert "error" not in out, f"rendering raised off the main thread: {out.get('error')!r}"
    assert out["canvas"] == "FigureCanvasAgg"
    assert out["manager"] is None, "a pyplot figure manager was attached"
    rgba = out["rgba"]
    assert rgba.ndim == 3 and rgba.shape[2] == 4 and rgba.dtype == np.uint8
    assert rgba.size > 0 and int(rgba[..., :3].max()) > 0


def test_saving_offers_png_pdf_and_svg_and_refuses_tiff(tmp_path):
    """Three formats, chosen by suffix, and TIFF refused BY NAME with the reason.

    Measured on the real figure: pdf@600 0.74 s / 123 KB, svg@600 0.35 s / 250 KB, png@600 0.98 s /
    1.52 MB — and tif@600 223 MB, because matplotlib writes it uncompressed.
    """
    fig = csf.render(_assemble(n_points=4), panel=_panel(4))
    assert csf.SAVE_FORMATS == ("png", "pdf", "svg")
    for fmt in csf.SAVE_FORMATS:
        out = tmp_path / f"cell.{fmt}"
        csf.save(fig, out, dpi=110)
        assert out.exists() and out.stat().st_size > 0
    with pytest.raises(csf.CellFigureRefusal, match="TIFF is deliberately absent"):
        csf.save(fig, tmp_path / "cell.tif")
    with pytest.raises(csf.CellFigureRefusal):
        csf.save(fig, tmp_path / "cell.eps", fmt="eps")


def test_an_oversized_figure_is_refused_with_the_arithmetic():
    """ONE refusal predicate with the numbers in it. A disabled button is not a refusal: 1200 dpi over 20
    inches asks for about 7 GB and a handler that trusted the button once allocated it."""
    assert csf.export_refusal({}, 10) == ""
    refused = csf.export_refusal({"figure_width_in": 24.0, "figure_height_in": 24.0, "dpi": 1200}, 10)
    assert refused
    assert "28,800 by 28,800" in refused and f"{csf.MAX_FIGURE_PX:,}" in refused
    assert "24.00 x 24.00 in at 1200 dpi" in refused


# --------------------------------------------------------------------------------------------------
# Persistence: the state key, and the accessor pair the session chain uses
# --------------------------------------------------------------------------------------------------
def test_the_settings_key_is_savable():
    """A tab whose tuning is lost on every session close is a tab the operator re-tunes every morning.
    The key is in SAVABLE_KEYS, which is also what makes a change to it mark the session unsaved."""
    from raman.core.app_state import SAVABLE_KEYS
    assert csf.STATE_KEY == "cell_spectra_figure"
    assert csf.STATE_KEY in SAVABLE_KEYS


def test_the_accessor_pair_reads_and_writes_the_state_key():
    """``settings_in`` / ``restore_settings`` are the ONE place the session save and restore touch this
    key. They exist as functions rather than as a subscript at each site because the codebase's
    stringly-keyed-state counter is at its ceiling, and because one function is one place to change."""
    state = {}
    assert csf.settings_in(state) is None
    csf.restore_settings(state, {"trace_spacing": 1.25})
    assert csf.settings_in(state)["trace_spacing"] == 1.25
    # a bare mapping and an AppState behave the same way
    from raman.core.app_state import AppState
    live = AppState()
    csf.restore_settings(live, {"trace_spacing": 0.9})
    assert csf.settings_in(live)["trace_spacing"] == 0.9


def test_restoring_sanitizes_so_a_hand_edited_file_cannot_re_enter_the_band_eating_regime():
    """The restore is the one path that does NOT come from a spin box, so it is the path a file with
    asPLS at 1e4 arrives on. sanitize's asPLS floor has to run here or the model's guarantee is only a
    guarantee about widgets."""
    state = {}
    csf.restore_settings(state, {"baseline_method": "aspls", "baseline_lam_exponent": 4,
                                 "display_from": 3000.0, "display_to": 500.0})
    got = csf.settings_in(state)
    assert got["baseline_lam_exponent"] >= csf.ASPLS_MIN_EXPONENT
    assert got["display_from"] < got["display_to"], "the display range must come back ordered"


def test_restoring_is_unconditional_so_the_previous_sessions_settings_cannot_survive():
    """The cross-session carryover bug class (src/test_no_conditional_state_restore.py). That guard
    only sees a literal ``self._state[...]`` assignment, and this restore goes through an accessor, so
    the contract is asserted BEHAVIOURALLY here instead: opening a session that saved nothing must land
    on the DEFAULTS, never on what the previously-open session left in the key."""
    state = {}
    csf.restore_settings(state, {"trace_spacing": 4.75, "outline_color": "#123456"})
    assert csf.settings_in(state)["trace_spacing"] == 4.75
    for absent in (None, {}):
        csf.restore_settings(state, absent)          # a session with no cell_spectra_figure.json
        got = csf.settings_in(state)
        assert got["trace_spacing"] == csf.default_settings()["trace_spacing"], \
            f"the previous session's spacing survived a restore of {absent!r}"
        assert got["outline_color"] == csf.default_settings()["outline_color"]
        csf.restore_settings(state, {"trace_spacing": 4.75, "outline_color": "#123456"})


def test_the_json_round_trip_survives_the_session_file():
    """What the sidecar member actually carries: the settings out through to_json and back through
    from_json, annotation lines and all, with no field lost and no field invented."""
    settings = csf.sanitize({"trace_spacing": 1.1, "baseline_method": "airpls",
                             "annotation_lines": [{"wavenumber": 1655.0, "label": "amide I",
                                                   "color": "#595959", "substrate": False}]})
    back = csf.from_json(csf.to_json(settings))
    assert back == settings
    assert len(back["annotation_lines"]) == 1


#: Every default this feature ships, written out literally. This is the FREEZE: the GUI tree golden
#: (``src/gui_golden/results.tree.txt``) records each of these values as a widget state, so a default
#: changed here silently invalidates that file — and re-blessing it needs a real desktop, which the
#: fast suite has not got. Naming them in Python means a drifted default fails in seconds instead of
#: surfacing as an unexplained image diff on the machine that can re-bless.
FROZEN_DEFAULTS = {
    "ordering": "long_axis",
    "baseline_enabled": True, "baseline_method": "arpls", "baseline_lam_exponent": 6,
    "baseline_poly_order": 5, "baseline_asls_p": 0.01,
    "denoise_enabled": True, "sg_window": 9, "sg_polyorder": 3,
    "despike_enabled": True, "despike_threshold": 7.0,
    "subtract_blank": False, "scale_traces_to_ch": False,
    "display_from": 400.0, "display_to": 3100.0,
    "trace_spacing_mode": "uniform", "trace_spacing": 0.62,
    "trace_linewidth": 1.1, "distance_label_pt": 9,
    "trace_colormap": "viridis", "show_intensity_scale": True, "detailed_notes": False,
    "show_outline": True, "outline_thickness": 1.4, "outline_color": "#FFB000",
    "show_circles": True, "circle_means": "fit_accuracy", "circle_thickness": 1.0,
    "number_spots": True, "spot_marker_pt": 11.0,
    "show_scale_bar": True, "scale_bar_um": 10.0,
    "show_second_image": False, "second_image": "blue_fl",
    "gradient_interpolator": "", "gradient_center": 2934.0, "gradient_halfwidth": 50.0,
    "gradient_colormap": "viridis", "per_cell_levels": False, "fl_opacity": 70,
    "figure_width_in": 16.5, "figure_height_in": 0.0, "dpi": 300,
}


def test_the_defaults_are_frozen():
    """Field-for-field, with no field missing on either side, so a NEW field also has to be frozen."""
    got = csf.default_settings()
    got.pop("annotation_lines")
    assert set(got) == set(FROZEN_DEFAULTS), (
        "the settings record gained or lost a field; add it to FROZEN_DEFAULTS and re-bless the "
        f"Results tree golden. added={sorted(set(got) - set(FROZEN_DEFAULTS))} "
        f"removed={sorted(set(FROZEN_DEFAULTS) - set(got))}")
    assert got == FROZEN_DEFAULTS


def test_the_seeded_annotation_marks_are_frozen():
    """The prototype's seven marks, at the wavenumbers and in the two kinds the figure distinguishes.
    Cell bands and substrate bands must stay visually different: the two glass lines are the figure's
    "this cannot change chemically" control, and a reader who cannot tell them from the cell bands
    cannot use them as one."""
    lines = csf.default_annotation_lines()
    assert [ln["wavenumber"] for ln in lines] == [2934.0, 2850.0, 1655.0, 1450.0, 1300.0,
                                                 1097.0, 569.0]
    assert [ln["kind"] for ln in lines] == ["cell"] * 5 + ["substrate"] * 2
    cell_colors = {ln["color"] for ln in lines if ln["kind"] == "cell"}
    substrate_colors = {ln["color"] for ln in lines if ln["kind"] == "substrate"}
    assert len(cell_colors) == 1 and len(substrate_colors) == 1
    assert not (cell_colors & substrate_colors), "substrate marks must not look like cell marks"
    assert all(ln["show_label"] and ln["label"] for ln in lines)


# --------------------------------------------------------------------------------------------------
# What a moved amplitude ratio actually means — measured on the real bundle, not on this fixture
# --------------------------------------------------------------------------------------------------
def test_the_ratio_change_is_reported_with_the_per_trace_recovery_that_explains_it():
    """The across-trace C-H ratio is a ``max/min``, so it is dominated by the WEAKEST trace.

    Measured on four real cells of the A5 bundle with the shipped default (mean blank subtracted, arPLS
    1e6, Savitzky-Golay 9/3), processed-against-raw ratio change and per-trace correlation:

    ===========  =====  ======  ======  ======
    cell           211     790     994     737
    ratio change  +48.9%  +3.0%  +14.3%  +16.1%
    rho            0.9988  0.9997  0.9994  0.9984
    ===========  =====  ======  ======  ======

    Cell 211's ratio moves by half again while every trace is recovered at rho = 0.999, because its two
    weakest traces keep 66 % and 76 % of their raw height where its strongest keeps 99 % — a few counts
    lost off a 23-count minimum is a large change in a ratio and a small change in the figure. So the
    ratio alone cannot be read as "this figure distorted the amplitudes by 49 %", and the figure must
    not invite that reading: the per-trace correlation and the worst trace's recovery are reported with
    it. (The blueprint's own acceptance argument used exactly this rho.)

    Reproduced here on a synthetic block that attenuates only the weakest trace, so the test pins the
    MECHANISM rather than re-typing the four numbers above.
    """
    wn, X = synthetic_cell(6)
    keep = (wn >= 370.0) & (wn <= 3100.0)
    Y = X[:, keep].copy()
    weakest = int(np.argmin(csf.np.atleast_2d(Y)[:, 0] * 0 + [
        csf.ch_amplitude_ratio(wn[keep], Y[i:i + 1]) or 0 for i in range(Y.shape[0])]))
    from raman.analysis.substrate_confound import band_height
    heights = np.asarray(band_height(Y, wn[keep], csf.CH_BAND, csf.CH_FLANKS), dtype=float)
    weakest = int(np.argmin(heights))
    # take a third off ONLY the weakest trace's band, leaving every other trace untouched
    Y[weakest] = Y[weakest] - 0.33 * (Y[weakest] - np.median(Y[weakest]))

    flat = csf.flatness_of(wn[keep], Y, raw_wn=wn[keep], raw=X[:, keep])
    assert flat.ratio_change_pct is not None and flat.ratio_change_pct > 10.0, (
        f"the contrived attenuation did not move the ratio ({flat.ratio_change_pct}), so this test "
        "cannot be evidence about what a moved ratio means")
    assert flat.height_rho is not None and flat.height_rho > 0.99, (
        f"one attenuated trace out of six should leave the per-trace correlation high, got "
        f"{flat.height_rho}")
    assert flat.worst_height_recovery is not None and flat.worst_height_recovery < 0.9
    said = flat.note()
    assert f"{flat.ratio_change_pct:+.1f} %" in said
    assert "0.99" in said and "per-trace" in said.lower()


def test_the_recovery_is_absent_rather_than_invented_without_a_raw_block():
    """No raw block to compare against means the figure says nothing about recovery — never a 1.0 that
    would read as 'perfectly recovered'."""
    wn, X = synthetic_cell(4)
    keep = (wn >= 370.0) & (wn <= 3100.0)
    flat = csf.flatness_of(wn[keep], X[:, keep])
    assert flat.height_rho is None and flat.worst_height_recovery is None
    assert "per-trace" not in flat.note().lower()


def test_scaling_each_trace_to_its_own_band_names_the_traces_that_are_noise():
    """The mode is legitimate and the figure must say what it did to a trace whose band is a few counts.

    Measured over the 97 ten-point cells of the A5 bundle: the weakest trace of a cell has a median C-H
    SNR of 12.8 against the noise in the clean null window, a 5th percentile of 2.2 and a minimum of 1.3,
    and 12 of the 97 cells carry a trace under 3 sigma — where the divisor is 1.4-2.5 counts and the mode
    multiplies that trace up to 105x more than the strongest one in the same figure, drawing it at the same
    visual amplitude. ``assemble`` refused only a NON-POSITIVE height, which never happens: 0 of the 97
    cells were refused. So the figure names the trace instead.
    """
    wn, X = synthetic_cell(6)
    mask, pts = _cell_geometry(6)
    # One trace whose band is flattened to the noise floor, the others untouched: the fixture's noise is
    # 1.2 counts, so a band of ~2 counts is under 3 sigma.
    from raman.analysis.substrate_confound import band_height
    keep = (wn >= 370.0) & (wn <= 3100.0)
    weak = X.copy()
    k = int(np.argmin(np.asarray(band_height(weak[:, keep], wn[keep], csf.CH_BAND, csf.CH_FLANKS),
                                 dtype=float)))
    # The BANDS are attenuated and the noise is re-drawn at the fixture's own 1.2 counts, because
    # scaling the whole trace toward the background would scale the noise away with it and leave a
    # noiseless trace with a tiny band — which is not the case being guarded.
    rng = np.random.default_rng(11)
    base = _background()
    weak[k] = base + 0.015 * (X[k] - base) + rng.normal(0.0, 1.2, wn.size)

    got = csf.assemble(wavenumbers=wn, spectra=weak, sub_indices=list(range(6)),
                       settings={"scale_traces_to_ch": True}, positions=pts, mask=mask,
                       cell_id=790, well="A5")
    assert got.normalised is True
    said = " ".join(csf.figure_warnings(got))
    assert "DIVIDED BY ITS OWN C-H HEIGHT" in said, (
        f"the figure does not name the noise-level trace at all: {said}")
    assert "of the noise in 1900\u20132200" in said and "is noise, drawn at the same amplitude" in said
    # It names WHICH trace, in the numbering on the page, with its height, its SNR and how far it was
    # multiplied up — the three numbers a reader needs to discount that shape.
    import re
    named = re.search(r"trace (\d+) is ([\d.]+) counts at ([\d.]+)\u03c3 and was multiplied (\d+)x", said)
    assert named is not None, said
    assert 1 <= int(named.group(1)) <= got.n_traces
    assert float(named.group(2)) < 5.0 and float(named.group(3)) < csf.CH_NORM_MIN_SNR
    assert int(named.group(4)) > 5

    # The CONTROL: the same cell without that attenuation says nothing, so the sentence is a measurement
    # and not a label the mode always wears.
    fine = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(6)),
                        settings={"scale_traces_to_ch": True}, positions=pts, mask=mask)
    assert fine.normalised is True
    assert "DIVIDED BY ITS OWN C-H HEIGHT" not in " ".join(csf.figure_warnings(fine))
    # ...and the mode off says nothing either, however weak the trace.
    off = csf.assemble(wavenumbers=wn, spectra=weak, sub_indices=list(range(6)), positions=pts, mask=mask)
    assert "DIVIDED BY ITS OWN C-H HEIGHT" not in " ".join(csf.figure_warnings(off))


# --------------------------------------------------------------------------------------------------
# What the ordering coordinate keeps, and what it throws away
# --------------------------------------------------------------------------------------------------
def _blob_geometry(n_points=10):
    """A COMPACT cell with its points spread in two dimensions — the shape the long axis summarises
    badly. Deliberately not a circle: the axis is well defined (elongation ~1.5, the A5 blob's), which
    is the case the figure has to get right. A degenerate axis would be a different, easier defect.
    """
    H, W = 90, 90
    yy, xx = np.mgrid[0:H, 0:W]
    cy, cx = 45.0, 45.0
    t = np.deg2rad(-25.0)
    u = (xx - cx) * np.cos(t) + (yy - cy) * np.sin(t)
    v = -(xx - cx) * np.sin(t) + (yy - cy) * np.cos(t)
    mask = (u / 30.0) ** 2 + (v / 20.0) ** 2 <= 1.0
    rng = np.random.default_rng(7)
    a = rng.uniform(-24.0, 24.0, n_points)
    b = rng.uniform(-15.0, 15.0, n_points)
    pts = {i: (cx + a[i] * np.cos(t) - b[i] * np.sin(t), cy + a[i] * np.sin(t) + b[i] * np.cos(t))
           for i in range(n_points)}
    return mask, pts


def _ordered(mask, pts, **kw):
    return csf.order_points(mask, np.array([pts[i] for i in range(len(pts))]), **kw)


def test_the_ordering_says_how_much_of_the_points_spread_it_keeps_and_hides():
    """The projection onto one line is a SUMMARY, and the figure has to say how lossy it is.

    A spindle and a blob are ordered by the same code and produce stacks that look alike; only the
    numbers can tell them apart. So the shape record carries the mask's own elongation and its two axis
    spreads, plus — measured on the POINTS that were actually projected — the spread the coordinate
    keeps, the spread it discards, and the fraction of the total it reproduces.
    """
    spindle = _ordered(*_cell_geometry())
    blob = _ordered(*_blob_geometry())

    assert spindle.cell_shape.elongation > 2.5 > blob.cell_shape.elongation > 1.2
    # The mask's two spreads, and the elongation IS their ratio — one number, not two conventions.
    for got in (spindle, blob):
        assert got.cell_shape.long_sd / got.cell_shape.short_sd == pytest.approx(
            got.cell_shape.elongation, rel=1e-6)
    # kept**2 + discarded**2 is the points' total spread: the projection loses exactly the rest.
    for got in (spindle, blob):
        assert got.cell_shape.kept_fraction == pytest.approx(
            got.cell_shape.kept ** 2
            / (got.cell_shape.kept ** 2 + got.cell_shape.discarded ** 2), rel=1e-9)
    assert spindle.cell_shape.kept_fraction > 0.95, "ordering along a spindle keeps nearly everything"
    assert blob.cell_shape.kept_fraction < 0.85, "ordering along a blob's axis throws a lot away"
    assert blob.cell_shape.discarded > 2.0 * spindle.cell_shape.discarded

    # Every LENGTH is in the unit the distances are in. The mask's spreads are measured in image pixels
    # and the points' in whatever the scale justifies, so a figure drawn in micrometres would otherwise
    # print a cell "53.0 x 10.7" beside distances that ran to 154.6 of the same named unit.
    scaled = _ordered(*_blob_geometry(), um_per_px=2.0)
    assert scaled.units == "µm" and scaled.cell_shape.units == "µm"
    for field in ("long_sd", "short_sd", "long_extent", "short_extent", "kept", "discarded"):
        assert getattr(scaled.cell_shape, field) == pytest.approx(
            2.0 * getattr(blob.cell_shape, field), rel=1e-9), field
    # ...and the two RATIOS are unitless, so they do not move with the scale.
    assert scaled.cell_shape.elongation == pytest.approx(blob.cell_shape.elongation)
    assert scaled.cell_shape.kept_fraction == pytest.approx(blob.cell_shape.kept_fraction)


def test_a_weak_summary_is_named_by_the_adjacencies_it_cannot_support():
    """The defect is not the axis being undefined — it is the STACK implying proximity.

    Two traces next to each other in the stack read as neighbours in the cell. That reading is safe
    only when the separation the coordinate SHOWS is at least the separation it HIDES, which is a
    property of each adjacent pair and not of the cell as a whole. So the record names the pairs, and
    the spindle — whose axis summarises it well — has none.
    """
    spindle = _ordered(*_cell_geometry())
    blob_mask, blob_pts = _blob_geometry()
    blob = _ordered(blob_mask, blob_pts)
    assert spindle.cell_shape.n_pairs == blob.cell_shape.n_pairs == 9
    assert spindle.cell_shape.unsupported == ()
    assert len(blob.cell_shape.unsupported) >= 3
    assert not spindle.cell_shape.weak and blob.cell_shape.weak
    # Every named pair is adjacent in the stack, and the geometry it was named for is real — and every
    # pair NOT named passes the same test, so the predicate is not "whatever this cell happens to be".
    pts = np.array([blob_pts[i] for i in range(10)])[list(blob.order)]
    for k in range(blob.cell_shape.n_pairs):
        shown = float(blob.distance[k + 1] - blob.distance[k])
        true = float(np.linalg.norm(pts[k + 1] - pts[k]))
        hidden = np.sqrt(max(0.0, true ** 2 - shown ** 2))
        assert (hidden > shown) == (k in blob.cell_shape.unsupported)


def test_the_radial_ordering_hides_more_adjacency_than_the_long_axis_one():
    """Why a compact cell is NOT quietly re-ordered by radius instead.

    Radius from the centroid discards the whole angle, so two points on opposite sides of the cell get
    the same coordinate. Switching the default for compact cells would therefore trade a coordinate
    that hides one direction for one that hides every direction — measured here on the same blob.
    """
    mask, pts = _blob_geometry()
    along = _ordered(mask, pts, mode=csf.ORDER_LONG_AXIS)
    radial = _ordered(mask, pts, mode=csf.ORDER_RADIAL)
    assert len(radial.cell_shape.unsupported) > len(along.cell_shape.unsupported)
    assert radial.cell_shape.discarded > along.cell_shape.discarded
    assert radial.cell_shape.elongation == pytest.approx(along.cell_shape.elongation)


def test_the_axis_direction_carries_a_measured_stability_not_an_assumption():
    """A weak summary is not a wobbly axis, and the figure must not let the two be confused.

    The blob's long axis is stable to a couple of degrees — resampling its own mask pixels barely moves
    it — while the coordinate it defines still throws most of the cell away. Both numbers are measured
    and both are reported, so "weak summary" cannot be read as "the axis could not be found".
    """
    spindle = _ordered(*_cell_geometry())
    blob_mask, blob_pts = _blob_geometry()
    blob = _ordered(blob_mask, blob_pts)
    for got in (spindle, blob):
        assert 0.0 < got.cell_shape.axis_ci_deg < 5.0
    assert blob.cell_shape.weak, "the blob's axis is well determined; it is the SUMMARY that is weak"
    assert blob.cell_shape.axis_ci_deg > spindle.cell_shape.axis_ci_deg
    # Seeded, so the same cell measures the same on every redraw and the figure never renumbers.
    assert _ordered(blob_mask, blob_pts).cell_shape.axis_ci_deg == blob.cell_shape.axis_ci_deg
    # The radial mode does not project onto the axis, but it reports the same measured cell shape:
    # a reader must be able to tell a spindle from a blob whichever coordinate was picked.
    radial = _ordered(blob_mask, blob_pts, mode=csf.ORDER_RADIAL)
    assert radial.cell_shape.axis_ci_deg == blob.cell_shape.axis_ci_deg


def test_the_off_axis_coordinate_travels_with_the_distance():
    """The discarded coordinate, per point, in the stack's own order — so a tie can be broken."""
    mask, pts = _blob_geometry()
    got = _ordered(mask, pts, um_per_px=2.0)
    assert got.offaxis.shape == got.distance.shape
    assert got.offaxis_units == "µm" and "across" in got.offaxis_words
    # kept and discarded are the two coordinates of the SAME rotation of the same points.
    assert float(np.std(got.distance)) == pytest.approx(got.cell_shape.kept, rel=1e-9)
    assert float(np.std(got.offaxis)) == pytest.approx(got.cell_shape.discarded, rel=1e-9)
    ordered = np.array([pts[i] for i in range(10)])[list(got.order)] * 2.0
    assert np.allclose(np.hypot(got.distance - got.distance.mean(),
                                got.offaxis - got.offaxis.mean()),
                       np.linalg.norm(ordered - ordered.mean(axis=0), axis=1))
    radial = _ordered(mask, pts, um_per_px=2.0, mode=csf.ORDER_RADIAL)
    assert radial.offaxis_units == "°" and "bearing" in radial.offaxis_words


def _blob_assemble(settings=None, n_points=10):
    wn, X = synthetic_cell(n_points)
    mask, pts = _blob_geometry(n_points)
    return csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(n_points)),
                        settings=settings, positions=pts, mask=mask, cell_id=860, well="A5")


def _blob_panel(n_points=10):
    mask, _pts = _blob_geometry(n_points)
    ys, xs = np.nonzero(mask)
    y0, y1 = int(ys.min()) - 4, int(ys.max()) + 5
    x0, x1 = int(xs.min()) - 4, int(xs.max()) + 5
    rng = np.random.default_rng(12)
    image = 0.35 + 0.1 * rng.random((y1 - y0, x1 - x0)) + 0.4 * mask[y0:y1, x0:x1]
    return csf.CellPanel(image=image, origin=(x0, y0), outline=None, title="Bright field")


def test_every_distance_label_carries_the_coordinate_the_ordering_discarded():
    """The number beside a trace says where the point is along the cell. On its own it says nothing
    about where the point is ACROSS the cell, which is the dimension the projection threw away — so the
    label carries both, in the stack's own order, in the modes' own units."""
    got = _blob_assemble()
    fig = csf.render(got, panel=_blob_panel())
    _img, ax = _axes(fig)
    labels = [t.get_text().strip() for t in ax.texts
              if str(t.get_label()).startswith("distance ")]
    assert len(labels) == got.n_traces
    for k, text in enumerate(labels):
        # The SPOT NUMBER first. It is the only thing joining a numbered dot on the bright field to a
        # trace in the stack, and before the 2026-09-25 review nothing on the page carried it: the link
        # was colour alone, 13 CIE76 units between adjacent traces across three thousand pixels of
        # canvas, and the caption named "trace 6" by a number that appeared nowhere on the stack.
        assert text.startswith(f"{k + 1}   {float(got.order.distance[k]):.1f} pixels")
        assert f"across {float(got.order.offaxis[k]):+.1f}" in text

    radial = _blob_assemble({"ordering": csf.ORDER_RADIAL})
    rfig = csf.render(radial, panel=_blob_panel())
    rlabels = [t.get_text().strip() for t in _axes(rfig)[1].texts
               if str(t.get_label()).startswith("distance ")]
    assert all("bearing" in t and "°" in t for t in rlabels)


def test_two_traces_reading_the_same_number_are_broken_apart_and_told_how_far_apart_they_are():
    """A tie must never be silent.

    Cell 860 of A5 printed "32.7 µm" beside two traces 42.3 µm apart in the cell, stacked touching, and
    nothing on the page said so. The tie is detected off the FORMATTED label — the thing the reader
    actually compares — so the mark can never disagree with what is printed, and the rule that separates
    the pair states the real distance between the two points.
    """
    mask, pts = _blob_geometry(4)
    axis = np.asarray(csf.long_axis_of_mask(mask)[1], dtype=float)
    perp = np.array([-axis[1], axis[0]])
    centre = np.array([45.0, 45.0])
    # Two points at the SAME long-axis coordinate, far apart across it — the A5 tie, by construction.
    tied = {0: tuple(centre - 20.0 * axis), 1: tuple(centre + 16.0 * perp),
            2: tuple(centre - 16.0 * perp), 3: tuple(centre + 20.0 * axis)}
    wn, X = synthetic_cell(4)
    got = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=[0, 1, 2, 3], positions=tied,
                       mask=mask, cell_id=860)
    assert csf.tied_pairs(got.order) == (1,), "the middle two traces read the same number"
    fig = csf.render(got, panel=_blob_panel(4))
    _img, ax = _axes(fig)
    rules = [ln for ln in ax.lines if str(ln.get_label()).startswith("tie ")]
    assert len(rules) == 1
    _x, y = rules[0].get_data()
    assert np.allclose(y, 0.5 * (got.offsets[1] + got.offsets[2]))
    apart = float(np.linalg.norm(np.asarray(tied[1]) - np.asarray(tied[2])))
    notes = [t.get_text() for t in ax.texts if str(t.get_label()).startswith("tie ")]
    assert len(notes) == 1 and f"{apart:.1f}" in notes[0] and "apart" in notes[0]
    # A stack with no tie draws no rule, so the mark means something when it is there.
    assert not [ln for ln in _axes(csf.render(_assemble(), panel=_panel()))[1].lines
                if str(ln.get_label()).startswith("tie ")]


def test_the_figure_states_the_cell_shape_and_says_when_the_ordering_is_a_weak_summary():
    """The numbers that tell a spindle from a blob are ON the figure, and the warning is in the same
    place as the claim it qualifies — not buried in the caption."""
    spindle = csf.render(_assemble(), panel=_panel())
    blob = csf.render(_blob_assemble(), panel=_blob_panel())
    texts = {"spindle": [t.get_text() for t in spindle.texts if str(t.get_label()) == "shape"],
             "blob": [t.get_text() for t in blob.texts if str(t.get_label()) == "shape"]}
    assert len(texts["spindle"]) == len(texts["blob"]) == 1
    for which, body in texts.items():
        assert "Cell shape" in body[0] and ":1" in body[0] and "±" in body[0]
        assert "reproduces" in body[0] and "hides" in body[0]
        # Every quantity says what KIND it is. Three different things were printed under one word
        # "spread" and their numbers did not reconcile under any linear reading.
        assert "standard deviation" in body[0] and "full extent" in body[0]
        assert "variance" in body[0]
    assert "WEAK SUMMARY" in texts["blob"][0]
    assert "WEAK SUMMARY" not in texts["spindle"][0]


def test_a_trace_whose_baseline_did_not_converge_is_marked_on_the_trace(monkeypatch):
    """A failed fit is a property of ONE trace and has to be visible on that trace.

    The count alone ("1 of 10 baseline fits did not converge") sat in a wall of caption text and named
    nobody, so every trace on the page carried the suspicion and none carried the mark. The line itself
    is dashed, its own label says so, and the sidecar names the sub-index — three places, one source.
    """
    import raman.imaging.preprocess as pp
    real = pp.RamanPreprocessor._stages

    def _fake(self, X):
        out = real(self, X)
        self.last_baseline_nonconverged_rows_ = (0, 2)
        self.last_baseline_nonconverged_ = 2
        return out

    monkeypatch.setattr(pp.RamanPreprocessor, "_stages", _fake)
    # The BLOB, whose points do not arrive in stacking order — on a cell whose order is the identity a
    # preprocessor row index and a stack row index agree by accident and the mapping below is untested.
    got = _blob_assemble()
    assert got.order.order != tuple(range(got.n_traces)), "this fixture must reorder its traces"
    # The rows are reported in the STACK's order, not the order the spectra were supplied in.
    supplied = [got.order.order.index(i) for i in (0, 2)]
    assert got.nonconverged_rows == tuple(sorted(supplied)) != (0, 2)
    assert got.baseline_nonconverged == 2
    fig = csf.render(got, panel=_blob_panel())
    _img, ax = _axes(fig)
    traces = _lines(ax, "trace ")
    dashed = [k for k, ln in enumerate(traces) if ln.get_linestyle() not in ("-", "solid")]
    assert tuple(dashed) == got.nonconverged_rows
    marked = [k for k, text in enumerate(t.get_text() for t in ax.texts
                                         if str(t.get_label()).startswith("distance "))
              if csf.NONCONVERGED_MARK in text]
    assert tuple(marked) == got.nonconverged_rows, "the mark is on the traces that failed"
    # The symbol is not self-explanatory, so its key is printed once, on the figure — in the
    # caption directly under the stack, not in the block above the title at the far corner of the page
    # (8.89 in away on the shipped export, which is what the 2026-09-25 review measured).
    said = [n for n in csf.figure_warnings(got) if "did not converge" in n]
    assert len(said) == 1 and said[0].startswith(csf.NONCONVERGED_MARK), said
    caption = [x.get_text() for x in fig.texts if str(x.get_label()) == "caption"]
    assert len(caption) == 1 and "did not converge" in caption[0]
    assert "did not converge" not in " ".join(
        x.get_text() for x in fig.texts if str(x.get_label()) == "shape")
    rows = dict(got.provenance_rows())
    assert rows["baseline_nonconverged_rows"] == "2"
    assert rows["baseline_nonconverged_sub_indices"] == ",".join(
        str(got.sub_indices[k]) for k in got.nonconverged_rows)


def test_a_figure_whose_every_baseline_failed_is_refused(monkeypatch):
    """The one refusal: with no converged trace left there is nothing to read the others against.

    A figure with SOME failures keeps them — refusing would delete nine good traces for one bad one, and
    the mark plus the sidecar is what the operator needs. A figure with NO good trace is not a
    measurement of anything, and its bands came entirely from a solver that stopped at max_iter.
    """
    import raman.imaging.preprocess as pp
    real = pp.RamanPreprocessor._stages

    def _all_fail(self, X):
        out = real(self, X)
        self.last_baseline_nonconverged_rows_ = tuple(range(out.shape[0]))
        self.last_baseline_nonconverged_ = out.shape[0]
        return out

    monkeypatch.setattr(pp.RamanPreprocessor, "_stages", _all_fail)
    with pytest.raises(csf.CellFigureRefusal) as excinfo:
        _assemble()
    assert "did not converge" in str(excinfo.value) and "10" in str(excinfo.value)


def test_the_shape_and_the_tie_reach_the_provenance_table():
    """Every number the figure prints is in the table beside it, so a reader can check the page."""
    rows = dict(_blob_assemble().provenance_rows())
    shape = _blob_assemble().order.cell_shape
    assert rows["cell_elongation"] == f"{shape.elongation:.4g}"
    assert rows["mask_sd_long"] == f"{shape.long_sd:.4g}"
    assert rows["mask_sd_short"] == f"{shape.short_sd:.4g}"
    assert rows["mask_extent_long"] == f"{shape.long_extent:.4g}"
    assert rows["mask_extent_short"] == f"{shape.short_extent:.4g}"
    # The names say WHICH quantity, because "spread" read as a length beside a distance column that is
    # a full range, and the two differ by a factor of 2.3-2.9 on the two A5 cells.
    assert "mask_spread_long" not in rows and "mask_spread_short" not in rows
    assert rows["long_axis_direction_ci_deg"] == f"{shape.axis_ci_deg:.4g}"
    assert rows["ordering_spread_kept"] == f"{shape.kept:.4g}"
    assert rows["ordering_spread_discarded"] == f"{shape.discarded:.4g}"
    assert rows["ordering_spread_kept_fraction"] == f"{shape.kept_fraction:.4g}"
    assert rows["ordering_unsupported_adjacent_pairs"] == f"{len(shape.unsupported)}/{shape.n_pairs}"
    assert rows["ordering_is_a_weak_summary"] == str(bool(shape.weak))


# --------------------------------------------------------------------------------------------------
# The page itself: what a reader can see, measured on the RENDERED canvas
# --------------------------------------------------------------------------------------------------
def _rendered(fig):
    """``(renderer, cell axes, stack axes)`` after a real draw, so every bbox below is in DISPLAY
    coordinates. An artist-level assertion cannot see a caption printed over an axis tick label: both
    artists exist, both carry the right text, and the picture is unreadable."""
    fig.canvas.draw()
    return fig.canvas.get_renderer(), fig.axes[0], fig.axes[1]


def _overlap(a, b):
    """The width and height of the intersection of two display-coordinate boxes, or ``None``."""
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    return (w, h) if (w > 0 and h > 0) else None


def _labelled(fig, ax, prefix):
    return [t for t in list(ax.texts) + list(fig.texts) if str(t.get_label()).startswith(prefix)]


def test_the_caption_is_short_by_default_and_the_long_form_is_behind_a_checkbox():
    """A short DESCRIPTION on the page, the rest behind Detailed Notes, and the short form must SAY
    that it is withholding them and how many — a caption that silently drops its own limits is worse
    than a long one, because the reader cannot tell it is incomplete.

    What Detailed Notes may NOT hold back is a warning. The 2026-09-25 review found the amplitude
    caveat, the coverslip statement and the band-cost measurement all behind the off-by-default
    checkbox with the reassuring halves of the same sentences still printed, so the ceiling is now on
    description only and the withheld count excludes the warnings the short form prints.
    """
    assert csf.default_settings()["detailed_notes"] is False
    got = _assemble()
    circle = csf.circle_spec(got.settings, got.scale)
    short = csf.caption_for(got, circle, panel=_panel())
    warnings = list(csf.figure_warnings(got))
    assert len(short) - len(warnings) <= csf.SHORT_CAPTION_MAX, (
        f"the default caption carries {len(short) - len(warnings)} descriptive sentences: "
        + " | ".join(short))
    long = csf.caption_for(_assemble({"detailed_notes": True}), circle, panel=_panel())
    assert len(long) > len(short), "Detailed Notes prints no more than the short form"
    withheld = len(long) - len(warnings) - (csf.SHORT_CAPTION_MAX - 1)
    assert any(str(withheld) in line and "Detailed Notes" in line for line in short), (
        "the short caption does not say how many sentences it is withholding: " + " | ".join(short))
    # The two sentences a background-removed figure cannot be read without stay in the SHORT form.
    assert "BACKGROUND REMOVED" in " ".join(short)
    assert "Pixel size" in " ".join(short), "the short caption drops the pixel size"
    # ...and so does EVERY warning, verbatim.
    assert warnings, "this fixture carries no warning, so the guard below measures nothing"
    for said in warnings:
        assert said in short, "Detailed Notes is holding back a warning: " + said


def test_no_caption_can_land_on_the_axis():
    """The defect this suite could not see: in both shipped exports the caption printed straight through
    the "500" and "1000" tick labels and through the axis title.

    The space is reserved from the caption's MEASURED height, so the guard is run with a caption long
    enough to reach the axis under any constant — thirty notes, which is well past the wrapped 17 lines
    that broke the real export.
    """
    fat = _assemble({"detailed_notes": True})
    fat.notes = tuple(f"note {i}: " + "padding " * 10 for i in range(10))
    for width in (16.5, 7.0):
        fat.settings["figure_width_in"] = width
        fig = csf.render(fat, panel=_panel())
        rend, _cell, ax = _rendered(fig)
        caption = [t for t in fig.texts if str(t.get_label()) == "caption"]
        assert caption, "the caption is not labelled, so this guard cannot find it"
        below = [("xlabel", ax.xaxis.label)] + [
            ("tick " + t.get_text(), t) for t in ax.get_xticklabels() if t.get_text()]
        hits = [(name, _overlap(caption[0].get_window_extent(rend), t.get_window_extent(rend)))
                for name, t in below]
        printed_over = [name for name, ov in hits if ov]
        assert not printed_over, (
            f"at {width} in the caption is printed over {printed_over}")
        box = caption[0].get_window_extent(rend)
        assert box.x1 <= fig.bbox.width + 0.5 and box.x0 >= -0.5 and box.y0 >= -0.5, (
            f"at {width} in the caption runs off the canvas: {box}")


def test_the_bright_field_fills_the_height_the_figure_gives_it():
    """The lower-left quadrant of both shipped exports was blank: the image column was sized by a
    constant width ratio, so an aspect-locked image shrank to a third of the row's height and floated
    in the middle of it.

    The column is sized from the image's MEASURED aspect instead, so the drawn image either fills the
    height it is given or has hit the width cap that keeps the stack a spectrum.
    """
    rng = np.random.default_rng(5)
    for shape in ((40, 90), (90, 40)):
        # No outline: the sizing rule follows the axes' DATA limits, and a ring that overhangs the
        # window is a different (also real) case — here the question is only whether a wide image and a
        # tall image both end up filling the height the row gives them.
        panel = csf.CellPanel(image=rng.random(shape), title="Bright field")
        fig = csf.render(_assemble(), panel=panel)
        rend, cell, ax = _rendered(fig)
        image = cell.images[0].get_window_extent(rend)
        row = ax.get_position()
        room_h = row.height * float(fig.bbox.height)
        # The gutter between the image column and the stack is MEASURED off the drawn page, not
        # reconstructed from `PANEL_GAP_PT`: it is the wider of that constant and the rendered intensity
        # label, which hangs in it (see `test_the_intensity_label_clears_the_bright_field_panel_beside_it`).
        inner = ((row.x1 - cell.get_position(original=True).x0)
                 - (row.x0 - cell.get_position(original=True).x1)) * float(fig.bbox.width)
        capped = image.width >= csf.MAX_CELL_PANEL_FRACTION * inner - 2.0
        assert image.height >= 0.97 * room_h or capped, (
            f"a {shape[1]}x{shape[0]} image fills {image.height / room_h:.2f} of the height it was "
            f"given and did not hit the width cap")
        assert cell.get_position().width <= csf.MAX_CELL_PANEL_FRACTION * (
            ax.get_position().width + cell.get_position().width) + 1e-9, (
            "the bright field was grown past the cap that keeps the stack a spectrum")
    # The outline shares these axes and reaches past the image window, so the axes' DATA span — not the
    # array's shape — is what `aspect="equal"` holds. Sized off the array, the panel comes up short by
    # exactly what the ring overhangs, which is the dead space this is all about.
    fig = csf.render(_assemble(), panel=_panel())
    rend, cell, ax = _rendered(fig)
    drawn = cell.get_position().height * float(fig.bbox.height)
    room = ax.get_position().height * float(fig.bbox.height)
    inner = ((ax.get_position().x1 - cell.get_position(original=True).x0)
             - (ax.get_position().x0 - cell.get_position(original=True).x1)) * float(fig.bbox.width)
    assert (drawn >= 0.97 * room
            or cell.get_position().width * fig.bbox.width
            >= csf.MAX_CELL_PANEL_FRACTION * inner - 2.0), (
        f"with an outline overhanging the image the panel fills {drawn / room:.2f} of its row")


def test_the_two_c_h_band_labels_do_not_print_over_each_other():
    """2850 and 2934 cm-1 are 84 cm-1 apart on a 2700 cm-1 axis, so their rotated labels touch at a
    single-column width. Only a pair that MEASURES as overlapping is moved, so the other five marks
    stay where the operator put them."""
    for width in (16.5, 7.0):
        fig = csf.render(_assemble({"figure_width_in": width}), panel=_panel())
        rend, _cell, ax = _rendered(fig)
        marks = {t.get_text().strip(): t.get_window_extent(rend)
                 for t in ax.texts if str(t.get_label()).startswith("mark label ")}
        assert "C-H stretch" in marks and "CH₂ stretch" in marks, sorted(marks)
        assert _overlap(marks["C-H stretch"], marks["CH₂ stretch"]) is None, (
            f"at {width} in the two C-H band labels overprint each other")
        assert _overlap(marks["Amide I"], marks["CH₂ bend"]) is None
        # The pair that does NOT overlap is left alone: all five cell marks still hang from one line.
        untouched = [t.get_position()[1] for t in ax.texts
                     if str(t.get_label()).startswith("mark label ")
                     and t.get_text().strip() in ("Amide I", "CH₂ bend", "Amide III")]
        assert len(set(round(y, 6) for y in untouched)) == 1, (
            "marks that do not collide were moved anyway")


def test_the_figure_carries_an_intensity_scale_in_counts():
    """The y axis has a label and no ticks and the traces are offset, so without a bar a reader cannot
    say how big any band is — on a figure whose whole purpose is amplitude.

    The bar's length is read off the DATA, so a cell with twice the amplitude gets a bar that states
    twice as many counts, and the bar's drawn length equals the counts it claims.
    """
    got = _assemble()
    fig = csf.render(got, panel=_panel())
    rend, _cell, ax = _rendered(fig)
    bar = [ln for ln in ax.lines if str(ln.get_label()) == "intensity bar"]
    assert bar, "there is no intensity scale bar on the figure"
    ys = np.asarray(bar[0].get_ydata(), dtype=float)
    drawn = float(ys.max() - ys.min())
    text = _labelled(fig, ax, "intensity label")
    assert text, "the intensity bar carries no number"
    said = text[0].get_text()
    assert "counts" in said, said
    counts = float(said.split()[0])
    assert abs(drawn - counts) < 1e-6 * max(1.0, counts), (
        f"the bar is drawn {drawn:.3f} counts long and says {counts:.3f}")
    # Sized from the data, not a constant: double the amplitude, and the bar states more counts.
    wn, X = synthetic_cell()
    mask, pts = _cell_geometry(10)
    big = csf.assemble(wavenumbers=wn, spectra=(X - X.min()) * 8.0 + X.min(),
                       sub_indices=list(range(10)), positions=pts, mask=mask, cell_id=790)
    fig2 = csf.render(big, panel=_panel())
    rend2, _c2, ax2 = _rendered(fig2)
    bigger = float(_labelled(fig2, ax2, "intensity label")[0].get_text().split()[0])
    assert bigger > counts, f"the bar states {bigger} counts on data {8}x taller than {counts}"
    # And it sits in RESERVED space: the whole bar is below the lowest point any trace reaches, in
    # data coordinates. The display-coordinate check alone compares the bar with each trace's whole
    # path bbox, which is the full width of the axes and passes for a bar tucked into a quiet stretch
    # of a trace that it is in fact drawn across.
    floor = min(float(np.asarray(ln.get_ydata(), dtype=float).min()) for ln in ax.lines
                if str(ln.get_label()).startswith("trace "))
    assert ys.max() < floor, (
        f"the bar reaches {ys.max():.1f} counts and the lowest trace point is {floor:.1f}: the bar is "
        "drawn through the data rather than in room reserved for it")
    box = bar[0].get_window_extent(rend)
    for line in ax.lines:
        if str(line.get_label()).startswith("trace "):
            assert _overlap(box, line.get_window_extent(rend)) is None, (
                f"the intensity bar is drawn over {line.get_label()}")


def test_both_panels_are_framed_the_same_way():
    """The bright field was boxed in black and the stack was not, so the two halves of one figure read
    as two figures. Whatever the frame is, both axes wear it."""
    fig = csf.render(_assemble(), panel=_panel())
    cell, ax = fig.axes[0], fig.axes[1]
    assert (sorted(k for k, s in ax.spines.items() if s.get_visible())
            == sorted(k for k, s in cell.spines.items() if s.get_visible())), (
        "the spectra panel and the bright-field panel are framed differently")
    assert len([k for k, s in ax.spines.items() if s.get_visible()]) == 4


def test_the_blank_is_not_subtracted_by_default_and_the_default_says_what_it_costs():
    """Herb: "I dont want you performing spectra subtraction by default for these figures."

    The control stays — a cell-only figure is legitimate — but the DEFAULT is off, and the figure only
    claims the subtraction when it actually happened.
    """
    assert csf.default_settings()["subtract_blank"] is False
    wn, X = synthetic_cell()
    blank = X.mean(axis=0)
    mask, pts = _cell_geometry(10)

    def _with(settings):
        return csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(10)),
                            settings=settings, blank=blank, positions=pts, mask=mask, cell_id=790)

    off = _with(None)
    assert off.blank_subtracted is False, (
        "a blank was supplied and the default subtracted it anyway")
    assert "MEAN BLANK" not in " ".join(csf.figure_warnings(off))
    on = _with({"subtract_blank": True, "detailed_notes": True})
    assert on.blank_subtracted is True
    assert "MEAN BLANK" in " ".join(csf.figure_warnings(on))
    # The measured cost of the choice, so the control can state it: the blank carries the coverslip's
    # own glass bands, and subtracting it takes them with it.
    def _at(got, centre):
        sel = np.abs(np.asarray(got.wavenumbers) - centre) <= 10.0
        return float(np.median(np.asarray(got.traces)[:, sel].mean(axis=1)))
    assert _at(off, 1097.0) > _at(on, 1097.0), (
        "subtracting the blank did not lower the 1097 glass band on this fixture, so the cost the "
        "control quotes is not the cost this code produces")


def test_the_heading_stays_on_the_page_at_a_single_column_width():
    """At 7 inches the heading is about twice the width of the axes, and it ran off the right edge of
    the canvas mid-word. Wrapped to the axes width, MEASURED, and the block above it is pushed up by the
    height the wrapped heading takes so the two cannot collide."""
    for width, want_lines in ((16.5, 1), (7.0, 2)):
        fig = csf.render(_assemble({"figure_width_in": width}), panel=_panel())
        rend, _cell, ax = _rendered(fig)
        title = ax._left_title
        assert title.get_text(), "the heading is not the left title any more"
        box = title.get_window_extent(rend)
        assert box.x1 <= fig.bbox.width + 0.5 and box.y1 <= fig.bbox.height + 0.5, (
            f"at {width} in the heading runs off the canvas: {box}")
        assert box.width <= ax.get_position().width * fig.bbox.width + 2.0, (
            f"at {width} in the heading is wider than the axes it titles")
        assert len(title.get_text().splitlines()) >= want_lines
        shape = [t for t in fig.texts if str(t.get_label()) == "shape"]
        assert not (shape and _overlap(box, shape[0].get_window_extent(rend))), (
            "the heading and the shape block are printed over each other")


def test_the_tie_note_does_not_erase_the_traces_it_separates():
    """The tie is marked, and NOTHING the marking draws destroys trace ink.

    This guard replaces one that measured the wrong thing. The note used to sit in the gap the stack
    step leaves between the two tied traces, on an opaque white patch, and the old assertion counted
    trace-coloured pixels VISIBLE inside the note's box and required zero. Zero was the defect: the
    patch had painted them out. Measured on the real cell 860 of A5, it destroyed 908 trace-coloured
    pixels at the shipped 16.5-inch width and 751 at a 7-inch column — a band 23 % of the plot wide,
    cut through both glass peaks of the upper tied trace and both ascending flanks of the lower one.

    So this asks the opposite question, by INK-OVER-INK: render the page, hide every artist the tie
    drew, render again, and ask what colour the pixels that changed used to be. Any trace-coloured
    pixel among them is ink the tie marking destroyed. A colour count inside a box cannot tell "no data
    here" from "data painted over"; this can.
    """
    from matplotlib.colors import to_rgb
    mask, pts = _blob_geometry(4)
    axis = np.asarray(csf.long_axis_of_mask(mask)[1], dtype=float)
    perp = np.array([-axis[1], axis[0]])
    centre = np.array([45.0, 45.0])
    tied = {0: tuple(centre - 20.0 * axis), 1: tuple(centre + 16.0 * perp),
            2: tuple(centre - 16.0 * perp), 3: tuple(centre + 20.0 * axis)}
    wn, X = synthetic_cell(4)
    got = csf.assemble(wavenumbers=wn, spectra=X, sub_indices=[0, 1, 2, 3], positions=tied,
                       mask=mask, cell_id=860, settings={"trace_spacing": 0.02})
    assert csf.tied_pairs(got.order) == (1,), "the fixture no longer has the tie it is built on"
    fig = csf.render(got, panel=_blob_panel(4))
    _rend, _cell, ax = _rendered(fig)

    def _trace_ink(frame, tol):
        """Pixels of the PLOT that are trace-coloured, to ``tol``.

        Inside the axes only. The right-hand distance labels are drawn in their own trace's colour out
        in the margin, and at the near-zero stack spacing this fixture uses they pile up on each other
        there — counting them as "trace ink" would make any margin annotation look like damage to
        the data. The traces themselves are clipped to the axes, so the axes box is exactly where the
        question is asked.
        """
        got = np.zeros(frame.shape[:2], bool)
        for line in ax.lines:
            if str(line.get_label()).startswith("trace "):
                rgb = np.array([round(255 * v) for v in to_rgb(line.get_color())])
                got |= np.abs(frame - rgb).sum(axis=2) < tol
        box = ax.get_window_extent(fig.canvas.get_renderer())
        plot = np.zeros(frame.shape[:2], bool)
        top = int(frame.shape[0] - box.y1)
        plot[max(0, top):int(frame.shape[0] - box.y0), int(box.x0):int(box.x1)] = True
        return got & plot

    def _ink_destroyed(artists):
        """Trace pixels that ``artists`` painted OUT — hide them, redraw, and compare.

        Asymmetric tolerances on purpose. Drawing anything BEHIND a trace (the tie rule sits at
        ``zorder`` 2 against the traces' 3, as do the annotation marks) re-tints the trace's
        anti-aliased fringe, and a symmetric "any pixel changed" count reads those thousand-odd fringe
        pixels as damage. So a pixel counts only if it was in the SOLID core of a trace without the
        artist (tol 20) and is not recognisably trace-coloured at all with it (tol 60) — which is
        what painting a white ground over a line does, and what tinting a fringe does not.
        """
        fig.canvas.draw()
        on = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].astype(int).copy()
        was = [a.get_visible() for a in artists]
        for a in artists:
            a.set_visible(False)
        fig.canvas.draw()
        off = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].astype(int).copy()
        for a, v in zip(artists, was):
            a.set_visible(v)
        return int((_trace_ink(off, 20) & ~_trace_ink(on, 60)).sum())

    tie_art = [a for a in list(ax.texts) + list(ax.lines)
               if str(a.get_label()).startswith(("tie ", "tie note "))]
    assert tie_art, "nothing marks the tie at all"
    assert _ink_destroyed(tie_art) == 0, (
        "the tie marking paints over the traces it exists to separate")

    # ...and the tie is NOT silent: a rule across the stack, a tag naming the REAL separation, and two
    # labels a reader can tell apart by their leading spot numbers.
    tag = [t for t in ax.texts if str(t.get_label()).startswith("tie note ")]
    assert len(tag) == 1 and "apart" in tag[0].get_text()
    apart = csf.tie_separations(got)[1]
    assert f"{apart:.1f}" in tag[0].get_text() and apart > 10.0
    assert [ln for ln in ax.lines if str(ln.get_label()) == "tie 1"], "no rule separates the pair"
    labels = [t.get_text().strip() for t in ax.texts
              if str(t.get_label()).startswith("distance ")]
    assert labels[1] != labels[2] and labels[1].startswith("2") and labels[2].startswith("3")

    # THE MUTATION CONTROL, run last on the same figure: put the old design back — the note inside
    # the axes, in the gap, on an opaque white ground — and the measurement above must go RED.
    y = 0.5 * (float(got.offsets[1]) + float(got.offsets[2]))
    bad = ax.text(float(got.settings["display_from"]), y, " both traces read the same distance",
                  va="bottom", ha="left", zorder=4, fontsize=7,
                  bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.0}, label="tie 1")
    assert _ink_destroyed([bad]) > 0, (
        "an opaque note drawn straight across the tied traces destroyed no trace ink, so the guard "
        "above measured nothing; rebuild the fixture so the tie falls where two traces nearly touch")


# --------------------------------------------------------------------------------------------------
# What the marks stand on, and what the caption may not hold back (2026-09-25 review)
# --------------------------------------------------------------------------------------------------
def _flank_cell(n_points=10, seed=5):
    """A cell whose C-H envelope carries NO resolved band at 2850 and whose 1300 is pure noise.

    Both failure modes at once, and they are different: 2850 is a monotone flank with a perfectly good
    signal level on it (the seeded "CH2 stretch" mark on both A5 cells), and 1300 is a resolved-looking
    wiggle down in the noise (the seeded "Amide III" mark there). A test with only one of them passes a
    gate that catches only the other.
    """
    rng = np.random.default_rng(seed)
    wn = WN
    rows = []
    for k in range(n_points):
        y = _background().copy()
        y += (120.0 - 8.0 * k) * np.exp(-0.5 * ((wn - 2934.0) / 45.0) ** 2)   # the real C-H band
        y += 60.0 * np.exp(-0.5 * ((wn - 1655.0) / 25.0) ** 2)                # a real fingerprint band
        y += rng.normal(0.0, 1.2, wn.size)
        rows.append(y)
    return wn, np.asarray(rows)


def _flank_assemble(settings=None, n_points=10):
    wn, X = _flank_cell(n_points)
    mask, pts = _cell_geometry(n_points)
    return csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(n_points)),
                        settings=settings, positions=pts, mask=mask, cell_id=550, well="A5")


def test_a_mark_this_cell_does_not_support_is_drawn_differently_and_named():
    """A mark is a CLAIM the figure makes, and a reader cannot measure it off the picture.

    Before the 2026-09-25 review every seeded mark was drawn identically. Measured on the real A5
    bundle: the "CH2 stretch" mark at 2850 has an interior local maximum within 25 cm-1 on 1 of 10
    traces (cell 550) and 0 of 10 (cell 860) - it stands on the rising flank of the C-H envelope, at
    21-31 % of the 2934 peak - while "Amide III" at 1300 sits at a median 1.2 and 1.4 sigma of those
    cells' own noise with 6 and 7 of 10 traces below 3 sigma and 3 and 4 of 10 BELOW ZERO at the mark.
    Both were drawn exactly like the CH2 bend mark at 1450, which is a resolved band at 5-7 sigma on
    the same pages. The floor is the module's own MIN_CH_SNR, not a new number.
    """
    got = _flank_assemble()
    by_wn = {m.wavenumber: m for m in csf.mark_supports(got)}
    assert by_wn[2934.0].resolved and not by_wn[2934.0].weak, (
        "the fixture's own C-H band is not supported, so this test measures nothing")
    assert by_wn[1655.0].resolved and not by_wn[1655.0].weak
    # NOT RESOLVED: signal there, but no peak of its own.
    assert not by_wn[2850.0].resolved and by_wn[2850.0].weak
    assert by_wn[2850.0].median_snr > csf.MARK_MIN_SNR, (
        "2850 must fail on RESOLUTION, not on noise, or the two gates are not distinguishable")
    assert "no local maximum" in by_wn[2850.0].words()
    assert by_wn[2850.0].suffix().strip() == csf.UNSUPPORTED_MARK_KEY
    # AT THE NOISE: nothing of its own above the cell's own sigma.
    assert by_wn[1300.0].quiet and by_wn[1300.0].weak
    assert by_wn[1300.0].median_snr < csf.MARK_MIN_SNR
    assert by_wn[1300.0].suffix().strip() == csf.UNSUPPORTED_MARK_KEY
    # The two failures are DIFFERENT facts and the caption keeps them apart, even though the axis
    # wears one symbol for both: the words are free in a sentence and cost amplitude on the axis.
    assert "at a median" in by_wn[1300.0].words() and "no local maximum" not in by_wn[1300.0].words()

    # ...and the page SHOWS it: a third line style, a fade, a suffix on the label, and a sentence in
    # the caption naming both with the measurement that condemned them.
    fig = csf.render(got, panel=_panel())
    _img, ax = _axes(fig)
    marks = {str(ln.get_label()): ln for ln in _lines(ax, "mark ")}
    assert marks["mark 2850"].get_linestyle() != marks["mark 2934"].get_linestyle()
    assert marks["mark 1300"].get_linestyle() == marks["mark 2850"].get_linestyle()
    assert marks["mark 2850"].get_alpha() < marks["mark 2934"].get_alpha()
    printed = {str(t.get_label()): t.get_text() for t in ax.texts
               if str(t.get_label()).startswith("mark label ")}
    assert printed["mark label 2850"].endswith(csf.UNSUPPORTED_MARK_KEY)
    assert printed["mark label 1300"].endswith(csf.UNSUPPORTED_MARK_KEY)
    assert not printed["mark label 2934"].endswith(csf.UNSUPPORTED_MARK_KEY)
    said = csf.unsupported_marks_warning(got)
    weak = [m.wavenumber for m in csf.mark_supports(got) if m.weak]
    assert 2850.0 in weak and 1300.0 in weak and 2934.0 not in weak and 1655.0 not in weak
    assert "2850" in said and "1300" in said
    assert said.startswith(f"{len(weak)} of the marks")
    assert said in csf.caption_for(got, csf.circle_spec(got.settings, got.scale), panel=_panel()), (
        "the sentence naming the unsupported marks is not on the DEFAULT page")

    # THE CONTROL: a cell whose bands are all real gets no fade, no suffix and no sentence.
    clean = _assemble()
    assert not any(m.weak for m in csf.mark_supports(clean)), [
        (m.wavenumber, m.resolved_on, m.median_snr) for m in csf.mark_supports(clean)]
    assert csf.unsupported_marks_warning(clean) == ""


def test_no_band_label_is_ever_printed_over_a_trace():
    """The band-label fix moved a label ONTO the data, and only pixels could see it.

    _spread_mark_labels resolved the 2850/2934 collision by dropping the lower label straight down,
    with nothing in its loop that knew the traces existed: at a 7-inch column width "CH2 stretch"
    printed across the top two traces' C-H peaks - the very band it names - destroying 183
    trace-coloured pixels on cell 550 of A5 and 155 on cell 860. The displacement is sideways now and
    the labels have a measured strip of their own above the traces, so the count is zero at BOTH
    widths; this asks the pixels, because an artist-level check sees a Text with the right string
    either way.
    """
    from matplotlib.colors import to_rgb
    for width in (16.5, 7.0):
        got = _assemble({"figure_width_in": width})
        fig = csf.render(got, panel=_panel())
        fig.canvas.draw()
        ax = fig.axes[1]
        labels = [t for t in ax.texts if str(t.get_label()).startswith("mark label ")]
        assert len(labels) >= 2, "no band labels to measure"
        on = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].astype(int).copy()
        for t in labels:
            t.set_visible(False)
        fig.canvas.draw()
        off = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].astype(int).copy()
        for t in labels:
            t.set_visible(True)
        ink = np.zeros(on.shape[:2], bool)
        for line in ax.lines:
            if str(line.get_label()).startswith("trace "):
                rgb = np.array([round(255 * v) for v in to_rgb(line.get_color())])
                ink |= np.abs(off - rgb).sum(axis=2) < 20
        destroyed = int((ink & (np.abs(on - off).sum(axis=2) > 30)).sum())
        assert destroyed == 0, (
            f"at {width} in the band labels print over {destroyed} pixels of trace")
        # ...and the collision they were separated for is still gone.
        boxes = [t.get_window_extent(fig.canvas.get_renderer()) for t in labels]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                assert not (a.x0 < b.x1 and b.x0 < a.x1 and a.y0 < b.y1 and b.y0 < a.y1), (
                    f"at {width} in two band labels are printed over each other")


def test_the_method_sentence_names_every_step_and_both_windows():
    """The short caption asserted a COMPLETE method list and left despiking out of it.

    _short_caption built its list from the baseline, the denoiser, the blank and the normalisation
    only, while despike_enabled is True by default at 7 sigma - a step this project carries an open
    finding about (un-despiked spikes feeding a difference of means). It also named the ANALYSIS crop
    beside an axis drawn over a different window, which a reader cannot reconcile.
    """
    got = _assemble()
    said = csf.method_words(got)
    assert got.preprocess_params["despike_enabled"] is True
    assert "despike at 7" in said, "the method sentence omits a step that is switched on: " + said
    assert "370" in said and "3100" in said and "400" in said
    assert "Fitted over" in said and "drawn over" in said
    assert said in " ".join(csf.caption_for(got, csf.circle_spec(got.settings, got.scale)))
    # The CONTROL: switched off, it is not claimed.
    quiet = _assemble({"despike_enabled": False})
    assert "despike" not in csf.method_words(quiet)


def test_the_short_caption_states_what_the_pipeline_cost_the_amplitudes():
    """The claim and the number that qualifies it may not be separated by a checkbox.

    On cell 550 of A5 the drawn across-trace C-H amplitude ratio is 25.48 against 16.21 raw - 57 %
    wider - because the worst-recovered trace keeps 62 % of its raw height while the strong traces keep
    97 %. band_cost_warning did not fire (it reads the STRONG traces' slope, 0.969 there, well above
    its floor), so the short caption printed "no normalisation, so the heights are comparable" and left
    the correction behind Detailed Notes.
    """
    got = _assemble()
    said, warn = csf.amplitude_words(got)
    assert f"{got.flatness.ch_ratio:.2f}" in said and f"{got.flatness.raw_ch_ratio:.2f}" in said
    assert "raw spectra" in said
    short = csf.caption_for(got, csf.circle_spec(got.settings, got.scale))
    assert said in short, "the amplitude cost is not on the default page"
    # The warning form is gated on the WORST trace's recovery, which is what sets the printed ratio.
    assert warn is (got.flatness.worst_height_recovery < csf.WORST_RECOVERY_WARN)
    hurt = _assemble()
    hurt.flatness = dataclasses.replace(got.flatness, worst_height_recovery=0.62)
    text, flagged = csf.amplitude_words(hurt)
    assert flagged is True and text.startswith("CAUTION"), text
    assert "62 %" in text
    assert csf.warning_count(hurt) == csf.warning_count(got) + 1
    assert text in csf.caption_for(hurt, csf.circle_spec(hurt.settings, hurt.scale))


def test_the_short_caption_says_the_marks_labelled_glass_are_the_coverslip():
    """With the blank off - the operator's instruction, and the default - the two tallest peaks on
    every trace are the substrate, and the sentence saying so was behind the checkbox.

    Measured on the traces the figure draws: the tallest marked substrate band stands at 2.6x the
    median C-H height on cell 550 of A5 and 4.6x on cell 860. The counts scale bar makes the omission
    worse, not better, because it invites a reader to measure that peak and believe they measured the
    cell.
    """
    got = _assemble()
    assert got.blank_subtracted is False
    said = csf.glass_control_words(got)
    assert "NO BLANK WAS SUBTRACTED" in said and "SUBSTRATE" in said
    assert "control, not its subject" in said and "do not bound the substrate" in said
    for w in csf.substrate_marks(got):
        assert f"{w:g}" in said, f"the sentence does not name the mark at {w:g}"
    measured = csf.substrate_over_cell(got)
    assert measured is not None and np.isfinite(measured[2]) and measured[2] > 0
    assert f"{measured[2]:.1f}x" in said
    assert f"{measured[0]:.0f} counts" in said and f"{measured[1]:.0f} at the C-H" in said
    assert said in csf.caption_for(got, csf.circle_spec(got.settings, got.scale)), (
        "the coverslip sentence is not on the DEFAULT page")


def test_the_shape_sentence_says_which_kind_of_number_each_one_is():
    """Three different quantities printed under one word "spread", and they do not reconcile.

    ordering_shape returns a VARIANCE share and a STANDARD DEVIATION and the mask's own standard
    deviations, and the sentence called all of them "spread": cell 550's printed "53.0 x 10.7 um
    spread ... keeps 98 % ... hides 7.6 um" implies, read linearly, a total spread of 335 um against
    an actual 50.4, and sits beside a distance label of "154.6 um" that is a full range against a mask
    number that is one standard deviation.
    """
    blob = _ordered(*_blob_geometry())
    shape = blob.cell_shape
    said = shape.words()
    assert "standard deviation" in said and "full extent" in said and "variance" in said
    # Every printed number is in the sentence in the form the record holds it, and the two the reader
    # is invited to combine do combine.
    total = float(np.hypot(shape.kept, shape.discarded))
    assert f"{shape.kept:.1f}" in said and f"{total:.1f}" in said
    assert shape.kept_fraction == pytest.approx(shape.kept ** 2 / total ** 2, rel=1e-9)
    # The full extent is the bigger number, and it is the one that compares with a distance label.
    assert shape.long_extent > 2.0 * shape.long_sd
    assert f"{shape.long_extent:.0f}" in said


def test_the_radial_ordering_does_not_claim_a_stability_for_the_coordinate_it_drew():
    """In the radial mode the shape sentence still printed "long axis determined to +/-2.0 deg" inside
    the same sentence as "this ordering keeps N %", on a figure whose heading said the stack was ordered
    by radius from the centroid. The CI describes the long axis, which that mode does not use."""
    blob = _ordered(*_blob_geometry())
    radial = _ordered(*_blob_geometry(), mode=csf.ORDER_RADIAL)
    assert radial.cell_shape.axis_ci_deg == pytest.approx(blob.cell_shape.axis_ci_deg)
    said = radial.cell_shape.words()
    assert "which this ordering does not use" in said, said
    assert "long axis determined to" not in said
    # The CONTROL: in the long-axis mode it is the coordinate in force and it says so plainly.
    assert "long axis determined to" in blob.cell_shape.words()
    assert "does not use" not in blob.cell_shape.words()


def test_the_image_boxes_are_sized_even_when_a_second_one_is_asked_for():
    """render sized the bright-field column only when there was no second box, and in the two-box
    configuration the dead space got WORSE: 80.6 % of everything left of the stack blank on cell 860 of
    A5 against 77.9 % before the measured sizing existed, because the right margin grew for the longer
    labels and the gridspec shrank every column in proportion."""
    got = _assemble(n_points=6)
    field = np.linspace(700.0, 1000.0, 400).reshape(20, 20)
    second = csf.SecondPanel(image=field, title="Within-Cell Gradient", levels=(700.0, 1000.0),
                             colorbar_label="counts")
    one = csf.render(got, panel=_panel(6))
    two = csf.render(got, panel=_panel(6), second=second)

    def _stack_of(fig):
        """The spectra axes, found by its TRACES. Not by `get_xlabel()`: a horizontal colour bar
        carries its label as an x label too, and that is the axes this test is comparing against."""
        return [a for a in fig.axes
                if any(str(ln.get_label()).startswith("trace ") for ln in a.lines)][0]

    def _blank_left_of_stack(fig):
        fig.canvas.draw()
        arr = np.asarray(fig.canvas.buffer_rgba())[:, :, :3]
        cut = int(round(_stack_of(fig).get_position().x0 * arr.shape[1]))
        return float((arr[:, :cut] > 249).all(axis=2).mean())

    # THE CONTROL that makes this a measurement rather than a threshold: render the same two-box page
    # with the sizing pass disabled, which is what the branch did before this fix (it ran only when
    # `second is None`), and the measured version must leave less blank paper.
    sizer = csf._fit_boxes
    try:
        csf._fit_boxes = lambda *a, **k: None
        unsized = csf.render(got, panel=_panel(6), second=second)
    finally:
        csf._fit_boxes = sizer
    assert _blank_left_of_stack(two) < _blank_left_of_stack(unsized) - 0.02, (
        "sizing the columns leaves the left of a two-image page no emptier than not sizing them")
    assert _blank_left_of_stack(one) < _blank_left_of_stack(unsized)
    # Both boxes are sized against the SAME row height as the stack, and neither floats in the middle
    # of a column it does not fill.
    stack = _stack_of(two)
    boxes = [a for a in two.axes if a.images and a is not stack]
    assert len(boxes) == 2
    row = stack.get_position()
    for box in boxes:
        # The ORIGINAL position is the row the box was given; `get_position()` is what
        # ``aspect="equal"`` shrank it to, which is the thing being sized against the row.
        assert box.get_position(original=True).height == pytest.approx(row.height, rel=1e-6)
        assert box.get_position(original=True).y0 == pytest.approx(row.y0, rel=1e-6)
        # Anchored NORTH, so the paper the aspect leaves over is all at the BOTTOM of the column and
        # the image starts level with the top of the stack rather than floating in the middle.
        assert box.get_position().y1 == pytest.approx(row.y1, abs=2e-3)
        assert box.get_position().x1 <= row.x0 + 1e-9
    # The colour bar lies UNDER its own box, not in the gap where the stack's y-axis label lives: the
    # two overlapped by 28 x 112 px and the label read "...above the[counts]moved background...".
    rend = two.canvas.get_renderer()
    bar = [a for a in two.axes if a not in boxes and a is not stack]
    assert len(bar) == 1
    assert bar[0].get_window_extent(rend).x1 <= max(b.get_position().x1 for b in boxes) \
        * two.bbox.width + 2.0
    ylab = stack.yaxis.label.get_window_extent(rend)
    assert not _overlap(ylab, bar[0].get_window_extent(rend)), (
        "the colour bar is printed over the stack's y-axis label")


# --------------------------------------------------------------------------------------------------
# The stack's vertical spacing: no two traces may overlap
# --------------------------------------------------------------------------------------------------
def _colliding_cell(n_points=6, height=520.0, seed=5):
    """``(wavenumbers, spectra)`` for a cell with ONE trace whose C-H peak is far taller than its bulk.

    This is the shape of the real defect on cell 860 of the A5 bundle: a pooled percentile span is a
    statistic of the BULK of the values, so a trace whose peak stands well above its own bulk punches
    into the trace stacked above it while every summary of the spectra stays unremarkable.
    """
    wn, X = synthetic_cell(n_points, seed=seed)
    X[1] = X[1] + _gauss(2934.0, 16.0, height)
    return wn, X


def _collide(settings=None, n_points=6):
    wn, X = _colliding_cell(n_points)
    mask, pts = _cell_geometry(n_points)
    return csf.assemble(wavenumbers=wn, spectra=X, sub_indices=list(range(n_points)),
                        settings=settings, positions=pts, mask=mask, cell_id=860, well="A5")


def test_the_overlap_check_is_measured_on_the_traces_as_drawn():
    """``stack_gaps`` is the definition the test, the figure and the panel all share.

    Three things in one place, because the check is worthless if any of them is wrong: the control (a
    stack whose gaps are known by construction), the identity that makes the automatic rule exact
    (``gap = offset increment - pair_rises``), and that both are read AFTER the display crop — a peak
    the operator cropped away cannot be an overlap, and one they cropped back in is.
    """
    flat = np.zeros((3, 40))
    flat[1] += 5.0                       # DISTINCT per row, so a gap that ignored a row would show
    flat[2] += 11.0
    assert csf.stack_gaps(flat, [0.0, 10.0, 20.0]) == pytest.approx((15.0, 16.0))
    assert csf.stack_gaps(flat, [0.0, 0.0, 0.0]) == pytest.approx((5.0, 6.0))
    assert csf.stack_gaps(flat[:1], [0.0]) == ()

    got = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.62})
    gaps = csf.stack_gaps(got.traces, got.offsets)
    rises = csf.pair_rises(got.traces)
    step = float(np.diff(got.offsets)[0])
    assert gaps == pytest.approx(tuple(step - r for r in rises)), (
        "gap = increment - rise is the identity the automatic step is solved from")
    assert min(gaps) < 0.0, (
        f"the fixture must reproduce the defect: tightest gap is {min(gaps):+.1f} counts")

    # AS DRAWN: crop the punching peak away and the same spectra, at the same spacing, do not overlap.
    cropped = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.62,
                        "display_to": 2500.0})
    assert min(csf.stack_gaps(cropped.traces, cropped.offsets)) > 0.0, (
        "with the peak outside the display window there is nothing left to collide")


def test_the_automatic_spacing_clears_every_pair_and_never_tightens_the_stack():
    """The DEFAULT rule: the typed multiple, raised only as far as the collisions require.

    Control first — the same cell at the same typed multiple overlaps — then the automatic stack must
    clear every pair by at least the stated clearance, keep its offsets equal, and leave a cell that
    never collided at exactly the typed step (a rule that packed cells 550 and 1156 tighter would be a
    different figure, not a fix).
    """
    typed = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.62})
    assert min(csf.stack_gaps(typed.traces, typed.offsets)) < 0.0

    auto = _collide()
    assert auto.settings["trace_spacing_mode"] == csf.SPACING_UNIFORM, "automatic is the default"
    gaps = csf.stack_gaps(auto.traces, auto.offsets)
    assert min(gaps) + 1e-9 >= auto.spacing.clearance > 0.0, (
        f"tightest gap {min(gaps):.2f} against a clearance of {auto.spacing.clearance:.2f} counts")
    steps = np.diff(auto.offsets)
    assert steps == pytest.approx(steps[0]), "the uniform rule's offsets are equal"
    assert steps[0] > 0.62 * auto.span, "this cell needed more room than the typed multiple"
    assert auto.spacing.warning() == "", "nothing to warn about once the rule has cleared the stack"

    calm = _assemble()                                    # the fixture that never collided
    assert np.diff(calm.offsets) == pytest.approx(0.62 * calm.span), (
        "a cell whose traces clear at the typed multiple is left at the typed multiple")


def test_a_typed_spacing_that_overlaps_is_reported_and_never_silently_overridden():
    """What the operator typed is what is drawn — and the figure says what that cost.

    The sentence has to carry all three numbers Herb would need: how many pairs touch, by how much,
    and the multiple that would fix it. The last one is then USED, which is what stops it being a
    plausible-looking number nobody checked.
    """
    got = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.20})
    assert np.diff(got.offsets) == pytest.approx(0.20 * got.span), (
        "the typed multiple was drawn exactly as typed")
    said = got.spacing.warning()
    assert said, "a typed spacing whose traces cross must say so"
    bad = got.spacing.failing
    assert f"{len(bad)} of {len(got.spacing.gaps)}" in said
    assert f"{min(got.spacing.gaps):+.1f}" in said
    fix = got.spacing.quoted_multiple
    assert f"{fix:.2f}" in said, f"the multiple that would clear the stack is missing from: {said}"
    assert fix >= got.spacing.needed_multiple, "the quoted multiple is rounded UP, never to nearest"
    assert said in csf.stack_warnings(got), "the sentence must reach the page, not only the panel"
    assert said not in csf.figure_warnings(got), (
        "the stacking warnings have a block of their own in the warning colour; printing them in the "
        "caption's body grey as well is how the review found them unmissable only in principle")

    # AND ON THE STACK, where the collision is: one mark per failing pair, at the wavenumber of that
    # pair's closest approach. A grey sentence under the axes is not what a reader of a printed figure
    # sees first, and the panel's own warning is not on the exported PNG at all.
    fig = csf.render(got, panel=_panel(6))
    ax = _axes(fig)[1]
    marks = _lines(ax, "overlap ")
    assert len(marks) == len(bad), f"{len(marks)} marks for {len(bad)} pairs below the clearance"
    drawn = got.traces + got.offsets[:, None]
    for mark, k in zip(marks, bad):
        x, _y = mark.get_data()
        want = float(got.wavenumbers[int(np.argmin(drawn[k + 1] - drawn[k]))])
        assert x[0] == pytest.approx(want), "the mark is not where the pair actually touches"
    assert not _lines(_axes(csf.render(_collide(), panel=_panel(6)))[1], "overlap "), (
        "a stack that clears must carry no overlap marks at all")

    # TYPED BACK IN, exactly as the sentence gives it: a quoted number that does not work when it is
    # typed is worse than no number. (0.94 — the nearest rounding of cell 860's 0.9429 — does not.)
    fixed = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": fix})
    assert min(csf.stack_gaps(fixed.traces, fixed.offsets)) + 1e-9 >= fixed.spacing.clearance, (
        "the multiple the sentence quotes does not actually clear the stack")


def test_per_gap_spacing_packs_tighter_and_the_page_says_the_offsets_are_unequal():
    """The non-uniform alternative, and the honesty it owes the reader.

    A per-gap stack is shorter — each gap is sized to its own pair — and that is exactly why the page
    must say the offsets are not equal: a reader comparing two vertical distances on an unequal stack
    is comparing two different rulers.
    """
    uniform = _collide()
    per_gap = _collide({"trace_spacing_mode": csf.SPACING_PER_GAP})
    assert min(csf.stack_gaps(per_gap.traces, per_gap.offsets)) + 1e-9 >= per_gap.spacing.clearance
    assert per_gap.offsets[-1] < uniform.offsets[-1], (
        f"per-gap {per_gap.offsets[-1]:.0f} against uniform {uniform.offsets[-1]:.0f} counts of stack")
    assert not per_gap.spacing.equal and uniform.spacing.equal
    said = per_gap.spacing.unequal_words()
    assert said and said in csf.stack_warnings(per_gap)
    assert uniform.spacing.unequal_words() == ""
    # ON THE PAGE, where a reader of the printed figure looks: the intensity axis names the rule.
    fig = csf.render(per_gap, panel=_panel(6))
    assert "UNEQUAL" in _axes(fig)[1].get_ylabel().upper()
    assert "equal" in _axes(csf.render(uniform, panel=_panel(6)))[1].get_ylabel().lower()


def test_the_clearance_is_measured_on_the_page_and_on_the_cell_not_chosen():
    """How much white a gap needs: a tenth of a trace row, floored at the cell's own noise band.

    Both halves are measurements and both are checked here. The noise band must MOVE with the data —
    traces scaled by three carry three times the wiggle — and the clearance that is actually applied
    must be the ROW fraction whenever the row is wide enough for the ink, which on every real cell it
    is. A clearance of the noise band alone was the first build of this rule and it rendered two
    traces kissing at the C-H peak: 5.6 counts is 1.5 pt of page there and 1.1 pt of it is ink.
    """
    got = _assemble()
    wn, Y = got.wavenumbers, got.traces
    m = (wn >= csf.SILENT_WINDOW[0]) & (wn <= csf.SILENT_WINDOW[1])
    want = float(np.median(Y[:, m].max(axis=1) - Y[:, m].min(axis=1)))
    assert csf.noise_band(wn, Y) == pytest.approx(want)
    assert csf.noise_band(wn, 3.0 * Y) == pytest.approx(3.0 * want, rel=1e-6)
    # A crop that excludes the silent window still measures a band ON THE CELL, from the quietest
    # window of the same width that IS drawn — it does not fall back to zero and let traces touch.
    narrow = (wn >= 2400.0) & (wn <= 3000.0)
    assert csf.noise_band(wn[narrow], Y[:, narrow]) > 0.0

    # BOTH regimes, on the two fixtures that produce them. The row the fraction is taken of is the row
    # the RULE derives from this cell's own worst pair rise, never the row a typed multiple happened to
    # ask for — see `test_the_clearance_does_not_move_with_the_typed_multiple`.
    def _rule(sp):
        worst = max(sp.rises)
        return max(sp.noise, csf.CLEARANCE_FRACTION * max(worst / (1.0 - csf.CLEARANCE_FRACTION),
                                                          worst + sp.noise))

    sp = got.spacing
    assert sp.noise == pytest.approx(want)
    assert sp.clearance == pytest.approx(_rule(sp))
    assert sp.clearance == pytest.approx(sp.noise), (
        "on a cell whose traces never punch, the row fraction is smaller than the cell's own wiggle and "
        "the NOISE BAND is the clearance")
    tall = _collide().spacing
    assert tall.clearance == pytest.approx(_rule(tall))
    assert tall.clearance > tall.noise * 1.5, (
        "on a cell with a trace that punches, the row fraction is the rule and the noise is the floor "
        f"under it: {tall.clearance:.2f} against a {tall.noise:.2f}-count band")


def test_the_intensity_label_names_the_rule_without_running_into_anything():
    """The label that gained the stacking rule is MEASURED on the page, not trusted to fit.

    This whole branch exists because a caption was printed over the tick labels while an artist-level
    suite passed, and the first draft of this very label reproduced it: one 84-character line is as
    TALL as the figure when it is rotated, and on the four-trace cell (7.00 in) it printed "Intensity"
    through the first line of the caption. So the label is two lines, the left margin is measured from
    the rendered label rather than assumed, and this test reads the DISPLAY boxes of all three.

    Checked at the two widths that matter — the 16.50 in export default and a 7 in single column — on
    a ten-trace and a four-trace cell, because the trace count sets the figure's height.
    """
    def _boxes(got, width):
        fig = csf.render(dataclasses.replace(got, settings=dict(got.settings, figure_width_in=width)),
                         panel=_panel(got.n_traces))
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        ax = _axes(fig)[1]
        label = ax.yaxis.label.get_window_extent(renderer=renderer)
        caption = [t for t in fig.texts if t.get_label() == "caption"][0]
        others = [caption.get_window_extent(renderer=renderer)]
        # Only the ticks that are actually ON the page: ``get_xticklabels`` also hands back the ones
        # outside the view (the "0" of a 400-3100 axis), and a box nothing draws is not a collision.
        lo, hi = ax.get_xlim()
        others += [t.get_window_extent(renderer=renderer) for t in ax.get_xticklabels()
                   if t.get_text() and lo <= t.get_position()[0] <= hi]
        others.append(ax.xaxis.label.get_window_extent(renderer=renderer))
        return fig, label, others

    for n_points in (10, 4):
        got = _assemble(n_points=n_points)
        assert "\n" in ax_label(got), "a one-line rotated label is as tall as the figure; keep it split"
        for width in (16.50, 7.00):
            fig, label, others = _boxes(got, width)
            where = f"{n_points} traces at {width} in"
            assert label.x0 >= 0.0 and label.y0 >= 0.0, f"{where}: the label starts off the canvas"
            assert label.y1 <= fig.bbox.height and label.x1 <= fig.bbox.width, (
                f"{where}: the label runs off the canvas")
            for box in others:
                clash = (label.x0 < box.x1 and label.x1 > box.x0
                         and label.y0 < box.y1 and label.y1 > box.y0)
                assert not clash, (
                    f"{where}: the intensity label overlaps another label — "
                    f"label {[round(v) for v in (label.x0, label.y0, label.x1, label.y1)]} against "
                    f"{[round(v) for v in (box.x0, box.y0, box.x1, box.y1)]}")
        # The rule itself is IN the label, at both widths, and it says which rule.
        assert "equally offset by" in ax_label(got)
        per_gap = _collide({"trace_spacing_mode": csf.SPACING_PER_GAP}, n_points=6)
        assert "UNEQUALLY" in ax_label(per_gap)


def ax_label(got):
    """The intensity axis's name for this record, through the module's own one definition."""
    return csf._stack_ylabel(got)


# --------------------------------------------------------------------------------------------------
# The INK: a gap the numbers guarantee has to survive the width of the two lines bounding it
# --------------------------------------------------------------------------------------------------
def _stack_geometry(fig, ax):
    """Counts per point of the drawn stack axes, read off the rendered page."""
    fig.canvas.draw()
    lo, hi = ax.get_ylim()
    height_px = ax.get_window_extent(fig.canvas.get_renderer()).height
    return (hi - lo) / (height_px * 72.0 / fig.dpi)


def _white_rows(fig, ax, got, k):
    """Light pixel rows between the two strokes of pair ``k``, at their closest column.

    Read off the RASTER, because this whole branch exists on the difference between an artist that says
    two lines are apart and a page on which they are one stroke. Three columns either side of the
    closest one are scanned and the WORST is returned, so a column whose ink happens to thin out cannot
    stand in for the one that matters. The dashed band marks are drawn under the traces and run through
    the gap — they are meant to — so anything at or above the mark's own grey counts as clear here:
    what is being measured is whether the two STROKES have merged, not whether the gap is empty.
    """
    drawn = np.asarray(got.traces) + np.asarray(got.offsets)[:, None]
    j = int(np.argmin(drawn[k + 1] - drawn[k]))
    wn = float(got.wavenumbers[j])
    rgba = np.asarray(fig.canvas.buffer_rgba())[:, :, :3].astype(int)
    height = rgba.shape[0]
    x, y_lo = ax.transData.transform((wn, float(drawn[k][j])))
    _x, y_hi = ax.transData.transform((wn, float(drawn[k + 1][j])))
    r0, r1 = sorted((height - y_hi, height - y_lo))
    worst = None
    for col in range(int(round(x)) - 3, int(round(x)) + 4):
        band = rgba[int(np.ceil(r0)) + 1:int(np.floor(r1)), col, :]
        light = int((band.min(axis=1) >= 180).sum()) if band.size else 0
        worst = light if worst is None else min(worst, light)
    return 0 if worst is None else worst


def test_the_strokes_never_merge_however_thick_the_operator_draws_them():
    """A clearance in counts is a claim about the PAGE, so the ink has to fit inside it.

    ``stack_gaps`` measures centrelines, which have no width. The traces are strokes, and two strokes
    closer than their own thickness are one line on the page however far apart the numbers behind them
    are — which is the one way this figure could assert a clearance it does not show. So the stroke is
    capped at the white the stack's own gaps leave, measured on the DRAWN axes, and the page says when
    it was capped.

    Control first: at the shipped 1.1 pt nothing is capped and the render is untouched. Then the widths
    the spin box allows that break it, read off the raster at the closest column of the tightest pair —
    the measurement no artist-level assertion can make.
    """
    fat = dict(csf.default_settings(), trace_linewidth=4.0)
    ink = csf.trace_ink((40.0, 12.0), 4.0, fat)
    assert ink.tightest_pt == pytest.approx(3.0), "12 counts at 4 counts/pt is 3 pt of page"
    assert ink.needed_pt == pytest.approx(csf.MIN_WHITE_PT), "1.5 pt at the shipped 300 dpi"
    assert ink.drawn_pt == pytest.approx(1.5) and ink.thinned and not ink.merged
    shipped = csf.trace_ink((40.0, 12.0), 4.0, csf.default_settings())
    assert shipped.drawn_pt == pytest.approx(1.1) and not shipped.thinned, "1.1 pt fits in 3 pt"
    # At 72 dpi 1.5 pt of white is a pixel and a half, so the pixel floor is what applies.
    assert csf.required_white_pt(72) == pytest.approx(6.0)
    assert csf.required_white_pt(72) > csf.required_white_pt(300)
    assert csf.trace_ink((40.0, 12.0), 0.0, fat) is None, "no geometry, no claim"

    got = _collide({"figure_width_in": 7.0})
    fig = csf.render(got)
    k = int(np.argmin(got.spacing.gaps))
    assert _white_rows(fig, fig.axes[0], got, k) >= 1, "the control must already be clean at 1.1 pt"
    assert [ln.get_linewidth() for ln in _lines(fig.axes[0], "trace ")] == [1.1] * got.n_traces

    for asked in (3.0, 6.0, 10.0):
        fat = _collide({"figure_width_in": 7.0, "trace_linewidth": asked})
        fig = csf.render(fat)
        ax = fig.axes[0]
        rows = _white_rows(fig, ax, fat, k)
        drawn = {round(ln.get_linewidth(), 4) for ln in _lines(ax, "trace ")}
        assert rows >= 1, (
            f"at {asked} pt the two closest strokes merged: {rows} light pixel rows between them "
            f"(drawn at {drawn} pt, gap {min(fat.spacing.gaps):.1f} counts)")
        assert max(drawn) < asked, f"{asked} pt was not capped; drawn at {drawn}"
        said = " ".join(t.get_text() for t in fig.texts if t.get_label() == "stack warnings")
        assert f"{asked:.1f} pt" in said, f"the page does not say the stroke was thinned: {said!r}"


def test_a_pair_whose_ink_cannot_fit_is_named_on_the_page_rather_than_drawn_as_one_line():
    """The backstop, for the case the cap cannot rescue: a typed spacing so tight that even the
    thinnest stroke this figure will draw does not leave readable white.

    The thinning rule cannot always win — a pair the operator has typed on top of another has no room
    for any ink at all — so the honest end of it is a sentence, in the warning colour, carrying both
    numbers. Without it the page would show two merged strokes and a caption that never mentioned them.
    """
    got = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.20,
                    "figure_width_in": 7.0, "trace_linewidth": 4.0})
    fig = csf.render(got)
    ax = fig.axes[0]
    ink = csf.trace_ink(got.spacing.gaps, _stack_geometry(fig, ax), got.settings)
    assert ink.merged, "the fixture must reproduce the case the cap cannot rescue"
    assert {round(ln.get_linewidth(), 4) for ln in _lines(ax, "trace ")} == {4.0}, (
        "no width rescues a pair that crosses, so the asked-for stroke is kept and the page says so "
        "rather than hairlining a whole figure to no purpose")
    said = ink.words()
    assert "MERGE" in said.upper(), said
    assert f"{ink.needed_pt:.2f} pt" in said and f"{csf.MIN_TRACE_PT:g} pt" in said, said
    on_page = [t for t in fig.texts if t.get_label() == "stack warnings" and t.get_text()]
    assert len(on_page) == 1 and "MERGE" in on_page[0].get_text().upper(), (
        "the merged-ink sentence never reached the page")

    # AND WITH THE BRIGHT FIELD BESIDE IT, which is the layout the operator exports. The sentence makes
    # the caption taller, and the caption fit ends in a `subplots_adjust` that re-derives every axes
    # position from the gridspec — so a page that grew a warning must not lose the image column that was
    # sized before it.
    withpanel = csf.render(got, panel=_panel(6))
    cell, stack = _axes(withpanel)
    row = stack.get_position()
    assert cell.get_position(original=True).height == pytest.approx(row.height, rel=1e-6), (
        "the bright-field column was un-sized by the layout pass the warning triggered")
    assert cell.get_position(original=True).y0 == pytest.approx(row.y0, rel=1e-6)
    assert cell.get_position().x1 <= row.x0 + 1e-9, "the bright field runs into the stack"


def test_the_stack_warnings_are_printed_in_the_warning_colour_not_the_body_grey():
    """Impossible to miss is a claim about the page, and it is false of a grey line six of seven.

    The overlap sentence used to be set in the caption block's ``#333333`` at 7 pt, typographically
    identical to "No trace was normalised". It now has a block of its own, above the caption, in the
    same ``#A03000`` the shape line already uses for a weak summary — and it is NOT also left in the
    caption, because a page that prints the same sentence twice is a page a reader stops trusting.
    """
    got = _collide({"trace_spacing_mode": csf.SPACING_TYPED, "trace_spacing": 0.20})
    said = got.spacing.warning()
    assert said, "the fixture must overlap"
    assert said in csf.stack_warnings(got)
    assert said not in csf.figure_warnings(got), "the warning must not be printed twice"

    fig = csf.render(got, panel=_panel(6))
    blocks = {t.get_label(): t for t in fig.texts}
    warn = blocks["stack warnings"]
    assert said in warn.get_text().replace("\n", " ")
    assert warn.get_color().upper() == "#A03000", f"the warning is set in {warn.get_color()}"
    assert blocks["caption"].get_color().upper() == "#333333"
    assert said not in blocks["caption"].get_text().replace("\n", " ")
    # ABOVE the caption and clear of the axis, both measured: a block that lands on the tick labels is
    # the defect this branch was opened for.
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    ours, body = warn.get_window_extent(rend), blocks["caption"].get_window_extent(rend)
    assert ours.y0 >= body.y1 - 1.0, "the warning block sits under the caption instead of above it"
    ax = _axes(fig)[1]
    floor = min([t.get_window_extent(rend).y0 for t in ax.get_xticklabels() if t.get_text()]
                + [ax.xaxis.label.get_window_extent(rend).y0])
    assert ours.y1 <= floor + 1.0, "the warning block is printed over the wavenumber axis"
    # A stack that clears carries no block at all.
    assert not [t for t in csf.render(_collide(), panel=_panel(6)).texts
                if t.get_label() == "stack warnings" and t.get_text()]


def test_the_clearance_does_not_move_with_the_typed_multiple():
    """The bar a pair is judged against is a property of the CELL, not of the number in the spin box.

    The first build computed the clearance from ``max(typed, ...)``, so typing 4.00 quadrupled it and
    the published ``stack_clearance_counts`` was not the per-cell constant its own documentation called
    it. The safety half was always right — typing smaller could not lower the bar — and it still is;
    what changes is that typing LARGER cannot raise it either.
    """
    seen = {t: _collide({"trace_spacing": t}).spacing.clearance
            for t in (0.0, 0.20, 0.62, 0.95, 2.00, 4.00)}
    assert len({round(v, 9) for v in seen.values()}) == 1, (
        f"the clearance moved with the typed multiple: {seen}")
    sp = _collide().spacing
    worst = max(sp.rises)
    assert sp.clearance == pytest.approx(max(sp.noise, csf.CLEARANCE_FRACTION * max(
        worst / (1.0 - csf.CLEARANCE_FRACTION), worst + sp.noise)))


def test_an_unmeasurable_gap_is_never_reported_as_clear():
    """A gap that is not a number is not a gap that passed.

    ``failing`` compared ``gap < clearance``, and a non-finite gap makes that comparison False — so a
    pair whose clearance cannot be measured at all was reported as clear, the warning was silent, and
    the automatic rule still handed back a finite step. Nothing on the A5 bundle produces one (0 of 305
    cells carry a non-finite raw spectrum, 0 non-finite drawn traces over the first 40 cells), which is
    exactly why it needs a guard rather than a bug report.
    """
    got = _collide()
    Y = np.asarray(got.traces, dtype=float).copy()
    Y[2, 100] = np.nan
    gaps = csf.stack_gaps(Y, got.offsets)
    assert not np.isfinite(gaps[1]) and not np.isfinite(gaps[2])
    sick = dataclasses.replace(got.spacing, gaps=gaps)
    assert set(sick.failing) >= {1, 2}, f"an unmeasurable pair was reported as clear: {sick.failing}"
    assert sick.unmeasured_words(), "the page must say which pair could not be measured"
    assert "2" in sick.unmeasured_words() and "3" in sick.unmeasured_words()
    assert got.spacing.unmeasured_words() == "", "a measurable stack says nothing"


def test_a_typed_multiple_the_rule_raised_is_stated_not_silently_replaced():
    """The figure is scrupulous about saying it did NOT move a typed value; it owes the other case too.

    Under the default rule a typed 0.00 — which the spin box's own tooltip calls "overlays them" — is
    raised to a full step and the traces are not overlaid. Nothing on the page, in the panel or in the
    sidecar said so, which is the same silence the typed-mode warning exists to prevent.
    """
    raised = _collide({"trace_spacing": 0.0})
    sp = raised.spacing
    assert sp.step > 0.0 and sp.raised_words(), "a raised multiple must be stated"
    assert f"{sp.multiple:.2f}" in sp.raised_words()
    assert f"{sp.effective_multiple:.2f}" in sp.raised_words()
    assert sp.raised_words() in raised.notes, "the sentence must reach the page"
    rows = dict(raised.provenance_rows())
    assert rows["stack_effective_multiple"] == f"{sp.effective_multiple:.4g}"
    assert rows["stack_spacing_multiple"] == "0", "the TYPED value is still recorded as typed"
    # Silent when the rule left the typed value alone, and in typed mode, which never raises.
    assert _assemble().spacing.raised_words() == ""
    assert _collide({"trace_spacing_mode": csf.SPACING_TYPED,
                     "trace_spacing": 0.0}).spacing.raised_words() == ""


def test_the_intensity_label_clears_the_bright_field_panel_beside_it():
    """The layout the operator actually exports, which the label fit never measured.

    ``_fit_left_label`` measures the label against the CANVAS edge, so with a bright-field panel present
    the label's ``x0`` is ~1800 px and the function is a no-op — in exactly the layout where the label
    is tight. On the shipped 16.50 in export the second line left 1.1 px (0.26 pt) of white between the
    label and the panel's frame, against 47 px before the label grew. The gutter the label lives in is
    the gap ``_fit_boxes`` leaves between the last image column and the stack, so that is where it is
    measured.
    """
    for width, n_points in ((16.50, 6), (7.00, 6), (4.00, 6), (16.50, 10)):
        got = _collide({"figure_width_in": width}, n_points=n_points)
        fig = csf.render(got, panel=_panel(n_points))
        fig.canvas.draw()
        rend = fig.canvas.get_renderer()
        stack = _axes(fig)[1]
        label = stack.yaxis.label.get_window_extent(renderer=rend)
        panel = _axes(fig)[0].get_window_extent(rend)
        clear = label.x0 - panel.x1
        assert clear >= 4.0, (
            f"{n_points} traces at {width} in: the intensity label leaves {clear:+.1f} px against the "
            f"bright field — it is printed on the panel's frame")
        assert label.x1 <= stack.get_position().x0 * fig.bbox.width + 2.0, (
            "the label has been pushed into the plot it names")
