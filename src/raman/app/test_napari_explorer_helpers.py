"""Unit tests for the pure leaf helpers lifted out of ``napari_explorer.main()`` in the
Phase-B decomposition (series B4; see ``docs/CODEBASE_HEALTH.md``).

These functions were previously nested closures inside the ~3.3k-line ``main()`` builder, so they
could not be exercised without booting the whole napari app. ``symtable`` proved them
self-contained (zero free variables), which is exactly why they could move to module scope with
their call sites unchanged. Characterization tests: they lock in the *existing* behaviour so the
lift is provably behaviour-preserving and the helpers can't silently regress as decomposition
continues.
"""
import types

import numpy as np
import pytest

from raman.app import napari_explorer as ne


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """Turn any un-stubbed modal dialog into a LOUD failure instead of a hang.

    ``dialogs.error`` / ``info`` / ``confirm`` all funnel into ``dialogs._message_box``, which calls
    ``QMessageBox.exec_()`` — a modal loop with nothing offscreen to close it. A test that reaches one
    by accident does not fail, it HANGS, and a hung test is indistinguishable from a slow one: that is
    how a mutation run stalls silently instead of going red (it happened while writing these). Tests
    that WANT a dialog stub the public function above this seam, so this fixture never sees them.
    """
    from raman.app import dialogs

    def _boom(owner, kind, text, *a, **k):
        raise AssertionError(f"an un-stubbed modal {kind} dialog was opened: {text!r}")

    monkeypatch.setattr(dialogs, "_message_box", _boom)


class TestSilhouetteIndicatorHtml:
    """``_silhouette_indicator_html`` — maps a silhouette score to a colored dot + descriptor using the
    Kaufman & Rousseeuw (1990) interpretation thresholds. These are SCIENTIFIC thresholds surfaced in the
    Help tab, so pin the exact boundaries (strict ``>``) and the color codes."""

    def test_strong_above_0_7(self):
        html = ne._silhouette_indicator_html(0.8)
        assert "Strong Clustering" in html and "#2ca02c" in html and "●" in html

    def test_reasonable_between_0_5_and_0_7(self):
        html = ne._silhouette_indicator_html(0.6)
        assert "Reasonable Clustering" in html and "#7fbf3f" in html

    def test_weak_between_0_25_and_0_5(self):
        html = ne._silhouette_indicator_html(0.3)
        assert "Weak Clustering" in html and "#ff9f00" in html

    def test_poor_at_or_below_0_25(self):
        html = ne._silhouette_indicator_html(0.1)
        assert "Poor Clustering" in html and "#d62728" in html

    def test_boundaries_are_strict_greater_than(self):
        # 0.7 is NOT > 0.7 -> reasonable, not strong; 0.5 is NOT > 0.5 -> weak, not reasonable;
        # 0.25 is NOT > 0.25 -> poor. Pin the exact strict-inequality thresholds.
        assert "Reasonable Clustering" in ne._silhouette_indicator_html(0.7)
        assert "Weak Clustering" in ne._silhouette_indicator_html(0.5)
        assert "Poor Clustering" in ne._silhouette_indicator_html(0.25)

    def test_non_finite_is_na_gray(self):
        html = ne._silhouette_indicator_html(np.nan)
        assert "N/A" in html and "gray" in html


class TestColorForCid:
    """``_color_for_cid`` — the group/selection palette: red for group A, green for group B, cyan for the
    live selection, gray otherwise. Reads only the passed ``ctx``'s selection sets. Priority (checked in
    order) is group_a > group_b > selected > default."""

    @staticmethod
    def _ctx(a=(), b=(), sel=()):
        return types.SimpleNamespace(group_a=set(a), group_b=set(b), selected=set(sel))

    def test_group_a_is_red(self):
        assert ne._color_for_cid(1, self._ctx(a={1})) == (214, 39, 40, 200)

    def test_group_b_is_green(self):
        assert ne._color_for_cid(2, self._ctx(b={2})) == (44, 160, 44, 200)

    def test_selected_is_cyan(self):
        assert ne._color_for_cid(3, self._ctx(sel={3})) == (0, 200, 255, 200)

    def test_default_is_gray(self):
        assert ne._color_for_cid(9, self._ctx(a={1}, b={2}, sel={3})) == (80, 80, 80, 160)

    def test_group_a_wins_over_selected(self):
        # A cell in BOTH group A and the live selection colors as group A (red) — group_a is checked first.
        assert ne._color_for_cid(5, self._ctx(a={5}, sel={5})) == (214, 39, 40, 200)

    def test_group_b_wins_over_selected(self):
        assert ne._color_for_cid(6, self._ctx(b={6}, sel={6})) == (44, 160, 44, 200)


class TestStartupSplash:
    """The startup splash's progress bar is advanced by ``_t_mark`` via ``_SPLASH_STAGES``. These pin
    the two ways that wiring can silently rot: a stage key that no longer matches a real ``_t_mark``
    milestone (the bar would stop advancing), and non-monotonic / non-terminal percentages."""

    def test_every_stage_key_is_a_real_t_mark_message(self):
        # If a _t_mark("…") message is renamed without updating _SPLASH_STAGES, the bar silently stops
        # at that milestone. Pin every stage key to an actual _t_mark call in the source.
        import inspect
        src = inspect.getsource(ne)
        for key in ne._SPLASH_STAGES:
            assert f'_t_mark("{key}")' in src, (
                f"_SPLASH_STAGES key {key!r} has no matching _t_mark(...) call — the splash bar would "
                "stop advancing at that stage. Update the key (or the _t_mark message) to match.")

    def test_percentages_are_monotonic_and_reach_100(self):
        pcts = [pct for pct, _ in ne._SPLASH_STAGES.values()]
        assert pcts == sorted(pcts), "startup stages must advance the bar forward, never backward"
        assert pcts[-1] == 100 and 0 <= pcts[0] <= pcts[-1]

    def test_splash_step_is_a_safe_noop_without_a_splash(self, monkeypatch):
        # In unit tests and under the headless capture harness there is no splash; a milestone must
        # never raise. Guards the `_SPLASH is None` short-circuit.
        monkeypatch.setattr(ne, "_SPLASH", None)
        ne._splash_step("napari.Viewer() object constructed")   # a real key, still a no-op
        ne._splash_step("not even a milestone")
        ne._close_splash()                                      # also a no-op when there is no splash


# ---- _reveal_oriented: synchronous, ordered swap+orient (no un-rotated / blank flash) 2026-07-18 --

def test_reveal_oriented_holds_then_shows_then_reapplies_in_order():
    calls = []
    hold = lambda: calls.append("hold")
    show = lambda c: calls.append(("show", c))
    reapply = lambda: calls.append("reapply")
    ne._reveal_oriented("PANEL", show, hold=hold, reapply=reapply)
    # hold BEFORE show BEFORE reapply, and reapply runs synchronously (not deferred).
    assert calls == ["hold", ("show", "PANEL"), "reapply"]


def test_reveal_oriented_never_holds_paint_without_a_releaser():
    # If there is no reapply to release the paint-hold, it must NOT hold (else the BF stays blank).
    calls = []
    ne._reveal_oriented("PANEL", lambda c: calls.append("show"),
                        hold=lambda: calls.append("hold"), reapply=None)
    assert "hold" not in calls and calls == ["show"]


def test_reveal_oriented_survives_a_reapply_error():
    # A failing reapply must not propagate out of the switch (guarded), but show still happens.
    shown = []
    def _boom():
        raise RuntimeError("orient blew up")
    ne._reveal_oriented("PANEL", lambda c: shown.append(c), hold=lambda: None, reapply=_boom)
    assert shown == ["PANEL"]


def test_switch_handlers_apply_orientation_synchronously_not_deferred():
    import os
    src = open(os.path.join(os.path.dirname(ne.__file__), "napari_explorer.py"),
               encoding="utf-8").read()
    # The three mode switches route through the synchronous helper; the old per-switch
    # singleShot(0, reapply) (which let the un-rotated / blank frame flash) is gone.
    assert src.count("_reveal_oriented(central, _show_central_override") >= 3
    assert "singleShot(0, _ro_ex)" not in src
    assert "singleShot(0, _ro)" not in src


# ---- _make_experiment_controller: module-level Experiment-tab controller factory (Phase-2 Task 1) --
# Lifted to module scope (like _make_analysis_panel_controller) so wiring the Experiment mode into main()
# costs it only a compact construction + a ModeSpec/styler/register line, not a full closure body. These
# exercise the factory's contract with FAKE deps — no napari, no real session, no window objects.


def _experiment_controller_deps():
    """Fake keyword-only deps for ``_make_experiment_controller`` + a call recorder."""
    import types as _t
    calls = {"shown": [], "styled": [], "opened_tw": 0, "opened_ew": 0, "routed": []}
    deps = dict(
        cluster_palette=[(1, 2, 3, 255)],
        show_central_override=lambda w: calls["shown"].append(w),
        set_active_mode_style=lambda name: calls["styled"].append(name),
        open_targeting_setup_window=lambda: calls.__setitem__("opened_tw", calls["opened_tw"] + 1),
        open_explore_window=lambda: calls.__setitem__("opened_ew", calls["opened_ew"] + 1),
        router=_t.SimpleNamespace(switch=lambda m: calls["routed"].append(m)),
        targeting_window=_t.SimpleNamespace(),
        explore_window=_t.SimpleNamespace(),
    )
    return deps, calls


def _qapp():
    from qtpy.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_make_experiment_controller_is_keyword_only():
    import inspect
    sig = inspect.signature(ne._make_experiment_controller)
    assert sig.parameters, "factory takes injected deps"
    assert all(p.kind == inspect.Parameter.KEYWORD_ONLY for p in sig.parameters.values()), (
        "every dep is keyword-only (mirrors _make_analysis_panel_controller)")


def test_make_experiment_controller_build_widget_returns_qwidget():
    _qapp()
    from qtpy.QtWidgets import QWidget
    deps, _ = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    assert isinstance(ctrl.build_widget(), QWidget)


def test_make_experiment_controller_switch_enters_experiment_mode():
    _qapp()
    from qtpy.QtWidgets import QWidget
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    ctrl.switch()
    # Switch shows the panel centrally and marks the Experiment mode active in the menubar.
    assert len(calls["shown"]) == 1 and isinstance(calls["shown"][0], QWidget)
    assert calls["styled"] == ["Experiment"]


def test_make_experiment_controller_open_routes_to_targeting_on_success(monkeypatch):
    _qapp()
    from raman.session import experiment as _exp
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    monkeypatch.setattr(_exp, "swap_active", lambda exp, wid, drv: {"well_id": wid})
    ctrl.on_open_well("A1")
    # Both windows are ensured built BEFORE the swap; a successful swap routes to Targeting Setup.
    assert calls["opened_tw"] == 1 and calls["opened_ew"] == 1
    assert calls["routed"] == ["Targeting Setup"]


