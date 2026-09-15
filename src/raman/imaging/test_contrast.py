"""Tests for contrast — CLAHE bright-field enhancement for faint-cell segmentation."""
import numpy as np

from raman.imaging.contrast import clahe_enhance


def test_clahe_enhance_preserves_shape_and_returns_uint16():
    img = (30000 + np.random.RandomState(0).randint(0, 400, (200, 256))).astype(np.uint16)
    out = clahe_enhance(img)
    assert out.shape == img.shape and out.dtype == np.uint16


def test_clahe_enhance_spreads_a_low_contrast_histogram():
    """The whole point: a faint bright field (small dynamic range) comes out using far more of the
    intensity range, so Cellpose sees the cells it was missing."""
    rng = np.random.RandomState(1)
    img = (30000 + rng.randint(0, 500, (256, 256))).astype(np.uint16)   # ~500-level range = low contrast
    out = clahe_enhance(img, clip_limit=0.05)
    assert out.std() > 8 * img.std(), "CLAHE should greatly increase the spread of a low-contrast image"


def test_clahe_enhance_amplifies_a_faint_feature_against_its_background():
    img = np.full((256, 256), 30000, np.uint16)
    img[100:140, 100:140] = 30800                       # a faint square, ~800 above background
    out = clahe_enhance(img, clip_limit=0.05)
    fg = float(out[110:130, 110:130].mean())
    bg = float(out[10:30, 10:30].mean())
    assert abs(fg - bg) > 800, "the faint feature's contrast against background must be amplified"


def test_clahe_enhance_on_a_flat_image_does_not_crash():
    """A blank field (no dynamic range) has nothing to equalise — return it, don't divide by zero."""
    flat = np.full((64, 64), 5000, np.uint16)
    out = clahe_enhance(flat)
    assert out.shape == (64, 64) and out.dtype == np.uint16
