"""cellpose3_worker.py — run a cyto3 segmentation in the cellpose-3 SIDECAR process.

cyto3 cannot run in the app's own interpreter (it ships cellpose 4 / cellpose-SAM, which cannot load the
older CNN weights — see :mod:`raman.imaging.cellpose3_env`). This module bridges the gap:

  * the CHILD entry (``python -m raman.imaging.cellpose3_worker <spec.pkl>``, run by the sidecar
    interpreter) reads a spec, runs the EXISTING :func:`raman.imaging.segment_mosaic.run_segmentation_job`
    (or ``run_segmentation_by_regions``) — which, under cellpose 3, loads ``cyto3`` automatically — and
    streams progress lines to stdout while writing the cell list to a pickle;
  * the PARENT helper :func:`run_cellpose3_segmentation` (called from the app's segmentation worker
    thread) spawns that child, marshals its progress lines back to the app's callbacks, forwards a
    cancel by TERMINATING the child, and returns the same cell list the in-process path returns.

Two invariants make this safe:

* **Import isolation.** The child is given ``PYTHONPATH=<src dir only>`` — never the parent's full
  ``sys.path`` — so it imports ``raman`` from the checkout but ``cellpose`` from the sidecar venv's own
  site-packages (cellpose 3), NOT the parent's cellpose 4. Leaking the parent's site-packages would
  re-import cellpose 4 and defeat the whole exercise.
* **Cancellation by process death.** A segmentation block is one Cellpose GPU call with no safe in-call
  interrupt. In-process that forces a cooperative between-blocks cancel; here the child owns its OWN GPU
  allocation in its OWN process, so the parent can simply ``terminate()`` it — the allocation dies with
  the child and cannot corrupt the parent's GPU state.
"""
from __future__ import annotations

import os
import pickle
import queue
import subprocess
import sys
import threading

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("cellpose3_worker")

#: Sentinel the parent returns when the run was cancelled (mirrors segment_mosaic.CANCELLED, but defined
#: here so importing this module never imports cellpose). The app compares by identity with its own
#: CANCELLED; the bridge maps between them.
CANCELLED = object()

_WORKER_MODULE = "raman.imaging.cellpose3_worker"


# --------------------------------------------------------------------------- #
# CHILD SIDE — runs under the cellpose-3 interpreter.
# --------------------------------------------------------------------------- #
def _build_enhance(spec):
    """Rebuild the CLAHE enhancement closure from the spec, or None. Mirrors the app's construction in
    ``_on_segment_mosaic`` so the sidecar enhances identically to the in-process path."""
    enh = spec.get("enhance")
    if not enh:
        return None
    import numpy as np
    from raman.imaging.contrast import clahe_enhance
    clip = float(enh["clahe_clip"])
    if enh.get("mode") == "both":               # (H,W,2): enhance BF (ch0), keep FL (ch1)
        def _e(a, _c=clip):
            return np.stack([clahe_enhance(a[..., 0], clip_limit=_c).astype(np.float32),
                             a[..., 1].astype(np.float32)], axis=-1)
        return _e
    return lambda a, _c=clip: clahe_enhance(a, clip_limit=_c)


def _assert_cellpose3():
    """Fail LOUDLY if the child resolved cellpose 4 instead of cellpose 3.

    ``segment_mosaic.make_cellpose_runner`` chooses cyto3 (v3) vs cpsam (v4) purely by
    ``hasattr(models, "Cellpose")`` — silently. If import isolation ever regresses (the sidecar drifts,
    someone installs the wrong cellpose into ``.cellpose3-venv``, a future edit leaks the parent's
    ``sys.path``), the child would run cellpose-SAM, SUCCEED, and the app would record ``model=cyto3``
    against cells that cyto3 never produced — a silent, scientifically wrong provenance record. This
    turns that into a caught error surfaced through the normal ``{ok: False}`` result. Run once per job:
    cheap next to loading the model, and it is the one guarantee that "cyto3" means cyto3."""
    from cellpose import models as _cpm
    if not hasattr(_cpm, "Cellpose"):
        ver = getattr(__import__("cellpose"), "version", "?")
        raise RuntimeError(
            f"the cyto3 sidecar resolved cellpose {ver} without models.Cellpose — that is cellpose 4 "
            "(cellpose-SAM), NOT cellpose 3, so it cannot run cyto3. Import isolation has failed; "
            "rebuild the sidecar: python tools/setup_cellpose3_env.py --force")


