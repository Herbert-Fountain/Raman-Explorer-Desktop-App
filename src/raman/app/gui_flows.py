"""gui_flows.py — drive the REAL application the way an operator does, and report what they'd see.

``gui_capture`` renders panels; this drives *workflows*. It boots the actual app through the same
``_CAPTURE_READY`` seam, then finds widgets **by their visible label** and clicks them, because that
is what an operator does — they do not call ``_on_draw_slide_regions``, they look for a button that
says "Draw Slide Regions" and press it.

Why this exists: the multi-coverslip workflow shipped with unit tests over its coordinate maths, its
callbacks and its panel construction, all green, while the operator could not complete a single step.
Every one of those tests asserted something *behind* the button. Nothing pressed it. A flow here
fails if an operator would be stuck, which is the only definition of "works" that matters.

Two things are captured that a normal test cannot see:

* **Modal dialogs are intercepted, not shown.** ``dialogs.warn``/``info``/``error`` are recorded, so
  "the click popped a warning and did nothing" is a visible, assertable outcome rather than silence.
* **A modal ``exec()`` is driven.** The region dialog blocks on ``exec()``; the driver replaces it so
  a scripted interaction (drag a box, choose a well, press OK) runs in its place and the flow can
  assert on what the dialog actually did.

Run one flow:

    python -m raman.app.gui_flows --flow slide_regions

Exit code is non-zero if any step fails, so this is usable as a validation gate.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

_STEPS: list[dict] = []


# --- reporting ---------------------------------------------------------------------------------

def step(name, ok, detail=""):
    _STEPS.append({"name": name, "ok": bool(ok), "detail": str(detail)})
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return ok


def report():
    bad = [s for s in _STEPS if not s["ok"]]
    print("\n" + "=" * 78)
    print(f"{len(_STEPS) - len(bad)}/{len(_STEPS)} steps passed")
    for s in bad:
        print(f"  FAILED: {s['name']} — {s['detail']}")
    print("=" * 78, flush=True)
    return 0 if not bad else 1


# --- widget lookup, the way an operator finds things -------------------------------------------

def find_widgets(root, cls, text=None, visible_only=False):
    """Every ``cls`` under ``root``, optionally whose visible text contains ``text``."""
    out = []
    for w in root.findChildren(cls):
        if visible_only and not w.isVisibleTo(root):
            continue
        if text is None:
            out.append(w)
            continue
        label = ""
        for getter in ("text", "title", "windowTitle"):
            fn = getattr(w, getter, None)
            if callable(fn):
                try:
                    label = fn() or ""
                except Exception:
                    label = ""
            if label:
                break
        if text.lower() in str(label).lower():
            out.append(w)
    return out


def click(root, text, cls=None):
    """Press the button an operator would press. Raises if it is missing or disabled."""
    from qtpy.QtWidgets import QPushButton
    cls = cls or QPushButton
    hits = find_widgets(root, cls, text)
    if not hits:
        raise AssertionError(f"no {cls.__name__} labelled {text!r} anywhere in the window")
    btn = hits[0]
    if not btn.isEnabled():
        raise AssertionError(f"{text!r} is DISABLED — an operator cannot press it "
                             f"(tooltip: {btn.toolTip()!r})")
    btn.click()
    return btn


# --- interception ------------------------------------------------------------------------------

class DialogRecorder:
    """Records dialogs.warn/info/error instead of showing them (they are modal and would block).

    It still RESOLVES THE OWNER through ``dialogs.main_parent`` and builds the real box. Replacing
    the whole function is what let a live bug hide from this harness: every call site passed a
    ``pathlib.Path`` as the owner, ``main_parent`` returned the Path's ``.root`` *string*, and
    ``QMessageBox(str)`` raised TypeError inside a Qt slot — so the button did nothing. The recorder
    short-circuited all of that and cheerfully reported the message text. Anything that raises while
    resolving or constructing is recorded in ``errors`` and surfaces as a failed step.
    """

    def __init__(self):
        self.messages = []
        self.errors = []
        self._orig = {}

    def __enter__(self):
        from raman.app import dialogs
        for name in ("warn", "info", "error"):
            fn = getattr(dialogs, name, None)
            if fn is None:
                continue
            self._orig[name] = fn
            setattr(dialogs, name, self._make(name))
        return self

    def _make(self, kind):
        from qtpy.QtWidgets import QMessageBox
        from raman.app import dialogs

        def _rec(owner=None, text="", *a, **k):
            msg = text if isinstance(text, str) else ""
            self.messages.append((kind, msg))
            try:                       # exercise the real parent resolution + construction, never exec
                dialogs._build_message_box(owner, "Warning", msg,
                                           QMessageBox.StandardButton.Ok,
                                           QMessageBox.StandardButton.Ok)
            except Exception as exc:
                self.errors.append(f"{kind}({owner!r}): {type(exc).__name__}: {exc}")
            return None
        return _rec

    def __exit__(self, *exc):
        from raman.app import dialogs
        for name, fn in self._orig.items():
            setattr(dialogs, name, fn)
        return False

    @property
    def texts(self):
        return [m for _k, m in self.messages]


_MISSING = object()


class ModalDriver:
    """Replaces ``exec()`` on a dialog class so a scripted interaction runs instead of blocking.

    Restores the class's OWN ``exec`` attribute, not whatever it inherited. ``_CaptureSplitDialog``
    does not define ``exec``, so ``cls.exec`` reads the unbound ``QDialog.exec``; writing that back
    into the subclass's ``__dict__`` leaves it unable to bind, and the dialog can never be opened
    again in that process — a booby trap for the first flow that opens it twice.
    """

    def __init__(self, cls, interact, accept=True):
        self.cls, self.interact, self.accept = cls, interact, accept
        self.instances = []
        self.error = None
        self._orig = _MISSING

    def __enter__(self):
        self._orig = self.cls.__dict__.get("exec", _MISSING)

        def _exec(dlg, *a, **k):
            self.instances.append(dlg)
            try:
                self.interact(dlg)
            except Exception as exc:          # a failed interaction must not look like a cancel
                self.error = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
                return 0
            return 1 if self.accept else 0

        self.cls.exec = _exec
        return self

    def __exit__(self, *exc):
        if self._orig is _MISSING:
            try:
                delattr(self.cls, "exec")       # it had none of its own: remove ours, don't shadow
            except AttributeError:
                pass
        else:
            self.cls.exec = self._orig
        return False


# --- boot --------------------------------------------------------------------------------------

def boot(on_ready):
    """Start the real application headless and hand ``on_ready`` the seam objects.

    The NATIVE Qt platform is used, not ``offscreen``: napari's vispy canvas asks for a real GL
    context at construction and dies with ``GLError(invalid operation)`` without one. The window
    stays invisible because the capture seam flags it ``WA_DontShowOnScreen`` — the same trick
    ``gui_capture`` relies on.
    """
    os.environ.pop("QT_QPA_PLATFORM", None)
    import napari
    napari.run = lambda *a, **k: None
    from raman.app import napari_explorer
    napari_explorer._CAPTURE_READY = on_ready
    saved = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        napari_explorer.main()
    finally:
        sys.argv = saved
        napari_explorer._CAPTURE_READY = None


def make_slide(path, coverslips=3, shape=(957, 2710)):
    """A synthetic slide holding N bright coverslips on a dark background.

    957x2710 strides to a 479x1355 preview — the same preview geometry as the operator's real
    9569x27100 Axioscan export, which is the geometry that broke automatic box placement.
    """
    import numpy as np
    import tifffile
    h, w = shape
    img = np.full((h, w, 3), 3000, dtype=np.uint16)
    rng = np.random.default_rng(0)
    band = w // coverslips
    for k in range(coverslips):
        x0 = k * band + band // 12
        x1 = (k + 1) * band - band // 12
        img[h // 20: h - h // 20, x0:x1, :] = 26000
        ys = rng.integers(h // 15, h - h // 15, 3000)
        xs = rng.integers(x0 + 10, x1 - 10, 3000)
        img[ys, xs, :] = 11000
    tifffile.imwrite(str(path), img, tile=(256, 256))
    return path


# --- the flow ----------------------------------------------------------------------------------

def flow_slide_regions(objs, workdir, slide=None, fl=None, save_wells=False):
    """An operator with one slide of three coverslips: open an experiment, load the slide, draw a
    box round each coverslip, assign a well to each, and commit.

    ``slide``/``fl`` point the flow at a REAL export instead of the synthetic stand-in — worth doing
    at least once per change, because a real whole-slide image is three orders of magnitude larger
    than any fixture and has already produced two failures no fixture reproduced. ``save_wells``
    additionally runs "Save Slide Wells", which re-reads the bright field to cut each coverslip out.
    """
    import time

    from qtpy.QtWidgets import QCheckBox, QPushButton
    from raman.app import capture_split_dialog as csd
    from raman.app import gui_probe

    tw = objs["targeting_window"]
    ctrl = objs["experiment_controller"]

    exp_dir = Path(workdir) / "Harness Experiment.rexp"
    made = ctrl.new_experiment(str(exp_dir)) if callable(getattr(ctrl, "new_experiment", None)) else None
    step("an experiment can be created", made is not False and exp_dir.exists(),
         f"{exp_dir}  (returned {made!r})")

    central = objs["open_targeting_setup_window"]()
    gui_probe.settle(600)
    step("Targeting Setup opens", central is not None)

    root = central
    btns = find_widgets(root, QPushButton, "Draw Slide Regions")
    step("an operator can SEE a 'Draw Slide Regions' button", bool(btns),
         f"found {len(btns)}")
    if not btns:
        return

    # --- press it with no bright field loaded: must EXPLAIN, not sit silent -------------------
    with DialogRecorder() as rec:
        click(root, "Draw Slide Regions")
        gui_probe.settle(200)
    step("with no slide loaded the click explains itself", bool(rec.texts),
         f"messages={rec.texts}")
    step("  ...and that message can actually be SHOWN", not rec.errors, f"{rec.errors}")

    # Save Slide Wells is reachable from the very start and its guard messages go through the same
    # owner resolution, so press it here too — its slot had no exception handler at all.
    with DialogRecorder() as rec_s:
        save_btn = find_widgets(root, QPushButton, "Save Slide Wells")
        if save_btn and save_btn[0].isEnabled():
            save_btn[0].click()
            gui_probe.settle(200)
    step("  ...and so can Save Slide Wells' guard messages", not rec_s.errors, f"{rec_s.errors}")

    # --- load a slide the way the operator does ------------------------------------------------
    if slide:
        size_mb = os.path.getsize(slide) / 1e6
        print(f"    using the REAL slide: {slide}  ({size_mb:.0f} MB)", flush=True)
    else:
        slide = make_slide(Path(workdir) / "harness_slide.tif")
    t0 = time.time()
    tw._load_bf_async(str(slide))
    for _ in range(600):                          # a whole-slide export takes a while to decode
        gui_probe.settle(250)
        if (tw._state or {}).get("bf_path"):
            break
    step("the slide loads", bool((tw._state or {}).get("bf_path")),
         f"{time.time() - t0:.0f}s; bf_path={(tw._state or {}).get('bf_path')!r}")

    # --- press it for real ----------------------------------------------------------------------
    seen = {}

    def interact(dlg):
        seen["dialog"] = dlg
        seen["rows_on_open"] = len(dlg._rows)
        seen["can_drag"] = bool(getattr(dlg, "_viewbox", None)
                                and getattr(dlg._viewbox, "draw_enabled", False))
        ih, iw = dlg._image.shape[:2]
        band = iw / 3.0
        # drag a box over the first coverslip, then let the other two copy its size
        dlg._on_box_drawn(0.03 * iw, 0.06 * ih, band * 0.85, ih * 0.85)
        seen["after_drag"] = len(dlg._rows)
        dlg.add_region()
        dlg.add_region()
        for row, wid in zip(dlg._rows, ("A2", "A4", "A6")):
            idx = row[1].findData(wid)
            if idx >= 0:
                row[1].setCurrentIndex(idx)
        seen["sizes"] = [(round(float(r[0].size()[0]), 1), round(float(r[0].size()[1]), 1))
                         for r in dlg._rows]
        seen["validate"] = dlg.validate()
        seen["assignments"] = dict(dlg.assignments())

    t0 = time.time()
    with DialogRecorder() as rec2, ModalDriver(csd._CaptureSplitDialog, interact) as drv:
        click(root, "Draw Slide Regions")
        gui_probe.settle(1500)
    open_s = time.time() - t0

    step("clicking it OPENS the region dialog", bool(drv.instances),
         f"{open_s:.1f}s; dialogs opened={len(drv.instances)}; warnings={rec2.texts}")
    if not drv.instances:
        return
    step("the interaction did not raise", drv.error is None, drv.error or "")
    step("dragging on the image creates a box", seen.get("after_drag") == 1,
         f"rows after one drag={seen.get('after_drag')}, drag enabled={seen.get('can_drag')}")
    sizes = seen.get("sizes") or []
    step("the other boxes copy that size", len(sizes) == 3 and len(set(sizes)) == 1, f"{sizes}")
    step("the split is valid (no overlap)", seen.get("validate") is None,
         repr(seen.get("validate")))
    step("three wells were assigned", sorted(seen.get("assignments") or {}) == ["A2", "A4", "A6"],
         f"{sorted(seen.get('assignments') or {})}")

    regions = (tw._state or {}).get("slide_regions") or {}
    step("the regions reach the app state", sorted(regions) == ["A2", "A4", "A6"], f"{sorted(regions)}")

    chks = find_widgets(root, QCheckBox, "Segment each coverslip separately")
    step("'Segment each coverslip separately' unlocks once regions exist",
         bool(chks) and chks[0].isEnabled(),
         f"found={len(chks)} enabled={chks[0].isEnabled() if chks else None}")

    save = find_widgets(root, QPushButton, "Save Slide Wells")
    step("'Save Slide Wells' unlocks once regions exist",
         bool(save) and save[0].isEnabled(),
         f"found={len(save)} enabled={save[0].isEnabled() if save else None}")

    # Drawing the regions already registers the wells (commit_capture calls ensure_well), so assert
    # that HERE — attributing it to Save Slide Wells would be reading the right result off the wrong
    # step, and would keep passing if Save were broken.
    exp = objs["experiment_controller"].get_experiment()
    wells = sorted((getattr(exp, "wells", {}) or {}))
    step("drawing the regions registers the wells", wells == ["A2", "A4", "A6"], f"{wells}")
    for wid in wells:
        src = getattr(exp.wells[wid], "source", None) or {}
        step(f"  well {wid} records its crop source",
             src.get("kind") == "crop" and bool(src.get("roi")), f"{src}")

    if not save_wells:
        return

    # --- Save Slide Wells ------------------------------------------------------------------------
    def _rss_mb():
        try:
            import psutil
            return psutil.Process(os.getpid()).memory_info().rss / 1e6
        except Exception:
            return float("nan")

    with DialogRecorder() as rec3:
        click(root, "Save Slide Wells")
        gui_probe.settle(1500)
    step("with no cells, Save Slide Wells REFUSES and says why",
         any("segment" in m.lower() for m in rec3.texts), f"messages={rec3.texts}")

    # Distribution and cropping are the heavy, untested half, and reaching them through Cellpose on a
    # 259-megapixel slide would take ~40 minutes. Stand in for segmentation by placing cells directly,
    # which exercises the REAL split + crop + per-well write against the REAL image. This validates
    # the path, NOT segmentation quality.
    regions = dict((tw._state or {}).get("slide_regions") or {})
    fake = []
    cid = 1
    for _wid, (rx, ry, rw, rh) in sorted(regions.items()):
        for k in range(5):
            cx = float(rx) + rw * (0.25 + 0.1 * k)
            cy = float(ry) + rh * 0.5
            fake.append({"id": cid, "centroid": (cx, cy), "area": 120.0,
                         "outline": [[cx - 5, cy - 5], [cx + 5, cy - 5],
                                     [cx + 5, cy + 5], [cx - 5, cy + 5]]})
            cid += 1
    tw._state["mosaic_cells"] = fake
    step("stand-in cells placed inside the drawn regions", len(fake) == 15, f"{len(fake)} cells")

    # save_slide_wells is deliberately synchronous, so the click returns only once it is finished.
    before, t0 = _rss_mb(), time.time()
    with DialogRecorder() as rec4:
        try:
            click(root, "Save Slide Wells")
            gui_probe.settle(1000)
            crashed = None
        except Exception as exc:
            crashed = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
    step("Save Slide Wells runs on the real image without raising", crashed is None,
         f"{crashed or ''} {time.time() - t0:.0f}s, RSS {before:.0f}->{_rss_mb():.0f} MB; "
         f"messages={rec4.texts}")

    exp = objs["experiment_controller"].get_experiment()
    for wid in sorted(getattr(exp, "wells", {}) or {}):
        bundle = getattr(exp.wells[wid], "bundle_path", None)
        step(f"  well {wid} has a saved bundle", bool(bundle), f"{bundle}")


FLOWS = {"slide_regions": flow_slide_regions}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Drive the real app as an operator would.")
    ap.add_argument("--flow", default="slide_regions", choices=sorted(FLOWS))
    ap.add_argument("--keep", action="store_true", help="keep the temporary work directory")
    ap.add_argument("--slide", default=None,
                    help="run against a REAL slide export instead of the synthetic stand-in")
    ap.add_argument("--fl", default=None, help="optional fluorescence tiff to load alongside")
    ap.add_argument("--save-wells", action="store_true",
                    help="also press 'Save Slide Wells' (re-reads the slide to cut each coverslip)")
    args = ap.parse_args(argv)

    workdir = tempfile.mkdtemp(prefix="raman_flow_")
    rc = {"code": 1}
    print(f"\nFLOW: {args.flow}   (workdir {workdir})\n" + "-" * 78, flush=True)

    def on_ready(objs):
        try:
            FLOWS[args.flow](objs, workdir, slide=args.slide, fl=args.fl,
                             save_wells=args.save_wells)
        except Exception as exc:
            step(f"flow {args.flow} ran to completion", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        finally:
            rc["code"] = report()

    boot(on_ready)
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return rc["code"]


if __name__ == "__main__":
    sys.exit(main())
