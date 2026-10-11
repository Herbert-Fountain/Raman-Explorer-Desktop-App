import logging as _logging

import pytest

from raman.core import sample_pts_cache as spc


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


def _cell(cid, x=10.0, y=20.0, area=100.0, excluded=False, outline=None):
    return {"id": cid, "x": x, "y": y, "area_px": area,
            "excluded": excluded, "outline": outline}


# ---- seg_signature -------------------------------------------------------

def test_seg_signature_is_order_independent_and_stable():
    a = [_cell(1), _cell(2, x=30.0)]
    assert spc.seg_signature(a) == spc.seg_signature(list(reversed(a)))
    assert spc.seg_signature(a) == spc.seg_signature(a)          # deterministic


def test_seg_signature_changes_on_any_geometry_or_exclusion_edit():
    base = [_cell(1, outline=[(0, 0), (5, 0), (5, 5)])]
    sig0 = spc.seg_signature(base)
    assert spc.seg_signature([_cell(1, x=11.0,
                                    outline=[(0, 0), (5, 0), (5, 5)])]) != sig0  # moved
    assert spc.seg_signature([_cell(1, area=200.0,
                                    outline=[(0, 0), (5, 0), (5, 5)])]) != sig0  # area
    assert spc.seg_signature([_cell(1, excluded=True,
                                    outline=[(0, 0), (5, 0), (5, 5)])]) != sig0  # excl
    assert spc.seg_signature([_cell(1,
                                    outline=[(0, 0), (5, 0), (9, 9)])]) != sig0  # outline
    assert spc.seg_signature([_cell(2,
                                    outline=[(0, 0), (5, 0), (5, 5)])]) != sig0  # id


def test_seg_signature_empty():
    assert spc.seg_signature([]) == spc.seg_signature(None)


def test_seg_signature_stable_across_2_decimal_outline_roundtrip():
    # The session CSV persists outlines rounded to 2 decimals; the signature must be
    # invariant to that rounding, else a save-time sig over raw floats would never
    # equal the restore-time sig over CSV-truncated floats and every persisted cache
    # would be wrongly rejected.
    raw = _cell(1, outline=[(604.4498, 851.7459), (28.5456, 3.14159)])
    csv = _cell(1, outline=[(604.45, 851.75), (28.55, 3.14)])   # what the CSV stores
    assert spc.seg_signature([raw]) == spc.seg_signature([csv])


def test_seg_signature_uses_full_outline_not_just_endpoints():
    # An interior-vertex change (endpoints unchanged) must still change the sig.
    a = _cell(1, outline=[(0, 0), (5, 2), (10, 0)])
    b = _cell(1, outline=[(0, 0), (5, 9), (10, 0)])   # only middle vertex differs
    assert spc.seg_signature([a]) != spc.seg_signature([b])


# ---- cached_points -------------------------------------------------------

def test_cached_points_computes_once_per_cell_and_n():
    calls = []

    def compute(cell, n):
        calls.append((cell["id"], n))
        return [(cell["x"] + n, cell["y"])]

    cache = {}
    c = _cell(1)
    p1 = spc.cached_points(cache, c, 3, compute)
    p2 = spc.cached_points(cache, c, 3, compute)      # hit — no recompute
    assert p1 == p2 == [(13.0, 20.0)]
    assert calls == [(1, 3)]                           # computed exactly once


def test_cached_points_keys_on_n():
    calls = []

    def compute(cell, n):
        calls.append(n)
        return [(float(n), 0.0)]

    cache = {}
    c = _cell(1)
    spc.cached_points(cache, c, 1, compute)
    spc.cached_points(cache, c, 5, compute)
    spc.cached_points(cache, c, 1, compute)            # hit
    assert calls == [1, 5]                              # each N computed once
    assert set(spc._n_layers(cache)) == {1, 5}


