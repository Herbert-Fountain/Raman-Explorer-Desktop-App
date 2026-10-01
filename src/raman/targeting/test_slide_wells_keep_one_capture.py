"""Save Slide Wells keeps the slide's images ONCE per experiment, and every well points at that copy.

Before 2026-09-21 each coverslip well's bundle re-embedded the WHOLE capture (the bright field and every
colour's file) so the loader could cut the well back out: 11.6 GB of ``wells/`` for the 15-well culture
array, ~45 GB projected for the 18-well slide. Now the capture's files are copied once into
``<experiment>/captures/<capture id>/`` and each bundle records a reference (path relative to the
experiment folder, SHA-256, size) beside the crop shape and origin it already recorded.

Driven through the REAL objects, as ``test_opening_a_slide_cut_well`` is: a real ``TargetingWindow``
built offscreen, the real experiment controller's Save Slide Wells and Open Well, the real session reader
and restore pipeline and the real per-colour reader. The slide is ``gui_flows.make_well_slide`` (round
PDMS wells, a TILED tiff like the real exports) with a Blue colour at two-thirds of its resolution, as the
real culture array's Blue is, so every reopened colour goes through the resample to the parent AND the
illumination fit on the whole parent. The well opened is B3, whose box origin (660, 348) is neither
(0, 0) nor symmetric, so a window cut at the wrong origin, or with x and y swapped, lands on other pixels.

The equivalence test builds the OLD embedded bundle for every well FROM THE SAME INPUTS — the very
arguments Save Slide Wells hands the writer, minus the reference — and opens both in the same window.
"""
import json
import os
import shutil
import types
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.targeting.test_opening_a_slide_cut_well import _real_window

_R = 120                                  # well radius, px (make_well_slide's default)
_PITCH = int(round(2.6 * _R))             # 312: make_well_slide's grid pitch
_HW = (2 * _PITCH, 3 * _PITCH)            # (624, 936): a 2 x 3 grid of wells
_WELLS = {f"{'AB'[i]}{j + 1}": ((j + 0.5) * _PITCH, (i + 0.5) * _PITCH) for i in range(2) for j in range(3)}
_OPENED = "B3"
_BLUE_HW = (416, 624)                     # two-thirds of the bright field, the real Blue's ratio


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _box(cx, cy):
    return (cx - _R, cy - _R, 2.0 * _R, 2.0 * _R)


def _circle(cx, cy):
    return {"kind": "circle", "cx": cx, "cy": cy, "r": float(_R), "detector": "test",
            "fit": {"rms_px": 0.5, "inlier_frac": 0.95, "ang_coverage": 0.9, "texture_cue_frac": None,
                    "radius_fixed": False}}


def _cells():
    """Three 10 x 10 px cells inside each well, with slide readouts on them (distinct per cell)."""
    cells, cid = [], 1
    for wid, (cx, cy) in sorted(_WELLS.items()):
        for k, (dx, dy) in enumerate(((-40, -10), (5, 30), (35, -45))):
            x, y = cx + dx, cy + dy
            cells.append({"id": cid, "x": x, "y": y, "area_px": 100,
                          "outline": [[x - 5, y - 5], [x + 5, y - 5], [x + 5, y + 5], [x - 5, y + 5]],
                          "fl": {"0": 1000.0 + 7.25 * cid}, "fl_raw": {"0": 1100.0 + 7.25 * cid}})
            cid += 1
    return cells


def _blue_file(path):
    """A Blue export at two-thirds resolution: an illumination gradient (so the whole-capture fit has
    something to find) times a random texture (so every pixel of a window is its own)."""
    rng = np.random.default_rng(11)
    y, x = np.mgrid[0:_BLUE_HW[0], 0:_BLUE_HW[1]]
    plane = (3000 + 4 * y + 3 * x + rng.integers(0, 400, _BLUE_HW)).astype(np.uint16)
    rgb = np.zeros(_BLUE_HW + (3,), np.uint16)
    rgb[..., 2] = plane
    tifffile.imwrite(str(path), rgb, photometric="rgb")
    return str(path)


def _open(ctx, well):
    from raman.app.gui_flows import MessageBoxDriver
    with MessageBoxDriver(answer_yes=True):
        ctx.ctrl.on_open_well(well)


