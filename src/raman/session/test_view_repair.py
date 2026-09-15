"""Rebuilding a per-well view record from the saved bundle, without opening the well.

Every record written before 2026-07-27 stores NaN for fluorescence: a cell's readout is a per-channel
dict and the writer flattened it with ``float()``, which raises and was swallowed. Records regenerate
on save, but that means opening and saving every well by hand — 24 of them on a full plate, each a
~50 MB bundle and a Cellpose-segmented image. The bundle already holds everything a record needs, so
the repair reads it directly.
"""
import io
import json
import os
import zipfile

import numpy as np
import pytest
import tifffile

from raman.session import view_repair
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record


def _encode(array, member):
    """Encode one image the way a session would have stored the operator's original file: as a tiff
    for a ``.tif``/``.tiff`` member, and through imageio for anything else (a ``.png`` bright field is
    the session's DEFAULT — see ``targeting_session``'s ``bf_ext`` fallback)."""
    if member.lower().endswith((".tif", ".tiff")):
        buf = io.BytesIO()
        tifffile.imwrite(buf, array)
        return buf.getvalue()
    import imageio.v3 as iio
    return iio.imwrite("<bytes>", array, extension=os.path.splitext(member)[1])


def _bundle(path, cells, shape=(40, 40), *, with_fl=True, flatfield=None, fl_image=None, rot=0,
            well_shape=None, with_bf_shape=True, bf_image=None,
            bf_member="bright_field.tif", fl_member="fluorescence.tif", stored_as=False):
    """A minimal well bundle carrying the members the repair reads.

    ``fl_image`` overrides the array written as the fluorescence member — a real bundle stores the
    operator's ORIGINAL tiff, which is channels-LAST and un-collapsed, not the array the app worked
    from. ``bf_image`` does the same for the bright field.

    ``bf_member`` / ``fl_member`` are the member NAMES. A session stores each image under the
    operator's own extension (``"bright_field" + ext``, ``"fluorescence" + ext``), so these are not
    fixed; ``stored_as`` additionally records them in the manifest the way a real save does, which is
    the name the live loader reads.

    ``shape`` is the shape of the BUNDLED images; ``well_shape`` is what the manifest says the well's
    own bright field was. They differ for a well cropped out of a shared multi-well capture: the
    session re-embeds the capture's file while ``manifest["bright_field"]["shape"]`` is taken from the
    cropped ``bf_img``. Defaulting ``well_shape`` to ``shape`` gives the ordinary one-file well.
    """
    header = ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
              "fl", "fl_raw", "provenance"]
    lines = [",".join(header)]
    for c in cells:
        lines.append(",".join([
            str(c["id"]), str(c["x"]), str(c["y"]), str(c["area_px"]), '"[]"',
            "true" if c.get("excluded") else "false", "",
            '"' + json.dumps(c["fl"]).replace('"', '""') + '"',
            '"' + json.dumps(c["fl"]).replace('"', '""') + '"', "auto"]))
    manifest = {"fluorescence": {"channel_names": [""], "rot": rot,
                                 "readout_flatfield": flatfield or {}}}
    if with_bf_shape:
        manifest["bright_field"] = {"shape": list(well_shape or shape)}
    if stored_as:
        manifest.setdefault("bright_field", {})["stored_as"] = bf_member
        manifest["fluorescence"]["stored_as"] = fl_member
    bf = (np.arange(shape[0] * shape[1], dtype=np.uint16).reshape(shape) if bf_image is None
          else bf_image)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mosaic_cells.csv", "\n".join(lines))
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(bf_member, _encode(bf, bf_member))
        if with_fl:
            zf.writestr(fl_member, _encode(bf if fl_image is None else fl_image, fl_member))
    return str(path)


def _cells(n=5):
    return [{"id": i, "x": float(i), "y": 2.0, "area_px": 300, "fl": {"0": 100.0 * i}}
            for i in range(1, n + 1)]


# --- reading the bundle ---------------------------------------------------------------------------

def test_bundle_cells_parses_the_per_channel_dict(tmp_path):
    """The exact on-disk shape: fl is JSON in a CSV cell, keyed by channel."""
    p = _bundle(tmp_path / "A5.zip", _cells(3))
    got = view_repair.bundle_cells(p)
    assert [c["id"] for c in got] == [1, 2, 3]
    assert got[1]["fl"] == {"0": 200.0}
    assert got[1]["fl_raw"] == {"0": 200.0}


def test_bundle_cells_carries_the_exclusion_flag(tmp_path):
    """Excluded cells are dropped from every statistic in the app; a repair that lost the flag would
    silently put them back."""
    cells = _cells(3)
    cells[1]["excluded"] = True
    p = _bundle(tmp_path / "A5.zip", cells)
    got = view_repair.bundle_cells(p)
    assert [bool(c["excluded"]) for c in got] == [False, True, False]


# --- deciding what needs repair -------------------------------------------------------------------

