"""Tests for well_compare — pooling per-well view records for a side-by-side comparison.

The comparison itself is easy; saying honestly whether it MEANS anything is the hard part. Two wells'
fluorescence is comparable by construction only if they were imaged in one exposure, and the record of
that is the shared capture id. Everything here is about making that verdict explicit rather than
letting a viewer imply it by putting two pictures next to each other.
"""
import numpy as np
import pytest

from raman.session.well_compare import (
    compare_records,
    compare_wells,
    fl_comparability,
    well_summary,
)
from raman.session.well_view import fl_state_from_planes, read_view_record, write_view_record


def _state(fl_values, um_per_px=0.65, n=None):
    cells = [{"id": i + 1, "x": float(i), "y": 0.0, "area_px": 100.0 + i,
              "fl": v, "fl_raw": v * 2, "excluded": False}
             for i, v in enumerate(fl_values)]
    if n:
        cells = cells[:n]
    return {"bf_img": np.zeros((20, 30), dtype=np.float32), "fl": fl_state_from_planes({"0": np.ones((20, 30))}),
            "mosaic_cells": cells, "labels": np.zeros((20, 30), dtype=np.int32),
            "um_per_px": um_per_px}


def _write(tmp_path, well_id, fl_values, capture_id=None, origin=(0, 0), scope=None):
    st = _state(fl_values)
    if scope:
        st["fl"]["readout_flatfield"] = {"c0": {"applied": True, "scope": scope}}
    p = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(p), well_id=well_id, capture_id=capture_id, origin=origin)
    return str(p)


# --- per-well summary -------------------------------------------------------------------------------

def test_well_summary_reports_the_cell_count_and_fluorescence_centre(tmp_path):
    rec = read_view_record(_write(tmp_path, "A1", [10.0, 20.0, 30.0]))
    s = well_summary(rec)
    assert s["well_id"] == "A1" and s["n_cells"] == 3
    assert s["fl_median"] == pytest.approx(20.0)


def test_well_summary_excludes_excluded_cells(tmp_path):
    """An excluded cell is dropped from every downstream statistic at the ingest choke-point; a
    comparison that silently included it would disagree with every other number in the app."""
    st = _state([10.0, 20.0, 1000.0])
    st["mosaic_cells"][2]["excluded"] = True
    p = tmp_path / "A1.npz"
    write_view_record(st, str(p), well_id="A1")
    s = well_summary(read_view_record(str(p)))
    assert s["n_cells"] == 2 and s["fl_median"] == pytest.approx(15.0)


def test_well_summary_of_a_well_with_no_cells_is_reported_not_crashed(tmp_path):
    rec = read_view_record(_write(tmp_path, "A1", []))
    s = well_summary(rec)
    assert s["n_cells"] == 0 and s["fl_median"] is None


# --- the comparability verdict — the whole point ------------------------------------------------------

def test_wells_from_one_capture_are_comparable(tmp_path):
    recs = [read_view_record(_write(tmp_path, w, [10.0], capture_id="cap_001"))
            for w in ("A1", "A3")]
    v = fl_comparability(recs)
    assert v["comparable"] is True
    assert "one exposure" in v["reason"].lower() or "same capture" in v["reason"].lower()


def test_wells_from_different_captures_are_not_comparable(tmp_path):
    recs = [read_view_record(_write(tmp_path, "A1", [10.0], capture_id="cap_001")),
            read_view_record(_write(tmp_path, "A3", [10.0], capture_id="cap_002"))]
    v = fl_comparability(recs)
    assert v["comparable"] is False and "different" in v["reason"].lower()


def test_wells_imaged_separately_are_not_comparable(tmp_path):
    """This is the default case, and the honest answer is no: separate acquisitions mean exposure and
    gain are unverified — exactly the caveat on the existing A1 vs A3 result."""
    recs = [read_view_record(_write(tmp_path, w, [10.0])) for w in ("A1", "A3")]
    v = fl_comparability(recs)
    assert v["comparable"] is False
    assert "exposure" in v["reason"].lower()


def test_a_mix_of_captured_and_separate_wells_is_not_comparable(tmp_path):
    recs = [read_view_record(_write(tmp_path, "A1", [10.0], capture_id="cap_001")),
            read_view_record(_write(tmp_path, "A3", [10.0]))]
    assert fl_comparability(recs)["comparable"] is False


def test_one_well_alone_has_nothing_to_compare(tmp_path):
    v = fl_comparability([read_view_record(_write(tmp_path, "A1", [10.0], capture_id="c"))])
    assert v["comparable"] is False and "one well" in v["reason"].lower()


def test_a_shared_capture_still_warns_when_the_correction_was_per_image(tmp_path):
    """Sharing an exposure is necessary but not sufficient: if each well's illumination correction was
    fitted on its own crop, the between-well difference was never removed."""
    recs = [read_view_record(_write(tmp_path, w, [10.0], capture_id="cap_001", scope="image"))
            for w in ("A1", "A3")]
    v = fl_comparability(recs)
    assert v["comparable"] is True                       # the exposure IS shared
    assert v["caveat"] and "illumination" in v["caveat"].lower()


def test_a_shared_capture_corrected_at_capture_scope_carries_no_caveat(tmp_path):
    recs = [read_view_record(_write(tmp_path, w, [10.0], capture_id="cap_001", scope="capture"))
            for w in ("A1", "A3")]
    assert fl_comparability(recs)["caveat"] is None


