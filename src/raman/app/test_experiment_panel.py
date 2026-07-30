"""Headless tests for the Experiment tab panel (Phase-2 Task 2).

Built offscreen (conftest sets QT_QPA_PLATFORM=offscreen) with a FAKE in-memory `Experiment`
container and injected callbacks — no napari, no real session, no windows. This exercises the panel's
wiring: the 24-well plate glyphs, the cascade metadata inspector, the acquired-count progress line, and
the Open-button enable/disable rule (`swap_active` raises for a well with no bundle, so the button that
would trigger it must be disabled there).

The class names `_ExperimentPanel` / `_PlateWidget` are load-bearing: the a11y GUI tree golden keys on
the widget class ``__name__``, so this test pins them explicitly.
"""
import numpy as np
import pytest
from qtpy.QtCore import Qt
from qtpy.QtTest import QTest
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


def _assert_names_a_live_file_menu_route(text):
    """A refusal must tell the operator what to do INSTEAD, and name a route that exists.

    Asserted against ``napari_explorer.FILE_MENU_ENTRIES`` rather than against a hard-coded label,
    because the previous spelling of these two messages ("File ▸ New Experiment") outlived the entry
    it named: the assertions here were written with the literal and went on passing while the
    instruction had become impossible to follow.
    """
    from raman.app.napari_explorer import FILE_MENU_ENTRIES
    lowered = str(text).lower()
    assert "file" in lowered, text
    assert any(entry.lower() in lowered for entry in FILE_MENU_ENTRIES), (
        f"{text!r} names no File-menu entry; the menu is {list(FILE_MENU_ENTRIES)}")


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


def _plate(on_select=None, on_open=None, status_of=None):
    """A bare ``_PlateWidget`` shown offscreen at a fixed size so its geometry (well centres) is real —
    used to exercise click hit-testing directly on the custom-painted widget."""
    w = ep._PlateWidget(
        well_ids=plate_well_ids(),
        status_of=(status_of if status_of is not None else (lambda _wid: "empty")),
        cluster_palette=PALETTE,
        on_select=(on_select if on_select is not None else (lambda _w: None)),
        on_open=on_open,
    )
    w.resize(520, 340)
    w.show()
    return w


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


def test_the_legend_names_only_the_states_the_plate_is_actually_in(_app):
    """Replaces a test of the counted "Acquired 1 of 24" line, removed on operator request: the plate
    already says the same thing in colour, so the line was restating what was visible.

    What survives is the question that line answered — can the operator tell what is on the plate —
    now answered by the legend, which names a state only when some well is in it."""
    panel = _panel()
    labels = [text for text, _rgba in panel.legend_entries()]
    present = {panel._get_experiment().well_status_of(w) for w in plate_well_ids()}
    assert ("Raman Acquired" in labels) is ("acquired" in present)
    assert ("Empty" in labels) is ("empty" in present)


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


def test_opening_a_well_still_works_without_the_button(_app):
    """The Open-in-Targeting button is gone on operator request — selecting a well and switching to
    the Targeting Setup tab does the same thing, so the button was a second route to one place. The
    remaining route, double-clicking a well, must still open it."""
    opened = []
    panel = _panel(on_open=opened.append)
    panel._maybe_open("A1")
    assert opened == ["A1"]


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
    """The legend still keys the plate's colours — but only for states some well is in. A legend
    entry for a state nothing on the plate has is not a key, it is clutter.

    'Imaged' sits between Configured and Acquired: a well holds images for the whole interval between
    setup and measurement, and the legend has to name that state for the plate to be read.
    """
    panel = _panel()
    assert panel._legend is not None
    entries = panel.legend_entries()
    labels = [text for text, _rgba in entries]
    present = {panel._get_experiment().well_status_of(w) for w in plate_well_ids()}
    assert labels, "the legend went empty"
    assert set(labels) <= {"Empty", "Configured", "Imaged", "Raman Acquired"}
    # Order is preserved, and only present states appear.
    assert labels == [t for st, t in
                      (("empty", "Empty"), ("configured", "Configured"),
                       ("imaged", "Imaged"), ("acquired", "Raman Acquired")) if st in present]
    # Each legend swatch colour still matches the plate's status colour for that status.
    by_label = {text: rgba for text, rgba in entries}
    if "Raman Acquired" in by_label:
        assert by_label["Raman Acquired"] == tuple(panel._plate.color_for("A1"))
    if "Empty" in by_label:
        assert by_label["Empty"] == tuple(panel._plate.color_for("C3"))


def test_select_sets_selected_and_fires_on_select(_app):
    # The programmatic/click selection API: .select() marks .selected and notifies on_select.
    fired = []
    w = _plate(on_select=fired.append)
    assert w.selected is None
    w.select("B2")
    assert w.selected == "B2"
    assert fired == ["B2"]


def test_well_center_hit_tests_back_to_the_same_well(_app):
    # The custom widget's geometry helpers agree: the centre pixel of a well hit-tests to that well, and
    # distinct wells have distinct centres.
    w = _plate()
    for wid in ("A1", "B2", "C3", "D6"):
        assert w._well_at(w._well_center(wid)) == wid
    assert w._well_center("A1") != w._well_center("D6")


def test_click_on_a_well_center_selects_it(_app):
    # A simulated left-click at a well's centre selects that well (hit-testing in mousePressEvent).
    fired = []
    w = _plate(on_select=fired.append)
    center = w._well_center("C3")
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, center)
    assert w.selected == "C3"
    assert fired[-1] == "C3"


def test_double_click_on_a_well_opens_it(_app):
    # A simulated double-click at a well's centre fires on_open with that well id.
    opened = []
    w = _plate(on_open=opened.append)
    center = w._well_center("A1")
    QTest.mouseDClick(w, Qt.LeftButton, Qt.NoModifier, center)
    assert opened == ["A1"]


def test_click_outside_any_well_does_not_select(_app):
    # A click in the plate margin (no well circle there) leaves the selection unchanged.
    from qtpy.QtCore import QPoint
    fired = []
    w = _plate(on_select=fired.append)
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, QPoint(1, 1))
    assert w.selected is None
    assert fired == []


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


# --- the parameter editor: typed entry with a cascade scope (P3) -----------------------------------

def test_editing_a_field_writes_a_well_override(_app):
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["treatment_agent"]
    wdg.setCurrentText("Doxorubicin")            # a categorical combo
    panel._on_field_edit("treatment_agent")
    assert exp.resolve_field("A1", "treatment_agent") == ("Doxorubicin", "well")
    assert panel._source_badges["treatment_agent"].text() == ""          # a well's own value: no badge


def test_editing_at_plate_scope_cascades_to_other_wells(_app):
    exp = new_experiment("x", experiment_id="e")
    exp.add_well(WellHandle("A1")); exp.add_well(WellHandle("B1")); exp.set_active("A1")
    panel = _panel(exp=exp)
    panel._scope_combo.setCurrentIndex(1)        # "Plate default (all 24)"
    assert panel._edit_scope == "plate"
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["cell_type"]
    wdg.setCurrentText("Huh7")
    panel._on_field_edit("cell_type")
    assert exp.plate_meta.get("cell_type") == "Huh7"
    assert exp.resolve_field("B1", "cell_type") == ("Huh7", "plate")   # cascaded to a well never edited


def test_the_badge_marks_inherited_values_and_stays_quiet_for_a_well_s_own(_app):
    """A per-well sheet is per-well, so a badge reading "well" on every row annotated nothing — the
    same word repeated down the whole form. Blank there on operator request; the provenance stays in
    the tooltip. What must NOT go quiet is a value inherited from the plate or a group, where editing
    overrides something SHARED — pinned in the plate/group tests below.
    """
    exp = _fake_exp()                            # A1 metadata {cell_type: Huh7}
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    assert panel._source_badges["cell_type"].text() == ""              # its own value → no badge
    assert "well" in panel._source_badges["cell_type"].toolTip().lower(), "provenance lost entirely"
    assert panel._source_badges["media"].text() == ""                  # unset → blank


def test_a_value_inherited_from_the_plate_still_shows_its_badge(_app):
    """The case the badge now EXISTS for, and which had no test until the "well" text was removed.

    A value the well did not set itself comes from the plate default, and editing it here creates a
    per-well override of something shared across all 24. That is worth a mark; a well's own value is
    not.
    """
    exp = _fake_exp()
    exp.plate_meta["media"] = "RPMI-1640"        # a plate default the well does not override
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    assert panel._field_inputs["media"][0].currentText() == "RPMI-1640"
    assert panel._source_badges["media"].text() == "plate", (
        "an inherited value is indistinguishable from the well's own")


def test_int_field_stores_a_number_and_configures_an_empty_well(_app):
    exp = _fake_exp()                            # C3 is empty
    panel = _panel(exp=exp)
    panel._plate.select("C3")
    wdg, _kind = panel._field_inputs["passage"]
    wdg.setText("7")
    panel._on_field_edit("passage")
    assert exp.well("C3").metadata.get("passage") == 7                  # stored as an int
    assert exp.well("C3").status == "configured"                       # empty → configured on first entry


def test_clearing_a_field_removes_it(_app):
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["cell_type"]
    wdg.setCurrentText("")                        # blank clears
    panel._on_field_edit("cell_type")
    assert "cell_type" not in exp.well("A1").metadata
    assert panel._source_badges["cell_type"].text() == ""   # cleared → unset → blank


def test_color_by_a_field_repaints_the_plate_and_relegends(_app):
    exp = _fake_exp()                            # A1 Huh7, B2 pHDF, C3 unset
    panel = _panel(exp=exp)
    idx = panel._color_combo.findData("cell_type")
    panel._color_combo.setCurrentIndex(idx)
    assert panel._color_by == "cell_type"
    labels = [t for t, _rgba in panel.legend_entries()]
    assert "Huh7" in labels and "pHDF" in labels and "(unset)" in labels
    assert panel._plate.color_for("A1") != panel._plate.color_for("B2")   # distinct hues per level


def test_invalid_numeric_entry_keeps_the_prior_value_not_clears_it(_app):
    """A non-empty unparseable numeric must NOT silently clear the field (the locale decimal-comma /
    Unicode-minus data-loss class): the prior value is kept and the widget reconciles back to it."""
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["passage"]
    wdg.setText("5"); panel._on_field_edit("passage")
    assert exp.resolve_field("A1", "passage")[0] == 5
    wdg.setText("abc"); panel._on_field_edit("passage")     # unparseable
    assert exp.resolve_field("A1", "passage")[0] == 5       # NOT cleared
    assert wdg.text() == "5"                                # reconciled back to the stored value


def test_decimal_comma_is_accepted_not_dropped(_app):
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["media_volume"]
    wdg.setText("1,5"); panel._on_field_edit("media_volume")  # European decimal comma
    assert exp.resolve_field("A1", "media_volume")[0] == 1.5


def test_plate_scope_shows_the_banner_and_edits_the_plate_default(_app):
    exp = _fake_exp()
    panel = _panel(exp=exp)
    assert panel._scope_banner.isHidden()                   # hidden in the default well scope
    panel._scope_combo.setCurrentIndex(1)                   # → Plate default (all 24)
    assert not panel._scope_banner.isHidden()               # the amber mode banner appears
    assert "Plate defaults" in panel._editor_heading.text()
    wdg, _kind = panel._field_inputs["media"]
    wdg.setCurrentText("DMEM"); panel._on_field_edit("media")
    assert exp.plate_meta.get("media") == "DMEM"
    assert panel._source_badges["media"].text() == "set"    # plate-mode badge, not 'well'/'plate'


def test_plate_scope_edit_does_not_shadow_a_well_override(_app):
    """The cascade-visibility trap guard: editing a plate default for a field that a well overrides must
    show the plate value while editing (never the shadowing override), and the well override still wins."""
    exp = _fake_exp()                                       # A1 has a well override cell_type=Huh7
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    panel._scope_combo.setCurrentIndex(1)                   # plate scope
    wdg, _kind = panel._field_inputs["cell_type"]
    assert wdg.currentText() == ""                          # shows the (unset) PLATE default, not 'Huh7'
    wdg.setCurrentText("pHDF"); panel._on_field_edit("cell_type")
    assert exp.plate_meta.get("cell_type") == "pHDF"
    assert wdg.currentText() == "pHDF"                      # input == stored plate value (no shadow flip)
    panel._scope_combo.setCurrentIndex(0)                   # back to well scope
    assert panel._field_inputs["cell_type"][0].currentText() == "Huh7"   # A1's own override still wins
    assert panel._source_badges["cell_type"].text() == ""                # its own value → no badge


def test_stain_is_categorical_and_selectable_in_color_by(_app):
    panel = _panel()
    assert panel._field_inputs["stain"][1] == "categorical"   # the primary label variable can group
    assert panel._color_combo.findData("stain") >= 0          # and shows up in Color-wells-by


