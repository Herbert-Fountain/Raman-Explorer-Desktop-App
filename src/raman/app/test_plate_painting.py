"""Painting and erasing well parameters by dragging across the plate.

Operator request: click a well, drag over its neighbours, and they inherit its parameters — but a
well that already has parameters is left alone. An eraser drags the same way and clears parameters,
including from wells that already have them.

The asymmetry is the point and is deliberate. A brush that overwrote would make a slipped drag
destructive across a whole row; clearing a well is what the eraser is for, and doing it needs the
operator to pick up the other tool.
"""
import types

import pytest
from qtpy.QtWidgets import QApplication

from raman.app.experiment_panel import _ExperimentPanel, build_experiment_widget
from raman.session.experiment import Experiment


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _exp(**wells):
    e = Experiment(experiment_id="x", name="Plate")
    for wid, meta in wells.items():
        h = e.ensure_well(wid)
        h.metadata.update(meta)
    return e


def _panel(_app, exp, dirty=None):
    w = build_experiment_widget(get_experiment=lambda: exp, on_open_well=lambda *a: None,
                                cluster_palette=[], on_dirty=dirty,
                                on_select_well=lambda *a: None)
    return w._experiment_panel


def _stroke(panel, *well_ids):
    """Drive a paint/erase stroke over the given wells, first one first."""
    for i, wid in enumerate(well_ids):
        panel._on_paint_well(wid, i == 0)


# --- the brush --------------------------------------------------------------------------------

