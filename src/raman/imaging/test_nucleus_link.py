"""The cell <-> nucleus link (``cell["nucleus"]``, :mod:`raman.imaging.nucleus_link`, 2026-10-02).

Small constructed cases for the rules (a sliver of a neighbour's nucleus is not a second nucleus; two real
nuclei are; a nucleus edit re-derives only the cells it touches), the real writers and readers for the
``nucleus`` column, the per-well translation, and the nuc/cyt labelling that now asks for the cell's OWN
nucleus. Whose nucleus a piece is (judged against the other cells, review 2026-10-02) is checked on
Save_Session_23's own cells 107 / 112 / 806 when that session is on disk, and on a constructed copy of
their geometry always. The real Well A1 check (every cell's record is its own seed, exactly) is in
``test_nucleus_seeded_real``.
"""
import csv
import io
import json
import os
import zipfile

import numpy as np
import pytest

from raman.imaging import nucleus_link as nl
from raman.imaging import nucleus_points as ncp


def _square(x0, y0, x1, y1):
    """A cell outline: the rectangle whose pixel CENTRES run from (x0, y0) to (x1, y1) inclusive, as the
    outline tracer draws it (half a pixel outside them)."""
    return [[x0 - 0.5, y0 - 0.5], [x1 + 0.5, y0 - 0.5], [x1 + 0.5, y1 + 0.5], [x0 - 0.5, y1 + 0.5]]


def _scene():
    """Three cells in a 60 x 100 frame and the nucleus mask:

    * cell 1 (x 0..39): its own 12 x 12 nucleus, plus a 3 x 2 sliver of cell 2's nucleus that the mask
      runs across the shared border (x 38..39) — 6 px, 4% of its own: not a second nucleus;
    * cell 2 (x 40..59): the rest of that neighbour nucleus (10 x 12);
    * cell 3 (x 60..99): two separate nuclei (10 x 10 and 8 x 8) — n_components 2;
    * cell 4 (a small box at the bottom of cell 3's column, y 50..58): no nucleus.
    """
    nm = np.zeros((60, 100), bool)
    nm[10:22, 10:22] = True                   # cell 1's nucleus, 144 px
    nm[20:30, 40:52] = True                   # cell 2's nucleus (120 px) ...
    nm[24:27, 38:40] = True                   # ... running 2 px into cell 1 (6 px)
    nm[5:15, 65:75] = True                    # cell 3, nucleus a (100 px)
    nm[30:38, 85:93] = True                   # cell 3, nucleus b (64 px)
    cells = [{"id": 1, "x": 20.0, "y": 25.0, "outline": _square(0, 0, 39, 49)},
             {"id": 2, "x": 50.0, "y": 25.0, "outline": _square(40, 0, 59, 49)},
             {"id": 3, "x": 80.0, "y": 25.0, "outline": _square(60, 0, 99, 49)},
             {"id": 4, "x": 80.0, "y": 54.0, "outline": _square(60, 50, 99, 58)}]
    return cells, nm


# ---------------------------------------------------------------- the rasterisation
def test_fill_polygon_is_exactly_rasterize_cell():
    """The fast fill must give the very pixels ``shape_descriptors.rasterize_cell`` gives — vertices on
    pixel centres, on half pixels, fractional, concave and self-crossing, near and far from the origin."""
    from raman.imaging.shape_descriptors import rasterize_cell
    rng = np.random.default_rng(7)
    rings = [np.asarray(_square(0, 0, 9, 4), float), np.array([[1, 1], [1, 4], [4, 4], [4, 1]], float),
             np.array([[1, 2], [7, 1], [4, 8]], float), np.array([[0, 0], [10, 0], [5, 5], [10, 10], [0, 10]], float)]
    for i in range(600):
        n = int(rng.integers(3, 30))
        kind = i % 5
        if kind == 0:
            p = rng.integers(0, 20, (n, 2)).astype(float)
        elif kind == 1:
            p = rng.integers(0, 40, (n, 2)) / 2.0
        elif kind == 2:
            p = np.round(rng.uniform(0, 20, (n, 2)), 2)
        elif kind == 3:
            t = np.sort(rng.uniform(0, 2 * np.pi, n))
            r = rng.uniform(3, 10, n)
            p = np.round(np.c_[10 + r * np.cos(t), 10 + r * np.sin(t)] * 2) / 2
        else:
            p = rng.uniform(0, 30, (n, 2)) + float(rng.integers(0, 9000))
        rings.append(p)
    for p in rings:
        want, (x0, y0) = rasterize_cell(p)
        assert np.array_equal(nl.fill_polygon(p[:, 0] - x0, p[:, 1] - y0, *want.shape), want), p.tolist()
        if x0 >= 0 and y0 >= 0:                       # in frame: cell_raster is rasterize_cell, origin too
            got, (r0, c0) = nl.cell_raster({"outline": p.tolist()}, (100_000, 100_000))
            assert (r0, c0) == (y0, x0) and np.array_equal(got, want), p.tolist()


