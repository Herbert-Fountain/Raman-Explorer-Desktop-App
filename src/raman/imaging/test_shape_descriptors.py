"""Tests for shape_descriptors — the per-cell outline shape feature vector.

The load-bearing tests here are the INVARIANCE set and the two BUILD GATES (repeatability drift and
perturbation ICC). Everything downstream — clustering, naming, promotion to a grouping variable —
assumes the descriptor measures the cell and not the microscope, the mosaic orientation, or the
segmenter's arbitrary choice of where to start tracing.

Two disciplines are applied throughout:

* Invariance is probed on a GENUINELY ASYMMETRIC polygon. A circle or a symmetric blob passes
  rotation and reflection tests trivially, certifying nothing.
* Every positive claim is paired with a CONTROL that must fail. `test_invariants_differ_for_*`
  exists because an `efd_invariants` that returned a constant vector would pass every invariance
  assertion in this file.
"""
import numpy as np
import pytest

from raman.imaging import shape_descriptors as sd
from raman.imaging.cell_edit import polygon_area, signed_polygon_area

ORDER = 8
NRS = 256


# ---------------------------------------------------------------- fixtures
def asym_blob(n=400, seed=1, scale=30.0, cx=0.0, cy=0.0):
    """A closed curve with NO mirror or rotational symmetry, so invariance tests are real.

    The seed genuinely varies the shape — an earlier prototype created an RNG and never used it, so
    every seed produced an identical curve and the 'different shapes differ' control passed with a
    difference of exactly 0."""
    rng = np.random.default_rng(seed)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = np.ones_like(t)
    for k in range(2, 8):
        r += rng.uniform(0.05, 0.30) * np.cos(k * t + rng.uniform(0, 2 * np.pi))
    r = np.clip(r, 0.25, None)
    p = np.column_stack([cx + scale * r * np.cos(t), cy + scale * r * np.sin(t)])
    return np.vstack([p, p[0]])


def ellipse(a, b, n=400, cx=0.0, cy=0.0):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    p = np.column_stack([cx + a * np.cos(t), cy + b * np.sin(t)])
    return np.vstack([p, p[0]])


def xform(ring, *, tx=0.0, ty=0.0, scale=1.0, deg=0.0, mirror=False, roll=0):
    p = np.asarray(ring, float)[:-1].copy()
    if mirror:
        p[:, 0] = -p[:, 0]
        p = p[::-1]
    if roll:
        p = np.roll(p, roll, axis=0)
    th = np.deg2rad(deg)
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    p = (p * scale) @ R.T
    p[:, 0] += tx
    p[:, 1] += ty
    return np.vstack([p, p[0]])


def _inv(ring, order=ORDER, n=NRS):
    pts = sd.resample_arclength(ring, n)
    return sd.efd_invariants(sd.efd(pts, order))


# ---------------------------------------------------------------- 1-2. invariance
@pytest.mark.parametrize("name,kw", [
    ("translation",   dict(tx=137.0, ty=-45.0)),
    ("scale_x3",      dict(scale=3.0)),
    ("rotation_37",   dict(deg=37.0)),
    ("rotation_211",  dict(deg=211.0)),
    ("rot_scale_tr",  dict(tx=10, ty=20, scale=0.4, deg=211.0)),
    ("start_vertex",  dict(roll=137)),
    ("reflection",    dict(mirror=True)),
    ("refl_rot",      dict(mirror=True, deg=63.0, scale=2.2)),
    ("refl_rot_roll", dict(mirror=True, deg=63.0, roll=91)),
])
def test_efd_invariants_are_invariant(name, kw):
    """Translation, scale, rotation, START VERTEX and reflection must not move the descriptor.

    Reflection is included deliberately: it is a sign convention that costs zero descriptor
    dimensions, no biological chirality is under test, and without it a mosaic axis flip would
    re-cluster the whole well and a shape plus its mirror could appear as two classes.

    The tolerance is 5e-3, not machine epsilon, because the arc-length RESAMPLE interpolates: the
    invariance is exact in the continuum (see test_invariance_is_exact_without_resampling) and the
    residual falls as O(N^-2) with n_resample."""
    base = asym_blob()
    ref = _inv(base)
    got = _inv(xform(base, **kw))
    assert np.max(np.abs(got - ref)) < 5e-3, f"{name}: max|dv| = {np.max(np.abs(got - ref)):.2e}"


