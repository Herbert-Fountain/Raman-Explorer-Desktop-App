"""A one-well image's circle is named after the well it is FILED under — never after its grid position.

HERB'S DECISION, 2026-10-02. Find Well and Segment Cells' automatic placement put the one circle of a
one-well image through the slide rule (``grid_well_ids``), and a single circle is row A, column 1: it was
"A1" on every image, whichever well the image was. That name is the ``'{well}__'`` tag on every exported
point and the only thing that routes a returned spectrum back to its sample, so his real A1 well filed as
B3 exported 1711 of 1711 names as ``A1__…`` and its results would have loaded nothing into B3.

The rule now: the circle takes the well the image is filed under; with no well filed, the operator is ASKED,
with nothing preset; declined, the circle is left unnamed and that is said. A slide keeps the slide rule.
Filing the image later renames the circle, and the status box says it is a rename, not cells moving.

Driven on the real ``TargetingWindow`` built offscreen and the real experiment controller.
"""
import os
import types

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.session import image_layout as _il
from raman.targeting import targeting_slide_regions as tsr
from raman.targeting.test_opening_a_slide_cut_well import _real_window

_HW = (400, 400)
_CX, _CY, _R = 200.0, 200.0, 170.0


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _well_image(path):
    """One already-cropped well: a bright disc on a dark field."""
    h, w = _HW
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.full((h, w), 2000, np.uint16)
    img[(yy - _CY) ** 2 + (xx - _CX) ** 2 < _R ** 2] = 30000
    tifffile.imwrite(str(path), img)
    return str(path)


def _record(row=0, col=0, cx=_CX, cy=_CY, r=_R):
    """One found well as Find Well hands it to the panel (``_well_record``'s shape)."""
    return {"kind": "circle", "cx": cx, "cy": cy, "r": r, "detector": "single_well",
            "fit": {"rms_px": 0.5, "inlier_frac": 0.95, "ang_coverage": 0.9, "texture_cue_frac": None,
                    "radius_fixed": False}, "row": row, "col": col, "overview_stride": 1}


def _cells_in_the_well():
    out = []
    for cid, (x, y) in enumerate(((150.0, 150.0), (250.0, 150.0), (200.0, 250.0)), start=1):
        out.append({"id": cid, "x": x, "y": y, "area_px": 100,
                    "outline": [[x - 5, y - 5], [x + 5, y - 5], [x + 5, y + 5], [x - 5, y + 5]]})
    return out


@pytest.fixture
def rig(_app, tmp_path, monkeypatch):
    """The real window with one well image on screen, the real controller, NO experiment open; the
    which-well question answered from the test with its arguments recorded."""
    from raman.app import dialogs
    from raman.app import image_layout_dialog as _ild
    from raman.app import napari_explorer as ne
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    r = types.SimpleNamespace(asked=[], layout=(_il.UNANSWERED, None), logs=[])

    def _ask_layout(owner, **kw):
        r.asked.append(kw)
        return r.layout
    monkeypatch.setattr(_ild, "ask_layout", _ask_layout)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)      # the swap's own question only
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: None)
    tw = _real_window()
    real_log = tw._log
    tw._log = lambda msg, color=None: (r.logs.append((str(msg), color)), real_log(msg, color=color))[1]
    r.image = _well_image(tmp_path / "Well A1 Bright Field 40x.tif")
    tw._apply_bf_loaded(tw._read_bf_arrays(r.image))
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    deps["open_targeting_setup_window"] = lambda: None
    r.ctrl = ne._make_experiment_controller(**deps)
    r.tw, r.st, r.tmp = tw, tw._state, tmp_path
    return r


def _regions(rig):
    return sorted((rig.st.get("slide_regions") or {}))


def _rows(rig):
    return [combo.currentData() or None for _roi, combo, _row in getattr(rig.tw, "_slide_region_rows", [])]


def _said(rig):
    return " ".join(m for m, _c in rig.logs)


def _open_a_well(rig, well):
    """An experiment, with ``well`` opened from the plate and this well's image loaded into it."""
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    rig.ctrl.on_open_well(well)
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(rig.image))
    assert _il.aimed_at_a_well(rig.st, rig.ctrl.get_experiment()) == well, "control: the well is aimed"


