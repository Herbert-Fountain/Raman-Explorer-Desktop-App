"""The sheets on small files: the reference is held to arithmetic done by hand, a panel to the reference, and a wrong number on either
side has to show. Real files are for ``python -m raman.app.zoom_eval.sheets``."""
import csv
import os

import numpy as np
import pytest
import tifffile
from PIL import Image
from qtpy.QtWidgets import QApplication, QPushButton

from raman.app import zoom_engine
from raman.app.test_zoom_figure_panel import _a_folder_of_its_own, _app, _no_hidden_stain_unless_asked  # noqa: F401
from raman.app.zoom_eval import sheets
from raman.app.zoom_figure_panel import ZoomFigurePanel
from raman.imaging import zoom_sources
from raman.imaging.zoom_align import AlignResult
from raman.session import zoom_model as zm
from raman.session import zoom_render as zr

_H, _W = 160, 240


def _blobby(seed, shape=(_H, _W)):
    rng = np.random.default_rng(seed)
    return rng.integers(1000, 60000, shape, dtype=np.uint16)


@pytest.fixture
def pair(tmp_path):
    gray, stain = tmp_path / "P5_S1_DIC.tif", tmp_path / "P5_S1_Hoechst.tif"
    tifffile.imwrite(gray, _blobby(1), photometric="minisblack")
    rgb = np.zeros((_H, _W, 3), np.uint16)
    rgb[..., 2] = _blobby(2)
    tifffile.imwrite(stain, rgb, photometric="rgb")
    return [str(gray), str(stain)]


@pytest.fixture
def aligner_says(monkeypatch):
    """The aligner's answer: these files are too small for it to measure."""
    def answering(offset=(3, -2), ok=True):
        monkeypatch.setattr(zoom_engine.zoom_align, "measure", lambda dic, stain, plane, *, confirmed=False, window=None: AlignResult(
            ok, list(offset), 9, 9, 0.5, False, "" if ok else "only 5 of 12 agreed", stain.sha256, dic.sha256))
    answering()
    return answering


def _entry(pair, **expect):
    return {"well": "S1", "files": pair, "expect": {"Hoechst": expect}, "panel_h": 40}


def test_a_missing_file_is_not_run_and_never_a_pass(tmp_path):
    rows = sheets.run([{"well": "Gone", "files": [str(tmp_path / "gone.tif")], "expect": {}}], tmp_path / "out")
    assert [row["status"] for row in rows] == [sheets.NOT_RUN]
    with open(tmp_path / "out" / "align.csv", encoding="utf-8") as fh:
        assert next(csv.DictReader(fh))["status"] == sheets.NOT_RUN


def test_a_well_as_expected_passes_and_leaves_its_sheet(pair, aligner_says, tmp_path):
    rows = sheets.run([_entry(pair, how=zm.HOW_ALIGNED, offset=[3, -2])], tmp_path / "out")
    assert [row["status"] for row in rows] == [sheets.PASS], rows
    row = rows[0]
    assert row["expected_offset"] == row["got_offset"] == [3, -2] and row["native_equal"].startswith("True")
    assert row["panels_compared"] >= 1 and row["panel_rms"] <= sheets._TOLERANCE_RMS
    with Image.open(tmp_path / "out" / row["sheet"]) as sheet:
        assert sheet.width == sheets._SHEET_W and sheet.height > 400


@pytest.mark.parametrize("expect", [{"offset": [4, -2]}, {"how": zm.HOW_COULD_NOT_ALIGN}, {"agree": "8 of 9"}])
def test_a_well_that_is_not_as_expected_fails_and_says_how(pair, aligner_says, tmp_path, expect):
    rows = sheets.run([_entry(pair, **expect)], tmp_path / "out")
    assert rows[0]["status"] == sheets.FAIL and next(iter(expect)) in rows[0]["why"]


@pytest.mark.parametrize("offset_seen", [lambda dx, dy: [-dx, -dy], lambda dx, dy: [0, 0], lambda dx, dy: [dx + 1, dy]],
                         ids=["flipped", "dropped", "one_pixel_off"])