def test_invariance_is_exact_without_resampling():
    """With the SAME sample points merely relabelled/reflected — no interpolation anywhere — the
    invariance is exact to machine precision. This separates 'the maths is right' from 'the discrete
    resample introduces a small residual', which is what sets the tolerance above."""
    ring = sd.resample_arclength(asym_blob(), 512)
    ref = sd.efd_invariants(sd.efd(ring, ORDER))
    rolled = sd.efd_invariants(sd.efd(np.roll(ring, 137, axis=0), ORDER))
    mir = ring.copy(); mir[:, 0] = -mir[:, 0]; mir = mir[::-1]
    mirrored = sd.efd_invariants(sd.efd(mir, ORDER))
    assert np.max(np.abs(rolled - ref)) < 1e-9
    assert np.max(np.abs(mirrored - ref)) < 1e-9


def test_start_vertex_residual_converges_with_n_resample():
    """Justifies n_resample=256 rather than the originally-proposed 128.

    The contour's start vertex is chosen by `find_contours` and carries NO shape information, so any
    residual dependence on it is pure noise in the feature space. It falls as roughly O(N^-2); at 128
    it is ~4e-3, which is a meaningful fraction of real between-class spread."""
    base = asym_blob(n=2000)
    err = {}
    for n in (64, 256, 1024):
        ref = _inv(base, n=n)
        err[n] = float(np.max(np.abs(_inv(xform(base, roll=137), n=n) - ref)))
    assert err[256] < err[64] / 5, err
    assert err[1024] < err[256] / 5, err
    assert err[256] < 2e-3, err


@pytest.mark.parametrize("seed", [2, 3, 9])
def test_invariants_differ_for_genuinely_different_shapes(seed):
    """CONTROL. Without this, an efd_invariants that returned a constant would pass every
    invariance test above."""
    ref = _inv(asym_blob(seed=1))
    other = _inv(asym_blob(seed=seed))
    assert np.max(np.abs(other - ref)) > 1e-2


def test_relative_phase_is_retained_not_just_the_power_spectrum():
    """The two phase columns per harmonic must earn their keep.

    A rotation by alpha maps harmonic phases (p2, p3) -> (p2 + 2a, p3 + 3a), so (0, 0) -> (0, pi/2)
    has no solution: these two shapes are genuinely different, not one rotated. The (0, pi) pair IS
    reachable (alpha = pi) and is asserted to be correctly identified as the SAME shape — an earlier
    version of this test used that pair and misread the correct answer as a failure."""
    t = np.linspace(0, 2 * np.pi, 2000, endpoint=False)

    def shp(p3):
        r = 1 + 0.3 * np.cos(2 * t) + 0.2 * np.cos(3 * t + p3)
        p = np.column_stack([30 * r * np.cos(t), 30 * r * np.sin(t)])
        return np.vstack([p, p[0]])

    v0, vq, vpi = _inv(shp(0.0)), _inv(shp(np.pi / 2)), _inv(shp(np.pi))
    assert np.max(np.abs(v0 - vq)) > 1e-2, "phase difference not captured"
    assert np.max(np.abs(v0 - vpi)) < 5e-3, "a pure rotation was treated as a different shape"


# ---------------------------------------------------------------- 3. D1 retained and informative
def test_d1_is_invariant_but_discriminates_circle_from_ellipse():
    """The draft proposed dropping harmonic 1 as 'constant'. Under KG normalization A1=1 and
    B1=C1=0, but D1 is the first ellipse's ASPECT RATIO — one of the most informative single shape
    numbers there is. A test that only checked A1/B1/C1 would have passed while silently certifying
    its loss, so this asserts BOTH halves: invariant to nuisance, yet different between shapes."""
    e = ellipse(40, 10)
    ref_d1 = _inv(e)[0]
    for kw in (dict(deg=37.0), dict(scale=2.5), dict(tx=100, ty=-30), dict(mirror=True)):
        assert abs(_inv(xform(e, **kw))[0] - ref_d1) < 5e-3, kw
    assert abs(_inv(ellipse(20, 20))[0] - ref_d1) > 0.3


def test_d1_decreases_monotonically_with_aspect_ratio():
    """D1_norm is minor/major, so it DECREASES as the cell gets more elongated (1 = circle)."""
    d1 = [_inv(ellipse(a, 10))[0] for a in (10, 20, 40, 80)]
    assert all(x > y for x, y in zip(d1[:-1], d1[1:])), d1


