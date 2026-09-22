"""A well cut from a slide states what its SLIDE was imaged at — not the app's construction defaults.

Measured in the running app on the 2026-09-20 culture array: every well cut out of a slide imaged at
10x, with 15 wells found and their diameter entered, reopened reading "Imaging objective: 20x (0.45)"
and "Expected wells 18" — the values those widgets are built with. ``build_well_bundle_manifest`` wrote
none of the four imaging-provenance keys, and ``targeting_session._restore_imaging_controls`` skips a
key whose value is None, so the restore left the boxes at whatever they held.

That is not cosmetic. The objective combo is wired to ``targeting_display._on_imaging_scale_changed``,
which rewrites ``state["image_um_per_px"]`` (and its source) from the Keyence S11 table. An operator who
"corrected" the wrong objective label in an opened well would replace the slide's MEASURED
well-geometry scale — ~0.93 µm/px on the PDMS culture array — with a computed 0.7549, and every cell
area in that well would move. The label a well opens with is therefore a quantitative fact about it, and
so is the stated well diameter that measured scale was derived from.

Driven end to end through the REAL objects: a real ``TargetingWindow`` built offscreen, the real
experiment controller's Save Slide Wells and Open Well, the real session reader and the real restore
pipeline, and the WIDGETS are read back — not the manifest. The slide's boxes hold distinct,
non-default values in every field (40x, binning 3, zoom 1.5, 4 expected wells, 6.25 mm), so a value
bound to the wrong source cannot pass for the right one, and every test states its CONTROL first.
"""
import json
import types
import zipfile
from pathlib import Path

import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.imaging import image_scale as _iscale
from raman.targeting.test_opening_a_slide_cut_well import (
    _ROIS, _open, _real_window, _slide_cells, _slide_landmarks, _slide_pixels)

#: What the operator's boxes read on the SLIDE — not one of them the value the widget is built with
#: (20x (0.45), binning 1, zoom 1.00, 18 expected wells), and the objective a different magnification
#: from the default, so the Keyence number it implies differs too.
_SLIDE_IMAGING = {"imaging_objective": "40× (0.6)", "imaging_binning": 3, "imaging_zoom": 1.5,
                  "slide_wells_expected": 4}
#: The construction defaults, i.e. exactly what a cut well used to open with.
_DEFAULT_IMAGING = {"imaging_objective": "20× (0.45)", "imaging_binning": 1, "imaging_zoom": 1.0,
                    "slide_wells_expected": 18}
#: A THIRD set, distinct from both, for "a bundle that states none leaves the boxes as they are": if the
#: boxes came back at the defaults that would be a restore, not leaving them alone.
_OTHER_IMAGING = {"imaging_objective": "4× (0.13)", "imaging_binning": 2, "imaging_zoom": 0.5,
                  "slide_wells_expected": 7}
_WIDGETS = {"imaging_objective": "_imaging_obj_combo", "imaging_binning": "_imaging_bin_spin",
            "imaging_zoom": "_imaging_zoom_spin", "slide_wells_expected": "_slide_wells_expected"}

#: The diameter the operator stated for this slide's wells, in millimetres, and the scale it produced —
#: the culture array's measured ~0.93 µm/px rather than any objective formula's value.
_SLIDE_MM = 6.25
_OTHER_MM = 3.75
_MEASURED_UPP = 0.9244


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _read_imaging(tw):
    return {k: (tw._imaging_obj_combo.currentText() if k == "imaging_objective"
                else getattr(tw, w).value())
            for k, w in _WIDGETS.items()}


def _set_imaging(tw, values):
    """Set the boxes as the OPERATOR would — signals live, so the objective pick runs its handler."""
    for key in ("imaging_binning", "imaging_zoom", "slide_wells_expected"):
        getattr(tw, _WIDGETS[key]).setValue(values[key])
    tw._imaging_obj_combo.setCurrentText(values["imaging_objective"])


def _set_mm(tw, mm):
    """State the well diameter without asking for a re-derive: these slides carry rectangles, so there
    is no fitted circle to derive from, and the scale in force is set explicitly beside it."""
    spin = tw._slide_wells_diameter_mm
    spin.blockSignals(True)
    try:
        spin.setValue(mm)
    finally:
        spin.blockSignals(False)


@pytest.fixture
def slide(_app, tmp_path, monkeypatch):
    """A slide in the REAL window with distinct imaging provenance and a MEASURED well-geometry scale,
    cut into A1 and B2 by the REAL Save Slide Wells."""
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a[1] if len(a) > 1 else a))
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    tw = _real_window()
    path = tmp_path / "slide_BF.tif"
    tifffile.imwrite(str(path), _slide_pixels())
    tw._apply_bf_loaded(tw._read_bf_arrays(str(path)))
    st = tw._state
    st["slide_regions"] = {w: tuple(float(v) for v in r) for w, r in _ROIS.items()}
    st["mosaic_cells"] = _slide_cells()
    st["landmarks"] = _slide_landmarks(float(tw._band_tol_spin.value()))
    st["um_per_px"] = 0.93
    _set_imaging(tw, _SLIDE_IMAGING)
    _set_mm(tw, _SLIDE_MM)
    # The wells then became this slide's ruler, replacing the objective formula's value: this is the
    # number every cell area on the slide was computed at, and the one each well must open with.
    st["image_um_per_px"] = _MEASURED_UPP
    st["image_um_per_px_source"] = _iscale.SCALE_SOURCE_WELL_GEOMETRY
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "E.rexp"), name="E")
    report = ctrl.save_slide_wells()
    assert report is not None and not warned, warned
    assert report["by_well"] == {"A1": 6, "B2": 6}, report
    return types.SimpleNamespace(tw=tw, ctrl=ctrl, tmp=tmp_path, exp=ctrl.get_experiment())


