"""Tests for point_provenance.build_point_provenance — a planted 2-cell scene.

Cell 1: a round cell (disk) with a concentric nucleus. Cell 2: an elongated cell (ellipse),
no nucleus. Checks the assembled per-point provenance, per-cell morphometrics, traced N, and
the back-compat degradation when positions or labels are absent.
"""
import numpy as np
import pytest

from raman.analysis import point_provenance as pp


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


def _disk_outline(cx, cy, R, k=72):
    t = np.linspace(0.0, 2.0 * np.pi, k, endpoint=False)
    return [(float(cx + R * np.cos(a)), float(cy + R * np.sin(a))) for a in t]


def test_provenance_from_cells_prefers_persisted_grid_over_recompute():
    """§7 seam: when a persisted per-point map is supplied (the grid the acquisition
    actually measured), provenance_from_cells must use THOSE positions verbatim and
    NOT re-derive a radial/medial pattern from the point count. This is the test that
    proves Phase-2 kriging is fed the true grid, not garbage."""
    H, W = 130, 130
    yy, xx = np.ogrid[:H, :W]
    labels = np.zeros((H, W), dtype=int)
    labels[(xx - 65) ** 2 + (yy - 65) ** 2 <= 28 ** 2] = 1
    mosaic_cells = [{"id": 1, "x": 65.0, "y": 65.0, "outline": _disk_outline(65, 65, 28)}]
    ps = {1: {0: np.ones(20), 1: np.ones(20), 2: np.ones(20)}}
    # a DENSE-GRID layout — deliberately different from the radial recompute
    grid = {1: {0: (60.0, 60.0), 1: (70.0, 60.0), 2: (60.0, 70.0)}}

    prov = pp.provenance_from_cells(ps, mosaic_cells, labels, sample_points=grid)
    got = {p["sub_idx"]: p["xy"] for p in prov["points"]}
    assert got[0] == (60.0, 60.0) and got[1] == (70.0, 60.0) and got[2] == (60.0, 70.0)

    # without the map, the legacy recompute produces a radial pattern -> different xy,
    # proving the persisted map is genuinely consulted (not coincidentally equal).
    prov_rc = pp.provenance_from_cells(ps, mosaic_cells, labels)
    got_rc = {p["sub_idx"]: p["xy"] for p in prov_rc["points"]}
    assert got_rc[1] != (70.0, 60.0) or got_rc[2] != (60.0, 70.0)


def test_provenance_from_cells_no_map_recomputes_as_before():
    """Absent sample_points (every existing caller, incl. the live pointfl experiment),
    positions come from the outline recompute exactly as before — behaviour unchanged."""
    H, W = 130, 130
    yy, xx = np.ogrid[:H, :W]
    labels = np.zeros((H, W), dtype=int)
    labels[(xx - 65) ** 2 + (yy - 65) ** 2 <= 28 ** 2] = 1
    mosaic_cells = [{"id": 1, "x": 65.0, "y": 65.0, "outline": _disk_outline(65, 65, 28)}]
    ps = {1: {0: np.ones(20), 1: np.ones(20)}}
    prov = pp.provenance_from_cells(ps, mosaic_cells, labels)
    # centre point (p0) is the interior-most point ~ the disk centre
    p0 = _pt(prov, 1, 0)
    assert p0["xy"] is not None
    assert abs(p0["xy"][0] - 65) < 4 and abs(p0["xy"][1] - 65) < 4


def test_provenance_from_cells_empty_map_still_recomputes():
    """Regression (adversarial review): an EMPTY sample_points map ({}) must fall through
    to the outline recompute, not be treated as 'positions provided' (which would give
    every point xy=None). A non-grid merge yields sample_points=={} and must be unaffected."""
    H, W = 130, 130
    yy, xx = np.ogrid[:H, :W]
    labels = np.zeros((H, W), dtype=int)
    labels[(xx - 65) ** 2 + (yy - 65) ** 2 <= 28 ** 2] = 1
    mosaic_cells = [{"id": 1, "x": 65.0, "y": 65.0, "outline": _disk_outline(65, 65, 28)}]
    ps = {1: {0: np.ones(20), 1: np.ones(20)}}
    prov = pp.provenance_from_cells(ps, mosaic_cells, labels, sample_points={})
    p0 = _pt(prov, 1, 0)
    assert p0["xy"] is not None       # recomputed from the outline, NOT skipped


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


# ---- D2b: the provenance_from_cells fallback excepts now LOG (and the id parse is narrowed) -----------
import logging as _logging   # noqa: E402


@pytest.fixture
def raman_logs():
    """`app_logging` sets propagate=False on the `raman` logger, so caplog can't see it — collect directly."""
    records = []

    class _Collect(_logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    lg = _logging.getLogger("raman")
    h = _Collect(level=_logging.DEBUG)
    lg.addHandler(h)
    prev = lg.level
    lg.setLevel(_logging.DEBUG)
    try:
        yield records
    finally:
        lg.removeHandler(h)
        lg.setLevel(prev)


def test_bad_cell_id_is_skipped_and_logged(raman_logs):
    """A cell whose id can't be int()'d hits the NARROWED (AttributeError, TypeError, ValueError) block: it is
    skipped exactly as before, logged at DEBUG, and the good cell still processes (mutation-proves the narrowed
    except catches the real int('not-an-int') ValueError — the call does not propagate)."""
    H, W = 40, 40
    labels = np.zeros((H, W), dtype=int)
    labels[10:20, 10:20] = 3
    good = {"id": 3, "x": 15.0, "y": 15.0, "outline": [(10, 10), (20, 10), (20, 20), (10, 20)]}
    bad = {"id": "not-an-int", "x": 5.0, "y": 5.0, "outline": None}
    prov = pp.provenance_from_cells({3: {0: np.ones(8)}}, [good, bad], labels, None)  # must not raise
    assert 3 in prov["n_points"]                                    # the good cell still processed
    assert any("could not be parsed to int" in m for m in raman_logs)


def test_point_recompute_failure_falls_back_and_warns(raman_logs, monkeypatch):
    """If points_for_outline unexpectedly raises, the cell's xy recompute falls back to [] (unchanged) + a WARN."""
    from raman.imaging import cell_sampling as _cs

    def _boom(*a, **k):
        raise RuntimeError("recompute exploded")
    monkeypatch.setattr(_cs, "points_for_outline", _boom)
    H, W = 40, 40
    labels = np.zeros((H, W), dtype=int)
    labels[10:20, 10:20] = 3
    cell = {"id": 3, "x": 15.0, "y": 15.0, "outline": [(10, 10), (20, 10), (20, 20), (10, 20)]}
    prov = pp.provenance_from_cells({3: {0: np.ones(8), 1: np.ones(8)}}, [cell], labels, None)  # must not raise
    assert 3 in prov["n_points"]
    assert any("point-position recompute failed" in m for m in raman_logs)
