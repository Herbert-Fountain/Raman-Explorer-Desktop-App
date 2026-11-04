"""Tests for well_swap.WellSwapDriver — the real active-well-swap adapter (Phase-1 M2, Task 4/5).

Layers (the heading used to say "three" and has listed four for a while; it is five now):
  1. Unit tests over lightweight fakes: state reads, confirm, quiesce (cancel_build +
     cancel_group), capture/restore delegation, and the load ORDER
     (_load_session_path → forced-sync rebuild).
  2. The pumped save-wait: proves it PUMPS the event loop (a queued clear settles it) and TIMES OUT
     (returns False) rather than deadlocking / hanging.
  3. Real-ExploreWindow integration (offscreen): the BLOCKER-FIX-A async guard (restore survives a
     trailing async band-build _apply) and the full offscreen swap round-trip via swap_active.
  4. The Remove Debris run, end to end on the real path (real handler + real qt_worker, async): a
     result that arrives after a swap must not land on the new well.
  5. The worker-quiesce guard test: every worker `group=` is quiesced by the adapter and every
     un-grouped run_task worker that could write savable state is classified swap-safe (anti-drift).
"""
import pathlib
import re
import threading
import types
from unittest.mock import MagicMock

import numpy as np
import pytest

from qtpy.QtWidgets import QApplication

from raman.app import explore_window
from raman.app.well_swap import WellSwapDriver
from raman.session.experiment import WellHandle, new_experiment, swap_active


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------------------------------------------
# Lightweight fakes for the unit layer.
# --------------------------------------------------------------------------------------------------


class _FakeTW:
    """Stands in for the TargetingWindow: a shared _state dict + a recording _load_session_path +
    no-op busy indicator."""

    def __init__(self, state=None, log=None):
        self._state = {} if state is None else state
        self._log = [] if log is None else log

    def _load_session_path(self, path):
        self._log.append(("load_path", path))
        return {"path": path}

    def _show_loading(self, msg):
        self._log.append(("show_loading", msg))

    def _hide_loading(self):
        self._log.append(("hide_loading",))

    def cancel_find_wells(self):
        self._log.append(("cancel_find_wells",))

    def cancel_debris_run(self):
        self._log.append(("cancel_debris_run",))


class _FakeEW:
    """Stands in for the ExploreWindow: records cancel_build / _maybe_autobuild / capture / restore."""

    def __init__(self, log=None):
        self._log = [] if log is None else log
        self.captured = {"snap": "EW"}
        self.restored = []

    def cancel_build(self):
        self._log.append(("cancel_build",))

    def _maybe_autobuild(self, sync=False):
        self._log.append(("autobuild", sync))

    def capture_transient_state(self):
        self._log.append(("capture",))
        return self.captured

    def restore_transient_state(self, snap):
        self._log.append(("restore", snap))
        self.restored.append(snap)


def test_is_dirty_and_is_saving_read_the_state_flags():
    tw = _FakeTW({"_dirty": True, "_saving": False})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    assert d.is_dirty() is True and d.is_saving() is False
    tw._state["_dirty"] = False; tw._state["_saving"] = True
    assert d.is_dirty() is False and d.is_saving() is True


def test_confirm_delegates_to_the_injected_dialog():
    seen = {}
    def _fake_confirm(owner, text, *, destructive=True):
        seen["owner"] = owner; seen["text"] = text; seen["destructive"] = destructive
        return False
    tw = _FakeTW()
    d = WellSwapDriver(tw, _FakeEW(), confirm=_fake_confirm, owner="OWNER")
    assert d.confirm() is False
    assert seen["owner"] == "OWNER" and seen["destructive"] is True and "unsaved" in seen["text"].lower()


def test_quiesce_cancels_the_band_build_via_cancel_build_and_the_groups(monkeypatch):
    log = []
    ew = _FakeEW(log)
    d = WellSwapDriver(_FakeTW(log=log), ew, confirm=lambda *a, **k: True)
    cancelled_groups = []
    from raman.core import qt_worker
    monkeypatch.setattr(qt_worker, "cancel_group", lambda g: cancelled_groups.append(g))
    d.quiesce_workers()
    # band-build goes through cancel_build (NOT cancel_group) — BLOCKER-FIX B.
    assert ("cancel_build",) in log
    assert "band-build" not in cancelled_groups
    # Find Wells goes through cancel_find_wells for the same reason: its on_done and on_error are the
    # only two places its button is re-enabled, so a bare cancel would leave the button dead.
    assert ("cancel_find_wells",) in log
    assert "find_wells" not in cancelled_groups
    # The Remove Debris pass is the THIRD of these, since 2026-09-21: it now owns a progress bar, and a
    # cancelled task delivers no terminal callback, so a bare cancel_group would leave that bar frozen
    # mid-run on the well the operator moved to. cancel_debris_run cancels AND takes the bar down.
    assert ("cancel_debris_run",) in log
    assert "debris_filter" not in cancelled_groups, \
        "a bare cancel strands the Remove Debris bar; it goes through cancel_debris_run"
    # ...every other grouped compute worker is cancel_group'd, with nothing of its own to un-strand.
    assert set(cancelled_groups) == set(WellSwapDriver.CANCEL_GROUPS)
    assert set(WellSwapDriver.QUIESCED_GROUPS) == set(WellSwapDriver.CANCEL_GROUPS) | {
        "band-build", "find_wells", "debris_filter"}, \
        "a group is claimed quiesced that nothing here cancels"


def test_capture_and_restore_delegate_to_the_explore_window():
    ew = _FakeEW()
    d = WellSwapDriver(_FakeTW(), ew, confirm=lambda *a, **k: True)
    assert d.capture() == {"snap": "EW"}
    d.restore({"snap": "back"})
    assert ew.restored == [{"snap": "back"}]


def test_materialize_of_a_bundled_well_does_load_session_path_then_a_forced_sync_rebuild():
    """BLOCKER-FIX A at the adapter seam: materializing a well that HAS a bundle must
    _load_session_path THEN rebuild SYNCHRONOUSLY, in that order, so the destination art is fully
    built on return. Unchanged by the images-only branch — this is the historical path."""
    log = []
    tw = _FakeTW(log=log)
    ew = _FakeEW(log=log)
    d = WellSwapDriver(tw, ew, confirm=lambda *a, **k: True)
    d.materialize(WellHandle("B1", bundle_path="/dest.zip"))
    assert log == [("load_path", "/dest.zip"), ("autobuild", True)], \
        "materialize must be load_path → sync rebuild"


def test_materialize_prefers_the_bundle_when_a_well_has_both_a_bundle_and_a_source():
    """Once a well has been saved, its bundle is authoritative — it carries the segmentation, edits and
    exclusions the source images know nothing about. Re-deriving from the images would silently
    discard all of that."""
    log = []
    d = WellSwapDriver(_FakeTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("B1", bundle_path="/dest.zip",
                             source={"kind": "file", "bf": "/img/B1.tif"}))
    assert log == [("load_path", "/dest.zip"), ("autobuild", True)]


# --------------------------------------------------------------------------------------------------
# The fresh-well branch: a well that has images but has never been saved (multi-well design §8).
#
# This is the one path in the swap that can silently corrupt data. Unlike a session load, the bare
# BF/FL loaders have no _restore_* pipeline running behind them to overwrite what the previous well
# left in the shared AppState — test_session_carryover.py records the same bug class already hit once,
# where well A's nucleus mask and {cell_id: status} map stayed resident under well B's image. A
# stranded label map attributes one well's cells to another.
# --------------------------------------------------------------------------------------------------


_BF_HW = (6, 10)        # non-square, and neither side is a plane count


class _FreshTW:
    """A TargetingWindow stand-in over a REAL AppState (a dict stand-in cannot exercise the routed
    fields, which is exactly where the carriers live). The fluorescence readers and applier follow the
    per-colour contract: one read per colour file, one apply per colour id, and each colour's
    capture-scoped illumination model travelling INSIDE its read result into that colour's own channel
    record. A per-colour file is read by its row's plane rule (``read_fl``) and a legacy single file by
    the max-merge (``read_fl_legacy``); the two are logged under different kinds, and their results
    carry different collapse rules, so a file read by the wrong rule cannot pass."""

    def __init__(self, log=None):
        from raman.core import app_state as _as
        self._state = _as.AppState()
        self._log_list = [] if log is None else log
        self.capture_fields = {}          # path -> the model the fake reader returns for that file
        self.fail_paths = {}              # path -> the message the fake reader raises for that file
        self.missing = set()              # paths that are "not on this PC" (the driver's existence check)

    def _file_exists(self, path):
        """The driver asks the window before it resets anything; these fakes read no real files."""
        return str(path) not in self.missing

    def _read_bf_arrays(self, path, roi=None):
        self._log_list.append(("read_bf", path, roi))
        return {"path": path, "img": np.zeros(_BF_HW, dtype=np.float32)}

    def _apply_bf_loaded(self, res):
        self._log_list.append(("apply_bf", res["path"]))
        self._state["bf_img"] = res["img"]
        self._state["bf_path"] = res["path"]

    def _read_fl_channel(self, path, bf_hw, rot, slot_key, roi=None, parent_hw=None):
        self._log_list.append(("read_fl", path, tuple(bf_hw), rot, slot_key, roi, parent_hw))
        if path in self.fail_paths:
            raise ValueError(self.fail_paths[path])
        return {"path": path, "plane": np.full(tuple(bf_hw), float(len(path)), dtype=np.float32),
                "collapse": "plane", "plane_sums": (), "warning": None,
                "capture_field": self.capture_fields.get(path), "resampled_from": None}

    def _read_fl_channel_legacy(self, path, bf_hw, rot, roi=None, parent_hw=None):
        self._log_list.append(("read_fl_legacy", path, tuple(bf_hw), rot, roi, parent_hw))
        if path in self.fail_paths:
            raise ValueError(self.fail_paths[path])
        return {"path": path, "plane": np.full(tuple(bf_hw), float(len(path)) + 0.5, dtype=np.float32),
                "collapse": "max", "plane_sums": (), "warning": None,
                "capture_field": self.capture_fields.get(path), "resampled_from": None,
                "rot": int(rot) % 4}

    def _apply_fl_channel_loaded(self, res, cid, *, restoring=False, orig_name=None):
        from raman.imaging import fl_slots
        self._log_list.append(("apply_fl", cid, res["path"], orig_name, restoring))
        rec = fl_slots.ensure_channel(self._state.get("fl"), cid)
        rec.update(plane=res["plane"], path=res["path"], orig_name=orig_name,
                   collapse=res["collapse"], capture_field=res["capture_field"])
        return True

    def _log(self, msg, color=None):
        self._log_list.append(("log", msg, color))

    def _show_loading(self, msg):
        self._log_list.append(("show_loading", msg))

    def _hide_loading(self):
        self._log_list.append(("hide_loading",))

    def __getattr__(self, name):
        """Record any overlay refresher the driver calls. Defined via __getattr__ so the fake tracks
        the real OVERLAY_REFRESHERS list without restating it — a name added there is covered here
        automatically."""
        if name in WellSwapDriver.OVERLAY_REFRESHERS:
            return lambda: self._log_list.append(("overlay", name))
        raise AttributeError(name)


