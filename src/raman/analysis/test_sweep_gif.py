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
