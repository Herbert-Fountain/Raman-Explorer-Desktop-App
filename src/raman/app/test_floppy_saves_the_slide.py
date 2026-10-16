"""The floppy saves the SLIDE itself into its experiment, and the Experiment page opens it again.

Herb, 2026-09-22: "when the user hits the floppy disk save icon, the entire project/experiment should be
saved without question." Save Slide Wells stores each well; the slide's own session — its named circles,
whole-slide segmentation, cells between wells, gates, blanks, band record, point list, Raman loaded with
no well open, polygons, ticks — was stored nowhere, so after a restart only single wells could be opened.

Now, on a slide (wells named or not), the floppy also writes the slide's whole session to
``<experiment>/slides/<capture id>.zip`` — named from the bright field's CONTENT, referencing the images
kept once in ``captures/<capture id>/`` (nothing embedded twice) — and the Experiment page lists each
slide with Open Slide, which restores it exactly with no well active.

Driven through the real objects (a real ``TargetingWindow``, the real experiment controller, the real
session writer and loader, a real experiment folder under ``tmp_path``). Every question the dialogs
module could ask fails the test (the rig from ``test_floppy_saves_the_experiment``).
"""
import hashlib
import json
import os
import zipfile

import numpy as np
import pytest

from raman.app.test_floppy_saves_the_experiment import (  # noqa: F401  (fixtures)
    _app, _bundle, _load_named_slide, _open, _raman_on_the_slide, _sha, _wait_for_session_save, rig)
from raman.targeting import test_slide_wells_keep_one_capture as _K


def _cap(path):
    from raman.session.shared_capture import capture_id_for
    with open(path, "rb") as fh:
        return capture_id_for(hashlib.sha256(fh.read()).hexdigest())


def _slide_zip(rig, bf_path=None):
    return os.path.join(rig.folder, "slides", f"{_cap(bf_path or rig.bf_path)}.zip")


def _manifest(path):
    with zipfile.ZipFile(path) as zf:
        return json.loads(zf.read("manifest.json")), zf.namelist()


def _press(rig):
    rig.floppy()
    _wait_for_session_save(rig.st)


def _add_blue(rig):
    blue = _K._blue_file(os.path.join(os.path.dirname(rig.bf_path), "Blue.tif"))
    res = rig.tw._read_fl_channel(blue, rig.st["bf_img"].shape[:2], 0, "blue")
    rig.tw._apply_fl_channel_loaded(res, "0", orig_name="Blue.tif")
    return blue


def _yes(fn, *a):
    """Answer the swap's own "discard unsaved changes?" with yes (the floppy never asks anything)."""
    from raman.app import dialogs
    asked = dialogs.confirm
    dialogs.confirm = lambda *_a, **_k: True
    try:
        return fn(*a)
    finally:
        dialogs.confirm = asked


def _load_other_image(rig):
    """Drop the slide from the screen: a different bright field, nothing else."""
    import tifffile
    other = os.path.join(os.path.dirname(rig.bf_path), "Other 10x.tif")
    tifffile.imwrite(other, np.ascontiguousarray(tifffile.imread(rig.bf_path)[::-1, :]))
    rig.tw._apply_bf_loaded(rig.tw._read_bf_arrays(other))
    rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
    return other


# --------------------------------------------------------------------------------------------------
# 1. A named slide: its wells, the index AND the slide itself, nothing asked, nothing embedded
# --------------------------------------------------------------------------------------------------

def test_a_named_slide_saves_its_wells_the_index_and_the_slide_by_reference(rig):
    from raman.session import experiment_store as _store
    _raman_on_the_slide(rig)
    blue = _add_blue(rig)
    slide = _slide_zip(rig)
    assert not os.path.exists(slide), "control: no slide saved yet"
    _press(rig)
    assert os.path.isfile(slide), "the slide itself was not saved"
    for well in _K._WELLS:
        assert os.path.isfile(_bundle(rig, well)), f"{well} was not saved"
    man, names = _manifest(slide)
    assert not [n for n in names if n.startswith(("bright_field", "fluorescence_"))], names
    assert man["bright_field"]["stored_as"] is None
    assert man["bright_field"]["shared"]["path"].startswith(f"captures/{_cap(rig.bf_path)}/")
    (entry,) = man["fluorescence_channels"]
    assert entry["stored_as"] is None and entry["shared"]["path"].startswith("captures/"), entry
    assert os.path.getsize(slide) < min(os.path.getsize(rig.bf_path), os.path.getsize(blue)) / 4, (
        os.path.getsize(slide), names)
    assert sorted(man["slide_regions"]) == sorted(_K._WELLS)
    assert rig.session_saves == [], "the session_ops save (a file prompt path) was used"
    assert not rig.warned, rig.warned
    assert ("Saved the slide and its 6 wells.", None) in rig.logs, rig.logs
    assert _store.load_experiment(rig.folder).slides[_cap(rig.bf_path)]["file"] == slide