def _images_only(well_id="A3", fl=None, fl_channels=None):
    src = {"kind": "file", "bf": f"/img/{well_id}_BF.tif"}
    if fl:
        src["fl"] = fl
    if fl_channels:
        src["fl_channels"] = dict(fl_channels)
    return WellHandle(well_id, source=src)


def test_materialize_of_an_images_only_well_reads_and_applies_the_brightfield():
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))
    assert ("read_bf", "/img/A3_BF.tif", None) in log   # roi=None: the well owns its file
    assert ("apply_bf", "/img/A3_BF.tif") in log
    assert log[-1] == ("autobuild", True), "the art must be built before materialize returns"
    assert tw._state["bf_path"] == "/img/A3_BF.tif"


def test_materialize_loads_fluorescence_only_when_the_source_has_it():
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))
    assert not any(c[0] in ("read_fl", "read_fl_legacy") for c in log), "no FL in the source → no FL read"

    log2 = []
    d2 = WellSwapDriver(_FreshTW(log=log2), _FakeEW(log=log2), confirm=lambda *a, **k: True)
    d2.materialize(_images_only("A5", fl="/img/A5_FL.tif"))
    fl_calls = [c for c in log2 if c[0] in ("read_fl", "read_fl_legacy")]
    assert len(fl_calls) == 1 and fl_calls[0][1] == "/img/A5_FL.tif"
    assert fl_calls[0][2] == _BF_HW, "FL is read against the decoded bright field's shape"


def test_materialize_of_a_fresh_well_leaves_no_trace_of_the_previous_well(_app):
    """THE contamination guard. Well A1 is segmented, has nuclei, exclusions and spectra; opening
    images-only A3 must leave none of it behind. A surviving label map or {cell_id: status} would
    attribute A1's cells to A3, and an excluded cell drops its Raman from every downstream statistic
    at the ingest choke-point."""
    log = []
    tw = _FreshTW(log=log)
    s = tw._state
    s["labels"] = "A1-labels"
    s["mosaic_cells"] = [{"id": 1}, {"id": 2}]
    s["nucleus_mask"] = "A1-nuclei"
    s["nucleus_manual_mask"] = "A1-hand-drawn"
    s["nucleus_cell_status"] = {1: "has", 2: "none"}
    s["region_polys"] = [[[0, 0], [5, 5]]]
    s["landmarks"] = [{"label": "TL", "pixel": [1, 2]}]
    s["band_results"] = "A1-spectra"
    s["measured_ids"] = [1, 2]
    s["um_per_px"] = 0.31
    from raman.imaging import fl_slots
    s["fl"] = {"channels": {}, "gates": {"1": {"threshold": 5.0}}, "gate_channel": "1",
               "readout_flatfield": {}}
    fl_slots.ensure_channel(s["fl"], "1").update(plane=np.full(_BF_HW, 7.0), rot=1,
                                                 path="/img/A1_Green.tif",
                                                 capture_field={"model": "A1"})

    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))

    assert s.get("labels") is None, "well A1's label mask survived into A3"
    assert s.get("mosaic_cells") == [], "well A1's cells survived into A3"
    assert s.get("nucleus_mask") is None and s.get("nucleus_manual_mask") is None
    assert s.get("nucleus_cell_status") is None, "A1's per-cell nucleus status survived into A3"
    assert not s.get("region_polys") and not s.get("landmarks")
    assert s.get("band_results") is None, "well A1's spectra survived into A3"
    assert s.get("measured_ids") is None
    assert s.get("um_per_px") is None, "A1's calibration would misplace every A3 coordinate"
    assert fl_slots.present_cids(s.get("fl") or {}) == [], "well A1's fluorescence survived into A3"
    assert not (s.get("fl") or {}).get("gates"), "well A1's gate survived into A3"
    # ...and the new well's own image IS there.
    assert s["bf_path"] == "/img/A3_BF.tif"


def test_materialize_of_a_fresh_well_does_not_mark_the_session_dirty():
    """Materializing is not editing. Marking dirty here would make the very next well swap prompt
    about unsaved changes the operator never made — and train them to click through that prompt."""
    tw = _FreshTW()
    marked = []
    tw._state._dirty_cb = marked.append
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))
    assert marked == []


def test_materialize_of_a_crop_reads_the_parent_region_and_claims_no_landmark_frame():
    """A crop well reads its region out of the shared capture — and declares no ``crop_origin`` for it.

    Where the well sat in its parent is provenance, and it is kept as provenance: the comparison record
    carries it (``well_view.write_view_record``'s ``origin``, read from the handle's own source) and
    ``ResolvedSource.origin`` re-derives it on demand. The state key means something narrower — that
    this session's landmark PIXELS were measured in the PARENT's frame — and the export's frame
    interlock (``targeting_export.landmark_frame_block_reason``) stands its geometric check down on it.
    On this path that claim is false: the reset cleared the landmarks and the operator then places them
    by clicking THIS crop, where ``_click_landmark`` refuses a click outside the image. Declaring an
    origin here would switch the interlock off for every well opened fresh through the swap, and the
    ordinary save would persist the exemption into every reopen of it.
    """
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d._get_captures = lambda: {"cap_001": {"bf": "/img/plate_BF.tif", "fl": "/img/plate_FL.tif"}}
    d._parent_hw = lambda _src: (400, 1600)          # avoid probing a file that does not exist
    h = WellHandle("A3", source={"kind": "crop", "capture": "cap_001", "roi": [1100, 0, 400, 400]})
    d.materialize(h)

    bf_calls = [c for c in log if c[0] == "read_bf"]
    assert bf_calls and bf_calls[0][1] == "/img/plate_BF.tif", "must read the CAPTURE, not the well"
    # A non-zero `src.origin` is available here and is deliberately not written, so this goes red on a
    # re-introduced write in a way the own-files case (origin (0, 0)) could not.
    assert tw._state.get("crop_origin") is None, tw._state.get("crop_origin")


def test_materialize_of_a_crop_stores_each_colours_own_capture_model_in_its_channel_record():
    """The per-cell readouts consume these. Without them they would refit per crop, which leaves the
    between-well difference exactly as uncorrected. Each colour file carries its own illumination, so
    each colour's model must land on THAT colour: distinct sentinel models per file, so a model filed
    under the wrong colour cannot pass."""
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    blue, red = "/img/plate_Blue.tif", "/img/plate_Red.tif"
    d._get_captures = lambda: {"cap_001": {"bf": "/img/plate_BF.tif", "fl": blue,
                                           "fl_channels": {"0": blue, "2": red}}}
    d._parent_hw = lambda _src: (400, 1600)
    tw.capture_fields = {blue: {"model": "BLUE", "shape": (400, 1600), "origin": (1100, 0)},
                         red: {"model": "RED", "shape": (400, 1600), "origin": (1100, 0)}}
    d.materialize(WellHandle("A3", source={"kind": "crop", "capture": "cap_001",
                                           "roi": [1100, 0, 400, 400]}))
    fl = tw._state.get("fl")
    assert fl_slots.channel(fl, "0")["capture_field"]["model"] == "BLUE"
    assert fl_slots.channel(fl, "2")["capture_field"]["model"] == "RED"
    assert fl_slots.channel(fl, "1") is None, "no Green file, so no Green channel"
    fl_calls = [c for c in log if c[0] == "read_fl"]
    assert [c[4] for c in fl_calls] == ["blue", "red"]
    # resolve_source normalises the region to a validated tuple; every colour gets it and the parent shape.
    assert all(c[5] == (1100, 0, 400, 400) and c[6] == (400, 1600) for c in fl_calls), fl_calls
    assert "fl_capture_field" not in tw._state._extra, "the model must live in the channel record only"


def test_materialize_of_an_empty_well_clears_the_workspace_for_it():
    """An empty well is not an error — it is a well waiting for images. Materializing it means giving
    it a CLEAN workspace, so a brightfield loaded next belongs to it and not to whatever was open."""
    log = []
    tw = _FreshTW(log=log)
    tw._state["labels"] = "PREVIOUS-WELL-LABELS"
    tw._state["mosaic_cells"] = [{"id": 7}]
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("A3"))
    assert tw._state.get("labels") is None, "the previous well's labels survived into an empty well"
    assert tw._state.get("mosaic_cells") == []
    assert not any(c[0] == "read_bf" for c in log), "there is no image to read"
    assert log[-1] == ("autobuild", True), "the art must still be rebuilt for the empty well"


def test_every_colour_is_read_before_the_bright_field_or_any_colour_is_applied():
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3", fl_channels={"0": "/img/A3_Blue.tif",
                                                  "1": "/img/A3_Green.tif",
                                                  "2": "/img/A3_Red.tif"}))
    kinds = [c[0] for c in log]
    last_read = max(i for i, k in enumerate(kinds) if k == "read_fl")
    first_apply = min(i for i, k in enumerate(kinds) if k in ("apply_bf", "apply_fl"))
    assert last_read < first_apply, kinds


def test_a_colour_that_cannot_be_read_leaves_no_colour_and_no_bright_field_applied():
    """A missing Green file must not leave a well holding a bright field and half its colours while
    the active pointer still names the previous well."""
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    tw.fail_paths = {"/img/A3_Green.tif": "Green file is not the bright field's size"}
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    with pytest.raises(ValueError, match="Green file"):
        d.materialize(_images_only("A3", fl_channels={"0": "/img/A3_Blue.tif",
                                                      "1": "/img/A3_Green.tif",
                                                      "2": "/img/A3_Red.tif"}))
    assert not any(c[0] in ("apply_bf", "apply_fl") for c in log), log
    assert fl_slots.present_cids(tw._state.get("fl") or {}) == []


def test_each_colour_file_is_read_into_its_own_row_in_slot_order():
    """Given in Red, Blue order: read Blue then Red, each by its own slot's plane rule, each applied
    under its own channel id. Distinct paths per colour so a crossed binding is visible."""
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3", fl_channels={"2": "/img/A3_Red.tif", "0": "/img/A3_Blue.tif"}))
    reads = [(c[1], c[3], c[4], c[5]) for c in log if c[0] == "read_fl"]
    assert reads == [("/img/A3_Blue.tif", 0, "blue", None), ("/img/A3_Red.tif", 0, "red", None)]
    applies = [(c[1], c[2], c[3]) for c in log if c[0] == "apply_fl"]
    assert applies == [("0", "/img/A3_Blue.tif", "A3_Blue.tif"),
                       ("2", "/img/A3_Red.tif", "A3_Red.tif")]
    fl = tw._state.get("fl")
    assert fl_slots.loaded_cids(fl) == ["0", "2"]
    assert fl_slots.channel(fl, "2")["path"] == "/img/A3_Red.tif"


