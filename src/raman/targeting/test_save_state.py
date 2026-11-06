"""Unsaved-changes ('dirty') tracking + window title + save-name reuse (request 13, 2026-07-17).

The dirty flag drives the title bar's saved/unsaved indicator; it is set by the coarse user-edit
handlers (via ``_mark_dirty``) and cleared on a successful save or a fresh load (``_mark_clean``). These
pin the title strings, the flag transitions, and — statically — that the edit handlers actually mark
dirty and that save/load clear it.
"""
import ast
import os
import types

import pytest
from qtpy.QtWidgets import QApplication

from raman.targeting.targeting_session import SessionMixin

_HERE = os.path.dirname(__file__)


@pytest.fixture(scope="module")
def _app():
    return QApplication.instance() or QApplication([])


def _ns():
    from unittest.mock import MagicMock
    ns = MagicMock()
    ns._state = {}
    ns._viewer = MagicMock()
    # Bind the REAL title updater so _mark_dirty/_mark_clean drive real title code, not a mock no-op.
    ns._update_window_title = types.MethodType(SessionMixin._update_window_title, ns)
    # _settle_launch_state delegates to _mark_clean, so bind that for real too — a mock would report
    # success without clearing anything.
    ns._mark_clean = types.MethodType(SessionMixin._mark_clean, ns)
    return ns


def test_mark_dirty_sets_the_flag_and_shows_unsaved_in_the_title(_app):
    ns = _ns()
    ns._state = {"session_path": "/x/well1.zip"}
    SessionMixin._mark_dirty(ns)
    assert ns._state["_dirty"] is True
    assert "well1.zip" in ns._viewer.title and "Unsaved changes" in ns._viewer.title


def test_mark_clean_clears_the_flag_and_shows_saved(_app):
    ns = _ns()
    ns._state = {"session_path": "/x/well1.zip", "_dirty": True}
    SessionMixin._mark_clean(ns)
    assert ns._state["_dirty"] is False
    assert "Saved" in ns._viewer.title and "Unsaved" not in ns._viewer.title


def test_title_reads_fresh_then_untitled_then_named(_app):
    ns = _ns()
    ns._state = {}                                    # fresh launch: no file, no edits
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title == "Raman Cell Explorer"
    ns._state = {"_dirty": True}                      # new work, never saved
    SessionMixin._update_window_title(ns)
    assert "Untitled session" in ns._viewer.title and "Unsaved changes" in ns._viewer.title
    ns._state = {"session_path": "/a/b/cells.zip", "_dirty": False}   # named + saved
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title == "Raman Cell Explorer — cells.zip — Saved"


# ---- the shared AppState hook: whole-value savable writes from ANY window mark dirty ------------

def test_appstate_hook_marks_dirty_on_savable_writes_only():
    from raman.core.app_state import AppState
    st = AppState()
    hits = []
    st._dirty_cb = lambda k: hits.append(k)
    st["landmarks"] = [{"label": "L1"}]           # savable (_extra) -> fires
    st["mosaic_cells"] = [{"id": 1}]              # savable (routed to segmentation) -> fires
    assert hits == ["landmarks", "mosaic_cells"]
    st["round_view"] = "r2"                        # transient view state -> must NOT fire
    st["band_results_token"] = "tok"             # derived cache -> must NOT fire
    assert hits == ["landmarks", "mosaic_cells"]  # unchanged


def test_appstate_suspend_dirty_suppresses_then_restores():
    from raman.core.app_state import AppState
    st = AppState()
    hits = []
    st._dirty_cb = lambda k: hits.append(k)
    with st.suspend_dirty():
        st["blank_px"] = [[1, 2]]                  # savable, but inside a load/save window
    assert hits == []
    st["blank_px"] = [[3, 4]]                       # after the block -> fires
    assert hits == ["blank_px"]


# ---- static coverage guards: the edit surface marks dirty; save/load clear it -------------------

