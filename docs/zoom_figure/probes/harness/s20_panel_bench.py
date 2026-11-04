"""Task 20's bench: the real panel on the real P5 B1 files, hidden, on the windows platform at scale 1.5, with its real compositor.

The three scenarios of ``s18_canvas_bench.py``, each repeated with the CPU load read before every run: a box drag, a contrast drag on the
Contrast fold's own histogram, and a box drag during a cold read. Everything a hand would reach is real: Add Files, the panel's own
``FigurePixels``, the histogram's release committing a step, the refine and the hidden stain waiting behind each drag. ``--rows all`` ticks
DIC and Hoechst too, for three rows of four panels as Step 1 had. ``--rows merged`` is what a pair opens on. Step 1's bench and Task 18's added
a second stain to the Merged row to load the compositor, and this pair has only one to give.

Hidden numbers stop at the raster: a hidden window presents nothing, so these say what the GUI thread spends and nothing about how a drag looks
on a real display. That is Herb's.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, and output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s20_panel_bench.py --out %TEMP%\\raman_zoom_eval\\task20\\bench --rows all --film
"""
import argparse
import json
import math
import os
import sys
import time

import psutil

from s8_feel_bench import _device_read_mb, _evict, _load, _physical_drive, _row, _table

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
_WINDOW = (1707, 1067)
_DRAG_MOVES = 200
_BIG_S = 600
#: Task 18's hidden numbers on these files with the bench's compositor: input to painted, median and p95, ms.
_TASK18 = {"box drag": (19.7, 21), "contrast drag": (12.9, 14), "drag during cold read": ("20.1 to 21.6", "26 to 29")}


class _Timed:
    """What each paint spent composing and painting the frame, read from outside the canvas, with the panel's own code untouched."""

    def __init__(self, panel):
        self.compose, self.paint_ops, self.panels = [], [], []
        canvas, pixels = panel.canvas, panel.pixels
        real_up_to_date, real_images, real_panel = canvas._bring_up_to_date, pixels.images, pixels._draw_panel
        drawn = []

        def draw_panel(*args):
            drawn.append(1)
            return real_panel(*args)

        def images():
            drawn.clear()
            start = time.perf_counter()
            shown = real_images()
            self.compose.append(time.perf_counter() - start)
            self.panels.append(len(drawn))
            return shown

        def up_to_date():
            start = time.perf_counter()
            composed = real_up_to_date()
            if composed:
                self.paint_ops.append(time.perf_counter() - start - (self.compose[-1] if self.compose else 0))
            return composed

        pixels._draw_panel, pixels.images, canvas._bring_up_to_date = draw_panel, images, up_to_date

    def clear(self):
        self.compose.clear()
        self.paint_ops.clear()
        self.panels.clear()


def _settled(panel):
    from qtpy.QtCore import QEventLoop, QTimer

    from raman.core import qt_wait
    if not qt_wait.wait_for(panel.when_idle, timeout_s=_BIG_S):
        raise RuntimeError(f"the panel was not idle after {_BIG_S} s")
    loop = QEventLoop()
    QTimer.singleShot(150, loop.quit)
    loop.exec()
    panel.canvas.repaint()


def _recentre(panel, zg, zm, zo):
    """The seeded boxes again, or the next drag runs a box into the image's edge and flatters the median."""
    S = panel.state()
    for well in S["wells"]:
        reference = zm._reference(well)
        h, w = reference["shape"][:2]
        S = zo.set_chain(S, well["id"], zg.seed_chain(w, h, S["nPanels"], S["zoomAspect"], "whole"))
    panel.commit(S)


def _box_points(panel, moves=_DRAG_MOVES):
    """The box on the first row's first panel, pressed at its middle and carried around in it. Every level below moves."""
    p = next(p for p in panel.layout_rects() if p["row"] == 0 and p["level"] == 0)
    dpr = panel.canvas.devicePixelRatioF()
    crop, box, img = p["box"], p["next_box"], p["img"]
    x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"]) / dpr
    y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"]) / dpr
    return [(int(x + 90 * math.sin(i / 11)), int(y + 60 * math.sin(i / 7))) for i in range(moves + 1)]


