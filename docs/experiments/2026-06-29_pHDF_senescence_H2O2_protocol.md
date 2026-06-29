# Single-cell Raman senescence experiment — pHDF + H₂O₂ (Plate 1)

**Date planned:** 2026-06-29 · **Cells:** primary human dermal fibroblasts (pHDF), passage 4 · **Substrate:** 10 × 10 mm glass coverslip in each well of one 24-well plate.

**Purpose (two goals at once):**
1. **Test the RM-ML platform end-to-end** — separately-acquired fluorescence + brightfield → register to the WITec Raman stage → segment → target cells → gate by fluorescence → export per-cell spectra.
2. **Build the first ML training set** — single-cell Raman spectra with trustworthy senescence labels, structured so it can be split for honest model evaluation later.

> **How to read this doc:** anything in **[FILL IN: …]** needs your wet-lab/instrument-specific value (stain concentrations, incubation times, Raman power, etc.) — I deliberately did not invent those. Everything else (design, dilutions, gating) is ready to run.

---

## 1. Design at a glance

One 24-well plate. **Dose by row, harvest by half.**

- **Rows = H₂O₂ dose:** A = 0 (Control), B = 50, C = 100, D = 200 µM.
- **Left half (columns 1–3) = harvested Day 3.** **Right half (columns 4–6) = harvested Day 5.**
- **Within each half:** col 1/4 = **Unstained**, col 2/5 = **Senescence**, col 3/6 = **Live/Dead**.

| dose \ well | 1 — Unstained (D3) | 2 — Senescence (D3) | 3 — Live/Dead (D3) | 4 — Unstained (D5) | 5 — Senescence (D5) | 6 — Live/Dead (D5) |
|---|---|---|---|---|---|---|
| **A · 0 µM** | A1 | A2 | A3 | A4 | A5 | A6 |
| **B · 50 µM** | B1 | B2 | B3 | B4 | B5 | B6 |
| **C · 100 µM** | C1 | C2 | C3 | C4 | C5 | C6 |
| **D · 200 µM** | D1 | D2 | D3 | D4 | D5 | D6 |

**One coverslip per (dose × stain × day) — 24 total, no replicate within the plate.** See §9 for why you repeat the whole plate on a second day.

### What each arm is for (every control isolates ONE confound)
| Arm | Role |
|---|---|
| **Untreated (row A) vs. treated** | the senescence-induction effect (the biology). |
| **Unstained** (cols 1/4) | clean Raman with no dye contribution + the stain-artifact baseline. |
| **Senescence** (cols 2/5) | the **per-cell senescence label** (the ML ground truth). |
| **Live/Dead** (cols 3/6) | the death fraction per condition — H₂O₂ both *senesces* and *kills*, and they must not be confused. |
| **Dose gradient (0→200)** | graded labels + a dose-response. |
| **Day 3 vs Day 5** | senescence onset/trajectory. |

> **All stains are blue → one stain per coverslip.** You cannot co-stain senescence + Live/Dead on the same cell, so the senescence-labeled coverslips have **no per-cell viability**. Handle dead cells via §8 (sub-lethal dose + the Live/Dead coverslips + brightfield/purity exclusion).

---

## 2. Materials checklist

- [ ] 24-well plate, pHDF P4 already seeded (50,000 cells/well) on 10 × 10 mm coverslips, ~1.5 mL complete DMEM/well (10% FBS, 1% pen-strep).
- [ ] **30% H₂O₂ stock** (≈9.8 M — confirm on bottle).
- [ ] Complete DMEM (same lot) for dilutions + a few mL spare.
- [ ] Stains (one blue at a time): **Senescence stain** [FILL IN: which — e.g. SA-β-gal fluorogenic], **Hoechst**, **MitoView Blue**, **fixable blue Live/Dead**. *(Only Senescence + Live/Dead are used on Plate 1; Hoechst/MitoView are held for a later plate.)*
- [ ] **2% PFA** (freshly made or aliquoted).
- [ ] PBS, pipettes (P10/P20, P1000), 15 mL tubes, gloves.
- [ ] WITec Raman (532 nm), [FILL IN: objective — config has 20×/0.5], coverslip holder.

---

## 3. H₂O₂ dilution — step by step (the easy version)

### The one principle
Each well ends at **1.5 mL** = **1.0 mL residual + 0.5 mL spike**. Adding 0.5 mL into 1.5 mL is a **3× dilution**, so **every spike is 3× its target final concentration**:

| Final in the well | The 0.5 mL spike you add must be |
|---|---|
| 0 µM | plain media |
| 50 µM | **150 µM** |
| 100 µM | **300 µM** |
| 200 µM | **600 µM** |

