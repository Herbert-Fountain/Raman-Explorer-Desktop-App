"""The A–G rules wired into the existing point planner (Herb, 2026-10-02: adapt, don't build a parallel model).

What is pinned here, each against the planner's REAL code paths:

* the per-cell adapter (``point_layout.place_ag``) puts a cell's points in the app's frame (x = column,
  y = row), from the cell's OWN nucleus, and skips a cell touching the image edge or the segmenter's
  inner wall band, or holding no nucleus — on synthetic cells here and on Herb's real Well A1 below;
* the point NAMES keep the fixed letter index: A = p0 … G = p6, a QC-failed letter leaves a gap, never a
  renumbering, and "Include Points That Fail QC" puts it back;
* every export path records where each point went and which layout placed it, and the position replays
  REFUSE an A–G cell instead of re-running the old sampler — while an old spread session replays exactly
  as before;
* the sample-point cache keeps the fixed indices through a save and reload, and its variant changes with
  the nucleus layer, the parameters and the QC choice.

Synthetic geometry is export PLUMBING (outlines, a nucleus mask), not a scientific value; the placements
it produces were printed and read before the assertions were written.
"""
import csv
import json
import os

import numpy as np
import pytest

from raman.targeting import point_layout as pl

H = W = 300


def _ellipse_outline(cx, cy, ax, ay, n=72, rot=0.0):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    x, y = ax * np.cos(t), ay * np.sin(t)
    c, s = np.cos(rot), np.sin(rot)
    return [[float(cx + c * a - s * b), float(cy + s * a + c * b)] for a, b in zip(x, y)]


def _ellipse_mask(cx, cy, ax, ay, rot=0.0):
    yy, xx = np.mgrid[:H, :W]
    c, s = np.cos(rot), np.sin(rot)
    u = (xx - cx) * c + (yy - cy) * s
    v = -(xx - cx) * s + (yy - cy) * c
    return (u / ax) ** 2 + (v / ay) ** 2 <= 1.0


def _cells():
    """1 and 5: ordinary cells (7 clean points). 2: a round cell whose nucleus fills half of it — the rules
    fall back to fraction mode and the distal letters fail R8 (which ones is the ruleset's business, and is
    read off the placement, never hard-coded here). 3: cut by the image's left edge. 4: no nucleus."""
    return [
        {"id": 1, "x": 100.0, "y": 100.0, "outline": _ellipse_outline(100, 100, 45, 18)},
        {"id": 2, "x": 200.0, "y": 100.0, "outline": _ellipse_outline(200, 100, 20, 20)},
        {"id": 3, "x": 15.0, "y": 250.0, "outline": _ellipse_outline(15, 250, 25, 12)},
        {"id": 4, "x": 200.0, "y": 220.0, "outline": _ellipse_outline(200, 220, 30, 14)},
        {"id": 5, "x": 100.0, "y": 200.0, "outline": _ellipse_outline(100, 200, 40, 16, rot=0.5)},
    ]


#: Cell 5's nucleus centre (x, y): 18 px back along its 0.5 rad long axis.
_C5_NUC = (100 - 18 * np.cos(0.5), 200 - 18 * np.sin(0.5))


def _nucleus_mask():
    return (_ellipse_mask(78, 100, 10, 8) | _ellipse_mask(200, 100, 11, 11) | _ellipse_mask(15, 250, 6, 5)
            | _ellipse_mask(_C5_NUC[0], _C5_NUC[1], 9, 7, rot=0.5))


@pytest.fixture(scope="module")
def store():
    return pl.place_ag(_cells(), _nucleus_mask())


#: The letter marked failed in cell 1 by :func:`_with_b_failed` — a MID-sequence gap (A and C–G still pass),
#: the only kind that tells a fixed index from a renumbering (a failure at the tail reads the same either way).
_INJECTED = "B"


def _with_b_failed(store):
    """A copy of ``store`` with cell 1's B marked failed QC — the naming contract tested on its own, apart
    from which letters the rules happen to fail."""
    import copy
    out = dict(store)
    ag = copy.copy(store[1])
    ag.points = {k: dict(v) for k, v in store[1].points.items()}
    ag.points[_INJECTED].update(failed=True, reasons=["injected by the test"])
    out[1] = ag
    return out


@pytest.fixture
def mid_gap(monkeypatch):
    """The app's own placement, with cell 1's B failed — for the export paths, which place for themselves."""
    real = pl.place_ag

    def _place(*a, **k):
        got = real(*a, **k)
        return _with_b_failed(got) if 1 in got and not got[1].skip_reason else got

    monkeypatch.setattr(pl, "place_ag", _place)


def _expected(store, cid, n=7, include=False):
    """The names cell ``cid`` must get: the first n letters it HAS, minus failed ones unless included, each
    under its OWN letter index."""
    ag = store[cid]
    return [f"c{cid}_p{k}" for k, letter in enumerate(pl._cpp.LETTERS[:n])
            if letter in ag.points and (include or not ag.points[letter]["failed"])]


def _n_failed(store, n=7):
    return sum(len(a.failed_letters(n)) for a in store.values() if not a.skip_reason)