def test_a_record_with_cells_but_no_fluorescence_needs_repair(tmp_path):
    state = {"bf_img": np.zeros((20, 20), np.uint16),
             "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is True


def test_a_record_that_already_has_fluorescence_is_left_alone(tmp_path):
    state = {"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(3)}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is False


def test_a_record_with_no_cells_does_not_need_repair(tmp_path):
    """An unsegmented well has nothing to measure; rebuilding it would be work for no change."""
    state = {"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": []}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is False


def test_a_missing_or_unreadable_record_does_not_need_repair(tmp_path):
    assert view_repair.record_needs_repair(str(tmp_path / "nope.npz")) is False
    junk = tmp_path / "junk.npz"
    junk.write_bytes(b"not an npz")
    assert view_repair.record_needs_repair(str(junk)) is False


# --- the rebuild ----------------------------------------------------------------------------------

def test_rebuilding_restores_the_fluorescence(tmp_path):
    """THE repair. A record that reported nothing must come back reporting the real readouts."""
    from raman.session.well_compare import well_summary
    bundle = _bundle(tmp_path / "A5.zip", _cells(5))
    view = str(tmp_path / "A5.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A5") == view
    summary = well_summary(read_view_record(view))
    assert summary["fl_n"] == 5
    assert summary["fl_median"] == pytest.approx(300.0)
    assert summary["well_id"] == "A5"


def test_the_rebuild_records_the_flatfield_scope_from_the_manifest(tmp_path):
    """Whether an illumination correction was applied, and over which frame, is what decides if two
    wells can be compared at all — so it must survive the repair rather than come back blank."""
    bundle = _bundle(tmp_path / "A5.zip", _cells(3),
                     flatfield={"0": {"applied": True, "method": "poly", "scope": "capture"}})
    view = str(tmp_path / "A5.npz")
    view_repair.rebuild_view_record(bundle, view, well_id="A5")
    assert str(read_view_record(view)["flatfield_scope"]) == "capture"


def test_the_rebuild_carries_the_capture_id_it_is_given(tmp_path):
    bundle = _bundle(tmp_path / "A5.zip", _cells(3))
    view = str(tmp_path / "A5.npz")
    view_repair.rebuild_view_record(bundle, view, well_id="A5", capture_id="cap-1")
    assert str(read_view_record(view)["capture_id"]) == "cap-1"


def test_a_bundle_with_no_bright_field_rebuilds_nothing(tmp_path):
    """write_view_record refuses a well with no image, because an empty record reads as a real but
    blank well. The repair must not paper over that."""
    p = tmp_path / "empty.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("manifest.json", "{}")
    assert view_repair.rebuild_view_record(str(p), str(tmp_path / "x.npz"), well_id="A1") is None


# --- the malformed fluorescence thumbnail ----------------------------------------------------------
#
# Found 2026-07-28. `well_view._downsample` assumed a 2-D image; the fluorescence it is handed is a
# channels-first STACK. Striding it with 2-D logic decimated the CHANNEL and HEIGHT axes and left
# WIDTH whole — the operator's A1 record on disk holds bf=(694, 723) beside fl_image=(1, 694, 3612).
# The comparison panel drew the caption and no image, so it read as missing data rather than as a
# broken array. Every record written before that date carries one.

_LEGACY_SHAPE = (1600, 800)          # non-square and big enough that the decimation step is > 1


def _record_with_a_legacy_fl_image(path, cells, shape=_LEGACY_SHAPE, well_id="A1"):
    """A record exactly as the pre-2026-07-28 writer produced one: everything current except that
    ``fl_image`` is the stack strided with 2-D logic."""
    fl = np.zeros((1,) + shape, dtype=np.uint16)
    write_view_record({"bf_img": np.zeros(shape, np.uint16), "fl": fl_state_from_planes({"0": fl[0]}),
                       "mosaic_cells": cells}, str(path), well_id=well_id)
    rec = read_view_record(str(path))
    step = int(np.ceil(max(shape) / 768.0))
    rec["fl_image"] = np.ascontiguousarray(fl[::step, ::step]).astype(np.float32)   # THE OLD BUG
    np.savez_compressed(str(path), **rec)
    return str(path)


def test_a_malformed_fluorescence_thumbnail_needs_repair(tmp_path):
    """The record is readable and its per-cell table is fine — only the image geometry is wrong — so
    nothing else in the pipeline notices."""
    p = _record_with_a_legacy_fl_image(tmp_path / "A1.npz", _cells(3))
    rec = read_view_record(p)
    assert rec["fl_image"].shape[1:] != rec["bf"].shape, "the fixture is not actually malformed"
    assert view_repair.record_needs_repair(p) is True


def test_a_well_formed_thumbnail_is_left_alone(tmp_path):
    """The control: an image that satisfies the contract must not be dragged through a rebuild."""
    write_view_record({"bf_img": np.zeros(_LEGACY_SHAPE, np.uint16),
                       "fl": fl_state_from_planes({"0": np.zeros(_LEGACY_SHAPE, np.uint16)}),
                       "mosaic_cells": _cells(3)}, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(str(tmp_path / "A1.npz")) is False


def test_rebuilding_fixes_a_malformed_fluorescence_thumbnail(tmp_path):
    p = _record_with_a_legacy_fl_image(tmp_path / "A1.npz", _cells(3))
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=_LEGACY_SHAPE)
    assert view_repair.rebuild_view_record(bundle, p, well_id="A1") == p
    rec = read_view_record(p)
    assert rec["fl_image"].ndim == 3
    assert rec["fl_image"].shape[1:] == rec["bf"].shape
    assert view_repair.record_needs_repair(p) is False


def _truncate_the_fl_image_body(view_path):
    """Rewrite the record with ``fl_image``'s BODY cut away and its header intact.

    Its shape is then still readable while the array itself is not — so a check that survives this
    provably never decompressed the image.
    """
    from numpy.lib import format as npy_format
    with zipfile.ZipFile(view_path) as zf:
        members = {name: zf.read(name) for name in zf.namelist()}
    raw = members["fl_image.npy"]
    buf = io.BytesIO(raw)
    assert npy_format.read_magic(buf) == (1, 0)
    npy_format.read_array_header_1_0(buf)
    members["fl_image.npy"] = raw[:buf.tell()] + b"\x00" * 8
    with zipfile.ZipFile(view_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def test_the_malformed_check_never_decompresses_the_image(tmp_path):
    """This runs over every well of a plate every time one is opened. A record is ~4.5 MB, nearly all
    of it the two thumbnails; reading them to compare two shapes would cost more than the repair."""
    p = _record_with_a_legacy_fl_image(tmp_path / "A1.npz", _cells(3))
    _truncate_the_fl_image_body(p)
    with pytest.raises(Exception):
        np.load(p)["fl_image"]                      # the body really is unreadable now
    assert view_repair.record_needs_repair(p) is True


def test_the_rebuild_reads_the_operator_s_channels_last_tiff_the_way_the_app_does(tmp_path):
    """A bundle stores the ORIGINAL fluorescence tiff, not the array the app worked from: for the
    operator's plate that is (H, W, 3) uint16 — channels LAST, three un-collapsed planes. The live
    save records the collapsed channels-first stack, and the per-cell readouts in the very same
    bundle were measured on that collapsed image, so a repaired record has to agree with it."""
    h, w = 100, 60
    planes = np.zeros((h, w, 3), dtype=np.uint16)
    planes[:, :, 0] = 5
    planes[:, :, 1] = 11                            # the signal plane; a max projection selects it
    planes[:, :, 2] = 3
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(h, w), fl_image=planes)
    view = str(tmp_path / "A1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    got = read_view_record(view)["fl_image"]
    assert got.shape == (1, h, w), "the channel axis was not normalised to the front"
    assert float(got.min()) == 11.0 and float(got.max()) == 11.0, "the planes were not collapsed"


def test_the_rebuild_applies_the_rotation_the_operator_recorded(tmp_path):
    """The bundled tiff is the file as it came off the microscope; the app's stack is that file turned
    by ``manifest["fluorescence"]["rot"]``, and the per-cell readouts were sampled from the turned
    one. A repair that skipped the turn would put the fluorescence at 90 degrees to the cells."""
    h, w = 100, 60
    before_rotation = np.zeros((w, h), dtype=np.uint16)   # the FL is stored the OTHER way round
    before_rotation[5, :] = 999                           # one marked row, so the turn is visible
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(h, w),
                     fl_image=before_rotation, rot=1)
    view = str(tmp_path / "A1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    got = read_view_record(view)["fl_image"]
    assert got.shape == (1, h, w), "the record does not share the bright field's frame"
    # np.rot90 CCW sends row 5 to column 5; an un-rotated repair would have kept it a row.
    assert (got[0][:, 5] == 999).all(), "the marked row did not become a column"
    assert (got[0][5, :] == 999).sum() == 1, "the marker is still lying along a row"


def test_a_bundled_fluorescence_that_does_not_fit_is_dropped_not_stored(tmp_path):
    """A thumbnail of the wrong field of view would be drawn over the wrong cells; no thumbnail is at
    least true.

    This is the LAST resort, and only when there is nothing to lose: the shared-capture case it used
    to describe is now cut to the well's own window instead (see the crop tests below), and a record
    that already HOLDS a thumbnail keeps it (see the carry-forward tests below). Here the record does
    not exist yet, so writing it without a picture takes nothing away.
    """
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(40, 40),
                     fl_image=np.zeros((80, 90), dtype=np.uint16))
    view = str(tmp_path / "A1.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert "fl_image" not in rec
    assert rec["fl"].size == 3, "the per-cell table must still be repaired"


# --- what a repair must NOT lose -------------------------------------------------------------------
#
# Found 2026-07-28 by adversarial review. Widening `record_needs_repair` to flag every malformed
# thumbnail sent HEALTHY records through the rebuild for the first time — and the rebuild reconstructs
# a record from the BUNDLE only. A bundle is one well's own data: it does not know which shared
# capture the well was cut from, where in that capture it sat, the session's pixel size, or the label
# image the content signature is hashed over. Every one of those came back blank.

def _saved_record(path, *, well_id="A1", capture_id="cap_001", origin=(1380, 80),
                  um_per_px=0.65, shape=(60, 40), cells=None, with_fl=True):
    """A record exactly as ``_write_active_view`` writes one for a well cut from a shared capture."""
    state = {"bf_img": np.zeros(shape, np.uint16),
             "mosaic_cells": cells if cells is not None else _cells(3),
             "labels": np.ones(shape, np.int32),
             "um_per_px": um_per_px}
    if with_fl:
        state["fl"] = fl_state_from_planes({"0": np.zeros(shape, np.uint16)})
    write_view_record(state, str(path), well_id=well_id, capture_id=capture_id, origin=origin)
    return str(path)


def test_a_repair_carries_the_shared_capture_and_the_scale_forward(tmp_path):
    """THE blocker. ``capture_id`` is the recorded basis for saying two wells share an exposure and a
    gain; blanking it turns "cut from one capture" into "imaged separately" with nothing about the
    data having changed. The bundle cannot supply it, so the repair must read it off the record it is
    overwriting — along with the origin and the pixel size, which a bundle does not carry either.

    Distinct probe values throughout (capture id, both origin components, the pixel size) so no two
    fields can swap places unnoticed.
    """
    view = _saved_record(tmp_path / "A1.npz", capture_id="cap_001", origin=(1380, 80),
                         um_per_px=0.65)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40))
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert str(rec["capture_id"]) == "cap_001"
    assert list(rec["origin"]) == [1380, 80]
    assert float(rec["um_per_px"]) == pytest.approx(0.65)


def test_the_comparability_verdict_survives_a_repair_pass(tmp_path):
    """End to end, on the claim the operator actually reads: two wells cut from one capture must still
    be reported as comparable AFTER the whole plate has been through a repair."""
    from raman.session.well_compare import fl_comparability
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    for wid, origin in (("A1", (1380, 80)), ("A3", (2760, 80))):
        _saved_record(exp / "views" / f"{wid}.npz", well_id=wid, capture_id="cap_001",
                      origin=origin, cells=[{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10,
                                             "fl": None}])
        _bundle(exp / "wells" / f"{wid}.zip", _cells(3), shape=(60, 40))
    before = fl_comparability([read_view_record(str(exp / "views" / f"{w}.npz"))
                               for w in ("A1", "A3")])
    assert before["comparable"] is True, before

    assert view_repair.repair_experiment_views(str(exp))["repaired"] == ["A1", "A3"]
    after = fl_comparability([read_view_record(str(exp / "views" / f"{w}.npz"))
                              for w in ("A1", "A3")])
    assert after["comparable"] is True, after["reason"]
    assert "cap_001" in after["reason"]


def test_a_repair_does_not_move_the_content_signature(tmp_path):
    """The signature means "recompute, never display" when it does not match. A repair rewrites a
    record's ENCODING, not the well — and it rebuilds from a bundle that has no label image, so
    recomputing would move the token although the segmentation and the cells are identical."""
    view = _saved_record(tmp_path / "A1.npz")
    before = str(read_view_record(view)["signature"])
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40))
    view_repair.rebuild_view_record(bundle, view, well_id="A1")
    assert str(read_view_record(view)["signature"]) == before


