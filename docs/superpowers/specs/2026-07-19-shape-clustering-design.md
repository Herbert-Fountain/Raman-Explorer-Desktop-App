# Shape clustering — design

> **BUILD STATUS (2026-07-20): paused after phase 2 — see
> [`2026-07-19-shape-clustering-STATUS.md`](2026-07-19-shape-clustering-STATUS.md).** The tab is live
> as a VIEWER; phases 3–5 (persistence, grouping-variable + confound panel, Explore polish) are not
> built, by Herb's decision ("right now it's just nice to eyeball the shapes"). Read the STATUS note
> before resuming.

**Date:** 2026-07-19
**Status:** approved direction (decisions confirmed by Herb 2026-07-19); spec written after a
26-agent verification + adversarial re-check pass over every prerequisite claim
**Builds on:** the segmentation outline store (`segment_mosaic` / `cell_edit`), the Results
selection spine (`ResultsWindow._refresh` / `ctx.scatters`), and the named-group stats machinery
(`group_stats_panel._group_sets`, `ask_panel`)

## 1. Problem

Herb's cells show visibly distinct morphologies — round Huh7, spindly pHDFs, and within each line a
spread that may reflect real state (spreading, stress, senescence, division). Today the only
morphology number that reaches analysis is the scalar `area`.

We want three things. **Discovery:** how many distinct shape classes are present — *including the
honest answer "none, this is a continuum"*. **A first-class grouping variable:** a `{cell_id: label}`
map indistinguishable in kind from the FL-gate groups, so the existing stats machinery can compare
shape class A vs B on fluorescence or Raman spectra. **Inspectability:** a drawn prototype outline
per class with an automatic descriptive name, plus bidirectional selection against the brightfield.

Beyond a plot, a shape class is a candidate covariate and stratifier for the virtual-staining models.
If Raman→stain prediction differs in spindly vs round cells, that is a finding. If shape clusters are
a proxy for cell area, focus, or hand-editing, that is a confound that must be surfaced.

### 1.1 The failure mode every guard in this spec exists to prevent

> The feature reports 3–4 confidently-named shape classes on a well that is actually a morphological
> continuum plus a hand-editing artifact; those labels get promoted to a grouping variable; a Raman
> comparison comes back significant because the classes differ in size and focus; and the notebook
> entry — destined for a methods section — asserts this is not double dipping.

## 2. Verification pass — what is actually true

Every claim below was checked by reading current code, then independently re-checked by a second
agent instructed to refute it. Corrections to the original planning document are marked **[CORRECTED]**.

### 2.1 Outlines are the only defensible source of shape

`segment_mosaic` is block-streaming and **never builds a full label array**; it returns a list of
per-cell dicts. `SegmentationMixin._ensure_blank_labels` lazily reconstructs `state["labels"]` from
outlines via `fl_channels.outlines_to_labels(cells, shape)` → `(H, W) int32`, whose docstring states
*later cells overwrite earlier ones on overlap*. There is **no flag** distinguishing an original mask
from a reconstruction, and the reconstruction is persisted into the session zip and reloaded
indistinguishably.

**[CORRECTED — worse than believed]** There is no code path in `src/` that writes an original
segmenter label array into `state["labels"]` at all, and *nothing ever sets it back to `None`*. So
re-segmenting a well that already has labels leaves a **stale mask keyed to the old numbering** while
every cell is renumbered `i + 1`; `_ensure_blank_labels` will not repair it because its guard is
`labels is None`. Additionally the three reconstruction sites are **not interchangeable** —
`explore_window` rasterizes only non-excluded cells, `_ensure_blank_labels` rasterizes all of them.
This is a pre-existing bug outside this feature's scope; filed as a separate task.

> **Decision (locked).** The stored `cell["outline"]` polygon is the single source of truth for shape.
> Never mix polygon-derived and raster-derived descriptors in one feature vector. Where a raster is
> genuinely required (solidity, morphological perturbation for ICC), rasterize **that one cell's
> polygon alone** into a local bbox mask, never the shared `labels` array.

### 2.2 Outline fidelity — two lossy steps, both real

`segment_mosaic._cell_outline` runs `find_contours(..., 0.5)`, keeps `max(conts, key=len)` (**vertex
count, not area** — holes and secondary components discarded; reproduced empirically on a punched
disk), then `approximate_polygon(tolerance=1.0)` when `len(cont) > 6`. Douglas–Peucker at 1 px
destroys exactly the high-frequency boundary detail perimeter descriptors depend on, and the loss is
size-dependent.

Stored format: list-of-list-of-float, `[x, y]`, **global full-res image px**, explicitly **closed**
(first vertex == last). Written to `mosaic_cells.csv` rounded to **2 dp**; the read path does no
further rounding.

**[CORRECTED]** The 2-dp rounding is **not** a local formatting choice. A second site,
`core/sample_pts_cache.seg_signature`, quantizes outline vertices at exactly 2 dp, and its docstring
records that the precision is *deliberately coupled* to the CSV writer: a coarser digest (1 dp)
double-rounds the 2-dp CSV values and disagrees ~19 %/cell, rejecting nearly every persisted cache.
The 2-dp constant is a load-bearing invariant shared across two modules.

> **Consequence.** §7's staleness hash reuses `seg_signature`'s recipe verbatim rather than inventing
> a second geometry hash.

### 2.3 Provenance is not present on both paths

**[CORRECTED]** The auto path **never sets `provenance` at creation** — `segment_mosaic_iter` builds
`{"x", "y", "area_px"}` (+ optional `"outline"`), then assigns `id`. A freshly segmented, never-saved
session has auto cells with **no `provenance` key at all**. The field only becomes universally present
after a save+load cycle, because the writer materializes the missing case as the literal `"auto"` and
the reader coerces anything outside `{auto, manual}` to `"auto"`. There is no test covering that CSV
round trip.

`cell_edit.make_manual_cell` does write `{id, x, y, area_px, outline, provenance: "manual"}` with
verbatim user-clicked vertices (≥ 3, enforced by the caller). Auto outlines are per-boundary-pixel
contours lightly simplified — typically tens of vertices.

> **Consequence.** Boundary statistics are **not comparable across provenance**. All reads use
> `.get("provenance", "unknown")` and the unknown count is rendered. Building a reliable per-cell
> `segmentation_source` is a Phase 1 work item, not optional — it is the confound most likely to be
> mistaken for biology.

### 2.4 `um_per_px` must never be read

Confirmed: not in `SAVABLE_KEYS`; **routed** to `ImageState.um_per_px`, so it can only be set to
`None`, never popped (`AppState().pop("um_per_px")` raises). `targeting_export.apply_reopen_safe_state`
sets it to `None` on reopening a committed well.

