import numpy as np
from raman.analysis import sweep_gif as sg
from PIL import Image


def test_render_frames_shapes_and_dpi():
    frames = np.random.default_rng(0).normal(0, 1, (6, 20, 2))
    colors = np.tile([1.0, 0.0, 0.0, 1.0], (20, 1))
    imgs = sg.render_frames(frames, colors, dpi=100)
    assert len(imgs) == 6
    assert imgs[0].ndim == 3 and imgs[0].shape[2] in (3, 4)   # RGB(A) image
    big = sg.render_frames(frames[:1], colors, dpi=200)[0]
    assert big.shape[0] > imgs[0].shape[0]                    # higher dpi -> more pixels


def test_render_frames_uses_fixed_whole_sweep_axes():
    # Fixed axes = whole-sweep extent, identical on every frame. So frame 0 rendered ALONE (axes fit
    # its small extent) differs from frame 0 rendered as part of [small, big] (axes grow to include
    # the big frame, shrinking the small cluster). If the axes ever went per-frame this would be equal
    # -> the inequality guards the fixed-global-axes contract, matching the pinned live view.
    small = np.array([[0.0, 0.0], [1.0, 1.0], [0.5, 0.2]])
    big = np.array([[0.0, 0.0], [100.0, 100.0], [50.0, 20.0]])
    colors = np.tile([0.2, 0.4, 0.6, 1.0], (3, 1))
    solo = sg.render_frames(small[None], colors, dpi=60, perplexities=[5])[0]
    pair0 = sg.render_frames(np.stack([small, big]), colors, dpi=60, perplexities=[5, 6])[0]
    assert not np.array_equal(solo, pair0)         # the big frame widened frame 0's (shared) axes


def test_render_label_toggle_changes_pixels():
    frames = np.zeros((2, 5, 2)); colors = np.tile([0.0, 0.0, 1.0, 1.0], (5, 1))
    off = sg.render_frames(frames, colors, dpi=80, perplexities=[10, 20], show_label=False)[0]
    on = sg.render_frames(frames, colors, dpi=80, perplexities=[10, 20], show_label=True)[0]
    assert off.shape == on.shape and not np.array_equal(off, on)   # label drew something


def test_write_gif_roundtrips(tmp_path):
    imgs = [np.zeros((30, 40, 4), np.uint8) for _ in range(5)]
    for i, im in enumerate(imgs):
        im[..., 0] = i * 40; im[..., 3] = 255
    p = tmp_path / "a.gif"
    sg.write_gif(imgs, str(p), fps=10, loop=0)
    with Image.open(p) as g:
        assert g.n_frames == 5
        assert g.info.get("loop", 1) == 0                    # infinite loop


def test_render_continuous_colorbar_widens_canvas(tmp_path):
    # A colorbar/legend gets its own reserved right column, so the canvas is intentionally WIDER
    # than the bare scatter — this is what stops a long "Fluorescence"/"Cell area" label clipping.
    frames = np.zeros((2, 5, 2)); colors = np.tile([0.2, 0.4, 0.8, 1.0], (5, 1))
    cb = {"kind": "continuous", "cmap": "viridis", "vmin": 0.0, "vmax": 1.0, "label": "Cell area (µm²)"}
    with_bar = sg.render_frames(frames, colors, dpi=90, perplexities=[10, 20],
                                show_label=True, colorbar=cb)[0]
    no_bar = sg.render_frames(frames, colors, dpi=90, perplexities=[10, 20], show_label=True)[0]
    assert with_bar.shape[0] == no_bar.shape[0]                # same height
    assert with_bar.shape[1] > no_bar.shape[1]                 # colorbar reserves extra width


def test_render_threshold_legend(tmp_path):
    frames = np.zeros((1, 4, 2)); colors = np.tile([1.0, 0.0, 0.0, 1.0], (4, 1))
    cb = {"kind": "threshold", "pos_color": (1, 0, 0, 1), "neg_color": (0, 0, 1, 1),
          "mode": "both", "pct": 15.0, "label": "Fluorescence"}
    img = sg.render_frames(frames, colors, dpi=80, colorbar=cb)[0]
    assert img.ndim == 3 and img.shape[2] == 4                 # renders without error


