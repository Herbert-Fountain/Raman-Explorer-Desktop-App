"""Task 19 on real files, read-only: the native route against the HTML's own example, and P5 B1 through every format.

``html`` does what Relink will: it opens the example through the real ``load_project``, finds each row's file by name,
checks its size against the project's, writes ``path``, ``size`` and ``mtime_ns`` on the channel's ``file``, runs
``check_files``, and asserts that ``export_refusal`` has nothing to say. Then it exports a PNG and compares it with the
example by panel, since the HTML's text comes from a browser, with the pictures to read in ``--out``. A file that is
missing is NOT RUN, and says so.

``b1`` scans P5 B1, measures its alignment, saves a figure of Merged, DIC and Hoechst, then runs each format in a fresh
child through ``mem.peak_in_child``, first cold and then warm. ``large`` is the same figure past Pillow's 179 Mpx.
``chrome`` puts the SVG in headless Chrome on a fresh profile under ``--out``, for a screenshot to read.

Run from the worktree root with src on PYTHONPATH, under the venv, output outside the repo:

    .venv\\Scripts\\python.exe -B docs\\zoom_figure\\probes\\harness\\s19_export.py html --out %TEMP%\\raman_zoom_eval\\task19\\html
"""
import argparse
import json
import ntpath
import os
import subprocess
import sys
import time

import numpy as np

DATA = r"E:\11_2_26 Date"
EXAMPLES = os.path.join(DATA, "Zoom_Figure_Tool", "examples")
EXAMPLE_PROJECT = os.path.join(EXAMPLES, "P5_wells_A2_B2_C2_example.zoomfigure.json")
EXAMPLE_PNG = os.path.join(EXAMPLES, "P5_wells_A2_B2_C2_example.png")
B1_DIC = os.path.join(DATA, "P5_10_27_26_B1_Actin_Positive_Control.tif")
B1_STAIN = os.path.join(DATA, "P5_10_27_26_B1_Actin_PC_Hoechst.tif")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
JOB = "raman.app.zoom_eval.audit:export_job"
# The value the old project typed, so that a bar and its text are exercised. A value for this run, and no measurement of B1.
TYPED_FOR_THIS_RUN = 0.5895
PAST_THE_BOMB_LIMIT_H = 4000
_WHITE_INK = 250


def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _say(name, facts):
    print(f"{name}: {json.dumps(facts, default=repr)}", flush=True)


def _not_run(path):
    print(f"NOT RUN: {path} is missing", flush=True)
    return 2


# --- html --------------------------------------------------------------------------------------------------------

def _relink_by_name(S, folder) -> dict:
    """What Relink will do. Each row's file by name, its size against the project's, and then ``check_files``."""
    from raman.session import zoom_project
    for well in S["wells"]:
        for c in well["channels"]:
            file = c["file"]
            path = os.path.join(folder, ntpath.basename(file["path"]))
            st = os.stat(path)
            if st.st_size != file["size"]:
                raise RuntimeError(f"{path} is {st.st_size} bytes and the project says {file['size']}")
            file.update(path=path, size=st.st_size, mtime_ns=st.st_mtime_ns)
    return zoom_project.check_files(S)


