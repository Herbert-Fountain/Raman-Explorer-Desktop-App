"""Tests for targeting_geometry.py — the pure click→cell and landmark-order helpers extracted
from ``targeting_window.open()`` (Phase-B decomposition). These characterize the exact behaviour
the closures had, so the delegation is provably behaviour-preserving.
"""
from raman.targeting import targeting_geometry as tg


def _square(cx, cy, half=10, cid=0):
    """A cell dict: centroid (cx,cy) + an axis-aligned square outline of side 2*half."""
    return {"id": cid, "x": cx, "y": cy,
            "outline": [(cx - half, cy - half), (cx + half, cy - half),
                        (cx + half, cy + half), (cx - half, cy + half)]}


class TestPointOnCell:
    def test_inside_and_outside(self):
        cells = [_square(100, 100, half=10)]
        assert tg.point_on_cell(cells, 100, 100) is True
        assert tg.point_on_cell(cells, 200, 200) is False

    def test_empty_and_none(self):
        assert tg.point_on_cell([], 0, 0) is False
        assert tg.point_on_cell(None, 0, 0) is False

    def test_degenerate_outline_has_no_interior(self):
        # fewer than 3 vertices → no interior, never matches
        assert tg.point_on_cell([{"x": 0, "y": 0, "outline": [(0, 0), (1, 1)]}], 0, 0) is False
        assert tg.point_on_cell([{"x": 0, "y": 0, "outline": None}], 0, 0) is False


class TestPickCell:
    def test_click_inside_returns_that_cell(self):
        a, b = _square(100, 100, cid=1), _square(300, 300, cid=2)
        assert tg.pick_cell([a, b], 100, 100)["id"] == 1
        assert tg.pick_cell([a, b], 300, 300)["id"] == 2

    def test_snap_to_nearest_centroid_within_threshold(self):
        # Click just outside a tiny cell's outline but within the 40px centroid snap.
        c = _square(100, 100, half=5, cid=7)          # outline half-width 5
        got = tg.pick_cell([c], 120, 100)             # 20px from centroid, outside outline
        assert got is not None and got["id"] == 7

    def test_no_snap_beyond_threshold(self):
        c = _square(100, 100, half=5, cid=7)
        assert tg.pick_cell([c], 200, 100) is None    # 100px away, beyond default snap 40
        assert tg.pick_cell([c], 120, 100, snap_px=10) is None  # tighter snap → miss

    def test_containment_beats_a_closer_other_centroid(self):
        # Point is inside `big` but physically closer to `small`'s centroid — containment wins.
        big = _square(100, 100, half=50, cid=1)
        small = _square(130, 100, half=3, cid=2)
        assert tg.pick_cell([big, small], 108, 100)["id"] == 1

    def test_empty(self):
        assert tg.pick_cell([], 0, 0) is None
        assert tg.pick_cell(None, 0, 0) is None


class TestNextLandmarkToPlace:
    def test_armed_landmark_missing_pixel_wins(self):
        lms = [{"pixel": (1, 1)}, {"pixel": None}, {"pixel": None}]
        assert tg.next_landmark_to_place(lms, active=1) == 1     # armed + missing → armed

    def test_armed_already_filled_falls_back_to_first_missing(self):
        lms = [{"pixel": (1, 1)}, {"pixel": (2, 2)}, {"pixel": None}]
        assert tg.next_landmark_to_place(lms, active=1) == 2     # armed filled → first missing

    def test_no_active_returns_first_missing(self):
        lms = [{"pixel": (1, 1)}, {"pixel": None}]
        assert tg.next_landmark_to_place(lms, active=None) == 1

    def test_all_filled_returns_none(self):
        lms = [{"pixel": (1, 1)}, {"pixel": (2, 2)}]
        assert tg.next_landmark_to_place(lms, active=None) is None

    def test_out_of_range_active_ignored(self):
        lms = [{"pixel": None}]
        assert tg.next_landmark_to_place(lms, active=99) == 0    # bad active → scan
