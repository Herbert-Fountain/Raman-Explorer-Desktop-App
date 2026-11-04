"""Task 18's bench: the real canvas on the real P5 B1 files, hidden, on the windows platform at scale 1.5.

The same three scenarios as Step 1's bench (``s8_feel_bench.py``), each repeated with the CPU load read before every
run: a box drag, a contrast drag, and a box drag during a cold read. Hidden numbers stop at the raster: a hidden window
presents nothing, so these say what the GUI thread spends and nothing about how a drag looks on a real display. That is
Herb's.

``zoom_render.panel_rgb`` is Task 16's and is not there yet, so :class:`_BenchFigure` drives the canvas's buffers the
way the feel check did, with ``zoom_sources.pyramid_window`` and ``channel_merge.Merger``, one thread per level, three
rows of four panels and a second stain to load the compositor. Only for this bench: it reads no exact pixels on release.
``--outline`` draws what a new stain figure draws: every label and bar with its outline, and so a bar and its text on each
row, which this bench otherwise has none of, at a pixel size for the run and no measurement.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, and output outside
the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s18_canvas_bench.py --out %TEMP%\\raman_zoom_eval\\task18\\bench --film
"""
import argparse
import json
import math
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import psutil

from s8_feel_bench import _device_read_mb, _evict, _load, _physical_drive, _row, _slider_points, _table

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
_STAIN_PLANE = 2
_OFFSET = (29, 23)             # shift_plane_to_bf's (dx, dy) on this pair, as Step 1 measured it
_ROWS = ("DIC", "Hoechst", "Merged")
_N_LEVELS = 4
_BLUE = (40 / 255, 90 / 255, 1.0)
_GREEN = (0.0, 220 / 255, 0.0)
_STAIN_GAMMA = 1.5
_SIDEBAR_W = 280
_WINDOW = (1707 + 24, 1067 + 24)   # Step 1's window plus the canvas's 12 px of padding, for its 2122 x 1599 px figure
_DRAG_MOVES = 200
_PASS_JOB = "zoom-canvas-bench-pass"
_STYLE = {"frameColors": ["#000000", "#ff0000", "#ffff00", "#ffff00"], "frameT": 0.8, "boxT": 0.7, "gap": 0.7,
          "margin": 1, "bg": "#ffffff", "rowAlign": "right",
          "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True},
          "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4, "textSize": 9,
                    "margin": 5, "gap": 3}}
#: Step 1's hidden numbers at scale 1.5 on these files: input to painted, median and p95, ms (Task 8's report).
_STEP1 = {"box drag": (18, 21), "contrast drag": (11, 14), "drag during cold read": (18.6, 24)}
_BAR_UM_PER_PX = 0.5895        # Only so that a bar is drawn: the value the old project typed, as in s19_export.py.


