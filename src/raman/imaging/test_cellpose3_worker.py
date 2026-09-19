"""Tests for the cyto3 cellpose-3 sidecar BRIDGE (parent side), with NO real cellpose.

The parent's job is process orchestration: spawn the child, stream its ``@@`` progress lines back to the
app's callbacks, forward a cancel by terminating it, and return the child's cell list (or raise on
failure). All of that is exercised here against a FAKE worker script that speaks the protocol — so these
run in the fast suite without a sidecar, a GPU, or cellpose installed.
"""
from __future__ import annotations

import sys

import numpy as np
import pytest

from raman.imaging import cellpose3_worker as w

# A stand-in for the real child: reads the spec, speaks the @@ protocol, writes a cell pickle. Its
# behaviour is chosen by $FAKE_MODE so one script covers success / slow / error / crash.
_FAKE = r'''
import sys, os, time, pickle
spec = pickle.load(open(sys.argv[1], "rb"))
mode = os.environ.get("FAKE_MODE", "normal")
def emit(*p):
    sys.stdout.write("@@" + " ".join(str(x) for x in p) + "\n"); sys.stdout.flush()
if spec.get("shapes"):
    emit("SHAPES", ",".join(sorted(spec["shapes"])))
if mode == "crash":
    sys.stderr.write("boom in the sidecar\n"); sys.exit(1)
emit("PLAN", 512, 1, 0.0)
if mode == "slow":
    for i in range(1, 100000):
        emit("PROGRESS", i, 100000); time.sleep(0.05)
emit("PROGRESS", 1, 1)
if spec.get("by_region"):
    emit("REGION", "A1", 1, 1, 2)
    emit("DROPPED", "A1", 3)
if mode == "error":
    out = {"ok": False, "error": "synthetic sidecar failure"}
else:
    out = {"ok": True, "cells": [{"id": 1, "x": 1.0, "y": 2.0, "area_px": 9, "outline": [[1, 2]]},
                                 {"id": 2, "x": 3.0, "y": 4.0, "area_px": 7, "outline": [[3, 4]]}]}
pickle.dump(out, open(spec["out"], "wb"))
'''


@pytest.fixture
def fake_worker(tmp_path, monkeypatch):
    """Point the bridge at the fake worker script instead of ``-m raman.imaging.cellpose3_worker``."""
    script = tmp_path / "fake_cp3_worker.py"
    script.write_text(_FAKE)
    monkeypatch.setattr(w, "_worker_cmd", lambda py, spec_path: [sys.executable, str(script), spec_path])
    return script


def _img():
    return np.zeros((8, 8), np.float32)


def test_bridge_returns_cells_and_streams_progress(fake_worker, monkeypatch):
    """The happy path: on_start fires before the child, plan + progress stream through, and the child's
    cell list comes back verbatim in the app's expected shape."""
    monkeypatch.setenv("FAKE_MODE", "normal")
    ev = []
    cells = w.run_cellpose3_segmentation(
        "ignored-python", _img(), 8, 8, diameter=0.0, knobs={}, margin=128,
        on_start=lambda: ev.append("start"),
        on_plan=lambda b, g, v: ev.append(("plan", b, g)),
        progress=lambda d, t: ev.append(("prog", d, t)))
    assert cells is not w.CANCELLED
    assert [c["id"] for c in cells] == [1, 2]
    assert set(cells[0]) == {"id", "x", "y", "area_px", "outline"}
    assert ev[0] == "start", ev
    assert ("plan", 512, True) in ev
    assert ("prog", 1, 1) in ev


def test_bridge_forwards_region_events_in_by_region_mode(fake_worker, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "normal")
    regions = []
    w.run_cellpose3_segmentation(
        "ignored-python", _img(), 8, 8, by_region=True, regions={"A1": (0, 0, 8, 8)},
        diameter=0.0, knobs={}, margin=128,
        on_region=lambda well, i, n, c: regions.append((well, i, n, c)))
    assert regions == [("A1", 1, 1, 2)]


def test_bridge_cancel_terminates_and_returns_cancelled(fake_worker, monkeypatch):
    """A cancel mid-run stops the child and returns the CANCELLED sentinel — never a half cell list that
    would look like a finished, sparse segmentation."""
    monkeypatch.setenv("FAKE_MODE", "slow")
    polls = {"n": 0}

    def cancel():
        polls["n"] += 1
        return polls["n"] > 3          # let a few progress ticks through, then cancel

    res = w.run_cellpose3_segmentation(
        "ignored-python", _img(), 8, 8, diameter=0.0, knobs={}, margin=128,
        is_cancelled=cancel, poll_s=0.02)
    assert res is w.CANCELLED


def test_bridge_propagates_a_child_error(fake_worker, monkeypatch):
    """A child that reports ok=False surfaces as a RuntimeError carrying its message."""
    monkeypatch.setenv("FAKE_MODE", "error")
    with pytest.raises(RuntimeError, match="synthetic sidecar failure"):
        w.run_cellpose3_segmentation("ignored-python", _img(), 8, 8,
                                     diameter=0.0, knobs={}, margin=128)


def test_bridge_raises_on_nonzero_child_exit(fake_worker, monkeypatch):
    """A child that dies before writing a result (non-zero exit) raises with its stderr, not a silent
    empty list."""
    monkeypatch.setenv("FAKE_MODE", "crash")
    with pytest.raises(RuntimeError, match="exited"):
        w.run_cellpose3_segmentation("ignored-python", _img(), 8, 8,
                                     diameter=0.0, knobs={}, margin=128)


