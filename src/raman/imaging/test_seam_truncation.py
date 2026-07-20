"""Cells straddling an INTERNAL block seam must be counted once, with a real area.

`segment_mosaic` tiles the mosaic and de-duplicates seam-straddling cells by the centroid-in-core
rule: each block keeps only cells whose centroid lies in its non-overlapping core. That rule is
correct ONLY when the centroid it is applied to is the cell's real one.

A cell is clipped by the read region, and clipping pulls the measured centroid away from the cut. For
a cell longer than about twice the halo, that shift is enough to drag the fragment's centroid into
the NEIGHBOURING core — so both blocks keep it, and one cell becomes two, each with a partial area.
Nothing downstream can detect it: the ids are contiguous, the areas are plausible, and both fragments
get independently targeted for acquisition.

Measured before the fix, on a 20 x 100 px bar across a seam at margin=20: two cells of 1400 px each
against a true area of 2000.
"""
import numpy as np
import pytest
from scipy import ndimage as ndi

from raman.imaging.segment_mosaic import segment_mosaic

W = H = 400
BLOCK = 200                      # so the vertical seam sits at x = 200


def _run_seg(img):
    lab, _ = ndi.label(img > 0)
    return lab


def _mosaic(mask):
    def read_block(x0, y0, x1, y1):
        return mask[y0:y1, x0:x1]
    return read_block


def _bar(length, thickness=20, cx=200, cy=110):
    """A horizontal bar centred on the seam — the shape that exposes the centroid shift, because
    it is long along the axis being cut."""
    m = np.zeros((H, W), dtype=np.int32)
    m[cy - thickness // 2:cy + thickness // 2, cx - length // 2:cx + length // 2] = 1
    return m


@pytest.mark.parametrize("length", [60, 100, 140, 200])
def test_a_seam_straddling_cell_is_counted_exactly_once(length):
    """THE REGRESSION GUARD. Every one of these lengths exceeds 2 x margin and produced a DUPLICATE
    before the fix."""
    mask = _bar(length)
    cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=20)
    assert len(cells) == 1, (
        f"a {length} px cell across the seam became {len(cells)} cells with areas "
        f"{[c['area_px'] for c in cells]} (true {int((mask == 1).sum())})")


@pytest.mark.parametrize("length,margin", [(60, 20), (100, 40), (200, 128)])
def test_the_surviving_cell_is_not_a_double_count(length, margin):
    """A single returned cell is not enough — its area must not exceed the truth. Before the fix the
    two fragments SUMMED to more than the true area, because the halo overlap was counted twice."""
    mask = _bar(length)
    true_area = int((mask == 1).sum())
    cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=margin)
    total = sum(c["area_px"] for c in cells)
    assert total <= true_area, f"areas {[c['area_px'] for c in cells]} sum above true {true_area}"


@pytest.mark.parametrize("length", [10, 20, 30])
def test_small_cells_across_a_seam_keep_their_exact_area(length):
    """CONTROL. A cell comfortably inside the halo was always handled correctly, and must still be —
    exact area, exact centroid, no truncation tag. Without this, a fix that simply dropped every
    seam-adjacent cell would pass the guards above."""
    mask = _bar(length)
    true_area = int((mask == 1).sum())
    cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=40)
    assert len(cells) == 1
    assert cells[0]["area_px"] == true_area
    assert cells[0]["x"] == pytest.approx(199.5, abs=1.0)
    assert not cells[0].get("truncated")


def test_a_cell_larger_than_the_halo_is_kept_and_tagged_not_silently_dropped():
    """A cell bigger than the halo is clipped in EVERY block that sees it, so no block holds its true
    centroid. Rejecting clipped fragments outright would lose it entirely, which is its own silent
    error, so one representative is recovered and TAGGED — its area describes a fragment and a
    consumer must be able to tell."""
    mask = _bar(200)                                  # 200 px across, halo only 20
    cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=20)
    assert len(cells) == 1
    assert cells[0]["truncated"] is True
    assert cells[0]["area_px"] > 0


def test_cells_clipped_by_the_MOSAIC_edge_are_not_treated_as_seam_fragments():
    """A cell at the outer frame is genuinely truncated by the specimen, not by our tiling, so it
    keeps the old behaviour. Distinguishing the two is the whole point of the edge test — treating
    mosaic-edge cells as fragments would tag a large fraction of a real well."""
    m = np.zeros((H, W), dtype=np.int32)
    m[100:120, 0:60] = 1                              # hard against the left mosaic edge
    cells = segment_mosaic(_mosaic(m), W, H, _run_seg, block=BLOCK, margin=20)
    assert len(cells) == 1
    assert cells[0]["area_px"] == int((m == 1).sum())
    assert not cells[0].get("truncated")


def test_many_ordinary_cells_are_unaffected():
    """The realistic case: a field of small round cells, none near a seam. Counts and total area must
    be exactly preserved, so the fix cannot be silently dropping or duplicating in normal use."""
    m = np.zeros((H, W), dtype=np.int32)
    centres = [(60, 60), (60, 300), (300, 60), (300, 300), (150, 150), (250, 250), (120, 320)]
    for i, (cy, cx) in enumerate(centres, start=1):
        yy, xx = np.ogrid[:H, :W]
        m[(yy - cy) ** 2 + (xx - cx) ** 2 <= 12 ** 2] = 1
    cells = segment_mosaic(_mosaic(m), W, H, _run_seg, block=BLOCK, margin=40)
    assert len(cells) == len(centres)
    assert sum(c["area_px"] for c in cells) == int((m == 1).sum())
    assert not any(c.get("truncated") for c in cells)


def test_a_cell_on_a_four_block_corner_is_counted_once():
    """The corner case in the literal sense: a cell straddling the meeting point of four blocks is
    visible to all four, so it is the worst case for a de-duplication rule."""
    m = np.zeros((H, W), dtype=np.int32)
    yy, xx = np.ogrid[:H, :W]
    m[(yy - 200) ** 2 + (xx - 200) ** 2 <= 45 ** 2] = 1      # centred exactly on the corner
    cells = segment_mosaic(_mosaic(m), W, H, _run_seg, block=BLOCK, margin=20)
    assert len(cells) == 1, f"corner cell became {len(cells)} cells"


def test_ids_are_contiguous_from_one_after_recovery():
    """Recovered fragments are appended after the main pass, so the renumbering must still produce a
    contiguous 1..N — several downstream consumers assume it."""
    m = _bar(200) | _bar(20, cx=80, cy=300)
    cells = segment_mosaic(_mosaic(m), W, H, _run_seg, block=BLOCK, margin=20)
    assert [c["id"] for c in cells] == list(range(1, len(cells) + 1))


def test_the_internal_bbox_key_does_not_leak_into_the_cell_dicts():
    """`_bbox` is scratch for the de-duplication and must not reach `mosaic_cells` — it would be
    written to the session CSV and read back as an unknown column."""
    cells = segment_mosaic(_mosaic(_bar(100)), W, H, _run_seg, block=BLOCK, margin=20,
                           outlines=True)
    for c in cells:
        assert "_bbox" not in c
        assert set(c) <= {"id", "x", "y", "area_px", "outline", "truncated"}
