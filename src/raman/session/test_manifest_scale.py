"""A scale RECOVERED from a saved bundle's own landmarks has to vouch for itself before it is called a
measurement.

``manifest_scale`` exists so a reader that is not the running Targeting window — the view-record repair,
the calibration probe, the reporting tool Herb runs before re-deciding a debris pass — gets the µm/px a
bundle can vouch for instead of ``manifest["pixel_size_um"]``, which is the hidden pixel-size widget's
shipped placeholder on an ordinary save. For a bundle written before the fitted scale was recorded, it
RECOVERS the number by re-fitting the manifest's own paired landmarks. That recovery is the right call —
a repair must recover a value, not merely avoid losing it — but until 2026-09-23 it adopted whatever the
least-squares fit returned, with no residual test and no plausibility bound, and ``measurement_scale``
then PREFERRED it over a perfectly good image scale and named it ``landmark_fit``, which
``MEASURED_SCALE_SOURCES`` treats as measured.

WHAT THAT COST, measured (review finding, 2026-09-23). On landmarks whose truth is 1.37 µm/px:

* one mistyped stage coordinate recovered a scale several per cent off with a fit RMS of tens of µm, and
  because the error was under the 10% fit-vs-image rule the app said NOTHING;
* a sign flip on one stage Y — this project's documented old-session paste hazard — recovered +25% with
  an RMS near 1800 µm and nothing in the log;
* a paste that put the SAME stage coordinate on every landmark recovered ~1e-16 µm/px, which the
  positivity guard accepts. ``measurement_scale`` then returned it as ``landmark_fit``,
  ``debris_filter.scale_provenance`` called it MEASURED with no refusal and no warning, and
  ``thresholds_for_scale`` gave a floor of ~1e35 px², i.e. every object in the well is debris while the
  record says its scale was measured.

The live window at least prints "Fit RMS: 99.4 µm" beside such a fit and the acquisition path hard-aborts
above ``targeting.landmark_max_rms_residual_um``. This recovery path stated no residual at all, which
contradicts the rule the whole 2026-09-23 build rests on: a number that cannot vouch for itself is not a
measurement.

Every test below states its CONTROL first — clean landmarks recovering the truth, with a residual near
zero — so a refusal cannot come from a harness that never produced a usable fit.
"""
import numpy as np
import pytest

from raman.imaging import image_scale as isc
from raman.session import manifest_scale as ms

#: The truth these landmarks are built at, distinct from the image scale each test stands beside them.
_TRUTH = 1.37


def _pixels():
    """Six landmarks spread over a 1000x1000 image, well conditioned for a similarity fit."""
    return [[50.0, 50.0], [950.0, 60.0], [60.0, 940.0], [940.0, 930.0], [500.0, 500.0],
            [200.0, 800.0]]


def _manifest(stages, *, image_um_per_px=_TRUTH, recorded=None):
    man = {"landmarks": [{"label": f"L{i + 1}", "pixel": p, "stage": s}
                         for i, (p, s) in enumerate(zip(_pixels(), stages))],
           "image_um_per_px": image_um_per_px,
           "image_um_per_px_source": isc.SCALE_SOURCE_METADATA,
           "pixel_size_um": isc.PIXEL_SIZE_DEFAULT_UM}
    if recorded is not None:
        man["fit_um_per_px"] = recorded
    return man


def _clean_stages(upp=_TRUTH):
    return [[4100.0 + upp * x, -2700.0 + upp * y] for x, y in _pixels()]


# --------------------------------------------------------------------------------------------------
# the control: a good recovery, and it can say how good
# --------------------------------------------------------------------------------------------------

def test_clean_landmarks_recover_the_truth_and_state_a_residual_near_zero():
    got = ms.refit(_manifest(_clean_stages()))
    assert got["refusal"] is None, got
    assert got["um_per_px"] == pytest.approx(_TRUTH, rel=1e-9)
    assert got["n_landmarks"] == 6
    assert got["rms_um"] == pytest.approx(0.0, abs=1e-6), (
        "the recovery does not report the residual of the fit it adopted")
    assert ms.refit_um_per_px(_manifest(_clean_stages())) == pytest.approx(_TRUTH, rel=1e-9)


def test_the_recovered_fit_is_reported_with_its_origin_and_its_residual():
    """What a caller needs in order to tell A5's 2.19 µm fit from a 99 µm one."""
    recovered = ms.manifest_fit_detail(_manifest(_clean_stages()))
    assert recovered["um_per_px"] == pytest.approx(_TRUTH, rel=1e-9)
    assert recovered["origin"] == "recovered"
    assert recovered["rms_um"] == pytest.approx(0.0, abs=1e-6)
    # A bundle that RECORDS its fit is said to be recorded, and is not second-guessed by the re-fit.
    stated = ms.manifest_fit_detail(_manifest(_clean_stages(), recorded=1.9))
    assert stated["um_per_px"] == pytest.approx(1.9)
    assert stated["origin"] == "recorded"


# --------------------------------------------------------------------------------------------------
# a recovery that cannot vouch for itself is REFUSED
# --------------------------------------------------------------------------------------------------

