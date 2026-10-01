"""A save that cannot embed a colour's image says what adding the file again costs.

Adding a colour's file again is a Replace, and a Replace discards that colour's per-cell readouts and
gate (the confirmation says so). The save-time warning used to say the readouts and gate "were kept - add
the file again and save to embed it", which reads as if re-adding keeps them.
"""
from raman.imaging import fl_slots
from raman.session import session_io


def _fl():
    return {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}


def test_a_vanished_file_warning_says_adding_it_again_discards_readouts_and_gate(tmp_path):
    fl = _fl()
    fl_slots.ensure_channel(fl, "1").update(plane=None, path=str(tmp_path / "gone.tif"), file_missing=True,
                                            name="LaminB1")
    (warning,) = session_io.fl_save_block(fl)["warnings"]
    assert "Green" in warning and "discards" in warning, warning
    assert "add the file again and save to embed" not in warning.lower(), warning


def test_an_unreadable_embedded_original_warning_says_the_same(tmp_path):
    fl = _fl()
    fl_slots.ensure_channel(fl, "2").update(plane=None, path=None, file_missing=True,
                                            embedded_unreadable="BadZipFile: Bad CRC-32")
    (warning,) = session_io.fl_save_block(fl)["warnings"]
    assert "Red" in warning and "discards" in warning, warning
    assert "add the file again and save to embed" not in warning.lower(), warning
