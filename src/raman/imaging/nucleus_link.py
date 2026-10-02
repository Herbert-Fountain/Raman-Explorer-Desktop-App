"""The link between a cell and its own nucleus, stored ON the cell (Herb, 2026-10-02).

Herb: "The link should be stored so that we keep track of nuclear data and the cell it belongs to." Until
then the nucleus-seeded segmenter knew exactly which nucleus seeded each cell (the cell labels and the
nucleus seeds share ids) and threw that away: only a whole-frame bool ``nucleus_mask`` left it, so every
consumer had to re-guess which nucleus pixels were a cell's own, and the nuclear-vs-cytoplasm labelling
called a Raman point "nuclear" when it sat in ANY nucleus — including a neighbour's.

The record, ``cell["nucleus"]`` (present only when the cell has a nucleus)::

    {"x": float, "y": float,          # the nucleus centroid, full-resolution px, x = column, y = row,
                                      # the same frame as the cell's own x / y / outline
     "area_px": int,                  # pixels of the nucleus
     "outline": [[x, y], ...],        # the same polygon format (and function) as the cell outline
     "n_components": int,             # how many nuclei the cell holds (1 for an ordinary cell)
     "source": "seeded" | "mask"}     # where it came from — see below

* ``"seeded"`` — written by the nucleus-seeded segmenter from the seed that grew the cell. EXACT: its
  area is the seed's own pixel count. It is never re-derived unless the nucleus pixels inside that cell
  change (a nucleus edit touching it, a redrawn cell outline, another nucleus segmentation).
* ``"mask"`` — derived here from the whole-frame nucleus mask, for every other route (aiSEGcell nuclei,
  hand-drawn nuclei, Cellpose cells over an existing nucleus layer, sessions saved before the link was
  stored). The cell's outline is filled on the INTEGER pixel grid — exactly the pixels
  ``shape_descriptors.rasterize_cell`` fills (:func:`fill_polygon`) — ANDed with the mask, giving the
  cell's 8-connected PIECES of nucleus. A piece of a NEIGHBOUR's nucleus is then taken out (below); of
  the pieces left, the largest is the cell's nucleus and ``n_components`` counts those of at least
  :data:`MIN_COMPONENT_FRAC` of it (a speck of the mask is not a second nucleus). A cell left with no
  piece of its own has no nucleus: it loses the key.

**Whose nucleus a piece is** (2026-10-02, review of the first version on Save_Session_23). The outline of
a cell can run a pixel or two into the nucleus next door, so the cell's raster takes in a sliver of a
nucleus that is almost all in ANOTHER cell — on S23, 14 cells had only such a sliver as their "one
nucleus" (cell 107: 9 px of a 263 px nucleus whose other 256 px are cell 112's), and 9 nuclei were
claimed by two cells. Comparing pieces inside one cell cannot see that; ownership is decided against the
OTHER cells: each piece's whole nucleus — its 8-connected component of the whole-frame mask — is
measured inside every cell's raster, and the piece is a neighbour's when another cell's raster holds
STRICTLY MORE of that nucleus than this one does. A nucleus whose rest lies in no cell (outside every
outline: a nucleus the outline clipped) stays with the cell holding it — no other cell claims it, and
dropping it would lose a plausible own nucleus (18 such links on S23). A tie (two cells holding equally
much — on S23, two cells with identical outlines) leaves the nucleus with both; it is not this module's to
pick one. Only a piece that reaches outside the cell's raster can have another holder, so a nucleus lying
wholly inside its cell costs nothing extra. Measured: on S23 the rule drops 7 records (cells whose only
nucleus pixels were a neighbour's) and takes a neighbour's piece out of 20, leaves one nucleus named by
two cells (the identical-outline pair) and costs 4.0 s for the 6,422 cells (3.6–4.0 s before); on Well A1's
375 nucleus-seeded cells, deriving from the mask this way cedes nothing.

``nucleus_mask`` itself is unchanged and still serves every existing consumer; the record is what ties a
nucleus to ONE cell. Every rule here is relative (pixel counts of this cell against another cell's, a
fraction of its largest piece); nothing depends on µm. Deterministic.
"""
from __future__ import annotations

import json
from typing import Iterable, Optional

import numpy as np

#: A second piece of the cell's OWN nucleus pixels counts as another nucleus only when it is at least this
#: fraction of its largest piece. Smaller pieces are specks of the mask, or slivers of a nucleus that no
#: other cell holds more of (a sliver of a neighbour's nucleus is taken out before this is asked).
MIN_COMPONENT_FRAC = 0.10
SOURCE_SEEDED = "seeded"
SOURCE_MASK = "mask"
_SOURCES = (SOURCE_SEEDED, SOURCE_MASK)
_EIGHT = np.ones((3, 3), bool)


