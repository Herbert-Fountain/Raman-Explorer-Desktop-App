# Cross-session re-acquisition (append + re-registration) — design

**Status:** Design (planning; not built). Direction approved; hardened by a multi-lens
failure-mode review (metrology · statistics · data-integrity · QC-verification · human-factors),
each grounded in the actual code, with adversarial verification. Findings folded into §5–§12.
**Date:** 2026-07-15.
**Companions:** `specs/2026-07-14-experiment-plate-architecture-design.md`,
`specs/2026-07-15-zarr-to-plate-bridge-design.md`, `plans/2026-07-15-zarr-transition-plan.md`,
`plans/2026-07-15-experiment-plate-ml-program-plan.md`.

---

## 0. Two hard halves (read this first)

This feature is **not** one problem. It is two, and they are hard for different reasons:

- **(A) The append + re-registration engine** — reopen a well, re-establish a *correct* per-visit
  coordinate/focus calibration on a re-mounted slide, and append a new round's spectra without
  disturbing the irreplaceable prior data. This is a **metrology + data-integrity** problem; the
  review confirmed it is tractable but has several fail-safe gaps that must be designed in.
- **(B) The storage-time readout** — quantifying how *this sample's* single-cell Raman
  **distribution** changes as **the sample is stored**. Scope (clarified by Herb): this is a
  **within-sample storage-QC**, *not* a cross-sample biology-of-aging claim. The goal is to track
  change **within one given sample over time**, using the **per-visit background/blank** (already
  collected each acquisition) as the instrument/substrate **reference to measure against** — not a
  separate silicon standard, unstained control, or multi-well replication.

**The within-sample framing resolves two of the three confounds the review raised**, and Herb chose
to plan both halves **together**:

- **Instrument drift** (originally stat-2) → controlled by the contemporaneous background/blank
  (§4.4, §10); cell spectra are read against their own visit's background, so shared instrument +
  substrate drift divides out.
- **Pseudoreplication / "n=1 sample"** (originally stat-1) → moot: permuting cells day-0-vs-day-N
  tests exactly the QC question, and is only invalid if one generalizes to *other* samples — which
  this design does not.
- **Re-measuring cells as a drift anchor** → rejected (Herb): re-hitting a cell measures **laser
  dose, not storage**; the background is the anchor precisely because it is cell-free.

**What remains real even within one sample** (kept in §7/§10/§11): the **region↔time spatial
confound**, **cell-selection bias** from auto-exclude, **FL-label bleaching**, and — structurally —
storage-time has **no home in the analysis data model** yet (crit-1). Half B is therefore lighter
than a biological study, but it is still *not* a free by-product of A.

## 1. Problem

A **well** is one glass coverslip **glued to a microscope slide**, imaged once by brightfield
(BF) + fluorescence (FL). Cells are segmented from BF; their labels are frozen after the first
acquisition. A WITec Raman microscope (532 nm only) measures point spectra at targeted cells via a
landmark fit mapping BF-pixels → WITec stage µm.

The scientist needs to **return to the same well on later dates and measure additional,
previously-unmeasured cells** — a few hundred in one region on day 0, a few hundred more in
*different* regions every other day — to study how the fixed sample's spectrum changes with
**storage time**. Between visits the slide is re-mounted, so the coordinate calibration and focal
Z-bands drift and must be re-established. Three things must be tracked: which cells were measured,
when each round happened, and a fresh correct calibration per round — without ever disturbing the
prior data.

## 2. The invariant that makes half (A) tractable

Because the **same BF file is reused every visit** (bit-identical pixel frame) and cell masks are
frozen, everything in **BF-pixel space is invariant across visits**: cell identity, outlines,
nucleus masks, exclusions, mask-edits, and the BF/FL *images*. Only the **pixel→stage transform**
and the **focal Z** drift. So re-acquisition re-fits the transform (and re-anchors focus) against
the same BF; it does not re-register cells. Landmarks are **half-invariant**: pixel clicks carry
over; only `stage` µm and `z` are re-entered each visit.