def test_an_explicit_capture_id_still_wins_over_the_recorded_one(tmp_path):
    """Carry-forward is the DEFAULT, not a lock: a caller holding the experiment index may know the
    well moved to a different capture. Probed with a value distinct from the recorded one."""
    view = _saved_record(tmp_path / "A1.npz", capture_id="cap_001")
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40))
    view_repair.rebuild_view_record(bundle, view, well_id="A1", capture_id="cap_999")
    assert str(read_view_record(view)["capture_id"]) == "cap_999"


def test_a_well_absent_from_the_capture_map_keeps_its_own_capture(tmp_path):
    """"Not in the map" is "the caller did not say", not "no capture" — the app's only caller passes
    no map at all."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    _saved_record(exp / "views" / "A1.npz", capture_id="cap_001",
                  cells=[{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}])
    _bundle(exp / "wells" / "A1.zip", _cells(3), shape=(60, 40))
    view_repair.repair_experiment_views(str(exp), capture_ids={"B2": "other"})
    assert str(read_view_record(str(exp / "views" / "A1.npz"))["capture_id"]) == "cap_001"


# --- the crop well ---------------------------------------------------------------------------------

def _capture_bundle(tmp_path, name, *, parent, well, x, y, bf_fill, fl_fill, with_bf_shape=True):
    """A crop well's bundle: BOTH images are the whole capture, with this well's region filled in with
    a distinct value so a wrong window (or none) is visible in the numbers."""
    capture = np.zeros(parent, dtype=np.uint16)
    capture[y:y + well[0], x:x + well[1]] = bf_fill
    fl_capture = np.zeros(parent, dtype=np.uint16)
    fl_capture[y:y + well[0], x:x + well[1]] = fl_fill
    path = _bundle(tmp_path / name, _cells(3), shape=parent, well_shape=well,
                   fl_image=fl_capture, with_bf_shape=with_bf_shape)
    with zipfile.ZipFile(path) as zf:
        members = {n: zf.read(n) for n in zf.namelist()}
    buf = io.BytesIO()
    tifffile.imwrite(buf, capture)
    members["bright_field.tif"] = buf.getvalue()
    with zipfile.ZipFile(path, "w") as zf:
        for member, data in members.items():
            zf.writestr(member, data)
    return path


def test_a_crop_well_is_cut_out_of_the_bundled_capture(tmp_path):
    """A well cropped from a shared capture re-embeds the WHOLE capture in both channels. Taking the
    bundled images at face value records a picture of the entire plate as one well's thumbnail — and
    a fluorescence stack that fits the capture, so nothing downstream notices.

    The bright field here is a distinct constant per region, so a repair that cut the wrong window
    (or none) lands on different numbers rather than on an equal-valued coincidence.
    """
    parent, well, x, y = (60, 80), (20, 30), 40, 30
    bundle = _capture_bundle(tmp_path, "A1.zip", parent=parent, well=well, x=x, y=y,
                             bf_fill=7, fl_fill=900)
    view = _saved_record(tmp_path / "A1.npz", origin=(x, y), shape=well)
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert tuple(rec["full_shape"]) == well, "the record claims the capture's size, not the well's"
    assert rec["bf"].shape == well
    assert float(rec["bf"].min()) == 7.0, "the window cut was not this well's"
    assert rec["fl_image"].shape == (1,) + well
    assert float(rec["fl_image"].min()) == 900.0


def test_a_crop_well_repairs_when_the_manifest_predates_the_bright_field_shape(tmp_path):
    """The record's own ``full_shape`` is the well's size from the other side, so a bundle whose
    manifest has no bright-field block still cuts the right window instead of silently recording the
    whole capture."""
    parent, well, x, y = (60, 80), (20, 30), 40, 30
    bundle = _capture_bundle(tmp_path, "A1.zip", parent=parent, well=well, x=x, y=y,
                             bf_fill=7, fl_fill=900, with_bf_shape=False)
    view = _saved_record(tmp_path / "A1.npz", origin=(x, y), shape=well)
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert rec["bf"].shape == well and float(rec["bf"].min()) == 7.0


# --- the table and the picture are two repairs, not one --------------------------------------------
#
# Found 2026-07-28 by whole-diff review, and MEASURED before this was written: the "never leave a
# record poorer" abort made `rebuild_view_record` return None whenever the record already held an
# `fl_image` and the bundle could not produce one — so a record carrying the ORIGINAL all-NaN per-cell
# bug PLUS a thumbnail, whose bundle has no fluorescence member, reported `record_needs_repair() ==
# True` and was then never repaired, three consecutive `repair_experiment_views` passes running. That
# per-cell NaN bug is the reason this module exists; the abort stranded exactly its own cases. The two
# repairs are now independent.

_NAN_CELL = [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]


def test_a_record_whose_picture_cannot_be_redrawn_still_gets_its_table_repaired(tmp_path):
    """THE regression. The bundle has NO fluorescence member at all, so no thumbnail can be built —
    and the per-cell table must be repaired anyway, because the numbers are the data.

    Distinct per-cell values (100/200/300) so a repair that wrote the right *count* of wrong numbers
    is not mistaken for a repair.
    """
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL)
    picture_before = read_view_record(view)["fl_image"]
    assert view_repair.record_needs_repair(view) is True, "the fixture is not actually broken"
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), with_fl=False)

    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert list(rec["fl"]) == [100.0, 200.0, 300.0], "the per-cell table was not repaired"
    assert np.array_equal(rec["fl_image"], picture_before), "the existing picture was not carried on"


def test_the_carried_forward_picture_is_the_records_own_not_the_bright_field(tmp_path):
    """The carry-forward must read the record's OWN ``fl_image``. Probed with a fluorescence thumbnail
    that is a different constant from the bright field, so a rebuild that carried the wrong array
    forward (or re-derived one from the bright field) lands on different numbers."""
    state = {"bf_img": np.full((60, 40), 3, np.uint16),
             "fl": fl_state_from_planes({"0": np.full((60, 40), 77, np.uint16)}),
             "mosaic_cells": _NAN_CELL}
    view = str(tmp_path / "A1.npz")
    write_view_record(state, view, well_id="A1")
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), with_fl=False)

    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    got = read_view_record(view)["fl_image"]
    assert got.shape == (1, 60, 40)
    assert float(got.min()) == 77.0 and float(got.max()) == 77.0


def test_repairing_a_record_whose_picture_cannot_be_redrawn_is_idempotent(tmp_path):
    """Two passes must land on the same record, and the second must not undo the first."""
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), with_fl=False)
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    first = read_view_record(view)
    assert view_repair.record_needs_repair(view) is False, "a healthy picture came back flagged"

    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    second = read_view_record(view)
    assert set(first) == set(second)
    for key in first:
        assert np.array_equal(first[key], second[key]), f"{key} moved on the second pass"


# --- ...but only onto the SAME field of view -------------------------------------------------------
#
# Found 2026-07-28 by whole-diff review of the carry-forward above, and reproduced before this was
# written. The carry is the only path in the codebase that builds a record out of TWO reads — a bright
# field freshly derived from the bundle, and the record's own `fl_image` — so it is the only path
# where the two thumbnails can be pictures of different things. `_fl_image_is_malformed` cannot catch
# it: both thumbnails are decimated to fit 768 px, so a 1536² capture and a 768² well cut out of that
# capture decimate to the SAME 768² thumbnail. Measured: the repaired record reported
# `record_needs_repair() is False` and `_fl_image_is_malformed() is False`, so the comparison panel
# drew the whole capture's fluorescence under one well's name.

def _warnings_from(fn):
    """Run ``fn`` and return the WARNING messages the repair emitted.

    A handler on the logger itself, NOT ``caplog``: the app configures ``propagate = False`` on the
    "raman" logger, so caplog captures nothing here and any "it warned" assertion written against it
    passes vacuously.
    """
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("raman.view_repair")
    sink = _Sink(level=logging.WARNING)
    logger.addHandler(sink)
    try:
        fn()
    finally:
        logger.removeHandler(sink)
    return " ".join(records)


def _record_of_the_whole_capture(path, parent, origin, *, fl_fill):
    """A record written when the WHOLE shared capture was the well's bright field: ``full_shape`` is
    the capture's, and its fluorescence thumbnail is the capture's too. This is what a well saved
    before the crop was applied leaves on disk."""
    write_view_record({"bf_img": np.full(parent, 3, np.uint16),
                       "fl": fl_state_from_planes({"0": np.full(parent, fl_fill, np.uint16)}),
                       "mosaic_cells": _NAN_CELL},
                      str(path), well_id="A1", capture_id="cap_001", origin=origin)
    return str(path)


def _capture_bundle_without_fluorescence(path, parent, well, *, bf_fill):
    """A crop well's bundle that can no longer redraw a thumbnail: the bright field is the WHOLE
    capture, the manifest records the WELL's own shape, and there is no fluorescence member."""
    return _bundle(path, _cells(3), shape=parent, well_shape=well, with_fl=False,
                   bf_image=np.full(parent, bf_fill, np.uint16))


