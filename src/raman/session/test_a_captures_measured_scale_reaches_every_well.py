"""A landmark fit measures the CAPTURE, not the well it happened to be placed in.

Herb's decision, 2026-09-23: *"use the Raman measured coords to determine the pixel size when Raman
coord data is available"*. The WITec stage is a calibrated ruler and the objective table is a lookup, so
wherever paired landmarks exist their fit is the pixel size of record and the objective's number becomes
the cross-check. On his well A5 the fit is 1.518191 µm/px from 20 landmarks (RMS 2.19 µm) against the
Keyence 10x table's 0.754884 — a ratio of 2.011, the save-time downsample this project has measured
before, and an area factor of 4.045.

The consequence the previous leg left open, and what this file pins. Every one of the 15 wells of
``cap_b476eda955e76a96`` is the SAME image at the SAME magnification — one bright field, one SHA-256,
cut fifteen ways — so a fit obtained in A5 is a measurement of that capture's pixel size and not of A5.
Before this build A5 alone reported at its fit while A1..C5 stayed at the objective's value, and the
cross-well comparison table pooled square micrometres converted at two different scales.

What a capture-level scale is NOT. It is a SCALE and never a REGISTRATION: A5's landmark pixels are
well-local ([137.8, 1635.2] inside its 3132x3132 crop, with a crop origin of [21132, 252]), so its
pixel->stage map is meaningless in A1's frame. Only the magnitude ``abs(cal.transform.a)`` is
frame-independent, and that is exactly and only what travels. So a well that has not been registered
ITSELF still refuses to export stage coordinates, although its areas are now measured — the test below
drives both refusals, control first.

Every test states its control first, and the numbers are deliberately distinct: a fit of 1.37 µm/px
against an image scale of 0.9 µm/px (+52.2%, area factor 2.317), so no assertion here can pass on a
coincidence between two scales or on a ratio between them.
"""
import inspect
import json
import re
import zipfile

import numpy as np
import pytest

from raman.core import app_state as _as
from raman.imaging import image_scale as _isc
from raman.session import capture_scale as _cscale
from raman.session import experiment_store as _store
from raman.session import manifest_scale as _mscale
from raman.session import well_gate as _wg
from raman.session.experiment import new_experiment

_FIT = 1.37              # what the capture's paired landmarks measure
_OBJECTIVE = 0.9         # this image's own scale, from the objective table
_CAP = "cap_b476eda955e76a96"        # Herb's real capture id (its bright field's first 16 hex digits)


# --------------------------------------------------------------------------------------------------
# fixtures: real bundles and a real experiment index, built from manifests alone
# --------------------------------------------------------------------------------------------------

def _paired(upp, n=4):
    """``n`` landmarks whose stage micrometres are their pixels times ``upp`` — a fit of exactly ``upp``
    at RMS 0, so a residual in an assertion below is a residual this code introduced."""
    pts = [(10.0, 12.0), (400.0, 30.0), (90.0, 500.0), (350.0, 420.0), (220.0, 260.0)][:n]
    return [{"pixel": [x, y], "stage": [1000.0 + x * upp, 2000.0 + y * upp]} for x, y in pts]


def _unpaired(n=4):
    """The 14 siblings' real state: landmark rows that carry neither a pixel nor a stage coordinate."""
    return [{"pixel": None, "stage": None} for _ in range(n)]


def _manifest(landmarks, *, fit=None, capture=_CAP, image=_OBJECTIVE):
    man = {"landmarks": landmarks,
           "image_um_per_px": image, "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE,
           "pixel_size_um": _isc.PIXEL_SIZE_DEFAULT_UM,
           "bright_field": ({"shared": {"capture": capture}} if capture else {})}
    if fit is not None:
        man["fit_um_per_px"] = fit
    return man