def test_near_circle_phase_pathology_is_avoided():
    """The reason KG phase alignment was dropped, measured rather than asserted.

    psi is undefined as the first ellipse approaches a circle — i.e. for every round Huh7 — so it
    becomes noise that randomly rotates every higher harmonic and manufactures spurious 'Round A /
    Round B' classes. The shipped magnitude/phasor formulation must be stable on the same inputs."""
    rng = np.random.default_rng(7)
    psis, vs = [], []
    for _ in range(60):
        t = np.linspace(0, 2 * np.pi, 200, endpoint=False)
        r = 30.0 * (1.0 + rng.normal(0, 0.02, t.size))
        p = np.column_stack([r * np.cos(t), r * np.sin(t)])
        ring = np.vstack([p, p[0]])
        c = sd.efd(sd.resample_arclength(ring, NRS), ORDER)
        a1, b1, c1, d1 = c[0]
        psis.append(0.5 * np.arctan2(2 * (a1 * b1 + c1 * d1), a1**2 + c1**2 - b1**2 - d1**2))
        vs.append(sd.efd_invariants(c))
    assert np.std(psis) > 0.4, "KG psi was expected to be ill-conditioned here"
    assert np.max(np.asarray(vs).std(axis=0)) < 0.05, "shipped invariants are not stable"


# ---------------------------------------------------------------- 4. column count
@pytest.mark.parametrize("order", [4, 5, 8])
def test_column_count_comes_from_one_constant(order):
    assert len(_inv(asym_blob(), order=order)) == sd.efd_n_cols(order)
    assert sd.efd_n_cols(order) == 4 * (order - 1) + 1
    assert len(sd.feature_names(order)) == sd.efd_n_cols(order) + len(sd.SCALAR_COLS)
    assert len(sd.feature_names(order, include_size=True)) == \
        sd.efd_n_cols(order) + len(sd.SCALAR_COLS) + 1


# ---------------------------------------------------------------- 5. orientation
@pytest.mark.parametrize("seed", [1, 4])
@pytest.mark.parametrize("reverse", [False, True])
def test_contour_orientation_is_forced_consistent(seed, reverse):
    """Both a convex and a concave cell, given either traversal direction, come back with the same
    orientation. An EFD run on a reversed ring conjugates every harmonic, which would put a cell and
    its own re-traversal into different clusters."""
    for ring in (ellipse(30, 18), asym_blob(seed=seed)):
        pts = ring[::-1] if reverse else ring
        got, reason = sd.contour_from_cell({"id": 1, "outline": pts.tolist()})
        assert reason is None
        assert signed_polygon_area([(x, y) for x, y in got[:-1]]) > 0
        assert np.allclose(got[0], got[-1]), "ring must be closed exactly once"


def test_signed_area_helper_is_the_single_shoelace_implementation():
    """polygon_area must literally be abs() of the signed helper — one implementation, no drift."""
    for ring in (ellipse(30, 18), asym_blob()):
        v = [(float(x), float(y)) for x, y in ring[:-1]]
        assert polygon_area(v) == pytest.approx(abs(signed_polygon_area(v)))
        assert signed_polygon_area(list(reversed(v))) == pytest.approx(-signed_polygon_area(v))
    assert signed_polygon_area([(0, 0), (1, 1)]) == 0.0


# ---------------------------------------------------------------- 6-7. resampling
def test_resample_is_uniform_in_arclength_on_constant_curvature():
    """On a circle, chord spacing IS arc spacing, so this is an exact check of the resampler."""
    pts = sd.resample_arclength(ellipse(40, 40), 512)
    seg = np.linalg.norm(np.diff(np.vstack([pts, pts[0]]), axis=0), axis=1)
    assert np.ptp(seg) / np.mean(seg) < 0.01


def test_resample_is_uniform_in_arclength_measured_on_the_source_ring():
    """On a wiggly shape the CHORD between consecutive samples is shorter than the ARC wherever
    curvature is high, so chord uniformity is the wrong thing to assert — an earlier version of this
    test failed for exactly that reason, on a correct resampler. The real guarantee is uniform
    spacing in arc length ALONG THE SOURCE POLYGON, so each sample is projected back onto the
    source's cumulative-arc parameterization by locating the SEGMENT it lies on (a nearest-VERTEX
    projection is not enough: with more samples than source vertices, several samples collapse onto
    the same vertex and the measured gaps go to zero)."""
    ring = asym_blob(n=2000)
    n = 256
    pts = sd.resample_arclength(ring, n)
    closed = ring if np.allclose(ring[0], ring[-1]) else np.vstack([ring, ring[0]])
    a, b = closed[:-1], closed[1:]
    seg = np.linalg.norm(b - a, axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])

    d = b - a
    denom = np.einsum("ij,ij->i", d, d)
    s = []
    for p in pts:
        t = np.clip(np.einsum("ij,ij->i", p - a, d) / np.where(denom > 0, denom, 1.0), 0.0, 1.0)
        proj = a + t[:, None] * d
        j = int(np.argmin(np.linalg.norm(proj - p, axis=1)))
        s.append(cum[j] + t[j] * seg[j])
    gaps = np.diff(np.asarray(s))
    expected = total / n
    assert np.max(np.abs(gaps - expected)) / expected < 0.01, (
        f"arc-length spacing not uniform: expected {expected:.4f}, "
        f"range {gaps.min():.4f}..{gaps.max():.4f}")