def test_on_dirty_fires_when_a_field_is_edited(_app):
    exp = _fake_exp()
    fired = []
    panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                cluster_palette=PALETTE, on_dirty=lambda: fired.append(1))
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["media_volume"]
    wdg.setText("2")
    panel._on_field_edit("media_volume")
    assert fired                                  # the persistence hook fired
    assert exp.resolve_field("A1", "media_volume")[0] == 2.0


# --- plate multi-select + bulk edit (spec §7.5) ---------------------------------------------------

def test_ctrl_click_toggles_wells_in_the_selection_set(_app):
    panel = _panel()
    panel._plate.select("A1")                                     # plain single
    assert panel._plate.selected_wells == ["A1"]
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)   # Ctrl adds
    assert set(panel._plate.selected_wells) == {"A1", "B2"}
    assert panel._plate.selected == "B2"                         # primary follows the last click
    panel._plate._apply_click_selection("A1", ctrl=True, shift=False)   # Ctrl toggles A1 off
    assert panel._plate.selected_wells == ["B2"]


def test_plain_click_resets_a_multi_selection(_app):
    panel = _panel()
    panel._plate._apply_click_selection("A1", ctrl=False, shift=False)  # plain → {A1}
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)   # Ctrl-add → {A1, B2}
    assert len(panel._plate.selected_wells) == 2
    panel._plate._apply_click_selection("C3", ctrl=False, shift=False)  # a plain click clears the rest
    assert panel._plate.selected_wells == ["C3"]


def test_shift_click_selects_a_row_major_range(_app):
    panel = _panel()
    panel._plate.select("A1")                                     # anchor at A1 (index 0)
    panel._plate._apply_click_selection("A4", ctrl=False, shift=True)   # extend A1..A4
    assert panel._plate.selected_wells == ["A1", "A2", "A3", "A4"]
    assert panel._plate.selected == "A4"


def test_bulk_edit_applies_a_field_to_every_selected_well(_app):
    exp = new_experiment("x", experiment_id="e")
    for w in ("A1", "A2", "A3"):
        exp.add_well(WellHandle(w))
    exp.set_active("A1")
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A2", ctrl=True, shift=False)
    panel._plate._apply_click_selection("A3", ctrl=True, shift=False)
    assert len(panel._plate.selected_wells) == 3
    wdg, _kind = panel._field_inputs["cell_type"]
    wdg.setCurrentText("Huh7")
    panel._on_field_edit("cell_type")
    for w in ("A1", "A2", "A3"):
        assert exp.resolve_field(w, "cell_type") == ("Huh7", "well")   # applied to ALL three


def test_multi_selection_updates_heading_and_breadcrumb(_app):
    panel = _panel()
    panel._plate.select("A1")
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)
    assert "2 wells" in panel._editor_heading.text()
    assert "2 wells selected" in panel._breadcrumb.text()


def test_numeric_color_by_paints_a_gradient(_app):
    """A quantitative field colours the plate on a low→high ramp so a dose/passage gradient is visible;
    an unset well stays neutral grey."""
    exp = new_experiment("x", experiment_id="e")
    for w in ("A1", "A2", "A3"):
        exp.add_well(WellHandle(w))
    exp.set_active("A1")
    exp.set_field("A1", "concentration", 100.0, scope="well")   # low
    exp.set_field("A2", "concentration", 500.0, scope="well")   # high
    # A3 left unset
    panel = _panel(exp=exp)
    idx = panel._color_combo.findData("concentration")
    assert idx >= 0                                             # numeric field is a color-by option
    panel._color_combo.setCurrentIndex(idx)
    assert panel._color_by == "concentration"
    assert panel._plate.color_for("A1") != panel._plate.color_for("A2")   # a real gradient
    assert panel._plate.color_for("A3") == ep._MISSING_COLOR              # unset → neutral
    labels = [t for t, _rgba in panel.legend_entries()]
    assert "100" in labels and "500" in labels                 # min/max endpoints in the legend


# --- named well-groups UI: make a group from a selection + edit at group scope (spec §4.1/§7.5) ----

def _fresh_wells(exp, ids):
    for w in ids:
        exp.add_well(WellHandle(w))






def _imaged_exp(folder="/tmp/fake.rexp"):
    """A1 acquired, A3 imaged (brightfield only), A5 empty. Folder-backed by default — attaching
    images needs somewhere to persist them, so that is the real configuration."""
    e = new_experiment(name="Fake", experiment_id="testexp")
    e.folder = folder
    e.add_well(WellHandle("A1", bundle_path="/x.zip", has_spectra=True))
    e.add_well(WellHandle("A3", source={"kind": "file", "bf": "/img/A3_BF.tif"}))
    e.add_well(WellHandle("A5"))
    e.set_active("A1")
    return e


def _setup_panel(exp=None, picked=None, shapes=None, on_dirty=None):
    """A panel whose image picker and header probe are fakes: ``picked`` is what the picker returns,
    ``shapes`` maps a path to its (H, W)."""
    exp = exp if exp is not None else _imaged_exp()
    shapes = shapes if shapes is not None else {}
    return ep._ExperimentPanel(
        get_experiment=lambda: exp,
        on_open_well=lambda _w: None,
        cluster_palette=PALETTE,
        on_dirty=on_dirty,
        pick_images=lambda _wid: picked,
        probe_shape=lambda p: shapes.get(str(p), (100, 100)),
    )


def test_set_up_well_records_the_image_source_and_makes_the_well_imaged(_app):
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif", "fl": "/img/A5_FL.tif"},
                         shapes={"/img/A5_BF.tif": (600, 800), "/img/A5_FL.tif": (600, 800)})
    panel._plate.select("A5")
    panel._on_setup_well()
    src = exp.well("A5").source
    assert src == {"kind": "file", "bf": "/img/A5_BF.tif", "fl": "/img/A5_FL.tif"}
    assert exp.well_status_of("A5") == "imaged"


def test_set_up_well_accepts_a_brightfield_with_no_fluorescence(_app):
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif", "fl": None})
    panel._plate.select("A5")
    panel._on_setup_well()
    assert exp.well("A5").source == {"kind": "file", "bf": "/img/A5_BF.tif"}


def test_set_up_well_refuses_a_fluorescence_image_that_does_not_match_the_brightfield(_app):
    """Caught HERE, at the moment the mistake is made, rather than surfacing much later as a
    misaligned overlay or a per-cell readout sampled from the wrong pixels. Nothing is recorded."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif", "fl": "/img/other_FL.tif"},
                         shapes={"/img/A5_BF.tif": (600, 800), "/img/other_FL.tif": (512, 512)})
    panel._plate.select("A5")
    panel._on_setup_well()
    assert exp.well("A5").source == {}, "a mismatched pair must not be recorded"
    assert "match" in panel._breadcrumb.text().lower()


def test_set_up_well_needs_exactly_one_selected_well(_app):
    """Images belong to ONE well, so unlike a metadata edit this action does not bulk-apply. The
    button disables rather than silently attaching the same brightfield to every selected well."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/x.tif"})
    panel._plate.select("A5")
    panel._plate._apply_click_selection("A1", ctrl=True, shift=False)   # now two selected
    panel._on_setup_well()                                            # disabled → swallowed
    assert exp.well("A5").source == {}


def test_set_up_well_handler_also_guards_the_multi_selection_directly(_app):
    """Defence in depth: the disabled button is the affordance, but the handler must refuse too — a
    keyboard shortcut or a future call site would otherwise bypass the only check."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/x.tif"})
    panel._plate.select("A5")
    panel._plate._apply_click_selection("A1", ctrl=True, shift=False)
    panel._on_setup_well()                                              # called directly
    assert exp.well("A5").source == {} and "one well" in panel._breadcrumb.text().lower()


def test_set_up_well_leaves_an_acquired_well_alone(_app):
    """A1 already holds spectra; re-pointing it at raw images would orphan its segmentation and
    measurements behind an image source that knows nothing about them."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/nope.tif"})
    panel._plate.select("A1")
    panel._on_setup_well()
    assert exp.well("A1").source == {}


def test_cancelling_the_picker_records_nothing(_app):
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked=None)              # the operator dismissed the dialog
    panel._plate.select("A5")
    panel._on_setup_well()
    assert exp.well("A5").source == {}


def test_set_up_well_fires_on_dirty_so_the_experiment_is_persisted(_app):
    fired = []
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif"}, on_dirty=lambda: fired.append(1))
    panel._plate.select("A5")
    panel._on_setup_well()
    assert fired, "attaching images must mark the experiment for saving"


# --- the new status rung on the plate -------------------------------------------------------------

def test_imaged_wells_get_their_own_colour_distinct_from_every_other_status(_app):
    panel = _setup_panel()
    imaged = panel._plate.color_for("A3")
    acquired = panel._plate.color_for("A1")
    empty = panel._plate.color_for("A5")
    assert len({imaged, acquired, empty}) == 3, "imaged must be readable at a glance from the others"


def test_the_legend_names_the_imaged_rung(_app):
    panel = _setup_panel()
    labels = [t for t, _rgba in panel.legend_entries()]
    assert "Imaged" in labels


def test_imaged_wells_are_named_by_the_legend(_app):
    """A morning spent attaching images must be visible on the plate. The counted line that used to
    say so was removed on request, so the legend carries it: 'Imaged' appears exactly when some well
    holds images and has not been measured."""
    panel = _setup_panel()
    labels = [text for text, _rgba in panel.legend_entries()]
    present = {panel._get_experiment().well_status_of(w) for w in plate_well_ids()}
    assert ("Imaged" in labels) is ("imaged" in present)
    assert "imaged" in present, "the fixture no longer has an imaged well to key on"


def test_an_images_only_well_can_be_opened(_app):
    """The images-only well is precisely the one the operator wants to open next — to segment it.
    Asserted on the ACTION now that the button is gone; the rule it encoded has not changed."""
    opened = []
    panel = _setup_panel()
    panel._on_open_well = opened.append
    panel._maybe_open("A3")
    assert opened == ["A3"]


def test_set_up_well_refuses_when_the_experiment_has_no_folder(_app):
    """Without an experiment folder there is nowhere to persist an image source — experiment_meta,
    the legacy single-session carrier, does not serialise it — so the attachment would silently
    vanish on save. Refuse and say what to do instead."""
    exp = _imaged_exp(folder=None)
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif"})
    panel._plate.select("A5")
    panel._on_setup_well()
    assert exp.well("A5").source == {}, "an unpersistable source must not be recorded"
    _assert_names_a_live_file_menu_route(panel._breadcrumb.text())


def test_opening_a_well_reports_a_failure_instead_of_raising_out_of_the_button(_app):
    """A well whose image file has moved fails inside materialize. Unhandled, that traceback escapes
    a Qt button handler and the operator sees nothing at all — just a dead click."""
    def _boom(_well_id):
        raise FileNotFoundError("bright field image not found: /img/A3_BF.tif")

    exp = _imaged_exp()
    panel = ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=_boom, cluster_palette=PALETTE,
        pick_images=lambda _w: None, probe_shape=lambda _p: (10, 10))
    panel._plate.select("A3")
    panel._on_open_clicked()                       # must not raise
    text = panel._breadcrumb.text()
    assert "A3_BF.tif" in text, "the operator must be told WHICH file is missing"


# ==================================================================================================
# "Add Multi-Well Capture…" — one image, N wells (multi-well design §9)
# ==================================================================================================

def _capture_panel(exp=None, picked=None, split=None, shapes=None, on_dirty=None):
    exp = exp if exp is not None else _imaged_exp()
    return ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=lambda _w: None, cluster_palette=PALETTE,
        on_dirty=on_dirty,
        probe_shape=lambda p: (shapes or {}).get(str(p), (400, 1600)),
        pick_capture=lambda: picked,
        split_capture=lambda _bf, _wells: split)


def test_a_capture_cuts_several_wells_that_all_record_the_same_capture_id(_app):
    """The shared id IS the comparability claim: these wells were imaged in one exposure, and the
    file says so rather than the operator having to remember."""
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif", "fl": "/img/plate_FL.tif"},
                           split={"B1": (0, 0, 400, 400), "B3": (600, 0, 400, 400)})
    panel._capture_btn.click()
    b1, b3 = exp.well("B1").source, exp.well("B3").source
    assert b1["kind"] == "crop" and b3["kind"] == "crop"
    assert b1["capture"] == b3["capture"], "wells from one capture must share its id"
    assert b1["roi"] == [0, 0, 400, 400]
    assert exp.captures[b1["capture"]]["bf"] == "/img/plate_BF.tif"
    assert exp.well_status_of("B1") == "imaged"


def test_the_capture_breadcrumb_states_the_wells_are_comparable(_app):
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif"},
                           split={"B1": (0, 0, 400, 400), "B3": (600, 0, 400, 400)})
    panel._capture_btn.click()
    assert "comparable" in panel._breadcrumb.text().lower()


