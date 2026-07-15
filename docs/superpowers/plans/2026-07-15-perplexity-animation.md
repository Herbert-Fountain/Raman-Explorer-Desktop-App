# Perplexity Animation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a t-SNE perplexity-sweep animation to the clustering tab — sweep perplexity across a user range, smoothly animate the same cells regrouping (colored by FL / area / Raman band), preview it looping live, and export a high-DPI GIF; all settings persist to the session.

**Architecture:** Pure numpy/scipy/matplotlib compute modules (`perplexity_sweep`, `sweep_coloring`, `sweep_gif`) with **no Qt**, each unit-tested; a settings model (`core/tsne_animation.py`); and a dedicated Qt panel (`perplexity_animation_panel.py`) that injects its deps, runs the sweep on a background thread, animates the live scatter, and drives export. Spec: `docs/superpowers/specs/2026-07-15-perplexity-animation-design.md`.

**Tech Stack:** scikit-learn `TSNE`, scipy `orthogonal_procrustes`, matplotlib Agg, Pillow, pyqtgraph, PySide6/qtpy, the repo's `qt_worker`, `embedding_cache.data_fingerprint`, `core/analysis_seed.ANALYSIS_SEED`.

**Run tests with:** `PYTHONPATH=src python -m pytest <path> -q` (from repo root). Conftest sets `RAMAN_SYNC_COMPUTE=1` so background tasks run inline in tests.

**⚠ Branch:** this work stays LOCAL (do not push). Verify you are on `main` before each commit (`git rev-parse --abbrev-ref HEAD`); another session uses a different branch in this working tree.

---

## File structure

| File | Responsibility |
|---|---|
| `src/raman/analysis/perplexity_sweep.py` (new) | Fit t-SNE per perplexity (warm-start/independent), Procrustes-align, interpolate + ping-pong. Pure. |
| `src/raman/analysis/test_perplexity_sweep.py` (new) | Unit tests for the above. |
| `src/raman/analysis/sweep_coloring.py` (new) | Per-cell scalar (band) + scalar→RGBA (continuous / FL-threshold). Pure. |
| `src/raman/analysis/test_sweep_coloring.py` (new) | Unit tests. |
| `src/raman/analysis/sweep_gif.py` (new) | Render frames (matplotlib Agg) + write looping GIF (Pillow). Pure. |
| `src/raman/analysis/test_sweep_gif.py` (new) | Unit tests. |
| `src/raman/core/tsne_animation.py` (new) | Settings model (default/sanitize/to_json/from_json). Pure. Copies `core/scale_bar.py`. |
| `src/raman/core/test_tsne_animation.py` (new) | Unit tests. |
| `src/raman/analysis/perplexity_animation_panel.py` (new) | Qt panel: controls, background sweep, live animation, export. |
| `src/raman/analysis/test_perplexity_animation_panel.py` (new) | Headless smoke tests. |
| `src/raman/analysis/results_window.py` (modify) | Expose `area`/`fl`/`fl_cid`/`ids` on the ctx SimpleNamespace. |
| `src/raman/analysis/clustering_panel.py` (modify) | Embed the animation panel in the t-SNE tab. |
| `src/raman/session/session_io.py` (modify) | Read/serialize the `tsne_animation.json` block. |
| `src/raman/targeting/targeting_session.py` (modify) | Bundle + restore `tsne_animation`. |
| `src/raman/session/test_session_io.py` (modify) | Round-trip + backward-compat test for the new block. |

---

## PHASE 1 — Pure sweep geometry

### Task 1: t-SNE keyframe fit + similarity alignment

**Files:** Create `src/raman/analysis/perplexity_sweep.py`, `src/raman/analysis/test_perplexity_sweep.py`.

- [ ] **Step 1: Write the failing tests**

`src/raman/analysis/test_perplexity_sweep.py`:
```python
import numpy as np
import pytest
from raman.analysis import perplexity_sweep as ps


def _blobs(n=60, seed=0):
    rng = np.random.default_rng(seed)
    a = rng.normal(0, 1, (n // 2, 8)); b = rng.normal(6, 1, (n - n // 2, 8))
    return np.vstack([a, b]).astype(np.float64)


def test_align_similarity_recovers_rotation_reflection_scale():
    rng = np.random.default_rng(1)
    prev = rng.normal(0, 1, (40, 2))
    theta = 0.7; R = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    cur = (prev @ R.T) * 2.5 + np.array([3.0, -1.0])      # rotate + scale + translate
    aligned = ps.align_similarity(prev, cur)
    assert np.allclose(aligned, prev, atol=1e-6)          # transform inverted -> overlays prev


def test_sweep_keyframes_shape_and_determinism():
    spec = _blobs()
    perps = [5, 10, 20]
    k1 = ps.sweep_keyframes(spec, perps, warm_start=True, seed=42)
    k2 = ps.sweep_keyframes(spec, perps, warm_start=True, seed=42)
    assert k1.shape == (3, spec.shape[0], 2)
    assert np.allclose(k1, k2)                            # seeded -> reproducible


def test_sweep_keyframes_are_aligned_to_previous():
    spec = _blobs()
    kf = ps.sweep_keyframes(spec, [5, 10, 20], warm_start=False, seed=42)
    # each consecutive pair is already aligned, so re-aligning frame k+1 to frame k barely moves it
    for i in range(len(kf) - 1):
        realigned = ps.align_similarity(kf[i], kf[i + 1])
        assert np.mean(np.abs(realigned - kf[i + 1])) < 1e-6
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_sweep.py -q`
Expected: FAIL — `module 'raman.analysis.perplexity_sweep' has no attribute ...`.

