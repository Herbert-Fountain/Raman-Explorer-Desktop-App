"""The picture a surface draws beside a well's numbers is the colour those numbers are.

A view record stores a picture plane for every LOADED colour, Blue first, while its flat ``fl`` column
(the medians, the gate counts, the rings) is the first colour that HAS READOUTS. The two differ whenever
a loaded colour has none: a Blue counterstain in Object mode, a colour just replaced and not recomputed,
or a colour whose file is missing while its readouts are kept. Every consumer drew plane 0, so one
stain's pixels sat under another stain's numbers with no warning, and the figure board pooled one
brightness range over two stains.

Every record here is written by the real writer from a real ``AppState``, and every colour has a
DISTINCT level, so a surface that drew the wrong plane lands on a different number.
"""
import numpy as np
import pytest

from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.session import figure_board as fb
from raman.session.test_figure_board import _write_v4_bundle
from raman.session.well_view import read_view_record, write_view_record

_HW = (40, 60)
#: Distinct per colour: a drawn plane names its colour by its level.
_BLUE, _GREEN, _RED = 40000.0, 999.0, 131.0


def _state(colours, readouts, *, gate_quantity_values=None):
    """A real AppState. ``colours`` is ``{cid: dict(level=, name=, mode=, missing=)}``; ``readouts`` is
    ``{cid: [per-cell value, ...]}``, the only colours the cells carry readings for."""
    st = AppState()
    st["bf_img"] = np.arange(_HW[0] * _HW[1], dtype=np.uint16).reshape(_HW) % 97
    st["labels"] = np.zeros(_HW, np.int32)
    st["um_per_px"] = 0.65
    fl = {"channels": {}, "gates": {}, "gate_channel": None,
          "readout_flatfield": {cid: {"applied": True, "scope": "capture"} for cid in readouts}}
    for cid, spec in colours.items():
        rec = fl_slots.ensure_channel(fl, cid)
        rec["name"] = spec.get("name", "")
        rec["mode"] = spec.get("mode", "intensity")
        if spec.get("missing"):
            rec["file_missing"] = True
        else:
            rec["plane"] = np.full(_HW, spec["level"], np.float32)
    st["fl"] = fl
    n = max((len(v) for v in readouts.values()), default=0)
    st["mosaic_cells"] = [{"id": i + 1, "x": 5.0 + 9 * i, "y": 4.0 + 6 * i, "area_px": 30.0,
                           "fl": {cid: vals[i] for cid, vals in readouts.items()},
                           "fl_raw": {cid: vals[i] for cid, vals in readouts.items()},
                           "excluded": False} for i in range(n)]
    return st


def _write(tmp_path, well_id, st, capture_id="cap_1"):
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id=capture_id)
    return str(path)


def _blue_object_green_measured(tmp_path, well_id="A1"):
    """The operator's case: a Hoechst counterstain in Blue set to Object (so never measured) and
    LaminB1 in Green, measured."""
    st = _state({"0": dict(level=_BLUE, name="Hoechst", mode="object"),
                 "1": dict(level=_GREEN, name="LaminB1")},
                {"1": [5000.0, 5001.0, 5002.0, 5003.0, 5004.0]})
    return _write(tmp_path, well_id, st)


def test_the_premise_the_picture_and_the_numbers_are_different_colours_in_the_record(tmp_path):
    rec = read_view_record(_blue_object_green_measured(tmp_path))
    assert list(rec["fl_image_cids"]) == ["0", "1"] and str(rec["fl_flat_cid"]) == "1"


def test_the_board_draws_the_plane_of_the_colour_its_numbers_are(tmp_path):
    rec = read_view_record(_blue_object_green_measured(tmp_path))
    drawn = fb.record_pixels(rec)
    assert drawn is not None
    assert float(drawn.max()) == _GREEN, (
        f"the board drew {float(drawn.max())} under LaminB1's numbers; Hoechst is {_BLUE}")


def test_a_colour_with_numbers_and_no_picture_draws_nothing_rather_than_another_colour(tmp_path):
    """The reverse case: Blue's file is missing (its readouts kept) while Green is loaded. The numbers
    are Blue's, and the record holds no Blue picture, so no picture is the honest answer."""
    st = _state({"0": dict(name="EdU", missing=True), "1": dict(level=_GREEN, name="LaminB1")},
                {"0": [42.0, 43.0, 44.0]})
    rec = read_view_record(_write(tmp_path, "A1", st))
    assert str(rec["fl_flat_cid"]) == "0" and list(rec["fl_image_cids"]) == ["1"], "premise"
    assert fb.record_pixels(rec) is None, "Green's pixels were drawn under Blue's numbers"


