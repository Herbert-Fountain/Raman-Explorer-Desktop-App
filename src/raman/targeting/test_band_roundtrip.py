"""The SEQUENTIAL per-band round trip, end to end: export one band -> load that band back.

Why this file exists. As of 2026-07-22 the acquisition UI has exactly one button per direction per
focal band: "Export WITec coordinates" (scope = the selected band -> ``_export_one_band``) and
"Load Band Result" (-> ``_load_band_result``). The bulk "Load Band Results" and the whole-population
"Load Raman Scan File" buttons were deleted, because a second, more general-sounding import next to
the per-band one is how a run's background points get silently dropped — which is exactly what
happened: the whole-population loader discarded every ``blank_*`` column for 24 sessions.

With the alternatives gone, the surviving pair carries the ENTIRE acquisition. Nothing committed
tested it as a pair: ``test_targeting_export.py`` stops at "the exported blank names parse back as
blanks" and ``test_blank_acquisition_end_to_end.py`` starts from the WHOLE-POPULATION planner
(``plan_gated_targets``), not from ``_export_one_band``. So the join under test here is the per-band
exporter's own output going through the per-band importer, with CELLS AND BLANKS counted on both
sides.

Nothing is synthesised except the instrument's reply. The point NAMES come from the real exporter
(via the file it writes), the spectra file is written in the layout + BYTES the instrument really
uses, and the loader is the production method. On line endings: the two real WITec exporters do NOT
agree with each other — the whole-population ``scan.csv`` (June 2026) is CRLF while the per-band
export (``data/targeting/fixtures/band_09_result.csv``, checked as stored in git, before Windows
checkout normalisation) is bare LF. Both write ``CCD cts`` in the units row and space-padded
``%.9E`` values. Rather than pick one, every round trip below runs under BOTH endings.
"""
from __future__ import annotations

import inspect
import numpy as np
import pytest

from raman.core.app_state import AppState
from raman.imaging.registration import Similarity
from raman.session.pointlist_results import parse_point_name
from raman.targeting import targeting_window

LASER_NM = 532.0


# --------------------------------------------------------------------------- #
# the instrument's reply, byte-shaped                                          #
# --------------------------------------------------------------------------- #

def _write_witec_band_result(path, names, *, newline, n_wn=12, level_for=None):
    """A WITec per-point spectra export in the real byte layout.

    ``newline`` is passed through verbatim ("\\n" for the per-band exporter, "\\r\\n" for the
    whole-population one) so the caller chooses which real exporter is being imitated.
    """
    axis_nm = np.linspace(522.8, 620.0, n_wn)
    level_for = level_for or (lambda _n: 700.0)
    with open(path, "w", newline="", encoding="latin-1") as f:
        f.write("X-Axis," + ",".join(
            f"{n}--Spectrum--{i + 4055:04d}--Spec.Data 1" for i, n in enumerate(names)) + newline)
        f.write("nm," + ",".join("CCD cts" for _ in names) + newline)
        for r, x in enumerate(axis_nm):
            row = [f" {float(x):.9E}"] + [f" {float(level_for(n) + r):.9E}" for n in names]
            f.write(",".join(row) + newline)
    return path


# --------------------------------------------------------------------------- #
# the export half: the REAL _export_one_band                                   #
# --------------------------------------------------------------------------- #

def _T():
    """A pixel->stage similarity (scale 2, offset (1000, 2000)) — the same shape the band plan holds."""
    return Similarity(a=complex(2.0, 0.0), b=complex(1000.0, 2000.0))


def _cell(cid, cx, cy, r=18.0):
    """A cell with a real OUTLINE, so the exporter's own sampler places `npts` points inside it
    (a cell without one falls back to the single centroid, which would make a points/cell
    assertion vacuous rather than failing)."""
    th = np.linspace(0.0, 2.0 * np.pi, 33, endpoint=False)
    return {"id": int(cid), "x": float(cx), "y": float(cy),
            "outline": [(cx + r * np.cos(t), cy + r * np.sin(t)) for t in th]}


