"""PROTOTYPE, in scratch only: every plane of a saved well with name, colour, alignment and scale, built only from
existing Qt-free helpers. Read-only against real experiments. The synthetic bundles it builds live in this folder."""
import json, os, sys, time, zipfile, threading, io
REPO = r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
sys.path.insert(0, os.path.join(REPO, "src"))
import numpy as np
import tifffile
import psutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(REPO, "data", "targeting", "sessions")
PHDF = os.path.join(ROOT, "pHDF passage 4 with 9 wells 10_20_26.rexp")
LYO = os.path.join(ROOT, "Lyophilized_Cells_Test_11_2_26.rexp")
DOXO = os.path.join(ROOT, "Doxo Aquisition Test Attempt 2 9_22_26.rexp")
WELL1 = os.path.join(ROOT, "Well A1 40x 10_16_26.rexp")


def peak():
    return psutil.Process().memory_info().peak_wset / 1e9


def read_well_planes(bundle_path, view_path=None):
    from raman.core.rgba_overlay import FL_COLORS
    from raman.imaging import fl_slots as fls
    from raman.imaging.image_probe import image_shape
    from raman.session import view_repair as vr
    from raman.session.capture_scale import capture_fit_for_bundle
    from raman.session.manifest_scale import manifest_measurement_scale
    prior = vr._existing_provenance(view_path) if view_path and os.path.exists(view_path) else {}
    with zipfile.ZipFile(bundle_path, "r") as zf:
        m = vr._bundle_manifest(zf)
        from raman.core.landmarks import crop_origin_or_none
        origin = crop_origin_or_none(m.get("crop_origin")) or prior.get("origin") or (0, 0)
        import math
        origin = (math.floor(origin[0]), math.floor(origin[1]))
        bf, roi, manifest, parent_hw = vr._bundle_well_frame(zf, origin, prior.get("full_shape"))
        raw = {str(e.get("cid")): e for e in (manifest.get("fluorescence_channels") or []) if isinstance(e, dict)}
        planes = []
        for entry in vr._bundle_fl_entries(manifest):
            cid = str(entry["cid"])
            rawe = raw.get(cid, {})
            entry["canvas_confirmed"] = rawe.get("canvas_confirmed") is True   # dropped by _bundle_fl_entries
            plane = vr._bundle_channel_plane(zf, manifest, entry, tuple(np.asarray(bf).shape[:2]), parent_hw=parent_hw, roi=roi)
            slot = fls.SLOT_BY_CID[cid] if not entry.get("legacy") else None
            disp = ((manifest.get("display") or {}).get("fl_channels") or {}).get(cid) or {}
            planes.append({"cid": cid, "slot": entry["slot"], "label": (slot.label if slot else "single-channel"), "stain": entry.get("name") or "",
                           "rgb": FL_COLORS.get(entry["slot"]), "plane": plane, "offset": list(rawe.get("offset") or [0, 0]), "rot": entry["rot"],
                           "collapse": entry["collapse"], "bc": disp.get("bc"), "opacity": disp.get("opacity"), "visible": disp.get("visible"),
                           "filename": rawe.get("filename"), "stored_as": rawe.get("stored_as"), "shared": bool(rawe.get("shared"))})
    cap = None
    try:
        d = capture_fit_for_bundle(bundle_path, manifest)
        cap = None if d is None else d.get("um_per_px")
    except Exception as exc:
        print("capture fit failed", exc)
    scale = manifest_measurement_scale(manifest, capture_fit=cap)
    d = manifest.get("display") or {}
    return {"bf": np.asarray(bf), "bf_filename": (manifest.get("bright_field") or {}).get("filename"), "roi": roi, "parent_hw": parent_hw, "planes": planes,
            "um_per_px": scale[0], "scale_source": scale[1], "bc_bf": (d.get("bc") or {}).get("bf"), "bf_opacity": d.get("bf_opacity"),
            "view": {k: d.get(k) for k in ("view_flip_h", "view_flip_v", "view_rot")}, "schema": manifest.get("schema_version")}


def levels_for(base, bc):
    """targeting_display._levels_for, written out."""
    lo0, hi0 = base
    mid = 0.5 * (lo0 + hi0); width = max(1e-6, hi0 - lo0)
    b, c = (bc or [0, 0])[0] / 100.0, (bc or [0, 0])[1] / 100.0
    w = width * (1.0 - 0.85 * c) if c >= 0 else width * (1.0 - 2.0 * c)
    m = mid - b * 0.5 * width
    lo = m - 0.5 * w; hi = m + 0.5 * w
    return (lo, hi if hi > lo else lo + 1.0)


