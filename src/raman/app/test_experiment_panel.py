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


def test_open_button_is_primary_when_enabled_and_helper_text_when_not(_app):
    panel = _panel()
    panel._plate.select("A1")            # acquired -> enabled + primary accent styling
    assert panel._open_btn.isEnabled() is True
    assert panel._open_btn.styleSheet() != ""
    panel._plate.select("C3")            # empty, and no experiment open -> disabled + a "why" label
    assert panel._open_btn.isEnabled() is False
    # With no experiment there is nowhere to put anything, so nothing is openable. (Inside an
    # experiment the rule is the opposite — see test_open_is_offered_for_any_well_of_an_open_experiment.)
    assert "select a well" in panel._open_btn.text().lower()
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


def test_make_group_from_selection_creates_it_and_switches_scope(_app, monkeypatch):
    from qtpy.QtWidgets import QInputDialog
    exp = new_experiment("x", experiment_id="e")
    _fresh_wells(exp, ("B1", "B2", "B3"))
    exp.set_active("B1")
    panel = _panel(exp=exp)
    panel._plate.select("B1")
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)
    panel._plate._apply_click_selection("B3", ctrl=True, shift=False)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Dox 200nM", True)))
    panel._on_make_group()
    assert exp.groups.get("Dox 200nM", {}).get("wells") == ["B1", "B2", "B3"]
    assert panel._edit_scope == "group:Dox 200nM"                          # editor switched to the group
    assert "Group defaults — Dox 200nM" in panel._editor_heading.text()
    assert panel._scope_combo.findData("group:Dox 200nM") >= 0             # selectable in the scope combo


def test_editing_at_group_scope_cascades_to_all_members(_app, monkeypatch):
    from qtpy.QtWidgets import QInputDialog
    exp = new_experiment("x", experiment_id="e")
    _fresh_wells(exp, ("B1", "B2"))
    exp.set_active("B1")
    panel = _panel(exp=exp)
    panel._plate.select("B1")
    panel._plate._apply_click_selection("B2", ctrl=True, shift=False)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("G", True)))
    panel._on_make_group()                                                 # now in group scope
    wdg, _kind = panel._field_inputs["treatment_agent"]
    wdg.setCurrentText("Doxorubicin")
    panel._on_field_edit("treatment_agent")
    assert exp.groups["G"]["metadata"]["treatment_agent"] == "Doxorubicin"
    assert exp.resolve_field("B1", "treatment_agent") == ("Doxorubicin", "group:G")
    assert exp.resolve_field("B2", "treatment_agent") == ("Doxorubicin", "group:G")
    assert panel._source_badges["treatment_agent"].text() == "set"        # group edit-mode badge


def test_well_scope_badge_shows_group_inheritance(_app):
    exp = new_experiment("x", experiment_id="e")
    exp.add_well(WellHandle("B1"))
    exp.set_active("B1")
    exp.add_group("G", ["B1"])
    exp.set_group_field("G", "media", "DMEM")
    panel = _panel(exp=exp)
    panel._plate.select("B1")                                             # well scope
    assert panel._source_badges["media"].text() == "group"               # value came from the group


def test_group_member_reads_as_configured_on_the_plate(_app):
    exp = new_experiment("x", experiment_id="e")
    exp.add_well(WellHandle("C1"))                                        # empty well...
    exp.set_active("C1")
    exp.add_group("G", ["C1"])                                            # ...but in a group
    panel = _panel(exp=exp)
    assert panel._plate.color_for("C1") == ep._status_color("configured")  # configured, not empty


# ==================================================================================================
# "Set up well…" — attaching images to a well (multi-well design §7)
# ==================================================================================================
#
# This is the action whose absence pinned the app to one well: with no way to attach a brightfield to
# A3, the only well that could ever hold data was whichever session happened to be open. The panel
# stays Qt-only — the file picker and the header probe are INJECTED, so this runs headless with no
# tiffs on disk.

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
    panel._setup_btn.click()
    src = exp.well("A5").source
    assert src == {"kind": "file", "bf": "/img/A5_BF.tif", "fl": "/img/A5_FL.tif"}
    assert exp.well_status_of("A5") == "imaged"