def test_nyquist_constraint_holds_for_the_shipped_defaults():
    """n_resample must be at least 8x the harmonic order or the top harmonics alias. Encoded here so
    the two knobs cannot silently drift apart; config validation enforces the same relation."""
    assert NRS >= 8 * ORDER


def test_smoothing_is_wrapped_at_the_seam():
    """A non-periodic filter would flatten the ring exactly at the arbitrary start vertex, inventing
    a low-curvature region whose POSITION carries no shape information. Rolling the input must not
    change the smoothed shape (up to the same roll)."""
    pts = sd.resample_arclength(asym_blob(), 256)
    a = sd.smooth_ring(pts, 2.0)
    b = sd.smooth_ring(np.roll(pts, 61, axis=0), 2.0)
    assert np.max(np.abs(np.roll(a, 61, axis=0) - b)) < 1e-9


# ---------------------------------------------------------------- 8. degenerate / legacy inputs
def test_cell_without_outline_is_dropped_not_crashed():
    """Legacy sessions, and auto cells whose contour was not findable, simply have no 'outline' key.
    They must be dropped with a reason and NEVER silently fall back to the shared labels array."""
    row, reason = sd.cell_descriptors({"id": 1, "x": 0.0, "y": 0.0, "area_px": 100.0})
    assert row is None and reason == "no_outline"
    assert sd.cell_descriptors({"id": 1, "outline": []})[1] == "no_outline"


def test_self_intersecting_manual_polygon_is_untraceable():
    """A hand-clicked bowtie. `cell_edit.make_manual_cell` accepts any >=3 vertices, so this is
    reachable from the real UI."""
    bowtie = [[0, 0], [40, 40], [40, 0], [0, 40], [0, 20], [20, 20]]
    assert sd.cell_descriptors({"id": 1, "outline": bowtie})[1] == "outline_untraceable"
    assert sd.is_simple_polygon(np.asarray(ellipse(30, 20))[:-1])


def test_too_few_vertices_is_untraceable():
    assert sd.cell_descriptors({"id": 1, "outline": [[0, 0], [10, 0], [5, 9]]})[1] == \
        "outline_untraceable"


def test_tiny_blob_is_dropped_as_too_small():
    row, reason = sd.cell_descriptors({"id": 1, "outline": sd.synthetic_disk(2, n=40).tolist()})
    assert row is None and reason in ("too_small", "outline_untraceable")


def test_non_finite_outline_is_rejected():
    ring = asym_blob().tolist()
    ring[3][0] = float("nan")
    assert sd.cell_descriptors({"id": 1, "outline": ring})[1] == "non_finite"


def test_drop_reason_text_is_human_readable():
    assert "minimum" in sd.drop_reason_text("too_small", area=5, minimum=20)
    assert sd.drop_reason_text("no_outline") == "No outline stored for this cell"


def test_touches_border_detects_truncated_cells():
    inner = sd.synthetic_disk(20, cx=200, cy=200)
    edge = sd.synthetic_disk(20, cx=5, cy=200)
    assert not sd.touches_border({"outline": inner.tolist()}, (400, 400))
    assert sd.touches_border({"outline": edge.tolist()}, (400, 400))


# ---------------------------------------------------------------- 9. repeatability BUILD GATE
def test_descriptor_repeatability_is_flat_across_object_size():
    """BUILD GATE. Every shipped scalar must be flat across the radius sweep on PIXEL-SNAPPED
    shapes. A monotone trend means the descriptor encodes SIZE, which would smuggle area back into a
    feature set whose whole promise is that size is a separate, toggleable column."""
    rep = sd.descriptor_repeatability(radii=range(6, 61, 6), order=ORDER, n_resample=NRS)
    assert rep, "repeatability sweep produced no rows"
    assert not sd.repeatability_failures(rep), sd.repeatability_failures(rep)


def test_curvature_extrema_is_exactly_right_on_shapes_with_a_known_answer():
    """A disk has NO protrusions and a 4:1 ellipse has exactly two (its tips) — at EVERY radius.
    The first implementation, with prominence relative to the curvature RANGE, reported 16-56
    protrusions on a perfect disk, because on a smooth shape the range collapses to noise and the
    threshold collapses with it. Prominence is now relative to MEAN |curvature|."""
    rep = sd.descriptor_repeatability(radii=range(6, 61, 6), order=ORDER, n_resample=NRS)
    assert set(rep["disk:curvature_extrema"]["gated"]) == {0.0}
    assert set(rep["ellipse:curvature_extrema"]["gated"]) == {2.0}


