"""The app's own close, with the Zoom Figure in it: every answer, every job, and the exit code a real exit gives.

Each case is one process, hidden, through ``main()``'s route, with a figure of the real P5 B1 pair open and read. A capture boot
stops at the seam and returns, so ``on_ready`` here runs what ``main()`` runs after that seam: ``showMaximized``, on a window
flagged ``WA_DontShowOnScreen``, the real ``napari.run``, ``_quiesce_background_work``, ``write_session_end``. It checks
``main()``'s own source for those lines first, and a change there stops the run. The process then ends as the app's does, by
falling off the end of Python with nothing forced, so the parent reads the exit code Herb's ``run_checkpoint.cmd`` would. The X
is a WM_CLOSE posted to the real window, which is what the title bar sends. The script steps from QTimer, back in the real event
loop between steps, and the answers go through the real ``dialogs`` functions with only the box's ``exec`` patched.

What this cannot try: a window on the screen, Herb's hand, a real file picker or a real Windows session ending. The numbers stop
at the raster. Files on E: are opened read-only. Run from the worktree root under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s22_real_close.py --out %TEMP%\\raman_zoom_eval\\task22\\close --clean-runs 10
"""
import argparse
import inspect
import json
import os
import subprocess
import sys
import time
import traceback

DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_Positive_Control.tif"
STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B1_Actin_PC_Hoechst.tif"
B2_DIC_PATH = r"E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_DIC.tif"
B2_STAIN_PATH = r"E:\11_2_26 Date\P5_10_27_26_B2_P21_PC_Hoechst.tif"
_TREE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
_CASE_TIMEOUT_S = 420
_READ_TIMEOUT_S = 240
_THE_TAIL = ("napari.run()", "_quiesce_background_work()", "_write_session_end()")
_HANG_S = 45                  # An exit that takes longer than the 20 s await_live_tasks allows, and then some, is a hang.
_MOVED_TO = [49, 43]          # Where a hand takes the stain in Check By Eye: 20 px each way from the 29, 23 the aligner measured.
_TYPED = "0.59"               # A number typed for a run to exercise a field, and no measurement.


# --- the child: one case, in one process -------------------------------------------------------------------------------------

class _Run:
    """What a case needs, and one JSON line per thing it saw, flushed, so a crash at exit leaves everything before it."""

    def __init__(self, out):
        self.out = out
        self.objs = None
        self.window = None
        self.hwnd = None
        self.panel = None
        self.answers = []
        self.boxes = []
        self._log = open(os.path.join(out, "facts.jsonl"), "a", encoding="ascii")
        self.t0 = time.perf_counter()

    def note(self, kind, **facts):
        self._log.write(json.dumps({"kind": kind, "t": round(time.perf_counter() - self.t0, 2), **facts}, default=str) + "\n")
        self._log.flush()

    def project(self):
        return os.path.join(self.out, "figure.zoomfigure.json")

    def state(self):
        return json.loads(self.panel.state_json())


def _answer_every_box(run):
    """Every ``QMessageBox`` answered from ``run.answers`` and written down, through the real ``dialogs`` functions."""
    from qtpy.QtWidgets import QMessageBox
    from raman.app import gui_flows

    def _exec(box, *_a, **_k):
        buttons = box.standardButtons()
        said = {"text": box.informativeText() or box.text(), "buttons": sorted(b.text().replace("&", "") for b in box.buttons()),
                "has_parent": box.parentWidget() is not None}
        run.boxes.append(said)
        run.note("box", **said)
        if buttons & QMessageBox.StandardButton.Discard:
            return {"save": QMessageBox.StandardButton.Save, "discard": QMessageBox.StandardButton.Discard,
                    "cancel": QMessageBox.StandardButton.Cancel}[run.answers.pop(0)]
        return QMessageBox.StandardButton.Yes if buttons & QMessageBox.StandardButton.Yes else QMessageBox.StandardButton.Ok

    gui_flows._patch_class_attrs(QMessageBox, ("exec", "exec_"), _exec)


