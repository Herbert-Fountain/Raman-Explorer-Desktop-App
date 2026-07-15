# Perplexity Animation — design

**Date:** 2026-07-15
**Status:** design — approved in brainstorming; awaiting spec review, then implementation plan
**Author:** Herb + AI session

## One-line goal

Let the user sweep the t-SNE **perplexity** across a defined range and watch the *same* cells
smoothly regroup — colored by fluorescence, cell area, or a Raman band — as a live looping
preview and a high-DPI exportable GIF for presentations.

---

## 1. Motivation

The clustering tab shows a single t-SNE embedding at one hard-coded perplexity
(`int(min(30, max(2, n-1)))`, `embedding_cache.py:97`). Perplexity strongly changes what
structure t-SNE reveals, and seeing that structure *evolve* is far more informative than one
static frame — especially for a talk. This feature makes perplexity a first-class, animatable
control with presentation-quality export.

---

## 2. Scope

- **In:** a perplexity sweep across a user range; smooth aligned+interpolated animation of the
  embedding scatter; three coloring modes (FL / area / Raman band) + an FL top/bottom-percent
  threshold sub-mode; live looping preview; high-DPI ping-pong GIF export; a perplexity-label
  on/off toggle (live + export); persistence of all settings to the session.
- **Out (this feature):** UMAP animation (t-SNE only for now); animating any axis other than
  perplexity; 3-D embeddings; changing the existing static t-SNE tab behavior.
- **Data:** the analysis `art` already loaded in the Explore/Results context — no new acquisition.

---

## 3. Architecture — pure compute ↔ thin Qt (the codebase's own split)

Mirrors the existing `embed_precompute` (pure) ↔ `embedding_runner` (Qt/thread) separation.

**Pure modules (numpy/scipy/matplotlib only, NO Qt; each with a co-located `test_*.py`):**

| Module | Responsibility |
|---|---|
| `src/raman/analysis/perplexity_sweep.py` | Fit t-SNE per perplexity, align consecutive frames, interpolate tween frames, ping-pong. |
| `src/raman/analysis/sweep_coloring.py` | Turn a coloring spec + the per-cell scalars into a fixed `(N,4)` RGBA array. |
| `src/raman/analysis/sweep_gif.py` | Render frames (matplotlib Agg) + assemble a looping GIF (Pillow). |
| `src/raman/core/tsne_animation.py` | The settings model (`default_settings` / `sanitize` / `to_json` / `from_json`) — copies `core/scale_bar.py`. |

**Thin Qt orchestration:**

| Module | Responsibility |
|---|---|
| `src/raman/analysis/perplexity_animation_panel.py` (NEW) | A class-based widget (constructor-injected deps) embedded in the t-SNE tab: the controls, background sweep via `qt_worker.run_task`, the live `QTimer` scatter animation, and the export button. Keeps `clustering_panel.py` (640 L) from bloating. |

**Wiring:** the t-SNE tab in `clustering_panel.py::_embedding_widget` gains a collapsible
"Perplexity Animation" section that instantiates the new panel, passing the same injected deps the
clustering panel already receives (`_cluster_palette`, cache accessors, `band_means` bridge,
`_get_cmap`, the ctx). The scatter it animates is the existing `entry["dots"]`
(`pg.ScatterPlotItem`), updated through the supported `color_overrides` + `setData` path
(`clustering_panel.py:397`).

**ctx addition:** `results_window.py` (~line 172-196) currently exposes `get_data()` +
`wavenumbers` but not the coloring scalars. Add `area=art.get("area")`, `fl=art.get("fl")`,
`fl_cid=art.get("fl_cid")` (and `ids=art["ids"]`) to that SimpleNamespace — `art` is already in
scope at build time (`results_window.py:92`). No new `art[...]` subscripts leak into the panel
(respects the `MAX_SUBSCRIPTS` ratchet): the panel reads only from the ctx.

---

## 4. The perplexity sweep (`perplexity_sweep.py`)

Rows are aligned to `art["ids"]` (row *i* = the same cell in every fit), so frame-to-frame point
correspondence is free.