> **Decision (locked).** The pipeline never reads `um_per_px`. All descriptors are dimensionless
> except one log-area column, and `log10(area_px)` is monotone in `log10(area_µm²)` up to an additive
> constant the scaler removes.

### 2.5 Reaching the data from the panel

`ResultsWindow.open()` builds `self._ctx = SimpleNamespace(..., app_state=self._targeting_shared.get("state"))`
— the attribute is exactly `ctx.app_state`.

**[CORRECTED]** It is `None` before the **Targeting Setup window is built**, not before a BF is
loaded — `_targeting_shared["state"]` is assigned inside `TargetingWindow.open()` from a seed dict
that already contains `"bf_img": None`. The in-file comment is inaccurate; `bridges.py`'s docstring
has it right. Practical consequence is unchanged (it can be `None` and must be guarded).

Per-cell records live at `state["mosaic_cells"]` — a **routed** key backed by
`SegmentationState.mosaic_cells: list`, so it is **always present and defaults to a real empty list**
(never `None`, never `KeyError`). Auto cells may have **no `"outline"` key at all** when no contour
was findable.

`cell["outline"]` is not documented in `app_state.py`; a one-line comment is added there.

### 2.6 Statistical seams

- `group_stats.permutation_test` — pre-guard non-finite row drop (lines 171-174) **then** the
  `n_a < 1 or n_b < 1` raise. **[CORRECTED]** the drop is not fully silent: `PermResult.n_a/.n_b` are
  assigned post-drop, so a caller can recover the dropped count as
  `len(mask_input) - (res.n_a + res.n_b)`. No log line, no explicit dropped-count field.
- `round_filter.filter_art` — ndarray branch keyed on `v.shape[:1] == mask.shape`; a separate dict
  branch with a **hardcoded allowlist**. This is the decisive reason the new column is an array.
- `results_snapshot.compute_snapshot` — a `finite` row mask with length-guarded per-cell columns.
- `session_io.labels_sha256`, the `sensor_placement` manifest sub-block, and `qt_worker.run_task`
  (with `group=` supersession, queued `task.report`, `task.cancelled`, and `RAMAN_SYNC_COMPUTE`
  synchronous test mode) all exist as described.

### 2.7 The seed gate will not save us

Confirmed: `test_analysis_seed.py` matches `random_state=<literal>` and module-level `_SEED`/`ANALYSIS_SEED`
assignment only. A plain `seed=42` kwarg slips through, and there is a live violator at
`perplexity_animation_panel.py:114`.

**[CORRECTED]** The `random_state` predicate is *not* inert — three of four `SEED_MODULES` contain
live `random_state=` sites it asserts on. And naively adding `field_reconstruction.py` to
`SEED_MODULES` would break the suite.

> **Consequence.** Import `ANALYSIS_SEED` for **every** stochastic call including plain `seed=`
> kwargs. The gate is not a backstop.

### 2.8 Dependencies

Hard-pinned in both `requirements.txt` and `[project].dependencies`: numpy 2.4.4, scipy 1.17.1,
scikit-image 0.26.0, scikit-learn 1.8.0, umap-learn 0.5.12, matplotlib 3.10.8, pyqtgraph 0.14.0,
hdbscan 0.8.43. **shapely is absent** (not even transitively). **cv2 is importable but undeclared**
(opencv-python-headless, pulled in by cellpose).

Note for implementers: in skimage 0.26, `binary_dilation(image, footprint=None, out=None, *, mode='ignore')`
has **no `iterations=` parameter**. `matplotlib.path.Path` is the established in-repo point-in-polygon
tool.

> **Decision (locked).** scikit-image only. No `cv2`, no `shapely`.

### 2.9 Panel plumbing

`AnalysisPanel.build()` returns the "No Raman spectra loaded yet." placeholder **before**
`tabs = QTabWidget(parent)`, on `_sp0 is None or getattr(ctx, "wavenumbers", None) is None`. Tabs are
added in order: Ask, Clustering, Heatmap, Group Stats, [Band Assignments], [Field Reconstruction].
`_results_tab_state["top"]` is a **raw index** with exactly two uses, both in `analysis_panel.py`, and
no index→label mapping anywhere.

> **Consequence.** Append "Shape Clusters" **last**, never before an existing tab.

**[CORRECTED — §2.2 of the planning doc is obsolete]** `main()` is **793** lines, not 821, and
`MAX_FN_LINES = 827` — real headroom is 34 lines, not 6. More importantly, the `_build_*_widget`
delegator family was **already lifted out of `main()`** (2026-07-19) into the module-level
`_make_analysis_panel_controller`. Only one 3-line delegator with zero free variables
(`_build_help_widget`) remains inside `main()`.

> **Decision.** Do **not** create `panel_builders.py` — moving an already-module-level function to a
> new file would not change `main()`'s length and is pure churn. Instead ratchet `MAX_FN_LINES` down
> from 827 to the true current worst. Adding the new tab costs `main()` **zero** lines because the
> delegator goes in `_make_analysis_panel_controller`.

`_ClusteringPanel._embedding_widget` is confirmed a private bound method reading exactly five
instance attributes; `build_clustering_widget` takes 13 mandatory keyword-only deps and returns
`.root`. The only `reg.append(entry)` in the repo is at `clustering_panel.py:647`. `apply_selection_to_scatter`
contains the `_perp_active` early return and **no** cluster-mode logic — the whole-cluster behaviour
lives in the nested `_on_dot_clicked`, gated on `_select_cluster_btn` being present *and checked*.

### 2.10 The grouping seam has a trap

**[CORRECTED — load-bearing]** Folding shape classes into the existing `_groups` map would **silently
corrupt Results**. `results_window.py:171-173` reads:

```python
_ex_groups = self._explore_source.get_groups()
for _cid, _g in _ex_groups.items():
    (self._grp_a if _g == "A" else self._grp_b).add(int(_cid))
```

Any label that is not exactly the string `"A"` falls into `_grp_b`. Those sets feed `ctx.group_a` /
`ctx.group_b` and the Results BF fills. Two further consumers were also missed by the first pass:
`napari_explorer.py:1257` (results-snapshot export) and `:1333` (`_results_token`, the Results rebuild
cache key).

Also confirmed: `_group_sets(ids)` has a **dead `ids` parameter** — `ids` appears nowhere in its body
— and `_run` performs **no** `art["ids"]` intersection; it uses `in_a`/`in_b` boolean membership masks.

> **Decision (locked).** Shape labels are a **second, parallel labelling** carried on their own
> bridge methods (`get_shape_groups` / `set_shape_groups`). Never write them into `_groups`.

## 3. Descriptors