def test_in_an_experiment_the_one_circle_takes_the_well_it_is_filed_under(rig):
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    named, _ = tsr.grid_well_ids([_record()], {}, [f"{r}{c}" for r in "ABCD" for c in range(1, 7)])
    assert named == {0: "A1"}, "control: by its position the one circle IS A1, so the test discriminates"
    rig.tw._apply_found_wells([_record()])
    assert _regions(rig) == ["B3"] and _rows(rig) == ["B3"], (_regions(rig), _rows(rig))
    assert rig.asked == [], "the well was asked although the image is filed under one"
    assert "filed under" in _said(rig), _said(rig)
    # ...and every exported point is tagged with it.
    from raman.targeting.targeting_acquisition import _wells_of_points
    assert _wells_of_points(rig.st, [(_CX, _CY)]) == ["B3"]


def test_an_image_nobody_has_called_a_slide_is_named_the_same_way(rig):
    """No answer recorded (a session from before the question) and ONE circle found: still one well."""
    _open_a_well(rig, "C3")              # C3, not C4: a new experiment is 6 x 3 (2026-10-22)
    _il.record_answer(rig.st, None)
    rig.tw._apply_found_wells([_record()])
    assert _regions(rig) == ["C3"], _regions(rig)


def test_with_no_well_filed_its_well_is_asked_with_nothing_preset(rig):
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.ONE_WELL, "D2")
    rig.tw._apply_found_wells([_record()])
    assert len(rig.asked) == 1, rig.asked
    asked = rig.asked[0]
    from raman.app import image_layout_dialog as _ild
    from raman.session.experiment import plate_well_ids
    # The grid of the plate on screen (2026-10-22): with no folder that is the plate a new experiment
    # starts on, 6 x 3, which Save As carries into the folder — not the 24-well plate.
    on_screen = rig.ctrl.get_experiment()
    assert on_screen.folder is None and len(plate_well_ids(on_screen)) == 18, "control: the 6 x 3 plate"
    assert list(asked.get("wells") or []) == list(plate_well_ids(on_screen)), asked
    assert "selected_well" not in asked, f"a well was handed in to pre-pick: {asked}"
    assert asked.get("prompt") == _ild.WHICH_WELL_PROMPT and asked.get("hint") == _ild.NO_EXPERIMENT_HINT
    assert _regions(rig) == ["D2"] and _rows(rig) == ["D2"], (_regions(rig), _rows(rig))
    # Answered, it is the operator's own choice: a second press of Find Well does not ask again.
    rig.tw._apply_found_wells([_record(cx=_CX + 2.0)])
    assert len(rig.asked) == 1 and _regions(rig) == ["D2"], (rig.asked, _regions(rig))


def test_declined_the_circle_is_left_unnamed_and_the_reason_is_said(rig):
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.UNANSWERED, None)
    rig.tw._apply_found_wells([_record()])
    assert _regions(rig) == [] and _rows(rig) == [None], (_regions(rig), _rows(rig))
    assert "Left without a well" in _said(rig) and "asked rather than taken from where" in _said(rig)


def test_a_slide_still_names_its_circles_by_position_and_asks_nothing(rig):
    _il.record_answer(rig.st, _il.SLIDE)
    rig.tw._apply_found_wells([_record(0, 0, 100.0, 100.0, 60.0), _record(0, 1, 300.0, 100.0, 60.0)])
    assert _regions(rig) == ["A1", "A2"] and rig.asked == [], (_regions(rig), rig.asked)