def test_a_wildly_inconsistent_fit_is_refused_rather_than_adopted_as_measured():
    """A sign flip on one stage Y — the documented old-session paste hazard — fits at ~1800 µm RMS."""
    stages = _clean_stages()
    stages[2] = [stages[2][0], -stages[2][1]]
    got = ms.refit(_manifest(stages))
    assert got["rms_um"] > ms.MAX_REFIT_RMS_UM, got          # control: the fit really is that bad
    assert got["refusal"] and "RMS" in got["refusal"], got
    assert ms.refit_um_per_px(_manifest(stages)) is None, (
        "a fit whose own landmarks miss by ~1800 um was adopted as this image's measured pixel size")
    # ...and the bundle then falls back to the image's own scale rather than reporting a wrong fit.
    assert ms.manifest_measurement_scale(_manifest(stages)) == (
        pytest.approx(_TRUTH), isc.SCALE_SOURCE_METADATA)


def test_landmarks_that_all_carry_the_SAME_stage_coordinate_are_refused():
    """A paste that failed. The fit is degenerate and returns ~1e-16 µm/px, which the positivity guard
    accepts; ``thresholds_for_scale`` then makes a debris floor of ~1e35 px², so every object in the well
    is debris while the record says the scale was measured."""
    from raman.imaging.debris_filter import scale_provenance, thresholds_for_scale
    stages = [[10.0, 20.0] for _ in _pixels()]
    man = _manifest(stages)
    raw = ms._raw_refit_um_per_px(man)
    assert raw is not None and 0 < raw < 1e-6, (
        f"control: the degenerate fit really does return a near-zero scale, got {raw!r}")
    assert thresholds_for_scale(raw)["min_area_px"] > 1e30, (
        "control: that scale really does make every object debris")
    assert scale_provenance(raw, isc.SCALE_SOURCE_FIT)["measured"] is True, (
        "control: nothing downstream can tell this from a real measurement")
    got = ms.refit(man)
    assert got["refusal"], got
    assert ms.refit_um_per_px(man) is None
    assert ms.manifest_measurement_scale(man) == (pytest.approx(_TRUTH), isc.SCALE_SOURCE_METADATA)


def test_a_scale_outside_any_plausible_range_is_refused_even_when_the_fit_is_perfect():
    """A perfect fit at an impossible scale is still not a pixel size. 1e-9 µm/px fits its own landmarks
    exactly — the residual test alone would pass it — so the bound is a second, independent refusal."""
    tiny = 1e-9
    man = _manifest(_clean_stages(tiny), image_um_per_px=_TRUTH)
    got = ms.refit(man)
    assert got["rms_um"] == pytest.approx(0.0, abs=1e-9), "control: the fit itself is perfect"
    assert got["um_per_px"] == pytest.approx(tiny, rel=1e-6)
    assert got["refusal"] and "um/px" in got["refusal"], got
    assert ms.refit_um_per_px(man) is None


def test_a_RECORDED_fit_outside_the_plausible_range_is_refused_too():
    """The recorded key is not exempt: ``fit_um_per_px`` written as 0 or 1e-15 by any future writer must
    not become the scale every area in the well is multiplied by."""
    man = _manifest(_clean_stages(), recorded=2.1e-15)
    assert isc._positive(2.1e-15) is not None, "control: the positivity guard alone lets this through"
    assert ms.manifest_fit_um_per_px(man) == pytest.approx(_TRUTH, rel=1e-9), (
        "an implausible recorded fit was used instead of falling back to the landmarks")


# --------------------------------------------------------------------------------------------------
# the refusal is SAID, not silent
# --------------------------------------------------------------------------------------------------

def test_a_refused_recovery_is_logged_as_a_warning_and_not_at_debug():
    """A bundle silently dropping to the objective's value is how A5 happened. The refusal names both
    numbers so a reader of the log can see what was rejected and what is being used instead."""
    import logging
    records = []

    class _Collect(logging.Handler):
        def emit(self, record):
            records.append((record.levelno, record.getMessage()))

    lg = logging.getLogger("raman.session.manifest_scale")
    handler = _Collect(level=logging.DEBUG)
    lg.addHandler(handler)
    prev, prev_prop = lg.level, lg.propagate
    lg.setLevel(logging.DEBUG)
    try:
        stages = _clean_stages()
        stages[2] = [stages[2][0], -stages[2][1]]
        assert ms.refit_um_per_px(_manifest(stages)) is None
    finally:
        lg.removeHandler(handler)
        lg.setLevel(prev)
        lg.propagate = prev_prop
    warned = [m for lvl, m in records if lvl >= logging.WARNING]
    assert warned, f"the refusal was silent; records: {records}"
    assert "RMS" in warned[0], warned


