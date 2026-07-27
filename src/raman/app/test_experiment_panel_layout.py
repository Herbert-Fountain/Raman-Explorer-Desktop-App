"""The parameter form adapts its column count to the window it is in.

MEASURED on the operator's own 2000x1250 window before this: the form panel was 1532 px wide, its
sections 457 px, and the content 1108 px tall and SCROLLING — roughly 70% of the panel empty while
they scrolled past the bottom of a window with room to spare. A narrow tall column inside a wide
short space.
"""
import pytest
from qtpy.QtWidgets import QApplication, QGroupBox, QLabel

from raman.app.experiment_panel import _SectionFlow, _FORM_MAX_W


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _sections(n=6, h=120):
    """Sections with a REAL layout, so sizeHint() is meaningful — a bare QGroupBox reports -1."""
    from qtpy.QtWidgets import QVBoxLayout
    out = []
    for i in range(n):
        b = QGroupBox(f"S{i}")
        v = QVBoxLayout(b)
        v.addWidget(QLabel("x" * 46))
        b.setFixedHeight(h + 20 * (i % 3))          # deliberately uneven, like the real sections
        out.append(b)
    return out


def _shown(flow):
    """Deliver resize events without putting a window on screen: a widget that has never been shown
    does not receive them, and the reflow is driven by resizeEvent."""
    from qtpy.QtCore import Qt
    flow.setAttribute(Qt.WA_DontShowOnScreen, True)
    flow.show()
    return flow


def _columns_used(flow):
    """How many distinct x positions the sections occupy."""
    return len({s.pos().x() for s in flow._sections})


def test_a_narrow_window_keeps_the_single_column(_app):
    """A laptop must behave exactly as before — one column, nothing reflowed."""
    flow = _shown(_SectionFlow(_sections()))
    flow.resize(500, 900)
    _app.processEvents()
    assert flow._cols == 1


def test_a_wide_window_uses_more_than_one_column(_app):
    """THE fix. At the operator's width the form must stop being a single tall scrolling column."""
    flow = _shown(_SectionFlow(_sections()))
    flow.resize(1532, 1110)                          # the measured panel size
    _app.processEvents()
    assert flow._cols >= 2, "still one column on a 1532 px panel"


def test_widening_and_narrowing_returns_to_the_same_layout(_app):
    """Resizing is not one-way: dragging a window narrow again must give the single column back, and
    must not lose or duplicate a section on the way."""
    secs = _sections()
    flow = _shown(_SectionFlow(secs))
    for w in (1532, 500, 1532, 500):
        flow.resize(w, 1110)
        _app.processEvents()
    assert flow._cols == 1
    assert set(flow._sections) == set(secs)
    for s in secs:
        assert s.parent() is not None, "a section was orphaned by a reflow"


def test_every_section_is_still_shown_after_a_reflow(_app):
    """Tearing the layout down to rebuild it must not drop one."""
    secs = _sections(n=6)
    flow = _shown(_SectionFlow(secs))
    flow.resize(1532, 1110)
    _app.processEvents()
    placed = []
    for i in range(flow._hbox.count()):
        sub = flow._hbox.itemAt(i).layout()
        if sub is None:
            continue
        placed += [sub.itemAt(j).widget() for j in range(sub.count())
                   if sub.itemAt(j).widget() is not None]
    assert len(placed) == len(secs), f"{len(placed)} of {len(secs)} sections placed"


def test_columns_are_balanced_rather_than_one_running_long(_app):
    """Sections go to the shortest column so far; otherwise a filled first column beside an empty
    second is the same wasted space in a new shape.

    Checks the column COUNT first. An earlier version only compared group sizes, so packing every
    section into column 0 gave a single group, a spread of 0, and a pass — it could not fail on the
    very thing it was written for.
    """
    secs = _sections(n=6)
    flow = _shown(_SectionFlow(secs))
    flow.resize(1532, 1110)
    _app.processEvents()
    per_col = {}
    for s in secs:
        per_col.setdefault(s.pos().x(), []).append(s)
    assert len(per_col) == flow._cols, (
        f"sections occupy {len(per_col)} column(s) but the layout claims {flow._cols}")
    counts = sorted(len(v) for v in per_col.values())
    assert counts[-1] - counts[0] <= 1, f"columns are lopsided: {counts}"


def test_a_section_with_no_layout_yet_does_not_produce_cramped_columns(_app):
    """A widget that has not been laid out reports ``sizeHint().width() == -1``. Unclamped, that
    divisor makes every section its own column — six here — each far narrower than a form field can
    be read in. The section count already caps the absurd case; the floor is what keeps the columns
    WIDE ENOUGH, so the bound to check is the one the floor implies, not the section count."""
    from qtpy.QtWidgets import QGroupBox as _GB
    from raman.app.experiment_panel import _COL_MIN_W, _COL_GAP
    bare = [_GB(f"S{i}") for i in range(6)]          # deliberately no layout -> sizeHint -1
    flow = _SectionFlow(bare)
    n = flow._fits(1532)
    ceiling = (1532 + _COL_GAP) // (_COL_MIN_W + _COL_GAP)
    assert 1 <= n <= ceiling, (
        f"a -1 size hint produced {n} columns; at the {_COL_MIN_W}px floor only {ceiling} fit")


def test_a_section_never_exceeds_the_readable_width(_app):
    """The cap is what keeps labels next to their inputs instead of marooned across a wide monitor."""
    flow = _shown(_SectionFlow(_sections()))
    flow.resize(3000, 1110)
    _app.processEvents()
    for s in flow._sections:
        assert s.maximumWidth() <= _FORM_MAX_W
