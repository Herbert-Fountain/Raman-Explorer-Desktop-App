"""Task 21 on the real P4 F1 pair and P4 D1 pair, hidden, on the windows platform at scale 1.5: pictures of Check By Eye to read, a drag in it through
the interaction bench, ``placement.audit`` at 1366x768, 1707x1067 and 1920x1080 with the view open, and the census into the view and back.

Pictures to read: ``f1_0_0.png``, ``f1_41_-3.png``, ``f1_41_-3_1to2.png``, ``d1_63_150.png`` and each ``overlay_<size>.png``. The aligner refused both wells, so
there is no ground truth: what they show is an impression. Hidden numbers stop at the raster: a hidden window presents nothing, so these say what the GUI
thread spends and nothing about how a drag looks on a real display, which is Herb's.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s21_check_by_eye.py --out %TEMP%\\raman_zoom_eval\\task21\\real
"""
import argparse
import json
import math
import os
import sys
import time

F1 = (r"E:\Keyence Images\Passage 4 pHDFs\Well F1\P4_10_16_26_F1_DIC.tif", r"E:\Keyence Images\Passage 4 pHDFs\Well F1\P4_10_16_26_F1_Hoechst.tif")
D1 = (r"E:\Keyence Images\Passage 4 pHDFs\Well D1\P4_10_16_26_D1_DIC.tif", r"E:\Keyence Images\Passage 4 pHDFs\Well D1\P4_10_16_26_D1_Hoechst.tif")
B1 = (r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif", r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif")
SIZES = ((1366, 768), (1707, 1067), (1920, 1080))
_RUNS = 3
_DRAG_MOVES = 200
_BIG_S = 900
_VIEW_NAMES = ("btn_adjust", "btn_check_action", "btn_check_done", "btn_check_cancel", "btn_check_one_to_two", "btn_check_one_to_one",
               "field_check_dx", "field_check_dy", "zoom_check_canvas")


def _stain(panel):
    return next(c for well in panel.state()["wells"] for c in well["channels"] if c["name"] == "Hoechst")


def _typed(panel, dx, dy):
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest

    from raman.app import gui_flows
    for field, value in zip(panel.check.fields(), (dx, dy)):
        gui_flows.type_text(field, str(value))
        QTest.keyClick(field, Qt.Key.Key_Return)


def _settled(panel):
    from qtpy.QtWidgets import QApplication

    from raman.core import qt_wait
    if not qt_wait.wait_for(panel.when_idle, timeout_s=_BIG_S):
        raise RuntimeError(f"the panel was not idle after {_BIG_S} s")
    for _ in range(10):
        QApplication.processEvents()


def _add(panel, pair):
    start = time.perf_counter()
    panel.add_files(list(pair))
    _settled(panel)
    panel.canvas.repaint()
    return round(time.perf_counter() - start, 1)


def _picture(panel, out, name):
    from raman.app.zoom_eval import rig
    _settled(panel)
    panel.check.canvas.repaint()
    shot = rig.capture(panel, out, name)
    print(f"{name}: offset {panel.check.offset()} windows {[w.box for w in panel.check.windows()]} words {panel.check.words()!r} {shot['png']}", flush=True)
    return {"png": shot["png"], "offset": panel.check.offset(), "boxes": [w.box for w in panel.check.windows()], "words": panel.check.words()}


def _windows_alone(panel, out, name, zoom=1):
    """Each window at full size, for reading what lands on what. Cut from a grab, so it is what the view drew."""
    from raman.app.zoom_eval import rig
    image = panel.check.canvas.grab().toImage()
    paths = []
    for i, window in enumerate(panel.check.windows()):
        (x, y), _ = panel.check.canvas.shown_at(i)
        cell = panel.check.canvas._cells(len(panel.check.windows()))[i]
        side_w = min(cell[2], window.box[2] * zoom)
        side_h = min(cell[3], window.box[3] * zoom)
        paths.append(rig._save(image.copy(x, y, side_w, side_h), os.path.join(out, f"{name}_window_{i + 1}.png")))
    return paths


