"""A well cut from a slide keeps the slide's MEASURED pixel size across its own save.

The blocker found by the review of "a cut well states its slide's imaging" (notebook entry
2026-09-22). That fix gives every cut well its slide's stated well diameter, and ``_save_session``
omitted the number of a ``well_geometry`` scale whenever a diameter was stated over some circles, on
the premise that the next open re-derives it from the millimetres over the wells. Inside a cut well it
cannot: the bundle carries the well's own circle but no ``slide_regions``, so the reopened well has no
region row, ``_fitted_mean_radius`` is ``None``, and there is no ruler on the image to divide the
millimetres by. Measured on a real ``TargetingWindow`` standing at a measured 0.9322 µm/px, cut by the
real Save Slide Wells, well B2 opened, saved through the floppy's own route and reopened::

    AFTER OPEN:      mm=0.55 upp=0.9322 src=well_geometry regions={} rows=0
    SAVED MANIFEST:  image_um_per_px=None source=well_geometry well_diameter_mm=0.55
    AFTER REOPEN:    upp=None src=None mm=0.55

The consequence is quantitative, not cosmetic: the well reopens with NO measurement scale, so every
cell area reads "—" and Remove Debris refuses or converts its 450 µm² cutoff at another scale than the
one the slide's cells were judged by. The same-app-run cut-then-open case lost it already, because the
diameter entry carried over from the slide; stating the diameter in the bundle made it unconditional.

So the rule now requires a RULER on the image and not merely an entry: a stated diameter, the circles,
AND a fitted circle to divide the millimetres by. Driven through the REAL objects — a real
``TargetingWindow`` built offscreen, the region rows the outlines are rebuilt into, the operator's own
diameter gesture (signals live) so the standing scale is genuinely DERIVED, the real Save Slide Wells,
the real ``floppy_save.save``, and the real session reader and restore. The wells are CIRCULAR, which
is what the rule turns on; a rectangle slide never had a fitted radius and so never showed this.
"""
import json
import logging as _logging
import types
import zipfile
from pathlib import Path

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_opening_a_slide_cut_well import (
    _WS_CIRCLES, _open, _real_window, _ws_box, _ws_cells, _ws_circle_record, _ws_pixels)

#: The diameter the operator states for these wells, in millimetres, and what it measures over: the
#: FITTED mean radius of the two circles (290 and 300 px). Their ratio is this slide's measured scale —
#: 0.9322 µm/px, the culture array's regime, and distinct from every objective formula's value.
_MM = 0.55
_MEAN_R_PX = 0.5 * (_WS_CIRCLES["A1"][2] + _WS_CIRCLES["B2"][2])
_MEASURED_UPP = _MM * 1000.0 / (2.0 * _MEAN_R_PX)
#: A THIRD scale, from another source, left standing in the slot before a well is opened: what comes
#: back has to be the slide's measured number rather than whatever the window happened to hold.
_OTHER_SCALE = (0.5, _iscale.SCALE_SOURCE_OBJECTIVE)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _set_mm(tw, mm):
    """Put a value in the entry WITHOUT the operator's gesture — what a fresh app run holds."""
    spin = tw._slide_wells_diameter_mm
    spin.blockSignals(True)
    try:
        spin.setValue(mm)
    finally:
        spin.blockSignals(False)


@pytest.fixture
def slide(_app, tmp_path, monkeypatch):
    """A CIRCULAR-well slide in the REAL window whose scale the operator DERIVED from the wells (the
    entry's own gesture over the fitted circles), cut into A1 and B2 by the REAL Save Slide Wells."""
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.core import qt_worker
    from raman.imaging.image_scale import measurement_scale
    from raman.session import session_io
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a[1] if len(a) > 1 else a))
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))
    tw = _real_window()
    path = tmp_path / "well_slide_BF.tif"
    tifffile.imwrite(str(path), _ws_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    st = tw._state
    assert st.get("image_um_per_px") is None, "control: this image carries no scale of its own"
    st["slide_regions"] = {w: _ws_box(*c) for w, c in _WS_CIRCLES.items()}
    st["slide_region_wells"] = {w: _ws_circle_record(*c) for w, c in _WS_CIRCLES.items()}
    st["mosaic_cells"] = [{k: v for k, v in c.items() if k != "kind"} for c in _ws_cells()]
    tw._restore_region_boxes()                  # the outlines ON the image: the rows a slide carries
    assert len(tw._slide_region_rows) == 2, "control: both wells have a row on the image"
    assert tw._fitted_mean_radius() == pytest.approx(_MEAN_R_PX), (
        "control: the slide has a RULER — fitted circles to divide the millimetres by")
    tw._slide_wells_diameter_mm.setValue(_MM)    # the operator's own gesture, signals live
    assert measurement_scale(st) == (pytest.approx(_MEASURED_UPP),
                                     _iscale.SCALE_SOURCE_WELL_GEOMETRY), (
        f"control: the wells became this slide's ruler: {measurement_scale(st)}")
    assert st.get("um_per_px") is None, "control: no landmark fit, so the scale is the measurement one"
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "W.rexp"), name="W")
    report = ctrl.save_slide_wells()
    assert report is not None and not warned, warned
    assert report["by_well"] == {"A1": 5, "B2": 5}, report
    return types.SimpleNamespace(tw=tw, ctrl=ctrl, tmp=tmp_path, exp=ctrl.get_experiment(),
                                 path=path, warned=warned)


