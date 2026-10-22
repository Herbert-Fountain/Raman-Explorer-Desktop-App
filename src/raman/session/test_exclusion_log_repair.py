"""The repair of mixed exclusions audit trails divides each log exactly and rewrites a bundle without changing
anything else in it (session.exclusion_log_repair; the mixed logs: test_exclusions_log_per_well).

The experiment here is three small wells written the way the app writes them: A2 excluded two cells and drew a
region; B3, never saved before A2's rows reached it, then excluded one cell of its own and cleared a region it
had drawn (rows with no geometry left to match); C3 holds only A2's rows. The real experiments' dry run gives
the same division the investigation of 2026-10-21 found by hand (passage 4 A3: 63 of A2's rows and 177 of its
own; Plate A A3: two rows placed by their neighbours).
"""
import csv
import hashlib
import io
import json
import os
import zipfile

import pytest

from raman.core import exclusion_log as _elog
from raman.session import exclusion_log_repair as rep

_REGION = [[0, 0], [40, 0], [40, 30]]


def _row(cid, x, y, area, action="excluded", reason="manual", t="2026-10-20T13:04:40-04:00"):
    return [t, str(cid), f"{x:.1f}", f"{y:.1f}", str(area), action, reason, "false", "herbe", ""]


def _region_row(note, t="2026-10-20T13:05:00-04:00"):
    return [t, "", "", "", "", note, "", "", "herbe", ""]


