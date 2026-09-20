"""Brightfield RGB -> float32 grayscale collapse (`_bf_gray_f32`), 2026-07-21.

The BF read used to do `img.mean(axis=-1, dtype=np.float32)`. On a channels-LAST image — which is
what every real brightfield here is, `(H, W, 3)` uint8 straight off the stitcher — the channel axis is
the FASTEST-VARYING one (`stride == itemsize`), and numpy's reduction over it degrades into a
3-element strided inner loop with no vectorisation. Measured on Herb's real 828 Mpx mosaic:
5.55 s -> 2.14 s (2.6x); 1.05 s -> 0.30 s (3.4x) at 144 Mpx synthetic. Identical hazard and identical
fix to `fl_channels.collapse_single_stain`.

This is the array every downstream figure is built from, so "faster" is worthless unless it is
BIT-identical, allocates no full-size float32 intermediate, and does not silently assume 3 channels.
These guards pin all three.
"""
import os

import numpy as np
import pytest

from raman.core.mem_probe import traced_peak
from raman.targeting.targeting_display import _bf_gray_f32

_HERE = os.path.dirname(__file__)


def _reference(img):
    """The pre-2026-07-21 formulation, kept here as the equivalence oracle."""
    if img.ndim == 3:
        return img.mean(axis=-1, dtype=np.float32)
    return img.astype(np.float32)


# --- bit-identity ------------------------------------------------------------------------------

def _equivalence_images():
    """(label, image) pairs for the awkward inputs. Channel counts 1..4 cover the real ones (RGB, an
    RGBA tiff, a single-channel 3-D) plus 2; 7/8 straddle the C < 8 boundary where numpy's pairwise
    summation switches from a plain left-to-right loop to 8-way blocked partial sums. Both memory
    layouts appear: C-contiguous channels-last (as read from disk) and a channels-FIRST array viewed
    as channels-last (non-contiguous, the channel axis no longer fastest-varying)."""
    rng = np.random.default_rng(11)
    out = []
    for dt in (np.uint8, np.uint16, np.float32):
        name = np.dtype(dt).name
        for c in (1, 2, 3, 4, 7, 8):
            # Small values over a small grid so sums that do NOT divide evenly by C are common,
            # and so are exact ties — both are where a changed summation order would show up.
            a = rng.integers(0, 251, size=(5, 6, c)).astype(dt)
            out.append((f"channels-last C={c} {name}", a))
            first = np.ascontiguousarray(np.moveaxis(a, 2, 0))       # (C, H, W) in memory …
            out.append((f"channels-first C={c} {name}", np.moveaxis(first, 0, 2)))
    # Sums that are deliberately awkward for the /C step: 1+1+1=3 (exact), 1+1+2=4/3 (recurring),
    # 255+255+254 (largest uint8), and a value whose float32 mean is not representable.
    out.append(("odd sums uint8", np.array([[[1, 1, 1], [1, 1, 2]],
                                            [[255, 255, 254], [7, 11, 13]]], dtype=np.uint8)))
    out.append(("uint16 extremes", np.array([[[0, 65535, 65535], [65535, 65535, 65535]],
                                             [[1, 0, 0], [3, 5, 7]]], dtype=np.uint16)))
    # Non-contiguous in the SPATIAL axes too (a strided crop), which the reduction also sees.
    big = rng.integers(0, 251, size=(9, 10, 3)).astype(np.uint8)
    out.append(("strided crop uint8", big[::2, ::3]))
    # Already-grayscale 2-D — every current session's brightfield — which must stay a plain cast.
    # (The degenerate empty-channel 3-D has its own test; it cannot go here because both sides warn.)
    out.append(("2-D uint16", rng.integers(0, 4000, size=(6, 7)).astype(np.uint16)))
    out.append(("2-D float32", rng.random((6, 7)).astype(np.float32)))
    return out


