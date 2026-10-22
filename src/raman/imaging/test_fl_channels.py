import os, sys
import numpy as np
import tifffile
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from raman.imaging import fl_channels as fl


def test_load_fl_stack_multichannel(tmp_path):
    arr = np.arange(3 * 8 * 8, dtype=np.uint16).reshape(3, 8, 8)
    p = tmp_path / "fl.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (3, 8, 8)
    assert np.array_equal(out, arr)


def test_load_fl_stack_single_plane(tmp_path):
    arr = np.ones((8, 8), dtype=np.uint16)
    p = tmp_path / "one.tif"
    tifffile.imwrite(str(p), arr)
    out = fl.load_fl_stack(p)
    assert out.shape == (8, 8)


def test_as_channel_stack_channels_first():
    arr = np.zeros((3, 10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_channels_last():
    arr = np.zeros((10, 12, 3))          # channels-last
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (3, 10, 12)


def test_as_channel_stack_2d():
    arr = np.zeros((10, 12))
    out = fl.as_channel_stack(arr, (10, 12))
    assert out.shape == (1, 10, 12)


def test_validate_fl_dims_ok():
    fl.validate_fl_dims(np.zeros((3, 10, 12)), (10, 12))   # no raise


def test_validate_fl_dims_mismatch():
    with pytest.raises(ValueError) as e:
        fl.validate_fl_dims(np.zeros((3, 15, 15)), (20, 20))
    assert "15 x 15 px" in str(e.value) and "20 x 20 px" in str(e.value)    # the real sizes (2026-10-21)


def test_rotate_stack_90_swaps_hw():
    arr = np.zeros((2, 10, 12))
    out = fl.rotate_stack(arr, 1)
    assert out.shape == (2, 12, 10)      # 90 deg swaps H/W, channels preserved


def test_rotate_stack_360_identity():
    arr = np.arange(2 * 4 * 5).reshape(2, 4, 5)
    assert np.array_equal(fl.rotate_stack(arr, 4), arr)


def test_rotate_stack_per_plane_correct():
    plane = np.array([[1, 2], [3, 4]])
    arr = np.stack([plane, plane * 10])           # (2, 2, 2)
    out = fl.rotate_stack(arr, 1)                  # CCW 90
    assert np.array_equal(out[0], np.rot90(plane, 1))


def test_cell_mean_intensity_uniform():
    img = np.full((20, 20), 50.0)
    outline = [[5, 5], [12, 5], [12, 12], [5, 12]]
    assert fl.cell_mean_intensity(outline, img) == 50.0


def test_cell_mean_intensity_picks_inside_pixels():
    img = np.zeros((20, 20), dtype=float)
    img[6:10, 6:10] = 100.0                      # a 4x4 block of 100
    outline = [[5.5, 5.5], [9.5, 5.5], [9.5, 9.5], [5.5, 9.5]]  # encloses 6..9
    m = fl.cell_mean_intensity(outline, img)
    assert m == 100.0


def test_compute_cell_readouts_maps_by_id():
    img = np.full((20, 20), 7.0)
    cells = [
        {"id": 1, "outline": [[2, 2], [6, 2], [6, 6], [2, 6]]},
        {"id": 2, "outline": [[10, 10], [14, 10], [14, 14], [10, 14]]},
        {"id": 3},                                # no outline -> skipped
    ]
    out = fl.compute_cell_readouts(cells, img)
    assert out == {1: 7.0, 2: 7.0}


def test_assign_groups_one_threshold():
    readouts = {1: 10.0, 2: 30.0, 3: 20.0, 4: None, 5: float("nan")}
    out = fl.assign_groups(readouts, [20.0])
    assert out[1] == 0          # 10 <= 20 -> group 0
    assert out[2] == 1          # 30 > 20  -> group 1
    assert out[3] == 0          # 20 <= 20 -> group 0 (boundary goes low)
    assert out[4] is None and out[5] is None


def test_assign_groups_two_thresholds_grayzone():
    readouts = {1: 5.0, 2: 50.0, 3: 150.0}
    out = fl.assign_groups(readouts, [20.0, 100.0])   # neg / uncertain / pos
    assert out[1] == 0          # 5   -> negative
    assert out[2] == 1          # 50  -> uncertain (between 20 and 100)
    assert out[3] == 2          # 150 -> positive
    # thresholds need not be pre-sorted
    assert fl.assign_groups({9: 50.0}, [100.0, 20.0])[9] == 1


def test_resolve_gates_grayzone_target_positive_only():
    cells = [
        {"id": 1, "fl": {"viab": 5.0}},    # negative -> 'alive'
        {"id": 2, "fl": {"viab": 50.0}},   # uncertain
        {"id": 3, "fl": {"viab": 150.0}},  # positive -> 'dead'
        {"id": 4, "fl": {}},               # no readout
    ]
    gates = {"viab": {"thresholds": [20.0, 100.0], "groups": [
        {"name": "alive", "exclude": False, "target": True},
        {"name": "uncertain", "exclude": True, "target": False},
        {"name": "dead", "exclude": False, "target": True},
    ]}}
    excluded, targets = fl.resolve_gates(cells, gates)
    assert excluded == {2}                                # uncertain dropped
    assert targets == {"viab:alive": [1], "viab:dead": [3]}


def test_resolve_gates_binary_still_works():
    cells = [{"id": 1, "fl": {"v": 1.0}}, {"id": 2, "fl": {"v": 9.0}}]
    gates = {"v": {"thresholds": [5.0], "groups": [
        {"name": "lo", "exclude": True, "target": False},
        {"name": "hi", "exclude": False, "target": True},
    ]}}
    excluded, targets = fl.resolve_gates(cells, gates)
    assert excluded == {1}
    assert targets == {"v:hi": [2]}


# ---- cap_gate_targets (top-N per gate, "extremes of FL") -------------------

def _cells_ch0(pairs):
    """pairs: list of (id, fl_value|None) -> cell dicts on channel 'ch0'."""
    return [{"id": i, "fl": ({"ch0": v} if v is not None else {})}
            for i, v in pairs]


def _gates_ch0(t, neg_limit=0, pos_limit=0):
    return {"ch0": {"thresholds": [t], "groups": [
        {"name": "negative", "exclude": False, "target": True, "limit": neg_limit},
        {"name": "positive", "exclude": False, "target": True, "limit": pos_limit},
    ]}}


def test_cap_positive_keeps_highest_fl():
    cells = _cells_ch0([(1, 100), (2, 90), (3, 80), (4, 5), (5, 4)])
    gates = _gates_ch0(t=50, pos_limit=2)
    _, targets = fl.resolve_gates(cells, gates)
    capped = fl.cap_gate_targets(cells, gates, targets)
    assert capped["ch0:positive"] == [1, 2]            # two highest-FL positives
    assert set(capped["ch0:negative"]) == {4, 5}       # negatives uncapped


def test_cap_negative_keeps_lowest_fl():
    cells = _cells_ch0([(1, 100), (2, 90), (3, 10), (4, 20), (5, 30)])
    gates = _gates_ch0(t=50, neg_limit=2)
    _, targets = fl.resolve_gates(cells, gates)
    capped = fl.cap_gate_targets(cells, gates, targets)
    assert capped["ch0:negative"] == [3, 4]            # two lowest-FL negatives
    assert set(capped["ch0:positive"]) == {1, 2}


def test_cap_zero_or_absent_returns_all():
    cells = _cells_ch0([(1, 100), (2, 90), (3, 10)])
    gates = _gates_ch0(t=50, pos_limit=0)            # 0 = no cap
    _, targets = fl.resolve_gates(cells, gates)
    assert set(fl.cap_gate_targets(cells, gates, targets)["ch0:positive"]) == {1, 2}
    for g in gates["ch0"]["groups"]:                 # a missing 'limit' key = no cap
        g.pop("limit", None)
    assert set(fl.cap_gate_targets(cells, gates, targets)["ch0:positive"]) == {1, 2}


def test_cap_larger_than_group_returns_all():
    cells = _cells_ch0([(1, 100), (2, 90)])
    gates = _gates_ch0(t=50, pos_limit=10)
    _, targets = fl.resolve_gates(cells, gates)
    assert set(fl.cap_gate_targets(cells, gates, targets)["ch0:positive"]) == {1, 2}


def test_cap_missing_fl_not_preferentially_kept():
    # A NaN/missing-FL id must never be kept over a real high-FL id when capping.
    cells = _cells_ch0([(1, 100), (2, 90), (3, None)])
    gates = _gates_ch0(t=50, pos_limit=2)
    targets = {"ch0:positive": [1, 2, 3]}            # id 3 forced in
    capped = fl.cap_gate_targets(cells, gates, targets)
    assert capped["ch0:positive"] == [1, 2]          # id 3 (no FL) dropped


def test_gate_rank_direction_matches_cap():
    gates = _gates_ch0(t=50)
    assert fl.gate_rank_direction(gates, "ch0:negative") == "lowest"   # below line
    assert fl.gate_rank_direction(gates, "ch0:positive") == "highest"  # above line
    assert fl.gate_rank_direction(gates, "ch0:missing") == "highest"   # safe default


# ---- per-image flat-field correction --------------------------------------

def _gradient_scene():
    """Image with a multiplicative left->right gradient plus 6 'cells' of one
    true intensity scattered across the field. Returns img, cell_mask, cells."""
    H, W = 240, 360
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    g = 1.0 + 0.8 * (xx / (W - 1))          # gain field 1.0 (left) -> 1.8 (right)
    off = 150.0
    img = 1000.0 * g + off                  # background rides the gradient
    cell_mask = np.zeros((H, W), bool); cells = []
    for k, (cy, cx) in enumerate(
            [(60, 40), (60, 180), (60, 320), (180, 40), (180, 180), (180, 320)], 1):
        sl = (slice(cy - 12, cy + 12), slice(cx - 12, cx + 12))
        img[sl] = 6000.0 * g[sl] + off      # same TRUE cell intensity everywhere
        cell_mask[sl] = True
        cells.append({"id": k, "x": float(cx), "y": float(cy),
                      "outline": [[cx-12, cy-12], [cx+12, cy-12],
                                  [cx+12, cy+12], [cx-12, cy+12]]})
    return img, cell_mask, cells


def _cv(d):
    v = np.array([x for x in d.values()], dtype=float)
    return float(v.std() / v.mean())


def test_flatfield_polynomial_flattens_cell_readouts():
    img, mask, cells = _gradient_scene()
    raw = fl.compute_cell_readouts(cells, img)
    assert _cv(raw) > 0.15                                   # raw shows the gradient
    model = fl.estimate_flatfield(img, cell_mask=mask, method="polynomial",
                                  order=2, grid=12, stride=1)
    assert model["ok"] and model["method"] == "polynomial"
    corr = fl.correct_readouts(raw, cells, model, img.shape[:2])
    assert _cv(corr) < 0.03                                  # corrected ~uniform
    assert _cv(corr) < _cv(raw) * 0.3                        # big improvement


def test_flatfield_local_flattens_cell_readouts():
    img, mask, cells = _gradient_scene()
    raw = fl.compute_cell_readouts(cells, img)
    model = fl.estimate_flatfield(img, cell_mask=mask, method="local",
                                  stride=1, sigma=25)
    assert model["ok"] and model["method"] == "local"
    corr = fl.correct_readouts(raw, cells, model, img.shape[:2])
    assert _cv(corr) < 0.04                                  # local map flattens too
    assert _cv(corr) < _cv(raw) * 0.3


def test_flatfield_robust_without_cell_mask():
    # Even without masking cells, per-tile MEDIAN rejects the cell minority, so
    # the field is still recovered (this is why robust sampling > dense sampling).
    img, _mask, cells = _gradient_scene()
    raw = fl.compute_cell_readouts(cells, img)
    model = fl.estimate_flatfield(img, cell_mask=None, method="polynomial",
                                  order=2, grid=12, stride=1)
    corr = fl.correct_readouts(raw, cells, model, img.shape[:2])
    assert _cv(corr) < 0.06 < _cv(raw)


def test_flatfield_not_ok_passes_through():
    # No fittable background (all one value, tiny) -> model not ok -> readouts kept.
    img = np.zeros((20, 20), np.float32)
    cells = [{"id": 1, "x": 5, "y": 5, "outline": [[3, 3], [7, 3], [7, 7], [3, 7]]}]
    raw = {1: 123.0}
    model = fl.estimate_flatfield(img, method="polynomial", order=2, grid=4, stride=1)
    assert not model["ok"]
    assert fl.correct_readouts(raw, cells, model, img.shape) == {1: 123.0}


def test_collapse_single_stain_max_projection():
    a = np.array([[[1, 9], [3, 4]],
                  [[7, 2], [8, 0]]], dtype=np.uint16)   # (2, 2, 2)
    out = fl.collapse_single_stain(a)
    assert out.shape == (1, 2, 2)
    assert np.array_equal(out[0], np.array([[7, 9], [8, 4]]))   # per-pixel max


def test_collapse_single_stain_rgb_three_planes():
    a = np.arange(3 * 4 * 5, dtype=np.uint16).reshape(3, 4, 5)
    out = fl.collapse_single_stain(a)
    assert out.shape == (1, 4, 5)
    assert np.array_equal(out[0], a.max(axis=0))


def test_collapse_single_stain_grayscale_as_rgb_equal_planes():
    plane = np.array([[5, 10], [15, 20]], dtype=np.uint16)
    a = np.stack([plane, plane, plane])           # R == G == B
    out = fl.collapse_single_stain(a)
    assert out.shape == (1, 2, 2)
    assert np.array_equal(out[0], plane)          # result equals that plane


def test_collapse_single_stain_already_single_passthrough():
    a = np.array([[[3, 4], [5, 6]]], dtype=np.uint16)   # (1, 2, 2)
    out = fl.collapse_single_stain(a)
    assert out.shape == (1, 2, 2)
    assert np.array_equal(out, a)                 # unchanged in value


def test_collapse_single_stain_preserves_dtype():
    for dt in (np.uint8, np.uint16, np.float32):
        a = (np.arange(2 * 3 * 3).reshape(2, 3, 3)).astype(dt)
        out = fl.collapse_single_stain(a)
        assert out.dtype == dt


def test_collapse_single_stain_all_zero():
    a = np.zeros((3, 6, 6), dtype=np.uint16)
    out = fl.collapse_single_stain(a)
    assert out.shape == (1, 6, 6)
    assert np.array_equal(out, np.zeros((1, 6, 6), dtype=np.uint16))


# --- max-projection: equivalence to the old formulation + speed (2026-07-21) ---------------------
# collapse_single_stain used to be a plain `arr.max(axis=0, keepdims=True)`. For the common
# channels-LAST (H, W, N) RGB tiff, as_channel_stack hands it a np.moveaxis VIEW whose plane axis is
# the FASTEST-varying one, and numpy's axis-0 reduction then degrades to an N-element inner loop
# (~8x slower on a real 1 GB stack). The chained np.maximum replacement is the same per-pixel
# SELECTION — no arithmetic accumulation, so no summation order to change — and these guards pin
# that: bit-identity to the old formulation on the awkward inputs, plus the speed that motivated it.

def _axis0_reference(a):
    """The pre-2026-07-21 formulation, kept here as the equivalence oracle."""
    a = np.asarray(a)
    return a.max(axis=0, keepdims=True).astype(a.dtype, copy=False)


def _equivalence_stacks():
    """(label, stack) pairs for the awkward inputs: 1 / 2 / 3 / 4 planes, each real dtype, in BOTH
    memory layouts — C-contiguous channels-first, and the non-contiguous channels-last moveaxis view
    that as_channel_stack actually produces for an RGB tiff."""
    rng = np.random.default_rng(7)
    out = []
    for dt in (np.uint8, np.uint16, np.float32):
        name = np.dtype(dt).name
        for n in (1, 2, 3, 4):
            # Small range over a small grid, so per-pixel TIES between planes are common.
            base = rng.integers(0, 12, size=(n, 6, 5)).astype(dt)
            out.append((f"contig n={n} {name}", base))
            last = np.ascontiguousarray(np.moveaxis(base, 0, 2))     # (H, W, N) as on disk
            out.append((f"moveaxis n={n} {name}", np.moveaxis(last, 2, 0)))
    # dtype extremes and all-planes-equal, which a selection must still reproduce exactly.
    out.append(("uint16 extremes", np.array([[[0, 65535], [65535, 7]],
                                             [[65535, 0], [3, 65535]]], dtype=np.uint16)))
    plane = np.array([[5, 10], [15, 20]], dtype=np.uint16)
    out.append(("equal planes", np.stack([plane, plane, plane])))
    # NON-NATIVE byte order: a big-endian tiff reads back as '>u2'/'>f4'. np.maximum returns a
    # NATIVE-order result, so the projection must restore the input's dtype exactly the way the
    # old .astype(arr.dtype) did — np.array_equal compares by VALUE and would not catch this.
    for dt in (">u2", ">f4"):
        out.append((f"big-endian {dt}",
                    np.arange(3 * 4 * 5).reshape(3, 4, 5).astype(dt)))
    return out


def test_collapse_single_stain_bit_identical_to_axis0_reference():
    for label, a in _equivalence_stacks():
        ref = _axis0_reference(a)
        out = fl.collapse_single_stain(a)
        assert out.shape == ref.shape, label
        assert out.dtype == ref.dtype, label
        assert np.array_equal(out, ref), label            # integer dtypes: NaN impossible
        assert out.flags["C_CONTIGUOUS"] == ref.flags["C_CONTIGUOUS"], label


def test_collapse_single_stain_nan_matches_axis0_reference():
    """Real FL tiffs are uint8/uint16, where NaN cannot occur — but the function accepts float32,
    so pin NaN handling too. `np.maximum` and `np.max` share one inner loop and both PROPAGATE NaN,
    so the old and new formulations must agree on which pixels come out NaN. `np.array_equal` counts
    NaN as unequal, so compare with equal_nan=True AND compare the NaN masks (equal_nan alone would
    also pass if BOTH sides were all-NaN for the wrong reason)."""
    a = np.arange(3 * 4 * 5, dtype=np.float32).reshape(3, 4, 5)
    a[0, 0, 0] = np.nan                       # NaN in the first plane (the chain's seed)
    a[1, 1, 1] = np.nan                       # NaN mid-chain
    a[2, 2, 2] = np.nan                       # NaN in the last plane
    a[:, 3, 3] = np.nan                       # NaN in every plane of one pixel
    for label, arr in (("contig", a),
                       ("moveaxis", np.moveaxis(np.ascontiguousarray(
                           np.moveaxis(a, 0, 2)), 2, 0))):
        ref = _axis0_reference(arr)
        out = fl.collapse_single_stain(arr)
        assert np.array_equal(np.isnan(out), np.isnan(ref)), label
        assert np.array_equal(out, ref, equal_nan=True), label


def test_collapse_single_stain_result_does_not_alias_the_input():
    """`arr.max(...)` always allocated, so the caller could safely mutate the projection (and the
    rotate/validate steps downstream take views OF it). A chained reduction that seeded on arr[0]
    and had nothing to chain would hand back a VIEW of the input instead — check every plane count,
    especially n=1."""
    for n in (1, 2, 3):
        a = np.arange(n * 3 * 4, dtype=np.uint16).reshape(n, 3, 4)
        before = a.copy()
        out = fl.collapse_single_stain(a)
        assert not np.shares_memory(out, a), n
        out[:] = 0
        assert np.array_equal(a, before), n            # input untouched


def test_collapse_single_stain_empty_stack_raises_like_the_reference():
    a = np.zeros((0, 4, 4), dtype=np.uint16)
    with pytest.raises(ValueError):                    # same class as the axis-0 reduction's
        _axis0_reference(a)
    with pytest.raises(ValueError):
        fl.collapse_single_stain(a)


def test_collapse_single_stain_is_fast_on_a_channels_last_view():
    """Speed GUARD: on the channels-last moveaxis view (the real FL layout), the projection must be
    much faster than the axis-0 reduction it replaced. Measured ~11x on a 1024x1024x3 uint16 stack,
    so a 2x floor is a wide margin; both sides are min-of-3 after a warm-up on the SAME machine, so
    only the ratio matters and machine load cancels out."""
    import time
    last = np.random.default_rng(0).integers(0, 4000, (1024, 1024, 3)).astype(np.uint16)
    view = np.moveaxis(last, 2, 0)                     # what as_channel_stack returns
    assert not view.flags["C_CONTIGUOUS"] and view.strides[0] == view.itemsize

    def _best(fn):
        fn(); fn()                                     # warm up: page-fault the input first
        ts = []
        for _ in range(3):
            t0 = time.perf_counter(); fn(); ts.append(time.perf_counter() - t0)
        return min(ts)

    naive = _best(lambda: _axis0_reference(view))
    fast = _best(lambda: fl.collapse_single_stain(view))
    assert fast < 0.5 * naive, (
        f"max projection took {fast*1000:.1f} ms vs the axis-0 reduction's {naive*1000:.1f} ms — "
        "the chained np.maximum formulation is gone or no longer helps.")


# --- WHY the max projection is written the way it is: the input layout (2026-07-21) -------------
# The chained-np.maximum projection above is 7.4x faster than `arr.max(axis=0)` (1842.7 -> 247.4 ms
# on the operator's 1 GB FL tiff) ONLY because of the layout as_channel_stack hands it. Measured on
# an 8000x8000x3 uint16 array, `.max()` over a length-3 axis:
#
#     contiguous channels-FIRST, reduce axis 0   strides (128000000, 16000, 2)    60 ms
#     moveaxis VIEW,             reduce axis 0   strides (         2, 48000, 6)  772 ms
#     contiguous channels-LAST,  reduce axis 2   strides (     48000,     6, 2)  697 ms
#
# The predictor is NOT contiguity — the channels-last array is perfectly C-contiguous and still 12x
# slow. It is whether the REDUCED axis is the FASTEST-VARYING one (stride == itemsize): when it is,
# numpy's inner loop is 3 elements long and cannot vectorise. So the guard below asserts the stride,
# not just the contiguity flag.
#
# The consequence worth pinning: the win exists only for channels-LAST source tiffs (the operator's,
# YXS/planarconfig=1). Fed channels-FIRST data the old code was already fast, and the optimisation
# would silently stop mattering. These two tests make that assumption explicit and checkable, so a
# future "tidy-up" that returns a contiguous COPY from as_channel_stack — which would also blow a
# 1 GB transient — fails loudly here instead of quietly reintroducing the 1.8 s stall.

def _write_channels_last_tiff(tmp_path, a):
    """Write `a` (H, W, 3) as a real interleaved RGB tiff — YXS / planarconfig=1, the layout the
    operator's microscope exports — and read it back through the app's own loader."""
    p = tmp_path / "fl_last.tif"
    tifffile.imwrite(str(p), a, photometric="rgb", planarconfig="contig")
    return fl.load_fl_stack(p)


def test_as_channel_stack_channels_last_reduces_over_the_fastest_varying_axis(tmp_path):
    """LAYOUT GUARD for collapse_single_stain's chained-np.maximum formulation."""
    a = np.random.default_rng(3).integers(0, 4000, (40, 50, 3)).astype(np.uint16)
    raw = _write_channels_last_tiff(tmp_path, a)
    assert raw.shape == (40, 50, 3)                     # tifffile really gave us channels-LAST
    stack = fl.as_channel_stack(raw, (40, 50))

    assert stack.shape == (3, 40, 50)
    # A VIEW, not a copy: a contiguous copy of the real 1 GB tiff would be a 1 GB transient.
    assert np.shares_memory(stack, raw)
    assert not stack.flags["OWNDATA"]
    # THE load-bearing assertion: the plane axis is the fastest-varying one, so an axis-0
    # reduction runs a 3-element inner loop. This is what the chained np.maximum exists to avoid.
    assert stack.strides[0] == stack.itemsize
    assert int(np.argmin(stack.strides)) == 0
    assert not stack.flags["C_CONTIGUOUS"]              # incidental, but true for this input


def test_as_channel_stack_channels_first_keeps_the_plane_axis_slowest(tmp_path):
    """CONTRAST case: channels-FIRST input keeps the plane axis SLOWEST-varying, where the plain
    axis-0 reduction was already fast. Pinned so the layout dependence is visible from the tests
    alone — if the microscope ever exports channels-first, this is the test that says the max
    projection's speedup no longer applies (nothing breaks; it just stops mattering)."""
    a = np.random.default_rng(4).integers(0, 4000, (3, 40, 50)).astype(np.uint16)
    p = tmp_path / "fl_first.tif"
    tifffile.imwrite(str(p), a, photometric="minisblack")
    raw = fl.load_fl_stack(p)
    assert raw.shape == (3, 40, 50)
    stack = fl.as_channel_stack(raw, (40, 50))

    assert stack.shape == (3, 40, 50)
    assert stack.strides[0] == 40 * 50 * stack.itemsize      # plane axis = SLOWEST-varying
    assert int(np.argmax(stack.strides)) == 0
    assert stack.flags["C_CONTIGUOUS"]


def test_collapse_single_stain_bit_identical_through_as_channel_stack_on_both_layouts(tmp_path):
    """End-to-end number pin: load -> as_channel_stack -> collapse must equal a straightforward
    `arr.max(axis=0)` on the SAME pixels, for a channels-last AND a channels-first source tiff.
    The piecewise guards above feed collapse_single_stain a hand-built view; this one pins the
    COMPOSITION the app actually runs, so a future rewrite of either function cannot change a
    single fluorescence number."""
    a = np.random.default_rng(5).integers(0, 3000, (40, 50, 3)).astype(np.uint16)
    # Each plane is the UNIQUE winner in its own columns, so dropping ANY plane changes the
    # result (a "plane 0 always wins" fixture would hide a lost plane entirely).
    sel = (np.arange(50) % 3)[None, :]
    for k in range(3):
        a[..., k] = np.where(sel == k, a[..., k] + 30000, a[..., k])
    expected = a.max(axis=2)[None, ...]     # reference computed on the channels-last source
    for k in range(3):
        assert not np.array_equal(np.delete(a, k, axis=2).max(axis=2)[None, ...], expected), k

    last = fl.as_channel_stack(_write_channels_last_tiff(tmp_path, a), (40, 50))
    p = tmp_path / "fl_first.tif"
    tifffile.imwrite(str(p), np.ascontiguousarray(np.moveaxis(a, 2, 0)),
                     photometric="minisblack")
    first = fl.as_channel_stack(fl.load_fl_stack(p), (40, 50))
    assert last.strides[0] == last.itemsize and first.flags["C_CONTIGUOUS"]   # distinct layouts

    for label, stack in (("channels-last", last), ("channels-first", first)):
        out = fl.collapse_single_stain(stack)
        assert out.shape == (1, 40, 50), label
        assert out.dtype == np.uint16, label
        assert np.array_equal(out, expected), label
        assert np.array_equal(out, _axis0_reference(stack)), label


def test_estimate_flatfield_rgb_collapse_is_bit_identical_to_the_axis2_max():
    """`estimate_flatfield` collapses a 3-D image by a per-pixel max over the CHANNEL axis before
    fitting. That axis is the fastest-varying one on a channels-last image — the same hazard as
    above (697 ms vs 73 ms measured on 8000x8000x3) — so it is written as a chained np.maximum too.
    Max is a per-pixel SELECTION, so the collapse is bit-identical to `img.max(axis=2)`: pin that by
    requiring the model fitted from the RGB image to equal the model fitted from the collapsed
    plane. Planes carry DISTINCT gradients so a wrong axis or a dropped plane changes the fit."""
    img, mask, _cells = _gradient_scene()
    img = img.astype(np.float32)                 # estimate_flatfield works in float32 anyway
    H, W = img.shape
    # EVERY plane must be the unique winner somewhere, or dropping one is invisible: carry the
    # signal in a different plane every third column and leave the others dimmer. The per-pixel
    # max still recovers `img` exactly, but no plane is redundant.
    sel = (np.arange(W) % 3)[None, :]
    rgb = np.stack([np.where(sel == k, img, img * 0.25) for k in range(3)],
                   axis=2).astype(np.float32)
    assert np.array_equal(rgb.max(axis=2), img)  # the collapse must recover exactly `img`
    for k in range(3):                           # …and each plane alone is NOT enough
        assert not np.array_equal(np.delete(rgb, k, axis=2).max(axis=2), img), k

    for method in ("polynomial", "local"):
        got = fl.estimate_flatfield(rgb, cell_mask=mask, method=method, order=2,
                                    grid=12, stride=1, sigma=25)
        ref = fl.estimate_flatfield(rgb.max(axis=2), cell_mask=mask, method=method,
                                    order=2, grid=12, stride=1, sigma=25)
        assert got["ok"] and ref["ok"], method
        assert got["offset"] == ref["offset"], method
        assert got["mean"] == ref["mean"], method
        key = "coeffs" if method == "polynomial" else "map"
        assert np.array_equal(got[key], ref[key]), method


def test_estimate_flatfield_single_plane_3d_matches_the_2d_image():
    """The chained collapse seeds on planes 0 and 1, so a DEGENERATE 3-D image with a single plane
    (H, W, 1) needs the n<2 fallback — without it the seed raises IndexError where `img.max(axis=2)`
    used to succeed. Pin that a (H, W, 1) image fits exactly like the plain 2-D one, and that a
    zero-plane image still raises the same way the reduction did."""
    img, mask, _cells = _gradient_scene()
    img = img.astype(np.float32)
    ref = fl.estimate_flatfield(img, cell_mask=mask, method="polynomial",
                                order=2, grid=12, stride=1)
    got = fl.estimate_flatfield(img[..., None], cell_mask=mask, method="polynomial",
                                order=2, grid=12, stride=1)
    assert got["ok"] and ref["ok"]
    assert np.array_equal(got["coeffs"], ref["coeffs"])
    assert got["offset"] == ref["offset"] and got["mean"] == ref["mean"]
    with pytest.raises(ValueError):                    # zero planes: as before the rewrite
        fl.estimate_flatfield(np.zeros((8, 8, 0), np.float32), method="polynomial")


def test_outlines_to_labels_basic():
    cells = [
        {"id": 5, "outline": [[2, 2], [6, 2], [6, 6], [2, 6]]},
        {"id": 9, "outline": [[10, 10], [14, 10], [14, 14], [10, 14]]},
        {"id": 3},                                   # no outline -> skipped
    ]
    lab = fl.outlines_to_labels(cells, (20, 20))
    assert lab.shape == (20, 20)
    assert lab[4, 4] == 5          # inside cell 5
    assert lab[12, 12] == 9        # inside cell 9
    assert lab[0, 0] == 0          # background
    assert (lab == 3).sum() == 0   # cell with no outline never drawn


def test_outlines_to_labels_clips_to_shape():
    # A polygon partly outside the image must not raise and must clip.
    cells = [{"id": 1, "outline": [[-3, -3], [4, -3], [4, 4], [-3, 4]]}]
    lab = fl.outlines_to_labels(cells, (8, 8))
    assert lab.shape == (8, 8)
    assert lab[1, 1] == 1


def _labels_with_matplotlib(cells, shape):
    """``outlines_to_labels`` as it was until 2026-10-22: matplotlib's ``Path.contains_points`` per cell."""
    from matplotlib.path import Path
    h, w = int(shape[0]), int(shape[1])
    labels = np.zeros((h, w), dtype=np.int32)
    for c in cells:
        poly, cid = c.get("outline"), c.get("id")
        if not poly or cid is None:
            continue
        poly = np.asarray(poly, dtype=float)
        x0, x1 = max(0, int(np.floor(poly[:, 0].min()))), min(w, int(np.ceil(poly[:, 0].max())) + 1)
        y0, y1 = max(0, int(np.floor(poly[:, 1].min()))), min(h, int(np.ceil(poly[:, 1].max())) + 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        inside = Path(poly).contains_points(np.column_stack([xs.ravel(), ys.ravel()])).reshape(ys.shape)
        labels[y0:y1, x0:x1][inside] = int(cid)
    return labels


def _hostile_outlines(rng):
    """Outlines that put vertices and edges exactly on pixel centres and rows: integer and half-integer rings
    (find_contours'), random floats, horizontal and vertical runs, self-intersecting stars, rings closed on their
    first vertex, repeated vertices, slivers, too few vertices, and outlines cut by the image's edges."""
    out = []
    for k in range(240):
        cx, cy = rng.uniform(-10, 130, 2)
        n = int(rng.integers(1, 40))
        kind = k % 6
        if kind == 0:                                        # integer vertices: on pixel centres
            pts = np.round(rng.normal(0, 9, (n, 2))) + np.round([cx, cy])
        elif kind == 1:                                      # half-pixel vertices, as find_contours gives
            pts = np.round(rng.normal(0, 9, (n, 2)) * 2) / 2 + np.round([cx, cy])
        elif kind == 2:                                      # a ring, closed on its first vertex
            t = np.sort(rng.uniform(0, 2 * np.pi, n))
            r = rng.uniform(3, 15)
            pts = np.c_[cx + r * np.cos(t), cy + r * np.sin(t)]
            pts = np.vstack([pts, pts[:1]])
        elif kind == 3:                                      # axis-aligned staircase (rows and columns)
            steps = rng.integers(-4, 5, (n, 2))
            steps[::2, 1] = 0
            steps[1::2, 0] = 0
            pts = np.cumsum(steps, axis=0) + np.round([cx, cy])
        elif kind == 4:                                      # a self-intersecting star, repeated vertices
            pts = rng.uniform(-12, 12, (n, 2)) + [cx, cy]
            pts = np.repeat(pts, rng.integers(1, 3, n), axis=0)
        else:                                                # a sliver along a row
            pts = np.array([[cx, cy], [cx + rng.uniform(1, 20), cy], [cx + rng.uniform(0, 20), cy + 0.5]])
        out.append({"id": k + 1, "outline": pts.tolist()})
    return out


def test_outlines_to_labels_is_matplotlibs_own_rule_without_matplotlib():
    """Segment Cells draws the label image on its worker thread, where matplotlib.path has hard-crashed this app
    (notebook 2026-07), so the rule is matplotlib's crossing test written out in numpy — pixel for pixel the
    image matplotlib draws (overlaps included: a later cell overwrites), and no matplotlib in it."""
    import inspect
    cells = _hostile_outlines(np.random.default_rng(11))
    got = fl.outlines_to_labels(cells, (120, 140))
    want = _labels_with_matplotlib(cells, (120, 140))
    assert np.array_equal(got, want), f"{int((got != want).sum())} pixels differ"
    assert len(np.unique(want)) > 150, "control: most outlines drew something"
    src = inspect.getsource(fl.outlines_to_labels) + inspect.getsource(fl._polygon_contains_pixels)
    assert "import matplotlib" not in src and "from matplotlib" not in src, "matplotlib is imported"


def test_outlines_to_labels_asks_stop_before_each_cell_and_gives_none_once_told():
    """Segment Cells draws the label image on its worker, where Cancel must be answered (2026-10-22)."""
    cells = [{"id": 5, "outline": [[2, 2], [6, 2], [6, 6], [2, 6]]},
             {"id": 9, "outline": [[10, 10], [14, 10], [14, 14], [10, 14]]}]
    asked = []
    lab = fl.outlines_to_labels(cells, (20, 20), stop=lambda: asked.append(1) and False)
    assert len(asked) == 2 and np.array_equal(lab, fl.outlines_to_labels(cells, (20, 20)))
    assert fl.outlines_to_labels(cells, (20, 20), stop=lambda: len(asked) > 2 or asked.append(1)) is None


def test_cells_in_polygon_inside_and_touching():
    poly = [[0, 0], [10, 0], [10, 10], [0, 10]]                # square 0..10
    cells = [
        {"id": 1, "x": 5, "y": 5, "outline": [[4, 4], [6, 4], [6, 6], [4, 6]]},
        {"id": 2, "x": 9, "y": 9, "outline": [[8, 8], [12, 8], [12, 12], [8, 12]]},
        {"id": 3, "x": 50, "y": 50,
         "outline": [[48, 48], [52, 48], [52, 52], [48, 52]]},   # far away
        {"id": 4, "x": 5, "y": 5},                               # no outline
    ]
    got = fl.cells_in_polygon(cells, poly)
    assert 1 in got and 2 in got and 4 in got
    assert 3 not in got


def test_cells_in_polygon_box_inside_big_cell():
    # A small polygon drawn entirely inside a large cell still selects it.
    poly = [[4, 4], [6, 4], [6, 6], [4, 6]]
    cells = [{"id": 7, "x": 10, "y": 10,
              "outline": [[0, 0], [20, 0], [20, 20], [0, 20]]}]
    assert fl.cells_in_polygon(cells, poly) == {7}


def test_cells_in_polygon_degenerate():
    assert fl.cells_in_polygon([{"id": 1, "x": 1, "y": 1}], [[0, 0], [1, 1]]) == set()


# ---- stable channel id: normalizer + key-agnostic invariant + migration ----

def test_cid_normalizes_to_decimal_string():
    assert fl.cid(0) == "0" and fl.cid(3) == "3"
    assert fl.cid("2") == "2"          # idempotent on an already-id string
    assert fl.cid(1.0) == "1"          # tolerate float index


def test_resolve_and_cap_are_key_agnostic_under_id_keys():
    # Same scenario as the name-keyed cap test, but gates + c["fl"] keyed by id "0".
    cells = [{"id": i, "fl": ({"0": v} if v is not None else {})}
             for i, v in [(1, 100), (2, 90), (3, 80), (4, 5), (5, 4)]]
    gates = {"0": {"thresholds": [50], "groups": [
        {"name": "negative", "exclude": False, "target": True, "limit": 0},
        {"name": "positive", "exclude": False, "target": True, "limit": 2}]}}
    _, targets = fl.resolve_gates(cells, gates)
    capped = fl.cap_gate_targets(cells, gates, targets)
    assert capped["0:positive"] == [1, 2]              # id label, top-2 highest
    assert fl.gate_rank_direction(gates, "0:positive") == "highest"
    assert fl.gate_rank_direction(gates, "0:negative") == "lowest"


def test_migrate_fl_identity_exact_name_match():
    out = fl.migrate_fl_identity({"DAPI": 1.0, "GFP": 2.0}, ["DAPI", "GFP"])
    assert out == {"0": 1.0, "1": 2.0}


def test_migrate_fl_identity_ch_fallback_and_already_id():
    assert fl.migrate_fl_identity({"ch0": 5.0}, [""]) == {"0": 5.0}    # blank name -> chN fallback
    assert fl.migrate_fl_identity({"1": 9.0}, ["a", "b"]) == {"1": 9.0}  # already id, idempotent


def test_migrate_fl_identity_single_channel_recovers_renamed():
    # Herb's real case: readouts/gate keyed "Live/Dead", channel later renamed "Live&Dead".
    out = fl.migrate_fl_identity({"Live/Dead": 42.0}, ["Live&Dead"])
    assert out == {"0": 42.0}                          # single-channel fallback recovers it


def test_migrate_fl_identity_unmappable_multi_channel_reports():
    # 2 channels, a stale key matching neither name nor chN -> reported, not silently kept.
    out, unmapped = fl.migrate_fl_identity(
        {"StaleName": 7.0, "GFP": 8.0}, ["DAPI", "GFP"], report=True)
    assert out == {"1": 8.0}                            # GFP -> index 1
    assert unmapped == ["StaleName"]                    # surfaced to caller for a GUI warning


def test_migrate_fl_identity_gates_shape_roundtrips():
    gates = {"Live/Dead": {"thresholds": [22873.9],
                           "groups": [{"name": "negative", "exclude": False, "target": False}]}}
    out = fl.migrate_fl_identity(gates, ["Live&Dead"])
    assert list(out.keys()) == ["0"]
    assert out["0"]["thresholds"] == [22873.9]         # values untouched


def test_pick_blank_pixels_even_avoids_cells_and_edges():
    from raman.targeting.targeting import pick_blank_pixels
    labels = np.zeros((100, 100), dtype=int)
    labels[40:60, 40:60] = 1                           # a central cell block
    roi = np.ones((100, 100), dtype=bool)
    pts = pick_blank_pixels(labels, roi, 9, edge_margin_px=10)
    assert len(pts) >= 4
    for x, y in pts:
        assert labels[int(y), int(x)] == 0            # never inside a cell
        assert 10 <= x <= 89 and 10 <= y <= 89        # off the border (margin 10)
    assert len(set(pts)) == len(pts)                  # distinct
    xs = [x for x, y in pts]; ys = [y for x, y in pts]
    assert (max(xs) - min(xs)) > 30 and (max(ys) - min(ys)) > 30   # spread, not clustered
    assert pick_blank_pixels(labels, roi, 0) == []
    # a fully cell-covered ROI yields no blanks
    assert pick_blank_pixels(np.ones((20, 20), int),
                             np.ones((20, 20), bool), 5) == []


# ---- unique_channel_names: no silent FL channel drop on duplicate display names ----

def test_unique_channel_names_no_collision():
    out = fl.unique_channel_names(["0", "1"], {"0": "DAPI", "1": "GFP"})
    assert out == {"0": "DAPI", "1": "GFP"}


def test_unique_channel_names_disambiguates_duplicates():
    # two channels sharing a name: the later one (cid order) is suffixed, NEITHER dropped.
    out = fl.unique_channel_names(["0", "1", "2"],
                                  {"0": "Live/Dead", "1": "GFP", "2": "Live/Dead"})
    assert out["0"] == "Live/Dead"
    assert out["2"] == "Live/Dead (2)"          # disambiguated, not overwritten
    assert out["1"] == "GFP"
    assert len(set(out.values())) == 3          # all unique -> safe as art["fl"] keys (no data loss)


def test_unique_channel_names_avoids_suffix_collision():
    # a raw name already shaped like the suffix must not double-collide
    out = fl.unique_channel_names(["0", "1", "2"],
                                  {"0": "X", "1": "X (2)", "2": "X"})
    assert len(set(out.values())) == 3
    assert out["0"] == "X" and out["1"] == "X (2)"
    assert out["2"] not in ("X", "X (2)")       # bumped past the already-taken "X (2)"


def test_unique_channel_names_missing_name_falls_back_to_cid():
    out = fl.unique_channel_names(["0", "5"], {"0": "DAPI"})   # cid 5 has no name
    assert out["0"] == "DAPI" and out["5"] == "5"


# ---- cells_content_token: content-hash cache signature (no stale Explore/Results panel) ----

def test_cells_content_token_detects_swap_and_readout_change():
    a = [{"id": 1, "fl": {"0": 10.0}}, {"id": 2, "fl": {"0": 20.0}}]
    t0 = fl.cells_content_token(a)
    assert fl.cells_content_token([dict(c) for c in a]) == t0        # same content -> same token
    # swap cell 2 -> cell 3 (SAME count + SAME channel set — the old count-based token missed this)
    assert fl.cells_content_token(
        [{"id": 1, "fl": {"0": 10.0}}, {"id": 3, "fl": {"0": 20.0}}]) != t0
    # recompute a readout VALUE (same ids/count/channels)
    assert fl.cells_content_token(
        [{"id": 1, "fl": {"0": 10.0}}, {"id": 2, "fl": {"0": 99.0}}]) != t0
    # fewer cells (an exclusion)
    assert fl.cells_content_token(a[:1]) != t0


def test_cells_content_token_deterministic_and_channel_sensitive():
    a = [{"id": 1, "fl": {"0": 1.0, "1": 2.0}}]
    assert fl.cells_content_token(a) == fl.cells_content_token(a)    # deterministic
    assert fl.cells_content_token([{"id": 1, "fl": {"0": 1.0}}]) != fl.cells_content_token(a)
    assert fl.cells_content_token([]).startswith("cells:0:")         # empty ok


# ---- compute_readouts_dual: raw + active + flat-field provenance (NEVER discard raw) --------
def _square_cell(cid, x0, y0, s=6):
    return {"id": cid, "x": x0 + s / 2.0, "y": y0 + s / 2.0,   # centroid: correct_readouts needs x/y
            "outline": [[x0, y0], [x0 + s, y0], [x0 + s, y0 + s], [x0, y0 + s]]}


def _cmask_for(cells, shape):
    m = np.zeros(shape, bool)
    for c in cells:
        o = np.asarray(c["outline"], int)
        m[o[:, 1].min():o[:, 1].max() + 1, o[:, 0].min():o[:, 0].max() + 1] = True
    return m


def test_readouts_dual_no_flatfield_keeps_raw_as_active():
    img = np.full((60, 60), 100.0); img[:, 30:] = 200.0
    cells = [_square_cell(1, 5, 5), _square_cell(2, 40, 40)]
    raw, active, prov = fl.compute_readouts_dual(cells, img, flatfield_on=False)
    assert prov["applied"] is False and prov["method"] is None
    assert active == raw                                    # no modification
    assert raw[1] == pytest.approx(fl.cell_mean_intensity(cells[0]["outline"], img))


def test_readouts_dual_flatfield_preserves_raw_and_corrects_active():
    # a horizontal ramp, big enough that estimate_flatfield's strided (x4) polynomial grid
    # has >=50 px/tile -> it fits the ramp as a plane -> a genuinely non-flat correction.
    img = 100.0 + np.tile(np.arange(800.0), (800, 1))      # dim left, bright right
    cells = [_square_cell(1, 40, 400), _square_cell(2, 750, 400)]
    cmask = _cmask_for(cells, img.shape)
    raw, active, prov = fl.compute_readouts_dual(
        cells, img, flatfield_on=True, cell_mask=cmask, method="polynomial")
    assert prov["applied"] is True and prov["method"] == "polynomial"
    # RAW is the untouched outline mean (never discarded)
    for c in cells:
        assert raw[c["id"]] == pytest.approx(fl.cell_mean_intensity(c["outline"], img))
    # ACTIVE equals the independently-computed corrected readouts
    model = fl.estimate_flatfield(img, cell_mask=cmask, method="polynomial")
    expected = fl.correct_readouts(raw, cells, model, img.shape[:2])
    for cid in raw:
        assert active[cid] == pytest.approx(expected[cid])
    assert raw != active                                    # the correction actually did something


def test_readouts_dual_flatfield_no_background_falls_back_to_raw():
    img = np.full((20, 20), 50.0)
    cells = [_square_cell(1, 2, 2, s=3)]
    cmask = np.ones((20, 20), bool)                         # no background -> model not ok
    raw, active, prov = fl.compute_readouts_dual(
        cells, img, flatfield_on=True, cell_mask=cmask)
    assert prov["applied"] is False                         # correction could not be applied
    assert active == raw                                    # raw preserved as the active value


# --- blanks must honour the configured minimum clearance from cells ---------- #

def test_pick_blank_pixels_honours_a_minimum_clearance_from_cells():
    """`blank_min_distance_um` was read only by the CLI; the GUI auto-pick ignored it, and
    26 of Session 23's 40 blanks sat inside the configured 30 µm (closest 10.9 µm)."""
    import numpy as np
    from raman.targeting.targeting import pick_blank_pixels, blank_clearance_px
    labels = np.zeros((120, 120), int)
    labels[50:70, 50:70] = 1                       # one cell in the middle
    roi = np.ones_like(labels, dtype=bool)
    pts = pick_blank_pixels(labels, roi, 9, edge_margin_px=2, min_clearance_px=25.0)
    assert pts, "no blank could be placed at all"
    assert min(blank_clearance_px(pts, labels)) >= 25.0


def test_pick_blank_pixels_returns_fewer_rather_than_a_too_close_substitute():
    """Never relax the clearance silently: an under-cleared blank measures cell, not
    substrate. Returning fewer points is what lets the caller report a shortfall."""
    import numpy as np
    from raman.targeting.targeting import pick_blank_pixels, blank_clearance_px
    labels = np.zeros((60, 60), int)
    labels[10:50, 10:50] = 1                       # cell fills most of the field
    roi = np.ones_like(labels, dtype=bool)
    loose = pick_blank_pixels(labels, roi, 8, edge_margin_px=1)
    tight = pick_blank_pixels(labels, roi, 8, edge_margin_px=1, min_clearance_px=40.0)
    assert len(loose) > len(tight)                 # the control: the loose call fills up
    assert tight == [] or min(blank_clearance_px(tight, labels)) >= 40.0


def test_blank_clearance_px_measures_distance_to_the_nearest_cell():
    import numpy as np
    from raman.targeting.targeting import blank_clearance_px
    labels = np.zeros((40, 40), int)
    labels[20, 20] = 1
    # distinct values, so a swapped x/y binding cannot pass
    assert blank_clearance_px([(20.0, 25.0)], labels) == [5.0]
    assert blank_clearance_px([(28.0, 20.0)], labels) == [8.0]
    assert blank_clearance_px([(999.0, 0.0)], labels) == [0.0]


# --- fl_fits_bf: does this fluorescence tiff belong to this brightfield? ---------------------------
#
# Asked when images are attached to a well, BEFORE anything is recorded. It mirrors as_channel_stack's
# layout reasoning rather than repeating it loosely: an FL fits if removing exactly one axis leaves
# the brightfield's (H, W). Getting this wrong in the permissive direction records a mismatched pair
# whose per-cell readouts sample the wrong pixels; getting it wrong in the strict direction rejects a
# perfectly good channels-first tiff.

def test_fl_fits_bf_accepts_a_two_dimensional_match():
    assert fl.fl_fits_bf((600, 800), (600, 800)) is True


def test_fl_fits_bf_accepts_both_channel_layouts():
    assert fl.fl_fits_bf((600, 800), (600, 800, 3)) is True     # channels last
    assert fl.fl_fits_bf((600, 800), (3, 600, 800)) is True     # channels first


def test_fl_fits_bf_rejects_a_different_field_of_view():
    assert fl.fl_fits_bf((600, 800), (512, 512)) is False
    assert fl.fl_fits_bf((600, 800), (512, 512, 3)) is False


def test_fl_fits_bf_rejects_a_transposed_image():
    """A 800x600 FL against a 600x800 BF is the same pixel count in the wrong orientation — accepting
    it would overlay the image rotated, and every per-cell readout would come from the wrong place."""
    assert fl.fl_fits_bf((600, 800), (800, 600)) is False


def test_fl_fits_bf_rejects_unusable_dimensionality():
    assert fl.fl_fits_bf((600, 800), (600,)) is False
    assert fl.fl_fits_bf((600, 800), (2, 3, 600, 800)) is False


# --- same_field_scale + resample_fl_to_bf: accept a same-field FL at a different resolution ---------
#
# A Keyence "Full Scale" FL comes out 1/3 the brightfield resolution and as RGB, so the exact-size gate
# rejects it even though it is the same field. same_field_scale answers "same field-of-view SHAPE at a
# uniform scale?" by ASPECT ratio, so a 1/3 copy passes while a rotated / differently-shaped FL fails.

def test_same_field_scale_accepts_a_third_resolution_copy():
    # the operator's real 2nd pair: BF 27687x27529, FL 9235x9179x3 -> ~3x, aspect matches
    f = fl.same_field_scale((27687, 27529), (9235, 9179, 3))
    assert f is not None and abs(f - 3.0) < 0.02


def test_same_field_scale_accepts_a_2d_and_a_non_integer_ratio():
    assert abs(fl.same_field_scale((30, 36), (10, 12)) - 3.0) < 1e-6
    assert abs(fl.same_field_scale((600, 800), (400, 533)) - 1.5) < 0.01   # any clean ratio, not just 1/k


def test_same_field_scale_rejects_a_rotated_field():
    # spatial dims swapped (the "use the rotate control" case) -> aspect disagrees -> None
    assert fl.same_field_scale((27687, 27529), (9179, 9235, 3)) is None


def test_same_field_scale_rejects_a_different_field_and_a_thumbnail():
    assert fl.same_field_scale((600, 800), (512, 512)) is None          # wrong aspect ratio
    assert fl.same_field_scale((27687, 27529), (100, 99)) is None       # right aspect but too small (>max_factor)


def test_resample_fl_to_bf_upscales_a_same_field_copy_preserving_channels():
    import numpy as np
    rgb = (np.arange(10 * 12 * 3).reshape(10, 12, 3) % 251).astype(np.uint16)
    out = fl.resample_fl_to_bf(rgb, (30, 36))
    assert out is not None and out.shape == (30, 36, 3) and out.dtype == np.uint16
    # channels-first is preserved in place
    cf = np.moveaxis(rgb, 2, 0)                                          # (3, 10, 12)
    out_cf = fl.resample_fl_to_bf(cf, (30, 36))
    assert out_cf.shape == (3, 30, 36)
    # a 2-D FL upscales too
    assert fl.resample_fl_to_bf(np.zeros((10, 12), np.uint16), (30, 36)).shape == (30, 36)


def test_compute_cell_readouts_offset_shifts_the_sampling():
    """The FL-to-BF alignment offset must move where the readout is SAMPLED, matching the display: the FL
    is drawn shifted by (dx, dy), so the value under a cell at (x, y) is the FL pixel (x - dx, y - dy)."""
    import numpy as np
    img = np.zeros((30, 40), np.float32)
    img[8:22, 20:34] = 100.0                                    # bright block: cols (x) 20-33, rows (y) 8-21
    cell = {"id": 1, "outline": [[5, 10], [14, 10], [14, 19], [5, 19]]}  # a square over dark cols (x) 5-14
    assert fl.compute_cell_readouts([cell], img, offset=(0, 0))[1] == 0.0        # samples the dark region
    got = fl.compute_cell_readouts([cell], img, offset=(-15, 0))[1]              # FL shifted left 15 px
    assert got == 100.0, got                                    # sampling now lands wholly on the bright block


def test_compute_readouts_dual_threads_the_offset():
    import numpy as np
    img = np.zeros((30, 40), np.float32); img[8:22, 20:34] = 100.0
    cell = {"id": 1, "outline": [[5, 10], [14, 10], [14, 19], [5, 19]]}
    raw, active, _prov = fl.compute_readouts_dual([cell], img, flatfield_on=False, offset=(-15, 0))
    assert raw[1] == 100.0 and active[1] == raw[1]             # offset reaches the raw readout


def test_resample_fl_to_bf_returns_none_for_exact_and_for_mismatched():
    import numpy as np
    assert fl.resample_fl_to_bf(np.zeros((30, 36), np.uint16), (30, 36)) is None       # exact — no resample
    assert fl.resample_fl_to_bf(np.zeros((30, 36, 3), np.uint16), (30, 36)) is None    # exact RGB
    assert fl.resample_fl_to_bf(np.zeros((17, 40), np.uint16), (30, 36)) is None       # wrong aspect -> reject


# =================================================================================================
# Capture-scoped flat-field: correcting wells that were imaged in ONE exposure
# =================================================================================================
#
# Imaging N wells in a single exposure makes their fluorescence comparable by construction — same
# lamp, same gain, same instant. But the illumination is NOT uniform across that field, so a well at
# the bright side reads higher than an identical well at the dim side.
#
# The trap is that correcting each cropped well SEPARATELY does not fix this. estimate_flatfield fits
# from whatever image it is handed and flatfield_divisor normalises by that image's own mean, so a
# per-crop correction flattens the gradient WITHIN each well and normalises each to its OWN level —
# leaving the BETWEEN-well difference exactly where it was. Measured below: per-crop is identical to
# no correction at all, to three decimal places. It cannot manufacture or erase a difference by
# itself; it simply fails to remove the illumination one, so a spurious difference survives and a
# real one can stay masked.

def _gradient_capture():
    """A capture whose illumination rises 1x -> 3x left to right, holding two wells of EQUAL true
    intensity: one on the dim side, one on the bright side. Any honest correction must report them
    as equal."""
    H, W = 400, 1600
    field = np.tile(1.0 + 2.0 * (np.arange(W, dtype=np.float64) / (W - 1)), (H, 1))
    parent = field * 100.0                                   # background
    wells, cells = {"A": (100, 500), "B": (1100, 1500)}, {}
    for name, (x0, x1) in wells.items():
        cs = []
        for i, cx in enumerate(np.linspace(x0 + 60, x1 - 60, 6)):
            cy, cxi = H // 2, int(cx)
            cs.append({"id": i + 1, "x": float(cxi), "y": float(cy)})
            parent[cy - 10:cy + 10, cxi - 10:cxi + 10] = 500.0 * field[cy, cxi]
        cells[name] = cs
    return parent, wells, cells


def _raw(cells, img):
    return {c["id"]: float(img[int(c["y"]), int(c["x"])]) for c in cells}


def test_per_crop_flatfield_leaves_the_between_well_difference_uncorrected():
    """The measurement that justifies the whole capture-scoped design. Two wells of EQUAL true
    intensity read 1.91x apart because of where they sit in the field; correcting each crop on its own
    leaves that 1.91x completely intact."""
    parent, wells, cells = _gradient_capture()
    means = {}
    for name, (x0, x1) in wells.items():
        crop = parent[:, x0:x1]
        raw = _raw(cells[name], parent)
        crop_model = fl.estimate_flatfield(crop, method="local")
        crop_cells = [{"id": c["id"], "x": c["x"] - x0, "y": c["y"]} for c in cells[name]]
        corrected = fl.correct_readouts(dict(raw), crop_cells, crop_model, crop.shape[:2])
        means[name] = (np.mean(list(raw.values())), np.mean(list(corrected.values())))

    uncorrected_ratio = means["B"][0] / means["A"][0]
    per_crop_ratio = means["B"][1] / means["A"][1]
    assert uncorrected_ratio > 1.8, f"the synthetic gradient must bite: {uncorrected_ratio}"
    assert abs(per_crop_ratio - uncorrected_ratio) < 0.01, (
        f"per-crop correction changed the between-well ratio ({per_crop_ratio:.3f} vs "
        f"{uncorrected_ratio:.3f}); this test exists because it does NOT")


def test_a_capture_fitted_flatfield_recovers_two_equally_bright_wells():
    """The same two wells, corrected with ONE model fitted on the parent and looked up at
    parent-frame coordinates: the spurious 1.91x collapses toward the true 1.0."""
    parent, wells, cells = _gradient_capture()
    model = fl.estimate_flatfield(parent, method="local")
    assert model["ok"]
    means = {}
    for name in wells:
        raw = _raw(cells[name], parent)
        corrected = fl.correct_readouts(dict(raw), cells[name], model, parent.shape[:2])
        means[name] = np.mean(list(corrected.values()))
    ratio = means["B"] / means["A"]
    assert ratio < 1.25, f"parent-fitted correction left a {ratio:.3f}x spurious difference"


def test_correct_readouts_offsets_the_lookup_by_the_wells_origin():
    """A crop's cells carry WELL coordinates; the capture model is indexed in PARENT coordinates.
    The origin is what bridges them — without it every cell is looked up at the wrong place in the
    illumination field, which is worse than not correcting."""
    parent, wells, cells = _gradient_capture()
    model = fl.estimate_flatfield(parent, method="local")
    x0 = wells["B"][0]
    raw = _raw(cells["B"], parent)
    well_cells = [{"id": c["id"], "x": c["x"] - x0, "y": c["y"]} for c in cells["B"]]

    with_origin = fl.correct_readouts(dict(raw), well_cells, model, parent.shape[:2],
                                      origin=(x0, 0))
    reference = fl.correct_readouts(dict(raw), cells["B"], model, parent.shape[:2])
    for cid in reference:
        assert with_origin[cid] == pytest.approx(reference[cid]), "origin did not restore parent coords"

    without_origin = fl.correct_readouts(dict(raw), well_cells, model, parent.shape[:2])
    assert np.mean(list(without_origin.values())) != pytest.approx(
        np.mean(list(reference.values())), rel=0.05), "omitting the origin should be visibly wrong"


def test_compute_readouts_dual_uses_an_injected_capture_field_instead_of_refitting(monkeypatch):
    """When a capture-scoped field is supplied, the per-image fit must NOT run — refitting on the crop
    is precisely the mistake."""
    fitted = []
    real = fl.estimate_flatfield
    monkeypatch.setattr(fl, "estimate_flatfield",
                        lambda *a, **k: (fitted.append(1), real(*a, **k))[1])
    parent, wells, cells = _gradient_capture()
    model = real(parent, method="local")
    fitted.clear()

    img = parent[:, wells["B"][0]:wells["B"][1]]
    cs = [{"id": c["id"], "x": c["x"] - wells["B"][0], "y": c["y"],
           "outline": None} for c in cells["B"]]
    _raw_out, _active, prov = fl.compute_readouts_dual(
        cs, img, flatfield_on=True,
        field={"model": model, "shape": parent.shape[:2], "origin": (wells["B"][0], 0)})
    assert fitted == [], "a capture-scoped field must not trigger a per-image fit"
    assert prov["applied"] is True
    assert prov.get("scope") == "capture", f"provenance must record the scope: {prov}"


def test_compute_readouts_dual_still_fits_per_image_when_no_field_is_given():
    parent, wells, cells = _gradient_capture()
    cs = [{"id": c["id"], "x": c["x"], "y": c["y"], "outline": None} for c in cells["A"]]
    _raw_out, _active, prov = fl.compute_readouts_dual(cs, parent, flatfield_on=True)
    assert prov["applied"] is True and prov.get("scope") == "image"


# ---- near-same-size files are a different CANVAS, not a different resolution (2026-10-01) -------------

def test_a_near_same_size_fl_is_placed_pixel_for_pixel_not_stretched():
    """The Well A1 40x pair: FL 11600x11535 vs BF 11544x11490 (scaled down 100x here, same proportions
    of difference). Its content is shifted, not scaled, so the file must keep its own pixels: crop the
    extra rows/columns, zero-pad missing ones, top-left anchored."""
    from raman.imaging.fl_channels import canvas_fits_bf, fl_size_fit, resample_fl_to_bf
    bf_hw = (1150, 1149)
    fl = np.arange(1160 * 1153, dtype=np.uint32).reshape(1160, 1153).astype(np.uint16)
    assert canvas_fits_bf(bf_hw, fl.shape) and fl_size_fit(bf_hw, fl.shape) == "canvas"
    out = resample_fl_to_bf(fl, bf_hw)
    assert out.shape == bf_hw and out.dtype == fl.dtype
    np.testing.assert_array_equal(out, fl[:1150, :1149])          # identical pixels, no interpolation
    small = fl[:1140, :1130]                                      # smaller on both axes -> zero pad
    out2 = resample_fl_to_bf(small, bf_hw)
    np.testing.assert_array_equal(out2[:1140, :1130], small)
    assert not out2[1140:].any() and not out2[:, 1130:].any()


def test_a_canvas_fit_keeps_the_channel_layout_and_ignores_aspect_ratio():
    """A canvas difference on ONE axis only changes the aspect ratio by more than same_field_scale's
    tolerance — it is still the same pixels, and must still fit."""
    from raman.imaging.fl_channels import fl_size_fit, resample_fl_to_bf
    bf_hw = (500, 400)
    rgb = np.random.default_rng(0).integers(0, 60000, (508, 400, 3)).astype(np.uint16)   # 1.6% taller
    assert fl_size_fit(bf_hw, rgb.shape) == "canvas"
    out = resample_fl_to_bf(rgb, bf_hw)
    assert out.shape == (500, 400, 3)
    np.testing.assert_array_equal(out, rgb[:500])


def test_a_third_resolution_export_is_still_resampled_and_a_far_size_is_refused():
    from raman.imaging.fl_channels import fl_size_fit, resample_fl_to_bf
    bf_hw = (900, 1200)
    third = np.ones((300, 400), np.uint16)
    assert fl_size_fit(bf_hw, third.shape) == "resampled"
    assert resample_fl_to_bf(third, bf_hw).shape == bf_hw
    assert fl_size_fit(bf_hw, (900, 1300)) is None and resample_fl_to_bf(np.ones((900, 1300)), bf_hw) is None
    assert fl_size_fit(bf_hw, (900, 1200)) == "exact"