def test_repeatability_gate_catches_a_raw_staircase_perimeter():
    """MUTATION PROOF for the gate: measuring the perimeter on the RAW pixel staircase instead of
    the smoothed resampled ring is exactly the bug the gate exists to catch — digitization inflates
    a small object's perimeter proportionally more, so circularity silently encodes size.

    The CONTROL matters as much as the mutation: the correctly-measured descriptor must pass the
    same tolerances on the same radii, otherwise the mutation's failure would prove nothing about
    the gate's discriminating power."""
    radii = list(range(12, 61, 6))
    mutated, correct = [], []
    for r in radii:
        ring = sd.synthetic_disk(r, n=400)
        area = polygon_area([(x, y) for x, y in ring[:-1]])
        raw_per = float(np.sum(np.linalg.norm(np.diff(ring, axis=0), axis=1)))   # THE BUG
        mutated.append(4 * np.pi * area / (raw_per ** 2) if raw_per > 0 else 0.0)
        row, _ = sd.cell_descriptors({"id": 1, "outline": ring.tolist()},
                                     order=ORDER, n_resample=NRS)
        correct.append(row["circularity"])

    def _fails(v):
        v = np.asarray(v, float)
        rel = float(np.ptp(v) / (np.mean(np.abs(v)) or 1.0))
        return rel > sd.REPEATABILITY_REL_TOL and float(np.ptp(v)) > sd.REPEATABILITY_ABS_TOL

    assert _fails(mutated), (
        f"mutation NOT detected (values {np.round(mutated, 3)}); the gate would not catch a "
        "raw-staircase perimeter and is therefore not doing its job")
    assert not _fails(correct), (
        f"CONTROL failed (values {np.round(correct, 3)}): the correct descriptor also trips the "
        "gate, so the mutation proves nothing")


# ---------------------------------------------------------------- 10. ICC BUILD GATE
def _icc_rings(n=14, seed=3):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        out.append(asym_blob(seed=100 + i, scale=float(rng.uniform(18, 45))))
    return out


def test_every_shipped_descriptor_clears_the_icc_floor_at_the_default_sigma():
    """BUILD GATE. A descriptor that cannot survive a +/-1 px boundary wobble is measuring
    segmentation noise, and clustering on it would be clustering the segmenter."""
    icc = sd.perturbation_icc(_icc_rings(), order=ORDER, n_resample=NRS)
    assert set(icc) == set(sd.SCALAR_COLS), "every scalar must get an ICC verdict"
    weak = {k: round(v, 3) for k, v in icc.items() if v < sd.ICC_FLOOR}
    assert not weak, f"descriptors below the ICC floor: {weak} (full: {icc})"


def test_icc_compares_like_with_like():
    """The unperturbed ring must go through the SAME rasterize -> find_contours round trip as the
    two perturbed variants.

    This is a fixture-correctness test, and it is here because getting it wrong silently understated
    reproducibility: comparing an ANALYTIC reference ring against two RASTERIZED variants confounds
    the perturbation with the rasterization, and it under-reported the curvature count's ICC by
    ~0.3 — enough to have wrongly gated a good descriptor out of the feature set."""
    ring = asym_blob(seed=11, scale=30)
    rt = sd._perturb_ring(ring, 0)
    assert rt is not None
    # a zero-radius perturbation is an identity on the MASK but not on the PATH
    assert len(rt) != len(ring) or not np.allclose(np.asarray(rt), np.asarray(ring))
    a = sd.cell_descriptors({"id": 1, "outline": np.asarray(rt).tolist()},
                            order=ORDER, n_resample=NRS)[0]
    b = sd.cell_descriptors({"id": 1, "outline": np.asarray(ring).tolist()},
                            order=ORDER, n_resample=NRS)[0]
    assert a is not None and b is not None
    # they should be CLOSE (same shape) but the point is that the round trip is not a no-op
    assert abs(a["circularity"] - b["circularity"]) < 0.2


def test_icc_improves_with_smoothing_at_the_shipped_sigma():
    """Smoothing is the stated mitigation for the upstream Douglas-Peucker simplification and the
    pixel staircase; if it does not measurably improve reproducibility it is not earning its place.

    The shipped sigma must beat both no smoothing and the originally-proposed 1.0, and the curvature
    count — the descriptor the smoothing exists for, being a second derivative — must improve most.

    NOTE for anyone reading the history: an earlier version of this test asserted that sigma=1.0 was
    WORSE than sigma=0, which measured true at the time and was written up as a real
    non-monotonicity. It was largely an artifact of the curvature derivatives being taken with
    `np.gradient` on a closed ring. With the wrapped stencil the response is monotonic up to the
    knee, so that assertion is gone rather than merely relaxed."""
    rings = _icc_rings()
    kw = dict(order=ORDER, n_resample=NRS)
    icc0 = sd.perturbation_icc(rings, smooth_sigma=0.0, **kw)
    icc1 = sd.perturbation_icc(rings, smooth_sigma=1.0, **kw)
    icc2 = sd.perturbation_icc(rings, smooth_sigma=sd.DEFAULT_SMOOTH_SIGMA, **kw)
    m = lambda d: float(np.mean([d[k] for k in sd.SCALAR_COLS]))
    assert m(icc2) > m(icc0), f"shipped sigma did not beat no smoothing: {m(icc2)} vs {m(icc0)}"
    assert m(icc2) > m(icc1), f"shipped sigma did not beat sigma=1: {m(icc2)} vs {m(icc1)}"
    assert icc2["curvature_extrema"] > icc0["curvature_extrema"], (
        "the curvature count is the descriptor smoothing exists for; it must be the clearest "
        f"beneficiary. got {icc2['curvature_extrema']} vs {icc0['curvature_extrema']}")


