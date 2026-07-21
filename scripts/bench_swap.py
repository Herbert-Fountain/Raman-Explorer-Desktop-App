"""bench_swap.py — MANUAL timing bench for the Phase-1 M2 active-well swap (not CI).

Boots the real, fully-wired app (via napari_explorer.main() with napari.run() patched out, the same
way gui_capture does), loads a real session, wraps it as a 1-well Experiment, and times a SELF-SWAP
(reload the same well) through the real WellSwapDriver + swap_active. Reports swap-OUT (quiesce +
capture the outgoing state) vs swap-IN (materialize + rebuild + restore the destination) milliseconds
SEPARATELY — per design correction C6, swap-in dominates, and these numbers feed the M4 warm-swap
decision (if swap-in is already acceptable on Herb's ~1.6 GB session, M4 can be deprioritized).

Prints only — never asserts. A self-swap is the cleanest apples-to-apples reload timing (identical
data in and out), and it exercises the full production path (_load_session_path + forced-sync rebuild).

Runs on the NATIVE Qt platform (napari's GL canvas requires it) but paints invisibly via
``_CAPTURE_READY`` + ``WA_DontShowOnScreen``, so no window appears on the operator's screen.

Usage:
    python scripts/bench_swap.py /path/to/Save_Session.zip [--repeat N]

If no path is given it falls back to the app's default sessions dir + the newest *.zip there.
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(os.path.dirname(_HERE), "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)


def _pick_default_session():
    """Newest *.zip under ./sessions or the CWD, or None."""
    candidates = []
    for base in (os.path.join(os.getcwd(), "sessions"), os.getcwd()):
        candidates += glob.glob(os.path.join(base, "*.zip"))
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)


def _fmt(ms):
    return f"{ms:8.1f} ms" if ms < 10000 else f"{ms/1000:7.2f} s "


def run_bench(session_path, repeat=1, native=True):
    # The NATIVE Qt platform is REQUIRED, exactly as in gui_capture.run_capture: napari's vispy canvas
    # needs a real GL context, and QT_QPA_PLATFORM=offscreen makes its
    # glGetIntegerv(GL_MAX_TEXTURE_SIZE) probe die with GLError 1282 ("invalid operation") before any
    # timing runs. No window appears anyway: setting `_CAPTURE_READY` below flags the main window
    # WA_DontShowOnScreen. (This script previously defaulted to offscreen, so its own documented
    # invocation crashed; only `--native` worked.)
    os.environ.pop("QT_QPA_PLATFORM", None)

    import napari
    napari.run = lambda *a, **k: None                            # don't enter the blocking loop

    from raman.app import napari_explorer
    from raman.app.well_swap import WellSwapDriver
    from raman.session.experiment import import_legacy_session, swap_active

    results = {"rows": []}

    def on_ready(objs):
        try:
            objs["viewer"].window._qt_window.show()
        except Exception:
            pass

        # 1) Load the session (non-interactive) so the well is materialized once up front.
        load_path = objs["targeting_session_ops"].get("load_path")
        if load_path is None:
            print("ERROR: targeting_session_ops['load_path'] missing — cannot bench.")
            return
        t0 = time.perf_counter()
        load_path(session_path)
        print(f"initial load: {_fmt((time.perf_counter() - t0) * 1000)}  ({os.path.basename(session_path)})")

        # 2) Build the driver + a 1-well experiment; auto-confirm the (clean) dirty-guard just in case.
        objs["open_explore_window"]()
        # Force-build Explore's art for the loaded well so the first self-swap measures a warm reload,
        # not a cold first-build (the swap-in number we care about is the STEADY-STATE reload cost).
        objs["explore_source"].autobuild(sync=True)
        driver = WellSwapDriver.from_capture_objs(objs, confirm=lambda *a, **k: True)
        exp = import_legacy_session(session_path, well_id="A1")

        # 3) Time N self-swaps (reload the same well).
        for i in range(1, repeat + 1):
            timing = swap_active(exp, "A1", driver)
            if timing is None:
                print(f"  swap #{i}: ABORTED (dirty-decline or save-timeout) — unexpected for a clean self-swap")
                continue
            results["rows"].append(timing)
            print(f"  swap #{i}:  out(quiesce+capture) {_fmt(timing['out_ms'])}   "
                  f"in(load+rebuild+restore) {_fmt(timing['in_ms'])}")

        if results["rows"]:
            n = len(results["rows"])
            avg_out = sum(r["out_ms"] for r in results["rows"]) / n
            avg_in = sum(r["in_ms"] for r in results["rows"]) / n
            print("-" * 68)
            print(f"average over {n}:  out {_fmt(avg_out)}   in {_fmt(avg_in)}   "
                  f"(swap-in / swap-out = {avg_in / max(avg_out, 1e-6):.1f}x)")

    napari_explorer._CAPTURE_READY = on_ready
    saved_argv = sys.argv
    sys.argv = [sys.argv[0]]                                     # hide our args from main()'s argparse
    try:
        napari_explorer.main()
    except SystemExit:
        pass
    finally:
        sys.argv = saved_argv
    return results


def main():
    ap = argparse.ArgumentParser(description="Time a self-swap on a real session (swap-out vs swap-in).")
    ap.add_argument("session", nargs="?", default=None, help="path to a Save_Session*.zip")
    ap.add_argument("--repeat", type=int, default=3, help="number of self-swaps to time (default 3)")
    ap.add_argument("--native", action="store_true",
                    help="accepted for backwards compatibility; the native platform is now always used "
                         "(napari's GL canvas cannot start under QT_QPA_PLATFORM=offscreen)")
    args = ap.parse_args()

    session = args.session or _pick_default_session()
    if not session or not os.path.exists(session):
        print("No session found. Pass a path: python scripts/bench_swap.py /path/to/Save_Session.zip")
        raise SystemExit(2)
    print(f"benching swap on: {session}")
    run_bench(session, repeat=args.repeat, native=args.native)


if __name__ == "__main__":
    main()
