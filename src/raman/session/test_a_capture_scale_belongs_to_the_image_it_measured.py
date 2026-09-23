"""A capture's measured pixel size belongs to the IMAGE it was measured on — and is SAID where it is read.

The rule this file guards is the second half of Herb's 2026-09-23 decision (*"use the Raman measured
coords to determine the pixel size when Raman coord data is available"*). The first half — a landmark fit
measures the capture, not the well it was placed in — is pinned by
``test_a_captures_measured_scale_reaches_every_well``. What is pinned here is the boundary of that
inheritance, because a scale that travels one step too far is worse than one that does not travel at all:
it is wrong under a sentence that names a well, a landmark count and a residual.

The five ways the number could reach an image it does not measure, each demonstrated on a driven state or
a real window before it was closed:

1. **A different bright field loaded into the same window.** ``_apply_bf_loaded`` is the new-image path and
   clears ``um_per_px``, ``fit_um_per_px``, ``image_um_per_px`` and its source unconditionally — one
   AppState serves the whole run, so a skipped assignment keeps the PREVIOUS image's µm/px. The capture
   slot has to be cleared there for exactly the same reason, and the ImageState routing does not do it (a
   bright-field load inside an open well is not a well swap).
2. **A bundle that no longer holds the capture's image.** The fact is written from the wells the INDEX
   calls crops of the capture and read through the bundle's own ``bright_field.shared.capture``; a well
   whose image was replaced still answers the first question and no longer answers the second, so the
   write side has to require the join the read side applies.
3. **A stored ``fit_um_per_px`` that its own landmarks do not produce.** ``manifest_fit_detail`` used to
   return the recorded number with the RE-DERIVED fit's residual and landmark count beside it, so the
   capture record could advertise "20 landmarks, RMS 0.00 µm" for a scale those 20 landmarks do not fit.
   The recorded number still stands as THAT bundle's own scale — the operator was shown it when the fit was
   made, and c695b70 decided deliberately not to second-guess it — but it carries no evidence it does not
   own, and it is not advertised to the other wells of the capture.

...and the two ways it could be read without being said:

4. **The always-visible green label** under the bright field, which read the well's OWN fit only, so in 14
   of Herb's 15 wells it showed the objective's 0.7549 with no supersession marker while 1.5182 was in
   force for every area, the debris cutoff and the drawn scale bar.
5. **The plate's comparison table**, which reads the view records and nothing else. Herb's 15 records all
   carry ``um_per_px = NaN``, and no route through the app rewrites them, so the table reported every well
   — A5 included — at the objective's number while A5's own bundle reported 4.04x more.

A disagreement between two wells of one capture is a measurement question, so it is stated for as long as
it is true: recorded WITH the fit, re-stated on every later sync although nothing on disk moved, said in
every well of the capture, and printed by the reporting CLI.

Distinct values throughout: a capture fit of 1.37 µm/px against an image scale of 0.9 (+52.2%, area factor
2.317) and a second, contested fit of 1.6, so nothing here can pass on a coincidence between two scales.
Every test states its control first.
"""
import json
import zipfile

import numpy as np
import pytest

from raman.imaging import image_scale as _isc
from raman.session import capture_scale as _cscale
from raman.session import experiment_store as _store
from raman.session import manifest_scale as _mscale
from raman.session.test_a_captures_measured_scale_reaches_every_well import (
    _CAP, _FIT, _OBJECTIVE, _detail, _experiment, _manifest, _paired, _unpaired, _write_bundle)

_OTHER = 1.6             # a second well's fit, 16.8% from _FIT: two measurements of one image, one wrong


@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(_app, monkeypatch):
    """The REAL Targeting Setup window, offscreen, with the bright-field read made synchronous — the same
    construction the branch's own tests use."""
    from raman.app import dialogs
    from raman.core import qt_worker
    from raman.session import session_io
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    monkeypatch.setattr(qt_worker, "run_in_thread",
                        lambda fn, done, name=None: done(fn()), raising=False)
    return _real_window()


def _a_tif(tmp_path, name):
    import tifffile
    from raman.targeting.test_opening_a_slide_cut_well import _ws_pixels
    path = tmp_path / name
    tifffile.imwrite(str(path), _ws_pixels())
    return str(path)


