# Band-assignment asset — curation requests

**Status:** both open requests **RESOLVED** on 2026-07-21. Request 1 (~811 cm⁻¹ RNA backbone) was
**WRITTEN**; request 2 (~2960 cm⁻¹ protein CH₃) was **DECLINED** and must not be written as specified.
One related question was answered and closed earlier (1127/1128 and 850/853 — see the bottom).

The asset (`src/raman/analysis/chem_priors/band_assignments.json`) states its own curation rule:

> *"Every row traces to one of the cited peer-reviewed assignment reviews. Only well-established,
> non-controversial bands are included; **where a source did not clearly list a value, the row was
> omitted rather than invented.**"*

That rule previously blocked both rows, because `lo..hi` was defined as the reporting spread across the
**four cited review compilations**, and those reviews are paywalled and were never read.

---

## The policy change that unblocked request 1

The operator lifted the registry restriction: a row **may now cite any peer-reviewed paper directly**,
preferably more than one, "provided the data makes sense", with the explicit instruction not to accept
"non-rigorous data or data that isn't actually useful."

That does **not** loosen the bar — it moves it. Criterion **B** (measurement beats compilation) now
*favours* primary papers, but criterion **A** (measurement modality must transfer to unpolarized
confocal Raman of single fixed cells at 532 nm) becomes the binding constraint, because primary papers
come in modalities that a review's flat band table hides.

### Evidence tiers now recorded in the asset itself

Each registry entry carries `source_kind`, `modality` and `evidence_tier` so a future reader can
re-apply criterion A without re-reading the papers:

| Tier | What it is | Standing |
|---|---|---|
| **tier-1** | unpolarized (confocal) Raman of cells or tissue | the application itself; can warrant a row |
| **tier-2** | unpolarized bulk/solution Raman of the isolated biomolecule | position transfers; can warrant a row |
| **tier-3** | polarized Raman of oriented samples, resonance/UVRR, SERS, computation | **corroboration only, never a warrant** |

### How `n_sources` treats the two source kinds (the provenance decision)

`n_sources` now counts **independent source lineages that report the band at a centre inside the row's
`lo..hi`**. Both reviews and primary papers may be counted; a primary measurement **outranks** a
compilation that merely lists the same band. But:

- only **measurement-grade (tier-1/tier-2)** sources increment the count;
- **tier-3 sources never** increment it, never set `lo`/`hi`, and are never a row's primary `source` —
  they stay in the registry so the exclusion is auditable;
- **shared authorship is not independence** (the pre-existing Movasaghi 2007 / Talari 2015 caveat).

This is written into `provenance_caveats` so it travels with the asset, and is guarded by
`test_provenance_caveats_document_how_n_sources_treats_primary_papers` and
`test_tier3_sources_are_registered_but_excluded_from_n_sources`.

**Known limitation, now stated in the asset:** the SHA-256 `fingerprint` covers the **assignment rows
only**. Edits to the registry, the caveats or the description are *not* hashed, so a provenance change
is caught by review and by the unit tests, not by the hash.

---

## Request 1 — ~811 cm⁻¹ O-P-O phosphodiester stretch, RNA A-form backbone → **WRITTEN**

```json
{ "center_cm1": 811, "lo_cm1": 811, "hi_cm1": 813,
  "biomolecule": "nucleic acid (RNA backbone)",
  "mode": "O-P-O phosphodiester symmetric stretch (A-form helix / C3'-endo ribose); reads as RNA in a cell only because cellular DNA is B-form",
  "source": "Chan 2009", "source_confidence": "extended", "n_sources": 6 }
```

### Sources, with the modality of every one

All citations, DOIs, journals, volumes, pages and titles below were **independently confirmed against
PubMed** during this pass (they are not taken on trust from the upstream evidence pass).

**Tier 1 — unpolarized confocal Raman of cells**

| Source | Modality | Reported centre |
|---|---|---|
| Chan 2009, *Anal Chem* 81(4):1324-31, PMID 19152312 | unpolarized confocal micro-Raman, 785 nm, **live** single human cells | **811** |
| Ilin 2015, *Anal Chem* 87(22):11317-24, PMID 26496164 | unpolarized confocal micro-Raman, 785 nm, **fixed** single cells | **811** |
| Samuel 2022, *Commun Biol* 5:1383, PMID 36528668 | unpolarized confocal Raman, **532 nm**, **PFA-fixed** human cells; MCR-ALS-resolved | **813** |
| Nowakowska 2025, *Anal Chem* 97(30):16374-82, PMID 40719438 | unpolarized confocal Raman, **WITec alpha300, 532 nm**, live human cells | **window 810–820, no centre** |