def _text_boxes(ops) -> list:
    """``(x0, y0, x1, y1)`` generously around each text op: wider than Arial is, so that nothing of a browser's text is
    counted as a panel's pixels."""
    boxes = []
    for op in ops:
        if op["k"] == "text":
            wide = op["size"] * 0.75 * len(op["text"])
            x0 = {"start": op["x"], "middle": op["x"] - wide / 2, "end": op["x"] - wide}[op["anchor"]]
            boxes.append((int(x0) - 6, op["y"] - op["size"], int(x0 + wide) + 6, op["y"] + op["size"] // 3))
    return boxes


def _numbers(difference) -> dict:
    n = max(difference.size, 1)
    return {"pixels": int(difference.size), "over_0_pct": round(float((difference > 0).sum()) * 100 / n, 4),
            "over_1_pct": round(float((difference > 1).sum()) * 100 / n, 4),
            "max": int(difference.max()) if difference.size else 0}


def _ink(pixels, x0, y0, x1, y1):
    """White text in a rectangle, by a threshold above anything a panel holds there."""
    return (pixels[y0:y1, x0:x1, :3] >= _WHITE_INK).all(axis=2)


def _ink_box(ink, x0, y0) -> tuple:
    ys, xs = np.nonzero(ink)
    return (int(x0 + xs.min()), int(y0 + ys.min()), int(x0 + xs.max()) + 1, int(y0 + ys.max()) + 1) if xs.size else None


def html(out) -> int:
    from PIL import Image

    from raman.app.zoom_eval import audit, imgdiff
    from raman.app.zoom_export import export_figure, snapshot
    from raman.session import zoom_geometry as zg
    from raman.session import zoom_model as zm
    from raman.session.zoom_project import load_project

    for path in (EXAMPLE_PROJECT, EXAMPLE_PNG):
        if not os.path.exists(path):
            return _not_run(path)
    _app()
    S, notes = load_project(EXAMPLE_PROJECT)
    _say("opened", {"notes": notes, "refusal": zm.export_refusal(S), "panelH": S["export"]["panelH"],
                    "dpi": S["export"]["dpi"], "interp": S["interp"]})
    try:
        S = _relink_by_name(S, DATA)
    except FileNotFoundError as error:
        return _not_run(error.filename)
    refusal = zm.export_refusal(S)
    if refusal is not None:
        raise RuntimeError(refusal)

    started = time.perf_counter()
    native = export_figure(snapshot(S), os.path.join(out, "native.png"), "png")
    _say("exported", {"seconds": round(time.perf_counter() - started, 1), "size": native.size, "dpi": native.dpi,
                      "legend": native.legend})
    _say("audit native", {k: v for k, v in audit.check_file(native.path).items() if k != "description"})
    _say("audit example", {k: v for k, v in audit.check_file(EXAMPLE_PNG).items() if k != "description"})

    a = imgdiff._load(str(native.path))
    example = imgdiff._load(EXAMPLE_PNG)
    _say("example alpha", {"shape": example.shape, "all_opaque": bool((example[..., 3] == 255).all())})
    whole = imgdiff.compare(a, example, tol=1, out_dir=out)
    _say("whole figure, tol 1", whole)

    b = example[..., :3]
    per_pixel = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    layout = zm.figure_layout(S)
    ops = zg.figure_ops(S, layout)
    in_text = np.zeros(per_pixel.shape, bool)
    for x0, y0, x1, y1 in _text_boxes(ops):
        in_text[max(y0, 0):y1, max(x0, 0):x1] = True
    in_panel = np.zeros(per_pixel.shape, bool)
    rows = []
    for p in layout.panels:
        img = p["img"]
        where = (slice(img["y"], img["y"] + img["h"]), slice(img["x"], img["x"] + img["w"]))
        in_panel[where] = True
        cut, text = per_pixel[where], in_text[where]
        ask = imgdiff.compare(a[where], b[where], tol=1)
        rows.append({"well": p["label"], "panel": p["column"] + 1, "size": [img["w"], img["h"]], "box": p["box"],
                     "away_from_text": _numbers(cut[~text]), "text": _numbers(cut[text]),
                     "rms": round(ask["rms"], 4), "shift": ask["best_shift"]})
        print(f"{p['label']} panel {p['column'] + 1}: away from text {rows[-1]['away_from_text']}, "
              f"text {rows[-1]['text']}, rms {rows[-1]['rms']}, shift {rows[-1]['shift']}", flush=True)
    away = per_pixel[in_panel & ~in_text]
    _say("every panel, away from text", _numbers(away))
    _say("levels of difference, away from text", {str(k): int((away == k).sum()) for k in range(0, 6)})
    _say("outside the panels", _numbers(per_pixel[~in_panel]))
    with open(os.path.join(out, "by_panel.json"), "w", encoding="ascii") as fh:
        json.dump(rows, fh, indent=1)

    # The contract's own measurements of where text lands, and a close look at it, which the shrunk pictures cannot give.
    label_box, bar_box = (60, 60, 200, 140), (4440, 980, 4820, 1110)
    for name, box in (("label_A2", label_box), ("bar_A2", bar_box)):
        x0, y0, x1, y1 = box
        mine, theirs = _ink(a, *box), _ink(b, *box)
        _say(f"ink {name}", {"native": _ink_box(mine, x0, y0), "example": _ink_box(theirs, x0, y0),
                             "overlap_iou": round(float((mine & theirs).sum() / (mine | theirs).sum()), 3)})
        strip = np.vstack([a[y0:y1, x0:x1], np.full((6, x1 - x0, 3), 128, np.uint8), b[y0:y1, x0:x1]])
        Image.fromarray(strip).save(os.path.join(out, f"{name}_native_over_example.png"))
    label = a[label_box[1]:label_box[3], label_box[0]:label_box[2]]
    _say("label color", {"pixels_not_gray": int(((label.max(axis=2) - label.min(axis=2)) > 0).sum())})
    return 0


# --- b1 ----------------------------------------------------------------------------------------------------------

def _b1_figure(out) -> str:
    """P5 B1 as a saved figure of three rows, with the pass, hash and measure the engine would run, once."""
    from raman.imaging import zoom_align, zoom_sources
    from raman.session import zoom_model as zm
    from raman.session.zoom_project import save_project

    project = os.path.join(out, "b1.zoomfigure.json")
    if os.path.exists(project):
        return project
    placed = []
    for path in (B1_DIC, B1_STAIN):
        started = time.perf_counter()
        scan = zoom_sources.scan(path)
        hashed = zoom_sources.identity(path, with_hash=True)
        placed.append(zm.PlacedFile.from_scan(scan, sha256=hashed.sha256))
        _say("pass and hash", {"file": os.path.basename(path), "seconds": round(time.perf_counter() - started, 1),
                               "kind": placed[-1].kind, "plane": placed[-1].plane, "shape": placed[-1].shape})
    dic, stain = placed
    identity = [zoom_sources.FileIdentity(f.path, f.size, f.mtime_ns, f.sha256) for f in placed]
    started = time.perf_counter()
    measured = zoom_align.measure(identity[0], identity[1], stain.plane)
    _say("measured", {"seconds": round(time.perf_counter() - started, 1), "result": repr(measured)})
    S = zm.place_group(zm.new_figure(), zm.PlacedGroup(tuple(placed), {(stain.sha256, dic.sha256): measured}))
    kinds = zm.table_kinds(S)
    order = [zm.MERGED, *[k for k in kinds if k != zm.MERGED]]
    S = zm.set_table(S, show=dict.fromkeys(kinds, True), order=order)
    S = zm.set_typed_scale(S, S["wells"][0]["id"], TYPED_FOR_THIS_RUN)
    save_project(S, project)
    _say("figure", {"views": zm.table_kinds(S), "status": zm.figure_status(S).notes, "refusal": zm.export_refusal(S),
                    "offset": S["wells"][0]["channels"][1]["offset"], "how": S["wells"][0]["channels"][1]["how"]})
    return project


def _run_job(project, path, fmt, dpi, tag) -> dict:
    from raman.app.zoom_eval import mem
    job = mem.peak_in_child(JOB, project, path, fmt, dpi)
    result = job["result"]
    print(f"{tag} {fmt}: export {result['export_s']:.1f} s ({result['read']}), whole child {job['secs']:.1f} s, peak "
          f"{job['peak_mb']:.0f} MB from {job['base_mb']:.0f}, file {result['audit']['bytes'] / (1 << 20):.1f} MB, "
          f"on {result['platform']}, napari imported {result['napari_imported']}", flush=True)
    _say(f"audit {tag} {fmt}", result["audit"])
    return job


def b1(out) -> int:
    from PIL import Image

    from raman.app.zoom_eval import audit, imgdiff, mem
    from raman.app.zoom_export import printed_size
    from raman.session import zoom_geometry as zg
    from raman.session import zoom_model as zm
    from raman.session.zoom_project import load_project

    for path in (B1_DIC, B1_STAIN):
        if not os.path.exists(path):
            return _not_run(path)
    project = _b1_figure(out)
    S, notes = load_project(project)
    _say("reopened the project", {"notes": notes, "refusal": zm.export_refusal(S)})
    _say("printed", printed_size(S, dpi=600))
    paths = {fmt: os.path.join(out, f"P5_B1.{ext}") for fmt, ext in (("tiff", "tif"), ("png", "png"), ("svg", "svg"))}
    jobs = {}
    for path in (B1_DIC, B1_STAIN):
        mem.evict(path)
    jobs["tiff cold"] = _run_job(project, paths["tiff"], "tiff", 600, "first")
    jobs["tiff warm"] = _run_job(project, paths["tiff"], "tiff", 600, "again")
    jobs["png warm"] = _run_job(project, paths["png"], "png", 600, "warm")
    jobs["svg warm"] = _run_job(project, paths["svg"], "svg", 600, "warm")
    with open(os.path.join(out, "jobs.json"), "w", encoding="ascii") as fh:
        json.dump(jobs, fh, indent=1, default=repr)
    print("legend:", jobs["png warm"]["result"]["legend"], flush=True)

    tiff, png = imgdiff._load(paths["tiff"]), imgdiff._load(paths["png"])
    _say("tiff against png", {"same": bool(np.array_equal(tiff, png)), "shape": tiff.shape})
    for fmt, path in paths.items():
        back, reopened = load_project(path)
        _say(f"reopen {fmt}", {"notes": reopened, "refusal": zm.export_refusal(back)})

    layout = zm.figure_layout(S)
    embedded = audit.svg_panels(paths["svg"])
    agree = []
    for p in layout.panels:
        img = p["img"]
        raster = png[img["y"]:img["y"] + img["h"], img["x"]:img["x"] + img["w"]]
        agree.append(round(float((raster == embedded[p["row"], p["column"]]).all(axis=2).mean()) * 100, 2))
    _say("share of each SVG panel's pixels the PNG has too, the rest being what is drawn over it", agree)

    gray_row = next(p for p in layout.panels if p["view"] != zm.MERGED and p["column"] == 0)
    text = next(op for op in zg.figure_ops(S, layout)
                if op["k"] == "text" and op["role"] == "label" and op["row"] == gray_row["row"])
    x0, x1, y0, y1 = text["x"] - 4, text["x"] + text["size"] * 3, text["y"] - text["size"], text["y"] + 8
    label = png[y0:y1, x0:x1]
    _say("a label on a gray panel", {"text": text["text"], "pixels": label.shape[0] * label.shape[1],
                                     "not_gray": int(((label.max(axis=2) - label.min(axis=2)) > 0).sum()),
                                     "gray_levels": int(np.unique(label).size)})
    Image.fromarray(label).resize((label.shape[1] * 4, label.shape[0] * 4), Image.Resampling.NEAREST).save(
        os.path.join(out, "label_up_close.png"))
    Image.fromarray(png).reduce(max(png.shape) // 1500 + 1).save(os.path.join(out, "P5_B1_to_read.png"))
    return 0


def large(out) -> int:
    """The same figure at a height that takes the PNG past Pillow's limit, in memory and in time, and what opens it."""
    from PIL import Image

    from raman.session import zoom_model as zm
    from raman.session.zoom_project import load_project, save_project

    S, _notes = load_project(_b1_figure(out))
    S["export"]["panelH"] = PAST_THE_BOMB_LIMIT_H
    w, h = zm.figure_layout(S).figure
    print(f"{w} x {h} px, {w * h / 1e6:.0f} Mpx, refusal {zm.export_refusal(S)}", flush=True)
    project, path = os.path.join(out, "b1_large.zoomfigure.json"), os.path.join(out, "P5_B1_large.png")
    save_project(S, project)
    _run_job(project, path, "png", 600, "large")
    try:
        Image.open(path)
        print("Pillow opened it", flush=True)
    except Image.DecompressionBombError as error:
        print(f"Pillow refuses it, as expected: {error}", flush=True)
    back, reopened = load_project(path)
    _say("reopen", {"notes": reopened, "refusal": zm.export_refusal(back)})
    os.remove(path)
    return 0


def chrome(out) -> int:
    """No human or browser has looked at an SVG until this has. A fresh profile, so that none of Herb's is touched."""
    from PIL import Image

    from raman.app.zoom_eval import audit, imgdiff

    svg, png = os.path.join(out, "P5_B1.svg"), os.path.join(out, "P5_B1.png")
    for path in (CHROME, svg, png):
        if not os.path.exists(path):
            return _not_run(path)
    facts = audit.check_file(svg)
    wide, high = (round(facts[side] / 25.4 * 96) for side in ("width_mm", "height_mm"))
    profile, shot = os.path.join(out, "chrome_profile"), os.path.join(out, "svg_in_chrome.png")
    done = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={profile}",
                           f"--window-size={wide},{high}", f"--screenshot={shot}", "file:///" + svg.replace("\\", "/")],
                          capture_output=True, text=True, timeout=180)
    print(f"chrome exit {done.returncode}, css size {wide} x {high} px from {facts['width']} by {facts['height']}", flush=True)
    with Image.open(png) as raster:
        Image.MAX_IMAGE_PIXELS = None
        shrunk = np.array(raster.convert("RGB").resize((wide, high), Image.Resampling.BOX))
    shown = np.array(Image.open(shot).convert("RGB"))
    _say("screenshot against the PNG shrunk to the same size",
         imgdiff.compare(shown[:high, :wide], shrunk, tol=8, out_dir=os.path.join(out, "chrome_diff")))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", choices=("html", "b1", "large", "chrome"))
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    from raman.app import gui_env
    gui_env.isolate(run_dir=os.path.join(out, "isolated"))
    return {"html": html, "b1": b1, "large": large, "chrome": chrome}[args.what](out)


if __name__ == "__main__":
    sys.exit(main())