@pytest.fixture
def raman_logs():
    """``app_logging`` sets propagate=False on the ``raman`` logger, so caplog sees nothing — collect
    the records directly (the house pattern, ``test_point_provenance.raman_logs``)."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    handler = _Collect(level=_logging.DEBUG)
    lg.addHandler(handler)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(handler)
        lg.setLevel(prev)


def _manifest_in(path):
    with zipfile.ZipFile(str(path)) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))


def _well_manifest(slide, well):
    from raman.session import experiment_store as _store
    return _manifest_in(_store.bundle_path_for(slide.exp, well))


def _press_the_floppy(slide):
    """One press of the floppy with the cut well open — the route that saves it: ``floppy_save.save``
    classifies WELL and calls the window's own registered save op."""
    from raman.app import floppy_save
    kind = floppy_save.save(controller=slide.ctrl, targeting_shared={"state": slide.tw._state},
                            session_ops=slide.tw._targeting_session_ops,
                            open_targeting_setup_window=lambda: None)
    assert kind == floppy_save.WELL, f"the floppy did not treat the open cut well as a well: {kind}"
    return kind


def _save_reopen_and_read(slide):
    """Press the floppy on the open well, then reopen it through the REAL open (via the other well, so
    the reopen is a real one). Returns ``(manifest, scale in force, entry mm)``."""
    from raman.imaging.image_scale import measurement_scale
    _press_the_floppy(slide)
    man = _well_manifest(slide, "B2")
    _open(slide, "A1")
    _open(slide, "B2")
    return man, measurement_scale(slide.tw._state), slide.tw._slide_wells_diameter_mm.value()


def _assert_kept(man, in_force, mm, where):
    assert man.get("image_um_per_px") == pytest.approx(_MEASURED_UPP), (
        f"{where}: the well's own save dropped the slide's measured pixel size as re-derivable, but a "
        f"cut well has no fitted circle to re-derive it over: {man.get('image_um_per_px')!r}")
    assert man.get("image_um_per_px_source") == _iscale.SCALE_SOURCE_WELL_GEOMETRY, man.get(
        "image_um_per_px_source")
    assert in_force == (pytest.approx(_MEASURED_UPP), _iscale.SCALE_SOURCE_WELL_GEOMETRY), (
        f"{where}: the reopened well has no measurement scale, so every cell area reads '—' and Remove "
        f"Debris cannot convert its 450 µm² cutoff: {in_force}")
    assert mm == pytest.approx(_MM), f"{where}: the stated diameter did not come back: {mm}"


# --------------------------------------------------------------------------------------------------
# a cut well, saved through the floppy's route, reopened
# --------------------------------------------------------------------------------------------------

def test_a_cut_well_saved_in_a_FRESH_RUN_keeps_its_slides_measured_scale(slide):
    """A new app run: the diameter entry is at its construction "Not set" and another source's scale
    stands in the slot when the well is opened from the plate."""
    tw = slide.tw
    _set_mm(tw, 0.0)
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = _OTHER_SCALE
    assert tw._slide_wells_diameter_mm.value() == 0.0, "control: the entry is at its default"
    _open(slide, "B2")
    assert tw._state.get("image_um_per_px") == pytest.approx(_MEASURED_UPP), (
        "control: the opened well starts from its slide's measured scale")
    assert not (tw._state.get("slide_regions") or {}), "control: a cut well carries no region boxes"
    assert tw._fitted_mean_radius() is None, (
        "control: and therefore no fitted circle on its image to re-derive a wells scale over")
    _assert_kept(*_save_reopen_and_read(slide), where="fresh run")


def test_a_cut_well_saved_in_the_SAME_RUN_keeps_its_slides_measured_scale(slide):
    """Cut and opened in the same app run: the entry still holds the slide's millimetres when the well
    opens, which is how this was already lost before a cut well stated its diameter."""
    tw = slide.tw
    assert tw._slide_wells_diameter_mm.value() == pytest.approx(_MM), (
        "control: the slide's own entry is still standing")
    _open(slide, "B2")
    _assert_kept(*_save_reopen_and_read(slide), where="same run")


