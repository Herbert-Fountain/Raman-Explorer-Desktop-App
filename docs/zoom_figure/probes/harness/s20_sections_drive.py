"""Task 20, the sections: the real panel alone, hidden, on the real P5 B1 pair, every fold opened and pictured, and then the
controls a morning's work uses: a typed scale, a contrast drag, Auto, Preview Size at Export Pixels, and a real export of each kind.

Pictures to read: ``b1.png`` as it opens (mock 2), ``sidebar_full.png`` with every fold open, ``typed.png`` after a pixel size is
typed, ``dragged.png`` after a contrast drag, ``export_pixels.png`` at Preview Size Export Pixels, and ``exported.png`` with the
footer's Last Export row, plus the files themselves under ``exports``. Hidden numbers stop at the raster.

Files on E: are opened read-only. Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s20_sections_drive.py --out %TEMP%\\raman_zoom_eval\\task20\\sections
"""
import argparse
import json
import math
import os
import statistics
import sys
import time

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"


def _wait(panel, qt_wait, app):
    settled = qt_wait.wait_for(panel.when_idle, timeout_s=600)
    panel.canvas.repaint()
    app.processEvents()
    return settled


def _named(panel, cls, name):
    return panel.findChild(cls, name)


def _contrast_bench(panel, hist, gui_flows, QEvent, QPointF, Qt, moves=200):
    """A contrast drag through the real panel, the time from each move to the figure painted, GUI work only. Hidden numbers stop
    at the raster: nothing here says how it looks on a real display."""
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    width = hist.width()
    gui_flows._send_mouse(hist, QEvent.Type.MouseButtonPress, QPointF(width - 2, 30), left, left)
    times = []
    for i in range(moves):
        x = width * (0.6 + 0.3 * math.sin(i / 9))
        t0 = time.perf_counter()
        gui_flows._send_mouse(hist, QEvent.Type.MouseMove, QPointF(x, 30), none, left)
        panel.canvas.repaint()
        times.append((time.perf_counter() - t0) * 1000)
    gui_flows._send_mouse(hist, QEvent.Type.MouseButtonRelease, QPointF(width * 0.9, 30), left, none)
    times.sort()
    return {"moves": moves, "median_ms": round(statistics.median(times), 2), "p95_ms": round(times[int(moves * 0.95)], 2)}


