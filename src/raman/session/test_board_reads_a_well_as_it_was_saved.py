"""The saved-well reader behind the Figure Board and the view repair must hand back a well the way the
well itself holds it: its stain in the bright field's frame, every colour the operator placed, its own
window of a shared capture, and a refusal rather than a blank when a kept file has gone.

Four defects, each found while designing the Zoom Figure tab and each reproduced here first:

* the stain came back without the well's alignment offset, so the rings the board draws (which are in
  the bright field's frame) missed the nuclei they were measured on. Measured on the operator's real
  P4 A1, offset (68, 31): the median vector from a ring to its stain was (-59, -29) px, and (-1.5, 0.8)
  once the offset is applied;
* a colour on a wider canvas the operator confirmed was dropped, because the entry lost that flag;
* a kept colour file that was missing or altered read as "this well has no fluorescence";
* a crop well with no view record was cut at (0, 0) of its capture, not at its own origin.
"""
import hashlib
import io
import json
import os
import zipfile

import numpy as np
import pytest
import tifffile

from raman.imaging.fl_slots import shift_plane_to_bf
from raman.session import figure_board as fb
from raman.session import view_repair as vr
from raman.session.shared_capture import SharedCaptureError
from raman.session.well_view import read_view_record, write_view_record

#: Not square and not a round ratio, so a transposed axis or a swapped dx and dy cannot pass.
_HW = (120, 160)
_OFFSET = [17, -9]                       # [dx, dy]: dx and dy differ in size AND sign
_BF_SPOT_YX = (70, 90)                   # where the cell sits on the bright field


def _tiff(arr):
    buf = io.BytesIO()
    tifffile.imwrite(buf, arr)
    return buf.getvalue()


def _textured(hw, *, seed=1):
    """Different in every pixel, so a cut at the wrong place or a wrong shift cannot match by chance."""
    return np.random.default_rng(seed).integers(1, 60000, size=hw, dtype=np.uint16)


def _stain_for(hw=_HW, offset=_OFFSET, yx=_BF_SPOT_YX):
    """A stain file the way the instrument wrote it: one bright nucleus, sitting ``offset`` AWAY from
    its cell, which is why the operator recorded that offset. The fluorescence under bright field pixel
    (x, y) is file pixel (x - dx, y - dy) (``fl_slots.shift_plane_to_bf``)."""
    arr = np.zeros(hw, dtype=np.uint16)
    y, x = yx[0] - offset[1], yx[1] - offset[0]
    arr[y - 3:y + 4, x - 3:x + 4] = 5000
    return arr


def _colour(cid="0", *, slot="blue", stored_as="fluorescence_blue.tif", offset=None, shape=_HW, **extra):
    entry = {"cid": cid, "slot": slot, "filename": f"{slot}.tif", "stored_as": stored_as, "sha256": None,
             "rot": 0, "offset": list(offset if offset is not None else [0, 0]), "name": "Hoechst",
             "mode": "intensity", "collapse": "plane", "shape": list(shape), "readout_flatfield": None}
    entry.update(extra)
    return entry


def _write(path, manifest, members):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("mosaic_cells.csv", "id,x_px,y_px,area_px,outline,excluded,excl_reason,fl,fl_raw,provenance\n"
                                        '1,90.0,70.0,300,"[]",false,,"{""0"": 5000.0}","{""0"": 5000.0}",auto\n')
        for name, data in members.items():
            zf.writestr(name, data)
    return str(path)


def _v4_well(path, *, offset=_OFFSET, fl=None, hw=_HW, colour=None, **manifest_extra):
    """A schema 4 one colour well whose bright field is the file itself."""
    manifest = {"schema_version": 4, "bright_field": {"shape": list(hw)}, "fl_gate_channel": None,
                "fluorescence_channels": [colour if colour is not None else _colour(offset=offset, shape=hw)]}
    manifest.update(manifest_extra)
    return _write(path, manifest, {"bright_field.tif": _tiff(_textured(hw)),
                                   "fluorescence_blue.tif": _tiff(_stain_for(hw) if fl is None else fl)})