def _until(check, timeout_s=_READ_TIMEOUT_S):
    started = time.perf_counter()
    while not check():
        if time.perf_counter() - started > timeout_s:
            raise TimeoutError(f"waited {timeout_s} s for {check}")
        yield 50


def _open_the_tab(run):
    from raman.app import gui_flows
    from raman.app.zoom_figure_panel import ZoomFigurePanel
    current = gui_flows.menu_switch(run.objs, "Zoom Figure")
    run.panel = run.window.centralWidget()
    if current != "Zoom Figure" or not isinstance(run.panel, ZoomFigurePanel):
        raise RuntimeError(f"the tab did not open: {current}, {type(run.panel).__name__}")


def _add(run, paths):
    from raman.app import gui_flows
    with gui_flows.FileDialogAnswer().open_many(paths):
        gui_flows.press(run.panel, "Add Files")


def _read_the_figure(run):
    """The tab, and P5 B1 through Add Files, read and aligned."""
    _open_the_tab(run)
    _add(run, [DIC_PATH, STAIN_PATH])
    yield from _until(run.panel.when_idle)
    S = run.state()
    hoechst = next(c for c in S["wells"][0]["channels"] if c["name"] == "Hoechst")
    if hoechst["offset"] != [29, 23]:
        raise RuntimeError(f"the figure did not read as it should: {hoechst['offset']}")
    run.note("figure_read", wells=len(S["wells"]), offset=hoechst["offset"], unsaved=run.panel.is_unsaved())


def _the_floppy(run):
    return run.window.menuBar()._save_button


def _save_by_the_floppy(run):
    from raman.app import gui_flows
    with gui_flows.FileDialogAnswer(save_paths=[run.project()]):
        _the_floppy(run).click()
    run.note("floppy_pressed", unsaved=run.panel.is_unsaved(), landed=os.path.isfile(run.project()))


def _press_the_x(run):
    from raman.app import gui_flows
    run.note("x_pressed", unsaved=run.panel.is_unsaved() if run.panel is not None else None)
    if not gui_flows.press_close(run.hwnd, "x"):
        raise RuntimeError("the X could not be posted")


def _still_open(run):
    from raman.app import gui_flows
    return not gui_flows.window_is_closed(run.window)


def _a_modified_well(run):
    """An experiment, a well filed by the real floppy on a tab where the floppy is the well's, then one savable edit."""
    from raman.app import gui_flows
    from raman.session import image_layout as _il
    work = os.path.join(run.out, "well")
    os.makedirs(work, exist_ok=True)
    ctrl, root = gui_flows.fresh_experiment(run.objs, work, "Plate")
    tw = run.objs["targeting_window"]
    with gui_flows.MessageBoxDriver(answer_yes=True):
        ctrl.on_open_well("B3")
    gui_flows.menu_switch(run.objs, "Targeting Setup")
    tiff = gui_flows.make_cropped_well(os.path.join(work, "B3 cropped well 10x.tif"))
    gui_flows.add_the_tiff(tw, root, tiff, _il.ONE_WELL)
    with gui_flows.DialogRecorder(), gui_flows.MessageBoxDriver(answer_yes=True):
        gui_flows.press_the_floppy(run.objs)
        saved = gui_flows.wait_saved(tw)
    zip_path = os.path.join(work, "Plate.rexp", "wells", "B3.zip")
    if not (saved and os.path.isfile(zip_path)):
        raise RuntimeError("the well's first save did not land")
    tw._state["blank_px"] = [[3.0, 3.0]]
    run.note("well_modified", dirty=bool(tw._state.get("_dirty")), bundle=_stat(zip_path))
    return zip_path


def _stat(path):
    return [os.path.getsize(path), os.stat(path).st_mtime_ns] if os.path.isfile(path) else None


def _case_nothing_to_save(run):
    yield from _read_the_figure(run)
    _save_by_the_floppy(run)
    if run.panel.is_unsaved():
        raise RuntimeError("the floppy on the tab did not save the figure")
    yield 300
    _press_the_x(run)


