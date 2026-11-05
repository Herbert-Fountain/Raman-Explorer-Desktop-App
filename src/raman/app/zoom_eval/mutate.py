"""mutate.py — would these harnesses catch the bug, and can they ever pass? (design section 9.2, Mutation matrix)

:func:`run` takes a table of seeded defects. Each row names a defect, the harness that must turn red on it, and what red must say. The
harness runs first on the clean code, in a child, and must pass, or its row means nothing. It runs again in another child with the defect
applied by :func:`swap` in that process's memory, and never in a source file. A harness is a function in ``checks`` that hands back a
verdict, and it is told nothing of what was seeded.

**KILLED is hard to come by on purpose.** It needs a harness green on the clean case, red with the defect in, saying what the row expects,
and the defect having really been reached. Red with no reach, red for another reason, or a harness that fell over are each named for what
they are, since Task 18's first report said all its mutants were caught when 34 of a reviewer's 60 were not. A defect that survives is a
finding, and stays in the table.

For the guards that protect the science, not every guard. The rows after the plan's ten are what reviews on this branch found some harness
could not see at first, so that they stay seen.

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.mutate --out %TEMP%\\raman_zoom_eval\\task23\\mutate

Exit code is 0 if every row was KILLED, 2 if none failed but one could not run for a missing file, and 1 otherwise. No Qt at import.
"""
from __future__ import annotations

import argparse
import gc
import importlib
import json
import os
import subprocess
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT RUN"
KILLED = "KILLED"
SURVIVED = "SURVIVED"
RED_WHEN_CLEAN = "HARNESS RED ON A CLEAN CASE"
WRONG_REASON = "RED FOR ANOTHER REASON"
NEVER_REACHED = "RED WITH THE DEFECT NEVER REACHED"
CRASHED = "HARNESS FELL OVER"

_TREE = Path(__file__).resolve().parents[4]
_CHECKS = "raman.app.zoom_eval.checks"
_CHILD_TIMEOUT_S = 900
_VERDICT = "verdict.json"
_REACHED: list = []


@dataclass(frozen=True)
class Defect:
    """One row. ``harness`` and ``patch`` are ``module:function``, a bare name meaning ``checks`` and this module. ``expect`` is what the
    harness's ``why`` must hold for red to count. ``args`` go to the harness after its folder."""
    name: str
    harness: str
    patch: str
    expect: str
    args: tuple = ()


def resolve(path, module=__name__):
    """The function ``module:function`` names, in this module if it has no module of its own."""
    where, _, name = path.rpartition(":")
    return getattr(importlib.import_module(where or module), name)


def reached() -> None:
    """A defect calls this where it takes effect, so a harness that never went there says so."""
    _REACHED.append(1)


def swap(owner, name, make) -> None:
    """``owner.name`` becomes what ``make(real)`` returns, in this process only. A name that is gone raises, so a renamed function cannot
    read as a defect nothing caught."""
    setattr(owner, name, make(getattr(owner, name)))


# --- the defects ------------------------------------------------------------------------------------------------------------------

def _the_offset_becomes(change):
    from raman.session import zoom_render as zr

    def make(real):
        def file_window(well, channel, box):
            reached()
            return real(well, {**channel, "offset": change(channel["offset"])}, box)
        return file_window
    swap(zr, "file_window", make)


def drop_the_offset():
    _the_offset_becomes(lambda _offset: [0, 0])


def flip_the_offset():
    _the_offset_becomes(lambda offset: [-offset[0], -offset[1]])


def use_builtin_round():
    from raman.session import zoom_geometry as zg

    def make(_real):
        def js_round(x):
            reached()
            return round(x)
        return js_round
    swap(zg, "js_round", make)


def export_from_the_overview():
    """The export's reader draws from the pass's pyramid, as a drag frame does, and never from the file's own pixels."""
    from raman.app import zoom_export
    from raman.imaging import zoom_sources
    scans = {}

    def make(_real):
        def read(_self, identity, plane, x, y, w, h, *, out_w, out_h, interp="bilinear"):
            reached()
            if identity.path not in scans:
                scans[identity.path] = zoom_sources.scan(identity.path)
            return zoom_sources.pyramid_window(scans[identity.path], plane, x, y, w, h, out_w, out_h)
        return read
    swap(zoom_export._Reads, "__call__", make)


def _after_the_table_is_built(then):
    from raman.app import zoom_figure_sections as sections

    def make(real):
        def __init__(self, *args, **kwargs):
            real(self, *args, **kwargs)
            then(self)
            reached()
        return __init__
    swap(sections.TableSection, "__init__", make)


