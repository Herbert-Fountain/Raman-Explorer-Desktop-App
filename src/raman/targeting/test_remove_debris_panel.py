"""The Remove Debris group (design spec section 3.3): the control that finally reaches the rule.

The rule itself has been shipped, tested and audited since 2026-09-18 — ``GatingMixin._on_remove_debris``
and ``_on_restore_debris`` — but NOTHING on screen reached either handler: a grep over ``src/`` for a
``clicked.connect`` to them returned only the two definitions and the two ``targeting_surface``
declarations. The operator therefore could not remove debris at all, every cell count included junk, and
the Experiment window's "Debris removed" column read 0 for every well. So the defect these tests guard is
reachability, not the rule: a button that exists, and a press that arrives at the handler.

Kept in its own file rather than in test_targeting_window.py (5,000 lines) for the same reason
test_slide_wells_panel.py is: every test here is about ONE panel.
"""
import inspect

import pytest
from qtpy.QtWidgets import QApplication, QProgressBar, QPushButton

from raman.targeting import targeting_window as _tw


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _panel(with_anchor=True):
    """The REAL Remove Debris group built into a stand-in left column that ALREADY ends in a stretch.

    The live column ends in one (``open`` adds ``left_layout.addStretch(1)`` after the status box), and a
    bare ``addWidget()`` lands behind it — the bug that stranded the Slide Wells panel at the bottom of
    the scroll (notebook 2026-09-07). Modelling the stretch here is what makes the placement test mean
    something: the builder has to anchor rather than append, whatever order the column is assembled in.

    ``with_anchor=False`` drops the Segment Cells group, which is the fallback path: no anchor to measure
    from, so the panel must still land BEFORE the stretch.
    """
    from qtpy.QtWidgets import QGroupBox, QVBoxLayout, QWidget

    f = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    f._pressed = []
    f._on_remove_debris = lambda *_a: f._pressed.append("remove")
    f._on_restore_debris = lambda *_a: f._pressed.append("restore")

    host = QWidget()
    left = QVBoxLayout(host)
    anchor = QGroupBox("Segment Cells")
    if with_anchor:
        left.addWidget(anchor)
    left.addWidget(QGroupBox("Segment Nuclei (Brightfield, aiSEGcell)"))
    left.addStretch(1)
    _tw.TargetingWindow._build_remove_debris_section(f, left, anchor if with_anchor else None)
    return f, left, host


def _titles(layout):
    out = []
    for i in range(layout.count()):
        w = layout.itemAt(i).widget()
        out.append(None if w is None else getattr(w, "title", lambda: type(w).__name__)())
    return out


def _buttons(f):
    return {b.text(): b for b in f._grp_remove_debris.findChildren(QPushButton)}


# ---- the two buttons, and that a press actually arrives ------------------------------------------

def test_the_two_buttons_exist_and_a_press_reaches_the_handler(_app):
    """The whole point: before this panel, `_on_remove_debris` and `_on_restore_debris` were unreachable
    from the interface. Pressed for real through `QPushButton.click()`, so a button wired to nothing —
    or to the wrong handler — fails here rather than in Herb's hands."""
    f, _left, _host = _panel()
    btns = _buttons(f)
    assert "Remove Debris" in btns, f"no Remove Debris button: {sorted(btns)}"
    assert "Restore Debris Exclusions" in btns, f"no restore button: {sorted(btns)}"

    btns["Remove Debris"].click()
    assert f._pressed == ["remove"], "Remove Debris reaches nothing"
    btns["Restore Debris Exclusions"].click()
    assert f._pressed == ["remove", "restore"], "the restore button reaches the wrong handler"


def test_both_buttons_say_what_the_rule_will_do_to_the_data(_app):
    """A press changes which cells' Raman is in the point list and in every statistic, and the run takes
    minutes. The tooltip is where that is said before the press, not after it."""
    f, _left, _host = _panel()
    remove_tip = _buttons(f)["Remove Debris"].toolTip().lower()
    assert "minute" in remove_tip, f"the run's cost is not stated: {remove_tip!r}"
    for word in ("point list", "statistic"):
        assert word in remove_tip, f"the tooltip does not say what is dropped ({word}): {remove_tip!r}"
    restore_tip = _buttons(f)["Restore Debris Exclusions"].toolTip().lower()
    assert "by hand" in restore_tip, \
        f"the restore tooltip must say it leaves the operator's own exclusions alone: {restore_tip!r}"


