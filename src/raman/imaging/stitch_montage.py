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
# Position application (load session-saved refined positions)
# --------------------------------------------------------------------------- #
def apply_positions(plan: dict, newpos: dict) -> None:
    """Replace plan['pos'] with refined positions and recompute canvas size."""
    plan["pos"] = newpos
    plan["W"] = max(x for x, _ in newpos.values()) + plan["tw"]
    plan["H"] = max(y for _, y in newpos.values()) + plan["th"]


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