# ------------------------------------------------------------------------------------------ the adapter
def test_points_are_in_the_apps_frame_from_the_cells_own_nucleus(store):
    """A is the nuclear centroid, reported as (x = column, y = row): cell 5's nucleus sits up and to the
    LEFT of the cell centre (its long axis is tilted 0.5 rad), so a row/column swap lands A elsewhere."""
    a = store[5]
    x, y = a.xy("A")
    assert abs(x - _C5_NUC[0]) < 0.6 and abs(y - _C5_NUC[1]) < 0.6, (x, y, _C5_NUC)
    assert [k for k, v in a.points.items() if v["failed"]] == []
    # every cytoplasm point inside the cell's own outline raster, A / C / D inside its nucleus
    from raman.imaging import nucleus_link as nl
    m, (r0, c0) = nl.cell_raster(_cells()[4], (H, W))
    nm = _nucleus_mask()
    for k in "ABCDEFG":
        px, py = a.xy(k)
        r, c = int(np.floor(py + 0.5)), int(np.floor(px + 0.5))
        assert m[r - r0, c - c0], f"{k} at ({px:.1f}, {py:.1f}) is outside the cell"
        assert nm[r, c] == (k in "ACD"), f"{k} at ({px:.1f}, {py:.1f}): nucleus={nm[r, c]}"


def test_r0_skips_carry_their_reason(store):
    assert store[3].skip_reason == "touches the image border" and not store[3].points
    assert store[4].skip_reason.startswith("does not contain exactly one nucleus (found 0)")
    assert store[1].skip_reason is None and store[2].skip_reason is None and store[5].skip_reason is None


def test_a_cell_cut_by_the_well_wall_touches_the_border():
    """Herb's decision 4: a cell cut by the wall is skipped — against the segmenter's INNER band
    r * (1 - WALL_BAND_FRAC), the border cells cut by the wall actually end at. Cell 1 (x 55–145) reaches
    107 px from a well centred at (150, 150); a 100 px well's band is at 97 px."""
    regions = {"A1": (50.0, 50.0, 200.0, 200.0)}
    wells = pl.well_circles_for_cells(_cells(), regions, {"A1": {"kind": "circle", "cx": 150.0, "cy": 150.0,
                                                                   "r": 100.0}})
    assert wells[1][0] == "A1" and wells[1][1]["r"] == 100.0
    got = pl.place_ag(_cells(), _nucleus_mask(), [1], wells=wells)
    assert got[1].skip_reason == "touches the well wall", got[1].skip_reason
    wider = pl.well_circles_for_cells(_cells(), {"A1": (0.0, 0.0, 300.0, 300.0)},
                                      {"A1": {"kind": "circle", "cx": 150.0, "cy": 150.0, "r": 140.0}})
    assert pl.place_ag(_cells(), _nucleus_mask(), [1], wells=wider)[1].skip_reason is None, \
        "control: inside a wider well the same cell is placed"


def test_placement_is_deterministic_and_reuse_never_serves_a_changed_cell(store):
    again = pl.place_ag(_cells(), _nucleus_mask())
    for cid in store:
        assert again[cid].digest == store[cid].digest
        assert {k: (v["row"], v["col"]) for k, v in again[cid].points.items()} == \
            {k: (v["row"], v["col"]) for k, v in store[cid].points.items()}
    reused = pl.place_ag(_cells(), _nucleus_mask(), reuse=store)
    assert all(reused[c] is store[c] for c in store), "unchanged inputs are reused"
    nm2 = _nucleus_mask()
    nm2[95:106, 70:76] = False                    # trim cell 1's nucleus: only cell 1's inputs change
    moved = pl.place_ag(_cells(), nm2, reuse=store)
    assert moved[1] is not store[1] and moved[1].digest != store[1].digest
    assert moved[1].xy("A") != store[1].xy("A")
    assert all(moved[c] is store[c] for c in (2, 3, 4, 5))


def test_a_placement_of_every_cell_serves_some_of_them_exactly_as_placing_those_would(store):
    """Segment Cells places EVERY cell on its worker (which cells the gates include is decided later, on the
    GUI thread); the layout then takes the included ones out of it unhashed (``select_placed``) — the very
    objects, in the very order, that ``place_ag`` returns reusing that placement, and equal to a fresh one."""
    ids = [5, 3, 1]                              # unsorted, with a skipped cell (3) among them
    got = pl.select_placed(store, ids)
    want = pl.place_ag(_cells(), _nucleus_mask(), ids, reuse=store)
    assert list(got) == list(want) and all(got[c] is want[c] for c in want), (list(got), list(want))
    fresh = pl.place_ag(_cells(), _nucleus_mask(), ids)
    assert {c: (a.digest, a.skip_reason, repr(sorted(a.points.items()))) for c, a in got.items()} == \
        {c: (a.digest, a.skip_reason, repr(sorted(a.points.items()))) for c, a in fresh.items()}


def test_placement_in_runs_is_one_placement_and_stops_when_asked():
    """Placed in runs so Cancel is answered between them: the same result as one run, and None once asked."""
    one = pl.place_ag(_cells(), _nucleus_mask())
    asked = []
    runs = pl.place_ag(_cells(), _nucleus_mask(), stop=lambda: asked.append(1) and False)
    assert asked and {c: (a.digest, repr(sorted(a.points.items()))) for c, a in runs.items()} == \
        {c: (a.digest, repr(sorted(a.points.items()))) for c, a in one.items()}
    assert pl.place_ag(_cells(), _nucleus_mask(), stop=lambda: True) is None


