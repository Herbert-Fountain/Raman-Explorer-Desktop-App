"""checks.py — each harness as one call that hands back a verdict, for the matrix to seed and the runner to run clean.

A check is ``check(out_dir, *args) -> dict``: ``status`` (``PASS``, ``FAIL`` or ``NOT RUN``), ``why`` in words, ``numbers`` and ``pictures``, and
for the scale audit ``not_built``. Each runs in a process of its own (``mutate.run_child``), which has ``gui_env.isolate`` behind it before it
gets here, and it never looks at whether anything was seeded. A file that is not there is NOT RUN. Most hold the app to files made here, whose
right answer is known from the design's definitions, by the numpy references in ``truth`` and ``sheets``: what real files show is in the sheets,
the census and the flow, which this calls or the runner runs. Every number from here comes from a hidden window, so it stops at the raster.

Some helpers come from the test modules that hold the same pictures to the same definitions (``test_zoom_render``, ``test_zoom_geometry``,
``test_truth``, ``test_register``, ``test_zoom_check_view``), so that a harness and a test cannot part on what right means. No Qt at import.
"""
from __future__ import annotations

import glob
import importlib.util
import json
import os
import shutil
import time
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

PASS = "PASS"
FAIL = "FAIL"
NOT_RUN = "NOT RUN"

_TREE = Path(__file__).resolve().parents[4]
_PROBES = _TREE / "docs" / "zoom_figure" / "probes" / "harness"
_READ_TIMEOUT_S = 600
_ALL_16 = [(h, v, r) for h in (False, True) for v in (False, True) for r in (0, 90, 180, 270)]
_FRAME = (310, 470)            # Rows by columns, and not square, so that a swap of the two cannot pass.
_OFFSET = (29, 23)
_RMS_WITHIN = 0.1              # sheets' tolerance, in 8-bit levels.
#: What has to be on the page with a figure open, whatever a fold says: a group gone hides everything in it from the placement audit,
#: which asks only about what is there. The controls are the ones the design pins at the fold.
_ON_THE_PAGE = ("zoom_notes", "zoom_wells", "zoom_table", "zoom_fold_boxes", "zoom_fold_contrast", "zoom_fold_scale_bar", "zoom_fold_style",
                "zoom_fold_export_options", "btn_add_files", "cmb_blend", "btn_export_tiff")
_FOLD_PINNED = ("btn_export_tiff", "cmb_blend")
_HIDDEN_PANEL_H = 120
_SHARE_WITHIN = 0.01           # Of a hidden share. A level either side of the "nearly gray" line can move a few of its pixels.


def said(status, why=(), numbers=None, pictures=(), **more) -> dict:
    """A verdict. ``why`` in words, one string or many."""
    return {"status": status, "why": ([why] if why else []) if isinstance(why, str) else list(why), "numbers": numbers or {}, "pictures": [os.fspath(p) for p in pictures], **more}


def _rig(out, platform="windows", scale=1.5):
    from raman.app.zoom_eval import rig
    return rig.start_app(platform=platform, scale=scale, run_dir=os.path.join(out, "run"))


def _the_aligner_says(ok=True, offset=_OFFSET):
    """Files small enough to make in a moment are too small to measure, and what a check holds is not the aligner, whose numbers the sheets
    hold on real wells."""
    from raman.app import zoom_engine
    from raman.imaging.zoom_align import AlignResult

    def measure(dic, stain, _plane, *, confirmed=False, window=None):
        return AlignResult(ok, list(offset), 27 if ok else 5, 28 if ok else 12, 0.5, False, "" if ok else "5 of 12 agreed", stain.sha256, dic.sha256)
    zoom_engine.zoom_align.measure = measure


def _made(folder) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _small_pair(folder, shape=(240, 320), well="P5_B1"):
    """A noise gray and a noise stain, in the file names Add Files pairs."""
    folder = _made(folder)
    gray, stain = folder / f"{well}_DIC.tif", folder / f"{well}_Hoechst.tif"
    tifffile.imwrite(gray, np.random.default_rng(1).integers(1000, 9000, shape, dtype=np.uint16))
    rgb = np.zeros((*shape, 3), np.uint16)
    rgb[..., 2] = np.random.default_rng(2).integers(1000, 60000, shape)
    tifffile.imwrite(stain, rgb, photometric="rgb")
    return [str(gray), str(stain)]


