"""Step 1's bench: the feel panel on the real P5 B1 files, hidden, on the windows platform at scale 1.5.

Three scenarios, each repeated with the CPU load read before every run, every run reported: a box drag, a contrast drag,
and a box drag during a cold read. Hidden numbers stop at the raster: a hidden window presents nothing, so these say
what the GUI thread spends and nothing about how a drag looks on a real display. That is Herb's to judge.

The cold read: the files are evicted from the Windows cache by a read-only NO_BUFFERING open and close (probe s6b), the
panel starts its own streaming pass of both again, and the drag runs against the pyramids already there, composing every
frame. The bytes the E: disk read during the drag say whether it really was cold.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, and output outside
the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s8_feel_bench.py --out %TEMP%\\raman_zoom_eval\\task8\\bench
"""
import argparse
import ctypes
import json
import math
import os
import sys
import time
from ctypes import wintypes

import psutil

_DRAG_MOVES = 200


def _physical_drive(letter):
    """``PhysicalDriveN`` holding the volume, by name, from a handle opened with no access at all."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(rf"\\.\{letter}:", 0, 3, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        return None

    class _Extents(ctypes.Structure):
        _fields_ = [("count", wintypes.DWORD), ("pad", wintypes.DWORD), ("disk", wintypes.DWORD),
                    ("pad2", wintypes.DWORD), ("start", ctypes.c_longlong), ("length", ctypes.c_longlong)]

    extents, got = _Extents(), wintypes.DWORD()
    try:
        ok = kernel.DeviceIoControl(handle, 0x00560000, None, 0, ctypes.byref(extents), ctypes.sizeof(extents),
                                    ctypes.byref(got), None)
    finally:
        kernel.CloseHandle(handle)
    return f"PhysicalDrive{extents.disk}" if ok else None


def _device_read_mb(drive):
    if drive is None:
        return None
    return psutil.disk_io_counters(perdisk=True)[drive].read_bytes / 2**20


def _evict(path):
    """Open and close with FILE_FLAG_NO_BUFFERING, read-only: Windows drops this one file from its cache (probe s6b:
    every read after it went to the device). No bytes are read and nothing is written."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                   wintypes.DWORD, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    generic_read, share_all, open_existing, no_buffering = 0x80000000, 7, 3, 0x20000000
    handle = kernel.CreateFileW(path, generic_read, share_all, None, open_existing, no_buffering, None)
    if handle == wintypes.HANDLE(-1).value:
        raise OSError(f"cannot open {path}: {ctypes.get_last_error()}")
    kernel.CloseHandle(handle)


def _box_points(panel, moves=_DRAG_MOVES):
    """The red box in panel 1 of the DIC row, pressed at its middle and carried around in it. Every level below moves."""
    figure, dpr = panel.figure, panel.canvas.devicePixelRatioF()
    p = figure.panel_of(0)
    crop, box, img = p["box"], p["next_box"], p["img"]
    ox, oy = figure.origin
    x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"] + ox) / dpr
    y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"] + oy) / dpr
    return [(int(x + 90 * math.sin(i / 11)), int(y + 60 * math.sin(i / 7))) for i in range(moves + 1)]


def _handle_centre(slider):
    from qtpy.QtWidgets import QStyle, QStyleOptionSlider
    option = QStyleOptionSlider()
    slider.initStyleOption(option)
    rect = slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                         QStyle.SubControl.SC_SliderHandle, slider)
    return rect.center().x(), rect.center().y()


def _slider_points(panel, moves=_DRAG_MOVES):
    """The handle, pressed, then back and forth along the groove, two pixels a move, so every move changes the value and
    a frame is due every time."""
    slider = panel._slider
    x, y = _handle_centre(slider)
    points, low, high = [(x, y)], 15, slider.width() - 15
    at, step = x, -2
    for _ in range(moves):
        step = 2 if at + step < low else -2 if at + step > high else step
        at += step
        points.append((at, y))
    return points


def _wait_idle(panel, timeout_s=180):
    from raman.core import qt_wait
    if not qt_wait.wait_for(panel.is_idle, timeout_s=timeout_s):
        raise RuntimeError(f"the panel was not idle after {timeout_s} s")