def _record(path, *, x=90.0, y=70.0, hw=_HW, origin=(0, 0), nan_table=False):
    """A view record holding one cell where the bright field has it, in the full frame."""
    state = {"bf_img": np.zeros(hw, np.float32),
             "mosaic_cells": [{"id": 1, "x": x, "y": y, "area_px": 300,
                               "fl": ({"0": float("nan")} if nan_table else {"0": 5000.0})}]}
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    write_view_record(state, str(path), well_id="A1", origin=origin)
    return str(path)


# --- 1. the stain is in the bright field's frame --------------------------------------------------

def test_the_stain_comes_back_moved_by_the_wells_alignment_offset(tmp_path):
    stain = _stain_for()
    bundle = _v4_well(tmp_path / "A1.zip", fl=stain)
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert np.array_equal(panel.fluorescence[0], shift_plane_to_bf(stain, _OFFSET))
    assert panel.fluorescence[0][_BF_SPOT_YX] == 5000, "the nucleus is not under its cell"


def test_a_ring_of_an_exported_panel_sits_on_its_stain(tmp_path):
    """The claim the operator reads off the figure, through the whole export: the panel's brightest
    place is under its one ring, within a pixel of the reduced panel."""
    from raman.session.experiment_store import VIEWS_DIR, WELLS_DIR
    _v4_well(tmp_path / WELLS_DIR / "A1.zip")
    _record(tmp_path / VIEWS_DIR / "A1.npz")
    plan = fb.plan_export(fb.layout_board(["A1"], rows=1, cols=1), dpi=60, panel_width_in=1.0,
                          panel_height_in=1.0, threshold=100.0)
    held = []
    report = fb.stream_export(plan, fb.bundle_panel_loader(str(tmp_path)), held.append)
    assert report.failed == []
    got = held[0]
    assert got.step == 2, "premise: the panel is reduced, so the ring and the stain both have to move"
    spot_y, spot_x = np.unravel_index(np.argmax(got.fluorescence), got.fluorescence.shape)
    assert abs(float(got.overlay.x[0]) - spot_x) <= 2 and abs(float(got.overlay.y[0]) - spot_y) <= 2, \
        (float(got.overlay.x[0]), float(got.overlay.y[0]), spot_x, spot_y)


def test_a_schema_3_well_is_moved_by_the_offset_on_its_one_block(tmp_path):
    """A schema 3 bundle keeps its offset on the ``fluorescence`` block, which is where the migration
    that opens the well reads it (``fl_slots.migrate_v3_fluorescence``)."""
    stain = _stain_for()
    manifest = {"bright_field": {"shape": list(_HW)},
                "fluorescence": {"stored_as": "fluorescence.tif", "channel_names": [""], "rot": 0,
                                 "offset": _OFFSET, "readout_flatfield": {}}}
    bundle = _write(tmp_path / "A1.zip", manifest, {"bright_field.tif": _tiff(_textured(_HW)),
                                                    "fluorescence.tif": _tiff(stain)})
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert np.array_equal(panel.fluorescence[0], shift_plane_to_bf(stain, _OFFSET))


def test_a_rebuilt_record_keeps_its_thumbnail_unshifted(tmp_path):
    """The offset is applied where a panel is read, NOT inside the plane reader the repair shares. A
    live save stores its thumbnail unshifted, and a repair has to land on the record a save would write
    or the same well would hold two different pictures depending on how its record was last written."""
    stain = _stain_for()
    bundle = _v4_well(tmp_path / "wells" / "A1.zip", fl=stain)
    view = _record(tmp_path / "views" / "A1.npz")
    assert vr.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert np.array_equal(rec["fl_image"][0], stain.astype(np.float32))


def test_a_bundles_offsets_are_read_from_its_manifest_alone(tmp_path):
    """What the on-screen board needs: its thumbnails come from the record, which holds no offset, so
    this runs per well and must cost a manifest and never a decode. No image member is even present."""
    bundle = _write(tmp_path / "A1.zip",
                    {"schema_version": 4,
                     "fluorescence_channels": [_colour(offset=_OFFSET),
                                               _colour("2", slot="red", stored_as=None, offset=[1, 2])]}, {})
    assert fb.bundle_fl_offsets(bundle) == {"0": _OFFSET, "2": [1, 2]}


