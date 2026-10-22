"""Segment Cells never freezes the window after the cells are found (Herb, 2026-10-21).

What Herb saw: "Even though the message here says complete the process continued to take more time". The bar
was full and read "about 0s left" when the worker's last step ended, and then the GUI thread spent ~24 s
putting the cells in the session (Well A1, 375 cells, 11544 x 11490): a SPREAD-layout plan for every cell that
the nucleus layer replaced moments later (6 s), the A–G points (10 s), the label image (5.5 s), each cell's
nucleus status (1.4 s) and the nucleus outlines (1 s). Windows marked the window "Not Responding".

His decision: no freeze at all, with the step that is running named and a busy bar. Pinned here, on the real
``TargetingWindow`` through the operator's own press (nucleus-seeded, the well placed by Segment Cells itself),
with only the segmentation engine stood in:

* after the worker returns, nothing heavy runs on the GUI thread — no label image, no nucleus status, no
  nucleus contours, no A–G placement — and the spread layout is never planned for a nucleus-seeded run;
* what is installed is bit for bit what those functions give on the installed session (cells, links, label
  image, status, nucleus overlay, A–G points), and when the session changed under the run (a nucleus layer
  appeared) the install falls back to computing on the GUI thread, exactly as before;
* the dialog's bar is busy from start to end, never a percentage, no time left, and it names each step —
  the segmentation's and the finishing ones;
* Cancel during the finishing steps leaves the session exactly as it was.

Synthetic geometry is plumbing (outlines, a nucleus mask), not a scientific value.
"""
import numpy as np
import pytest

from raman.targeting.test_a_failed_well_find_leaves_a_red_circle import _clean_in_well
from raman.targeting.test_one_well_is_named_after_its_filed_well import _app, rig  # noqa: F401 - fixtures

_SHAPE = (400, 400)
_WELL = "B3"


def _ellipse_outline(cx, cy, ax, ay, n=64, rot=0.0):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    x, y = ax * np.cos(t), ay * np.sin(t)
    c, s = np.cos(rot), np.sin(rot)
    return [[float(cx + c * a - s * b), float(cy + s * a + c * b)] for a, b in zip(x, y)]


def _ellipse_mask(cx, cy, ax, ay, rot=0.0):
    yy, xx = np.mgrid[:_SHAPE[0], :_SHAPE[1]]
    c, s = np.cos(rot), np.sin(rot)
    u = (xx - cx) * c + (yy - cy) * s
    v = -(xx - cx) * s + (yy - cy) * c
    return (u / ax) ** 2 + (v / ay) ** 2 <= 1.0


#: (cell: cx, cy, ax, ay, rot; its nucleus or None; whether the run hands it its exact seeded record). The well
#: floor is a disc at (200, 200), r 150: cell 5 reaches the segmenter's wall band, cell 4 holds no nucleus, cell 2
#: comes without a record (the link derives it) and cell 6 shares a nucleus with nothing.
_GEOMETRY = [
    ((150, 170, 30, 14, 0.0), (140, 170, 8, 6), True),
    ((232, 160, 25, 18, 0.4), (224, 158, 9, 7), False),
    ((200, 240, 35, 15, 0.0), (188, 240, 8, 7), True),
    ((262, 232, 20, 12, 0.0), None, False),
    ((200, 338, 30, 12, 0.0), (196, 338, 7, 5), True),
    ((128, 252, 18, 18, 0.0), (128, 252, 9, 9), True),
]


def _nuclei():
    nm = np.zeros(_SHAPE, bool)
    for _cell, nuc, _rec in _GEOMETRY:
        if nuc is not None:
            nm |= _ellipse_mask(*nuc)
    return nm


