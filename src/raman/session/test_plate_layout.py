"""The well grid an experiment is drawn and named on (Herb, 2026-10-21: "3 columns (number label) by 6 rows
(letter label)"). Rows are letters, columns are numbers, and the largest grid is 8 x 12 (A1 to H12)."""
import pytest

from raman.session.plate_layout import (
    DEFAULT_LAYOUT,
    MAX_COLS,
    MAX_ROWS,
    NEW_EXPERIMENT_LAYOUT,
    PlateLayout,
    layout_from_dict,
    layout_to_dict,
    parse_well_id,
    sorted_well_ids,
    well_sort_key,
)


def test_the_default_grid_is_the_24_well_plate_every_existing_experiment_was_drawn_on():
    assert (DEFAULT_LAYOUT.rows, DEFAULT_LAYOUT.cols) == (4, 6)
    ids = DEFAULT_LAYOUT.well_ids()
    assert len(ids) == 24 and ids[:7] == ["A1", "A2", "A3", "A4", "A5", "A6", "B1"] and ids[-1] == "D6"


def test_a_new_experiment_starts_on_six_rows_by_three_columns():
    # Herb, 2026-10-22: "Default is 3 columns by 6 rows with A1, A2, A3 and B1 and so on."
    ids = NEW_EXPERIMENT_LAYOUT.well_ids()
    assert (NEW_EXPERIMENT_LAYOUT.rows, NEW_EXPERIMENT_LAYOUT.cols) == (6, 3)
    assert ids[:4] == ["A1", "A2", "A3", "B1"] and ids[-1] == "F3" and len(ids) == 18


def test_a_six_by_three_grid_names_rows_a_to_f_and_columns_1_to_3():
    layout = PlateLayout(rows=6, cols=3)
    assert layout.contains("F3") and layout.contains("A1")
    assert not layout.contains("A4") and not layout.contains("G1")
    assert layout.position("E2") == (4, 1)
    assert layout.position("A4") is None


def test_the_largest_grid_is_8_by_12_and_names_a10_to_h12():
    big = PlateLayout(rows=MAX_ROWS, cols=MAX_COLS)
    ids = big.well_ids()
    assert (MAX_ROWS, MAX_COLS) == (8, 12) and len(ids) == 96
    assert ids[9:12] == ["A10", "A11", "A12"] and ids[-1] == "H12"
    assert big.position("H12") == (7, 11) and big.position("A10") == (0, 9)


@pytest.mark.parametrize("rows, cols", [(0, 3), (9, 3), (4, 0), (4, 13), (-1, 6)])
def test_a_grid_outside_1x1_to_8x12_is_refused(rows, cols):
    with pytest.raises(ValueError, match="1 to 8 rows"):
        PlateLayout(rows=rows, cols=cols)


def test_describe_says_rows_columns_and_the_well_count():
    assert PlateLayout(6, 3).describe() == "6 rows (A–F) × 3 columns (1–3), 18 wells"
    assert PlateLayout(1, 1).describe() == "1 row (A) × 1 column (1), 1 well"


def test_parse_well_id_reads_any_id_on_the_largest_grid_and_nothing_else():
    assert parse_well_id("A1") == (0, 0)
    assert parse_well_id("E1") == (4, 0)
    assert parse_well_id("A10") == (0, 9)
    assert parse_well_id("H12") == (7, 11)
    for bad in ("I1", "A13", "A0", "AA1", "a1", "Z9", "A01", "", "1A", None):
        assert parse_well_id(bad) is None, bad


def test_well_ids_sort_as_a_person_reads_them():
    shuffled = ["A10", "B1", "A2", "A1", "H12", "A11", "B10"]
    assert sorted_well_ids(shuffled) == ["A1", "A2", "A10", "A11", "B1", "B10", "H12"]
    # Every id in an existing experiment (one letter, one digit) sorts exactly as text did.
    old = ["D6", "A1", "C3", "B5", "A6"]
    assert sorted(old, key=well_sort_key) == sorted(old)


def test_an_unparseable_id_sorts_after_every_well_and_does_not_raise():
    assert sorted_well_ids(["Z9", "B2", "A1"]) == ["A1", "B2", "Z9"]


def test_only_a_grid_that_is_not_4x6_is_written_and_absence_reads_back_as_4x6():
    assert layout_to_dict(DEFAULT_LAYOUT) is None
    assert layout_to_dict(PlateLayout(6, 3)) == {"rows": 6, "cols": 3}
    assert layout_from_dict(None) == DEFAULT_LAYOUT
    assert layout_from_dict({"rows": 6, "cols": 3}) == PlateLayout(6, 3)


@pytest.mark.parametrize("raw", [{"rows": 20, "cols": 3}, {"rows": "six", "cols": 3}, {"cols": 3}, [6, 3]])
def test_a_stored_grid_that_cannot_be_read_is_refused_not_guessed(raw):
    # Guessing would draw the plate on a grid its wells were never named on.
    with pytest.raises(ValueError):
        layout_from_dict(raw)
