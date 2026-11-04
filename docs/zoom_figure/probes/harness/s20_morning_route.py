"""Herb's morning route, hidden, as far as it can go with no window on the screen: what ``tools\\zoomfigure_html\\run_checkpoint.cmd`` sets, read from
the .cmd itself, then the real app from this worktree, Zoom Figure pressed, the real P5 B1 pair added through the picker, real drags, and the frame
log read back.

A copy of the .cmd is run by ``cmd``, in a temp folder, with its ``%~dp0`` spelled out, ``%TEMP%`` pointing here, and its last line changed: first to
that same Python line with ``--help``, which proves the quoting and the ``-m`` entry and stops before any window, and then to ``set``, whose
output is the environment this run takes. A second process then boots through ``gui_flows.boot``, so ``gui_env.isolate`` comes first and the window
is ``WA_DontShowOnScreen``, with the .cmd's own folder as its run folder, and says if isolate would have changed any variable the .cmd set.

What this cannot try is named at the end of its report: the .cmd run as it stands, a window on the screen, Herb's hand. Hidden numbers stop at the
raster. Files on E: are opened read-only. Run from the worktree root under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s20_morning_route.py --out %TEMP%\\raman_zoom_eval\\task20\\morning
"""
import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
import threading
import time

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
_HERE = os.path.dirname(os.path.abspath(__file__))
_TREE = os.path.abspath(os.path.join(_HERE, "..", "..", "..", ".."))
_TOOLS = os.path.join(_TREE, "tools", "zoomfigure_html")
_CMD = os.path.join(_TOOLS, "run_checkpoint.cmd")
_THE_LINE = '"%PY%" -B -m raman.app.napari_explorer --config "configs\\config.yaml"'
_WATCHDOG_S = 420
_THE_CMD_SETS = ("PYTHONPATH", "NAPARI_CONFIG", "RAMAN_RECENT_FILE", "RAMAN_ZOOM_RECOVERY_DIR", "RAMAN_ZOOM_FRAMES")


def _copy_of_the_cmd(out, last_line):
    """The .cmd with its folder spelled out and its last line changed. Nothing else is touched, and no ``pause`` can wait on anyone."""
    with open(_CMD, encoding="ascii") as fh:
        text = fh.read()
    if _THE_LINE not in text:
        raise RuntimeError(f"run_checkpoint.cmd no longer holds the line this checks: {_THE_LINE}")
    text = text.replace("%~dp0", _TOOLS + "\\").replace(_THE_LINE, last_line).replace("if errorlevel 1 pause", "rem")
    path = os.path.join(out, "copy_of_run_checkpoint.cmd")
    with open(path, "w", encoding="ascii") as fh:
        fh.write(text)
    return path


def _run_the_cmd(out, last_line, timeout=240):
    copy = _copy_of_the_cmd(out, last_line)
    env = {**os.environ, "TEMP": out, "TMP": out}
    env.pop("PYTHONPATH", None)
    done = subprocess.run(["cmd", "/c", copy], capture_output=True, text=True, env=env, timeout=timeout, stdin=subprocess.DEVNULL)
    return done.returncode, done.stdout, done.stderr