def _case_answered_save(run):
    from raman.app import gui_flows
    yield from _read_the_figure(run)
    run.answers = ["save"]
    _keep = gui_flows.FileDialogAnswer(save_paths=[run.project()])
    _keep.__enter__()                         # left on: Save As asks for the name from inside the close
    _press_the_x(run)


def _case_answered_dont_save(run):
    yield from _read_the_figure(run)
    run.answers = ["discard"]
    _press_the_x(run)


def _case_answered_cancel(run):
    yield from _read_the_figure(run)
    S = run.panel.state_json()
    run.answers = ["cancel"]
    _press_the_x(run)
    yield from _until(lambda: run.boxes, 30)
    yield 1500
    run.note("after_cancel", still_open=_still_open(run), unsaved=run.panel.is_unsaved(), same_figure=run.panel.state_json() == S)
    run.answers = ["discard"]
    _press_the_x(run)


def _case_well_too_cancel_first(run):
    from raman.app import gui_flows
    zip_path = _a_modified_well(run)
    yield from _read_the_figure(run)
    run.answers = ["cancel"]
    _press_the_x(run)
    yield from _until(lambda: run.boxes, 30)
    yield 1500
    run.note("after_cancel", still_open=_still_open(run), questions=len(run.boxes), figure_unsaved=run.panel.is_unsaved(),
             well_dirty=bool(run.objs["targeting_window"]._state.get("_dirty")), bundle=_stat(zip_path))
    gui_flows.menu_switch(run.objs, "Experiment")
    run.answers = ["discard", "discard"]
    _press_the_x(run)


def _case_well_too_cancel_second(run):
    from raman.app import gui_flows
    zip_path = _a_modified_well(run)
    yield from _read_the_figure(run)
    run.answers = ["save", "cancel"]
    keep = gui_flows.FileDialogAnswer(save_paths=[run.project()])
    keep.__enter__()
    _press_the_x(run)
    yield from _until(lambda: len(run.boxes) >= 2, 30)
    yield 1500
    run.note("after_cancel", still_open=_still_open(run), questions=len(run.boxes), figure_unsaved=run.panel.is_unsaved(),
             project=_stat(run.project()), well_dirty=bool(run.objs["targeting_window"]._state.get("_dirty")),
             bundle=_stat(zip_path))
    run.answers = ["save"]               # asked on the tab: the well's Save is the bus's floppy, and never the figure's
    _press_the_x(run)


def _case_export_running(run):
    from raman.app import gui_flows
    from raman.app.zoom_eval import audit
    yield from _read_the_figure(run)
    target = os.path.join(run.out, "export", "figure.tif")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    keep = gui_flows.FileDialogAnswer(save_paths=[target])
    keep.__enter__()
    gui_flows.press(run.panel, "Export TIFF")
    yield from _until(lambda: run.panel.jobs.engine.status().exporting, 30)
    run.answers = []
    _press_the_x(run)
    yield from _until(lambda: run.boxes, 30)
    run.note("while_refused", still_open=_still_open(run), exporting=run.panel.jobs.engine.status().exporting,
             folder=sorted(os.listdir(os.path.dirname(target))), target_there=os.path.isfile(target))
    yield from _until(lambda: not run.panel.jobs.engine.status().exporting)
    facts = audit.check_file(target)
    run.note("export_landed", folder=sorted(os.listdir(os.path.dirname(target))), compression=facts.get("compression"),
             shape=facts.get("shape"), unsaved=run.panel.is_unsaved())
    run.answers = ["discard"]
    _press_the_x(run)


def _case_export_cut_off(run):
    """Past what any hand can do, since the X is refused: a close from code with the export running, which the exit has to
    stop, with nothing left behind and no hang."""
    from raman.app import gui_flows
    yield from _read_the_figure(run)
    target = os.path.join(run.out, "export", "figure.tif")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    keep = gui_flows.FileDialogAnswer(save_paths=[target])
    keep.__enter__()
    gui_flows.press(run.panel, "Export TIFF")
    yield from _until(lambda: run.panel.jobs.engine.status().exporting, 30)
    yield 300
    run.note("code_close", exporting=run.panel.jobs.engine.status().exporting)
    run.window.close()