def test_unequal_regions_are_accepted_and_the_notice_is_surfaced(_app):
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif"},
                           split={"B1": (0, 0, 400, 400), "B3": (600, 0, 300, 350)})
    panel._capture_btn.click()
    assert exp.well("B3").source["roi"] == [600, 0, 300, 350]
    assert "different sizes" in panel._breadcrumb.text()


def test_dismissing_the_split_registers_no_capture(_app):
    """The capture is registered only once the split succeeds — otherwise an abandoned dialog would
    leave an orphan capture referenced by nothing."""
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif"}, split=None)
    panel._capture_btn.click()
    assert exp.captures == {}


def test_a_capture_whose_fluorescence_does_not_match_is_refused(_app):
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif", "fl": "/img/wrong.tif"},
                           split={"B1": (0, 0, 400, 400)},
                           shapes={"/img/plate_BF.tif": (400, 1600), "/img/wrong.tif": (100, 100)})
    panel._capture_btn.click()
    assert exp.captures == {} and "match" in panel._breadcrumb.text().lower()


def test_a_capture_needs_an_experiment_folder(_app):
    exp = _imaged_exp(folder=None)
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif"}, split={"B1": (0, 0, 4, 4)})
    panel._capture_btn.click()
    assert exp.captures == {}
    _assert_names_a_live_file_menu_route(panel._breadcrumb.text())


def test_an_acquired_well_is_not_offered_for_a_capture_region(_app):
    """A1 already holds spectra; assigning it a region would orphan them behind an image source that
    knows nothing about them."""
    exp = _imaged_exp()
    offered = {}
    ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=lambda _w: None, cluster_palette=PALETTE,
        pick_capture=lambda: {"bf": "/img/plate_BF.tif"},
        split_capture=lambda _bf, wells: offered.setdefault("wells", list(wells)) and None,
    )._capture_btn.click()
    assert "A1" not in offered["wells"] and "B1" in offered["wells"]


def test_adding_a_capture_fires_on_dirty_so_it_is_persisted(_app):
    fired = []
    exp = _imaged_exp()
    panel = _capture_panel(exp, picked={"bf": "/img/plate_BF.tif"},
                           split={"B1": (0, 0, 400, 400)}, on_dirty=lambda: fired.append(1))
    panel._capture_btn.click()
    assert fired


# ==================================================================================================
# "Compare Wells" — chosen with two buttons, built by pressing one of them (multi-well design §10)
# ==================================================================================================
#
# The gesture history matters, because these tests are what stops it coming back. First there was a
# button beside the plate that opened the comparison in a MODAL dialog; it was replaced by this tab,
# which followed the plate's Ctrl-click / Shift-click multi-selection. The operator's verdict on that
# (2026-07-28): "I do not like how the user has to ctrl-click or shift-click and actually this feature
# does not currently work reliably for me."
#
# Two real defects were behind the unreliability, both MEASURED on the widget before the fix:
#
#   * a second click on the same well inside the double-click interval is delivered by Qt as
#     MouseButtonDblClick, NOT as a press — and the handler sent it straight to ``select``, which
#     collapsed the whole multi-selection to that one well and opened it in Targeting. The gesture the
#     operator used to CORRECT a pick was the one that destroyed the set.
#   * Shift-click ranged from the PRIMARY well and unioned into whatever was already selected, so it
#     could only ever grow: shift A1→A3 then shift A3→B1 left A1 through B1 selected.
#
# So the selection model was at fault, and buttons layered on top of it would have inherited both.
# The comparison now has its OWN set, picked in the plate's fourth tool mode, and the two defects are
# fixed underneath as well, because Ctrl-click still drives the bulk parameter edit.


def _compare_panel(exp):
    return ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=lambda _w: None, cluster_palette=PALETTE)


def _show_compare_tab(panel):
    """Bring the Compare Wells tab to the front the way a click on it would."""
    tabs = panel._right_tabs
    for i in range(tabs.count()):
        if tabs.widget(i) is panel._compare_host:
            tabs.setCurrentIndex(i)
            return i
    raise AssertionError("there is no Compare Wells tab")


def _shown_plate(panel):
    """The panel's plate, laid out at a real size, without a window on screen.

    The whole panel is shown (``WA_DontShowOnScreen``) rather than the plate alone: the plate takes
    its geometry from the left pane's layout, so resizing it directly is undone the moment the layout
    runs — which is what made a before/after pixel comparison compare two different widget sizes.
    """
    root = panel.root
    if not root.isVisible():
        root.setAttribute(Qt.WA_DontShowOnScreen, True)
        root.resize(1400, 900)
        root.show()
    QApplication.processEvents()
    return panel._plate


def _click_well(panel, well_id):
    """Click a well on the PLATE with a real mouse event, at that well's own centre.

    Through ``QTest.mouseClick`` rather than through the toggle method, so the tool-mode dispatch in
    ``mousePressEvent`` is part of what is being tested: a button that arms a mode nothing reads
    would otherwise pass every one of these.
    """
    plate = _shown_plate(panel)
    QTest.mouseClick(plate, Qt.LeftButton, Qt.NoModifier, plate._well_center(well_id))


def _choose(panel, *wells):
    """Arm "Select Wells" (if it is not already) and click each well on the plate."""
    _show_compare_tab(panel)
    if not panel._select_wells_btn.isChecked():
        panel._select_wells_btn.click()
    for wid in wells:
        _click_well(panel, wid)


def _press_compare(panel):
    panel._compare_btn.click()
    QApplication.processEvents()


def _compare_children(panel):
    """The comparison views currently living in the tab — the actual CHILD WIDGETS, not a method name.

    ``findChildren`` on the host, so a stale view that was dropped from the layout but left parented
    would be COUNTED. That is the point: the panel reparents the old comparison away before deleting
    it, and a widget that is still a child is still painted.
    """
    from raman.app.well_compare_dialog import WellCompareView
    return list(panel._compare_host.findChildren(WellCompareView))


def _labels_in(widget):
    from qtpy.QtWidgets import QLabel
    return [lbl.text() for lbl in widget.findChildren(QLabel)]


def _wells_shown(panel):
    """The well ids the tab has actually drawn columns for, in the order they appear."""
    views = _compare_children(panel)
    assert len(views) == 1, f"expected exactly one comparison in the tab, found {len(views)}"
    return [t for t in _labels_in(views[0]) if t in set(plate_well_ids())]


#: The bright-field level written into well ``i``'s view record; its fluorescence is this plus
#: :data:`_FL_OFFSET`. Every well gets DISTINCT pixels — the first version of this helper wrote an
#: identical ``zeros`` bright field and ``ones`` fluorescence into all of them, so a crossed
#: well→image mapping (every well handed the FIRST well's pictures) left all 80 tests green. Equal
#: values hide wrong bindings; that is house rule 4, and this fixture was the counter-example.
_BF_LEVEL = (11.0, 22.0, 33.0, 44.0, 55.0, 66.0)
_FL_OFFSET = 500.0
#: Well ``i``'s frame, and every one a DIFFERENT ASPECT RATIO — 1.5, 2.0, 1.0, 3.0, 0.67, 2.5.
#: The levels above only distinguish the FLUORESCENCE panels, because those share one display range;
#: a bright field is auto-stretched per panel, so two wells handed the same flat bright field render
#: the same grey whatever level was written into them. The SHAPE survives the stretch, so it is what
#: pins each bright-field panel to the well it belongs to.
_BF_SHAPE = ((20, 30), (20, 40), (30, 30), (16, 48), (36, 24), (24, 60))


def _with_views(tmp_path, wells, capture=None):
    """An experiment whose wells have REAL view records on disk, each with its OWN pictures."""
    import numpy as np
    from raman.session.well_view import write_view_record
    e = new_experiment(name="Fake", experiment_id="testexp")
    e.folder = str(tmp_path)
    for i, wid in enumerate(wells):
        level = _BF_LEVEL[i % len(_BF_LEVEL)]
        shape = _BF_SHAPE[i % len(_BF_SHAPE)]
        st = {"bf_img": np.full(shape, level, dtype=np.float32),
              "fl": {"stack": np.full((1,) + shape, level + _FL_OFFSET, dtype=np.float32)},
              "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 100.0,
                                "fl": 10.0 * (i + 1), "fl_raw": 20.0, "excluded": False}],
              "labels": np.zeros(shape, dtype=np.int32), "um_per_px": 0.65}
        path = tmp_path / f"{wid}.npz"
        write_view_record(st, str(path), well_id=wid, capture_id=capture)
        h = e.ensure_well(wid)
        h.source = {"kind": "file", "bf": f"/img/{wid}.tif"}
        h.view_path = str(path)
    return e


def _read_spy(monkeypatch):
    """Record every ``read_view_record`` call the panel makes; returns the list of paths read.

    Patched on :mod:`raman.session.well_view` itself because the panel imports the function inside
    the call — patching the module attribute is what the panel will look up.
    """
    from raman.session import well_view
    calls = []
    real = well_view.read_view_record

    def _spy(path):
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(well_view, "read_view_record", _spy)
    return calls


# --- the two buttons ------------------------------------------------------------------------------

def test_the_compare_button_is_disabled_until_a_well_is_chosen(_app, tmp_path):
    """Pressing it with nothing chosen would ask "compare what?"."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _show_compare_tab(panel)
    assert panel._compare_btn.isEnabled() is False
    _choose(panel, "A1")
    assert panel._compare_btn.isEnabled() is True, "one chosen well must be comparable"


def test_one_well_is_a_valid_comparison(_app, tmp_path):
    """The operator may want to look at a single well. ONE is enough — the old rule needed two, and
    the tab showed a note telling them to pick more instead of showing the well they had picked."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1")
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1"]


def test_choosing_a_well_adds_it_and_choosing_it_again_removes_it(_app, tmp_path):
    """The whole point of the toggle: no modifier key, and the correction gesture is the same click.

    Driven with real clicks at each well's own centre, so a mode that read the wrong well would show
    up here as the wrong id in the set.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3", "A5")
    assert panel._plate.compare_wells == ["A1", "A3", "A5"]
    _click_well(panel, "A3")                       # the same click again takes it out
    assert panel._plate.compare_wells == ["A1", "A5"]
    _click_well(panel, "A3")                       # ...and puts it back
    assert panel._plate.compare_wells == ["A1", "A5", "A3"]


def test_clicking_a_well_with_the_picker_off_does_not_choose_it(_app, tmp_path):
    """The toggle has to MEAN something: with it off, a plate click is an ordinary selection."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _show_compare_tab(panel)
    _click_well(panel, "A1")
    assert panel._plate.compare_wells == []
    assert panel._plate.selected == "A1", "the ordinary selection stopped working"


def test_choosing_wells_does_not_disturb_the_editing_selection(_app, tmp_path):
    """The two sets are independent. A parameter edit applies to the SELECTED wells, and choosing
    wells to look at must not silently redirect the next edit onto them."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    panel._plate.select("A1")
    _choose(panel, "A3", "A5")
    assert panel._plate.selected_wells == ["A1"], "choosing wells moved the editing selection"
    assert panel._plate.compare_wells == ["A3", "A5"]


def test_nothing_is_rendered_until_the_compare_button_is_pressed(_app, tmp_path):
    """THE rule. Choosing wells must not draw a single column, and neither must arriving at the tab
    with wells already chosen — which is the state the operator leaves it in every time."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    assert _compare_children(panel) == [], "the comparison drew itself before the button was pressed"
    panel._right_tabs.setCurrentIndex(0)                   # away to Parameters...
    _show_compare_tab(panel)                               # ...and back, with the set still chosen
    QApplication.processEvents()
    assert _compare_children(panel) == [], "showing the tab built the comparison by itself"
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1", "A3"]


def test_choosing_no_wells_reads_no_records(_app, tmp_path, monkeypatch):
    """The other half: not merely undrawn, but unread. Reading is the whole cost of this tab."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    reads = _read_spy(monkeypatch)
    _choose(panel, "A1", "A3")
    assert reads == [], f"choosing wells read {len(reads)} records: {reads}"
    _press_compare(panel)
    assert len(reads) == 2, "the control failed: pressing the button did not read the records"


def test_changing_the_chosen_set_takes_the_stale_comparison_down(_app, tmp_path):
    """A comparison that no longer matches the list above it is worse than no comparison. It goes,
    and the button has to be pressed again — which is the same rule as before the first press."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    assert len(_compare_children(panel)) == 1
    _click_well(panel, "A5")
    assert _compare_children(panel) == [], "a two-well comparison outlived the set it described"
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1", "A3", "A5"]


