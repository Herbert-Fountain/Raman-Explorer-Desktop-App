"""Tests for slide_bundle — one coverslip's full, reopenable session bundle cut from a slide.

The bundle must reopen the way any well's bundle does: its members present, its bright-field shape the
CROP's (so the loader cuts the right window out of the embedded capture), its cells readable in the
well's own frame, and its calibration accepted ONLY when the slide's landmarks are present.

Per-colour (session schema 4): each loaded colour's capture file is its OWN member, named by colour, with
its own stain name and its own flat-field provenance. Distinct content per colour file throughout, so a
member bound to the wrong colour's file is visible in its bytes.
"""
import hashlib
import json
import zipfile

import numpy as np
import pytest
import tifffile

from raman.imaging import fl_slots
from raman.session import slide_bundle as sb
from raman.session import view_repair as vr

_H, _W = 200, 300          # non-square, and neither side is a plane count
_LEVELS = {"0": (40000, np.uint16), "1": (2222, np.uint16), "2": (131, np.uint8)}


def _capture(tmp_path):
    """The slide's bright field file plus a live fluorescence state with all three colours loaded, each
    colour from its own per-colour RGB export (signal in its own plane only)."""
    bf = tmp_path / "cap_BF.tif"
    tifffile.imwrite(str(bf), np.zeros((_H, _W), np.uint16))
    fl = {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}
    for slot in fl_slots.SLOTS:
        level, dtype = _LEVELS[slot.cid]
        rgb = np.zeros((_H, _W, 3), dtype=dtype)
        rgb[..., slot.rgb_index] = level
        path = tmp_path / f"cap_{slot.label}.tif"
        tifffile.imwrite(str(path), rgb, photometric="rgb")
        fl_slots.ensure_channel(fl, slot.cid).update(
            plane=rgb[..., slot.rgb_index], path=str(path), orig_name=f"LaminB1_{slot.label}.tif",
            name=f"Stain {slot.label}")
    return str(bf), fl


_LMS = [{"label": "L1", "pixel": [10.0, 10.0], "stage": [1.0, 2.0], "z": None},
        {"label": "L2", "pixel": [90.0, 15.0], "stage": [3.0, 4.0], "z": None}]


def _cells():
    return [{"id": 1, "x": 15.0, "y": 15.0, "area_px": 100, "outline": [[10.0, 10.0], [20.0, 20.0]]},
            {"id": 2, "x": 35.0, "y": 35.0, "area_px": 100}]


def _manifest_and_members(path):
    with zipfile.ZipFile(str(path)) as zf:
        return json.loads(zf.read("manifest.json").decode("utf-8")), set(zf.namelist())


def test_write_well_bundle_is_reopenable_with_the_crop_shape_and_the_wells_cells(tmp_path):
    bf, fl = _capture(tmp_path)
    labels = np.zeros((100, 120), np.int32)
    labels[10:20, 10:20] = 1
    labels[30:40, 30:40] = 2
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=labels, cells=_cells(),
                         landmarks=_LMS, crop_origin=(0, 0), um_per_px=0.42,
                         seg_params={"diameter_px": 30},
                         fl_channels=sb.slide_fl_channels(fl))
    man, members = _manifest_and_members(out)
    assert {"bright_field.tif", "fluorescence_blue.tif", "fluorescence_green.tif",
            "fluorescence_red.tif", "labels.npz", "mosaic_cells.csv", "manifest.json"} <= members
    assert man["schema_version"] == 4 and "fluorescence" not in man
    assert man["bright_field"]["shape"] == [100, 120]     # the CROP's shape, not the capture's
    rc = vr.bundle_cells(str(out))
    assert len(rc) == 2 and {c["id"] for c in rc} == {1, 2}
    assert vr._calibration_ran(man) is True
    assert vr._manifest_um_per_px(man) == 0.42