# ---- placement: the trap this codebase has fallen into twice --------------------------------------

def test_the_group_sits_under_segment_cells_and_never_behind_the_trailing_stretch(_app):
    _f, left, _host = _panel()
    titles = _titles(left)
    assert "Remove Debris" in titles, f"the group was not built at all: {titles}"
    idx = titles.index("Remove Debris")
    stretches = [i for i in range(left.count()) if left.itemAt(i).spacerItem() is not None]
    assert stretches, "the fixture must model the live column's trailing stretch"
    assert idx < min(stretches), "Remove Debris must sit BEFORE the trailing stretch, not after it"
    assert idx == titles.index("Segment Cells") + 1, \
        "spec 3.3 puts this group directly under Segment Cells, where the operator works on cells"


def test_with_no_anchor_to_measure_from_the_group_still_lands_before_the_stretch(_app):
    """`indexOf(None)` returns the TRAILING SPACER's index on PyQt5 (a spacer's widget() is nullptr),
    so a fallback that trusted indexOf would re-create the very bug it guards against."""
    _f, left, _host = _panel(with_anchor=False)
    titles = _titles(left)
    idx = titles.index("Remove Debris")
    stretches = [i for i in range(left.count()) if left.itemAt(i).spacerItem() is not None]
    assert idx < min(stretches), "with no anchor the group must still land before the trailing stretch"


def test_the_left_column_still_ends_in_a_stretch_and_the_anchor_is_built_first(_app):
    """Both halves of the placement model, guarded statically: if the live column stopped ending in a
    stretch the test above would be checking an invariant that no longer exists, and if `open` handed
    the builder an anchor it had not yet added to the column, production would silently take the
    fallback path while the fixture kept passing."""
    src = inspect.getsource(_tw.TargetingWindow.open)
    assert "left_layout.addStretch(" in src, \
        "the placement tests model a trailing stretch; the live left column no longer ends in one"
    assert src.index("left_layout.addWidget(grp_seg)") \
        < src.index("_build_remove_debris_section(left_layout, grp_seg)"), \
        "the Segment Cells group is this panel's anchor; it must be in the column before the call"


# ---- the progress surface THIS group owns ---------------------------------------------------------

def test_the_group_owns_a_progress_bar_that_is_put_away_when_nothing_is_running(_app):
    """A whole-slide pass is 73 s of numpy (notebook 2026-09-20, "The debris rule now runs over every
    detection of a slide") and showed nothing at all. The bar is this group's own: an earlier attempt
    drove the Targeting window's ONE shared `dialogs.Busy` instead and had to be reverted, because a
    bright-field decode of a multi-gigabyte image may be that indicator's current owner."""
    f, _left, _host = _panel()
    bar = f._grp_remove_debris.findChild(QProgressBar, "debris_progress")
    assert bar is not None, "the group has no progress bar of its own"
    assert bar.isHidden(), "an idle group must not show a progress bar"

    f._set_debris_progress(0.42)
    assert not bar.isHidden() and bar.value() == 42

    f._set_debris_progress(1.0)
    assert bar.value() == 100

    f._set_debris_progress(None)          # None = idle
    assert bar.isHidden(), "the bar must be put away when the run ends"


def test_a_fraction_outside_nought_to_one_cannot_break_the_bar(_app):
    """`classify_cells` promises ~100 calls ending at 1.0, but a driver that over-counts its objects
    would otherwise hand QProgressBar a value outside its range and show an empty bar mid-run."""
    f, _left, _host = _panel()
    bar = f._grp_remove_debris.findChild(QProgressBar, "debris_progress")
    f._set_debris_progress(1.7)
    assert bar.value() == 100
    f._set_debris_progress(-0.2)
    assert bar.value() == 0