### Stock
**30% H₂O₂ ≈ 9.8 M (~10 M).** *(Confirm the molarity on your bottle/CoA; if it differs, scale.)* You can't pipette straight from this to ~hundreds of µM (it would be a sub-µL transfer), so use one working stock.

### Step 1 — make a 10 mM working stock (FRESH, on dosing day)
> **10 µL of 30% H₂O₂ → 10 mL of media. Mix.**  ≈ **10 mM**.
*(10 µL assumes ~10 M; for exactly 9.8 M use 10.2 µL. The ~2% is negligible — your media scavenges more than that, see §3 note.)*

### Step 2 — make the three spikes from the 10 mM working stock
Each dose row = 6 wells × 0.5 mL = **3 mL needed**; make **4 mL** for pipetting margin.

| Spike (→ final) | 10 mM working stock | + media | = total |
|---|---|---|---|
| **150 µM** (→ 50 µM) | **60 µL** | 3.94 mL | 4 mL |
| **300 µM** (→ 100 µM) | **120 µL** | 3.88 mL | 4 mL |
| **600 µM** (→ 200 µM) | **240 µL** | 3.76 mL | 4 mL |
| control | — | 4 mL | 4 mL plain media |

### Step 3 — dose the plate (Day 0)
1. For **every** well: aspirate media down to **1.0 mL** (you're starting from ~1.5 mL, so remove ~0.5 mL).
2. Add **0.5 mL** of the matching spike — **the whole row gets the same spike** (both the Day-3 and Day-5 halves):
   - Row A → 0.5 mL plain media
   - Row B → 0.5 mL of the 150 µM spike
   - Row C → 0.5 mL of the 300 µM spike
   - Row D → 0.5 mL of the 600 µM spike
3. Return to the incubator. **This is "add once" — no re-dosing, no media change** until harvest.

**Sanity check:** 600 µM × 0.5 mL ÷ 1.5 mL = **200 µM** ✓ · 300 × 0.5/1.5 = **100** ✓ · 150 × 0.5/1.5 = **50** ✓.

### ⚠️ Notes that matter
- **Effective dose < nominal.** FBS catalase + any sodium pyruvate in your DMEM consume H₂O₂ within ~an hour, so day-5 senescence is driven by the **initial pulse**, not a sustained 50–200 µM. That's a legitimate acute-SIPS design — just expect to need the higher end, and **validate the doses in Phase 0** (§4). If you ever want a *defined* dose, do the pulse in serum-free / pyruvate-free media or HBSS, then wash back to complete media.
- **Make the working stock + spikes fresh, use within the hour, keep cold/dark.** H₂O₂ working dilutions decay quickly.
- **Gloves** — 30% H₂O₂ is corrosive.
- **5 days, no media change**: watch the control + low-dose wells for media exhaustion/acidification (yellowing) by Day 5 — that would be a confound of its own.

---

## 4. Phase 0 — dose-find pilot (do this FIRST, separate from the plate)

H₂O₂ senescence has a narrow window (too low = nothing, too high = death). Confirm 50–200 µM actually senesces **in your media/chronic setup** before committing the Raman plate.

- [ ] In a spare multiwell plate (no Raman needed), dose pHDFs at **0, 50, 100, 200, 400 µM** (same 3× spike logic).
- [ ] At ~Day 5, read out **viability (Live/Dead)** + **senescence stain**.
- [ ] **Pick / confirm** the sub-lethal senescence-inducing range. If 200 µM barely senesces in complete media, bump the plate's High dose; if 200 µM is mostly killing, lower it.

*(Optional add-ons, a few coverslips through Raman: **fixed vs. unfixed** to fingerprint the 2% PFA spectral shift, and **unstained vs. each stain** to measure the dye's Raman contribution at 532 nm.)*

---

## 5. Timeline

| Day | Action |
|---|---|
| **Day −1** | (done) seed 50k pHDF P4/well on coverslips. |
| **Day 0** | Dose per §3. Record exact time. |
| **Day 3** | Harvest the **LEFT half (cols 1–3)** — 12 coverslips. Process per §6. |
| **Day 5** | Harvest the **RIGHT half (cols 4–6)** — 12 coverslips. Process per §6. |

---

## 6. Harvest → stain → fix → image (per coverslip)

**Order matters: these are live-cell stains, so stain while alive, THEN fix.**

For each coverslip at its harvest day:
1. **Stain (live cells)** with that column's assigned stain at [FILL IN: concentration + incubation per datasheet]. **Unstained coverslips skip this step.**
   - *Senescence stain:* [FILL IN — some SA-β-gal substrates need a bafilomycin/chloroquine pre-step for specificity].
   - *Live/Dead:* the fixable dye stains based on membrane integrity in live cells.
2. **Wash** (PBS).
3. **Fix: 2% PFA**, [FILL IN: ~10–15 min RT — confirm], then wash to PBS.
4. **Mount / keep in PBS** for imaging (note coverslip orientation — an asymmetric corner mark helps registration).
5. **Image fluorescence + brightfield** (the single blue channel + BF) — these become the FL/BF inputs to the platform.
6. **Raman acquisition** (§7).

Label every coverslip with **dose · stain · day** (e.g., `D200_Sen_d5`).

---

## 7. Raman acquisition (WITec)

- Laser **532 nm**; objective **[FILL IN: 20×/0.5 per config]**; power **[FILL IN]**; integration time **[FILL IN]**; map step size **[FILL IN]** (for organelle-scale detail, ≤ ~0.6 µm; for whole-cell averaging, coarser is fine).
- Acquire over the targeted cells (the platform exports the target list — §8).
- Keep settings **identical across all coverslips** so spectra are comparable.

---

## 8. Platform run (RM-ML) — per coverslip

1. **Targeting Setup:** load the brightfield TIFF → load the fluorescence TIFF → **click the 4 grid corners** + enter stage coordinates → check the **fit-accuracy RMS** is green.
2. **Segment cells** (Cellpose) on the brightfield.
3. **Generate the WITec target list** (cell centroids + background/blank points) and acquire Raman (§7).
4. **Explore tab — gate** on the area × fluorescence dot plot:
   - **Senescence coverslips:** threshold the senescence-stain intensity → **senescent (high)** vs **non-senescent (low)**. Senescent fibroblasts are also enlarged, so high-area + high-signal cluster together.
   - **Live/Dead coverslips:** threshold viability → record the **dead fraction** for that dose/day.
5. **Export** the per-cell spectra + labels.

### Defining the classes (write these down = reproducible)
- **Senescent** = senescence-FL **above threshold** [FILL IN: threshold/percentile] **AND** single-cell-pure (purity ≥ [FILL IN]) **AND** not morphologically dead (BF).
- **Non-senescent** = senescence-FL **below threshold**, alive.
- **Dead** = excluded — estimated from the matched Live/Dead coverslip + obvious BF morphology (detached/blebbed/shrunken). Because senescence and viability are on separate coverslips, dead cells are removed by **(a) sub-lethal dose, (b) BF morphology, (c) the platform's single-cell-purity/quality gate** — not by a per-cell viability stain.

---

## 9. ML dataset notes

- **Features:** per-cell Raman spectra (from the Senescence + Unstained coverslips).
- **Labels:** per-cell senescence class from the Senescence coverslips (§8). The Unstained coverslips give clean Raman with condition-level labels (dose/day) and let you test whether a classifier trained on stained data transfers to unstained.
- **Split train/test by COVERSLIP / biological replicate — never by random cell** (cells on one coverslip are correlated → leakage → inflated accuracy).
- **Confounders to log as covariates:** dose, day, plate/replicate, well position, passage, and **cell density** (untreated cells proliferate → dense; senescent cells arrest → sparse, so density correlates with the label — a model can cheat on it).

---

## 10. The second biological replicate (required for an honest ML test)

This plate = **one** biological replicate (one seeding/day). With one coverslip per condition, you cannot hold out a coverslip *within* the plate. So:

- [ ] **Repeat the entire plate on a separate day** (fresh seeding, same P4 if possible).
- [ ] Use **Replicate-day 2 as the held-out test set**; train on Replicate-day 1. This is the honest evaluation.
- [ ] The second plate is also where **Day 3/Day 10 timepoints** or **Hoechst/MitoView** can be added if you want them later.

---

## Quick-reference card

**Dilution (fresh, day 0):** 10 µL 30% H₂O₂ → 10 mL media = 10 mM stock. Then per 4 mL spike: **50 µM→60 µL**, **100 µM→120 µL**, **200 µM→240 µL** of the 10 mM stock + media to 4 mL. **Dose:** aspirate well to 1.0 mL, add 0.5 mL spike (row A = plain media).

**Harvest:** Day 3 = left columns 1–3, Day 5 = right columns 4–6. Stain live → wash → 2% PFA → image FL+BF → Raman.

**Labels:** Senescence coverslips → senescent/non-senescent gate; Live/Dead coverslips → dead fraction. Split test by replicate-day.
