"""The image compare: a harness's word on whether two pictures match.

What it must never do is read as equal when they are not, so most of this is the small differences: one pixel, one
grey level, one pixel in the rows a shrink leaves over, a different size, a different number of channels.
"""
import struct
import zlib
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image

from raman.app.zoom_eval import imgdiff


def _busy(height=120, width=160):
    """Seeded noise, on which each whole-pixel shift reads differently."""
    return np.random.default_rng(7).integers(0, 256, (height, width, 3), dtype=np.uint8)


def _png(path, array):
    Image.fromarray(array).save(path)
    return str(path)


def _png16(path, array):
    """``array`` as a 16-bit PNG, written by hand to the format: big-endian samples and a filter byte per row. OpenCV
    could write one, but a channel order it swaps on the way out and back would then read as right."""
    channels = 1 if array.ndim == 2 else array.shape[2]

    def _chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", array.shape[1], array.shape[0], 16, {1: 0, 2: 4, 3: 2, 4: 6}[channels], 0, 0, 0)
    rows = b"".join(b"\0" + row.astype(">u2").tobytes() for row in array)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(rows))
                           + _chunk(b"IEND", b""))
    return str(path)


def _busy16(channels):
    """Seeded 16-bit noise, so a channel swapped or a low byte lost cannot match by chance."""
    return np.random.default_rng(16).integers(0, 65536, (24, 32, channels), dtype=np.uint16)


@pytest.fixture
def rgb_png(tmp_path):
    return _png(tmp_path / "rgb.png", _busy())


@pytest.fixture
def shifted_png(tmp_path):
    return _png(tmp_path / "shifted.png", np.roll(_busy(), 1, axis=1))


@pytest.fixture
def one_pixel_png(tmp_path):
    changed = _busy()
    changed[30, 40] = 255 - changed[30, 40]
    return _png(tmp_path / "one_pixel.png", changed)


# --- what the plan pins ---------------------------------------------------------------------------

def test_compare_finds_a_one_pixel_shift(rgb_png, shifted_png):
    r = imgdiff.compare(rgb_png, shifted_png)
    assert r["best_shift"] == (1, 0) and r["max"] > 0


def test_compare_keeps_a_single_changed_pixel_visible(rgb_png, one_pixel_png, tmp_path):
    r = imgdiff.compare(rgb_png, one_pixel_png, out_dir=str(tmp_path))
    assert r["bbox"] == (40, 30, 1, 1)
    assert np.asarray(Image.open(r["difference"])).max() > 0


# --- the numbers ----------------------------------------------------------------------------------

def test_a_picture_against_itself_is_all_zero(rgb_png, tmp_path):
    r = imgdiff.compare(rgb_png, rgb_png, out_dir=str(tmp_path))
    assert (r["max"], r["mean"], r["rms"], r["pct_differing"], r["bbox"]) == (0, 0.0, 0.0, 0.0, None)
    assert r["best_shift"] == (0, 0) and r["same_shape"] is True
    assert np.asarray(Image.open(r["difference"])).max() == 0


@pytest.mark.parametrize("shift", [(1, 0), (0, 1), (-2, 3), (4, -4)])
def test_the_shift_is_b_of_x_plus_dx_y_plus_dy(shift):
    dx, dy = shift
    a = _busy()
    assert imgdiff.compare(a, np.roll(a, (dy, dx), axis=(0, 1)))["best_shift"] == shift


def test_a_flat_picture_reads_no_shift():
    """Every shift of a flat picture matches equally. The prototype took the first one it tried, (-4, -4)."""
    flat = np.full((60, 80, 3), 90, np.uint8)
    assert imgdiff.compare(flat, flat)["best_shift"] == (0, 0)


def test_a_tiny_picture_still_compares():
    r = imgdiff.compare(np.zeros((2, 2, 3), np.uint8), np.ones((2, 2, 3), np.uint8))
    assert r["best_shift"] == (0, 0) and r["bbox"] == (0, 0, 2, 2) and r["max"] == 1


def test_one_pixel_in_a_big_picture_does_not_round_away():
    """One pixel of 3 million, by one grey level. The prototype rounded to 5 places, which reads as nothing."""
    a = np.zeros((1500, 2000, 3), np.uint8)
    b = a.copy()
    b[750, 1000, 1] = 1
    r = imgdiff.compare(a, b)
    assert r["max"] == 1 and r["mean"] > 0 and r["rms"] > 0 and r["pct_differing"] > 0
    assert r["bbox"] == (1000, 750, 1, 1)