> **Caveat the review added (stat-5):** FL *images* are invariant, but FL-derived **labels/gates**
> are **not** safely reusable for late rounds — a stored sample's fluorophore (Fixable Blue) can
> photobleach/degrade over weeks, so a day-0 gate applied to a day-14 cell is a *time-correlated*
> misclassification. See §7 and §10.

## 3. Core principle — classify every calibration parameter, inherit, then verify

The pixel→stage fit is a **similarity transform** (4 DOF: scale `s`, rotation `θ`, translation
`(tx, ty)`, plus optional axis flip; `imaging/landmark_fit.py` → `imaging/registration.py`). Each
parameter is classified by what physically changes on a re-visit and inherited accordingly. **Every
inheritance is lock-and-verify: never blind-lock.**

| Parameter | Class | Handling |
|---|---|---|
| Scale `s` (µm/px) | **Invariant** — same BF, optical constant | Inherit from most-precise prior visit; **lock + verify** (`scale(D)=scale(T₂)/scale(T₁) ≈ 1`, `D=T₂∘T₁⁻¹`) |
| Rotation `θ` | **Prior only** — by-hand square coverslip ≈ ±1–2° | Seed + 90°-reseat check; **fit fresh** from ~4–6 wide-spread landmarks bracketing the new region (needs ~0.05°) |
| Translation `(tx, ty)` | **Per-visit** | Always fresh |
| Z tilt + warp | **Invariant** — rigid glued slide | Inherit height-map *shape*; **lock + verify** vs ~3–4 fresh Z-points (see §6 — must be re-mapped, not offset) |
| Z focus offset | **Per-visit** | Always fresh |

**Stage-model adequacy (metrology-4).** A pure similarity may hide real stage **affine/shear**
(axis non-orthogonality, per-axis scale) that 90 spread points average out but a few clustered
points absorb into a *biased rotation*. On the day-0 high-N fit, **also fit a 6-DOF affine** and
report the similarity-vs-affine residual reduction; if affine materially improves the fit, carry
the full 2×2 linear part (shear/anisotropy) as an **invariant** across visits and re-fit only
rotation+translation — not just isotropic scale.

## 4. Data model

### 4.1 `AcquisitionSession` (per round)

```
AcquisitionSession {
  session_id            # stable uuid
  acq_date              # OPERATOR-CONFIRMED measurement date (§4.3) — the storage-time value
  stage_transform       # this round's pixel→stage similarity (never overwritten)
  height_map            # this round's focal Z surface, anchored in BF-pixel frame (§6)
  landmarks             # pixels shared across visits; stage µm + z per-visit
  measured_cell_ids     # cells this round added
  region                # polygon/bbox on the BF (not just a label; §7)
  calib_record          # append-only CalibrationRecord (§5)
  reference_qc          # per-visit instrument-standard measurements (§4.2, §10)
}
```

- The measurement axis (`session_id`, `acq_date`) is **orthogonal to the biological `batch_id`**
  (prep time). *(Note: `batch_id` is designed-but-unbuilt today.)*
- **Append-only**; a new round never overwrites a prior round's transform/spectra/cell IDs.

### 4.2 Storage-time must have a *home in the analysis model* (crit-1 — P0)

Today `obs` is hard-coded to `(ids, xs, ys, area)` (`session/session_zarr.py:37`;
`session/raman_dataset.py:36-46`) and `build_art_from_merged` returns no round/time field. **Add a
first-class per-cell obs column** — `round_id` (+ a `round_id → acq_date` map, and a derived
`storage_days`) — emitted by `build_art_from_merged`, known to `RamanDataset`/`validate`, and
selectable in the Explore / Group Stats / Ask panels. Without this the dependent variable of the
experiment is unreachable by the tools meant to test it. **Do not derive the date from the band
index** (`band_timestamps` is keyed by a renumber-prone band index recomputed on every load —
crit-3); stamp each cell's `round_id` at ingest, independent of the band plan.

### 4.3 Timestamp = operator-confirmed measurement date (P1-5)

