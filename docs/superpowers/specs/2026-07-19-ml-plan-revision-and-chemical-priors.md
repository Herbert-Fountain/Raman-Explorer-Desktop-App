# ML plan — 2026‑07‑19 revision + chemical‑prior design (§6.5)

> **START HERE for ML work — this is the canonical ML-plan layer.** It sits on top of the
> two 2026‑07‑15 docs below; read it first, then those for the parts it does not touch.
> **Newer still (2026‑07‑20, Herb-accepted):** `specs/2026-07-20-plate-plan-codebase-review.md` is the
> canonical top layer for the plate/data-model deltas — it **corrects D6** (`main()` is now **793** = the
> gate, **zero** headroom, not "6 lines") and **expands D8** (`round_id`/`AcquisitionSession` is the batch
> precedent, so `batch_id` is a *reconciliation* — see that doc's Part III for the accepted policy). Read it
> alongside this one. Where they
> differ, this revision wins. (Note: the `chem_features_A` pure module it calls for in §6.5 now
> exists on `main` as `raman/analysis/chem_priors/band_scores.py`, salvaged from the shelved
> band-score feature.)

**Status:** Design revision (not yet an implementation plan; no code written). Extends and amends,
does **not** replace, the existing ML program:
- `docs/superpowers/specs/2026-07-15-ml-tab-design.md` (the ML‑tab design; this doc adds **§6.5**)
- `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` (the program plan; this
  doc revises the "current reality" it assumes)
- `docs/superpowers/planning-gaps-and-decisions.md` (gap/decision register)
- `docs/planning/optimal_sensor_placement_raman_plan.md` (the OSP experiment, now partly built)

**Why this doc exists.** The ML program was polished on 2026‑07‑15. Four days later (a) the codebase
moved — the Optimal Sensor Placement (OSP) work quietly delivered one of the ML program's hardest
prerequisites, and one "current reality" claim needs qualifying; and (b) Herb chose a direction on the
open **chemical‑prior** question (whether to feed the model the vibrational‑mode / biomolecule meaning
of Raman bands) and asked for a deeper design of how those assignments are *sourced, QC'd, and added*.
This doc records both. It is written on an isolated `docs/…` branch so it does not disturb the
concurrent OSP session.

> **Verification note.** Every code claim in Part I was checked against `main` at the OSP Phase‑2
> merge (`84f7f83`) via a read‑only recon pass (5 agents). Every literature citation in Part III was
> verified by resolving its DOI (Crossref / publisher / repository); confidence is stated per source.

---

## Part I — Codebase‑state revision (what changed since 2026‑07‑15)

Eight deltas. File:line anchors are to `main` at `84f7f83`.

### D1 — "No supervised ML in the app" now needs a one‑line qualifier
The ML‑spec §1 claim is **still true for stain prediction** — no Raman→stain classifier/regressor, no
governed split choke‑point, no `MLDataset`, no `analysis/ml/` package exist. **But** the OSP work added
the **first supervised estimator in `src/`**: a scikit‑learn `GaussianProcessRegressor` (spatial
kriging) in `analysis/field_reconstruction.py` (fit at `:270`, `:296`). It predicts a scalar chemistry
field over a cell's *area*, not a stain — so the platform's core claim holds. **Reword** §1 to: *"no
stain‑prediction ML; the only supervised estimator is a spatial‑kriging GP for OSP field reconstruction."*

### D2 — Task 0.5 (persist measured point positions) is now mostly BUILT — reuse, don't rebuild
The per‑point XY persistence seam is done end‑to‑end: `MergedResult.sample_points`
(`session/pointlist_results.py:70`) = `{cell_id: {sub: (x, y)}}`, threaded sidecar →
`merge_band_results` (name‑join `:178`) → npz parallel arrays `point_x/point_y/…`
(`:377`, read `:436`) → folded into the incremental‑save hash (`session_io.py:546,564`), with
round‑trip tests. **Two qualifications:**
- The positions are **planned** laser positions, not an independent instrument readback — the WITec
  point‑list CSV has **no measured‑position field**, so calibration is assumed to make planned ≈
  measured (`point_provenance.py:141‑145`). **This resolves open gap‑17** ("does the WITec export
  report measured XY at all?"): *no*, so planned‑under‑calibration is the contract, and the
  requested‑vs‑measured discrepancy field the plan wanted is moot.
- `sample_points` is populated **only for dense‑grid OSP acquisitions** (`targeting_acquisition.py`
  gates it on a `sensor_placement` block). **Normal** radial 3–5‑point acquisitions still leave it
  `{}`. So Task 0.5's *remaining* work shrinks to: thread the same sidecar for normal acquisitions,
  and keep `provenance_complete=False` gating (the flag exists and works —
  `point_provenance.py:88,136`) until they carry positions.

### D3 — Task 0.6 (cache provenance at ingest) still open — but the wiring is proven
`analysis_ingest` still does **not** persist provenance and explicitly rejects per‑build computation as
"far too slow" (`analysis_ingest.py:201‑203`). But `build_point_provenance` now has a **live production
caller** (the Results "Field Reconstruction" tab), which passes `sample_points` straight into
`provenance_from_cells(sample_points=…)` and uses it *directly* when present (`point_provenance.py:157`).
So the plan's "no production caller" is outdated; the exact wiring to copy is
`br.sample_points → provenance_from_cells(sample_points=…)`. Remaining Task 0.6 work: compute **once at
the ingest event**, cache on the art, add the "no per‑build cost" benchmark.

### D4 — OSP is a *sibling*, not a substitute, for the ML data‑sufficiency engine (§9)
OSP answers "how many points per cell?" for **field reconstruction** (kriging R² of a chemistry proxy
over the cell's area; cell = unit of replication; within one focal band/well). The ML §9 / 4.M6 engine
answers it for **stain prediction** (LOBO, cross‑batch). They are deliberately separate (OSP plan §12).
Both consume the same dense‑grid provenance. **Add a cross‑reference note to §9** stating the boundary,
and noting the reusable OSP primitives if the ML budget tool ever wants *optimal* (not random) point
subsampling: seeded GP‑over‑space (`field_reconstruction.py:247`), greedy‑MI nested ordering (`:365`),
LOCO length‑scale transfer (`:310`). OSP's own honesty guards (≥30 located points to include a cell;
plateau **level** reported alongside the knee) mirror 4.M6's intent — but OSP does **not** gate on
`n_batches==1` (it is a within‑well estimand), which is exactly why it must not be read as a
stain‑prediction sufficiency result.

### D5 — The D1 aggregation inconsistency is now three‑way, and a new raw arm exists (strengthens A15/A19)
Confirmed three distinct per‑cell aggregations in shipped code:
1. **Canonical** = `preprocess(mean(raw points))` — mean over raw sub‑points first
   (`pointlist_results.py:190`), then the pipeline (`analysis_ingest.py:135`). Feeds Group‑Stats /
   correlation / Results.
2. **Nucleus/cytoplasm paired test** = `mean(preprocess(points))` — the **inverse** order
   (`nucleus_points.py:80`, over `art['point_spectra']` which are stored already‑preprocessed).
3. **Raw co‑primary arm** = `crop(mean(raw)) + background subtract`, no full preprocessing
   (`coprimary.py:57‑67`) — shares the *aggregate‑then‑transform* order of (1).
Preprocessing is non‑linear (baseline/despike/L2), so (1) ≠ (2). The **new** `coprimary.py` partly
realizes the "RAW + preprocessed co‑primary" decision — but `RamanDataset` **still stores only
preprocessed `X`** (no raw field; `raman_dataset.py:37`), recomputing raw from `band_results`. So
**A19** ("persist raw in the typed contract") can build on `coprimary`'s approach, and the **D1 A/B**
(`preprocess(mean)` vs `mean(preprocess)`) remains mandatory *before* any baseline trains.

### D6 — `main()` headroom is now ZERO — Task 0.1 (extract mode‑wiring) is a hard blocker
> **[2026-07-20 correction]** The gate was ratcheted **827→793** the day after this was written
> (shape-clustering Phase 0a), and `main()` is now **exactly 793 = the gate → zero headroom** (not the
> "6 lines" below). Extraction must add a **delegator table** so future tabs cost ~1 line each.

`main()` = **793** lines vs the CI gate `MAX_FN_LINES = 793` (`test_codebase_metrics.py:17`). No
`mode_wiring.py` was extracted. OSP's new "Field Reconstruction" tab wiring consumed headroom. Any ML
tab added inline trips CI immediately — extract first.

### D7 — Add ML‑spec **§6.5** (the chemical‑prior design) — Part III of this doc.

### D8 — Everything else in Phase 0 is unchanged/unbuilt
No `batch_id` anywhere (only `round_id` for re‑acquisition rounds; `raman_dataset.py:47`); no composite
`(experiment, well, cell)` key; no spectral‑QC gate (only cosmic‑ray despiking, `preprocess.py:52`);
`session_zarr.py` (`SCHEMA_VERSION=1`) still unwired (`zarr`+`numcodecs` now installed via the `zarr`
extra); no `ml`/`ml-export` extras (torch installed; `safetensors` only transitive;
`xgboost/skops/shap/optuna/onnx` absent); zero pytest markers; no MLflow.

**Net revision of the critical path:** Phase‑0's hardest data‑model item (measured‑position capture)
is ~half done and de‑risked by a working seam; the rest of Phase 0 stands. The plan's "zarr first"
sequencing note should acknowledge that OSP advanced per‑point provenance **outside** the zarr track,
so Tasks 0.5/0.6 are not blocked on the zarr migration.

---

## Part II — Decision recorded (2026‑07‑19)

On the open "vibrational‑mode / biomolecule‑label" question (ML‑spec §17 open questions; this doc's
§6.5), **Herb chose:**

> *Keep raw‑spectrum‑first as primary — do not restrict the model to known bands, or you can't discover
> novel markers (a stated platform goal). The chemical prior is a complement, evaluated by whether it
> improves LOBO — same gating rule as every other modality.*

This is now the governing constraint for §6.5: the chemical prior is an **optional feature/auxiliary
arm**, never a restriction on the input; it is admitted only if it improves held‑out‑batch performance,
exactly like the spatial and BF modalities (ML‑spec §3, §10).

---

## Part III — ML‑spec §6.5: Chemical priors (band assignments + biomolecular composition)

### 6.5.0 Purpose & scope
Give the model access to the *chemical meaning* of Raman bands (which vibrational modes / biomolecules
a wavenumber region reports) **as a complement to the raw spectrum**, so it can (a) learn a more
biochemically structured representation and (b) produce chemically interpretable readouts — **without**
being restricted to known bands (per Part II). The prediction targets (live/dead, SA‑β‑gal, EdU,
p16/p21/γH2AX) are **not themselves Raman‑visible**; the chemical prior helps represent the *bulk
biochemistry* (protein/lipid/nucleic‑acid/glycogen shifts) that correlates with those cell states, not
the stain molecule. Set expectations accordingly.

### 6.5.1 Two sourcing routes — and the recommendation
There are two fundamentally different ways to turn "band assignments" into an ML signal:

**Route A — assignment‑table → soft membership kernel (what Herb sketched).** Build a mapping
`wavenumber → {biomolecule: weight}` from literature assignment tables, weighting each mode by a
center‑peaked kernel (§6.5.4). Projecting the spectrum onto these soft "band masks" yields a compact,
labeled feature vector (phenylalanine, amide I, CH₂, nucleic‑acid, …).

**Route B — reference‑spectrum decomposition (biomolecular component analysis, BCA).** Fit each cell
spectrum as a **non‑negative combination of whole pure‑component reference spectra**
`s ≈ Σ_b c_b · r_b` (protein, lipid, DNA, RNA, glycogen, …) by NNLS / MCR‑ALS. The coefficients `c_b`
are interpretable biomolecular abundances and become the features. This is the established quantitative
single‑cell‑Raman method (Kuzmin/Pliss/Prasad "Ramanomics"; Milligan basis‑restricted NNLS;
Uzunbajakava/Otto lineage; **demonstrated on HuH7 — Herb's line — by Samuel 2020**).

**Recommendation: B is primary, A is the fallback + the interpretability overlay. Both are LOBO‑gated
complements to raw‑spectrum‑first.** Rationale in §6.5.3 (overlap) and §6.5.4 (physics). Because Raman
scattering is (to first order) linear in concentration, the linear mixing model behind B is physically
justified; and B **dissolves the overlap problem** A has to manage by hand. Route A is still worth
building because it needs no compatible reference spectrum, it is trivially interpretable, and it
powers the §10 importance overlay.

### 6.5.2 Sources, and how they are added
| Source | What it gives | Route | Use here |
|---|---|---|---|
| **RamanBioLib** (Terán 2025) — `pip install ramanbiolib` | 141 biomolecules / 202 entries: full reference spectra (**450–1800 cm⁻¹ @1 cm⁻¹**, min‑max normalized) + a per‑component peak table + 34‑col provenance | **B** (basis) + **A** (peaks) | Primary machine‑readable basis for the fingerprint region |
| **De Gelder 2007** | Measured reference Raman spectra of ~100+ biological molecules (amino acids, fatty acids, saccharides, nucleic‑acid constituents) with assignment tables | **B** (basis) | Complements/cross‑checks RamanBioLib; covers classic pure compounds |
| **Movasaghi 2007**, **Talari 2015** | Literature‑compiled band‑assignment tables for biological tissue (wavenumber → contributor(s)) | **A** (labels) | Build the `wavenumber → {biomolecule}` membership table + provenance |
| **Czamara 2015** | Lipid‑specific Raman assignment review | **A** (lipid labels) | Sharpen lipid assignments (relevant to senescence lipid accumulation) |
| **Your own dense‑grid OSP + normal cells** | Real 532 nm spectra of Huh7/pHDF | empirical QC | The final arbiter (§6.5.5) |

**Added to the codebase as a curated, versioned asset** — mirroring the OSP config‑block pattern
(a stored, schema‑versioned, fingerprinted artifact, `sensor_placement.py:136`):
- `analysis/chem_priors/band_assignments.(json|csv)` — rows: `{center_cm1, lo_cm1, hi_cm1, biomolecule,
  mode, source, source_confidence, n_sources}`, with a schema version + a content fingerprint.
- `analysis/chem_priors/reference_basis.npz` — reference spectra **resampled onto the project canonical
  grid** (ML‑spec §13, A14), per component, each tagged with `{source, excitation, state}`.
- Pure Qt‑free functions (the `cell_geometry` / `analysis_ingest` pattern), unit‑tested over numpy:
  - `assignment_matrix(wavenumbers, table, kernel="gaussian") → M[n_wn, n_biomol]` (§6.5.4)
  - `chem_features_A(spectrum, M) → biomolecule band‑integrals` (`M.T @ spectrum`)
  - `chem_features_B(spectrum, basis) → NNLS/MCR abundances`
- **Licensing (must respect):** RamanBioLib **code is GPL‑3.0** and its **database is ODbL‑1.0**
  (attribution + share‑alike). Keep any bundled DB legally separate from app code, attribute it, and
  do **not** vendor GPL code into this repo. Prefer regenerating our own resampled basis from the ODbL
  CSVs (with attribution) over copying code.

### 6.5.3 Overlap handling — why B dissolves it and how A stays honest
The worry ("~1450 cm⁻¹ is CH₂ in *both* lipid and protein — how do I split it?") has a clean answer:

- **Route B does not split locally.** NNLS/MCR fits the *whole* spectrum, so the 1450 intensity is
  apportioned between lipid and protein using **corroborating evidence elsewhere** (also strong 2850 +
  ester 1745 → lipid; also strong amide I 1655 + ring 1004 → protein). Overlap is resolved by a joint
  non‑negative constraint across all wavenumbers, not by a hand‑tuned local weight. This is the
  physically and statistically correct handler, and it is why B is primary.
- **Route A keeps overlap as honest soft multi‑membership.** Represent the mapping as a sparse
  `M[wavenumber, biomolecule]` where a wavenumber may belong to several biomolecules with separate
  weights. **Do not force a partition of unity** (weights need not sum to 1) — for a *feature*
  representation, overlapping soft memberships are fine and the model learns to use the correlated
  columns. (Compositional handling — CLR/ILR log‑ratios — is only needed if you model B's abundances as
  fractions in a *linear* model; trees are indifferent. Overlapping A‑columns are collinear → fine for
  trees/regularized linear, poor for OLS.)

### 6.5.4 Confidence weighting — adopting Herb's idea, with the physics made explicit
Herb's proposal — weight a label's confidence higher near the center of its reported range — is adopted
in a smooth, principled form, **with one physics correction**:

**There are two different widths, and they must not be conflated.**
- The **assignment range** (e.g. amide I "1650–1680") is *cross‑study / conformational / reporting*
  spread — an **epistemic** uncertainty about where the center is.
- The **intrinsic lineshape** is the real peak: a Lorentzian (from vibrational dephasing) observed as a
  **Voigt** after convolution with the instrument response, with a physical FWHM of order a few‑to‑tens
  of cm⁻¹ (Tagliaferro 2020; Yuan & Mayanovic 2017). This is usually **narrower** than the assignment
  range.

**Route‑A kernel.** For a mode with reported `[lo, hi]`, use a Gaussian membership
`g(w) = exp(−(w − c)² / 2σ²)` with center `c = (lo + hi)/2` and `σ = (hi − lo)/4` (so the reported range
≈ ±2σ ≈ 95% of the mass) — a smooth, differentiable, center‑peaked weight exactly as Herb described,
with a principled width tie‑in. Multiply by a **source‑confidence scalar** `κ ∈ (0,1]` from the QC
tiers (§6.5.5), so an uncertain assignment contributes less even at its center. Then
`M[w, b] = Σ_{modes m of biomolecule b} κ_m · g_m(w)`.

**But prefer the measured lineshape when you have it.** Where a compatible **reference spectrum** exists
(RamanBioLib / De Gelder), use the reference spectrum itself instead of a synthetic Gaussian — it *is*
the empirically correct center, width, and multi‑peak structure, and it lets Route‑B decomposition
resolve overlap. Reserve the Gaussian kernel for (i) modes lacking a compatible reference spectrum and
(ii) the interpretability overlay.

**Physics‑vs‑ML reconciliation.**
- *Best physics:* reference‑spectrum decomposition (true lineshapes + cross‑spectrum constraints).
- *Best ML:* soft, differentiable, collinearity‑aware, leakage‑gated, LOBO‑arbitrated features.
- *Optional bridge:* initialize the kernel centers/widths (or `M`) from the literature, then make them
  **learnable** and fine‑tune **in‑fold** — physics as initialization, data as correction. Keeping them
  fixed is the conservative complement‑only mode. Either way, the prior is never a hard constraint.

### 6.5.5 QC — which library data to trust (tiered), with the empirical arbiter
**Literature tier (applied when building the asset — leakage‑free, it is prior knowledge):**
- **L1 Excitation/condition compatibility.** Raman *shift* (cm⁻¹) is excitation‑independent → band
  **positions transfer** to 532 nm. Relative **intensities do not** (ν⁴ + resonance): RamanBioLib mixes
  785/1064/532/488 nm (only ~50/202 are native 532 nm) and is **digitized from figures**, so use its
  **positions/shapes**, re‑fit amplitudes to your data, and **flag resonance‑prone species**
  (carotenoids, hemes measured at 488/514 nm; FT‑Raman at 1064 nm reweights bands).
- **L2 Assignment confidence.** Keep textbook‑solid assignments (e.g. 1004 Phe ring breathing) in a
  **core** set; tentative/contested ones in an **extended** set flagged lower `κ`.
- **L3 Cross‑source corroboration.** An assignment appearing in ≥2 independent sources gets higher `κ`;
  singletons are flagged. (`n_sources` column.)
- **L4 Biological relevance / prune.** Restrict to biomolecules plausibly present *and variable* in
  Huh7/pHDF and relevant to your states (protein, lipid/lipid‑droplet, DNA, RNA, glycogen; senescence
  lipid accumulation, etc.). Drop irrelevant library entries.
- **Coverage caveat.** RamanBioLib is **450–1800 cm⁻¹ only** — it **excludes the CH‑stretch region
  (~2800–3100)** that OSP already uses (2900 ± 80) and that carries strong lipid/protein signal. For
  that region use De Gelder (if it covers it) or your own spectra; do not silently leave it unmodeled.

**Empirical tier (on your own data — where it involves *fitting*, do it in‑fold, §6.5.6):**
- **E1 Variance filter.** A band/component with negligible variance across your cells carries no
  information — drop it from the feature set.
- **E2 Basis‑fit quality.** Per‑cell NNLS/MCR reconstruction residual: a component that never
  contributes (≈0 everywhere) is irrelevant to your sample; a large residual means the basis is
  incomplete → add components or fall back to raw for those cells.
- **E3 The final arbiter = LOBO delta.** Per Part II, a chem feature/head is retained **only if it
  improves held‑out‑batch performance.** This subsumes all of the above: the literature/empirical tiers
  decide *what to try*; LOBO decides *what stays*.

### 6.5.6 Leakage discipline (non‑negotiable)
- A **fixed literature** assignment table or reference basis is prior knowledge, **not fit on data** →
  leakage‑free, applied globally.
- Anything **fit on your data** — data‑driven endmembers, MCR components *estimated* from your spectra,
  learnable kernel weights, variance/relevance thresholds tuned to performance — is a *fitting step*
  and **must draw the train/test partition from the governed split choke‑point (ML‑spec §13),
  train‑fold only**, exactly like the scaler / feature selection / SSL. Add a test asserting no
  test‑fold index reaches the basis estimation or weight learning.

### 6.5.7 How it enters each model tier, and how it's evaluated
- **Classical zoo:** append `chem_features_A/B` to the pooled cell vector → a new **ablation arm**
  (`spectrum‑only` vs `+chem` vs `+everything`), each with its LOBO delta (ML‑spec §10).
- **Deep models:** two options — (i) a chem‑feature **scalar token**; (ii) an **auxiliary head** that
  also predicts the biomolecular‑composition vector (multi‑task) or an SSL **pretext** that
  reconstructs it → injects chemistry into the shared trunk. Option (ii) is the concrete form of
  "learn the biochemical meaning."
- **Interpretability (ML‑spec §10):** `M` maps per‑wavenumber importance → per‑biomolecule
  contribution, turning the importance overlay into a biochemical story. Prior art shows CNNs already
  key on assignment bands post‑hoc (Chin 2025) — the chemical prior makes that structure explicit
  rather than hoped‑for.
- **Deep de‑bias tie‑in (later):** the "physics‑informed" analogues (peak‑attention prior, Chen 2026
  PAQC; physics‑in‑the‑loss, Venkataramanan 2025) are complementary to — not replacements for —
  decomposition, and are deferred to the deep phase.

### 6.5.8 Caveats (state them in any paper)
1. Targets aren't Raman‑visible; the prior represents correlated bulk biochemistry, not the stain.
2. Assignments are soft and non‑specific — **never hard‑assign** a wavenumber to one biomolecule.
3. Library intensities ≠ 532 nm intensities (L1); positions/shapes transfer, amplitudes are re‑fit.
4. RamanBioLib is digitized‑from‑literature and ODbL‑licensed; attribute, and treat per‑band reliability
   as inherited from the original source, not from the library.
5. The whole arm is a **complement**; if it doesn't beat raw‑only on LOBO, it stays as interpretation.

### 6.5.9 Unannotated regions & the decomposition residual — nothing is discarded
The chemical prior is **additive, never a projection.** Raw‑spectrum‑first (Part II) means the full
resampled spectrum (~668 tested wavenumbers) is **always model input #1**; the chemical features
(decomposition abundances, assignment‑kernel band integrals) are appended *alongside* it. So a wavenumber
region with **no reference component and no band assignment is never dropped** — it is still fully present
in the raw input every model sees. The only way an unannotated region could be lost is a *chemistry‑only*
model, which is deliberately lossy and exists **only** as an ablation contrast against raw.

Beyond "not discarded," unannotated regions are actively **preserved and spotlighted**, because they are
where **novel markers** live (the platform goal):
1. **Retain the decomposition residual** `res = raw − Σ_b c_b r_b` as its own signal/feature. The library
   is never complete (you cannot enumerate every biomolecule × conformation), so a residual always exists
   and is treated as **informative, not error** — it is the concentrated "everything the known chemistry
   can't explain" channel.
2. **Give the residual a compact learned representation** so the unannotated part is *structured*, not
   just raw noise: a Milligan‑style **free/unconstrained component** alongside the fixed reference basis
   (their basis‑restricted NMF already includes exactly this catch‑all factor), or a few **in‑fold**
   PCA/NMF components fit on the residual. Fit‑on‑data ⇒ the split choke‑point, train‑fold only (§6.5.6).
   MCR‑ALS (reference‑free) is the fallback for whole regions that have no reference component at all.
3. **Annotation‑coverage map for interpretability.** A per‑wavenumber "coverage" vector (how much basis /
   assignment weight lands on each channel) flags **important‑but‑unassigned** wavenumbers as
   **novel‑marker candidates** — surfaced for investigation, never hidden. A model keying on an
   unannotated band is a *discovery signal*, not a defect.

### 6.5.10 Open questions
- Route‑B basis membership: which biomolecules form the core basis for Huh7 vs pHDF, and how many
  components before the fit is under‑determined at ~668 tested wavenumbers.
- Fixed vs learnable `M` (physics‑init‑then‑fine‑tune) — decide empirically once ≥2 batches exist.
- Whether the CH‑stretch region gets its own small basis (from De Gelder / in‑house) or is left to raw.
- Absolute vs relative abundances (concentration calibration à la Kuzmin 2017 is out of scope for v1;
  relative coefficients suffice as features).

---

## References (all DOIs resolved / verified; confidence noted)

**Chemical‑prior sources**
1. Terán M, Ruiz JJ, Loza‑Alvarez P, Masip D, Merino D. *Open Raman spectral library for biomolecule
   identification.* Chemometrics and Intelligent Laboratory Systems 264 (2025) 105476.
   doi:10.1016/j.chemolab.2025.105476. Repo: github.com/mteranm/ramanbiolib (code GPL‑3.0; database
   ODbL‑1.0). *[verified: Crossref + repo file/CSV inspection; high]*
2. De Gelder J, De Gussem K, Vandenabeele P, Moens L. *Reference database of Raman spectra of biological
   molecules.* J Raman Spectrosc 38(9) (2007) 1133–1147. doi:10.1002/jrs.1734. *[verified: Crossref; high]*
3. Movasaghi Z, Rehman S, Rehman IU. *Raman Spectroscopy of Biological Tissues.* Appl Spectrosc Rev
   42(5) (2007) 493–541. doi:10.1080/05704920701551530. *[verified: Crossref; high]*
4. Talari ACS, Movasaghi Z, Rehman S, Rehman IU. *Raman Spectroscopy of Biological Tissues.* Appl
   Spectrosc Rev 50(1) (2015) 46–111. doi:10.1080/05704928.2014.923902. *[verified: Crossref; high]*
5. Czamara K, Majzner K, Pacia MZ, Kochan K, Kaczor A, Baranska M. *Raman spectroscopy of lipids: a
   review.* J Raman Spectrosc 46(1) (2015) 4–20. doi:10.1002/jrs.4607. *[verified: Crossref; high]*

**Reference‑spectrum decomposition (Route B) — prior art**
6. Kuzmin AN, Pliss A, Prasad PN. *Ramanomics: New Omics Disciplines Using Micro Raman Spectrometry with
   Biomolecular Component Analysis…* Biosensors 7(4) (2017) 52. doi:10.3390/bios7040052. *[verified: DOI
   + PMC5746775; high]* — canonical BCA statement `s = Σ c_b r_b`.
7. Kuzmin AN, Levchenko SM, Pliss A, Qu J, Prasad PN. *Molecular profiling of single organelles for
   quantitative analysis of cellular heterogeneity.* Sci Rep 7 (2017) 6512.
   doi:10.1038/s41598-017-06936-z. *[verified: PMC5529525; high]*
8. Milligan K, Deng X, Shreeves P, et al. *Raman spectroscopy and group and basis‑restricted
   non‑negative matrix factorisation identifies radiation‑induced metabolic changes…* Sci Rep 11 (2021)
   3853. doi:10.1038/s41598-021-83343-5. *[verified: PMC7886912; high]* — NNLS over a 30‑spectrum basis.
9. Matveeva I, Bratchenko I, Khristoforova Y, et al. *Multivariate Curve Resolution Alternating Least
   Squares Analysis of In Vivo Skin Raman Spectra.* Sensors 22(24) (2022) 9588. doi:10.3390/s22249588.
   *[verified: PMC9785721; high]* — reference‑free MCR‑ALS (`D = C·Sᵀ`).
10. Uzunbajakava N, Lenferink A, Kraan Y, et al. *Nonresonant Confocal Raman Imaging of DNA and Protein
    Distribution in Apoptotic Cells.* Biophys J 84(6) (2003) 3968–3981. doi:10.1016/S0006-3495(03)75124-8.
    *[verified: PMC1302978; high]* — **historical anchor; SVD + band imaging, NOT NNLS — do not mis‑cite.**
11. Samuel AZ, Miyaoka R, Ando M, Gaebler A, Thiele C, Takeyama H. *Molecular profiling of lipid droplets
    inside HuH7 cells with Raman micro‑spectroscopy.* Commun Biol 3 (2020) 372.
    doi:10.1038/s42003-020-1100-4. *[verified: Crossref; metadata high, exact unmixing algorithm
    to‑confirm]* — **HuH7 (Herb's line) precedent.**

**Lineshape physics (the two‑widths argument)**
12. Tagliaferro A, Rovere M, Padovano E, Bartoli M, Giorcelli M. *Introducing the Novel Mixed
    Gaussian‑Lorentzian Lineshape…* Nanomaterials 10(9) (2020) 1748. doi:10.3390/nano10091748.
    *[verified: PMC7558824; high]*
13. Yuan X, Mayanovic RA. *An Empirical Study on Raman Peak Fitting and Its Application to Raman
    Quantitative Research.* Appl Spectrosc 71(10) (2017) 2325–2338. doi:10.1177/0003702817721527.
    *[verified: SAGE landing page; high]*

**Physics‑informed / interpretable Raman DL (complementary, deferred)**
14. Chin C‑L, Chang C‑E, Chao L. *Interpretable Multiscale CNN for Classification and Feature
    Visualization of Weak Raman Spectra of Biomolecules at Cell Membranes.* ACS Sensors 10(4) (2025)
    2652–2666. doi:10.1021/acssensors.4c03260. *[verified: PMC12038881; high]* — saliency ↔ assignments.
15. Chen X, Wang Z, Li Y, Li L, Sun B, Liang P. *PAQC: … physics‑aware and deep feature fusion.* The
    Innovation Informatics 2(1) (2026) 100028. doi:10.59717/j.xinn-inform.2026.100028. *[verified:
    publisher page, abstract‑level; medium — very recent]* — peak‑attention prior.
16. Venkataramanan A, Vemuri SK, Chalain Valapil AA, Denzler J. *Uncertainty‑aware Physics‑informed
    Neural Networks for Robust CARS‑to‑Raman Signal Reconstruction.* arXiv:2511.13185 (2025).
    *[verified: arXiv; medium — preprint, CARS task]* — physics‑in‑the‑loss pattern.
