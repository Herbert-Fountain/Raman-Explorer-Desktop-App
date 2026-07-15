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


def render_frames(frames: np.ndarray, colors: np.ndarray, *, dpi: int = 200,
                  perplexities=None, show_label: bool = False, point_size: float = 18.0,
                  size_in: float = 5.0) -> list:
    """Render each frame to an RGBA uint8 array. Fixed axes across all frames; `colors` is a
    fixed (N,4) RGBA. When `show_label` and `perplexities` are given, burns 'perplexity = P'
    top-left of each frame."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    frames = np.asarray(frames, float)
    (x0, x1), (y0, y1) = _axis_limits(frames)
    imgs = []
    for k in range(frames.shape[0]):
        fig = plt.figure(figsize=(size_in, size_in), dpi=int(dpi))
        ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(x0, x1); ax.set_ylim(y0, y1)
        ax.axis("off")
        ax.scatter(frames[k, :, 0], frames[k, :, 1], s=point_size, c=colors,
                   edgecolors="none")
        if show_label and perplexities is not None:
            ax.text(0.02, 0.97, f"perplexity = {float(perplexities[k]):.0f}",
                    transform=ax.transAxes, va="top", ha="left", fontsize=14,
                    color="black", bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))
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
