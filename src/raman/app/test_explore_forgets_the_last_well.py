"""Explore forgets the previous well's Raman analysis (Herb, 2026-10-21).

HERB, at the microscope, moving from Targeting Setup to Explore on well C3 (fluorescence per cell, no Raman yet):
"only the cell fluorescence data should have been available. I think the app is pulling Raman data from other
wells here because these cells should not have Raman data yet." Explore showed "Data integrity error — analysis not
built: … batch_id length 67 != n_obs 164; spectra_raw rows 67 != n_obs 164; point_spectra_raw references 18 cell
id(s) not in ids …" and, under it, well A3's counts (67 cells, 134 cell spectra, 10 blanks) and A3's spectrum.

Cause (reproduced on main 1e44d6a): the fluorescence-only build wrote the new well's ids into Explore's long-lived
analysis but never cleared the Raman layers the previous well's band build had added, the integrity check refused
the mix before the screen was cleared, and nothing refreshed the counts. Explore also kept a previous well's whole
analysis when the next well had no cells — and a save of that well bundled those results. Herb's decision: clear
on every well change and refuse to save results that were built for another well.
"""
import numpy as np
import pytest

from raman.app.test_well_swap import _app, _real_ew, _state_A, _SwapTW  # noqa: F401

#: The layers only a band (Raman) build adds; a fluorescence-only analysis must hold none of them.
RAMAN_ONLY = ("spectra_raw", "point_spectra_raw", "point_xy", "batch_id", "wn_raw", "spectra", "point_spectra")


def _fl_only_state():
    """A well with fluorescence read per cell and no Raman: ids 1 (shared with the Raman well), 7 and 9."""
    from raman.imaging import fl_slots
    return {"bf_img": np.zeros((4, 4), dtype=float), "um_per_px": 1.0, "band_results": None,
            "subtract_background": False,
            "mosaic_cells": [{"id": i, "x": float(i % 4), "y": 1.0, "area_px": 10.0 * i, "fl": {"0": 100.0 * i}}
                             for i in (1, 7, 9)],
            "fl": {"channels": {"0": dict(fl_slots.new_channel("0"), name="Hoechst")}, "gates": {},
                   "gate_channel": "0", "readout_flatfield": {}}}


def _image_only_state():
    """A well with only its bright field: nothing to build."""
    return {"bf_img": np.zeros((4, 4), dtype=float), "um_per_px": 1.0, "band_results": None,
            "subtract_background": False, "mosaic_cells": []}


def _raman_well(shared):
    """Explore built on a well with Raman results, a cell's spectrum and the blanks on screen."""
    ew = _real_ew(shared)
    # The fluorescence build places its automatic threshold through the bridge, which flags unsaved changes
    # (as for any fluorescence-only well); the swap rig's stand-in bridge has no such hook.
    ew._targeting_bridge.mark_dirty = lambda *a, **k: None
    ew._build_from_band_results(sync=True)
    assert ew._art.get("batch_id") is not None and ew._art.get("spectra") is not None, "control: a Raman build"
    ew._spec_curve.setData(np.arange(5.0), np.arange(5.0))          # a clicked cell's spectrum
    ew._blank_spectra = np.ones((2, 64))
    assert ew._lbl_counts.text().startswith("Cells imaged: 2"), ew._lbl_counts.text()
    return ew


def _assert_nothing_of_the_raman_well(ew):
    for k in RAMAN_ONLY:
        assert ew._art.get(k) is None, f"Explore kept the previous well's {k}"
    assert ew._lbl_counts.text() == "", f"the previous well's counts are still shown: {ew._lbl_counts.text()!r}"
    xs, _ys = ew._spec_curve.getData()
    assert xs is None or len(xs) == 0, "the previous well's spectrum is still shown"
    assert ew._blank_spectra is None


def test_a_fluorescence_only_well_opened_after_a_raman_well_builds_its_own_dot_plot(_app):
    """File ▸ Open or a session load: the state is replaced and Explore is entered."""
    shared = dict(_state_A())
    ew = _raman_well(shared)
    shared.clear()
    shared.update(_fl_only_state())
    ew._maybe_autobuild()
    assert "Data integrity error" not in ew._lbl_status.text(), ew._lbl_status.text()
    assert sorted(int(i) for i in ew._art["ids"]) == [1, 7, 9]
    ok, problems = ew._art.validate()
    assert ok, problems
    _assert_nothing_of_the_raman_well(ew)