def _as_bool(mask) -> np.ndarray:
    """``mask`` as a bool array WITHOUT a copy when it already is one (a 190-megapixel mask is handed to
    every per-cell call)."""
    if isinstance(mask, np.ndarray) and mask.dtype == bool:
        return mask
    return np.asarray(mask, dtype=bool)


def _components(local: np.ndarray):
    """``(labels, areas)`` of the 8-connected pieces of ``local``; ``areas[0]`` is 0."""
    from scipy import ndimage as ndi
    lab, n = ndi.label(local, structure=_EIGHT)
    areas = np.bincount(lab.ravel(), minlength=n + 1)
    areas[0] = 0
    return lab, areas


def _outline(own: np.ndarray, origin) -> Optional[list]:
    """The outline polygon of ``own`` (local bool, origin ``(row0, col0)``) in the frame's pixels, by the
    function the cell outline uses (``segment_mosaic._cell_outline``), so the two read alike."""
    from raman.imaging.segment_mosaic import _cell_outline
    rows = np.flatnonzero(own.any(axis=1))
    cols = np.flatnonzero(own.any(axis=0))
    if rows.size == 0:
        return None
    sl = (slice(int(rows[0]), int(rows[-1]) + 1), slice(int(cols[0]), int(cols[-1]) + 1))
    return _cell_outline(own.astype(np.uint8), 1, sl, int(origin[1]), int(origin[0]))


def _record(own: np.ndarray, origin, *, n_components: int, source: str) -> Optional[dict]:
    ys, xs = np.nonzero(own)
    if ys.size == 0:
        return None
    rec = {"x": float(int(origin[1]) + xs.mean()), "y": float(int(origin[0]) + ys.mean()),
           "area_px": int(ys.size)}
    poly = _outline(own, origin)
    if poly is not None:
        rec["outline"] = poly
    rec["n_components"] = int(n_components)
    rec["source"] = source
    return rec


def seeded_record(own_seed: np.ndarray, origin) -> Optional[dict]:
    """The EXACT record of a nucleus-seeded cell: ``own_seed`` is the cell's own seed pixels (local bool,
    origin ``(row0, col0)`` in the frame), one nucleus by construction (``n_components`` 1, ``source``
    ``"seeded"``). None when the seed has no pixel in the cell."""
    return _record(np.asarray(own_seed, bool), origin, n_components=1, source=SOURCE_SEEDED)


def record_from_mask(local_bool: np.ndarray, origin) -> Optional[dict]:
    """A ``"mask"`` record from ``local_bool`` — the nucleus-mask pixels inside ONE cell (local bool,
    origin ``(row0, col0)`` in the frame): the largest 8-connected piece is the nucleus, and
    ``n_components`` counts the pieces of at least :data:`MIN_COMPONENT_FRAC` of it. None when there is no
    nucleus pixel. Pure and blind to other cells: :func:`link_nuclei` hands it the cell's pixels with the
    pieces of a neighbour's nucleus already taken out."""
    local = np.asarray(local_bool, bool)
    if not local.any():
        return None
    lab, areas = _components(local)
    big = int(np.argmax(areas))                     # the first of equal pieces: deterministic
    n_comp = int(np.count_nonzero(areas >= MIN_COMPONENT_FRAC * areas[big]))
    return _record(lab == big, origin, n_components=n_comp, source=SOURCE_MASK)


#: Pixels around each edge crossing that :func:`fill_polygon` evaluates exactly (see there).
_CROSS_WINDOW = np.arange(6, dtype=np.float64)
#: skimage's tolerance for "this pixel centre IS a vertex".
_VERTEX_EPS = 1e-12


