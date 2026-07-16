"""Tests for storage_qc.py — within-sample storage-time QC readout (Qt-free)."""
import numpy as np
import pytest

from raman.analysis import storage_qc as sq


def test_normalise_by_round_background_cancels_shared_drift_keeps_cell_change():
    base = np.array([10., 11., 12., 13.])
    bg1 = np.array([1., 1., 1., 1.])
    d = np.array([5., 5., 5., 5.])                             # a per-visit drift SHARED by bg + cells
    bg2 = bg1 + d
    spectra = np.stack([base + bg1, base + bg2])              # cell r1, cell r2 (shared drift)
    round_id = np.array(["r1", "r2"], dtype=object)
    backgrounds = {"r1": bg1, "r2": bg2}
    net = sq.normalise_by_round_background(spectra, round_id, backgrounds)
    np.testing.assert_allclose(net[0], base)                  # r1: cell − its own bg = base
    np.testing.assert_allclose(net[1], base)                  # r2: shared drift cancels → same base

    # a CELL-ONLY change (not in the background) survives the per-round subtraction
    cell_change = np.array([0., 0., 2., 0.])
    spectra2 = np.stack([base + bg1, base + cell_change + bg2])
    net2 = sq.normalise_by_round_background(spectra2, round_id, backgrounds)
    np.testing.assert_allclose(net2[1], base + cell_change)


def test_normalise_by_round_background_refuses_a_missing_round_background():
    # A round with no background of its OWN must NOT silently fall back to a pooled/other background.
    with pytest.raises(ValueError, match="background|pool"):
        sq.normalise_by_round_background(np.zeros((1, 3)), np.array(["rX"], dtype=object),
                                         {"r1": np.zeros(3)})
    with pytest.raises(ValueError, match="background|pool"):
        sq.normalise_by_round_background(np.zeros((1, 3)), np.array(["r1"], dtype=object), {})


def test_background_vs_cell_drift_flags_when_background_tracks_cells():
    # Background drift == cell drift → ratio ≈ 1 (apparent storage change may be instrument drift).
    r_bg = {"r1": np.array([0., 0., 0.]), "r2": np.array([3., 3., 3.])}
    cell_same = {"r1": np.array([0., 0., 0.]), "r2": np.array([3., 3., 3.])}   # cells drift == bg drift
    d = sq.background_vs_cell_drift(r_bg, cell_same)
    assert d["ratio"] == pytest.approx(1.0)
    cell_bigger = {"r1": np.array([0., 0., 0.]), "r2": np.array([30., 30., 30.])}  # cells drift 10×
    d2 = sq.background_vs_cell_drift(r_bg, cell_bigger)
    assert d2["ratio"] == pytest.approx(0.1)                  # background drift is small vs cells → OK
    assert d2["background_drift"] < d2["cell_drift"]
