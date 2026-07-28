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


# --- "does this well carry fluorescence yet?" -----------------------------------------------------
#
# The question that decides whether a well can join a cross-well gate, and it is NOT the same question
# as the status ladder: a well can be fully acquired with no readouts computed, and can carry readouts
# long before it is measured on the Raman. So it is a colour-by variable, not a fifth rung.

def _exp_with(view_paths):
    import types
    wells = {wid: types.SimpleNamespace(view_path=p) for wid, p in view_paths.items()}
    return types.SimpleNamespace(wells=wells)


def _panel_for(exp):
    import types
    from raman.app.experiment_panel import _ExperimentPanel
    p = types.SimpleNamespace()
    p._get_experiment = lambda: exp
    p._fl_measured_of = types.MethodType(_ExperimentPanel._fl_measured_of, p)
    return p


def test_a_well_with_readings_reads_measured(_app, tmp_path):
    import numpy as np
    from raman.session.well_view import write_view_record
    p = write_view_record({"bf_img": np.zeros((20, 20), np.uint16),
                           "mosaic_cells": [{"id": 1, "fl": {"0": 10.0}}]},
                          str(tmp_path / "A1.npz"), well_id="A1")
    assert _panel_for(_exp_with({"A1": p}))._fl_measured_of("A1") == "measured"


def test_a_segmented_well_with_no_readings_is_distinguished_from_an_unsegmented_one(_app, tmp_path):
    """'No readings yet' is a to-do; 'no cells' is a different to-do. Painting them the same colour
    would send the operator to the wrong tool."""
    import numpy as np
    from raman.session.well_view import write_view_record
    bare = write_view_record({"bf_img": np.zeros((20, 20), np.uint16),
                              "mosaic_cells": [{"id": 1, "fl": None}]},
                             str(tmp_path / "A1.npz"), well_id="A1")
    empty = write_view_record({"bf_img": np.zeros((20, 20), np.uint16), "mosaic_cells": []},
                              str(tmp_path / "A2.npz"), well_id="A2")
    panel = _panel_for(_exp_with({"A1": bare, "A2": empty}))
    assert panel._fl_measured_of("A1") == "none"
    assert panel._fl_measured_of("A2") == "no cells"


def test_a_well_that_was_never_saved_reads_no_record(_app, tmp_path):
    panel = _panel_for(_exp_with({"A1": str(tmp_path / "missing.npz")}))
    assert panel._fl_measured_of("A1") == "no record"
    assert _panel_for(_exp_with({}))._fl_measured_of("D6") == "no record"


def test_the_option_is_offered_and_every_state_has_a_colour():
    """A state with no colour would fall through to the generic 'missing' grey and be
    indistinguishable from a well that was never saved."""
    from raman.app.experiment_panel import (_FL_MEASURED_KEY, _FL_MEASURED_COLORS,
                                            _FL_MEASURED_LEGEND)
    assert _FL_MEASURED_KEY.startswith("__"), "must not collide with a metadata field key"
    for state, _text in _FL_MEASURED_LEGEND:
        assert state in _FL_MEASURED_COLORS
    assert len(set(_FL_MEASURED_COLORS.values())) == len(_FL_MEASURED_COLORS), "duplicate colours"


# --- the concentration legend ----------------------------------------------------------------------
#
# Operator feedback: colouring by concentration showed only the minimum and maximum, in ascending
# order, with the unit spelled out and no indication of WHICH drug. On a plate carrying 0, 250 and 500
# nM that left the middle dose with a colour and no name, and put 0 at the top of the legend while the
# plate showed 500 in its top-left corner.

def _conc_panel(_app, doses, agent="Doxorubicin"):
    from raman.app.experiment_panel import build_experiment_widget
    from raman.session.experiment import Experiment
    exp = Experiment(experiment_id="x", name="Plate")
    for wid, dose in doses.items():
        h = exp.ensure_well(wid)
        h.metadata["concentration"] = dose
        h.metadata["concentration_unit"] = "nM"
        if agent:
            h.metadata["treatment_agent"] = agent
    w = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda *a: None,
                                cluster_palette=[], on_dirty=None, on_select_well=lambda *a: None)
    panel = w._experiment_panel
    panel._color_by = "concentration"
    panel._apply_color_by()
    return panel


def test_every_distinct_concentration_gets_its_own_entry(_app):
    """A min/max key leaves every level in between unlabelled."""
    panel = _conc_panel(_app, {"A1": 500.0, "A2": 250.0, "A3": 0.0})
    labels = [t for t, _c in panel.legend_entries()]
    assert "500 nM" in labels and "250 nM" in labels and "0 nM" in labels


def test_the_unit_is_the_abbreviation_the_operator_typed(_app):
    """"nanomolar" is longer without being clearer, and expanding units by table is where a 1000x
    mislabel comes from — micromolar is µM, not mM."""
    panel = _conc_panel(_app, {"A1": 500.0})
    assert any(t == "500 nM" for t, _c in panel.legend_entries())
    assert not any("nanomolar" in t for t, _c in panel.legend_entries())


def test_the_legend_is_ordered_the_way_the_plate_reads(_app):
    """The legend is read against the plate beside it. Ascending order put 0 first while the plate
    showed 500 top-left, so the eye had to invert one to match the other."""
    panel = _conc_panel(_app, {"A1": 500.0, "A2": 250.0, "A3": 0.0})
    labels = [t for t, _c in panel.legend_entries() if t.endswith("nM")]
    assert labels == ["500 nM", "250 nM", "0 nM"], labels


def test_the_drug_heads_the_legend_when_the_plate_agrees_on_one(_app):
    """"500 nM" does not say of what."""
    panel = _conc_panel(_app, {"A1": 500.0, "A2": 0.0})
    assert panel.legend_entries()[0][0] == "Doxorubicin"


def test_no_drug_heading_when_the_plate_carries_more_than_one(_app):
    """Captioning half the wells with the wrong agent is worse than no caption."""
    from raman.session.experiment import Experiment
    from raman.app.experiment_panel import build_experiment_widget
    exp = Experiment(experiment_id="x", name="Plate")
    for wid, agent in (("A1", "Doxorubicin"), ("A2", "Staurosporine")):
        h = exp.ensure_well(wid)
        h.metadata.update({"concentration": 100.0, "concentration_unit": "nM",
                           "treatment_agent": agent})
    w = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda *a: None,
                                cluster_palette=[], on_dirty=None, on_select_well=lambda *a: None)
    panel = w._experiment_panel
    panel._color_by = "concentration"
    panel._apply_color_by()
    assert not any(t in ("Doxorubicin", "Staurosporine") for t, _c in panel.legend_entries())