def fill_polygon(xs, ys, h: int, w: int) -> np.ndarray:
    """The ``(h, w)`` bool mask of the polygon with vertices ``(xs, ys)`` (x = column, y = row, in the
    mask's own pixels) — EXACTLY the pixels ``skimage.draw.polygon(ys, xs, shape=(h, w))`` returns, i.e. what
    ``shape_descriptors.rasterize_cell`` fills, about nine times faster.

    Why it exists: ``skimage.draw.polygon`` tests every pixel of the bounding box against every edge
    (~10 ms for one 40x cell; 4 s for Well A1's 375 cells, and every link, label and nucleus edit
    rasterises cells). The test itself is O'Rourke's crossing rule as skimage implements it: a pixel centre
    is included when it is a vertex (within 1e-12), or when the count of edges crossing the ray to its
    RIGHT, or of those crossing the ray to its LEFT, is odd (inside, or on an edge). An edge reaches only
    the rows its end points span, and along a row its crossing value falls by one per pixel, so "crosses
    to the right" is a prefix of the row and "to the left" a suffix: each is decided by evaluating
    skimage's own expression, in the same floating-point order, on the six pixels around the crossing, and
    the parities are accumulated per row. Checked pixel-for-pixel against ``rasterize_cell`` on 13,875
    outlines (A1's cells and nuclei, as segmented and as saved to two decimals, moved 5,000 px off the
    origin, and 12,000 random polygons with integer, half-integer and fractional vertices): no difference
    (``test_nucleus_link``)."""
    xs = np.asarray(xs, np.float64).ravel()
    ys = np.asarray(ys, np.float64).ravel()
    h, w = int(h), int(w)
    out = np.zeros((max(h, 0), max(w, 0)), bool)
    n = xs.size
    if n < 3 or h <= 0 or w <= 0:
        return out
    xq, yq = np.roll(xs, 1), np.roll(ys, 1)               # each edge's previous vertex, as skimage walks it
    lo = np.maximum(np.floor(np.minimum(ys, yq)).astype(np.int64), 0)
    hi = np.minimum(np.ceil(np.maximum(ys, yq)).astype(np.int64), h - 1)
    cnt = np.maximum(hi - lo + 1, 0)
    e = np.repeat(np.arange(n), cnt)                       # (edge, row) pairs the edge can reach
    rows = lo[e] + (np.arange(e.size) - np.repeat(np.cumsum(cnt) - cnt, cnt))
    y0 = ys[e] - rows
    y1 = yq[e] - rows
    right = (y0 > 0) != (y1 > 0)
    left = (y0 < 0) != (y1 < 0)
    k = right | left
    e, rows, y0, y1, right, left = e[k], rows[k], y0[k], y1[k], right[k], left[k]
    xc, xp = xs[e], xq[e]
    d = y1 - y0
    base = np.floor((xc * y1 - xp * y0) / d) - 2.0
    X = base[:, None] + _CROSS_WINDOW
    ev = ((xc[:, None] - X) * y1[:, None] - (xp[:, None] - X) * y0[:, None]) / d[:, None]
    rows_ix = np.arange(X.shape[0])
    t_right = np.clip(X[rows_ix, np.argmax(ev <= 0, axis=1)], 0, w).astype(np.int64)
    t_left = np.clip(X[rows_ix, np.argmax(ev < 0, axis=1)], 0, w).astype(np.int64)
    acc = np.zeros((h, w + 1), np.int32)
    r = rows[right]
    np.add.at(acc, (r, np.zeros_like(r)), 1)               # crossings to the right: pixels [0, t)
    np.add.at(acc, (r, t_right[right]), 1)
    out |= (np.cumsum(acc, axis=1)[:, :w] & 1).astype(bool)
    acc[:] = 0
    r = rows[left]
    np.add.at(acc, (r, t_left[left]), 1)                   # crossings to the left: pixels [t, w)
    np.add.at(acc, (r, np.full_like(r, w)), 1)
    out |= (np.cumsum(acc, axis=1)[:, :w] & 1).astype(bool)
    vr = np.round(ys).astype(np.int64)
    vc = np.round(xs).astype(np.int64)
    on = ((np.abs(ys - vr) < _VERTEX_EPS) & (np.abs(xs - vc) < _VERTEX_EPS)
          & (vr >= 0) & (vr < h) & (vc >= 0) & (vc < w))
    out[vr[on], vc[on]] = True
    return out


def _ring(cell) -> Optional[np.ndarray]:
    """The cell's outline as an ``(n, 2)`` float array of ``(x, y)``, or None when it has no usable one."""
    ring = cell.get("outline") if isinstance(cell, dict) else None
    if ring is None or len(ring) < 3:
        return None
    try:
        p = np.asarray(ring, dtype=float)
    except (TypeError, ValueError):
        return None
    if p.ndim != 2 or p.shape[1] != 2 or not np.isfinite(p).all():
        return None
    return p


