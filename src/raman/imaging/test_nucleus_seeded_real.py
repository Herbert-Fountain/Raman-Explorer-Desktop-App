"""Nucleus-seeded segmentation on Herb's real Well A1 (Keyence 40x, bright field + Hoechst), whole well, the
app's own call. Skipped when the two files are not on this machine. One run (~1 min) shared by the tests.

What is checked is what Herb pointed at on 2026-10-02: touching cells cut by straight lines, a glass gap
between three cells counted as cell, nuclei leaking into the cytoplasm, and odd cells that must be flagged
but kept. The well geometry and the Hoechst offset are the app's own measurements of these files (Find
Wells; Auto-Align: (-41, -40) px), fixed here so the test is about segmentation alone.
"""
import os

import numpy as np
import pytest

A1_BF = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Bright Field 40x.tif")
A1_HOECHST = os.path.join(os.path.expanduser("~"), "OneDrive", "Desktop", "Well A1 Hoechst 40x.tif")
WELL = {"kind": "circle", "cx": 5399.143, "cy": 5464.600, "r": 5192.230}
ROI = (206, 272, 10386, 10385)
OFFSET = (-41, -40)
#: Inside the glass gap enclosed by three touching cells (Herb's image 1), 27 px from any cell; version 1
#: counted it as cell.
GAP_POINT = (2253, 7390)
#: Inside the nucleus of the worm-shaped, uniformly stain-bright cell (Herb's image 3).
WORM_POINT = (1765, 4240)

pytestmark = pytest.mark.skipif(not (os.path.exists(A1_BF) and os.path.exists(A1_HOECHST)),
                                reason="Herb's Well A1 files are not on this machine")


@pytest.fixture(scope="module")
def a1():
    """``(cells, info, nucleus mask, cell labels, seeds)`` — ``seeds`` are the refined nuclei the run grew
    its cells from (label image, well-ROI frame), caught on their way out of ``nucleus_refine``."""
    import tifffile
    from raman.imaging import fl_channels, fl_slots, nucleus_refine
    from raman.imaging.nucleus_seeded import segment_nucleus_seeded_regions
    bf = tifffile.imread(A1_BF).astype(np.float32)
    blue = np.ascontiguousarray(tifffile.imread(A1_HOECHST)[..., 2])
    stain = fl_slots.shift_plane_to_bf(fl_channels.resample_fl_to_bf(blue, bf.shape), OFFSET)
    del blue
    infos, nout, caught = [], {}, {}
    refine = nucleus_refine.refine_nuclei

    def _catch(*a, **k):
        out = refine(*a, **k)
        caught["seeds"] = out[0]
        return out

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(nucleus_refine, "refine_nuclei", _catch)
        cells = segment_nucleus_seeded_regions(bf, stain, {"A1": ROI}, shapes={"A1": WELL},
                                               on_info=lambda _w, i: infos.append(i), nuclei_out=nout)
    labels = _rasterise(cells, bf.shape)
    return cells, infos[0], nout["mask"], labels, caught["seeds"]


def _rasterise(cells, shape):
    import cv2
    lab = np.zeros(shape, np.int32)
    for c in cells:
        pts = np.round(np.asarray(c["outline"], np.float64)).astype(np.int32)
        cv2.fillPoly(lab, [pts], int(c["id"]))
    return lab


def _cell_at(cells, x, y):
    import cv2
    for c in cells:
        if cv2.pointPolygonTest(np.asarray(c["outline"], np.float32), (float(x), float(y)), False) >= 0:
            return c
    return None


def test_every_nucleus_lies_whole_in_one_cell(a1):
    """Never split a solid nucleus (Herb, 2026-10-01): each nucleus piece sits in ONE cell."""
    from scipy import ndimage as ndi
    _cells, info, nuc, labels = a1[:4]
    comp, n = ndi.label(nuc)
    split = 0
    for i, sl in enumerate(ndi.find_objects(comp), 1):
        owners = labels[sl][comp[sl] == i]
        owners = owners[owners > 0]
        if owners.size and np.bincount(owners).max() < 0.98 * owners.size:
            split += 1
    assert n >= info["n_nuclei"] * 0.95 and split == 0, f"{split} of {n} nuclei are shared by two cells"


