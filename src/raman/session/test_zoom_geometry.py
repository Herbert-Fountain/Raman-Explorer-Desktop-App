"""Tests for zoom_geometry: the port of ZoomFigure's box, layout and drawing-list arithmetic.

The expected values are not ours. ``testdata/zoom_goldens.json.gz`` is what the real tool's own functions
returned under Node (``tools/zoomfigure_html/gen_goldens.js``), so these tests need neither Node nor the HTML
and no expected value here was blessed from this port's output. The point of them is that a Zoom Levels gray
figure stays byte-identical to the tool's after ``figure_ops`` went from rows to per-panel records.
"""
import ast
import copy
import dataclasses
import gzip
import json
from itertools import groupby
from pathlib import Path

import numpy as np
import pytest

from raman.session import zoom_geometry as zg

GOLDENS = Path(__file__).parent / "testdata" / "zoom_goldens.json.gz"
GOLDEN_FUNCTIONS = ["js_round", "clamp", "fit_size", "center_in_parent", "panel1_crop", "seed_child", "seed_chain",
                    "refit_descendants", "parent_bounds", "move_chain", "box_from_anchor", "resize_chain", "draw_chain",
                    "change_aspect", "pct_px", "compute_layout", "figure_ops", "nice_bar_length", "format_length",
                    "hit_test", "to_native"]

_STYLE = {"frameColors": ["#000000", "#ff0000", "#ffff00", "#ffff00", "#ffff00", "#ffff00"], "frameT": 0.8, "boxT": 0.7,
          "gap": 0.7, "margin": 1, "bg": "#ffffff", "rowAlign": "right",
          "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True},
          "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4, "textSize": 9,
                    "margin": 5, "gap": 3}}
# The contract's worked example, sections 8 and 9. Its pixel size is that example's, not a claim about the instrument.
A2_CHAIN = [{"x": 0, "y": 0, "w": 11576, "h": 11275}, {"x": 3909, "y": 3759, "w": 3758, "h": 3758},
            {"x": 5162, "y": 5012, "w": 1253, "h": 1253}, {"x": 5580, "y": 5430, "w": 418, "h": 418}]
A2_STATE = {"nPanels": 4, "zoomAspect": 1, "style": _STYLE, "pixelLinked": True, "pixelSize": 0.5895,
            "rows": [{"id": 1, "label": "A2", "width": 11576, "height": 11275, "chain": A2_CHAIN, "pixelSize": None}]}


def _read_goldens():
    with gzip.open(GOLDENS, "rt", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def goldens():
    return _read_goldens()


def _tool_layout(layout):
    """A Layout in the shape ``computeLayout`` returns, rebuilt from the per-panel records alone."""
    rows = []
    for _row, group in groupby(layout.panels, key=lambda p: p["row"]):
        group = list(group)
        last = group[-1]["img"]
        rows.append({"y": group[0]["img"]["y"], "panels": [{**p["img"], "crop": p["box"]} for p in group],
                     "width": last["x"] + last["w"] + layout.margin})
    return {"W": layout.figure[0], "H": layout.figure[1], "panelH": layout.panel_h, "gap": layout.gap,
            "margin": layout.margin, "rows": rows, "frame": layout.frame, "box": layout.box}


def call(fn, args):
    if fn == "compute_layout":
        return _tool_layout(zg.compute_layout(*args))
    if fn == "figure_ops":
        state, panel_h = args
        return zg.figure_ops(state, zg.compute_layout(state, panel_h))
    if fn == "hit_test":
        state, panel_h, x, y, dpr = args
        return dataclasses.asdict(zg.hit_test(zg.compute_layout(state, panel_h), state, x, y, dpr))
    if fn == "to_native":
        return dict(zip("xy", zg.to_native(*args)))
    return getattr(zg, fn)(*args)


@pytest.mark.parametrize("fn", GOLDEN_FUNCTIONS)
def test_matches_real_zoomcore(fn, goldens):
    for case in goldens[fn]:
        assert call(fn, case["in"]) == case["out"], case


def test_layout_golden_at_1200():
    L = zg.compute_layout(A2_STATE, 1200)
    assert (L.gap, L.margin, L.frame, L.box) == (8, 12, 10, 8)
    assert L.widths == [1232, 1200, 1200, 1200] and L.figure == (4880, 1224)


def test_js_round_is_half_up():
    assert [zg.js_round(x) for x in (0.5, 1.5, 2.5, -0.5)] == [1, 2, 3, 0]


def test_no_builtin_round_in_the_core():
    tree = ast.parse(Path(zg.__file__).read_text(encoding="utf-8"))
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "round"]