def cell_raster(cell: dict, shape, pad: int = 2) -> Optional[tuple]:
    """``(local_bool, (row0, col0))`` — the cell's outline filled on the integer pixel grid exactly as
    ``shape_descriptors.rasterize_cell`` fills it (same bounding box, ``pad`` and pixels; computed by
    :func:`fill_polygon`), clipped to a frame of ``shape`` (an outline running off the image has a
    negative origin there). None for a cell with no usable outline or none of it in frame. The frame every
    other function here works in, so a consumer (the point placer) can lay the cell and its own nucleus
    (:func:`own_nucleus_mask`) on one grid."""
    p = _ring(cell)
    if p is None:
        return None
    x0 = int(np.floor(p[:, 0].min())) - int(pad)          # rasterize_cell's frame, to the pixel
    y0 = int(np.floor(p[:, 1].min())) - int(pad)
    w = int(np.ceil(p[:, 0].max())) - x0 + int(pad) + 1
    h = int(np.ceil(p[:, 1].max())) - y0 + int(pad) + 1
    if w <= 0 or h <= 0 or w * h > 50_000_000:
        return None
    m = fill_polygon(p[:, 0] - x0, p[:, 1] - y0, h, w)
    H, W = int(shape[0]), int(shape[1])
    r_lo, c_lo = max(0, -y0), max(0, -x0)
    r_hi, c_hi = min(m.shape[0], H - y0), min(m.shape[1], W - x0)
    if r_hi <= r_lo or c_hi <= c_lo:
        return None
    return m[r_lo:r_hi, c_lo:c_hi], (y0 + r_lo, x0 + c_lo)


def _nucleus_in_cell(cell, nm):
    """``(local nucleus pixels, origin)`` inside the cell's raster, or None (no outline / out of frame)."""
    r = cell_raster(cell, nm.shape)
    if r is None:
        return None
    m, (r0, c0) = r
    return m & nm[r0:r0 + m.shape[0], c0:c0 + m.shape[1]], (r0, c0)


def _overlap(a: np.ndarray, ao, b: np.ndarray, bo) -> int:
    """Pixels set in both ``a`` (origin ``ao``) and ``b`` (origin ``bo``), two local bools of one frame."""
    r0, c0 = max(ao[0], bo[0]), max(ao[1], bo[1])
    r1 = min(ao[0] + a.shape[0], bo[0] + b.shape[0])
    c1 = min(ao[1] + a.shape[1], bo[1] + b.shape[1])
    if r1 <= r0 or c1 <= c0:
        return 0
    return int(np.count_nonzero(a[r0 - ao[0]:r1 - ao[0], c0 - ao[1]:c1 - ao[1]]
                                & b[r0 - bo[0]:r1 - bo[0], c0 - bo[1]:c1 - bo[1]]))


def _component_at(nm: np.ndarray, r: int, c: int, box) -> tuple:
    """``(K, (row0, col0))`` — the WHOLE 8-connected component of ``nm`` holding the frame pixel ``(r, c)``,
    cropped to its bounding box. Labelled in a window that starts as ``box`` (``(r_lo, r_hi, c_lo, c_hi)``,
    highs exclusive — the cell's raster box) and doubles toward every side the component reaches, until the
    component lies inside it or meets the frame's edge: a nucleus is small next to a cell, so the first
    window almost always holds it, and an unusually large one is still found whole."""
    from scipy import ndimage as ndi
    H, W = nm.shape
    r0, r1 = min(max(0, int(box[0])), r), max(min(H, int(box[1])), r + 1)
    c0, c1 = min(max(0, int(box[2])), c), max(min(W, int(box[3])), c + 1)
    while True:
        lab, _n = ndi.label(nm[r0:r1, c0:c1], structure=_EIGHT)
        comp = lab == lab[r - r0, c - c0]
        rows = np.flatnonzero(comp.any(axis=1))
        cols = np.flatnonzero(comp.any(axis=0))
        h, w = r1 - r0, c1 - c0
        grown = (max(0, r0 - h) if rows[0] == 0 else r0, min(H, r1 + h) if rows[-1] == h - 1 else r1,
                 max(0, c0 - w) if cols[0] == 0 else c0, min(W, c1 + w) if cols[-1] == w - 1 else c1)
        if grown == (r0, r1, c0, c1):
            return (comp[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1],
                    (r0 + int(rows[0]), c0 + int(cols[0])))
        r0, r1, c0, c1 = grown


def _first_pixels(lab: np.ndarray) -> dict:
    """``{piece label: (row, col)}`` — the first pixel (raster order) of each labelled piece."""
    ids, first = np.unique(lab.ravel(), return_index=True)
    return {int(j): divmod(int(f), lab.shape[1]) for j, f in zip(ids, first) if j > 0}