def _points(canvas, moves=_DRAG_MOVES):
    """Round the middle of the view, within what was read round each window, so that no read comes into it."""
    x, y = canvas.width() // 2, canvas.height() // 2
    return [(int(x + 110 * math.sin(i / 11)), int(y + 70 * math.sin(i / 7))) for i in range(moves + 1)]


def _row(r):
    return {"moves": r["moves"], "paints": r["paints"], "moves_per_s": r["moves_per_s"], "handler_median": r["handler"]["median"],
            "paint_median": r["paint"]["median"], "paint_p95": r["paint"]["p95"], "sync_median": r["sync"]["median"],
            "input_to_painted_median": r["input_to_painted"]["median"], "input_to_painted_p95": r["input_to_painted"]["p95"],
            "input_to_painted_max": r["input_to_painted"]["max"], "over_50": r["input_to_painted"]["over_50"],
            "paint_gap_median": r["paint_gap"]["median"], "paint_gap_p95": r["paint_gap"]["p95"], "heartbeat_longest": r["heartbeat"]["longest"],
            "cursor_moved": r["cursor_moved"], "errors": len(r["errors"])}


def _bench_runs(panel, out, name, *, film=False):
    from raman.app.zoom_eval import bench
    runs, start = [], list(panel.check.offset())
    for i in range(_RUNS):
        panel.check._set_offset(start)
        _settled(panel)
        result = bench.run_drag(panel.check.canvas, _points(panel.check.canvas), cadence_ms=16,
                                film_dir=os.path.join(out, f"film_{name}") if film and i == 0 else None)
        runs.append(_row(result))
        print(f"{name} run {i + 1}: {json.dumps(runs[-1])}", flush=True)
    panel.check._set_offset(start)
    _settled(panel)
    return runs


def _shown(rows):
    return [row for row in rows if not row["hidden"]]