_DIRTY_HANDLERS = {
    # A colour is a saved change once its image is ON its row (_load_fl_channel_async's apply), never at the
    # Add press — a refused or declined file used to mark the well unsaved (2026-10-21, well D1).
    "targeting_display.py": ["_load_bf_async", "_load_fl_channel_async", "_remove_fl_channel", "_on_rotate_fl",
                             "_nudge_fl"],
    "targeting_segmentation.py": ["_on_segment_mosaic", "_on_segment_nuclei", "_on_compute_readouts"],
    "targeting_registration.py": ["_add_landmark", "_clear_all_landmarks", "_click_landmark",
                                  "_mk_stage_upd", "_mk_z_upd"],
    "targeting_acquisition.py": ["_set_band_results"],
    "targeting_gating.py": ["_toggle_cell_exclusion", "_place_or_remove_blank", "_clear_blanks",
                            "_commit_region_polygon", "_commit_include_polygon",
                            "_on_fl_name_edited", "_on_fl_mode_changed", "_open_gate_dialog", "_set_gate_channel"],
}


def test_edit_handlers_mark_the_session_dirty():
    # A regression guard + audit of coverage: each listed user-edit handler must call self._mark_dirty()
    # so the title bar's "unsaved" indicator actually fires. Removing a hook fails here.
    for fname, handlers in _DIRTY_HANDLERS.items():
        src = open(os.path.join(_HERE, fname), encoding="utf-8").read()
        funcs = {n.name: n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef)}
        for h in handlers:
            assert h in funcs, f"{fname}: edit handler {h} not found"
            body = ast.get_source_segment(src, funcs[h])
            assert "_mark_dirty()" in body, f"{fname}:{h} must call self._mark_dirty()"


def test_save_and_load_clear_the_dirty_flag_and_save_remembers_the_name():
    src = open(os.path.join(_HERE, "targeting_session.py"), encoding="utf-8").read()
    # save completion (_on_done) + load completion (_apply_session) both mark clean.
    assert src.count("_mark_clean()") >= 2
    # a successful save remembers the file so the next save doesn't re-prompt.
    assert 'self._state["session_path"] = path' in src
    # the prompt is gated on save_as / no existing name (re-save is silent).
    assert "if save_as or not _existing:" in src


# ---- request batch 2026-07-18: silent Save icon (C) + fast FL-name dirty flip (D) ---------------