def test_set_up_well_accepts_a_brightfield_with_no_fluorescence(_app):
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif", "fl": None})
    panel._plate.select("A5")
    panel._setup_btn.click()
    assert exp.well("A5").source == {"kind": "file", "bf": "/img/A5_BF.tif"}


def test_set_up_well_refuses_a_fluorescence_image_that_does_not_match_the_brightfield(_app):
    """Caught HERE, at the moment the mistake is made, rather than surfacing much later as a
    misaligned overlay or a per-cell readout sampled from the wrong pixels. Nothing is recorded."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif", "fl": "/img/other_FL.tif"},
                         shapes={"/img/A5_BF.tif": (600, 800), "/img/other_FL.tif": (512, 512)})
    panel._plate.select("A5")
    panel._setup_btn.click()
    assert exp.well("A5").source == {}, "a mismatched pair must not be recorded"
    assert "match" in panel._breadcrumb.text().lower()


def test_set_up_well_needs_exactly_one_selected_well(_app):
    """Images belong to ONE well, so unlike a metadata edit this action does not bulk-apply. The
    button disables rather than silently attaching the same brightfield to every selected well."""
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/x.tif"})
    panel._plate.select("A5")
    assert panel._setup_btn.isEnabled() is True
    panel._plate._apply_click_selection("A1", ctrl=True, shift=False)   # now two selected
    assert panel._setup_btn.isEnabled() is False
    panel._setup_btn.click()                                            # disabled → swallowed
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
    assert panel._setup_btn.isEnabled() is False
    panel._setup_btn.click()
    assert exp.well("A1").source == {}


def test_cancelling_the_picker_records_nothing(_app):
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked=None)              # the operator dismissed the dialog
    panel._plate.select("A5")
    panel._setup_btn.click()
    assert exp.well("A5").source == {}


def test_set_up_well_fires_on_dirty_so_the_experiment_is_persisted(_app):
    fired = []
    exp = _imaged_exp()
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif"}, on_dirty=lambda: fired.append(1))
    panel._plate.select("A5")
    panel._setup_btn.click()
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


def test_open_button_is_enabled_for_a_well_that_has_images_but_no_bundle(_app):
    """The images-only well is precisely the one the operator wants to open next — to segment it."""
    panel = _setup_panel()
    panel._plate.select("A3")
    assert panel._open_btn.isEnabled() is True
    assert "A3" in panel._open_btn.text()
    # A5 is empty, but this experiment has a folder — so it IS openable, and opening it is how it
    # gets its images.
    panel._plate.select("A5")
    assert panel._open_btn.isEnabled() is True


def test_set_up_well_refuses_when_the_experiment_has_no_folder(_app):
    """Without an experiment folder there is nowhere to persist an image source — experiment_meta,
    the legacy single-session carrier, does not serialise it — so the attachment would silently
    vanish on save. Refuse and say what to do instead."""
    exp = _imaged_exp(folder=None)
    panel = _setup_panel(exp, picked={"bf": "/img/A5_BF.tif"})
    panel._plate.select("A5")
    panel._setup_btn.click()
    assert exp.well("A5").source == {}, "an unpersistable source must not be recorded"
    assert "new experiment" in panel._breadcrumb.text().lower()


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
    panel._open_btn.click()                       # must not raise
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
    assert exp.captures == {} and "new experiment" in panel._breadcrumb.text().lower()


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
# "Compare Wells…" — side by side from the view records (multi-well design §10)
# ==================================================================================================

def _compare_panel(exp, shown, view_files=None):
    return ep._ExperimentPanel(
        get_experiment=lambda: exp, on_open_well=lambda _w: None, cluster_palette=PALETTE,
        show_comparison=lambda result, images: shown.append((result, images)))


def _with_views(tmp_path, wells, capture=None):
    """An experiment whose wells have REAL view records on disk."""
    import numpy as np
    from raman.session.well_view import write_view_record
    e = new_experiment(name="Fake", experiment_id="testexp")
    e.folder = str(tmp_path)
    for i, wid in enumerate(wells):
        st = {"bf_img": np.zeros((20, 30), dtype=np.float32), "fl": {"stack": np.ones((20, 30))},
              "mosaic_cells": [{"id": 1, "x": 1.0, "y": 1.0, "area_px": 100.0,
                                "fl": 10.0 * (i + 1), "fl_raw": 20.0, "excluded": False}],
              "labels": np.zeros((20, 30), dtype=np.int32), "um_per_px": 0.65}
        path = tmp_path / f"{wid}.npz"
        write_view_record(st, str(path), well_id=wid, capture_id=capture)
        h = e.ensure_well(wid)
        h.source = {"kind": "file", "bf": f"/img/{wid}.tif"}
        h.view_path = str(path)
    return e


def test_compare_is_disabled_until_two_wells_with_records_are_selected(_app, tmp_path):
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp, [])
    panel._plate.select("A1")
    assert panel._compare_btn.isEnabled() is False, "one well is not a comparison"
    panel._plate._apply_click_selection("A3", ctrl=True, shift=False)
    assert panel._compare_btn.isEnabled() is True


def test_a_well_that_was_never_opened_has_no_record_to_compare(_app, tmp_path):
    """A view record only exists once a well has been opened and left. Wells without one are skipped
    rather than shown as empty columns."""
    exp = _with_views(tmp_path, ["A1", "A3"])
    exp.ensure_well("A5").source = {"kind": "file", "bf": "/img/A5.tif"}   # never opened
    panel = _compare_panel(exp, [])
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A5", ctrl=True, shift=False)
    assert panel._compare_btn.isEnabled() is False


def test_comparing_two_wells_passes_summaries_and_images_to_the_viewer(_app, tmp_path):
    shown = []
    exp = _with_views(tmp_path, ["A1", "A3"])
    panel = _compare_panel(exp, shown)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A3", ctrl=True, shift=False)
    panel._compare_btn.click()
    assert shown, "the viewer was never opened"
    result, images = shown[0]
    assert [w["well_id"] for w in result["wells"]] == ["A1", "A3"]
    assert result["ratio"] == pytest.approx(2.0)          # medians 10 and 20
    assert set(images) == {"A1", "A3"} and images["A1"]["bf"] is not None


def test_separately_imaged_wells_are_reported_as_not_comparable(_app, tmp_path):
    shown = []
    exp = _with_views(tmp_path, ["A1", "A3"])              # no shared capture
    panel = _compare_panel(exp, shown)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A3", ctrl=True, shift=False)
    panel._compare_btn.click()
    verdict = shown[0][0]["comparability"]
    assert verdict["comparable"] is False and "exposure" in verdict["reason"].lower()


def test_wells_from_one_capture_are_reported_as_comparable(_app, tmp_path):
    shown = []
    exp = _with_views(tmp_path, ["A1", "A3"], capture="cap_001")
    panel = _compare_panel(exp, shown)
    panel._plate.select("A1")
    panel._plate._apply_click_selection("A3", ctrl=True, shift=False)
    panel._compare_btn.click()
    assert shown[0][0]["comparability"]["comparable"] is True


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


def test_open_is_offered_for_any_well_of_an_open_experiment(_app):
    """An empty well is openable — that is how it gets its images. Gating on images left the operator
    unable to reach the well they had just selected."""
    exp = _imaged_exp(folder="/tmp/e.rexp")
    panel = _panel_with_folder(exp)
    panel._plate.select("A5")                       # empty
    assert panel._open_btn.isEnabled() is True
    assert "A5" in panel._open_btn.text()


def test_open_is_not_offered_without_an_experiment(_app):
    exp = _imaged_exp(folder=None)
    panel = _panel_with_folder(exp)
    panel._plate.select("A5")                       # empty, and nowhere to put anything
    assert panel._open_btn.isEnabled() is False


def _panel_with_folder(exp):
    return ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                               cluster_palette=PALETTE)