def test_the_core_imports_neither_qt_nor_napari():
    tree = ast.parse(Path(zg.__file__).read_text(encoding="utf-8"))
    names = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    names += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not [n for n in names if n.split(".")[0] in {"napari", "qtpy", "PySide6", "PyQt5", "PyQt6"}]


def test_goldens_hold_what_the_plan_asks_for(goldens):
    """A golden list that came out empty would pass ``test_matches_real_zoomcore`` by looping over nothing."""
    thinned = {"compute_layout", "figure_ops"}  # Thinned to 60 to keep the file near 200 KB: see gen_goldens.js.
    assert {fn: len(goldens[fn]) for fn in GOLDEN_FUNCTIONS} == {fn: 60 if fn in thinned else 200
                                                                 for fn in GOLDEN_FUNCTIONS}
    for fn in thinned:
        assert [case["in"][1] for case in goldens[fn][:2]] == [1200, 437]


def _as_js(value):
    """What ``JSON.stringify`` would print for a number: JavaScript has no ``243.0``, only ``243``."""
    if isinstance(value, float) and value == int(value):
        return int(value)
    if isinstance(value, list):
        return [_as_js(v) for v in value]
    if isinstance(value, dict):
        return {k: _as_js(v) for k, v in value.items()}
    return value


def test_zoom_levels_ops_are_byte_identical_to_the_tool(goldens):
    """``==`` on dicts ignores key order, and so would miss a list that serialised differently."""
    for case in goldens["figure_ops"]:
        got = call("figure_ops", case["in"])
        assert (json.dumps(_as_js(got), ensure_ascii=False, separators=(",", ":"))
                == json.dumps(case["out"], ensure_ascii=False, separators=(",", ":"))), case


def test_the_core_changes_nothing_it_is_given():
    """Undo and the shared chains rest on this: the tool's refitDescendants and changeAspect edit in place.

    It reads the file for itself. ``test_matches_real_zoomcore`` hands the shared fixture's inputs straight to the code,
    so an edit in place lands in the fixture first, and the copy taken here would start from the edited input."""
    pristine = _read_goldens()
    for fn in GOLDEN_FUNCTIONS:
        for case in pristine[fn]:
            given = copy.deepcopy(case["in"])
            call(fn, given)
            assert given == case["in"], (fn, case)


# --- the per-panel records -------------------------------------------------------------------------

def _edited(layout, changes):
    """``layout`` with ``changes[column]`` merged into that record of its first row."""
    panels = [{**p, **changes.get(p["column"], {})} if p["row"] == 0 else p for p in layout.panels]
    return dataclasses.replace(layout, panels=panels)


def test_a_row_is_one_record_per_zoom_level_naming_its_well_and_view():
    state = copy.deepcopy(A2_STATE)
    state["rows"][0]["view"] = "Hoechst"
    panels = zg.compute_layout(state, 1200).panels
    assert [(p["well"], p["view"], p["level"]) for p in panels] == [(1, "Hoechst", i) for i in range(4)]
    assert panels[1]["box"] == A2_CHAIN[1] and panels[1]["next_box"] == A2_CHAIN[2] and panels[3]["next_box"] is None
    assert all(p["cell"] == p["img"] and p["blank"] is False for p in panels)


def test_a_blank_cell_draws_nothing_and_the_first_filled_cell_takes_the_label():
    layout = _edited(zg.compute_layout(A2_STATE, 1200), {0: {"blank": True}})
    ops = zg.figure_ops(A2_STATE, layout)
    assert sorted(op["panel"] for op in ops if op["k"] == "image") == [1, 2, 3]
    img = layout.panels[0]["img"]
    assert not [op for op in ops if op["k"] == "stroke" and (op["x"], op["y"]) == (img["x"], img["y"])]
    assert [op["panel"] for op in ops if op.get("role") == "label"] == [1]


def test_a_row_with_no_such_channel_draws_nothing_at_all():
    state = copy.deepcopy(A2_STATE)
    state["rows"][0]["blank"] = True
    assert zg.figure_ops(state, zg.compute_layout(state, 1200)) == []


def test_everything_drawn_sits_on_img_and_not_on_cell():
    """Spec 7.6: reads, boxes, frame, label, bar length and fits all use ``img``. A wider cell changes none of them."""
    layout = zg.compute_layout(A2_STATE, 1200)
    widened = _edited(layout, {i: {"cell": {**p["cell"], "x": p["cell"]["x"] - 300, "w": p["cell"]["w"] + 600}}
                               for i, p in enumerate(layout.panels)})
    assert zg.figure_ops(A2_STATE, widened) == zg.figure_ops(A2_STATE, layout)