# ------------------------------------------------------------------------------------------ names
def _plan(store, npts=7, include_failed=False, cells=None):
    from raman.imaging.registration import Similarity
    from raman.targeting.targeting_export import plan_gated_targets
    lay = pl.AGLayout(store, nucleus_sig="sig", include_failed=include_failed)
    return plan_gated_targets(cells if cells is not None else _cells(), None, {},
                              Similarity(a=complex(1.0, 0.0), b=0j), npts=npts,
                              sampler=lay.points, layout=lay, design_detail=True)


def _names(plan):
    return [t.name for f in plan.files for t in f.targets if t.kind == "cell"]


def test_a_qc_failed_letter_leaves_a_gap_never_a_renumbering(store):
    names = _names(_plan(_with_b_failed(store)))
    # cell 1 with B failed: A = p0, then C … G keep p2 … p6 — p1 is a GAP, nothing is renumbered
    assert [n for n in names if n.startswith("c1_")] == ["c1_p0"] + [f"c1_p{k}" for k in range(2, 7)]
    assert [n for n in names if n.startswith("c5_")] == [f"c5_p{k}" for k in range(7)]
    # cell 2: the letters the RULES failed are left out too, the others under their own numbers
    assert store[2].failed_letters(7), "precondition: the rules fail some of cell 2's letters"
    assert [n for n in names if n.startswith("c2_")] == _expected(store, 2)
    assert not any(n.startswith(("c3_", "c4_")) for n in names), "skipped cells get no points"


def test_include_points_that_fail_qc_puts_the_gap_back(store):
    names = _names(_plan(_with_b_failed(store), include_failed=True))
    assert [n for n in names if n.startswith("c1_")] == [f"c1_p{k}" for k in range(7)]
    assert [n for n in names if n.startswith("c2_")] == [f"c2_p{k}" for k in range(7)]


def test_points_per_cell_takes_the_first_n_letters_in_priority_order(store):
    names = _names(_plan(_with_b_failed(store), npts=3))
    assert [n for n in names if n.startswith("c5_")] == ["c5_p0", "c5_p1", "c5_p2"]
    assert [n for n in names if n.startswith("c1_")] == ["c1_p0", "c1_p2"]
    assert [n for n in names if n.startswith("c2_")] == _expected(store, 2, n=3)


def test_the_plan_counts_skipped_cells_and_failed_points(store):
    from raman.targeting import targeting_export as tex
    st = _with_b_failed(store)
    n_failed = _n_failed(st)
    assert n_failed == 1 + len(store[2].failed_letters(7)) >= 2, "precondition: failures to count"
    s = _plan(st).summary
    assert s.layout == pl.AG_LAYOUT_ID and s.n_cells_exported == 3
    assert s.n_cells_skipped_by_layout == 2
    assert s.layout_skipped_by_reason == {"does not contain exactly one nucleus (found 0)": 1,
                                          "touches the image border": 1}
    assert s.n_failed_points_excluded == n_failed and s.n_failed_points_included == 0
    assert set(s.cells_short) == {1, 2} and "B failed QC (injected by the test)" in s.cells_short[1][1]
    d = s.design
    assert d["design"] == pl.AG_LAYOUT_ID and d["n_cells"] == 5 and d["n_cells_skipped"] == 2
    assert d["failed_points_by_cell"]["1"] == {"B": ["injected by the test"]}
    assert set(d["failed_points_by_cell"]["2"]) == set(store[2].failed_letters(7))
    lines = tex.layout_preview_lines(s)
    assert any("2 cell(s) get no points" in ln and "1 touches the image border" in ln for ln in lines), lines
    man = tex.build_export_manifest(_plan(st), scope="t", gates_meta=[], fiducial_labels=[],
                                    output_files=["x.csv"], timestamp="t", git_commit="g")
    assert man["point_layout"]["layout"] == pl.AG_LAYOUT_ID
    assert man["point_layout"]["cells_skipped"] == 2
    assert man["point_layout"]["failed_points_excluded"] == n_failed
    assert man["points_per_cell_delivered"]["sampling_design"]["layout"] == pl.LAYOUT_AG
    assert man["points_per_cell_delivered"]["optical_spacing_floor_um"] is None


def test_a_planner_told_no_layout_plans_exactly_as_before():
    """The control for every caller that does not pass a layout: no layout block, spread names."""
    from raman.imaging.registration import Similarity
    from raman.targeting import targeting_export as tex
    from raman.imaging import cell_sampling as cs
    cells = [c for c in _cells() if c["id"] in (1, 5)]
    plan = tex.plan_gated_targets(cells, None, {}, Similarity(a=complex(1.0, 0.0), b=0j), npts=4)
    assert plan.summary.layout == "" and plan.summary.n_cells_skipped_by_layout == 0
    want = cs.points_for_outline(cells[0]["outline"], (cells[0]["x"], cells[0]["y"]), 4)
    assert [plan.planned_px[f"c1_p{k}"] for k in range(4)] == [(float(x), float(y)) for x, y in want]
    man = tex.build_export_manifest(plan, scope="t", gates_meta=[], fiducial_labels=[], output_files=[],
                                    timestamp="t", git_commit="g")
    assert "point_layout" not in man


# ------------------------------------------------------------------------------------------ export paths
def _stub_state(nucleus=True):
    from raman.targeting.test_export_unification import _landmarks
    lms = _landmarks()
    for lm, px in zip(lms, [(10.0, 10.0), (290.0, 15.0), (285.0, 290.0), (12.0, 288.0)]):
        lm["pixel"] = list(px)
        lm["stage"] = [2.0 * px[0] + 1000.0, 2.0 * px[1] + 2000.0]
    st = {"bf_img": np.zeros((H, W), dtype=np.uint8), "landmarks": lms, "mosaic_cells": _cells(),
          "fl": {"gates": {}}}
    if nucleus:
        st["nucleus_mask"] = _nucleus_mask()
    return st