**Tier 2 — unpolarized Raman of the isolated / natively assembled biomolecule**

| Source | Modality | Reported centre |
|---|---|---|
| Hobro 2007, *Nucleic Acids Res* 35(4):1169-77, PMID 17264119 | unpolarized Raman (sum of circular components), 533 nm, RNA oligos in buffer | **813** |
| Chen 2010, *Biochemistry* 49(16):3427-35, PMID 20225830 | unpolarized isotope-edited Raman **difference**, solution RNA | **811** (abstract-confirmed) / 812 |
| Ruokola 2014, *J Virol* 88(15):8504-13, PMID 24850734 | unpolarized backscattering Raman, 532 nm, intact echovirus-1 particles | **811** |

**Tier 3 — registered, corroborating, deliberately NOT counted and NOT used to set the range**

- **Benevides 1997**, *Biophys J* 72(6):2748-62, PMID 9168049 — **polarized** Raman, **oriented dsRNA
  fibers**, 514.5 nm. Its abstract confirms 813 cm⁻¹ as "the key marker of the A conformation of
  double-stranded RNA". This establishes the mode exists and what it is, but a polarized centre on an
  oriented fiber may be a tensor component rather than an unpolarized peak maximum.
- **Brown & Peticolas 1975**, *Biopolymers* 14(6):1259-71, PMID 1164547 — normal-coordinate
  **calculation**. Commonly cited for ~807 cm⁻¹.

### Gate, criterion by criterion

- **A. Modality — PASSES.** Four tier-1 sources (two at 532 nm, one on a WITec, one on fixed cells) and
  three tier-2. The row does not rest on the polarized-fiber or computational sources.
- **B. Measurement beats compilation — PASSES**, and is the reason the row exists at all. **De Gelder
  2007 is now recorded as structurally incapable of sourcing it**: its nucleic-acid set is
  bases/nucleosides/nucleotides, and a *polymer* phosphodiester backbone mode does not exist in a
  monomer spectrum. That is a permanent exclusion, not a "not yet read" one.
- **C. Independence — PASSES.** Six distinct lineages: LLNL/UC Davis, Illinois, Waseda,
  Manchester/Emory, Case Western, Jyväskylä. No shared senior authorship. → `n_sources = 6`.
- **D. Position only — respected.** Centres only; no intensity claim entered the table.
- **E. Discriminating power — PASSES.** This is the canonical RNA-vs-DNA backbone marker and the single
  most informative band for the Ask tab's nucleus-vs-cytoplasm template. It is nucleic-acid-**specific**
  (one class), so unlike the 2960 candidate it genuinely feeds an axis.
- **F. Contested assignment — PASSES.** No source disputes *which mode* this is; every one calls it the
  O-P-O/phosphodiester symmetric stretch and the A-form marker. The 811–813 spread is spread in a
  *centre*, which is exactly what `lo..hi` encodes.
- **G. Gap value — PASSES.** 811 sat in the uncovered 792–826 window, so a real RNA-backbone effect
  rendered as *"No curated assignment covers this spectral region"* — unremarkable when it was in fact
  unannotated. Guarded by `test_rna_backbone_row_sits_in_the_previously_uncovered_785_to_830_gap`.

### Two corrections to the original request

1. **The A/B confusability premise in the old draft was wrong.** It said DNA B-form reports this band at
   787–792 and that row 785 covers it. It does not: the B-form counterpart of *this same* phosphodiester
   symmetric stretch is at **~835 cm⁻¹** (Samuel 2022 uses 835 for DNA). The ~785–788 DNA band is
   cytosine/thymine ring breathing, which is how row 785 is already worded — **row 785 is fine as
   written.** The real A/B split is 811 vs 835, ~24 cm⁻¹, not 811 vs 787.
2. **The row is a CONFORMATION marker, not a chemical-identity marker.** It reads as "RNA" only because
   cellular DNA is B-form — which Samuel 2022 verified directly in three human cell lines. That
   condition is written into the `mode` string rather than left implicit, because the nucleus-vs-cytoplasm
   template is precisely where a reader would otherwise treat it as "RNA" unconditionally. A documented
   residual risk: a B→A-like DNA transition on **dehydration** is reported in the FTIR/SHG literature;
   no Raman-in-cells demonstration was read, so this is flagged, not cited.