def test_no_bundle_means_no_offsets_rather_than_an_error(tmp_path):
    assert fb.bundle_fl_offsets(None) == {}
    assert fb.bundle_fl_offsets(str(tmp_path / "gone.zip")) == {}


def test_a_junk_manifest_means_no_offsets_rather_than_losing_the_record(tmp_path):
    """The experiment tab reads the record and the offsets in one try, so a raise here would take away a
    record the board could still draw."""
    bundle = _write(tmp_path / "A1.zip",
                    {"schema_version": 4, "fluorescence_channels": [_colour(rot="not a rotation")]}, {})
    assert fb.bundle_fl_offsets(bundle) == {}


def test_a_thumbnail_moves_by_its_offset_at_the_scale_of_each_axis():
    """A 3553 by 3526 frame decimated by 5 stores 711 by 706, so the two axes do not share a factor."""
    record = {"bf": np.zeros((100, 110)), "full_shape": np.array([500, 561]), "fl_offsets": {"2": [51, -25]}}
    plane = np.zeros((100, 110), np.float32)
    plane[50, 40] = 1.0
    moved = fb.thumbnail_in_bf_frame(plane, record, "2")
    assert moved[45, 50] == 1.0              # 51 * 110 / 561 is 10 across, -25 * 100 / 500 is 5 up


def test_a_schema_3_thumbnail_moves_by_the_offset_of_its_one_channel():
    """Its colour reads "unrecorded" on the board, and its one channel's offset is filed under "0"."""
    from raman.session.well_compare import UNRECORDED_COLOUR
    record = {"bf": np.zeros((100, 100)), "full_shape": np.array([100, 100]), "fl_offsets": {"0": [3, 4]}}
    plane = np.zeros((100, 100), np.float32)
    plane[10, 10] = 1.0
    assert fb.thumbnail_in_bf_frame(plane, record, UNRECORDED_COLOUR)[14, 13] == 1.0


@pytest.mark.parametrize("record", [{}, {"fl_offsets": {}}, {"fl_offsets": {"1": [5, 5]}}],
                         ids=["no_offsets", "empty", "another_colour"])
def test_a_thumbnail_with_no_offset_of_its_own_stays_where_it_is(record):
    plane = np.zeros((10, 10), np.float32)
    assert fb.thumbnail_in_bf_frame(plane, record, "0") is plane


# --- 2. a colour on a confirmed wider canvas ------------------------------------------------------

_SHORT_HW = (116, 160)                   # 3.3% short, so it fits the bright field only as a canvas


def _confirmed_canvas_well(path, *, confirmed=True):
    extra = {"canvas_confirmed": True} if confirmed else {}
    colour = _colour(shape=_SHORT_HW, **extra)
    return _v4_well(path, fl=np.full(_SHORT_HW, 700, np.uint16), colour=colour)


def test_a_confirmed_canvas_reaches_the_figure_board(tmp_path):
    panel = fb.read_full_panel(_confirmed_canvas_well(tmp_path / "A1.zip"), well_id="A1")
    assert panel.fluorescence is not None, "the colour the operator placed was dropped"
    assert panel.fluorescence.shape == (1, *_HW)
    assert int(panel.fluorescence.max()) == 700


def test_a_confirmed_canvas_reaches_the_rebuilt_record(tmp_path):
    bundle = _confirmed_canvas_well(tmp_path / "wells" / "A1.zip")
    view = _record(tmp_path / "views" / "A1.npz")
    assert vr.rebuild_view_record(bundle, view, well_id="A1") == view
    assert "fl_image" in read_view_record(view), "the rebuilt record lost the colour"


def test_a_canvas_nobody_confirmed_is_still_refused(tmp_path):
    """The control. The flag is what lets the file in; without it the board must not place it."""
    panel = fb.read_full_panel(_confirmed_canvas_well(tmp_path / "A1.zip", confirmed=False), well_id="A1")
    assert panel.fluorescence is None