def _export(tmp_path, *, nucleus=True, include_failed=False, npts=7):
    from raman.targeting.test_export_unification import _StubWindow

    class _Chk:
        def __init__(self, on):
            self.on = on

        def isChecked(self):
            return self.on

    out = os.path.join(str(tmp_path), "pl.csv")
    win = _StubWindow(_stub_state(nucleus), out, npts=npts)
    win._chk_include_failed_pts = _Chk(include_failed)
    msg = win._export_gated_targets()
    assert not str(msg).startswith("ERROR"), msg
    with open(out, newline="", encoding="latin-1") as fh:
        rows = [r for r in csv.reader(fh) if r]
    return win, out, rows, msg


def test_the_whole_population_export_records_every_point_and_its_layout(tmp_path, mid_gap):
    win, out, rows, msg = _export(tmp_path)
    st = win._state
    lay = win._point_layout()
    names = [r[0] for r in rows if not r[0].startswith("blank")]
    assert sorted(names) == sorted(["c1_p0"] + [f"c1_p{k}" for k in range(2, 7)] + _expected(lay.store, 2)
                                   + [f"c5_p{k}" for k in range(7)]), names
    rec = st["exported_point_px"]
    assert sorted(rec) == sorted(names), "every written point's pixel is recorded, and nothing else"
    for name in names:
        cid, k = int(name[1:].split("_p")[0]), int(name.split("_p")[1])
        assert rec[name] == pytest.approx(lay.store[cid].xy("ABCDEFG"[k])), name
    # ...the stage coordinate written is that pixel through the fit (stage = 2 * px + offset)
    by_name = {r[0]: (float(r[1]), float(r[2])) for r in rows}
    x, y = rec["c5_p0"]
    assert by_name["c5_p0"] == pytest.approx((2 * x + 1000.0, 2 * y + 2000.0), abs=2e-3)
    layrec = st["exported_point_layout"]
    design = layrec["designs"][layrec["by_cell"]["5"]]
    assert design["design"] == pl.AG_LAYOUT_ID and design["include_failed_points"] is False
    assert design["nucleus_signature"] == pl.nucleus_signature(st["nucleus_mask"])
    assert sorted(layrec["by_cell"]) == ["1", "2", "5"]
    assert {c["id"]: c.get(pl.CELL_LAYOUT_KEY) for c in st["mosaic_cells"]} == {
        1: pl.AG_LAYOUT_ID, 2: pl.AG_LAYOUT_ID, 3: None, 4: None, 5: pl.AG_LAYOUT_ID}
    assert st["exported_point_seg"]


def test_the_export_writes_the_point_and_cell_sidecars_and_names_them_in_the_manifest(tmp_path, mid_gap):
    win, out, rows, msg = _export(tmp_path)
    base = os.path.splitext(out)[0]
    with open(f"{base}.points.csv", newline="", encoding="utf-8") as fh:
        every = list(csv.DictReader(fh))
    with open(f"{base}.cells.csv", newline="", encoding="utf-8") as fh:
        cells = {int(r["cell_id"]): r for r in csv.DictReader(fh)}
    written = {r[0]: r for r in rows}
    pts = [p for p in every if p["written"] == "1"]
    assert [p["point_name"] for p in pts] == [r[0] for r in rows if not r[0].startswith("blank")]
    # ...then every point QC LEFT OUT, with where it would have gone (review 2026-10-02: with the box off a
    # failed E or F was in no file at all): no name, no stage coordinates, failed 1
    left = [p for p in every if p["written"] == "0"]
    st_l = win._point_layout().store
    assert [(int(p["cell_id"]), p["label"]) for p in left] == sorted(
        (cid, k) for cid in (1, 2) for k in st_l[cid].failed_letters(7))
    for p in left:
        assert p["point_name"] == "" and p["stage_x_um"] == "" and p["failed"] == "1", p
        rec = st_l[int(p["cell_id"])].points[p["label"]]
        assert float(p["x_px"]) == pytest.approx(rec["col"]) and float(p["y_px"]) == pytest.approx(rec["row"])
    for p in pts:
        assert p["stage_x_um"] == f"{float(written[p['point_name']][1]):.4f}"
        assert p["label"] == "ABCDEFG"[int(p["point_index"])]
        assert float(p["x_px"]) == pytest.approx(float(p["col"])) and float(p["y_px"]) == pytest.approx(float(p["row"]))
    assert set(cells) == {1, 2, 3, 4, 5}, "every staged cell, the skipped ones included"
    assert cells[3]["skip_reason"] == "touches the image border" and cells[3]["n_points_written"] == "0"
    assert cells[1]["letters_written"] == "A; C; D; E; F; G" and cells[1]["letters_failed_qc"] == "B"
    st2 = win._point_layout().store
    assert cells[2]["letters_failed_qc"] == "; ".join(st2[2].failed_letters(7))
    assert cells[2]["letters_written"] == "; ".join("ABCDEFG"[int(n.split("_p")[1])] for n in _expected(st2, 2))
    # the µm REPORT columns use the scale in force — the export's own landmark fit, stage = 2 * px — and
    # stay beside the px values they report (r_n 2x, arc = arc_rn * r_n)
    assert win._measurement_um_per_px() == pytest.approx(2.0)
    for p in pts:
        assert float(p["r_n_um"]) == pytest.approx(2.0 * float(p["r_n_px"]), abs=2e-3)
        assert float(p["arc_um"]) == pytest.approx(2.0 * float(p["arc_rn"]) * float(p["r_n_px"]), abs=2e-3)
    assert cells[3]["r_n_um"] == "" or float(cells[3]["r_n_um"]) == pytest.approx(2.0 * float(cells[3]["r_n_px"]),
                                                                                   abs=2e-3)
    with open(f"{base}.manifest.json", encoding="utf-8") as fh:
        man = json.load(fh)
    # ...and the spec's QC overlay (Output 3), one PNG per field, named in the manifest and on disk
    assert man["point_sidecars"][:2] == ["pl.points.csv", "pl.cells.csv"]
    pngs = man["point_sidecars"][2:]
    assert pngs and all(p.startswith("pl.qc/") and p.endswith(".png") for p in pngs), man["point_sidecars"]
    assert all(os.path.getsize(os.path.join(str(tmp_path), p)) > 0 for p in pngs)
    assert man["point_layout"]["cells_skipped_by_reason"] == {
        "does not contain exactly one nucleus (found 0)": 1, "touches the image border": 1}


