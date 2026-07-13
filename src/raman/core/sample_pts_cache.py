"""sample_pts_cache.py — memoize + persist the per-cell Raman sample-point
preview so it isn't recomputed from scratch on every toggle.

Pure logic (no Qt, no I/O) — unit-testable. The napari app owns the cache dict
(kept in its ``_state``) and passes it in; this module only decides what is a
cache hit, what identity a segmentation has, and how the cache serializes.

Cache shape (in memory AND the natural JSON shape): nested by N then cell id::

    { int N : { int cell_id : [(fx, fy), ...] } }     # full-res, pre-÷overview

Points are keyed by ``(N, cell_id)`` because ``_sample_points_for_cell`` is a
deterministic pure function of ``(outline, centroid, N)`` — so a cell's points are
valid until its outline/centroid changes (a whole-segmentation swap) or N changes.
Storing FULL-RES points makes the display's ÷overview factor irrelevant to the
cache. Only two events invalidate: re-segmentation and session load (both replace
the whole cell list, reusing ids for new geometry) — the app clears the cache
wholesale there. Exclusion toggles, gate/band scope, colour, and zoom never touch
geometry, so they are pure cache hits (the whole point).

Persistence stores ONLY the current-N layer + a segmentation signature; on restore
the layer is reused only if the signature still matches the loaded segmentation.
"""
from __future__ import annotations

import hashlib
import json

from raman.core.app_logging import get_logger as _get_logger

_logger = _get_logger("sampling")


def seg_signature(cells) -> str:
    """Stable identity of a mosaic-cells list. Captures, per cell: id, centroid
    (1-dp), area, exclusion, and the FULL outline polygon (2-dp). Order-independent.
    Any re-segmentation / geometry / exclusion edit changes it, so a persisted cache
    built against a different segmentation is rejected on restore.

    The rounding matches the precision the session CSV persists — centroid at 1
    decimal (``f"{x:.1f}"``) and outline at 2 decimals (``round(px, 2)``) — so the
    signature computed at SAVE time (over raw in-memory floats) equals the one
    computed at RESTORE time (over the CSV-truncated floats). A coarser digest (e.g.
    1-dp outline) would double-round the 2-dp CSV values and disagree ~19%/cell,
    rejecting nearly every persisted cache. Hashing the whole polygon (not just the
    endpoints) also removes any collision surface."""
    rows = []
    for c in (cells or []):
        outline = tuple((round(float(vx), 2), round(float(vy), 2))
                        for vx, vy in (c.get("outline") or []))
        rows.append((int(c.get("id", -1)),
                     round(float(c.get("x", 0.0)), 1),
                     round(float(c.get("y", 0.0)), 1),
                     float(c.get("area_px", 0.0) or 0.0),
                     bool(c.get("excluded")),
                     outline))
    rows.sort()
    return hashlib.sha1(json.dumps(rows).encode()).hexdigest()


def cached_points(cache, cell, n, compute_fn, max_n: int = 3):
    """Full-res sample points for one cell, memoized in ``cache`` (nested dict,
    mutated in place) by ``(N, cell_id)``. A miss calls ``compute_fn(cell, n)``
    (the app's ``_sample_points_for_cell``) and stores the result. Cells with no
    usable id bypass the cache (always recompute). At most ``max_n`` N-layers are
    kept, evicting the LEAST-recently-used, so scrubbing the points-per-cell spinner
    can't grow the cache without bound and never evicts the layer being viewed."""
    cid = cell.get("id")
    if cid is None:
        return compute_fn(cell, n)
    n = int(n)
    cid = int(cid)
    layer = cache.get(n)
    if layer is None:
        layer = {}
        cache[n] = layer
        while len(cache) > int(max_n):
            del cache[next(iter(cache))]        # evict LEAST-recently-used N-layer
    else:
        cache[n] = cache.pop(n)                 # LRU: mark this N most-recently-used
    pts = layer.get(cid)
    if pts is None:
        pts = [(float(x), float(y)) for x, y in compute_fn(cell, n)]
        layer[cid] = pts
    return pts


def serialize(cache, current_n, cells):
    """JSON-friendly blob of ONLY the ``current_n`` layer (the one the user will see
    on reopen), tagged with the segmentation signature. Returns ``None`` if there is
    nothing worth persisting. Persisting only the current layer keeps the session
    bundle from bloating with every N ever scrubbed."""
    cache = cache or {}
    try:
        cn = int(current_n)
    except (TypeError, ValueError):
        return None
    layer = cache.get(cn)
    if not layer:
        return None
    return {
        "sig": seg_signature(cells),
        "n_values": {
            str(cn): {str(cid): [[float(x), float(y)] for x, y in pts]
                      for cid, pts in layer.items()},
        },
    }


def deserialize(blob, cells):
    """Rebuild the nested cache from a persisted ``blob`` (``serialize`` output),
    but ONLY if its signature still matches ``cells``. Returns an empty cache on a
    missing blob, a signature mismatch (stale/edited segmentation), or malformed
    data — so a mismatch silently falls back to lazy recompute, never wrong points."""
    if not blob or not isinstance(blob, dict):
        return {}
    try:
        if blob.get("sig") != seg_signature(cells):
            return {}
        out = {}
        for ns, cells_d in (blob.get("n_values") or {}).items():
            out[int(ns)] = {
                int(cs): [(float(p[0]), float(p[1])) for p in pairs]
                for cs, pairs in cells_d.items()
            }
        return out
    except Exception:
        # Kept broad: this deserializes an UNTRUSTED persisted blob (int/float coercion over external
        # JSON + seg_signature over cells), so a corrupt session can raise ValueError/TypeError/
        # AttributeError/KeyError/IndexError — the surface isn't narrowable. Behaviour unchanged: an
        # empty cache means lazy recompute of the SAME deterministic points (the persisted blob on
        # disk is untouched, nothing dropped) — previously silent, now WARNed because a corrupt cache
        # blob is unexpected and points at a persistence/serialization problem worth seeing.
        _logger.warning("could not deserialize the persisted sample-point cache (malformed/corrupt "
                        "blob); falling back to lazy recompute", exc_info=True)
        return {}
