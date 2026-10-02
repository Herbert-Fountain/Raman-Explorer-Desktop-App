"""A debris verdict's EVIDENCE must survive a save, or the re-derivation guarantee is void after a reopen.

``debris_exclusion.mark`` stores ``debris_metrics`` and ``debris_policy`` on every debris-excluded cell so
that a later scale change RE-DERIVES the verdict instead of silently re-labelling it. The cells table a
session stores carried neither, so a reopened cell kept ``excl_reason="debris"`` with no evidence behind
it: ``debris_exclusion.redecide`` answered ``None`` on every recompute, the gate kept the exclusion (it
fails closed — no debris re-enters the dataset) and told the operator so in orange, on every click in
Exclude mode for the life of that session. Save, re-register the landmarks another day, reopen is the one
boundary a scale change realistically crosses, which is precisely where the guarantee was missing.

Everything here goes through the REAL writer and the REAL reader. A hand-written CSV fixture would pass
while the live save wrote nothing at all, which is the defect being fixed; the one hand-written fixture
below is the LEGACY table, whose bytes no writer in this build produces any more.
"""
import csv
import inspect
import io
import json

import numpy as np
import pytest

from raman.imaging import debris_exclusion as dbx
from raman.imaging import debris_filter as dbf
from raman.session import session_io, slide_bundle
from raman.targeting.test_debris_gating import _gate_ns

#: The cells table as it was written before the two evidence columns existed. Kept here, spelled out,
#: because the point of the back-compatibility test is bytes no writer in this build can produce.
_LEGACY_COLUMNS = ("id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
                   "fl", "fl_raw", "provenance")


def _debris_cell():
    """One cell as ``debris_exclusion.mark`` leaves it, judged by a real ``policy()`` record.

    A 300 px crumb whose darkness could not be measured. The NaNs are not a corner case: an unmeasured
    darkness is exactly what makes the size arm the only arm, so it is the record the reopen has to
    carry faithfully.
    """
    metrics = {"area_px": 300.0, "p05_d": float("nan"), "d_wall_px": 5000.0,
               "dark_frac_d": float("nan")}
    cell = {"id": 7, "x": 20.0, "y": 20.0, "area_px": 300,
            "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]]}
    marked = dbx.mark([cell], {7: metrics}, policy=dbf.policy(um_per_px=0.933))
    assert marked == [cell], "the fixture is the real marking, not a hand-built dict"
    return cell


def _legacy_cells_csv(cell):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_LEGACY_COLUMNS)
    writer.writerow([cell["id"], f"{cell['x']:.1f}", f"{cell['y']:.1f}", int(cell["area_px"]),
                     json.dumps(cell["outline"]), "true", cell.get("excl_reason", ""),
                     "", "", "auto"])
    return buf.getvalue()