Lives in `raman/imaging/shape_descriptors.py`. Pure, Qt-free, no new dependency.

### 3.1 Contour acquisition

`contour_from_cell(cell) -> (M,2) float [x,y] | None` — ordered, closed, CCW (forced by signed
shoelace). Returns `None` with a distinct reason when the outline is missing, has < 6 distinct
vertices, or is self-intersecting (segment-pair scan).

A `_signed_area(verts)` helper is extracted inside `cell_edit` and `polygon_area` is refactored to
call it, so there is one implementation. Note `polygon_centroid` already computes the signed area
internally as `a` and uses `abs(a) < 1e-12` as its degeneracy test — that is the precedent to match.

Cells with no `outline` key are dropped with reason `no_outline` and counted. **Never** fall back to
`labels` for those — mixing sources across cells is the contamination §2.1 forbids.

### 3.2 Resample and smooth

1. **Arc-length uniform resample** to `n_resample` points. `approximate_polygon` spaces vertices by
   curvature, not arc length, so resampling is mandatory.
2. **Gaussian smoothing along arc length**, wrapped at the seam (`contour_smooth_sigma`, default
   **2.0** samples) before descriptors — the mitigation for §2.2's DP simplification plus pixel
   staircase.

   **[CORRECTED — measured]** The originally-proposed 1.0 is the *worst* available setting. Mean
   perturbation ICC across the five scalars, and the curvature count specifically:

   | σ | mean ICC | `curvature_extrema` |
   |---|---|---|
   | 0.0 | 0.790 | 0.402 |
   | 1.0 | 0.813 | 0.524 |
   | **2.0** | **0.887** | **0.910** |
   | 3.0 | 0.886 | 0.920 (circularity washing out: 0.883 → 0.870) |

   2.0 is the knee — past it the gain flattens while circularity begins losing real signal. The
   curvature count drives the choice, being a second derivative that amplifies exactly the
   digitization noise the smoothing exists to suppress. Wrapping matters independently: a
   non-periodic filter would flatten the ring exactly at the arbitrary start vertex, inventing a
   low-curvature region whose position carries no shape information.

   **[SUPERSEDED TWICE — the second error is the instructive one]** These figures replace an earlier
   set in which the response was **non-monotonic** (σ=1 at 0.813 against 0.862 for no smoothing),
   explained first as "σ=1 distorts without denoising" and then, after the curvature derivatives were
   made periodic and the numbers moved, as an artifact of the one-sided endpoints. Ablation shows the
   cause is stencil **width**, not periodicity: `np.gradient` applied twice is
   `(p[i+2] − 2p[i] + p[i−2])/4`, wider than the replacement, and a wider stencil low-passes the
   curvature for free. A periodic-but-wide stencil reproduces the old non-monotonicity exactly
   (0.881 at σ=0 vs 0.826 at σ=1) while being perfectly start-invariant. Periodicity buys
   start-invariance (0 of 1290 trials flip, vs 74 for `np.gradient`); the σ=0 ICC fell because the
   tight stencil stops smoothing the unsmoothed contour for free. The shipped σ never changed.
3. **Nyquist coupling:** config validation enforces `n_resample >= 8 * efd_order`.
4. **Perimeter is measured on the smoothed, resampled ring.** `cell_geometry.morphometrics` takes
   perimeter from `regionprops` on a raster — a different definition. They must not be mixed.

**[CORRECTED — measured, not assumed]** `n_resample` default is **256**, not 128. A convergence study
(below) shows the descriptor's residual dependence on the arbitrary contour **start vertex** — which
`find_contours` chooses, and which carries no shape information — falls as `O(N^-2)`:

| `n_resample` | start-vertex residual | reflection residual |
|---|---|---|
| 64 | 1.05e-02 | 4.91e-04 |
| 128 | 4.12e-03 | 5.25e-04 |
| **256** | **7.84e-04** | **3.64e-04** |
| 512 | 2.86e-04 | 7.16e-05 |
| 2048 | 7.58e-07 | 3.73e-06 |

At 128 the start-vertex noise (4e-3) is a substantial fraction of real between-class descriptor
spread; at 256 it is comfortably below it. EFD cost is `O(N · order)` so the extra samples are free.
256 also satisfies the Nyquist constraint at `efd_order_max = 8` (256 ≥ 64).

### 3.3 Invariance

| Property | Decision | Why |
|---|---|---|
| Translation | Invariant | Position is not shape. |
| Rotation | Invariant, via the **complex/analytic phasor** formulation (§3.4) | Not via KG phase alignment — see the pathology below. |
| Start vertex | Invariant | `find_contours`' starting point is arbitrary and carries no shape information. |
| Scale | Invariant; size reintroduced as **one** separable, toggleable `log10_area_px` column | Makes "are these clusters just big cells?" answerable by rerunning with the column off. |
| Reflection | **Invariant** | Sign convention, zero dimensional cost, robust to a mosaic axis flip. No biological chirality is being tested. |
| Units | Pixels throughout; never reads `um_per_px` | §2.4. |

**Phase-alignment pathology — measured.** The Kuhl–Giardina start-phase estimate
`psi = 0.5·atan2(2(a₁b₁+c₁d₁), a₁²+c₁²−b₁²−d₁²)` is undefined as the first ellipse approaches a
circle — i.e. for every Huh7. Measured on 200 noisy near-circles (radius noise σ = 0.02):
**sd(psi) = 0.850 rad**, spanning nearly the full ±π/2 range. That noise randomly rotates all higher
harmonics, inflating round cells' descriptor variance and manufacturing spurious "Round A/B/C"
classes. The shipped formulation on the *same* inputs has **max per-column sd = 0.0063**.

### 3.4 The EFD invariants — corrected formulation