def test_feature_matrix_applies_the_icc_gate_and_reports_it(monkeypatch):
    """The gate is applied at the ONE feature-matrix entry point, measured on THIS run's cells
    rather than against a hardcoded blocklist — which descriptors survive is a property of the
    well's segmentation quality, not a universal constant.

    The failing ICC is INJECTED rather than relying on some descriptor happening to fail, so this
    tests the gate MECHANISM and keeps testing it even if every real descriptor passes (which, at
    the shipped sigma, they all now do)."""
    cells = [{"id": i + 1, "outline": r.tolist()} for i, r in enumerate(_icc_rings(n=8))]

    sentinel = {"elongation": 0.99, "solidity": 0.98, "circularity": 0.12,   # <- fails
                "curvature_extrema": 0.97, "radial_sd": 0.96}
    monkeypatch.setattr(sd, "perturbation_icc", lambda *a, **k: dict(sentinel))
    X, ids, names, dropped, meta = sd.shape_feature_matrix(cells, order=ORDER, n_resample=NRS)
    assert meta["dropped_features"] == ["circularity"]
    assert "circularity" not in names
    assert {"elongation", "solidity", "curvature_extrema", "radial_sd"} <= set(names)
    assert X.shape == (len(ids), len(names)), "X must stay index-parallel with names after the drop"
    assert meta["icc"] == sentinel, "the measured ICC table must be reported, not swallowed"


def test_feature_matrix_without_the_gate_keeps_every_column(monkeypatch):
    """CONTROL for the test above: with the gate OFF the same injected failure drops nothing, so the
    column's absence there is attributable to the gate and not to the column assembly."""
    cells = [{"id": i + 1, "outline": r.tolist()} for i, r in enumerate(_icc_rings(n=6))]
    monkeypatch.setattr(sd, "perturbation_icc",
                        lambda *a, **k: {c: 0.01 for c in sd.SCALAR_COLS})
    _, _, names, _, meta = sd.shape_feature_matrix(cells, order=ORDER, n_resample=NRS,
                                                   icc_gate=False)
    assert set(sd.SCALAR_COLS) <= set(names)
    assert meta["dropped_features"] == []


def test_feature_matrix_include_size_adds_exactly_one_column():
    cells = [{"id": i + 1, "outline": r.tolist()} for i, r in enumerate(_icc_rings(n=6))]
    kw = dict(order=ORDER, n_resample=NRS, icc_gate=False)
    _, _, n_off, _, _ = sd.shape_feature_matrix(cells, include_size=False, **kw)
    _, _, n_on, _, _ = sd.shape_feature_matrix(cells, include_size=True, **kw)
    assert len(n_on) == len(n_off) + 1
    assert set(n_on) - set(n_off) == {sd.SIZE_COL}


def test_feature_matrix_drop_policy_gives_no_label_to_dropped_cells():
    """A dropped cell must be ABSENT from the kept ids — never zero-filled into a class it was never
    assigned to. Distinct sentinel ids per drop reason so a wrong-binding cannot pass."""
    good = _icc_rings(n=4)
    cells = [{"id": 10 + i, "outline": r.tolist()} for i, r in enumerate(good)]
    cells.append({"id": 901})                                             # no_outline
    cells.append({"id": 902, "outline": [[0, 0], [9, 0], [4, 8]]})        # too few vertices
    cells.append({"id": 903, "outline": [[0, 0], [40, 40], [40, 0], [0, 40], [0, 20], [20, 20]]})
    X, ids, names, dropped, meta = sd.shape_feature_matrix(cells, order=ORDER, n_resample=NRS,
                                                           icc_gate=False)
    assert set(ids) == {10, 11, 12, 13}
    assert dropped[901] == "no_outline"
    assert dropped[902] == "outline_untraceable"
    assert dropped[903] == "outline_untraceable"
    assert X.shape[0] == 4
    assert not (set(ids) & set(dropped)), "a cell cannot be both kept and dropped"