def test_a_legacy_single_fluorescence_file_is_read_by_the_max_merge_into_the_blue_row_and_says_so():
    """A source written before per-colour files names one ``fl`` file. It keeps the legacy max-merge
    (per-colour design decision 4: legacy inputs reproduce their numbers) and is placed in the Blue row.
    It is never read by the Blue row's plane rule."""
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A5", fl="/img/A5_FL.tif"))
    assert [c[1] for c in log if c[0] == "read_fl_legacy"] == ["/img/A5_FL.tif"]
    assert not any(c[0] == "read_fl" for c in log), "the legacy file was read by a colour row's plane rule"
    assert [(c[1], c[3]) for c in log if c[0] == "apply_fl"] == [("0", "A5_FL.tif")]
    assert fl_slots.channel(tw._state.get("fl"), "0")["collapse"] == "max"
    said = " ".join(c[1] for c in log if c[0] == "log")
    assert "A5_FL.tif" in said and "Blue row" in said, said


def test_a_legacy_capture_crop_is_read_by_the_max_merge_with_its_region_and_parent_shape():
    """A shared capture recorded before per-colour files names one ``fl`` file. Each of its wells keeps
    the max-merge, the region and the parent shape reach that reader, and the capture-scoped model lands
    in the Blue row's record — the same model the legacy build fitted on the max-merged capture."""
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    fl_file = "/img/plate_FL.tif"
    d._get_captures = lambda: {"cap_001": {"bf": "/img/plate_BF.tif", "fl": fl_file}}
    d._parent_hw = lambda _src: (400, 1600)
    tw.capture_fields = {fl_file: {"model": "LEGACY", "shape": (400, 1600), "origin": (1100, 0)}}
    d.materialize(WellHandle("A3", source={"kind": "crop", "capture": "cap_001",
                                           "roi": [1100, 0, 400, 400]}))
    assert [(c[1], c[4], c[5]) for c in log if c[0] == "read_fl_legacy"] == \
        [(fl_file, (1100, 0, 400, 400), (400, 1600))]
    assert not any(c[0] == "read_fl" for c in log)
    rec = fl_slots.channel(tw._state.get("fl"), "0")
    assert rec["collapse"] == "max" and rec["capture_field"]["model"] == "LEGACY"
    assert "fl_capture_field" not in tw._state._extra


def test_a_legacy_file_whose_stain_is_not_in_the_blue_plane_opens_in_the_blue_row_by_the_max_merge(tmp_path):
    """The REAL readers on a real file. Before per-colour files a well's one fluorescence file could carry
    its stain in any plane (an EdU export in G), and the app read it as the per-pixel max over planes.
    The Blue row's plane rule refuses that file, so reading it that way would stop an existing
    experiment's well from opening. Read by the max-merge it opens in the Blue row, holding exactly the
    numbers the legacy build held."""
    import tifffile
    from raman.imaging import fl_slots
    from raman.targeting.targeting_display import DisplayMixin
    h, w = _BF_HW
    y, x = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
    arr = np.zeros((h, w, 3), np.uint16)
    arr[..., 1] = (3000 + 31 * y + 7 * x).astype(np.uint16)       # the stain, in the GREEN plane
    arr[:, w // 2:, 0] = 4000                                      # Red above Green on the right half
    path = str(tmp_path / "A5_FL.tif")
    tifffile.imwrite(path, arr, photometric="rgb")
    want = arr.max(axis=2)
    assert not any(np.array_equal(want, arr[..., i]) for i in range(3)), \
        "premise: the per-pixel max is not any single plane, so a plane read cannot pass"
    with pytest.raises(ValueError, match="load it into the Green row"):
        DisplayMixin._read_fl_channel(None, path, _BF_HW, 0, "blue")   # premise: the plane rule refuses it

    log = []
    tw = _FreshTW(log=log)
    for name in ("_read_fl_arrays", "_read_fl_channel", "_read_fl_channel_legacy"):
        setattr(tw, name, types.MethodType(getattr(DisplayMixin, name), tw))
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A5", fl=path))
    fl = tw._state.get("fl")
    assert fl_slots.loaded_cids(fl) == ["0"], "the legacy file did not open into the Blue row"
    rec = fl_slots.channel(fl, "0")
    assert rec["collapse"] == "max"
    assert rec["plane"].dtype == want.dtype and np.array_equal(rec["plane"], want), \
        "the Blue row does not hold the per-pixel max over the file's planes"
    said = " ".join(c[1] for c in log if c[0] == "log")
    assert "A5_FL.tif" in said and "Blue row" in said, said


def test_a_colour_map_wins_over_the_legacy_single_file():
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A5", fl="/img/A5_FL.tif", fl_channels={"1": "/img/A5_Green.tif"}))
    assert [c[1] for c in log if c[0] == "read_fl"] == ["/img/A5_Green.tif"]
    assert not any(c[0] == "read_fl_legacy" for c in log), "the legacy file was read as well"


def test_a_colour_the_applier_refuses_fails_the_swap_loudly():
    """The per-colour applier returns True or raises (Section 2a); a False would be a contract break and
    fails the swap loudly. Kept as a defensive check: a silently missing colour is the worse outcome."""
    tw = _FreshTW()
    tw._apply_fl_channel_loaded = lambda res, cid, **kw: False
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    with pytest.raises(RuntimeError, match="Blue"):
        d.materialize(_images_only("A3", fl_channels={"0": "/img/A3_Blue.tif"}))


def test_a_colour_the_applier_raises_on_fails_the_swap_with_that_reason():
    """The real failure mode of the applier: it raises (for example on a size it cannot place). The swap
    must surface that reason, not swallow it and open the well without the colour."""
    tw = _FreshTW()

    def _raise(res, cid, **kw):
        raise ValueError("dims")

    tw._apply_fl_channel_loaded = _raise
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    with pytest.raises(ValueError, match="dims"):
        d.materialize(_images_only("A3", fl_channels={"0": "/img/A3_Blue.tif"}))


# The VERIFIED leak this build closes (per-colour design §4.2, §8 defect 1): the capture-scoped
# illumination model used to live in the un-routed state key "fl_capture_field", which
# reset_well_state never clears, so opening crop well A1 and then a well without fluorescence left
# A1's model in place for the next Compute Per-Cell Readouts, with provenance claiming scope 'capture'.


def test_the_capture_model_does_not_survive_reset_well_state():
    from raman.core import app_state as _as
    from raman.imaging import fl_slots
    state = _as.AppState()
    state.setdefault("fl", _as.FLState.new_state_dict())
    fl_slots.ensure_channel(state.get("fl"), "1").update(plane=np.ones(_BF_HW, np.float32),
                                                         capture_field={"model": "WELL-A1"})
    _as.reset_well_state(state)
    state.setdefault("fl", _as.FLState.new_state_dict())
    assert fl_slots.present_cids(state.get("fl")) == []
    assert not any((r or {}).get("capture_field")
                   for r in fl_slots.channels(state.get("fl")).values())
    assert "fl_capture_field" not in state._extra


def test_a_swap_to_a_well_without_fluorescence_carries_no_capture_model():
    from raman.imaging import fl_slots
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    blue = "/img/plate_Blue.tif"
    d._get_captures = lambda: {"cap_001": {"bf": "/img/plate_BF.tif", "fl_channels": {"0": blue}}}
    d._parent_hw = lambda _src: (400, 1600)
    tw.capture_fields = {blue: {"model": "WELL-A1", "shape": (400, 1600), "origin": (0, 0)}}
    d.materialize(WellHandle("A1", source={"kind": "crop", "capture": "cap_001",
                                           "roi": [0, 0, 400, 400]}))
    assert fl_slots.channel(tw._state.get("fl"), "0")["capture_field"]["model"] == "WELL-A1", \
        "premise: well A1 really had a capture model"

    d.materialize(_images_only("B1"))                   # the next well has no fluorescence at all
    fl = tw._state.get("fl") or {}
    assert fl_slots.present_cids(fl) == [], "well A1's colour survived into B1"
    assert not any((r or {}).get("capture_field") for r in fl_slots.channels(fl).values())
    assert "fl_capture_field" not in tw._state._extra, "a well-independent capture model came back"


def test_a_swap_repaints_every_fluorescence_row_and_the_targeting_gate_menu():
    """Per-colour rows carry Remove and Gate buttons. A swap into a well without fluorescence that left
    the previous well's rows on screen would offer a Remove or a Gate acting on the new well's state."""
    for name in ("_refresh_fl_status", "_rebuild_fl_rows", "_reset_fl_controls",
                 "_refresh_gate_channel_combo"):
        assert name in WellSwapDriver.OVERLAY_REFRESHERS, name
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("B2"))
    assert {"_rebuild_fl_rows", "_reset_fl_controls",
            "_refresh_gate_channel_combo"} <= _overlays_called(log)


# --------------------------------------------------------------------------------------------------
# The pumped save-wait (Herb's Q3).
# --------------------------------------------------------------------------------------------------


def test_wait_for_save_pumps_the_event_loop_until_saving_clears(_app):
    """A queued clear of _saving only fires if the wait PUMPS the event loop. A blocking sleep would
    never see it and would time out — so a True return within the budget PROVES the pump."""
    from qtpy.QtCore import QTimer
    tw = _FakeTW({"_saving": True})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    # Clear _saving from a QUEUED main-thread callback 50 ms in — reachable only via processEvents.
    QTimer.singleShot(50, lambda: tw._state.__setitem__("_saving", False))
    assert d.wait_for_save(3.0) is True             # settled quickly because the loop was pumped
    assert tw._state["_saving"] is False


def test_wait_for_save_times_out_and_returns_false_without_hanging(_app):
    tw = _FakeTW({"_saving": True})                 # never clears
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    import time
    t0 = time.perf_counter()
    ok = d.wait_for_save(0.2)
    elapsed = time.perf_counter() - t0
    assert ok is False                              # timed out → caller aborts the swap
    assert elapsed < 2.0                            # bounded — did not hang


def test_wait_for_save_is_immediate_when_not_saving(_app):
    tw = _FakeTW({"_saving": False})
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True)
    assert d.wait_for_save(5.0) is True


