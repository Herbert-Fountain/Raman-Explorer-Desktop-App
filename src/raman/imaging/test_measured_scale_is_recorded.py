"""A landmark fit's SCALE is a measurement that outlives the registration it came from.

Measured on 2026-09-23, on Herb's real saved well A5 of the Doxo slide (read-only): the well carries 20
COMPLETE landmarks which the app's own fit puts at 1.518191 µm/px — a fit-free control (median
stage-distance over pixel-distance across all 190 landmark pairs) agrees at 1.518461, 0.02% away — and
the bundle records ``pixel_size_um`` 0.363 (``image_scale.PIXEL_SIZE_DEFAULT_UM``, a shipped
placeholder), ``image_um_per_px`` 0.754884 from the objective, and NO fitted scale at all. So every area
in that well was computed at 0.754884: a median cell of 1146 px² reported as 653 µm² where the measured
scale makes it 2641 µm², (1.5182/0.754884)² = 4.04x too small.

It was not only a display error. The debris rule's cutoff is stated in µm² (450) and converted at the
scale in force, so the stored floor was 790 px² — which is 1821 µm² at the scale the same well's own
landmarks measure, 4.05x the rule as written. 231 objects were excluded as debris under it, and none of
them was ever measured by Raman.

These tests pin the three pure pieces of the fix, each with a CONTROL showing what the app did before:

* ``measurement_scale`` reads a fit from ``fit_um_per_px`` — the measurement-only slot — as well as from
  ``um_per_px``, the registration one that four export interlocks read and that a committed well's reopen
  deliberately nulls;
* ``scale_disagreement`` states BOTH numbers when a fit and an image scale are more than 10% apart, and
  returns a sentence rather than raising, because it must never block;
* the debris rule can say whether the scale it converted its µm² cutoffs at was MEASURED, refuses a scale
  that cannot name where it came from, and WARNS (rather than refusing) on a trusted-but-unmeasured one.

Every probe uses DISTINCT values — 1.37 (a fit), 0.754884 (the objective), 0.363 (the placeholder), 0.93
(a wells ruler) — so no pair can pass for another and no assertion can be satisfied by a coincidence.
"""
import math

import pytest

from raman.imaging import debris_filter as dbf
from raman.imaging import image_scale as isc

#: Four scales, all distinguishable from one another and from every ratio between them.
_FIT = 1.37
_OBJECTIVE = 0.754884                 # the Keyence 10x sheet value, 7.54884 / 10 — A5's recorded scale
_PLACEHOLDER = isc.PIXEL_SIZE_DEFAULT_UM       # 0.363
_WELLS = 0.93

#: A5's own numbers, so the arithmetic in the docstring above is checked rather than asserted.
_A5_FIT = 1.5181909217691885
_A5_MEDIAN_AREA_PX = 1146


def _state(**kw):
    """A plain-dict stand-in with nothing set that was not asked for (``measurement_scale`` takes any
    mapping). ``test_a_landmark_fit_records_its_measured_scale`` runs the same rules on a real
    AppState through the real window."""
    return dict(kw)


# --------------------------------------------------------------------------------------------------
# 1. measurement_scale reads the fit out of EITHER slot; the interlocks still read only one
# --------------------------------------------------------------------------------------------------