- [ ] **Step 3: Implement**

`src/raman/analysis/perplexity_sweep.py`:
```python
"""perplexity_sweep.py — pure t-SNE perplexity-sweep geometry (no Qt).

Fits t-SNE at each perplexity in a range, aligns consecutive layouts with a similarity
transform (t-SNE's orientation/scale is arbitrary), and interpolates tween frames so the
same cells (row i is the same cell in every fit) animate smoothly between perplexities.
"""
from __future__ import annotations

import numpy as np
from scipy.linalg import orthogonal_procrustes

from raman.core.analysis_seed import ANALYSIS_SEED


def align_similarity(prev: np.ndarray, cur: np.ndarray) -> np.ndarray:
    """Return `cur` mapped onto `prev` by the best rotation+reflection+isotropic-scale+translation
    (row i of cur corresponds to row i of prev). Removes t-SNE's arbitrary pose so frames don't
    flip/spin/rescale between perplexities."""
    prev = np.asarray(prev, float); cur = np.asarray(cur, float)
    pc = prev - prev.mean(0); cc = cur - cur.mean(0)
    R, scale = orthogonal_procrustes(cc, pc)              # cc @ R ~ pc (orthogonal)
    denom = float((cc ** 2).sum())
    s = (scale / denom) if denom > 0 else 1.0             # isotropic scale from Procrustes
    return (cc @ R) * s + prev.mean(0)


def _fit_one(spec: np.ndarray, perplexity: float, *, init, seed: int) -> np.ndarray:
    from sklearn.manifold import TSNE
    p = float(min(max(2.0, perplexity), spec.shape[0] - 1))
    return TSNE(n_components=2, perplexity=p, random_state=seed,
                init=init).fit_transform(spec).astype(np.float64)


def sweep_keyframes(spec: np.ndarray, perplexities, *, warm_start: bool = True,
                    seed: int = ANALYSIS_SEED) -> np.ndarray:
    """One aligned (N,2) t-SNE layout per perplexity → array (K, N, 2). `warm_start` seeds each
    fit from the previous (aligned) layout for smooth motion; else each uses a PCA init."""
    spec = np.asarray(spec, np.float64)
    out = []
    prev = None
    for p in perplexities:
        init = prev if (warm_start and prev is not None) else "pca"
        emb = _fit_one(spec, p, init=init, seed=seed)
        if prev is not None:
            emb = align_similarity(prev, emb)
        out.append(emb)
        prev = emb
    return np.stack(out, axis=0)
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_sweep.py -q`
Expected: 3 passed.

- [ ] **Step 5: Commit** (verify branch first)

```bash
git rev-parse --abbrev-ref HEAD   # must print: main
git add src/raman/analysis/perplexity_sweep.py src/raman/analysis/test_perplexity_sweep.py
git commit -m "feat(analysis): perplexity_sweep keyframe fit + similarity alignment"
```

---

### Task 2: interpolation + ping-pong

**Files:** Modify `src/raman/analysis/perplexity_sweep.py`; Test `src/raman/analysis/test_perplexity_sweep.py`.

- [ ] **Step 1: Write the failing tests** (append to the test file)

```python
def test_interpolate_endpoints_and_count():
    kf = np.stack([np.zeros((5, 2)), np.ones((5, 2)), 2 * np.ones((5, 2))])  # 3 keyframes
    frames, fp = ps.interpolate_frames(kf, [10, 20, 30], tween=4, ping_pong=False)
    # (K-1) transitions * tween steps + 1 final = 2*4+1 = 9 frames
    assert frames.shape == (9, 5, 2)
    assert np.allclose(frames[0], kf[0]) and np.allclose(frames[-1], kf[-1])
    assert fp.shape == (9,) and fp[0] == 10 and fp[-1] == 30
    mid = frames[4]                                      # end of first transition == keyframe 1
    assert np.allclose(mid, kf[1])


def test_interpolate_ping_pong_is_palindrome():
    kf = np.stack([np.zeros((3, 2)), np.ones((3, 2))])
    frames, fp = ps.interpolate_frames(kf, [10, 20], tween=3, ping_pong=True)
    assert np.allclose(frames, frames[::-1])            # seamless loop
    assert np.allclose(fp, fp[::-1])
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_sweep.py -k interpolate -q`
Expected: FAIL — no attribute `interpolate_frames`.

- [ ] **Step 3: Implement** (append to `perplexity_sweep.py`)