class _Holders:
    """Who holds how much of a nucleus — the other cells a piece of nucleus is judged against.

    One per call over a set of cells (``pool``). A cell's outline raster is built only when a nucleus it
    might hold is asked about (found by the outline's bounding box), and kept; each whole nucleus (a
    component of the frame's mask, :func:`_component_at`) is labelled once and kept. A cell is told apart
    from the others by identity (``is``), so a caller judging a cell hands the very dict in ``pool``."""

    def __init__(self, cells, nm: np.ndarray):
        self.nm = nm
        self.pool = [c for c in (cells or ()) if isinstance(c, dict)]
        self.comps: list = []                 # [(K local bool, (row0, col0))]
        self._boxes = None
        self._rasters: dict = {}
        self._tallies: dict = {}

    def _box_table(self) -> np.ndarray:
        if self._boxes is None:
            b = np.full((len(self.pool), 4), np.nan)
            for i, c in enumerate(self.pool):
                p = _ring(c)
                if p is not None:
                    b[i] = (p[:, 1].min(), p[:, 1].max(), p[:, 0].min(), p[:, 0].max())
            self._boxes = b
        return self._boxes

    def component(self, r: int, c: int, box) -> int:
        """The index (into :attr:`comps`) of the whole nucleus holding frame pixel ``(r, c)``."""
        for k, (K, (r0, c0)) in enumerate(self.comps):
            if 0 <= r - r0 < K.shape[0] and 0 <= c - c0 < K.shape[1] and K[r - r0, c - c0]:
                return k
        self.comps.append(_component_at(self.nm, r, c, box))
        return len(self.comps) - 1

    def tallies(self, k: int) -> list:
        """``[(pool index, pixels of nucleus k inside that cell's raster)]`` for every cell holding any."""
        if k not in self._tallies:
            K, (r0, c0) = self.comps[k]
            r1, c1 = r0 + K.shape[0] - 1, c0 + K.shape[1] - 1
            b = self._box_table()
            with np.errstate(invalid="ignore"):          # NaN rows: cells with no usable outline
                near = np.flatnonzero((b[:, 0] <= r1 + 1) & (b[:, 1] >= r0 - 1)
                                      & (b[:, 2] <= c1 + 1) & (b[:, 3] >= c0 - 1))
            out = []
            for i in near.tolist():
                if i not in self._rasters:
                    self._rasters[i] = cell_raster(self.pool[i], self.nm.shape)
                ras = self._rasters[i]
                n = 0 if ras is None else _overlap(ras[0], ras[1], K, (r0, c0))
                if n:
                    out.append((i, n))
            self._tallies[k] = out
        return self._tallies[k]

    def most_held_by_another(self, k: int, cell) -> int:
        """The most pixels of nucleus ``k`` that any cell OTHER than ``cell`` holds (0 when none does)."""
        return max((n for i, n in self.tallies(k) if self.pool[i] is not cell), default=0)


def _own_local(cell, nm: np.ndarray, holders: Optional[_Holders]):
    """``(local, own, origin)`` for one cell, or None when it has no usable outline in frame. ``local``: the
    nucleus-mask pixels inside its raster; ``own``: the same with every piece of a NEIGHBOUR's nucleus taken
    out — a piece whose whole nucleus another cell's raster holds strictly more of (module docstring).
    ``own`` is ``local`` itself (the same array) when nothing was taken out, and always when ``holders`` is
    None (no other cell to judge against).

    Only a piece that reaches past the cell's raster can have another holder, so the costly part — the
    whole nucleus and the other cells' rasters — runs only for those (``cell_raster`` keeps two empty pixels
    round the outline, so every neighbour of a piece's pixel lies inside the raster's box)."""
    r = cell_raster(cell, nm.shape)
    if r is None:
        return None
    m, (r0, c0) = r
    win = nm[r0:r0 + m.shape[0], c0:c0 + m.shape[1]]
    local = m & win
    if holders is None or not local.any():
        return local, local, (r0, c0)
    beyond = win & ~m
    if not beyond.any():
        return local, local, (r0, c0)
    from scipy import ndimage as ndi
    leak = ndi.binary_dilation(local, structure=_EIGHT) & beyond
    if not leak.any():
        return local, local, (r0, c0)                     # every piece is a whole nucleus inside the cell
    lab, _areas = _components(local)
    reaching = np.unique(lab[ndi.binary_dilation(leak, structure=_EIGHT) & local])
    first = _first_pixels(lab)
    box = (r0, r0 + m.shape[0], c0, c0 + m.shape[1])
    own, verdict = local, {}
    for j in reaching.tolist():
        if j <= 0:
            continue
        y, x = first[j]
        k = holders.component(r0 + y, c0 + x, box)
        if k not in verdict:
            K, ko = holders.comps[k]
            verdict[k] = holders.most_held_by_another(k, cell) > _overlap(m, (r0, c0), K, ko)
        if verdict[k]:
            if own is local:
                own = local.copy()
            own[lab == j] = False
    return local, own, (r0, c0)