def test_a_picture_of_a_different_field_of_view_is_dropped_not_carried(tmp_path):
    """THE regression. The record's picture is the whole 1536² capture; the rebuild derives the 768²
    well cut out of it. The two decimate to the same 768² thumbnail, so the shape contract cannot tell
    them apart — the frame check must.

    DISTINCT fill values (bright field 9, fluorescence 77) so a carried picture is identifiable by its
    numbers and cannot be mistaken for a re-derived one.
    """
    parent, well, origin = (1536, 1536), (768, 768), (400, 300)
    view = _record_of_the_whole_capture(tmp_path / "A1.npz", parent, origin, fl_fill=77)
    before = read_view_record(view)
    assert tuple(before["full_shape"]) == parent and before["fl_image"].shape == (1,) + well, (
        "the fixture must already decimate the capture to the well's thumbnail size")
    bundle = _capture_bundle_without_fluorescence(tmp_path / "A1.zip", parent, well, bf_fill=9)

    said = _warnings_from(
        lambda: view_repair.rebuild_view_record(bundle, view, well_id="A1", origin=origin))
    rec = read_view_record(view)
    assert rec["bf"].shape == well and float(rec["bf"].min()) == 9.0, "the crop was not cut"
    assert "fl_image" not in rec, (
        "the whole capture's fluorescence was carried onto one well's bright field")
    assert list(rec["fl"]) == [100.0, 200.0, 300.0], "the per-cell table was not repaired"
    assert "field of view" in said and "A1" in said, said