def test_the_slide_file_is_named_from_the_image_not_from_the_session_path(rig):
    """``session_path`` survives a new bright field; a name taken from it could file one slide's session
    under another's. A stale session_path pointing at a well's bundle must change nothing."""
    rig.st["session_path"] = os.path.join(rig.folder, "wells", "A1.zip")
    _press(rig)
    assert os.path.isfile(_slide_zip(rig))
    assert rig.st["session_path"] == _slide_zip(rig)


# --------------------------------------------------------------------------------------------------
# 2. The round trip: save, drop everything, Open Slide -> the slide exactly as it was
# --------------------------------------------------------------------------------------------------

def _distinct_slide_state(rig):
    from raman.session import pointlist_results as plr
    st = rig.st
    st["fl"]["gates"] = {"0": {"thresholds": [1234.5], "groups": [
        {"name": "dim", "exclude": False, "target": True, "limit": 3},
        {"name": "bright", "exclude": True, "target": False, "limit": 0}]}}
    st["fl"]["gate_channel"] = "0"
    cells = st["mosaic_cells"]
    cells[3]["excluded"], cells[3]["excl_reason"] = True, "manual"
    cells[7]["excluded"], cells[7]["excl_reason"] = True, "debris"
    st["blank_px"] = [(11.5, 21.5), (300.25, 400.75)]
    st["blank_ids"] = [4, 9]
    st["blank_seq"] = 9
    st["bands_exported"] = {1, 3}
    st["bands_collected"] = {3}
    st["band_npts"] = {1: 2, 3: 5}
    # The planned pixel of every exported point, and the segmentation it belongs to: a band exported
    # today is measured overnight and loaded back tomorrow, so these must survive the save.
    st["exported_point_px"] = {"c5_p0": (11.0, 12.5), "c5_p1": (13.25, 14.0),
                               "c11_p0": (300.5, 401.0)}
    st["exported_point_seg"] = "deadbeef" * 5
    st["band_timestamps"] = {"3": "2026-09-22T10:11:12"}
    st["measured_ids"] = {cells[5]["id"], cells[11]["id"]}
    st["cell_collect_z"] = {cells[5]["id"]: 12.5, cells[11]["id"]: -3.25}
    st["region_polys"] = [[[1.0, 2.0], [4.0, 2.0], [4.0, 6.0]]]          # away from every cell
    st["include_polys"] = [[[0.5, 0.5], [935.5, 0.5], [935.5, 623.5], [0.5, 623.5]]]   # all of it
    wn = np.linspace(600.0, 1800.0, 5)
    ids = [cells[5]["id"], cells[11]["id"]]
    st["band_results"] = plr.MergedResult(
        spectra=np.array([[1.5, 2, 3, 4, 5], [6, 7, 8, 9, 10.5]]), wavenumbers=wn,
        cell_ids=np.array(ids), groups={ids[0]: "dim", ids[1]: "bright"},
        point_spectra={("cell", ids[0]): {0: np.full(5, 1.5)}, ("cell", ids[1]): {0: np.full(5, 6.0)}})
    labels = np.zeros(st["bf_img"].shape[:2], np.int32)
    for c in cells:                                  # each cell's 10 x 10 px square, by its id
        x, y = int(c["x"]), int(c["y"])
        labels[y - 5:y + 5, x - 5:x + 5] = c["id"]
    st["labels"] = labels
    rig.tw._chk_unlock_wells.setChecked(False)          # locked (the default since 2026-10-16)
    rig.tw._chk_seg_by_region.setChecked(False)