def test_each_colour_is_embedded_from_its_own_file_under_its_own_name(tmp_path):
    bf, fl = _capture(tmp_path)
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=_LMS, crop_origin=(0, 0), um_per_px=0.42,
                         fl_channels=sb.slide_fl_channels(fl))
    with zipfile.ZipFile(str(out)) as zf:
        man = json.loads(zf.read("manifest.json").decode("utf-8"))
        stored = {e["cid"]: zf.read(e["stored_as"]) for e in man["fluorescence_channels"]}
    assert [e["cid"] for e in man["fluorescence_channels"]] == ["0", "1", "2"]
    assert set(man["display"]["fl_channels"]) == {"0", "1", "2"}
    assert man["fl_gate_channel"] is None
    for slot in fl_slots.SLOTS:
        with open(fl_slots.channel(fl, slot.cid)["path"], "rb") as fh:
            want = fh.read()
        entry = next(e for e in man["fluorescence_channels"] if e["cid"] == slot.cid)
        assert stored[slot.cid] == want, f"{slot.label}: the member is not this colour's file"
        assert entry["sha256"] == hashlib.sha256(want).hexdigest(), slot.label
        assert entry["stored_as"] == f"fluorescence_{slot.key}.tif"
        assert entry["slot"] == slot.key and entry["name"] == f"Stain {slot.label}"
        assert entry["filename"] == f"LaminB1_{slot.label}.tif"
        assert entry["collapse"] == "plane" and entry["shape"] == [_H, _W]
        assert entry["rot"] == 0 and entry["offset"] == [0, 0] and entry["mode"] == "intensity"


def test_each_colour_carries_its_own_flatfield_provenance(tmp_path):
    bf, fl = _capture(tmp_path)
    prov = {"0": {"applied": True, "method": "poly", "scope": "image"},
            "2": {"applied": True, "method": "local", "scope": "capture"}}
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=_LMS, crop_origin=(0, 0), um_per_px=0.42,
                         fl_channels=sb.slide_fl_channels(fl), readout_flatfield=prov)
    man, _members = _manifest_and_members(out)
    by_cid = {e["cid"]: e for e in man["fluorescence_channels"]}
    assert by_cid["0"]["readout_flatfield"] == prov["0"]
    assert by_cid["1"]["readout_flatfield"] is None
    assert by_cid["2"]["readout_flatfield"] == prov["2"]


def test_a_colour_without_its_file_is_recorded_but_not_embedded(tmp_path):
    """A colour restored without its file keeps its name and provenance (its readouts ride on the
    cells either way) but has no bytes to embed."""
    bf, fl = _capture(tmp_path)
    green = fl_slots.channel(fl, "1")
    green["plane"] = None
    green["file_missing"] = True
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=_LMS, crop_origin=(0, 0), um_per_px=0.42,
                         fl_channels=sb.slide_fl_channels(fl))
    man, members = _manifest_and_members(out)
    by_cid = {e["cid"]: e for e in man["fluorescence_channels"]}
    assert by_cid["1"]["stored_as"] is None and by_cid["1"]["name"] == "Stain Green"
    assert not any(n.startswith("fluorescence_green") for n in members)
    assert by_cid["0"]["stored_as"] == "fluorescence_blue.tif"


def test_write_well_bundle_without_landmarks_reports_no_calibration(tmp_path):
    """A slide with no WITEC stage coordinates yet must NOT report a usable pixel size — the guard's
    whole reason for existing (0.363 is a hidden widget's default, not a measurement)."""
    bf, fl = _capture(tmp_path)
    out = tmp_path / "A4.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120),
                         labels=np.zeros((100, 120), np.int32), cells=_cells(),
                         landmarks=[], um_per_px=0.42, fl_channels=sb.slide_fl_channels(fl))
    man, _members = _manifest_and_members(out)
    assert vr._calibration_ran(man) is False
    assert vr._manifest_um_per_px(man) is None