def test_the_frame_check_is_not_a_thumbnail_shape_check(tmp_path):
    """The control that makes the test above mean something: the record the repair just wrote passes
    BOTH shape tests. If the carry were gated on shape it would have gone through."""
    parent, well, origin = (1536, 1536), (768, 768), (400, 300)
    view = _record_of_the_whole_capture(tmp_path / "A1.npz", parent, origin, fl_fill=77)
    carried = read_view_record(view)["fl_image"]
    bundle = _capture_bundle_without_fluorescence(tmp_path / "A1.zip", parent, well, bf_fill=9)
    view_repair.rebuild_view_record(bundle, view, well_id="A1", origin=origin)

    # Put the dropped picture back by hand and ask both shape-based checks about it.
    payload = dict(read_view_record(view))
    payload["fl_image"] = carried
    np.savez_compressed(view, **payload)
    assert read_view_record(view)["fl_image"].shape[1:] == read_view_record(view)["bf"].shape
    assert view_repair._fl_image_is_malformed(view) is False, (
        "the shape contract already rejects it — then this defect could not have happened")
    assert view_repair.record_needs_repair(view) is False


def test_a_window_slid_along_the_capture_is_also_refused(tmp_path):
    """Same size, different place. A shape-only frame check would accept this: the record describes a
    768² window at (400, 300) and the rebuild cuts a 768² window at (0, 0) — same pixels count, other
    cells."""
    parent, well = (1536, 1536), (768, 768)
    write_view_record({"bf_img": np.full(well, 3, np.uint16),
                       "fl": fl_state_from_planes({"0": np.full(well, 77, np.uint16)}),
                       "mosaic_cells": _NAN_CELL},
                      str(tmp_path / "A1.npz"), well_id="A1", origin=(400, 300))
    view = str(tmp_path / "A1.npz")
    bundle = _capture_bundle_without_fluorescence(tmp_path / "A1.zip", parent, well, bf_fill=9)

    view_repair.rebuild_view_record(bundle, view, well_id="A1", origin=(0, 0))
    rec = read_view_record(view)
    assert tuple(rec["full_shape"]) == well and tuple(rec["origin"]) == (0, 0)
    assert "fl_image" not in rec, "a window slid to a different origin kept the old picture"