def test_cell_raster_clips_an_outline_running_off_the_frame():
    m, (r0, c0) = nl.cell_raster({"outline": _square(-5, -3, 4, 6)}, (50, 50))
    assert (r0, c0) == (0, 0) and m.shape == (10, 8) and m[:7, :5].all() and int(m.sum()) == 35


# ---------------------------------------------------------------- deriving the link from the mask
def test_record_from_mask_reads_the_largest_piece_in_frame_coordinates():
    local = np.zeros((10, 12), bool)
    local[2:6, 3:9] = True                    # 24 px
    local[8, 0] = True                        # a 1 px speck: not a nucleus (under 10% of 24)
    rec = nl.record_from_mask(local, (100, 200))
    assert rec["area_px"] == 24 and rec["n_components"] == 1 and rec["source"] == "mask"
    assert rec["x"] == pytest.approx(200 + 5.5) and rec["y"] == pytest.approx(100 + 3.5)
    p = np.asarray(rec["outline"])
    assert p[:, 0].min() == pytest.approx(202.5) and p[:, 1].max() == pytest.approx(105.5)
    assert nl.record_from_mask(np.zeros((3, 3), bool), (0, 0)) is None


def test_link_nuclei_sliver_two_nuclei_and_none():
    cells, nm = _scene()
    got = nl.link_nuclei(cells, nm)
    one, two, three, four = cells
    assert one["nucleus"]["area_px"] == 144 and one["nucleus"]["n_components"] == 1, \
        "a 6 px sliver of the neighbour's nucleus counted as a second nucleus"
    assert one["nucleus"]["x"] == pytest.approx(15.5) and one["nucleus"]["y"] == pytest.approx(15.5)
    assert two["nucleus"]["area_px"] == 10 * 12 and two["nucleus"]["n_components"] == 1
    assert three["nucleus"]["n_components"] == 2 and three["nucleus"]["area_px"] == 100
    assert "nucleus" not in four
    assert got == {"derived": 3, "dropped": 0, "kept": 0, "skipped": 0, "ceded": 1}   # cell 1's sliver
    four["nucleus"] = {"x": 1.0, "y": 1.0, "area_px": 5, "n_components": 1, "source": "mask"}
    nl.link_nuclei(cells, nm)
    assert "nucleus" not in four, "a stale record on a cell with no nucleus pixel was kept"


def test_link_nuclei_keeps_an_exact_seeded_record_unless_told_its_pixels_changed():
    cells, nm = _scene()
    exact = {"x": 15.5, "y": 15.5, "area_px": 144, "outline": [[9.5, 9.5], [21.5, 9.5], [21.5, 21.5]],
             "n_components": 1, "source": "seeded"}
    cells[0]["nucleus"] = dict(exact)
    nl.link_nuclei(cells, nm)
    assert cells[0]["nucleus"] == exact, "an exact seeded record was re-derived with nothing changed"
    nl.link_nuclei(cells, nm)
    nm2 = nm.copy()
    nm2[30:38, 85:93] = False                 # cell 3's second nucleus is deleted
    nl.link_nuclei(cells, nm2, only_ids=[3, 4])
    assert cells[2]["nucleus"]["n_components"] == 1 and cells[2]["nucleus"]["area_px"] == 100
    assert cells[0]["nucleus"] == exact, "a cell outside only_ids was touched"
    cells[0]["nucleus"]["area_px"] = 1                  # told that its pixels changed: re-derived
    nl.link_nuclei(cells, nm2, only_ids=[1])
    assert cells[0]["nucleus"]["area_px"] == 144 and cells[0]["nucleus"]["source"] == "mask"