def test_save_icon_saves_silently_when_named():
    """The floppy is the session ``.zip`` SAVE route, and it re-saves without a dialog.

    Rewritten 2026-07-28. The original also pinned "File ▸ Save As still prompts", which stopped being
    a fact about sessions when the operator cut the File menu to two entries — Save As now writes the
    EXPERIMENT FOLDER, and session save/open moved onto the menubar's corner buttons. The half of the
    guard that is still about sessions (silent re-save, aimed at a well when an experiment is open)
    stays here; the File menu's own contents are guarded in
    ``raman/app/test_napari_explorer_helpers.py``.
    """
    from raman.app import napari_explorer as _ne
    src = open(os.path.join(_HERE, "..", "app", "napari_explorer.py"), encoding="utf-8").read()
    # the floppy icon (and Ctrl+S) route through a SILENT handler: op(save_as=False), which re-saves
    # to the named file without a dialog (and still prompts on the first/unnamed save inside
    # _save_session). Exercised rather than grepped since 2026-07-28: the two handlers moved out of
    # main() into _make_session_toolbar_ops, and the SECOND one now passes save_as=True on purpose, so
    # "the file contains op(save_as=False) somewhere" stopped being evidence about the floppy.
    #
    # Given a BRIGHT FIELD since 2026-07-29. The handler grew a second branch that day: with no
    # bright field loaded there is no session to write, so the floppy saves the experiment instead of
    # building a targeting session out of nothing (see ``_save``'s own operator report, and the
    # converse test below). This test is about the SESSION route, so it has to be in the state that
    # route exists for. Without the handle it was silently exercising the other branch and asserting
    # the session was written, which is the one thing that branch must not do.
    seen = []
    loaded = {"state": {"bf_img": object()}}
    silent, prompting = _ne._make_session_toolbar_ops(
        lambda: None, {"save": lambda save_as=False: seen.append(save_as)}, targeting_shared=loaded)
    silent()
    assert seen == [False], seen
    # the icon is wired to that silent handler, NOT an always-prompt one (the bug was save_as=True).
    # Since the Zoom Figure tab (2026-11-06) main() hands the floppy its pair through
    # _zoom_figure_controller.routed_saves, which presses the figure's save on that tab and the given
    # handler anywhere else (raman/app/test_napari_explorer_helpers.py holds the routing). So the pin is
    # that the SILENT handler goes in the SAVE slot of that pair, the prompting one second, and that the
    # wrapper's save press, off the tab, is the silent handler and nothing else.
    flat = " ".join(src.split())
    assert ("_install_save_button(_menubar, viewer.window._qt_window, "
            "*_zoom_figure_controller.routed_saves(_toolbar_save_session, _toolbar_save_session_as))") in flat
    routed_save, _routed_save_as = _ne._make_zoom_figure_controller(
        show_central_override=None, set_active_mode_style=None, get_experiment=None,
        experiment_folder=None, owner=None, cfg=None).routed_saves(silent, prompting)
    routed_save()
    assert seen == [False, False], seen
    # ...and with an experiment open it never asks which well (2026-09-22: it asked over a whole slide
    # whose wells were already named). What it saves then is pinned, on real objects, in
    # raman/app/test_floppy_saves_the_experiment.py; here only that the prompt is gone for good.
    assert "_ask_which_well" not in src and "did you just image" not in src


def test_the_floppy_writes_no_session_when_the_operator_has_imaged_nothing():
    """The other branch of the same handler, which had no test at all and is why the one above went
    red as soon as it was added.

    With no bright field loaded there is nothing a session ``.zip`` could hold. Building the panel to
    write one would produce an empty session and a prompt asking which well it belongs to, which is a
    question about a workflow the operator is not in. The button saves the EXPERIMENT instead.
    """
    from raman.app import napari_explorer as _ne
    seen, saved = [], []

    class _Controller:
        def save_experiment(self):
            saved.append("experiment")

        def experiment_folder(self):
            return os.path.join("nowhere", "Plate.rexp")

    silent, _prompting = _ne._make_session_toolbar_ops(
        lambda: seen.append("built the panel"),
        {"save": lambda save_as=False: seen.append(save_as)},
        targeting_shared={}, controller=_Controller())
    silent()
    assert seen == [], f"a session was built or written with no bright field loaded: {seen}"
    assert saved == ["experiment"], saved


def test_fl_names_mark_dirty_on_each_keystroke_via_textedited():
    # Targeting FL stain-name field (one per color row, built in targeting_window._build_fl_channel_row):
    # textEdited (user keystrokes only) -> _on_fl_name_edited, which stores the name on that color's record
    # and marks dirty (listed in _DIRTY_HANDLERS), so the title flips to "Unsaved changes" as you type
    # rather than only on focus-out. textEdited NOT textChanged, so the programmatic setText() during a
    # session restore or a row refresh does not falsely dirty a fresh load.
    win = open(os.path.join(_HERE, "targeting_window.py"), encoding="utf-8").read()
    assert "edt_name.textEdited.connect(lambda _text, _cid=cid: self._on_fl_name_edited(_cid, _text))" in win
    assert "edt_name.textChanged" not in win       # textChanged would false-dirty on restore setText
    # Explore gate group-name fields: textEdited -> _write_fl_gate_config flushes the typed name into
    # fl['gates'] AND marks dirty per keystroke; editingFinished keeps the expensive BF recolor on commit.
    ex = open(os.path.join(_HERE, "..", "app", "explore_window.py"), encoding="utf-8").read()
    assert "_w.textEdited.connect(lambda *_a: self._write_fl_gate_config())" in ex


