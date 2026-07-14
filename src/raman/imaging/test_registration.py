"""
Characterization tests for registration.py.

These tests LOCK the CURRENT behavior of the pure-numpy 2D similarity
registration module so a future refactor can't change it silently. They assert
real, verified behavior (shapes, dtypes, invariants, round-trips, known analytic
cases) rather than brittle golden floats where avoidable. Exact numbers that do
appear were computed by actually running the module.

Run from src/ (a conftest puts src/ on the path), so the import is by bare name.
"""
import numpy as np
import pytest

from raman.imaging.registration import (
    Similarity,
    fit_similarity,
    apply_similarity,
    apply_inverse_similarity,
    residuals,
    warp_image_into_target_frame,
    make_alpha_overlay,
    _apply_flip,
)


# ---------------------------------------------------------------------------
# fit_similarity: closed-form complex LSQ recovers a known transform exactly
# ---------------------------------------------------------------------------

def test_fit_recovers_known_similarity():
    """A synthetic scale/rotation/translation applied to points is recovered
    to numerical precision, and residuals are ~0."""
    scale = 2.0
    theta = np.radians(30.0)
    a_true = scale * np.exp(1j * theta)
    b_true = complex(10.0, 5.0)

    rng = np.random.default_rng(0)
    src = rng.random((6, 2)) * 100.0
    z = src[:, 0] + 1j * src[:, 1]
    w = a_true * z + b_true
    dst = np.column_stack([w.real, w.imag])

    t = fit_similarity(src, dst)

    assert t.a == pytest.approx(a_true, abs=1e-9)
    assert t.b == pytest.approx(b_true, abs=1e-9)
    # Derived, human-readable properties.
    assert t.scale == pytest.approx(2.0, abs=1e-9)
    assert t.rotation_deg == pytest.approx(30.0, abs=1e-9)
    # Perfect (noise-free) landmarks => essentially zero residual.
    assert residuals(t, src, dst).max() < 1e-9
    # Metadata defaults when no flip requested.
    assert t.flip_axis is None
    assert t.source_size is None


def test_fit_rejects_bad_shapes():
    """N<2 pairs and mismatched src/dst shapes both raise ValueError."""
    with pytest.raises(ValueError):
        fit_similarity(np.zeros((1, 2)), np.zeros((1, 2)))  # only 1 pair
    with pytest.raises(ValueError):
        fit_similarity(np.zeros((3, 2)), np.zeros((4, 2)))  # mismatch


# ---------------------------------------------------------------------------
# apply_similarity / identity / residuals
# ---------------------------------------------------------------------------

def test_apply_identity_and_shape():
    """a=1, b=0 is the identity map; output is (N,2) float and equals input."""
    t = Similarity(a=1 + 0j, b=0 + 0j)
    pts = np.array([[1.0, 2.0], [3.0, 4.0], [5.5, 6.5]])
    out = apply_similarity(t, pts)

    assert out.shape == pts.shape
    assert out.dtype == np.float64
    np.testing.assert_allclose(out, pts, atol=0.0)
    # Identity has unit scale and zero rotation.
    assert t.scale == pytest.approx(1.0)
    assert t.rotation_deg == pytest.approx(0.0)
    # residuals of identity against itself are all zero.
    np.testing.assert_allclose(residuals(t, pts, pts), np.zeros(len(pts)))


def test_apply_then_analytic_inverse_is_identity():
    """apply_similarity maps source->target; inverting the complex coefficients
    (z = (w-b)/a, the same inversion warp_image_into_target_frame uses) recovers
    the source. This is the pixel->stage->pixel round-trip identity."""
    t = Similarity(a=2 * np.exp(1j * np.radians(20.0)), b=complex(3.0, -4.0))
    pts = np.array([[10.0, 20.0], [0.0, 0.0], [5.0, 5.0], [-7.0, 3.5]])

    mapped = apply_similarity(t, pts)
    w = mapped[:, 0] + 1j * mapped[:, 1]
    z = (w - t.b) / t.a
    back = np.column_stack([z.real, z.imag])

    np.testing.assert_allclose(back, pts, atol=1e-9)


# ---------------------------------------------------------------------------
# to_dict / from_dict round-trip
# ---------------------------------------------------------------------------