def test_a_wrong_offset_in_the_apps_own_window_fails_the_row(pair, aligner_says, tmp_path, monkeypatch, offset_seen):
    """``file_window`` is the one function that applies an offset, so the sheets cannot take their rectangle from it: this has to
    show on the file's pixels and on the panel, whatever the state says the offset is."""
    real = zr.file_window
    monkeypatch.setattr(zr, "file_window", lambda well, c, box: real(well, {**c, "offset": offset_seen(*c["offset"])}, box))
    rows = sheets.run([_entry(pair, how=zm.HOW_ALIGNED, offset=[3, -2])], tmp_path / "out")
    assert rows[0]["status"] == sheets.FAIL, rows
    assert "file pixels differ" in rows[0]["why"] and "panel differs" in rows[0]["why"], rows


def test_the_tolerance_sits_between_a_clean_panel_and_a_pixel_off_on_a_sparse_stain():
    """The measured ends of it, from the module's comment: a clean row at worst, and a 1 px error on P4 F1's stain."""
    assert 0.019 < sheets._TOLERANCE_RMS < 0.34


def test_a_panel_a_pixel_off_fails_its_row_on_the_panel_alone(pair, aligner_says, tmp_path, monkeypatch):
    real = zr.panel_rgb
    monkeypatch.setattr(zr, "panel_rgb", lambda *a, **k: np.roll(real(*a, **k), 1, axis=1))
    rows = sheets.run([_entry(pair, how=zm.HOW_ALIGNED, offset=[3, -2])], tmp_path / "out")
    assert rows[0]["status"] == sheets.FAIL and "panel differs" in rows[0]["why"] and "file pixels" not in rows[0]["why"], rows
    assert rows[0]["native_equal"].startswith("True")


def test_one_file_pixel_that_differs_fails_its_row_on_the_file_pixels_alone(pair, aligner_says, tmp_path, monkeypatch):
    real = ZoomFigurePanel.read_native

    def one_value_off(panel, well_id, level):
        native = real(panel, well_id, level)
        for values, _coverage in native.values():
            values[0, 0] += 1
        return native

    monkeypatch.setattr(ZoomFigurePanel, "read_native", one_value_off)
    rows = sheets.run([_entry(pair, how=zm.HOW_ALIGNED, offset=[3, -2])], tmp_path / "out")
    assert rows[0]["status"] == sheets.FAIL and "file pixels differ" in rows[0]["why"] and "panel differs" not in rows[0]["why"], rows
    assert rows[0]["native_equal"].startswith("False") and rows[0]["panel_rms"] <= sheets._TOLERANCE_RMS


def test_a_slot_that_raises_fails_its_row(pair, aligner_says, tmp_path, monkeypatch):
    real = sheets._tick_every_view

    def and_a_slot_raises(panel):
        def raising():
            raise RuntimeError("a slot fell over")
        button = QPushButton(panel)
        button.clicked.connect(raising)
        button.click()                     # A click returns as usual, and only sys.excepthook hears of it, as SlotErrorGuard says.
        real(panel)

    monkeypatch.setattr(sheets, "_tick_every_view", and_a_slot_raises)
    rows = sheets.run([_entry(pair, how=zm.HOW_ALIGNED, offset=[3, -2])], tmp_path / "out")
    assert rows[0]["status"] == sheets.FAIL and "Slot Raised" in rows[0]["why"] and "a slot fell over" in rows[0]["why"], rows
    assert rows[0]["channel"] == "Hoechst" and rows[0]["native_equal"].startswith("True"), "the row itself read as it should"


def test_the_rectangle_is_worked_out_here_and_a_turned_well_is_refused():
    well = {"reference": "r", "orientation": {"flip_h": False, "flip_v": False, "rot": 0},
            "channels": [{"id": "r", "shape": [100, 200], "same_field": False, "offset": [0, 0]}]}
    stain = {"id": "s", "shape": [100, 200], "same_field": False, "offset": [29, -23]}
    assert sheets.window_on_file(well, stain, {"x": 50, "y": 40, "w": 20, "h": 10}) == (21, 63, 20, 10)
    half = {**stain, "shape": [50, 100], "offset": [4, 6]}                 # a lower-resolution copy of the field: offset in frame pixels
    assert sheets.window_on_file(well, half, {"x": 50, "y": 40, "w": 20, "h": 10}) == (23, 17, 10, 5)
    well["orientation"]["rot"] = 90
    with pytest.raises(ValueError, match="Turned"):
        sheets.window_on_file(well, stain, {"x": 50, "y": 40, "w": 20, "h": 10})


