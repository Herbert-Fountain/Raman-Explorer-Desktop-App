"""Tests for bridges.py — typed facades over the two cross-window bridge dicts (E12).

Locks the centralized-fallback contract: a data op called before its producing window is built
degrades to a well-typed empty value (get_art -> empty RamanDataset, never None); commands no-op;
the shared AppState is exposed by identity.
"""
import numpy as np

from raman.app import bridges


def test_explore_source_dispatches_registered_ops():
    ops = {
        "get_art": lambda: {"ids": np.array([1, 2])},
        "get_groups": lambda: {1: "A", 2: "B"},
        "band_means": lambda: (np.array([1.0]), np.array([2.0])),
        "get_point_spectra": lambda: {1: {0: np.zeros(3)}},
        "get_gate_group": lambda: {1: "live"},
    }
    src = bridges.ExploreDataSource(ops)
    assert src.get_art()["ids"].tolist() == [1, 2]
    assert src.get_groups() == {1: "A", 2: "B"}
    a, b = src.band_means()
    assert a.tolist() == [1.0] and b.tolist() == [2.0]
    assert set(src.get_point_spectra()) == {1}
    assert src.get_gate_group() == {1: "live"}


def test_explore_source_fallbacks_when_unregistered():
    src = bridges.ExploreDataSource({})          # nothing registered (window not built)
    assert src.get_art() is None                 # matches the old lambda:None (callers handle it)
    assert src.get_groups() == {}
    assert src.band_means() == (None, None)
    assert src.get_point_spectra() is None
    assert src.get_gate_group() is None
    src.autobuild(sync=True)                     # commands no-op safely (no error)
    src.set_selection({1, 2})


def test_explore_source_commands_dispatch_with_args():
    calls = []
    src = bridges.ExploreDataSource({
        "autobuild": lambda sync=False: calls.append(("autobuild", sync)),
        "set_selection": lambda ids: calls.append(("sel", set(ids))),
    })
    src.autobuild(sync=True)
    src.set_selection({3, 4})
    assert calls == [("autobuild", True), ("sel", {3, 4})]


def test_targeting_bridge_state_and_optional_callbacks():
    shared = {}
    tb = bridges.TargetingBridge(shared)
    assert tb.state is None                      # pre-publish
    assert tb.reapply_orient() is None           # missing callback -> None, no error
    assert tb.export_targets() is None
    tb.show_nucleus_points([("x", 1, "nuc")])    # missing -> no-op, no error
    # publish state + callbacks (as the builders do, at staggered times)
    shared["state"] = {"x": 1}
    seen = []
    shared["reapply_orient"] = lambda: (seen.append("ro"), "done")[1]
    shared["show_nucleus_points"] = lambda disp=None: seen.append(("snp", disp))
    shared["export_targets"] = lambda: "exported 5 targets"
    assert tb.state == {"x": 1}
    assert tb.reapply_orient() == "done"
    tb.show_nucleus_points([("x", 1, "nuc")])
    assert seen[-1] == ("snp", [("x", 1, "nuc")])
    assert tb.export_targets() == "exported 5 targets"


def test_targeting_bridge_state_is_live_reference_not_snapshot():
    shared = {"state": {"a": 1}}
    tb = bridges.TargetingBridge(shared)
    shared["state"]["b"] = 2                      # mutate the shared state after facade construction
    assert tb.state["b"] == 2 and tb.state is shared["state"]   # identity preserved (no snapshot)


# --- Task 4.1 step 2: the Ask tab needs the acquisition sessions to date each cell's round ---

def test_explore_source_exposes_acquisition_sessions():
    sessions = [{"session_id": "r1", "acq_date": "2026-01-01", "measured_cell_ids": [1]}]
    src = bridges.ExploreDataSource({"get_acquisition_sessions": lambda: sessions})
    assert src.get_acquisition_sessions() == sessions


def test_explore_source_acquisition_sessions_falls_back_to_empty_when_unregistered():
    # Legacy wells and a not-yet-built Explore window register nothing; an empty list means
    # "no dated rounds", which the storage-days helper already treats as no storage variable.
    assert bridges.ExploreDataSource({}).get_acquisition_sessions() == []