def disconnect_one_control():
    """Blend, which every Merged panel's pixels hang on."""
    _after_the_table_is_built(lambda table: table._blend.currentIndexChanged.disconnect())


def hide_a_group():
    """The table, which holds every Show and Blend."""
    _after_the_table_is_built(lambda table: table.setVisible(False))


def swap_the_flip_order():
    """The turn and then the flips, both ways, so that picture and rectangle still agree with each other and only with no definition."""
    import numpy as np

    from raman.session import zoom_render as zr

    def make_orient(_real):
        def orient(arr, flip_h, flip_v, rot):
            reached()
            arr = np.rot90(arr, k=-(int(rot) // 90))
            arr = arr[:, ::-1] if flip_h else arr
            return arr[::-1] if flip_v else arr
        return orient

    def make_rect(real):
        def to_file_rect(box, W, H, flip_h, flip_v, rot):
            x, y, w, h = (box["x"], box["y"], box["w"], box["h"]) if isinstance(box, dict) else box
            sw, sh = (H, W) if int(rot) % 180 else (W, H)
            x, y = sw - x - w if flip_h else x, sh - y - h if flip_v else y
            return real((x, y, w, h), W, H, False, False, rot)
        return to_file_rect
    swap(zr, "orient", make_orient)
    swap(zr, "to_file_rect", make_rect)


def raise_in_a_slot():
    from raman.app.zoom_figure_panel import ZoomFigurePanel

    def make(_real):
        def new_figure(_self):
            reached()
            raise RuntimeError("A Seeded Slot Fell Over")
        return new_figure
    swap(ZoomFigurePanel, "new_figure", make)


def write_a_typed_scale_to_state():
    """What the design forbids: the number reaching the app's own state, where a well's save would find it."""
    from raman.core.app_state import AppState
    from raman.session import zoom_model as zm

    def make(real):
        def set_typed_scale(S, well_id, value, *args, **kwargs):
            for held in gc.get_objects():
                if type(held) is AppState:
                    reached()
                    held["zoom_typed_um_per_px"] = value
            return real(S, well_id, value, *args, **kwargs)
        return set_typed_scale
    swap(zm, "set_typed_scale", make)


def let_could_not_align_export():
    from raman.session import zoom_model as zm

    def make(_real):
        def _well_refuses(_cells):
            reached()
            return False
        return _well_refuses
    swap(zm, "_well_refuses", make)


class _Pooled(float):
    """A share that keeps its pixels, so that two of them pool. The app's number is one panel's, and this is the sum over a well's panels
    that it replaced: on P9 A2 that ran from 11% to 40% with only the boxes moved."""

    def __new__(cls, hidden, stained):
        share = super().__new__(cls, hidden / stained if stained else 0.0)
        share.hidden, share.stained = hidden, stained
        return share


def _pool(into, shares):
    for key, share in shares.items():
        old = into.get(key)
        into[key] = share if old is None else _Pooled(old.hidden + share.hidden, old.stained + share.stained)


def pool_the_hidden_share():
    """Pooled on each route a share takes to a person: the panels at once, an export's, and the job behind the Export Check."""
    from raman.app import zoom_export, zoom_figure_jobs
    from raman.session import zoom_contrast as zc
    from raman.session import zoom_model as zm
    from raman.session import zoom_render as zr

    def hidden_shares(S, panels, reader):
        reached()
        shares = {}
        for panel in panels:
            well = zm._find_well(S, panel["well"])
            channels = zm.view_channels(S, well, panel["view"]) if panel["view"] == zm.MERGED else []
            if not channels:
                continue
            layers = zr._layers(S, well, channels, panel, reader)
            rgb = zr._compose(S, layers, None)
            near_gray = (rgb.max(axis=2) - rgb.min(axis=2)) < zr._NEARLY_GRAY
            for layer in layers:
                if layer.channel["role"] == zc.ROLE_STAIN and not zr._reads_gray_anyway(layer.color):
                    stained = zc.map_raw(layer.raw, layer.lo, layer.hi, layer.gamma, layer.invert) * layer.coverage >= zr._STAINED_V
                    _pool(shares, {(panel["well"], zm._kind_of(layer.channel)): _Pooled(int((stained & near_gray).sum()), int(stained.sum()))})
        return shares

    def add_pooled(hidden, shares):
        _pool(hidden, shares)

    def hidden_steps(_job, S, panels, _memory):
        shares = {}
        for panel in panels:
            _pool(shares, hidden_shares(S, [panel], _job.read_window))
            yield
        yield shares

    swap(zr, "hidden_shares", lambda _real: hidden_shares)
    swap(zoom_export, "hidden_shares", lambda _real: hidden_shares)
    swap(zoom_export, "_add_largest", lambda _real: add_pooled)
    swap(zoom_figure_jobs, "hidden_steps", lambda _real: hidden_steps)


def flip_a_nudges_sign():
    from raman.imaging import zoom_windows as zw

    def make(real):
        def frame_step(sx, sy, flip_h, flip_v, rot):
            reached()
            fx, fy = real(sx, sy, flip_h, flip_v, rot)
            return -fx, -fy
        return frame_step
    swap(zw, "frame_step", make)


def draw_a_bar_with_no_source():
    """A white mark with no pixel size behind it, under a role no drawing list is searched for."""
    from raman.session import zoom_geometry as zg

    def make(real):
        def _scale_bar_ops(style, p, H):
            ops = real(style, p, H)
            if ops or not p["show_bar"]:
                return ops
            reached()
            img = p["img"]
            return [{"k": "fill", "role": "from_nowhere", "row": p["row"], "panel": p["column"], "x": img["x"] + 5, "y": img["y"] + 5,
                     "w": 40, "h": 3, "color": "#ffffff"}]
        return _scale_bar_ops
    swap(zg, "_scale_bar_ops", make)


def double_the_bar():
    """A bar drawn at twice the length its number says, grown leftwards so that it stays whole on its panel. The record reads the same op, so
    it agrees with the pixels, and only a length worked out from the number can tell."""
    from raman.session import zoom_geometry as zg

    def make(real):
        def _scale_bar_ops(style, p, H):
            ops = real(style, p, H)
            for op in ops:
                if op.get("role") == "scalebar":
                    reached()
                    op["x"] -= op["w"]
                    op["w"] *= 2
            return ops
        return _scale_bar_ops
    swap(zg, "_scale_bar_ops", make)


def write_no_recovery_copy():
    """A step that leaves no copy behind, so Close Without Saving loses the work the Recover Figure line exists to bring back."""
    from raman.session import zoom_project as zp

    def make(_real):
        def write_recovery(_S):
            reached()
            return ""
        return write_recovery
    swap(zp, "write_recovery", make)


def do_not_ask_about_a_move():
    from raman.app.zoom_figure_files import FigureFiles

    def make(_real):
        def unsaved_at_the_close(self):
            reached()
            self.commit_typing()
            return self._panel.is_unsaved()
        return unsaved_at_the_close
    swap(FigureFiles, "unsaved_at_the_close", make)


def leave_a_typed_number_out():
    from raman.app.zoom_figure_files import FigureFiles

    def make(_real):
        def commit_typing(_self):
            reached()
        return commit_typing
    swap(FigureFiles, "commit_typing", make)


#: The plan's ten, and then what reviews on this branch found some harness could not see at first.
TABLE = (
    Defect("Drop The Offset", f"{_CHECKS}:truth_check", "drop_the_offset", "Rectangle"),
    Defect("Flip The Offset's Sign", f"{_CHECKS}:truth_check", "flip_the_offset", "Rectangle"),
    Defect("Use round()", f"{_CHECKS}:golden_check", "use_builtin_round", "js_round"),
    Defect("Export From The Overview", f"{_CHECKS}:export_reference_check", "export_from_the_overview", "Differs From The Reference"),
    Defect("Disconnect One Control", f"{_CHECKS}:census_check", "disconnect_one_control", "Did Nothing", ("cmb_blend",)),
    Defect("Swap The Flip Order", f"{_CHECKS}:truth_check", "swap_the_flip_order", "Orientation"),
    Defect("Hide A Group", f"{_CHECKS}:placement_check", "hide_a_group", "hidden by the app"),
    Defect("Raise In A Slot", f"{_CHECKS}:census_check", "raise_in_a_slot", "Slot Raised", ("btn_new",)),
    Defect("Write A Typed Scale To State", f"{_CHECKS}:flow_check", "write_a_typed_scale_to_state", "A Typed Pixel Size Stays In The Figure"),
    Defect("Let Could Not Align Export", f"{_CHECKS}:refusal_check", "let_could_not_align_export", "A File Landed"),
    Defect("Pool The Hidden Share", f"{_CHECKS}:hidden_share_check", "pool_the_hidden_share", "Not The Largest Panel's"),
    Defect("Flip A Nudge's Sign In Check By Eye", f"{_CHECKS}:check_by_eye_check", "flip_a_nudges_sign", "On The Screen"),
    Defect("Draw A Scale Bar With No Source", f"{_CHECKS}:scale_audit_check", "draw_a_bar_with_no_source", "A Bar With No Source"),
    Defect("Draw A Scale Bar Twice Its Length", f"{_CHECKS}:scale_audit_check", "double_the_bar", "Where Its Number Says"),
    Defect("Do Not Ask About A Stain Moved And Not Done", f"{_CHECKS}:close_check", "do_not_ask_about_a_move", "one question",
           ("check_moved_dont_save",)),
    Defect("Leave A Number Being Typed Out Of A Save", f"{_CHECKS}:close_check", "leave_a_typed_number_out", "the floppy landed the number",
           ("typed_then_floppy",)),
    Defect("Write No Recovery Copy", f"{_CHECKS}:close_check", "write_no_recovery_copy", "offered next launch", ("answered_dont_save",)),
    Defect("Flip The Sheets' file_window", f"{_CHECKS}:sheets_check", "flip_the_offset", "file pixels differ", ("P5_B1",)),
)


# --- one child ----------------------------------------------------------------------------------------------------------------------

def _child_main(args) -> int:
    """The environment guard first of all, the defect if there is one, then the harness. The verdict goes in a file and the process goes
    by ``gui_env.end_now``, since what a harness left up has nothing left to say and may not survive the way out."""
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    said = {"status": CRASHED, "why": "", "numbers": {}, "pictures": [], "reached": False}
    try:
        from raman.app import gui_env
        gui_env.isolate(run_dir=os.path.join(out, "run"))
        os.environ.setdefault("QT_API", "pyside6")
        if args.patch:
            resolve(args.patch)()
        said.update(resolve(args.harness)(out, *args.harness_args))
    except BaseException:                  # Kept broad: whatever ends a harness is told apart from the harness saying red.
        said.update(status=CRASHED, why=traceback.format_exc())
    said["reached"] = bool(_REACHED)
    with open(os.path.join(out, _VERDICT), "w", encoding="utf-8") as fh:
        json.dump(said, fh, indent=1, default=str)
    sys.stdout.flush()
    sys.stderr.flush()
    from raman.app import gui_env
    gui_env.end_now(0)
    return 0


def run_child(harness, args, out, *, patch=None, timeout_s=_CHILD_TIMEOUT_S) -> dict:
    """``harness(out, *args)`` in a process of its own, after ``patch``. Its verdict, with ``seconds`` and ``code``. One that did not end says so as
    :data:`CRASHED`. **One that died with no word at all has said nothing of the harness or the defect,** as the real app's boot did once in about 100 (an access
    violation in ``_prewarm_analysis_imports``, far from anything a row asks), so it is tried once more, in a folder of its own, and ``died_first`` says so. The crash
    stays on disk, where the runner's line finds it. A second death is :data:`CRASHED`."""
    said = _one_child(harness, args, out, patch, timeout_s)
    if not said.get("left_no_verdict"):
        return said
    again = _one_child(harness, args, f"{out}_again", patch, timeout_s)
    return {**again, "died_first": said["why"], "numbers": {**again.get("numbers", {}), "a_process_died_first": said["why"]}}


def _one_child(harness, args, out, patch, timeout_s) -> dict:
    os.makedirs(out, exist_ok=True)
    command = [sys.executable, "-B", "-m", "raman.app.zoom_eval.mutate", "--child", "--harness", harness, "--out", out]
    command += ["--patch", patch] if patch else []
    command += ["--", *args] if args else []
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (str(_TREE / "src"), os.environ.get("PYTHONPATH")))),
           "PYTHONFAULTHANDLER": "1"}
    started = time.perf_counter()
    with open(os.path.join(out, "child.log"), "w", encoding="utf-8", errors="replace") as log:
        try:
            code = subprocess.run(command, cwd=_TREE, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout_s).returncode
        except subprocess.TimeoutExpired:
            return {"status": CRASHED, "why": f"It Did Not End In {timeout_s} s", "numbers": {}, "pictures": [], "reached": False,
                    "seconds": round(time.perf_counter() - started, 1), "code": None}
    seconds = round(time.perf_counter() - started, 1)
    verdict = os.path.join(out, _VERDICT)
    if not os.path.isfile(verdict):
        return {"status": CRASHED, "why": f"It Ended With Code {code} And Left No Verdict", "numbers": {}, "pictures": [], "reached": False,
                "seconds": seconds, "code": code, "left_no_verdict": True}
    with open(verdict, encoding="utf-8") as fh:
        said = {**json.load(fh), "seconds": seconds, "code": code}
    if code:                               # A verdict is on disk, and it stands. The way out still gets said.
        said["numbers"] = {**said.get("numbers", {}), "process_ended_with": code}
    return said