# ---- the title names the EXPERIMENT once one is open (multi-well) -------------------------------
#
# The title used to describe only the session — the well INSIDE an experiment. So creating an
# experiment named "Plate A Experiment" left the bar reading "Untitled session — Unsaved changes",
# which named nothing the operator had just done and claimed unsaved work that did not exist. An
# experiment is the document now; a session is a well within it.

def test_the_title_names_an_open_experiment(_app):
    ns = _ns()
    ns._state = {"experiment_name": "Plate A Experiment"}
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title == "Raman Cell Explorer — Plate A Experiment"


def test_an_experiment_with_no_open_well_claims_no_save_state(_app):
    """Nothing is pending: the experiment index is rewritten on every edit. Saying "Unsaved changes"
    with no well open describes work that does not exist."""
    ns = _ns()
    ns._state = {"experiment_name": "Plate A Experiment", "_dirty": True}
    SessionMixin._update_window_title(ns)
    assert "Unsaved" not in ns._viewer.title and "Saved" not in ns._viewer.title


def test_the_title_names_the_open_well_and_its_save_state(_app):
    ns = _ns()
    ns._state = {"experiment_name": "Plate A Experiment", "active_well_id": "A3", "_dirty": True}
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title == "Raman Cell Explorer — Plate A Experiment — Well A3 — Unsaved changes"
    ns._state["_dirty"] = False
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title.endswith("Well A3 — Saved")


def test_the_experiment_name_wins_over_the_wells_bundle_filename(_app):
    """Inside an experiment the bundle path is an implementation detail — wells/A3.zip means nothing
    to the operator, who is looking for the plate they named."""
    ns = _ns()
    ns._state = {"experiment_name": "Plate A Experiment", "active_well_id": "A3",
                 "session_path": "/x/Plate A Experiment.rexp/wells/A3.zip", "_dirty": False}
    SessionMixin._update_window_title(ns)
    assert "Plate A Experiment" in ns._viewer.title and "A3.zip" not in ns._viewer.title


def test_a_plain_session_with_no_experiment_titles_exactly_as_before(_app):
    """The single-session workflow is untouched."""
    ns = _ns()
    ns._state = {"session_path": "/a/b/cells.zip", "_dirty": False}
    SessionMixin._update_window_title(ns)
    assert ns._viewer.title == "Raman Cell Explorer — cells.zip — Saved"


def test_a_non_string_experiment_name_does_not_break_the_title(_app):
    ns = _ns()
    ns._state = {"experiment_name": ("Plate A", True)}
    SessionMixin._update_window_title(ns)
    assert isinstance(ns._viewer.title, str)


# ---- a freshly launched app has no unsaved work -------------------------------------------------

def test_the_launch_title_does_not_claim_unsaved_changes(_app):
    """Seeding a default at construction (the "fl" glue dict is a savable key) fires the dirty hook,
    so the app launched reading "Untitled session — Unsaved changes" before the operator had touched
    anything. Verified at d63dd4a that this predates the multi-well work. A title that lies on launch
    is a title nobody reads."""
    ns = _ns()
    ns._state = {"_dirty": True}                       # as construction leaves it
    SessionMixin._settle_launch_state(ns)
    assert ns._state["_dirty"] is False
    assert ns._viewer.title == "Raman Cell Explorer"


def test_settling_the_launch_state_leaves_a_loaded_session_alone(_app):
    """Only a launch with nothing open is provably clean. If a session is already named, its flag is
    whatever the load/save path set and must not be overwritten."""
    ns = _ns()
    ns._state = {"session_path": "/x/well1.zip", "_dirty": True}
    SessionMixin._settle_launch_state(ns)
    assert ns._state["_dirty"] is True, "a named session's dirty flag is not ours to clear"
