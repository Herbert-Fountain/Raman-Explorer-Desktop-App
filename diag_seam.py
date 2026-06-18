"""Standalone tile-seam diagnostic for the Gen5 montage stitch.

Reads REAL tiles directly (no app import), measures the TRUE tile-to-tile
content displacement with an assumption-free NCC search, and compares it to:
  (a) the nominal Gen5 step (stage-offset / um-per-px), and
  (b) the engine's refine formula  ox = stepx - sh[1]  (phase-correlation).

For one good horizontal pair and one good vertical pair it writes seam-crop
PNGs for the nominal, engine-formula, and measured-true placements, so we can
SEE which placement removes the duplication. Everything is written to
<project>/stitch_diag/ (results.json + PNGs).

Run on the machine that has the tiles:

    python diag_seam.py "C:\\Users\\herbe\\OneDrive\\Desktop\\Sample A 20X Tiles"

(omit the path to use that default). Needs numpy, tifffile, scikit-image, Pillow
— all already used by the app.
"""
import os, re, sys, json, glob
import numpy as np
import tifffile
from skimage.registration import phase_cross_correlation

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "stitch_diag")
os.makedirs(OUT, exist_ok=True)

DEFAULT_FOLDER = r"C:\Users\herbe\OneDrive\Desktop\Sample A 20X Tiles"
NCOLS = 37  # grid columns (raster row-major: idx = (row-1)*NCOLS + col)
CHAN = "Bright Field"

TILE_RE = re.compile(
    r"^(?P<well>[A-Za-z]\d+)_(?P<a>\d+)_(?P<b>\d+)_(?P<idx>\d+)_"
    r"(?P<chan>.+?)_(?P<suf>\d+)\.tiff?$", re.IGNORECASE)


def log(*a):
    print(*a, flush=True)


def xmlval(desc, key, cast=float):
    m = re.search(rf"<{key}>(.*?)</{key}>", desc)
    return cast(m.group(1)) if m else None


def scan(folder):
    out = {}
    for f in os.listdir(folder):
        m = TILE_RE.match(f)
        if m and m["chan"] == CHAN:
            out[int(m["idx"])] = os.path.join(folder, f)
    return out


def read_meta(path):
    with tifffile.TiffFile(path) as t:
        p = t.pages[0]
        h, w = int(p.shape[0]), int(p.shape[1])
        desc = p.tags["ImageDescription"].value if "ImageDescription" in p.tags else ""
    return h, w, desc


def ncc(a, b):
    a = a.ravel().astype(np.float64); b = b.ravel().astype(np.float64)
    a -= a.mean(); b -= b.mean()
    d = np.sqrt((a * a).sum() * (b * b).sum())
    return float((a * b).sum() / d) if d > 0 else -1.0


def ncc_at_offset(A, B, ox, oy):
    """NCC of the co-located overlap when B is placed at (ox,oy) rel. to A.
    ox,oy are B-origin minus A-origin (px). Positive ox => B to the right."""
    th, tw = A.shape
    ax0, ay0 = max(0, ox), max(0, oy)
    ax1, ay1 = min(tw, tw + ox), min(th, th + oy)
    bx0, by0 = max(0, -ox), max(0, -oy)
    w, h = ax1 - ax0, ay1 - ay0
    if w < 32 or h < 32:
        return -1.0
    return ncc(A[ay0:ay1, ax0:ax1], B[by0:by0 + h, bx0:bx0 + w])


def true_offset(A, B, nom_ox, nom_oy, win=120, step=4):
    """Assumption-free coarse->fine NCC search for B's offset rel. to A,
    around the nominal (nom_ox,nom_oy). Returns (ox,oy,ncc)."""
    best = (-2.0, nom_ox, nom_oy)
    # coarse
    for oy in range(nom_oy - win, nom_oy + win + 1, step):
        for ox in range(nom_ox - win, nom_ox + win + 1, step):
            c = ncc_at_offset(A, B, ox, oy)
            if c > best[0]:
                best = (c, ox, oy)
    # fine
    _, cx, cy = best
    for oy in range(cy - step, cy + step + 1):
        for ox in range(cx - step, cx + step + 1):
            c = ncc_at_offset(A, B, ox, oy)
            if c > best[0]:
                best = (c, ox, oy)
    return best[1], best[2], best[0]


