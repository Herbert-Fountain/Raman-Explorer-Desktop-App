"""Stitch a Cytation 7 / Gen5 montage (folder of tiles) into a single image.

Tiles are positioned from the stage coordinates embedded in each TIFF's Gen5
``BTIImageMetaData`` XML (``HorizontalOffsetMicrons`` / ``VerticalOffsetMicrons``
and ``ImageWidthMicrons`` / pixel width), so placement is exact and independent
of the scan order.

Two products per channel:
  * **Full-resolution** mosaic written straight to a tiled, compressed BigTIFF
    via a temporary memory-map, so RAM stays low even for gigapixel mosaics.
  * **Overview** — a downsampled, feather-blended array (kept in RAM) for fast
    preview / display / the BF+DAPI overlay.

Both channels share one placement plan (matched by montage index), so BF and
DAPI stay perfectly registered.

CLI:
    python stitch_montage.py <tile_folder> <out_folder> [--overview-max 6000]
                             [--no-fullres] [--channels "Bright Field,DAPI"]
"""
from __future__ import annotations

import os
import re
import sys
import tempfile
import concurrent.futures as _cf
from collections import deque as _deque

import numpy as np

try:
    import tifffile
except ImportError:  # pragma: no cover - dependency hint
    tifffile = None

# Reading Gen5 tiles off disk is the dominant cost of stitching/segmentation and
# is I/O-bound — tifffile releases the GIL while decoding, so a thread pool gives
# a real speedup. Capped to keep disk + RAM pressure reasonable.
READ_WORKERS = min(8, (os.cpu_count() or 4) * 2)


def imap_ordered(func, items, prefetch=None):
    """Apply ``func`` to ``items`` on a thread pool and yield results **in order**
    with a bounded number of in-flight tasks (so peak memory stays ~``prefetch``
    items, not the whole list). Used to parallelize tile reads while keeping
    deterministic placement order (e.g. last-wins compositing). If only one
    worker is configured it runs serially."""
    items = list(items)
    workers = max(1, READ_WORKERS)
    if prefetch is None:
        prefetch = workers * 2
    if workers == 1:
        for x in items:
            yield func(x)
        return
    with _cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = _deque()
        it = iter(items)
        for _ in range(min(prefetch, len(items))):
            futs.append(ex.submit(func, next(it)))
        for nxt in it:
            yield futs.popleft().result()
            futs.append(ex.submit(func, nxt))
        while futs:
            yield futs.popleft().result()

