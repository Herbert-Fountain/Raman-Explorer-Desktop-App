"""The engine, on small files it writes itself, with the smallest stand-in for the panel it will serve. ``_Tab`` holds a
figure and its last buffers and answers ``on_result`` and ``on_status`` the way a panel will, so these read as what Herb
would see: pending files vanish quietly, a late result does not land, and a file gone from the drive keeps its image and
says so. The aligner answers at once here, except in the one test that runs the real one, and a gate holds a job part
way wherever a test needs to press something while it runs. Real files and timings are the evaluation's."""
import dataclasses
import hashlib
import os
import struct
import threading
from unittest import mock

import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.app import exit_guard, zoom_engine
from raman.app.zoom_engine import ZoomEngine
from raman.core import qt_wait, qt_worker
from raman.imaging import zoom_sources
from raman.imaging.zoom_align import AlignResult
from raman.session.zoom_model import (HOW_ALIGNED, HOW_BY_HAND, HOW_COULD_NOT_ALIGN, HOW_SAME_SIZE, History, PlacedFile,
                                      PlacedGroup, apply_alignment, figure_status, new_figure, place_group, set_by_hand)

_DIC = "P5_B1_DIC.tif"
_HOECHST = "P5_B1_Hoechst.tif"
_HEIGHT, _WIDTH = 96, 128

_ORDER = []


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


class _Gate:
    """Holds a worker at one spot until a test opens it. Every gate opens at the end of its test, so a failure cannot
    leave a worker waiting."""
    made = []

    def __init__(self):
        self.reached = threading.Event()
        self.open = threading.Event()
        _Gate.made.append(self)

    def __call__(self):
        self.reached.set()
        self.open.wait(30)


class _Reader:
    """The real pass and hash, and an aligner that answers at once. ``calls`` says what ran, in order, on the worker.
    :meth:`hold` puts a gate in front of the next such call. ``saves`` is how many times a save lands in each.
    ``whole_passes`` is the files a pass reached the end of, since a pass told to stop gives back None."""

    def __init__(self):
        self.calls = []
        self.gates = {}
        self.saves = {"scan": 0, "hash": 0}
        self.whole_passes = []

    def hold(self, what):
        gate = self.gates[what] = _Gate()
        return gate

    def _reach(self, what, path):
        self.calls.append((what, os.path.basename(path)))
        gate = self.gates.pop(what, None)
        if gate is not None:
            gate()

    def identity(self, path, with_hash=False):
        if with_hash:
            self._reach("hash", path)
        ident = zoom_sources.identity(path, with_hash=with_hash)
        if with_hash and self.saves["hash"]:
            self.saves["hash"] -= 1
            return dataclasses.replace(ident, mtime_ns=ident.mtime_ns + 1)
        return ident

    def scan(self, path, **options):
        self._reach("scan", path)
        if self.saves["scan"]:
            self.saves["scan"] -= 1
            raise zoom_sources.FileChanged(path)
        scan = zoom_sources.scan(path, **options)
        if scan is not None:
            self.whole_passes.append(os.path.basename(path))
        return scan

    def read_window(self, identity, *window, **options):
        return zoom_sources.read_window(identity, *window, **options)

    def measure(self, dic, stain, plane, *, confirmed=False):
        self._reach("measure", stain.path)
        return AlignResult(True, [29, 23], 27, 28, 0.5, False, "", stain.sha256, dic.sha256)


class _Tab:
    """The smallest panel the engine can talk to. A result goes through a model operation and becomes the new ``S``, as
    one history step, and the last buffers stay until new ones land."""

    def __init__(self):
        self.S = new_figure()
        self.history = History(self.S)
        self.steps = 0
        self.scans, self.buffers = {}, {}
        self.delivered = []
        self.statuses = []

    def commit(self, S):
        self.S = S
        self.steps += self.history.commit(S)

    def on_result(self, key, result):
        self.delivered.append(key)
        if isinstance(result, zoom_engine.FilesRead):
            self.commit(place_group(self.S, result.group))
            self.scans.update(result.scans)
        elif isinstance(result, AlignResult):
            self.commit(apply_alignment(self.S, result.stain_sha, result.dic_sha, result, channel_id=key[1]) or self.S)
        else:
            self.buffers[key] = result

    def on_status(self, status):
        self.statuses.append(status)