def _snapshot(tw):
    """What an opened well holds: its bright field, its Blue window and model, and its cells."""
    from raman.imaging import fl_slots
    st = tw._state
    blue = fl_slots.channel(st.get("fl") or {}, "0") or {}
    return types.SimpleNamespace(
        bf=np.array(st["bf_img"], copy=True),
        blue=(None if blue.get("plane") is None else np.array(blue["plane"], copy=True)),
        field=blue.get("capture_field"),
        labels=(None if st.get("labels") is None else np.array(st["labels"], copy=True)),
        cells=[{k: c.get(k) for k in ("id", "x", "y", "area_px", "outline", "excluded", "fl", "fl_raw")}
               for c in st.get("mosaic_cells") or []],
        crop_origin=st.get("crop_origin"),
        provenance=dict((st.get("fl") or {}).get("readout_flatfield") or {}))


def _kept_files(exp_folder):
    root = Path(exp_folder) / "captures"
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


@pytest.fixture
def slide(_app, tmp_path, monkeypatch):
    """A well slide with a Blue colour loaded in the REAL window and cut into six wells by the REAL Save
    Slide Wells. Every bundle it writes is ALSO written the old, embedded way from the same arguments,
    into ``legacy/wells/``, for the equivalence test."""
    from raman.app import dialogs
    from raman.app import napari_explorer as ne
    from raman.app.gui_flows import make_well_slide
    from raman.app.test_napari_explorer_helpers import _experiment_controller_deps
    from raman.app.test_well_swap import _FakeEW
    from raman.session import session_io, slide_bundle
    warned = []
    monkeypatch.setattr(dialogs, "warn", lambda *a, **k: warned.append(a[1] if len(a) > 1 else a))
    monkeypatch.setattr(session_io, "_current_session_path", None, raising=False)
    originals = tmp_path / "E_drive"
    originals.mkdir()
    bf_path = str(make_well_slide(originals / "Full Slide 10x.tif"))
    blue_path = _blue_file(originals / "Full Slide Blue.tif")
    tw = _real_window()
    tw._apply_bf_loaded(tw._read_bf_arrays(bf_path))
    res = tw._read_fl_channel(blue_path, tw._state["bf_img"].shape[:2], 0, "blue")
    assert res["resampled_from"] == _BLUE_HW, "control: the Blue is resampled to the bright field"
    tw._apply_fl_channel_loaded(res, "0", orig_name="Full Slide Blue.tif")
    st = tw._state
    st["slide_regions"] = {w: _box(*c) for w, c in _WELLS.items()}
    st["slide_region_wells"] = {w: _circle(*c) for w, c in _WELLS.items()}
    st["mosaic_cells"] = _cells()
    st["fl"]["readout_flatfield"] = {"0": {"applied": True, "method": "local", "scope": "image"}}
    real_write = slide_bundle.write_well_bundle
    legacy = tmp_path / "legacy" / "wells"
    legacy.mkdir(parents=True)

    def _both(zip_path, **kw):
        out = real_write(zip_path, **kw)
        real_write(legacy / os.path.basename(str(zip_path)), **dict(kw, shared=None, bf_path=bf_path))
        return out
    monkeypatch.setattr(slide_bundle, "write_well_bundle", _both)
    deps, _calls = _experiment_controller_deps()
    deps["targeting_window"] = tw
    deps["explore_window"] = _FakeEW()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.new_experiment(str(tmp_path / "Slide.rexp"), name="Slide")
    report = ctrl.save_slide_wells()
    assert report is not None and not warned, warned
    assert report["by_well"] == {w: 3 for w in _WELLS}, report
    exp = ctrl.get_experiment()
    return types.SimpleNamespace(tw=tw, ctrl=ctrl, exp=exp, warned=warned, tmp=tmp_path,
                                 bf_path=bf_path, blue_path=blue_path, legacy=legacy,
                                 folder=str(exp.folder))


# --------------------------------------------------------------------------------------------------
# SAVE: one kept copy, N small bundles, and a second press writes no second copy
# --------------------------------------------------------------------------------------------------

