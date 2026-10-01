"""The Qt-free per-color fluorescence reader (`DisplayMixin._read_fl_channel`) — design 2026-09-14 §5.1.

What these pin is the WIRING of the steps that decide which pixels become a color's plane: the row's own
color plane is selected from an RGB file BEFORE any resample (so a lower-resolution RGB export never
allocates three bright-field-size planes), the plane is resampled, a crop well's illumination model is
fitted on THAT color's parent plane, then rotation and the size check. The plane-selection rules
themselves are unit-tested in `raman/imaging/test_fl_slots.py`.

Fixtures are real tiffs written with tifffile, non-square (H != W, neither equal to a plane count), with
DISTINCT values per color plane so a wrong plane cannot pass for the right one.
"""
import numpy as np
import pytest
import tifffile

from raman.targeting import targeting_window as tw

_H, _W = 30, 46


def _rgb(h=_H, w=_W, dtype=np.uint16):
    """(h, w, 3) RGB with distinct, position-varying content per plane: R=1000+, G=2000+, B=3000+."""
    ramp = np.arange(h * w, dtype=np.int64).reshape(h, w) % 97
    return np.stack([1000 + ramp, 2000 + 2 * ramp, 3000 + 3 * ramp], axis=-1).astype(dtype)


def _write_rgb(path, arr):
    tifffile.imwrite(str(path), arr, photometric="rgb", planarconfig="contig")
    return str(path)


def _reader():
    return object.__new__(tw.TargetingWindow)


def test_an_rgb_file_in_the_green_row_uses_exactly_the_green_plane(tmp_path):
    arr = _rgb()
    res = _reader()._read_fl_channel(_write_rgb(tmp_path / "green.tif", arr), (_H, _W), 0, "green")
    assert res["plane"].shape == (_H, _W)
    assert res["plane"].dtype == np.uint16
    assert np.array_equal(res["plane"], arr[..., 1]), "the Green row must read the G plane, not a max"
    assert not np.array_equal(res["plane"], arr.max(axis=-1))
    assert res["collapse"] == "plane" and res["rot"] == 0 and res["capture_field"] is None
    assert res["resampled_from"] is None and res["path"].endswith("green.tif")


def test_each_row_reads_its_own_plane_of_the_same_rgb_file(tmp_path):
    arr = _rgb()
    path = _write_rgb(tmp_path / "rgb.tif", arr)
    got = {key: _reader()._read_fl_channel(path, (_H, _W), 0, key)["plane"]
           for key in ("red", "green", "blue")}
    assert np.array_equal(got["red"], arr[..., 0])
    assert np.array_equal(got["green"], arr[..., 1])
    assert np.array_equal(got["blue"], arr[..., 2])


def test_a_grayscale_file_is_used_as_is(tmp_path):
    g = (np.arange(_H * _W, dtype=np.uint16).reshape(_H, _W) * 3)
    p = tmp_path / "gray.tif"
    tifffile.imwrite(str(p), g, photometric="minisblack")
    res = _reader()._read_fl_channel(str(p), (_H, _W), 0, "red")
    assert np.array_equal(res["plane"], g)
    assert res["plane_sums"] == ()


def test_a_file_whose_signal_is_in_another_plane_is_refused(tmp_path):
    arr = np.zeros((_H, _W, 3), np.uint16)
    arr[..., 2] = 4000                                  # a Blue export...
    with pytest.raises(ValueError):
        _reader()._read_fl_channel(_write_rgb(tmp_path / "blue.tif", arr), (_H, _W), 0, "red")   # ...in the Red row