def composite(A, B, ox, oy):
    """Place A at origin and B at (ox,oy) on a shared canvas, last-wins (B over
    A). Returns canvas + the seam x (A's right edge in canvas coords)."""
    th, tw = A.shape
    minx, miny = min(0, ox), min(0, oy)
    W = max(tw, ox + tw) - minx
    H = max(th, oy + th) - miny
    cv = np.zeros((H, W), np.float32)
    ax, ay = -minx, -miny
    bx, by = ox - minx, oy - miny
    cv[ay:ay + th, ax:ax + tw] = A
    cv[by:by + th, bx:bx + tw] = B            # last-wins
    return cv, ax + tw                         # seam at A's right edge


def to8(img, lo=1, hi=99.5):
    m = img[img > 0] if np.any(img > 0) else img
    a, b = np.percentile(m, (lo, hi))
    if b <= a:
        b = a + 1
    return np.clip((img - a) / (b - a) * 255, 0, 255).astype(np.uint8)


def save_seam(cv, seam_x, oy, path, half=260):
    """Save a crop centered on the vertical seam (and the horizontal band where
    both tiles exist). PIL grayscale PNG."""
    from PIL import Image
    H, W = cv.shape
    x0 = max(0, seam_x - half); x1 = min(W, seam_x + half)
    # vertical center of the row-overlap band
    yc = H // 2
    y0 = max(0, yc - half); y1 = min(H, yc + half)
    crop = to8(cv[y0:y1, x0:x1])
    # draw a 1px line at the seam for reference
    sx = seam_x - x0
    if 0 <= sx < crop.shape[1]:
        crop[:, sx] = 255
    Image.fromarray(crop).save(path)


def save_seam_v(cv, seam_y, path, half=260):
    """Vertical-neighbour version: seam is horizontal at seam_y."""
    from PIL import Image
    H, W = cv.shape
    y0 = max(0, seam_y - half); y1 = min(H, seam_y + half)
    xc = W // 2
    x0 = max(0, xc - half); x1 = min(W, xc + half)
    crop = to8(cv[y0:y1, x0:x1])
    sy = seam_y - y0
    if 0 <= sy < crop.shape[0]:
        crop[sy, :] = 255
    Image.fromarray(crop).save(path)


