"""Rebuilding a per-well view record from the saved bundle, without opening the well.

Every record written before 2026-07-27 stores NaN for fluorescence: a cell's readout is a per-channel
dict and the writer flattened it with ``float()``, which raises and was swallowed. Records regenerate
on save, but that means opening and saving every well by hand — 24 of them on a full plate, each a
~50 MB bundle and a Cellpose-segmented image. The bundle already holds everything a record needs, so
the repair reads it directly.
"""
import io
import json
import zipfile

import numpy as np
import pytest
import tifffile

from raman.session import view_repair
from raman.session.well_view import read_view_record, write_view_record


def _bundle(path, cells, shape=(40, 40), *, with_fl=True, flatfield=None):
    """A minimal well bundle carrying the members the repair reads."""
    header = ["id", "x_px", "y_px", "area_px", "outline", "excluded", "excl_reason",
              "fl", "fl_raw", "provenance"]
    lines = [",".join(header)]
    for c in cells:
        lines.append(",".join([
            str(c["id"]), str(c["x"]), str(c["y"]), str(c["area_px"]), '"[]"',
            "true" if c.get("excluded") else "false", "",
            '"' + json.dumps(c["fl"]).replace('"', '""') + '"',
            '"' + json.dumps(c["fl"]).replace('"', '""') + '"', "auto"]))
    manifest = {"fluorescence": {"channel_names": [""],
                                 "readout_flatfield": flatfield or {}}}
    bf = np.arange(shape[0] * shape[1], dtype=np.uint16).reshape(shape)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("mosaic_cells.csv", "\n".join(lines))
        zf.writestr("manifest.json", json.dumps(manifest))
        buf = io.BytesIO()
        tifffile.imwrite(buf, bf)
        zf.writestr("bright_field.tif", buf.getvalue())
        if with_fl:
            buf2 = io.BytesIO()
            tifffile.imwrite(buf2, bf)
            zf.writestr("fluorescence.tif", buf2.getvalue())
    return str(path)


def _cells(n=5):
    return [{"id": i, "x": float(i), "y": 2.0, "area_px": 300, "fl": {"0": 100.0 * i}}
            for i in range(1, n + 1)]


# --- reading the bundle ---------------------------------------------------------------------------

def test_bundle_cells_parses_the_per_channel_dict(tmp_path):
    """The exact on-disk shape: fl is JSON in a CSV cell, keyed by channel."""
    p = _bundle(tmp_path / "A5.zip", _cells(3))
    got = view_repair.bundle_cells(p)
    assert [c["id"] for c in got] == [1, 2, 3]
    assert got[1]["fl"] == {"0": 200.0}
    assert got[1]["fl_raw"] == {"0": 200.0}


def test_bundle_cells_carries_the_exclusion_flag(tmp_path):
    """Excluded cells are dropped from every statistic in the app; a repair that lost the flag would
    silently put them back."""
    cells = _cells(3)
    cells[1]["excluded"] = True
    p = _bundle(tmp_path / "A5.zip", cells)
    got = view_repair.bundle_cells(p)
    assert [bool(c["excluded"]) for c in got] == [False, True, False]


# --- deciding what needs repair -------------------------------------------------------------------