def wait_idle(engine):
    _wait(engine.idle)


def _wait(pred):
    assert qt_wait.wait_for(pred, timeout_s=30, poll_s=0.002), qt_wait.stall_diagnosis()


def add_files(_tab, engine, paths):
    engine.add_files("add", paths)


def press_new(tab, engine):
    engine.cancel_all()
    engine.clear_notes()
    tab.commit(new_figure())
    tab.buffers.clear()


def show(tab, path):
    """A well on screen with an image in its panel, as a pass and a pyramid frame leave it."""
    scan = zoom_sources.scan(path)
    placed = PlacedFile.from_scan(scan, sha256=zoom_sources.identity(path, with_hash=True).sha256)
    tab.commit(place_group(tab.S, PlacedGroup((placed,))))
    channel = tab.S["wells"][0]["channels"][0]
    tab.buffers[("refine", channel["id"])] = zoom_sources.pyramid_window(scan, 0, 0, 0, _WIDTH, _HEIGHT, 32, 24)


def request_refine(tab, engine):
    channel = tab.S["wells"][0]["channels"][0]
    ident = zoom_engine.channel_identity(channel)
    engine.request(("refine", channel["id"]), "refine",
                   lambda job: job.read_window(ident, 0, 0, 0, _WIDTH, _HEIGHT, out_w=32, out_h=24), 0)


def panel_buffer(tab):
    return next(iter(tab.buffers.values()), None)


def job(name):
    return lambda: _ORDER.append(name)


def _hoechst(tab):
    return tab.S["wells"][0]["channels"][1]


def _doing(tab):
    reading = tab.statuses[-1].reading if tab.statuses else None
    return reading.doing if reading else None


def _write_gray(path):
    data = np.random.default_rng(1).integers(1000, 9000, (_HEIGHT, _WIDTH), dtype=np.uint16)
    tifffile.imwrite(path, data)
    return str(path)


def _write_stain(path, **options):
    data = np.zeros((_HEIGHT, _WIDTH, 3), np.uint16)
    data[..., 2] = np.random.default_rng(2).integers(1000, 9000, (_HEIGHT, _WIDTH))
    tifffile.imwrite(path, data, photometric="rgb", **options)
    return str(path)


def _folder(tmp_path):
    folder = tmp_path / "Raman & Zoom"       # a space and an ampersand, like this repo's own path
    folder.mkdir()
    return folder


@pytest.fixture
def tab_model():
    return _Tab()


@pytest.fixture
def reader():
    return _Reader()


@pytest.fixture
def threads():
    """The real worker, with the real queued delivery. conftest has everything inline otherwise."""
    previous = qt_worker.set_synchronous(False)
    try:
        yield
    finally:
        for gate in _Gate.made:
            gate.open.set()
        _Gate.made.clear()
        qt_worker.set_synchronous(previous)


@pytest.fixture
def engine(threads, tab_model, reader):
    engine = ZoomEngine(None, reader, tab_model.on_result, tab_model.on_status)
    yield engine
    engine.stop()
    for gate in _Gate.made:
        gate.open.set()
    wait_idle(engine)


@pytest.fixture
def inline(tab_model, reader):
    previous = qt_worker.set_synchronous(True)
    try:
        yield ZoomEngine(None, reader, tab_model.on_result, tab_model.on_status)
    finally:
        qt_worker.set_synchronous(previous)


@pytest.fixture
def delivered(tab_model):
    return tab_model.delivered


@pytest.fixture
def order():
    _ORDER.clear()
    return _ORDER


@pytest.fixture
def b1_pair(tmp_path):
    folder = _folder(tmp_path)
    return [_write_gray(folder / _DIC), _write_stain(folder / _HOECHST)]


@pytest.fixture
def tmp_tiff(tmp_path):
    return _write_gray(_folder(tmp_path) / _DIC)


# --- what is still wanted ---------------------------------------------------------------------------------