def link_nuclei(cells: Iterable[dict], nucleus_mask, *, only_ids=None) -> dict:
    """Bring each cell's ``"nucleus"`` record up to date with ``nucleus_mask`` (bool, the cells' frame), in
    place.

    ``only_ids`` None: every cell WITHOUT an exact ``"seeded"`` record is (re-)derived from the mask; a
    seeded record is kept, because nothing inside its cell has changed since the segmenter wrote it.
    ``only_ids`` given: exactly those cells are re-derived, whatever their record — the caller knows the
    nucleus pixels inside them changed (a nucleus drawn or deleted over them, a redrawn outline, another
    nucleus segmentation); every other cell, its exact record included, is left as it is. Either way a
    piece of nucleus is judged against EVERY cell in ``cells`` (whose nucleus it is: module docstring), so
    hand all the cells even when re-deriving a few.

    A cell with no nucleus pixel, or with only pieces of its neighbours' nuclei, loses the key. A cell with
    no usable outline is left untouched (there is nothing to rasterise). Returns the counts ``{"derived",
    "dropped", "kept", "skipped", "ceded"}`` — ``ceded``: re-derived cells that held a piece of a
    neighbour's nucleus, which was left out of their record."""
    nm = _as_bool(nucleus_mask)
    cells = [c for c in (cells or ()) if isinstance(c, dict)]
    holders = _Holders(cells, nm)
    want = None if only_ids is None else {int(i) for i in only_ids}
    out = {"derived": 0, "dropped": 0, "kept": 0, "skipped": 0, "ceded": 0}
    for c in cells:
        cid = c.get("id")
        if want is not None:
            if cid is None or int(cid) not in want:
                continue
        else:
            rec = c.get("nucleus")
            if isinstance(rec, dict) and rec.get("source") == SOURCE_SEEDED:
                out["kept"] += 1
                continue
        got = _own_local(c, nm, holders)
        if got is None:
            out["skipped"] += 1
            continue
        local, own, origin = got
        if own is not local:
            out["ceded"] += 1
        rec = record_from_mask(own, origin)
        if rec is None:
            if c.pop("nucleus", None) is not None:
                out["dropped"] += 1
        else:
            c["nucleus"] = rec
            out["derived"] += 1
    return out


def _regions_in_frame(regions, shape) -> list:
    """``regions`` (``(local_bool, (row0, col0))`` each; None entries skipped) clipped to a frame."""
    H, W = int(shape[0]), int(shape[1])
    out = []
    for reg in regions or ():
        if reg is None:
            continue
        loc, (r0, c0) = reg
        loc = np.asarray(loc, bool)
        a0, b0 = max(0, -int(r0)), max(0, -int(c0))
        a1, b1 = min(loc.shape[0], H - int(r0)), min(loc.shape[1], W - int(c0))
        if a1 > a0 and b1 > b0:
            out.append((loc[a0:a1, b0:b1], (int(r0) + a0, int(c0) + b0)))
    return out


def sharing_ids(cells: Iterable[dict], nucleus_mask, regions) -> set:
    """Ids of the cells holding any part of a nucleus that reaches into ``regions`` (``(local_bool,
    (row0, col0))`` pieces of the frame — a cell's raster before and after it was redrawn, or the pixels a
    nucleus edit changed, grown by one). Whose nucleus a nucleus is depends on every cell holding a part of
    it (:func:`link_nuclei`), so when what lies in a region changes these are the cells whose record can
    change — not only the cells inside the region."""
    nm = _as_bool(nucleus_mask)
    holders = _Holders(cells, nm)
    ks = set()
    for loc, (r0, c0) in _regions_in_frame(regions, nm.shape):
        hit = loc & nm[r0:r0 + loc.shape[0], c0:c0 + loc.shape[1]]
        if not hit.any():
            continue
        lab, _a = _components(hit)
        box = (r0, r0 + loc.shape[0], c0, c0 + loc.shape[1])
        for _j, (y, x) in sorted(_first_pixels(lab).items()):
            ks.add(holders.component(r0 + y, c0 + x, box))
    out = set()
    for k in sorted(ks):
        for i, _n in holders.tallies(k):
            if holders.pool[i].get("id") is not None:
                out.add(int(holders.pool[i]["id"]))
    return out