def test_ticking_include_points_that_fail_qc_writes_them_and_says_so(tmp_path, mid_gap):
    win, out, rows, msg = _export(tmp_path, include_failed=True)
    names = [r[0] for r in rows]
    assert [n for n in names if n.startswith("c1_")] == [f"c1_p{k}" for k in range(7)]
    assert [n for n in names if n.startswith("c2_")] == [f"c2_p{k}" for k in range(7)]
    layrec = win._state["exported_point_layout"]
    assert layrec["designs"][layrec["by_cell"]["2"]]["include_failed_points"] is True
    said = [(a[0], k.get("color")) for a, k in win.logs]
    assert any("FAIL the A–G QC were written" in t and c == "orange" for t, c in said), said
    with open(os.path.splitext(out)[0] + ".points.csv", newline="", encoding="utf-8") as fh:
        flagged = [p["point_name"] for p in csv.DictReader(fh) if p["included_although_failed"] == "1"]
    st2 = win._point_layout().store
    assert flagged == ["c1_p1"] + [f"c2_p{'ABCDEFG'.index(k)}" for k in st2[2].failed_letters(7)]


def test_without_a_nucleus_layer_the_spread_layout_places_and_it_is_said_in_orange(tmp_path):
    from raman.imaging import cell_sampling as cs
    win, out, rows, msg = _export(tmp_path, nucleus=False, npts=4)
    names = [r[0] for r in rows]
    assert sorted(n for n in names if n.startswith("c1_")) == [f"c1_p{k}" for k in range(4)]
    c1 = _cells()[0]
    want = cs.points_for_outline(c1["outline"], (c1["x"], c1["y"]), 4, um_per_px=win._measurement_um_per_px())
    assert [win._state["exported_point_px"][f"c1_p{k}"] for k in range(4)] == \
        [(float(x), float(y)) for x, y in want]
    said = [(a[0], k.get("color")) for a, k in win.logs]
    assert any("older spread layout" in t and "no nucleus layer" in t and c == "orange" for t, c in said), said
    layrec = win._state["exported_point_layout"]
    assert layrec["designs"][layrec["by_cell"]["1"]]["layout"] == pl.LAYOUT_SPREAD
    assert not any(c.get(pl.CELL_LAYOUT_KEY) for c in win._state["mosaic_cells"]), "spread cells stay replayable"
    assert not os.path.exists(os.path.splitext(out)[0] + ".points.csv")


def test_the_band_export_keeps_the_gaps_and_records_the_layout(tmp_path, mid_gap):
    from raman.targeting.test_targeting_export import _band_export_self, _run_band_export
    ns = _band_export_self(tmp_path, blank_px=[], band_blanks={}, npts=7, cells=_cells())
    ns._state["nucleus_mask"] = _nucleus_mask()
    ns._state["mosaic_cells"] = _cells()
    ns._state["bf_img"] = np.zeros((H, W), np.uint8)
    msg = _run_band_export(ns)
    st2 = pl.place_ag(_cells(), _nucleus_mask())
    assert "2 cell(s) got no A–G points" in msg and f"{_n_failed(st2)} QC-failed point(s) left out" in msg, msg
    path = ns._state["point_list_path"]
    with open(path, newline="", encoding="latin-1") as fh:
        names = [r[0] for r in csv.reader(fh) if r]
    assert [n for n in names if n.startswith("c1_")] == ["c1_p0"] + [f"c1_p{k}" for k in range(2, 7)]
    assert [n for n in names if n.startswith("c2_")] == _expected(st2, 2)
    assert sorted(ns._state["exported_point_px"]) == sorted(names)
    assert set(ns._state["exported_point_layout"]["by_cell"]) == {"1", "2", "5"}
    assert os.path.exists(os.path.splitext(path)[0] + ".cells.csv")