def _slide_snapshot(rig):
    from raman.imaging import fl_slots
    st = rig.st
    br = st.get("band_results")
    import copy
    return copy.deepcopy({
        "regions": {w: [round(float(v), 3) for v in r] for w, r in (st.get("slide_regions") or {}).items()},
        "circles": st.get("slide_region_wells"),
        "cells": [(c["id"], round(c["x"], 1), round(c["y"], 1), bool(c.get("excluded")),
                   c.get("excl_reason") or "") for c in st.get("mosaic_cells") or []],
        "gates": (st.get("fl") or {}).get("gates"), "gate_channel": (st.get("fl") or {}).get("gate_channel"),
        "blank_px": [list(map(float, p)) for p in st.get("blank_px") or []],
        "blank_ids": list(st.get("blank_ids") or []), "blank_seq": st.get("blank_seq"),
        "bands_exported": set(st.get("bands_exported") or ()),
        "bands_collected": set(st.get("bands_collected") or ()),
        "band_npts": {int(k): int(v) for k, v in (st.get("band_npts") or {}).items()},
        "exported_point_px": {str(k): (float(v[0]), float(v[1])) for k, v in
                              (st.get("exported_point_px") or {}).items()},
        "exported_point_seg": st.get("exported_point_seg"),
        "band_timestamps": {str(k): v for k, v in (st.get("band_timestamps") or {}).items()},
        "measured_ids": set(st.get("measured_ids") or ()),
        "cell_collect_z": {int(k): float(v) for k, v in (st.get("cell_collect_z") or {}).items()},
        "region_polys": st.get("region_polys"), "include_polys": st.get("include_polys"),
        "band_results": (None if br is None else (list(map(int, br.cell_ids)), br.spectra.tolist())),
        "locked": rig.tw._well_outlines_locked(),
        "seg_by_region": rig.tw._chk_seg_by_region.isChecked(),
        "blue": (fl_slots.channel(st.get("fl") or {}, "0") or {}).get("orig_name"),
        "bf_name": st.get("bf_orig_name"),
        "labels": (None if st.get("labels") is None
                   else hashlib.sha256(np.ascontiguousarray(st["labels"], np.int64)).hexdigest()),
    })


def test_open_slide_restores_every_slide_level_record_exactly(rig):
    _add_blue(rig)
    _distinct_slide_state(rig)
    saved = _slide_snapshot(rig)
    assert saved["locked"] is True and saved["seg_by_region"] is False, "control: the ticks were set"
    _press(rig)
    _open(rig, _K._OPENED)                            # a well's own session replaces the slide's
    # The blank counter is kept across a load that carries none (monotonic ids); make it distinct so
    # the reopen has to put the slide's back.
    rig.st["blank_seq"] = 1
    rig.tw._chk_seg_by_region.setChecked(True)        # a well bundle states no tick: flip it here
    dropped = _slide_snapshot(rig)
    # "locked" is NOT a slide-level record any more (2026-10-16): every image's outlines are locked, so a
    # new image cannot drop it and a reopen has nothing to put back. It is pinned as locked throughout.
    for key in [k for k in saved if k not in ("bf_name", "blue", "locked")]:
        assert dropped[key] != saved[key], f"control: {key} was not dropped by the new image"
    assert dropped["locked"] is True, "a new image's outline arrived unlocked"
    cap = _cap(rig.bf_path)
    _yes(rig.ctrl.open_slide, cap)
    reopened = _slide_snapshot(rig)
    assert {k: v for k, v in reopened.items() if v != saved[k]} == {}, (reopened, saved)
    assert rig.exp.active_well_id is None
    assert rig.st["session_path"] == _slide_zip(rig)
    assert not rig.warned, rig.warned


def test_open_slide_makes_no_well_active_and_the_floppy_saves_it_as_the_slide_again(rig):
    from raman.app import floppy_save
    _press(rig)
    _open(rig, _K._OPENED)
    assert rig.exp.active_well_id == _K._OPENED, "control: a well was open"
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    assert rig.exp.active_well_id is None
    assert "Well" not in rig.st["_title_shown"], rig.st["_title_shown"]
    assert floppy_save.classify(rig.st, rig.exp) == floppy_save.SLIDE
    # The follow-the-selection hook must not swap straight back to the well picked before.
    assert rig.ctrl.follow_selection("Targeting Setup") is True
    assert rig.exp.active_well_id is None
    rig.st["blank_px"] = [(7.0, 8.0)]                  # an edit on the reopened slide
    before = os.stat(_slide_zip(rig)).st_mtime_ns
    _press(rig)
    assert os.stat(_slide_zip(rig)).st_mtime_ns != before, "the reopened slide was not saved again"
    man, _names = _manifest(_slide_zip(rig))
    assert man["bright_field"]["shared"], "the reopened slide embedded its image"
    assert not rig.warned, rig.warned