def test_write_well_bundle_carries_per_cell_fluorescence_into_the_table(tmp_path):
    bf, fl = _capture(tmp_path)
    cells = [{"id": 1, "x": 15.0, "y": 15.0, "area_px": 100, "fl": {"0": 1234.0, "2": 77.0},
              "fl_raw": {"0": 1300.0, "2": 80.0}}]
    out = tmp_path / "A6.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120),
                         labels=np.zeros((100, 120), np.int32), cells=cells, landmarks=_LMS,
                         crop_origin=(0, 0),
                         um_per_px=0.42, fl_channels=sb.slide_fl_channels(fl))
    rc = vr.bundle_cells(str(out))
    assert rc[0]["fl"] == {"0": 1234.0, "2": 77.0} and rc[0]["fl_raw"] == {"0": 1300.0, "2": 80.0}


def test_slide_fl_channels_lists_present_colours_in_slot_order(tmp_path):
    _bf, fl = _capture(tmp_path)
    fl["channels"] = {"2": fl_slots.channel(fl, "2"), "0": fl_slots.channel(fl, "0")}
    got = sb.slide_fl_channels(fl)
    assert [c["cid"] for c in got] == ["0", "2"]
    assert got[1]["path"].endswith("cap_Red.tif") and got[1]["slot"] == "red"
    assert got[0]["path"].endswith("cap_Blue.tif") and got[0]["slot"] == "blue"


def test_crop_fl_state_cuts_every_colour_to_the_coverslip():
    """Distinct values per colour AND inside/outside the box, so a colour cut at the wrong window or
    filed under the wrong colour lands on a different number."""
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": {"1": {"applied": True, "scope": "image"}}}
    for k, slot in enumerate(fl_slots.SLOTS):
        plane = np.zeros((_H, _W), np.uint16)
        plane[20:60, 150:230] = 1000 * (k + 1)
        fl_slots.ensure_channel(fl, slot.cid)["plane"] = plane
    fl_slots.channel(fl, "1")["name"] = "LaminB1"
    cut = sb.crop_fl_state(fl, (150, 20, 80, 40))
    for k, slot in enumerate(fl_slots.SLOTS):
        p = fl_slots.plane(cut, slot.cid)
        assert p.shape == (40, 80), slot.label
        assert int(p.min()) == int(p.max()) == 1000 * (k + 1), slot.label
    assert fl_slots.channel(cut, "1")["name"] == "LaminB1"
    assert cut["readout_flatfield"] == {"1": {"applied": True, "scope": "image"}}


def test_reopening_a_coverslip_bundle_restores_its_colours_metadata_only_never_resampled(tmp_path):
    """KNOWN LIMITATION, pinned so it stays loud (not fixed in this build). A coverslip bundle embeds
    each colour's WHOLE capture file with ``bright_field.shape`` set to the crop, and the session read
    does not yet cut the coverslip's window out of it: no roi or parent shape reaches the colour
    readers. (The bright field's window IS cut since 2026-09-21 — ``session_io._bundle_bf_window``,
    pinned below — the colours are not yet.) With the REAL per-colour reader each colour must fail
    its bright-field size check and restore metadata-only with that reason. It must never be resampled
    down to the crop, which would silently put the whole slide's pixels under the coverslip's cells.
    When the follow-up threads the manifest origin and parent shape into the readers, rewrite this test
    to assert each colour's plane is the coverslip's window."""
    from raman.session import session_io
    from raman.targeting.targeting_display import DisplayMixin
    bf, fl = _capture(tmp_path)
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=_LMS, crop_origin=(0, 0), um_per_px=0.42,
                         fl_channels=sb.slide_fl_channels(fl))
    max_reads = []
    bundle = session_io.read_session(
        str(out),
        read_bf_arrays=lambda p, roi=None: {"path": p, "img": np.zeros((_H, _W), np.float32)},
        read_fl_arrays=lambda *a, **k: max_reads.append(a),
        read_fl_channel=lambda p, hw, rot, slot: DisplayMixin._read_fl_channel(None, p, hw, rot, slot),
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    assert max_reads == [], "a per-colour (collapse 'plane') member was handed to the max-merge reader"
    items = {str(it["meta"]["cid"]): it for it in bundle["fl_channels"]}
    assert sorted(items) == ["0", "1", "2"]
    for slot in fl_slots.SLOTS:
        it = items[slot.cid]
        assert it["res"] is None, f"{slot.label}: the whole capture was decoded as the coverslip's image"
        err = it["error"] or ""
        assert "brightfield" in err and f"{_H}x{_W}" in err and "100x120" in err, (slot.label, err)
        assert it["meta"]["name"] == f"Stain {slot.label}", "the colour's metadata still restores"


def test_a_bundle_with_landmark_pixels_refuses_to_be_written_without_its_frame(tmp_path):
    """The frame a bundle's landmark pixels are in cannot be inferred later: bright_field.shape is the
    crop's SIZE, and the roi origin lives in the experiment index and the comparison record, neither
    of which travels with a bundle. So a caller that stores pixels must state the origin."""
    bf, fl = _capture(tmp_path)
    out = tmp_path / "A2.zip"
    with pytest.raises(ValueError, match="crop_origin"):
        sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                             landmarks=_LMS, um_per_px=0.42)
    assert not out.exists(), "the refusal must come before anything is written"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=[], um_per_px=0.42)          # no pixels stored: nothing to state
    assert out.exists()