def _reopened(cells_csv_text, tmp_path):
    """``cells_csv_text`` through session_io's own write and open paths; the restored cell list."""
    bf = tmp_path / "bf.png"
    bf.write_bytes(b"FAKE-BF-BYTES")
    out = tmp_path / "session.zip"
    session_io.write_session_zip({
        "zip_path": str(out),
        "manifest": {"schema_version": slide_bundle._SCHEMA_VERSION,
                     "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}},
        "bf_path": str(bf), "bf_stored": "bf.png",
        "mosaic_cells_csv": cells_csv_text,
    })
    bundle = session_io.read_session(
        str(out),
        read_bf_arrays=lambda _p: {"bf_img": np.zeros((2, 2))},
        read_fl_arrays=lambda *a, **k: None,
        exclusions_log_path=lambda: str(tmp_path / "excl.csv"),
        results_embcache_path=lambda: tmp_path / "emb.npz")
    assert "cells" not in bundle["skipped"], f"the open dropped the cells table: {bundle['skipped']}"
    return bundle["cells"]


def test_a_saved_debris_cell_comes_back_with_the_record_that_judged_it(tmp_path):
    cell = _debris_cell()
    back, = _reopened(slide_bundle._cells_csv([cell]), tmp_path)
    assert back["excluded"] is True and back["excl_reason"] == dbx.REASON
    for key, want in cell["debris_metrics"].items():
        got = back["debris_metrics"][key]
        if np.isnan(want):
            assert np.isnan(got), (f"{key} came back {got!r}: an unmeasured darkness is a measurement, "
                                   f"and reading it as a number would judge the object by it")
        else:
            assert got == pytest.approx(want)
    assert back["debris_policy"] == cell["debris_policy"]


def test_the_reopened_record_re_derives_its_own_verdict(tmp_path):
    """The verdict is re-derived from the record, not re-read from the label — which is the whole
    reason the record is stored, and the thing a save that dropped it made impossible."""
    back, = _reopened(slide_bundle._cells_csv([_debris_cell()]), tmp_path)
    assert dbf.is_debris(back["debris_metrics"], back["debris_policy"]) is True


def test_a_reopened_debris_cell_draws_no_re_derivation_warning(tmp_path):
    """The operator's first click in Exclude mode after a reopen must be silent. No rule is injected,
    so the recompute reaches the real ``debris_filter.is_debris`` on the reopened record."""
    back = _reopened(slide_bundle._cells_csv([_debris_cell()]), tmp_path)
    ns = _gate_ns(back)
    del ns._debris_decide                       # the app injects nothing
    ns._recompute_spatial_gates()
    assert back[0]["excluded"] is True and back[0]["excl_reason"] == dbx.REASON
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "re-derive" not in said, f"the operator was warned after a clean reopen: {said!r}"


def test_a_session_saved_before_the_columns_existed_still_fails_closed(tmp_path):
    """The control this file pairs against: a legacy table has no evidence to carry, so the exclusion
    is KEPT and the operator is told. Absent and empty must read alike — ``csv.DictReader`` yields
    ``None`` for a column that is not in the header."""
    back, = _reopened(_legacy_cells_csv(_debris_cell()), tmp_path)
    assert back["excluded"] is True and back["excl_reason"] == dbx.REASON
    assert "debris_metrics" not in back and "debris_policy" not in back
    assert dbx.redecide(back, dbf.is_debris) is None
    ns = _gate_ns([back])
    del ns._debris_decide
    ns._recompute_spatial_gates()
    assert back["excluded"] is True and back["excl_reason"] == dbx.REASON
    said = " ".join(str(c) for c in ns._log.call_args_list)
    assert "re-derive" in said or "could not" in said, f"the operator was not told: {said!r}"


def test_one_unreadable_record_degrades_that_cell_and_does_not_fail_the_open(tmp_path):
    """A malformed record costs its own cell its evidence — kept, and reported — never the whole open:
    a table of 9,000 cells must not be lost because one field was corrupted."""
    rows = list(csv.reader(io.StringIO(slide_bundle._cells_csv([_debris_cell()]))))
    rows[1][rows[0].index("debris_policy")] = "{not json"
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    back, = _reopened(buf.getvalue(), tmp_path)
    assert back["excluded"] is True and back["excl_reason"] == dbx.REASON
    assert "debris_policy" not in back
    assert dbx.redecide(back, dbf.is_debris) is None


def test_a_cell_that_is_not_debris_costs_two_empty_fields(tmp_path):
    """Every kept cell pays for these columns, thousands of them per well, so they are written empty
    rather than as ``null`` — and an empty field must restore to no record at all, not to one."""
    plain = {"id": 3, "x": 5.0, "y": 6.0, "area_px": 800, "outline": [[4.0, 5.0], [6.0, 5.0]]}
    text = slide_bundle._cells_csv([plain])
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["debris_metrics"] == "" and row["debris_policy"] == ""
    back, = _reopened(text, tmp_path)
    assert "debris_metrics" not in back and "debris_policy" not in back


def test_the_live_session_save_writes_the_cells_table_with_the_same_columns():
    """There are TWO writers of ``mosaic_cells.csv``: ``slide_bundle._cells_csv`` for a slide-cut well's
    bundle, and the operator's File > Save Session, which builds the same member inline in
    ``targeting_session._save_session``. The header was spelled out in both, which is how a column
    could exist in one writer and not the other — and is why the two evidence columns reached neither.

    So the header is now ONE constant and the two evidence fields ONE helper, and this guard is static
    because ``_save_session`` opens file dialogs and cannot be called from a unit test. Each assertion
    names what to restore, because a rename of the save loop's variable will trip the third one.
    """
    from raman.targeting import targeting_session
    header = next(csv.reader(io.StringIO(slide_bundle._cells_csv([]))))
    assert header == list(slide_bundle.CELL_COLUMNS)
    i = header.index("debris_metrics")
    assert header[i:i + 2] == ["debris_metrics", "debris_policy"] and header[-2:] == ["flag", "nucleus"]
    src = inspect.getsource(targeting_session)
    assert '_c.get("flag", "")' in src, \
        "the live save's per-cell row no longer writes the segmenter's flag"
    assert "_nucleus_column(_c)" in src, \
        "the live save's per-cell row no longer writes the cell's own nucleus (the last column, via " \
        "slide_bundle.nucleus_column), so a reopened session loses which nucleus belongs to which cell"
    assert "_CELL_COLUMNS" in src, \
        "the live save no longer takes its header from slide_bundle.CELL_COLUMNS, so the two writers " \
        "of mosaic_cells.csv can diverge again"
    assert "_debris_columns(_c)" in src, \
        "the live save's per-cell row no longer calls slide_bundle.debris_columns, so a saved debris " \
        "exclusion comes back with no evidence and can never be re-derived"
    assert '"fl_raw", "provenance"' not in src, \
        "the cells-table header is spelled out a second time in targeting_session: write it from " \
        "slide_bundle.CELL_COLUMNS instead"


def test_a_flagged_cell_comes_back_flagged_and_included(tmp_path):
    """Nucleus-seeded flags a cell whose nucleus is not one ordinary nucleus (2026-10-02); Herb: such
    cells "can be flagged but should be included". The flag must survive a save, and must not exclude."""
    cell = {"id": 3, "x": 20.0, "y": 20.0, "area_px": 300, "outline": [[19.0, 19.0], [21.0, 19.0], [21.0, 21.0]],
            "flag": "large+irregular+saturated stain"}
    plain = dict(cell, id=4)
    plain.pop("flag")
    back = _reopened(slide_bundle._cells_csv([cell, plain]), tmp_path)
    assert back[0]["flag"] == cell["flag"] and not back[0].get("excluded")
    assert "flag" not in back[1], "an unflagged cell came back with a flag"