def _run_cells():
    """What the engine returns: fresh dicts and outlines on every call, ids 1.., seeded records where the
    segmenter would write them."""
    from raman.imaging import nucleus_link as nl
    nm = _nuclei()
    cells = []
    for cid, ((cx, cy, ax, ay, rot), _nuc, rec) in enumerate(_GEOMETRY, start=1):
        c = {"id": cid, "x": float(cx), "y": float(cy), "area_px": int(np.pi * ax * ay),
             "outline": _ellipse_outline(cx, cy, ax, ay, rot=rot)}
        if rec:
            m, origin = nl.cell_raster(c, _SHAPE)
            r0, c0 = origin
            local = nm[r0:r0 + m.shape[0], c0:c0 + m.shape[1]] & m
            c["nucleus"] = nl.seeded_record(local, origin)
        cells.append(c)
    return cells


def _stand_in_engine(monkeypatch, *, during=None):
    """The nucleus-seeded engine, stood in: the four steps reported, the well's nuclei written into
    ``nuclei_out``, the cells returned. ``during(tw)`` runs inside the run (the session changing under it)."""
    import raman.imaging.nucleus_seeded as ns
    seen = {}

    def _engine(bf, stain, regions, *, progress=None, on_region=None, nuclei_out=None, **_k):
        seen["regions"] = dict(regions or {})
        for k in range(1, 5):
            progress(k, 4)
        if during is not None:
            during()
        nuclei_out.update(mask=_nuclei(), boxes=[tuple(int(v) for v in roi) for _w, roi in sorted(regions.items())])
        cells = _run_cells()
        for i, (well, _roi) in enumerate(sorted(regions.items()), start=1):
            on_region(well, i, len(regions), len(cells))
        return cells
    monkeypatch.setattr(ns, "segment_nucleus_seeded_regions", _engine)
    return seen


def _ready_to_segment(rig, monkeypatch):
    """Well B3 of an experiment, its image on screen (a clean floor Segment Cells places itself), a stain
    plane stood in, nucleus-seeded chosen; run_task synchronous."""
    from raman.core import qt_worker
    from raman.targeting import targeting_segmentation as tseg
    monkeypatch.setattr(qt_worker, "_SYNC", True)
    _clean_in_well(rig, _WELL)
    plane = np.full(_SHAPE, 1000.0, np.float32)
    monkeypatch.setattr(tseg, "_fls_loaded", lambda _st: True)
    monkeypatch.setattr(type(rig.tw), "_segmentation_fl_choice", lambda _self: (plane, (0, 0)), raising=False)
    monkeypatch.setattr(type(rig.tw), "_segmentation_fl_source",
                        lambda _self: {"fl_cid": "0", "fl_name": "Blue", "fl_offset": [0, 0], "fl_rot": 0},
                        raising=False)
    combo = rig.tw._seg_model_combo
    combo.setCurrentIndex(combo.findData("nucleus_seeded"))


def _press(rig):
    rig.tw._on_segment_cells_pressed()
    assert not rig.tw._segmentation_in_flight(), "control: the synchronous run has finished"
    assert rig.st.get("mosaic_cells"), "control: the run installed its cells: " + " | ".join(m for m, _c in rig.logs)


def _record_heavy_calls(monkeypatch):
    """Record each call of the heavy functions, and whether it came from inside the run's on_done — the
    GUI-thread install, after the worker. (run_task is synchronous here, so the THREAD cannot tell.)"""
    from raman.core import qt_worker
    from raman.imaging import cell_sampling, fl_channels, nucleus_seg
    from raman.targeting import point_layout, seg_finish
    from skimage import measure
    calls, where = [], {"on_done": False}

    def _spy(mod, name):
        real = getattr(mod, name)

        def wrapped(*a, **k):
            calls.append((name, where["on_done"]))
            return real(*a, **k)
        monkeypatch.setattr(mod, name, wrapped)

    for mod, name in ((fl_channels, "outlines_to_labels"), (nucleus_seg, "status_from_mask"),
                      (point_layout, "place_ag"), (cell_sampling, "plan_points_for_outline"),
                      (measure, "find_contours"), (seg_finish, "mask_contours")):
        _spy(mod, name)
    real_run = qt_worker.run_task

    def run_task(fn, *, on_done=None, **kw):
        if kw.get("name") != "cell-segmentation" or on_done is None:
            return real_run(fn, on_done=on_done, **kw)

        def done(res):
            where["on_done"] = True
            try:
                on_done(res)
            finally:
                where["on_done"] = False
        return real_run(fn, on_done=done, **kw)
    monkeypatch.setattr(qt_worker, "run_task", run_task)
    return calls


