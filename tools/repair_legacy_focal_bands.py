"""Repair a legacy focal-band session whose band list scatters on reopen.

WHY THIS EXISTS
---------------
Save_Session_21 (well HDF7_2D_26) was collected on 2026-07-05 in six focal bands
(b4, b9, b11, b12, b13, b15 under a z0=0.5 grid — see the operator's 7/5 screenshot).
Between collection (7/5) and the reopened save (7/7) some low cells were excluded/gated,
which lifted z0 by ~2 um (half a band). The band NUMBER is ``floor((Z - z0)/4um)``, so a
z0 shift renumbers every band and the live recompute smears each collected band across two
current bins. The focus SURFACE never moved (landmarks byte-identical across saves 13-22),
so every cell's predicted-Z is unchanged — the information is NOT lost.

The per-band cell membership is recoverable EXACTLY from the incremental save series: each
save added one collection event, so the cells present in save N but not save N-1 are exactly
that band's cells. This script reconstructs that membership, validates it against the 7/5
screenshot's cell counts, and writes a REPAIRED COPY of the session (originals untouched) that
carries the reconstruction as:
  * ``cell_collect_z``  — per-cell band-centre focus-Z (the durable provenance; str(cid)->um)
  * one backfilled ``AcquisitionSession`` (round "r1") whose ``focal_band_plan`` snapshot the
    existing read-only band-list review path renders as the clean six-band table.

No app code changes: the repaired data flows through the already-tested snapshot-review display.

USAGE
-----
    python tools/repair_legacy_focal_bands.py            # writes *_REPAIRED.zip next to the source
Run from the repo root. Reads predicted-Z from a sidecar the caller supplies (predz.json) OR
falls back to the band-centre for the single-band events (only the 9|11 split needs per-cell Z).
"""
import json
import os
import shutil
import sys
import zipfile

# ---- inputs -----------------------------------------------------------------
BASE = "data/targeting/sessions"
OLD = os.path.join(BASE, "Old Save Sessions")
SRC = os.path.join(BASE, "Save_Session_21_Date_7_7_26.zip")
DST = os.path.join(BASE, "Save_Session_21_Date_7_7_26_REPAIRED.zip")
PREDZ = os.environ.get("PREDZ_JSON")   # optional {per_cell:[[cid,z,inhull,measured]...]} for the 9|11 split

WIDTH = 4.0
TOL = 2.0
Z0_COLLECT = 0.5                       # grid origin at collection (from the 7/5 screenshot: b0 Z=+2.5)

def set_z(band_index):
    return Z0_COLLECT + (band_index + 0.5) * WIDTH

# The incremental saves and the band index each transition ADDED (from bands_collected deltas).
# Growth transitions only (saves 15,17,19,21,22 repeat their predecessor -> no new cells).
EVENTS = [
    ("13", "Save_Session_13_Date_7_5_26.zip", [4]),
    ("14", "Save_Session_14_Date_7_5_26.zip", [15]),
    ("16", "Save_Session_16_Date_7_5_26.zip", [13]),
    ("18", "Save_Session_18_Date_7_5_26.zip", [9, 11]),   # two bands added together -> split by Z
    ("20", "Save_Session_20_Date_7_5_26.zip", [12]),
]
# 7/5 screenshot per-band cell counts, for VALIDATION (band_index -> cells):
SCREENSHOT = {4: 323, 9: 283, 11: 361, 12: 345, 13: 385, 15: 354}


def _measured(path):
    with zipfile.ZipFile(path) as z:
        d = json.loads(z.read("manifest.json")).get("display") or {}
    return set(int(x) for x in (d.get("measured_ids") or []))


def _path_for(fname):
    p = os.path.join(OLD, fname)
    return p if os.path.exists(p) else os.path.join(BASE, fname)


