"""The well grid on disk: ``experiment.json``'s ``plate`` key (Herb, 2026-10-21).

What matters is that every experiment that exists today opens unchanged — an index with no ``plate`` key is
the 24-well plate and is rewritten without one — and that an experiment on another grid opens with the wells
that grid names. The schema does not move (the additive-key policy at experiment_store.SCHEMA_VERSION).
"""
import json

import pytest

from raman.session.experiment_store import (
    INDEX_NAME,
    SCHEMA_VERSION,
    create_experiment,
    load_experiment,
    sync_wells,
    write_index,
)
from raman.session.plate_layout import DEFAULT_LAYOUT, PlateLayout

SIX_BY_THREE = PlateLayout(6, 3)
EIGHT_BY_TWELVE = PlateLayout(8, 12)


def _index(folder):
    return json.loads((folder / INDEX_NAME).read_text(encoding="utf-8"))


def test_a_six_by_three_experiment_is_written_with_its_grid_and_opens_naming_e1_and_f3(tmp_path):
    exp = create_experiment(str(tmp_path), name="pHDF", layout=SIX_BY_THREE)
    exp.set_field("E1", "cell_type", "pHDF")
    exp.set_field("F3", "cell_type", "pHDF")
    write_index(exp)
    raw = _index(tmp_path)
    assert raw["plate"] == {"rows": 6, "cols": 3}
    assert raw["schema"] == SCHEMA_VERSION == 1
    back = load_experiment(str(tmp_path))
    assert back.layout == SIX_BY_THREE
    assert set(back.wells) == {"E1", "F3"}


def test_an_eight_by_twelve_experiment_round_trips_a10_and_h12(tmp_path):
    exp = create_experiment(str(tmp_path), layout=EIGHT_BY_TWELVE)
    exp.ensure_well("A10").source = {"kind": "file", "bf": "/img/A10.tif"}
    exp.ensure_well("H12")
    write_index(exp)
    back = load_experiment(str(tmp_path))
    assert back.layout == EIGHT_BY_TWELVE and set(back.wells) == {"A10", "H12"}
    assert back.wells["A10"].source == {"kind": "file", "bf": "/img/A10.tif"}


def test_an_index_with_no_grid_opens_as_4x6_and_is_rewritten_exactly_as_it_was(tmp_path):
    exp = create_experiment(str(tmp_path), name="Plate A")
    exp.set_field("D6", "cell_type", "Huh7")
    write_index(exp)
    before = (tmp_path / INDEX_NAME).read_bytes()
    assert "plate" not in _index(tmp_path)
    back = load_experiment(str(tmp_path))
    assert back.layout == DEFAULT_LAYOUT
    write_index(back)
    assert (tmp_path / INDEX_NAME).read_bytes() == before


def test_create_with_no_grid_given_is_the_24_well_plate(tmp_path):
    assert create_experiment(str(tmp_path)).layout == DEFAULT_LAYOUT


def test_an_index_naming_a_well_its_own_grid_does_not_have_is_refused_by_name(tmp_path):
    exp = create_experiment(str(tmp_path), layout=SIX_BY_THREE)
    write_index(exp)
    raw = _index(tmp_path)
    raw["wells"] = {"A4": {"metadata": {"cell_type": "x"}}}
    (tmp_path / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match="A4.*6 rows"):
        load_experiment(str(tmp_path))


def test_a_grid_that_cannot_be_read_is_refused_not_drawn_as_4x6(tmp_path):
    exp = create_experiment(str(tmp_path))
    write_index(exp)
    raw = _index(tmp_path)
    raw["plate"] = {"rows": 30, "cols": 3}
    (tmp_path / INDEX_NAME).write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError, match=INDEX_NAME):
        load_experiment(str(tmp_path))


def test_a_gate_and_a_time_course_on_e1_survive_a_round_trip(tmp_path):
    exp = create_experiment(str(tmp_path), layout=SIX_BY_THREE)
    exp.set_gate_settings(selected_only=True, wells=["E1", "A2"])
    exp.timeline.add_day(3, "10-20-26")
    exp.timeline.add_event(3, "harvest", scope="wells", wells=["E1"])
    write_index(exp)
    back = load_experiment(str(tmp_path))
    assert back.gate_settings()["wells"] == ["E1", "A2"]
    assert back.timeline.is_harvested("E1")


def test_sync_adopts_a_saved_e1_well_on_a_six_by_three_plate(tmp_path):
    exp = create_experiment(str(tmp_path), layout=SIX_BY_THREE)
    (tmp_path / "wells" / "E1.zip").write_bytes(b"not really a zip")
    sync_wells(exp)
    assert exp.wells["E1"].bundle_path.endswith("E1.zip")


def test_sync_does_not_adopt_a_well_file_the_grid_has_no_place_for(tmp_path):
    # Only a file copied in by hand can get here: a grid change is refused while wells/A4.zip exists.
    exp = create_experiment(str(tmp_path), layout=SIX_BY_THREE)
    (tmp_path / "wells" / "A4.zip").write_bytes(b"PK")
    sync_wells(exp)
    assert "A4" not in exp.wells
