"""Tests for zoom_export — a figure as a file: what each format holds, and that it lands whole or not at all.

Every picture here is a real file in a folder with spaces and ``&`` in its name, since this repo's own path holds both
(Review Focus 5), and at its real size and time, so that ``load_project`` finds what a record names. What is expected
follows from the design's section 7.10, and is read back through ``audit``, which goes to the file and not to what wrote
it, or by decoding. ``test_zoom_project`` holds what Open makes of a record, and this holds that an export gives it one.
"""
import errno
import json
import os
import struct
import zlib
import re
import threading
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image
from qtpy.QtCore import qInstallMessageHandler
from qtpy.QtGui import QColor, QFontDatabase, QImage
from qtpy.QtWidgets import QApplication

from raman.app import zoom_export
from raman.app.zoom_engine import ZoomEngine
from raman.app.zoom_eval import audit, imgdiff
from raman.app.zoom_export import Cancelled, export_figure, export_panels, printed_size, suggest_name
from raman.app.zoom_figure_canvas import ZoomCanvas, canvas_status, paint_ops
from raman.core import provenance, qt_worker
from raman.core.qt_wait import wait_for
from raman.imaging import zoom_sources
from raman.session import zoom_caption as zcap
from raman.session import zoom_contrast as zc
from raman.session import zoom_geometry as zg
from raman.session import zoom_model as zm
from raman.session import zoom_render
from raman.session.zoom_model import MERGED, PlacedFile, PlacedGroup, Refused, export_refusal, new_figure, set_table
from raman.session.zoom_project import load_project, upgrade_v1
from raman.session.zoom_render import panel_rgb

FRAME = (180, 240)       # Rows by columns. Not square, so a swap of the two cannot pass.
PANEL_H = 120
GRAY_KEY = f"{zc.ROLE_GRAY}:uint16"
HOECHST_KEY = "hoechst:stain:uint16"
FORMATS = ("tiff", "png", "svg")
SUFFIX = {"tiff": ".tif", "png": ".png", "svg": ".svg"}
# A made-up pixel size, for a bar to be drawn. It is no claim about the instrument.
FIXTURE_UM_PER_PX = 0.5
HARD_NAME = "β-Actin & Live"
EVEN = np.ones(65536)
V1_EXAMPLE = Path(zm.__file__).parent / "testdata" / "zoom_v1_example.json"
DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}

snap = zoom_export.snapshot


@pytest.fixture(scope="module", autouse=True)
def _app():
    """Offscreen Qt has no fonts of its own, so Arial is added, or the text this paints would be nothing at all."""
    app = QApplication.instance() or QApplication([])
    fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    ids = [QFontDatabase.addApplicationFont(os.path.join(fonts, name)) for name in ("arial.ttf", "arialbd.ttf")]
    yield app
    for font_id in ids:
        QFontDatabase.removeApplicationFont(font_id)


@pytest.fixture(autouse=True)
def _no_stamps_per_record(monkeypatch):
    """git and the library versions take 0.1 s and 20 ms a call, and test_provenance holds what they return."""
    monkeypatch.setattr(provenance, "git_commit_stamp", lambda: "abc1234")
    monkeypatch.setattr(provenance, "versions", dict)


def _placed(path, sha, kind, plane, name, shape=FRAME):
    st = os.stat(path)
    return PlacedFile(path=str(path), size=st.st_size, mtime_ns=st.st_mtime_ns, sha256=sha, kind=kind, plane=plane,
                      shape=shape, dtype="uint16", hists=[EVEN] * (1 if kind == "gray" else 3), value_range=(0, 65535),
                      name=name)


def _ok():
    return {"ok": True, "offset": [3, 2], "inliers": 9, "tiles": 9, "precision_px": 0.5, "at_limit": False, "reason": ""}


