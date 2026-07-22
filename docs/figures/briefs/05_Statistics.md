# Statistics — 15 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F42 | KEEP | core | One question, one test: the decision map |
| F43 | KEEP | core | The null is built, not assumed — and it has a floor |
| F44 | KEEP | core | 668 simultaneous tests, two corrections, and why Benjamini-Hochberg is refused |
| F45 | KEEP | core | One cell, one vote: the within-cell paired design |
| F46 | KEEP | core | "Not significant" is not "the same": four verdicts from a CI and a margin |
| F47 | MERGE→F46 | core | The stain-artifact gate: is the model learning the stain? |
| F48 | KEEP | core | Co-primary raw and preprocessed arms, plus the variant intersection |
| F49 | MERGE→F78 | supporting | One seeded engine behind every claim — and a self-describing saved result |
| F50 | REFERENCE-SLIDE | supporting | Reading a finished result: the plot grammar and the matched effect size |
| F51 | MERGE→F65 | core | Null calibration: proving the test does not lie when there is nothing there |
| F52 | KEEP | supporting | Is it biology, or is it just cell size? |
| F53 | MERGE→F64 | core | Scoring well is not generalizing: cell-grouped vs batch-grouped validation |
| F54 | MERGE→F80 | core | The validation ladder: from hand-checked value to mutation proof |
| F55 | MERGE→F15 | deep | How many points per cell? The pre-registered accuracy-vs-N knee |
| G06 | KEEP | core | Is it chemistry, or is it the focus, the clock, the stage? |

---

> **COMPLEXITY FIX** — A full question-by-test routing matrix is a lookup table projected at 20 feet.
>
> *Fix:* On stage show four rows only - the four questions this thesis actually asks (two-group difference, within-cell paired, continuous correlation, equivalence) - each with one named test. The complete routing matrix becomes a reference-slide.

### F42 — One question, one test: the decision map

**Section:** Statistics · **Priority:** core · **Type:** decision tree / routing table: plain-language question → data shape → statistic → null construction → where it lives in the app

**Why this figure exists**
The audience arrives at the Statistics section holding one suspicious thought: *you had thousands of wavenumbers and a pile of cells, so how many tests did you try before this one worked?* This figure answers it before a single p-value appears, by showing that the platform has exactly five statistical questions and each is routed to one pre-committed test by the **shape** of the question — two groups, a continuous covariate, a within-cell pair, ordered timepoints — and by its **polarity**: "are they different?" versus "are they the same?". Without it, every later Statistics figure looks like a separately chosen method and a reviewer relitigates test selection five times instead of once. It also lets the presenter say what the statistics *module* is, not just show one result: the routing is literally a two-dropdown UI (`tmpl_combo` × `quest_combo` in `src/raman/analysis/ask_panel.py`), so the decision map and the software are the same object.

**The one takeaway**
*The shape of the question, plus whether you ask "different?" or "the same?", selects the test — before any data is seen.*

**What it must show**
Five routed rows, each with five cells. All strings below are verified against the repo unless flagged.

- **Shared input banner (verified).** Every row consumes the same object: one spectrum per cell, **668 of 1024** native detector wavenumbers, from the single contiguous crop `crop_range: [370.0, 3100.0]` cm⁻¹ (`configs/config.yaml:60`; count and "no decimation anywhere" confirmed at `RESEARCH_NOTEBOOK.md:2211–2218`). Ask-tab defaults set before Run: **N = 5,000** permutations, **α = 0.05**, correction = **Max-stat FWER** (`ask_panel.py:1277–1290`).
- **Row 1 — "Do these two groups of cells differ?"** (e.g. live vs dead). Data shape: two named groups, unpaired. Statistic: `Δ(w) = mean_B(w) − mean_A(w)`. Null: shuffle the A/B labels **without replacement**, group sizes preserved. Lives: Results ▸ **Ask · "Compare Two Groups"** and Results ▸ **Group Stats**. Source: `group_stats.permutation_test` (`src/raman/analysis/group_stats.py:146`, null at `:203`; UI calls at `ask_panel.py:241`, `group_stats_panel.py:206`).
- **Row 2 — "Does the signal track a continuous variable?"** Data shape: one continuous value per cell — the menu is built from data actually present: one entry per fluorescence channel, plus `Cell Area`, `Band A Mean`, `Band B Mean`, and `Storage Days` **only** when the well has dated acquisition rounds (`ask_panel.py:1252–1263`). Statistic: per-wavenumber **Spearman ρ (Pearson on ranks)**. Null: permute the cell order of x's ranks; the tail is set by the picker `increases / decreases / changes either way` (`ask_panel.py:1264–1267`). Lives: Results ▸ **Ask · "Correlate With A Variable"**. Source: `correlation.spearman_perm` (`correlation.py:66`; direction behaviour pinned by `test_correlation.py::test_direction_tails:38`).
- **Row 3 — "Does the nucleus differ from its own cytoplasm?"** Data shape: within-cell pair, one Δ vector per cell. Statistic: mean over cells of (nuclear − cytoplasm). Null: **sign-flip** — each cell's difference vector flipped independently; the cell is the independent unit. Lives: Results ▸ **Ask · "Nuclear Vs Cytoplasm"**. Source: `group_stats.paired_permutation_test` (`group_stats.py:434`, sign draw at `:483`).
- **Row 4 — "Are these two the same, within a margin set first?"** Data shape: either shape above (unpaired **or** within-cell paired). Statistic: **TOST via the CI duality** — equivalent where the two-sided **(1 − 2α)** percentile-bootstrap CI on Δ lies entirely inside **(−margin, +margin)**. Default margin **Cohen's d = 0.20** (Lakens 2017 "small"), operator-adjustable, with a `Cohen's d / Raw Δ` kind toggle (`ask_panel.py:1230–1233`; `RESEARCH_NOTEBOOK.md:2237–2255`). Lives: Results ▸ **Ask · question toggle "Test For Equivalence"** — *not* a separate template, and hidden for Correlate (`ask_panel.py:58–62, 1194–1197`). Source: `group_stats.equivalence_test:224` / `paired_equivalence_test:302`.
- **Row 5 — "Does the sample drift across storage visits?"** Data shape: **≥ 3 ordered timepoints** (dated re-acquisition rounds; same-date rounds pool into one timepoint). Statistic: **Jonckheere–Terpstra**, null-centred `z = (JT − E)/sd`. Null: **one joint reshuffle** of the per-cell timepoint labels, recomputed at every wavenumber under that single reshuffle. Source: `storage_qc.jt_trend_test` (`storage_qc.py:196`). **Honest status (verified):** this has **no non-test caller anywhere in `src/`** — `grep` for `jt_trend_test` returns only `storage_qc.py` and `test_storage_qc.py`. It is a tested pure module, not yet reachable from the GUI. Draw it with the PARTLY-BUILT status stripe.
- **Row 5 justification callout (verbatim source, `RESEARCH_NOTEBOOK.md:3144–3146`):** with three or more visits the appropriate question is a monotone **trend**, not "do any two timepoints differ"; JT, unlike Kruskal–Wallis, spends its power on exactly the ordered alternative. At **two** timepoints JT reduces to Mann–Whitney and Row 1 is the correct path.
- **One correction policy strip (CORRECTED — the research note overstated this).** Every difference row reports **max-stat FWER + permutation-FDR built from the same permutation null**, never Benjamini–Hochberg, because L2's Σx² = 1 constraint breaks BH's PRDS assumption (`group_stats.py:10–17`). But the *mechanism* differs: rows 1, 3 and 5 literally share `group_stats._finalize` (`group_stats.py:72`; `storage_qc.py:16, 295`), whereas **row 2 recomputes the identical FWER/FDR pair inline** and returns a `CorrResult`, not a `PermResult` (`correlation.py:118–134`, documented at `correlation.py:8–9` as "the exact analog of group_stats.py"). Row 4 has no permutation null at all — the bootstrap CI *is* the test. Do not print "all four tests share one finalizer".
- **Uncorrected-multiplicity caveat for row 4 (verified, `group_stats.py:245–247`; `RESEARCH_NOTEBOOK.md:2260–2263`):** the equivalence decision is per-wavenumber and **not** corrected across the spectrum. One ANNOTATION line, in the row.

**Layout**
Single panel, one routing table, read strictly left-to-right per row and top-to-bottom.

- **TITLE band (y 0.45–1.20 in):** title left at x = 0.55 in; `STATISTICS` right-aligned in ANNOTATION caps, `INK-2`; `F42` in ANNOTATION mono directly above it at the right margin.
- **BODY (y 1.30–6.55 in), live width x = 0.55 → 12.78 in.**
- **Shared-input banner, y 1.30–1.56 in.** A 0.80 × 0.20 in `RAMAN-532` spectrum sparkline at far left, then one ANNOTATION line of text running right. This is the only place the input is described; the table never repeats it.
- **Table, y 1.64–6.06 in.** A 0.22 in **polarity rail** at x = 0.55–0.77 runs down the left edge, one segment per row. Then five columns, 0.12 in gutters: **A "Your question, in words"** x 0.87–3.85 · **B "Data shape"** x 3.97–5.75 · **C "Statistic"** x 5.87–8.10 · **D "How the null is built"** x 8.22–10.70 · **E "Where it lives"** x 10.82–12.78.
- **Header row** y 1.64–2.16 in: `PANEL` fill, headers in HEAD 20/600 `INK`, one 1 px `RULE` hairline beneath. No vertical rules anywhere, no alternating row fills.
- **Data rows:** rows 1–4 are 0.72 in tall (y 2.16 / 2.88 / 3.60 / 4.32), row 5 is 0.90 in tall (y 5.04–5.94) to hold its status stripe and its Kruskal–Wallis callout line. A single 1 px `RULE` hairline separates rows.
- **Cell typography:** column A first line LABEL 16/500 `INK`, optional second line ANNOTATION `INK-2`; columns B and D LABEL 16/400 `INK`; column C statistic in LABEL `INK` with the function name beneath in ANNOTATION **JetBrains Mono** `INK-2`; column E tab path in LABEL `INK` with the module basename beneath in ANNOTATION mono `INK-2`. Maximum two text lines + one mono line per cell.
- **Correction-policy strip, y 6.10–6.55 in, x 0.55 → 9.88 in** (stops 0.30 in clear of the locator inset): a 1 px `RULE` top hairline, no fill, one LABEL line + one ANNOTATION line.
- **LOCATOR INSET:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. 18-segment rail, active run in `SOFTWARE`, caption `S## · MODEL` where `S##` is **[PLACEHOLDER — presenter to supply]** until F19's canonical S1–S18 numbering is fixed.
- **TAKEAWAY strip:** y 6.65–7.10 in, full width, 3 px `SIG` left rule, HEAD 20/600 `INK`.

**Color & style application**
- **Polarity rail** — the second routing axis, encoded by colour **and** by a word, never colour alone. Rows 1, 2, 3, 5 = `SIG` `#6A3D9A` solid segment with `DIFFERENT?` set vertically in ANNOTATION caps `#FFFFFF` inside the top segment only. Row 4 = `EQUIV` `#E1D8EC` segment with a 1 px `SIG` outline and `SAME?` in ANNOTATION caps `SIG` beside it.
- **Row 4 ±Δ band motif (mandatory pairing for `EQUIV`)** — a 0.95 × 0.24 in horizontal strip in column B: `EQUIV` `#E1D8EC` fill, a 1 px `INK-2` dotted vertical zero line at centre, and a 2 px `SIG` `#6A3D9A` horizontal CI segment sitting entirely inside it; edges labelled `−Δ` and `+Δ` in ANNOTATION `INK-2`.
- **Row 3 cell + nucleus motif** — the standard glyph pair at 0.34 in wide: closed near-circular blob, 2 px `CELL-EDGE` `#E8B10A` stroke, `BF` fill `#E9EBEE`; inner off-centre ellipse, 1.5 px `NUCLEUS` `#00A6C0` stroke, `NUCLEUS` 18 % tint fill. This is the only image-register mark in the figure and it denotes the within-cell pair.
- **Spectrum sparkline motif** — 1.5 px `RAMAN-532` `#17A81A` polyline, no axis box, no fill, in the shared-input banner only. It is the input, not a prediction.
- **Row 5 build status** — a 4 px vertical-hatched `NEUTRAL-3` `#98A1AC` stripe along the row's bottom edge, full table width, with `PARTLY BUILT · NO GUI CALLER` in ANNOTATION caps at the row's bottom-right. Row 5's column E mono text is `INK-2`, not `INK`, so it reads a step quieter than the four live rows.
- **Structure** — `PANEL` `#F5F7FA` header fill, `RULE` `#C7CDD6` hairlines, `INK` `#1F2937` primary text, `INK-2` `#5B6572` for nulls, mono module names and all annotation. No `PROBLEM`, no `FIX`, no `FL1`/`FL2` marks. Flat, no shadows, no gradients, no icons.
- **Greyscale/CVD** — the only colour-coded distinction is the polarity rail, and it carries a word plus an outline-vs-solid fill difference; `SIG` (L* ≈ 40) against `EQUIV` tint (L* ≈ 87) clears the 25 L* rule easily.

**Annotations & callouts**
- Title: `One question, one test: the decision map`
- Column heads: `Your question, in words` · `Data shape` · `Statistic` · `How the null is built` · `Where it lives`
- Banner: `Same input every row: one spectrum per cell, 668 of 1024 detector wavenumbers (crop 370–3100 cm⁻¹). Ask-tab defaults, set before Run: N = 5,000 permutations · α = 0.05 · correction = Max-stat FWER.`
- Row 1: `Do these two groups of cells differ?` / `e.g. live vs dead` | `Two named groups, unpaired` | `Δ(w) = mean_B(w) − mean_A(w)` / `permutation_test` | `Shuffle the A/B labels without replacement — group sizes preserved` | `Ask ▸ Compare Two Groups` / `Group Stats tab` / `group_stats.py`
- Row 2: `Does the signal track a continuous variable?` / `FL channel · Cell Area · Band A/B Mean · Storage Days` | `One continuous value per cell` | `Spearman ρ(w) — Pearson on ranks` / `spearman_perm` | `Permute the cell order of x's ranks; the picker sets the tail: increases / decreases / either way` | `Ask ▸ Correlate With A Variable` / `correlation.py`
- Row 3: `Does the nucleus differ from its own cytoplasm?` | `Within-cell pair — one Δ vector per cell` | `mean over cells of (nuclear − cytoplasm)` / `paired_permutation_test` | `Flip each cell's sign independently — the cell is the unit` | `Ask ▸ Nuclear Vs Cytoplasm` / `group_stats.py`
- Row 4: `Are these two the same, within a margin set first?` | `Either shape above — unpaired or within-cell paired` | `TOST via the CI duality · margin default Cohen's d = 0.20` / `equivalence_test · paired_equivalence_test` | `No permutation. Equivalent where the (1 − 2α) bootstrap CI ⊂ (−margin, +margin). Per-wavenumber, uncorrected.` | `Ask ▸ toggle "Test For Equivalence"` / `group_stats.py`
- Row 5: `Does the sample drift across storage visits?` | `≥ 3 ordered timepoints (same-date rounds pool)` | `Jonckheere–Terpstra, null-centred z = (JT − E)/sd` / `jt_trend_test` | `One joint reshuffle of the per-cell timepoint labels — every wavenumber at once` | `pure module, no GUI caller yet` / `storage_qc.py`
- Row 5 callout (ANNOTATION, `INK-2`, spanning columns C–D): `Not Kruskal–Wallis: with ordered visits the question is trend, not "do any two differ". At 2 timepoints JT reduces to Mann–Whitney → use row 1.`
- Row 5 status chip: `PARTLY BUILT · NO GUI CALLER`
- Correction strip, line 1 (LABEL): `One correction policy for every difference row: max-stat FWER + permutation-FDR from the same permutation null — never Benjamini–Hochberg (L2's Σx² = 1 breaks its PRDS assumption).`
- Correction strip, line 2 (ANNOTATION, `INK-2`): `Rows 1, 3, 5 share group_stats._finalize; row 2 computes the identical pair inline in correlation.py; row 4 is a bootstrap CI, so it has no permutation null.`
- Locator caption: `S## · MODEL` — `[PLACEHOLDER — presenter to supply]`
- Takeaway: `The shape of the question, plus whether you ask "different?" or "the same?", selects the test — before any data is seen.`

**Deliberately omitted**
- Any p-value, spectrum, or result — this figure routes questions, it does not answer one.
- The `n_boot`, `seed`, effect-size (`cohens_d` / `rank_biserial` / `jt_tau`) and CI parameters — additive reporting that changes no p-value, so it belongs in speaker notes.
- The RAW-vs-preprocessed co-primary arm — true of every row equally, so it is its own figure, not a sixth column.
- The measured JT cost (~37 ms/permutation, ~6 min at N = 10,000, `storage_qc.py:223–224`) — a performance fact, not a routing fact.
- The real equivalence run ("259 cells paired; EQUIVALENT at 365 of 668 wavenumbers, Cohen's d = 0.5", `RESEARCH_NOTEBOOK.md:2276–2277`) — keep it as a spoken anchor; a result inside the map would split the takeaway.

**Data / assets needed**
None — fully schematic; every string above is verified from `src/raman/analysis/{ask_panel,group_stats,correlation,storage_qc,group_stats_panel,analysis_panel}.py`, `configs/config.yaml:60`, and `RESEARCH_NOTEBOOK.md` (2026-07-16 JT entry, 2026-07-18 TOST entry). Two things the presenter must supply: **(1)** the locator inset's S-stage number, once F19's S1–S18 numbering is frozen; **(2)** a decision on whether row 5 ships wired to the GUI before the talk — if it does, drop the `PARTLY BUILT · NO GUI CALLER` stripe and give it a real `Ask ▸ …` path in column E. Optional screenshot for speaker notes: the Ask tab's two dropdowns (`Ask:` template × question toggle) from Results ▸ Ask.

**Prompt for a graphics AI**
Draw a flat 13.333 × 7.5 in light slide, Inter font, `#FFFFFF` background, no shadows or gradients. Top-left title, 28 pt semibold `#1F2937`: "One question, one test: the decision map"; right margin 13 pt `#5B6572`: "F42" above "STATISTICS". Below, one 13 pt grey line led by a small green `#17A81A` spectrum squiggle: "Same input every row: one spectrum per cell, 668 of 1024 detector wavenumbers (crop 370–3100 cm⁻¹). Defaults: N = 5,000 permutations · α = 0.05 · Max-stat FWER." Then a five-column table — no vertical rules, thin `#C7CDD6` horizontal hairlines, `#F5F7FA` header band, 20 pt semibold heads "Your question, in words · Data shape · Statistic · How the null is built · Where it lives" — with five rows of 16 pt text and 13 pt monospace module names beneath each statistic. A narrow vertical rail on the far left marks polarity: solid purple `#6A3D9A` labelled DIFFERENT? on rows 1, 2, 3, 5; pale lilac `#E1D8EC` with a purple outline labelled SAME? on row 4. Row 4 also carries a small lilac ±Δ band with a purple CI bar inside; row 3 a tiny amber-outlined `#E8B10A` cell containing a cyan `#00A6C0` nucleus. Row 5 is greyed, with a vertical-hatched `#98A1AC` stripe and caps note "PARTLY BUILT · NO GUI CALLER". A bottom hairline carries a two-line correction-policy note. Bottom strip: 3 px purple rule plus the takeaway in 20 pt semibold.

---

### F43 — The null is built, not assumed — and it has a floor

**Section:** Statistics · **Priority:** core · **Type:** storyboard: labeled spectra → one reshuffle → per-wavenumber |Δ| → null histogram accumulating → observed Δ dropped on, with the counting formula and its floor as the final panel

**Why this figure exists**

Every headline comparison in this project — live/dead band differences, nuclear-vs-cytoplasm, storage QC, shape-class confounds — comes out of one loop in `group_stats.py`, and most audiences have never seen that loop drawn. The question sitting in a committee member's head is "why not a t-test, and what distribution did you assume for Raman intensities?"; the answer is mechanical, not rhetorical, and a storyboard delivers it in about ten seconds. Without this figure the presenter is forced to defend nonparametric statistics by assertion, and every later Statistics slide (FWER/FDR, effect sizes, equivalence) has to re-explain its own null. Folding the `(count+1)/(N+1)` floor into the same picture pre-empts the second question — "why does your slide say `p<0.0002` instead of a real number?" — by attaching the honesty point to the machinery that causes it.

**The one takeaway**

*Reshuffling the real A/B labels manufactures the null distribution, so the p-value assumes nothing about how Raman intensities are distributed — the price is a hard resolution floor of 1/(N+1), which the app prints instead of rounding to zero.*

**What it must show**

- **The statistic, exactly as coded:** `Δ_obs(w) = mean_B(w) − mean_A(w)`, one value per wavenumber — `spectra[mask_b].mean(0) - spectra[~mask_b].mean(0)`, verified at `src/raman/analysis/group_stats.py:181`.
- **The relabelling is a permutation, not a bootstrap:** `m = mask_b[rng.permutation(n_cells)]` — without replacement, group sizes n_A and n_B preserved exactly. Verified at `group_stats.py:203`.
- **One reshuffle recomputes the WHOLE spectrum:** `d = np.abs(spectra[m].mean(0) - spectra[~m].mean(0))` (`group_stats.py:204`); two-tailed by folding with `abs()`: `count_ge += d >= abs_obs` (`group_stats.py:205`).
- **Spectral scale, real:** the loop runs over **668 wavenumbers**, the contiguous crop to **370–3100 cm⁻¹** kept from **1024 native WITec detector samples** — no decimation, binning, or resampling. Verified `configs/config.yaml:59-60` (`crop_range: [370.0, 3100.0]`) and `RESEARCH_NOTEBOOK.md:2210-2221`.
- **The counting formula:** `p_raw = (count_ge + 1.0) / (n_perm + 1.0)` — verified `group_stats.py:89`, identical line at `correlation.py:118`, same convention at `shape_clustering.py:215` and documented as project policy in `shape_confounds.py:14-19`; `storage_qc.py` inherits it by importing the shared `_finalize`. Named "Phipson–Smyth `(count+1)/(n_perm+1)`, never a normal approximation" in `README.md` ("The statistics core").
- **The floor table, derived arithmetic on verified defaults** — UI spin `setRange(200, 500000)`, `setValue(5000)` at `group_stats_panel.py:43-44` and `ask_panel.py:1276-1278`; library default `n_perm: int = 10000` at `group_stats.py:146`:
  - N = 200 (UI minimum) → 1/201 = 4.98 × 10⁻³ → app prints `p<0.005`
  - N = 5 000 (UI default) → 1/5001 = 2.00 × 10⁻⁴ → app prints `p<0.0002`
  - N = 10 000 (library default) → 1/10001 = 1.00 × 10⁻⁴ → app prints `p<0.0001`
  - N = 500 000 (UI maximum) → 1/500001 = 2.00 × 10⁻⁶ → app prints `p<2e-06`
  - The printed strings are the literal output of `_ptxt = (f"p<{_pfl:.2g}" if _h["p"] <= _pfl else f"p={_h['p']:.3g}")` with `_pfl = 1.0 / (n_perm + 1)` — `ask_panel.py:317-318` (and `:494-495` for the correlation headline). Executed and confirmed; note the string is `p<0.0002`, **not** `p<2e-04`.
- **The one open caveat, honestly labelled:** the floor assumes N distinct exchangeable relabellings exist. With 2 vs 3 cells there are only C(5,2) = 10 arrangements, yet the app will still run N and print `p<0.0002`. The only size guard today is `n_a < 1 or n_b < 1` (`group_stats.py:177-178`; correlation requires n ≥ 3). Tracked as backlog item **E3 — "Small-n exact-p resolution cap + a minimum group-size warning"**, locked because fixing it changes published numbers — `docs/planning/REVIEW_FINDINGS.md:104-105`, `docs/planning/ARCH_BACKLOG.md:402`.
- **Footnote consequence (verified arithmetic):** a Bonferroni level over 668 wavenumbers is 0.05/668 = 7.49 × 10⁻⁵, which is *below* the N = 5 000 floor — the raw-p column cannot reach it without raising N. This is one reason the shipped default correction thresholds a *statistic* (max-stat FWER) rather than a p-value.
- **Unverified / must be supplied:** n_A and n_B for the illustrated comparison. Draw as `[PLACEHOLDER — presenter to supply]`. No real Δ magnitudes, histogram counts, or example p-values may be invented — panels A–D are schematic and must say so.

**Layout**

Standard 13.333 × 7.5 in canvas. Title band top (`The null is built, not assumed — and it has a floor`, TITLE 28 pt, left margin 0.55 in); `F43` in ANNOTATION mono top-right with `STATISTICS` beneath it on the title baseline, both `INK-2`. Body from y = 1.30 in to y = 6.55 in. Takeaway strip from y = 6.65 in.

**Row 1 — the storyboard (y 1.30 → 4.12 in, ~54 % of the body).** Four equal panels A · B · C · D, each 3 columns wide (2.68 in), 0.30 in gutters, `PANEL` fill with a 1 px `RULE` border, 0.18 in inner padding. Capital panel letters sit outside the box at top-left. Reading order strictly left → right; a single 2 px `INK-2` open-V dataflow arrow between each adjacent pair sits in the gutter at mid-height.

- **A — "The real labels."** Upper two-thirds: six spectrum sparklines (the §6.4 motif, 1.5 px `RAMAN-532` polyline, aspect 4:1, no axis box) stacked in two groups of three, 0.10 in apart, each carrying a 0.20 in square chip at its left end containing the letter `A` or `B`. Lower third: a single Δ curve, 2 px solid `INK`, over a labelled zero line. x-axis `Raman shift (cm⁻¹)` with ticks at 370 · 1000 · 2000 · 3000; y-axis `Δ (L2-normalised, unitless)` with one labelled tick, `0`. No axis box, no top/right spines, no gridlines.
- **B — "One reshuffle."** The identical six sparklines in the identical positions (this is the point — the spectra do not move), but the `A`/`B` chips have swapped rows, still 3-and-3. A short curved 2 px `INK-2` arrow loops over the chip column labelled `shuffle labels only`.
- **C — "Recompute the same number."** One |Δ| curve for this reshuffle, 1.5 px dashed `NEUTRAL-3`, over three ghosted earlier draws in 1 px `NEUTRAL-1`. Same x-axis and ticks as A so the eye reads them as the same 668-point window; y-axis `|Δ| (L2-normalised, unitless)`, one labelled tick `0`.
- **D — "The null, accumulated."** A histogram at ONE selected wavenumber: x = `|Δ| at one wavenumber (L2-normalised, unitless)`, ticks `0` and the observed marker; y = `Null draws (count of permutations)`, single tick `0`. Bars filled `NEUTRAL-2` with a dashed 1 px `NEUTRAL-3` top edge. One vertical 2 px solid `INK` line at the observed value with a direct label. The bars to the right of that line get 45°-free light shading in `NEUTRAL-3` at 25 % plus a bracket labelled `count_ge`. `SCHEMATIC — NOT MEASURED` sits in this plot area at ANNOTATION size in `INK-2` and governs panels A–D.

**Row 2 — panel E (y 4.42 → 5.95 in, full 12 columns, ~29 % of the body).** Split 4 + 6 + 2 columns internally.
- Left (4 cols): the formula `p = (count_ge + 1) / (N + 1)` in JetBrains Mono at HEAD 20 pt, `INK`, with the two `+1`s each carrying a 1 px `INK-2` leader to one ANNOTATION line beneath.
- Middle (6 cols): a 4-row, 3-column table, `RULE` hairlines only, no fill, no zebra. Column heads at LABEL: `N (permutations)` · `Smallest reportable p (unitless)` · `What the app prints`. The `What the app prints` cells are JetBrains Mono. The N = 5 000 row is the one the deck defaults to — set its three cells at LABEL weight 500 while the other rows stay 400. One ANNOTATION footnote line runs under the table.
- Right (2 cols): the OPEN badge (§6.9 geometry: 0.26 in rounded square, `PANEL` fill, 1.5 px `PROBLEM` outline, `!` in `PROBLEM`) plus its three-line caveat text in `PROBLEM` at LABEL for the first line and `INK-2` at ANNOTATION for the rest.

**Locator inset** — 2.60 × 0.52 in, bottom-right, right edge on the right margin, bottom edge at y = 6.55 in, sitting in the clear strip below panel E. Eighteen segments in six phase groups; fill the single segment for stage 17 in `SOFTWARE` `#46618C` with a 1 px `INK` outline, all others `NEUTRAL-1`. Caption `S17 · RE-JOIN`. Confirm against F19/F20 before export — F19 wins if the numbering differs.

**Takeaway strip** — 3 px left rule in `INK` `#1F2937` (this figure uses no statistical-register hue, and `SIG` purple is hard-reserved for "significant after correction"), then the takeaway sentence at HEAD 20 pt weight 600.

**Color & style application**

- `RAMAN-532` `#17A81A` — the six spectrum sparklines in A and B, and nothing else. These are real Raman spectra, which is the only licensed use.
- `INK` `#1F2937` — the observed statistic in A and the observed line in D (the `MEASURED` token: solid, the one thing that is not resampled), the formula, panel headings, axis lines, the takeaway rule.
- `INK-2` `#5B6572` — annotations, units, axis tick labels, the `SCHEMATIC — NOT MEASURED` mark, dataflow arrows between panels, leader lines.
- `NEUTRAL-1` `#DDE1E7` — ghosted earlier null draws in C; inactive locator segments.
- `NEUTRAL-2` `#BFC6CF` — null histogram bars in D.
- `NEUTRAL-3` `#98A1AC` — the current null draw in C, the `count_ge` tail shading, hairline outlines. **Group identity uses the NEUTRAL ladder plus the literal letter in the chip**, never a hue: chip `A` = `NEUTRAL-1` fill with `INK` letter, chip `B` = `NEUTRAL-3` fill with `PAPER` letter. Colour is never the only cue — the letter is.
- `PROBLEM` `#C0392B` — the OPEN badge outline, its `!`, and its first caption line. Nowhere else. It never appears as a same-shape sibling of the green sparklines, satisfying the green/crimson deuteranopia rule.
- `PANEL` `#F5F7FA`, `RULE` `#C7CDD6`, `PAPER` `#FFFFFF` — panel fills, hairlines, canvas.
- Motifs reused: spectrum sparkline (§6.4), dataflow arrow (§6.7, open V-head), OPEN status badge (§6.9), locator inset (§5). No cell glyph, no laser spot, no swimlane — this figure is entirely about numbers.
- Dark variant: swap base tokens to the §2.1 dark column and `RAMAN-532` → `#3FD13F`, `PROBLEM` → `#E8695B`. Hatches, dashes, shapes and layout identical.

**Annotations & callouts**

- Title: `The null is built, not assumed — and it has a floor`
- Panel headings: `A  The real labels` · `B  One reshuffle` · `C  Recompute the same number` · `D  The null, accumulated` · `E  The count becomes a p — and it has a floor`
- A: `Group A · n_A = [PLACEHOLDER — presenter to supply] cells` / `Group B · n_B = [PLACEHOLDER — presenter to supply] cells`; mono `Δ_obs(w) = mean_B(w) − mean_A(w)`; axis `Raman shift (cm⁻¹) — 668 wavenumbers tested, cropped 370–3100 cm⁻¹ from 1024 detector samples`
- B: `Shuffle the labels. The spectra never move.`; mono `m = mask_b[rng.permutation(n_cells)]`; `Without replacement — n_A and n_B preserved. A relabelling, not a bootstrap.`
- C: mono `d = |mean_B(w) − mean_A(w)|`; `One reshuffle → one whole-spectrum null curve, all 668 wavenumbers at once.`
- D: `Repeat N times · UI default N = 5 000 · library default 10 000`; `count_ge = reshuffles at least this extreme`; `observed |Δ|`; `SCHEMATIC — NOT MEASURED`
- E formula callouts: `+1 on top: the real labelling is itself one draw of its own null.` / `+1 below: so p can never be 0.`
- E table: heads `N (permutations)` · `Smallest reportable p (unitless)` · `What the app prints`; rows `200 (UI minimum) · 4.98 × 10⁻³ · p<0.005` / `5 000 (UI default) · 2.00 × 10⁻⁴ · p<0.0002` / `10 000 (library default) · 1.00 × 10⁻⁴ · p<0.0001` / `500 000 (UI maximum) · 2.00 × 10⁻⁶ · p<2e-06`
- E footnote: `Bonferroni over 668 wavenumbers = 0.05 / 668 = 7.49 × 10⁻⁵ — below the N = 5 000 floor. One reason the default correction thresholds a statistic (max-stat FWER), not a p-value.`
- E badge: `OPEN — the floor assumes N distinct relabellings exist.` / `With 2 vs 3 cells only C(5,2) = 10 do. Current guard: n_A ≥ 1, n_B ≥ 1.` / `Backlog E3, unfixed — the fix would change published numbers.`
- Provenance line, ANNOTATION mono `INK-2`, bottom-left of panel E: `group_stats.py · correlation.py · shape_clustering.py · shape_confounds.py · storage_qc.py — one convention, five modules`
- Locator caption: `S17 · RE-JOIN`
- Takeaway: `Reshuffling the real labels manufactures the null, so the p-value assumes nothing about how Raman intensities are distributed — the price is a hard floor of 1/(N+1), which the app prints instead of rounding to zero.`

**Deliberately omitted**

- The max-stat FWER and permutation-FDR branches off this same loop — they are F-adjacent figures; showing them here would give this slide two takeaways.
- The paired sign-flip variant (`signs = rng.choice([-1.,1.], ...)`, `group_stats.py:483-484`) and the correlate variant (`correlation.py:112`) — same loop, different reshuffle; one sentence of speaker notes, not a panel.
- The `.2g` formatting rule and the `p=` branch of the ternary — the printed strings are shown, the format spec is not.
- Permutation runtime (~37 ms/permutation at 300 cells × 1000 wavenumbers on the rank-based trend test, `RESEARCH_NOTEBOOK.md:3219`) — a cost, not part of the claim.
- Cell glyphs, coverslips, and any imaging motif — the figure is about label vectors, and drawing cells invites the wrong question.

**Data / assets needed**

Fully schematic — no micrograph, screenshot, or exported plot required. Every number in panel E is derived arithmetic on constants verified in `src/raman/analysis/group_stats.py:89,146,177-178,181,203-205`, `src/raman/analysis/group_stats_panel.py:43-44`, `src/raman/analysis/ask_panel.py:317-318,1276-1278`, `src/raman/analysis/correlation.py:118`, `configs/config.yaml:59-60`, `docs/planning/REVIEW_FINDINGS.md:104-105`, `docs/planning/ARCH_BACKLOG.md:402`, `README.md`. The presenter must supply exactly two things: (1) **n_A and n_B** for the comparison being illustrated, replacing both `[PLACEHOLDER — presenter to supply]` strings — take them from the status line of a real Ask-tab Compare run; (2) **confirmation of the locator stage index** `S17 · RE-JOIN` against F19's box list, which currently labels S17 "Statistics" while F20's reconciliation note assigns RE-JOIN to S16–S18. Optionally, a real Compare headline string can be pasted verbatim into panel D as ground truth instead of the schematic label — it comes from the app's own header, no re-run of any analysis required.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in white `#FFFFFF` slide in Inter, no shadows, no 3D, no gradients. Title top-left at 28 pt `#1F2937`: "The null is built, not assumed — and it has a floor"; top-right "F43" and "STATISTICS" in grey `#5B6572`. Across the upper half place four equal panels (fill `#F5F7FA`, 1 px `#C7CDD6` border) labelled A–D outside their top-left corners, joined by grey open-headed arrows. A: six green `#17A81A` spectrum squiggles in two groups of three, each tagged with a small square chip lettered "A" (fill `#DDE1E7`) or "B" (fill `#98A1AC`, white letter); below them one dark `#1F2937` difference curve on an x-axis "Raman shift (cm⁻¹)" ticked 370·1000·2000·3000 and a y-axis "Δ (L2-normalised, unitless)". B: identical squiggles, chips swapped, caption "Shuffle the labels. The spectra never move." and mono code `m = mask_b[rng.permutation(n_cells)]`. C: a dashed grey `#98A1AC` |Δ| curve over three pale `#DDE1E7` ghost curves. D: a grey `#BFC6CF` histogram with a vertical `#1F2937` line labelled "observed |Δ|", the right tail bracketed "count_ge", and the words "SCHEMATIC — NOT MEASURED". Across the lower band, one wide panel: large mono formula `p = (count_ge + 1) / (N + 1)`, a hairline 4-row table (N · smallest reportable p · what the app prints: 200/4.98 × 10⁻³/`p<0.005`; 5 000/2.00 × 10⁻⁴/`p<0.0002`; 10 000/1.00 × 10⁻⁴/`p<0.0001`; 500 000/2.00 × 10⁻⁶/`p<2e-06`), and a crimson-outlined `#C0392B` "!" badge reading "OPEN — the floor assumes N distinct relabellings exist." Bottom: a 3 px `#1F2937` rule and the takeaway sentence at 20 pt.

