"""sweep_gif.py — pure frame rendering (matplotlib Agg) + looping-GIF assembly (Pillow).

Renders each (N,2) frame of the perplexity animation as an RGBA image with FIXED axes sized to the
whole sweep (so the view never rescales and every frame fits inside one stable frame), fixed point
colors, and an optional perplexity label; assembles them into an infinitely-looping GIF. The live
pyqtgraph view is pinned to the SAME whole-sweep extent while animating, so the two match. Headless
(Agg) so it is unit-testable and runs off the UI thread.
"""
from __future__ import annotations

import numpy as np


def _axis_limits(frames: np.ndarray, pad: float = 0.06):
    allpts = frames.reshape(-1, 2)
    lo = allpts.min(0); hi = allpts.max(0)
    span = np.maximum(hi - lo, 1e-9); m = span * pad
    return (lo[0] - m[0], hi[0] + m[0]), (lo[1] - m[1], hi[1] + m[1])


def _split_caption(caption):
    """Split a leading WARNING line off the caption. Returns (warning, rest), either possibly None.

    A caption whose first line starts with "⚠" is a verdict, not small print — `substrate_confound`
    puts the embedding's substrate verdict there so it reaches the exported GIF, which carries no
    Qt banner and is the artifact most likely to be shown to someone who never opened the app.
    Rendered in the banner's red rather than the caption's grey, because an unmissable warning that
    is then drawn as 8pt grey small print is a warning that failed.
    """
    if not caption:
        return None, None
    parts = str(caption).split("\n", 1)
    if parts[0].lstrip().startswith("⚠"):
        rest = parts[1].strip() if len(parts) > 1 else ""
        return parts[0].strip(), (rest or None)
    return None, str(caption)


def _wrap_lines(text, fig_w_in, fontsize):
    """Wrap `text` to the canvas width and return the lines.

    Done here rather than with matplotlib's ``wrap=True`` because that reflows at DRAW time: the
    layout code cannot then know how tall the block will be, so it cannot reserve room for it, and
    a two-line caption under a three-line warning silently overlaps. The 0.55 is an average
    glyph-width-to-point-size ratio for the default sans face — approximate on purpose, and only
    ever used to pick a line count.
    """
    import textwrap
    cpl = max(30, int(fig_w_in * 72.0 / (float(fontsize) * 0.55)))
    return textwrap.wrap(str(text), cpl) or [""]


def _draw_scale(fig, cax, colorbar):
    """Draw the top/bottom-percentile THRESHOLD legend onto axes `cax` (swatches + labels), kept
    inside cax's own [0,1] coords so a long label / row never clips the frame. (Continuous scales are
    drawn by render_colorbar_image and embedded by render_frames, so both live view and GIF match.)"""
    from matplotlib.patches import Rectangle
    label = str(colorbar.get("label", ""))
    cax.set_xlim(0, 1); cax.set_ylim(0, 1); cax.axis("off")
    import textwrap                                          # wrap a long label to fit the column
    cax.text(0.0, 0.98, "\n".join(textwrap.wrap(label, 18)) or " ",
             va="top", ha="left", fontsize=9, weight="bold")
    rows = []
    mode = colorbar.get("mode", "both"); pct = float(colorbar.get("pct", 10.0))
    if mode in ("positive", "both"):
        rows.append((colorbar.get("pos_color"), f"Top {pct:.0f}%"))
    if mode in ("negative", "both"):
        rows.append((colorbar.get("neg_color"), f"Bottom {pct:.0f}%"))
    rows.append(((0.5, 0.5, 0.5, 1.0), "Other"))
    for j, (rgba, txt) in enumerate(rows):
        y = 0.62 - j * 0.18
        cax.add_patch(Rectangle((0.0, y - 0.05), 0.18, 0.10, facecolor=rgba, edgecolor="0.5"))
        cax.text(0.26, y, txt, va="center", ha="left", fontsize=9)