@pytest.mark.parametrize("running", [False, True], ids=["still on the list", "already running"])
def test_a_result_no_longer_wanted_is_dropped(engine, delivered, running):
    gate = _Gate()

    def slow():
        gate()
        return "pixels for a box since moved"
    engine.request("a", "refine", slow, 0)
    if running:
        _wait(gate.reached.is_set)
    engine.want_only({"b"})
    gate.open.set()
    wait_idle(engine)
    assert "a" not in delivered
    assert gate.reached.is_set() == running


def test_new_during_reading_drops_pending_files(tab_model, engine, reader, b1_pair):
    gate = reader.hold("scan")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    press_new(tab_model, engine)
    gate.open.set()
    wait_idle(engine)
    assert tab_model.S["wells"] == []
    # Quietly, and at once: the pass was told to stop, so no hash, no second file and no sentence about any of it.
    assert tab_model.delivered == [] and engine.notes == []
    assert reader.calls == [("scan", _DIC)] and reader.whole_passes == []


def test_a_drag_does_not_lose_a_file_being_added(tab_model, engine, reader, b1_pair):
    """``want_only`` speaks for refines, which a drag replaces. A file being added was asked for once."""
    gate = reader.hold("scan")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    engine.want_only({"a refine for where the box is now"})
    gate.open.set()
    wait_idle(engine)
    assert [c["name"] for c in tab_model.S["wells"][0]["channels"]] == ["DIC", "Hoechst"]


def test_a_key_asked_for_again_after_a_cancel_is_a_new_job(tab_model, engine):
    gate = _Gate()

    def first():
        gate()
        return "from before the cancel"
    engine.request("k", "refine", first, 0)
    _wait(gate.reached.is_set)
    engine.cancel("k")
    engine.request("k", "refine", lambda: "asked for again", 0)
    gate.open.set()
    wait_idle(engine)
    assert tab_model.buffers == {"k": "asked for again"} and tab_model.delivered == ["k"]


def test_a_key_asked_for_twice_runs_once_at_the_better_priority(engine, order):
    engine.request("first", "refine", job("first"), 1)
    engine.request("k", "refine_off", job("k"), 2)
    engine.request("k", "refine", job("k"), 0)
    wait_idle(engine)
    assert order == ["k", "first"]


@pytest.mark.parametrize("chose, how, offset", [(True, HOW_BY_HAND, [12, -4]), (False, HOW_ALIGNED, [29, 23])],
                         ids=["cancelled by key", "the hazard with no cancel"])
def test_a_choice_made_while_align_again_runs_stays(tab_model, engine, reader, b1_pair, chose, how, offset):
    """Handed on from Task 11. ``apply_alignment`` with a ``channel_id`` always lands, so a number set by hand while
    Align Again runs is replaced unless the choice cancels the job. Cancelling by key is what the panel does."""
    add_files(tab_model, engine, b1_pair)
    wait_idle(engine)
    dic, stain = tab_model.S["wells"][0]["channels"]
    gate = reader.hold("measure")
    key = ("align", stain["id"])
    engine.align(key, zoom_engine.channel_identity(dic), zoom_engine.channel_identity(stain), stain["file"]["plane"])
    _wait(gate.reached.is_set)
    tab_model.commit(set_by_hand(tab_model.S, stain["id"], (12, -4)))
    if chose:
        engine.cancel(key)
    gate.open.set()
    wait_idle(engine)
    assert _hoechst(tab_model)["how"] == how and _hoechst(tab_model)["offset"] == offset
    assert (key in tab_model.delivered) != chose


# --- what cannot be interrupted ---------------------------------------------------------------------------

@pytest.mark.parametrize("press", ["cancel_all", "stop"])
def test_a_measure_already_running_finishes_and_is_dropped(tab_model, engine, reader, b1_pair, press):
    gate = reader.hold("measure")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    getattr(engine, press)()                  # returns, with the measure still holding its thread
    assert not engine.idle(), "a thread still measuring is not idle, whatever has been cancelled"
    gate.open.set()
    wait_idle(engine)
    assert tab_model.S["wells"] == [] and tab_model.delivered == []


def test_nothing_starts_after_stop(engine, delivered, order):
    engine.stop()
    engine.request("a", "refine", job("a"), 0)
    wait_idle(engine)
    assert order == [] and delivered == []