def _write_bundle(path, manifest, cells_csv=None):
    with zipfile.ZipFile(str(path), "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        if cells_csv is not None:
            zf.writestr("mosaic_cells.csv", cells_csv)


def _experiment(tmp_path, wells, *, cells_csv=None):
    """An experiment folder whose wells are cut from one capture. ``wells`` maps a well id to the µm/px
    its own landmarks fit, or None for a sibling whose landmarks were never paired."""
    folder = tmp_path / "Doxo.rexp"
    (folder / "wells").mkdir(parents=True)
    (folder / "views").mkdir()
    exp = new_experiment("Doxo", experiment_id="e1")
    exp.folder = str(folder)
    exp.captures[_CAP] = {"bf": "slide.tif", "fl": None, "um_per_px": None, "acquired_at": None}
    for wid, upp in wells.items():
        path = folder / "wells" / f"{wid}.zip"
        _write_bundle(path, _manifest(_paired(upp) if upp else _unpaired()), cells_csv=cells_csv)
        h = exp.ensure_well(wid)
        h.bundle_path = str(path)
        h.source = {"kind": "crop", "capture": _CAP, "roi": [0, 0, 100, 100]}
    _store.write_index(exp)
    return folder, exp


def _detail(upp=_FIT, **over):
    rec = {"um_per_px": upp, "measured_in": "A5", "n_landmarks": 20, "rms_um": 2.19,
           "origin": "recovered", "measured_at": "2026-09-23T10:00:00"}
    rec.update(over)
    return rec


# --------------------------------------------------------------------------------------------------
# 1. the fit is recorded AGAINST THE CAPTURE, with its provenance
# --------------------------------------------------------------------------------------------------

def test_a_fit_in_one_well_becomes_the_captures_measured_scale_with_its_provenance(tmp_path):
    folder, exp = _experiment(tmp_path, {"A1": None, "A2": None, "A5": _FIT})
    assert "fit" not in exp.captures[_CAP], "control: nothing is recorded before the wells are read"

    _store.sync_wells(exp)

    rec = exp.captures[_CAP]["fit"]
    assert rec["um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert rec["measured_in"] == "A5", "which well it was measured in"
    assert rec["n_landmarks"] == 4, "how many complete landmarks"
    assert rec["rms_um"] == pytest.approx(0.0, abs=1e-6), "the fit RMS"
    assert rec["measured_at"], "and the date"
    assert rec["origin"] == "recovered"
    # It survives the index, and it does NOT touch the capture's existing um_per_px — that one feeds the
    # figure board's drawn scale bar through well_source.resolve_source, and filling it here would start
    # drawing bars whose provenance nobody stated.
    _store.write_index(exp)
    back = _store.load_experiment(str(folder))
    assert back.captures[_CAP]["fit"]["um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert back.captures[_CAP]["um_per_px"] is None


def test_the_capture_fact_is_rebuilt_from_the_wells_when_an_older_build_drops_the_key(tmp_path):
    """The index is not the only thing that moves: an older build rewrites ``experiment.json`` and drops
    keys it does not know. The fact has ONE ultimate source — a well bundle's own paired landmarks — so
    the next open puts it back."""
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    _store.write_index(exp)
    raw = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    raw["captures"][_CAP].pop("fit")
    raw["captures"][_CAP].pop("fit_probe", None)
    (folder / "experiment.json").write_text(json.dumps(raw), encoding="utf-8")

    reopened = _store.load_experiment(str(folder))
    assert "fit" not in reopened.captures[_CAP], "control: the key really is gone"
    _store.sync_wells(reopened)
    assert reopened.captures[_CAP]["fit"]["um_per_px"] == pytest.approx(_FIT, rel=1e-9)


def test_a_fit_measured_in_a_missing_well_is_kept(tmp_path):
    """2026-10-19 (never drop entries). The well that measured the capture's pixel size is not on this PC
    — a partial copy, an unplugged drive. Its measurement must survive the open (which rewrites the index),
    not be popped for want of a bundle to re-read it from."""
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    _store.write_index(exp)
    before = dict(exp.captures[_CAP]["fit"])
    (folder / "wells" / "A5.zip").unlink()

    reopened = _store.sync_wells(_store.load_experiment(str(folder)))
    assert reopened.captures[_CAP].get("fit") == before
    _store.write_index(reopened)
    again = _store.load_experiment(str(folder))
    assert again.captures[_CAP].get("fit") == before


def test_a_recorded_capture_fit_must_vouch_for_itself_or_it_is_refused(tmp_path):
    """A stored capture scale has no landmarks beside it to re-check, so the READER applies the same two
    refusals ``manifest_scale`` applies to a recovery: the 5 µm RMS ceiling and the plausibility bounds.
    Without them a degenerate number makes every object in every well of the capture debris while the
    record says its scale was measured."""
    ok, refusal = _cscale.believable(_detail())
    assert ok is not None and refusal is None, "control: a 2.19 µm fit at 1.37 µm/px is believable"
    for bad in (_detail(2.1e-15), _detail(rms_um=99.4), _detail(rms_um=1800.0), _detail(None)):
        got, why = _cscale.believable(bad)
        assert got is None and why, f"{bad} was accepted as a measured pixel size"
    assert _cscale.capture_fit({_CAP: {"fit": _detail(rms_um=99.4)}}, _CAP) is None


# --------------------------------------------------------------------------------------------------
# 2. a sibling with no fit of its own reports at the capture's scale, and SAYS where it came from
# --------------------------------------------------------------------------------------------------

def test_a_sibling_with_no_fit_of_its_own_reports_at_the_captures_scale_and_names_where_it_came_from(
        tmp_path):
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    _store.write_index(exp)
    a1 = str(folder / "wells" / "A1.zip")
    with zipfile.ZipFile(a1) as zf:
        man = json.loads(zf.read("manifest.json"))
    assert _mscale.manifest_measurement_scale(man) == (pytest.approx(_OBJECTIVE),
                                                       _isc.SCALE_SOURCE_OBJECTIVE), \
        "control: on its own A1 can only offer the objective's number"

    detail = _cscale.capture_fit_for_bundle(a1)
    assert detail["um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert detail["measured_in"] == "A5"

    state = {"image_um_per_px": _OBJECTIVE, "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}
    _isc.remember_capture_fit(state, detail)
    upp, source = _isc.measurement_scale(state)
    assert upp == pytest.approx(_FIT, rel=1e-9)
    assert source == _isc.SCALE_SOURCE_CAPTURE_FIT, "and NOT landmark_fit: A1 has no landmarks"
    words = _isc.in_force_words(state)
    assert "A5" in words, f"the well it was measured in has to be named: {words}"
    assert "4 landmarks" in words and "RMS 0.00" in words, words


def test_the_new_tag_is_a_named_measured_source_and_not_the_wells_own_fit():
    """Three readers break on a false ``landmark_fit``: the comparison table's Pixel Size From column
    would name a fit A1 does not have, ``view_repair._existing_provenance`` DROPS a source equal to
    ``landmark_fit`` (so a repair would strip the provenance and leave a bare number), and
    ``targeting_session._restore_image_scale`` requires a source it can name."""
    tag = _isc.SCALE_SOURCE_CAPTURE_FIT
    assert tag != _isc.SCALE_SOURCE_FIT
    assert tag in _isc.SCALE_SOURCE_WORDS, "it has to be namable to the operator"
    assert tag in _isc.MEASURED_SCALE_SOURCES, "a stage-measured scale IS a measurement of this image"
    assert _isc.source_words(tag) != _isc.source_words(None)


def test_the_comparison_table_converts_a_siblings_areas_at_the_captures_scale_and_names_it():
    record = {"area_px": np.array([1000.0, 2000.0]), "um_per_px": _FIT,
              "image_um_per_px": _OBJECTIVE, "um_per_px_source": _isc.SCALE_SOURCE_CAPTURE_FIT}
    keep = np.array([True, True])
    control = _wg._area_stats({**record, "um_per_px": None,
                               "um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}, keep)
    assert control["area_median"] == pytest.approx(1500.0 * _OBJECTIVE ** 2), \
        "control: with no capture scale the same objects report at the objective's number"

    stats = _wg._area_stats(record, keep)
    assert stats["area_um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert stats["area_scale_source"] == _isc.SCALE_SOURCE_CAPTURE_FIT
    assert stats["area_median"] == pytest.approx(1500.0 * _FIT ** 2)
    assert stats["area_median"] / control["area_median"] == pytest.approx((_FIT / _OBJECTIVE) ** 2)


def test_a_view_record_written_for_a_sibling_carries_the_captures_scale_under_the_new_tag(tmp_path):
    from raman.session.well_view import write_view_record
    state = {"bf_img": np.zeros((8, 8), dtype=float), "mosaic_cells": [], "fl": {},
             "image_um_per_px": _OBJECTIVE, "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}
    path = str(tmp_path / "A1.npz")
    write_view_record(state, path, well_id="A1", capture_id=_CAP, origin=(0, 0))
    with np.load(path, allow_pickle=False) as z:
        assert not np.isfinite(float(z["um_per_px"])), \
            "control: with no fit anywhere the record states no fitted scale"

    _isc.remember_capture_fit(state, _detail())
    write_view_record(state, path, well_id="A1", capture_id=_CAP, origin=(0, 0))
    with np.load(path, allow_pickle=False) as z:
        assert float(z["um_per_px"]) == pytest.approx(_FIT, rel=1e-9)
        assert str(z["um_per_px_source"]) == _isc.SCALE_SOURCE_CAPTURE_FIT


def test_repairing_a_siblings_record_keeps_the_captures_scale_under_its_own_tag(tmp_path):
    """A repair must RECOVER a value, not merely avoid losing it — and must not re-label it on the way.
    ``_existing_provenance`` deliberately DROPS a source equal to ``landmark_fit``; a capture-measured
    scale carried through that branch would come back as a bare number, or worse as a fit this well does
    not have."""
    from raman.session import view_repair as _vr
    from raman.session.well_view import write_view_record
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    _store.write_index(exp)
    state = {"bf_img": np.zeros((8, 8), dtype=float), "mosaic_cells": [], "fl": {},
             "image_um_per_px": _OBJECTIVE, "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE,
             "fit_um_per_px": _FIT}
    own_path = str(tmp_path / "A5.npz")
    write_view_record(state, own_path, well_id="A5", capture_id=_CAP, origin=(0, 0))
    own = _vr._existing_provenance(own_path)
    assert own.get("um_per_px") == pytest.approx(_FIT),         "control: a well's OWN fit still comes back as its own fit"
    assert "capture_fit_um_per_px" not in own

    state["fit_um_per_px"] = None
    _isc.remember_capture_fit(state, _detail())
    sib_path = str(tmp_path / "A1.npz")
    write_view_record(state, sib_path, well_id="A1", capture_id=_CAP, origin=(0, 0))
    prior = _vr._existing_provenance(sib_path)
    assert prior.get("capture_fit_um_per_px") == pytest.approx(_FIT)
    assert "um_per_px" not in prior, "a sibling's record must not come back as a fit of its own"
    assert prior.get("image_um_per_px_source") != _isc.SCALE_SOURCE_CAPTURE_FIT,         "and the tag must not be filed as the IMAGE's own origin"
    # ...and a record written before the capture's scale was known recovers it from the index.
    assert _vr._capture_fit_um_per_px(str(folder / "wells" / "A1.zip")) == pytest.approx(_FIT, rel=1e-9)


# --------------------------------------------------------------------------------------------------
# 3. a well with its own fit keeps its own, and a disagreement is REPORTED, never averaged
# --------------------------------------------------------------------------------------------------

def test_a_well_with_its_own_fit_keeps_it_and_the_capture_disagreement_is_reported_not_averaged():
    state = {"fit_um_per_px": _FIT, "image_um_per_px": _OBJECTIVE,
             "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}
    _isc.remember_capture_fit(state, _detail(1.6))
    upp, source = _isc.measurement_scale(state)
    assert upp == pytest.approx(_FIT, rel=1e-9), "its own fit stands"
    assert source == _isc.SCALE_SOURCE_FIT

    said = _isc.capture_fit_disagreement_sentence(state)
    assert said and "1.3700" in said and "1.6000" in said and "A5" in said, said
    assert "1.4850" not in said, f"the two were averaged: {said}"
    assert "averaged" in said, said


def test_a_capture_fit_that_agrees_with_the_wells_own_says_nothing():
    """The control, and the case that must stay quiet. Two honest fits on the same capture agree to a
    fraction of a percent: A5's 20-landmark fit and a fit-free control over all 190 landmark pairs agree
    to 0.018%, and the pairwise SD is 0.55% of the scale."""
    state = {"fit_um_per_px": _FIT, "image_um_per_px": _OBJECTIVE,
             "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}
    _isc.remember_capture_fit(state, _detail(_FIT * 1.002))
    assert _isc.CAPTURE_FIT_AGREEMENT_TOL < _isc.SCALE_DISAGREEMENT_TOL, \
        "a fit is held to its capture far more tightly than to the objective table"
    assert _isc.capture_fit_disagreement_sentence(state) is None


def test_two_wells_of_one_capture_whose_own_fits_disagree_are_both_named(tmp_path):
    folder, exp = _experiment(tmp_path, {"A5": _FIT, "B5": _FIT * 1.4, "C1": None})
    report = _cscale.sync_capture_fits(exp)
    clash = report["disagreements"]
    assert len(clash) == 1, report
    assert {clash[0]["kept"], clash[0]["other"]} == {"A5", "B5"}
    assert exp.captures[_CAP]["fit"]["um_per_px"] == pytest.approx(
        _FIT, rel=1e-9), "the first well's fit is kept, not an average of the two"
    assert exp.captures[_CAP]["fit"]["um_per_px"] != pytest.approx((_FIT + _FIT * 1.4) / 2.0)


# --------------------------------------------------------------------------------------------------
# 4. the control: a capture with no fit anywhere still reports at the image's own scale
# --------------------------------------------------------------------------------------------------

def test_a_capture_with_no_fit_anywhere_still_reports_at_the_image_scale_named_as_such(tmp_path):
    folder, exp = _experiment(tmp_path, {"A1": None, "A2": None, "B5": None})
    _store.sync_wells(exp)
    assert "fit" not in exp.captures[_CAP], "no well of this capture can measure a pixel"
    assert _cscale.capture_fit_for_bundle(str(folder / "wells" / "A1.zip")) is None

    state = {"image_um_per_px": _OBJECTIVE, "image_um_per_px_source": _isc.SCALE_SOURCE_OBJECTIVE}
    _isc.remember_capture_fit(state, None)
    assert _isc.measurement_scale(state) == (pytest.approx(_OBJECTIVE), _isc.SCALE_SOURCE_OBJECTIVE)
    assert _isc.in_force_words(state) == _isc.source_words(_isc.SCALE_SOURCE_OBJECTIVE)


def test_a_bundle_copied_out_of_its_experiment_has_no_capture_scale_and_says_so(tmp_path):
    """Save As embeds the image and drops ``bright_field.shared``, so the capture id is gone. That is
    correct — the well then has no capture scale — and it must not fall back to another capture's."""
    lonely = tmp_path / "standalone.zip"
    _write_bundle(lonely, _manifest(_unpaired(), capture=None))
    assert _cscale.capture_fit_for_bundle(str(lonely)) is None


# --------------------------------------------------------------------------------------------------
# 5. nothing about the export interlocks changes
# --------------------------------------------------------------------------------------------------

def _summary():
    import types
    return types.SimpleNamespace(n_cells_exported=7, n_matched=7, n_dropped_outside_hull=0)


def test_a_well_that_was_never_registered_still_refuses_to_export_although_its_areas_are_measured():
    from raman.targeting import targeting_export as _tex
    st = _as.AppState()
    st["image_um_per_px"] = _OBJECTIVE
    st["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    st["landmarks"] = _unpaired()
    n_complete = 0                        # what _export_preview_state counts: pixel AND stage
    control = _tex.export_block_reason(_summary(), calibrated=n_complete >= 3, rms_ok=True)
    assert control and "landmark" in control, f"control: an unregistered well refuses: {control!r}"

    _isc.remember_capture_fit(st, _detail())
    assert _isc.measurement_scale(st) == (pytest.approx(_FIT), _isc.SCALE_SOURCE_CAPTURE_FIT)
    assert st["um_per_px"] is None, "a capture scale is a MEASUREMENT and never a registration"
    assert _tex.export_block_reason(_summary(), calibrated=n_complete >= 3, rms_ok=True) == control


def test_a_committed_well_reopens_with_measured_areas_and_its_export_still_refused():
    from raman.targeting import targeting_export as _tex
    st = _as.AppState()
    st["acquisition_sessions"] = [{"acq_date": "2026-09-22"}]
    st["um_per_px"] = 1.5
    st["landmarks"] = _paired(1.5)
    st["image_um_per_px"] = _OBJECTIVE
    st["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    assert _tex.reopen_export_block_reason(st) is None, \
        "control: a standing registration is not refused"

    assert _tex.apply_reopen_safe_state(st) is True
    _isc.remember_capture_fit(st, _detail())
    assert st["um_per_px"] is None
    assert _isc.measurement_scale(st) == (pytest.approx(_FIT), _isc.SCALE_SOURCE_CAPTURE_FIT)
    refused = _tex.reopen_export_block_reason(st)
    assert refused and "Re-register" in refused, refused


def test_no_export_interlock_reads_the_capture_scale_and_it_is_never_saved():
    """A static guard in the spirit of ``test_targeting_surface``. The four interlocks named in
    ``AppState.ImageState.um_per_px`` read ONE key; a capture scale must land nowhere near it."""
    from raman.targeting import targeting_acquisition as _tacq
    from raman.targeting import targeting_export as _tex
    key = _isc.CAPTURE_FIT_KEY
    for fn in (_tex.reopen_export_block_reason, _tex.apply_reopen_safe_state, _tex.export_block_reason,
               _tacq.AcquisitionMixin._preview_plan):
        assert key not in inspect.getsource(fn), f"{fn.__qualname__} reads the capture scale"
    cleared = re.findall(r'state\["([a-z_]+)"\] =', inspect.getsource(_tex.apply_reopen_safe_state))
    assert cleared == ["um_per_px", "landmarks"], cleared
    # Derived per open from the experiment index, so it is NOT savable — writing it into a bundle's own
    # fit_um_per_px would make a sibling claim a fit it never had — but it IS well-scoped, because
    # carrying one capture's measurement into another well's image is the 7769bbf corruption.
    assert key not in _as.SAVABLE_KEYS
    assert key in _as.well_scoped_keys()
    assert _isc.CAPTURE_FIT_PROVENANCE_KEY in _as.well_scoped_keys()


# --------------------------------------------------------------------------------------------------
# 6. decisions already stored at another scale are FLAGGED, with the factor and the count
# --------------------------------------------------------------------------------------------------

def _judged_cells(judged_at):
    from raman.imaging import debris_filter as _dbf
    thr = _dbf.thresholds_for_scale(judged_at)
    pol = _dbf.policy(min_area_px=thr["min_area_px"], large_area_px=thr["large_area_px"],
                      um_per_px=judged_at, um_per_px_source=_isc.SCALE_SOURCE_OBJECTIVE)

    def _cell(cid, area, debris):
        return {"id": cid, "area_px": area, "excluded": debris,
                "excl_reason": "debris" if debris else "",
                "debris_metrics": {"area_px": area, "p05_d": 0.9, "d_wall_px": 1000.0,
                                   "dark_frac_d": 0.0},
                "debris_policy": dict(pol)}
    return [_cell(1, 300.0, True), _cell(2, 320.0, True), _cell(3, 100.0, True),
            {"id": 4, "area_px": 1500.0, "excluded": False, "excl_reason": ""}]


def test_the_count_of_verdicts_a_rescale_would_reverse_is_derived_from_the_records_themselves():
    from raman.imaging import debris_filter as _dbf
    cells = _judged_cells(_OBJECTIVE)
    same = _dbf.count_reversals(cells, _OBJECTIVE)
    assert (same["freed"], same["become_debris"]) == (0, 0), \
        f"control: at the scale they were judged at nothing reverses: {same}"
    assert same["n_with_a_record"] == 3, "the fourth object was kept, so the rule wrote no record for it"

    at_fit = _dbf.count_reversals(cells, _FIT)
    assert at_fit["freed"] == 2, at_fit          # 300 and 320 px^2 sit above the fit's floor
    assert at_fit["become_debris"] == 0
    assert at_fit["not_rederivable"] == 0


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(_app, monkeypatch):
    """The REAL Targeting Setup window, offscreen — the same construction the branch's own tests use.
    No image is loaded: this warning reads the cells and the scale in force, nothing drawn."""
    from raman.app import dialogs
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    return _real_window()


def test_stored_verdicts_judged_at_another_scale_state_the_factor_the_count_and_OFFER_the_re_run(window):
    from raman.app.gui_flows import log_text, text_added
    from raman.imaging import debris_filter as _dbf
    tw = window
    tw._state["image_um_per_px"] = _OBJECTIVE
    tw._state["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    tw._state["mosaic_cells"] = _judged_cells(_OBJECTIVE)
    before = log_text(tw)
    tw._warn_stored_debris_scale()
    assert "judged at" not in text_added(before, log_text(tw)), \
        "control: judged at the scale still in force, this must stay quiet"

    _isc.remember_capture_fit(tw._state, _detail())
    before = log_text(tw)
    tw._warn_stored_debris_scale()
    said = text_added(before, log_text(tw))
    assert "0.9000" in said and "1.3700" in said, said
    assert f"{(_FIT / _OBJECTIVE - 1) * 100:+.1f}%" in said, said          # the factor
    assert "A5" in said, f"it has to say the fit was measured elsewhere in this capture: {said}"
    floor = _dbf.thresholds_for_scale(_OBJECTIVE)["min_area_px"]
    assert f"{floor * _FIT ** 2:.0f}" in said, said
    assert "2 " in said and "freed" in said, f"the count that would change is missing: {said}"
    assert "Restore Debris Exclusions" in said, said
    # OFFERED, never performed: not one stored verdict was touched.
    assert [c["excl_reason"] for c in tw._state["mosaic_cells"]] == ["debris", "debris", "debris", ""]
    assert all(c.get("debris_policy", {}).get("um_per_px") == _OBJECTIVE
               for c in tw._state["mosaic_cells"][:3])


def test_reopening_a_sibling_restores_the_captures_scale_and_says_where_it_came_from(tmp_path, window):
    """The live path: a session restore reads the bundle, finds no fit of this well's own, and puts the
    CAPTURE's measurement in force — saying, in the log the operator reads, which well measured it."""
    from raman.app.gui_flows import log_text, text_added
    tw = window
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    _store.write_index(exp)
    a1 = str(folder / "wells" / "A1.zip")
    with zipfile.ZipFile(a1) as zf:
        man = json.loads(zf.read("manifest.json"))

    before = log_text(tw)
    tw._restore_fit_scale(man, a1)
    said = text_added(before, log_text(tw))
    assert tw._state.get("fit_um_per_px") is None, "control: this well has no fit of its own"
    assert tw._state.get(_isc.CAPTURE_FIT_KEY) == pytest.approx(_FIT, rel=1e-9)
    assert "1.3700" in said and "A5" in said, said
    assert tw._state.get("um_per_px") is None, "a restore must not re-arm a registration"

    # ...and the fit-vs-image disagreement now fires here too, naming which scale is in force AND that
    # the fit was measured elsewhere, so 14 wells do not each assert a fit of their own.
    tw._state["image_um_per_px"] = _OBJECTIVE
    tw._state["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    sentence = _isc.scale_disagreement_sentence(tw._state)
    assert sentence and "A5" in sentence and "1.3700" in sentence and "0.9000" in sentence, sentence
    assert f"{(_FIT / _OBJECTIVE) ** 2:.2f}x" in sentence, sentence

    # A second well with a fit of its own must not keep A1's inherited number: the slot is assigned
    # unconditionally, because one AppState serves the whole run.
    with zipfile.ZipFile(str(folder / "wells" / "A5.zip")) as zf:
        own_man = json.loads(zf.read("manifest.json"))
    lonely = tmp_path / "standalone.zip"
    _write_bundle(lonely, _manifest(_paired(_FIT), capture=None))
    tw._restore_fit_scale(own_man, str(lonely))
    assert tw._state.get(_isc.CAPTURE_FIT_KEY) is None,         "a bundle outside any experiment must not keep the last well's capture scale"


# --------------------------------------------------------------------------------------------------
# 7. the report CLI states the capture's scale and its provenance, in ASCII
# --------------------------------------------------------------------------------------------------

_CELLS_CSV = ("id,area_px,excluded,excl_reason,debris_metrics,debris_policy\n"
              "1,1000.0,False,,,\n2,2000.0,False,,,\n")


def test_the_report_names_the_captures_scale_with_its_provenance_and_stays_ascii_safe(tmp_path):
    from raman.session import scale_report as _sr
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT}, cells_csv=_CELLS_CSV)
    _store.sync_wells(exp)
    _store.write_index(exp)

    rep = _sr.report(str(folder / "wells" / "A1.zip"))
    assert rep["scale_in_force"]["um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    assert rep["scale_in_force"]["source"] == _isc.SCALE_SOURCE_CAPTURE_FIT
    names = [row["name"] for row in rep["scales"]]
    assert "capture landmark fit" in names, names
    row = next(r for r in rep["scales"] if r["name"] == "capture landmark fit")
    assert row["in_force"] is True
    assert "A5" in row["note"] and "4 paired landmarks" in row["note"], row["note"]
    assert "RMS 0.00 um" in row["note"], row["note"]
    # The report quotes a nearest-rank quantile, so with two objects the "median" is the larger one.
    assert row["median_area_um2"] == pytest.approx(2000.0 * _FIT ** 2)

    text = _sr.format_report(rep)
    assert "capture landmark fit" in text and "A5" in text
    text.encode("ascii")          # raises if the new lines are not spellable on a cp437 console
    text.encode("cp437")


def test_the_report_on_a_well_with_its_own_fit_still_leads_with_its_own(tmp_path):
    from raman.session import scale_report as _sr
    folder, exp = _experiment(tmp_path, {"A5": _FIT}, cells_csv=_CELLS_CSV)
    _store.sync_wells(exp)
    _store.write_index(exp)
    rep = _sr.report(str(folder / "wells" / "A5.zip"))
    assert rep["scale_in_force"]["source"] == _isc.SCALE_SOURCE_FIT
    in_force = [r["name"] for r in rep["scales"] if r.get("in_force")]
    assert in_force == ["landmark fit"], in_force