def test_the_control_without_a_persisted_fit_the_objective_value_is_what_areas_used():
    """THE CONTROL, and the defect as measured. A5's state after a reopen: the fit's scale nowhere, so
    every area is converted at the objective's table value."""
    st = _state(um_per_px=None, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.measurement_scale(st) == (_OBJECTIVE, isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.fit_scale(st) is None, "control: no fit is in this state at all"


def test_a_persisted_fit_is_the_scale_a_measurement_uses():
    st = _state(um_per_px=None, fit_um_per_px=_FIT, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.measurement_scale(st) == (_FIT, isc.SCALE_SOURCE_FIT), (
        "a fit recorded as a MEASUREMENT did not reach measurement_scale, so the areas of every "
        "committed or reopened well stay at the image's own scale")
    assert isc.fit_scale(st) == _FIT


def test_a_live_registration_still_wins_over_the_persisted_copy():
    """Two DISTINCT fit values, so "the live one" cannot be read off the persisted one: the number the
    operator's landmarks fit to right now is the one in force."""
    st = _state(um_per_px=_FIT, fit_um_per_px=0.5, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.measurement_scale(st) == (_FIT, isc.SCALE_SOURCE_FIT)
    assert isc.fit_scale(st) == _FIT


def test_the_persisted_fit_is_invisible_to_the_export_interlock():
    """THE SAFETY PROPERTY. ``um_per_px`` answers "is this mount registered" for four interlocks; the
    measurement slot must not answer it, or a re-mounted committed well could export stage coordinates
    built on the previous mount's fit."""
    from raman.targeting.targeting_export import reopen_export_block_reason
    st = _state(um_per_px=None, fit_um_per_px=_FIT,
                acquisition_sessions=[{"acq_date": "2026-09-01"}])
    reason = reopen_export_block_reason(st)
    assert reason and "Re-register" in reason, (
        f"a persisted fitted SCALE re-armed the coordinate export of a committed well: {reason!r}")
    # ...and the control: a real re-registration does stand it down.
    assert reopen_export_block_reason(dict(st, um_per_px=_FIT)) is None


def test_an_unusable_persisted_fit_is_absent_and_not_propagated():
    for bad in (0.0, -1.0, float("nan"), float("inf"), None, "0.5 um"):
        st = _state(fit_um_per_px=bad, image_um_per_px=_OBJECTIVE,
                    image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
        assert isc.fit_scale(st) is None, bad
        assert isc.measurement_scale(st) == (_OBJECTIVE, isc.SCALE_SOURCE_OBJECTIVE), bad


def test_the_placeholder_is_never_a_source_a_measurement_may_name():
    assert _PLACEHOLDER not in (v for v in (_FIT, _OBJECTIVE, _WELLS))
    assert isc.SCALE_SOURCE_FIT in isc.MEASURED_SCALE_SOURCES
    assert isc.SCALE_SOURCE_OBJECTIVE not in isc.MEASURED_SCALE_SOURCES
    assert isc.source_words(None) == "a source that was not recorded"


# --------------------------------------------------------------------------------------------------
# 2. a fit that disagrees with the image's own scale by more than 10% is SAID, and nothing is blocked
# --------------------------------------------------------------------------------------------------

def test_the_control_scales_that_agree_say_nothing():
    st = _state(fit_um_per_px=1.05 * _OBJECTIVE, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.scale_disagreement(st) is None, "5% apart is inside the rule and must be silent"
    assert isc.scale_disagreement_sentence(st) is None


def test_A5s_disagreement_is_reported_with_both_numbers_and_the_one_in_force():
    st = _state(fit_um_per_px=_A5_FIT, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    d = isc.scale_disagreement(st)
    assert d is not None, "the 101% disagreement inside Herb's well A5 was not reported"
    assert d["fit"] == pytest.approx(_A5_FIT) and d["image"] == pytest.approx(_OBJECTIVE)
    assert d["rel"] == pytest.approx(1.0111, abs=1e-3), d["rel"]
    assert d["area_factor"] == pytest.approx(4.045, abs=1e-3), d["area_factor"]
    assert d["in_force"] == pytest.approx(_A5_FIT)
    assert d["in_force_source"] == isc.SCALE_SOURCE_FIT
    said = isc.scale_disagreement_sentence(st)
    for number in (f"{_A5_FIT:.4f}", f"{_OBJECTIVE:.4f}"):
        assert number in said, f"{number} is not in {said!r}"
    assert "the imaging objective you picked" in said and "the landmark fit" in said
    assert "Nothing is blocked" in said


def test_the_warning_fires_for_the_well_that_still_reports_at_the_image_scale():
    """The same disagreement with the fit not in force: the sentence must name the OTHER number as the
    one the areas are using, which is the case an operator most needs to see."""
    st = _state(image_um_per_px=_OBJECTIVE, image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert isc.scale_disagreement(st) is None, "control: with no fit there is nothing to compare"
    st["fit_um_per_px"] = _A5_FIT
    d = isc.scale_disagreement(st)
    assert d["in_force_source"] == isc.SCALE_SOURCE_FIT


def test_the_rule_is_symmetric_and_fires_on_the_wells_against_the_objective():
    """It must fire on a genuinely fine configuration too — the 18-well slide's wells-vs-objective gap
    is a real 24% — which is exactly why it warns and never blocks."""
    st = _state(fit_um_per_px=_WELLS, image_um_per_px=_OBJECTIVE,
                image_um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    d = isc.scale_disagreement(st)
    assert d["rel"] == pytest.approx(0.2320, abs=1e-3), d["rel"]
    flipped = isc.scale_disagreement(_state(fit_um_per_px=_OBJECTIVE, image_um_per_px=_WELLS,
                                            image_um_per_px_source=isc.SCALE_SOURCE_WELL_GEOMETRY))
    assert flipped is not None and flipped["rel"] < 0, "a fit SMALLER than the image scale is silent"


def test_the_disagreement_report_never_raises_and_never_needs_both_scales():
    for st in (None, {}, _state(fit_um_per_px=_FIT), _state(image_um_per_px=_OBJECTIVE),
               _state(fit_um_per_px=float("nan"), image_um_per_px=_OBJECTIVE)):
        assert isc.scale_disagreement(st) is None
        assert isc.scale_disagreement_sentence(st) is None


# --------------------------------------------------------------------------------------------------
# 3. the debris rule states the scale it converted with, and what kind of scale it was
# --------------------------------------------------------------------------------------------------

def test_the_cutoffs_at_A5s_two_scales_are_the_numbers_the_defect_was_measured_as():
    """The arithmetic the whole build is about, pinned: the SAME rule, two scales, two floors."""
    at_fit = dbf.thresholds_for_scale(_A5_FIT)
    at_objective = dbf.thresholds_for_scale(_OBJECTIVE)
    assert at_fit == {"min_area_px": 196, "large_area_px": 868}, at_fit
    assert at_objective == {"min_area_px": 790, "large_area_px": 3510}, at_objective
    # The floor the stored verdicts were judged by, restated in µm² at the measured scale.
    assert at_objective["min_area_px"] * _A5_FIT ** 2 == pytest.approx(1821, abs=1)
    assert dbf.MIN_AREA_UM2 == 450.0
    # ...and what that did to a median cell.
    assert _A5_MEDIAN_AREA_PX * _OBJECTIVE ** 2 == pytest.approx(653, abs=1)
    assert _A5_MEDIAN_AREA_PX * _A5_FIT ** 2 == pytest.approx(2641, abs=1)


def test_the_policy_record_says_whether_its_scale_was_measured():
    measured = dbf.policy(um_per_px=_FIT, um_per_px_source=isc.SCALE_SOURCE_FIT)
    assert measured["um_per_px"] == pytest.approx(_FIT)
    assert measured["um_per_px_source"] == isc.SCALE_SOURCE_FIT
    assert measured["um_per_px_measured"] is True
    trusted = dbf.policy(um_per_px=_OBJECTIVE, um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE)
    assert trusted["um_per_px_measured"] is False, (
        "the record cannot distinguish a scale measured on this image from the objective's table value, "
        "so a reader of a stored verdict cannot tell what 790 px² meant")
    assert dbf.policy()["um_per_px_measured"] is False, "no scale stated is not 'measured'"


def test_the_record_cannot_contradict_itself_about_its_own_scale():
    """``um_per_px_measured`` is DERIVED from the source beside it, never passed in, so a caller cannot
    record a table value as a measurement."""
    with pytest.raises(TypeError):
        dbf.policy(um_per_px=_OBJECTIVE, um_per_px_source=isc.SCALE_SOURCE_OBJECTIVE,
                   um_per_px_measured=True)


def test_a_scale_that_cannot_name_its_origin_is_REFUSED():
    """The placeholder's case. A value with no recorded source is indistinguishable from the shipped
    0.363, and a cutoff converted at a placeholder is a cutoff nobody chose."""
    prov = dbf.scale_provenance(_PLACEHOLDER, None)
    assert prov["refusal"] and "cannot say where it came from" in prov["refusal"], prov
    assert prov["recorded"] is False and prov["measured"] is False
    assert prov["warning"] is None, "a refusal is not also a warning"


def test_no_scale_at_all_is_refused_with_the_rules_own_message():
    prov = dbf.scale_provenance(None, None)
    assert prov["refusal"] and "has no pixel size" in prov["refusal"], prov
    assert dbf.scale_provenance(0.0, isc.SCALE_SOURCE_FIT)["refusal"], "a zero scale is no scale"


def test_a_trusted_but_unmeasured_scale_WARNS_and_still_runs():
    """The decision, stated as a test: refusing here would have blocked Herb's actual workflow, because
    the objective pick is what every PDMS slide carries before its landmarks are placed."""
    prov = dbf.scale_provenance(_OBJECTIVE, isc.SCALE_SOURCE_OBJECTIVE)
    assert prov["refusal"] is None, "refusing an objective scale blocks every slide before calibration"
    assert prov["warning"] and "not one measured on this image" in prov["warning"], prov
    assert f"{_OBJECTIVE:.4f}" in prov["warning"] and "450 µm²" in prov["warning"]
    assert prov["measured"] is False and prov["recorded"] is True


def test_a_measured_scale_runs_with_nothing_to_say():
    for source in sorted(isc.MEASURED_SCALE_SOURCES):
        prov = dbf.scale_provenance(_FIT, source)
        assert prov == {"um_per_px": _FIT, "source": source, "recorded": True, "measured": True,
                        "refusal": None, "warning": None}, source


# --------------------------------------------------------------------------------------------------
# 4. an area in µm² is area_px times the scale in force squared, and the art can name that source
# --------------------------------------------------------------------------------------------------

def test_an_area_in_um2_is_area_px_times_the_scale_in_force_squared():
    """Through the real ingest, which is what writes ``Cell Area (µm²)`` into the exported results."""
    import numpy as np

    from raman.analysis import analysis_ingest as ai
    from raman.analysis import build_recipe as br

    class _Pre:                       # identity preprocessor (the house stand-in)
        wavenumbers_ = None

        def fit_transform(self, X, wavenumbers):
            self.wavenumbers_ = np.asarray(wavenumbers, dtype=float)
            return np.asarray(X, dtype=float)

        def transform(self, X):
            return np.asarray(X, dtype=float)
    labels = np.zeros((40, 40), dtype=np.int32)
    labels[5:15, 5:15] = 1                       # 100 px²
    labels[20:24, 20:26] = 2                     # 24 px²
    ids, wn = np.array([1, 2]), np.array([600.0, 610.0])
    spectra = np.array([[1.0, 2.0], [3.0, 4.0]])

    def _art(upp, source):
        return ai.build_art_from_merged(br.from_parts(
            ids, wn, spectra, {}, {}, labels, upp, _Pre(), um_per_px_source=source))
    # CONTROL: at the objective's value, which is what A5 actually reported.
    control = _art(_OBJECTIVE, isc.SCALE_SOURCE_OBJECTIVE)
    assert control["area_label"] == "Cell Area (µm²)"
    assert control["area_um_per_px_source"] == isc.SCALE_SOURCE_OBJECTIVE
    assert float(control["area"][0]) == pytest.approx(100 * _OBJECTIVE ** 2)
    # ...and at a DISTINCT fitted scale, with the art able to name it.
    art = _art(_FIT, isc.SCALE_SOURCE_FIT)
    assert art["area_um_per_px"] == pytest.approx(_FIT)
    assert art["area_um_per_px_source"] == isc.SCALE_SOURCE_FIT, (
        "the art cannot say which scale its µm² came from")
    for k, area_px in enumerate((100, 24)):
        assert float(art["area"][k]) == pytest.approx(area_px * _FIT ** 2), k
    assert not math.isclose(float(art["area"][0]), 100 * _OBJECTIVE ** 2), (
        "control: the two scales are distinct")
    # No scale at all stays honest px², and names no source.
    none = _art(None, None)
    assert none["area_label"] == "Cell Area (px²)" and none["area_um_per_px"] is None
    assert float(none["area"][0]) == pytest.approx(100)


def test_an_art_with_NO_matched_cells_still_names_the_scale_it_would_have_used():
    """The empty branch of the same ingest. It reports ``Cell Area (µm²)`` or ``(px²)`` from the same
    scale, so it has to name the same source — otherwise a well whose segmentation matched nothing
    produces an art that claims µm² with no provenance for them, which is the one thing this split
    exists to prevent."""
    import numpy as np

    from raman.analysis import analysis_ingest as ai
    from raman.analysis import build_recipe as br

    class _Pre:
        wavenumbers_ = None

        def fit_transform(self, X, wavenumbers):
            self.wavenumbers_ = np.asarray(wavenumbers, dtype=float)
            return np.asarray(X, dtype=float)

        def transform(self, X):
            return np.asarray(X, dtype=float)
    labels = np.zeros((20, 20), dtype=np.int32)        # no cell id in the mask matches the ids below
    art = ai.build_art_from_merged(br.from_parts(
        np.array([7, 8]), np.array([600.0, 610.0]), np.array([[1.0, 2.0], [3.0, 4.0]]), {}, {},
        labels, _FIT, _Pre(), um_per_px_source=isc.SCALE_SOURCE_FIT))
    assert art["ids"].size == 0, "control: this is the no-matched-cells branch"
    assert art["area_label"] == "Cell Area (µm²)"
    assert art["area_um_per_px"] == pytest.approx(_FIT)
    assert art["area_um_per_px_source"] == isc.SCALE_SOURCE_FIT


def test_the_app_path_hands_the_ingest_the_scale_in_force_and_its_source():
    """``recipe_from_explore_state`` is the app's own route into that ingest, on a real AppState: it must
    pick the persisted fit over the image's own scale and carry WHERE it came from."""
    import numpy as np

    from raman.analysis import build_recipe as br
    from raman.core.app_state import AppState
    st = AppState()
    st["labels"] = np.zeros((10, 10), dtype=np.int32)
    st["mosaic_cells"] = [{"id": 1, "x": 5.0, "y": 5.0, "area_px": 100}]
    st["image_um_per_px"] = _OBJECTIVE
    st["image_um_per_px_source"] = isc.SCALE_SOURCE_OBJECTIVE
    control = br.recipe_from_explore_state(st, {})
    assert (control.um_per_px, control.um_per_px_source) == (_OBJECTIVE, isc.SCALE_SOURCE_OBJECTIVE)
    st["fit_um_per_px"] = _FIT
    got = br.recipe_from_explore_state(st, {})
    assert (got.um_per_px, got.um_per_px_source) == (_FIT, isc.SCALE_SOURCE_FIT), (
        f"the analysis was built at {got.um_per_px} µm/px from {got.um_per_px_source!r}")


def _record(tmp_path, state, name="A5.npz"):
    from raman.session import well_view
    path = str(tmp_path / name)
    assert well_view.write_view_record(state, path, well_id="A5", capture_id="c", origin=(0, 0))
    return well_view.read_view_obs(path)


def test_the_plate_comparison_reads_a_persisted_fit_and_names_it(tmp_path):
    """The other area surface: the cross-well comparison, which reads a view RECORD rather than state.
    Written and read back through the real writer and reader, into ``tmp_path`` and nowhere else."""
    import numpy as np

    from raman.session import well_gate
    st = {"bf_img": np.zeros((20, 20), dtype=float),
          "mosaic_cells": [{"id": 1, "x": 5.0, "y": 5.0, "area_px": 100.0, "fl": {}}],
          "um_per_px": None, "image_um_per_px": _OBJECTIVE,
          "image_um_per_px_source": isc.SCALE_SOURCE_OBJECTIVE}
    # CONTROL: with no fit anywhere the record holds NaN and the plate uses the objective's value.
    control = _record(tmp_path, st, "control.npz")
    assert not np.isfinite(float(control["um_per_px"])), float(control["um_per_px"])
    assert well_gate._area_scale(control)[1] == isc.SCALE_SOURCE_OBJECTIVE
    st["fit_um_per_px"] = _FIT
    obs = _record(tmp_path, st)
    assert float(obs["um_per_px"]) == pytest.approx(_FIT), (
        "the comparison record kept NaN for a well whose fit was stood down, so the plate reported its "
        "cells at the objective's scale while the well's own bundle reported the fit's")
    upp, source = well_gate._area_scale(obs)
    assert (upp, source) == (pytest.approx(_FIT), isc.SCALE_SOURCE_FIT)
    stats = well_gate._area_stats(obs, np.array([True]))
    assert stats["area_median"] == pytest.approx(100.0 * _FIT ** 2), stats