def _case_reading_running(run):
    _open_the_tab(run)
    _add(run, [DIC_PATH, STAIN_PATH])
    yield from _until(lambda: run.panel.jobs.engine.status().reading is not None, 30)
    yield 300
    status = run.panel.jobs.engine.status()
    run.note("reading_at_the_x", reading=str(status.reading), idle=status.idle)
    _press_the_x(run)


def _case_reading_with_an_unsaved_figure(run):
    yield from _read_the_figure(run)
    _add(run, [B2_DIC_PATH, B2_STAIN_PATH])
    yield from _until(lambda: run.panel.jobs.engine.status().reading is not None, 30)
    yield 300
    status = run.panel.jobs.engine.status()
    run.note("reading_at_the_x", reading=str(status.reading), idle=status.idle)
    run.answers = ["discard"]
    _press_the_x(run)


def _case_aligning_running(run):
    """Later in the read than ``reading_running``: the aligner cannot be cancelled, so the window goes and the process waits for it."""
    _open_the_tab(run)
    _add(run, [DIC_PATH, STAIN_PATH])
    yield from _until(lambda: getattr(run.panel.jobs.engine.status().reading, "doing", None) == "Aligning", 120)
    run.note("reading_at_the_x", reading=str(run.panel.jobs.engine.status().reading))
    _press_the_x(run)


def _moved_in_check_by_eye(run):
    """A figure saved by the floppy, then Check By Eye open and the stain moved by hand, with no Done."""
    yield from _read_the_figure(run)
    _save_by_the_floppy(run)
    stain = next(c for c in run.state()["wells"][0]["channels"] if c["name"] == "Hoechst")
    run.panel.check.open(stain["id"])
    yield 500
    run.panel.check.return_to((stain["id"], _MOVED_TO))
    yield 300
    run.note("check_moved", opened=run.panel.check.opened(), unsaved=run.panel.is_unsaved())


def _case_check_moved_cancel_then_save(run):
    yield from _moved_in_check_by_eye(run)
    run.answers = ["cancel"]
    _press_the_x(run)
    yield from _until(lambda: run.boxes, 30)
    yield 1500
    run.note("after_cancel", still_open=_still_open(run), opened=run.panel.check.opened(), in_project=_stain_in(run.project()))
    run.answers = ["save"]
    _press_the_x(run)


def _case_check_moved_dont_save(run):
    yield from _moved_in_check_by_eye(run)
    run.answers = ["discard"]
    _press_the_x(run)


def _case_check_moved_then_floppy(run):
    yield from _moved_in_check_by_eye(run)
    _the_floppy(run).click()
    run.note("after_floppy", opened=run.panel.check.opened(), unsaved=run.panel.is_unsaved(), in_project=_stain_in(run.project()))
    yield 300
    _press_the_x(run)


def _typed_with_no_return(run):
    """As typing leaves a field: the floppy and Ctrl+S move no focus, and neither does the X."""
    from qtpy.QtWidgets import QLineEdit
    run.panel.folds["Scale Bar"].set_open(True)
    run.panel.findChild(QLineEdit, "field_pixel_size").setText(_TYPED)


def _case_typed_then_floppy(run):
    yield from _read_the_figure(run)
    _save_by_the_floppy(run)
    _typed_with_no_return(run)
    _the_floppy(run).click()
    run.note("after_floppy", unsaved=run.panel.is_unsaved(), um_per_px=_um_per_px_in(run.project()))
    yield 300
    _press_the_x(run)


def _case_typed_then_x(run):
    yield from _read_the_figure(run)
    _save_by_the_floppy(run)
    _typed_with_no_return(run)
    run.answers = ["save"]
    _press_the_x(run)