def test_the_chosen_wells_are_listed_as_text(_app, tmp_path):
    """The operator has to be able to see what they have picked without counting rings."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    said = panel._compare_chosen_lbl.text()
    assert "A1" in said and "A3" in said, said


def test_a_chosen_well_is_marked_differently_from_a_selected_one(_app, tmp_path):
    """Chosen and selected are different states and must not look alike. Probed by rendering the
    plate twice and comparing the pixels, because the ring is drawn, not styled."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    plate = _shown_plate(panel)
    plate.select("A1")
    QApplication.processEvents()
    selected_only = plate.grab().toImage()
    _choose(panel, "A3")
    QApplication.processEvents()
    with_chosen = plate.grab().toImage()
    assert with_chosen.size() == selected_only.size(), "the plate resized between the two grabs"
    assert selected_only != with_chosen, "choosing a well changed nothing on the plate"
    # ...and specifically AROUND A3, not merely somewhere on the widget.
    from qtpy.QtCore import QRect
    c = plate._well_center("A3")
    box = QRect(c.x() - 24, c.y() - 24, 48, 48)
    assert selected_only.copy(box) != with_chosen.copy(box), "the mark is not on the chosen well"
    far = QRect(plate._well_center("D6").x() - 20, plate._well_center("D6").y() - 20, 40, 40)
    assert selected_only.copy(far) == with_chosen.copy(far), "an unchosen well changed too"


def test_leaving_the_tab_disarms_the_well_picker(_app, tmp_path):
    """The picker's button lives in this tab. With another tab in front there is nothing on screen
    saying the plate is in a mode where clicking a well does not select it, and an armed mode nobody
    can see is how the plate appears to stop working. The chosen set survives; the mode does not."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1")
    assert panel._plate._tool == "compare"
    panel._right_tabs.setCurrentIndex(0)                   # Parameters
    assert panel._select_wells_btn.isChecked() is False
    assert panel._plate._tool == "select", "the plate stayed in the picker mode off-screen"
    assert panel._plate.compare_wells == ["A1"], "leaving the tab threw the chosen wells away"
    _click_well(panel, "A3")                               # an ordinary selection again
    assert panel._plate.selected == "A3"
    assert panel._plate.compare_wells == ["A1"]


def test_arming_the_brush_disarms_the_well_picker(_app, tmp_path):
    """One press on a well must never mean two things. The paint tools and the picker are one mode."""
    exp = _with_views(tmp_path, ["A1"])
    panel = _compare_panel(exp)
    _choose(panel, "A1")
    panel._brush_btn.click()
    assert panel._select_wells_btn.isChecked() is False
    assert panel._plate._tool == "paint"
    panel._select_wells_btn.click()
    assert panel._brush_btn.isChecked() is False
    assert panel._plate._tool == "compare"


def test_arming_the_picker_takes_the_paint_instruction_off_the_screen(_app, tmp_path):
    """The line under the plate has to describe the mode the plate is actually in.

    The picker un-checks the brush with ``setChecked(False)``, which emits no ``clicked`` signal, so
    the paint buttons' own handler does not run on this path. Measured before the fix: brush armed
    said "Drag across wells to copy the first well's parameters onto empty ones."; pressing the
    picker left that sentence up while the plate was in the picker mode, and pressing it again to
    disarm left it up indefinitely — an instruction to drag at a moment when dragging does nothing.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _show_compare_tab(panel)
    panel._brush_btn.click()
    assert "copy the first well" in panel._breadcrumb.text(), panel._breadcrumb.text()

    panel._select_wells_btn.click()                        # armed: the picker owns the plate now
    assert panel._plate._tool == "compare"
    said = panel._breadcrumb.text()
    assert "copy the first well" not in said, f"the paint instruction survived the picker: {said!r}"
    assert "choose" in said.lower(), f"the picker's own mode is not described: {said!r}"

    panel._select_wells_btn.click()                        # disarmed: nobody owns it
    assert panel._plate._tool == "select"
    assert panel._breadcrumb.text() == "", panel._breadcrumb.text()
    assert panel._breadcrumb.isVisibleTo(panel.root) is False


def test_disarming_the_picker_hands_the_line_back_to_a_multi_selection(_app, tmp_path):
    """...and hands it back rather than blanking it. Two wells selected for editing is worth saying,
    and it was on screen before the picker was armed, so it must be on screen after."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    plate = _shown_plate(panel)
    plate._apply_click_selection("A1", ctrl=False, shift=False)
    plate._apply_click_selection("A3", ctrl=True, shift=False)
    assert "2 wells selected" in panel._breadcrumb.text()
    panel._select_wells_btn.click()
    assert "2 wells selected" not in panel._breadcrumb.text()
    panel._select_wells_btn.click()
    assert "2 wells selected" in panel._breadcrumb.text(), panel._breadcrumb.text()


def test_the_compare_buttons_never_call_the_chosen_set_the_selection(_app, tmp_path):
    """One panel, two sets, and they must not share a word.

    The plate has a SELECTION (near-black rings, the wells an edit applies to, what the Gate and
    Counts tab means by "selected wells only") and the Compare tab has a CHOSEN set (violet rings).
    They are deliberately independent, so a button reading "Compare Selected Wells" promised one set
    and delivered the other: here A1 is selected and A3 is chosen, and the comparison is of A3.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    panel._plate.select("A1")
    _choose(panel, "A3")
    assert panel._plate.selected_wells == ["A1"] and panel._plate.compare_wells == ["A3"]
    _press_compare(panel)
    assert _wells_shown(panel) == ["A3"], "the button compares the chosen set, so it must say so"
    for button in (panel._compare_btn, panel._select_wells_btn):
        assert "Select" not in button.text(), button.text()
        assert "Chos" in button.text() or "Choos" in button.text(), button.text()
    assert panel._compare_chosen_lbl.text().startswith("Chosen:"), panel._compare_chosen_lbl.text()


# --- the dismissible caution -----------------------------------------------------------------------
#
# It is NOT the comparability banner and does not duplicate it. The banner is COMPUTED from the
# records (a shared capture id, the flat-field scope) and only exists once a comparison is drawn;
# this is a general caution about facts nothing in the app records at all — camera gain, exposure
# time, laser power — shown while the operator is still deciding what to compare.