def test_save_slide_wells_keeps_one_copy_of_each_file_and_writes_small_bundles(slide):
    kept = _kept_files(slide.folder)
    assert len(kept) == 2, f"expected the bright field and the Blue once each: {kept}"
    for original in (slide.bf_path, slide.blue_path):
        twins = [p for p in kept if p.read_bytes() == Path(original).read_bytes()]
        assert len(twins) == 1, f"{original} is not kept exactly once, byte for byte"
        assert twins[0].suffix == ".tif", "the original extension was not kept"
    capture_bytes = sum(p.stat().st_size for p in kept)
    for wid in _WELLS:
        bundle = slide.exp.well(wid).bundle_path
        with zipfile.ZipFile(bundle) as zf:
            names = zf.namelist()
            man = json.loads(zf.read("manifest.json"))
        assert not [n for n in names if n.startswith(("bright_field", "fluorescence"))], (
            f"{wid} still embeds an image: {names}")
        assert os.path.getsize(bundle) < capture_bytes / 20, (wid, os.path.getsize(bundle), capture_bytes)
        assert man["schema_version"] == 5 and man["bright_field"]["stored_as"] is None
        ref = man["bright_field"]["shared"]
        assert ref["path"].startswith("captures/") and not os.path.isabs(ref["path"]), ref
        blue = man["fluorescence_channels"][0]
        assert blue["stored_as"] is None and blue["shared"]["path"].startswith("captures/"), blue
        assert man["crop_origin"] == list(_box(*_WELLS[wid])[:2]), man["crop_origin"]
    with zipfile.ZipFile(slide.legacy / f"{_OPENED}.zip") as zf:
        assert "bright_field.tif" in zf.namelist(), "control: the old layout embeds the whole capture"
    # The index records the capture's kept copy beside its original paths, relative to the folder.
    (cap_id, record), = slide.exp.captures.items()
    assert record["copy"]["bf"]["path"].startswith(f"captures/{cap_id}/"), record
    assert record["bf"] == slide.bf_path, "the original's path is kept as provenance"


def test_a_second_press_writes_no_second_copy_and_no_second_capture(slide, monkeypatch):
    from raman.session import shared_capture
    before = {p: p.stat().st_mtime_ns for p in _kept_files(slide.folder)}
    cap_before = dict(slide.exp.captures)
    copies = []
    real = shared_capture._copy_verified
    monkeypatch.setattr(shared_capture, "_copy_verified",
                        lambda *a, **k: copies.append(a) or real(*a, **k))
    assert slide.ctrl.save_slide_wells() is not None and not slide.warned, slide.warned
    assert copies == [], f"the second press copied again: {copies}"
    assert {p: p.stat().st_mtime_ns for p in _kept_files(slide.folder)} == before
    assert list(slide.exp.captures) == list(cap_before), (
        f"the second press registered another capture: {list(slide.exp.captures)}")


def test_wells_are_never_cut_from_an_image_that_is_itself_one_wells_window(slide):
    """Inside an opened well the bright field is a WINDOW of the kept slide file. Boxes drawn there are in
    the window's frame, but the capture the wells would reference is the whole slide, so every window cut
    from it would be in the wrong place — and B3's own bundle would be overwritten with one. Refused."""
    tw = slide.tw
    _open(slide, _OPENED)
    bundle = Path(slide.exp.well(_OPENED).bundle_path)
    before = bundle.read_bytes()
    tw._state["slide_regions"] = {_OPENED: (10.0, 10.0, 100.0, 100.0)}
    tw._state["slide_region_wells"] = None
    slide.warned.clear()
    assert slide.ctrl.save_slide_wells() is None
    assert slide.warned and "window" in str(slide.warned[-1]), slide.warned
    assert bundle.read_bytes() == before, "the well's bundle was rewritten from its own window"
    assert slide.exp.well(_OPENED).source["roi"] == [int(v) for v in _box(*_WELLS[_OPENED])]


# --------------------------------------------------------------------------------------------------
# OPEN: a referencing well opens exactly as the embedded well built from the same inputs
# --------------------------------------------------------------------------------------------------

