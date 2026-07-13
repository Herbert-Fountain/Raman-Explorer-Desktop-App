import numpy as np

from raman.imaging import cell_sampling
from raman.imaging.nucleus_points import (reconstruct_point_positions, label_points,
                            paired_cell_deltas, pooled_region_means)


def _square_cell(cid, cx, cy, half=20):
    """A cell dict like mosaic_cells entries: id, centroid, square outline."""
    outline = [(cx - half, cy - half), (cx + half, cy - half),
               (cx + half, cy + half), (cx - half, cy + half)]
    return {"id": cid, "x": float(cx), "y": float(cy), "outline": outline}


# ---- reconstruct_point_positions ----
def test_reconstruct_matches_sampler():
    cell = _square_cell(1, 100, 100)
    cells_by_id = {1: cell}
    # 3 acquired sub-points for cell 1
    point_spectra = {1: {0: np.zeros(5), 1: np.zeros(5), 2: np.zeros(5)}}
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    expect = cell_sampling.points_for_outline(cell["outline"],
                                              (cell["x"], cell["y"]), 3)
    assert set(got.keys()) == {(1, 0), (1, 1), (1, 2)}
    for k in range(3):
        assert np.allclose(got[(1, k)], expect[k])


def test_reconstruct_skips_unknown_or_outlineless():
    cells_by_id = {1: _square_cell(1, 100, 100),
                   2: {"id": 2, "x": 5.0, "y": 5.0, "outline": None}}
    point_spectra = {1: {0: np.zeros(4)},
                     2: {0: np.zeros(4)},        # no outline -> centroid fallback
                     9: {0: np.zeros(4)}}        # cell 9 not in cells_by_id -> skip
    got = reconstruct_point_positions(cells_by_id, point_spectra)
    assert (1, 0) in got
    assert (2, 0) in got and np.allclose(got[(2, 0)], (5.0, 5.0))
    assert (9, 0) not in got


# ---- label_points ----
def test_label_points_inside_outside_oob():
    mask = np.zeros((200, 200), dtype=bool)
    mask[90:110, 90:110] = True          # a nucleus blob around (100,100)
    positions = {(1, 0): (100, 100),     # inside -> nuclear
                 (1, 1): (10, 10),       # outside -> cytoplasm
                 (2, 0): (-5, 100)}      # out of bounds -> cytoplasm
    lab = label_points(positions, mask)
    assert lab[(1, 0)] == "nuclear"
    assert lab[(1, 1)] == "cytoplasm"
    assert lab[(2, 0)] == "cytoplasm"


# ---- paired_cell_deltas ----
def test_paired_deltas_uses_only_both_region_cells():
    # cell 1: 1 nuclear (all ones) + 1 cytoplasm (all zeros) -> delta = +1
    # cell 2: 2 nuclear only -> excluded (no pair)
    point_spectra = {
        1: {0: np.ones(4), 1: np.zeros(4)},
        2: {0: np.ones(4), 1: np.ones(4)},
    }
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm",
              (2, 0): "nuclear", (2, 1): "nuclear"}
    deltas, cell_ids, counts = paired_cell_deltas(point_spectra, labels)
    assert cell_ids == [1]
    assert deltas.shape == (1, 4)
    assert np.allclose(deltas[0], np.ones(4))          # mean(nuc)-mean(cyt) = 1-0
    assert counts["n_paired_cells"] == 1
    assert counts["n_excluded_cells"] == 1
    assert counts["n_nuclear_points"] == 3             # 1 (cell1) + 2 (cell2)
    assert counts["n_cytoplasm_points"] == 1


# ---- pooled_region_means ----
def test_pooled_region_means():
    point_spectra = {1: {0: np.array([2.0, 4.0]), 1: np.array([0.0, 0.0])}}
    labels = {(1, 0): "nuclear", (1, 1): "cytoplasm"}
    nm, ns_, cm, cs = pooled_region_means(point_spectra, labels)
    assert np.allclose(nm, [2.0, 4.0])
    assert np.allclose(cm, [0.0, 0.0])
    assert ns_.shape == (2,) and cs.shape == (2,)
