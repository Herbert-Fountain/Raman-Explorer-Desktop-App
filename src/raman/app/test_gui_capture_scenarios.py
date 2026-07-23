"""Fast bit-rot guard for the gui_capture scenario registry.

The full scenarios only run inside a native-platform, real-session capture (too heavy for the fast
suite), but this pins that every scenario name stays REGISTERED and callable — so a rename/removal is
caught cheaply. In particular `perplexity_live` is the headless way to review the LIVE t-SNE
perplexity animation (colored scatter + the side colorbar) on real data; losing it would silently
send verification back to manual in-app checks.
"""
from raman.app import gui_capture


def test_all_scenarios_are_callable():
    assert gui_capture._SCENARIOS, "the scenario registry must not be empty"
    for name, fn in gui_capture._SCENARIOS.items():
        assert callable(fn), f"scenario {name!r} is not callable"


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