def test_bf_gray_f32_is_bit_identical_to_the_mean_reference():
    for label, img in _equivalence_images():
        ref = _reference(img)
        out = _bf_gray_f32(img)
        assert out.shape == ref.shape, label
        assert out.dtype == ref.dtype == np.float32, label
        assert np.array_equal(out, ref), label        # BIT-identical, not allclose


def test_bf_gray_f32_matches_the_reference_on_real_brightfield_pixels():
    """The synthetic grids above are uniform noise; a real brightfield is smooth, mostly bright, and
    nearly grey (R ~ G ~ B), so its channel sums land on a different part of the float32 grid. Stand
    in for that here — a bright, low-contrast, near-grey field with a few dark cell-sized blobs —
    since the repo tracks no raw image data. (The same comparison was run against the actual
    28707x28860x3 mosaic from 'Seventh Save Session 6_26_26' during development: bit-identical.)"""
    rng = np.random.default_rng(3)
    h, w = 120, 160
    base = (200 + 30 * rng.random((h, w))).astype(np.float32)
    yy, xx = np.mgrid[0:h, 0:w]
    for cy, cx in ((30, 40), (70, 110), (95, 25)):
        base -= 90.0 * np.exp(-(((yy - cy) ** 2 + (xx - cx) ** 2) / 120.0))
    img = np.empty((h, w, 3), dtype=np.uint8)
    for c, tint in enumerate((0.0, -1.5, 2.5)):        # slight per-channel white balance
        img[..., c] = np.clip(base + tint, 0, 255).astype(np.uint8)
    assert np.array_equal(_bf_gray_f32(img), _reference(img))


def _sequential_chain(a):
    """The chained accumulation with NO C >= 8 fallback — what `_bf_gray_f32` does internally."""
    out = a[..., 0].astype(np.float32)
    for i in range(1, a.shape[-1]):
        out += a[..., i]
    out /= a.shape[-1]
    return out


def test_the_chain_equals_numpys_summation_order_exactly_below_eight_channels():
    """WHY bit-identity is not luck, and why the fallback boundary sits at 8.

    numpy's float32 sum is a pairwise summation whose n < 8 base case is a plain left-to-right loop
    seeded at 0.0 — so for C channels it computes ((a0+a1)+a2)... , which IS the chain. At n >= 8 it
    switches to 8 unrolled partial sums recombined as ((r0+r1)+(r2+r3))+((r4+r5)+(r6+r7)), a genuinely
    different order. This test forces the question with float32 values spanning ~13 orders of
    magnitude, where summation order dominates: below 8 channels the two agree on every one of 20000
    pixels; at 8 they disagree on tens of percent of them. That is the entire justification for the
    `n >= 8` branch — without it this function would NOT be bit-identical."""
    rng = np.random.default_rng(0)

    def _pathological(c):
        a = rng.standard_normal((20000, 1, c)) * 10.0 ** rng.integers(-6, 7, (20000, 1, c))
        return a.astype(np.float32)

    for c in (2, 3, 4, 5, 6, 7):
        a = _pathological(c)
        assert np.array_equal(_sequential_chain(a), _reference(a)), c

    a8 = _pathological(8)
    assert not np.array_equal(_sequential_chain(a8), _reference(a8)), (
        "the raw chain no longer diverges from numpy at 8 channels — re-derive where the pairwise "
        "base case ends before narrowing the fallback")
    # …and _bf_gray_f32 stays bit-identical there anyway, because it defers to numpy at C >= 8.
    assert np.array_equal(_bf_gray_f32(a8), _reference(a8))