def test_similarity_dict_roundtrip():
    """to_dict -> from_dict preserves a, b, flip_axis, and source_size, and the
    dict carries the derived scale/rotation for human inspection."""
    t = Similarity(a=2 * np.exp(1j * np.radians(30.0)), b=complex(10.0, 5.0),
                   flip_axis="x", source_size=(100, 80))
    d = t.to_dict()

    # Derived fields present and correct.
    assert d["scale"] == pytest.approx(2.0)
    assert d["rotation_deg"] == pytest.approx(30.0)
    assert d["flip_axis"] == "x"
    # source_size is serialized as a list (JSON-friendly).
    assert d["source_size"] == [100, 80]

    t2 = Similarity.from_dict(d)
    assert t2.a == pytest.approx(t.a)
    assert t2.b == pytest.approx(t.b)
    assert t2.flip_axis == "x"
    # ...and rehydrated back to a tuple.
    assert t2.source_size == (100, 80)


# ---------------------------------------------------------------------------
# flip handling (_apply_flip + fit with a mirror)
# ---------------------------------------------------------------------------

def test_flip_axis_conventions_and_requires_size():
    """_apply_flip with flip_axis=None is a no-op; 'x' flips the column (x)
    coordinate about (W-1), 'y' flips the row (y) about (H-1). Under
    fit/apply's convention, source_size is (H, W). A flip without source_size
    raises."""
    pts = np.array([[2.0, 3.0]])
    # None => identity.
    np.testing.assert_array_equal(_apply_flip(pts, None, None), pts)

    # source_size = (H, W) = (8, 10) => x flips about W-1 = 9 => 9-2 = 7.
    fx = _apply_flip(pts, "x", (8, 10))
    np.testing.assert_allclose(fx, [[7.0, 3.0]])
    # y flips about H-1 = 7 => 7-3 = 4.
    fy = _apply_flip(pts, "y", (8, 10))
    np.testing.assert_allclose(fy, [[2.0, 4.0]])

    # flip requested but no size => ValueError.
    with pytest.raises(ValueError):
        _apply_flip(pts, "x", None)


def test_fit_with_mirror_flip_recovers_transform():
    """When the source is mirrored before the similarity, fitting with the same
    flip_axis/source_size recovers the underlying a,b with ~0 residual."""
    src = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 8.0], [0.0, 8.0]])
    # fit/apply convention: source_size = (H, W). Use W = 10 for an 'x' flip.
    source_size = (8, 10)
    a = 1.5 * np.exp(1j * np.radians(10.0))
    b = complex(2.0, 3.0)

    flipped = src.copy()
    flipped[:, 0] = (10 - 1) - flipped[:, 0]  # (W-1) - x, W=10
    zf = flipped[:, 0] + 1j * flipped[:, 1]
    w = a * zf + b
    dst = np.column_stack([w.real, w.imag])

    t = fit_similarity(src, dst, flip_axis="x", source_size=source_size)

    assert t.a == pytest.approx(a, abs=1e-9)
    assert t.b == pytest.approx(b, abs=1e-9)
    assert residuals(t, src, dst).max() < 1e-9


# ---------------------------------------------------------------------------
# warp_image_into_target_frame
# ---------------------------------------------------------------------------

def test_warp_identity_reproduces_source():
    """The identity similarity resampled onto the same grid returns the source
    image bit-for-bit (linear interp on integer coords), with target shape."""
    src_img = np.arange(6 * 5, dtype=float).reshape(6, 5)  # H=6, W=5
    t = Similarity(a=1 + 0j, b=0 + 0j)
    warped = warp_image_into_target_frame(src_img, t, (6, 5), order=1)

    assert warped.shape == (6, 5)
    np.testing.assert_array_equal(warped, src_img)


def test_warp_flip_x_mirrors_columns():
    """A pure 'x' mirror warp is a left-right flip, mirroring about W-1 = shape[1]-1.

    source_size uses the numpy (H, W) = ndarray.shape convention — the SAME as
    fit_similarity / _apply_flip / apply_inverse_similarity, and the same tuple the
    live app passes (bf.shape). (Unified 2026-07-14, finding D3: warp previously
    unpacked `W, H`, the OPPOSITE order, so on a NON-SQUARE image it mirrored about the
    wrong dimension — square images hid it.) This test uses a non-square image so the
    convention is actually exercised."""
    src_img = np.arange(4 * 5, dtype=float).reshape(4, 5)  # H=4, W=5 (non-square)
    t = Similarity(a=1 + 0j, b=0 + 0j, flip_axis="x", source_size=src_img.shape)  # (H, W)
    warped = warp_image_into_target_frame(src_img, t, (4, 5))

    assert warped.shape == (4, 5)
    np.testing.assert_allclose(warped, np.fliplr(src_img))