class TestWaitUntilSaved:
    """``well_swap.wait_until_saved`` — New Experiment's wait for the old work's save (spec 2026-10-20 §3.2 steps
    2-3; Herb: "wait until it's done"): no time limit, a Cancel button, and never the save's own Busy.

    Each test reads the dialog it built through a ``make_progress`` recorder, never ``topLevelWidgets()``,
    which holds closed dialogs from earlier tests until some later event loop deletes them. Each arms a
    ``threading.Timer`` watchdog that clears ``_saving`` after 5 s: it runs off the Qt thread, so it ends even a
    wait that stopped pumping events, and a test that needed it fails."""

    LABEL = "Saving A5 before starting the new experiment…"

    @staticmethod
    def _rig(monkeypatch, saving=True):
        from raman.app import dialogs
        from raman.core.app_state import AppState
        st = AppState()
        st["_saving"] = saving
        tw = _FakeTW(st)
        made, cancel_spy = [], []
        real = dialogs.make_progress

        def _recording(*a, **k):
            dlg = real(*a, **k)
            dlg.canceled.connect(lambda: cancel_spy.append(1))
            made.append(dlg)
            return dlg
        monkeypatch.setattr(dialogs, "make_progress", _recording)
        return tw, st, made, cancel_spy

    @staticmethod
    def _watched(st, fired):
        wd = threading.Timer(5.0, lambda: (fired.append("thread"), st.__setitem__("_saving", False)))
        wd.daemon = True
        wd.start()
        return wd

    @staticmethod
    def _clear_at(ms, st, fired):
        from qtpy.QtCore import QTimer
        QTimer.singleShot(ms, lambda: (fired.append("qt"), st.__setitem__("_saving", False)))

    def test_nothing_being_written_returns_at_once_without_a_dialog(self, _app, monkeypatch):
        from raman.app import dialogs, well_swap
        tw, _st, _made, _spy = self._rig(monkeypatch, saving=False)
        monkeypatch.setattr(dialogs, "make_progress",
                            lambda *a, **k: pytest.fail("built a dialog with nothing being written"))
        assert well_swap.wait_until_saved(tw, self.LABEL) is True
        assert tw._log == []

    def test_waits_past_any_old_limit_until_the_save_lands(self, _app, monkeypatch):
        import ast
        import inspect
        import time
        from raman.app import well_swap
        from raman.session import experiment as exp_mod
        tw, st, _made, _spy = self._rig(monkeypatch)
        monkeypatch.setattr(well_swap, "SAVE_BEFORE_SWAP_TIMEOUT_S", 0.05)
        monkeypatch.setattr(exp_mod, "SWAP_SAVE_TIMEOUT_S", 0.05)
        monkeypatch.setattr(well_swap, "_wait_for_save", lambda *a, **k: pytest.fail("used Open's 30 s wait"))
        fired = []
        self._clear_at(400, st, fired)
        wd = self._watched(st, fired)
        try:
            t0 = time.perf_counter()
            ok = well_swap.wait_until_saved(tw, self.LABEL, poll_ms=1)    # ~400 polls: a poll-count cap shows
            elapsed, saving_on_return = time.perf_counter() - t0, st["_saving"]
        finally:
            wd.cancel()
        assert ok is True and saving_on_return is False
        assert elapsed >= 0.35, elapsed
        assert fired == ["qt"], fired
        assert "timeout" not in inspect.signature(well_swap.wait_until_saved).parameters
        # A heuristic, docstring left out: a cap written as a bare wall-clock literal cannot be disproved here.
        fn = ast.parse(inspect.getsource(well_swap.wait_until_saved)).body[0]
        if isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], "value", None), ast.Constant):
            fn.body = fn.body[1:]
        code = ast.unparse(fn)
        for cap in ("SAVE_BEFORE_SWAP_TIMEOUT_S", "QElapsedTimer", "singleShot("):
            assert cap not in code, cap

    def test_cancel_returns_false_and_the_save_goes_on(self, _app, monkeypatch):
        from qtpy.QtCore import QTimer
        from qtpy.QtWidgets import QPushButton
        from raman.app import well_swap
        tw, st, made, _spy = self._rig(monkeypatch)
        fired = []
        QTimer.singleShot(200, lambda: made[0].findChild(QPushButton).click())
        wd = self._watched(st, fired)
        try:
            ok = well_swap.wait_until_saved(tw, self.LABEL)
            still_saving = st["_saving"]
        finally:
            wd.cancel()
            st["_saving"] = False
        assert ok is False
        assert still_saving is True, "Cancel stops the WAIT; the save itself goes on"
        assert "thread" not in fired

    def test_a_landed_save_is_not_read_as_a_cancel(self, _app, monkeypatch):
        """``close()`` emits ``canceled``; only the no-argument disconnect before it keeps that from reaching
        anything connected. This holds however the result is computed."""
        from raman.app import well_swap
        tw, st, _made, cancel_spy = self._rig(monkeypatch)
        fired = []
        self._clear_at(200, st, fired)
        wd = self._watched(st, fired)
        try:
            ok = well_swap.wait_until_saved(tw, self.LABEL)
        finally:
            wd.cancel()
        assert ok is True
        assert cancel_spy == [], "the dialog's close after a landing must not read as Cancel"
        assert fired == ["qt"]

    def test_the_saves_own_busy_is_left_alone(self, _app, monkeypatch):
        from raman.app import well_swap
        tw, st, _made, _spy = self._rig(monkeypatch)
        fired = []
        self._clear_at(150, st, fired)
        wd = self._watched(st, fired)
        try:
            assert well_swap.wait_until_saved(tw, self.LABEL) is True
        finally:
            wd.cancel()
        assert ("hide_loading",) not in tw._log and not any(e[0] == "show_loading" for e in tw._log), tw._log

    def test_the_label_is_the_sentence_as_written(self, _app, monkeypatch):
        from qtpy.QtCore import QTimer
        from raman.app import well_swap
        tw, st, made, _spy = self._rig(monkeypatch)
        seen, fired = [], []
        QTimer.singleShot(100, lambda: seen.append(made[0].labelText()))
        self._clear_at(250, st, fired)
        wd = self._watched(st, fired)
        try:
            assert well_swap.wait_until_saved(tw, self.LABEL) is True
        finally:
            wd.cancel()
        assert seen == [self.LABEL], seen


# --------------------------------------------------------------------------------------------------
# Real-ExploreWindow integration (offscreen).
# --------------------------------------------------------------------------------------------------


class _Bridge:
    def __init__(self, state):
        self._state = state
    @property
    def state(self):
        return self._state
    def export_targets(self):
        return "ok"


def _real_ew(state):
    """A real offscreen ExploreWindow whose bridge wraps `state` (BY REFERENCE — mutating `state`
    changes what the window rebuilds from). Returns the built ExploreWindow."""
    ew = explore_window.ExploreWindow(
        cfg={},
        viewer=MagicMock(),
        cluster_palette=[(0.1, 0.2, 0.3, 1.0), (0.4, 0.5, 0.6, 1.0), (0.7, 0.8, 0.9, 1.0)],
        explore_ops={},
        precompute_embeddings=MagicMock(),
        targeting_bridge=_Bridge(state),
        targeting_shared={},
    )
    ew.open()
    return ew


def _state_A():
    """Two cells (ids 1,2), token 'tok-A'. Mirrors test_explore_window._two_round_state."""
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    r1 = merge_band_results(["A"], reader=lambda p: ({"c1_p0": np.ones(64)}, wn)).with_round("r1")
    merged = merge_band_results(
        ["B"], reader=lambda p: ({"c2_p0": np.full(64, 2.0)}, wn), seed=r1).with_round("r2")
    return {"band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
            "labels": np.array([[1, 2], [0, 0]], dtype=np.int32),
            "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-A",
            "subtract_background": False}


def _state_B():
    """A DIFFERENT well: one cell (id 5), token 'tok-B' — so a swap must rebuild AND the ids differ
    from A (a bleed would show A's {1,2})."""
    from raman.session.pointlist_results import merge_band_results
    wn = np.linspace(600.0, 1800.0, 64)
    merged = merge_band_results(
        ["Bpath"], reader=lambda p: ({"c5_p0": np.full(64, 5.0)}, wn)).with_round("rB")
    return {"band_results": merged, "bf_img": np.zeros((2, 2), dtype=float),
            "labels": np.array([[5, 0], [0, 0]], dtype=np.int32),
            "um_per_px": 1.0, "mosaic_cells": [], "band_results_token": "tok-B",
            "subtract_background": False}


class _SwapTW:
    """A TargetingWindow stand-in whose _load_session_path mimics production: replace the shared bridge
    state with the destination well's state, then kick the ASYNC autobuild (as _restore_display does)."""

    def __init__(self, ew, shared, path_map):
        self._ew = ew
        self._state = shared            # the SAME dict the ExploreWindow bridge wraps
        self._map = path_map            # {bundle_path: independent state dict}

    def _file_exists(self, path):
        """Its bundles are the keys of the map, not files on disk."""
        return path in self._map

    def _load_session_path(self, path):
        self._state.clear()
        self._state.update(self._map[path])
        self._ew._maybe_autobuild()     # async kick (production _restore_display:666)
        return {"path": path}

    def _show_loading(self, msg):
        pass

    def _hide_loading(self):
        pass


def test_materialize_builds_dest_art_before_restore_which_survives_async_apply(_app):
    """BLOCKER-FIX A, exercised ASYNC (the sync path can't catch it). Drive the real adapter where
    _load_session_path kicks an async band-build whose _apply WIPES groups. After materialize() returns,
    the dest art must already be built (forced-sync rebuild), and a restore done next must SURVIVE the
    trailing async _apply. Removing _force_sync_rebuild makes this RED (built_from stays stale AND the
    async _apply wipes the restored groups)."""
    from qtpy.QtTest import QTest
    from raman.core import qt_worker

    a, b = _state_A(), _state_B()
    shared = dict(a)                            # bridge starts on A (an independent dict)
    ew = _real_ew(shared)
    ew._build_from_band_results(sync=True)      # WARM numba on the MAIN thread + build A
    assert ew._art.get("built_from") is not None
    ew._groups.update({1: "live"})              # well-A named group, to be captured/restored
    snap = ew.capture_transient_state()

    tw = _SwapTW(ew, shared, {"/a.zip": a, "/b.zip": b})
    d = WellSwapDriver(tw, ew, confirm=lambda *aa, **kk: True)

    prev = qt_worker.set_synchronous(False)     # force ASYNC so the trailing _apply is a real hazard
    try:
        d.materialize(WellHandle("B1", bundle_path="/b.zip"))   # async kick + forced sync rebuild
        # Post-condition of materialize(): the destination well's art is fully built on return.
        from raman.analysis.build_recipe import recipe_from_explore_state
        assert ew._art.get("built_from") == recipe_from_explore_state(
            ew._targeting_bridge.state, ew._cfg).signature()
        assert set(int(i) for i in ew._art["ids"]) == {5}       # it is B's art, not A's
        assert ew._groups == {}                 # the sync rebuild's _apply wiped groups (expected)
        d.restore(snap)                         # restore well-A groups onto the built dest art
        assert ew._groups == {1: "live"}
        # Now let the STALE async build's _apply fire; it must be a no-op (superseded), so groups SURVIVE.
        for _ in range(120):
            QTest.qWait(20)
            if not ew._build_busy["on"]:
                # give the queued stale _apply a couple more spins to deliver
                QTest.qWait(40)
                break
        assert ew._groups == {1: "live"}, "trailing async _apply wiped restored groups — BLOCKER-FIX A regressed"
    finally:
        qt_worker.set_synchronous(prev)
        QTest.qWait(50)