class _BenchFigure:
    """The buffers of three rows of four panels, composed only when the canvas is about to paint them."""

    def __init__(self, zg, zc, zoom_sources, Merger, outlined=False):
        self.zg, self.zc, self.zoom_sources = zg, zc, zoom_sources
        self.outlined = outlined
        self.scans = {"dic": None, "stain": None}
        self.levels = {"dic": None, "stain": None}
        self.chain = self.state = self.layout = self.ops = self.panel_h = None
        self.pool = ThreadPoolExecutor(_N_LEVELS, thread_name_prefix="bench-level")
        self.mergers = {level: Merger() for level in range(_N_LEVELS)}
        self.raw = {}
        self.panels = {}
        self.stale_rows, self.stale_windows = {}, set()
        self.composed = []

    def add_scan(self, channel, scan):
        self.scans[channel] = scan
        plane, role, gamma = ((scan.plane or 0, self.zc.ROLE_GRAY, 1) if channel == "dic"
                              else (_STAIN_PLANE, self.zc.ROLE_STAIN, _STAIN_GAMMA))
        if self.levels[channel] is None:
            start = self.zc.start_contrast(scan.hists[plane], scan.value_range, role)
            self.levels[channel] = (start["min"][0], start["max"][0], gamma)
        if self.chain is None:
            h, w = scan.shape[:2]
            self.chain = self.zg.seed_chain(w, h, _N_LEVELS, 1, "whole")
            self.state = {"nPanels": _N_LEVELS, "zoomAspect": 1, "style": _STYLE,
                          "pixelSize": _BAR_UM_PER_PX if self.outlined else None, "pixelLinked": True,
                          "rows": [{"id": "B1", "view": name, "label": name, "chain": self.chain} for name in _ROWS],
                          "outline": {"label": self.outlined, "scale": self.outlined}}
        self.go_stale(windows=True)

    def go_stale(self, levels=None, rows=(0, 1, 2), windows=False):
        for level in range(_N_LEVELS) if levels is None else levels:
            self.stale_rows.setdefault(level, set()).update(rows)
            if windows:
                self.stale_windows.add(level)

    def fit(self, available_w, available_h):
        """Largest panel height whose figure fits both ways, as Step 1's panel did, so that it paints as many pixels.
        The real rule scrolls several rows, which needs the real panel."""
        lo, hi = 24, 6000
        while hi - lo > 1:
            mid = (lo + hi) // 2
            w, h = self.zg.compute_layout(self.state, mid).figure
            lo, hi = (mid, hi) if w <= available_w and h <= available_h else (lo, mid)
        self.panel_h = lo
        self.layout = self.zg.compute_layout(self.state, lo)
        self.ops = self.zg.figure_ops(self.state, self.layout)
        self.panels = {}
        self.go_stale(windows=True)

    def set_chain(self, chain):
        old, self.chain = self.chain, chain
        for row in self.state["rows"]:
            row["chain"] = chain
        self.go_stale([level for level in range(_N_LEVELS) if old[level] != chain[level]], windows=True)
        self.layout = self.zg.compute_layout(self.state, self.panel_h)
        self.ops = self.zg.figure_ops(self.state, self.layout)

    def _panel(self, level, row=0):
        return next(p for p in self.layout.panels if p["row"] == row and p["level"] == level)

    def _windows(self, level):
        """Each channel's raw values for this level's crop, from the pyramid, the stain's shifted by the offset."""
        crop, img = self.chain[level], self._panel(level)["img"]
        x, y, w, h, out_w, out_h = crop["x"], crop["y"], crop["w"], crop["h"], img["w"], img["h"]
        window = self.zoom_sources.pyramid_window
        self.raw[level] = {"dic": window(self.scans["dic"], self.scans["dic"].plane or 0, x, y, w, h, out_w, out_h),
                           "stain": window(self.scans["stain"], _STAIN_PLANE, x - _OFFSET[0], y - _OFFSET[1], w, h,
                                           out_w, out_h)}

    def _into(self, row, level, rgb):
        """Into the panel's own array, as the ``uint32`` the canvas blits with no conversion."""
        h, w = rgb.shape[:2]
        held = self.panels.get((row, level))
        if held is None or held[0].shape[:2] != (h, w):
            bgra = np.empty((h, w, 4), np.uint8)
            held = (bgra, bgra.view(np.uint32).reshape(h, w))
            self.panels[(row, level)] = held
        cv2.cvtColor(rgb, cv2.COLOR_RGB2BGRA, dst=held[0])

    def _draw_level(self, level, rows, windows):
        if windows:
            self._windows(level)
        raw, merger = self.raw[level], self.mergers[level]
        lo, hi, gamma = self.levels["dic"]
        merger.set_channel("dic", raw["dic"][0], lo, hi, gamma, None, raw["dic"][1], keep=True)
        lo, hi, gamma = self.levels["stain"]
        merger.set_channel("stain", raw["stain"][0], lo, hi, gamma, _BLUE, raw["stain"][1], keep=True)
        merger.set_channel("second", raw["stain"][0], lo, hi, gamma, _GREEN, raw["stain"][1], keep=True)
        for row in rows:
            self._into(row, level, {0: lambda: merger.compose("screen", "dic", []),
                                    1: lambda: merger.compose("screen", None, ["stain"]),
                                    2: lambda: merger.compose("screen", "dic", ["stain", "second"])}[row]())

    def images(self):
        """What the canvas calls inside a paint that needs a frame: one thread per level, each writing only its own
        panels."""
        rows, windows = self.stale_rows, self.stale_windows
        self.stale_rows, self.stale_windows = {}, set()
        if rows:
            self.composed.append(len(rows))
            list(self.pool.map(lambda level: self._draw_level(level, sorted(rows[level]), level in windows), rows))
        return {key: held[1] for key, held in self.panels.items()}


def _pass_job(zoom_sources, files, stop):
    """Each file's pass, one after another, reporting its percent, as Step 1's panel did."""
    def work(task):
        for channel, path in files:
            seen = [-1]

            def progress(done, total, channel=channel, seen=seen):
                percent = done * 100 // max(total, 1)
                if percent != seen[0]:
                    seen[0] = percent
                    task.report(("progress", channel, percent))

            scan = zoom_sources.scan(path, should_stop=stop.is_set, on_progress=progress)
            if scan is None:
                return
            task.report(("scanned", channel, scan))
    return work