def test_feature_matrix_excludes_border_cells_by_default():
    """Border-truncated half-cells have alien descriptors (part of their 'boundary' is the image
    frame) and reliably form a spurious class if left in."""
    rings = _icc_rings(n=4)
    cells = [{"id": 10 + i, "outline": (r + 200).tolist()} for i, r in enumerate(rings)]
    edge = np.asarray(rings[0]) - np.asarray(rings[0]).min(axis=0) - 3.0    # pokes off the edge
    cells.append({"id": 777, "outline": edge.tolist()})
    _, ids, _, dropped, _ = sd.shape_feature_matrix(
        cells, order=ORDER, n_resample=NRS, icc_gate=False,
        exclude_border=True, image_shape=(600, 600))
    assert 777 not in ids and dropped[777] == "touches_border"
    _, ids2, _, _, _ = sd.shape_feature_matrix(
        cells, order=ORDER, n_resample=NRS, icc_gate=False,
        exclude_border=False, image_shape=(600, 600))
    assert 777 in ids2, "control: with exclusion off the cell must be kept"


def test_feature_matrix_on_no_usable_cells_returns_empty_not_crash():
    X, ids, names, dropped, meta = sd.shape_feature_matrix(
        [{"id": 1}, {"id": 2, "outline": []}], order=ORDER)
    assert X.shape[0] == 0 and ids == [] and set(dropped) == {1, 2}
    assert sd.shape_feature_matrix([], order=ORDER)[0].shape[0] == 0


# ---------------------------------------------------------------- 11. prototypes
def test_prototype_medoid_of_rotated_copies_is_that_shape():
    """The medoid of N rotated copies of one ellipse must be that ellipse."""
    base = ellipse(40, 14)
    rings = [xform(base, deg=d) for d in np.linspace(0, 350, 12)]
    proto = sd.prototype_shape(rings, order=ORDER, member_ids=list(range(12)))
    assert proto is not None
    assert proto["median_area_px"] == pytest.approx(polygon_area(
        [(x, y) for x, y in base[:-1]]), rel=0.02)
    med = np.asarray(proto["efd_median_ring"])
    assert polygon_area([(x, y) for x, y in med]) == pytest.approx(
        proto["median_area_px"], rel=0.05), "reconstruction not rescaled to the class median area"


def test_prototype_uses_a_median_so_one_garbage_member_cannot_bend_it():
    """A per-coefficient MEAN would let a single mis-segmented blob drag the glyph. Distinct
    before/after values are compared, and the control asserts the garbage member really is
    different — otherwise 'unchanged' would be vacuous."""
    base = ellipse(40, 14)
    clean = [xform(base, deg=d) for d in np.linspace(0, 350, 11)]
    garbage = asym_blob(seed=42, scale=90.0)
    assert np.max(np.abs(_inv(garbage) - _inv(base))) > 1e-2, "control: garbage is not different"
    a = sd.prototype_shape(clean, order=ORDER)
    b = sd.prototype_shape(clean + [garbage], order=ORDER)
    ra, rb = np.asarray(a["efd_median_ring"]), np.asarray(b["efd_median_ring"])
    scale = np.ptp(ra)
    assert np.max(np.abs(ra - rb)) / scale < 0.25, "one outlier moved the median prototype"


def test_prototype_flags_a_non_simple_reconstruction_and_still_gives_a_medoid():
    """When the EFD-median reconstruction self-intersects the dashed ring is suppressed, but the
    medoid — a real cell — always renders."""
    rings = [asym_blob(seed=s, scale=30) for s in range(1, 9)]
    proto = sd.prototype_shape(rings, order=ORDER, member_ids=list(range(1, 9)))
    assert proto is not None
    assert isinstance(proto["efd_median_valid"], bool)
    assert proto["medoid_id"] in range(1, 9)
    assert len(np.asarray(proto["medoid_ring"])) >= sd.MIN_VERTICES
    assert set(proto["spread_rings"]) == {"p10", "p90"}


def test_prototype_medoid_honours_an_injected_feature_distance():
    """The medoid is the cell nearest the class centre in the SCALED PC space the clustering used,
    not in raw EFD space — so the caller injects the distances. Distinct sentinel distances prove
    the injected values are actually consulted rather than ignored."""
    rings = [asym_blob(seed=s, scale=30) for s in range(1, 6)]
    ids = [11, 22, 33, 44, 55]
    for target in (0, 3):
        dist = [9.0] * 5
        dist[target] = 0.001
        proto = sd.prototype_shape(rings, order=ORDER, member_ids=ids, feature_dist=dist)
        assert proto["medoid_id"] == ids[target], (target, proto["medoid_id"])


