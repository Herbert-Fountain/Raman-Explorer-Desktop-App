"""Unit tests for pointlist_export.py — WITec Control 6 CSV writer."""
import csv
import re
from pathlib import Path

import pytest

import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pointlist_export import write_point_list_csv, sanitize_name
from targeting import TargetPoint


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