# --------------------------------------------------------------------------------------------------
# 3. An image filed under no well: kept once, saved as a slide; a second press copies nothing
# --------------------------------------------------------------------------------------------------

def test_an_unfiled_image_is_kept_once_and_saved_as_a_slide(rig, monkeypatch):
    from raman.session import shared_capture
    rig.st["slide_regions"], rig.st["slide_region_wells"] = {}, {}
    _press(rig)
    cap = _cap(rig.bf_path)
    kept = os.listdir(os.path.join(rig.folder, "captures", cap))
    assert [n for n in kept if n.startswith("bright_field-")], kept
    assert os.path.isfile(_slide_zip(rig))
    assert not os.listdir(os.path.join(rig.folder, "wells")), "a well was guessed"
    unfiled = [m for m, _c in rig.logs if "not filed under a well yet" in m]
    assert unfiled and "Saved this image as a slide" in unfiled[-1], rig.logs
    assert rig.st["_title_shown"].endswith("Saved"), rig.st["_title_shown"]

    def _no_copy(*_a, **_k):
        raise AssertionError("the second press copied the image again")
    monkeypatch.setattr(shared_capture, "_copy_verified", _no_copy)
    rig.st["blank_px"] = [(3.0, 4.0)]
    _press(rig)
    assert not rig.warned, rig.warned


def test_a_new_bright_field_over_an_opened_well_is_saved_as_a_slide_and_the_well_is_untouched(rig):
    _raman_on_the_slide(rig)
    _press(rig)
    _open(rig, _K._OPENED)
    well = _sha(_bundle(rig, _K._OPENED))
    other = _load_other_image(rig)
    _press(rig)
    assert _sha(_bundle(rig, _K._OPENED)) == well, "the opened well's bundle was rewritten"
    assert os.path.isfile(_slide_zip(rig, other)), "the new image was not saved as a slide"
    assert rig.exp.active_well_id is None
    assert not rig.warned, rig.warned


def test_one_wells_window_is_not_saved_as_a_slide(rig):
    """A well's window of the kept slide, forked out with Save As, is not a slide: saving it under the
    capture's name would put a crop where the whole slide's session belongs."""
    _raman_on_the_slide(rig)
    _press(rig)
    slide = _sha(_slide_zip(rig))
    _open(rig, _K._OPENED)
    rig.st["session_path"] = os.path.join(os.path.dirname(rig.bf_path), "fork.zip")
    rig.floppy()
    assert _sha(_slide_zip(rig)) == slide
    assert any("window of a larger slide" in m for m, c in rig.logs if c == "orange"), rig.logs


# --------------------------------------------------------------------------------------------------
# 4. Protections: a saved slide is never replaced by a fresh load; a kept file must be the one saved
# --------------------------------------------------------------------------------------------------

def test_a_fresh_load_of_the_same_image_never_replaces_the_saved_slide(rig):
    rig.st["blank_px"] = [(11.0, 12.0)]
    _press(rig)
    slide = _sha(_slide_zip(rig))
    _load_named_slide(rig.tw, rig.bf_path)            # the same file, loaded fresh: none of that work
    rig.logs.clear()
    _press(rig)
    assert _sha(_slide_zip(rig)) == slide, "the saved slide was replaced by a fresh load"
    assert any("already holds a saved session of this slide" in w for w in rig.warned), rig.warned
    assert any("Open Slide" in m for m, c in rig.logs if c == "orange"), rig.logs
    assert rig.st["_title_shown"].endswith("Unsaved changes"), rig.st["_title_shown"]
    # THE CONTROL: opened with Open Slide, the same file IS replaced.
    _yes(rig.ctrl.open_slide, _cap(rig.bf_path))
    rig.st["blank_px"] = [(13.0, 14.0)]
    _press(rig)
    assert _sha(_slide_zip(rig)) != slide


def test_open_slide_refuses_a_kept_image_that_was_altered(rig):
    _press(rig)
    cap = _cap(rig.bf_path)
    folder = os.path.join(rig.folder, "captures", cap)
    (bf,) = [n for n in os.listdir(folder) if n.startswith("bright_field-")]
    with open(os.path.join(folder, bf), "r+b") as fh:          # same size, one byte different
        fh.seek(-1, os.SEEK_END)
        last = fh.read(1)
        fh.seek(-1, os.SEEK_END)
        fh.write(bytes([last[0] ^ 0xFF]))
    other = _load_other_image(rig)
    rig.logs.clear()
    _yes(rig.ctrl.open_slide, cap)
    assert rig.st["bf_path"] == other, "something was loaded from an altered file"
    assert any("not opened" in m and "SHA-256" in m for m, c in rig.logs if c == "red"), rig.logs
    assert any("not opened" in w for w in rig.warned), rig.warned


