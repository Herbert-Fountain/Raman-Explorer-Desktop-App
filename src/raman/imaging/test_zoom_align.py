"""zoom_align: the aligner on whole files, and a save landing while a reader runs, on small TIFFs written here.

The reference for a result is the app's own ``estimate_fl_offset`` on arrays placed by hand, so what is pinned is the
reading and the placing, not the aligner, which has tests of its own. Imports neither Qt nor napari, so these tests also
run under ``C:\\Python314`` for parity (``--noconftest``)."""
import contextlib
import dataclasses
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time

import cv2
import numpy as np
import pytest
import tifffile

from raman.core.safe_replace import replace_retrying
from raman.imaging import zoom_align
from raman.imaging.fl_autoalign import estimate_fl_offset
from raman.imaging.fl_channels import _canvas_to_bf
from raman.imaging.zoom_align import measure
from raman.imaging.zoom_sources import FileChanged, identity, read_window

_DIC_HW = (480, 520)        # so the search limit is 53 px
_SHORTER = (472, 512)       # 1.7% and 1.5% short, as the real exports are
_MARGIN = 100               # room in the frame for a shift and a larger stain


def _nuclei_field(seed):
    """``(bright field, stain)`` on one frame, uint16: small round nuclei that do not touch, a dark ring in one and a
    filled disc in the other. Small on purpose. A ring against a disc wider than the aligner's blur has a flat-topped
    peak: nuclei of radius 9 to 20 read 1 or 2 px off on 5 to 11 of 18 pairs, and these on none of 30."""
    h, w = _DIC_HW[0] + _MARGIN, _DIC_HW[1] + _MARGIN
    rng = np.random.default_rng(seed)
    bf = np.full((h, w), 20000, np.float32) + rng.normal(0, 300, (h, w)).astype(np.float32)
    fl = np.zeros((h, w), np.float32)
    centres = []
    while len(centres) < 130:
        c = rng.integers(0, (w, h))
        if all(np.hypot(*(c - p)) > 22 for p in centres):
            centres.append(c)
            r = int(rng.integers(4, 9))
            cv2.circle(bf, (int(c[0]), int(c[1])), r, 9000, 2)
            cv2.circle(fl, (int(c[0]), int(c[1])), r, float(rng.uniform(20000, 60000)), -1)
    return np.clip(bf, 0, 65535).astype(np.uint16), np.clip(fl, 0, 65535).astype(np.uint16)


@pytest.fixture(scope="module")
def frame():
    """A bright field and its stain, on one frame. Everything below is cut from these."""
    return _nuclei_field(3)


@pytest.fixture(scope="module")
def other_stain():
    return _nuclei_field(8)[1]


def _cut(frame, dx, dy, stain_hw):
    """``(dic, stain)`` cut from ``frame`` so that stain pixel (x, y) is bright field pixel (x + dx, y + dy)."""
    bf, fl = frame
    ax, ay, bx, by = max(0, -dx), max(0, -dy), max(0, dx), max(0, dy)
    return bf[ay:ay + _DIC_HW[0], ax:ax + _DIC_HW[1]], fl[by:by + stain_hw[0], bx:bx + stain_hw[1]]


@dataclasses.dataclass
class Pair:
    dic: object
    stain: object


def _write_pair(folder, name, dic, stain, red=None):
    """A gray bright field and an RGB stain in blue, with ``red`` in the red plane if given, as files on disk."""
    rgb = np.zeros((*stain.shape, 3), np.uint16)
    rgb[..., 2] = stain
    if red is not None:
        rgb[..., 0] = red[:stain.shape[0], :stain.shape[1]]
    tifffile.imwrite(str(folder / f"{name}_dic.tif"), dic, tile=(64, 64))
    tifffile.imwrite(str(folder / f"{name}_stain.tif"), rgb, photometric="rgb", tile=(64, 64))
    return Pair(identity(folder / f"{name}_dic.tif"), identity(folder / f"{name}_stain.tif"))


@pytest.fixture(scope="module")
def pair_folder(tmp_path_factory):
    return tmp_path_factory.mktemp("pairs")