def test_closing_during_a_measure_does_not_hang(tab_model, engine, reader, b1_pair):
    gate = reader.hold("measure")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    assert exit_guard.running_job(None) is None, "a read leaves nothing behind, so it must not refuse the close"
    assert qt_worker.await_live_tasks(timeout_s=0.05) == 1, "the wait at exit is bounded, and says what it left"
    gate.open.set()
    assert qt_worker.await_live_tasks(timeout_s=30) == 0


def test_closing_during_a_pass_tells_it_to_stop(tab_model, engine, reader, b1_pair):
    gate = reader.hold("scan")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    qt_worker.await_live_tasks(timeout_s=0)   # what the exit does first: every task's on_quit
    gate.open.set()
    assert qt_worker.await_live_tasks(timeout_s=30) == 0
    assert reader.calls == [("scan", _DIC)] and reader.whole_passes == []


# --- the order ---------------------------------------------------------------------------------------------

def test_visible_refines_run_first(engine, order):
    engine.request("off", "refine_off", job("off"), 2)
    engine.request("on", "refine", job("on"), 0)
    wait_idle(engine)
    assert order[0] == "on"


def test_a_visible_refine_goes_between_two_files_and_an_off_screen_one_waits(tab_model, engine, reader, b1_pair):
    gate = reader.hold("scan")
    add_files(tab_model, engine, b1_pair)
    _wait(gate.reached.is_set)
    engine.request("off", "refine_off", lambda: reader.calls.append(("refine", "off")), 2)
    engine.request("on", "refine", lambda: reader.calls.append(("refine", "on")), 0)
    gate.open.set()
    wait_idle(engine)
    assert reader.calls == [("scan", _DIC), ("hash", _DIC), ("refine", "on"), ("scan", _HOECHST), ("hash", _HOECHST),
                            ("measure", _HOECHST), ("refine", "off")]


# --- placing ------------------------------------------------------------------------------------------------

def test_nothing_is_placed_until_its_pass_and_alignment_have_both_ended(tab_model, engine, reader, b1_pair):
    gate = reader.hold("measure")
    add_files(tab_model, engine, b1_pair)
    _wait(lambda: _doing(tab_model) == "Aligning")
    assert tab_model.S["wells"] == [] and tab_model.delivered == []
    gate.open.set()
    wait_idle(engine)
    hoechst = _hoechst(tab_model)
    assert hoechst["how"] == HOW_ALIGNED and hoechst["offset"] == [29, 23]
    assert tab_model.delivered == ["add"] and tab_model.steps == 1, "a group lands as one history step"
    with open(b1_pair[1], "rb") as fh:
        assert hoechst["file"]["sha256"] == hashlib.sha256(fh.read()).hexdigest()
    assert sorted(os.path.basename(path) for path in tab_model.scans) == [_DIC, _HOECHST]


def test_the_aligner_runs_only_on_a_stain_with_a_bright_field(tab_model, engine, reader, tmp_path):
    folder = _folder(tmp_path)
    add_files(tab_model, engine, [_write_stain(folder / "B1_Hoechst.tif"), _write_stain(folder / "B1_Blue.tif")])
    wait_idle(engine)
    assert not [call for call in reader.calls if call[0] == "measure"]
    assert _hoechst(tab_model)["how"] == HOW_SAME_SIZE and engine.notes == []


def test_the_real_aligner_is_reached_through_the_disk_reader(tab_model, b1_pair):
    """A wrong call into the real ``measure`` would otherwise read as Not Available on every file."""
    previous = qt_worker.set_synchronous(True)
    try:
        engine = ZoomEngine(None, zoom_engine.DiskReader(), tab_model.on_result, tab_model.on_status)
        add_files(tab_model, engine, b1_pair)
    finally:
        qt_worker.set_synchronous(previous)
    assert engine.notes == []
    assert _hoechst(tab_model)["how"] in (HOW_ALIGNED, HOW_COULD_NOT_ALIGN)
    assert _hoechst(tab_model)["aligner"]["dic_sha"] == tab_model.S["wells"][0]["channels"][0]["file"]["sha256"]