def test_a_well_opened_from_the_kept_copy_equals_the_embedded_well(slide):
    from raman.imaging import fl_channels as flc
    tw = slide.tw
    _open(slide, _OPENED)
    assert slide.exp.active_well_id == _OPENED
    new = _snapshot(tw)
    tw._load_session_path(str(slide.legacy / f"{_OPENED}.zip"))
    old = _snapshot(tw)
    x, y, w, h = (int(v) for v in _box(*_WELLS[_OPENED]))
    parent = tifffile.imread(slide.bf_path).astype(np.float32)
    assert np.array_equal(new.bf, parent[y:y + h, x:x + w]), "the bright field is not B3's window"
    assert np.array_equal(new.bf, old.bf), "bright field differs from the embedded well's"
    assert new.blue is not None and old.blue is not None, "a colour did not open"
    assert np.array_equal(new.blue, old.blue), "Blue window differs from the embedded well's"
    # The illumination model is fitted on the FULL parent: the whole Blue, resampled to the bright
    # field's size, exactly as the slide held it — never on the window.
    whole = flc.resample_fl_to_bf(tifffile.imread(slide.blue_path)[..., 2], _HW)
    assert np.array_equal(new.blue, whole[y:y + h, x:x + w]), "Blue is not B3's window of the slide"
    want = flc.estimate_flatfield(whole)
    for snap in (new, old):
        assert snap.field["shape"] == _HW and tuple(snap.field["origin"]) == (x, y), snap.field
        assert set(snap.field["model"]) == set(want) and all(
            np.array_equal(np.asarray(snap.field["model"][k]), np.asarray(want[k])) for k in want)
    assert new.cells == old.cells and new.cells, "the cells or their readouts differ"
    assert {c["id"] for c in new.cells} == {16, 17, 18}, "B3's cells are not the ones cut into it"
    assert new.provenance == old.provenance == {"0": {"applied": True, "method": "local",
                                                      "scope": "image"}}
    assert np.array_equal(new.labels, old.labels) and new.crop_origin == old.crop_origin
    # Readouts computed inside the well, from its plane and its capture model, agree to the bit.
    mask = new.labels > 0
    got = [flc.compute_readouts_dual(s.cells, s.blue, flatfield_on=True, cell_mask=mask,
                                     field=s.field) for s in (new, old)]
    assert got[0][0] == got[1][0] and got[0][1] == got[1][1], "per-cell readouts differ"
    assert got[0][2]["scope"] == "capture" and len(got[0][0]) == 3


def test_a_moved_experiment_folder_still_opens_its_wells(slide):
    tw = slide.tw
    moved = slide.tmp / "another drive" / "Renamed Slide.rexp"
    shutil.move(slide.folder, moved)
    tw._load_session_path(str(moved / "wells" / f"{_OPENED}.zip"))
    x, y, w, h = (int(v) for v in _box(*_WELLS[_OPENED]))
    parent = tifffile.imread(slide.bf_path).astype(np.float32)
    assert np.array_equal(tw._state["bf_img"], parent[y:y + h, x:x + w])
    assert str(tw._state["bf_path"]).startswith(str(moved)), tw._state["bf_path"]
    assert _snapshot(tw).blue is not None, "the Blue did not open from the moved folder"


def test_the_record_repair_and_the_figure_panel_read_the_kept_copy_as_they_read_an_embedded_one(slide):
    """The two other readers of a bundle's images: the comparison-record repair (every File > Open
    Experiment) and the full-resolution figure panel. From the same inputs, both give the same arrays
    whether the well references the kept copy or embeds the capture."""
    from raman.session import figure_board, view_repair
    new_b = slide.exp.well(_OPENED).bundle_path
    old_b = str(slide.legacy / f"{_OPENED}.zip")
    view = slide.exp.well(_OPENED).view_path
    new_p = figure_board.read_full_panel(new_b, view, well_id=_OPENED)
    old_p = figure_board.read_full_panel(old_b, view, well_id=_OPENED)
    assert new_p.fluorescence is not None, "the panel lost its colour"
    assert np.array_equal(new_p.bright_field, old_p.bright_field)
    assert np.array_equal(new_p.fluorescence, old_p.fluorescence)
    records = {}
    for tag, bundle in (("new", new_b), ("old", old_b)):
        rec = slide.tmp / f"{tag}.npz"
        shutil.copy(view, rec)
        assert view_repair.rebuild_view_record(bundle, str(rec), well_id=_OPENED) == str(rec)
        with np.load(rec, allow_pickle=False) as z:
            records[tag] = {k: np.asarray(z[k]) for k in z.files}
    assert set(records["new"]) == set(records["old"]) and "fl_image" in records["new"]
    for k in records["new"]:
        a, b = records["new"][k], records["old"][k]
        same = (np.array_equal(a, b, equal_nan=True) if a.dtype.kind == "f"
                else np.array_equal(a, b))
        assert same, f"record key {k} differs"