# --- pooling ------------------------------------------------------------------------------------------

def test_compare_wells_returns_a_summary_per_well_plus_the_verdict(tmp_path):
    paths = [_write(tmp_path, "A1", [10.0, 12.0], capture_id="cap_001"),
             _write(tmp_path, "A3", [20.0, 22.0], capture_id="cap_001")]
    out = compare_wells(paths)
    assert [w["well_id"] for w in out["wells"]] == ["A1", "A3"]
    assert out["wells"][1]["fl_median"] == pytest.approx(21.0)
    assert out["comparability"]["comparable"] is True
    assert out["ratio"] == pytest.approx(21.0 / 11.0), "the headline number for two wells"


def test_compare_wells_reports_no_ratio_for_more_than_two_wells(tmp_path):
    paths = [_write(tmp_path, w, [10.0], capture_id="c") for w in ("A1", "A3", "A5")]
    assert compare_wells(paths)["ratio"] is None


def test_compare_wells_skips_a_record_that_cannot_be_read(tmp_path):
    """A missing or corrupt record must not take the whole comparison down with it — the other wells
    are still worth looking at, and the caller is told which one was dropped."""
    good = _write(tmp_path, "A1", [10.0])
    bad = tmp_path / "A3.npz"
    bad.write_bytes(b"not an npz")
    out = compare_wells([good, str(bad)])
    assert [w["well_id"] for w in out["wells"]] == ["A1"]
    assert out["unreadable"] == [str(bad)]


def test_summarising_already_read_records_gives_the_same_answer_as_reading_them(tmp_path):
    """The Compare Wells tab needs the records themselves (the thumbnails are in them), so it reads
    them ONCE and summarises what it read instead of handing the paths to ``compare_wells`` and paying
    for a second read of every well. The two routes must not be able to drift apart: whatever the
    path-taking one reports, the record-taking one reports identically.
    """
    paths = [_write(tmp_path, "A1", [10.0, 12.0], capture_id="cap_001"),
             _write(tmp_path, "A3", [20.0, 22.0], capture_id="cap_001")]
    bad = tmp_path / "A5.npz"
    bad.write_bytes(b"not an npz")

    from_paths = compare_wells(paths + [str(bad)])
    from_records = compare_records([read_view_record(p) for p in paths], unreadable=[str(bad)])
    assert from_records == from_paths


# --- the flat column's colour -------------------------------------------------------------------------

def _colour_record(tmp_path, well_id, cid, values, *, name="", capture_id="cap_001", scope="capture"):
    """A real record whose ONLY readouts are colour ``cid``, so its flat column is that colour."""
    cells = [{"id": i + 1, "x": float(i), "y": 0.0, "area_px": 100.0, "fl": {cid: v},
              "fl_raw": {cid: v}, "excluded": False} for i, v in enumerate(values)]
    st = {"bf_img": np.zeros((20, 30), np.float32), "mosaic_cells": cells, "um_per_px": 0.65,
          "fl": fl_state_from_planes({cid: np.ones((20, 30), np.float32)},
                                     names={cid: name} if name else None,
                                     readout_flatfield={cid: {"applied": True, "scope": scope}})}
    p = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(p), well_id=well_id, capture_id=capture_id)
    return read_view_record(str(p))


def test_wells_whose_flat_columns_are_different_stains_are_named_in_the_verdict(tmp_path):
    recs = [_colour_record(tmp_path, "A1", "0", [10.0], name="EdU"),
            _colour_record(tmp_path, "A3", "1", [10.0], name="LaminB1")]
    v = fl_comparability(recs)
    assert v["comparable"] is True, "the exposure IS shared; the stains are what differ"
    assert v["channel_caveat"] and "not the same stain" in v["channel_caveat"]
    assert "A1 reads Blue (EdU)" in v["channel_caveat"], v["channel_caveat"]
    assert "A3 reads Green (LaminB1)" in v["channel_caveat"], v["channel_caveat"]
    assert v["channel_caveat"] in v["caveat"], "every surface that prints the caveat must say it"


def test_wells_whose_flat_columns_are_the_same_colour_carry_no_channel_caveat(tmp_path):
    recs = [_colour_record(tmp_path, "A1", "1", [10.0]), _colour_record(tmp_path, "A3", "1", [12.0])]
    v = fl_comparability(recs)
    assert v["channel_caveat"] is None and v["caveat"] is None


def test_the_channel_caveat_survives_the_separately_imaged_verdict(tmp_path):
    recs = [_colour_record(tmp_path, "A1", "0", [10.0], capture_id=None),
            _colour_record(tmp_path, "A3", "2", [10.0], capture_id=None)]
    v = fl_comparability(recs)
    assert v["comparable"] is False
    assert v["channel_caveat"] and v["caveat"] == v["channel_caveat"]


def test_a_record_written_before_colours_were_tracked_is_read_by_its_first_channel(tmp_path):
    new = _colour_record(tmp_path, "A3", "1", [10.0])
    old = dict(_colour_record(tmp_path, "A1", "0", [10.0]))
    for key in ("fl_flat_cid", "fl_raw_flat_cid", "fl_channel_names"):
        old.pop(key)
    v = fl_comparability([old, new])
    assert v["channel_caveat"] and "before colours were tracked" in v["channel_caveat"]
    assert "A3 reads Green" in v["channel_caveat"]
