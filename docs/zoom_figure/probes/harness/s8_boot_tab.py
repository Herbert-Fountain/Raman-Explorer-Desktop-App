"""The real app, hidden: does the tab appear beside the others, and does pressing it leave the app alone?

Boots the real app through the capture seam (``gui_flows.boot``, so ``gui_env.isolate`` comes first and the window is
``WA_DontShowOnScreen``), with no session and no experiment, and presses Zoom Figure's own menu entry. Checks the tab is
right of Machine Learning, the router and the bullet moved, the central widget is the real panel, no well was opened, no
experiment appeared and no dialog tried to open. Then Add Files on the real P5 B1 pair through the operator's picker, pixels
on the canvas, and leaving and coming back keeps the panel and its boxes. Writes ``zoom_figure.png`` to read and takes the
tripwire before and after. A watchdog ends the process at 3 minutes, because a boot that long has gone wrong and must be
looked at, not waited for.

Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s8_boot_tab.py --out %TEMP%\\raman_zoom_eval\\task20\\boot
"""
import argparse
import json
import os
import sys
import threading
import time

_WATCHDOG_S = 180
DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"


def _hard_stop():
    print(f"BOOT TOOK OVER {_WATCHDOG_S} s: stopped here, not retried", flush=True)
    os._exit(3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    threading.Timer(_WATCHDOG_S, _hard_stop).start()

    from raman.app import gui_env, gui_flows
    before = gui_env.snapshot(gui_env.profile_paths())
    started = time.perf_counter()
    facts = {}

    def on_ready(objs):
        facts["boot_s"] = round(time.perf_counter() - started, 1)
        with gui_flows.UndrivenModalGuard() as modal, gui_flows.RealDialogGuard() as real, gui_flows.SlotErrorGuard() as slots:
            _drive(objs, out, facts)
            facts["dialogs"] = list(real.seen) + list(getattr(modal, "seen", []))
            facts["slot_errors"] = list(slots.errors)
            gui_flows.step("no dialog tried to open", not facts["dialogs"], facts["dialogs"])
            gui_flows.step("no slot raised", not facts["slot_errors"], facts["slot_errors"])
        facts["report_code"] = gui_flows.report()

    gui_flows.boot(on_ready)
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    facts["tripwire_changes"] = touched
    gui_flows.step("the operator's files were left alone", not touched, touched)
    facts["seconds"] = round(time.perf_counter() - started, 1)
    print(json.dumps(facts, indent=1, default=str), flush=True)
    with open(os.path.join(out, "boot_facts.json"), "w", encoding="ascii") as fh:
        json.dump(facts, fh, indent=1, default=str)
    return facts.get("report_code", 1) or (1 if touched else 0)


def _labels(window):
    return [a.text().replace("&", "").replace("\N{BLACK CIRCLE}", "").strip() for a in window.menuBar().actions()]


def _drive(objs, out, facts):
    from qtpy.QtWidgets import QApplication
    from raman.app import gui_flows, gui_probe
    from raman.app.zoom_eval import rig
    from raman.app.zoom_figure_panel import ZoomFigurePanel
    from raman.core import qt_wait

    window = objs["viewer"].window._qt_window
    window.show()                                         # WA_DontShowOnScreen is set in the seam: invisible
    gui_probe.settle(300)
    router, controller, state = objs["mode_router"], objs["experiment_controller"], objs["targeting_shared"]["state"]
    visible = rig._visible_windows()
    gui_flows.step("no window of the app is on the real screen", not visible, visible)

    labels = _labels(window)
    facts["menu"] = labels
    gui_flows.step("Zoom Figure is right of Machine Learning",
                   "Zoom Figure" in labels and labels.index("Machine Learning") < labels.index("Zoom Figure"), labels)

    facts["mode_before"] = router.current
    active_before, folder_before = state.get("active_well_id"), controller.experiment_folder()
    facts["experiment_folder"] = folder_before
    current = gui_flows.menu_switch(objs, "Zoom Figure")
    gui_flows.step("the router went to Zoom Figure", current == "Zoom Figure", current)
    central = window.centralWidget()
    gui_flows.step("the central widget is the real panel", isinstance(central, ZoomFigurePanel), type(central).__name__)
    bullets = [a.text() for a in window.menuBar().actions() if a.text().startswith("\N{BLACK CIRCLE}")]
    facts["bullets"] = bullets
    gui_flows.step("the bullet is on Zoom Figure alone", bullets == ["\N{BLACK CIRCLE} &Zoom Figure"], bullets)
    gui_flows.step("no well was opened or swapped", state.get("active_well_id") == active_before,
                   state.get("active_well_id"))
    gui_flows.step("no experiment appeared", controller.experiment_folder() == folder_before,
                   controller.experiment_folder())
    gui_flows.step("the empty tab says what to do", "Add Files" in central.canvas.words(), central.canvas.words())
    rig.capture(central, out, "empty_tab")

    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        gui_flows.step_not_run("the real files on the canvas", "E: is not connected")
    else:
        t0 = time.perf_counter()
        with gui_flows.FileDialogAnswer().open_many([DIC_PATH, STAIN_PATH]) as answers:
            gui_flows.press(central, "Add Files")
            landed = qt_wait.wait_for(central.when_idle, timeout_s=120)
        facts["read_s"] = round(time.perf_counter() - t0, 1)
        facts["picker_bad_parents"] = answers.bad_parents
        gui_flows.step("the picker had a real window as its owner", not answers.bad_parents, answers.bad_parents)
        S = json.loads(central.state_json())
        gui_flows.step("both passes, the aligner and the refine landed", landed and len(S["wells"]) == 1, facts["read_s"])
        stain = next(c for c in S["wells"][0]["channels"] if c["name"] == "Hoechst")
        facts["hoechst"] = {key: stain[key] for key in ("how", "offset", "color")}
        gui_flows.step("the Hoechst lines up as the design measured", stain["offset"] == [29, 23], stain["offset"])
        central.canvas.repaint()
        QApplication.processEvents()
        grab = central.canvas.grab().toImage()
        gui_flows.step("the figure has pictures in it", not grab.isNull() and grab.pixelColor(200, 200) != grab.pixelColor(2, 2))
        facts["dpr"] = central.canvas.devicePixelRatioF()
        facts["layout"] = central.layout_rects()[:1]
        facts["quality"] = [row["quality"] for row in central.panel_quality()]
        facts["messages"] = central.messages()

    rig_paths = rig.capture(central, out, "zoom_figure")
    facts["png"] = rig_paths["png"]
    window_grab = os.path.join(out, "window.png")
    window.grab().save(window_grab)
    facts["window_png"] = window_grab

    # Leave and come back: the figure survives, and leaving does not disturb anything.
    held, document = central, central.state_json()
    gui_flows.menu_switch(objs, "Machine Learning")
    back = gui_flows.menu_switch(objs, "Zoom Figure")
    gui_flows.step("coming back shows the same panel, boxes and all",
                   back == "Zoom Figure" and window.centralWidget() is held and held.state_json() == document)
    gui_flows.step("still no well was opened or swapped", state.get("active_well_id") == active_before,
                   state.get("active_well_id"))
    facts["frames_env"] = os.environ.get("RAMAN_ZOOM_FRAMES")


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