def test_tol_forgives_what_it_says_and_no_more(rgb_png, tmp_path):
    a = _busy() // 2
    b = a.copy()
    b[5, 6, 0] += 1
    b[7, 8, 2] += 3
    assert imgdiff.compare(a, b, tol=1)["bbox"] == (8, 7, 1, 1)
    forgiven = imgdiff.compare(a, b, tol=3)
    assert forgiven["bbox"] is None and forgiven["pct_differing"] == 0.0
    assert forgiven["max"] == 3                 # the size of the change is still reported


def test_a_small_float_difference_is_not_truncated_to_zero():
    a = np.zeros((10, 12), np.float32)
    b = a.copy()
    b[3, 4] = 0.25
    r = imgdiff.compare(a, b)
    assert r["max"] == 0.25 and r["bbox"] == (4, 3, 1, 1)


# --- pictures of different kinds ------------------------------------------------------------------

def test_two_sizes_can_never_read_as_equal():
    """Their common part is identical. A compare of that part alone would read max 0, which a caller takes as equal,
    so the pixels only one of them has count as differing at full scale."""
    a = _busy()
    r = imgdiff.compare(a, a[:, :-3])
    assert r["same_shape"] is False
    assert r["max"] == 255 and r["pct_differing"] > 0
    assert r["bbox"] == (157, 0, 3, 120)


def test_rgb_against_opaque_rgba_is_equal_and_translucent_is_not():
    a = _busy()
    opaque = np.dstack([a, np.full(a.shape[:2], 255, np.uint8)])
    assert imgdiff.compare(a, opaque)["max"] == 0
    opaque[9, 11, 3] = 254
    assert imgdiff.compare(opaque, a)["bbox"] == (11, 9, 1, 1)


def test_gray_against_the_same_gray_in_rgb_is_equal(tmp_path):
    gray = _busy()[..., 0]
    gray_png = _png(tmp_path / "gray.png", gray)
    assert imgdiff.compare(gray_png, np.dstack([gray] * 3))["max"] == 0


def test_a_16_bit_tiff_keeps_its_own_numbers(tmp_path):
    a = (_busy()[..., 0].astype(np.uint16) * 200)
    b = a.copy()
    b[4, 5] += 1000
    tifffile.imwrite(tmp_path / "a.tif", a)
    tifffile.imwrite(tmp_path / "b.tif", b)
    r = imgdiff.compare(str(tmp_path / "a.tif"), str(tmp_path / "b.tif"), out_dir=str(tmp_path / "out"))
    assert r["max"] == 1000 and r["bbox"] == (5, 4, 1, 1)
    assert np.asarray(Image.open(r["side_by_side"])).dtype == np.uint8


def test_a_16_bit_gray_png_keeps_its_own_numbers(tmp_path):
    a = _busy()[..., 0].astype(np.uint16) * 200
    b = a.copy()
    b[4, 5] += 1000
    r = imgdiff.compare(_png(tmp_path / "a.png", a), _png(tmp_path / "b.png", b))
    assert r["max"] == 1000 and r["bbox"] == (5, 4, 1, 1)


@pytest.mark.parametrize("channels", [3, 4], ids=["rgb", "rgba"])
def test_a_small_difference_between_16_bit_color_pngs_is_not_cut_away(tmp_path, channels):
    """Pillow has no 16-bit mode with color, so it read these in 8 bits. 1000 against 1010 is one top byte, which read
    max 0 and no box at all: two different pictures, equal."""
    a = np.full((20, 30, channels), 1000, np.uint16)
    b = a.copy()
    b[4, 5, 0] = 1010
    r = imgdiff.compare(_png16(tmp_path / "a.png", a), _png16(tmp_path / "b.png", b))
    assert r["max"] == 10 and r["bbox"] == (5, 4, 1, 1) and r["pct_differing"] > 0


@pytest.mark.parametrize("channels", [3, 4], ids=["rgb", "rgba"])
def test_a_16_bit_color_png_reads_back_as_written(tmp_path, channels):
    """Every number and the channel order, against an array and not against OpenCV's own writer."""
    written = _busy16(channels)
    read = imgdiff._load(_png16(tmp_path / "a.png", written))
    assert read.dtype == np.uint16 and np.array_equal(read, written)
    assert imgdiff.compare(str(tmp_path / "a.png"), written)["max"] == 0


def test_a_16_bit_gray_and_alpha_png_keeps_its_own_numbers(tmp_path):
    """Pillow cuts this kind to 8 bits as well, reading it as RGBA."""
    written = _busy16(2)
    read = imgdiff._load(_png16(tmp_path / "a.png", written))
    assert read.dtype == np.uint16
    assert np.array_equal(read, written[..., [0, 0, 0, 1]])