# ---------------------------------------------------------------- order selection
def test_choose_order_is_bounded_and_lower_for_smoother_shapes():
    smooth = sd.resample_arclength(ellipse(40, 25), NRS)
    rough = sd.resample_arclength(asym_blob(seed=5), NRS)
    o_s = sd.choose_order(smooth, order_max=8, order_min=4)
    o_r = sd.choose_order(rough, order_max=8, order_min=4)
    assert 4 <= o_s <= 8 and 4 <= o_r <= 8
    assert o_s <= o_r


def test_efd_reconstruction_error_falls_with_order():
    ring = sd.resample_arclength(asym_blob(seed=2), 512)
    errs = []
    for o in (2, 4, 8, 16):
        rec = sd.efd_reconstruct(sd.efd(ring, o), n_out=512)
        errs.append(float(np.mean(np.linalg.norm(
            (rec - rec.mean(0)) - (ring - ring.mean(0)), axis=1))))
    assert all(a > b for a, b in zip(errs[:-1], errs[1:])), errs


def test_curvature_stencil_recovers_the_true_curvature_of_a_circle():
    """The wrapped stencil must be a correct curvature, not merely a periodic proxy.

    A circle of radius R has curvature exactly 1/R everywhere, which pins BOTH the h-scaling of the
    two difference operators against each other (a centred first difference over 2h against an
    unscaled second difference) and the uniformity. Second-order accuracy is asserted too: doubling
    the sample count must cut the error about fourfold, which a first-order or mis-scaled stencil
    would not do.

    Worth having because the fix that introduced this stencil was motivated by PERIODICITY, and a
    periodic-but-mis-scaled stencil would have passed every start-invariance test while reporting
    curvatures off by a constant factor."""
    def curvature(R, N):
        t = np.linspace(0, 2 * np.pi, N, endpoint=False)
        p = np.column_stack([R * np.cos(t), R * np.sin(t)])
        d1 = (np.roll(p, -1, axis=0) - np.roll(p, 1, axis=0)) / 2.0
        d2 = np.roll(p, -1, axis=0) - 2.0 * p + np.roll(p, 1, axis=0)
        num = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
        den = (d1[:, 0] ** 2 + d1[:, 1] ** 2) ** 1.5
        return num / den

    for R in (10.0, 30.0):
        k = curvature(R, 256)
        assert k.std() < 1e-10, f"curvature is not uniform on a circle: sd={k.std():.2e}"
        assert abs(float(k.mean()) - 1.0 / R) * R < 1e-3, (float(k.mean()), 1.0 / R)

    e256 = abs(float(curvature(30.0, 256).mean()) - 1 / 30.0)
    e512 = abs(float(curvature(30.0, 512).mean()) - 1 / 30.0)
    assert e512 < e256 / 3.0, f"not second-order accurate: {e256:.2e} -> {e512:.2e}"


def test_seam_truncated_cells_are_dropped_from_the_feature_set():
    """The consumer the `truncated` flag was created for.

    `segment_mosaic` reassembles a cell that straddles a tiling seam and tags it. Its area and
    centroid are exact, but its OUTLINE is re-traced from the reassembly, which is exact only for a
    cell its fragments fully cover — and every descriptor here is a boundary measurement. So it is
    excluded under the same setting that excludes frame-clipped cells.

    `touches_border` alone could never have caught these: a seam-truncated cell sits nowhere near the
    outer mosaic frame, which is exactly why the flag exists."""
    rings = _icc_rings(n=6)
    cells = [{"id": 10 + i, "outline": (r + 300).tolist()} for i, r in enumerate(rings)]
    cells[2]["truncated"] = True
    cells[4]["truncated"] = True

    _X, ids, _n, dropped, _m = sd.shape_feature_matrix(
        cells, order=ORDER, n_resample=NRS, icc_gate=False,
        exclude_border=True, image_shape=(4000, 4000))
    assert dropped.get(12) == "seam_truncated" and dropped.get(14) == "seam_truncated", dropped
    assert 12 not in ids and 14 not in ids
    assert set(ids) == {10, 11, 13, 15}, "only the tagged cells may be dropped"

    # CONTROL: with the exclusion off they are kept, so their absence above is attributable to the
    # flag and not to something else about those two cells.
    _X2, ids2, _n2, dropped2, _m2 = sd.shape_feature_matrix(
        cells, order=ORDER, n_resample=NRS, icc_gate=False,
        exclude_border=False, image_shape=(4000, 4000))
    assert set(ids2) == {10, 11, 12, 13, 14, 15}
    assert not dropped2


def test_the_seam_drop_reason_is_human_readable():
    assert "seam" in sd.drop_reason_text("seam_truncated").lower()
