"""Raman measurement points A–G along a geodesic path from the nucleus into the cytoplasm — scale-free.

Herb's ruleset of 2026-10-02 (``docs/superpowers/specs/2026-10-02-geodesic-point-placement-A-to-G.md``,
rules R0–R10), for cells that carry their own nucleus. It replaces the spoke / medial-axis pattern of
:mod:`raman.imaging.cell_sampling`, which failed on tilted nuclei, curved and branched cells, thin processes,
large nuclei in short cells and irregular nuclei. Per cell, from one boolean cell mask and one boolean nucleus
mask (the nucleus is clipped to the cell here):

* **A** the nuclear centroid (R1) — or, when the centroid falls outside the nucleus (a crescent), the deepest
  nuclear pixel, with the note "A moved to deepest nuclear point".
* **G** the path end (R3): of the usable cytoplasm (R2: in the cell, not nucleus, at least
  ``edge_margin_frac * h_max`` from the edge) in the cell BODY, the pixel at least ``g_edge_frac * h_max`` from
  the edge that is geodesically farthest from the nucleus, through the cell. Two far ends on different
  branches raise "ambiguous branch" and the runner-up end is recorded.
* The **body** (version 3; Herb, 2026-10-02, after QC overlays where G ran out to the tip of long thin
  processes: "keep G in the cell body"): what a disk of radius ``body_frac * h_max`` reaches while it stays
  inside the cell, attached to the nucleus (:func:`_body`) — with the default 0.5, the part of the cell at
  least half as wide as its widest part. A process narrower than that holds no G; a cell of even width, or a
  spindle until it tapers below half its widest, is body throughout. When nothing in the whole cell is
  ``g_edge_frac * h_max`` deep, depth is relaxed INSIDE the body first ("G edge distance relaxed"); only a
  body with no candidate at all (no such disk near the nucleus, or the nucleus covers it) falls back to
  version 2's candidates, with the note "G body rule relaxed" — raised exactly when G lies outside the
  body. The path (R4) still runs through the whole cell to G.
* The **path** (R4): the least-cost route from the nucleus to G under a dimensionless centre-line cost
  ``1 + centerline_weight / (edge_distance / h_max + centerline_eps)``, so it follows the middle of a bent or
  branched cell instead of cutting its corners.
* **C** the last path pixel inside the nucleus (R5) — on the nuclear perimeter by construction.
* **D** the arc-length midpoint of the shortest route from A to C that stays inside the nucleus (R6).
* **E, F, G** along the path by arc length (R7): "nuclear" mode — E and F divide the span from
  ``b_offset_rn * r_n`` to G evenly; "fraction" mode (and the fallback when ``b_offset_rn * r_n`` would lie
  past S/2) — S/2, 3S/4, S.
* **B** halfway between C and E by arc length (Herb, 2026-10-02: "Put B halfway between C and E"; the
  spec's R7 put B AT ``b_offset_rn * r_n``, half a nuclear radius past C, which on Well A1 crowded B against
  C while E sat several radii farther out). In fraction mode the midpoint IS the spec's S/4. ``b_offset_rn`` still anchors the even E–F
  division and the fallback test; E, F and G are exactly where the spec puts them.
* **Spacing** (R8): adjacent points among C, B, E, F, G closer than ``min_spacing_rn * r_n`` along the path
  drop G, then F, then E — failed "insufficient cytoplasm length" — and B is never dropped (Herb,
  2026-10-02: "Keep B"). When C–B itself is shorter than the minimum (every fraction-mode fallback with
  the defaults: S <= r_n, so S/4 < 0.25 r_n), B is kept and acquired, and the CELL still carries
  "insufficient cytoplasm length" whenever B is returned, so the short cell is never silent.

**Scale invariance is the design requirement.** Every length is a ratio of one of three lengths the cell
gives itself: ``r_n`` (nuclear equivalent radius, ``sqrt(area / pi)``), ``h_max`` (the maximum of the cell's
internal Euclidean distance transform — its largest half-width) and ``S`` (the path length C→G). The module
never reads the image's physical pixel size and takes no argument for it; a test greps this source for the
names a physical scale would arrive under. Pixel counts appear only as RASTERISATION tolerances, never as a
size: the crop padding floor (:data:`CROP_PAD_FLOOR_PX`), the 1-px boundary tolerance for C
(:data:`BOUNDARY_TOL_PX`), the staircase tolerance of the path (:data:`SIMPLIFY_TOL_PX`), the step of the
line-of-sight test (:data:`SIGHT_STEP_PX`), the depth tolerance of R1's deepest pixel
(:data:`DEEPEST_TOL_PX`) and the touch tolerance of the body rule (:data:`BODY_TOUCH_TOL_PX`). Converting
pixels to stage coordinates stays in the app's
existing exporter — the rows carry what it needs (cell id, letter, fixed point index, global row/col).

**Two rasterisation decisions that change numbers**, both made so a straight cell measures straight at any
resolution:

1. The geodesic route is an 8-connected pixel staircase, whose length over-reads a straight line by up to
   8 % (a line at 22.5 degrees: 1.082x) and whose straightness would then read ~0.92 — "curved path" on a
   straight tilted cell. The C→G route is therefore simplified (Douglas–Peucker, :data:`SIMPLIFY_TOL_PX`)
   before arc length, S, straightness and the B/E/F positions are taken from it. C and G are kept exactly.
2. The A→C route inside the nucleus has MANY equal-cost staircases (uniform cost), so its arc-length
   midpoint wandered by pixels with the traceback's arbitrary choice. It is pulled taut (greedy farthest
   line of sight inside the nucleus) before D is taken: for a convex nucleus that IS the straight A–C line,
   so D is the straight-line midpoint, as R6 says it must be.

**Deterministic.** No randomness; ties are broken explicitly (the path end by geodesic distance, then edge
distance, then row, then column; R1's deepest pixel — any within :data:`DEEPEST_TOL_PX` of the maximum — by
nearness to the centroid, then row-major order).

**Measured on real cells** (Well A1 40x, nucleus-seeded v2, outlines rasterised per cell, 2026-10-02): a
5,000 px patch held 76 cells, ~19 ms each; 61 placed with no failure, 15 skipped at the patch's edge, none
for the nucleus count (every rasterised outline held exactly one nucleus). Notes: "ambiguous branch" on 16
(bipolar cells with a central nucleus, the runner-up end on the other arm) and "curved path" on 17. A patch
across the well wall (42 cells, the patch's own edge counted in both): ``border_mask`` = outside the
PHYSICAL circle skipped 5; outside the segmenter's inner band (``r * (1 - WALL_BAND_FRAC)`` of
:mod:`raman.imaging.nucleus_seeded`, where ``seeded_partition.cell_region`` stops a cell growing) skipped 10.
Cells cut by the wall end at the band, not at the circle, so the band is the border a caller should pass.
Two small round cells there fell back to fraction mode and failed R8, as the defaults predict.

**body_frac chosen on real cells** (version 3, 2026-10-02; all 375 cells of Well A1 40x through the app's
adapter ``point_layout.place_ag``, 343 placed; ``C:/Code/Raman Analysis Archive/2026-10-02 A-G point
placement/G in body/``). Version 2 put G where the cell is less than half as wide as its widest part in 230
of 343 cells (median S 10.0 r_n). Swept 0.3 / 0.4 / 0.5 / 0.6 / 0.7, G moved (more than 0.5 r_n) in 31 / 54
/ 67 / 77 / 85 % of cells; median S 9.0 / 7.9 / 7.1 / 6.5 / 5.4 r_n; R8 failures 5 / 5 / 6 / 7 / 8 (version
2: 5; the extra one at 0.5 a cell whose nucleus nearly fills it, S 1.5 -> 1.1 r_n); "G body rule relaxed"
on none at any value. By eye, 0.5 is the smallest value that takes G out of the processes of the four
long-process cells in the overlay Herb reviewed (at 0.4 two still end in the neck of the process), and the
largest that leaves spindles alone: the 18 solid elongated cells (solidity >= 0.80, axis ratio >= 4) keep a
median S of 1.00 x version 2's at 0.5 (7 moved, the worst 0.55 — a thin arm), 0.94 at 0.6 and 0.66 at 0.7;
round cells barely move at any value.

**Coordinates** are ``(row, col)`` pixels in the frame of the arrays passed in (``x = col``, ``y = row``),
never the internal crop. A (a centroid), B, D, E, F lie between pixel centres (arc-length interpolation); a point's
membership tests (inside the cell, the nucleus, the usable cytoplasm, its edge distance) use the pixel it
rounds to (half up).

**QC.** Failures exclude a point from acquisition unless Herb overrides: a cytoplasm point outside the cell
or inside the nucleus; D outside the nucleus; C more than 1 px from the nuclear boundary; B, E, F, G not
strictly increasing in arc length; and the R8 drop. Notes are informational: A moved to the deepest nuclear
point, G body rule relaxed, G edge distance relaxed, ambiguous branch, curved path (straightness below
``curved_threshold``), fallback from nuclear to fraction B mode. ``flags["failures"]`` lists the failures of
the RETURNED points (``n_points``), so asking for A and B alone does not report a dropped G; notes describe
the cell.

**Priority (R9).** All seven positions are computed first; ``n_points`` returns the first n of
:data:`LETTERS` (A, B, C, D, E, F, G), so a letter always means the same position. :data:`LETTER_INDEX` is the
FIXED point index of a letter (A = 0 … G = 6) used in the WITec names ``c<id>_p<k>`` whatever ``n_points``
is; the visit order within a cell stays A→G (Herb, 2026-10-02).

**Batch output.** :func:`place_points_batch` gives one row per point (R10, the spec's Output 2), written by
:func:`write_points_csv`; with ``cells=[]`` it also gives one row per CELL, skipped ones included with
R0's reason (:func:`cell_rows`, :func:`write_cells_csv`) — the only machine-readable record of which cells
were left out and why.

Pure geometry and plain-file output: no Qt. :func:`place_points` does no I/O; :func:`write_points_csv`,
:func:`write_cells_csv` and :func:`render_qc_overlay` write the files the spec asks for (matplotlib is
imported only by the last).
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence

import numpy as np

#: Spec version of this ruleset; bumped whenever a change would move a point. 2 (2026-10-02): B halfway
#: between C and E (Herb), and B never dropped by R8. 3 (2026-10-02): G kept in the cell BODY (Herb:
#: "keep G in the cell body") — :func:`_body`, ``PathParams.body_frac``.
VERSION = 3

#: Priority order (R9): the first ``n_points`` of these are returned.
LETTERS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F", "G")
#: Fixed point index of each letter (A = 0 … G = 6), independent of ``n_points``: the ``k`` of ``c<id>_p<k>``.
LETTER_INDEX: dict[str, int] = {k: i for i, k in enumerate(LETTERS)}
#: Letters placed in the nucleus (A, C, D) and in the cytoplasm (B, E, F, G).
NUCLEAR_LETTERS: tuple[str, ...] = ("A", "C", "D")
CYTOPLASM_LETTERS: tuple[str, ...] = ("B", "E", "F", "G")
#: Nearest to farthest along the route, the order the QC colours run in.
SPATIAL_ORDER: tuple[str, ...] = ("A", "D", "C", "B", "E", "F", "G")
#: QC overlay colours, nearest to farthest (Herb's spec).
LETTER_COLORS: dict[str, str] = {"A": "#3D358B", "D": "#3E9BFE", "C": "#20EAAC", "B": "#A1FD3D",
                                 "E": "#F6C33A", "F": "#F05B12", "G": "#A11201"}

#: Crop padding around a cell's bounding box, as a fraction of ``h_max`` …
CROP_PAD_FRAC = 0.10
#: … with this floor (px) — a rasterisation margin so the distance transform and the path search see
#: background on every side. No result depends on it: every in-cell distance is fixed by the first ring
#: of background around the cell.
CROP_PAD_FLOOR_PX = 2
#: QC: C may lie at most this far (px) from the nuclear boundary — the spec's numerical tolerance.
BOUNDARY_TOL_PX = 1.0
#: Douglas–Peucker tolerance (px) that turns the C→G pixel staircase into the line it rasterises.
SIMPLIFY_TOL_PX = 1.0
#: Sampling step (px) of the line-of-sight test that pulls the A→C route taut inside the nucleus.
SIGHT_STEP_PX = 0.1
#: R1: nuclear pixels within this much (px) of the deepest one count as equally deep — the rasterisation
#: noise of a distance transform on an evenly thick ridge.
DEEPEST_TOL_PX = 0.5
#: Body rule: a piece of the body's core counts as attached to the nucleus when it comes within its disk
#: radius plus this many px of a nuclear pixel — its disk then overlaps the nucleus or touches it in the
#: 8-neighbourhood (one diagonal step, sqrt 2, rounded up). A rasterisation tolerance, not a size.
BODY_TOUCH_TOL_PX = 1.5

#: Failure reason of the R8 drop, exactly as the spec words it.
R8_FAILURE = "insufficient cytoplasm length"
#: R8's drop order, distal end first — the spec's. B and C are never dropped (Herb, 2026-10-02: "Keep B");
#: a C–B shorter than the minimum spacing flags the cell instead (see the module docstring).
R8_DROP_ORDER: tuple[str, ...] = ("G", "F", "E")
NOTE_A_MOVED = "A moved to deepest nuclear point"
NOTE_G_RELAXED = "G edge distance relaxed"
#: G lies outside the cell body: R3 found no candidate in it (no disk of the body's size near the nucleus,
#: or the nucleus covers the body's usable pixels) and took the path end by the version-2 rule, anywhere in
#: the cell. Raised exactly when G is outside :func:`_body`, never merely because depth was relaxed.
NOTE_BODY_RELAXED = "G body rule relaxed"
NOTE_AMBIGUOUS = "ambiguous branch"
NOTE_CURVED = "curved path"
NOTE_FRACTION = "fallback from nuclear to fraction B mode"
SKIP_NUCLEI = "does not contain exactly one nucleus"
SKIP_BORDER = "touches the image border"
SKIP_BORDER_OR_WALL = "touches the image border or well wall"
SKIP_NO_CYTOPLASM = "no usable cytoplasm"
SKIP_EMPTY = "empty cell mask"

_FULL8 = np.ones((3, 3), bool)


@dataclass(frozen=True)
class PathParams:
    """The ruleset's parameters — all dimensionless ratios (spec defaults).

    ``edge_margin_frac`` — usable cytoplasm is at least this x ``h_max`` from the cell edge (R2).
    ``g_edge_frac`` — the preferred path end is at least this x ``h_max`` from the edge (R3).
    ``b_mode`` — ``"nuclear"`` (E and F divide the span from ``b_offset_rn * r_n`` to G evenly) or
    ``"fraction"`` (E, F, G at S/2, 3S/4, S) (R7); in both, B is halfway between C and E (Herb, 2026-10-02).
    ``min_spacing_rn`` — adjacent points along the path at least this x ``r_n`` apart (R8).
    ``centerline_weight`` / ``centerline_eps`` — the centre-line cost of R4.
    ``branch_ambiguity`` — candidates within this fraction of the farthest one are checked for a second
    branch (R3). ``curved_threshold`` — straightness below it raises the "curved path" note.
    ``body_frac`` — the cell BODY, where R3 looks for G, is what a disk of radius ``body_frac * h_max`` can
    reach while staying inside the cell, attached to the nucleus (:func:`_body`; Herb, 2026-10-02: "keep G
    in the cell body"). 0 makes the whole cell the body (version 2); 1 leaves only the widest disk.
    ``n_points`` — how many points to return, in priority order (R9), 1–7."""
    edge_margin_frac: float = 0.10
    g_edge_frac: float = 0.25
    b_mode: str = "nuclear"
    b_offset_rn: float = 0.5
    min_spacing_rn: float = 0.25
    centerline_weight: float = 0.25
    centerline_eps: float = 0.05
    branch_ambiguity: float = 0.9
    curved_threshold: float = 0.95
    body_frac: float = 0.5
    n_points: int = 7

    def __post_init__(self):
        if self.b_mode not in ("nuclear", "fraction"):
            raise ValueError(f"b_mode must be 'nuclear' or 'fraction', got {self.b_mode!r}")
        if not 1 <= int(self.n_points) <= len(LETTERS):
            raise ValueError(f"n_points must be 1..{len(LETTERS)}, got {self.n_points}")
        for name in ("edge_margin_frac", "g_edge_frac", "b_offset_rn", "min_spacing_rn", "centerline_weight",
                     "branch_ambiguity", "curved_threshold"):
            if not float(getattr(self, name)) >= 0.0:
                raise ValueError(f"{name} must be >= 0, got {getattr(self, name)}")
        if not float(self.centerline_eps) > 0.0:
            raise ValueError(f"centerline_eps must be > 0, got {self.centerline_eps}")
        if not 0.0 <= float(self.body_frac) <= 1.0:
            raise ValueError(f"body_frac must be in [0, 1], got {self.body_frac}")


@dataclass
class CellPlacement:
    """One cell's result from :func:`place_cells`, in the FIELD frame: ``points`` (letter -> record, as
    :func:`place_points` returns them, row/col offset by ``origin``), ``path`` ((M, 2) row/col), ``flags``,
    and the cell's own crops (``cell_mask``, ``nucleus_mask``, top-left at ``origin``) for the QC outlines."""
    cell_id: Any
    origin: tuple[int, int]
    points: dict
    path: np.ndarray
    flags: dict
    cell_mask: np.ndarray = field(repr=False)
    nucleus_mask: np.ndarray = field(repr=False)


