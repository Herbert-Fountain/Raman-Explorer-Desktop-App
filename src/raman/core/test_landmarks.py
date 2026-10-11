import os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.core import landmarks as lm
from raman.imaging.landmark_fit import fit_pixel_to_stage


def test_default_corner_landmarks():
    d = lm.default_corner_landmarks()
    assert [x["label"] for x in d] == lm.CORNER_LABELS
    assert all(x["pixel"] is None and x["stage"] is None for x in d)


def test_complete_and_arrays():
    lms = [
        {"label": "a", "pixel": [10, 20], "stage": [1.0, 2.0]},
        {"label": "b", "pixel": [30, 40], "stage": None},        # incomplete
        {"label": "c", "pixel": None, "stage": [5.0, 6.0]},      # incomplete
        {"label": "d", "pixel": [50, 60], "stage": [7.0, 8.0]},
    ]
    assert lm.n_complete(lms) == 2
    pix, stg = lm.landmark_arrays(lms)
    assert pix.shape == (2, 2) and stg.shape == (2, 2)
    assert np.allclose(pix, [[10, 20], [50, 60]])
    assert np.allclose(stg, [[1, 2], [7, 8]])


def test_landmark_arrays_empty():
    pix, stg = lm.landmark_arrays([])
    assert pix.shape == (0, 2) and stg.shape == (0, 2)


def test_corners_to_landmarks_roundtrips_and_handles_missing():
    corners = [[0, 0], None, [100, 0], [100, 100]]        # TL corner missing
    stage = [[-500.0, -1500.0], None, [1200.0, 280.0], [1200.0, -1500.0]]
    out = lm.corners_to_landmarks(corners, stage)
    assert [x["label"] for x in out] == lm.CORNER_LABELS
    assert out[1]["pixel"] is None and out[1]["stage"] is None      # stays unset
    assert lm.n_complete(out) == 3                                  # 3 usable
    assert out[0]["pixel"] == [0.0, 0.0] and out[0]["stage"] == [-500.0, -1500.0]


def test_corners_to_landmarks_handles_legacy_none_pair():
    """Regression: the OLD session format stores a blank corner coordinate as
    ``[None, None]`` (both spin boxes written, empty -> None), NOT a bare None.
    corners_to_landmarks must treat that as unset, not crash on float(None).
    This is the missing-top-right-corner case that aborted session restore."""
    corners = [[10.0, 20.0], [5.0, 800.0], None, [1000.0, 15.0]]   # TR pixel unset
    stage = [[-500.0, -1500.0], [-500.0, 280.0],
             [None, None],                                          # TR stage blank
             [1200.0, -1500.0]]
    out = lm.corners_to_landmarks(corners, stage)                  # must NOT raise
    assert lm.n_complete(out) == 3                                 # 3 usable, TR unset
    assert out[2]["pixel"] is None and out[2]["stage"] is None
    # A half-filled pair ([None, y] or [x, None]) is also treated as unset.
    out2 = lm.corners_to_landmarks([[0, 0]], [[None, 5.0]])
    assert out2[0]["stage"] is None


def test_sanitize_landmarks_drops_junk():
    raw = [
        {"label": "ok", "pixel": [1, 2], "stage": [3, 4]},
        "not a dict",
        {"label": "", "pixel": "bad", "stage": None},
    ]
    out = lm.sanitize_landmarks(raw)
    assert len(out) == 2
    assert out[0] == {"label": "ok", "pixel": [1.0, 2.0], "stage": [3.0, 4.0], "z": None}
    assert out[1]["pixel"] is None and out[1]["label"] == "P2"


# ---- integration with the actual fit: more well-spread points help -----------

def _synthetic(scale=0.5, theta=0.1, tx=100.0, ty=-50.0, pts=None):
    """Map pixel pts through a known similarity to stage µm (no flip)."""
    if pts is None:
        pts = [[0, 0], [1000, 0], [1000, 800], [0, 800], [500, 400], [250, 650]]
    pts = np.array(pts, float)
    c, s = np.cos(theta), np.sin(theta)
    R = np.array([[c, -s], [s, c]])
    stage = (scale * pts @ R.T) + [tx, ty]
    return pts, stage


def test_fit_over_landmarks_recovers_transform():
    pix, stg = _synthetic()
    lms = [{"label": f"L{i}", "pixel": list(p), "stage": list(s)}
           for i, (p, s) in enumerate(zip(pix, stg))]
    P, S = lm.landmark_arrays(lms)
    cal = fit_pixel_to_stage(P, S, min_landmarks=3, source_size=(800, 1000))
    assert cal.n_landmarks == 6
    assert cal.rms_residual_um < 1e-6                     # exact similarity → ~0


def test_convex_hull_square_and_interior_point():
    # A square plus an interior point → hull is the 4 outer corners only.
    pts = [[0, 0], [10, 0], [10, 10], [0, 10], [5, 5]]
    hull = lm.convex_hull_polygon(pts)
    assert hull is not None and hull.shape == (4, 2)
    hs = {tuple(v) for v in hull}
    assert hs == {(0, 0), (10, 0), (10, 10), (0, 10)}     # interior pt excluded


