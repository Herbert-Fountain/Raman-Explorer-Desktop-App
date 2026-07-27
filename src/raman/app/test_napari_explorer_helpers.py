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

from raman.app import napari_explorer as ne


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
    """``_build_file_menu`` — this app's session entries plus the prune that hides napari's own File
    actions (hidden, not removed, so napari's internals and shortcuts stay intact)."""

    def test_adds_the_session_entries_and_returns_them(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu, None, lambda: None, lambda: None)
        assert [a.text for a in menu.added] == ["Save As", "Open Session"]
        assert acts == set(menu.added)

    def test_pruning_hides_napari_own_entries_but_keeps_ours(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        ne._build_file_menu(menu, None, lambda: None, lambda: None)
        intruder = menu.addAction("Save Screenshot")     # as if napari repopulated the menu
        menu.show_menu()
        assert intruder.visible is False
        assert all(a.visible for a in menu.added if a is not intruder)

    def test_falls_back_to_the_menubar_when_there_is_no_file_menu(self):
        bar = _FakeMenu()
        acts = ne._build_file_menu(None, bar, lambda: None, lambda: None)
        assert [a.text for a in bar.added] == ["Save Session", "Open Session"]
        assert acts == set()


class TestWireExperimentFileActions:
    """``_wire_experiment_file_actions`` — File ▸ New/Open Experiment. Wired AFTER the File menu is
    built, because the actions need a controller that cannot exist that early."""

    def _controller(self):
        calls = []
        return types.SimpleNamespace(
            calls=calls,
            new_experiment=lambda folder, name="": calls.append(("new", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)))

    def test_adds_both_actions_and_registers_them_with_the_prune_set(self, monkeypatch):
        monkeypatch.setattr(ne, "_square_menu_corners", lambda _m: None)
        menu = _FakeMenu()
        acts = ne._build_file_menu(menu, None, lambda: None, lambda: None)
        ne._wire_experiment_file_actions(menu, None, acts, self._controller())
        assert ([a.text for a in menu.added][-3:]
                == ["New Experiment", "Open Experiment", "Save Experiment"])
        # Registering into the prune set is what stops them being hidden on the next show — the set is
        # re-read by the closure, so a late addition survives.
        menu.show_menu()
        assert all(a.visible for a in menu.added)

    def test_new_experiment_creates_the_folder_the_operator_named(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        ctl = self._controller()
        new, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        new()
        (kind, folder, name), = ctl.calls
        assert kind == "new" and name == "Dox #3"
        assert folder.replace("\\", "/").endswith("/plates/Dox #3.rexp")

    def test_new_experiment_does_nothing_if_the_prompt_is_dismissed(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        ctl = self._controller()
        new, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        new()
        assert ctl.calls == []

    def test_an_existing_experiment_is_reported_not_overwritten(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "/plates/Dox #3.rexp")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            new_experiment=lambda *a, **k: (_ for _ in ()).throw(FileExistsError()),
            open_experiment=lambda *a, **k: None)
        new, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        new()                                    # must not raise out to the menu
        assert shown and "already contains an experiment" in shown[0]

    def test_opening_a_folder_that_is_not_an_experiment_is_reported(self, monkeypatch):
        from raman.app import dialogs
        shown = []
        monkeypatch.setattr(dialogs, "get_directory", lambda *a, **k: "/somewhere")
        monkeypatch.setattr(dialogs, "error", lambda _o, msg: shown.append(msg))
        ctl = types.SimpleNamespace(
            new_experiment=lambda *a, **k: None,
            open_experiment=lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
        _new, open_exp = ne._wire_experiment_file_actions(None, None, None, ctl)
        open_exp()
        assert shown and "experiment.json" in shown[0]


class TestNewExperimentLocation:
    """New Experiment asks ONCE, in the folder where session bundles already live.

    The first cut asked for a name with ``dialogs.text_input`` and then a directory. That shipped two
    bugs in one line: ``text_input`` returns ``(text, ok)`` — a TUPLE — so a Cancel returned
    ``("", False)``, which is truthy and sailed past the falsiness check; and the tuple travelled into
    ``Experiment.name``, where the panel's ``QLabel(name)`` raised. One save-file prompt has neither
    failure mode and puts the experiment in the right place by default.
    """

    def _ctl(self, calls):
        return types.SimpleNamespace(
            default_location=lambda: "/data/targeting/sessions",
            new_experiment=lambda folder, name="": calls.append(("new", folder, name)),
            open_experiment=lambda folder: calls.append(("open", folder)))

    def test_it_starts_in_the_sessions_folder(self, monkeypatch):
        from raman.app import dialogs
        seen = {}

        def _save(owner, title, *, start_dir="", name="", filt=""):
            seen.update(start_dir=start_dir, name=name)
            return "/data/targeting/sessions/Dox #3.rexp"

        monkeypatch.setattr(dialogs, "get_save_file", _save)
        calls = []
        new, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        new()
        assert seen["start_dir"] == "/data/targeting/sessions"
        assert calls and calls[0][1].endswith("Dox #3.rexp")

    def test_the_name_is_a_string_taken_from_the_folder_stem(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Dox #3.rexp")
        calls = []
        new, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        new()
        _kind, _folder, name = calls[0]
        assert isinstance(name, str), f"name reached the container as {type(name).__name__}"
        assert name == "Dox #3", "the suffix is not part of the experiment's name"

    def test_the_suffix_is_added_when_the_operator_omits_it(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file",
                            lambda *a, **k: "/data/targeting/sessions/Plate 7")
        calls = []
        new, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        new()
        assert calls[0][1].endswith(".rexp") and calls[0][2] == "Plate 7"

    def test_cancelling_creates_nothing(self, monkeypatch):
        from raman.app import dialogs
        monkeypatch.setattr(dialogs, "get_save_file", lambda *a, **k: "")
        calls = []
        new, _open = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
        new()
        assert calls == []

    def test_open_experiment_also_starts_in_the_sessions_folder(self, monkeypatch):
        from raman.app import dialogs
        seen = {}

        def _dir(owner, title, *, start_dir=""):
            seen["start_dir"] = start_dir
            return "/data/targeting/sessions/Plate 7.rexp"

        monkeypatch.setattr(dialogs, "get_directory", _dir)
        calls = []
        _new, open_exp = ne._wire_experiment_file_actions(None, None, None, self._ctl(calls))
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
            new_experiment=lambda folder, name="": calls.append(("new", folder, name)),
            open_experiment=lambda folder: None)
        new, _open = ne._wire_experiment_file_actions(None, None, None, ctl)
        new()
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