def test_a_record_with_cells_but_no_fluorescence_needs_repair(tmp_path):
    state = {"bf_img": np.zeros((20, 20), np.uint16),
             "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is True


def test_a_record_that_already_has_fluorescence_is_left_alone(tmp_path):
    state = {"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(3)}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is False


def test_a_record_with_no_cells_does_not_need_repair(tmp_path):
    """An unsegmented well has nothing to measure; rebuilding it would be work for no change."""
    state = {"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": []}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    assert view_repair.record_needs_repair(p) is False


def test_a_missing_or_unreadable_record_does_not_need_repair(tmp_path):
    assert view_repair.record_needs_repair(str(tmp_path / "nope.npz")) is False
    junk = tmp_path / "junk.npz"
    junk.write_bytes(b"not an npz")
    assert view_repair.record_needs_repair(str(junk)) is False


# --- the rebuild ----------------------------------------------------------------------------------

def test_rebuilding_restores_the_fluorescence(tmp_path):
    """THE repair. A record that reported nothing must come back reporting the real readouts."""
    from raman.session.well_compare import well_summary
    bundle = _bundle(tmp_path / "A5.zip", _cells(5))
    view = str(tmp_path / "A5.npz")
    assert view_repair.rebuild_view_record(bundle, view, well_id="A5") == view
    summary = well_summary(read_view_record(view))
    assert summary["fl_n"] == 5
    assert summary["fl_median"] == pytest.approx(300.0)
    assert summary["well_id"] == "A5"


def test_the_rebuild_records_the_flatfield_scope_from_the_manifest(tmp_path):
    """Whether an illumination correction was applied, and over which frame, is what decides if two
    wells can be compared at all — so it must survive the repair rather than come back blank."""
    bundle = _bundle(tmp_path / "A5.zip", _cells(3),
                     flatfield={"0": {"applied": True, "method": "poly", "scope": "capture"}})
    view = str(tmp_path / "A5.npz")
    view_repair.rebuild_view_record(bundle, view, well_id="A5")
    assert str(read_view_record(view)["flatfield_scope"]) == "capture"


def test_the_rebuild_carries_the_capture_id_it_is_given(tmp_path):
    bundle = _bundle(tmp_path / "A5.zip", _cells(3))
    view = str(tmp_path / "A5.npz")
    view_repair.rebuild_view_record(bundle, view, well_id="A5", capture_id="cap-1")
    assert str(read_view_record(view)["capture_id"]) == "cap-1"


def test_a_bundle_with_no_bright_field_rebuilds_nothing(tmp_path):
    """write_view_record refuses a well with no image, because an empty record reads as a real but
    blank well. The repair must not paper over that."""
    p = tmp_path / "empty.zip"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("manifest.json", "{}")
    assert view_repair.rebuild_view_record(str(p), str(tmp_path / "x.npz"), well_id="A1") is None


# --- the experiment-wide pass ---------------------------------------------------------------------

def test_repairing_an_experiment_fixes_only_what_is_broken(tmp_path):
    """Rebuilding a healthy record is wasted minutes on a 24-well plate, and rewrites a file that had
    nothing wrong with it."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    broken_state = {"bf_img": np.zeros((20, 20), np.uint16),
                    "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]}
    for well in ("A1", "A2"):
        _bundle(exp / "wells" / f"{well}.zip", _cells(4))
    write_view_record(broken_state, str(exp / "views" / "A1.npz"), well_id="A1")
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(4)},
                      str(exp / "views" / "A2.npz"), well_id="A2")
    healthy_before = (exp / "views" / "A2.npz").read_bytes()

    result = view_repair.repair_experiment_views(str(exp))
    assert result["repaired"] == ["A1"], result
    assert (exp / "views" / "A2.npz").read_bytes() == healthy_before, "rewrote a healthy record"
    from raman.session.well_compare import well_summary
    assert well_summary(read_view_record(str(exp / "views" / "A1.npz")))["fl_n"] == 4


def test_a_well_with_no_bundle_is_reported_not_crashed(tmp_path):
    """A record can exist without its bundle (moved, or a partial copy). Say so rather than raise."""
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16),
                       "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 10, "fl": None}]},
                      str(exp / "views" / "A1.npz"), well_id="A1")
    result = view_repair.repair_experiment_views(str(exp))
    assert result["repaired"] == []
    assert "A1" in result["unrepairable"]


def test_repairing_an_experiment_with_nothing_wrong_is_a_no_op(tmp_path):
    exp = tmp_path / "P.rexp"
    (exp / "wells").mkdir(parents=True)
    (exp / "views").mkdir()
    _bundle(exp / "wells" / "A1.zip", _cells(4))
    write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": _cells(4)},
                      str(exp / "views" / "A1.npz"), well_id="A1")
    result = view_repair.repair_experiment_views(str(exp))
    assert result == {"repaired": [], "unrepairable": []}