def test_the_caution_appears_for_two_wells_and_not_for_one(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1")
    assert panel._compare_hint.isVisibleTo(panel._compare_host) is False
    _click_well(panel, "A3")
    assert panel._compare_hint.isVisibleTo(panel._compare_host) is True


def test_the_caution_names_the_settings_that_break_comparability(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    said = " ".join(_labels_in(panel._compare_hint)).lower()
    for word in ("gain", "exposure", "laser power"):
        assert word in said, f"the caution does not mention {word}: {said}"


def test_the_caution_can_be_dismissed_and_stays_dismissed_for_this_panel(_app, tmp_path):
    """Closing it is one click and nothing modal. It stays shut while the operator works, and comes
    back with the panel — dismissal is held in memory only, never written anywhere."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    assert panel._compare_hint.isVisibleTo(panel._compare_host) is True
    panel._compare_hint_close.click()
    assert panel._compare_hint.isVisibleTo(panel._compare_host) is False
    _click_well(panel, "A5")                        # still more than one well chosen
    assert panel._compare_hint.isVisibleTo(panel._compare_host) is False, (
        "the dismissed caution came back on the next pick")
    fresh = _compare_panel(exp)                     # a rebuilt panel starts over
    _choose(fresh, "A1", "A3")
    assert fresh._compare_hint.isVisibleTo(fresh._compare_host) is True, (
        "dismissal outlived the panel it was made in")


def test_dismissing_the_caution_opens_no_dialog(_app, tmp_path):
    """"Not a popup" applies to the closing as well as to the showing."""
    from qtpy.QtWidgets import QDialog
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    panel._compare_hint_close.click()
    assert panel.root.findChildren(QDialog) == []


# --- what the comparison itself shows --------------------------------------------------------------

def test_the_tab_compares_exactly_the_chosen_wells(_app, tmp_path):
    """THE mutation target. Three wells have records; two are chosen; the tab must draw those two.

    Reads the well ids off the columns the tab actually built, so a comparison pointed at the wrong
    set (every well with a record, the plate SELECTION, the plate's full list) fails here.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    panel._plate.select("A3")                       # a DIFFERENT well is selected for editing
    _choose(panel, "A1", "A5")
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1", "A5"], "the tab did not compare the chosen wells"


def _tip_parts(tip):
    """``(caption, well_id)`` out of a picture label's tooltip.

    The view tags each pixmap with its caption and the well it belongs to, and the exact punctuation
    between them is that view's business — it has been both ``"Fluorescence — A1 — <range>"`` and
    ``"Fluorescence: A1. <range>"``. Parsing both spellings keeps these tests pinned to WHICH PICTURE
    OF WHICH WELL is on screen, which is the property they exist for, rather than to a separator.
    """
    tip = tip or ""
    head, sep, rest = tip.partition(": ")
    if not sep:
        head, _sep2, rest = tip.partition(" — ")
    well = rest.split(" — ")[0].split(". ")[0].strip().rstrip(".")
    return head.strip(), well


def _drawn_pictures(view):
    """``[(caption, well_id), ...]`` for every picture actually rendered, read off the widgets.

    The panel labels tag each pixmap with its caption and well id, so this says WHICH picture of
    WHICH well is on screen. Counting non-null pixmaps alone does not: two wells draw four panels, so
    a ``>= 2`` assertion is satisfied by the two bright fields even with every fluorescence panel
    silently dropped — which is the one channel this tab exists to judge.
    """
    from qtpy.QtWidgets import QLabel
    out = []
    for lbl in view.findChildren(QLabel):
        pm = lbl.pixmap()
        if pm is None or pm.isNull():
            continue
        out.append(_tip_parts(lbl.toolTip()))
    return sorted(out)


def _panel_pixmap(view, caption, well_id):
    """The pixmap actually drawn in one well's ``caption`` panel."""
    from qtpy.QtWidgets import QLabel
    return next(w for w in view.findChildren(QLabel)
                if _tip_parts(w.toolTip()) == (caption, well_id)).pixmap()


def _fl_panel_grey(view, well_id):
    """Mean grey of the fluorescence panel AS DRAWN for one well.

    Read off the pixmap rather than off ``_fl_planes``: Qt keeps its last state, and the question is
    what the operator sees. Every panel shares one display range, so a well's own level maps to its
    own grey and two wells handed the same picture render identically.
    """
    from qtpy.QtGui import QImage
    from qtpy.QtWidgets import QLabel
    lbl = next(w for w in view.findChildren(QLabel)
               if _tip_parts(w.toolTip()) == ("Fluorescence", well_id))
    img = lbl.pixmap().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    h, w, bpl = img.height(), img.width(), img.bytesPerLine()
    buf = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8)
    return float(buf.reshape(h, bpl)[:, :w].mean())


def test_the_comparison_carries_the_numbers_and_the_pictures(_app, tmp_path):
    """The ratio line and BOTH thumbnails of BOTH wells, on the widgets in the tab.

    Four panels, named: dropping every fluorescence picture must fail here, and it did not while this
    only counted ``>= 2`` non-null pixmaps.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])              # per-cell fl 10 and 20 -> ratio 2.00x
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    view = _compare_children(panel)[0]
    assert "2.00" in view.ratio_text(), view.ratio_text()
    assert _drawn_pictures(view) == [("Bright field", "A1"), ("Bright field", "A3"),
                                     ("Fluorescence", "A1"), ("Fluorescence", "A3")]


def test_each_well_is_drawn_with_its_own_fluorescence_picture(_app, tmp_path):
    """The well → image binding, probed with DISTINCT pixels per well (house rule 4).

    ``_with_views`` gives A1 and A3 different fluorescence levels, and every panel shares one display
    range — so the dimmer well must render darker. Hand every well the FIRST well's images and both
    panels come out identical, which is exactly the crossed wiring an identical-image fixture could
    never catch.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    view = _compare_children(panel)[0]
    a1, a3 = _fl_panel_grey(view, "A1"), _fl_panel_grey(view, "A3")
    assert a3 > a1 + 100.0, (
        f"A1 rendered at {a1:.1f} and A3 at {a3:.1f} — the two wells were drawn with the same picture")


def test_each_well_is_drawn_with_its_own_bright_field(_app, tmp_path):
    """The other half of the well → image binding, probed with a distinct FRAME per well.

    Levels cannot do this one: a bright-field panel is stretched to its own range, so two wells handed
    the same flat picture render the same grey no matter what was written into them. ``_with_views``
    gives each well its own aspect ratio (A1 20x30 → 1.5, A3 20x40 → 2.0), which survives the stretch,
    so a panel drawn from the wrong well's record is the wrong SHAPE.
    """
    from raman.session.well_view import read_view_record
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    view = _compare_children(panel)[0]
    drawn = {}
    for wid in ("A1", "A3"):
        h, w = read_view_record(exp.wells[wid].view_path)["bf"].shape
        pm = _panel_pixmap(view, "Bright field", wid)
        drawn[wid] = pm.width() / pm.height()
        assert abs(drawn[wid] - w / h) < 0.05, (
            f"{wid}'s bright-field panel is {drawn[wid]:.2f} wide-to-tall but its own record is "
            f"{w / h:.2f} — it was drawn from another well's record")
    assert abs(drawn["A1"] - drawn["A3"]) > 0.4, (
        "the fixture stopped giving the two wells different frames, so this guard cannot fail")


def test_a_chosen_well_that_was_never_opened_is_named_not_dropped(_app, tmp_path):
    """A view record only exists once a well has been opened and left. A chosen well without one
    cannot be drawn — but it was chosen deliberately, so it is named rather than silently missing."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    exp.ensure_well("A5").source = {"kind": "file", "bf": "/img/A5.tif"}   # never opened
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A5")
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1"]
    assert any("A5" in t and "never been opened" in t for t in _labels_in(panel._compare_host)), (
        _labels_in(panel._compare_host))


def test_choosing_only_unopened_wells_says_which_ones(_app, tmp_path):
    """The old note told the operator to select some wells, which is what they had just done."""
    exp = _with_views(tmp_path, ["A1"])
    exp.ensure_well("A5").source = {"kind": "file", "bf": "/img/A5.tif"}
    panel = _compare_panel(exp)
    _choose(panel, "A5")
    _press_compare(panel)
    assert _compare_children(panel) == []
    assert any("A5" in t and "never been opened" in t for t in _labels_in(panel._compare_host))


def test_separately_imaged_wells_are_reported_as_not_comparable(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3"])              # no shared capture
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    assert "exposure" in _compare_children(panel)[0].banner_text().lower()


def test_wells_from_one_capture_are_reported_as_comparable(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3"], capture="cap_001")
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    assert "comparable by construction" in _compare_children(panel)[0].banner_text().lower()


def test_the_computed_verdict_still_leads_the_comparison(_app, tmp_path):
    """The caution above the buttons must not have replaced the banner. They say different things:
    the banner is derived from these wells' records, the caution is a general one about settings
    nothing records."""
    exp = _with_views(tmp_path, ["A1", "A3"], capture="cap_001")
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    banner = _compare_children(panel)[0].banner_text().lower()
    caution = " ".join(_labels_in(panel._compare_hint)).lower()
    assert "capture" in banner, banner
    assert "gain" in caution and "capture" not in caution, caution


# --- what a rebuild COSTS -------------------------------------------------------------------------
#
# Reading a record is ~19 ms (measured on 2.25 MB records) and the tab shows up to 24 of them. The
# work happens off the UI thread and exactly once per press.

def test_a_press_reads_each_chosen_record_once(_app, tmp_path, monkeypatch):
    """One read per chosen well, not two. Both the numbers and the pictures come off that read."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3", "A5")
    reads = _read_spy(monkeypatch)
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1", "A3", "A5"], "the control failed: the tab did not build"
    assert len(reads) == 3, f"3 chosen wells cost {len(reads)} reads of the records: {reads}"


def test_a_read_that_lands_after_the_set_moved_on_is_dropped(_app, tmp_path):
    """The stale-result guard. The records are read off the UI thread, so a read of an earlier set
    can come back AFTER the operator has chosen something else; painting it would leave a comparison
    on screen describing a set that no longer exists."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    assert _wells_shown(panel) == ["A1", "A3"]
    superseded = panel._compare_generation - 1
    payload = ep._read_comparison_records([("A5", exp.wells["A5"].view_path)])
    panel._paint_comparison(superseded, payload)
    assert _wells_shown(panel) == ["A1", "A3"], "a superseded read painted over the current comparison"


def test_a_read_in_flight_when_the_set_changes_cannot_paint_over_the_prompt(_app, tmp_path):
    """The race the button opened. The records are read off the UI thread, so a press can still be in
    flight when the operator picks another well. Nothing bumped the token on a pick, so that read came
    back still matching and drew the PREVIOUS set's comparison over the prompt saying to press again.

    Driven by handing ``_paint_comparison`` the token that was current at press time, which is exactly
    what the worker's callback closes over.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    token = panel._compare_generation
    _click_well(panel, "A5")                       # the set moved on; the flying read is now stale
    assert _compare_children(panel) == []
    payload = ep._read_comparison_records(
        [(w, exp.wells[w].view_path) for w in ("A1", "A3")])
    panel._paint_comparison(token, payload)
    assert _compare_children(panel) == [], "a superseded read painted over the prompt"


def test_a_read_that_lands_after_the_tab_is_gone_is_dropped(_app, tmp_path):
    """A mode switch rebuilds the Experiment tab, so an in-flight read can come back to a host whose
    C++ half has been deleted. Writing into it takes the whole app down."""
    try:
        from shiboken6 import delete as cpp_delete
    except Exception:                                  # pragma: no cover - binding-specific
        pytest.skip("no shiboken6: cannot delete a widget's C++ half from Python")
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    _choose(panel, "A1", "A3")
    _press_compare(panel)
    token = panel._compare_generation
    payload = ep._read_comparison_records(
        [(w, exp.wells[w].view_path) for w in ("A1", "A3")])
    cpp_delete(panel._compare_body)
    panel._paint_comparison(token, payload)            # must be a no-op, not a crash


def test_the_comparison_worker_names_the_group_the_swap_scan_reads(_app):
    """The swap-safety scan in ``test_well_swap`` reads ``run_task(group=…)`` STATICALLY. It resolves a
    module constant now (``_resolved`` / ``_CONST_RE``, added 2026-07-28 after this very call-site was
    mis-read as UNGROUPED), so the literal is no longer load-bearing for that scan — but it is still
    what makes the group readable at the call-site, and this pins it to the constant the cancel path
    uses so a rename cannot part them and leave ``cancel_group`` cancelling a group nobody runs under.
    """
    import inspect
    src = inspect.getsource(ep._ExperimentPanel._refresh_comparison)
    assert f'group="{ep._COMPARE_GROUP}"' in src, (
        f"the comparison worker must pass group=\"{ep._COMPARE_GROUP}\" as a literal")


def test_the_panel_never_opens_a_modal_comparison(_app, tmp_path):
    """The operator's original bug: a button popped a window over the plate. Two guards — the dialog
    class is booby-trapped so CONSTRUCTING one fails, and the module's source is checked for any
    mention of it, so a path this test does not walk cannot reintroduce it either.

    The buttons that build the comparison now are IN the tab, not beside the plate, and both are
    checked here — the point was never "no button", it was "no window".
    """
    import inspect
    from raman.app import well_compare_dialog as wcd

    class _Trap:
        def __init__(self, *a, **k):
            raise AssertionError("the panel opened a modal comparison dialog")

    # The trap only applies while the modal shell still exists. If it has been deleted outright, the
    # stronger statement is available directly: NO class this module defines is a QDialog at all.
    from qtpy.QtWidgets import QDialog
    real = getattr(wcd, "_WellCompareDialog", None)
    if real is not None:
        wcd._WellCompareDialog = _Trap
    else:
        assert not [n for n, v in vars(wcd).items()
                    if isinstance(v, type) and issubclass(v, QDialog)
                    and getattr(v, "__module__", "") == wcd.__name__], (
            "a modal comparison window is back in well_compare_dialog")
    try:
        exp = _with_views(tmp_path, ["A1", "A3"])
        panel = _compare_panel(exp)
        _choose(panel, "A1", "A3")
        _press_compare(panel)
        assert len(_compare_children(panel)) == 1
        assert panel.root.findChildren(QDialog) == [], "a dialog was built for the comparison"
    finally:
        if real is not None:
            wcd._WellCompareDialog = real
    assert "_WellCompareDialog" not in inspect.getsource(ep)
    compare_buttons = [w for w in panel.root.findChildren(ep.QPushButton) if "Compare" in w.text()]
    assert [w.text() for w in compare_buttons] == ["Compare Chosen Wells"], (
        [w.text() for w in compare_buttons])
    assert all(panel._compare_host.isAncestorOf(w) for w in compare_buttons), (
        "the compare button is outside the tab it builds")


def test_the_comparison_is_logged_with_the_wells_and_the_verdict(_app, tmp_path):
    """Carried over from the deleted button, which was the only place that logged it. caplog captures
    NOTHING here (the raman logger sets propagate=False), so the sink hangs off the logger itself."""
    import logging
    records = []

    class _Sink(logging.Handler):
        def emit(self, rec):
            records.append(rec.getMessage())

    sink = _Sink(level=logging.INFO)
    logger = logging.getLogger("raman.experiment")
    logger.addHandler(sink)
    try:
        exp = _with_views(tmp_path, ["A1", "A3"], capture="cap_001")
        panel = _compare_panel(exp)
        _choose(panel, "A1", "A3")
        _press_compare(panel)
    finally:
        logger.removeHandler(sink)
    said = " ".join(records)
    assert "comparing A1, A3" in said and "comparable=True" in said, said


# ==================================================================================================
# Save feedback — the parameters are written on every edit, but nothing said so
# ==================================================================================================
#
# Every field commit rewrites experiment.json, so entered parameters are already on disk. The operator
# had no way to know that: nothing on the panel mentioned saving, and File > Save As / the floppy icon
# are SESSION actions that refuse ("load a Bright Field image first") when only metadata exists. Silent
# success is indistinguishable from silent failure.

def _status_panel(exp, status):
    return ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=lambda _w: None, cluster_palette=PALETTE,
        on_dirty=lambda: status)


def test_editing_a_field_reports_that_it_was_saved(_app):
    exp = _imaged_exp()
    panel = _status_panel(exp, {"saved": True, "note": "All changes saved to Plate A.rexp"})
    panel._plate.select("A1")
    panel._field_inputs["passage"][0].setText("6")
    panel._on_field_edit("passage")
    assert "saved" in panel._save_lbl.text().lower()
    assert "Plate A.rexp" in panel._save_lbl.text()


def test_a_failed_write_is_reported_not_swallowed(_app):
    """A save that failed must never read as saved — that is the one thing worse than no indicator."""
    exp = _imaged_exp()
    panel = _status_panel(exp, {"saved": False, "note": "Could not save: permission denied"})
    panel._plate.select("A1")
    panel._field_inputs["passage"][0].setText("6")
    panel._on_field_edit("passage")
    assert "could not save" in panel._save_lbl.text().lower()


def test_the_saved_and_failed_states_are_visually_distinct(_app):
    exp = _imaged_exp()
    ok = _status_panel(exp, {"saved": True, "note": "All changes saved"})
    bad = _status_panel(exp, {"saved": False, "note": "Could not save: disk full"})
    for p in (ok, bad):
        p._plate.select("A1")
        p._field_inputs["passage"][0].setText("6")
        p._on_field_edit("passage")
    assert ok._save_lbl.styleSheet() != bad._save_lbl.styleSheet(), \
        "a failure must not look like a success"


def test_a_panel_with_no_experiment_folder_says_so_up_front(_app):
    """Before any edit: entering parameters with no experiment open stores them only in the session,
    and the operator should know that before typing a screenful."""
    exp = _imaged_exp(folder=None)
    panel = _status_panel(exp, None)
    assert panel._save_lbl.text(), "the save state must be stated without waiting for an edit"
    assert "experiment" in panel._save_lbl.text().lower()


def test_a_folder_backed_panel_says_nothing_about_saving(_app):
    """The resting "Saving to <folder> — every entry is written as you make it" is gone on request.
    It was true from the moment the experiment opened and never changed, so it was furniture. What
    must NOT be lost is the other case, pinned just below: no experiment means entries are going
    nowhere durable, and that is worth interrupting for."""
    exp = _imaged_exp(folder="/tmp/Plate A Experiment.rexp")
    panel = _status_panel(exp, None)
    assert panel._save_lbl.text() == ""
    assert panel._save_lbl.isVisibleTo(panel.root) is False



# ==================================================================================================
# The selection has to leave the widget — other tabs need to follow it
# ==================================================================================================

def test_selecting_a_well_reports_it(_app):
    """The plate widget is rebuilt on every mode switch, so the selection cannot live only inside it.
    Whoever owns the tabs needs to hear about it."""
    picked = []
    exp = _imaged_exp()
    ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                        cluster_palette=PALETTE, on_select_well=picked.append)._plate.select("A5")
    assert picked and picked[-1] == "A5"


def test_a_multi_selection_reports_the_primary_well(_app):
    picked = []
    exp = _imaged_exp()
    panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                cluster_palette=PALETTE, on_select_well=picked.append)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A5", ctrl=True, shift=False)
    assert picked[-1] == "A5", "the last-touched well is the one the tabs should follow"


def test_any_well_of_an_open_experiment_can_be_opened(_app):
    """An empty well is openable — that is how it gets its images. Gating on images left the operator
    unable to reach the well they had just selected."""
    exp = _imaged_exp(folder="/tmp/e.rexp")
    opened = []
    panel = _panel_with_folder(exp)
    panel._on_open_well = opened.append
    panel._maybe_open("A5")                         # empty
    assert opened == ["A5"]


