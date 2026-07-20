"""Headless tests for the Experiment tab panel (Phase-2 Task 2).

Built offscreen (conftest sets QT_QPA_PLATFORM=offscreen) with a FAKE in-memory `Experiment`
container and injected callbacks — no napari, no real session, no windows. This exercises the panel's
wiring: the 24-well plate glyphs, the cascade metadata inspector, the acquired-count progress line, and
the Open-button enable/disable rule (`swap_active` raises for a well with no bundle, so the button that
would trigger it must be disabled there).

The class names `_ExperimentPanel` / `_PlateWidget` are load-bearing: the a11y GUI tree golden keys on
the widget class ``__name__``, so this test pins them explicitly.
"""
import pytest
from qtpy.QtWidgets import QApplication, QWidget

from raman.app import experiment_panel as ep
from raman.session.experiment import (
    WellHandle,
    new_experiment,
    plate_well_ids,
)

# Injected status palette: index 0 = empty, 1 = configured, 2 = acquired (RGBA, 0-255).
PALETTE = [(80, 80, 80, 255), (66, 135, 245, 255), (46, 204, 113, 255)]


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _fake_exp():
    """A 3-well fake: A1 acquired (bundle + metadata), B2 configured (metadata only), C3 empty."""
    e = new_experiment(name="Fake", experiment_id="testexp")
    e.add_well(WellHandle("A1", bundle_path="/x.zip", metadata={"cell_type": "Huh7"}))
    e.add_well(WellHandle("B2", metadata={"cell_type": "pHDF"}))
    e.add_well(WellHandle("C3"))
    e.set_active("A1")
    return e


def _panel(exp=None, on_open=None):
    exp = exp if exp is not None else _fake_exp()
    return ep._ExperimentPanel(
        get_experiment=lambda: exp,
        on_open_well=(on_open if on_open is not None else (lambda _w: None)),
        cluster_palette=PALETTE,
    )


def test_root_builds(_app):
    panel = _panel()
    assert panel.root is not None
    assert isinstance(panel.root, QWidget)


def test_class_names_are_stable(_app):
    # a11y golden keys on the widget class __name__ — keep these exact.
    panel = _panel()
    assert type(panel).__name__ == "_ExperimentPanel"
    assert type(panel._plate).__name__ == "_PlateWidget"


def test_plate_has_24_wells_with_right_ids(_app):
    panel = _panel()
    ids = list(panel._plate.well_ids)
    assert len(ids) == 24
    assert set(ids) == set(plate_well_ids())
    # Row-major A1..D6.
    assert ids[0] == "A1"
    assert ids[-1] == "D6"


def test_progress_counts_acquired_wells(_app):
    # Only A1 has a bundle_path -> exactly one acquired well of the 24.
    panel = _panel()
    assert "Acquired 1 of 24" in panel._progress_lbl.text()


def test_selecting_a_well_shows_its_metadata_and_source(_app):
    panel = _panel()
    panel._plate.select("A1")
    snap = panel.inspector_snapshot()
    # Cascade inspector shows "value · source" for the well's fields.
    joined = " || ".join(f"{k} = {v}" for k, v in snap.items())
    assert "Huh7" in joined
    assert "well" in joined          # source tag for a well-level override
    # And a different well's metadata shows through when re-selected.
    panel._plate.select("B2")
    snap2 = panel.inspector_snapshot()
    assert "pHDF" in " ".join(snap2.values())


def test_open_button_enabled_only_for_acquired_wells(_app):
    panel = _panel()
    # Acquired well -> enabled, with the well id in the label.
    panel._plate.select("A1")
    assert panel._open_btn.isEnabled() is True
    assert "A1" in panel._open_btn.text()
    # Configured (no bundle) -> disabled (swap_active would raise).
    panel._plate.select("B2")
    assert panel._open_btn.isEnabled() is False
    # Empty well -> disabled.
    panel._plate.select("C3")
    assert panel._open_btn.isEnabled() is False


def test_open_button_calls_on_open_well_with_selected_id(_app):
    opened = []
    panel = _panel(on_open=opened.append)
    panel._plate.select("A1")
    panel._open_btn.click()
    assert opened == ["A1"]


def test_open_disabled_button_does_not_fire(_app):
    opened = []
    panel = _panel(on_open=opened.append)
    panel._plate.select("B2")            # not acquired -> disabled
    panel._open_btn.click()              # a disabled QPushButton swallows the click
    assert opened == []


def test_build_experiment_widget_returns_a_root_qwidget(_app):
    exp = _fake_exp()
    w = ep.build_experiment_widget(
        get_experiment=lambda: exp,
        on_open_well=lambda _w: None,
        cluster_palette=PALETTE,
    )
    assert isinstance(w, QWidget)


def test_wells_are_coloured_by_status(_app):
    # Wells are painted by STATUS (from the purpose-built status palette), not the injected cluster
    # palette: an acquired, a configured, and an empty well must all differ.
    panel = _panel()
    acquired_c = panel._plate.color_for("A1")   # A1 has a bundle -> acquired
    configured_c = panel._plate.color_for("B2")  # B2 has metadata only -> configured
    empty_c = panel._plate.color_for("C3")       # C3 present but bare -> empty
    assert acquired_c != empty_c
    assert configured_c != empty_c
    assert acquired_c != configured_c
    # A plate cell never added to the container reads as empty, matching C3's empty colour.
    assert panel._plate.color_for("D6") == empty_c


def test_status_legend_is_present(_app):
    panel = _panel()
    assert panel._legend is not None
    entries = panel.legend_entries()
    labels = [text for text, _rgba in entries]
    assert labels == ["Empty", "Configured", "Acquired"]
    # Each legend swatch colour matches the plate's status colour for that status.
    by_label = {text: rgba for text, rgba in entries}
    assert by_label["Acquired"] == tuple(panel._plate.color_for("A1"))
    assert by_label["Configured"] == tuple(panel._plate.color_for("B2"))
    assert by_label["Empty"] == tuple(panel._plate.color_for("C3"))


def test_plate_background_is_transparent(_app):
    # setBackground(None) leaves the GraphicsView background transparent so the plate blends into the tab.
    panel = _panel()
    assert panel._plate._background is None


def test_open_button_is_primary_when_enabled_and_helper_text_when_not(_app):
    panel = _panel()
    panel._plate.select("A1")            # acquired -> enabled + primary accent styling
    assert panel._open_btn.isEnabled() is True
    assert panel._open_btn.styleSheet() != ""
    panel._plate.select("C3")            # empty -> disabled + a "why" helper label
    assert panel._open_btn.isEnabled() is False
    assert "acquired" in panel._open_btn.text().lower()
    assert panel._open_btn.styleSheet() == ""


def test_bundle_row_shows_filename_not_full_path(_app):
    exp = new_experiment(name="F", experiment_id="e")
    exp.add_well(WellHandle("A1", bundle_path="/some/long/abs/path/session_A1.zip"))
    exp.set_active("A1")
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    snap = panel.inspector_snapshot()
    # The Bundle row shows just the filename; the full path lives in the tooltip, not the visible text.
    assert snap.get("Bundle:") == "session_A1.zip"
    assert "/some/long/abs/path" not in " ".join(snap.values())
