"""point_layout.py — which rules place a cell's Raman points, and the A–G rules applied to the app's cells.

Herb's decision of 2026-10-02 (``docs/superpowers/specs/2026-10-02-geodesic-point-placement-A-to-G.md``,
decision 3): the A–G rules of :mod:`raman.imaging.cell_path_points` REPLACE the old placement inside the
existing planner — same Points per Cell control, preview, WITec point list, ``c<id>_p<k>`` names and
manifest. This module is the adapter between that pure, scale-free ruleset and the app's cells, plus the
little the planner needs to know about a layout. Pure: no Qt, no app state, no file I/O except the two
sidecar writers at the bottom.

**Two layouts.**

* ``geodesic_A_to_G`` (version :data:`AG_VERSION`) — used whenever the session HAS a nucleus layer (a
  non-empty ``nucleus_mask`` in the bright field's own frame). The rules start from each cell's OWN
  nucleus, so they cannot run without one.
* ``spread`` (``cell_sampling`` design 2) — the old radial / medial-axis spread. Used only when there is
  no nucleus layer at all, and then SAID (:func:`choose_layout` returns the reason, which the app shows in
  orange), and kept so that sessions exported with it reopen at the positions they were measured at.

**The per-cell adapter** (:func:`place_ag`), every input on the INTEGER pixel grid of the cell:

* the cell — its outline filled exactly as the app fills it everywhere (``nucleus_link.cell_raster``,
  pixel-identical to ``shape_descriptors.rasterize_cell``);
* its OWN nucleus — ``nucleus_link.own_nucleus_masks`` over ALL cells, in the same frame as the raster:
  a sliver of a neighbour's nucleus inside the outline is not this cell's nucleus;
* the border — the image edge always (R0), plus wherever the SEGMENTER cut cells off in the cell's well
  (Herb's decision 4: a cell cut by the well wall touches the border and is skipped, reason recorded),
  which depends on how that well was segmented (``seg_params``; :func:`well_borders`, review 2026-10-02):
  a circular well segmented nucleus-seeded — everything beyond the segmenter's inner wall band
  ``r * (1 - nucleus_seeded.WALL_BAND_FRAC)``, where it stops cells; a circular well segmented by
  Cellpose — beyond the physical circle (where ``fill_outside_circle`` cuts them), less a small
  tolerance; a rectangle segmented per region — beyond its box (its crop's edge); a rectangle segmented
  over the whole image, or no well — the image edge alone. The skip reason names which edge it was
  ("touches the image border", "touches the well wall", "touches the edge of the segmented region").

Arrays are ``[row, col]``; the app's points are ``(x, y)`` full-resolution bright-field pixels with
``x = col`` and ``y = row`` — the frame of every cell's ``x`` / ``y`` / ``outline``. Placement NEVER reads
a pixel size: µm appear only in the REPORT columns of the sidecars, converted with the scale the caller
hands in (``image_scale.measurement_scale``), and they never move a point.

**Fixed letter indices.** A point's ``k`` in ``c<id>_p<k>`` is ``cell_path_points.LETTER_INDEX`` — A = 0
… G = 6 — whatever survives. R9's priority order IS the letter order, so Points per Cell = n asks for
p0 … p(n-1); a letter that fails QC and is left out leaves a GAP (``c12_p6`` simply absent), it is never
renumbered. Samplers therefore return ``(k, x, y)`` triples, and every consumer reads them through
:func:`indexed_points`, which also accepts the spread layout's plain ``(x, y)`` (index = position).

**QC.** A failed point is left out of the point list unless the operator ticks "Include Points That Fail
QC" (``include_failed``); a cell R0 skips (touches the image border or the well wall, not exactly one
nucleus, no usable cytoplasm) gets no point at all, and the reason travels to the preview, the log, the
manifest and ``{base}.cells.csv``.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Callable, Iterable, Optional

import numpy as np

from raman.imaging import cell_path_points as _cpp
# The stamp key and the layouts the replay refuses are owned by the layer that replays (imaging), so it never
# imports this one; this module only writes them.
from raman.imaging.nucleus_points import CELL_LAYOUT_KEY, NO_REPLAY_LAYOUTS

LAYOUT_SPREAD = "spread"
LAYOUT_AG = "geodesic_A_to_G"
#: Version of the A–G ruleset in force (bumped by ``cell_path_points`` whenever a point would move).
AG_VERSION = int(_cpp.VERSION)
#: The A–G rules place at most this many points (A … G).
AG_MAX_POINTS = len(_cpp.LETTERS)
#: Key a LIVE cell carries once an A–G export has placed its points (value: :data:`AG_LAYOUT_ID`). Read by
#: the position replays (``nucleus_points.replay_refused``, ``point_provenance``), which must REFUSE such a
#: cell rather than re-run the old sampler on it — whatever module asks, with no new argument to thread.
#: Unlike the export-only ``well`` tag (which ``stamp_wells`` keeps off the live cells because it is
#: re-derived from geometry that can move), this is a historical fact about the cell's measured points:
#: written at export, restored from the session's ``exported_point_layout`` record (:func:`stamp_cells`),
#: and gone with the cell when it is re-segmented (the new cell has no measured points). The constant itself
#: is ``nucleus_points.CELL_LAYOUT_KEY`` (imported above).
if LAYOUT_AG not in NO_REPLAY_LAYOUTS:                   # the replay must refuse what this module places
    raise ImportError("nucleus_points.NO_REPLAY_LAYOUTS does not name the A–G layout")

#: The orange sentence when there is no nucleus layer at all.
NO_NUCLEUS_REASON = ("there is no nucleus layer — the A–G rules start from each cell's own nucleus, so "
                     "they need a nuclear stain (segment nuclei, or segment nucleus-seeded cells)")


def layout_id(name: str, version) -> str:
    """``"geodesic_A_to_G/1"`` — the layout and its version as one string (manifest, record, cache)."""
    return f"{name}/{int(version)}"


AG_LAYOUT_ID = layout_id(LAYOUT_AG, AG_VERSION)


def spread_layout_id() -> str:
    from raman.imaging import cell_sampling as _cs
    return layout_id(LAYOUT_SPREAD, _cs.SAMPLING_DESIGN)


def is_ag(lid) -> bool:
    """Is ``lid`` (a layout id, or None) the A–G layout, any version?"""
    return isinstance(lid, str) and lid.split("/", 1)[0] == LAYOUT_AG


def cell_is_ag(cell) -> bool:
    """Were this cell's measured points placed by the A–G rules (its :data:`CELL_LAYOUT_KEY`)?"""
    return isinstance(cell, dict) and is_ag(cell.get(CELL_LAYOUT_KEY))


def indexed_points(pts) -> list:
    """``[(k, x, y)]`` from a sampler's output: a ``(k, x, y)`` triple carries its own FIXED index (the A–G
    letter); a plain ``(x, y)`` pair takes its position in the list (the spread layout, ``p0 … p(n-1)``).
    The one reader every consumer goes through, so an index is never re-numbered by an ``enumerate``."""
    out = []
    for i, p in enumerate(pts or ()):
        if len(p) >= 3:
            out.append((int(p[0]), float(p[1]), float(p[2])))
        else:
            out.append((i, float(p[0]), float(p[1])))
    return out