def summarize(label, w, t):
    print("%s: %.2f s, peak working set so far %.2f GB, schema %s" % (label, t, peak(), w["schema"]))
    print("   BF %s %s %s | roi %s parent %s | scale %s (%s) | view %s | bc_bf %s" % (w["bf_filename"], w["bf"].shape, w["bf"].dtype, w["roi"], w["parent_hw"], w["um_per_px"], w["scale_source"], w["view"], w["bc_bf"]))
    for p in w["planes"]:
        pl = p["plane"]
        print("   colour %s %s stain=%r rgb=%s plane=%s %s offset=%s rot=%s collapse=%s bc=%s opacity=%s visible=%s file=%s member=%s shared=%s" % (
            p["cid"], p["label"], p["stain"], p["rgb"], None if pl is None else pl.shape, None if pl is None else pl.dtype, p["offset"], p["rot"], p["collapse"], p["bc"], p["opacity"], p["visible"], p["filename"], p["stored_as"], p["shared"]))


def check_against_thumbnail(w, view_path):
    with np.load(view_path, allow_pickle=False) as z:
        bf_t = z["bf"]; fl_t = z["fl_image"] if "fl_image" in z.files else None
    from raman.session.well_view import _downsample
    print("   thumbnail check: bf equal to _downsample(full BF):", bool(np.array_equal(bf_t, _downsample(w["bf"]))))
    if fl_t is not None and w["planes"] and w["planes"][0]["plane"] is not None:
        print("   thumbnail check: fl equal to _downsample(full plane, NO offset):", bool(np.array_equal(fl_t[0], _downsample(w["planes"][0]["plane"]))))


def alignment_evidence(w, name):
    from raman.imaging.fl_autoalign import estimate_fl_offset
    from raman.imaging.fl_slots import shift_plane_to_bf
    p = w["planes"][0]
    t0 = time.perf_counter(); a = estimate_fl_offset(w["bf"], p["plane"]); t1 = time.perf_counter()
    print("   estimate_fl_offset(bf, unshifted plane) %s in %.1f s; saved offset %s" % ({k: a.get(k) for k in ("ok", "offset", "inliers", "tiles", "score", "precision_px")}, t1 - t0, p["offset"]))
    sh = shift_plane_to_bf(p["plane"], p["offset"])
    t0 = time.perf_counter(); b = estimate_fl_offset(w["bf"], sh); t1 = time.perf_counter()
    print("   estimate_fl_offset(bf, plane shifted by saved offset) %s in %.1f s" % ({k: b.get(k) for k in ("ok", "offset", "inliers", "tiles", "score", "precision_px")}, t1 - t0))


def levels_evidence(w):
    from raman.targeting.targeting_display import DisplayMixin as DM
    from raman.core.rgba_overlay import bf_display_window, fl_display_window
    ov, ds, H, W = DM._make_overview(None, w["bf"])
    base_bf = bf_display_window(ov)
    print("   BF overview %s ds=%s base window %s after bc %s -> %s" % (ov.shape, ds, tuple(round(x, 1) for x in base_bf), w["bc_bf"], tuple(round(x, 1) for x in levels_for(base_bf, w["bc_bf"]))))
    for p in w["planes"]:
        if p["plane"] is None:
            continue
        ov2, ds2, _, _ = DM._make_overview(None, p["plane"])
        base = fl_display_window(ov2)
        print("   %s overview %s ds=%s base window %s after bc %s -> %s" % (p["label"], ov2.shape, ds2, tuple(round(x, 1) for x in base), p["bc"], tuple(round(x, 1) for x in levels_for(base, p["bc"]))))


def composite_preview(w, name, box):
    from raman.core.rgba_overlay import bf_display_window, fl_display_window, fl_lut
    from raman.imaging.fl_slots import shift_plane_to_bf
    from raman.targeting.targeting_display import DisplayMixin as DM
    from PIL import Image
    bf = w["bf"]
    ov, *_ = DM._make_overview(None, bf)
    lv_bf = levels_for(bf_display_window(ov), w["bc_bf"])
    x0, y0, x1, y1 = box
    def over(base, plane, lv, key, op):
        lo, hi = lv; span = (hi - lo) if hi > lo else 1.0
        idx = np.clip((plane.astype(float) - lo) / span, 0, 1)
        taken = fl_lut(key)[np.rint(idx * 255).astype(np.intp)]
        alpha = taken[..., 3:4].astype(float) / 255.0 * (op / 100.0)
        return base * (1 - alpha) + taken[..., :3].astype(float) * alpha
    grey = np.clip((bf[y0:y1, x0:x1].astype(float) - lv_bf[0]) / (lv_bf[1] - lv_bf[0]), 0, 1) * 255
    rgb0 = np.repeat(grey[..., None], 3, axis=2)
    a, b = rgb0.copy(), rgb0.copy()
    for p in w["planes"]:
        if p["plane"] is None:
            continue
        ovp, *_ = DM._make_overview(None, p["plane"])
        lv = levels_for(fl_display_window(ovp), p["bc"])
        print("   composite levels", p["label"], tuple(round(v, 1) for v in lv))
        a = over(a, p["plane"][y0:y1, x0:x1], lv, p["slot"], p["opacity"] or 70)
        sh = shift_plane_to_bf(p["plane"], p["offset"])
        b = over(b, sh[y0:y1, x0:x1], lv, p["slot"], p["opacity"] or 70)
    Image.fromarray(np.rint(np.hstack([a, b])).astype(np.uint8)).save(os.path.join(HERE, f"preview_{name}_nooffset_vs_offset.png"))
    print("   wrote", f"preview_{name}_nooffset_vs_offset.png")