def test_the_record_repair_leaves_a_record_alone_when_the_kept_file_is_missing(slide):
    from raman.session import figure_board, shared_capture, view_repair
    kept, _ref = _kept_bf(slide)
    kept.rename(kept.with_name(kept.name + ".moved"))
    view = slide.exp.well(_OPENED).view_path
    before = Path(view).read_bytes()
    assert view_repair.rebuild_view_record(slide.exp.well(_OPENED).bundle_path, view,
                                           well_id=_OPENED) is None
    assert Path(view).read_bytes() == before, "the record was rewritten without its image"
    with pytest.raises(shared_capture.SharedCaptureError, match="Nothing was opened"):
        figure_board.read_full_panel(slide.exp.well(_OPENED).bundle_path, view, well_id=_OPENED)


# --------------------------------------------------------------------------------------------------
# REFUSAL: a missing or altered kept file opens nothing
# --------------------------------------------------------------------------------------------------

def _refused_open(slide, well, damage):
    """Open A1, ``damage()`` the kept capture (every well shares it), then open ``well``: return what
    was said, and assert nothing was loaded — A1 is still the open, active well."""
    tw = slide.tw
    _open(slide, "A1")
    assert slide.exp.active_well_id == "A1", "control: A1 opens"
    bf_before, path_before = tw._state["bf_img"], tw._state.get("session_path")
    damage()
    slide.warned.clear()
    _open(slide, well)
    assert slide.exp.active_well_id == "A1", f"{well} became the active well"
    assert tw._state["bf_img"] is bf_before, "an image was loaded"
    assert tw._state.get("session_path") == path_before, "a later Save would go to the refused well"
    assert slide.warned, "the operator was not told"
    return slide.warned[-1]


def _kept_bf(slide):
    with zipfile.ZipFile(slide.exp.well(_OPENED).bundle_path) as zf:
        ref = json.loads(zf.read("manifest.json"))["bright_field"]["shared"]
    return Path(slide.folder, *ref["path"].split("/")), ref


def test_a_missing_kept_file_refuses_the_open_naming_it_and_where_it_looked(slide):
    kept, ref = _kept_bf(slide)
    said = _refused_open(slide, _OPENED, lambda: kept.rename(kept.with_name(kept.name + ".moved")))
    assert ref["path"] in said and str(kept) in said, said
    assert "Nothing was opened" in said and "experiment folder" in said, said