def test_filing_the_image_renames_its_circle_and_says_it_is_a_rename(rig):
    """Named D2 with no experiment open, then filed under B3: the circle is B3, every point is B3's, and
    the line says the well was RENAMED — not "that edit moved 3 cells between wells"."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.ONE_WELL, "D2")
    rig.tw._apply_found_wells([_record()])
    rig.st["mosaic_cells"] = _cells_in_the_well()
    assert _regions(rig) == ["D2"]
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    rig.logs.clear()
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, "B3")
    assert _regions(rig) == ["B3"] and _rows(rig) == ["B3"], (_regions(rig), _rows(rig))
    said = _said(rig)
    assert "now named B3 (it was D2)" in said and "moved" not in said, said
    from raman.targeting.targeting_acquisition import _wells_of_points
    assert _wells_of_points(rig.st, [(c["x"], c["y"]) for c in rig.st["mosaic_cells"]]) == ["B3"] * 3
    # ...and the plate and the title know it is the open well now (``well_filed`` on the shared bus).
    assert rig.st.get("active_well_id") == "B3" and "Well B3" in str(rig.st.get("_title_shown") or "")


def test_with_no_experiment_the_answer_does_not_claim_to_file_anything(rig):
    rig.tw._apply_image_layout_answer(_il.ONE_WELL)
    said = _said(rig)
    assert "Filing this image" not in said and "not filed" in said and "experiment" in said, said


def test_renamed_only_is_a_rename_of_one_well_and_nothing_else():
    box, circle = (10, 10, 50, 50), {"kind": "circle", "cx": 35.0, "cy": 35.0, "r": 25.0}
    assert tsr.renamed_only({"A1": box}, {"A1": circle}, {"B3": box}, {"B3": circle}) == ("A1", "B3")
    assert tsr.renamed_only({"A1": box}, {"A1": circle}, {"A1": box}, {"A1": circle}) is None
    assert tsr.renamed_only({"A1": box}, {"A1": circle}, {"B3": (11, 10, 50, 50)}, {"B3": circle}) is None
    assert tsr.renamed_only({"A1": box, "A2": box}, {}, {"B3": box}, {}) is None


def test_with_no_experiment_the_derived_plate_blocks_no_well_name(rig, monkeypatch):
    """With no experiment open the bus hands back the derived plate, whose one well is the loaded session
    read as "A1" — acquired, when it holds Raman. It used to refuse the next image's circle the name A1
    ("A1 is already acquired in this experiment") with no experiment open at all."""
    from raman.session.experiment import WellHandle, new_experiment
    derived = new_experiment(name="Imported experiment")
    derived.add_well(WellHandle(well_id="A1", bundle_path=str(rig.tmp / "loose.zip"), has_spectra=True))
    assert derived.well_status_of("A1") == "acquired", "control: the derived A1 reads acquired"
    rig.tw._targeting_shared["get_experiment"] = lambda: derived
    assert "A1" in rig.tw._slide_region_wells(), "the derived plate blocked A1 with no experiment open"
    derived.folder = str(rig.tmp / "Plate.rexp")                      # the same, inside an experiment
    assert "A1" not in rig.tw._slide_region_wells(), "control: a measured well of an experiment is refused"


# --- review 2026-10-02: a rename AFTER points were exported ----------------------------------------------

def _named_and_exported(rig, well="D2"):
    """With no experiment open: the circle answered ``well``, three cells, and an export recorded — what the
    band export writes (``exported_point_px``, ``bands_exported``)."""
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.layout = (_il.ONE_WELL, well)
    rig.tw._apply_found_wells([_record()])
    rig.st["mosaic_cells"] = _cells_in_the_well()
    rig.st["seg_params"] = {"model": "cellpose", "per_well": {well: {"model": "cellpose", "flow": 0.4}}}
    rig.st.update(exported_point_px={"c1_p0": (150.0, 150.0), "c2_p0": (250.0, 150.0)}, bands_exported={0})
    assert _regions(rig) == [well], "control: the circle carries the first answer"


def _confirms(rig, monkeypatch, answer):
    from raman.app import dialogs
    seen = []
    monkeypatch.setattr(dialogs, "confirm", lambda owner, text, **k: (seen.append(str(text)), answer)[1])
    return seen


def test_filing_after_an_export_under_another_well_asks_by_name_and_declined_keeps_the_circle(rig, monkeypatch):
    """Measured: exported as A1__, then filed as B3 — renamed without a word, and every band already on the
    microscope loaded nothing into B3. Now the filing asks, naming both tags; declined, nothing is filed and
    the circle keeps the name its exported points carry."""
    _named_and_exported(rig)
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    seen = _confirms(rig, monkeypatch, False)
    rig.logs.clear()
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, "B3")
    assert len(seen) == 1 and "D2__" in seen[0] and "B3" in seen[0] and "NOT load" in seen[0], seen
    assert _regions(rig) == ["D2"], _regions(rig)
    assert _il.aimed_at_a_well(rig.st, rig.ctrl.get_experiment()) is None
    assert "Filing this image as" not in _said(rig), _said(rig)


def test_a_confirmed_rename_after_an_export_says_only_what_is_true_and_is_kept(rig, monkeypatch):
    _named_and_exported(rig)
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    _confirms(rig, monkeypatch, True)
    rig.logs.clear()
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, "B3")
    assert _regions(rig) == ["B3"], _regions(rig)
    said = _said(rig)
    assert "every point exported from them now carry" not in said, said
    assert "every point exported from now on is tagged B3__" in said, said
    assert any("carry D2__" in m and c == "orange" for m, c in rig.logs), rig.logs
    assert tsr.former_names_of(rig.st, "B3") == ["D2"], rig.st.get("band_audit")
    # The Cellpose record of that one well goes with its name, so the wall model does not change.
    assert sorted((rig.st.get("seg_params") or {}).get("per_well") or {}) == ["B3"], rig.st.get("seg_params")


def test_a_result_tagged_with_the_former_name_is_explained_by_name(rig, monkeypatch):
    """Read back into B3, a file of D2__ points loads nothing (never aliased: in an experiment that also has
    a real D2 the cell ids overlap) — and the line says why, naming both."""
    from raman.session import pointlist_results as _plr
    _named_and_exported(rig)
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    _confirms(rig, monkeypatch, True)
    rig.tw._apply_image_layout_answer(_il.ONE_WELL, "B3")
    monkeypatch.setattr(_plr, "read_pointlist_result",
                        lambda path, **k: ({"D2__c1_p0": np.ones(8), "D2__c2_p0": np.ones(8)}, np.arange(8.0)))
    rig.logs.clear()
    rig.tw._load_band_result(str(rig.tmp / "band 0 result.txt"))
    said = _said(rig)
    assert "tagged D2__" in said and "named D2, before the image was filed as B3" in said, said
    assert not (rig.st.get("measured_ids") or ()), "a former name's points were loaded into B3"


def test_a_pure_rename_of_one_well_is_not_a_placement_change():
    """The A–G wall a cell is judged against is the circle and its segmentation record, not the well's name:
    a one-well rename (with its record re-keyed) keeps the signature; moving the circle does not, and on a
    slide the names still say which region is which."""
    from raman.targeting import point_layout as _pl
    box, circle = (30, 30, 340, 340), {"kind": "circle", "cx": 200.0, "cy": 200.0, "r": 170.0}
    seg = lambda w: {"model": "nucleus_seeded", "per_well": {w: {"model": "cellpose"}}}  # noqa: E731
    assert (_pl.border_signature({"A1": box}, {"A1": circle}, seg("A1"))
            == _pl.border_signature({"B3": box}, {"B3": circle}, seg("B3")))
    moved = dict(circle, cx=210.0)
    assert (_pl.border_signature({"A1": box}, {"A1": circle}, seg("A1"))
            != _pl.border_signature({"A1": box}, {"A1": moved}, seg("A1")))
    other = (400, 30, 300, 300)
    assert (_pl.border_signature({"A1": box, "A2": other}, {}, None)
            != _pl.border_signature({"A2": box, "A1": other}, {}, None))


# --- review 2026-10-02: an answered well that was REFUSED is not "not answered" --------------------------

def test_a_refused_well_is_said_as_refused_not_as_unanswered(rig):
    import json
    import zipfile
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.ctrl.new_experiment(str(rig.tmp / "Plate.rexp"))
    wells = rig.tmp / "Plate.rexp" / "wells"
    wells.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(wells / "B3.zip", "w") as z:
        z.writestr("manifest.json", json.dumps({"measured_ids": [1, 2]}))      # B3 holds Raman
    rig.layout = (_il.ONE_WELL, "B3")
    rig.logs.clear()
    rig.tw._apply_found_wells([_record()])
    said = _said(rig)
    assert "already holds Raman" in said, said
    assert "it was not answered" not in said and "Filing this image as" not in said, said
    assert "the well you chose was not filed" in said, said
    assert _regions(rig) == [], _regions(rig)


# --- review 2026-10-02: the filed well's name holds at every boundary ------------------------------------

def _combo(rig):
    rows = getattr(rig.tw, "_slide_region_rows", [])
    assert len(rows) == 1, rows
    return rows[0][1]


def test_inside_a_filed_well_the_well_row_is_held_to_it_and_freed_when_released(rig):
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._apply_found_wells([_record()])
    combo = _combo(rig)
    assert not combo.isEnabled() and "filed under B3" in combo.toolTip(), (combo.isEnabled(), combo.toolTip())
    rig.ctrl.release_well()
    assert combo.isEnabled() and combo.toolTip() == "", "the row stayed held with nothing filed"


def test_the_export_refuses_a_one_well_circle_named_another_well_than_its_filing(rig):
    """However it got there (the Well row, a bundle from before the rule), a circle named C5 on an image
    filed under B3 would tag every point C5__ and load nothing back into B3: refused, naming both."""
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._apply_found_wells([_record()])
    rig.st["mosaic_cells"] = _cells_in_the_well()
    assert tsr.misnamed_one_well_reason(rig.tw) is None, "control: named after its filing, nothing to refuse"
    combo = _combo(rig)
    combo.setCurrentIndex(combo.findData("C2"))       # C2: the plate is 6 x 3 (2026-10-22), it has no C5
    why = tsr.misnamed_one_well_reason(rig.tw)
    assert why and "filed under well B3" in why and "named C2" in why, why
    assert rig.tw._export_block({"summary": None, "calibrated": False, "rms_ok": True}) == why


def test_a_bundle_whose_circle_was_named_by_position_reopens_named_after_its_well(rig):
    """A B3 bundle saved before 2026-10-02 carries the positional A1. Opened from the plate it is renamed B3,
    and the rename is said."""
    from raman.core.qt_wait import wait_for
    _open_a_well(rig, "B3")
    _il.record_answer(rig.st, _il.ONE_WELL)
    rig.tw._apply_found_wells([_record()])
    rig.st["mosaic_cells"] = _cells_in_the_well()
    combo = _combo(rig)
    combo.setCurrentIndex(combo.findData("A1"))                 # what the old build saved
    assert _regions(rig) == ["A1"]
    rig.tw._save_session(save_as=False)
    assert wait_for(lambda: not rig.st.get("_saving"), timeout_s=60)
    rig.ctrl.on_open_well("C3")
    assert _regions(rig) == [], "control: C3 is an empty well"
    rig.logs.clear()
    rig.ctrl.on_open_well("B3")
    assert _regions(rig) == ["B3"] and _rows(rig) == ["B3"], (_regions(rig), _rows(rig))
    assert "now named B3 (it was A1)" in _said(rig), _said(rig)


def test_the_well_row_offers_the_experiments_own_grid(rig):
    """2026-10-22: the one circle's well row lists the open experiment's wells — A1 to F3 on a 6 x 3 plate,
    E1 and A10 on an 8 x 12 one — never the 24-well plate's A4 to D6 on a plate that has no such wells."""
    from raman.session.experiment import new_experiment
    from raman.session.plate_layout import PlateLayout
    six = new_experiment(name="P", layout=PlateLayout(6, 3))
    six.folder = str(rig.tmp / "P.rexp")
    rig.tw._targeting_shared["get_experiment"] = lambda: six
    offered = rig.tw._slide_region_wells()
    assert offered[-1] == "F3" and "E1" in offered and "A4" not in offered and "D6" not in offered
    big = new_experiment(name="Q", layout=PlateLayout(8, 12))
    big.folder = str(rig.tmp / "Q.rexp")
    rig.tw._targeting_shared["get_experiment"] = lambda: big
    assert {"A10", "H12"} <= set(rig.tw._slide_region_wells())


