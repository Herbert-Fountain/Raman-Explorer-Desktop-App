"""EVERY module that draws an RGBA overlay pins its levels — not just Explore.

An RGBA array is already in display bytes, so ``setImage`` must be told its levels are the byte range;
pyqtgraph otherwise auto-levels the item to the array's own min/max and paints a colour the code never
asked for, off the scale the colorbar states (see :mod:`raman.core.rgba_overlay`).

The first version of this guard was a regex over ``explore_window.py`` alone, written while fixing the
Explore heat map. The identical defect was live in ``results_window._redraw_bf`` at the time, in a
window the same operator reads group membership off, and the Explore-only guard could not see it. This
one walks the AST of every non-test module in the package, so a new overlay draw ANYWHERE is covered.

The rule, per ``x.setImage(arg, ...)`` call site:

* an argument that is visibly an RGBA overlay (``rgba``, or a lookup into an RGBA ``lut``) must pass
  ``levels=RGBA_LEVELS`` — the shared constant, so the two windows cannot drift apart;
* every other draw must pin ``levels=`` or pass ``autoLevels=False``, which is how the single-channel
  brightfield/FL images in this app keep the display stretch they were given;
* the documented exceptions below are single-channel FALLBACKS whose whole purpose is to let
  pyqtgraph choose a stretch because no measured levels were available.

The walk covers ``ImageItem(...)`` CONSTRUCTORS as well as ``setImage``, and that half was added after
measuring the hole it left. On pyqtgraph 0.14.0, ``pg.ImageItem(rgba_with_alpha_190).levels`` comes back
``[0, 190]`` — the identical defect, in the identical place, invisible to a walk that only looked at
``setImage``. It was not hypothetical: ``field_reconstruction_panel``'s cell-map field was constructing
``pg.ImageItem(rgba, axisOrder="row-major")`` at the time, so a dim field was painted brighter and more
opaque than the colorbar drawn beside it stated. :func:`test_pyqtgraph_auto_levels_a_constructed_rgba_overlay`
pins that measurement, so if pyqtgraph ever changes the behaviour the guard's reason is re-checked rather
than quietly outliving it.
"""
from __future__ import annotations

import ast
import pathlib
import re

from raman.core.rgba_overlay import RGBA_LEVELS

SRC = pathlib.Path(__file__).resolve().parents[2]          # .../src

#: ``(module path, first-argument source)`` → why auto-levelling is the INTENT there. Both are
#: single-channel images (a brightfield overview, a brightfield detail crop) drawn on the branch that
#: runs when no measured levels exist, so pyqtgraph's own min/max stretch is the display rule.
AUTO_LEVEL_IS_THE_INTENT = {
    ("raman/analysis/field_reconstruction_panel.py", "ov"):
        "cell-map picker brightfield overview, else-branch: no bf_levels were passed in",
    ("raman/analysis/field_reconstruction_panel.py", "crop"):
        "cell-map brightfield reference crop, else-branch: this cell's view carries no bf_levels",
    ("raman/targeting/targeting_display.py", "crop"):
        "brightfield LOD detail crop, else-branch: the BF item itself carries no levels yet",
    ("raman/app/capture_split_dialog.py", "self._image"):
        "strided whole-capture preview: nothing in reach has measured levels for it",
}

_LOOKS_RGBA = re.compile(r"rgba|lut[\[)]", re.IGNORECASE)


def _modules():
    for p in sorted(SRC.rglob("*.py")):
        if p.name.startswith("test_") or "__pycache__" in p.parts:
            continue
        yield p


def _image_draws(text):
    """``(line, kind, first-argument source, {keyword: source})`` for every place an image is HANDED to a
    pyqtgraph ``ImageItem`` in ``text`` — both ``x.setImage(img, ...)`` and ``ImageItem(img, ...)``.

    ``kind`` is ``"setImage"`` or ``"constructor"``, and the difference is not cosmetic. The documented
    auto-level fallback below is a ``setImage`` allowance only: a ``setImage`` with no levels is a
    deliberate "let pyqtgraph choose the stretch, because nothing measured one", while a CONSTRUCTOR
    given an image has already auto-levelled before any later ``setLevels`` can run — and there is always
    an alternative (construct empty, then ``setImage``), so it is never the intent.

    A constructor called with NO image is not a draw: nothing has been levelled yet, and the ``setImage``
    that follows is the site the rule applies to.
    """
    tree = ast.parse(text)
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        kw = {k.arg: (ast.get_source_segment(text, k.value) or "") for k in node.keywords if k.arg}
        if name == "setImage" and isinstance(func, ast.Attribute) and node.args:
            kind, first = "setImage", (ast.get_source_segment(text, node.args[0]) or "")
        elif name == "ImageItem":
            kind = "constructor"
            first = ((ast.get_source_segment(text, node.args[0]) or "") if node.args
                     else kw.get("image", ""))
            if not first:
                continue
        else:
            continue
        out.append((node.lineno, kind, first, kw))
    return out