# ---- nothing heavy on the GUI thread after the worker --------------------------------------------------

def test_after_the_worker_nothing_heavy_runs_on_the_gui_thread(rig, monkeypatch):
    """The label image, the nucleus status, the nucleus contours and the A–G points are all made on the
    worker; the install only puts them in place. Before the fix every one of them ran inside on_done."""
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    calls = _record_heavy_calls(monkeypatch)
    _press(rig)
    on_gui = sorted({name for name, in_done in calls if in_done})
    assert on_gui == [], f"run on the GUI thread after the worker: {on_gui} ({calls})"
    made = {name for name, _in_done in calls}
    assert {"outlines_to_labels", "status_from_mask", "place_ag", "mask_contours"} <= made, \
        f"control: the products were made, on the worker: {sorted(made)}"


def test_a_nucleus_seeded_run_never_plans_the_spread_layout(rig, monkeypatch):
    """The install used to refresh the export preview BEFORE the run's nuclei were in the nucleus layer, so the
    spread layout was planned for every cell (6 s on Well A1) and thrown away when the A–G rules took over."""
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    calls = _record_heavy_calls(monkeypatch)
    _press(rig)
    spread = [c for c in calls if c[0] == "plan_points_for_outline"]
    assert spread == [], f"the spread layout was planned {len(spread)} time(s)"
    assert rig.tw._point_layout().is_ag, "control: the A–G rules are the layout after the run"


# ---- what is installed is exactly what the GUI thread would compute -----------------------------------------

def _gui_thread_products(tw):
    """Each product recomputed now, on the installed session, by the very functions the install used to call
    on the GUI thread."""
    from raman.imaging import fl_channels, nucleus_link, nucleus_seg
    from raman.targeting import point_layout as pl
    st = tw._state
    cells = st.get("mosaic_cells")
    nm = st.get("nucleus_mask")
    copies = [dict(c) for c in cells]
    for c in copies:                        # the link the install derives: every cell without an exact record
        if not (isinstance(c.get("nucleus"), dict) and c["nucleus"].get("source") == nucleus_link.SOURCE_SEEDED):
            c.pop("nucleus", None)
    nucleus_link.link_nuclei(copies, nm)
    labels = fl_channels.outlines_to_labels(cells, st.get("bf_img").shape[:2])
    ids = [int(c["id"]) for c in cells]
    status = nucleus_seg.status_from_mask(nm, labels, ids, None)
    wells = pl.well_circles_for_cells(cells, st.get("slide_regions"), st.get("slide_region_wells"),
                                      st.get("seg_params"))
    inc = [c["id"] for c in cells if not c.get("excluded")]
    ag = pl.place_ag(cells, nm, inc, all_cells=cells, wells=wells)
    return {"links": [c.get("nucleus") for c in copies], "labels": labels, "status": status, "ag": ag}


def _path_elements(path):
    return [(int(getattr(path.elementAt(i).type, "value", path.elementAt(i).type)), path.elementAt(i).x,
             path.elementAt(i).y) for i in range(path.elementCount())]


def _same_ag(a, b):
    def _key(store):
        return {int(k): (v.skip_reason, v.digest, v.well, repr(sorted(v.points.items())), repr(sorted(v.flags.items())),
                         None if v.path is None else np.asarray(v.path).tobytes())
                for k, v in store.items()}
    return _key(a) == _key(b)