def test_the_bar_counts_each_files_bytes(tab_model, engine, b1_pair):
    add_files(tab_model, engine, b1_pair)
    wait_idle(engine)
    bars = [s.reading for s in tab_model.statuses if s.reading is not None and s.reading.doing == "Reading"]
    assert {(b.file, b.files, os.path.basename(b.path)) for b in bars} == {(1, 2, _DIC), (2, 2, _HOECHST)}
    assert bars[-1].done == bars[-1].total == _HEIGHT * _WIDTH * 3 * 2
    assert tab_model.statuses[-1].reading is None and tab_model.statuses[-1].idle


@pytest.mark.parametrize("where, saves, lands", [("scan", 1, True), ("hash", 1, True), ("scan", 3, False)],
                         ids=["a save during the pass", "a save before the hash", "a file that keeps changing"])
def test_a_save_landing_during_a_pass_restarts_it(tab_model, engine, reader, tmp_tiff, where, saves, lands):
    """Otherwise the hash a late alignment is matched by could belong to a different file from the pass."""
    reader.saves[where] = saves
    add_files(tab_model, engine, [tmp_tiff])
    wait_idle(engine)
    assert bool(tab_model.S["wells"]) == lands
    assert ("Not Available" in " ".join(engine.notes)) != lands
    assert reader.calls.count(("scan", _DIC)) == saves + lands, "each save starts the pass again"
    if lands:
        with open(tmp_tiff, "rb") as fh:
            assert tab_model.S["wells"][0]["channels"][0]["file"]["sha256"] == hashlib.sha256(fh.read()).hexdigest()


# --- what fails ---------------------------------------------------------------------------------------------

def test_a_vanished_file_keeps_the_last_image_and_says_so(tab_model, engine, tmp_tiff):
    show(tab_model, tmp_tiff)
    before = panel_buffer(tab_model)
    os.remove(tmp_tiff)
    request_refine(tab_model, engine)
    wait_idle(engine)
    assert panel_buffer(tab_model) is not None and "Not Available" in " ".join(figure_status(tab_model.S).notes
                                                                               + engine.notes)
    assert panel_buffer(tab_model) is before
    assert engine.notes == [f"{_DIC} Is Not Available, So The Last Image Stays."] == tab_model.statuses[-1].notes


class _ACodecsOwnError(Exception):
    """imagecodecs' errors are neither OSError nor ValueError."""


@pytest.mark.parametrize("failure", [tifffile.TiffFileError("corrupted tile"), ValueError("x.tif has no readable picture"),
                                     struct.error("unpack requires a buffer"), zoom_sources.FileChanged("x.tif"),
                                     PermissionError("held"), _ACodecsOwnError("Inflate returned -3"), MemoryError()],
                         ids=lambda failure: type(failure).__name__)
def test_any_failure_of_a_read_means_not_available_and_the_worker_goes_on(tab_model, engine, failure):
    def bad(job):
        job.on_file("Bad.tif")
        raise failure
    engine.request("bad", "refine", bad, 0)
    engine.request("good", "refine", lambda: "pixels", 0)
    wait_idle(engine)
    assert tab_model.delivered == ["good"]
    assert engine.notes == ["Bad.tif Is Not Available, So The Last Image Stays."]


