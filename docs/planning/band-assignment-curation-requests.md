# Band-assignment asset — open curation requests

**Status:** two rows requested, **NOT written**, because they cannot be sourced without the cited
reviews. One related question **answered and closed**. Date: 2026-07-21.

The asset (`src/raman/analysis/chem_priors/band_assignments.json`) states its own curation rule:

> *"Every row traces to one of the cited peer-reviewed assignment reviews. Only well-established,
> non-controversial bands are included; **where a source did not clearly list a value, the row was
> omitted rather than invented.**"*

That rule is why the two rows below are blank where they are blank.

---

## Request 1 — ~811 cm⁻¹, O-P-O phosphodiester stretch, RNA A-form backbone

**Why it matters.** This is the canonical RNA-vs-DNA backbone marker and the single most informative band
for the Ask tab's Nuclear-vs-Cytoplasm template. **The gap is confirmed:** 811 cm⁻¹ sits 15 cm⁻¹ below the
nearest covered edge (row 830, `lo=826`) and 19 cm⁻¹ above row 785's `hi=792`. A genuine RNA-backbone
effect therefore renders as *"No curated assignment covers this spectral region"* in the interpretation
block — reading as *unremarkable* when it is in fact *unannotated*.

**What is independently confirmed** (primary literature, NOT the asset's registry — see the blocker):
the band is real, well established, and reported across roughly **807–814 cm⁻¹**:
- 813 cm⁻¹, "the key marker of the A conformation of double-stranded RNA" — Benevides et al. 1997,
  *Biophys J* (polarized Raman, oriented dsRNA fibers).
- 807 cm⁻¹ for the A-form symmetric O-P-O diester stretch (rising from ~787 in B-form) — Brown &
  Peticolas 1975, *Biopolymers* (normal-coordinate analysis).
- 811 cm⁻¹ C-O-P-O-C stretch in a group II intron domain — Chen et al. 2010, *Biochemistry*.

**Row to write once verified:**
```json
{ "center_cm1": ___,  "lo_cm1": ___,  "hi_cm1": ___,
  "biomolecule": "nucleic acid (RNA backbone)",
  "mode": "O-P-O phosphodiester symmetric stretch (A-form)",
  "source": "___",  "source_confidence": "extended",  "n_sources": ___ }
```

---

## Request 2 — ~2960 cm⁻¹, CH₃ asymmetric stretch, protein

**Why it matters.** The CH-stretch region currently ships 2850 (lipid), 2882 (lipid), 2935
(protein; also lipid) and 3010 (lipid) — **four of five contributors lipid-led**. That biases the
protein/lipid CH readout, which `chem_priors/band_scores.py::lipid_protein_ratio` computes and which is a
headline number for both live/dead and nuclear-vs-cytoplasm.

**Row to write once verified:**
```json
{ "center_cm1": ___,  "lo_cm1": ___,  "hi_cm1": ___,
  "biomolecule": "protein",
  "mode": "CH3 asymmetric stretch",
  "source": "___",  "source_confidence": "___",  "n_sources": ___ }
```

---

## The blocker, stated precisely

`lo_cm1..hi_cm1` is defined by the asset as **the cross-study reporting spread of the CENTRE across the
four cited reviews** — Movasaghi 2007, Talari 2015, De Gelder 2007, Czamara 2015 — not a plausible window
and not a spread taken from other papers. Those four are review compilations whose band tables are not in
this repository and were not available.

Writing a number sourced from the primary literature above while attributing it to a review that was never
read would fabricate provenance **inside an artifact that carries a SHA-256 fingerprint precisely so that
silent edits are catchable**. The band positions are not in doubt; the *provenance* is what cannot be
supplied.

**To close this, someone with the reviews open needs to record, per row:** the centre each review lists,
which reviews list it at all (→ `n_sources`), and the min/max of those centres (→ `lo`/`hi`). Note the
asset's existing caveat that Movasaghi 2007 and Talari 2015 share senior authorship and a common lineage,
so `n_sources ≥ 2` resting on both is weaker corroboration than two independent reviews.

### After editing — required, or every load raises
1. Re-stamp the content fingerprint with `chem_priors.band_assignments.compute_fingerprint` and write it
   into `"fingerprint"`; `load_band_assignment_asset` verifies it.
2. Re-run `python -m pytest src/raman/analysis -q`.
3. **Adding the 2960 protein row changes a shipped ML feature.** `band_scores.score_matrix` builds its
   membership kernels from this table and `lipid_protein_ratio` consumes the result, so the score
   representation moves. Check `test_band_scores.py`, and regenerate any saved score artifacts rather
   than mixing representations across a model's training and inference.

---

## Closed — the 1127/1128 and 850/853 near-duplicates: **do not merge**

Examined; they are **not duplicates**. Each pair carries a different biomolecule attribution *and* a
different source:

| Rows | Row A | Row B |
|---|---|---|
| 1127 / 1128 | **Movasaghi 2007** — protein (C-N); also lipid (C-C trans) | **Czamara 2015** — lipid, skeletal C-C trans |
| 850 / 853 | **Movasaghi 2007** — carbohydrate (glycogen); also tyrosine | **Talari 2015** — protein (tyrosine), Fermi doublet high |

Merging 1127/1128 would delete Movasaghi's **protein C-N** attribution; merging 850/853 would delete the
**glycogen** attribution. Both losses run directly against the readouts these bands feed (protein/lipid
discrimination, and carbohydrate presence). The asset's own caveat also prescribes the current form:

> *"Overlap is real and preserved: a wavenumber region may report several biomolecules. Overlaps appear
> either as one row whose 'biomolecule' names multiple contributors, or as several rows over the same
> region."*

**The reviewer's underlying complaint is real but it is a DISPLAY problem, not a data problem** — two
near-identical lines in the interpretation block are noise to read. The fix belongs in the interpretation
panel (group co-located rows under one band heading, list the differing attributions and sources beneath),
not in the curated table. No data change.