def _case_new_then_another_saved(run):
    """Unsaved work, New with no question, another figure read and saved, then the X. A run that ends so has nothing to offer: what
    New dropped is on disk only, which is what the design's line, ``ZOOM_FIGURE.md`` and the notebook say."""
    from raman.app import gui_flows
    yield from _read_the_figure(run)
    run.panel.select_box(1)
    gui_flows._zoom_edit(run.panel)
    run.note("first_figure", unsaved=run.panel.is_unsaved())
    gui_flows.press(run.panel, "New")
    yield 200
    _add(run, [B2_DIC_PATH, B2_STAIN_PATH])
    yield from _until(run.panel.when_idle)
    _save_by_the_floppy(run)
    run.note("second_figure", unsaved=run.panel.is_unsaved(), wells=[w["label"] for w in run.state()["wells"]])
    yield 300
    _press_the_x(run)


_CASES = {"nothing_to_save": _case_nothing_to_save, "answered_save": _case_answered_save,
          "answered_dont_save": _case_answered_dont_save, "answered_cancel": _case_answered_cancel,
          "well_too_cancel_first": _case_well_too_cancel_first, "well_too_cancel_second": _case_well_too_cancel_second,
          "export_running": _case_export_running, "export_cut_off": _case_export_cut_off,
          "reading_running": _case_reading_running, "reading_with_an_unsaved_figure": _case_reading_with_an_unsaved_figure,
          "aligning_running": _case_aligning_running, "check_moved_cancel_then_save": _case_check_moved_cancel_then_save,
          "check_moved_dont_save": _case_check_moved_dont_save, "check_moved_then_floppy": _case_check_moved_then_floppy,
          "typed_then_floppy": _case_typed_then_floppy, "typed_then_x": _case_typed_then_x,
          "new_then_another_saved": _case_new_then_another_saved}


def _step_through(run, script):
    from qtpy.QtCore import QTimer

    def step():
        try:
            wait_ms = next(script)
        except StopIteration:
            run.note("script_ended")
            return
        except Exception:
            run.note("script_failed", traceback=traceback.format_exc())
            sys.stderr.write(traceback.format_exc())
            sys.stderr.flush()
            os._exit(90)                 # The harness's own failure, told apart by its code from the app's exit.
        QTimer.singleShot(wait_ms, step)
    QTimer.singleShot(0, step)


def _child(case, out):
    os.makedirs(out, exist_ok=True)
    run = _Run(out)
    from raman.app import gui_env
    gui_env.isolate(run_dir=os.path.join(out, "run"))
    os.environ.pop("QT_QPA_PLATFORM", None)
    os.environ.setdefault("QT_API", "pyside6")
    import napari
    real_run = napari.run
    from raman.app import gui_flows, napari_explorer as ne
    source = inspect.getsource(ne.main)
    missing = [line for line in _THE_TAIL if line not in source]
    if missing:
        run.note("script_failed", traceback=f"main() no longer holds {missing}")
        return 91

    def on_ready(objs):
        from qtpy.QtCore import QCoreApplication
        run.objs = objs
        run.window = objs["viewer"].window._qt_window
        run.note("booted")
        QCoreApplication.instance().aboutToQuit.connect(lambda: run.note("about_to_quit", boxes=len(run.boxes)))
        gui_flows.UndrivenModalGuard().__enter__()
        guard = gui_flows.RealDialogGuard()
        guard.__enter__()
        slots = gui_flows.SlotErrorGuard()
        slots.__enter__()
        _answer_every_box(run)
        # What main() runs after the seam, in its order (the source was checked above).
        run.window.showMaximized()
        run.hwnd = int(run.window.winId())
        from raman.app.zoom_eval import rig
        run.note("shown", visible_windows=rig._visible_windows())
        ne._close_splash()
        _step_through(run, _CASES[case](run))
        real_run()
        run.note("loop_ended", dialogs=list(guard.seen), slot_errors=[str(e) for e in slots.errors],
                 unsaved=run.panel.is_unsaved() if run.panel is not None else None)
        ne._quiesce_background_work()
        run.note("quiesced")
        ne._write_session_end()

    ne._CAPTURE_READY = on_ready
    sys.argv = [sys.argv[0], "--config", r"configs\config.yaml"]
    ne.main()
    run.note("main_returned")
    return 0


# --- the parent: each case, its exit code, and what it left behind --------------------------------------------------------------