def letter_of(k) -> Optional[str]:
    """The A–G letter of fixed point index ``k`` (None outside 0–6)."""
    k = int(k)
    return _cpp.LETTERS[k] if 0 <= k < AG_MAX_POINTS else None


def letter_rgb() -> dict:
    """``{fixed point index: (r, g, b)}`` — the spec's QC colours (A #3D358B … G #A11201) by letter index,
    for the on-screen preview."""
    out = {}
    for letter, hexc in _cpp.LETTER_COLORS.items():
        h = hexc.lstrip("#")
        out[_cpp.LETTER_INDEX[letter]] = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    return out


def choose_layout(nucleus_mask, *, image_shape=None, overview_factor=1) -> tuple:
    """``(layout name, reason)`` — :data:`LAYOUT_AG` with reason None when the session has a usable nucleus
    layer, else :data:`LAYOUT_SPREAD` and the reason the A–G rules cannot run (said in orange)."""
    if nucleus_mask is None:
        return LAYOUT_SPREAD, NO_NUCLEUS_REASON
    nm = np.asarray(nucleus_mask)
    if nm.ndim != 2:
        return LAYOUT_SPREAD, f"the nucleus layer is not a 2-D mask (shape {nm.shape})"
    if image_shape is not None and tuple(nm.shape) != tuple(image_shape)[:2]:
        return LAYOUT_SPREAD, (f"the nucleus layer ({nm.shape[1]}x{nm.shape[0]}) is not in the bright "
                               f"field's frame ({image_shape[1]}x{image_shape[0]})")
    try:
        fac = float(overview_factor or 1)
    except (TypeError, ValueError):
        fac = 1.0
    if fac != 1.0:
        return LAYOUT_SPREAD, (f"this is a restored mosaic shown at 1/{fac:g} — its nucleus layer is not "
                               f"in the cells' full-resolution frame")
    if not nm.any():
        return LAYOUT_SPREAD, "the nucleus layer is empty — no nuclei to start the A–G rules from"
    return LAYOUT_AG, None


def nucleus_signature(nucleus_mask) -> Optional[str]:
    """Identity of the nucleus layer the A–G points were placed on: SHA-1 of its shape and packed bits
    (19 ms for Well A1's 108-megapixel mask). None without a layer."""
    if nucleus_mask is None:
        return None
    nm = np.ascontiguousarray(np.asarray(nucleus_mask, dtype=bool))
    h = hashlib.sha1(repr(tuple(nm.shape)).encode())
    h.update(np.packbits(nm).tobytes())
    return h.hexdigest()


def params_dict(params: Optional[_cpp.PathParams] = None) -> dict:
    """The ruleset's parameters as a plain dict (``n_points`` left out: placement always computes all
    seven, and Points per Cell only takes the first n)."""
    d = asdict(params if params is not None else _cpp.PathParams())
    d.pop("n_points", None)
    return d


def params_digest(params: Optional[_cpp.PathParams] = None) -> str:
    return hashlib.sha1(json.dumps(params_dict(params), sort_keys=True).encode()).hexdigest()[:12]


def ag_variant(nuc_sig, params=None, include_failed=False, border_sig=None) -> str:
    """The sample-point cache's ``variant`` for the A–G layout: the layout id, the nucleus layer's
    signature, the parameters, the QC choice and the well geometry the border is taken from
    (:func:`border_signature`) — anything that changes which points a cell returns. The wells were added
    after review (2026-10-02): a circle dragged after segmenting moves the wall, so a cache from the old
    circle must be dropped, live and on reopen alike."""
    return (f"{AG_LAYOUT_ID}|nuc={str(nuc_sig or '')[:16]}|params={params_digest(params)}"
            f"|failed={1 if include_failed else 0}|wells={str(border_sig or '')[:16]}")


# ------------------------------------------------------------------------------------------ wells
#: R0's border reasons as the adapter names them. ``cell_path_points`` says "touches the image border or
#: well wall" for any border crop; :func:`place_ag` says which edge it was.
SKIP_IMAGE_BORDER = _cpp.SKIP_BORDER
SKIP_WALL = "touches the well wall"
SKIP_REGION_EDGE = "touches the edge of the segmented region"
#: A Cellpose cell in a circular well is cut where ``segment_mosaic.fill_outside_circle`` replaces the
#: image outside the circle, but its mask can end a few px short of that edge (one real A1 wall cell ended
#: 4.1 px inside r): it counts as cut when it reaches within ``max(floor, frac * r)`` of the circle —
#: ``0.002 r`` is 10 px on Well A1's r = 5192 px. A fraction of the well's own radius (a geometric ratio,
#: never µm), with a px floor as the rasterisation tolerance. Nucleus-seeded cells use the segmenter's own
#: inner band instead (``nucleus_seeded.WALL_BAND_FRAC``), exactly the inequality that stopped them.
CELLPOSE_WALL_TOL_FRAC = 0.002
CELLPOSE_WALL_TOL_FLOOR_PX = 2.0


def _seg_record(seg_params, well) -> dict:
    """The segmentation record that made ``well``'s cells: its own (``per_well``) or the slide's."""
    sp = seg_params if isinstance(seg_params, dict) else {}
    per = (sp.get("per_well") or {}).get(str(well)) if well is not None else None
    return per if isinstance(per, dict) else sp


def well_borders(slide_regions=None, slide_region_wells=None, seg_params=None) -> dict:
    """``{well: border spec or None}`` — where the segmenter cut each well's cells off, which is what
    "cut by the well wall" means for that well (Herb's decision 4; review 2026-10-02):

    * a circle segmented nucleus-seeded (or by an unrecorded method) — ``{"kind": "circle", "edge":
      "inner", cx, cy, r}``: beyond the segmenter's inner band ``r * (1 - WALL_BAND_FRAC)``;
    * a circle segmented by Cellpose (any other recorded ``model``) — ``"edge": "circle"``: beyond the
      physical circle less :data:`CELLPOSE_WALL_TOL_FRAC` of r;
    * a rectangle segmented PER REGION (nucleus-seeded always is when regions exist; Cellpose when its
      record says ``by_region``) — ``{"kind": "box", x0, y0, x1, y1}``: outside the integer crop
      ``well_source.apply_roi`` cut;
    * a rectangle segmented over the whole image, or unrecorded — None: the image edge alone."""
    out: dict = {}
    if not slide_regions:
        return out
    from raman.session.capture_split import normalize_well_shapes
    shapes = normalize_well_shapes(slide_region_wells)
    for well, box in sorted(slide_regions.items(), key=lambda kv: str(kv[0])):
        rec = _seg_record(seg_params, well)
        model = rec.get("model")
        circle = shapes.get(str(well))
        if circle is not None:
            edge = "inner" if model in (None, "nucleus_seeded") else "circle"
            out[str(well)] = {"kind": "circle", "edge": edge, "cx": float(circle["cx"]),
                              "cy": float(circle["cy"]), "r": float(circle["r"])}
            continue
        per_region = model == "nucleus_seeded" or (model is not None and rec.get("by_region") is True)
        try:
            x, y, w, h = (int(v) for v in tuple(box)[:4])
        except (TypeError, ValueError):
            per_region = False
        out[str(well)] = ({"kind": "box", "x0": x, "y0": y, "x1": x + w, "y1": y + h}
                          if per_region else None)
    return out