def test_make_experiment_controller_open_guarded_abort_does_not_route(monkeypatch):
    _qapp()
    from raman.session import experiment as _exp
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    monkeypatch.setattr(_exp, "swap_active", lambda exp, wid, drv: None)   # guarded abort
    ctrl.on_open_well("A1")
    assert calls["routed"] == [], "a guarded-abort swap (None) leaves the active well / mode unchanged"


def test_make_experiment_controller_hydrates_metadata_from_the_session(monkeypatch):
    """A loaded session carrying ``experiment_meta`` re-hydrates the Experiment container: plate defaults
    cascade and per-well overrides re-appear (the load side of the persistence round-trip)."""
    _qapp()
    import types
    from raman.core.app_state import AppState
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    st = AppState()
    st["experiment_meta"] = {"name": "Dox #3", "plate_meta": {"cell_type": "Huh7"},
                             "wells": {"B1": {"treatment": "Dox 200nM"}}}
    deps, _ = _experiment_controller_deps()
    deps["targeting_window"] = types.SimpleNamespace(_state=st)
    ctrl = ne._make_experiment_controller(**deps)
    exp = ctrl.get_experiment()
    assert exp.name == "Dox #3"
    assert exp.resolve_field("A2", "cell_type") == ("Huh7", "plate")     # plate default cascades
    assert exp.resolve_field("B1", "treatment") == ("Dox 200nM", "well")  # per-well override restored


def test_make_experiment_controller_edit_persists_experiment_meta(monkeypatch):
    """The save side: editing a field in the Experiment tab writes the container's metadata into the
    SAVABLE ``experiment_meta`` state key AND fires the AppState dirty hook (session marked dirty)."""
    _qapp()
    import types
    from raman.core.app_state import AppState
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    st = AppState()
    fired = []
    st._dirty_cb = fired.append
    deps, _ = _experiment_controller_deps()
    deps["targeting_window"] = types.SimpleNamespace(_state=st)
    ctrl = ne._make_experiment_controller(**deps)
    root = ctrl.build_widget()
    panel = root._experiment_panel
    panel._plate.select("A1")
    wdg, _kind = panel._field_inputs["cell_type"]
    wdg.setCurrentText("Huh7")
    panel._on_field_edit("cell_type")
    meta = st.get("experiment_meta") or {}
    assert meta.get("wells", {}).get("A1", {}).get("cell_type") == "Huh7"
    assert "experiment_meta" in fired                                    # the write marked the session dirty


def test_experiment_mode_is_wired_first_into_the_menubar():
    """Static guard on the Phase-2 wiring (main() can't be exercised without booting): the Experiment
    ModeSpec is FIRST — so the menubar reads File · Experiment · Targeting Setup · Explore · Results —
    and it is registered as a central-swap mode + carries a styler tuple. Mirrors the source-grep style
    of test_switch_handlers_apply_orientation_synchronously_not_deferred above."""
    import os
    src = open(os.path.join(os.path.dirname(ne.__file__), "napari_explorer.py"),
               encoding="utf-8").read()
    i_exp = src.index('ModeSpec("Experiment"')
    i_tgt = src.index('ModeSpec("Targeting Setup"')
    assert i_exp < i_tgt, "Experiment must be the FIRST ModeSpec (left of Targeting Setup)"
    assert '_mode_router.register("Experiment", _experiment_controller.switch, kind="central")' in src
    assert '("Experiment", _mode_handle.actions["Experiment"], "&Experiment")' in src


class TestExperimentFolderName:
    """``_experiment_folder_name`` — the operator names an experiment and that name becomes a
    DIRECTORY, so it is sanitised rather than handed to the filesystem verbatim."""

    def test_a_plain_name_just_gains_the_suffix(self):
        assert ne._experiment_folder_name("Dox dose response") == "Dox dose response.rexp"

    def test_path_separators_and_reserved_characters_are_replaced(self):
        # "Dox 200nM / 24h" would otherwise create a nested directory, silently putting the
        # experiment somewhere the operator did not choose.
        out = ne._experiment_folder_name('Dox 200nM / 24h: run "2"?')
        assert "/" not in out and ":" not in out and '"' not in out and "?" not in out
        assert out.endswith(".rexp")

    def test_a_backslash_is_replaced_too(self):
        assert "\\" not in ne._experiment_folder_name(r"plate\one")

    def test_trailing_dots_and_spaces_are_stripped(self):
        # Windows cannot create a directory whose name ends in a dot or space.
        assert ne._experiment_folder_name("plate . ") == "plate.rexp"

    def test_an_empty_name_still_yields_a_usable_folder(self):
        assert ne._experiment_folder_name("   ") == "Experiment.rexp"


class _FakeAction:
    """A stand-in QAction. A real one is HASHABLE and goes into the prune set, so this must be too —
    a SimpleNamespace here would fail on set insertion for a reason the production code never has."""

    def __init__(self, text, handler=None):
        self.text = text
        self.handler = handler
        self.visible = True

    def setVisible(self, on):
        self.visible = bool(on)


class _FakeMenu:
    """Records addAction calls and exposes the resulting fake actions."""

    def __init__(self):
        self.added = []
        self.stylesheet = ""
        self._about_to_show = []

    def addAction(self, text, handler=None):
        act = _FakeAction(text, handler)
        self.added.append(act)
        return act

    def actions(self):
        return list(self.added)

    def setStyleSheet(self, qss):
        self.stylesheet = qss

    @property
    def aboutToShow(self):
        menu = self

        class _Sig:
            def connect(self, fn):
                menu._about_to_show.append(fn)
        return _Sig()

    def show_menu(self):
        for fn in self._about_to_show:
            fn()