---

### F44 — 668 simultaneous tests, two corrections, and why Benjamini-Hochberg is refused

**Section:** Statistics · **Priority:** core · **Type:** schematic: axis funnel (native samples → crop → tested wavenumbers) above one permutation loop branching to a max-null histogram with its (1−α) quantile and to the FDR threshold search, with a struck-out BH branch carrying the one-line reason

**Why this figure exists**

"Per-wavenumber test" sounds innocuous until the number is said out loud: every group comparison in this app runs **668 simultaneous tests**, one per retained detector column. The audience's next thought is automatic — *so you used Benjamini-Hochberg* — because BH-FDR is the default everywhere in biology. This project deliberately does not offer it, and the reason is a property of the data, not a preference: the pipeline's final preprocessing step divides every spectrum by its own L2 norm, forcing `Σ_w x(w)² = 1`, which means one band can only rise if others fall. That is *negative* dependence, and it breaks the PRDS condition BH needs (`src/raman/analysis/group_stats.py:10-13`; `docs/superpowers/specs/2026-07-05-group-stats-permutation-design.md:97-98`; `RESEARCH_NOTEBOOK.md:10118-10122`, "Plain BH is deliberately not offered"). Without this slide the speaker either gets ambushed by a committee member who assumes BH, or spends two minutes asserting the reason with no picture. The figure also kills the recurring "why only ~600 wavenumbers?" question with the real pipeline arithmetic, and shows that dependence-safety is free: both corrections are read off a permutation loop that is already running.

**The one takeaway**

*L2 normalisation forces Σx² = 1 across wavenumbers, so both multiplicity corrections are read off the same permutation null — and plain Benjamini-Hochberg is deliberately not on the menu.*

**What it must show**

- **The axis funnel, with band height proportional to sample count.** `1024` native detector samples → one contiguous crop → `668` tested wavenumbers. Verified: the WITec detector records **1024** native samples per spectrum spanning **≈ −330 to +3806 cm⁻¹**, step **≈ 4 cm⁻¹/pixel** because the CCD is linear in wavelength, not wavenumber (`RESEARCH_NOTEBOOK.md:2211-2213`).
- **The crop, named exactly:** `crop_range: [370.0, 3100.0]` cm⁻¹ (`configs/config.yaml:60`, `crop_enabled: true` at :59). This is the **only** spectral-axis reduction in the whole pipeline.
- **The dropped fraction as an excluded wedge:** `356 samples dropped` (arithmetic: 1024 − 668), split between the Rayleigh/notch edge below 370 cm⁻¹ and everything above 3100 cm⁻¹.
- **`no decimation · no binning · no resampling`** — stated verbatim on the kept segment; every per-wavenumber test iterates ALL columns it is handed (`RESEARCH_NOTEBOOK.md:2216-2218`).
- **The multiplicity consequence, as arithmetic:** `668 × 0.05 = 33.4 wavenumbers expected "significant" from pure noise`. DERIVED — this number appears nowhere in the repo; label it as arithmetic.
- **The L2 constraint as the pivot fact:** `Σ_w x(w)² = 1`. Verified in code: `norms = np.linalg.norm(Xs, axis=1, keepdims=True)`, zero-norm rows guarded to `1.0`, `Xn = Xs / norms` (`src/raman/imaging/preprocess.py:236-239`); shipped defaults `normalize_enabled: true`, `norm_method: "l2"` (`configs/config.yaml:75-76`).
- **The permutation loop, four nodes, run N times** (`src/raman/analysis/group_stats.py:198-208`): shuffle the A/B labels without replacement (group sizes preserved) → `Δ(w) = mean_B(w) − mean_A(w)` at all 668 wavenumbers → record `max_w |Δ|` → record `#{|Δ| ≥ t}` for every candidate threshold.
- **Branch 1 — max-statistic FWER.** `null_max[i] = d.max()` (`:206`); `fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))` (`:90`); `fwer_sig = abs_obs > fwer_threshold` (`:91`). Drawn as a right-skewed null histogram with the (1−α) quantile marked.
- **Branch 2 — permutation-FDR.** Candidate thresholds are the observed statistics themselves, `thr = np.unique(abs_obs)` (`:183`) — no arbitrary grid; `exp_v = null_exceed / n_perm` vs `r_obs = n_wn − searchsorted(sorted_abs, thr)`; `fdr = min(1, exp_v / max(r_obs, 1))`; significance at the smallest threshold `t*` with `fdr ≤ α` (`:93-99`).
- **Branch 3 — the struck-out BH path**, one line of reason: BH assumes PRDS; L2's `Σx² = 1` induces negative dependence and breaks it.
- **Real divergence between the two corrections, on one real run:** `373 FWER-significant / 528 FDR-significant of 668` — **from the Spearman correlate path**, must be labelled as such (`RESEARCH_NOTEBOOK.md:4698-4699`). This is why both are offered rather than one.
- **Defaults a presenter will be asked for:** UI `N = 5000` (range 200–500 000), `α = 0.05` (`src/raman/analysis/group_stats_panel.py:43-46`); library default `n_perm = 10000` (`group_stats.py:146`). The UI dropdown offers exactly three readings of the one run — `Max-stat FWER` / `Permutation-FDR` / `Raw p` (`group_stats_panel.py:39-42`, identically at `ask_panel.py:1283-1288`).
- **The uncorrected p also falls out of the same loop:** `p_raw = (count_ge + 1.0) / (n_perm + 1.0)` (`group_stats.py:89`).
- **Both plots are illustrative:** neither histogram nor threshold-search curve is a saved run, so both carry `SCHEMATIC — NOT MEASURED` and dashed strokes (`PermResult` stores `fwer_threshold` but never the null itself — `group_stats.py:34-50`).

**Layout**

Canvas 13.333 × 7.5 in, margins L/R 0.55 in (live x 0.55–12.78). Title band y 0.45–1.20: title at TITLE 28 pt/600 `INK`, left-aligned at x 0.55; `STATISTICS` right-aligned in ANNOTATION caps `INK-2` on the same baseline; `F44` in ANNOTATION mono `INK-2` directly above it. Body y 1.30–6.55. **No panel letters** — this is one continuous top-to-bottom flow, not three panels.

**Region 1 — the axis funnel (full width, y 1.30–2.62, ≈ 25 % of the body).** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. The funnel band runs x 1.20 → 11.30, centred on y = 1.95. **Height encodes sample count:** left segment (x 1.20–5.60) is 0.62 in tall = 1024 samples; right segment (x 6.60–11.30) is 0.404 in tall = 668 (0.62 × 668/1024). Between them, a 1.00 in waist (x 5.60–6.60) where two `EXCLUDED` hatched wedges peel off, one up and one down, each ending in a small `✕`. Station text: LABEL above the band at y 1.50, ANNOTATION below at y 2.30. `no decimation · no binning · no resampling` sits *inside* the right segment, centred at y 1.95. A `PROBLEM` badge plus its one-line arithmetic sits at x 1.20, y 2.44–2.58.

**Region 2 — the L2 band (full width, y 2.72–3.10, ≈ 7 %).** No panel fill. A 3 px `RAMAN-532` left rule at x 0.55, then one LABEL line, then an ANNOTATION mono provenance tail right-aligned to x 12.78.

**Region 3 — the loop and its branches (y 3.25–6.45, ≈ 61 %).**

*Left, the loop box:* x 0.55–4.55, y 3.25–5.75. `PANEL` fill, 1 px `RULE` border, 4 px `SOFTWARE` left accent bar. Heading at top-left inside; `group_stats.py` in ANNOTATION mono beneath it. Four nodes on the corners of an inner rectangle (x 0.95–4.15, y 3.80–5.20), joined clockwise by 2 px `INK-2` dataflow arrows, with the return arrow (node 4 → node 1) carrying `× N` at its midpoint. Three output ports on the box's right edge: y 3.85 (to Branch 1), y 5.15 (to Branch 2), y 5.60 (`p_raw`, feeding the struck branch). Beneath the box, x 0.55–4.55, y 5.85–6.45, two ANNOTATION lines of defaults.

*Right, three stacked branches, x 4.95–12.78:*
- **Branch 1, FWER, y 3.25–4.45.** Plot area x 6.20–11.40, baseline y 4.20. A right-skewed histogram of the max-null. x-axis title `max_w |Δ| in one permutation (L2-normalised, unitless)`, single tick `0` at the origin — **no other numeric ticks**, because the shape is schematic. y-axis title `count (n permutations)`, no ticks. A 2 px solid `SIG` vertical line at ≈ 78 % of the x-range, from baseline to 0.45 in above the envelope, labelled at its top. Rule text sits to the right of the line at x 11.55.
- **Branch 2, FDR, y 4.55–5.75.** Plot area x 6.20–11.40, baseline y 5.50. Two descending step curves over the same x-axis, x title `candidate threshold t = the observed |Δ| values, ascending (L2-normalised, unitless)`; y title `count (n wavenumbers)` with real ticks `0` and `668` (R(t) starts at 668 by construction). `R(t)` in 2 px solid `INK` with a filled circle at t*; `E[V](t)` in 1.5 px dashed `NEUTRAL-3` with no marker. A 2 px **dashed** `SIG` vertical line at t*, open `SIG` ring marker on the axis. The FDR formula in ANNOTATION mono directly under the plot.
- **Branch 3, the refused path, y 5.85–6.45, x 4.95–9.95** (stops short of the locator inset). A 2 px `PROBLEM` **dashed** arrow enters from the loop's `p_raw` port with a `✕` at its midpoint, terminating at a box whose title `Benjamini-Hochberg (BH-FDR)` is struck through with a 2 px `PROBLEM` rule. Reason line beneath, in `PROBLEM`, ANNOTATION.

**Locator inset:** bottom-right, 2.60 × 0.52 in, x 10.18–12.78, y 6.03–6.55. Standard 18-segment rail; inactive `NEUTRAL-1` `#DDE1E7`, the single active segment filled `SOFTWARE` `#46618C` with a 1 px `INK` outline. Caption `S18 · RE-JOIN` *(statistics is the last built stage on the F20 rail: BENCH S1–S5 · REGISTER S6–S9 · PLAN S10–S13 · ACQUIRE S14–S15 · RE-JOIN S16–S18; confirm against F19 before export — F19 wins if they differ)*.

**Takeaway strip:** full width from y 6.65, height 0.45. 3 px left rule in `SIG` `#6A3D9A`, then the sentence in HEAD 20 pt/600 `INK`.

Reading order: funnel left→right, then straight down through the L2 band, then loop → FWER → FDR → struck BH.

**Color & style application**

- `RAMAN-532` `#17A81A` — the funnel band only (14 % tint fill, 1.5 px solid stroke): it is a Raman-derived axis, which §2.2 explicitly licenses. Also the 3 px left rule on the L2 band. Nothing else.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the two dropped-sample wedges. Hatch angle 45° is the fixed "excluded" angle.
- `SOFTWARE` `#46618C` — the 4 px left accent bar on the loop box (pure, Qt-free code) and the active locator segment. Never a data mark.
- `SIG` `#6A3D9A` — the two significance thresholds and nothing else, distinguished redundantly: FWER = **solid** line + filled marker; FDR = **dashed** line + open ring. Position (separate branches) and direct labels carry it in greyscale.
- `NS` `#BFC6CF` — the max-null histogram bars (the null is, by definition, the not-significant mass). `NEUTRAL-3` `#98A1AC` dashed for the `E[V](t)` curve.
- `PROBLEM` `#C0392B` — the struck BH branch only: the dashed arrow with its `✕`, the strike-through rule, the reason line, and the 0.26 in problem badge on the "33.4 expected false bands" arithmetic. It never appears as an area fill and never as a same-shape sibling of the green funnel, so the green/crimson deuteranopia rule is satisfied by shape as well as by role.
- `INK` `#1F2937` — type, plot baselines, the `R(t)` curve, causality-free structure. `INK-2` `#5B6572` — all dataflow arrows (2 px, open 30° V-head) with their payload names in ANNOTATION mono riding them, plus ticks, units, footnotes.
- `PANEL` `#F5F7FA` on `PAPER` `#FFFFFF`, `RULE` `#C7CDD6` hairlines.
- Motifs reused: **dataflow arrow** (§6.7) for the loop circuit and the two branch feeds; **struck-out/forbidden path** (§6.7) for BH; **problem badge** (§6.8) on the uncorrected-α arithmetic; **architecture layer-block** accent bar (§6.11) on the loop box; **locator inset** (§5). No cell glyph, no laser-spot glyph, no `FIX` teal anywhere in this figure.
- Type: Inter throughout; every code identifier, config key, module basename and formula in JetBrains Mono at ANNOTATION size. Dark variant swaps `PAPER`→`#12161B`, `PANEL`→`#1B2129`, `RULE`→`#39414B`, `INK`→`#EDEFF2`, `INK-2`→`#A6AEB8`, `NEUTRAL-1`→`#2A313A`, `RAMAN-532`→`#3FD13F`, `SIG`→`#A87CD6`, `NS`→`#454E59`, `PROBLEM`→`#E8695B`, `SOFTWARE`→`#7C9BC9`, `EXCLUDED`→`#6E7883`. Hatches, dashes, markers and layout identical.

**Annotations & callouts**

- Title: `668 simultaneous tests, two corrections, and why Benjamini-Hochberg is refused`
- Section tag / ID: `STATISTICS` · `F44`
- Funnel, left station: `1024 native detector samples` / `≈ −330 → +3806 cm⁻¹ · ≈ 4 cm⁻¹/pixel (CCD linear in wavelength)`
- Funnel, waist: `crop_range: [370.0, 3100.0] cm⁻¹` / `one contiguous crop — the only spectral-axis reduction in the pipeline`
- Wedges: `356 samples dropped` / `below 370 cm⁻¹ (Rayleigh / notch edge) · above 3100 cm⁻¹`
- Funnel, right station: `668 tested wavenumbers` / `every per-wavenumber test iterates all 668 columns`
- Inside the kept segment: `no decimation · no binning · no resampling`
- Problem badge line: `Uncorrected: 668 × 0.05 = 33.4 wavenumbers expected "significant" from pure noise (arithmetic)`
- L2 band: `Every spectrum is then L2-normalised:  Σ_w x(w)² = 1  —  a band can rise only if the others fall (negative dependence)` / tail: `preprocess.py · normalize_enabled: true · norm_method: "l2"`
- Loop box heading: `One permutation loop` / `group_stats.py`
- Loop nodes: `1 · Shuffle the A/B labels (without replacement — group sizes kept)` · `2 · Δ(w) = mean_B(w) − mean_A(w) at all 668 wavenumbers` · `3 · record max_w |Δ|` · `4 · record #{|Δ| ≥ t} for every candidate t`
- Return arrow: `× N`
- Arrow payloads (mono, riding the two feeds): `null_max (N,)` · `null_exceed (n_thr,)`
- Loop footnote: `The same loop also yields the uncorrected p = (#{|Δ_perm| ≥ |Δ_obs|} + 1) / (N + 1), offered as "Raw p".`
- Defaults line: `N = 5000 (app default, range 200–500 000) · α = 0.05 · library default N = 10 000` / `UI offers exactly three readings of one run: Max-stat FWER · Permutation-FDR · Raw p`
- Branch 1 heading: `Max-statistic FWER`
- Branch 1 axes: `max_w |Δ| in one permutation (L2-normalised, unitless)` · `count (n permutations)` · origin tick `0`
- Branch 1 threshold label: `(1 − α) quantile of the max-null = FWER threshold`
- Branch 1 rule: `significant iff |Δ_obs| > threshold`
- Branch 2 heading: `Permutation-FDR`
- Branch 2 axes: `candidate threshold t = the observed |Δ| values, ascending (L2-normalised, unitless)` · `count (n wavenumbers)`, ticks `0` and `668`
- Branch 2 curves: `R(t) — observed rejections` · `E[V](t) — expected null rejections`
- Branch 2 formula + rule: `FDR(t) = min(1, E[V](t) / max(R(t), 1))` / `t* = smallest t with FDR(t) ≤ α; significant iff |Δ_obs| ≥ t*`
- Shared schematic disclaimer, once, on the divider between the two branch plots: `SCHEMATIC — NOT MEASURED: both curves illustrate the rule, not a saved run.`
- Divergence note, right-aligned under Branch 2: `On one real 668-wavenumber run (Spearman correlate path): 373 FWER-significant, 528 FDR-significant.`
- Branch 3: `Benjamini-Hochberg (BH-FDR)` (struck through) / `BH assumes PRDS. L2's Σx² = 1 induces negative dependence and breaks it — plain BH is deliberately not offered.`
- Takeaway strip: `L2 normalisation forces Σx² = 1 across wavenumbers, so both corrections are read off the same permutation null — and plain Benjamini-Hochberg is deliberately not on the menu.`

**Deliberately omitted**

- The unit-sphere / geometry cartoon of `Σx² = 1` — the equation plus the clause "a band can rise only if others fall" does the same work in one line, and a sphere would be the seventh object.
- The worked FWER-vs-FDR divergence (`|Δ| = 0.001449` against a max-null threshold of `0.001643`, `RESEARCH_NOTEBOOK.md:1273, 1282-1284`) — real, but from the nuclear-vs-cytoplasm *band-class* test, not the 668-wavenumber test, so printing it here would imply the wrong scale; it belongs in speaker notes.
- The jointness evidence (an independent per-wavenumber shuffle inflates the FWER threshold from 1.979 to 2.395, `RESEARCH_NOTEBOOK.md:3213-3215`) — a second methodological claim, i.e. a second figure.
- The equivalence/TOST arm and the co-primary RAW/PREPROCESSED decision — adjacent Statistics figures own those.
- Every other preprocessing step (despike, arPLS baseline, Savitzky-Golay) — only the crop and the L2 step bear on this takeaway.
- The paired and correlation re-uses of the same machinery (`group_stats.py:496`, `correlation.py:105-127`, `storage_qc.py:295`) — true and worth saying aloud, but drawing three more consumers would bury the one claim.

**Data / assets needed**

**None — fully schematic.** Every drawn quantity is already verified in the repo: `configs/config.yaml:59-60` (`crop_enabled`, `crop_range: [370.0, 3100.0]`) and `:75-76` (`normalize_enabled: true`, `norm_method: "l2"`); `src/raman/imaging/preprocess.py:236-239` (the L2 step, zero-norm guarded to 1.0); `src/raman/analysis/group_stats.py:10-13` (the refusal, in the module docstring), `:89-99` (`_finalize`: raw p, FWER quantile, FDR search), `:146` (`n_perm = 10000` default), `:183, 198-208` (candidate thresholds and the loop); `src/raman/analysis/group_stats_panel.py:39-46` (the three-option dropdown and the UI defaults); `RESEARCH_NOTEBOOK.md:2211-2218` (1024 samples, ≈ −330 → +3806 cm⁻¹, the crop, 668 kept, no decimation), `:4698-4699` (373 / 528), `:10118-10122` ("Plain BH is deliberately not offered"); `docs/superpowers/specs/2026-07-05-group-stats-permutation-design.md:22, 97-98` (decision 3).

Three things the presenter must decide or supply: (1) **confirm the locator stage index** `S18 · RE-JOIN` against F19's final rail; (2) if a **real max-null histogram** is wanted instead of the schematic one, note that `PermResult` persists `fwer_threshold` but *not* `null_max` (`group_stats.py:34-50`), so it requires an instrumented re-run of `permutation_test` on a saved session and the exported array — until then the histogram stays `SCHEMATIC — NOT MEASURED`; (3) the app's on-screen disclosure string is a template, `Analysis: <lo>–<hi> cm⁻¹ (<N> points)` (`ask_panel.py:325-329`) — if the presenter wants the rendered values on the slide, they must be read off a real result, because `<lo>`/`<hi>` are the nearest retained detector samples, not exactly 370/3100.

**Prompt for a graphics AI**

Draw a flat 16:9 scientific slide (13.333 × 7.5 in) on white `#FFFFFF`, Inter type, code in JetBrains Mono, no 3D, no shadows, no gradients. Title top-left 28 pt semibold `#1F2937`: "668 simultaneous tests, two corrections, and why Benjamini-Hochberg is refused"; small grey `#5B6572` "STATISTICS" and "F44" top-right. Top quarter: a horizontal green `#17A81A` 14 %-tint funnel band, tall at left labelled "1024 native detector samples · ≈ −330 → +3806 cm⁻¹", narrowing at a waist labelled "crop_range: [370.0, 3100.0] cm⁻¹" to a shorter right segment labelled "668 tested wavenumbers", with two grey `#98A1AC` 45°-hatched wedges peeling off at the waist marked "356 samples dropped ✕". Inside the right segment: "no decimation · no binning · no resampling". A crimson `#C0392B` badge below reads "668 × 0.05 = 33.4 expected from pure noise". A full-width line follows: "Every spectrum is L2-normalised: Σ x(w)² = 1 — a band can rise only if others fall". Lower half: a grey panel at left titled "One permutation loop" with four boxed steps joined by arrows in a cycle marked "× N"; two grey arrows exit right to (top) a pale `#BFC6CF` right-skewed histogram with a solid purple `#6A3D9A` vertical line "(1 − α) quantile = FWER threshold", and (middle) two descending step curves with a dashed purple line at "t*". A dashed crimson arrow with an ✕ points to a struck-through box "Benjamini-Hochberg (BH-FDR)" reading "BH assumes PRDS; L2's Σx²=1 breaks it". Bottom strip: 3 px purple rule plus the sentence "L2 normalisation forces Σx² = 1 across wavenumbers, so both corrections are read off the same permutation null — and plain Benjamini-Hochberg is deliberately not on the menu."

---

### F45 — One cell, one vote: the within-cell paired design

**Section:** Statistics · **Priority:** core · **Type:** side-by-side: pooled points annotated "pseudoreplication → inflated significance" versus stacked per-cell difference vectors with sign-flip arrows generating the null

**Why this figure exists**
Every nuclear-vs-cytoplasm result in this project comes from thousands of Raman points sitting inside a few hundred cells — exactly the shape of data where the obvious analysis (pool all nuclear points against all cytoplasm points) manufactures significance from spatial autocorrelation rather than biology. The design spec refused that pooling in writing before any test was run: "Points inside one cell are correlated, so pooling all nuclear points against all cytoplasm points would pseudo-replicate and inflate significance" (`docs/superpowers/specs/2026-07-06-nuclear-cytoplasm-raman-design.md:30-31`). Without this figure a listener hears "259 cells, 668 wavenumbers" and silently assumes the n is the number of *points*, which makes every subsequent p-value unreadable. It also forces the presenter to state, out loud and once, what the experimental unit IS — the answer a committee will ask for about every experiment in the platform. The wrong-vs-right pairing is legible in about five seconds and transfers to any multi-point-per-object measurement.

**The one takeaway**
*Points inside a cell are not independent, so each cell is collapsed to one difference vector and sign-flipped — trading raw sample size for a valid null instead of pooling points into fake replicates.*

**What it must show**

- **The raw material, once**: four cell glyphs, each holding a nucleus and a handful of acquired Raman points, some inside the nucleus and some outside. Real numbers: `points_per_cell: 5` (`configs/config.yaml`, targeting block, as cited elsewhere in this deck) — draw 5 points per cell so the glyph is honest, not a decorative scatter.
- **Panel A, the refused analysis**: the same points dumped into two flat pooled columns, `All nuclear points` vs `All cytoplasm points`, with an `n` that is the *point* count, not the cell count. Spec-era scale for the pooled pool: `~5,330 points` (`…nuclear-cytoplasm-raman-design.md:14`, "the point-resolved spectra we already collect (~5,330 points)") — label it `~5,330 points (spec-era count)`, not a current figure. Per-run nuclear / cytoplasm point counts are printed by the app but never recorded in the repo → `[PLACEHOLDER — presenter to supply]`.
- **The verbatim indictment**: the spec sentence above, quoted on Panel A.
- **Panel B, the shipped analysis**: for each cell with ≥1 nuclear AND ≥1 cytoplasm point, `Δ_cell = mean(nuclear spectra) − mean(cytoplasm spectra)` — computed in `paired_cell_deltas`, `src/raman/imaging/nucleus_points.py:79-81` (the docstring form is at `src/raman/analysis/group_stats.py:436-438`). Four stacked Δ sparklines, one per cell, each labelled with its cell id.
- **The null generator**: each permutation flips every cell's sign independently — `signs = rng.choice([-1., 1.], size=n_cells)`; `d = np.abs((signs[:, None] * deltas).mean(0))` (`src/raman/analysis/group_stats.py:483-484`). Show one shuffle: a `+ − + −` column beside the four rows, with the `−` rows mirrored about their own zero line.
- **The gates and the honest bookkeeping**: `Requires ≥ 2 paired cells` (`group_stats.py:464-465`); cells that are all-nuclear or all-cytoplasm contribute no pair, are excluded, **and are counted** — the app's status line reads literally `N cells paired · N nuclear pts · N cytoplasm pts · K cells excluded (single-region).` (`src/raman/analysis/ask_panel.py:623-626`).
- **One real number**: `259 cells paired` on the operator's own session (`RESEARCH_NOTEBOOK.md:2276`, entry *2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure*). Tested window: `370–3100 cm⁻¹ (668 wavenumbers tested)` (`ask_panel.py:616-621`). Shuffle count: UI default `N = 5000` permutations, range 200–500 000 (`ask_panel.py:1275-1277`); the library default is `n_perm = 10000` (`group_stats.py:434`).
- **Sign convention, stated**: `Δ = nuclear − cytoplasm` (spec, "Sign convention").
- *Not required, do not draw*: the FWER/FDR corrections (F43/F44 own them), the effect size (rank-biserial, `group_stats.py:410-431`), and the equivalence arm.

**Layout**

13.333 × 7.5 in, 6+6 column split, single vertical divider — a 1 px `RULE` hairline at x = 6.67 in running from y = 1.30 to 6.45 in. Panel letters `A` and `B` at HEAD 600, outside each panel's top-left.

**Shared header row (both panels, y 1.30–2.35 in, ~20 % of body height).** Panel A's header holds four cell glyphs in a row (0.42 in wide each, 0.22 in gaps), each with a nucleus ellipse and 5 laser-spot disks — roughly 2 inside the nucleus, 3 outside, positions varying cell to cell. Panel B's header repeats the *identical* four cells at the same size and same point positions; the two rows must be pixel-copies of each other so the viewer sees that only the analysis differs, not the data. Under Panel B's row, an ANNOTATION line: `same 4 cells, same 20 points`.

**Panel A body (y 2.55–5.95 in, ~55 % of the panel).** A single 2 px `INK-2` dataflow arrow fans down from the four cells into two side-by-side columns of loose dots (a "pool" gesture: the cell outlines are *gone*). Left column ≈ 8 dots ringed `NUCLEUS`, header `All nuclear points`; right column ≈ 12 plain dots, header `All cytoplasm points`. Beneath the columns, a 2 px `PROBLEM` dashed arrow with a `✕` at its midpoint points at a small `PANEL`-filled box reading `p-value`; the arrow's label sits to its right. A `PROBLEM` badge sits at the panel's top-left of the body block.

**Panel B body (y 2.55–5.95 in).** Three sub-blocks, top to bottom, reading downward:
1. **Collapse** (y 2.55–3.05): four short `INK-2` dataflow arrows from the four cells, each landing on one row below, with the formula `Δ_cell = mean(nuclear) − mean(cytoplasm)` set once in ANNOTATION mono between the cells and the rows.
2. **The stack** (y 3.05–4.55): four Δ sparklines, each 3.6 in wide × 0.28 in tall, 0.10 in apart, each on its own 1 px `RULE` zero line, left-labelled `cell 12` / `cell 27` / `cell 41` / `cell 58` in ANNOTATION mono with `[PLACEHOLDER — presenter to supply real cell ids]` in the caption, and a vertical brace at the right reading `n = 259 cells (real session)`. To the left of the rows, a narrow column of sign chips: `+`, `−`, `+`, `−`, at LABEL weight in `INK`, with a 1.5 px `INK` causality arrow curving from the `−` chip to its row and the rows carrying a `−` drawn mirrored about their zero line.
3. **The null** (y 4.75–5.95): a compact histogram, 2.4 in wide × 0.95 in tall, x-axis `Null max |mean Δ| (L2-normalised, unitless)` with only min/max ticks, bars `NEUTRAL-2`, and one 2 px `INK` vertical line labelled `observed`. Above it: `× 5000 sign-flips`. A `FIX` badge sits at the top-left of this sub-block.

**Bottom-right locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip: standard 18-segment rail, the `RE-JOIN` group active, caption `S18 · RE-JOIN` — confirm against F19's master rail; F19 wins if the indices differ.

**Takeaway strip** at y 6.65 in, 3 px left rule in `FIX` `#0F766E`.

**Color & style application**

- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border on both panels; `PAPER` `#FFFFFF` canvas.
- **Cell glyph** (motif 1): 2 px `CELL-EDGE` `#E8B10A` outline, `BF` `#E9EBEE` fill, Huh7 near-circular (aspect ≈ 1.1). **Nucleus glyph** (motif 2): 1.5 px `NUCLEUS` `#00A6C0` stroke, `NUCLEUS` at 18 % tint fill.
- **Laser-spot glyph** (motif 3), acquired state: filled `RAMAN-532` `#17A81A` disk with a 1 px `PAPER` halo. Nuclear points additionally carry a 1.5 px `NUCLEUS` `#00A6C0` ring; cytoplasm points are plain green disks. Colour never carries this alone — position (inside vs outside the nucleus ellipse) and a direct text label carry it too. Annotate the point row `not to scale`. *(Deck deviation, deliberate: the app draws these magenta = nuclear / cyan = cytoplasm on the brightfield overlay, `ask_panel.py:600-604` and spec:130, but magenta is `FL2`-reserved deck-wide, so the ring encodes nuclear here.)*
- **Δ sparklines** (motif 4): 1.5 px `RAMAN-532` `#17A81A` polylines — a Δ of Raman spectra is still Raman. Never dashed (dashed green is reserved for `PREDICTED`); the sign flip is shown by mirroring the polyline about its zero line and by the `+`/`−` chip, not by restyling the stroke.
- **Panel A's failure**: `PROBLEM` `#C0392B` badge (0.26 in rounded square, white `!`) + the struck-out dashed `PROBLEM` arrow with `✕` (motif 7). Panel A's pooled dots are otherwise identical green disks — the point is that they *look* like independent replicates.
- **Panel B's fix**: `FIX` `#0F766E` badge with a white `✓` and `GUARD` in ANNOTATION caps. `FIX` teal appears only as this chip and the takeaway rule, so it never competes with `NUCLEUS` cyan as an area fill.
- Null histogram bars `NEUTRAL-2` `#BFC6CF`; observed line and all causality arrows `INK` `#1F2937`; dataflow arrows `INK-2` `#5B6572` with open 30° V-heads.
- Dark variant: swap to the §2.1 dark column and the dark hue column (`#3FD13F`, `#2FC7DD`, `#F5C534`, `#E8695B`, `#31A79D`); shapes, hatches and layout identical.

**Annotations & callouts**

- Title: `One cell, one vote: the within-cell paired design`
- Section tag (right, ANNOTATION caps): `STATISTICS` · Figure ID top-right: `F45`
- Panel A heading (HEAD): `Pool the points`
- Panel A column heads (LABEL): `All nuclear points` / `All cytoplasm points`
- Panel A counts (ANNOTATION): `~5,330 points (spec-era count)` and `n per group: [PLACEHOLDER — presenter to supply]`
- Panel A problem badge (LABEL, `PROBLEM`): `Pseudoreplication`
- Panel A quote (ANNOTATION, `INK-2`): `"Points inside one cell are correlated … would pseudo-replicate and inflate significance"`
- Panel A struck arrow label (ANNOTATION, `PROBLEM`): `inflated significance — n is points, not cells`
- Panel B heading (HEAD): `One difference vector per cell`
- Panel B sub-labels (ANNOTATION mono): `Δ_cell = mean(nuclear) − mean(cytoplasm)` · `Δ = nuclear − cytoplasm`
- Panel B row labels (ANNOTATION mono): `cell 12` `cell 27` `cell 41` `cell 58` — `[PLACEHOLDER — presenter to supply real cell ids]`
- Panel B brace (LABEL): `n = 259 cells paired (real session)`
- Panel B sign column head (ANNOTATION): `flip each cell's sign, independently`
- Panel B null head (ANNOTATION): `× 5000 sign-flips` · axis: `Null max |mean Δ| (L2-normalised, unitless)` · marker: `observed`
- Panel B fix badge: `GUARD` + (LABEL, `FIX`): `The cell is the experimental unit`
- Footer strip under Panel B (ANNOTATION, `INK-2`): `Requires ≥ 2 paired cells. Cells with only one region are excluded and counted: "N cells paired · N nuclear pts · N cytoplasm pts · K cells excluded (single-region)."`
- Window note (ANNOTATION, `INK-2`, bottom-left): `Tested: 370–3100 cm⁻¹ (668 wavenumbers)`
- Locator caption: `S18 · RE-JOIN`
- Takeaway: `Points inside a cell are not independent — collapse each cell to one difference vector and sign-flip it, trading sample size for a valid null.`

**Deliberately omitted**

- FWER / FDR correction branches — F43 and F44 own multiplicity; showing it here would double the takeaway.
- The rank-biserial effect size (`group_stats.py:410-431`) — a second methodological point, so a second figure.
- The equivalence / TOST arm of the same panel — different claim, different figure.
- The nucleus-segmentation step that produces the mask — upstream, and the point labels are taken as given here.
- Real spectral shape in the Δ sparklines — they are schematic stand-ins for "a difference vector", so they carry no wavenumber axis and no measured claim.

**Data / assets needed**