**[CORRECTED — the planning document's formula is not rotation invariant.]** §4.4 of the planning doc
specified phase-difference invariants `cos(φ_n − n·φ_1)` and `sin(φ_n − n·φ_1)`. A prototype proved
these fail: rotation acts on the **left** of the coefficient matrix `M_n = [[a_n, b_n], [c_n, d_n]]`
while a start-vertex shift acts on the **right** by `R(nτ)`. Under a rotation θ every harmonic's phase
shifts by the *same* θ, so `φ_n − n·φ_1 → φ_n + θ − n(φ_1 + θ) = dφ + θ(1−n)` — not invariant for
n ≠ 1. Measured error under a 37° rotation: **5.6e-02**, four orders of magnitude above tolerance.

The fix is the complex ("analytic") formulation, in which both group actions become clean phase
factors. Writing `z(t) = x(t) + i·y(t) = Σ_n [ p_n e^{int} + q_n e^{−int} ]`:

```
p_n = [ (a_n + d_n) + i (c_n − b_n) ] / 2      (counter-rotating phasor)
q_n = [ (a_n − d_n) + i (c_n + b_n) ] / 2      (co-rotating phasor)
```

with group actions

```
rotation θ    :  p_n → e^{iθ} p_n ,   q_n → e^{iθ} q_n
start shift τ :  p_n → e^{inτ} p_n ,  q_n → e^{−inτ} q_n
scale s       :  p_n → s p_n ,        q_n → s q_n
reflection    :  p_n ↔ conj(q_n)
```

Shipped columns, all divided by the harmonic-1 scale `hypot(|p₁|, |q₁|)`:

- **`D1_norm` = ‖p₁|−|q₁‖ / (|p₁|+|q₁|)** — the first ellipse's minor/major axis ratio (1 = circle,
  → 0 = degenerate line). **1 column.** The planning doc's claim that harmonic 1 is constant and
  should be dropped was **wrong on both counts**: under KG normalization A₁=1 and B₁=C₁=0 (verified to
  1e-32), but D₁ is the aspect ratio and is one of the most informative shape numbers available —
  measured 1.0000 / 0.5869 / 0.3252 / 0.1704 for aspect 1:1 / 2:1 / 4:1 / 8:1, strictly monotone.
- For each harmonic `n = 2..order`, **4 columns**: `|p_n|`, `|q_n|`, `Re(I_n)`, `|Im(I_n)|` where
  `w_n = p_n·q_n` (start-vertex invariant, carrying rotation phase `e^{2iθ}`) and
  `I_n = w_n · conj(w₁) / |w₁|` (also rotation invariant, since `e^{2iθ}` cancels). Reflection
  conjugates `I_n`, so `Re` is invariant and `|Im|` restores invariance for the imaginary part. This
  retains the relative-phase information that magnitudes alone discard.

Column count is a single module constant `EFD_N_COLS(order) = 4*(order−1) + 1`, asserted by one test.
At `order = 8`: **29 columns**.

**Validated numerically before writing production code.** With no resampling interpolation in the
way, invariance is exact: translation 4.1e-15, scale 6.3e-16, rotation 6.2e-16, start vertex 2.1e-15,
reflection 9.3e-16 — while three genuinely different shapes give 0.097 / 0.123 / 0.125, and a pair
differing only in the relative phase of harmonic 3 gives 0.047. A control confirmed a pair related by
a π rotation is correctly identified as the *same* shape (2.5e-16).

**Order selection.** Fixed `order = 8` on a DP-simplified, pixel-staircase boundary encodes mostly
digitization noise in the top harmonics. Order is chosen by **cumulative Fourier power** — keep
harmonics until 99 % of harmonic power is captured, cap at `efd_order_max = 8`, floor at 4. The chosen
order is recorded in `params` and rendered in the panel.

### 3.5 Interpretable scalars (the auto-namer reads these)

| Column | Source | Notes |
|---|---|---|
| `elongation` | `cell_sampling._elongation_and_axis` | `sqrt(l1/l2)` of the coordinate covariance. Already the platform's ONE principal-axis definition — import it, never re-derive. Can return `inf`; clip to `[1, 20]`. Biased upward for small/pixelated objects. |
| `solidity` | `regionprops` on a **single-cell rasterization of this cell's polygon** into a local bbox | Never from the shared `labels` array. |
| `circularity` | `4πA/P²` from the **smoothed resampled ring**, clamped ≤ 1 | Own perimeter definition. |
| `curvature_extrema` | Count of significant curvature maxima on the smoothed contour | Replaces `convexity_defect_frac`, which is largely redundant with `solidity`. Protrusion count is what separates a spindly pHDF from a lobed one. **Prominence is relative to MEAN \|curvature\|, not its range** — see below. |
| `radial_sd` | SD ÷ mean of centroid→boundary distance on the resampled ring | Scale-invariant roughness. |
| `log10_area_px` | `log10(max(area_px, 1))` from the polygon's **own shoelace area** | The one size column. Default **OFF**. |

`cell_geometry.morphometrics` is **not** extended — its 4-key contract is asserted by
`test_cell_geometry.py` and hand-mirrored in a `point_provenance` fallback. Note its `area` is a raw
pixel **count**, not the polygon shoelace area, so the two must not be mixed.

**Curvature prominence — a correction the gates forced.** The natural first implementation sets peak
prominence relative to the curvature *range*. That self-defeats on a smooth shape: for a disk the
true curvature is constant, so the range collapses to noise and `0.15 × range` admits every noise
wiggle. Measured, that version reported **16–56 "protrusions" on a perfect disk** at every smoothing
level tried, and scored ICC 0.18 — it was measuring the segmenter. Prominence is now relative to
**mean |curvature|**, which is `1/R` for a circle and does not collapse. With the shipped constants a
disk gives **0** protrusions at r = 10, 20, 40, 60; a 4:1 ellipse gives exactly **2** (its tips); and
6-harmonic synthetic blobs give 5–6.

### 3.6 Quality gates (all Phase 1, none optional)

1. **`descriptor_repeatability()`** — synthetic disks and ellipses over `r = 5…60 px`. Every descriptor
   must be flat in `r` to a stated tolerance; a monotone trend **fails the build**. Catches
   digitization inflating perimeter more for small objects, which would smuggle size back into a
   nominally scale-invariant descriptor.
2. **Perturbation ICC** — ±1 px morphological dilate/erode of each cell's rasterized mask, recompute,
   report per-descriptor ICC. Any descriptor with **ICC < 0.75 is dropped from the feature set**, not
   shipped. Rendered in the panel's Details disclosure.

   The gate runs **at runtime on the actual cells**, not against a hardcoded blocklist — which
   descriptors survive is a property of *this well's* segmentation quality, not a universal
   constant. At the shipped σ all five scalars clear the floor on synthetic data (mean 0.887, lowest
   0.764 for solidity). A descriptor gated out on a particular well is still computed and still shown
   in the cluster-profile table as a descriptive median; it just gets no vote in the clustering.

   **Fixture correctness matters here and is itself tested.** The unperturbed ring must go through
   the *same* rasterize → `find_contours` round trip as the two perturbed variants. Comparing an
   analytic reference against two rasterized variants confounds the perturbation with the
   rasterization, and did: it understated the curvature count's ICC by ~0.3 — enough to have wrongly
   gated out a good descriptor.
3. **`size_leakage_report()`** — regress each descriptor on `log10_area`; any with **R² > 0.25** is
   rendered as "size-linked". This is what makes `include_size=False` an honest claim.

### 3.7 Drop policy

One function so it cannot drift:

```python
def shape_feature_matrix(cells, *, include_size=False, cfg) -> (X, kept_ids, feature_names, dropped)
```