def _bundle_manifest(slide, well):
    from raman.session import experiment_store as _store
    with zipfile.ZipFile(str(_store.bundle_path_for(slide.exp, well))) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8"))


def _strip_keys_from_bundle(slide, well, keys):
    """Rewrite ``well``'s bundle without ``keys`` — a bundle a caller with nothing to read them from
    wrote (and what every bundle cut before this fix looked like)."""
    from raman.session import experiment_store as _store
    src = Path(_store.bundle_path_for(slide.exp, well))
    with zipfile.ZipFile(str(src)) as zf:
        members = [(i.filename, zf.read(i.filename)) for i in zf.infolist()]
    man = json.loads(dict(members)["manifest.json"].decode("utf-8"))
    for key in keys:
        man.pop(key, None)
        (man.get("display") or {}).pop(key, None)
    out = src.with_suffix(".rewritten.zip")
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in members:
            zf.writestr(name, json.dumps(man).encode("utf-8") if name == "manifest.json" else blob)
    out.replace(src)
    return man


# --------------------------------------------------------------------------------------------------
# the four boxes, read back off the WIDGETS after a real open
# --------------------------------------------------------------------------------------------------

def test_a_cut_well_opens_stating_what_its_slide_was_imaged_at(slide):
    tw = slide.tw
    _set_imaging(tw, _DEFAULT_IMAGING)
    _set_mm(tw, 0.0)
    assert _read_imaging(tw) == _DEFAULT_IMAGING, "control: the boxes must hold the defaults first"
    _open(slide, "B2")
    got = _read_imaging(tw)
    assert got == _SLIDE_IMAGING, (
        "well B2 opened stating the app's construction defaults instead of what its slide was imaged "
        f"at: {got}")
    assert tw._slide_wells_diameter_mm.value() == pytest.approx(_SLIDE_MM), (
        "the well diameter its slide's measured scale was derived from did not come with it")


def test_the_objective_a_cut_well_opens_with_is_the_one_its_measured_scale_came_from(slide):
    """The quantitative consequence, pinned: the opened well keeps the slide's MEASURED scale, and the
    box beside it names the objective that slide was imaged with, so there is nothing to "correct"."""
    tw = slide.tw
    # CONTROL: the combo really is wired to the scale. Re-picking an objective rewrites both the number
    # and its source — which is exactly the keystroke a wrong label invites.
    _set_imaging(tw, _DEFAULT_IMAGING)
    keyence = _iscale.keyence_um_per_px(20.0, binning=_DEFAULT_IMAGING["imaging_binning"],
                                       zoom=_DEFAULT_IMAGING["imaging_zoom"])
    assert tw._state["image_um_per_px"] == pytest.approx(keyence)
    assert tw._state["image_um_per_px_source"] == _iscale.SCALE_SOURCE_OBJECTIVE
    assert keyence != pytest.approx(_MEASURED_UPP), "control: the computed scale differs from measured"

    _open(slide, "B2")
    assert tw._state["image_um_per_px"] == pytest.approx(_MEASURED_UPP), (
        "the opened well lost its slide's measured pixel size")
    assert tw._state["image_um_per_px_source"] == _iscale.SCALE_SOURCE_WELL_GEOMETRY
    assert _read_imaging(tw)["imaging_objective"] == _SLIDE_IMAGING["imaging_objective"], (
        "the well opened naming an objective its slide was not imaged with, so an operator correcting "
        "it would replace the measured scale with the Keyence formula's")


def test_a_bundle_that_states_no_imaging_leaves_the_boxes_as_they_are(slide):
    """A caller that knows none of this writes none of the keys, and the restore then keeps whatever the
    boxes hold — it does not reset them to the defaults."""
    man = _strip_keys_from_bundle(slide, "A1", ("imaging_objective", "imaging_binning", "imaging_zoom",
                                                "slide_wells_expected", "well_diameter_mm"))
    assert "well_diameter_mm" not in man and "imaging_objective" not in man["display"], man["display"]
    _set_imaging(slide.tw, _OTHER_IMAGING)
    _set_mm(slide.tw, _OTHER_MM)
    assert _read_imaging(slide.tw) == _OTHER_IMAGING, "control: the boxes hold a third set first"
    _open(slide, "A1")
    assert _read_imaging(slide.tw) == _OTHER_IMAGING, (
        "a bundle stating no imaging provenance moved the boxes anyway")
    assert slide.tw._slide_wells_diameter_mm.value() == pytest.approx(_OTHER_MM)


def test_the_cut_wells_manifest_states_the_imaging_the_widgets_are_restored_from(slide):
    """The manifest side of the same fact, so a failure says which half broke: the four keys sit in the
    display block the restore reads, and the stated diameter is a top-level key."""
    man = _bundle_manifest(slide, "B2")
    assert {k: man["display"].get(k) for k in _SLIDE_IMAGING} == _SLIDE_IMAGING
    assert man.get("well_diameter_mm") == pytest.approx(_SLIDE_MM)