def _run_child(spec):
    """Run the segmentation described by ``spec`` and return its cell list (or the CANCELLED sentinel
    from segment_mosaic, which cannot occur here because the child passes no is_cancelled)."""
    import numpy as np
    from raman.imaging import segment_mosaic as seg

    _assert_cellpose3()                         # prove this really is the cellpose-3 sidecar
    src = np.load(spec["src_npy"])
    W, H = int(spec["W"]), int(spec["H"])
    diameter = spec["diameter"]
    knobs = spec["knobs"]
    margin = spec["margin"]
    enhance = _build_enhance(spec)

    def emit(*parts):
        # One newline-terminated protocol line, flushed so the parent sees progress live.
        sys.stdout.write("@@" + " ".join(str(p) for p in parts) + "\n")
        sys.stdout.flush()

    on_plan = lambda blk, gpu, vram: emit("PLAN", int(blk), int(bool(gpu)), float(vram))
    progress = lambda done, total: emit("PROGRESS", int(done), int(total))

    if spec.get("by_region"):
        on_region = lambda w, i, n, c: emit("REGION", w, int(i), int(n), int(c))
        on_dropped = lambda w, n: emit("DROPPED", w, int(n))
        return seg.run_segmentation_by_regions(
            src, spec["regions"], shapes=spec.get("shapes") or None, diameter=diameter,
            knobs=knobs, margin=margin, enhance=enhance,
            on_plan=on_plan, progress=progress, on_region=on_region, on_dropped=on_dropped)
    read_block = seg.make_array_reader(enhance(src) if enhance is not None else src)
    return seg.run_segmentation_job(
        read_block, W, H, diameter=diameter, knobs=knobs, margin=margin,
        on_plan=on_plan, progress=progress)


def main(argv):
    """Child entry: read the spec pickle named in argv[1], segment, write ``{ok, cells|error}`` to the
    spec's ``out`` path. Any exception is captured into the result file (never a bare traceback the
    parent has to scrape from stderr)."""
    with open(argv[1], "rb") as fh:
        spec = pickle.load(fh)
    try:
        cells = _run_child(spec)
        out = {"ok": True, "cells": cells}
    except Exception as exc:  # noqa: BLE001 — the whole point is to report, not crash
        import traceback
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"}
    with open(spec["out"], "wb") as fh:
        pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)


# --------------------------------------------------------------------------- #
# PARENT SIDE — runs in the app's segmentation worker thread.
# --------------------------------------------------------------------------- #
def _src_dir():
    """The directory to put on the child's PYTHONPATH: the parent of the ``raman`` package (``src``).

    ONLY this directory — deliberately not the parent's whole sys.path, which would expose the app's
    cellpose 4 to the child and shadow the sidecar's cellpose 3."""
    import raman
    return os.path.dirname(os.path.dirname(os.path.abspath(raman.__file__)))


def _worker_cmd(python_path, spec_path):
    """The child command line. A seam for tests to substitute a fake worker without a real sidecar."""
    return [python_path, "-m", _WORKER_MODULE, spec_path]


def _dispatch(line, on_plan, progress, on_region, on_dropped=None, on_shapes=None):
    """Route one child stdout line to the matching callback. Non-protocol lines are logged and ignored,
    so a stray print in a dependency cannot desync the stream."""
    if not line.startswith("@@"):
        if line.strip():
            _logger.debug("cellpose3 child: %s", line)
        return
    parts = line[2:].split()
    kind = parts[0] if parts else ""
    try:
        if kind == "PLAN" and on_plan is not None:
            on_plan(int(parts[1]), bool(int(parts[2])), float(parts[3]))
        elif kind == "PROGRESS" and progress is not None:
            progress(int(parts[1]), int(parts[2]))
        elif kind == "REGION" and on_region is not None:
            on_region(parts[1], int(parts[2]), int(parts[3]), int(parts[4]))
        elif kind == "DROPPED" and on_dropped is not None:
            on_dropped(parts[1], int(parts[2]))
        elif kind == "SHAPES" and on_shapes is not None:
            on_shapes(parts[1])
    except Exception:
        _logger.debug("could not parse child line %r", line, exc_info=True)