def render_frames(frames: np.ndarray, colors: np.ndarray, *, dpi: int = 200,
                  perplexities=None, show_label: bool = False, colorbar=None,
                  show_axes: bool = False, show_grid: bool = False, highlight=None,
                  title=None, caption=None, point_size: float = 18.0, size_in: float = 5.0,
                  font_family=None) -> list:
    """Render each frame to an RGBA uint8 array. FIXED axes across all frames, sized to the whole
    sweep so every frame fits (matches the live view, which is pinned to the same extent while
    animating); `colors` is a fixed (N,4) RGBA. `show_label` burns 'Perplexity = P' top-left; `colorbar` (a dict from the
    panel) draws the matching color scale / threshold legend in a reserved right column so nothing
    clips; `show_axes` shows t-SNE axis labels + ticks; `show_grid` shows grid lines.

    `title` (top, centered) and `caption` (bottom, small, wrapped) are burned in when given — the
    plot axes are inset to reserve room so nothing overlaps. When None, the layout is unchanged.

    `highlight` is an optional boolean (N,) mask: True cells (real coloring value) are drawn in a
    second pass ABOVE the False (neutral grey) cells, so cells of interest are never hidden under
    the not-of-interest background. When None, all points draw in a single pass (original order)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    frames = np.asarray(frames, float)
    (x0, x1), (y0, y1) = _axis_limits(frames)   # fixed axes = whole-sweep extent, identical every frame
    hi = None
    if highlight is not None:
        hi = np.asarray(highlight, bool)
        if hi.shape[0] != frames.shape[1] or not (hi.any() and (~hi).any()):
            hi = None            # wrong length or all-one-group -> nothing to reorder; single pass
    # a wider canvas when a scale/legend is shown, so the legend column never crowds the scatter
    w_factor = 1.42 if colorbar else 1.0
    warn_text, cap_text = _split_caption(caption)     # a leading "⚠ ..." line is a verdict, not small print
    _fw = size_in * w_factor
    cap_lines = _wrap_lines(cap_text, _fw, 8) if cap_text else []
    warn_lines = _wrap_lines(warn_text, _fw, 9) if warn_text else []
    _lh = 1.38 / (72.0 * size_in)                     # one text line, as a fraction of figure HEIGHT
    cap_h, warn_h = len(cap_lines) * 8 * _lh, len(warn_lines) * 9 * _lh
    top_pad = 0.09 if title else 0.0        # reserve a top strip for the title / bottom for the caption
    # max(0.10, ...) keeps the pre-existing one/two-line caption layout byte-identical and only
    # grows the reserved strip when a verdict line is actually present.
    bot_pad = max(0.10, cap_h + warn_h + 0.03) if (cap_lines or warn_lines) else 0.0
    def _inset(rect):
        x, y, w, h = rect
        return [x, y + bot_pad, w, max(0.05, h - top_pad - bot_pad)]
    imgs = []
    for k in range(frames.shape[0]):
        fig = plt.figure(figsize=(size_in * w_factor, size_in), dpi=int(dpi))
        if colorbar:
            ax = fig.add_axes(_inset([0.13, 0.09, 0.54, 0.86] if show_axes   # extra left pad for t-SNE 2
                                     else [0.02, 0.02, 0.66, 0.96]))
            # The continuous scale is EMBEDDED below as the SAME image the live panel renders (so the
            # GIF and the live view are identical); only the threshold legend keeps a reserved axes.
            cax = (None if colorbar.get("kind") == "continuous"
                   else fig.add_axes(_inset([0.71, 0.06, 0.27, 0.88])))
        else:
            ax = fig.add_axes(_inset([0.14, 0.09, 0.83, 0.88] if show_axes else [0, 0, 1, 1])); cax = None
        ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_axisbelow(True)
        if show_grid:                                 # pass line props ONLY when enabling — else
            ax.grid(True, color="0.85", linewidth=0.6)  # matplotlib spuriously turns the grid ON
        else:
            ax.grid(False)
        if show_axes:
            ax.set_xlabel("t-SNE 1", fontsize=11); ax.set_ylabel("t-SNE 2", fontsize=11)
            ax.tick_params(labelsize=8)
        else:
            ax.tick_params(labelbottom=False, labelleft=False, length=0)  # keep tick grid, hide marks
            for _sp in ax.spines.values():
                _sp.set_visible(bool(show_grid))                          # light frame only if gridded
        if hi is not None:      # grey behind (zorder 2), colored on top (zorder 3)
            ax.scatter(frames[k, ~hi, 0], frames[k, ~hi, 1], s=point_size,
                       c=colors[~hi], edgecolors="none", zorder=2)
            ax.scatter(frames[k, hi, 0], frames[k, hi, 1], s=point_size,
                       c=colors[hi], edgecolors="none", zorder=3)
        else:
            ax.scatter(frames[k, :, 0], frames[k, :, 1], s=point_size, c=colors,
                       edgecolors="none", zorder=2)
        if show_label and perplexities is not None:
            ax.text(0.02, 0.97, f"Perplexity = {float(perplexities[k]):.0f}",
                    transform=ax.transAxes, va="top", ha="left", fontsize=14,
                    color="black", bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))
        if cax is not None:
            _draw_scale(fig, cax, colorbar)          # threshold legend (top/bottom-% swatches)
        elif colorbar and colorbar.get("kind") == "continuous":
            # Embed the SAME colorbar the live panel draws — at the SAME geometry + Qt font — so the
            # GIF's horizontal top label + numeric ticks land exactly where the live view's do. Render at
            # render_colorbar_image's live DEFAULTS (2.35 x 3.5 in), NOT a region-derived size: the old
            # region-derived inches (~2.20 x 3.75) changed the aspect ratio, and because the label/ticks
            # are fixed POINT sizes laid out in figure FRACTIONS, that moved the text relative to the bar.
            # Then place it in a region with that SAME aspect so aspect='auto' fills it with a pure
            # uniform scale (no stretch) — which preserves the label/tick layout.
            _cbw_in, _cbh_in = 2.35, 3.5              # == render_colorbar_image() defaults == the live bar
            cbar = render_colorbar_image(colorbar, dpi=int(dpi), font_family=font_family)
            if cbar is not None:
                _fw_in, _fh_in = size_in * w_factor, size_in
                _rw = 0.315                           # right-column width fraction (clear of the plot)
                _rh = min(1.0 - top_pad - bot_pad,
                          (_rw * _fw_in) * (_cbh_in / _cbw_in) / _fh_in)   # match the bar's aspect
                _ry = 0.5 - _rh / 2.0                 # vertically centered, like the live bar
                region = [1.0 - _rw - 0.005, _ry, _rw, _rh]
                iax = fig.add_axes(region); iax.imshow(cbar, aspect="auto"); iax.axis("off")
        if title:
            fig.text(0.5, 0.985, str(title), ha="center", va="top", fontsize=13)
        _y = 0.012
        if cap_lines:
            fig.text(0.5, _y, "\n".join(cap_lines), ha="center", va="bottom", fontsize=8,
                     color="0.35", linespacing=1.35)
            _y += cap_h + 0.012
        if warn_lines:
            # Same red as the on-plot banner (#b00020), sitting directly above the caption so it
            # reads as part of the figure and cannot be cropped off with the app chrome.
            fig.text(0.5, _y, "\n".join(warn_lines), ha="center", va="bottom", fontsize=9,
                     color="#b00020", weight="bold", linespacing=1.35)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba()).copy()
        imgs.append(buf)
        plt.close(fig)
    return imgs


def write_gif(images: list, path, *, fps: int = 15, loop: int = 0) -> None:
    """Assemble RGBA uint8 frames into a looping GIF (Pillow). `loop=0` = infinite.
    `path` is a `.gif` path or a writable binary file object."""
    from PIL import Image
    pil = [Image.fromarray(np.asarray(im, np.uint8)).convert("P", palette=Image.ADAPTIVE)
           for im in images]
    duration = max(1, int(round(1000.0 / max(1, int(fps)))))
    pil[0].save(path, format="GIF", save_all=True, append_images=pil[1:], duration=duration,
                loop=int(loop), disposal=2, optimize=False)


def render_colorbar_image(colorbar, *, dpi: int = 110, width_in: float = 2.35,
                          height_in: float = 3.5, font_family=None):
    """Render a STANDALONE continuous colorbar to an RGBA uint8 array for the LIVE panel to show
    beside the plot.

    Layout: a vertical gradient bar CENTERED under a CENTERED, horizontal title. The title keeps each
    author line intact (line 1 = variable + unit inline, e.g. 'Raman Band Intensity (a.u.)'; line 2 =
    the spectral window) — it is NOT re-wrapped, so '(a.u.)' stays with its phrase. The very TOP and
    BOTTOM of the bar are labelled (vmin..vmax, evenly spaced) so the reader interpolates rather than
    extrapolates the ends. White figure background so it reads as one panel with the plot. Title +
    ticks are NON-bold at plot-matching sizes; `font_family` (the plot's Qt font family) makes the
    text visually consistent with the pyqtgraph axes. Returns None unless `colorbar` is 'continuous'."""
    if not colorbar or colorbar.get("kind") != "continuous":
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    vmin = float(colorbar.get("vmin", 0.0)); vmax = float(colorbar.get("vmax", 1.0))
    lines = [ln for ln in str(colorbar.get("label", "")).split("\n") if ln.strip()] or [" "]
    span = max(abs(vmax - vmin), 1e-12)                        # adaptive decimals: precise, not noisy
    dec = 3 if span < 0.1 else (2 if span < 10 else (1 if span < 1000 else 0))
    rc = {"font.family": font_family} if font_family else {}
    # The title lines + bar are laid out as ONE group, centered vertically (so it lines up with the
    # plot's centre) with only a small gap between the title and the bar — no big void above the bar.
    line_h, gap, bar_h = 0.052, 0.02, 0.60
    title_h = len(lines) * line_h
    group_h = min(0.96, title_h + gap + bar_h)
    group_top = min(0.99, 0.5 + group_h / 2.0)
    bar_top = group_top - title_h - gap
    bar_bottom = max(0.04, bar_top - bar_h)
    with plt.rc_context(rc):
        fig = plt.figure(figsize=(width_in, height_in), dpi=int(dpi), facecolor="white")
        y = group_top                                          # title lines, just above the bar
        for ln in lines:
            fig.text(0.5, y, ln, ha="center", va="top", fontsize=11, weight="normal")
            y -= line_h
        bar_w = 0.13
        cax = fig.add_axes([0.5 - bar_w / 2.0, bar_bottom, bar_w, max(0.05, bar_top - bar_bottom)])
        sm = ScalarMappable(norm=Normalize(vmin=vmin, vmax=vmax), cmap=colorbar.get("cmap", "magma"))
        cb = fig.colorbar(sm, cax=cax)
        ticks = np.linspace(vmin, vmax, 6)                     # endpoints included -> top+bottom labelled
        cb.set_ticks(ticks)
        cb.set_ticklabels([f"{t:.{dec}f}" for t in ticks])
        cb.ax.tick_params(labelsize=10)
        cb.outline.set_linewidth(0.8)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba()).copy()
        plt.close(fig)
    return buf


def render_gif_bytes(frames, colors, *, dpi=200, fps=15, loop=0, **render_kw) -> bytes:
    """Render frames and assemble a looping GIF entirely in memory (no file). `render_kw` is passed
    through to :func:`render_frames` (perplexities/show_label/colorbar/show_axes/show_grid/highlight).
    Used by 'Save to session' to stage GIF bytes without writing a loose file."""
    import io
    imgs = render_frames(frames, colors, dpi=dpi, **render_kw)
    buf = io.BytesIO()
    write_gif(imgs, buf, fps=fps, loop=loop)
    return buf.getvalue()


def unique_gif_path(directory: str, stem: str) -> str:
    """First free path `<directory>/<stem>.gif`, else `<stem>_2.gif`, `_3.gif`, … so a loose
    export never silently overwrites an existing file."""
    import os
    stem = stem[:-4] if stem.lower().endswith(".gif") else stem
    cand = os.path.join(directory, f"{stem}.gif")
    n = 2
    while os.path.exists(cand):
        cand = os.path.join(directory, f"{stem}_{n}.gif")
        n += 1
    return cand