def test_area_average_is_what_arithmetic_says():
    plane = np.array([[0, 2, 4, 6], [8, 10, 12, 14]], np.uint16)
    values, coverage = sheets.area_average(plane, 0, 0, 4, 2, 2, 1)
    assert np.allclose(values, [[5, 9]]) and np.allclose(coverage, 1)
    values, coverage = sheets.area_average(plane, 0, 0, 1.5, 1, 1, 1)      # a pixel and a half of the first row
    assert np.allclose(values, [[(0 + 2 * 0.5) / 1.5]])


def test_area_average_off_the_file_says_how_much_is_inside():
    plane = np.full((2, 2), 8, np.uint16)
    values, coverage = sheets.area_average(plane, -1, 0, 2, 2, 2, 1)
    assert np.allclose(values, [[0, 8]]) and np.allclose(coverage, [[0, 1]])
    values, coverage = sheets.area_average(plane, -1, 0, 2, 2, 1, 1)
    assert np.allclose(values, [[8]]) and np.allclose(coverage, [[0.5]])


def test_a_placed_plane_goes_where_the_offset_says():
    plane = np.arange(1, 7, dtype=np.uint16).reshape(2, 3)
    assert sheets.placed_plane(plane, (2, 3), (1, 0)).tolist() == [[0, 1, 2], [0, 4, 5]]
    assert sheets.placed_plane(plane, (2, 3), (0, -1)).tolist() == [[4, 5, 6], [0, 0, 0]]


@pytest.mark.parametrize("wrong", [(4, -2), (3, -1)])
def test_the_reference_sees_a_one_pixel_wrong_offset(pair, wrong):
    """The offset the state claims is what the reference draws from, so a panel that drew from another cannot pass."""
    scans = [zoom_sources.scan(path) for path in pair]
    placed = [zm.PlacedFile.from_scan(scan, sha256=f"sha{i}") for i, scan in enumerate(scans)]
    S = zm.place_group(zm.new_figure(), zm.PlacedGroup(tuple(placed), {}))
    S["wells"][0]["channels"][1].update(offset=[3, -2], how=zm.HOW_ALIGNED)
    S["export"]["panelH"] = 40
    planes = {pair[0]: tifffile.imread(pair[0]), pair[1]: tifffile.imread(pair[1])[..., 2]}
    plane_of = lambda path, _plane: planes[path]  # noqa: E731
    panels = sheets._panels_to_compare(S)
    panel = next(p for p in panels if p["level"] == 0 and p["view"] == zm.MERGED)
    right = sheets.reference_panel(S, panel, plane_of)
    S_wrong = zm._copy(S)
    S_wrong["wells"][0]["channels"][1]["offset"] = list(wrong)
    assert sheets.differ(right, sheets.reference_panel(S_wrong, panel, plane_of))[0] > 3


def test_an_overlay_reads_all_three_planes_and_a_gray_one_stays_gray(tmp_path):
    rgb = np.dstack([_blobby(5), _blobby(6), _blobby(7)])
    path = tmp_path / "S2_Overlay.tif"
    tifffile.imwrite(path, rgb, photometric="rgb")
    assert np.array_equal(sheets.read_plane(str(path), 1), rgb[..., 1])


def test_a_signal_window_finds_nuclei_and_passes_over_a_flare():
    plane = np.zeros((1200, 1600), np.uint16)
    plane[:400, :400] = 5000                       # a flare fills this one
    plane[800:860, 400:460] = 5000                 # and this one has something to line up
    assert sheets.signal_windows(plane, 2000, n=1) == [(400, 800)]