def touched_ids(cells: Iterable[dict], changed, nucleus_mask=None) -> set:
    """Ids of the cells whose outline raster holds at least one pixel of ``changed`` (bool, the frame) —
    the cells a nucleus edit can have changed, so that only they are re-derived (:func:`link_nuclei` with
    ``only_ids``). A cell's own pieces depend only on the mask inside its own raster, so a cell with no
    changed pixel inside it keeps them.

    ``nucleus_mask`` (the mask AFTER the edit), when given: also every cell holding part of a nucleus the
    edit touched or reached (:func:`sharing_ids` over the changed pixels grown by one) — a nucleus drawn
    against a neighbour's sliver can make the sliver's cell the nucleus's main holder, and the cell that
    held most of it before must then give it up although none of ITS pixels changed."""
    ch = _as_bool(changed)
    rows = np.flatnonzero(ch.any(axis=1))
    if rows.size == 0:
        return set()
    cells = [c for c in (cells or ()) if isinstance(c, dict)]
    cols = np.flatnonzero(ch.any(axis=0))
    y_lo, y_hi, x_lo, x_hi = int(rows[0]), int(rows[-1]), int(cols[0]), int(cols[-1])
    out = set()
    for c in cells:
        p = _ring(c)
        if c.get("id") is None or p is None:
            continue
        if (p[:, 0].max() < x_lo - 1 or p[:, 0].min() > x_hi + 1
                or p[:, 1].max() < y_lo - 1 or p[:, 1].min() > y_hi + 1):
            continue
        r = cell_raster(c, ch.shape)
        if r is None:
            continue
        m, (r0, c0) = r
        if (m & ch[r0:r0 + m.shape[0], c0:c0 + m.shape[1]]).any():
            out.add(int(c["id"]))
    if nucleus_mask is not None:
        from scipy import ndimage as ndi
        a0, a1 = max(0, y_lo - 1), min(ch.shape[0], y_hi + 2)
        b0, b1 = max(0, x_lo - 1), min(ch.shape[1], x_hi + 2)
        grown = ndi.binary_dilation(ch[a0:a1, b0:b1], structure=_EIGHT)
        out |= sharing_ids(cells, nucleus_mask, [(grown, (a0, b0))])
    return out


def _identified(lab, areas, rec, origin) -> int:
    """The piece of ``lab`` the stored record names: the one its outline covers most; failing that (no
    outline, or a stale one covering none), the one whose centroid is nearest the record's; failing that,
    the largest."""
    if isinstance(rec, dict):
        ring = rec.get("outline")
        if ring is not None and len(ring) >= 3:
            p = np.asarray(ring, float)
            inside = fill_polygon(p[:, 0] - origin[1], p[:, 1] - origin[0], *lab.shape)
            hit = np.bincount(lab[inside], minlength=areas.size)
            hit[0] = 0
            if hit.max() > 0:
                return int(np.argmax(hit))
        try:
            ry, rx = float(rec["y"]) - origin[0], float(rec["x"]) - origin[1]
        except (KeyError, TypeError, ValueError):
            ry = rx = None
        if ry is not None:
            from scipy import ndimage as ndi
            ids = np.flatnonzero(areas)
            cen = np.asarray(ndi.center_of_mass(np.ones(lab.shape), lab, ids), float).reshape(-1, 2)
            return int(ids[int(np.argmin((cen[:, 0] - ry) ** 2 + (cen[:, 1] - rx) ** 2))])
    return int(np.argmax(areas))


def _own_from_local(local: np.ndarray, own: np.ndarray, origin, rec) -> Optional[tuple]:
    """The cell's own nucleus pixels from :func:`_own_local`'s ``local`` / ``own``: the piece the record
    names, plus — when the record says the cell holds more than one nucleus — every OWN piece of at least
    :data:`MIN_COMPONENT_FRAC` of the largest own piece. With no record: the largest own piece. None when
    there is none."""
    if not local.any():
        return None
    lab, areas = _components(local)
    mine = np.unique(lab[own])
    mine = mine[mine > 0]
    if isinstance(rec, dict):
        pick = {_identified(lab, areas, rec, origin)}
        try:
            n_rec = int(rec.get("n_components") or 1)
        except (TypeError, ValueError):
            n_rec = 1
        if n_rec > 1 and mine.size:
            big = areas[mine].max()
            pick |= {int(j) for j in mine.tolist() if areas[j] >= MIN_COMPONENT_FRAC * big}
    elif mine.size:
        pick = {int(mine[int(np.argmax(areas[mine]))])}       # the first of equal pieces: deterministic
    else:
        return None
    return np.isin(lab, sorted(pick)), origin


