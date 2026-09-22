"""A saved slide session stays protected on every route, not only the floppy's (review of 486ee8e).

The floppy writes a slide's whole session to ``<experiment>/slides/<capture id>.zip``, referencing its
images kept once in ``captures/``, and refuses to replace it with a fresh load of the same image. The
review found the routes around that rule:

* Save As — the route the refusal itself recommends — offered the protected slide file as its default
  (``session_path`` points there after a slide save or Open Slide, and survives a new bright field), and
  accepting it replaced the saved slide's work with what was on screen AND embedded the 0.8 GB bright
  field a second time;
* the same refused press still re-cut every well first, replacing 4021 segmented cells with an empty cut;
* an image saved unfiled, reopened with Open Slide and then cut into wells recorded the experiment's kept
  copy as the capture's source instead of where the image was acquired;
* Open Slide's refusal of a missing kept file spoke of a WELL and advised moving the slide file into the
  wells folder;
* Open Slide restored the 10x scale but showed "20x (0.45)" in the Imaging objective box and 18 in
  Expected wells.

Driven through the real objects (the rig of ``test_floppy_saves_the_experiment``: a real window, the real
experiment controller, the real session writer and loader, a real experiment folder under ``tmp_path``).
"""
import os

from raman.app.test_floppy_saves_the_experiment import (  # noqa: F401  (fixtures)
    _app, _bundle, _load_named_slide, _raman_on_the_slide, _sha, _wait_for_session_save, rig)
from raman.app.test_floppy_saves_the_slide import (
    _add_blue, _cap, _manifest, _press, _slide_zip, _yes)
from raman.targeting import test_slide_wells_keep_one_capture as _K


def _offer(monkeypatch, answer, *, into=None):
    """Answer the Save As dialog with ``answer``; record what it proposed. ``None`` accepts the proposed
    NAME but writes it inside ``into`` (the test's own folder): the proposal is the app's sessions folder,
    relative to the working directory, and accepting it verbatim wrote a real session into the checkout's
    data/targeting/sessions -- where it could replace an operator's session of the same name."""
    from raman.app import dialogs
    offered = []

    def _pick(_owner, _title, start_dir="", **_k):
        offered.append(start_dir)
        if answer is None:
            assert into, "accepting the proposal needs a folder inside the test's tmp_path"
            return os.path.join(str(into), os.path.basename(str(start_dir)) or "session.zip")
        return answer
    monkeypatch.setattr(dialogs, "get_save_file", _pick)
    return offered


# --------------------------------------------------------------------------------------------------
# 1. Save As never proposes, and never writes, a slide file
# --------------------------------------------------------------------------------------------------

def test_save_as_after_the_refusal_does_not_offer_the_protected_slide(rig, monkeypatch):
    rig.st["blank_px"] = [(11.0, 12.0)]
    _press(rig)
    slide = _slide_zip(rig)
    before = _sha(slide)
    _load_named_slide(rig.tw, rig.bf_path)                # the same file, fresh: none of that work
    _press(rig)
    assert any("already holds" in w for w in rig.warned), "control: the floppy refused"
    offered = _offer(monkeypatch, None, into=os.path.dirname(rig.bf_path))   # the refusal's advice: Save As
    rig.tw._save_session(save_as=True)
    _wait_for_session_save(rig.st)
    assert offered and os.path.normcase(offered[0]) != os.path.normcase(slide), offered
    assert os.path.dirname(offered[0]) != os.path.dirname(slide), offered
    assert _sha(slide) == before, "Save As replaced the saved slide"


def test_save_as_onto_a_slide_file_is_refused_and_writes_nothing(rig, monkeypatch):
    rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
    _press(rig)
    slide = _slide_zip(rig)
    before = _sha(slide)
    rig.st["blank_px"] = [(21.0, 22.0)]
    _offer(monkeypatch, slide)                            # the operator picks the slide file anyway
    rig.warned.clear()
    rig.tw._save_session(save_as=True)
    _wait_for_session_save(rig.st)
    assert _sha(slide) == before, "Save As wrote into the slides folder"
    man, names = _manifest(slide)
    assert not [n for n in names if n.startswith("bright_field")], names
    assert any("slides folder" in w for w in rig.warned), rig.warned
    # THE CONTROL: a place outside the slides folder is written as an ordinary session.
    elsewhere = os.path.join(os.path.dirname(rig.bf_path), "kept elsewhere.zip")
    _offer(monkeypatch, elsewhere)
    rig.tw._save_session(save_as=True)
    _wait_for_session_save(rig.st)
    assert os.path.isfile(elsewhere)


def test_a_plain_save_whose_session_is_a_slide_file_asks_for_a_name_instead(rig, monkeypatch):
    """With the experiment closed, the ordinary save re-saves to ``session_path`` without asking — which
    after Open Slide is the slide file, written then without the experiment's rules."""
    _press(rig)
    slide = _slide_zip(rig)
    before = _sha(slide)
    assert rig.st["session_path"] == slide, "control: the session is the slide file"
    offered = _offer(monkeypatch, "")                     # the operator cancels the name
    rig.st["blank_px"] = [(31.0, 32.0)]
    rig.tw._save_session(save_as=False)
    _wait_for_session_save(rig.st)
    assert offered, "the save wrote into the slide file without asking for a name"
    assert _sha(slide) == before


# --------------------------------------------------------------------------------------------------
# 2. A refused slide save re-cuts no well
# --------------------------------------------------------------------------------------------------

