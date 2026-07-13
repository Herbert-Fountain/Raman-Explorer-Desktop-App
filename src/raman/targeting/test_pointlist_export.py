"""Unit tests for pointlist_export.py — WITec Control 6 CSV writer."""
import csv
import os
import re
from pathlib import Path

import numpy as np
import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging import focal_bands as fb
from raman.targeting import pointlist_export as ple
from raman.targeting.pointlist_export import write_point_list_csv, sanitize_name, assign_focal_tiles
from raman.targeting.targeting import TargetPoint


def test_sanitize_name_replaces_spaces_and_special_chars():
    assert sanitize_name("cell 001") == "cell_001"
    assert sanitize_name("cell-1@foo") == "cell_1_foo"
    assert sanitize_name("cell_001") == "cell_001"
    assert sanitize_name("CELL001") == "CELL001"


def test_write_three_column_no_header(tmp_path):
    targets = [
        TargetPoint("cell_001", 100.5, 200.25, "cell", 1),
        TargetPoint("blank_001", 50.0, 50.0, "blank", 0),
    ]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    text = out.read_text()
    lines = text.strip().split("\n")
    assert len(lines) == 2  # no header
    # Each line: exactly 3 columns
    for line in lines:
        assert line.count(",") == 2


def test_round_trip(tmp_path):
    targets = [
        TargetPoint("cell_001", 100.5, 200.25, "cell", 1),
        TargetPoint("cell_002", -33.0, 0.0, "cell", 2),
    ]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    with open(out) as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "cell_001"
    assert float(rows[0][1]) == 100.5
    assert float(rows[0][2]) == 200.25
    assert rows[1][0] == "cell_002"
    assert float(rows[1][1]) == -33.0
    assert float(rows[1][2]) == 0.0


def test_decimal_separator_is_dot_not_comma(tmp_path):
    """WITec spec requires dot decimal separator."""
    targets = [TargetPoint("cell_001", 1234.5678, 9.876, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    assert line.count(",") == 2
    assert "." in line


def test_no_thousands_separator(tmp_path):
    targets = [TargetPoint("cell_001", 15234.5, 8421.0, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    assert line.count(",") == 2
    assert "15234" in line and "15,234" not in line


def test_name_with_special_chars_sanitized_on_write(tmp_path):
    targets = [TargetPoint("cell 001!", 1.0, 2.0, "cell", 1)]
    out = tmp_path / "points.csv"
    write_point_list_csv(targets, out)
    line = out.read_text().strip()
    name_field = line.split(",")[0]
    assert re.fullmatch(r'[A-Za-z0-9_]+', name_field), f"Name not sanitized: {name_field!r}"


# ---- focal-plane tiling ------------------------------------------------------

def test_focal_tiles_basic_partition():
    coords = [(10, 10), (20, 20),        # tile (0,0)
              (150, 10),                 # tile (1,0)
              (10, 150)]                 # tile (0,1)
    order, tiles = assign_focal_tiles(coords, 100)
    assert set(tiles.keys()) == {(0, 0), (1, 0), (0, 1)}
    assert sorted(tiles[(0, 0)]) == [0, 1]
    assert tiles[(1, 0)] == [2]
    assert tiles[(0, 1)] == [3]
    assert sorted(i for idxs in tiles.values() for i in idxs) == [0, 1, 2, 3]


def test_focal_tiles_zero_based_regardless_of_origin():
    coords = [(5000, 8000), (5100, 8000), (5000, 8100)]
    order, tiles = assign_focal_tiles(coords, 100)
    assert set(tiles.keys()) == {(0, 0), (1, 0), (0, 1)}


def test_focal_tiles_serpentine_order():
    coords = [(10, 10), (110, 10), (10, 110), (110, 110)]
    order, tiles = assign_focal_tiles(coords, 100)
    assert order == [(0, 0), (1, 0), (1, 1), (0, 1)]   # row0 L→R, row1 R→L


def test_focal_tiles_single_tile():
    order, tiles = assign_focal_tiles([(10, 10), (20, 20), (30, 30)], 100)
    assert order == [(0, 0)] and tiles == {(0, 0): [0, 1, 2]}


def test_focal_tiles_bad_size_and_empty():
    for bad in (0, -5):
        with pytest.raises(ValueError):
            assign_focal_tiles([(1, 1)], bad)
    assert assign_focal_tiles([], 100) == ([], {})


# ---- per-band point-list + manifest export -----------------------------------

def _tp(name, x, y):
    return TargetPoint(name=name, x_um=x, y_um=y, kind="cell", source_label=1)


def test_write_band_pointlists_one_file_per_band_plus_manifest(tmp_path):
    targets = [_tp(f"c{i}_p0", float(i) * 100.0, 0.0) for i in range(4)]
    # Two bands by hand: cells 0,1 -> band0 z=0.5 ; cells 2,3 -> band1 z=2.5
    plan = fb.BandPlan(
        bands=[fb.Band(0, 0.5, [0, 1]), fb.Band(1, 2.5, [2, 3])],
        predicted_z_um=np.array([0.0, 0.9, 2.0, 2.9]),
        in_hull=np.array([True, True, True, True]),
        tolerance_um=1.0, band_width_um=2.0, z_min_um=0.0, z_max_um=2.9,
    )
    files = ple.write_band_pointlists(targets, plan, tmp_path)
    assert len(files) == 2
    for bf in files:
        assert os.path.exists(bf.path)
    # manifest exists and lists both set-Z values
    man = tmp_path / "band_manifest.csv"
    assert man.exists()
    text = man.read_text()
    assert "0.5" in text and "2.5" in text
    # first band file has exactly its two points, names preserved
    b0 = open(files[0].path).read().splitlines()
    assert len(b0) == 2
    assert b0[0].split(",")[0] in {"c0_p0", "c1_p0"}


def test_band_files_only_contain_their_band_points(tmp_path):
    targets = [_tp("c9_p0", 0.0, 0.0), _tp("c8_p0", 1.0, 0.0)]
    plan = fb.BandPlan(
        bands=[fb.Band(0, 0.0, [1])],           # only target index 1 (c8)
        predicted_z_um=np.array([0.0, 0.0]),
        in_hull=np.array([True, True]),
        tolerance_um=1.0, band_width_um=2.0, z_min_um=0.0, z_max_um=0.0,
    )
    files = ple.write_band_pointlists(targets, plan, tmp_path)
    names = [ln.split(",")[0] for ln in open(files[0].path).read().splitlines()]
    assert names == ["c8_p0"]
