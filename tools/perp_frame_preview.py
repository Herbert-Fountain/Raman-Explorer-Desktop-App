"""perp_frame_preview.py — dev harness to VISUALLY REVIEW perplexity-animation output.

An exported GIF can't be inspected directly in a coding session, so this renders representative
frames of the animation (using the real pure pipeline: compute_animation → sweep_gif.render_frames)
to PNGs that a developer (or an AI session) can open and check for clipping, legends, labels,
grid, etc. Also writes a small looping GIF so the motion can be spot-checked.

Usage:
    python tools/perp_frame_preview.py [outdir]
It renders a matrix of scenarios (continuous vs threshold; fl / area / band; label + axes on/off)
and prints each PNG path. Deterministic (seeded synthetic data).
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from raman.analysis import perplexity_animation_panel as pap   # noqa: E402
from raman.analysis import sweep_gif as sg                      # noqa: E402
from raman.core import tsne_animation as ta                     # noqa: E402
from PIL import Image                                           # noqa: E402


def _synthetic(n=400, n_wn=120, seed=0):
    rng = np.random.default_rng(seed)
    spec = np.vstack([rng.normal(0, 1, (n // 2, n_wn)),
                      rng.normal(3, 1, (n - n // 2, n_wn))]).astype(float)
    wn = np.linspace(400.0, 3100.0, n_wn)
    area = rng.uniform(50, 500, n)
    fl = np.concatenate([rng.uniform(0, 1, n // 2), rng.uniform(4, 6, n - n // 2)])
    return spec, {"area": area, "fl": fl, "spectra": spec, "wn": wn,
                  "area_label": "Cell Area (µm²)"}


def render_preview(overrides=None, *, outdir, name, frame="first", spec=None, scalars=None):
    """Render ONE representative frame (first/mid/last) of an animation to a PNG. Returns the path."""
    if spec is None:
        spec, scalars = _synthetic()
    s = ta.default_settings()
    s.update(perp_start=2, perp_stop=8, perp_step=3)   # small sweep: fast; layout/legend identical
    if overrides:
        s.update(overrides)
    s = ta.sanitize(s)
    res = pap.compute_animation(spec, scalars, s)
    imgs = sg.render_frames(
        res["frames"], res["colors"], dpi=s["dpi"], perplexities=res["perplexities"],
        show_label=s["show_label"], colorbar=res.get("colorbar"),
        show_axes=s.get("show_axes", False), show_grid=s.get("show_grid", False),
        highlight=res.get("highlight"))
    idx = {"first": 0, "mid": len(imgs) // 2, "last": len(imgs) - 1}.get(frame, 0)
    os.makedirs(outdir, exist_ok=True)
    p = os.path.join(outdir, f"{name}.png")
    Image.fromarray(np.asarray(imgs[idx], np.uint8)).save(p)
    # also a tiny looping GIF for motion spot-checks
    gp = os.path.join(outdir, f"{name}.gif")
    sg.write_gif(imgs, gp, fps=s["fps"], loop=0)
    return p, imgs[idx].shape


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "perp_preview")
    spec, scalars = _synthetic()
    scenarios = {
        "band_threshold": {"coloring_mode": "band", "color_sub": "threshold", "band_lo": 2850,
                           "band_hi": 2960, "threshold_pct": 10, "threshold_mode": "both"},
        "fl_continuous": {"coloring_mode": "fl", "color_sub": "continuous", "cmap": "magma"},
        "area_continuous": {"coloring_mode": "area", "color_sub": "continuous", "cmap": "viridis"},
        "band_threshold_axesgrid": {"coloring_mode": "band", "color_sub": "threshold",
                                    "band_lo": 900, "band_hi": 2100, "threshold_mode": "positive",
                                    "show_axes": True, "show_grid": True},
    }
    for name, ov in scenarios.items():
        p, shape = render_preview(ov, outdir=outdir, name=name, spec=spec, scalars=scalars)
        print(f"{name:26s} {shape[1]}x{shape[0]} px  ->  {p}")


if __name__ == "__main__":
    main()