def _build_panel(figure, modules):
    """A sidebar with the contrast slider, and the real canvas beside it, in Step 1's window."""
    from qtpy.QtCore import Qt
    from qtpy.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

    class Panel(QWidget):
        def __init__(self):
            super().__init__()
            row = QHBoxLayout(self)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(0)
            side = QWidget(self)
            side.setFixedWidth(_SIDEBAR_W)
            column = QVBoxLayout(side)
            self.contrast_label = QLabel("Hoechst Maximum", side)
            column.addWidget(self.contrast_label)
            self._slider = QSlider(Qt.Orientation.Horizontal, side)
            self._slider.setEnabled(False)
            column.addWidget(self._slider)
            self.status = QLabel("", side)
            column.addWidget(self.status)
            column.addStretch(1)
            row.addWidget(side)
            self.canvas = modules["ZoomCanvas"](self)
            row.addWidget(self.canvas, 1)
            self.figure = figure
            self.stop = threading.Event()
            self.pass_busy = False
            self.reading = {}
            self.canvas.box_changed.connect(self._on_box)
            self._slider.valueChanged.connect(self._on_contrast)

        def sync(self):
            self.canvas.set_view(modules["CanvasStatus"](state=figure.state), figure.layout, figure.ops, figure.images)

        def _on_box(self, _well, chain, _finished):
            figure.set_chain(chain)
            self.sync()

        def _on_contrast(self, value):
            self.canvas.input_arrived("contrast")
            lo, _hi, gamma = figure.levels["stain"]
            figure.levels["stain"] = (lo, max(float(value), lo + 1), gamma)
            figure.go_stale(rows=(1, 2))
            self.contrast_label.setText(f"Hoechst Maximum {value}")
            self.sync()

        def start_pass(self):
            self.pass_busy = True
            self.reading = {"dic": 0, "stain": 0}
            files = [("dic", DIC_PATH), ("stain", STAIN_PATH)]
            modules["qt_worker"].run_task(_pass_job(modules["zoom_sources"], files, self.stop),
                                          on_progress=self._on_report, on_done=self._on_pass_done,
                                          on_error=self._on_failed, name=_PASS_JOB, on_quit=self.stop.set)

        def _on_report(self, report):
            kind, channel, value = report
            if kind == "progress":
                self.reading[channel] = value
                self.status.setText(f"Reading {channel}: {value}%")
                return
            figure.add_scan(channel, value)
            self.reading.pop(channel, None)
            if figure.scans["dic"] is None or figure.scans["stain"] is None:
                return                              # this bench draws nothing until it has both
            if figure.layout is None:
                figure.fit(*self.canvas.available_size())
            self.sync()
            lo, hi, _gamma = figure.levels["stain"]
            self._slider.blockSignals(True)
            self._slider.setRange(int(lo) + 1, int(figure.scans["stain"].value_range[1]))
            self._slider.setValue(int(hi))
            self._slider.blockSignals(False)
            self._slider.setEnabled(True)

        def _on_pass_done(self, _result):
            self.pass_busy = False

        def _on_failed(self, exc):
            self.pass_busy = False
            print(f"the pass failed: {exc}", flush=True)

    return Panel()


def _box_points(panel, moves=_DRAG_MOVES):
    """The red box in panel 1 of the DIC row, pressed at its middle and carried around in it. Every level below
    moves."""
    figure, dpr = panel.figure, panel.canvas.devicePixelRatioF()
    p = next(p for p in figure.layout.panels if p["row"] == 0 and p["level"] == 0)
    crop, box, img = p["box"], p["next_box"], p["img"]
    ox, oy = panel.canvas.figure_origin()
    x = (img["x"] + (box["x"] + box["w"] / 2 - crop["x"]) * img["w"] / crop["w"] + ox) / dpr
    y = (img["y"] + (box["y"] + box["h"] / 2 - crop["y"]) * img["h"] / crop["h"] + oy) / dpr
    return [(int(x + 90 * math.sin(i / 11)), int(y + 60 * math.sin(i / 7))) for i in range(moves + 1)]


def _recentre(panel):
    """The seeded boxes again, or the next drag runs the box into the image's edge and flatters the median."""
    figure = panel.figure
    h, w = figure.scans["dic"].shape[:2]
    figure.set_chain(figure.zg.seed_chain(w, h, _N_LEVELS, 1, "whole"))
    panel.sync()


def _settle(panel):
    from qtpy.QtCore import QEventLoop, QTimer

    from raman.core import qt_wait
    if not qt_wait.wait_for(lambda: not panel.pass_busy, timeout_s=180):
        raise RuntimeError("the pass did not end in 180 s")
    loop = QEventLoop()
    QTimer.singleShot(150, loop.quit)
    loop.exec()
    panel.canvas.repaint()


