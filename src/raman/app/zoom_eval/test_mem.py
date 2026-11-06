"""mem: a peak in a child, the handle check and the cold-read verdict. Windows only where what they ask is. Whether an
eviction really makes a read cold is left out: it depends on the disk, on what else is reading it and on behaviour that is
not documented, so it is run by hand on real files and never in CI (design section 9.2)."""
import os

import pytest
import tifffile

from raman.app.zoom_eval import mem

_windows = pytest.mark.skipif(os.name != "nt", reason="what this asks is Windows behaviour")


def _reads(disk, process):
    return {"disk": "PhysicalDrive2", "disk_read": disk, "process_read": process}


@pytest.mark.parametrize("from_disk, read, verdict", [
    (0, 1000, "WARM"),
    (100, 1000, "WARM"),         # a little background on that disk
    (101, 1000, "MIXED"),
    (899, 1000, "MIXED"),
    (900, 1000, "COLD"),
    (2500, 1000, "COLD"),        # read-ahead: a 3000 px window cost 44 MB off the disk for 18 MB of pixels
    (5000, 0, "WARM"),           # read nothing, so this cannot be called a cold read, whatever the disk did
])
def test_a_read_is_classified_by_the_share_that_came_off_the_disk(from_disk, read, verdict):
    assert mem.classify_read(_reads(10, 20), _reads(10 + from_disk, 20 + read)) == verdict


def test_counters_of_two_disks_cannot_be_compared():
    with pytest.raises(ValueError):
        mem.classify_read(_reads(0, 0), {**_reads(5, 5), "disk": "PhysicalDrive0"})


@_windows
def test_the_counters_see_this_process_read_the_file(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"x" * 300_000)
    before = mem.read_counters(p)
    p.read_bytes()
    after = mem.read_counters(p)
    assert after["process_read"] - before["process_read"] >= 300_000 and after["disk"].startswith("PhysicalDrive")


@_windows
def test_the_peak_is_the_jobs_and_is_above_where_it_ended():
    row = mem.peak_in_child("raman.app.zoom_eval.mem:touch_mb", 150)
    assert row["job"] == "raman.app.zoom_eval.mem:touch_mb" and row["result"] == 150 << 20
    assert row["peak_mb"] >= row["base_mb"] + 140 and row["end_mb"] < row["peak_mb"] - 100


def test_a_job_that_falls_over_raises_and_is_not_a_low_peak():
    with pytest.raises(RuntimeError, match="no_such_job"):
        mem.peak_in_child("raman.app.zoom_eval.mem:no_such_job")


@pytest.fixture
def small_tiff(tmp_path):
    path = tmp_path / "held.tif"
    tifffile.imwrite(str(path), [[1, 2], [3, 4]])
    return path


@_windows
@pytest.mark.parametrize("opener", [lambda p: open(p, "rb"), lambda p: tifffile.TiffFile(str(p))], ids=["open", "tifffile"])
def test_is_held_predicts_os_replace(small_tiff, opener):
    new = small_tiff.with_suffix(".new")
    new.write_bytes(small_tiff.read_bytes())
    held = opener(small_tiff)
    assert mem.is_held(small_tiff)
    with pytest.raises(PermissionError):
        os.replace(new, small_tiff)
    held.close()
    assert not mem.is_held(small_tiff)
    os.replace(new, small_tiff)


@_windows
def test_is_held_cannot_see_a_holder_that_shares_delete_and_the_replace_is_still_refused(small_tiff):
    """The limit its docstring states. False speaks only for holders that did not share delete, as a native program may."""
    new = small_tiff.with_suffix(".new")
    new.write_bytes(small_tiff.read_bytes())
    k32 = mem._kernel32()
    handle, error = mem._try_open(k32, str(small_tiff), mem._GENERIC_READ)      # shares read, write and delete
    assert not error
    try:
        assert not mem.is_held(small_tiff)
        with pytest.raises(PermissionError):
            os.replace(new, small_tiff)
    finally:
        k32.CloseHandle(handle)


@_windows
def test_a_path_that_cannot_be_asked_about_raises_and_is_not_a_file_nobody_holds(tmp_path):
    with pytest.raises(FileNotFoundError):
        mem.is_held(tmp_path / "gone.tif")
    with pytest.raises(FileNotFoundError):
        mem.evict(tmp_path / "gone.tif")


@_windows
def test_evict_changes_nothing_and_lets_go(small_tiff):
    before = small_tiff.read_bytes(), small_tiff.stat().st_mtime_ns
    mem.evict(small_tiff)
    assert (small_tiff.read_bytes(), small_tiff.stat().st_mtime_ns) == before and not mem.is_held(small_tiff)