def synthetic():
    """Three colours and a confirmed wider canvas through the readers, on small bundles written in this scratch folder."""
    from raman.session import view_repair as vr, figure_board as fb
    from raman.imaging import fl_slots as fls
    d = os.path.join(HERE, "synthetic"); os.makedirs(d, exist_ok=True)
    H, W = 600, 840
    rng = np.random.default_rng(0)
    bf = (rng.random((H, W)) * 60000).astype(np.uint16)
    def tb(arr, photometric=None):
        b = io.BytesIO(); tifffile.imwrite(b, arr, photometric=photometric); return b.getvalue()
    blue = np.zeros((H, W, 3), np.uint16); blue[..., 2] = 40000
    green = (rng.random((H, W)) * 1000).astype(np.uint16)      # grayscale file in the Green row
    red_short = np.zeros((H - 20, W, 3), np.uint16); red_short[..., 0] = 500   # 3.3% fewer rows: only a CONFIRMED canvas
    man = {"schema_version": 4, "bright_field": {"filename": "bf.tif", "stored_as": "bright_field.tif", "shape": [H, W]},
           "fluorescence_channels": [
               {"cid": "0", "slot": "blue", "stored_as": "fluorescence_blue.tif", "rot": 0, "offset": [3, 4], "name": "Hoechst", "mode": "intensity", "collapse": "plane", "filename": "b.tif"},
               {"cid": "1", "slot": "green", "stored_as": "fluorescence_green.tif", "rot": 0, "offset": [-2, 1], "name": "", "mode": "intensity", "collapse": "plane", "filename": "g.tif"},
               {"cid": "2", "slot": "red", "stored_as": "fluorescence_red.tif", "rot": 0, "offset": [0, 0], "name": "P21", "mode": "intensity", "collapse": "plane", "filename": "r.tif", "canvas_confirmed": True}],
           "fit_um_per_px": None, "image_um_per_px": 0.5, "image_um_per_px_source": "objective", "display": {}}
    p = os.path.join(d, "three_colour.zip")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("manifest.json", json.dumps(man))
        z.writestr("bright_field.tif", tb(bf))
        z.writestr("fluorescence_blue.tif", tb(blue, "rgb"))
        z.writestr("fluorescence_green.tif", tb(green))
        z.writestr("fluorescence_red.tif", tb(red_short, "rgb"))
    with zipfile.ZipFile(p) as z:
        entries = vr._bundle_fl_entries(json.loads(z.read("manifest.json")))
        print("keys _bundle_fl_entries keeps:", sorted(entries[0].keys()))
        print("offset in entry?", "offset" in entries[0], "canvas_confirmed in entry?", "canvas_confirmed" in entries[2])
        got = vr._bundle_fl_planes(z, (H, W), json.loads(z.read("manifest.json")))
        print("_bundle_fl_planes planes:", {k: v.shape for k, v in got["planes"].items()}, "names", got["names"])
    fp = fb.read_full_panel(p, None, well_id="T")
    print("read_full_panel with no cid: fluorescence", None if fp.fluorescence is None else fp.fluorescence.shape, "um_per_px", fp.um_per_px)
    w = read_well_planes(p)
    print("prototype:", [(q["label"], q["stain"], None if q["plane"] is None else q["plane"].shape, q["offset"]) for q in w["planes"]], "scale", w["um_per_px"], w["scale_source"])
    # every rule on the merged-overlay layout
    merged = np.zeros((40, 50, 3), np.uint16); merged[..., 0] = merged[..., 1] = 9000; merged[..., 2] = 9000; merged[10:20, 10:20, 2] = 30000
    for key in ("blue", "green", "red"):
        s = fls.select_slot_plane(merged, True, key)
        print("merged overlay into the", key, "row -> plane max", int(s.plane.max()), "plane min", int(s.plane.min()), "warning:", (s.warning or "")[:150])
    blue_only = np.zeros((40, 50, 3), np.uint16); blue_only[..., 2] = 5000
    for key in ("blue", "green"):
        try:
            s = fls.select_slot_plane(blue_only, True, key); print("blue-only RGB into", key, "row ok; warning", s.warning)
        except ValueError as e:
            print("blue-only RGB into", key, "row REFUSED:", str(e)[:170])
    gray = (rng.random((40, 50)) * 100).astype(np.uint16)
    print("grayscale into red row:", fls.select_slot_plane(gray, False, "red").plane.shape)


