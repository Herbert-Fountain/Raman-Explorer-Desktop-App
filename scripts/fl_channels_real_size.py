"""fl_channels_real_size.py — run the ``fl_channels`` operator flow at REAL whole-slide size, under memory
budgets. MANUAL verification (not CI): it needs a desktop session with a GPU (napari's GL canvas), about
16 GB of free disk, and roughly ten minutes.

Run from the repo root:

    PYTHONPATH=src python scripts/fl_channels_real_size.py [--workdir DIR] [--keep]

Why it exists: small fixtures have twice hidden multi-GB failures in this app (a 3.6 GB preview allocated on
the UI thread; per-file transients), and three fluorescence colors multiply every per-plane cost. The only
real whole-slide fluorescence on disk carries a single stain, so splitting it would give colors that are
empty or identical and could not expose a color bound to the wrong data. So it:

1. streams the bright field out of the Antimycin session zip (stored uncompressed, 9569 x 27100 RGB uint16),
2. writes three per-color RGB tiffs of that size with DISTINCT content, each stain only in its own plane
   (``gui_flows.make_fl_channel_tiffs``),
3. derives the RSS budgets below from the image size, prints the derivation, and
4. runs ``python -m raman.app.gui_flows --flow fl_channels`` on those files with the budgets, returning its
   exit code (non-zero if any step, including a budget, fails).

Budget terms (MB = 1e6 bytes; n = megapixels of the slide; ds = the overview downsample factor):
  BASE        700      RSS with Targeting Setup open before any image (measured 670-672 MB, PySide6, 2026-09-14)
  bf          4n + 4n/ds^2      float32 grayscale bright field + its overview   (measured +1,069 MB)
  color       2n + 2n/ds^2      one uint16 color plane + its overview            (measured +529 MB, today's loader)
  labels      4n                int32 label mask built by the first Compute       (measured +1,041 MB)
  cmask       n                 bool cell mask alive during a Compute
  color_load  6n + 2n           one RGB decode (3 x uint16) + the selected plane's copy
  bf_load     6n + 4n           the bright field's RGB decode + its float32 grayscale (measured peak +2,597 MB)
  lod         4 x 8192^2 bytes  8-bit display buffers for the bright field + three color details when zoomed
  steady      = BASE + bf + 3 color                                            x 1.08
  peak        = max(BASE + bf + 2 color + color_load,
                    BASE + bf + 3 color + labels + cmask + lod)                 x 1.10
  reopen_peak = BASE + bf_load + labels + 2 color + color_load                 x 1.10  (Blue was removed)
  release     = 300 MB above BASE after Remove (bright field)

What each budget catches at 9569 x 27100 (steady 3,634 / peak 5,423 / reopen 8,218 MB): a color plane kept
as a view of its whole RGB read (+1,037 MB per color); planes stored as float32 (+519 MB per color); an
(N, H, W) stack copy (+1,556 MB); two color loads at once (+2,075 MB); a save that reads the embedded
originals into RAM (+4,750 MB); a reopen that decodes every color in parallel (+2,075 MB); and a removed
image still pinned by a drawn item or a channel record (>= 519 MB).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_SRC = os.path.join(_ROOT, "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

DEFAULT_ZIP = os.path.join(_ROOT, "data", "targeting", "sessions", "Antimycin pHDFs 8_32_26.zip")
BASE_MB = 700.0
CROP_MAX = 8192                  # targeting_display._lod_update_single's full-resolution detail crop side
OVERVIEW_MAX_PX = 24_000_000     # targeting_display._make_overview: whole images at or under this are not reduced
OVERVIEW_MAX_SIDE = 5000


def overview_ds(h, w):
    """The overview downsample factor ``_make_overview`` picks for an ``h`` x ``w`` image."""
    if h * w <= OVERVIEW_MAX_PX:
        return 1
    return max(1, math.ceil(max(h, w) / float(OVERVIEW_MAX_SIDE)))


def budgets(h, w):
    """The four RSS budgets (MB) for an ``h`` x ``w`` slide, plus the terms they were built from."""
    n = h * w / 1e6
    ds = overview_ds(h, w)
    ov = n / (ds * ds)
    t = {"base": BASE_MB, "bf": 4 * n + 4 * ov, "color": 2 * n + 2 * ov, "labels": 4 * n, "cmask": n,
         "color_load": 6 * n + 2 * n, "bf_load": 6 * n + 4 * n, "lod": 4 * CROP_MAX * CROP_MAX / 1e6}
    steady = t["base"] + t["bf"] + 3 * t["color"]
    peak = max(t["base"] + t["bf"] + 2 * t["color"] + t["color_load"],
               t["base"] + t["bf"] + 3 * t["color"] + t["labels"] + t["cmask"] + t["lod"])
    reopen = t["base"] + t["bf_load"] + t["labels"] + 2 * t["color"] + t["color_load"]
    return {"steady": round(steady * 1.08), "peak": round(peak * 1.10), "release_slack": 300,
            "reopen_peak": round(reopen * 1.10), "ds": ds, "terms": {k: round(v, 1) for k, v in t.items()}}


def main(argv=None):
    from raman.app import gui_flows
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", default=DEFAULT_ZIP, help="session zip whose bright field sets the slide size")
    ap.add_argument("--workdir", default=None,
                    help="where to write the inputs; reused and never deleted (default: a new temp dir)")
    ap.add_argument("--keep", action="store_true", help="keep the ~6 GB of generated inputs in the temp dir")
    args = ap.parse_args(argv)

    created = args.workdir is None
    workdir = tempfile.mkdtemp(prefix="fl_real_size_") if created else args.workdir
    os.makedirs(workdir, exist_ok=True)
    try:
        with zipfile.ZipFile(args.zip) as z:
            member = json.loads(z.read("manifest.json"))["bright_field"]["stored_as"]
            stored = z.getinfo(member).compress_type == zipfile.ZIP_STORED
        print(f"bright field member: {member} ({'stored' if stored else 'COMPRESSED — slower to extract'})",
              flush=True)
        bf = gui_flows.extract_zip_member(args.zip, member, os.path.join(workdir, member))
        h, w, dtype = gui_flows.tiff_plane_info(bf)
        print(f"slide: {h} x {w} {dtype}", flush=True)
        fl = gui_flows.make_fl_channel_tiffs(os.path.join(workdir, "fl"), (h, w))
        b = budgets(h, w)
        print("budget terms (MB):", json.dumps(b["terms"]), f"ds={b['ds']}", flush=True)
        print(f"budgets (MB): steady {b['steady']}  peak {b['peak']}  release slack {b['release_slack']}  "
              f"reopen peak {b['reopen_peak']}", flush=True)
        cmd = [sys.executable, "-m", "raman.app.gui_flows", "--flow", "fl_channels", "--bf", bf,
               "--fl-blue", fl["blue"], "--fl-green", fl["green"], "--fl-red", fl["red"],
               "--rss-steady-mb", str(b["steady"]), "--rss-peak-mb", str(b["peak"]),
               "--rss-release-slack-mb", str(b["release_slack"]),
               "--rss-reopen-peak-mb", str(b["reopen_peak"])]
        env = dict(os.environ, PYTHONPATH=_SRC)
        print("running:", " ".join(cmd), flush=True)
        return subprocess.run(cmd, cwd=_ROOT, env=env).returncode
    finally:
        if created and not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
