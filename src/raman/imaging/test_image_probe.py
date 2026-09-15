"""Tests for image_probe.image_shape — reading an image's dimensions from its HEADER.

Used when images are attached to a well, to reject a fluorescence tiff whose dimensions do not match
its brightfield at the moment the mistake is made, rather than letting it surface much later as a
misaligned overlay or a per-cell readout sampled from the wrong pixels.

Header-only matters: a brightfield mosaic here is ~800 Mpx, so decoding one to learn its width would
stall the dialog and burn a multi-GB transient for two integers.
"""
import numpy as np
import pytest
import tifffile

from raman.imaging.image_probe import image_shape


@pytest.fixture
def tiffs(tmp_path):
    gray = tmp_path / "gray.tif"
    rgb_last = tmp_path / "rgb_last.tif"
    png = tmp_path / "shot.png"
    tifffile.imwrite(str(gray), np.zeros((60, 80), dtype=np.uint16))
    tifffile.imwrite(str(rgb_last), np.zeros((60, 80, 3), dtype=np.uint8))
    from PIL import Image
    Image.fromarray(np.zeros((30, 40), dtype=np.uint8)).save(str(png))
    return {"gray": str(gray), "rgb_last": str(rgb_last), "png": str(png)}


def test_reads_a_grayscale_tiffs_shape(tiffs):
    assert image_shape(tiffs["gray"]) == (60, 80)


def test_reads_a_multichannel_tiffs_full_shape(tiffs):
    """The channel axis is REPORTED, not silently dropped — which layout it is in is the caller's
    question (fl_fits_bf answers it), and guessing here would hide a genuine size mismatch."""
    assert image_shape(tiffs["rgb_last"]) == (60, 80, 3)


def test_reads_a_non_tiff_through_the_generic_reader(tiffs):
    # The brightfield picker accepts .png/.bmp too, so the probe cannot be tiff-only.
    assert image_shape(tiffs["png"]) == (30, 40)


def test_an_unreadable_file_raises_rather_than_returning_a_guess(tmp_path):
    bad = tmp_path / "not_an_image.tif"
    bad.write_bytes(b"definitely not a tiff")
    with pytest.raises(Exception):
        image_shape(str(bad))


def test_a_missing_file_raises(tmp_path):
    with pytest.raises(Exception):
        image_shape(str(tmp_path / "nope.tif"))
