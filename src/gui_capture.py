"""gui_capture.py — a headless "contact sheet" of the whole app, from a real session, in ONE run.

Boots the REAL, fully-wired app (via napari_explorer.main() with napari.run() patched out and the
capture-ready seam registered), loads a real session bundle, then drives every window mode through the
actual ModeRouter and screenshots each panel + the napari GL canvas — writing all PNGs, widget trees,
and a report.md into an output dir. Designed so one invocation captures everything the reviewer needs,
with no window ever appearing on screen (WA_DontShowOnScreen).

    python -m gui_capture --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip --out out/gui

Everything here is test-support; it never runs in the app's normal path.
"""
import argparse
import os
import sys
import time
import traceback


# Central-widget modes to capture (dock modes Setup/Analysis restore the napari canvas, handled below).
CENTRAL_MODES = ["Targeting Setup", "Explore", "Results", "Help"]


def _grab_and_tree(gp, widget, base_path, rec):
    """Screenshot ``widget`` to ``<base>.png`` and dump its widget tree to ``<base>.tree.txt``; fill rec."""
    png = base_path + ".png"
    _p, size = gp.save_grab(widget, png)
    rec["png"], rec["size"] = png, size
    tp = base_path + ".tree.txt"
    with open(tp, "w", encoding="utf-8") as f:
        f.write(gp.tree(widget))
    rec["tree"] = tp


# ---- interaction scenarios: named sequences that DRIVE the app and capture the reaction ----------
# Each takes (objs, out_dir, settle_ms, cap) and captures one or more named frames via cap(). Run with
# `--scenario <name>` (or run_capture(..., scenario=<name>)); goldens for these live in gui_golden/.
def _scenario_band_a_1700(objs, out_dir, settle_ms, cap):
    """Explore -> set Band A center 1440 -> 1700; the two-band scatter x-axis relabels to
    '1700 +/- 50 cm-1'. Pins that reactive spinbox->axis behaviour."""
    import gui_probe as gp
    from qtpy.QtWidgets import QAbstractSpinBox
    router = objs["mode_router"]
    qtw = objs["viewer"].window._qt_window

    def _do(rec):
        router.switch("Explore")
        gp.settle(settle_ms)
        central = qtw.centralWidget()
        spin = gp.find(central, QAbstractSpinBox, value=1440)
        if spin is None:
            raise RuntimeError("Band A spinbox (value 1440) not found on Explore")
        gp.set_value(spin, 1700)
        gp.settle(1500)
        _grab_and_tree(gp, central, os.path.join(out_dir, "explore_band_a_1700"), rec)

    cap("explore_band_a_1700", "scenario", _do)


_SCENARIOS = {"band_a_1700": _scenario_band_a_1700}