- **Keyframes.** For each perplexity `p` in the range: a thin fit
  `TSNE(n_components=2, perplexity=p, random_state=ANALYSIS_SEED, init=<init>).fit_transform(spec)`
  where `spec, ids = ctx.get_data()` (float64) and `ANALYSIS_SEED = 42`
  (`core/analysis_seed.py:24`). **This is its own fit — NOT `embedding_cache.embedding_fit`**,
  whose perplexity is hard-coded and whose cache key encodes only *n* (fitting several
  perplexities would collide keys and serve stale embeddings — the recon's documented trap).
- **Continuity (user-selectable):**
  - *Warm-start* (default): `init` = the previous keyframe's aligned coordinates, so each t-SNE
    evolves from the last → smooth motion. (t-SNE accepts an `(N,2)` init array.)
  - *Independent*: `init="pca"` for every perplexity (each fit stands alone).
- **Alignment.** Align each keyframe to the previous with a similarity transform (rotation +
  reflection via `scipy.linalg.orthogonal_procrustes`, plus isotropic scale + translation), using
  the row-identity correspondence. This removes t-SNE's arbitrary orientation/scale so the cloud
  doesn't flip/spin between frames. Applied for both continuity modes (light refinement under
  warm-start, essential under independent).
- **Interpolation.** Between consecutive aligned keyframes, linearly interpolate point positions
  over `tween` sub-frames (a smoothstep ease is applied so keyframes "settle"). Output:
  `frames (n_frames, N, 2)` + `frame_perplexity (n_frames,)` (the interpolated perplexity value
  for each frame, used by the label).
- **Ping-pong.** Append the reverse of the frame sequence (minus the shared endpoints) so the GIF
  loops seamlessly 10→30→10.
- **Caching.** Per-perplexity keyframes cache under a key that embeds the *actual* perplexity +
  the continuity mode + `embedding_cache.data_fingerprint(spec)` (reuse that fingerprint fn), so
  re-generating the same range is instant and different perplexities never collide.

**Cost:** t-SNE per perplexity is the expensive part; it runs once per keyframe on a background
thread. Interpolation + rendering are cheap and re-run freely.

---

## 5. Coloring subsystem (`sweep_coloring.py`)

Every mode reduces to a fixed per-cell `(N,4)` RGBA array (computed once; the animation only moves
the fixed-colored points). Built from the ctx scalars, mapped with the existing `_get_cmap`
normalization idiom (`explore_window.py:697-716`).

| Mode | Per-cell scalar | Color mapping |
|---|---|---|
| **FL intensity** | `art["fl"][channel]` (channel from a picker) | continuous colormap, default `magma` |
| **FL threshold** | percentiles of the FL array | top X% → "FL-positive" color, bottom X% → "FL-negative" color, middle → neutral grey; user selects positive-only / negative-only / both |
| **Cell area** | `art["area"]` (µm² or px² per `art["area_label"]`) | continuous colormap, default `viridis` |
| **Raman band** | `spectra[:, (wn>=lo)&(wn<=hi)].mean(axis=1)` (the `_band_means` computation) | continuous colormap, default `magma` |

- **FL threshold** cutoffs: `hi = np.percentile(fl_finite, 100-X)`, `lo = np.percentile(fl_finite,
  X)`; `positive = fl >= hi`, `negative = fl <= lo`. (No percentile FL selection exists today —
  this is new but small; the count-based `cap_gate_targets` rank is the sibling primitive.)
- **Defaults are overridable.** Each mode ships a default colormap / category colors; the user can
  change the colormap (from `magma/inferno/viridis/plasma/cividis/turbo/gray`,
  `explore_window.py:1852`) and pick custom category colors for the FL-threshold classes. All
  choices persist (§8).
- NaN scalars → neutral grey (a cell with no FL/area).

---

## 6. Controls (the animation panel)

Stacked in a form layout, labels spelled out + capitalized (house style):

- **Perplexity range:** Start, Stop, Increment (integer spinboxes). Derived "Transitions: N" is
  shown live. Guardrails: perplexity clamped to `[2, n-1]`; Stop ≥ Start.
- **Continuity:** radio — Warm-start ↔ Independent — with a **"?" Explain** button opening a short
  dialog (the §11 note).