def figure_in(folder, *, stain_name="Hoechst", dic=None, stem="P5_B1", frame=FRAME, compression=None,
              alignment=None):
    """A DIC and a stain in ``folder`` as one well, with all three rows showing and a bar to draw, so every op there is
    goes into a file. Dark enough by default that a white label and bar show on it. ``compression`` is the DIC's, in tiles,
    as the files on disk have it, and ``alignment`` what the aligner said of the pair."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(7)
    h, w = frame
    dic = (rng.random(frame) * 20000).astype(np.uint16) if dic is None else dic
    stain = np.zeros((h, w, 3), np.uint16)
    top, bottom, left, right = h * 2 // 9, h * 2 // 3, w // 4, w * 5 // 6
    stain[top:bottom, left:right, 2] = 20000 + rng.random((bottom - top, right - left)) * 40000
    dic_path, stain_path = folder / f"{stem}_DIC.tif", folder / f"{stem}_Hoechst.tif"
    tifffile.imwrite(dic_path, dic, compression=compression, tile=(64, 64) if compression else None)
    tifffile.imwrite(stain_path, stain, photometric="rgb")
    files = (_placed(dic_path, "dic", "gray", 0, "DIC", frame),
             _placed(stain_path, "stain", "stain", 2, stain_name, frame))
    S = zm.place_group(new_figure(), PlacedGroup(files, {("stain", "dic"): alignment or _ok()}))
    kinds = {kind: True for kind in zm.table_kinds(S)}
    S = zm.set_typed_scale(set_table(S, show=kinds), S["wells"][0]["id"], FIXTURE_UM_PER_PX)
    for key in S["shared"]:
        S["shared"][key].update(min=[0], max=[60000])
    S["export"]["panelH"] = PANEL_H
    return S


@pytest.fixture(scope="module")
def _figure_on_disk(tmp_path_factory):
    return figure_in(tmp_path_factory.mktemp("zoom export") / "a b & c")


@pytest.fixture
def figure(_figure_on_disk):
    return zm._copy(_figure_on_disk)


def rgb_of(path):
    return np.array(Image.open(path))


def exported(S, folder, fmt="png", name="f"):
    return export_figure(snap(S), folder / (name + SUFFIX[fmt]), fmt)


def fail_if_called(*_args, **_kw):
    raise AssertionError("An export went through the pyramid")


def at(p):
    return p["row"], p["column"]


def member_of(zip_path, name, folder):
    """A member of a zip as a file of its own, for what reads a file to read."""
    with zipfile.ZipFile(zip_path) as z:
        (folder / "member.png").write_bytes(z.read(name))
    return folder / "member.png"


def legend_in(png):
    """The Legend a PNG holds, which is what comes ahead of its record."""
    with Image.open(png) as picture:
        return picture.text["Description"].rpartition("\n")[0]


# --- the plan's tests ------------------------------------------------------------------------------------

def test_tiff_is_what_the_design_promises(figure, tmp_path):
    a = audit.check_file(export_figure(snap(figure), tmp_path / "f.tif", "tiff").path)
    assert a["samples"] == 3 and a["bits"] == 8 and a["compression"] == "LZW"
    assert a["dpi"] == 600 and a["icc"] == "sRGB" and a["description_ascii"]


def test_png_has_no_alpha_and_carries_the_record(figure, tmp_path):
    a = audit.check_file(export_figure(snap(figure), tmp_path / "f.png", "png").path)
    assert a["mode"] == "RGB" and a["record_id"]


def test_svg_has_physical_size_and_editable_classes(figure, tmp_path):
    svg = (export_figure(snap(figure), tmp_path / "f.svg", "svg").path).read_text()
    assert 'width="' in svg and "mm" in svg and 'class="scalebar"' in svg


def test_reopen_an_export_and_export_again_is_identical(figure, tmp_path):
    first = export_figure(snap(figure), tmp_path / "a.tif", "tiff").path
    S, notes = load_project(first)
    assert notes == [] and export_refusal(S) is None
    second = export_figure(snap(S), tmp_path / "b.tif", "tiff").path
    assert np.array_equal(tifffile.imread(first), tifffile.imread(second))


@pytest.fixture(scope="module")
def _figure_past_the_overview(tmp_path_factory):
    """A file too long for the overview to hold every pixel, in which case nothing else can tell the two apart."""
    return figure_in(tmp_path_factory.mktemp("past the overview"), frame=(1100, 2100))


@pytest.fixture
def figure_refined(_figure_past_the_overview):
    """A real canvas showing the figure at its export size, once a refine has read each panel from its file. The overlay
    is painted on the widget and never into this frame."""
    figure = _figure_past_the_overview
    assert zoom_sources.overview_factor(2100, 1100) > 1
    layout = zm.figure_layout(figure)
    canvas = ZoomCanvas()
    canvas.set_view(canvas_status(figure, zm.figure_status(figure), layout), layout, zg.figure_ops(figure, layout),
                    {(p["row"], p["column"]): panel_rgb(figure, p, zoom_sources.read_window) for p in layout.panels})
    yield figure, canvas
    canvas.close()


def panel_preview(figure_refined):
    _S, canvas = figure_refined
    assert canvas._bring_up_to_date()
    return rgb_of_image(canvas._frame)


def rgb_of_image(image):
    converted = image.convertToFormat(QImage.Format.Format_RGB888)
    pixels = np.frombuffer(converted.constBits(), np.uint8).reshape(converted.height(), converted.bytesPerLine())
    return pixels[:, :converted.width() * 3].reshape(converted.height(), converted.width(), 3).copy()


def panel_export(figure_refined, tmp_path):
    return rgb_of(export_figure(snap(figure_refined[0]), tmp_path / "f.png", "png").path)


def test_preview_after_refine_equals_export(figure_refined, tmp_path):
    assert imgdiff.compare(panel_preview(figure_refined), panel_export(figure_refined, tmp_path))["max"] == 0


def test_cancel_leaves_no_file_and_no_temp(figure, tmp_path):
    with pytest.raises(Cancelled):
        export_figure(snap(figure), tmp_path / "f.tif", "tiff", should_stop=lambda: True)
    assert list(tmp_path.iterdir()) == []


def test_export_never_uses_the_pyramid(figure, tmp_path, monkeypatch):
    monkeypatch.setattr(zoom_sources, "pyramid_window", fail_if_called)
    export_figure(snap(figure), tmp_path / "f.png", "png")


# --- what a file holds -----------------------------------------------------------------------------------

def test_tiff_and_png_hold_the_same_pixels_and_each_has_every_part_of_the_figure(figure, tmp_path):
    tiff, png = exported(figure, tmp_path, "tiff"), exported(figure, tmp_path, "png")
    pixels = tifffile.imread(tiff.path)
    assert np.array_equal(pixels, rgb_of(png.path))
    assert (pixels.shape[1], pixels.shape[0]) == tuple(zm.figure_layout(figure).figure) == tiff.size
    assert (tiff.record_id, tiff.legend, tiff.dpi) == (png.record_id, png.legend, 600)
    # White ink on the panels: label and bar. Yellow and red: the boxes.
    assert (pixels == (255, 255, 255)).all(axis=2).sum() > 50 and (pixels == (255, 0, 0)).all(axis=2).sum() > 50


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_hard_stain_name_and_a_hard_path_come_back_from_each_format(tmp_path_factory, tmp_path, fmt):
    """A TIFF description in 7-bit ASCII, or tifffile raises, and an SVG in ASCII, so it means the same in any encoding,
    with a stain's name kept exactly in the record (Review Focus 5). Reopening holds the record to its id."""
    S = figure_in(tmp_path_factory.mktemp("hard") / "a b & c", stain_name=HARD_NAME)
    folder = tmp_path / "out & about β"
    folder.mkdir()
    result = exported(S, folder, fmt)
    a = audit.check_file(result.path)
    assert a["record_id"] == result.record_id
    if fmt == "tiff":
        assert a["description_ascii"] and "beta-Actin" in a["description"].split("\n", 1)[0]
    if fmt == "svg":
        assert a["ascii"]
    back, notes = load_project(result.path)
    assert notes == [] and export_refusal(back) is None
    assert back["wells"][0]["channels"][1]["name"] == HARD_NAME