def test_open_is_not_offered_without_an_experiment(_app):
    """The other side of the test above, and it asserted NOTHING until 2026-07-29: it selected a well
    and stopped, so it passed whatever the panel did with it, opening included.

    ``_maybe_open`` is the route the plate's double-click takes. Outside an experiment folder there is
    nowhere to put a well that holds nothing, so an empty well must not open.
    """
    exp = _imaged_exp(folder=None)
    panel = _panel_with_folder(exp)
    opened = []
    panel._on_open_well = opened.append
    panel._plate.select("A5")                       # empty, and nowhere to put anything
    panel._maybe_open("A5")
    assert opened == [], "an empty well was opened with no experiment to put it in"


def _panel_with_folder(exp):
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=PALETTE)


# --- named well-groups were REMOVED -----------------------------------------------------------------
#
# The scope selector offered This well / Plate default / a "Group: <name>" per named group, and Make
# Group saved a selection as a reusable set. Both went on operator request 2026-07-27: they did not
# make sense to them, and what groups were for is covered by painting parameters across wells and by
# editing a multi-well selection together.

def test_the_scope_selector_offers_exactly_two_scopes(_app):
    panel = _panel()
    assert [panel._scope_combo.itemData(i) for i in range(panel._scope_combo.count())] ==         ["well", "plate"]
    assert [panel._scope_combo.itemText(i) for i in range(panel._scope_combo.count())] ==         ["This Well", "All Wells"]


def test_make_group_is_gone(_app):
    """Left behind, it would create records nothing reads."""
    panel = _panel()
    assert not hasattr(panel, "_make_group_btn")
    assert not hasattr(panel, "_on_make_group")


def test_a_multi_well_edit_still_writes_every_selected_well(_app):
    """What groups were FOR. Selecting several wells and typing once must still set them all — this is
    the capability that made the group tier redundant, so it is pinned here."""
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)
    wdg, _kind = panel._field_inputs["treatment_agent"]
    wdg.setCurrentText("Doxorubicin")
    panel._on_field_edit("treatment_agent")
    assert exp.resolve_field("A1", "treatment_agent") == ("Doxorubicin", "well")
    assert exp.resolve_field("B2", "treatment_agent") == ("Doxorubicin", "well")


def test_an_all_wells_edit_still_reaches_a_well_with_no_override(_app):
    """The other survivor: one value for the whole plate, which the well tier can still override."""
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel._plate.select("A1")
    panel._scope_combo.setCurrentIndex(1)                 # All Wells
    wdg, _kind = panel._field_inputs["media"]
    wdg.setCurrentText("RPMI-1640")
    panel._on_field_edit("media")
    assert exp.resolve_field("C3", "media") == ("RPMI-1640", "plate")


# ==================================================================================================
# The two selection-model defects behind "this feature does not work reliably for me"
# ==================================================================================================
#
# The Compare Wells tab has its own picker now, but Ctrl-click still drives the BULK PARAMETER EDIT,
# so both defects are fixed underneath rather than routed around. Each was measured on the real
# widget before the fix; each test below goes red on the old code.


def _bare_plate(on_open=None):
    """A plate on its own, laid out, with a real geometry so ``_well_center`` hit-tests."""
    w = ep._PlateWidget(well_ids=plate_well_ids(), status_of=lambda _w: "empty",
                        cluster_palette=PALETTE, on_select=lambda _w: None, on_open=on_open)
    w.resize(520, 340)
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.show()
    QApplication.processEvents()
    return w


def test_a_ctrl_double_click_neither_opens_a_well_nor_collapses_the_selection(_app):
    """Qt delivers the SECOND of two quick clicks as MouseButtonDblClick, not as a press.

    Ctrl-clicking a well twice is how an operator un-picks it, and the two clicks are usually inside
    the 400 ms double-click interval. Sent to ``select``, that event threw away every other selected
    well and opened this one in Targeting — a whole mode switch, from the gesture meant to correct a
    mistake. Measured on the widget: ['A1','A2'] became ['A2'] and ``on_open`` fired.
    """
    opened = []
    w = _bare_plate(on_open=opened.append)
    for wid in ("A1", "A2"):
        QTest.mouseClick(w, Qt.LeftButton, Qt.ControlModifier, w._well_center(wid))
    QTest.mouseDClick(w, Qt.LeftButton, Qt.ControlModifier, w._well_center("A2"))
    assert opened == [], "a modifier-held double click opened a well"
    assert w.selected_wells == ["A1"], (
        f"the double click left {w.selected_wells}; it must be the Ctrl toggle it looks like")


def test_a_plain_double_click_still_opens_the_well(_app):
    """The control for the test above. Double-click-to-open is the ONLY route into a well from the
    plate, so narrowing it would be worse than the bug."""
    opened = []
    w = _bare_plate(on_open=opened.append)
    QTest.mouseDClick(w, Qt.LeftButton, Qt.NoModifier, w._well_center("B3"))
    assert opened == ["B3"]
    assert w.selected == "B3"


def test_a_double_click_in_compare_mode_toggles_and_never_opens(_app):
    """The new picker inherits nothing: clicking a chosen well twice quickly must un-choose it, and
    the second of those clicks arrives here as a double click."""
    opened = []
    w = _bare_plate(on_open=opened.append)
    w.set_tool("compare")
    QTest.mouseClick(w, Qt.LeftButton, Qt.NoModifier, w._well_center("C2"))
    assert w.compare_wells == ["C2"]
    QTest.mouseDClick(w, Qt.LeftButton, Qt.NoModifier, w._well_center("C2"))
    assert w.compare_wells == [], "the second fast click did not un-choose the well"
    assert opened == [], "the picker opened a well"


def test_shift_click_can_shrink_a_range_not_only_grow_it(_app):
    """Shift-click used to range from the PRIMARY and union into the existing set, so it could only
    ever grow: shift A1→A3 then shift A3→B1 selected A1 through B1. Ranging from the ANCHOR — the
    last plain or Ctrl click, which a Shift-click does not move — makes the gesture correctable."""
    w = _bare_plate()
    w.select("A1")
    w._apply_click_selection("A4", ctrl=False, shift=True)
    assert w.selected_wells == ["A1", "A2", "A3", "A4"]
    w._apply_click_selection("A2", ctrl=False, shift=True)      # the operator overshot; pull it back
    assert w.selected_wells == ["A1", "A2"], (
        f"the range could not be shrunk: {w.selected_wells}")


def test_a_shift_range_runs_in_plate_order_whichever_way_it_is_drawn(_app):
    """Dragging a range backwards must give the same set as forwards, in the order the plate reads.
    It used to return the anchor first and then the range, so B3→B1 came back as B3, B1, B2."""
    w = _bare_plate()
    w.select("B3")
    w._apply_click_selection("B1", ctrl=False, shift=True)
    assert w.selected_wells == ["B1", "B2", "B3"], w.selected_wells


def test_a_ctrl_click_moves_the_anchor_so_the_next_shift_ranges_from_it(_app):
    """The anchor is not frozen at the first selection: Ctrl-click sets it, which is what makes
    "click here, shift-click there" work anywhere on the plate."""
    w = _bare_plate()
    w.select("A1")
    w._apply_click_selection("B2", ctrl=True, shift=False)
    w._apply_click_selection("B4", ctrl=False, shift=True)
    assert w.selected_wells == ["B2", "B3", "B4"], w.selected_wells


# ==================================================================================================
# Plate layout — three complaints, each measured in pixels
# ==================================================================================================
#
# Measured on the operator's own 2000x1250 window BEFORE the fix: the plate widget was 390x310 while
# the diagram it draws is 378x252, so 29 px of blank widget sat above and below the diagram. The
# legend was 37 px under the diagram and 30 px over the "Add Multi-Well Capture" button, and the
# brush button's top edge was level with the widget's top, 29 px above the diagram's.


def _laid_out_panel(width=2000, height=1250):
    exp = _fake_exp()
    panel = _panel(exp=exp)
    panel.root.setAttribute(Qt.WA_DontShowOnScreen, True)
    panel.root.resize(width, height)
    panel.root.show()
    QApplication.processEvents()
    return panel


def _in_root(panel, widget):
    """``(x, y, w, h)`` of ``widget`` in the panel root's coordinates."""
    tl = widget.mapTo(panel.root, widget.rect().topLeft())
    return tl.x(), tl.y(), widget.width(), widget.height()


def _diagram_bounds(panel):
    """The drawn plate's top and bottom edges, in root coordinates — not the widget's."""
    plate = panel._plate
    body = plate._plate_rect()
    top = plate.mapTo(panel.root, plate.rect().topLeft()).y()
    return top + body.top(), top + body.bottom()


def test_the_plate_widget_is_the_size_of_the_plate_it_draws(_app):
    """The root cause of the other two. A widget taller than its diagram centres the diagram inside
    it, and the surplus becomes blank space that nothing can be lined up against."""
    panel = _laid_out_panel()
    plate = panel._plate
    top, bottom = _diagram_bounds(panel)
    widget_top = plate.mapTo(panel.root, plate.rect().topLeft()).y()
    slack_above = top - widget_top
    slack_below = (widget_top + plate.height()) - bottom
    assert slack_above <= plate._MARGIN + 1, f"{slack_above:.0f} px of blank widget above the plate"
    assert slack_below <= plate._MARGIN + 1, f"{slack_below:.0f} px of blank widget below the plate"


def test_the_legend_sits_against_the_plate_and_not_against_the_button(_app):
    """It is read against the plate, so it belongs to the plate. It used to sit 37 px below the
    diagram and 30 px above the capture button, which made it look like the button's caption."""
    panel = _laid_out_panel()
    _top, bottom = _diagram_bounds(panel)
    lx, ly, _lw, lh = _in_root(panel, panel._legend)
    _bx, by, _bw, _bh = _in_root(panel, panel._capture_btn)
    to_plate = ly - bottom
    to_button = by - (ly + lh)
    assert to_plate <= 12, f"the legend is {to_plate:.0f} px below the plate diagram"
    assert to_button > to_plate, (
        f"the legend is {to_plate:.0f} px from the plate but {to_button:.0f} px from the button")


def test_the_paint_button_lines_up_with_the_top_of_the_plate_diagram(_app):
    """The operator asked for the TOP EDGES to align. The button used to start at the top of the
    widget that draws the plate, which is 29 px above the plate itself."""
    panel = _laid_out_panel()
    top, _bottom = _diagram_bounds(panel)
    _bx, by, _bw, _bh = _in_root(panel, panel._brush_btn)
    assert abs(by - top) <= 1, f"the brush button starts at y={by} and the plate at y={top:.0f}"


def test_the_plate_name_input_is_the_same_size_as_the_other_inputs(_app):
    """It carried a 16px bold style, which made it half again as tall as every other field and made
    it read as a heading rather than as something editable.

    Asserted as a BINDING, not as a rendered number. The offscreen platform gives a QLineEdit and a
    QComboBox the same 24 px hint, so an equal-heights assertion passes here whatever the code does —
    it was the NATIVE style that returned 32 against 24 at the same font, which is what the operator
    saw. What can be checked in both is that the field is pinned to the combo's own height: drop the
    pin and the maximum goes back to unbounded.
    """
    panel = _laid_out_panel()
    title, combo = panel._title_lbl, panel._color_combo
    assert title.maximumHeight() == title.minimumHeight() == combo.sizeHint().height(), (
        f"the plate name is not pinned to the other inputs' height "
        f"({title.minimumHeight()}..{title.maximumHeight()} against {combo.sizeHint().height()})")
    assert title.font().pixelSize() == combo.font().pixelSize(), (
        "the plate name's text is a different size from the other inputs")
    assert title.height() == combo.height()


# --- the gate the operator applied is RECORDED on the experiment -----------------------------------
#
# The Gate and Counts tab produces the percent-positive column an operator copies into a figure. Until
# 2026-07-29 nothing in the application ever called ``Experiment.set_gate_settings``: the panel kept
# the threshold in its own widgets, and the index still wrote a "gate" key on every save — always the
# shipped default, whatever the operator had set. The file therefore asserted a method nobody used.

def test_the_threshold_the_operator_sets_is_recorded_on_the_experiment(_app, tmp_path):
    """Move the threshold and the quantity on the real panel; the experiment must hold both."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    assert exp.gate_is_set() is False, "no gate has been applied yet, so none is recorded yet"
    panel._right_tabs.setCurrentIndex(1)                    # Gate and Counts: loads and counts
    panel._gate_panel._threshold.setValue(777.0)
    combo = panel._gate_panel._quantity
    combo.setCurrentIndex(combo.findData("fl_raw"))
    assert exp.gate_is_set() is True
    assert exp.gate_settings()["threshold"] == 777.0, exp.gate_settings()
    assert exp.gate_settings()["quantity"] == "fl_raw", exp.gate_settings()


def test_a_stored_gate_is_restored_onto_the_panel_and_visiting_the_tab_does_not_reset_it(_app,
                                                                                         tmp_path):
    """The other direction, and the regression that makes the first one safe.

    Writing without restoring would be worse than not writing at all: opening a saved experiment and
    glancing at the tab would recount at the panel's shipped default and overwrite the stored
    threshold with it, so the figure's own number would be destroyed by looking at it.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    exp.set_gate_settings(threshold=777.0, quantity="fl_raw")
    panel = _compare_panel(exp)
    assert panel._gate_panel._threshold.value() == 777.0
    assert panel._gate_panel._quantity.currentData() == "fl_raw"
    panel._right_tabs.setCurrentIndex(1)                    # the visit that used to clobber it
    assert exp.gate_settings()["threshold"] == 777.0, exp.gate_settings()
    assert exp.gate_settings()["quantity"] == "fl_raw", exp.gate_settings()