def _read_facts(out):
    path = os.path.join(out, "facts.jsonl")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="ascii") as fh:
        return [json.loads(line) for line in fh]


def _first(facts, kind):
    return next((f for f in facts if f["kind"] == kind), None)


def _of(facts, kind):
    return [f for f in facts if f["kind"] == kind]


def _offer_in(out):
    from raman.session import zoom_project as zp
    os.environ[zp.RECOVERY_ENV] = os.path.join(out, "run", "recovery")
    return zp.recovery_offer()


def _loads(path):
    from raman.session import zoom_project as zp
    if not os.path.isfile(path):
        return False
    S, _notes = zp.load_project(path)
    return bool(S["wells"])


def _stain_in(project):
    """What a project on disk holds of the stain, read as the app reads it."""
    from raman.session import zoom_project as zp
    S, _notes = zp.load_project(project)
    return next(c for c in S["wells"][0]["channels"] if c["name"] == "Hoechst")


def _um_per_px_in(project):
    from raman.session import zoom_project as zp
    return zp.load_project(project)[0]["wells"][0]["scale"]["um_per_px"]


def _copies_in(out):
    folder = os.path.join(out, "run", "recovery")
    return sorted(name for name in os.listdir(folder) if name.startswith("zoom_recovery_2")) if os.path.isdir(folder) else []