- **Fully schematic except three numbers.** `259 cells paired` is real (`RESEARCH_NOTEBOOK.md:2276`); `370–3100 cm⁻¹ / 668 wavenumbers` is real (`configs/config.yaml` crop + `src/raman/analysis/ask_panel.py:616-621`); `N = 5000` is the shipped UI default (`ask_panel.py:1275-1277`).
- **Presenter must re-run and supply**: the per-run `n nuclear pts`, `n cytoplasm pts` and `K cells excluded (single-region)` from the Ask tab → Nuclear vs cytoplasm status line (`src/raman/analysis/ask_panel.py:623-626`); these are printed by the app but not recorded anywhere in the repo. Also the four real cell ids if the Δ rows are to be labelled truthfully.
- **Optional, strongly recommended**: a screenshot crop of the labelled-point overlay on the brightfield (Targeting Setup, "Show nuclear/cytoplasm points") as a 0.6 in inset proving the labels are spatial, not assumed — `src/raman/analysis/ask_panel.py:628-630`, spec §"three units + one overlay".
- The Δ sparkline shapes are illustrative; if any is drawn from real data, add `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` to the ones that are not.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, two equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders, labelled `A` and `B` outside their top-left corners. Title top-left in Inter 28 pt: "One cell, one vote: the within-cell paired design"; `STATISTICS` and `F45` at top-right. Both panels open with the SAME row of four near-circular cell outlines (2 px `#E8B10A`, fill `#E9EBEE`), each containing a small ellipse (1.5 px `#00A6C0`, 18 % tint fill) and five filled green `#17A81A` dots — two inside the ellipse carry a `#00A6C0` ring. Panel A ("Pool the points"): grey `#5B6572` arrows fan the dots into two loose columns, "All nuclear points" and "All cytoplasm points", the cell outlines gone; a red `#C0392B` badge reads "Pseudoreplication" and a dashed red arrow with a ✕ points to a small box "p-value", labelled "inflated significance — n is points, not cells". Panel B ("One difference vector per cell"): four green sparkline rows on grey zero lines, labelled cell ids, a `+ − + −` column of sign chips with the `−` rows mirrored, "× 5000 sign-flips", and a small grey `#BFC6CF` histogram with one dark `#1F2937` "observed" line. Teal `#0F766E` badge: "The cell is the experimental unit". Bottom strip, 3 px teal rule: "Points inside a cell are not independent — collapse each cell to one difference vector and sign-flip it, trading sample size for a valid null." No 3D, no shadows, no icons.

---

### F46 — "Not significant" is not "the same": four verdicts from a CI and a margin

**Section:** Statistics · **Priority:** core · **Type:** number line with a ±margin band and four stacked bootstrap-CI bars, each labelled with its verdict, plus a compact 2×2 outcome table and a "how the margin was chosen" box

**Why this figure exists**

This platform makes claims in both directions — *this band differs between live and dead cells*, and *the nuclear and cytoplasmic spectra are the same here* — and only one of those two claims is reachable by a permutation test. A non-significant permutation result can only ever mean "we failed to reject", yet in a talk it is heard as "no difference", which would let the audience read the project's own null results as positive evidence of sameness. That misreading is exactly what the Ask tab's equivalence arm was built to prevent: `equivalence_test` / `paired_equivalence_test` in `src/raman/analysis/group_stats.py` implement TOST via the CI duality, exposed as a "Test For A Difference / Test For Equivalence" question toggle (`ask_panel.py:1196-1197`). Without this figure the presenter has to defend three product decisions in prose — why the CI is 90 % and not 95 %, why the margin is a Cohen's d and not a raw number, and why the FWER/FDR dropdown vanishes in equivalence mode — and each of those lands as an apology instead of as literacy. With it, the whole Statistics section has one reusable decision rule the audience can apply to every later result.

**The one takeaway**

*A confidence interval read against a justified margin gives four distinct verdicts, and only the equivalence arm can ever support "the same" — the underpowered case is "not established", never "no difference".*

**What it must show**

- **One horizontal difference axis**, title `Δ = mean(B) − mean(A) (multiples of the equivalence margin m)`. The axis is deliberately in *margin units* because the four cases are illustrative; the app's own axis reads `Δ = B − A (×0.001) ± margin` (`ask_panel.py:826`) in baseline-subtracted, L2-normalised residual units, which is stated as a footnote, not drawn.
- **The ±margin band**, drawn once, spanning the full panel height, edges dotted, labelled `−m` and `+m`. This is the band `(−margin, +margin)` from `group_stats.py:292`.
- **Four stacked bootstrap-CI bars**, top → bottom, each with a point-estimate marker and its verdict spelled out in words:
  1. `SIGNIFICANT — a real difference` · CI wholly outside +m (schematic span +1.4 m to +2.6 m).
  2. `EQUIVALENT — same within ±m` · CI wholly inside the band and containing 0 (schematic −0.45 m to +0.50 m).
  3. `BOTH — different, but trivially so` · CI excludes 0 *and* sits inside the band (schematic +0.15 m to +0.75 m).
  4. `NEITHER — not established` · CI wider than the band and straddling 0 (schematic −2.2 m to +2.4 m).
  All four spans are **schematic**; the panel carries `SCHEMATIC — NOT MEASURED` per §1.8.