# ------------------------------------------------------------------------------------------ re-export
def test_a_spread_cell_exported_again_by_the_a_to_g_rules_keeps_only_its_new_points():
    old = {"c1_p0": (1.0, 1.0), "c1_p9": (9.0, 9.0), "c2_p0": (2.0, 2.0)}
    rec = pl.record_export({}, {"design": "spread/2", "layout": "spread"}, [1, 2])
    ag = {"design": pl.AG_LAYOUT_ID, "layout": pl.LAYOUT_AG}
    assert pl.drop_replaced_points(old, rec, ag, [1]) == {"c2_p0": (2.0, 2.0)}
    # the spread layout exported again with the spread layout: the old update-in-place behaviour
    assert pl.drop_replaced_points(old, rec, {"design": "spread/2", "layout": "spread"}, [1]) == old
    rec2 = pl.record_export(rec, ag, [1])
    assert pl.layout_of_cell(rec2, 1) == pl.AG_LAYOUT_ID and pl.layout_of_cell(rec2, 2) == "spread/2"
    cells = [{"id": 1}, {"id": 2, pl.CELL_LAYOUT_KEY: pl.AG_LAYOUT_ID}]
    assert pl.stamp_cells(cells, rec2) == 1
    assert cells[0][pl.CELL_LAYOUT_KEY] == pl.AG_LAYOUT_ID and pl.CELL_LAYOUT_KEY not in cells[1]


# ------------------------------------------------------------------------------------------ replays
def _spectra(cid, subs):
    return {cid: {s: np.zeros(3) for s in subs}}


def test_a_replay_refuses_a_cell_the_a_to_g_rules_placed():
    from raman.imaging import nucleus_points as ncp
    from raman.analysis import point_positions as pp
    from raman.analysis import point_provenance as prov
    cell = dict(_cells()[0], **{pl.CELL_LAYOUT_KEY: pl.AG_LAYOUT_ID})
    rec = ncp.reconstruct_point_positions_detailed({1: cell}, _spectra(1, [0, 1, 6]), band_npts={0: 7},
                                                   cell_band={1: 0})
    assert rec.positions == {} and rec.refused_layout_ids == [1]
    # ...but what WAS recorded is used, and only that
    rec = ncp.reconstruct_point_positions_detailed({1: cell}, _spectra(1, [0, 1, 6]),
                                                   sample_points={1: {0: (5.0, 6.0), 1: (7.0, 8.0)}})
    assert rec.positions == {(1, 0): (5.0, 6.0), (1, 1): (7.0, 8.0)} and rec.refused_layout_ids == [1]
    res = pp.resolve_point_positions(point_spectra=_spectra(1, [0, 6]), mosaic_cells=[cell], band_npts={0: 7},
                                     cell_band={1: 0})
    assert res.positions == {} and res.layout_refused_ids == [1]
    assert "A–G rules placed" in res.refused and "unknown" in res.refused
    assert ncp._replay_points(cell, 7, None) == []
    from raman.imaging import nucleus_link as nl
    labels = np.zeros((H, W), np.int32)
    m, (r0, c0) = nl.cell_raster(cell, (H, W))
    labels[r0:r0 + m.shape[0], c0:c0 + m.shape[1]][m] = 1
    out = prov.provenance_from_cells(_spectra(1, [0, 1]), [cell], labels, nucleus_mask=_nucleus_mask())
    assert [p["xy"] for p in out["points"]] == [None, None], out["points"]
    plain = {k: v for k, v in cell.items() if k != pl.CELL_LAYOUT_KEY}
    out = prov.provenance_from_cells(_spectra(1, [0, 1]), [plain], labels, nucleus_mask=_nucleus_mask())
    assert all(p["xy"] is not None for p in out["points"]), "control: an unstamped cell is replayed"


def test_an_old_spread_session_replays_exactly_as_before():
    """The control: a cell with no layout stamp (every session exported before 2026-10-02) replays the
    spread sampler at the recorded points-per-cell, point for point."""
    from raman.imaging import nucleus_points as ncp
    from raman.imaging import cell_sampling as cs
    from raman.analysis import point_positions as pp
    cell = _cells()[0]
    want = cs.points_for_outline(cell["outline"], (cell["x"], cell["y"]), 5)
    rec = ncp.reconstruct_point_positions_detailed({1: cell}, _spectra(1, [0, 3]), band_npts={0: 5},
                                                   cell_band={1: 0})
    assert rec.positions == {(1, 0): tuple(map(float, want[0])), (1, 3): tuple(map(float, want[3]))}
    assert rec.refused_layout_ids == []
    res = pp.resolve_point_positions(point_spectra=_spectra(1, [0, 3]), mosaic_cells=[cell], band_npts={0: 5},
                                     cell_band={1: 0})
    assert res.sources == {1: "recomputed"} and res.layout_refused_ids == []


def test_the_acquired_point_overlay_draws_the_recorded_positions(tmp_path):
    """Fixed 2026-10-02: the overlay replayed every cell from the surviving-spectra count and never read
    the positions the export recorded."""
    from raman.session.pointlist_results import MergedResult
    from raman.targeting.test_export_unification import _StubWindow
    st = _stub_state(nucleus=False)
    cells = st["mosaic_cells"]
    cells[0][pl.CELL_LAYOUT_KEY] = pl.AG_LAYOUT_ID                         # cell 1: A–G, recorded
    cells[4][pl.CELL_LAYOUT_KEY] = pl.AG_LAYOUT_ID                         # cell 5: A–G, NOT recorded
    st["band_results"] = MergedResult(
        spectra=np.zeros((2, 3)), wavenumbers=np.arange(3.0), cell_ids=np.array([1, 5]), groups={},
        point_spectra={("cell", 1): {0: np.zeros(3), 6: np.zeros(3)}, ("cell", 5): {0: np.zeros(3)}},
        sample_points={1: {0: (78.0, 100.0), 6: (140.0, 99.0)}})
    win = _StubWindow(st, os.path.join(str(tmp_path), "x.csv"))
    drawn = win._acquired_points_disp()
    assert sorted((x, y) for x, y, _lab in drawn) == [(78.0, 100.0), (140.0, 99.0)], drawn


