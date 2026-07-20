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


def _capture_warnings(monkeypatch):
    """Collect what the module WARNS, formatted.

    Not caplog: `app_logging.get_logger` sets ``propagate = False`` on the "raman" logger so it can
    own its handler, which means records never reach the root handler caplog hooks. Patching the
    module's own logger also tests the thing that matters — that the module reports — rather than
    the logging plumbing."""
    from raman.imaging import segment_mosaic as _sm
    said = []

    class _Rec:
        def warning(self, msg, *args, **kw):
            said.append(msg % args if args else msg)

        def __getattr__(self, _n):
            return lambda *a, **k: None

    monkeypatch.setattr(_sm, "_logger", _Rec())
    return said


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
    # halo comfortably larger than the cell, so it IS complete in some block — the corner is then a
    # pure de-duplication question, which is what this test is for.
    cells = segment_mosaic(_mosaic(m), W, H, _run_seg, block=BLOCK, margin=60)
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


# --------------------------------------------------------------------------------------------
# Findings from the adversarial review. Every seam test above places the straddling cell in
# ISOLATION, which is why none of them caught these: the defects need a NEIGHBOUR.
# --------------------------------------------------------------------------------------------
def _diag(m, p0, p1, w=9):
    """A thin diagonal bar — the 'spindly' geometry. Its axis-aligned bbox is mostly empty space,
    which is exactly why bbox-based identity fails on it and not on round cells."""
    (x0, y0), (x1, y1) = p0, p1
    for t in np.linspace(0, 1, 900):
        cx, cy = int(x0 + (x1 - x0) * t), int(y0 + (y1 - y0) * t)
        m[max(0, cy - w // 2):cy + w // 2 + 1, max(0, cx - w // 2):cx + w // 2 + 1] = 1
    return m


def _n_true(mask):
    return int(ndi.label(mask > 0)[1])


def test_a_cell_larger_than_the_halo_is_REPORTED_not_reconstructed(monkeypatch):
    """The contract changed deliberately, so this pins the new one.

    A cell clipped in EVERY block cannot be put back together without deciding which fragments are
    the same cell — instance matching across two independent segmenter runs. Three geometric
    shortcuts at that were each wrong in a different way (split, delete, merge), so the module no
    longer tries: such a cell is absent from the table and a warning names the count and the halo.

    Losing a small number of oversized cells VISIBLY is strictly better than silently duplicating,
    merging or deleting them, which is what every clever version actually did."""
    said = _capture_warnings(monkeypatch)
    mask = _bar(200)                                        # 200 px across, halo only 20
    cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=20)
    assert cells == [], "a cell no block saw whole must not appear in the table"
    assert any("could not be measured whole" in t for t in said), \
        f"an unmeasurable cell must be reported, not silently dropped; got {said!r}"


def test_the_report_names_the_halo_so_the_operator_can_act_on_it(monkeypatch):
    """A warning the user cannot act on is noise. The halo follows the cell-diameter setting, so
    naming it turns the message into an instruction."""
    said = _capture_warnings(monkeypatch)
    segment_mosaic(_mosaic(_bar(200)), W, H, _run_seg, block=BLOCK, margin=20)
    text = " ".join(said)
    assert "20 px halo" in text and "cell-diameter" in text, text


def test_no_duplicate_survives_for_cells_within_the_halo():
    """The ACTUAL WIN of this branch, and the part that was always sound: applying the
    centroid-in-core rule only to unclipped cells removes the duplicate. Every length here produced
    two cells with partial areas on main."""
    for length in (60, 100, 140):
        mask = _bar(length)
        cells = segment_mosaic(_mosaic(mask), W, H, _run_seg, block=BLOCK, margin=40)
        assert len(cells) <= 1, f"{length} px cell became {len(cells)} cells"
        if cells:
            assert cells[0]["area_px"] == int((mask == 1).sum())