def main():
    if not os.path.exists(SRC):
        print(f"source session not found: {SRC}"); return 1

    # optional per-cell predicted-Z (only needed to split the combined 9|11 event)
    cid2z = {}
    if PREDZ and os.path.exists(PREDZ):
        pj = json.load(open(PREDZ))
        cid2z = {int(r[0]): float(r[1]) for r in pj.get("per_cell", [])}

    # 1) reconstruct per-band cell membership from consecutive-save set differences
    prev = set()
    cell_collect_z = {}          # cid -> set_z (float)
    per_band = {}                # band_index -> [cid...]
    unsplit_missing_z = []
    for name, fname, bands in EVENTS:
        m = _measured(_path_for(fname))
        new = m - prev
        prev = m
        if len(bands) == 1:
            bi = bands[0]
            for cid in new:
                cell_collect_z[cid] = set_z(bi)
                per_band.setdefault(bi, []).append(cid)
        else:
            # two bands added together (9 & 11): assign each cell to the NEAREST band set-Z
            lo, hi = sorted(bands)                 # 9, 11
            thr = (set_z(lo) + set_z(hi)) / 2.0    # 42.5 = midpoint (band-10 centre)
            for cid in new:
                z = cid2z.get(cid)
                if z is None:
                    unsplit_missing_z.append(cid)
                    bi = hi                          # fallback: the larger, denser band
                else:
                    bi = lo if z < thr else hi
                cell_collect_z[cid] = set_z(bi)
                per_band.setdefault(bi, []).append(cid)

    # 2) VALIDATE reconstructed counts against the 7/5 screenshot
    print("=== reconstruction vs 7/5 screenshot ===")
    ok = True
    for bi in sorted(per_band):
        n = len(per_band[bi]); exp = SCREENSHOT.get(bi)
        tag = "" if exp is None else (f"  (screenshot {exp}, diff {n-exp:+d})")
        if exp is not None and abs(n - exp) > 2:
            ok = False; tag += "  <-- MISMATCH"
        print(f"  band {bi:2d}  z {set_z(bi):+5.1f} um   {n:4d} cells{tag}")
    print(f"  total reconstructed cells: {len(cell_collect_z)}")
    if unsplit_missing_z:
        print(f"  NOTE: {len(unsplit_missing_z)} cell(s) in the 9|11 event had no predicted-Z; "
              f"assigned to band 11 (fallback).")
    if not ok:
        print("VALIDATION FAILED — not writing repaired file."); return 2

    # 3) build the DISPLAY-ONLY collected-band snapshot (NOT an AcquisitionSession).
    #    A session would reclassify the well as 'committed', which invalidates the day-0 calibration on
    #    reopen (area um^2 -> px^2) AND makes the frozen-labels guard FATAL on the 6 pre-existing orphan
    #    cells this well has always tolerated (measured ids absent from labels.npz). The snapshot rides on
    #    a display-only state key (collected_band_snapshot) instead, leaving committed=False untouched.
    with zipfile.ZipFile(SRC) as z:
        man = json.loads(z.read("manifest.json"))
    measured_all = sorted(_measured(SRC))
    notes = ("Reconstructed by diffing measured_ids across incremental saves 13,14,16,18,20 (each save "
             "added one collection event); band set-Z from the collection-time z0=0.5 grid (7/5 plan). "
             "Band membership is exact; set-Z is the nominal band centre (displayed geometry only — "
             "spectra are independent of it).")
    if unsplit_missing_z:
        notes += (f" {len(unsplit_missing_z)} cell(s) {sorted(int(c) for c in unsplit_missing_z)} in the "
                  f"9|11 event lacked a predicted-Z and were assigned to band 11 by nearest-band fallback.")

    snapshot = {
        "tolerance_um": TOL, "band_width_um": WIDTH, "z0_um": Z0_COLLECT,
        "n_bands": len(per_band),
        "bands": [{"index": int(bi), "set_z_um": float(set_z(bi)),
                   "n_round_cells": int(len(per_band[bi]))} for bi in sorted(per_band)],
        "reconstructed": True,     # provenance flag: reconstructed, NOT recorded live at collection time
        "reconstructed_from": "incremental saves 13-20",
        "reconstruction_notes": notes,
    }

    # 4) write the REPAIRED copy: verbatim entries + (cell_collect_z + collected_band_snapshot) in display
    man.setdefault("display", {})
    man["display"]["cell_collect_z"] = {str(int(k)): float(v) for k, v in cell_collect_z.items()}
    man["display"]["collected_band_snapshot"] = snapshot
    if os.path.exists(DST):
        os.remove(DST)
    with zipfile.ZipFile(SRC) as zin, zipfile.ZipFile(DST, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename == "manifest.json":
                continue
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("manifest.json", json.dumps(man))
    print(f"\nWROTE repaired copy: {DST}")
    print(f"  {len(measured_all)} measured cells, {len(per_band)}-band display-only snapshot "
          f"(reconstructed=True); committed-well state NOT triggered.")
    print(f"  disclosure: {notes}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