def test_a_nucleus_edit_re_derives_only_the_cells_it_touches():
    cells, nm = _scene()
    nl.link_nuclei(cells, nm)
    cells[2]["nucleus"]["source"] = "seeded"            # cell 3's record is the exact one
    before = dict(cells[2]["nucleus"])
    changed = np.zeros_like(nm)
    changed[40:46, 5:11] = True                         # a nucleus drawn inside cell 1 only
    nm2 = nm | changed
    assert nl.touched_ids(cells, changed) == {1}
    nl.link_nuclei(cells, nm2, only_ids=nl.touched_ids(cells, changed))
    assert cells[0]["nucleus"]["n_components"] == 2
    assert cells[2]["nucleus"] == before
    assert nl.touched_ids(cells, np.zeros_like(nm)) == set()


# ---------------------------------------------------------------- the cell's own nucleus
def test_own_nucleus_mask_is_the_cells_own_not_the_neighbours_sliver():
    cells, nm = _scene()
    nl.link_nuclei(cells, nm)
    own, (r0, c0) = nl.own_nucleus_mask(cells[0], nm)
    assert int(own.sum()) == 144 and own[15 - r0, 15 - c0] and not own[25 - r0, 39 - c0]
    three, (r3, c3) = nl.own_nucleus_mask(cells[2], nm)
    assert int(three.sum()) == 164, "a two-nucleus cell must own both nuclei"
    assert nl.own_nucleus_mask(cells[3], nm) is None


def test_own_nucleus_mask_follows_the_record_not_the_size():
    """The record names the nucleus — here the SMALLER piece, which a 'largest piece' rule would miss."""
    cells, nm = _scene()
    cell = dict(cells[2])
    cell["nucleus"] = nl.record_from_mask(nm[30:38, 85:93], (30, 85))      # nucleus b, 64 px
    cell["nucleus"]["n_components"] = 1
    own, (r0, c0) = nl.own_nucleus_mask(cell, nm)
    assert int(own.sum()) == 64 and own[33 - r0, 88 - c0]
    no_rec = dict(cells[2])
    no_rec.pop("nucleus", None)
    own, _o = nl.own_nucleus_mask(no_rec, nm)
    assert int(own.sum()) == 100, "with no record the largest piece is the nucleus"


def test_label_points_uses_the_cells_own_nucleus():
    """Herb, 2026-10-02: a point in a NEIGHBOUR's nucleus is cytoplasm of its own cell. A cell with no
    stored record is judged on the spot from the mask, exactly as the link would judge it — never "any
    nucleus is yours" (review 2026-10-02). Without ``cells`` the old rule — any nucleus pixel — stands."""
    cells, nm = _scene()
    nl.link_nuclei(cells, nm)
    pos = {(1, 0): (15.0, 15.0),       # own nucleus
           (1, 1): (39.0, 25.0),       # the neighbour's sliver, inside cell 1's outline
           (1, 2): (30.0, 40.0),       # cytoplasm
           (3, 0): (88.0, 33.0)}       # cell 3's second nucleus
    old = ncp.label_points(pos, nm)
    new = ncp.label_points(pos, nm, cells=cells)
    assert old[(1, 1)] == "nuclear" and new[(1, 1)] == "cytoplasm"
    assert all(new[k] == old[k] for k in pos if k != (1, 1))
    assert new[(1, 0)] == "nuclear" and new[(3, 0)] == "nuclear" and new[(1, 2)] == "cytoplasm"
    unlinked = [dict(c) for c in cells]
    unlinked[0].pop("nucleus")
    assert ncp.label_points(pos, nm, cells={int(c["id"]): c for c in unlinked}) == new
    assert ncp.label_points(pos, nm, cells=[{"id": 1, "x": 1.0, "y": 1.0}] + unlinked[1:])[(1, 1)] ==         "nuclear", "a cell with no usable outline keeps the any-nucleus rule"


# ---------------------------------------------------------------- persistence
def test_encode_decode_round_trip_and_bad_input():
    rec = {"x": 15.123456, "y": 2.5, "area_px": 144, "outline": [[1.234567, 2.0], [3.0, 4.0], [5.0, 6.0]],
           "n_components": 2, "source": "seeded"}
    back = nl.decode(nl.encode(rec))
    assert back["x"] == 15.12 and back["outline"][0] == [1.23, 2.0] and back["area_px"] == 144
    assert back["n_components"] == 2 and back["source"] == "seeded"
    assert nl.encode(None) == "" and nl.decode("") is None and nl.decode("{not json") is None
    assert nl.decode('{"x": 1}') is None


def _linked_cells():
    cells, nm = _scene()
    nl.link_nuclei(cells, nm)
    cells[0]["nucleus"]["source"] = "seeded"
    for c in cells:
        c["area_px"] = 100
    return cells