def _set_image_calls(path):
    """The draws in one module, by path."""
    return _image_draws(path.read_text(encoding="utf-8"))


def test_every_rgba_overlay_draw_in_the_package_pins_the_shared_levels():
    rgba_sites, loose = [], []
    for path in _modules():
        rel = path.relative_to(SRC).as_posix()
        for line, kind, arg, kw in _set_image_calls(path):
            where = f"{rel}:{line}  {kind}({arg}, {kw})"
            if _LOOKS_RGBA.search(arg):
                rgba_sites.append(where)
                assert kw.get("levels") == "RGBA_LEVELS", (
                    f"an RGBA overlay is drawn without the shared byte-range levels: {where}")
                continue
            if "levels" in kw or kw.get("autoLevels") == "False":
                continue
            # The documented fallback is a setImage allowance ONLY. A constructor handed an image has
            # already auto-levelled, and there is always an empty constructor + setImage to say the same
            # thing where the guard can see it.
            if kind == "setImage" and (rel, arg) in AUTO_LEVEL_IS_THE_INTENT:
                continue
            loose.append(where)
    assert not loose, ("these image draws let pyqtgraph pick the levels; pin them, or — for a setImage "
                       f"whose intent IS pyqtgraph's stretch — document it in AUTO_LEVEL_IS_THE_INTENT: "
                       f"{loose}")
    # The guard must actually be looking at something: both windows that draw an RGBA overlay.
    mods = {w.split(":")[0] for w in rgba_sites}
    assert "raman/app/explore_window.py" in mods and "raman/analysis/results_window.py" in mods, \
        f"the RGBA overlay draws moved; the guard is watching {sorted(mods)}"


def test_the_shared_levels_are_the_byte_range_and_both_windows_use_that_object():
    from raman.analysis import results_window
    from raman.app import explore_window
    assert RGBA_LEVELS == (0, 255)
    assert explore_window.RGBA_LEVELS is RGBA_LEVELS
    assert results_window.RGBA_LEVELS is RGBA_LEVELS


def test_the_constructor_half_of_the_guard_catches_the_measured_case():
    """Prove the EXTENSION works before relying on it.

    The extension was written because ``pg.ImageItem(rgba, axisOrder="row-major")`` was live in the
    package and the guard could not see it. So the walk is run over that exact line, and over the shape
    that replaced it, and the flagged/not-flagged answers are asserted — a guard whose new half was
    never shown to fire is a guard whose new half might not.
    """
    broken = 'img = pg.ImageItem(rgba, axisOrder="row-major")\n'
    draws = _image_draws(broken)
    assert len(draws) == 1
    _line, kind, arg, kw = draws[0]
    assert kind == "constructor"
    assert arg == "rgba" and _LOOKS_RGBA.search(arg)
    assert kw.get("levels") != "RGBA_LEVELS", "the walk must see this as an unlevelled RGBA draw"

    fixed = ('img = pg.ImageItem(axisOrder="row-major")\n'
             'img.setImage(rgba, levels=RGBA_LEVELS)\n')
    fixed_draws = _image_draws(fixed)
    assert len(fixed_draws) == 1, "the EMPTY constructor is not a draw; only the setImage is"
    assert fixed_draws[0][1:3] == ("setImage", "rgba")
    assert fixed_draws[0][3].get("levels") == "RGBA_LEVELS"

    # A keyword-form constructor is a draw too, so the rule cannot be dodged by naming the argument.
    assert _image_draws('pg.ImageItem(image=rgba)\n')[0][1:3] == ("constructor", "rgba")
    # And a single-channel constructor cannot be waved through by the documented fallback, which exists
    # for a setImage that deliberately lets pyqtgraph choose the stretch.
    single = _image_draws('pg.ImageItem(crop, axisOrder="row-major")\n')[0]
    assert single[1] == "constructor" and "levels" not in single[3]


def test_pyqtgraph_auto_levels_a_constructed_rgba_overlay():
    """The measurement the constructor half of the guard exists for, pinned at runtime.

    Verify the diagnostic itself: an assertion that the defect is real, so the guard cannot outlive its
    reason silently. If a future pyqtgraph levels an RGBA constructor to the byte range on its own, this
    fails and the guard's docstring gets re-read rather than trusted.
    """
    import numpy as np
    import pyqtgraph as pg
    from qtpy.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    rgba = np.zeros((6, 6, 4), dtype=np.uint8)
    rgba[..., 1] = 110
    rgba[..., 3] = 190                       # the Results group-colour case, measured
    assert list(pg.ImageItem(rgba, axisOrder="row-major").levels) == [0, 190], (
        "pyqtgraph no longer auto-levels a constructed RGBA overlay; re-read why the constructor half "
        "of this guard exists before relaxing it")
    item = pg.ImageItem(axisOrder="row-major")
    item.setImage(rgba, levels=RGBA_LEVELS)
    assert tuple(item.levels) == RGBA_LEVELS


