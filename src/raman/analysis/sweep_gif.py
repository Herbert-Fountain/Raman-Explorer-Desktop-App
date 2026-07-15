"""sweep_gif.py — pure frame rendering (matplotlib Agg) + looping-GIF assembly (Pillow).

Renders each (N,2) frame of the perplexity animation as an RGBA image with FIXED axes (so the
view never rescales), fixed point colors, and an optional perplexity label; assembles them into
an infinitely-looping GIF. Headless (Agg) so it is unit-testable and runs off the UI thread.
"""
from __future__ import annotations

import numpy as np


def _axis_limits(frames: np.ndarray, pad: float = 0.06):
    allpts = frames.reshape(-1, 2)
    lo = allpts.min(0); hi = allpts.max(0)
    span = np.maximum(hi - lo, 1e-9); m = span * pad
    return (lo[0] - m[0], hi[0] + m[0]), (lo[1] - m[1], hi[1] + m[1])


def _draw_scale(fig, cax, colorbar):
    """Draw the color scale onto axes `cax`: a continuous colorbar (with label/units) or a
    top/bottom-percentile legend. `colorbar` is the dict built by the panel (kind + metadata)."""
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    from matplotlib.patches import Rectangle
    kind = colorbar.get("kind")
    label = str(colorbar.get("label", ""))
    if kind == "continuous":
        vmin = float(colorbar.get("vmin", 0.0)); vmax = float(colorbar.get("vmax", 1.0))
        sm = ScalarMappable(norm=Normalize(vmin=vmin, vmax=vmax), cmap=colorbar.get("cmap", "magma"))
        cb = fig.colorbar(sm, cax=cax)
        cb.set_label(label, fontsize=11)
        cb.ax.tick_params(labelsize=8)
    else:  # threshold legend
        cax.set_xlim(0, 1); cax.set_ylim(0, 1); cax.axis("off")
        cax.set_title(label, fontsize=10, loc="left")
        rows = []
        mode = colorbar.get("mode", "both"); pct = float(colorbar.get("pct", 10.0))
        if mode in ("positive", "both"):
            rows.append((colorbar.get("pos_color"), f"Top {pct:.0f}%"))
        if mode in ("negative", "both"):
            rows.append((colorbar.get("neg_color"), f"Bottom {pct:.0f}%"))
        rows.append(((0.5, 0.5, 0.5, 1.0), "Other"))
        for j, (rgba, txt) in enumerate(rows):
            y = 0.8 - j * 0.22
            cax.add_patch(Rectangle((0.05, y - 0.06), 0.16, 0.12, facecolor=rgba, edgecolor="0.5"))
            cax.text(0.28, y, txt, va="center", ha="left", fontsize=9)


def render_frames(frames: np.ndarray, colors: np.ndarray, *, dpi: int = 200,
                  perplexities=None, show_label: bool = False, colorbar=None,
                  point_size: float = 18.0, size_in: float = 5.0) -> list:
    """Render each frame to an RGBA uint8 array. Fixed axes across all frames; `colors` is a
    fixed (N,4) RGBA. When `show_label` and `perplexities` are given, burns 'Perplexity = P'
    top-left. When `colorbar` (a dict from the panel) is given, draws the matching color scale
    bar / threshold legend on the right (with its variable label + units)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    frames = np.asarray(frames, float)
    (x0, x1), (y0, y1) = _axis_limits(frames)
    imgs = []
    for k in range(frames.shape[0]):
        fig = plt.figure(figsize=(size_in, size_in), dpi=int(dpi))
        if colorbar:
            ax = fig.add_axes([0.02, 0.03, 0.80, 0.94])
            cax = (fig.add_axes([0.86, 0.12, 0.035, 0.76]) if colorbar.get("kind") == "continuous"
                   else fig.add_axes([0.83, 0.10, 0.15, 0.80]))
        else:
            ax = fig.add_axes([0, 0, 1, 1]); cax = None
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.axis("off")
        ax.scatter(frames[k, :, 0], frames[k, :, 1], s=point_size, c=colors, edgecolors="none")
        if show_label and perplexities is not None:
            ax.text(0.02, 0.97, f"Perplexity = {float(perplexities[k]):.0f}",
                    transform=ax.transAxes, va="top", ha="left", fontsize=14,
                    color="black", bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))
        if cax is not None:
            _draw_scale(fig, cax, colorbar)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba()).copy()
        imgs.append(buf)
        plt.close(fig)
    return imgs


def write_gif(images: list, path: str, *, fps: int = 15, loop: int = 0) -> None:
    """Assemble RGBA uint8 frames into a looping GIF (Pillow). `loop=0` = infinite."""
    from PIL import Image
    pil = [Image.fromarray(np.asarray(im, np.uint8)).convert("P", palette=Image.ADAPTIVE)
           for im in images]
    duration = max(1, int(round(1000.0 / max(1, int(fps)))))
    pil[0].save(path, save_all=True, append_images=pil[1:], duration=duration,
                loop=int(loop), disposal=2, optimize=False)