def test_convex_hull_degenerate_returns_none():
    assert lm.convex_hull_polygon([[0, 0], [1, 1]]) is None        # < 3 points
    assert lm.convex_hull_polygon([[0, 0], [1, 1], [2, 2]]) is None  # collinear


def test_landmark_hull_from_complete_only():
    lms = [
        {"label": "a", "pixel": [0, 0], "stage": [0, 0]},
        {"label": "b", "pixel": [10, 0], "stage": [1, 0]},
        {"label": "c", "pixel": [10, 10], "stage": [1, 1]},
        {"label": "d", "pixel": [0, 10], "stage": None},      # incomplete → ignored
    ]
    h = lm.landmark_hull(lms)
    assert h is not None and h.shape[0] == 3                  # 3 complete → triangle
    lms[3]["stage"] = [0, 1]                                  # now 4 complete
    h = lm.landmark_hull(lms)
    assert h is not None and h.shape[0] == 4


def test_more_points_stay_stable_under_noise():
    rng = np.random.default_rng(0)
    pix, stg = _synthetic()
    noisy = stg + rng.normal(0, 2.0, stg.shape)           # 2 µm read/click noise
    def rms(k):
        P, S = pix[:k], noisy[:k]
        return fit_pixel_to_stage(P, S, min_landmarks=3,
                                  source_size=(800, 1000)).rms_residual_um
    # With noise, more well-spread points don't blow up the fit (residual stays
    # bounded / doesn't degrade as points are added).
    assert rms(6) < 5.0 and rms(3) < 5.0


# ---- Z (focus height) field ---------------------------------------------------

def test_default_corner_landmarks_include_z_none():
    lms = lm.default_corner_landmarks()
    assert all("z" in x and x["z"] is None for x in lms)


def test_sanitize_landmarks_coerces_and_preserves_z():
    raw = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": "5.5"},
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": None},
        {"label": "C", "pixel": [5, 6], "stage": [50, 60], "z": "oops"},
        {"label": "D", "pixel": [7, 8], "stage": [70, 80]},  # no z key
    ]
    out = lm.sanitize_landmarks(raw)
    assert out[0]["z"] == 5.5
    assert out[1]["z"] is None
    assert out[2]["z"] is None      # unparseable -> None, never crash
    assert out[3]["z"] is None      # missing -> None


def test_z_complete_landmarks_requires_pixel_stage_and_z():
    lms = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},   # complete
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": None},  # no z
        {"label": "C", "pixel": None, "stage": [50, 60], "z": 7.0},     # no pixel
    ]
    zc = lm.z_complete_landmarks(lms)
    assert [x["label"] for x in zc] == ["A"]


def test_landmark_xyz_arrays_shapes_and_order():
    import numpy as np
    lms = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": 6.0},
    ]
    xy, z = lm.landmark_xyz_arrays(lms)
    assert xy.shape == (2, 2) and z.shape == (2,)
    np.testing.assert_allclose(xy, [[10, 20], [30, 40]])
    np.testing.assert_allclose(z, [5.0, 6.0])