def test_touching_cells_are_not_cut_by_straight_lines(a1):
    """Version 1 flooded a flat surface 4-connectedly: 27% of the cell-cell border was horizontal or
    vertical runs. Borders now follow the bright field (A1: under 1%)."""
    from scipy import ndimage as ndi
    labels = a1[3]
    b = np.zeros(labels.shape, bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, c = labels[:labels.shape[0] - dy, :labels.shape[1] - dx], labels[dy:, dx:]
        b[:labels.shape[0] - dy, :labels.shape[1] - dx] |= (a > 0) & (c > 0) & (a != c)
    runs = (ndi.uniform_filter1d(b.astype(np.float32), 15, axis=1) > 0.999) | \
           (ndi.uniform_filter1d(b.astype(np.float32), 15, axis=0) > 0.999)
    straight = float((b & runs).sum() / max(b.sum(), 1))
    assert b.sum() > 5000 and straight < 0.05, f"{straight:.1%} of the cell-cell border is straight runs"


def test_glass_gap_between_three_cells_stays_open(a1):
    """Herb: "3 separate cells that are touching each other forming a ring of empty space" — glass."""
    cells, info, _nuc, labels = a1[:4]
    x, y = GAP_POINT
    assert _cell_at(cells, x, y) is None, "the glass gap was counted as cell"
    around = set(np.unique(labels[y - 60:y + 61, x - 60:x + 61])) - {0}
    assert len(around) >= 3 and info["holes"]["n_open"] > 0


def test_odd_cells_are_flagged_and_kept(a1):
    """Herb: odd morphologies "can be flagged but should be included"."""
    cells, info, _nuc, _labels = a1[:4]
    worm = _cell_at(cells, *WORM_POINT)
    assert worm is not None and worm.get("flag") and not worm.get("excluded")
    assert info["n_flagged"] == sum(1 for c in cells if c.get("flag")) > 0
    assert info["n_cells"] == len(cells) == info["n_nuclei"]


def test_every_cell_carries_the_exact_record_of_its_own_nucleus(a1):
    """Herb, 2026-10-02: "The link should be stored so that we keep track of nuclear data and the cell it
    belongs to." Every cell carries the record of the ONE seed that grew it — its pixel count and centroid
    exactly — every seed belongs to exactly one cell, and the nucleus layer is still the seeds."""
    from scipy import ndimage as ndi
    from raman.imaging import nucleus_link as nl
    cells, info, nuc, _labels, seeds = a1
    x0, y0 = ROI[0], ROI[1]
    sizes = np.bincount(seeds.ravel())
    slices = ndi.find_objects(seeds)
    owner = {}
    for c in cells:
        rec = c.get("nucleus")
        assert rec and rec["source"] == "seeded" and rec["n_components"] == 1, f"cell {c['id']}: {rec}"
        p = np.asarray(rec["outline"], float) - [x0, y0]
        bx, by = int(np.floor(p[:, 0].min())), int(np.floor(p[:, 1].min()))
        win = seeds[by:int(np.ceil(p[:, 1].max())) + 1, bx:int(np.ceil(p[:, 0].max())) + 1]
        under = win[nl.fill_polygon(p[:, 0] - bx, p[:, 1] - by, *win.shape)]
        sid = int(np.bincount(under[under > 0]).argmax())
        assert sid not in owner, f"seed {sid} is the nucleus of cells {owner[sid]} and {c['id']}"
        owner[sid] = c["id"]
        sl = slices[sid - 1]
        ys, xs = np.nonzero(seeds[sl] == sid)
        assert rec["area_px"] == int(sizes[sid]), f"cell {c['id']}: {rec['area_px']} px, its seed {sizes[sid]}"
        assert abs(rec["x"] - (x0 + sl[1].start + xs.mean())) < 1e-6
        assert abs(rec["y"] - (y0 + sl[0].start + ys.mean())) < 1e-6
    assert len(owner) == len(cells) == int(seeds.max()) == info["n_nuclei"]
    ys, xs = slice(y0, y0 + seeds.shape[0]), slice(x0, x0 + seeds.shape[1])
    assert np.array_equal(nuc[ys, xs], seeds > 0) and int(nuc.sum()) == int((seeds > 0).sum()), \
        "the nucleus layer is no longer exactly the seeds"
