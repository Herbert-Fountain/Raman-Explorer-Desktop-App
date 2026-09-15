"""An Object-mode color's readouts are never shown as a current check mark.

Compute Per-Cell Readouts measures only Intensity colors, so an Object-mode color keeps whatever an earlier
compute left on its cells: values from before later cell edits or a flat-field toggle, and none at all for a
cell added since. ``readout_status_text`` ignored the mode and showed those as a ✓. Per-color values are
DISTINCT so a status bound to the wrong color cannot pass.
"""
import numpy as np

from raman.imaging import fl_slots

BLUE, GREEN, RED = "0", "1", "2"


def _state():
    """Blue (Intensity) and Green (Object) both computed at their current alignment; Red (Object) never."""
    fl = {"gates": {}, "readout_flatfield": {}, "gate_channel": GREEN}
    for k, cid in enumerate((BLUE, GREEN, RED), start=1):
        rec = fl_slots.ensure_channel(fl, cid)
        rec.update(plane=np.full((3, 5), 100 * k, np.uint16), offset=[k, -k], rot=k % 4,
                   mode="intensity" if cid == BLUE else "object")
        if cid != RED:
            fl["readout_flatfield"][cid] = {"applied": False, "method": None, "scope": None,
                                            "rot": k % 4, "offset": [k, -k]}
    cells = [{"id": 1, "fl": {BLUE: 11.5, GREEN: 22.25}}, {"id": 2, "fl": {BLUE: 13.5, GREEN: 24.25}}]
    return fl, cells


def test_an_object_mode_color_is_never_a_check_mark():
    fl, cells = _state()
    assert fl_slots.readout_status_text(fl, cells) == (
        "Readouts: Blue ✓ · Green not recomputed (Object mode) · Red not computed (Object mode)")


def test_the_control_the_same_colors_in_intensity_mode_read_as_before():
    fl, cells = _state()
    fl["channels"][GREEN]["mode"] = "intensity"
    fl["channels"][RED]["mode"] = None                          # unset means Intensity, as Compute reads it
    assert fl_slots.readout_status_text(fl, cells) == "Readouts: Blue ✓ · Green ✓ · Red not computed"


def test_object_mode_ranks_below_not_loaded_file_missing_and_failed_but_above_out_of_date():
    """Precedence, first match wins: not loaded > file missing > failed > Object mode > not computed >
    out of date > ✓. "Out of date" asks for a recompute that an Object-mode color never gets."""
    fl, cells = _state()
    fl["channels"][GREEN]["offset"] = [9, 9]                    # nudged after computing: also out of date
    assert "Green not recomputed (Object mode)" in fl_slots.readout_status_text(fl, cells)
    fl["channels"][GREEN]["readout_error"] = "MemoryError: x"
    assert "Green failed" in fl_slots.readout_status_text(fl, cells)
    fl["channels"][GREEN].update(plane=None, file_missing=True)
    assert "Green file missing" in fl_slots.readout_status_text(fl, cells)
    fl["channels"][RED]["plane"] = None
    assert "Red not loaded" in fl_slots.readout_status_text(fl, cells)


def test_measures_intensity_is_the_one_rule_compute_uses():
    fl, _cells = _state()
    assert fl_slots.measures_intensity(fl, BLUE) is True
    assert fl_slots.measures_intensity(fl, GREEN) is False
    fl["channels"][GREEN]["mode"] = None
    assert fl_slots.measures_intensity(fl, GREEN) is True
    assert fl_slots.measures_intensity({}, RED) is True        # no record: nothing says Object
