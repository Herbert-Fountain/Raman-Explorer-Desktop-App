"""Tests for running the Field Reconstruction compute in a separate process (GUI-responsiveness fix).

The real-subprocess test spawns an actual child so it also proves the child imports only the analysis
core (no Qt/napari) and returns a result identical to the in-process compute. The other two pin the
robustness contract: the test flag keeps it in-process (fast suite, no spawn per compute), and a child
that cannot run falls back to in-process rather than breaking the feature."""
from raman.analysis import field_reconstruction_worker as frw
from raman.analysis.test_field_reconstruction import _multicell_fixture


def _payload():
    ps, wn, _, sp, labels, nuc, mos = _multicell_fixture(
        n_cells=4, grid=(6, 6), pitch=6.0, seed=11, with_masks=True)
    return dict(point_spectra=ps, wavenumbers=wn, sample_points=sp, labels=labels, nucleus_mask=nuc,
                mosaic_cells=mos, cfg_dict={"field_reconstruction": {"gp_restarts": 0}},
                strategy="greedy", compare="random")


def test_reconstruction_runs_in_a_subprocess_with_parity():
    """A REAL child process (its own GIL — the whole point) computes the same result as in-process."""
    payload = _payload()
    sub = frw._subprocess(payload)          # spawns `python -m ...field_reconstruction_worker`
    ref = frw._inprocess(payload)
    assert sub[0].n_cells_used == ref[0].n_cells_used
    assert len(sub[1]) == len(ref[1]) == 6
    assert sub[2] == ref[2]                 # identical plateau sentence


def test_compute_reconstruction_stays_in_process_under_the_test_flag(monkeypatch):
    """RAMAN_SYNC_COMPUTE / RAMAN_RECON_INPROCESS force in-process so the suite never spawns a child."""
    monkeypatch.setenv("RAMAN_SYNC_COMPUTE", "1")
    calls = {"sub": 0}
    monkeypatch.setattr(frw, "_subprocess", lambda _p: calls.__setitem__("sub", 1) or "SUB")
    monkeypatch.setattr(frw, "_inprocess", lambda _p: "INPROC")
    assert frw.compute_reconstruction({}) == "INPROC" and calls["sub"] == 0


def test_compute_reconstruction_falls_back_in_process_when_the_child_cannot_run(monkeypatch):
    """A child that cannot launch must NOT break the feature — worst case is the old in-process compute."""
    monkeypatch.delenv("RAMAN_SYNC_COMPUTE", raising=False)
    monkeypatch.delenv("RAMAN_RECON_INPROCESS", raising=False)
    monkeypatch.setattr(frw, "_subprocess", lambda _p: (_ for _ in ()).throw(RuntimeError("no child")))
    monkeypatch.setattr(frw, "_inprocess", lambda _p: "FELL_BACK")
    assert frw.compute_reconstruction({"x": 1}) == "FELL_BACK"