# ------------------------------------------------------------------------------------------ small helpers
def _half_up(v: float) -> int:
    return int(math.floor(float(v) + 0.5))


def _pix(p) -> tuple[int, int]:
    """The pixel a (row, col) point rounds to (half up, so the choice never depends on parity)."""
    return _half_up(p[0]), _half_up(p[1])


def _at(mask: np.ndarray, p) -> bool:
    r, c = _pix(p)
    return 0 <= r < mask.shape[0] and 0 <= c < mask.shape[1] and bool(mask[r, c])


def _mcp(cost: np.ndarray, starts, ends=None):
    """``(mcp, cumulative)`` — 8-connected geometric minimum-cost search; negative cost is impassable.

    Checked on this skimage (0.26) on 2026-10-02: a pixel of negative OR infinite cost is never entered,
    an unreachable pixel's cumulative cost is ``inf``, a start's is 0, and a step costs the mean of its two
    pixels' costs times its length (1 or sqrt 2) — so cost 1 inside the cell is the geodesic distance."""
    from skimage.graph import MCP_Geometric
    m = MCP_Geometric(cost, fully_connected=True)
    cum, _tb = m.find_costs(starts, ends=ends)
    return m, cum


def _pick(cand: np.ndarray, geo: np.ndarray, edt: np.ndarray) -> tuple[int, int]:
    """The candidate pixel geodesically farthest from the nucleus; ties to the deeper pixel (edge
    distance), then the smaller row, then the smaller column — deterministic."""
    rc = np.argwhere(cand)
    g = geo[rc[:, 0], rc[:, 1]]
    e = edt[rc[:, 0], rc[:, 1]]
    k = np.lexsort((rc[:, 1], rc[:, 0], -e, -g))[0]
    return int(rc[k, 0]), int(rc[k, 1])