def test_the_shared_fl_lut_is_the_one_the_canvas_and_the_figure_both_use():
    """One lookup table, in ``core``, reachable from both layers — and byte-identical to the body it
    replaced.

    The table moved out of ``targeting_common`` because imports point DOWN the layer order
    (app -> targeting/analysis -> imaging -> session -> core): a figure built in ``raman.analysis``
    cannot reach into ``raman.targeting`` for a colour, and an operator comparing the Targeting canvas
    with an exported figure must be comparing the same mapping.
    """
    import numpy as np

    from raman.core.rgba_overlay import FL_COLORS, fl_lut
    from raman.targeting import targeting_common

    assert targeting_common._FL_COLORS is FL_COLORS, "the alias is a COPY; the two can now drift"
    assert set(FL_COLORS) == {"blue", "green", "magenta", "cyan", "red", "gray"}
    for name, (r, g, b) in FL_COLORS.items():
        was = np.zeros((256, 4), dtype=np.ubyte)
        was[:, 0] = r
        was[:, 1] = g
        was[:, 2] = b
        was[:, 3] = np.arange(256, dtype=np.ubyte)
        got = fl_lut(name)
        assert got.shape == (256, 4) and got.dtype == np.ubyte
        assert got.tobytes() == was.tobytes(), f"the lifted LUT changed for {name}"
    assert fl_lut("no such colour").tobytes() == fl_lut("blue").tobytes()


def test_the_targeting_canvas_delegates_to_the_shared_lut():
    """``DisplayMixin._fl_lut`` is the delegation and not a second copy of the body."""
    import inspect

    from raman.core.rgba_overlay import fl_lut
    from raman.targeting.targeting_display import DisplayMixin

    source = inspect.getsource(DisplayMixin._fl_lut)
    assert "fl_lut(color_name)" in source
    assert "np.arange(256" not in source and "_np.arange(256" not in source, \
        "the canvas still builds its own LUT; the two can drift apart again"
    made = DisplayMixin._fl_lut(object(), "magenta")
    assert made.tobytes() == fl_lut("magenta").tobytes()


# ---- the automatic fluorescence display window (2026-10-01) ----------------------------------------------

def _sparse_nuclear_field():
    """Background ~1,700 with ~2.5% cytoplasm at ~3,000 and ~1% nuclei at ~12,000-40,000 — the proportions
    measured on the Well A1 40x Hoechst — in a 1000x1000 uint16 plane."""
    import numpy as np
    rng = np.random.default_rng(0)
    a = rng.normal(1700, 60, (1000, 1000))
    cyto = np.zeros((1000, 1000), bool); cyto[:25, :] = True             # 2.5% of pixels
    nuc = np.zeros((1000, 1000), bool); nuc[25:35, :] = True               # 1% of pixels
    a[cyto] = rng.normal(3000, 300, cyto.sum())
    a[nuc] = rng.uniform(12000, 40000, nuc.sum())
    return np.clip(a, 1, 65534).astype(np.uint16)


def test_a_sparse_stain_puts_the_window_top_among_the_nuclei_not_the_cytoplasm():
    from raman.core.rgba_overlay import fl_display_window
    lo, hi = fl_display_window(_sparse_nuclear_field())
    assert 12000 < hi < 40000, hi        # 2/98 would put it in the cytoplasm (~3,000)
    assert lo < 1700, lo                 # background sits at the bottom: drawn transparent


def test_padding_zeros_and_saturated_pixels_do_not_move_the_window():
    import numpy as np
    from raman.core.rgba_overlay import fl_display_window
    a = _sparse_nuclear_field()
    padded = np.zeros((1300, 1300), np.uint16); padded[:1000, :1000] = a      # ~40% zero canvas
    padded[1000:1200, 1000:1200] = 65535                                     # a saturated blob
    assert fl_display_window(padded) == fl_display_window(a)


def test_degenerate_images_still_give_an_increasing_window():
    import numpy as np
    from raman.core.rgba_overlay import fl_display_window
    for img in (np.zeros((50, 50), np.uint16), np.full((50, 50), 65535, np.uint16),
                np.full((50, 50), 7, np.uint8), np.full((40, 40), 3.5, np.float32),
                np.zeros((0, 0), np.float32)):
        lo, hi = fl_display_window(img)
        assert hi > lo, (img.dtype, img.shape, lo, hi)


def test_float_planes_ignore_zeros_and_non_finite_pixels():
    import numpy as np
    from raman.core.rgba_overlay import fl_display_window
    a = _sparse_nuclear_field().astype(np.float32)
    b = a.copy(); b[:100, :100] = np.nan; b[-100:, -100:] = 0
    lo_a, hi_a = fl_display_window(a)
    lo_b, hi_b = fl_display_window(b)
    assert abs(hi_b - hi_a) < 0.05 * hi_a and np.isfinite(lo_b)
