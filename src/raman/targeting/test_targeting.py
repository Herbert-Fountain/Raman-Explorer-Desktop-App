"""Unit tests for targeting.py — build cell + blank target lists."""
import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.targeting.targeting import TargetPoint, build_target_list, build_blank_targets
from raman.imaging.landmark_fit import fit_pixel_to_stage


def _identity_calibration():
    """A calibration whose pixel→stage transform is the identity (1 µm/px, no offset)."""
    pixel = np.array([[0, 0], [100, 0], [0, 100], [100, 100]], dtype=float)
    return fit_pixel_to_stage(pixel, pixel.copy())


def _three_cell_labels(shape=(200, 200)):
    """Synthetic labels: 3 round blobs centered at (50,50), (100,120), (160,60)."""
    labels = np.zeros(shape, dtype=np.int32)
    yy, xx = np.mgrid[0:shape[0], 0:shape[1]]
    for lid, (cy, cx) in enumerate([(50, 50), (100, 120), (160, 60)], start=1):
        mask = (yy - cy) ** 2 + (xx - cx) ** 2 < 8 ** 2  # radius 8 → area ~200 px
        labels[mask] = lid
    return labels


def test_three_cells_all_in_roi():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0,  # skip blanks to focus on cell-targeting
        min_cell_area_um2=0.0,
        pixel_size_um=1.0,
    )
    cells = [t for t in targets if t.kind == "cell"]
    assert len(cells) == 3
    # Centroids in pixel coords: (50, 50), (100, 120), (160, 60) → (col, row) → (x, y)
    expected_xy = {(50.0, 50.0), (120.0, 100.0), (60.0, 160.0)}
    found_xy = {(round(c.x_um), round(c.y_um)) for c in cells}
    assert found_xy == expected_xy


def test_roi_filters_cells_outside():
    labels = _three_cell_labels()
    # ROI excludes the cell at (160, 60)
    roi = np.zeros_like(labels, dtype=bool)
    roi[:140, :] = True   # bottom-most cell at row 160 is excluded
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0, min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    cells = [t for t in targets if t.kind == "cell"]
    assert len(cells) == 2


def test_min_area_filters_debris():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    # Each cell is ~200 px area; at 1 µm/px that's ~200 µm². Set threshold above that.
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=0, min_cell_area_um2=500.0, pixel_size_um=1.0,
    )
    assert len([t for t in targets if t.kind == "cell"]) == 0


def test_blanks_are_in_roi_and_away_from_cells():
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=5, blank_min_distance_um=20.0,
        min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    blanks = [t for t in targets if t.kind == "blank"]
    assert len(blanks) == 5
    cells = [t for t in targets if t.kind == "cell"]
    for b in blanks:
        # Inside the 200x200 image (roi covers everything)
        assert 0 <= b.x_um < 200 and 0 <= b.y_um < 200
        # Far enough from each cell
        for c in cells:
            d = ((b.x_um - c.x_um) ** 2 + (b.y_um - c.y_um) ** 2) ** 0.5
            assert d >= 20.0, f"Blank at ({b.x_um}, {b.y_um}) too close to cell at ({c.x_um}, {c.y_um})"


def test_target_names_alphanumeric():
    """WITec spec: names must be alphanumeric, no spaces / special chars."""
    labels = _three_cell_labels()
    roi = np.ones_like(labels, dtype=bool)
    cal = _identity_calibration()
    targets = build_target_list(
        labels, cal.transform, roi,
        blank_count=2, min_cell_area_um2=0.0, pixel_size_um=1.0,
    )
    import re
    for t in targets:
        assert re.fullmatch(r'[A-Za-z0-9_]+', t.name), f"Bad name: {t.name!r}"


# ---- build_blank_targets: the export blank-target definition (E8) ----

def test_build_blank_targets_maps_names_and_kind():
    cal = _identity_calibration()   # identity: stage == pixel
    targets, ids, seq = build_blank_targets([(10.0, 20.0), (30.0, 40.0)],
                                            cal.transform, 1.0, [], 0)
    assert [t.kind for t in targets] == ["blank", "blank"]
    assert targets[0].x_um == pytest.approx(10.0) and targets[0].y_um == pytest.approx(20.0)
    assert targets[1].x_um == pytest.approx(30.0) and targets[1].y_um == pytest.approx(40.0)
    assert all(t.source_label == 0 for t in targets)
    assert len(ids) == 2 and seq == 2                       # two fresh ids assigned
    assert targets[0].name == f"blank_{int(ids[0]):03d}"


def test_build_blank_targets_respects_fac():
    cal = _identity_calibration()
    targets, ids, seq = build_blank_targets([(20.0, 40.0)], cal.transform, 2.0, [], 0)
    assert targets[0].x_um == pytest.approx(10.0) and targets[0].y_um == pytest.approx(20.0)  # /fac


def test_build_blank_targets_empty_is_noop():
    cal = _identity_calibration()
    targets, ids, seq = build_blank_targets([], cal.transform, 1.0, [5, 6], 7)
    assert targets == [] and ids == [5, 6] and seq == 7         # unchanged


def test_build_blank_targets_reuses_existing_ids():
    cal = _identity_calibration()
    targets, ids, seq = build_blank_targets([(1.0, 1.0), (2.0, 2.0)],
                                            cal.transform, 1.0, [3], 4)
    # first id kept (3); second freshly assigned as seq+1 (assign_fresh starts at seq+1)
    assert ids[0] == 3 and ids[1] == 5 and seq == 5
    assert targets[0].name == "blank_003"