def test_progress_reported_before_the_group_exists_is_a_no_op(_app):
    """The handler calls this on every press, and `_on_remove_debris` is also driven headlessly by the
    gui_flows harness and by the unit tests. A missing bar must be nothing to report to, not an
    AttributeError that loses a 73 s pass at its final callback."""
    bare = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    _tw.TargetingWindow._set_debris_progress(bare, 0.5)
    _tw.TargetingWindow._set_debris_progress(bare, None)


def test_the_progress_surface_is_this_groups_own_and_not_the_windows_shared_one(_app):
    """Static, over the two new pieces of construction. The shared indicator is one cached
    `dialogs.Busy` for the whole Targeting window; a panel that puts it up and takes it down is reaching
    into another worker's surface, which is exactly what the 2026-09-20 revert removed."""
    for fn in (_tw.TargetingWindow._build_remove_debris_section,
               _tw.TargetingWindow._set_debris_progress):
        body = inspect.getsource(fn)
        for forbidden in ("_show_loading", "_hide_loading", "_set_load_progress"):
            assert forbidden not in body, \
                f"{fn.__name__} drives the window's SHARED indicator ({forbidden}); this group owns its own"


# ---- the reason surface: why a press did nothing, where the operator is looking -------------------

def _reason_label(f):
    from qtpy.QtWidgets import QLabel
    return f._grp_remove_debris.findChild(QLabel, "debris_reason")


def test_the_group_can_say_why_a_press_did_NOTHING_beside_the_button(_app):
    """Herb pressed Remove Debris on a freshly segmented 40x well and got a progress bar sitting at
    0 %: the press had been REFUSED (his bright field carries no pixel size, so the rule's µm² cutoff
    cannot be turned into pixels) and the only place that said so was the status box at the other end
    of the column, which he was not watching. A refused press and a hung pass looked identical.

    So the group owns a line of its own, next to the button that was pressed. Empty means nothing to
    say and the line is put AWAY rather than left as a blank gap, and the colour is the log's colour for
    the same sentence, so a refusal reads as a refusal."""
    f, _left, _host = _panel()
    lbl = _reason_label(f)
    assert lbl is not None, "the group has nowhere to say why a press did nothing"
    assert lbl.isHidden(), "an idle group must not show an empty reason line"
    assert lbl.wordWrap(), "the refusals are sentences, not labels; an unwrapped line truncates them"

    f._set_debris_reason("this image has no pixel size.", color="red")
    assert not lbl.isHidden() and "no pixel size" in lbl.text()
    assert "red" in lbl.styleSheet(), f"a refusal is not shown as one: {lbl.styleSheet()!r}"

    f._set_debris_reason(None)
    assert lbl.isHidden() and lbl.text() == "", "the line must be put away when there is nothing to say"
    f._set_debris_reason("")
    assert lbl.isHidden(), "an empty sentence is nothing to say, not a blank line to keep"


def test_the_reason_line_sits_between_the_buttons_and_the_bar(_app):
    """"Beside the button" is the whole point: a reason under the progress bar at the bottom of the
    group is one more thing at the edge of vision, which is what the status box already was."""
    from qtpy.QtWidgets import QProgressBar, QPushButton
    f, _left, _host = _panel()
    v = f._grp_remove_debris.layout()
    order = [v.itemAt(i).widget() for i in range(v.count())]
    kinds = [type(w).__name__ for w in order]
    lbl, bar = _reason_label(f), f._grp_remove_debris.findChild(QProgressBar, "debris_progress")
    buttons = [w for w in order if isinstance(w, QPushButton)]
    assert len(buttons) == 2, f"the group no longer holds the two buttons: {kinds}"
    assert order.index(lbl) == max(order.index(b) for b in buttons) + 1, \
        f"the reason must sit directly under the buttons: {kinds}"
    assert order.index(lbl) < order.index(bar), f"the reason must come before the bar: {kinds}"


def test_a_reason_reported_before_the_group_exists_is_a_no_op(_app):
    """Same tolerance as the bar, for the same reason: `_on_remove_debris` is driven headlessly by the
    gui_flows harness and by the unit tests, where no panel was ever built."""
    bare = _tw.TargetingWindow.__new__(_tw.TargetingWindow)
    _tw.TargetingWindow._set_debris_reason(bare, "nothing to show this to")
    _tw.TargetingWindow._set_debris_reason(bare, None)
