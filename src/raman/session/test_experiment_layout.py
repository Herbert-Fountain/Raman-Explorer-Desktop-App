"""An experiment's own well grid (Herb, 2026-10-21): which wells it can hold, refusing a change that would
leave out a well holding anything, and never renaming a well."""
import datetime as dt

import pytest

from raman.session.experiment import (
    Experiment,
    LayoutRefused,
    WellHandle,
    apply_experiment_meta,
    change_layout,
    experiment_meta_dict,
    new_experiment,
    normalize_gate,
    plate_well_ids,
    wells_holding_data_outside,
)
from raman.session.plate_layout import DEFAULT_LAYOUT, NEW_EXPERIMENT_LAYOUT, PlateLayout
from raman.session.timeline import SCOPE_WELLS, timeline_from_dict, timeline_to_dict

SIX_BY_THREE = PlateLayout(6, 3)
EIGHT_BY_TWELVE = PlateLayout(8, 12)


def test_an_experiment_with_no_grid_given_is_the_24_well_plate():
    exp = new_experiment(experiment_id="e")
    assert exp.layout == DEFAULT_LAYOUT
    assert plate_well_ids(exp) == plate_well_ids() == DEFAULT_LAYOUT.well_ids()


def test_a_six_by_three_experiment_holds_f3_and_refuses_a4():
    exp = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    assert plate_well_ids(exp)[-1] == "F3"
    exp.ensure_well("F3")
    exp.add_well(WellHandle("E1"))
    with pytest.raises(ValueError, match="A4.*6 rows"):
        exp.ensure_well("A4")
    with pytest.raises(ValueError, match="A4"):
        exp.add_well(WellHandle("A4"))


def test_an_eight_by_twelve_experiment_holds_a10_and_h12():
    exp = new_experiment(experiment_id="e", layout=EIGHT_BY_TWELVE)
    for wid in ("A10", "A12", "H12", "E1"):
        exp.ensure_well(wid)
    assert set(exp.wells) == {"A10", "A12", "H12", "E1"}
    with pytest.raises(ValueError):
        exp.ensure_well("A13")


# ---- changing the grid ----------------------------------------------------------------------------

def test_a_grow_from_4x6_to_8x12_keeps_every_well_as_it_was():
    exp = new_experiment(experiment_id="e")
    exp.ensure_well("D6").metadata["cell_type"] = "pHDF"
    change_layout(exp, EIGHT_BY_TWELVE)
    assert exp.layout == EIGHT_BY_TWELVE
    assert exp.wells["D6"].metadata == {"cell_type": "pHDF"}


def test_a_shrink_past_a_well_with_data_is_refused_and_names_it():
    exp = new_experiment(experiment_id="e")
    exp.ensure_well("A1").bundle_path = "/x/A1.zip"
    exp.ensure_well("A4").bundle_path = "/x/A4.zip"
    exp.ensure_well("D6").metadata["cell_type"] = "pHDF"
    with pytest.raises(LayoutRefused) as err:
        change_layout(exp, SIX_BY_THREE)
    assert err.value.wells == ["A4", "D6"]
    assert "A4" in str(err.value) and "D6" in str(err.value)
    assert exp.layout == DEFAULT_LAYOUT                    # nothing changed
    assert set(exp.wells) == {"A1", "A4", "D6"}


def test_a_shrink_past_an_empty_well_entry_goes_ahead_and_drops_the_entry():
    # Herb's passage 4 index holds "D3": {} — no bundle, no parameters. It must not block a change.
    exp = new_experiment(experiment_id="e")
    exp.ensure_well("A1").bundle_path = "/x/A1.zip"
    exp.ensure_well("D6")
    change_layout(exp, SIX_BY_THREE)
    assert exp.layout == SIX_BY_THREE and set(exp.wells) == {"A1"}