def test_reopening_and_recutting_keeps_where_the_image_was_acquired(rig):
    """After Open Slide the image on screen is the experiment's kept copy. Save Slide Wells used to
    record that copy as the capture's source, losing the original (E: drive) path."""
    _raman_on_the_slide(rig)
    _press(rig)
    cap = _cap(rig.bf_path)
    assert rig.exp.captures[cap]["bf"] == rig.bf_path, "control: the original path is recorded"
    _yes(rig.ctrl.open_slide, cap)
    assert "captures" in rig.st["bf_path"], "control: the reopened image is the kept copy"
    _press(rig)
    assert rig.exp.captures[cap]["bf"] == rig.bf_path
    assert rig.exp.slides[cap]["bf_source"] == rig.bf_path


# --------------------------------------------------------------------------------------------------
# 5. The title: Saved only once everything has landed; a failed slide write is loud
# --------------------------------------------------------------------------------------------------

def test_the_title_reads_saved_only_after_the_slide_has_landed(rig, monkeypatch):
    from raman.core import qt_worker
    held = []
    monkeypatch.setattr(qt_worker, "run_in_thread",
                        lambda fn, on_done, name=None: held.append((fn, on_done)))
    rig.tw._mark_dirty()
    rig.floppy()
    assert len(held) == 1, "the slide was not written through the session writer's worker"
    assert rig.st["_title_shown"].endswith("Unsaved changes"), rig.st["_title_shown"]
    assert not os.path.exists(_slide_zip(rig))
    fn, on_done = held[0]
    on_done(fn())
    assert rig.st["_title_shown"].endswith("Saved"), rig.st["_title_shown"]


def test_a_failed_slide_write_leaves_the_title_unsaved_with_a_red_line(rig, monkeypatch):
    def _full(_data):
        raise OSError("no space left on device")
    monkeypatch.setattr(rig.tw, "_write_session_zip", _full)
    _raman_on_the_slide(rig)
    _press(rig)
    assert all(os.path.isfile(_bundle(rig, w)) for w in _K._WELLS), "control: the wells were saved"
    assert any("no space left" in m for m, c in rig.logs if c == "red"), rig.logs
    assert any("no space left" in w for w in rig.warned), rig.warned
    assert rig.st["_title_shown"].endswith("Unsaved changes"), rig.st["_title_shown"]
    assert not os.path.exists(_slide_zip(rig))


def test_a_failed_well_write_keeps_the_title_unsaved_even_though_the_slide_landed(rig, monkeypatch):
    from raman.session import slide_bundle
    real = slide_bundle.write_well_bundle

    def _flaky(path, **kw):
        if os.path.basename(str(path)) == "A2.zip":
            raise OSError("no space left on device")
        return real(path, **kw)
    monkeypatch.setattr(slide_bundle, "write_well_bundle", _flaky)
    _raman_on_the_slide(rig)
    _press(rig)
    assert os.path.isfile(_slide_zip(rig)), "control: the slide landed"
    assert rig.st["_title_shown"].endswith("Unsaved changes"), rig.st["_title_shown"]
    assert not any(m.startswith("Saved the slide and its") for m, _c in rig.logs), rig.logs


# --------------------------------------------------------------------------------------------------
# 6. The index records each slide; the Experiment page lists it with Open Slide
# --------------------------------------------------------------------------------------------------

def test_the_index_lists_the_slide_after_reload_and_the_disk_restores_a_dropped_entry(rig):
    from raman.session import experiment_store as _store
    _press(rig)
    cap = _cap(rig.bf_path)
    entry = _store.load_experiment(rig.folder).slides[cap]
    assert entry["file"] == _slide_zip(rig)
    assert entry["bf_name"] == os.path.basename(rig.bf_path)
    assert entry["wells"] == sorted(_K._WELLS) and entry["saved"]
    with open(_store.index_path(rig.folder), encoding="utf-8") as fh:
        raw = json.load(fh)
    assert raw["slides"][cap]["file"] == f"slides/{cap}.zip", "the index path is not folder-relative"
    raw.pop("slides")                                   # an older build rewrote the index
    with open(_store.index_path(rig.folder), "w", encoding="utf-8") as fh:
        json.dump(raw, fh)
    reread = _store.sync_wells(_store.load_experiment(rig.folder))
    assert reread.slides[cap]["file"] == _slide_zip(rig)