### Why `lo..hi` is 811..813 and not wider

The rule applied — fixed **before** measuring any consequence — is: **only point centre estimates set
`lo`/`hi`, and tier-3 sources may never set them.** The six measurement-grade centres are 811, 811, 811,
812, 813, 813 → `lo=811`, `hi=813`. Centre `811` is the modal value and is what **both** tier-1 sources
that read the band directly off unmixed single-cell spectra report (Chan 2009, Ilin 2015) — the reading
condition this app reproduces.

Two candidate wideners were considered and **rejected**:

- **Nowakowska 2025's 810–820** — a 10 cm⁻¹ *window*, not a centre estimate. Taking only its lower edge
  would be cherry-picking; taking the whole window would let one source set a bound no other source
  reaches.
- **Brown & Peticolas 1975's ~807** — tier-3 computation, and its 807 value **could not be independently
  confirmed** (PubMed carries no abstract for it and the full text was not read).

**This choice costs the ML feature and was made anyway.** `sigma = (hi-lo)/4 = 0.5 cm⁻¹` is below the
app's ~4.09 cm⁻¹ grid spacing, so the then point-sampled kernel captured only ~12% of the row's nominal
peak. A wider range would have been numerically friendlier; it would also have been invented. ⚠ RESOLVED
2026-07-21: the kernel is now bin-integrated and unit-mass per row, so this undersampling is gone, and
`test_narrow_range_rows_are_undersampled_by_the_point_sampled_kernel` was DELETED with its premise.

### Measured effect on `band_scores` (the shipped ML feature)

Grid: the app's cropped analysis grid, `linspace(370, 3100, 668)`. ⚠ Measured under the PRE-2026-07-21 point-sampled kernel: the ABSOLUTE mass and overlap figures below are superseded (protein/lipid overlap is now 0.1089, not 0.251102, and is grid-independent). The before/after DELTA this table exists to show is unaffected.

| Quantity | Before (40 rows) | After (41 rows) |
|---|---|---|
| class-specific band counts (protein/lipid/nucleic) | 14 / 9 / **7** | 14 / 9 / **8** |
| nucleic-acid kernel mass | 12.0935 | **12.1512** (+0.48%) |
| overlap protein/lipid | 0.251102 | 0.251102 (**unchanged**) |
| overlap protein/nucleic | 0.000027 | 0.000027 (**unchanged**) |
| overlap lipid/nucleic | 0.003001 | 0.003000 |
| protein & lipid per-cell scores | — | **bit-identical** |
| `lipid_protein_ratio` | — | **bit-identical** |
| nucleic-acid per-cell score | — | median relative change **0.12%**, max abs delta 0.0141 |

The row is nucleic-acid-**specific**, so `specific_bands()` routes it to that axis alone and the
protein/lipid axes cannot move. Guarded by `test_rna_backbone_row_moves_only_the_nucleic_acid_axis`.

> **Saved score artifacts must be REGENERATED, not mixed.** The nucleic-acid axis is a different
> representation after this change. Any stored band-score CSV/array, and any model trained on the
> nucleic-acid score, must be recomputed from the 41-row table; a model trained on the 40-row
> representation and applied to the 41-row one is a silent train/inference skew. The protein, lipid and
> ratio columns are unaffected and may be carried over.

---

## Request 2 — ~2960 cm⁻¹, CH₃ asymmetric stretch, protein → **DECLINED**

**A declined row is a real outcome. This one is recorded rather than written.** It fails two criteria,
and the underlying complaint that motivated it turns out to point at a different defect.

### Where it passes

- **A. Modality — passes.** ≥4 tier-1 unpolarized cell/tissue sources, two at 532 nm (Rau 2016
  *Sci Rep* 6:35117; Lasalvia 2019 *Sensors* 19:2418; Delfino 2019 *Sensors* 19:3971; Huang 2015
  *Biomed Opt Express* 6:2766; Walter 2025 *Anal Chem*; Lelliott 2023 *Sci Rep* 13).
- **B/C/D — pass.** All measurements, ~4 independent lineages (the two Italian micro-Raman groups
  co-publish and are one lineage, not two).
- **G. Gap value — passes, and is the one real argument for it.** Verified against the shipped table:
  CH-region coverage is [2840,2860], [2870,2900], [2920,2945], [3000,3020], leaving a **55 cm⁻¹ hole at
  2945–3000**.

### Where it fails