def test_an_unchanged_frame_still_carries_its_picture(tmp_path):
    """The control on the whole gate: the ordinary carry-forward must not have been broken by it. Same
    bundle shape, same origin — the picture stays, with its own distinct value."""
    parent, origin = (60, 40), (1380, 80)
    write_view_record({"bf_img": np.full(parent, 3, np.uint16),
                       "fl": fl_state_from_planes({"0": np.full(parent, 77, np.uint16)}),
                       "mosaic_cells": _NAN_CELL},
                      str(tmp_path / "A1.npz"), well_id="A1", origin=origin)
    view = str(tmp_path / "A1.npz")
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=parent, with_fl=False)

    view_repair.rebuild_view_record(bundle, view, well_id="A1", origin=origin)
    got = read_view_record(view)
    assert "fl_image" in got, "the gate dropped a picture whose frame never moved"
    assert float(got["fl_image"].min()) == 77.0 and float(got["fl_image"].max()) == 77.0


def test_a_record_that_cannot_prove_its_frame_does_not_get_the_benefit_of_the_doubt(tmp_path):
    """``full_shape``/``origin`` are what identify a field of view, and a record missing them cannot be
    checked. Dropping is the conservative side: the alternative is guessing about which cells the
    operator is looking at."""
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL)
    payload = {k: v for k, v in read_view_record(view).items() if k != "full_shape"}
    np.savez_compressed(view, **payload)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), with_fl=False)

    view_repair.rebuild_view_record(bundle, view, well_id="A1")
    rec = read_view_record(view)
    assert "fl_image" not in rec, "an unverifiable frame carried its picture anyway"
    assert list(rec["fl"]) == [100.0, 200.0, 300.0], "the per-cell table was not repaired"


def test_a_malformed_picture_that_cannot_be_redrawn_is_kept_and_the_table_repaired(tmp_path):
    """The pre-2026-07-28 record in the field: a malformed thumbnail AND the NaN table, with a bundle
    that cannot redraw the picture.

    Documented, deliberate outcome — the table is repaired, the broken picture is KEPT (deleting it
    would destroy the only copy of measured pixels, and ``_fl_image_is_malformed`` is the single
    contract the display side defers to, so it is refused rather than drawn), and the record therefore
    goes on reporting ``record_needs_repair`` and is re-derived on each later pass. Losing the numbers
    to tidy that up would be the wrong trade.
    """
    view = _record_with_a_legacy_fl_image(tmp_path / "A1.npz", _NAN_CELL)
    malformed_before = read_view_record(view)["fl_image"]
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=_LEGACY_SHAPE, with_fl=False)

    for _pass in range(3):
        assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
        rec = read_view_record(view)
        assert list(rec["fl"]) == [100.0, 200.0, 300.0], "the per-cell table was not repaired"
        assert np.array_equal(rec["fl_image"], malformed_before), "the picture was thrown away"
    assert view_repair.record_needs_repair(view) is True   # the documented, accepted consequence


def test_the_experiment_pass_repairs_the_table_of_a_record_it_cannot_redraw(tmp_path):
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    _record_with_a_legacy_fl_image(exp / "views" / "A1.npz", _NAN_CELL)
    _bundle(exp / "wells" / "A1.zip", _cells(3), shape=_LEGACY_SHAPE, with_fl=False)
    result = view_repair.repair_experiment_views(str(exp))
    assert result == {"repaired": ["A1"], "unrepairable": []}
    assert list(read_view_record(str(exp / "views" / "A1.npz"))["fl"]) == [100.0, 200.0, 300.0]