def _arc(poly: np.ndarray) -> np.ndarray:
    """Cumulative arc length along a (M, 2) polyline, starting at 0."""
    if len(poly) < 2:
        return np.zeros(len(poly))
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(poly, axis=0).T))])


def _interp(poly: np.ndarray, cum: np.ndarray, s: float) -> np.ndarray:
    """The point at arc length ``s`` along ``poly`` (clipped to its ends)."""
    if len(poly) == 1 or cum[-1] <= 0:
        return poly[0].astype(float).copy()
    s = min(max(float(s), 0.0), float(cum[-1]))
    i = int(np.searchsorted(cum, s, side="right")) - 1
    i = min(max(i, 0), len(poly) - 2)
    seg = cum[i + 1] - cum[i]
    t = 0.0 if seg <= 0 else (s - cum[i]) / seg
    return poly[i] + t * (poly[i + 1] - poly[i])


def _simplify(route: np.ndarray) -> np.ndarray:
    """The pixel staircase as the line it rasterises (Douglas–Peucker, :data:`SIMPLIFY_TOL_PX`); the two
    ends are kept exactly."""
    if len(route) <= 2:
        return route.astype(float)
    from skimage.measure import approximate_polygon
    out = approximate_polygon(route.astype(float), SIMPLIFY_TOL_PX)
    if not (np.array_equal(out[0], route[0]) and np.array_equal(out[-1], route[-1])):
        out = np.vstack([route[:1], out, route[-1:]]).astype(float)   # never seen; keeps C and G fixed
    return out