@pytest.fixture(scope="module")
def nuclei_pair(frame, other_stain, pair_folder):
    """The red plane holds another field entirely, so reading the wrong plane gives a wrong answer."""
    return _write_pair(pair_folder, "nuclei", *_cut(frame, 29, 23, _SHORTER), red=other_stain)


@pytest.fixture(scope="module")
def noisy_pair(frame, other_stain, pair_folder):
    return _write_pair(pair_folder, "noisy", _cut(frame, 0, 0, _DIC_HW)[0], other_stain[:_SHORTER[0], :_SHORTER[1]])


def test_synthetic_pair_with_known_offset(nuclei_pair):
    r = measure(nuclei_pair.dic, nuclei_pair.stain, 2)
    assert r.ok and r.offset == [29, 23]


def test_refusal_keeps_the_best_offset(noisy_pair):
    r = measure(noisy_pair.dic, noisy_pair.stain, 2)
    assert not r.ok and r.offset is not None and r.reason


def test_a_stain_larger_than_its_reference_is_cropped_and_not_stretched(frame, pair_folder):
    """Well A1 40x: the stain file is the larger one, and the offset is negative."""
    p = _write_pair(pair_folder, "larger", *_cut(frame, -41, -40, (489, 530)))
    r = measure(p.dic, p.stain, 2)
    assert r.ok and r.offset == [-41, -40]


@pytest.mark.parametrize("dx, at_limit", [(29, False), (56, True)])
def test_the_result_is_the_aligners_on_the_same_placed_planes_and_names_both_files(frame, pair_folder, dx, at_limit):
    dic, stain = _cut(frame, dx, 0, _SHORTER)
    p = _write_pair(pair_folder, f"same_{dx}", dic, stain)
    want = estimate_fl_offset(dic, _canvas_to_bf(stain, dic.shape))
    r = measure(p.dic, p.stain, 2)
    for key in ("ok", "offset", "inliers", "tiles", "precision_px", "at_limit", "reason"):
        assert getattr(r, key) == want[key], key
    assert r.at_limit == at_limit
    for got, ident in ((r.dic_sha, p.dic), (r.stain_sha, p.stain)):
        with open(ident.path, "rb") as f:
            assert got == hashlib.sha256(f.read()).hexdigest()


def test_a_wider_canvas_is_measured_only_once_confirmed(frame, pair_folder):
    """P4 D1, 3.3% short: the app places it only after the operator confirms, and so does this."""
    p = _write_pair(pair_folder, "wider", *_cut(frame, 29, 23, (450, 500)))
    refused = measure(p.dic, p.stain, 2)
    assert not refused.ok and refused.offset is None and refused.stain_sha and refused.dic_sha
    assert "450 x 500" in refused.reason and "confirm" in refused.reason
    r = measure(p.dic, p.stain, 2, confirmed=True)
    assert r.ok and r.offset == [29, 23]


def test_a_size_no_rule_takes_is_refused_even_confirmed(frame, pair_folder):
    p = _write_pair(pair_folder, "too_short", *_cut(frame, 0, 0, (320, 500)))
    r = measure(p.dic, p.stain, 2, confirmed=True)
    assert not r.ok and r.offset is None and "not loaded" in r.reason