# A1_01_1_<idx>_<Channel>_<suffix>.tif   (Channel may contain spaces)
TILE_RE = re.compile(
    r"^(?P<well>[A-Za-z]\d+)_(?P<a>\d+)_(?P<b>\d+)_(?P<idx>\d+)_"
    r"(?P<chan>.+?)_(?P<suf>\d+)\.tiff?$",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- #
# Metadata
# --------------------------------------------------------------------------- #
def _xml(desc: str, key: str, cast=float):
    m = re.search(rf"<{key}>(.*?)</{key}>", desc)
    return cast(m.group(1)) if m else None


def read_tile_meta(path: str) -> dict:
    """Read placement metadata (no pixel data) from one Gen5 tile."""
    with tifffile.TiffFile(path) as t:
        page = t.pages[0]
        h, w = int(page.shape[0]), int(page.shape[1])
        desc = page.tags["ImageDescription"].value if "ImageDescription" in page.tags else ""
    iwum = _xml(desc, "ImageWidthMicrons")
    return {
        "ho": _xml(desc, "HorizontalOffsetMicrons"),
        "vo": _xml(desc, "VerticalOffsetMicrons"),
        "w": w,
        "h": h,
        "um_per_px": (iwum / w) if (iwum and w) else None,
        "hi": _xml(desc, "HorizontalIndex", int),
        "vi": _xml(desc, "VerticalIndex", int),
    }


def scan_folder(folder: str) -> dict:
    """Return {channel: {montage_idx: filepath}} for all tiles in `folder`."""
    out: dict = {}
    for f in os.listdir(folder):
        m = TILE_RE.match(f)
        if not m:
            continue
        out.setdefault(m["chan"], {})[int(m["idx"])] = os.path.join(folder, f)
    return out


# --------------------------------------------------------------------------- #
# Step calibration (the real fix for seam cell-duplication)
# --------------------------------------------------------------------------- #
# The Gen5 metadata pixel size (ImageWidthMicrons / PixelWidth) is ~4% too small
# for this objective, so the nominal stage step in PIXELS comes out ~70 px LARGER
# than the true tile-to-tile content displacement. Placing tiles that far apart
# makes each overlap strip render twice — the same cell appears on both sides of
# every seam (the duplication bug). We re-measure the true step directly from the
# image content (NCC on the densest overlaps) and lay the tiles on a uniform grid
# at that calibrated step — which is what Gen5's own stitch effectively does.
def _ncc_flat(a: np.ndarray, b: np.ndarray) -> float:
    """Normalized cross-correlation of two equal-shape arrays (flattened)."""
    a = a.astype(np.float64).ravel(); b = b.astype(np.float64).ravel()
    a -= a.mean(); b -= b.mean()
    d = np.sqrt(float((a * a).sum()) * float((b * b).sum()))
    return float((a * b).sum() / d) if d > 0 else -1.0


def _seam_step(A: np.ndarray, B: np.ndarray, step_nom: int, horiz: bool,
               win: int = 150, sub: int = 2, perp: int = 12):
    """Find the TRUE tile-to-tile step (px) along the seam axis by maximizing the
    NCC of the real overlap as the step is varied around ``step_nom``. Rows/cols
    are subsampled by ``sub`` for speed (step precision stays full-res). Returns
    ``(ncc, step)``."""
    th, tw = A.shape
    best = (-2.0, step_nom)
    if horiz:
        Ad, Bd = A[::sub], B[::sub]
        n = Ad.shape[0]
        for s in range(step_nom - win, step_nom + 21, 2):
            ov = tw - s
            if ov < 80:
                continue
            for p in range(-perp, perp + 1, 2):
                ay0 = max(0, p); ay1 = min(n, n + p); by0 = max(0, -p)
                c = _ncc_flat(Ad[ay0:ay1, s:], Bd[by0:by0 + (ay1 - ay0), :ov])
                if c > best[0]:
                    best = (c, s)
    else:
        Ad, Bd = A[:, ::sub], B[:, ::sub]
        n = Ad.shape[1]
        for s in range(step_nom - win, step_nom + 21, 2):
            ov = th - s
            if ov < 80:
                continue
            for p in range(-perp, perp + 1, 2):
                ax0 = max(0, p); ax1 = min(n, n + p); bx0 = max(0, -p)
                c = _ncc_flat(Ad[s:, ax0:ax1], Bd[:ov, bx0:bx0 + (ax1 - ax0)])
                if c > best[0]:
                    best = (c, s)
    return best


def calibrate_step(tiles_ref: dict, pos: dict, step_x_nom: int, step_y_nom: int,
                   tw: int, th: int, max_pairs: int = 10, ncc_min: float = 0.55,
                   progress=None):
    """Measure the true (isotropic) tile step in px from real overlap content.

    Pixels are square and the H/V spacing is equal, so one step is used for both
    axes. Picks the densest adjacent pairs (by overlap std), measures each with
    :func:`_seam_step`, and returns ``(step_px, n_used)`` from the robust median —
    or ``None`` if too few confident measurements (then placement falls back to
    the nominal grid)."""
    gx = {i: int(round(p[0] / step_x_nom)) for i, p in pos.items()} if step_x_nom else {}
    gy = {i: int(round(p[1] / step_y_nom)) for i, p in pos.items()} if step_y_nom else {}
    if not gx or not gy:
        return None
    bypos = {(gx[i], gy[i]): i for i in pos}
    hpairs = [(i, bypos[(gx[i] + 1, gy[i])]) for i in pos
              if (gx[i] + 1, gy[i]) in bypos]
    vpairs = [(i, bypos[(gx[i], gy[i] + 1)]) for i in pos
              if (gx[i], gy[i] + 1) in bypos]

    probe_h = hpairs[::max(1, len(hpairs) // 24)][:24]
    probe_v = vpairs[::max(1, len(vpairs) // 24)][:24]
    # total work for the progress bar: every probe read + up to max_pairs
    # measurement reads per axis.
    total = len(probe_h) + len(probe_v) + 2 * max_pairs
    done = [0]

    def _tick():
        done[0] += 1
        if progress:
            progress(min(done[0], total), total)

    def _axis(probe, horiz, step_nom):
        # rank the sampled candidate pairs by overlap content, measure densest
        scored = []
        for i, j in probe:
            try:
                A = tifffile.imread(tiles_ref[i]); B = tifffile.imread(tiles_ref[j])
            except Exception:
                _tick(); continue
            s = (min(A[:, -300:].std(), B[:, :300].std()) if horiz
                 else min(A[-300:, :].std(), B[:300, :].std()))
            scored.append((float(s), i, j))
            _tick()
        scored.sort(key=lambda t: -t[0])
        out = []
        for s, i, j in scored[:max_pairs]:
            if s < 300:                      # too blank to trust
                break
            A = tifffile.imread(tiles_ref[i]).astype(np.float32)
            B = tifffile.imread(tiles_ref[j]).astype(np.float32)
            c, st = _seam_step(A, B, step_nom, horiz)
            if c >= ncc_min:
                out.append(st)
            _tick()
        return out

    steps = _axis(probe_h, True, step_x_nom) + _axis(probe_v, False, step_y_nom)
    if progress:
        progress(total, total)
    if len(steps) < 3:
        return None
    return int(round(float(np.median(steps)))), len(steps)


def apply_uniform_grid(plan: dict, step: int) -> None:
    """Re-lay every tile on a uniform grid at the calibrated isotropic ``step``
    (px), using each tile's integer grid index derived from its nominal position.
    Updates pos, W, H, overlap_px and records step_x/step_y on the plan."""
    sx0 = plan.get("_step_x_nom") or plan["tw"]
    sy0 = plan.get("_step_y_nom") or plan["th"]
    pos = plan["pos"]
    gx = {i: int(round(p[0] / sx0)) for i, p in pos.items()}
    gy = {i: int(round(p[1] / sy0)) for i, p in pos.items()}
    minx, miny = min(gx.values()), min(gy.values())
    newpos = {i: ((gx[i] - minx) * step, (gy[i] - miny) * step) for i in pos}
    plan["pos"] = newpos
    plan["W"] = max(x for x, _ in newpos.values()) + plan["tw"]
    plan["H"] = max(y for _, y in newpos.values()) + plan["th"]
    plan["overlap_px"] = max(0, plan["tw"] - step)
    plan["step_x"] = step
    plan["step_y"] = step


def build_plan(folder: str, ref_channel: str | None = None,
               only_indices=None, calibrate: bool = True, progress=None) -> dict:
    """Compute the shared placement plan from the reference channel's metadata.

    Returns dict with: tiles (per-channel idx->path), pos (idx->(x,y) px),
    W, H (canvas px), tw, th (tile px), um_per_px, overlap_px, channels, ref,
    step_x, step_y, calibrated.

    By default the tile step is **calibrated** from the image content (see
    :func:`calibrate_step`): the Gen5 metadata pixel size is ~4% too small, so the
    nominal stage-offset grid spaces tiles ~70 px too far apart and duplicates a
    band of every overlap at the seams. Calibration re-lays the tiles on a uniform
    grid at the measured step (matching Gen5's own clean stitch). Pass
    ``calibrate=False`` to keep the raw nominal grid.

    ``only_indices`` (a set of montage indices) restricts the plan to a subset
    of tiles — handy for testing or stitching just a region.
    """
    if tifffile is None:
        raise RuntimeError("tifffile is required: pip install tifffile")
    tiles = scan_folder(folder)
    if only_indices is not None:
        only = set(only_indices)
        tiles = {ch: {i: p for i, p in d.items() if i in only}
                 for ch, d in tiles.items()}
        tiles = {ch: d for ch, d in tiles.items() if d}
    if not tiles:
        raise ValueError(f"No Gen5 tiles found in {folder}")
    chans = list(tiles)
    ref = ref_channel or ("Bright Field" if "Bright Field" in chans else chans[0])

    recs = {idx: read_tile_meta(p) for idx, p in tiles[ref].items()}
    um_per_px = next(r["um_per_px"] for r in recs.values() if r["um_per_px"])
    tw = next(r["w"] for r in recs.values())
    th = next(r["h"] for r in recs.values())
    minho = min(r["ho"] for r in recs.values())
    maxvo = max(r["vo"] for r in recs.values())

    pos = {}
    for idx, r in recs.items():
        x = int(round((r["ho"] - minho) / um_per_px))   # stage X increases L->R
        y = int(round((maxvo - r["vo"]) / um_per_px))   # stage Y increases bottom->top
        pos[idx] = (x, y)
    W = max(x for x, _ in pos.values()) + tw
    H = max(y for _, y in pos.values()) + th

    # Nominal step (px) from the median spacing between adjacent columns / rows.
    xs = sorted({x for x, _ in pos.values()})
    ys = sorted({y for _, y in pos.values()})
    xsteps = [b - a for a, b in zip(xs, xs[1:]) if b - a > 0]
    ysteps = [b - a for a, b in zip(ys, ys[1:]) if b - a > 0]
    step_px = int(np.median(xsteps)) if xsteps else tw
    step_py = int(np.median(ysteps)) if ysteps else th
    overlap_px = max(0, tw - step_px)

    plan = {
        "tiles": tiles, "pos": pos, "W": W, "H": H, "tw": tw, "th": th,
        "um_per_px": um_per_px, "overlap_px": overlap_px,
        "channels": chans, "ref": ref,
        "step_x": step_px, "step_y": step_py, "calibrated": False,
        "_step_x_nom": step_px, "_step_y_nom": step_py,
    }

    # Calibrate the true step from image content and re-lay on a uniform grid.
    # This is the fix for the seam cell-duplication: the nominal step is ~70 px
    # too large, so the nominal grid renders each overlap twice.
    if calibrate and tifffile is not None and len(pos) >= 4:
        try:
            res = calibrate_step(tiles[ref], pos, step_px, step_py, tw, th,
                                 progress=progress)
            if res:
                step_cal, n_used = res
                apply_uniform_grid(plan, step_cal)
                plan["calibrated"] = True
                print(f"[stitch] calibrated step {step_cal}px from {n_used} "
                      f"seams (nominal {step_px}px; overlap now "
                      f"{plan['overlap_px']}px)", flush=True)
            else:
                print("[stitch] step calibration: too few confident seams; "
                      "using nominal grid", flush=True)
        except Exception as e:                       # pragma: no cover
            print(f"[stitch] step calibration skipped: {e}", flush=True)

    return plan


# --------------------------------------------------------------------------- #
# Flat-field (illumination / vignette) correction
# --------------------------------------------------------------------------- #
def estimate_flatfield(plan: dict, channel: str, sample: int = 200,
                       ds: int = 8, progress=None) -> np.ndarray:
    """Estimate the per-pixel illumination field for a channel as the MEDIAN of
    a sample of tiles (downsampled by `ds`), smoothed and normalized to mean 1.

    Cells/debris are bright/dark outliers that the median rejects, leaving the
    smooth illumination (vignette) shape. Returned at FULL tile resolution;
    divide each tile by this to flatten the field and remove seams."""
    from scipy.ndimage import gaussian_filter, zoom
    paths = list(plan["tiles"][channel].values())
    if len(paths) > sample:
        step = max(1, len(paths) // sample)
        paths = paths[::step][:sample]

    def _read_ds(p):
        return tifffile.imread(p)[::ds, ::ds].astype(np.float32)

    stack = []
    for i, arr in enumerate(imap_ordered(_read_ds, paths)):   # parallel reads
        stack.append(arr)
        if progress and (i % 25 == 0 or i == len(paths) - 1):
            progress(i + 1, len(paths), f"{channel} flat-field")
    med = np.median(np.stack(stack), axis=0)
    med = gaussian_filter(med, sigma=2.0)
    med /= max(1e-6, float(med.mean()))
    full = zoom(med, (plan["th"] / med.shape[0], plan["tw"] / med.shape[1]),
                order=1)
    full /= max(1e-6, float(full.mean()))
    return full.astype(np.float32)


def apply_flatfield(img: np.ndarray, ff) -> np.ndarray:
    """Divide an image by a (mean-1) flat-field, preserving dtype + brightness."""
    if ff is None:
        return img
    if ff.shape != img.shape:                 # tolerate minor size mismatch
        ff = ff[:img.shape[0], :img.shape[1]]
    corr = img.astype(np.float32) / np.maximum(ff, 1e-3)
    info = np.iinfo(img.dtype) if np.issubdtype(img.dtype, np.integer) else None
    if info is not None:
        corr = np.clip(corr, info.min, info.max)
    return corr.astype(img.dtype)


# --------------------------------------------------------------------------- #
# Cross-correlation position refinement (fix nominal-grid misregistration)
# --------------------------------------------------------------------------- #
def _ncc_at(a, b, sy, sx):
    """Normalized cross-correlation of overlap strips `a` and `b` when `b` is
    shifted by (sy, sx) relative to `a`, computed on the co-located region.
    Returns a value in [-1, 1] (higher = better match), or -1 if degenerate."""
    H, W = a.shape
    ay0, ax0 = max(0, sy), max(0, sx)
    ay1, ax1 = min(H, H + sy), min(W, W + sx)
    by0, bx0 = max(0, -sy), max(0, -sx)
    h, w = ay1 - ay0, ax1 - ax0
    if h < 16 or w < 16:
        return -1.0
    aa = a[ay0:ay1, ax0:ax1].ravel().astype(np.float64)
    bb = b[by0:by0 + h, bx0:bx0 + w].ravel().astype(np.float64)
    aa -= aa.mean(); bb -= bb.mean()
    denom = np.sqrt(float((aa * aa).sum()) * float((bb * bb).sum()))
    return float((aa * bb).sum() / denom) if denom > 0 else -1.0


def refine_positions(plan: dict, channel: str, progress=None,
                     ncc_min: float = 0.30, max_resid: int = 200):
    """Refine tile positions (the nominal Gen5 grid is off by tens of px, which
    doubles cells at seams) using the Fiji/MIST/ASHLAR-style robust method:

      1. For each adjacent pair, phase-correlate the overlap to get a candidate
         shift, then **verify it with real normalized cross-correlation (NCC)**
         on the overlap. A blank or ambiguous overlap yields a low NCC.
      2. Keep only **high-confidence** links (NCC >= ncc_min) whose offset is
         within `max_resid` px of nominal.
      3. Lay out tiles along the **maximum spanning tree** of those confident
         links (edge weight = NCC), propagating positions from a root — so a bad
         correlation can never enter the global layout. Tiles not reachable via
         confident links keep their nominal position.

    Returns a new ``pos`` dict (idx -> (x, y) px).
    """
    from skimage.registration import phase_cross_correlation
    import functools

    paths = plan["tiles"][channel]
    pos = plan["pos"]
    tw, th = plan["tw"], plan["th"]
    ids = sorted(i for i in pos if i in paths)
    xs = sorted({pos[i][0] for i in ids})
    ys = sorted({pos[i][1] for i in ids})

    def _med_step(v):
        d = [b - a for a, b in zip(v, v[1:]) if b - a > 0]
        return int(np.median(d)) if d else 0
    stepx, stepy = _med_step(xs), _med_step(ys)
    ovx, ovy = tw - stepx, th - stepy
    bypos = {(round(pos[i][0]), round(pos[i][1])): i for i in ids}

    @functools.lru_cache(maxsize=80)
    def _read(i):
        return tifffile.imread(paths[i]).astype(np.float32)

    def _measure(a, b, nomx, nomy, horiz):
        """Return (ox, oy, ncc): full offset of B relative to A + confidence."""
        try:
            sh = phase_cross_correlation(a, b, upsample_factor=1)[0]
        except Exception:
            return nomx, nomy, -1.0
        sy, sx = int(round(float(sh[0]))), int(round(float(sh[1])))
        ncc = _ncc_at(a, b, sy, sx)
        # B-relative-to-A offset from the phase shift. Derivation (skimage
        # returns shift = reference_index - moving_index for a matched feature):
        #   horiz: a=A[:,stepx:], b=B[:,:ov]  ->  ox = stepx + sx, oy = sy
        #   vert : a=A[stepy:,:], b=B[:ov,:]  ->  ox = sx,         oy = stepy + sy
        # (The previous code negated these, which pushed tiles ~2x too far apart
        #  and made the seam duplication worse when alignment was enabled.)
        if horiz:
            ox, oy = stepx + float(sh[1]), float(sh[0])
        else:
            ox, oy = float(sh[1]), stepy + float(sh[0])
        if abs(ox - nomx) > max_resid or abs(oy - nomy) > max_resid:
            return nomx, nomy, -1.0          # implausible -> mark unusable
        return ox, oy, ncc

    edges = []          # (ncc, i, j, dx, dy)  dx,dy = pos[j]-pos[i]
    n = len(ids)
    for k, i in enumerate(ids):
        xi, yi = pos[i]
        for nx, ny, axis in ((xi + stepx, yi, "h"), (xi, yi + stepy, "v")):
            j = bypos.get((round(nx), round(ny)))
            if j is None:
                continue
            A, B = _read(i), _read(j)
            if axis == "h":
                dx, dy, ncc = _measure(A[:, stepx:], B[:, :ovx], stepx, 0, True)
            else:
                dx, dy, ncc = _measure(A[stepy:, :], B[:ovy, :], 0, stepy, False)
            if ncc >= ncc_min:
                edges.append((ncc, i, j, dx, dy))
        if progress and (k % 20 == 0 or k == n - 1):
            progress(k + 1, n)

    # Maximum spanning forest over confident edges (Kruskal by NCC desc).
    parent = {i: i for i in ids}

    def _find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    adj = {i: [] for i in ids}
    n_used = 0
    for ncc, i, j, dx, dy in sorted(edges, key=lambda e: -e[0]):
        ri, rj = _find(i), _find(j)
        if ri != rj:
            parent[ri] = rj
            adj[i].append((j, dx, dy))
            adj[j].append((i, -dx, -dy))
            n_used += 1

    # Propagate positions along the forest; each component anchored at the
    # nominal position of its root (so components stay in the nominal frame).
    newpos = {}
    for root in ids:
        if root in newpos:
            continue
        newpos[root] = (float(pos[root][0]), float(pos[root][1]))
        stack = [root]
        while stack:
            u = stack.pop()
            ux, uy = newpos[u]
            for v, dx, dy in adj[u]:
                if v not in newpos:
                    newpos[v] = (ux + dx, uy + dy)
                    stack.append(v)
    minx = min(p[0] for p in newpos.values())
    miny = min(p[1] for p in newpos.values())
    if progress:
        progress(n, n)
    print(f"[refine] {len(edges)} confident links (NCC>={ncc_min}); "
          f"{n_used} used in spanning tree over {n} tiles", flush=True)
    return {i: (int(round(newpos[i][0] - minx)), int(round(newpos[i][1] - miny)))
            for i in ids}


def apply_positions(plan: dict, newpos: dict) -> None:
    """Replace plan['pos'] with refined positions and recompute canvas size."""
    plan["pos"] = newpos
    plan["W"] = max(x for x, _ in newpos.values()) + plan["tw"]
    plan["H"] = max(y for _, y in newpos.values()) + plan["th"]


def refine_positions_lsq(plan: dict, channel: str, ncc_min: float = 0.5,
                         max_dev: int = 35, lam: float = 0.05,
                         search: int = 28, sub: int = 4, progress=None) -> dict:
    """Content-gated, globally-regularized seam refinement (MIST / Gen5-style).

    The calibrated grid (see :func:`calibrate_step`) removes the systematic step
    error but leaves ~±20-40 px of real per-seam STAGE jitter, which chops cells
    sitting on a seam at full zoom. This snaps that out without the drift/gaps
    that broke the old greedy refinement, and without ASHLAR's noise-threshold
    (which a blank/sparse background defeats):

      1. Read every tile once (in parallel) at 1/``sub`` resolution.
      2. For each KNOWN-adjacent pair (from the grid), find the relative offset
         that maximizes normalized cross-correlation in a small window around the
         calibrated position. Keep it only if NCC >= ``ncc_min`` AND it's within
         ``max_dev`` px of the grid — i.e. a real, confident, local match (a
         shared cell). Blank/ambiguous seams are simply dropped.
      3. Solve one global least-squares per axis: every confident seam is a
         spring (weight = NCC) pulling its two tiles to the measured offset, plus
         a weak spring (``lam``) holding each tile to its calibrated-grid
         position. Confident seams snap into alignment; tiles with no confident
         seam stay on the grid -> no drift, no gaps.

    Returns a new ``pos`` dict (idx -> (x, y) px); falls back to the current
    positions if fewer than 3 confident seams are found.
    """
    import time as _time
    _t0 = _time.time()
    pos = plan["pos"]
    paths = plan["tiles"][channel]
    tw, th = plan["tw"], plan["th"]
    sx = int(plan.get("step_x") or plan.get("_step_x_nom") or tw)
    sy = int(plan.get("step_y") or plan.get("_step_y_nom") or th)
    ids = [i for i in pos if i in paths]
    gx = {i: int(round(pos[i][0] / sx)) for i in ids}
    gy = {i: int(round(pos[i][1] / sy)) for i in ids}
    bypos = {(gx[i], gy[i]): i for i in ids}

    # 1. parallel-read every tile at 1/sub resolution (bounded memory)
    cache = {}
    n = len(ids)

    def _read(i):
        return i, tifffile.imread(paths[i])[::sub, ::sub].astype(np.float32)

    for k, (i, arr) in enumerate(imap_ordered(_read, ids)):
        cache[i] = arr
        if progress and (k % 20 == 0 or k == n - 1):
            progress(k + 1, n)
    _t_read = _time.time()

    sxd, syd, win = sx // sub, sy // sub, max(2, search // sub)

    def _ncc(a, b):
        a = a.astype(np.float64).ravel(); b = b.astype(np.float64).ravel()
        a -= a.mean(); b -= b.mean()
        d = np.sqrt(float((a * a).sum()) * float((b * b).sum()))
        return float((a * b).sum() / d) if d > 0 else -1.0

    def _seam(A, B, nxd, nyd):
        H, W = A.shape
        best = (-2.0, nxd, nyd)
        for syy in range(nyd - win, nyd + win + 1):
            for sxx in range(nxd - win, nxd + win + 1):
                ax0 = max(0, sxx); ay0 = max(0, syy)
                ax1 = min(W, W + sxx); ay1 = min(H, H + syy)
                bx0 = max(0, -sxx); by0 = max(0, -syy)
                w = ax1 - ax0; h = ay1 - ay0
                if w < 16 or h < 16:
                    continue
                c = _ncc(A[ay0:ay1, ax0:ax1], B[by0:by0 + h, bx0:bx0 + w])
                if c > best[0]:
                    best = (c, sxx, syy)
        return best   # (ncc, ox_ds, oy_ds)

    # 2. measure confident seams (known adjacencies only)
    edges = []
    n_seams = 0
    for i in ids:
        for nxd, nyd, key in ((sxd, 0, (gx[i] + 1, gy[i])),
                              (0, syd, (gx[i], gy[i] + 1))):
            j = bypos.get(key)
            if j is None:
                continue
            n_seams += 1
            cc, oxd, oyd = _seam(cache[i], cache[j], nxd, nyd)
            ox, oy = oxd * sub, oyd * sub
            nomx, nomy = (sx if nxd else 0), (sy if nyd else 0)
            if cc >= ncc_min and abs(ox - nomx) <= max_dev and abs(oy - nomy) <= max_dev:
                edges.append((i, j, ox, oy, cc))
    _t_meas = _time.time()

    def _timing_summary(extra=""):
        tot = _time.time() - _t0
        per = (1000.0 * (_t_meas - _t_read) / n_seams) if n_seams else 0.0
        return (f"[refine-lsq] TIMING total {tot:.1f}s "
                f"(read {_t_read - _t0:.1f}s, measure {_t_meas - _t_read:.1f}s, "
                f"solve {_time.time() - _t_meas:.1f}s) | {n} tiles, {n_seams} "
                f"seams ({per:.0f} ms/seam), {len(edges)} confident{extra}")

    if len(edges) < 3:
        print(_timing_summary(" -> too few; keeping grid"), flush=True)
        return {i: (int(round(pos[i][0])), int(round(pos[i][1]))) for i in ids}

    # 3. global regularized least-squares, x and y separately
    k_of = {i: k for k, i in enumerate(ids)}
    N = len(ids)

    def _solve(comp):
        A = np.zeros((N, N)); b = np.zeros(N)
        for i in ids:
            ki = k_of[i]
            A[ki, ki] += lam
            b[ki] += lam * (pos[i][0] if comp == 0 else pos[i][1])
        for (i, j, ox, oy, cc) in edges:
            d = ox if comp == 0 else oy
            ki, kj = k_of[i], k_of[j]
            A[ki, ki] += cc; A[kj, kj] += cc
            A[ki, kj] -= cc; A[kj, ki] -= cc
            b[ki] -= cc * d; b[kj] += cc * d
        return np.linalg.solve(A, b)

    X = _solve(0); Y = _solve(1)
    minx, miny = float(X.min()), float(Y.min())
    newpos = {i: (int(round(X[k_of[i]] - minx)), int(round(Y[k_of[i]] - miny)))
              for i in ids}
    gminx = min(p[0] for p in pos.values()); gminy = min(p[1] for p in pos.values())
    corr = [((X[k_of[i]] - minx) - (pos[i][0] - gminx),
             (Y[k_of[i]] - miny) - (pos[i][1] - gminy)) for i in ids]
    maxcorr = max(((cx * cx + cy * cy) ** 0.5 for cx, cy in corr), default=0.0)
    plan["refine_seconds"] = _time.time() - _t0
    plan["refine_confident_seams"] = len(edges)
    plan["refine_max_correction_px"] = float(maxcorr)
    print(_timing_summary(f"; max correction {maxcorr:.0f}px"), flush=True)
    return newpos


def refine_positions_constitch(plan: dict, channel: str,
                               positional_error: int = 50, min_score: float = 0.5,
                               align_downsample: int = 1, workers: int | None = None,
                               progress=None) -> dict:
    """Seam refinement via **ConStitch** (FowlerLab) — MIST-style global stitching.

    Uses the calibrated grid as the stage prior and **bounds** the per-seam search
    to +/- ``positional_error`` px. This bound is critical: ConStitch defaults the
    search range to infinity, which lets blank-glass seams return huge spurious
    matches that drift the whole mosaic (we saw 100-700 px). Pipeline (ConStitch's
    documented one): phase-correlate touching seams -> keep score>=min_score ->
    fit a RANSAC stage model (outlier rejection) -> fill the filtered seams from
    the model -> global solve. ``align_downsample`` aligns on 1/n-scale images for
    speed (n=2 is ~4x faster; sub-cell precision isn't needed to stop chopping).

    ``progress(done, total, phase)`` is called during reading and alignment.
    Returns a new pos dict (idx -> (x, y) px). Raises if constitch isn't installed
    (the caller falls back to refine_positions_lsq / the calibrated grid).
    """
    import constitch
    import concurrent.futures as _cf
    ds = max(1, int(align_downsample))
    pos = plan["pos"]; paths = plan["tiles"][channel]
    tw, th = plan["tw"], plan["th"]
    sx = int(plan.get("step_x") or plan.get("_step_x_nom") or tw)
    sy = int(plan.get("step_y") or plan.get("_step_y_nom") or th)
    ids = [i for i in pos if i in paths]
    gx = {i: int(round(pos[i][0] / sx)) for i in ids}
    gy = {i: int(round(pos[i][1] / sy)) for i in ids}
    n = len(ids)

    # read tiles (parallel, downsampled for alignment speed)
    def _read(i):
        return i, tifffile.imread(paths[i])[::ds, ::ds]
    cache = {}
    for k, (i, arr) in enumerate(imap_ordered(_read, ids)):
        cache[i] = arr
        if progress and (k % 10 == 0 or k == n - 1):
            progress(k + 1, n, "reading tiles")
    imgs = [cache[i] for i in ids]
    # ConStitch's STARTING positions = the CALIBRATED grid (pixels), as a prior so
    # ConStitch knows which tiles overlap and roughly where. This is NOT a
    # competing calibration — it's the rough seed every correlation stitcher needs;
    # on blank-glass samples, without it ConStitch finds almost no seams (125 vs
    # 1351) and mis-estimates the scale. ConStitch still does ALL the actual
    # alignment (phase-correlation + stage model + solve). No clamp.
    pixpos = np.array([[gy[i] * sy // ds, gx[i] * sx // ds] for i in ids], float)
    step_nom = int(plan.get("_step_x_nom") or sx)   # for the diagnostic log only

    def _csprog(iterable, total=None, **kw):
        try:
            total = total if total is not None else len(iterable)
        except TypeError:
            total = None
        def _gen():
            for j, x in enumerate(iterable):
                yield x
                if progress:
                    progress(j + 1, total or (j + 1), "aligning seams")
        return _gen()

    import time as _time
    _t0 = _time.time()
    workers = workers or min(16, (os.cpu_count() or 4) * 2)
    with _cf.ThreadPoolExecutor(max_workers=workers) as ex:
        comp = constitch.CompositeImage(executor=ex, debug=False, progress=_csprog)
        comp.add_images(imgs, positions=pixpos, scale="pixel")
        comp.positional_error = max(4, int(positional_error) // ds)  # tight bound
        over = comp.constraints(touching=True)
        n_constraints = len(list(over.keys()))
        con = over.calculate()                       # phase correlation (CPU)
        conf = con.filter(lambda c: (c.score or 0) >= min_score)
        n_conf = len(list(conf.keys()))
        stage_model = conf.fit_model(outliers=True)  # <- ConStitch's CALIBRATION
        n_inliers = len(list(stage_model.inliers.keys()))
        merged = stage_model.inliers.merge(over.calculate(stage_model))
        comp.setpositions(merged.solve())
        newpix = np.array(comp.positions).astype(float) * ds   # back to full px

    # Use ConStitch's solution directly (no clamp).
    miny = newpix[:, 0].min(); minx = newpix[:, 1].min()
    newpos = {ids[k]: (int(round(newpix[k, 1] - minx)),
                       int(round(newpix[k, 0] - miny))) for k in range(len(ids))}
    # Diagnostic: ConStitch's effective step (the spacing it actually solved for)
    # and how uniform it is — tells us whether its stage-model calibration is sane.
    bypos = {(gy[i], gx[i]): i for i in ids}
    hs = [newpos[bypos[(gy[i], gx[i] + 1)]][0] - newpos[i][0]
          for i in ids if (gy[i], gx[i] + 1) in bypos]
    vs = [newpos[bypos[(gy[i] + 1, gx[i])]][1] - newpos[i][1]
          for i in ids if (gy[i] + 1, gx[i]) in bypos]
    eff_sx = float(np.median(hs)) if hs else 0.0
    eff_sy = float(np.median(vs)) if vs else 0.0
    spread_x = float(np.percentile(np.abs(np.array(hs) - eff_sx), 95)) if hs else 0.0
    spread_y = float(np.percentile(np.abs(np.array(vs) - eff_sy), 95)) if vs else 0.0
    plan["constitch_stats"] = {
        "tiles": n, "constraints": int(n_constraints), "confident": int(n_conf),
        "inliers": int(n_inliers), "downsample": ds,
        "positional_error": int(positional_error),
        "nominal_step_px": step_nom,
        "effective_step_x_px": round(eff_sx, 1), "effective_step_y_px": round(eff_sy, 1),
        "step_spread95_x_px": round(spread_x, 1), "step_spread95_y_px": round(spread_y, 1),
        "seconds": float(_time.time() - _t0),
    }
    print(f"[constitch] {n} tiles, {n_constraints} seams, {n_conf} confident, "
          f"{n_inliers} inliers; effective step x={eff_sx:.0f} y={eff_sy:.0f}px "
          f"(seam spread95 x={spread_x:.0f} y={spread_y:.0f}; nominal {step_nom}); "
          f"{plan['constitch_stats']['seconds']:.0f}s", flush=True)
    return newpos


# --------------------------------------------------------------------------- #
# Full-resolution stitch -> tiled BigTIFF (low RAM via memmap)
# --------------------------------------------------------------------------- #
def stitch_fullres(plan: dict, channel: str, out_tiff: str,
                   tmp_dir: str | None = None, progress=None,
                   flatfield=None) -> str:
    """Stitch one channel at full resolution to a compressed, tiled BigTIFF.

    Uses a temporary uint16 memory-map as the canvas so peak RAM is ~one tile.
    Overlaps use last-tile-wins (placement is exact; mild illumination seams are
    softened in the overview and don't affect downstream segmentation)."""
    W, H, tw, th = plan["W"], plan["H"], plan["tw"], plan["th"]
    idx_paths = plan["tiles"][channel]
    # Probe dtype from the first tile.
    first = next(iter(idx_paths.values()))
    dtype = tifffile.imread(first).dtype

    tmp = tempfile.NamedTemporaryFile(
        suffix=".dat", dir=tmp_dir or os.path.dirname(out_tiff), delete=False)
    tmp.close()
    try:
        canvas = np.memmap(tmp.name, dtype=dtype, mode="w+", shape=(H, W))
        canvas[:] = 0
        items = [(idx, path) for idx, path in sorted(idx_paths.items())
                 if idx in plan["pos"]]
        n = len(items)

        def _read(it):
            idx, path = it
            return idx, apply_flatfield(tifffile.imread(path), flatfield)

        # Parallel reads with bounded look-ahead (memmap placement stays in
        # sorted-idx order, so last-wins matches the serial version; peak RAM is
        # only the in-flight tiles, not the whole mosaic).
        for i, (idx, img) in enumerate(imap_ordered(_read, items)):
            x, y = plan["pos"][idx]
            canvas[y:y + th, x:x + tw] = img
            if progress and (i % 25 == 0 or i == n - 1):
                progress(i + 1, n, channel)
        canvas.flush()
        tifffile.imwrite(
            out_tiff, canvas, bigtiff=True, tile=(1024, 1024),
            compression="zlib", photometric="minisblack",
            metadata={"axes": "YX", "channel": channel,
                      "um_per_px": plan["um_per_px"]},
        )
        del canvas
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass
    return out_tiff


# --------------------------------------------------------------------------- #
# Overview (downsampled, feather-blended, in RAM)
# --------------------------------------------------------------------------- #
def _downsample(img: np.ndarray, f: int) -> np.ndarray:
    """Block-mean downsample by integer factor f (crops to a multiple of f)."""
    if f <= 1:
        return img.astype(np.float32)
    h, w = img.shape[0] // f * f, img.shape[1] // f * f
    img = img[:h, :w].astype(np.float32)
    return img.reshape(h // f, f, w // f, f).mean(axis=(1, 3))


def _feather(h: int, w: int, margin: int) -> np.ndarray:
    """Separable linear ramp: ~0 at the edges, 1 in the interior."""
    wy = np.ones(h, np.float32)
    wx = np.ones(w, np.float32)
    if margin > 0:
        r = (np.arange(1, margin + 1, dtype=np.float32)) / (margin + 1)
        wy[:margin] = r; wy[-margin:] = r[::-1]
        wx[:margin] = r; wx[-margin:] = r[::-1]
    return np.outer(wy, wx)


def overview_factor(plan: dict, max_dim: int = 6000) -> int:
    return max(1, int(np.ceil(max(plan["W"], plan["H"]) / max_dim)))


def stitch_overview(plan: dict, channel: str, factor: int,
                    progress=None, flatfield=None) -> np.ndarray:
    """Return a downsampled float32 overview of one channel, composited with
    LAST-WINS (overwrite) — NOT averaging. Averaging/feather-blending overlaps
    ghosts every cell when tiles are even slightly mis-registered (which the
    nominal Gen5 grid always is); overwrite keeps each cell sharp + single
    (matching how the zoom and Gen5's own stitch behave). Flat-field handles the
    residual brightness seams."""
    Wd = plan["W"] // factor + 2
    Hd = plan["H"] // factor + 2
    canvas = np.zeros((Hd, Wd), np.float32)
    idx_paths = plan["tiles"][channel]
    items = [(idx, path) for idx, path in sorted(idx_paths.items())
             if idx in plan["pos"]]
    n = len(items)

    def _read(it):
        idx, path = it
        return idx, _downsample(apply_flatfield(tifffile.imread(path), flatfield),
                                factor)

    # Parallel reads, placed IN sorted-idx order so last-wins is deterministic
    # and identical to the serial version.
    for i, (idx, dt) in enumerate(imap_ordered(_read, items)):
        h, w = dt.shape
        x, y = plan["pos"][idx]
        xd, yd = x // factor, y // factor
        canvas[yd:yd + h, xd:xd + w] = dt
        if progress and (i % 50 == 0 or i == n - 1):
            progress(i + 1, n, channel + " (overview)")
    return canvas


# --------------------------------------------------------------------------- #
# Display helpers (brightness/contrast, overlay)
# --------------------------------------------------------------------------- #
def autoscale_8bit(img: np.ndarray, lo_pct=1.0, hi_pct=99.5) -> np.ndarray:
    """Percentile-stretch a float/int image to uint8 for display/preview."""
    m = img[img > 0] if np.any(img > 0) else img
    lo, hi = np.percentile(m, (lo_pct, hi_pct))
    if hi <= lo:
        hi = lo + 1.0
    return np.clip((img.astype(np.float32) - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8)


def make_overlay(bf8: np.ndarray, dapi8: np.ndarray) -> np.ndarray:
    """BF as gray base + DAPI as blue, returned as an RGB uint8 image."""
    h = min(bf8.shape[0], dapi8.shape[0])
    w = min(bf8.shape[1], dapi8.shape[1])
    rgb = np.zeros((h, w, 3), np.uint8)
    rgb[..., 0] = bf8[:h, :w]
    rgb[..., 1] = bf8[:h, :w]
    rgb[..., 2] = np.maximum(bf8[:h, :w], dapi8[:h, :w])  # blue lifted by DAPI
    return rgb


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _cli(argv):
    import argparse
    ap = argparse.ArgumentParser(description="Stitch a Gen5 montage folder.")
    ap.add_argument("folder")
    ap.add_argument("out")
    ap.add_argument("--overview-max", type=int, default=6000)
    ap.add_argument("--no-fullres", action="store_true")
    ap.add_argument("--channels", default=None,
                    help="comma-separated subset, e.g. 'Bright Field,DAPI'")
    args = ap.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    plan = build_plan(args.folder)
    chans = (args.channels.split(",") if args.channels else plan["channels"])
    print(f"[stitch] {len(plan['pos'])} positions, canvas {plan['W']}x{plan['H']} px, "
          f"{plan['um_per_px']:.4f} um/px, overlap ~{plan['overlap_px']} px")

    def prog(i, n, tag):
        print(f"  [{tag}] {i}/{n}", flush=True)

    f = overview_factor(plan, args.overview_max)
    ov = {}
    for ch in chans:
        if ch not in plan["tiles"]:
            print(f"  (skip {ch!r}: not found)"); continue
        ov[ch] = stitch_overview(plan, ch, f, prog)
        tifffile.imwrite(os.path.join(args.out, f"overview_{ch}.tif"),
                         ov[ch].astype(np.float32))
    # 8-bit overview previews + overlay
    try:
        from PIL import Image
        bf = next((c for c in ov if "bright" in c.lower()), None)
        dp = next((c for c in ov if "dapi" in c.lower()), None)
        for ch, a in ov.items():
            Image.fromarray(autoscale_8bit(a)).save(
                os.path.join(args.out, f"overview_{ch}.png"))
        if bf and dp:
            Image.fromarray(make_overlay(autoscale_8bit(ov[bf]),
                                         autoscale_8bit(ov[dp]))).save(
                os.path.join(args.out, "overview_overlay.png"))
    except Exception as e:
        print(f"  (preview PNGs skipped: {e})")

    if not args.no_fullres:
        for ch in chans:
            if ch not in plan["tiles"]:
                continue
            out_tiff = os.path.join(args.out, f"stitched_{ch}.ome.tif")
            print(f"[stitch] full-res {ch} -> {out_tiff}")
            stitch_fullres(plan, ch, out_tiff, progress=prog)
    print("[stitch] done.")


if __name__ == "__main__":
    _cli(sys.argv[1:])