def pick_pair(tiles, axis, n_try=60):
    """Find an adjacent pair (i, j) with the most content in the overlap.
    axis 'h' -> j=i+1 (same row); axis 'v' -> j=i+NCOLS."""
    ids = sorted(tiles)
    cand = []
    for i in ids:
        col = (i - 1) % NCOLS + 1
        if axis == "h":
            if col == NCOLS:
                continue
            j = i + 1
        else:
            j = i + NCOLS
        if j in tiles:
            cand.append((i, j))
    # sample across the mosaic
    if len(cand) > n_try:
        cand = cand[::max(1, len(cand) // n_try)][:n_try]
    best = None
    for i, j in cand:
        try:
            A = tifffile.imread(tiles[i]).astype(np.float32)
            B = tifffile.imread(tiles[j]).astype(np.float32)
        except Exception:
            continue
        # crude content score: std of the nominal overlap strips
        if axis == "h":
            s = min(A[:, -300:].std(), B[:, :300].std())
        else:
            s = min(A[-300:, :].std(), B[:300, :].std())
        if best is None or s > best[0]:
            best = (s, i, j, A, B)
    return best  # (score, i, j, A, B)


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_FOLDER
    log(f"[diag] folder: {folder}")
    if not os.path.isdir(folder):
        log(f"[diag] ERROR: folder not found: {folder}")
        sys.exit(2)
    tiles = scan(folder)
    log(f"[diag] {len(tiles)} '{CHAN}' tiles found")
    if len(tiles) < 4:
        log("[diag] ERROR: too few tiles"); sys.exit(2)

    res = {"folder": folder, "n_tiles": len(tiles), "channel": CHAN}

    # ---- metadata ----
    any_path = tiles[min(tiles)]
    th, tw, desc = read_meta(any_path)
    iwum = xmlval(desc, "ImageWidthMicrons")
    hsp = xmlval(desc, "HorizontalSpacingMicrons")
    vsp = xmlval(desc, "VerticalSpacingMicrons")
    um_per_px = (iwum / tw) if (iwum and tw) else None
    res["meta"] = {
        "tile_h": th, "tile_w": tw,
        "ImageWidthMicrons": iwum,
        "HorizontalSpacingMicrons": hsp, "VerticalSpacingMicrons": vsp,
        "um_per_px": um_per_px,
        "HorizontalOffsetMicrons": xmlval(desc, "HorizontalOffsetMicrons"),
        "VerticalOffsetMicrons": xmlval(desc, "VerticalOffsetMicrons"),
    }
    stepx_nom = int(round(hsp / um_per_px)) if (hsp and um_per_px) else tw
    stepy_nom = int(round(vsp / um_per_px)) if (vsp and um_per_px) else tw
    res["meta"]["nominal_stepx_px"] = stepx_nom
    res["meta"]["nominal_stepy_px"] = stepy_nom
    res["meta"]["nominal_overlap_x_px"] = tw - stepx_nom
    res["meta"]["nominal_overlap_y_px"] = th - stepy_nom
    # dump the full XML so we can spot any mis-read field
    with open(os.path.join(OUT, "tile_metadata.xml"), "w", encoding="utf-8") as fh:
        fh.write(desc)
    log(f"[diag] tile {tw}x{th}px  um/px={um_per_px:.5f}  "
        f"nominal stepx={stepx_nom} stepy={stepy_nom} "
        f"(overlap x={tw-stepx_nom}, y={th-stepy_nom})")

    # ---- per-axis analysis ----
    for axis, stepnom in (("h", stepx_nom), ("v", stepy_nom)):
        picked = pick_pair(tiles, axis)
        if not picked:
            log(f"[diag] no {axis} pair found"); continue
        score, i, j, A, B = picked
        nom_ox = stepnom if axis == "h" else 0
        nom_oy = 0 if axis == "h" else stepnom

        # assumption-free true offset
        tox, toy, tncc = true_offset(A, B, nom_ox, nom_oy)

        # what the engine's refine formula would produce
        if axis == "h":
            a_strip = A[:, stepx_nom:]; b_strip = B[:, :tw - stepx_nom]
        else:
            a_strip = A[stepy_nom:, :]; b_strip = B[:th - stepy_nom, :]
        try:
            sh = phase_cross_correlation(a_strip, b_strip, upsample_factor=1)[0]
            shy, shx = float(sh[0]), float(sh[1])
        except Exception as e:
            shy, shx = 0.0, 0.0
            log(f"[diag] phase_corr failed: {e}")
        if axis == "h":
            eng_ox = stepx_nom - shx; eng_oy = -shy
        else:
            eng_ox = shx; eng_oy = stepy_nom - shy
        eng_ox, eng_oy = int(round(eng_ox)), int(round(eng_oy))

        tag = "horizontal" if axis == "h" else "vertical"
        log(f"\n[diag] === {tag} pair idx {i}->{j} (content score {score:.0f}) ===")
        log(f"  nominal offset (ox,oy) = ({nom_ox},{nom_oy})")
        log(f"  TRUE   offset (ox,oy) = ({tox},{toy})   NCC={tncc:.4f}")
        log(f"  engine-formula offset = ({eng_ox},{eng_oy})  "
            f"[phase sh=({shy:.1f},{shx:.1f})]")
        log(f"  >> error nominal vs true: dx={nom_ox-tox}, dy={nom_oy-toy}")
        log(f"  >> error engine  vs true: dx={eng_ox-tox}, dy={eng_oy-toy}")

        # composites + seam crops
        for name, ox, oy in (("nominal", nom_ox, nom_oy),
                             ("engine", eng_ox, eng_oy),
                             ("true", tox, toy)):
            cv, seam_x = composite(A, B, ox, oy)
            png = os.path.join(OUT, f"{tag}_{name}.png")
            if axis == "h":
                save_seam(cv, seam_x, oy, png)
            else:
                # seam_y = A's bottom edge on canvas
                seam_y = (-min(0, oy)) + th
                save_seam_v(cv, seam_y, png)
            log(f"  saved {png}")

        res[tag] = {
            "pair": [i, j], "content_score": score,
            "nominal_offset": [nom_ox, nom_oy],
            "true_offset": [tox, toy], "true_ncc": tncc,
            "engine_offset": [eng_ox, eng_oy],
            "phase_shift_yx": [shy, shx],
            "err_nominal_vs_true": [nom_ox - tox, nom_oy - toy],
            "err_engine_vs_true": [eng_ox - tox, eng_oy - toy],
        }

    with open(os.path.join(OUT, "results.json"), "w") as fh:
        json.dump(res, fh, indent=2)
    log(f"\n[diag] wrote {os.path.join(OUT, 'results.json')}")
    log("[diag] DONE. Send me the contents of stitch_diag/ (or just tell me it ran).")


if __name__ == "__main__":
    main()