def test_an_experiment_with_no_slide_keeps_the_index_it_always_had(tmp_path):
    from raman.session import experiment_store as _store
    exp = _store.create_experiment(str(tmp_path / "E.rexp"), name="E")
    assert "slides" not in _store.index_dict(exp)


def test_the_experiment_page_lists_each_slide_with_open_slide(_app, tmp_path):
    from qtpy.QtWidgets import QPushButton
    from raman.app.experiment_panel import build_experiment_widget
    from raman.session import experiment_store as _store
    exp = _store.create_experiment(str(tmp_path / "E.rexp"), name="E")
    cap = "cap_0123456789abcdef"
    exp.slides = {cap: {"file": str(tmp_path / "x.zip"), "saved": "2026-09-22T10:00:00",
                        "bf_name": "Culture Array.tif", "wells": ["A1", "A2"]}}
    opened = []
    root = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda w: None,
                                   cluster_palette=[(1, 2, 3, 255)], on_open_slide=opened.append)
    (btn,) = [b for b in root.findChildren(QPushButton) if b.text() == "Open Slide"]
    btn.click()
    assert opened == [cap]
    bare = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda w: None,
                                   cluster_palette=[(1, 2, 3, 255)])
    assert not [b for b in bare.findChildren(QPushButton) if b.text() == "Open Slide"]


# --------------------------------------------------------------------------------------------------
# 7. The pure pieces
# --------------------------------------------------------------------------------------------------

def test_adopt_kept_refs_turns_embedded_images_into_references():
    from raman.app.slide_files import adopt_kept_refs
    ref_bf = {"path": "captures/cap_x/bright_field-1.tif", "sha256": "a" * 64, "size": 10}
    ref_blue = {"path": "captures/cap_x/fluorescence_blue-2.tif", "sha256": "b" * 64, "size": 20}
    data = {"bf_path": "E:/bf.tif", "fl_members": [{"cid": "0", "path": "E:/b.tif",
                                                    "stored_as": "fluorescence_blue.tif"},
                                                   {"cid": "1", "path": "E:/g.tif",
                                                    "stored_as": "fluorescence_green.tif"}],
            "manifest": {"schema_version": 4,
                         "bright_field": {"stored_as": "bright_field.tif", "sha256": None},
                         "fluorescence_channels": [{"cid": "0", "stored_as": "fluorescence_blue.tif"},
                                                   {"cid": "1", "stored_as": "fluorescence_green.tif"}]}}
    adopt_kept_refs(data, {"capture": "cap_x", "bf": ref_bf, "fl": {"0": ref_blue}})
    man = data["manifest"]
    assert data["bf_path"] is None and man["bright_field"]["stored_as"] is None
    assert man["bright_field"]["shared"]["path"] == ref_bf["path"]
    assert man["bright_field"]["shared"]["capture"] == "cap_x"
    assert man["fluorescence_channels"][0]["shared"]["sha256"] == "b" * 64
    assert man["fluorescence_channels"][1]["stored_as"] == "fluorescence_green.tif", "control"
    assert [m["cid"] for m in data["fl_members"]] == ["1"]
    assert man["schema_version"] == 5


def test_overwrite_is_allowed_only_into_nothing_or_the_file_on_screen(tmp_path):
    from raman.app.slide_files import overwrite_allowed
    target = tmp_path / "slides" / "cap_0123456789abcdef.zip"
    assert overwrite_allowed(str(target), None)
    target.parent.mkdir()
    target.write_bytes(b"x")
    assert not overwrite_allowed(str(target), None)
    assert not overwrite_allowed(str(target), str(tmp_path / "other.zip"))
    assert overwrite_allowed(str(target), str(target))


def test_a_slide_path_is_refused_for_anything_but_a_capture_id(tmp_path):
    from raman.session import experiment_store as _store
    exp = _store.create_experiment(str(tmp_path / "E.rexp"), name="E")
    assert _store.slide_path_for(exp, "cap_0123456789abcdef").endswith(
        os.path.join("slides", "cap_0123456789abcdef.zip"))
    with pytest.raises(ValueError):
        _store.slide_path_for(exp, "../wells/A1")
