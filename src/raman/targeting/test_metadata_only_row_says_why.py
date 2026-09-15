"""A metadata-only colour row says whether its file is missing or its embedded image did not decode.

A colour reopened from a session whose embedded original did not decode keeps that original (its scratch
extract is the record's path, and a save re-embeds it). Its row used to say "File not found", which is
false for that colour and sends the operator looking for a file that is inside the session.
"""
import numpy as np  # noqa: F401  (the window helper's module needs numpy loaded)

from raman.imaging import fl_slots
from raman.targeting.test_fl_channels_window import _app, _window  # noqa: F401  (fixture)


def test_a_row_whose_embedded_image_did_not_decode_does_not_say_file_not_found(_app, tmp_path):
    w = _window()
    kept = tmp_path / "fluorescence_green.tif"
    kept.write_bytes(b"not a tiff")
    fl_slots.ensure_channel(w._state["fl"], "1").update(name="LaminB1", file_missing=True, path=str(kept))
    fl_slots.ensure_channel(w._state["fl"], "2").update(name="EdU", file_missing=True)
    w._refresh_fl_status()
    green, red = w._fl_row_widgets["1"]["file"], w._fl_row_widgets["2"]["file"]
    assert "not found" not in green.text().lower(), green.text()
    assert "decode" in green.text().lower() and "orange" in green.styleSheet(), green.text()
    assert red.text() == "File not found — add it again", red.text()
