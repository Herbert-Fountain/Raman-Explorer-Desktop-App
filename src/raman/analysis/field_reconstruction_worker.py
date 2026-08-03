"""field_reconstruction_worker.py — run the Field Reconstruction compute in a SEPARATE PROCESS.

The accuracy-vs-N analysis is many small scikit-learn Gaussian-process fits — CPU-bound *Python* whose
hyper-parameter optimiser holds the GIL between its numpy calls. On a background THREAD
(``qt_worker.run_task``) it therefore still starves the GUI thread, so zooming Target Setup while it runs
stutters: the GIL is one lock for the whole process, and adding cores does not help. Running it in a
CHILD PROCESS gives it its own GIL, leaving the parent's GUI free. The parent-side helper blocks in
``subprocess.run`` (which releases the GIL) while the child computes.

The child imports ONLY the analysis core — never the app, Qt or napari — so launching it does not drag
the GUI into the child; it is a plain ``python -m`` process, NOT a multiprocessing spawn, so it never
re-imports the app's ``__main__``.

Invoked two ways:
  * ``python -m raman.analysis.field_reconstruction_worker <in.pkl> <out.pkl>`` — the child entry.
  * :func:`compute_reconstruction` — the parent-side helper the panel calls.
"""
import os
import pickle
import subprocess
import sys
import tempfile

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("field_recon_worker")


def _inprocess(payload):
    """Run the compute in THIS process (the fallback, and what the child itself runs)."""
    from raman.analysis.field_reconstruction import reconstruct_from_session
    return reconstruct_from_session(**payload)


def _subprocess(payload):
    """Pickle the inputs, run the child, wait (GIL released so the GUI runs), return the result."""
    in_fd, in_path = tempfile.mkstemp(suffix=".pkl", prefix="frecon_in_")
    out_fd, out_path = tempfile.mkstemp(suffix=".pkl", prefix="frecon_out_")
    os.close(in_fd)
    os.close(out_fd)
    try:
        with open(in_path, "wb") as fh:
            pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)
        env = dict(os.environ)
        # Give the child the parent's import path so ``-m raman.analysis...`` resolves whether the app
        # runs from a checkout (src on the path) or an install.
        env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
        env.pop("RAMAN_SYNC_COMPUTE", None)          # the child computes for real, never a test stub
        proc = subprocess.run(
            [sys.executable, "-m", "raman.analysis.field_reconstruction_worker", in_path, out_path],
            env=env, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"reconstruction subprocess exited {proc.returncode}: "
                               f"{(proc.stderr or '').strip()[-800:]}")
        with open(out_path, "rb") as fh:
            out = pickle.load(fh)
        if not out.get("ok"):
            raise RuntimeError(out.get("error", "unknown error in the reconstruction subprocess"))
        return out["result"]
    finally:
        for _p in (in_path, out_path):
            try:
                os.unlink(_p)
            except OSError:
                pass


def compute_reconstruction(payload):
    """Compute in a separate process so the CPU-bound GP fits cannot hold the GIL and starve the GUI.

    Falls back to an in-process compute when the subprocess cannot run (an odd environment, a packaging
    quirk) so the feature never BREAKS — the worst case is the old GUI-blocking behaviour, not a failure.
    In-process is forced when ``RAMAN_RECON_INPROCESS`` or ``RAMAN_SYNC_COMPUTE`` is set (the test
    convention, so the suite stays fast and does not spawn a child per compute)."""
    if os.environ.get("RAMAN_RECON_INPROCESS") or os.environ.get("RAMAN_SYNC_COMPUTE"):
        return _inprocess(payload)
    try:
        return _subprocess(payload)
    except Exception as exc:
        _logger.warning("field-recon subprocess unavailable (%s); computing in-process this once", exc)
        return _inprocess(payload)


def main(argv):
    """Child entry: unpickle the inputs, compute, pickle the result (or the error) back."""
    in_path, out_path = argv[1], argv[2]
    with open(in_path, "rb") as fh:
        payload = pickle.load(fh)
    try:
        out = {"ok": True, "result": _inprocess(payload)}
    except Exception as exc:
        import traceback
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"}
    with open(out_path, "wb") as fh:
        pickle.dump(out, fh, protocol=pickle.HIGHEST_PROTOCOL)


if __name__ == "__main__":
    main(sys.argv)