```python
def _smoothstep(t: np.ndarray) -> np.ndarray:
    return t * t * (3.0 - 2.0 * t)                       # ease in/out so keyframes settle


def interpolate_frames(keyframes: np.ndarray, perplexities, *, tween: int = 15,
                       ping_pong: bool = True):
    """Linear+eased interpolation between consecutive keyframes. Returns
    (frames (F,N,2), frame_perplexity (F,)). `tween` sub-steps per transition; `ping_pong`
    appends the reverse (minus shared endpoints) for a seamless loop."""
    keyframes = np.asarray(keyframes, np.float64)
    perps = np.asarray(perplexities, np.float64)
    K = keyframes.shape[0]
    if K == 1:
        return keyframes.copy(), perps.copy()
    tween = max(1, int(tween))
    frames, fp = [], []
    for i in range(K - 1):
        a, b = keyframes[i], keyframes[i + 1]
        pa, pb = perps[i], perps[i + 1]
        for s in range(tween):                          # [0, tween) -> exclude the shared endpoint
            t = _smoothstep(np.array(s / tween))
            frames.append(a + (b - a) * t)
            fp.append(pa + (pb - pa) * (s / tween))
    frames.append(keyframes[-1]); fp.append(perps[-1])  # final endpoint once
    frames = np.stack(frames, 0); fp = np.asarray(fp, np.float64)
    if ping_pong and len(frames) > 1:
        frames = np.concatenate([frames, frames[-2::-1]], axis=0)
        fp = np.concatenate([fp, fp[-2::-1]], axis=0)
    return frames, fp
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_sweep.py -q`
Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/perplexity_sweep.py src/raman/analysis/test_perplexity_sweep.py
git commit -m "feat(analysis): perplexity_sweep tween interpolation + ping-pong loop"
```

---

## PHASE 2 — Pure coloring

### Task 3: band scalar + continuous + FL-threshold colors

**Files:** Create `src/raman/analysis/sweep_coloring.py`, `src/raman/analysis/test_sweep_coloring.py`.

- [ ] **Step 1: Write the failing tests**

`src/raman/analysis/test_sweep_coloring.py`:
```python
import numpy as np
from raman.analysis import sweep_coloring as sc


def test_band_scalar_is_masked_mean():
    wn = np.array([100., 200., 300., 400.])
    spectra = np.array([[1., 2., 3., 4.], [10., 20., 30., 40.]])
    got = sc.band_scalar(spectra, wn, 150., 350.)          # cols at 200 & 300
    assert np.allclose(got, [(2 + 3) / 2, (20 + 30) / 2])


def test_band_scalar_empty_window_is_zero():
    wn = np.array([100., 200.])
    got = sc.band_scalar(np.ones((3, 2)), wn, 900., 1000.)  # no cols in window
    assert got.shape == (3,) and np.allclose(got, 0.0)


def test_continuous_colors_shape_and_nan_grey():
    vals = np.array([0.0, 1.0, 2.0, np.nan])
    cols = sc.continuous_colors(vals, cmap="viridis")
    assert cols.shape == (4, 4) and cols.min() >= 0.0 and cols.max() <= 1.0
    assert np.allclose(cols[3], sc.NEUTRAL_GREY)           # NaN -> grey
    assert not np.allclose(cols[0], cols[2])               # low != high


def test_threshold_colors_top_and_bottom():
    vals = np.arange(10, dtype=float)                      # 0..9
    pos = np.array([1., 0., 0., 1.]); neg = np.array([0., 0., 1., 1.])
    cols = sc.threshold_colors(vals, pct=20.0, mode="both", pos_color=pos, neg_color=neg)
    assert np.allclose(cols[9], pos) and np.allclose(cols[8], pos)   # top 20% (2 cells)
    assert np.allclose(cols[0], neg) and np.allclose(cols[1], neg)   # bottom 20%
    assert np.allclose(cols[5], sc.NEUTRAL_GREY)                     # middle
    only_pos = sc.threshold_colors(vals, pct=20.0, mode="positive", pos_color=pos, neg_color=neg)
    assert np.allclose(only_pos[0], sc.NEUTRAL_GREY)                 # bottom not colored
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_sweep_coloring.py -q`
Expected: FAIL — no module/attributes.

- [ ] **Step 3: Implement**

`src/raman/analysis/sweep_coloring.py`:
```python
"""sweep_coloring.py — pure per-cell coloring for the perplexity animation (no Qt).

Turns a per-cell scalar (FL intensity / cell area / Raman-band mean) into a fixed (N,4) RGBA
array, either continuous (matplotlib colormap) or by an FL top/bottom-percentile threshold.
Row i is the same cell in every animation frame, so colors are computed once and held fixed.
"""
from __future__ import annotations

import numpy as np

NEUTRAL_GREY = np.array([0.5, 0.5, 0.5, 1.0])