def own_nucleus_mask(cell: dict, nucleus_mask, *, cells=None) -> Optional[tuple]:
    """``(local_bool, (row0, col0))`` — the cell's OWN nucleus pixels, in the frame of
    :func:`cell_raster` (same shape and origin), or None when no nucleus pixel of its own lies inside it.

    The nucleus-mask piece(s) inside the cell that its stored record identifies (:func:`_identified`);
    when the record says the cell holds more than one nucleus, every other piece of at least
    :data:`MIN_COMPONENT_FRAC` of the largest is its own too. With no record: the largest piece. A piece of
    a NEIGHBOUR's nucleus inside this cell's outline is not this cell's nucleus — that is the point of the
    link — and ``cells`` (every cell of the frame, this very dict among them) is what lets it be
    recognised: given, such a piece is never added as a further nucleus, and a cell with no record whose
    every piece is a neighbour's (the state :func:`link_nuclei` leaves it in) gets None, not the sliver.
    Without ``cells`` nothing can be judged against the neighbours, and every piece counts."""
    nm = _as_bool(nucleus_mask)
    got = _own_local(cell, nm, _Holders(cells, nm) if cells is not None else None)
    if got is None:
        return None
    rec = cell.get("nucleus") if isinstance(cell, dict) else None
    return _own_from_local(*got, rec)


def own_nucleus_masks(cells, nucleus_mask, ids) -> dict:
    """``{cell id: (local_bool, (row0, col0)) | None}`` — the own nucleus of each cell in ``ids``, judged
    against all of ``cells`` (a list, or ``{id: cell}``), for labelling the cell's Raman points
    (``nucleus_points.label_points``).

    A cell with a record: :func:`own_nucleus_mask`. A cell without one is derived on the spot exactly as
    :func:`link_nuclei` would derive it, from the mask handed in — so "no record" never falls back to "any
    nucleus is yours": a cell the link judged to have no nucleus of its own gets None (its points are all
    cytoplasm), and a stale or missing link costs nothing. Left out of the result: ids with no cell in
    ``cells``, and cells with no usable outline — the only ones whose nucleus cannot be told apart from a
    neighbour's (the caller keeps its own rule for them)."""
    nm = _as_bool(nucleus_mask)
    if isinstance(cells, dict):                 # {id: cell}: the key is the id, as the caller keyed it
        by_id = {int(k): c for k, c in cells.items() if isinstance(c, dict)}
    else:
        by_id = {int(c["id"]): c for c in cells or () if isinstance(c, dict) and c.get("id") is not None}
    holders = _Holders(list(cells.values()) if isinstance(cells, dict) else cells, nm)
    out = {}
    for cid in sorted({int(i) for i in ids}):
        cell = by_id.get(cid)
        got = None if cell is None else _own_local(cell, nm, holders)
        if got is None:
            continue
        rec = cell.get("nucleus")
        if not isinstance(rec, dict):
            rec = record_from_mask(got[1], got[2])
            if rec is None:
                out[cid] = None
                continue
        out[cid] = _own_from_local(*got, rec)
    return out


# ---------------------------------------------------------------- the cells table's "nucleus" column
def encode(rec) -> str:
    """The record as the ``nucleus`` column of ``mosaic_cells.csv`` (compact JSON; coordinates to 0.01 px
    like the outline column); ``""`` for a cell with no nucleus."""
    if not isinstance(rec, dict):
        return ""
    try:
        out = {"x": round(float(rec["x"]), 2), "y": round(float(rec["y"]), 2),
               "area_px": int(rec["area_px"])}
    except (KeyError, TypeError, ValueError):
        return ""
    ring = rec.get("outline")
    if ring:
        out["outline"] = [[round(float(px), 2), round(float(py), 2)] for px, py in ring]
    out["n_components"] = int(rec.get("n_components") or 1)
    out["source"] = rec.get("source") if rec.get("source") in _SOURCES else SOURCE_MASK
    return json.dumps(out, separators=(",", ":"))


def decode(text) -> Optional[dict]:
    """The record back from the ``nucleus`` column, or None (empty field, a table written before the
    column existed, or an unreadable record — which costs that cell its link, never the table)."""
    if not text:
        return None
    try:
        d = json.loads(text)
        rec = {"x": float(d["x"]), "y": float(d["y"]), "area_px": int(d["area_px"])}
        ring = d.get("outline")
        if ring:
            rec["outline"] = [[float(px), float(py)] for px, py in ring]
        rec["n_components"] = int(d.get("n_components") or 1)
    except (TypeError, ValueError, KeyError, AttributeError):
        return None
    rec["source"] = d.get("source") if d.get("source") in _SOURCES else SOURCE_MASK
    return rec