**E. Discriminating power — FAILS, for two independent reasons.**

- *Science:* **every** tier-1 source that attributes this band says **protein *and* lipid** (Lasalvia:
  "proteins and lipids"; Delfino: "cellular proteins and lipids", explicitly a **shoulder**; Huang: both;
  Rau: no biomolecule at all). Walter 2025 is the only protein-only attribution found, and its *same
  table* also lists 2960–2970 as "nucleic acids, proteins, carbohydrates". The asset already ships
  **2935 as "protein; also lipid"** and **1450 as "protein and lipid"** — a truthful 2960 row restates
  2935 and changes no reader's decision.
- *Software (measured on the real table, not asserted):* `band_scores.specific_bands()` admits only
  single-class rows.

  Re-measured during this pass on the shipped table, with the hypothetical row at `lo 2955, hi 2970`
  (the upstream evidence pass quoted 7.0 % / 13.1 % and overlaps 0.2466 / 0.2344; those do not
  reproduce, because the share depends on the `lo`/`hi` assumed for the hypothetical row, which was
  not stated there — the baseline row and the dual-class result reproduce exactly):

  | variant | protein axis CH-stretch mass share | protein/lipid kernel overlap (pre-2026-07-21 kernel; the current-asset baseline is now 0.1089, not 0.2511 — compare variants, not absolutes) |
  |---|---|---|
  | current asset | 0.0 % | 0.2511 |
  | 2960 as `"protein and lipid"` (the label the literature supports) | 0.0 % | **0.2511 — bit-identical** |
  | 2960 as `"protein"`, extended | 5.3 % | 0.2477 |
  | 2960 as `"protein"`, core | 10.1 % | 0.2383 |

  **The honest label is inert; the only label that moves the ratio is the one the literature does not
  support.** There is no third option.

**F. Contested ASSIGNMENT — FAILS.** Reported centres for "CH₃ asymmetric stretch" in unpolarized
cell/tissue Raman scatter across **2960 / 2965 / 2970 / 2980 / 3029**; Huang 2015 puts a **CH₂** Fermi
component at 2954 in the same window; and Šebek 2011 (*PCCP* 13:12724) argues from measurement plus
computation that 2940–2984 is **CH₂**-asymmetric territory, disputing the conventional CH₃-asym
assignment outright. That is disagreement about **which mode**, not spread in a centre — criterion F
says this needs the disagreement visible or no row, and made visible it would be a row that asserts
nothing.

### If only the display gap is ever to be closed

The defensible row would be `biomolecule: "protein and lipid"` (the 1450 phrasing), `mode: "CH3
asymmetric stretch"`, centre 2960, `lo 2955`, `hi 2970`, `extended`, sourced to a tier-1 measurement.
Being dual-class it is **inert in `band_scores` by construction** (measured above) — it would change the
fingerprint and the display only. Not recommended now: it restates 2935, and if the complaint is that
2945–3000 reads as "unremarkable" when it is "unannotated", that is the **same display-vs-data
distinction already closed** for the 1127/1128 and 850/853 pairs — fix the interpretation wording, not
the curated table.

### The real defect this request was pointing at

The original premise ("four of five CH contributors are lipid-led") **understates** it. Measured on the
app's cropped grid:

- **lipid axis: 42.0 % of its kernel mass sits above 2700 cm⁻¹** (2850, 2882, 3010)
- **protein axis: 0.0 %** — all 14 protein-specific rows are fingerprint-region
- 2935, the one CH row naming protein, is dual-class and therefore feeds **neither** axis

So `lipid_protein_ratio` divides a score that is ~40 % CH-stretch-envelope intensity by one that is
100 % fingerprint intensity. The CH-stretch envelope is several times more intense than the fingerprint
*and* is the region most sensitive to focus, photobleaching and per-cell normalisation — so the
published ratio is partly "CH-stretch envelope ÷ fingerprint envelope", varying cell-to-cell for
non-compositional reasons. **This bias is live now in the live/dead and nucleus-vs-cytoplasm readouts,
independent of the 2960 decision.** Adding a protein 2960 row reaches at most 5–10 % (measured above)
against lipid's 42 % — it does not fix the asymmetry, it hides it.

The fix belongs in how `lipid_protein_ratio` **selects** bands
(`src/raman/analysis/chem_priors/band_scores.py`). Defensible options: (a) restrict both axes to a
common region for the ratio; (b) compute and label it as a fingerprint ratio, leaving CH-stretch rows
for display; (c) region-normalise each axis before dividing. Any of these needs its own spec and
notebook entry, and **invalidates saved score artifacts**.

