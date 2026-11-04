"""Fast bit-rot guard for the gui_capture scenario registry.

The full scenarios only run inside a native-platform, real-session capture (too heavy for the fast
suite), but this pins that every scenario name stays REGISTERED and callable — so a rename/removal is
caught cheaply. In particular `perplexity_live` is the headless way to review the LIVE t-SNE
perplexity animation (colored scatter + the side colorbar) on real data; losing it would silently
send verification back to manual in-app checks.
"""
import pytest

from raman.app import gui_capture


def test_all_scenarios_are_callable():
    assert gui_capture._SCENARIOS, "the scenario registry must not be empty"
    for name, fn in gui_capture._SCENARIOS.items():
        assert callable(fn), f"scenario {name!r} is not callable"


def test_zoom_figure_is_a_mode_of_the_tour_and_a_scenario():
    assert "Zoom Figure" in gui_capture.CENTRAL_MODES
    assert gui_capture._SCENARIOS["zoom_figure"] is gui_capture._scenario_zoom_figure


@pytest.mark.parametrize("meta, results, code", [
    ({}, [{"png": "a.png", "error": None}], 0),
    ({}, [], 1),                                                # nothing captured is no clean run
    ({}, [{"png": "a.png", "error": None}, {"png": None, "error": "RuntimeError: NOT RUN"}], 1),
    ({}, [{"png": None, "error": None}], 1),
    ({"load_error": "no load path"}, [{"png": "a.png", "error": None}], 1),
    ({"scenario_error": "unknown scenario"}, [], 1),
])
def test_a_capture_exits_non_zero_on_any_error(meta, results, code):
    assert gui_capture.exit_code(meta, results) == code


def test_main_needs_no_session_and_hands_back_the_exit_code(monkeypatch, tmp_path):
    asked = {}

    def _run(session, out, settle_ms, scenario):
        asked["session"] = session
        return out, {"session": session}, [{"name": "Zoom Figure", "kind": "central", "png": None, "error": "boom"}]

    monkeypatch.setattr(gui_capture, "run_capture", _run)
    assert gui_capture.main(["--out", str(tmp_path)]) == 1
    assert asked["session"] is None


def test_band_assignments_scenario_is_registered():
    # the headless way to verify the Band Assignments viewer BUILDS + renders on a real session
    # (a construction change the fast suite alone cannot catch)
    assert "band_assignments" in gui_capture._SCENARIOS
    assert gui_capture._SCENARIOS["band_assignments"] is gui_capture._scenario_band_assignments


def test_ml_tab_scenario_is_registered():
    # boot-level guard that the Machine Learning tab wires into Results (the build_ml delegator reaches
    # AnalysisPanel) with its four sub-tabs — a construction path the fast unit suite cannot see, and
    # exactly the wiring that was briefly missing during the tab's first build.
    assert "ml_tab" in gui_capture._SCENARIOS
    assert gui_capture._SCENARIOS["ml_tab"] is gui_capture._scenario_ml_tab


def test_perplexity_live_scenario_is_registered():
    # the headless live-t-SNE review harness (Results -> Clustering -> t-SNE, generate on real data,
    # grab the scatter + right-side colorbar + animation frames)
    assert "perplexity_live" in gui_capture._SCENARIOS
    assert gui_capture._SCENARIOS["perplexity_live"] is gui_capture._scenario_perplexity_live


def test_the_save_fingerprint_masks_each_colors_scratch_path_but_pins_its_color_and_member():
    """After a session load every fluorescence color's path is a randomly named scratch extract, so
    hashing it (even by basename) would make the save golden differ run to run. Two runs that differ
    ONLY in those scratch names must fingerprint identically, and the color + member name stay pinned."""
    def _data(tag):
        return {"manifest": {"schema_version": 4,
                             "fluorescence_channels": [{"cid": "0", "stored_as": "fluorescence_blue.tif",
                                                        "filename": "LaminB1_Blue.tif"}]},
                "fl_members": [
                    {"cid": "0", "path": f"C:/scratch/pid1_{tag}/tmp{tag}a.tif",
                     "stored_as": "fluorescence_blue.tif"},
                    {"cid": "2", "path": f"C:/scratch/pid1_{tag}/tmp{tag}b.tif",
                     "stored_as": "fluorescence_red.tif"}]}
    a = gui_capture._save_session_fingerprint(_data("x7"))
    b = gui_capture._save_session_fingerprint(_data("q2"))
    assert a == b
    assert a["artifacts"]["fl_members"] == [
        {"cid": "0", "stored_as": "fluorescence_blue.tif", "path": "<present>"},
        {"cid": "2", "stored_as": "fluorescence_red.tif", "path": "<present>"}]


def test_cell_spectra_figure_scenario_is_registered():
    # the headless way to verify the Cell Spectra Figure tab is CONSTRUCTED by the running application
    # (the napari_explorer delegator + the AnalysisPanel kwarg are boot-only wiring the fast suite
    # cannot reach), populates from the real session's measured cells, and completes draw -> export
    # including the matplotlib render on a worker thread and the provenance sidecar.
    assert "cell_spectra_figure" in gui_capture._SCENARIOS
    assert gui_capture._SCENARIOS["cell_spectra_figure"] is gui_capture._scenario_cell_spectra_figure


def test_the_cell_spectra_figure_scenario_waits_the_way_this_codebase_waits():
    """QTest.qWait spins on processEvents and holds the GIL, so it STARVES the qt_worker thread it is
    waiting for — measured at 22-27 s against 0.12-0.19 s for the same job. A capture scenario that
    waits for a rendered figure with qWait would look like a slow product, or time out. Pin that this
    one waits on qt_wait.wait_for instead.

    Checked over the AST rather than over the text, because the scenario's own docstring names qWait to
    say what it must not do — a textual check would be reddened by the comment explaining it."""
    import ast
    import inspect
    import textwrap

    def _calls(source):
        out = set()
        for node in ast.walk(ast.parse(textwrap.dedent(source))):
            if isinstance(node, ast.Call):
                fn = node.func
                out.add(fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", ""))
        return out

    called = _calls(inspect.getsource(gui_capture._scenario_cell_spectra_figure))
    assert "wait_for" in called, f"the scenario does not wait on a condition at all: {sorted(called)}"
    assert "qWait" not in called, "qWait starves the worker this scenario waits for"
    # ...and the control for the check itself: the same walk over a function that DOES call qWait has
    # to flag it, or a green run above would mean nothing.
    assert "qWait" in _calls("def f():\n    QTest.qWait(50)\n")
