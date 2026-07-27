"""Tests for well_view — the per-well record that makes cross-well comparison possible.

Only ONE well is ever resident in memory (a session runs ~1.6 GB; 24 wells would be tens of GB), so a
side-by-side view can never be "materialize both wells". It reads these small records instead: a
downsampled image pair plus the per-cell table, megabytes rather than gigabytes.

Writing them from the start is the whole point — the comparison view is then a pure consumer, adding a
window and no storage. Two properties are load-bearing:

* the record carries its CAPTURE id, which is the recorded basis for claiming two wells' fluorescence
  are comparable, and
* it carries a content SIGNATURE, so a stale record is recomputed rather than shown — re-segmenting or
  excluding a cell changes the table without changing any path.
"""
import numpy as np
import pytest

from raman.session.well_view import VIEW_MAX_EDGE, read_view_record, view_signature, write_view_record


def _cells(n=3):
    return [{"id": i + 1, "x": 10.0 * i, "y": 5.0 * i, "area_px": 100 + i,
             "fl": 20.0 + i, "fl_raw": 25.0 + i, "excluded": (i == 2)} for i in range(n)]


def _state(bf=None, fl_stack=None, cells=None, labels=None):
    return {
        "bf_img": np.zeros((40, 60), dtype=np.float32) if bf is None else bf,
        "fl": {"stack": fl_stack} if fl_stack is not None else {},
        "mosaic_cells": _cells() if cells is None else cells,
        "labels": np.zeros((40, 60), dtype=np.int32) if labels is None else labels,
        "um_per_px": 0.65,
    }


# --- what the record carries ----------------------------------------------------------------------

def test_writes_the_per_cell_table(tmp_path):
    p = tmp_path / "A3.npz"
    write_view_record(_state(), str(p), well_id="A3")
    rec = read_view_record(str(p))
    assert list(rec["cell_id"]) == [1, 2, 3]
    assert rec["x"].tolist() == [0.0, 10.0, 20.0]
    assert rec["area_px"].tolist() == [100.0, 101.0, 102.0]
    assert rec["fl"].tolist() == [20.0, 21.0, 22.0]
    assert rec["fl_raw"].tolist() == [25.0, 26.0, 27.0]
    assert rec["excluded"].tolist() == [0, 0, 1]


def test_keeps_raw_and_corrected_fluorescence_apart(tmp_path):
    """The dual raw/active readout is a data-integrity contract upstream; flattening it here would
    quietly discard the uncorrected values a cross-well comparison may need to re-derive."""
    p = tmp_path / "A3.npz"
    write_view_record(_state(), str(p), well_id="A3")
    rec = read_view_record(str(p))
    assert not np.array_equal(rec["fl"], rec["fl_raw"])


def test_records_the_capture_and_origin_that_license_a_comparison(tmp_path):
    p = tmp_path / "A3.npz"
    write_view_record(_state(), str(p), well_id="A3", capture_id="cap_001", origin=(1380, 80))
    rec = read_view_record(str(p))
    assert str(rec["capture_id"]) == "cap_001"
    assert rec["origin"].tolist() == [1380, 80]
    assert str(rec["well_id"]) == "A3"


def test_a_well_from_its_own_files_records_no_capture(tmp_path):
    """No shared capture means no exposure/gain guarantee — the record must say so rather than leave a
    consumer to assume comparability."""
    p = tmp_path / "A1.npz"
    write_view_record(_state(), str(p), well_id="A1")
    rec = read_view_record(str(p))
    assert str(rec["capture_id"]) == ""


def test_records_the_full_resolution_shape_and_scale(tmp_path):
    p = tmp_path / "A3.npz"
    write_view_record(_state(), str(p), well_id="A3")
    rec = read_view_record(str(p))
    assert rec["full_shape"].tolist() == [40, 60]      # the ORIGINAL size, not the thumbnail's
    assert float(rec["um_per_px"]) == 0.65


# --- the images are thumbnails, not mosaics --------------------------------------------------------

def test_the_brightfield_is_downsampled(tmp_path):
    big = np.zeros((4000, 6000), dtype=np.float32)
    p = tmp_path / "A3.npz"
    write_view_record(_state(bf=big), str(p), well_id="A3")
    rec = read_view_record(str(p))
    assert max(rec["bf"].shape) <= VIEW_MAX_EDGE, "a view record must never embed the full mosaic"
    assert rec["bf"].shape[0] < rec["bf"].shape[1], "aspect ratio must survive the downsample"