def _tile_byte_offset(path, row, col):
    """The file offset of pixel (row, col)'s low byte in a tiled uint16 tiff."""
    with tifffile.TiffFile(str(path)) as tf:
        page = tf.pages[0]
        th, tw_ = page.tilelength, page.tilewidth
        per_row = -(-page.imagewidth // tw_)
        tile = (row // th) * per_row + (col // tw_)
        return page.dataoffsets[tile] + ((row % th) * tw_ + (col % tw_)) * 2


def _description_offset(path):
    with tifffile.TiffFile(str(path)) as tf:
        return tf.pages[0].tags["ImageDescription"].valueoffset + 2


@pytest.mark.parametrize("where", ["one pixel inside the well", "a header byte"])
def test_an_edited_kept_file_refuses_the_open(slide, where):
    """The fingerprint is SHA-256 over every byte, so both edits are refused. The pixel edit is the case
    a SAMPLED fingerprint would miss (a byte deep in the image data, far from the header it would read);
    the header edit changes no pixel at all. Neither is ever opened as if it were the slide."""
    kept, _ref = _kept_bf(slide)
    x, y, _w, _h = (int(v) for v in _box(*_WELLS[_OPENED]))
    offset = (_tile_byte_offset(kept, y + 50, x + 60) if where.startswith("one pixel")
              else _description_offset(kept))

    def _edit():
        with open(kept, "r+b") as fh:
            fh.seek(offset)
            b = fh.read(1)
            fh.seek(offset)
            fh.write(bytes([b[0] ^ 0x01]))
        if where.startswith("one pixel"):
            assert (tifffile.imread(kept)[y + 50, x + 60]
                    != tifffile.imread(slide.bf_path)[y + 50, x + 60]), "control: the edit hit that pixel"
        else:
            assert np.array_equal(tifffile.imread(kept), tifffile.imread(slide.bf_path)), (
                "control: the header edit changed no pixel")
    said = _refused_open(slide, _OPENED, _edit)
    assert "SHA-256" in said and "replaced or edited" in said and str(kept) in said, said


# --------------------------------------------------------------------------------------------------
# SAVE inside an opened well: back into the experiment it stays a reference; out of it, it embeds
# --------------------------------------------------------------------------------------------------

@pytest.fixture
def _sync_save(monkeypatch):
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "run_in_thread", lambda fn, done, name=None: done(fn()))


def test_file_save_inside_a_well_writes_the_reference_back_not_the_capture(slide, _sync_save):
    tw = slide.tw
    _open(slide, _OPENED)
    before = _snapshot(tw)
    bundle = slide.exp.well(_OPENED).bundle_path
    assert tw._state.get("session_path") == bundle, "control: File > Save goes to the well's bundle"
    from raman.app.gui_flows import log_text, text_added
    tw._state["mosaic_cells"][0].update(excluded=True, excl_reason="manual")   # an edit worth saving
    said = log_text(tw)
    tw._save_session()
    said = text_added(said, log_text(tw))
    assert "Saved session" in said and "ERROR" not in said, said
    with zipfile.ZipFile(bundle) as zf:
        names = zf.namelist()
        man = json.loads(zf.read("manifest.json"))
    assert not [n for n in names if n.startswith(("bright_field", "fluorescence"))], names
    assert man["schema_version"] == 5 and man["bright_field"]["shared"]["path"].startswith("captures/")
    assert man["fluorescence_channels"][0]["shared"]["path"].startswith("captures/")
    _open(slide, "A1")
    _open(slide, _OPENED)
    after = _snapshot(tw)
    assert np.array_equal(after.bf, before.bf) and np.array_equal(after.blue, before.blue)
    assert after.cells[1:] == before.cells[1:]
    assert tw._state["mosaic_cells"][0].get("excluded") is True, "the edit was not saved"


def test_save_as_out_of_the_experiment_embeds_the_images_so_the_copy_stands_alone(slide, _sync_save,
                                                                                  monkeypatch):
    from raman.app import dialogs
    tw = slide.tw
    _open(slide, _OPENED)
    before = _snapshot(tw)
    out = slide.tmp / "Desktop" / "B3 copy.zip"
    out.parent.mkdir()
    monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: str(out))
    tw._save_session(save_as=True)
    with zipfile.ZipFile(out) as zf:
        man = json.loads(zf.read("manifest.json"))
        assert zf.read(man["bright_field"]["stored_as"]) == Path(slide.bf_path).read_bytes()
        blue = man["fluorescence_channels"][0]
        assert zf.read(blue["stored_as"]) == Path(slide.blue_path).read_bytes()
    assert man["schema_version"] == 4 and "shared" not in man["bright_field"] and "shared" not in blue
    shutil.rmtree(slide.folder)                                # the experiment is gone entirely
    tw._load_session_path(str(out))
    after = _snapshot(tw)
    assert np.array_equal(after.bf, before.bf) and np.array_equal(after.blue, before.blue)
    assert after.cells == before.cells


# --------------------------------------------------------------------------------------------------
# Two wells read the same kept file: the image identity must still tell them apart
# --------------------------------------------------------------------------------------------------

def test_two_wells_of_one_kept_capture_are_different_images(slide):
    tw = slide.tw
    _open(slide, "A1")
    a1 = tw._image_identity()
    _open(slide, _OPENED)
    b3 = tw._image_identity()
    assert tw._state["bf_path"] and a1[0] == b3[0], "control: both wells read the one kept file"
    assert a1 != b3, "a scale remembered in A1 would be put back in B3"