def test_offscreen_swap_round_trip_no_bleed_and_restores_groups(_app):
    """Task 5 correctness proof at the real-window altitude (sync compute, conftest default): load A,
    set named groups on A, swap to B (assert B's ids + NO A bleed), swap back to A (assert A's groups
    restored)."""
    a, b = _state_A(), _state_B()
    path_map = {"/a.zip": _state_A(), "/b.zip": _state_B()}   # independent per-well snapshots
    shared = dict(a)
    ew = _real_ew(shared)
    ew._build_from_band_results(sync=True)                     # build A
    ew._groups.update({1: "live"})                             # a named group on A

    e = new_experiment("swap", experiment_id="exp-swap")
    e.add_well(WellHandle("A1", bundle_path="/a.zip")); e.set_active("A1")
    e.add_well(WellHandle("B1", bundle_path="/b.zip"))
    tw = _SwapTW(ew, shared, path_map)
    d = WellSwapDriver(tw, ew, confirm=lambda *aa, **kk: True)

    # A -> B
    r1 = swap_active(e, "B1", d)
    assert r1 is not None and e.active_well_id == "B1"
    assert set(int(i) for i in ew._art["ids"]) == {5}, "swap landed on B's cells"
    assert ew._groups == {}, "no A-group bleed onto B"
    assert e.well("A1").handle_transient is not None          # A's state snapshotted on its handle

    # B -> A (swap-back restores A's named groups)
    r2 = swap_active(e, "A1", d)
    assert r2 is not None and e.active_well_id == "A1"
    assert set(int(i) for i in ew._art["ids"]) == {1, 2}, "swap-back landed on A's cells"
    assert ew._groups == {1: "live"}, "A's named groups restored on swap-back"


# --------------------------------------------------------------------------------------------------
# The Remove Debris background run (targeting_gating._on_remove_debris, group "debris_filter").
#
# Its on_done EXCLUDES cells in the ACTIVE well's own _state, audits one row per cell and marks the
# session dirty, and a whole-slide pass is 73 s of numpy — long enough for the operator to click
# another well while it runs. An excluded cell's Raman leaves the point list and every statistic, so a
# result applied after the active well moved would remove objects the rule never looked at.
# --------------------------------------------------------------------------------------------------

_DEBRIS_POLICY = {"rule": "debris/1", "min_area_px": 517, "dark_p05": 0.70,
                  "validated_um_per_px": 0.933, "max_window_px": 4_000_000,
                  "max_object_px": 500_000}
_DEBRIS_VERDICTS = {2: {"area_px": 300, "p05_d": 0.93}}          # object 2 is debris, object 1 is not