def _panel_with(files):
    """The real panel, hidden, with ``files`` through real Add Files, read to the end. Says if it settled."""
    from raman.app.zoom_eval import sheets
    panel = sheets._new_panel()
    return panel, sheets._add(panel, files)


def _idle(panel) -> bool:
    from raman.core import qt_wait
    return qt_wait.wait_for(panel.when_idle, timeout_s=_READ_TIMEOUT_S)


# --- self-tests with no real file ---------------------------------------------------------------------------------------------------

def imgdiff_selftest(out) -> dict:
    """A 1 px shift, one changed pixel and a different size all show, and the same picture reads as the same."""
    from raman.app.zoom_eval import imgdiff
    a = np.random.default_rng(3).integers(0, 255, (200, 300, 3), np.uint8)
    shifted, one = imgdiff.compare(a, np.roll(a, 1, axis=1), out_dir=out), a.copy()
    one[50, 60, 1] ^= 1
    changed, same, size = imgdiff.compare(a, one), imgdiff.compare(a, a.copy()), imgdiff.compare(a, a[:-1])
    good = {"a 1 px shift is seen": shifted["rms"] > 1 and abs(shifted["best_shift"][0]) == 1,
            "one pixel is seen": changed["max"] > 0 and changed["bbox"] == (60, 50, 1, 1),
            "the same reads the same": same["max"] == 0 and same["bbox"] is None,
            "another size is seen": not size["same_shape"] and size["max"] > 0}
    return said(PASS if all(good.values()) else FAIL, [what for what, ok in good.items() if not ok], {"shift_rms": round(shifted["rms"], 2)},
                [shifted["side_by_side"], shifted["difference"]])


def register_selftest(_out) -> dict:
    """A seeded 5 px misalignment reads as that, no shift reads aligned, and a wrong well cannot tell, on pairs made as ``test_register`` makes them."""
    from raman.app.zoom_eval import register
    from raman.app.zoom_eval.test_register import _planes, shifted
    planes, other = _planes(1), _planes(2)
    five, none, wrong = register.check(*shifted(planes, 5, 0)), register.check(*planes), register.check(planes[0], other[1])
    good = {"5 px reads misaligned by about 5": five["verdict"].startswith("MISALIGNED") and abs(five["residual"][0] - 5) <= 1 and abs(five["residual"][1]) <= 1,
            "no shift reads aligned": none["verdict"] == "ALIGNED", "a wrong well cannot tell": wrong["verdict"] == "CANNOT TELL"}
    return said(PASS if all(good.values()) else FAIL, [what for what, ok in good.items() if not ok],
                {"seeded_5": five["residual"], "no_shift": none["residual"], "wrong_well": wrong["verdict"]})


def truth_selftest(out) -> dict:
    """A window made by hand through numpy reads back as itself, and one 1 px away does not."""
    from raman.app.zoom_eval import truth
    from raman.app.zoom_eval.test_truth import _hand_picture
    fixture = truth.coord_fixture(_made(Path(out) / "coordinates"), _FRAME, {})
    rect = (40, 25, 96, 64)
    read = truth.decode(_hand_picture(fixture, rect, (64, 96), (True, False, 90)), fixture)
    away = truth.decode(_hand_picture(fixture, (41, 25, 96, 64), (64, 96)), fixture)
    good = {"a known window reads back": max(abs(a - b) for a, b in zip(read["rect"], rect)) <= 0.5 and (read["flip_h"], read["rot"]) == (True, 90),
            "one pixel away reads as away": abs(away["rect"][0] - rect[0]) > 0.5}
    return said(PASS if all(good.values()) else FAIL, [what for what, ok in good.items() if not ok], {"read": read["rect"], "one_away": away["rect"]})


# --- the picture truth check -------------------------------------------------------------------------------------------------------