---

## Second defect found during this pass — kernel point-sampling

> **⚠ FIXED 2026-07-21/22 — this section describes the defect as it stood, not current behaviour.**
> The named fix ("integrate the kernel over each bin or normalise each row's mass") was taken, and
> both halves of it: `membership_kernel` now integrates the Gaussian over each measurement bin (an
> erf difference across `band_assignments.grid_bin_edges`) **and** normalises each row to unit mass
> before applying `kappa`, so a row's total contribution is exactly `kappa` on any grid. The
> characterization test named at the end of this section,
> `test_narrow_range_rows_are_undersampled_by_the_point_sampled_kernel`, was **deleted along with
> the behaviour it pinned** — do not go looking for it. The follow-on defect that fix exposed
> (`ScoreMatrix.overlap` was still computed from sampled columns, and bin integration made it
> grid-dependent) was fixed the next day by moving the cosine to the closed-form Gaussian overlap
> integral: protein↔lipid is now **0.1089**, exact and identical on every axis. See the 2026-07-21
> and 2026-07-22 entries in `RESEARCH_NOTEBOOK.md`.

`membership_kernel` samples the Gaussian **pointwise** on the measurement grid, so a row whose `sigma`
approaches the ~4.09 cm⁻¹ bin width is under-represented in `band_scores` by an amount that depends on
where the grid phase happens to fall. This is **pre-existing**, not introduced by the 811 row:

| row | sigma | sampled peak / nominal, as shipped | at the worst grid phase |
|---|---|---|---|
| 1004 (phenylalanine, `core`) | 1.5 | 0.96 (lucky phase) | **0.39** — a 2.4× swing |
| 811 (new, `extended`) | 0.5 | 0.12 | 0.0002 |

The 1004 row is a shipped, `core`, textbook-solid band already losing up to 61% of its weight depending
on grid alignment. The fix is to integrate the kernel over each bin or normalise each row's mass — not
to widen literature ranges to suit the grid. Pinned by
`test_narrow_range_rows_are_undersampled_by_the_point_sampled_kernel` so it cannot drift silently.

---

## Stale references left for their owners (not touched — outside this change's file ownership)

- `src/raman/analysis/group_stats_panel.py:242` and `src/raman/analysis/test_group_stats_panel.py:742`
  say "re-validates all **40** rows" — now 41.
- `src/raman/analysis/band_assignments_panel.py:623` comment "most of the **40** rows"; and its
  provenance footer says *"n counts corroborating **reviews**"*, which the two-source-kind rule
  supersedes. The footer now renders 13 registry entries on one wrapped line.

---

## Closed — the 1127/1128 and 850/853 near-duplicates: **do not merge**

Examined; they are **not duplicates**. Each pair carries a different biomolecule attribution *and* a
different source:

| Rows | Row A | Row B |
|---|---|---|
| 1127 / 1128 | **Movasaghi 2007** — protein (C-N); also lipid (C-C trans) | **Czamara 2015** — lipid, skeletal C-C trans |
| 850 / 853 | **Movasaghi 2007** — carbohydrate (glycogen); also tyrosine | **Talari 2015** — protein (tyrosine), Fermi doublet high |

Merging 1127/1128 would delete Movasaghi's **protein C-N** attribution; merging 850/853 would delete the
**glycogen** attribution. Both losses run directly against the readouts these bands feed. The asset's own
caveat prescribes the current form:

> *"Overlap is real and preserved: a wavenumber region may report several biomolecules. Overlaps appear
> either as one row whose 'biomolecule' names multiple contributors, or as several rows over the same
> region."*

**The reviewer's underlying complaint is real but it is a DISPLAY problem, not a data problem** — two
near-identical lines in the interpretation block are noise to read. The fix belongs in the interpretation
panel (group co-located rows under one band heading, list the differing attributions and sources
beneath), not in the curated table. No data change.

---

### After editing the asset — required, or every load raises

1. Re-stamp `"fingerprint"` with `chem_priors.band_assignments.compute_fingerprint`;
   `load_band_assignment_asset` verifies it. Current value:
   `7caa50633f61d1bf3b5e4e26dd19c3c5842c7e6feba246051de4612752838903` (41 rows).
2. Re-run `python -m pytest src/raman/analysis -q`.
3. Regenerate saved score artifacts rather than mixing representations across a model's training and
   inference.