def test_landmarks_pixels_only_keeps_pixel_clears_stage_and_z():
    lms = [{"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},
           {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": 6.0}]
    out = lm.landmarks_pixels_only(lms)
    assert [o["pixel"] for o in out] == [[1, 2], [3, 4]]      # frozen BF pixels kept
    assert all(o["stage"] is None and o["z"] is None for o in out)   # prior-mount stage + Z cleared
    assert lms[0]["stage"] == [10, 20]                        # input NOT mutated


def test_landmarks_shifted_moves_only_the_pixel_into_the_crops_frame():
    """The landmark sibling of capture_split._translated_cell: a crop moves the PIXEL frame and
    nothing else. Stage µm is a physical stage position, z is a focus height — a crop moves neither."""
    lms = [{"label": "A", "pixel": [15.0, 27.0], "stage": [111.0, 222.0], "z": 3.0},
           {"label": "B", "pixel": None, "stage": [333.0, 444.0], "z": None}]
    out = lm.landmarks_shifted(lms, 10, 20)
    assert [o["pixel"] for o in out] == [[5.0, 7.0], None]
    assert [o["stage"] for o in out] == [[111.0, 222.0], [333.0, 444.0]]
    assert [o["z"] for o in out] == [3.0, None] and [o["label"] for o in out] == ["A", "B"]
    assert lms[0]["pixel"] == [15.0, 27.0], "input not mutated"


def test_landmarks_shifted_keeps_a_pixel_that_falls_outside_the_crop():
    """One slide's landmarks are shifted into EVERY well's frame, so a landmark clicked in a
    neighbouring well lands outside this crop — negative, or past its far edge. It is still a
    correctly placed constraint on the same global fit, and dropping it would leave a well with too
    few landmarks to fit at all (Herb's layout puts all 8 in the four CORNER wells)."""
    out = lm.landmarks_shifted([{"label": "far", "pixel": [10.0, 10.0], "stage": [1.0, 2.0]}], 500, 0)
    assert out[0]["pixel"] == [-490.0, 10.0]
    assert lm.n_complete(out) == 1, "an out-of-crop landmark still counts toward the fit"


def test_landmarks_shifted_does_not_share_the_stage_list_with_the_caller():
    """The docstring promises COPIES, and one slide's landmark list is shifted into EVERY well, so an
    aliased nested ``stage`` list would let one well's in-place edit move the slide's own fiducial and
    every other well's copy of it — a silent recalibration of the whole slide. Distinct shifts, so the
    control (the input) and the case (the other well) are separable."""
    lms = [{"label": "A", "pixel": [15.0, 27.0], "stage": [111.0, 222.0], "z": 3.0}]
    a2 = lm.landmarks_shifted(lms, 10, 20)
    a4 = lm.landmarks_shifted(lms, 500, 0)
    a2[0]["stage"][0] = -1.0
    assert lms[0]["stage"] == [111.0, 222.0], "the caller's slide landmark must not move"
    assert a4[0]["stage"] == [111.0, 222.0], "nor another well's copy of it"


def test_landmark_pixel_z_arrays_returns_pixel_not_stage():
    import numpy as np
    lms = [
        {"label": "A", "pixel": [1, 2], "stage": [10, 20], "z": 5.0},
        {"label": "B", "pixel": [3, 4], "stage": [30, 40], "z": 6.0},
    ]
    px, z = lm.landmark_pixel_z_arrays(lms)
    assert px.shape == (2, 2) and z.shape == (2,)
    np.testing.assert_allclose(px, [[1, 2], [3, 4]])          # PIXEL frame (for the BF-anchored HeightMap)
    np.testing.assert_allclose(z, [5.0, 6.0])


# ---- cells_inside_hull: the export "no targets beyond the fiducials" filter (E1b) ----

def _cell(cid, x, y):
    return {"id": cid, "x": float(x), "y": float(y)}


def test_cells_inside_hull_filters_by_centroid():
    hull = [[0, 0], [10, 0], [10, 10], [0, 10]]
    cells = [_cell(1, 5, 5), _cell(2, 15, 5), _cell(3, 2, 8), _cell(4, 20, 20)]
    kept, n_out = lm.cells_inside_hull(cells, hull, fac=1.0)
    assert [c["id"] for c in kept] == [1, 3]       # inside: (5,5), (2,8)
    assert n_out == 2                              # (15,5), (20,20) outside


def test_cells_inside_hull_respects_fac():
    hull = [[0, 0], [10, 0], [10, 10], [0, 10]]
    cells = [_cell(1, 10, 10)]                      # /fac=2 -> (5,5), inside
    kept, n_out = lm.cells_inside_hull(cells, hull, fac=2.0)
    assert [c["id"] for c in kept] == [1] and n_out == 0


def test_cells_inside_hull_none_hull_and_empty():
    cells = [_cell(1, 5, 5), _cell(2, 99, 99)]
    kept, n_out = lm.cells_inside_hull(cells, None, fac=1.0)
    assert kept == cells and n_out == 0            # no hull -> all kept, none dropped
    assert lm.cells_inside_hull([], [[0, 0], [1, 0], [1, 1]], fac=1.0) == ([], 0)


def test_cells_inside_hull_matches_closure_formula():
    # behaviour-lock vs the inlined napari closures: contains_points on [x/fac, y/fac]
    from matplotlib.path import Path as _Path
    hull = [[0, 0], [20, 0], [20, 20], [0, 20]]
    fac = 4.0
    cells = [_cell(i, x, y) for i, (x, y) in enumerate([(4, 4), (80, 4), (40, 40), (10, 70)])]
    hp = _Path([(float(v[0]), float(v[1])) for v in hull])
    ins = hp.contains_points(np.array([[c["x"] / fac, c["y"] / fac] for c in cells], dtype=float))
    kept, n_out = lm.cells_inside_hull(cells, hull, fac=fac)
    assert [c["id"] for c in kept] == [c["id"] for c, ok in zip(cells, ins) if ok]
    assert n_out == int((~ins).sum())


# ---- the targeting-accuracy region that replaced the hull clip (2026-10-02) ------------------------------

def test_the_accuracy_region_grows_with_distance_and_its_disc_matches_its_own_limit():
    import numpy as np
    from raman.core.landmarks import AccuracyRegion
    reg = AccuracyRegion([[0, 0], [100, 0], [0, 100], [100, 100]], 0.0, limit_um=10.0)
    near, far = reg.expected_error_um([[50, 50], [2000, 50]])
    assert near < far and near >= 2.4477 * 2.0, "never below the instrument's own per-point error"
    r = reg.radius_px()
    assert r > 0
    on_edge = reg.expected_error_um([[50 + r, 50]])[0]
    assert abs(on_edge - 10.0) < 1e-6, "the drawn disc is exactly where the expected error reaches the limit"
    cells = [{"x": 50.0, "y": 50.0}, {"x": 50.0 + 2 * r, "y": 50.0}]
    kept, held = reg.filter_cells(cells)
    assert [c["x"] for c in kept] == [50.0] and held == 1
    reg.include_all = True                      # the operator's override keeps every cell
    assert reg.filter_cells(cells) == (cells, 0)