def _debris_cells(well):
    """Two segmented objects, tagged with the well they belong to.

    Their IDENTITY — the ``(id, x, y, area_px)`` tuple ``_on_remove_debris`` compares to decide whether
    its verdicts still name the same cells — is deliberately the SAME in either well, and the ``well``
    key, which that check does not look at, is what tells them apart here. That check was written
    against a re-segmentation, a cell edit or another image being loaded (see its docstring), and
    nothing in a swap makes two wells' objects differ in those four numbers: it is a guard about CELLS,
    not about WELLS, so it is not what keeps well A's verdicts off well B's objects.
    """
    return [{"id": 1, "x": 10.0, "y": 10.0, "area_px": 900, "well": well,
             "outline": [[9.0, 9.0], [11.0, 9.0], [11.0, 11.0]]},
            {"id": 2, "x": 20.0, "y": 20.0, "area_px": 300, "well": well,
             "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]]}]


class _BlockedRule:
    """The debris rule, held mid-run. ``started`` is set once the worker thread is inside it, and
    ``release()`` lets it hand back its verdicts — so a test can act (swap wells) at a moment when a
    real 73 s pass would still be running, and only then let the result arrive.

    It RECORDS what the ``cancelled`` probe said in ``saw_cancelled`` but deliberately does not obey
    it. The real driver obeys and stops at its next detection — but a run whose numpy has already
    finished, or whose result is already on the queued hop to the main thread, cannot notice a later
    cancel. That is the worst case a swap has to survive, and the one qt_worker's callback suppression
    is there to cover, so this rule hands its verdicts back either way.
    """

    def __init__(self, verdicts, policy):
        self._verdicts = verdicts
        self._policy = policy
        self.started = threading.Event()
        self._release = threading.Event()
        self.saw_cancelled = None        # what the task's own flag said by the time the pass ended

    def __call__(self, snapshot, bf, shapes=None, um_per_px=None, progress=None, cancelled=None,
                 **_kw):
        self.started.set()
        assert self._release.wait(20.0), "the test never released the rule"
        self.saw_cancelled = bool(cancelled is not None and cancelled())
        return {"verdicts": dict(self._verdicts), "policy": dict(self._policy),
                "refused": [], "cancelled": False}

    def release(self):
        self._release.set()


def _debris_tw(cells, dest_cells=None, *, wells=None):
    """A TargetingWindow stand-in that runs the REAL Remove Debris handler over a shared ``_state``,
    with every repaint/audit/dirty call recorded by MagicMock (the pattern
    ``test_debris_gating._remove_ns`` uses). Its ``_load_session_path`` does to the state this test
    watches what production's does: it replaces the active well's cells with the destination well's.

    ``wells=(from_id, to_id)`` also publishes the ACTIVE-WELL POINTER the app keeps in the state,
    pointing at the outgoing well now and re-pointed by the load — which is what ``_open_well`` does
    with ``_publish_title_context`` the moment ``swap_active`` returns. Left out, the pointer is absent
    and the handler's ``for_well`` stamp is inert, so a test can isolate the quiesce layer."""
    from raman.targeting.targeting_gating import GatingMixin
    ns = MagicMock()
    # A pixel size, because the handler refuses a slide without one: the rule removes objects below
    # 450 um^2 and that cutoff cannot be turned into pixels on a capture whose pixels have no size
    # (test_debris_gating pins the refusal). 0.933 is the scale the rule was validated at.
    ns._state = {"mosaic_cells": cells, "bf_img": np.zeros((40, 40), np.uint16),
                 "slide_region_wells": {}, "um_per_px": 0.933}
    if wells:
        ns._state["active_well_id"] = wells[0]
    ns._on_remove_debris = types.MethodType(GatingMixin._on_remove_debris, ns)
    # The REAL cancel route too, because that is what the swap reaches now: a bare MagicMock here would
    # make ``quiesce_workers`` cancel NOTHING, and the quiesce test below would pass on a swap that
    # never stopped the pass. Its progress-bar call lands on the MagicMock, which is the panel's job.
    ns.cancel_debris_run = types.MethodType(GatingMixin.cancel_debris_run, ns)
    # ...and the ONE EXIT every refusal and every discarded pass returns through, for the same reason
    # ``test_debris_gating._remove_ns`` binds it: a MagicMock here answers the call and writes nothing, so
    # a discarded pass logs NOTHING and this file's "the result reached the window" assertion has no
    # evidence left to read. (Measured 2026-09-28: green at 13c456b, red from 3a65e44, which moved the
    # three discard branches onto this exit — a regression this fixture hid from the branch that made it.)
    # Its three sinks stay mocks, which is what the assertions count.
    ns._debris_refused = types.MethodType(GatingMixin._debris_refused, ns)
    ns._debris_pass_running = types.MethodType(GatingMixin._debris_pass_running, ns)
    if dest_cells is not None:
        def _load(_path):
            ns._state["mosaic_cells"] = dest_cells
            if wells:
                ns._state["active_well_id"] = wells[1]
        ns._load_session_path = _load
    return ns


def _run_debris_async(ns, rule, monkeypatch, *, between=None):
    """Start the real handler through the real ``qt_worker`` in ASYNC mode, run ``between()`` while the
    rule is held mid-pass, then release it and wait for the task to LEAVE qt_worker's live set.

    A task leaves that set only in ``_deliver_terminal``, which runs for a cancelled task too, so the
    wait proves the main-thread hop really happened — an assertion made after it cannot pass merely
    because the result never arrived."""
    from raman.core import qt_worker as _qw
    from raman.core.qt_wait import in_flight_task_names, wait_for
    from raman.imaging import debris_filter as _dbf

    monkeypatch.setattr(_dbf, "classify_cells", rule)
    prev = _qw.set_synchronous(False)         # a genuine queued main-thread callback, not an inline one
    try:
        ns._on_remove_debris()
        assert wait_for(rule.started.is_set, 10.0), "the rule never started on the worker thread"
        if between is not None:
            between()
        rule.release()
        assert wait_for(lambda: "debris_filter" not in in_flight_task_names(), 10.0), \
            "the debris task never delivered its terminal callback"
    finally:
        _qw.set_synchronous(prev)


def test_the_debris_rules_verdicts_DO_land_when_no_swap_intervenes(_app, monkeypatch):
    """The control for the swap test below, in the same async harness. Without it, a result that never
    arrived at all — a harness that dropped the callback, a rule that was never called — would read
    exactly like a swap that protected the new well.

    It is also the uncancelled arm of the TASK-HANDLE proof, which only the REAL ``run_task`` can show:
    ``qt_worker._call_fn`` hands the handle over only to a work function with a required positional
    parameter, so a ``def _compute(task=None)`` is called with none and its ``cancelled`` probe is then
    a constant ``False`` — a 73 s pass that cannot be stopped. Here the flag is clear and the rule saw
    it clear; the cancelled arm is the quiesce test below. The debris file's own tests cannot see either,
    because a fake ``run_task`` there calls the work itself."""
    cells = _debris_cells("A1")
    ns = _debris_tw(cells)
    rule = _BlockedRule(_DEBRIS_VERDICTS, _DEBRIS_POLICY)
    _run_debris_async(ns, rule, monkeypatch)
    assert cells[1]["excluded"] is True and cells[1]["excl_reason"] == "debris"
    assert cells[0].get("excluded") is not True, "object 1 was not judged debris"
    assert ns._mark_dirty.call_count == 1 and ns._append_exclusion_logs.call_count == 1
    assert rule.saw_cancelled is False, "control: nothing cancelled this run"


def _debris_touches(ns):
    """Every window call the debris run's completion would make, counted. Snapshotted right after the
    swap and compared after the result arrives, so only a LATE touch moves a number."""
    return {name: getattr(ns, name).call_count for name in (
        "_mark_dirty", "_append_exclusion_logs", "_show_mosaic_cells", "_refresh_cov_counts",
        "_log")}


def test_a_debris_result_that_arrives_after_a_swap_does_not_land_on_the_new_well(_app, monkeypatch):
    """C3 for the debris rule, proved on the real path: the real handler, the real ``qt_worker`` in
    ASYNC mode (so the callback is a genuine queued main-thread hop), a real ``swap_active`` through the
    real ``WellSwapDriver``, and the rule held mid-pass so its result arrives strictly AFTER the swap.

    Nothing of the run may touch well B: no object excluded, no audit row, no dirty mark, no repaint, no
    log line. Well B's objects share well A's cell identities on purpose (see ``_debris_cells``), so the
    handler's own "did the cells change?" check cannot be what makes this pass.

    LAYER 1 IN ISOLATION: no active-well pointer is published into the state here, so the handler's
    ``for_well`` stamp is inert and what is being proved is the QUIESCE. The stamp's own layer — the one
    that holds for a route that never cancels the group at all — is the test below it.

    It is also the CANCELLED arm of the task-handle proof: the rule records what the task's own flag
    said by the time its pass ended, and that flag is the only thing that can stop the numpy driver
    mid-slide. A ``def _compute(task=None)`` gets no handle from ``qt_worker._call_fn``, and its probe
    is then a constant ``False`` — the swap would suppress the callback but the 73 s pass would run on.
    """
    cells, dest = _debris_cells("A1"), _debris_cells("B1")
    ns = _debris_tw(cells, dest_cells=dest)
    d = WellSwapDriver(ns, _FakeEW(), confirm=lambda *a, **k: True)
    e = new_experiment("swap", experiment_id="exp-debris")
    e.add_well(WellHandle("A1", bundle_path="/a.zip")); e.set_active("A1")
    e.add_well(WellHandle("B1", bundle_path="/b.zip"))
    seen = {}

    def _swap():
        assert swap_active(e, "B1", d) is not None and e.active_well_id == "B1"
        assert ns._state["mosaic_cells"] is dest, "premise: the swap put well B's objects in the state"
        seen["after_swap"] = _debris_touches(ns)

    rule = _BlockedRule(_DEBRIS_VERDICTS, _DEBRIS_POLICY)
    _run_debris_async(ns, rule, monkeypatch, between=_swap)

    assert rule.saw_cancelled is True, \
        "the rule got no live task handle, so a swap cannot stop the pass at its next detection"
    assert [c for c in dest if c.get("excluded")] == [], \
        "well A's debris verdicts excluded well B's objects"
    assert not any("debris" in str(c.get("excl_reason")) for c in dest)
    assert _debris_touches(ns) == seen["after_swap"], (
        "the debris run reached the window AFTER the swap: "
        f"{seen['after_swap']} → {_debris_touches(ns)}")
    # ...and well A's own objects were left alone too: the verdicts of a stopped pass are not applied
    # anywhere, so pressing Remove Debris again on well A is a clean, complete pass.
    assert [c for c in cells if c.get("excluded")] == []


def test_a_debris_result_does_not_land_on_the_new_well_even_when_nothing_quiesced_it(_app, monkeypatch):
    """LAYER 2, on the same real async path: the well moves and the run is NOT cancelled, so its result
    really does arrive at the window with well B resident — and the handler's ``for_well`` stamp is what
    keeps the verdicts off well B's objects.

    This is not a hypothetical route. ``quiesce_workers`` is the only thing that cancels this group, so
    anything else that changes the resident well leaves the run alive: File ▸ Open session
    (``_load_session`` → ``_apply_session``), ``_materialize_fresh_well`` reached from elsewhere, or a
    route added later — the same argument ``test_stale_segmentation_guard`` makes for stamping a
    segmentation result rather than only refusing the swap. Modelled here by stubbing out the window's
    ``cancel_debris_run`` — the one route through which a swap stops this group — while the real
    ``swap_active`` runs.

    What layer 2 does and does not cover, stated so the two are not confused: NO DATA CHANGE lands on
    well B — no object excluded, no audit row into well B's ``exclusions_log.csv``, no dirty mark, no
    repaint. The result itself DOES arrive, and the assertion that the window was told about it requires
    that: it is what proves the result was delivered rather than quietly dropped, and it is also exactly
    why the quiesce (layer 1) exists.
    """
    from raman.core.qt_wait import in_flight_task_names
    cells, dest = _debris_cells("A1"), _debris_cells("B1")
    ns = _debris_tw(cells, dest_cells=dest, wells=("A1", "B1"))
    ns.cancel_debris_run = lambda: None          # the route that would have stopped it: gone
    assert "debris_filter" not in WellSwapDriver.CANCEL_GROUPS, \
        "premise: the swap reaches this group only through cancel_debris_run"
    d = WellSwapDriver(ns, _FakeEW(), confirm=lambda *a, **k: True)
    e = new_experiment("swap", experiment_id="exp-debris-stamp")
    e.add_well(WellHandle("A1", bundle_path="/a.zip")); e.set_active("A1")
    e.add_well(WellHandle("B1", bundle_path="/b.zip"))
    seen = {}

    def _swap():
        assert swap_active(e, "B1", d) is not None and e.active_well_id == "B1"
        assert ns._state["mosaic_cells"] is dest, "premise: the swap put well B's objects in the state"
        assert ns._state["active_well_id"] == "B1", "premise: the active-well pointer moved with it"
        # Premise: the pass is still alive, so its result really will be delivered — which the assertion
        # that the window was told below turns into a fact, since qt_worker suppresses every terminal
        # callback for a task that WAS cancelled.
        assert "debris_filter" in in_flight_task_names(), "premise: the run was not stopped"
        seen["after_swap"] = _debris_touches(ns)

    rule = _BlockedRule(_DEBRIS_VERDICTS, _DEBRIS_POLICY)
    _run_debris_async(ns, rule, monkeypatch, between=_swap)

    assert rule.saw_cancelled is False, "premise: nothing on this route stopped the pass"
    assert ns._log.call_count > seen["after_swap"]["_log"], \
        "the result never reached the window, so this proves nothing about the stamp"
    assert [c for c in dest if c.get("excluded")] == [], \
        "well A's debris verdicts excluded well B's objects"
    assert [c for c in cells if c.get("excluded")] == [], "and were not applied to well A behind its back"
    for name in ("_mark_dirty", "_append_exclusion_logs", "_show_mosaic_cells", "_refresh_cov_counts"):
        assert _debris_touches(ns)[name] == seen["after_swap"][name], \
            f"{name} ran on well B's state after the swap"
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "A1" in said and "B1" in said, \
        f"the operator was not told which well the discarded verdicts belonged to: {said!r}"


def test_the_swap_driver_cancels_THE_group_the_debris_run_is_dispatched_under(monkeypatch):
    """Anti-drift for the name the behavioural test above depends on: the group the handler dispatches
    under is the group the swap's route actually cancels. ``quiesce_workers`` cancels defensively (a
    worker that cannot be quiesced must not abort a swap), so a second spelling on either side would be
    swallowed and the test above would then be proving that a cancel which never happened protected the
    new well.

    The route is now the indirection, not the list: ``cancel_debris_run`` also takes the pass's own
    progress bar down, which a bare ``cancel_group`` cannot (a cancelled task delivers no terminal
    callback). So the name is pinned where it is spelled — inside that method."""
    from raman.core import qt_worker as qw
    from raman.targeting import targeting_gating as tg
    assert tg._DEBRIS_GROUP in WellSwapDriver.QUIESCED_GROUPS, \
        "the swap claims to quiesce no group the Remove Debris pass actually runs under"
    assert tg._DEBRIS_GROUP not in WellSwapDriver.CANCEL_GROUPS, \
        "a bare cancel_group here would strand the Remove Debris progress bar"
    seen = []
    monkeypatch.setattr(qw, "cancel_group", lambda g: seen.append(g) or None)
    ns = MagicMock()
    ns.cancel_debris_run = types.MethodType(tg.GatingMixin.cancel_debris_run, ns)
    ns.cancel_debris_run()
    assert seen == [tg._DEBRIS_GROUP], f"the swap's route cancels another group: {seen}"


# --------------------------------------------------------------------------------------------------
# Worker-quiesce guard test (anti-drift): every worker group is quiesced by the adapter, and every
# un-grouped run_task worker that could write savable _state/_art is classified swap-safe.
# --------------------------------------------------------------------------------------------------

_CALL_RE = re.compile(r"(?:run_task|run_in_thread)\s*\(")
#: ``name=`` / ``group=`` in either form the codebase writes them: a string literal, or a bare
#: identifier naming a module-level constant. Group 1 is the literal, group 2 the identifier.
_NAME_RE = re.compile(r"""name\s*=\s*(?:["']([\w\-]+)["']|([A-Za-z_]\w*))""")
_GROUP_RE = re.compile(r"""group\s*=\s*(?:["']([\w\-]+)["']|([A-Za-z_]\w*))""")
#: A module-level ``_SOME_CONST = "literal"`` — what a ``group=_SOME_CONST`` resolves against.
_CONST_RE = re.compile(r"""^(_?[A-Za-z]\w*)\s*=\s*["']([\w\-]+)["']\s*(?:#.*)?$""", re.M)
# qt_worker.py DEFINES run_task/run_in_thread (and re-calls run_task internally) — it is the framework,
# not a call-site that writes provenance; exclude it from the scan.
_SKIP = {"qt_worker.py"}


def _resolved(match, consts):
    """The value a ``name=``/``group=`` match denotes, or ``None`` when the argument is absent.

    An identifier the file does not define as a module-level string constant comes back as
    ``"<unresolved:IDENT>"`` rather than ``None``. That distinction is the whole point: ``None`` means
    "this worker declares no group", which the coverage tests read as *un-grouped and therefore fine
    to classify by name*, while an unresolvable identifier means the scanner does not KNOW — and a
    scanner that quietly answers "no group" to a question it cannot answer turns a coverage guard into
    a rubber stamp. The sentinel is not in any classification set, so it fails the guard loudly.
    """
    if match is None:
        return None
    literal, ident = match.group(1), match.group(2)
    if literal is not None:
        return literal
    if ident in ("None", "_group", "group"):
        return None                              # explicitly no group / a pass-through parameter
    return consts.get(ident, f"<unresolved:{ident}>")


def _scan_worker_callsites():
    """Static scan of every run_task / run_in_thread call-site under src/raman (tests excluded), pairing
    each with its ``name=`` and ``group=``. Returns a list of (relpath, name, group).

    Resolves a constant reference (``group=_COMPARE_GROUP``) against the module-level constants of the
    same file, not just a bare literal. A literal-only scanner mis-read exactly that call-site on
    2026-07-28: it reported the well-comparison worker as *un-grouped*, so the group-coverage test
    never saw it and the un-grouped test demanded a classification for a worker that has a group. The
    silent half is worse — a call-site with a constant group and no ``name=`` resolves to
    ``(None, None)``, which both coverage tests filter out, so a brand-new worker could be added
    without either guard noticing it exists.
    """
    from raman.session import experiment as _exp
    root = pathlib.Path(_exp.__file__).resolve().parents[1]     # .../src/raman
    sites = []
    for py in sorted(root.rglob("*.py")):
        if py.name in _SKIP or py.name.startswith("test_"):
            continue
        text = py.read_text(encoding="utf-8")
        consts = {m.group(1): m.group(2) for m in _CONST_RE.finditer(text)}
        starts = [m.start() for m in _CALL_RE.finditer(text)]
        for i, start in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(text)
            window = text[start:min(end, start + 400)]
            sites.append((str(py.relative_to(root)),
                          _resolved(_NAME_RE.search(window), consts),
                          _resolved(_GROUP_RE.search(window), consts)))
    return sites


# Grouped workers the swap treats as documented-safe WITHOUT quiescing, each with its rationale.
_SAFE_GROUPS: set[str] = {
    # The Compare Wells tab's record read. Scoped to the plate SELECTION, not to the active well: it
    # reads per-well view records off disk and writes only into that tab, never into savable _state
    # or _art, so a swap cannot make its result land on the wrong well. It is deliberately NOT
    # quiesced — qt_worker suppresses every callback of a cancelled task, so cancelling this one on a
    # swap would leave the tab showing its "Reading the records…" line for ever. Supersession within
    # the group (a newer selection) plus the panel's own generation token handle staleness.
    "well-comparison",
    # The Trends tab's record read. Same class as the one above and for the same reasons: it reads
    # every well's per-cell table off disk and writes only into that tab's plot, never into savable
    # _state or _art, so a swap cannot land its result on the wrong well. It is EXPERIMENT scoped
    # rather than well scoped — it deliberately covers every well that carries fluorescence — so the
    # active well moving underneath it does not make its answer wrong. Supersession within the group
    # plus the panel's own generation token handle staleness.
    "trends-records",
    # The Cell Spectra Figure tab's preview render. Same class as the three above: it writes only into
    # that tab's own preview label, never into savable _state or _art, so a swap cannot land its result
    # in the session. It is deliberately NOT quiesced for the reason the others are not, and here the
    # cost is measured rather than argued: qt_worker skips ``busy.finish()`` for a cancelled task
    # (qt_worker.py, the ``if not cancelled:`` guard), and this job runs under
    # ``busy=(draw button, status, "Drawing the cell's figure…")``, so a bare cancel_group on a swap
    # would leave the Draw Figure button disabled and that sentence on screen for ever, with nothing
    # that re-enables it short of repopulating the cell list. Staleness is handled twice over: the
    # panel's generation token drops a superseded render, and the job is STAMPED with the well it was
    # launched for, so a result that arrives after a swap is discarded rather than drawn under the new
    # well's name (cell_spectra_panel._on_drawn's ``drawn_for`` check).
    "cell-figure-preview",
    # The Cell Spectra Figure tab's export. Not quiesced, and for this one cancelling would be WORSE
    # than letting it finish: it is writing a PNG/PDF/SVG and its CSV sidecar to a path the operator
    # chose, so a cancel mid-write risks a truncated figure file, while letting it finish writes well
    # A's figure under well A's own deterministic name — the content and the filename agree, whichever
    # well is open by the time the bytes land. It writes only to that chosen path, never into savable
    # _state or _art. The button is reconciled against ``Task.is_alive()`` rather than cached
    # (cell_spectra_panel._export_running), so no swap can strand it either.
    "cell-figure-export",
    # The Figure Board's record read. Same class again: it reads the chosen wells' view records off
    # disk and writes only into that tab's grid of pictures, never into savable _state or _art, so a
    # swap cannot land its result on the wrong well. The set it reads is the set the operator TICKED
    # on the board, which is independent of the active well, so the active well moving underneath it
    # does not make its answer wrong. Not quiesced for the reason the two above are not: qt_worker
    # suppresses every callback of a cancelled task, so cancelling this one on a swap would leave the
    # board showing its "Reading …" line for ever. Supersession within the group plus the panel's own
    # generation token handle staleness.
    "figure-board-read",
    # The Figure Board's full resolution export. Writes a PNG and a CSV to a path the operator chose
    # and touches no _state and no _art at all. Deliberately NOT quiesced, and here the reason is
    # stronger than for a read: a 24 panel export is minutes of decoding the operator asked for by
    # name, and cancelling it because they clicked another well would abandon that work with a
    # half-painted file on disk under the name they picked and no callback left to tell them. It
    # reads the well BUNDLES through its own injected loader rather than the active well's state, so
    # a swap changes nothing about what it produces.
    "figure-board-export",
    # The Zoom Figure feel check's exact pixels. It reads two named files, not a well, and writes only into
    # that panel's own buffers. A swap has nothing to do with it, and a newer drag supersedes it.
    "zoom-feel-refine",
}

# Un-grouped run_task workers, each classified swap-safe. A worker that writes SAVABLE _state/_art must
# have a rationale here; adding a new un-grouped worker without classifying it fails this test.
_UNGROUPED_CLASSIFICATION = {
    "session-save":    "handled by the swap's is_saving()/wait_for_save() precondition; never cancelled "
                       "(aborting a half-written save would corrupt the well)",
    "session-load":    "interactive file-dialog load, guarded by _state['_restoring'] and mutually "
                       "exclusive with a swap (which uses _load_session_path directly)",
    "zoom-feel-pass":  "the Zoom Figure feel check's streaming pass of two named files. Touches no _state and no "
                       "_art, is not bound to a well, and lands only in that panel's own memory",
    "zoom-figure-read":
                       "the Zoom Figure tab's reads and alignment, one worker draining the engine's list. Touches no "
                       "_state and no _art: it reads files the figure names, whichever well is open, and lands only "
                       "in that panel's own document. A swap has nothing to do with it, and what it stops caring "
                       "about is dropped by its own keys. Un-grouped ON PURPOSE: a cancelled task delivers no end, "
                       "and the engine's idle() waits on that end",
    "zoom-figure-export":
                       "writes a figure to a path the operator chose, from a copy of the figure's document taken when "
                       "it was asked for, and touches no _state and no _art. Not quiesced, for the figure-board-export "
                       "reason: a swap has no bearing on what it writes, and cancelling it would abandon work asked "
                       "for by name. Its Cancel travels by its own Event, so its end always arrives",
    "fl-load":         "Targeting-Setup FL decode → savable _state['fl']; dirty-marking + user-sequential "
                       "with a swap; residual late-apply is the deferred epoch-stamp hazard",
    "fl-rotate":       "Targeting-Setup FL rotation → savable _state['fl']; same class as fl-load",
    "fl-align":        "Targeting-Setup Auto-Align measurement → offset applied via _nudge_fl (savable "
                       "_state['fl']); on_done drops the result unless bf_img, the aligning colour and its "
                       "plane are the SAME objects it measured, so a swap mid-measure applies nothing",
    "bf-load":         "Targeting-Setup BF decode → savable _state['bf_img']; same class as fl-load",
    "nucleus-seg":     "Targeting-Setup nucleus segmentation → savable _state['nucleus_mask']; same class",
    "perp-sweep":      "in-memory perplexity sweep rendered into a dialog; on_done writes no savable _state",
    "perp-gif-export": "renders a GIF to a user-chosen file on disk; writes no _state",
    "perp-gif-save":   "writes savable _state['tsne_gif_store']; a user save-to-session action, sequential "
                       "with a swap",
    "experiment-save-as":
                       "the File ▸ Save As folder copy. Touches no _state and no _art at all — it "
                       "reads files off disk and writes files to a NEW folder — and it cannot overlap "
                       "a swap in the first place: it runs under an application-modal progress "
                       "dialog, so the plate cannot be clicked while it is in flight. Un-grouped ON "
                       "PURPOSE for the cell-segmentation reason: group supersession suppresses the "
                       "superseded task's callbacks, and this one's caller waits in a nested event "
                       "loop for exactly those callbacks, so a second Save As would hang the window.",
    "open-reachability":
                       "the File ▸ Open Experiment / Open Recent check of a path on a "
                       "network root (2026-10-19). Touches no _state and no _art — it stats one path "
                       "and reads a zip's member list — and nothing is applied from it: the open that "
                       "follows runs on the main thread after the caller's nested event loop returns. "
                       "Un-grouped ON PURPOSE for the experiment-save-as reason: group supersession "
                       "would suppress the callbacks that end that loop.",
    "cell-segmentation":
                       "writes savable _state['mosaic_cells'], and is un-grouped ON PURPOSE: group "
                       "supersession cancels the previous task, and qt_worker suppresses EVERY "
                       "callback for a cancelled task — which would strand _seg_running=True and "
                       "block all further swaps. Swap-safe by two independent mechanisms instead: "
                       "_open_well REFUSES to swap while a segmentation is in flight, and the result "
                       "carries a for_well stamp that discards it if the active well changed anyway "
                       "(measured: 77 of A1's cells once landed in A3). Cancellation travels by the "
                       "run's own Event, so the terminal callback always fires and always unlocks.",
}


def test_scan_finds_the_known_worker_callsites():
    """Sanity: the scanner actually resolves the well-known workers (guards against a broken regex that
    would make the coverage assertions vacuously pass)."""
    sites = _scan_worker_callsites()
    names = {n for (_, n, _) in sites if n}
    groups = {g for (_, _, g) in sites if g}
    assert "band-build" in groups and "ask" in groups          # grouped compute workers resolved
    assert "session-save" in names and "bf-load" in names      # un-grouped workers resolved


def test_the_scanner_resolves_a_group_named_by_a_constant():
    """A ``group=_SOME_CONSTANT`` must resolve to the string it stands for.

    Found 2026-07-28: the comparison worker was written ``group=_COMPARE_GROUP, name="well-comparison"``
    and a literal-only scanner reported it as UN-grouped, which failed the un-grouped coverage test on
    a worker that has a group. The silent half is the dangerous one — the same call-site with no
    ``name=`` resolves to ``(None, None)`` and both coverage tests filter it out, so a new worker could
    be added with neither guard ever seeing it.

    DISTINCT probe values throughout, so a resolver that returned the identifier, the wrong constant,
    or the name in place of the group cannot pass.
    """
    consts = {"_ALPHA_GROUP": "alpha-group", "_BETA_NAME": "beta-name"}
    assert _resolved(_GROUP_RE.search('group=_ALPHA_GROUP,'), consts) == "alpha-group"
    assert _resolved(_NAME_RE.search('name=_BETA_NAME,'), consts) == "beta-name"
    assert _resolved(_GROUP_RE.search('group="literal-group",'), consts) == "literal-group"
    assert _resolved(_GROUP_RE.search("no group here"), consts) is None
    assert _resolved(_GROUP_RE.search("group=None,"), consts) is None
    # ...and an identifier it cannot resolve is reported as UNKNOWN, never as "no group": the
    # coverage sets contain no such entry, so the guard fails loudly instead of passing vacuously.
    unknown = _resolved(_GROUP_RE.search("group=_WHO_KNOWS,"), consts)
    assert unknown == "<unresolved:_WHO_KNOWS>", unknown
    assert unknown not in set(WellSwapDriver.QUIESCED_GROUPS) | _SAFE_GROUPS


def test_a_constant_named_group_is_scanned_out_of_a_real_file(tmp_path, monkeypatch):
    """End to end through :func:`_scan_worker_callsites`, on a file it actually reads off disk — the
    helper test above pins the resolver, this pins that the scanner USES it.

    Rooted at a temporary tree rather than the real package so the assertion is about the scanner and
    not about whatever the codebase happens to contain today.
    """
    pkg = tmp_path / "raman"
    (pkg / "session").mkdir(parents=True)
    (pkg / "session" / "experiment.py").write_text("", encoding="utf-8")
    (pkg / "fake_panel.py").write_text(
        '_PROBE_GROUP = "probe-group"\n'
        'def go():\n'
        '    run_task(work, group=_PROBE_GROUP, name="probe-worker")\n', encoding="utf-8")
    import raman.session.experiment as _exp
    monkeypatch.setattr(_exp, "__file__", str(pkg / "session" / "experiment.py"))
    sites = [s for s in _scan_worker_callsites() if "fake_panel" in s[0]]
    assert sites == [("fake_panel.py", "probe-worker", "probe-group")], sites


def test_every_worker_group_is_quiesced_by_the_swap_driver():
    sites = _scan_worker_callsites()
    seen_groups = {g for (_, _, g) in sites if g}
    quiesced = set(WellSwapDriver.QUIESCED_GROUPS)
    # Coverage: every group used in the codebase is quiesced (or explicitly documented-safe).
    unclassified = seen_groups - quiesced - _SAFE_GROUPS
    assert not unclassified, (
        f"worker group(s) neither quiesced by WellSwapDriver nor documented-safe: {sorted(unclassified)} "
        "— a swap could let one apply well-A's result onto well-B")
    # No drift: every group the adapter claims to quiesce still exists in the code (band-build included).
    stale = quiesced - seen_groups
    assert not stale, f"WellSwapDriver.QUIESCED_GROUPS lists group(s) not found in code: {sorted(stale)}"


def test_every_ungrouped_worker_is_classified_swap_safe():
    sites = _scan_worker_callsites()
    seen_ungrouped = {n for (_, n, g) in sites if not g and n}
    unclassified = seen_ungrouped - set(_UNGROUPED_CLASSIFICATION)
    assert not unclassified, (
        f"un-grouped run_task worker(s) not classified for swap-safety: {sorted(unclassified)} "
        "— classify each as quiesced or documented-safe in _UNGROUPED_CLASSIFICATION")
    stale = set(_UNGROUPED_CLASSIFICATION) - seen_ungrouped
    assert not stale, f"stale un-grouped worker classification(s) (no call-site found): {sorted(stale)}"


# --------------------------------------------------------------------------------------------------
# Clearing the state is not enough — the CANVAS holds its own copy
# --------------------------------------------------------------------------------------------------
#
# The scatter items keep whatever was last pushed into them. So a well opened after a segmented one
# showed the PREVIOUS well's cell dots and blank markers on top of the new bright field: the state was
# right and the picture was wrong. That is the more dangerous way round — nothing downstream disagrees,
# so nothing catches it, and the operator is the only detector.
#
# The original contamination guard asserted on mosaic_cells == [] and passed throughout. It checked the
# data and never looked at what was drawn from it.


def _overlays_called(log):
    return {c[1] for c in log if c and c[0] == "overlay"}


def test_opening_an_empty_well_repaints_every_overlay():
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("A3"))
    assert _overlays_called(log) == set(WellSwapDriver.OVERLAY_REFRESHERS)


def test_opening_an_images_only_well_repaints_every_overlay():
    """The bright-field loader does not repaint these either, so the images path has the same hazard."""
    log = []
    tw = _FreshTW(log=log)
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))
    assert _overlays_called(log) == set(WellSwapDriver.OVERLAY_REFRESHERS)