def test_the_plane_is_selected_before_the_resample_and_matches_resampling_that_plane(tmp_path, monkeypatch):
    """A 1/2-resolution same-field export is upscaled ONE plane at a time — the resampler never sees the
    three-plane array (a 1/3-resolution RGB whole slide would otherwise allocate three bright-field-size
    planes) — and the result is bit-identical to the old per-plane cubic resize of that plane, so
    selecting first changes memory, never values."""
    import cv2
    from raman.imaging import fl_channels as _flc
    real = _flc.resample_fl_to_bf
    shapes = []
    monkeypatch.setattr(_flc, "resample_fl_to_bf", lambda arr, hw: shapes.append(np.shape(arr)) or real(arr, hw))
    small = _rgb(15, 23)
    res = _reader()._read_fl_channel(_write_rgb(tmp_path / "half.tif", small), (_H, _W), 0, "green")
    assert shapes == [(15, 23)], f"the resampler saw {shapes}, not the single selected plane"
    expected = cv2.resize(np.ascontiguousarray(small[..., 1]), (_W, _H), interpolation=cv2.INTER_CUBIC)
    assert res["resampled_from"] == (15, 23)
    assert res["plane"].shape == (_H, _W)
    assert np.array_equal(res["plane"], expected)


def test_a_plane_cut_from_an_rgb_file_does_not_keep_the_whole_file_alive(tmp_path):
    """A resident color must hold ONE plane (design §9). A view into the (H, W, 3) read would keep all
    three planes alive for as long as the color is loaded."""
    res = _reader()._read_fl_channel(_write_rgb(tmp_path / "rgb.tif", _rgb()), (_H, _W), 0, "blue")
    root = res["plane"]
    while root.base is not None:
        root = root.base
    assert root.nbytes == res["plane"].nbytes, "the plane still references the whole RGB buffer"


def test_the_rotation_is_applied_and_echoed(tmp_path):
    sq = _rgb(40, 40)
    path = _write_rgb(tmp_path / "sq.tif", sq)
    res = _reader()._read_fl_channel(path, (40, 40), 1, "red")
    assert np.array_equal(res["plane"], np.rot90(sq[..., 0], k=1))
    assert res["rot"] == 1


def test_a_quarter_turn_that_no_longer_fits_the_bright_field_is_refused(tmp_path):
    with pytest.raises(ValueError):
        _reader()._read_fl_channel(_write_rgb(tmp_path / "rgb.tif", _rgb()), (_H, _W), 1, "red")


def test_a_crop_well_fits_the_illumination_model_on_this_colors_parent_plane(tmp_path, monkeypatch):
    from raman.imaging import fl_channels as _flc
    seen = []
    monkeypatch.setattr(_flc, "estimate_flatfield", lambda img, *a, **k: seen.append(np.array(img)) or "MODEL")
    arr = _rgb()
    roi = (5, 4, 20, 12)                                # (x, y, w, h) in the parent frame
    res = _reader()._read_fl_channel(_write_rgb(tmp_path / "cap.tif", arr), (12, 20), 0, "green",
                                     roi=roi, parent_hw=(_H, _W))
    assert len(seen) == 1 and np.array_equal(seen[0], arr[..., 1]), "fit on THIS color's whole parent plane"
    assert res["capture_field"] == {"model": "MODEL", "shape": (_H, _W), "origin": (5, 4)}
    assert np.array_equal(res["plane"], arr[4:16, 5:25, 1])


def test_a_crop_well_cannot_be_rotated(tmp_path):
    with pytest.raises(ValueError, match="cannot be rotated"):
        _reader()._read_fl_channel(_write_rgb(tmp_path / "cap.tif", _rgb()), (12, 20), 1, "green",
                                   roi=(5, 4, 20, 12), parent_hw=(_H, _W))


def test_the_legacy_reader_keeps_the_max_merge_for_migrated_sessions(monkeypatch):
    """Only a color migrated from a schema-3 session is re-derived this way, so its stored readouts
    reproduce exactly: the per-pixel max over the file's planes, via the unchanged _read_fl_arrays."""
    from raman.imaging import fl_channels
    p0 = np.full((_H, _W), 10, np.uint16); p0[0, 0] = 900
    p1 = np.full((_H, _W), 20, np.uint16); p1[1, 1] = 800
    monkeypatch.setattr(fl_channels, "load_fl_stack", lambda _p: np.stack([p0, p1]))
    res = _reader()._read_fl_channel_legacy("legacy.tif", (_H, _W), 0)
    assert res["collapse"] == "max" and res["rot"] == 0
    assert np.array_equal(res["plane"], np.maximum(p0, p1))
    assert set(res) >= {"path", "plane", "collapse", "plane_sums", "warning", "capture_field",
                        "resampled_from", "rot"}