def test_a_free_text_keeps_its_rotation_and_a_plain_figure_has_none():
    layout = zg.compute_layout(A2_STATE, 1200)
    assert not [op for op in zg.figure_ops(A2_STATE, layout) if "rotate" in op]
    sideways = {"role": "rowlabel", "row": 0, "panel": 0, "text": "A2", "size": 84, "bold": True, "color": "#000000",
                "anchor": "middle", "x": 6, "y": 612, "rotate": -90}
    level = {**sideways, "role": "coltitle", "rotate": 0}
    ops = zg.figure_ops(A2_STATE, dataclasses.replace(layout, texts=[sideways, level]))
    assert ops[-2] == {"k": "text", **sideways}
    assert ops[-1]["role"] == "coltitle" and "rotate" not in ops[-1]


def _text_and_bar_ops(state, panel_h=1200):
    return zg.figure_ops(state, zg.compute_layout(state, panel_h))


@pytest.mark.parametrize("label, scale, roles", [(True, True, {"label", "scalebar", "scaletext"}),
                                                 (True, False, {"label"}), (False, True, {"scalebar", "scaletext"}),
                                                 (False, False, set())])
def test_an_outline_goes_on_the_part_that_has_one_and_moves_nothing(label, scale, roles):
    """Spec 7.6. It is a key of its own on the op, as ``rotate`` is, so a figure with none stays byte-identical to the
    tool's list, and with one the op's rectangle is still the bar a length was worked out for."""
    ops = _text_and_bar_ops({**A2_STATE, "outline": {"label": label, "scale": scale}})
    assert {op["role"] for op in ops if "outline" in op} == roles
    assert [{k: v for k, v in op.items() if k != "outline"} for op in ops] == _text_and_bar_ops(A2_STATE)


@pytest.mark.parametrize("panel_h, t", [(1200, 5), (120, 1)])
@pytest.mark.parametrize("color, edge", [("#ffffff", "#000000"), ("#ffff00", "#000000"), ("#000000", "#ffffff"),
                                         ("#0000ff", "#ffffff"), ("white", "#000000")])
def test_an_outline_is_a_line_on_the_panel_s_scale_in_what_its_mark_stands_out_from(panel_h, t, color, edge):
    style = copy.deepcopy(_STYLE)
    style["label"]["color"] = color
    state = {**A2_STATE, "style": style, "outline": {"label": True, "scale": False}}
    assert next(op for op in _text_and_bar_ops(state, panel_h) if "outline" in op)["outline"] == {"color": edge, "t": t}


def _hint_state(**label):
    style = {"frameColors": ["#000000", "#ff0000", "#ffff00"], "frameT": 0.8, "boxT": 0.7, "gap": 0.7, "margin": 1,
             "bg": "#ffffff", "rowAlign": "right",
             "label": {"size": 7, "inset": 5, "corner": "tl", "color": "#ffffff", "bold": True, **label},
             "scale": {"mode": "auto", "lengthUm": None, "panels": "last", "color": "#ffffff", "thick": 1.4, "textSize": 9,
                       "margin": 5, "gap": 3}}
    chain = [{"x": 0, "y": 0, "w": 200, "h": 200}, {"x": 50, "y": 50, "w": 100, "h": 100}, {"x": 75, "y": 75, "w": 50, "h": 50}]
    return {"nPanels": 3, "zoomAspect": 1, "style": style, "rows": [{"id": "w1", "chain": chain, "label": "B1", "pixelSize": 0.5}]}


def test_a_labels_region_is_the_tools_and_a_bars_is_itself_and_a_box_is_its_four_lines():
    """Contract section 19: width size * 0.62 * letters, height size * 0.72, up from the baseline, and left of an end anchor."""
    state = _hint_state()
    layout = zg.compute_layout(state, 200)
    marks = {mark["part"]: mark for mark in reversed(zg.mark_regions(state, layout))}
    ops = zg.figure_ops(state, layout)
    label = next(op for op in ops if op.get("role") == "label")
    width = label["size"] * 0.62 * 2
    assert marks["label"]["rects"] == [(label["x"], label["y"] - label["size"] * 0.72, label["x"] + width, label["y"])]
    bar = next(op for op in ops if op.get("role") == "scalebar")
    assert marks["scale"]["rects"] == [(bar["x"], bar["y"], bar["x"] + bar["w"], bar["y"] + bar["h"])]
    assert marks["box"]["color"] == "#ff0000" and marks["box"]["level"] == 1 and len(marks["box"]["rects"]) == 4
    right = zg.mark_regions(_hint_state(corner="br") | {}, zg.compute_layout(_hint_state(corner="br"), 200))[0]
    assert right["rects"][0][2] - right["rects"][0][0] == pytest.approx(width)