def test_a_small_image_is_not_upscaled(tmp_path):
    p = tmp_path / "A3.npz"
    write_view_record(_state(), str(p), well_id="A3")
    assert read_view_record(str(p))["bf"].shape == (40, 60)


def test_fluorescence_is_included_when_present_and_omitted_when_not(tmp_path):
    p1 = tmp_path / "no_fl.npz"
    write_view_record(_state(), str(p1), well_id="A3")
    assert "fl_image" not in read_view_record(str(p1))

    p2 = tmp_path / "with_fl.npz"
    write_view_record(_state(fl_stack=np.ones((40, 60), dtype=np.float32)), str(p2), well_id="A3")
    assert read_view_record(str(p2))["fl_image"].shape == (40, 60)


# --- the staleness signature -----------------------------------------------------------------------

def test_the_signature_changes_when_a_cell_is_excluded(tmp_path):
    """Excluding a cell changes the obs table without touching any path, so a path- or mtime-keyed
    record would go on showing the old one. An excluded cell is dropped from every downstream
    statistic, so a stale record here would misreport the well."""
    before = view_signature(_state())
    cells = _cells()
    cells[0]["excluded"] = True
    assert view_signature(_state(cells=cells)) != before


def test_the_signature_changes_when_the_segmentation_changes(tmp_path):
    before = view_signature(_state())
    relabelled = np.zeros((40, 60), dtype=np.int32)
    relabelled[0, 0] = 7
    assert view_signature(_state(labels=relabelled)) != before


def test_the_signature_is_stable_for_unchanged_inputs():
    assert view_signature(_state()) == view_signature(_state())


def test_the_written_record_carries_its_signature(tmp_path):
    p = tmp_path / "A3.npz"
    st = _state()
    write_view_record(st, str(p), well_id="A3")
    assert str(read_view_record(str(p))["signature"]) == view_signature(st)


# --- refusals --------------------------------------------------------------------------------------

def test_a_well_with_no_brightfield_writes_nothing(tmp_path):
    """Nothing to summarise, and an empty record would read as a real but blank well."""
    p = tmp_path / "A3.npz"
    st = _state()
    st["bf_img"] = None
    assert write_view_record(st, str(p), well_id="A3") is None
    assert not p.exists()


def test_a_well_with_no_cells_still_records_its_image(tmp_path):
    """Segmentation may not have run yet — the images are still worth comparing."""
    p = tmp_path / "A3.npz"
    write_view_record(_state(cells=[]), str(p), well_id="A3")
    rec = read_view_record(str(p))
    assert rec["bf"].shape == (40, 60) and len(rec["cell_id"]) == 0


# --- per-cell fluorescence is a PER-CHANNEL dict, not a scalar -------------------------------------
#
# Found 2026-07-27 after the operator said they could see fluorescence in Explore while the
# cross-well comparison reported none. They were right. A cell carries
# ``fl = {"0": 6368.21}`` — keyed by channel index, because the platform is multi-stain — and this
# module flattened it with ``float(...)``, which raises and became NaN. Every view record ever
# written therefore stored NaN for every cell, and well_summary reported fl_median=None for every
# well: the side-by-side comparison had been silently blind to fluorescence.

def test_a_per_channel_fl_dict_is_read_not_flattened_to_nan():
    """THE bug. The real on-disk shape, straight out of the operator's A5 bundle."""
    from raman.session.well_view import _obs_arrays
    cells = [{"id": 1, "fl": {"0": 6368.21}, "fl_raw": {"0": 6368.21}},
             {"id": 2, "fl": {"0": 2069.52}, "fl_raw": {"0": 2069.52}}]
    out = _obs_arrays(cells)
    assert list(out["fl"]) == pytest.approx([6368.21, 2069.52])
    assert list(out["fl_raw"]) == pytest.approx([6368.21, 2069.52])


def test_every_channel_is_kept_not_just_the_first():
    """The platform predicts MANY stains; a record that kept only one channel would have to be
    rewritten the first time a second stain is imaged."""
    from raman.session.well_view import _obs_arrays
    cells = [{"id": 1, "fl": {"0": 10.0, "1": 20.0}},
             {"id": 2, "fl": {"0": 30.0, "1": 40.0}}]
    out = _obs_arrays(cells)
    assert list(out["fl_channels"]) == ["0", "1"]
    assert out["fl_all"].shape == (2, 2)
    assert out["fl_all"][1, 1] == pytest.approx(40.0)
    # ...and the flat column stays the FIRST channel, which is what well_summary reads.
    assert list(out["fl"]) == pytest.approx([10.0, 30.0])