def border_signature(slide_regions=None, slide_region_wells=None, seg_params=None) -> str:
    """Identity of the well geometry the A–G border (and each cell's well) comes from: the regions and
    :func:`well_borders`. Part of the A–G identity everywhere a placement is reused — the layout epoch, the
    sample-point cache's variant, the export's design record — so moving a circle after segmenting can
    never leave points placed against the old wall (review 2026-10-02)."""
    regions = {}
    for well, box in (slide_regions or {}).items():
        try:
            regions[str(well)] = [round(float(v), 3) for v in tuple(box)[:4]]
        except (TypeError, ValueError):
            regions[str(well)] = repr(box)
    borders = {w: (None if b is None else {k: (round(v, 3) if isinstance(v, float) else v)
                                          for k, v in sorted(b.items())})
               for w, b in well_borders(slide_regions, slide_region_wells, seg_params).items()}
    if len(regions) == 1:
        # ONE well's NAME is not its geometry. Filing a one-well image renames its circle (A1 → B3, Herb's
        # 2026-10-02 decision) with the same box, the same circle and — re-keyed with it — the same
        # segmentation record, so the wall is unchanged; keyed by name, that rename read as "other wells"
        # and a re-export dropped the recorded positions of every point the earlier file holds (review
        # 2026-10-02). Several wells keep their names: there the name says WHICH region is which.
        regions = {"the one well": next(iter(regions.values()))}
        borders = {"the one well": next(iter(borders.values()))} if len(borders) == 1 else borders
    blob = json.dumps({"regions": regions, "borders": borders}, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()


def well_circles_for_cells(cells, slide_regions=None, slide_region_wells=None, seg_params=None) -> dict:
    """``{cell id: (well, border spec or None)}`` — the well each cell is in, by the export's own
    membership rule (``capture_split.stamp_wells``), and where that well's segmenter cut cells off
    (:func:`well_borders`; a circle's spec carries its ``cx`` / ``cy`` / ``r``). No wells, or a rectangle
    segmented over the whole image: ``(None or well, None)`` — the image edge alone bounds the cell."""
    out = {}
    if not slide_regions:
        for c in cells or ():
            if c.get("id") is not None:
                out[int(c["id"])] = (None, None)
        return out
    from raman.session.capture_split import normalize_well_shapes, stamp_wells
    shapes = normalize_well_shapes(slide_region_wells)
    borders = well_borders(slide_regions, slide_region_wells, seg_params)
    for c in stamp_wells(list(cells or ()), slide_regions, shapes or None):
        if c.get("id") is None:
            continue
        w = c.get("well")
        out[int(c["id"])] = (w, borders.get(str(w)) if w is not None else None)
    return out


def border_crop(spec, origin, shape) -> Optional[np.ndarray]:
    """True where the cell's well cut cells off (:func:`well_borders`), over a crop of ``shape`` at
    ``origin`` (``(row0, col0)`` in the frame); None when only the image edge bounds the cell."""
    if spec is None:
        return None
    r0, c0 = int(origin[0]), int(origin[1])
    yy, xx = np.ogrid[r0:r0 + int(shape[0]), c0:c0 + int(shape[1])]
    if spec.get("kind") == "box":
        return ((xx < int(spec["x0"])) | (xx >= int(spec["x1"]))
                | (yy < int(spec["y0"])) | (yy >= int(spec["y1"])))
    r = float(spec["r"])
    if spec.get("edge") == "circle":
        rin = r - max(CELLPOSE_WALL_TOL_FLOOR_PX, CELLPOSE_WALL_TOL_FRAC * r)
    else:
        from raman.imaging.nucleus_seeded import WALL_BAND_FRAC
        rin = r * (1.0 - WALL_BAND_FRAC)
    return (xx - float(spec["cx"])) ** 2 + (yy - float(spec["cy"])) ** 2 > rin * rin


def wall_border_crop(circle, origin, shape) -> Optional[np.ndarray]:
    """True beyond the segmenter's inner wall band of ``circle`` over a crop of ``shape`` at ``origin``
    (``(row0, col0)`` in the frame) — the same inequality ``nucleus_seeded`` stops a cell at."""
    if circle is None:
        return None
    return border_crop({"kind": "circle", "edge": "inner", "cx": circle["cx"], "cy": circle["cy"],
                        "r": circle["r"]}, origin, shape)


def _edge_reason(spec) -> str:
    return SKIP_REGION_EDGE if (spec or {}).get("kind") == "box" else SKIP_WALL


# ------------------------------------------------------------------------------------------ placement
@dataclass
class AGCell:
    """One cell's A–G result in the app's frame: ``points`` letter -> the R10 record of
    ``cell_path_points`` (``row`` / ``col`` full-resolution px), ``flags`` its cell flags, ``skip_reason``
    R0's reason (None when placed), ``well`` the well it was judged in, ``digest`` the hash of its exact
    inputs (raster, own nucleus, border, image size, parameters)."""
    cell_id: int
    skip_reason: Optional[str]
    points: dict
    flags: dict
    well: Optional[str] = None
    digest: str = ""
    path: Any = field(default=None, repr=False)

    def letters(self, n: int, include_failed: bool) -> list:
        """The letters this cell gives for Points per Cell ``n``: the first n of A–G (R9), minus those that
        failed QC unless ``include_failed``."""
        out = []
        for letter in _cpp.LETTERS[:max(0, min(int(n), AG_MAX_POINTS))]:
            rec = self.points.get(letter)
            if rec is None or (rec["failed"] and not include_failed):
                continue
            out.append(letter)
        return out

    def failed_letters(self, n: int) -> list:
        return [k for k in _cpp.LETTERS[:max(0, min(int(n), AG_MAX_POINTS))]
                if self.points.get(k) is not None and self.points[k]["failed"]]

    def xy(self, letter) -> tuple:
        rec = self.points[letter]
        return float(rec["col"]), float(rec["row"])


def _digest(*parts) -> str:
    h = hashlib.sha1()
    for p in parts:
        if isinstance(p, np.ndarray):
            a = np.ascontiguousarray(p)
            h.update(repr((a.shape, str(a.dtype))).encode())
            h.update(np.packbits(a).tobytes() if a.dtype == bool else a.tobytes())
        else:
            h.update(repr(p).encode())
    return h.hexdigest()


def _inputs(cells, nucleus_mask, ids, all_cells, wells, params):
    """``[(cid, cell crop, own-nucleus crop, origin, border crop or None, well, digest, border spec)]`` for
    ``ids``, plus ``{cid: reason}`` for cells with no usable outline in frame. The digest covers every input
    of the placement AND what is reported with it (the well's name, and the KIND of border, which names a
    skipped cell's edge), so a reused result is exactly the one a fresh placement would give. The border
    enters as its crop over the cell, not as the well's circle: a circle moved after segmenting then
    places again only the cells whose crop it changed (the few near the wall), and reuses the rest."""
    from raman.imaging import nucleus_link as _nl
    nm = np.asarray(nucleus_mask, dtype=bool)
    by_id = {int(c["id"]): c for c in cells if isinstance(c, dict) and c.get("id") is not None}
    want = [i for i in sorted({int(i) for i in ids}) if i in by_id]
    own = _nl.own_nucleus_masks(all_cells if all_cells is not None else cells, nm, want)
    pd_ = params_digest(params)
    items, bad = [], {}
    for cid in want:
        ras = _nl.cell_raster(by_id[cid], nm.shape)
        if ras is None or cid not in own:
            bad[cid] = "no usable outline in the image"
            continue
        m, origin = ras
        got = own.get(cid)
        nuc = np.zeros_like(m) if got is None else got[0]
        if got is not None and (tuple(got[1]) != tuple(origin) or got[0].shape != m.shape):
            raise RuntimeError(f"cell {cid}: own-nucleus frame {got[1]} {got[0].shape} differs from the "
                               f"cell raster {origin} {m.shape}")
        well, spec = (wells or {}).get(cid, (None, None))
        border = border_crop(spec, origin, m.shape)
        dg = _digest(m, tuple(origin), nuc, border if border is not None else "no-wall",
                     tuple(nm.shape), pd_, ("well", None if well is None else str(well)),
                     ("border_kind", None if spec is None else spec.get("kind")))
        items.append((cid, m, nuc, tuple(origin), border, well, dg, spec))
    return items, bad


def _at_image_edge(m, origin, shape) -> bool:
    """Does the cell raster ``m`` (top-left at ``origin``) reach the image's edge? — ``place_cells``'s own
    test with ``image_shape``, asked again to say WHICH border a skipped cell touched."""
    rr = np.flatnonzero(m.any(axis=1)) + int(origin[0])
    cc = np.flatnonzero(m.any(axis=0)) + int(origin[1])
    return bool(rr.size) and bool(rr[0] <= 0 or cc[0] <= 0 or rr[-1] >= int(shape[0]) - 1
                                  or cc[-1] >= int(shape[1]) - 1)


#: How many cells :func:`place_ag` places between two questions to ``stop`` (~25 ms a cell on Well A1).
_STOP_EVERY = 16


def select_placed(placed: dict, ids) -> dict:
    """``{cell id: AGCell}`` for ``ids`` out of a placement of MORE cells (``placed``, every cell of the frame) —
    the very objects, in the very order, that ``place_ag(cells, nm, ids, reuse=placed)`` returns when nothing it
    hashes has changed (its skipped-for-no-outline cells first, then the rest, each run in id order), without
    hashing a cell again. The caller vouches that nothing has changed (``seg_finish.Ready.ag_for``)."""
    want = [cid for cid in sorted({int(i) for i in ids}) if cid in placed]
    out = {cid: placed[cid] for cid in want if not placed[cid].digest}
    out.update((cid, placed[cid]) for cid in want if placed[cid].digest)
    return out


def place_ag(cells, nucleus_mask, ids=None, *, all_cells=None, wells=None,
             params: Optional[_cpp.PathParams] = None, reuse: Optional[dict] = None, stop=None) -> Optional[dict]:
    """``{cell id: AGCell}`` — the A–G rules on the app's cells (``ids``; default every cell).

    ``all_cells`` — every cell of the frame (default ``cells``): whose nucleus a nucleus is depends on all
    of them. ``wells`` — :func:`well_circles_for_cells`. ``reuse`` — a previous result ``{cid: AGCell}``:
    a cell whose input digest is unchanged is taken from it rather than placed again (placement is ~20 ms
    a cell; the inputs are hashed exactly, so a reused result is the one placement would give).

    ``stop()`` (optional) is asked every :data:`_STOP_EVERY` cells placed — Segment Cells places on its
    worker, where Cancel must be answered — and None is returned once it says True. Each cell is placed on
    its own, so placing in runs gives exactly what one call gives."""
    P = replace(params if params is not None else _cpp.PathParams(), n_points=AG_MAX_POINTS)
    if ids is None:
        ids = [c["id"] for c in cells if isinstance(c, dict) and c.get("id") is not None]
    items, bad = _inputs(cells, nucleus_mask, ids, all_cells, wells, P)
    out = {}
    for cid, why in bad.items():
        out[cid] = AGCell(cid, why, {}, _cpp._new_flags(skip_reason=why))
    todo = []
    for it in items:
        prev = (reuse or {}).get(it[0])
        if prev is not None and prev.digest == it[6]:
            out[it[0]] = prev
        else:
            todo.append(it)
    shape = np.shape(nucleus_mask)
    placed = []
    for i in range(0, len(todo), _STOP_EVERY):
        if stop is not None and stop():
            return None
        placed += _cpp.place_cells([(cid, m, nuc, origin, border)
                                    for cid, m, nuc, origin, border, _w, _d, _s in todo[i:i + _STOP_EVERY]],
                                   P, image_shape=(int(shape[0]), int(shape[1])))
    for (cid, m, _n, origin, _b, well, dg, spec), pl in zip(todo, placed):
        if pl.flags.get("skip_reason") == _cpp.SKIP_BORDER_OR_WALL:
            # Which edge: the image's, or where this well's segmenter cut cells off (well_borders).
            pl.flags["skip_reason"] = (SKIP_IMAGE_BORDER if _at_image_edge(m, origin, shape)
                                       else _edge_reason(spec))
        out[cid] = AGCell(int(cid), pl.flags.get("skip_reason"), pl.points, pl.flags, well, dg,
                          pl.path)
    return out


# ------------------------------------------------------------------------------------------ layouts
class SpreadLayout:
    """The old spread layout (``cell_sampling`` design 2), as the planner's layout object. ``note`` is why
    the A–G rules are not in use (said in orange); the planner then behaves exactly as it always did."""
    is_ag = False

    def __init__(self, note: Optional[str] = None, um_per_px=None):
        self.id = spread_layout_id()
        self.note = note
        self.um_per_px = um_per_px

    @property
    def variant(self):
        return self.um_per_px


class AGLayout:
    """The A–G layout over a resolved store ``{cid: AGCell}``, as the planner's layout object.

    ``resolver(ids)`` (optional) places cells the store does not hold yet and returns them; the window
    passes its own, so a cell asked for late (e.g. one included again) is placed the same way."""
    is_ag = True
    note = None

    def __init__(self, store: dict, *, nucleus_sig=None, params=None, include_failed=False,
                 resolver: Optional[Callable] = None, border_sig=None):
        self.id = AG_LAYOUT_ID
        self.store = store
        self.nucleus_sig = nucleus_sig
        self.border_sig = border_sig
        self.params = params if params is not None else _cpp.PathParams()
        self.include_failed = bool(include_failed)
        self._resolver = resolver
        self.variant = ag_variant(nucleus_sig, self.params, self.include_failed, border_sig)

    def cell(self, cid) -> Optional[AGCell]:
        cid = int(cid)
        got = self.store.get(cid)
        if got is None and self._resolver is not None:
            got = (self._resolver([cid]) or {}).get(cid)
            if got is not None:
                self.store[cid] = got
        return got

    def points(self, cell, n) -> list:
        """``[(k, x, y)]`` this cell gives at Points per Cell ``n``, letters in A→G (visit) order; ``[]`` for
        a skipped cell."""
        if not isinstance(cell, dict) or cell.get("id") is None:
            return []
        ag = self.cell(cell["id"])
        if ag is None or ag.skip_reason:
            return []
        return [(_cpp.LETTER_INDEX[k], *ag.xy(k)) for k in ag.letters(n, self.include_failed)]

    def skipped(self, ids) -> dict:
        """``{cid: R0 reason}`` for the cells among ``ids`` that get no point."""
        out = {}
        for cid in ids:
            ag = self.cell(cid)
            if ag is None:
                out[int(cid)] = "not in the current segmentation"
            elif ag.skip_reason:
                out[int(cid)] = ag.skip_reason
        return out

    def failed(self, ids, n) -> dict:
        """``{cid: [letters that failed QC among the first n]}`` (placed cells only, non-empty lists)."""
        out = {}
        for cid in ids:
            ag = self.cell(cid)
            if ag is not None and not ag.skip_reason:
                f = ag.failed_letters(n)
                if f:
                    out[int(cid)] = f
        return out

    def shortfall_reason(self, cid, npts) -> str:
        """Why cell ``cid`` gets fewer than ``npts`` points — QC failures left out, or more asked for than
        the seven the rules define."""
        ag = self.cell(cid)
        if ag is None:
            return "not in the current segmentation"
        if ag.skip_reason:
            return f"skipped by the A–G rules: {ag.skip_reason}"
        bits = []
        failed = ag.failed_letters(npts)
        if failed and not self.include_failed:
            why = []
            for k in failed:
                for r in ag.points[k]["reasons"]:
                    if r not in why:
                        why.append(r)
            bits.append(f"{', '.join(failed)} failed QC ({'; '.join(why)}) and "
                        f"{'is' if len(failed) == 1 else 'are'} left out — tick “Include Points That "
                        f"Fail QC” to acquire {'it' if len(failed) == 1 else 'them'}")
        if int(npts) > AG_MAX_POINTS:
            bits.append(f"the A–G rules define {AG_MAX_POINTS} points per cell")
        return "; ".join(bits) or "reason unavailable"

    def design(self, ids, npts, detail=True) -> dict:
        """The manifest's ``sampling_design`` for the A–G layout over the cells ``ids`` the plan staged:
        the layout, its version and parameters, the QC choice, the nucleus layer's signature, and the
        counts — placed, skipped by reason, points that failed QC (left out or included). Per cell (with
        ``detail``): the skip reasons, the failed letters and the notes."""
        ids = sorted({int(i) for i in ids})
        skipped = self.skipped(ids)
        failed = self.failed([i for i in ids if i not in skipped], npts)
        by_reason: dict = {}
        for why in skipped.values():
            by_reason[why] = by_reason.get(why, 0) + 1
        n_failed = sum(len(v) for v in failed.values())
        notes: dict = {}
        for cid in ids:
            ag = self.store.get(cid)
            if ag is not None and not ag.skip_reason:
                for note in ag.flags.get("notes") or ():
                    notes[note] = notes.get(note, 0) + 1
        out = {"design": self.id, "layout": LAYOUT_AG, "version": AG_VERSION,
               "params": {**params_dict(self.params), "n_points": int(min(int(npts), AG_MAX_POINTS))},
               "include_failed_points": self.include_failed,
               "nucleus_signature": self.nucleus_sig,
               "border_signature": self.border_sig,
               "floor_source": "none", "floor_um": None,
               "n_cells": len(ids), "n_cells_placed": len(ids) - len(skipped),
               "n_cells_skipped": len(skipped), "skipped_by_reason": dict(sorted(by_reason.items())),
               "n_points_failed_qc": n_failed,
               "n_points_failed_qc_excluded": 0 if self.include_failed else n_failed,
               "n_points_failed_qc_included": n_failed if self.include_failed else 0,
               "notes": dict(sorted(notes.items()))}
        if detail:
            out["skipped_cells"] = {str(k): v for k, v in sorted(skipped.items())}
            out["failed_points_by_cell"] = {
                str(k): {letter: list(self.store[k].points[letter]["reasons"]) for letter in v}
                for k, v in sorted(failed.items())}
        return out


def skip_reason_counts(skipped: dict) -> dict:
    """``{R0 reason: n cells}`` of ``{cell id: reason}``, most frequent first (then alphabetical)."""
    out: dict = {}
    for why in (skipped or {}).values():
        out[why] = out.get(why, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def skipped_text(by_reason: dict, limit: int = 4) -> str:
    """``"32 touch the image border or well wall, 3 do not contain exactly one nucleus (found 2)"``."""
    items = sorted((by_reason or {}).items(), key=lambda kv: (-kv[1], kv[0]))
    shown = [f"{n} {_reason_phrase(why, n)}" for why, n in items[:limit]]
    if len(items) > limit:
        shown.append(f"{sum(n for _w, n in items[limit:])} for other reasons")
    return ", ".join(shown)


def _reason_phrase(why: str, n: int) -> str:
    """R0's reason as a verb phrase after a count ("32 touch the image border or well wall")."""
    w = str(why)
    one = int(n) == 1
    for singular, plural in (("touches ", "touch "), ("does not ", "do not ")):
        if w.startswith(singular):
            return w if one else plural + w[len(singular):]
    if w.startswith("no "):
        return ("has " if one else "have ") + w
    if w.startswith("not "):
        return ("is " if one else "are ") + w
    return f"skipped ({w})"


# ------------------------------------------------------------------------------------------ sidecars
#: Columns of ``{base}.points.csv``: the written point (its name as in the point list, its well, the stage
#: coordinates exactly as written), the A–G record (R10: px and r_n / h_max-relative), and REPORT-ONLY
#: micrometre columns (blank without a scale) — none of which ever moved a point. ``written`` is 0 for a
#: point that failed QC and was LEFT OUT (no name, no stage coordinates): R10 records every point the
#: rules placed among the first n, so where E or F would have gone is in the file (review 2026-10-02).
POINT_SIDECAR_COLUMNS: tuple = (
    "point_name", "written", "well", "cell_id", "label", "priority", "point_index", "row", "col", "x_px",
    "y_px",
    "stage_x_um", "stage_y_um", "compartment", "arc_rn", "pos", "edge_hmax", "straightness", "r_n_px",
    "h_max_px", "S_px", "failed", "reasons", "included_although_failed", "cell_failures", "cell_notes",
    "arc_um", "edge_um", "r_n_um", "h_max_um", "S_um", "nearest_written_neighbour_um", "spacing_notes")
CELL_SIDECAR_COLUMNS: tuple = (
    "cell_id", "well", "skip_reason", "n_points_requested", "n_points_written", "letters_written",
    "letters_failed_qc", "failures", "notes", "r_n_px", "h_max_px", "S_px", "straightness", "b_mode_used",
    "end_row", "end_col", "runner_up_end_row", "runner_up_end_col", "version", "r_n_um", "h_max_um", "S_um")


def _um(v_px, umpp):
    if v_px is None or umpp is None:
        return None
    return float(v_px) * float(umpp)


def _record_columns(row: dict, rec: dict, um_per_px) -> dict:
    """Fill ``row`` with a point's A–G record (R10) and its REPORT-ONLY µm columns."""
    for key in ("priority", "row", "col", "compartment", "arc_rn", "pos", "edge_hmax", "straightness",
                "r_n_px", "h_max_px", "S_px", "failed", "reasons", "cell_failures", "cell_notes"):
        row[key] = rec.get(key)
    row["x_px"], row["y_px"] = rec.get("col"), rec.get("row")
    rn, hm = rec.get("r_n_px"), rec.get("h_max_px")
    row["arc_um"] = _um(None if rec.get("arc_rn") is None or rn is None else rec["arc_rn"] * rn, um_per_px)
    row["edge_um"] = _um(None if rec.get("edge_hmax") is None or hm is None else rec["edge_hmax"] * hm,
                         um_per_px)
    row["r_n_um"], row["h_max_um"] = _um(rn, um_per_px), _um(hm, um_per_px)
    row["S_um"] = _um(rec.get("S_px"), um_per_px)
    return row


def left_out_point_rows(store: dict, ids, written: dict, npts, *, um_per_px=None) -> list:
    """One row per point of the first ``npts`` letters that the rules placed but that FAILED QC and was
    left out of the point list (``written``: ``{cid: [letters written]}``), for the staged, placed cells
    ``ids`` in id then letter order: no name, no stage coordinates, ``written`` 0, ``failed`` 1 — where the
    point would have gone, for the operator's judgement (review 2026-10-02: with the QC box off, a failed
    E or F was in no file at all)."""
    rows = []
    for cid in sorted({int(i) for i in ids}):
        ag = store.get(cid)
        if ag is None or ag.skip_reason:
            continue
        done = set(written.get(cid) or ())
        for letter in ag.failed_letters(npts):
            if letter in done:
                continue
            row = {"point_name": "", "written": False, "well": ag.well or "", "cell_id": cid, "label": letter,
                   "point_index": _cpp.LETTER_INDEX[letter], "stage_x_um": None, "stage_y_um": None,
                   "included_although_failed": False, "nearest_written_neighbour_um": None,
                   "spacing_notes": []}
            rows.append(_record_columns(row, ag.points[letter], um_per_px))
    return rows


def point_sidecar_rows(targets, store: dict, *, um_per_px=None, laser_spot_um=None, fit_rms_um=None) -> list:
    """One row per written CELL target (``TargetPoint`` list, as written), in file order. The A–G record of
    each comes from ``store`` by its cell id and the letter of its fixed index. ``spacing_notes`` names a
    written neighbour (the cell's points in A, D, C, B, E, F, G route order) closer than the laser spot or
    than the landmark fit RMS — distances from the STAGE coordinates as written, so they are facts about
    the file. Report only: nothing here moved a point."""
    from raman.session.pointlist_results import parse_point_name, strip_well
    if laser_spot_um is None:
        from raman.analysis.cell_spectra_figure import DEFAULT_LASER_SPOT_UM as laser_spot_um
    rows, by_cell = [], {}
    for t in targets:
        if getattr(t, "kind", "cell") != "cell":
            continue
        well, bare = strip_well(t.name)
        p = parse_point_name(bare)
        cid, k = int(t.source_label), int(p.sub_point)
        letter = letter_of(k)
        ag = store.get(cid)
        rec = (ag.points.get(letter) if (ag is not None and letter is not None) else None) or {}
        row = {"point_name": t.name, "written": True, "well": well or "", "cell_id": cid, "label": letter,
               "point_index": k, "stage_x_um": float(t.x_um), "stage_y_um": float(t.y_um)}
        _record_columns(row, rec, um_per_px)
        row["included_although_failed"] = bool(rec.get("failed"))
        rows.append(row)
        by_cell.setdefault(cid, []).append(row)
    order = {k: i for i, k in enumerate(_cpp.SPATIAL_ORDER)}
    for cid, rs in by_cell.items():
        rs_sorted = sorted(rs, key=lambda r: order.get(r["label"], 99))
        for r in rs:
            notes, best = [], None
            for o in rs_sorted:
                if o is r:
                    continue
                d = math.hypot(o["stage_x_um"] - r["stage_x_um"], o["stage_y_um"] - r["stage_y_um"])
                best = d if best is None else min(best, d)
            i = rs_sorted.index(r)
            for j in (i - 1, i + 1):
                if 0 <= j < len(rs_sorted):
                    o = rs_sorted[j]
                    d = math.hypot(o["stage_x_um"] - r["stage_x_um"], o["stage_y_um"] - r["stage_y_um"])
                    if laser_spot_um and d < float(laser_spot_um):
                        notes.append(f"{d:.2f} um from {o['label']}: closer than the "
                                     f"{float(laser_spot_um):g} um laser spot")
                    if fit_rms_um and d < float(fit_rms_um):
                        notes.append(f"{d:.2f} um from {o['label']}: closer than the landmark fit RMS "
                                     f"{float(fit_rms_um):.2f} um")
            r["nearest_written_neighbour_um"] = best
            r["spacing_notes"] = notes
    return rows


def cell_sidecar_rows(store: dict, ids, written: dict, npts, *, um_per_px=None) -> list:
    """One row per cell the export STAGED (``ids``: written AND skipped), in id order: R0's reason for a
    skipped cell, the letters written (``written``: ``{cid: [letters]}``) and those that failed QC, the
    cell's flags, and REPORT-ONLY µm (blank without a scale). The only machine-readable record of which
    cells got no points and why."""
    rows = []
    for cid in sorted({int(i) for i in ids}):
        ag = store.get(cid)
        f = (ag.flags if ag is not None else {}) or {}
        end, ru = f.get("end"), f.get("runner_up_end")
        lw = list(written.get(cid) or [])
        rows.append({
            "cell_id": cid, "well": (ag.well if ag is not None else None) or "",
            "skip_reason": (ag.skip_reason if ag is not None else "not in the current segmentation"),
            "n_points_requested": int(min(int(npts), AG_MAX_POINTS)), "n_points_written": len(lw),
            "letters_written": lw,
            "letters_failed_qc": (ag.failed_letters(npts) if ag is not None and not ag.skip_reason else []),
            "failures": list(f.get("failures") or []), "notes": list(f.get("notes") or []),
            "r_n_px": f.get("r_n"), "h_max_px": f.get("h_max"), "S_px": f.get("S"),
            "straightness": f.get("straightness"), "b_mode_used": f.get("b_mode_used"),
            "end_row": None if end is None else end[0], "end_col": None if end is None else end[1],
            "runner_up_end_row": None if ru is None else ru[0],
            "runner_up_end_col": None if ru is None else ru[1],
            "version": f.get("version", AG_VERSION),
            "r_n_um": _um(f.get("r_n"), um_per_px), "h_max_um": _um(f.get("h_max"), um_per_px),
            "S_um": _um(f.get("S"), um_per_px)})
    return rows


def _write(rows: Iterable[dict], path: str, columns) -> str:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(columns)
        for row in rows:
            w.writerow([_cpp._cell_text(row.get(k)) for k in columns])
    return path


def write_sidecars(base: str, targets, store: dict, staged_ids, npts, *, um_per_px=None,
                   fit_rms_um=None) -> tuple:
    """Write ``{base}.points.csv`` and ``{base}.cells.csv`` beside a point list ``{base}.csv``; returns the
    two paths. ``targets``: what the point list holds (cells are read, blanks skipped); ``staged_ids``: every
    cell the plan staged, skipped ones included. The points file holds the written points in file order
    (``written`` 1), then the points QC left out (``written`` 0; :func:`left_out_point_rows`)."""
    prow = point_sidecar_rows(targets, store, um_per_px=um_per_px, fit_rms_um=fit_rms_um)
    written: dict = {}
    for r in prow:
        written.setdefault(int(r["cell_id"]), []).append(r["label"])
    prow = prow + left_out_point_rows(store, staged_ids, written, npts, um_per_px=um_per_px)
    crow = cell_sidecar_rows(store, staged_ids, written, npts, um_per_px=um_per_px)
    return (_write(prow, f"{base}.points.csv", POINT_SIDECAR_COLUMNS),
            _write(crow, f"{base}.cells.csv", CELL_SIDECAR_COLUMNS))


# ------------------------------------------------------------------------------------------ QC overlay
#: Side of one QC-overlay field, in full-resolution px. A whole 40x well (11.5k px) squeezed into one
#: picture makes the letters and flags unreadable, so the export writes one PNG per field of about this
#: size (each cell drawn whole in the field its centroid falls in), at the image's own pixel size.
QC_FIELD_PX = 2000


def qc_fields(store: dict, cells, ids, image_shape, field_px: int = QC_FIELD_PX) -> list:
    """``[(name, (row0, col0, row1, col1), [cell ids])]`` — the QC-overlay fields of the cells ``ids``: a
    grid of ``field_px`` squares by cell centroid, each field's window grown to hold its cells' outlines
    whole (clipped to the image). Fields with no cell are not listed. Deterministic, by grid position."""
    by_id = {int(c["id"]): c for c in cells if isinstance(c, dict) and c.get("id") is not None}
    H, W = int(image_shape[0]), int(image_shape[1])
    grid: dict = {}
    for cid in sorted({int(i) for i in ids}):
        c = by_id.get(cid)
        if c is None or store.get(cid) is None:
            continue
        key = (int(float(c["y"]) // field_px), int(float(c["x"]) // field_px))
        grid.setdefault(key, []).append(cid)
    out = []
    for (gr, gc), cids in sorted(grid.items()):
        r0, c0 = gr * field_px, gc * field_px
        r1, c1 = min(H, r0 + field_px), min(W, c0 + field_px)
        for cid in cids:
            pts = np.asarray(by_id[cid].get("outline") or [[by_id[cid]["x"], by_id[cid]["y"]]], float)
            r0 = min(r0, int(np.floor(pts[:, 1].min())) - 4)
            c0 = min(c0, int(np.floor(pts[:, 0].min())) - 4)
            r1 = max(r1, int(np.ceil(pts[:, 1].max())) + 5)
            c1 = max(c1, int(np.ceil(pts[:, 0].max())) + 5)
        out.append((f"r{gr:02d}_c{gc:02d}", (max(0, r0), max(0, c0), min(H, r1), min(W, c1)), cids))
    return out


def qc_crops(cells, nucleus_mask, ids, *, all_cells=None) -> dict:
    """``{cid: (cell raster, own-nucleus crop, (row0, col0))}`` for the QC overlay — each re-derived exactly
    as :func:`place_ag` derived them (``nucleus_link.cell_raster`` / ``own_nucleus_masks`` over every
    cell), once for all ``ids``."""
    from raman.imaging import nucleus_link as _nl
    nm = np.asarray(nucleus_mask, dtype=bool)
    by_id = {int(c["id"]): c for c in cells if isinstance(c, dict) and c.get("id") is not None}
    want = [i for i in sorted({int(i) for i in ids}) if i in by_id]
    own = _nl.own_nucleus_masks(all_cells if all_cells is not None else cells, nm, want)
    out = {}
    for cid in want:
        ras = _nl.cell_raster(by_id[cid], nm.shape)
        if ras is None:
            continue
        m, org = ras
        got = own.get(cid)
        out[cid] = (m, np.zeros_like(m) if got is None else got[0], (int(org[0]), int(org[1])))
    return out


def qc_placements(store: dict, crops: dict, ids, npts, *, origin=(0, 0)) -> list:
    """``cell_path_points.CellPlacement`` records of the cells ``ids`` for ``render_qc_overlay``, shifted so
    ``origin`` (``(row0, col0)`` of the field's window) is (0, 0): each cell's raster and own nucleus
    (``crops``, :func:`qc_crops`), its path, its flags, and its first ``npts`` letters (a failed one is
    drawn as an X). A skipped cell is drawn too, with its reason."""
    o = np.asarray([int(origin[0]), int(origin[1])], float)
    keep = set(_cpp.LETTERS[:max(0, min(int(npts), AG_MAX_POINTS))])
    out = []
    for cid in sorted({int(i) for i in ids}):
        if cid not in crops or store.get(cid) is None:
            continue
        m, nuc, org = crops[cid]
        ag = store[cid]
        pts = {}
        for letter, rec in ag.points.items():
            if letter in keep:
                pts[letter] = dict(rec, row=float(rec["row"]) - o[0], col=float(rec["col"]) - o[1])
        path = np.asarray(ag.path if ag.path is not None else np.zeros((0, 2)), float)
        out.append(_cpp.CellPlacement(cid, (int(org[0] - o[0]), int(org[1] - o[1])), pts,
                                      (path - o) if path.size else path.reshape(0, 2), dict(ag.flags), m,
                                      nuc))
    return out


def write_qc_overlays(base: str, image, store: dict, cells, nucleus_mask, ids, npts, *, all_cells=None,
                      field_px: int = QC_FIELD_PX) -> list:
    """Write the spec's QC overlay (Output 3) beside a point list: ``{base}.qc/<field>.png``, one per field
    of :func:`qc_fields` — each cell's outline (white) and own nucleus (black), its path dashed, its first
    ``npts`` letters with their labels in the spec's colours, a FAILED point as an X, and its flags (a
    skipped cell with its reason) — over the bright field. Returns the written paths relative to the point
    list's folder (``"<base name>.qc/r00_c01.png"``)."""
    import os
    img = np.asarray(image)
    folder = f"{base}.qc"
    os.makedirs(folder, exist_ok=True)
    rel = os.path.basename(folder)
    fields = qc_fields(store, cells, ids, img.shape[:2], field_px)
    crops = qc_crops(cells, nucleus_mask, [c for _n, _w, cids in fields for c in cids], all_cells=all_cells)
    out = []
    for name, (r0, c0, r1, c1), cids in fields:
        pls = qc_placements(store, crops, cids, npts, origin=(r0, c0))
        path = os.path.join(folder, f"{name}.png")
        _cpp.render_qc_overlay(img[r0:r1, c0:c1], pls, path, max_side=max(field_px, r1 - r0, c1 - c0),
                               title=f"{os.path.basename(base)} — field {name} (rows {r0}–{r1}, "
                                     f"cols {c0}–{c1})")
        out.append(f"{rel}/{name}.png")
    return out


def export_design(layout, npts, seg_signature=None) -> dict:
    """The design record of one export (what ``exported_point_layout`` keeps per cell): the layout and its
    version, Points per Cell, the segmentation's signature, and — A–G — the parameters, the QC choice and
    the nucleus layer's signature; — spread — the µm/px it placed with and why the A–G rules were not used."""
    if layout is not None and getattr(layout, "is_ag", False):
        d = {"design": layout.id, "layout": LAYOUT_AG, "version": AG_VERSION,
             "params": params_dict(layout.params), "include_failed_points": bool(layout.include_failed),
             "nucleus_signature": layout.nucleus_sig,
             "border_signature": getattr(layout, "border_sig", None)}
    else:
        sid = spread_layout_id()
        d = {"design": sid, "layout": LAYOUT_SPREAD, "version": int(sid.split("/")[1]),
             "um_per_px": getattr(layout, "um_per_px", None), "why_not_a_to_g": getattr(layout, "note", None)}
    d.update(points_per_cell=int(npts), seg_signature=seg_signature)
    return d


_CANON_RE = re.compile(r"^c(\d+)_p\d+$")


#: The parts of an A–G export's design record that decide WHERE its letters are (Points per Cell and the
#: QC choice only decide WHICH letters are written). Not the segmentation signature: it changes with any
#: cell's exclusion, which moves no A–G point (a cell's own nucleus is judged against every cell, excluded
#: ones included); a cell whose own geometry changed is caught by its shared letters' pixels instead
#: (:func:`replaced_point_names`).
PLACEMENT_KEYS: tuple = ("design", "layout", "version", "params", "nucleus_signature", "border_signature")


def design_of_cell(record: Optional[dict], cid) -> Optional[dict]:
    """The design record the session's ``exported_point_layout`` holds for cell ``cid`` (None if never)."""
    rec = record or {}
    key = (rec.get("by_cell") or {}).get(str(int(cid)))
    d = (rec.get("designs") or {}).get(key) if key else None
    return d if isinstance(d, dict) else None


def same_placement(a: Optional[dict], b: Optional[dict]) -> bool:
    """Did two A–G design records place their letters at the same pixels (:data:`PLACEMENT_KEYS`)?"""
    if not (isinstance(a, dict) and isinstance(b, dict)):
        return False
    return all(a.get(k) == b.get(k) for k in PLACEMENT_KEYS)


def replaced_point_names(exported_px: dict, record: Optional[dict], design: dict, cell_ids,
                         planned_px: Optional[dict] = None) -> set:
    """The names in the session's ``exported_point_px`` that this export REPLACES rather than updates —
    every earlier entry of a cell whose earlier positions no longer hold:

    * an A–G cell exported again with the A–G rules from CHANGED inputs — another ruleset version, other
      parameters, another nucleus layer, other wells (:data:`PLACEMENT_KEYS`), or its own geometry (a
      letter both exports write at a different pixel: ``planned_px`` against the record) — or first
      exported with another layout. A cell exported again from the SAME inputs keeps every entry: its
      letters are fixed, so an older ``p6`` is exactly where the earlier file sent the laser, and a
      re-export at fewer points per cell must not delete the position of a point that earlier file holds
      (review 2026-10-02 — the merge joins each spectrum to its position by name, so a deleted ``p6`` left
      that file's G unplaced);
    * a cell exported with the spread layout after an A–G export. A spread cell exported again with the
      spread layout keeps the update-in-place behaviour it always had."""
    ids = {int(i) for i in cell_ids}
    old_by_cell: dict = {}
    for name, xy in (exported_px or {}).items():
        m = _CANON_RE.match(str(name))
        if m and int(m.group(1)) in ids:
            old_by_cell.setdefault(int(m.group(1)), {})[name] = xy
    again = set()
    for cid, old_px in old_by_cell.items():
        old = design_of_cell(record, cid)
        if design.get("layout") == LAYOUT_AG:
            moved = any(name in (planned_px or {})
                        and (abs(float(planned_px[name][0]) - float(xy[0])) > 1e-6
                             or abs(float(planned_px[name][1]) - float(xy[1])) > 1e-6)
                        for name, xy in old_px.items())
            if moved or not same_placement(old, design):
                again.add(cid)
        elif old is not None and old.get("design") != design.get("design"):
            again.add(cid)
    return {name for cid in again for name in old_by_cell[cid]}


def drop_replaced_points(exported_px: dict, record: Optional[dict], design: dict, cell_ids,
                         planned_px: Optional[dict] = None) -> dict:
    """A copy of the session's ``exported_point_px`` without :func:`replaced_point_names`."""
    gone = replaced_point_names(exported_px, record, design, cell_ids, planned_px)
    return {name: xy for name, xy in (exported_px or {}).items() if name not in gone}


def design_key(design: dict) -> str:
    """A short stable key for one export's design record (the session's ``exported_point_layout``)."""
    return hashlib.sha1(json.dumps(design, sort_keys=True, default=str).encode()).hexdigest()[:12]


def record_export(record: Optional[dict], design: dict, cell_ids) -> dict:
    """The session's ``exported_point_layout`` record with one export added: ``{"designs": {key: design},
    "by_cell": {str(cid): key}}``. A cell exported again takes the newer design."""
    rec = {"designs": dict((record or {}).get("designs") or {}),
           "by_cell": dict((record or {}).get("by_cell") or {})}
    key = design_key(design)
    rec["designs"][key] = dict(design)
    for cid in cell_ids:
        rec["by_cell"][str(int(cid))] = key
    used = set(rec["by_cell"].values())
    rec["designs"] = {k: v for k, v in rec["designs"].items() if k in used}
    return rec


def layout_of_cell(record: Optional[dict], cid) -> Optional[str]:
    """The layout id the record says cell ``cid``'s points were exported with (None if never) —
    ``nucleus_points.layout_of_record``, the one reader of the record."""
    from raman.imaging.nucleus_points import layout_of_record
    return layout_of_record(record, cid)


def stamp_cells(cells, record: Optional[dict]) -> int:
    """Put :data:`CELL_LAYOUT_KEY` on every live cell the record says an A–G export placed (and take it off
    any other) — so a position replay refuses those cells. Returns how many carry it. The rule is
    ``nucleus_points.stamp_layouts``, shared with the readers of a saved session outside this window."""
    from raman.imaging.nucleus_points import stamp_layouts
    return stamp_layouts(cells, record)