def test_the_cells_overlay_is_repainted_before_the_new_image_is_applied():
    """Clear first, then draw: repainting after the load would wipe anything the load itself drew."""
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(_images_only("A3"))
    names = [c[1] if c[0] == "overlay" else c[0] for c in log]
    assert names.index("_show_mosaic_cells") < names.index("apply_bf")


def test_a_refresher_that_raises_does_not_abort_the_swap():
    """A stale overlay is a visible problem the operator reports; an aborted swap is a broken app."""
    log = []
    tw = _FreshTW(log=log)
    tw._show_mosaic_cells = lambda: (_ for _ in ()).throw(RuntimeError("paint failed"))
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("A3"))                     # must not raise
    assert log[-1] == ("autobuild", True), "the swap must still complete"


def test_empty_well_swap_also_clears_the_landmark_table_and_rounds_list():
    """A never-imaged well must clear the LANDMARK TABLE (L1..L27) and the ACQUISITION ROUNDS list too —
    these are per-well Qt widgets (not canvas overlays) refreshed only on the bundle-load path, so
    without them a fresh well (e.g. B2) showed the previously-open well's landmarks + round. Operator-
    reported: opening never-imaged B2 displayed A2's 27 landmarks and its "Session 0 — 4 cells, 503
    spectra" round."""
    for name in ("_rebuild_landmark_table", "_refresh_round_ui"):
        assert name in WellSwapDriver.OVERLAY_REFRESHERS, \
            f"{name} must be refreshed on an empty-well swap, or its widget keeps the previous well's data"
    log = []
    d = WellSwapDriver(_FreshTW(log=log), _FakeEW(log=log), confirm=lambda *a, **k: True)
    d.materialize(WellHandle("B2"))                     # a never-imaged well → _reset_only
    called = _overlays_called(log)
    assert {"_rebuild_landmark_table", "_refresh_round_ui"} <= called, \
        "the empty-well reset must refresh the landmark table and the rounds list"


