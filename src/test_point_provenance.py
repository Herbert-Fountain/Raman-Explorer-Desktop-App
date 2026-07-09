"""Tests for point_provenance.build_point_provenance — a planted 2-cell scene.

Cell 1: a round cell (disk) with a concentric nucleus. Cell 2: an elongated cell (ellipse),
no nucleus. Checks the assembled per-point provenance, per-cell morphometrics, traced N, and
the back-compat degradation when positions or labels are absent.
"""
import numpy as np
import pytest

import point_provenance as pp


def _scene():
    H, W = 130, 170
    yy, xx = np.ogrid[:H, :W]
    labels = np.zeros((H, W), dtype=int)
    labels[(xx - 35) ** 2 + (yy - 60) ** 2 <= 28 ** 2] = 1          # round cell
    labels[((xx - 115) / 35.0) ** 2 + ((yy - 60) / 11.0) ** 2 <= 1.0] = 2   # elongated cell
    nucleus = (xx - 35) ** 2 + (yy - 60) ** 2 <= 10 ** 2            # nucleus in cell 1
    fl = {"ch1": np.tile(np.arange(W, dtype=float), (H, 1))}        # value == x
    point_spectra = {1: {0: np.ones(50), 1: np.ones(50)}, 2: {0: np.ones(50)}}
    sample_points = {1: {0: (35, 60), 1: (57, 60)}, 2: {0: (115, 60)}}   # (x, y)
    return labels, np.asarray(nucleus), fl, point_spectra, sample_points


def _pt(prov, cid, sub):
    return next(p for p in prov["points"] if p["cell_id"] == cid and p["sub_idx"] == sub)


def test_full_provenance():
    labels, nuc, fl, ps, sp = _scene()
    prov = pp.build_point_provenance(ps, sp, labels, nuc, fl)

    assert prov["provenance_complete"] is True
    assert prov["n_points"] == {1: 2, 2: 1}
    assert prov["morphometrics"][1]["elongation"] == pytest.approx(1.0, abs=0.25)   # round
    assert prov["morphometrics"][2]["elongation"] > 2.0                             # elongated

    # cell 1, centre point: on the nucleus centre → r_ella ~ 0, region nucleus
    p0 = _pt(prov, 1, 0)
    assert p0["region"] == "nucleus" and p0["dist_to_nucleus_edge"] < 0
    assert p0["r_ella"] == pytest.approx(0.0, abs=0.15)
    # cell 1, edge point at x=57: cytoplasm, high radius, FL sampled at x≈57
    p1 = _pt(prov, 1, 1)
    assert p1["region"] == "cytoplasm" and p1["r_ella"] > 0.6
    assert p1["fl_at_point"]["ch1"] == pytest.approx(57.0, abs=1.5)
    # cell 2, centre: no nucleus → cytoplasm; anchored on the cell centroid → r_ella ~ 0
    p2 = _pt(prov, 2, 0)
    assert p2["region"] == "cytoplasm"
    assert p2["r_ella"] == pytest.approx(0.0, abs=0.2)


def test_backcompat_missing_positions():
    labels, nuc, fl, ps, _ = _scene()
    prov = pp.build_point_provenance(ps, None, labels, nuc, fl)
    assert prov["provenance_complete"] is False
    assert prov["n_points"] == {1: 2, 2: 1}          # N still traced
    assert prov["morphometrics"][2]["elongation"] > 2.0   # morphometrics still computed
    assert all(p["xy"] is None and np.isnan(p["r_ella"]) for p in prov["points"])


def test_backcompat_missing_labels():
    _, _, _, ps, sp = _scene()
    prov = pp.build_point_provenance(ps, sp, None)
    assert prov["provenance_complete"] is False
    assert prov["n_points"] == {1: 2, 2: 1}
    assert all(np.isnan(p["r_ella"]) for p in prov["points"])


def test_empty():
    prov = pp.build_point_provenance({}, {}, None)
    assert prov["points"] == [] and prov["n_points"] == {} and prov["provenance_complete"] is False


def test_provenance_from_cells_recomputes_positions():
    # A round cell described by a circular OUTLINE + a concentric nucleus. The helper
    # recomputes point positions from the outline (the same placement acquisition used).
    H, W, cx, cy, R = 120, 120, 60, 60, 30
    yy, xx = np.ogrid[:H, :W]
    labels = np.zeros((H, W), dtype=int)
    labels[(xx - cx) ** 2 + (yy - cy) ** 2 <= R * R] = 7
    nucleus = (xx - cx) ** 2 + (yy - cy) ** 2 <= 12 ** 2
    th = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    outline = [(cx + R * np.cos(t), cy + R * np.sin(t)) for t in th]
    cell = {"id": 7, "x": float(cx), "y": float(cy), "outline": outline}
    point_spectra = {7: {0: np.ones(20), 1: np.ones(20), 2: np.ones(20)}}

    prov = pp.provenance_from_cells(point_spectra, [cell], labels, np.asarray(nucleus))
    assert prov["n_points"] == {7: 3}
    assert prov["morphometrics"][7]["elongation"] == pytest.approx(1.0, abs=0.3)
    p0 = _pt(prov, 7, 0)                    # centre point = interior-most ≈ nucleus centre
    assert p0["xy"] is not None
    assert p0["region"] == "nucleus" and p0["r_ella"] < 0.35