def band_scalar(spectra: np.ndarray, wn: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Per-cell mean intensity over the wavenumber window [lo, hi] (0 where empty)."""
    wn = np.asarray(wn, float); sp = np.asarray(spectra, float)
    mask = (wn >= float(lo)) & (wn <= float(hi))
    if not mask.any():
        return np.zeros(sp.shape[0], float)
    return sp[:, mask].mean(axis=1, dtype=np.float64)


def continuous_colors(values: np.ndarray, *, cmap: str = "magma",
                      lo_pct: float = 2.0, hi_pct: float = 98.0) -> np.ndarray:
    """(N,4) RGBA from a continuous scalar via a matplotlib colormap, normalized to the
    [lo_pct, hi_pct] percentiles of the finite values. NaN → NEUTRAL_GREY."""
    import matplotlib.cm as _cm
    v = np.asarray(values, float)
    finite = np.isfinite(v)
    out = np.tile(NEUTRAL_GREY, (v.shape[0], 1))
    if finite.sum() == 0:
        return out
    vmin = float(np.percentile(v[finite], lo_pct))
    vmax = float(np.percentile(v[finite], hi_pct))
    span = (vmax - vmin) or 1.0
    t = np.clip((v[finite] - vmin) / span, 0.0, 1.0)
    out[finite] = _cm.get_cmap(cmap)(t)
    return out


def threshold_colors(values: np.ndarray, *, pct: float, mode: str,
                     pos_color, neg_color, neutral=NEUTRAL_GREY) -> np.ndarray:
    """(N,4) RGBA labeling the top `pct`% (pos_color) and/or bottom `pct`% (neg_color) of the
    finite values; everything else `neutral`. `mode` in {'positive','negative','both'}."""
    v = np.asarray(values, float)
    finite = np.isfinite(v)
    out = np.tile(np.asarray(neutral, float), (v.shape[0], 1))
    if finite.sum() == 0:
        return out
    hi = np.percentile(v[finite], 100.0 - float(pct))
    lo = np.percentile(v[finite], float(pct))
    if mode in ("positive", "both"):
        out[finite & (v >= hi)] = np.asarray(pos_color, float)
    if mode in ("negative", "both"):
        out[finite & (v <= lo)] = np.asarray(neg_color, float)
    return out
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_sweep_coloring.py -q`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/sweep_coloring.py src/raman/analysis/test_sweep_coloring.py
git commit -m "feat(analysis): sweep_coloring — band scalar + continuous/threshold per-cell RGBA"
```

---

## PHASE 3 — Pure GIF export

### Task 4: render frames + write GIF

**Files:** Create `src/raman/analysis/sweep_gif.py`, `src/raman/analysis/test_sweep_gif.py`.

- [ ] **Step 1: Write the failing tests**

`src/raman/analysis/test_sweep_gif.py`:
```python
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
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_sweep_gif.py -q`
Expected: FAIL — no module/attributes.

- [ ] **Step 3: Implement**

`src/raman/analysis/sweep_gif.py`:
```python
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
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_sweep_gif.py -q`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/sweep_gif.py src/raman/analysis/test_sweep_gif.py
git commit -m "feat(analysis): sweep_gif — Agg frame render + Pillow looping GIF"
```

---

## PHASE 4 — Settings model + session persistence

### Task 5: settings model

**Files:** Create `src/raman/core/tsne_animation.py`, `src/raman/core/test_tsne_animation.py`. Reference `src/raman/core/scale_bar.py` for the exact shape.

- [ ] **Step 1: Write the failing tests**

`src/raman/core/test_tsne_animation.py`:
```python
from raman.core import tsne_animation as ta


def test_defaults_have_all_keys():
    d = ta.default_settings()
    for k in ("perp_start", "perp_stop", "perp_step", "continuity", "coloring_mode",
              "band_lo", "band_hi", "fl_threshold_pct", "fl_threshold_mode", "cmap",
              "fps", "tween", "show_label", "dpi"):
        assert k in d


def test_sanitize_clamps_and_coerces():
    d = ta.sanitize({"perp_start": "5", "perp_stop": 40, "continuity": "bogus",
                     "coloring_mode": "band", "fps": 999, "tween": 0, "show_label": 1})
    assert d["perp_start"] == 5 and d["perp_stop"] == 40
    assert d["continuity"] == "warm"                 # invalid -> default
    assert d["coloring_mode"] == "band"
    assert 1 <= d["fps"] <= 60 and d["tween"] >= 1
    assert d["show_label"] is True


def test_json_roundtrip():
    d = ta.default_settings(); d["perp_stop"] = 35; d["coloring_mode"] = "area"
    assert ta.from_json(ta.to_json(d)) == ta.sanitize(d)
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_tsne_animation.py -q`
Expected: FAIL — no module.

- [ ] **Step 3: Implement**

`src/raman/core/tsne_animation.py`:
```python
"""tsne_animation.py — persisted settings for the perplexity animation (session block).

Mirrors core/scale_bar.py: default_settings/sanitize/to_json/from_json. Serialized as a
self-contained tsne_animation.json member of the session zip (see session_io / targeting_session).
"""
from __future__ import annotations

import json

_CONTINUITY = ("warm", "independent")
_MODES = ("fl", "area", "band")
_FL_MODES = ("continuous", "threshold")
_FL_THRESH = ("positive", "negative", "both")
_CMAPS = ("magma", "inferno", "viridis", "plasma", "cividis", "turbo", "gray")


def default_settings() -> dict:
    return {
        "perp_start": 5, "perp_stop": 30, "perp_step": 5,
        "continuity": "warm",
        "coloring_mode": "fl", "fl_sub": "continuous",
        "fl_threshold_pct": 10.0, "fl_threshold_mode": "both",
        "fl_channel": "", "band_lo": 2850.0, "band_hi": 2960.0,
        "cmap": "magma",
        "pos_color": [214, 39, 40, 255], "neg_color": [31, 119, 180, 255],
        "fps": 15, "tween": 15, "show_label": True, "dpi": 200,
    }


def _clampi(v, lo, hi, d):
    try: return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError): return d


def _clampf(v, lo, hi, d):
    try: return max(lo, min(hi, float(v)))
    except (TypeError, ValueError): return d


def sanitize(d: dict) -> dict:
    d = dict(d or {}); o = default_settings()
    o["perp_start"] = _clampi(d.get("perp_start"), 2, 200, o["perp_start"])
    o["perp_stop"] = _clampi(d.get("perp_stop"), 2, 200, o["perp_stop"])
    o["perp_step"] = _clampi(d.get("perp_step"), 1, 100, o["perp_step"])
    o["continuity"] = d.get("continuity") if d.get("continuity") in _CONTINUITY else o["continuity"]
    o["coloring_mode"] = d.get("coloring_mode") if d.get("coloring_mode") in _MODES else o["coloring_mode"]
    o["fl_sub"] = d.get("fl_sub") if d.get("fl_sub") in _FL_MODES else o["fl_sub"]
    o["fl_threshold_pct"] = _clampf(d.get("fl_threshold_pct"), 0.1, 49.9, o["fl_threshold_pct"])
    o["fl_threshold_mode"] = d.get("fl_threshold_mode") if d.get("fl_threshold_mode") in _FL_THRESH else o["fl_threshold_mode"]
    o["fl_channel"] = str(d.get("fl_channel") or "")
    o["band_lo"] = _clampf(d.get("band_lo"), 0.0, 5000.0, o["band_lo"])
    o["band_hi"] = _clampf(d.get("band_hi"), 0.0, 5000.0, o["band_hi"])
    o["cmap"] = d.get("cmap") if d.get("cmap") in _CMAPS else o["cmap"]
    for key in ("pos_color", "neg_color"):
        c = d.get(key)
        if isinstance(c, (list, tuple)) and len(c) == 4:
            o[key] = [int(x) for x in c]
    o["fps"] = _clampi(d.get("fps"), 1, 60, o["fps"])
    o["tween"] = _clampi(d.get("tween"), 1, 120, o["tween"])
    o["show_label"] = bool(d.get("show_label", o["show_label"]))
    o["dpi"] = _clampi(d.get("dpi"), 72, 600, o["dpi"])
    return o


def to_json(d: dict) -> str:
    return json.dumps(sanitize(d), indent=2)


def from_json(s: str) -> dict:
    try: return sanitize(json.loads(s))
    except (ValueError, TypeError): return default_settings()
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/core/test_tsne_animation.py -q`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/core/tsne_animation.py src/raman/core/test_tsne_animation.py
git commit -m "feat(core): tsne_animation settings model (scale_bar pattern)"
```

---

### Task 6: session persistence chain

**Files:** Modify `src/raman/session/session_io.py`, `src/raman/targeting/targeting_session.py`; Test `src/raman/session/test_session_io.py`.

Reference the `scale_bar` chain: write loop `session_io.py:318-329`, read `session_io.py` (~739, the scale_bar block), bundle `targeting_session.py:~291`, restore `targeting_session.py:~652`.

- [ ] **Step 1: Write the failing test** (append to `src/raman/session/test_session_io.py`, reusing the existing `_zip_with_mosaic_cells`/`_read_helpers` helpers — add a minimal zip that carries the JSON member)

```python
def test_read_session_parses_tsne_animation_block(tmp_path):
    import zipfile, json
    zp = tmp_path / "s.zip"
    with zipfile.ZipFile(zp, "w") as z:
        z.writestr("manifest.json", json.dumps({
            "schema_version": 3, "bright_field": {"stored_as": "bf.png", "shape": [2, 3]}}))
        z.writestr("bf.png", b"FAKE-BF-BYTES")
        z.writestr("tsne_animation.json", json.dumps({"perp_stop": 40, "coloring_mode": "band"}))
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["tsne_animation"]["perp_stop"] == 40
    assert bundle["tsne_animation"]["coloring_mode"] == "band"


def test_read_session_without_tsne_animation_is_none(tmp_path):
    zp = tmp_path / "s.zip"
    _zip_with_mosaic_cells(zp, ["id", "x_px", "y_px", "area_px", "outline",
                                "excluded", "excl_reason", "fl", "provenance"],
                           [1, "1.0", "1.0", 1, "", "false", "", "", "auto"])
    bundle = session_io.read_session(str(zp), **_read_helpers(tmp_path))
    assert bundle["tsne_animation"] is None            # absent -> None, no crash
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -k tsne_animation -q`
Expected: FAIL — `bundle["tsne_animation"]` KeyError / not present.

- [ ] **Step 3: Implement — three edits**

(a) `session_io.py` write loop (the tuple list near line 318): add `("tsne_animation.json", "tsne_animation")` so it serializes when `data["tsne_animation"]` is truthy.

(b) `session_io.py` read side — add, next to the `scale_bar` read block (~line 739):
```python
        bundle["tsne_animation"] = None
        if "tsne_animation.json" in names:
            try:
                from raman.core import tsne_animation as _tanim
                bundle["tsne_animation"] = _tanim.from_json(z.read("tsne_animation.json").decode())
            except Exception as _te:
                bundle["skipped"].append("tsne_animation")
                _log.warning("tsne_animation parse skipped: %s", _te)
```

(c) `targeting_session.py` — in the `data` dict (next to `"scale_bar":`, ~line 291):
```python
            "tsne_animation": self._state.get("tsne_animation") or None,
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -k tsne_animation -q`
Expected: 2 passed. Then the full session suite: `PYTHONPATH=src python -m pytest src/raman/session/test_session_io.py -q` (all pass).

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/session/session_io.py src/raman/targeting/targeting_session.py src/raman/session/test_session_io.py
git commit -m "feat(session): persist tsne_animation.json block (write/read/bundle)"
```

> **Note:** the RESTORE-into-widgets step (`targeting_session.py` ~line 652, `self._state["tsne_animation"] = _tanim.sanitize(bundle["tsne_animation"])`) is added in Task 10 when the panel exists to consume it, to keep this task's diff self-contained.

---

## PHASE 5 — Qt panel + wiring

### Task 7: expose coloring scalars on the ctx

**Files:** Modify `src/raman/analysis/results_window.py` (the ctx SimpleNamespace, ~line 172-196).

- [ ] **Step 1** — Add to the `SimpleNamespace(...)` construction the keys the panel needs (the `art` object is already in scope as it feeds `get_data`):
```python
        area=art.get("area"),
        fl=art.get("fl"),
        fl_cid=art.get("fl_cid"),
        ids=art.get("ids"),
```
- [ ] **Step 2** — Run the existing results/clustering suites to confirm no regression:
`PYTHONPATH=src python -m pytest src/raman/analysis/test_results_window.py src/raman/analysis/test_clustering_panel.py -q` (all pass).
- [ ] **Step 3: Commit**
```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/results_window.py
git commit -m "feat(analysis): expose area/fl/fl_cid/ids on the clustering ctx"
```

---

### Task 8: the animation panel — construction + a pure `build_settings`/`compute` seam

**Files:** Create `src/raman/analysis/perplexity_animation_panel.py`, `src/raman/analysis/test_perplexity_animation_panel.py`.

The panel is a class with constructor-injected deps. To keep it TESTABLE without a live Qt event loop, the sweep+coloring+frames are assembled by a **pure module-level function** `compute_animation(spec, wn, scalars, settings)` that the panel calls on the worker thread; the panel class only wires widgets to it.

- [ ] **Step 1: Write the failing test** for the pure orchestration function (no Qt):

`src/raman/analysis/test_perplexity_animation_panel.py`:
```python
import numpy as np
from raman.analysis import perplexity_animation_panel as pap
from raman.core import tsne_animation as ta


def _spec(n=50):
    rng = np.random.default_rng(0)
    return np.vstack([rng.normal(0, 1, (n // 2, 6)), rng.normal(5, 1, (n - n // 2, 6))]).astype(float)


def test_compute_animation_returns_frames_colors_perps():
    spec = _spec(); wn = np.linspace(400, 3100, 6)
    s = ta.default_settings(); s.update(perp_start=5, perp_stop=15, perp_step=5,
                                        coloring_mode="area", tween=3)
    scalars = {"area": np.arange(spec.shape[0], dtype=float), "fl": None,
               "spectra": spec, "wn": wn}
    res = pap.compute_animation(spec, scalars, s, progress=lambda f: None)
    F = res["frames"]
    assert F.ndim == 3 and F.shape[1] == spec.shape[0] and F.shape[2] == 2
    assert res["colors"].shape == (spec.shape[0], 4)
    assert res["perplexities"].shape[0] == F.shape[0]      # one perplexity per frame


def test_compute_animation_progress_is_called():
    spec = _spec(); s = ta.default_settings(); s.update(perp_start=5, perp_stop=15, perp_step=5)
    seen = []
    pap.compute_animation(spec, {"area": np.arange(spec.shape[0], float), "spectra": spec,
                                 "wn": np.linspace(400, 3100, 6)}, s, progress=seen.append)
    assert seen and seen[-1] >= 0.99                        # reaches ~done
```

- [ ] **Step 2: Run to verify failure**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_animation_panel.py -q`
Expected: FAIL — no `compute_animation`.

- [ ] **Step 3: Implement** `compute_animation` + the perplexity-range helper (top of the new file, above the Qt class):

```python
"""perplexity_animation_panel.py — Qt panel for the t-SNE perplexity animation.

The heavy work is a PURE module function `compute_animation` (runs on the worker thread); the
`PerplexityAnimationPanel` class only wires widgets, background execution, live playback, and
export. Deps are constructor-injected (no module globals)."""
from __future__ import annotations

import numpy as np

from raman.analysis import perplexity_sweep as _ps
from raman.analysis import sweep_coloring as _sc


def perplexity_values(start: int, stop: int, step: int) -> list:
    start = int(start); stop = int(stop); step = max(1, int(step))
    if stop < start:
        start, stop = stop, start
    vals = list(range(start, stop + 1, step))
    if vals and vals[-1] != stop:
        vals.append(stop)
    return vals or [start]


def _colors_for(settings, scalars) -> np.ndarray:
    mode = settings["coloring_mode"]
    if mode == "band":
        vals = _sc.band_scalar(scalars["spectra"], scalars["wn"],
                               settings["band_lo"], settings["band_hi"])
        return _sc.continuous_colors(vals, cmap=settings["cmap"])
    if mode == "area":
        return _sc.continuous_colors(np.asarray(scalars["area"], float), cmap=settings["cmap"])
    # fl
    fl = np.asarray(scalars["fl"], float)
    if settings.get("fl_sub") == "threshold":
        return _sc.threshold_colors(fl, pct=settings["fl_threshold_pct"],
                                    mode=settings["fl_threshold_mode"],
                                    pos_color=np.asarray(settings["pos_color"], float) / 255.0,
                                    neg_color=np.asarray(settings["neg_color"], float) / 255.0)
    return _sc.continuous_colors(fl, cmap=settings["cmap"])


def compute_animation(spec, scalars, settings, *, progress=None):
    """Pure: fit the sweep, color, interpolate. `progress(frac)` is called 0..1 during fits.
    Returns {'frames','colors','perplexities'}. Runs on the worker thread."""
    perps = perplexity_values(settings["perp_start"], settings["perp_stop"], settings["perp_step"])
    # fit keyframes with progress ticks
    embs, prev = [], None
    for i, p in enumerate(perps):
        init = prev if (settings["continuity"] == "warm" and prev is not None) else "pca"
        emb = _ps._fit_one(np.asarray(spec, float), p, init=init, seed=42)
        if prev is not None:
            emb = _ps.align_similarity(prev, emb)
        embs.append(emb); prev = emb
        if progress:
            progress((i + 1) / len(perps))
    keyframes = np.stack(embs, 0)
    frames, fp = _ps.interpolate_frames(keyframes, perps, tween=settings["tween"], ping_pong=True)
    colors = _colors_for(settings, scalars)
    return {"frames": frames, "colors": colors, "perplexities": fp}
```

- [ ] **Step 4: Run to verify pass**

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_animation_panel.py -q`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_perplexity_animation_panel.py
git commit -m "feat(analysis): compute_animation pure orchestration (sweep+color+interpolate)"
```

---

### Task 9: the `PerplexityAnimationPanel` Qt class (controls + background + playback + export)

**Files:** Modify `src/raman/analysis/perplexity_animation_panel.py` (add the class), `src/raman/analysis/test_perplexity_animation_panel.py` (smoke test).

Build the class following the existing panel patterns (`_ClusteringPanel`, the nucleus-seg progress dialog `targeting_segmentation.py:505-577`, the band-slider sync `explore_window.py:2158-2164`). Constructor signature (inject everything):

```python
class PerplexityAnimationPanel:
    def __init__(self, *, ctx, dots_item, get_settings, set_settings, cluster_palette,
                 run_task, parent=None):
        # ctx: the clustering ctx (get_data, wavenumbers, area, fl, fl_cid, ids)
        # dots_item: the existing pg.ScatterPlotItem to animate (entry["dots"])
        # get_settings/set_settings: read/write self._state["tsne_animation"] (persistence)
        # run_task: qt_worker.run_task
        # builds self.root (a QWidget) with the controls in a QFormLayout (house style)
```

Key methods to implement (each small, well under MAX_FN_LINES):
- `_build()` — the QFormLayout of controls per spec §6 (perplexity start/stop/step spinboxes; continuity radio + a "?" `QPushButton` opening `_explain_continuity()`; coloring-mode `QComboBox` that shows/hides the FL/area/band sub-widgets; the band `LinearRegionItem` + lo/hi `QDoubleSpinBox` with the `self._sync["on"]` guard + 40 ms debounce timer copied from `explore_window.py:2158-2164`; cmap `QComboBox`; FL threshold %/mode + color swatches; fps/tween/dpi spinboxes; a **"Show perplexity label"** `QCheckBox`; Generate/Play-Pause/Export buttons). Read initial values from `get_settings()`.
- `_current_settings()` — assemble a settings dict from the widgets (and `set_settings(...)` to persist on change).
- `_on_generate()` — gather `spec, ids = ctx.get_data()`, scalars dict, settings; `run_task(lambda t: compute_animation(spec, scalars, settings, progress=t.report), on_done=self._on_ready, on_progress=self._on_prog, busy=..., name="perp-sweep")` with a `QProgressDialog` (nucleus-seg pattern); store the result.
- `_on_ready(res)` — keep `self._frames/_colors/_perps`; set the scatter to frame 0; enable Play/Export; start the `QTimer`.
- `_tick()` — advance `self._idx`, `self.dots_item.setData(<spots for frames[idx] with self._colors>)`; update the live perplexity `pg.TextItem` (shown iff the checkbox is on).
- `_on_toggle_label(on)` — show/hide the live `TextItem` instantly.
- `_on_export()` — `QFileDialog.getSaveFileName(...".gif")`; `run_task(lambda t: sweep_gif.write_gif(sweep_gif.render_frames(self._frames, self._colors, dpi=settings["dpi"], perplexities=self._perps, show_label=<checkbox>), path, fps=settings["fps"]), name="perp-gif-export")`.
- `_explain_continuity()` — a `QMessageBox` with the §11 text.

- [ ] **Step 1: Write the smoke test** (headless — the class must import + build with mocks; deep interaction is covered by `compute_animation` tests):

```python
def test_panel_builds_and_generate_wires_to_run_task(_app):
    # _app: the shared QApplication fixture (see conftest / test_targeting_window `_app`)
    import numpy as np
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from raman.core import tsne_animation as ta
    from raman.analysis.perplexity_animation_panel import PerplexityAnimationPanel

    spec = _spec(40); ids = np.arange(40)
    ctx = SimpleNamespace(get_data=lambda: (spec, ids), wavenumbers=np.linspace(400, 3100, 6),
                          area=np.arange(40, dtype=float), fl={"Live/Dead": np.arange(40, float)},
                          fl_cid={"Live/Dead": "0"}, ids=ids)
    calls = {}
    def fake_run_task(fn, **kw):
        calls["fn"] = fn; calls["kw"] = kw
        return MagicMock()
    settings = {"val": ta.default_settings()}
    panel = PerplexityAnimationPanel(
        ctx=ctx, dots_item=MagicMock(), get_settings=lambda: settings["val"],
        set_settings=lambda d: settings.__setitem__("val", d),
        cluster_palette=[(200, 0, 0, 255)], run_task=fake_run_task)
    assert panel.root is not None                         # built a widget
    panel._on_generate()                                  # should schedule a background task
    assert "fn" in calls                                  # Generate wired to run_task
```

- [ ] **Step 2: Run to verify failure** → implement the class → **Step 3** run to pass.

Run: `PYTHONPATH=src python -m pytest src/raman/analysis/test_perplexity_animation_panel.py -q`
Expected after impl: all pass (the `_app` fixture makes a `QApplication`; widgets build headless via the existing conftest Qt setup).

- [ ] **Step 4: Commit**

```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/perplexity_animation_panel.py src/raman/analysis/test_perplexity_animation_panel.py
git commit -m "feat(analysis): PerplexityAnimationPanel — controls, background sweep, playback, export"
```

---

### Task 10: embed the panel in the t-SNE tab + wire persistence restore

**Files:** Modify `src/raman/analysis/clustering_panel.py` (t-SNE tab), `src/raman/targeting/targeting_session.py` (restore into `_state`).

- [ ] **Step 1** — In `clustering_panel.py::_embedding_widget`, for the t-SNE method only, add a collapsible "Perplexity Animation" `QGroupBox` beneath the scatter that instantiates `PerplexityAnimationPanel(ctx=self.ctx, dots_item=entry["dots"], get_settings=..., set_settings=..., cluster_palette=self._cluster_palette, run_task=qt_worker.run_task)`. `get_settings` reads `self.ctx`'s state hook or a passed accessor for `self._state.get("tsne_animation")` (inject the same way other panel state is reached); `set_settings` writes it back so it persists.
- [ ] **Step 2** — In `targeting_session.py` restore (~line 652, the scale_bar template), add:
```python
        if bundle.get("tsne_animation") is not None:
            from raman.core import tsne_animation as _tanim
            self._state["tsne_animation"] = _tanim.sanitize(bundle["tsne_animation"])
```
- [ ] **Step 3** — Manual/headless smoke: `PYTHONPATH=src python -c "import raman.analysis.clustering_panel"` imports clean; run `PYTHONPATH=src python -m pytest src/raman/analysis/test_clustering_panel.py -q` (no regression).
- [ ] **Step 4** — Full fast suite: `python -m pytest src/ -q` (all green; +new tests).
- [ ] **Step 5: Commit**
```bash
git rev-parse --abbrev-ref HEAD   # main
git add src/raman/analysis/clustering_panel.py src/raman/targeting/targeting_session.py
git commit -m "feat(analysis): embed PerplexityAnimationPanel in the t-SNE tab + restore settings"
```

---

### Task 11: notebook entry + final verification

**Files:** Modify `RESEARCH_NOTEBOOK.md`.

- [ ] **Step 1** — Append a dated entry: motivation, what (the sweep animation + coloring + GIF), methodological note (warm-start vs independent; the label toggle), and verification (unit tests for the pure modules; the panel smoke test; full fast suite green). 
- [ ] **Step 2** — Full fast suite once more: `python -m pytest src/ -q`. Confirm the metrics ratchet: `python -m pytest src/test_codebase_metrics.py -q`.
- [ ] **Step 3: Commit** (LOCAL — do not push)
```bash
git rev-parse --abbrev-ref HEAD   # main
git add RESEARCH_NOTEBOOK.md
git commit -m "docs(notebook): perplexity animation (t-SNE sweep + coloring + GIF export)"
```
- [ ] **Step 4** — Do NOT push. Tell Herb it is ready to test locally.

---

## Self-review notes

- **Spec coverage:** §3 architecture → file structure + Tasks 7-10; §4 sweep → Tasks 1-2; §5 coloring → Task 3 + Task 8 `_colors_for`; §6 controls → Task 9 `_build`; §7 GIF → Task 4; §8 persistence → Tasks 5-6,10; §9 modularity → enforced by the pure/Qt split + dedicated module; §10 testing → each task's tests; §11 note → Task 9 `_explain_continuity` + Task 11 notebook. Covered.
- **Deferred (YAGNI for v1, noted):** on-disk per-perplexity keyframe caching (spec §4 "Caching") — the sweep is an explicit backgrounded "Generate", so recompute is acceptable; add a cache wrapper later if regeneration feels slow. Flag this to Herb rather than silently dropping.
- **Type consistency:** `compute_animation(spec, scalars, settings, *, progress)` and its `{'frames','colors','perplexities'}` return are used identically in Task 8 tests, Task 9 `_on_generate`/`_on_ready`, and Task 9 export. `align_similarity`/`sweep_keyframes`/`interpolate_frames` signatures match across Tasks 1-2 and Task 8. Settings keys match `tsne_animation.default_settings()` everywhere.
- **Branch:** every commit step re-checks `main` first (the recurring cross-session branch switch).