def test_a_cell_missing_a_channel_is_nan_not_zero():
    """A missing reading is unknown, not dark. Zero would be counted as a real negative by a gate."""
    from raman.session.well_view import _obs_arrays
    import numpy as np
    out = _obs_arrays([{"id": 1, "fl": {"0": 10.0, "1": 20.0}}, {"id": 2, "fl": {"0": 30.0}}])
    assert np.isnan(out["fl_all"][1, 1])


def test_a_legacy_scalar_fl_still_reads():
    """Older sessions stored a bare float; they must not become NaN on the way to a comparison."""
    from raman.session.well_view import _obs_arrays
    out = _obs_arrays([{"id": 1, "fl": 1234.5, "fl_raw": 1234.5}])
    assert out["fl"][0] == pytest.approx(1234.5)


def test_a_cell_with_no_fl_at_all_is_nan():
    from raman.session.well_view import _obs_arrays
    import numpy as np
    out = _obs_arrays([{"id": 1}, {"id": 2, "fl": None}, {"id": 3, "fl": {}}])
    assert np.isnan(out["fl"]).all()


def test_the_round_trip_through_a_real_record_preserves_fluorescence(tmp_path):
    """End to end, because the flattening happened on the WRITE side and nothing downstream could
    tell the difference between 'no fluorescence measured' and 'measured and lost'."""
    import numpy as np
    from raman.session.well_view import write_view_record, read_view_record
    from raman.session.well_compare import well_summary
    state = {"bf_img": np.zeros((40, 40), np.uint16),
             "mosaic_cells": [{"id": i, "x": 1.0, "y": 2.0, "area_px": 300,
                               "fl": {"0": 100.0 * i}, "fl_raw": {"0": 100.0 * i}}
                              for i in range(1, 6)]}
    p = write_view_record(state, str(tmp_path / "A5.npz"), well_id="A5")
    rec = read_view_record(p)
    summary = well_summary(rec)
    assert summary["fl_n"] == 5, "the comparison still sees no fluorescence"
    assert summary["fl_median"] == pytest.approx(300.0)


# --- a cheap "has this well got fluorescence yet?" ------------------------------------------------

def test_record_fl_stats_counts_what_is_measured(tmp_path):
    import numpy as np
    from raman.session.well_view import write_view_record, record_fl_stats
    cells = [{"id": 1, "fl": {"0": 10.0}}, {"id": 2, "fl": {"0": 20.0}}, {"id": 3, "fl": None}]
    p = write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": cells},
                          str(tmp_path / "A1.npz"), well_id="A1")
    assert record_fl_stats(p) == {"n_cells": 3, "n_fl": 2}


def test_record_fl_stats_ignores_excluded_cells(tmp_path):
    """Excluded cells are out of every statistic; counting them here would say a well is ready when
    the cells that carry its readings have been thrown away."""
    import numpy as np
    from raman.session.well_view import write_view_record, record_fl_stats
    cells = [{"id": 1, "fl": {"0": 10.0}, "excluded": True}, {"id": 2, "fl": {"0": 20.0}}]
    p = write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": cells},
                          str(tmp_path / "A1.npz"), well_id="A1")
    assert record_fl_stats(p) == {"n_cells": 1, "n_fl": 1}


def test_record_fl_stats_on_a_missing_or_broken_file_is_none(tmp_path):
    from raman.session.well_view import record_fl_stats
    assert record_fl_stats(str(tmp_path / "nope.npz")) is None
    junk = tmp_path / "junk.npz"; junk.write_bytes(b"nope")
    assert record_fl_stats(str(junk)) is None


def test_read_view_obs_skips_the_images(tmp_path):
    """A gate over a plate reads 24 records; the thumbnails are most of their bytes and a count never
    looks at them."""
    import numpy as np
    from raman.session.well_view import write_view_record, read_view_obs, read_view_record
    state = {"bf_img": np.zeros((900, 900), np.uint16),
             "fl": {"stack": np.zeros((900, 900), np.uint16)},
             "mosaic_cells": [{"id": 1, "x": 1.0, "y": 2.0, "area_px": 5, "fl": {"0": 7.0}}]}
    p = write_view_record(state, str(tmp_path / "A1.npz"), well_id="A1")
    obs = read_view_obs(p)
    assert "bf" not in obs and "fl_image" not in obs
    assert list(obs["fl"]) == [7.0] and str(obs["well_id"]) == "A1"
    # ...and the full reader still returns them, so nothing else changed.
    assert "bf" in read_view_record(p)