def truth_check(out) -> dict:
    """Is each panel showing the file rectangle, channel and orientation its state claims, read back from its pixels? All 16 orientations on
    a frame that is not square, with offset (29, 23), Merged at each level, by the export's route and the preview's. The Channels layout is
    Delivery 2's and a crop well Delivery 3's, so neither is here."""
    from raman.app.zoom_eval import truth
    from raman.imaging import zoom_sources
    from raman.session import zoom_model as zm
    from raman.session import zoom_render as zr
    from raman.session.test_zoom_render import _picture_of, figure_on, source_px_per_panel_px, wanted_rect
    fixture = truth.coord_fixture(_made(Path(out) / "coordinates"), _FRAME, {truth.STAIN_X: _OFFSET, truth.STAIN_Y: _OFFSET})
    scans = {c.path: zoom_sources.scan(c.path) for c in fixture.channels.values()}

    def from_the_pyramid(identity, plane, x, y, w, h, *, out_w, out_h, interp):
        return zoom_sources.pyramid_window(scans[identity.path], plane, x, y, w, h, out_w, out_h)

    problems, worst, panels = [], 0.0, 0
    for orientation in _ALL_16:
        S = figure_on(fixture, orientation=orientation, offset=_OFFSET)
        for route, reader in (("Export", zoom_sources.read_window), ("Preview", from_the_pyramid)):
            for p in zm.panels(S):
                panels += 1
                got = truth.decode(zr.panel_rgb(S, p, reader), fixture)
                want = wanted_rect(S, p, _OFFSET)
                if None in got["rect"]:
                    problems.append(f"{route} {orientation} Level {p['level']}: Rectangle Not Read From The Pixels: {got['rect']}")
                    continue
                miss = max(abs(a - b) for a, b in zip(got["rect"], want))
                worst = max(worst, miss)
                if miss > source_px_per_panel_px(p):
                    problems.append(f"{route} {orientation} Level {p['level']}: Rectangle {[round(v, 1) for v in got['rect']]}, Wanted {want}")
                if (got["flip_h"], got["rot"]) != _picture_of(orientation):
                    problems.append(f"{route} {orientation} Level {p['level']}: Orientation Reads {(got['flip_h'], got['rot'])}, Wanted {_picture_of(orientation)}")
                if got["channel"] != (truth.GRAY_X, truth.STAIN_X, truth.STAIN_Y):
                    problems.append(f"{route} {orientation} Level {p['level']}: Channels Read {got['channel']}")
    numbers = {"panels": panels, "worst_miss_file_px": round(worst, 3), "problems": len(problems)}
    (Path(out) / "truth.json").write_text(json.dumps({**numbers, "found": problems}, indent=1), encoding="ascii")
    return said(FAIL if problems else PASS, problems[:12], numbers)


# --- the port differential ---------------------------------------------------------------------------------------------------------

def golden_check(out) -> dict:
    """The core against what the real ``zoomCore()`` returned under Node, case for case."""
    from raman.session.test_zoom_geometry import GOLDEN_FUNCTIONS, _read_goldens, call
    goldens = _read_goldens()
    differing, cases = {}, 0
    for fn in GOLDEN_FUNCTIONS:
        for case in goldens[fn]:
            cases += 1
            if call(fn, case["in"]) != case["out"]:
                differing[fn] = differing.get(fn, 0) + 1
    numbers = {"cases": cases, "differing": sum(differing.values())}
    (Path(out) / "goldens.json").write_text(json.dumps({**numbers, "by_function": differing}, indent=1), encoding="ascii")
    return said(FAIL if differing else PASS, [f"{fn}: {n} Cases Differ From The Real Tool" for fn, n in differing.items()], numbers)


# --- an export against the reference, and a refused well ---------------------------------------------------------------------------

def _noise_figure(folder, shape=(2600, 3200), panel_h=400):
    """A pair big enough that the overview is not the file (a factor of 2), in noise, so that any averaging of the wrong pixels shows."""
    from raman.imaging import zoom_sources
    from raman.imaging.zoom_align import AlignResult
    from raman.session import zoom_model as zm
    files = _small_pair(folder, shape)
    placed = [zm.PlacedFile.from_scan(zoom_sources.scan(path), sha256=zoom_sources.identity(path, with_hash=True).sha256) for path in files]
    dic, stain = placed
    measured = AlignResult(True, [7, -5], 27, 28, 0.5, False, "", stain.sha256, dic.sha256)
    S = zm.place_group(zm.new_figure(), zm.PlacedGroup(tuple(placed), {(stain.sha256, dic.sha256): measured}))
    S["export"]["panelH"] = panel_h
    return S