def test_show_axes_toggle_changes_pixels():
    # show_axes burns in the "t-SNE 1"/"t-SNE 2" labels + tick numbers; the frame must differ.
    frames = np.zeros((1, 5, 2)); colors = np.tile([0.0, 0.0, 1.0, 1.0], (5, 1))
    off = sg.render_frames(frames, colors, dpi=90, show_axes=False)[0]
    on = sg.render_frames(frames, colors, dpi=90, show_axes=True)[0]
    assert off.shape == on.shape and not np.array_equal(off, on)


def test_show_grid_toggle_changes_pixels():
    # show_grid draws light grid lines (and a light frame); with a plain white background and no
    # points near the edges the grid is the only thing that can change these pixels.
    frames = np.zeros((1, 5, 2)); colors = np.tile([0.0, 0.0, 1.0, 1.0], (5, 1))
    off = sg.render_frames(frames, colors, dpi=90, show_grid=False)[0]
    on = sg.render_frames(frames, colors, dpi=90, show_grid=True)[0]
    assert off.shape == on.shape and not np.array_equal(off, on)


def test_highlight_draws_colored_above_grey():
    # Two points at the SAME spot: red at index 0, grey at index 1. In plain array order the grey
    # (drawn later) paints OVER the red. highlight=[True, False] must force the red (colored) on top.
    frames = np.zeros((1, 2, 2))                        # both points at the origin (frame center)
    colors = np.array([[1.0, 0.0, 0.0, 1.0], [0.5, 0.5, 0.5, 1.0]])
    without = sg.render_frames(frames, colors, dpi=100, point_size=400)[0]
    withhl = sg.render_frames(frames, colors, dpi=100, point_size=400, highlight=[True, False])[0]
    cy, cx = without.shape[0] // 2, without.shape[1] // 2
    r0, g0, b0 = (int(without[cy, cx, j]) for j in range(3))
    assert abs(r0 - g0) < 30 and abs(g0 - b0) < 30 and r0 < 200   # control: greyish (grey on top)
    r1, g1, b1 = (int(withhl[cy, cx, j]) for j in range(3))
    assert r1 > 180 and g1 < 110 and b1 < 110                     # with highlight: red on top
    assert not np.array_equal(without, withhl)


def test_highlight_all_one_group_is_harmless():
    # all-grey or all-colored (or a length mismatch) -> nothing to reorder; must still render fine.
    frames = np.zeros((1, 3, 2)); colors = np.tile([0.5, 0.5, 0.5, 1.0], (3, 1))
    img = sg.render_frames(frames, colors, dpi=70, highlight=[False, False, False])[0]
    assert img.ndim == 3 and img.shape[2] == 4
    bad_len = sg.render_frames(frames, colors, dpi=70, highlight=[True])[0]   # wrong length -> ignored
    assert bad_len.ndim == 3


def test_grid_off_leaves_no_gridlines():
    # Regression: matplotlib's ax.grid(False, color=...) spuriously ENABLES the grid. With a solid
    # colored fill covering the axes, grid-off must leave a perfectly uniform interior (no lines).
    frames = np.zeros((1, 3, 2)); colors = np.tile([1.0, 0.0, 0.0, 1.0], (3, 1))
    img = sg.render_frames(frames, colors, dpi=80, show_grid=False, show_axes=False)[0]
    # the full-bleed axes ([0,0,1,1]) fill the frame white with 3 points at the center; the top-left
    # 20x20 corner must be a single uniform color (background), i.e. no stray grid line crossing it.
    corner = img[:20, :20, :3]
    assert (corner == corner[0, 0]).all(), "grid-off must not draw grid lines"


def test_render_gif_bytes_is_a_gif(tmp_path):
    # Two DISTINCT frames: Pillow collapses byte-identical consecutive frames into one, so a
    # degenerate all-zeros input would yield a 1-frame GIF. A real perplexity sweep always moves
    # the points between frames; mirror that so n_frames stays 2. (Axes are fixed to the whole-sweep
    # extent, so the two positions render in different corners of the same frame.)
    frames = np.zeros((2, 5, 2)); frames[1] = 1.0
    colors = np.tile([1.0, 0.0, 0.0, 1.0], (5, 1))
    data = sg.render_gif_bytes(frames, colors, dpi=70, fps=10, perplexities=[4, 6])
    assert isinstance(data, (bytes, bytearray)) and bytes(data[:6]) in (b"GIF87a", b"GIF89a")
    from PIL import Image
    import io
    with Image.open(io.BytesIO(data)) as g:
        assert g.n_frames == 2 and g.info.get("loop", 1) == 0


