"""Guard for tools/perp_frame_preview.py — the dev harness that renders perplexity-animation
frames to PNGs so a coding session (which can't open a GIF) can VISUALLY review export output.

The harness drives the real pure pipeline (compute_animation -> sweep_gif.render_frames). If any of
those signatures drift, importing/running the harness breaks silently and future sessions lose the
ability to inspect what the exported GIF looks like. This test keeps it working and asserts the
axes/grid toggles actually flow through to a rendered frame.
"""
import importlib.util
from pathlib import Path

import numpy as np
from PIL import Image


def _load_harness():
    # tools/ is not on testpaths (["src"]); load the harness module directly by file path.
    root = Path(__file__).resolve().parents[3]
    path = root / "tools" / "perp_frame_preview.py"
    assert path.exists(), f"harness missing: {path}"
    spec = importlib.util.spec_from_file_location("perp_frame_preview", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_harness_renders_a_reviewable_png(tmp_path):
    h = _load_harness()
    p, shape = h.render_preview(
        {"coloring_mode": "band", "color_sub": "threshold", "band_lo": 900, "band_hi": 2100,
         "threshold_mode": "positive"},
        outdir=str(tmp_path), name="band_threshold")
    assert Path(p).exists()
    with Image.open(p) as im:
        assert im.size[0] > 400 and im.size[1] > 400   # a real, inspectable frame
    # the threshold legend reserves a right column -> the frame is wider than it is tall
    assert shape[1] > shape[0]


def test_harness_axes_grid_toggle_changes_output(tmp_path):
    h = _load_harness()
    base = {"coloring_mode": "band", "color_sub": "threshold", "band_lo": 900, "band_hi": 2100,
            "threshold_mode": "positive"}
    p_off, _ = h.render_preview(dict(base, show_axes=False, show_grid=False),
                                outdir=str(tmp_path), name="off")
    p_on, _ = h.render_preview(dict(base, show_axes=True, show_grid=True),
                               outdir=str(tmp_path), name="on")
    a = np.asarray(Image.open(p_off).convert("RGB"))
    b = np.asarray(Image.open(p_on).convert("RGB"))
    assert a.shape == b.shape and not np.array_equal(a, b)   # axes+grid visibly changed the frame