def test_cached_points_bypasses_when_no_id():
    calls = []

    def compute(cell, n):
        calls.append(n)
        return [(0.0, 0.0)]

    cache = {}
    c = {"id": None, "x": 1.0, "y": 2.0}
    spc.cached_points(cache, c, 2, compute)
    spc.cached_points(cache, c, 2, compute)
    assert calls == [2, 2]                              # never cached
    assert spc._n_layers(cache) == []                   # no layer stored


def test_cached_points_evicts_oldest_n_layer_beyond_cap():
    def compute(cell, n):
        return [(float(n), 0.0)]

    cache = {}
    c = _cell(1)
    for n in (1, 2, 3):
        spc.cached_points(cache, c, n, compute, max_n=2)
    assert set(spc._n_layers(cache)) == {2, 3}         # N=1 (oldest) evicted
    # ...and the reserved variant entry is never the one evicted: it is not a layer.
    assert spc.VARIANT_KEY in cache


def test_cached_points_eviction_is_lru_not_fifo():
    # Re-viewing an older N must protect it from eviction (LRU), so the layer the
    # user is actively looking at is never the one dropped.
    def compute(cell, n):
        return [(float(n), 0.0)]

    cache = {}
    c = _cell(1)
    spc.cached_points(cache, c, 1, compute, max_n=2)
    spc.cached_points(cache, c, 2, compute, max_n=2)
    spc.cached_points(cache, c, 1, compute, max_n=2)   # touch N=1 → most-recent
    spc.cached_points(cache, c, 3, compute, max_n=2)   # evicts LRU = N=2, not N=1
    assert set(spc._n_layers(cache)) == {1, 3}


# ---- serialize / deserialize round-trip + guard --------------------------

def test_serialize_only_current_n_layer():
    def compute(cell, n):
        return [(float(n), float(cell["id"]))]

    cells = [_cell(1), _cell(2)]
    cache = {}
    for c in cells:
        spc.cached_points(cache, c, 1, compute)
        spc.cached_points(cache, c, 5, compute)
    blob = spc.serialize(cache, current_n=5, cells=cells)
    assert set(blob["n_values"].keys()) == {"5"}       # only current N persisted
    assert blob["sig"] == spc.seg_signature(cells)
    assert blob["n_values"]["5"]["1"] == [[5.0, 1.0]]


def test_serialize_none_when_empty_or_missing_layer():
    assert spc.serialize({}, 5, [_cell(1)]) is None
    assert spc.serialize({1: {1: [(0.0, 0.0)]}}, 5, [_cell(1)]) is None  # no N=5


def test_deserialize_round_trip_when_signature_matches():
    def compute(cell, n):
        return [(float(n), float(cell["id"]))]

    cells = [_cell(1), _cell(2)]
    cache = {}
    for c in cells:
        spc.cached_points(cache, c, 5, compute)
    blob = spc.serialize(cache, 5, cells)
    restored = spc.deserialize(blob, cells)
    assert {k: v for k, v in restored.items() if k != spc.VARIANT_KEY} == {
        5: {1: [(5.0, 1.0)], 2: [(5.0, 2.0)]}}


def test_deserialize_rejects_stale_signature():
    cells = [_cell(1)]
    blob = spc.serialize({5: {1: [(5.0, 1.0)]}}, 5, cells)
    edited = [_cell(1, x=999.0)]                        # segmentation changed
    assert spc.deserialize(blob, edited) == {}


def test_deserialize_handles_missing_or_bad_blob():
    assert spc.deserialize(None, [_cell(1)]) == {}
    assert spc.deserialize({}, [_cell(1)]) == {}
    assert spc.deserialize({"sig": "x", "n_values": None}, [_cell(1)]) == {}


