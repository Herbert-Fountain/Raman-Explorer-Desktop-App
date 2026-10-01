"""The right-hand Targeting column, as Herb sees it (2026-09-22).

Three things his screenshot showed:

1. "Cells to collect per well" (named "Maximum cells per well" until 2026-09-22) belongs beside
   Points/cell and the time the two of them drive, in "Acquisition & Time Estimate" — not in
   "Pipeline Parameters".
2. The group titled "Acquisition & Time Estimate" read "Acquisition  Time Estimate": a QGroupBox title
   treats a lone "&" as a keyboard-shortcut marker and swallows it. "Fit Accuracy & Laser Spot" lost its
   ampersand the same way. A literal ampersand is written "&&".
3. The right-hand ends of the estimate headline and of the time column were cut off. Measured on the
   culture array with its 15 wells: one Slide Wells row — swatch, "Well 12  6,597 px  CHECK THIS FIT", the
   well combo and Remove on one line — needed 395 px in a column that shows 376, so it widened the whole
   scrolling panel to 437 px and EVERY group lost ~50 px on its right (the row's own Remove read "Re").
"""
import re

import pytest
from qtpy.QtWidgets import QApplication, QFormLayout, QGroupBox, QScrollArea

from raman.targeting.test_segment_inside_the_wells import _app, _well_slide_window  # noqa: F401

#: The widest realistic row label: a two-digit well and the longest fit verdict, in the row's own markup.
_LONGEST_ROW = ('<span style="color:rgb(230,159,0); font-size:15px;">&#9632;</span> '
                'Well 18  6,597 px  CHECK THIS FIT')


def _group_holding(widget):
    p = widget.parentWidget()
    while p is not None and not isinstance(p, QGroupBox):
        p = p.parentWidget()
    return p


def test_cells_to_collect_per_well_sits_directly_above_points_per_cell(_app, tmp_path, monkeypatch):
    """The row and its hint line, then Points/cell. The hint row was added with the rename (2026-09-22:
    Herb did not recognise "Maximum cells per well" as a box to type 500 into), so Points/cell is now
    two rows below rather than one — the adjacency being tested is still "nothing between them but the
    hint that belongs to the row above"."""
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    grp = _group_holding(tw._max_per_well_spin)
    assert grp is not None and grp.title() == "Acquisition && Time Estimate", \
        f"the box lives in {grp.title() if grp else None!r}"
    form = [lay for lay in grp.findChildren(QFormLayout)
            if lay.indexOf(tw._max_per_well_spin) >= 0][0]
    row_cap, _role = form.getWidgetPosition(tw._max_per_well_spin)
    row_hint, _role = form.getWidgetPosition(tw._max_per_well_hint)
    row_ppc, _role = form.getWidgetPosition(tw._pts_per_cell_spin)
    assert (row_hint, row_ppc) == (row_cap + 1, row_cap + 2), (
        f"Cells to collect per well is row {row_cap}, its hint row {row_hint}, Points/cell row {row_ppc}")
    assert form.labelForField(tw._max_per_well_spin).text() == "Cells to collect per well:"
    root = tw._max_per_well_spin.window()          # TargetingWindow is a controller; its widgets hang here
    pipeline = [g for g in root.findChildren(QGroupBox) if g.title() == "Pipeline Parameters"]
    assert pipeline and not pipeline[0].isAncestorOf(tw._max_per_well_spin), \
        "the box is still (also) in Pipeline Parameters"


def test_no_group_title_loses_a_lone_ampersand(_app, tmp_path, monkeypatch):
    """Every group title in the window, not just the two that were wrong: a lone "&" is swallowed."""
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    groups = tw._max_per_well_spin.window().findChildren(QGroupBox)
    assert len(groups) > 10, f"control: the whole window's groups were found, not a corner of it ({len(groups)})"
    lone = [g.title() for g in groups if re.search(r"(?<!&)&(?!&)", g.title())]
    assert not lone, f"a lone '&' in a group title is shown as nothing (write '&&'): {lone}"
    shown = {g.title().replace("&&", "&") for g in groups}
    assert "Acquisition & Time Estimate" in shown and "Fit Accuracy & Laser Spot" in shown, sorted(shown)


def test_a_slide_wells_row_does_not_widen_with_its_label(_app, tmp_path, monkeypatch):
    """THE MECHANISM, tested font-independently: a row's minimum width must not grow with its label's
    length. Unwrapped, the row needed the whole sentence on one line, so the longest verdict set the width
    of the entire right column. (Absolute widths cannot be tested here: the offscreen platform's fallback
    font measures the same groups ~1.9x wider than the Windows desktop does — 648 px against 345 for the
    Landmarks group — so the real-display check is the rendered app, recorded in the notebook entry.)"""
    from qtpy.QtGui import QTextDocument
    tw, _logged = _well_slide_window(tmp_path, monkeypatch)
    _roi, _combo, row = tw._slide_region_rows[0]
    lbl = row._region_label
    lbl.setText("Well 1")
    short = row.minimumSizeHint().width()
    lbl.setText(_LONGEST_ROW)
    long_ = row.minimumSizeHint().width()
    doc = QTextDocument()
    doc.setDefaultFont(lbl.font())
    doc.setHtml(_LONGEST_ROW)
    sentence = doc.idealWidth()                      # the label's full width on one line, in this font
    assert long_ - short < sentence / 2, (
        f"a longer label widened the row by {long_ - short} px (the whole sentence is {sentence:.0f} px), "
        f"so the longest verdict sets the width of the whole right column")