# ---- the slide's acquisition settings go into every well it is cut into (2026-09-21) --------------

#: Distinct and non-default in every field, so a setting written from the wrong source cannot pass.
_SETTINGS = {"blanks": 13, "points_per_cell": 7, "max_cells_per_well": 11, "laser_power_mw": 40.0,
             "acq_objective": "20×", "acq_integration_s": 2.5, "acq_accumulations": 3}


def test_a_well_bundle_states_the_acquisition_settings_it_is_handed(tmp_path):
    bf, _fl = _capture(tmp_path)
    unstated = sb.build_well_bundle_manifest(bf_filename="B1.tif", crop_hw=(10, 10), landmarks=[],
                                             um_per_px=0.93)
    assert {k: unstated[k] for k in _SETTINGS} != _SETTINGS, "control: the unstated values differ"
    out = tmp_path / "B1.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[], landmarks=_LMS,
                         crop_origin=(37, 23), um_per_px=0.42, acquisition=dict(_SETTINGS))
    man, _members = _manifest_and_members(out)
    assert {k: man[k] for k in _SETTINGS} == _SETTINGS


def test_a_misspelt_acquisition_setting_is_refused_not_carried_into_every_well():
    with pytest.raises(ValueError, match="point_per_cell"):
        sb.build_well_bundle_manifest(bf_filename="B1.tif", crop_hw=(10, 10), landmarks=[],
                                      um_per_px=0.93, acquisition={"point_per_cell": 7})


# ---- reopening a coverslip decodes only its window of the embedded capture (2026-09-21) ----------

def _ramp_bf(tmp_path):
    y, x = np.mgrid[0:_H, 0:_W]
    path = tmp_path / "ramp_BF.tif"
    tifffile.imwrite(str(path), (y * 307 + x).astype(np.uint32))
    return str(path)


def _window_of(manifest, bf_path):
    from raman.session.session_io import _bundle_bf_window
    return _bundle_bf_window(manifest, bf_path)


def test_a_crop_wells_window_is_its_recorded_origin_and_shape(tmp_path):
    bf = _ramp_bf(tmp_path)
    man = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=_LMS,
                                        um_per_px=0.42, crop_origin=(37, 23))
    assert _window_of(man, bf) == ((37, 23, 120, 100), None)


def test_nothing_is_cut_from_a_bundle_whose_image_is_its_own_well(tmp_path):
    bf = _ramp_bf(tmp_path)
    same = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(_H, _W), landmarks=_LMS,
                                         um_per_px=0.42, crop_origin=(0, 0))
    assert _window_of(same, bf) == (None, None)
    # A shape mismatch with NO recorded origin does not say where the window is: nothing is guessed.
    unplaced = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                             um_per_px=0.42)
    assert _window_of(unplaced, bf) == (None, None)


def test_a_window_off_the_bundled_image_is_refused_and_says_what_to_do(tmp_path):
    bf = _ramp_bf(tmp_path)
    man = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=_LMS,
                                        um_per_px=0.42, crop_origin=(190, 23))     # 190 + 120 > 300
    roi, warning = _window_of(man, bf)
    assert roi is None
    assert "outside" in warning and "Save Slide Wells" in warning, warning