if __name__ == "__main__":
    which = sys.argv[1:] or ["real", "synthetic"]
    if "synthetic" in which:
        synthetic()
    if "part2" in which:
        from raman.session import figure_board as fb
        b, v = os.path.join(WELL1, "wells", "A1.zip"), os.path.join(WELL1, "views", "A1.npz")
        print("Well A1 40x view record exists:", os.path.exists(v))
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("Well A1 40x", w, time.perf_counter() - t0)
        alignment_evidence(w, "WellA1")
        print("   read_full_panel scale on this well:", fb.read_full_panel(b, None, well_id="A1").um_per_px)
        del w
        b, v = os.path.join(DOXO, "wells", "A5.zip"), os.path.join(DOXO, "views", "A5.npz")
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("Doxo A5 (crop, kept capture, resampled FL)", w, time.perf_counter() - t0)
        check_against_thumbnail(w, v)
        del w
        b2, v2 = os.path.join(DOXO, "wells", "A1.zip"), os.path.join(DOXO, "views", "A1.npz")
        t0 = time.perf_counter(); w = read_well_planes(b2, v2); summarize("Doxo A1 (sibling: capture-fit scale?)", w, time.perf_counter() - t0)
        del w
        t0 = time.perf_counter(); fp = fb.read_full_panel(b, None, well_id="A5")
        print("read_full_panel crop well with NO view path: BF", fp.bright_field.shape, "%.1f s" % (time.perf_counter() - t0), "peak %.2f GB" % peak())
        with np.load(v) as z:
            bft = z["bf"]
        from raman.session.well_view import _downsample
        print("   no-view read equals the well's thumbnail?", bool(np.array_equal(bft, _downsample(fp.bright_field))))
    if "real" in which:
        from raman.session import figure_board as fb
        # embedded well, one colour, offset
        b, v = os.path.join(PHDF, "wells", "A1.zip"), os.path.join(PHDF, "views", "A1.npz")
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("pHDF A1", w, time.perf_counter() - t0)
        check_against_thumbnail(w, v); levels_evidence(w); alignment_evidence(w, "pHDF_A1")
        composite_preview(w, "pHDF_A1", (4700, 3700, 5500, 4300))
        del w
        # Lyophilized: no colour, no scale
        b, v = os.path.join(LYO, "wells", "A2.zip"), os.path.join(LYO, "views", "A2.npz")
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("Lyophilized A2", w, time.perf_counter() - t0)
        check_against_thumbnail(w, v); levels_evidence(w)
        fp = fb.read_full_panel(b, v, well_id="A2"); print("   read_full_panel um_per_px", fp.um_per_px, "bar:", fb.scale_bar(fp.um_per_px, 50.0).refused[:90])
        del w, fp
        # Well A1 40x: file larger than the BF on both axes, negative offset
        b, v = os.path.join(WELL1, "wells", "A1.zip"), os.path.join(WELL1, "views", "A1.npz")
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("Well A1 40x", w, time.perf_counter() - t0)
        check_against_thumbnail(w, v); alignment_evidence(w, "WellA1")
        del w
        # A crop of a kept capture, FL at another resolution
        b, v = os.path.join(DOXO, "wells", "A5.zip"), os.path.join(DOXO, "views", "A5.npz")
        t0 = time.perf_counter(); w = read_well_planes(b, v); summarize("Doxo A5 (crop, kept capture, resampled FL)", w, time.perf_counter() - t0)
        check_against_thumbnail(w, v)
        del w
        b2, v2 = os.path.join(DOXO, "wells", "A1.zip"), os.path.join(DOXO, "views", "A1.npz")
        t0 = time.perf_counter(); w = read_well_planes(b2, v2); summarize("Doxo A1 (sibling: capture-fit scale?)", w, time.perf_counter() - t0)
        del w
        t0 = time.perf_counter(); fp = fb.read_full_panel(b, None, well_id="A5"); print("read_full_panel crop well with NO view path: BF", fp.bright_field.shape, "%.1f s" % (time.perf_counter() - t0), "peak %.2f GB" % peak())
        with np.load(v) as z:
            bft = z["bf"]
        from raman.session.well_view import _downsample
        print("   no-view read equals the well's thumbnail?", bool(np.array_equal(bft, _downsample(fp.bright_field))))