# ------------------------------------------------------------------------------------------ the cache
def test_the_cache_keeps_fixed_indices_through_a_save_and_reload():
    from raman.core import sample_pts_cache as spc
    cells = _cells()
    cache = {}
    pts = spc.cached_points(cache, cells[1], 7, lambda c, n: [(0, 1.0, 2.0), (2, 3.0, 4.0)], variant="v")
    assert pts == [(0, 1.0, 2.0), (2, 3.0, 4.0)]
    back = spc.deserialize(json.loads(json.dumps(spc.serialize(cache, 7, cells, variant="v"))), cells,
                           variant="v")
    assert back[7][2] == [(0, 1.0, 2.0), (2, 3.0, 4.0)]
    assert pl.indexed_points(back[7][2]) == [(0, 1.0, 2.0), (2, 3.0, 4.0)]
    assert pl.indexed_points([(5.0, 6.0), (7.0, 8.0)]) == [(0, 5.0, 6.0), (1, 7.0, 8.0)]
    assert spc.deserialize(spc.serialize(cache, 7, cells, variant="v"), cells, variant="w") == {}


def test_the_cache_variant_follows_the_nucleus_layer_the_parameters_and_the_qc_choice():
    from raman.imaging.cell_path_points import PathParams
    nm = _nucleus_mask()
    sig = pl.nucleus_signature(nm)
    base = pl.ag_variant(sig)
    nm2 = nm.copy()
    nm2[0, 0] = True
    assert pl.ag_variant(pl.nucleus_signature(nm2)) != base
    assert pl.ag_variant(sig, PathParams(min_spacing_rn=0.3)) != base
    assert pl.ag_variant(sig, include_failed=True) != base
    assert pl.ag_variant(sig, PathParams(n_points=3)) == base, "Points per Cell is the cache KEY, not the variant"


def test_choose_layout_names_why_the_a_to_g_rules_cannot_run():
    nm = _nucleus_mask()
    assert pl.choose_layout(nm, image_shape=(H, W)) == (pl.LAYOUT_AG, None)
    assert pl.choose_layout(None)[0] == pl.LAYOUT_SPREAD
    assert "empty" in pl.choose_layout(np.zeros((H, W), bool))[1]
    assert "frame" in pl.choose_layout(nm, image_shape=(H + 1, W))[1]
    assert "restored mosaic" in pl.choose_layout(nm, image_shape=(H, W), overview_factor=4)[1]


# ------------------------------------------------------------------------------------------ real data
A1_BF = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Bright Field 40x.tif")
A1_HOECHST = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Hoechst 40x.tif")
#: The app's own measurements of these files (Find Wells; Auto-Align), as test_nucleus_seeded_real fixes them.
A1_WELL = {"kind": "circle", "cx": 5399.143, "cy": 5464.600, "r": 5192.230}
A1_ROI = (206, 272, 10386, 10385)
A1_OFFSET = (-41, -40)


@pytest.fixture(scope="module")
def a1():
    """Herb's real Well A1 (Keyence 40x): the whole well segmented nucleus-seeded, exactly as the app does,
    then A–G placed by the adapter with the well's circle. ``(cells, nucleus mask, store)``."""
    if not (os.path.exists(A1_BF) and os.path.exists(A1_HOECHST)):
        pytest.skip("Herb's Well A1 files are not on this machine")
    import tifffile
    from raman.imaging import fl_channels, fl_slots
    from raman.imaging.nucleus_seeded import segment_nucleus_seeded_regions
    bf = tifffile.imread(A1_BF).astype(np.float32)
    blue = np.ascontiguousarray(tifffile.imread(A1_HOECHST)[..., 2])
    stain = fl_slots.shift_plane_to_bf(fl_channels.resample_fl_to_bf(blue, bf.shape), A1_OFFSET)
    del blue
    nout = {}
    cells = segment_nucleus_seeded_regions(bf, stain, {"A1": A1_ROI}, shapes={"A1": A1_WELL}, nuclei_out=nout)
    shape = bf.shape
    del bf, stain
    nm = nout["mask"]
    assert nm.shape == shape
    wells = pl.well_circles_for_cells(cells, {"A1": A1_ROI}, {"A1": A1_WELL})
    return cells, nm, pl.place_ag(cells, nm, wells=wells)


def test_real_a1_points_land_in_their_own_cell_and_nucleus(a1):
    """Every point of every placed real cell, labelled by the app's own nuclear/cytoplasm rule
    (``nucleus_points.label_points``, the cell's OWN nucleus): A, C, D nuclear, B, E, F, G cytoplasm, for
    every point that passed QC. A row/column swap, a frame offset or a neighbour's nucleus fails it."""
    from raman.imaging import nucleus_points as ncp
    cells, nm, store = a1
    placed = [a for a in store.values() if not a.skip_reason]
    assert len(store) == len(cells) and len(placed) > 0.8 * len(cells), (len(placed), len(cells))
    pos, want = {}, {}
    for a in placed:
        for k, rec in a.points.items():
            if not rec["failed"]:
                pos[(a.cell_id, "ABCDEFG".index(k))] = a.xy(k)
                want[(a.cell_id, "ABCDEFG".index(k))] = "nuclear" if k in "ACD" else "cytoplasm"
    got = ncp.label_points(pos, nm, cells=cells)
    bad = [k for k in pos if got[k] != want[k]]
    assert len(pos) > 2000 and not bad, f"{len(bad)} of {len(pos)} points mislabelled, e.g. {bad[:5]}"