def test_a_record_written_before_colours_were_tracked_keeps_plane_zero(tmp_path):
    rec = dict(read_view_record(_blue_object_green_measured(tmp_path)))
    for key in ("fl_flat_cid", "fl_raw_flat_cid", "fl_channel_names", "fl_image_cids", "fl_image_names",
                "fl_colours_recorded"):
        rec.pop(key, None)
    assert float(fb.record_pixels(rec).max()) == _BLUE


def test_an_explicit_channel_is_still_the_plane_asked_for(tmp_path):
    rec = read_view_record(_blue_object_green_measured(tmp_path))
    assert float(fb.record_pixels(rec, 0).max()) == _BLUE
    assert float(fb.record_pixels(rec, 1).max()) == _GREEN


def test_one_colour_across_wells_is_pooled_into_one_range(tmp_path):
    """A1 draws Green (its numbers are Green) and A2 is Green only: one colour, one range, and the
    Hoechst plane in A1 must not reach it."""
    a1 = read_view_record(_blue_object_green_measured(tmp_path))
    a2 = read_view_record(_write(tmp_path, "A2", _state({"1": dict(level=_GREEN + 500.0)},
                                                        {"1": [7000.0, 7100.0]})))
    rng = fb.board_display_range([a1, a2], percentiles=(0.0, 100.0))
    assert rng.usable and (rng.low, rng.high) == (_GREEN, _GREEN + 500.0), rng


def test_a_range_is_never_pooled_over_two_colours(tmp_path):
    """A1's numbers are Blue and A2's are Red. Two stains are not one brightness scale, so there is no
    one range for them and the model says so instead of pooling."""
    a1 = read_view_record(_write(tmp_path, "A1", _state({"0": dict(level=_BLUE)}, {"0": [1.0, 2.0]})))
    a2 = read_view_record(_write(tmp_path, "A2", _state({"2": dict(level=_RED)}, {"2": [3.0, 4.0]})))
    rng = fb.board_display_range([a1, a2], percentiles=(0.0, 100.0))
    assert not (rng.low <= _RED and rng.high >= _BLUE and rng.usable), f"pooled over two colours: {rng}"
    assert rng.note, "a refused range must say why"
    ranges = fb.colour_display_ranges([("0", fb.record_pixels(a1)), ("2", fb.record_pixels(a2))],
                                      percentiles=(0.0, 100.0))
    assert (ranges["0"].low, ranges["0"].high) == (_BLUE, _BLUE)
    assert (ranges["2"].low, ranges["2"].high) == (_RED, _RED)


def test_the_full_resolution_export_defaults_to_the_colour_of_the_numbers(tmp_path):
    """The bundle holds Blue 500 and Green 2222; the record's numbers are Green. The export drew the
    record's first picture plane (Blue)."""
    bundle = _write_v4_bundle(tmp_path / "A1.zip", shape=_HW, levels={"0": 500, "1": 2222})
    view = _blue_object_green_measured(tmp_path)
    panel = fb.read_full_panel(bundle, view, well_id="A1")
    assert panel.fluorescence is not None
    assert int(panel.fluorescence.max()) == 2222, "the export drew another colour than the numbers"


def test_the_export_draws_no_other_colour_when_the_numbers_colour_has_no_file(tmp_path):
    bundle = _write_v4_bundle(tmp_path / "A1.zip", shape=_HW, levels={"1": 2222})
    st = _state({"0": dict(name="EdU", missing=True), "1": dict(level=_GREEN, name="LaminB1")},
                {"0": [42.0, 43.0, 44.0]})
    panel = fb.read_full_panel(bundle, _write(tmp_path, "A1", st), well_id="A1")
    assert panel.fluorescence is None, "Green's file was drawn under Blue's numbers"
    assert "Blue" in panel.note, panel.note


@pytest.mark.parametrize("levels", [{"0": 500, "1": 2222}])
def test_a_named_colour_still_wins_over_the_default(tmp_path, levels):
    bundle = _write_v4_bundle(tmp_path / "A1.zip", shape=_HW, levels=levels)
    panel = fb.read_full_panel(bundle, _blue_object_green_measured(tmp_path), well_id="A1", cid="0")
    assert int(panel.fluorescence.max()) == 500