def test_looking_at_the_tab_does_not_rewrite_the_wells_a_narrowed_gate_was_recorded_over(_app,
                                                                                          tmp_path):
    """The blocking half of the same defect, end to end and through the real plate.

    The recorded well set is the operand of a recorded percent-positive. It was written by
    ``_announce`` and read by nothing, and ``_announce`` ran on every rebuild — so opening the tab
    replaced the recorded wells with whatever the plate was selecting at that moment. Measured
    before the fix on this fixture: a gate recorded over A3 came back as A1, A3, A5 after one look.

    The plate's selection is left DIFFERENT from the recorded set on purpose, which is the whole
    point: the two are allowed to differ, and it is the record that must win.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    exp.set_gate_settings(threshold=777.0, quantity="fl_raw", selected_only=True, wells=["A3"])
    panel = _compare_panel(exp)
    assert panel._gate_panel.recorded_wells() == ["A3"], "the stored well set was not restored"
    panel._plate.select("A5")                               # ...and the plate now says something else
    panel._right_tabs.setCurrentIndex(1)
    assert exp.gate_settings()["wells"] == ["A3"], exp.gate_settings()
    assert panel._gate_panel.recorded_wells() == ["A3"]
    # The operator changing the gate DOES move it, or the guard above would just be "never write".
    panel._gate_panel._threshold.setValue(555.0)
    assert exp.gate_settings()["wells"] == ["A5"], exp.gate_settings()
    assert exp.gate_settings()["threshold"] == 555.0


def test_applying_a_gate_marks_the_experiment_unsaved_and_looking_at_the_tab_does_not(_app,
                                                                                      tmp_path):
    """The dirty signal is the reason ``set_gate_settings`` reports whether it changed.

    Revised 2026-07-29 with the read-only-visit fix. Showing the tab used to record the panel's
    shipped gate and report it as an unsaved change, so an experiment nobody had gated came away
    claiming "positive is above 1000 on corrected fluorescence" — the very thing
    ``Experiment.gate_is_set`` exists to keep out of the file. A gate is now recorded when the
    operator applies one and at no other time, so the FIRST visit is silent and moving the threshold
    is the first change.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    dirty = []
    panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                cluster_palette=PALETTE, on_dirty=lambda: dirty.append(1))
    panel._right_tabs.setCurrentIndex(1)
    assert dirty == [], "merely showing the tab reported an unsaved change nobody made"
    assert exp.gate_is_set() is False, "a gate nobody applied was written onto the experiment"
    panel._gate_panel._threshold.setValue(777.0)
    assert len(dirty) == 1, "the operator's own threshold was not reported as a change"
    assert exp.gate_is_set() is True
    before = len(dirty)
    panel._right_tabs.setCurrentIndex(0)
    panel._right_tabs.setCurrentIndex(1)                    # a second look at the same gate
    assert len(dirty) == before, "revisiting the tab reported a change nobody made"
    assert exp.gate_settings()["threshold"] == 777.0, exp.gate_settings()


def test_the_wells_a_narrowed_gate_covered_travel_with_it(_app, tmp_path):
    """"Selected wells only" makes the well set part of the gate, and the file is the only place it
    could be recorded."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    panel._plate.select("A3")
    panel._gate_panel._selected_only.setChecked(True)
    panel._right_tabs.setCurrentIndex(1)
    assert exp.gate_settings()["selected_only"] is True
    assert exp.gate_settings()["wells"] == ["A3"], exp.gate_settings()


def test_selected_wells_only_reads_the_wells_selected_on_the_plate(_app, tmp_path):
    """The tick box's own tooltip says "only the wells selected on the plate". It asked the plate for
    ``selected_ids()``, which no plate has ever had, so the guard around it was always false and the
    narrowed gate silently counted the whole plate. MEASURED both ways, with a well selected that is
    not the first one, so a mutation returning the first well cannot pass.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    panel._plate.select("A3")
    narrowed = [str(r["well_id"]) for r in panel._gate_records(selected_only=True)]
    assert narrowed == ["A3"], narrowed
    everything = [str(r["well_id"]) for r in panel._gate_records(selected_only=False)]
    assert everything == ["A1", "A3", "A5"], everything


def test_the_narrowed_gate_table_counts_only_the_selected_wells(_app, tmp_path):
    """...and it reaches the table the operator reads, not only the loader."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    panel._plate.select("A3")
    panel._right_tabs.setCurrentIndex(1)
    table = panel._gate_panel._table
    assert [table.item(r, 0).text() for r in range(table.rowCount())] == ["A1", "A3", "A5"]
    panel._gate_panel._selected_only.setChecked(True)
    assert [table.item(r, 0).text() for r in range(table.rowCount())] == ["A3"]


# ==================================================================================================
# The two cross-well tabs, wired into this window
# ==================================================================================================
#
# Phases 2 and 3 of the cross-well results design. Both panels are written and tested in their own
# files (``test_trends_panel.py``, ``test_figure_board_panel.py``); what is tested HERE is the
# WIRING, which is a different set of claims and the one this window has already got wrong twice:
#
#   * one threshold reaches every surface, and "no threshold" survives the journey as None,
#   * the new tabs cover the WHOLE PLATE, not the Compare Wells tab's chosen set,
#   * having them costs nothing until they are looked at,
#   * and the tab bar still reads with six tabs on it.

#: Every tab in the right-hand stack, in order. Asserted as a whole list rather than by membership:
#: the two new tabs were APPENDED so that every existing tab kept the index it already had, and an
#: insert that quietly renumbered Compare Wells and Time Course would pass a membership check.
_TAB_TITLES = ["Parameters", "Gate and Counts", "Compare Wells", "Time Course", "Trends",
               "Figure Board"]


def _tab_titles(panel):
    tabs = panel._right_tabs
    return [tabs.tabText(i) for i in range(tabs.count())]


def _show_tab(panel, title):
    """Bring a tab to the front by NAME, the way a click on it would, and return its index."""
    titles = _tab_titles(panel)
    assert title in titles, f"there is no {title!r} tab; the window has {titles}"
    index = titles.index(title)
    panel._right_tabs.setCurrentIndex(index)
    QApplication.processEvents()
    return index


def _view_read_spy(monkeypatch):
    """Every view record either reader is asked for, as ``(reader name, path)``.

    BOTH readers are patched. The gate and Trends read the per-cell columns alone
    (``read_view_obs``) while the Figure Board reads the whole record with its thumbnails
    (``read_view_record``), so watching one of them would call a tab that reads the other silent.
    Patched on :mod:`raman.session.well_view` itself, because both call sites import the function
    inside the call and will look the module attribute up.
    """
    from raman.session import well_view
    calls = []
    for name in ("read_view_record", "read_view_obs"):
        real = getattr(well_view, name)

        def _spy(path, _real=real, _name=name):
            calls.append((_name, str(path)))
            return _real(path)

        monkeypatch.setattr(well_view, name, _spy)
    return calls


def _trend_axis(panel, key):
    """Put the Trends chooser on one named field, so a test is never at the mercy of which field
    happens to be first in the catalog."""
    combo = panel._trends_panel._axis_combo
    for i in range(combo.count()):
        if combo.itemData(i).key == key:
            combo.setCurrentIndex(i)
            return
    raise AssertionError(f"no {key!r} axis in "
                         f"{[combo.itemData(i).key for i in range(combo.count())]}")


def _treated(exp, **agents):
    for well_id, agent in agents.items():
        exp.set_field(well_id, "treatment_agent", agent)
    return exp


# --- they are in the window ------------------------------------------------------------------------

def test_the_window_carries_six_tabs_with_the_new_two_appended_last(_app, tmp_path):
    panel = _compare_panel(_with_views(tmp_path, ["A1"]))
    assert _tab_titles(panel) == _TAB_TITLES, _tab_titles(panel)


def test_the_six_tabs_fit_the_tab_bar_at_the_operator_s_own_window_size(_app):
    """Six tabs is a lot. Measured at 2000x1250, the size the operator actually runs.

    Two separate failures are checked, because Qt's answer to a tab bar that does not fit depends on
    the style: it either elides the text in place (so a tab reads "Figure Bo…") or it puts scroll
    arrows on the bar and hides tabs off the end. The first is caught by comparing each tab's own
    rectangle with the width of the text it holds, the second by the bar's size hint against the
    width it was given.
    """
    panel = _laid_out_panel()
    tabs = panel._right_tabs
    bar = tabs.tabBar()
    assert bar.count() == len(_TAB_TITLES)
    assert bar.sizeHint().width() <= tabs.width(), (
        f"the six tabs want {bar.sizeHint().width()} px of a {tabs.width()} px tab widget, so the "
        f"bar will scroll")
    metrics = bar.fontMetrics()
    cramped = [(bar.tabText(i), bar.tabRect(i).width(), metrics.horizontalAdvance(bar.tabText(i)))
               for i in range(bar.count())
               if bar.tabRect(i).width() < metrics.horizontalAdvance(bar.tabText(i))]
    assert not cramped, f"tabs narrower than their own text, so the labels are elided: {cramped}"


# --- one gate, every surface -------------------------------------------------------------------------
#
# The rule: ``GatePanel.gate_settings`` is the one place any other surface in this window learns the
# threshold, a shipped default reports None, and a RESTORED gate reports itself. Both new tabs go
# through ``_gate_settings_for_trends``, which goes through ``_current_gate``, which is that one
# place. Two surfaces disagreeing about the threshold is the failure this window has already had
# twice, and it is silent: both numbers look like measurements.

def test_a_gate_nobody_applied_reaches_the_new_tabs_as_no_gate_and_never_as_a_zero(_app, tmp_path):
    """The control for the test below. A zero would be a threshold nobody set, and every cell in the
    plate is above it, so the figure would read "100% positive everywhere"."""
    panel = _compare_panel(_with_views(tmp_path, ["A1", "A3"]))
    assert panel._gate_settings_for_trends() is None
    assert panel._trends_panel._gate() is None
    assert panel._figure_board._gate_values() == (None, "fl")


def test_one_threshold_reaches_every_surface_in_the_window(_app, tmp_path):
    """Set it once, in the tab that owns it, and read it back off all four surfaces.

    Both the threshold and the readout are moved to values nothing else in this window defaults to,
    so a surface that kept a copy of its own cannot pass by coincidence.
    """
    panel = _compare_panel(_with_views(tmp_path, ["A1", "A3"]))
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(4321.0)
    combo = panel._gate_panel._quantity
    combo.setCurrentIndex(combo.findData("fl_raw"))
    assert panel._current_gate() == (4321.0, "fl_raw")
    assert panel._gate_settings_for_trends() == {"threshold": 4321.0, "quantity": "fl_raw"}
    assert panel._trends_panel._gate() == {"threshold": 4321.0, "quantity": "fl_raw"}
    assert panel._figure_board._gate_values() == (4321.0, "fl_raw")


def test_a_saved_gate_reaches_both_new_tabs_before_the_gate_tab_has_ever_been_shown(_app, tmp_path):
    """Opening a gated experiment and going straight to Trends or the Figure Board.

    ``GatePanel`` only computes when it is first shown, so the distinction it draws between a
    shipped default (report None) and a restored gate (report itself) is the whole reason this
    works. Without it the operator would open an experiment they had already gated at 4321 and find
    the two new tabs saying no threshold is set.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    exp.set_gate_settings(threshold=4321.0, quantity="fl_raw")
    panel = _compare_panel(exp)
    assert panel._right_tabs.currentIndex() == 0, "the Gate and Counts tab has been shown already"
    assert panel._trends_panel._gate() == {"threshold": 4321.0, "quantity": "fl_raw"}
    assert panel._figure_board._gate_values() == (4321.0, "fl_raw")


def test_the_gate_reaches_the_arithmetic_the_trend_is_drawn_from(_app, tmp_path):
    """End to end, through the real tab: the threshold set next door decides which cells count.

    Not "the panel remembers the number" but "the bars move when it moves". The three wells carry
    one cell each at 10, 20 and 30, so a threshold of 15 splits them two to one and a threshold of
    25 splits them one to two. Both are checked, so a trend hard-wired to either answer fails.
    """
    exp = _treated(_with_views(tmp_path, ["A1", "A3", "A5"]),
                   A1="DMSO", A3="Doxorubicin", A5="Doxorubicin")
    panel = _compare_panel(exp)
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(15.0)
    _show_tab(panel, "Trends")
    _trend_axis(panel, "treatment_agent")
    trend = panel._trends_panel.trend()
    assert trend["threshold"] == 15.0
    assert {g["label"]: g["pct_positive_mean_of_wells"] for g in trend["groups"]} == {
        "DMSO": 0.0, "Doxorubicin": 100.0}
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(25.0)
    _show_tab(panel, "Trends")
    trend = panel._trends_panel.trend()
    assert trend["threshold"] == 25.0
    assert {g["label"]: g["pct_positive_mean_of_wells"] for g in trend["groups"]} == {
        "DMSO": 0.0, "Doxorubicin": 50.0}