def _export_self(tmp_path, cell_ids, blank_ids, *, npts):
    """A minimal TargetingWindow stand-in over a REAL AppState for ``_export_one_band``.

    Real AppState, not a dict: the loader half writes routed keys and calls ``_state.analysis``,
    which a plain dict does not reproduce (see the "test against real AppState" lesson).
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    st = AppState()
    st["band_plan"] = {
        "band_cells": {0: list(cell_ids)},
        # {cell_id: band_idx} — the loader identifies which band came back from this map, so
        # the round trip also proves the band is marked COMPLETE by its own export's cells.
        "cell_band": {int(c): 0 for c in cell_ids},
        "cells": [_cell(int(c), 40.0 + 90.0 * i, 60.0 + 30.0 * i)
                  for i, c in enumerate(cell_ids)],
        "cell_group": {},
        "plan": SimpleNamespace(bands=[SimpleNamespace(index=0, set_z_um=38.5)]),
        "transform": _T(),
    }
    st["blank_px"] = [(5.0 + 3.0 * k, 6.0) for k in range(len(blank_ids))]
    ns = MagicMock()
    ns._state = st
    ns._log = MagicMock()
    ns._cfg = {"maps": [{"laser_nm": LASER_NM}]}
    ns._pts_per_cell_spin.value = lambda: int(npts)
    ns._out_csv_edit.text = lambda: str(tmp_path / "out.csv")
    # The REAL path rule, so the box above decides where the file goes (a MagicMock method would invent
    # a path and write into the working directory).
    import types as _types_pl
    from raman.targeting import targeting_window as _tw_pl
    ns._point_list_out_path = _types_pl.MethodType(_tw_pl.TargetingWindow._point_list_out_path, ns)
    # The live blank re-bin is a separate, separately-tested unit; give it the placed blanks with
    # their STABLE ids so the export names them through the real `blank_point_name`.
    ns._live_band_blanks = lambda bp: {
        0: [(int(b), 100.0 + 11.0 * k, 200.0 + 11.0 * k, True) for k, b in enumerate(blank_ids)]}
    # The REAL band_results setter, so what the loader reports and what the analysis holds are the
    # same object rather than two independent claims.
    ns._set_band_results = lambda res: targeting_window.TargetingWindow._set_band_results(ns, res)
    # ...and the REAL point placement, for the same reason (2026-09-27). The band writer now calls
    # `self._cached_sample_points` — the same injected sampler the band preview and the on-screen dots
    # use, carrying the µm/px in force — so a MagicMock standing in for it silently yielded no points
    # and the band wrote an empty file. Stubbing it here would put the harness, not the writer, in
    # charge of where the band's points go, which is the thing the writer was just fixed to stop doing.
    import functools
    for _name in ("_measurement_um_per_px", "_cached_sample_points", "_band_shortfall_text"):
        setattr(ns, _name, functools.partial(getattr(targeting_window.TargetingWindow, _name), ns))
    return ns


def _exported_names(ns):
    """Run the REAL per-band export and read the point names back off the CSV it wrote."""
    msg = targeting_window.TargetingWindow._export_one_band(ns, 0)
    assert "wrote" in msg, msg
    written = ns._state["point_list_path"]
    with open(written, encoding="latin-1") as f:
        return msg, [ln.split(",")[0] for ln in f.read().splitlines() if ln.strip()]


def _load_back(ns, path):
    return targeting_window.TargetingWindow._load_band_result(ns, str(path))


# --------------------------------------------------------------------------- #
# THE DELIVERABLE                                                              #
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("newline,which", [("\n", "per-band export (bare LF)"),
                                           ("\r\n", "whole-population export (CRLF)")])
def test_one_band_out_one_band_back_carries_cells_and_blanks(tmp_path, newline, which):
    """Export ONE band, hand its own point names back through the ONE importer, and count both kinds.

    The counts are asserted on BOTH sides and against each other. Asserting only the loader's report
    would pass a loader that says "5 cells + 3 blanks" while storing nothing, so the stored
    ``band_results`` is checked too — and the blank IDS are checked, not just the tally, because the
    failure mode that cost a bench session was blanks arriving mis-keyed or not at all.
    """
    cell_ids, blank_ids = [739, 740, 746, 760, 763], [6, 41, 207]
    ns = _export_self(tmp_path, cell_ids, blank_ids, npts=4)
    export_msg, names = _exported_names(ns)

    # --- the export half: what actually went to the instrument ------------------------- #
    exported_cells = {parse_point_name(n).cell_id for n in names
                      if parse_point_name(n).kind == "cell"}
    exported_blanks = sorted(parse_point_name(n).cell_id for n in names
                             if parse_point_name(n).kind == "blank")
    assert exported_cells == set(cell_ids), exported_cells
    assert exported_blanks == sorted(blank_ids), exported_blanks
    assert len(names) == len(cell_ids) * 4 + len(blank_ids), names
    assert f"{len(cell_ids)} cells + {len(blank_ids)} blanks" in export_msg, export_msg

    # --- the instrument replies with exactly those columns ----------------------------- #
    # Distinct levels per point (equal values would hide a wrong binding).
    levels = {n: 100.0 + 3.0 * i for i, n in enumerate(names)}
    result = _write_witec_band_result(tmp_path / "band_00_result.csv", names,
                                      newline=newline, level_for=levels.__getitem__)

    # --- the import half: the ONE importer -------------------------------------------- #
    load_msg = _load_back(ns, result)
    # CELLS are counted as cells and POINTS as points. `ids` inside the loader has one entry per
    # acquired point, so reporting its length as "cells" over-reported a 5-cell band as 20 — the
    # points/cell factor — in the one line the operator reads at the scope.
    assert (f"loaded {len(cell_ids)} cells ({len(cell_ids) * 4} points) "
            f"+ {len(blank_ids)} blanks") in load_msg, (which, load_msg)
    assert f"band 0 COMPLETE ({len(cell_ids)} cells)" in load_msg, (which, load_msg)

    br = ns._state.get("band_results")
    assert br is not None, f"{which}: the load left band_results unset"
    # cells: one row per exported cell, means over its 4 sub-points
    assert sorted(int(c) for c in br.cell_ids) == sorted(cell_ids), br.cell_ids
    assert br.spectra.shape == (len(cell_ids), 12), br.spectra.shape
    # blanks: right count, right IDS, usable spectra
    got_blanks = {int(k[1]): v for k, v in br.point_spectra.items() if k[0] == "blank"}
    assert sorted(got_blanks) == sorted(blank_ids), sorted(got_blanks)
    assert br.n_blanks == len(blank_ids), br.n_blanks
    for bid, subs in got_blanks.items():
        for _sub, vec in subs.items():
            assert vec.shape == (12,) and np.isfinite(vec).all(), (bid, vec)
    # and the blanks did NOT leak into the cell dataset
    assert set(blank_ids).isdisjoint(int(c) for c in br.cell_ids)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_the_round_trip_keeps_every_sub_point_of_every_cell(tmp_path, newline):
    """points/cell is an operator dial; a round trip that silently collapses 4 points to 1 would
    still satisfy a cell-count assertion, so the per-point spectra are counted directly."""
    cell_ids, blank_ids = [11, 12], [7]
    ns = _export_self(tmp_path, cell_ids, blank_ids, npts=4)
    _msg, names = _exported_names(ns)
    _write_witec_band_result(tmp_path / "b.csv", names, newline=newline)
    _load_back(ns, tmp_path / "b.csv")

    ps = ns._state["band_results"].point_spectra
    for cid in cell_ids:
        assert sorted(ps[("cell", cid)]) == [0, 1, 2, 3], (cid, sorted(ps[("cell", cid)]))
    assert sum(len(s) for k, s in ps.items() if k[0] == "blank") == len(blank_ids)


def test_a_band_exported_with_no_blanks_round_trips_as_zero_blanks_out_loud(tmp_path):
    """The control, and the one that matters most: a band whose export carried NO background must
    read DIFFERENTLY from one that did — at BOTH ends. Indistinguishability here is the exact
    property that let 24 sessions be recorded as successful with no background at all."""
    ns = _export_self(tmp_path, [11, 12], [], npts=1)
    export_msg, names = _exported_names(ns)
    assert "0 blanks" in export_msg, export_msg
    assert not [n for n in names if parse_point_name(n).kind == "blank"], names

    _write_witec_band_result(tmp_path / "b.csv", names, newline="\n")
    load_msg = _load_back(ns, tmp_path / "b.csv")
    assert "0 blanks" in load_msg, load_msg
    assert ns._state["band_results"].n_blanks == 0


def test_bands_accumulate_rather_than_replace_across_two_sequential_loads(tmp_path):
    """Sequential is the whole workflow: band 0 back, then band 1 back. With the bulk loader gone,
    accumulation is the ONLY way a multi-band well is assembled, so a loader that replaced instead
    of accumulating would now silently discard every band but the last."""
    ns = _export_self(tmp_path, [11, 12], [7], npts=1)
    _m0, names0 = _exported_names(ns)
    _write_witec_band_result(tmp_path / "b0.csv", names0, newline="\n")
    _load_back(ns, tmp_path / "b0.csv")

    # second band: different cells, a different blank
    ns._state["band_plan"]["band_cells"][0] = [21, 22]
    ns._state["band_plan"]["cells"] = [_cell(21, 400.0, 500.0), _cell(22, 460.0, 560.0)]
    ns._state["band_plan"]["cell_band"] = {21: 0, 22: 0}
    ns._live_band_blanks = lambda bp: {0: [(8, 300.0, 400.0, True)]}
    _m1, names1 = _exported_names(ns)
    _write_witec_band_result(tmp_path / "b1.csv", names1, newline="\n")
    _load_back(ns, tmp_path / "b1.csv")

    br = ns._state["band_results"]
    assert sorted(int(c) for c in br.cell_ids) == [11, 12, 21, 22], br.cell_ids
    assert sorted(int(k[1]) for k in br.point_spectra if k[0] == "blank") == [7, 8]
    assert br.n_blanks == 2, br.n_blanks


def test_loading_a_band_enables_export_remaining_targets():
    """The coverage IMAGE is not the coverage TALLY, and only the tally enables the export.

    `_refresh_cov_counts` is the sole writer of the "Collection Coverage" label and the sole enabler
    of "Export Remaining Targets" -- the documented route for collecting cells that were segmented
    but never measured in an earlier round. It used to be reached on import through
    `_apply_scan_from_path`, the whole-population loader. When that button was removed, loading every
    band left the label at its constructor default and the export greyed out forever; it recovered
    only if the operator happened to exclude a cell, which is an accident rather than a route.
    """
    import ast
    import textwrap
    from raman.targeting import targeting_acquisition as ta

    # Parse the CALL, do not grep the source. A substring check is satisfied by the explanatory
    # comment beside the call -- which it was, and the mutation run caught it: deleting the call left
    # the guard green because the comment still mentions the name. What must be true is that
    # `_refresh_cov_counts()` is INVOKED, and invoked outside the `labels is not None` guard so a run
    # with no band plan still gets a tally.
    tree = ast.parse(textwrap.dedent(inspect.getsource(ta.AcquisitionMixin._load_band_result)))
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "_refresh_cov_counts"]
    assert calls, (
        "the surviving per-band loader never CALLS _refresh_cov_counts -- 'Export Remaining Targets' "
        "will stay greyed out after loading every band, because the coverage image is not the tally")

    # ...and not nested inside the `if labels is not None` branch.
    guarded = {id(c) for node in ast.walk(tree) if isinstance(node, ast.If)
               for c in ast.walk(node) if isinstance(c, ast.Call)
               and isinstance(c.func, ast.Attribute) and c.func.attr == "_refresh_cov_counts"}
    assert any(id(c) not in guarded for c in calls), (
        "_refresh_cov_counts is only reached inside a conditional -- a run whose labels or band plan "
        "are absent would still show no coverage tally")


# --------------------------------------------------------------------------- #
# the PLANNED PIXEL of every exported point (2026-09-23)                       #
# --------------------------------------------------------------------------- #
#
# The export knew where in the image each point was going — it computes `_px, _py` per point, converts
# them to stage µm, and threw the pixels away. So a returned spectrum could be traced to its CELL but
# never to its PLACE IN the cell, and a within-cell map had nothing to draw. These pin the recording at
# the source: the export writes `{c{id}_p{k}: (x_px, y_px)}` into the session, the ONE importer feeds
# that map to the merge as its sidecar, and the merge keys it back by (cell_id, sub_point).


def _real_sidecar(ns):
    """Bind the REAL planned-sidecar method on the stand-in (the MagicMock default answers with an
    empty map, which would make every assertion below vacuous)."""
    ns._sensor_placement_sample_points = lambda: None
    ns._planned_sample_points = lambda: targeting_window.TargetingWindow._planned_sample_points(ns)
    return ns


def test_the_export_records_the_planned_pixel_of_every_point_it_writes(tmp_path):
    cell_ids = [739, 740, 746]
    ns = _real_sidecar(_export_self(tmp_path, cell_ids, [6], npts=4))
    _msg, names = _exported_names(ns)
    rec = ns._state.get("exported_point_px")
    assert rec, "the export recorded no planned pixels"
    # One entry per written CELL point, keyed by the canonical (gate- and well-untagged) export name —
    # the very key merge_band_results joins the sidecar on.
    assert sorted(rec) == sorted(f"c{c}_p{k}" for c in cell_ids for k in range(4))
    assert len([n for n in names if parse_point_name(n).kind == "cell"]) == len(rec)
    # The recorded pixel is the planner's own point, in the cell's (image) frame — not a stage µm and
    # not the centroid repeated. The transform in this harness is scale 2 + offset, so a recorded value
    # equal to the stage coordinate would be caught by the range check, and each cell's four points
    # must be DISTINCT.
    cells = {int(c["id"]): c for c in ns._state["band_plan"]["cells"]}
    from raman.targeting.targeting_common import _sample_points_for_cell
    for cid in cell_ids:
        want = _sample_points_for_cell(cells[cid], 4)
        got = [rec[f"c{cid}_p{k}"] for k in range(4)]
        assert got == [(float(x), float(y)) for x, y in want]
        assert len({tuple(g) for g in got}) == 4, (cid, got)
    # A blank has no cell to be inside, so it is not in the map.
    assert not [k for k in rec if k.startswith("blank")]


def test_a_returned_band_carries_the_recorded_positions_into_the_merged_result(tmp_path):
    """End to end on the ONE pair of buttons: export a band, hand its own names back through the ONE
    importer, and the merged result knows where every spectrum was measured."""
    cell_ids = [11, 12]
    ns = _real_sidecar(_export_self(tmp_path, cell_ids, [7], npts=4))
    _msg, names = _exported_names(ns)
    rec = dict(ns._state["exported_point_px"])
    _write_witec_band_result(tmp_path / "b.csv", names, newline="\n")
    _load_back(ns, tmp_path / "b.csv")

    sp = ns._state["band_results"].sample_points
    assert set(sp) == set(cell_ids), sp
    for cid in cell_ids:
        assert sorted(sp[cid]) == [0, 1, 2, 3]
        for k in range(4):
            assert sp[cid][k] == rec[f"c{cid}_p{k}"]
    # The control: the SAME round trip with nothing recorded records nothing — the merge does not
    # invent positions, so a session acquired before this feature stays honestly empty.
    ns2 = _real_sidecar(_export_self(tmp_path, cell_ids, [7], npts=4))
    _msg2, names2 = _exported_names(ns2)
    ns2._state["exported_point_px"] = {}
    _write_witec_band_result(tmp_path / "b2.csv", names2, newline="\n")
    _load_back(ns2, tmp_path / "b2.csv")
    assert ns2._state["band_results"].sample_points == {}


def test_the_recorded_positions_survive_the_session_npz_and_reach_the_art(tmp_path):
    """The whole chain in one test: export -> import -> merged result -> the npz a saved session
    holds -> reopened -> ``art["point_xy"]``. Every link is the production code path."""
    from raman.analysis.analysis_ingest import build_art_from_merged
    from raman.analysis.build_recipe import from_parts
    from raman.imaging.preprocess import RamanPreprocessor
    from raman.session.pointlist_results import read_merged_npz, write_merged_npz

    cell_ids = [11, 12]
    ns = _real_sidecar(_export_self(tmp_path, cell_ids, [], npts=4))
    _msg, names = _exported_names(ns)
    # A real Raman axis inside the app preprocessor's crop range, so the build is the real one.
    _write_witec_band_result(tmp_path / "b.csv", names, newline="\n", n_wn=400)
    _load_back(ns, tmp_path / "b.csv")
    res = ns._state["band_results"]
    assert res.sample_points, "nothing to round-trip"

    write_merged_npz(res, tmp_path / "s.npz")
    back = read_merged_npz(tmp_path / "s.npz")
    assert back.sample_points == res.sample_points, "the npz lost the positions"

    labels = np.zeros((300, 300), dtype=np.int32)
    labels[50:70, 30:60] = 11
    labels[150:170, 130:160] = 12
    art = build_art_from_merged(from_parts(
        back.cell_ids, back.wavenumbers, back.spectra, back.point_spectra, back.groups, labels,
        None, RamanPreprocessor(despike_enabled=False), sample_points=back.sample_points))
    assert set(art["point_xy"]) == set(cell_ids)
    for cid in cell_ids:
        assert art["point_xy"][cid] == {k: res.sample_points[cid][k] for k in range(4)}


def test_the_export_records_which_segmentation_its_positions_belong_to(tmp_path):
    """A re-segmentation after the export relocates every cell outline. The recorded positions are
    immune (they are values, not a recipe), but anything RECOMPUTED from the outlines is not — so the
    export also stamps the segmentation its points were planned against, which is the only thing that
    can tell the two cases apart later."""
    from raman.core.sample_pts_cache import seg_signature
    ns = _real_sidecar(_export_self(tmp_path, [11, 12], [], npts=3))
    ns._state["mosaic_cells"] = ns._state["band_plan"]["cells"]
    _exported_names(ns)
    assert ns._state.get("exported_point_seg") == seg_signature(ns._state["mosaic_cells"])
    # ... and it moves when the segmentation does (the control for the assertion above).
    moved = [dict(c, x=float(c["x"]) + 7.0) for c in ns._state["mosaic_cells"]]
    assert seg_signature(moved) != ns._state["exported_point_seg"]