- **The decision rule, printed literally**: `equivalent  ⇔  CI wholly inside (−m, +m)` — this is `equiv_sig = (ci_lo > -marg) & (ci_hi < marg)` (`src/raman/analysis/group_stats.py:292`, and identically at `:343` for the paired form). The plotted rule and the computed rule are pinned together by `test_equivalence_flags_quiet_bands_and_not_the_shifted_ones`, which asserts `np.array_equal(inside, r.equiv_sig)` (`test_group_stats.py:347-349`).
- **The CI level, stated on the axis, not assumed**: `90 % bootstrap CI (1 − 2α, α = 0.05)` — `level = max(0.0, min(1.0, 1.0 - 2.0 * float(alpha)))` (`group_stats.py:287`). A presenter who says "95 %" here is wrong; the difference arm's optional CI *is* 95 % (`_bootstrap_delta_ci(..., level=0.95)`, `group_stats.py:122`), which is precisely why the level must be printed.
- **A 2×2 outcome table** with the two questions as its axes: rows `CI excludes 0?` (Yes / No), columns `CI inside ±m?` (Yes / No), the four cells naming the four verdicts and cross-referencing bars ①–④.
- **A "how the margin was chosen" box**, five lines, all verified:
  - `Default: Cohen's d = 0.20` (Lakens 2017 "small") — UI default `sp.setValue(0.20)`, range 0.01–3.0, 2 decimals (`ask_panel.py:124-125`).
  - `Standardised per wavenumber: half-width = d × pooled within-group SD` (`group_stats.py:276-281`); paired form uses the SD of the per-cell nuclear−cytoplasm deltas (`group_stats.py:333-335`).
  - `Alternative: raw Δ, default 0.001` (range 0.0001–0.5, 5 decimals; `ask_panel.py:115-117`) — because on L2-normalised, baseline-subtracted spectra the Δ scale is ~1e-3, so a fixed absolute margin would be the wrong order of magnitude.
  - `No Raman / cell-imaging convention exists` — a four-angle literature search on 2026-07-18 found the field tests for difference, not equivalence; anchors are d = 0.2 (strict) / 0.3 (Lakens' worked example) / 0.5 (lenient), with Lakens 2017/2018 deprecating benchmarks in favour of a justified SESOI (`RESEARCH_NOTEBOOK.md:2245-2258`).
  - `Zero within-group SD ⇒ margin = NaN ⇒ NOT equivalent` (`group_stats.py:282`) — never fabricated as equivalent despite Δ ≈ 0.
- **The honesty label, verbatim in the figure**: v1 equivalence is per-wavenumber and **not** corrected across the spectrum, and the FWER/FDR dropdown is hidden in equivalence mode because it does not apply (`ask_panel.py:72` `corr_combo.setVisible(not is_equiv)`; `group_stats.py:245-247`).
- **Two real anchors** (the only measured numbers on the slide):
  - Bar ④: `n = 8 per group, 30 truly-null wavenumbers, d = 0.20, 1 000 bootstraps → 0 of 30 declared equivalent` — `test_underpowered_study_cannot_declare_equivalence` (`test_group_stats.py:360-366`, data helper `_equiv_data` at `:328`).
  - Provenance line: `Real run — Nuclear vs cytoplasm: 259 cells paired; EQUIVALENT at 365 of 668 wavenumbers (Cohen's d = 0.5)` (`RESEARCH_NOTEBOOK.md:2275-2277`; the app's header string is built at `ask_panel.py:710-713`).
- **Not to be drawn:** any numeric Δ, any p-value, any wavenumber axis, any spectrum. The bars are cases, not data.

**Layout**

Canvas 13.333 × 7.5 in. Title band y 0.45–1.20: `"Not significant" is not "the same": four verdicts from a CI and a margin` at TITLE (28 pt/600), left-aligned x = 0.55; `STATISTICS` right-aligned ANNOTATION caps `INK-2` on the same baseline; `F46` in ANNOTATION mono `INK-2` directly above at the right margin. Body y 1.30–6.55. An 8 + 4 column split.

**Panel A — the number line (x 0.55–8.62, y 1.30–6.55; ≈ 62 % of the body).** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding.
- Plot area x 1.55–8.30 (a 1.00 in left stub carries the row labels), y 1.75–5.60. Axis maps −3 m → x = 1.55 and +3 m → x = 8.30 (1.125 in per m). Ticks at `−3m −2m −m 0 +m +2m +3m`, drawn *below* the plot area only (no top/right spines), tick labels ANNOTATION at y = 5.80, axis title `Δ = mean(B) − mean(A) (multiples of the equivalence margin m)` centred at y = 6.06 (LABEL). A second ANNOTATION line beneath it at y = 6.28: `bars = 90 % bootstrap CI on Δ (1 − 2α, α = 0.05)`.
- **The ±m band**: a vertical rectangle from x(−m) = 3.80 to x(+m) = 6.05, from y = 1.75 to y = 5.60, filled `EQUIV` `#E1D8EC`, its two edges dotted 1.5 px `SIG` `#6A3D9A`. Labels `−m` and `+m` sit on the band edges at y = 1.62 in ANNOTATION `SIG`.
- **Zero rule**: 1 px `INK-2` dashed vertical at x = 4.925, label `0` at the tick row.
- **Four CI lanes**, each 0.80 in tall, centres at y = 2.25 / 3.10 / 3.95 / 4.80. Each lane is one horizontal bar 0.26 in tall with 1.5 px end caps 0.16 in tall, plus a point-estimate marker at its centre. Reading order top → bottom is **① different · ② equivalent · ③ both · ④ neither**, i.e. the two "clean" verdicts first, then the two that need explaining.
- **Row labels** in the left stub (x 0.73–1.50, right-aligned, LABEL 16 pt/500, in each verdict's own colour): `① DIFFERENT`, `② EQUIVALENT`, `③ BOTH`, `④ NEITHER`. Directly beneath each, ANNOTATION `INK-2`: `CI outside ±m` / `CI inside ±m` / `excludes 0, inside ±m` / `CI wider than ±m`.
- **In-place verdict sentences** at ANNOTATION, right of each bar where space allows, else immediately above it: `a real difference`, `same within ±m`, `different, but trivially so`, `not established — NOT evidence of no difference`. The fourth is the longest and the most important; give it the full width it needs.
- `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` at the plot area's top-left (x = 1.62, y = 1.90). Bar ④ additionally carries the real underpowered-test numbers in ANNOTATION directly under its bar.

**Panel B — the 2×2 outcome table (x 8.87–12.78, y 1.30–3.55; ≈ 15 % of the body).** No panel fill; 1 px `RULE` table rules only. Column header row at the top: blank corner cell, then `CI inside ±m: YES` and `CI inside ±m: NO` (ANNOTATION caps, `INK`). Row headers at the left: `CI excludes 0: YES` and `CI excludes 0: NO`. Four data cells, each 1.55 × 0.72 in, filled with the verdict's exact encoding from §2.3 and carrying two lines: the verdict word (LABEL 16 pt/500) and the bar reference (ANNOTATION). Cell order: top-left = `BOTH ③`, top-right = `DIFFERENT ①`, bottom-left = `EQUIVALENT ②`, bottom-right = `NEITHER ④`. A single ANNOTATION line under the table, `INK-2`: `The app runs one question at a time — the toggle is difference OR equivalence, so this table is the joint reading of both arms.`

**Panel C — "How the margin was chosen" (x 8.87–12.78, y 3.81–5.83; ≈ 13 % of the body).** `PANEL` fill, 1 px `RULE` border, a 3 px `SIG` left accent bar. Heading `How the margin was chosen` (HEAD 20 pt/600). Five bullet lines at LABEL/ANNOTATION mix, each one line, with the machine strings (`cohens_d`, `0.20`, `0.001`, `group_stats.py`) in JetBrains Mono at the same size.

**Locator inset (x 10.18–12.78, y 5.93–6.45).** 18-segment rail per §5; fill the RE-JOIN group's final segment `SOFTWARE` `#46618C` with a 1 px `INK` outline. Caption `S18 · RE-JOIN` — F20's rail assigns `RE-JOIN S16–S18 = parse name · ingest choke-point · statistics`; confirm the exact index against F19 before export, F19 wins.

**Takeaway strip** y 6.65–7.10: 3 px left rule in `SIG` `#6A3D9A`, then the takeaway sentence in HEAD 20 pt/600 `INK`.

**Color & style application**

- `SIG` `#6A3D9A` — verdict ① and the significance half of ③; solid fill bar + filled disk marker. Also the band edges, the Panel C accent bar, and the takeaway rule (it is the figure's dominant semantic colour).
- `EQUIV` `#E1D8EC` (SIG at 22 % tint) — the ±m band fill and verdict ②'s bar fill, which carries a 1.5 px `#6A3D9A` outline and an **open ring** marker so it separates from the band it sits inside. Per §2.3, EQUIV is never drawn without the band.
- Verdict ③ `SIG+EQUIV` — solid `#6A3D9A` fill overlaid with a **−45° hatch** in `#E1D8EC`, filled disk marker. *(Design-system conflict to resolve once, deck-wide: §2.3 describes this hatch as 45°, while §3's fixed hatch table reserves 45° for `EXCLUDED` and assigns −45° to equivalent-and-significant. This brief follows §3, since 45° must stay unambiguous.)*
- `INCONCL` `#F5F7FA` fill + 1.5 px `NEUTRAL-3` `#98A1AC` **dotted** outline — verdict ④, with an open ring marker. Its dotted stroke is the redundant encoding; it must survive greyscale on the white ground.
- `NS` `#BFC6CF` — used only for the two "NO" header words in Panel B, never for a bar.
- `INK` `#1F2937` type and table rules; `INK-2` `#5B6572` for ticks, units, the zero rule, the schematic disclaimer and all provenance lines; `RULE` `#C7CDD6` hairlines; `PANEL` `#F5F7FA` panel fills; `PAPER` `#FFFFFF` canvas. Dark variant swaps to `#12161B` / `#1B2129` / `#39414B` / `#EDEFF2` / `#A6AEB8` and `SIG` → `#A87CD6`, `EQUIV` → `#3A2B4D`, with hatch and dash patterns unchanged.
- **Motifs reused:** none of the physical motifs (§6.1–6.6) appear — this is a pure statistical-register figure. The only recurring element is the §5 locator rail. No cell glyph, no laser spot, no spectrum sparkline.
- **Redundant encoding audit:** every verdict is separable by fill state (solid / tint / hatched / empty-dotted), by marker (filled disk / open ring), by lane position, and by a spelled-out word. Colour alone carries nothing. Greyscale: solid `#6A3D9A` (L*≈40) vs tint `#E1D8EC` (L*≈88) vs near-white `#F5F7FA` (L*≈97) — all pairs exceed the 25 L* floor.
- **Provenance note (one ANNOTATION line, bottom-left of Panel A):** `App plot uses teal = equivalent / grey = not established (diff_display.py); this slide uses the deck's statistical register.` The app's `COLOR_EQUIV = (0, 158, 115)` and `COLOR_NOT_EQUIV = (150, 150, 150)` (`src/raman/analysis/diff_display.py:72-76`) deliberately invert the difference plot's palette, and green is hard-reserved for 532 nm in this deck — so the colours differ from any screenshot and the difference is disclosed rather than hidden.

**Annotations & callouts**

- Title: `"Not significant" is not "the same": four verdicts from a CI and a margin`
- Axis title: `Δ = mean(B) − mean(A) (multiples of the equivalence margin m)`
- Axis subtitle: `bars = 90 % bootstrap CI on Δ (1 − 2α, α = 0.05)`
- Ticks: `−3m` `−2m` `−m` `0` `+m` `+2m` `+3m`
- Band edges: `−m` · `+m`
- Row labels / sublabels: `① DIFFERENT` / `CI outside ±m` · `② EQUIVALENT` / `CI inside ±m` · `③ BOTH` / `excludes 0, inside ±m` · `④ NEITHER` / `CI wider than ±m`
- Bar sentences: `a real difference` · `same within ±m` · `different, but trivially so` · `not established — NOT evidence of no difference`
- Rule callout in Panel A: `equivalent ⇔ CI wholly inside (−m, +m)`
- Under bar ④: `n = 8/group · 30 truly-null wavenumbers · d = 0.20 · 1 000 bootstraps → 0 of 30 equivalent`
- Panel A disclaimer: `SCHEMATIC — NOT MEASURED`
- Panel A provenance: `Real run — Nuclear vs cytoplasm: 259 cells paired; EQUIVALENT at 365 of 668 wavenumbers (Cohen's d = 0.5)`
- Panel A colour note: `App plot uses teal = equivalent / grey = not established (diff_display.py); this slide uses the deck's statistical register.`
- Panel B headers: `CI inside ±m: YES` · `CI inside ±m: NO` · `CI excludes 0: YES` · `CI excludes 0: NO`
- Panel B cells: `BOTH ③` · `DIFFERENT ①` · `EQUIVALENT ②` · `NEITHER ④`
- Panel B footnote: `The app runs one question at a time — the toggle is difference OR equivalence, so this table is the joint reading of both arms.`
- Panel C heading: `How the margin was chosen`
- Panel C lines: `Default Cohen's d = 0.20 (Lakens 2017 "small")` · `Half-width = d × pooled within-group SD, per wavenumber` · `Or raw Δ, default 0.001 (L2-residual units)` · `No Raman convention exists — justify a SESOI; report 0.2 and 0.5 as a pair` · `Zero within-group SD ⇒ margin undefined ⇒ NOT equivalent`
- Honesty line (full width, directly under Panel C or along Panel A's bottom edge): `v1 equivalence is PER-WAVENUMBER and NOT corrected across the spectrum — the FWER/FDR control is hidden here because it does not apply.`
- Locator caption: `S18 · RE-JOIN`
- Takeaway: `A confidence interval read against a justified margin gives four verdicts — and only the equivalence arm can ever say "the same".`

**Deliberately omitted**

- Any p-value, asterisk ladder or `n.s.` marker — the figure's whole argument is that the interval, not the star, carries the information.
- A wavenumber axis or a spectrum trace — this is the decision rule for *one* wavenumber; the spectrum-wide view is a different figure.
- The TOST algebra (two one-sided tests, `t₁`/`t₂`, their p-values) — the CI duality is the implemented rule and one drawn band beats two inequalities.
- A power curve or sample-size nomogram — it would double the object count and shift the takeaway from "four verdicts" to "get more cells".
- The paired vs unpaired distinction — both forms share this identical rule (`group_stats.py:292` and `:343`); the standardiser difference belongs in speaker notes.
- Screenshots of the Ask tab's toggle, spin boxes and legend — UI chrome is banned by §7 and the panel's block structure adds nothing here.

**Data / assets needed**

Fully schematic — **no export, screenshot or plot file required**, and no session data. Every number on the slide is already verified in the repo: `src/raman/analysis/group_stats.py:276-292` (margin construction, CI level, decision rule) and `:333-343` (paired form); `src/raman/analysis/ask_panel.py:63-72` (bootstraps relabel, correction dropdown hidden), `:107-131` (margin-kind spin config and tooltips), `:710-713` and `:826-834` (header and status strings); `src/raman/analysis/test_group_stats.py:328` and `:347-349`, `:360-366`, `:369-375` (rule pinned to plot, underpowered case, monotonicity); `src/raman/analysis/diff_display.py:72-76` (app palette); `RESEARCH_NOTEBOOK.md:2205-2277` (the 2026-07-18 equivalence entry, margin rationale, literature check, real result). **Line-number correction for whoever reuses the source cards:** the research material cited notebook lines 2096–2136 and 2154–2197 for these facts; the entry now lives at **2205–2277** (the notebook is newest-first and has grown since). The presenter must supply exactly two things, drawn until then as `[PLACEHOLDER — presenter to supply]`: (1) the **SESOI justification sentence** — what size of spectral difference is biologically negligible for the comparison shown on the slide, which the repo deliberately does not decide (the code offers 0.2 / 0.5 as a sensitivity pair and the tooltip says to justify it); and (2) the **locator stage index** confirmed against F19's canonical S1–S18 rail.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide on white `#FFFFFF`, Inter typeface, no shadows, no 3D, no gradients. Top-left title at 28 pt: `"Not significant" is not "the same": four verdicts from a CI and a margin`; right-aligned `STATISTICS` and `F46` in grey `#5B6572`. Left two-thirds: a light `#F5F7FA` panel containing one horizontal axis labelled `Δ = mean(B) − mean(A) (multiples of the equivalence margin m)` with ticks `−3m −2m −m 0 +m +2m +3m`, and subtitle `bars = 90 % bootstrap CI on Δ (1 − 2α, α = 0.05)`. Behind the plot, a vertical band from `−m` to `+m` filled `#E1D8EC` with dotted `#6A3D9A` edges; a dashed grey vertical rule at 0. Four horizontal capped CI bars stacked top to bottom: (1) solid `#6A3D9A` bar entirely right of `+m`, labelled `① DIFFERENT — a real difference`; (2) `#E1D8EC` bar with a `#6A3D9A` outline and open circle marker, entirely inside the band, labelled `② EQUIVALENT — same within ±m`; (3) solid `#6A3D9A` bar with −45° `#E1D8EC` hatching, inside the band but not touching 0, labelled `③ BOTH — different, but trivially so`; (4) near-white `#F5F7FA` bar with a dotted `#98A1AC` outline, much wider than the band and crossing 0, labelled `④ NEITHER — not established, NOT evidence of no difference`. Print `SCHEMATIC — NOT MEASURED` in small grey type inside the plot. Right third, top: a 2×2 table with headers `CI excludes 0: YES/NO` and `CI inside ±m: YES/NO`, cells `BOTH ③`, `DIFFERENT ①`, `EQUIVALENT ②`, `NEITHER ④`, each filled with its matching style. Right third, below: a bordered box headed `How the margin was chosen` with five short lines including `Default Cohen's d = 0.20 (Lakens 2017 "small")` and `No Raman convention exists — justify a SESOI`. Bottom: a 3 px `#6A3D9A` rule and the sentence `A confidence interval read against a justified margin gives four verdicts — and only the equivalence arm can ever say "the same".` Smallest type 13 pt.

---

> **REVISION: MERGE→F46** — F47's 2x2 (significant x equivalent-within-margin) is literally F46's CI-against-margin object. Teach the verdict grammar once, then reuse it in F67 and F48.

### F47 — The stain-artifact gate: is the model learning the stain?

**Section:** Statistics · **Priority:** core · **Type:** 2×2 verdict matrix (significant? × equivalent within ±Δ?) wired to a per-wavenumber verdict strip along a schematic spectrum

**Why this figure exists**

Virtual staining predicts a fluorescent readout from a label-free Raman spectrum, so it can succeed for the wrong reason: the model learns the dye's or the fixative's *own* spectral footprint — a feature that is **absent at deployment**, because deployment cells are unstained (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:153`). That is the first thing a skeptical reviewer probes, and the reflexive defence — "we ran a difference test and nothing came up significant" — is exactly the answer that fails, because a non-significant test cannot establish absence; it may just be underpowered (`ml-tab-design.md:157`). F17 shows the *experiment* that supplies the stained/unstained arms; F47 shows the **decision logic** those arms feed. It is where the equivalence machinery introduced on the previous slide stops being a statistical nicety and becomes the thing that separates "demonstrated clean" from "we didn't look hard enough."

**The one takeaway**

*Two tests, four verdicts: "not significant" alone can mean clean or merely underpowered, so this gate is built so it can never report the second as the first.*

**What it must show**

- **The two arms being compared.** Stained cells versus **paired, same-batch unstained control** cells — an experimental-design constraint that cannot be retrofitted (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:376-379`, gap 21; within-batch block-restricted permutation at `:492-494`, task 4.M3).
- **Test 1 — DETECTION (the rows).** Two-tailed per-wavenumber permutation test, **N = 10,000**, **α = 0.05**, run over the **entire** spectrum because a stain's footprint location is not known a priori. At the crop gate it uses the **more sensitive permutation-FDR** (`group_stats.fdr_sig`), **not** the conservative max-stat FWER: the costs are asymmetric — a retained artifact poisons every downstream prediction, a wrongly cropped band only loses a little signal (`ml-tab-design.md:155-156`; `src/raman/analysis/group_stats.py:146` function default `n_perm=10000`, field at `:40`, FDR computed `:93-101`).
- **Test 2 — CERTIFICATION (the columns).** Per-wavenumber **equivalence (TOST) via the CI duality**: equivalent where the bootstrap CI on the stained−unstained difference lies entirely inside **±Δ**. Literal rule in shipped code: `equiv_sig = (ci_lo > -marg) & (ci_hi < marg)` (`group_stats.py:292`). **The CI is 90 %, not 95 %** — `level = 1 − 2α` (`group_stats.py:287`), which is the TOST duality and a common misread. `n_boot` default **2000** (`group_stats.py:225`).
- **Δ is pre-registered once and never tuned to results:** **Δ = 0.2 × per-wavenumber biological SD**, in post-preprocessing **L2-normalised** units (`ml-tab-design.md:158`; plan task 4.M1 at `:483-486`). *Verified implementation note:* this is exactly `equivalence_test(margin_kind="cohens_d", margin=0.20)`, whose per-wavenumber half-width is `0.20 × pooled within-group SD` (`group_stats.py:276-283`) — the shipped code already realises the pre-registered margin; no new machinery is needed. Its numeric value in L2 units is `[PLACEHOLDER — presenter to supply]`.
- **The four verdicts, in these exact words** (`ml-tab-design.md:160`): **certified clean** · **artifact confirmed** (significant *and* not equivalent → crop candidate) · **negligible difference** (significant but < Δ → do **not** crop) · **underpowered** (neither → inconclusive, **never** silently called clean).
- **The real axis.** Tested window = the pipeline's single contiguous crop `crop_range: [370.0, 3100.0]` cm⁻¹ (`configs/config.yaml:60`), which retains **668 of the 1024 native detector samples** — no decimation.
- **Multiplicity, handled asymmetrically.** Detection controls false alarms with FDR across the wavenumbers; certification relies on the **union-intersection** property — a whole-spectrum clean claim holds only if *every* wavenumber passes, which is already conservative, so no inflation correction (`ml-tab-design.md:159`). **Correction to any looser phrasing:** the equivalence test itself is explicitly **per-wavenumber and uncorrected** — "Callers must label it as uncorrected" (`group_stats.py:245-248`). The union-intersection argument licenses the *global* certificate only, and the strip label must say so.
- **Pre-registered expectation, not an assumption.** For this project's live/dead stain, Thermo **Fixable Blue** (UV-excited, ~350 nm ex / ~450 nm em, spectrally separate from 532 nm Raman): expected **certified clean, empty mask — demonstrated, not assumed** (`ml-tab-design.md:160`; `RESEARCH_NOTEBOOK.md:9710`).
- **Order of evidence.** Confirm an artifact exists → only then build a mask → trust it cross-batch only at **≥ 2 batches** (`ml-tab-design.md:153`, `:181`).
- **Honest build status, on the slide.** The two component tests are **BUILT** (`group_stats.permutation_test`, `group_stats.equivalence_test`). The four-verdict gate is **SPECIFIED, NOT BUILT** — there is no `src/raman/ml/` package (`ls src/raman/` returns `core, session, imaging, analysis, targeting, app`) and a repo-wide grep of `src/` for a stain-artifact module returns no hits. **No stained-versus-unstained screen result exists yet.**
- **Unverified → draw as `[PLACEHOLDER — presenter to supply]`:** cells per arm (stained / unstained), the numeric Δ, and every per-verdict wavenumber count.

**Layout**

Two panels, **5 + 7 column split**, reading left → right: the logic, then the logic painted onto the spectrum.

**Panel A — "Two tests" (cols 1–5, x 0.55–5.53 in), ≈ 40 % of the body.**
- y 1.30–1.66: a one-line comparison header — a 0.30 in fluorescence-tile square (FL1 at 35 % tint, 1 px FL1 border) labelled `Stained`, an `n` dash, and a 0.30 in BLANK square (no fill, 1.5 px dashed `INK-2` outline) labelled `Unstained control (same batch)`.
- y 1.75–2.10: column header pair, spanning the matrix width.
- y 2.15–4.75: the **2×2 matrix**, cells 1.82 × 1.30 in, x 1.70–5.35 (row labels live in x 0.55–1.65). 1 px `RULE` cell borders, no shadow. Top row = **Significant**, bottom row = **Not significant**; left column = **Equivalent within ±Δ**, right column = **Not established**. Cell contents: top-left `NEGLIGIBLE DIFFERENCE`, top-right `ARTIFACT CONFIRMED`, bottom-left `CERTIFIED CLEAN`, bottom-right `UNDERPOWERED`. Each cell carries its verdict word in LABEL caps plus one ANNOTATION consequence line.
- y 4.85–5.10: a **bracket under the bottom row only**, drawn 2 px `PROBLEM` with a `✕` at its midpoint, carrying the figure's argument in one ANNOTATION line.
- y 5.25–5.60: the Δ definition line, ANNOTATION, `INK-2`.
- y 5.75–6.00: the two-part status line (see Annotations).

**Panel B — "…screened at every wavenumber" (cols 6–12, x 5.83–12.78 in), ≈ 60 %.**
- y 1.75–3.70: a **schematic Raman spectrum**, single 1.5 px `RAMAN-532` **dashed** polyline (dashed because it is not measured), no fill, no axis box, no top/right spines. y-axis title `Intensity (L2-normalised, unitless)`, no y ticks (shape is the only content). The words `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` sit inside the plot area, upper right.
- y 3.85–4.20: the **per-wavenumber verdict strip**, 0.35 in tall, exactly x-aligned to the spectrum. It is painted in runs of the four verdict fills: predominantly `certified clean`, one narrow `artifact confirmed` run, two short `underpowered` runs near the low- and high-wavenumber ends, one thin `negligible difference` run.
- y 4.25–4.70: the shared **x axis**, `Raman shift (cm⁻¹)`, range **370–3100**, exactly five ticks: `370 · 1000 · 1800 · 2600 · 3100`. Beneath it: `668 wavenumbers tested · equivalence is per-wavenumber, uncorrected`.
- y 4.85–5.90: four in-place strip labels, each in its own verdict colour at LABEL weight, with a 1 px `INK-2` leader to its run. **One** 2 px `INK` causality arrow runs from the Panel A `ARTIFACT CONFIRMED` cell to the artifact run on the strip — this is the only cross-panel wire; the shared fills do the rest of the wiring.
- **Locator inset**, bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y 6.55: 18-segment rail, the **MODEL**-phase group filled `SOFTWARE`, caption `S## · MODEL` — copy the stage number from F19's master rail; do not invent one. Panel B content must stop above y 5.90 so the inset area stays clear.
- **Takeaway strip** from y 6.65, 3 px left rule in `SIG` `#6A3D9A`.

**Color & style application**

- `SIG` `#6A3D9A` solid = **artifact confirmed** (top-right cell + its strip run). Reserved statistical purple, the figure's dominant semantic colour, so it also strokes the takeaway rule.
- `SIG` `#6A3D9A` fill with **−45° `EQUIV`-tint `#E1D8EC` hatch** = **negligible difference** (significant *and* equivalent). −45° is the fixed hatch angle for equivalent-and-significant (45° is reserved for excluded and must not appear here).
- `EQUIV` `#E1D8EC` = **certified clean**, always paired with the drawn `±Δ` in the column header.
- `INCONCL` `#F5F7FA` fill + `NEUTRAL-3` `#98A1AC` **dotted** outline = **underpowered**. Its emptiness is the encoding — deliberately the least ink on the page.
- `NS` `#BFC6CF` is *not* used as a cell fill; it appears only as the 1 px stroke weight cue on the "Not significant" row label, so the four verdict fills stay unambiguous.
- `RAMAN-532` `#17A81A`, dashed, = the schematic spectrum (Raman is the input modality). `FL1` `#2E74D9` at 35 % tint = the stained arm tile only, never a data mark. `BLANK` (dashed `#5B6572`, no fill) = the unstained control.
- `PROBLEM` `#C0392B` = the bottom-row bracket and its `✕` only — the failure mode being prevented. It never sits adjacent to a green data mark of the same shape.
- `INK` `#1F2937` type and the single causality arrow; `INK-2` `#5B6572` annotation, units, leaders; `RULE` `#C7CDD6` cell borders; `PANEL` `#F5F7FA` panel fill; `SOFTWARE` `#46618C` for the locator's active segments and the BUILT half of the status stripe; `NEUTRAL-3` `#98A1AC` **vertical hatch** for the SPECIFIED-NOT-BUILT half.
- Motifs reused: **spectrum sparkline** (Panel B, at full plot scale), **fluorescence-tile**, **BLANK**, **causality arrow**, **build-status stripe**. No cell glyph, no laser spot, no gate diamond — the 2×2 *is* the gate here.
- Dark variant: identical geometry, hatches, dashes and layout; swap base and semantic tokens to their dark-column values only.

**Annotations & callouts**

- Title: `The stain-artifact gate: is the model learning the stain?`
- Section tag / ID: `STATISTICS` · `F47`
- Panel A head: `A  Two tests → four verdicts`
- Panel A comparison header: `Stained` · `vs` · `Unstained control (same batch)`
- Column headers: `Equivalent within ±Δ  (TOST, 90 % bootstrap CI)` / `Not established`
- Row labels: `Significant  (permutation-FDR, α = 0.05, N = 10,000)` / `Not significant`
- Cells (verdict word, then one ANNOTATION line): `NEGLIGIBLE DIFFERENCE` / "real but smaller than Δ — do not crop" · `ARTIFACT CONFIRMED` / "crop candidate; mask decided in-fold, train-only" · `CERTIFIED CLEAN` / "positive evidence of smallness" · `UNDERPOWERED` / "inconclusive — needs more cells"
- Bottom-row bracket, in `PROBLEM`: `A difference test alone stops here and calls both cells "clean".`
- Δ line: `Δ = 0.2 × per-wavenumber biological SD (L2 units) — pre-registered before the data, never tuned. Δ = [PLACEHOLDER — presenter to supply]`
- Status line: `BUILT — group_stats.permutation_test / equivalence_test` (solid `SOFTWARE` stripe) · `SPECIFIED, NOT BUILT — four-verdict gate` (vertical-hatched `NEUTRAL-3` stripe)
- Panel B head: `B  …applied at every wavenumber, whole spectrum`
- Plot-area note: `SCHEMATIC — NOT MEASURED`
- Axes: `Raman shift (cm⁻¹)` · `Intensity (L2-normalised, unitless)`
- Under axis: `668 wavenumbers tested (crop 370–3100 cm⁻¹ of 1024 native) · equivalence is per-wavenumber, uncorrected`
- Strip labels: `certified clean — n = [PLACEHOLDER — presenter to supply]` · `artifact confirmed` · `negligible difference` · `underpowered`
- Expectation footnote: `Expected for Fixable Blue (UV-excited ~350/450 nm, separate from 532 nm): certified clean, empty mask — demonstrated, not assumed.`
- Takeaway: `Two tests, four verdicts: "not significant" alone can mean clean or merely underpowered, so the gate can never report the second as the first.`

**Deliberately omitted**

- The stained/unstained plate layout and well identities — that is F17's job; repeating it doubles the figure's takeaway.
- The Δ-versus-zero difference trace with its CI band — the number-line view already carries it on the previous slide (F41); here the verdict *is* the data mark.
- The masked-input preprocessing recipe (baseline → crop → L2 on retained columns) — a downstream consequence, not part of the verdict logic.
- The max-stat FWER branch — named once in text as the road not taken at this gate, never drawn, because a second correction on the axis invites the wrong comparison.
- Per-verdict wavenumber counts as bars or a pie — they do not exist yet and a schematic count would read as a result.

**Data / assets needed**

Fully schematic — **no measured data exists for this figure and none may be implied.** The spectrum shape is illustrative and must carry `SCHEMATIC — NOT MEASURED`; the verdict-strip pattern is illustrative. The presenter must supply, before the slide is shown: the numeric **Δ** in L2 units, the **cells per arm** (stained and unstained), and any **per-verdict wavenumber counts** — until then each is drawn as the literal string `[PLACEHOLDER — presenter to supply]` in ANNOTATION, `INK-2`. The locator caption's stage number must be copied from F19's finished S1–S18 rail. Verified sources, all read-only: `docs/superpowers/specs/2026-07-15-ml-tab-design.md:153-160,181`; `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:376-379,483-486,492-494`; `src/raman/analysis/group_stats.py:40,93-101,146,225,245-248,276-283,287,292`; `configs/config.yaml:60`; `RESEARCH_NOTEBOOK.md:9710`.

**Prompt for a graphics AI**

Flat vector slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter font, no shadows or gradients. Title top-left in 28 pt: "The stain-artifact gate: is the model learning the stain?"; "STATISTICS" and "F47" top-right in 13 pt `#5B6572`. Left panel (40 % width), heading "A Two tests → four verdicts": a 2×2 matrix with 1 px `#C7CDD6` borders. Rows "Significant (permutation-FDR, α = 0.05, N = 10,000)" and "Not significant"; columns "Equivalent within ±Δ (TOST, 90 % bootstrap CI)" and "Not established". Cells, clockwise from top-left: "NEGLIGIBLE DIFFERENCE" filled `#6A3D9A` with −45° `#E1D8EC` hatching; "ARTIFACT CONFIRMED" solid `#6A3D9A`, white text; "UNDERPOWERED" `#F5F7FA` fill with a dotted `#98A1AC` outline; "CERTIFIED CLEAN" solid `#E1D8EC`. Under the bottom row draw a 2 px `#C0392B` bracket with a ✕ and the line: A difference test alone stops here and calls both cells "clean". Right panel (60 %), heading "B …applied at every wavenumber, whole spectrum": a dashed 1.5 px `#17A81A` schematic spectrum labelled "SCHEMATIC — NOT MEASURED", and directly beneath it a 0.35 in horizontal strip painted in runs of those same four verdict fills, over an x-axis "Raman shift (cm⁻¹)" with ticks 370, 1000, 1800, 2600, 3100. One `#1F2937` arrow links the ARTIFACT CONFIRMED cell to the purple strip run. Bottom takeaway bar with a 3 px `#6A3D9A` left rule.

---

### F48 — Co-primary raw and preprocessed arms, plus the variant intersection

**Section:** Statistics · **Priority:** core · **Type:** three-arm schematic (raw / preprocessed / variant sweep) fed by one join box, with the AND-intersection significance strip over the wavenumber axis beneath

**Why this figure exists**
The standard attack on any Raman statistics result is "your bands are an artifact of arPLS and L2 normalization." This figure answers it structurally rather than rhetorically: the same id-joined cells are tested twice (truly raw and preprocessed) with the same labels and the same seed, and the finding that is actually claimed is the AND-intersection of three preprocessing variants re-run with identical permutations. It also carries a decision reversal that is worth saying out loud — the original spec (`docs/superpowers/specs/2026-07-05-group-stats-permutation-design.md`, line 21) privileged preprocessed spectra because "the Live/Dead stain fluorescence is a baseline confound", and that premise was factually wrong (the reagent is UV-excited Fixable Blue, ~350 nm ex / ~450 nm em; it is not excited at 532 nm). Without this slide, a listener assumes the preprocessing choice was a silent default and every downstream band assignment inherits that doubt.

**The one takeaway**
*Every comparison is reported twice from one id-joined cell set, and the band list we claim is the intersection that survives every preprocessing variant.*

**What it must show**
- **The single join.** `raw_coprimary_matrix(br, cell_ids, wn_window, background=None) -> RawCoprimary` in `src/raman/analysis/coprimary.py:41`. Verified: id→row dict, background subtracted before the crop, `searchsorted` crop to the preprocessed window (max-inclusive), uncropped `full_X`/`full_wn` retained for the sweep.
- **The refusal.** Verified literal at `coprimary.py:54-56`: `rows = [id2row.get(int(c)) for c in cell_ids]` / `if any(r is None for r in rows): return None  # id-join miss -> never mispair`.
- **The software story.** Verified in the module docstring (`coprimary.py:1-18`): one pure function replaced a block copy-pasted across three Qt closures (Group-Stats `_run`, Ask `_ask_run_compare`, Ask `_ask_run_correlate`) that had DRIFTED — two fell back to the uncropped raw on an empty window, one degraded to `None`.
- **Three arms.** RAW = "amplitude and shape"; PREPROCESSED = "baseline removed, then L2-normalized → shape / composition, independent of overall brightness" (verified wording, `src/raman/analysis/ask_panel.py:347-350`); VARIANT SWEEP = `sensitivity(...)` at `src/raman/analysis/group_stats.py:353`.
- **The shared settings that make the arms comparable.** Verified: `seed=0` hardcoded at all three call sites (`group_stats_panel.py:206, 231, 237`); N permutations default **5000**, range 200–500000 (`group_stats_panel.py:43-44`); α default **0.05** (`group_stats_panel.py:45-46`); corrections offered are Max-stat FWER / Permutation-FDR / Raw p (`group_stats_panel.py:40-42`).
- **The three shipped variants,** verbatim: `arpls+L2`, `arpls, no-L2`, `imodpoly+L2` (`group_stats_panel.py:155-156`; the trailing comment records a fourth, `"poly"`, that was unsupported and silently dropped, now renamed). A variant that fails to construct is dropped with a WARN, not ignored (`group_stats_panel.py:158-163`).
- **The intersection itself.** `agreement = np.logical_and.reduce(masks)` — significant under EVERY variant, over whichever correction is selected (`group_stats.py:378-390`). Docstring, verified: "The same `seed` is used for every variant so the label permutations are identical across them — differences are due to preprocessing alone, not RNG" (`group_stats.py:366-368`).
- **The wavenumber axis.** Crop `[370.0, 3100.0]` cm⁻¹ from `configs/config.yaml` preprocess block; this keeps **668 of 1024** detector channels (verified, `RESEARCH_NOTEBOOK.md:2215`).
- **The robustness label,** a pure tested function: ≥50 % of preprocessed-significant bands surviving all variants = `robust`; >0 = `partly robust`; 0 = `not robust` (`src/raman/analysis/ask_summary.py:63-75`).
- **The reversal, both halves.** Retracted rationale (spec line 21 + Methodological note 1, lines 91-93) and the correction (`RESEARCH_NOTEBOOK.md:9646-9655`, entry "Correction: the Live/Dead stain does NOT confound the 532 nm Raman"), plus the resulting policy (`RESEARCH_NOTEBOOK.md:9595-9630`).
- **UNVERIFIED / must be supplied:** every significance count and every mask geometry. Draw them as `[PLACEHOLDER — presenter to supply]` and mark panel C `SCHEMATIC — NOT MEASURED`.

**Layout**
Canvas 13.333 × 7.5 in. Title band at top-left: "Co-primary raw and preprocessed arms, plus the variant intersection" (TITLE 28 pt); `STATISTICS` right-aligned in ANNOTATION caps `INK-2`; `F48` in ANNOTATION mono above it. Body occupies y = 1.30–6.55 in.

Three panels, letters A/B/C outside their top-left corners at HEAD size.

**Panel A — the join and the three arms** (x 0.55–10.30 in, y 1.30–4.05 in; ~62 % of body width, top half).
- *Join box*, x 0.55–3.05 in, y 1.55–3.25 in: `PANEL` fill, 1 px `RULE` border, 4 px `SOFTWARE` left accent bar, 4 px solid `SOFTWARE` BUILD-STATUS stripe along the bottom edge with `BUILT` in ANNOTATION caps at bottom-right.
- A short dashed `PROBLEM` reject stub drops from the join box's bottom edge with a `✕` at its midpoint (the id-join refusal).
- *Three arm lanes*, x 3.55–10.30 in, each 0.78 in tall with 0.16 in gaps: lane 1 y 1.42–2.20, lane 2 y 2.36–3.14, lane 3 y 3.30–4.08. Each lane holds a left-aligned lane title, a 4:1 spectrum sparkline (lane 3 holds three small sparklines side by side), and a right-aligned mono result chip.
- A single `dataflow` arrow (2 px solid `INK-2`, open 30° V-head) fans from the join box's right edge into all three lanes, carrying the payload label `full_X / full_wn`.
- A one-line ANNOTATION caption bar sits under lane 3 at y ≈ 4.14 in.

**Panel B — the retracted rationale** (x 10.60–12.78 in, y 1.30–4.05 in; ~18 % of body width). `PANEL` fill, 1 px `RULE` border, three stacked text blocks: problem badge + struck-through original rule; fix badge + the photophysics correction; the resulting policy in LABEL weight.

**Panel C — the intersection strip** (x 0.55–12.78 in, y 4.35–6.35 in; full width, bottom ~38 % of body). One shared x-axis, no top or right spine, no gridlines. **x = Raman shift (cm⁻¹), linear, 370 → 3100, ticks at 370 · 1000 · 1600 · 2400 · 3100.** Four horizontal rows, each 0.26 in tall, row labels left-aligned in a 1.9 in gutter:
1. `arpls+L2`
2. `arpls, no-L2`
3. `imodpoly+L2`
4. (0.14 in extra gap, then) `AND  agreement` — drawn 0.34 in tall, the only row with an outline.
Each row is a full-span hollow bar (NS) with filled segments where significant (SIG). Row 4's filled segments are the logical AND of rows 1–3 and must be visibly a subset — no segment may extend past the corresponding segments above it.

Reading order: join box → arms → reversal card → intersection strip → takeaway.

**LOCATOR INSET:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip. Active segments = the `RE-JOIN` phase group, filled `SOFTWARE` with a 1 px `INK` outline; caption `S13–S14 · RE-JOIN` (confirm the exact stage index against F19 before export).

**TAKEAWAY strip:** full width from y = 6.65 in, 3 px left rule in `SIG` `#6A3D9A`.

**Color & style application**
- `SOFTWARE` `#46618C` — the join box accent bar and its BUILT stripe (pure, Qt-free code). Also the active locator segments.
- `RAMAN-532` `#17A81A` — every spectrum sparkline (motif 4), 1.5 px polyline, no fill under the curve. Raw lane's sparkline rides a sloping baseline; preprocessed lane's sits flat on zero; the three sweep sparklines are miniatures of the same. Green appears nowhere else.
- `SIG` `#6A3D9A` — significant segments in all four rows of panel C. Solid fill, no stroke on rows 1–3; row 4 adds a 1 px `INK` outline (fill state + outline = redundant encoding for "this is the claimed set").
- `NS` `#BFC6CF` — the hollow non-significant span of each row, drawn as a 1 px dashed `NEUTRAL-3` `#98A1AC` outline with no fill (dashes also flag the row as schematic).
- `PROBLEM` `#C0392B` — the reject stub arrow and `✕`; the problem badge (motif 8, 0.26 in rounded square, white `!`); the strikethrough on the retracted rule. Never a same-shape sibling of a green object.
- `FIX` `#0F766E` — the fix badge (motif 9, white `✓`, word `CORRECTED`). Chip only, never an area fill.
- `FL1` `#2E74D9` — the two excitation/emission numbers for Fixable Blue in panel B, set in `FL1` as inline coloured text. This is the live/dead stain, so blue is the honest colour; it appears as text only, no mark.
- `PANEL` `#F5F7FA`, `RULE` `#C7CDD6`, `INK` `#1F2937`, `INK-2` `#5B6572` — structure, type, annotation, the dataflow arrow.
- Motifs reused: architecture layer-block (join box), dataflow arrow, struck-out path, problem badge, fix badge, spectrum sparkline, build-status stripe, locator rail. No new glyphs.

**Annotations & callouts**
- Panel A join box head (LABEL mono): `coprimary.raw_coprimary_matrix()`
- Under it (ANNOTATION): `One pure join: cell id → row · background subtracted · cropped to the preprocessed window`
- Under that (ANNOTATION mono): `if any(r is None): return None`
- Reject stub (ANNOTATION, `PROBLEM`): `✕ any id missing → refuse, never mispair`
- Join box footnote (ANNOTATION, `INK-2`): `Replaced 3 copy-pasted Qt closures that had drifted apart`
- Build stripe word (ANNOTATION caps): `BUILT`
- Dataflow arrow payload (ANNOTATION mono, `INK-2`): `full_X / full_wn`
- Lane 1 title (LABEL): `RAW arm` — sub (ANNOTATION, `INK-2`): `amplitude and shape` — chip (ANNOTATION mono): `Raw: [PLACEHOLDER — presenter to supply] sig`
- Lane 2 title (LABEL): `PREPROCESSED arm` — sub: `shape / composition, independent of overall brightness` — chip: `Preprocessed: [PLACEHOLDER — presenter to supply] sig`
- Bracket spanning lanes 1–2 at the right edge (ANNOTATION): `agree on [PLACEHOLDER — presenter to supply]` and beneath it, smaller: `computed only when the two wavenumber axes are identical`
- Lane 3 title (LABEL): `VARIANT SWEEP` — sub (ANNOTATION mono): `arpls+L2 · arpls, no-L2 · imodpoly+L2`
- Caption bar under lane 3 (ANNOTATION): `Same cells · same A/B labels · seed = 0 · N = 5 000 permutations (default) · α = 0.05 — only the representation changes.`
- Panel B head (HEAD): `A rationale we retracted`
- Panel B, struck-through (LABEL, `PROBLEM` strikethrough): `Test the preprocessed spectra, NOT raw — the stain fluorescence is a baseline confound.` then (ANNOTATION, `INK-2`): `spec, 2026-07-05`
- Panel B fix line (LABEL): `LIVE/DEAD Fixable Blue is UV-excited —` then in `FL1`: `~350 nm ex / ~450 nm em.` then `The 532 nm laser does not excite it.`
- Panel B closing (LABEL, weight 500): `So raw is defensible. Both arms are co-primary; neither is privileged.`
- Panel C head (HEAD): `Claimed bands = significant under every variant`
- Panel C top-right (ANNOTATION, `INK-2`): `SCHEMATIC — NOT MEASURED`
- Panel C x-axis title (LABEL): `Raman shift (cm⁻¹)`
- Panel C axis footnote (ANNOTATION, `INK-2`): `crop 370–3100 cm⁻¹ = 668 of 1024 detector channels`
- Panel C right of row 4 (LABEL): `robust: [PLACEHOLDER — presenter to supply] of [PLACEHOLDER — presenter to supply] bands`
- Panel C bottom-left (ANNOTATION, `INK-2`): `≥50 % surviving = robust · >0 = partly robust · 0 = not robust`
- Takeaway strip (HEAD, weight 600): `Every comparison is reported twice from one id-joined cell set, and the band list we claim is the intersection that survives every preprocessing variant.`

**Deliberately omitted**
- The full preprocessing knob list (despike 7.0 / window 4, SG window 9 / polyorder 3, arPLS λ = 1e6) — only the two knobs that actually vary across variants carry the takeaway; the rest goes to speaker notes.
- The correction machinery (max-stat FWER vs permutation-FDR vs raw p) — its own figure; here it is one word in the caption.
- The group mean ± std spectra plot — it is preprocessed-only and would muddy the "neither arm is privileged" claim.
- The saved provenance JSON fields (`RAW_ARM_NOTE`, `variant_preprocessing`, git commit) — a Software-section figure.
- Effect sizes, bootstrap CIs and the TOST/equivalence arm — different question, different figure.

**Data / assets needed**
Presenter must supply one real Group-Stats run to replace the four placeholders and the mask geometry. The numbers live in the saved payload written by `_save` in `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\analysis\group_stats_panel.py` and stored in the session under `group_stats_result`: keys `wavenumbers`, `fwer_sig` (preprocessed), `raw.fwer_sig`, and `sensitivity_agreement` (the AND mask). Alternatively, screenshot the Group Stats status line, which prints all three in one sentence: `Preprocessed: N sig · Raw: N sig · agree on N  ·  robust across 3 preproc variants: N`. Config values already verified from `configs/config.yaml` (preprocess block) — no supply needed. Panel B needs no assets; every line is quoted from `docs/superpowers/specs/2026-07-05-group-stats-permutation-design.md` and `RESEARCH_NOTEBOOK.md`. Until the run is supplied, export the figure with panel C marked `SCHEMATIC — NOT MEASURED`.

**Prompt for a graphics AI**
Draw a flat 13.333×7.5 in scientific slide, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title "Co-primary raw and preprocessed arms, plus the variant intersection" at 28 pt `#1F2937`; right-aligned "STATISTICS" and "F48" in 13 pt `#5B6572`. Upper-left: a light `#F5F7FA` box with 1 px `#C7CDD6` border, a 4 px `#46618C` left bar and a 4 px `#46618C` bottom stripe labelled "BUILT", headed `coprimary.raw_coprimary_matrix()` in mono; a short dashed `#C0392B` arrow with an ✕ drops from it labelled "any id missing → refuse, never mispair". A grey `#5B6572` arrow fans right into three stacked lanes labelled "RAW arm", "PREPROCESSED arm", "VARIANT SWEEP", each containing a thin 1.5 px `#17A81A` spectrum squiggle and a right-aligned mono chip reading "[PLACEHOLDER — presenter to supply] sig". Upper-right: a small card, a `#C0392B` badge with "!" beside a struck-through line, and a `#0F766E` badge with "✓ CORRECTED" beside blue `#2E74D9` text "~350 nm ex / ~450 nm em". Bottom half, full width: four horizontal bar rows over one axis "Raman shift (cm⁻¹)" ticked 370, 1000, 1600, 2400, 3100; each row is a hollow dashed `#98A1AC` outline with solid `#6A3D9A` segments; the fourth row, labelled "AND agreement", is taller, outlined `#1F2937`, and its purple segments are strictly a subset of the rows above. Bottom strip: a 3 px `#6A3D9A` rule then one bold sentence.

---

> **REVISION: MERGE→F78** — Provenance stamped three ways. Critic 2 is right that 'complete by construction' overclaims: the merged figure must draw the absent software-environment stamp and lockfile as an explicit hole. G15 survives separately as the real archived instance.

### F49 — One seeded engine behind every claim — and a self-describing saved result

**Section:** Statistics · **Priority:** supporting · **Type:** dataflow block diagram: one permutation stream + one bootstrap stream → shared accumulators → finalizer → an annotated saved-record card with each provenance block labelled by the question it answers

**Why this figure exists**

A committee member watching four different statistical panels — "compare two groups", "nuclear vs cytoplasm", "correlate with a variable", "storage-time trend" — has to decide whether those are four home-grown tests that could each be wrong in its own way. This figure answers that: they are one loop, three accumulators and one finalizer, so a flaw or a fix applies uniformly instead of drifting between panels. It also pre-empts the two questions that always follow. First, "did turning on the confidence intervals move your p-values?" — no, and that is proven by a guard test, because the bootstrap draws from its own generator object. Second, "could I reproduce that band list from your methods section?" — yes, because the saved record carries the preprocessing that produced the analysed spectra, not just the test parameters. Without this slide the presenter has to make four separate credibility arguments and still cannot show that a saved band list is reproducible from its own stamp.

**The one takeaway**

*Four questions run through one seeded permutation loop into one finalizer, and the saved result carries the preprocessing, parameters and commit needed to reproduce it.*

**What it must show**

Panel A — the engine (all verified in `src/raman/analysis/`):

- Four entry points, each with its own observed statistic and nothing else different:
  - `group_stats.permutation_test` — `Δ = mean_B − mean_A` (`group_stats.py:181`)
  - `group_stats.paired_permutation_test` — `mean(Δ per cell)`, sign-flip null (`group_stats.py:467`, shuffle at `:483`)
  - `correlation.spearman_perm` — Spearman ρ on ranks (`correlation.py:82`)
  - `storage_qc.jt_trend_test` — Jonckheere–Terpstra standardised z (`storage_qc.py:273`)
- One seeded generator: `rng = np.random.default_rng(seed)` (`group_stats.py:198`), with **`seed = 0` hard-coded at every panel call site** (`group_stats_panel.py:206, 231, 237`; `ask_panel.py:242, 257, 415, 431, 591, 694, 806`).
- The 7-line loop body, of which at most 2 lines are drawn (§7 caps code at 3 lines): `m = mask_b[rng.permutation(n_cells)]` — relabelling **without** replacement, so `n_a` / `n_b` are preserved (`group_stats.py:203`).
- Three accumulators, declared at `group_stats.py:199–201`: `count_ge` `(n_wn,)` · `null_max` `(n_perm,)` · `null_exceed` `(n_thr,)`.
- The streamed-not-materialised note. **Derived arithmetic, not a measured repo number — label it as derived:** at the shipped UI default `n_perm = 5000` (`group_stats_panel.py:44`) and 668 tested wavenumbers, the conceptual null is 5000 × 668 = 3 340 000 entries ≈ 26.7 MB (float64); the three accumulators hold ≈ 6 336 floats ≈ 51 KB. (Library default is `n_perm = 10000`; the UI ships 5000 — say "UI default" on the graphic.)
- 668 = wavenumbers actually tested: `crop_range: [370.0, 3100.0]` cm⁻¹ over 1024 native detector channels (`configs/config.yaml:60`, `expected_size_graph: 1024` at `:31`; `RESEARCH_NOTEBOOK.md:2214`). No decimation.
- One finalizer: `group_stats._finalize(obs, count_ge, null_max, null_exceed, thr, n_perm, alpha, n_a, n_b, …)` (`group_stats.py:72`) → `PermResult`, computing `p_raw = (count_ge + 1)/(n_perm + 1)` and `fwer_threshold = quantile(null_max, 1 − α)` (`group_stats.py:88–90`).
- **Correction to the source material:** three of the four *call* `_finalize` (`permutation_test`, `paired_permutation_test`, and `storage_qc.jt_trend_test`, which imports it at `storage_qc.py:16` and calls it at `:295`). `correlation.spearman_perm` does **not** call it — it inlines the line-for-line identical arithmetic at `correlation.py:118–127`. Draw that fourth arrow dashed and label it honestly.
- The second stream: `_bootstrap_delta_ci(spectra, mask_b, n_boot, np.random.default_rng(seed))` (`group_stats.py:215–216`) — a *separate generator object seeded with the same value*, so it never advances the permutation `rng`. Opt-in: `n_boot: int = 0` default (`group_stats.py:147`). Stratified: each group resampled with replacement independently, `n_a` / `n_b` preserved (`group_stats.py:120–131`). Same pattern at `group_stats.py:494` (paired) and `:289`, `:342` (the two equivalence tests).
- The guard: with `n_perm = 1500`, `seed = 0`, turning `n_boot` 0 → 1000 leaves `delta`, `p_raw`, `fwer_threshold`, `fwer_sig`, `fdr_sig`, `effect_size` array-equal (`test_group_stats.py:215–226`, `test_bootstrap_ci_is_opt_in_and_does_not_perturb_the_permutation_output`).

Panel B — the saved record (`state["group_stats_result"]`, `group_stats_panel.py:415`; the Ask tab appends to `state["ask_results"]`, `ask_panel.py:934`). Four blocks, each captioned by the question it answers:

- `git_commit` — short HEAD hash, or `"unknown"` if git is unavailable (`group_stats_panel.py:360–368`; same at `ask_panel.py:888–896`). **Correction:** the `-dirty` suffix exists only on the acquisition/export stamp (`targeting_acquisition.py:699–715`), *not* on the analysis stamps.
- `saved_at` — ISO datetime, `timespec="seconds"` (`group_stats_panel.py:390`).
- `preprocessing` — `preprocessor_from_config(cfg).get_params()`, the *same* constructor used at ingest, so it matches the analysed spectra (`provenance.py:40–45`); **15 params** (`preprocess.py:143–160`). Project defaults: despike threshold 7.0, crop [370.0, 3100.0] cm⁻¹, arPLS baseline λ = 1e6, Savitzky–Golay window 9 / order 3, L2 normalisation (`configs/config.yaml:53–75`).
- Co-primary RAW arm: `RAW_ARM_NOTE = "none (raw intensities - no baseline, denoise, or normalization)"` (`provenance.py:27`), written into the `raw` block (`group_stats_panel.py:406`).
- Sensitivity arm: `sensitivity_variants` records per-variant `get_params()`, or `None` for a variant that fails to build (`provenance.py:48–73`); the three shipped variants are `arpls+L2`, `arpls, no-L2`, `imodpoly+L2` (`group_stats_panel.py:155–156`).
- Test parameters: `correction`, `n_perm`, `alpha`, `n_a`, `n_b`, `fwer_threshold`, plus a literal prose `test` string (`group_stats_panel.py:379–391`).
- **Correction to the source material — draw this honestly:** the stamp has **no `seed` field**. The permutation seed is `seed = 0` hard-coded at the call site, so it is pinned *by* `git_commit`, not recorded as data. `ANALYSIS_SEED = 42` (`analysis_seed.py:24`) is a different seed, for the stochastic *estimators* (PCA, KMeans, UMAP, t-SNE), and is likewise not a stamp field.

**Layout**

Canvas 13.333 × 7.5 in. Title band at top (title left, `STATISTICS` right, `F49` in mono above it). Body y = 1.30–6.55 in. Two panels, a 7+5 column split.

**Panel A — "One seeded engine" — left, x 0.55 → 7.28 in (≈ 55 % of the body), read top-to-bottom in four ranks:**

1. *Rank 1 (y ≈ 1.55–2.45 in):* four entry chips in a 2 × 2 grid, each 3.1 × 0.40 in. Chip text = the question in LABEL, the module in ANNOTATION mono, the statistic in ANNOTATION mono on a second line.
2. *Rank 2 (y ≈ 2.75–3.65 in):* the four chips converge with four dataflow arrows into one LOOP block, 6.2 × 0.90 in. A small seed chip sits on the block's left edge reading `seed = 0`. Two mono lines of code inside.
3. *Rank 3 (y ≈ 3.95–4.45 in):* three accumulator chips in a row, each 1.9 × 0.50 in, fed by one arrow from the loop carrying the "never materialised" annotation to its right.
4. *Rank 4 (y ≈ 4.75–5.35 in):* the finalizer block, 6.2 × 0.60 in, fed by the three accumulators.
5. *Bootstrap lane (y ≈ 5.60–6.00 in):* a second, visually separate lane running left→right beneath the main stack, 6.2 × 0.40 in, joining the finalizer with an upward arrow labelled `ci_lo / ci_hi`. The `GUARD ✓` chip sits between the two lanes at the right.

**Panel B — "One self-describing record" — right, x 7.58 → 12.78 in (≈ 42 % of the body), y 1.55 → 5.90 in.** One card, mono, four stacked blocks separated by 1 px `RULE` hairlines. Each block has a left half (the literal key/value, mono ANNOTATION) and a right-hand 1.4 in gutter carrying the question it answers, in ANNOTATION italic-free `INK-2`, e.g. "which code?". Block order top→bottom: `git_commit` + `saved_at` (one block) · `preprocessing` (the tallest, ~40 % of the card) · `raw` + `sensitivity_variants` · `params`. A one-line footer strip inside the card carries the seed caveat.

**Locator inset:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.45 in — it sits below Panel B, which is why Panel B stops at 5.90 in. **Takeaway strip:** full width from y = 6.65 in.

No plot axes in this figure; it is entirely block-and-arrow.

**Color & style application**

- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border on both panels and on the record card. `PAPER` `#FFFFFF` canvas.
- **`SOFTWARE` `#46618C`** — every engine block (loop, accumulators, finalizer) gets a 4 px `SOFTWARE` left accent bar, per the architecture layer-block motif (§6.11). `group_stats.py` / `correlation.py` / `storage_qc.py` are pure, Qt-free code, so `SOFTWARE`, never `UI-LAYER`. This is the figure's dominant semantic colour, so the takeaway strip's 3 px left rule is `#46618C`.
- **Four entry chips** are non-semantic categories → all four are `NEUTRAL-1` `#DDE1E7` fill with 1 px `RULE` border, distinguished by their direct text labels only. Do not give them four hues.
- **Bootstrap lane** is distinguished by *position and line style*, not hue: `PANEL` fill, 1.5 px `NEUTRAL-3` `#98A1AC` dashed border (dash `4,3`), sitting in its own lane. Its arrow into the finalizer is a dashed `INK-2` dataflow arrow.
- **`FIX` `#0F766E`** — one filled rounded chip, 0.26 in, white `✓`, reading `GUARD` (motif §6.9), attached to the equality assertion between the two lanes. This is the only teal in the figure.
- **`PROBLEM` `#C0392B`** — used once, as a struck-through ANNOTATION line inside the `preprocessing` block of the record card: the was-omitted state. No `PROBLEM` arrows, no badges elsewhere.
- Arrows: **dataflow** only (2 px solid `INK-2` `#5B6572`, open 30° V-head, payload name in ANNOTATION mono riding the arrow). The one exception is the `correlation.spearman_perm → _finalize` arrow, drawn **dashed** `INK-2` with the label `inlined copy, not a call`.
- Type: Inter throughout; every literal machine string (module names, keys, code lines, `seed = 0`) in JetBrains Mono at the same pt size as its step. `INK` `#1F2937` for primary text, `INK-2` `#5B6572` for the question gutter, units and caveats.
- Motifs reused: architecture layer-block (§6.11) for the engine blocks, fix badge (§6.9) for the guard, dataflow arrow (§6.7). No cell, laser, spectrum or coverslip glyphs — this figure has no physical register at all.

**Annotations & callouts**

Title: `One seeded engine behind every claim — and a self-describing saved result`
Section tag: `STATISTICS` · Figure ID: `F49`

Panel A head: `A  One seeded engine`
Entry chips:
- `Compare two groups` / `group_stats.permutation_test` / `Δ = mean_B − mean_A`
- `Nuclear vs cytoplasm (paired)` / `group_stats.paired_permutation_test` / `mean(Δ per cell), sign-flip`
- `Correlate with a variable` / `correlation.spearman_perm` / `Spearman ρ on ranks`
- `Storage-time trend` / `storage_qc.jt_trend_test` / `Jonckheere–Terpstra z`
Above the convergence: `Only the observed statistic differs.`
Seed chip: `seed = 0` · beneath it: `hard-coded at every panel call site`
Loop block head: `rng = np.random.default_rng(seed)` · code line: `m = mask_b[rng.permutation(n_cells)]` · caption: `relabel WITHOUT replacement — n_a / n_b preserved` · source: `group_stats.py:198–208`
Accumulator chips: `count_ge (n_wn,)` / `per-wavenumber counts` — `null_max (n_perm,)` / `max-stat FWER` — `null_exceed (n_thr,)` / `permutation-FDR`
Streaming callout: `The n_perm × n_wn null is never materialised.` then `derived, at UI defaults: 5000 × 668 = 3 340 000 entries ≈ 26.7 MB streamed → ≈ 6 336 floats ≈ 51 KB held`
Under it: `668 wavenumbers tested = crop 370–3100 cm⁻¹ of 1024 detector channels (no decimation)`
Finalizer block: `group_stats._finalize(…) → PermResult` · `p_raw = (count_ge + 1) / (n_perm + 1)` · `FWER threshold = quantile(null_max, 1 − α)` · `group_stats.py:72`
Dashed arrow label: `inlined copy, not a call — correlation.py:118–127`
Bootstrap lane: `_bootstrap_delta_ci(…, np.random.default_rng(seed))` · `own generator object, same seed value · stratified · opt-in (n_boot = 0 default)` · arrow payload `ci_lo / ci_hi (additive)`
`GUARD` chip text: `n_boot 0 → 1000 leaves delta, p_raw, fwer_threshold, fwer_sig, fdr_sig, effect_size array-equal — test_group_stats.py:215–226`

Panel B head: `B  One self-describing record`
Card header: `state["group_stats_result"]`
Question gutter, top→bottom: `which code?` · `which spectra?` · `which arms?` · `which test?`
Block 1: `"git_commit": "fe28437"` · `"saved_at": "2026-07-20T14:31:07"` — both drawn as `[PLACEHOLDER — presenter to supply]` unless a real saved record is exported (see below)
Block 2 header: `"preprocessing": { … }  15 params` · body lines: `crop_range: [370.0, 3100.0] cm⁻¹` · `baseline_method: "arpls", lam: 1e6` · `sg_window: 9, sg_polyorder: 3` · `norm_method: "l2"` · struck-through `PROBLEM` line beneath: `before the fix: this block did not exist`
Block 3: `"raw": preprocessing = "none (raw intensities…)"` · `"sensitivity_variants": arpls+L2 · arpls, no-L2 · imodpoly+L2`
Block 4: `"params": correction · n_perm · alpha · n_a · n_b · fwer_threshold · test (prose)`
Card footer: `No seed field: seed = 0 is hard-coded, so git_commit pins it. ANALYSIS_SEED = 42 is a separate seed, for PCA / KMeans / UMAP / t-SNE.`
Locator caption: `S16 · MODEL` — *set the segment index to whatever F19 assigns the statistics stage; do not leave it guessed.*
Takeaway strip: `Four questions, one seeded loop, one finalizer — and a saved band list that carries the preprocessing, the parameters and the commit that reproduce it.`

**Deliberately omitted**

- The equivalence / TOST tests and `paired_equivalence_test` — same seeding pattern, but a fifth entry chip breaks the 9-object cap.
- The permutation-FDR arithmetic (`exp_v / r_obs`) — the takeaway is *one* finalizer, not what it computes.
- The per-wavenumber effect sizes (Cohen's d, rank-biserial, JT τ) and `jsonsafe_list` NaN→null handling — additive reporting, a separate figure.
- The WITec export manifest (`raman-witec-export/1`, `targeting_export.py:378–412`) — same discipline, but the acquisition side, not the statistics engine.
- The non-finite-row filter that precedes every test — a correctness guard, not part of the "one engine" claim.

**Data / assets needed**

Fully schematic — no plots, no micrographs, no measured values. Two things the presenter must supply if the card is to show a *real* stamp rather than placeholders: (1) a real saved `state["group_stats_result"]["params"]` block exported from a session (the app writes it via `src/raman/analysis/group_stats_panel.py:369–391`), or (2) leave `git_commit` and `saved_at` as `[PLACEHOLDER — presenter to supply]`. Every other literal on the card is a project default already verified in `configs/config.yaml:53–75` and `src/raman/core/provenance.py`. If the presenter wants the loop timing on the slide, it is not in this figure's material and must be marked `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, machine strings in JetBrains Mono, no shadows or 3D. Title top-left: "One seeded engine behind every claim — and a self-describing saved result"; "STATISTICS" and "F49" top-right in grey `#5B6572`. Split the body 55/42 into two `#F5F7FA` panels with 1 px `#C7CDD6` borders. Left panel "A One seeded engine": four grey `#DDE1E7` entry chips ("Compare two groups", "Nuclear vs cytoplasm (paired)", "Correlate with a variable", "Storage-time trend") converge by thin grey open-headed arrows into one block with a 4 px `#46618C` left bar containing `m = mask_b[rng.permutation(n_cells)]` and a `seed = 0` tag; that feeds three small blocks `count_ge`, `null_max`, `null_exceed`, which feed one wide block `group_stats._finalize(…) → PermResult`. Beneath, a separate dashed-outline lane `_bootstrap_delta_ci(…, np.random.default_rng(seed))` joins the finalizer with a dashed arrow labelled `ci_lo / ci_hi (additive)`; a small teal `#0F766E` chip with a white check reads "GUARD". Right panel "B One self-describing record": a mono record card with four hairline-separated blocks (`git_commit` + `saved_at`, `preprocessing`, `raw` + `sensitivity_variants`, `params`), each with a grey right-gutter question: "which code?", "which spectra?", "which arms?", "which test?". Bottom strip: a 3 px `#46618C` rule then the takeaway sentence in dark `#1F2937`.

---

> **REVISION: REFERENCE-SLIDE** — Plot grammar for reading a finished stats result is orientation material. Keep it for questions; do not spend a slide teaching a legend.

### F50 — Reading a finished result: the plot grammar and the matched effect size

**Section:** Statistics · **Priority:** supporting · **Type:** annotated example pair (difference plot and equivalence plot) with callouts on every graphical element, plus a side strip mapping each test to its effect size and range

**Why this figure exists**

Every statistical result this platform produces is delivered in one fixed layout — three x-linked panels of per-wavenumber dots — so a single annotated key buys the audience fluency for the whole Statistics and ML half of the talk. The audience's silent question at the first result slide is "what is a dot, what is the dashed line, and why are some dots hollow?"; without this figure they build a private, wrong answer and carry it forward. The equivalence plot is the specific trap: it reuses the same dots-against-a-zero-line grammar but a coloured dot there means *the groups were shown to be the same*, the exact opposite of the difference plot, which is why the code gives it a separate palette (`diff_display.py:68-76`). And the side strip closes the "p-value ≠ magnitude" gap: with hundreds of cells almost anything clears α, so each test additionally reports a magnitude matched to its own design — and returns NaN, not a fabricated 0, where that magnitude is mathematically undefined.

**The one takeaway**

*A result is three x-linked panels of dots read against zero and the correction threshold — and because the equivalence plot inverts what "coloured" means, it gets its own palette and its own honest NaN.*

**What it must show**

- **The three x-linked panels, in code order** — `mean_plot` "Group mean ± std", `diff_plot` "Δ preprocessed = B − A", `raw_diff_plot` "Δ raw = B − A", both difference axes carrying `setXLink(mean_plot)` (`group_stats_panel.py:61-75`). Δ axis label is templated from the user's own group names: `f"Δ = {nameB} − {nameA} (×0.001)"` (`ask_panel.py:287`).
- **The three-way dot partition** — up = `sig & (effect > 0)`, down = `sig & (effect < 0)`, ns = everything else, so a "significant" point with a zero or non-finite effect falls to ns and the partition still holds (`diff_display.py:32-55`). In-app constants: `COLOR_UP (44,160,44)`, `COLOR_DOWN (214,39,40)`, `COLOR_NS (31,119,180)` — named in text only; the slide re-encodes them into the deck's statistical register (see Color & style).
- **The draw order that makes it legible** — n.s. dots first at `symbolSize=4` with alpha 80; significant dots at `symbolSize=6` on top (`napari_explorer.py:338-346`).
- **The two reference lines** — dashed zero line, plus optional dotted ± `fwer_threshold` guides drawn only when the correction is Max-stat FWER (`napari_explorer.py:330-336`).
- **The window** — `crop_range: [370.0, 3100.0]` (`configs/config.yaml:60`) keeps **668 of 1024** detector wavenumbers (`RESEARCH_NOTEBOOK.md:2215`). The on-screen note for Compare reads literally `Analysis: 370–3100 cm⁻¹ (668 points).` (`ask_panel.py:325`) — **correction to the source brief:** the phrasing "668 wavenumbers tested" belongs to the nuclear-vs-cytoplasm equivalence template (`ask_panel.py:717`), not to Compare.
- **The equivalence panel's extra furniture** — the Δ curve, the bootstrap CI on Δ as a faint filled band, and ± margin as dotted lines with **NaN gaps** where the standardized bound is undefined (`napari_explorer.py:349-385`); margin defaults to Cohen's d = **0.20** (`ask_panel.py:127`), CI level = `(1 − 2α)` → **90 %** at the default α = 0.05, resample count = the reused `N=5000` spin (`ask_panel.py:832-834`, `1278-1283`).
- **The asymmetry worth stating** — the difference panel is corrected across the spectrum; the equivalence panel is explicitly *not*: "Per-wavenumber (NOT corrected for testing the whole spectrum)" (`ask_panel.py:833-835`). Equivalence also has no co-primary raw arm in v1 — `raw_diff_plot.clear()` (`ask_panel.py:819`).
- **Three tests → three matched effect sizes** — Cohen's d = Δ / pooled within-group SD with classic `(n_a−1),(n_b−1)` pooling, `effect_kind == "cohens_d"` (`group_stats.py:187-196`); matched-pairs rank-biserial *r*, Kerby 2014, bounded [−1, +1], `effect_kind == "rank_biserial"` (`group_stats.py:410-431`); Jonckheere–Terpstra `tau = 2*JT/max_pairs - 1`, bounded [−1, 1], `effect_kind == "jt_tau"` (`storage_qc.py:277-283, 296`).
- **The NaN rule and its deliberate counterexample** — d is NaN where pooled SD = 0, "reported as NaN rather than a fabricated 0, so 'no dispersion' is never mistaken for 'no standardized effect'" (`group_stats.py:190-193`); the same pooled SD makes a zero-dispersion equivalence margin NaN and the band NOT equivalent despite Δ = 0 (`group_stats.py:281-282`). Against that: an all-zero paired band returns a **real** 0.0 (`group_stats.py:415-418`). Persisted honestly: `jsonsafe_list` writes `None`, since NaN is not valid JSON (`provenance.py:30-37`; `group_stats_panel.py:378-381`).
- **Additive-only** — effect sizes enter no correction; `delta`, `p_raw`, `fwer_threshold`, `fdr_sig` are byte-identical with them present (`test_group_stats.py:163-176`).
- **All plotted curve shapes and all dot positions are illustrative.** No Group-Stats run on real data is recorded anywhere in the repo. Every run-specific number is a `[PLACEHOLDER — presenter to supply]`.

**Layout**

Standard frame: TITLE band, `F50` top-right above the section tag `STATISTICS`, TAKEAWAY strip at y = 6.65 in. Body y = 1.30 → 6.55 in. Three panels on the 12-column grid, 0.30 in gutters: **A** cols 1–5 (4.90 in), **B** cols 6–9 (3.88 in), **C** cols 10–12 (2.85 in). Reading order A → B → C.

**Panel A — "Difference plot"** (≈40 % of body area). Three stacked sub-rows sharing one x-axis at the bottom:
- A1, y 1.30–2.45: `Group mean ± SD (L2-normalised, unitless)` — two mean curves with ±SD ribbons, directly labelled `A` and `B`. Silhouette only, no dots.
- A2, y 2.50–5.15: the fully annotated panel. y-axis `Δ preprocessed = B − A (×0.001)`, symmetric about zero, ticks `−2, −1, 0, +1, +2` with `0` explicitly labelled; max value `[PLACEHOLDER — presenter to supply]`. Contains: dashed zero line, two dotted ± threshold lines, the dashed Δ polyline, and the three dot classes.
- A3, y 5.20–6.20: `Δ raw = B − A` — silhouette only, no dots, existing to show the co-primary arm shares the x-axis.
- Shared x-axis y 6.20–6.55: `Raman shift (cm⁻¹)`, range **370–3100**, ticks 500 / 1000 / 1500 / 2000 / 2500 / 3000.
- A 1 px vertical guide crosses all three rows at one wavenumber, with a small brace at the left and the word `x-linked`.

**Panel B — "Equivalence plot"** (≈28 %). Its plot box is aligned to **exactly A2's vertical band (y 2.50–5.15)** so the two grammars sit at the same height and the eye compares them directly. Header text sits in the y 1.30–2.45 band above it; the "not corrected" note in the y 5.20–6.20 band below. Same x-axis, range and ticks as A. Contents: the same dashed zero line; a faint filled CI band around the Δ curve; two dotted ± margin lines with **one visible break** (the NaN gap) around ~[PLACEHOLDER — presenter to supply] cm⁻¹; filled square dots = equivalent, open dotted square dots = not established.

**Panel C — effect-size strip** (≈22 %), y 1.30–5.95 (stops clear of the locator inset). A three-row table-graphic, rows separated by 1 px hairlines. Each row: test name (LABEL) / effect size in mono (ANNOTATION) / a 1.6 in range bar beneath. Bounded ranges draw a bar from −1 to +1 with a tick at 0; the unbounded row draws the same bar with open arrowheads at both ends. Below the rows: one guard chip and two ANNOTATION lines.

**Bottom-right locator inset**, 2.60 × 0.52 in, standard 18-segment rail, caption `S16–S17 · MODEL` — [PLACEHOLDER — presenter to confirm stage numbers against F19; F19 wins].

**Color & style application**

- **Difference dots (Panel A).** `SIG` `#6A3D9A` filled triangle-up for significant increase, `SIG` filled triangle-down for significant decrease — direction is carried by marker shape *and* by position relative to the zero line, never by hue. `NS` `#BFC6CF` open ring, 1 px `NEUTRAL-3` `#98A1AC` stroke. The app's green/red/blue constants are named in text but **not drawn**: green is hard-reserved for `RAMAN-532` and crimson for `PROBLEM`, and §3 forbids green-vs-crimson as the two arms of one binary contrast.
- **Equivalence dots (Panel B).** `EQUIV` `#E1D8EC` filled **square** (shape change signals the changed grammar), paired always with the drawn ±Δ band; `INCONCL` — `PANEL` `#F5F7FA` fill with a `NEUTRAL-3` dotted outline — for "not established".
- **Lines.** Zero line: `INK-2` `#5B6572`, dashed `4,3`. ± FWER threshold and ± margin: `NEUTRAL-3` `#98A1AC`, dotted `1,3`. Δ polyline: `INK` `#1F2937`, 1.5 px, **dashed** because it is schematic (§1.8). Bootstrap CI band: `NEUTRAL-1` `#DDE1E7` fill, `NEUTRAL-2` `#BFC6CF` 1 px edges.
- **Group means (A1).** Non-semantic categories → `NEUTRAL-2` `#BFC6CF` (A) and `NEUTRAL-4` `#6B7480` (B) with direct in-place labels, ±SD ribbons at 35 % of the same value.
- **Panel C.** Range bars `NEUTRAL-2`; zero tick `INK-2`. Guard chip = the standard **fix badge**: `FIX` `#0F766E` filled rounded chip, white `✓`, word `GUARD` in ANNOTATION caps.
- Panels: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 0.18 in inner padding. Panel letters `A`/`B`/`C` at HEAD, `INK`, outside top-left. Takeaway strip left rule in `SIG` `#6A3D9A` (the figure's dominant semantic colour). Type: Inter throughout; JetBrains Mono for `COLOR_UP`, `effect_kind` values, formulas and module basenames. Dark variant per §8 (hues lightened, layout and shapes identical).

**Annotations & callouts**

Panel A:
- Panel head: `A · Difference plot — "is there a change?"`
- Row labels: `Group mean ± SD (L2-normalised, unitless)` · `Δ preprocessed = B − A (×0.001)` · `Δ raw = B − A` · x-axis `Raman shift (cm⁻¹)`
- On the zero line: `Δ = 0`
- On the dotted pair: `± max-stat FWER threshold`
- On an up dot: `filled ▲, above zero = significant increase`
- On a down dot: `filled ▼, below zero = significant decrease`
- On an open ring: `open ○ = not significant — the three classes partition all 668 wavenumbers exactly once`
- Small note near the dots: `n.s. drawn first at size 4; significant at size 6 on top`
- Brace at left: `x-linked` · beneath: `setXLink(mean_plot)`
- Under the x-axis: `Analysis: 370–3100 cm⁻¹ (668 points) — 668 of 1024 detector wavenumbers`
- Header line above A1: `From A to B: [PLACEHOLDER — presenter to supply] wavenumbers change significantly (Max-stat FWER, α=0.05). Largest change at ~[PLACEHOLDER — presenter to supply] cm⁻¹.`

Panel B:
- Panel head: `B · Equivalence plot — "can we rule a change out?"`
- Directly under the head, LABEL weight: `Coloured here means the OPPOSITE: the two groups were shown to be the SAME.`
- On a filled square: `equivalent (within margin)` · on an open square: `not established`
- On the dotted pair: `± equivalence margin — Cohen's d = 0.20 × pooled within-group SD`
- On the band: `90 % bootstrap CI on Δ (5000 resamples)`
- At the break in the margin line: `pooled SD = 0 → margin undefined → NaN. A gap, not a zero — and the band is reported NOT equivalent.`
- Below the plot: `Per-wavenumber, NOT corrected across the spectrum` · `No co-primary raw arm (v1)`

Panel C:
- Panel head: `C · Each test reports its own magnitude`
- Row 1: `Two-group permutation` / `cohens_d` / `d = Δ / pooled within-group SD` / range `unbounded (SD units)`
- Row 2: `Paired sign-flip` / `rank_biserial` / `matched-pairs r (Kerby 2014)` / range `[−1, +1]`
- Row 3: `Jonckheere–Terpstra trend` / `jt_tau` / `τ = 2·JT / Σ nᵢnⱼ − 1` / range `[−1, +1]` / sub-line: `not the z — the z grows with √N, so it measures detectability, not magnitude`
- Guard chip: `✓ GUARD` — `pooled SD = 0 → NaN, never a fabricated 0`
- Contrast line: `but an all-zero paired band returns a real 0.0`
- Footnotes: `Additive reporting only — p-values byte-identical with or without it` · `Saved as null: NaN is not valid JSON`

Plot-area, once, top-right of the body, ANNOTATION in `INK-2`: `SCHEMATIC — NOT MEASURED`

Takeaway strip: `Three x-linked panels of dots against zero — and the equivalence plot inverts what colour means, so it gets its own palette and its own honest NaN.`

**Deliberately omitted**

- The literal green/red/blue app hues as swatches — reserved elsewhere in the deck; named in mono text instead.
- The Correlate, Nuclear-vs-Cytoplasm and Trend templates' own headers — one grammar, one key.
- The permutation-null and FDR machinery behind `fwer_threshold` — that is F40's job; here the line is just a threshold.
- Sensitivity-across-variants and the "What this means" box — they hang off this layout but are separate figures.
- Any real count of significant bands — no Group-Stats run on real data exists in the repo.
- pyqtgraph UI chrome (toolbars, legend widget, spin boxes) — the grammar is the subject, not the panel.

**Data / assets needed**

Curves and dot positions are schematic and must be labelled so. To promote this to a real result the presenter supplies one saved `group_stats_result` payload — the dict stamped at `src/raman/analysis/group_stats_panel.py:375-412` and bundled into the session under `AppState["group_stats_result"]` — from which the Δ array, `fwer_sig`/`fdr_sig`, `fwer_threshold`, `effect_size` and the group names all read directly. Real spectra for regenerating one: `data/processed/huh7_singlecell_5_26_26/per_cell_spectra.npz` (referenced at `RESEARCH_NOTEBOOK.md:4679`; raw data is not tracked in git). Everything else — module names, constants, formulas, defaults, the 370–3100 cm⁻¹ / 668 window — is verified in-repo and needs nothing from the presenter.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background (`#FFFFFF`) scientific slide, Inter type, no shadows or 3D. Title top-left: "Reading a finished result: the plot grammar and the matched effect size"; `F50` and `STATISTICS` top-right in `#5B6572`. Three panels, fill `#F5F7FA`, 1 px `#C7CDD6` borders, letters A/B/C outside top-left. Panel A (left, widest): three stacked plots sharing one x-axis "Raman shift (cm⁻¹)" spanning 370–3100 — top "Group mean ± SD (L2-normalised, unitless)" with two grey curves (`#BFC6CF`, `#6B7480`), middle "Δ preprocessed = B − A (×0.001)" with a dashed `#1F2937` curve, a dashed `#5B6572` zero line labelled "Δ = 0", two dotted `#98A1AC` lines labelled "± max-stat FWER threshold", filled purple `#6A3D9A` triangles pointing up above zero and down below zero, and small open `#BFC6CF` rings elsewhere; bottom "Δ raw = B − A" as a plain curve. Panel B (centre), same x-axis and vertical extent as the middle plot: a pale grey CI band, dotted `#98A1AC` ± margin lines with one visible gap labelled "pooled SD = 0 → NaN. A gap, not a zero", filled pale-lilac `#E1D8EC` squares and open dotted squares, headed "Coloured here means the OPPOSITE: the two groups were shown to be the SAME." Panel C (right): a three-row table — Cohen's d / rank-biserial / Jonckheere–Terpstra τ with range bars from −1 to +1 — plus a teal `#0F766E` chip reading "✓ GUARD — pooled SD = 0 → NaN, never a fabricated 0". Bottom full-width strip, 3 px `#6A3D9A` left rule: "Three x-linked panels of dots against zero — and the equivalence plot inverts what colour means, so it gets its own palette and its own honest NaN."

---

> **REVISION: MERGE→F65** — Null calibration is the shuffled-label negative control measured; it belongs inside the two-controls figure.

### F51 — Null calibration: proving the test does not lie when there is nothing there

**Section:** Statistics · **Priority:** core · **Type:** two panels: histogram of p over all wavenumbers under a no-effect simulation against the uniform reference, and empirical vs nominal alpha on the y=x diagonal with one curve per correction

**Why this figure exists**
Every headline claim in this project — live/dead band differences, nuclear-vs-cytoplasm, storage drift — is a rejection produced by one permutation loop in `group_stats.py` run across ~668 correlated wavenumbers. A statistically literate audience will not ask *what test did you use*; they will ask *how do you know that machine does not manufacture bands*. Without this figure the honest answer is a citation. With it, the answer is: we fed the pipeline data where we know there is nothing, and it found nothing, at exactly the rate it advertises. It also earns the project's refusal of the parametric shortcut — a chi-square or t approximation at these per-group sample sizes is precisely what this calibration would catch failing, and `shape_confounds.py:14-19` says so in the code.

**The one takeaway**
*Run on no-effect data the pipeline returns uniform p-values and an empirical error rate sitting on the nominal α for the uncorrected, FWER and FDR paths — so a significant band is evidence, not an artifact of the machinery.*

**What it must show**

- **Panel A — p-value histogram under a no-effect simulation.** x = `Uncorrected p-value (unitless, 0–1)`, 20 equal bins. y = `Wavenumbers per bin (n wavenumbers)`. A flat dashed reference at the uniform expectation.
- **The discreteness floor, drawn.** The estimator is Phipson–Smyth `p_raw = (count_ge + 1)/(n_perm + 1)` — verified at `src/raman/analysis/group_stats.py:89`, pinned by `test_p_raw_bounds_and_estimator` at `src/raman/analysis/test_group_stats.py:83-88`. The minimum attainable p is `1/(n_perm + 1)`; at the shipped UI default `N = 5000` (`ask_panel.py:1278`, `group_stats_panel.py:44`) that is ≈ 2.0 × 10⁻⁴, and at the function default `n_perm = 10000` (`group_stats.py:146`) ≈ 1.0 × 10⁻⁴. Without this marker the leftmost bin reads as a defect.
- **Panel B — empirical vs nominal α.** x = `Nominal α (unitless)`, y = `Empirical error rate (fraction of null runs)`, both 0–0.20, ticks at 0.00 / 0.05 / 0.10 / 0.15 / 0.20, the y = x diagonal drawn. Three directly-labelled curves: `Uncorrected p`, `Max-stat FWER`, `Permutation-FDR` — exactly the three options the UI offers (`ask_panel.py:1286-1288`, `group_stats_panel.py:40-42`).
- **THE CRITICAL AXIS DECISION, and it must be printed on the panel.** The three methods control *different* quantities, so they cannot honestly share a bare "false-positive rate" axis. Each curve plots the error rate **that method claims to control**: uncorrected p → per-wavenumber rejection rate; max-stat FWER → probability of ≥ 1 false band anywhere in the spectrum; permutation-FDR → under a complete null every rejection is false, so FDR reduces to that same family-wise quantity. Only under that definition do all three legitimately land on y = x. Drawing FWER's *per-wavenumber* rate on the same axis would put it near α / 668 and look like a bug.
- **The expected small conservatism.** `fwer_sig = abs_obs > fwer_threshold` is a strict inequality against the (1 − α) quantile of a discrete null of `n_perm` draws (`group_stats.py:90-91`), so the FWER curve should sit slightly *below* the diagonal. That is correct behaviour, annotated, not a miss.
- **What already exists in the repo — CORRECTION to the source material.** The research notes state no uniformity check exists. One does: `test_p_values_are_uniform_under_the_null` at `src/raman/analysis/test_shape_confounds.py:19-37` — 500 seeded replicates of pure noise (`ANALYSIS_SEED = 42`, `src/raman/core/analysis_seed.py:24`), `n_perm = 199`, KS-tested against Uniform(0,1) with `assert ks_p > 0.01`, plus an asserted floor of `1/(199+1) = 0.005`. **But it tests `shape_confounds.continuous_across_groups` (a Kruskal–Wallis label shuffle across k ≥ 2 nominal groups), not the per-wavenumber `group_stats.permutation_test` this figure is about.** Cite it as the precedent and the template; do not present it as this figure's data.
- **Quote-worthy, verbatim from that test's docstring (`test_shape_confounds.py:7-9`):** calibration is checked with a KS test against Uniform(0,1), *not* with "the fraction below 0.05 is about 0.05" — "that weaker check passes for many badly non-uniform distributions (anything symmetric about 0.5, for instance)". This is why Panel A must exist and Panel B alone is not enough. Put it under Panel A.
- **The two single-dataset null assertions that ship today, as the "before" state.** `test_null_data_has_few_fwer_rejections` — 60 cells × 25 wavenumbers of N(0,1), seed 7, `n_perm = 2000`, asserts `fwer_sig.sum() == 0` (`test_group_stats.py:99-105`); and its paired counterpart `test_paired_permutation_null_is_quiet` — 30 cells × 10 wavenumbers, seed 1, asserts `fwer_sig.sum() == 0` (`test_group_stats.py:254-258`). These are point checks, not curves.
- **The validity sentence the presenter says aloud:** per-spectrum preprocessing is blind to the group labels, so labels stay exchangeable and the p-values are exact regardless of normalization — `group_stats.py:19-22`, restated at `RESEARCH_NOTEBOOK.md:10115-10117`.
- **NUMBERS NOT IN THE REPO.** No p-histogram and no α-calibration curve for `group_stats.permutation_test` has ever been run or recorded. Until the presenter generates them, every numeric slot is `[PLACEHOLDER — presenter to supply]` and both panels carry `SCHEMATIC — NOT MEASURED`. Do not draw a plausible curve.

**Layout**
13.333 × 7.5 in, 16:9. TITLE band at top-left, `F51` in ANNOTATION mono top-right above the right-aligned section tag `STATISTICS`. BODY from y = 1.30 in to y = 6.55 in, split **6 + 6** on the 12-column grid with a 0.30 in gutter. Reading order left → right.

**Panel A** (columns 1–6, ~46 % of body width). A vertical histogram occupying the upper 78 % of the panel. x-axis `Uncorrected p-value (unitless, 0–1)`, ticks 0.0 / 0.2 / 0.4 / 0.6 / 0.8 / 1.0; 20 bins of width 0.05. y-axis `Wavenumbers per bin (n wavenumbers)`, ticks 0 and the expected-count level only. One horizontal dashed reference line across the full bin range at the uniform expectation, labelled in place at its right end. A short vertical dotted marker at the far-left edge with a leader line to the annotation naming the floor. Bottom 22 % of the panel: the two-line KS caveat text, left-aligned, ANNOTATION size.

**Panel B** (columns 7–12). A square-aspect scatter/line plot, equal x and y ranges 0.00–0.20, no top or right spine. The y = x diagonal runs corner to corner beneath the data. Three curves with markers at nominal α = 0.01, 0.02, 0.05, 0.10, 0.20, each labelled in place at its right-hand end — no legend. The per-curve sub-label naming the controlled quantity sits directly beneath each curve name at ANNOTATION size. A single conservatism note with a leader to the FWER curve near α = 0.05.

**LOCATOR INSET** bottom-right, 2.60 × 0.52 in, 18-segment rail, active run outlined, caption `S16–S17 · MODEL` — matching the sibling statistics/methods briefs.

**TAKEAWAY strip** full width from y = 6.65 in, 0.45 in tall, 3 px left rule in `SIG` `#6A3D9A`, sentence in HEAD weight 600 `INK`.

**Color & style application**
- Panel background `PANEL` `#F5F7FA`, 1 px `RULE` `#C7CDD6` border. Axes, spines and type `INK` `#1F2937`; ticks, units, annotations and both caveat blocks `INK-2` `#5B6572`.
- Histogram bars: `NEUTRAL-2` `#BFC6CF` fill with a 1 px `NEUTRAL-4` `#6B7480` border. Non-semantic data → the neutral ladder, per §2.6.
- Uniform reference line and the y = x diagonal: `INK-2` `#5B6572`, dashed `4,3`, 1.5 px. Discreteness-floor marker: `INK-2` dotted `1,3`.
- The three correction curves are **non-semantic categories** → `NEUTRAL` ladder plus shape plus line style plus direct labels, never hue alone: `Uncorrected p` = `NEUTRAL-4` `#6B7480`, solid 2 px, filled disk marker · `Max-stat FWER` = `NEUTRAL-3` `#98A1AC`, dashed `4,3`, open square marker · `Permutation-FDR` = `NEUTRAL-2` `#BFC6CF`, dotted `1,3`, open triangle marker. Shape and dash carry the distinction in greyscale.
- `SIG` `#6A3D9A` appears exactly once, as the TAKEAWAY left rule — nothing in these panels is significant, so no mark may wear it.
- No `RAMAN-532`, no `FL1`/`FL2`, no `PROBLEM` red: the discreteness floor is correct behaviour, not a defect, and colouring it red would misread the whole figure.
- Motifs reused: the LOCATOR INSET (§6) and the `SCHEMATIC — NOT MEASURED` treatment (§1.8) — ANNOTATION size, `INK-2`, dashed strokes on all data while the figure is in its pre-run state.
- Dark variant: swap base tokens and neutrals to the dark column; hues, dashes, marker shapes and layout unchanged.

**Annotations & callouts**
- Title: `Null calibration: proving the test does not lie when there is nothing there`
- Panel A head: `A  p-values under a no-effect simulation`
- Panel A axes: `Uncorrected p-value (unitless, 0–1)` · `Wavenumbers per bin (n wavenumbers)`
- In-plot on the reference line: `Uniform expectation`
- Floor callout: `Floor = 1/(n_perm + 1) ≈ 2.0 × 10⁻⁴ at N = 5000 — not a defect`
- Under Panel A: `Checked by KS test against Uniform(0,1), not "fraction below 0.05 ≈ 0.05" — that weaker check passes for many badly non-uniform distributions.` and `Precedent: test_shape_confounds.py — 500 replicates, n_perm = 199, KS p > 0.01`
- Panel B head: `B  Empirical vs nominal α`
- Panel B axes: `Nominal α (unitless)` · `Empirical error rate (fraction of null runs)`
- Diagonal label: `Perfect calibration (y = x)`
- Curve labels + sub-labels: `Uncorrected p` / `per-wavenumber rejections` · `Max-stat FWER` / `≥ 1 false band in the spectrum` · `Permutation-FDR` / `= FWER under a complete null`
- FWER leader: `Strict > against a discrete quantile — slightly conservative by design`
- Provenance line, bottom-left of body, ANNOTATION mono: `group_stats.permutation_test · label shuffle without replacement · seed 42`
- Pre-run state, once per panel: `SCHEMATIC — NOT MEASURED`; every numeric slot: `[PLACEHOLDER — presenter to supply]`

**Deliberately omitted**
- A legend — three curves are directly labelled, so a key would only restate them.
- The QQ-plot variant of Panel A — it says the same thing as the histogram and reads worse at 3 m.
- The paired sign-flip null (`group_stats.py:483`) — a second test family is a second figure.
- The KS statistic's own sampling distribution — one number with its threshold is the whole point.
- Per-wavenumber FWER rate on Panel B — it would sit near α/668 and read as a bug, not a control.

**Data / assets needed**
Both panels need a run that does not yet exist. The presenter must write a short script (no repo file needed; it can live in `tools/`) that: draws `n_sim` replicates of pure-noise spectra with no group effect, calls `raman.analysis.group_stats.permutation_test(spectra, mask_b, n_perm=…, alpha=…, seed=…)` from `src/raman/analysis/group_stats.py:146`, and records (a) the pooled `p_raw` array for Panel A, and (b) per nominal α, the fraction of replicates with ≥ 1 rejection under `fwer_sig` and `fdr_sig`, and the mean per-wavenumber rate under `p_raw < α`, for Panel B. Seed from `ANALYSIS_SEED = 42` (`src/raman/core/analysis_seed.py:24`) so the figure is reproducible; use the shipped defaults `N = 5000`, `α = 0.05` and the real cropped width of 668 wavenumbers (`configs/config.yaml:60`, `crop_range: [370.0, 3100.0]`). Template to copy: `src/raman/analysis/test_shape_confounds.py:19-37`. No micrograph, screenshot or session file is required.

**Prompt for a graphics AI**
Draw a flat, two-panel 16:9 scientific slide (13.333 × 7.5 in) on white `#FFFFFF`, no shadows, no 3D, Inter typeface. Title top-left in 28 pt: "Null calibration: proving the test does not lie when there is nothing there"; "F51" and "STATISTICS" top-right in 13 pt `#5B6572`. Two equal panels side by side, fill `#F5F7FA`, 1 px border `#C7CDD6`, labels "A" and "B" outside their top-left corners in 20 pt `#1F2937`. Panel A: a 20-bin histogram, bars `#BFC6CF` with 1 px `#6B7480` borders, x-axis "Uncorrected p-value (unitless, 0–1)" ticked 0.0–1.0, y-axis "Wavenumbers per bin (n wavenumbers)", one horizontal dashed `#5B6572` line labelled "Uniform expectation", a dotted marker at the left edge labelled "Floor = 1/(n_perm + 1) ≈ 2.0 × 10⁻⁴ at N = 5000 — not a defect". Panel B: a square plot, x "Nominal α (unitless)" and y "Empirical error rate (fraction of null runs)", both 0.00–0.20, a dashed `#5B6572` diagonal labelled "Perfect calibration (y = x)", and three directly-labelled curves — "Uncorrected p" solid `#6B7480` filled circles, "Max-stat FWER" dashed `#98A1AC` open squares, "Permutation-FDR" dotted `#BFC6CF` open triangles. Write "SCHEMATIC — NOT MEASURED" in 13 pt `#5B6572` inside each panel and "[PLACEHOLDER — presenter to supply]" at every numeric tick. Bottom strip: a 3 px `#6A3D9A` left rule then, in 20 pt `#1F2937`: "On no-effect data the pipeline returns uniform p-values and an empirical error rate on the nominal α — a significant band is evidence, not machinery."

---

### F52 — Is it biology, or is it just cell size?

**Section:** Statistics · **Priority:** supporting · **Type:** three-panel strip: stratified within-bin null, per-descriptor R² against log(area) with the flag line, and a morphology-only vs Raman model ladder on a shared axis

**Why this figure exists**

Cell size is the single most predictable hostile question in this project: dead cells round up and shrink, Raman amplitude scales with how much material sits in the 532 nm beam, and `cell_mean_intensity` integrates fluorescence *inside the same mask* that defines area — so size can drive the spectrum, the stain readout and the label all at once. Without this figure, every live/dead or condition difference in the talk is answerable with one sentence from the audience ("that's just size") and the presenter has nothing to point at but the phrase "we checked". The repo's own external review flags exactly this gap for the interactive tabs (`docs/planning/REVIEW_FINDINGS.md:142`), and the ML spec carries the standing warning "watch **size-as-confound** (the live/dead baseline already exploits dead-cell size)" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:148`). Three independent checks — a size-matched null, a per-feature leakage audit, and a morphology-only model the Raman model must beat — are far harder to wave away than any one of them, because they fail in different ways. The figure also lets the presenter be honest about status: two of the three checks are shipped, tested, pure-Python modules that are **not yet wired to any UI panel** (`docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md:21`, Phase 4 unbuilt).

**The one takeaway**

*A Raman difference is only accepted as biology after it survives a size-matched permutation null, a per-feature size-leakage audit, and a morphology-only model it must beat.*

**What it must show**

Panel A — the size-matched null (`src/raman/analysis/shape_confounds.py`)
- Cells are cut into area quantiles (default `n_quantiles=4`, `make_strata`, line 125) and labels are shuffled **within** each bin (`_shuffle`, lines 112–122). Verified.
- The stated reason, verbatim from the module docstring (lines 21–25): an unrestricted shuffle tests "are labels exchangeable at all", which they are not; the within-stratum shuffle tests "given cells of the same size and focus, do the classes still differ?"
- Strata may combine area quantiles **and focal band** (docstring line 24; `make_strata` accepts mixed continuous/categorical inputs, lines 125–147). Verified.
- Statistic = Kruskal–Wallis H from ranks, tie-corrected, evaluated against a **permutation** null rather than the chi-square approximation, "unreliable at the per-group sample sizes here (a class can legitimately hold 20 cells)" (lines 14–19, `_kruskal_h` lines 55–83). Verified.
- p = (count + 1)/(n_perm + 1) (line 192) — the floor is 1/(n_perm+1). Verified.
- `n_strata` must be printed on the panel, because "a stratification that leaves most cells alone is not doing any work" (`make_strata` docstring, lines 128–131). Verified.
- Planted-confound proof, `src/raman/analysis/test_shape_confounds.py:91–113`: n = 240 cells, values driven **entirely** by size (`4.0 × log_area + N(0, 0.25)`), labels = the median size split, `n_perm=499`, 8 quantile strata. Asserted: unrestricted **p < 0.01** (the false positive fires), stratified **p > unrestricted**. The exact stratified p is asserted only as an inequality, never printed → `[PLACEHOLDER — presenter to supply]`.
- Its control, lines 116–127: a genuine size-free effect still reaches **p ≤ 2/500** after stratification — stratification does not simply destroy power. Verified.
- The two null distributions themselves are illustrative shapes, not measured → the panel carries `SCHEMATIC — NOT MEASURED` and dashed strokes.

Panel B — the size-leakage audit (`shape_confounds.size_leakage_report`, lines 330–354)
- Per-descriptor **R² against log area**, "what turns `include_size=False` from a nominal claim into a checkable one" (docstring lines 331–336). Verified.
- Flag threshold `r2_flag = 0.25`; a column above it is marked `size_linked = True` (lines 330, 353). Verified.
- Real descriptor names, from `src/raman/imaging/shape_descriptors.py:42–46, 96–105`: `D1_norm`, `elongation`, `solidity`, `circularity`, `curvature_extrema`, `radial_sd`, plus 4 columns per harmonic 2…order (`efd_n_cols(order) = 4·(order−1)+1`) and the optional `log10_area_px`. At the maximum shipped order 8 that is 29 EFD + 5 scalars = **34 columns**. Verified.
- Caveat that must appear: the report is a **univariate linear** R² per column (`np.corrcoef`, line 351) — joint or nonlinear leakage across several columns is not caught.
- All bar values → `[PLACEHOLDER — presenter to supply]`. No size-leakage R² has ever been run on real cells in this repo (searched `RESEARCH_NOTEBOOK.md`, `docs/`).

Panel C — the model ladder (`experiments/livedead_ml_experiment.py`)
- Four rungs on one axis, all leakage-safe out-of-fold: `null` (predict the train mean, line 158), `label-permutation control` (must collapse to chance, lines 285–291), `morphology-only` (cell **area** + `log1p(area)`, StandardScaler + Ridge α = 1.0, lines 161–163 — "the 'is the Raman even needed?' control", line 21), and the Raman model (mean spectrum → StandardScaler + PLS / ridge / RF / HGB, lines 165–182). Verified.
- Headline Raman value: continuous **Spearman ρ ≈ 0.42**, binary **ROC-AUC ≈ 0.69**, "both beating the morphology-only and permutation controls" (`experiments/README.md:58`; restated `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`). Verified.
- The morphology-only rung's own ρ is **not recorded anywhere in this repo** → `[PLACEHOLDER — presenter to supply]`. Do not draw a plausible bar height and then label it.
- Evaluation constants: `SEED = 1234`, `N_SPLITS = 5`, `N_REPEATS = 3` (lines 58–60), bootstrap CI `n_boot = 2000` (line 140), class balance ~7 % positive so the continuous target is primary (docstring lines 20–22). Verified.
- Two caveats that must ride on the panel: **single batch**, and the winner is chosen as best-of-nine on the same pooled OOF metric with no outer split, which makes the headline ρ optimistically biased (`docs/planning/REVIEW_FINDINGS.md:174`). Verified.
- `n` cells → `[PLACEHOLDER — presenter to supply]`.

Build status, which the figure must not hide
- Panels A and B: the maths is built and tested (~19 tests in `src/raman/analysis/test_shape_confounds.py`), but nothing in `src/` calls `make_strata`, `continuous_across_groups`, `covariate_contingency` or `size_leakage_report` — the confound panel is Phase 4 and unbuilt (`docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md`, "not yet wired to a UI"). Status word: `PARTLY BUILT`.
- Panel C: built and run once, outside the app, in `experiments/`. Status word: `BUILT`.
- Not shown here but adjacent (leave to speaker notes): the Cramér's V covariate check, `CRAMERS_V_FLAG = 0.3`, over `("segmentation_source", "focal_band", "acquisition_round")` (lines 219, 274).

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: `Is it biology, or is it just cell size?` at TITLE 28/600, left margin 0.55 in; `F52` in ANNOTATION mono top-right; `STATISTICS` in ANNOTATION caps right-aligned on the title baseline. Body 1.30–5.95 in. Three equal panels, 4+4+4 columns, each **3.87 in wide**, gutters 0.31 in, panel lefts at x = 0.55 / 4.73 / 8.91 in, right edge 12.78 in. Panel fill `PANEL`, 1 px `RULE` border, inner padding 0.18 in. Labels `A` `B` `C` at HEAD 20/600, outside each panel's top-left, 0.10 in left / 0.02 in up. Reading order strictly A → B → C. A 4 px BUILD-STATUS stripe runs along each panel's bottom edge with its status word in ANNOTATION caps at the stripe's right end.

**Panel A (≈33 % of body).** Panel head at top: `Shuffle inside the size bin`. Upper two-thirds: four vertical lanes, each 0.62 in wide with a 0.10 in gap, filled `NEUTRAL-1`, captioned beneath at ANNOTATION `Q1` `Q2` `Q3` `Q4` and, once under the whole strip, `Cell area quantile (µm², 4 bins)`. Each lane holds 8 markers in two staggered columns — filled `NEUTRAL-4` disks (Ø 0.09 in) = class A, open `NEUTRAL-3` rings = class B — drawn so lane Q1 is visibly A-heavy and Q4 B-heavy. One 2 px `INK-2` curved dataflow arrow loops **inside** lane Q2, labelled `shuffle within bin`. One 2 px `PROBLEM` dashed arrow crosses from Q1 to Q4 with a `✕` at its midpoint, labelled `shuffle across bins`. Lower third: a single horizontal axis, `Kruskal–Wallis H (unitless)`, left tick labelled `0`, no other ticks; two dashed 1.5 px `NEUTRAL-3` outline curves on it — a narrow one near the left (unrestricted null) and a wide one to its right (within-bin null) — each labelled in place; one solid 2 px `INK` vertical line for the observed H. `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` inside the plot area.

**Panel B (≈33 %).** Head: `Does the descriptor secretly encode size?`. Horizontal bar chart, 7 rows top→bottom: `D1_norm`, `elongation`, `solidity`, `circularity`, `curvature_extrema`, `radial_sd`, `EFD harmonics 2–8 (29 cols, worst shown)`. Row labels in LABEL at the left, bars growing right. x-axis `R² of descriptor vs log₁₀(cell area) (unitless, 0–1)`, range 0–1.0, exactly 5 ticks: `0` `0.25` `0.5` `0.75` `1.0`. A vertical 1.5 px `PROBLEM` dashed rule at x = 0.25, labelled above the axis `flag: R² > 0.25`. Bars left of the rule `NEUTRAL-3`; any bar crossing it `PROBLEM` fill with a 45°-free solid fill and its name repeated in `PROBLEM`. Every bar length is `[PLACEHOLDER — presenter to supply]`, written once as an ANNOTATION line under the axis rather than seven times.

**Panel C (≈33 %).** Head: `Must beat morphology alone`. Four horizontal rungs on one shared axis, top→bottom: `Null (predict train mean)`, `Label-permutation control`, `Morphology-only (area + log₁₊area)`, `Raman mean spectrum (best of 9, OOF)`. Each rung is a 0.16 in bar with a filled end-marker. x-axis `Spearman ρ, out-of-fold (unitless)`, range 0–0.6, 4 ticks: `0` `0.2` `0.4` `0.6`. Only the Raman rung carries a real value, 0.42, with its end-marker and a direct in-place label `ρ ≈ 0.42`; the three control rungs are drawn as short hollow stubs ending at an ANNOTATION `[PLACEHOLDER — presenter to supply]` except the null, which is pinned at 0 by construction. A 0.30 in-tall caveat chip sits under the axis, `PANEL` fill, 1 px `RULE`, three ANNOTATION lines.

Bottom-right **locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in (0.10 in above the takeaway strip): standard 18-segment rail, 0.115 in segments, six phase groups, active run inside `MODEL`, caption `S16–S17 · MODEL` — `[PLACEHOLDER — presenter to confirm against F19]`. Under panels A and B, x 0.55–8.60 in, y 6.03–6.45 in: one ANNOTATION `INK-2` provenance line. **Takeaway strip** from y = 6.65 in, height 0.45 in, full width: 3 px left rule in `SIG` `#6A3D9A`, then the takeaway sentence in HEAD 20/600 `INK`.

**Color & style application**

- `NEUTRAL-1 #DDE1E7` — the four area-quantile lanes in A; non-semantic structure only.
- `NEUTRAL-4 #6B7480` filled disk = class A · `NEUTRAL-3 #98A1AC` open ring = class B. Two arms of a contrast with no meaning in the palette, so value + fill state + direct labels carry it, never hue.
- `NEUTRAL-3` dashed outline — both schematic null distributions in A; `INK #1F2937` solid 2 px vertical line — the observed statistic.
- `INK-2 #5B6572` — the "shuffle within bin" dataflow arrow (2 px, open 30° V-head), all annotation, units, the provenance line.
- `PROBLEM #C0392B` — used twice and only for failure: the struck-out cross-bin shuffle arrow in A (dashed + `✕`, per motif 7) and, in B, the R² = 0.25 flag rule plus any bar that crosses it (an at-risk consequence: size in the feature set).
- `RAMAN-532 #17A81A` — the Raman rung in C only. This is the licensed reuse: the prediction comes *from* Raman. Its bar is solid with a filled end-marker; controls are hollow stubs, so shape separates them in greyscale.
- `SIG #6A3D9A` — the 3 px takeaway rule only. No data mark uses it.
- `SOFTWARE #46618C` — the active run in the locator rail, and the solid BUILD-STATUS stripe under panel C. `NEUTRAL-2 #BFC6CF` at 50 % — the PARTLY BUILT stripes under A and B.
- `PANEL #F5F7FA` fill, `RULE #C7CDD6` 1 px borders. No gradient, no shadow, no third-dimension anywhere.
- Motifs reused: dataflow vs struck-out arrow (§6.7), BUILD-STATUS stripe (§6.11), locator rail (§5). No cell glyphs, no laser spots, no spectra sparklines — this figure is entirely statistical.
- Redundant encoding audit: A separates its two classes by fill state and label, not hue; B separates pass/flag by position relative to a drawn rule *and* hue; C separates Raman from controls by fill state *and* hue *and* the only real number on the axis. Green (`RAMAN-532`) and crimson (`PROBLEM`) never appear in the same panel.

**Annotations & callouts**

- Title: `Is it biology, or is it just cell size?`
- Panel heads: `A  Shuffle inside the size bin` · `B  Does the descriptor secretly encode size?` · `C  Must beat morphology alone`
- A, in-place: `shuffle within bin` · `shuffle across bins` · `Class A` · `Class B` · `Q1` `Q2` `Q3` `Q4` · `Cell area quantile (µm², 4 bins)` · `Kruskal–Wallis H (unitless)` · `unrestricted null` · `within-bin null` · `observed H` · `SCHEMATIC — NOT MEASURED`
- A, under the axis: `Unrestricted shuffle: p < 0.01 — but the labels ARE the size split` / `Within-bin shuffle: p = [PLACEHOLDER — presenter to supply]` / `n_strata = [PLACEHOLDER — presenter to supply] · p = (count + 1)/(n_perm + 1)`
- A, one-line rationale in ANNOTATION: `"Given cells of the same size and focus, do the classes still differ?"`
- B, axis: `R² of descriptor vs log₁₀(cell area) (unitless, 0–1)`; flag label `flag: R² > 0.25`; under the axis: `All bar values [PLACEHOLDER — presenter to supply] · univariate linear R², one column at a time`
- C, axis: `Spearman ρ, out-of-fold (unitless)`; rung labels as listed above; in-place `ρ ≈ 0.42`
- C, caveat chip, three lines: `n = [PLACEHOLDER — presenter to supply] cells · single batch` / `5-fold × 3 repeats, seed 1234 · bootstrap CI, 2000 resamples` / `winner = best of 9 on the same OOF metric → ρ is optimistic`
- Status words at each stripe's right end: `PARTLY BUILT` (A), `PARTLY BUILT` (B), `BUILT` (C)
- Provenance line under A and B: `shape_confounds.py (built, tested, not yet wired to a panel) · livedead_ml_experiment.py (run once, single session)`
- Locator caption: `S16–S17 · MODEL` `[PLACEHOLDER — presenter to confirm against F19]`
- Takeaway: `A Raman difference is only accepted as biology after it survives a size-matched null, a per-feature size-leakage audit, and a morphology-only model it must beat.`

**Deliberately omitted**

- The Cramér's V covariate contingency (`CRAMERS_V_FLAG = 0.3`, segmentation source / focal band / acquisition round) — a fourth check would break the three-panel rhythm and needs its own figure.
- The Kruskal–Wallis rank formula and the tie correction — the audience needs the null's construction, not the statistic's algebra.
- The pairwise max-statistic FWER follow-ups — a level of detail below the takeaway.
- The other eight models in the ladder (PLS, ridge, RF, HGB, three all-points variants) — only the best matters against the baseline.
- Binary ROC-AUC ≈ 0.69 and PR-AUC — the continuous ρ is the project's primary target; carrying both doubles the axis for no extra argument.

**Data / assets needed**

None of the three panels can be drawn with real numbers today; the figure is structurally exact and numerically placeholdered. The presenter must supply, by running the shipped code:
1. `src/raman/analysis/shape_confounds.py` → `make_strata(area, focal_z)` + `continuous_across_groups(values, labels, strata=...)` on a real well, giving the unrestricted p, the stratified p, `n_strata`, and the observed H for panel A.
2. `src/raman/analysis/shape_confounds.py::size_leakage_report(X, feature_names(order), log10_area)` on that well's shape feature matrix, giving the seven R² values for panel B.
3. `experiments/livedead_ml_experiment.py <session.zip>` (needs Herb's own saved session — the repo backs up code only), giving n cells and the morphology-only ρ for panel C; the Raman ρ ≈ 0.42 is already published in `experiments/README.md:58`.
4. The locator inset's S-number, read off F19.
No screenshots, micrographs or raster assets are required.

**Prompt for a graphics AI**

Draw a flat, vector, 13.333 × 7.5 in light-background (`#FFFFFF`) scientific slide titled "Is it biology, or is it just cell size?" in Inter 28 pt semibold, top-left, with "F52" and "STATISTICS" small at the top-right in `#5B6572`. Below, three equal panels (fill `#F5F7FA`, 1 px `#C7CDD6` border) labelled A, B, C outside their top-left corners. Panel A, "Shuffle inside the size bin": four grey vertical lanes (`#DDE1E7`) labelled Q1–Q4 under the axis title "Cell area quantile (µm², 4 bins)", each holding small filled `#6B7480` disks (Class A) and open `#98A1AC` rings (Class B); one dark-grey curved arrow looping inside a lane labelled "shuffle within bin", and one dashed crimson `#C0392B` arrow with an ✕ crossing lanes labelled "shuffle across bins"; beneath, a horizontal axis "Kruskal–Wallis H (unitless)" carrying two dashed grey bell curves ("unrestricted null", "within-bin null") and one solid dark vertical line ("observed H"), with "SCHEMATIC — NOT MEASURED" in small grey. Panel B, "Does the descriptor secretly encode size?": a horizontal bar chart of seven descriptor names (D1_norm, elongation, solidity, circularity, curvature_extrema, radial_sd, EFD harmonics 2–8) on axis "R² of descriptor vs log₁₀(cell area) (unitless, 0–1)", ticks 0/0.25/0.5/0.75/1.0, with a dashed crimson vertical rule at 0.25 labelled "flag: R² > 0.25". Panel C, "Must beat morphology alone": four horizontal rungs — Null, Label-permutation control, Morphology-only (area + log₁₊area), Raman mean spectrum — on axis "Spearman ρ, out-of-fold (unitless)", ticks 0/0.2/0.4/0.6; only the Raman rung is solid green `#17A81A` labelled "ρ ≈ 0.42", the rest hollow grey. Write "[PLACEHOLDER — presenter to supply]" in 13 pt grey wherever a number is missing. Bottom strip: a 3 px purple `#6A3D9A` left rule and the sentence "A Raman difference is only accepted as biology after it survives a size-matched null, a per-feature size-leakage audit, and a morphology-only model it must beat." No 3D, no shadows, no icons, no legend.

---

> **REVISION: MERGE→F64** — F53 and F64 have near-identical takeaways; F81's governed split is the same gate from the loading side. Keep the ML copy because that is where G09's missing generalization estimate lands.

### F53 — Scoring well is not generalizing: cell-grouped vs batch-grouped validation

**Section:** Statistics · **Priority:** core · **Type:** side-by-side contrast of what each CV scheme holds out, with a "licenses you to claim / does not" line under each, a headline metric card with its three asterisks, and a locked two-rung ladder gated on n_batches ≥ 2

**Why this figure exists**

The audience's real question after any ML slide is "would that number survive a new prep?" — and for this platform the honest answer today is "unknown, and here is why." The current Raman→live/dead result (ρ ≈ 0.42 continuous, ROC-AUC ≈ 0.69 binary; `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`) was produced on one well, 2,051 cells, one prep, with a random cell-level `StratifiedKFold`. Without this figure the presenter has to either overclaim (let the room hear "generalizes") or undersell (let the room hear "weak result"); with it, the modest number becomes a deliberately-scoped one and the upgrade path is visible. It also pre-empts the single most common reviewer objection to single-cell ML — that grouping was done at the wrong level — by showing that two different guarantees are being separated on purpose, not conflated.

**The one takeaway**

*Keeping a cell's points together prevents leakage; only leaving out a whole biological prep estimates generalization — so with one prep we report the within-batch number and withhold the other.*

**What it must show**

- **Panel A — cell-grouped k-fold = a leakage control.** Verified: the reference script's point-level ("MIL") approach maps point rows to cell rows so "no test point ever informs training (points within a cell stay together)" — `experiments/livedead_ml_experiment.py:184-186`. The CV unit is the cell: `StratifiedKFold(n_splits=5, shuffle=True)` repeated 3× (`N_SPLITS = 5`, `N_REPEATS = 3`, `SEED = 1234`; `experiments/livedead_ml_experiment.py:58-60, :134`). Dataset carries ~2.6 points per cell (`experiments/livedead_ml_experiment.py:27`).
- **Panel B — batch-grouped (LOBO) = a generalization estimate.** Verbatim source: "Two different guarantees must never be conflated: **cell-grouping** (keep a cell's points together — a multiple-instance *leakage control*) vs **batch-grouping** (leave a whole batch out — a *generalization estimate*)" — `docs/superpowers/specs/2026-07-15-ml-tab-design.md:111`. Definition: group by `batch_id` (one prep/day/operator run), train on all batches but one, test on the unseen batch, rotate — `:110`. Caveat that must be on the panel: `batch_id` ≠ well ≠ plate — "A plate's wells are often one batch, so grouping by well or plate does **not** give a generalization estimate" (`:111`).
- **Headline metric card with three asterisks.** ρ ≈ 0.42 (Spearman on pooled out-of-fold predictions, unitless) and ROC-AUC ≈ 0.69 (binary FL > gate, unitless) — `ml-tab-design.md:24`, restated at `docs/planning/REFACTORING_PLAN.md:234`. n = 2,051 cells (`src/raman/analysis/results_snapshot.py:10`), one well, one prep. Asterisks: ① single batch, so there is nothing to leave out; ② random cell-level k-fold — "cell-split leaks and inflates AUC; the single-batch ~0.69 can't estimate generalization" (`REFACTORING_PLAN.md:234-237`); ③ selection optimism — the script compares ~9 approaches on pooled-OOF Spearman ρ then takes `best = max(..., key=spearmanr(y, reg_oof[k]))` over that same OOF vector with no outer split (`experiments/livedead_ml_experiment.py:283-284`), and "for a modest rho~0.42 the optimism is non-trivial for a number that will be quoted" (`docs/planning/REVIEW_FINDINGS.md:174`).
- **Controls line (one line, in the card).** Every run prints its floor: train-mean null, a morphology-only cell-area baseline, and a label-permutation negative control that "must be ~0" — `experiments/livedead_ml_experiment.py:158-165, :283-291`; `ml-tab-design.md` §7.
- **The two-rung ladder with a gate.** Rung 1 = within-batch / optimistic (what we have). Rung 2 = cross-batch LOBO (what counts). Gate condition `n_batches ≥ 2`, from the spec: the governed split choke-point "selects the **coarsest available grouping** and **refuses to emit a 'generalization' metric when `n_batches == 1`**, labelling any single-batch result loudly as *within-batch / optimistic*" — `ml-tab-design.md:112`, mechanism at §13 (`:252`).
- **CORRECTION 1 — the lock is specified, not built.** The brief's premise "the pipeline is built to refuse" is only half true and the figure must say so. BUILT: `src/raman/analysis/batch_grouping.py` (`derive_batch_id`, `n_batches`), wired at `src/raman/analysis/analysis_ingest.py:123-124`, tested in `src/raman/analysis/test_batch_grouping.py:19-25`. NOT BUILT: the split choke-point that does the refusing — `ml-tab-design.md` is marked "Status: Design (polished, not yet planned or implemented)" (`:9`), and a grep of `src/` for `roc_auc` / `cross_val` / `StratifiedKFold` / `GroupKFold` / `train_test_split` returns **nothing**. Rung 2 therefore carries the vertical-hatch `SPECIFIED, NOT BUILT` build stripe; only the counter is solid.
- **CORRECTION 2 — today's count is 0, not 1.** The sole `build_art_from_merged` caller passes no `sessions=`, so production `batch_id` is uniformly `"batch0"` = `LEGACY_BATCH`, and `n_batches()` deliberately excludes that sentinel: "a well of all-undated cells has 0 identified batches (nothing to leave out in leave-one-batch-out)" — `batch_grouping.py:44-54`, proven at `test_batch_grouping.py:19-25`; production state at `RESEARCH_NOTEBOOK.md:496-499`. The footer must read `n_batches() = 0`, not 1.
- **CORRECTION 3 — the refusal blocks a claim, not the work.** "**Nothing gates on batch count:** single-batch modelling stays fully allowed (`n_batches()` is exposed only so a later advisor can *label* a single-batch result 'within-batch / optimistic,' never to block exploration)" — `RESEARCH_NOTEBOOK.md:499-501`.
- **CORRECTION 4 — even two batches would not be enough yet.** Today's `batch_id` is a Phase-0 placeholder derived from `acq_date`, i.e. a measurement **visit**, not an independent prep: "A single prep measured across two days would be over-split into two 'batches'; two preps measured on the same day would be collapsed into one … NOT yet the honest leave-one-batch-out unit" — `batch_grouping.py:3-9`; same reasoning at `RESEARCH_NOTEBOOK.md:487-495`. The gate label must therefore read *2 real preps*, not *2 dates*.
- **No numeric success target exists.** No pre-registered "ρ ≥ X cross-batch" threshold appears anywhere in the specs or plans — the pre-registered criterion is procedural (honest LOBO + controls intact). Draw it as `Pre-registered target ρ: [PLACEHOLDER — presenter to supply]`.

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: title left, `STATISTICS` right-aligned on the same baseline, `F53` in ANNOTATION mono above it. Body 1.30–6.55 in. Takeaway strip from y = 6.65 in.

*Upper zone, y = 1.30–4.30 in (≈57 % of body height), split 6 + 6 columns with a 0.30 in gutter:*

- **Panel A** (x 0.55–6.30 in), heading `A · Cell-grouped k-fold — a leakage control`. Inside: one horizontal strip of 12 equal 0.30 in squares = cells, left 9 filled `NEUTRAL-1` labelled `TRAIN`, right 3 filled `NEUTRAL-4` labelled `TEST`, separated by a 1 px `RULE` vertical. Above the first TEST square, a 0.42 in Huh7 cell glyph (near-circular) containing 3 laser-spot disks, connected to its square by a thin `INK-2` leader and an `INK-2` brace reading `all of this cell's points move together`. Bottom-left of the panel, one `FIX` chip. Two licence lines at the panel foot.
- **Panel B** (x 6.60–12.78 in), heading `B · Leave-one-batch-out — a generalization estimate`. Inside: two stacked blocks, `Batch 1` (a row of 12 `NEUTRAL-1` squares, solid) and `Batch 2` (same row, filled `NEUTRAL-3` with **vertical hatch** = planned/not built), the whole `Batch 2` block bracketed and arrowed right into a `TEST` box by a 2 px `INK` causality arrow labelled `held out entirely`. A 1.5 px `INK-2` dashed `BLANK`-style outline is unnecessary; the hatch carries it. Two licence lines at the panel foot.

*Lower zone, y = 4.56–6.55 in (≈38 %), split 7 + 5 columns:*

- **Panel C — headline metric card** (x 0.55–7.20 in), `PANEL` fill, 1 px `RULE` border. Top row: the two numbers at LABEL weight 500, large; second row the n-chip; then three OPEN asterisk badges stacked ①②③, each a 0.26 in `PANEL`-filled rounded square with a 1.5 px `PROBLEM` outline and a `!`, followed by one line of text; then the controls line and the module line in ANNOTATION mono.
- **Panel D — the ladder** (x 7.50–10.05 in, y 4.56–6.55 in; kept clear of the locator inset by ending at x = 10.05 in). Two architecture layer-blocks stacked bottom-to-top with a `GATE` diamond between them on the connecting riser. Rung 1 at the bottom: 4 px left accent `SOFTWARE`, bottom BUILD-STATUS stripe solid `SOFTWARE`, status word `BUILT`. Riser up to the diamond (0.55 in across). Reject arm exits right as a dashed 2 px `PROBLEM` arrow with a `✕`. Pass arm continues up as a solid `INK` causality arrow into rung 2 at the top: 4 px left accent `SOFTWARE`, bottom stripe **vertical-hatched `NEUTRAL-3`**, status word `SPECIFIED, NOT BUILT`. A `Today:` chip sits under rung 1.

*Locator inset* — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip; standard 18-segment rail, six phase groups, active run inside `MODEL`, caption `[PLACEHOLDER — presenter to confirm stage number against F19] · MODEL`.

Reading order: A → B (left to right), then C → D. Nine primary graphical objects total: A's fold strip, A's cell glyph, B's two batch blocks, B's held-out arrow, C's number block, C's three asterisk badges (one group), D's two rungs, D's gate.

**Color & style application**

- `PANEL` `#F5F7FA` + 1 px `RULE` `#C7CDD6` for all four panel boxes; `INK` `#1F2937` for type and causality arrows; `INK-2` `#5B6572` for annotation, braces and leaders.
- `NEUTRAL-1` `#DDE1E7` = training cells; `NEUTRAL-4` `#6B7480` = held-out cells (≈40 L* separation on same-shape squares); `NEUTRAL-3` `#98A1AC` + **vertical hatch** = the second batch that does not exist yet (hatch angle is the fixed "planned / not built" code).
- `CELL-EDGE` `#E8B10A` 2 px = the cell-glyph outline, with `BF` fill `#E9EBEE`; `RAMAN-532` `#17A81A` filled disks = that cell's acquired Raman points (laser-spot glyph, `not to scale`); `FL1` `#2E74D9` = the live/dead label chip attached to the cell, since FL1 is the stain being predicted.
- `FIX` `#0F766E` appears exactly once, as a filled chip with a `✓` reading `GUARD` in Panel A — cell-grouping is the leakage guard.
- `PROBLEM` `#C0392B` appears only as (i) the three OPEN asterisk badges (PANEL fill + 1.5 px PROBLEM outline, per the OPEN-item rule) and (ii) the gate's dashed reject arm with its `✕`. It is never a same-shape sibling of a green mark, so the deuteranopia green/crimson rule holds.
- `SOFTWARE` `#46618C` = the ladder rungs' accent bars and build stripes, and the locator's active segments. `GATE` = `INK` outline diamond on `PANEL` fill.
- Motifs reused: cell glyph, laser-spot glyph, dataflow vs causality arrows, problem/OPEN badge, fix badge, gate diamond, architecture layer-block with BUILD-STATUS stripe. Type: Inter throughout; JetBrains Mono for `batch_grouping.py`, `n_batches()`, `batch0`, `StratifiedKFold`, `experiments/livedead_ml_experiment.py`. Dark variant swaps base + hue tokens per §8; hatch, dash and layout identical.

**Annotations & callouts**

- Title: `Scoring well is not generalizing: cell-grouped vs batch-grouped validation`
- Panel A heading: `A · Cell-grouped k-fold — a leakage control`
- Panel A strip labels: `TRAIN` · `TEST` · brace `all of this cell's points move together (~2.6 points per cell)`
- Panel A fix chip: `✓ GUARD`
- Panel A licence lines: `LICENSES: "no held-out point informed training"` / `DOES NOT LICENSE: "this works on a new prep"`
- Panel B heading: `B · Leave-one-batch-out — a generalization estimate`
- Panel B block labels: `Batch 1 (one prep)` · `Batch 2 — does not exist yet` · arrow label `held out entirely`
- Panel B licence lines: `LICENSES: "this works on a prep the model never saw"` / `DOES NOT LICENSE: cross-instrument or cross-cell-line transfer`
- Panel B caveat: `batch_id ≠ well ≠ plate — wells of one plate are usually one batch`
- Panel C heading: `Raman → live/dead, today`
- Panel C numbers: `ρ = 0.42` `Spearman, pooled out-of-fold (unitless)` · `ROC-AUC = 0.69` `binary FL > gate (unitless)`
- Panel C n-chip: `n = 2,051 cells · 1 well · 1 prep · single batch`
- Panel C asterisks: `① Single batch — there is nothing to leave out` / `② Random cell-level 5-fold × 3 repeats — a leakage control, not a generalization estimate` / `③ Best of ~9 approaches chosen on the same out-of-fold vector — no outer split`
- Panel C controls line: `Printed every run: train-mean null · cell-area-only baseline · label-permutation control (must collapse to ~0)`
- Panel C provenance line: `experiments/livedead_ml_experiment.py — reference script, not in the shipped app`
- Panel C target line: `Pre-registered target ρ: [PLACEHOLDER — presenter to supply]`
- Panel D rung 1: `RUNG 1 — within-batch / optimistic (what we have)` · stripe word `BUILT`
- Panel D gate: `n_batches ≥ 2 real preps?` · reject arm `REJECT → report within-batch, withhold the generalization metric` · beneath the diamond `SPECIFIED, NOT BUILT`
- Panel D rung 2: `RUNG 2 — cross-batch LOBO (what counts)` · stripe word `SPECIFIED, NOT BUILT`
- Panel D today-chip: `Today: n_batches() = 0 — every cell carries the "batch0" unknown-date sentinel`
- Panel D footnote: `The gate withholds a claim, never the analysis` and `Today's batch_id is an acq_date placeholder — a measurement visit, not a prep`
- Locator caption: `[PLACEHOLDER — presenter to confirm against F19] · MODEL`
- Takeaway strip (3 px `FIX` `#0F766E` left rule): `Cell-grouping stops leakage; only leaving out a whole prep estimates generalization — with one prep, we report the first and withhold the second.`

**Deliberately omitted**

- Nested HPO inside the training batches (`ml-tab-design.md:113`) — a fourth idea; it belongs on the ML-harness figure.
- The names of the ~9 compared approaches (PLS, ridge, RF, HGB, MIL-mean…) — the count is the point, not the roster.
- PR-AUC and the ~7 % class-imbalance argument — true and important, but it is a different asterisk about metric choice.
- The `acq_date → round_id → batch_id` derivation mechanics — one caveat line carries all the audience needs.
- Any fold-by-fold score table or CI whiskers — the figure argues about the *scheme*, not the spread.

**Data / assets needed**

None — fully schematic; every number is quoted from repo text, not re-run. If the presenter wants a live table instead of the card, it comes from `experiments/livedead_ml_experiment.py` (currently broken: a stale `import preprocess` from the package migration, and it needs an external session `.zip`), so treat any re-run as new work. Source lines to re-check before the talk if the repo moves: `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24, 110-112, 252`; `src/raman/analysis/batch_grouping.py:3-9, 44-54`; `src/raman/analysis/test_batch_grouping.py:19-25`; `experiments/livedead_ml_experiment.py:58-60, 134, 184-186, 283-284`; `docs/planning/REVIEW_FINDINGS.md:174`; `docs/planning/REFACTORING_PLAN.md:234-237`; `RESEARCH_NOTEBOOK.md:487-501`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title "Scoring well is not generalizing: cell-grouped vs batch-grouped validation"; right-aligned "STATISTICS" and "F53" in grey `#5B6572`. Upper half, two equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders. Left panel "A · Cell-grouped k-fold — a leakage control": a row of twelve small squares, nine light grey `#DDE1E7` marked TRAIN, three dark grey `#6B7480` marked TEST; above one TEST square an amber-outlined (`#E8B10A`) round cell shape filled `#E9EBEE` holding three small green `#17A81A` dots, braced "all of this cell's points move together"; a teal `#0F766E` chip "✓ GUARD". Right panel "B · Leave-one-batch-out — a generalization estimate": two stacked rows of squares, "Batch 1 (one prep)" solid, "Batch 2 — does not exist yet" in `#98A1AC` with vertical hatching, an arrow moving the whole second row out, labelled "held out entirely". Lower left, a metric card: "ρ = 0.42", "ROC-AUC = 0.69", "n = 2,051 cells · 1 prep", and three small crimson-outlined `#C0392B` badges numbered ①②③. Lower right, two stacked blocks with blue `#46618C` left bars — bottom "RUNG 1 — within-batch / optimistic (BUILT)", top "RUNG 2 — cross-batch LOBO (SPECIFIED, NOT BUILT)" — joined by a diamond reading "n_batches ≥ 2 real preps?" with a dashed crimson reject arrow. Bottom strip: a 3 px teal rule and the sentence "Cell-grouping stops leakage; only leaving out a whole prep estimates generalization."

---

> **REVISION: MERGE→F80** — Three figures asking 'how do we know it is right'. F80 is the only one carrying evidence (plant a signal, delete the fix). A test count is not coverage: replace F79's number with a named blind-spot band - drivers, parsers, Qt panel logic.

### F54 — The validation ladder: from hand-checked value to mutation proof

**Section:** Statistics · **Priority:** core · **Type:** four-rung ladder (hand-computed value → independent brute-force oracle → exact enumerated null → mutation-proven guard), each rung carrying its concrete artifact from one worked test

**Why this figure exists**
By this point in the talk the audience has watched permutation nulls, max-statistic FWER, permutation-FDR and TOST all come out of code this one presenter wrote, and the unasked question is "how do you know your own statistics code is right?". "We have tests" is not an answer, because a fully green suite can certify a wrong answer — this project has a written rule requiring every new guard to be proven RED on the bug it guards, precisely because that happened. The Jonckheere–Terpstra storage-time trend test (`src/raman/analysis/storage_qc.py`, guarded by `src/raman/analysis/test_storage_qc.py`, 33 test functions) happens to carry all four evidence types, so one worked example populates the whole ladder without stitching examples together. Without this figure the Statistics section is a list of methods with no account of why any of the numbers should be believed; with it, mutation testing — which almost no scientific-software talk can show — becomes the closing evidence rather than a claim.

**The one takeaway**
*A statistic is trusted because it matches an independently written oracle and an exact enumeration of the permutation null, and because deliberately putting the bug back provably turns the guard red — not because the suite is green.*

**What it must show**

- **Rung 1 — HAND-COMPUTED VALUE.** `A=[1,2] B=[3,4] C=[5,6]` → every cross-group pair increasing → JT hits its maximum `Σᵢ<ⱼ nᵢnⱼ = 4+4+4 = 12`; reversed → `0`; one tie scores exactly `0.5` (`A=[1,2] B=[2,3] → 3.5`). Source: `src/raman/analysis/test_storage_qc.py:84–91`, `test_jonckheere_terpstra_matches_a_hand_value_on_a_tiny_ordered_example`. VERIFIED.
- **Rung 2 — INDEPENDENT ORACLE.** `_jt_bruteforce` counts every (earlier, later) pair directly; the docstring in the repo states it is "deliberately O(N²) and written from the DEFINITION (ties score 0.5), so it shares no code with the vectorised rank-identity implementation under test. A bug in the fast path cannot hide here." Matched on heavy-tie integer fixtures, group sizes `n = 4, 5, 3`, seed 7, 5 draws. Source: `test_storage_qc.py:70–81` (oracle), `:94–99` (the tie fixture). VERIFIED.
- **Rung 3 — EXACT ENUMERATED NULL (a proof, not a sample).** Every distinct label assignment is enumerated to get the true permutation-null mean and variance, and the analytic moments are checked against them on three fixtures: `[1,2,3,4,5,6]` split `[2,2,2]` (no ties), `[1,1,2,3,3,4]` split `[2,2,2]` (ties), `[5,5,5,1,2,9]` split `[3,3]` (heavy ties). A separate test proves the tie-corrected variance collapses exactly to the textbook no-tie formula `[N²(2N+3) − Σnₖ²(2nₖ+3)] / 72`. Source: `test_storage_qc.py:112–137` and `:140–148`. VERIFIED.
- **Rung 4 — MUTATION-PROVEN GUARD**, with a measured consequence: replacing the single joint reshuffle with an independent per-wavenumber shuffle inflates the max-statistic FWER threshold from **1.979** to **2.395** (|z|, unitless) on 6 perfectly correlated wavenumbers — over-conservative — and `test_jt_trend_test_permutation_is_JOINT_across_wavenumbers_not_independent_per_wavenumber` (`test_storage_qc.py:256–271`) goes red. Numbers from `RESEARCH_NOTEBOOK.md:3214`. VERIFIED.
- **Second mutation**: replacing the standardised `z` with the raw uncentred JT turns `test_jt_trend_test_detects_a_decreasing_trend_too` (`test_storage_qc.py:193–200`) red — empirically confirming that `abs()` would have been a no-op and the "two-tailed" test would have silently degraded into an increasing-trend-only test. Source: `RESEARCH_NOTEBOOK.md:3211–3213`. VERIFIED.
- **Third mutation**: removing the finite-row NaN filter turns `test_a_nan_cell_is_dropped_not_turned_into_a_false_positive_band` (`src/raman/analysis/test_group_stats.py:37–52`) red — the NaN wavenumber's `p_raw` drops below 0.05, a fabricated significant band. Source: `RESEARCH_NOTEBOOK.md:4972–4973`. VERIFIED.
- **Scale line (small, de-emphasised, and deliberately the *floor* not the argument):** `src/raman/analysis/` holds **37 test files / 8,293 lines**; `test_storage_qc.py` **33** test functions, `test_group_stats.py` **34**, `test_correlation.py` **8**; most recent full fast-suite result recorded in the notebook: **2,092 passed** (`RESEARCH_NOTEBOOK.md:264`). VERIFIED by direct count / grep. (NOTE: the research packet's "1,761 passed / 42 skipped" and "36 test files / 8,022 lines" are stale — corrected here.)
- **Locator-inset stage number** — the S1–S18 mapping for the statistics stage is not fixed in the repo: draw as `[PLACEHOLDER — presenter to supply] · MODEL`.

**Layout**

Canvas 13.333 × 7.5 in. Title band y 0.45–1.20: title one line, TITLE 28 pt, left margin x = 0.55; `STATISTICS` right-aligned ANNOTATION caps `INK-2` on the same baseline; `F54` in ANNOTATION mono `INK-2` above it. Body 1.30–5.90. Two panels, 7 + 5 split: **Panel A** x 0.55→7.61, **Panel B** x 7.91→12.78, both y 1.45–5.90, `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Panel letters `A` / `B` at HEAD 600 outside each box, top-left, offset 0.10 in left and 0.02 in up.

*Panel A — the ladder (≈55 % of body area).* Heading at y 1.62–1.92, HEAD 20 pt: "Four rungs of proof, one worked test". A vertical rail at x = 1.05 in runs from y 5.72 up to y 2.05, 2 px `INK`, arrowhead at the top; rotated 90° beside it, reading upward, `STRENGTH OF PROOF` in LABEL caps, +40/1000 letterspacing. Four rung blocks sit to the right of the rail (x 1.25→7.43), each 0.80 in tall with 0.14 in gaps, numbered from the bottom: **R1 y 4.92–5.72 · R2 y 3.98–4.78 · R3 y 3.04–3.84 · R4 y 2.10–2.90**. Reading order is bottom → top, then across to Panel B. Each rung block: `PANEL` fill, 1 px `RULE` border, a 4 px left accent bar, and three text lines — rung number `1`–`4` at HEAD 600 flush left inside; the level name in LABEL 500 caps; the artifact (test/function name) in JetBrains Mono ANNOTATION; the evidence value in LABEL 500. No icons.

*Panel B — rung 4 opened up (≈40 % of body area).* Heading y 1.62–1.92, HEAD: "Rung 4: put the bug back, watch the guard go red". Top third is a **two-bar horizontal comparison**, x-axis `Max-stat FWER threshold (|z|, unitless)`, range 0 → 2.6, three ticks at 0, 1.0, 2.0, no gridlines, no top/right spines. Bar 1 (y ≈ 2.35, height 0.30 in), value **1.979**, label riding right of the bar: `shipped — one joint reshuffle`. Bar 2 (y ≈ 2.85), value **2.395**, label `mutant — independent per-wavenumber shuffle`. Both values printed at the bar end in LABEL 500. Beneath, two compact mutation rows at y 3.65 and y 4.35, each 0.55 in tall: a 0.26 in problem badge, then two mono lines (the mutation, then the test that reddens) and a one-clause consequence in ANNOTATION. Bottom of Panel B, y ≈ 5.25: one fix badge chip. Full-width ANNOTATION provenance line at y 6.05–6.30 from the left margin, stopping before x = 10.08.

*Locator inset*: 2.60 × 0.52 in, right edge on the right margin (x 10.18→12.78), bottom edge at y 6.55; 18 segments, six phase groups `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`, inactive `NEUTRAL-1`, active run filled `SOFTWARE` with a 1 px `INK` outline, caption beneath.

*Takeaway strip*: full width from y 6.65, height 0.45; 3 px left rule in `FIX` `#0F766E`; sentence in HEAD 600, `INK`.

**Color & style application**

- Rung accent bars encode escalating strength with the **non-semantic NEUTRAL ladder by value, not hue**: R1 `NEUTRAL-2` `#BFC6CF`, R2 `NEUTRAL-3` `#98A1AC`, R3 `NEUTRAL-4` `#6B7480`. R4 alone takes `FIX` `#0F766E`, because a mutation-proven guard *is* the FIX register's meaning ("the guard, the choke-point that closes the failure").
- Panel B: the shipped/correct threshold bar is `MEASURED` `INK` `#1F2937` (solid fill, the deck's ground-truth encoding); the mutant threshold bar is `PROBLEM` `#C0392B`. Lightness separation is 26 L*, satisfying the same-shape rule, and each bar additionally carries its own direct text label — colour never alone.
- Motifs reused, unmodified: the **problem badge** (0.26 in filled `PROBLEM` rounded square, white `!`, 0.03 in corner radius) on each mutation row; the **fix badge** (same geometry, `FIX` fill, white `✓`, word `GUARD` in ANNOTATION caps) once at the bottom of Panel B. These are the only glyphs in the figure. They never appear as unlabelled area fills, so `FIX` teal and `PROBLEM` crimson are never asked to carry a distinction on hue alone.
- Type: Inter throughout; every test name, function name, module basename and formula token in **JetBrains Mono** at the same pt size as its surrounding step. Body text `INK`, all annotation/provenance `INK-2`.
- No `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS` or `SIG` appears anywhere in this figure — nothing here is a spectrum, a cell, or a significance verdict.
- Flat only: 1 px `RULE` hairlines, no shadow, no gradient, no rounded card elevation. Dark variant swaps base and semantic tokens to their dark-column values (`PAPER` `#12161B`, `PANEL` `#1B2129`, `RULE` `#39414B`, `INK` `#EDEFF2`, `INK-2` `#A6AEB8`, `NEUTRAL-2/3/4` → `#454E59` / `#6E7883` / `#98A1AC`, `FIX` → `#31A79D`, `PROBLEM` → `#E8695B`); layout, dashes and glyphs identical.

**Annotations & callouts**

- Title: `The validation ladder: from hand-checked value to mutation proof`
- Panel A heading: `Four rungs of proof, one worked test`
- Sub-line under Panel A heading (ANNOTATION, `INK-2`): `Worked on the Jonckheere–Terpstra storage-time trend test · storage_qc.py`
- Rail label: `STRENGTH OF PROOF`
- R1: `1` · `HAND-COMPUTED VALUE` · `test_jonckheere_terpstra_matches_a_hand_value…` · `A=[1,2] B=[3,4] C=[5,6] → JT = 12 = Σ nᵢnⱼ (max) · reversed → 0 · one tie → 3.5`
- R2: `2` · `INDEPENDENT ORACLE` · `_jt_bruteforce — O(N²), written from the definition` · `Shares no code with the vectorised rank-identity path; matched including heavy-tie fixtures (n = 4, 5, 3)`
- R3: `3` · `EXACT ENUMERATED NULL — a proof, not a sample` · `test_jt_null_moments_match_the_exact_permutation_null_by_enumeration` · `Every distinct label assignment enumerated; analytic E and Var match exactly (untied · tied · heavy-tie). Tie-corrected Var collapses to [N²(2N+3) − Σnₖ²(2nₖ+3)] / 72`
- R4: `4` · `MUTATION-PROVEN GUARD` · `test_jt_trend_test_permutation_is_JOINT_across_wavenumbers…` · `Put the bug back → the guard goes RED →`
- Panel B heading: `Rung 4: put the bug back, watch the guard go red`
- Bar axis title: `Max-stat FWER threshold (|z|, unitless)`
- Bar 1 label: `1.979 — shipped: one joint reshuffle`
- Bar 2 label: `2.395 — mutant: independent per-wavenumber shuffle`
- Under the bars (ANNOTATION, `PROBLEM`): `Inflated threshold → over-conservative; 6 perfectly correlated wavenumbers`
- Mutation row 2: badge `!` · `standardised z → raw uncentred JT` · `test_jt_trend_test_detects_a_decreasing_trend_too → RED` · `a "two-tailed" test silently becomes increasing-only`
- Mutation row 3: badge `!` · `remove the finite-row NaN filter` · `test_a_nan_cell_is_dropped_not_turned_into_a_false_positive_band → RED` · `p_raw at the NaN wavenumber falls below 0.05 — a fabricated band`
- Fix chip: `✓ GUARD` · `all three revert clean and pass with the fix restored`
- Provenance line (ANNOTATION, `INK-2`): `src/raman/analysis/ · 37 test files, 8,293 lines · test_storage_qc.py 33 tests · test_group_stats.py 34 · fast suite 2,092 passed — the floor, not the argument`
- Locator caption: `[PLACEHOLDER — presenter to supply] · MODEL`
- Takeaway: `A statistic earns trust from an independent oracle, an exact enumerated null, and a guard proven red on the bug — not from a green suite.`

**Deliberately omitted**

- Any code listing beyond the single formula token — the deck caps literal code at 3 lines and the test *names* already carry the meaning.
- A p-value or null histogram — F-figures upstream already teach the permutation loop; repeating it here would split the takeaway.
- The other three evidence types in the research packet (determinism seeding, additive-by-construction effect sizes, the end-to-end panel test) — they are a different claim and belong to their own figure.
- Full repo paths — module basenames only, per the omit list.
- A pass/fail legend — the two badges plus the words `RED` and `GUARD` are direct labels already.

**Data / assets needed**

None external; every number is already verified in the repo and quoted above. If the presenter wants live provenance rather than transcribed values, the sources are `src/raman/analysis/test_storage_qc.py` (lines 70–81, 84–91, 94–99, 112–137, 140–148, 193–200, 256–271), `src/raman/analysis/test_group_stats.py:37–52`, and `RESEARCH_NOTEBOOK.md` lines 264, 3203–3217 and 4969–4973. The only unfilled item is the locator inset's S-stage number, which must be drawn as `[PLACEHOLDER — presenter to supply] · MODEL` until the F19 master workflow assigns it.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, machine strings in JetBrains Mono. Title top-left, 28 pt: "The validation ladder: from hand-checked value to mutation proof"; right-aligned `STATISTICS` and `F54` in 13 pt `#5B6572`. Two panels filled `#F5F7FA` with 1 px `#C7CDD6` borders: left (7/12 width) and right (5/12). Left panel: a 2 px `#1F2937` vertical arrow pointing up labelled `STRENGTH OF PROOF`, with four stacked rectangles beside it, numbered 1 at the bottom to 4 at the top, each with a 4 px left accent bar coloured `#BFC6CF`, `#98A1AC`, `#6B7480`, `#0F766E`. Their headings read `HAND-COMPUTED VALUE`, `INDEPENDENT ORACLE`, `EXACT ENUMERATED NULL — a proof, not a sample`, `MUTATION-PROVEN GUARD`, each with a mono test name and one line of evidence. Right panel: two horizontal bars on an axis titled `Max-stat FWER threshold (|z|, unitless)`, 0–2.6 — bar `1.979` filled `#1F2937` labelled "shipped: one joint reshuffle", bar `2.395` filled `#C0392B` labelled "mutant: independent per-wavenumber shuffle" — then two rows each starting with a 0.26 in `#C0392B` rounded square holding a white `!`, and one `#0F766E` chip with a white `✓`. No icons, shadows, gradients or 3D. Bottom strip, 3 px `#0F766E` left rule, 20 pt: "A statistic earns trust from an independent oracle, an exact enumerated null, and a guard proven red on the bug — not from a green suite."

---

> **REVISION: MERGE→F15** — One dense grid, one accuracy-vs-N knee. F55 is the analysis half of F15's design.

### F55 — How many points per cell? The pre-registered accuracy-vs-N knee

**Section:** Statistics · **Priority:** deep · **Type:** accuracy-vs-N plot: faint per-cell traces, across-cell mean with bootstrap CI band, fitted saturating curve with the 0.95·asymptote line and knee marker, plus a lower strip of the paired greedy−random difference with its CI and peak marked

**Why this figure exists**

Every audience for this platform asks the same operational question — "how much do you actually have to measure per cell?" — and the honest answer is a number with a defined derivation, not a habit. One dense grid acquisition per cell yields the whole curve, because every sparse budget N is simulated by *hiding* already-measured points (`field_reconstruction.py`, module docstring and `_accuracy_curve`); nothing extra is acquired. Without this figure the talk either quotes a budget with no provenance, or shows a rising curve and lets the viewer's eye pick the elbow — which is exactly the researcher-degrees-of-freedom move the pre-registration in `configs/config.yaml:216–236` exists to block. It also pre-empts the two questions a statistician will ask on sight: what is the unit of replication (the cell, not the point, because within-cell points are spatially autocorrelated — `docs/planning/optimal_sensor_placement_raman_plan.md` §8), and does the clever placement actually beat scattering points at random.

**The one takeaway**

*The knee is the sampling budget — and it only means anything read together with the plateau level and against a paired random-placement baseline on the same cells.*

**What it must show**

All values below are verified against the repo unless flagged.

- **The saturating model.** `R²(N) = A · (1 − exp(−N/τ))`, fit per cell by `scipy.optimize.curve_fit`, with `A` bounded to `[0, 1]` and `τ` to `[1e-2, 1e4]` — `src/raman/analysis/field_reconstruction.py:550–592`, bounds at `:578–579`. An unbounded `A` can run to a value the observed curve never reaches, leaving the knee undefined (comment at `:573–576`).
- **The pre-registered knee.** Smallest N whose **observed** R²(N) ≥ `plateau_frac` · A, with `plateau_frac = 0.95` — `field_reconstruction.py:584–590`; `configs/config.yaml:228–229`.
- **N sweep.** `n_min = 1` to `n_max = 15`, deliverable rows `table_rows: [1, 3, 5, 8, 10, 15]` — `configs/config.yaml:223–225`. These six N are the x ticks.
- **Drawn panel-A geometry = the verification curve.** Planted `A = 0.90`, `τ = 3.0`; the fit recovers A within 0.03 and returns **knee = 9** — `src/raman/analysis/test_field_reconstruction.py:314–325`. So `0.95 · A = 0.855`, and the curve passes through R² = 0.255 / 0.437 / 0.569 / 0.730 / 0.838 / 0.894 at N = 1 / 2 / 3 / 5 / 8 / 15. Every drawn coordinate is arithmetic on those two cited constants — no number is invented.
- **The low-N dip is correct, not a fault.** R² near zero or negative at N = 1–2 (a one-point reconstruction is worse than predicting the cell mean) — `docs/planning/optimal_sensor_placement_raman_plan.md` §6 item 4; `src/raman/analysis/field_reconstruction_panel.py:47–48`.
- **The CI is across cells.** 2000-resample **percentile** bootstrap of the mean, resampling **cells**, seed 42 — `field_reconstruction.py:518–536`; `configs/config.yaml:235–236`. Percentile (not ±SD) because R² is skewed and capped at 1.0.
- **The skip rule.** A cell is skipped *and counted* unless it has ≥ `n_max + min_heldout` = 15 + 15 = **30** located points — `field_reconstruction.py:628–657`; `configs/config.yaml:224, 226`.
- **The paired placement strip.** Greedy mutual-information ordering (Krause–Singh–Guestrin) vs seeded random (`config.seed + cell_id`, so the null is reproducible) run on the **same** cells — `field_reconstruction.py:365–397, 423–427, 660–667`. Gain is paired per cell, bootstrap CI across cells, verdict = CI excludes 0 — `src/raman/analysis/sensor_power.py:176–190`.
- **Peak, not knee.** `peak_gain_N` reports the advantage at the N of **largest** mean paired gain, because at the plateau both strategies have saturated — `field_reconstruction.py:857–878`. Fixture values: **+0.19 at N = 8** vs **≈ +0.005 at N ≈ knee** — `RESEARCH_NOTEBOOK.md` 2026-07-19 precision/power entry, lines 1555–1558.
- **Pairing is why this is quotable.** Pairing on the same cells "resolves differences roughly four times smaller than an unpaired comparison of two means" — `optimal_sensor_placement_raman_plan.md` §8.
- **Status, mandatory.** All curves available today come from a **synthetic fixture** — 40 cells × 48 points × 668 wavenumbers, ~76 s, recovering the planted field at mean R² ≈ 0.97 by N = 15 (`RESEARCH_NOTEBOOK.md`:1674–1676). **No real dense-grid acquisition is recorded anywhere in the repo.**
- **Flagged unverified — must be drawn as placeholders:** the real knee, the real plateau level A, the real 95% CI on the knee, the real Δ and its CI, the real n cells, and the significance verdict on the placement advantage. The panel's own sentence template is `plateau_sentence()` at `field_reconstruction.py:815–833`; the "N=8 / R²≈0.90 / CI 7–10" inside that docstring is an **example format string, not a measured result** — do not draw it as data.

**Layout**

Standard 13.333 × 7.5 in canvas. Title band, then a single full-width column (12.23 in) holding **two x-linked panels stacked vertically**, sharing one x axis. Reading order is strictly top → bottom.

- **Panel A — accuracy vs N** (top; y = 1.30 → 4.55 in; ≈ 62 % of body height; full live width).
  - x: `Points per cell, N (n points)` — linear, 0.5 to 15.5, **ticks only at 1, 3, 5, 8, 10, 15** (the deliverable rows). Tick labels appear on Panel B only; Panel A's plot area is aligned to the identical x range.
  - y: `Reconstruction R² (fraction of spatial variance, unitless)` — range **−0.40 to 1.00**, ticks at **−0.4, 0, 0.5, 1.0** (four only). A 1 px `RULE` zero line runs across at R² = 0.
  - Contents, back to front: (1) ~40 faint per-cell traces; (2) the bootstrap CI band around the mean; (3) the across-cell mean as six filled circles at N = 1, 3, 5, 8, 10, 15 joined by a line; (4) the fitted saturating curve as a smooth dashed continuum through them; (5) a horizontal line at **R² = 0.855** spanning the plot width; (6) the knee: a short vertical drop line at **N = 9** from the curve to the x axis, terminating in a filled **square** marker on the axis.
  - Top-right inside Panel A, ~2.9 in wide: the PRE-REGISTERED chip block (caps chip + three mono lines). No box fill, just the chip and the lines.
  - Bottom-left inside Panel A, one ANNOTATION line: the skip rule.
- **Panel B — paired placement advantage** (y = 4.81 → 5.95 in; ≈ 22 % of body height; same width and same x mapping as Panel A, plot areas left-and-right aligned to the pixel).
  - y: `Paired ΔR², greedy − random (unitless)` — range **−0.05 to +0.25**, ticks at **−0.05, 0, +0.10, +0.20**. A 1 px `RULE` zero line at Δ = 0.
  - Contents: (7) a CI band around a single smooth Δ line that rises from near 0 at N = 1, peaks at **N = 8, Δ = +0.19**, and decays to **≈ +0.005** by N = 15; (8) one marker at the peak with its callout, one small open marker at the right-hand decay point.
  - x-axis title sits under Panel B, prefixed by a single 6 px filled laser-spot glyph (motif 3) so "N" reads unmistakably as a count of laser points.
- **Bottom strip** (y = 6.05 → 6.50 in): the provenance/status line, left-aligned, wrapping to at most two ANNOTATION lines, ending at x = 9.4 in so it clears the locator.
- **LOCATOR INSET:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. Standard 18-segment rail in six phase groups, active run filled `SOFTWARE` with a 1 px `INK` outline. Caption `S## · PLAN`, where `S##` is **[PLACEHOLDER — presenter to supply]** until F19's canonical S1–S18 numbering is frozen. Note for the presenter: the computation itself runs post-acquisition, but its deliverable is the sampling budget that feeds PLAN — if F19 numbers this as an analysis stage, F19 wins.
- **TAKEAWAY strip:** full width from y = 6.65 in, 3 px left rule, one sentence.

**Color & style application**

- `PAPER` `#FFFFFF` canvas, `PANEL` `#F5F7FA` fill for both panel rectangles with a 1 px `RULE` `#C7CDD6` border. No shadow, no rounding.
- **Per-cell traces:** `NEUTRAL-2` `#BFC6CF`, 0.8 px solid, no markers. Non-semantic ladder — they are replicates, not a category.
- **Bootstrap CI band:** `NEUTRAL-1` `#DDE1E7` flat fill, no stroke, no gradient.
- **Across-cell mean:** `MEASURED` = `INK` `#1F2937`, 2 px line with **filled circles** at the six deliverable N. This is the observed quantity.
- **Fitted saturating curve:** `INK-2` `#5B6572`, 1.5 px **dashed `4,3`**. Dashed = the model overlay, distinct from the measured mean by line style as well as value. It is deliberately *not* `PREDICTED` green — this is a statistical fit to accuracy, not a Raman-derived prediction, and `RAMAN-532` stays reserved.
- **0.95 · A line:** `INK-2` `#5B6572`, 1 px **dotted `1,3`**, full plot width.
- **Knee marker + drop line:** `INK` `#1F2937`, 1.5 px solid drop line, terminating in a **filled square** on the x axis — square, not circle, so it never reads as another data point. Label at LABEL weight 500; this is the one number the figure is about.
- **Panel B Δ line:** `INK` `#1F2937` 2 px; its CI band `NEUTRAL-1` `#DDE1E7`.
- **Panel B peak marker:** `INCONCL` — `PANEL` `#F5F7FA` fill with a `NEUTRAL-3` `#98A1AC` **dotted** outline — because the significance verdict is not yet established on real data. On a real run this marker becomes `SIG` `#6A3D9A` **filled disk** if `empirical_paired_gain(...)["significant"]` is True, or `NS` `#BFC6CF` **open ring** if False (`sensor_power.py:189`). State that swap in the speaker notes.
- **Panel B decay marker:** small `NS` `#BFC6CF` open ring.
- **Laser-spot glyph** on the x-axis title: `RAMAN-532` `#17A81A` filled 6 px disk with a 1 px `PAPER` halo (motif 3), used once, denoting the object being counted.
- **Takeaway strip left rule:** `RAMAN-532` `#17A81A` — N is a count of laser points, the figure's dominant semantic object.
- **Type:** Inter throughout; config keys, module basenames and the model expression in JetBrains Mono at the same step as their neighbours. Status chip in LABEL caps with +40/1000 letterspacing. Nothing below 13 pt.
- **Dark variant:** swap base tokens per §2.1 (`PAPER` `#12161B`, `PANEL` `#1B2129`, `RULE` `#39414B`, `INK` `#EDEFF2`, `INK-2` `#A6AEB8`, `NEUTRAL-1` `#2A313A`, `NEUTRAL-2` `#454E59`, `NEUTRAL-3` `#6E7883`), `RAMAN-532` → `#3FD13F`. Dash patterns, marker shapes and layout identical.

**Annotations & callouts**

- Title: `How many points per cell? The pre-registered accuracy-vs-N knee`
- Section tag (right, ANNOTATION caps): `STATISTICS` · Figure ID above it: `F55`
- Panel A y-axis: `Reconstruction R² (fraction of spatial variance, unitless)`
- Panel B y-axis: `Paired ΔR², greedy − random (unitless)`
- Shared x-axis: `● Points per cell, N (n points)`
- Trace label (in place, left of the bundle): `40 cells, one trace each`
- Band label: `95% CI — 2000-resample percentile bootstrap ACROSS CELLS`
- Mean label: `Across-cell mean R²`
- Fit label: `Fit  R²(N) = A(1 − e^(−N/τ)),  A bounded to [0, 1]`
- Line label, right end: `0.95 · A = 0.855`
- Knee callout: `Knee = 9` / second line, ANNOTATION: `smallest N with observed R² ≥ 0.95 · A`
- Low-N callout near N = 1–2: `R² ≤ 0 here is correct — one point is worse than the cell mean`
- Status chip, Panel A top-right: `PRE-REGISTERED · FIXED BEFORE DATA` then three mono lines: `plateau_frac = 0.95` / `n_min…n_max = 1…15` / `bootstrap = 2000 cells, seed 42`
- Skip rule, Panel A bottom-left: `Cells with < 30 located points (n_max 15 + min_heldout 15) are skipped and counted, never scored.`
- Headline placeholder, under the knee callout: `Real-data headline: plateaus at N = [PLACEHOLDER — presenter to supply], plateau R² ≈ [PLACEHOLDER — presenter to supply], 95% CI [PLACEHOLDER — presenter to supply]`
- Panel B peak callout: `Peak advantage: Δ = +0.19 at N = 8`
- Panel B decay callout: `≈ +0.005 at N ≈ knee — both strategies have saturated`
- Panel B band label: `95% CI [PLACEHOLDER — presenter to supply]`
- Panel B one-liner, bottom-left: `Paired on the SAME cells — resolves differences ~4× smaller than an unpaired comparison of two means.`
- Provenance strip: `SYNTHETIC FIXTURE — NOT A REAL ACQUISITION. Panel A geometry: planted verification curve (A = 0.90, τ = 3.0; fit recovers A within 0.03, knee = 9). Panel B anchors: 40-cell × 48-point fixture run. One real dense-grid acquisition replaces both.` second line, mono: `field_reconstruction.py · sensor_power.py · configs/config.yaml:216–236`
- Locator caption: `S## · PLAN` with `S##` = `[PLACEHOLDER — presenter to supply]`
- Takeaway: `The knee is the sampling budget — and it only means anything read together with the plateau level and against a paired random baseline on the same cells.`

**Deliberately omitted**

- The **maximin** third ordering — a third line would triple the ink for a control the takeaway does not turn on; name it in speaker notes only.
- The **companion marginal-gain knee** (`R²(N+1) − R²(N) < 0.01`, `configs/config.yaml:230`) — computed but deliberately not the headline, so drawing it would invite the wrong number to be quoted.
- **Nuclear / cytoplasmic region breakdowns** — a second axis of variation that belongs in its own figure.
- **NRMSE and mean kriging SD** columns — present in the deliverable table, but the takeaway is a budget, not an error-magnitude comparison.
- The **a-priori noncentral-t power readout** (α 0.05, assumed gain 0.05, paired SD 0.08, power 0.80 — `configs/config.yaml:255–258`) — planning-time, not result-time.

**Data / assets needed**

Fully drawable today from the constants cited above — no screenshot, micrograph or export required. To upgrade it from synthetic to real, the presenter must supply **one real dense-grid acquisition** and then, from **Results ▸ Field Reconstruction ▸ Compute**: (1) the deliverable CSV (`deliverable_csv`, `field_reconstruction.py`) for the mean/SD/CI-per-N table; (2) the panel's literal headline string from `plateau_sentence()` (`field_reconstruction.py:815–833`) to replace the three Panel-A placeholders; (3) the panel's literal placement line from `field_reconstruction_panel.py:246–250` to replace the Panel-B Δ, CI and verdict; (4) the cell count `n` and the number skipped. Also required: the locator inset's S-stage index, once F19's S1–S18 numbering is frozen. Until (1)–(4) exist, the `SYNTHETIC FIXTURE — NOT A REAL ACQUISITION` provenance strip must stay on the slide.

**Prompt for a graphics AI**

Draw a flat, 2D scientific slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, no shadows or gradients. Title top-left: "How many points per cell? The pre-registered accuracy-vs-N knee"; right of it "STATISTICS" and "F55" in grey `#5B6572`. Body: two stacked, left-aligned, x-linked panels filled `#F5F7FA` with 1 px `#C7CDD6` borders. Upper panel (taller), y "Reconstruction R² (fraction of spatial variance, unitless)" from −0.40 to 1.00, ticks −0.4/0/0.5/1.0, x ticks 1, 3, 5, 8, 10, 15: about forty faint `#BFC6CF` 0.8 px traces; a flat `#DDE1E7` confidence band; a 2 px `#1F2937` mean line with filled circles at 0.255, 0.569, 0.730, 0.838, 0.868, 0.894; a dashed `#5B6572` smooth fit; a dotted `#5B6572` horizontal line at 0.855 labelled "0.95 · A = 0.855"; a vertical drop at N = 9 ending in a filled `#1F2937` square labelled "Knee = 9". Lower panel, y "Paired ΔR², greedy − random (unitless)", −0.05 to +0.25: a `#1F2937` curve peaking at N = 8, Δ = +0.19, decaying to +0.005, with a `#DDE1E7` band and a dotted-outline open marker at the peak. Shared x title: "Points per cell, N (n points)" preceded by one small green `#17A81A` dot. Bottom-left grey caption: "SYNTHETIC FIXTURE — NOT A REAL ACQUISITION". Bottom strip: a 3 px `#17A81A` left rule and the sentence "The knee is the sampling budget — and it only means anything read together with the plateau level and against a paired random baseline on the same cells."

---

### G06 — Is it chemistry, or is it the focus, the clock, the stage?

**Section:** ML/Statistics (adjacent to F52/F62/F66) · **Priority:** core · **Type:** three-panel: a nuisance-collinearity block map of the real session, a split ladder (the reported random split beside three nuisance-blocked re-runs), and the cited assignment map that spectral attribution must be read against

**Why this figure exists**

F52 asks one version of the hostile question — *is it just cell size?* — and answers it three ways. This figure asks the other three, and they are sharper, because in this project they are not hypothetical: they are recorded in the session's own provenance. The headline ρ ≈ 0.42 / AUC ≈ 0.69 (`experiments/README.md:57–58`) was measured with `StratifiedKFold(n_splits=5, shuffle=True, random_state=seed+rep)` over FL quantile bins (`experiments/livedead_ml_experiment.py:122–138`) — cells shuffled at random, grouped by nothing. But the cells were not acquired at random. They were acquired in **six focal bands**, and each band is simultaneously a depth, a clock window, a points-per-cell setting, and a stripe of stage positions. A random cell split puts cells from the same block on both sides of every fold, so any signal shared inside a block is scored as if it generalised.

The deck already supplies the mechanism and then never closes it. F92 shows the focus model can be wrong by up to 3.7 µm — 0.9 of a 4 µm band — at the field edges (`RESEARCH_NOTEBOOK.md:1785–1787`). F99 shows the fluorescence *label itself* tracks measured focal height at Pearson 0.92 on this session's 40 landmarks, over a field that spans 0–80 µm at 6.67 µm per 1000 px, R² = 1.00 for the tilt plane (`RESEARCH_NOTEBOOK.md:4144–4147`). F35 shows the bands are 4 µm wide with a ±2 µm guarantee (`src/raman/imaging/focal_bands.py:5–6, 91`). Put together: there is a depth gradient in the input, a depth gradient in the target, and a block structure that a random split cannot see. Nobody in the room has to invent this attack; the presenter has already shown them the parts.

Attribution is the other half. Without a map of which wavenumbers carry the prediction, "Raman predicts viability" is not distinguishable from "Raman amplitude tracks how much cell is in the beam". The project has a real partial answer — spectra are L2-normalised, so the model predicts from *shape*, not counts (`RESEARCH_NOTEBOOK.md:4187–4189`) — and a real caveat that must ride with it: L2 imposes compositional closure, so a rise in one region mechanically depresses another (`RESEARCH_NOTEBOOK.md:1299–1305`). Neither is on a slide today. And no importance has ever been computed: `permutation_importance` appears nowhere in `src/` or `experiments/` (it exists only inside `.venv`), while the ML spec names "a spectral importance map" as its flagship explainability output and warns explicitly that **importance ≠ univariate significance** (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:146–147`).

The figure exists so the presenter can say, in one slide: *here is exactly what is confounded with what, here is the re-run that would settle it, and here is the map the answer has to land on.*

**The one takeaway**

*Focus depth, clock time, points-per-cell and stage region all change together at the same six block boundaries — so ρ = 0.42 counts as chemistry only if it survives leave-one-block-out and its importance lands on bands we can name.*

**What it must show**

Panel A — the block structure of the real session (all values below are recorded, not modelled)

- The session is the headline one: **2051 measured cells in six focal bands**, well HDF7_2D_26 (`RESEARCH_NOTEBOOK.md:1843`; corroborated by the GUI golden's `measured_ids.n = 2051` in `src/gui_golden/save_session_fingerprint.json`). The ML dataset built from it is **≈ 2045 cells** (`experiments/livedead_ml_quality_experiment.py:6`), **5239 measured points, 2.56 points/cell** (`RESEARCH_NOTEBOOK.md:4176–4177, 4227`). Verified.
- **Band indices collected: 4, 9, 11, 12, 13, 15** (`save_session_fingerprint.json:546–556`). Bands 5–8, 10 and 14 were never collected. Verified.
- **Reconstructed per-band cell counts: 323 / 283 / 361 / 345 / 385 / 354** (`RESEARCH_NOTEBOOK.md:1864`). Verified. *The notebook does not state which count belongs to which band index* → if the figure needs the mapping it is `[PLACEHOLDER — presenter to supply]`; otherwise print the six counts as a set.
- **Band geometry:** width = 2 × tolerance = **4 µm**, set-Z = the bin centre, so every in-band cell is within **±2 µm** of its acquisition focus (`focal_bands.py:5–6, 91`; band index = `floor((predicted_Z − z0)/4 µm)`, `RESEARCH_NOTEBOOK.md:1848`). Collection-time **z0 = 0.5 µm** (`RESEARCH_NOTEBOOK.md:1851`). Verified.
- **Derived depth track** (state the derivation on the panel, do not present as measured): `set_z = 0.5 + (index + 0.5) × 4 µm` gives **18.5 / 38.5 / 46.5 / 50.5 / 54.5 / 62.5 µm** for bands 4 / 9 / 11 / 12 / 13 / 15 — a **44 µm** spread of acquisition focus across the six blocks. Arithmetic from two verified constants; the notebook independently calls these set-Zs "the nominal band centre under the collection-time z0 = 0.5 grid" and confirms they match the 7/5 screenshot (`RESEARCH_NOTEBOOK.md:1880–1881`).
- **Clock track, verified verbatim** from `save_session_fingerprint.json:538–545`, all on **2026-07-05**: band 4 @ **08:00:09**, band 15 @ **10:01:56**, band 13 @ **11:03:22**, band 11 @ **14:03:01**, band 9 @ **16:55:47**, band 12 @ **19:19:40**. Span **11 h 19 min 31 s in one day**. The app already computes and logs this span itself (`src/raman/targeting/targeting_acquisition.py:2116–2124`).
- **The one piece of luck, and it must be shown:** the collection order is **4 → 15 → 13 → 11 → 9 → 12**, which is *not* monotonic in depth. Spearman ρ between depth rank and time rank across the six blocks = **+0.03** (Σd² = 34, n = 6; computed from the six timestamps and indices above — no p-value is claimed at n = 6). So depth-blocking and time-blocking are genuinely *different* splits and can be separated. Without this the audit would be undecidable; with it, it is merely unrun.
- **Points-per-cell track, verified** from `save_session_fingerprint.json:530–537` (`band_npts`): band 9 → **4**, bands 11 and 15 → **3**, bands 12 and 13 → **1**; **band 4 has no recorded entry** → `[PLACEHOLDER — presenter to supply]`. The operator sets this live, per band (`targeting_acquisition.py:1614–1619`). Because the model's feature is the **cell-mean** spectrum, feature SNR is therefore a function of focal band — which the repo already names as a hazard in its own words: "#points is set by the focal-Z banding, not at random, so the high-point subset may be a *different* population, not merely a cleaner one" (`experiments/livedead_ml_quality_experiment.py:5–8`). Related verified inventory: **737 of 2051 cells (36 %) have exactly one point** (`RESEARCH_NOTEBOOK.md:4232–4233`).
- **Stage track:** a band is an iso-Z stripe across the field, because membership is a threshold on a fitted focus surface; the app paints them as stripes and repaints them from the snapshot's own z0 (`RESEARCH_NOTEBOOK.md:1868–1871, 1904`). On this session the tilt runs **near-pure +Y**, 6.67 µm per 1000 px, spanning 0–80 µm, tilt-plane R² = 1.00 (`RESEARCH_NOTEBOOK.md:4144–4146`). The stripe *shape* is verified; the exact per-band stripe geometry is not recorded in the repo, so the mini-field carries `SCHEMATIC — NOT MEASURED`.
- **Within-band visit order was not randomised.** `plan_gated_targets(..., order_seed=None)` is the default and keeps segmentation-label order, which the module says "correlates with size and position" (`src/raman/targeting/targeting_export.py:141–146`). The seeded shuffle (spec stat-6) is applied only when a draft round exists; a legacy / single-visit well passes `order_seed=None` — asserted by name in `src/raman/targeting/test_targeting_window.py:3100–3110`. This session is that legacy well. Verified.
- **Collinearity readout:** focal band × collection event is a **bijection — one band, one acquisition event** — so their association is 1 by construction, against the app's own flag level `CRAMERS_V_FLAG = 0.3` (`src/raman/analysis/shape_confounds.py:219`). State it as "1 by construction", never dress it as a measured statistic.

Panel B — the same number, re-run with the block held out

- **Row 1, the reported split (the only real value on the panel):** `StratifiedKFold(n_splits=5, shuffle=True)` on 10 FL quantile bins, `N_SPLITS = 5`, `N_REPEATS = 3`, `SEED = 1234`, pooled OOF, bootstrap CI `n_boot = 2000` (`experiments/livedead_ml_experiment.py:58–60, 122–142`). Value **ρ = 0.42** (`experiments/README.md:57–58`). Its 95 % CI is not recorded in the repo → `[PLACEHOLDER — presenter to supply]`, and **no whisker may be drawn**.
- **Rows 2–4, the blocked re-runs, none of which has ever been computed:** leave-one-focal-band-out (6 blocks), leave-one-acquisition-block-out (6 blocks, 08:00 → 19:20), leave-one-stage-region-out (spatial blocks across +Y). Each is an **empty lane** carrying `[PLACEHOLDER — presenter to supply]` — no marker, no stub, nothing that implies a position on the axis.
- **Row 5, the control:** labels shuffled **within block**, which must collapse to ≈ 0. This is the repo's own primary null discipline, stated in its own words: an unrestricted shuffle tests "are labels exchangeable at all", which they are not; the within-stratum shuffle tests "given cells of the same size and focus, do the classes still differ?" (`src/raman/analysis/shape_confounds.py:21–25`). Also empty-lane + placeholder.
- **The machinery for rows 2–5 already exists and is tested but is not wired to anything.** `shape_confounds.make_strata(*arrays, n_quantiles=4)` combines continuous and categorical nuisance variables into stratum ids (lines 125–147); `_shuffle` permutes within strata (lines 112–122); `n_strata` must always be reported because "a stratification that leaves most cells alone is not doing any work" (lines 128–131). Its covariate list is already the right one: `COVARIATE_NAMES = ("segmentation_source", "focal_band", "acquisition_round")` (line 274), and `cell_covariates` deliberately buckets the **collection Z value, not the band index**, because "a z0 shift renumbers every band" (lines 308–311) — the exact failure F92 and the legacy-well repair document. `covariate_coverage` exists because "a Cramér's V of 0.02 against a covariate that is 95 % unknown … is evidence of no data" (lines 319–327). Status: `PARTLY BUILT` — maths tested, no caller.
- **The honesty chip that must sit on this panel:** all six bands were collected on **one date**, so `batch_grouping.derive_batch_id` yields **one** batch label and `n_batches = 1` (`src/raman/analysis/batch_grouping.py:22–54`). The module's own caveat is blunt: batch_id is "a per-acq_date PLACEHOLDER, not yet a biological batch … NOT yet the honest leave-one-batch-out unit" (lines 3–13). Therefore **every row on this ladder, blocked or not, is a within-batch estimate**; leave-one-batch-out is impossible until a second prep exists. The ML spec's split choke-point is specified to *refuse* to emit a generalization metric at `n_batches == 1` and to fall back to exactly this — "the tab runs spatial-block/grouped CV and shows a *within-batch inference; generalization not established* banner" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:108–113`, §13 at line 252). So the blocked splits drawn here are the project's own written prescription, not an invention of this slide. The choke-point itself is `SPECIFIED, NOT BUILT` → draw the `OPEN` badge (§6.9), not the `FIX` badge.
- One more caveat inherited from F52 and F66, which must appear once: the reported ρ is a **best-of-nine on the same pooled OOF metric with no outer split**, so it is optimistically biased (`docs/planning/REVIEW_FINDINGS.md:174`).

Panel C — the map any attribution has to be read against

- **The assignment asset, verified against the shipped parser** (`raman.analysis.chem_priors.band_assignments.load_band_assignments()`): **41 rows**, **18 `core` / 23 `extended`**, spanning **470–3020 cm⁻¹**, **9 rows belong to more than one biomolecule class**, class-specific counts protein 14 / lipid 9 / nucleic acid 8 / carbohydrate 1. The source registry is **13 cited entries — 3 review compilations, 9 primary measurements, 1 computation — not "four cited reviews"**; De Gelder 2007 is a tier-2 primary measurement, and tier-3 entries never increment `n_sources`. Asset fingerprint `7caa5063…` is stored in the file itself. This is F37's asset, drawn in F37's encoding.
- **The tested axis:** the WITec detector records **1024** native samples; `crop_range = [370.0, 3100.0]` (`configs/config.yaml:59–60`) keeps **668** of them (`RESEARCH_NOTEBOOK.md:2211–2215`). Raw spectra matrix is (2051, 1024) (`RESEARCH_NOTEBOOK.md:7059`).
- **The number that reframes the whole "is it chemically plausible?" question:** merging the 41 rows' `[lo, hi]` intervals and clipping to the tested window gives **32 disjoint intervals covering 572 of 2730 cm⁻¹ — 21.0 %**. **79.0 % of the axis a model can key on carries no cited assignment**, and there are **zero** cited rows anywhere in 1800–2700 cm⁻¹. (Computed from the shipped asset; recipe: load the 41 rows, clip each `[lo_cm1, hi_cm1]` to [370, 3100], merge overlaps, sum lengths, divide by 2730. Reproducible in four lines — print the recipe in the panel footnote so it is checkable, and mark it "computed from the asset", not "measured". The 2026-07-21 curation pass added the 811 cm⁻¹ RNA row, a narrow `[811, 813]` interval that merges with nothing, so both the interval count and the covered span rose by exactly that row: 31→32 intervals, 570→572 cm⁻¹.)
- **Consequence, and it is the panel's real content:** importance landing *outside* an assigned band is the **expected** case, not automatically a red flag — which is precisely why F62's governing constraint exists: "do not restrict the model to known bands, or you can't discover novel markers" (`docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md:131–133`). The verdict this figure licenses is therefore three-valued, not binary.
- **Three worked verdict examples at real, named positions** (these replace any fake importance trace):
  - **1004 cm⁻¹** — protein (phenylalanine), symmetric aromatic ring breathing, `core`, 3 sources → verdict **`ASSIGNED — nameable`**.
  - **1450 cm⁻¹** — the row whose `biomolecule` field reads literally `"protein and lipid"` (CH₂/CH₃ deformation), one of the 9 shared rows → verdict **`ASSIGNED BUT SHARED — cannot be attributed to one class`**. This is F37's finding in one mark: keeping shared rows made protein and lipid projections nearly the same variable (r = +0.9275 on 2044 cells) and dropping them decoupled them (r = −0.2493) (`RESEARCH_NOTEBOOK.md:1251–1257`).
  - **A position inside 1800–2700 cm⁻¹** — zero cited rows → verdict **`UNASSIGNED — 79 % of the axis is here`**.
- **The amplitude defence, stated honestly in two halves.** (a) Preprocessing is despike → crop[370, 3100] → arPLS(1e6) → Savitzky–Golay(9,3) → **L2**, and "L2 means the model predicts from spectral *shape*, not intensity — this is what makes the within-cell result *not* the trivial 'both Raman and FL scale with local thickness' confound" (`RESEARCH_NOTEBOOK.md:4186–4189`). (b) But L2 is a closure constraint: "the spectra are L2-normalised, so the three scores live under a sum-like constraint and a rise in one class mechanically depresses another with no underlying change in it" (`RESEARCH_NOTEBOOK.md:1299–1302`). Both sentences must appear; showing only (a) overclaims and only (b) understates.
- **The attribution itself is unbuilt.** `permutation_importance` occurs nowhere in `src/` or `experiments/`; the spec's flagship is "importance-vs-wavenumber overlaid on the mean spectrum" via "model-agnostic SHAP + permutation importance … plus native attributions", with the standing warning that "a region flat in a two-tailed difference-spectrum can still be jointly informative — only the importance map reveals it" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:146–147`). The right-hand axis is drawn, labelled and **left empty**. Status: `PARTLY BUILT` (map built, importance not).
- Do **not** confuse the existing per-wavenumber permutation test in `src/raman/analysis/group_stats.py` with attribution. It is a two-tailed univariate difference-spectrum test with max-statistic FWER and permutation-FDR under L2 — a different question, and the spec says so.

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: `Is it chemistry, or is it the focus, the clock, the stage?` at TITLE 28/600, left margin 0.55 in; `G06` in ANNOTATION mono top-right (it takes its final F-number when inserted into the deck); `ML` in ANNOTATION caps right-aligned on the title baseline. Body 1.30–5.95 in.

Two rows. **Top row 1.30–3.70 in (2.40 in tall):** Panel A on the left, 5 columns, x 0.55 → 5.60 (5.05 in); Panel B on the right, 7 columns, x 5.90 → 12.78 (6.88 in); horizontal panel gutter 0.30 in. **Bottom row 3.96–5.95 in (1.99 in tall):** Panel C full width, x 0.55 → 12.78; vertical panel gutter 0.26 in. Panel fill `PANEL`, 1 px `RULE` border, inner padding 0.18 in. Labels `A` `B` `C` at HEAD 20/600, outside each panel's top-left, 0.10 in left / 0.02 in up. Reading order strictly A → B → C. A 4 px BUILD-STATUS stripe runs along each panel's bottom edge, status word in ANNOTATION caps at the stripe's right end.

**Panel A — head `Four nuisances, six boundaries, one session`.** A shared horizontal axis at the panel's foot: six equal slots, 0.72 in pitch, labelled beneath in ANNOTATION mono `band 4` `band 15` `band 13` `band 11` `band 9` `band 12`, and above that in ANNOTATION `Collection order (1 → 6)`. Four stacked tracks sit above the axis, each 0.42 in tall with a 0.06 in gap, each with its name at LABEL weight flush left in the panel's inner padding and its unit in the name:

1. `Focal set-Z (µm)` — six filled `NEUTRAL-4` squares, 0.11 in, positioned by value on a small right-hand scale 15–65 µm with only two ticks (`20`, `60`); each square carries its value in ANNOTATION above it (`18.5` `62.5` `54.5` `46.5` `38.5` `50.5`, in collection order). One ANNOTATION line under the track: `set_z = z0 + (index + 0.5) × 4 µm · z0 = 0.5 µm · derived, not measured`.
2. `Clock time (2026-07-05, h:min)` — six filled `NEUTRAL-3` disks, 0.11 in, on a linear time scale 08:00 → 19:30 with ticks at `08:00`, `14:00`, `19:00`; values `08:00` `10:02` `11:03` `14:03` `16:56` `19:20` in ANNOTATION. A 1.5 px `INK-2` dimension line under the track spanning the full width, labelled `11 h 19 min, one day`.
3. `Points per cell (n points)` — six `NEUTRAL-2` bars of height ∝ value, max 4; values printed `[PLACEHOLDER — presenter to supply]` `3` `1` `3` `4` `1` in collection order. The placeholder bar is drawn as an empty 1 px `RULE` outline, not a zero-height bar.
4. `Stage region` — a single 0.42 × 3.6 in orthographic field rectangle (not six), `BF` fill `#E9EBEE`, 1 px `BF` stroke, with six `NEUTRAL-1` iso-Z stripes marching in +Y, each numbered 1–6 in ANNOTATION. `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` inside the rectangle; stripes drawn with a dashed 1.5 px edge per §1.8.

A cross-track vertical rule set: five 1 px `RULE` hairlines drop through all four tracks at the five slot boundaries — the visual assertion that every nuisance changes at the *same* five places. Below the tracks, two ANNOTATION lines: `focal band × collection event = 1 by construction (one band, one event) · app flag level: Cramér's V > 0.3` and `Depth rank vs time rank: Spearman ρ = +0.03 (n = 6 blocks) — depth and clock are separable`.

**Panel B — head `Re-run it with the block held out`.** One shared horizontal axis at the panel's foot: `Spearman ρ, out-of-fold (unitless)`, range −0.10 → 0.60, exactly five ticks `−0.1` `0` `0.2` `0.4` `0.6`, bottom spine only. A 1 px `RULE` dashed vertical at ρ = 0, labelled beneath `chance (ρ = 0)`. Five lanes above it, 0.30 in pitch, each a full-width 1 px `RULE` hairline with its name at LABEL weight above the lane's left end:

- Lane 1 `Reported — cells shuffled at random (5 × 3, seed 1234)` — a filled `RAMAN-532` disk, Ø 0.16 in, at ρ = 0.42; `ρ = 0.42` in LABEL 500 immediately right of the disk; ANNOTATION beneath: `95 % CI [PLACEHOLDER — presenter to supply]`. **No whisker.**
- Lane 2 `Blocked — leave-one-focal-band-out (6 bands, 4 µm wide, ±2 µm)` — empty lane, `[PLACEHOLDER — presenter to supply]` in ANNOTATION `INK-2` centred in the lane. **No marker anywhere on the axis.**
- Lane 3 `Blocked — leave-one-acquisition-block-out (6 blocks, 08:00 → 19:20)` — empty lane, same treatment.
- Lane 4 `Blocked — leave-one-stage-region-out (spatial blocks across +Y)` — empty lane, same treatment.
- Lane 5 `Control — labels shuffled within block` — empty lane, `[PLACEHOLDER — presenter to supply] · must collapse to ≈ 0`.

Lanes 2–5 each carry a 0.10 in-wide vertical-hatch `NEUTRAL-3` cap at the lane's left end (the §6.11 SPECIFIED-NOT-BUILT hatch), so "not yet computed" is legible from 3 m without reading the placeholder text. Top-right of the panel's inner area: an `OPEN` badge (0.26 in `PANEL`-filled rounded square, 1.5 px `PROBLEM` outline, `!`) with the LABEL-weight line `Governed split choke-point — SPECIFIED, NOT BUILT`. Directly beneath it, one 0.34 in `PANEL`-fill / 1 px `RULE` chip, three ANNOTATION lines: `n_batches = 1 (all six bands, one date) → leave-one-batch-out impossible`, `every row here is a WITHIN-BATCH estimate`, `reported ρ = best of 9 on the same pooled OOF metric → optimistic`.

**Panel C — head `Where importance must be read: the map, and its 79 % blind spot`.** Full width. Shared x-axis `Raman shift (cm⁻¹)`, 370 → 3100, six ticks `500` `1000` `1500` `2000` `2500` `3000`, bottom spine only. Left y-axis `Intensity (L2-normalised, unitless)`, two ticks only. Right y-axis `Permutation importance (Δ Spearman ρ, unitless)` — **drawn, labelled, and deliberately empty**, with `[PLACEHOLDER — presenter to supply] — importance not yet computed` in ANNOTATION `INK-2` sitting against it. Vertical structure inside the panel, top to bottom:

1. Session mean spectrum, 1.5 px `RAMAN-532` polyline, 0.85 in tall, no fill, no axis box. (Motif §6.4 grown to full size, exactly as F37.)
2. The assignment lane, 0.30 in tall, directly beneath: 41 rectangles at their `[lo, hi]` spans — 18 `core` rows solid `NEUTRAL-4`, 23 `extended` rows solid `NEUTRAL-2`, and the 9 multi-class rows in `EXCLUDED` `#98A1AC` + 45° hatch + a small `✕`. Overlaps are drawn overlapping, never merged.
3. The coverage bar, 0.16 in tall, directly beneath the lane and on the same x-scale: assigned span filled `NEUTRAL-4`, unassigned span left empty with a 1 px `RULE` outline; one direct label at the bar's right end in LABEL weight: `Assigned 21.0 % · Unassigned 79.0 % (572 of 2730 cm⁻¹, 32 intervals)`. A bracket under the 1800–2700 cm⁻¹ stretch labelled in ANNOTATION `zero cited rows`.
4. Three verdict markers: 1.5 px `INK` vertical leaders rising from the assignment lane to just under the spectrum at 1004, 1450 and one position inside 1800–2700 cm⁻¹, each ending in a 0.26 in `PANEL`-fill / 1 px `RULE` chip at LABEL size — `ASSIGNED`, `ASSIGNED BUT SHARED`, `UNASSIGNED`. The `ASSIGNED BUT SHARED` chip is the only one that carries a `PROBLEM` `✕` glyph (it is the one that blocks a class attribution).

Two ANNOTATION footnote lines across the panel's foot: `L2 normalisation removes the amplitude channel — the model reads shape, not counts` and `…but L2 imposes closure: a rise in one region mechanically depresses another`.

Bottom-right **locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in: standard 18-segment rail, 0.115 in segments, six phase groups, active run inside `MODEL`, caption `S16–S18 · MODEL` `[PLACEHOLDER — presenter to confirm against F19]`. Under panel C at x 0.55–9.90 in, y 6.03–6.45 in: one ANNOTATION `INK-2` provenance line. **Takeaway strip** from y = 6.65 in, height 0.45 in, full width: 3 px left rule in `PROBLEM` `#C0392B` (the figure's dominant semantic is an open confound, not a fix), then the takeaway sentence in HEAD 20/600 `INK`.

**Color & style application**

- `NEUTRAL-4 #6B7480` / `NEUTRAL-3 #98A1AC` / `NEUTRAL-2 #BFC6CF` / `NEUTRAL-1 #DDE1E7` — the four nuisance tracks in A (square / disk / bar / stripe respectively) and the `core` / `extended` tiers in C. Four categories with no meaning in §2, so **value order plus a distinct mark shape per track** carries them, never hue. L* separation between `NEUTRAL-4` and `NEUTRAL-2` ≈ 31, clearing the ≥25 grayscale rule for the two same-shape rectangle fills in C.
- `RAMAN-532 #17A81A` — used exactly twice: the reported-split disk in B (the prediction comes *from* Raman — the licensed reuse) and the mean-spectrum polyline in C. Nothing else on the slide is green. In B it is the only filled disk on the ladder, so fill state separates it from the four empty lanes in greyscale.
- `EXCLUDED #98A1AC` + 45° hatch + `✕` — the 9 multi-class assignment rows in C. Reserved encoding for a dropped row, and semantically exact: `band_scores.specific_bands` drops precisely these.
- `INK #1F2937` — the three verdict leaders in C, the axis rules and ticks, all `MEASURED` type. `INK-2 #5B6572` — the 11 h 19 min dimension line, every placeholder string, every unit, footnotes, the provenance line.
- `PROBLEM #C0392B` — three uses, all badge-or-glyph, never an area fill: the `OPEN` badge outline and `!` in B, the `✕` on the `ASSIGNED BUT SHARED` chip in C, and the 3 px takeaway rule. It therefore never appears as a same-shape sibling of the green disk (§3 deuteranopia rule: green and crimson never encode the two arms of one contrast).
- `FIX #0F766E` — **not used**. Nothing on this slide is fixed; the split choke-point is `OPEN`. Do not reach for the fix badge to make the figure feel resolved.
- `BF #8C9196` stroke / `#E9EBEE` fill — the field rectangle in track 4 of A, the only physical-register object on the slide, and it is explicitly schematic.
- `PANEL #F5F7FA` on `PAPER #FFFFFF`, `RULE #C7CDD6` hairlines. `SOFTWARE #46618C` — the active run in the locator rail only.
- BUILD-STATUS stripes (§6.11): Panel A **solid `SOFTWARE`** = `BUILT` (every value in A is recorded provenance the app already writes and reads). Panel B **vertical-hatched `NEUTRAL-3`** = `SPECIFIED, NOT BUILT`. Panel C **`NEUTRAL-2` at 50 %** = `PARTLY BUILT` (the assignment map ships in the Results tab; the importance axis has no producer).
- Dashes: `4,3` for the schematic stripe edges in A track 4 and the ρ = 0 reference in B; `1,3` for nothing on this slide. Hatch angles per §3: 45° = the excluded/shared rows in C; vertical = the not-built caps in B and the panel-B status stripe.
- Motifs reused: spectrum sparkline grown to full size (§6.4), problem/`OPEN` badge (§6.9), BUILD-STATUS stripe (§6.11), locator rail (§5), dimension line with a real unit (§6.5's convention). No cell glyph, no nucleus glyph, no laser spot, no swimlane.
- Redundant-encoding audit: A separates its four tracks by **row position + mark shape + a named unit**, not hue; B separates computed from not-computed by **fill state (filled disk vs empty lane) + a vertical-hatch cap + text**, not hue; C separates core / extended / shared by **fill value + hatch + `✕`**, and assigned / unassigned by **fill vs outline**, not hue. Every distinction survives 8-bit grey.
- Dark variant: identical layout, dashes, hatches and marker shapes; swap to the dark column (`PAPER #12161B`, `PANEL #1B2129`, `RULE #39414B`, `INK #EDEFF2`, `INK-2 #A6AEB8`, `RAMAN-532 #3FD13F`, `PROBLEM #E8695B`, `EXCLUDED #6E7883`, `NEUTRAL-4…1 → #98A1AC / #6E7883 / #454E59 / #2A313A`, `BF #9AA3AC` / `#232A32`).

**Annotations & callouts**

- Title: `Is it chemistry, or is it the focus, the clock, the stage?`
- Panel heads: `A  Four nuisances, six boundaries, one session` · `B  Re-run it with the block held out` · `C  Where importance must be read: the map, and its 79 % blind spot`
- A, track names: `Focal set-Z (µm)` · `Clock time (2026-07-05, h:min)` · `Points per cell (n points)` · `Stage region`
- A, slot labels: `band 4` `band 15` `band 13` `band 11` `band 9` `band 12`; axis title `Collection order (1 → 6)`
- A, in-place values: `18.5` `62.5` `54.5` `46.5` `38.5` `50.5` (µm) · `08:00` `10:02` `11:03` `14:03` `16:56` `19:20` · `[PLACEHOLDER — presenter to supply]` `3` `1` `3` `4` `1` (n points)
- A, dimension line: `11 h 19 min, one day`
- A, derivation line: `set_z = z0 + (index + 0.5) × 4 µm · z0 = 0.5 µm · derived, not measured`
- A, under-track lines: `focal band × collection event = 1 by construction (one band, one event) · app flag level: Cramér's V > 0.3` / `Depth rank vs time rank: Spearman ρ = +0.03 (n = 6 blocks) — depth and clock are separable` / `2051 measured cells · 5239 points · 2.56 points/cell · 36 % of cells have exactly 1 point`
- A, inside the field rectangle: `SCHEMATIC — NOT MEASURED`
- A, one-line rationale in ANNOTATION: `a band is an iso-Z stripe on a tilted field — 6.67 µm per 1000 px, near-pure +Y, tilt-plane R² = 1.00`
- B, axis: `Spearman ρ, out-of-fold (unitless)`; reference label `chance (ρ = 0)`
- B, lane names as listed in Layout; in-place `ρ = 0.42`; `95 % CI [PLACEHOLDER — presenter to supply]`
- B, badge: `Governed split choke-point — SPECIFIED, NOT BUILT`
- B, chip, three lines: `n_batches = 1 (all six bands, one date) → leave-one-batch-out impossible` / `every row here is a WITHIN-BATCH estimate` / `reported ρ = best of 9 on the same pooled OOF metric → optimistic`
- C, axes: `Raman shift (cm⁻¹)` · `Intensity (L2-normalised, unitless)` · `Permutation importance (Δ Spearman ρ, unitless)`
- C, empty-axis note: `[PLACEHOLDER — presenter to supply] — importance not yet computed`
- C, coverage label: `Assigned 21.0 % · Unassigned 79.0 % (572 of 2730 cm⁻¹, 32 intervals)`; bracket label `zero cited rows`
- C, verdict chips: `ASSIGNED` (1004 cm⁻¹, protein — phenylalanine, core) · `ASSIGNED BUT SHARED ✕` (1450 cm⁻¹, "protein and lipid") · `UNASSIGNED` (1800–2700 cm⁻¹)
- C, footnotes: `L2 normalisation removes the amplitude channel — the model reads shape, not counts` / `…but L2 imposes closure: a rise in one region mechanically depresses another` / `assignment table: 41 cited rows, 18 core / 23 extended, 9 multi-class, 470–3020 cm⁻¹ · coverage computed from the shipped asset`
- Status words at each stripe's right end: `BUILT` (A) · `SPECIFIED, NOT BUILT` (B) · `PARTLY BUILT` (C)
- Provenance line: `save_session_fingerprint.json (band_npts, band_timestamps) · focal_bands.py · shape_confounds.py (tested, no caller) · band_assignments.json · livedead_ml_experiment.py`
- Locator caption: `S16–S18 · MODEL` `[PLACEHOLDER — presenter to confirm against F19]`
- Takeaway: `Focus depth, clock time, points-per-cell and stage region all change together at the same six block boundaries — so ρ = 0.42 counts as chemistry only if it survives leave-one-block-out and its importance lands on bands we can name.`

**Deliberately omitted**

- Cell size and morphology in every form — that is F52's whole figure, and repeating it here would blur which four confounds this slide is about.
- SHAP, tree gain, CNN saliency and transformer attention — the spec lists four attribution families; permutation importance alone carries the takeaway, and the other three would need their own axis.
- Route B (NNLS/MCR reference-spectrum decomposition) and the `M` matrix that maps per-wavenumber importance to per-biomolecule contribution — that is F62's slide, and it is the *next* step after this one.
- The binary arm (ROC-AUC 0.69, PR-AUC) — the continuous ρ is the project's primary target; a second axis doubles the panel for no extra argument. Same call as F52 and F66.
- Nested HPO, HPO-stability variance, and the data-sufficiency projection engine.
- The band-score-axes gate failure (nucleic acid Δ = −0.005435, rank-biserial −0.89, FWER-significant) — a full figure of its own. Its transferable lesson ("design a control the scores could actually fail") belongs in the speaker notes, not on the graphic.
- `LEGACY_BATCH` sentinel mechanics and the re-acquisition/round machinery — one line about `n_batches = 1` is the whole load-bearing fact.
- The 41-row table as readable text, and the 13-entry source registry — the lane and the coverage bar carry the argument; the table lives in the Results tab.
- The Kruskal–Wallis / Mann–Whitney algebra behind `shape_confounds` — the audience needs the null's *construction*, not the statistic.
- Any drawn importance curve, schematic or otherwise. A plausible-looking trace over a real wavenumber axis would be read as a result within three seconds; the empty right axis plus the three verdict chips teach the same protocol and cannot be misquoted.

**Data / assets needed**

Panel A is fully drawable **today** from files already in the repo — it is the figure's anchor and the reason the slide is worth building before the analysis is run. Panels B and C are structurally exact and numerically placeholdered.

1. `src/gui_golden/save_session_fingerprint.json` — `band_npts` (lines 530–537), `band_timestamps` (538–545), `bands_collected` (546–556), `measured_ids.n = 2051`. Everything in A's clock and points-per-cell tracks. No re-run required.
2. `RESEARCH_NOTEBOOK.md:1843–1864, 1880–1881, 1848–1851` — the six-band structure, per-band counts, the 4 µm width, `z0 = 0.5 µm`, the "set-Z is nominal" caveat. `4144–4147` — this session's tilt-plane numbers and the FL↔focal-height Pearson 0.92. `4176–4177, 4186–4189, 4227, 4232–4233` — the point inventory and the L2 note. `1251–1257, 1299–1305` — F37's shared-row result and the closure caveat.
3. **To fill panel B the presenter must run three new evaluations** — none exists today. Recommended route: extend `experiments/livedead_ml_experiment.py`'s `oof_regression` to accept a `groups` array and swap `StratifiedKFold` for `LeaveOneGroupOut`, then call it three times with groups = per-cell focal band (from `cell_collect_z`, an `AppState` savable key), per-cell acquisition block (the same partition, keyed to `band_timestamps`), and per-cell stage region (spatial blocks over `xs, ys` from `analysis_ingest`). Add the within-block label-permutation control using `shape_confounds.make_strata(...)` + `_shuffle(..., strata=...)`, which are already written and tested. Report `n_strata` on every run. Requires Herb's own session `.zip` — the repo backs up code only.
4. **To fill panel C's right axis** the presenter must compute out-of-fold permutation importance per wavenumber for the winning model on the 668-channel cropped axis, ideally under the blocked splits from (3) rather than the random one — an importance map computed under a leaky split inherits the leak.
5. The 21.0 % coverage figure should be re-derived at draw time from `src/raman/analysis/chem_priors/band_assignments.json` with the four-line recipe in the panel footnote, so the number on the slide and the asset can never drift.
6. The locator inset's S-number, read off F19.

No screenshots, micrographs or raster assets are required; the session mean spectrum in C is a vector polyline, not an image.

**Prompt for a graphics AI**

Draw a flat, vector, 13.333 × 7.5 in light-background (`#FFFFFF`) scientific slide titled "Is it chemistry, or is it the focus, the clock, the stage?" in Inter 28 pt semibold, top-left, with "G06" and "ML" small at the top-right in `#5B6572`. Three panels (fill `#F5F7FA`, 1 px `#C7CDD6` border), labels A, B, C outside their top-left corners: A and B side by side on top (A narrower, on the left), C full width beneath.

Panel A, "Four nuisances, six boundaries, one session": four stacked horizontal tracks over one shared axis of six equally spaced slots labelled "band 4, band 15, band 13, band 11, band 9, band 12" under the axis title "Collection order (1 → 6)". Track 1 "Focal set-Z (µm)": six dark-grey `#6B7480` squares at heights 18.5 / 62.5 / 54.5 / 46.5 / 38.5 / 50.5, values printed above each. Track 2 "Clock time (2026-07-05, h:min)": six mid-grey `#98A1AC` circles at 08:00, 10:02, 11:03, 14:03, 16:56, 19:20, with a thin grey dimension line beneath labelled "11 h 19 min, one day". Track 3 "Points per cell (n points)": six light-grey `#BFC6CF` bars of heights —, 3, 1, 3, 4, 1, where the first is an empty outlined bar labelled "[PLACEHOLDER — presenter to supply]". Track 4 "Stage region": one pale rectangle (fill `#E9EBEE`, stroke `#8C9196`) crossed by six dashed pale stripes numbered 1–6, with "SCHEMATIC — NOT MEASURED" in small grey inside it. Five thin vertical hairlines drop through all four tracks at the slot boundaries. Below: two small grey lines of text, "focal band × collection event = 1 by construction" and "Depth rank vs time rank: Spearman ρ = +0.03 (n = 6 blocks)".

Panel B, "Re-run it with the block held out": five horizontal lanes over one axis "Spearman ρ, out-of-fold (unitless)" with ticks −0.1, 0, 0.2, 0.4, 0.6 and a dashed vertical at 0 labelled "chance (ρ = 0)". Lane 1 "Reported — cells shuffled at random (5 × 3, seed 1234)" carries a filled green `#17A81A` circle at ρ = 0.42 labelled "ρ = 0.42" with "95 % CI [PLACEHOLDER — presenter to supply]" beneath, and **no error bar**. Lanes 2–5 ("Blocked — leave-one-focal-band-out", "Blocked — leave-one-acquisition-block-out", "Blocked — leave-one-stage-region-out", "Control — labels shuffled within block") are **empty** — a hairline lane with "[PLACEHOLDER — presenter to supply]" in small grey text and a small vertical-hatched grey cap at the left end; draw no marker on the axis for these. Top right of the panel: a small square badge with a crimson `#C0392B` outline and "!", labelled "Governed split choke-point — SPECIFIED, NOT BUILT", and beneath it a small boxed note reading "n_batches = 1 → leave-one-batch-out impossible / every row here is a WITHIN-BATCH estimate / reported ρ = best of 9 on the same pooled OOF metric → optimistic".

Panel C, "Where importance must be read: the map, and its 79 % blind spot": a green `#17A81A` 1.5 px mean-spectrum line across an x-axis "Raman shift (cm⁻¹)" from 370 to 3100 (ticks 500–3000), left axis "Intensity (L2-normalised, unitless)", right axis "Permutation importance (Δ Spearman ρ, unitless)" drawn but **empty**, annotated "[PLACEHOLDER — presenter to supply] — importance not yet computed". Beneath the spectrum, a thin lane of 41 small rectangles at their literature band ranges — 18 solid dark grey `#6B7480`, 23 solid light grey `#BFC6CF`, and 9 grey 45°-hatched with a small ✕. Beneath that, a coverage bar: filled where assigned, empty outline where not, labelled "Assigned 21.0 % · Unassigned 79.0 % (572 of 2730 cm⁻¹, 32 intervals)", with a bracket under 1800–2700 cm⁻¹ labelled "zero cited rows". Three thin vertical leaders rise from the lane at 1004, 1450 and ~2200 cm⁻¹ to small outlined chips reading "ASSIGNED", "ASSIGNED BUT SHARED ✕" (the ✕ in crimson), and "UNASSIGNED". Two small grey footnotes: "L2 normalisation removes the amplitude channel — the model reads shape, not counts" and "…but L2 imposes closure: a rise in one region mechanically depresses another".

A 4 px status stripe runs along each panel's bottom edge: solid blue-grey `#46618C` under A labelled "BUILT", vertical-hatched grey under B labelled "SPECIFIED, NOT BUILT", 50 % light grey under C labelled "PARTLY BUILT". Bottom right, a small 18-segment progress rail with the "MODEL" group highlighted in `#46618C`, captioned "S16–S18 · MODEL". Bottom strip: a 3 px crimson `#C0392B` left rule and the sentence "Focus depth, clock time, points-per-cell and stage region all change together at the same six block boundaries — so ρ = 0.42 counts as chemistry only if it survives leave-one-block-out and its importance lands on bands we can name." Write "[PLACEHOLDER — presenter to supply]" in 13 pt grey wherever a number is missing. No 3D, no shadows, no icons, no legend, no gradients.

---