| Machine reason | Human string |
|---|---|
| `no_outline` | "No outline stored for this cell" |
| `outline_untraceable` | "Outline could not be traced (mask may be split or too thin)" |
| `too_small` | "Too small (area N px²; minimum 20)" |
| `touches_border` | "Touches the image edge (truncated cell)" — **on by default** |
| `non_finite` | "A shape measurement was not finite" |

Dropped cells get **no cluster label** — absent from the map, never zero-filled. Counts and reasons
are **rendered**, not logged, alongside a **dropped-vs-kept comparison on area and FL**: dropping is
non-random and informative missingness belongs in the methods.

### 3.8 Scaling and reduction

- **`RobustScaler`** (median/IQR), not `StandardScaler` — `log10_area_px` and `elongation` have heavy
  right tails from debris and doublets that would dominate every Euclidean distance under a mean/SD
  z-score. Nothing in the existing clustering subsystem scales anything, because spectra are
  commensurate; these features are not.
- **Block weighting: scale each block so its total post-scaler variance equals 1.** The planning doc's
  `1/sqrt(p)` is wrong when a block's columns are correlated — block B's roughness measures are
  mutually correlated, so its *effective* dimension is ~2, not 6, and `1/sqrt(6)` over-shrinks it. The
  within-block correlation matrix is rendered in Details.
- **`PCA(n_components=min(10, n−1, n_features), random_state=ANALYSIS_SEED)`**. **Cluster on the full
  retained PC representation**, never on 2 components. The 2-D scatter is display only.

## 4. Clustering and stability

### 4.1 The structure test comes BEFORE k selection

Silhouette-argmax over k = 2..8 **has no k=1 hypothesis**. Feed it one unimodal blob of 800 cells and
it returns k=2 with silhouette ≈ 0.35. Cell morphology in a monoculture is overwhelmingly a
*continuum*. This is the most likely way the feature produces a false finding.

Mandatory, in order:

1. **Structure (gap) test** — compare observed `silhouette(k*)` to a null from `B = 100` reference
   datasets uniform over the PCA hull, matched on the PCA covariance. If the observed value sits
   inside the null band, the panel renders **"No reliable cluster structure — this looks like a
   continuum"** and *Use as group variable* is **disabled with no override**. This is the one gate
   with no escape hatch.
2. **Per-cluster bootstrap stability (Hennig clusterboot)** — 100 resamples, per-cluster **Jaccard
   recovery**. Clusters below 0.75 are marked unstable and individually unpromotable. Mean ARI across
   resamples is the headline stability number.
3. **Continuum diagnostic** — `GaussianMixture` with BIC over the same k range; report the fraction of
   cells whose max posterior < 0.7 ("ambiguous fraction"). A high ambiguous fraction is the honest
   answer to Herb's question, and silhouette hides it.

### 4.2 k selection and sample-size floors

Sweep `k = 2..8` on the retained PCs; `silhouette_score` on the same coordinates; argmax among
**qualified** k. A k is disqualified when its smallest cluster holds
`< max(min_cluster_n, min_cluster_frac · n)`.

With ~29–35 features and k up to 8, `max(3, 0.05n)` fits noise. Locked:

- clustering requires `n_clustered >= 50`; below that, refuse with an explicit message;
- promotion requires `n_clustered >= 150` **and** `min(cluster n) >= 20`;
- below the promotion floors, compute and display but **hard-disable promotion**.

If no k qualifies, return `k=None` with reason `"no k satisfies min_cluster_frac"` and render *"No
number of classes between 2 and 8 produced classes of usable size. These cells may be too similar in
shape to divide."* Compute stays enabled; everything downstream is disabled. Tested at n = 0, 1, 5, 49
and on an all-k-disqualified fixture.

### 4.3 Method and promotion gate

`KMeans(n_clusters=k, random_state=ANALYSIS_SEED, n_init=10)` by default — "how many unique shapes" is
a partition question. HDBSCAN is offered as a second method with noise mapped to `"Unclustered"`,
**retained but excluded from statistics**; if it yields one cluster plus noise, say so and disable
promotion.

`min_silhouette_to_promote = 0.25` is arbitrary and gameable — bisecting a blob scores well. It is
**replaced by**: promotion requires **gap test passes** AND **that cluster's Jaccard ≥ 0.75** AND the
**n floors**. Silhouette is still displayed via `_silhouette_indicator_html` as a quality badge, not
as a gate.

### 4.4 Held-out mode is the default

k-selection on all cells followed by reporting differences among those same cells invites the obvious
criticism, and it is nearly free to avoid once the fitted transform is persisted. **Default
"Rigorous":** fit on a random seeded 50 % split, assign the held-out 50 % by nearest centroid, run
**all** confound / FL / Raman tests on the held-out half only. "All cells (exploratory)" is the
alternative. Both are flagged in `group_provenance` and stated in the panel in plain words.

### 4.5 Display embedding

PCA (PC1/PC2) by default. UMAP/t-SNE optional, on demand through `run_task`. **Do not reuse the single
`EmbeddingPrecompute` instance** — `embedding_runner` has one `self.state` and the embed-refresh
callback is a single slot, so a second registrant clobbers the first. If caching, use
`embedding_cache.cache_key("shape_umap", ...)`, which is method-name namespaced.

## 5. Prototypes and naming

**Primary glyph = the MEDOID cell.** A coefficient-wise median in EFD space is not the shape of any
cell and can reconstruct a self-intersecting curve. The medoid — the real cell nearest the cluster
centroid — cannot lie, and it is what a reviewer will ask to see. Its cell id goes in the caption.
**Secondary, dashed:** the EFD-median reconstruction, with a self-intersection scan; if non-simple,
the dashed ring is omitted and the panel says so. The reconstruction is scaled so its enclosed area
equals the class's median `area_px`.

**Spread:** reconstruct the **10th and 90th percentile shapes in EFD-coefficient space** and draw
those two outlines. A radial envelope is multivalued for non-star-convex shapes — i.e. exactly the
branched pHDFs that matter most.

**Naming** comes only from block-B medians, never from cluster index, never from anything stochastic:
form from `elongation` (<1.3 Round · 1.3–2.0 Oval · 2.0–3.5 Elongated · ≥3.5 Long Skinny); texture
from `solidity` (≥0.95 Smooth · 0.85–0.95 Lobed · <0.85 Ruffled, omitted when Smooth and form already
discriminates); size from `log10_area_px` relative to the *dataset* median (±0.15 dex), computed and
shown even when `include_size=False` because it is descriptive here, not an input.