def test_the_nucleus_column_survives_the_real_writer_and_reader(tmp_path):
    """slide_bundle._cells_csv (the slide-cut well's writer, sharing CELL_COLUMNS and the column helper with
    the live save) -> session_io.read_session, and view_repair.bundle_cells, as a reopen reads them."""
    from raman.session import session_io, slide_bundle, view_repair
    cells = _linked_cells()
    text = slide_bundle._cells_csv(cells)
    assert next(csv.reader(io.StringIO(text)))[-1] == "nucleus"
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE-BF-BYTES")
    out = tmp_path / "session.zip"
    session_io.write_session_zip({
        "zip_path": str(out),
        "manifest": {"schema_version": slide_bundle._SCHEMA_VERSION,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "mosaic_cells_csv": text})
    bundle = session_io.read_session(
        str(out), read_bf_arrays=lambda _p: {"bf_img": np.zeros((2, 2))},
        read_fl_arrays=lambda *a, **k: None, exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    assert bundle["cells_nucleus_column"] is True
    for got in (bundle["cells"], view_repair.bundle_cells(str(out))):
        for c, b in zip(cells, got):
            if "nucleus" not in c:
                assert "nucleus" not in b
                continue
            n, m = c["nucleus"], b["nucleus"]
            assert (m["area_px"], m["n_components"], m["source"]) == (n["area_px"], n["n_components"],
                                                                        n["source"])
            assert m["x"] == pytest.approx(n["x"], abs=0.005) and m["y"] == pytest.approx(n["y"], abs=0.005)
            assert np.allclose(m["outline"], n["outline"], atol=0.005)


def _old_table(cells):
    """The cells table as written before the ``nucleus`` column existed (2026-10-02)."""
    from raman.session import slide_bundle
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(slide_bundle.CELL_COLUMNS[:-1])
    for c in cells:
        w.writerow([c["id"], f"{c['x']:.1f}", f"{c['y']:.1f}", 100, json.dumps(c["outline"]), "false", "", "",
                    "", "auto", "", "", ""])
    return buf.getvalue()


def _reopen(tmp_path, text, nucleus_mask=None):
    from raman.session import session_io, slide_bundle
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE")
    out = tmp_path / "old.zip"
    session_io.write_session_zip({
        "zip_path": str(out),
        "manifest": {"schema_version": slide_bundle._SCHEMA_VERSION,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png", "mosaic_cells_csv": text, "nucleus_mask": nucleus_mask})
    return session_io.read_session(
        str(out), read_bf_arrays=lambda _p: {"bf_img": np.zeros((2, 2))},
        read_fl_arrays=lambda *a, **k: None, exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")


def test_an_older_table_reads_unchanged_and_gets_its_link_once_from_the_saved_mask(tmp_path):
    """No column: without a nucleus mask the cells read exactly as before; with one, the reader derives the
    link once (off the UI thread) and says so — the same records the mask gives today."""
    from raman.analysis.calibration import session_probe
    cells, nm = _scene()
    text = _old_table(cells)
    (tmp_path / "a").mkdir()
    bundle = _reopen(tmp_path / "a", text)
    assert bundle["cells_nucleus_column"] is False and not bundle.get("cells_nucleus_derived")
    assert not any("nucleus" in c for c in bundle["cells"])
    assert not session_probe._has_nucleus_column(text)
    assert not any("nucleus" in c for c in session_probe._cells_from_csv(text))
    (tmp_path / "b").mkdir()
    bundle = _reopen(tmp_path / "b", text, nucleus_mask=nm)
    nl.link_nuclei(cells, nm)
    assert bundle["cells_nucleus_derived"] is True
    assert [c.get("nucleus") for c in bundle["cells"]] == [c.get("nucleus") for c in cells]


def test_the_probe_reads_the_column():
    from raman.analysis.calibration import session_probe
    from raman.session import slide_bundle
    cells = _linked_cells()
    text = slide_bundle._cells_csv(cells)
    got = session_probe._cells_from_csv(text)
    assert session_probe._has_nucleus_column(text)
    assert got[0]["nucleus"]["source"] == "seeded" and got[2]["nucleus"]["n_components"] == 2
    assert "nucleus" not in got[3]


def test_a_translated_cell_carries_its_nucleus_with_it():
    """Per-well bundles and per-well segmentations move cells by the region origin; the nucleus must move
    with them, as a copy (the slide's own cells are shared with the whole-slide export)."""
    from raman.session.capture_split import _translated_cell, combine_region_segmentations
    cell = _linked_cells()[0]
    orig = {k: (dict(v) if isinstance(v, dict) else v) for k, v in cell.items()}
    moved = _translated_cell(cell, 100.0, 40.0)
    assert moved["nucleus"]["x"] == pytest.approx(cell["nucleus"]["x"] - 100.0)
    assert moved["nucleus"]["y"] == pytest.approx(cell["nucleus"]["y"] - 40.0)
    assert np.allclose(np.asarray(moved["nucleus"]["outline"]),
                       np.asarray(cell["nucleus"]["outline"]) - [100.0, 40.0])
    assert moved["nucleus"]["area_px"] == cell["nucleus"]["area_px"]
    assert cell == orig and moved["nucleus"] is not cell["nucleus"], "the parent-frame cell was moved"
    back = combine_region_segmentations({"A1": (100, 40, 50, 50)}, {"A1": [moved]})[0]
    assert back["nucleus"]["x"] == pytest.approx(cell["nucleus"]["x"])
    assert np.allclose(back["nucleus"]["outline"], cell["nucleus"]["outline"])


# ---------------------------------------------------------------- the app's hooks
def _seg_ns(cells, nm):
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells, "nucleus_mask": nm}
    return ns


def test_the_app_relinks_only_touched_cells_and_derives_older_sessions_once():
    from raman.targeting.targeting_segmentation import SegmentationMixin
    from raman.targeting.targeting_session import SessionMixin
    cells, nm = _scene()
    nl.link_nuclei(cells, nm)
    cells[0]["nucleus"]["source"] = "seeded"
    before = dict(cells[0]["nucleus"])
    nm2 = nm.copy()
    nm2[5:15, 65:75] = False                      # a nucleus deleted from cell 3
    nm2[30:38, 85:93] = False                     # ... and the other one
    ns = _seg_ns(cells, nm2)
    SegmentationMixin._relink_nuclei(ns, changed=nm ^ nm2)
    assert "nucleus" not in cells[2] and cells[0]["nucleus"] == before
    # a whole new layer (aiSEGcell): every cell re-derived, the seeded record included
    SegmentationMixin._relink_nuclei(ns, only_ids=[1, 2, 3, 4])
    assert cells[0]["nucleus"]["source"] == "mask"
    # a worker's links installed; a cell redrawn while it ran is re-derived from its new outline instead
    fresh, nm = _scene()
    snap = [{"id": int(c["id"]), "outline": c["outline"]} for c in fresh]
    nl.link_nuclei(snap, nm, only_ids=[1, 2, 3, 4])
    fresh[2]["outline"] = _square(60, 0, 79, 49)          # cell 3 redrawn: only nucleus a now
    fresh[3]["nucleus"] = {"x": 0.0, "y": 0.0, "area_px": 1, "n_components": 1, "source": "mask"}
    SegmentationMixin._apply_nucleus_links(_seg_ns(fresh, nm), snap)
    assert fresh[0]["nucleus"] == snap[0]["nucleus"] and "nucleus" not in fresh[3]
    ns = _seg_ns(fresh, nm)
    SegmentationMixin._apply_nucleus_links(ns, snap)
    ns._relink_nuclei.assert_called_once_with(only_ids=[3], around=[])
    # an older session's table: derived once from the restored mask; a table WITH the column is left alone
    fresh, nm = _scene()
    ns = _seg_ns(fresh, nm)
    SessionMixin._link_nuclei_of_older_session(ns, {"cells_nucleus_column": True})
    assert not any("nucleus" in c for c in fresh)
    SessionMixin._link_nuclei_of_older_session(ns, {"cells_nucleus_column": False})
    assert [("nucleus" in c) for c in fresh] == [True, True, True, False]


# ---------------------------------------------------------------- whose nucleus a piece is (review 2026-10-02)
def _pair(with_b=True):
    """Save_Session_23's cells 107 and 112, constructed: cell A (x 0..29) holds a 3 x 3 = 9 px corner of a
    nucleus whose other 256 px (16 x 16) lie in cell B (x 30..59) — and no other nucleus pixel. ``with_b``
    False: no cell B, so the rest of that nucleus lies on glass, outside every outline (S23 cell 806's
    case: 18 px of a 368 px nucleus no other cell holds)."""
    nm = np.zeros((40, 70), bool)
    nm[10:26, 30:46] = True                   # 256 px in B
    nm[10:13, 27:30] = True                   # 9 px running into A
    a = {"id": 107, "x": 15.0, "y": 20.0, "outline": _square(0, 0, 29, 39)}
    b = {"id": 112, "x": 45.0, "y": 20.0, "outline": _square(30, 0, 59, 39)}
    return ([a, b] if with_b else [a]), nm


def test_a_sliver_of_a_neighbours_nucleus_is_not_the_cells_nucleus():
    cells, nm = _pair()
    got = nl.link_nuclei(cells, nm)
    a, b = cells
    assert "nucleus" not in a, "cell A was given its neighbour's nucleus as its own (S23 cell 107)"
    assert (b["nucleus"]["area_px"], b["nucleus"]["n_components"]) == (256, 1)
    assert got["ceded"] == 1 and got["derived"] == 1
    assert nl.own_nucleus_mask(a, nm, cells=cells) is None
    assert int(nl.own_nucleus_mask(a, nm)[0].sum()) == 9, "without the cells nothing can be judged"
    a["nucleus"] = {"x": 1.0, "y": 1.0, "area_px": 1, "n_components": 1, "source": "mask"}
    nl.link_nuclei(cells, nm, only_ids=[107])            # re-deriving A alone still asks B
    assert "nucleus" not in a and b["nucleus"]["area_px"] == 256


def test_a_nucleus_whose_rest_lies_outside_every_cell_stays_with_the_cell():
    cells, nm = _pair(with_b=False)
    nl.link_nuclei(cells, nm)
    assert (cells[0]["nucleus"]["area_px"], cells[0]["nucleus"]["n_components"]) == (9, 1)


def test_two_cells_holding_a_nucleus_equally_both_keep_it():
    """S23 cells 65 and 364 have identical outlines; picking one is not the link's job."""
    nm = np.zeros((30, 30), bool)
    nm[10:20, 10:20] = True
    cells = [{"id": 65, "x": 15.0, "y": 15.0, "outline": _square(2, 2, 27, 27)},
             {"id": 364, "x": 15.0, "y": 15.0, "outline": _square(2, 2, 27, 27)}]
    nl.link_nuclei(cells, nm)
    assert [c["nucleus"]["area_px"] for c in cells] == [100, 100]


def test_a_nucleus_split_evenly_by_a_border_stays_with_both_cells():
    nm = np.zeros((30, 40), bool)
    nm[10:20, 15:25] = True                   # 50 px either side of x = 19.5
    cells = [{"id": 1, "x": 10.0, "y": 15.0, "outline": _square(0, 0, 19, 29)},
             {"id": 2, "x": 30.0, "y": 15.0, "outline": _square(20, 0, 39, 29)}]
    nl.link_nuclei(cells, nm)
    assert [c["nucleus"]["area_px"] for c in cells] == [50, 50]


def test_the_whole_nucleus_is_measured_even_far_beyond_the_cell():
    """The neighbour's nucleus runs a long way past the sliver cell's own box: its holder is judged on the
    WHOLE nucleus (the window it is labelled in grows), not on the part near the sliver."""
    nm = np.zeros((20, 200), bool)
    nm[8:11, 26:30] = True                    # 12 px in A (x 0..29)
    nm[8:11, 30:190] = True                   # 480 px in B (x 30..199), only 9 px of them near A
    a = {"id": 1, "x": 15.0, "y": 10.0, "outline": _square(0, 0, 29, 19)}
    b = {"id": 2, "x": 115.0, "y": 10.0, "outline": _square(30, 0, 199, 19)}
    nl.link_nuclei([a, b], nm)
    assert "nucleus" not in a and b["nucleus"]["area_px"] == 480


def test_a_neighbours_large_piece_is_not_a_second_nucleus():
    """S23: 22 two-nucleus cells counted a piece of a neighbour's nucleus (over 10% of their own) as their
    second nucleus. It is neither counted nor added to the cell's own nucleus pixels."""
    nm = np.zeros((40, 70), bool)
    nm[5:15, 5:15] = True                     # C's own nucleus, 100 px
    nm[20:30, 24:30] = True                   # 60 px of D's nucleus inside C ...
    nm[20:30, 30:42] = True                   # ... whose 120 px are in D
    c = {"id": 1, "x": 15.0, "y": 20.0, "outline": _square(0, 0, 29, 39)}
    d = {"id": 2, "x": 45.0, "y": 20.0, "outline": _square(30, 0, 59, 39)}
    nl.link_nuclei([c, d], nm)
    assert (c["nucleus"]["area_px"], c["nucleus"]["n_components"]) == (100, 1)
    assert (d["nucleus"]["area_px"], d["nucleus"]["n_components"]) == (120, 1)
    c["nucleus"]["n_components"] = 2                     # a record saved by the first version
    own, _o = nl.own_nucleus_mask(c, nm, cells=[c, d])
    assert int(own.sum()) == 100, "a neighbour's piece was added as the cell's second nucleus"
    assert int(nl.own_nucleus_mask(c, nm)[0].sum()) == 160, "without the cells every piece counts"


def test_an_edit_re_judges_every_cell_sharing_the_nucleus():
    """A nucleus drawn in A against its sliver makes A the nucleus's main holder: B — none of whose pixels
    changed — must give it up, so the edit re-derives every cell holding part of the edited nucleus."""
    cells, nm = _pair()
    nl.link_nuclei(cells, nm)
    changed = np.zeros_like(nm)
    changed[10:31, 10:30] = True                         # 420 px in A, the sliver among them
    changed &= ~nm
    nm2 = nm | changed
    assert nl.touched_ids(cells, changed) == {107}
    ids = nl.touched_ids(cells, changed, nucleus_mask=nm2)
    assert ids == {107, 112}
    nl.link_nuclei(cells, nm2, only_ids=ids)
    assert cells[0]["nucleus"]["area_px"] == 420 and "nucleus" not in cells[1]


def test_deleting_or_redrawing_a_cell_re_judges_its_neighbours():
    """The app's cell-edit resync: what the edit took away (the deleted cell's outline) is part of the
    region whose nuclei are re-judged, so the sliver's cell gets the nucleus once its owner is gone."""
    from raman.targeting.targeting_segmentation import SegmentationMixin
    cells, nm = _pair()
    nl.link_nuclei(cells, nm)
    a, b = cells
    cells.remove(b)                                      # cell 112 deleted
    SegmentationMixin._relink_nuclei(_seg_ns(cells, nm), around=[b["outline"]])
    assert a["nucleus"]["area_px"] == 9
    cells.append(b)                                      # ... and drawn again
    SegmentationMixin._relink_nuclei(_seg_ns(cells, nm), only_ids=[112], around=[])
    assert "nucleus" not in a and b["nucleus"]["area_px"] == 256


def test_an_anucleate_cell_never_borrows_a_neighbours_nucleus_for_its_points():
    """Review 2026-10-02: a recorded XY left outside an outline that was then redrawn smaller (or an old
    single-point export's raw centroid) sits in a neighbour's nucleus. Its cell has no nucleus of its own,
    so the point is cytoplasm — and the cell is not paired against the neighbour's nucleus."""
    nm = np.zeros((60, 120), bool)
    nm[20:40, 30:50] = True                              # cell 1's nucleus
    c1 = {"id": 1, "x": 25.0, "y": 30.0, "outline": _square(5, 5, 50, 55)}
    c2 = {"id": 2, "x": 80.0, "y": 30.0, "outline": _square(51, 5, 110, 55)}
    nl.link_nuclei([c1, c2], nm)
    assert "nucleus" not in c2
    pos = {(1, 0): (40.0, 30.0), (1, 1): (15.0, 15.0), (2, 0): (80.0, 30.0), (2, 1): (47.0, 30.0)}
    labels = ncp.label_points(pos, nm, cells=[c1, c2])
    assert labels[(2, 1)] == "cytoplasm" and labels[(1, 0)] == "nuclear"
    assert ncp.label_points(pos, nm)[(2, 1)] == "nuclear"          # what the any-nucleus rule said
    spec = {1: {0: np.full(3, 100.0), 1: np.full(3, 1.0)}, 2: {0: np.full(3, 2.0), 1: np.full(3, 100.0)}}
    _d, paired, _n = ncp.paired_cell_deltas(spec, labels)
    assert paired == [1]


_S23 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "data", "targeting",
                    "sessions", "Save_Session_23_Date_7_20_26.zip")


@pytest.mark.skipif(not os.path.exists(_S23), reason="Save_Session_23 is not on this machine")
def test_save_session_23_cells_107_112_806():
    """The real geometry the review found (aiSEGcell mask, a table from before the link was stored): cell
    107 held 9 px of a 263 px nucleus whose other 256 px are cell 112's, and was given that sliver as its
    one nucleus; cell 806 holds 18 px of a 368 px nucleus no other cell holds, and keeps it. Only these
    three are re-derived, against all 6,422 cells."""
    from raman.analysis.calibration.session_probe import _cells_from_csv
    with zipfile.ZipFile(_S23) as z:
        nm = np.load(io.BytesIO(z.read("nucleus_mask.npz")))["nucleus_mask"].astype(bool)
        cells = _cells_from_csv(z.read("mosaic_cells.csv").decode())
    by_id = {int(c["id"]): c for c in cells}
    nl.link_nuclei(cells, nm, only_ids=[107, 112, 806])
    assert "nucleus" not in by_id[107]
    assert (by_id[112]["nucleus"]["area_px"], by_id[112]["nucleus"]["n_components"]) == (256, 1)
    assert (by_id[806]["nucleus"]["area_px"], by_id[806]["nucleus"]["n_components"]) == (18, 1)


# ---------------------------------------------------------------- the link after a segmentation run
def test_a_cellpose_run_is_linked_on_the_worker_and_relinked_only_when_the_layer_moved():
    """Review 2026-10-02: the Cellpose branch re-derived every cell on the UI thread (4 s on S23). The
    worker links the new cells against the layer as it was at launch; the install re-derives this run's
    cells only if the layer is no longer that very array, and after one well only what reaches into it."""
    from unittest.mock import MagicMock
    from raman.targeting.targeting_segmentation import SegmentationMixin
    cells, nm = _pair()
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells, "nucleus_mask": nm, "active_well_id": None}
    SegmentationMixin._install_seeded_nuclei(ns, {}, linked_against=nm)
    ns._relink_nuclei.assert_not_called()
    ns._relink_beside_well.assert_not_called()
    SegmentationMixin._install_seeded_nuclei(ns, {}, new_ids=[112], one_well="A1", linked_against=nm.copy())
    ns._relink_nuclei.assert_called_once_with(only_ids=[112])
    ns._relink_beside_well.assert_called_once_with("A1", [112])
    ns.reset_mock()
    SegmentationMixin._install_seeded_nuclei(ns, {}, linked_against=None)       # a layer appeared mid-run
    ns._relink_nuclei.assert_called_once_with(only_ids=None)
    nl.link_nuclei(cells, nm)
    ns._state["nucleus_mask"] = None                                             # ... or went
    SegmentationMixin._install_seeded_nuclei(ns, {}, new_ids=[112], linked_against=nm)
    assert "nucleus" not in cells[1]


def test_after_one_well_only_a_cell_reaching_into_it_is_re_judged():
    from unittest.mock import MagicMock
    from raman.targeting.targeting_segmentation import SegmentationMixin
    cells, nm = _pair()
    far = {"id": 9, "x": 500.0, "y": 20.0, "outline": _square(490, 0, 510, 39)}
    ns = MagicMock()
    ns._state = {"mosaic_cells": cells + [far], "nucleus_mask": nm,
                 "slide_regions": {"A1": (30, 0, 30, 40), "B1": (480, 0, 40, 40)}}
    SegmentationMixin._relink_beside_well(ns, "A1", [112], keep_ids=[112])
    ns._relink_nuclei.assert_called_once_with(only_ids=[107], around=[], keep_ids=[112])
    ns.reset_mock()
    SegmentationMixin._relink_beside_well(ns, "B1", [9])
    ns._relink_nuclei.assert_not_called()


def test_the_worker_links_a_cellpose_runs_cells_and_says_against_what():
    """``_link_run_cells`` is what the segmentation worker runs on a Cellpose / cyto3 result; the install is
    handed what it returns. Its wiring into the run is checked on the source (the run itself needs Cellpose)."""
    import inspect
    from raman.targeting import targeting_segmentation as ts
    cells, nm = _pair()
    assert ts._link_run_cells(cells, nm) is nm
    assert "nucleus" not in cells[0] and cells[1]["nucleus"]["area_px"] == 256
    assert ts._link_run_cells(cells, None) is None and ts._link_run_cells([], nm) is None
    assert ts._link_run_cells([{"id": 1, "outline": [[0, 0], [5, 0], [5, 5]]}], "not a mask") is None
    src = inspect.getsource(ts.SegmentationMixin._on_segment_mosaic)
    assert '_link["against"] = _link_run_cells(res, _link["mask"])' in src
    assert src.count('linked_against=_link["against"]') == 2, "both installs must say what the worker linked"