def _judge(case, out, facts, code, exit_s):
    """``{what was checked: did it hold}`` from what the process left, and never from what it believes."""
    project = os.path.join(out, "figure.zoomfigure.json")
    boxes = _of(facts, "box")
    x, loop = _first(facts, "x_pressed"), _first(facts, "loop_ended")
    three = ["Cancel", "Close Without Saving", "Save"]
    checks = {"exit code 0": code == 0, "main returned": bool(_first(facts, "main_returned")),
              "no hang": exit_s is not None and exit_s < _HANG_S,
              "no dialog got past the guards": bool(loop) and not loop["dialogs"],
              "no slot raised": bool(loop) and not loop["slot_errors"],
              "no window on the real screen": bool(_first(facts, "shown")) and not _first(facts, "shown")["visible_windows"]}
    figure_q = [b for b in boxes if "Zoom Figure" in b["text"]]
    well_q = [b for b in boxes if "Well B3" in b["text"]]
    if case == "nothing_to_save":
        checks["nothing asked"] = not boxes
        checks["project landed by the floppy"] = _loads(project)
        checks["not offered next launch"] = _offer_in(out) is None
    elif case == "answered_save":
        checks["one question, three buttons"] = len(figure_q) == 1 and figure_q[0]["buttons"] == three and figure_q[0]["has_parent"]
        checks["project landed and opens"] = _loads(project)
        checks["not offered next launch"] = _offer_in(out) is None
    elif case == "answered_dont_save":
        checks["one question"] = len(figure_q) == 1
        checks["no project"] = not os.path.exists(project)
        checks["offered next launch"] = _offer_in(out) is not None
    elif case == "answered_cancel":
        after = _first(facts, "after_cancel")
        checks["cancel kept the app open with the figure"] = bool(after) and after["still_open"] and after["unsaved"] and after["same_figure"]
        checks["asked again at the second X"] = len(figure_q) == 2
        checks["offered next launch"] = _offer_in(out) is not None
    elif case == "well_too_cancel_first":
        after = _first(facts, "after_cancel")
        checks["cancel at the first kept the app open, one question"] = (bool(after) and after["still_open"] and after["questions"] == 1
                                                                          and after["figure_unsaved"] and after["well_dirty"])
        checks["then two questions, figure first"] = (len(boxes) == 3 and "Zoom Figure" in boxes[1]["text"] and "Well B3" in boxes[2]["text"])
    elif case == "well_too_cancel_second":
        after = _first(facts, "after_cancel")
        well = _first(facts, "well_modified")
        checks["cancel at the second kept the app open, two questions"] = (bool(after) and after["still_open"] and after["questions"] == 2
                                                                            and after["well_dirty"])
        checks["the figure was saved by the first answer"] = bool(after) and not after["figure_unsaved"] and _loads(project)
        checks["the well's save at the third question moved its bundle"] = (bool(after) and bool(well) and len(well_q) == 2
                                                                            and after["bundle"] == well["bundle"]
                                                                            and _stat(os.path.join(out, "well", "Plate.rexp", "wells", "B3.zip")) != well["bundle"])
    elif case == "export_running":
        target = os.path.join(out, "export", "figure.tif")
        refused = _first(facts, "while_refused")
        checks["refused by name"] = any("Exporting the zoom figure" in b["text"] for b in boxes)
        checks["no final file while it ran"] = bool(refused) and not refused["target_there"]
        checks["the file landed whole, as LZW"] = bool(_first(facts, "export_landed")) and _first(facts, "export_landed")["compression"] == "LZW"
        checks["only the file is in the folder"] = sorted(os.listdir(os.path.dirname(target))) == ["figure.tif"]
    elif case == "export_cut_off":
        folder = os.path.join(out, "export")
        checks["nothing left in the folder"] = os.listdir(folder) == []
    elif case == "reading_running":
        checks["nothing asked"] = not boxes
        checks["reading was running at the X"] = bool(_first(facts, "reading_at_the_x")) and _first(facts, "reading_at_the_x")["reading"] != "None"
    elif case == "reading_with_an_unsaved_figure":
        checks["one question"] = len(figure_q) == 1
        checks["reading was running at the X"] = bool(_first(facts, "reading_at_the_x")) and _first(facts, "reading_at_the_x")["reading"] != "None"
    elif case == "aligning_running":
        checks["nothing asked"] = not boxes
        checks["the aligner was running at the X"] = bool(_first(facts, "reading_at_the_x")) and "Aligning" in _first(facts, "reading_at_the_x")["reading"]
    elif case == "check_moved_cancel_then_save":
        moved, after = _first(facts, "check_moved"), _first(facts, "after_cancel")
        checks["the figure read saved, with the move not done"] = bool(moved) and not moved["unsaved"] and moved["opened"][1] == _MOVED_TO
        checks["asked twice, in words that say Save presses Done"] = len(figure_q) == 2 and all("Save Presses Done" in b["text"] for b in figure_q)
        checks["cancel kept the app, the view and the move, with the project as it was"] = (
            bool(after) and after["still_open"] and after["opened"][1] == _MOVED_TO and after["in_project"]["offset"] == [29, 23])
        checks["save landed the move, set by hand"] = _stain_in(project)["offset"] == _MOVED_TO and _stain_in(project)["how"] == "Set By Hand"
        checks["not offered next launch"] = _offer_in(out) is None
    elif case == "check_moved_dont_save":
        checks["one question, in words that say the move drops"] = len(figure_q) == 1 and "Drops The Move" in figure_q[0]["text"]
        checks["the project is as it was"] = _stain_in(project)["offset"] == [29, 23]
    elif case == "check_moved_then_floppy":
        after = _first(facts, "after_floppy")
        checks["the floppy landed the move and shut the view"] = (bool(after) and after["opened"] is None and not after["unsaved"]
                                                                  and after["in_project"]["offset"] == _MOVED_TO)
        checks["nothing asked"] = not boxes
        checks["not offered next launch"] = _offer_in(out) is None
    elif case == "typed_then_floppy":
        after = _first(facts, "after_floppy")
        checks["the floppy landed the number"] = bool(after) and not after["unsaved"] and after["um_per_px"] == float(_TYPED)
        checks["nothing asked"] = not boxes
    elif case == "typed_then_x":
        checks["one question"] = len(figure_q) == 1
        checks["save landed the number"] = _um_per_px_in(project) == float(_TYPED)
    elif case == "new_then_another_saved":
        second = _first(facts, "second_figure")
        checks["the second figure was saved"] = bool(second) and not second["unsaved"] and _loads(project)
        checks["nothing asked"] = not boxes
        checks["not offered next launch, as the line says"] = _offer_in(out) is None
        checks["what New dropped is still on disk"] = len(_copies_in(out)) >= 2
    return {"checks": checks, "x_at": x["t"] if x else None}


