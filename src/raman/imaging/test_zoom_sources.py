"""zoom_sources: the Zoom Figure tab's file reader, on small TIFFs written here with tifffile.

The references are independent of the code under test: brute-force sums for an area average, the contract's
formulas for enlarging, and ``np.bincount`` for a histogram. Imports neither Qt nor napari, so these tests also
run under ``C:\\Python314`` for parity (``--noconftest``)."""
import dataclasses
import hashlib
import itertools
import os
import shutil
import struct
import subprocess
import sys

import numpy as np
import pytest
import tifffile

from raman.imaging import zoom_sources as zs
from raman.imaging.zoom_sources import (FileChanged, canvas_fit, identity, orient, overview_factor, pyramid_window,
                                        read_window, scan, to_file_rect)

_RNG = np.random.default_rng(14)
_BRIGHT = _RNG.integers(20000, 50000, (64, 80), dtype=np.uint16)
_NUCLEI = np.zeros((64, 80), np.uint16)
_NUCLEI[10:20, 10:20] = 40000
_NUCLEI[30:44, 50:60] = 65535


def _rgb(r=None, g=None, b=None):
    empty = np.zeros_like(_BRIGHT)
    return np.dstack([empty if p is None else p for p in (r, g, b)])


GRAY = _BRIGHT
BLUE_ONLY = _rgb(b=_NUCLEI)
GREEN_ONLY = _rgb(g=_NUCLEI)
RED_ONLY = _rgb(r=_NUCLEI)
RGG_B = _rgb(_BRIGHT, _BRIGHT, np.maximum(_BRIGHT, _NUCLEI))
ALL_DIFFERENT = _rgb(_BRIGHT, _BRIGHT // 2, _NUCLEI)
ALL_ZERO = _rgb()
R_EQ_G_EQ_B = _rgb(_BRIGHT, _BRIGHT, _BRIGHT)


def _shares(blue_share):
    """An RGB file whose blue plane holds exactly ``blue_share`` of the sum."""
    return _rgb(r=np.full_like(_BRIGHT, round(10000 * (1 - blue_share))), b=np.full_like(_BRIGHT, round(10000 * blue_share)))


def _write(path, arr, **kw):
    if arr.ndim == 3 and "photometric" not in kw:
        kw["photometric"] = "rgb"
    tifffile.imwrite(str(path), arr, **kw)
    return str(path)


@pytest.fixture
def make_tiff(tmp_path):
    def make(arr, **kw):
        return _write(tmp_path / f"made_{len(list(tmp_path.iterdir()))}.tif", arr, **kw)
    return make


_PIXELS = _RNG.integers(0, 60000, (256, 320, 3), dtype=np.uint16)


@pytest.fixture
def tiled_tiff(tmp_path):
    return identity(_write(tmp_path / "tiled.tif", _PIXELS, tile=(64, 64)))


@pytest.fixture
def deflate_strips_tiff(tmp_path):
    return identity(_write(tmp_path / "deflate.tif", _PIXELS, compression="zlib", rowsperstrip=1))


_X_RAMP = np.tile(np.arange(300, dtype=np.uint16), (200, 1))


@pytest.fixture
def coord_tiff(tmp_path):
    """A gray file whose every pixel holds its own x."""
    return identity(_write(tmp_path / "coord.tif", _X_RAMP, tile=(32, 32)))


@pytest.fixture
def blue_with_hot_green(tmp_path):
    hot = BLUE_ONLY.copy()
    hot[3, 3:9, 1] = 65535                                # saturated pixels in a plane with no signal
    return _write(tmp_path / "hot.tif", hot)


@pytest.fixture
def two_page_lzw(tmp_path):
    p = tmp_path / "two_page.tif"
    full = np.zeros((480, 640, 3), np.uint16)
    full[..., 2] = 7
    with tifffile.TiffWriter(str(p)) as tw:
        tw.write(full, photometric="rgb", compression="lzw", rowsperstrip=1)
        tw.write(np.full((60, 80, 3), 60000, np.uint16), photometric="rgb", compression="lzw", subfiletype=1)
    return str(p)


def copy_of(ident):
    copy = ident.path + ".copy"
    shutil.copyfile(ident.path, copy)
    return copy


def rewrite_same_size(path):
    """A save that keeps the size, as a real one does (size follows the tile grid), a moment later."""
    with open(path, "rb") as f:
        body = bytearray(f.read())
    st = os.stat(path)
    body[-1] ^= 0xFF
    with open(path, "wb") as f:
        f.write(body)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


# ---- windows ------------------------------------------------------------------------------------------------


def test_window_wholly_outside_the_file_is_blank_not_an_error(coord_tiff):
    v, cov = read_window(coord_tiff, 0, 5000, 5000, 100, 100, out_w=50, out_h=50)
    assert cov.max() == 0 and v.max() == 0


def test_window_hanging_off_the_edge_does_not_smear(coord_tiff):
    v, cov = read_window(coord_tiff, 0, -10, 0, 40, 40, out_w=40, out_h=40)
    assert cov[:, :10].max() == 0 and v[:, 10:].max() > 0
    assert v[:, :10].max() == 0                           # blank, not the file's first column repeated


def test_compressed_and_tiled_agree(tiled_tiff, deflate_strips_tiff):
    a, _ = read_window(tiled_tiff, 0, 10, 10, 100, 100, out_w=50, out_h=50)
    b, _ = read_window(deflate_strips_tiff, 0, 10, 10, 100, 100, out_w=50, out_h=50)
    assert np.array_equal(a, b)


def _true_area_mean(a, x, y, w, h, out_w, out_h):
    """Each output cell's mean over the file pixels it covers, and how much of it they cover, by brute force:
    every pixel is blown up so that each cell is a whole number of sub-pixels, then plain sums. No table, no cv2."""
    win, seen = np.zeros((h, w)), np.zeros((h, w))
    fx0, fy0, fx1, fy1 = max(x, 0), max(y, 0), min(x + w, a.shape[1]), min(y + h, a.shape[0])
    if fx1 > fx0 and fy1 > fy0:
        win[fy0 - y:fy1 - y, fx0 - x:fx1 - x] = a[fy0:fy1, fx0:fx1]
        seen[fy0 - y:fy1 - y, fx0 - x:fx1 - x] = 1

    def cells(m):
        return np.repeat(np.repeat(m, out_h, axis=0), out_w, axis=1).reshape(out_h, h, out_w, w).sum(axis=(1, 3))

    total, covered = cells(win), cells(seen)
    return np.divide(total, covered, out=np.zeros_like(total), where=covered > 0), covered / (h * w)


@pytest.mark.parametrize("route", ["read_window", "tool_table"])
@pytest.mark.parametrize("x, y, w, h, out_w, out_h", [
    (10, 10, 40, 40, 20, 20),      # whole factor, inside
    (7, 9, 37, 41, 13, 17),        # fractional factor, inside
    (-9, -5, 40, 40, 13, 17),      # hanging over the top left, fractional
    (290, 170, 40, 40, 16, 16),    # hanging over the bottom right
    (-30, 170, 37, 41, 11, 13),    # one small corner of the file in the window
])
def test_a_reduced_window_is_the_true_mean_of_the_pixels_it_covers(tmp_path, route, x, y, w, h, out_w, out_h):
    a = _RNG.integers(0, 60000, (200, 300), dtype=np.uint16)
    ident = identity(_write(tmp_path / "r.tif", a, tile=(32, 32)))
    if route == "read_window":
        v, cov = read_window(ident, 0, x, y, w, h, out_w=out_w, out_h=out_h)
    else:
        v, cov = zs._table_resample(a.astype(np.float32), x, y, w, h, out_w, out_h, 300, 200, "bilinear")
    want_v, want_cov = _true_area_mean(a, x, y, w, h, out_w, out_h)
    assert v.dtype == np.float32 and cov.dtype == np.float32
    assert np.allclose(cov, want_cov, atol=1e-5)
    assert np.allclose(v, want_v, rtol=0, atol=0.05)


@pytest.mark.parametrize("interp, want", [
    ("bilinear", np.clip(20 + (np.arange(20) + 0.5) * 0.5 - 0.5, 20, 29)),
    ("nearest", np.floor(20 + (np.arange(20) + 0.5) * 0.5)),
])
def test_an_enlarged_window_follows_the_contract_and_never_reads_outside_it(coord_tiff, interp, want):
    v, cov = read_window(coord_tiff, 0, 20, 20, 10, 10, out_w=20, out_h=20, interp=interp)
    assert np.array_equal(v[0], want.astype(np.float32)) and cov.min() == 1


@pytest.mark.parametrize("interp", ["bilinear", "nearest"])
def test_an_enlarged_window_hanging_off_the_edge_does_not_smear(coord_tiff, interp):
    v, cov = read_window(coord_tiff, 0, 295, 0, 10, 10, out_w=20, out_h=20, interp=interp)    # the file ends at x = 300
    assert cov[:, 10:].max() == 0 and v[:, 10:].max() == 0
    assert cov[:, :10].min() == 1 and v[:, 9].max() == 299


def test_one_axis_reduced_while_the_other_is_enlarged(coord_tiff):
    v, cov = read_window(coord_tiff, 0, 100, 20, 40, 10, out_w=20, out_h=20)
    assert np.array_equal(v[3], (100.5 + 2 * np.arange(20)).astype(np.float32)) and cov.min() == 1


def test_values_stay_raw_float_and_a_non_finite_pixel_reads_zero(make_tiff):
    a = np.array([[-5.0, 1e6, np.nan, np.inf]], np.float32).repeat(4, axis=0)
    ident = identity(make_tiff(a))
    v, _ = read_window(ident, 0, 0, 0, 4, 4, out_w=4, out_h=4)
    assert v[0].tolist() == [-5.0, 1e6, 0.0, 0.0]         # no clamp to a contrast or a data range
    s = scan(ident.path)
    assert s.value_range == (-5.0, 1e6) and s.hists[0].sum() == 16


def test_a_request_that_cannot_mean_anything_is_refused(tiled_tiff):
    for plane, w, out_h in ((3, 10, 10), (None, 10, 10), (0, 0, 10), (0, 10, 0)):
        with pytest.raises(ValueError):
            read_window(tiled_tiff, plane, 0, 0, w, 10, out_w=10, out_h=out_h)


# ---- what a file is -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("planes, kind", [(GRAY, "gray"), (BLUE_ONLY, "stain"), (RGG_B, "overlay"), (ALL_ZERO, "empty"), (R_EQ_G_EQ_B, "gray")])
def test_kinds(make_tiff, planes, kind):
    assert scan(make_tiff(planes)).kind == kind


@pytest.mark.parametrize("planes, kind, plane", [
    (R_EQ_G_EQ_B, "gray", 0), (GREEN_ONLY, "stain", 1), (ALL_DIFFERENT, "overlay", None),
    (_shares(0.95), "stain", 2), (_shares(0.94), "overlay", None), (np.zeros((64, 80), np.uint16), "empty", None),
])
def test_the_plane_and_the_95_percent_rule(make_tiff, planes, kind, plane):
    s = scan(make_tiff(planes))
    assert (s.kind, s.plane) == (kind, plane)


_ONE_PIXEL_OFF_GRAY = R_EQ_G_EQ_B.copy()
_ONE_PIXEL_OFF_GRAY[2, 3, 2] += 1
_FLOAT_BLUE_ONE_RED_ROW = _rgb(b=_BRIGHT).astype(np.float32)
_FLOAT_BLUE_ONE_RED_ROW[60, :, 0] = 35000


# 16 batches each, where the files above are one batch and compare their planes only once.
@pytest.mark.parametrize("planes, kind, plane", [
    (RED_ONLY, "stain", 0),                    # G and B never match R while it has signal, and do once it has none
    (BLUE_ONLY, "stain", 2),                   # B matches R in the batches past the nuclei, and only there
    (_ONE_PIXEL_OFF_GRAY, "overlay", None),    # one pixel in the first batch is all that makes it not gray
    (_FLOAT_BLUE_ONE_RED_ROW, "stain", 2),     # a running sum: 98% blue, though its last batch alone is 80%
])
def test_the_kind_comes_from_every_batch(make_tiff, planes, kind, plane):
    s = scan(make_tiff(planes, rowsperstrip=4), batch_rows=4)
    assert (s.kind, s.plane) == (kind, plane)


def test_hot_pixels_in_an_empty_plane_do_not_change_the_kind(blue_with_hot_green):
    assert scan(blue_with_hot_green).kind == "stain"


def test_thumbnail_page_is_not_picked_up(two_page_lzw):
    assert scan(two_page_lzw).shape[:2] == (480, 640)


def test_a_z_stack_is_its_first_page(make_tiff):
    stack = np.stack([np.full((20, 30), 100 * (i + 1), np.uint16) for i in range(4)])
    p = make_tiff(stack, photometric="minisblack")
    s = scan(p)
    assert s.shape == (20, 30) and s.hists[0][100] == 600 and s.hists[0][200] == 0
    assert read_window(identity(p), 0, 0, 0, 30, 20, out_w=30, out_h=20)[0].max() == 100


def test_min_is_white_is_reported_and_the_values_stay_raw(make_tiff):
    a = np.full((10, 12), 5, np.uint8)
    s = scan(make_tiff(a, photometric="miniswhite"))
    assert s.min_is_white is True and s.photometric == "miniswhite" and s.hists[0][5] == 120


def test_more_samples_than_a_picture_has_is_refused(make_tiff):
    p = make_tiff(np.zeros((20, 30, 5), np.uint16), photometric="minisblack", planarconfig="contig")
    with pytest.raises(ValueError, match="5 samples"):
        scan(p)


# ---- the one streaming pass ---------------------------------------------------------------------------------


def test_histograms_count_every_pixel_of_every_plane(make_tiff):
    s = scan(make_tiff(ALL_DIFFERENT, tile=(16, 16)))
    for p in range(3):
        assert np.array_equal(s.hists[p], np.bincount(ALL_DIFFERENT[..., p].ravel(), minlength=65536))
    assert s.plane_shares == pytest.approx([ALL_DIFFERENT[..., p].sum() / ALL_DIFFERENT.sum() for p in range(3)])


def test_integer_bins_and_range_follow_the_data_type(make_tiff):
    for dtype, bins, value_range in ((np.uint8, 256, (0, 255)), (np.uint16, 65536, (0, 65535))):
        s = scan(make_tiff(_BRIGHT.astype(dtype)))
        assert s.dtype == np.dtype(dtype).name and len(s.hists[0]) == bins and s.value_range == value_range


def test_float_bins_use_the_files_own_range_and_a_constant_file_is_lo_to_lo_plus_one(make_tiff):
    a = np.linspace(-2.0, 6.0, 80 * 64, dtype=np.float32).reshape(64, 80)
    a[30:38] = 0                                          # padding: whole batches of zeros, whose bin is not bin 0 here
    s = scan(make_tiff(a, rowsperstrip=2), batch_rows=2)
    assert s.value_range == (-2.0, 6.0) and len(s.hists[0]) == 65536
    want = np.bincount(np.floor((a.astype(np.float64) + 2.0) * 65535 / 8.0 + 0.5).astype(np.int64).ravel(), minlength=65536)
    assert np.array_equal(s.hists[0], want)
    assert scan(make_tiff(np.full((8, 8), 3.0, np.float32))).value_range == (3.0, 4.0)


def test_overview_factor_is_the_tools():
    for w, h, f in ((11043, 11214, 6), (11576, 11275, 6), (2048, 100, 1), (100, 2049, 2)):
        assert overview_factor(w, h) == f


def _cell_means(a, size):
    """Brute force: the mean of each size x size cell over the pixels it really has, rounded as the tool rounds."""
    H, W = a.shape
    out = np.zeros((-(-H // size), -(-W // size)), a.dtype)
    for r in range(out.shape[0]):
        for c in range(out.shape[1]):
            out[r, c] = np.floor(a[r * size:(r + 1) * size, c * size:(c + 1) * size].mean() + 0.5)
    return out


# Sizes that are no multiple of any cell, read in batches that end part way through a cell.
_TEXTURE = _RNG.integers(0, 65535, (101, 134), dtype=np.uint16)


@pytest.mark.parametrize("batch_rows", [1, 7, 1000])
def test_overview_and_pyramid_are_true_means_whatever_the_batches(make_tiff, monkeypatch, batch_rows):
    monkeypatch.setattr(zs, "_OVERVIEW_TARGET", 45)
    s = scan(make_tiff(_TEXTURE, rowsperstrip=3), batch_rows=batch_rows)
    assert s.f == 3 and np.array_equal(s.overview[0], _cell_means(_TEXTURE, 3))
    for level in (4, 8, 16, 32):
        assert np.array_equal(s.pyramid[0][level], _cell_means(_TEXTURE, level)), level


@pytest.mark.parametrize("planes, stored, shared", [
    (BLUE_ONLY, {2}, []),                # the empty planes hold nothing
    (RGG_B, {0, 1, 2}, [(0, 1)]),        # G is R, one array
    (R_EQ_G_EQ_B, {0, 1, 2}, [(0, 1), (0, 2)]),
])
def test_all_zero_planes_are_dropped_and_a_duplicated_plane_is_one_array(make_tiff, planes, stored, shared):
    s = scan(make_tiff(planes))
    assert set(s.pyramid) == set(s.overview) == stored and len(s.hists) == 3
    for a, b in shared:
        assert s.overview[b] is s.overview[a] and s.pyramid[b] is s.pyramid[a]


_LAYOUTS = {
    "tiled": dict(tile=(64, 64)),
    "lzw_predictor_strips": dict(compression="lzw", predictor=True, rowsperstrip=1),
    "deflate_strips": dict(compression="zlib", rowsperstrip=14),
    "one_strip_classic": dict(rowsperstrip=256, bigtiff=False),
    "planes_stored_apart": dict(tile=(64, 64), planarconfig="separate"),
    "big_endian": dict(tile=(64, 64), byteorder=">"),
    "one_tile_larger_than_the_image": dict(tile=(512, 512)),
}


@pytest.mark.parametrize("name", sorted(_LAYOUTS))
def test_every_layout_reads_the_same_pixels(tmp_path, name):
    kw = _LAYOUTS[name]
    p = _write(tmp_path / f"{name}.tif", np.moveaxis(_PIXELS, -1, 0) if kw.get("planarconfig") else _PIXELS, **kw)
    got, ident = scan(p), identity(p)
    assert got.shape == (256, 320, 3) and got.f == 1
    for k in range(3):
        truth = _PIXELS[..., k]
        assert np.array_equal(got.hists[k], np.bincount(truth.ravel(), minlength=65536))
        assert np.array_equal(got.overview[k], truth) and np.array_equal(got.pyramid[k][8], _cell_means(truth, 8))
        v, cov = read_window(ident, k, 30, 40, 100, 90, out_w=100, out_h=90)
        assert np.array_equal(v, truth[40:130, 30:130]) and cov.min() == 1


def test_progress_reaches_the_end_and_a_stop_returns_nothing(tiled_tiff):
    with tifffile.TiffFile(tiled_tiff.path) as tf:
        pixel_bytes = sum(tf.pages[0].databytecounts)
    seen = []
    s = scan(tiled_tiff.path, on_progress=lambda done, total: seen.append((done, total)))
    assert s.identity == tiled_tiff and seen[-1] == (pixel_bytes, pixel_bytes)
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)
    assert scan(tiled_tiff.path, should_stop=lambda: True) is None


@pytest.mark.parametrize("a", [_NUCLEI, _NUCLEI.astype(np.float32)])     # a float file's stop lands in its range pass
def test_a_stop_part_way_through_a_pass_returns_nothing(make_tiff, a):
    calls = []
    assert scan(make_tiff(a, rowsperstrip=4), batch_rows=4, should_stop=lambda: calls.append(1) or len(calls) > 3) is None
    assert len(calls) == 4


def test_a_float_files_two_passes_end_at_the_total(make_tiff):
    seen = []
    scan(make_tiff(_NUCLEI.astype(np.float32), rowsperstrip=4), batch_rows=4, on_progress=lambda done, total: seen.append((done, total)))
    assert seen[-1][0] == seen[-1][1]
    assert [d for d, _ in seen] == sorted(d for d, _ in seen)    # one bar across both passes, not twice from zero


# ---- letting go of the file ---------------------------------------------------------------------------------


def test_a_held_read_lets_go(tiled_tiff):
    read_window(tiled_tiff, 0, 0, 0, 100, 100, out_w=50, out_h=50)
    os.replace(copy_of(tiled_tiff), tiled_tiff.path)


def test_a_pass_lets_go_between_batches_and_notices_the_file_changed(tiled_tiff):
    """os.replace is refused on Windows while anything holds the file, so this replace is the proof."""
    replaced = []

    def save_during_the_pass(done, total):
        if not replaced:
            copy = copy_of(tiled_tiff)
            st = os.stat(tiled_tiff.path)
            os.utime(copy, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
            os.replace(copy, tiled_tiff.path)
            replaced.append(True)

    with pytest.raises(FileChanged):
        scan(tiled_tiff.path, on_progress=save_during_the_pass)


def test_file_changed_names_its_file_and_keeps_its_sentence():
    """A measure reads two files, and ``filename`` is how an OSError says which. Python's own message for an OSError
    with a filename and no errno is ``[Errno None] None: 'x.tif'``, so the sentence has to be kept on purpose."""
    changed = FileChanged("x.tif")
    assert changed.filename == "x.tif" and str(changed) == "x.tif changed since it was read."


def _save_on_the_third_open(ident):
    """An ``open`` that lands a save just before its third call, which on Windows only a reader that let go allows."""
    opens = []

    def opener(*a, **k):
        opens.append(1)
        if len(opens) == 3:
            copy = copy_of(ident)
            st = os.stat(ident.path)
            os.utime(copy, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
            os.replace(copy, ident.path)
        return open(*a, **k)
    return opener


def test_a_long_window_lets_go_between_batches(tiled_tiff, monkeypatch):
    whole = read_window(tiled_tiff, 1, 10, 3, 200, 200, out_w=50, out_h=50)[0]
    monkeypatch.setattr(zs, "_WINDOW_BATCH_ROWS", 16)
    assert np.array_equal(read_window(tiled_tiff, 1, 10, 3, 200, 200, out_w=50, out_h=50)[0], whole)
    monkeypatch.setattr(zs, "open", _save_on_the_third_open(tiled_tiff), raising=False)
    with pytest.raises(FileChanged):
        read_window(tiled_tiff, 1, 10, 3, 200, 200, out_w=50, out_h=50)


def test_a_hash_lets_go_between_batches(tiled_tiff, monkeypatch):
    monkeypatch.setattr(zs, "_HASH_BATCH_BYTES", 1000)    # the real one is 64 MB, far past any file written here
    monkeypatch.setattr(zs, "open", _save_on_the_third_open(tiled_tiff), raising=False)
    with pytest.raises(FileChanged):
        identity(tiled_tiff.path, with_hash=True)


def test_a_hash_digests_with_the_file_closed(tiled_tiff, monkeypatch):
    """The reading holds the file and the digesting need not. Hashing inside the hold left a save a gap of microseconds
    between batches: 5 of 5 refused at 5 s on a 761 MB copy read at USB speed, and 5 of 5 landed once it was moved out."""
    monkeypatch.setattr(zs, "_HASH_BATCH_BYTES", 1000)    # the real one is 64 MB, far past any file written here
    handles, real_sha256 = [], hashlib.sha256

    def recording_open(*a, **k):
        handles.append(open(*a, **k))
        return handles[-1]

    class Spy:
        def __init__(self):
            self.real = real_sha256()

        def update(self, data):
            assert handles and all(fh.closed for fh in handles)
            self.real.update(data)

        def hexdigest(self):
            return self.real.hexdigest()

    monkeypatch.setattr(zs, "open", recording_open, raising=False)
    monkeypatch.setattr(zs.hashlib, "sha256", Spy)
    assert identity(tiled_tiff.path, with_hash=True).sha256
    assert len(handles) > 1


#: A BigTIFF header whose first directory is past the end, the shape of a Keyence file cut short: its directory is at its
#: end (150,994,960 of 150,999,943 bytes on the real P4 F1 DIC), so it is lost to a cut anywhere short of that.
_NO_DIRECTORY = b"II+\x00\x08\x00\x00\x00" + struct.pack("<Q", 1 << 30) + bytes(4096)


def _in_its_table(ident, table):
    """A file's bytes, cut inside one of the tables saying where its tiles are and how long."""
    with tifffile.TiffFile(ident.path) as tf:
        at = tf.pages[0].tags[table].valueoffset
    with open(ident.path, "rb") as f:
        return f.read(at + 8)


@pytest.mark.parametrize("read", [scan, lambda p: read_window(identity(p), 0, 0, 0, 10, 10, out_w=10, out_h=10)],
                         ids=["scan", "read_window"])
@pytest.mark.parametrize("cut", [lambda ident: _NO_DIRECTORY, lambda ident: _in_its_table(ident, "TileOffsets"),
                                 lambda ident: _in_its_table(ident, "TileByteCounts")],
                         ids=["no_directory", "tile_offsets", "tile_byte_counts"])
def test_a_file_that_lost_its_directory_says_so_by_name(tiled_tiff, tmp_path, read, cut):
    """tifffile only logs these. No series read as a bare IndexError with no path, a page with no offsets read as a blank
    picture, with nothing to say the file was cut, and one with no byte counts as an IndexError from a scan."""
    path = tmp_path / "cut.tif"
    path.write_bytes(cut(tiled_tiff))
    with pytest.raises(ValueError, match="cut short") as caught:
        read(path)
    assert str(path) in str(caught.value)


def test_changed_file_is_noticed(tiled_tiff):
    rewrite_same_size(tiled_tiff.path)
    with pytest.raises(FileChanged):
        read_window(tiled_tiff, 0, 0, 0, 10, 10, out_w=10, out_h=10)


def test_a_vanished_file_is_an_error_not_a_blank(tiled_tiff):
    os.remove(tiled_tiff.path)
    with pytest.raises(OSError):
        read_window(tiled_tiff, 0, 0, 0, 10, 10, out_w=10, out_h=10)


def _refuse_twice(real):
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) <= 2:
            raise PermissionError(13, "held by a save")
        return real(*a, **k)
    return flaky, calls


def test_a_permission_error_on_open_is_retried(tiled_tiff, monkeypatch):
    flaky, calls = _refuse_twice(open)
    monkeypatch.setattr(zs, "open", flaky, raising=False)
    monkeypatch.setattr(zs, "_OPEN_WAIT_S", 0.001)
    read_window(tiled_tiff, 0, 0, 0, 10, 10, out_w=10, out_h=10)
    assert len(calls) > 2


def test_a_permission_error_that_lasts_is_raised(tiled_tiff, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError(13, "held")
    monkeypatch.setattr(zs, "open", refuse, raising=False)
    monkeypatch.setattr(zs, "_OPEN_BUDGET_S", 0.01)
    monkeypatch.setattr(zs, "_OPEN_WAIT_S", 0.001)
    with pytest.raises(PermissionError):
        read_window(tiled_tiff, 0, 0, 0, 10, 10, out_w=10, out_h=10)


def test_identity_hashes_only_when_asked(tiled_tiff):
    assert tiled_tiff.sha256 is None
    with open(tiled_tiff.path, "rb") as f:
        want = hashlib.sha256(f.read()).hexdigest()
    assert identity(tiled_tiff.path, with_hash=True) == dataclasses.replace(tiled_tiff, sha256=want)


def test_a_hash_read_in_batches_is_the_files_hash(make_tiff, monkeypatch):
    p = make_tiff(_NUCLEI)
    monkeypatch.setattr(zs, "_HASH_BATCH_BYTES", 1000)    # the real one is 64 MB, far past any file written here
    with open(p, "rb") as f:
        assert identity(p, with_hash=True).sha256 == hashlib.sha256(f.read()).hexdigest()


# ---- the pyramid --------------------------------------------------------------------------------------------


_SLOPE = np.fromfunction(lambda r, c: 3 * c + 5 * r, (202, 302), dtype=np.int64).astype(np.uint16)


def _slope_at_cell_centres(x, y, w, h, out_w, out_h):
    """What _SLOPE holds at each output cell's centre, a pixel's own value being at that pixel's centre."""
    return 3 * (x + (np.arange(out_w) + 0.5) * w / out_w - 0.5) + 5 * (y + (np.arange(out_h) + 0.5) * h / out_h - 0.5)[:, None]


@pytest.fixture
def slope_scan(make_tiff):
    return scan(make_tiff(_SLOPE))


@pytest.mark.parametrize("x, y, w, h, out_w, out_h", [
    (102, 50, 160, 120, 40, 30),     # half a level 4 cell off on both axes: a shift of 2 px would read 6 and 10 off
    (102, 20, 160, 160, 10, 10),     # level 16
    (30, 26, 80, 80, 40, 40),        # reduced 2 times, from factor 1
])
def test_pyramid_window_honours_fractional_offsets(slope_scan, x, y, w, h, out_w, out_h):
    v, cov = pyramid_window(slope_scan, 0, x, y, w, h, out_w, out_h)
    assert v.dtype == np.float32 and cov.min() == 1 and v.shape == (out_h, out_w)
    assert abs(v - _slope_at_cell_centres(x, y, w, h, out_w, out_h)).max() <= 1.0


def test_pyramid_window_enlarged_from_a_coarse_level_keeps_its_fraction_and_is_bilinear(make_tiff, monkeypatch):
    monkeypatch.setattr(zs, "_OVERVIEW_TARGET", 40)       # f = 1 would read the file's own pixels, never a coarse level
    s = scan(make_tiff(_SLOPE))
    assert s.f == 8
    window = 102, 50, 40, 30, 160, 120                    # 4 times enlarged: level 4, half a cell off on both axes
    v, cov = pyramid_window(s, 0, *window)
    assert cov.min() == 1
    assert abs(v - _slope_at_cell_centres(*window))[:112].max() <= 1.0
    # Row 112 is past the centre of the window's last cell. A pyramid level runs on beyond the window, so only the
    # clamp keeps a drag frame from reading what the settled picture cannot: the contract's bottom edge.
    assert np.array_equal(v[112:], np.tile(v[112], (8, 1)))


def test_pyramid_window_blank_outside_and_no_smear_at_the_true_file_edge(slope_scan):
    v, cov = pyramid_window(slope_scan, 0, 5000, 5000, 80, 80, 20, 20)
    assert cov.max() == 0 and v.max() == 0
    v, cov = pyramid_window(slope_scan, 0, 270, 0, 80, 80, 20, 20)        # file ends at 302, part way through a cell
    assert cov[:, :8].min() == 1 and cov[:, 8:].max() == 0 and v[:, 8:].max() == 0 and v[:, :8].min() > 0


def test_pyramid_window_reads_a_dropped_plane_as_zeros_inside_the_file(make_tiff):
    s = scan(make_tiff(BLUE_ONLY))
    v, cov = pyramid_window(s, 0, -8, 0, 32, 32, 8, 8)
    assert v.max() == 0 and cov[:, :2].max() == 0 and cov[:, 2:].min() == 1
    assert pyramid_window(s, 2, 0, 0, 32, 32, 8, 8)[0].max() > 0


def test_the_level_is_the_coarsest_that_does_not_enlarge():
    for ratio, f, level in ((1, 6, 4), (5, 6, 4), (6, 6, 6), (7.9, 6, 6), (8, 6, 8), (40, 6, 32), (1, 1, 1), (3, 2, 2)):
        assert zs._pick_level(ratio, f) == level


# ---- orientation and canvas ---------------------------------------------------------------------------------


ALL_16 = list(itertools.product((False, True), (False, True), (0, 90, 180, 270)))
W, H = 30, 20
A = np.arange(W * H).reshape(H, W)


def random_boxes():
    rng = np.random.default_rng(5)
    return [tuple(int(n) for n in (rng.integers(0, 10), rng.integers(0, 10), rng.integers(1, 11), rng.integers(1, 11))) for _ in range(4)]


def crop(arr, box):
    x, y, w, h = box
    return arr[y:y + h, x:x + w]


@pytest.mark.parametrize("flip_h, flip_v, rot", ALL_16)
def test_inverse_matches_the_forward_array_transform(flip_h, flip_v, rot):
    for box in random_boxes():
        rx, ry, rw, rh = to_file_rect(box, W, H, flip_h, flip_v, rot)
        assert np.array_equal(orient(A[ry:ry + rh, rx:rx + rw], flip_h, flip_v, rot), crop(orient(A, flip_h, flip_v, rot), box))


def test_to_file_rect_takes_a_stored_box():
    assert to_file_rect({"x": 1, "y": 2, "w": 3, "h": 4}, W, H, True, False, 270) == to_file_rect((1, 2, 3, 4), W, H, True, False, 270)


def test_canvas_fit_follows_the_apps_rules():
    for reference, shape, confirmed, fit in (((1485, 1981), (1485, 1981), False, "exact"),
                                             ((11214, 11043), (11167, 11014, 3), False, "canvas"),
                                             ((9216, 10199), (8908, 10088, 3), False, None),  # P4 D1, 3.3% fewer rows
                                             ((9216, 10199), (8908, 10088, 3), True, "canvas"),
                                             ((3000, 3000), (1000, 1000), False, "resampled")):
        assert canvas_fit(reference, shape, confirmed=confirmed) == fit


def test_the_reader_pulls_in_neither_qt_nor_napari(tiled_tiff):
    code = ("import sys; from raman.imaging import zoom_sources as z; i = z.identity(sys.argv[1]); s = z.scan(i.path);"
            "z.read_window(i, 0, 0, 0, 40, 40, out_w=10, out_h=10); z.pyramid_window(s, 0, 0, 0, 40, 40, 10, 10);"
            "print([m for m in ('napari', 'qtpy', 'PySide6', 'pyqtgraph') if m in sys.modules])")
    src = os.path.abspath(os.path.join(os.path.dirname(zs.__file__), "..", ".."))
    env = dict(os.environ, PYTHONPATH=src)
    out = subprocess.run([sys.executable, "-B", "-c", code, tiled_tiff.path], capture_output=True, text=True, env=env, check=True)
    assert out.stdout.strip() == "[]"
