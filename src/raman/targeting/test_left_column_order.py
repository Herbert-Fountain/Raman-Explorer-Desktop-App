"""The Targeting Setup left column reads in the order the work is done (Herb's panel review, 2026-10-16).

    Load Bright Field Image → colours → Display → Well → Segment Cells → Remove Debris → Pipeline
    Parameters → Nuclei

and, inside the groups: the Segment Cells BUTTON above the Model dropdown; the blank points directly under
the Blanks box with Auto-Pick Blanks hidden; Find Well Outline, locked by default, behind an Unlock control;
no "This Image Is" row; no brightfield Segment Nuclei button.

Read off the REAL built window — the widget tree as constructed — rather than off the builder's intent: a
group can be built in one column and moved to another (the Well group is), and a bare ``addWidget`` after a
column's trailing stretch strands a group at the bottom while looking right in the code.
"""
import pytest
from qtpy.QtWidgets import QApplication, QFormLayout, QGroupBox, QPushButton


@pytest.fixture(scope="module")
def tw():
    QApplication.instance() or QApplication([])
    from raman.targeting.test_opening_a_slide_cut_well import _real_window
    return _real_window()


def _left(tw):
    seg = tw._btn_segment_mosaic.parentWidget()
    return seg, seg.parentWidget().layout()


def _titles(layout):
    return [w.title() for w in (layout.itemAt(i).widget() for i in range(layout.count()))
            if isinstance(w, QGroupBox)]


def test_the_column_reads_in_the_order_the_work_is_done(tw):
    _seg, left = _left(tw)
    titles = _titles(left)
    want = ["Well", "Segment Cells", "Remove Debris", "Pipeline Parameters", "Nuclei"]
    got = [t for t in titles if t in want]
    assert got == want, f"left column: {titles}"
    assert titles.index("Load Bright Field Image") < titles.index("Well"), titles


def test_every_group_sits_above_the_columns_trailing_stretch(tw):
    """The trap the column's history is full of: a group inserted after the stretch is pushed to the very
    bottom of the scroll, under everything, and an operator never finds it."""
    _seg, left = _left(tw)
    stretch = next(i for i in range(left.count()) if left.itemAt(i).spacerItem() is not None)
    for name in ("_grp_slide_regions", "_grp_pipeline_params", "_grp_remove_debris"):
        idx = left.indexOf(getattr(tw, name))
        assert 0 <= idx < stretch, f"{name} at {idx}, stretch at {stretch}"


def test_the_segment_cells_button_is_first_in_its_group_above_the_model(tw):
    seg, _left_l = _left(tw)
    lay = seg.layout()
    assert lay.itemAt(0).widget() is tw._btn_segment_mosaic, "the press is not the first thing in the group"
    assert lay.itemAt(1).widget() is tw._lbl_seg_reason, "its 'why it did not run' line left it"
    model_at = next(i for i in range(lay.count())
                    if lay.itemAt(i).widget() is not None
                    and tw._seg_model_combo in lay.itemAt(i).widget().findChildren(type(tw._seg_model_combo)))
    assert model_at > 0, "the Model dropdown is above the button"
    assert "chosen below" in tw._btn_segment_mosaic.toolTip(), "the tooltip still says the model is above"


def test_the_blank_points_sit_directly_under_the_blanks_box_and_auto_pick_is_hidden(tw):
    form = tw._grp_pipeline_params.layout()
    assert isinstance(form, QFormLayout)
    rows = []
    for r in range(form.rowCount()):
        item = form.itemAt(r, QFormLayout.FieldRole) or form.itemAt(r, QFormLayout.SpanningRole)
        w = item.widget() if item is not None else None
        if w is not None and not w.isHidden():
            rows.append(w)
    assert rows[0] is tw._blank_spin, "Blanks is not the first visible row"
    assert rows[1] is tw._chk_blank_mode, "Place blank points is not directly under Blanks"
    buttons = {b.text(): b for b in tw._grp_pipeline_params.findChildren(QPushButton)}
    assert "Clear Blanks" in buttons and not buttons["Clear Blanks"].isHidden()
    assert buttons["Auto-Pick Blanks"].isHidden(), "Auto-Pick Blanks is still on screen"
    assert tw._lbl_blank_count.parentWidget() is tw._grp_pipeline_params, "the blanks count stayed behind"


def test_the_well_panel_offers_find_well_outline_locked_by_default(tw):
    assert tw._grp_slide_regions.title() == "Well"
    assert tw._slide_wells_find_btn.text() == "Find Well Outline"
    assert tw._chk_unlock_wells.text() == "Unlock Well Outline"
    assert not tw._chk_unlock_wells.isChecked() and tw._well_outlines_locked()
    assert "No pixel size" not in tw._slide_wells_intro.text()
    assert len(tw._slide_wells_intro.text()) < 160, tw._slide_wells_intro.text()


def test_there_is_no_this_image_is_row_and_no_brightfield_nucleus_button(tw):
    assert tw._image_layout_row.isHidden(), "the This Image Is row is on screen"
    nuc = [g for g in _left(tw)[0].parentWidget().findChildren(QGroupBox) if g.title() == "Nuclei"]
    assert len(nuc) == 1
    shown = [b.text() for b in nuc[0].findChildren(QPushButton) if not b.isHidden()]
    assert "Segment Nuclei" not in shown, f"the brightfield nucleus button is on screen: {shown}"
    assert "Exclude Cells With No Nucleus" in shown