def test_bf_gray_f32_handles_nan_and_inf_like_the_reference():
    """Real BF tiffs are uint8/uint16 where neither can occur, but the function accepts float32.
    `np.array_equal` counts NaN as unequal, so compare the NaN masks AND use equal_nan (equal_nan
    alone would also pass if both sides were all-NaN for the wrong reason)."""
    a = np.arange(4 * 5 * 3, dtype=np.float32).reshape(4, 5, 3)
    a[0, 0, 0] = np.nan                    # NaN in channel 0 (the chain's seed)
    a[1, 1, 1] = np.nan                    # NaN mid-chain
    a[2, 2, 2] = np.nan                    # NaN in the last channel
    a[3, 3, :] = np.inf
    a[3, 4, 0] = np.inf; a[3, 4, 1] = -np.inf     # inf - inf -> NaN, both formulations
    with np.errstate(invalid="ignore"):           # both formulations warn; that is the point
        ref = _reference(a)
        out = _bf_gray_f32(a)
    assert np.array_equal(np.isnan(out), np.isnan(ref))
    assert np.array_equal(out, ref, equal_nan=True)


def test_bf_gray_f32_does_not_alias_or_mutate_its_input():
    """`.mean(...)`/`.astype(...)` always allocated, and the caller keeps this array in
    _state["bf_img"] — a chain that handed back a VIEW of the input would accumulate channel 1 INTO
    channel 0 of the source image, and would also pin the whole (H, W, C) original alive.

    float32 input is the case that matters: `astype(np.float32, copy=False)` is a no-op copy for
    uint8 (the dtype differs so it must allocate) but returns the VIEW itself for float32 — so a
    uint8-only check would pass a genuinely aliasing implementation."""
    for dt in (np.uint8, np.float32):
        for shape in ((4, 5, 1), (4, 5, 3), (4, 5)):
            a = np.arange(int(np.prod(shape)), dtype=dt).reshape(shape)
            before = a.copy()
            out = _bf_gray_f32(a)
            assert not np.shares_memory(out, a), (dt, shape)
            out[:] = 0
            assert np.array_equal(a, before), (dt, shape)


# --- the float32-accumulator intent: exactly ONE (H, W) buffer ----------------------------------

def test_bf_gray_f32_allocates_only_one_hw_float32_buffer():
    """The load-path comment protects a memory property, not just a dtype: the channel mean must be
    accumulated in ONE (H, W) float32 buffer. The obvious "simplification" —
    `img.astype(np.float32).mean(axis=-1)` — materialises a full (H, W, C) float32 intermediate,
    which on the real 828 Mpx RGB mosaic is ~10 GB. numpy registers its data allocations with
    tracemalloc, so peak traced memory measures this directly: the chained form peaks at 1.00x one
    output buffer (each uint8 channel is cast through the ufunc's small internal buffer), while the
    astype-first form peaks at 4.01x. A 1.5x ceiling separates them with a wide margin.

    Measured through ``traced_peak``, not a bare ``tracemalloc.start()``, because the peak is per
    PROCESS: read absolutely, this — the tightest memory bound in the repo, 1.5 x 1.68 MB — failed
    on any run where something else was tracing, and blamed production code for it ("peaked at
    46.13x one (H, W) float32 buffer" with 64 MB outstanding elsewhere). See raman.core.mem_probe."""
    a = np.zeros((600, 700, 3), dtype=np.uint8)
    one_buffer = 600 * 700 * 4                       # one (H, W) float32
    with traced_peak() as probe:
        out = _bf_gray_f32(a)
    assert out.nbytes == one_buffer
    assert probe.peak < 1.5 * one_buffer, (
        f"peaked at {probe.peak / one_buffer:.2f}x one (H, W) float32 buffer — a full (H, W, C) "
        f"float32 intermediate was materialised (that is ~10 GB on the real 828 Mpx mosaic)")


# --- generality: C is not hardcoded to 3 --------------------------------------------------------