def test_a_bundle_with_no_bright_field_is_still_unrepairable(tmp_path):
    """The control on the above: ``unrepairable`` still means something. No bright field is the ONE
    reason a rebuild refuses, because ``write_view_record`` will not write a record without one."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    _saved_record(exp / "views" / "A1.npz", shape=(60, 40), cells=_NAN_CELL)
    with zipfile.ZipFile(exp / "wells" / "A1.zip", "w") as zf:
        zf.writestr("manifest.json", "{}")
    assert view_repair.repair_experiment_views(str(exp)) == {"repaired": [],
                                                             "unrepairable": ["A1"]}


# --- finding the image members --------------------------------------------------------------------
#
# The session stores each image under the operator's ORIGINAL extension — "bright_field" + ext (ext
# defaults to ".png") and "fluorescence" + ext (defaults to ".tif"). The hard-coded "bright_field.tif"
# / "fluorescence.tif" this replaces made every other extension invisible. MEASURED 2026-07-28: a
# ".tiff" fluorescence silently degraded the repair to "this well has no fluorescence", and a ".tiff"
# bright field aborted it outright, so the per-cell table was never repaired either.

def test_a_fluorescence_member_stored_under_another_extension_is_found(tmp_path):
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL, with_fl=False)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40),
                     fl_member="fluorescence.tiff",
                     fl_image=np.full((60, 40), 55, dtype=np.uint16))
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    got = read_view_record(view)
    assert "fl_image" in got, "the .tiff fluorescence member was not found"
    assert float(got["fl_image"].min()) == 55.0, "a different member was read"


def test_a_bright_field_member_stored_under_another_extension_is_found(tmp_path):
    """The louder half: no bright field means no rebuild AT ALL, so the per-cell table stays broken."""
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL, with_fl=False)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40),
                     bf_member="bright_field.tiff")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    assert list(read_view_record(view)["fl"]) == [100.0, 200.0, 300.0]


def test_a_png_bright_field_the_sessions_own_default_extension_is_read(tmp_path):
    """``bf_ext`` falls back to ``".png"`` in the session save, so this is not a hypothetical: the
    member has to be found AND decoded, and tifffile cannot read a png."""
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL, with_fl=False)
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), with_fl=False,
                     bf_member="bright_field.png",
                     bf_image=np.full((60, 40), 42, dtype=np.uint16))
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    rec = read_view_record(view)
    assert rec["bf"].shape == (60, 40)
    assert float(rec["bf"].min()) == 42.0, "the png bright field was not the one decoded"
    assert list(rec["fl"]) == [100.0, 200.0, 300.0]


def test_the_manifest_stored_as_names_the_member_when_it_disagrees_with_the_stem(tmp_path):
    """``manifest[...]["stored_as"]`` is the authority — it is what the live loader opens — so it wins
    over the stem scan. Probed with two candidate members holding DIFFERENT constants."""
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), stored_as=True,
                     fl_member="fluorescence.tiff",
                     fl_image=np.full((60, 40), 61, dtype=np.uint16))
    with zipfile.ZipFile(bundle, "a") as zf:              # a decoy the stem scan would reach first
        zf.writestr("fluorescence.tif", _encode(np.full((60, 40), 17, np.uint16),
                                                "fluorescence.tif"))
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL, with_fl=False)
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    assert float(read_view_record(view)["fl_image"].min()) == 61.0


# --- the bundled bright field is the operator's ORIGINAL file ---------------------------------------

def test_an_rgb_bright_field_is_recorded_as_the_grayscale_a_save_would_write(tmp_path):
    """A bundle stores the operator's original file, and those are routinely RGB — but a live save
    records ``state["bf_img"]``, which is ``_read_bf_arrays``'s channel MEAN. Passing the raw read
    through recorded a 3-D ``(h, w, 3)`` ``bf``, breaking well_view's "``bf`` is 2-D" contract for a
    well that a save would record as 2-D. Measured 2026-07-28.

    Distinct per-channel constants (10/20/30 → mean 20), so taking one channel instead of the mean
    lands on a different number.
    """
    rgb = np.zeros((60, 40, 3), dtype=np.uint16)
    rgb[..., 0], rgb[..., 1], rgb[..., 2] = 10, 20, 30
    bundle = _bundle(tmp_path / "A1.zip", _cells(3), shape=(60, 40), bf_image=rgb, with_fl=False)
    view = _saved_record(tmp_path / "A1.npz", shape=(60, 40), cells=_NAN_CELL, with_fl=False)
    assert view_repair.rebuild_view_record(bundle, view, well_id="A1") == view
    bf = read_view_record(view)["bf"]
    assert bf.ndim == 2 and bf.shape == (60, 40), f"bf is {bf.shape}, not the 2-D thumbnail"
    assert float(bf.min()) == 20.0 and float(bf.max()) == 20.0


def test_the_grayscale_collapse_does_not_drag_qt_into_the_repair(tmp_path):
    """``_bf_grayscale`` defers to ``targeting_display._bf_gray_f32`` so the repaired thumbnail is
    bit-identical to the one a live save writes — the only cross-layer import in this module, and it
    is lazy. It stays acceptable only while that module's body is Qt-free: a repair pass runs over a
    whole plate and has no business constructing a GUI toolkit.

    A SUBPROCESS, because any earlier test in the session may already have imported qtpy — asking
    ``sys.modules`` in-process would answer a question about the test run, not about this import.
    """
    import subprocess
    import sys
    src = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(view_repair.__file__))))
    script = (
        "import sys, numpy as np\n"
        "from raman.session.view_repair import _bf_grayscale\n"
        "out = _bf_grayscale(np.zeros((4, 5, 3), np.uint16))\n"
        "assert out.shape == (4, 5), out.shape\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] in "
        "('qtpy', 'PySide6', 'PySide2', 'PyQt5', 'PyQt6', 'napari')))\n")
    env = dict(os.environ, PYTHONPATH=src)
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]", f"the repair pulled in a GUI toolkit: {done.stdout.strip()}"


# --- the experiment-wide pass ---------------------------------------------------------------------

def test_repairing_an_experiment_fixes_only_what_is_broken(tmp_path):
    """Rebuilding a healthy record is wasted minutes on a 24-well plate, and rewrites a file that had
    nothing wrong with it."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    broken_state = {"bf_img": np.zeros((20, 20), np.uint16),
                    "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]}
    for well in ("A1", "A2"):
        _bundle(exp / "wells" / f"{well}.zip", _cells(4))
    write_view_record(broken_state, str(exp / "views" / "A1.npz"), well_id="A1")
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(4)},
                      str(exp / "views" / "A2.npz"), well_id="A2")
    healthy_before = (exp / "views" / "A2.npz").read_bytes()

    result = view_repair.repair_experiment_views(str(exp))
    assert result["repaired"] == ["A1"], result
    assert (exp / "views" / "A2.npz").read_bytes() == healthy_before, "rewrote a healthy record"
    from raman.session.well_compare import well_summary
    assert well_summary(read_view_record(str(exp / "views" / "A1.npz")))["fl_n"] == 4