def test_deserialize_logs_and_recomputes_on_corrupt_blob(raman_logs):
    # A blob whose SIGNATURE matches (so it passes the stale-cache early return) but whose stored
    # points are corrupt (non-numeric) — this reaches the broad except, not the sig-mismatch branch.
    cells = [_cell(1)]
    corrupt = {"sig": spc.seg_signature(cells),
               "n_values": {"1": {"1": [["not-a-number", 0.0]]}}}
    assert spc.deserialize(corrupt, cells) == {}          # VALUE unchanged: empty cache → lazy recompute
    assert any("could not deserialize the persisted sample-point cache" in m for m in raman_logs)


def test_cached_points_drops_the_cache_when_the_scale_changes():
    """The sampler converts two PHYSICAL limits into pixels with the µm/px in force — the
    optical separation floor it may relax to, and one laser-spot diameter under the edge
    margin — so a change of pixel size can move a point. At a full-resolution 0.363 µm/px
    frame the spot term is 3.6 px and really does override the 2 px margin rule. The scale
    therefore travels as the cache's ``variant``, and a change drops EVERY layer: keeping
    one would serve geometry computed at the previous scale."""
    seen = []

    def compute(cell, n):
        seen.append(n)
        return [(float(n), 0.0)]

    cache = {}
    c = _cell(1)
    spc.cached_points(cache, c, 5, compute, variant=1.5182)
    spc.cached_points(cache, c, 5, compute, variant=1.5182)      # hit
    assert seen == [5]
    spc.cached_points(cache, c, 5, compute, variant=0.363)       # scale changed -> recompute
    assert seen == [5, 5]
    assert cache[spc.VARIANT_KEY] == 0.363
    assert spc._n_layers(cache) == [5]                           # the old layer is gone, not kept
    spc.cached_points(cache, c, 5, compute, variant=0.363)       # hit again at the new scale
    assert seen == [5, 5]


def test_cached_points_with_no_variant_behaves_as_before():
    """A caller that passes no variant (every pure unit test, and the pre-2026-09-25
    behaviour) must keep getting a plain memo."""
    seen = []

    def compute(cell, n):
        seen.append(n)
        return [(0.0, 0.0)]

    cache = {}
    for _ in range(3):
        spc.cached_points(cache, _cell(1), 4, compute)
    assert seen == [4]


def test_deserialize_rejects_a_blob_written_at_another_scale():
    """A committed well reopened has its registration withdrawn, so the scale in force can
    differ from the one the persisted points were placed at. That blob must be recomputed,
    not reused — the same rule the segmentation signature already enforces."""
    def compute(cell, n):
        return [(float(n), float(cell["id"]))]

    cells = [_cell(1)]
    cache = {}
    spc.cached_points(cache, cells[0], 5, compute, variant=1.5182)
    blob = spc.serialize(cache, 5, cells, variant=1.5182)
    assert blob["variant"] == 1.5182
    assert spc.deserialize(blob, cells, variant=0.363) == {}
    restored = spc.deserialize(blob, cells, variant=1.5182)
    assert restored[5] == {1: [(5.0, 1.0)]}


def test_a_cache_built_under_another_variant_is_not_persisted_under_the_current_one():
    """Review 2026-10-02: the save tagged the blob with the CURRENT variant, whatever the points were built
    under. "Include Points That Fail QC" ticked while the export is blocked re-plans nothing, so the cache
    still held the other QC set — and on reopen it was restored as the new one, and the export wrote one QC
    set under a manifest stating the other. The blob carries the variant the points were BUILT under, and
    nothing is persisted when that is not the current one."""
    def compute(cell, n):
        return [(float(n), float(cell["id"]))]

    cells = [_cell(1)]
    cache = {}
    spc.cached_points(cache, cells[0], 5, compute, variant="ag|failed=0")
    assert spc.serialize(cache, 5, cells, variant="ag|failed=1") is None
    blob = spc.serialize(cache, 5, cells, variant="ag|failed=0")
    assert blob["variant"] == "ag|failed=0"
    assert spc.deserialize(blob, cells, variant="ag|failed=1") == {}
    assert spc.deserialize(blob, cells, variant="ag|failed=0")[5] == {1: [(5.0, 1.0)]}