def test_unique_gif_path_appends_counter(tmp_path):
    stem = "tsne_area_continuous_viridis_p2-10_10fps"
    p1 = sg.unique_gif_path(str(tmp_path), stem)
    assert p1.endswith(f"{stem}.gif")
    open(p1, "wb").close()                                   # occupy it
    p2 = sg.unique_gif_path(str(tmp_path), stem)
    assert p2.endswith(f"{stem}_2.gif")
    open(p2, "wb").close()
    assert sg.unique_gif_path(str(tmp_path), stem).endswith(f"{stem}_3.gif")


def test_render_colorbar_image_continuous_and_none():
    # standalone colorbar for the live panel: a continuous dict renders an RGBA image; a threshold
    # dict (or empty) returns None (its legend lives in the GIF, not the live side-bar).
    cont = sg.render_colorbar_image({"kind": "continuous", "cmap": "magma", "vmin": 0.0,
                                     "vmax": 6847.0, "label": "Cell Area (µm²)"}, dpi=90)
    assert cont is not None and cont.ndim == 3 and cont.shape[2] == 4 and cont.shape[0] > 50
    assert sg.render_colorbar_image({"kind": "threshold", "label": "x"}) is None
    assert sg.render_colorbar_image(None) is None


def test_render_frames_title_caption_changes_pixels():
    # title (top) + caption (bottom) are burned in and the axes inset to make room; same canvas size,
    # different pixels (and it renders without error).
    frames = np.zeros((1, 5, 2)); colors = np.tile([1.0, 0.0, 0.0, 1.0], (5, 1))
    plain = sg.render_frames(frames, colors, dpi=90)[0]
    titled = sg.render_frames(frames, colors, dpi=90, title="A Title", caption="a caption line")[0]
    assert plain.shape == titled.shape and not np.array_equal(plain, titled)


def test_a_leading_WARNING_line_in_the_caption_is_burned_in_RED():
    """The exported GIF is the artifact most likely to reach a talk, and it carries no Qt banner.

    The substrate verdict travels as the first line of the caption, marked with a leading warning
    sign. It must not render as more grey 8pt small print in a line nobody finishes: the renderer
    paints that first line in the same red the on-plot banner uses, so a viewer with no access to
    the app still sees a warning on every frame.
    """
    frames = np.zeros((1, 5, 2)); colors = np.tile([0.0, 0.0, 1.0, 1.0], (5, 1))
    cap = "n = 300 cells  -  perplexity 5-50"
    plain = sg.render_frames(frames, colors, dpi=90, caption=cap)[0]
    warned = sg.render_frames(frames, colors, dpi=90,
                              caption="⚠ SUBSTRATE CONFOUND - not chemistry\n" + cap)[0]
    assert plain.shape == warned.shape and not np.array_equal(plain, warned)

    def _reds(img):
        r, g, b = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
        return int(((r > 120) & (r - g > 60) & (r - b > 60)).sum())
    assert _reds(plain) == 0, "the ordinary caption is grey"
    assert _reds(warned) > 100, "the warning line is painted in red on the frame itself"


def test_the_warning_line_does_not_overwrite_the_caption():
    """Both lines are present: the warning is added ABOVE the caption, not instead of it."""
    frames = np.zeros((1, 5, 2)); colors = np.tile([0.0, 0.0, 1.0, 1.0], (5, 1))
    cap = "n = 300 cells"
    only_cap = sg.render_frames(frames, colors, dpi=90, caption=cap)[0]
    both = sg.render_frames(frames, colors, dpi=90, caption="⚠ WARN\n" + cap)[0]
    ink = lambda im: int((im[..., :3].min(axis=2) < 200).sum())
    assert ink(both) > ink(only_cap), "the warning adds ink; the caption is still there"