# --- 3. a kept colour that has gone is refused, not reported as no fluorescence ------------------

def _kept_colour_well(tmp_path, *, well="A1", collapse="plane"):
    """A schema 5 well whose colour is kept once in the experiment and whose bright field is its own
    member, so the bright field reads and only the colour can fail. Returns ``(bundle, kept path)``."""
    data = _tiff(_stain_for())
    exp = tmp_path / "E.rexp"
    rel = "captures/cap_x/fluorescence_blue.tif"
    kept = exp / "captures" / "cap_x" / "fluorescence_blue.tif"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(data)
    colour = _colour(stored_as=None, collapse=collapse,
                     shared={"path": rel, "sha256": hashlib.sha256(data).hexdigest(),
                             "size": len(data), "capture": "cap_x"})
    bundle = _write(exp / "wells" / f"{well}.zip",
                    {"schema_version": 5, "bright_field": {"shape": list(_HW)}, "fl_gate_channel": None,
                     "fluorescence_channels": [colour]},
                    {"bright_field.tif": _tiff(_textured(_HW))})
    return bundle, kept


def test_the_kept_colour_reads_when_it_is_there(tmp_path):
    """The control for the three below, so "it raised" is a fact about the file having gone."""
    bundle, _kept = _kept_colour_well(tmp_path)
    assert int(fb.read_full_panel(bundle, well_id="A1").fluorescence.max()) == 5000


@pytest.mark.parametrize("collapse", ["plane", "max"])
def test_a_missing_kept_colour_refuses_the_panel(tmp_path, collapse):
    """Both of a colour's read rules: each reaches the kept file through its own decoder."""
    bundle, kept = _kept_colour_well(tmp_path, collapse=collapse)
    kept.unlink()
    with pytest.raises(SharedCaptureError, match="Blue fluorescence"):
        fb.read_full_panel(bundle, well_id="A1")


def test_an_altered_kept_colour_refuses_the_panel(tmp_path):
    bundle, kept = _kept_colour_well(tmp_path)
    kept.write_bytes(kept.read_bytes() + b"x")
    with pytest.raises(SharedCaptureError, match="Blue fluorescence"):
        fb.read_full_panel(bundle, well_id="A1")


def test_an_export_names_the_well_whose_kept_colour_has_gone_and_draws_the_rest(tmp_path):
    bundle, kept = _kept_colour_well(tmp_path)
    kept.unlink()
    good = _v4_well(os.path.join(os.path.dirname(bundle), "A2.zip"))
    plan = fb.plan_export(fb.layout_board(["A1", "A2"], rows=1, cols=2), dpi=60, panel_width_in=1.0,
                          panel_height_in=1.0)
    held = []
    paths = {"A1": bundle, "A2": good}
    report = fb.stream_export(plan, lambda p: fb.read_full_panel(paths[p.well_id], well_id=p.well_id),
                              held.append)
    assert report.rendered == ["A2"]
    assert [w for w, _why in report.failed] == ["A1"]
    assert "Blue fluorescence" in report.failed[0][1]


def test_a_repair_leaves_the_record_alone_when_its_kept_colour_has_gone(tmp_path):
    """``rebuild_view_record``'s own rule for a kept file: the record is left exactly as it is and
    reported, never rebuilt as though the well had no stain."""
    bundle, kept = _kept_colour_well(tmp_path)
    exp = os.path.dirname(os.path.dirname(bundle))
    view = _record(os.path.join(exp, "views", "A1.npz"), nan_table=True)
    assert vr.record_needs_repair(view), "premise: a repair pass would pick this record up"
    kept.unlink()
    with open(view, "rb") as f:
        before = f.read()
    assert vr.rebuild_view_record(bundle, view, well_id="A1") is None
    with open(view, "rb") as f:
        assert f.read() == before, "the record was rewritten without its stain"
    assert vr.repair_experiment_views(exp) == {"repaired": [], "unrepairable": ["A1"]}