def _resized(panel, size, QApplication):
    panel.window().resize(*size)
    for _ in range(20):
        QApplication.processEvents()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--skip-d1", action="store_true")
    parser.add_argument("--skip-b1", action="store_true", help="no drag on the denser P5 B1 stain")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from qtpy.QtWidgets import QApplication

    from raman.app import gui_env, gui_flows
    from raman.app.zoom_eval import bench, census, placement
    from raman.app.zoom_figure_panel import build_zoom_figure_panel

    missing = [path for path in (*F1, *D1, *B1) if not os.path.isfile(path)]
    if any(path in missing for path in F1):
        print(f"NOT RUN: the real F1 pair is not there: {missing}", flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())
    result = {"facts": facts, "missing": missing, "pictures": {}, "bench": {}, "audit": {}}

    def build():
        return build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None,
                                       owner=None, cfg={})

    panel = build()
    rig.show_hidden(panel, SIZES[1])
    with gui_flows.SlotErrorGuard() as slots:
        result["f1_add_s"] = _add(panel, F1)
        stain = _stain(panel)
        result["f1_state"] = {"how": stain["how"], "offset": stain["offset"], "aligner": stain["aligner"]}
        print(f"F1: {result['f1_state']}, added in {result['f1_add_s']} s", flush=True)
        gui_flows.press(panel, "Check By Eye")
        result["pictures"]["f1_0_0"] = _picture(panel, out, "f1_0_0")
        result["pictures"]["f1_0_0_windows"] = _windows_alone(panel, out, "f1_0_0")
        _typed(panel, 41, -3)
        result["pictures"]["f1_41_-3"] = _picture(panel, out, "f1_41_-3")
        result["pictures"]["f1_41_-3_windows"] = _windows_alone(panel, out, "f1_41_-3")

        gui_flows.press(panel, "1:2")
        result["pictures"]["f1_41_-3_1to2"] = _picture(panel, out, "f1_41_-3_1to2")
        result["pictures"]["f1_41_-3_1to2_windows"] = _windows_alone(panel, out, "f1_41_-3_1to2", zoom=2)

        result["bench"]["calibration"] = bench.calibrate(panel.check.canvas)
        print(f"calibration: {result['bench']['calibration']}", flush=True)
        result["bench"]["f1_1to2"] = _bench_runs(panel, out, "f1_1to2")
        at = list(panel.check.offset())
        centre = (panel.check.canvas.width() // 2, panel.check.canvas.height() // 2)
        gui_flows.drag_on(panel.check.canvas, [centre, (centre[0] + 100, centre[1])])
        result["drag_100_css_px_at_1to2"] = [panel.check.offset()[0] - at[0], panel.check.offset()[1] - at[1]]
        print(f"a 100 CSS px drag at 1:2 at scale {panel.devicePixelRatioF()}: {result['drag_100_css_px_at_1to2']} in the offset", flush=True)
        panel.check._set_offset(at)
        gui_flows.press(panel, "1:1")
        result["bench"]["f1_1to1"] = _bench_runs(panel, out, "f1_1to1", film=True)

        for size in SIZES:
            _resized(panel, size, QApplication)
            _settled(panel)
            rows = placement.audit(panel)
            placement.overlay(panel, _shown(rows), os.path.join(out, f"overlay_{size[0]}x{size[1]}.png"))
            shown = _shown(rows)
            view_rows = [row for row in shown if row["name"].startswith(("btn_check", "field_check", "zoom_check"))]
            result["audit"][f"{size[0]}x{size[1]}"] = {"shown": len(shown), "problems": [(row["name"], row["problems"]) for row in shown if row["problems"]],
                                                       "view": {row["name"]: row["rect"] for row in view_rows}}
            print(f"audit {size}: {json.dumps(result['audit'][f'{size[0]}x{size[1]}'])[:900]}", flush=True)
        _resized(panel, SIZES[1], QApplication)
        panel.check.cancel()
        _settled(panel)

        before_walk = panel.state_json()
        rows = census.walk(panel, os.path.join(out, "census"), only=_VIEW_NAMES)
        result["walk"] = {"rows": [(row["name"], row["effects"]) for row in rows], "problems": [(row["name"], row["problems"]) for row in rows if row["problems"]],
                          "came_back": panel.state_json() == before_walk and not panel.check.is_open()}
        print(f"census into the view: {json.dumps(result['walk'])[:1500]}", flush=True)

        if not args.skip_d1 and not any(path in missing for path in D1):
            result["d1_add_s"] = _add(panel, D1)
            gui_flows.press(panel, "Treat As Same Field")
            _settled(panel)
            d1 = next(c for well in panel.state()["wells"] if well["label"] == "D1" for c in well["channels"] if c["name"] == "Hoechst")
            result["d1_state"] = {"how": d1["how"], "offset": d1["offset"], "aligner": d1["aligner"]}
            print(f"D1: {result['d1_state']}", flush=True)
            panel.check.open(d1["id"])
            _typed(panel, 63, 150)
            result["pictures"]["d1_63_150"] = _picture(panel, out, "d1_63_150")
            result["pictures"]["d1_63_150_windows"] = _windows_alone(panel, out, "d1_63_150")
            panel.check.cancel()
            _settled(panel)
        result["slot_errors"] = list(slots.errors)
    panel.dispose()
    panel.close()

    if not args.skip_b1 and not any(path in missing for path in B1):
        denser = build()
        rig.show_hidden(denser, SIZES[1])
        with gui_flows.SlotErrorGuard() as slots:
            result["b1_add_s"] = _add(denser, B1)
            denser.check.open(_stain(denser)["id"])
            _settled(denser)
            result["pictures"]["b1_aligned"] = _picture(denser, out, "b1_aligned")
            result["bench"]["b1_1to1"] = _bench_runs(denser, out, "b1_1to1")
            gui_flows.press(denser, "1:2")
            result["bench"]["b1_1to2"] = _bench_runs(denser, out, "b1_1to2")
            result["b1_slot_errors"] = list(slots.errors)
        denser.dispose()
        denser.close()

    result["dialogs"] = rig.dialogs_seen()
    result["tripwire"] = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    with open(os.path.join(out, "check_by_eye.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1, default=str)
    print(f"dialogs {result['dialogs']} tripwire {result['tripwire']} slot errors {result.get('slot_errors')} {result.get('b1_slot_errors')}", flush=True)
    return 1 if result["tripwire"] or result["dialogs"] else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