def test_a_mark_with_an_outline_needs_no_hint():
    state = {**_hint_state(), "outline": {"label": True, "scale": True}}
    parts = {mark["part"] for mark in zg.mark_regions(state, zg.compute_layout(state, 200))}
    assert parts == {"box"}


def test_channels_frames_take_the_first_color_and_a_press_only_selects():
    """Spec 7.6: a press in Channels selects the row and channel. To move boxes, switch to Zoom Levels."""
    state = {**A2_STATE, "layout": "channels"}
    layout = zg.compute_layout(state, 1200)
    frames = {op["color"] for op in zg.figure_ops(state, layout) if op.get("role") == "frame"}
    assert frames == {_STYLE["frameColors"][0]}
    img, box = layout.panels[0]["img"], layout.panels[0]["next_box"]
    x, y = img["x"] + box["x"] * img["w"] / A2_CHAIN[0]["w"], img["y"] + box["y"] * img["h"] / A2_CHAIN[0]["h"]
    assert zg.hit_test(layout, A2_STATE, x, y, 1).kind == "corner"
    pressed = zg.hit_test(layout, state, x, y, 1)
    assert (pressed.kind, pressed.row, pressed.panel) == ("none", 0, 0)


def test_hit_test_passes_over_a_blank_cell_and_reads_img():
    layout = zg.compute_layout(A2_STATE, 1200)
    img = layout.panels[1]["img"]
    middle = (img["x"] + 3, img["y"] + 3)
    assert zg.hit_test(layout, A2_STATE, *middle, 1).panel == 1
    blanked = zg.hit_test(_edited(layout, {1: {"blank": True}}), A2_STATE, *middle, 1)
    assert (blanked.kind, blanked.row, blanked.panel) == ("none", None, None)
    # In a wider cell, beside its image, there is nothing to press.
    widened = {**img, "x": img["x"] - 300, "w": img["w"] + 600}
    assert zg.hit_test(_edited(layout, {1: {"cell": widened}}), A2_STATE, img["x"] - 2, img["y"] + 3, 1).panel is None


# --- the RGB branches the earlier probe lacked -------------------------------------------------------

@pytest.mark.parametrize("case", range(6))
def test_the_tools_rgb_contrast_is_the_documented_formula_per_plane(goldens, case):
    """Contract section 14. Each plane on its own min and max, one gamma and one invert, then round half to even."""
    golden = goldens["map_contrast_rgb"][case]
    contrast = golden["in"]["contrast"]
    v = np.array(golden["in"]["buf"], dtype=np.float64).reshape(-1, 3)
    lo, hi = np.array(contrast["min"], dtype=np.float64), np.array(contrast["max"], dtype=np.float64)
    t = np.clip((v - lo) * (1 / np.maximum(1e-30, hi - lo)), 0, 1)
    if contrast["gamma"] != 1:
        t = t ** (1 / contrast["gamma"])
    if contrast["invert"]:
        t = 1 - t
    want = np.concatenate([np.rint(t * 255), np.full((len(t), 1), 255)], axis=1)
    assert np.array(golden["out"]).reshape(-1, 4).tolist() == want.tolist()


def _area_weights(n, out_n):
    """Each output cell's share of each source index, by overlap on a line cut into ``n * out_n`` steps."""
    source, cell = np.arange(n + 1) * out_n, np.arange(out_n + 1) * n
    overlap = np.minimum.outer(cell[1:], source[1:]) - np.maximum.outer(cell[:-1], source[:-1])
    return np.clip(overlap, 0, None) / n


@pytest.mark.parametrize("case", range(4))
def test_the_tools_rgb_block_reduction_is_a_true_area_average_per_plane(goldens, case):
    """Contract section 11, on 3 and 4 samples per pixel, cut into tiles. A fourth sample is ignored by stride."""
    g = goldens["accumulate_box_block_rgb"][case]["in"]
    image = np.array(g["pixels"], dtype=np.float64).reshape(g["H"], g["W"], g["spp"])
    crop = g["crop"]
    window = image[crop["y"]:crop["y"] + crop["h"], crop["x"]:crop["x"] + crop["w"], :3]
    across, down = _area_weights(crop["w"], g["outW"]), _area_weights(crop["h"], g["outH"])
    want = np.stack([down @ window[:, :, c] @ across.T for c in range(3)], axis=-1)
    got = np.array(goldens["accumulate_box_block_rgb"][case]["out"]).reshape(g["outH"], g["outW"], 3)
    assert got == pytest.approx(want, rel=1e-6)