def run_capture(session_path, out_dir, settle_ms=2500, scenario=None):
    os.environ.pop("QT_QPA_PLATFORM", None)          # native platform: real fonts + real GPU
    os.makedirs(out_dir, exist_ok=True)

    import napari
    napari.run = lambda *a, **k: None                # don't enter the blocking loop

    import napari_explorer
    import gui_probe

    results = []          # dicts: {name, kind, png, size, tree, error}
    meta = {"session": session_path, "out": out_dir}

    def _cap(name, kind, fn):
        rec = {"name": name, "kind": kind, "png": None, "size": None, "tree": None, "error": None}
        try:
            fn(rec)
        except Exception as exc:
            rec["error"] = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
        results.append(rec)

    def on_ready(objs):
        viewer = objs["viewer"]
        router = objs["mode_router"]
        qtw = viewer.window._qt_window
        try:
            qtw.show()                                # WA_DontShowOnScreen set in the seam → invisible
        except Exception:
            pass
        gui_probe.settle(300)

        # 1) Load the real session (non-interactive) so panels render populated.
        load_path = objs["targeting_session_ops"].get("load_path")
        if load_path is None:
            meta["load_error"] = "targeting_session_ops['load_path'] missing"
        else:
            t0 = time.time()
            load_path(session_path)
            gui_probe.settle(settle_ms)               # let apply + deferred/threaded work settle
            meta["load_seconds"] = round(time.time() - t0, 1)

        # 2) An interaction SCENARIO (drive widgets, capture the reaction) OR the default static tour.
        if scenario is not None:
            runner = _SCENARIOS.get(scenario)
            if runner is None:
                meta["scenario_error"] = f"unknown scenario {scenario!r} (have {sorted(_SCENARIOS)})"
            else:
                runner(objs, out_dir, settle_ms, _cap)
            return

        # Default: each full-window mode, switched through the REAL router, + the napari canvas.
        for name in CENTRAL_MODES:
            def _do(rec, _name=name):
                router.switch(_name)
                gui_probe.settle(settle_ms if _name in ("Explore", "Results") else 800)
                central = qtw.centralWidget()
                if central is None:
                    raise RuntimeError("no central widget after switch")
                _grab_and_tree(gui_probe, central, os.path.join(out_dir, _slug(_name)), rec)
            _cap(name, "central", _do)

        def _canvas(rec):
            router.switch("Setup")            # dock mode restores the napari canvas as central
            gui_probe.settle(800)
            png = os.path.join(out_dir, "napari_canvas.png")
            gui_probe.save_canvas(viewer, png)
            rec["png"] = png
        _cap("napari canvas", "canvas", _canvas)

    napari_explorer._CAPTURE_READY = on_ready
    # main() runs its OWN argparse over sys.argv (--config/--map-id); hide our --session/--out from it so
    # it uses defaults. (Pass-through config could be added here later if needed.)
    _saved_argv = sys.argv
    sys.argv = [sys.argv[0]]
    try:
        napari_explorer.main()
    except SystemExit:
        pass
    finally:
        sys.argv = _saved_argv

    _write_report(out_dir, meta, results)
    return out_dir, meta, results


def _slug(name):
    return name.lower().replace(" ", "_")


def _write_report(out_dir, meta, results):
    lines = ["# GUI capture report", ""]
    lines.append(f"- session: `{meta.get('session')}`")
    if "load_seconds" in meta:
        lines.append(f"- session load: {meta['load_seconds']}s")
    if meta.get("load_error"):
        lines.append(f"- **load error:** {meta['load_error']}")
    lines.append("")
    lines.append("| mode | kind | image | size | status |")
    lines.append("|------|------|-------|------|--------|")
    for r in results:
        img = os.path.basename(r["png"]) if r.get("png") else "—"
        size = f"{r['size'][0]}x{r['size'][1]}" if r.get("size") else "—"
        status = "OK" if not r.get("error") else f"ERROR: {r['error']}"
        lines.append(f"| {r['name']} | {r['kind']} | {img} | {size} | {status} |")
    lines.append("")
    ok = sum(1 for r in results if not r.get("error") and r.get("png"))
    lines.append(f"Captured {ok}/{len(results)} targets → `{out_dir}`")
    with open(os.path.join(out_dir, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Headless GUI contact-sheet capture.")
    ap.add_argument("--session", required=True, help="path to a Save_Session_*.zip bundle")
    ap.add_argument("--out", required=True, help="output directory for PNGs + report.md")
    ap.add_argument("--settle-ms", type=int, default=2500)
    ap.add_argument("--scenario", default=None,
                    help=f"drive an interaction scenario instead of the static tour: {sorted(_SCENARIOS)}")
    args = ap.parse_args(argv)
    out_dir, meta, results = run_capture(args.session, args.out, settle_ms=args.settle_ms,
                                         scenario=args.scenario)
    ok = sum(1 for r in results if not r.get("error") and r.get("png"))
    print(f"[gui_capture] {ok}/{len(results)} captured -> {out_dir}", flush=True)
    for r in results:
        print(f"  {'OK ' if not r.get('error') else 'ERR'} {r['name']}: "
              f"{os.path.basename(r['png']) if r.get('png') else r.get('error')}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