def _parent(args, out):
    from raman.app import gui_env
    before = gui_env.snapshot(gui_env.profile_paths())
    result = {}
    code, said, err = _run_the_cmd(out, f'{_THE_LINE} --help')
    result["help_line"] = {"exit": code, "usage": "--config" in said, "stderr_tail": err[-400:]}
    result["help_line_touched"] = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    print("the .cmd's own Python line with --help:", result["help_line"], "the operator's files touched:",
          result["help_line_touched"], flush=True)

    dump = os.path.join(out, "env_dump.txt")
    code, _said, err = _run_the_cmd(out, f'cd > "{dump}.cwd" & set > "{dump}"')
    result["env_dump_exit"] = code
    with open(dump, encoding="mbcs") as fh:
        env = dict(line.rstrip("\n").split("=", 1) for line in fh if "=" in line[1:])
    with open(dump + ".cwd", encoding="mbcs") as fh:
        cwd = fh.read().strip()
    print("the .cmd went to:", cwd, flush=True)
    for name in (*_THE_CMD_SETS, "PY", "TREE", "MAIN", "RUN"):
        print(f"  {name}={env.get(name)}", flush=True)
    result["cmd_env"] = {name: env.get(name) for name in (*_THE_CMD_SETS, "PY", "TREE", "MAIN", "RUN")}
    result["cwd"] = cwd
    result["settings_copied"] = os.path.isfile(env["NAPARI_CONFIG"])
    if os.path.normcase(cwd) != os.path.normcase(_TREE):
        print(f"THE .CMD WENT TO {cwd}, NOT THIS TREE {_TREE}", flush=True)
        return 1

    env.pop("QT_QPA_PLATFORM", None)
    child = subprocess.run([env["PY"], "-B", os.path.abspath(__file__), "--child", "--out", out], cwd=cwd, env=env,
                           stdin=subprocess.DEVNULL, timeout=_WATCHDOG_S + 60)
    result["child_exit"] = child.returncode
    result["frames"] = _read_the_log(env["RAMAN_ZOOM_FRAMES"], out)
    result["untried"] = ["The .cmd as it stands, double-clicked from Explorer: its %~dp0, its console, and its pause on a failure.",
                         "A window on the screen: every number here stops at the raster, and the log's flushed lines mean nothing hidden.",
                         "The real file picker: answered here through QFileDialog's static, so Herb's Add Files dialog was never drawn.",
                         "The splash and the first show: a capture boot returns before them, and the main window is never revealed.",
                         "Herb's hand, and how a drag feels beside the HTML tool."]
    with open(os.path.join(out, "morning.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1)
    print(json.dumps(result["frames"], indent=1), flush=True)
    print("Untried:", *result["untried"], sep="\n  ", flush=True)
    return child.returncode


def _read_the_log(path, out):
    """Each line of the frame log, as a person would summarise it, from the file and nothing the run remembers."""
    if not os.path.isfile(path):
        return {"file": path, "exists": False}
    with open(path, encoding="ascii") as fh:
        lines = [json.loads(line) for line in fh]
    kinds = {}
    for line in lines:
        kinds[line["kind"]] = kinds.get(line["kind"], 0) + 1
    start = next((line for line in lines if line["kind"] == "start"), None)
    paints = [line for line in lines if line["kind"] == "paint" and line.get("input_to_painted_ms") is not None]
    by_drag = {}
    for line in paints:
        by_drag.setdefault(line.get("drag") or "not a drag", []).append(line)

    def numbers(group):
        waits = sorted(line["input_to_painted_ms"] for line in group)
        composed = [line["compose_ms"] for line in group if line["composed"]]
        return {"paints": len(group), "input_to_painted_median": statistics.median(waits),
                "input_to_painted_p95": waits[int(len(waits) * 0.95)], "compose_median": statistics.median(composed) if composed else None}

    return {"file": path, "exists": True, "bytes": os.path.getsize(path), "lines": len(lines), "kinds": kinds, "start": start,
            "by_drag": {name: numbers(group) for name, group in by_drag.items()},
            "keys": [line["key"] for line in lines if line["kind"] == "key"],
            "first_paint": next((line for line in lines if line["kind"] == "paint"), None)}


def _hard_stop():
    print(f"THE BOOT TOOK OVER {_WATCHDOG_S} s: stopped here, not retried", flush=True)
    os._exit(3)


def _child(args, out):
    threading.Timer(_WATCHDOG_S, _hard_stop).start()
    told = {name: os.environ.get(name) for name in _THE_CMD_SETS}
    run = os.path.dirname(os.environ["RAMAN_ZOOM_FRAMES"])
    from raman.app import gui_env, gui_flows
    before = gui_env.snapshot(gui_env.profile_paths())
    facts = {"told": told}

    def on_ready(objs):
        facts["isolate_kept"] = {name: os.environ.get(name) == value for name, value in told.items()}
        gui_flows.step("isolate kept every variable the .cmd set", all(facts["isolate_kept"].values()), facts["isolate_kept"])
        with gui_flows.UndrivenModalGuard() as modal, gui_flows.RealDialogGuard() as real, gui_flows.SlotErrorGuard() as slots:
            _drive(objs, out, facts)
            facts["dialogs"] = list(real.seen) + list(modal.seen)
            facts["slot_errors"] = list(slots.errors)
            gui_flows.step("no dialog tried to open", not facts["dialogs"], facts["dialogs"])
            gui_flows.step("no slot raised", not facts["slot_errors"], facts["slot_errors"])
        facts["report_code"] = gui_flows.report()

    gui_flows.boot(on_ready, run_dir=run, argv=("--config", r"configs\config.yaml"))
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    facts["tripwire_changes"] = touched
    with open(os.path.join(out, "boot_facts.json"), "w", encoding="ascii") as fh:
        json.dump(facts, fh, indent=1, default=str)
    print(json.dumps({key: value for key, value in facts.items() if key != "told"}, indent=1, default=str)[:3000], flush=True)
    return facts.get("report_code", 1) or (1 if touched else 0)


def _box_points(panel, moves=120):
    p = next(p for p in panel.layout_rects() if p["row"] == 0 and p["level"] == 0)
    dpr = panel.canvas.devicePixelRatioF()
    crop, box, img = p["box"], p["next_box"], p["img"]
    x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]) / dpr
    y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]) / dpr
    return [(int(x + 60 * math.sin(i / 11)), int(y + 40 * math.sin(i / 7))) for i in range(moves + 1)]