def test_the_report_states_the_residual_of_a_recovered_fit(tmp_path):
    """The reporting tool is where Herb reads a recovered number. It must say how well those landmarks
    fit, so 2.19 µm and 99 µm are not both printed as "RE-DERIVED"."""
    import json
    import zipfile

    from raman.session import scale_report as sr
    man = _manifest(_clean_stages(), image_um_per_px=0.754884)
    path = tmp_path / "recovered.zip"
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr("manifest.json", json.dumps(man))
        zf.writestr("mosaic_cells.csv", "id,area_px,excluded,excl_reason\n1,1146,False,\n")
    printed = sr.format_report(sr.report(str(path)))
    assert "RE-DERIVED" in printed
    assert "RMS" in printed, f"the report does not state the recovered fit's residual:\n{printed}"
    printed.encode("cp437")                      # still pipeable, per test_scale_report's console rule
    assert printed.isascii()


def test_fewer_than_three_pairs_is_still_no_fit_at_all():
    """Unchanged, and stated here so the new refusals cannot be read as having replaced this one."""
    stages = _clean_stages()
    man = _manifest(stages)
    for lm in man["landmarks"][2:]:
        lm["stage"] = None
    assert ms.refit(man) is None
    assert ms.refit_um_per_px(man) is None
    assert ms.manifest_fit_detail(man) is None


def test_the_refit_never_reads_the_pixel_size_widget_key(monkeypatch):
    """The trap this module exists to avoid, pinned with a DISTINCT number: a manifest whose landmarks
    give 1.37 and whose ``pixel_size_um`` is 0.363 must report 1.37."""
    man = _manifest(_clean_stages())
    man["pixel_size_um"] = 0.363
    assert ms.manifest_fit_um_per_px(man) == pytest.approx(_TRUTH, rel=1e-9)
    assert ms.manifest_measurement_scale(man)[1] == isc.SCALE_SOURCE_FIT


def test_the_rms_is_the_same_number_the_live_window_would_print():
    """Not a second implementation: the residual comes from the same ``registration.residuals`` the
    landmark fit uses, over the same pairs, so the report and the window cannot disagree."""
    from raman.imaging.registration import fit_similarity, residuals
    stages = _clean_stages()
    stages[1] = [stages[1][0] + 300.0, stages[1][1]]
    pix = np.asarray(_pixels(), dtype=float)
    dst = np.asarray(stages, dtype=float)
    fit = fit_similarity(pix, dst)
    expect = float(np.sqrt(np.mean(residuals(fit, pix, dst) ** 2)))
    got = ms.refit(_manifest(stages))
    assert got["rms_um"] == pytest.approx(expect, rel=1e-9)
    assert got["um_per_px"] == pytest.approx(abs(fit.a), rel=1e-12)


def test_the_worst_in_sample_residual_is_recovered_for_the_error_circle():
    """The radius Targeting draws, recovered from the bundle's own pairs.

    ``AppState._fit_worst_px`` is runtime state and is never persisted, and a well bundle carries no
    ``calibration_records`` either — measured on well A5 of Herb's Doxo slide, whose manifest holds 20
    landmark pairs and no records at all. So a reopened well can only know its own position accuracy by
    re-deriving it, and the Cell Spectra Figure's default circle IS that accuracy. A5's 20 pairs give
    3.4994 µm worst against 2.1860 µm RMS, which is what the running window showed when the fit was made.

    Not a second implementation: the same ``registration.residuals`` over the same pairs the scale
    cross-check fits, so the circle and the window cannot disagree.
    """
    from raman.imaging.registration import fit_similarity, residuals
    stages = _clean_stages()
    stages[1] = [stages[1][0] + 3.0, stages[1][1]]          # one landmark off by 3 µm in stage X
    man = _manifest(stages)
    pix = np.asarray(_pixels(), dtype=float)
    dst = np.asarray(stages, dtype=float)
    expect = float(np.max(np.abs(residuals(fit_similarity(pix, dst), pix, dst))))
    assert expect > 1.0, f"control: the displaced landmark really does leave a residual, got {expect}"

    worst, n = ms.refit_worst_residual_um(man)
    assert n == 6 and worst == pytest.approx(expect, rel=1e-9)
    assert worst > ms.refit(man)["rms_um"], (
        "the WORST in-sample residual cannot be smaller than the RMS of the same fit")

    # Nothing to fit, nothing claimed — rather than a zero radius, which would draw as a dot and read as
    # a perfect position accuracy.
    assert ms.refit_worst_residual_um({}) == (None, 0)
    assert ms.refit_worst_residual_um({"landmarks": []}) == (None, 0)
    # Landmarks that fit exactly report what they measured — a residual at the numerical floor — rather
    # than a substituted number. The ring is then too small to see, which is what a perfect fit means.
    clean, clean_n = ms.refit_worst_residual_um(_manifest(_clean_stages()))
    assert clean_n == 6 and clean is not None and clean < 1e-6


def test_a_refused_fit_yields_no_error_circle_radius_at_all():
    """A residual recovered from landmarks that contradict each other is the contradiction, not an
    accuracy. The sign flip fits at ~1800 µm RMS; drawing a ring of that radius around every measured
    point would assert a position accuracy the size of the well."""
    stages = _clean_stages()
    stages[2] = [stages[2][0], -stages[2][1]]
    man = _manifest(stages)
    assert ms.refit(man)["refusal"], "control: this fit is supposed to be refused"
    assert ms.refit_worst_residual_um(man) == (None, 0)