# ---- Task 3.4: seeded_shuffle + is_disjoint (randomise within-visit; interleave warning) ----

def test_seeded_shuffle_is_deterministic_and_a_permutation():
    from raman.targeting.targeting import seeded_shuffle
    cells = [{"id": i} for i in range(1, 11)]
    a = seeded_shuffle(cells, seed=7)
    b = seeded_shuffle(cells, seed=7)
    assert [c["id"] for c in a] == [c["id"] for c in b]                 # deterministic for a seed
    assert sorted(c["id"] for c in a) == list(range(1, 11))            # a true permutation (no loss)
    assert [c["id"] for c in a] != list(range(1, 11))                  # actually shuffled (not identity)
    assert [c["id"] for c in seeded_shuffle(cells, seed=8)] != [c["id"] for c in a]   # seed matters
    assert cells[0]["id"] == 1                                          # input list not mutated


def test_is_disjoint_flags_a_spatially_separated_round():
    from raman.targeting.targeting import is_disjoint
    sq = lambda x0, y0: [[x0, y0], [x0 + 10, y0], [x0 + 10, y0 + 10], [x0, y0 + 10]]
    prior = [sq(0, 0)]
    assert is_disjoint(sq(100, 100), prior) is True                    # far away → disjoint → WARN
    assert is_disjoint(sq(5, 5), prior) is False                       # overlaps the prior square
    assert is_disjoint(sq(2, 2), [sq(0, 0), sq(100, 100)]) is False    # overlaps at least one prior
    assert is_disjoint(sq(0, 0), []) is True                           # no prior rounds → vacuously disjoint


def test_blank_clearance_px_local_matches_full_transform_within_range_and_is_bounded():
    """The per-click blank-clearance warn must NOT run a full-image distance transform (~4 s / 666 MB
    on the full-res A2 — the reported freeze). The local search returns the SAME distance as the full
    transform when a cell is within search_r, floors at search_r beyond it (enough for the threshold
    warn), and matches the out-of-image 0.0."""
    from raman.targeting.targeting import blank_clearance_px, blank_clearance_px_local
    labels = np.zeros((200, 200), np.int32)
    labels[100:110, 100:110] = 5                         # a 10x10 cell (rows/cols 100..109)
    px, py = 80, 105                                      # 20 px left of the cell edge, same row
    full = blank_clearance_px([(px, py)], labels)[0]
    near = blank_clearance_px_local(px, py, labels, search_r=40)
    assert full == pytest.approx(20.0) and near == pytest.approx(full), (
        "within search_r the local distance equals the full transform")
    # far from any cell with a small window -> floored at search_r, no full-image scan
    assert blank_clearance_px_local(5, 5, labels, search_r=15) == 15.0
    # the threshold decision agrees: far point clears 15 px, near point does NOT clear 40 px
    assert blank_clearance_px_local(5, 5, labels, 15) >= 15 and near < 40
    # out of bounds -> 0.0, matching blank_clearance_px
    assert blank_clearance_px_local(-1, 5, labels, 10) == 0.0
    assert blank_clearance_px([(-1, 5)], labels)[0] == 0.0


# --- the blank picker's size guard -----------------------------------------------------------------

def test_blank_pick_bytes_is_the_measured_eighty_one_per_pixel():
    """Measured, not guessed: tracemalloc's peak over pick_blank_pixels is 78.4 bytes per INPUT
    pixel on an empty square field with the clearance filter the GUI passes on a calibrated well,
    and 81.0 on a degenerate 1 px-tall strip of the same area. The constant is the worst of those,
    because a guard that undercounts does not guard. Scale-free per pixel (see the notebook entry
    for the per-array breakdown: the two full-frame distance transforms are only ~47 B/px of it,
    the rest is the picker ranking every background pixel)."""
    from raman.targeting.targeting import BLANK_PICK_BYTES_PER_PX, blank_pick_bytes
    assert BLANK_PICK_BYTES_PER_PX == 81.0
    assert blank_pick_bytes((24933, 50000)) == pytest.approx(101.0e9, rel=0.01)
    assert blank_pick_bytes((6600, 6600)) == pytest.approx(3.53e9, rel=0.01)


def test_a_whole_slide_is_refused_and_told_to_place_blanks_by_hand():
    from raman.targeting.targeting import blank_pick_refusal
    msg = blank_pick_refusal((24933, 50000))
    assert msg is not None
    assert "101" in msg and "GB" in msg
    assert "by hand" in msg, "the refusal must name the way out, which is hand-placement"
    assert "one well at a time" in msg


def test_a_single_well_crop_is_not_refused():
    from raman.targeting.targeting import blank_pick_refusal
    assert blank_pick_refusal((6600, 6600)) is None
    assert blank_pick_refusal((2048, 2048)) is None


def test_the_budget_is_the_thing_that_decides_not_a_pixel_count_in_disguise():
    """A wide, short image and a tall, narrow one with the same pixel count must get the same answer:
    the cost is per PIXEL, and a per-EDGE rule would pass a 1 x 1.3e9 strip."""
    from raman.targeting.targeting import blank_pick_refusal
    assert blank_pick_refusal((1, 1_300_000_000)) is not None
    assert blank_pick_refusal((36056, 36056)) is not None        # ~1.3 Gpx, square
