from raman.imaging.cell_edit import (polygon_area, polygon_centroid, next_cell_id,
                       make_manual_cell)


def test_polygon_area_unit_square():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert abs(polygon_area(sq) - 4.0) < 1e-9
    assert polygon_area([(0, 0), (1, 1)]) == 0.0     # < 3 pts


def test_polygon_centroid_square():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    cx, cy = polygon_centroid(sq)
    assert abs(cx - 1.0) < 1e-9 and abs(cy - 1.0) < 1e-9
    # degenerate (zero-area) -> vertex mean
    cx2, cy2 = polygon_centroid([(0, 0), (2, 0), (4, 0)])
    assert abs(cx2 - 2.0) < 1e-9 and abs(cy2 - 0.0) < 1e-9


def test_next_cell_id():
    assert next_cell_id([{"id": 1}, {"id": 5}, {"id": 3}]) == 6
    assert next_cell_id([]) == 1
    assert next_cell_id([{"x": 0}]) == 1               # ids missing -> 1


def test_make_manual_cell():
    sq = [(0, 0), (2, 0), (2, 2), (0, 2)]
    c = make_manual_cell(sq, 7)
    assert c["id"] == 7
    assert c["provenance"] == "manual"
    assert abs(c["x"] - 1.0) < 1e-9 and abs(c["y"] - 1.0) < 1e-9
    assert abs(c["area_px"] - 4.0) < 1e-9
    assert c["outline"] == [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]]