def _hist_points(hist, moves=120):
    width, y = hist.width(), hist.height() // 2
    return [(int(width * (0.65 + 0.3 * math.cos(i / 9))), y) for i in range(moves + 1)]


def _drive(objs, out, facts):
    from qtpy.QtCore import QEvent, Qt
    from qtpy.QtGui import QKeyEvent
    from qtpy.QtWidgets import QApplication, QWidget

    from raman.app import gui_flows, gui_probe
    from raman.app.zoom_eval import bench, rig
    from raman.app.zoom_figure_panel import ZoomFigurePanel
    from raman.core import qt_wait

    window = objs["viewer"].window._qt_window
    window.show()                                         # WA_DontShowOnScreen is set in the seam: invisible
    gui_probe.settle(300)
    visible = rig._visible_windows()
    gui_flows.step("no window of the app is on the real screen", not visible, visible)
    current = gui_flows.menu_switch(objs, "Zoom Figure")
    central = window.centralWidget()
    gui_flows.step("Zoom Figure opens the real panel", current == "Zoom Figure" and isinstance(central, ZoomFigurePanel), type(central).__name__)
    gui_flows.step("the panel's frame log is the .cmd's", central.canvas.frames.path == os.environ["RAMAN_ZOOM_FRAMES"], central.canvas.frames.path)
    facts["window"] = window.size().toTuple()
    facts["dpr"] = central.canvas.devicePixelRatioF()

    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        gui_flows.step_not_run("the real files on the canvas", "E: is not connected")
        return
    t0 = time.perf_counter()
    with gui_flows.FileDialogAnswer().open_many([DIC_PATH, STAIN_PATH]) as answers:
        gui_flows.press(central, "Add Files")
        landed = qt_wait.wait_for(central.when_idle, timeout_s=240)
    facts["add_files_s"] = round(time.perf_counter() - t0, 1)
    S = json.loads(central.state_json())
    gui_flows.step("Add Files landed the pair as one well", landed and len(S["wells"]) == 1, facts["add_files_s"])
    gui_flows.step("the picker had a real window as its owner", not answers.bad_parents, answers.bad_parents)
    facts["hoechst"] = {key: S["wells"][0]["channels"][1][key] for key in ("how", "offset")}
    central.canvas.repaint()
    rig.capture(central, out, "before_drag")

    box = bench.run_drag(central.canvas, _box_points(central), film_dir=os.path.join(out, "film_box"))
    facts["box_drag"] = {key: box[key] for key in ("moves", "paints", "input_to_painted", "cursor_moved", "errors", "film", "dpr", "platform", "size")}
    qt_wait.wait_for(central.when_idle, timeout_s=240)

    hist = central.findChild(QWidget, "zoom_histogram")
    gui_flows._scroll_into_view(hist)
    QApplication.processEvents()
    contrast = bench.run_drag(hist, _hist_points(hist), paint_widget=central.canvas)
    facts["contrast_drag"] = {key: contrast[key] for key in ("moves", "paints", "input_to_painted", "cursor_moved", "errors")}
    qt_wait.wait_for(central.when_idle, timeout_s=240)

    plain = Qt.KeyboardModifier.NoModifier
    for key, modifiers in ((Qt.Key.Key_Right, plain), (Qt.Key.Key_F7, plain), (Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)):
        QApplication.sendEvent(central.canvas, QKeyEvent(QEvent.Type.ShortcutOverride, key, modifiers))
        QApplication.sendEvent(central.canvas, QKeyEvent(QEvent.Type.KeyPress, key, modifiers))
        QApplication.processEvents()
    qt_wait.wait_for(central.when_idle, timeout_s=240)
    central.canvas.repaint()
    rig.capture(central, out, "after_drag")
    central.canvas.frames.flush()
    gui_flows.step("the frame log is on disk", os.path.getsize(os.environ["RAMAN_ZOOM_FRAMES"]) > 0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--child", action="store_true", help="the second process: the boot, with what the .cmd set")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    return _child(args, out) if args.child else _parent(args, out)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    from raman.app import gui_env
    gui_env.end_now(code)