# --- what the new tabs are scoped to -------------------------------------------------------------------
#
# DECIDED, and stated here because it is the kind of thing that gets re-scoped by accident: both new
# tabs take the WHOLE PLATE. They do not share the Compare Wells tab's chosen set (the violet rings)
# and they are not narrowed by the gate table's "Selected wells only" box.
#
# Trends, because the question it answers is "how does percent positive move with the condition",
# and a bar drawn from a hand-picked subset with nothing on screen saying so is a figure that
# misreports its own n. Its own hint says every well carrying fluorescence is plotted.
#
# The Figure Board, because a figure has an ORDER and the chosen set has none: the board's ticked
# list is itself the panel order, dragged into place. Re-using a set that cannot express order would
# mean the operator arranges panels in one tab and the arrangement is thrown away by the other.

def test_the_new_tabs_cover_the_whole_plate_and_not_the_compare_tab_s_chosen_set(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    panel = _compare_panel(exp)
    _choose(panel, "A1")
    assert panel._plate.compare_wells == ["A1"], "the chosen set is not what this test thinks"
    assert [str(r["well_id"]) for r in panel._gate_records()] == ["A1", "A3", "A5"]
    assert panel._board_wells() == ["A1", "A3", "A5"]


def test_narrowing_the_gate_table_to_the_selected_wells_does_not_narrow_the_trend(_app, tmp_path):
    """The two tabs are deliberately scoped differently, and the narrowing is the harder direction.

    The gate table is a working surface an operator narrows to check one well; the trend is the
    figure. Carrying the tick box across would silently drop wells out of a plotted mean.
    """
    exp = _treated(_with_views(tmp_path, ["A1", "A3", "A5"]),
                   A1="DMSO", A3="Doxorubicin", A5="Doxorubicin")
    panel = _compare_panel(exp)
    panel._plate.select("A3")
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(15.0)
    panel._gate_panel._selected_only.setChecked(True)
    table = panel._gate_panel._table
    assert [table.item(r, 0).text() for r in range(table.rowCount())] == ["A3"], "not narrowed"
    _show_tab(panel, "Trends")
    _trend_axis(panel, "treatment_agent")
    assert panel._trends_panel.trend()["n_wells"] == 3


# --- the window opens no slower for having them ----------------------------------------------------------
#
# Measured while wiring this: constructing both panels costs about 7 ms of the whole Experiment
# panel's ~34 ms, and neither reads a record from disk until it is shown. That is the same shape as
# the four tabs already here — build the furniture, defer the disk — and it is what these two tests
# pin, because the cheap way to break it is one well-meaning ``reload()`` in the constructor.

def test_building_the_window_reads_no_well_record_from_disk(_app, tmp_path, monkeypatch):
    """...and the spy is shown to be able to see a read, or "nothing was read" is unfalsifiable."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    calls = _view_read_spy(monkeypatch)
    panel = _compare_panel(exp)
    QApplication.processEvents()
    assert calls == [], f"the window read records before anything was looked at: {calls}"
    _show_tab(panel, "Gate and Counts")
    assert calls, "the spy saw nothing even when a tab that does read was shown"


def test_the_new_tabs_read_nothing_while_another_tab_is_in_front(_app, tmp_path, monkeypatch):
    """A tab must not do expensive work while hidden. The gate moving is the interesting case: it is
    what both new tabs depend on, so a naive "recompute on every gate change" would read the plate
    off disk twice on every press of a spin box arrow."""
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    calls = _view_read_spy(monkeypatch)
    panel = _compare_panel(exp)
    _show_tab(panel, "Gate and Counts")
    assert calls, "the control read nothing, so this test cannot tell quiet from broken"
    calls.clear()
    _show_tab(panel, "Parameters")
    panel._gate_panel._threshold.setValue(4321.0)
    panel._get_experiment().set_field("A1", "treatment_agent", "Doxorubicin")
    QApplication.processEvents()
    assert calls == [], f"a hidden tab read the plate off disk: {calls}"


def test_showing_the_figure_board_picks_up_the_gate_and_the_records_together(_app, tmp_path):
    """The board is shown after the gate moved AND after a well was recorded, and has to be right
    about both.

    A5 is held back until after the window is built, because that is how a well is really recorded:
    by being opened and left while some other tab is in front. Each panel is then drawn from ITS OWN
    well's record, which is the crossed-wiring failure ``_board_records`` could have, since the wells
    are read in one batch on a worker thread and stitched back to their ids on the main one.
    """
    exp = _with_views(tmp_path, ["A1", "A3", "A5"])
    late = exp.wells.pop("A5")                    # recorded, but not yet when the window opened
    panel = _compare_panel(exp)
    board = panel._figure_board
    assert board._order == ["A1", "A3"], board._order
    exp.wells["A5"] = late
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(15.0)
    _show_tab(panel, "Figure Board")
    board._set_every_well(True)
    assert board.board_wells() == ["A1", "A3", "A5"]
    assert {wid: str(rec.get("well_id")) for wid, rec in board._records.items()} == {
        "A1": "A1", "A3": "A3", "A5": "A5"}
    assert board._gate_values() == (15.0, "fl")


def test_the_board_s_worker_reads_the_snapshot_taken_on_the_main_thread(_app, tmp_path):
    """``_board_records`` runs on a worker thread, so it must not walk the experiment container from
    there. ``_board_wells`` takes the snapshot on the main thread and replaces it whole; this proves
    the reader uses THAT and not the live container, by moving the container out from under it.
    """
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp)
    assert panel._board_wells() == ["A1", "A3"]
    exp.wells.clear()                                # the container moves while the worker is out
    got = [wid for wid, _rec in panel._board_records(["A1", "A3"])]
    assert got == ["A1", "A3"], got


# --- the plate is painted underneath them ------------------------------------------------------------
#
# The plate is in the LEFT pane, so it is on screen whatever tab is on the right, and the brush is
# armed from beside it. Both new tabs read the plate's parameters: Trends groups by them and the
# Figure Board labels its panels with them. So both go stale while they are visible, which is the one
# case "refresh when it becomes visible" does not cover.

def _paint_across(panel, source, *targets):
    """Arm the brush, pick a source well up, drag over the targets, release. A real stroke: the
    release is what the refresh hangs off, and a test that called the handlers directly would not
    prove the plate reports the end of one."""
    plate = _shown_plate(panel)
    panel._brush_btn.setChecked(True)
    panel._on_tool_changed()
    QTest.mousePress(plate, Qt.LeftButton, Qt.NoModifier, plate._well_center(source))
    for wid in targets:
        QTest.mouseMove(plate, plate._well_center(wid))
    QTest.mouseRelease(plate, Qt.LeftButton, Qt.NoModifier,
                       plate._well_center(targets[-1] if targets else source))
    QApplication.processEvents()


def test_the_plate_reports_the_end_of_a_paint_stroke_and_not_the_end_of_a_click(_app):
    """The hook is the plate saying a STROKE finished. An ordinary selection click is not a stroke,
    and reporting one would call every listener on every click anywhere on the plate."""
    ends = []
    plate = ep._PlateWidget(well_ids=plate_well_ids(), status_of=lambda _w: "empty",
                            cluster_palette=PALETTE, on_select=lambda _w: None,
                            on_paint=lambda *_a: None, on_paint_end=lambda: ends.append(1))
    plate.resize(520, 340)
    plate.show()
    QTest.mouseClick(plate, Qt.LeftButton, Qt.NoModifier, plate._well_center("A1"))
    assert ends == [], "an ordinary selection click was reported as a paint stroke"
    plate.set_tool("paint")
    QTest.mouseClick(plate, Qt.LeftButton, Qt.NoModifier, plate._well_center("A1"))
    assert ends == [1], "the end of a real stroke was not reported"


def test_painting_a_condition_onto_a_well_moves_it_on_the_trend_that_is_on_screen(_app, tmp_path):
    """A5 starts with no treatment recorded, so it is not on a bar at all. Painting A3's
    Doxorubicin onto it has to put it on that bar while the operator is looking at the plot."""
    exp = _treated(_with_views(tmp_path, ["A1", "A3", "A5"]), A1="DMSO", A3="Doxorubicin")
    panel = _compare_panel(exp)
    _show_tab(panel, "Gate and Counts")
    panel._gate_panel._threshold.setValue(15.0)
    _show_tab(panel, "Trends")
    _trend_axis(panel, "treatment_agent")
    grouped = {g["label"]: [w["well_id"] for w in g["wells"]]
               for g in panel._trends_panel.trend()["groups"]}
    assert grouped == {"DMSO": ["A1"], "Doxorubicin": ["A3"]}, grouped
    _paint_across(panel, "A3", "A5")
    assert exp.resolve_field("A5", "treatment_agent")[0] == "Doxorubicin", "the paint did not land"
    grouped = {g["label"]: [w["well_id"] for w in g["wells"]]
               for g in panel._trends_panel.trend()["groups"]}
    assert grouped == {"DMSO": ["A1"], "Doxorubicin": ["A3", "A5"]}, grouped


def _panel_pixels(board, well_id):
    """The bytes of the picture ON the board's panel for one well, read off the widget.

    Off the WIDGET, and this is the whole point of the test below. ``panel_label`` resolves the
    field live every time it is asked, so it reports the new value whether or not anything was
    redrawn — asserting on it left the guard untestable, and the mutation that removed the redraw
    passed. The label is drawn INTO the panel's picture, so the picture is where "on screen" lives.
    """
    image = board.panel_image(well_id)
    assert image is not None, f"{well_id} has no picture on the board"
    return bytes(image.constBits())


def test_painting_relabels_the_figure_board_that_is_on_screen(_app, tmp_path):
    exp = _treated(_with_views(tmp_path, ["A1", "A3", "A5"]), A1="DMSO", A3="Doxorubicin")
    panel = _compare_panel(exp)
    _show_tab(panel, "Figure Board")
    board = panel._figure_board
    board._set_every_well(True)
    board._label_by.setCurrentIndex(board._label_by.findData("treatment_agent"))
    assert board.panel_label("A5") == "A5  Not Set", board.panel_label("A5")
    before = _panel_pixels(board, "A5")
    untouched = _panel_pixels(board, "A1")
    _paint_across(panel, "A3", "A5")
    assert board.panel_label("A5") == "A5  Doxorubicin", board.panel_label("A5")
    assert _panel_pixels(board, "A5") != before, (
        "the panel on screen still carries the label it was drawn with before the paint")
    assert _panel_pixels(board, "A1") == untouched, (
        "a well the stroke never touched was redrawn differently")


def test_a_stroke_that_wrote_nothing_redraws_nothing(_app, tmp_path):
    """Pressing the brush on its source well picks parameters up and writes none, and so does a
    stroke over a well that already has its own. Redrawing the board takes 52 ms over a full plate,
    so a stroke that changed nothing must not pay it."""
    exp = _treated(_with_views(tmp_path, ["A1", "A3", "A5"]), A1="DMSO", A3="Doxorubicin")
    panel = _compare_panel(exp)
    _show_tab(panel, "Figure Board")
    board = panel._figure_board
    board._set_every_well(True)
    drawn = []
    board._redraw = lambda *_a, _d=drawn: _d.append(1)
    _paint_across(panel, "A3")                       # picked a source up, wrote nothing
    assert drawn == [], "a stroke that wrote nothing redrew the board"
    _paint_across(panel, "A3", "A1")                 # A1 already has DMSO, so the brush skips it
    assert drawn == [], "a stroke the brush declined to apply redrew the board"
    _paint_across(panel, "A3", "A5")                 # ...and one that DOES write, so this is not
    assert drawn, "a stroke that wrote a parameter did not redraw the board"


def test_leaving_the_compare_tab_for_either_new_tab_disarms_the_well_picker(_app, tmp_path):
    """The picker's button lives in the Compare Wells tab, so an armed mode nobody can see is how
    "the plate stopped working" happens. The rule predates these two tabs; what is checked here is
    that the two new branches were added AFTER the disarm and not in front of it."""
    for title in ("Trends", "Figure Board"):
        panel = _compare_panel(_with_views(tmp_path, ["A1"]))
        _show_compare_tab(panel)
        panel._select_wells_btn.click()
        assert panel._select_wells_btn.isChecked(), title
        _show_tab(panel, title)
        assert not panel._select_wells_btn.isChecked(), title