def test_a_well_with_no_bundle_is_reported_not_crashed(tmp_path):
    """A record can exist without its bundle (moved, or a partial copy). Say so rather than raise."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16),
                       "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]},
                      str(exp / "views" / "A1.npz"), well_id="A1")
    result = view_repair.repair_experiment_views(str(exp))
    assert result["repaired"] == []
    assert "A1" in result["unrepairable"]


def test_repairing_an_experiment_with_nothing_wrong_is_a_no_op(tmp_path):
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    _bundle(exp / "wells" / "A1.zip", _cells(4))
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(4)},
                      str(exp / "views" / "A1.npz"), well_id="A1")
    result = view_repair.repair_experiment_views(str(exp))
    assert result == {"repaired": [], "unrepairable": []}


# --- a malformed BRIGHT FIELD is detected too --------------------------------------------------------
#
# _fl_image_is_malformed answers "no" the moment there is no fl_image to compare against, so a record
# with a 3-D bright field and no fluorescence was flagged by nothing at all — and bf is the one
# thumbnail every record has. Split out 2026-07-28.

def _record_with_bf(path, bf, fl_image=None):
    """Write a record by hand so a shape the current writer refuses can still be put on disk."""
    import numpy as np
    payload = {"well_id": np.array("A1"), "bf": np.asarray(bf),
               "fl": np.array([1.0]), "cell_id": np.array([1])}
    if fl_image is not None:
        payload["fl_image"] = np.asarray(fl_image)
    np.savez_compressed(path, **payload)
    return str(path)


def test_a_three_dimensional_bright_field_is_flagged_for_repair(tmp_path):
    """It renders as the first third of its interleaved RGB, with no error anywhere."""
    import numpy as np
    from raman.session.view_repair import record_needs_repair
    p = _record_with_bf(tmp_path / "A1.npz", np.zeros((40, 30, 3), dtype=np.uint8))
    assert record_needs_repair(p) is True


def test_a_three_dimensional_bright_field_is_flagged_even_with_no_fluorescence(tmp_path):
    """THE case the fl-only check could never reach: it returns early when there is no fl_image."""
    import numpy as np
    from raman.session.view_repair import _fl_image_is_malformed, record_needs_repair
    p = _record_with_bf(tmp_path / "A2.npz", np.zeros((40, 30, 3), dtype=np.uint8))
    assert _fl_image_is_malformed(p) is False, "control: the fl check cannot see this"
    assert record_needs_repair(p) is True, "so record_needs_repair must catch it another way"


def test_a_two_dimensional_bright_field_is_not_flagged(tmp_path):
    """The control. Flagging every healthy record would send the whole plate through a rebuild."""
    import numpy as np
    from raman.session.view_repair import _bf_is_malformed
    p = _record_with_bf(tmp_path / "A3.npz", np.zeros((40, 30), dtype=np.uint8),
                        fl_image=np.zeros((1, 40, 30), dtype=np.uint8))
    assert _bf_is_malformed(p) is False


# --- um_per_px must be RECOVERABLE, not merely un-lost -----------------------------------------------
#
# An intermediate build recomputed this field instead of carrying it, writing NaN over three of the
# operator's real records. Because the carry-forward faithfully preserves whatever it finds, that NaN
# would have been permanent. The bundle manifest holds the same number under a DIFFERENT name
# (pixel_size_um), which is why the fallback was missing. Added 2026-07-28.

def _calibrated(px=0.363):
    """A manifest from a well that WAS registered against the stage: landmarks carrying both a pixel
    and a stage coordinate, which is what makes its pixel size a measurement."""
    return {"pixel_size_um": px,
            "landmarks": [{"label": "L1", "pixel": [10, 10], "stage": [0.0, 0.0]},
                          {"label": "L2", "pixel": [900, 20], "stage": [300.0, 5.0]}]}


def _uncalibrated(px=0.363):
    """The operator's REAL plate: four landmarks, every coordinate None, so no fit ever ran and the
    pixel size is the hidden widget's shipped default sitting in the file."""
    return {"pixel_size_um": px,
            "landmarks": [{"label": f"L{i}", "pixel": None, "stage": None, "z": None}
                          for i in range(1, 5)]}


def test_a_scale_is_recovered_only_when_a_calibration_measured_it():
    from raman.session.view_repair import _manifest_um_per_px
    assert _manifest_um_per_px(_calibrated()) == 0.363


def test_an_uncalibrated_well_yields_no_scale_even_though_the_file_holds_a_number():
    """THE OPERATOR'S BUG, 2026-07-29. Their plate has no WITec stage calibration, yet every manifest
    stores pixel_size_um = 0.363, because the pixel size widget is HIDDEN and ships at that value and
    only the landmark fit ever overwrites it. Reading it back as provenance drew a 50 um scale bar on
    a figure with nothing behind it. Same NUMBER in both fixtures, so only the calibration evidence
    can distinguish them."""
    from raman.session.view_repair import _manifest_um_per_px
    assert _manifest_um_per_px(_uncalibrated()) is None


def test_one_paired_landmark_is_not_a_fit():
    """Two points are the minimum that can relate a pixel frame to a stage frame."""
    from raman.session.view_repair import _manifest_um_per_px
    m = _uncalibrated()
    m["landmarks"][0] = {"label": "L1", "pixel": [10, 10], "stage": [0.0, 0.0]}
    assert _manifest_um_per_px(m) is None


def test_a_nan_scale_is_not_treated_as_provenance_worth_keeping(tmp_path):
    """The carry-forward must DECLINE a NaN, or the fallback below it never gets a turn."""
    import numpy as np
    from raman.session.view_repair import _existing_provenance
    p = str(tmp_path / "A1.npz")
    np.savez_compressed(p, well_id=np.array("A1"), um_per_px=np.array(float("nan")),
                        bf=np.zeros((4, 4), dtype=np.uint8))
    assert "um_per_px" not in _existing_provenance(p)


def test_a_real_scale_in_the_record_still_wins_over_the_bundle(tmp_path):
    """The control, with DISTINCT values so precedence cannot pass on a coincidence: the record is
    the first source, and a bundle disagreeing must not silently override a saved measurement."""
    import numpy as np
    from raman.session.view_repair import _existing_provenance, _manifest_um_per_px
    p = str(tmp_path / "A1.npz")
    np.savez_compressed(p, well_id=np.array("A1"), um_per_px=np.array(0.5),
                        bf=np.zeros((4, 4), dtype=np.uint8))
    prior = _existing_provenance(p)
    assert prior.get("um_per_px") == 0.5
    assert (prior.get("um_per_px") or _manifest_um_per_px(_calibrated())) == 0.5


def test_a_manifest_without_a_scale_stays_none():
    from raman.session.view_repair import _manifest_um_per_px
    for bad in (None, 0, "x"):
        m = _calibrated(); m["pixel_size_um"] = bad
        assert _manifest_um_per_px(m) is None, bad
    assert _manifest_um_per_px({}) is None