def test_a_fluorescence_only_well_swapped_to_after_a_raman_well_builds_its_own_dot_plot(_app):
    """The experiment's well swap (Herb's route: A3 → C3)."""
    from raman.app.well_swap import WellSwapDriver
    from raman.session.experiment import WellHandle, new_experiment, swap_active
    shared = dict(_state_A())
    ew = _raman_well(shared)
    e = new_experiment("leak", experiment_id="exp-leak")
    e.add_well(WellHandle("A3", bundle_path="/a3.zip"))
    e.set_active("A3")
    e.add_well(WellHandle("C3", bundle_path="/c3.zip"))
    tw = _SwapTW(ew, shared, {"/a3.zip": _state_A(), "/c3.zip": _fl_only_state()})
    d = WellSwapDriver(tw, ew, confirm=lambda *a, **k: True, choose=lambda *a, **k: "discard")
    assert swap_active(e, "C3", d) is not None and e.active_well_id == "C3"
    assert "Data integrity error" not in ew._lbl_status.text(), ew._lbl_status.text()
    assert sorted(int(i) for i in ew._art["ids"]) == [1, 7, 9]
    _assert_nothing_of_the_raman_well(ew)


def test_an_image_only_well_after_a_raman_well_keeps_nothing_of_it(_app):
    """A well with no cells: nothing to build, so nothing of the previous well may remain — its save would
    otherwise bundle the previous well's results.csv."""
    from raman.analysis import results_snapshot as rs
    shared = dict(_state_A())
    ew = _raman_well(shared)
    shared.clear()
    shared.update(_image_only_state())
    ew._maybe_autobuild()
    assert ew._art.get("ids") is None, "Explore kept the previous well's cells for a well that has none"
    _assert_nothing_of_the_raman_well(ew)
    assert rs.compute_snapshot(ew._art, None, ew._groups) is None


def test_a_refused_build_clears_the_previous_wells_display(_app, monkeypatch):
    """Whatever refuses a build, the screen must not keep showing the previous well's analysis."""
    from raman.session import raman_dataset as rds
    shared = dict(_state_A())
    ew = _raman_well(shared)
    shared.clear()
    shared.update(_fl_only_state())

    def _refuse(*_a, **_k):
        raise rds.DataModelError("a refusal for the test")
    monkeypatch.setattr(type(ew._art), "validate_or_raise", _refuse, raising=False)
    ew._build_cells()
    assert ew._lbl_status.text().startswith("Data integrity error"), ew._lbl_status.text()
    _assert_nothing_of_the_raman_well(ew)


def test_the_analysis_says_whether_it_was_built_for_the_well_on_screen(_app):
    shared = dict(_state_A())
    ew = _raman_well(shared)
    assert ew.art_is_current() is True
    shared.clear()
    shared.update(_fl_only_state())                    # the well changed, Explore not rebuilt yet
    assert ew.art_is_current() is False
    ew._maybe_autobuild()
    assert ew.art_is_current() is True


def test_a_results_snapshot_is_refused_for_an_analysis_built_for_another_well():
    from raman.analysis import results_snapshot as rs
    from raman.app.bridges import ExploreDataSource
    art = {"ids": np.array([1, 2]), "spectra": np.ones((2, 8))}
    assert rs.compute_snapshot(art, None, {}) is not None                       # control
    assert rs.compute_snapshot(art, None, {}, current=False) is None
    assert ExploreDataSource({"art_is_current": lambda: False}).art_is_current() is False
    assert ExploreDataSource({}).art_is_current() is True          # a source without the op: as before


def test_the_save_asks_whether_the_analysis_is_current():
    """The session save's results snapshot (napari_explorer._compute_results_snapshot) must pass the check."""
    import ast
    import inspect
    from raman.app import napari_explorer
    src = inspect.getsource(napari_explorer)
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_compute_results_snapshot")
    body = ast.get_source_segment(src, fn)
    assert "current=_explore_source.art_is_current()" in body, body