def test_the_svg_leads_with_its_record_and_its_panels_are_the_panels_from_disk(figure, tmp_path):
    result = exported(figure, tmp_path, "svg")
    a = audit.check_file(result.path)
    assert a["first_element"] == "metadata" and a["ascii"]
    # 3 rows of 4: 12 panels, each with a frame, a box on all but the last, a label a row and a bar a row.
    assert a["classes"] == {"frame": 12, "box": 9, "label": 3, "scalebar": 3, "scaletext": 3}
    assert a["images"] == 12 and a["fonts"] == ["Arial, Helvetica, sans-serif"]
    sizes = printed_size(figure)
    assert a["width_mm"] == pytest.approx(sizes["width_mm"], abs=0.001)
    assert a["height_mm"] == pytest.approx(sizes["height_mm"], abs=0.001)
    assert a["viewbox"] == [0, 0, *zm.figure_layout(figure).figure]
    embedded = audit.svg_panels(result.path)
    for p in zm.panels(figure):
        wanted = panel_rgb(figure, p, zoom_sources.read_window)
        assert np.array_equal(embedded[(p["row"], p["column"])], wanted), (p["row"], p["column"])


def _read_number(value):
    try:
        return float(value)
    except ValueError:
        return value


def _svg_drawn(path):
    """What an SVG draws, in the order it draws it, as ``(tag, attributes, words)``, read as a parser finds it in the file,
    so that a character reference has become its letter. A panel's base64 is left out: it is held to the panel above."""
    drawn = []
    with open(path, "rb") as f:
        for _, element in ET.iterparse(f):
            tag = element.tag.rpartition("}")[2]
            if tag in ("rect", "image", "text"):
                seen = {name: _read_number(value) for name, value in element.attrib.items() if not name.endswith("href")}
                drawn.append((tag, seen, element.text))
            element.clear()
    return drawn


def _svg_wanted(op):
    """What ``op`` must come out as, worked out here from the op. A stroke is centered on its path and the canvas draws
    inside its rectangle, so a line goes in by half its width, and solid when it would meet itself (contract section 9). A
    bar's outline goes out by half its own, which keeps it off the bar in a program that has no paint-order. A letter's is
    twice the width it shows, with the letter over the inner half, the shape the canvas's stamps make."""
    x, y, w, h, edge = op.get("x"), op.get("y"), op.get("w"), op.get("h"), op.get("outline")
    if op["k"] == "image":
        return "image", {"id": f"row{op['row'] + 1}_panel{op['panel'] + 1}", "x": x, "y": y, "width": w, "height": h,
                         "preserveAspectRatio": "none"}, None
    if op["k"] == "text":
        lined = {"stroke": edge["color"], "stroke-width": 2 * edge["t"], "stroke-linejoin": "round",
                 "paint-order": "stroke"} if edge else {}
        return "text", {"class": op["role"], "x": x, "y": y, "font-family": "Arial, Helvetica, sans-serif",
                        "font-size": op["size"], "font-weight": "bold" if op["bold"] else "normal",
                        "text-anchor": op["anchor"], "fill": op["color"], **lined}, op["text"]
    if op["k"] == "stroke" and 2 * op["t"] < min(w, h):
        t = op["t"]
        return "rect", {"class": op["role"], "x": x + t / 2, "y": y + t / 2, "width": w - t, "height": h - t,
                        "fill": "none", "stroke": op["color"], "stroke-width": t}, None
    if edge:
        t = edge["t"]
        return "rect", {"class": op["role"], "x": x - t / 2, "y": y - t / 2, "width": w + t, "height": h + t,
                        "fill": op["color"], "stroke": edge["color"], "stroke-width": t}, None
    return "rect", {"class": op["role"], "x": x, "y": y, "width": w, "height": h, "fill": op["color"]}, None


@pytest.mark.parametrize("box_t, outline", [(1.7, None), (20, False)], ids=["a box line and outlines",
                                                                            "a box too small for its line and none"])
def test_the_svg_draws_each_op_of_the_drawing_list_where_and_how_it_says(figure, tmp_path, box_t, outline):
    """Element by element against ``figure_ops``, in its order: the export audit's SVG against the raster, with no browser,
    since the raster paints the same list and what each does with an op is the rule in :func:`_svg_wanted`. Lines over 1 px,
    or a stroke-width of 1 would pass, at a dpi that is not the figure's, or a physical size fixed at 600 would."""
    figure["style"].update(frameT=2.5, boxT=box_t)
    figure["style"]["label"]["outline"] = figure["style"]["scale"]["outline"] = outline
    path = export_figure(snap(figure), tmp_path / "f.svg", "svg", dpi=300).path
    layout = zm.figure_layout(figure)
    w, h = layout.figure
    ops = zg.figure_ops(figure, layout)
    assert {op["k"] for op in ops} == {"image", "stroke", "fill", "text"}
    assert any(2 * op["t"] >= min(op["w"], op["h"]) for op in ops if op.get("role") == "box") == (box_t == 20)
    outlined = {op["role"] for op in ops if "outline" in op}
    assert outlined == ({"label", "scalebar", "scaletext"} if outline is None else set())
    background, *drawn = _svg_drawn(path)
    assert background == ("rect", {"id": "background", "x": 0, "y": 0, "width": w, "height": h,
                                   "fill": figure["style"]["bg"]}, None)
    assert len(drawn) == len(ops)
    for op, seen in zip(ops, drawn):
        assert seen == _svg_wanted(op), op
    a = audit.check_file(path)
    assert a["width_mm"] == pytest.approx(w / 300 * 25.4, abs=0.001)
    assert a["height_mm"] == pytest.approx(h / 300 * 25.4, abs=0.001)


def _figure_route(fmt):
    return lambda S, folder, **options: export_figure(snap(S), folder / ("f" + SUFFIX[fmt]), fmt, **options).path


def _one_panel_route(S, folder, **options):
    return export_panels(snap(S), folder / "p.png", panels=[(0, 1)], **options).path


def _zip_member_route(S, folder, **options):
    return member_of(export_panels(snap(S), folder / "all.zip", **options).path, "B1_DIC_row1_panel2.png", folder)