def _recentre(panel):
    """The seeded boxes again. A drag ends where it ends, and the next one from there would run the box into the image's
    edge: clamped in both directions, a move changes nothing, its frame only blits, and that flatters the median. Read
    off the first film of this bench, where three frames in a row were the same picture."""
    from raman.session import zoom_geometry as geo
    figure = panel.figure
    w, h = figure.frame_size()
    figure.set_chain(geo.seed_chain(w, h, 4, 1, "whole"))
    panel.canvas.update()
    panel.schedule_refine()


def _settle(panel):
    from qtpy.QtCore import QEventLoop, QTimer
    _wait_idle(panel)
    if panel.canvas.dragging:
        raise RuntimeError("still dragging")
    loop = QEventLoop()
    QTimer.singleShot(150, loop.quit)
    loop.exec()
    panel.canvas.repaint()


def _load():
    """The machine's CPU over one second, before a run: other agents share it."""
    return psutil.cpu_percent(interval=1.0)


def _row(r):
    def fmt(k):
        v = r[k]
        return f"{v['median']}/{v['p95']}/{v['max']}/{v['over_50']}"
    return {"handler": fmt("handler"), "paint": fmt("paint"), "input_to_painted": fmt("input_to_painted"),
            "paint_gap": fmt("paint_gap"), "heartbeat_longest": r["heartbeat"]["longest"], "paints": r["paints"],
            "composed": r["composed"], "moves_per_s": r["moves_per_s"]}


def _run(bench, name, panel, points, widget, out_dir, film=False, paint_widget=None, drive=None):
    load = _load()
    psutil.cpu_percent()
    disk0, wall = _device_read_mb(drive), time.perf_counter()
    composed, draw = [], panel.figure.draw                # how many paints really composed, and not only blitted

    def counted():
        levels = draw()
        if levels:
            composed.append(levels)
        return levels

    panel.figure.draw = counted
    try:
        result = bench.run_drag(widget, points, film_dir=out_dir if film else None, paint_widget=paint_widget)
    finally:
        del panel.figure.draw
    during = psutil.cpu_percent()
    result.update(scenario=name, cpu_before=load, cpu_during=during, seconds=round(time.perf_counter() - wall, 2),
                  disk_read_mb=None if drive is None else round(_device_read_mb(drive) - disk0, 1),
                  composed=len(composed), composed_levels=sorted(set(composed)))
    print(f"{name:26s} cpu before {load:5.1f} during {during:5.1f} | {json.dumps(_row(result))}"
          f" | cursor {result['cursor_moved']} errors {len(result['errors'])}", flush=True)
    return result


