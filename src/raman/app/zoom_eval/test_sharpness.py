"""The sharpness check, on small noise files through the real panel: what it says of a settled figure, and that it says otherwise of a panel
still waiting, of pixels drawn soft, and of a buffer that is not in device pixels. Real files at scale 1 and 1.5 are ``checks.sharpness_check``."""
import numpy as np
import pytest
import tifffile
from qtpy.QtWidgets import QApplication

from raman.app.test_zoom_figure_panel import _a_folder_of_its_own, _app, _no_hidden_stain_unless_asked, add, fake_align, folder, make_panel  # noqa: F401
from raman.app.zoom_eval import sharpness, sheets
from raman.imaging import zoom_sources

_H, _W = 720, 960


@pytest.fixture
def big_noise(monkeypatch, folder):
    """A factor of 23 with the overview's target at 42, so the pyramid is plainly not the file."""
    monkeypatch.setattr(zoom_sources, "_OVERVIEW_TARGET", 42)
    gray, stain = folder / "P5_B1_DIC.tif", folder / "P5_B1_Hoechst.tif"
    tifffile.imwrite(gray, np.random.default_rng(1).integers(1000, 9000, (_H, _W), dtype=np.uint16))
    rgb = np.zeros((_H, _W, 3), np.uint16)
    rgb[..., 2] = np.random.default_rng(2).integers(1000, 60000, (_H, _W))
    tifffile.imwrite(stain, rgb, photometric="rgb")
    return str(gray), str(stain)


@pytest.fixture
def figure(make_panel, fake_align, big_noise):
    return add(make_panel(), *big_noise)


def reference_of(panel):
    planes = {}

    def plane_of(path, plane):
        if (path, plane) not in planes:
            planes[path, plane] = sheets.read_plane(path, plane)
        return planes[path, plane]
    return lambda p: sheets.reference_panel(panel.state(), p, plane_of)


def test_a_settled_figure_shows_what_the_reference_holds_at_one_device_pixel_to_one(figure):
    found = sharpness.check(figure, reference_of(figure))
    assert found["ok"], found["problems"]
    assert found["dpr"] == 1.0 and found["compared"] >= 1
    compared = [row for row in found["rows"] if row["ratio"] is not None]
    assert all(abs(row["ratio"] - 1) < 0.05 for row in compared), compared
    assert all(row["quality"] in ("exact", "overview") and row["on_buffer"] > 0.5 for row in found["rows"])


def test_a_panel_still_waiting_for_its_pixels_fails(figure, monkeypatch):
    real = figure.panel_quality
    monkeypatch.setattr(figure, "panel_quality", lambda: [{**row, "quality": "waiting"} for row in real()])
    found = sharpness.check(figure, reference_of(figure))
    assert not found["ok"] and any("Waiting" in problem for problem in found["problems"])


def test_pixels_drawn_soft_fail_on_their_energy_though_the_panel_says_exact(figure):
    """What a quality word cannot say: the pyramid's cells under a panel that reads exact."""
    pixels = figure.pixels
    pixels._read_exact = pixels._read_pyramid
    pixels._drawn.clear()
    figure.canvas._stale = True
    found = sharpness.check(figure, reference_of(figure))
    assert not found["ok"] and any("Energy" in problem for problem in found["problems"]), found
    assert min(row["ratio"] for row in found["rows"] if row["ratio"] is not None) < 0.5


def _with_ratio(figure, word, ratio, monkeypatch):
    """Every panel with this word, and an energy that puts it at this ratio of the reference's, which is asked second."""
    real = figure.panel_quality
    monkeypatch.setattr(figure, "panel_quality", lambda: [{**row, "quality": word} for row in real()])
    calls = []
    monkeypatch.setattr(sharpness, "energy", lambda _rgb, _mask: calls.append(1) or (ratio if len(calls) % 2 else 1.0))
    return sharpness.check(figure, reference_of(figure))


@pytest.mark.parametrize("word, ratio, ok", [("overview", 0.4, True), ("overview", 0.1, False), ("exact", 0.4, False), ("exact", 1.0, True)])
def test_an_overview_is_softer_by_what_it_is_and_an_exact_panel_is_not(figure, monkeypatch, word, ratio, ok):
    assert _with_ratio(figure, word, ratio, monkeypatch)["ok"] is ok


def test_a_panels_buffer_in_css_pixels_fails(figure):
    p = figure._layout.panels[0]
    held, as_uint32 = figure.pixels._held[p["well"], p["view"], p["level"]]
    figure.pixels._held[p["well"], p["view"], p["level"]] = (held[::2, ::2], as_uint32[::2, ::2])
    found = sharpness.check(figure, reference_of(figure))
    assert not found["ok"] and any("Device Pixels" in problem for problem in found["problems"])


@pytest.mark.parametrize("sizes, says", [
    ({"canvas": (800, 600), "dpr": 1.5, "grab": (1200, 900), "frame": (900, 300), "figure": (900, 300)}, None),
    ({"canvas": (800, 600), "dpr": 1.5, "grab": (800, 600), "frame": (900, 300), "figure": (900, 300)}, "Grab"),
    ({"canvas": (800, 600), "dpr": 1.5, "grab": (1200, 900), "frame": (600, 200), "figure": (900, 300)}, "Frame"),
])
def test_the_grab_and_the_frame_are_held_to_device_pixels(sizes, says):
    found = sharpness.device_problems(**sizes)
    assert (not found) if says is None else any(says in problem for problem in found)


def test_it_leaves_its_crops_and_numbers_where_it_is_told(figure, tmp_path):
    sharpness.check(figure, reference_of(figure), out_dir=tmp_path / "out")
    assert (tmp_path / "out" / "zoom_crops.png").stat().st_size > 0 and (tmp_path / "out" / "sharpness.json").stat().st_size > 0
    QApplication.processEvents()


def test_energy_falls_when_a_picture_is_softened():
    noise = np.random.default_rng(4).integers(0, 255, (64, 64, 3), np.uint8)
    soft = (noise[:-1, :-1].astype(int) + noise[1:, 1:]) // 2
    mask = np.ones((63, 63), bool)
    assert sharpness.energy(soft.astype(np.uint8), mask) < 0.7 * sharpness.energy(noise[:-1, :-1], mask)