ROUTES = {**{fmt: _figure_route(fmt) for fmt in FORMATS}, "one panel": _one_panel_route, "zip member": _zip_member_route}


def _dpi_on(path, figure):
    """What the file says. An SVG says it in its physical size."""
    a = audit.check_file(path)
    return zm.figure_layout(figure).figure[0] / a["width_mm"] * 25.4 if path.suffix == ".svg" else a["dpi"]


def _pixels_in(path):
    if path.suffix == ".svg":
        return np.concatenate([panel.ravel() for _at, panel in sorted(audit.svg_panels(path).items())])
    return tifffile.imread(path) if path.suffix == ".tif" else rgb_of(path)


@pytest.mark.parametrize("route", ROUTES)
def test_the_dpi_asked_for_is_on_the_file_and_in_its_record_and_changes_no_pixel(figure, tmp_path, route):
    """Each route has its own code for it, and an upgraded version 1 project stays at 300."""
    (tmp_path / "600").mkdir()
    (tmp_path / "300").mkdir()
    at_600, at_300 = ROUTES[route](figure, tmp_path / "600"), ROUTES[route](figure, tmp_path / "300", dpi=300)
    assert _dpi_on(at_600, figure) == pytest.approx(600, abs=0.1) and _dpi_on(at_300, figure) == pytest.approx(300, abs=0.1)
    back, notes = load_project(at_300)
    assert notes == [] and back["export"]["dpi"] == 300
    assert np.array_equal(_pixels_in(at_600), _pixels_in(at_300))


def test_a_figure_keeps_its_own_dpi_when_none_is_asked_for(figure, tmp_path):
    figure["export"]["dpi"] = 300
    assert audit.check_file(exported(figure, tmp_path).path)["dpi"] == 300


@pytest.mark.parametrize("route", [*FORMATS, "merged panel"])
def test_the_legend_states_the_hidden_share_at_export_size(tmp_path_factory, tmp_path, route):
    """A DIC at the top of its range on its left half, under a stain at the top of its own: Screen shows white and hides
    the stain there, and with no row of its own nothing else shows it. The boxes go on the bright half and then the dark,
    so that the last panel hides nothing and the figure's number is still the largest. It is in the file too, each format
    and a panel by itself having their own code for it, and a panel's number is its own."""
    dic = np.zeros(FRAME, np.uint16)
    dic[:, :120] = 60000
    S = set_table(figure_in(tmp_path_factory.mktemp("bright"), dic=dic), show={HOECHST_KEY: False})
    S["wells"][0]["chain"][1:] = [{"x": 70, "y": 50, "w": 40, "h": 40}, {"x": 75, "y": 55, "w": 20, "h": 20},
                                  {"x": 150, "y": 60, "w": 20, "h": 20}]
    if route == "merged panel":
        drawn = [next(p for p in zm.panels(S) if p["view"] == MERGED and p["level"] == 1)]
        result = export_panels(snap(S), tmp_path / "p.png", panels=[at(drawn[0])])
    else:
        drawn, result = zm.panels(S), exported(S, tmp_path, route)
    assert result.hidden == zoom_render.hidden_shares(S, drawn, zoom_sources.read_window)
    assert result.hidden == {(S["wells"][0]["id"], HOECHST_KEY): pytest.approx(1)}
    assert "Up To 100% Of Hoechst Reads As White In A Merged Panel" in result.legend
    assert result.legend in Path(result.path).read_bytes().decode("latin-1")


def test_a_window_the_rows_share_is_read_once(figure, tmp_path, monkeypatch):
    """Merged reads the DIC and the stain under each box, and so do their own rows. The hidden share reads them too. A
    761 MB file is 6 to 15 s on USB, so none of that may read a file twice."""
    calls, real = Counter(), zoom_sources.read_window

    def counting(identity, plane, *window, **options):
        calls[(identity.path, plane, *window)] += 1
        return real(identity, plane, *window, **options)
    monkeypatch.setattr(zoom_sources, "read_window", counting)
    exported(figure, tmp_path)
    assert len(calls) == 2 * figure["nPanels"] and set(calls.values()) == {1}


@pytest.mark.parametrize("chosen, edge", [(None, 0), (False, 255)], ids=["a new stain figure", "outline chosen off"])
def test_a_white_label_and_bar_on_a_white_panel_are_there_by_their_outline_and_the_bar_stays_its_length(
        tmp_path_factory, tmp_path, chosen, edge):
    """Spec 7.6: a white label on bright DIC is 1.33:1. This is the file's own pixels, on the row that is all white."""
    S = figure_in(tmp_path_factory.mktemp("bright"), dic=np.full(FRAME, 60000, np.uint16))
    S["style"]["label"]["outline"] = S["style"]["scale"]["outline"] = chosen
    pixels = rgb_of(exported(S, tmp_path).path)
    first_row = [op for op in zg.figure_ops(S, zm.figure_layout(S)) if op.get("row") == 0]
    label = next(op for op in first_row if op.get("role") == "label")
    around = pixels[label["y"] - label["size"]:label["y"] + 2, label["x"] - 2:label["x"] + 2 * label["size"]]
    assert ((around < 128).all(axis=2).sum() > 0) == (chosen is None)
    x, y, w, h = (next(op for op in first_row if op.get("role") == "scalebar")[k] for k in "xywh")
    assert (pixels[y:y + h, x:x + w] == 255).all()
    assert (pixels[y - 1, x:x + w] == edge).all() and (pixels[y + h, x:x + w] == edge).all()
    assert (pixels[y:y + h, x - 1] == edge).all() and (pixels[y:y + h, x + w] == edge).all()


# --- refusing ------------------------------------------------------------------------------------------------

def _gone(S):
    S["wells"][0]["channels"][1]["file_problem"] = zm.FILE_MISSING
    return S


def _past_the_limit(S):
    S["export"]["panelH"] = 40000
    return S


@pytest.mark.parametrize("spoil", [_gone, _past_the_limit, lambda _S: new_figure()],
                         ids=["a file has gone", "past the limit", "nothing on it"])