def _assert_installed_as_the_gui_thread_computes(tw):
    st = tw._state
    want = _gui_thread_products(tw)
    cells = st.get("mosaic_cells")
    assert [c.get("nucleus") for c in cells] == want["links"], "the cells' own-nucleus records differ"
    labels = st.get("labels")
    assert labels is not None and labels.dtype == want["labels"].dtype and np.array_equal(labels, want["labels"]), \
        "the label image differs"
    assert st.get("nucleus_cell_status") == want["status"], (st.get("nucleus_cell_status"), want["status"])
    lay = tw._point_layout()
    assert lay.is_ag and sorted(lay.store) == sorted(want["ag"]) and _same_ag(lay.store, want["ag"]), \
        "the A–G points differ"
    before = (_path_elements(tw._nucleus_outline_item.path()), _path_elements(tw._nucleus_manual_item.path()),
              np.asarray(st.get("nucleus_mask_disp")).copy())
    tw._show_nucleus_overlay(st.get("nucleus_mask"))          # the GUI thread's own drawing, on the same session
    after = (_path_elements(tw._nucleus_outline_item.path()), _path_elements(tw._nucleus_manual_item.path()),
             np.asarray(st.get("nucleus_mask_disp")))
    assert before[0] == after[0] and before[1] == after[1], "the nucleus outlines differ"
    assert np.array_equal(before[2], after[2]), "the in-cell nucleus mask differs"
    return want


def test_what_is_installed_is_bit_for_bit_what_the_gui_thread_computes(rig, monkeypatch):
    """The worker's products, installed, against the GUI thread's own functions run afterwards on the installed
    session. The precondition is what makes this a test of the worker's products: none was made in on_done."""
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    calls = _record_heavy_calls(monkeypatch)
    _press(rig)
    assert not [name for name, in_done in calls if in_done], f"precondition: made on the worker, not in on_done: {calls}"
    st = rig.st
    assert np.array_equal(st.get("nucleus_mask"), _nuclei()), "the run's nuclei are the nucleus layer"
    want = _assert_installed_as_the_gui_thread_computes(rig.tw)
    # The products are not trivial: a derived link, a cell with no nucleus, a placed cell and a wall cell.
    assert want["links"][1] is not None and want["links"][1].get("source") != "seeded", "control: cell 2 is linked"
    assert want["status"][4] == "none" and want["status"][1] != "none", want["status"]
    assert any(a.skip_reason is None for a in want["ag"].values()), "control: some cell is placed"
    assert any(a.skip_reason for a in want["ag"].values()), "control: some cell is skipped"


def test_a_nucleus_layer_that_appears_during_the_run_is_merged_and_computed_on_the_gui_thread(rig, monkeypatch):
    """The session changed under the run: what the worker made was made against another nucleus layer, so the
    install must not use it — it merges into the layer now there and computes as it always did."""
    _ready_to_segment(rig, monkeypatch)
    other = np.zeros(_SHAPE, bool)
    other[20:40, 20:60] = True                 # outside the well's box: kept by the merge, so it can be seen

    def _appear():
        rig.st.update(nucleus_mask=other)
    _stand_in_engine(monkeypatch, during=_appear)
    _press(rig)
    nm = rig.st.get("nucleus_mask")
    assert nm is not None and nm[30, 40] and np.array_equal(nm[_nuclei()], np.ones(int(_nuclei().sum()), bool)), \
        "the run's nuclei were merged into the layer that appeared"
    _assert_installed_as_the_gui_thread_computes(rig.tw)