def test_reopening_a_coverslip_bundle_hands_the_bf_reader_its_window(tmp_path):
    """Wired through the real read: the bright-field reader is asked for the well's window."""
    from raman.session import session_io
    bf = _ramp_bf(tmp_path)
    out = tmp_path / "A2.zip"
    sb.write_well_bundle(out, bf_path=bf, crop_hw=(100, 120), labels=None, cells=[],
                         landmarks=_LMS, crop_origin=(37, 23), um_per_px=0.42)
    asked = []

    def _bf_reader(path, roi=None):
        asked.append(roi)
        return {"path": path, "img": np.zeros((100, 120), np.float32)}
    session_io.read_session(
        str(out), read_bf_arrays=_bf_reader, read_fl_arrays=lambda *a, **k: None,
        read_fl_channel=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    assert asked == [(37, 23, 120, 100)], asked


# ---- the well's own circle and the slide's measurement scale travel with it (2026-09-21) ---------

#: A well circle as ``well_detection.well_to_state`` writes it, in the SLIDE's pixels. Distinct, non-round
#: numbers in x and y, so a centre translated by the wrong axis, or not at all, cannot pass.
_CIRCLE = {"kind": "circle", "cx": 311.5, "cy": 147.25, "r": 88.0,
           "fit": {"rms_px": 1.25, "inlier_frac": 0.9, "ang_coverage": 0.8, "texture_cue_frac": None,
                   "radius_fixed": False},
           "detector": "v4"}


def test_a_well_bundle_carries_its_circle_in_its_own_frame():
    man = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                        um_per_px=None, crop_origin=(237, 61), well_id="B2",
                                        well_circle=dict(_CIRCLE))
    got = man["slide_region_wells"]
    assert set(got) == {"B2"}, got
    assert (got["B2"]["cx"], got["B2"]["cy"], got["B2"]["r"]) == (311.5 - 237, 147.25 - 61, 88.0)
    assert got["B2"]["fit"] == _CIRCLE["fit"] and got["B2"]["detector"] == "v4"
    # Nothing handed in, nothing claimed: a coverslip well is a rectangle.
    plain = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                          um_per_px=None, crop_origin=(237, 61))
    assert plain["slide_region_wells"] is None


def test_a_well_circle_without_the_frame_it_is_relative_to_is_refused():
    with pytest.raises(ValueError, match="crop_origin"):
        sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                      um_per_px=None, well_id="B2", well_circle=dict(_CIRCLE))


def test_a_well_bundle_carries_the_slides_measurement_scale_and_never_as_its_fit():
    man = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                        um_per_px=None, crop_origin=(237, 61),
                                        image_um_per_px=0.754884, image_um_per_px_source="objective")
    assert (man["image_um_per_px"], man["image_um_per_px_source"]) == (0.754884, "objective")
    assert man["pixel_size_um"] is None, "the measurement scale was written as the landmark fit"
    unstated = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(100, 120), landmarks=[],
                                             um_per_px=None, crop_origin=(237, 61))
    assert (unstated["image_um_per_px"], unstated["image_um_per_px_source"]) == (None, None)


def test_only_a_cut_well_stating_the_placeholder_objective_is_read_as_placeholder_settings():
    """The tell for a well an earlier Save Slide Wells wrote: a crop origin AND acq_objective "", which
    no File > Save can write (the objective combo holds only real objectives)."""
    old = sb.build_well_bundle_manifest(bf_filename="c.tif", crop_hw=(10, 10), landmarks=[],
                                        um_per_px=None, crop_origin=(3, 4))       # no settings handed in
    assert sb.states_placeholder_acquisition(old)
    assert not sb.states_placeholder_acquisition(dict(old, crop_origin=None)), "not a cut well"
    assert not sb.states_placeholder_acquisition(dict(old, acq_objective="20×")), "the slide's own"
    legacy = {k: v for k, v in old.items() if k != "acq_objective"}
    assert not sb.states_placeholder_acquisition(legacy), "a bundle from before the field existed"
