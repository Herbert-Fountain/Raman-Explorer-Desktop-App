"""Smoke: the focal-banding pure path the napari UI calls actually wires up.

Not a Qt test (the GUI needs OpenGL) — this exercises the headless-safe path the
UI hooks depend on: landmarks Z -> focus surface -> bands -> per-band files, and
the per-band result merge over the committed real fixture.

Run: python src/_smoke_focal_bands_ui.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))  # repo/src (contains raman/)

import numpy as np

from raman.core import landmarks as lmk
from raman.imaging.focus_surface import fit_focus_surface
from raman.imaging import focal_bands as fb
from raman.targeting.pointlist_export import write_band_pointlists
from raman.targeting.targeting import TargetPoint
from raman.session import pointlist_results as plr

# --- calibrate: 9 Z-landmarks on a tilted plane (stage µm, z) -----------------
lms = []
for gx in (0, 4500, 9000):
    for gy in (0, 4000, 8000):
        lms.append({"label": f"L{gx}_{gy}", "pixel": [gx, gy],
                    "stage": [gx, gy], "z": 0.009 * gy})   # ~9 µm/mm Y tilt
xy, z = lmk.landmark_xyz_arrays(lms)
surf = fit_focus_surface(np.column_stack([xy, z]))

# --- band a handful of gated cells + export -----------------------------------
cells = [TargetPoint(f"cell_{i:04d}", float(x), float(y), "cell", i)
         for i, (x, y) in enumerate([(1000, 800), (5000, 4000), (8500, 7800)])]
plan = fb.assign_bands(np.array([[c.x_um, c.y_um] for c in cells]), surf, 1.0)
with tempfile.TemporaryDirectory() as d:
    files = write_band_pointlists(cells, plan, d)
    assert files and plan.n_bands >= 1
    print(f"OK  surface RMS={surf.rms_residual_um:.3f} µm; "
          f"{plan.n_bands} bands; {len(files)} band files written")

# --- merge the real fixture back through the load path ------------------------
fixture = os.path.join(os.path.dirname(__file__), "testdata", "pointlist_sample.csv")
res = plr.merge_band_results([fixture])
assert res.spectra.shape[0] == 2 and res.n_blanks == 1
print(f"OK  merged fixture -> {res.spectra.shape[0]} cells "
      f"× {res.spectra.shape[1]} wn; {res.n_blanks} blanks")
print("SMOKE PASS")