def _csv(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


def _cells(rows):
    return _csv([["id", "x_px", "y_px", "area_px", "excluded", "excl_reason"]] + rows)


A2_LOG = [_row(1, 10, 20, 500), _row(2, 30, 40, 600),
          _region_row("exclude_region_added (3 pts, bbox 0,0-40,30)")]
B3_OWN = [_row(5, 70, 80, 900, t="2026-10-20T19:13:02-04:00"),
          _region_row("include_region_added (4 pts, bbox 1,1-9,9)", t="2026-10-20T19:14:00-04:00"),
          _region_row("include_region_cleared", t="2026-10-20T19:14:30-04:00"),
          _row(6, 90, 95, 950, action="restored", reason="", t="2026-10-20T19:15:00-04:00")]


@pytest.fixture
def experiment(tmp_path):
    wells = tmp_path / "Exp.rexp" / "wells"
    wells.mkdir(parents=True)

    def bundle(name, log_rows, cell_rows, polys=None, big=b""):
        with zipfile.ZipFile(wells / f"{name}.zip", "w") as z:
            z.writestr("manifest.json", json.dumps({"schema_version": 4}))
            z.writestr(zipfile.ZipInfo("bright_field.tif", date_time=(2026, 10, 20, 13, 0, 0)), big or b"BF" * 5000)
            z.writestr("mosaic_cells.csv", _cells(cell_rows))
            if polys is not None:
                z.writestr("region_polys.json", json.dumps(polys))
            if log_rows is not None:
                info = zipfile.ZipInfo(rep.LOG_MEMBER, date_time=(2026, 10, 20, 19, 20, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, _csv([_elog.HEADER] + log_rows))
            z.writestr("labels.npz", b"L" * 3000, compress_type=zipfile.ZIP_STORED)
    bundle("A2", A2_LOG, [[1, 10, 20, 500, "True", "manual"], [2, 30, 40, 600, "True", "manual"],
                          [3, 50, 60, 700, "False", ""]], polys=[_REGION])
    bundle("B3", A2_LOG + B3_OWN, [[5, 70, 80, 900, "True", "manual"], [6, 90, 95, 950, "False", ""]])
    bundle("C3", A2_LOG, [[9, 1, 1, 100, "False", ""]])
    return tmp_path / "Exp.rexp"


def test_each_row_goes_to_the_well_it_describes(experiment):
    wells = rep.read_experiment(str(experiment))
    plans = rep.plan_experiment(wells)
    assert not plans["A2"].foreign and plans["A2"].refused is None and not plans["A2"].needs_repair
    b3 = plans["B3"]
    assert b3.refused is None and b3.needs_repair
    assert [w for _i, w in b3.foreign] == ["A2"] * 3 and b3.own == [3, 4, 5, 6]
    assert b3.by_sequence == [4, 5], "the cleared region's rows are placed by their neighbours"
    assert b3.replayed == {"5"}
    assert plans["C3"].own == [] and len(plans["C3"].foreign) == 3
    assert rep.foreign_rows_in_owner_logs(wells["B3"], b3, wells) == 3


def test_the_divided_members_keep_every_row_verbatim_and_in_order(experiment):
    wells = rep.read_experiment(str(experiment))
    b3 = wells["B3"]
    own, foreign = rep.own_and_foreign_bytes(b3, rep.plan_experiment(wells)["B3"])
    header = b3.lines[0].encode("utf-8")
    assert own == header + _csv(B3_OWN) and foreign == header + _csv(A2_LOG)
    assert sorted(own.splitlines()[1:] + foreign.splitlines()[1:]) == sorted(
        "".join(b3.lines).encode("utf-8").splitlines()[1:])


def test_a_row_no_well_can_claim_refuses_the_well(experiment, tmp_path):
    d = tmp_path / "X.rexp" / "wells"
    d.mkdir(parents=True)
    with zipfile.ZipFile(d / "B2.zip", "w") as z:
        z.writestr("mosaic_cells.csv", _cells([]))
        z.writestr(rep.LOG_MEMBER, _csv([_elog.HEADER, _region_row("exclude_region_cleared")]))
    plan = rep.plan_experiment(rep.read_experiment(str(tmp_path / "X.rexp")))["B2"]
    assert plan.refused and "no row around it" in plan.refused and not plan.needs_repair


def test_a_row_two_wells_could_own_refuses_the_well(experiment):
    wells = rep.read_experiment(str(experiment))
    wells["C3"].cells.add(("1", "10.0", "20.0", "500"))       # A2's cell 1, as if C3 had it too
    plan = rep.plan_experiment(wells)["B3"]
    assert plan.refused and "matches wells A2, C3" in plan.refused


def test_a_replay_that_disagrees_with_the_saved_cells_refuses_the_well(experiment):
    wells = rep.read_experiment(str(experiment))
    wells["B3"].excluded.add("6")
    assert "replaying its own rows" in rep.plan_experiment(wells)["B3"].refused


def test_the_rewrite_changes_only_the_log_and_keeps_the_original(experiment):
    wells = rep.read_experiment(str(experiment))
    plans = rep.plan_experiment(wells)
    b3 = wells["B3"]
    src = b3.path
    before = os.stat(src)
    with zipfile.ZipFile(src) as z:
        old = {i.filename: (i.CRC, i.compress_type, i.date_time, hashlib.sha256(z.read(i)).hexdigest())
               for i in z.infolist()}
    with open(src, "rb") as f:
        original_bytes = f.read()
    keep = os.path.join(os.path.dirname(src), "_originals_2026-10-21")
    out = rep.rewrite_bundle(b3, plans["B3"], keep)
    assert out["own_rows"] == 4 and out["foreign_rows"] == 3 and out["members_checked"] == len(old) - 1
    with open(os.path.join(keep, "B3.zip"), "rb") as f:
        assert f.read() == original_bytes, "the kept original is not the original"
    assert os.stat(src).st_mtime_ns == before.st_mtime_ns
    with zipfile.ZipFile(src) as z:
        names = [i.filename for i in z.infolist()]
        assert names == ["manifest.json", "bright_field.tif", "mosaic_cells.csv", rep.LOG_MEMBER,
                         rep.FOREIGN_MEMBER, "labels.npz"]
        for i in z.infolist():
            if i.filename in (rep.LOG_MEMBER, rep.FOREIGN_MEMBER):
                assert (i.compress_type, i.date_time) == old[rep.LOG_MEMBER][1:3]
                continue
            assert (i.CRC, i.compress_type, i.date_time,
                    hashlib.sha256(z.read(i)).hexdigest()) == old[i.filename]
        own, foreign = rep.own_and_foreign_bytes(b3, plans["B3"])
        assert z.read(rep.LOG_MEMBER) == own and z.read(rep.FOREIGN_MEMBER) == foreign
    with pytest.raises(FileExistsError):
        rep.rewrite_bundle(b3, plans["B3"], keep)          # never twice over a kept original


def test_a_well_with_nothing_to_repair_or_refused_is_never_written(experiment):
    wells = rep.read_experiment(str(experiment))
    plans = rep.plan_experiment(wells)
    with pytest.raises(ValueError):
        rep.rewrite_bundle(wells["A2"], plans["A2"], str(experiment / "kept"))
    assert not (experiment / "kept").exists()


def test_a_log_changed_since_it_was_read_is_not_written(experiment):
    wells = rep.read_experiment(str(experiment))
    plans = rep.plan_experiment(wells)
    wells["B3"].lines.append(wells["B3"].lines[-1])            # what was read is not what is on disk now
    with pytest.raises(ValueError, match="changed since it was read"):
        rep.rewrite_bundle(wells["B3"], plans["B3"], str(experiment / "kept"))
    assert not os.path.exists(wells["B3"].path + ".repair-tmp")