def _run_case(case, index, root):
    out = os.path.join(root, f"{case}_{index:02d}")
    os.makedirs(out, exist_ok=True)
    env = {**os.environ, "PYTHONFAULTHANDLER": "1", "PYTHONPATH": os.path.join(_TREE, "src")}
    env.pop("QT_QPA_PLATFORM", None)
    started = time.perf_counter()
    hung = False
    try:
        done = subprocess.run([sys.executable, "-B", os.path.abspath(__file__), "--child", case, "--out", out], cwd=_TREE, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=_CASE_TIMEOUT_S)
        code, said, err = done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired as expired:
        hung, code = True, "HUNG"
        said, err = str(expired.stdout or ""), str(expired.stderr or "")
    whole_s = round(time.perf_counter() - started, 1)
    with open(os.path.join(out, "stdout.txt"), "w", encoding="utf-8") as fh:
        fh.write(said)
    with open(os.path.join(out, "stderr.txt"), "w", encoding="utf-8") as fh:
        fh.write(err)
    facts = _read_facts(out)
    last_x = (_of(facts, "x_pressed") or _of(facts, "code_close") or [None])[-1]
    loop, returned = _first(facts, "loop_ended"), _first(facts, "main_returned")
    exit_s = round(returned["t"] - last_x["t"], 2) if returned and last_x else None
    judged = _judge(case, out, facts, code, exit_s) if not hung else {"checks": {"no hang": False}}
    row = {"case": case, "run": index, "exit_code": code, "whole_s": whole_s, "x_to_main_returned_s": exit_s,
           "x_to_loop_end_s": round(loop["t"] - last_x["t"], 2) if loop and last_x else None,
           "quiesce_s": round(_first(facts, "quiesced")["t"] - loop["t"], 2) if loop and _first(facts, "quiesced") else None,
           "boxes": [b["text"][:90] for b in _of(facts, "box")], "failed": sorted(k for k, ok in judged["checks"].items() if not ok),
           "checks": judged["checks"], "stderr_tail": err[-1500:] if code else ""}
    print(json.dumps({key: row[key] for key in ("case", "run", "exit_code", "x_to_main_returned_s", "quiesce_s", "boxes", "failed")}), flush=True)
    return row


def _parent(args):
    from raman.app import gui_env
    root = os.path.abspath(args.out)
    os.makedirs(root, exist_ok=True)
    if not all(os.path.isfile(p) for p in (DIC_PATH, STAIN_PATH, B2_DIC_PATH, B2_STAIN_PATH)):
        print("NOT RUN: E: is not connected", flush=True)
        return 2
    before = gui_env.snapshot(gui_env.profile_paths())
    names = args.cases or list(_CASES)
    rows = []
    for case in names:
        rows.append(_run_case(case, 0, root))
    for index in range(1, args.clean_runs + 1):
        rows.append(_run_case("nothing_to_save", index, root))
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    clean = [row["exit_code"] for row in rows if row["case"] == "nothing_to_save"]
    summary = {"exit_codes": {f"{row['case']}_{row['run']:02d}": row["exit_code"] for row in rows}, "clean_exit_codes": clean,
               "tripwire_changes": touched, "failed": {f"{row['case']}_{row['run']:02d}": row["failed"] for row in rows if row["failed"]}}
    with open(os.path.join(root, "close.json"), "w", encoding="ascii") as fh:
        json.dump({"rows": rows, **summary}, fh, indent=1)
    print(json.dumps(summary, indent=1), flush=True)
    return 1 if summary["failed"] or touched else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--child", default=None, choices=sorted(_CASES))
    parser.add_argument("--case", dest="cases", action="append", choices=sorted(_CASES))
    parser.add_argument("--clean-runs", type=int, default=0, help="this many more runs of nothing_to_save")
    args = parser.parse_args()
    return _child(args.child, os.path.abspath(args.out)) if args.child else _parent(args)


if __name__ == "__main__":
    sys.exit(main())