**Collision suffixes use a deterministic sort key, never the cluster index**: colliding classes sort
by ascending `(elongation, log10_area, solidity)` and take `A`, `B`, `C`… So "Long Skinny A" is always
the *less* elongated of the two, on every rerun and after adding cells — the name is a function of
position in descriptor space, so it tracks meaning even when KMeans permutes integer indices.

**Display format `Class A — Long Skinny`**: the stable identifier leads so dropdowns sort and CSVs
grep cleanly; the descriptor follows so it stays self-explaining. Names are **well-local** and carry
the session suffix until cross-well assignment is exercised. Names are always rendered adjacent to
`n`, the descriptor medians, and the bootstrap Jaccard, and the notebook states explicitly that they
are descriptive shorthand for a data-derived partition, **not cell types**.

## 6. Statistical position

### 6.1 The FL claim is not clean

`fl_channels.cell_mean_intensity(outline, image)` integrates FL **inside the mask**. FL and every
shape descriptor are two functions of the same boundary. The planning document's headline sentence —
"FL is measured independently of the segmentation geometry — clean, non-circular" — is **false**.

Required wording, in the panel and the notebook:

> FL is a different measurement channel but is extracted over the same geometry; shape→FL tests are
> valid under label exchangeability but are confounded by segmentation error.

Plus an **eroded-mask sensitivity arm** (recompute FL on a 3 px-eroded mask; if the effect survives
erosion it is not a boundary-inclusion artifact), both arms rendered. Per-cell FL is a **mean, not an
integral** — and a total-intensity arm is **refused**, because total FL ∝ area and area is optionally
a clustering feature.

### 6.2 The confounds that will actually drive the clusters

Ranked by likelihood of dominating class 1 vs class 2 in a real well:

1. **Segmentation provenance** — hand-drawn cells (few vertices, smooth, convex) vs auto masks
   (ragged) differ enormously in solidity, curvature extrema, radial SD and high harmonics. Expect a
   "cells Herb fixed by hand" class.
2. **Focal band / z** — out-of-focus BF gives a blurrier, smoother, rounder, higher-solidity mask.
   Expect a class that is a z-band.
3. **Cell line** — Huh7 + pHDF in one well ⇒ clustering recovers cell type and nothing else, and every
   downstream "class A differs in Raman" is a cell-type statement in disguise.
4. **Border truncation** — handled by the default exclusion in §3.7.

**Mandatory covariate contingency panel** over `segmentation_source`, `focal_band`, cell line or well,
`acquisition_round`, plus median area and median FL: class × covariate contingency with **Cramér's V**
and a permutation p. Any covariate with **V > 0.3 renders a red banner**: *"Classes are substantially
explained by <covariate> — this is not a morphology finding."*

### 6.3 Valid inference, confounded interpretation

Clustering on brightfield geometry and testing **Raman spectra** is legitimate — different
measurements, so the label-shuffle permutation test has valid type-I error under the sharp null of
exchangeability. But it does **not** license "shape predicts biochemical composition": shared
nuisances (cell thickness/volume driving both projected shape and Raman signal; focus z; well
position; confluency) produce a true-but-uninteresting dependence.

Required: **restricted permutation as the PRIMARY null** (shuffle within area-quantile strata and
within focal band), unrestricted shuffle as a secondary arm, both reported;
`spearman(area, ‖raw spectrum‖)` in the confound panel so the amplitude pathway is quantified; and
when the grouping source is Shape Class and `raw_broad` fires, a distinct prominent line: *"These
classes differ in cell size; the raw-arm difference may be an amplitude effect, not composition."*

**Forbidden — hard block.** Clustering on any Raman-derived feature and then testing the spectra.
Generalized policy: **a grouping variable's input features must be disjoint from the tested
measurement.** To be encoded as a data check rather than a comment:
`shape_clustering.feature_provenance() -> {"source": "brightfield_outline", "features": [...]}`, with
the Group Stats / Ask run path asserting `provenance["source"] != "raman"` before any spectral test.

> **Status: the provenance is RECORDED (Phase 1); the assertion is NOT implemented.** It belongs at
> the spectral run paths, which are wired in Phase 4, and must be mutation-proved *there*. A test
> that only checks `feature_provenance()` returns its own hardcoded string is tautological and
> cannot substitute for it, because it never invokes a run path — an earlier version of this spec
> called exactly such a test "mutation-proved". Flagged as a later phase, matching the convention
> H10 already uses in the hazard table.

### 6.4 Pseudoreplication — the unit of analysis is the CELL

Clusters are per-cell; Raman spectra are per-**point**, multiple points per cell. Point-level rows
with cell-level labels inflate n by the points-per-cell factor and make p-values anticonservative by
roughly that factor. Required: aggregate points to a per-cell spectrum (median across that cell's
points) before testing, **or** permute at the cell level keeping the point-block structure intact.
Asserted in code, and the panel prints which aggregation was used.

### 6.5 Multiplicity and the k>2 BF collapse

Multiplicity is **not** auto-corrected — it is surfaced as a live counter, because a static sentence
is skimmed past. Amber permanently when k > 2.

The Results BF group rendering is hardcoded to two groups with a three-slot LUT (measured / A / B),
and the collapse begins at `open()`'s `_g == "A" else _grp_b`. Any k>2 rendering would put clusters 0
and 2..k−1 all in "group B" — an **actively misleading visual verification** of the clustering. Phase
4 extends the LUT. **Until then, Phases 1–3 must not colour the Results BF by shape class at all** —
a missing feature is honest, a wrong one is not.

Membership drift: the clustered set and the tested set differ (spectra are dropped for non-finiteness
*after* the mask is built). Render both counts.

## 7. Persistence

Canonical carrier is `AppState["shape_clusters"]`, added to `SAVABLE_KEYS` but **not routed** — left
in `_extra` so it can be absent / `None` / deleted. Written as a manifest sub-block mirroring
`sensor_placement`, read back with `.get("shape_clusters")` defaulting to `None`.

The payload carries `version`, `labels`, `names`, `renames` (keyed by **auto**-name), `params`,
`fitted_transform`, `profile`, `stability`, `prototypes`, `silhouette`, `n_clustered`, `dropped`,
`outline_signature`, `labels_sha256`, `session_id`, `computed_at`.

**`fitted_transform` is mandatory** (`scaler_center`, `scaler_scale`, `feature_names`,
`block_variances`, `pca_mean`, `pca_components`, `centroids`). Without it you cannot assign a new cell
to an existing class, cannot compare classes across wells, and "Long Skinny A" in well 1 and well 3
are unrelated objects sharing a name. It is also what makes §4.4's held-out mode nearly free.