def test_a_16_bit_color_png_in_a_folder_no_console_can_spell(tmp_path):
    folder = tmp_path / "a b & c µ α"
    folder.mkdir()
    written = _busy16(3)
    r = imgdiff.compare(_png16(folder / "Hoechst α.png", written), written, out_dir=str(folder / "out α"))
    assert r["max"] == 0 and Image.open(r["side_by_side"]).size[0] > 0


def test_a_16_bit_color_png_that_cannot_be_read_says_so(tmp_path):
    """OpenCV answers None and raises nothing, and an empty array here would be a crash somewhere less clear."""
    broken = Path(_png16(tmp_path / "a.png", _busy16(3)))
    broken.write_bytes(broken.read_bytes()[:40])
    with pytest.raises(ValueError, match="could not read"):
        imgdiff._load(str(broken))


def test_a_file_too_short_to_hold_a_png_header_is_left_to_pillow(tmp_path):
    (tmp_path / "short.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(OSError):
        imgdiff._load(str(tmp_path / "short.png"))


def test_a_path_with_spaces_an_ampersand_and_non_ascii(tmp_path):
    """The repo's own path has a space and an ampersand, and a stain's name can hold anything."""
    folder = tmp_path / "a b & c µ α"
    folder.mkdir()
    a = _png(folder / "Hoechst α.png", _busy())
    b = _png(folder / "Actin µ.png", np.roll(_busy(), 1, axis=0))
    r = imgdiff.compare(a, b, out_dir=str(folder / "out α"))
    assert r["best_shift"] == (0, 1)
    assert Image.open(r["side_by_side"]).size[0] > 0 and Image.open(r["difference"]).size[0] > 0


def test_an_array_is_left_as_it_was():
    a = _busy()
    before = a.copy()
    imgdiff.compare(a, a[:, :-3])
    assert np.array_equal(a, before)


# --- the pictures ---------------------------------------------------------------------------------

def test_no_folder_no_pictures(rgb_png, one_pixel_png):
    r = imgdiff.compare(rgb_png, one_pixel_png)
    assert r["side_by_side"] is None and r["difference"] is None


def test_a_single_pixel_survives_the_shrink_even_in_the_leftover_rows(tmp_path):
    """The shrink is by whole blocks. 3203 by 1601 at 3 leaves 2 columns and 2 rows over, and the prototype dropped
    them, so a pixel in the last corner was simply gone from its picture."""
    a = np.zeros((1601, 3203, 3), np.uint8)
    b = a.copy()
    b[1600, 3202, 0] = 1
    r = imgdiff.compare(a, b, out_dir=str(tmp_path))
    difference = np.asarray(Image.open(r["difference"]))
    assert max(difference.shape[:2]) <= imgdiff.LONG_SIDE
    assert difference.max() > 0
    side_by_side = np.asarray(Image.open(r["side_by_side"]))
    assert max(side_by_side.shape[:2]) <= imgdiff.LONG_SIDE
    assert ((side_by_side[..., 0] > 0) & (side_by_side[..., 2] == 0)).any()     # no blue: neither black nor the gap


def test_the_difference_is_black_where_nothing_changed(rgb_png, one_pixel_png, tmp_path):
    r = imgdiff.compare(rgb_png, one_pixel_png, out_dir=str(tmp_path))
    difference = np.asarray(Image.open(r["difference"]))
    assert difference.shape[:2] == (120, 160)              # small enough to stay 1:1
    assert difference[30, 40].max() > 0
    difference = difference.copy()
    difference[30, 40] = 0
    assert difference.max() == 0


def test_a_small_change_still_shows_beside_a_big_one(tmp_path):
    a = np.zeros((40, 50, 3), np.uint8)
    b = a.copy()
    b[10, 10] = 255
    b[20, 20] = 1
    difference = np.asarray(Image.open(imgdiff.compare(a, b, out_dir=str(tmp_path))["difference"]))
    assert difference[20, 20, 0] >= 60          # one grey level in 255 would be a red of 1, which no one can see


def test_side_by_side_is_a_then_b_then_the_difference(tmp_path):
    a = np.full((40, 50, 3), 200, np.uint8)
    b = np.full((40, 50, 3), 60, np.uint8)
    r = imgdiff.compare(a, b, out_dir=str(tmp_path))
    side_by_side = np.asarray(Image.open(r["side_by_side"]))
    height, width = side_by_side.shape[:2]
    assert height == 40 and width > 150
    assert side_by_side[20, 10, 0] == 200 and side_by_side[20, width // 2, 0] == 60
    assert side_by_side[20, width - 10, 0] > 0 and side_by_side[20, width - 10, 2] == 0