def test_every_named_refresher_exists_on_the_real_targeting_window():
    """Anti-drift: a renamed display method would silently stop clearing its overlay, and the failure
    is invisible until an operator sees one well's cells on another well's image."""
    from raman.targeting.targeting_window import TargetingWindow
    missing = [n for n in WellSwapDriver.OVERLAY_REFRESHERS if not hasattr(TargetingWindow, n)]
    assert not missing, f"OVERLAY_REFRESHERS names no longer on TargetingWindow: {missing}"


# --------------------------------------------------------------------------------------------------
# a well whose file is not on this PC (copied experiments, 2026-10-19)
# --------------------------------------------------------------------------------------------------

def test_missing_input_names_a_bundle_that_is_not_here(tmp_path):
    import types as _types
    d = WellSwapDriver(_types.SimpleNamespace(), _FakeEW())     # no hook: the disk is asked
    here = tmp_path / "A1.zip"
    here.write_bytes(b"PK\x03\x04")
    assert d.missing_input(WellHandle("A1", bundle_path=str(here))) is None
    gone = str(tmp_path / "A2.zip")
    assert d.missing_input(WellHandle("A2", bundle_path=gone)) == gone
    assert d.missing_input(WellHandle("A3", source={"kind": "file", "bf": "/img/A3_BF.tif"})) is None


def test_a_fresh_well_whose_image_is_missing_leaves_the_previous_well_on_screen():
    from raman.session.shared_capture import MissingInputError
    log = []
    tw = _FreshTW(log=log)
    previous = np.ones(_BF_HW, dtype=np.float32)
    tw._state["bf_img"] = previous
    tw._state["mosaic_cells"] = [{"id": 1}]
    tw.missing = {"/img/A3_BF.tif"}
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    with pytest.raises(MissingInputError) as exc:
        d.materialize(_images_only("A3"))
    assert "/img/A3_BF.tif" in str(exc.value) and "not on this PC" in str(exc.value), str(exc.value)
    assert tw._state["bf_img"] is previous and tw._state["mosaic_cells"] == [{"id": 1}]
    assert not any(c[0] in ("read_bf", "apply_bf", "overlay", "read_fl", "apply_fl") for c in log), log


def test_a_missing_colour_file_is_refused_before_the_reset():
    from raman.session.shared_capture import MissingInputError
    log = []
    tw = _FreshTW(log=log)
    previous = np.ones(_BF_HW, dtype=np.float32)
    tw._state["bf_img"] = previous
    tw.missing = {"/img/A3_Green.tif"}
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True)
    with pytest.raises(MissingInputError, match="A3_Green"):
        d.materialize(_images_only("A3", fl_channels={"0": "/img/A3_Blue.tif", "1": "/img/A3_Green.tif"}))
    assert tw._state["bf_img"] is previous


def test_a_never_saved_crop_well_opens_from_its_kept_copy_when_the_original_is_gone(tmp_path):
    """Save Slide Wells keeps a copy of the slide's images in ``captures/<id>/`` before it writes the
    wells. A well whose bundle write then failed is rebuilt from the capture's ORIGINAL paths — which are
    on Herb's E: drive and not on a labmate's PC. With the original gone and the kept copy present at its
    recorded size, the well is built from the copy."""
    import types as _types
    cap = "cap_0123456789abcdef"
    kept = tmp_path / "Slide.rexp" / "captures" / cap
    kept.mkdir(parents=True)
    (kept / "bright_field-0123.tif").write_bytes(b"x" * 11)
    (kept / "fluorescence_blue-4567.tif").write_bytes(b"y" * 13)
    captures = {cap: {"bf": "/E_drive/slide.tif", "fl_channels": {"0": "/E_drive/blue.tif"},
                      "copy": {"bf": {"path": f"captures/{cap}/bright_field-0123.tif", "size": 11},
                               "fl_channels": {"0": {"path": f"captures/{cap}/fluorescence_blue-4567.tif",
                                                     "size": 13}}}}}
    exp = _types.SimpleNamespace(folder=str(tmp_path / "Slide.rexp"), captures=captures)
    log = []
    tw = _FreshTW(log=log)
    tw.missing = {"/E_drive/slide.tif", "/E_drive/blue.tif"}
    d = WellSwapDriver(tw, _FakeEW(log=log), confirm=lambda *a, **k: True,
                       get_captures=lambda: captures, get_experiment=lambda: exp)
    d._parent_hw = lambda _src: (400, 1600)
    d.materialize(WellHandle("A1", source={"kind": "crop", "capture": cap, "roi": [0, 0, 100, 100]}))
    read_bf = [c for c in log if c[0] == "read_bf"]
    read_fl = [c for c in log if c[0] in ("read_fl", "read_fl_legacy")]
    assert read_bf and read_bf[0][1] == str(kept / "bright_field-0123.tif"), read_bf
    assert read_fl and read_fl[0][1] == str(kept / "fluorescence_blue-4567.tif"), read_fl


def test_a_kept_copy_of_the_wrong_size_is_not_used(tmp_path):
    """The control: a kept file that does not match its recorded size is not the capture's image."""
    import types as _types
    from raman.session.shared_capture import MissingInputError
    cap = "cap_0123456789abcdef"
    kept = tmp_path / "Slide.rexp" / "captures" / cap
    kept.mkdir(parents=True)
    (kept / "bright_field-0123.tif").write_bytes(b"x" * 5)                 # recorded as 11
    captures = {cap: {"bf": "/E_drive/slide.tif",
                      "copy": {"bf": {"path": f"captures/{cap}/bright_field-0123.tif", "size": 11}}}}
    exp = _types.SimpleNamespace(folder=str(tmp_path / "Slide.rexp"), captures=captures)
    tw = _FreshTW()
    tw.missing = {"/E_drive/slide.tif"}
    d = WellSwapDriver(tw, _FakeEW(), confirm=lambda *a, **k: True,
                       get_captures=lambda: captures, get_experiment=lambda: exp)
    d._parent_hw = lambda _src: (400, 1600)
    with pytest.raises(MissingInputError, match="slide.tif"):
        d.materialize(WellHandle("A1", source={"kind": "crop", "capture": cap, "roi": [0, 0, 100, 100]}))