def test_a_refusal_is_the_model_s_own_sentence_and_nothing_is_written(figure, tmp_path, spoil):
    S = spoil(figure)
    wanted = export_refusal(S)
    assert wanted
    with pytest.raises(Refused, match=re.escape(wanted)):
        export_figure(snap(S), tmp_path / "f.png", "png")
    assert list(tmp_path.iterdir()) == []


class _NoFrame:
    """``QImage`` as it is when memory has run out: a null image, with no word said (contract section 20)."""
    Format = QImage.Format

    def __new__(cls, *_args):
        return QImage()


def test_a_frame_qt_cannot_make_is_said_in_words_and_never_written_as_a_blank(figure, tmp_path, monkeypatch):
    monkeypatch.setattr(zoom_export, "QImage", _NoFrame)
    with pytest.raises(Refused, match="Not Enough Memory.*Lower The Panel Height"):
        exported(figure, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("export", [exported, lambda S, folder: export_panels(snap(S), folder / "all.zip")],
                         ids=["the figure", "the panels"])
def test_a_read_that_runs_out_of_memory_says_so_and_does_not_blame_the_file(figure, tmp_path, monkeypatch, export):
    def no_memory(*_window, **_options):
        raise MemoryError
    monkeypatch.setattr(zoom_sources, "read_window", no_memory)
    with pytest.raises(Refused, match="Not Enough Memory.*Lower The Panel Height"):
        export(figure, tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("route", ["the figure", "a panel"])
def test_an_export_never_replaces_a_file_the_figure_is_made_from(tmp_path, route):
    """Raw files sit in the folder a TIFF is likely to go to, and one wrong click and the Save dialog's confirmation would
    put an 8-bit figure in place of one. To Windows a name spelled in other capitals is the same file."""
    S = figure_in(tmp_path)
    file = S["wells"][0]["channels"][0]["file"]
    if route == "a panel":          # A panel goes only to a PNG, and a PNG can be a source.
        file["path"] = str(tmp_path / "P5_B1_DIC.png")
        Path(file["path"]).write_bytes(b"the raw picture")
    source = Path(file["path"])
    before = source.read_bytes(), sorted(os.listdir(tmp_path))
    spelled = Path(str(source).upper()) if os.name == "nt" else source
    with pytest.raises(Refused, match=re.escape(spelled.name) + " Is A Source Of This Figure, So It Was Not Replaced"):
        if route == "a panel":
            export_panels(snap(S), spelled, panels=[(0, 1)])
        else:
            export_figure(snap(S), spelled, "tiff")
    assert (source.read_bytes(), sorted(os.listdir(tmp_path))) == before


def test_a_suffix_that_is_not_its_format_is_a_bug_in_the_caller(figure, tmp_path):
    """Open goes by the suffix, so a TIFF named .png would read as damaged two years on."""
    with pytest.raises(ValueError, match="f.png"):
        export_figure(snap(figure), tmp_path / "f.png", "tiff")


@pytest.mark.parametrize("failure", [lambda _path: OSError(5, "gone"), zoom_sources.FileChanged,
                                     lambda _path: tifffile.TiffFileError("cut short")],
                         ids=["gone", "changed", "cut short"])
def test_a_file_that_cannot_be_read_names_itself_and_nothing_lands(figure, tmp_path, monkeypatch, failure):
    def failing(identity, *_window, **_options):
        raise failure(identity.path)
    monkeypatch.setattr(zoom_sources, "read_window", failing)
    with pytest.raises(Refused, match="P5_B1_DIC.tif Is Not Available, So Nothing Was Exported"):
        exported(figure, tmp_path)
    assert list(tmp_path.iterdir()) == []


def _damage_keeping_identity(path):
    """Bad bytes through the middle of a file, with its size and time as they were, as a failing disk or a bad copy leaves
    it. So the reader finds the file it was told of, and it is the codec that finds the rest."""
    st = os.stat(path)
    data = bytearray(path.read_bytes())
    third = len(data) // 3
    data[third:2 * third] = b"\xff" * third
    path.write_bytes(data)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


@pytest.mark.parametrize("compression", ["lzw", "zlib"], ids=["LZW", "Deflate"])
def test_a_damaged_compressed_file_names_itself_and_nothing_lands(tmp_path_factory, tmp_path, compression):
    """The spec lists both among the layouts on disk, and a codec's error is its own: neither is an OSError or a ValueError.
    Any failed read means Not Available, as in the engine, and the sentence is what reaches Herb."""
    S = figure_in(tmp_path_factory.mktemp("damaged"), compression=compression)
    _damage_keeping_identity(Path(S["wells"][0]["channels"][0]["file"]["path"]))
    with pytest.raises(Refused, match="P5_B1_DIC.tif Is Not Available, So Nothing Was Exported"):
        exported(S, tmp_path)
    assert list(tmp_path.iterdir()) == []


# --- all of it or none ---------------------------------------------------------------------------------------

def _stop_at_check(n):
    """A ``should_stop`` that says yes on its ``n``-th asking, counting from 0."""
    asked = iter(range(10 ** 6))
    return lambda: next(asked) == n


def _checks_in_a_whole_run(S, folder, fmt):
    asked = []

    def stop():
        asked.append(1)
        return False
    export_figure(snap(S), folder / ("count" + SUFFIX[fmt]), fmt, should_stop=stop)
    (folder / ("count" + SUFFIX[fmt])).unlink()
    return len(asked)


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_cancel_at_any_check_leaves_what_was_there_whole_and_no_temp(figure, tmp_path, fmt):
    """Cancel promises that no file arrives, so it is asked again after encoding, which is the last check. The panel
    count is 12, so a stop at the first, a middle and the last check speak for the rest."""
    target = tmp_path / ("f" + SUFFIX[fmt])
    target.write_bytes(b"the old picture")
    checks = _checks_in_a_whole_run(figure, tmp_path, fmt)
    assert checks > 12
    for n in (0, checks // 2, checks - 1):
        with pytest.raises(Cancelled):
            export_figure(snap(figure), target, fmt, should_stop=_stop_at_check(n))
        assert [p.name for p in tmp_path.iterdir()] == [target.name] and target.read_bytes() == b"the old picture"


def test_cancel_is_asked_again_once_the_file_is_written(figure, tmp_path):
    """Encoding can take a while, and Cancel promises that no file arrives (contract section 20). So the last asking
    finds the whole temp file there and the target not yet."""
    target, last = tmp_path / "f.tif", []

    def stop():
        last[:] = [(p.name, p.stat().st_size) for p in tmp_path.iterdir()]
        return False
    export_figure(snap(figure), target, "tiff", should_stop=stop)
    assert len(last) == 1 and last[0][0].endswith(".tmp") and last[0][1] == target.stat().st_size


@pytest.mark.skipif(os.name != "nt", reason="Only Windows refuses a replace over an open file")
def test_a_target_held_open_is_refused_after_its_budget_and_the_old_file_stays_whole(figure, tmp_path, monkeypatch):
    monkeypatch.setattr(zoom_export, "_REPLACE_BUDGET_S", 0.05)
    target = tmp_path / "f.png"
    target.write_bytes(b"the old picture")
    with open(target, "rb"):        # Holds it as another program would: every Python reader refuses a delete.
        with pytest.raises(Refused, match=r"f\.png Could Not Be Replaced.*Another Program.*As It Was"):
            export_figure(snap(figure), target, "png")
    assert [p.name for p in tmp_path.iterdir()] == ["f.png"] and target.read_bytes() == b"the old picture"
    export_figure(snap(figure), target, "png")      # And once it is let go, it works.
    assert audit.check_file(target)["mode"] == "RGB"


@pytest.mark.parametrize("fmt", FORMATS)
def test_a_disk_that_fills_says_so_and_leaves_nothing(figure, tmp_path, monkeypatch, fmt):
    def no_space(_fd):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(os, "fsync", no_space)
    with pytest.raises(Refused, match="Could Not Be Written.*No space left"):
        exported(figure, tmp_path, fmt)
    assert list(tmp_path.iterdir()) == []


# --- off the GUI thread and from a snapshot ------------------------------------------------------------------

@pytest.fixture
def threads():
    """The real worker, with the real queued delivery. conftest has everything inline otherwise."""
    previous = qt_worker.set_synchronous(False)
    try:
        yield
    finally:
        qt_worker.set_synchronous(previous)


def _text_on_the_gui_thread():
    """A preview's text, painted while the worker paints its own: a font cache that is not per thread would show here."""
    image = QImage(200, 60, QImage.Format.Format_RGB32)
    image.fill(QColor("#000000"))
    paint_ops(image, [{"k": "text", "text": "A2 µm", "size": 30, "bold": True, "color": "#ffffff", "anchor": "start",
                       "x": 4, "y": 40, "outline": {"color": "#000000", "t": 2}}], {})


def test_a_worker_thread_paints_what_the_gui_thread_paints(figure, tmp_path, threads):
    """``paint_ops`` paints text on a QImage, and an export does that on ``_ZOOM_EXPORT``. Same bytes, no warning from
    Qt, and with the text really there."""
    here = exported(figure, tmp_path, name="gui")
    handed = snap(figure)
    ended, ran_on, qt_said = [], [], []

    def work(should_stop, report):
        ran_on.append(threading.current_thread())
        return export_figure(handed, tmp_path / "worker.png", "png", should_stop=should_stop, on_progress=report)
    engine = ZoomEngine(None, None, lambda *_a: None, lambda _status: None)
    previous = qInstallMessageHandler(lambda _kind, _where, message: qt_said.append(message))
    try:
        assert engine.export(work, on_done=ended.append, on_error=ended.append)

        def done():
            _text_on_the_gui_thread()
            return ended
        assert wait_for(done, timeout_s=30)
    finally:
        qInstallMessageHandler(previous)
    assert not isinstance(ended[0], Exception), ended[0]
    assert ran_on[0] is not threading.main_thread()
    assert imgdiff.compare(here.path, ended[0].path)["max"] == 0
    assert [m for m in qt_said if "thread" in m.lower() or "not safe" in m.lower()] == []
    assert (rgb_of(ended[0].path) == (255, 255, 255)).all(axis=2).sum() > 50


def test_progress_runs_from_the_first_panel_to_the_whole_and_says_what_it_is_doing(figure, tmp_path):
    said = []
    export_figure(snap(figure), tmp_path / "f.png", "png", on_progress=said.append)
    fractions = [p.fraction for p in said]
    assert fractions == sorted(fractions) and fractions[0] == 0 and fractions[-1] < 1
    assert "Exporting B1 DIC Panel 1 From Raw Pixels (1 Of 12)" in [p.words for p in said]


def test_an_edit_while_it_runs_does_not_change_what_lands(figure, tmp_path, monkeypatch):
    """The panel's state and even the dict handed over are both edited while the worker is part way through a read, and
    the file is still the figure as it was when asked for. Layout, crops, contrast and labels belong together."""
    wanted = exported(figure, tmp_path, name="wanted")
    live = zm._copy(figure)
    handed = snap(live)
    reached, go = threading.Event(), threading.Event()
    real = zoom_sources.read_window

    def held(*window, **options):
        reached.set()
        assert go.wait(20)
        return real(*window, **options)
    monkeypatch.setattr(zoom_sources, "read_window", held)
    results = []
    thread = threading.Thread(target=lambda: results.append(export_figure(handed, tmp_path / "got.png", "png")))
    thread.start()
    assert reached.wait(20)
    for S in (live, handed):
        S["shared"][GRAY_KEY]["max"] = [1000]
        S["wells"][0]["chain"][1]["x"] += 5
        S["wells"][0]["label"] = "Edited"
        S["style"]["bg"] = "#ff0000"
    go.set()
    thread.join(20)
    assert imgdiff.compare(wanted.path, results[0].path)["max"] == 0
    back, notes = load_project(results[0].path)
    assert notes == [] and back["wells"][0]["label"] == "B1"


# --- one panel, or the zip -------------------------------------------------------------------------------

def test_one_panel_is_its_own_pixels_with_no_annotations_and_a_record_of_its_own(figure, tmp_path):
    p = zm.panels(figure)[1]
    result = export_panels(snap(figure), tmp_path / "p.png", panels=[(p["row"], p["column"])])
    assert imgdiff.compare(result.path, panel_rgb(figure, p, zoom_sources.read_window))["max"] == 0
    a = audit.check_file(result.path)
    assert a["dpi"] == 600 and a["mode"] == "RGB" and a["icc"] == "sRGB"
    back, notes = load_project(result.path)
    assert notes == [] and a["record_id"] == zcap._record_id(figure, [p])
    assert back["wells"][0]["chain"] == figure["wells"][0]["chain"]


def test_the_zip_holds_every_filled_panel_stored_each_with_its_own_record(figure, tmp_path):
    result = export_panels(snap(figure), tmp_path / "all.zip")
    with zipfile.ZipFile(result.path) as z:
        infos = z.infolist()
        assert len(infos) == 12 and {info.compress_type for info in infos} == {zipfile.ZIP_STORED}
        (tmp_path / "one.png").write_bytes(z.read("B1_DIC_row1_panel2.png"))
    p = zm.panels(figure)[1]
    assert imgdiff.compare(tmp_path / "one.png", panel_rgb(figure, p, zoom_sources.read_window))["max"] == 0
    assert load_project(tmp_path / "one.png")[1] == []


def test_a_panel_of_a_well_with_all_its_files_exports_while_another_well_has_lost_its_own(tmp_path_factory, tmp_path):
    S = figure_in(tmp_path_factory.mktemp("two wells"))
    other = figure_in(tmp_path_factory.mktemp("second"), stem="P5_B2")
    second = zm.place_group(S, PlacedGroup(tuple(_placed(c["file"]["path"], c["file"]["sha256"] + "2",
                                                         "gray" if c["role"] == zc.ROLE_GRAY else "stain",
                                                         c["file"]["plane"], c["name"])
                                                 for c in other["wells"][0]["channels"]),
                                           {("stain2", "dic2"): _ok()}))
    second["wells"][1]["channels"][1]["file_problem"] = zm.FILE_MISSING
    assert export_refusal(second)
    p = next(p for p in zm.panels(second) if p["well"] == second["wells"][0]["id"] and not p["blank"])
    result = export_panels(snap(second), tmp_path / "p.png", panels=[(p["row"], p["column"])])
    assert audit.check_file(result.path)["record_id"] == result.record_id


@pytest.mark.parametrize("as_zip", [False, True], ids=["one panel", "a zip member"])
def test_a_bare_panel_claims_no_bar_and_states_no_scale_though_its_place_in_the_figure_has_one(figure, tmp_path, as_zip):
    """It is the panel with no annotations (contract section 20), so its record and its legend must say so. A number no bar
    uses says nothing. Its id stays the panel's, so that reopening holds."""
    p = next(p for p in zm.panels(figure) if p["show_bar"])
    assert zcap.record(figure, [p])["bars"] and "Scale" in zcap.legend(figure, [p])
    if as_zip:
        result = export_panels(snap(figure), tmp_path / "all.zip")
        path = member_of(result.path, f"B1_DIC_row1_panel{p['column'] + 1}.png", tmp_path)
    else:
        result = export_panels(snap(figure), tmp_path / "p.png", panels=[at(p)])
        path = result.path
        assert result.legend == legend_in(path)
    assert imgdiff.compare(path, panel_rgb(figure, p, zoom_sources.read_window))["max"] == 0
    held = zcap.read_record(path)
    assert held["bars"] == [] and held["id"] == zcap._record_id(figure, [p])
    assert "Scale" not in legend_in(path) and "Scale" not in result.legend
    assert load_project(path)[1] == []


def _placed_not_aligned(folder):
    return figure_in(folder, alignment={**_ok(), "ok": False, "offset": [41, -3]})


def _placed_then_gone(folder):
    return _gone(figure_in(folder))


@pytest.mark.parametrize("placed, view_alone", [(_placed_not_aligned, HOECHST_KEY), (_placed_then_gone, zc.ROLE_GRAY)],
                         ids=["could not align", "a file has gone"])
def test_a_panel_or_a_zip_that_draws_what_cannot_stand_is_refused_and_a_row_that_can_stand_exports(
        tmp_path_factory, tmp_path, placed, view_alone):
    """Spec decision 13: a Merged panel of a stain not aligned must not land as a file, and neither may a panel whose file
    has gone. A stain alone has nothing to be misaligned against, and a row with its file has its pixels."""
    S = placed(tmp_path_factory.mktemp("spoiled"))
    panels = zm.panels(S)
    merged = next(p for p in panels if p["view"] == MERGED)
    for target, chosen, asked in ((tmp_path / "merged.png", [merged], [at(merged)]), (tmp_path / "all.zip", panels, None)):
        wanted = export_refusal(S, [(p["well"], p["view"]) for p in chosen])
        assert wanted.startswith("Not Ready: B1 ")
        with pytest.raises(Refused, match=re.escape(wanted)):
            export_panels(snap(S), target, panels=asked)
        assert list(tmp_path.iterdir()) == []
    alone = next(p for p in panels if p["view"] == view_alone)
    result = export_panels(snap(S), tmp_path / "alone.png", panels=[at(alone)])
    assert imgdiff.compare(result.path, panel_rgb(S, alone, zoom_sources.read_window))["max"] == 0


@pytest.mark.parametrize("name, panels", [("two.png", [(0, 0), (0, 1)]), ("one.tif", [(0, 0)])],
                         ids=["two panels in a PNG", "not a PNG or a zip"])
def test_what_one_file_cannot_hold_is_a_bug_in_the_caller(figure, tmp_path, name, panels):
    with pytest.raises(ValueError):
        export_panels(snap(figure), tmp_path / name, panels=panels)


# --- names and sizes -----------------------------------------------------------------------------------------

def _labelled(figure, label):
    figure["wells"][0]["label"] = label
    return figure


@pytest.mark.parametrize("label", ["A2", "B1/2", 'a:b*c?"<>|', "CON", "nul", "COM1", "LPT9", "CON.tif", HARD_NAME, "  ",
                                   "...", "trailing.", "trailing ", "x" * 400, "a\\b", "tab\there", "☃", ""],
                         ids=lambda label: label[:12].encode("ascii", "backslashreplace").decode())
@pytest.mark.parametrize("fmt, panel", [("tiff", None), ("svg", None), ("zip", None), ("png", (0, 0))])
def test_a_suggested_name_is_legal_on_windows_whatever_the_label(figure, tmp_path, label, fmt, panel):
    name = suggest_name(_labelled(figure, label), fmt, tmp_path, panel=panel)
    assert re.fullmatch(r"[A-Za-z0-9_.-]+", name) and len(name) <= 255 and not name.endswith((".", " "))
    assert name.split(".")[0].upper() not in DEVICE_NAMES
    (tmp_path / name).write_bytes(b"made")
    assert os.listdir(tmp_path) == [name]


def test_a_stain_with_a_hard_name_stays_readable(figure):
    figure["wells"][0]["row_labels"][HOECHST_KEY] = HARD_NAME
    row = next(p["row"] for p in zm.panels(figure) if p["view"] == HOECHST_KEY)
    assert suggest_name(figure, "png", panel=(row, 2)) == "B1_beta-Actin_Live_panel3.png"


def test_a_name_carries_the_well_ids_and_says_whole_or_box_in_channels(figure):
    assert suggest_name(figure, "tiff") == "ZoomFigure_B1.tif"
    assert suggest_name(figure, "zip") == "ZoomFigure_B1_panels.zip"
    channels = {**figure, "layout": zm.LAYOUT_CHANNELS, "zoom_level": 0}
    assert suggest_name(channels, "png") == "ZoomFigure_B1_whole.png"
    assert suggest_name({**channels, "zoom_level": 2}, "svg") == "ZoomFigure_B1_box2.svg"


def test_the_counter_never_lands_on_a_file_that_is_there(figure, tmp_path):
    made = []
    for _ in range(3):
        name = suggest_name(figure, "png", tmp_path)
        assert not (tmp_path / name).exists()
        (tmp_path / name).write_bytes(b"made")
        made.append(name)
    assert made == ["ZoomFigure_B1.png", "ZoomFigure_B1_2.png", "ZoomFigure_B1_3.png"]
    (tmp_path / made[1]).unlink()
    assert suggest_name(figure, "png", tmp_path) == made[1]
    # A label that is itself what the counter would make: its own first name is taken, and it counts on.
    assert suggest_name(_labelled(figure, "B1_3"), "png", tmp_path) == "ZoomFigure_B1_3_2.png"


def test_a_name_differing_only_in_case_is_the_same_file_to_the_counter(figure, tmp_path):
    (tmp_path / "ZOOMFIGURE_B1.PNG").write_bytes(b"made")
    assert suggest_name(figure, "png", tmp_path) == ("ZoomFigure_B1_2.png" if os.name == "nt" else "ZoomFigure_B1.png")


def test_the_printed_size_is_the_readout_of_the_spec():
    """Spec 7.10's own words, on the figure they were measured on: three rows at 1200 px, at 600 dpi."""
    S, _notes = upgrade_v1(json.loads(V1_EXAMPLE.read_text(encoding="utf-8")))
    S["export"]["dpi"] = 600
    size = printed_size(S)
    assert (size["width_px"], size["height_px"], size["dpi"]) == (4880, 3640, 600)
    assert size["words"] == "Printed 207 x 154 mm, Label 10 pt, Bar Text 13 pt"
    assert size["width_mm"] == pytest.approx(4880 / 600 * 25.4)
    assert printed_size(S, dpi=300)["words"] == "Printed 413 x 308 mm, Label 20 pt, Bar Text 26 pt"


# --- the audit ------------------------------------------------------------------------------------------------

def _png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def test_the_audit_answers_on_a_png_pillow_refuses_as_a_bomb(figure, tmp_path):
    """The figure limit is 2 ** 28 px, and Pillow gives up at about 179 Mpx. Its header is all this has to read: a file
    that big is built here with no pixels behind it, since a real one takes a minute and 2 GB."""
    rec = zcap.record(figure)
    text = b"Description\0\0\0\0\0" + f"A Legend.\n{zcap._record_json(rec)}".encode("utf-8")
    fake = (b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", 20000, 13000, 8, 2, 0, 0, 0))
            + _png_chunk(b"sRGB", b"\0") + _png_chunk(b"pHYs", struct.pack(">IIB", 23622, 23622, 1))
            + _png_chunk(b"iTXt", text) + _png_chunk(b"IDAT", b"") + _png_chunk(b"IEND", b""))
    path = tmp_path / "huge.png"
    path.write_bytes(fake)
    with pytest.raises(Image.DecompressionBombError):
        Image.open(path)
    a = audit.check_file(path)
    assert (a["width"], a["height"], a["mode"], a["dpi"], a["icc"]) == (20000, 13000, "RGB", 600, "sRGB")
    assert a["record_id"] == rec["id"]


def test_the_audit_says_what_it_finds_on_a_file_that_is_not_as_promised(tmp_path):
    """A check that only ever reads good files is no check."""
    rgba = tmp_path / "rgba.png"
    Image.fromarray(np.zeros((4, 6, 4), np.uint8)).save(rgba)
    a = audit.check_file(rgba)
    assert a["mode"] == "RGBA" and a["record_id"] is None and a["icc"] is None and a["dpi"] is None
    deflate = tmp_path / "deflate.tif"
    tifffile.imwrite(deflate, np.zeros((4, 6, 4), np.uint8), photometric="rgb", compression="zlib",
                     extrasamples=["unassalpha"])
    a = audit.check_file(deflate)
    assert a["samples"] == 4 and a["compression"] == "ADOBE_DEFLATE" and a["icc"] is None and a["record_id"] is None
