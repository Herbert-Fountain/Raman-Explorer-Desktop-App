"""Manual cell-editing geometry (sub-project B). Pure numpy/math — no Qt.

Compute a polygon's area and centroid, the next free cell id, and a new
manual-cell dict shaped like a segmentation cell (plus a 'provenance' tag).
Coordinates are full-resolution brightfield pixels, matching mosaic_cells.
"""


def signed_polygon_area(verts):
    """SIGNED shoelace area (px²) of [(x, y), ...]. 0.0 for fewer than 3 pts.

    Positive when the ring is counter-clockwise in a y-up frame, negative when clockwise — so the
    sign is the ring's ORIENTATION. Shape descriptors need that orientation (an EFD run on a
    clockwise ring conjugates every harmonic), while `polygon_area` only ever wanted the magnitude.
    Extracted so there is ONE shoelace implementation rather than a second copy that could drift;
    `polygon_area` is now `abs()` of this.

    NOTE the frame: brightfield pixel coordinates are y-DOWN, so a ring that looks counter-clockwise
    on screen has a NEGATIVE signed area here. Callers that want a consistent traversal direction
    should compare the sign against a fixed convention, not against visual intuition."""
    v = [(float(x), float(y)) for x, y in verts]
    n = len(v)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x0, y0 = v[i]
        x1, y1 = v[(i + 1) % n]
        s += x0 * y1 - x1 * y0
    return s / 2.0


def polygon_area(verts):
    """Shoelace area (absolute, px²) of [(x, y), ...]. 0 for fewer than 3 pts."""
    return abs(signed_polygon_area(verts))


def polygon_centroid(verts):
    """(cx, cy) polygon centroid; falls back to the vertex mean for a
    degenerate (near-zero-area) polygon or fewer than 3 points."""
    v = [(float(x), float(y)) for x, y in verts]
    n = len(v)
    if n == 0:
        return (0.0, 0.0)
    if n < 3:
        return (sum(x for x, _ in v) / n, sum(y for _, y in v) / n)
    a = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = v[i]
        x1, y1 = v[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(a) < 1e-12:                       # degenerate -> vertex mean
        return (sum(x for x, _ in v) / n, sum(y for _, y in v) / n)
    a *= 0.5
    return (cx / (6.0 * a), cy / (6.0 * a))


def next_cell_id(cells):
    """max existing int id + 1 (1 if there are no ids)."""
    ids = [int(c["id"]) for c in (cells or []) if c.get("id") is not None]
    return (max(ids) + 1) if ids else 1


def make_manual_cell(verts, next_id):
    """A new cell dict shaped like a segmentation cell, tagged manual."""
    cx, cy = polygon_centroid(verts)
    return {
        "id": int(next_id),
        "x": float(cx),
        "y": float(cy),
        "area_px": float(polygon_area(verts)),
        "outline": [[float(x), float(y)] for x, y in verts],
        "provenance": "manual",
    }