The WITec `.txt` export carries no internal acquisition datetime, and every app-side timestamp is
currently `datetime.now()` at *file-load* — often days after acquisition (`targeting_acquisition.py:1260-1263`).
Capture `acq_date` as an **operator-confirmed field in the commit dialog** ("Cells in this round
were measured on: [date]"), stored timezone-aware ISO; never the wall clock at load/draft-creation.

### 4.4 Per-visit background is the reference (Herb; supersedes stat-2's silicon standard)

The **per-visit background/blank** — already collected each acquisition and consumed as the
`background` argument at the ingest choke-point (`analysis/analysis_ingest.py`, subtracted from
every raw per-cell mean and per-point spectrum before preprocessing) — **is** the instrument +
substrate reference "to measure against." No separate silicon 520.7 cm⁻¹ chip or unstained control
is required. Two consequences the design must honor:

- **Persist the per-visit background in the `AcquisitionSession`** (`reference_qc`), not just consume
  it transiently, so that cross-visit **drift is auditable** (its shape/intensity trend over rounds
  is the instrument+substrate drift signal) and each round's cells are normalized against **their
  own visit's** background — never a pooled or day-0 background.
- Because the background captures the substrate/mounting-medium too (e.g. medium evaporation,
  ammonium-formate changes), any storage-QC signal is reported **net of the contemporaneous
  background** — which is the intended "does the sample change" readout.

## 5. Re-registration (XY) + per-round calibration QC

1. Reload the **same BF**; a chosen prior visit's landmark **pixels** pre-load.
2. Re-enter **stage µm** at findable features (new physical points; old stage readings are *not*
   reused — only the derived scale/θ prior is).
3. Scale locked-and-verified from the **most-precise** prior visit (lowest RMS / most landmarks —
   *not* most recent); rotation fit fresh from ~4–6 wide-spread landmarks; translation fresh.

**Gate on leave-one-out (PRESS) residuals, not in-sample RMS (P1-2).** At N=4–6 a single grossly
mis-clicked landmark is absorbed by the fit (LSQ breakdown point = 0): verified algebra shows
~14–15 µm mis-clicks pass the current 5 µm in-sample gate while corrupting the transform
everywhere. Refit leaving each landmark out, score its held-out predicted error, and reject if the
max LOO residual exceeds a click-noise tolerance (~1–2 µm). Keep the live RMS readout + a
minimum-landmark floor as secondary.

**Persist a `CalibrationRecord` per round (P1-3).** Append-only, mirroring
`core/exclusion_log.py`: landmarks (pixel+stage+z) used; per-landmark residual **and** LOO
residual; RMS + worst; scale; rotation; `flip_axis`; per-parameter **inherited-vs-fitted** flag;
the **inherited-from `session_id`**; each gate sub-result + its threshold; operator; timestamp;
software version. The inherited-from id is load-bearing: one subtly-bad prior fit silently
propagates down the inheritance chain, and without this record a marginal round is unauditable and
its mislabeled spectra unrecoverable.

## 6. Re-focus (Z) — anchor in the BF-pixel frame (P1-6)

The current focus surface is an RBF parameterised in **stage µm** — but translation/rotation are
re-fit each visit, so the same physical point maps to different stage `(x,y)`, and inheriting the
day-0 RBF with only a scalar Z offset evaluates the old warp at physically wrong locations (worse:
the "different region each visit" plan pushes the new region *outside* the day-0 fit hull →
extrapolation). **Anchor the height map in the fixed BF-pixel frame** (store per-landmark Z against
BF-pixel coords; re-map through the new transform each visit), or transform day-0 Z-samples through
`D = T₂∘T₁⁻¹` before evaluating. Require **≥4 spread/bracketing Z-points** and fit **offset + tilt
(a plane)**, not offset-only, so a residual DOF exists to verify; gate reuse on predicted-Z LOOCV
at the new points, with re-autofocus fallback when it exceeds tolerance.

## 7. Targeting the next round

Candidate pool = segmented cells **minus the union of all prior `measured_cell_ids`** (auto-exclude
default; measured cells greyed). Additionally:

- **Randomise target selection within a visit (stat-6).** Auto-exclude leaves a *non-random*
  remainder each visit (the easy/central/bright cells are consumed first), so the day-14 population
  differs systematically from day-0 in area/brightness/density/position — collinear with time.
  Verify the targeting order is not systematically center-out or size-ordered; persist per-cell
  area/brightness/local-density/position and check **balance across timepoints**.
- **Interleave regions across the prior spatial extent (P2-2 / stat-3).** Persist `region` as a
  real polygon/bbox, overlay prior rounds' regions on the BF, and **warn if today's targets are
  spatially disjoint** from all prior rounds ("storage-time will be confounded with position").
  *(Naming: `point_provenance.py` already uses `region` for a within-cell nucleus/cytoplasm label —
  pick a distinct name, e.g. `coverslip_region`.)*
- **No re-measured-cell anchor (Herb).** Deliberately re-measuring cells as a drift anchor is
  **rejected**: re-hitting a cell with 532 nm measures *laser dose*, not storage, confounding the
  very QC signal. The **cell-free per-visit background (§4.4) is the drift anchor** instead. (A
  handful of re-measures remains possible for pure registration spot-checks, but never as the
  storage reference.)

## 8. Load-prior → "New acquisition round" workflow (draft-then-commit)

**Default to the SAFE state on reopen (P1-1 — the #1 hazard).** The dominant reopen case is a
*re-mounted* slide, yet today the restore path repopulates day-0 landmark stage µm, refits,
publishes `um_per_px`, and export is enabled — the app looks green with the prior mount's
transform. On load, if `prior_rounds ≥ 1`, **auto-enter the draft state**: keep landmark pixels,
drop stage µm + Z + `um_per_px`, and **hard-disable coordinate export until a fresh verified fit
passes**. Persistent banner: *"Calibration is from ⟨date⟩; NOT valid for today's mount — start a
new round to re-verify."* The destructive path requires deliberate action; the safe path requires
zero clicks.

- **Lock committed rounds (P1-1/human-factors-3).** A committed round's stage/Z fields and
  pixel-replace buttons are immutable (or confirm-gated, mirroring the re-segment guard). Landmark
  *pixels* stay editable (shared); *stage µm* are per-round and lock. Only the active draft is
  writable. Export refuses when `transform.session_id ≠ draft.session_id`.
- **Hard-lock segmentation** (a re-segment renumbers labels and orphans prior spectra) — enforced
  structurally, see §9.
- **Draft = in-memory (P3-1).** Commit = one atomic `write_session_zip` (existing
  verify-then-`os.replace` is already crash-safe; a `.bak` is redundant). Discard = never write. If
  a rollback point is wanted, take a same-volume hardlink before `os.replace`, deleted on success.
- **Reconcile-on-reopen for an interrupted round (P2-1).** If a draft exported coordinates but was
  never committed, prompt on reopen: *"Round N exported N targets on ⟨date⟩ but was never committed
  — were these measured?"* with Recover / Discard-but-keep-excluded. Keep `measured == has point
  spectra` as the durable definition (WITec files are the source of truth); **do not** persist a
  *targeted* set as *measured* (that over-excludes exported-but-unmeasured cells).
- **Concurrent-write guard (crit-5).** The well file is now a long-lived document; the save is
  last-writer-wins with no lock (`session_incremental.py:113`). Record a monotonic
  revision/uuid in the manifest and refuse `os.replace` if the on-disk revision advanced since load
  (read-verify-then-replace), surfacing a reload/merge prompt.

## 9. Persistence & the ingest choke-point

A round = **append** band_results + additive obs columns (`round_id`, `acq_date`, …) + per-session
transform/height-map — natively cheap in zarr; a `.zip` bundle would rewrite the whole archive.
Re-acquisition lands **after** the zarr transition and is the **first real consumer** of the
zarr-to-plate bridge's additive-column + per-point-provenance slots.

**Choke-point change (data-integrity-1/-4, crit-2/-6).**
`analysis/analysis_ingest.py::build_art_from_merged` is **single-shot**; the merge accumulator
`session/pointlist_results.py::merge_band_results` (lines ~108–125) keys point spectra by
`(kind, cell_id)` with **no session dimension**, dedups **first-wins**, and means over all
sub-points. Required changes:

- **Key point spectra by round** and make "already measured" a **hard structural exclusion at
  ingest**, not just a targeting filter. A cross-round `(cell_id, sub)` collision (the post-crash
  re-target of §8, or any auto-exclude miss) must **fail loudly**, not silently drop (frozen at the
  stale date) or mean-pool (blending two storage-times) — the worst outcomes for the study.
- **Correctness criterion = values preserved exactly** (bit-exact for the stored float32 `X`,
  which is recomputed from raw each build; no reordering/loss), **not** "byte-identical bundle."
- **zarr append must enforce the same dedup:** `read_dataset_zarr` is *last*-wins on duplicate
  `(cell_id, sub)` while the merge is *first*-wins — pin one contract (round-keyed) before the
  append path is written, and assert `(round, cell_id, sub)` uniqueness on read.
- **Enforce the frozen-labels invariant at the data layer (P1-4).** `build_art_from_merged` drops a
  measured id absent from `np.unique(labels)` as a soft `n_unmatched` status line. Store the round-0
  labels sha256 (already computed by `session_io`) as a first-class invariant; verify on every load
  and before opening a draft in `validate_or_raise`; **refuse on mismatch**; make `n_unmatched > 0`
  on a committed well a hard **ERROR**.
- **Fix the exclusions-log carryover (crit-4)** — pre-existing bug, tracked separately
  (`task_aaa6cb4b`): clear the working log before the conditional restore.

**Legacy migration.** Loading a pre-feature file synthesizes **"session 0"** for existing measured
cells; prompt the operator for its true date (`provenance_complete=False` already models the legacy
path).

## 10. Within-sample storage-QC analysis (honest, reframed)

The question is scoped to **one sample**: *does this sample's single-cell Raman distribution change
across storage timepoints, net of the contemporaneous background?* Under that framing the existing
permutation engines are **largely appropriate** — permuting cells between timepoints
(`group_stats.py:184`, `correlation.py:110`) tests exactly the exchangeability the QC asks about,
and is only invalid for a *cross-sample* generalization this design does not make. What must still
be built or controlled:

1. **Wire storage-time in (crit-1, stat-8).** The per-cell `round_id`/`storage_days` obs column
   (§4.2), selectable in the panels, with an explicit **missing-timestamp guard** (`spearman_perm`
   silently drops non-finite rows — `correlation.py:71-72`).
2. **Background-referenced readout (§4.4).** Report the storage signal **net of the contemporaneous
   per-visit background**, and normalize each round's cells against **their own** visit's
   background — never a pooled or day-0 one. Surface the background's own cross-visit drift as a
   diagnostic (it *is* the instrument/substrate-drift monitor); if the background drifts as much as
   the cells, the readout is inconclusive and must say so.
3. **Control the residual within-sample confounds** (real regardless of the QC framing):
   **region↔time** — interleave regions + disjoint-region warning (§7); **cell-selection** —
   randomize within-visit targeting and check timepoint **balance** on area/brightness/density/
   position (stat-6). A significant difference is only attributable to storage after these are shown
   balanced.
4. **Trend across ≥3 timepoints.** Jonckheere–Terpstra (ordinal timepoints; **not implemented** —
   real work) or Spearman (continuous days), per-wavenumber, feeding the project's established
   **max-stat FWER / permutation-FDR** finalizer (not BH) with **RAW + preprocessed co-primary**,
   per [[project-spectral-stats-methodology]]. For a **2-timepoint** comparison the existing
   `permutation_test` suffices. The permutation null is **cell-level** here — valid for the
   within-sample question — so this is a genuine but *bounded* build, not the cluster/replication
   apparatus a cross-sample study would need.
5. **FL validity across storage (stat-5).** Day-0 FL gates are **day-0-only** — do not apply them as
   labels to later-round cells (fluorophore bleaching/degradation over storage makes that a
   time-correlated mislabeling). Optionally re-image FL each visit to *measure* the bleaching as its
   own channel.

**Estimand honesty (scoped).** The claim is: *"this sample's single-cell spectral distribution
differs between storage timepoints, net of its background, after region + selection are shown
balanced."* Do **not** generalize to other samples (n = 1 sample); state the QC scope in the
methods. Within that scope the large per-timepoint cell count is a strength, not a bias amplifier —
the earlier "more cells worsens bias" hazard applied to the *cross-sample* estimand, which this
design abandons.

## 11. Prioritised risk register

Severities are the verifier-corrected values. Every item is a spec-time design change.

**Resolved by the within-sample-QC reframe (Herb; §0):**
- **stat-2** (instrument drift) → the per-visit **background** is the reference (§4.4).
- **stat-1** (pseudoreplication) → moot; cell-level permutation is valid for the within-sample
  question, no cross-sample generalization claimed (§10).
- **stat-3** (unidentifiable estimand) → estimand is the scoped within-sample distribution shift net
  of background; no separate reference standard / replication / covariate-conditioning apparatus
  required (§10). Region + selection remain (below).

**P0 — foundational (structural; blocks the analysis regardless of framing):**
- **crit-1** Storage-time has no home in the data model → first-class per-cell obs column (§4.2).

**P1 — must be designed into the engine before implementation:**
- **P1-1** Safe-state-default on reopen; lock committed rounds; export session-guard (§8).
- **P1-2** LOO/PRESS gate replaces in-sample RMS; day-0 affine-adequacy check (§5, §3).
- **P1-3** Per-round append-only `CalibrationRecord` incl. inherited-from id (§5).
- **P1-4** Frozen-labels invariant enforced at the data layer; `n_unmatched>0` = ERROR (§9).
- **P1-5** Operator-confirmed measurement date, not file-load wall clock (§4.3).
- **P1-6** Z height-map anchored in BF-pixel frame; plane fit + LOOCV (§6).
- **§4.4** Persist the per-visit background in the session; normalize each round to its own
  background; surface its cross-visit drift as the instrument/substrate monitor.
- **stat-4** Build Jonckheere–Terpstra (cell-level null) into the existing max-stat FWER /
  permutation-FDR — needed only for ≥3-timepoint trends (2-timepoint reuses `permutation_test`) (§10).
- **stat-5** Day-0 FL is a day-0-only label; do not apply to later-round cells (§7, §10).
- **stat-6** Randomise within-visit selection; check timepoint population balance (§7).
- **crit-2** Cross-round `(cell_id, sub)` collision must fail loudly, not drop/mean-pool (§9).
- **crit-3** Never derive storage-time from the band index (§4.2).

**P2 — design in if scope allows; else document as known limitations:**
- **P2-1** Reconcile-on-reopen for an interrupted round (§8).
- **P2-2** Region ↔ visit-date surrogate; disjoint-region warning (§7).
- **stat-7** (reframed) Cells-per-timepoint sufficiency for a stable within-sample distribution
  estimate; a variance-components readout (within-cell vs between-cell vs between-timepoint) as a QC
  diagnostic — the cross-sample cluster-power apparatus is not needed (§10).
- **stat-8** Storage-time ties/irregular spacing; missing-timestamp guard (§4.2, §10).
- **crit-5** Concurrent-write guard on the accumulating well file (§8).

**P3 — note and defer:**
- **P3-1** `.bak` redundant with atomic-replace; in-memory draft (§8).
- **crit-6** zarr first-wins vs last-wins dedup contract — pin before the append path is written (§9).

**Guard tests required (mutation-checked — prove RED against current behavior first):** P1-1 (reopen
→ export-blocked; committed-round edit refused; export session-guard), P1-2 (a seeded ~10 µm
mis-click at N≤6 rejected by LOO but passing old RMS), P1-4 (labels-hash mismatch raises;
`n_unmatched>0` hard-fails), crit-2 (cross-round collision raises), P1-3 (round commits a
CalibrationRecord whose inherited-from resolves).

**Cross-cutting principle:** the round tag is a *scientific variable*, so every per-round artifact —
transform, labels, timestamp, calibration QC, per-visit background — needs a persisted, verified,
immutable-once-committed provenance record. Most P0/P1 items are facets of that one missing invariant.

## 12. Deferred (flagged, not now)

- New FL channel with different dimensions (needs FL↔BF registration for that channel only).
- Mid-session thermal-drift re-fit.
- Pooled/hierarchical scale refinement across many visits (a running consensus `s`).