def _visible(mask: np.ndarray, p: np.ndarray, q: np.ndarray) -> bool:
    """Every point of the segment p–q, sampled every :data:`SIGHT_STEP_PX`, rounds to a ``mask`` pixel."""
    n = max(2, int(math.ceil(float(np.hypot(*(q - p))) / SIGHT_STEP_PX)) + 1)
    t = np.linspace(0.0, 1.0, n)[:, None]
    pts = np.floor(p + t * (q - p) + 0.5).astype(int)
    if (pts < 0).any() or (pts[:, 0] >= mask.shape[0]).any() or (pts[:, 1] >= mask.shape[1]).any():
        return False
    return bool(mask[pts[:, 0], pts[:, 1]].all())


def _taut(poly: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """``poly`` pulled taut inside ``mask``: from each kept vertex, jump to the farthest later vertex in
    line of sight. A convex region gives the straight line between the two ends."""
    if len(poly) <= 2:
        return poly
    out = [poly[0]]
    i, n = 0, len(poly)
    while i < n - 1:
        j = n - 1
        while j > i + 1 and not _visible(mask, poly[i], poly[j]):
            j -= 1
        out.append(poly[j])
        i = j
    return np.asarray(out, float)


def _new_flags(**kw) -> dict:
    flags = {"skip_reason": None, "failures": [], "notes": [], "r_n": None, "h_max": None, "S": None,
             "straightness": None, "end": None, "runner_up_end": None, "b_mode_used": None, "n_points": 0,
             "version": VERSION}
    flags.update(kw)
    return flags


def _skipped(reason: str, **kw):
    return {}, np.zeros((0, 2), float), _new_flags(skip_reason=reason, **kw)


def _shift(p, off) -> Optional[tuple]:
    return None if p is None else (float(p[0]) + off[0], float(p[1]) + off[1])


# ------------------------------------------------------------------------------------------ the ruleset
def place_points(cell_mask, nucleus_mask, params: Optional[PathParams] = None, *, border_mask=None,
                 cell_id: Any = None) -> tuple[dict, np.ndarray, dict]:
    """Points A–G of one cell (rules R0–R10); no file I/O, no pixel-size argument.

    ``cell_mask`` and ``nucleus_mask`` are boolean arrays of one shape; the nucleus is clipped to the cell
    here. ``border_mask`` (optional, same shape) is True beyond the segmenter's inner wall band
    (``r * (1 - nucleus_seeded.WALL_BAND_FRAC)``), not the physical circle — cells cut by the wall end at
    the band; a cell touching it in the 8-neighbourhood is skipped "touches the image border or well
    wall". The image edge is ALWAYS checked as well (R0 has no exception): a cell reaching the array's
    edge is skipped "touches the image border", or "… or well wall" when a border mask was given — a
    well or region mask that runs past the image never lets an image-cut cell through.
    ``cell_id`` is only copied into the records.

    Returns ``(points, path, flags)``. ``points``: letter -> record (``label``, ``priority`` 1–7,
    ``point_index`` 0–6, ``row``, ``col``, ``compartment``, ``arc_rn``, ``pos``, ``edge_hmax``,
    ``straightness``, ``r_n_px``, ``h_max_px``, ``S_px``, ``failed``, ``reasons``, ``cell_failures``,
    ``cell_notes``, ``cell_id``) for the first ``n_points`` letters in priority order. ``path``: (M, 2)
    float (row, col) — the taut A→C route inside the nucleus followed by the C→G path, for the overlay.
    ``flags``: ``skip_reason`` (None unless R0 skipped the cell — then ``points`` is empty), ``failures``,
    ``notes``, ``r_n``, ``h_max``, ``S``, ``straightness``, ``end``, ``runner_up_end``, ``b_mode_used``,
    ``n_points`` (returned), ``version``. All coordinates are in the input arrays' frame."""
    P = params if params is not None else PathParams()
    cell = np.asarray(cell_mask, bool)
    nuc = np.asarray(nucleus_mask, bool)
    if cell.ndim != 2 or nuc.shape != cell.shape:
        raise ValueError(f"need 2-D cell and nucleus masks of one shape, got {cell.shape} and {nuc.shape}")
    border = None if border_mask is None else np.asarray(border_mask, bool)
    if border is not None and border.shape != cell.shape:
        raise ValueError(f"border_mask shape {border.shape} differs from the cell mask {cell.shape}")
    return _place(cell, nuc & cell, P, _border_reason(_at_array_edge(cell), cell, border), cell_id)


def _at_array_edge(mask: np.ndarray) -> bool:
    """Does ``mask`` reach any side of its own array?"""
    return bool(mask[0].any() or mask[-1].any() or mask[:, 0].any() or mask[:, -1].any())


def _border_reason(at_edge: bool, cell: np.ndarray, border: Optional[np.ndarray]) -> Optional[str]:
    """R0's border reason (or None): the image edge always counts; with a border mask, touching it counts
    too and the reason names the wall."""
    if border is None:
        return SKIP_BORDER if at_edge else None
    return SKIP_BORDER_OR_WALL if (at_edge or _touches(cell, border)) else None


def _touches(cell: np.ndarray, border: np.ndarray) -> bool:
    """Does ``cell`` touch ``border`` in the 8-neighbourhood? (checked in the cell's own window)."""
    from scipy import ndimage as ndi
    rows = np.flatnonzero(cell.any(axis=1))
    cols = np.flatnonzero(cell.any(axis=0))
    if rows.size == 0:
        return False
    r0, r1 = max(0, rows[0] - 1), min(cell.shape[0], rows[-1] + 2)
    c0, c1 = max(0, cols[0] - 1), min(cell.shape[1], cols[-1] + 2)
    grown = ndi.binary_dilation(cell[r0:r1, c0:c1], structure=_FULL8)
    return bool((grown & border[r0:r1, c0:c1]).any())


def _place(cell: np.ndarray, nuc: np.ndarray, P: PathParams, touch: Optional[str],
           cell_id: Any) -> tuple[dict, np.ndarray, dict]:
    """:func:`place_points` after validation: crop the cell to its box plus padding, run the rules in the
    crop, and return everything in ``cell``'s frame."""
    from scipy import ndimage as ndi
    rows = np.flatnonzero(cell.any(axis=1))
    cols = np.flatnonzero(cell.any(axis=0))
    if rows.size == 0:
        return _skipped(SKIP_EMPTY)
    r0, r1, c0, c1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    tight = cell[r0:r1, c0:c1]
    edt1 = ndi.distance_transform_edt(np.pad(tight, 1))     # background ring: exact in-cell distances
    h_max = float(edt1.max())
    pad = max(CROP_PAD_FLOOR_PX, int(math.ceil(CROP_PAD_FRAC * h_max)))
    c = np.pad(tight, pad)
    n = np.pad(nuc[r0:r1, c0:c1], pad)
    edt = np.pad(edt1, pad - 1)                              # padding never changes an in-cell distance
    off = (float(r0 - pad), float(c0 - pad))
    n_area = int(n.sum())
    r_n = float(math.sqrt(n_area / math.pi)) if n_area else None
    k = int(ndi.label(n, structure=_FULL8)[1])
    if k != 1:                                               # R0
        return _skipped(f"{SKIP_NUCLEI} (found {k})", r_n=r_n, h_max=h_max)
    if touch:
        return _skipped(touch, r_n=r_n, h_max=h_max)
    points, path, flags = _rules(c, n, edt, h_max, r_n, P, cell_id)
    if flags["skip_reason"] is None:
        for rec in points.values():
            rec["row"] += off[0]
            rec["col"] += off[1]
        path = path + np.asarray(off)
        flags["end"] = _shift(flags["end"], off)
        flags["runner_up_end"] = _shift(flags["runner_up_end"], off)
    return points, path, flags


def _point_a(n: np.ndarray, notes: list) -> np.ndarray:
    """R1: the nuclear centroid; outside the nucleus, the deepest nuclear pixel and the note. "Deepest" is
    taken within :data:`DEEPEST_TOL_PX` of the maximum, the nearest of those to the centroid (then
    row-major): a nucleus of even thickness (a ring, a horseshoe) has a flat ridge whose discrete maximum
    jumps along it with rasterisation — 8 px between 1x and 2x on a synthetic horseshoe — while the
    ridge point nearest the centroid does not."""
    from scipy import ndimage as ndi
    rc = np.argwhere(n)
    cen = rc.mean(axis=0)
    if _at(n, cen):
        return cen
    notes.append(NOTE_A_MOVED)
    d = ndi.distance_transform_edt(n)
    deepest = np.argwhere(d >= d.max() - DEEPEST_TOL_PX)
    k = np.lexsort((deepest[:, 1], deepest[:, 0], np.hypot(*(deepest - cen).T)))[0]
    return deepest[k].astype(float)


def _body(c: np.ndarray, n: np.ndarray, edt: np.ndarray, h_max: float, body_frac: float) -> np.ndarray:
    """The cell BODY: every pixel a disk of radius ``r = body_frac * h_max`` can cover while it stays
    inside the cell, keeping only the disks attached to the nucleus.

    Herb, 2026-10-02, after QC overlays of Well A1 where G ran out to the tip of long thin processes:
    "keep G in the cell body". Version 2's only guard was R3's ``g_edge_frac`` (0.25 h_max): a process
    whose half-width is at least a quarter of the cell's largest half-width held G at its tip. The body
    is the part of the cell at least ``2 r`` across — the morphological opening of the cell by a disk of
    radius ``r``:

    * the CORE is where such a disk fits, ``edt >= r`` (the disk's centres);
    * a core piece (8-connected) is kept when its disks reach the nucleus — some centre within
      ``r +`` :data:`BODY_TOUCH_TOL_PX` of a nuclear pixel — so a wide lobe beyond a thin neck, or a
      neighbouring blob joined only through a process, is NOT body;
    * the body is every cell pixel within ``r`` of a kept centre (the union of their disks).

    A process narrower than ``2 r`` holds no centre, so the body stops where it begins (plus at most one
    disk radius); a cell of even width (a band, a spindle's middle) is body along its whole length, and
    a smoothly tapering spindle is body until its half-width falls below ``r``. Scale-free: ``r`` is a
    ratio of ``h_max``; the only pixel count is the touch tolerance. ``body_frac = 0`` makes the body the
    whole of the nucleus' part of the cell, so every point lands where version 2 put it, with version 2's
    notes."""
    from scipy import ndimage as ndi
    r = float(body_frac) * float(h_max)
    core = c & (edt >= r)
    if not core.any():
        return core
    lab, _k = ndi.label(core, structure=_FULL8)
    to_nuc = ndi.distance_transform_edt(~n)
    attached = np.unique(lab[core & (to_nuc <= r + BODY_TOUCH_TOL_PX)])
    keep = np.isin(lab, attached[attached > 0])
    if not keep.any():
        return keep
    return c & (ndi.distance_transform_edt(~keep) <= r)


def _path_end(c, n, edt, h_max, usable, P, notes):
    """R3: ``(end, runner_up_or_None)`` or ``(None, None)`` when no usable pixel is reachable.

    Candidates (version 3), the first set that is not empty:

    1. usable pixels of the cell BODY (:func:`_body`) at least ``g_edge_frac * h_max`` from the edge;
    2. those deep pixels anywhere in the cell (version 2's) — only the body rule emptied set 1: no disk of
       the body's size near the nucleus, or the nucleus covers every deep pixel of the body;
    3. when NOTHING in the cell is that deep, every usable pixel of the body, "G edge distance relaxed" —
       depth is relaxed before the body is left (review, 2026-10-02: leaving the body first sent G out to
       the tip of a process too thin to be deep, while a slightly wider, deep process kept G in the body —
       the thinner arm, the one Herb asked about, was the one G ran out along);
    4. every usable pixel, "G edge distance relaxed".

    "G body rule relaxed" is noted when, and only when, the G chosen lies outside the body — so a G outside
    the body is never silent, a relaxed depth alone never blames the body, and ``body_frac = 0`` (the whole
    cell is body) gives version 2's notes as well as its points. The farthest candidate and the ambiguity
    check run over whichever set is used."""
    starts = np.argwhere(n)
    cost1 = np.where(c, 1.0, -1.0)
    _m, geo = _mcp(cost1, starts)
    reach = usable & np.isfinite(geo)
    if not reach.any():
        return None, None
    deep = reach & (edt >= P.g_edge_frac * h_max)
    depth_relaxed = not deep.any()
    pool = reach if depth_relaxed else deep
    body = _body(c, n, edt, h_max, P.body_frac)
    cand = pool & body
    if not cand.any():
        cand = pool
    end = _pick(cand, geo, edt)
    if not body[end]:
        notes.append(NOTE_BODY_RELAXED)
    if depth_relaxed:
        notes.append(NOTE_G_RELAXED)
    dmax = float(geo[end])
    near = cand & (geo >= P.branch_ambiguity * dmax)
    runner = None
    if np.count_nonzero(near) > 1:
        _m2, from_end = _mcp(cost1, [end])
        far = near & (from_end > 0.5 * dmax)
        if far.any():
            notes.append(NOTE_AMBIGUOUS)
            runner = _pick(far, geo, edt)
    return end, runner


def _route(c, n, edt, h_max, end, P) -> np.ndarray:
    """R4: the least-cost pixel route from the nucleus to ``end`` under the centre-line cost; its first
    pixel is the only nuclear one (every nuclear pixel is a zero-cost start)."""
    cost = np.where(c, 1.0 + P.centerline_weight / (edt / h_max + P.centerline_eps), -1.0)
    m, _cum = _mcp(cost, np.argwhere(n), ends=[end])
    return np.asarray(m.traceback(end), float)


def _nuclear_route(n: np.ndarray, a: np.ndarray, cpt: tuple[int, int]) -> np.ndarray:
    """R6: the shortest A→C route inside the nucleus, pulled taut; starts at A exactly, ends at C."""
    m, _cum = _mcp(np.where(n, 1.0, -1.0), [_pix(a)], ends=[cpt])
    tb = np.asarray(m.traceback(cpt), float)
    poly = np.vstack([a[None, :], tb[1:]]) if len(tb) > 1 else np.vstack([a[None, :], tb])
    return _taut(poly, n)


def _arc_positions(S: float, r_n: float, P: PathParams, notes: list) -> tuple[dict, str]:
    """R7: arc length from C of B, E, F, G, and the B mode actually used. E, F, G as the spec places them
    ("nuclear": E and F divide the span from ``b_offset_rn * r_n`` to G evenly; "fraction": S/2, 3S/4, S);
    then B halfway between C and E (Herb, 2026-10-02) — in fraction mode that is the spec's S/4."""
    mode = P.b_mode
    if mode == "nuclear":
        b0 = P.b_offset_rn * r_n
        if b0 >= S / 2.0:
            mode = "fraction"
            notes.append(NOTE_FRACTION)
        else:
            e = b0 + (S - b0) / 3.0
            return {"B": e / 2.0, "E": e, "F": b0 + 2.0 * (S - b0) / 3.0, "G": S}, mode
    return {"B": S / 4.0, "E": S / 2.0, "F": 3.0 * S / 4.0, "G": S}, mode


def _spacing_drops(s: dict, min_sp: float) -> tuple[list, bool]:
    """R8: letters dropped from the distal end (G, then F, then E) until adjacent points among C, B, E, F, G
    are at least ``min_sp`` apart along the path, and whether C–B is STILL too short once they are gone — B
    is then kept (Herb, 2026-10-02: "Keep B") and the cell is flagged instead."""
    kept = ["C", "B", "E", "F", "G"]
    arc = dict(s, C=0.0)
    dropped = []
    for letter in R8_DROP_ORDER:
        if all(arc[b] - arc[a] >= min_sp for a, b in zip(kept, kept[1:])):
            break
        kept.remove(letter)
        dropped.append(letter)
    short_cb = arc["B"] - arc["C"] < min_sp
    return dropped, short_cb


def _rules(c, n, edt, h_max, r_n, P, cell_id):
    """R1–R10 on the padded crop (one nucleus, not on the border). Returns crop-frame results."""
    notes: list = []
    usable = c & ~n & (edt >= P.edge_margin_frac * h_max)            # R2
    if not usable.any():
        return _skipped(SKIP_NO_CYTOPLASM, r_n=r_n, h_max=h_max)
    a = _point_a(n, notes)                                           # R1
    end, runner = _path_end(c, n, edt, h_max, usable, P, notes)      # R3
    if end is None:
        return _skipped(f"{SKIP_NO_CYTOPLASM} (none reachable from the nucleus)", r_n=r_n, h_max=h_max)
    route = _route(c, n, edt, h_max, end, P)                         # R4
    cpt = (int(route[0, 0]), int(route[0, 1]))                       # R5
    cg = _simplify(route)
    cum = _arc(cg)
    S = float(cum[-1])
    straight = float(np.hypot(*(cg[-1] - cg[0])) / S) if S > 0 else 1.0
    if straight < P.curved_threshold:
        notes.append(NOTE_CURVED)
    ac = _nuclear_route(n, a, cpt)                                   # R6
    ac_cum = _arc(ac)
    l_ac = float(ac_cum[-1])
    s, mode = _arc_positions(S, r_n, P, notes)                       # R7
    pos = {"A": a, "C": np.asarray(cpt, float), "D": _interp(ac, ac_cum, l_ac / 2.0)}
    for letter in CYTOPLASM_LETTERS:
        pos[letter] = _interp(cg, cum, s[letter])
    arc_rn = {"A": -l_ac / r_n, "D": -0.5 * l_ac / r_n, "C": 0.0}
    arc_rn.update({k: v / r_n for k, v in s.items()})
    norm = {"A": None, "D": None, "C": 0.0}
    norm.update({k: (v / S if S > 0 else None) for k, v in s.items()})
    reasons = {k: [] for k in LETTERS}
    dropped, short_cb = _spacing_drops(s, P.min_spacing_rn * r_n)   # R8
    for letter in dropped:
        reasons[letter].append(R8_FAILURE)
    _qc(reasons, pos, s, c, n, cpt)
    returned = LETTERS[:int(P.n_points)]                             # R9
    # B kept but closer to C than the minimum: the cell carries the R8 failure whenever B is returned.
    failures = [R8_FAILURE] if short_cb and "B" in returned else []
    for letter in returned:
        for why in reasons[letter]:
            item = R8_FAILURE if why == R8_FAILURE else f"{letter} {why}"
            if item not in failures:
                failures.append(item)
    flags = _new_flags(failures=failures, notes=notes, r_n=r_n, h_max=h_max, S=S, straightness=straight,
                       end=(float(end[0]), float(end[1])),
                       runner_up_end=None if runner is None else (float(runner[0]), float(runner[1])),
                       b_mode_used=mode, n_points=len(returned))
    points = {}
    for letter in returned:                                          # R10
        p = pos[letter]
        r, cc = _pix(p)
        inside = 0 <= r < edt.shape[0] and 0 <= cc < edt.shape[1]
        points[letter] = {
            "cell_id": cell_id, "label": letter, "priority": LETTERS.index(letter) + 1,
            "point_index": LETTER_INDEX[letter], "row": float(p[0]), "col": float(p[1]),
            "compartment": "nucleus" if letter in NUCLEAR_LETTERS else "cytoplasm",
            "arc_rn": float(arc_rn[letter]), "pos": norm[letter],
            "edge_hmax": float(edt[r, cc] / h_max) if inside else 0.0,
            "straightness": straight, "r_n_px": r_n, "h_max_px": h_max, "S_px": S,
            "failed": bool(reasons[letter]), "reasons": list(reasons[letter]),
            "cell_failures": list(failures), "cell_notes": list(notes)}
    path = np.vstack([ac, cg[1:]]) if len(cg) > 1 else ac
    return points, path, flags


def _qc(reasons: dict, pos: dict, s: dict, c: np.ndarray, n: np.ndarray, cpt: tuple[int, int]) -> None:
    """The spec's QC failures, appended to ``reasons`` (letter -> list)."""
    from scipy import ndimage as ndi
    for letter in CYTOPLASM_LETTERS:
        if not _at(c, pos[letter]):
            reasons[letter].append("outside the cell")
        elif _at(n, pos[letter]):
            reasons[letter].append("inside the nucleus")
    if not _at(n, pos["D"]):
        reasons["D"].append("outside the nucleus")
    rim = n & ~ndi.binary_erosion(n, structure=_FULL8)
    d_c = float(np.hypot(*(np.argwhere(rim) - np.asarray(cpt)).T).min()) if rim.any() else math.inf
    if not n[cpt] or d_c > BOUNDARY_TOL_PX:
        reasons["C"].append(f"more than {BOUNDARY_TOL_PX:g} px from the nuclear boundary")
    prev = 0.0
    for letter in CYTOPLASM_LETTERS:
        if not s[letter] > prev:
            reasons[letter].append("not strictly increasing in arc length")
        prev = max(prev, s[letter])


# ------------------------------------------------------------------------------------------ many cells
def items_from_labels(cell_labels: np.ndarray, nucleus_mask: np.ndarray, *, border_mask=None,
                      pad: int = 1) -> list:
    """Batch items from a cell label image (0 = background) and the nucleus mask of the same frame, one per
    label, each cropped to the cell's box plus ``pad`` px (rasterisation margin) — no full-frame mask per
    cell. The nucleus crop is ``nucleus_mask & this cell``: with nucleus-seeded cells every nucleus lies in
    the cell grown from it, so that IS the cell's own nucleus. ``border_mask`` (optional; True beyond the
    segmenter's inner wall band, see :func:`place_cells`) is cropped too."""
    from scipy import ndimage as ndi
    lab = np.asarray(cell_labels)
    H, W = lab.shape
    items = []
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        r0, r1 = max(0, sl[0].start - pad), min(H, sl[0].stop + pad)
        c0, c1 = max(0, sl[1].start - pad), min(W, sl[1].stop + pad)
        ccrop = lab[r0:r1, c0:c1] == i
        ncrop = np.asarray(nucleus_mask[r0:r1, c0:c1], bool) & ccrop
        bcrop = None if border_mask is None else np.asarray(border_mask[r0:r1, c0:c1], bool)
        items.append((i, ccrop, ncrop, (r0, c0), bcrop))
    return items


def place_cells(items: Iterable[Sequence], params: Optional[PathParams] = None, *,
                image_shape: Optional[tuple[int, int]] = None) -> list:
    """:func:`place_points` over many cells, each given as ``(cell_id, cell_mask_crop, nucleus_mask_crop,
    (origin_row, origin_col))`` with an optional fifth element, a border crop (True beyond the segmenter's
    inner wall band, ``r * (1 - nucleus_seeded.WALL_BAND_FRAC)`` — not the physical circle). Returns one
    :class:`CellPlacement` per item, in the FIELD frame (crop coordinates + origin).

    Where the field ends — the image edge is ALWAYS checked, border crop or not (R0 has no exception):
    with ``image_shape`` the cell's global extent is tested against the image; without it the crop's own
    edge is taken as the image's edge, which is right when every crop is padded by at least 1 px and
    clipped at the image (:func:`items_from_labels` does both) — a cell clipped by the image reaches its
    crop's edge, any other does not. A caller passing UNPADDED crops without ``image_shape`` therefore
    sees every cell skipped (loud, never silent). A cell at the image edge, or touching its border crop
    (8-neighbourhood), is skipped "touches the image border or well wall" when a border crop was given,
    "touches the image border" otherwise."""
    P = params if params is not None else PathParams()
    out = []
    for item in items:
        cell_id, ccrop, ncrop, origin = item[0], item[1], item[2], item[3]
        bcrop = item[4] if len(item) > 4 else None
        ccrop = np.asarray(ccrop, bool)
        ncrop = np.asarray(ncrop, bool) & ccrop
        o = (int(origin[0]), int(origin[1]))
        if ncrop.shape != ccrop.shape:
            raise ValueError(f"cell {cell_id}: nucleus crop {ncrop.shape} differs from cell crop {ccrop.shape}")
        if image_shape is not None:
            H, W = image_shape
            rr = np.flatnonzero(ccrop.any(axis=1)) + o[0]
            cc = np.flatnonzero(ccrop.any(axis=0)) + o[1]
            at_edge = bool(rr.size) and bool(rr[0] <= 0 or cc[0] <= 0 or rr[-1] >= H - 1 or cc[-1] >= W - 1)
        else:
            at_edge = _at_array_edge(ccrop)                  # the padded, image-clipped crop's own edge
        if bcrop is not None:
            bcrop = np.asarray(bcrop, bool)
            if bcrop.shape != ccrop.shape:
                raise ValueError(f"cell {cell_id}: border crop {bcrop.shape} differs from cell crop {ccrop.shape}")
        points, path, flags = _place(ccrop, ncrop, P, _border_reason(at_edge, ccrop, bcrop), cell_id)
        for rec in points.values():
            rec["row"] += o[0]
            rec["col"] += o[1]
        flags["end"] = _shift(flags["end"], o)
        flags["runner_up_end"] = _shift(flags["runner_up_end"], o)
        out.append(CellPlacement(cell_id, o, points, path + np.asarray(o, float), flags, ccrop, ncrop))
    return out


#: Columns of the per-point CSV (R10), in order.
CSV_COLUMNS: tuple[str, ...] = (
    "cell_id", "label", "priority", "point_index", "row", "col", "compartment", "arc_rn", "pos", "edge_hmax",
    "straightness", "r_n_px", "h_max_px", "S_px", "failed", "reasons", "cell_failures", "cell_notes")


def point_rows(placements: Iterable[CellPlacement]) -> list:
    """One row per returned point (R10 fields, FIELD-frame row/col), cells in the given order, letters in
    priority order. Skipped cells have no points and therefore no rows — :func:`cell_rows` keeps them."""
    rows = []
    for pl in placements:
        for letter in LETTERS:
            if letter in pl.points:
                rows.append({k: pl.points[letter][k] for k in CSV_COLUMNS})
    return rows


#: Columns of the per-cell CSV — every cell, placed or skipped, in order.
CELL_CSV_COLUMNS: tuple[str, ...] = (
    "cell_id", "skip_reason", "n_points", "failures", "notes", "r_n_px", "h_max_px", "S_px", "straightness",
    "b_mode_used", "end_row", "end_col", "runner_up_end_row", "runner_up_end_col", "version")


def cell_rows(placements: Iterable[CellPlacement]) -> list:
    """One row per cell, SKIPPED ones included (R0's reason in ``skip_reason``, ``n_points`` 0) — the
    audit of which cells got points and why the others did not. The per-point rows cannot carry it: a
    skipped cell has no points. Border and wall skips remove cells by size and position (15 of 76 on the
    real A1 patch), so an analysis must be able to account for that selection from the files."""
    rows = []
    for pl in placements:
        f = pl.flags
        end, ru = f.get("end"), f.get("runner_up_end")
        rows.append({
            "cell_id": pl.cell_id, "skip_reason": f.get("skip_reason"), "n_points": int(f.get("n_points", 0)),
            "failures": list(f.get("failures", [])), "notes": list(f.get("notes", [])),
            "r_n_px": f.get("r_n"), "h_max_px": f.get("h_max"), "S_px": f.get("S"),
            "straightness": f.get("straightness"), "b_mode_used": f.get("b_mode_used"),
            "end_row": None if end is None else end[0], "end_col": None if end is None else end[1],
            "runner_up_end_row": None if ru is None else ru[0], "runner_up_end_col": None if ru is None else ru[1],
            "version": f.get("version", VERSION)})
    return rows


def place_points_batch(items: Iterable[Sequence], params: Optional[PathParams] = None, *,
                       image_shape: Optional[tuple[int, int]] = None, cells: Optional[list] = None) -> list:
    """:func:`place_cells`, flattened to :func:`point_rows` — the rows :func:`write_points_csv` writes. Pass
    a list as ``cells`` to have it extended with :func:`cell_rows` of the same placements (every cell,
    skipped ones with their reason — the rows :func:`write_cells_csv` writes), from one placement pass."""
    placements = place_cells(items, params, image_shape=image_shape)
    if cells is not None:
        cells.extend(cell_rows(placements))
    return point_rows(placements)


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (list, tuple)):
        return "; ".join(str(x) for x in v)
    if isinstance(v, (float, np.floating)):
        return f"{float(v):.4f}"
    return str(v)