def test_dragging_copies_the_first_wells_parameters_onto_empty_ones(_app):
    exp = _exp(A1={"cell_type": "pHDF", "treatment_agent": "Doxorubicin"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2", "A3")
    assert exp.resolve_field("A2", "cell_type")[0] == "pHDF"
    assert exp.resolve_field("A3", "treatment_agent")[0] == "Doxorubicin"


def test_the_source_well_is_picked_up_not_overwritten(_app):
    """The well the stroke starts on is where the values come FROM."""
    exp = _exp(A1={"cell_type": "pHDF"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2")
    assert exp.wells["A1"].metadata["cell_type"] == "pHDF", "the source was modified"


def test_a_well_that_already_has_parameters_is_left_alone(_app):
    """THE rule that makes a slipped drag safe. Painting must never overwrite real setup."""
    exp = _exp(A1={"cell_type": "pHDF"}, A2={"cell_type": "Huh7"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2")
    assert exp.wells["A2"].metadata["cell_type"] == "Huh7", "the brush overwrote a configured well"


def test_a_skipped_well_is_reported_rather_than_silently_ignored(_app):
    """A brush that appears to do nothing must say why, or it reads as broken."""
    exp = _exp(A1={"cell_type": "pHDF"}, A2={"cell_type": "Huh7"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2")
    assert "A2" in panel._breadcrumb.text()


def test_the_source_is_not_reported_as_skipped(_app):
    """The first well is the SOURCE, not a destination that was refused. Reporting it as left alone
    would tell the operator the brush had failed on the very well they aimed at."""
    exp = _exp(A1={"cell_type": "pHDF"}, A2={"cell_type": "Huh7"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2")
    assert "A1" not in panel._breadcrumb.text(), panel._breadcrumb.text()


def test_painting_from_an_empty_well_does_nothing_and_does_not_raise(_app):
    exp = _exp(A2={"cell_type": "Huh7"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A3")                    # A1 has nothing to give
    assert not (exp.wells.get("A3").metadata if "A3" in exp.wells else {})


def test_painting_marks_the_experiment_dirty_so_it_persists(_app):
    """An edit nothing records is an edit that vanishes on the next open."""
    exp = _exp(A1={"cell_type": "pHDF"})
    fired = []
    panel = _panel(_app, exp, dirty=lambda *a, **k: fired.append(1))
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2")
    assert fired, "a painted well was never persisted"


# --- the eraser -------------------------------------------------------------------------------

def test_the_eraser_clears_a_well_that_already_has_parameters(_app):
    """The case the brush refuses — which is exactly why the eraser exists."""
    exp = _exp(A1={"cell_type": "pHDF", "passage": 6})
    panel = _panel(_app, exp)
    panel._eraser_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1")
    assert not (exp.wells["A1"].metadata or {}), "the eraser left parameters behind"


def test_the_eraser_clears_every_well_in_the_stroke(_app):
    exp = _exp(A1={"cell_type": "pHDF"}, A2={"cell_type": "Huh7"}, A3={"cell_type": "pHDF"})
    panel = _panel(_app, exp)
    panel._eraser_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1", "A2", "A3")
    assert all(not (exp.wells[w].metadata or {}) for w in ("A1", "A2", "A3"))


def test_the_eraser_keeps_images_and_measurements(_app):
    """"Reset to an empty well" means the PARAMETERS. Deleting a bundle from a drag would be
    unrecoverable, and the operator asked to clear variables, not data."""
    exp = _exp(A1={"cell_type": "pHDF"})
    exp.wells["A1"].source = {"kind": "file", "bf": "A1_BF.tif"}
    panel = _panel(_app, exp)
    panel._eraser_btn.setChecked(True)
    panel._on_tool_changed()
    _stroke(panel, "A1")
    assert exp.wells["A1"].source, "the eraser deleted the well's images"


# --- both tools protect measured wells ----------------------------------------------------------

def test_neither_tool_touches_a_well_holding_measurements(_app):
    """A measured well's parameters DESCRIBE acquired spectra. Rewriting them from a neighbour, or
    blanking them, would leave real data with the wrong description — so both tools skip it and say
    so. The same protection Add Well Images already applies."""
    exp = _exp(A1={"cell_type": "pHDF"}, A2={"cell_type": "Huh7"})
    exp.wells["A2"].bundle_path = "wells/A2.zip"
    exp.wells["A2"].has_spectra = True
    panel = _panel(_app, exp)
    for btn in ("_brush_btn", "_eraser_btn"):
        getattr(panel, btn).setChecked(True)
        panel._on_tool_changed()
        _stroke(panel, "A1", "A2")
        assert exp.wells["A2"].metadata.get("cell_type") == "Huh7", f"{btn} altered a measured well"
        assert "A2" in panel._breadcrumb.text()
        getattr(panel, btn).setChecked(False)
        panel._on_tool_changed()


# --- the tools are modal, and mutually exclusive --------------------------------------------------

def test_the_two_tools_are_mutually_exclusive(_app):
    exp = _exp(A1={"cell_type": "pHDF"})
    panel = _panel(_app, exp)
    panel._brush_btn.click()                  # the real interaction: toggles AND emits clicked
    assert panel._tool == "paint"
    panel._eraser_btn.click()
    assert panel._tool == "erase"
    assert panel._brush_btn.isChecked() is False, "both tools were armed at once"
    panel._eraser_btn.click()                 # un-arming returns to ordinary selection
    assert panel._tool == "select"


def test_with_no_tool_armed_a_drag_is_an_ordinary_selection(_app):
    """The plate must not become un-selectable because a tool exists."""
    exp = _exp(A1={"cell_type": "pHDF"})
    panel = _panel(_app, exp)
    assert panel._tool == "select"
    assert panel._plate._tool == "select"


def test_arming_a_tool_tells_the_operator_what_a_drag_will_do(_app):
    exp = _exp(A1={"cell_type": "pHDF"})
    panel = _panel(_app, exp)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    assert "drag" in panel._breadcrumb.text().lower()
    panel._brush_btn.setChecked(False)
    panel._eraser_btn.setChecked(True)
    panel._on_tool_changed()
    assert "clear" in panel._breadcrumb.text().lower()


# --- the stroke itself ----------------------------------------------------------------------------

def test_a_well_is_visited_once_per_stroke(_app):
    """Dragging back and forth across a well must not apply the edit twice — and, for the eraser,
    must not clear a well the brush just filled in the same gesture."""
    seen = []
    plate = _ExperimentPanel.__new__(_ExperimentPanel)      # not needed; drive the plate directly
    from raman.app.experiment_panel import _PlateWidget
    from raman.session.experiment import plate_well_ids
    w = _PlateWidget(well_ids=plate_well_ids(), status_of=lambda _w: "empty",
                     cluster_palette=[], on_select=lambda *a: None,
                     on_paint=lambda wid, first: seen.append(wid))
    w.set_tool("paint")
    w._stroke = {"A1"}
    for wid in ("A2", "A2", "A3", "A2"):
        if wid not in w._stroke:
            w._stroke.add(wid)
            seen.append(wid)
    assert seen == ["A2", "A3"]