def test_warp_flip_y_mirrors_rows_nonsquare():
    """A pure 'y' mirror warp flips rows about H-1 = shape[0]-1, using the SAME
    (H, W) source_size convention as the x case (D3 unification, 2026-07-14). Uses a
    non-square image so a (W, H) regression would mirror about the wrong dimension."""
    src_img = np.arange(4 * 5, dtype=float).reshape(4, 5)  # H=4, W=5 (non-square)
    t = Similarity(a=1 + 0j, b=0 + 0j, flip_axis="y", source_size=src_img.shape)  # (H, W)
    warped = warp_image_into_target_frame(src_img, t, (4, 5))

    assert warped.shape == (4, 5)
    np.testing.assert_allclose(warped, np.flipud(src_img))


# ---------------------------------------------------------------------------
# make_alpha_overlay
# ---------------------------------------------------------------------------

def test_overlay_degenerate_layers_return_base_unchanged():
    """An all-NaN color layer or a flat layer (hi<=lo) leaves the base image
    untouched, and the base array itself is never mutated."""
    base = np.full((4, 4, 3), 0.5)

    all_nan = np.full((4, 4), np.nan)
    out_nan = make_alpha_overlay(base, all_nan)
    assert np.array_equal(out_nan, base)

    flat = np.full((4, 4), 3.0)
    out_flat = make_alpha_overlay(base, flat)
    assert np.array_equal(out_flat, base)

    # Input base must not have been mutated by either call.
    assert (base == 0.5).all()


def test_overlay_gradient_is_clipped_and_shaped():
    """A real gradient layer composites into a valid (H,W,3) float image in
    [0,1] with the base left unmutated."""
    base = np.full((4, 4, 3), 0.5)
    layer = np.linspace(0.0, 10.0, 16).reshape(4, 4)

    out = make_alpha_overlay(base, layer, color=(1.0, 0.0, 1.0))

    assert out.shape == (4, 4, 3)
    assert out.min() >= 0.0 and out.max() <= 1.0
    # With default alpha_scale=0.7 over percentile-clipped norm, verified range.
    assert out.min() == pytest.approx(0.15, abs=1e-9)
    assert out.max() == pytest.approx(0.85, abs=1e-9)
    # Base is copied, not modified in place.
    assert (base == 0.5).all()


# ---------------------------------------------------------------------------
# apply_inverse_similarity: the exact inverse of apply_similarity (roadmap P1)
# ---------------------------------------------------------------------------

def test_apply_inverse_similarity_is_exact_inverse_all_flips():
    """stage->pixel->stage (and pixel->stage->pixel) round-trips to identity for every
    flip_axis and a spread of rotation/scale/translation — pins the inverse as exact."""
    pts = np.array([[0.0, 0.0], [10.0, 3.0], [4.5, 9.0], [7.0, 7.0]])
    size = (12, 20)   # (H, W), numpy shape convention (matches _apply_flip)
    for flip in (None, "x", "y"):
        for a in (1.0 + 0j, 0.5 * np.exp(1j * 0.7), 2.0 * np.exp(1j * np.pi)):
            t = Similarity(a=a, b=complex(3.0, -4.0), flip_axis=flip,
                           source_size=(size if flip else None))
            fwd = apply_similarity(t, pts)
            back = apply_inverse_similarity(t, fwd)
            np.testing.assert_allclose(back, pts, atol=1e-9)
            np.testing.assert_allclose(
                apply_similarity(t, apply_inverse_similarity(t, fwd)), fwd, atol=1e-9)


def test_apply_inverse_similarity_matches_the_old_closure_formula():
    """Behaviour-lock: reproduces the exact per-point result the two _um_to_xy closures
    produced — z=(w-b)/a then unflip with H, W = source_size."""
    t = Similarity(a=0.8 * np.exp(1j * 0.3), b=complex(5.0, 2.0),
                   flip_axis="y", source_size=(15, 25))
    x_um, y_um = 11.0, -6.0
    z = (complex(x_um, y_um) - t.b) / t.a
    H, W = t.source_size
    exp = np.array([z.real, (H - 1) - z.imag])   # the closure's inline 'y' flip
    got = apply_inverse_similarity(t, np.array([[x_um, y_um]]))[0]
    np.testing.assert_allclose(got, exp, atol=1e-9)


def test_apply_inverse_similarity_requires_size_for_flip_and_preserves_shape():
    t = Similarity(a=1 + 0j, b=0 + 0j, flip_axis="x", source_size=None)
    with pytest.raises(ValueError):
        apply_inverse_similarity(t, np.array([[1.0, 2.0]]))   # mirrors _apply_flip's guard
    out = apply_inverse_similarity(Similarity(a=1 + 0j, b=0 + 0j),
                                   np.array([[1.0, 2.0], [3.0, 4.0]]))
    assert out.shape == (2, 2)
