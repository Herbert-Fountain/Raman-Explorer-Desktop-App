"""The Figure Board draws each well in the colour of the numbers and gate rings drawn over it.

The board's panels carry the gate: rings coloured by each cell's flat-column reading. A record's first
picture plane is its first LOADED colour, so a Blue counterstain in Object mode put Hoechst pixels under
LaminB1's rings, and a board mixing such a well with a Green-only well pooled one brightness over two
stains. Records are written by the real writer from a real ``AppState``, one level per colour, and the
picture is read back off the widget where it matters.
"""
import numpy as np
import pytest
from qtpy.QtWidgets import QApplication

from raman.app.figure_board_panel import FigureBoardPanel
from raman.app.test_figure_board_panel import _caption
from raman.core.app_state import AppState
from raman.imaging import fl_slots
from raman.session.well_view import read_view_record, write_view_record

_HW = (40, 60)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ramp(level):
    return np.linspace(0.0, 40.0, _HW[0] * _HW[1], dtype=np.float32).reshape(_HW) + float(level)


def _record(tmp_path, well_id, colours, readouts):
    """``colours``: ``{cid: (level or None for a missing file, mode)}``."""
    st = AppState()
    st["bf_img"] = (np.arange(_HW[0] * _HW[1]).reshape(_HW) % 50).astype(np.uint16)
    st["labels"] = np.zeros(_HW, np.int32)
    st["um_per_px"] = 0.65
    fl = {"channels": {}, "gates": {}, "gate_channel": None, "readout_flatfield": {}}
    for cid, (level, mode) in colours.items():
        rec = fl_slots.ensure_channel(fl, cid)
        rec["mode"] = mode
        if level is None:
            rec["file_missing"] = True
        else:
            rec["plane"] = _ramp(level)
    st["fl"] = fl
    n = max(len(v) for v in readouts.values())
    st["mosaic_cells"] = [{"id": i + 1, "x": 10.0 + 12 * i, "y": 8.0 + 7 * i, "area_px": 40.0,
                           "fl": {cid: v[i] for cid, v in readouts.items()},
                           "fl_raw": {cid: v[i] for cid, v in readouts.items()}, "excluded": False}
                          for i in range(n)]
    path = tmp_path / f"{well_id}.npz"
    write_view_record(st, str(path), well_id=well_id, capture_id="cap_1")
    return read_view_record(str(path))


def _board(records):
    board = FigureBoardPanel(load_records=lambda wells: [(w, records[w]) for w in wells if w in records],
                             available_wells=lambda: list(records),
                             resolve_field=lambda w, k: (None, ""), gate=lambda: None)
    board._set_every_well(True)
    return board


def test_a_panel_draws_the_colour_of_its_numbers_and_one_colour_shares_one_range(_app, tmp_path):
    records = {"A1": _record(tmp_path, "A1", {"0": (40000.0, "object"), "1": (100.0, "intensity")},
                             {"1": [100.0, 110.0, 120.0]}),
               "A2": _record(tmp_path, "A2", {"1": (300.0, "intensity")}, {"1": [300.0, 310.0]})}
    board = _board(records)
    assert float(np.min(board._planes["A1"])) == pytest.approx(100.0), (
        "A1's panel drew Hoechst (40000) under LaminB1's rings")
    rng = board.panel_range("A1")
    assert rng.high < 1000.0, f"A1 was drawn at a range reaching {rng.high}"
    assert board.panel_range("A2") == rng and board.display_range() == rng


def test_panels_of_two_colours_are_ranged_apart(_app, tmp_path):
    records = {"A1": _record(tmp_path, "A1", {"0": (5000.0, "intensity")}, {"0": [1.0, 2.0]}),
               "A2": _record(tmp_path, "A2", {"2": (60.0, "intensity")}, {"2": [3.0, 4.0]})}
    board = _board(records)
    blue, red = board.panel_range("A1"), board.panel_range("A2")
    assert (blue.low, blue.high) != (red.low, red.high), "two colours were drawn on one pooled range"
    assert blue.low >= 5000.0 and red.high <= 100.0, (blue, red)
    assert board.display_range() is None
    said = board._shared_lbl.text()
    assert "Blue" in said and "Red" in said, said
    plan = board.export_plan()
    assert plan.display_for("A1") == blue and plan.display_for("A2") == red, (
        "the export must carry the per colour ranges the board was drawn at")


def test_a_panel_whose_numbers_colour_has_no_picture_says_so_under_it(_app, tmp_path):
    records = {"A1": _record(tmp_path, "A1", {"0": (None, "intensity"), "1": (999.0, "intensity")},
                             {"0": [42.0, 43.0]})}
    board = _board(records)
    assert board._planes.get("A1") is None, "Green's pixels were drawn under Blue's numbers"
    caption = _caption(board, "A1")
    assert "Blue" in caption and "picture" in caption, caption


def test_the_exported_figure_draws_no_other_colour_and_its_summary_says_why(_app, tmp_path):
    """The full resolution export of the same well: the bundle holds only Green's file, the numbers are
    Blue's. The export must not draw Green, and the summary is where the operator is told."""
    from raman.app.figure_board_panel import _export_work
    from raman.session import figure_board as fb
    from raman.session.test_figure_board import _write_v4_bundle
    records = {"A1": _record(tmp_path, "A1", {"0": (None, "intensity"), "1": (999.0, "intensity")},
                             {"0": [42.0, 43.0]})}
    bundle = _write_v4_bundle(tmp_path / "A1.zip", shape=_HW, levels={"1": 2222})
    loaded = []

    def _load(panel):
        got = fb.read_full_panel(bundle, str(tmp_path / "A1.npz"), well_id=panel.well_id)
        loaded.append(got.fluorescence)
        return got

    board = _board(records)
    payload = _export_work(board.export_plan(), _load, {"A1": "A1"}, None,
                           {"image": str(tmp_path / "figure.png"), "csv": None}, list(records.values()))
    assert loaded == [None], "the export decoded Green's file for a well whose numbers are Blue"
    summary = FigureBoardPanel._export_summary(payload)
    assert "A1:" in summary and "Blue" in summary and "picture" in summary, summary