class TestBuildFileMenu:
    """``_build_file_menu`` — the frame styling plus the prune that hides napari's own File actions
    (hidden, not removed, so napari's internals and shortcuts stay intact).

    It adds NO entries of its own from 2026-07-28: the File menu is two entries, both acting on the
    experiment folder, and both are added later by ``_wire_experiment_file_actions`` once the
    controller they need exists.
    """

    def test_it_adds_no_entries_of_its_own(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        assert [a.text for a in menu.added] == []
        assert acts == set()

    def test_pruning_hides_napari_own_entries_but_keeps_ours(self, monkeypatch):
        """The prune re-reads the set on every show, so the entries registered LATER survive it —
        which is the only reason a two-phase menu build works at all."""
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ours = menu.addAction("Save As")
        acts.add(ours)                                  # as _wire_experiment_file_actions does
        intruder = menu.addAction("Save Screenshot")    # as if napari repopulated the menu
        menu.show_menu()
        assert intruder.visible is False
        assert ours.visible is True

    def test_no_file_menu_is_a_safe_no_op(self):
        assert ne._build_file_menu(None) == set()

    def test_main_builds_the_menu_before_the_controller_exists(self):
        """Ordering guard: the styling/prune half runs early, the entries half runs after the
        experiment controller is built. Reversing them would leave the prune installed over entries it
        had never been told about, hiding the whole menu on the first show."""
        import inspect
        src = inspect.getsource(ne.main)
        assert "_session_acts = _build_file_menu(_file_menu)" in src
        assert (src.index("_build_file_menu(_file_menu)")
                < src.index("_wire_experiment_file_actions(_file_menu, _menubar, _session_acts,"))


class TestWireExperimentFileActions:
    """``_wire_experiment_file_actions`` — the whole File menu: ▸ Save As, ▸ Open Experiment. Wired
    AFTER ``_build_file_menu``, because both entries need a controller that cannot exist that early."""

    def _controller(self):
        calls = []
        return types.SimpleNamespace(
            calls=calls,
            get_experiment=lambda: types.SimpleNamespace(name="Dox #3"),
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)))

    def test_adds_both_actions_and_registers_them_with_the_prune_set(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, self._controller())
        assert [a.text for a in menu.added] == ["Save Experiment As", "Open Experiment"]
        # Registering into the prune set is what stops them being hidden on the next show — the set is
        # re-read by the closure, so a late addition survives.
        menu.show_menu()
        assert all(a.visible for a in menu.added)

    def test_the_menubar_fallback_adds_both_actions(self):
        bar = _FakeMenu()
        ne._wire_experiment_file_actions(None, bar, None, self._controller())
        assert [a.text for a in bar.added] == ["Save Experiment As", "Open Experiment"]

    def test_save_as_reaches_the_controller_with_the_folder_the_operator_named(self, monkeypatch):
        """Asserts the entry SAVES, not that a label exists: the controller records the call. Driven
        through the menu action rather than the returned closure, because the wiring between the two
        is exactly what a name check cannot see."""
        from raman.app import dialogs
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        ctl = self._controller()
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, ctl)
        by_text = {a.text: a for a in menu.added}
        assert "Save Experiment As" in by_text, f"no way to save an experiment: {list(by_text)}"
        by_text["Save Experiment As"].handler()
        (kind, folder, name), = ctl.calls
        assert kind == "save_as" and name == "Dox #3"
        assert folder.replace("\\", "/").endswith("/plates/Dox #3.rexp")
        # ...and it is NOT the same action as Open Experiment — distinct handlers, distinct effects.
        assert by_text["Save Experiment As"].handler is not by_text["Open Experiment"].handler

    def test_the_suffix_is_appended_when_the_operator_leaves_it_off(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3")
        ctl = self._controller()
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        (_kind, folder, name), = ctl.calls
        assert folder.endswith(ne.EXPERIMENT_SUFFIX) and name == "Dox #3"

    def test_the_prompt_is_seeded_with_the_open_experiments_name(self, monkeypatch):
        """A Save As that offered "Experiment.rexp" every time would quietly invite the operator to
        overwrite a neighbouring folder. The seed is a sanitised FOLDER name, not the raw one."""
        from raman.app import dialogs
        seen = {}

        def _save(owner, title, *, start_dir="", name="", filt=""):
            seen["name"] = name
            return ""
        monkeypatch.setattr(dialogs, "get_save_file", _save)
        ctl = self._controller()
        ctl.get_experiment = lambda: types.SimpleNamespace(name='Dox 200nM / 24h')
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert seen["name"] == f"Dox 200nM _ 24h{ne.EXPERIMENT_SUFFIX}"

    def test_save_as_does_nothing_if_the_prompt_is_dismissed(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        ctl = self._controller()
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert ctl.calls == []

    def test_an_existing_experiment_is_reported_not_overwritten(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: (_ for _ in ()).throw(FileExistsError()),
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()                                # must not raise out to the menu
        assert shown and "already contains an experiment" in shown[0]

    def test_a_write_that_reports_failure_is_shown_not_swallowed(self, monkeypatch):
        """``save_experiment_as`` reports a failed index write as ``{"saved": False}`` rather than
        raising, so a handler that only catches exceptions would let a failed save look like a
        success."""
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: {"saved": False, "note": "Disk is full."},
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert shown == ["Disk is full."]

    def test_a_successful_save_shows_nothing(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: {"saved": True, "note": "Saved to Dox #3.rexp."},
            open_experiment=lambda *a, **k: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert shown == []

    def test_opening_a_folder_that_is_not_an_experiment_is_reported(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_directory", lambda *a, **k: "/somewhere")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: None,
            open_experiment=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
        _save_as, open_exp = ne._wire_experiment_file_actions(None, None, None, ctl)
        open_exp()
        assert shown and "experiment.json" in shown[0]


def _menu_routes_named_in_source():
    """Every ``File ▸ <Entry>`` an app string tells the operator to use, as ``{entry: [where]}``.

    A static scan of the shipped ``raman.app`` sources (tests excluded), because these sentences are
    scattered across widgets that no single test builds and the ones that go stale do so silently:
    they are still perfectly grammatical, they just name a route that was removed.
    """
    import pathlib
    import re
    found = {}
    root = pathlib.Path(ne.__file__).resolve().parent
    # "File ▸ Save Experiment As to store…" / "(File ▸ Save Experiment As)" — take the words up to the first token that
    # cannot be part of a menu entry (lower-case word, punctuation, end of string).
    pattern = re.compile(r"File\s*▸\s*((?:[A-Z][A-Za-z]*)(?:\s+[A-Z][A-Za-z]*)*)")
    for py in sorted(root.glob("*.py")):
        if py.name.startswith("test_"):
            continue
        for i, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            for m in pattern.finditer(line):
                found.setdefault(m.group(1).strip(), []).append(f"{py.name}:{i}")
    return found


def test_no_app_string_sends_the_operator_to_a_file_menu_entry_that_is_gone():
    """Three strings in ``experiment_panel`` still said "File ▸ New Experiment" after that entry was
    absorbed into Save As — an instruction that cannot be followed, on the page the app now LAUNCHES
    onto. The counterpart sentence in ``napari_explorer`` had been fixed, so the same "held in the
    session only" message read two different ways depending on which widget drew it.

    Scanned rather than asserted string-by-string: the failure mode is a route being renamed in one
    place and left behind in another, which only a scan of all of them can see.
    """
    named = _menu_routes_named_in_source()
    assert named, "the scanner found no 'File ▸ …' strings at all — it is broken, not clean"
    unreachable = {entry: where for entry, where in named.items()
                   if entry not in ne.FILE_MENU_ENTRIES}
    assert not unreachable, (
        f"app strings name File-menu entries that do not exist: {unreachable}; "
        f"the menu is {list(ne.FILE_MENU_ENTRIES)}")


class TestFileMenuContents:
    """The WHOLE File menu, assembled the way ``main()`` assembles it: ``_build_file_menu`` first, then
    ``_wire_experiment_file_actions`` once the experiment controller exists.

    **Exactly two entries, decided by the operator on 2026-07-28**, both acting on the EXPERIMENT
    FOLDER. Session ``.zip`` save/open moved to the menubar's corner buttons — see
    ``TestSessionToolbarButtons``, which proves those two routes still exist, because a two-entry menu
    is only a good menu if nothing became unreachable.

    This class is the guard that a third entry cannot creep back in from either helper. What the two
    entries DO is asserted by effect in ``TestWireExperimentFileActions`` and, on real disk, in
    ``TestSaveAsRoundTrip``: a menu that lists a save entry but saves nothing is the same dead end with a
    label on it.
    """

    @staticmethod
    def _build(monkeypatch, controller=None):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(
            menu, None, acts,
            controller or types.SimpleNamespace(save_experiment_as=lambda *a, **k: None,
                                                open_experiment=lambda *a, **k: None))
        return menu

    _EXPECTED = ["Save Experiment As", "Open Experiment"]

    def test_the_file_menu_is_exactly_these_two_entries(self, monkeypatch):
        menu = self._build(monkeypatch)
        assert [a.text for a in menu.added] == self._EXPECTED

    def test_the_declared_order_is_what_gets_added(self):
        """The constant and the menu must not be able to drift apart — the constant is what the
        boot-level test in ``test_targeting_docks.py`` reads."""
        assert list(ne.FILE_MENU_ENTRIES) == self._EXPECTED

    def test_it_stays_exact_after_napari_repopulates_and_the_menu_is_shown(self, monkeypatch):
        """The prune runs on every ``aboutToShow``; what the operator SEES is the visible subset, so
        assert on that rather than on the raw action list."""
        menu = self._build(monkeypatch)
        menu.addAction("Save Screenshot")                # as if napari repopulated the menu
        menu.show_menu()
        assert [a.text for a in menu.added if a.visible] == self._EXPECTED

    def test_every_entry_carries_its_own_handler(self, monkeypatch):
        """DISTINCT probes, so an equal-value coincidence cannot hide a crossed wiring: each entry is
        fired and must reach its OWN controller method."""
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/P.rexp")
        monkeypatch.setattr(dialogs, "get_directory", lambda *a, **k: "/plates/P.rexp")
        fired = []
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda *a, **k: fired.append("save_as"),
            open_experiment=lambda *a, **k: fired.append("open"))
        menu = self._build(monkeypatch, controller=ctl)
        by_text = {a.text: a for a in menu.added}
        assert sorted(by_text) == sorted(self._EXPECTED), sorted(by_text)
        by_text["Save Experiment As"].handler()
        by_text["Open Experiment"].handler()
        assert fired == ["save_as", "open"]
        assert len({id(by_text[t].handler) for t in self._EXPECTED}) == 2, (
            "two File-menu entries share one handler")

    def test_the_removed_entries_stay_removed(self, monkeypatch):
        """"Save Experiment" was redundant (the index is rewritten on every Experiment-tab edit) and
        "New Experiment" was absorbed by Save As, which creates when nothing is open."""
        menu = self._build(monkeypatch)
        texts = [a.text for a in menu.added]
        for gone in ("Save Experiment", "New Experiment", "Open Session", "Save Session"):
            assert gone not in texts, texts


class TestNewExperimentLocation:
    """Save As asks ONCE, in the folder where session bundles already live.

    The first cut asked for a name with ``dialogs.text_input`` and then a directory. That shipped two
    bugs in one line: ``text_input`` returns ``(text, ok)`` — a TUPLE — so a Cancel returned
    ``("", False)``, which is truthy and sailed past the falsiness check; and the tuple travelled into
    ``Experiment.name``, where the panel's ``QLabel(name)`` raised. One save-file prompt has neither
    failure mode and puts the experiment in the right place by default.
    """

    def _ctl(self, calls):
        return types.SimpleNamespace(
            default_location=lambda: "/data/targeting/sessions",
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)))

    def test_it_starts_in_the_sessions_folder(self, monkeypatch):
        from raman.app import dialogs
        seen = {}

        def _save(owner, title, *, start_dir="", name="", filt=""):
            seen.update(start_dir=start_dir, name=name)
            return "/data/targeting/sessions/Dox #3.rexp"

        monkeypatch.setattr(dialogs, "get_save_file", _save)
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert seen["start_dir"] == "/data/targeting/sessions"
        assert calls and calls[0][1].endswith("Dox #3.rexp")

    def test_the_name_is_a_string_taken_from_the_folder_stem(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Dox #3.rexp")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        _kind, _folder, name = calls[0]
        assert isinstance(name, str), f"name reached the container as {type(name).__name__}"
        assert name == "Dox #3", "the suffix is not part of the experiment's name"

    def test_the_suffix_is_added_when_the_operator_omits_it(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Plate 7")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert calls[0][1].endswith(".rexp") and calls[0][2] == "Plate 7"

    def test_cancelling_creates_nothing(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        calls = []
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        save_as()
        assert calls == []

    def test_open_experiment_also_starts_in_the_sessions_folder(self, monkeypatch):
        from raman.app import dialogs
        seen = {}

        def _dir(owner, title, *, start_dir=""):
            seen["start_dir"] = start_dir
            return "/data/targeting/sessions/Plate 7.rexp"

        monkeypatch.setattr(dialogs, "get_directory", _dir)
        calls = []
        _save_as, open_exp = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        open_exp()
        assert seen["start_dir"] == "/data/targeting/sessions"
        assert calls == [("open", "/data/targeting/sessions/Plate 7.rexp")]

    def test_a_controller_without_a_location_still_works(self, monkeypatch):
        """The targeting window may not be built yet; an empty start dir is the Qt default, not a
        crash."""
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/x/E.rexp")
        calls = []
        ctl = types.SimpleNamespace(
            save_experiment_as=lambda folder, name="": calls.append(("save_as", folder, name)),
            open_experiment=lambda folder: None)
        save_as, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        save_as()
        assert calls and calls[0][2] == "E"


class TestExperimentNameIsAlwaysDisplayable:
    """Belt and braces on the crash itself: whatever a caller hands in, the container must hold a
    STRING, because the panel puts it straight into a QLabel and Qt raises on anything else."""

    def test_a_non_string_name_is_coerced_by_the_store(self, tmp_path):
        from raman.session.experiment_store import create_experiment
        exp = create_experiment(str(tmp_path / "e.rexp"), name=("Dox #3", True))
        assert isinstance(exp.name, str)

    def test_the_panel_titles_a_non_string_name_without_raising(self, tmp_path):
        from qtpy.QtWidgets import QApplication
        from raman.app import experiment_panel as ep
        from raman.session.experiment import new_experiment
        QApplication.instance() or QApplication([])
        exp = new_experiment(name="ok")
        exp.name = ("a", "tuple")                      # as the prompt bug produced
        panel = ep._ExperimentPanel(get_experiment=lambda: exp, on_open_well=lambda _w: None,
                                    cluster_palette=[(1, 2, 3)])
        assert isinstance(panel._title_lbl.text(), str)


class TestLandOnStartupMode:
    """``_land_on_startup_mode`` — the app's first screen.

    Changed 2026-07-28 (operator request) from Targeting Setup to the Experiment plate. The ORDER is
    load-bearing: the Targeting Setup panel is built (not shown) BEFORE the switch, because its
    ``open()`` is what creates and publishes the shared ``AppState`` that the Experiment page reads
    for its held plate parameters and that the window title is refreshed from.
    """

    @staticmethod
    def _router(switched, fail_on=()):
        def switch(name):
            if name in fail_on:
                raise RuntimeError(f"{name} is broken")
            switched.append(name)
        return types.SimpleNamespace(switch=switch)

    def test_it_lands_on_the_experiment_page(self):
        switched = []
        got = ne._land_on_startup_mode(self._router(switched), lambda: None)
        assert switched == ["Experiment"]
        assert got == "Experiment"

    def test_targeting_setup_is_built_before_the_switch(self):
        """Distinct markers in ONE ordered log, so this pins the sequence and not merely that both
        happened — landing on Experiment with no shared state silently drops typed parameters."""
        events = []
        router = types.SimpleNamespace(switch=lambda name: events.append(f"switch:{name}"))
        ne._land_on_startup_mode(router, lambda: events.append("build:targeting"))
        assert events == ["build:targeting", "switch:Experiment"]

    def test_it_never_lands_on_targeting_setup_when_the_plate_works(self):
        switched = []
        ne._land_on_startup_mode(self._router(switched), lambda: None)
        assert "Targeting Setup" not in switched

    def test_a_broken_plate_falls_back_to_targeting_setup(self):
        """A first screen that cannot be entered must not leave napari's bare canvas showing."""
        switched = []
        got = ne._land_on_startup_mode(self._router(switched, fail_on=("Experiment",)), lambda: None)
        assert switched == ["Targeting Setup"]
        assert got == "Targeting Setup"

    def test_a_failed_build_still_reaches_a_mode(self):
        switched = []
        def boom():
            raise RuntimeError("panel build failed")
        got = ne._land_on_startup_mode(self._router(switched), boom)
        # the build raised before the Experiment switch, so the fallback is what runs
        assert switched == ["Targeting Setup"] and got == "Targeting Setup"

    def test_both_failing_returns_none_rather_than_raising(self):
        """Startup continues to the window-reveal either way; a mode that cannot be entered is a
        logged warning, not a launch that dies."""
        switched = []
        router = self._router(switched, fail_on=("Experiment", "Targeting Setup"))
        assert ne._land_on_startup_mode(router, lambda: None) is None

    def test_main_uses_the_helper_and_hands_it_the_targeting_builder(self):
        import inspect
        src = inspect.getsource(ne.main)
        assert "_land_on_startup_mode(_mode_router, _open_targeting_setup_window)" in src
        assert '_mode_router.switch("Targeting Setup")' not in src.split("_land_on_startup_mode")[-1]

    def test_the_experiment_mode_is_fully_wired_before_startup_lands_on_it(self):
        """Ordering guard on ``main()`` itself.

        The experiment controller is built LATE — later than the rest of the File menu — because it
        needs both the Targeting Setup and Explore window objects. Landing on "Experiment" before
        ``register`` would raise ``KeyError`` from the router (and, before ``add_pre_switch``, would
        land without the selected-well hook). ``inspect.getsource`` gives the statements in order, so
        the constraint is checkable without booting napari (which needs a GL context).
        """
        import inspect
        src = inspect.getsource(ne.main)
        landing = src.index("_land_on_startup_mode(_mode_router")
        for earlier in ('_experiment_controller = _make_experiment_controller(',
                        '_mode_router.register("Experiment", _experiment_controller.switch',
                        '_mode_router.add_pre_switch(_experiment_controller.follow_selection)'):
            assert earlier in src, earlier
            assert src.index(earlier) < landing, (
                f"{earlier!r} must run BEFORE the startup landing — the app would open on a mode "
                "that is not registered yet")

    def test_the_plate_builds_with_no_experiment_open(self, monkeypatch):
        """The fresh-launch case, end to end through the controller.

        Startup now SHOWS this page, so "no experiment open" is the first thing the operator sees on a
        clean install. With no session path and no folder the controller derives a brand-new in-memory
        ``Experiment`` (zero wells) — and the page must still draw the full 24-well grid rather than
        raising or rendering blank.

        ``session_io._current_session_path`` is cleared explicitly because it is a MODULE global: any
        earlier test in the same interpreter that read a session leaves it set, and the controller then
        derives a one-well "Imported experiment" from it. Without this the test passes alone and fails
        in a full-suite run — and, worse, it would be asserting the wrong case.
        """
        from qtpy.QtWidgets import QWidget
        from raman.session import session_io as _sio
        from raman.session.experiment import plate_well_ids
        monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
        _qapp()
        deps, _calls = _experiment_controller_deps()
        ctrl = ne._make_experiment_controller(**deps)
        exp = ctrl.get_experiment()
        assert exp is not None and not exp.wells, "a fresh launch has no acquired wells"
        assert isinstance(ctrl.build_widget(), QWidget)
        # every plate position is drawn, not just the (zero) wells the container holds
        assert len(plate_well_ids()) == 24

    def test_the_launch_dirty_state_is_settled_after_the_landing(self):
        """``_settle_launch_state`` reads ``TargetingWindow._state``, which only exists once the panel
        has been built — which is what the landing does. If it ever runs first, a fresh launch claims
        "Unsaved changes" before the operator has touched anything."""
        import inspect
        src = inspect.getsource(ne.main)
        assert (src.index("_land_on_startup_mode(_mode_router")
                < src.index("_targeting_window_obj._settle_launch_state()"))

    def test_a_router_veto_takes_the_fallback_rather_than_passing_for_success(self):
        """A pre-switch hook returning ``False`` aborts the switch WITHOUT raising
        (``app_shell.ModeRouter.switch``), so "the call returned" does not mean "the mode was
        entered". Driven through a REAL ``ModeRouter`` — the veto is its behaviour, and a stand-in
        that merely returned early would be testing the stand-in.

        No hook vetoes at startup today, which is exactly why this needs a test: the helper's contract
        is that it always lands somewhere, and nothing else would notice when that stopped being true.
        """
        from raman.app import app_shell as _ash
        entered = []
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: entered.append("Experiment"))
        router.register("Targeting Setup", lambda: entered.append("Targeting Setup"))
        router.add_pre_switch(lambda name: name != "Experiment")     # veto the plate, allow the rest
        got = ne._land_on_startup_mode(router, lambda: None)
        assert entered == ["Targeting Setup"], entered
        assert got == "Targeting Setup", (
            "a vetoed switch was reported as a successful landing — the operator would be looking at "
            "napari's bare canvas")
        assert router.current == "Targeting Setup"

    def test_a_real_router_with_no_veto_still_lands_on_the_plate(self):
        """The control for the veto test above: same real router, no hook, and the plate must win.
        Without this, a ``_switched_to`` that ALWAYS reported a veto would pass the test above."""
        from raman.app import app_shell as _ash
        entered = []
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: entered.append("Experiment"))
        router.register("Targeting Setup", lambda: entered.append("Targeting Setup"))
        assert ne._land_on_startup_mode(router, lambda: None) == "Experiment"
        assert entered == ["Experiment"]

    def test_both_modes_vetoed_returns_none(self):
        from raman.app import app_shell as _ash
        router = _ash.ModeRouter(swapper=None, styler=None)
        router.register("Experiment", lambda: None)
        router.register("Targeting Setup", lambda: None)
        router.add_pre_switch(lambda _name: False)
        assert ne._land_on_startup_mode(router, lambda: None) is None


class TestSwitchedTo:
    """``_switched_to`` — did the router actually ENTER the mode, or merely return?"""

    def test_a_router_that_cannot_be_interrogated_is_taken_at_its_word(self):
        """A stand-in with no ``current`` attribute cannot report a veto, and inventing a failure
        there would break every caller that hands in a simple fake."""
        seen = []
        assert ne._switched_to(types.SimpleNamespace(switch=seen.append), "Explore") is True
        assert seen == ["Explore"]

    def test_none_before_the_first_switch_is_read_as_not_entered(self):
        """The case a naive ``getattr(..., name)`` default gets wrong: a REAL router reports
        ``current is None`` until its first successful switch, which is precisely the state a vetoed
        FIRST switch leaves behind."""
        router = types.SimpleNamespace(switch=lambda _n: None, current=None)
        assert ne._switched_to(router, "Explore") is False

    def test_landing_on_a_different_mode_is_not_this_mode(self):
        router = types.SimpleNamespace(switch=lambda _n: None, current="Results")
        assert ne._switched_to(router, "Explore") is False
        router.current = "Explore"
        assert ne._switched_to(router, "Explore") is True


def _read_index(folder):
    import json
    import os
    with open(os.path.join(str(folder), "experiment.json"), encoding="utf-8") as fh:
        return json.load(fh)


def _cold_start_controller(monkeypatch):
    """A real experiment controller with NOTHING open — the cold-start case Save As has to work from.

    ``session_io._current_session_path`` is a MODULE global: any earlier test in this interpreter that
    read a session leaves it set, and the controller would then derive a one-well "Imported
    experiment" from it. Clearing it is what makes this the fresh-launch case and not a coincidence of
    test ordering.
    """
    from raman.session import session_io as _sio
    monkeypatch.setattr(_sio, "_current_session_path", None, raising=False)
    _qapp()
    deps, calls = _experiment_controller_deps()
    ctrl = ne._make_experiment_controller(**deps)
    assert ctrl.experiment_folder() is None, "the cold-start fixture must start with nothing open"
    return ctrl, calls


class TestSaveAsRoundTrip:
    """File ▸ Save Experiment As, against REAL disk, through the REAL controller and the REAL menu action.

    Save As is the app's only route to an experiment folder from 2026-07-28 — "New Experiment" was
    removed and absorbed into it — so the case that has to work is a cold start: no session, no
    experiment, operator picks a name, and a valid ``.rexp`` folder exists afterwards that Open
    Experiment can read back. Everything here is driven through the menu action, because the wiring
    between the label and the writer is the part a unit test on the writer alone cannot see.
    """

    @staticmethod
    def _menu(monkeypatch, ctrl, shown=None):
        """The File menu as ``main()`` assembles it, with the notice dialogs redirected into
        ``shown``. Redirected rather than left alone: ``dialogs.error`` opens a real modal, so an
        unexpected failure inside Save As would hang this test instead of failing it — and a test that
        passes an empty ``shown`` is also asserting that the save raised no complaint."""
        from raman.app import dialogs
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        sink = [] if shown is None else shown
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: sink.append(msg))
        monkeypatch.setattr(dialogs, "info", lambda _o, msg: sink.append(msg))
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu)
        ne._wire_experiment_file_actions(menu, None, acts, ctrl)
        return {a.text: a for a in menu.added}

    def test_a_cold_start_save_as_creates_a_valid_experiment_folder(self, monkeypatch, tmp_path):
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Cold Start.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save Experiment As"].handler()
        assert shown == [], shown
        assert os.path.isfile(os.path.join(dest, "experiment.json")), os.listdir(tmp_path)
        assert os.path.isdir(os.path.join(dest, "wells"))
        assert os.path.isdir(os.path.join(dest, "views"))
        assert _read_index(dest)["name"] == "Cold Start"
        # ...and the controller is now working IN it, not merely next to it.
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(dest)

    def test_open_experiment_reads_back_what_save_as_wrote(self, monkeypatch, tmp_path):
        """The round trip the operator actually performs. A SECOND controller stands in for a relaunch,
        so nothing in memory can make the read-back look like it worked."""
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Round Trip.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()

        reopened, _c = _cold_start_controller(monkeypatch)
        assert reopened.get_experiment().name != "Round Trip", "the control: nothing is open yet"
        monkeypatch.setattr(dialogs, "get_directory", lambda *a, **k: dest)
        self._menu(monkeypatch, reopened)["Open Experiment"].handler()
        assert reopened.get_experiment().name == "Round Trip"
        assert reopened.experiment_folder() is not None

    def test_parameters_typed_before_the_save_survive_it(self, monkeypatch, tmp_path):
        """The Experiment page tells the operator their entries are "held in the session only — File
        Save As to store these parameters on disk". That sentence is only true if Save As carries them:
        ``create_experiment`` mints a BRAND-NEW empty container, so adopting it verbatim would discard
        every entry at the exact moment the operator asked for them to be written.

        Probed with DISTINCT values at both cascade levels, so a plate default cannot stand in for a
        per-well override or vice versa.
        """
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        held = ctrl.get_experiment()
        held.set_field("", "cell_type", "Huh7", scope="plate")
        held.set_field("B4", "dose_uM", "200", scope="well")
        dest = str(tmp_path / "Held.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()

        raw = _read_index(dest)
        assert raw["plate_meta"]["cell_type"] == "Huh7", raw
        assert raw["wells"]["B4"]["metadata"]["dose_uM"] == "200", raw["wells"]
        # the typed FOLDER name wins over the placeholder the bootstrap carried
        assert raw["name"] == "Held" and ctrl.get_experiment().name == "Held"

    def test_a_loaded_session_stays_visible_as_a_well_after_the_save(self, monkeypatch, tmp_path):
        """A session loaded before any experiment exists appears on the plate as well A1 — the legacy
        bootstrap. Save As must not blank it: ``create_experiment`` hands back an empty container, so
        the well reference is carried across.

        By REFERENCE, not by copy: that bundle is an existing session ``.zip`` living somewhere else
        (Herb's run ~1.6 GB), and duplicating it into the new folder behind the operator's back is not
        what "save the experiment" asked for. The index keeps out-of-folder paths absolute, so the
        reference still resolves after a reload.
        """
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        from raman.session import session_io as _sio
        loose = tmp_path / "Old Session.zip"
        loose.write_bytes(b"PK\x03\x04 a bundle that already lives somewhere else")
        ctrl, _calls = _cold_start_controller(monkeypatch)
        monkeypatch.setattr(_sio, "_current_session_path", str(loose), raising=False)
        assert "A1" in ctrl.get_experiment().wells, "the control: the bootstrap reads it as well A1"

        dest = str(tmp_path / "From Session.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save Experiment As"].handler()
        assert shown == [], shown

        reloaded = _store.load_experiment(dest)
        assert "A1" in reloaded.wells, _read_index(dest)
        assert (os.path.abspath(str(reloaded.wells["A1"].bundle_path))
                == os.path.abspath(str(loose))), reloaded.wells["A1"].bundle_path
        assert not os.path.exists(os.path.join(dest, "wells", "A1.zip")), (
            "the session bundle was silently duplicated into the experiment")

    def test_save_as_with_an_experiment_open_copies_its_well_bundles(self, monkeypatch, tmp_path):
        """Save As on an OPEN experiment writes it somewhere new. Re-pointing (a fresh index at the new
        location, bundles left behind) would produce a folder that looks complete and holds no data, so
        the whole tree is copied — this is the guard on that choice."""
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        # a well bundle, as an ordinary save would leave behind
        exp = ctrl.get_experiment()
        bundle = _store.bundle_path_for(exp, "C2")
        with open(bundle, "wb") as fh:
            fh.write(b"PK\x03\x04 not a real zip, but a real file")
        exp.ensure_well("C2").bundle_path = bundle

        second = str(tmp_path / "Second.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: second)
        shown = []
        self._menu(monkeypatch, ctrl, shown)["Save Experiment As"].handler()
        assert shown == [], shown

        copied = os.path.join(second, "wells", "C2.zip")
        assert os.path.isdir(os.path.join(second, "wells")), sorted(os.listdir(second))
        assert os.path.isfile(copied), os.listdir(os.path.join(second, "wells"))
        with open(copied, "rb") as fh:
            assert fh.read() == b"PK\x03\x04 not a real zip, but a real file"
        assert os.path.isfile(bundle), "the original must survive a Save As"
        assert _read_index(second)["name"] == "Second"
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(second)

    def test_saving_onto_a_folder_that_already_holds_an_experiment_is_refused(self, monkeypatch,
                                                                              tmp_path):
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        shown = []
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        other = str(tmp_path / "Other.rexp")
        _store.create_experiment(other, name="Other")

        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: other)
        self._menu(monkeypatch, ctrl, shown)["Save Experiment As"].handler()
        assert shown and "already contains an experiment" in shown[0]
        assert _read_index(other)["name"] == "Other", "the other experiment's index was overwritten"
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(first)

    def test_saving_onto_the_open_folder_is_a_plain_save(self, monkeypatch, tmp_path):
        """The degenerate case: the operator picks the folder that is already open. Copying a tree onto
        itself would at best duplicate and at worst raise, so it flushes the index instead."""
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        dest = str(tmp_path / "Same.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: dest)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        ctrl.get_experiment().set_field("A2", "cell_type", "pHDF", scope="well")

        status = ctrl.save_experiment_as(dest, name="Same")
        assert status.get("saved") is True, status
        assert _read_index(dest)["wells"]["A2"]["metadata"]["cell_type"] == "pHDF"
        assert not os.path.isdir(os.path.join(dest, "Same.rexp")), "it copied itself into itself"

    def test_saving_inside_the_open_folder_is_refused(self, monkeypatch, tmp_path):
        import pytest
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        outer = str(tmp_path / "Outer.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: outer)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        with pytest.raises(ValueError, match="inside itself"):
            ctrl.save_experiment_as(str(tmp_path / "Outer.rexp" / "Inner.rexp"), name="Inner")

    def test_a_failed_index_flush_aborts_the_copy(self, monkeypatch, tmp_path):
        """``save_experiment`` reports a failed write as ``{"saved": False}`` rather than raising.
        Copying anyway would put an out-of-date plate map beside up-to-date bundles — a silently wrong
        experiment, which is worse than a refused save."""
        import os
        from raman.app import dialogs
        from raman.session import experiment_store as _store
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        self._menu(monkeypatch, ctrl)["Save Experiment As"].handler()

        def _boom(_exp):
            raise OSError("disk is full")
        monkeypatch.setattr(_store, "write_index", _boom)
        second = str(tmp_path / "Second.rexp")
        status = ctrl.save_experiment_as(second, name="Second")
        assert status.get("saved") is False, status
        assert not os.path.exists(second), "a failed flush still copied the folder"


class TestSaveAsIsAllOrNothing:
    """The Save As folder copy: staged beside the destination, published in one move, discarded whole
    on any failure.

    The predecessor was a bare ``shutil.copytree(src, dest, dirs_exist_ok=True)`` writing straight
    into the destination. Reproduced 2026-07-28: a mid-copy ``OSError`` left ``dest`` holding a
    complete ``experiment.json`` beside ONE of three well bundles, the controller stayed on the
    source, and the retry was refused with "already contains an experiment. Open it instead" —
    following which opens an index whose bundle refs name files that were never copied. A real plate
    is 24 × ~1.6 GB, so a full disk or a dropped share during a multi-minute copy is an ordinary
    Tuesday, not an exotic case.
    """

    @staticmethod
    def _source(tmp_path, wells=("A1", "A2", "A3")):
        """A real experiment folder with real bundle FILES, each with distinct bytes so a wrong or
        truncated copy is visible in the content rather than only in the file count."""
        import os
        from raman.session import experiment_store as _store
        src = str(tmp_path / "Source.rexp")
        exp = _store.create_experiment(src, name="Source")
        for wid in wells:
            exp.ensure_well(wid)
            with open(os.path.join(src, "wells", f"{wid}.zip"), "wb") as fh:
                fh.write(b"PK\x03\x04 bundle for " + wid.encode())
        _store.write_index(exp)
        return src

    @staticmethod
    def _fails_on_nth(monkeypatch, n, exc=None):
        """Make the ``n``-th file copy raise. Returns a dict whose ``armed`` key can be cleared so a
        retry succeeds — which is the second half of the defect: not merely "it broke", but "it broke
        and could never be retried into that folder"."""
        real = ne._copy_one_file
        state = {"armed": True, "n": 0}

        def _maybe_boom(s, d, **kw):
            state["n"] += 1
            if state["armed"] and state["n"] == n:
                raise (exc or OSError("the disk filled up"))
            return real(s, d, **kw)

        monkeypatch.setattr(ne, "_copy_one_file", _maybe_boom)
        return state

    def test_a_copy_that_dies_part_way_leaves_no_destination_at_all(self, monkeypatch, tmp_path):
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        self._fails_on_nth(monkeypatch, 2)
        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)
        assert not os.path.exists(dest), sorted(os.listdir(dest))
        assert not os.path.exists(dest + ne._PARTIAL_SUFFIX), "the staging folder was left behind"
        assert sorted(os.listdir(tmp_path)) == ["Source.rexp"], sorted(os.listdir(tmp_path))

    def test_the_same_folder_can_be_retried_after_a_failed_copy(self, monkeypatch, tmp_path):
        """The half that made the first defect permanent. ``dest`` must still be a legal Save As
        destination, and the retry must land the WHOLE experiment — every bundle, byte for byte."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        state = self._fails_on_nth(monkeypatch, 2)
        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)

        state["armed"] = False
        assert ne._copy_experiment_tree(src, dest) == dest
        assert os.path.isfile(os.path.join(dest, "experiment.json"))
        for wid in ("A1", "A2", "A3"):
            with open(os.path.join(dest, "wells", f"{wid}.zip"), "rb") as fh:
                assert fh.read() == b"PK\x03\x04 bundle for " + wid.encode()

    def test_a_failed_copy_leaves_the_controller_and_the_source_alone(self, monkeypatch, tmp_path):
        """Through the REAL controller, not the helper: a Save As that fails must not adopt the
        half-copy, and the source must survive intact."""
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        with open(os.path.join(first, "wells", "C2.zip"), "wb") as fh:
            fh.write(b"PK\x03\x04 real bytes")

        self._fails_on_nth(monkeypatch, 1)
        second = str(tmp_path / "Second.rexp")
        with pytest.raises(OSError):
            ctrl.save_experiment_as(second, name="Second")
        assert not os.path.exists(second)
        assert os.path.abspath(str(ctrl.experiment_folder())) == os.path.abspath(first)
        assert os.path.isfile(os.path.join(first, "wells", "C2.zip")), "the source lost a bundle"

    def test_a_failed_save_as_can_be_retried_into_the_same_folder(self, monkeypatch, tmp_path):
        """The reported symptom, end to end through the controller. The old copy left a complete
        ``experiment.json`` beside a missing bundle, so the retry hit the ``FileExistsError`` refusal
        — "already contains an experiment. Open it instead, or choose a different name." — and
        following that advice opens an index whose bundle refs name files that were never copied.

        Fails on the SECOND file so the index is already written when the copy dies: that is what
        makes the folder read as an experiment on the retry.
        """
        import os
        from raman.app import dialogs
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save Experiment As"].handler()
        with open(os.path.join(first, "wells", "C2.zip"), "wb") as fh:
            fh.write(b"PK\x03\x04 real bytes")

        state = self._fails_on_nth(monkeypatch, 2)
        second = str(tmp_path / "Second.rexp")
        with pytest.raises(OSError):
            ctrl.save_experiment_as(second, name="Second")

        state["armed"] = False
        status = ctrl.save_experiment_as(second, name="Second")      # must not be refused
        assert status.get("saved") is True, status
        with open(os.path.join(second, "wells", "C2.zip"), "rb") as fh:
            assert fh.read() == b"PK\x03\x04 real bytes"

    @staticmethod
    def _instrumented_merge(monkeypatch, dest, snapshots, fail_on=None):
        """Watch the publish-side merge file by file. After every file that lands in ``dest``, record
        ``(the index is there, which bundles are there)``; optionally raise on the named file.

        Instrumented rather than asserted-after-the-fact because the claim is about an ORDER, and the
        finished folder looks identical whichever order produced it. Only the merge is intercepted —
        the staging copy runs untouched.
        """
        import os
        import shutil
        real_copytree = shutil.copytree

        def _snapshot():
            wells = os.path.join(dest, "wells")
            snapshots.append((os.path.isfile(os.path.join(dest, "experiment.json")),
                              sorted(os.listdir(wells)) if os.path.isdir(wells) else []))

        def _copy(a, b):
            if fail_on is not None and os.path.basename(str(a)) == fail_on:
                raise OSError("the share dropped")
            out = shutil.copy2(a, b)
            _snapshot()
            return out

        def _maybe_watch(s, d, *a, **kw):
            # copytree recurses through the MODULE attribute, positionally, already carrying the
            # instrumented copy_function — forward those calls verbatim.
            if a:
                return real_copytree(s, d, *a, **kw)
            if not os.path.basename(str(s)).endswith(ne._PARTIAL_SUFFIX):
                return real_copytree(s, d, **kw)
            return real_copytree(s, d, copy_function=_copy, **kw)

        monkeypatch.setattr(shutil, "copytree", _maybe_watch)

    def test_a_merge_into_an_existing_folder_writes_the_index_last(self, monkeypatch, tmp_path):
        """``dest`` can already exist while holding no ``experiment.json`` — an empty folder the
        operator made in the save dialog. That branch cannot be a single rename, so the ORDER carries
        the guarantee instead: every bundle first, the index last. Until the index lands, the folder
        does not read as an experiment, so a failure at any point leaves something the operator can
        retry into rather than something that claims to be complete.
        """
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Existing.rexp")
        os.makedirs(dest)
        snapshots = []
        self._instrumented_merge(monkeypatch, dest, snapshots)

        ne._copy_experiment_tree(src, dest)
        assert snapshots, "the merge branch was never taken — the test proves nothing"
        assert not any(index_there for index_there, _wells in snapshots), (
            f"the index landed while bundles were still missing: {snapshots}")
        assert os.path.isfile(os.path.join(dest, "experiment.json")), "the index never landed"
        assert sorted(os.listdir(os.path.join(dest, "wells"))) == ["A1.zip", "A2.zip", "A3.zip"]

    def test_a_merge_that_dies_leaves_no_index_and_no_leftovers(self, monkeypatch, tmp_path):
        """The consequence of that order, and the tidy-up around it: a failed merge leaves the
        operator's folder without an index (so a retry is allowed) and nothing parked beside it."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Existing.rexp")
        os.makedirs(dest)
        self._instrumented_merge(monkeypatch, dest, [], fail_on="A2.zip")

        with pytest.raises(OSError):
            ne._copy_experiment_tree(src, dest)
        assert os.path.isdir(dest), "the operator's own pre-existing folder was deleted"
        assert not os.path.isfile(os.path.join(dest, "experiment.json")), (
            "a folder missing a bundle still reads as a complete experiment")
        leftovers = [n for n in os.listdir(tmp_path) if ne._PARTIAL_SUFFIX in n]
        assert leftovers == [], leftovers

    def test_the_copy_carries_the_empty_well_and_view_folders(self, tmp_path):
        """A freshly created experiment has empty ``wells/`` and ``views/``. A copy that dropped them
        would hand ``load_experiment`` a folder it has to repair."""
        import os
        src = self._source(tmp_path, wells=())
        dest = str(tmp_path / "Copy.rexp")
        ne._copy_experiment_tree(src, dest)
        assert os.path.isdir(os.path.join(dest, "wells"))
        assert os.path.isdir(os.path.join(dest, "views"))

    def test_a_cancelled_copy_writes_nothing_and_says_so(self, tmp_path):
        """Cancellation is cooperative: the worker checks ``task.cancelled`` between chunks. Nothing
        in ``dest`` was ever touched, so there is nothing to undo — only staging to discard."""
        import os
        src = self._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        cancelled = types.SimpleNamespace(cancelled=True)
        with pytest.raises(ne._CopyCancelled):
            ne._copy_experiment_tree(src, dest, task=cancelled)
        assert not os.path.exists(dest) and not os.path.exists(dest + ne._PARTIAL_SUFFIX)

    def test_the_copy_reports_progress_as_a_rising_fraction(self, tmp_path):
        """The progress dialog needs a fraction, not a spinner — otherwise a 40 GB plate copy is
        indistinguishable from a hang, which is what invites the force-quit."""
        src = self._source(tmp_path)
        seen = []
        ne._copy_experiment_tree(src, str(tmp_path / "Copy.rexp"), on_progress=seen.append)
        assert seen, "the copy reported no progress at all"
        assert seen == sorted(seen), seen
        assert 0.0 < seen[-1] <= 1.0 and abs(seen[-1] - 1.0) < 1e-9, seen


class TestSaveAsRunsOffTheUiThread:
    """The copy is scheduled through ``qt_worker.run_task``, not run inline in the QAction handler.

    On the module's own figures — up to 24 wells at ~1.6 GB — an inline copy freezes the window for
    minutes with no repaint, which reads as a crash and invites the force-quit that produces the
    half-written destination the class above exists to prevent.
    """

    def test_the_folder_copy_is_scheduled_through_run_task(self, monkeypatch, tmp_path):
        """Asserted on the SCHEDULER, not on a thread id: ``run_task`` is the project's single
        background-work primitive, and in tests it runs inline (``RAMAN_SYNC_COMPUTE=1``), so "did it
        go through the primitive" is the checkable claim. The recorded worker NAME must be the one
        classified swap-safe in ``test_well_swap._UNGROUPED_CLASSIFICATION``, so the two cannot drift.
        """
        import os
        from raman.core import qt_worker
        src = TestSaveAsIsAllOrNothing._source(tmp_path)
        dest = str(tmp_path / "Copy.rexp")
        scheduled = []
        real = qt_worker.run_task

        def _record(fn, **kw):
            scheduled.append(kw.get("name"))
            return real(fn, **kw)

        monkeypatch.setattr(qt_worker, "run_task", _record)
        assert ne._copy_experiment_tree_off_thread(src, dest) is True
        assert scheduled == ["experiment-save-as"], scheduled
        assert os.path.isfile(os.path.join(dest, "experiment.json"))

    def test_the_controller_save_as_goes_through_the_scheduler_too(self, monkeypatch, tmp_path):
        """The binding that matters: it is ``save_experiment_as`` — the function the QAction calls —
        that must schedule, not merely a helper nothing reaches. Probed through the real controller
        with a real folder-to-folder copy."""
        import os
        from raman.app import dialogs
        from raman.core import qt_worker
        ctrl, _calls = _cold_start_controller(monkeypatch)
        first = str(tmp_path / "First.rexp")
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: first)
        TestSaveAsRoundTrip._menu(monkeypatch, ctrl)["Save Experiment As"].handler()

        scheduled = []
        real = qt_worker.run_task
        monkeypatch.setattr(qt_worker, "run_task",
                            lambda fn, **kw: (scheduled.append(kw.get("name")), real(fn, **kw))[1])
        second = str(tmp_path / "Second.rexp")
        assert ctrl.save_experiment_as(second, name="Second").get("saved") is True
        assert scheduled == ["experiment-save-as"], scheduled
        assert os.path.isfile(os.path.join(second, "experiment.json"))

    def test_a_copy_failure_comes_back_out_of_the_scheduler(self, monkeypatch, tmp_path):
        """``run_task`` hands a raised exception to ``on_error`` instead of propagating it, so the
        wrapper has to re-raise or a failed Save As would report success."""
        src = TestSaveAsIsAllOrNothing._source(tmp_path)
        TestSaveAsIsAllOrNothing._fails_on_nth(monkeypatch, 1)
        with pytest.raises(OSError):
            ne._copy_experiment_tree_off_thread(src, str(tmp_path / "Copy.rexp"))

    #: Driven in a SUBPROCESS, with a timeout. Under the test conftest ``run_task`` is synchronous
    #: (``RAMAN_SYNC_COMPUTE=1``), so the dialog and the nested event loop below are never entered by
    #: any other test in this file — the one piece of this change whose failure mode is a HANG rather
    #: than a wrong answer is therefore the one piece nothing exercises. A hung test in-process is
    #: indistinguishable from a slow one; a subprocess with a timeout fails.
    _ASYNC_DRIVER = '''
import os, sys, time
sys.path.insert(0, {src!r})
os.environ["RAMAN_SYNC_COMPUTE"] = "0"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from qtpy.QtCore import QTimer
from qtpy.QtWidgets import QApplication, QProgressDialog
app = QApplication.instance() or QApplication([])
from raman.app import napari_explorer as ne
from raman.core import qt_worker
qt_worker.set_synchronous(False)

slow = {slow!r}
real_copy_one = ne._copy_one_file
def _slow_copy(s, d, **kw):
    time.sleep(0.4)
    return real_copy_one(s, d, **kw)
if slow:
    ne._copy_one_file = _slow_copy

if {pump!r}:
    # Reproduce what a modal QProgressDialog does on a real platform: setValue() pumps the event
    # queue. Held long enough for the worker to finish first, so its terminal callback is delivered
    # BEFORE exec() would be reached — the race the `if not outcome` guard exists for. Only the first
    # call waits; the later progress updates must not each cost a second.
    from qtpy.QtWidgets import QProgressDialog as _QPD
    _real_set_value, _first = _QPD.setValue, [True]
    def _pumping(self, v):
        if _first[0]:
            _first[0] = False
            time.sleep(0.6)
            app.processEvents()
        return _real_set_value(self, v)
    _QPD.setValue = _pumping

if {cancel!r}:
    from qtpy.QtWidgets import QPushButton
    def _press_cancel(tries=40):
        for w in app.topLevelWidgets():
            if isinstance(w, QProgressDialog):
                btn = w.findChild(QPushButton)
                print("FOUND_DIALOG", btn is not None)
                # CLICK the button: QProgressDialog.cancel() is the SLOT the click is wired to and
                # does not itself emit canceled(), so calling it proves nothing about the wiring.
                btn.click()
                return
        if tries:
            QTimer.singleShot(50, lambda: _press_cancel(tries - 1))
        else:
            print("FOUND_DIALOG never")
    QTimer.singleShot(250, _press_cancel)

t0 = time.time()
ok = ne._copy_experiment_tree_off_thread({src_dir!r}, {dest!r})
print("RESULT", ok, round(time.time() - t0, 2))
print("DEST_EXISTS", os.path.isdir({dest!r}))
print("LEFTOVERS", [n for n in os.listdir({parent!r}) if ".part" in n])
'''

    @staticmethod
    def _drive_async(tmp_path, *, cancel, slow, pump=False, timeout=180):
        """Run the asynchronous copy in a child process and return its stdout."""
        import os
        import subprocess
        import sys
        src_dir = TestSaveAsIsAllOrNothing._source(tmp_path, wells=("A1", "A2", "A3", "A4", "A5"))
        dest = str(tmp_path / "Copy.rexp")
        src_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(ne.__file__))))
        script = TestSaveAsRunsOffTheUiThread._ASYNC_DRIVER.format(
            src=src_root, src_dir=src_dir, dest=dest, parent=str(tmp_path),
            cancel=cancel, slow=slow, pump=pump)
        done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                              timeout=timeout)
        assert done.returncode == 0, done.stderr[-3000:]
        return done.stdout

    def test_the_asynchronous_copy_finishes_and_leaves_the_nested_loop(self, tmp_path):
        """The hang guard. A modal ``QProgressDialog.setValue`` pumps the event queue itself, so the
        task's terminal callback can be delivered BEFORE ``exec()`` is reached — and ``quit()`` before
        ``exec()`` is a no-op, which would leave the app stuck on a dialog nothing can close."""
        out = self._drive_async(tmp_path, cancel=False, slow=False)
        assert "RESULT True" in out, out
        assert "DEST_EXISTS True" in out, out
        assert "LEFTOVERS []" in out, out

    def test_a_copy_that_finishes_before_the_dialog_is_shown_does_not_hang(self, tmp_path):
        """The specific race, made deterministic. On a real platform a MODAL ``QProgressDialog``
        pumps the event queue inside ``setValue``, so a short copy's terminal callback can be
        delivered before ``exec()`` is reached — and ``QEventLoop.quit()`` before ``exec()`` is a
        no-op, leaving the application frozen on a dialog nothing can close. The child reproduces the
        pump; if the guard before ``exec()`` is removed, this stops returning at all, which is why it
        runs out of process on a short timeout instead of in this one."""
        out = self._drive_async(tmp_path, cancel=False, slow=False, pump=True, timeout=30)
        assert "RESULT True" in out, out
        assert "DEST_EXISTS True" in out, out

    def test_cancelling_the_progress_dialog_returns_without_writing_anything(self, tmp_path):
        """Cancel must be a live button, not decoration: pressing it has to end the wait AND leave the
        destination absent, with the staging folder cleaned up by the worker as it unwinds."""
        out = self._drive_async(tmp_path, cancel=True, slow=True)
        assert "RESULT False" in out, out
        assert "DEST_EXISTS False" in out, out

    def test_the_helper_is_qt_free_so_it_can_run_on_a_worker(self):
        """The body handed to the thread must touch no Qt: the dialog, the loop and the adoption all
        stay on the main thread in :func:`_copy_experiment_tree_off_thread`. Checked by source, since
        the failure is an import or an attribute reached at run time on a real 40 GB copy."""
        import inspect
        body = "".join(inspect.getsource(fn) for fn in
                       (ne._copy_experiment_tree, ne._copy_one_file, ne._tree_contents,
                        ne._publish_copied_tree, ne._discard_tree))
        for banned in ("qtpy", "QProgressDialog", "QEventLoop", "dialogs."):
            assert banned not in body, f"the worker body references {banned}"