- **Coloring:** a mode selector (FL intensity / Cell area / Raman band) that swaps in the
  mode-specific controls:
  - FL: channel picker; a "Continuous ↔ Threshold" toggle; when Threshold: X% spinbox +
    Positive / Negative / Both selector + a color swatch per active class.
  - Area: colormap picker only.
  - Raman band: a `LinearRegionItem` over a small mean-spectrum preview **plus** exact `Low` /
    `High` wavenumber input boxes (reusing the Explore band-A widget wiring: region↔spin sync
    with the `self._sync["on"]` guard + a 40 ms debounce timer, `explore_window.py:2158-2164`);
    colormap picker.
  - A colormap picker + (for FL-threshold) category color pickers, all with defaults.
- **Animation:** Speed (frames/sec), Smoothness (tween frames per transition), Perplexity label
  **On/Off** toggle, Export DPI. Ping-pong is always on (seamless loop).
- **Actions:** **Generate animation** (background, progress dialog, cancellable),
  **Play / Pause**, **Export GIF…** (file dialog).

**Perplexity label toggle (explicit).** The label is a separate overlay: in the live preview it is
a `pg.TextItem` shown/hidden **instantly** by the toggle while the loop plays (no re-render); on
export it is **burned into each GIF frame iff the toggle is on** at export time — so the user can
view/export the loop with or without it.

---

## 7. GIF export (`sweep_gif.py`)

- **Render** each frame with matplotlib **Agg** (headless, deterministic — the flat-field-figure
  pattern): a scatter of `frames[k]` with the fixed `(N,4)` colors, **fixed axes** = the global
  min/max across all frames (so the view never jumps/rescales), constant marker size, no
  ticks/spines (clean look), optional perplexity label text (top-left) when the toggle is on, at
  the chosen **DPI** (default high, e.g. 200). Returns RGBA arrays.
- **Assemble** with **Pillow** (`PIL.Image.save(frames[0], save_all=True, append_images=frames[1:],
  duration=round(1000/fps), loop=0, disposal=2)`) → an infinitely-looping GIF. Pillow +
  matplotlib are already dependencies; no `imageio`.
- The **live preview** consumes the same `frames` array but animates the pyqtgraph
  `ScatterPlotItem` directly (`setData`) via a `QTimer` at the chosen fps — fast + interactive,
  independent of the render path.

---

## 8. Persistence (`core/tsne_animation.py` + `tsne_animation.json`)

Copies the `scale_bar.json` chain exactly (a self-contained small-JSON zip member; no manifest
entry needed — the reader discovers it via `z.namelist()`):

1. **Model** `core/tsne_animation.py`: `default_settings()`, `sanitize(d)`, `to_json(d)`,
   `from_json(s)` — mirrors `core/scale_bar.py:23-69`.
2. **Save-side bundle** — `targeting_session.py` `data` dict: `"tsne_animation":
   self._state.get("tsne_animation") or None` (next to `"scale_bar"`, ~line 291).
3. **Write** — `session_io.py:318-329`: add `("tsne_animation.json", "tsne_animation")` to the
   serialization loop.
4. **Read** — `session_io.py` (~line 739): `bundle["tsne_animation"] =
   tsne_animation.from_json(...)` when the member exists.
5. **Restore/apply** — `targeting_session.py` (~line 652, the scale_bar template):
   `self._state["tsne_animation"] = tsne_animation.sanitize(bundle["tsne_animation"])`, then the
   panel reads it on build to repopulate widgets.

**Saved settings:** perplexity range, continuity mode, coloring mode + (band lo/hi) + (FL
threshold X% + which classes) + custom colormap/category colors, speed, smoothness, label toggle,
DPI. **Backward-compatible:** absent block → `default_settings()`, no crash.

---

## 9. Modularity & refactor-lessons (binding constraints on implementation)

This section is a hard requirement, not intent — the implementation MUST follow it.

1. **Pure ↔ Qt split.** `perplexity_sweep`, `sweep_coloring`, `sweep_gif` import **no Qt** and are
   fully unit-tested headless (deterministic under `ANALYSIS_SEED` + `RAMAN_SYNC_COMPUTE=1`). All
   Qt lives in `perplexity_animation_panel.py`.