def _write_csv(rows: Iterable[dict], path: str, columns: Sequence[str]) -> str:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for row in rows:
            w.writerow([_cell_text(row.get(k)) for k in columns])
    return path


def write_points_csv(rows: Iterable[dict], path: str) -> str:
    """Write the per-point rows to ``path`` as CSV (:data:`CSV_COLUMNS`; lists joined with "; ", ``failed``
    as 1/0, ``pos`` blank for A and D). Returns ``path``."""
    return _write_csv(rows, path, CSV_COLUMNS)


def write_cells_csv(rows: Iterable[dict], path: str) -> str:
    """Write the per-cell rows of :func:`cell_rows` to ``path`` as CSV (:data:`CELL_CSV_COLUMNS`; a skipped
    cell's geometry columns blank where R0 stopped before measuring them). Returns ``path``."""
    return _write_csv(rows, path, CELL_CSV_COLUMNS)


# ------------------------------------------------------------------------------------------ QC overlay
def _outlines(mask: np.ndarray, origin: tuple[int, int]) -> list:
    from skimage.measure import find_contours
    padded = np.pad(mask.astype(np.float32), 1)
    return [cont - 1 + np.asarray(origin, float) for cont in find_contours(padded, 0.5)]


def _flag_text(pl: CellPlacement) -> str:
    f = pl.flags
    head = f"#{pl.cell_id}"
    if f.get("skip_reason"):
        return f"{head} skipped: {f['skip_reason']}"
    parts = [f"FAIL {x}" for x in f.get("failures", [])] + list(f.get("notes", []))
    return head + (": " + "\n".join(parts) if parts else "")


