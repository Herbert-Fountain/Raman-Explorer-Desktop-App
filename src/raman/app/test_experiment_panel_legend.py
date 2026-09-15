"""The plate legend is REBUILT, and the run it replaces has to leave the strip.

``_ExperimentPanel._set_legend`` empties its layout and refills it, and a Qt layout is not an owner:
``takeAt`` hands back the item, the widget stays a CHILD of the legend container, stays
``isVisibleTo`` it, and keeps painting at the geometry it last had. ``deleteLater`` does not change
that until the event loop next spins, which is one repaint too late. Measured before the fix: an
orphaned blue swatch sat at the far LEFT of the legend strip, outside the centred pair, in every full
screenshot of the Experiment window.

So the assertions here are on the CONTAINER'S SURVIVING CHILDREN, not on the layout count. The layout
is exactly what the orphan has already left; counting it would agree with the model by construction
and pass over the bug it is supposed to catch. Distinct labels per run, so a leftover cannot be
mistaken for a current entry.

The event loop is deliberately NOT spun in these tests. What is checked is the state the operator
sees at the moment of the swap, which is the moment the orphan is on screen.
"""
import pytest
from qtpy.QtWidgets import QApplication, QLabel

from raman.app import experiment_panel as ep
from raman.session.experiment import WellHandle, new_experiment

PALETTE = [(31, 119, 180), (255, 127, 14), (44, 160, 44)]

RED = (200, 30, 30, 255)
GREEN = (30, 200, 30, 255)
BLUE = (30, 30, 200, 255)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _panel():
    exp = new_experiment(name="Legend plate", experiment_id="lg001")
    exp.add_well(WellHandle("A1", metadata={"cell_type": "Huh7"}))
    exp.add_well(WellHandle("B2", metadata={"cell_type": "pHDF"}))
    exp.set_active("A1")
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=PALETTE), exp


def _texts(panel):
    """Every non-empty label text still parented to the legend container.

    Read off the children rather than off the layout, and rather than off ``legend_entries()`` — both
    of those are the bookkeeping, and an orphan is by definition the thing the bookkeeping forgot.
    """
    return [w.text() for w in panel._legend.findChildren(QLabel) if w.text()]


def _swatches(panel):
    """The coloured squares: labels with no text, which is how ``_set_legend`` draws a swatch."""
    return [w for w in panel._legend.findChildren(QLabel) if not w.text()]


def test_a_replaced_legend_leaves_no_label_behind_on_the_strip(_app):
    """The bug, stated as the operator saw it: a swatch from a legend that is no longer shown, still
    a child of the strip and still painted at its old x."""
    panel, _exp = _panel()
    panel._set_legend([("Alpha", RED), ("Beta", GREEN), ("Gamma", BLUE)])
    assert _texts(panel) == ["Alpha", "Beta", "Gamma"]

    panel._set_legend([("Delta", RED)])
    assert _texts(panel) == ["Delta"], "a label from the previous legend is still on the strip"
    assert len(_swatches(panel)) == 1, "a swatch from the previous legend is still on the strip"


def test_nothing_survives_a_legend_that_goes_empty(_app):
    """The extreme case, and the one the screenshot showed: the colour-by mode changes to one with
    fewer keys and the strip has to shed the difference rather than keep it at the far left."""
    panel, _exp = _panel()
    panel._set_legend([("Alpha", RED), ("Beta", GREEN)])
    panel._set_legend([])
    assert _texts(panel) == []
    assert _swatches(panel) == []


def test_a_heading_entry_does_not_survive_the_next_legend_either(_app):
    """A concentration legend draws a swatchless HEADING (rgba None). It takes the same path out."""
    panel, _exp = _panel()
    panel._set_legend([("Doxorubicin", None), ("100", RED), ("500", GREEN)])
    assert "Doxorubicin" in _texts(panel)
    panel._set_legend([("Imaged", BLUE)])
    assert _texts(panel) == ["Imaged"]


def test_every_surviving_child_is_one_the_current_legend_put_there(_app):
    """Stated as an invariant rather than as a count, so it holds however many entries there are.

    ``isVisibleTo`` rather than ``isVisible``: a panel that was never put on screen reports every
    widget invisible, and the check would pass over an orphan by accident.
    """
    panel, _exp = _panel()
    for entries in ([("Alpha", RED), ("Beta", GREEN), ("Gamma", BLUE)],
                    [("Delta", RED), ("Epsilon", GREEN)],
                    [("Zeta", BLUE)]):
        panel._set_legend(entries)
        expected = [text for text, _rgba in entries]
        assert _texts(panel) == expected, entries
        assert all(w.isVisibleTo(panel._legend) for w in _swatches(panel))
        assert len(_swatches(panel)) == sum(1 for _t, rgba in entries if rgba is not None)


def test_switching_what_the_plate_is_coloured_by_does_not_stack_two_legends(_app):
    """Through the operator's own control rather than through ``_set_legend`` directly. This is the
    path the screenshot was taken on: the colour-by selector rebuilds the legend on every change.
    """
    panel, _exp = _panel()
    status_labels = [t for t, _rgba in panel.legend_entries()]
    assert status_labels, "the status legend is empty, so this test proves nothing"

    index = panel._color_combo.findData("cell_type")
    assert index >= 0, "the plate cannot be coloured by cell type"
    panel._color_combo.setCurrentIndex(index)

    drawn = _texts(panel)
    assert "Huh7" in drawn and "pHDF" in drawn, drawn
    assert drawn == [t for t, _rgba in panel.legend_entries()], (
        "the strip is drawing labels the legend no longer lists")
    left_over = sorted(set(status_labels) & set(drawn))
    assert left_over == [], f"{left_over} is left over from the status legend"