@pytest.mark.parametrize("what, put", [
    ("a saved well", lambda e: setattr(e.ensure_well("B5"), "bundle_path", "/x/B5.zip")),
    ("images", lambda e: setattr(e.ensure_well("B5"), "source", {"kind": "file", "bf": "/b.tif"})),
    ("a comparison record", lambda e: setattr(e.ensure_well("B5"), "view_path", "/v/B5.npz")),
    ("parameters", lambda e: e.set_field("B5", "cell_type", "pHDF")),
    ("the open well", lambda e: (e.ensure_well("B5"), e.set_active("B5"))),
    ("the gate", lambda e: e.set_gate_settings(selected_only=True, wells=["A1", "B5"])),
    ("the time course", lambda e: (e.timeline.add_day(1, dt.date(2026, 10, 20)),
                                   e.timeline.add_event(1, "harvest", scope=SCOPE_WELLS, wells=["B5"]))),
    ("a slide", lambda e: e.slides.update({"cap_0123456789abcdef": {"file": "/s.zip", "wells": ["B5"]}})),
])
def test_each_kind_of_data_in_a_well_blocks_a_shrink(what, put):
    exp = new_experiment(experiment_id="e")
    put(exp)
    held = wells_holding_data_outside(exp, SIX_BY_THREE)
    assert list(held) == ["B5"], what
    with pytest.raises(LayoutRefused, match="B5"):
        change_layout(exp, SIX_BY_THREE)


def test_a_saved_well_file_on_disk_blocks_a_shrink_even_when_the_index_does_not_list_it(tmp_path):
    (tmp_path / "wells").mkdir()
    (tmp_path / "wells" / "C5.zip").write_bytes(b"PK")
    exp = new_experiment(experiment_id="e")
    exp.folder = str(tmp_path)
    with pytest.raises(LayoutRefused, match="C5"):
        change_layout(exp, SIX_BY_THREE)


def test_the_refusal_lists_wells_in_reading_order_with_what_each_holds():
    exp = new_experiment(experiment_id="e", layout=EIGHT_BY_TWELVE)
    exp.ensure_well("A10").bundle_path = "/x/A10.zip"
    exp.set_field("A4", "cell_type", "pHDF")
    with pytest.raises(LayoutRefused) as err:
        change_layout(exp, SIX_BY_THREE)
    assert err.value.wells == ["A4", "A10"]
    text = str(err.value)
    assert text.index("A4") < text.index("A10")
    assert "parameters" in text and "saved well" in text
    assert "never renamed" in text


# ---- readers with no experiment at hand check the id's FORMAT, not the 24-well plate --------------

def test_a_stored_gate_keeps_e1_and_a10_and_still_drops_what_is_not_a_well_id():
    gate = normalize_gate({"selected_only": True, "wells": ["A3", "E1", "A10", "Z9"]})
    assert gate["wells"] == ["A3", "E1", "A10"]


def test_a_stored_time_course_event_on_e1_is_kept_on_load():
    raw = {"days": [{"day": 2, "date": "2026-10-20",
                     "events": [{"kind": "harvest", "scope": "wells", "wells": ["E1", "A10", "Z9"]}]}]}
    tl = timeline_from_dict(raw)
    assert list(tl.day(2).events[0].wells) == ["E1", "A10"]
    assert timeline_to_dict(tl)["days"][0]["events"][0]["wells"] == ["E1", "A10"]


# ---- the grid travels with the experiment's metadata (the plate before any folder exists) ---------

def test_the_metadata_snapshot_carries_a_grid_that_is_not_4x6_and_restores_it():
    src = new_experiment(experiment_id="e", layout=SIX_BY_THREE)
    src.set_field("F3", "cell_type", "pHDF")
    held = experiment_meta_dict(src)
    assert held["plate"] == {"rows": 6, "cols": 3}
    dst = new_experiment(experiment_id="f")
    apply_experiment_meta(dst, held)
    assert dst.layout == SIX_BY_THREE and dst.wells["F3"].metadata == {"cell_type": "pHDF"}


def test_a_4x6_snapshot_writes_no_grid_and_a_snapshot_without_one_is_read_as_4x6():
    assert "plate" not in experiment_meta_dict(new_experiment(experiment_id="e"))
    # A payload written before grids existed was made on the 24-well plate, and may name B5.
    dst = new_experiment(experiment_id="f", layout=NEW_EXPERIMENT_LAYOUT)
    apply_experiment_meta(dst, {"name": "old", "wells": {"B5": {"cell_type": "pHDF"}}})
    assert dst.layout == DEFAULT_LAYOUT and dst.wells["B5"].metadata == {"cell_type": "pHDF"}


def test_an_empty_snapshot_leaves_a_new_experiment_on_its_own_grid():
    dst = new_experiment(experiment_id="f", layout=NEW_EXPERIMENT_LAYOUT)
    apply_experiment_meta(dst, {})
    assert dst.layout == NEW_EXPERIMENT_LAYOUT


def test_experiment_dataclass_default_is_4x6():
    assert Experiment(experiment_id="x").layout == DEFAULT_LAYOUT