def render_qc_overlay(image: np.ndarray, placements: Sequence[CellPlacement], out_path: str, *,
                      title: Optional[str] = None, max_side: int = 4000) -> str:
    """The QC overlay of one field as a PNG: ``image`` (2-D grey, or RGB) under each cell's outline (white)
    and nucleus outline (black), its path as a thin dashed line, its points as markers coloured nearest to
    farthest (A #3D358B, D #3E9BFE, C #20EAAC, B #A1FD3D, E #F6C33A, F #F05B12, G #A11201) with the letter
    beside each, a FAILED point drawn as an X (a different shape, not only a different colour), and the
    cell's flags printed next to it. Rendered at the image's own pixel size, shrunk to ``max_side`` px when
    larger and enlarged to 400 px when smaller (so the labels stay legible). ``placements`` are in the
    image's frame (:func:`place_cells`)."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    import matplotlib.patheffects as pe
    img = np.asarray(image)
    H, W = img.shape[:2]
    big = float(max(H, W))
    scale = max_side / big if big > max_side else (400.0 / big if big < 400 else 1.0)
    dpi = 100.0
    fig = Figure(figsize=(W * scale / dpi, H * scale / dpi), dpi=dpi)
    FigureCanvasAgg(fig)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_axis_off()
    if img.ndim == 2:
        lo, hi = np.percentile(img[::max(1, H // 512), ::max(1, W // 512)], (1, 99))
        ax.imshow(img, cmap="gray", vmin=float(lo), vmax=float(hi if hi > lo else lo + 1),
                  interpolation="nearest")
    else:
        ax.imshow(img, interpolation="nearest")
    halo = [pe.withStroke(linewidth=2.0, foreground="black")]
    for pl in placements:
        for cont in _outlines(pl.cell_mask, pl.origin):
            ax.plot(cont[:, 1], cont[:, 0], color="white", lw=0.8)
        for cont in _outlines(pl.nucleus_mask, pl.origin):
            ax.plot(cont[:, 1], cont[:, 0], color="black", lw=0.8)
        if len(pl.path) > 1:
            ax.plot(pl.path[:, 1], pl.path[:, 0], color="#FF4FD8", lw=0.7, ls=(0, (3, 2)))
        for letter in SPATIAL_ORDER:
            rec = pl.points.get(letter)
            if rec is None:
                continue
            col = LETTER_COLORS[letter]
            if rec["failed"]:
                ax.plot(rec["col"], rec["row"], marker="X", ms=7, mfc=col, mec="white", mew=0.8, ls="none")
            else:
                ax.plot(rec["col"], rec["row"], marker="o", ms=5, mfc=col, mec="black", mew=0.6, ls="none")
            edge = "white" if letter in "AG" else "black"
            ax.text(rec["col"] + 3, rec["row"] - 3, letter, color=col, fontsize=7, fontweight="bold",
                    path_effects=[pe.withStroke(linewidth=1.5, foreground=edge)])
        rr = np.flatnonzero(pl.cell_mask.any(axis=1))
        cc = np.flatnonzero(pl.cell_mask.any(axis=0))
        if rr.size:
            right = pl.origin[1] + cc[-1] < 0.75 * W         # flags to the right of the cell, unless near the edge
            x = pl.origin[1] + (cc[-1] + 4 if right else cc[0] - 4)
            ax.text(x, pl.origin[0] + rr[0], _flag_text(pl), color="white", fontsize=6, va="top",
                    ha="left" if right else "right", path_effects=halo)
    if title:
        ax.text(5, 5, title, color="white", fontsize=9, va="top", path_effects=halo)
    ax.set_xlim(-0.5, W - 0.5)
    ax.set_ylim(H - 0.5, -0.5)
    fig.savefig(out_path, dpi=dpi)
    return out_path