def test_real_a1_cells_at_the_wall_are_skipped_and_only_those(a1):
    """The wall band, not the physical circle (Herb's decision 4): every 'touches ... well wall' cell
    reaches beyond r * (1 - WALL_BAND_FRAC), and no placed cell does."""
    from raman.imaging.nucleus_seeded import WALL_BAND_FRAC
    cells, nm, store = a1
    rin = A1_WELL["r"] * (1 - WALL_BAND_FRAC)
    by_id = {int(c["id"]): c for c in cells}

    def reach(cid):
        p = np.asarray(by_id[cid]["outline"], float)
        return float(np.hypot(p[:, 0] - A1_WELL["cx"], p[:, 1] - A1_WELL["cy"]).max())

    wall = [cid for cid, a in store.items() if a.skip_reason == "touches the well wall"]
    assert wall and all(reach(c) > rin - 2 for c in wall), [(c, reach(c)) for c in wall if reach(c) <= rin - 2]
    placed = [cid for cid, a in store.items() if a.skip_reason is None]
    assert all(reach(c) < rin + 1 for c in placed)
    reasons = {a.skip_reason for a in store.values() if a.skip_reason}
    assert reasons <= {"touches the well wall", "touches the image border"}, reasons


# ------------------------------------------------------------------------------------------ the session
@pytest.fixture(scope="module")
def _app():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _restore(display, cells):
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QCheckBox
    from raman.core.app_state import AppState
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = AppState()
    ns._state["mosaic_cells"] = cells
    ns._chk_include_failed_pts = QCheckBox()
    ns._chk_include_failed_pts.setChecked(True)          # the previously-open session's tick
    ns._sample_points_variant = lambda: None
    SessionMixin._restore_display(ns, {}, {"display": display}, [], "x.zip")
    return ns


def test_reopening_a_session_restores_the_layout_record_stamps_its_cells_and_the_qc_choice(_app):
    rec = pl.record_export({}, {"design": pl.AG_LAYOUT_ID, "layout": pl.LAYOUT_AG}, [1])
    cells = [{"id": 1, "x": 1.0, "y": 1.0}, {"id": 2, "x": 2.0, "y": 2.0}]
    ns = _restore({"exported_point_layout": rec, "points_include_failed": True,
                   "exported_point_px": {"c1_p0": [5.0, 6.0]}}, cells)
    assert ns._state["exported_point_layout"] == rec
    assert ns._state["exported_point_px"] == {"c1_p0": (5.0, 6.0)}
    assert [c.get(pl.CELL_LAYOUT_KEY) for c in ns._state["mosaic_cells"]] == [pl.AG_LAYOUT_ID, None]
    assert ns._chk_include_failed_pts.isChecked() is True


def test_an_older_session_reopens_unstamped_and_with_the_qc_box_off(_app):
    """A session saved before 2026-10-02 carries neither key: its cells replay exactly as before, and the
    previously-open session's tick does not carry over."""
    cells = [{"id": 1, "x": 1.0, "y": 1.0, pl.CELL_LAYOUT_KEY: pl.AG_LAYOUT_ID}]
    ns = _restore({"exported_point_px": {"c1_p0": [5.0, 6.0]}}, cells)
    assert ns._state["exported_point_layout"] == {}
    assert pl.CELL_LAYOUT_KEY not in ns._state["mosaic_cells"][0]
    assert ns._chk_include_failed_pts.isChecked() is False


def test_the_session_save_writes_the_layout_record_and_the_qc_choice_beside_the_positions():
    """Static: the display block that carries ``exported_point_px`` carries the two new keys too (the save
    builds it inline in ``_save_session``; its writer is not callable on its own)."""
    import ast
    import inspect
    from raman.targeting import targeting_session
    tree = ast.parse(inspect.getsource(targeting_session))
    blocks = [{k.value for k in node.keys if isinstance(k, ast.Constant)} for node in ast.walk(tree)
              if isinstance(node, ast.Dict)
              and any(isinstance(k, ast.Constant) and k.value == "exported_point_px" for k in node.keys)]
    assert blocks and all({"exported_point_layout", "points_include_failed", "exported_point_seg"} <= b
                          for b in blocks), blocks


def test_a_spread_session_opened_after_an_a_to_g_one_keeps_its_points_per_cell(_app):
    """The limit is 1–7 while an A–G session is open; the next session's saved 10 is restored before its
    nucleus layer is known, so it must not be clamped by the previous session's limit."""
    from unittest.mock import MagicMock
    from qtpy.QtWidgets import QSpinBox
    from raman.targeting.targeting_session import SessionMixin
    ns = MagicMock()
    ns._state = {}
    ns._pts_per_cell_spin = QSpinBox()
    ns._pts_per_cell_spin.setRange(1, pl.AG_MAX_POINTS)        # the A–G session's limit
    ns._pts_per_cell_spin.setValue(5)
    SessionMixin._restore_params(ns, {}, {"points_per_cell": 10}, [], "x.zip")
    assert ns._pts_per_cell_spin.value() == 10