def test_a_run_that_finds_no_cells_installs_its_nuclei_and_no_label_image(rig, monkeypatch):
    """As before: with no cells there is no label image to draw (``_ensure_blank_labels``), so the overlay is the
    whole nucleus layer — what the worker made is that, not an image of zeros."""
    import raman.imaging.nucleus_seeded as ns
    _ready_to_segment(rig, monkeypatch)

    def _engine(bf, stain, regions, *, progress=None, on_region=None, nuclei_out=None, **_k):
        nuclei_out.update(mask=_nuclei(), boxes=[tuple(int(v) for v in roi) for _w, roi in sorted(regions.items())])
        return []
    monkeypatch.setattr(ns, "segment_nucleus_seeded_regions", _engine)
    calls = _record_heavy_calls(monkeypatch)
    rig.tw._on_segment_cells_pressed()
    assert not rig.tw._segmentation_in_flight() and not [n for n, in_done in calls if in_done], calls
    st = rig.st
    assert st.get("mosaic_cells") == [] and st.get("labels") is None
    assert np.array_equal(st.get("nucleus_mask"), _nuclei()) and np.array_equal(st.get("nucleus_mask_disp"), _nuclei())
    before = _path_elements(rig.tw._nucleus_outline_item.path())
    rig.tw._show_nucleus_overlay(st.get("nucleus_mask"))
    assert before and _path_elements(rig.tw._nucleus_outline_item.path()) == before


def test_one_well_segmented_again_is_finished_on_the_worker_too(rig, monkeypatch):
    """"Apply to: Well B3" after a first run: the well's cells are replaced by new ids and its nuclei merged into
    the layer already there. The worker made what the install needs from its snapshot of the cells kept and the
    record; the install put it in place, and it is what the GUI thread computes on the installed session."""
    from raman.imaging import fl_channels, nucleus_seg
    from raman.targeting import point_layout as pl
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    _press(rig)
    first = [int(c["id"]) for c in rig.st.get("mosaic_cells")]
    combo = rig.tw._seg_scope_combo
    combo.setCurrentIndex(combo.findData(_WELL))
    calls = _record_heavy_calls(monkeypatch)
    _press(rig)
    assert not [name for name, in_done in calls if in_done], f"made in on_done: {calls}"
    st, tw = rig.st, rig.tw
    cells = st.get("mosaic_cells")
    ids = [int(c["id"]) for c in cells]
    assert min(ids) > max(first), f"control: the well's cells were replaced by new ids: {first} -> {ids}"
    nm = st.get("nucleus_mask")
    labels = fl_channels.outlines_to_labels(cells, st.get("bf_img").shape[:2])
    assert np.array_equal(st.get("labels"), labels), "the label image differs"
    assert st.get("nucleus_cell_status") == nucleus_seg.status_from_mask(nm, labels, ids, {i: "auto" for i in ids})
    wells = pl.well_circles_for_cells(cells, st.get("slide_regions"), st.get("slide_region_wells"),
                                      st.get("seg_params"))
    want = pl.place_ag(cells, nm, [c["id"] for c in cells if not c.get("excluded")], all_cells=cells, wells=wells)
    lay = tw._point_layout()
    assert sorted(lay.store) == sorted(want) and _same_ag(lay.store, want), "the A–G points differ"
    before = _path_elements(tw._nucleus_outline_item.path())
    tw._show_nucleus_overlay(nm)
    assert _path_elements(tw._nucleus_outline_item.path()) == before, "the nucleus outlines differ"


# ---- the dialog: a busy bar and the step's name, start to end --------------------------------------------------

def _record_dialog(monkeypatch):
    from raman.app import dialogs
    made, events = [], []
    real_make = dialogs.make_progress

    def _make(*a, **k):
        d = real_make(*a, **k)
        events.append(("made", d.labelText(), d.maximum()))
        o_lbl, o_max, o_val = d.setLabelText, d.setMaximum, d.setValue
        d.setLabelText = lambda s: (events.append(("label", s, d.maximum())), o_lbl(s))[1]
        d.setMaximum = lambda m: (events.append(("maximum", m, m)), o_max(m))[1]
        d.setValue = lambda v: (events.append(("value", v, d.maximum())), o_val(v))[1]
        made.append(d)
        return d
    monkeypatch.setattr(dialogs, "make_progress", _make)
    return made, events