def test_a_slide_position_the_plate_lacks_is_said_as_not_on_the_plate_not_as_acquired():
    """Review 2026-10-22: on a 6 x 3 experiment a slide circle at A4 is unnamed because the plate has no A4,
    which is a different fact from "A4 is already acquired" and must be said as itself."""
    from raman.session.plate_layout import PlateLayout
    six = PlateLayout(6, 3).well_ids()
    rec = dict(_record(row=0, col=3))
    named, unnamed = tsr.grid_well_ids([rec], {}, six, plate=six)
    assert named == {} and len(unnamed) == 1
    why = unnamed[0][1]
    assert "A4" in why and "no well A4" in why and "acquired" not in why, why


def test_a_rows_own_acquired_well_is_listed_in_reading_order(rig):
    """The row's own well, put back into a list that leaves acquired wells out, sits where it reads."""
    from raman.session.experiment import WellHandle, new_experiment
    from raman.session.plate_layout import PlateLayout
    big = new_experiment(name="Q", layout=PlateLayout(8, 12))
    big.folder = str(rig.tmp / "Q.rexp")
    big.add_well(WellHandle("A10", bundle_path=str(rig.tmp / "A10.zip"), has_spectra=True))
    rig.tw._targeting_shared["get_experiment"] = lambda: big
    ids = rig.tw._slide_region_wells(include="A10")
    assert ids.index("A9") < ids.index("A10") < ids.index("A11"), ids[:14]