def export_reference_check(out) -> dict:
    """A panel as the export wrote it, read back from the file, against a reference from tifffile and numpy, with what the file says it is.
    An export's pixels come from disk at their final size, and this is what can tell (design section 7.10)."""
    from raman.app import zoom_export
    from raman.app.zoom_eval import audit, sheets
    _rig(out, "offscreen", 1.0)
    S = _noise_figure(Path(out) / "files")
    planes = {}

    def plane_of(path, plane):
        if (path, plane) not in planes:
            planes[path, plane] = sheets.read_plane(path, plane)
        return planes[path, plane]

    problems, worst, compared, pictures = [], 0.0, 0, []
    for p in sheets._panels_to_compare(S):
        want = sheets.reference_panel(S, p, plane_of)
        if want is None:
            continue
        path = Path(out) / f"panel_{p['row']}_{p['column']}.png"
        zoom_export.export_panels(zoom_export.snapshot(S), path, panels=[(p["row"], p["column"])])
        with Image.open(path) as picture:
            rms, largest = sheets.differ(np.array(picture.convert("RGB")), want)
        compared, worst = compared + 1, max(worst, rms)
        pictures.append(path)
        if rms > _RMS_WITHIN:
            problems.append(f"{p['view']} Level {p['level']}: The Export Differs From The Reference, RMS {rms:.2f}, Largest {largest:.0f}")
    whole = Path(out) / "figure.tif"
    zoom_export.export_figure(zoom_export.snapshot(S), whole, "tiff")
    facts = audit.check_file(whole)
    wanted = {"compression": "LZW", "bits": 8, "samples": 3, "extra_samples": 0, "dpi": 600, "icc": "sRGB", "description_ascii": True}
    problems += [f"The File's {key} Is {facts.get(key)}, Not {value}" for key, value in wanted.items() if facts.get(key) != value]
    if not facts["record_id"]:
        problems.append("The File Holds No Record")
    if not compared:
        problems.append("No Panel Could Be Compared")
    return said(FAIL if problems else PASS, problems, {"panels_compared": compared, "worst_rms": round(worst, 4)}, pictures[:1])


def refusal_check(out) -> dict:
    """A well the aligner refused does not export: the press leaves no file and says why, and the export itself refuses too."""
    from raman.app import gui_flows, zoom_export
    from raman.app.zoom_eval import sheets
    from raman.session import zoom_model as zm
    _rig(out)
    _the_aligner_says(ok=False, offset=(41, -3))
    panel, settled = _panel_with(_small_pair(Path(out) / "files"))
    target, direct = Path(out) / "refused.tif", Path(out) / "refused_direct.tif"
    with gui_flows.SlotErrorGuard() as slots, gui_flows.FileDialogAnswer(save_paths=[str(target)]):
        gui_flows.press(panel, "Export TIFF")
        _idle(panel)
    problems = [] if settled else ["The Files Did Not Settle"]
    words = panel.messages()
    if target.exists():
        problems.append("A File Landed From The Press")
    if not any(line.startswith("Not Ready") and "Alignment" in line for line in words):
        problems.append(f"The Page Did Not Say Why: {words}")
    try:
        zoom_export.export_figure(zoom_export.snapshot(panel.state()), direct, "tiff")
        problems.append("A File Landed From The Export Itself")
    except zm.Refused:
        pass
    problems += [f"Slot Raised: {error}" for error in slots.errors]
    S = panel.state()
    state = next(c["how"] for c in S["wells"][0]["channels"] if c["name"] == "Hoechst")
    sheets._end_panel(panel)
    return said(FAIL if problems else PASS, problems, {"stain_is": state})


# --- the hidden share --------------------------------------------------------------------------------------------------------------

