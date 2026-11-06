"""Task 20: the real panel alone, hidden, on the real P5 B1 pair, with real threads: Add Files through the operator's picker,
a pass, a hash and the real aligner, then a real drag and the exact pixels after it.

Takes pictures to read: ``empty.png`` before anything, ``b1.png`` once settled, ``after_drag.png`` and ``opened.png`` with a
well opened and selected. Hidden numbers stop at the raster: nothing here says how a drag looks on a real display.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s20_panel_drive.py --out %TEMP%\\raman_zoom_eval\\task20\\drive
"""
import argparse
import json
import math
import os
import sys
import time

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"


def _drag(panel, gui_flows, QEvent, QPointF, Qt, moves=12):
    """The red box, carried across its panel, through ``sendEvent``, so the operator's cursor stays where it is."""
    p = next(r for r in panel.layout_rects() if r["row"] == 0 and r["level"] == 0)
    dpr = panel.canvas.devicePixelRatioF()
    crop, box, img = p["box"], p["next_box"], p["img"]
    x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]) / dpr
    y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]) / dpr
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    canvas = panel.canvas
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, QPointF(x, y), left, left)
    for i in range(1, moves + 1):
        gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, QPointF(x + 4 * i, y + 3 * i), none, left)
        canvas.repaint()
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, QPointF(x + 4 * moves, y + 3 * moves), left, none)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dic", default=DIC_PATH)
    parser.add_argument("--stain", default=STAIN_PATH)
    parser.add_argument("--no-drag", action="store_true")
    parser.add_argument("--refuse", action="store_true", help="the aligner refuses this pair, to see a refused well")
    parser.add_argument("--bench", action="store_true", help="200 moves of a box through the real panel, GUI work only")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from qtpy.QtCore import QEvent, QPointF, Qt
    from qtpy.QtWidgets import QApplication, QLabel

    from raman.app import gui_env, gui_flows, zoom_engine
    from raman.app.zoom_figure_panel import build_zoom_figure_panel
    from raman.core import qt_wait
    from raman.imaging.zoom_align import AlignResult

    if args.refuse:
        zoom_engine.zoom_align.measure = lambda dic, stain, plane, *, confirmed=False, window=None: AlignResult(
            False, [41, -3], 5, 12, 2.0, False, "only 5 of 12 matchable image regions agreed", stain.sha256, dic.sha256)

    if not (os.path.isfile(args.dic) and os.path.isfile(args.stain)):
        print("NOT RUN: the real pair is not there. E: is not connected?", flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())
    panel = build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None,
                                    owner=None, cfg={})
    rig.show_hidden(panel)
    result = {"facts": facts, "steps": {}}
    rig.capture(panel, out, "empty")

    with gui_flows.SlotErrorGuard() as slots, gui_flows.LogGuard() as logged, gui_flows.FileDialogAnswer().open_many(
            [args.dic, args.stain]) as answers:
        t0 = time.perf_counter()
        gui_flows.press(panel, "Add Files")
        settled = qt_wait.wait_for(panel.when_idle, timeout_s=300)
        result["steps"]["add_files_s"] = round(time.perf_counter() - t0, 1)
        panel.canvas.repaint()
        QApplication.processEvents()
        result["steps"]["settled"] = settled
        result["layout"] = panel.layout_rects()[:4]
        result["quality"] = panel.panel_quality()
        result["messages"] = panel.messages()
        result["job_states"] = panel.job_states()
        S = json.loads(panel.state_json())
        result["channels"] = [{key: c[key] for key in ("name", "role", "color", "how", "offset", "aligner")}
                              for w in S["wells"] for c in w["channels"]]
        result["footer"] = [w.text() for w in panel.footer.findChildren(QLabel) if w.isVisibleTo(panel) and w.text()]
        rig.capture(panel, out, "b1")

        if args.bench:
            from raman.app.zoom_eval import bench
            result["bench"] = {"calibration": bench.calibrate(panel.canvas)}
            p = next(r for r in panel.layout_rects() if r["row"] == 0 and r["level"] == 0)
            dpr = panel.canvas.devicePixelRatioF()
            x = (p["img"]["x"] + (p["next_box"]["x"] + p["next_box"]["w"] / 2) * p["img"]["w"] / p["box"]["w"]) / dpr
            y = (p["img"]["y"] + (p["next_box"]["y"] + p["next_box"]["h"] / 2) * p["img"]["h"] / p["box"]["h"]) / dpr
            points = [(int(x + 40 * math.sin(i / 11)), int(y + 30 * math.sin(i / 7))) for i in range(201)]
            run = bench.run_drag(panel.canvas, points)
            result["bench"].update({key: run.get(key) for key in ("input_to_painted", "paint", "handler", "cursor_moved")})
            qt_wait.wait_for(panel.when_idle, timeout_s=300)

        if not args.no_drag:
            t0 = time.perf_counter()
            _drag(panel, gui_flows, QEvent, QPointF, Qt)
            result["quality_on_release"] = panel.panel_quality()
            settled = qt_wait.wait_for(panel.when_idle, timeout_s=300)
            result["steps"]["drag_settled_s"] = round(time.perf_counter() - t0, 1)
            panel.canvas.repaint()
            QApplication.processEvents()
            result["quality_after_drag"] = panel.panel_quality()
            result["messages_after_drag"] = panel.messages()
            rig.capture(panel, out, "after_drag")

        panel.wells._actions.toggle_well(panel.selection()["well"])
        QApplication.processEvents()
        rig.capture(panel, out, "opened")
        result["dialogs"] = answers.unexpected + rig.dialogs_seen()
        result["slot_errors"] = [str(error) for error in slots.errors]
        result["log_errors"] = [str(line) for line in logged.errors] if hasattr(logged, "errors") else []

    panel.dispose()
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    result["tripwire"] = touched
    with open(os.path.join(out, "drive.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1, default=str)
    print(json.dumps({key: value for key, value in result.items() if key not in ("layout", "facts")}, indent=1, default=str),
          flush=True)
    return 1 if touched or result["slot_errors"] or result["dialogs"] else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