def _type(gui_flows, field, text, Qt, QTest):
    gui_flows.type_text(field, text)
    QTest.keyClick(field, Qt.Key.Key_Return)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dic", default=DIC_PATH)
    parser.add_argument("--stain", default=STAIN_PATH)
    parser.add_argument("--no-exports", action="store_true")
    args = parser.parse_args(argv)
    out = os.path.abspath(args.out)
    exports = os.path.join(out, "exports")
    os.makedirs(exports, exist_ok=True)

    from raman.app.zoom_eval import rig
    facts = rig.start_app(platform="windows", scale=1.5, run_dir=os.path.join(out, "run"))
    from qtpy.QtCore import QEvent, QPointF, Qt
    from qtpy.QtTest import QTest
    from qtpy.QtWidgets import QApplication, QLabel, QLineEdit, QWidget

    from raman.app import gui_env, gui_flows
    from raman.app.zoom_figure_panel import build_zoom_figure_panel
    from raman.core import qt_wait

    if not (os.path.isfile(args.dic) and os.path.isfile(args.stain)):
        print("NOT RUN: the real pair is not there. E: is not connected?", flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())
    picks = []
    panel = build_zoom_figure_panel(get_experiment=lambda: None, experiment_folder=lambda: None, selected_well=lambda: None,
                                    owner=None, cfg={}, pick_save_path=lambda suggested: picks.pop(0) if picks else "")
    rig.show_hidden(panel)
    result = {"facts": facts, "steps": {}}
    rig.capture(panel, out, "empty")

    with gui_flows.SlotErrorGuard() as slots, gui_flows.ClipboardGuard() as clipboard, gui_flows.FileDialogAnswer().open_many(
            [args.dic, args.stain]) as answers:
        t0 = time.perf_counter()
        gui_flows.press(panel, "Add Files")
        result["steps"]["settled"] = _wait(panel, qt_wait, QApplication)
        result["steps"]["add_files_s"] = round(time.perf_counter() - t0, 1)
        rig.capture(panel, out, "b1")
        result["footer_lines"] = [w.text() for w in panel.footer.findChildren(QLabel) if w.isVisibleTo(panel) and w.text()]

        for fold in panel.folds.values():
            fold.set_open(True)
        panel.tell_sections()
        QApplication.processEvents()
        content = panel.side_area.widget()
        rig.capture(content, out, "sidebar_full")
        for name in ("Scale Bar", "Style", "Export Options"):
            panel.folds[name].set_open(False)
        panel.tell_sections()
        QApplication.processEvents()

        _type(gui_flows, _named(panel, QLineEdit, "field_pixel_size"), "0.5895", Qt, QTest)
        result["steps"]["typed_settled"] = _wait(panel, qt_wait, QApplication)
        result["check_after_typed"] = list(panel._status.check_lines)
        rig.capture(panel, out, "typed")

        hist = panel.findChild(QWidget, "zoom_histogram")
        panel.folds["Contrast"].set_open(True)
        gui_flows._scroll_into_view(hist)
        QApplication.processEvents()
        width = hist.width()
        t0 = time.perf_counter()
        gui_flows.drag_on(hist, [(int(width * 0.9), 30), (int(width * 0.7), 30), (int(width * 0.5), 30)])
        result["steps"]["contrast_drag_s"] = round(time.perf_counter() - t0, 3)
        result["steps"]["drag_settled"] = _wait(panel, qt_wait, QApplication)
        result["steps"]["undo_steps_after_drag"] = panel._history.steps()
        S = json.loads(panel.state_json())
        c = S["wells"][0]["channels"][1]
        result["contrast_after_drag"] = S["shared"][c["contrast_key"]]
        rig.capture(panel, out, "dragged")
        result["contrast_bench"] = _contrast_bench(panel, hist, gui_flows, QEvent, QPointF, Qt)
        result["steps"]["after_bench_settled"] = _wait(panel, qt_wait, QApplication)
        gui_flows.press(panel, "Auto")
        _wait(panel, qt_wait, QApplication)
        S = json.loads(panel.state_json())
        result["contrast_after_auto"] = S["shared"][c["contrast_key"]]

        if not args.no_exports:
            t0 = time.perf_counter()
            for fmt, label, name in (("tiff", "Export TIFF", "P5_B1.tif"), ("png", "PNG", "P5_B1.png"), ("svg", "SVG", "P5_B1.svg")):
                picks.append(os.path.join(exports, name))
                t1 = time.perf_counter()
                gui_flows.press(panel, label)
                _wait(panel, qt_wait, QApplication)
                result["steps"][f"export_{fmt}_s"] = round(time.perf_counter() - t1, 1)
            result["files"] = {name: os.path.getsize(os.path.join(exports, name)) for name in os.listdir(exports)}
            result["messages_after_export"] = panel.messages()
            rig.capture(panel, out, "exported")
            gui_flows.press(panel, "Copy Caption")
            result["caption"] = clipboard.texts[-1] if clipboard.texts else None

        panel.set_preview_exact(True)
        result["steps"]["exact_settled"] = _wait(panel, qt_wait, QApplication)
        result["exact_img_h"] = panel.layout_rects()[0]["img"]["h"]
        result["exact_quality"] = panel.panel_quality()
        rig.capture(panel, out, "export_pixels")
        panel.set_preview_exact(False)
        _wait(panel, qt_wait, QApplication)

        result["dialogs"] = answers.unexpected + rig.dialogs_seen()
        result["slot_errors"] = [str(error) for error in slots.errors]

    panel.dispose()
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    result["tripwire"] = touched
    with open(os.path.join(out, "sections.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1, default=str)
    print(json.dumps({key: value for key, value in result.items() if key != "facts"}, indent=1, default=str), flush=True)
    return 1 if touched or result["slot_errors"] or result["dialogs"] else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