def test_a_refused_slide_save_leaves_every_well_as_it_was(rig):
    _raman_on_the_slide(rig)                              # ...so the first press files the wells
    _press(rig)
    wells = {w: _sha(_bundle(rig, w)) for w in _K._WELLS}
    slide = _sha(_slide_zip(rig))
    _load_named_slide(rig.tw, rig.bf_path)                # fresh load, wells found again ...
    rig.st["mosaic_cells"] = []                           # ... and no cells yet
    rig.logs.clear()
    _press(rig)
    assert _sha(_slide_zip(rig)) == slide
    assert any("already holds a saved session" in w for w in rig.warned), rig.warned
    changed = [w for w in _K._WELLS if _sha(_bundle(rig, w)) != wells[w]]
    assert changed == [], f"a refused slide save re-cut {changed}"
    assert rig.st["_title_shown"].endswith("Unsaved changes"), rig.st["_title_shown"]
    # THE CONTROL: opened with Open Slide, the same press cuts the wells again.
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    rig.st["mosaic_cells"] = []
    _press(rig)
    assert [w for w in _K._WELLS if _sha(_bundle(rig, w)) != wells[w]], "control: no well was re-cut"


# --------------------------------------------------------------------------------------------------
# 3. Provenance: an image saved unfiled, reopened and cut, keeps where it was acquired
# --------------------------------------------------------------------------------------------------

def test_an_unfiled_slide_reopened_and_cut_keeps_where_it_was_acquired(rig):
    blue = _add_blue(rig)
    regions, circles = dict(rig.st["slide_regions"]), dict(rig.st["slide_region_wells"])
    rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
    _press(rig)
    cap = _cap(rig.bf_path)
    assert cap not in (rig.exp.captures or {}), "control: an unfiled save records no capture"
    _yes(rig.ctrl.open_slide, cap)
    assert "captures" in rig.st["bf_path"], "control: the reopened image is the kept copy"
    rig.st["slide_regions"], rig.st["slide_region_wells"] = regions, circles
    rig.st["mosaic_cells"] = _K._cells()
    _raman_on_the_slide(rig)                              # ...so this press cuts the reopened slide
    _press(rig)
    rec = rig.exp.captures[cap]
    assert rec["bf"] == rig.bf_path, rec
    assert rec.get("fl") == blue, rec
    assert (rec.get("fl_channels") or {}).get("0") == blue, rec
    assert not rig.warned, rig.warned


# --------------------------------------------------------------------------------------------------
# 4. Open Slide's refusal of a missing kept file speaks of the slide
# --------------------------------------------------------------------------------------------------

def test_a_missing_kept_file_is_refused_in_words_about_the_slide(rig):
    _press(rig)
    cap = _cap(rig.bf_path)
    folder = os.path.join(rig.folder, "captures", cap)
    (bf,) = [n for n in os.listdir(folder) if n.startswith("bright_field-")]
    os.rename(os.path.join(folder, bf), os.path.join(folder, bf + ".gone"))
    rig.logs.clear()
    _yes(rig.ctrl.open_slide, cap)
    (said,) = [m for m, c in rig.logs if c == "red" and "not opened" in m]
    assert "wells folder" not in said and "This well's" not in said, said
    assert "slides folder" in said and "slide" in said, said


# --------------------------------------------------------------------------------------------------
# 5. Open Slide shows the imaging objective and expected wells the slide was saved with
# --------------------------------------------------------------------------------------------------

def test_open_slide_restores_the_imaging_objective_binning_and_expected_wells(rig):
    tw = rig.tw
    tw._imaging_obj_combo.setCurrentText("10× (0.3)")
    tw._imaging_bin_spin.setValue(2)
    tw._slide_wells_expected.setValue(15)
    scale = rig.st["image_um_per_px"]
    assert abs(scale - 7.54884 / 10 * 2) < 1e-6, "control: the pick set the scale"
    _press(rig)
    tw._imaging_obj_combo.setCurrentText("40× (0.6)")     # distinct values on screen before the open
    tw._imaging_bin_spin.setValue(3)
    tw._slide_wells_expected.setValue(4)
    assert rig.st["image_um_per_px"] != scale, "control: the scale moved"
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    assert tw._imaging_obj_combo.currentText() == "10× (0.3)"
    assert tw._imaging_bin_spin.value() == 2
    assert tw._slide_wells_expected.value() == 15
    assert abs(rig.st["image_um_per_px"] - scale) < 1e-9, "the restore re-derived the scale"


def test_restoring_the_objective_box_does_not_replace_a_scale_from_elsewhere(rig):
    """The boxes are put back as display: when the scale in force came from the file's metadata, the
    reopened objective box must not re-derive it (that would be a 10x scale over a metadata one)."""
    from raman.imaging.image_scale import SCALE_SOURCE_METADATA
    tw = rig.tw
    tw._imaging_obj_combo.setCurrentText("10× (0.3)")
    rig.st["image_um_per_px"], rig.st["image_um_per_px_source"] = 0.4321, SCALE_SOURCE_METADATA
    _press(rig)
    tw._imaging_obj_combo.setCurrentText("40× (0.6)")     # distinct pick on screen before the open
    rig.st["image_um_per_px"], rig.st["image_um_per_px_source"] = 0.4321, SCALE_SOURCE_METADATA
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    assert tw._imaging_obj_combo.currentText() == "10× (0.3)", "control: the box was restored"
    assert rig.st["image_um_per_px_source"] == SCALE_SOURCE_METADATA
    assert abs(rig.st["image_um_per_px"] - 0.4321) < 1e-9, rig.st["image_um_per_px"]