@pytest.mark.parametrize("options", [{}, {"compression": "zlib"}], ids=["plain", "deflate"])
def test_a_file_cut_short_says_so_by_name_and_the_rest_of_its_group_lands(tab_model, engine, tmp_path, options):
    folder = _folder(tmp_path)
    dic, hoechst = _write_gray(folder / _DIC), _write_stain(folder / _HOECHST, **options)
    with open(hoechst, "r+b") as fh:
        fh.truncate(os.path.getsize(hoechst) // 2)
    add_files(tab_model, engine, [dic, hoechst])
    wait_idle(engine)
    assert [c["name"] for c in tab_model.S["wells"][0]["channels"]] == ["DIC"]
    assert engine.notes == [f"{_HOECHST} Is Not Available, So It Was Not Added."]


def test_a_measure_that_fails_leaves_its_stain_not_checked(tab_model, engine, reader, b1_pair):
    def gone(_dic, stain, _plane):
        raise FileNotFoundError(2, "gone", stain.path)
    reader.measure = gone
    add_files(tab_model, engine, b1_pair)
    wait_idle(engine)
    assert not figure_status(tab_model.S).ready, "a stain nobody measured must not export as if aligned"
    assert engine.notes == [f"{_HOECHST} Is Not Available, So It Was Not Aligned."]


def test_the_note_goes_once_the_file_reads_again(engine):
    """The drive is plugged back in."""
    def bad(job):
        job.on_file("Bad.tif")
        raise OSError("the drive went away")

    def good(job):
        job.on_file("Bad.tif")
    engine.request("a", "refine", bad, 0)
    wait_idle(engine)
    assert engine.notes
    engine.request("b", "refine", good, 0)
    wait_idle(engine)
    assert engine.notes == []


def test_a_panel_that_raises_stops_nothing_and_is_logged(threads, reader, monkeypatch):
    logged = mock.Mock()
    monkeypatch.setattr(zoom_engine, "_logger", logged)
    ran = []

    def on_result(key, _value):
        ran.append(key)
        raise RuntimeError("a bug in the panel")

    def on_status(_status):
        raise RuntimeError("a bug in the panel")
    engine = ZoomEngine(None, reader, on_result, on_status)
    engine.request("a", "refine", lambda: 1, 0)
    engine.request("b", "refine", lambda: 2, 0)
    wait_idle(engine)
    assert ran == ["a", "b"] and logged.exception.called


def test_a_bug_in_the_worker_is_logged_and_the_engine_still_works(tab_model, engine, monkeypatch):
    logged = mock.Mock()
    monkeypatch.setattr(zoom_engine, "_logger", logged)
    real = engine._take_next

    def once():
        monkeypatch.setattr(engine, "_take_next", real)
        raise RuntimeError("a bug in the engine")
    monkeypatch.setattr(engine, "_take_next", once)
    engine.request("a", "refine", lambda: 1, 0)
    wait_idle(engine)
    assert logged.error.called
    engine.request("b", "refine", lambda: 2, 0)
    wait_idle(engine)
    assert tab_model.delivered == ["b"]


# --- inline ---------------------------------------------------------------------------------------------------

def test_under_sync_compute_everything_lands_before_the_call_returns(tab_model, inline, b1_pair):
    assert qt_worker.is_synchronous()
    add_files(tab_model, inline, b1_pair)
    assert _hoechst(tab_model)["how"] == HOW_ALIGNED and tab_model.delivered == ["add"] and inline.idle()
    inline.request("bad", "refine", lambda: 1 / 0, 0)
    assert "Not Available" in " ".join(inline.notes) and inline.idle()


def test_a_request_made_from_a_result_inline_waits_its_turn(reader):
    landed = []

    def on_result(key, _value):
        landed.append(key)
        if key == "a":
            engine.request("b", "refine", lambda: 2, 0)
            landed.append("asked")
    previous = qt_worker.set_synchronous(True)
    try:
        engine = ZoomEngine(None, reader, on_result, lambda _status: None)
        engine.request("a", "refine", lambda: 1, 0)
    finally:
        qt_worker.set_synchronous(previous)
    assert landed == ["a", "asked", "b"] and engine.idle()


# --- the export -----------------------------------------------------------------------------------------------

class _Cancelled(Exception):
    pass


def test_the_export_is_its_own_job_and_refuses_a_close_by_name(engine):
    gate = _Gate()
    ended, progress = [], []

    def work(should_stop, report):
        report(0.5)
        gate()
        if should_stop():
            raise _Cancelled
        return "written"
    assert engine.export(work, on_done=ended.append, on_error=ended.append, on_progress=progress.append)
    _wait(gate.reached.is_set)
    assert exit_guard.running_job(None) == "Exporting the zoom figure"
    assert not engine.export(work, on_done=ended.append, on_error=ended.append), "one export at a time"
    engine.cancel_all()                       # New drops the reads: an export has its own copy of the figure
    assert not engine.idle()
    engine.cancel_export()
    gate.open.set()
    wait_idle(engine)
    assert len(ended) == 1 and isinstance(ended[0], _Cancelled), "a cancel still ends, or a button stays disabled"
    assert progress == [0.5]


def test_an_export_lands_inline_under_sync_compute(inline):
    ended = []
    assert inline.export(lambda should_stop, report: "written", on_done=ended.append, on_error=ended.append)
    assert ended == ["written"] and inline.idle()