# --------------------------------------------------------------------------------------------------
# 1. a DIFFERENT image loaded into the same window is not the image the capture was measured on
# --------------------------------------------------------------------------------------------------

def test_loading_another_bright_field_drops_the_captures_scale_with_the_wells_own(tmp_path, window):
    """``_apply_bf_loaded`` is THE new-image path. It clears the registration, the well's own fit and the
    image's own scale unconditionally, for a reason its own comment states: one AppState serves the whole
    run, so a skipped assignment keeps the PREVIOUS image's µm/px and reports every cell area in the new
    image at it. A capture scale is the same hazard one scope wider — the new file may not be a crop of
    that capture at all — and it is the more dangerous one, because it arrives with a sentence naming a
    well, a landmark count and a residual that are all about another image."""
    tw = window
    first, other = _a_tif(tmp_path, "well.tif"), _a_tif(tmp_path, "another.tif")
    tw._apply_bf_loaded(tw._read_bf_arrays(first))
    tw._state["image_um_per_px"] = _OBJECTIVE
    tw._state["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    assert _isc.measurement_scale(tw._state) == (pytest.approx(_OBJECTIVE), _isc.SCALE_SOURCE_OBJECTIVE)
    tw._apply_bf_loaded(tw._read_bf_arrays(other))
    assert _isc.measurement_scale(tw._state) == (None, None), \
        "control: with no capture fit, a new image with no scale of its own has NO scale"

    tw._apply_bf_loaded(tw._read_bf_arrays(first))
    tw._state["image_um_per_px"] = _OBJECTIVE
    tw._state["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    _isc.remember_capture_fit(tw._state, _detail())
    assert _isc.measurement_scale(tw._state) == (pytest.approx(_FIT), _isc.SCALE_SOURCE_CAPTURE_FIT), \
        "control: the inherited scale IS in force while that well's image is the one on screen"

    tw._apply_bf_loaded(tw._read_bf_arrays(other))
    assert tw._state.get(_isc.CAPTURE_FIT_KEY) is None, \
        "a new image kept the pixel size measured on ANOTHER image's landmarks"
    assert tw._state.get(_isc.CAPTURE_FIT_PROVENANCE_KEY) is None
    assert _isc.measurement_scale(tw._state) == (None, None)
    assert _isc.in_force_words(tw._state) == _isc.source_words(None)


def test_the_no_scale_warning_still_fires_after_a_load_into_a_window_that_had_a_capture_scale(
        tmp_path, window):
    """The orange line is gated on ``measurement_scale(...)[0] is None``, so an inherited scale left
    standing suppressed the one statement that would have told the operator their areas had changed
    meaning. Driven through ``_load_bf_async``, the interactive path that says it."""
    from raman.app.gui_flows import log_text, text_added
    tw = window
    first, other = _a_tif(tmp_path, "well.tif"), _a_tif(tmp_path, "another.tif")
    tw._apply_bf_loaded(tw._read_bf_arrays(first))
    _isc.remember_capture_fit(tw._state, _detail())
    before = log_text(tw)
    tw._load_bf_async(other)
    said = text_added(before, log_text(tw))
    assert "carries no pixel scale of its own" in said, said


# --------------------------------------------------------------------------------------------------
# 2. a bundle that no longer holds the capture's image donates nothing to it
# --------------------------------------------------------------------------------------------------

def test_a_well_whose_bundle_names_no_capture_does_not_donate_its_fit_to_one(tmp_path):
    """The write side picks the wells to probe from the index (``source.kind == "crop"``), the read side
    asks the bundle (``bright_field.shared.capture``). A well whose image was replaced — load another
    bright field into an open cut well and save, which drops ``bright_field.shared`` while the index's
    ``source`` stays as the original cut — answers the first and not the second. Its fit then measured
    every genuine sibling of the capture, under a sentence naming the one well that does NOT report at
    it."""
    folder = tmp_path / "Doxo.rexp"
    (folder / "wells").mkdir(parents=True)
    from raman.session.experiment import new_experiment
    exp = new_experiment("Doxo", experiment_id="e1")
    exp.folder = str(folder)
    exp.captures[_CAP] = {"bf": "slide.tif", "fl": None, "um_per_px": None, "acquired_at": None}
    for wid, man in (("A1", _manifest(_unpaired())), ("A2", _manifest(_unpaired())),
                     ("A3", _manifest(_paired(_FIT, n=5), capture=None))):
        path = folder / "wells" / f"{wid}.zip"
        _write_bundle(path, man)
        h = exp.ensure_well(wid)
        h.bundle_path = str(path)
        h.source = {"kind": "crop", "capture": _CAP, "roi": [0, 0, 100, 100]}

    control = _cscale.sync_capture_fits(exp)
    assert control["recorded"] == {}, \
        f"the only fit belongs to a bundle that holds a different image: {control}"
    assert "fit" not in exp.captures[_CAP]
    assert _cscale.capture_fit_for_bundle(str(folder / "wells" / "A1.zip")) is None, \
        "and no genuine sibling reports at it"

    # The control the other way round: give A3 back an image of this capture and it donates at once.
    _write_bundle(folder / "wells" / "A3.zip", _manifest(_paired(_FIT, n=5)))
    exp.captures[_CAP].pop(_cscale.PROBE_KEY, None)
    got = _cscale.sync_capture_fits(exp)
    assert got["recorded"][_CAP]["um_per_px"] == pytest.approx(_FIT, rel=1e-9)
    _store.write_index(exp)
    assert _cscale.capture_fit_for_bundle(
        str(folder / "wells" / "A1.zip"))["um_per_px"] == pytest.approx(_FIT, rel=1e-9)


def test_a_well_whose_bundle_names_a_DIFFERENT_capture_does_not_donate_its_fit_either(tmp_path):
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": None})
    _write_bundle(folder / "wells" / "A5.zip",
                  _manifest(_paired(_FIT, n=5), capture="cap_somewhere_else"))
    exp.captures[_CAP].pop(_cscale.PROBE_KEY, None)
    report = _cscale.sync_capture_fits(exp)
    assert report["recorded"] == {}, report
    assert _cscale.capture_fit_for_bundle(str(folder / "wells" / "A1.zip")) is None


# --------------------------------------------------------------------------------------------------
# 3. a recorded fit is never advertised with another fit's evidence
# --------------------------------------------------------------------------------------------------

def test_a_recorded_fit_its_own_landmarks_contradict_is_not_propagated_with_their_residual(tmp_path):
    """``believable``'s 5 µm RMS ceiling tests whether the landmarks are self-consistent, not whether they
    produce the number being admitted. A manifest recording 1.0 µm/px whose own 5 landmarks fit 1.37 at a
    numerically perfect residual used to be adopted as ``{um_per_px: 1.0, n_landmarks: 5, rms_um: ~0}`` —
    the number from one fit and the evidence from another — and the operator was then told "the landmark
    fit measured on well X of this capture (5 landmarks, RMS 0.00 µm)" for a scale those landmarks do not
    fit."""
    agreeing = _manifest(_paired(_FIT, n=5), fit=_FIT)
    detail = _mscale.manifest_fit_detail(agreeing)
    assert detail["origin"] == "recorded" and detail["um_per_px"] == pytest.approx(_FIT), \
        f"control: a recorded fit its own landmarks DO produce is kept, with their evidence: {detail}"
    assert detail["n_landmarks"] == 5 and detail["rms_um"] == pytest.approx(0.0, abs=1e-6)

    lying = _manifest(_paired(_FIT, n=5), fit=1.0)
    got = _mscale.manifest_fit_detail(lying)
    assert got["um_per_px"] == pytest.approx(1.0),         "the recorded number is still this bundle's own scale; it is not second-guessed here"
    assert got["rms_um"] is None and got["n_landmarks"] is None,         f"another fit's residual and landmark count are quoted as this number's support: {got}"
    assert got["refit"]["um_per_px"] == pytest.approx(_FIT),         "what the landmarks DO say travels, where it can be weighed rather than mistaken for the above"
    against = _mscale.fit_contradiction(got)
    assert against and "1.370000" in against and "1.000000" in against, against
    assert _mscale.fit_contradiction(detail) is None, "control: an agreeing record contradicts nothing"

    # ...and a committed well, whose landmarks are reduced to pixels-only, still states its recorded fit:
    # there is nothing to contradict it, and the absence of a residual is stated rather than invented.
    committed = _manifest([{"pixel": [1.0, 2.0], "stage": None}] * 5, fit=_FIT)
    kept = _mscale.manifest_fit_detail(committed)
    assert kept["um_per_px"] == pytest.approx(_FIT) and kept["origin"] == "recorded"
    assert kept["rms_um"] is None and kept["n_landmarks"] is None
    assert kept["refit"] is None
    assert _mscale.fit_contradiction(kept) is None,         "landmarks that are gone contradict nothing, so a committed well still donates its fit"


def test_the_capture_record_of_a_contradicted_fit_is_refused_end_to_end(tmp_path):
    from raman.session import scale_report as _sr
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": None})
    _write_bundle(folder / "wells" / "A5.zip", _manifest(_paired(_FIT, n=5), fit=1.0))
    exp.captures[_CAP].pop(_cscale.PROBE_KEY, None)
    assert _cscale.sync_capture_fits(exp)["recorded"] == {}
    assert _cscale.capture_fit_for_bundle(str(folder / "wells" / "A1.zip")) is None
    # ...and the report says which of the two unknowns this is. "The landmarks carry no stage coordinates"
    # would be false here: they carry them, and they fit something else.
    note = next(r["note"] for r in _sr.candidate_scales(_manifest(_paired(_FIT, n=5), fit=1.0))
                if r["name"] == "landmark fit")
    assert "1.370000" in note and "NO RESIDUAL BELONGS TO THIS NUMBER" in note, note
    assert "carry no stage coordinates" not in note, note


# --------------------------------------------------------------------------------------------------
# 4. the always-visible label says when the scale in force is not the one it is showing
# --------------------------------------------------------------------------------------------------

def test_the_green_label_states_the_supersession_when_only_the_captures_fit_is_in_force(
        tmp_path, window):
    """The most prominent pixel-size statement in Targeting Setup. It is the one that cannot be missed —
    the truthful "Pixel size in force" sentence sits 700 px lower, below the fold — and reading the well's
    OWN fit only, it stayed unqualified in the default case of 14 of Herb's 15 wells while the scale bar
    drawn over the same image came from ``measurement_scale``, i.e. 2.011x away."""
    tw = window
    tw._apply_bf_loaded(tw._read_bf_arrays(_a_tif(tmp_path, "bf.tif")))
    tw._show_image_scale(_OBJECTIVE, "10x (0.3), Keyence objective")
    tw._state["fit_um_per_px"] = _FIT
    tw._paint_image_scale_label()
    control = tw._lbl_bf_scale.text()
    assert "superseded" in control and "1.3700" in control, \
        f"control: a well with its OWN fit says so already: {control!r}"

    tw._state["fit_um_per_px"] = None
    _isc.remember_capture_fit(tw._state, _detail())
    tw._paint_image_scale_label()
    said = tw._lbl_bf_scale.text()
    assert f"{_OBJECTIVE:.4f}" in said, f"the image's own scale is still stated: {said!r}"
    assert "superseded" in said, f"the label does not say the scale in force is not this one: {said!r}"
    assert "1.3700" in said, said
    assert "A5" in said, f"and it has to name the well that measured it: {said!r}"


# --------------------------------------------------------------------------------------------------
# 5. the plate's comparison table reports one scale, without waiting for every well to be visited
# --------------------------------------------------------------------------------------------------

def _stale_record(path, well_id, areas=(1000.0, 2000.0)):
    """A view record in the state all 15 of Herb's real ones are in: areas, no fitted scale (``NaN``), and
    the objective's number as the image's own."""
    np.savez_compressed(
        path, well_id=np.array(well_id), area_px=np.asarray(areas, dtype=float),
        fl=np.full(len(areas), np.nan), fl_raw=np.full(len(areas), np.nan),
        excl_reason=np.array([""] * len(areas)), um_per_px=np.array(float("nan")),
        image_um_per_px=np.array(_OBJECTIVE),
        um_per_px_source=np.array(_isc.SCALE_SOURCE_OBJECTIVE))


def test_a_stale_record_of_a_measured_capture_reports_at_the_captures_scale_and_names_it(tmp_path):
    """The table reads the records and nothing else, and nothing rewrites them: ``record_needs_repair``
    looks only at the fluorescence column and the thumbnails, so a record whose scale is stale is not
    "stale" to the repair pass. Resolving the capture's fact WHEN THE RECORD IS READ needs no rewrite of a
    4.5 MB file per well and no re-read of a 770 MB bright field, and it cannot go out of date."""
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    for wid in ("A1", "A5"):
        _stale_record(str(folder / "views" / f"{wid}.npz"), wid)

    from raman.session.well_view import read_view_obs
    control = read_view_obs(str(folder / "views" / "A1.npz"))
    assert not np.isfinite(float(control["um_per_px"])), \
        "control: the record on disk states no fitted scale at all"
    assert _isc.measurement_scale_of_record(
        control.get("um_per_px"), control.get("image_um_per_px"),
        control.get("um_per_px_source")) == (pytest.approx(_OBJECTIVE), _isc.SCALE_SOURCE_OBJECTIVE)

    sibling = _cscale.record_with_capture_fit(control, exp, well_id="A1")
    upp, source = _isc.measurement_scale_of_record(
        sibling.get("um_per_px"), sibling.get("image_um_per_px"), sibling.get("um_per_px_source"))
    assert upp == pytest.approx(_FIT, rel=1e-9)
    assert source == _isc.SCALE_SOURCE_CAPTURE_FIT, "a sibling reports under the CAPTURE's tag"

    own = _cscale.record_with_capture_fit(read_view_obs(str(folder / "views" / "A5.npz")),
                                          exp, well_id="A5")
    upp5, source5 = _isc.measurement_scale_of_record(
        own.get("um_per_px"), own.get("image_um_per_px"), own.get("um_per_px_source"))
    assert upp5 == pytest.approx(_FIT, rel=1e-9)
    assert source5 == _isc.SCALE_SOURCE_FIT, \
        "the well that MEASURED it reports it as its own fit, not as another well's"


def test_a_record_that_already_states_a_scale_is_left_exactly_as_it_is(tmp_path):
    """A record's own number wins: it was read off the live AppState when the well was last saved, and a
    read-time fallback that overwrote it would be a second authority for the same field."""
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    record = {"well_id": "A5", "um_per_px": 1.9, "image_um_per_px": _OBJECTIVE,
              "um_per_px_source": _isc.SCALE_SOURCE_FIT}
    assert _cscale.record_with_capture_fit(dict(record), exp, well_id="A5") == record


def test_the_plate_table_puts_every_well_of_one_capture_on_one_scale(tmp_path):
    """What the whole build exists to prevent: one table and one pooled µm² histogram over wells whose
    areas were converted at two scales 2.011x apart. Driven through ``well_gate.gate_wells``."""
    from raman.session import well_gate as _wg
    from raman.session.well_view import read_view_obs
    folder, exp = _experiment(tmp_path, {"A1": None, "A5": _FIT})
    _store.sync_wells(exp)
    for wid in ("A1", "A5"):
        _stale_record(str(folder / "views" / f"{wid}.npz"), wid)
    records = [_cscale.record_with_capture_fit(read_view_obs(str(folder / "views" / f"{w}.npz")),
                                               exp, well_id=w) for w in ("A1", "A5")]

    rows = _wg.gate_wells(records, threshold=1.0)["wells"]
    scales = {r["area_um_per_px"] for r in rows}
    assert len(scales) == 1, f"two scales pooled in one table: {scales}"
    assert scales.pop() == pytest.approx(_FIT, rel=1e-9)
    for row in rows:
        assert row["area_median"] == pytest.approx(1500.0 * _FIT ** 2)
        assert row["area_median"] / (1500.0 * _OBJECTIVE ** 2) == pytest.approx((_FIT / _OBJECTIVE) ** 2)
    assert {r["area_scale_source"] for r in rows} == {_isc.SCALE_SOURCE_FIT,
                                                     _isc.SCALE_SOURCE_CAPTURE_FIT}


def test_the_panel_that_feeds_the_table_resolves_the_capture_fit():
    """A static guard: the table's record supply is the ONE place this resolution can live (the gate tab and
    the trends tab read the same records), so a later reader that skipped it would put the plate back on two
    scales.

    It asks for a CALL and not for the words. A first version searched the function's source text and went on
    passing against a mutant that deleted the call, because the docstring above it still named the function
    — caught by mutation-proving the guard instead of trusting it."""
    import ast
    import inspect
    import textwrap

    from raman.app import experiment_panel as _ep
    fn = ast.parse(textwrap.dedent(inspect.getsource(_ep._ExperimentPanel._gate_records))).body[0]
    body = (fn.body[1:] if isinstance(fn.body[0], ast.Expr)
            and isinstance(fn.body[0].value, ast.Constant) else fn.body)
    called = {node.func.id for node in ast.walk(ast.Module(body=body, type_ignores=[]))
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert "record_with_capture_fit" in called, (
        f"the plate's records are read without resolving the capture's measured scale; calls: {called}")



# --------------------------------------------------------------------------------------------------
# 6. a disagreement between two wells of one capture is stated for as long as it is true
# --------------------------------------------------------------------------------------------------

def test_two_wells_that_disagree_are_reported_on_every_later_sync_not_only_the_first(tmp_path):
    """A stamp guard skips a well whose bundle has not moved, so on the second sync the losing well was
    not read and there was nothing left to compare: the clash was announced once, in the python log, and
    then the plate opened quietly at a number two measurements of one image disagree about. The
    disagreement is a fact about the record, so it is recorded WITH it."""
    folder, exp = _experiment(tmp_path, {"A5": _FIT, "B5": _OTHER, "C1": None})
    first = _cscale.sync_capture_fits(exp)
    assert len(first["disagreements"]) == 1, first
    assert {first["disagreements"][0]["kept"], first["disagreements"][0]["other"]} == {"A5", "B5"}

    again = _cscale.sync_capture_fits(exp)
    assert len(again["disagreements"]) == 1, \
        f"nothing on disk changed, so the disagreement is just as true: {again}"
    assert again["disagreements"][0]["other"] == first["disagreements"][0]["other"]
    assert again["disagreements"][0]["other_um_per_px"] == pytest.approx(_OTHER, rel=1e-9)
    assert exp.captures[_CAP]["fit"]["um_per_px"] == pytest.approx(_FIT, rel=1e-9), \
        "and the kept fit is still the kept fit, not an average"

    # It survives the index, so a reopened plate says it too...
    _store.write_index(exp)
    back = _store.load_experiment(str(folder))
    assert _cscale.sync_capture_fits(back)["disagreements"], "a reopened plate went quiet"
    # ...it does not outlive the well it is about: drop B5 from the index and the verdict goes with it.
    without = _store.load_experiment(str(folder))
    without.wells.pop("B5")
    assert _cscale.sync_capture_fits(without)["disagreements"] == [],         "a warning about a well the index no longer lists cannot be re-derived, so it must not be kept"
    assert not without.captures[_CAP]["fit"].get("contested")
    # ...and it goes away when it stops being true.
    _write_bundle(folder / "wells" / "B5.zip", _manifest(_paired(_FIT)))
    assert _cscale.sync_capture_fits(exp)["disagreements"] == []
    assert not exp.captures[_CAP]["fit"].get("contested")


def test_every_well_of_a_contested_capture_says_so_when_it_opens(tmp_path, window):
    """Said where the operator is, not only in the python log. The losing well is not the only one
    affected — every well with no fit of its own reports at a number another well contradicts — so the
    statement belongs in all of them."""
    from raman.app.gui_flows import log_text, text_added
    tw = window
    folder, exp = _experiment(tmp_path, {"A5": _FIT, "B5": _OTHER, "C1": None})
    _store.sync_wells(exp)
    _store.write_index(exp)
    c1 = str(folder / "wells" / "C1.zip")
    with zipfile.ZipFile(c1) as zf:
        man = json.loads(zf.read("manifest.json"))

    before = log_text(tw)
    tw._restore_fit_scale(man, c1)
    said = text_added(before, log_text(tw))
    assert "1.3700" in said and "A5" in said, said
    assert "B5" in said, f"the well that contradicts the number in force is not named: {said}"
    assert "1.6000" in said, said
    assert "1.4850" not in said, f"the two were averaged: {said}"


def test_the_reporting_cli_prints_the_contested_fit(tmp_path):
    from raman.session import scale_report as _sr
    cells = ("id,area_px,excluded,excl_reason,debris_metrics,debris_policy\n"
             "1,1000.0,False,,,\n2,2000.0,False,,,\n")
    folder, exp = _experiment(tmp_path, {"A5": _FIT, "C1": None}, cells_csv=cells)
    _store.sync_wells(exp)
    _store.write_index(exp)
    control = _sr.format_report(_sr.report(str(folder / "wells" / "C1.zip")))
    assert "contested" not in control.lower(), \
        f"control: one fit, nothing to contest: {control}"

    _write_bundle(folder / "wells" / "B5.zip", _manifest(_paired(_OTHER)))
    h = exp.ensure_well("B5")
    h.bundle_path = str(folder / "wells" / "B5.zip")
    h.source = {"kind": "crop", "capture": _CAP, "roi": [0, 0, 100, 100]}
    _cscale.sync_capture_fits(exp)
    _store.write_index(exp)
    # The CLI reads the INDEX, so the contest has to be in the file before the report can quote it. Asserted
    # separately from the words, so a failure says which of the two steps broke (one run of this test on a
    # loaded machine reported the words missing, and this is the line that would have said why).
    raw = json.loads((folder / "experiment.json").read_text(encoding="utf-8"))
    assert [c["measured_in"] for c in raw["captures"][_CAP]["fit"]["contested"]] == ["B5"],         raw["captures"][_CAP]["fit"]

    text = _sr.format_report(_sr.report(str(folder / "wells" / "C1.zip")))
    assert "B5" in text and "1.6000" in text, text
    text.encode("cp437")          # the report stays spellable on a Windows console


def test_the_save_slide_wells_report_says_it_too(tmp_path):
    """The one place the sync's report had no consumer at all: both call sites discarded the return."""
    from raman.targeting.targeting_slide_regions import slide_wells_report_lines
    folder, exp = _experiment(tmp_path, {"A5": _FIT, "B5": _OTHER})
    control = slide_wells_report_lines({"by_well": {"A5": 3}})
    assert not any("1.6000" in msg for msg, _ in control), control

    report = {"by_well": {"A5": 3}}
    report.update(_cscale.scale_disagreement_report(exp))
    lines = slide_wells_report_lines(report)
    said = " ".join(msg for msg, _ in lines)
    assert "A5" in said and "B5" in said and "1.3700" in said and "1.6000" in said, said
    assert any(colour == "red" for _, colour in lines), lines


# --------------------------------------------------------------------------------------------------
# 7. and a disagreement that arises LIVE, while the operator places the landmarks, is said at once
# --------------------------------------------------------------------------------------------------

def test_the_save_wells_call_site_consumes_the_syncs_report():
    """The static half of the finding: both call sites discarded the return, so the report existed as data
    nobody read. Save Slide Wells is the one that has a status box in front of the operator."""
    import inspect

    from raman.app import napari_explorer as _ne
    src = inspect.getsource(_ne._make_experiment_controller)
    assert "scale_disagreement_report" in src,         "the capture sync's disagreements are not put into the Save Slide Wells report"
    assert "sync_capture_fits(exp)" not in src, "...and its return is discarded again"


def test_a_fit_placed_in_a_well_that_disagrees_with_its_capture_is_said_as_it_happens(window):
    """``capture_fit_disagreement_sentence`` was logged from the session RESTORE only, so the operator who
    placed the landmarks — the one moment where the two numbers can still be checked against the slide on
    the stage — was told nothing."""
    from raman.app.gui_flows import log_text, text_added
    tw = window
    tw._state["image_um_per_px"] = _OBJECTIVE
    tw._state["image_um_per_px_source"] = _isc.SCALE_SOURCE_OBJECTIVE
    _isc.remember_capture_fit(tw._state, _detail())
    tw._state["fit_um_per_px"] = _FIT * 1.002
    before = log_text(tw)
    tw._restate_scale_in_force()
    quiet = text_added(before, log_text(tw))
    assert "own landmarks fit at" not in quiet, \
        f"control: two fits that agree to 0.2% must stay quiet: {quiet}"

    tw._state["fit_um_per_px"] = _OTHER
    before = log_text(tw)
    tw._restate_scale_in_force()
    said = text_added(before, log_text(tw))
    assert "1.6000" in said and "1.3700" in said and "A5" in said, said
    assert "NOT been averaged" in said, said

    # Idempotent: the same state says it once, not on every landmark edit.
    before = log_text(tw)
    tw._restate_scale_in_force()
    assert "1.6000" not in text_added(before, log_text(tw))