def test_a_lower_resolution_stain_is_resampled_first_and_the_offset_is_in_reference_pixels(frame, pair_folder):
    dic, stain = _cut(frame, 28, 24, _DIC_HW)
    half = cv2.resize(stain, (stain.shape[1] // 2, stain.shape[0] // 2), interpolation=cv2.INTER_AREA)
    p = _write_pair(pair_folder, "half", dic, half)
    r = measure(p.dic, p.stain, 2)
    assert r.ok and abs(r.offset[0] - 28) <= 1 and abs(r.offset[1] - 24) <= 1


def test_a_window_is_measured_alone_in_reference_pixels(frame, pair_folder):
    """A crop well: the left of this frame is shifted one way and the right another, as two wells of one capture are."""
    bf, fl = frame
    h, half = 480, 300
    dic = np.hstack([bf[:h, :half], bf[:h, :half][::-1]])       # the right half is the left, upside down
    stain = np.hstack([fl[13:13 + h, 24:24 + half], fl[5:5 + h, 10:10 + half][::-1]])
    p = _write_pair(pair_folder, "crop", dic, stain)
    left = measure(p.dic, p.stain, 2, window=(0, 0, half, h))
    right = measure(p.dic, p.stain, 2, window=(half, 0, half, h))
    assert left.offset == [24, 13] and right.offset == [10, -5]


def _small_file(path, arr):
    tifffile.imwrite(str(path), arr)
    return identity(path)


def test_a_request_that_cannot_mean_anything_is_refused(tmp_path):
    dic = _small_file(tmp_path / "d.tif", np.ones((40, 40), np.uint16))
    stain = _small_file(tmp_path / "s.tif", np.ones((40, 40, 3), np.uint16))
    for plane, window in ((3, None), (-1, None), (None, None), (2, (30, 30, 20, 20)), (2, (-1, 0, 20, 20)), (2, (0, 0, 0, 20))):
        with pytest.raises(ValueError):
            measure(dic, stain, plane, window=window)


@pytest.mark.parametrize("stale", ["dic", "stain"])
@pytest.mark.parametrize("hashed", [False, True])
def test_a_file_changed_since_its_identity_is_noticed(tmp_path, stale, hashed):
    files = {name: identity(_small_file(tmp_path / f"{name}.tif", np.ones((40, 40), np.uint16)).path, with_hash=hashed)
             for name in ("dic", "stain")}
    st = os.stat(files[stale].path)
    os.utime(files[stale].path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    with pytest.raises(FileChanged):
        measure(files["dic"], files["stain"], 0)


def test_a_file_cut_short_raises_and_gives_no_result(nuclei_pair, tmp_path):
    """Its own identity matches, so nothing says it changed. The reader raises tifffile's own error, not an OSError, and
    that must reach the caller: padded with zeros, it would still give an offset."""
    cut = tmp_path / "cut.tif"
    with open(nuclei_pair.dic.path, "rb") as f:
        cut.write_bytes(f.read()[:200_000])
    with pytest.raises(tifffile.TiffFileError):
        measure(identity(cut), nuclei_pair.stain, 2)


def test_the_aligner_pulls_in_neither_qt_nor_napari(nuclei_pair):
    code = ("import sys; from raman.imaging import zoom_align as z; from raman.imaging.zoom_sources import identity;"
            "r = z.measure(identity(sys.argv[1]), identity(sys.argv[2]), 2); assert r.offset == [29, 23];"
            "print([m for m in ('napari', 'qtpy', 'PySide6', 'pyqtgraph') if m in sys.modules])")
    src = os.path.abspath(os.path.join(os.path.dirname(zoom_align.__file__), "..", ".."))
    env = dict(os.environ, PYTHONPATH=src)
    out = subprocess.run([sys.executable, "-B", "-c", code, nuclei_pair.dic.path, nuclei_pair.stain.path],
                         capture_output=True, text=True, env=env, check=True)
    assert out.stdout.strip() == "[]"


# ---- a save landing during reads ------------------------------------------------------------------------------


_PIXELS = np.random.default_rng(15).integers(0, 60000, (256, 320, 3), dtype=np.uint16)


@pytest.fixture
def tiled_tiff(tmp_path):
    tifffile.imwrite(str(tmp_path / "tiled.tif"), _PIXELS, photometric="rgb", tile=(64, 64))
    return identity(tmp_path / "tiled.tif")


def copy_of(ident):
    copy = ident.path + ".copy"
    shutil.copyfile(ident.path, copy)
    return copy


@contextlib.contextmanager
def reader_loop(ident):
    """Windows read on a thread for as long as the block runs, as a refine does, each job starting over if a save lands.
    Fails the block if the reader broke or never got a read done."""
    stop, reads, broke = threading.Event(), [], []

    def loop():
        while not stop.is_set():
            try:
                read_window(identity(ident.path), 0, 0, 0, 100, 100, out_w=50, out_h=50)
                reads.append(1)
            except FileChanged:
                pass
            except Exception as exc:
                broke.append(exc)
                return
            time.sleep(0.01)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
    assert reads and not broke, broke


@pytest.mark.skipif(os.name != "nt", reason="os.replace succeeds regardless on Linux")
def test_a_save_landing_during_reads_succeeds(tiled_tiff):
    with reader_loop(tiled_tiff):
        for _ in range(20):
            replace_retrying(copy_of(tiled_tiff), tiled_tiff.path)