def run_cellpose3_segmentation(python_path, src, W, H, *, by_region=False, regions=None,
                               shapes=None, diameter, knobs, margin, enhance=None,
                               on_start=None, on_plan=None, progress=None, on_region=None,
                               on_dropped=None, on_shapes=None, is_cancelled=None, poll_s=0.05):
    """Run a cyto3 segmentation in the sidecar and return its cell list (or :data:`CANCELLED`).

    Signature-compatible with the in-process ``run_segmentation_job`` / ``run_segmentation_by_regions``
    so the app's ``_work`` closure can call either. ``src`` is the in-memory image (2-D, or (H,W,2) for
    combined BF+FL); ``enhance`` is a spec dict ``{"clahe_clip": float, "mode": "bf"|"both"}`` (NOT a
    closure — it has to cross the process boundary) or None. ``shapes`` is the per-well circle map
    (plain dicts of floats, so it pickles). Progress callbacks fire on the CALLING thread as the child
    streams them. If ``is_cancelled`` turns true the child is terminated and
    :data:`CANCELLED` is returned; a non-zero child exit with no result raises ``RuntimeError``."""
    import numpy as np
    import tempfile
    src_fd, src_npy = tempfile.mkstemp(suffix=".npy", prefix="cp3seg_src_")
    spec_fd, spec_path = tempfile.mkstemp(suffix=".pkl", prefix="cp3seg_spec_")
    out_fd, out_path = tempfile.mkstemp(suffix=".pkl", prefix="cp3seg_out_")
    for fd in (src_fd, spec_fd, out_fd):
        os.close(fd)
    try:
        np.save(src_npy, np.asarray(src))
        spec = {"src_npy": src_npy, "W": int(W), "H": int(H), "by_region": bool(by_region),
                "regions": regions or {},
                # Plain dicts of floats: PICKLABLE by construction, like the CLAHE `enhance` spec and
                # unlike a closure. The child re-runs the SAME engine, so in-process and sidecar drop
                # the same detections — otherwise the model chosen would change the cell list.
                "shapes": shapes or {},
                "diameter": diameter, "knobs": knobs, "margin": margin,
                "enhance": enhance, "out": out_path}
        with open(spec_path, "wb") as fh:
            pickle.dump(spec, fh, protocol=pickle.HIGHEST_PROTOCOL)
        env = dict(os.environ)
        env["PYTHONPATH"] = _src_dir()          # src ONLY — never the parent's cellpose 4 (see module doc)
        env.pop("RAMAN_SYNC_COMPUTE", None)
        if on_start is not None:
            on_start()
        proc = subprocess.Popen(_worker_cmd(python_path, spec_path), env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        q: "queue.Queue[str]" = queue.Queue()
        err: list = []
        t_out = threading.Thread(target=lambda: [q.put(ln) for ln in proc.stdout], daemon=True)
        t_err = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
        t_out.start(); t_err.start()
        cancelled = False
        while True:
            try:
                _dispatch(q.get(timeout=poll_s).rstrip("\n"), on_plan, progress, on_region,
                          on_dropped, on_shapes)
                continue                        # drain the queue before checking liveness/cancel
            except queue.Empty:
                pass
            if is_cancelled is not None and is_cancelled():
                cancelled = True
                _terminate(proc)
                break
            if proc.poll() is not None:
                break
        t_out.join(timeout=2.0)
        while not q.empty():                    # dispatch anything buffered after the child exited
            _dispatch(q.get_nowait().rstrip("\n"), on_plan, progress, on_region,
                      on_dropped, on_shapes)
        proc.wait()
        t_err.join(timeout=2.0)
        if cancelled:
            return CANCELLED
        if proc.returncode != 0:
            raise RuntimeError(f"cyto3 sidecar exited {proc.returncode}: "
                               f"{''.join(err).strip()[-800:]}")
        with open(out_path, "rb") as fh:
            result = pickle.load(fh)
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "unknown error in the cyto3 sidecar"))
        return result["cells"]
    finally:
        for p in (src_npy, spec_path, out_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def _terminate(proc):
    """Stop the child, escalating to kill if it does not go quietly. It owns its own GPU, so this is the
    safe way to cancel — no cooperative between-blocks dance needed."""
    try:
        proc.terminate()
        proc.wait(timeout=5.0)
    except Exception:
        try:
            proc.kill()
        except Exception:
            _logger.debug("could not kill cyto3 child", exc_info=True)


if __name__ == "__main__":
    main(sys.argv)
