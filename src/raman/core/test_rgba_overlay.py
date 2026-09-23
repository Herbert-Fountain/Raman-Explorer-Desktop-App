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
* the two documented exceptions below are single-channel FALLBACKS whose whole purpose is to let
  pyqtgraph choose a stretch because no measured levels were available.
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
    ("raman/targeting/targeting_display.py", "crop"):
        "brightfield LOD detail crop, else-branch: the BF item itself carries no levels yet",
}

_LOOKS_RGBA = re.compile(r"rgba|lut[\[)]", re.IGNORECASE)


def _modules():
    for p in sorted(SRC.rglob("*.py")):
        if p.name.startswith("test_") or "__pycache__" in p.parts:
            continue
        yield p


def _set_image_calls(path):
    """``(line, first-argument source, {keyword: source})`` for every ``x.setImage(...)`` in ``path``."""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setImage" and node.args):
            continue
        kw = {k.arg: (ast.get_source_segment(text, k.value) or "") for k in node.keywords if k.arg}
        out.append((node.lineno, (ast.get_source_segment(text, node.args[0]) or ""), kw))
    return out


def test_every_rgba_overlay_draw_in_the_package_pins_the_shared_levels():
    rgba_sites, loose = [], []
    for path in _modules():
        rel = path.relative_to(SRC).as_posix()
        for line, arg, kw in _set_image_calls(path):
            where = f"{rel}:{line}  setImage({arg}, {kw})"
            if _LOOKS_RGBA.search(arg):
                rgba_sites.append(where)
                assert kw.get("levels") == "RGBA_LEVELS", (
                    f"an RGBA overlay is drawn without the shared byte-range levels: {where}")
                continue
            if "levels" in kw or kw.get("autoLevels") == "False":
                continue
            if (rel, arg) in AUTO_LEVEL_IS_THE_INTENT:
                continue
            loose.append(where)
    assert not loose, ("these setImage draws let pyqtgraph pick the levels; pin them, or document the "
                       f"draw in AUTO_LEVEL_IS_THE_INTENT: {loose}")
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