def _table(runs):
    lines = ["| Run | CPU before % | CPU during % | Handler med/p95/max/>50 | Paint med/p95/max/>50 | Input to painted "
             "med/p95/max/>50 | Paint gap med/p95/max/>50 | Heartbeat longest | Paints | Composed | Moves/s | Disk MB | Pass alive |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        row = _row(r)
        lines.append(f"| {r['scenario']} | {r['cpu_before']} | {r['cpu_during']} | {row['handler']} | {row['paint']} | "
                     f"{row['input_to_painted']} | {row['paint_gap']} | {row['heartbeat_longest']} | {row['paints']} | "
                     f"{row['composed']} | {row['moves_per_s']} | {r.get('disk_read_mb')} | "
                     f"{r.get('pass_alive_after', '')} |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenarios", default="box,contrast,cold")
    parser.add_argument("--label", default="")
    parser.add_argument("--film", action="store_true", help="add one filmed run of each scenario, kept out of the numbers")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from raman.app import gui_env
    from raman.app.zoom_eval import bench, report
    # Step 1's record. The feel check it benches went when Task 20 replaced it: run this from 27efe9c or before.
    from raman.app.zoom_feel_spike import DIC_PATH, FeelPanel, STAIN_PATH
    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        rep = report.Report("Step 1, the feel bench", out)
        rep.add("box, contrast and cold drags on the real files", report.NOT_RUN, {"why": "E: is not connected"})
        print(rep.write(), flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())

    panel = FeelPanel()
    rig.show_hidden(panel, (1707, 1067))
    wall = time.perf_counter()
    panel.entered()
    _wait_idle(panel)
    print(f"passes landed and refined in {time.perf_counter() - wall:.1f} s", flush=True)
    _settle(panel)
    figure, canvas = panel.figure, panel.canvas
    print(f"dpr {canvas.devicePixelRatioF()} canvas {canvas.width()}x{canvas.height()} figure {figure.layout.figure} "
          f"panel_h {figure.panel_h} chain {figure.chain} levels {figure.levels} exact {figure.exact_levels()}", flush=True)
    rig.capture(panel, out, "settled")

    calibration = bench.calibrate(canvas)
    print("calibrate", calibration, flush=True)
    if not calibration["ok"]:
        calibration = bench.calibrate(canvas)
        print("calibrate again", calibration, flush=True)

    drive = _physical_drive("E")
    print("E: is", drive, flush=True)
    runs = []
    wanted = args.scenarios.split(",")

    if "box" in wanted:
        for i in range(args.repeats):
            _recentre(panel)
            _settle(panel)
            runs.append(_run(bench, f"box drag {i + 1}", panel, _box_points(panel), canvas, out))
        if args.film:
            _recentre(panel)
            _settle(panel)
            film_dir = os.path.join(out, "film_box")
            _run(bench, "box drag, filmed", panel, _box_points(panel), canvas, film_dir, film=True)

    if "contrast" in wanted:
        for i in range(args.repeats):
            _settle(panel)
            runs.append(_run(bench, f"contrast drag {i + 1}", panel, _slider_points(panel), panel._slider, out,
                             paint_widget=canvas))
        if args.film:
            _settle(panel)
            _run(bench, "contrast drag, filmed", panel, _slider_points(panel), panel._slider,
                 os.path.join(out, "film_contrast"), film=True, paint_widget=canvas)

    if "cold" in wanted:
        def cold(name, film=False):
            _recentre(panel)
            _settle(panel)
            _evict(DIC_PATH)
            _evict(STAIN_PATH)
            disk0 = _device_read_mb(drive)
            panel.start_pass()
            from raman.core import qt_wait
            qt_wait.wait_for(lambda: any(v > 0 for v in panel._reading.values()), timeout_s=20)
            result = _run(bench, name, panel, _box_points(panel), canvas, os.path.join(out, "film_cold") if film else out,
                          film=film, drive=drive)
            result["pass_alive_after"] = panel._pass_running()
            start = time.perf_counter()
            _wait_idle(panel)
            result["pass_rest_s"] = round(time.perf_counter() - start, 1)
            result["disk_read_whole_pass_mb"] = round(_device_read_mb(drive) - disk0, 1)
            print(f"  pass alive after the drag: {result['pass_alive_after']}, the rest took {result['pass_rest_s']} s, "
                  f"E: read {result['disk_read_whole_pass_mb']} MB in all", flush=True)
            return result

        for i in range(args.repeats):
            runs.append(cold(f"drag during cold read {i + 1}"))
        if args.film:
            cold("cold drag, filmed", film=True)

    _settle(panel)
    rig.capture(panel, out, "after")
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    print("the operator's files touched:", touched, flush=True)
    print("dialogs seen:", rig.dialogs_seen(), flush=True)

    with open(os.path.join(out, "bench_runs.json"), "w", encoding="ascii") as fh:
        json.dump({"facts": facts, "calibration": calibration, "runs": runs, "label": args.label,
                   "dpr": canvas.devicePixelRatioF(), "figure": list(figure.layout.figure), "panel_h": figure.panel_h,
                   "touched": touched}, fh, indent=1)
    table = _table(runs)
    print(table, flush=True)

    rep = report.Report(f"Step 1, the feel bench{' ' + args.label if args.label else ''}", out)
    for scenario in ("box drag", "contrast drag", "drag during cold read"):
        chosen = [r for r in runs if r["scenario"].startswith(scenario)]
        if not chosen:
            continue
        medians = [r["input_to_painted"]["median"] for r in chosen]
        p95s = [r["input_to_painted"]["p95"] for r in chosen]
        met = (None not in medians and None not in p95s and max(medians) < 20 and max(p95s) < 50
               and not any(r["errors"] or r["cursor_moved"] for r in chosen))
        rep.add(f"{scenario}: GUI work, not feel, against median under 20 ms and p95 under 50 ms",
                report.PASS if met else report.FAIL,
                {"input to painted medians": medians, "p95s": p95s, "cpu before": [r["cpu_before"] for r in chosen]},
                selftest=bool(calibration["ok"]))
    rep.herb("How a drag feels on a real display: hidden numbers stop at the raster.")
    print(rep.write(), flush=True)
    with open(os.path.join(out, "table.md"), "w", encoding="ascii") as fh:
        fh.write(table + "\n")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