def _run(bench, name, panel, points, widget, out_dir, film=False, paint_widget=None, drive=None):
    load = _load()
    psutil.cpu_percent()
    disk0, wall = _device_read_mb(drive), time.perf_counter()
    panel.figure.composed = []
    result = bench.run_drag(widget, points, film_dir=out_dir if film else None, paint_widget=paint_widget)
    during = psutil.cpu_percent()
    composed = panel.figure.composed
    result.update(scenario=name, cpu_before=load, cpu_during=during, seconds=round(time.perf_counter() - wall, 2),
                  disk_read_mb=None if drive is None else round(_device_read_mb(drive) - disk0, 1),
                  composed=len(composed), composed_levels=sorted(set(composed)))
    print(f"{name:26s} cpu before {load:5.1f} during {during:5.1f} | {json.dumps(_row(result))}"
          f" | cursor {result['cursor_moved']} errors {len(result['errors'])}", flush=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scenarios", default="box,contrast,cold")
    parser.add_argument("--label", default="")
    parser.add_argument("--film", action="store_true", help="add a filmed run of each scenario, kept out of the numbers")
    parser.add_argument("--outline", action="store_true", help="draw what a new stain figure draws, outlines and bars")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from raman.app import gui_env
    from raman.app.zoom_eval import bench, report
    from raman.app.zoom_figure_canvas import CanvasStatus, ZoomCanvas
    from raman.core import qt_wait, qt_worker
    from raman.core.channel_merge import Merger
    from raman.imaging import zoom_sources
    from raman.session import zoom_contrast, zoom_geometry
    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        rep = report.Report("Task 18, the canvas bench", out)
        rep.add("box, contrast and cold drags on the real files", report.NOT_RUN, {"why": "E: is not connected"})
        print(rep.write(), flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())

    figure = _BenchFigure(zoom_geometry, zoom_contrast, zoom_sources, Merger, outlined=args.outline)
    panel = _build_panel(figure, {"ZoomCanvas": ZoomCanvas, "CanvasStatus": CanvasStatus, "qt_worker": qt_worker,
                                  "zoom_sources": zoom_sources})
    rig.show_hidden(panel, _WINDOW)
    wall = time.perf_counter()
    panel.start_pass()
    _settle(panel)
    print(f"passes landed in {time.perf_counter() - wall:.1f} s", flush=True)
    canvas = panel.canvas
    print(f"dpr {canvas.devicePixelRatioF()} canvas {canvas.width()}x{canvas.height()} figure {figure.layout.figure} "
          f"panel_h {figure.panel_h} levels {figure.levels}", flush=True)
    rig.capture(panel, out, "settled")

    calibration = bench.calibrate(canvas)
    print("calibrate", calibration, flush=True)
    if not calibration["ok"]:
        calibration = bench.calibrate(canvas)
        print("calibrate again", calibration, flush=True)

    drive = _physical_drive("E")
    print("E: is", drive, flush=True)
    runs, wanted = [], args.scenarios.split(",")

    if "box" in wanted:
        for i in range(args.repeats):
            _recentre(panel)
            _settle(panel)
            runs.append(_run(bench, f"box drag {i + 1}", panel, _box_points(panel), canvas, out))
        if args.film:
            _recentre(panel)
            _settle(panel)
            _run(bench, "box drag, filmed", panel, _box_points(panel), canvas, os.path.join(out, "film_box"), film=True)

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
            qt_wait.wait_for(lambda: any(v > 0 for v in panel.reading.values()), timeout_s=20)
            result = _run(bench, name, panel, _box_points(panel), canvas,
                          os.path.join(out, "film_cold") if film else out, film=film, drive=drive)
            result["pass_alive_after"] = panel.pass_busy
            start = time.perf_counter()
            _settle(panel)
            result["pass_rest_s"] = round(time.perf_counter() - start, 1)
            result["disk_read_whole_pass_mb"] = round(_device_read_mb(drive) - disk0, 1)
            print(f"  pass alive after the drag: {result['pass_alive_after']}, the rest took "
                  f"{result['pass_rest_s']} s, E: read {result['disk_read_whole_pass_mb']} MB in all", flush=True)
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

    rep = report.Report(f"Task 18, the canvas bench{' ' + args.label if args.label else ''}", out)
    for scenario, step1 in _STEP1.items():
        chosen = [r for r in runs if r["scenario"].startswith(scenario)]
        if not chosen:
            continue
        medians = [r["input_to_painted"]["median"] for r in chosen]
        p95s = [r["input_to_painted"]["p95"] for r in chosen]
        met = (None not in medians and None not in p95s and max(medians) < 20 and max(p95s) < 50
               and not any(r["errors"] or r["cursor_moved"] for r in chosen))
        rep.add(f"{scenario}: GUI work, not feel, against median under 20 ms and p95 under 50 ms",
                report.PASS if met else report.FAIL,
                {"input to painted medians": medians, "p95s": p95s, "Step 1 median and p95": step1,
                 "cpu before": [r["cpu_before"] for r in chosen]}, selftest=bool(calibration["ok"]))
    rep.herb("How a drag on the real canvas feels on a real display: hidden numbers stop at the raster.")
    print(rep.write(), flush=True)
    with open(os.path.join(out, "table.md"), "w", encoding="ascii") as fh:
        fh.write(table + "\n")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