**Staleness uses an OUTLINE content hash, not just `labels_sha256`.** Outlines are mutated **in place
under a stable `id`** by the redraw path, so **cell id alone is not a valid cache key** — a cache
keyed on id would serve stale features for a redrawn cell forever. The recipe is
`sample_pts_cache.seg_signature`'s, **verbatim**: centroid at 1 dp, area, exclusion state, and the
full outline polygon at **2 dp**, order-independent. Per §2.2 the 2 dp is load-bearing, not arbitrary.
Invalidated at the same choke point (`_resync_after_cell_edit`); re-segmentation is a full flush.

**Dirty tracking:** `__setitem__` fires only on whole-value writes to `SAVABLE_KEYS`. Always assign
the whole dict; never mutate in place.

**Derived carrier `art["shape_cluster"]`** is an `(N,)` object array emitted **after** the `keep`
mask, exactly parallel to `round_id`. It is an array and not a dict because `filter_art` masks any
`(N,)` ndarray via its `v.shape[:1] == mask.shape` branch, whereas a per-cell dict would silently
**not** be filtered (its dict branch is a hardcoded allowlist). Added to `RamanDataset._KEY_TO_ATTR`
plus a dataclass field, `.get`-read so legacy art yields `None`.

**Art coherence:** `art` is built in Explore; clusters are computed in Results, so the column would
otherwise reflect the last Explore rebuild. On a successful Compute we write `state["shape_clusters"]`
then invoke the Explore autobuild op. If that round-trip proves unacceptable in Phase 4, **defer the
art column** and have `results_snapshot` read the live map instead. Ship exactly one coherent carrier
for the CSV; never both with undefined coherence.

**CSV:** `snap["shape_cluster"] = np.asarray(art.get("shape_cluster"))[finite]` with a length guard
mirroring the `area` column — writing an `(N,)` array alongside `(N_finite,)` ids would be a silent
per-cell misalignment in an exported CSV. Column appended at the **end** of the column order
(`results_snapshot_stable` is golden-pinned).

**No schema bump.** The repo's contract is absence-tolerance, not version branching. Old sessions load
with `shape_clusters = None` and show the empty state.

## 8. Why EFD and not Procrustes

The real competitor is not naive point averaging — it is **generalized Procrustes analysis (GPA) on
sliding arc-length semilandmarks**, the standard in geometric morphometrics (Rohlf & Slice 1990;
Bookstein 1997; Gunz & Mitteroecker 2013). GPA would place *k* semilandmarks around each outline,
superimpose them by least-squares translation/rotation/scaling, slide each landmark along the outline
to minimize bending energy or Procrustes distance, and analyze the resulting shape coordinates in
tangent space. It is a well-founded method with an explicit statistical manifold, and for landmark
data with genuine homology it is clearly correct.

It is the wrong tool **here**, for three reasons specific to this data. First, **there is no
homology**: a Huh7 and a pHDF share no corresponding boundary points, and the sliding step optimizes a
criterion (bending energy) that presumes correspondence is meaningful — on unlabeled cell outlines it
manufactures an arbitrary but confident-looking alignment. Second, the sliding optimization is
**iterative and reference-dependent**, so the descriptor for one cell depends on the rest of the
sample; adding cells changes existing cells' coordinates, which would silently break the persisted
`fitted_transform` and the cross-well assignment it exists to enable. EFD is a **per-cell closed-form
transform** — one cell's descriptor never depends on another's, which is exactly what
`assign_to_existing` requires. Third, GPA's Procrustes superimposition solves the same
rotation/scale/reflection nuisance that §3.4's phasor invariants solve in closed form, but does so by
*estimation*, inheriting the same ill-conditioning on near-circular shapes that killed KG phase
alignment (measured sd = 0.850 rad) — and Huh7 cells are near-circular by construction.

EFD's cost is that its coefficients are less directly interpretable than landmark displacements. We
pay that cost explicitly: the auto-namer and the entire cluster-profile table read the six
interpretable block-B scalars, not the EFD columns, and the prototype glyph is a drawn medoid outline
rather than a coefficient plot. If a future question genuinely needs landmark homology — e.g.
comparing nuclear position within a fixed cell type — GPA on semilandmarks is the right method to add
then, and `feature_provenance()` is the seam it would register through.

## 9. Hazard → guard → test

| # | Hazard | Guard | Test id |
|---|---|---|---|
| H1 | Continuum reported as k classes | Gap/structure test before k selection; hard block on promotion, no override | 13 (+ mutation proof) |
| H2 | Round cells split into spurious "Round A/B/C" by ill-conditioned phase | Phasor magnitude formulation; no phase alignment | 14 |
| H3 | Descriptor not really scale-invariant (digitization inflates perimeter for small cells) | `descriptor_repeatability` r-sweep; monotone trend fails the build | 9 (mutation-proved) |
| H4 | Descriptor dominated by ±1 px mask noise | Perturbation ICC ≥ 0.75 or dropped | 10 |
| H5 | `include_size=False` nominal but size leaks in | `size_leakage_report` R² > 0.25 rendered as size-linked | 24 |
| H6 | Clusters are hand-edited vs auto masks | Per-cell `segmentation_source` + Cramér's V contingency, red banner at V > 0.3 | 15, 32 |
| H7 | Clusters are a focal z-band | Same contingency over `focal_band`; restricted permutation within band | 31 |
| H8 | Overlap-overwrite in `labels` contaminates descriptors | Outline polygon is sole source; per-cell bbox rasterization only | 1, 5 |
| H9 | Stale features served for a redrawn cell (same `id`) | Outline content hash via `seg_signature`'s recipe, not `id` | 27 (mutation-proved) |
| H10 | k>2 rendered as 2 groups on the Results BF | LUT extended in Phase 4; **no BF colouring at all** in Phases 1–3 | — (absence) |
| H11 | Shape labels corrupt Explore/Results gating | Parallel `get/set_shape_groups`; never write `_groups` | 36 |
| H12 | Pseudoreplication: point rows with cell labels | Cell-level aggregation or block permutation, asserted in code | 37 (mutation-proved) |
| H13 | Clustering on Raman then testing Raman | `feature_provenance()` records the source; the run-path assertion lands with the grouping-variable wiring | — (Phase 4; NOT yet enforced) |
| H14 | CSV column misaligned with ids | `[finite]` index + length guard | 39 (mutation-proved) |
| H15 | Excluded cell still reaches analysis | Column emitted after the `keep` mask | 34 (mutation-proved) |
| H16 | Names drift when KMeans permutes indices | Deterministic descriptor-space sort key for suffixes | 17 (mutation-proved) |
| H17 | Border-truncated half-cells form their own class | `touches_border` excluded by default | 19 |
| H18 | FL→shape read as geometry-independent | Corrected wording + eroded-mask arm | 28, 29 |
| H19 | k-family multiplicity ignored | Live counter, permanently amber at k>2 | 30 |
| H20 | Last-open-tab restore silently changes meaning | Append the tab **last** | 49 |