def test_bf_gray_f32_averages_every_channel_not_just_three():
    """A hardcoded 3-channel chain would silently DROP the 4th channel of an RGBA tiff and still
    return a plausible-looking image. Distinct per-channel values, so a dropped channel changes the
    answer (equal channels would hide the wrong binding)."""
    for c in (1, 2, 3, 4, 5):
        img = np.zeros((2, 2, c), dtype=np.uint16)
        img[..., :] = np.arange(1, c + 1) * 10       # 10, 20, 30, ... per channel
        expected = float(np.arange(1, c + 1).sum() * 10) / c
        out = _bf_gray_f32(img)
        assert out.shape == (2, 2), c
        assert np.array_equal(out, np.full((2, 2), expected, dtype=np.float32)), c


def test_bf_gray_f32_passes_2d_input_through_as_a_plain_cast():
    """Every current session's brightfield is already 2-D uint16 (13294x14375); only the older
    stitched mosaics are RGB. The 2-D branch must stay a pure dtype cast — no divide."""
    a = np.array([[1, 2, 3], [65535, 0, 7]], dtype=np.uint16)
    out = _bf_gray_f32(a)
    assert out.dtype == np.float32 and out.shape == a.shape
    assert np.array_equal(out, a.astype(np.float32))


def test_bf_gray_f32_accepts_a_non_array_input():
    """`_imread` returns an ndarray, but the helper is the module's general BF collapse; a list of
    rows must not crash on `.ndim`."""
    out = _bf_gray_f32([[[2, 4, 6], [1, 1, 1]]])
    assert out.dtype == np.float32
    assert np.array_equal(out, np.array([[4.0, 1.0]], dtype=np.float32))


def test_bf_gray_f32_empty_channel_axis_behaves_like_the_reference():
    a = np.zeros((3, 4, 0), dtype=np.uint8)
    with np.errstate(invalid="ignore"):
        with pytest.warns(RuntimeWarning):           # numpy's own "mean of empty slice"
            ref = _reference(a)
        with pytest.warns(RuntimeWarning):
            out = _bf_gray_f32(a)
    assert out.shape == ref.shape == (3, 4)
    assert np.array_equal(np.isnan(out), np.isnan(ref))


# --- speed: the reason any of this changed ------------------------------------------------------

def test_bf_gray_f32_is_fast_on_a_channels_last_image():
    """Speed GUARD. The predictor is the reduced axis being the FASTEST-VARYING one
    (`strides[-1] == itemsize`), NOT non-contiguity — the array below is fully C-contiguous and the
    axis=-1 reduction is still ~3.4x slower. Measured 3.0-3.8x across 512..3072 px squares, so a 2x
    floor is a wide margin; both sides are min-of-3 after a warm-up on the SAME machine, so only the
    ratio matters and machine load cancels out."""
    import time
    img = np.random.default_rng(0).integers(0, 256, (1024, 1024, 3), dtype=np.uint8)
    assert img.flags["C_CONTIGUOUS"] and img.strides[-1] == img.itemsize

    def _best(fn):
        fn(); fn()                                   # warm up: page-fault the input first
        ts = []
        for _ in range(3):
            t0 = time.perf_counter(); fn(); ts.append(time.perf_counter() - t0)
        return min(ts)

    naive = _best(lambda: _reference(img))
    fast = _best(lambda: _bf_gray_f32(img))
    assert fast < 0.5 * naive, (
        f"the channel mean took {fast * 1000:.1f} ms vs the axis=-1 reduction's {naive * 1000:.1f} "
        f"ms — the chained accumulation is no longer being used")


# --- wiring: the BF load path actually calls it -------------------------------------------------

def test_read_bf_arrays_uses_the_helper_not_a_raw_axis_minus_one_mean():
    """The helper is only worth anything if the load path calls it. A source guard, because
    _read_bf_arrays needs a real file and a TargetingWindow to exercise directly."""
    src = open(os.path.join(_HERE, "targeting_display.py"), encoding="utf-8").read()
    body = src.split("def _read_bf_arrays", 1)[1].split("def _mk_color_btn", 1)[0]
    code = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith("#"))
    assert "_bf_gray_f32(img)" in code
    assert "mean(axis=-1" not in code                # the slow formulation must be gone