def test_the_dialog_names_every_step_with_a_busy_bar_to_the_end(rig, monkeypatch):
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    made, events = _record_dialog(monkeypatch)
    _press(rig)
    assert len(made) == 1, f"one dialog for the run, not {len(made)}"
    assert all(m == 0 for kind, _x, m in events if kind in ("made", "label", "value", "maximum")), \
        f"the bar left busy (maximum 0) at some point: {[e for e in events if e[2] != 0]}"
    labels = [s for kind, s, _m in events if kind == "label"]
    low = " | ".join(labels).lower()
    for word in ("left", "eta", "%"):
        assert word not in low, f"{word!r} in the dialog: {labels}"
    want = ["finding the nuclei", "separating touching nuclei", "finding where the cells are",
            "growing a cell from each nucleus", "linking each cell to its own nucleus",
            "drawing the cells into the label image", "finding which cells hold a nucleus",
            "outlining the nuclei", "placing the a–g points in 6 cells", "putting the 6 cells on the image"]
    at = [next((i for i, s in enumerate(labels) if w in s.lower()), None) for w in want]
    assert None not in at, f"steps never named: {[w for w, i in zip(want, at) if i is None]} in {labels}"
    assert at == sorted(at), f"named out of order: {list(zip(want, at))}"
    assert all(f"well {_WELL.lower()}" in s.lower() or "finishing" in s.lower() or "putting" in s.lower()
               for s in labels[at[0]:at[3] + 1]), labels


# ---- Cancel during the finishing steps -------------------------------------------------------------------------

def test_cancel_during_the_finishing_steps_leaves_the_session_as_it_was(rig, monkeypatch):
    """Cancel is answered while the worker places the A–G points: the run stops there and nothing is installed —
    no cells, no nucleus layer, no record of a run."""
    from raman.targeting import point_layout
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    real = point_layout.place_ag

    def _cancel_then_place(*a, **k):
        rig.tw._seg_cancel.set()             # the operator's click, answered while this step runs
        return real(*a, **k)
    monkeypatch.setattr(point_layout, "place_ag", _cancel_then_place)
    rig.tw._on_segment_cells_pressed()
    assert not rig.tw._segmentation_in_flight()
    assert not rig.st.get("mosaic_cells"), "cells were installed after Cancel"
    assert rig.st.get("nucleus_mask") is None, "the nucleus layer was filled after Cancel"
    assert rig.st.get("labels") is None and not rig.st.get("nucleus_cell_status")
    assert any("cancelled" in m.lower() for m, _c in rig.logs), [m for m, _c in rig.logs][-5:]


@pytest.mark.parametrize("when", ["at the end of the last step", "after the worker, before the install"])
def test_a_cancel_answered_at_the_last_moment_still_installs_nothing(rig, monkeypatch, when):
    """Review 2026-10-22: a Cancel clicked during the last finishing step (nothing checks after it) or once the
    worker has returned (its result is queued to the GUI thread) was ignored, and the run was installed."""
    from raman.core import qt_worker
    from raman.targeting import point_layout
    _ready_to_segment(rig, monkeypatch)
    _stand_in_engine(monkeypatch)
    if when == "at the end of the last step":
        real = point_layout.nucleus_signature             # the worker's very last call

        def _cancel_then_sign(*a, **k):
            rig.tw._seg_cancel.set()
            return real(*a, **k)
        monkeypatch.setattr(point_layout, "nucleus_signature", _cancel_then_sign)
    else:
        real_run = qt_worker.run_task

        def run_task(fn, *, on_done=None, **kw):
            if kw.get("name") != "cell-segmentation":
                return real_run(fn, on_done=on_done, **kw)
            return real_run(fn, on_done=lambda res: (rig.tw._seg_cancel.set(), on_done(res)), **kw)
        monkeypatch.setattr(qt_worker, "run_task", run_task)
    rig.tw._on_segment_cells_pressed()
    assert not rig.tw._segmentation_in_flight()
    assert not rig.st.get("mosaic_cells") and rig.st.get("nucleus_mask") is None, "installed after Cancel"
    assert any("cancelled" in m.lower() for m, _c in rig.logs), [m for m, _c in rig.logs][-5:]