## Testing

**Fixtures first, before any production code:** `_synthetic_shapes` (three known classes at random
rotations), **`_synthetic_continuum`** (single log-normal in elongation and area — no mixture; the
pipeline's most important behaviour is correctly *refusing* to find clusters),
`_synthetic_provenance_confound` (identical shapes differing only in boundary roughness), and
`_synthetic_near_circles`.

- **Descriptors (1–11):** invariance to 1e-9 on a genuinely *asymmetric* polygon (a symmetric one
  passes trivially); reflection invariance; D1 retained *and* informative; column count from one
  constant; CCW orientation; arc-length spacing within 1 %; Nyquist guard; legacy/manual robustness;
  the repeatability sweep (mutation-proved by measuring perimeter on the raw staircase); ICC
  (asserting it *improves* with smoothing on); prototype medoid robustness to an injected garbage
  member.
- **Clustering (12–27):** ARI > 0.9 recovery; the **continuum negative control** (mutation-proved by
  widening into a genuine bimodal mixture); near-circle pathology; provenance confound at V ≈ 1;
  byte-identical reproducibility of labels *and* names; name stability under index permutation
  (mutation-proved by switching to cluster index); planted-unstable Jaccard; degenerate handling;
  sample-size floors at n = 0, 1, 5, 49; scaling and block-weighting load-bearing checks;
  `include_size` column-count delta; size leakage; feature-provenance guard; `assign_to_existing`;
  outline-hash staleness (mutation-proved by keying on `id` alone).
- **Confounds (28–32):** null calibration by **KS test against Uniform(0,1)** over ≥ 500 seeded
  replicates (a "fraction below 0.05 within a binomial band" passes for many non-uniform
  distributions), plus the `1/(n_perm+1)` discreteness floor; power; pairwise max-stat FWER;
  stratified permutation removing a planted area-driven false positive with **distinct sentinel
  values**; Cramér's V calibration.
- **Integration (33–39):** end-to-end from a **real `AppState`** (not a dict stand-in — routed fields
  like `um_per_px` cannot be popped, only set to `None`); `analysis_ingest` exclusion; `filter_art`
  round masking; the `_group_sets` shape branch with **distinct sentinel names**, not `"A"`/`"B"`;
  cell-level unit of analysis; `group_provenance` parameterized over all five `_ask_save` branches;
  CSV alignment.
- **Panel (40–48):** empty-state text rather than a blank widget; every state's message asserted on
  the string; dot click → `ctx.selected` + `ctx.refresh`; entry registered in `ctx.scatters` with
  `_perp_active` absent; glyph-card class selection setting `ctx.selected_colors`; clear/Esc;
  promotion disabled vs enabled-with-dialog; `wheelEvent` ignoring; Title Case.
- **Boot + golden (49–50):** `gui_capture --scenario coverage` after **any** construction/wiring
  change — a green fast suite does not boot the panel. **One** `shape_clusters` scenario, per golden
  discipline.

Every new guard is mutation-proved RED on the bug it guards before being accepted. Probes use
**distinct** sentinel values, and the control is run before any before/after diff is believed.

## File structure

| Path | Contents |
|---|---|
| `src/raman/imaging/shape_descriptors.py` | Pure, Qt-free. Contour extraction, resampling, EFD + phasor invariants, scalars, repeatability/ICC, prototype/medoid. |
| `src/raman/imaging/test_shape_descriptors.py` | Co-located tests. |
| `src/raman/analysis/shape_clustering.py` | Pure. Feature matrix → scaling → PCA → clustering → structure/stability → k selection → naming → profile → `fitted_transform` → `shape_clusters_from_session()` → `assign_to_existing()`. |
| `src/raman/analysis/test_shape_clustering.py` | Co-located tests. |
| `src/raman/analysis/shape_confounds.py` | Pure. `continuous_across_groups` (dataclass result), `covariate_contingency`, `size_leakage_report`. |
| `src/raman/analysis/test_shape_confounds.py` | Co-located tests. |
| `src/raman/analysis/embedding_scatter.py` | Extracted `scatter_widget` (Phase 0b). |
| `src/raman/analysis/shape_clusters_panel.py` | Qt shell. |
| `src/raman/analysis/test_shape_clusters_panel.py` | Stub-injection panel tests. |

Modified: `analysis_panel.py` · `napari_explorer.py` (delegator inside `_make_analysis_panel_controller`,
**not** `main()`) · `analysis_ingest.build_art_from_merged` · `session/raman_dataset.py` ·
`group_stats_panel.py` · `ask_panel.py` · `explore_window.py` · `bridges.py` · `core/app_state.py` ·
`core/sample_pts_cache.py` (reuse) · `imaging/cell_edit.py` (`_signed_area`) ·
`targeting/targeting_session.py` · `session/session_io.py` · `analysis/results_snapshot.py` ·
`analysis/results_window.py` (k>2 LUT, Phase 4) · `configs/config.yaml` · `RESEARCH_NOTEBOOK.md` ·
`docs/CODEBASE_HEALTH.md` · `CLAUDE.md`.

**`AGENTS.md` does not exist in this repo and is not created.**

## Non-goals (YAGNI)

- No new menubar mode — it rides in the Results `QTabWidget`.
- No `panel_builders.py` — the delegator family is already module-level (§2.9).
- No Zernike/Hu moments, skeleton/branch metrics, or Feret diameters. EFD + 5 scalars (+1 optional
  size) is the set.
- No GPA on sliding semilandmarks (§8).
- No `cv2`, no `shapely`. scikit-image only.
- No 3-D / z-aware shape. Masks are 2-D.
- No shape features fed into the ML tab — `feature_provenance()` is the seam that feature will use.
- No omnibus k-group **spectral** test. `storage_qc.jonckheere_terpstra` is ordinal-only; imposing an
  ordering on nominal classes from the same data is itself a selection step. Pairwise + the live
  multiplicity counter is the position.
- No Explore→Results selection push (pre-existing asymmetry; noted).
- No time-lapse / shape-change tracking.
- No automatic subgating inside shape classes (separately planned).
- No zarr migration work.
- No change to `cell_geometry.morphometrics`'s 4-key contract.
- No cross-well pooling of class names until `assign_to_existing` is exercised on real multi-well data.
- No shape class as a pre-acquisition WITec targeting selector — that converts shape from a post-hoc
  analysis variable into a *design* variable and needs its own pre-registration.
- Fixing the stale-`labels`-after-re-segmentation bug (§2.1) — filed separately.
