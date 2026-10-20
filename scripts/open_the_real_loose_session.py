"""open_the_real_loose_session.py — open Herb's REAL 1.03 GB standalone session through the File menu.

MANUAL verification (not CI): it needs the desktop session Herb works in (napari's GL canvas) and the file
itself, and it takes a few minutes. Run from the repo root:

    PYTHONPATH=src python scripts/open_the_real_loose_session.py [--bundle PATH]

Why it exists. The 2026-10-10 change makes File ▸ Open Experiment or Session read a session bundle as well as
an experiment folder, because Herb could not find
``data/targeting/sessions/Well A1 Bright Field 40x 10_2_26.zip`` anywhere in the app. The flow and the unit
tests prove the route on fixtures of 280 MB and a few KB; this proves it on the 1.03 GB file his report was
about, which is the only thing that can show up a load that exhausts memory, takes minutes on the UI thread,
or lands without its image. Tidy fixtures have twice hidden multi-GB failures in this app.

What it asserts, in the operator's terms:

1. the File menu HAS the entry (by ``FILE_MENU_ENTRIES``, not by a spelled label),
2. its picker is answered with the real bundle and the load lands, with the image on screen,
3. the status box says what the file is — in no experiment, under no well — and names the one press that
   files it,
4. the READ ran on a worker thread (``_restore_sig`` holds its task), and
5. RSS after the load, and the longest single main-thread stall, are MEASURED and printed, so a
   regression that doubles either is visible.

Exits non-zero if any of those fails.

**Measured 2026-10-10** on the 1,111 MB bundle (Herb's own): 19 s end to end, RSS 609 → 2,618 MB, and one
main-thread stall of 15.6 s. That stall is the APPLY, not the read: ``_load_session`` reads and decodes in a
``qt_worker`` task and then applies on the main thread in ``_on_done``, because the images, overviews and
pyqtgraph items can only be built there. The window is therefore frozen for most of a big load, behind the
determinate "Restoring session" progress dialog, and that is pre-existing behaviour shared with
``Ctrl+Shift+O`` — not something this change introduced. The ceiling below is a catastrophe guard, not an
approval of 15.6 s; shrinking that stall would be its own piece of work.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

DEFAULT_BUNDLE = os.path.join("data", "targeting", "sessions", "Well A1 Bright Field 40x 10_2_26.zip")
#: A CATASTROPHE guard on the longest single main-thread stall, not a target: the apply is main-thread by
#: design and measured 15.6 s on the 1.1 GB bundle (see the module docstring). Something is badly wrong
#: above this -- a load that never yields at all, or one that got an order of magnitude slower.
MAX_UI_STALL_S = 60.0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", default=DEFAULT_BUNDLE, help="the standalone session .zip to open")
    args = ap.parse_args()
    bundle = os.path.abspath(args.bundle)
    if not os.path.isfile(bundle):
        print(f"FAIL: {bundle} is not there — pass --bundle PATH")
        return 2
    size_mb = os.path.getsize(bundle) / 1e6
    print(f"bundle: {bundle} ({size_mb:,.0f} MB)")

    from raman.app import gui_flows as F
    from raman.app import open_picker
    from raman.app.napari_explorer import OPEN_ENTRY
    from raman.core.qt_wait import wait_for

    results = []

    def _step(label, ok, detail=""):
        results.append(bool(ok))
        print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))

    def _ready(objs):
        from raman.app import gui_probe
        tw = objs["targeting_window"]
        _step(f"the File menu has “{OPEN_ENTRY}”", F.file_open_action(objs) is not None)
        if F.file_open_action(objs) is None:
            return
        before = F.log_text(tw)
        print(f"    RSS before the load: {F.rss_mb():,.0f} MB")
        stalls = []
        t0 = time.perf_counter()
        # The app's own Open window (2026-10-19), driven as an operator would answer it.
        with F.ModalDriver(open_picker.dialog_class(), F.answer_the_picker(bundle)) as picker, \
                F.DialogRecorder() as rec, \
                F.MessageBoxDriver() as boxes:
            F.file_open_action(objs).trigger()
            gui_probe.settle(300)
            last = time.perf_counter()
            while tw._state.get("_restoring"):
                gui_probe.settle(100)
                now = time.perf_counter()
                stalls.append(now - last)
                last = now
                if now - t0 > 1800:
                    break
            gui_probe.settle(600)
        took = time.perf_counter() - t0
        said = F.text_added(before, F.log_text(tw))
        _step("the picker was answered and the load landed",
              not tw._state.get("_restoring") and picker.error is None and len(picker.instances) == 1,
              f"{took:,.0f}s, windows={len(picker.instances)} picker={picker.error}")
        _step("the image is on screen, from that file",
              tw._state.get("bf_img") is not None
              and os.path.normcase(str(tw._state.get("session_path") or "")) == os.path.normcase(bundle),
              f"bf={'yes' if tw._state.get('bf_img') is not None else 'NO'} "
              f"session={os.path.basename(str(tw._state.get('session_path') or ''))!r}")
        _step("the status box says it is a standalone session, and how to file it",
              "standalone session" in said and "Press Save to create an experiment" in said,
              f"said={said.strip()[-300:]!r}")
        _step("no modal interrupted the open", not boxes.texts and not rec.texts,
              f"boxes={boxes.texts} warnings={rec.texts}")
        _step("the READ ran on a worker thread, not on the UI thread",
              tw._state.get("_restore_sig") is not None,
              f"task={type(tw._state.get('_restore_sig')).__name__}")
        worst = max(stalls) if stalls else 0.0
        _step(f"no single main-thread stall above the catastrophe ceiling ({MAX_UI_STALL_S:.0f}s)",
              worst < MAX_UI_STALL_S,
              f"longest={worst:.2f}s over {len(stalls)} pumps (the apply is main-thread by design)")
        print(f"    RSS after the load: {F.rss_mb():,.0f} MB")

    F.boot(_ready)
    ok = bool(results) and all(results)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
