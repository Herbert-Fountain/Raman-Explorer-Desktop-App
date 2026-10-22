"""The pure parts of Segment Cells' finishing work (``seg_finish``, 2026-10-22): the nucleus contours scanned in
bands (bit-identical to skimage's own full-frame scan, which held the GIL for ~0.7 s on Well A1 — the one stall
the worker still caused the window), and the dialog's words (a step named, never a time left)."""
import numpy as np
import pytest
from skimage import measure

from raman.targeting import seg_finish as sf


def _same_contours(a, b):
    return len(a) == len(b) and all(x.shape == y.shape and np.array_equal(x, y) for x, y in zip(a, b))


def _masks():
    rng = np.random.default_rng(7)
    blobs = np.zeros((83, 61), bool)
    yy, xx = np.mgrid[:83, :61]
    for cy, cx, r in rng.uniform([0, 0, 2], [83, 61, 9], size=(14, 3)):
        blobs |= (yy - cy) ** 2 + (xx - cx) ** 2 <= r * r          # some cut by the image's edges
    ring = np.zeros((40, 40), bool)
    ring[5:30, 5:30] = True
    ring[10:25, 10:25] = False                                     # a hole...
    ring[15:20, 15:20] = True                                      # ...with an island in it
    saddle = np.zeros((9, 9), bool)
    saddle[2, 2] = saddle[3, 3] = saddle[4, 2] = saddle[6, 6] = saddle[7, 5] = True
    noise = rng.random((57, 44)) > 0.6
    return {"blobs": blobs, "ring": ring, "saddle": saddle, "noise": noise, "empty": np.zeros((5, 7), bool),
            "full": np.ones((6, 4), bool), "two rows": np.array([[0, 1, 1, 0], [1, 1, 0, 0]], bool)}


@pytest.mark.parametrize("name", sorted(_masks()))
@pytest.mark.parametrize("band", [1, 2, 7, 512])
def test_contours_scanned_in_bands_are_skimages_own(name, band, monkeypatch):
    """Every band size, down to one row of squares: the same contours, the same points, in the same order."""
    monkeypatch.setattr(sf, "_CONTOUR_BAND_ROWS", band)
    m = _masks()[name]
    assert _same_contours(sf.mask_contours(m), measure.find_contours(m.astype(float), 0.5)), name


def test_the_dialog_names_the_step_and_never_a_time_left():
    assert sf.seeded_step_text(0) == "step 1 of 4: finding the nuclei"
    assert sf.seeded_step_text(3) == "step 4 of 4: growing a cell from each nucleus"
    assert sf.block_step_text(2, 12) == "segmenting block 3 of 12"
    assert sf.where_text("well", "B3", 1, 1) == "Well B3"
    assert sf.where_text("well", "A2", 2, 6) == "Well A2 (2 of 6)"
    text = sf.dialog_text("Well B3", sf.seeded_step_text(1), 75)
    assert text == "Well B3 — step 2 of 4: separating touching nuclei\nelapsed 75s", text
    assert sf.dialog_text("", sf.block_step_text(0, 3), 4).startswith("Segmenting block 1 of 3")
    assert sf.step_ag(1) == "placing the A–G points in 1 cell" and sf.step_install(375).endswith("375 cells on the image")