# --------------------------------------------------------------------------------------------------
# the CONTROL: on a slide that really can re-derive it, the number is still stored in ONE place
# --------------------------------------------------------------------------------------------------

def test_the_slide_itself_still_stores_a_rederivable_wells_scale_in_one_place(slide):
    """Why the rule exists, unbroken: the SLIDE has the millimetres, the circles AND the fitted radius
    to divide by, so its manifest states the source alone and the reopen re-derives the same number."""
    from raman.imaging.image_scale import measurement_scale
    tw = slide.tw
    out = slide.tmp / "the_slide.zip"
    tw._state["session_path"] = str(out)        # already named: no Save-As dialog
    tw._save_session()
    man = _manifest_in(out)
    assert man.get("image_um_per_px_source") == _iscale.SCALE_SOURCE_WELL_GEOMETRY
    assert man.get("image_um_per_px") is None, (
        "a re-derivable wells scale is stored in ONE place: the millimetres over the circles")
    assert man.get("well_diameter_mm") == pytest.approx(_MM)
    tw._state["image_um_per_px"], tw._state["image_um_per_px_source"] = None, None
    tw._load_session_path(str(out))             # the REAL reopen
    assert tw._fitted_mean_radius() == pytest.approx(_MEAN_R_PX), "control: the ruler came back"
    assert measurement_scale(tw._state) == (pytest.approx(_MEASURED_UPP),
                                            _iscale.SCALE_SOURCE_WELL_GEOMETRY), (
        f"the slide's own reopen did not re-derive its wells scale: {measurement_scale(tw._state)}")


# --------------------------------------------------------------------------------------------------
# a diameter that is not a number cannot take the well's open down with it
# --------------------------------------------------------------------------------------------------

def _rewrite_diameter(slide, well, value):
    """Rewrite ``well``'s bundle with ``well_diameter_mm`` set to ``value`` — a hand-edited or
    foreign-written manifest, which is the only way a non-number gets into that key."""
    from raman.session import experiment_store as _store
    src = Path(_store.bundle_path_for(slide.exp, well))
    with zipfile.ZipFile(str(src)) as zf:
        members = [(i.filename, zf.read(i.filename)) for i in zf.infolist()]
    man = json.loads(dict(members)["manifest.json"].decode("utf-8"))
    man["well_diameter_mm"] = value
    out = src.with_suffix(".rewritten.zip")
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in members:
            zf.writestr(name, json.dumps(man).encode("utf-8") if name == "manifest.json" else blob)
    out.replace(src)
    return man


def test_a_well_whose_stated_diameter_is_not_a_number_still_opens(slide, raman_logs):
    """``float("6 mm")`` raises, and this restore sits above the cells, the gates, the fluorescence and
    the slide-region restores — inside a Qt slot, where an exception means the button does nothing
    visible. So an unusable value is ignored and said at debug, and the entry is left as it was."""
    tw = slide.tw
    man = _rewrite_diameter(slide, "B2", "6 mm")
    assert man["well_diameter_mm"] == "6 mm", "control: the bundle really states a non-number"
    _set_mm(tw, 0.33)                            # a DISTINCT value, so "unchanged" cannot be a default
    _open(slide, "B2")                           # raises out of the open before the fix
    assert tw._slide_wells_diameter_mm.value() == pytest.approx(0.33), (
        f"an unusable diameter moved the entry: {tw._slide_wells_diameter_mm.value()}")
    assert tw._state["bf_img"].shape == (int(2 * _WS_CIRCLES["B2"][2]), int(2 * _WS_CIRCLES["B2"][2])), (
        "the well's own image did not load, so the restore did not run to its end")
    assert any("6 mm" in line and "diameter" in line for line in raman_logs), (
        f"nothing said which value could not be read: {raman_logs}")


def test_a_diameter_that_IS_a_number_still_reaches_the_entry(slide, raman_logs):
    """The control for the test above: the same route with a readable value moves the entry, so
    "unchanged" there is the refusal and not this restore having stopped working."""
    tw = slide.tw
    _rewrite_diameter(slide, "B2", 1.25)
    _set_mm(tw, 0.33)
    _open(slide, "B2")
    assert tw._slide_wells_diameter_mm.value() == pytest.approx(1.25), (
        f"a stated, readable diameter did not reach the entry: {tw._slide_wells_diameter_mm.value()}")
    assert not any("diameter" in line and "unusable" in line for line in raman_logs), raman_logs