def _hist_points(hist, moves=_DRAG_MOVES):
    """The Max handle, pressed where it is, then back and forth along the axis, two pixels a move, so every move changes a value and a
    frame is due every time."""
    width, y = hist.width(), hist.height() // 2
    x = int(min(width - 2, max(2, hist._x(hist._high, width))))
    points, low, high = [(x, y)], int(width * 0.35), width - 4
    at, step = x, -2
    for _ in range(moves):
        step = 2 if at + step < low else -2 if at + step > high else step
        at += step
        points.append((at, y))
    return points


def _ms(values):
    if not values:
        return None
    ordered = sorted(values)
    return {"n": len(ordered), "median": round(ordered[len(ordered) // 2] * 1000, 2),
            "p95": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] * 1000, 2), "max": round(ordered[-1] * 1000, 2)}


def _run(bench, name, timed, points, widget, out_dir, film=False, paint_widget=None, drive=None):
    load = _load()
    psutil.cpu_percent()
    disk0, wall = _device_read_mb(drive), time.perf_counter()
    timed.clear()
    result = bench.run_drag(widget, points, film_dir=out_dir if film else None, paint_widget=paint_widget)
    during = psutil.cpu_percent()
    composed = [n for n in timed.panels if n]
    result.update(scenario=name, cpu_before=load, cpu_during=during, seconds=round(time.perf_counter() - wall, 2),
                  disk_read_mb=None if drive is None else round(_device_read_mb(drive) - disk0, 1), composed=len(composed),
                  composed_levels=sorted(set(composed)), compose=_ms(timed.compose), paint_ops=_ms(timed.paint_ops))
    print(f"{name:26s} cpu before {load:5.1f} during {during:5.1f} | {json.dumps(_row(result))} | compose {result['compose']} paint_ops "
          f"{result['paint_ops']} | cursor {result['cursor_moved']} errors {len(result['errors'])}", flush=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenarios", default="box,contrast,cold")
    parser.add_argument("--rows", default="all", choices=("all", "merged"))
    parser.add_argument("--label", default="")
    parser.add_argument("--film", action="store_true", help="add a filmed run of each scenario, kept out of the numbers")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from qtpy.QtWidgets import QWidget

    from raman.app import gui_env, gui_flows
    from raman.app.zoom_engine import channel_identity
    from raman.app.zoom_eval import bench, report
    from raman.app.zoom_figure_panel import build_zoom_figure_panel
    from raman.core import qt_wait
    from raman.session import zoom_geometry as zg
    from raman.session import zoom_model as zm
    from raman.session import zoom_ops as zo
    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        rep = report.Report("Task 20, the panel bench", out)
        rep.add("box, contrast and cold drags on the real files", report.NOT_RUN, {"why": "E: is not connected"})
        print(rep.write(), flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())

    panel = build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None,
                                    owner=None, cfg={})
    rig.show_hidden(panel, _WINDOW)
    wall = time.perf_counter()
    with gui_flows.SlotErrorGuard() as slots, gui_flows.FileDialogAnswer().open_many([DIC_PATH, STAIN_PATH]):
        gui_flows.press(panel, "Add Files")
        _settled(panel)
    print(f"passes landed, aligned and refined in {time.perf_counter() - wall:.1f} s, errors {len(slots.errors)}", flush=True)
    S = panel.state()
    if args.rows == "all":
        panel.apply(lambda S: zm.set_table(S, show={kind: True for kind in S["table"]["order"]}))
        _settled(panel)
    canvas = panel.canvas
    timed = _Timed(panel)
    well = panel.state()["wells"][0]
    print(f"dpr {canvas.devicePixelRatioF()} canvas {canvas.width()}x{canvas.height()} figure {panel._layout.figure} panel_h "
          f"{panel._layout.panel_h} rows {sorted({p['row'] for p in panel._layout.panels})} offset "
          f"{[c['offset'] for c in well['channels']]} quality {[row['quality'] for row in panel.panel_quality()]}", flush=True)
    rig.capture(panel, out, "settled")

    calibration = bench.calibrate(canvas)
    print("calibrate", calibration, flush=True)
    if not calibration["ok"]:
        calibration = bench.calibrate(canvas)
        print("calibrate again", calibration, flush=True)

    drive = _physical_drive("E")
    print("E: is", drive, flush=True)
    hist = panel.findChild(QWidget, "zoom_histogram")
    runs, wanted = [], args.scenarios.split(",")

    def box(name, film=None):
        _recentre(panel, zg, zm, zo)
        _settled(panel)
        return _run(bench, name, timed, _box_points(panel), canvas, film or out, film=bool(film))

    def contrast(name, film=None):
        """On the stain, as Task 18's was: a box drag has pressed a single-channel panel by now, which picks that channel's tab."""
        _settled(panel)
        gui_flows.press(panel, "Hoechst")
        gui_flows._scroll_into_view(hist)
        return _run(bench, name, timed, _hist_points(hist), hist, film or out, film=bool(film), paint_widget=canvas)

    def cold(name, film=None):
        _recentre(panel, zg, zm, zo)
        _settled(panel)
        _evict(DIC_PATH)
        _evict(STAIN_PATH)
        disk0 = _device_read_mb(drive)
        for c in panel.state()["wells"][0]["channels"]:
            panel.jobs.scan(channel_identity(c))
        started = qt_wait.wait_for(lambda: (panel.jobs.engine.status().reading is not None
                                            and panel.jobs.engine.status().reading.done > 0), timeout_s=20)
        result = _run(bench, name, timed, _box_points(panel), canvas, film or out, film=bool(film), drive=drive)
        result["pass_started"] = started
        result["pass_alive_after"] = panel.jobs.engine.status().reading is not None
        start = time.perf_counter()
        _settled(panel)
        result["pass_rest_s"] = round(time.perf_counter() - start, 1)
        result["disk_read_whole_pass_mb"] = round(_device_read_mb(drive) - disk0, 1)
        print(f"  pass alive after the drag: {result['pass_alive_after']}, the rest took {result['pass_rest_s']} s, E: read "
              f"{result['disk_read_whole_pass_mb']} MB in all", flush=True)
        return result

    for key, scenario, title in (("box", box, "box drag"), ("contrast", contrast, "contrast drag"), ("cold", cold, "drag during cold read")):
        if key not in wanted:
            continue
        for i in range(args.repeats):
            runs.append(scenario(f"{title} {i + 1}"))
        if args.film:
            scenario(f"{title}, filmed", film=os.path.join(out, f"film_{key}"))

    _settled(panel)
    rig.capture(panel, out, "after")
    panel.dispose()
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    print("the operator's files touched:", touched, flush=True)
    print("dialogs seen:", rig.dialogs_seen(), flush=True)

    with open(os.path.join(out, "bench_runs.json"), "w", encoding="ascii") as fh:
        json.dump({"facts": facts, "calibration": calibration, "runs": runs, "label": args.label, "rows": args.rows,
                   "dpr": canvas.devicePixelRatioF(), "touched": touched}, fh, indent=1)
    table = _table(runs)
    print(table, flush=True)

    rep = report.Report(f"Task 20, the panel bench, {args.rows} rows{' ' + args.label if args.label else ''}", out)
    for scenario, task18 in _TASK18.items():
        chosen = [r for r in runs if r["scenario"].startswith(scenario)]
        if not chosen:
            continue
        medians = [r["input_to_painted"]["median"] for r in chosen]
        p95s = [r["input_to_painted"]["p95"] for r in chosen]
        met = (None not in medians and None not in p95s and max(medians) < 20 and max(p95s) < 50
               and not any(r["errors"] or r["cursor_moved"] for r in chosen))
        rep.add(f"{scenario}: GUI work, not feel, against median under 20 ms and p95 under 50 ms",
                report.PASS if met else report.FAIL,
                {"input to painted medians": medians, "p95s": p95s, "Task 18 median and p95": task18,
                 "cpu before": [r["cpu_before"] for r in chosen]}, selftest=bool(calibration["ok"]))
    rep.herb("How a drag on the real panel feels on a real display: hidden numbers stop at the raster.")
    print(rep.write(), flush=True)
    with open(os.path.join(out, "table.md"), "w", encoding="ascii") as fh:
        fh.write(table + "\n")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    from raman.app import gui_env
    gui_env.end_now(code)