def _why(said) -> str:
    why = said.get("why", "")
    return "; ".join(map(str, why)) if isinstance(why, (list, tuple)) else str(why)


def _result(defect, clean, seeded) -> tuple:
    """What a row comes to, and what to say of it."""
    if clean["status"] == NOT_RUN:
        return NOT_RUN, _why(clean)
    if clean["status"] != PASS:
        return (RED_WHEN_CLEAN if clean["status"] == FAIL else CRASHED), _why(clean)
    if seeded is None:
        return CRASHED, "It Never Ran"
    if seeded["status"] == NOT_RUN:
        return NOT_RUN, _why(seeded)
    if seeded["status"] == PASS:
        return SURVIVED, _why(seeded) or ("The Harness Stayed Green" if seeded["reached"] else "The Harness Stayed Green And Never Reached It")
    if seeded["status"] != FAIL:
        return CRASHED, _why(seeded)
    if not seeded["reached"]:
        return NEVER_REACHED, _why(seeded)
    return (KILLED if defect.expect in _why(seeded) else WRONG_REASON), _why(seeded)


def run(table, out_dir=None, *, timeout_s=_CHILD_TIMEOUT_S) -> list:
    """Each row of ``table``: ``{name, harness, args, clean, clean_s, result, why, reached, seconds, died_first}``, with ``result`` one of :data:`KILLED`,
    :data:`SURVIVED`, :data:`RED_WHEN_CLEAN`, :data:`WRONG_REASON`, :data:`NEVER_REACHED`, :data:`CRASHED` and :data:`NOT_RUN`. A harness with
    the same arguments has one clean run. Nothing is written but under ``out_dir``, a new folder under the run folders by default."""
    out = Path(out_dir or Path(os.environ.get("TEMP", "."), "raman_zoom_eval", time.strftime("mutate_%Y%m%d_%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)
    cleans, rows = {}, []
    for i, defect in enumerate(table):
        key = (defect.harness, defect.args)
        if key not in cleans:
            cleans[key] = run_child(defect.harness, defect.args, str(out / f"clean_{len(cleans):02d}"), timeout_s=timeout_s)
        clean = cleans[key]
        seeded = None
        if clean["status"] == PASS:
            seeded = run_child(defect.harness, defect.args, str(out / f"defect_{i:02d}"), patch=defect.patch, timeout_s=timeout_s)
        result, why = _result(defect, clean, seeded)
        rows.append({"name": defect.name, "harness": defect.harness.rpartition(":")[2], "args": list(defect.args), "clean": clean["status"],
                     "clean_s": clean.get("seconds"), "result": result, "why": why, "reached": bool(seeded and seeded["reached"]),
                     "seconds": seeded["seconds"] if seeded else None,
                     "died_first": clean.get("died_first") or (seeded or {}).get("died_first") or ""})
        print(json.dumps({key: rows[-1][key] for key in ("name", "harness", "clean", "result", "reached", "seconds")}), flush=True)
    return rows


def write_table(rows, out_dir) -> str:
    """``mutations.md`` to read and ``mutations.json`` to read back. Returns the first's path."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "mutations.json").write_text(json.dumps(rows, indent=1), encoding="ascii")
    lines = ["# Seeded Defects", "", "Applied in a child's memory, and never to a source file. Numbers from a hidden window stop at the raster.", "",
             "| Defect | Harness | On A Clean Case | With The Defect | Reached | What It Said | Seconds | A Process Died First |", "|---|---|---|---|---|---|---|---|"]
    for row in rows:
        said = row["why"].replace("|", "/").replace("\n", " ")[:300]
        lines.append(f"| {row['name']} | {row['harness']} {' '.join(row['args'])} | {row['clean']} | {row['result']} | {row['reached']} | {said} | {row['seconds']} | {row['died_first']} |")
    path = out / "mutations.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def exit_code(rows) -> int:
    results = [row["result"] for row in rows]
    return 1 if not results or any(r not in (KILLED, NOT_RUN) for r in results) else 2 if NOT_RUN in results else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True)
    parser.add_argument("--child", action="store_true", help="one harness, in this process")
    parser.add_argument("--harness")
    parser.add_argument("--patch")
    parser.add_argument("--only", action="append", help="only the rows with these names")
    parser.add_argument("harness_args", nargs="*")
    args = parser.parse_args(argv)
    if args.child:
        return _child_main(args)
    table = [defect for defect in TABLE if not args.only or defect.name in args.only]
    rows = run(table, args.out)
    print(write_table(rows, args.out), flush=True)
    return exit_code(rows)


if __name__ == "__main__":
    # The module by its own name, or a defect's ``reached`` would count in a second copy of it.
    from raman.app.zoom_eval import mutate
    sys.exit(mutate.main())