class TestSessionToolbarButtons:
    """``_install_save_button`` — the menubar's corner buttons, which are the WHOLE session ``.zip``
    surface now that the File menu is two experiment-folder entries.

    Saving and opening must BOTH be here: an app that can write a file it cannot read back is a trap,
    and ``targeting_session_ops["load"]`` is the only route into a loose bundle (the Targeting Setup
    drop widget takes images only).
    """

    @staticmethod
    def _window():
        from qtpy.QtCore import Qt
        from qtpy.QtWidgets import QMainWindow
        _qapp()
        win = QMainWindow()
        win.resize(900, 400)
        bar = win.menuBar()
        bar.addMenu("&File")
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        return win, bar

    def test_both_buttons_exist_and_each_reaches_its_own_handler(self):
        """DISTINCT probes: equal values would hide a crossed wiring, and clicking save must never
        open, nor open save."""
        fired = []
        win, bar = self._window()
        save_btn, open_btn = ne._install_save_button(
            bar, win, lambda: fired.append("save"), lambda: fired.append("open"))
        assert open_btn is not None, "there is no way to open a session bundle"
        save_btn.click()
        open_btn.click()
        assert fired == ["save", "open"]
        win.close()

    def test_the_open_button_says_what_it_opens(self):
        win, bar = self._window()
        _save_btn, open_btn = ne._install_save_button(bar, win, lambda: None, lambda: None)
        tip = open_btn.toolTip()
        assert "session" in tip.lower() and ".zip" in tip.lower(), tip
        assert tip[:1] == tip[:1].upper() and not tip.endswith("..."), tip
        win.close()

    def test_the_save_button_and_its_shortcut_both_still_work(self):
        """The floppy is the only session SAVE route; the operator decision moved sessions here, it did
        not remove them."""
        fired = []
        win, bar = self._window()
        save_btn, _open = ne._install_save_button(bar, win, lambda: fired.append("save"),
                                                  lambda: None)
        save_btn.click()
        bar._save_shortcut.activated.emit()
        assert fired == ["save", "save"]
        win.close()

    def test_no_open_handler_leaves_the_save_button_alone(self):
        """The parameter is optional so the helper keeps working for any caller that has no loader."""
        fired = []
        win, bar = self._window()
        save_btn, open_btn = ne._install_save_button(bar, win, lambda: fired.append("save"))
        assert open_btn is None
        save_btn.click()
        assert fired == ["save"]
        win.close()

    def test_both_icons_actually_paint_inside_the_menubar(self):
        """Measured, not assumed. An older note in this helper claimed a QWidget+layout corner widget
        did not render and "the icon vanished"; two buttons need such a wrapper, so the claim is
        re-measured here rather than trusted — render the menubar and count non-background pixels
        inside each button's rect. Zero ink for either button is the failure that note describes.
        """
        from qtpy.QtCore import QPoint, Qt
        from qtpy.QtGui import QColor, QImage, QPainter
        app = _qapp()
        win, bar = self._window()
        save_btn, open_btn = ne._install_save_button(bar, win, lambda: None, lambda: None)
        win.show()
        app.processEvents()

        img = QImage(bar.size(), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        bar.render(p, QPoint(0, 0))
        p.end()

        def _ink(btn):
            origin = btn.mapTo(bar, btn.rect().topLeft())
            n = 0
            for y in range(origin.y(), min(origin.y() + btn.height(), img.height())):
                for x in range(origin.x(), min(origin.x() + btn.width(), img.width())):
                    px = img.pixel(x, y)
                    if (px >> 24) & 0xFF and sum(QColor(px).getRgb()[:3]) < 600:
                        n += 1
            return n

        assert bar.width() > 0 and img.width() > 0
        save_ink, open_ink = _ink(save_btn), _ink(open_btn)
        assert save_ink > 50, f"the save icon did not paint ({save_ink} px)"
        assert open_ink > 50, f"the open icon did not paint ({open_ink} px)"
        # ...SIDE BY SIDE, not stacked. Ink alone is not enough: a button parented to the menubar and
        # never laid out still paints — at the origin, underneath its neighbour — so this pins that
        # each one occupies its own rectangle inside the corner widget.
        corner = bar._session_corner_widget
        assert save_btn.parent() is corner and open_btn.parent() is corner
        assert not save_btn.geometry().intersects(open_btn.geometry()), (
            f"the two buttons overlap: {save_btn.geometry()} vs {open_btn.geometry()}")
        for b in (save_btn, open_btn):
            assert corner.rect().contains(b.geometry()), (
                f"{b.toolTip()!r} is outside the corner widget: {b.geometry()} in {corner.rect()}")
        # ...and they are two DIFFERENT glyphs. Compared as PIXELS: every QIcon built here is a fresh
        # object, so identity or ``cacheKey()`` would differ even if both buttons drew the same floppy,
        # which is exactly the confusion this rules out.
        def _glyph(icon):
            im = QImage(48, 48, QImage.Format_ARGB32)
            im.fill(Qt.transparent)
            q = QPainter(im)
            icon.paint(q, 0, 0, 48, 48)
            q.end()
            return tuple(im.pixel(x, y) for y in range(0, 48, 2) for x in range(0, 48, 2))

        assert _glyph(save_btn.icon()) != _glyph(open_btn.icon()), (
            "both toolbar buttons draw the same glyph")
        win.close()

    def test_the_corner_widget_cannot_collapse_to_nothing(self):
        """The defence against the failure mode the old note describes: a wrapper laid out to zero
        width would render nothing at all, whatever its children say."""
        win, bar = self._window()
        ne._install_save_button(bar, win, lambda: None, lambda: None)
        corner = bar._session_corner_widget
        assert corner.minimumWidth() > 0 and corner.minimumHeight() > 0
        assert corner.sizeHint().width() >= corner.minimumWidth()
        win.close()

    def test_main_hands_the_open_button_the_session_loader(self):
        """The wiring the unit tests above cannot see: ``main()`` must pass the loader in, or the
        button exists in the helper and never in the app."""
        import inspect
        import re
        src = inspect.getsource(ne.main)
        call = re.search(r"_install_save_button\((.*?)\)", src, re.S)
        assert call, "main() no longer installs the session buttons"
        assert "_menu_load_session" in call.group(1), (
            f"main() does not hand _install_save_button the session loader: {call.group(1)!r}")


class TestSessionSaveAsIsReachable:
    """Saving a session under a NEW name — the route the 2026-07-28 File-menu rewrite deleted.

    ``_menu_save_session`` was the only caller of ``targeting_session._save_session(save_as=True)``.
    Removing it left the floppy, which hard-codes ``save_as=False``, so once a session had a name the
    operator could only overwrite it: no rename, no save-a-copy, no keeping the pre-edit bundle beside
    the edited one. A session ``.zip`` is a lab data record and forking one before an edit is an
    ordinary thing to want; the loss was silent, so it needs a guard and not just a fix.
    """

    def test_the_prompting_save_still_has_a_caller_somewhere_in_the_app(self):
        """The regression itself, stated as a fact about the codebase: if nothing calls
        ``save_as=True`` then ``targeting_session._save_session``'s prompt branch is dead code and the
        operator has no way to name a session twice. Scans the shipped sources, so it fails whichever
        route is deleted next."""
        import ast
        import pathlib
        root = pathlib.Path(ne.__file__).resolve().parents[1]      # .../src/raman
        callers = []
        for py in sorted(root.rglob("*.py")):
            if py.name.startswith("test_"):
                continue
            # PARSED, not grepped. The prose around this code says "save_as=True" repeatedly — the
            # docstring explaining why the route exists, the comment on the handler — so a substring
            # search would go on passing after the last real call site was deleted, which is the exact
            # failure it is here to catch.
            for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                for kw in node.keywords:
                    if kw.arg == "save_as" and getattr(kw.value, "value", None) is True:
                        callers.append(f"{py.relative_to(root)}:{node.lineno}")
        assert callers, ("nothing in the app calls _save_session(save_as=True) — session Save As is "
                         "unreachable and a named session can only be overwritten")

    @staticmethod
    def _ops(aimed):
        """The two handlers built over recording stand-ins. ``aimed`` collects every aim attempt, so
        "Save As does not aim" is measured rather than read off the source."""
        calls = []
        opened = []
        hook = {"fn": lambda: (aimed.append(True), True)[1]}
        save, save_as = ne._make_session_toolbar_ops(
            lambda: opened.append(True), {"save": lambda save_as=False: calls.append(save_as)}, hook)
        return save, save_as, calls, opened

    def test_the_floppy_saves_silently_and_save_as_prompts(self):
        """DISTINCT arguments, not two handlers that merely look different: the floppy must pass
        ``save_as=False`` and the new one ``save_as=True``, or the pair collapses back into the single
        overwrite-only behaviour the defect describes."""
        aimed = []
        save, save_as, calls, opened = self._ops(aimed)
        save()
        save_as()
        assert calls == [False, True], calls
        assert opened == [True, True], "a handler fired without building the Targeting Setup panel"

    def test_save_as_does_not_aim_the_save_at_a_well_of_the_open_experiment(self):
        """``_aim_save_at_experiment`` points the save at a WELL inside the open experiment so the
        floppy can write silently. Doing that on a Save As would defeat the whole request — the
        operator asked to name the file, not to file it under a well.

        The floppy is fired FIRST as the control, so "no aim" is a difference between the two and not
        a hook that was never reachable in this fixture.
        """
        aimed = []
        save, save_as, _calls, _opened = self._ops(aimed)
        save()
        assert aimed == [True], "the control failed: the silent save did not aim at a well either"
        save_as()
        assert aimed == [True], "Save As filed the session under a well instead of asking for a name"

    def test_main_installs_both_handlers_on_the_toolbar(self):
        """The wiring a unit test on the factory cannot see: ``main()`` must build the pair AND hand
        the Save As one to the toolbar, or it exists and is unreachable — which is the defect."""
        import inspect
        import re
        src = inspect.getsource(ne.main)
        assert "_make_session_toolbar_ops(" in src, "main() no longer builds the session handlers"
        call = re.search(r"_install_save_button\((.*?)\)", src, re.S)
        assert call and "_toolbar_save_session_as" in call.group(1), (
            f"main() builds the Save As handler but never installs it: {call.group(1)!r}")

    def test_the_factory_is_called_after_its_arguments_exist(self):
        """The factory takes ``_open_targeting_setup_window`` BY VALUE, and ``main()`` binds that name
        far down its body — so calling the factory where the old inline closures sat raised
        ``UnboundLocalError`` before the window ever appeared. The fast suite never boots ``main()``,
        so nothing but a real launch caught it (2026-07-28); this is the cheap standing guard.

        Ordering only, in ``main()``'s own source: a closure defers its lookups to call time and an
        argument does not, and that difference is invisible to every other test here.
        """
        import inspect
        src = inspect.getsource(ne.main)
        for dependency in ("def _open_targeting_setup_window(", "_targeting_session_ops = {}",
                           '_exp_save_hook = {"fn": None}'):
            where = src.find(dependency)
            assert where >= 0, f"main() no longer contains {dependency!r}"
            assert where < src.find("_make_session_toolbar_ops("), (
                f"main() calls _make_session_toolbar_ops before binding {dependency!r} — that is an "
                "UnboundLocalError at startup, not a test failure")

    def test_the_three_session_buttons_each_reach_their_own_handler(self):
        """DISTINCT probes: equal values would hide a crossed wiring, and a Save As button that
        silently overwrote would be worse than no button."""
        fired = []
        win, bar = TestSessionToolbarButtons._window()
        save_btn, open_btn = ne._install_save_button(
            bar, win, lambda: fired.append("save"), lambda: fired.append("open"),
            lambda: fired.append("save_as"))
        save_as_btn = bar._save_as_button
        assert save_as_btn is not None, "there is no way to save a session under a new name"
        save_btn.click()
        save_as_btn.click()
        open_btn.click()
        assert fired == ["save", "save_as", "open"]
        win.close()

    def test_ctrl_shift_s_saves_as_and_ctrl_s_does_not(self):
        """The two shortcuts must not be the same action wearing two hats — and Ctrl+S must keep
        saving silently, which is what makes the pair worth having."""
        fired = []
        win, bar = TestSessionToolbarButtons._window()
        ne._install_save_button(bar, win, lambda: fired.append("save"), lambda: fired.append("open"),
                                lambda: fired.append("save_as"))
        bar._save_shortcut.activated.emit()
        bar._save_as_shortcut.activated.emit()
        assert fired == ["save", "save_as"]
        assert bar._save_as_shortcut.key().toString().lower() == "ctrl+shift+s", (
            bar._save_as_shortcut.key().toString())
        win.close()

    def test_the_save_as_button_says_what_it_does(self):
        win, bar = TestSessionToolbarButtons._window()
        ne._install_save_button(bar, win, lambda: None, lambda: None, lambda: None)
        tip = bar._save_as_button.toolTip()
        assert "session" in tip.lower() and "new name" in tip.lower(), tip
        assert tip[:1] == tip[:1].upper() and not tip.endswith("..."), tip
        win.close()

    def test_omitting_the_handler_leaves_the_other_two_buttons_alone(self):
        """The parameter is optional, like the loader's, so any caller without a Save As route still
        gets a working pair rather than an exception."""
        fired = []
        win, bar = TestSessionToolbarButtons._window()
        save_btn, open_btn = ne._install_save_button(bar, win, lambda: fired.append("save"),
                                                     lambda: fired.append("open"))
        assert bar._save_as_button is None and bar._save_as_shortcut is None
        save_btn.click()
        open_btn.click()
        assert fired == ["save", "open"]
        win.close()

    def test_all_three_buttons_paint_side_by_side_with_three_different_glyphs(self):
        """Measured, not assumed — the same ink-and-geometry check the two-button case gets, extended
        to the third. A button that paints nothing, sits under its neighbour, or draws the SAME floppy
        as the plain save is not a route the operator can find."""
        from qtpy.QtCore import QPoint, Qt
        from qtpy.QtGui import QColor, QImage, QPainter
        app = _qapp()
        win, bar = TestSessionToolbarButtons._window()
        save_btn, open_btn = ne._install_save_button(bar, win, lambda: None, lambda: None,
                                                     lambda: None)
        save_as_btn = bar._save_as_button
        win.show()
        app.processEvents()

        img = QImage(bar.size(), QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        bar.render(p, QPoint(0, 0))
        p.end()

        def _ink(btn):
            origin = btn.mapTo(bar, btn.rect().topLeft())
            n = 0
            for y in range(origin.y(), min(origin.y() + btn.height(), img.height())):
                for x in range(origin.x(), min(origin.x() + btn.width(), img.width())):
                    px = img.pixel(x, y)
                    if (px >> 24) & 0xFF and sum(QColor(px).getRgb()[:3]) < 600:
                        n += 1
            return n

        buttons = (save_btn, save_as_btn, open_btn)
        for b in buttons:
            assert _ink(b) > 50, f"{b.toolTip()!r} did not paint ({_ink(b)} px)"
        corner = bar._session_corner_widget
        for b in buttons:
            assert b.parent() is corner and corner.rect().contains(b.geometry()), b.geometry()
        for i, a in enumerate(buttons):
            for b in buttons[i + 1:]:
                assert not a.geometry().intersects(b.geometry()), (
                    f"{a.toolTip()!r} overlaps {b.toolTip()!r}")

        def _glyph(icon):
            im = QImage(48, 48, QImage.Format_ARGB32)
            im.fill(Qt.transparent)
            q = QPainter(im)
            icon.paint(q, 0, 0, 48, 48)
            q.end()
            return tuple(im.pixel(x, y) for y in range(0, 48, 2) for x in range(0, 48, 2))

        glyphs = [_glyph(b.icon()) for b in buttons]
        assert len(set(glyphs)) == 3, "two of the three toolbar buttons draw the same glyph"
        win.close()