2. **No god-file growth.** The panel is its **own module**, not added to `clustering_panel.py`.
   The t-SNE tab only *instantiates* it.
3. **Class + constructor injection.** The panel is a class (like `_ClusteringPanel` / `_AskPanel`);
   every dependency (palette, cache accessors, `band_means`, `_get_cmap`, `qt_worker`, the ctx) is
   a constructor arg — mockable seams, no module-level globals. If any closure becomes a method,
   run `test_no_dangling_globals`.
4. **Reuse, never duplicate.** Coloring scalars, colormap, the band widget, and the persistence
   chain all reuse existing code. The perplexity value is computed in **one** place (unlike the
   current 3-way duplication).
5. **Ratchets.** Every function stays well under `MAX_FN_LINES` (827); the panel adds no new
   `art[...]` string subscripts (`MAX_SUBSCRIPTS`) — it reads the ctx.
6. **Co-located tests** for each pure module; the panel gets a headless smoke test via the GUI
   harness where feasible.

---

## 10. Testing

- **`perplexity_sweep`:** keyframe count == #perplexities and each is `(N,2)`; alignment reduces
  mean frame-to-frame point displacement vs unaligned; interpolation endpoints equal the
  keyframes and `n_frames == (K-1)*tween + 1` (pre-ping-pong); ping-pong is a palindrome; identical
  seed ⇒ identical frames.
- **`sweep_coloring`:** each mode returns `(N,4)` in `[0,1]`; FL-threshold selects exactly the top/
  bottom X% (ties handled); band scalar equals `spectra[:,mask].mean(1)`; NaN → grey.
- **`sweep_gif`:** N frames render at the requested pixel size for a given DPI; the written GIF
  reloads (Pillow) with the right frame count and `loop==0`; the label appears iff toggled.
- **`tsne_animation` settings:** `from_json(to_json(x)) == sanitize(x)`; a session without the
  block loads with defaults (backward-compat round-trip test in `test_session_io.py`).
- **Panel:** a headless build/smoke test (MagicMock-`self` or the GUI harness) that Generate wires
  to `qt_worker` and the label toggle flips the overlay.

---

## 11. Scientific note (surfaced in the "?" dialog + methods)

Warm-start seeds each t-SNE from the previous perplexity's layout, so the animation is smooth but
**each frame is influenced by the one before it** — a standard, disclosed technique for perplexity
animations. Independent fits compute each perplexity from a fixed PCA init (no cross-frame
influence) and are "purer" per-perplexity but visibly choppier even after alignment. The dialog
states this plainly so a presentation is honest about which was used.

---

## 12. Deliverables (files)

- New pure: `analysis/perplexity_sweep.py`, `analysis/sweep_coloring.py`, `analysis/sweep_gif.py`,
  `core/tsne_animation.py` (+ their `test_*.py`).
- New Qt: `analysis/perplexity_animation_panel.py` (+ a smoke test).
- Modify: `analysis/clustering_panel.py` (embed the panel in the t-SNE tab),
  `analysis/results_window.py` (expose `area`/`fl`/`fl_cid` on the ctx),
  `session/session_io.py` + `targeting/targeting_session.py` (the `tsne_animation.json` chain).
- `RESEARCH_NOTEBOOK.md` entry on first working build.
- **No push** — local only until Herb has tested (per his instruction).

---

## 13. Resolved decisions (log)

- Coloring modes: FL intensity, Cell area, Raman band; + FL top/bottom-X% threshold (positive /
  negative / both); each with a default color the user can override; all persisted.
- Loop: ping-pong (10→30→10), seamless.
- Continuity: BOTH warm-start and independent, user-selectable, with an "Explain" button.
- Perplexity label: instant on/off in live preview + burned into export per the toggle.
- Controls: speed, smoothness (tween), number of transitions (from range/increment), high-DPI export.
- Structure: pure compute modules + a dedicated panel module (no `clustering_panel.py` bloat);
  its own t-SNE fit with a correct per-perplexity cache key.
- Persistence: `tsne_animation.json` session block (scale_bar pattern).