def test_child_asserts_it_is_really_cellpose_3(monkeypatch):
    """The child's v3 self-check: a cellpose WITHOUT models.Cellpose is cellpose 4 and must raise (so the
    app never records model=cyto3 against cells cellpose-SAM actually produced); a cellpose WITH it
    passes. Guards the silent-wrong-provenance failure mode — no real cellpose needed."""
    import sys
    import types

    fake_cp = types.ModuleType("cellpose")
    fake_cp.version = "4.9.9"
    fake_models = types.ModuleType("cellpose.models")   # cellpose 4 shape: no `Cellpose` attribute
    monkeypatch.setitem(sys.modules, "cellpose", fake_cp)
    monkeypatch.setitem(sys.modules, "cellpose.models", fake_models)
    with pytest.raises(RuntimeError, match="cellpose 4"):
        w._assert_cellpose3()

    fake_models.Cellpose = object                        # cellpose 3 shape: `Cellpose` present
    w._assert_cellpose3()                                # must not raise


def test_dispatch_routes_protocol_lines_and_ignores_noise():
    """A stray non-protocol print from a dependency must not be mistaken for a callback."""
    seen = []
    w._dispatch("loading model, please wait", lambda *a: seen.append("plan"),
                lambda *a: seen.append("prog"), None)
    assert seen == []
    w._dispatch("@@PROGRESS 2 5", None, lambda d, t: seen.append((d, t)), None)
    w._dispatch("@@PLAN 256 1 3.0", lambda b, g, v: seen.append(("plan", b, g, v)), None, None)
    assert seen == [(2, 5), ("plan", 256, True, 3.0)]


def test_the_well_shapes_cross_the_sidecar_boundary_in_the_spec(fake_worker, monkeypatch):
    """cyto3 runs in another interpreter, so the shape has to be PICKLABLE data in the spec — a
    closure cannot cross, exactly as the CLAHE enhancement could not and became a spec dict. Without
    it the sidecar would keep every out-of-circle detection while the in-process path dropped them:
    the same run producing different cells depending on the model chosen."""
    monkeypatch.setenv("FAKE_MODE", "normal")
    seen = []
    shapes = {"A1": {"kind": "circle", "cx": 4.0, "cy": 4.0, "r": 3.0}}
    w.run_cellpose3_segmentation(
        "ignored-python", _img(), 8, 8, by_region=True, regions={"A1": (0, 0, 8, 8)},
        shapes=shapes, diameter=90.0, knobs={}, margin=128,
        on_region=lambda *a: None,
        on_shapes=lambda names: seen.append(names))
    assert seen == ["A1"], "the child never received the shapes"


def test_the_child_hands_the_shapes_to_the_driver_and_reports_what_it_dropped(
        tmp_path, monkeypatch, capsys):
    """The CHILD half, run in-process: the fake worker above replaces ``_run_child`` entirely, so it
    proves the shapes reach the spec but not that the child passes them on. Here the real
    ``_run_child`` runs the real ``run_segmentation_by_regions`` (only Cellpose is stubbed, and the
    cellpose-3 self-check), so a child that dropped ``shapes`` would keep the box-corner detection
    the in-process path drops, and one that dropped ``on_dropped`` would never tell the parent."""
    from raman.imaging import segment_mosaic as sm

    src = tmp_path / "src.npy"
    np.save(src, np.zeros((40, 40), np.float32))
    monkeypatch.setattr(w, "_assert_cellpose3", lambda: None)
    # Region-local, as Cellpose returns them: one at the crop centre (inside the disc), one in the
    # box corner (outside it).
    monkeypatch.setattr(sm, "run_segmentation_job", lambda read_block, W, H, **kw: [
        {"id": 1, "x": 20.0, "y": 20.0, "area_px": 9, "outline": [[20.0, 20.0]]},
        {"id": 2, "x": 1.0, "y": 1.0, "area_px": 9, "outline": [[1.0, 1.0]]}])
    spec = {"src_npy": str(src), "W": 40, "H": 40, "by_region": True,
            "regions": {"A1": (0, 0, 40, 40)},
            "shapes": {"A1": {"kind": "circle", "cx": 20.0, "cy": 20.0, "r": 19.0}},
            "diameter": 90.0, "knobs": {}, "margin": 128, "enhance": None}

    cells = w._run_child(spec)
    said = capsys.readouterr().out.splitlines()
    assert [(c["x"], c["y"]) for c in cells] == [(20.0, 20.0)], \
        "the child kept a detection outside the well's circle: it never gave the driver the shapes"
    assert "@@DROPPED A1 1" in said, f"the child never told the parent what it dropped: {said}"


def test_the_bridge_forwards_the_per_well_dropped_count(fake_worker, monkeypatch):
    monkeypatch.setenv("FAKE_MODE", "normal")
    dropped = []
    w.run_cellpose3_segmentation(
        "ignored-python", _img(), 8, 8, by_region=True, regions={"A1": (0, 0, 8, 8)},
        diameter=0.0, knobs={}, margin=128,
        on_dropped=lambda well, n: dropped.append((well, n)))
    assert dropped == [("A1", 3)]