def _dark_with_a_bright_middle(folder, shape=(1200, 1600)):
    """A DIC dark but for a square at the frame's middle, under discs of stain across the frame. Over the square Screen washes a stain to white
    and it is hidden. Elsewhere it stays blue. So the deepest box hides nearly all it shows, the whole frame very little, and a sum over
    panels lands between. Real wells' numbers are the sheets'."""
    folder = _made(folder)
    h, w = shape
    dic = np.full(shape, 300, np.uint16)
    half = 110
    dic[h // 2 - half:h // 2 + half, w // 2 - half:w // 2 + half] = 60000
    dic[0, 0] = 0
    stain = np.zeros((*shape, 3), np.uint16)
    yy, xx = np.ogrid[:h, :w]
    for y in range(40, h, 110):
        for x in range(40, w, 110):
            stain[..., 2][(xx - x) ** 2 + (yy - y) ** 2 <= 22 ** 2] = 60000
    paths = [str(folder / "P5_S1_DIC.tif"), str(folder / "P5_S1_Hoechst.tif")]
    tifffile.imwrite(paths[0], dic)
    tifffile.imwrite(paths[1], stain, photometric="rgb")
    return paths


def _independent_share(S, p, plane_of) -> tuple:
    """Spec 7.7, in numpy: of the stain pixels at v 0.25 or more in this Merged panel, the share reading nearly gray, and ``(hidden, stained)``. None if
    the panel shows under 100 frame pixels of stain, which has no share to state."""
    from raman.app.zoom_eval import sheets
    from raman.session import zoom_contrast as zc
    from raman.session import zoom_model as zm
    rgb = sheets.reference_panel(S, p, plane_of)
    if rgb is None:
        return None
    well = zm._find_well(S, p["well"])
    c = next(c for c in zm.view_channels(S, well, zm.MERGED) if c["role"] == zc.ROLE_STAIN)
    contrast = zm.resolved_contrast(S, c)
    x, y, w, h = sheets.window_on_file(well, c, p["box"])
    values, coverage = sheets.area_average(plane_of(c["file"]["path"], c["file"]["plane"]), x, y, w, h, p["img"]["w"], p["img"]["h"])
    v = sheets._contrasted(values, contrast["min"][0], contrast["max"][0], contrast["gamma"], contrast["invert"]) * coverage
    stained = v >= 0.25
    frame_px = np.count_nonzero(stained) * (p["box"]["w"] * p["box"]["h"]) / (p["img"]["w"] * p["img"]["h"])
    if frame_px < 100:
        return 0.0, 0, 0
    hidden = int((stained & ((rgb.max(axis=2).astype(int) - rgb.min(axis=2)) < 32)).sum())
    return hidden / int(stained.sum()), hidden, int(stained.sum())


def hidden_share_check(out) -> dict:
    """A well's hidden share is its largest Merged panel's, on all three routes it takes to a person: the panels at once, an export's, and the job
    behind the Export Check. Worked out here in numpy, panel by panel. The fixture has to put a sum over panels well away from that, or it says nothing."""
    from raman.app import zoom_export
    from raman.app.zoom_eval import sheets
    from raman.imaging import zoom_sources
    from raman.session import zoom_model as zm
    from raman.session import zoom_ops as zo
    from raman.session import zoom_render as zr
    _rig(out)
    _the_aligner_says(ok=True, offset=(0, 0))
    panel, settled = _panel_with(_dark_with_a_bright_middle(Path(out) / "files"))
    panel.apply(zo.set_panels, 3)               # with each box larger than its panel, since the reference does not write enlarging a second time
    panel.apply(zo.set_panel_height, _HIDDEN_PANEL_H)
    _idle(panel)
    S = zm._copy(panel.state())
    planes = {}

    def plane_of(path, plane):
        if (path, plane) not in planes:
            planes[path, plane] = sheets.read_plane(path, plane)
        return planes[path, plane]

    merged = [p for p in zm.panels(S) if p["view"] == zm.MERGED and not p["blank"]]
    shares = [_independent_share(S, p, plane_of) for p in merged]
    judged = [share for share in shares if share is not None]
    largest = max(share for share, _, _ in judged) if judged else 0.0
    pooled = sum(hidden for _, hidden, _ in judged) / max(sum(stained for _, _, stained in judged), 1)
    routes = {"Panels At Once": zr.hidden_shares(S, merged, zoom_sources.read_window),
              "An Export": zoom_export.export_figure(zoom_export.snapshot(S), Path(out) / "figure.png", "png").hidden,
              "The Job Behind The Export Check": panel.jobs.hidden_now(S["blend"])}
    problems = [] if settled else ["The Files Did Not Settle"]
    if largest - pooled < 5 * _SHARE_WITHIN:
        problems.append(f"This Fixture Cannot Tell: Largest {largest:.3f} And Pooled {pooled:.3f} Are Too Close")
    for route, found in routes.items():
        value = max(map(float, found.values()), default=None)
        if value is None or abs(value - largest) > _SHARE_WITHIN:
            problems.append(f"{route} Said {value}, Not The Largest Panel's {largest:.3f}")
    numbers = {"by_panel": [round(share[0], 3) if share else None for share in shares], "largest": round(largest, 3), "a_sum_over_panels_would_read": round(pooled, 3),
               **{route: round(max(map(float, found.values()), default=-1), 3) for route, found in routes.items()}}
    sheets._end_panel(panel)
    return said(FAIL if problems else PASS, problems, numbers, [Path(out) / "figure.png"])


# --- Check By Eye -------------------------------------------------------------------------------------------------------------------

def check_by_eye_check(out) -> dict:
    """A hand's step goes the way it looks. Right and Shift+Right in the view, then Done, on the unturned view and three turned ones: the stain's own
    mark found on the screen by the export's route, before and after, and the step of offset worked out by moving a mark in an array under spec 7.5's rule."""
    from raman.app import zoom_check_view
    from raman.app import test_zoom_check_view as view
    from raman.app.zoom_eval import sheets
    _rig(out)
    _the_aligner_says(ok=True)
    zoom_check_view._SHOWN_PX, zoom_check_view._STAIN_ROOM_PX = 440, 128      # as its tests have it: these files are 420 px across
    problems, seen = [], []
    for i, turn in enumerate(view._VIEWS):
        panel, _settled = _panel_with(view._pair(_made(Path(out) / f"files_{i}"), "P4_A1"))
        view._turned(panel, *turn)
        before = view._spot_on_screen(panel)
        view.open_check(panel)
        view.key(view.check_view(panel), "Right")
        step = view.offset_delta(panel)
        worked_out = view._worked_out(*turn, (1, 0))
        if step != worked_out:
            problems.append(f"{turn}: Right Took The Offset By {step}, And A Mark Moved In An Array Says {worked_out}, So It Goes The Wrong Way On The Screen")
        view.key(view.check_view(panel), "Right", shift=True)
        view.press(panel, "Done")
        moved = tuple(np.subtract(view._spot_on_screen(panel), before).round(6).tolist())
        seen.append(moved)
        if moved != (11.0, 0.0):
            problems.append(f"{turn}: Right And Shift+Right Moved The Stain {moved} On The Screen, Not (11, 0)")
        sheets._end_panel(panel)
    return said(FAIL if problems else PASS, problems, {"views": len(view._VIEWS), "moved": seen})


# --- zoom sharpness -----------------------------------------------------------------------------------------------------------------

def _file_reference(panel):
    """``sharpness.check``'s reference: the panel's window of its files, by tifffile and numpy."""
    from raman.app.zoom_eval import sheets
    planes = {}

    def plane_of(path, plane):
        if (path, plane) not in planes:
            planes[path, plane] = sheets.read_plane(path, plane)
        return planes[path, plane]
    return lambda p: sheets.reference_panel(panel.state(), p, plane_of)


def sharpness_selftest(out) -> dict:
    """On noise with the overview made plainly not the file: a settled figure reads sharp, and the pyramid's cells under a panel that reads exact do not."""
    from raman.app.zoom_eval import sharpness, sheets
    from raman.imaging import zoom_sources
    _rig(out)
    _the_aligner_says()
    zoom_sources._OVERVIEW_TARGET = 42
    panel, settled = _panel_with(_small_pair(Path(out) / "files", (720, 960)))
    clean = sharpness.check(panel, _file_reference(panel))
    panel.pixels._read_exact = panel.pixels._read_pyramid
    panel.pixels._drawn.clear()
    panel.canvas._stale = True
    soft = sharpness.check(panel, _file_reference(panel))
    sheets._end_panel(panel)
    good = {"the files settled": settled, "a settled figure reads sharp": clean["ok"], "soft pixels do not": not soft["ok"]}
    return said(PASS if all(good.values()) else FAIL, [what for what, ok in good.items() if not ok] + clean["problems"],
                {"clean_ratios": [row["ratio"] for row in clean["rows"]], "soft_ratios": [row["ratio"] for row in soft["rows"]]})


def sharpness_check(out, scale="1.5") -> dict:
    """The real P5 B1 pair with Merged, DIC and Hoechst ticked, at this display scale, hidden on the real platform."""
    from raman.app.gui_flows import DEFAULT_B1_DIC, DEFAULT_B1_STAIN
    from raman.app.zoom_eval import sharpness, sheets
    from raman.session import zoom_model as zm
    files = [DEFAULT_B1_DIC, DEFAULT_B1_STAIN]
    missing = [path for path in files if not os.path.isfile(path)]
    if missing:
        return said(NOT_RUN, f"{missing} Not There. Is E: Connected?")
    _rig(out, "windows", float(scale))
    panel, settled = _panel_with(files)
    panel.apply(lambda S: zm.set_table(S, show={kind: True for kind in S["table"]["order"]}))
    settled = _idle(panel) and settled
    found = sharpness.check(panel, _file_reference(panel), out_dir=out)
    sheets._end_panel(panel)
    problems = ([] if settled else ["The Files Did Not Settle"]) + found["problems"]
    numbers = {"scale": scale, "dpr": found["dpr"], "grab": found["grab"], "exact": found["exact"], "overview": found["overview"], "compared": found["compared"],
               "ratios": {f"{row['view']} {row['level']} {row['quality']}": row["ratio"] for row in found["rows"]}, "on_buffer": min(row["on_buffer"] or 0 for row in found["rows"])}
    soft = [row["ratio"] for row in found["rows"] if row["quality"] == "overview" and row["ratio"] is not None]
    herb = [f"At Scale {scale} The Whole-Image Panel Of Each Row Stays On The Overview On Screen, As The Tool's Does, And Never In An Export: Its High-Frequency Energy Reads "
            f"{min(soft)} To {max(soft)} Of What An Export Would Hold, So It Looks Softer On Screen Than In The File"] if soft else []
    return said(FAIL if problems or not found["ok"] else PASS, problems, numbers, [Path(out) / "zoom_crops.png"], herb=herb)


# --- the census and the placement audit ---------------------------------------------------------------------------------------------

def census_check(out, *names) -> dict:
    """The named controls of a figure, operated by the route a hand takes. A control that changes nothing or raises fails."""
    from raman.app.zoom_eval import census, sheets
    _rig(out)
    _the_aligner_says()
    panel, settled = _panel_with(_small_pair(Path(out) / "files"))
    rows = census.walk(panel, os.path.join(out, "census"), only=names or None)
    problems = [] if settled else ["The Files Did Not Settle"]
    problems += [f"{name} Was Not There To Walk" for name in set(names) - {row["name"] for row in rows}]
    for row in rows:
        problems += [f"{row['name']}: {problem}" for problem in row["problems"]]
        if not row["changed"] and row["name"] not in census.NO_CHANGE_ALLOWED:
            problems.append(f"{row['name']} Did Nothing")
        if row["name"] not in census.NO_CHANGE_ALLOWED:
            problems += [f"{row['name']}'s {item} Did Nothing" for item in row["dead_items"]]
    sheets._end_panel(panel)
    return said(FAIL if problems else PASS, problems, {"rows": len(rows)}, [os.path.join(out, "census", "sidebar_full.png")])


def placement_check(out) -> dict:
    """Is what has to be on the page there with a figure open, reachable, and at the fold where the design pins it?"""
    from raman.app.zoom_eval import placement, sheets
    _rig(out)
    _the_aligner_says()
    panel, settled = _panel_with(_small_pair(Path(out) / "files"))
    rows = placement.audit(panel, names=_ON_THE_PAGE)
    problems = [] if settled else ["The Files Did Not Settle"]
    problems += [f"{row['name']}: {problem}" for row in rows for problem in row["problems"]]
    problems += [f"{row['name']} Is Below The Fold, Where The Design Pins It In View" for row in rows if row["name"] in _FOLD_PINNED and row["below_fold"]]
    picture = placement.overlay(panel, rows, os.path.join(out, "overlay.png"))
    sheets._end_panel(panel)
    return said(FAIL if problems else PASS, problems, {"rows": len(rows)}, [picture])


# --- the scale audit ----------------------------------------------------------------------------------------------------------------

def scale_audit_check(out) -> dict:
    """A bar with no source, or one of another length than its number says, read from exported pixels against the same figure with no bar on any
    panel. Measured and From File are Delivery 3's, and come back as ``not_built``, in words, not as a pass. Whether a typed number reaches a well is
    the flow's step (``gui_flows._zoom_typed_scale_reaches_no_well``), which has the app's state, a manifest and an index to search: a leak report
    with nothing handed in to search could never fail, so none is taken here."""
    from raman.app.zoom_eval import scale_audit
    _rig(out, "offscreen", 1.0)
    rows = scale_audit.matrix(out)
    problems = [f"{row['source']}: {row['reason']}" for row in rows if row["status"] == scale_audit.FAIL]
    not_built = [{"source": row["source"], "reason": row["reason"]} for row in rows if row["status"] == scale_audit.NOT_RUN]
    numbers = {"rows": len(rows), "bars_drawn": [row["source"] for row in rows if row["bar_drawn"]],
               "bar_px_against_its_number": {row["source"]: f"{row['bar_px']} Of {row['expected_px']}" for row in rows if row["bar_drawn"] and row["expected_px"]},
               "the_leak": "The Flow's Step, A Typed Pixel Size Stays In The Figure, With The App's State, A Manifest And An Index To Search"}
    return said(FAIL if problems else PASS, problems, numbers, [Path(out) / "scale_typed.png", Path(out) / "scale_none.png"], not_built=not_built)


# --- what real files take: the sheets, the flow and the close --------------------------------------------------------------------

def sheets_check(out, *wells) -> dict:
    """The real-file sheets for the named wells, or all of them."""
    from raman.app.zoom_eval import sheets
    _rig(out)
    from raman.app import gui_env
    before = gui_env.snapshot(gui_env.profile_paths())
    manifest = [entry for entry in sheets.SECTION_6 + sheets.AWKWARD if not wells or entry["well"] in wells]
    rows = sheets.run(manifest, out)
    touched = gui_env.changes(before, gui_env.snapshot(gui_env.profile_paths()))
    failed = [f"{row['well']} {row.get('channel', '')}: {row.get('why')}" for row in rows if row["status"] == FAIL]
    not_run = [f"{row['well']}: {row.get('why')}" for row in rows if row["status"] == NOT_RUN]
    if touched:
        failed.append(f"The Operator's Files Were Touched: {touched}")
    rms = [float(row["panel_rms"]) for row in rows if row.get("panel_rms") not in (None, "")]
    numbers = {"rows": len(rows), "worst_rms": round(max(rms), 4) if rms else None,
               "verdicts": {f"{row['well']} {row.get('channel', '')}".strip(): row.get("register_verdict") for row in rows}}
    herb = [f"{row['well']} {row.get('channel', '')}: The Second Opinion Says {row['register_verdict']} At The Offset Drawn, Residual {row.get('register_residual')}. Look At Its Sheet"
            for row in rows if row.get("register_verdict") not in (None, "", "ALIGNED")]
    return said(FAIL if failed else NOT_RUN if not_run else PASS, failed + not_run, numbers, sorted(glob.glob(os.path.join(out, "sheet_*.png"))), herb=herb)


def flow_check(out) -> dict:
    """The real app, hidden, through ``gui_flows --flow zoom_figure``. Its pictures are brought here to be read beside the report."""
    from raman.app import gui_flows
    code = gui_flows.main(["--flow", "zoom_figure", "--workdir", os.path.join(out, "work")])
    made = os.path.join(os.path.dirname(os.environ["NAPARI_CONFIG"]), "zoom_figure_flow")
    kept = os.path.join(out, "zoom_figure_flow")
    if os.path.isdir(made) and not os.path.isdir(kept):
        shutil.copytree(made, kept)
    bad = [f"{step['name']}: {step['detail']}" for step in gui_flows._STEPS if not step["ok"]]
    return said({0: PASS, 2: NOT_RUN}.get(code, FAIL), bad, {"steps": len(gui_flows._STEPS), "passed": sum(step["ok"] for step in gui_flows._STEPS)},
                sorted(glob.glob(os.path.join(kept, "*.png"))))


def _close_probe():
    spec = importlib.util.spec_from_file_location("s22_real_close", _PROBES / "s22_real_close.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def close_check(out, case) -> dict:
    """One state of the real close, through ``s22_real_close``'s own case and judge, in this process so that a seed reaches it. Its parent runs
    every state in a child with its exit code, and the runner runs that. The judge asks ``recovery_offer`` what the next launch would offer, and
    the copies the case wrote carry this process's id and a time after this run began, which that function reads as this run's own and never
    offers: so it is asked as the next launch would ask, with the run's start moved past them, and put back after."""
    from raman.session import zoom_project as zp
    probe = _close_probe()
    if not all(os.path.isfile(path) for path in (probe.DIC_PATH, probe.STAIN_PATH)):
        return said(NOT_RUN, f"{probe.DIC_PATH} Is Not There. Is E: Connected?")
    started = time.perf_counter()
    code = probe._child(case, out)
    facts = probe._read_facts(out)
    x, returned = (probe._of(facts, "x_pressed") or [None])[-1], probe._first(facts, "main_returned")
    exit_s = round(returned["t"] - x["t"], 2) if x and returned else None
    this_run, zp._RUN_STARTED_NS = zp._RUN_STARTED_NS, time.time_ns() + 1
    try:
        checks = probe._judge(case, out, facts, code, exit_s)["checks"]
    finally:
        zp._RUN_STARTED_NS = this_run
    failed = sorted(what for what, ok in checks.items() if not ok)
    return said(FAIL if failed else PASS, failed, {"case": case, "boxes": [box["text"][:90] for box in probe._of(facts, "box")], "x_to_main_returned_s": exit_s,
                                                   "seconds": round(time.perf_counter() - started, 1)})
