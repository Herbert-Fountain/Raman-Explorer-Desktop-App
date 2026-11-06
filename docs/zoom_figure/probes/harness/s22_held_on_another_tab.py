"""What a figure holds while its tab is not the one on screen: the working set of the real app, hidden, through ``mem.peak_in_child``.

The child boots the app by the capture seam, reads the OS's own number at each step, and goes through Experiment while a figure of
the real P5 B1 pair stays on the tab. A figure is built once and kept (spec 7.1), so what is read here is what it costs for as long as
the app is open. Files on E: are opened read-only. Every number comes from a hidden window. Run from the worktree root under the
venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s22_held_on_another_tab.py --out %TEMP%\\raman_zoom_eval\\task22\\held
"""
import argparse
import gc
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
_MB = 1 << 20
_SETTLE_MS = 2000


def _working_set_mb():
    import psutil
    return round(psutil.Process().memory_info().rss / _MB, 1)


def held_on_another_tab(run_dir) -> dict:
    """``{step: working set in MiB}`` over one boot: the tab empty, a figure read, and that figure kept while on another tab."""
    from raman.app import gui_flows, gui_probe
    from raman.core import qt_wait
    facts = {}

    def on_ready(objs):
        from raman.session import zoom_model as zm
        window, _hwnd = gui_flows.the_main_window(objs)
        with gui_flows.UndrivenModalGuard(), gui_flows.RealDialogGuard():
            gui_probe.settle(_SETTLE_MS)
            facts["booted_on_experiment"] = _working_set_mb()
            gui_flows.menu_switch(objs, "Zoom Figure")
            panel = window.centralWidget()
            gui_probe.settle(_SETTLE_MS)
            facts["tab_open_and_empty"] = _working_set_mb()
            started = time.perf_counter()
            with gui_flows.FileDialogAnswer().open_many([DIC_PATH, STAIN_PATH]):
                gui_flows.press(panel, "Add Files")
                facts["landed"] = qt_wait.wait_for(panel.when_idle, timeout_s=300)
            facts["read_s"] = round(time.perf_counter() - started, 1)
            gui_probe.settle(_SETTLE_MS)
            facts["figure_read_merged_only"] = _working_set_mb()
            gui_flows.menu_switch(objs, "Experiment")
            gc.collect()
            gui_probe.settle(_SETTLE_MS)
            facts["on_another_tab"] = _working_set_mb()
            gui_flows.menu_switch(objs, "Zoom Figure")
            for row in panel.table._rows.values():
                if not row.show.isChecked():
                    row.show.click()
            qt_wait.wait_for(panel.when_idle, timeout_s=300)
            gui_probe.settle(_SETTLE_MS)
            facts["figure_with_three_rows"] = _working_set_mb()
            gui_flows.menu_switch(objs, "Experiment")
            gc.collect()
            gui_probe.settle(_SETTLE_MS)
            facts["three_rows_on_another_tab"] = _working_set_mb()
            facts["wells"] = len(zm._copy(panel.state())["wells"])

    gui_flows.boot(on_ready, run_dir=run_dir, argv=("--config", r"configs\config.yaml"))
    return facts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    if not (os.path.isfile(DIC_PATH) and os.path.isfile(STAIN_PATH)):
        print("NOT RUN: E: is not connected", flush=True)
        return 2
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (_HERE, os.environ.get("PYTHONPATH"))))
    os.environ.pop("QT_QPA_PLATFORM", None)
    from raman.app import gui_env
    from raman.app.zoom_eval import mem
    before = gui_env.snapshot(gui_env.profile_paths())
    result = mem.peak_in_child("s22_held_on_another_tab:held_on_another_tab", os.path.join(out, "run"))
    result["tripwire"] = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    with open(os.path.join(out, "held.json"), "w", encoding="ascii") as fh:
        json.dump(result, fh, indent=1)
    print(json.dumps(result, indent=1), flush=True)
    return 1 if result["tripwire"] else 0


if __name__ == "__main__":
    sys.exit(main())