def test_an_embedded_colour_that_will_not_fit_is_still_only_left_out(tmp_path):
    """The other failure, unchanged and the reason the re-raise is narrow: a member that does not fit
    the bright field has no file gone and nothing altered, so the other colours are still worth having."""
    panel = fb.read_full_panel(_v4_well(tmp_path / "A1.zip", fl=np.zeros((40, 300), np.uint16)), well_id="A1")
    assert panel.fluorescence is None


# --- 4. a crop well's own window ------------------------------------------------------------------

_CAPTURE_HW = (150, 200)
_CROP_HW = (60, 80)
_CROP_ORIGIN = [37.0, 23.0]


def _crop_well(path, *, origin=_CROP_ORIGIN):
    capture_bf = _textured(_CAPTURE_HW, seed=2)
    capture_fl = _textured(_CAPTURE_HW, seed=3)
    bundle = _write(path,
                    {"schema_version": 4, "bright_field": {"shape": list(_CROP_HW)}, "fl_gate_channel": None,
                     "crop_origin": origin,
                     "fluorescence_channels": [_colour(shape=_CAPTURE_HW)]},
                    {"bright_field.tif": _tiff(capture_bf), "fluorescence_blue.tif": _tiff(capture_fl)})
    return bundle, capture_bf, capture_fl


def test_a_crop_well_with_no_record_is_cut_at_its_own_origin(tmp_path):
    bundle, bf, fl = _crop_well(tmp_path / "A1.zip")
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert np.array_equal(panel.bright_field, bf[23:83, 37:117]), "the wrong part of the capture"
    assert np.array_equal(panel.fluorescence[0], fl[23:83, 37:117]), "the wrong part of the capture"


def test_a_view_path_with_no_file_behind_it_is_a_well_with_no_record(tmp_path):
    """What the export actually passes: it always names ``views/<well>.npz``, whether or not it exists."""
    bundle, bf, _fl = _crop_well(tmp_path / "A1.zip")
    panel = fb.read_full_panel(bundle, str(tmp_path / "A1.npz"), well_id="A1")
    assert np.array_equal(panel.bright_field, bf[23:83, 37:117])


def test_a_fractional_crop_origin_is_floored_as_the_well_was_cut(tmp_path):
    """``capture_split`` cut the well at ``int(origin)``, and ``session_io._bundle_bf_window`` floors for
    that reason: a dragged coverslip box has a fractional origin."""
    bundle, bf, _fl = _crop_well(tmp_path / "A1.zip", origin=[37.9, 23.5])
    panel = fb.read_full_panel(bundle, well_id="A1")
    assert np.array_equal(panel.bright_field, bf[23:83, 37:117])


def test_the_manifest_origin_outranks_a_record_with_another(tmp_path):
    """The manifest is what opening the well reads, and it sits in the same file as the capture being
    cut. A record's origin can be a default of (0, 0); the board must show the well the app would open."""
    bundle, bf, _fl = _crop_well(tmp_path / "A1.zip")
    view = _record(tmp_path / "A1.npz", hw=_CROP_HW, origin=(0, 0))
    panel = fb.read_full_panel(bundle, view, well_id="A1")
    assert np.array_equal(panel.bright_field, bf[23:83, 37:117])


def test_a_record_still_supplies_the_origin_when_the_manifest_has_none(tmp_path):
    """A bundle written before ``crop_origin`` existed: the record is the only place that knows."""
    capture_bf = _textured(_CAPTURE_HW, seed=2)
    bundle = _write(tmp_path / "A1.zip",
                    {"schema_version": 4, "bright_field": {"shape": list(_CROP_HW)}, "fl_gate_channel": None,
                     "fluorescence_channels": []},
                    {"bright_field.tif": _tiff(capture_bf)})
    view = _record(tmp_path / "A1.npz", hw=_CROP_HW, origin=(37, 23))
    panel = fb.read_full_panel(bundle, view, well_id="A1")
    assert np.array_equal(panel.bright_field, capture_bf[23:83, 37:117])


def test_a_one_file_well_is_still_read_whole(tmp_path):
    """The other control: nothing is cut when the bundled image already is the well."""
    bundle = _v4_well(tmp_path / "A1.zip", offset=[0, 0])
    assert fb.read_full_panel(bundle, well_id="A1").bright_field.shape == _HW
